import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Literal

import dms_xdomea
import httpx
from dms_common import configure_logging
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
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Response, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from archival_service import (
    browse,
    case_pipeline,
    crypto,
    general_export,
    general_import,
    key_rotation,
    metrics,
    migrations,
    pipeline,
    repository,
    xdomea,
)
from archival_service.approval_client import ApprovalClient
from archival_service.aussonderung import abgabe as aussonderung_abgabe
from archival_service.aussonderung import approvals as aussonderung_approvals
from archival_service.aussonderung import service as aussonderung_service
from archival_service.aussonderung.api import router as aussonderung_router
from archival_service.clients import (
    CaseClient,
    ContactClient,
    DocumentClient,
    FolderClient,
    ObjectTypeClient,
    RenderingClient,
    SignatureClient,
    StorageClient,
    WorkflowClient,
)
from archival_service.keystore import EnvKeyStore, KeyNotFoundError
from archival_service.preservation import consumer as preservation_consumer
from archival_service.preservation import service as preservation_service
from archival_service.preservation.api import router as preservation_router
from archival_service.schemas import (
    ArchivalTransferOut,
    CaseArchivalTransferOut,
    CaseDestructionOut,
    ReleasedItemOut,
    XdomeaImportResultOut,
    XJustizImportResultOut,
)
from archival_service.settings import Settings

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)


class _SkipCaseDestruction(Exception):
    """Cases go to the Aussonderung while an archive is configured."""


async def _archival_poll_loop(session_factory) -> None:
    """Due-date poll for records disposal/dehydration (5.6) - the same
    idiom as document-service's `_retention_poll_loop`/reporting-service's
    `_report_schedule_poll_loop`: two independent phases per run, an error
    in one phase does not abort the loop. Since Post-Roadmap Phase 44
    Session 3 (4.8, ADR 0164): skips the whole tick while maintenance mode
    is active - disposal/dehydration are exactly the kind of "scheduled
    job" a lockdown is meant to pause, and this loop runs with zero
    gateway involvement ever (ADR 0152's "Category B"). This loop has no
    single enclosing `try` (three independent phases, each isolated on
    its own) - the check gets its own try/except instead, failing OPEN
    (proceeds with the tick) on error, same principle the gateway's own
    maintenance check already uses (ADR 0024) rather than letting a
    transient `permission-service` error silently skip every phase.
    P71-S4: a short delay before the first tick only (`Settings.
    archival_poll_initial_delay_seconds`, see its own docstring) - closes
    the `tests/test_api.py` `client`-fixture race this loop's task
    otherwise has against that fixture's own mock-patching step."""
    await asyncio.sleep(settings.archival_poll_initial_delay_seconds)
    while True:
        try:
            skip_tick = await app.state.permission_client.is_maintenance_active()
        except Exception:
            logger.exception("Wartungsmodus-Check fehlgeschlagen - Tick wird trotzdem ausgefuehrt.")
            skip_tick = False
        if skip_tick:
            await asyncio.sleep(settings.archival_poll_interval_seconds)
            continue

        try:
            await pipeline.run_active_transfers_tick(
                session_factory,
                document_client=app.state.document_client,
                rendering_client=app.state.rendering_client,
                object_type_client=app.state.object_type_client,
                storage_client=app.state.storage_client,
                keystore=app.state.keystore,
                max_attempts=settings.max_archival_attempts,
                workflow_client=app.state.workflow_client,
            )
        except Exception:
            logger.exception(
                "Aussonderungs-Poll-Tick fehlgeschlagen - wird beim naechsten Tick erneut versucht."
            )

        try:
            await pipeline.run_dehydration_tick(
                session_factory,
                document_client=app.state.document_client,
                storage_client=app.state.storage_client,
                delay_days=settings.dehydration_delay_days,
            )
        except Exception:
            logger.exception(
                "Dehydrierungs-Poll-Tick fehlgeschlagen - wird beim naechsten Tick erneut versucht."
            )

        try:
            case_config = await app.state.case_client.get_archival_config()
            await case_pipeline.run_case_transfers_tick(
                session_factory,
                case_client=app.state.case_client,
                document_client=app.state.document_client,
                storage_client=app.state.storage_client,
                keystore=app.state.keystore,
                encryption_enabled=case_config.get("archive_encryption_enabled", False),
                max_attempts=settings.max_archival_attempts,
            )
        except Exception:
            logger.exception(
                "Umlaufmappen-Aussonderungs-Poll-Tick fehlgeschlagen (5.6, seit P7-S3b) - "
                "wird beim naechsten Tick erneut versucht."
            )

        # P105-S14 (ADR 0285): the Aussonderung to the competent archive -
        # tells folder-/document-service whether to hand due objects over,
        # reads the exchange folder, offers on schedule, deletes after the
        # archive's answers.
        aussonderung_active = False
        try:
            async with session_factory() as session:
                aussonderung_active = await aussonderung_service.is_active(session)
            await aussonderung_service.run_tick(aussonderung_service.runtime_from_state(app.state))
        except Exception:
            logger.exception("Aussonderungs-Tick fehlgeschlagen - nächster Versuch folgt.")

        # P89-S2 (ADR 0235): destruction of cases whose retention ran out -
        # not while an archive is configured: then due cases are offered.
        try:
            if aussonderung_active:
                raise _SkipCaseDestruction
            await case_pipeline.run_case_destructions_tick(
                session_factory,
                case_client=app.state.case_client,
                max_attempts=settings.max_archival_attempts,
            )
        except _SkipCaseDestruction:
            pass
        except Exception:
            logger.exception(
                "Umlaufmappen-Vernichtungs-Tick fehlgeschlagen - "
                "wird beim naechsten Tick erneut versucht."
            )

        await asyncio.sleep(settings.archival_poll_interval_seconds)


