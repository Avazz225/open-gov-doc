import asyncio
import contextlib
import hmac
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import httpx
from dms_common import configure_logging
from dms_common.otel import setup_observability
from dms_common.shutdown import bounded_shutdown_step
from dms_common.version import component_version
from dms_db_base import build_engine, make_session_factory
from dms_tenant_identity import broker
from dms_tenant_identity import tenant as tenant_identity
from fastapi import Depends, FastAPI, Header, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware
from keycloak import KeycloakAdmin
from keycloak.exceptions import KeycloakError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fleet_management_service import (
    bundle,
    migrations,
    orchestration,
    repository,
    rollout_metrics,
)
from fleet_management_service.agent_client import AgentError, FleetAgentClient
from fleet_management_service.models import (
    FleetOperator,
    InstallationRun,
    ManagedInstallation,
    Tenant,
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
    TenantBundle,
    TenantComponents,
    TenantCreate,
    TenantCreated,
    TenantDeleted,
    TenantOut,
    TenantQuotas,
    TenantUsage,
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
    # Schema migrations (P105-S55, ADR 0260): applied once, journaled,
    # under an advisory lock; `migrations.py` holds the steps.
    app.state.schema = (await migrations.build_runner(engine).run()).as_dict()
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.agent_transport = None
    # P105-S49: share notices between tenants, relayed in the background.
    relay_task = (
        asyncio.create_task(_share_relay_loop())
        if settings.share_relay_interval_seconds > 0
        else None
    )

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis, exc_info=True)

    yield

    if relay_task is not None:
        relay_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await relay_task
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


@app.get("/metrics", include_in_schema=False)
async def metrics(session: AsyncSession = Depends(get_session)) -> Response:
    """Rollout progress (P106-S4, `rollout_metrics`)."""
    return Response(
        content=await rollout_metrics.render(session), media_type=rollout_metrics.CONTENT_TYPE
    )


@app.get("/healthz")
def healthz() -> dict:
    return {
        "status": "ok",
        "service": settings.service_name,
        "schema": getattr(app.state, "schema", None),
    }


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
        try:
            schema_summary = await client.get_schema_summary()
        except Exception as exc:  # noqa: BLE001 - optional detail (P106-S4)
            logger.info(
                "fleet_agent_schema_summary_unavailable",
                extra={"installation_id": installation.id, "error": str(exc)},
            )
            schema_summary = None
        return InstallationStatusOut(
            id=installation.id,
            display_name=installation.display_name,
            reachable=True,
            installation_id=identity.get("id"),
            installation_display_name=identity.get("display_name"),
            license_status=license_status,
            replica_summary=replica_summary,
            schema_summary=schema_summary,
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
    error decisions (or success). Since P106-S4 a schema that hasn't
    converged (pending steps, or instances on different steps) is
    ``retry_later``. ``"gate"`` steps are not confirmed here,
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
    elif (not_converged := _schema_not_converged(status_out.schema_summary)) is not None:
        # P106-S4 (ADR 0290 Decision 5): old and new pods still disagree, or a
        # migration step is pending - the upgrade isn't finished there yet.
        await repository.set_run_status(
            session,
            run,
            status="retry_later",
            last_outcome="retry_later",
            error_message=f"Schema noch nicht auf letztem Stand: {', '.join(not_converged)}",
        )
    else:
        await repository.advance_run(session, run, plan)
        await repository.complete_rollout_if_done(session, rollout)
    await session.commit()
    return await _run_out(session, run, plan)


def _schema_not_converged(summary: dict | None) -> list[str] | None:
    """The service types that haven't converged on their last migration step,
    or None when all have - or the installation can't tell (an older one
    without `/schema/summary`: the verify step works as before)."""
    if not summary or summary.get("converged", True):
        return None
    return list(summary.get("not_converged") or ["?"])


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


# --- Tenants of the platform (P105-S45, ADR 0288 Decision 4) ---------------
#
# A tenant is a managed installation with a platform record: which shared
# components it uses, quotas, its configuration template, its state. Its
# Keycloak side (client, service account, directory, SAML, suspension) is
# done here with the platform's master admin; its database, NATS account and
# bucket by the operator with the bundle's steps (ADR 0038: no remote control).


def _keycloak_admin() -> KeycloakAdmin:
    if not settings.platform_keycloak_url or not settings.platform_keycloak_admin_password:
        raise HTTPException(
            status_code=409,
            detail="Das gemeinsame Keycloak der Plattform ist nicht eingerichtet "
            "(DMS_PLATFORM_KEYCLOAK_URL, DMS_PLATFORM_KEYCLOAK_ADMIN_PASSWORD)",
        )
    return KeycloakAdmin(
        server_url=settings.platform_keycloak_url,
        username=settings.platform_keycloak_admin_username,
        password=settings.platform_keycloak_admin_password,
        realm_name="master",
        user_realm_name="master",
    )


def _keycloak_message(exc: KeycloakError) -> str:
    body = exc.error_message
    if isinstance(body, bytes):
        body = body.decode(errors="replace")
    return f"Keycloak: {str(body)[:300]}"


def _shared_keycloak(tenant: Tenant) -> bool:
    return tenant.components.get("keycloak") == "shared"


def _tenant_out(tenant: Tenant, usage: TenantUsage | None = None) -> TenantOut:
    return TenantOut(
        id=tenant.id,
        display_name=tenant.display_name,
        status=tenant.status,
        components=TenantComponents(**tenant.components),
        quotas=TenantQuotas(**(tenant.quotas or {})),
        installation_id=tenant.installation_id,
        has_template=tenant.template is not None,
        template_applied_at=tenant.template_applied_at,
        identity_applied_at=tenant.identity_applied_at,
        identity_result=tenant.identity_result,
        suspended_at=tenant.suspended_at,
        suspended_by=tenant.suspended_by,
        deletion_requested_by=tenant.deletion_requested_by,
        deletion_requested_at=tenant.deletion_requested_at,
        deleted_by=tenant.deleted_by,
        deleted_at=tenant.deleted_at,
        created_by=tenant.created_by,
        created_at=tenant.created_at,
        updated_at=tenant.updated_at,
        usage=usage,
    )


async def _get_tenant(session: AsyncSession, tenant_id: str) -> Tenant:
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail=f"Mandant {tenant_id!r} unbekannt")
    return tenant


