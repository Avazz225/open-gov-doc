import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from dms_common import configure_logging
from dms_common.otel import setup_observability
from dms_common.shutdown import bounded_shutdown_step
from dms_common.version import component_version
from dms_db_base import build_engine, make_session_factory
from dms_eventbus_client import NatsEventBusClient
from dms_metrics_client import (
    SensorConfigClient,
    bootstrap_http_sensors,
    refreshed_metrics_payload,
)
from dms_permission_client import PermissionServiceClient
from dms_registry_client import maybe_start_registration
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from audit_service import archive, metrics, repository, retention
from audit_service.clients import ArchiveStorageClient, TimestampClient
from audit_service.consumer import start_consuming
from audit_service.models import (
    AuditEvent,
    AuditEventRestored,
    AuditRestore,
    AuditRetentionConfig,
    AuditSegment,
    AuditVerifyRun,
    Base,
)
from audit_service.schemas import AuditEventOut, ChainVerificationOut
from audit_service.settings import Settings

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS audit"))
        await conn.run_sync(Base.metadata.create_all)
        # Ad-hoc-Schema-Erweiterung (kein Alembic, siehe CONTRIBUTING.md) -
        # first-class Actor-Feld seit P7-S2.
        await conn.execute(
            text("ALTER TABLE audit.audit_event ADD COLUMN IF NOT EXISTS actor VARCHAR(255)")
        )
        # Stellvertretung bei Abwesenheit (4.4a, seit P14-S11) - beide Spalten
        # bewusst OHNE NOT NULL/DEFAULT-Klausel: `on_behalf_of_field_cutover_id`
        # bleibt auf einer bereits bestehenden Zeile NULL, bis
        # `get_on_behalf_of_field_cutover_id` sie einmalig auf den korrekten
        # MAX(id)-Wert setzt (siehe repository.py).
        await conn.execute(
            text("ALTER TABLE audit.audit_event ADD COLUMN IF NOT EXISTS on_behalf_of VARCHAR(255)")
        )
        await conn.execute(
            text(
                "ALTER TABLE audit.audit_meta "
                "ADD COLUMN IF NOT EXISTS on_behalf_of_field_cutover_id INTEGER"
            )
        )
        # Readers filter by subject and actor, newest first, and by time
        # (P101-S3a, ADR 0274): until now every forensic trace scanned the
        # whole table.
        # P101-S3b: segment versions and the key index.
        for column in (
            "version INTEGER NOT NULL DEFAULT 1",
            "original_manifest_sha256 VARCHAR(64)",
            "redacted_count INTEGER NOT NULL DEFAULT 0",
            "keys_indexed BOOLEAN NOT NULL DEFAULT FALSE",
        ):
            await conn.execute(
                text(f"ALTER TABLE audit.audit_segment ADD COLUMN IF NOT EXISTS {column}")
            )
        for name, columns in (
            ("ix_audit_event_subject_id", "subject, id"),
            ("ix_audit_event_actor_id", "actor, id"),
            ("ix_audit_event_occurred_at", "occurred_at"),
        ):
            await conn.execute(
                text(f"CREATE INDEX IF NOT EXISTS {name} ON audit.audit_event ({columns})")
            )
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    # Cutover-Punkte fuer die actor-/on_behalf_of-Felder einmalig festlegen
    # (P7-S2/P14-S11) - muss vor dem ersten konsumierten Event geschehen,
    # sonst koennte ein frisches Event faelschlich als "vor dem Cutover"
    # behandelt werden.
    async with app.state.session_factory() as session:
        await repository.get_actor_field_cutover_id(session)
        await repository.get_on_behalf_of_field_cutover_id(session)
        await session.commit()

    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)
    # Archive (P101-S3a, ADR 0274).
    app.state.archive_storage = ArchiveStorageClient(settings.storage_service_base_url)
    app.state.timestamps = TimestampClient(settings.signature_service_base_url)
    app.state.background_tasks = set()

    event_bus = NatsEventBusClient(settings.nats_url, ensure_stream=False)
    await event_bus.connect()
    app.state.event_bus = event_bus
    await start_consuming(
        event_bus,
        settings.subjects,
        app.state.session_factory,
        Path(settings.deletion_ledger_path),
    )

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("audit-service"),
        sensors=sensor_registry.declarations(),
    )
    loops = [asyncio.create_task(_verify_loop())]
    if settings.archive_enabled:
        loops.append(asyncio.create_task(_archive_loop()))

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis, exc_info=True)

    yield

    for task in [*loops, *app.state.background_tasks]:
        task.cancel()
        await bounded_shutdown_step(f"task {task.get_coro().__qualname__}", task)
    for name in ("archive_storage", "timestamps"):
        await bounded_shutdown_step(f"{name}.close", getattr(app.state, name).close())
    sensor_config_proxy.unbind()
    await bounded_shutdown_step(
        "app.state.sensor_config_client.stop", app.state.sensor_config_client.stop()
    )
    await bounded_shutdown_step(
        "app.state.permission_client.close", app.state.permission_client.close()
    )
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    await bounded_shutdown_step("event_bus.close", event_bus.close())
    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name, version=component_version("audit-service"), lifespan=lifespan
)
setup_observability(app, settings)

