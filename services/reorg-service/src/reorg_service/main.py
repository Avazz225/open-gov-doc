"""reorg-service (P105-S61, ADR 0289 Decision 7): mass re-assignment after an
organisational change.

A run is planned from a mapping - a folder (a file with its subtree), its new
place in the filing structure, the new responsible unit - with a dry run
that counts and lists every folder, document and case that would change.
It then runs in batches, resumable, with progress, a four-eyes approval when
configured (`reorg.run.start`), an event per object from the owning services
(the audit record) and a report. Rights follow the new place: the moved
folders' permission nodes are re-parented by folder-service.

Every endpoint needs `admin.reorganisation` (role
`domain-admin-reorganisation`). The run writes as reorg-service on its
starter's behalf (ADR 0240): the owning services check the starter's rights
on every object.
"""

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime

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
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from reorg_service import jobs, migrations
from reorg_service.clients import Upstream, UpstreamError
from reorg_service.models import ReorgItem, ReorgRun
from reorg_service.schemas import ItemOut, ItemPage, RunIn, RunOut
from reorg_service.settings import Settings

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)

ADMIN_PERMISSION = "admin.reorganisation"
_EDITABLE = {"draft", "planned", "plan_failed"}
_PLANNABLE = {"draft", "planned", "plan_failed"}
_STARTABLE = {"planned", "paused", "completed_with_errors", "failed"}
_BUSY = {"planning", "queued", "running", "awaiting_approval"}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    app.state.schema = (await migrations.build_runner(engine).run()).as_dict()
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    event_bus = NatsEventBusClient(settings.nats_url, stream="reorg")
    await event_bus.connect()
    app.state.event_bus = event_bus

    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)
    app.state.upstream = Upstream(
        folder_url=settings.folder_service_base_url,
        document_url=settings.document_service_base_url,
        case_url=settings.case_service_base_url,
        permission_url=settings.permission_service_base_url,
        timeout=settings.upstream_timeout_seconds,
        max_connections=max(8, settings.concurrency * 2),
    )

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("reorg-service"),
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


def runtime() -> jobs.Runtime:
    return jobs.Runtime(
        session_factory=app.state.session_factory,
        upstream=app.state.upstream,
        settings=settings,
        publish=publish_event,
    )


async def _run_loop() -> None:
    await asyncio.sleep(settings.run_poll_initial_delay_seconds)
    while True:
        try:
            while await jobs.tick(runtime()) is not None:
                pass
        except Exception:
            logger.exception("reorg_run_tick_failed")
        await asyncio.sleep(settings.run_poll_interval_seconds)