async def _tenant_installation(session: AsyncSession, tenant: Tenant) -> ManagedInstallation:
    if tenant.installation_id is None:
        raise HTTPException(status_code=409, detail="Der Mandant hat keine Installation mehr")
    return await repository.get_managed_installation(session, tenant.installation_id)


def _dedicated_keycloak_urls(payload: TenantCreate, components: dict) -> dict | None:
    """A dedicated Keycloak's addresses for the brokering step (P105-S50):
    given, or on the development platform from the port offset and the
    platform-network name docker-compose.tenant-keycloak.yml gives it."""
    if components["keycloak"] != "dedicated":
        return None
    public, internal = payload.keycloak_public_url, payload.keycloak_internal_url
    if payload.compose_port_offset is not None:
        public = public or bundle.dev_url("KEYCLOAK_PORT", payload.compose_port_offset)
        internal = internal or f"http://{payload.id}-keycloak:8080"
    return {"public": public, "internal": internal}


def _require_state(tenant: Tenant, *allowed: str) -> None:
    if tenant.status not in allowed:
        raise HTTPException(status_code=409, detail=f"Mandant ist im Status {tenant.status!r}")


@app.post("/tenants", response_model=TenantCreated, status_code=status.HTTP_201_CREATED)
async def create_tenant(
    payload: TenantCreate,
    operator: FleetOperator = Depends(_require_fleet_operator),
    session: AsyncSession = Depends(get_session),
) -> TenantCreated:
    """Registers the tenant and its installation, sets up its Keycloak side
    when Keycloak is shared, and returns the bundle - the only time its
    passwords are shown."""
    if await session.get(Tenant, payload.id) is not None:
        raise HTTPException(status_code=409, detail=f"Mandant {payload.id!r} existiert bereits")
    components = payload.components.model_dump()
    user_ui_url, admin_ui_url = payload.user_ui_url, payload.admin_ui_url
    if payload.compose_port_offset is not None and any(
        components[c] != "shared" for c in ("postgres", "nats", "s3")
    ):
        raise HTTPException(
            status_code=422,
            detail="Die Compose-Datei der Entwicklungsplattform gibt es nur mit gemeinsamem "
            "Postgres, NATS und S3 (Keycloak darf eigen sein)",
        )
    if payload.compose_port_offset is not None:
        # The development platform's UIs are the stack's ports plus the offset.
        user_ui_url = user_ui_url or bundle.dev_url("USER_UI_PORT", payload.compose_port_offset)
        admin_ui_url = admin_ui_url or bundle.dev_url("ADMIN_UI_PORT", payload.compose_port_offset)
    passwords = bundle.generate_secrets(payload.id)
    names = bundle.names(payload.id)
    realm = settings.platform_tenant_realm
    if components["keycloak"] == "shared":
        admin = _keycloak_admin()

        def setup() -> None:
            try:
                admin.get_realm(realm)
            except KeycloakError as exc:
                raise HTTPException(
                    status_code=409,
                    detail=f"Der gemeinsame Realm {realm!r} fehlt "
                    "(scripts/platform/tenant-keycloak.py legt ihn mit dem ersten Mandanten an)",
                ) from exc
            tenant_identity.ensure_platform_client(
                admin, realm, payload.id, names["keycloak_client"], passwords["keycloak_client"]
            )
            tenant_identity.ensure_tenant_admin_account(
                admin, realm, payload.id, secret=passwords["keycloak_admin_client"]
            )
            tenant_identity.set_directory_entry(
                admin,
                realm,
                payload.id,
                display_name=payload.display_name,
                user_ui_url=user_ui_url,
                admin_ui_url=admin_ui_url,
            )

        try:
            await asyncio.to_thread(setup)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeycloakError as exc:
            raise HTTPException(status_code=502, detail=_keycloak_message(exc)) from exc
    installation, _ = await repository.create_managed_installation(
        session,
        ManagedInstallationCreate(
            display_name=payload.display_name,
            gateway_base_url=payload.gateway_base_url,
            fleet_agent_api_key=passwords["platform_key"],
        ),
    )
    now = datetime.now(UTC)
    tenant = Tenant(
        id=payload.id,
        display_name=payload.display_name,
        status="active",
        components=components,
        quotas=payload.quotas.model_dump(),
        installation_id=installation.id,
        template=payload.template,
        directory_entry={
            "display_name": payload.display_name,
            "user_ui_url": user_ui_url,
            "admin_ui_url": admin_ui_url,
        },
        keycloak_urls=_dedicated_keycloak_urls(payload, components),
        created_by=operator.name,
        created_at=now,
        updated_at=now,
    )
    session.add(tenant)
    await session.commit()
    values, secrets_list = bundle.helm(
        payload.id,
        payload.display_name,
        passwords,
        components,
        realm=realm,
        platform={
            "postgres_host": settings.platform_postgres_host,
            "nats_host": settings.platform_nats_host,
            "s3_endpoint": settings.platform_s3_endpoint,
            "keycloak_url": settings.platform_keycloak_internal_url,
            "namespace": settings.platform_namespace,
        },
    )
    compose = None
    if payload.compose_port_offset is not None:
        compose = bundle.compose_env(
            payload.id,
            payload.display_name,
            passwords,
            realm=realm,
            port_offset=payload.compose_port_offset,
            keycloak_dedicated=components["keycloak"] == "dedicated",
        )
    return TenantCreated(
        tenant=_tenant_out(tenant),
        bundle=TenantBundle(
            compose_env=compose,
            helm_values=values,
            kubernetes_secrets=secrets_list,
            steps=bundle.steps(
                payload.id,
                components,
                compose=compose is not None,
                template=payload.template is not None,
            ),
        ),
    )