# Sensor concept (10.1, full rollout): must run at module level, right
# after `app` is constructed - see bootstrap_http_sensors's docstring
# for why this can't move into `lifespan` (FastAPI forbids adding
# middleware once the app has started).
sensor_config_proxy, sensor_registry, _http_requests_sensor, _http_duration_sensor = (
    bootstrap_http_sensors(app, settings.service_name)
)
metrics.build_sensors(sensor_registry, lambda: app.state.session_factory)


def _archive_config() -> archive.ArchiveConfig:
    return archive.ArchiveConfig(
        live_months=settings.archive_live_months,
        live_window_days=settings.archive_live_window_days,
        max_rows=settings.archive_max_rows,
        installation_id=settings.installation_id,
    )


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    app.state.background_tasks.add(task)
    task.add_done_callback(app.state.background_tasks.discard)


async def run_archive_tick() -> list[int]:
    return await archive.run_archive_tick(
        app.state.session_factory,
        app.state.archive_storage,
        app.state.timestamps,
        _archive_config(),
    )


async def run_verify_tick() -> repository.ChainVerificationResult:
    """Incremental live verification (from the last checkpoint)."""
    async with app.state.session_factory() as session:
        result = await repository.verify_live(session, incremental=True)
        await session.commit()
    if not result.ok:
        logger.error(
            "audit_chain_broken",
            extra={"broken_at_id": result.broken_at_id, "error": result.error},
        )
    return result


async def run_archive_maintenance() -> dict:
    """After offloading (P101-S3b): key index for older segments, expiry of
    events past their period, and the end of restores whose time ran out."""
    indexed = await archive.index_missing_keys(
        app.state.session_factory, app.state.archive_storage, app.state.timestamps
    )
    expired = await archive.run_expiry(
        app.state.session_factory,
        app.state.archive_storage,
        app.state.timestamps,
        now=settings.archive_expiry_as_of,
    )
    ended = await archive.end_restores(app.state.session_factory)
    return {"indexed": indexed, "expired": expired, "restores_ended": ended}


async def _archive_loop() -> None:
    while True:
        try:
            done = await run_archive_tick()
            if done:
                logger.info("audit_archive_run", extra={"segments": done})
            result = await run_archive_maintenance()
            if any(result.values()):
                logger.info("audit_archive_maintenance", extra=result)
        except Exception:
            logger.exception("audit_archive_failed")
        await asyncio.sleep(settings.archive_check_seconds)


async def _verify_loop() -> None:
    while True:
        try:
            await run_verify_tick()
        except Exception:
            logger.exception("audit_verify_failed")
        await asyncio.sleep(settings.verify_interval_seconds)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with app.state.session_factory() as session:
        yield session


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "service": settings.service_name}


@app.get("/metrics")
async def get_metrics() -> Response:
    body, content_type = await refreshed_metrics_payload(app.state.sensor_registry)
    return Response(content=body, media_type=content_type)


