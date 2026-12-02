import asyncio
import hmac
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from dms_common import configure_logging
from dms_common.otel import setup_observability
from dms_common.shutdown import bounded_shutdown_step
from dms_common.version import component_version
from dms_db_base import build_engine, make_session_factory
from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from fleet_management_service import orchestration, repository
from fleet_management_service.agent_client import AgentError, FleetAgentClient
from fleet_management_service.models import (
    Base,
    FleetOperator,
    InstallationRun,
    ManagedInstallation,
    UpdatePlan,
)
from fleet_management_service.schemas import (
    ApprovalDecision,
    GroupCreate,
    GroupMemberAdd,
    GroupOut,
    InstallationRunOut,
    InstallationStatusOut,
    LicenseUploadRequest,
    ManagedInstallationCreate,
    ManagedInstallationCreateOut,
    ManagedInstallationOut,
    ManagedInstallationRotateKeyRequest,
    MarkDoneRequest,
    OperatorCreate,
    OperatorCreateOut,
    OperatorOut,
    ProvisionRequest,
    RolloutCreate,
    RolloutOut,
    RolloutStart,
    UpdatePlanCreate,
    UpdatePlanOut,
)
from fleet_management_service.settings import Settings

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)

# Swappable in tests (`app.state.agent_transport = httpx.MockTransport(...)`),
# so that a status query/provisioning run against an in-process stub of the
# target installation without a real network (same pattern as
# `federation-hub-service`'s `app.state.http_client` swap in tests).
_AGENT_TRANSPORT_STATE_KEY = "agent_transport"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS fleet"))
        await conn.run_sync(Base.metadata.create_all)
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.agent_transport = None

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis, exc_info=True)

    yield

    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name,
    version=component_version("fleet-management-service"),
    lifespan=lifespan,
)
setup_observability(app, settings)

# P67-S1: admin-ui now calls this service directly from the browser (the
# gateway can't proxy to it, same reasoning as `federation-hub-service`, see
# settings.py) - Starlette must intercept preflight OPTIONS requests before
# any route, so this is registered before the routes below, same ordering
# `federation-hub-service`/`gateway-service` already use.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=False,
)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with app.state.session_factory() as session:
        yield session


async def _require_fleet_operator(
    authorization: str = Header(default=""), session: AsyncSession = Depends(get_session)
) -> FleetOperator:
    """Gates every endpoint but `/healthz` and returns WHO is calling
    (P84-S4, ADR 0234; before, ADR 0172's single shared key only said "some
    operator"). Two ways in:
    - the environment's `fleet_operator_key` - the `bootstrap` operator (an
      admin). The env value stays authoritative: rotating it switches the
      accepted token at once, removing it locks that path (fail-closed, as
      before);
    - a minted operator token (`POST /operators`), matched by its sha256.
    Comparisons are timing-safe (`hmac.compare_digest`)."""
    token = authorization[len("Bearer ") :] if authorization.startswith("Bearer ") else ""
    if token:
        if settings.fleet_operator_key and hmac.compare_digest(token, settings.fleet_operator_key):
            return await repository.ensure_bootstrap_operator(session)
        operator = await repository.resolve_operator(session, token)
        if operator is not None:
            return operator
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Fehlender oder ungültiger Fleet-Operator-Schlüssel",
    )


async def _require_admin_operator(
    operator: FleetOperator = Depends(_require_fleet_operator),
) -> FleetOperator:
    """Minting and revoking operators is admin-only, so one compromised
    ordinary token can't mint more (ADR 0234)."""
    if not operator.is_admin:
        raise HTTPException(status_code=403, detail="Nur Admin-Operatoren dürfen das")
    return operator


def _agent_client(installation: ManagedInstallation) -> FleetAgentClient:
    return FleetAgentClient(
        gateway_base_url=installation.gateway_base_url,
        fleet_agent_api_key=installation.fleet_agent_api_key,
        timeout=settings.agent_request_timeout_seconds,
        transport=app.state.agent_transport,
    )


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "service": settings.service_name}