@app.get(
    "/tenants", response_model=list[TenantOut], dependencies=[Depends(_require_fleet_operator)]
)
async def list_tenants(session: AsyncSession = Depends(get_session)) -> list[TenantOut]:
    rows = (await session.execute(select(Tenant).order_by(Tenant.id))).scalars().all()
    return [_tenant_out(t) for t in rows]


@app.get(
    "/tenants/{tenant_id}",
    response_model=TenantOut,
    dependencies=[Depends(_require_fleet_operator)],
)
async def get_tenant(tenant_id: str, session: AsyncSession = Depends(get_session)) -> TenantOut:
    """With the number of the tenant's people against its quota (from the
    shared realm; storage isn't measured yet)."""
    tenant = await _get_tenant(session, tenant_id)
    usage = None
    if _shared_keycloak(tenant) and tenant.status != "deleted" and settings.platform_keycloak_url:
        admin = _keycloak_admin()
        try:
            people = await asyncio.to_thread(
                tenant_identity.tenant_people, admin, settings.platform_tenant_realm, tenant.id
            )
            limit = (tenant.quotas or {}).get("users")
            usage = TenantUsage(
                users=len(people), users_over_quota=bool(limit) and len(people) > limit
            )
        except KeycloakError:
            usage = TenantUsage()
    return _tenant_out(tenant, usage)