async def _require_audit_permission(x_dms_principal: str, permission: str = "audit.read") -> None:
    """RBAC (Post-Roadmap Phase 38 Session 2) - `GET /events`/`.../verify`
    previously had NO permission check at all, not even "must be an
    authenticated principal" - readable by anyone with plain network access
    (see docs/services/audit-service.md "Open Points"). Same precedent as
    ADR 0072/0073/0074 (reporting-service/archival-service/ocr-service/
    rendering-service/workflow-service, all "previously had NO RBAC check
    whatsoever"): checked against the root resource (`audit-service` does
    not register its own resource tree), and `audit.read` is added to the
    "everyone" default role so this preserves the previous de-facto-open
    behavior for already-authenticated principals while closing the actual
    gap (direct, unauthenticated network access) and making the permission
    admin-editable going forward. `permission_client.check` already
    resolves the activated superuser (4.6) bypass internally - no separate
    check needed here."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    # P101-S3a (ADR 0274 Decision 6): `audit.read` left "everyone". The
    # readers that apply their own row filter (forensic trace, query console,
    # export history) call as their service and are trusted for reading.
    if permission == "audit.read" and x_dms_principal in settings.trusted_readers:
        return
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=PermissionServiceClient.ROOT_RESOURCE_ID,
        permission=permission,
        access_type="read" if permission == "audit.read" else "write",
    )
    if not allowed:
        raise HTTPException(status_code=403, detail=f"Fehlende Berechtigung '{permission}'")


@app.get("/events", response_model=list[AuditEventOut])
async def list_events(
    limit: int = 100,
    actor: str | None = None,
    on_behalf_of: str | None = None,
    subject: str | None = None,
    event_type: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    after_id: int | None = Query(default=None, ge=0),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[AuditEventOut]:
    """`after_id` (P105-S32): the events after that id, oldest first, for a
    change feed (the CMIS change log); without it newest first as before."""
    await _require_audit_permission(x_dms_principal)
    return await repository.list_events(
        session,
        limit=limit,
        actor=actor,
        on_behalf_of=on_behalf_of,
        subject=subject,
        event_type=event_type,
        since=since,
        until=until,
        after_id=after_id,
    )


@app.get("/events/verify", response_model=ChainVerificationOut)
async def verify_chain(
    scope: str = Query("incremental", pattern="^(incremental|live)$"),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ChainVerificationOut:
    """The live table (P101-S3a: streamed, from the archive anchor).
    `incremental` continues from the last good checkpoint; `live` checks the
    whole live table again. Archived segments: `POST /verify-runs`."""
    await _require_audit_permission(x_dms_principal)
    result = await repository.verify_live(session, incremental=scope == "incremental")
    await session.commit()
    return ChainVerificationOut(
        ok=result.ok,
        checked=result.checked,
        broken_at_id=result.broken_at_id,
        from_id=result.from_id,
        error=result.error,
    )


# --- Full verification and the archive (P101-S3a, ADR 0274) --------------------


class VerifyRunIn(BaseModel):
    scope: str = "all"


def _run_out(run: AuditVerifyRun) -> dict:
    return {
        "id": run.id,
        "scope": run.scope,
        "status": run.status,
        "actor": run.actor,
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "result": run.result,
    }


async def _run_full_verification(run_id: str, scope: str) -> None:
    try:
        if scope == "all":
            result = await archive.verify_all(
                app.state.session_factory, app.state.archive_storage, app.state.timestamps
            )
        else:
            async with app.state.session_factory() as session:
                live = await repository.verify_live(session, incremental=False)
                await session.commit()
            result = {
                "ok": live.ok,
                "segments": None,
                "archived_events": None,
                "live_events": live.checked,
                "problems": []
                if live.ok
                else [{"segment": None, "error": live.error, "broken_at_id": live.broken_at_id}],
            }
        status_ = "done"
    except Exception as exc:  # noqa: BLE001 - the run row says what happened
        logger.exception("audit_full_verify_failed")
        result, status_ = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}, "failed"
    async with app.state.session_factory() as session:
        run = await session.get(AuditVerifyRun, run_id)
        run.status, run.result, run.finished_at = status_, result, datetime.now(UTC)
        await session.commit()


@app.post("/verify-runs", status_code=202)
async def start_verify_run(payload: VerifyRunIn, x_dms_principal: str = Header(default="")) -> dict:
    """`all`: manifests, segments (file hash, timestamp, inner chain) and the
    live table; `live`: the whole live table. In the background - the live
    table alone takes longer than a gateway request may."""
    await _require_audit_permission(x_dms_principal)
    if payload.scope not in ("all", "live"):
        raise HTTPException(status_code=422, detail="scope: 'all' oder 'live'")
    async with app.state.session_factory() as session:
        run = AuditVerifyRun(
            id=str(uuid.uuid4()),
            scope=payload.scope,
            status="running",
            actor=x_dms_principal[:255],
            started_at=datetime.now(UTC),
        )
        session.add(run)
        await session.commit()
    _spawn(_run_full_verification(run.id, run.scope))
    return _run_out(run)


@app.get("/verify-runs")
async def list_verify_runs(x_dms_principal: str = Header(default="")) -> list[dict]:
    await _require_audit_permission(x_dms_principal)
    async with app.state.session_factory() as session:
        runs = (
            (
                await session.execute(
                    select(AuditVerifyRun).order_by(AuditVerifyRun.started_at.desc()).limit(10)
                )
            )
            .scalars()
            .all()
        )
    return [_run_out(run) for run in runs]


@app.get("/verify-runs/{run_id}")
async def get_verify_run(run_id: str, x_dms_principal: str = Header(default="")) -> dict:
    await _require_audit_permission(x_dms_principal)
    async with app.state.session_factory() as session:
        run = await session.get(AuditVerifyRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Unbekannte Prüfung")
    return _run_out(run)


@app.get("/archive")
async def archive_status(x_dms_principal: str = Header(default="")) -> dict:
    """The live window, the boundary of the next offloading, the segments and
    the state of the incremental verification."""
    await _require_audit_permission(x_dms_principal)
    config = _archive_config()
    async with app.state.session_factory() as session:
        segments = (
            (await session.execute(select(AuditSegment).order_by(AuditSegment.number)))
            .scalars()
            .all()
        )
        live_rows = await session.scalar(select(func.count()).select_from(AuditEvent))
        oldest = await session.scalar(select(func.min(AuditEvent.recorded_at)))
        state = await repository.get_verify_state(session)
        verification = {
            "last_run_at": state.last_run_at.isoformat() if state.last_run_at else None,
            "ok": state.last_ok,
            "checkpoint_id": state.checkpoint_id,
            "broken_at_id": state.broken_at_id,
            "error": state.error,
        }
        # A first call may have created the state row; keep it.
        await session.commit()
    return {
        "enabled": settings.archive_enabled,
        "live_months": config.live_months,
        "live_window_days": config.live_window_days,
        "boundary": archive.boundary(datetime.now(UTC), config).isoformat(),
        "live_rows": live_rows,
        "oldest_live": oldest.isoformat() if oldest else None,
        "verification": verification,
        "segments": [
            {
                "number": seg.number,
                "month": seg.month,
                "first_id": seg.first_id,
                "last_id": seg.last_id,
                "count": seg.count,
                "pinned": seg.pinned_count,
                "file_size": seg.file_size,
                "status": seg.status,
                "manifest_sha256": seg.manifest_sha256,
                "timestamp": seg.timestamp_gen_time.isoformat(),
                "offloaded_at": seg.offloaded_at.isoformat() if seg.offloaded_at else None,
                "version": seg.version,
                "redacted": seg.redacted_count,
            }
            for seg in segments
        ],
    }


@app.post("/archive/run", status_code=202)
async def start_archive_run(x_dms_principal: str = Header(default="")) -> dict:
    """Runs offloading and maintenance (key index, expiry, ended restores) now
    instead of at the next hourly check."""
    await _require_audit_permission(x_dms_principal, "audit.archive")

    async def both():
        await run_archive_tick()
        await run_archive_maintenance()

    _spawn(both())
    return {"status": "started"}


# --- Coverage, restore, retention (P101-S3b, ADR 0274 Decisions 1, 3, 5) ------


@app.get("/events/coverage")
async def events_coverage(
    actor: str | None = None,
    on_behalf_of: str | None = None,
    subject: str | None = None,
    event_type: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """What `GET /events` with the same filters can't see: archived months in
    the window, restored ones, and which may hold matches (key index)."""
    await _require_audit_permission(x_dms_principal)
    return await archive.coverage(
        session,
        actor=actor,
        on_behalf_of=on_behalf_of,
        subject=subject,
        event_type=event_type,
        since=since,
        until=until,
    )


def _restore_out(restore: AuditRestore) -> dict:
    return {
        "id": restore.id,
        "month": restore.month,
        "status": restore.status,
        "requested_by": restore.requested_by,
        "created_at": restore.created_at.isoformat(),
        "expires_at": restore.expires_at.isoformat(),
        "rows": restore.rows,
        "error": restore.error,
    }


class RestoreIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    days: int | None = Field(default=None, ge=1)


@app.post("/archive/restores", status_code=202)
async def request_restore(payload: RestoreIn, x_dms_principal: str = Header(default="")) -> dict:
    """Brings an archived month back for the readers, each segment checked
    first. A month already restored is extended instead."""
    await _require_audit_permission(x_dms_principal, "audit.archive")
    days = min(payload.days or settings.restore_default_days, settings.restore_max_days)
    until = datetime.now(UTC) + timedelta(days=days)
    async with app.state.session_factory() as session:
        if not await session.scalar(
            select(func.count())
            .select_from(AuditSegment)
            .where(AuditSegment.month == payload.month)
        ):
            raise HTTPException(status_code=404, detail=f"{payload.month} ist nicht ausgelagert")
        current = await session.scalar(
            select(AuditRestore).where(
                AuditRestore.month == payload.month,
                AuditRestore.status.in_(("running", "active")),
            )
        )
        if current is not None:
            current.expires_at = max(current.expires_at, until)
            await session.commit()
            return _restore_out(current)
        restore = AuditRestore(
            id=str(uuid.uuid4()),
            month=payload.month,
            status="running",
            requested_by=x_dms_principal[:255],
            created_at=datetime.now(UTC),
            expires_at=until,
            rows=0,
        )
        session.add(restore)
        await session.commit()
    _spawn(
        archive.run_restore(
            app.state.session_factory, app.state.archive_storage, app.state.timestamps, restore.id
        )
    )
    return _restore_out(restore)


@app.get("/archive/restores")
async def list_restores(x_dms_principal: str = Header(default="")) -> list[dict]:
    await _require_audit_permission(x_dms_principal)
    async with app.state.session_factory() as session:
        restores = (
            await session.scalars(
                select(AuditRestore).order_by(AuditRestore.created_at.desc()).limit(50)
            )
        ).all()
        # Current row counts: expiry removes restored copies of expired events.
        counts = dict(
            (
                await session.execute(
                    select(AuditEventRestored.restore_id, func.count()).group_by(
                        AuditEventRestored.restore_id
                    )
                )
            ).all()
        )
    out = [_restore_out(r) for r in restores]
    for item in out:
        if item["status"] == "active":
            item["rows"] = counts.get(item["id"], 0)
    return out


@app.delete("/archive/restores/{restore_id}", status_code=204)
async def end_restore(restore_id: str, x_dms_principal: str = Header(default="")) -> Response:
    await _require_audit_permission(x_dms_principal, "audit.archive")
    if not await archive.end_restores(app.state.session_factory, restore_id=restore_id):
        raise HTTPException(status_code=404, detail="Keine aktive Rückholung")
    return Response(status_code=204)


class RetentionRuleIn(BaseModel):
    prefix: str
    retention_class: str = Field(alias="class")

    model_config = {"populate_by_name": True}


class RetentionIn(BaseModel):
    periods: dict[str, int | None] = {}
    rules: list[RetentionRuleIn] = []


@app.get("/retention")
async def get_retention(x_dms_principal: str = Header(default="")) -> dict:
    """Classes with their period (days, None = never) and floor, the default
    assignment of event types, and this installation's own."""
    await _require_audit_permission(x_dms_principal)
    async with app.state.session_factory() as session:
        periods, _ = await archive.load_retention(session)
        config = await session.get(AuditRetentionConfig, 1)
    return {
        "classes": [
            {
                "name": name,
                "days": retention.period_days(name, periods),
                "default_days": retention.DEFAULT_PERIODS[name],
                "floor_days": retention.FLOORS.get(name),
            }
            for name in retention.CLASSES
        ],
        "default_rules": [{"prefix": p, "class": c} for p, c in retention.DEFAULT_RULES],
        "rules": config.rules if config else [],
        "pinned_types": sorted(retention.PINNED_TYPES),
        "updated_by": config.updated_by if config else None,
        "updated_at": config.updated_at.isoformat() if config else None,
    }


@app.put("/retention")
async def put_retention(payload: RetentionIn, x_dms_principal: str = Header(default="")) -> dict:
    """Periods only ever at or above their floor; nothing permanent can be
    moved to a shorter class. Audited in the chain."""
    await _require_audit_permission(x_dms_principal, "audit.retention")
    rules = [(r.prefix, r.retention_class) for r in payload.rules]
    periods = {k: v for k, v in payload.periods.items() if k != retention.PERMANENT}
    errors = retention.validate({**retention.DEFAULT_PERIODS, **periods}, rules)
    if errors:
        raise HTTPException(status_code=422, detail="; ".join(errors))
    async with app.state.session_factory() as session:
        config = await session.get(AuditRetentionConfig, 1)
        if config is None:
            config = AuditRetentionConfig(id=1)
            session.add(config)
        config.periods = periods
        config.rules = [{"prefix": p, "class": c} for p, c in rules]
        config.updated_by = x_dms_principal[:255]
        config.updated_at = datetime.now(UTC)
        await archive._append_own_event(
            session,
            "audit.retention.changed",
            "retention",
            {"periods": periods, "rules": config.rules, "actor": x_dms_principal},
        )
        await session.commit()
    return await get_retention(x_dms_principal)
