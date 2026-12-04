import asyncio
import logging
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from dms_common import (
    ActingIdentity,
    configure_logging,
    require_acting_identity,
)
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
from dms_retry import compute_backoff_seconds
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import Response
from ocr_service import metrics, migrations, repository
from ocr_service.consumer import start_consuming
from ocr_service.document_client import DocumentServiceClient
from ocr_service.models import OcrResult
from ocr_service.pipeline import process_version
from ocr_service.schemas import (
    BatchSplitOut,
    OcrConfigIn,
    OcrConfigOut,
    OcrResultOut,
    OcrResultReviewedIn,
)
from ocr_service.settings import Settings
from ocr_service.storage_client import StorageClient
from ocr_service.workflow_client import OCR_SERVICE_PRINCIPAL_ID, WorkflowServiceClient
from sqlalchemy.ext.asyncio import AsyncSession

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)

_RESOURCES_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "resources")

# Roles shipped by default with `permission-service` (4.6) - `POST
# /process-definitions` requires `admin.object_config`, same bootstrap
# pattern as migration-service's own `_ensure_config_admin_permission`
# (this service only needs the one role, not `domain-admin-users` too -
# it never calls `permission-service`'s own `POST`/`PUT /roles`).
_REQUIRED_ROLE_NAMES = ("domain-admin-config",)


def _read_resource(name: str) -> str:
    with open(os.path.join(_RESOURCES_DIR, name), encoding="utf-8") as f:
        return f.read().replace(
            "__SELF_BASE_URL__", settings.self_address or "http://localhost:8000"
        )


