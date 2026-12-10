"""import-service (P105-S2/S3, ADR 0283): migration from legacy systems.

A run reads a source (a mounted share, a ZIP, files the CLI sends), maps it
into neutral items and loads them below a target folder - validate first,
then as a discardable test run or for real - with an item ledger for resume
and a reconciliation report. Since P105-S3: saved mappings (principals,
rights, types, attributes), test runs and discarding them, four-eyes for a
production start, and delta runs.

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
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from import_service import cmis_client, crypto, migrations, outbound, report, runs, sources
from import_service.clients import Upstream, UpstreamError
from import_service.models import (
    ImportConnection,
    ImportItem,
    ImportMapping,
    ImportRun,
)
from import_service.schemas import (
    ConnectionIn,
    ConnectionOut,
    ItemOut,
    MappingIn,
    MappingOut,
    RunCreate,
    RunOut,
    RunStart,
    UploadOut,
)
from import_service.settings import Settings

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)

ADMIN_PERMISSION = "admin.import_management"
# Runs that may be (re)started, and what they become.
_STARTABLE = {"created", "validated", "failed", "completed_with_errors"}
_BUSY = {"queued", "running", "awaiting_approval", "discarding"}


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

    event_bus = NatsEventBusClient(settings.nats_url, stream="import")
    await event_bus.connect()
    app.state.event_bus = event_bus

    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)
    app.state.upstream = Upstream(
        folder_url=settings.folder_service_base_url,
        document_url=settings.document_service_base_url,
        object_type_url=settings.object_type_service_base_url,
        permission_url=settings.permission_service_base_url,
        auth_url=settings.auth_service_base_url,
        contact_url=settings.contact_service_base_url,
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
        # Tests put a fake CMIS client factory here.
        cmis_factory=getattr(app.state, "cmis_factory", None),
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


app = FastAPI(
    title=settings.service_name, version=component_version("import-service"), lifespan=lifespan
)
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
    return {
        "status": "ok",
        "service": settings.service_name,
        "schema": getattr(app.state, "schema", None),
    }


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
    connection_id = payload.connection_id
    if payload.source_kind == "cmis":
        if payload.delta_of and connection_id is None:
            base = await session.get(ImportRun, payload.delta_of)
            connection_id = base.connection_id if base is not None else None
            source_path = payload.source_path or (base.source_path if base else None)
        if not connection_id or await session.get(ImportConnection, connection_id) is None:
            raise HTTPException(status_code=422, detail="CMIS-Verbindung fehlt oder gibt es nicht")
        source_path = "/" + (source_path or payload.source_path or "/").strip("/")
    elif payload.source_kind == "path":
        if not payload.source_path:
            raise HTTPException(status_code=422, detail="source_path fehlt")
        try:
            source_path = str(
                sources.resolve_mounted(payload.source_path, settings.import_allowed_roots)
            )
        except sources.SourceError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if payload.mapping_id and payload.mapping is not None:
        raise HTTPException(status_code=422, detail="mapping_id oder mapping, nicht beides")
    mapping_id = payload.mapping_id
    mapping = payload.mapping.model_dump() if payload.mapping is not None else None
    if mapping_id and await session.get(ImportMapping, mapping_id) is None:
        raise HTTPException(status_code=422, detail="Gespeicherte Zuordnung nicht gefunden")
    target = payload.target_folder_id
    if payload.delta_of:
        base = await session.get(ImportRun, payload.delta_of)
        if base is None:
            raise HTTPException(status_code=422, detail="Der Bezugslauf existiert nicht")
        if base.mode != "production" or base.state not in ("completed", "completed_with_errors"):
            raise HTTPException(
                status_code=422,
                detail="Ein Delta setzt einen abgeschlossenen echten Lauf fort",
            )
        if payload.mode == "test":
            raise HTTPException(status_code=422, detail="Ein Delta ist kein Testlauf")
        if payload.source_kind == "cmis" and base.connection_id != connection_id:
            raise HTTPException(
                status_code=422,
                detail="Ein CMIS-Delta liest dieselbe Verbindung wie der Bezugslauf",
            )
        if target and target != base.target_folder_id:
            raise HTTPException(
                status_code=422, detail="Ein Delta lädt in den Zielordner des Bezugslaufs"
            )
        target = base.target_folder_id
        if mapping_id is None and mapping is None:
            mapping_id, mapping = base.mapping_id, base.mapping
    if not target:
        raise HTTPException(status_code=422, detail="target_folder_id fehlt")
    await _require_target(principal, target)
    run = ImportRun(
        id=str(uuid.uuid4()),
        name=payload.name,
        source_kind=payload.source_kind,
        source_path=source_path,
        source_system=payload.source_system,
        target_folder_id=target,
        mode=payload.mode,
        state="created",
        counts={},
        unlisted_files=[],
        mapping_id=mapping_id,
        mapping=mapping,
        delta_of=payload.delta_of,
        connection_id=connection_id if payload.source_kind == "cmis" else None,
        notes={"cmis_delta": payload.cmis_delta} if payload.source_kind == "cmis" else {},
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
            "mode": run.mode,
            "target_folder_id": run.target_folder_id,
            "delta_of": run.delta_of,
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


async def _has_loaded(session: AsyncSession, run_id: str) -> bool:
    return (
        await session.execute(
            select(ImportItem.id)
            .where(ImportItem.run_id == run_id, ImportItem.target_id.is_not(None))
            .limit(1)
        )
    ).first() is not None


@app.post("/runs/{run_id}/start", response_model=RunOut)
async def start_run(
    run_id: str,
    payload: RunStart | None = None,
    x_dms_maintenance_active: str = Header(default="false"),
    principal: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ImportRun:
    """Queues a run. A validated run can be started as a test run or for
    real (`{"mode": "test"|"production"}`); a failed or partly failed one
    continues where it stopped. A production start waits for the four-eyes
    approval when `import.run.production` needs one (once per run). The
    run's saved mapping is copied now, so edits reach the next start."""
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
            status_code=409, detail="Ein Prüflauf wird mit mode=test oder production gestartet"
        )
    if payload is not None and payload.mode and payload.mode != run.mode:
        if run.mode != "validate" and payload.mode == "validate":
            raise HTTPException(
                status_code=409, detail="Ein ladender Lauf wird nicht mehr zum Prüflauf"
            )
        if run.mode != "validate" and await _has_loaded(session, run.id):
            raise HTTPException(
                status_code=409, detail="Der Lauf hat schon geladen; die Art bleibt"
            )
        if run.delta_of and payload.mode == "test":
            raise HTTPException(status_code=409, detail="Ein Delta ist kein Testlauf")
        run.mode = payload.mode
    if run.state == "validated" and run.mode == "validate":
        raise HTTPException(
            status_code=409, detail="Schon geprüft; mit mode=test oder production laden"
        )
    await _require_target(principal, run.target_folder_id)
    if run.mapping_id:
        saved = await session.get(ImportMapping, run.mapping_id)
        if saved is None:
            raise HTTPException(status_code=409, detail="Die gespeicherte Zuordnung fehlt")
        run.mapping = saved.body
    previous = run.state
    run.error = None
    run.finished_at = None
    run.state = "queued"
    notes = dict(run.notes or {})
    if run.mode == "production" and not notes.get("approved_by"):
        upstream: Upstream = app.state.upstream
        try:
            if await upstream.requires_approval(runs.APPROVAL_ACTION):
                request = await upstream.request_approval(
                    action_type=runs.APPROVAL_ACTION,
                    payload={
                        "run_id": run.id,
                        "name": run.name,
                        "source_system": run.source_system,
                        "source": run.source_path or "Upload",
                        "target_folder_id": run.target_folder_id,
                        "delta_of": run.delta_of,
                        "counts": run.counts or {},
                    },
                    actor=principal,
                )
                run.approval_request_id = request["id"]
                notes["state_before_approval"] = previous
                run.state = "awaiting_approval"
        except UpstreamError as exc:
            raise HTTPException(status_code=exc.status or 502, detail=exc.message) from exc
    run.notes = notes
    await session.commit()
    if run.state == "awaiting_approval":
        await publish_event(
            "import.run.approval_requested",
            run.id,
            {"name": run.name, "approval_request_id": run.approval_request_id},
            principal,
        )
    return run


