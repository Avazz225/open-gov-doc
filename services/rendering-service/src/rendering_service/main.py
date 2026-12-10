import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import quote

from dms_common import SERVICE_PRINCIPALS, MaxBodySizeMiddleware, configure_logging
from dms_common.otel import setup_observability
from dms_common.shutdown import bounded_shutdown_step
from dms_common.version import component_version
from dms_db_base import build_engine, make_session_factory
from dms_eventbus_client import Event, NatsEventBusClient
from dms_metrics_client import (
    SensorConfigClient,
    bootstrap_http_sensors,
    refreshed_metrics_payload,
)
from dms_permission_client import PermissionServiceClient
from dms_registry_client import maybe_start_registration
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rendering_service import form_letter, metrics, migrations, repository, tagged_pdf
from rendering_service.annotations_pdf import add_annotations
from rendering_service.consumer import start_consuming, start_consuming_ocr
from rendering_service.document_client import DocumentServiceClient
from rendering_service.export_pdf import (
    ExportHistoryEntry,
    FolderExportEntry,
    SignatureEntry,
    build_document_export,
    build_folder_export,
    is_tagged_pdf,
    merge_sheet,
    pdf_accessibility_issues,
    render_history_pdf,
    render_signing_strip_pdf,
)
from rendering_service.export_pdf import (
    _render_toc_pdf as render_toc_pdf,
)
from rendering_service.models import Rendition
from rendering_service.ocr_client import OcrServiceClient
from rendering_service.pipeline import process_version, retry_rendition
from rendering_service.redaction import (
    InvalidRedactionRegionError,
    apply_redactions,
    get_page_count,
    render_page_image,
)
from rendering_service.renderers._libreoffice import ConversionError, convert_via_libreoffice
from rendering_service.renderers.pdf_archive import PdfArchiveRenderer
from rendering_service.schemas import ExportHistoryEntryIn, RenditionOut, SignatureEntryIn
from rendering_service.separator_sheet import separator_codes_png, separator_sheet_pdf
from rendering_service.settings import Settings
from rendering_service.storage_client import StorageClient
from rendering_service.watermark import add_stamp

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)


async def _run_retry_tick(session_factory) -> None:
    """A single pass over the due rendition retry attempts
    (post-roadmap phase 20 session 4, ADR 0080) - factored out of
    `_rendition_retry_poll_loop` so that a tick is independently testable."""
    async with session_factory() as session:
        due = await repository.list_due_for_retry(session)
    for stale in due:
        async with session_factory() as session:
            fresh = await session.get(Rendition, stale.id)
            if fresh is None or fresh.status != "failed":
                continue  # handled differently in the meantime (e.g. manual retry)
            document_id = fresh.document_id
            version_number = fresh.version_number
            rendition_type = fresh.rendition_type
        await retry_rendition(
            document_id,
            version_number,
            rendition_type,
            session_factory=session_factory,
            document_client=app.state.document_client,
            storage=app.state.storage,
            publish_event=publish_event,
            max_attempts=settings.max_rendering_attempts,
        )