async def _set_suspended(
    tenant_id: str, operator: FleetOperator, session: AsyncSession, suspend: bool
):
    tenant = await _get_tenant(session, tenant_id)
    _require_state(tenant, "active" if suspend else "suspended")
    brokered = bool((tenant.identity_result or {}).get("brokering"))
    if _shared_keycloak(tenant) or brokered:
        admin = _keycloak_admin()
        try:
            if _shared_keycloak(tenant):
                await asyncio.to_thread(
                    tenant_identity.set_clients_enabled,
                    admin,
                    settings.platform_tenant_realm,
                    tenant.id,
                    not suspend,
                )
            # P105-S52: its people aren't admitted as guests elsewhere either
            # (their sign-in there runs through the other tenant's client).
            await asyncio.to_thread(
                tenant_identity.set_suspended_mark,
                admin,
                settings.platform_tenant_realm,
                tenant.id,
                suspend,
            )
        except KeycloakError as exc:
            raise HTTPException(status_code=502, detail=_keycloak_message(exc)) from exc
    now = datetime.now(UTC)
    tenant.status = "suspended" if suspend else "active"
    tenant.suspended_at = now if suspend else None
    tenant.suspended_by = operator.name if suspend else None
    tenant.updated_at = now
    await session.commit()
    return _tenant_out(tenant)


@app.post("/tenants/{tenant_id}/suspend", response_model=TenantOut)
async def suspend_tenant(
    tenant_id: str,
    operator: FleetOperator = Depends(_require_fleet_operator),
    session: AsyncSession = Depends(get_session),
) -> TenantOut:
    """Nobody of the tenant gets a token any more: its clients in the shared
    realm are switched off (tokens already issued run out within minutes),
    and - since P105-S52 - the other tenants admit none of its people as
    guests (root group mark, tenant directory).
    Its installation keeps running; maintenance mode on it stays a gate the
    operator sets there (ADR 0038). A dedicated Keycloak: only the state."""
    return await _set_suspended(tenant_id, operator, session, True)


@app.post("/tenants/{tenant_id}/resume", response_model=TenantOut)
async def resume_tenant(
    tenant_id: str,
    operator: FleetOperator = Depends(_require_fleet_operator),
    session: AsyncSession = Depends(get_session),
) -> TenantOut:
    return await _set_suspended(tenant_id, operator, session, False)


@app.post("/tenants/{tenant_id}/identity/apply", response_model=TenantOut)
async def apply_tenant_identity(
    tenant_id: str,
    all: bool = False,  # noqa: A002 - the query parameter's name
    operator: FleetOperator = Depends(_require_fleet_operator),
    session: AsyncSession = Depends(get_session),
) -> TenantOut:
    """Applies the tenant's directory and SAML settings to the shared realm
    (P105-S44: the tenant can't, it has no realm-wide rights) and reports
    the result back to it."""
    tenant = await _get_tenant(session, tenant_id)
    _require_state(tenant, "active", "suspended")
    if not _shared_keycloak(tenant):
        raise HTTPException(status_code=409, detail="Der Mandant hat ein eigenes Keycloak")
    installation = await _tenant_installation(session, tenant)
    client = _agent_client(installation)
    try:
        identity = await client.get_identity()
        if (
            identity.get("tenant") != tenant.id
            or identity.get("realm") != settings.platform_tenant_realm
        ):
            raise HTTPException(
                status_code=409,
                detail=f"Die Installation antwortet als {identity.get('tenant')!r}/"
                f"{identity.get('realm')!r}",
            )
        admin = _keycloak_admin()
        report = await asyncio.to_thread(
            tenant_identity.apply_identity,
            admin,
            identity,
            keycloak_base_url=settings.platform_keycloak_url,
            keycloak_public_base_url=settings.platform_keycloak_public_url
            or settings.platform_keycloak_url,
            apply_all=all,
        )
        await client.report_identity(report)
    except AgentError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        await client.close()
    tenant.identity_applied_at = tenant.updated_at = datetime.now(UTC)
    tenant.identity_result = report
    await session.commit()
    return _tenant_out(tenant)