@app.post("/runs/{run_id}/discard", response_model=RunOut, status_code=202)
async def discard_run(
    run_id: str,
    principal: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ImportRun:
    """Hands a test run to the run loop for discarding (ADR 0283 Decision 4):
    its documents, its folders and its test folder are removed completely -
    no trash, no deletion register. The loop checks every record first and
    refuses the whole discard when one is held, archived, changed or added
    to since the import; the run then goes back with the blockers in
    `notes.discard_blockers`. Done, it stays as `discarded`, as the evidence
    of the rehearsal. Asynchronous: removing 10,000 documents takes minutes."""
    run = await _run(session, run_id)
    if run.mode != "test":
        raise HTTPException(status_code=409, detail="Nur ein Testlauf wird verworfen")
    if run.state in _BUSY:
        raise HTTPException(status_code=409, detail="Der Lauf läuft gerade")
    if run.state == "discarded":
        raise HTTPException(status_code=409, detail="Der Lauf ist schon verworfen")
    notes = dict(run.notes or {})
    notes["state_before_discard"] = run.state
    notes.pop("discard_blockers", None)
    run.notes = notes
    run.state = "discarding"
    run.error = None
    run.heartbeat_at = None
    await session.commit()
    await publish_event("import.run.discard_requested", run.id, {"name": run.name}, principal)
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
    loading) or a discarded test run, with its uploaded files. Records a run
    loaded stay records, and the run stays as their evidence."""
    run = await _run(session, run_id)
    if run.state in _BUSY:
        raise HTTPException(status_code=409, detail="Der Lauf läuft gerade")
    if run.state != "discarded" and await _has_loaded(session, run_id):
        raise HTTPException(
            status_code=409, detail="Der Lauf hat schon geladen; er bleibt als Nachweis"
        )
    await session.execute(delete(ImportItem).where(ImportItem.run_id == run_id))
    await session.delete(run)
    await session.commit()
    runs.remove_workspace(settings, run_id)
    await publish_event("import.run.deleted", run_id, {"name": run.name}, principal)
    return Response(status_code=204)


# --- saved mappings (P105-S3) ---------------------------------------------


async def _mapping(session: AsyncSession, mapping_id: str) -> ImportMapping:
    found = await session.get(ImportMapping, mapping_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Zuordnung nicht gefunden")
    return found


async def _unique_name(session: AsyncSession, name: str, own_id: str | None = None) -> None:
    existing = (
        await session.execute(select(ImportMapping).where(ImportMapping.name == name))
    ).scalar_one_or_none()
    if existing is not None and existing.id != own_id:
        raise HTTPException(status_code=409, detail=f"Eine Zuordnung {name!r} gibt es schon")


@app.get("/mappings", response_model=list[MappingOut])
async def list_mappings(
    _: str = Depends(require_admin), session: AsyncSession = Depends(get_session)
) -> list[ImportMapping]:
    return list(
        (await session.execute(select(ImportMapping).order_by(ImportMapping.name))).scalars()
    )


@app.post("/mappings", response_model=MappingOut, status_code=201)
async def create_mapping(
    payload: MappingIn,
    principal: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ImportMapping:
    await _unique_name(session, payload.name)
    now = runs.utcnow()
    mapping = ImportMapping(
        id=str(uuid.uuid4()),
        name=payload.name,
        description=payload.description,
        body=payload.body.model_dump(),
        created_by=principal,
        created_at=now,
        updated_by=principal,
        updated_at=now,
    )
    session.add(mapping)
    await session.commit()
    await publish_event("import.mapping.saved", mapping.id, {"name": mapping.name}, principal)
    return mapping


@app.get("/mappings/{mapping_id}", response_model=MappingOut)
async def get_mapping(
    mapping_id: str, _: str = Depends(require_admin), session: AsyncSession = Depends(get_session)
) -> ImportMapping:
    return await _mapping(session, mapping_id)


@app.put("/mappings/{mapping_id}", response_model=MappingOut)
async def update_mapping(
    mapping_id: str,
    payload: MappingIn,
    principal: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ImportMapping:
    mapping = await _mapping(session, mapping_id)
    await _unique_name(session, payload.name, mapping.id)
    mapping.name = payload.name
    mapping.description = payload.description
    mapping.body = payload.body.model_dump()
    mapping.updated_by = principal
    mapping.updated_at = runs.utcnow()
    await session.commit()
    await publish_event("import.mapping.saved", mapping.id, {"name": mapping.name}, principal)
    return mapping


@app.delete("/mappings/{mapping_id}", status_code=204)
async def delete_mapping(
    mapping_id: str,
    principal: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Runs that used it keep their copy; a run not yet started with it
    can't start until it gets another."""
    mapping = await _mapping(session, mapping_id)
    await session.delete(mapping)
    await session.commit()
    await publish_event("import.mapping.deleted", mapping_id, {"name": mapping.name}, principal)
    return Response(status_code=204)