async def _rendition_retry_poll_loop(session_factory) -> None:
    """Retries failed rendition creation (post-roadmap phase 20 session 4,
    ADR 0080) - the first attempt remains synchronous in the NATS handler,
    only the RETRY runs asynchronously in this dedicated poll loop. Same
    idiom as notification-/ocr-service. Since Post-Roadmap Phase 44
    Session 3 (4.8, ADR 0164): skips the whole tick while maintenance
    mode is active, same reasoning as ocr-service's identical fix - and
    the check itself lives inside the existing `try`, same isolation fix
    ocr-service's version also needed."""
    while True:
        try:
            if await app.state.permission_client.is_maintenance_active():
                await asyncio.sleep(settings.rendering_retry_poll_interval_seconds)
                continue
            await _run_retry_tick(session_factory)
        except Exception:
            logger.exception(
                "Rendering-Retry-Poll-Tick fehlgeschlagen - "
                "wird beim naechsten Tick erneut versucht."
            )
        await asyncio.sleep(settings.rendering_retry_poll_interval_seconds)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    # Schema migrations (P105-S55, ADR 0260): applied once, journaled,
    # under an advisory lock; `migrations.py` holds the steps.
    app.state.schema = (await migrations.build_runner(engine).run()).as_dict()
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    app.state.document_client = DocumentServiceClient(settings.document_service_base_url)
    app.state.storage = StorageClient(settings.storage_service_base_url)
    app.state.ocr_client = OcrServiceClient(settings.ocr_service_base_url)
    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)

    # Pure consumer of foreign streams (`document.>`, ensure_stream=False) and
    # own producer client (own stream "rendering") kept separate, as with
    # permission-service - a producer must create its own stream, see
    # ADR 0001.
    event_bus = NatsEventBusClient(settings.nats_url, ensure_stream=False)
    await event_bus.connect()
    app.state.event_bus = event_bus

    publisher = NatsEventBusClient(settings.nats_url, stream="rendering", ensure_stream=True)
    await publisher.connect()
    app.state.publisher = publisher

    await start_consuming(
        event_bus,
        settings.document_subjects,
        session_factory=app.state.session_factory,
        document_client=app.state.document_client,
        storage=app.state.storage,
        publish_event=publish_event,
        max_attempts=settings.max_rendering_attempts,
        max_concurrency=settings.document_consumer_concurrency,
    )
    # Follow-up effect from P5-S3 (2.4/3.9): second subscription on the same
    # event_bus client, but on the "ocr" stream instead of "document" - see
    # consumer.py.
    await start_consuming_ocr(
        event_bus,
        settings.ocr_subjects,
        session_factory=app.state.session_factory,
        ocr_client=app.state.ocr_client,
        storage=app.state.storage,
        publish_event=publish_event,
    )

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("rendering-service"),
        sensors=sensor_registry.declarations(),
    )

    retry_poll_task = asyncio.create_task(_rendition_retry_poll_loop(app.state.session_factory))

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis, exc_info=True)

    yield

    retry_poll_task.cancel()
    await bounded_shutdown_step("task retry_poll_task", retry_poll_task)
    sensor_config_proxy.unbind()
    await bounded_shutdown_step(
        "app.state.sensor_config_client.stop", app.state.sensor_config_client.stop()
    )
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    await bounded_shutdown_step("publisher.close", publisher.close())
    await bounded_shutdown_step("event_bus.close", event_bus.close())
    await bounded_shutdown_step(
        "app.state.document_client.close", app.state.document_client.close()
    )
    await bounded_shutdown_step("app.state.storage.close", app.state.storage.close())
    await bounded_shutdown_step("app.state.ocr_client.close", app.state.ocr_client.close())
    await bounded_shutdown_step(
        "app.state.permission_client.close", app.state.permission_client.close()
    )
    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name, version=component_version("rendering-service"), lifespan=lifespan
)
setup_observability(app, settings)

# Max upload size (Phase 61 Session 2, ADR 0187) - the several render/
# convert/export endpoints below previously read entire uploaded files
# into memory (`await file.read()`) before PDF parsing/rasterization/a
# real `soffice --headless` subprocess, with no size cap anywhere. Must
# be added here, at module level right after `app` is constructed -
# FastAPI forbids adding middleware once the app has started (same
# constraint the sensor bootstrap below already documents).
app.add_middleware(MaxBodySizeMiddleware, max_bytes=settings.max_upload_size_bytes)

# Sensor concept (10.1, full rollout): must run at module level, right
# after `app` is constructed - see bootstrap_http_sensors's docstring
# for why this can't move into `lifespan` (FastAPI forbids adding
# middleware once the app has started).
sensor_config_proxy, sensor_registry, _http_requests_sensor, _http_duration_sensor = (
    bootstrap_http_sensors(app, settings.service_name)
)
metrics.build_sensors(sensor_registry, app)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with app.state.session_factory() as session:
        yield session


async def publish_event(
    event_type: str, subject: str, payload: dict, actor: str | None = None
) -> None:
    event = Event(
        event_type=event_type,
        service_name=settings.service_name,
        subject=subject,
        payload=payload,
        actor=actor,
    )
    await app.state.publisher.publish(event_type, event.to_bytes())


@app.get("/healthz")
def healthz() -> dict:
    return {
        "status": "ok",
        "service": settings.service_name,
        "schema": getattr(app.state, "schema", None),
    }


