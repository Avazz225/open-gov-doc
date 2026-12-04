import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from dms_common import (
    SERVICE_PRINCIPALS,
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
from dms_registry_client import maybe_start_registration
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from permission_service import approval_consumer, metrics, repository, structure_consumer
from permission_service.auth_client import AuthServiceClient
from permission_service.models import (
    ApprovalActionConfig,
    ApprovalRequest,
    Base,
    MachinePrincipal,
    ResourceNode,
)
from permission_service.schemas import (
    ApprovalActionConfigOut,
    ApprovalActionConfigUpdate,
    ApprovalDecision,
    ApprovalRecipientsOut,
    ApprovalRejection,
    ApprovalRequestCreate,
    ApprovalRequestOut,
    BatchCheckRequest,
    BatchCheckResult,
    CheckResult,
    DelegationCheckResult,
    DelegationCreate,
    DelegationOut,
    DirectoryGroupsMirror,
    DirectoryGroupsResult,
    EffectivePermissionsOut,
    GroupCreate,
    GroupMemberCreate,
    GroupMemberOut,
    GroupOrgUnitUpdate,
    GroupOut,
    GuestGroupIn,
    GuestGroupOut,
    GuestGroupsIn,
    GuestPrincipalIn,
    GuestPrincipalOut,
    MachinePrincipalIn,
    MachinePrincipalOut,
    MaintenanceModeActionResult,
    MaintenanceModeLift,
    MaintenanceModeOut,
    MaintenanceModeTrigger,
    OrgHierarchyGrantCreate,
    OrgHierarchyGrantOut,
    ResourceNodeCreate,
    ResourceNodeOut,
    ResourceNodeUpdate,
    RoleActionResult,
    RoleAssignmentActionResult,
    RoleAssignmentCreate,
    RoleAssignmentOut,
    RoleCreate,
    RoleOut,
    RoleUpdate,
    ScopeLockActionResult,
    ScopeLockCreate,
    ScopeLockOut,
    ScopeLockRelease,
    SupervisorAssignmentCreate,
    SupervisorAssignmentOut,
    SupervisorChainOut,
)
from permission_service.settings import Settings

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS permission"))
        await conn.run_sync(Base.metadata.create_all)
        # Ad-hoc schema extension (no Alembic, see CONTRIBUTING.md):
        # `required_permission` was only added in P6-S5, `create_all` only
        # creates missing tables, not missing columns on existing ones.
        await conn.execute(
            text(
                "ALTER TABLE permission.approval_action_config "
                "ADD COLUMN IF NOT EXISTS required_permission VARCHAR(128)"
            )
        )
        # P90-S3 (ADR 0247), same pattern.
        await conn.execute(
            text(
                "ALTER TABLE permission.approval_action_config "
                "ADD COLUMN IF NOT EXISTS recipient_role VARCHAR(128)"
            )
        )
        # P84-S1 (ADR 0239) - cache generation, same ad-hoc pattern. Existing
        # rows get generation 0; the first invalidation moves the counter to 1,
        # so they stop counting as hits from then on.
        await conn.execute(
            text(
                "ALTER TABLE permission.effective_permission_cache "
                "ADD COLUMN IF NOT EXISTS generation BIGINT NOT NULL DEFAULT 0"
            )
        )
        # P95-S1d (ADR 0263) - the principal's generation per cache entry,
        # same ad-hoc pattern. Existing rows get 0, which matches a principal
        # without a counter row, so they stay valid.
        await conn.execute(
            text(
                "ALTER TABLE permission.effective_permission_cache "
                "ADD COLUMN IF NOT EXISTS principal_generation BIGINT NOT NULL DEFAULT 0"
            )
        )
        # Post-Roadmap Phase 35 Session 1 (ADR 0143) - same ad-hoc pattern.
        await conn.execute(
            text(
                "ALTER TABLE permission.group "
                "ADD COLUMN IF NOT EXISTS is_org_unit BOOLEAN NOT NULL DEFAULT false"
            )
        )
        # P105-S9 (ADR 0284): directory groups - same ad-hoc pattern.
        for column in (
            "source VARCHAR(16) NOT NULL DEFAULT 'local'",
            "external_id VARCHAR(128)",
            "in_directory BOOLEAN NOT NULL DEFAULT true",
        ):
            await conn.execute(
                text(f"ALTER TABLE permission.group ADD COLUMN IF NOT EXISTS {column}")
            )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_permission_group_external_id "
                "ON permission.group (external_id)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE permission.delegation ADD COLUMN IF NOT EXISTS grant_kind VARCHAR(32)"
            )
        )
        # Post-Roadmap Phase 39 Session 4 (ADR 0154) - same ad-hoc pattern.
        await conn.execute(
            text(
                "ALTER TABLE permission.delegation "
                "ADD COLUMN IF NOT EXISTS scope_case_resource_ids JSON"
            )
        )
        # Phase 51 Session 1: `resource_node.parent_id` never had
        # `ON DELETE CASCADE` - a resource whose children still reference it
        # (e.g. a folder with a still-trashed document's own per-document
        # `ResourceNode`, ADR 0154) made `structure_consumer.py`'s
        # `session.delete(node)` fail with an unhandled
        # `ForeignKeyViolationError` on every delivery attempt, leaving the
        # parent's node dangling forever (see `models.py`'s `ResourceNode`
        # docstring). Postgres has no `ALTER CONSTRAINT ... ON DELETE
        # CASCADE` - drop and recreate is the only way; safe to run on every
        # startup (a few milliseconds of DDL, not a hot path), same
        # philosophy as the `ADD COLUMN IF NOT EXISTS` migrations above.
        await conn.execute(
            text(
                "ALTER TABLE permission.resource_node "
                "DROP CONSTRAINT IF EXISTS resource_node_parent_id_fkey"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE permission.resource_node "
                "ADD CONSTRAINT resource_node_parent_id_fkey "
                "FOREIGN KEY (parent_id) REFERENCES permission.resource_node (resource_id) "
                "ON DELETE CASCADE"
            )
        )
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    async with app.state.session_factory() as session:
        await repository.ensure_root_resource(session)
        # No cache invalidation at startup any more (P95-S2b): P89-S4 (ADR
        # 0254) added one to drop denies cached for unregistered resources
        # before that release - every installation has started since. With
        # replicas, each new instance (a scale-out, every pod of a rolling
        # update) made the whole cache cold for everyone.
        await repository.ensure_domain_admin_roles(session)
        await repository.ensure_everyone_role(session)
        for step in await repository.apply_seed_steps(session):
            logger.info("seed_step_applied", extra={"step": step})
        # Break-glass activation (4.6) mandatorily requires the four-eyes
        # principle with group binding - unlike force-unlock/scope locks
        # (P6-S4), deliberately pre-seeded already with `requires_approval=
        # True` and `required_permission`, not left to a later admin opt-in.
        # Only set on the very first startup (idempotent like the roles
        # above) - an operator could later deliberately change this row via
        # `PUT /approval-config/auth.superuser.activate` without a restart
        # overwriting it again.
        if await session.get(ApprovalActionConfig, "auth.superuser.activate") is None:
            await repository.set_approval_config(
                session,
                "auth.superuser.activate",
                requires_approval=True,
                required_permission="breakglass.approve",
            )
        # Emergency shutdown (4.8, P6-S6): unlike break-glass, NOT hard-coded
        # to requires_approval=True ("optionally configurable per
        # installation") - required_permission is nonetheless already set so
        # a later activation of requires_approval is immediately correctly
        # role-bound, without an operator having to remember it.
        if await session.get(ApprovalActionConfig, "system.not_shutdown.trigger") is None:
            await repository.set_approval_config(
                session,
                "system.not_shutdown.trigger",
                requires_approval=False,
                required_permission="system.not_shutdown.trigger",
            )
        # Document declassification (14.2, P70-S2, ADR 0204): like
        # break-glass above, mandatorily pre-seeded with `requires_approval=
        # True` - unlike break-glass, `document-service` itself additionally
        # has NO synchronous execution path in code at all for a downgrade
        # (see that service's `main.py`), so this flag is really just
        # documentation/consistency at this point, not the actual
        # enforcement boundary - but kept mandatory here too, so a future
        # session that ever added a bypass endpoint without checking this
        # row first would still be blocked. `required_permission` is the
        # SAME capability (`admin.declassification`) checked on both the
        # initiator and the approver (`_require_permission_if_configured`
        # applies to both `create_approval_request`/`approve_request`) -
        # not two distinct capabilities, same shape as
        # `"auth.superuser.activate"`'s `breakglass.approve` above.
        if await session.get(ApprovalActionConfig, "document.classification.declassify") is None:
            await repository.set_approval_config(
                session,
                "document.classification.declassify",
                requires_approval=True,
                required_permission="admin.declassification",
            )
        await repository.get_or_seed_maintenance_mode(session)
        await session.commit()

    app.state.auth_client = AuthServiceClient(settings.auth_service_base_url)

    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    event_bus = NatsEventBusClient(settings.nats_url, ensure_stream=False)
    await event_bus.connect()
    app.state.event_bus = event_bus
    await structure_consumer.start_consuming(
        event_bus, settings.structure_subjects, app.state.session_factory
    )

    # Dedicated producer client for published events (scope locks, 4.7/5.3) -
    # separate from the pure consumer client above (ensure_stream=False),
    # since a producer must create its own stream (see ADR 0001).
    publisher = NatsEventBusClient(settings.nats_url, stream="permission", ensure_stream=True)
    await publisher.connect()
    app.state.publisher = publisher

    # Self-consumption of its own approval event (4.3, P6-S4): only possible
    # now, because the "permission" stream was just created by the publisher
    # connect above - the pure consumer client (event_bus) can therefore
    # only subscribe to the subject from this point on.
    await approval_consumer.start_consuming(
        event_bus, settings.approval_subjects, app.state.session_factory, publish_event
    )

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("permission-service"),
        sensors=sensor_registry.declarations(),
    )

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis, exc_info=True)

    yield

    sensor_config_proxy.unbind()
    await bounded_shutdown_step(
        "app.state.sensor_config_client.stop", app.state.sensor_config_client.stop()
    )
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    await bounded_shutdown_step("publisher.close", publisher.close())
    await bounded_shutdown_step("event_bus.close", event_bus.close())
    await bounded_shutdown_step("app.state.auth_client.close", app.state.auth_client.close())
    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name, version=component_version("permission-service"), lifespan=lifespan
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
    event_type: str, payload: dict, actor: str | None = None, on_behalf_of: str | None = None
) -> None:
    """`on_behalf_of` (P85-S2, ADR 0240): set when a service acted for a user -
    then `actor` is the service, the same meaning the field has for
    delegations (who acted, for whom)."""
    event = Event(
        event_type=event_type,
        service_name=settings.service_name,
        payload=payload,
        actor=actor,
        on_behalf_of=on_behalf_of,
    )
    await app.state.publisher.publish(event_type, event.to_bytes())


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "service": settings.service_name}