# --- CMIS connections (P105-S5) --------------------------------------------


def _connection_out(connection: ImportConnection) -> ConnectionOut:
    return ConnectionOut(
        id=connection.id,
        name=connection.name,
        url=connection.url,
        binding=connection.binding,
        repository_id=connection.repository_id,
        username=connection.username,
        has_password=connection.password_encrypted is not None,
        verify_tls=connection.verify_tls,
        created_by=connection.created_by,
        created_at=connection.created_at,
        updated_by=connection.updated_by,
        updated_at=connection.updated_at,
    )


async def _connection(session: AsyncSession, connection_id: str) -> ImportConnection:
    found = await session.get(ImportConnection, connection_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Verbindung nicht gefunden")
    return found


def _apply_connection(connection: ImportConnection, payload: ConnectionIn) -> None:
    try:
        outbound.check(payload.url, settings.cmis_allowed_networks)
    except outbound.OutboundRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    connection.name = payload.name
    connection.url = payload.url.rstrip("/")
    connection.binding = payload.binding
    connection.repository_id = payload.repository_id or None
    connection.username = payload.username or None
    connection.verify_tls = payload.verify_tls
    if payload.clear_password:
        connection.password_encrypted = None
    if payload.password:
        try:
            connection.password_encrypted = crypto.encrypt(
                payload.password, settings.import_credentials_key
            )
        except crypto.CredentialsKeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


async def _unique_connection_name(session: AsyncSession, name: str, own: str | None) -> None:
    existing = (
        await session.execute(select(ImportConnection).where(ImportConnection.name == name))
    ).scalar_one_or_none()
    if existing is not None and existing.id != own:
        raise HTTPException(status_code=409, detail=f"Eine Verbindung {name!r} gibt es schon")


@app.get("/connections", response_model=list[ConnectionOut])
async def list_connections(
    _: str = Depends(require_admin), session: AsyncSession = Depends(get_session)
) -> list[ConnectionOut]:
    query = select(ImportConnection).order_by(ImportConnection.name)
    rows = (await session.execute(query)).scalars()
    return [_connection_out(c) for c in rows]


@app.post("/connections", response_model=ConnectionOut, status_code=201)
async def create_connection(
    payload: ConnectionIn,
    principal: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ConnectionOut:
    await _unique_connection_name(session, payload.name, None)
    now = runs.utcnow()
    connection = ImportConnection(
        id=str(uuid.uuid4()),
        created_by=principal,
        created_at=now,
        updated_by=principal,
        updated_at=now,
    )
    _apply_connection(connection, payload)
    session.add(connection)
    await session.commit()
    await publish_event(
        "import.connection.saved", connection.id, {"name": connection.name}, principal
    )
    return _connection_out(connection)


@app.get("/connections/{connection_id}", response_model=ConnectionOut)
async def get_connection(
    connection_id: str,
    _: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ConnectionOut:
    return _connection_out(await _connection(session, connection_id))


@app.put("/connections/{connection_id}", response_model=ConnectionOut)
async def update_connection(
    connection_id: str,
    payload: ConnectionIn,
    principal: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ConnectionOut:
    connection = await _connection(session, connection_id)
    await _unique_connection_name(session, payload.name, connection.id)
    _apply_connection(connection, payload)
    connection.updated_by = principal
    connection.updated_at = runs.utcnow()
    await session.commit()
    await publish_event(
        "import.connection.saved", connection.id, {"name": connection.name}, principal
    )
    return _connection_out(connection)


@app.delete("/connections/{connection_id}", status_code=204)
async def delete_connection(
    connection_id: str,
    principal: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Runs that used it keep their records; a run not yet scanned can't
    start without it."""
    connection = await _connection(session, connection_id)
    await session.delete(connection)
    await session.commit()
    await publish_event(
        "import.connection.deleted", connection_id, {"name": connection.name}, principal
    )
    return Response(status_code=204)


@app.post("/connections/{connection_id}/test")
async def test_connection(
    connection_id: str,
    _: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Reads the repository's info with the stored credentials: what it is,
    whether it keeps a change log and exposes ACLs. `502` with the reason."""
    connection = await _connection(session, connection_id)
    try:
        client = runtime().cmis_factory(connection)
    except crypto.CredentialsKeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except sources.SourceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        info = await client.info()
    except cmis_client.CmisError as exc:
        raise HTTPException(status_code=502, detail=exc.message) from exc
    finally:
        await client.close()
    return {
        "binding": connection.binding,
        "repository_id": info.id,
        "repository_name": info.name,
        "cmis_version": info.cmis_version,
        "root_folder_id": info.root_folder_id,
        "capability_changes": info.changes,
        "capability_acl": info.acl,
        "latest_change_log_token": info.latest_change_log_token,
    }