@app.get("/metrics")
async def get_metrics() -> Response:
    body, content_type = await refreshed_metrics_payload(app.state.sensor_registry)
    return Response(content=body, media_type=content_type)


async def _require_rendering_permission(x_dms_principal: str, *, access_type: str) -> None:
    """RBAC (post-roadmap phase 19 session 8, ADR 0073) - rendering-service
    previously had NO permission check at all. Checks `rendering.read`/
    `rendering.write` on the root resource (`root`) - rendering-service does
    not register any resource tree nodes of its own. The "everyone" group
    (ADR 0067) grants both by default - preserves the previous de facto open
    behavior but makes it admin-editable."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    permission = "rendering.read" if access_type == "read" else "rendering.write"
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=PermissionServiceClient.ROOT_RESOURCE_ID,
        permission=permission,
        access_type=access_type,
    )
    if not allowed:
        raise HTTPException(status_code=403, detail=f"Fehlende Berechtigung {permission!r}")


async def _require_rendition_document_permission(
    x_dms_principal: str, resource_id: str, *, access_type: str
) -> None:
    """RBAC (Phase 50 Session 3) - unlike `_require_rendering_permission`
    above (a coarse, service-wide check appropriate for the stateless
    `/render/*` utility endpoints further below, which operate on raw
    uploaded bytes with no persisted document reference at all - the caller,
    typically `document-service` proxying for a UI action, has already
    checked the source document's own permission before forwarding bytes
    here), the `/renditions/*` endpoints operate on a real, persisted
    `Rendition` tied to a real `document_id`. Checking `rendering.read`/
    `.write` on the root resource for those let anyone with the
    (default-open, "everyone"-granted) coarse capability read/retry ANY
    rendition regardless of whether the underlying document itself had been
    isolated (ADR 0149's `inherit=False`) - this closes that bypass by
    checking the SAME `document.read`/`.write` capability against the SAME
    per-document `ResourceNode` `document-service` already anchors the
    source document to (ADR 0144/0154), not a new rendering-specific
    resource type. Callers resolve `404` (unknown rendition) themselves
    first, fetching the row to learn its `document_id` before this check
    can even run - same ordering `document-service`'s own
    `_require_document_permission` already established."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    # Trusted service reads (P105-S35), the rule document-service has had
    # since P94-S3: a service reading as itself (integration-service sending
    # a PDF it has already checked the user's read right for) isn't locked
    # out by a narrowed resource. Writes are never trusted.
    if access_type == "read" and x_dms_principal in SERVICE_PRINCIPALS:
        return
    permission = "document.read" if access_type == "read" else "document.write"
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=resource_id,
        permission=permission,
        access_type=access_type,
    )
    if not allowed:
        raise HTTPException(
            status_code=403, detail=f"Fehlende Berechtigung {permission!r} auf {resource_id!r}"
        )