@app.get("/metrics")
async def get_metrics() -> Response:
    body, content_type = await refreshed_metrics_payload(app.state.sensor_registry)
    return Response(content=body, media_type=content_type)


async def _is_active_superuser(principal_id: str) -> bool:
    """P63-S1: general-purpose superuser check, same shape as every other
    service's own `_is_active_superuser` (`workflow-service`/`query-
    service`/`plugin-orchestration-service`/etc.) - `lift_maintenance_mode`
    below already did this inline, ad hoc, for itself alone; every OTHER
    caller of `repository.require_capability` in this file had no bypass
    at all, meaning an activated break-glass superuser (4.6) could not
    actually manage roles/scope locks/delegations unless they ALSO held an
    explicit `admin.user_management` role assignment - defeating the
    point of "emergency access without needing prior provisioning".

    Fails safe (treats an unreachable auth-service the same as "no active
    superuser") since this session found this call previously unguarded -
    a transient auth-service outage/restart turned every single caller of
    `_require_role_management` (`POST`/`PUT /roles`, `POST
    /role-assignments`, `PUT /approval-config/*`) into an unhandled 500,
    cascading into every OTHER service's test/admin-ui setup that grants
    itself a role through one of those endpoints - far worse than the
    superuser bypass simply being unavailable for that one moment."""
    try:
        active, superuser_principal_id = await app.state.auth_client.get_active_superuser()
    except Exception:
        logger.warning(
            "superuser_status_check_failed - auth-service nicht erreichbar?", exc_info=True
        )
        return False
    return active and bool(principal_id) and superuser_principal_id == principal_id


async def _require_role_management(session: AsyncSession, x_dms_principal: str) -> None:
    """Self-gating (Post-Roadmap Phase 19 Session 6, ADR 0071) - `POST`/
    `PUT /roles` had been ungated since the beginning (ADR 0023 explicitly
    named only `POST /role-assignments` as a chicken-and-egg case; role
    *creation* itself does not sit on any bootstrap path, see ADR 0071
    "Rationale"). `RoleCreate`/`RoleUpdate` have no actor field (unlike
    `ScopeLockCreate.locked_by`/`.released_by` below) - `X-DMS-Principal` is
    the only identity source here, same pattern as `auth-service`'s
    `_require_service_user_management`/`case-service`'s
    `_require_case_permission`."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    is_superuser = await _is_active_superuser(x_dms_principal)
    try:
        await repository.require_capability(
            session, x_dms_principal, "admin.user_management", is_superuser=is_superuser
        )
    except repository.MissingRequiredPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post("/roles", response_model=RoleActionResult, status_code=201)
async def create_role(
    payload: RoleCreate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> RoleActionResult:
    """Baseline `admin.user_management` capability check runs BEFORE the
    optional four-eyes branch (P19-S6/ADR 0071 ordering precedent, see
    `create_scope_lock`) - without this order a principal with no
    permission at all could still open an approval request. Four-eyes
    wiring added P32-S1 (ADR 0130, `permission.role.create`) - `POST
    /role-assignments` already had this since P17-S3, `POST /roles` never
    did. `x_dms_principal` (already resolved for the baseline check) doubles
    as `initiated_by` - unlike `create_role_assignment`'s body-field
    fallback, `RoleCreate` has no actor field of its own, and a header is
    already mandatory here."""
    await _require_role_management(session, x_dms_principal)

    config = await repository.get_approval_config(session, "permission.role.create")
    if config.requires_approval:
        request = await _request_approval(
            session,
            action_type="permission.role.create",
            initiated_by=x_dms_principal,
            payload={
                "name": payload.name,
                "description": payload.description,
                "permissions": payload.permissions,
            },
        )
        return RoleActionResult(status="pending_approval", approval_request_id=request.id)

    role = await repository.create_role(
        session, payload.name, payload.description, payload.permissions
    )
    await session.commit()
    # P71-S2: the four-eyes-approved execution path (`approval_consumer.py`)
    # has always published this - the far more common DIRECT path (the
    # default, no installation has `requires_approval=True` for this action
    # type out of the box) never did, a real forensic-trace coverage gap
    # (`reporting-service`'s trace categorizes any `permission.role.*`
    # event automatically, it needed the event to exist at all).
    await publish_event(
        "permission.role.created",
        {
            "role_id": role.id,
            "name": role.name,
            "description": role.description,
            "permissions": role.permissions,
        },
        actor=x_dms_principal,
    )
    return RoleActionResult(status="created", role=role)


@app.get("/roles", response_model=list[RoleOut])
async def list_roles(session: AsyncSession = Depends(get_session)) -> list[RoleOut]:
    return await repository.list_roles(session)


@app.put("/roles/{role_id}", response_model=RoleActionResult)
async def update_role(
    role_id: int,
    payload: RoleUpdate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> RoleActionResult:
    """Since P12-S3 (7.3) - basis for the configuration import (`config-
    service`), which needs to update an already existing role (matched by
    `name`) instead of duplicating it. Gated since P19-S6, see
    `_require_role_management`. Four-eyes wiring added Post-Roadmap Phase
    39 Session 2 (ADR 0151, `permission.role.update`) - ADR 0130 (P32-S1)
    deliberately built this only for `POST /roles`/`POST /role-assignments`
    ("no direct precedent to mirror" for update at the time); a role's
    `permissions`/`description` could until now be changed unilaterally by
    anyone holding `admin.user_management`, with no second-person approval
    path regardless of how `permission.role.create` is configured - the
    exact same "role content itself is not real-time-critical, but changes
    a lot at once" rationale ADR 0130 gave for gating creation applies at
    least as much to silently reassigning an EXISTING, already-in-use
    role's permissions. `role_id` is included in the approval payload
    (unlike `create_role`, `RoleUpdate` addresses an existing role by ID,
    not something the approval consumer can infer from the other fields)."""
    await _require_role_management(session, x_dms_principal)

    config = await repository.get_approval_config(session, "permission.role.update")
    if config.requires_approval:
        request = await _request_approval(
            session,
            action_type="permission.role.update",
            initiated_by=x_dms_principal,
            payload={
                "role_id": role_id,
                "description": payload.description,
                "permissions": payload.permissions,
            },
        )
        return RoleActionResult(status="pending_approval", approval_request_id=request.id)

    try:
        role = await repository.update_role(
            session, role_id, description=payload.description, permissions=payload.permissions
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.GuestRestrictionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    # P71-S2: same gap as `create_role` above.
    await publish_event(
        "permission.role.updated",
        {
            "role_id": role.id,
            "name": role.name,
            "description": role.description,
            "permissions": role.permissions,
        },
        actor=x_dms_principal,
    )
    return RoleActionResult(status="updated", role=role)


@app.delete("/roles/{role_id}", status_code=204)
async def delete_role(
    role_id: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Deletes a role and its assignments (P94-S3) - there was no way to
    remove one, and test runs had left ~2,600 behind. Seeded roles
    (`repository.protected_role_names`) are `409`. Same gate as creating
    and editing roles; audited as `permission.role.deleted`."""
    await _require_role_management(session, x_dms_principal)
    try:
        role = await repository.delete_role(session, role_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.ProtectedRoleError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "permission.role.deleted",
        {"role_id": role_id, "name": role.name},
        actor=x_dms_principal,
    )
    return Response(status_code=204)