async def _bootstrap_review_workflow() -> int | None:
    """Grant and review definition at startup, retried with backoff (P95-S1):
    a permission- or workflow-service that is briefly unreachable at this
    moment (a restart, a rolling update, a test run stopping it) crashed the
    whole service before, and with no restart policy it stayed down. Gives
    up after ~2 minutes, so a real misconfiguration still fails visibly.

    P105-S56 (first real install, kind): a `403` is no outage but
    workflow-service refusing writes - read-only without a licence (demo
    mode, concept 9.3). The service then starts without the definition
    (`None`, OCR runs, no review tasks) and `_review_workflow_retry_loop`
    registers it once writes are allowed; before, it crashed in a loop on
    every fresh installation."""
    attempt = 0
    while True:
        attempt += 1
        try:
            await _ensure_review_workflow_permission()
            return await app.state.workflow_client.ensure_process_definition(
                name="ocr_review", bpmn_xml=_read_resource("ocr_review.bpmn")
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 403:
                logger.warning(
                    "ocr_review_workflow_not_writable",
                    extra={"detail": exc.response.text[:200]},
                )
                return None
            if attempt >= 8:
                raise
            await _bootstrap_backoff(attempt)
        except httpx.HTTPError:
            if attempt >= 8:
                raise
            await _bootstrap_backoff(attempt)


async def _bootstrap_backoff(attempt: int) -> None:
    # At least a second between tries; full-jitter above that.
    delay = 1.0 + compute_backoff_seconds(attempt - 1, base=1.0, cap=30.0)
    logger.warning(
        "ocr_review_bootstrap_retry",
        extra={"attempt": attempt, "retry_in_seconds": round(delay, 1)},
        exc_info=True,
    )
    await asyncio.sleep(delay)


async def _review_workflow_retry_loop(interval_seconds: float) -> None:
    """Registers the review definition later when start-up couldn't
    (P105-S56): every `interval_seconds` until it succeeds, e.g. once a
    licence is installed. The consumer reads the id per event."""
    while app.state.ocr_review_definition_id is None:
        await asyncio.sleep(interval_seconds)
        try:
            app.state.ocr_review_definition_id = await _bootstrap_review_workflow()
        except httpx.HTTPError:
            logger.warning("ocr_review_bootstrap_later_failed", exc_info=True)
    logger.info(
        "ocr_review_workflow_registered",
        extra={"definition_id": app.state.ocr_review_definition_id},
    )


async def _ensure_review_workflow_permission() -> None:
    """Bootstrap instead of manual admin preparation (same pattern/rationale
    as migration-service's `_ensure_config_admin_permission`): idempotently
    self-assigns `domain-admin-config` to this service's own technical
    principal, so `WorkflowServiceClient.ensure_process_definition` below
    can actually succeed on a fresh installation."""
    async with httpx.AsyncClient(
        base_url=settings.permission_service_base_url, timeout=10.0
    ) as client:
        roles = (await client.get("/roles")).json()
        existing = (
            await client.get("/role-assignments", params={"principal_id": OCR_SERVICE_PRINCIPAL_ID})
        ).json()
        existing_role_ids = {a["role_id"] for a in existing}
        for role_name in _REQUIRED_ROLE_NAMES:
            role = next((r for r in roles if r["name"] == role_name), None)
            if role is None:
                logger.warning("ocr_service_domain_admin_role_missing: %r", role_name)
                continue
            if role["id"] in existing_role_ids:
                continue
            response = await client.post(
                "/role-assignments",
                json={
                    "principal_type": "service",
                    "principal_id": OCR_SERVICE_PRINCIPAL_ID,
                    "role_id": role["id"],
                    "resource_id": "root",
                },
            )
            response.raise_for_status()


async def _run_retry_tick(session_factory) -> None:
    """A single pass over the due OCR retry attempts (Post-Roadmap Phase 20
    Session 4, ADR 0080) - factored out of `_ocr_retry_poll_loop` so a tick
    is testable in isolation. Calls `pipeline.process_version` again (not
    just a sub-step) - there is only ONE authoritative result per version, a
    re-run is idempotent (`upsert_ocr_result` overwrites the same row)."""
    async with session_factory() as session:
        due = await repository.list_due_for_retry(session)
    for stale in due:
        async with session_factory() as session:
            fresh = await session.get(OcrResult, stale.id)
            if fresh is None or fresh.status != "failed":
                continue  # handled differently in the meantime (e.g. manual retry)
        await process_version(
            fresh.document_id,
            fresh.version_number,
            session_factory=session_factory,
            document_client=app.state.document_client,
            storage=app.state.storage,
            publish_event=publish_event,
            max_attempts=settings.max_ocr_attempts,
            workflow_client=app.state.workflow_client,
            review_process_definition_id=app.state.ocr_review_definition_id,
        )


async def _ocr_retry_poll_loop(session_factory) -> None:
    """Retries failed OCR processing (Post-Roadmap Phase 20 Session 4, ADR
    0080) - the first attempt stays synchronous in the NATS handler, only
    the RETRY runs asynchronously in this dedicated poll loop. Same idiom
    as notification-service's `_notification_retry_poll_loop`. Since
    Post-Roadmap Phase 44 Session 3 (4.8, ADR 0164): skips the whole tick
    while maintenance mode is active - a retry is exactly the kind of
    write an emergency lockdown exists to stop, and this loop runs with
    zero gateway involvement (ADR 0152's "Category B"). Check lives
    inside the existing `try` (not before it) so a transient
    `permission-service` error is isolated the same way any other tick
    error already is, instead of killing the whole background task."""
    while True:
        try:
            if await app.state.permission_client.is_maintenance_active():
                await asyncio.sleep(settings.ocr_retry_poll_interval_seconds)
                continue
            await _run_retry_tick(session_factory)
        except Exception:
            logger.exception(
                "OCR-Retry-Poll-Tick fehlgeschlagen - wird beim naechsten Tick erneut versucht."
            )
        await asyncio.sleep(settings.ocr_retry_poll_interval_seconds)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    # Schema migrations (P105-S55, ADR 0260): applied once, journaled,
    # under an advisory lock; `migrations.py` holds the steps.
    app.state.schema = (await migrations.build_runner(engine).run()).as_dict()
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    app.state.document_client = DocumentServiceClient(settings.document_service_base_url)
    app.state.storage = StorageClient(settings.storage_service_base_url)
    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)
    app.state.workflow_client = WorkflowServiceClient(settings.workflow_service_base_url)

    app.state.ocr_review_definition_id = await _bootstrap_review_workflow()

    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    # Pure consumer of other streams (`document.>`, ensure_stream=False) and
    # its own producer client (own stream "ocr") kept separate, as with
    # rendering-service - a producer must create its own stream, see ADR
    # 0001.
    event_bus = NatsEventBusClient(settings.nats_url, ensure_stream=False)
    await event_bus.connect()
    app.state.event_bus = event_bus

    publisher = NatsEventBusClient(settings.nats_url, stream="ocr", ensure_stream=True)
    await publisher.connect()
    app.state.publisher = publisher

    await start_consuming(
        event_bus,
        settings.document_subjects,
        session_factory=app.state.session_factory,
        document_client=app.state.document_client,
        storage=app.state.storage,
        publish_event=publish_event,
        max_attempts=settings.max_ocr_attempts,
        workflow_client=app.state.workflow_client,
        review_process_definition_id=lambda: app.state.ocr_review_definition_id,
    )

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("ocr-service"),
        sensors=sensor_registry.declarations(),
    )

    retry_poll_task = asyncio.create_task(_ocr_retry_poll_loop(app.state.session_factory))
    review_retry_task = asyncio.create_task(
        _review_workflow_retry_loop(settings.review_workflow_retry_seconds)
    )

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis, exc_info=True)

    yield

    retry_poll_task.cancel()
    await bounded_shutdown_step("task retry_poll_task", retry_poll_task)
    review_retry_task.cancel()
    await bounded_shutdown_step("task review_retry_task", review_retry_task)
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
    await bounded_shutdown_step(
        "app.state.permission_client.close", app.state.permission_client.close()
    )
    await bounded_shutdown_step(
        "app.state.workflow_client.close", app.state.workflow_client.close()
    )
    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name, version=component_version("ocr-service"), lifespan=lifespan
)
setup_observability(app, settings)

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
    event_type: str,
    subject: str,
    payload: dict,
    actor: str | None = None,
    on_behalf_of: str | None = None,
) -> None:
    """`on_behalf_of` (P85-S3, ADR 0240): the person a service acted for -
    then `actor` is the service, as for delegations."""
    event = Event(
        on_behalf_of=on_behalf_of,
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


async def _require_ocr_permission(x_dms_principal: str, *, access_type: str) -> None:
    """RBAC (Post-Roadmap Phase 19 Session 8, ADR 0073) - ocr-service
    previously had NO permission check at all. Checks `ocr.read`/`ocr.write`
    on the root resource (`root`) - ocr-service registers no resource tree
    nodes of its own. The "everyone" group (ADR 0067) grants both by
    default - preserves the previous de-facto-open behavior, but makes it
    admin-editable."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    permission = "ocr.read" if access_type == "read" else "ocr.write"
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=PermissionServiceClient.ROOT_RESOURCE_ID,
        permission=permission,
        access_type=access_type,
    )
    if not allowed:
        raise HTTPException(status_code=403, detail=f"Fehlende Berechtigung {permission!r}")


async def _require_ocr_document_permission(
    x_dms_principal: str, document_id: str, *, access_type: str
) -> None:
    """RBAC (Phase 60 Session 1) - unlike `_require_ocr_permission` above
    (a coarse, "everyone"-granted `ocr.read`/`.write` check on the root
    resource), the OCR-result endpoints below operate on a real, persisted
    `OcrResult` tied to a real `document_id` - checking only the coarse
    capability let anyone read/retry ANY OCR result regardless of the
    underlying document's own per-document ACL. Mirrors `rendering_service.
    main._require_rendition_document_permission`'s own fix for the
    identical bug shape verbatim - checks the SAME `document.read`/`.write`
    capability against the SAME per-document `ResourceNode`
    `document-service` already anchors the source document to (ADR 0144/
    0154), not a new ocr-specific resource type. Callers resolve `404`
    (unknown OCR result) themselves first, fetching the row to learn its
    `document_id` before this check can even run - same ordering
    convention as `document-service`'s own `_require_document_permission`."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    permission = "document.read" if access_type == "read" else "document.write"
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=document_id,
        permission=permission,
        access_type=access_type,
    )
    if not allowed:
        raise HTTPException(status_code=403, detail=f"Fehlende Berechtigung {permission!r}")


@app.get("/config", response_model=OcrConfigOut)
async def get_config(
    x_dms_principal: str = Header(default=""), session: AsyncSession = Depends(get_session)
) -> OcrConfigOut:
    await _require_ocr_permission(x_dms_principal, access_type="read")
    config = await repository.get_config(session)
    await session.commit()
    return config


@app.put("/config", response_model=OcrConfigOut)
async def put_config(
    body: OcrConfigIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> OcrConfigOut:
    await _require_ocr_permission(x_dms_principal, access_type="write")
    config = await repository.update_config(
        session,
        max_word_count=body.max_word_count,
        batch_size=body.batch_size,
        allowed_content_types=body.allowed_content_types,
    )
    await session.commit()
    return config


@app.get("/batch-splits/{document_id}", response_model=BatchSplitOut)
async def get_batch_split(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> BatchSplitOut:
    """How a batch scan was split (P103-S2b, ADR 0281); 404 while nothing was
    recorded yet (not a batch scan, or the event isn't through yet)."""
    await _require_ocr_document_permission(x_dms_principal, document_id, access_type="read")
    record = await repository.get_batch_split(session, document_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Kein Stapelscan zu diesem Dokument")
    return record


@app.get("/ocr-results", response_model=list[OcrResultOut])
async def list_ocr_results(
    document_id: str | None = None,
    version_number: int | None = None,
    status: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[OcrResultOut]:
    """``document_id`` has been optional since Post-Roadmap Phase 20
    Session 7 - without it (typically combined with ``status``), this
    returns a cross-document list, the basis for the new admin UI view of
    permanently failed OCR results. **Since Phase 60 Session 1**: with a
    `document_id`, checks the caller's own `document.read` on it instead
    of only the coarse `ocr.read` - the cross-document listing (no
    `document_id`) keeps the coarse check, same as `rendering_service.
    main.list_renditions`'s identical conditional shape."""
    if document_id:
        await _require_ocr_document_permission(x_dms_principal, document_id, access_type="read")
    else:
        await _require_ocr_permission(x_dms_principal, access_type="read")
    return await repository.list_ocr_results(
        session, document_id=document_id, version_number=version_number, status=status
    )


@app.get("/ocr-results/{ocr_result_id}", response_model=OcrResultOut)
async def get_ocr_result(
    ocr_result_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> OcrResultOut:
    try:
        result = await repository.get_ocr_result(session, ocr_result_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_ocr_document_permission(x_dms_principal, result.document_id, access_type="read")
    return result


@app.post("/ocr-results/{ocr_result_id}/retry", response_model=OcrResultOut)
async def retry_ocr_result(
    ocr_result_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> OcrResultOut:
    """Manual restart of a permanently failed OCR run (Post-Roadmap Phase 20
    Session 4, ADR 0080) - only makes sense for `failed_permanent` (409
    otherwise); immediately makes a new synchronous attempt instead of
    waiting for the next poll tick."""
    try:
        result = await repository.get_ocr_result(session, ocr_result_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_ocr_document_permission(x_dms_principal, result.document_id, access_type="write")
    if result.status != "failed_permanent":
        raise HTTPException(
            status_code=409,
            detail=(
                f"OCR-Ergebnis hat Status {result.status!r}, nur 'failed_permanent' "
                "kann erneut versucht werden"
            ),
        )
    document_id, version_number = result.document_id, result.version_number
    await repository.reset_for_retry(session, result)
    await session.commit()
    await process_version(
        document_id,
        version_number,
        session_factory=app.state.session_factory,
        document_client=app.state.document_client,
        storage=app.state.storage,
        publish_event=publish_event,
        max_attempts=settings.max_ocr_attempts,
        workflow_client=app.state.workflow_client,
        review_process_definition_id=app.state.ocr_review_definition_id,
    )
    # Fresh session instead of the `session` above (whose identity map would
    # otherwise return the now-stale instance loaded BEFORE `process_version`
    # - `process_version` commits via its own, separate sessions).
    async with app.state.session_factory() as fresh_session:
        return await repository.get_ocr_result(fresh_session, ocr_result_id)


@app.get("/ocr-results/{ocr_result_id}/page-image")
async def download_page_image(
    ocr_result_id: str,
    page_number: int = 1,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> Response:
    try:
        result = await repository.get_ocr_result(session, ocr_result_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_ocr_document_permission(x_dms_principal, result.document_id, access_type="read")
    if result.page_image_storage_key is None:
        raise HTTPException(
            status_code=409,
            detail="Kein eigenständiges Seitenbild für dieses Ergebnis "
            "(Rasterbild - siehe rendering-service-Thumbnail)",
        )
    if page_number < 1 or page_number > len(result.pages):
        raise HTTPException(status_code=404, detail=f"Seite {page_number} existiert nicht")
    # `page_image_storage_key` has been a prefix without a page suffix since
    # the multi-page bugfix, see `pipeline.process_version`.
    data = await app.state.storage.download(f"{result.page_image_storage_key}-{page_number}.png")
    return Response(content=data, media_type="image/png")


@app.post("/ocr-results/{ocr_result_id}/reviewed", response_model=OcrResultOut)
async def mark_ocr_result_reviewed(
    ocr_result_id: str,
    body: OcrResultReviewedIn,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> OcrResultOut:
    """Connector-call callback from the `ocr_review.bpmn` review workflow
    (Phase 45 Session 3) - fires once a human completes the Manual Task.
    Not permission-gated (a connector-call target, same precedent as
    migration-service's `/transfers/{id}/steps/*`). Since P85-S3 (ADR 0240)
    the reviewer is the acting identity: workflow-service calls as itself,
    on behalf of the person who completed the review task
    (`X-DMS-On-Behalf-Of`); the former `reviewed_by` body field was removed in P85-S5. Without any
    principal the call is a 401 - workflow-service has sent one since
    ADR 0173."""
    reviewed_by = identity.actor
    try:
        result = await repository.get_ocr_result(session, ocr_result_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if result.status != "needs_review":
        raise HTTPException(
            status_code=409,
            detail=f"OCR-Ergebnis hat Status {result.status!r}, nur 'needs_review' kann "
            "als geprüft markiert werden",
        )
    await repository.mark_reviewed(session, result, reviewed_by=reviewed_by)
    await session.commit()
    await publish_event(
        "ocr.reviewed",
        result.document_id,
        {
            "version_number": result.version_number,
            "ocr_result_id": result.id,
            "reviewed_by": reviewed_by,
        },
        actor=identity.principal,
        on_behalf_of=identity.on_behalf_of,
    )
    return result