@app.get("/renditions", response_model=list[RenditionOut])
async def list_renditions(
    document_id: str | None = None,
    version_number: int | None = None,
    status: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[RenditionOut]:
    """``document_id`` has been optional since post-roadmap phase 20 session
    7 - without it (typically combined with ``status``) this returns a
    cross-document list, the basis for the new admin UI view of
    permanently failed renditions - stays behind the coarse, service-wide
    check in that case (there is no single document to scope a check
    against). **With** a ``document_id`` (Phase 50 Session 3) checked
    against that document's own permission instead - otherwise the coarse,
    default-open `rendering.read` would let anyone list an isolated
    document's renditions regardless of the document's own ACL."""
    if document_id is not None:
        await _require_rendition_document_permission(
            x_dms_principal, document_id, access_type="read"
        )
    else:
        await _require_rendering_permission(x_dms_principal, access_type="read")
    return await repository.list_renditions(
        session, document_id=document_id, version_number=version_number, status=status
    )


@app.get("/renditions/{rendition_id}", response_model=RenditionOut)
async def get_rendition(
    rendition_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> RenditionOut:
    try:
        rendition = await repository.get_rendition(session, rendition_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_rendition_document_permission(
        x_dms_principal, rendition.document_id, access_type="read"
    )
    return rendition


@app.post("/renditions/{rendition_id}/retry", response_model=RenditionOut)
async def retry_rendition_endpoint(
    rendition_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> RenditionOut:
    """Manual restart of a permanently failed rendition
    (post-roadmap phase 20 session 4, ADR 0080) - only meaningful for
    `failed_permanent` (409 otherwise); immediately makes a new synchronous
    attempt ONLY for the affected renderer instead of waiting for the next
    poll tick."""
    try:
        rendition = await repository.get_rendition(session, rendition_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_rendition_document_permission(
        x_dms_principal, rendition.document_id, access_type="write"
    )
    if rendition.status != "failed_permanent":
        raise HTTPException(
            status_code=409,
            detail=(
                f"Ersatzdarstellung hat Status {rendition.status!r}, nur "
                "'failed_permanent' kann erneut versucht werden"
            ),
        )
    document_id, version_number, rendition_type = (
        rendition.document_id,
        rendition.version_number,
        rendition.rendition_type,
    )
    await repository.reset_for_retry(session, rendition)
    await session.commit()
    await retry_rendition(
        document_id,
        version_number,
        rendition_type,
        session_factory=app.state.session_factory,
        document_client=app.state.document_client,
        storage=app.state.storage,
        publish_event=publish_event,
        max_attempts=settings.max_rendering_attempts,
    )
    # Fresh session instead of the `session` above (whose identity map would
    # otherwise return the now-stale instance loaded BEFORE `retry_rendition` -
    # `retry_rendition` commits via its own, separate sessions).
    async with app.state.session_factory() as fresh_session:
        return await repository.get_rendition(fresh_session, rendition_id)


class ProcessVersionIn(BaseModel):
    document_id: str
    version_number: int = Field(ge=1)


@app.post("/renditions/process", response_model=list[RenditionOut])
async def process_version_endpoint(
    payload: ProcessVersionIn, x_dms_principal: str = Header(default="")
) -> list[RenditionOut]:
    """Applies the rule table to one version now (P107-S1, ADR 0291) - for
    services only: search-service's full reindex catches up the renditions
    of versions uploaded before a renderer existed (plain-text documents
    had no search text until P107-S1). Idempotent; each rendition publishes
    `rendering.completed` as on the automatic path."""
    if x_dms_principal not in SERVICE_PRINCIPALS:
        raise HTTPException(status_code=403, detail="Nur für interne Dienste")
    renditions = await process_version(
        payload.document_id,
        payload.version_number,
        session_factory=app.state.session_factory,
        document_client=app.state.document_client,
        storage=app.state.storage,
        publish_event=publish_event,
        max_attempts=settings.max_rendering_attempts,
    )
    return [RenditionOut.model_validate(r, from_attributes=True) for r in renditions]


@app.get("/renditions/{rendition_id}/content")
async def download_rendition_content(
    rendition_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> Response:
    try:
        rendition = await repository.get_rendition(session, rendition_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_rendition_document_permission(
        x_dms_principal, rendition.document_id, access_type="read"
    )
    if rendition.status != "ready":
        raise HTTPException(
            status_code=409, detail=f"Ersatzdarstellung hat Status {rendition.status!r}"
        )
    data = await app.state.storage.download(rendition.storage_object_key)
    return Response(content=data, media_type=rendition.target_content_type)


_VALID_STAMP_TYPES = ("text", "qr", "barcode")
_VALID_STAMP_POSITIONS = ("diagonal-center", "top-left", "top-right", "bottom-left", "bottom-right")


@app.post("/render/watermark")
async def render_watermark(
    file: UploadFile = File(...),
    value_: str = Form(..., alias="value"),
    stamp_type: str = Form("text"),
    position: str = Form("diagonal-center"),
    x_dms_principal: str = Header(default=""),
) -> Response:
    """On-demand stamp (3.7, extended Post-Roadmap Phase 31 Session 6, ADR
    0117) - not an automatic pipeline step on its own, no persistence (see
    watermark.py). `stamp_type="text"` (default) reproduces the original
    diagonal watermark exactly; `"qr"`/`"barcode"` render a QR code/Code128
    barcode at one of the four page corners instead - `position` must then
    be one of those corners, not the text-only `"diagonal-center"` default."""
    await _require_rendering_permission(x_dms_principal, access_type="write")
    if stamp_type not in _VALID_STAMP_TYPES:
        raise HTTPException(
            status_code=422, detail=f"stamp_type muss eines von {_VALID_STAMP_TYPES} sein"
        )
    if position not in _VALID_STAMP_POSITIONS:
        raise HTTPException(
            status_code=422, detail=f"position muss eines von {_VALID_STAMP_POSITIONS} sein"
        )
    if stamp_type != "text" and position == "diagonal-center":
        raise HTTPException(
            status_code=422,
            detail="position 'diagonal-center' ist nur für stamp_type='text' verfügbar",
        )
    data = await file.read()
    try:
        stamped = add_stamp(data, stamp_type=stamp_type, value=value_, position=position)
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"Stempel konnte nicht angewendet werden: {exc}"
        ) from exc
    return Response(content=stamped, media_type="application/pdf")


class ReportTableIn(BaseModel):
    """A report table for `/render/report-table` (P105-S24). Structured on
    purpose: rendering-service builds and escapes the HTML itself, so no
    caller can hand LibreOffice markup that loads anything."""

    title: str = Field(min_length=1, max_length=300)
    headers: list[str] = Field(min_length=1, max_length=30)
    rows: list[list[str]] = Field(default_factory=list, max_length=50000)


@app.post("/render/report-table")
async def render_report_table(
    payload: ReportTableIn, x_dms_principal: str = Header(default="")
) -> Response:
    """A report as a tagged German PDF (P105-S24, ADR 0286): heading and a
    table with header cells, via LibreOffice. reporting-service falls back
    to its own untagged PDF if this fails."""
    await _require_rendering_permission(x_dms_principal, access_type="read")
    if any(len(row) != len(payload.headers) for row in payload.rows):
        raise HTTPException(
            status_code=422, detail="Jede Zeile braucht so viele Zellen wie Spalten"
        )
    try:
        pdf = await tagged_pdf.report_pdf(payload.title, payload.headers, payload.rows)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"PDF-Erzeugung fehlgeschlagen: {exc}") from exc
    return Response(content=pdf, media_type="application/pdf")


@app.get("/render/separator-sheet")
async def render_separator_sheet(x_dms_principal: str = Header(default="")) -> Response:
    """The separator sheet for batch scanning (P103-S2b, ADR 0281), to print."""
    await _require_rendering_permission(x_dms_principal, access_type="read")
    # P105-S24: tagged (heading, codes as figures with alternative text); the
    # reportlab sheet if LibreOffice fails. Both carry the same two codes.
    try:
        sheet = await tagged_pdf.separator_sheet(*separator_codes_png())
    except Exception as exc:  # noqa: BLE001
        logger.warning("Tagged separator sheet failed, using the untagged one: %s", exc)
        sheet = separator_sheet_pdf()
    return Response(
        content=sheet,
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="trennblatt.pdf"'},
    )


@app.post("/render/convert-to-pdf")
async def render_convert_to_pdf(
    file: UploadFile = File(...),
    x_dms_principal: str = Header(default=""),
) -> Response:
    """On-demand PDF conversion (post-roadmap phase 28, ADR 0107) - reuses
    `PdfArchiveRenderer`'s format dispatch (already-PDF passthrough/tagging,
    image-to-PDF, LibreOffice for Office/text formats) without going through
    the automatic per-version rendition pipeline (pipeline.py): the caller
    (document-service's export endpoint) needs the resulting bytes
    synchronously to merge them into an export PDF, not a persisted
    `Rendition` row."""
    await _require_rendering_permission(x_dms_principal, access_type="write")
    filename = file.filename or "document"
    renderer = PdfArchiveRenderer()
    if not renderer.supports(content_type=file.content_type, filename=filename):
        raise HTTPException(
            status_code=422, detail=f"Format nicht konvertierbar: {file.content_type!r}"
        )
    data = await file.read()
    try:
        output = await renderer.render(data, filename=filename, content_type=file.content_type)
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"PDF-Konvertierung fehlgeschlagen: {exc}"
        ) from exc
    return Response(content=output.data, media_type="application/pdf")


@app.post("/render/pdf-page-count")
async def render_pdf_page_count(
    file: UploadFile = File(...),
    x_dms_principal: str = Header(default=""),
) -> dict:
    """Document redaction (14.2, post-roadmap phase 31 session 4, ADR 0115) -
    lets the caller (document-service, proxying for the redaction UI) know
    how many pages to offer navigation for, before requesting individual page
    images below."""
    await _require_rendering_permission(x_dms_principal, access_type="write")
    data = await file.read()
    try:
        return {"page_count": get_page_count(data)}
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"PDF konnte nicht gelesen werden: {exc}"
        ) from exc


@app.post("/render/pdf-tag-check")
async def render_pdf_tag_check(
    file: UploadFile = File(...),
    x_dms_principal: str = Header(default=""),
) -> dict:
    """Accessibility pass (14.2, post-roadmap phase 31 session 8) - whether
    the uploaded PDF is tagged (`is_tagged_pdf`, `/StructTreeRoot` present),
    the basis for the Phase 28 export flow's pre-export warning
    (document-service's `GET /documents/{id}/export/accessibility-check`).
    Callers are expected to only call this for an already-PDF source - a
    caller that already knows the source isn't a PDF at all doesn't need
    this endpoint (see the document-service proxy, which shortcuts on
    `content_type` first)."""
    await _require_rendering_permission(x_dms_principal, access_type="write")
    data = await file.read()
    # P89-S3 (ADR 0236 item 1): `issues` adds three PDF/UA rules a tagged PDF
    # can still break; `is_tagged` keeps its meaning (structure tree present).
    tagged = is_tagged_pdf(data)
    return {"is_tagged": tagged, "issues": pdf_accessibility_issues(data) if tagged else []}


@app.post("/render/pdf-page-image")
async def render_pdf_page_image(
    file: UploadFile = File(...),
    page_number: int = Form(...),
    x_dms_principal: str = Header(default=""),
) -> Response:
    """Document redaction (14.2, post-roadmap phase 31 session 4, ADR 0115) -
    rasterizes one page so a redaction UI has something to draw regions on
    (see `redaction.py` for why this works for any PDF, not just scans)."""
    await _require_rendering_permission(x_dms_principal, access_type="write")
    data = await file.read()
    try:
        image = render_page_image(data, page_number)
    except InvalidRedactionRegionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"Seite konnte nicht gerendert werden: {exc}"
        ) from exc
    return Response(content=image, media_type="image/png")


@app.post("/render/redact")
async def render_redact(
    file: UploadFile = File(...),
    regions: str = Form(...),
    x_dms_principal: str = Header(default=""),
) -> Response:
    """Document redaction (14.2, post-roadmap phase 31 session 4, ADR 0115) -
    burns `regions` (JSON list of `{page_number, x, y, width, height}`,
    fractions of each page's own dimensions) into the PDF, actually removing
    the covered content (see `redaction.py`). `regions` is a JSON-encoded
    form field rather than a request body, matching every other multipart
    on-demand endpoint in this file (`file` + form fields)."""
    await _require_rendering_permission(x_dms_principal, access_type="write")
    try:
        parsed_regions = json.loads(regions)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="regions ist kein gültiges JSON") from exc
    if not parsed_regions:
        raise HTTPException(status_code=400, detail="regions darf nicht leer sein")
    data = await file.read()
    try:
        redacted = apply_redactions(data, parsed_regions)
    except InvalidRedactionRegionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Schwärzung fehlgeschlagen: {exc}") from exc
    return Response(content=redacted, media_type="application/pdf")


@app.post("/render/export/document")
async def render_export_document(
    file: UploadFile = File(...),
    title: str = Form(...),
    history_position: str = Form(...),
    history: str = Form("[]"),
    annotations: str = Form("[]"),
    signatures: str = Form("[]"),
    x_dms_principal: str = Header(default=""),
) -> Response:
    """Pass A of the PDF export feature (post-roadmap phase 28, ADR 0107) -
    called by document-service's `POST /documents/{id}/export`. Converts the
    document to PDF (same dispatch as `/render/convert-to-pdf`), renders the
    already-resolved export history (`history`, a JSON array of
    `ExportHistoryEntryIn`), and merges both per `history_position` with a
    stable local page-number footer (`export_pdf.build_document_export`)."""
    await _require_rendering_permission(x_dms_principal, access_type="write")
    if history_position not in ("before", "after"):
        raise HTTPException(
            status_code=422, detail="history_position muss 'before' oder 'after' sein"
        )
    try:
        entries_in = [ExportHistoryEntryIn.model_validate(item) for item in json.loads(history)]
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"history ungültig: {exc}") from exc
    signature_entries = _parse_signatures(signatures)
    try:
        annotation_entries = json.loads(annotations)
        if not isinstance(annotation_entries, list):
            raise ValueError("eine Liste erwartet")
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"annotations ungültig: {exc}") from exc

    filename = file.filename or title
    renderer = PdfArchiveRenderer()
    if not renderer.supports(content_type=file.content_type, filename=filename):
        raise HTTPException(
            status_code=422, detail=f"Format nicht konvertierbar: {file.content_type!r}"
        )
    data = await file.read()
    try:
        converted = await renderer.render(data, filename=filename, content_type=file.content_type)
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"PDF-Konvertierung fehlgeschlagen: {exc}"
        ) from exc

    history_entries = [
        ExportHistoryEntry(happened_at=e.happened_at, actor=e.actor, action=e.action)
        for e in entries_in
    ]
    # P105-S24 (ADR 0286): the history sheet as a tagged German PDF; the old
    # untagged reportlab sheet if LibreOffice fails, so the export still works.
    try:
        history_pdf = await tagged_pdf.history_pdf(title, history_entries, signature_entries)
    except Exception as exc:  # noqa: BLE001 - any LibreOffice failure falls back
        logger.warning("Tagged history sheet failed, using the untagged one: %s", exc)
        history_pdf = render_history_pdf(title, history_entries, signature_entries)
    # P102-S3 (ADR 0275 Decision 6): annotations onto the document's own
    # pages, before the history pages shift the numbering.
    document_pdf = add_annotations(converted.data, annotation_entries)
    export_pdf = build_document_export(
        document_pdf=document_pdf,
        history_pdf=history_pdf,
        history_position=history_position,
        title=title,
    )
    return Response(content=export_pdf, media_type="application/pdf")