# --- brokering with a dedicated Keycloak (P105-S50, ADR 0288) --------------


async def _tenant_directory(session: AsyncSession) -> list[dict]:
    """The platform's tenants as a dedicated tenant needs them (it can't read
    the shared realm's root groups)."""
    rows = (await session.execute(select(Tenant).order_by(Tenant.id))).scalars().all()
    result = []
    for t in rows:
        if t.status not in ("active", "suspended"):
            continue
        entry = t.directory_entry or {}
        result.append(
            {
                "id": t.id,
                "display_name": entry.get("display_name") or t.display_name,
                "user_ui_url": entry.get("user_ui_url"),
                "admin_ui_url": entry.get("admin_ui_url"),
                "keycloak": t.components.get("keycloak", "shared"),
                "suspended": t.status == "suspended",
            }
        )
    return result


@app.post("/tenants/{tenant_id}/brokering/apply", response_model=TenantOut)
async def apply_tenant_brokering(
    tenant_id: str,
    operator: FleetOperator = Depends(_require_fleet_operator),
    session: AsyncSession = Depends(get_session),
) -> TenantOut:
    """Brokering between the shared realm and a tenant's own Keycloak
    (P105-S50): the tenant's people sign in at the platform's tenants, and
    the platform's people at this tenant, each through the other's
    Keycloak. Sets up the shared realm's side (root group with directory
    entry, client and identity provider `<id>-broker`) and has the tenant
    set up its own (`platform`). Safe to run again; every run issues new
    client secrets."""
    tenant = await _get_tenant(session, tenant_id)
    _require_state(tenant, "active", "suspended")
    if _shared_keycloak(tenant):
        raise HTTPException(
            status_code=409, detail="Nur für Mandanten mit eigenem Keycloak (Brokering)"
        )
    internal = (tenant.keycloak_urls or {}).get("internal")
    if not internal:
        raise HTTPException(
            status_code=409, detail="Die interne Adresse des Keycloaks des Mandanten fehlt"
        )
    installation = await _tenant_installation(session, tenant)
    client = _agent_client(installation)
    admin = _keycloak_admin()
    realm = settings.platform_tenant_realm
    platform_public = settings.platform_keycloak_public_url or settings.platform_keycloak_url
    alias = broker.broker_alias(tenant.id)
    entry = tenant.directory_entry or {"display_name": tenant.display_name}
    try:
        identity = await client.get_broker_identity()
        if identity.get("tenant") != tenant.id:
            raise HTTPException(
                status_code=409, detail=f"Die Installation antwortet als {identity.get('tenant')!r}"
            )
        public = identity.get("public_base_url") or (tenant.keycloak_urls or {}).get("public")

        def platform_client() -> str:
            tenant_identity.set_directory_entry(
                admin,
                realm,
                tenant.id,
                display_name=entry.get("display_name") or tenant.display_name,
                user_ui_url=entry.get("user_ui_url"),
                admin_ui_url=entry.get("admin_ui_url"),
                extra={broker.KEYCLOAK_MODE: "dedicated", broker.BROKER_ALIAS: alias},
            )
            return broker.ensure_broker_client(
                admin,
                realm,
                tenant.id,
                broker.broker_endpoint(public, identity["realm"], broker.PLATFORM_IDP_ALIAS),
            )

        secret = await asyncio.to_thread(platform_client)
        answer = await client.apply_broker(
            {
                "platform_realm": realm,
                "platform_public_url": platform_public,
                "platform_internal_url": settings.platform_keycloak_internal_url,
                "client_id": alias,
                "client_secret": secret,
                "redirect_uri": broker.broker_endpoint(platform_public, realm, alias),
                "display_name": "Plattform-Konto",
            }
        )
        await asyncio.to_thread(
            broker.apply_broker_idp,
            admin,
            realm,
            tenant.id,
            display_name=f"Konto aus {entry.get('display_name') or tenant.display_name}",
            endpoints=broker.realm_endpoints(public, internal, identity["realm"]),
            client_id=answer["client_id"],
            client_secret=answer["client_secret"],
        )
        await client.push_tenant_directory(await _tenant_directory(session))
    except AgentError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except KeycloakError as exc:
        raise HTTPException(status_code=502, detail=_keycloak_message(exc)) from exc
    finally:
        await client.close()
    tenant.identity_applied_at = tenant.updated_at = datetime.now(UTC)
    tenant.identity_result = {
        "brokering": {"platform_idp": alias, "tenant_idp": broker.PLATFORM_IDP_ALIAS}
    }
    await session.commit()
    return _tenant_out(tenant)