async def _preservation_loop() -> None:
    """Works off the preservation queue (P104-S2, ADR 0279): queued
    versions, retries that are due, deletions. Its own short interval,
    independent of the hourly disposal loop; skips while maintenance mode
    is on, like that loop."""
    await asyncio.sleep(settings.archival_poll_initial_delay_seconds)
    while True:
        try:
            if not await app.state.permission_client.is_maintenance_active():
                await preservation_service.run_tick(
                    preservation_service.runtime_from_state(app.state)
                )
        except Exception:
            logger.exception("Beweiswerterhaltungs-Tick fehlgeschlagen - nächster Tick folgt.")
        await asyncio.sleep(settings.preservation_poll_interval_seconds)


async def publish_event(
    event_type: str, subject: str, payload: dict, actor: str | None = None
) -> None:
    """Events of this service (since P104-S2): `archival.preservation.*`
    and, since P105-S14, `archival.aussonderung.*` for the audit trail."""
    event = Event(
        event_type=event_type,
        service_name=settings.service_name,
        subject=subject,
        payload=payload,
        actor=actor or "system:archival-service",
    )
    await app.state.event_bus.publish(event_type, event.to_bytes())


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    # Schema migrations (P105-S55, ADR 0260): applied once, journaled,
    # under an advisory lock; `migrations.py` holds the steps.
    app.state.schema = (await migrations.build_runner(engine).run()).as_dict()
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    app.state.document_client = DocumentClient(settings.document_service_base_url)
    app.state.rendering_client = RenderingClient(settings.rendering_service_base_url)
    app.state.workflow_client = WorkflowClient(settings.workflow_service_base_url)
    app.state.storage_client = StorageClient(settings.storage_service_base_url)
    app.state.object_type_client = ObjectTypeClient(settings.object_type_service_base_url)
    app.state.case_client = CaseClient(settings.case_service_base_url)
    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)
    # Four-eyes option for the Aussonderung configuration (P107-S2, ADR 0291).
    app.state.approval_client = ApprovalClient(settings.permission_service_base_url)
    app.state.keystore = EnvKeyStore(
        settings.archive_encryption_key,
        keys=settings.archive_encryption_keys,
        keys_file=settings.archive_encryption_keys_file,
        current_key_id=settings.archive_encryption_current_key,
    )
    app.state.signature_client = SignatureClient(settings.signature_service_base_url)
    app.state.preservation_max_attempts = settings.preservation_max_attempts
    app.state.preservation_overdue_hours = settings.preservation_overdue_hours
    app.state.archive_retrieval_role = settings.archive_retrieval_role
    # Aussonderung to the competent archive (P105-S14, ADR 0285).
    app.state.folder_client = FolderClient(settings.folder_service_base_url)
    # P108-S5b (ADR 0292): the Beteiligte of a handed-over record.
    app.state.contact_client = ContactClient(settings.contact_service_base_url)
    app.state.paper_location_value_list = settings.paper_location_value_list
    app.state.aussonderung_work_dir = settings.aussonderung_work_dir
    app.state.xdomea_exchange_dir = settings.xdomea_exchange_dir
    app.state.product_version = component_version("archival-service")

    # Events (P104-S2): a producer stream "archival" for the audit trail and
    # a consumer for the preservation triggers. Off in the unit tests.
    event_bus = consumer_bus = None
    if settings.preservation_events_enabled:
        event_bus = NatsEventBusClient(settings.nats_url, stream="archival")
        await event_bus.connect()
        app.state.event_bus = event_bus
        app.state.publish_event = publish_event
        app.state.publish_aussonderung = lambda event_type, payload, actor=None: publish_event(
            event_type, payload.get("run_id") or "", payload, actor
        )
        consumer_bus = NatsEventBusClient(settings.nats_url, ensure_stream=False)
        await consumer_bus.connect()
        await preservation_consumer.start_consuming(
            consumer_bus, lambda: preservation_service.runtime_from_state(app.state)
        )
        await aussonderung_approvals.start_consuming(
            consumer_bus, lambda: aussonderung_service.runtime_from_state(app.state)
        )

    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("archival-service"),
        sensors=sensor_registry.declarations(),
    )

    poll_task = asyncio.create_task(_archival_poll_loop(app.state.session_factory))
    preservation_task = asyncio.create_task(_preservation_loop())

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis, exc_info=True)

    yield

    poll_task.cancel()
    await bounded_shutdown_step("task poll_task", poll_task)
    preservation_task.cancel()
    await bounded_shutdown_step("task preservation_task", preservation_task)
    for bus_name, bus in (("consumer_bus", consumer_bus), ("event_bus", event_bus)):
        if bus is not None:
            await bounded_shutdown_step(f"{bus_name}.close", bus.close())
    await bounded_shutdown_step(
        "app.state.signature_client.close", app.state.signature_client.close()
    )
    await bounded_shutdown_step(
        "app.state.approval_client.close", app.state.approval_client.close()
    )
    sensor_config_proxy.unbind()
    await bounded_shutdown_step(
        "app.state.sensor_config_client.stop", app.state.sensor_config_client.stop()
    )
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    await bounded_shutdown_step(
        "app.state.document_client.close", app.state.document_client.close()
    )
    await bounded_shutdown_step("app.state.folder_client.close", app.state.folder_client.close())
    await bounded_shutdown_step("app.state.contact_client.close", app.state.contact_client.close())
    await bounded_shutdown_step(
        "app.state.rendering_client.close", app.state.rendering_client.close()
    )
    await bounded_shutdown_step("app.state.storage_client.close", app.state.storage_client.close())
    await bounded_shutdown_step(
        "app.state.workflow_client.close", app.state.workflow_client.close()
    )
    await bounded_shutdown_step(
        "app.state.object_type_client.close", app.state.object_type_client.close()
    )
    await bounded_shutdown_step("app.state.case_client.close", app.state.case_client.close())
    await bounded_shutdown_step(
        "app.state.permission_client.close", app.state.permission_client.close()
    )
    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name, version=component_version("archival-service"), lifespan=lifespan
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
# Evidence-preserving storage via a TR-ESOR middleware (P104-S1, ADR 0279).
app.include_router(preservation_router)
app.include_router(aussonderung_router)
app.include_router(aussonderung_abgabe.router)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with app.state.session_factory() as session:
        yield session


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