def _parse_signatures(signatures: str) -> list[SignatureEntry]:
    try:
        entries = [SignatureEntryIn.model_validate(item) for item in json.loads(signatures)]
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=f"signatures ungültig: {exc}") from exc
    return [SignatureEntry(**entry.model_dump()) for entry in entries]


@app.post("/render/signing-strip")
async def render_signing_strip(
    file: UploadFile = File(...),
    title: str = Form(...),
    signatures: str = Form(...),
    x_dms_principal: str = Header(default=""),
) -> Response:
    """The Zeichnungsleiste as a last page of an already-PDF document (P109-S4b,
    ADR 0293 Decision 3) - archival-service appends it to the archive copy
    of a document that circulations saw. The stored version and its
    rendition stay unchanged; without signatures the PDF comes back as is."""
    await _require_rendering_permission(x_dms_principal, access_type="write")
    entries = _parse_signatures(signatures)
    data = await file.read()
    if not entries:
        return Response(content=data, media_type="application/pdf")
    try:
        strip = await tagged_pdf.signing_strip_pdf(title, entries)
    except Exception as exc:  # noqa: BLE001 - any LibreOffice failure falls back
        logger.warning("Tagged signing strip failed, using the untagged one: %s", exc)
        strip = render_signing_strip_pdf(title, entries)
    try:
        merged = merge_sheet(data, strip, position="after", title=title)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Kein lesbares PDF: {exc}") from exc
    return Response(content=merged, media_type="application/pdf")


