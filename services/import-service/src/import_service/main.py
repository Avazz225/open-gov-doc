"""import-service (P105-S2, ADR 0283): migration from legacy systems.

A run reads a source (a mounted share, a ZIP, files the CLI sends), maps it
into neutral items and loads them below a target folder - validate first,
then for real - with an item ledger for resume and a reconciliation report.

Every endpoint needs `admin.import_management` (role `domain-admin-import`).
Setting up a run also needs the caller's own `folder.write` and
`document.write` on the target folder: the loader then writes as
import-service on the caller's behalf."""

import asyncio
import logging
import shutil
import tempfile
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from dms_common import configure_logging
from dms_common.otel import setup_observability
from dms_common.shutdown import bounded_shutdown_step
from dms_common.version import component_version
from dms_db_base import build_engine, make_session_factory
from dms_eventbus_client import Event, NatsEventBusClient
from dms_metrics_client import (
    SensorConfigClient,
    bootstrap_http_sensors,
    http_sensor_declarations,
    metrics_payload,
)
from dms_permission_client import PermissionServiceClient
from dms_registry_client import maybe_start_registration
from fastapi import (
    Depends,
    FastAPI,
    File,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from import_service import report, runs, sources
from import_service.clients import Upstream, UpstreamError
from import_service.models import Base, ImportItem, ImportRun
from import_service.schemas import ItemOut, RunCreate, RunOut, RunStart, UploadOut
from import_service.settings import Settings

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)

ADMIN_PERMISSION = "admin.import_management"
# Runs that may be (re)started, and what they become.
_STARTABLE = {"created", "validated", "failed", "completed_with_errors"}
_BUSY = {"queued", "running"}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    async with engine.begin() as conn:
        await conn.execute(text('CREATE SCHEMA IF NOT EXISTS "import"'))
        await conn.run_sync(Base.metadata.create_all)
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    event_bus = NatsEventBusClient(settings.nats_url, stream="import")
    await event_bus.connect()
    app.state.event_bus = event_bus

    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)
    app.state.upstream = Upstream(
        folder_url=settings.folder_service_base_url,
        document_url=settings.document_service_base_url,
        object_type_url=settings.object_type_service_base_url,
        timeout=settings.upstream_timeout_seconds,
    )

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("import-service"),
        sensors=http_sensor_declarations(),
    )
    run_task = asyncio.create_task(_run_loop()) if settings.run_loop_enabled else None

    logger.info("Startup completed in %s ms.", round((time.time() - startup_start) * 1000, 3))
    yield

    if run_task is not None:
        run_task.cancel()
        await bounded_shutdown_step("task run_task", run_task)
    sensor_config_proxy.unbind()
    await bounded_shutdown_step(
        "app.state.sensor_config_client.stop", app.state.sensor_config_client.stop()
    )
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    await bounded_shutdown_step("event_bus.close", event_bus.close())
    await bounded_shutdown_step("upstream.close", app.state.upstream.close())
    await bounded_shutdown_step(
        "app.state.permission_client.close", app.state.permission_client.close()
    )
    await bounded_shutdown_step("engine.dispose", engine.dispose())


def runtime() -> runs.Runtime:
    return runs.Runtime(
        session_factory=app.state.session_factory,
        upstream=app.state.upstream,
        settings=settings,
        publish=publish_event,
        maintenance_active=app.state.permission_client.is_maintenance_active,
    )


async def _run_loop() -> None:
    await asyncio.sleep(settings.run_poll_initial_delay_seconds)
    while True:
        try:
            while await runs.tick(runtime()) is not None:
                pass
        except Exception:
            logger.exception("import_run_tick_failed")
        await asyncio.sleep(settings.run_poll_interval_seconds)


app = FastAPI(title=settings.service_name, lifespan=lifespan)
setup_observability(app, settings)
sensor_config_proxy, sensor_registry, _http_requests_sensor, _http_duration_sensor = (
    bootstrap_http_sensors(app, settings.service_name)
)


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
    await app.state.event_bus.publish(event_type, event.to_bytes())


async def get_session() -> AsyncIterator[AsyncSession]:
    async with app.state.session_factory() as session:
        yield session


@app.get("/healthz")
def healthz():
    return {"status": "ok", "service": settings.service_name}


@app.get("/metrics")
def metrics() -> Response:
    body, content_type = metrics_payload(app.state.sensor_registry)
    return Response(content=body, media_type=content_type)