# --- share notices between tenants (P105-S49, ADR 0288 Decision 5) ---------


async def relay_share_notices(session: AsyncSession) -> dict:
    """Collects every tenant's pending share notices and delivers them to the
    home tenants (shared and, since P105-S50, dedicated Keycloak alike); a
    sharing tenant's notice is acknowledged once each of its home tenants
    has it (a home tenant the platform doesn't know is skipped:
    nothing to deliver to). Tenants never call each other."""
    tenants = [
        t
        for t in (await session.execute(select(Tenant).order_by(Tenant.id))).scalars().all()
        # Since P105-S50 also tenants with a Keycloak of their own (brokering).
        if t.status in ("active", "suspended") and t.installation_id
    ]
    installations = {
        t.id: await repository.get_managed_installation(session, t.installation_id) for t in tenants
    }
    summary: dict = {"tenants": len(tenants), "collected": 0, "delivered": 0, "acknowledged": 0}
    errors: list[dict] = []
    for source in tenants:
        client = _agent_client(installations[source.id])
        try:
            notices = (await client.get_share_notices()).get("notices", [])
        except (AgentError, httpx.HTTPError) as exc:
            errors.append({"tenant": source.id, "step": "collect", "error": str(exc)[:300]})
            await client.close()
            continue
        summary["collected"] += len(notices)
        failed_homes: set[str] = set()
        by_home: dict[str, list[dict]] = {}
        for notice in notices:
            for home in notice.get("home_tenants", []):
                if home in installations and home != source.id:
                    by_home.setdefault(home, []).append(notice)
        for home, batch in by_home.items():
            home_client = _agent_client(installations[home])
            try:
                await home_client.deliver_share_notices(source.id, batch)
                summary["delivered"] += len(batch)
            except (AgentError, httpx.HTTPError) as exc:
                failed_homes.add(home)
                errors.append({"tenant": home, "step": "deliver", "error": str(exc)[:300]})
            finally:
                await home_client.close()
        done = [
            {"share_id": n["share_id"], "kind": n["kind"]}
            for n in notices
            if not failed_homes.intersection(n.get("home_tenants", []))
        ]
        try:
            if done:
                await client.acknowledge_share_notices(done)
                summary["acknowledged"] += len(done)
        except (AgentError, httpx.HTTPError) as exc:
            errors.append({"tenant": source.id, "step": "acknowledge", "error": str(exc)[:300]})
        finally:
            await client.close()
    # A dedicated-Keycloak tenant can't read the platform's tenants from the
    # shared realm: it gets them with every run (P105-S50).
    dedicated = [t for t in tenants if not _shared_keycloak(t)]
    if dedicated:
        directory = await _tenant_directory(session)
        for target in dedicated:
            target_client = _agent_client(installations[target.id])
            try:
                await target_client.push_tenant_directory(directory)
            except (AgentError, httpx.HTTPError) as exc:
                errors.append({"tenant": target.id, "step": "directory", "error": str(exc)[:300]})
            finally:
                await target_client.close()
    summary["errors"] = errors
    return summary


async def _share_relay_loop() -> None:
    while True:
        await asyncio.sleep(settings.share_relay_interval_seconds)
        try:
            async with app.state.session_factory() as session:
                summary = await relay_share_notices(session)
            if summary["collected"] or summary["errors"]:
                logger.info("share_notices_relayed", extra={"summary": summary})
        except Exception:
            logger.exception("share_relay_failed")