async def _require_archival_permission(x_dms_principal: str, *, access_type: str) -> None:
    """RBAC (Post-Roadmap Phase 19 Session 7, ADR 0072) - archival-service
    previously had NO general permission check at all, only the separate,
    narrower `archive_retrieval_role` gate (X-DMS-Roles) for retrieval/
    records-disposal access area/package download (5.6, "decryption only
    for authorized roles") - this gate remains UNCHANGED; the RBAC check
    here is additive, not a replacement, exactly as with case-service
    (ADR 0070). Checks `archival.read`/`archival.write` on the root
    resource (`root`) - archival-service does not register its own
    resource tree nodes. The "everyone" group (ADR 0067) grants both
    permissions by default - preserves the previous de-facto-open behavior
    while making it admin-editable."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    permission = "archival.read" if access_type == "read" else "archival.write"
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=PermissionServiceClient.ROOT_RESOURCE_ID,
        permission=permission,
        access_type=access_type,
    )
    if not allowed:
        raise HTTPException(status_code=403, detail=f"Fehlende Berechtigung {permission!r}")


@app.get("/archival-transfers", response_model=list[ArchivalTransferOut])
async def list_archival_transfers(
    status: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[ArchivalTransferOut]:
    await _require_archival_permission(x_dms_principal, access_type="read")
    return await repository.list_transfers(session, status=status)


@app.get("/archival-transfers/{transfer_id}", response_model=ArchivalTransferOut)
async def get_archival_transfer(
    transfer_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ArchivalTransferOut:
    await _require_archival_permission(x_dms_principal, access_type="read")
    try:
        return await repository.get_transfer(session, transfer_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/archival-transfers/{transfer_id}/retry", response_model=ArchivalTransferOut)
async def retry_archival_transfer(
    transfer_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ArchivalTransferOut:
    """Manual restart of a permanently failed transfer (Post-Roadmap Phase
    20 Session 2, ADR 0078) - only meaningful for `failed_permanent` (409
    otherwise; a still-active or already-completed transfer doesn't need a
    manual restart)."""
    await _require_archival_permission(x_dms_principal, access_type="write")
    try:
        transfer = await repository.get_transfer(session, transfer_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if transfer.status != "failed_permanent":
        raise HTTPException(
            status_code=409,
            detail=(
                f"Transfer hat Status {transfer.status!r}, nur 'failed_permanent' "
                "kann erneut versucht werden"
            ),
        )
    await repository.reset_for_retry(session, transfer)
    await session.commit()
    return transfer


def _evidence_lookup():
    """The TR-ESOR evidence of a version for the export packages (P104-S3)."""

    async def lookup(document_id: str, version_number: int) -> list[tuple[str, bytes]]:
        async with app.state.session_factory() as session:
            return await preservation_service.evidence_files(session, document_id, version_number)

    return lookup


async def _decrypt_if_needed(transfer, data: bytes) -> bytes:
    if not transfer.encrypted:
        return data
    try:
        # P107-S4: the key the copy names (headerless: the former key).
        return crypto.open_(data, app.state.keystore)
    except KeyNotFoundError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except crypto.DecryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


async def _content_from_preservation(
    session: AsyncSession, document_id: str, version_number: int, cause: Exception
) -> bytes:
    """Fallback of the retrieval (P104-S3): the version from the TR-ESOR
    middleware. `502` with both reasons when that isn't possible either."""
    record = await preservation_service.preserved_record(session, document_id, version_number)
    if record is None:
        raise HTTPException(
            status_code=502, detail=f"Archivkopie nicht lesbar ({cause}); keine TR-ESOR-Fassung"
        ) from cause
    config = await preservation_service.get_config(session)
    try:
        return await preservation_service.middleware_content(
            record, preservation_service.runtime_from_state(app.state), config
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Archivkopie nicht lesbar ({cause}); TR-ESOR-Fassung auch nicht ({exc})",
        ) from exc