# --- Operators (P84-S4, ADR 0234) ------------------------------------------


@app.get("/operators/me", response_model=OperatorOut)
async def get_current_operator(operator: FleetOperator = Depends(_require_fleet_operator)):
    """Who the presented token belongs to - lets a UI show "signed in as"."""
    return operator


@app.get(
    "/operators",
    response_model=list[OperatorOut],
    dependencies=[Depends(_require_fleet_operator)],
)
async def list_operators(session: AsyncSession = Depends(get_session)):
    """Any operator may list operators; token values are never returned."""
    return await repository.list_operators(session)


@app.post("/operators", response_model=OperatorCreateOut, status_code=201)
async def create_operator(
    payload: OperatorCreate,
    _admin: FleetOperator = Depends(_require_admin_operator),
    session: AsyncSession = Depends(get_session),
):
    """Mints a new operator; the token is in this response only."""
    try:
        operator, token = await repository.create_operator(
            session, name=payload.name, is_admin=payload.is_admin
        )
    except repository.OperatorConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    return OperatorCreateOut(
        id=operator.id,
        name=operator.name,
        is_admin=operator.is_admin,
        created_at=operator.created_at,
        revoked_at=operator.revoked_at,
        token=token,
    )


@app.delete("/operators/{operator_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_operator(
    operator_id: str,
    _admin: FleetOperator = Depends(_require_admin_operator),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Sets `revoked_at`; the token stops working at once. The bootstrap
    operator is revoked by removing/rotating the env key instead."""
    try:
        await repository.revoke_operator(session, operator_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.OperatorConflictError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await session.commit()


@app.post(
    "/installations",
    response_model=ManagedInstallationCreateOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_fleet_operator)],
)
async def create_installation(
    payload: ManagedInstallationCreate, session: AsyncSession = Depends(get_session)
) -> ManagedInstallationCreateOut:
    installation, api_key = await repository.create_managed_installation(session, payload)
    await session.commit()
    return ManagedInstallationCreateOut(
        id=installation.id,
        display_name=installation.display_name,
        gateway_base_url=installation.gateway_base_url,
        created_at=installation.created_at,
        updated_at=installation.updated_at,
        fleet_agent_api_key=api_key,
    )


@app.get(
    "/installations",
    response_model=list[ManagedInstallationOut],
    dependencies=[Depends(_require_fleet_operator)],
)
async def list_installations(
    session: AsyncSession = Depends(get_session),
) -> list[ManagedInstallation]:
    """Deliberately without `fleet_agent_api_key` in the response model - the
    plaintext key is only returned once, at creation (see above)."""
    return await repository.list_managed_installations(session)


@app.delete(
    "/installations/{installation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(_require_fleet_operator)],
)
async def delete_installation(
    installation_id: str, session: AsyncSession = Depends(get_session)
) -> None:
    try:
        await repository.delete_managed_installation(session, installation_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.InUseError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()


@app.post(
    "/installations/{installation_id}/rotate-key",
    response_model=ManagedInstallationCreateOut,
    dependencies=[Depends(_require_fleet_operator)],
)
async def rotate_installation_key(
    installation_id: str,
    payload: ManagedInstallationRotateKeyRequest,
    session: AsyncSession = Depends(get_session),
) -> ManagedInstallationCreateOut:
    """Key rotation (Post-Roadmap Phase 21 Session 1, ADR 0084) - replaces
    the stored `fleet_agent_api_key` immediately, without a transition window
    (this service only PRESENTS the key, never verifies it itself - a "both
    keys briefly valid" window like `federation-hub-service`'s installation
    rotation doesn't make sense here). **Only updates this service's side** -
    the target installation continues to verify against its own, statically
    configured `DMS_FLEET_AGENT_API_KEY`; until an operator manually switches
    it to the new value returned here (and restarts), outgoing calls from
    this service to the installation fail with `401`/`403`. As with
    creation, the plaintext key is only returned in this single response."""
    try:
        installation, api_key = await repository.rotate_managed_installation_key(
            session, installation_id, new_api_key=payload.fleet_agent_api_key
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    return ManagedInstallationCreateOut(
        id=installation.id,
        display_name=installation.display_name,
        gateway_base_url=installation.gateway_base_url,
        created_at=installation.created_at,
        updated_at=installation.updated_at,
        fleet_agent_api_key=api_key,
    )


async def _fetch_status(installation: ManagedInstallation) -> InstallationStatusOut:
    client = _agent_client(installation)
    try:
        identity = await client.get_installation_identity()
        license_status = await client.get_license_status()
        try:
            replica_summary = await client.get_replica_summary()
        except Exception as exc:  # noqa: BLE001 - optional detail (P87-S3)
            logger.info(
                "fleet_agent_replica_summary_unavailable",
                extra={"installation_id": installation.id, "error": str(exc)},
            )
            replica_summary = None
        return InstallationStatusOut(
            id=installation.id,
            display_name=installation.display_name,
            reachable=True,
            installation_id=identity.get("id"),
            installation_display_name=identity.get("display_name"),
            license_status=license_status,
            replica_summary=replica_summary,
        )
    except Exception as exc:  # noqa: BLE001 - an unreachable installation
        # must not prevent the overview of the others (see schemas.py).
        logger.warning(
            "fleet_agent_status_unreachable",
            extra={"installation_id": installation.id, "error": str(exc)},
        )
        return InstallationStatusOut(
            id=installation.id,
            display_name=installation.display_name,
            reachable=False,
            error=str(exc),
        )
    finally:
        await client.close()


@app.get(
    "/installations/{installation_id}/status",
    response_model=InstallationStatusOut,
    dependencies=[Depends(_require_fleet_operator)],
)
async def get_installation_status(
    installation_id: str, session: AsyncSession = Depends(get_session)
) -> InstallationStatusOut:
    try:
        installation = await repository.get_managed_installation(session, installation_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return await _fetch_status(installation)


@app.get(
    "/installations/status",
    response_model=list[InstallationStatusOut],
    dependencies=[Depends(_require_fleet_operator)],
)
async def list_installation_statuses(
    session: AsyncSession = Depends(get_session),
) -> list[InstallationStatusOut]:
    """3a: "basic health overview" of the entire fleet - queried in parallel
    (`asyncio.gather`), so that a single slow/unreachable installation
    doesn't dominate the response time for the others."""
    installations = await repository.list_managed_installations(session)
    return list(await asyncio.gather(*(_fetch_status(i) for i in installations)))


@app.post(
    "/installations/{installation_id}/license", dependencies=[Depends(_require_fleet_operator)]
)
async def push_license(
    installation_id: str,
    payload: LicenseUploadRequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """3a: "license assignment/renewal" - passes the license token through
    the target installation's gateway to its `license-service`, see
    `agent_client.FleetAgentClient.upload_license`."""
    try:
        installation = await repository.get_managed_installation(session, installation_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    client = _agent_client(installation)
    try:
        return await client.upload_license(payload.license_token)
    except AgentError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    finally:
        await client.close()


@app.post(
    "/installations/{installation_id}/provision", dependencies=[Depends(_require_fleet_operator)]
)
async def provision_installation(
    installation_id: str,
    payload: ProvisionRequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """3a: "central provisioning of new installations from a configuration
    template" - `payload.config_document` is a regular 7.3 configuration
    document (e.g. the export of a reference installation, or in the future
    a curated package from Phase 17); this service itself does not curate a
    template library."""
    try:
        installation = await repository.get_managed_installation(session, installation_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    client = _agent_client(installation)
    try:
        return await client.provision_config(payload.config_document, categories=payload.categories)
    except AgentError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    finally:
        await client.close()


# --- Fleet update orchestration (3a extension, P13-S2b) --------------------


async def _group_out(session: AsyncSession, group) -> GroupOut:
    member_ids = await repository.list_group_member_ids(session, group.id)
    return GroupOut(
        id=group.id, name=group.name, created_at=group.created_at, installation_ids=member_ids
    )


@app.post(
    "/groups",
    response_model=GroupOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_fleet_operator)],
)
async def create_group(
    payload: GroupCreate, session: AsyncSession = Depends(get_session)
) -> GroupOut:
    try:
        group = await repository.create_group(session, payload.name)
    except repository.InUseError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    return await _group_out(session, group)


@app.get("/groups", response_model=list[GroupOut], dependencies=[Depends(_require_fleet_operator)])
async def list_groups(session: AsyncSession = Depends(get_session)) -> list[GroupOut]:
    groups = await repository.list_groups(session)
    return [await _group_out(session, g) for g in groups]


@app.post(
    "/groups/{group_id}/members",
    response_model=GroupOut,
    dependencies=[Depends(_require_fleet_operator)],
)
async def add_group_member(
    group_id: str, payload: GroupMemberAdd, session: AsyncSession = Depends(get_session)
) -> GroupOut:
    try:
        await repository.add_group_member(session, group_id, payload.installation_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    group = await repository.get_group(session, group_id)
    await session.commit()
    return await _group_out(session, group)


@app.delete(
    "/groups/{group_id}/members/{installation_id}",
    response_model=GroupOut,
    dependencies=[Depends(_require_fleet_operator)],
)
async def remove_group_member(
    group_id: str, installation_id: str, session: AsyncSession = Depends(get_session)
) -> GroupOut:
    try:
        await repository.remove_group_member(session, group_id, installation_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    group = await repository.get_group(session, group_id)
    await session.commit()
    return await _group_out(session, group)


@app.delete(
    "/groups/{group_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(_require_fleet_operator)],
)
async def delete_group(group_id: str, session: AsyncSession = Depends(get_session)) -> None:
    try:
        await repository.delete_group(session, group_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.InUseError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()


@app.post(
    "/plans",
    response_model=UpdatePlanOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_fleet_operator)],
)
async def create_plan(
    payload: UpdatePlanCreate, session: AsyncSession = Depends(get_session)
) -> UpdatePlan:
    try:
        orchestration.validate_steps([step.model_dump() for step in payload.steps])
    except orchestration.PlanValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    plan = await repository.create_update_plan(session, payload)
    await session.commit()
    return plan


@app.get(
    "/plans", response_model=list[UpdatePlanOut], dependencies=[Depends(_require_fleet_operator)]
)
async def list_plans(session: AsyncSession = Depends(get_session)) -> list[UpdatePlan]:
    return await repository.list_update_plans(session)


@app.get(
    "/plans/{plan_id}",
    response_model=UpdatePlanOut,
    dependencies=[Depends(_require_fleet_operator)],
)
async def get_plan(plan_id: str, session: AsyncSession = Depends(get_session)) -> UpdatePlan:
    try:
        return await repository.get_update_plan(session, plan_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete(
    "/plans/{plan_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(_require_fleet_operator)],
)
async def delete_plan(plan_id: str, session: AsyncSession = Depends(get_session)) -> None:
    """P88-S1: `409` while a rollout uses the plan."""
    try:
        await repository.delete_update_plan(session, plan_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.InUseError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()


async def _run_out(
    session: AsyncSession, run: InstallationRun, plan: UpdatePlan
) -> InstallationRunOut:
    installation = await repository.get_managed_installation(session, run.installation_id)
    step = repository.current_step(plan, run)
    return InstallationRunOut(
        id=run.id,
        installation_id=run.installation_id,
        installation_display_name=installation.display_name,
        current_step_index=run.current_step_index,
        current_step_name=step["name"] if step else None,
        status=run.status,
        last_outcome=run.last_outcome,
        error_message=run.error_message,
        proposed_by=run.proposed_by,
        started_at=run.started_at,
        updated_at=run.updated_at,
        completed_at=run.completed_at,
    )


async def _rollout_out(session: AsyncSession, rollout) -> RolloutOut:
    plan = await repository.get_update_plan(session, rollout.plan_id)
    runs = await repository.list_runs_for_rollout(session, rollout.id)
    return RolloutOut(
        id=rollout.id,
        plan_id=rollout.plan_id,
        name=rollout.name,
        group_id=rollout.group_id,
        status=rollout.status,
        created_at=rollout.created_at,
        started_at=rollout.started_at,
        started_by=rollout.started_by,
        runs=[await _run_out(session, r, plan) for r in runs],
    )


@app.post(
    "/rollouts",
    response_model=RolloutOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_fleet_operator)],
)
async def create_rollout(payload: RolloutCreate, session: AsyncSession = Depends(get_session)):
    try:
        rollout, _runs = await repository.create_rollout(session, payload)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    return await _rollout_out(session, rollout)


@app.get(
    "/rollouts", response_model=list[RolloutOut], dependencies=[Depends(_require_fleet_operator)]
)
async def list_rollouts(session: AsyncSession = Depends(get_session)):
    rollouts = await repository.list_rollouts(session)
    return [await _rollout_out(session, r) for r in rollouts]


@app.get(
    "/rollouts/{rollout_id}",
    response_model=RolloutOut,
    dependencies=[Depends(_require_fleet_operator)],
)
async def get_rollout(rollout_id: str, session: AsyncSession = Depends(get_session)):
    try:
        rollout = await repository.get_rollout(session, rollout_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return await _rollout_out(session, rollout)


@app.delete(
    "/rollouts/{rollout_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(_require_fleet_operator)],
)
async def delete_rollout(rollout_id: str, session: AsyncSession = Depends(get_session)) -> None:
    """P88-S1: drafts, completed and cancelled rollouts only (`409` while
    running)."""
    try:
        await repository.delete_rollout(session, rollout_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.InUseError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()


@app.post(
    "/rollouts/{rollout_id}/start",
    response_model=RolloutOut,
    dependencies=[Depends(_require_fleet_operator)],
)
async def start_rollout(
    rollout_id: str,
    payload: RolloutStart,
    operator: FleetOperator = Depends(_require_fleet_operator),
    session: AsyncSession = Depends(get_session),
):
    """3a: "a wave must be started explicitly" - sets every not-yet-started
    `InstallationRun` to the waiting state of its first step
    (``wait_external``); a `verify` first step must still be explicitly
    attempted via `POST .../advance`, no implicit auto-start (a step-type
    behavior, not a special rule for step 0)."""
    try:
        rollout = await repository.get_rollout(session, rollout_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if rollout.status != "draft":
        raise HTTPException(
            status_code=409, detail=f"Rollout ist bereits im Status {rollout.status!r}"
        )
    await repository.start_rollout(session, rollout, started_by=operator.name)
    runs = await repository.list_runs_for_rollout(session, rollout_id)
    for run in runs:
        await repository.set_run_status(session, run, status="wait_external")
    await session.commit()
    return await _rollout_out(session, rollout)


@app.post(
    "/rollouts/{rollout_id}/cancel",
    response_model=RolloutOut,
    dependencies=[Depends(_require_fleet_operator)],
)
async def cancel_rollout(rollout_id: str, session: AsyncSession = Depends(get_session)):
    """P88-S1: stops a running rollout for good (`409` otherwise); its runs
    keep their state, and it can be deleted afterwards."""
    try:
        rollout = await repository.get_rollout(session, rollout_id)
        await repository.cancel_rollout(session, rollout)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.InUseError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    return await _rollout_out(session, rollout)


async def _load_run_context(session: AsyncSession, rollout_id: str, installation_id: str):
    try:
        rollout = await repository.get_rollout(session, rollout_id)
        run = await repository.get_run(session, rollout_id, installation_id)
        plan = await repository.get_update_plan(session, rollout.plan_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    # P88-S1: a cancelled (or not yet started) rollout's runs are frozen.
    if rollout.status != "running":
        raise HTTPException(
            status_code=409, detail=f"Rollout ist im Status {rollout.status!r}, nicht 'running'"
        )
    return rollout, run, plan


@app.post(
    "/rollouts/{rollout_id}/installations/{installation_id}/advance",
    response_model=InstallationRunOut,
    dependencies=[Depends(_require_fleet_operator)],
)
async def advance_installation_run(
    rollout_id: str, installation_id: str, session: AsyncSession = Depends(get_session)
):
    """Only for ``step_type="verify"`` steps - fetches `_fetch_status()` of
    the target installation and converts the result into one of the five
    error decisions (or success). ``"gate"`` steps are not confirmed here,
    but via `mark-done` (see there)."""
    rollout, run, plan = await _load_run_context(session, rollout_id, installation_id)
    step = repository.current_step(plan, run)
    if step is None:
        raise HTTPException(
            status_code=400, detail="Rollout für diese Installation bereits abgeschlossen"
        )
    if step["step_type"] != "verify":
        raise HTTPException(
            status_code=400,
            detail="Aktueller Schritt ist ein 'gate'-Schritt - mit mark-done bestätigen",
        )
    if run.status not in {"wait_external", "retry_later"}:
        raise HTTPException(
            status_code=409,
            detail=f"Schritt ist im Status {run.status!r} - advance hier nicht anwendbar",
        )
    installation = await repository.get_managed_installation(session, installation_id)
    status_out = await _fetch_status(installation)
    if not status_out.reachable:
        await repository.set_run_status(
            session,
            run,
            status="retry_later",
            last_outcome="retry_later",
            error_message=status_out.error,
        )
    elif status_out.license_status is None or status_out.license_status.get("valid") is False:
        await repository.set_run_status(
            session,
            run,
            status="recoverable_failed",
            last_outcome="recoverable_failed",
            error_message="Installation erreichbar, aber Lizenzstatus nach dem Schritt ungültig",
        )
    else:
        await repository.advance_run(session, run, plan)
        await repository.complete_rollout_if_done(session, rollout)
    await session.commit()
    return await _run_out(session, run, plan)


@app.post(
    "/rollouts/{rollout_id}/installations/{installation_id}/mark-done",
    response_model=InstallationRunOut,
    dependencies=[Depends(_require_fleet_operator)],
)
async def mark_installation_run_done(
    rollout_id: str,
    installation_id: str,
    payload: MarkDoneRequest,
    operator: FleetOperator = Depends(_require_fleet_operator),
    session: AsyncSession = Depends(get_session),
):
    """Confirms a ``"gate"`` step (scope lock/maintenance mode set, rolling
    update performed, backup taken, finally approved - 3a) - the actual
    execution lies outside this service (see ADR 0038); `payload.outcome`
    lets the operator who performed the action choose any of the four
    reportable error decisions."""
    rollout, run, plan = await _load_run_context(session, rollout_id, installation_id)
    step = repository.current_step(plan, run)
    if step is None or step["step_type"] != "gate":
        raise HTTPException(
            status_code=400,
            detail="Aktueller Schritt ist kein 'gate'-Schritt oder bereits abgeschlossen",
        )
    if run.status != "wait_external":
        raise HTTPException(
            status_code=409,
            detail=f"Schritt ist im Status {run.status!r} - mark-done hier nicht anwendbar",
        )
    if payload.outcome not in orchestration.REPORTABLE_GATE_OUTCOMES:
        raise HTTPException(status_code=422, detail=f"Unbekanntes outcome {payload.outcome!r}")
    if payload.outcome != "success":
        await repository.set_run_status(
            session,
            run,
            status=payload.outcome,
            last_outcome=payload.outcome,
            error_message=payload.detail,
        )
    elif step.get("requires_approval"):
        await repository.propose_run(session, run, actor=operator.name)
    else:
        await repository.advance_run(session, run, plan)
        await repository.complete_rollout_if_done(session, rollout)
    await session.commit()
    return await _run_out(session, run, plan)


@app.post(
    "/rollouts/{rollout_id}/installations/{installation_id}/approve",
    response_model=InstallationRunOut,
    dependencies=[Depends(_require_fleet_operator)],
)
async def approve_installation_run(
    rollout_id: str,
    installation_id: str,
    payload: ApprovalDecision,
    operator: FleetOperator = Depends(_require_fleet_operator),
    session: AsyncSession = Depends(get_session),
):
    """Reuse of the generic four-eyes principle (4.3) at the fleet level:
    separate proposal/approval step, enforced via two separate API calls
    (`mark-done` proposes, `approve` confirms) - the approving operator must
    differ from the original `proposed_by`. Since P84-S4 (ADR 0234) both are
    verified operator identities from their own bearer tokens; before, both
    were free-text `actor` fields anyone could fill in."""
    rollout, run, plan = await _load_run_context(session, rollout_id, installation_id)
    if run.status != "manual_required":
        raise HTTPException(
            status_code=409, detail=f"Schritt ist im Status {run.status!r} - keine offene Freigabe"
        )
    if operator.name == run.proposed_by:
        raise HTTPException(
            status_code=409,
            detail="Freigabe durch dieselbe Person wie der Vorschlag ist nicht erlaubt (4.3)",
        )
    await repository.advance_run(session, run, plan)
    await repository.complete_rollout_if_done(session, rollout)
    await session.commit()
    return await _run_out(session, run, plan)


@app.post(
    "/rollouts/{rollout_id}/installations/{installation_id}/reject",
    response_model=InstallationRunOut,
    dependencies=[Depends(_require_fleet_operator)],
)
async def reject_installation_run(
    rollout_id: str,
    installation_id: str,
    payload: ApprovalDecision,
    operator: FleetOperator = Depends(_require_fleet_operator),
    session: AsyncSession = Depends(get_session),
):
    rollout, run, plan = await _load_run_context(session, rollout_id, installation_id)
    if run.status != "manual_required":
        raise HTTPException(
            status_code=409, detail=f"Schritt ist im Status {run.status!r} - keine offene Freigabe"
        )
    await repository.set_run_status(
        session,
        run,
        status="recoverable_failed",
        last_outcome="recoverable_failed",
        error_message=f"Abgelehnt von {operator.name}: {payload.reason or 'kein Grund angegeben'}",
    )
    await session.commit()
    return await _run_out(session, run, plan)


@app.post(
    "/rollouts/{rollout_id}/installations/{installation_id}/retry",
    response_model=InstallationRunOut,
    dependencies=[Depends(_require_fleet_operator)],
)
async def retry_installation_run(
    rollout_id: str, installation_id: str, session: AsyncSession = Depends(get_session)
):
    """For ``retry_later``/``recoverable_failed`` (3a: "the operator can
    deliberately retry") - resets the current step back to the waiting
    state, without changing the step index."""
    rollout, run, plan = await _load_run_context(session, rollout_id, installation_id)
    if run.status not in {"retry_later", "recoverable_failed"}:
        raise HTTPException(
            status_code=409,
            detail=f"Schritt ist im Status {run.status!r} - retry hier nicht anwendbar",
        )
    await repository.set_run_status(session, run, status="wait_external")
    await session.commit()
    return await _run_out(session, run, plan)


@app.post(
    "/rollouts/{rollout_id}/installations/{installation_id}/acknowledge-fatal",
    response_model=InstallationRunOut,
    dependencies=[Depends(_require_fleet_operator)],
)
async def acknowledge_fatal_installation_run(
    rollout_id: str, installation_id: str, session: AsyncSession = Depends(get_session)
):
    """For ``fatal_contract`` (3a: "must be corrected before any further
    attempt") - deliberately its own, explicit endpoint instead of `retry`:
    an operator must actively confirm that the plan/configuration was
    corrected before a new attempt becomes possible at all."""
    rollout, run, plan = await _load_run_context(session, rollout_id, installation_id)
    if run.status != "fatal_contract":
        raise HTTPException(
            status_code=409,
            detail=f"Schritt ist im Status {run.status!r} - acknowledge-fatal hier nicht anwendbar",
        )
    await repository.set_run_status(session, run, status="wait_external")
    await session.commit()
    return await _run_out(session, run, plan)