@app.post("/groups", response_model=GroupOut, status_code=201)
async def create_group(
    payload: GroupCreate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> GroupOut:
    """Admin-creatable groups (Post-Roadmap Phase 22 Session 2) - complement
    the "everyone" group that has existed since Phase 19 Session 2. Same
    self-gating as `POST /roles` (`admin.user_management`), see
    `_require_role_management`."""
    await _require_role_management(session, x_dms_principal)
    group = await repository.create_group(
        session, payload.name, payload.description, is_org_unit=payload.is_org_unit
    )
    await session.commit()
    return group


@app.get("/groups", response_model=list[GroupOut])
async def list_groups(session: AsyncSession = Depends(get_session)) -> list[GroupOut]:
    return await repository.list_groups(session)


@app.patch("/groups/{group_id}", response_model=GroupOut)
async def update_group_org_unit(
    group_id: str,
    payload: GroupOrgUnitUpdate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> GroupOut:
    """Post-Roadmap Phase 35 Session 1 (ADR 0143) - the first update
    endpoint `Group` has ever had (previously create/list/delete/members
    only). Same self-gating as `create_group`/`delete_group`."""
    await _require_role_management(session, x_dms_principal)
    try:
        group = await repository.set_group_org_unit_flag(session, group_id, payload.is_org_unit)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    return group


@app.delete("/groups/{group_id}", status_code=204)
async def delete_group(
    group_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _require_role_management(session, x_dms_principal)
    try:
        await repository.delete_group(session, group_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.DirectoryGroupReadOnlyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()


@app.get("/groups/{group_id}/members", response_model=list[GroupMemberOut])
async def list_group_members(
    group_id: str, session: AsyncSession = Depends(get_session)
) -> list[GroupMemberOut]:
    return await repository.list_group_members(session, group_id)


@app.post("/groups/{group_id}/members", response_model=GroupMemberOut, status_code=201)
async def add_group_member(
    group_id: str,
    payload: GroupMemberCreate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> GroupMemberOut:
    await _require_role_management(session, x_dms_principal)
    try:
        membership = await repository.add_group_member(session, group_id, payload.principal_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.GuestRestrictionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except repository.DirectoryGroupReadOnlyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    # Since P105-S9 (ADR 0284) membership changes are audited, manual ones
    # like the directory mirror's.
    await publish_event(
        "permission.group.member_added",
        {"group_id": group_id, "principal_id": payload.principal_id, "source": "local"},
        actor=x_dms_principal,
    )
    return membership


@app.delete("/groups/{group_id}/members/{principal_id}", status_code=204)
async def remove_group_member(
    group_id: str,
    principal_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _require_role_management(session, x_dms_principal)
    try:
        await repository.remove_group_member(session, group_id, principal_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.DirectoryGroupReadOnlyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "permission.group.member_removed",
        {"group_id": group_id, "principal_id": principal_id, "source": "local"},
        actor=x_dms_principal,
    )


@app.put("/directory-groups", response_model=DirectoryGroupsResult)
async def mirror_directory_groups(
    payload: DirectoryGroupsMirror,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> DirectoryGroupsResult:
    """The directory groups auth-service mirrors (P105-S9, ADR 0284 Decision
    3): the complete set, applied in one transaction. Only auth-service
    itself may call it, never on anyone's behalf. Every membership change is
    audited, attributed to `system:directory-sync`."""
    if identity.principal != "auth-service" or identity.on_behalf_of:
        raise HTTPException(status_code=403, detail="Nur auth-service spiegelt Verzeichnisgruppen")
    result = await repository.mirror_directory_groups(
        session, [group.model_dump() for group in payload.groups]
    )
    await session.commit()
    for event_type, event_payload in result.events:
        await publish_event(event_type, event_payload, actor="system:directory-sync")
    return DirectoryGroupsResult(
        created=result.created,
        renamed=result.renamed,
        left_directory=result.left_directory,
        deleted=result.deleted,
        members_added=result.members_added,
        members_removed=result.members_removed,
        conflicts=result.conflicts,
    )


@app.post("/supervisor-assignments", response_model=SupervisorAssignmentOut, status_code=201)
async def create_supervisor_assignment(
    payload: SupervisorAssignmentCreate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> SupervisorAssignmentOut:
    """Org-hierarchy foundation (14.2, Post-Roadmap Phase 31 Session 9) - a
    principal's direct supervisor(s), prerequisite for P31-S10/S11. Same
    self-gating as `POST /groups` (`admin.user_management`) - org-structure
    data is administered the same way as groups/roles, not self-service like
    `POST /delegations`."""
    await _require_role_management(session, x_dms_principal)
    try:
        assignment = await repository.create_supervisor_assignment(
            session, payload.principal_id, payload.supervisor_principal_id
        )
    except repository.SelfSupervisionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except repository.SupervisorCycleError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    return assignment


@app.get("/supervisor-assignments", response_model=list[SupervisorAssignmentOut])
async def list_supervisor_assignments(
    principal_id: str | None = None,
    supervisor_principal_id: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> list[SupervisorAssignmentOut]:
    """`principal_id` filter -> that principal's direct supervisors (P31-S10's
    grant resolution); `supervisor_principal_id` filter -> that principal's
    direct reports (P31-S11's "who reports to me" oversight view); neither ->
    every assignment, the admin overview listing. Ungated, same precedent as
    `GET /groups`/`GET /groups/{id}/members`/`GET /role-assignments`."""
    return await repository.list_supervisor_assignments(
        session, principal_id=principal_id, supervisor_principal_id=supervisor_principal_id
    )


@app.delete("/supervisor-assignments/{assignment_id}", status_code=204)
async def delete_supervisor_assignment(
    assignment_id: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _require_role_management(session, x_dms_principal)
    try:
        await repository.delete_supervisor_assignment(session, assignment_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()


@app.get("/principals/{principal_id}/memberships")
async def get_principal_memberships(
    principal_id: str, session: AsyncSession = Depends(get_session)
) -> dict:
    """Groups and roles of a principal, roles also through its groups (P93-S1,
    ADR 0249: lane eligibility in workflow-service). Read-only, like the other
    membership listings."""
    return await repository.principal_memberships(session, principal_id)


@app.get("/lane-members")
async def get_lane_members(
    group: str | None = None,
    role: str | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Who stands behind a lane binding (`group` or `role` by name) - for
    escalations to a lane's members (P93-S1). `404` for an unknown group or
    role, `422` unless exactly one is given."""
    if (group is None) == (role is None):
        raise HTTPException(status_code=422, detail="Genau einen von group/role angeben")
    try:
        members = await repository.lane_members(session, group=group, role=role, limit=limit)
    except repository.UnknownBindingError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"principal_ids": members}


@app.get("/supervisor-chain/{principal_id}", response_model=SupervisorChainOut)
async def get_supervisor_chain(
    principal_id: str, session: AsyncSession = Depends(get_session)
) -> SupervisorChainOut:
    """The full transitive supervisor chain of `principal_id` (P31-S9) - the
    union of every upward path in the DAG, not just the direct supervisor(s).
    P31-S10 resolves its "grant the full supervisor chain access" option
    against this. Ungated, same reasoning as the listing endpoint above -
    reveals only org-structure shape, nothing more sensitive than
    `GET /supervisor-assignments` already does."""
    chain = await repository.get_supervisor_chain(session, principal_id)
    return SupervisorChainOut(principal_id=principal_id, supervisor_ids=sorted(chain))


@app.post("/role-assignments", response_model=RoleAssignmentActionResult, status_code=201)
async def create_role_assignment(
    payload: RoleAssignmentCreate, session: AsyncSession = Depends(get_session)
) -> RoleAssignmentActionResult:
    """Optionally gated since P17-S3 via the generic four-eyes mechanism
    (4.3, `permission.role_assignment.create`) - 14.2 literally names
    "permission change" as a sensitive action type for the four-eyes
    pre-configuration of the eGov package. By default (no configuration),
    behavior stays unchanged: immediate creation, same pattern as
    `document.force_unlock`/`permission.scope_lock.create`."""
    config = await repository.get_approval_config(session, "permission.role_assignment.create")
    if config.requires_approval:
        # `RoleAssignmentCreate` has no field of its own for "who is
        # requesting this" (like `create_scope_lock`, this endpoint
        # deliberately does not read an `X-DMS-Principal` header, an older,
        # simpler pattern than the newer delegation endpoints) -
        # `principal_id` (the person who is to receive the role) is the only
        # available placeholder for `initiated_by`, the identical trade-off
        # pattern used there.
        request = await _request_approval(
            session,
            action_type="permission.role_assignment.create",
            initiated_by=payload.principal_id,
            payload={
                "principal_type": payload.principal_type,
                "principal_id": payload.principal_id,
                "role_id": payload.role_id,
                "resource_id": payload.resource_id,
            },
        )
        return RoleAssignmentActionResult(status="pending_approval", approval_request_id=request.id)

    try:
        assignment = await repository.create_role_assignment(
            session,
            principal_type=payload.principal_type,
            principal_id=payload.principal_id,
            role_id=payload.role_id,
            resource_id=payload.resource_id,
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.GuestRestrictionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    # P71-S2: same gap as `create_role` above - the four-eyes-approved path
    # already publishes this, the direct/default path never did.
    await publish_event(
        "permission.role_assignment.created",
        {
            "role_assignment_id": assignment.id,
            "principal_type": assignment.principal_type,
            "principal_id": assignment.principal_id,
            "role_id": assignment.role_id,
            "resource_id": assignment.resource_id,
        },
        actor=assignment.principal_id,
    )
    return RoleAssignmentActionResult(status="created", role_assignment=assignment)


@app.get("/role-assignments", response_model=list[RoleAssignmentOut])
async def list_role_assignments(
    principal_id: str | None = None,
    resource_id: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> list[RoleAssignmentOut]:
    return await repository.list_role_assignments(
        session, principal_id=principal_id, resource_id=resource_id
    )


@app.delete("/role-assignments/{assignment_id}", status_code=204)
async def delete_role_assignment(
    assignment_id: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    try:
        assignment = await repository.delete_role_assignment(session, assignment_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    # P71-S2: this endpoint never had ANY event at all (not even via
    # four-eyes - `permission.role_assignment.delete` has never been a
    # known action type in `approval_consumer.py`). `x_dms_principal` is
    # new here, attribution-only (not gating - this endpoint remains
    # ungated, unchanged) - optional header, so an existing caller that
    # never sent it keeps working identically, just with an empty `actor`.
    await publish_event(
        "permission.role_assignment.deleted",
        {
            "role_assignment_id": assignment.id,
            "principal_type": assignment.principal_type,
            "principal_id": assignment.principal_id,
            "role_id": assignment.role_id,
            "resource_id": assignment.resource_id,
        },
        actor=x_dms_principal or None,
    )


# --- Machine principals (P105-S28, ADR 0287 Decision 1) ----------------------


@app.get("/machine-principals", response_model=list[MachinePrincipalOut])
async def list_machine_principals(
    x_dms_principal: str = Header(default=""), session: AsyncSession = Depends(get_session)
) -> list:
    await _require_role_management(session, x_dms_principal)
    return await repository.list_machine_principals(session)


@app.get("/machine-principals/{principal_id}", response_model=MachinePrincipalOut)
async def get_machine_principal(
    principal_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> MachinePrincipal:
    """Whether a principal is a Fachverfahren's service account (P105-S33:
    integration-service lets only those own webhook subscriptions). For
    services and role managers."""
    if x_dms_principal not in SERVICE_PRINCIPALS:
        await _require_role_management(session, x_dms_principal)
    found = await session.get(MachinePrincipal, principal_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Keine Fachverfahren-Anbindung")
    return found


async def _require_machine_principal_admin(session: AsyncSession, identity: ActingIdentity) -> str:
    """auth-service itself (it registers the clients it creates, also on an
    admin's behalf - it checked their user management right already), or a
    principal with user management. Returns the actor for the audit."""
    if identity.principal != "auth-service":
        await _require_role_management(session, identity.principal)
    return identity.on_behalf_of or identity.principal


@app.get("/guest-principals", response_model=list[GuestPrincipalOut])
async def list_guest_principals(
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> list:
    """Guests of other tenants (P105-S48, ADR 0288)."""
    await _require_machine_principal_admin(session, identity)
    return await repository.list_guest_principals(session)


@app.put("/guest-principals/{principal_id}", status_code=204)
async def set_guest_principal(
    principal_id: str,
    payload: GuestPrincipalIn,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Marks a person of another tenant as a guest here (auth-service, with
    their first share): outside "everyone", only „Lesen"/„Bearbeiten" on
    folders and cases, no group."""
    actor = await _require_machine_principal_admin(session, identity)
    try:
        created = await repository.set_guest_principal(
            session, principal_id, payload.home_tenant, payload.label
        )
    except repository.GuestRestrictionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    if created:
        await publish_event(
            "permission.guest_principal.set",
            {
                "principal_id": principal_id,
                "home_tenant": payload.home_tenant,
                "label": payload.label,
            },
            actor=actor,
        )


@app.delete("/guest-principals/{principal_id}", status_code=204)
async def remove_guest_principal(
    principal_id: str,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> None:
    actor = await _require_machine_principal_admin(session, identity)
    removed = await repository.remove_guest_principal(session, principal_id)
    await session.commit()
    if removed:
        await publish_event(
            "permission.guest_principal.removed", {"principal_id": principal_id}, actor=actor
        )


@app.post("/guest-groups", response_model=GuestGroupOut)
async def ensure_guest_group(
    payload: GuestGroupIn,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> GuestGroupOut:
    """The guest group for a group of another tenant (P105-S49, ADR 0288),
    created on first use; its role assignments obey the guest rules."""
    actor = await _require_machine_principal_admin(session, identity)
    group = await repository.ensure_guest_group(session, payload.source, payload.label)
    await session.commit()
    await publish_event(
        "permission.guest_group.ensured",
        {"group_id": group.id, "source": payload.source},
        actor=actor,
    )
    return GuestGroupOut(id=group.id, name=group.name, source=payload.source)


@app.delete("/guest-groups/{group_id}", status_code=204)
async def remove_guest_group(
    group_id: str,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> None:
    actor = await _require_machine_principal_admin(session, identity)
    removed = await repository.remove_guest_group(session, group_id)
    await session.commit()
    if removed:
        await publish_event("permission.guest_group.removed", {"group_id": group_id}, actor=actor)


@app.put("/guest-principals/{principal_id}/groups", status_code=204)
async def set_guest_groups(
    principal_id: str,
    payload: GuestGroupsIn,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> None:
    """A guest's guest groups, set by auth-service at each guest login from
    the groups the person has in their home tenant (P105-S49)."""
    await _require_machine_principal_admin(session, identity)
    try:
        await repository.set_guest_groups(session, principal_id, payload.group_ids)
    except repository.GuestRestrictionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()


@app.put("/machine-principals/{principal_id}", status_code=204)
async def set_machine_principal(
    principal_id: str,
    payload: MachinePrincipalIn,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Marks a Fachverfahren's service account: it leaves the implicit
    "everyone" group and holds only its own role assignments."""
    actor = await _require_machine_principal_admin(session, identity)
    created = await repository.set_machine_principal(session, principal_id, payload.label)
    await session.commit()
    if created:
        await publish_event(
            "permission.machine_principal.set",
            {"principal_id": principal_id, "label": payload.label},
            actor=actor,
        )


@app.delete("/machine-principals/{principal_id}", status_code=204)
async def remove_machine_principal(
    principal_id: str,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> None:
    actor = await _require_machine_principal_admin(session, identity)
    removed = await repository.remove_machine_principal(session, principal_id)
    await session.commit()
    if removed:
        await publish_event(
            "permission.machine_principal.removed", {"principal_id": principal_id}, actor=actor
        )


@app.post("/resources", response_model=ResourceNodeOut, status_code=201)
async def create_resource(
    payload: ResourceNodeCreate, session: AsyncSession = Depends(get_session)
) -> ResourceNodeOut:
    """Synchronous counterpart to the `"*.resource.created"` structure-event
    contract (Post-Roadmap Phase 35 Session 2, ADR 0144) - for a caller
    (`case-service`) whose own subsequent per-resource permission checks
    need the node to exist by the time its OWN response returns, not
    eventually via NATS consumption. Idempotent create-if-missing, same
    semantics and shared implementation (`repository.create_resource_node`)
    as the event-driven path - an existing node's `parent_id`/
    `resource_type` is never overwritten by a second call. Deliberately
    ungated, same reasoning as `POST /org-hierarchy-grants`: no internal
    service-to-service auth exists anywhere in this project (a documented,
    accepted gap), and structure events themselves already carry no auth
    either - this endpoint is no less trusted than the event bus it
    mirrors."""
    try:
        resource = await repository.create_resource_node(
            session, payload.resource_id, payload.parent_id, payload.resource_type
        )
        # No cache invalidation (P89-S4, ADR 0254): a new node has no
        # assignments of its own, so it changes no effective permission, and
        # no cached answer for it can exist (unregistered resources aren't
        # cached). Invalidating here cleared the whole cache once per
        # uploaded document.
        await session.commit()
    except IntegrityError:
        # P105-S6: the structure event's consumer registered the same node
        # between the check and the insert (a folder created a moment ago).
        # Idempotent means the existing node is the answer, not a 500.
        await session.rollback()
        resource = await session.get(ResourceNode, payload.resource_id)
        if resource is None:
            raise
    return resource


@app.get("/resources/{resource_id}", response_model=ResourceNodeOut)
async def get_resource(
    resource_id: str, session: AsyncSession = Depends(get_session)
) -> ResourceNodeOut:
    resource = await session.get(ResourceNode, resource_id)
    if resource is None:
        raise HTTPException(status_code=404, detail=f"resource_id {resource_id!r} unbekannt")
    return resource


@app.patch("/resources/{resource_id}", response_model=ResourceNodeOut)
async def update_resource(
    resource_id: str, payload: ResourceNodeUpdate, session: AsyncSession = Depends(get_session)
) -> ResourceNodeOut:
    try:
        resource = await repository.set_resource_inherit(session, resource_id, payload.inherit)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    return resource


@app.get(
    "/effective-permissions/{principal_id}/{resource_id}", response_model=EffectivePermissionsOut
)
async def effective_permissions(
    principal_id: str, resource_id: str, session: AsyncSession = Depends(get_session)
) -> EffectivePermissionsOut:
    lookup = await repository.cached_effective_permissions(
        app.state.engine, principal_id, [resource_id]
    )
    entry = lookup.entries.get(resource_id)
    if entry is None:
        entry = await repository.get_effective_permissions(session, principal_id, resource_id)
        await session.commit()
    return EffectivePermissionsOut(
        principal_id=principal_id,
        resource_id=resource_id,
        roles=entry.roles,
        permissions=entry.permissions,
    )


def _validate_access_type(permission: str, access_type: Literal["read", "write"]) -> None:
    """Post-Roadmap Phase 39 Session 2 (P39-S2) - closes the gap where a
    caller could pass an `access_type` that contradicts the `permission`
    it's checking (`access_type` alone drives scope-lock blocking severity,
    see the callers below; nothing previously cross-checked it against
    `permission`). Every current caller already derives `permission` FROM
    `access_type` by naming convention (e.g. `folder.read`/`folder.write`),
    so this only rejects a genuine mismatch - it never second-guesses a
    permission with no `.read`/`.write` suffix (e.g.
    `reporting.forensic_trace`, capability-style permissions like
    `admin.*`), since those have no textual convention to validate against."""
    if permission.endswith(".read"):
        expected: Literal["read", "write"] | None = "read"
    elif permission.endswith(".write"):
        expected = "write"
    else:
        expected = None
    if expected is not None and expected != access_type:
        raise HTTPException(
            status_code=422,
            detail=(
                f"access_type={access_type!r} passt nicht zu permission={permission!r} "
                f"(erwartet access_type={expected!r})"
            ),
        )


@app.get("/check", response_model=CheckResult)
async def check(
    principal_id: str,
    resource_id: str,
    permission: str,
    access_type: Literal["read", "write"] = "write",
    session: AsyncSession = Depends(get_session),
) -> CheckResult:
    _validate_access_type(permission, access_type)
    # P95-S2b (ADR 0257 §3b): one read outside a transaction answers the
    # usual case - a valid cache entry and no active scope lock anywhere.
    lookup = await repository.cached_effective_permissions(
        app.state.engine, principal_id, [resource_id]
    )
    entry = lookup.entries.get(resource_id)
    if entry is None:
        entry = await repository.get_effective_permissions(session, principal_id, resource_id)

    active_locks = (
        await repository.get_active_scope_locks_for_resource(session, resource_id)
        if lookup.any_lock_active
        else []
    )
    blocking_locks = [lock for lock in active_locks if access_type == "write" or lock.blocks_read]
    if blocking_locks and "scope_lock.bypass" not in entry.permissions:
        blocking_lock = blocking_locks[0]
        await session.commit()
        return CheckResult(
            allowed=False,
            blocked_by_scope_lock=True,
            scope_lock_reason=blocking_lock.reason,
            scope_lock_expires_at=blocking_lock.expires_at,
        )

    if session.in_transaction():
        await session.commit()
    return CheckResult(allowed=permission in entry.permissions)


@app.get("/explain/{principal_id}/{resource_id}")
async def explain(
    principal_id: str,
    resource_id: str,
    permission: str,
    access_type: Literal["read", "write"] = "read",
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Explains a permission decision (P96-S2, ADR 0253 D1): every node of
    the walk with its matching assignments, their source and active locks,
    the verdict and the step that decided it. Same capability as reading and
    changing role assignments (`admin.user_management`) - it reveals who
    holds what where."""
    _validate_access_type(permission, access_type)
    await _require_role_management(session, x_dms_principal)
    result = await repository.explain_permission(
        session, principal_id, resource_id, permission, access_type
    )
    await session.rollback()
    return result


@app.post("/check/batch", response_model=BatchCheckResult)
async def check_batch(
    payload: BatchCheckRequest, session: AsyncSession = Depends(get_session)
) -> BatchCheckResult:
    """Batch form of `/check` (P5-S4, search service): checks multiple
    resource IDs in a single call instead of many individual round trips.
    Repeats the same logic as `/check` for each resource ID - each call hits
    the already existing `EffectivePermissionCache`, so no expensive
    recomputation despite the loop."""
    _validate_access_type(payload.permission, payload.access_type)
    results: dict[str, bool] = {}
    resource_ids = list(dict.fromkeys(payload.resource_ids))
    # P91-S4 (ADR 0259): cached entries in one query, and the per-resource
    # scope-lock walk only when some lock is active at all (usually none).
    # P95-S2b: cached entries and the lock question in one read outside a
    # transaction; only the misses go through the computing path.
    lookup = await repository.cached_effective_permissions(
        app.state.engine, payload.principal_id, resource_ids
    )
    entries = dict(lookup.entries)
    misses = [resource_id for resource_id in resource_ids if resource_id not in entries]
    if misses:
        entries.update(
            await repository.get_effective_permissions_batch(session, payload.principal_id, misses)
        )
    any_lock_active = lookup.any_lock_active
    for resource_id in resource_ids:
        entry = entries[resource_id]
        active_locks = (
            await repository.get_active_scope_locks_for_resource(session, resource_id)
            if any_lock_active
            else []
        )
        blocking_locks = [
            lock for lock in active_locks if payload.access_type == "write" or lock.blocks_read
        ]
        if blocking_locks and "scope_lock.bypass" not in entry.permissions:
            results[resource_id] = False
            continue
        results[resource_id] = payload.permission in entry.permissions
    if session.in_transaction():
        await session.commit()
    return BatchCheckResult(results=results)


async def _request_approval(
    session: AsyncSession,
    *,
    action_type: str,
    initiated_by: str,
    payload: dict,
    via_service: str | None = None,
) -> ApprovalRequest:
    """Shared creation/publish path for `POST /approval-requests` and every
    gated endpoint (scope locks here, `document-service`'s force-unlock via
    HTTP) - avoids duplicated publish logic."""
    try:
        request = await repository.create_approval_request(
            session, action_type=action_type, initiated_by=initiated_by, payload=payload
        )
    except repository.MissingRequiredPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    # Who to tell (P90-S3, ADR 0247), resolved now so the notification goes
    # to who held the role when the request was made.
    source, recipients, truncated = await repository.resolve_approval_recipients(
        session, request.action_type, initiated_by=request.initiated_by
    )
    await session.commit()
    await publish_event(
        "permission.approval.requested",
        {
            "request_id": request.id,
            "action_type": request.action_type,
            "initiated_by": request.initiated_by,
            "recipients": recipients,
            "recipient_source": source,
            "recipients_truncated": truncated,
        },
        # A service creating the request for a user (P85-S2): the service
        # acted, on behalf of the initiator.
        actor=via_service or request.initiated_by,
        on_behalf_of=request.initiated_by if via_service else None,
    )
    return request


@app.get("/approval-config", response_model=list[ApprovalActionConfigOut])
async def list_approval_config(
    session: AsyncSession = Depends(get_session),
) -> list[ApprovalActionConfigOut]:
    return await repository.list_approval_configs(session)


@app.get("/approval-config/{action_type}", response_model=ApprovalActionConfigOut)
async def get_approval_config(
    action_type: str, session: AsyncSession = Depends(get_session)
) -> ApprovalActionConfigOut:
    return await repository.get_approval_config(session, action_type)


@app.put("/approval-config/{action_type}", response_model=ApprovalActionConfigOut)
async def put_approval_config(
    action_type: str,
    payload: ApprovalActionConfigUpdate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ApprovalActionConfigOut:
    """Self-gated since P32-S1 (ADR 0130), superseding ADR 0089's "not this
    session" call - reachable through the gateway by any authenticated
    principal (confirmed: `gateway-service` has no route-level restriction
    on this path, and `admin-ui`'s `ApprovalSettings.tsx` calls it exactly
    this way with no client-side capability check), so an unprivileged
    account could otherwise disable the four-eyes requirement for any
    action type system-wide. Same `admin.user_management` capability and
    `_require_role_management` helper already used by `POST`/`PUT /roles`
    (ADR 0071) - toggling four-eyes for permission-changing actions is
    squarely the same "user/permission management" domain."""
    await _require_role_management(session, x_dms_principal)
    # Only what was sent changes (P90-S3).
    optional = {
        field: getattr(payload, field)
        for field in ("required_permission", "recipient_role")
        if field in payload.model_fields_set
    }
    try:
        config = await repository.set_approval_config(
            session, action_type, requires_approval=payload.requires_approval, **optional
        )
    except repository.UnknownRoleError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    return config


@app.delete("/approval-config/{action_type}", status_code=204)
async def delete_approval_config(
    action_type: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Removes an action type's four-eyes configuration (P94-S3); the type
    then needs no approval, as any unconfigured one. Same gate as `PUT`."""
    await _require_role_management(session, x_dms_principal)
    try:
        await repository.delete_approval_config(session, action_type)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    return Response(status_code=204)


@app.get("/approval-config/{action_type}/recipients", response_model=ApprovalRecipientsOut)
async def preview_approval_recipients(
    action_type: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ApprovalRecipientsOut:
    """Who a new request of this type would notify right now (P90-S3, ADR
    0247) - for the approval settings page. Same gate as changing the
    configuration: the list names who holds which role."""
    await _require_role_management(session, x_dms_principal)
    source, recipients, truncated = await repository.resolve_approval_recipients(
        session, action_type
    )
    return ApprovalRecipientsOut(
        action_type=action_type, source=source, recipients=recipients, truncated=truncated
    )


@app.post("/approval-requests", response_model=ApprovalRequestOut, status_code=201)
async def create_approval_request(
    payload: ApprovalRequestCreate,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> ApprovalRequestOut:
    """The initiator is the acting identity (P85-S2, ADR 0240): a service
    creating a request for a user sends `X-DMS-On-Behalf-Of`, which makes
    that user the initiator. (The former `initiated_by` body field was removed in P85-S5.)"""
    return await _request_approval(
        session,
        action_type=payload.action_type,
        initiated_by=identity.actor,
        payload=payload.payload,
        via_service=identity.principal if identity.on_behalf_of else None,
    )


@app.get("/approval-requests", response_model=list[ApprovalRequestOut])
async def list_approval_requests(
    status: str | None = None,
    action_type: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> list[ApprovalRequestOut]:
    return await repository.list_approval_requests(session, status=status, action_type=action_type)


@app.get("/approval-requests/{request_id}", response_model=ApprovalRequestOut)
async def get_approval_request(
    request_id: str, session: AsyncSession = Depends(get_session)
) -> ApprovalRequestOut:
    try:
        return await repository.get_approval_request(session, request_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/approval-requests/{request_id}/approve", response_model=ApprovalRequestOut)
async def approve_approval_request(
    request_id: str,
    payload: ApprovalDecision,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> ApprovalRequestOut:
    """Four-eyes on verified identities (P85-S2, ADR 0240): the approver is
    the acting identity - before, `approved_by` from the body, so anyone could
    approve their own request under another name."""
    try:
        request = await repository.approve_request(session, request_id, approved_by=identity.actor)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.NotInitiatorAllowedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except repository.MissingRequiredPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except repository.ApprovalRequestNotPendingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "permission.approval.approved",
        {
            "request_id": request.id,
            "action_type": request.action_type,
            "initiated_by": request.initiated_by,
            "approved_by": request.approved_by,
            "payload": request.payload,
        },
        actor=request.approved_by,
    )
    return request


@app.post("/approval-requests/{request_id}/reject", response_model=ApprovalRequestOut)
async def reject_approval_request(
    request_id: str,
    payload: ApprovalRejection,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> ApprovalRequestOut:
    """The rejecter is the acting identity, and since P85-S2 (ADR 0240)
    rejecting needs the same entitlement as approving - before, anyone could
    reject any pending request. The initiator may always withdraw their own."""
    try:
        request = await repository.reject_request(
            session, request_id, rejected_by=identity.actor, reason=payload.reason
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.MissingRequiredPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except repository.ApprovalRequestNotPendingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "permission.approval.rejected",
        {
            "request_id": request.id,
            "action_type": request.action_type,
            "initiated_by": request.initiated_by,
            "rejected_by": request.rejected_by,
            "reason": request.reason,
        },
        actor=request.rejected_by,
    )
    return request


@app.post("/scope-locks", response_model=ScopeLockActionResult, status_code=201)
async def create_scope_lock(
    payload: ScopeLockCreate,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> ScopeLockActionResult:
    """Self-gating since P19-S6 (ADR 0071): the baseline capability check
    RUNS BEFORE the optional four-eyes branch below - without this ordering,
    a principal with no permission at all could still trigger an open
    approval request. Since P85-S2 (ADR 0240) the actor is the request
    principal, not `locked_by` (ignored)."""
    locked_by = identity.actor
    is_superuser = await _is_active_superuser(locked_by)
    try:
        await repository.require_capability(
            session, locked_by, "admin.user_management", is_superuser=is_superuser
        )
    except repository.MissingRequiredPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    config = await repository.get_approval_config(session, "permission.scope_lock.create")
    if config.requires_approval:
        request = await _request_approval(
            session,
            action_type="permission.scope_lock.create",
            initiated_by=locked_by,
            payload={
                "resource_id": payload.resource_id,
                "locked_by": locked_by,
                "reason": payload.reason,
                "blocks_read": payload.blocks_read,
                "expires_at": payload.expires_at.isoformat() if payload.expires_at else None,
            },
        )
        return ScopeLockActionResult(status="pending_approval", approval_request_id=request.id)

    try:
        lock = await repository.create_scope_lock(
            session,
            resource_id=payload.resource_id,
            locked_by=locked_by,
            reason=payload.reason,
            blocks_read=payload.blocks_read,
            expires_at=payload.expires_at,
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "permission.scope_lock.created",
        {
            "scope_lock_id": lock.id,
            "resource_id": lock.resource_id,
            "locked_by": lock.locked_by,
            "reason": lock.reason,
            "blocks_read": lock.blocks_read,
        },
        actor=lock.locked_by,
    )
    return ScopeLockActionResult(status="created", scope_lock=lock)


@app.delete("/scope-locks/{lock_id}", response_model=ScopeLockActionResult)
async def release_scope_lock(
    lock_id: int,
    payload: ScopeLockRelease | None = None,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> ScopeLockActionResult:
    """Self-gating since P19-S6 (ADR 0071) - see `create_scope_lock` above
    for the rationale behind the ordering. Actor: the request principal
    (P85-S2, ADR 0240); the body is optional and its `released_by` ignored."""
    released_by = identity.actor
    is_superuser = await _is_active_superuser(released_by)
    try:
        await repository.require_capability(
            session, released_by, "admin.user_management", is_superuser=is_superuser
        )
    except repository.MissingRequiredPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    config = await repository.get_approval_config(session, "permission.scope_lock.release")
    if config.requires_approval:
        request = await _request_approval(
            session,
            action_type="permission.scope_lock.release",
            initiated_by=released_by,
            payload={"lock_id": lock_id, "released_by": released_by},
        )
        return ScopeLockActionResult(status="pending_approval", approval_request_id=request.id)

    try:
        lock = await repository.release_scope_lock(session, lock_id, released_by)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "permission.scope_lock.released",
        {
            "scope_lock_id": lock.id,
            "resource_id": lock.resource_id,
            "released_by": lock.released_by,
        },
        actor=lock.released_by,
    )
    return ScopeLockActionResult(status="released", scope_lock=lock)


@app.get("/scope-locks", response_model=list[ScopeLockOut])
async def list_scope_locks(
    resource_id: str | None = None, session: AsyncSession = Depends(get_session)
) -> list[ScopeLockOut]:
    return await repository.list_scope_locks(session, resource_id)


@app.get("/scope-locks/effective/{resource_id}", response_model=list[ScopeLockOut])
async def effective_scope_locks(
    resource_id: str, session: AsyncSession = Depends(get_session)
) -> list[ScopeLockOut]:
    return await repository.get_active_scope_locks_for_resource(session, resource_id)


@app.get("/maintenance-mode", response_model=MaintenanceModeOut)
async def get_maintenance_mode(session: AsyncSession = Depends(get_session)) -> MaintenanceModeOut:
    mode = await repository.get_or_seed_maintenance_mode(session)
    await session.commit()
    return mode


@app.post("/maintenance-mode/trigger", response_model=MaintenanceModeActionResult, status_code=201)
async def trigger_maintenance_mode(
    payload: MaintenanceModeTrigger,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> MaintenanceModeActionResult:
    """Emergency shutdown trigger (4.8, P6-S6): unlike scope locks/force-
    unlock (P6-S4), even the *direct* path (without four-eyes) already
    requires a baseline permission check - "freely configurable who may
    trigger it, no hard-wired role" (4.8) is not an optional addition like
    for 4.3, but mandatory from the outset. Actor: the request principal
    (P85-S2, ADR 0240); the body field was removed in P85-S5."""
    triggered_by = identity.actor
    is_superuser = await _is_active_superuser(triggered_by)
    try:
        await repository.require_capability(
            session,
            triggered_by,
            "system.not_shutdown.trigger",
            is_superuser=is_superuser,
        )
    except repository.MissingRequiredPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    config = await repository.get_approval_config(session, "system.not_shutdown.trigger")
    if config.requires_approval:
        request = await _request_approval(
            session,
            action_type="system.not_shutdown.trigger",
            initiated_by=triggered_by,
            payload={"triggered_by": triggered_by, "reason": payload.reason},
        )
        return MaintenanceModeActionResult(
            status="pending_approval", approval_request_id=request.id
        )

    mode = await repository.activate_maintenance_mode(
        session, triggered_by=triggered_by, reason=payload.reason
    )
    await session.commit()
    await publish_event(
        "permission.maintenance_mode.activated",
        {"triggered_by": mode.triggered_by, "reason": mode.reason},
        actor=mode.triggered_by,
    )
    return MaintenanceModeActionResult(status="activated", maintenance_mode=mode)


@app.post("/maintenance-mode/lift", response_model=MaintenanceModeOut)
async def lift_maintenance_mode(
    payload: MaintenanceModeLift | None = None,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> MaintenanceModeOut:
    """Only the currently active superuser may lift it (4.8) - their
    identity lives in auth-service (P6-S5), hence the cross-service check
    instead of a second, independent source of truth here. Since P63-S1,
    reuses the shared `_is_active_superuser` helper (this endpoint was the
    original, one-off inline version every other direct
    `require_capability` call site was missing). Actor: the request principal
    (P85-S2, ADR 0240); the body field was removed in P85-S5."""
    lifted_by = identity.actor
    if not await _is_active_superuser(lifted_by):
        raise HTTPException(
            status_code=403,
            detail="Nur der aktuell aktive Superuser darf den Wartungsmodus aufheben",
        )

    mode = await repository.lift_maintenance_mode(session, lifted_by=lifted_by)
    await session.commit()
    await publish_event(
        "permission.maintenance_mode.lifted",
        {"lifted_by": mode.lifted_by},
        actor=mode.lifted_by,
    )
    return mode


# --- Delegation during absence (4.4a, P14-S11) -------------------------


@app.post("/delegations", response_model=DelegationOut, status_code=201)
async def create_delegation(
    payload: DelegationCreate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DelegationOut:
    """A person registers a deputy for themself (4.4a) - deliberately no
    field for ``delegator_principal_id`` in the request body: the delegating
    person is always the requester (``X-DMS-Principal``); nobody can create
    a delegation on behalf of a third person."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if payload.ends_at <= payload.starts_at:
        raise HTTPException(status_code=400, detail="ends_at muss nach starts_at liegen")

    delegation = await repository.create_delegation(
        session,
        delegator_principal_id=x_dms_principal,
        deputy_principal_id=payload.deputy_principal_id,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        scope_object_type_ids=payload.scope_object_type_ids,
        scope_process_definition_ids=payload.scope_process_definition_ids,
        scope_folder_resource_ids=payload.scope_folder_resource_ids,
        scope_case_resource_ids=payload.scope_case_resource_ids,
    )
    await session.commit()
    await publish_event(
        "permission.delegation.created",
        {"delegation_id": delegation.id, "deputy_principal_id": delegation.deputy_principal_id},
        actor=x_dms_principal,
    )
    return delegation


@app.get("/delegations", response_model=list[DelegationOut])
async def list_delegations(
    delegator_principal_id: str | None = None,
    deputy_principal_id: str | None = None,
    active_only: bool = False,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[DelegationOut]:
    """RBAC (Post-Roadmap Phase 38 Session 3) - previously fully ungated,
    including the installation-wide overview call with NEITHER filter set
    (`admin-ui`'s `DelegationsAdmin.tsx`, showing every delegation across
    every principal). Self-service remains ungated by design (`user-ui`'s
    `DelegationsPane.tsx` always filters by the caller's OWN principal, see
    below) - only two cases now require `admin.user_management`: querying
    with no filter at all, or querying for a principal that is not the
    caller (closes a snooping vector this endpoint otherwise leaves open:
    passing someone else's ID as the filter)."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    filters_are_own_principal = delegator_principal_id in (
        None,
        x_dms_principal,
    ) and deputy_principal_id in (None, x_dms_principal)
    is_self_service = (
        bool(delegator_principal_id or deputy_principal_id) and filters_are_own_principal
    )
    if not is_self_service:
        is_superuser = await _is_active_superuser(x_dms_principal)
        try:
            await repository.require_capability(
                session, x_dms_principal, "admin.user_management", is_superuser=is_superuser
            )
        except repository.MissingRequiredPermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
    return await repository.list_delegations(
        session,
        delegator_principal_id=delegator_principal_id,
        deputy_principal_id=deputy_principal_id,
        active_only=active_only,
    )


@app.get("/delegations/active-for-deputy/{principal_id}", response_model=list[DelegationOut])
async def list_active_delegations_for_deputy(
    principal_id: str, session: AsyncSession = Depends(get_session)
) -> list[DelegationOut]:
    """Who ``principal_id`` is currently active as a deputy for (4.4a) - used
    by user-ui/reviewer-ui to populate "on behalf of" selection lists,
    without the frontend having to filter over all delegations itself."""
    return await repository.list_delegations(
        session, deputy_principal_id=principal_id, active_only=True
    )


@app.get("/delegations/check", response_model=DelegationCheckResult)
async def check_delegation(
    deputy_principal_id: str,
    delegator_principal_id: str,
    process_definition_id: int | None = None,
    object_type_id: int | None = None,
    folder_resource_id: str | None = None,
    case_resource_id: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> DelegationCheckResult:
    """The actual enforcement endpoint (4.4a) - called by workflow-service
    "on behalf of" when completing a task (same pattern as document-service's
    `GET /check` for read permissions, P14-S10). `case_resource_id`
    (Post-Roadmap Phase 39 Session 4, ADR 0154) - the fourth scope
    dimension."""
    allowed = await repository.is_active_deputy_for(
        session,
        deputy_principal_id=deputy_principal_id,
        delegator_principal_id=delegator_principal_id,
        process_definition_id=process_definition_id,
        object_type_id=object_type_id,
        folder_resource_id=folder_resource_id,
        case_resource_id=case_resource_id,
    )
    return DelegationCheckResult(allowed=allowed)


@app.delete("/delegations/{delegation_id}", status_code=204)
async def revoke_delegation(
    delegation_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Early termination (4.4a) - by the delegating person themself or an
    authorized admin role (concept wording), NOT by the deputy themself
    (who could otherwise effectively extend someone else's delegation
    unilaterally by ignoring their own revocation option - revocation must
    be able to come from the side that carries the responsibility).

    RBAC (Post-Roadmap Phase 38 Session 3): the admin-role branch now
    checks the real `admin.user_management` capability directly against
    this service's own `repository` (a self-check, not an HTTP round trip
    to itself - `app.state.permission_client` does not exist in this
    service) instead of the legacy `X-DMS-Roles`/`delegation_revoke_
    admin_role` string-equality gate - same "replace, don't supplement, a
    placeholder mechanism" precedent as P32-S4's `admin.deletion_
    classified` migration. The self-revocation branch (own delegation) is
    untouched."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")

    delegation = await repository.get_delegation(session, delegation_id)
    if delegation is None:
        raise HTTPException(status_code=404, detail=f"Delegation {delegation_id!r} unbekannt")
    is_admin = True
    if delegation.delegator_principal_id != x_dms_principal:
        is_superuser = await _is_active_superuser(x_dms_principal)
        try:
            await repository.require_capability(
                session, x_dms_principal, "admin.user_management", is_superuser=is_superuser
            )
        except repository.MissingRequiredPermissionError:
            is_admin = False
    if not is_admin:
        raise HTTPException(
            status_code=403,
            detail=(
                "Nur die vertretene Person oder eine Admin-Rolle darf diese Delegation widerrufen"
            ),
        )

    await repository.revoke_delegation(session, delegation_id, revoked_by=x_dms_principal)
    await session.commit()
    await publish_event(
        "permission.delegation.revoked",
        {"delegation_id": delegation_id},
        actor=x_dms_principal,
    )


@app.post("/org-hierarchy-grants", response_model=OrgHierarchyGrantOut, status_code=201)
async def create_org_hierarchy_grant(
    payload: OrgHierarchyGrantCreate,
    session: AsyncSession = Depends(get_session),
) -> OrgHierarchyGrantOut:
    """The org-hierarchy foundation (P31-S9) put to use for dynamic access
    grants (Post-Roadmap Phase 31 Session 10, [ADR 0121]) - called by
    `workflow-service` when a claimed task's assignee (or the instance's
    creator) requests temporary access for their supervisor(s)/chain/org
    unit. Deliberately ungated, like `GET /delegations/check` - no internal
    service auth exists in this project (same documented gap), and this
    endpoint's only intended caller is workflow-service itself, never a
    browser directly. Unlike `POST /delegations` (self-service, delegator
    always = `X-DMS-Principal`), `principal_id` here is an explicit body
    field - the caller resolves it from its own claim/instance data, not
    from whoever happens to be calling."""
    delegations = await repository.create_org_hierarchy_grant(
        session,
        principal_id=payload.principal_id,
        grant_kind=payload.grant_kind,
        process_definition_id=payload.process_definition_id,
        ends_at=payload.ends_at,
        case_resource_id=payload.case_resource_id,
    )
    await session.commit()
    return OrgHierarchyGrantOut(
        delegation_ids=[d.id for d in delegations],
        deputy_principal_ids=[d.deputy_principal_id for d in delegations],
    )


@app.delete("/org-hierarchy-grants/{delegation_id}", status_code=204)
async def revoke_org_hierarchy_grant(
    delegation_id: str, session: AsyncSession = Depends(get_session)
) -> None:
    """Cleanup counterpart to `POST /org-hierarchy-grants` (Post-Roadmap
    Phase 31 Session 10) - `workflow-service` calls this when a task's
    claim is released or the task completes, ending the "for the task's
    duration" grant early rather than waiting for `ends_at`. Deliberately a
    SEPARATE, ungated endpoint from `DELETE /delegations/{id}` rather than
    reusing it: that endpoint requires the caller to BE the delegator (or
    hold the delegation-admin role), an identity workflow-service's
    automated cleanup call has no natural way to present - this endpoint is
    system-to-system revocation of grants the system itself created, the
    same "no internal service auth" posture as creation above."""
    try:
        await repository.revoke_delegation(
            session, delegation_id, revoked_by="system:workflow-service"
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