async def _tagged_toc(entries_with_offsets: list[tuple[str, int]]) -> bytes:
    """The folder export's table of contents, tagged (P105-S24); the untagged
    reportlab one if LibreOffice fails."""
    try:
        return await tagged_pdf.toc_pdf(entries_with_offsets)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Tagged table of contents failed, using the untagged one: %s", exc)
        return render_toc_pdf(entries_with_offsets)


@app.post("/render/export/folder")
async def render_export_folder(
    titles: list[str] = Form(...),
    files: list[UploadFile] = File(...),
    x_dms_principal: str = Header(default=""),
) -> Response:
    """Pass B of the PDF export feature (post-roadmap phase 28, ADR 0107) -
    called by document-service's folder-export job processor once per
    contained document. Each `files[i]` is expected to already be the
    output of `/render/export/document` (Pass A applied) for `titles[i]`;
    this endpoint only combines them (table of contents, bookmarks, global
    page numbering, `export_pdf.build_folder_export`) - document order is
    the caller's responsibility."""
    await _require_rendering_permission(x_dms_principal, access_type="write")
    if len(titles) != len(files):
        raise HTTPException(
            status_code=422, detail="titles und files müssen gleich viele Einträge haben"
        )
    if not titles:
        raise HTTPException(status_code=422, detail="Mindestens ein Dokument ist erforderlich")
    entries = [
        FolderExportEntry(title=title, export_pdf=await file.read())
        for title, file in zip(titles, files, strict=True)
    ]
    try:
        combined = await build_folder_export(entries, render_toc=_tagged_toc)
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"Ordner-Export konnte nicht zusammengeführt werden: {exc}"
        ) from exc
    return Response(content=combined, media_type="application/pdf")