# --- access ---------------------------------------------------------------


async def require_admin(x_dms_principal: str = Header(default="")) -> str:
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(x_dms_principal, ADMIN_PERMISSION):
        raise HTTPException(status_code=403, detail=f"Fehlende Berechtigung {ADMIN_PERMISSION!r}")
    return x_dms_principal


async def _require_target(principal: str, folder_id: str) -> None:
    """The target folder exists for the caller, and the caller may create
    folders and documents in it."""
    try:
        await app.state.upstream.get_folder(folder_id, principal)
    except UpstreamError as exc:
        if exc.status in (403, 404):
            raise HTTPException(
                status_code=exc.status, detail="Zielordner nicht erreichbar"
            ) from exc
        raise HTTPException(status_code=502, detail=exc.message) from exc
    client: PermissionServiceClient = app.state.permission_client
    for permission in ("folder.write", "document.write"):
        allowed = await client.check(
            principal_id=principal,
            resource_id=folder_id,
            permission=permission,
            access_type="write",
        )
        if not allowed:
            raise HTTPException(
                status_code=403, detail=f"Fehlende Berechtigung {permission!r} im Zielordner"
            )


async def _run(session: AsyncSession, run_id: str) -> ImportRun:
    run = await session.get(ImportRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Lauf nicht gefunden")
    return run


def _upload_target(run: ImportRun) -> Path:
    if run.source_kind != "upload":
        raise HTTPException(status_code=409, detail="Der Lauf liest einen Serverpfad")
    if run.state != "created":
        raise HTTPException(status_code=409, detail="Der Lauf wurde schon gestartet")
    target = runs.workspace_of(settings, run.id)
    target.mkdir(parents=True, exist_ok=True)
    return target


# --- runs -----------------------------------------------------------------


@app.post("/runs", response_model=RunOut, status_code=201)
async def create_run(
    payload: RunCreate,
    principal: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ImportRun:
    source_path = None
    if payload.source_kind == "path":
        if not payload.source_path:
            raise HTTPException(status_code=422, detail="source_path fehlt")
        try:
            source_path = str(
                sources.resolve_mounted(payload.source_path, settings.import_allowed_roots)
            )
        except sources.SourceError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    await _require_target(principal, payload.target_folder_id)
    run = ImportRun(
        id=str(uuid.uuid4()),
        name=payload.name,
        source_kind=payload.source_kind,
        source_path=source_path,
        source_system=payload.source_system,
        target_folder_id=payload.target_folder_id,
        mode=payload.mode,
        state="created",
        counts={},
        unlisted_files=[],
        created_by=principal,
        created_at=runs.utcnow(),
    )
    session.add(run)
    await session.commit()
    await publish_event(
        "import.run.created",
        run.id,
        {
            "name": run.name,
            "source_kind": run.source_kind,
            "target_folder_id": run.target_folder_id,
        },
        principal,
    )
    return run


@app.get("/runs", response_model=list[RunOut])
async def list_runs(
    state: str | None = None,
    _: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> list[ImportRun]:
    query = select(ImportRun).order_by(ImportRun.created_at.desc())
    if state:
        query = query.where(ImportRun.state == state)
    return list((await session.execute(query)).scalars())


@app.get("/runs/{run_id}", response_model=RunOut)
async def get_run(
    run_id: str, _: str = Depends(require_admin), session: AsyncSession = Depends(get_session)
) -> ImportRun:
    run = await _run(session, run_id)
    if run.state in _BUSY:
        run.counts = await runs.summarize(session, run.id)
    return run


@app.post("/runs/{run_id}/zip", response_model=UploadOut)
async def upload_zip(
    run_id: str,
    file: UploadFile = File(...),
    _: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> UploadOut:
    """Unpacks a ZIP into the run's source (zip-slip and size checked)."""
    target = _upload_target(await _run(session, run_id))
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=True) as spool:
        size = 0
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > settings.max_zip_bytes:
                raise HTTPException(status_code=413, detail="ZIP größer als erlaubt")
            spool.write(chunk)
        spool.flush()
        try:
            files = sources.unpack_zip(
                Path(spool.name),
                target,
                max_unpacked=settings.max_unpacked_bytes,
                max_entries=settings.max_zip_entries,
            )
        except sources.SourceError as exc:
            shutil.rmtree(target, ignore_errors=True)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return UploadOut(files=files)


@app.put("/runs/{run_id}/files", response_model=UploadOut)
async def upload_file(
    run_id: str,
    request: Request,
    path: str = Query(..., min_length=1),
    _: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> UploadOut:
    """One file of a local directory (`dms import start DIR`), at its
    relative path."""
    target_root = _upload_target(await _run(session, run_id))
    try:
        relative = sources.safe_relative(path)
    except sources.SourceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    target = target_root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    sink = await asyncio.to_thread(open, target, "wb")
    try:
        async for chunk in request.stream():
            size += len(chunk)
            if size > settings.max_file_bytes:
                break
            await asyncio.to_thread(sink.write, chunk)
    finally:
        sink.close()
    if size > settings.max_file_bytes:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=413, detail="Datei größer als erlaubt")
    return UploadOut(files=1)


@app.post("/runs/{run_id}/start", response_model=RunOut)
async def start_run(
    run_id: str,
    payload: RunStart | None = None,
    x_dms_maintenance_active: str = Header(default="false"),
    principal: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ImportRun:
    """Queues a run. A validated run can be started for real with
    `{"mode": "production"}`; a failed or partly failed one continues where
    it stopped."""
    if x_dms_maintenance_active.lower() == "true":
        raise HTTPException(
            status_code=503, detail="Systemweite Notfallsperre aktiv - Wartungsmodus"
        )
    run = await _run(session, run_id)
    if run.state not in _STARTABLE:
        raise HTTPException(
            status_code=409, detail=f"Ein Lauf im Zustand {run.state!r} startet nicht"
        )
    if run.state == "completed_with_errors" and run.mode == "validate":
        raise HTTPException(
            status_code=409, detail="Ein Prüflauf wird mit mode=production gestartet"
        )
    if payload is not None and payload.mode:
        if run.mode == "production" and payload.mode == "validate":
            raise HTTPException(
                status_code=409, detail="Ein echter Lauf wird nicht mehr zum Prüflauf"
            )
        run.mode = payload.mode
    if run.state == "validated" and run.mode == "validate":
        raise HTTPException(status_code=409, detail="Schon geprüft; mit mode=production laden")
    await _require_target(principal, run.target_folder_id)
    run.state = "queued"
    run.error = None
    run.finished_at = None
    await session.commit()
    return run


@app.get("/runs/{run_id}/items", response_model=list[ItemOut])
async def list_items(
    run_id: str,
    state: str | None = None,
    kind: str | None = None,
    limit: int = Query(default=500, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
    _: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> list[ImportItem]:
    await _run(session, run_id)
    query = select(ImportItem).where(ImportItem.run_id == run_id)
    if state:
        query = query.where(ImportItem.state == state)
    if kind:
        query = query.where(ImportItem.kind == kind)
    query = query.order_by(ImportItem.position).offset(offset).limit(limit)
    return list((await session.execute(query)).scalars())


@app.get("/runs/{run_id}/report")
async def get_report(
    run_id: str,
    format: str = Query(default="json", pattern="^(json|csv)$"),
    _: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    run = await _run(session, run_id)
    built = await report.build(session, run)
    if format == "csv":
        return Response(
            content=report.to_csv(built),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="abgleich-{run.id}.csv"'},
        )
    return built


@app.delete("/runs/{run_id}", status_code=204)
async def delete_run(
    run_id: str,
    principal: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Removes a run that wrote nothing (set up, validated or failed before
    loading), with its uploaded files. Records it loaded stay records."""
    run = await _run(session, run_id)
    if run.state in _BUSY:
        raise HTTPException(status_code=409, detail="Der Lauf läuft gerade")
    loaded = (
        await session.execute(
            select(ImportItem.id)
            .where(ImportItem.run_id == run_id, ImportItem.target_id.is_not(None))
            .limit(1)
        )
    ).first()
    if loaded is not None:
        raise HTTPException(
            status_code=409, detail="Der Lauf hat schon geladen; er bleibt als Nachweis"
        )
    await session.execute(delete(ImportItem).where(ImportItem.run_id == run_id))
    await session.delete(run)
    await session.commit()
    shutil.rmtree(runs.workspace_of(settings, run_id), ignore_errors=True)
    await publish_event("import.run.deleted", run_id, {"name": run.name}, principal)
    return Response(status_code=204)