@app.post("/archival-transfers/{transfer_id}/retrieve", response_model=ArchivalTransferOut)
async def retrieve_archival_transfer(
    transfer_id: str,
    x_dms_principal: str = Header(default=""),
    x_dms_roles: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ArchivalTransferOut:
    """Retrieval (5.6, literal concept requirement: "a separate, likewise
    audited process with decryption only for authorized roles") - writes
    the decrypted archive content back to the live targets under exactly
    the same storage key as the current version, so that the regular
    `document-service` download path continues to work unchanged
    afterward."""
    await _require_archival_permission(x_dms_principal, access_type="write")
    roles = {role.strip() for role in x_dms_roles.split(",") if role.strip()}
    if settings.archive_retrieval_role not in roles:
        raise HTTPException(
            status_code=403,
            detail=f"Rolle {settings.archive_retrieval_role!r} erforderlich für die Rückholung",
        )
    try:
        transfer = await repository.get_transfer(session, transfer_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if transfer.status not in ("released", "dehydrated"):
        raise HTTPException(
            status_code=409,
            detail=f"Transfer hat Status {transfer.status!r} - keine Archivkopie zum Zurückholen",
        )

    document = await app.state.document_client.get_document(transfer.document_id)
    try:
        data = await app.state.storage_client.download_archive_copy(transfer.storage_object_key)
    except httpx.HTTPError as exc:
        # P104-S3 (ADR 0279): the archive copy is gone - fetch the version from
        # the TR-ESOR middleware if it holds it, checked against the hash
        # recorded at submission. Its content is never encrypted.
        data = await _content_from_preservation(
            session, transfer.document_id, document["current_version_number"], exc
        )
    else:
        data = await _decrypt_if_needed(transfer, data)

    version = await app.state.document_client.get_version(
        transfer.document_id, document["current_version_number"]
    )
    await app.state.storage_client.upload(
        version["storage_object_key"], data, version["content_type"] or "application/octet-stream"
    )
    await app.state.document_client.mark_rehydrated(transfer.document_id)

    now = datetime.now(UTC)
    await repository.update_status(
        session,
        transfer,
        status="released",
        released_at=now,
        dehydrated_at=None,
        rehydrated_at=now,
    )
    await session.commit()
    return transfer


@app.get("/released-items", response_model=list[ReleasedItemOut])
async def list_released_items(
    q: str | None = None,
    x_dms_principal: str = Header(default=""),
    x_dms_roles: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    """Records disposal access area (2.5/5.6, P15-S5) - a searchable view
    of documents/circulation folders that have already been disposed of but
    are still within the transition period, instead of making them
    findable only indirectly via audit-trail references (concept 5.6,
    literally). A pure filtered view onto the already-existing `released`
    state machine - no new data store. Same role gate as retrieval
    (`archive_retrieval_role`) - concept 2.5 names "the same roles ...
    additionally possibly a dedicated archive/registry role" for this
    special area; the already-existing retrieval role covers exactly this
    case, without introducing a second, redundant setting."""
    await _require_archival_permission(x_dms_principal, access_type="read")
    roles = {role.strip() for role in x_dms_roles.split(",") if role.strip()}
    if settings.archive_retrieval_role not in roles:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Rolle {settings.archive_retrieval_role!r} erforderlich für den "
                "Aussonderungs-Zugriffsbereich"
            ),
        )
    document_transfers = await repository.list_transfers(session, status="released")
    case_transfers = await repository.list_case_transfers(session, status="released")
    return await browse.build_released_items(
        document_transfers,
        case_transfers,
        document_client=app.state.document_client,
        case_client=app.state.case_client,
        dehydration_delay_days=settings.dehydration_delay_days,
        query=q,
    )


@app.get("/case-archival-transfers", response_model=list[CaseArchivalTransferOut])
async def list_case_archival_transfers(
    status: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[CaseArchivalTransferOut]:
    await _require_archival_permission(x_dms_principal, access_type="read")
    return await repository.list_case_transfers(session, status=status)


@app.get("/case-archival-transfers/{transfer_id}", response_model=CaseArchivalTransferOut)
async def get_case_archival_transfer(
    transfer_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> CaseArchivalTransferOut:
    await _require_archival_permission(x_dms_principal, access_type="read")
    try:
        return await repository.get_case_transfer(session, transfer_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/case-archival-transfers/{transfer_id}/retry", response_model=CaseArchivalTransferOut)
async def retry_case_archival_transfer(
    transfer_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> CaseArchivalTransferOut:
    """Case counterpart to `retry_archival_transfer` above (Post-Roadmap
    Phase 20 Session 2, ADR 0078)."""
    await _require_archival_permission(x_dms_principal, access_type="write")
    try:
        transfer = await repository.get_case_transfer(session, transfer_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if transfer.status != "failed_permanent":
        raise HTTPException(
            status_code=409,
            detail=(
                f"Transfer hat Status {transfer.status!r}, nur 'failed_permanent' "
                "kann erneut versucht werden"
            ),
        )
    await repository.reset_for_retry(session, transfer)
    await session.commit()
    return transfer


@app.get("/case-destructions", response_model=list[CaseDestructionOut])
async def list_case_destructions(
    status: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[CaseDestructionOut]:
    """P89-S2: the destruction pipeline's runs - what is waiting, blocked by a
    records quarantine, cancelled or done. The destruction itself is recorded
    in case-service's deletion register."""
    await _require_archival_permission(x_dms_principal, access_type="read")
    return await repository.list_case_destructions(session, status=status)


@app.post("/case-destructions/{destruction_id}/retry", response_model=CaseDestructionOut)
async def retry_case_destruction(
    destruction_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> CaseDestructionOut:
    """Restarts a `failed_permanent` run, like the transfer retries (ADR 0078).
    A blocked run needs no retry: it is tried every tick."""
    await _require_archival_permission(x_dms_principal, access_type="write")
    try:
        destruction = await repository.get_case_destruction(session, destruction_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if destruction.status != "failed_permanent":
        raise HTTPException(
            status_code=409,
            detail=(
                f"Vernichtungslauf hat Status {destruction.status!r}, nur 'failed_permanent' "
                "kann erneut versucht werden"
            ),
        )
    await repository.reset_for_retry(session, destruction)
    await session.commit()
    return destruction


@app.get("/case-archival-transfers/{transfer_id}/package")
async def download_case_archival_package(
    transfer_id: str,
    x_dms_principal: str = Header(default=""),
    x_dms_roles: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Delivers the XDOMEA records-disposal package (ZIP: `aussonderung.xml`
    + referenced document contents, 5.6, since P7-S3b) directly as a
    download - unlike for documents (`.../retrieve`), no writing back to a
    live target, since a circulation folder has no live storage space of
    its own."""
    await _require_archival_permission(x_dms_principal, access_type="read")
    roles = {role.strip() for role in x_dms_roles.split(",") if role.strip()}
    if settings.archive_retrieval_role not in roles:
        raise HTTPException(
            status_code=403,
            detail=f"Rolle {settings.archive_retrieval_role!r} erforderlich für die Rückholung",
        )
    try:
        transfer = await repository.get_case_transfer(session, transfer_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if transfer.status != "released":
        raise HTTPException(
            status_code=409,
            detail=f"Transfer hat Status {transfer.status!r} - kein Paket zum Herunterladen",
        )

    data = await app.state.storage_client.download_archive_copy(transfer.storage_object_key)
    if transfer.encrypted:
        try:
            data = crypto.open_(data, app.state.keystore)
        except KeyNotFoundError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except crypto.DecryptionError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    return Response(content=data, media_type="application/zip")


# --- Key rotation (P107-S4, ADR 0291) --------------------------------------------


async def _require_key_admin(x_dms_principal: str) -> None:
    """Archive keys are managed with the storage keys: `admin.storage`."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(x_dms_principal, "admin.storage"):
        raise HTTPException(
            status_code=403, detail="Fehlende Domain-Admin-Rolle 'Storage-/Backend-Verwaltung'"
        )


@app.get("/encryption/status")
async def encryption_status(
    x_dms_principal: str = Header(default=""), session: AsyncSession = Depends(get_session)
) -> dict:
    """Which key seals how many archive copies and the TR-ESOR client key,
    and how many wait for the current key."""
    await _require_key_admin(x_dms_principal)
    return await key_rotation.status(session, app.state.keystore)


@app.post("/encryption/rewrap")
async def encryption_rewrap(
    limit: int = Query(default=50, ge=1, le=1000),
    after: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Moves up to `limit` archive copies (and the client key) onto the
    current key; repeat with `after=<last>` while `more`."""
    await _require_key_admin(x_dms_principal)
    if not app.state.keystore.current_key_id:
        raise HTTPException(
            status_code=409,
            detail=(
                "Kein aktueller Schlüssel (DMS_ARCHIVE_ENCRYPTION_CURRENT_KEY) - "
                "nichts umzuschlüsseln"
            ),
        )
    result = await key_rotation.rewrap(
        session, app.state.keystore, app.state.storage_client, limit=limit, after=after
    )
    if getattr(app.state, "event_bus", None) is not None:
        await publish_event(
            "archival.encryption.rewrapped",
            "encryption",
            {k: result[k] for k in ("current_key", "rewrapped", "failed", "client_key", "more")},
            x_dms_principal,
        )
    return result


@app.get("/xdomea/conformity")
async def xdomea_conformity(x_dms_principal: str = Header(default="")) -> dict:
    """OG Doc's xdomea conformity matrix as JSON (P105-S16, ADR 0285
    Decision 7) - a self-declaration for buyers' tooling: per message,
    whether OG Doc sends or receives it, the versions and the state. Any
    signed-in caller may read it; it holds no installation data."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    data = dms_xdomea.conformity.as_dict()
    data["product"] = xdomea.PRODUCT
    data["product_version"] = component_version("archival-service")
    return data


@app.post("/xdomea/export/documents/{document_id}")
async def export_document_xdomea(
    document_id: str,
    leser_name: str,
    version: Literal["4.0.0", "3.1.0"] = "4.0.0",
    x_dms_principal: str = Header(default=""),
) -> Response:
    """General XDOMEA export for inter-agency handoff (14.2, Post-Roadmap
    Phase 31 Session 13a, ADR 0126) - an `Abgabe.Abgabe.0401` package for a
    single, arbitrary document-service Document (its current version), NOT
    tied to the disposal pipeline. Synchronous, downloadable response - same
    shape as document-service's own `POST /documents/{id}/export` (P28-S1),
    unlike the async, multi-phase disposal transfer state machine. `leser_name`
    (the receiving authority) is a required query parameter - there is no
    sensible default recipient for a general handoff (unlike the 0503
    message, always addressed to "Archiv")."""
    await _require_archival_permission(x_dms_principal, access_type="write")
    if not leser_name.strip():
        raise HTTPException(status_code=422, detail="leser_name darf nicht leer sein")
    try:
        package = await general_export.build_document_export_package(
            document_id,
            document_client=app.state.document_client,
            leser_name=leser_name,
            evidence=_evidence_lookup(),
            xdomea_version=version,
            autor_name=await _own_authority(),
        )
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise HTTPException(
                status_code=404, detail=f"Dokument {document_id!r} unbekannt"
            ) from exc
        raise
    except general_export.ExportError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    abgabe_id = await _record_abgabe(package, "document", document_id, leser_name, x_dms_principal)
    return Response(
        content=package, media_type="application/zip", headers={"X-Abgabe-Id": abgabe_id}
    )


async def _own_authority() -> str:
    """P105-S16: the sender of an Abgabe is the authority configured for the
    Aussonderung, else the product name (it was a fixed „DMS")."""
    async with app.state.session_factory() as session:
        config = await aussonderung_service.get_config(session)
        name = (config.sender_name or "").strip()
        await session.commit()
    return name or xdomea.PRODUCT


async def _record_abgabe(package: bytes, kind: str, object_id: str, partner: str, by: str) -> str:
    """P105-S15 (ADR 0285 Decision 5): every exported 0401 is recorded, so the
    recipient's 0403/0402 can be matched to it."""
    rt = aussonderung_service.runtime_from_state(app.state)
    async with app.state.session_factory() as session:
        row = await aussonderung_abgabe.record_outgoing(
            rt, session, package, kind=kind, object_id=object_id, partner=partner, created_by=by
        )
        await session.commit()
        return row.id


@app.post("/xdomea/export/cases/{case_id}")
async def export_case_xdomea(
    case_id: str,
    leser_name: str,
    version: Literal["4.0.0", "3.1.0"] = "4.0.0",
    x_dms_principal: str = Header(default=""),
) -> Response:
    """Case counterpart to `export_document_xdomea` above - an
    `Abgabe.Abgabe.0401` package for an arbitrary case-service Case and its
    currently-active document references. Unlike disposal (`case_pipeline.py`),
    the case does NOT need to be closed first - any case may be exported for
    handoff."""
    await _require_archival_permission(x_dms_principal, access_type="write")
    if not leser_name.strip():
        raise HTTPException(status_code=422, detail="leser_name darf nicht leer sein")
    try:
        case = await app.state.case_client.get_case(case_id)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise HTTPException(status_code=404, detail=f"Fall {case_id!r} unbekannt") from exc
        raise
    try:
        package = await general_export.build_case_export_package(
            case,
            case_client=app.state.case_client,
            document_client=app.state.document_client,
            leser_name=leser_name,
            evidence=_evidence_lookup(),
            xdomea_version=version,
            autor_name=await _own_authority(),
        )
    except general_export.ReferencedDocumentMissingError as exc:
        # Data drift, not a caller mistake (409, not 404/422) - the case
        # itself is real, but one of its OWN document references points at
        # a document that no longer exists (found live during this
        # session's own verification, see the exception's docstring).
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except general_export.ExportError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    abgabe_id = await _record_abgabe(package, "case", case_id, leser_name, x_dms_principal)
    return Response(
        content=package, media_type="application/zip", headers={"X-Abgabe-Id": abgabe_id}
    )


@app.post("/xdomea/import", response_model=XdomeaImportResultOut)
async def import_xdomea(
    file: UploadFile = File(...),
    folder_id: str = Form(...),
    case_id: str | None = Form(None),
    process_definition_id: int | None = Form(None),
    x_dms_principal: str = Header(default=""),
) -> XdomeaImportResultOut:
    """General XDOMEA import for inter-agency handoff (14.2, Post-Roadmap
    Phase 31 Session 13b, ADR 0128) - the mirror of `export_document_xdomea`/
    `export_case_xdomea` above. Accepts an `Abgabe.Abgabe.0401` package
    (same ZIP shape those two endpoints produce), creates the referenced
    document(s) in `folder_id`. If the package contains a `Vorgang`, exactly
    one of `case_id` (attach to an EXISTING case) or `process_definition_id`
    (start a brand-new case via this process definition, named after the
    Vorgang's Betreff) must be given - `422` for either violation, `422` for
    a structurally-invalid package. See ADR 0128 for why case creation
    requires a caller-supplied `process_definition_id` rather than being
    derived from the XDOMEA data (there is no such value in it)."""
    await _require_archival_permission(x_dms_principal, access_type="write")
    zip_bytes = await file.read()
    try:
        result = await general_import.import_abgabe_package(
            zip_bytes,
            folder_id=folder_id,
            case_id=case_id,
            process_definition_id=process_definition_id,
            created_by=x_dms_principal,
            case_client=app.state.case_client,
            document_client=app.state.document_client,
        )
    except (
        general_import.CaseTargetConflictError,
        general_import.CaseTargetRequiredError,
        general_import.ProcessDefinitionWithoutVorgangError,
        general_import.InvalidPackageError,
    ) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502, detail=f"Abhaengiger Dienst hat den Import abgelehnt: {exc}"
        ) from exc
    # P105-S15 (ADR 0285 Decision 5): the 0403 and 0402 for the sender, at once.
    rt = aussonderung_service.runtime_from_state(app.state)
    async with app.state.session_factory() as session:
        confirmed = await aussonderung_abgabe.confirm_incoming(
            rt, session, zip_bytes, created_by=x_dms_principal
        )
        await session.commit()
        abgabe_id = confirmed.id
    return XdomeaImportResultOut(
        abgabe_id=abgabe_id,
        case_id=result.case_id,
        case_created=result.case_created,
        vorgang_betreff=result.vorgang_betreff,
        document_ids=result.document_ids,
        skipped_document_count=result.skipped_document_count,
        skipped_schriftstueck_count=result.skipped_schriftstueck_count,
    )


@app.post("/xjustiz/export/documents/{document_id}")
async def export_document_xjustiz(
    document_id: str, empfaenger_name: str, x_dms_principal: str = Header(default="")
) -> Response:
    """General XJustiz export for inter-agency handoff (14.2, Post-Roadmap
    Phase 31 Session 13c, ADR 0129) - a `nachricht.gds.
    uebermittlungSchriftgutobjekte.0005005` package for a single, arbitrary
    document-service Document (its current version). The XJustiz mirror of
    `export_document_xdomea` above - same execution model (synchronous, no
    disposal-pipeline machinery), different message format. `empfaenger_name`
    (the receiving court/authority) is a required query parameter, same
    reasoning as `leser_name` above."""
    await _require_archival_permission(x_dms_principal, access_type="write")
    if not empfaenger_name.strip():
        raise HTTPException(status_code=422, detail="empfaenger_name darf nicht leer sein")
    try:
        package = await general_export.build_document_export_package_xjustiz(
            document_id,
            document_client=app.state.document_client,
            empfaenger_name=empfaenger_name,
            evidence=_evidence_lookup(),
        )
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise HTTPException(
                status_code=404, detail=f"Dokument {document_id!r} unbekannt"
            ) from exc
        raise
    except general_export.ExportError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return Response(content=package, media_type="application/zip")


@app.post("/xjustiz/export/cases/{case_id}")
async def export_case_xjustiz(
    case_id: str, empfaenger_name: str, x_dms_principal: str = Header(default="")
) -> Response:
    """Case counterpart to `export_document_xjustiz` above - a `nachricht.
    gds.uebermittlungSchriftgutobjekte.0005005` package for an arbitrary
    case-service Case and its currently-active document references, mapped
    to a `Type.GDS.Akte` (XJustiz's own structural unit, not an XDOMEA-style
    Vorgang). Same `409` data-integrity check as `export_case_xdomea` above."""
    await _require_archival_permission(x_dms_principal, access_type="write")
    if not empfaenger_name.strip():
        raise HTTPException(status_code=422, detail="empfaenger_name darf nicht leer sein")
    try:
        case = await app.state.case_client.get_case(case_id)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise HTTPException(status_code=404, detail=f"Fall {case_id!r} unbekannt") from exc
        raise
    try:
        package = await general_export.build_case_export_package_xjustiz(
            case,
            case_client=app.state.case_client,
            document_client=app.state.document_client,
            empfaenger_name=empfaenger_name,
            evidence=_evidence_lookup(),
        )
    except general_export.ReferencedDocumentMissingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except general_export.ExportError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return Response(content=package, media_type="application/zip")


@app.post("/xjustiz/import", response_model=XJustizImportResultOut)
async def import_xjustiz(
    file: UploadFile = File(...),
    folder_id: str = Form(...),
    case_id: str | None = Form(None),
    process_definition_id: int | None = Form(None),
    x_dms_principal: str = Header(default=""),
) -> XJustizImportResultOut:
    """General XJustiz import for inter-agency handoff (14.2, Post-Roadmap
    Phase 34 Session 1, ADR 0139) - the mirror of `export_document_xjustiz`/
    `export_case_xjustiz` above, and the XJustiz counterpart to `import_xdomea`
    above. Accepts a `nachricht.gds.uebermittlungSchriftgutobjekte.
    0005005` package (same ZIP shape those two endpoints produce), creates
    the referenced document(s) in `folder_id`. If the package contains an
    `akte`, exactly one of `case_id` (attach to an EXISTING case) or
    `process_definition_id` (start a brand-new case via this process
    definition, named after the Akte's `anzeigename`) must be given - `422`
    for either violation, `422` for a structurally-invalid package (same
    status code as `import_xdomea`'s own "referenced file missing from ZIP"
    case, not `409` - a genuine data-integrity/caller-input problem in the
    uploaded package itself, not the "reference to since-deleted content"
    scenario `export_case_xjustiz`'s `409` covers)."""
    await _require_archival_permission(x_dms_principal, access_type="write")
    zip_bytes = await file.read()
    try:
        result = await general_import.import_uebermittlung_schriftgutobjekte_package(
            zip_bytes,
            folder_id=folder_id,
            case_id=case_id,
            process_definition_id=process_definition_id,
            created_by=x_dms_principal,
            case_client=app.state.case_client,
            document_client=app.state.document_client,
        )
    except (
        general_import.CaseTargetConflictError,
        general_import.CaseTargetRequiredError,
        general_import.ProcessDefinitionWithoutAkteError,
        general_import.InvalidPackageError,
    ) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502, detail=f"Abhaengiger Dienst hat den Import abgelehnt: {exc}"
        ) from exc
    return XJustizImportResultOut(
        case_id=result.case_id,
        case_created=result.case_created,
        akte_anzeigename=result.akte_anzeigename,
        document_ids=result.document_ids,
    )