# --- Form letters (P102-S5, ADR 0277) ------------------------------------------------

_ODT_TYPES = frozenset({"application/vnd.oasis.opendocument.text"})


async def _form_letter_docx(file: UploadFile) -> bytes:
    """The template as DOCX: an ODT goes through LibreOffice first."""
    data = await file.read()
    filename = file.filename or "vorlage.docx"
    if file.content_type in _ODT_TYPES or filename.lower().endswith(".odt"):
        try:
            return await convert_via_libreoffice(data, filename=filename, target="docx")
        except ConversionError as exc:
            raise HTTPException(status_code=422, detail=f"ODT-Vorlage nicht lesbar: {exc}") from exc
    return data


@app.post("/render/form-letter/fields")
async def form_letter_fields(
    file: UploadFile = File(...), x_dms_principal: str = Header(default="")
) -> dict:
    """The fields a template reads, or the reason it can't be used."""
    await _require_rendering_permission(x_dms_principal, access_type="write")
    try:
        return {"fields": form_letter.template_fields(await _form_letter_docx(file)), "error": None}
    except form_letter.FormLetterError as exc:
        return {"fields": [], "error": str(exc)}


@app.post("/render/form-letter")
async def render_form_letter(
    file: UploadFile = File(...),
    values: str = Form("{}"),
    output: str = Form("pdf"),
    x_dms_principal: str = Header(default=""),
) -> Response:
    """One letter: the template filled with `values` (JSON object), as PDF or
    DOCX. `X-Form-Letter-Missing` names the fields without a value
    (percent-encoded, comma-separated)."""
    await _require_rendering_permission(x_dms_principal, access_type="write")
    if output not in ("pdf", "docx"):
        raise HTTPException(status_code=422, detail="output muss 'pdf' oder 'docx' sein")
    try:
        data = json.loads(values)
        if not isinstance(data, dict):
            raise ValueError("ein Objekt erwartet")
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"values ungültig: {exc}") from exc
    try:
        rendered = form_letter.render(await _form_letter_docx(file), data)
    except form_letter.FormLetterError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    headers = {"X-Form-Letter-Missing": ",".join(quote(name) for name in rendered.missing)}
    if output == "docx":
        return Response(
            content=rendered.docx,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers=headers,
        )
    try:
        pdf = await convert_via_libreoffice(rendered.docx, filename="brief.docx")
    except ConversionError as exc:
        raise HTTPException(status_code=502, detail=f"PDF-Erzeugung fehlgeschlagen: {exc}") from exc
    # P105-S24 (ADR 0286): LibreOffice tags the letter; it gets a title (the
    # template's own, else its file name) shown in the window, and keeps its
    # language.
    pdf = tagged_pdf.finalize(pdf, title=_letter_title(rendered.docx, file.filename), lang=None)
    return Response(content=pdf, media_type="application/pdf", headers=headers)


def _letter_title(docx: bytes, filename: str | None) -> str:
    """The template's core-properties title, else its file name without the
    extension, else „Serienbrief"."""
    import io
    import re
    import zipfile

    try:
        with zipfile.ZipFile(io.BytesIO(docx)) as archive:
            core = archive.read("docProps/core.xml").decode("utf-8", errors="replace")
        match = re.search(r"<dc:title>([^<]+)</dc:title>", core)
        if match and match.group(1).strip():
            return match.group(1).strip()
    except (KeyError, zipfile.BadZipFile):
        pass
    stem = (filename or "").rsplit("/", 1)[-1].rsplit(".", 1)[0].strip()
    return stem or "Serienbrief"