@app.post("/share-notices/relay")
async def relay_share_notices_now(
    operator: FleetOperator = Depends(_require_fleet_operator),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Relays share notices now (otherwise every
    `share_relay_interval_seconds`)."""
    return await relay_share_notices(session)


@app.post("/tenants/{tenant_id}/template/apply", response_model=TenantOut)
async def apply_tenant_template(
    tenant_id: str,
    operator: FleetOperator = Depends(_require_fleet_operator),
    session: AsyncSession = Depends(get_session),
) -> TenantOut:
    """The tenant's configuration template (object types, Aktenplan, roles,
    retention …) through the existing provisioning path (config-service's
    fleet import)."""
    tenant = await _get_tenant(session, tenant_id)
    _require_state(tenant, "active", "suspended")
    if tenant.template is None:
        raise HTTPException(status_code=409, detail="Der Mandant hat keine Vorlage")
    installation = await _tenant_installation(session, tenant)
    client = _agent_client(installation)
    try:
        await client.provision_config(tenant.template, categories=None)
    except AgentError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        await client.close()
    tenant.template_applied_at = tenant.updated_at = datetime.now(UTC)
    await session.commit()
    return _tenant_out(tenant)


@app.post("/tenants/{tenant_id}/deletion", response_model=TenantOut)
async def request_tenant_deletion(
    tenant_id: str,
    operator: FleetOperator = Depends(_require_fleet_operator),
    session: AsyncSession = Depends(get_session),
) -> TenantOut:
    """Deleting a tenant needs four eyes (ADR 0288 Decision 4): this asks,
    a second operator approves."""
    tenant = await _get_tenant(session, tenant_id)
    _require_state(tenant, "active", "suspended")
    now = datetime.now(UTC)
    tenant.status = "deletion_requested"
    tenant.deletion_requested_by = operator.name
    tenant.deletion_requested_at = tenant.updated_at = now
    await session.commit()
    return _tenant_out(tenant)


@app.post("/tenants/{tenant_id}/deletion/cancel", response_model=TenantOut)
async def cancel_tenant_deletion(
    tenant_id: str,
    operator: FleetOperator = Depends(_require_fleet_operator),
    session: AsyncSession = Depends(get_session),
) -> TenantOut:
    tenant = await _get_tenant(session, tenant_id)
    _require_state(tenant, "deletion_requested")
    tenant.status = "suspended" if tenant.suspended_at else "active"
    tenant.deletion_requested_by = tenant.deletion_requested_at = None
    tenant.updated_at = datetime.now(UTC)
    await session.commit()
    return _tenant_out(tenant)


@app.post("/tenants/{tenant_id}/deletion/approve", response_model=TenantDeleted)
async def approve_tenant_deletion(
    tenant_id: str,
    operator: FleetOperator = Depends(_require_fleet_operator),
    session: AsyncSession = Depends(get_session),
) -> TenantDeleted:
    """A second operator approves: the tenant's Keycloak side is removed (its
    people too, except those still in another tenant), its installation is
    no longer managed, and the steps that remove its database, NATS account
    and bucket are returned. The record stays, as `deleted`."""
    tenant = await _get_tenant(session, tenant_id)
    _require_state(tenant, "deletion_requested")
    if operator.name == tenant.deletion_requested_by:
        raise HTTPException(
            status_code=409,
            detail="Freigabe durch dieselbe Person wie der Antrag ist nicht erlaubt (4.3)",
        )
    keycloak = None
    # A dedicated Keycloak with brokering (P105-S50) left its side in the
    # shared realm too: identity provider and client `<id>-broker`, root
    # group, the people brokered from it.
    brokered = bool((tenant.identity_result or {}).get("brokering"))
    if _shared_keycloak(tenant) or brokered:
        admin = _keycloak_admin()
        try:
            keycloak = await asyncio.to_thread(
                tenant_identity.remove_tenant, admin, settings.platform_tenant_realm, tenant.id
            )
        except KeycloakError as exc:
            raise HTTPException(status_code=502, detail=_keycloak_message(exc)) from exc
    if tenant.installation_id is not None:
        installation_id, tenant.installation_id = tenant.installation_id, None
        await session.flush()
        await repository.delete_managed_installation(session, installation_id)
    now = datetime.now(UTC)
    tenant.status = "deleted"
    tenant.deleted_by = operator.name
    tenant.deleted_at = tenant.updated_at = now
    await session.commit()
    return TenantDeleted(
        tenant=_tenant_out(tenant),
        keycloak=keycloak,
        removal_steps=bundle.removal_steps(tenant.id, tenant.components),
    )