app = FastAPI(
    title=settings.service_name, version=component_version("reorg-service"), lifespan=lifespan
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


# --- access -----------------------------------------------------------------------


async def require_admin(x_dms_principal: str = Header(default="")) -> str:
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(x_dms_principal, ADMIN_PERMISSION):
        raise HTTPException(status_code=403, detail=f"Fehlende Berechtigung {ADMIN_PERMISSION!r}")
    return x_dms_principal


async def _run(session: AsyncSession, run_id: str) -> ReorgRun:
    run = await session.get(ReorgRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Lauf nicht gefunden")
    return run


def _out(run: ReorgRun) -> RunOut:
    counts = run.counts or {}
    total = int(counts.get("total", 0))
    processed = jobs._processed(counts)  # noqa: SLF001 - the job's own counter
    rate = None
    notes = run.notes or {}
    if run.state == "running" and notes.get("resumed_at"):
        since = datetime.fromisoformat(notes["resumed_at"])
        minutes = (jobs.utcnow() - since).total_seconds() / 60
        done_now = processed - int(notes.get("done_at_resume", 0))
        rate = round(done_now / minutes, 1) if minutes > 0 else None
    return RunOut(
        id=run.id,
        name=run.name,
        state=run.state,
        attribute=run.attribute,
        renumber_on_conflict=run.renumber_on_conflict,
        mapping=run.mapping or [],
        problems=run.problems or [],
        counts=counts,
        progress_percent=round(100 * processed / total, 1) if total else 0.0,
        copies_per_minute=rate,
        created_by=run.created_by,
        created_at=run.created_at,
        planned_at=run.planned_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
        approval_request_id=run.approval_request_id,
        error=run.error,
    )


# --- runs -------------------------------------------------------------------------


@app.get("/runs", response_model=list[RunOut])
async def list_runs(
    _: str = Depends(require_admin), session: AsyncSession = Depends(get_session)
) -> list[RunOut]:
    runs = (await session.execute(select(ReorgRun).order_by(ReorgRun.created_at.desc()))).scalars()
    return [_out(r) for r in runs]


@app.post("/runs", response_model=RunOut, status_code=201)
async def create_run(
    payload: RunIn,
    principal: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> RunOut:
    run = ReorgRun(
        id=str(uuid.uuid4()),
        name=payload.name,
        state="draft",
        attribute=payload.attribute,
        renumber_on_conflict=payload.renumber_on_conflict,
        mapping=[row.model_dump() for row in payload.mapping],
        problems=[],
        counts={},
        notes={},
        created_by=principal,
        created_at=jobs.utcnow(),
    )
    session.add(run)
    await session.commit()
    await publish_event(
        "reorg.run.created", run.id, {"name": run.name, "rows": len(run.mapping)}, principal
    )
    return _out(run)


@app.get("/runs/{run_id}", response_model=RunOut)
async def get_run(
    run_id: str, _: str = Depends(require_admin), session: AsyncSession = Depends(get_session)
) -> RunOut:
    return _out(await _run(session, run_id))


@app.put("/runs/{run_id}", response_model=RunOut)
async def update_run(
    run_id: str,
    payload: RunIn,
    principal: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> RunOut:
    """Changes the mapping of a run that hasn't started; it is a draft again
    (the dry run must be repeated)."""
    run = await _run(session, run_id)
    if run.state not in _EDITABLE:
        raise HTTPException(
            status_code=409, detail=f"Ein Lauf im Zustand {run.state!r} ändert sich nicht"
        )
    run.name, run.attribute = payload.name, payload.attribute
    run.renumber_on_conflict = payload.renumber_on_conflict
    run.mapping = [row.model_dump() for row in payload.mapping]
    run.state, run.problems, run.counts, run.error = "draft", [], {}, None
    await session.execute(ReorgItem.__table__.delete().where(ReorgItem.run_id == run_id))
    await session.commit()
    return _out(run)


@app.post("/runs/{run_id}/plan", response_model=RunOut, status_code=202)
async def plan_run(
    run_id: str,
    principal: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> RunOut:
    """The dry run, in the background: lists and checks everything the run
    would change, without changing anything."""
    run = await _run(session, run_id)
    if run.state not in _PLANNABLE:
        raise HTTPException(
            status_code=409, detail=f"Ein Lauf im Zustand {run.state!r} wird nicht geplant"
        )
    if principal != run.created_by:
        # The dry run reads with the starter's rights: whoever plans owns it.
        run.created_by = principal
    run.state, run.error, run.heartbeat_at = "planning", None, None
    await session.commit()
    return _out(run)


@app.post("/runs/{run_id}/start", response_model=RunOut)
async def start_run(
    run_id: str,
    x_dms_maintenance_active: str = Header(default="false"),
    principal: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> RunOut:
    """Queues a planned run, or continues a paused or partly failed one (its
    failed items are tried again). Waits for the four-eyes approval when
    `reorg.run.start` needs one (once per run)."""
    if x_dms_maintenance_active.lower() == "true":
        raise HTTPException(
            status_code=503, detail="Systemweite Notfallsperre aktiv - Wartungsmodus"
        )
    run = await _run(session, run_id)
    if run.state not in _STARTABLE:
        raise HTTPException(
            status_code=409, detail=f"Ein Lauf im Zustand {run.state!r} startet nicht"
        )
    if principal != run.created_by:
        raise HTTPException(
            status_code=409,
            detail="Nur wer den Probelauf gemacht hat, startet den Lauf (seine Rechte gelten)",
        )
    if run.state in ("completed_with_errors", "failed"):
        await session.execute(
            update(ReorgItem)
            .where(ReorgItem.run_id == run_id, ReorgItem.state == "failed")
            .values(state="planned", error=None)
        )
    previous = run.state
    run.state, run.error, run.finished_at, run.pause_requested = "queued", None, None, False
    notes = dict(run.notes or {})
    if not notes.get("approved_by"):
        try:
            if await app.state.upstream.requires_approval(jobs.APPROVAL_ACTION):
                request = await app.state.upstream.request_approval(
                    action_type=jobs.APPROVAL_ACTION,
                    payload={"run_id": run.id, "name": run.name, "counts": run.counts or {},
                             "rows": len(run.mapping or [])},
                    actor=principal,
                )  # fmt: skip
                run.approval_request_id = request["id"]
                notes["state_before_approval"] = previous
                run.state = "awaiting_approval"
        except UpstreamError as exc:
            raise HTTPException(status_code=exc.status or 502, detail=exc.message) from exc
    run.notes = notes
    await session.commit()
    event = (
        "reorg.run.approval_requested" if run.state == "awaiting_approval" else "reorg.run.queued"
    )
    await publish_event(event, run.id, {"name": run.name, "counts": run.counts or {}}, principal)
    return _out(run)


@app.post("/runs/{run_id}/pause", response_model=RunOut)
async def pause_run(
    run_id: str, _: str = Depends(require_admin), session: AsyncSession = Depends(get_session)
) -> RunOut:
    """A running run stops after its current batch; a queued one right away.
    Starting again goes on where it stopped."""
    run = await _run(session, run_id)
    if run.state == "queued":
        run.state = "paused"
    elif run.state == "running":
        run.pause_requested = True
    else:
        raise HTTPException(
            status_code=409, detail=f"Ein Lauf im Zustand {run.state!r} pausiert nicht"
        )
    await session.commit()
    return _out(run)


@app.delete("/runs/{run_id}", status_code=204)
async def delete_run(
    run_id: str, _: str = Depends(require_admin), session: AsyncSession = Depends(get_session)
) -> None:
    run = await _run(session, run_id)
    if run.state in _BUSY:
        raise HTTPException(
            status_code=409, detail=f"Ein Lauf im Zustand {run.state!r} wird nicht gelöscht"
        )
    await session.delete(run)
    await session.commit()


@app.get("/runs/{run_id}/items", response_model=ItemPage)
async def list_items(
    run_id: str,
    kind: str | None = Query(default=None, pattern="^(folder|document|case)$"),
    state: str | None = Query(default=None, pattern="^(planned|done|failed|skipped)$"),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    _: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ItemPage:
    await _run(session, run_id)
    query = select(ReorgItem).where(ReorgItem.run_id == run_id)
    if kind:
        query = query.where(ReorgItem.kind == kind)
    if state:
        query = query.where(ReorgItem.state == state)
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    rows = (
        await session.execute(query.order_by(ReorgItem.position).limit(limit).offset(offset))
    ).scalars()
    return ItemPage(
        total=total or 0, items=[ItemOut.model_validate(r, from_attributes=True) for r in rows]
    )


@app.get("/runs/{run_id}/report")
async def run_report(
    run_id: str, _: str = Depends(require_admin), session: AsyncSession = Depends(get_session)
) -> dict:
    """What the run did: per kind, the renumbered reference numbers, the
    errors (up to 500)."""
    run = await _run(session, run_id)
    by_kind = {
        k: {"planned": 0, "done": 0, "failed": 0, "skipped": 0}
        for k in ("folder", "document", "case")
    }
    rows = (
        await session.execute(
            select(ReorgItem.kind, ReorgItem.state, func.count())
            .where(ReorgItem.run_id == run_id)
            .group_by(ReorgItem.kind, ReorgItem.state)
        )
    ).all()
    for kind, state, n in rows:
        by_kind[kind][state] = n
    renumbered = [
        {"document_id": r.object_id, "before": r.result.get("kennzeichen_before"),
         "after": r.result.get("kennzeichen_after")}
        for r in (
            await session.execute(
                select(ReorgItem).where(
                    ReorgItem.run_id == run_id, ReorgItem.kind == "document",
                    ReorgItem.state == "done",
                )
            )
        ).scalars()
        if (r.result or {}).get("renumbered")
    ]  # fmt: skip
    errors = [
        {"kind": r.kind, "object_id": r.object_id, "label": r.label, "error": r.error}
        for r in (
            await session.execute(
                select(ReorgItem)
                .where(ReorgItem.run_id == run_id, ReorgItem.state == "failed")
                .order_by(ReorgItem.position)
                .limit(500)
            )
        ).scalars()
    ]
    return {"run": _out(run).model_dump(mode="json"), "by_kind": by_kind,
            "renumbered": renumbered, "errors": errors}  # fmt: skip
