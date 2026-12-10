import asyncio
import base64
import binascii
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Literal

import httpx
from dms_common import (
    ActingIdentity,
    acting_headers,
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
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from workflow_service import (
    consumer,
    federation_crypto,
    metrics,
    migrations,
    repository,
    spiff_adapter,
)
from workflow_service.approval_client import ApprovalClient
from workflow_service.archival_client import ArchivalServiceClient
from workflow_service.auth_client import AuthServiceClient
from workflow_service.case_client import CaseServiceClient
from workflow_service.document_client import DocumentServiceClient
from workflow_service.federation_client import FederationHubClient
from workflow_service.license_client import LicenseStatusClient
from workflow_service.models import FederationConfig, FederationIdentity
from workflow_service.permission_client import PermissionServiceClient
from workflow_service.schemas import (
    BusinessCalendarCreate,
    BusinessCalendarOut,
    BusinessCalendarUpdate,
    CompletedTaskOut,
    DmnDefinitionDetailOut,
    DmnDefinitionOut,
    FederationConfigOut,
    FederationConfigUpdate,
    InstanceModificationOut,
    MigrateRequest,
    MigrationPreviewRequest,
    MigrationReportOut,
    OrgHierarchyGrantRequest,
    OrgHierarchyGrantResultOut,
    ProcessDefinitionDetailOut,
    ProcessDefinitionImportResult,
    ProcessDefinitionOut,
    ProcessInstanceCreate,
    ProcessInstanceOut,
    ReadyTaskOut,
    ReadyTaskWithInstanceOut,
    RouteAddRequest,
    RouteClosableOut,
    RouteOut,
    RoutePresetIn,
    RoutePresetOut,
    RouteRecallRequest,
    RouteRemoveRequest,
    RouteReorderRequest,
    RouteReserveRequest,
    RouteSignatureOut,
    RouteStepCloseRequest,
    RouteStepOut,
    SendBackRequest,
    SkipTaskRequest,
    TaskClaimCreate,
    TaskClaimOut,
    TaskCompleteRequest,
    TaskReassignRequest,
    TerminateInstanceRequest,
    XdomeaHandoffInboundResultOut,
)
from workflow_service.settings import Settings
from workflow_service.signature_client import SignatureServiceClient

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)

_SIGNATURE_LEVEL_RANK = {"ses": 0, "aes": 1, "qes": 2}
_FEDERATION_IDENTITY_ID = 1
_FEDERATION_CONFIG_ID = 1
_FEDERATED_TASK_TYPES = ("federated", "federated_return")
# Reserved `process_type` value (Post-Roadmap Phase 43 Session 1, ADR
# 0147/ADR 0159): recognized by `federation_inbound` BEFORE it falls
# through to the generic `federation_process_type_map` lookup, and by
# `_dispatch_outbound_federated_task` as the trigger for building an
# XDOMEA package instead of sending raw SpiffWorkflow task data.
_XDOMEA_CASE_HANDOFF_PROCESS_TYPE = "xdomea.case_handoff"


# Own, swappable synchronous client (instead of the free `httpx.post()`
# function) - tests replace it via `monkeypatch` with an `httpx.Client` using
# `httpx.MockTransport`, the same stubbing principle as `federation-hub-service`'s
# tests (there `httpx.AsyncClient`/`ASGITransport`, here synchronous, see below).
_connector_http_client = httpx.Client()


# Reserved process-data key (P85-S3, ADR 0240): the acting identity that
# completed the most recent user task. A connector call sends it as
# `X-DMS-On-Behalf-Of`, so its target records the human behind the automated
# step (e.g. ocr-service's reviewer) instead of reading a body field.
LAST_COMPLETED_BY_KEY = "dms_last_completed_by"


def _handle_connector_task(extensions: dict[str, str], data: dict) -> dict:
    """Registered with `spiff_adapter.ConnectorServiceTask` (7.1 "triggering a
    connector call", P12-S2) - deliberately the only place in this service
    that calls `httpx` synchronously: SpiffWorkflow's `do_engine_steps()` is
    entirely synchronous (no `async`/`await` anywhere in the engine), so a
    call here already blocks the surrounding `async def` request handler
    anyway - consistent with every other SpiffWorkflow interaction in this
    service (see `spiff_adapter.py` module docstring), no new async/sync
    bridge needed. This service itself has no knowledge of `serviceUrl` -
    completely generic, no knowledge of the calling service (migration-
    service is the first, but not the only conceivable user). `serviceUrl`
    supports `{placeholder}` substitution from the current process data
    (`str.format(**data)`) - this lets, for example, a per-instance
    `transfer_id` flow into the URL, without the BPMN file itself needing
    to be generated individually per instance."""
    service_url = extensions.get("serviceUrl")
    if not service_url:
        raise RuntimeError("connector_call Service Task ohne serviceUrl-Extension")
    try:
        service_url = service_url.format(**data)
    except (KeyError, IndexError) as exc:
        raise RuntimeError(
            f"serviceUrl {service_url!r} referenziert eine unbekannte Prozessvariable: {exc}"
        ) from exc
    response = _connector_http_client.post(
        service_url,
        json=data,
        # P54-S2/ADR 0173: a fixed system-identity header, unconditional on
        # every connector_call target - the same established
        # "trusted internal caller sends a fixed principal string"
        # convention this service already uses for its own document_client
        # (`_SYSTEM_PRINCIPAL_HEADERS`). Additive only: no existing target
        # checks this header except `migration-service` since this session.
        # P85-S3 (ADR 0240): plus, when a person completed the step before
        # this call, `X-DMS-On-Behalf-Of` naming them.
        headers=acting_headers("workflow-service", data.get(LAST_COMPLETED_BY_KEY)),
        timeout=settings.connector_call_timeout_seconds,
    )
    response.raise_for_status()
    body = response.json()
    return body if isinstance(body, dict) else {}


spiff_adapter.register_connector_task_handler(_handle_connector_task)


async def _apply_approved_process_definition_import(
    name: str, bpmn_xml: str, process_id: str | None
) -> None:
    """Applies a BPMN import approved via the four-eyes principle
    (Post-Roadmap Phase 21 Session 4, ADR 0087) - the same
    `repository.create_process_definition` that the immediate, ungated
    path in `create_process_definition` (endpoint) also uses, here just
    with its own session instead of the request session (no HTTP request
    context in the consumer, see `consumer.py`). BPMN validation was
    deliberately deferred at the original request (like
    `config_service._apply_config_document` also only performs its schema
    validation here) - an invalid BPMN therefore only fails now, not
    already when the approval request is created."""
    async with app.state.session_factory() as session:
        try:
            await repository.create_process_definition(
                session, name=name, bpmn_xml=bpmn_xml, process_id=process_id
            )
        except repository.InvalidBpmnError:
            logger.exception(
                "Genehmigter BPMN-Import für Prozessfamilie %r ist ungültiges BPMN "
                "(Validierung war bei der Anfrage bewusst zurückgestellt, siehe ADR 0087)",
                name,
            )
            return
        await session.commit()


async def _sla_poll_loop(
    session_factory: async_sessionmaker[AsyncSession], permission_client: PermissionServiceClient
) -> None:
    """SLA time monitoring (P6-S2, ADR 0020): polls instead of reacting in a
    push-based way, since neither SpiffWorkflow nor this project brings its
    own background scheduler. An error in one tick does not abort the loop,
    so a single broken blob doesn't stop SLA monitoring for all other
    running instances. Since P6-S6, additionally: skips the tick while
    maintenance mode is active (4.8) - "scheduled/periodic jobs are
    paused"."""
    while True:
        try:
            if not await permission_client.is_maintenance_active():
                await run_sla_tick(session_factory, permission_client)
        except Exception:
            logger.exception(
                "SLA-Poll-Tick fehlgeschlagen - wird beim nächsten Tick erneut versucht."
            )
        await asyncio.sleep(settings.sla_poll_interval_seconds)


async def run_sla_tick(
    session_factory: async_sessionmaker[AsyncSession], permission_client: PermissionServiceClient
) -> list:
    """One SLA tick: due boundary timers fire and their events go out. With
    several replicas only the one holding the tick lock does the work
    (P101-S1, ADR 0273); the others return an empty list."""
    async with session_factory() as session:
        # Every replica (P101-S1): another replica may have changed a
        # business calendar; this replica's timer arithmetic, also on
        # the request path, must not use a stale copy for long.
        await repository.refresh_business_calendar_cache(session)
        # One replica per tick (P101-S1, ADR 0273): the others skip,
        # so a due timer fires - and its escalation goes out - once.
        if await repository.try_replica_lock(session, repository.SLA_TICK_LOCK):
            results = await repository.advance_timers(session)
        else:
            results = []
        await session.commit()
    for result in results:
        for fired in result.fired:
            metrics.count_escalation()
            # A bound lane's members are notified (P93-S1, ADR 0249).
            binding = None
            members: list[str] = []
            if fired.lane:
                async with session_factory() as session:
                    definition = await repository.get_process_definition(
                        session, result.instance.process_definition_id
                    )
                    binding = (definition.lane_bindings or {}).get(fired.lane)
                if binding is not None:
                    try:
                        members = await permission_client.lane_members(binding)
                    except Exception:  # noqa: BLE001 - escalation still goes out
                        logger.warning("lane_members_lookup_failed", exc_info=True)
            # P107-S3 (ADR 0291): a process may name a role to escalate to
            # (process datum `escalation_role`, a role name); its members are
            # resolved here like a lane's, so the e-mail reaches people
            # instead of one opaque address.
            role = fired.data.get("escalation_role")
            role_members: list[str] = []
            if isinstance(role, str) and role.strip():
                try:
                    role_members = await permission_client.lane_members({"role": role.strip()})
                except Exception:  # noqa: BLE001 - escalation still goes out
                    logger.warning("escalation_role_lookup_failed", exc_info=True)
            await publish_event(
                "workflow.task.escalated",
                subject=result.instance.id,
                payload={
                    "process_definition_id": result.instance.process_definition_id,
                    "business_key": result.instance.business_key,
                    "task_name": fired.name,
                    "lane": fired.lane,
                    "lane_binding": binding,
                    "lane_members": members,
                    "escalation_email": fired.data.get("escalation_email"),
                    "escalation_role": role if isinstance(role, str) else None,
                    "escalation_role_members": role_members,
                },
                actor="system:sla-poll",
            )
        if result.newly_completed:
            await publish_event(
                "workflow.instance.completed",
                subject=result.instance.id,
                payload={"business_key": result.instance.business_key},
                actor="system:sla-poll",
            )
    return results


async def _task_claim_expiry_poll_loop(
    session_factory: async_sessionmaker[AsyncSession], permission_client: PermissionServiceClient
) -> None:
    """Claim-abandonment notification (14.2/8, Post-Roadmap Phase 35
    Session 3, ADR 0145) - the notification half of the feature ADR 0121
    scoped out ("no notifications"). Same error-isolation/maintenance-skip
    idiom as `_sla_poll_loop` above, own (much coarser) poll interval - an
    abandonment notice is not time-critical to the minute. A separate loop
    rather than folded into `_sla_poll_loop`: that one is specifically
    about BPMN boundary-timer SLA breaches, a different concern from a
    claim that was never released/completed, even though both happen to
    share this service's "poll instead of push" architecture (ADR 0020)."""
    while True:
        try:
            if not await permission_client.is_maintenance_active():
                await run_claim_expiry_tick(session_factory)
        except Exception:
            logger.exception(
                "Claim-Abandonment-Poll-Tick fehlgeschlagen - wird beim nächsten Tick erneut "
                "versucht."
            )
        await asyncio.sleep(settings.task_claim_expiry_poll_interval_seconds)


async def run_claim_expiry_tick(session_factory: async_sessionmaker[AsyncSession]) -> list:
    """One claim-abandonment tick; only the replica holding the tick lock
    notifies (P101-S1, ADR 0273). Returns the notified claims."""
    due_claims = []
    async with session_factory() as session:
        # One replica per tick (P101-S1): two would both see a claim as
        # due and notify its holder twice.
        due = (
            await repository.list_claims_due_for_expiry_notice(
                session, threshold_hours=settings.claim_abandonment_threshold_hours
            )
            if await repository.try_replica_lock(session, repository.CLAIM_EXPIRY_TICK_LOCK)
            else []
        )
        for claim in due:
            instance = await repository.get_instance(session, claim.instance_id)
            task_name = claim.task_id
            for task in await repository.indexed_ready_tasks(session, claim.instance_id):
                if task.id == claim.task_id:
                    task_name = task.name
                    break
            claim.expiry_notified_at = datetime.now(UTC)
            due_claims.append(
                (
                    claim.instance_id,
                    claim.task_id,
                    claim.principal_id,
                    task_name,
                    instance.business_key,
                )
            )
        await session.commit()
    for instance_id, task_id, principal_id, task_name, business_key in due_claims:
        await publish_event(
            "workflow.task_claim.abandoned",
            subject=instance_id,
            payload={
                "task_id": task_id,
                "task_name": task_name,
                "principal_id": principal_id,
                "business_key": business_key,
            },
            actor="system:task-claim-expiry-poll",
        )
    return due_claims


async def _get_or_seed_federation_config(session: AsyncSession) -> FederationConfig:
    """7.4/P13-S3: the version compatibility declaration has lived in this
    DB row since P13-S3 instead of directly in `Settings` - seeded from the
    (still valid) `Settings` defaults on the very first access,
    backward-compatible with all installations that have never executed a
    `PUT /federation/config`."""
    config = await session.get(FederationConfig, _FEDERATION_CONFIG_ID)
    if config is None:
        config = FederationConfig(
            id=_FEDERATION_CONFIG_ID,
            version=settings.installation_version,
            min_compatible_peer_version=settings.installation_min_compatible_peer_version,
            updated_at=datetime.now(UTC),
        )
        session.add(config)
        await session.flush()
    return config


async def _ensure_federation_identity(
    session_factory: async_sessionmaker[AsyncSession],
) -> FederationHubClient | None:
    """One-time self-registration at the Federation Hub (7.4, P6-S9) -
    opt-in, stays `None` without a configured
    `settings.federation_hub_base_url` (see
    `docs/services/workflow-service.md` "Federation"). Analogous to
    `maybe_start_registration` from `dms-registry-client`, but deliberately
    without reusing that lib: the Hub is not an internal service-discovery
    entry of this installation but an external, cross-installation service
    with its own registration/auth protocol (API key instead of heartbeat,
    RSA key pair instead of health endpoint, see
    `federation_client.py`/`federation_crypto.py`)."""
    if not settings.federation_hub_base_url:
        return None
    client = FederationHubClient(
        settings.federation_hub_base_url, timeout=settings.federation_hub_request_timeout_seconds
    )
    callback_base_url = f"{settings.installation_gateway_base_url}/api/workflow-service"
    async with session_factory() as session:
        config = await _get_or_seed_federation_config(session)
        identity = await session.get(FederationIdentity, _FEDERATION_IDENTITY_ID)
        if identity is None:
            # Same "not a hard dependency" guarantee as the re-registration
            # branch below - a Hub-side rejection/outage on this
            # installation's very FIRST registration attempt must not
            # crash startup either (previously did: an uncaught
            # `httpx.HTTPError` here aborted `lifespan()` entirely, so any
            # genuinely fresh installation whose callback_base_url the Hub
            # rejects - e.g. the private-address SSRF guard, Phase 60 - or
            # any environment without the Hub reachable yet, could never
            # start at all). Left unregistered, retried on next restart.
            try:
                private_pem, public_pem = federation_crypto.generate_keypair()
                hub_public_key_pem = await client.get_hub_public_key()
                installation_id = str(uuid.uuid4())
                await client.register(
                    installation_id=installation_id,
                    private_key_pem=private_pem,
                    display_name=settings.installation_display_name,
                    callback_base_url=callback_base_url,
                    public_key_pem=public_pem.decode("utf-8"),
                    version=config.version,
                    min_compatible_peer_version=config.min_compatible_peer_version,
                )
            except httpx.HTTPError:
                logger.warning("federation_hub_initial_registration_failed")
            else:
                identity = FederationIdentity(
                    id=_FEDERATION_IDENTITY_ID,
                    installation_id=installation_id,
                    private_key_pem=private_pem,
                    public_key_pem=public_pem,
                    hub_public_key_pem=hub_public_key_pem.encode("utf-8"),
                    created_at=datetime.now(UTC),
                )
                session.add(identity)
                await session.commit()
        else:
            # Re-registration on every start (upsert like with the internal
            # registry) - keeps e.g. `callback_base_url`/`version` current
            # if Settings/`FederationConfig` have changed between restarts.
            # A failure (Hub currently unreachable) does not block our own
            # start - Federation is a bonus feature, not a hard dependency
            # of this installation.
            try:
                await client.register(
                    installation_id=identity.installation_id,
                    private_key_pem=identity.private_key_pem,
                    display_name=settings.installation_display_name,
                    callback_base_url=callback_base_url,
                    public_key_pem=identity.public_key_pem.decode("utf-8"),
                    version=config.version,
                    min_compatible_peer_version=config.min_compatible_peer_version,
                )
            except httpx.HTTPError:
                logger.warning("federation_hub_reregistration_failed")
    return client


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    # Schema migrations (P105-S55, ADR 0260): applied once, journaled,
    # under an advisory lock; `migrations.py` holds the steps.
    app.state.schema = (await migrations.build_runner(engine).run()).as_dict()
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    # Business calendar cache (P14-S5): `business_days()` reads it
    # synchronously from within `spiff_adapter.py` (no DB access possible
    # from SpiffWorkflow's synchronous `has_fired()` evaluation) - loaded
    # once at startup, after which `repository.py` keeps it current after
    # every write access. Must come before the SLA poll loop below, so an
    # already-running timer doesn't hit an empty cache.
    async with app.state.session_factory() as session:
        await repository.refresh_business_calendar_cache(session)
        # The shipped circulation template (P93-S3, ADR 0249).
        await repository.ensure_circulation_template(session)
        await session.commit()
    # Ready-task index (P95-S1b): instances saved before it existed are
    # indexed once, before the first request reads the index.
    indexed = await repository.backfill_ready_task_index(app.state.session_factory)
    if indexed:
        logger.info("ready_task_index_backfilled", extra={"instances": indexed})
    # P95-S1f: who is responsible for each ready task, for rows from before
    # the columns existed (cheap: no engine state is read).
    await repository.refresh_all_responsible(app.state.session_factory)
    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)
    app.state.auth_client = AuthServiceClient(settings.auth_service_base_url)
    app.state.signature_client = SignatureServiceClient(settings.signature_service_base_url)
    app.state.case_client = CaseServiceClient(settings.case_service_base_url)
    app.state.document_client = DocumentServiceClient(settings.document_service_base_url)
    app.state.archival_client = ArchivalServiceClient(settings.archival_service_base_url)
    app.state.federation_client = await _ensure_federation_identity(app.state.session_factory)
    app.state.license_client = LicenseStatusClient(
        settings.registry_service_base_url or "",
        settings.service_name,
        settings.license_status_cache_ttl_seconds,
    )

    # Sensor concept (10.1, full rollout): a fresh `SensorConfigClient` per
    # startup, bound into the module-level `sensor_config_proxy` - not a
    # module-level client itself (`SensorConfigProxy`'s docstring: its httpx
    # client can't outlive the event loop it was first used on).
    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    # Pure producer (no consumer, see docs/services/workflow-service.md
    # "Events") - own stream, a producer must create it itself (ADR 0001).
    event_bus = NatsEventBusClient(settings.nats_url, stream="workflow")
    await event_bus.connect()
    app.state.event_bus = event_bus

    # BPMN import review gate (4.3, Post-Roadmap Phase 21 Session 4, ADR 0087):
    app.state.approval_client = ApprovalClient(settings.permission_service_base_url)
    # Pure consumer, no own stream (`ensure_stream=False`) - unlike
    # `event_bus` above (workflow-service's own `"workflow"` stream), this
    # second, separate client only reacts to permission-service's
    # already-existing `permission.approval.approved` event, same pattern
    # as `config_service.main.lifespan`.
    approval_consumer_bus = NatsEventBusClient(settings.nats_url, ensure_stream=False)
    await approval_consumer_bus.connect()
    app.state.approval_consumer_bus = approval_consumer_bus
    await consumer.start_consuming(
        approval_consumer_bus, settings.approval_subjects, _apply_approved_process_definition_import
    )

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("workflow-service"),
        sensors=sensor_registry.declarations(),
    )

    sla_poll_task = asyncio.create_task(
        _sla_poll_loop(app.state.session_factory, app.state.permission_client)
    )
    task_claim_expiry_poll_task = asyncio.create_task(
        _task_claim_expiry_poll_loop(app.state.session_factory, app.state.permission_client)
    )

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis, exc_info=True)

    yield

    # Every step bounded and named (dms_common.shutdown, P91-S6): one step
    # that never completes once hung this service's test teardown.
    for task in (sla_poll_task, task_claim_expiry_poll_task):
        task.cancel()
        await bounded_shutdown_step(f"task {task.get_coro().__qualname__}", task)
    sensor_config_proxy.unbind()
    await bounded_shutdown_step("sensor_config_client.stop", app.state.sensor_config_client.stop())
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    await bounded_shutdown_step("event_bus.close", event_bus.close())
    await bounded_shutdown_step("approval_consumer_bus.close", approval_consumer_bus.close())
    for name in (
        "approval_client",
        "permission_client",
        "auth_client",
        "signature_client",
        "case_client",
        "document_client",
        "archival_client",
        "license_client",
    ):
        await bounded_shutdown_step(f"{name}.close", getattr(app.state, name).close())
    if app.state.federation_client is not None:
        await bounded_shutdown_step("federation_client.close", app.state.federation_client.close())
    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name, version=component_version("workflow-service"), lifespan=lifespan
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
    event = Event(
        event_type=event_type,
        service_name=settings.service_name,
        subject=subject,
        payload=payload,
        actor=actor,
        on_behalf_of=on_behalf_of,
    )
    await app.state.event_bus.publish(event_type, event.to_bytes())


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


async def _dispatch_outbound_federated_task(
    session: AsyncSession, instance_id: str, task: spiff_adapter.TaskInfo
) -> None:
    """Automatic handover (7.4): a `taskType=federated` task is never
    completed by a human (see `_reject_manual_federated_completion`), but
    handed over to the Federation Hub immediately once ready.

    Post-Roadmap Phase 43 Session 1 (ADR 0147/ADR 0159): when
    `targetProcessType` is the reserved `xdomea.case_handoff` value, the
    payload sent is NOT raw SpiffWorkflow `task.data` (the generic case)
    but a freshly built XDOMEA export package, base64-encoded under
    `package_base64` - everything else about dispatch (handover creation,
    `FederationTask` bookkeeping, no immediate task completion) is
    unchanged; the original task only completes once the receiving side's
    import confirmation arrives via the existing, unmodified
    `/federation/inbound-result` path (see
    `_handle_inbound_xdomea_handoff`)."""
    identity = await session.get(FederationIdentity, _FEDERATION_IDENTITY_ID)
    target_installation_id = task.extensions.get("targetInstallationId")
    target_process_type = task.extensions.get("targetProcessType")
    if identity is None or not target_installation_id or not target_process_type:
        logger.warning(
            "federated_task_missing_configuration",
            extra={"instance_id": instance_id, "task_id": task.id},
        )
        return

    # By id (P84-S2): the hub's list is paged, a list search missed targets.
    target = await app.state.federation_client.get_installation(target_installation_id)
    if target is None:
        logger.warning(
            "federated_task_unknown_target",
            extra={"instance_id": instance_id, "target_installation_id": target_installation_id},
        )
        return

    if target_process_type == _XDOMEA_CASE_HANDOFF_PROCESS_TYPE:
        case_id = task.data.get("case_id")
        if not case_id:
            logger.warning(
                "xdomea_handoff_missing_case_id",
                extra={"instance_id": instance_id, "task_id": task.id},
            )
            return
        leser_name = (
            task.extensions.get("leserName") or target.get("display_name") or target_installation_id
        )
        try:
            package_bytes = await app.state.archival_client.export_case(
                case_id, leser_name=leser_name
            )
        except httpx.HTTPError as exc:
            logger.warning(
                "xdomea_handoff_export_failed: %s",
                exc,
                extra={"instance_id": instance_id, "task_id": task.id, "case_id": case_id},
            )
            return
        payload = {
            "package_base64": base64.b64encode(package_bytes).decode("ascii"),
            "case_id": case_id,
        }
    else:
        payload = task.data

    encrypted_payload = federation_crypto.encrypt_for(
        target["public_key_pem"].encode("utf-8"), payload
    )

    # `handover_id` is deliberately generated here (not by the Hub), and our
    # own FederationTask row is committed already BEFORE the Hub call: the
    # Hub can deliver synchronously back into this very installation (e.g. a
    # handover to our own installation_id, see ADR 0028 "self-loopback") -
    # without this commit the row would not yet be visible on a nested
    # callback (`/federation/inbound-result`) due to Postgres transaction
    # isolation, since the outer transaction only commits after returning
    # from `create_handover()`.
    handover_id = str(uuid.uuid4())
    await repository.create_federation_task(
        session,
        process_instance_id=instance_id,
        task_id=task.id,
        handover_id=handover_id,
        direction="outbound",
        origin_installation_id=None,
        status="pending",
    )
    await session.commit()

    try:
        handover = await app.state.federation_client.create_handover(
            installation_id=identity.installation_id,
            private_key_pem=identity.private_key_pem,
            handover_id=handover_id,
            to_installation_id=target_installation_id,
            process_type=target_process_type,
            encrypted_payload=encrypted_payload,
        )
    except httpx.HTTPError as exc:
        logger.warning(
            "federated_handover_creation_failed: %s",
            exc,
            extra={"instance_id": instance_id, "task_id": task.id},
        )
        return

    federation_task = await repository.get_federation_task_by_handover(session, handover_id)
    if federation_task is not None:
        await repository.update_federation_task_status(session, federation_task, handover["status"])
        await session.commit()


async def _dispatch_federated_return_task(
    session: AsyncSession, instance_id: str, task: spiff_adapter.TaskInfo
) -> None:
    """Counterpart on the receiving side (7.4): automatically sends the
    result of a `taskType=federated_return` task back to the original
    installation via the Federation Hub as soon as the task is ready."""
    identity = await session.get(FederationIdentity, _FEDERATION_IDENTITY_ID)
    inbound = await repository.get_inbound_federation_task_for_instance(session, instance_id)
    if identity is None or inbound is None or inbound.origin_installation_id is None:
        logger.warning(
            "federated_return_task_missing_origin",
            extra={"instance_id": instance_id, "task_id": task.id},
        )
        return

    origin = await app.state.federation_client.get_installation(inbound.origin_installation_id)
    if origin is None:
        logger.warning(
            "federated_return_task_unknown_origin",
            extra={
                "instance_id": instance_id,
                "origin_installation_id": inbound.origin_installation_id,
            },
        )
        return

    encrypted_result = federation_crypto.encrypt_for(
        origin["public_key_pem"].encode("utf-8"), task.data
    )
    try:
        result = await app.state.federation_client.send_result(
            installation_id=identity.installation_id,
            private_key_pem=identity.private_key_pem,
            handover_id=inbound.handover_id,
            outcome="completed",
            encrypted_result=encrypted_result,
        )
    except httpx.HTTPError as exc:
        logger.warning(
            "federated_return_send_failed: %s",
            exc,
            extra={"instance_id": instance_id, "task_id": task.id},
        )
        return

    # The Hub itself responds with 200 even if the forwarding to the origin
    # installation behind it fails (see
    # `federation_hub_service.main.submit_handover_result`) - `result["status"]`
    # reflects the actual delivery success, not just our own successful
    # handover to the Hub.
    status = "returned" if result.get("status") == "completed" else "return_delivery_failed"
    await repository.mark_inbound_federation_task_returned(
        session, inbound, task_id=task.id, status=status
    )


async def _dispatch_pending_federation_tasks(session: AsyncSession, instance_id: str) -> None:
    """Called after every operation that can create newly ready tasks
    (instance start, task completion, SLA poll tick, federation inbound) -
    detects newly ready `federated`/`federated_return` tasks and triggers
    the matching action. Already-dispatched tasks are skipped via
    `FederationTask` rows (no duplicate delivery)."""
    if app.state.federation_client is None:
        return
    try:
        tasks = await repository.get_ready_tasks(session, instance_id)
    except repository.NotFoundError:
        return
    for task in tasks:
        task_type = task.extensions.get("taskType")
        if task_type not in _FEDERATED_TASK_TYPES:
            continue
        if await repository.get_federation_task_by_task(session, instance_id, task.id) is not None:
            continue
        if task_type == "federated":
            await _dispatch_outbound_federated_task(session, instance_id, task)
        else:
            await _dispatch_federated_return_task(session, instance_id, task)


async def _require_object_config(x_dms_principal: str) -> None:
    """Retrofit P6-S6: process definitions (including script task upload,
    per `docs/services/workflow-service.md` "a real security concern") are
    from now on an administrative action, not regular functional use -
    requires the domain admin capability `admin.object_config` (the same
    "object type/workflow configuration" role from P6-S5, now actually
    enforced for the first time, including a real technical account
    `config-admin`). Instance start/task completion, on the other hand,
    originally (P6-S6 clarification decision) did not need a domain admin
    role - since Post-Roadmap Phase 19 Session 9 (ADR 0074) they instead
    check `workflow.write`, see `_require_workflow_permission` below (RBAC
    instead of the admin domain, no contradiction with the original
    decision "no domain admin role needed")."""
    allowed = bool(x_dms_principal) and await app.state.permission_client.has_permission(
        x_dms_principal, "admin.object_config"
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Fehlende Domain-Admin-Rolle 'Objekttyp-/Workflow-Konfiguration'",
        )


async def _is_active_superuser(x_dms_principal: str) -> bool:
    """Superuser bypass (Post-Roadmap Phase 74 Session 2, ADR 0190) - this
    service previously had no local helper at all, unlike permission-
    service/query-service/plugin-orchestration-service, an already-named
    gap in both ADR 0195's and ADR 0211's own "Accepted, documented
    residual" sections. Same shape as those services' own
    `_is_active_superuser`: the caller must actually BE the currently
    active superuser (actor-matching, not "is some superuser active
    anywhere"), same reasoning as `permission-service`'s own
    `lift_maintenance_mode`. Fails safe on an unreachable auth-service
    (same fix as `permission-service`'s own `_is_active_superuser` this
    session) - previously unguarded, an auth-service outage would 500
    every caller instead of just losing the (optional) superuser
    bypass."""
    try:
        active, superuser_principal_id = await app.state.auth_client.get_active_superuser()
    except Exception:
        logger.warning(
            "superuser_status_check_failed - auth-service nicht erreichbar?", exc_info=True
        )
        return False
    return active and bool(x_dms_principal) and superuser_principal_id == x_dms_principal


async def _require_workflow_permission(x_dms_principal: str, *, access_type: str) -> None:
    """RBAC (Post-Roadmap Phase 19 Session 9, ADR 0074) - instance start/
    task completion were previously deliberately open to every
    authenticated principal (P6-S6 clarification decision, see
    `_require_object_config` above) - this session turns that into a real,
    admin-editable RBAC check (`workflow.write`) instead of a hardcoded
    open path, exactly the pattern already established in P19-S5/S7/S8.
    The "everyone" group (ADR 0067) grants `workflow.write` by default -
    preserves the previous de-facto-open behavior ("normal functional use
    shouldn't need a domain admin role"), but makes it admin-editable."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=PermissionServiceClient.ROOT_RESOURCE_ID,
        permission="workflow.write",
        access_type=access_type,
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Fehlende Berechtigung 'workflow.write'")


async def _reject_during_maintenance(x_dms_maintenance_active: str) -> None:
    """Emergency shutdown (4.8, P6-S6): "all running workflow instances ...
    paused" is implemented as "no new instances/no progress while the
    lock is active" (see ADR 0024 for the reasoning behind this
    limitation)."""
    if x_dms_maintenance_active.lower() == "true":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Systemweite Notfallsperre aktiv - Wartungsmodus",
        )


def _license_gate(action: Literal["read", "write"]):
    """Demo mode/lock behavior (Concept 9.3, P9-S2): workflow-service is
    the only licensable "application component" (9.1) that actually
    exists today. `"unlicensed"` locks completely (including reads),
    `"demo"` allows only read access (concept example verbatim). As a
    `Depends()` instead of manually in the function body like with
    maintenance mode, since an async cross-service call is needed here,
    not a simple header read. Federation endpoints are deliberately left
    out (a self-contained topic, Phase 13)."""

    async def _check() -> None:
        license_status = await app.state.license_client.get_status()
        if license_status == "unlicensed":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Lizenz erforderlich - Komponente 'workflow-service' nicht lizenziert.",
            )
        if license_status == "demo" and action == "write":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Demo-Modus aktiv - nur Lesezugriff verfügbar.",
            )

    return _check


@app.post(
    "/process-definitions",
    response_model=ProcessDefinitionOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_license_gate("write"))],
)
async def create_process_definition(
    bpmn_xml: UploadFile = File(...),
    name: str = Form(...),
    process_id: str | None = Form(None),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ProcessDefinitionOut | JSONResponse:
    """Since Post-Roadmap Phase 21 Session 4 (ADR 0087), optionally gated
    via the generic four-eyes mechanism (`workflow.process_definition.
    import`) - an uploaded BPMN document can contain script tasks/connector
    calls (see `docs/services/workflow-service.md` "a real security
    concern"), a second admin can review it before activation. By default
    (no configuration), behavior stays UNCHANGED: immediate creation,
    `201` + `ProcessDefinitionOut` as before - deliberately NOT always
    wrapped in a status envelope like `config_service`'s
    `POST /config/import` (ADR 0060), since this endpoint (unlike there)
    is firmly relied upon, as test/setup infrastructure, by very many
    existing callers (process designer, dozens of tests) for the unchanged
    success form - only the new, previously non-existent
    `pending_approval` case gets its own form (`202` +
    `ProcessDefinitionImportResult`), recognizable by the HTTP status."""
    await _require_object_config(x_dms_principal)
    xml_bytes = await bpmn_xml.read()
    try:
        xml_text = xml_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail="bpmn_xml ist kein gültiges UTF-8") from exc

    # Lane bindings (P93-S1, ADR 0249): every bound group or role must exist
    # here - checked before a four-eyes request, which then shows them.
    try:
        lane_bindings = spiff_adapter.parse_lane_bindings(xml_text)
    except spiff_adapter.BpmnParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    unknown = [
        f"{lane}: {_describe_binding(binding)}"
        for lane, binding in lane_bindings.items()
        if not await app.state.permission_client.binding_exists(binding)
    ]
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"Lane-Bindung an unbekannte Gruppe/Rolle: {'; '.join(unknown)}",
        )

    if await app.state.approval_client.requires_approval("workflow.process_definition.import"):
        request = await app.state.approval_client.create_request(
            action_type="workflow.process_definition.import",
            initiated_by=x_dms_principal,
            payload={
                "name": name,
                "bpmn_xml": xml_text,
                "process_id": process_id,
                # Shown to the reviewer: who the model lets work on what.
                "lane_bindings": lane_bindings,
            },
        )
        pending = ProcessDefinitionImportResult(
            status="pending_approval", approval_request_id=request["id"]
        )
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED, content=pending.model_dump(mode="json")
        )

    try:
        definition = await repository.create_process_definition(
            session, name=name, bpmn_xml=xml_text, process_id=process_id
        )
    except repository.InvalidBpmnError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    return definition


@app.get(
    "/process-definitions",
    response_model=list[ProcessDefinitionOut],
    dependencies=[Depends(_license_gate("read"))],
)
async def list_process_definitions(
    name: str | None = None, session: AsyncSession = Depends(get_session)
) -> list[ProcessDefinitionOut]:
    """Without `name`: newest version per process family (P6-S8). With
    `name`: complete version history of that family, newest first."""
    return await repository.list_process_definitions(session, name=name)


@app.get(
    "/process-definitions/{process_definition_id}",
    response_model=ProcessDefinitionDetailOut,
    dependencies=[Depends(_license_gate("read"))],
)
async def get_process_definition(
    process_definition_id: int, session: AsyncSession = Depends(get_session)
) -> ProcessDefinitionDetailOut:
    try:
        return await repository.get_process_definition(session, process_definition_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete(
    "/process-definitions/{process_definition_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(_license_gate("write"))],
)
async def delete_process_definition(
    process_definition_id: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _require_object_config(x_dms_principal)
    try:
        await repository.delete_process_definition(session, process_definition_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.ProcessDefinitionInUseError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()


@app.post(
    "/process-definitions/{process_definition_id}/restore",
    response_model=ProcessDefinitionOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_license_gate("write"))],
)
async def restore_process_definition(
    process_definition_id: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ProcessDefinitionOut:
    """Rollback (P25-S2): reads an arbitrary historical version of a
    process family (`process_definition_id` can be any version of this
    family, not just the respective newest) and creates from it a BRAND
    NEW, now-current version with exactly that version's
    `bpmn_xml`/`bpmn_process_id` - append-only like any other version
    creation (ADR 0027), no in-place edit/overwrite of the target version
    or any intermediate version. Calls the same (race-safe since P25-S1,
    ADR 0096) `repository.create_process_definition` as the regular upload
    path (`POST /process-definitions`) for this - thereby automatically
    inherits its advisory-lock protection against concurrent version
    assignment, without duplicating the version-number logic here.
    `process_id` is deliberately passed explicitly as the `bpmn_process_id`
    already resolved at the time of the origin version (not `None`) - a
    renewed automatic resolution is unnecessary and could even fail for a
    BPMN file with multiple top-level processes, even though the origin
    version itself was already uniquely resolved when it was created.

    Gated like `POST /process-definitions` (`admin.object_config` +
    license gate) - the same administrative action, just with content
    already known to the system instead of freshly uploaded content.
    Deliberately NOT additionally routed through the optional BPMN import
    review gate (ADR 0087, `workflow.process_definition.import`): its
    four-eyes check addresses externally uploaded content previously
    unknown to the system - the version restored here was already a
    perfectly regular version of this family before (possibly itself
    already approved once, if the gate was active at that time), not new,
    unreviewed content.

    No special case for "restoring the already-newest version" - just like
    any other call, it simply creates another, content-identical version,
    instead of rejecting with `409`/no-op - consistent with the
    append-only versioning model, no additional special rule needed."""
    await _require_object_config(x_dms_principal)
    try:
        source = await repository.get_process_definition(session, process_definition_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    try:
        definition = await repository.create_process_definition(
            session, name=source.name, bpmn_xml=source.bpmn_xml, process_id=source.bpmn_process_id
        )
    except repository.InvalidBpmnError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    return definition


@app.post(
    "/dmn-definitions",
    response_model=DmnDefinitionOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_license_gate("write"))],
)
async def create_dmn_definition(
    dmn_xml: UploadFile = File(...),
    name: str = Form(...),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DmnDefinitionOut:
    """Upload a DMN 1.3 decision table (7.1, P14-S4) - same access/
    versioning pattern as `create_process_definition`."""
    await _require_object_config(x_dms_principal)
    xml_bytes = await dmn_xml.read()
    try:
        xml_text = xml_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail="dmn_xml ist kein gültiges UTF-8") from exc

    try:
        definition = await repository.create_dmn_definition(session, name=name, dmn_xml=xml_text)
    except repository.InvalidDmnError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except repository.DuplicateDecisionIdError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    return definition


@app.get(
    "/dmn-definitions",
    response_model=list[DmnDefinitionOut],
    dependencies=[Depends(_license_gate("read"))],
)
async def list_dmn_definitions(
    name: str | None = None, session: AsyncSession = Depends(get_session)
) -> list[DmnDefinitionOut]:
    """Without `name`: newest version per DMN family. With `name`: complete
    version history of that family, newest first (see
    `repository.list_dmn_definitions`)."""
    return await repository.list_dmn_definitions(session, name=name)


@app.get(
    "/dmn-definitions/{dmn_definition_id}",
    response_model=DmnDefinitionDetailOut,
    dependencies=[Depends(_license_gate("read"))],
)
async def get_dmn_definition(
    dmn_definition_id: int, session: AsyncSession = Depends(get_session)
) -> DmnDefinitionDetailOut:
    try:
        return await repository.get_dmn_definition(session, dmn_definition_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get(
    "/dmn-definitions/{dmn_definition_id}/references",
    response_model=list[ProcessDefinitionOut],
    dependencies=[Depends(_license_gate("read"))],
)
async def list_dmn_references(
    dmn_definition_id: int, session: AsyncSession = Depends(get_session)
) -> list[ProcessDefinitionOut]:
    """P71-S3 (7.1): which (latest-per-family) process definitions
    currently reference this DMN version's `decision_id` - the
    process-designer's cross-reference view (`DmnDefinitionList.tsx`),
    the read-time counterpart to the delete-time "in use" check
    `DELETE /dmn-definitions/{id}` already had since P64-S1."""
    try:
        return await repository.list_dmn_references(session, dmn_definition_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete(
    "/dmn-definitions/{dmn_definition_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(_license_gate("write"))],
)
async def delete_dmn_definition(
    dmn_definition_id: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _require_object_config(x_dms_principal)
    try:
        await repository.delete_dmn_definition(session, dmn_definition_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.DmnDefinitionInUseError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()


@app.post(
    "/business-calendars",
    response_model=BusinessCalendarOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_license_gate("write"))],
)
async def create_business_calendar(
    payload: BusinessCalendarCreate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> BusinessCalendarOut:
    """Regional business calendar for SLA deadline calculation (7.1, P14-S5)
    - gated like process/DMN definitions (`admin.object_config`), but NO
    versioning pattern: `name` remains permanently unique (`409` on
    duplicate), editing runs via `PUT`, not via a repeat `POST`."""
    await _require_object_config(x_dms_principal)
    try:
        calendar = await repository.create_business_calendar(
            session,
            name=payload.name,
            non_working_dates=payload.non_working_dates,
            is_default=payload.is_default,
        )
    except repository.DuplicateBusinessCalendarNameError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except repository.InvalidBusinessCalendarError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    return calendar


@app.get(
    "/business-calendars",
    response_model=list[BusinessCalendarOut],
    dependencies=[Depends(_license_gate("read"))],
)
async def list_business_calendars(
    session: AsyncSession = Depends(get_session),
) -> list[BusinessCalendarOut]:
    return await repository.list_business_calendars(session)


@app.get(
    "/business-calendars/{business_calendar_id}",
    response_model=BusinessCalendarOut,
    dependencies=[Depends(_license_gate("read"))],
)
async def get_business_calendar(
    business_calendar_id: int, session: AsyncSession = Depends(get_session)
) -> BusinessCalendarOut:
    try:
        return await repository.get_business_calendar(session, business_calendar_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.put(
    "/business-calendars/{business_calendar_id}",
    response_model=BusinessCalendarOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def update_business_calendar(
    business_calendar_id: int,
    payload: BusinessCalendarUpdate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> BusinessCalendarOut:
    await _require_object_config(x_dms_principal)
    try:
        calendar = await repository.update_business_calendar(
            session,
            business_calendar_id,
            name=payload.name,
            non_working_dates=payload.non_working_dates,
            is_default=payload.is_default,
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.DuplicateBusinessCalendarNameError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except repository.InvalidBusinessCalendarError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    return calendar


@app.delete(
    "/business-calendars/{business_calendar_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(_license_gate("write"))],
)
async def delete_business_calendar(
    business_calendar_id: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _require_object_config(x_dms_principal)
    try:
        await repository.delete_business_calendar(session, business_calendar_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()


@app.post(
    "/process-definitions/{process_definition_id}/instances",
    response_model=ProcessInstanceOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_license_gate("write"))],
)
async def start_instance(
    process_definition_id: int,
    payload: ProcessInstanceCreate,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> ProcessInstanceOut:
    actor_created_by = identity.actor
    await _reject_during_maintenance(x_dms_maintenance_active)
    await _require_workflow_permission(x_dms_principal, access_type="write")
    # P68-S1 (correction of P66-S2, incidental discovery during this
    # session's own first full, unfiltered regression run): P66-S2 added a
    # hard validation here, rejecting a `business_key` that doesn't resolve
    # against case-service/document-service with `422`. This broke
    # case-service's own, real, load-bearing case-creation flow -
    # case-service generates `case_id` and passes it as `business_key`
    # BEFORE the `Case` row exists (the row is created only after this call
    # returns, so its own status can reflect a synchronously-completed
    # instance, see `case_service.main.create_case`), so the validation
    # always rejected it. Reordering case-service to commit the row first
    # (done in this same session) fixes this for real deployments, but a
    # second, independent problem remains for the test environment
    # specifically: case-service's own test suite runs in-process (no real,
    # network-reachable case-service to resolve against), so the validation
    # would still reject every real case-creation test - a genuine,
    # unavoidable structural conflict between "validate against a live
    # peer" and "this peer's own tests run in-process". Removed rather than
    # chasing a larger test-infrastructure rework: the validation's own
    # value (catching an accidental typo/garbage `business_key` early) was
    # a data-quality nicety, not a security or correctness requirement -
    # `business_key` remains, as it always has, a genuinely opaque
    # cross-service reference with no FK enforcement (see `models.py`).
    # `_resolve_business_key_scope` itself is unchanged and still used for
    # its original, P32-S2 purpose (delegation scope resolution at task-
    # completion time, by which point the referenced case/document
    # genuinely does exist).
    initial_data = dict(payload.initial_data)
    route = await _validated_route(initial_data.pop("dms_route", None))
    try:
        instance = await repository.start_instance(
            session,
            process_definition_id,
            created_by=actor_created_by,
            business_key=payload.business_key,
            initial_data=initial_data,
            instance_id=payload.instance_id,
            route=route,
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (repository.InvalidBpmnError, repository.InvalidRouteError) as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        # An automatic step (e.g. `connector_call`, P12-S2) can fail AFTER
        # `repository.start_instance()` has already flushed the instance
        # with its current (possibly `ERROR`) intermediate state (see its
        # `try`/`finally`) - without this commit here, `get_session()`'s
        # context manager would roll back the flush when closing the
        # session (`AsyncSession.close()` without a prior `commit()`), and
        # `POST /instances/{id}/retry` would find no instance at all.
        await session.commit()
        raise
    await session.commit()
    await publish_event(
        "workflow.instance.started",
        subject=instance.id,
        payload={"process_definition_id": process_definition_id, "created_by": actor_created_by},
        actor=actor_created_by,
    )
    if instance.status == "completed":
        await publish_event(
            "workflow.instance.completed",
            subject=instance.id,
            payload={"business_key": instance.business_key},
            actor=actor_created_by,
        )
    await _dispatch_pending_federation_tasks(session, instance.id)
    await session.commit()
    return instance


@app.get(
    "/instances/{instance_id}",
    response_model=ProcessInstanceOut,
    dependencies=[Depends(_license_gate("read"))],
)
async def get_instance(
    instance_id: str, session: AsyncSession = Depends(get_session)
) -> ProcessInstanceOut:
    try:
        return await repository.get_instance(session, instance_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get(
    "/instances",
    response_model=list[ProcessInstanceOut],
    dependencies=[Depends(_license_gate("read"))],
)
async def list_instances(
    process_definition_id: int | None = None,
    status: str | None = None,
    business_key: str | None = None,
    limit: int = 100,
    offset: int = 0,
    session: AsyncSession = Depends(get_session),
) -> list[ProcessInstanceOut]:
    """`limit`/`offset` since P62-S1 (previously fully unbounded)."""
    return await repository.list_instances(
        session,
        process_definition_id=process_definition_id,
        status=status,
        business_key=business_key,
        limit=limit,
        offset=offset,
    )


@app.get(
    "/tasks",
    response_model=list[ReadyTaskWithInstanceOut],
    dependencies=[Depends(_license_gate("read"))],
)
async def list_ready_tasks(
    limit: int = 100,
    offset: int = 0,
    eligible: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[ReadyTaskWithInstanceOut]:
    """Cross-instance task list (8, P14-S2 reviewer/approval UI) - until now
    there was only `GET /instances/{id}/tasks` (requires an already-known
    instance ID). Iterates all `running` instances (same pattern as the SLA
    poll loop, `_sla_poll_loop`) and collects their ready Manual/Signature
    tasks. `federated`/`federated_return` tasks are filtered out - those
    are completed exclusively automatically via the Federation Hub
    (`_reject_manual_federated_completion`), a human could never
    successfully complete them via this list anyway. No additional role
    gate beyond the license check, same as for instance start/task
    completion itself.

    Since P95-S1b it reads the ready-task index (`models.ReadyTask`) instead
    of deserializing every running instance: one query per page, `limit`/
    `offset` in SQL, claims joined, circulation routes fetched once for the
    page. Since P95-S1f `eligible=me` is answered in SQL as well: the index
    carries who is responsible for each unclaimed task (route step or lane
    binding), matched against the caller, their groups and roles - the cost
    no longer grows with tasks assigned to others."""
    if eligible is not None and eligible != "me":
        raise HTTPException(status_code=422, detail="eligible kennt nur den Wert 'me'")
    if eligible == "me" and not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    limit = max(0, min(limit, 1000))
    offset = max(0, offset)
    binding_cache: dict = {}
    caller_memberships = await _memberships(x_dms_principal) if x_dms_principal else None
    eligible_for = None
    deputies: dict[str, dict] = {}
    if eligible == "me":
        # Deputies (P109-S3, ADR 0293): the tasks of whoever they stand in for
        # are theirs too - the person's own, their groups' and roles'.
        try:
            delegators = await app.state.permission_client.delegators_of(x_dms_principal)
        except httpx.HTTPError:
            delegators = []
        for delegator in delegators:
            deputies[delegator] = await _memberships(delegator)
        groups = {g["name"] for g in caller_memberships["groups"]}
        roles = set(caller_memberships["roles"])
        for memberships in deputies.values():
            groups |= {g["name"] for g in memberships["groups"]}
            roles |= set(memberships["roles"])
        eligible_for = (x_dms_principal, groups, roles, set(deputies))
    rows = await repository.list_indexed_ready_tasks(
        session,
        exclude_task_types=_FEDERATED_TASK_TYPES,
        eligible_for=eligible_for,
        limit=limit,
        offset=offset,
    )
    return await _task_list_entries(
        session, rows, caller_memberships, x_dms_principal, binding_cache, deputies
    )


async def _task_list_entries(
    session: AsyncSession,
    rows: list[repository.IndexedTask],
    caller_memberships: dict | None,
    principal_id: str,
    binding_cache: dict,
    deputies: dict[str, dict] | None = None,
) -> list[ReadyTaskWithInstanceOut]:
    routes = await repository.current_steps(
        session,
        sorted({row.instance.id for row in rows if _is_circulation_task(row.task)}),
    )
    entries = []
    for row in rows:
        task, instance, claim = row.task, row.instance, row.claim
        binding = await _lane_binding_for(session, instance, task.lane, binding_cache)
        step = (
            _step_info_from_route(routes.get(instance.id, []))
            if _is_circulation_task(task)
            else None
        )
        responsible = _step_binding(step) if step else binding
        may_work = None
        deputy_for = None
        if caller_memberships is not None:
            # "Meine Aufgaben" (P93-S1, ADR 0249): claimed by me, or
            # unclaimed and in an unbound lane or one of mine - for a
            # circulation step (P93-S3): assigned to me or my group.
            if claim is not None:
                may_work = claim.principal_id == principal_id
            elif step is not None:
                # Any open step of the current position (P109-S2).
                may_work = any(
                    _matches_binding(caller_memberships, b, principal_id)
                    for b in _open_step_bindings(step)
                )
            else:
                may_work = responsible is None or _matches_binding(
                    caller_memberships, responsible, principal_id
                )
            if not may_work and claim is None:
                # Standing in for someone (P109-S3).
                wanted = (
                    _open_step_bindings(step) if step else ([responsible] if responsible else [])
                )
                deputy_for = next(
                    (
                        delegator
                        for delegator, memberships in (deputies or {}).items()
                        if any(_matches_binding(memberships, b, delegator) for b in wanted)
                    ),
                    None,
                )
                may_work = deputy_for is not None
        entries.append(
            ReadyTaskWithInstanceOut(
                id=task.id,
                name=task.name,
                lane=task.lane,
                data=task.data,
                extensions=task.extensions,
                claimed_by=claim.principal_id if claim else None,
                grant_kind=claim.grant_kind if claim else None,
                lane_binding=binding,
                eligible=may_work,
                circulation_step=step,
                instance_id=instance.id,
                process_definition_id=instance.process_definition_id,
                business_key=instance.business_key,
                created_by=instance.created_by,
                deputy_for=deputy_for,
            )
        )
    return entries


@app.get(
    "/instances/{instance_id}/tasks",
    response_model=list[ReadyTaskOut],
    dependencies=[Depends(_license_gate("read"))],
)
async def get_ready_tasks(
    instance_id: str, session: AsyncSession = Depends(get_session)
) -> list[ReadyTaskOut]:
    try:
        tasks = await repository.get_ready_tasks(session, instance_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    claims_by_task_id = {
        claim.task_id: claim
        for claim in await repository.get_task_claims_for_instance(session, instance_id)
    }
    step = await _circulation_step_info(session, instance_id) if tasks else None
    return [
        ReadyTaskOut(
            id=t.id,
            name=t.name,
            lane=t.lane,
            data=t.data,
            extensions=t.extensions,
            claimed_by=claims_by_task_id[t.id].principal_id if t.id in claims_by_task_id else None,
            grant_kind=claims_by_task_id[t.id].grant_kind if t.id in claims_by_task_id else None,
            circulation_step=step if _is_circulation_task(t) else None,
        )
        for t in tasks
    ]


async def _require_valid_signature_if_needed(
    session: AsyncSession, instance_id: str, task_id: str, payload: TaskCompleteRequest
) -> None:
    """Signature Task (3.10, P6-S7): a task marked as `taskType=signature`
    (see `spiff_adapter.py`'s Camunda extensions) requires a real signature
    created at the Signature Service instead of an arbitrary completion -
    `document_id` comes from the generic task process data (`data`, no own
    schema field, since workflow-service has no document concept),
    `requiredLevel` from the BPMN extensions (default `ses` if not set)."""
    tasks = await repository.get_ready_tasks(session, instance_id)
    task = next((t for t in tasks if t.id == task_id), None)
    if task is None or task.extensions.get("taskType") != "signature":
        return

    if not payload.signature_id:
        raise HTTPException(
            status_code=400, detail="Signature Task verlangt eine signature_id im Request-Body"
        )
    signature = await app.state.signature_client.get_signature(payload.signature_id)
    if signature is None:
        raise HTTPException(
            status_code=400, detail=f"signature_id {payload.signature_id!r} unbekannt"
        )

    expected_document_id = task.data.get("document_id")
    if not expected_document_id:
        raise HTTPException(
            status_code=400,
            detail="Signature Task ohne document_id in den Prozessdaten - nicht signierbar",
        )
    if signature["document_id"] != expected_document_id:
        raise HTTPException(
            status_code=400,
            detail=(
                f"signature_id {payload.signature_id!r} gehört zu Dokument "
                f"{signature['document_id']!r}, erwartet wurde {expected_document_id!r}"
            ),
        )

    required_level = task.extensions.get("requiredLevel", "ses")
    if _SIGNATURE_LEVEL_RANK[signature["level"]] < _SIGNATURE_LEVEL_RANK[required_level]:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Signature Task verlangt mindestens Niveau {required_level!r}, "
                f"signature_id {payload.signature_id!r} hat Niveau {signature['level']!r}"
            ),
        )


async def _reject_manual_federated_completion(
    session: AsyncSession, instance_id: str, task_id: str
) -> None:
    """A `federated`/`federated_return` task (7.4, P6-S9) is completed
    exclusively automatically via the Federation Hub (see
    `_dispatch_pending_federation_tasks`) - a direct `.../complete` call
    (accidental or by a human) is rejected, otherwise a handover result
    could never be delivered again because the task is already finished
    locally."""
    tasks = await repository.get_ready_tasks(session, instance_id)
    task = next((t for t in tasks if t.id == task_id), None)
    if task is not None and task.extensions.get("taskType") in _FEDERATED_TASK_TYPES:
        raise HTTPException(
            status_code=409,
            detail="Dieser Task wird automatisch über den Federation Hub abgeschlossen",
        )


async def _resolve_business_key_scope(
    business_key: str | None, x_dms_principal: str
) -> tuple[int | None, str | None, str | None]:
    """Activates delegation's previously-dead `scope_object_type_ids`/
    `scope_folder_resource_ids`/`scope_case_resource_ids` (P32-S2, ADR
    0048's own anticipated "additional resolution step"; the third
    dimension since Post-Roadmap Phase 39 Session 4, ADR 0154) -
    `business_key` is a genuinely opaque cross-service reference (no FK
    enforcement), so this tries `case-service` first (the real, exercised
    path: every circulation-folder process sets `business_key=case_id`,
    see `case_service.workflow_client`) and falls back to `document-service`
    (the office-addin/libreoffice-addin "start workflow from this document"
    feature sets `business_key=documentId`, live since those features
    shipped - an earlier version of this docstring claimed no real process
    sets a document business_key yet; false, corrected in P66-S2, which
    also made `POST /instances` reuse this same resolution to reject an
    unresolvable `business_key` outright rather than silently accepting
    it). Returns `(None, None, None)` if `business_key` is unset or resolves
    against neither service - callers then fall back to the existing
    fail-closed scope semantics (`_delegation_scope_matches`), exactly as if
    the dimension had never been supplied. When `business_key` resolves to a
    case, its own id IS its `resource_id` (ADR 0144: cases are real
    `ResourceNode`s keyed by their own id) - no extra field needed from
    case-service's response."""
    if not business_key:
        return None, None, None
    case = await app.state.case_client.get_case(business_key, x_dms_principal=x_dms_principal)
    if case is not None:
        return case.get("object_type_id"), None, business_key
    document = await app.state.document_client.get_document(business_key)
    if document is not None:
        return document.get("object_type_id"), document.get("folder_id"), None
    return None, None, None


async def _require_delegation_if_on_behalf_of(
    session: AsyncSession, instance_id: str, payload: TaskCompleteRequest, x_dms_principal: str
) -> None:
    """Deputizing during absence (4.4a, P14-S11) - ``completed_by`` is the
    acting identity since P85-S3 (ADR 0240; before, an unvalidated free-text
    field), and a completion "on behalf of"
    requires a REAL delegation checked against the Permission Service: the
    calling identity for this comes from the gateway-injected
    ``X-DMS-Principal`` header, NOT from the freely choosable
    `completed_by` - otherwise any caller could claim an arbitrary
    delegation simply by writing a different name into the free-text
    field."""
    if not payload.on_behalf_of_principal_id:
        return
    if not x_dms_principal:
        raise HTTPException(
            status_code=401,
            detail=(
                "Fehlender X-DMS-Principal-Header für einen Abschluss "
                "im Auftrag einer anderen Person"
            ),
        )
    instance = await repository.get_instance(session, instance_id)
    object_type_id, folder_resource_id, case_resource_id = await _resolve_business_key_scope(
        instance.business_key, x_dms_principal
    )
    allowed = await app.state.permission_client.check_delegation(
        deputy_principal_id=x_dms_principal,
        delegator_principal_id=payload.on_behalf_of_principal_id,
        process_definition_id=instance.process_definition_id,
        object_type_id=object_type_id,
        folder_resource_id=folder_resource_id,
        case_resource_id=case_resource_id,
    )
    if not allowed:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Keine aktive Delegation von {payload.on_behalf_of_principal_id!r} an "
                f"{x_dms_principal!r} für diesen Prozess"
            ),
        )


async def _require_claim_authorization_if_claimed(
    session: AsyncSession,
    instance_id: str,
    task_id: str,
    payload: TaskCompleteRequest,
    x_dms_principal: str,
) -> None:
    """Real per-assignee completion authorization (Post-Roadmap Phase 73
    Session 1, ADR 0211) - previously `complete_task` only checked the
    coarse `workflow.write` permission (granted to "everyone" by default),
    so ANY caller with that permission could complete ANY task, claimed by
    someone else or not - unlike `reassign_task`/`create_task_org_hierarchy_grant`
    (P66-S2/ADR 0195), which already require the caller to be the current
    claimant or their supervisor. This reuses that exact precedent. An
    UNCLAIMED task stays fully permissive (claiming remains optional/
    informational, not a completion prerequisite, per `TaskClaim`'s own
    docstring) - only a CLAIMED task now enforces who may complete it. When
    completing on behalf of another principal (`on_behalf_of_principal_id`,
    already validated above by `_require_delegation_if_on_behalf_of`), the
    represented principal - not the deputy caller - is who must match the
    claim or its supervisor chain, so a legitimate deputy can complete work
    claimed by the person they're standing in for.

    **Since Post-Roadmap Phase 74 Session 2** (ADR 0190/ADR 0211's own
    named, deliberately-deferred-until-now gap): an activated superuser
    bypasses this check too, same as `reassign_task`'s identical gate -
    checked against the raw caller (`x_dms_principal`), not the "on behalf
    of" `effective_principal`, since the bypass is about who is actually
    authenticated, not who they're representing."""
    claim = await repository.get_task_claim(session, instance_id, task_id)
    if claim is None:
        return
    if await _is_active_superuser(x_dms_principal):
        return
    effective_principal = payload.on_behalf_of_principal_id or x_dms_principal
    if (
        effective_principal != claim.principal_id
        and not await app.state.permission_client.is_supervisor_of(
            effective_principal, of_principal_id=claim.principal_id
        )
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                "Nur der Beanspruchende selbst, dessen Vorgesetzte(r), oder eine "
                "bevollmächtigte Vertretung dürfen diese beanspruchte Aufgabe abschließen"
            ),
        )


# --- Lane eligibility (P93-S1, ADR 0249) ------------------------------------


async def _lane_binding_for(
    session: AsyncSession, instance, lane: str | None, cache: dict | None = None
) -> dict[str, str] | None:
    """The binding of a task's lane, from its instance's definition version
    (an instance stays on the version it started with). None for an unbound
    lane or a model without lanes."""
    if not lane:
        return None
    key = instance.process_definition_id
    if cache is not None and key in cache:
        bindings = cache[key]
    else:
        definition = await repository.get_process_definition(session, key)
        bindings = definition.lane_bindings or {}
        if cache is not None:
            cache[key] = bindings
    return bindings.get(lane)


async def _memberships(principal_id: str, cache: dict | None = None) -> dict:
    if cache is not None and principal_id in cache:
        return cache[principal_id]
    result = await app.state.permission_client.memberships(principal_id)
    if cache is not None:
        cache[principal_id] = result
    return result


def _matches_binding(memberships: dict, binding: dict[str, str], principal_id: str) -> bool:
    if "principal" in binding:
        return binding["principal"] == principal_id
    if "group" in binding:
        return any(g["name"] == binding["group"] for g in memberships["groups"])
    return binding["role"] in memberships["roles"]


def _describe_binding(binding: dict[str, str]) -> str:
    if "principal" in binding:
        return f"Person {binding['principal']!r}"
    return f"Gruppe {binding['group']!r}" if "group" in binding else f"Rolle {binding['role']!r}"


def _is_circulation_task(task) -> bool:
    return task.extensions.get("taskType") == spiff_adapter.CIRCULATION_TASK_TYPE


def _step_binding(step: dict) -> dict[str, str]:
    """Who may work on a circulation step: the person, or the group's members."""
    return {step["assignee_type"]: step["assignee"]}


async def _circulation_step_info(session: AsyncSession, instance_id: str) -> dict | None:
    return _step_info_from_route(await repository.get_route(session, instance_id))


def _step_info_from_route(steps: list) -> dict | None:
    """The current position of a route: its first open step at the top level
    (as before), every open step under `open_steps`, and `position`/`total`
    counted in positions (P109-S2: steps sharing one run in parallel)."""
    live = [s for s in steps if s.status in ("done", "current", "pending")]
    current_steps = [s for s in live if s.status == "current"]
    if not current_steps:
        return None
    current = current_steps[0]
    positions = sorted({s.position for s in live})
    return {
        "id": current.id,
        "kind": current.kind,
        "assignee_type": current.assignee_type,
        "assignee": current.assignee,
        "note": current.note,
        "position": positions.index(current.position) + 1,
        "total": len(positions),
        "open_steps": [
            {
                "id": s.id,
                "kind": s.kind,
                "assignee_type": s.assignee_type,
                "assignee": s.assignee,
                "note": s.note,
            }
            for s in current_steps
        ],
    }


def _open_step_bindings(step_info: dict | None) -> list[dict[str, str]]:
    if step_info is None:
        return []
    return [{s["assignee_type"]: s["assignee"]} for s in step_info.get("open_steps") or [step_info]]


async def _require_lane_eligibility(
    session: AsyncSession,
    instance_id: str,
    task_id: str,
    principal_id: str,
    *,
    who: str = "Sie",
) -> None:
    """A bound lane restricts who may claim, complete or receive its tasks:
    members of the bound group (or org unit), or holders of the bound role.
    Unbound lanes, unknown tasks and unknown instances pass here - the
    callers' own checks answer those."""
    try:
        instance = await repository.get_instance(session, instance_id)
    except repository.NotFoundError:
        return
    tasks = await repository.get_ready_tasks(session, instance_id)
    task = next((t for t in tasks if t.id == task_id), None)
    if task is None:
        return
    if _is_circulation_task(task):
        # Circulation step (P93-S3): the route names who is responsible -
        # since P109-S2 any open step of the current position.
        step = await _circulation_step_info(session, instance_id)
        if step is None:
            return
        memberships = await _memberships(principal_id)
        bindings = _open_step_bindings(step)
        if any(_matches_binding(memberships, b, principal_id) for b in bindings):
            return
        binding = bindings[0]
        raise HTTPException(
            status_code=403,
            detail=(
                f"Dieser Umlaufschritt ist {_describe_binding(binding)} zugewiesen - "
                f"{who} {'sind' if who == 'Sie' else 'ist'} nicht zuständig"
            ),
        )
    binding = await _lane_binding_for(session, instance, task.lane)
    if binding is None:
        return
    if _matches_binding(await _memberships(principal_id), binding, principal_id):
        return
    raise HTTPException(
        status_code=403,
        detail=(
            f"Die Aufgabe gehört zur Lane {task.lane!r} ({_describe_binding(binding)}) - "
            f"{who} gehör{'en' if who == 'Sie' else 't'} nicht dazu"
        ),
    )


async def _revoke_claim_grants(delegation_ids: list[str]) -> None:
    """Best-effort cleanup of org-hierarchy-auto-created delegations
    (Post-Roadmap Phase 31 Session 10) - called when a claim is released
    or its task completes, ending "temporary access ... for the task's
    duration" at the actual end of that duration rather than only at the
    grant's backstop `ends_at`. Deliberately swallows failures: this is
    ancillary cleanup, it must never fail the primary action (claim
    release/task completion) that triggered it - a missed revocation only
    means the backstop `ends_at` is the fallback, not a security hole
    (the grant was never open-ended to begin with)."""
    for delegation_id in delegation_ids:
        try:
            await app.state.permission_client.revoke_org_hierarchy_grant(delegation_id)
        except Exception:
            logger.warning(
                "Widerruf der Zugriffsfreigabe (delegation_id=%s) fehlgeschlagen - "
                "verbleibt bis zum regulären Ablauf aktiv",
                delegation_id,
                exc_info=True,
            )


@app.post(
    "/instances/{instance_id}/tasks/{task_id}/claim",
    response_model=TaskClaimOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def claim_task(
    instance_id: str,
    task_id: str,
    payload: TaskClaimCreate,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> TaskClaimOut:
    """Minimal task-claim mechanism (14.2/8, Post-Roadmap Phase 31 Session
    10, ADR 0121) - the prerequisite for the org-hierarchy access grant
    below, which needs a real assignee to resolve a supervisor/org-unit
    FROM (workflow-service had no assignee concept at all before this, see
    `models.TaskClaim`). Since P85-S3 (ADR 0240) a claim is always made by
    and for the acting identity - `payload.principal_id` is ignored. Handing
    work to someone else is `POST .../reassign`, which checks that the
    caller is the claimant or their supervisor."""
    actor_principal_id = identity.actor
    await _reject_during_maintenance(x_dms_maintenance_active)
    await _require_workflow_permission(x_dms_principal, access_type="write")
    if not await _is_active_superuser(actor_principal_id):
        await _require_lane_eligibility(session, instance_id, task_id, actor_principal_id)
    try:
        claim = await repository.claim_task(session, instance_id, task_id, actor_principal_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.TaskNotReadyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except repository.TaskAlreadyClaimedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    return claim


@app.delete(
    "/instances/{instance_id}/tasks/{task_id}/claim",
    status_code=204,
    dependencies=[Depends(_license_gate("write"))],
)
async def release_task_claim(
    instance_id: str,
    task_id: str,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _reject_during_maintenance(x_dms_maintenance_active)
    await _require_workflow_permission(x_dms_principal, access_type="write")
    try:
        delegation_ids = await repository.release_task_claim(session, instance_id, task_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    await _revoke_claim_grants(delegation_ids)


@app.post(
    "/instances/{instance_id}/tasks/{task_id}/reassign",
    response_model=TaskClaimOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def reassign_task(
    instance_id: str,
    task_id: str,
    payload: TaskReassignRequest,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> TaskClaimOut:
    """Reassignment (14.2/8, Post-Roadmap Phase 35 Session 3, ADR 0145) -
    the feature ADR 0121 explicitly scoped out at the time ("no
    reassignment... not a general task-assignment feature"), motivated by
    `reviewer-ui`'s `TeamTaskList` (P31-S11, ADR 0122): a supervisor seeing
    a report's stuck claim can now move it to someone else instead of only
    being able to look at it. `404` if the task has no existing claim - a
    genuinely unclaimed task is claimed directly via the existing
    `POST .../claim`, not "reassigned" (there is nothing to reassign FROM).

    **Since P66-S2**: previously gated only by `workflow.write`, same as
    `claim_task`/`release_task_claim` - any caller with that broad,
    "everyone"-granted permission could reassign ANY claimed task to
    anyone, not just the motivating "supervisor reassigns a report's stuck
    task" scenario (the docstring here used to claim "no such authorization
    primitive exists anywhere in this project yet" - false, `POST
    .../org-hierarchy-grant` below already resolves the same supervisor
    chain via `permission-service`, ADR 0121). Now additionally requires
    `x_dms_principal` to be either the CURRENT claimant themselves
    (self-service handoff, same spirit as delegation's own self-service
    model) or a supervisor of the current claimant, direct or transitive
    chain (`PermissionServiceClient.is_supervisor_of`, reusing `GET
    /supervisor-chain/{principal_id}`, P31-S9) - `403` otherwise.

    **Since Post-Roadmap Phase 74 Session 2** (ADR 0190/ADR 0195's own
    named, deliberately-deferred-until-now gap): an activated superuser
    bypasses the claimant-or-supervisor check, same as every other
    direct-permission gate this bypass now covers project-wide. The `404`
    on a genuinely unclaimed task is NOT bypassed - that is a structural
    "there is nothing to reassign" check, not an authorization check, and
    stays true regardless of who is calling."""
    await _reject_during_maintenance(x_dms_maintenance_active)
    await _require_workflow_permission(x_dms_principal, access_type="write")
    claim = await repository.get_task_claim(session, instance_id, task_id)
    if claim is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"task_id {task_id!r} bei instance_id {instance_id!r} ist nicht beansprucht - "
                "eine Neuzuweisung setzt einen bestehenden Claim voraus"
            ),
        )
    if (
        claim.principal_id != x_dms_principal
        and not await _is_active_superuser(x_dms_principal)
        and not await app.state.permission_client.is_supervisor_of(
            x_dms_principal, of_principal_id=claim.principal_id
        )
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                "Nur der aktuelle Beanspruchende selbst oder dessen Vorgesetzte(r) dürfen "
                "diese Aufgabe neu zuweisen"
            ),
        )
    # Whoever receives a task in a bound lane must belong to it (P93-S1) -
    # also when a superuser reassigns.
    await _require_lane_eligibility(
        session, instance_id, task_id, payload.new_principal_id, who=payload.new_principal_id
    )
    try:
        new_claim, delegation_ids = await repository.reassign_task_claim(
            session, instance_id, task_id, payload.new_principal_id
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    await _revoke_claim_grants(delegation_ids)
    return new_claim


@app.post(
    "/instances/{instance_id}/tasks/{task_id}/org-hierarchy-grant",
    response_model=OrgHierarchyGrantResultOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def create_task_org_hierarchy_grant(
    instance_id: str,
    task_id: str,
    payload: OrgHierarchyGrantRequest,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> OrgHierarchyGrantResultOut:
    """Dynamic org-hierarchy-based temporary access grant (14.2,
    Post-Roadmap Phase 31 Session 10, ADR 0121) - distinct from and
    additional to the existing self-service delegation mechanism (ADR
    0048): that one is a person explicitly naming ONE deputy for
    themselves; this one is auto-resolved from `permission-service`'s
    org-hierarchy data (`SupervisorAssignment`/`Group`, P31-S9) and can
    grant SEVERAL people at once. Requires an existing claim (`404` if the
    task isn't claimed) - there is no assignee to resolve a supervisor/org
    unit from otherwise. A second grant request on the same claim REPLACES
    the previous one (revokes the old delegations first) rather than
    accumulating."""
    await _reject_during_maintenance(x_dms_maintenance_active)
    await _require_workflow_permission(x_dms_principal, access_type="write")
    try:
        instance = await repository.get_instance(session, instance_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    claim = await repository.get_task_claim(session, instance_id, task_id)
    if claim is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"task_id {task_id!r} bei instance_id {instance_id!r} ist nicht beansprucht - "
                "eine Zugriffsfreigabe setzt einen bestehenden Claim voraus"
            ),
        )
    if payload.grant_kind == "org_unit":
        if payload.org_unit_of is None:
            raise HTTPException(
                status_code=422,
                detail="org_unit_of ist bei grant_kind='org_unit' erforderlich",
            )
        target_principal_id = (
            claim.principal_id if payload.org_unit_of == "assignee" else instance.created_by
        )
    else:
        target_principal_id = claim.principal_id

    await _revoke_claim_grants(list(claim.granted_delegation_ids or []))
    ends_at = datetime.now(UTC) + timedelta(hours=settings.org_hierarchy_grant_max_duration_hours)
    # Post-Roadmap Phase 39 Session 4 (ADR 0154): narrows the grant to the
    # instance's own resolved case (if any), in addition to its process-
    # definition family - same resolution `_require_delegation_if_on_
    # behalf_of` already uses for self-service delegation checks.
    _object_type_id, _folder_resource_id, case_resource_id = await _resolve_business_key_scope(
        instance.business_key, x_dms_principal
    )
    result = await app.state.permission_client.create_org_hierarchy_grant(
        principal_id=target_principal_id,
        grant_kind=payload.grant_kind,
        process_definition_id=instance.process_definition_id,
        ends_at=ends_at,
        case_resource_id=case_resource_id,
    )
    await repository.set_claim_grant(
        session, claim, grant_kind=payload.grant_kind, delegation_ids=result["delegation_ids"]
    )
    await session.commit()
    return OrgHierarchyGrantResultOut(
        grant_kind=payload.grant_kind, deputy_principal_ids=result["deputy_principal_ids"]
    )


@app.post(
    "/instances/{instance_id}/tasks/{task_id}/complete",
    response_model=ProcessInstanceOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def complete_task(
    instance_id: str,
    task_id: str,
    payload: TaskCompleteRequest,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> ProcessInstanceOut:
    actor_completed_by = identity.actor
    await _reject_during_maintenance(x_dms_maintenance_active)
    await _require_workflow_permission(x_dms_principal, access_type="write")
    try:
        await _require_valid_signature_if_needed(session, instance_id, task_id, payload)
        await _reject_manual_federated_completion(session, instance_id, task_id)
        await _require_delegation_if_on_behalf_of(session, instance_id, payload, identity.actor)
        await _require_claim_authorization_if_claimed(
            session, instance_id, task_id, payload, identity.actor
        )
        # Lane binding (P93-S1): under delegation the represented principal
        # must belong to the lane, not the deputy.
        if not await _is_active_superuser(identity.actor):
            await _require_lane_eligibility(
                session,
                instance_id,
                task_id,
                payload.on_behalf_of_principal_id or identity.actor,
                who=(
                    payload.on_behalf_of_principal_id
                    if payload.on_behalf_of_principal_id
                    else "Sie"
                ),
            )
        route_closed: list = []
        instance = await repository.complete_task(
            session,
            instance_id,
            task_id,
            completed_by=actor_completed_by,
            # Who finished the step (P85-S3, ADR 0240): a connector call that
            # follows acts on behalf of this person, see _handle_connector_task.
            data={**payload.data, LAST_COMPLETED_BY_KEY: actor_completed_by},
            # A circulation step records the versions it saw (P109-S2) and
            # how a Schlusszeichnung/Billigung was given (P109-S3).
            versions=await _versions_seen(session, instance_id),
            signing=await _signing_for_task(session, instance_id, task_id, payload, identity.actor),
            route_closed=route_closed,
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.TaskNotReadyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except repository.RouteChangeRefused as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except repository.ConcurrentModificationError as exc:
        # Phase 60 Session 3 (ADR 0185) - unlike the generic `except
        # Exception` below (which deliberately COMMITS a partial
        # intermediate state per P12-S2 resumability), a failed
        # `session.flush()` leaves the transaction unable to commit -
        # must roll back instead.
        await session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception:
        # See `start_instance` - a subsequent automatic step can fail, the
        # already-flushed intermediate state must still be committed
        # (P12-S2 resumability).
        await session.commit()
        raise
    await session.commit()
    await publish_event(
        "workflow.task.completed",
        subject=instance_id,
        payload={"task_id": task_id, "completed_by": actor_completed_by},
        actor=actor_completed_by,
        on_behalf_of=payload.on_behalf_of_principal_id,
    )
    for closed in route_closed:
        # A circulation step closed by a plain completion (P109-S4).
        await _publish_step_closed(closed, actor_completed_by)
    if instance.status == "completed":
        await publish_event(
            "workflow.instance.completed",
            subject=instance_id,
            payload={"business_key": instance.business_key},
            actor=actor_completed_by,
            on_behalf_of=payload.on_behalf_of_principal_id,
        )
    await _dispatch_pending_federation_tasks(session, instance_id)
    await session.commit()
    # Task-claim cleanup (Post-Roadmap Phase 31 Session 10) - "for the
    # task's duration" ends here, at completion, not only at the grant's
    # backstop `ends_at`. Best-effort: a missing claim (never claimed) is
    # the common case, not an error.
    try:
        delegation_ids = await repository.release_task_claim(session, instance_id, task_id)
    except repository.NotFoundError:
        delegation_ids = []
    else:
        await session.commit()
    await _revoke_claim_grants(delegation_ids)
    return instance


# --- Administrative instance operations (P93-S2, ADR 0249 Part A c) -------


async def _require_instance_modify(x_dms_principal: str) -> None:
    """Changing a running instance's course is an administrative act - its
    own capability (seeded role `domain-admin-workflow-instances`), not
    `workflow.write`, which every user holds."""
    allowed = bool(x_dms_principal) and await app.state.permission_client.has_permission(
        x_dms_principal, "workflow.instance_modify"
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Fehlende Berechtigung 'workflow.instance_modify'",
        )


async def _run_instance_operation(
    session: AsyncSession,
    instance_id: str,
    operation: str,
    reason: str,
    actor: str,
    call,
    extra: dict | None = None,
) -> InstanceModificationOut:
    """Shared error mapping, commit, grant cleanup and events for skip /
    send back / migrate."""
    try:
        result: repository.InstanceModification = await call()
    except repository.NotFoundError as exc:
        await session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (repository.InstanceNotRunningError, repository.ConcurrentModificationError) as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (spiff_adapter.InstanceOperationRefused, repository.InvalidBpmnError) as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        # Same resumability rule as `complete_task`: an automatic step that
        # fails after the change leaves a retryable ERROR state worth keeping.
        await session.commit()
        raise
    await session.commit()
    for released in result.released_claims:
        await _revoke_claim_grants(released.delegation_ids)
    instance = result.instance
    await publish_event(
        "workflow.instance.modified",
        subject=instance_id,
        payload={
            "operation": operation,
            "reason": reason,
            "target": result.target_name,
            "business_key": instance.business_key,
            "tasks_before": result.tasks_before,
            "tasks_after": result.tasks_after,
            "affected_claimants": [
                {"principal_id": c.principal_id, "task_id": c.task_id, "task_name": c.task_name}
                for c in result.released_claims
                if c.principal_id != actor
            ],
            **(extra or {}),
        },
        actor=actor,
    )
    if instance.status == "completed":
        await publish_event(
            "workflow.instance.completed",
            subject=instance_id,
            payload={"business_key": instance.business_key},
            actor=actor,
        )
    await _dispatch_pending_federation_tasks(session, instance_id)
    await session.commit()
    return InstanceModificationOut(
        instance=ProcessInstanceOut.model_validate(instance),
        operation=operation,
        target=result.target_name,
        tasks_before=result.tasks_before,
        tasks_after=result.tasks_after,
        released_claims=[c.principal_id for c in result.released_claims],
    )


@app.post(
    "/instances/{instance_id}/terminate",
    response_model=InstanceModificationOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def terminate_instance(
    instance_id: str,
    payload: TerminateInstanceRequest,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> InstanceModificationOut:
    """Ends a running instance administratively (P95-S1c): cancels its
    unfinished tasks, sets the status `terminated`, releases every claim
    (grants revoked, claimants notified). Same capability, reason and
    `workflow.instance.modified` event (operation `terminate`, audited) as
    skip / send back / migrate. Not `workflow.instance.completed`: the
    process did not reach its end, so a case waiting for it stays open."""
    await _reject_during_maintenance(x_dms_maintenance_active)
    await _require_instance_modify(x_dms_principal)
    return await _run_instance_operation(
        session,
        instance_id,
        "terminate",
        payload.reason,
        x_dms_principal,
        lambda: repository.terminate_instance(
            session, instance_id, expected_version=payload.expected_version
        ),
    )


@app.post(
    "/instances/{instance_id}/tasks/{task_id}/skip",
    response_model=InstanceModificationOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def skip_task(
    instance_id: str,
    task_id: str,
    payload: SkipTaskRequest,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> InstanceModificationOut:
    """Completes a ready user task administratively (never a signature task,
    a federated step or one inside a parallel/multi-instance section)."""
    await _reject_during_maintenance(x_dms_maintenance_active)
    await _require_instance_modify(x_dms_principal)
    return await _run_instance_operation(
        session,
        instance_id,
        "skip",
        payload.reason,
        x_dms_principal,
        lambda: repository.skip_task(
            session,
            instance_id,
            task_id,
            actor=x_dms_principal,
            reason=payload.reason,
            expected_version=payload.expected_version,
        ),
        extra={"task_id": task_id},
    )


@app.get(
    "/instances/{instance_id}/completed-tasks",
    response_model=list[CompletedTaskOut],
    dependencies=[Depends(_license_gate("read"))],
)
async def list_completed_tasks(
    instance_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[CompletedTaskOut]:
    """Targets for "send back"."""
    await _require_instance_modify(x_dms_principal)
    try:
        tasks = await repository.completed_tasks(session, instance_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return [CompletedTaskOut(**t.__dict__) for t in tasks]


@app.post(
    "/instances/{instance_id}/send-back",
    response_model=InstanceModificationOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def send_back_instance(
    instance_id: str,
    payload: SendBackRequest,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> InstanceModificationOut:
    """Resets the instance to a completed user task; later steps are undone
    and their claims released."""
    await _reject_during_maintenance(x_dms_maintenance_active)
    await _require_instance_modify(x_dms_principal)
    return await _run_instance_operation(
        session,
        instance_id,
        "send_back",
        payload.reason,
        x_dms_principal,
        lambda: repository.send_back(
            session,
            instance_id,
            payload.target_task_id,
            expected_version=payload.expected_version,
        ),
        extra={"target_task_id": payload.target_task_id},
    )


@app.post(
    "/instances/{instance_id}/migration-preview",
    response_model=MigrationReportOut,
    dependencies=[Depends(_license_gate("read"))],
)
async def preview_migration(
    instance_id: str,
    payload: MigrationPreviewRequest,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> MigrationReportOut:
    """Dry run of a migration: what is removed/added/changed and whether
    every active task finds its counterpart. Changes nothing."""
    await _require_instance_modify(x_dms_principal)
    try:
        report = await repository.migration_preview(
            session, instance_id, payload.target_definition_id
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.InstanceNotRunningError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (spiff_adapter.InstanceOperationRefused, repository.InvalidBpmnError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return MigrationReportOut(**report.__dict__)


@app.post(
    "/instances/{instance_id}/migrate",
    response_model=InstanceModificationOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def migrate_instance(
    instance_id: str,
    payload: MigrateRequest,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> InstanceModificationOut:
    """Moves the instance to a newer version of its process; the dry run is
    repeated on the live state and must pass."""
    await _reject_during_maintenance(x_dms_maintenance_active)
    await _require_instance_modify(x_dms_principal)
    return await _run_instance_operation(
        session,
        instance_id,
        "migrate",
        payload.reason,
        x_dms_principal,
        lambda: repository.migrate_instance(
            session,
            instance_id,
            payload.target_definition_id,
            expected_version=payload.expected_version,
        ),
        extra={"target_definition_id": payload.target_definition_id},
    )


# --- Circulation routes (P93-S3, ADR 0249 Part A b) ------------------------


async def _validated_route(raw) -> list[dict] | None:
    """`initial_data["dms_route"]` checked and normalised; groups must exist
    (by name, like lane bindings)."""
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise HTTPException(status_code=422, detail="dms_route muss eine Liste sein")
    try:
        route = [repository.validate_route_entry(entry) for entry in raw]
    except repository.InvalidRouteError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    for entry in route:
        await _require_known_assignee(entry)
    return route


async def _require_known_assignee(entry: dict) -> None:
    if entry["assignee_type"] != "group":
        return
    if not await app.state.permission_client.binding_exists({"group": entry["assignee"]}):
        raise HTTPException(status_code=422, detail=f"Gruppe {entry['assignee']!r} gibt es nicht")


async def _may_edit_route(instance, principal_id: str) -> bool:
    """The initiator, holders of `case.write` on the case (the instance's
    business key), the initiator's supervisors, and an active superuser."""
    if not principal_id:
        return False
    if principal_id == instance.created_by:
        return True
    if await _is_active_superuser(principal_id):
        return True
    if instance.business_key:
        try:
            if await app.state.permission_client.check(
                principal_id=principal_id,
                resource_id=instance.business_key,
                permission="case.write",
                access_type="write",
            ):
                return True
        except Exception:
            logger.warning("route_case_permission_check_failed", exc_info=True)
    try:
        return await app.state.permission_client.is_supervisor_of(
            principal_id, of_principal_id=instance.created_by
        )
    except Exception:
        logger.warning("route_supervisor_check_failed", exc_info=True)
        return False


async def _route_principals(entry_steps) -> list[str]:
    """Everyone a newly inserted step reaches: the person, or the group's
    members (at most 200, like lane escalation)."""
    principals: list[str] = []
    for step in entry_steps:
        if step.assignee_type == "principal":
            principals.append(step.assignee)
            continue
        try:
            principals.extend(
                await app.state.permission_client.lane_members({"group": step.assignee})
            )
        except Exception:
            logger.warning("route_group_members_failed", exc_info=True)
    return list(dict.fromkeys(principals))


@app.get(
    "/instances/{instance_id}/route",
    response_model=RouteOut,
    dependencies=[Depends(_license_gate("read"))],
)
async def get_route(
    instance_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> RouteOut:
    """The circulation route with its history; `404` if the instance isn't a
    circulation. `can_edit` tells the caller whether they may change it."""
    try:
        instance = await repository.get_instance(session, instance_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    steps = await repository.get_route(session, instance_id)
    if not steps:
        raise HTTPException(status_code=404, detail="Diese Instanz ist kein Umlauf")
    return RouteOut(
        instance_id=instance.id,
        instance_status=instance.status,
        workflow_version=instance.workflow_version,
        created_by=instance.created_by,
        can_edit=instance.status == "running" and await _may_edit_route(instance, x_dms_principal),
        steps=[RouteStepOut.model_validate(step) for step in steps],
        closable=await _closable_steps(instance, steps, x_dms_principal),
    )


async def _closable_steps(instance, steps, principal: str) -> list[RouteClosableOut]:
    """The open steps `principal` may close (P109-S4): their own and their
    groups', then those of whoever they stand in for (an active self-service
    delegation, P109-S3). Best effort - without permission-service the list
    stays empty and closing still checks for itself."""
    current = [s for s in steps if s.status == "current"]
    if instance.status != "running" or not current or not principal:
        return []
    closable: list[RouteClosableOut] = []
    try:
        own = await _memberships(principal)
        for step in current:
            if _matches_binding(own, {step.assignee_type: step.assignee}, principal):
                closable.append(RouteClosableOut(step_id=step.id))
        rest = [s for s in current if s.id not in {c.step_id for c in closable}]
        if rest:
            for delegator in await app.state.permission_client.delegators_of(principal):
                theirs = await _memberships(delegator)
                for step in list(rest):
                    if _matches_binding(theirs, {step.assignee_type: step.assignee}, delegator):
                        closable.append(RouteClosableOut(step_id=step.id, on_behalf_of=delegator))
                        rest.remove(step)
    except Exception:
        logger.warning("route_closable_failed", exc_info=True)
    return closable


async def _run_route_change(
    session: AsyncSession,
    instance_id: str,
    operation: str,
    reason: str,
    actor: str,
    x_dms_maintenance_active: str,
    call,
) -> RouteOut:
    """Shared gate, error mapping, grant cleanup and events for route edits."""
    await _reject_during_maintenance(x_dms_maintenance_active)
    if not actor:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    try:
        instance = await repository.get_instance(session, instance_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not await _may_edit_route(instance, actor):
        raise HTTPException(
            status_code=403,
            detail=(
                "Den Laufweg ändern dürfen die Person, die den Umlauf gestartet hat, ihre "
                "Vorgesetzten und wer die Umlaufmappe bearbeiten darf"
            ),
        )
    try:
        change: repository.RouteChange = await call()
    except repository.NotFoundError as exc:
        await session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (repository.InstanceNotRunningError, repository.ConcurrentModificationError) as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (repository.RouteChangeRefused, repository.InvalidRouteError) as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    for released in change.released_claims:
        await _revoke_claim_grants(released.delegation_ids)
    instance = change.instance
    await publish_event(
        "workflow.instance.modified",
        subject=instance_id,
        payload={
            "operation": operation,
            "reason": reason,
            "target": change.description,
            "business_key": instance.business_key,
            "affected_claimants": [
                {"principal_id": c.principal_id, "task_id": c.task_id, "task_name": c.task_name}
                for c in change.released_claims
                if c.principal_id != actor
            ],
            # Newly inserted assignees are told they are on the route now.
            "inserted_steps": [
                {
                    "kind": step.kind,
                    "assignee_type": step.assignee_type,
                    "assignee": step.assignee,
                    "note": step.note,
                    "current": step.status == "current",
                }
                for step in change.inserted
            ],
            "notify_principals": [
                p for p in await _route_principals(change.inserted) if p != actor
            ],
        },
        actor=actor,
    )
    return await get_route(instance_id, actor, session)


@app.post(
    "/instances/{instance_id}/route/steps",
    response_model=RouteOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def add_route_step(
    instance_id: str,
    payload: RouteAddRequest,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> RouteOut:
    """Adds a future step (e.g. another co-signer); `index` 0 is right after
    the current step."""
    entry = payload.step.model_dump()
    await _require_known_assignee(entry)
    return await _run_route_change(
        session,
        instance_id,
        "route_add",
        payload.reason,
        x_dms_principal,
        x_dms_maintenance_active,
        lambda: repository.add_route_step(
            session,
            instance_id,
            entry,
            index=payload.index,
            actor=x_dms_principal,
            expected_version=payload.expected_version,
            parallel=payload.parallel,
            with_current=payload.with_current,
        ),
    )


@app.post(
    "/instances/{instance_id}/route/steps/{step_id}/remove",
    response_model=RouteOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def remove_route_step(
    instance_id: str,
    step_id: str,
    payload: RouteRemoveRequest,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> RouteOut:
    """Strikes a future step; it stays in the history as removed."""
    return await _run_route_change(
        session,
        instance_id,
        "route_remove",
        payload.reason,
        x_dms_principal,
        x_dms_maintenance_active,
        lambda: repository.remove_route_step(
            session,
            instance_id,
            step_id,
            actor=x_dms_principal,
            reason=payload.reason,
            expected_version=payload.expected_version,
        ),
    )


@app.put(
    "/instances/{instance_id}/route/order",
    response_model=RouteOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def reorder_route(
    instance_id: str,
    payload: RouteReorderRequest,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> RouteOut:
    """New order of the future steps."""
    return await _run_route_change(
        session,
        instance_id,
        "route_reorder",
        payload.reason,
        x_dms_principal,
        x_dms_maintenance_active,
        lambda: repository.reorder_route(
            session,
            instance_id,
            payload.step_ids,
            expected_version=payload.expected_version,
            groups=payload.groups,
        ),
    )


@app.post(
    "/instances/{instance_id}/route/recall",
    response_model=RouteOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def recall_route_step(
    instance_id: str,
    payload: RouteRecallRequest,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> RouteOut:
    """Takes the current step back and redirects it - e.g. back to the
    author. The future steps follow unchanged."""
    entry = payload.redirect.model_dump()
    await _require_known_assignee(entry)
    return await _run_route_change(
        session,
        instance_id,
        "route_recall",
        payload.reason,
        x_dms_principal,
        x_dms_maintenance_active,
        lambda: repository.recall_route_step(
            session,
            instance_id,
            entry,
            actor=x_dms_principal,
            reason=payload.reason,
            expected_version=payload.expected_version,
            step_id=payload.step_id,
        ),
    )


async def _versions_seen(session: AsyncSession, instance_id: str) -> list[dict]:
    """The version of every document of the circulation folder now (P109-S2,
    ADR 0293): its process carries the case id as business key. Empty for a
    route without a case or when the case can't be read - never a reason to
    refuse closing a step."""
    try:
        instance = await repository.get_instance(session, instance_id)
    except repository.NotFoundError:
        return []
    if not instance.business_key or not await repository.get_route(session, instance_id):
        return []
    try:
        document_ids = await app.state.case_client.document_ids(instance.business_key)
        if not document_ids:
            return []
        versions = await app.state.document_client.current_versions(document_ids)
    except httpx.HTTPError:
        logger.warning("versions_seen_unreadable", exc_info=True)
        return []
    return [
        {"document_id": doc_id, "version_number": versions.get(doc_id, 0)}
        for doc_id in document_ids
    ]


# Signing authority (P109-S3, ADR 0293 Decision 2): the kinds and outcomes
# the rule table governs.
_SIGNING_KINDS = {"schlusszeichnen": "schlusszeichnen", "zeichnen": "schlusszeichnen",
                  "billigen": "billigen"}  # fmt: skip
_SIGNED_OUTCOMES = {"gezeichnet", "gebilligt"}


async def _document_types(instance) -> list[int | None]:
    """The object types of the circulation folder's documents; `[None]` when
    it has none (then only the rules for every type count)."""
    if not instance.business_key:
        return [None]
    try:
        document_ids = await app.state.case_client.document_ids(instance.business_key) or []
        types = []
        for document_id in document_ids:
            document = await app.state.document_client.get_document(document_id)
            types.append((document or {}).get("object_type_id"))
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=503, detail="Dokumenttypen der Umlaufmappe nicht lesbar"
        ) from exc
    return list(dict.fromkeys(types)) or [None]


def _describe_types(types: list) -> str:
    return ", ".join("ohne Typ" if t is None else f"Typ {t}" for t in types)


async def _signing_for(
    session: AsyncSession,
    instance_id: str,
    kind: str,
    outcome: str | None,
    actor: str,
    on_behalf_of: str | None,
) -> dict | None:
    """How a Schlusszeichnung or Billigung is given, or `403` when it may
    not be (P109-S3):
    - on behalf of someone: that person must be authorised - „i.V." (also
      where no rule applies: standing in is recorded either way);
    - else the actor by a rule - „i.A."; failing that, whoever the actor
      stands in for (an active delegation covering this circulation) -
      „i.V." for them.
    Other kinds, a refusal outcome, and documents no rule restricts: no
    check, nothing recorded."""
    signing_kind = _SIGNING_KINDS.get(kind)
    effective = outcome or repository.KIND_OUTCOMES.get(kind, ("",))[0]
    if signing_kind is None or effective not in _SIGNED_OUTCOMES:
        return None
    instance = await repository.get_instance(session, instance_id)
    types = await _document_types(instance)
    check = app.state.permission_client.signing_check
    try:
        if on_behalf_of:
            result = await check(on_behalf_of, signing_kind, types)
            if result["allowed"]:
                # Standing in is „i.V." whether or not a rule applies.
                return {"basis": "i.V.", "acting_for": on_behalf_of}
            raise HTTPException(
                status_code=403,
                detail=(
                    f"{on_behalf_of} hat keine Zeichnungsbefugnis für "
                    f"{_describe_types(result['missing'])}"
                ),
            )
        own = await check(actor, signing_kind, types)
        if not own["restricted"]:
            return None
        if own["allowed"]:
            return {"basis": "i.A.", "acting_for": None}
        object_type_id, folder_resource_id, case_resource_id = await _resolve_business_key_scope(
            instance.business_key, actor
        )
        for delegator in await app.state.permission_client.delegators_of(actor):
            covered = await app.state.permission_client.check_delegation(
                deputy_principal_id=actor,
                delegator_principal_id=delegator,
                process_definition_id=instance.process_definition_id,
                object_type_id=object_type_id,
                folder_resource_id=folder_resource_id,
                case_resource_id=case_resource_id,
            )
            if covered and (await check(delegator, signing_kind, types))["allowed"]:
                return {"basis": "i.V.", "acting_for": delegator}
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=503, detail="Zeichnungsbefugnis nicht prüfbar - bitte erneut versuchen"
        ) from exc
    word = "Schlusszeichnung" if signing_kind == "schlusszeichnen" else "Billigung"
    reserved = " (Zeichnungsvorbehalt)" if own["reserved"] else ""
    raise HTTPException(
        status_code=403,
        detail=(
            f"Keine Befugnis zur {word} für {_describe_types(own['missing'])}{reserved} - "
            "weder nach den Zeichnungsregeln noch in Vertretung"
        ),
    )


async def _signing_for_task(
    session: AsyncSession, instance_id: str, task_id: str, payload, actor: str
) -> dict | None:
    """The same check for a plain completion of a circulation task (one open
    step, its outcome in `data.dms_outcome`)."""
    steps = await repository.get_route(session, instance_id)
    open_steps = [s for s in steps if s.status == "current"]
    if len(open_steps) != 1:
        return None
    tasks = await repository.get_ready_tasks(session, instance_id)
    task = next((t for t in tasks if t.id == task_id), None)
    if task is None or not _is_circulation_task(task):
        return None
    return await _signing_for(
        session,
        instance_id,
        open_steps[0].kind,
        payload.data.get("dms_outcome"),
        actor,
        payload.on_behalf_of_principal_id,
    )


@app.post(
    "/instances/{instance_id}/route/reserve",
    response_model=RouteOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def reserve_final_signature(
    instance_id: str,
    payload: RouteReserveRequest,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> RouteOut:
    """Zeichnungsvorbehalt (P109-S3, ADR 0293 Decision 2): a supervisor of the
    initiator takes the Schlusszeichnung of a running circulation. Their own
    signing authority is checked when they sign."""
    await _reject_during_maintenance(x_dms_maintenance_active)
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    try:
        instance = await repository.get_instance(session, instance_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    allowed = await _is_active_superuser(x_dms_principal)
    if not allowed:
        try:
            allowed = await app.state.permission_client.is_supervisor_of(
                x_dms_principal, of_principal_id=instance.created_by
            )
        except httpx.HTTPError:
            allowed = False
    if not allowed:
        raise HTTPException(
            status_code=403,
            detail="Den Zeichnungsvorbehalt setzen Vorgesetzte der Person, die den Umlauf begann",
        )
    try:
        change = await repository.reserve_final_signature(
            session,
            instance_id,
            actor=x_dms_principal,
            reason=payload.reason,
            expected_version=payload.expected_version,
        )
    except (repository.InstanceNotRunningError, repository.ConcurrentModificationError) as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except repository.RouteChangeRefused as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "workflow.instance.modified",
        subject=instance_id,
        payload={
            "operation": "route_reserve",
            "reason": payload.reason,
            "target": change.description,
            "business_key": instance.business_key,
            "affected_claimants": [],
            "inserted_steps": [
                {
                    "kind": s.kind,
                    "assignee_type": s.assignee_type,
                    "assignee": s.assignee,
                    "note": s.note,
                    "current": s.status == "current",
                }
                for s in change.inserted
            ],  # fmt: skip
            "notify_principals": [],
        },
        actor=x_dms_principal,
    )
    return await get_route(instance_id, x_dms_principal, session)


@app.post(
    "/instances/{instance_id}/route/steps/{step_id}/close",
    response_model=RouteOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def close_route_step(
    instance_id: str,
    step_id: str,
    payload: RouteStepCloseRequest,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> RouteOut:
    """Closes one open step of a circulation with its outcome and Votum
    (P109-S2, ADR 0293 Decision 1) - each of several parallel steps on its
    own. Only the step's person or a member of its group. When it was the
    last open step of its position the route goes on; a refusal hands it
    back to the initiator."""
    await _reject_during_maintenance(x_dms_maintenance_active)
    await _require_workflow_permission(x_dms_principal, access_type="write")
    actor = identity.actor
    steps = await repository.get_route(session, instance_id)
    step = next((s for s in steps if s.id == step_id), None)
    if step is None:
        raise HTTPException(status_code=404, detail="Diesen Schritt gibt es in keinem Umlauf")
    # Standing in for the step's person (P109-S3): a real delegation, and the
    # represented person must be the one the step names.
    represented = payload.on_behalf_of_principal_id or actor
    if payload.on_behalf_of_principal_id:
        await _require_delegation_if_on_behalf_of(session, instance_id, payload, actor)
    binding = {step.assignee_type: step.assignee}
    if not await _is_active_superuser(actor) and not _matches_binding(
        await _memberships(represented), binding, represented
    ):
        raise HTTPException(
            status_code=403,
            detail=f"Dieser Umlaufschritt ist {_describe_binding(binding)} zugewiesen",
        )
    signing = await _signing_for(
        session, instance_id, step.kind, payload.outcome, actor, payload.on_behalf_of_principal_id
    )
    versions = await _versions_seen(session, instance_id)
    try:
        result = await repository.close_route_step(
            session,
            instance_id,
            step_id,
            outcome=payload.outcome,
            votum=payload.votum,
            actor=actor,
            versions=versions,
            expected_version=payload.expected_version,
            completion_data={LAST_COMPLETED_BY_KEY: actor},
            signing=signing,
        )
    except repository.NotFoundError as exc:
        await session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (repository.InstanceNotRunningError, repository.ConcurrentModificationError) as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except repository.RouteChangeRefused as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        # Same resumability rule as `complete_task` (P12-S2).
        await session.commit()
        raise
    await session.commit()
    await _publish_step_closed(result, actor)
    if result.position_complete:
        instance = result.instance
        if instance.status == "completed":
            await publish_event(
                "workflow.instance.completed",
                subject=instance_id,
                payload={"business_key": instance.business_key},
                actor=actor,
            )
        await _dispatch_pending_federation_tasks(session, instance_id)
        await session.commit()
    return await get_route(instance_id, actor, session)


async def _publish_step_closed(result, actor: str) -> None:
    """`workflow.route.step_closed` for the audit trail (P109-S2): the
    outcome, the Votum and the versions seen, and whether the route went
    back to its initiator or ended."""
    step = result.step
    next_steps = list(result.next_steps) if result.position_complete else []
    await publish_event(
        "workflow.route.step_closed",
        subject=result.instance.id,
        payload={
            "business_key": result.instance.business_key,
            "step_id": step.id,
            "kind": step.kind,
            "assignee": step.assignee,
            "outcome": step.outcome,
            "votum": step.votum,
            "versions_seen": step.versions_seen or [],
            "position_complete": result.position_complete,
            "returned": result.returned,
            "ended": result.ended,
            "inserted_steps": [
                {
                    "id": s.id,
                    "kind": s.kind,
                    "assignee_type": s.assignee_type,
                    "assignee": s.assignee,
                }
                for s in result.inserted
            ],  # fmt: skip
            # P109-S4: who learns of it - the assignees of the steps that are
            # open now (the next position, or the Rücklauf to the initiator),
            # and the initiator once the circulation is complete.
            "next_steps": [
                {"kind": s.kind, "assignee_type": s.assignee_type, "assignee": s.assignee}
                for s in next_steps
            ],
            "notify_principals": [p for p in await _route_principals(next_steps) if p != actor],
            "completed": result.instance.status == "completed",
            "initiator": result.instance.created_by,
        },
        actor=actor,
    )


# --- Route presets and signatures per document (P109-S4b, ADR 0293) --------


@app.get("/route-presets", response_model=list[RoutePresetOut])
async def list_route_presets(
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[RoutePresetOut]:
    """The route presets an initiator starts a circulation from - for
    everyone who may start one (`workflow.write`)."""
    await _require_workflow_permission(x_dms_principal, access_type="write")
    return [RoutePresetOut.model_validate(p) for p in await repository.list_route_presets(session)]


def _preset_name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > 200 or "/" in name:
        raise HTTPException(status_code=422, detail="Ungültiger Vorlagenname")
    return name


@app.put(
    "/route-presets/{name}",
    response_model=RoutePresetOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def save_route_preset(
    name: str,
    payload: RoutePresetIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> RoutePresetOut:
    """Creates or replaces a preset (`admin.object_config`, like process
    definitions); configuration packages apply them by name."""
    await _require_object_config(x_dms_principal)
    name = _preset_name(name)
    try:
        preset, created = await repository.save_route_preset(
            session,
            name=name,
            description=payload.description,
            steps=[step.model_dump() for step in payload.steps],
            actor=x_dms_principal,
        )
    except repository.InvalidRouteError as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "workflow.route_preset.saved",
        subject=preset.id,
        payload={"name": preset.name, "created": created, "steps": len(preset.steps)},
        actor=x_dms_principal,
    )
    return RoutePresetOut.model_validate(preset)


@app.delete(
    "/route-presets/{name}",
    status_code=204,
    dependencies=[Depends(_license_gate("write"))],
)
async def delete_route_preset(
    name: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await _require_object_config(x_dms_principal)
    try:
        await repository.delete_route_preset(session, name.strip())
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "workflow.route_preset.deleted", subject=name, payload={"name": name},
        actor=x_dms_principal,
    )  # fmt: skip
    return Response(status_code=204)


@app.get("/route-signatures", response_model=list[RouteSignatureOut])
async def route_signatures(
    document_id: str,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> list[RouteSignatureOut]:
    """Every closed circulation step that saw `document_id`, oldest first -
    for the Zeichnungsleiste page of a PDF export and an archive copy
    (P109-S4b). Only for services: document-service and archival-service
    have already checked the caller's right to the document."""
    if not identity.is_service:
        raise HTTPException(status_code=403, detail="Nur für Dienste")
    return [
        RouteSignatureOut(
            instance_id=instance.id,
            business_key=instance.business_key,
            step_id=step.id,
            kind=step.kind,
            outcome=step.outcome,
            votum=step.votum,
            closed_by=step.closed_by,
            closed_at=step.closed_at,
            signing_basis=step.signing_basis,
            acting_for=step.acting_for,
            version_number=version,
        )
        for step, instance, version in await repository.signatures_for_document(
            session, document_id
        )
    ]


@app.post(
    "/instances/{instance_id}/retry",
    response_model=ProcessInstanceOut,
    dependencies=[Depends(_license_gate("write"))],
)
async def retry_instance(
    instance_id: str,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ProcessInstanceOut:
    """Resumability for a failed automatic step (7.1/7.2, P12-S2) - a
    generic primitive, not a migration-specific endpoint: a `connector_call`
    service task whose `serviceUrl` was unreachable on the first attempt
    leaves the instance `running` with the affected task in `ERROR` (see
    `spiff_adapter.retry_errored_tasks`) - this endpoint retries the step
    without restarting the entire process. Since P62-S2: gated via
    `_require_workflow_permission` (`workflow.write`), the same check
    `start_instance`/`complete_task` already have - this endpoint's own
    docstring previously claimed no additional gate was needed because
    "`POST .../tasks/.../complete` is already open to every authenticated
    principal", which was simply out of date: ADR 0074 (Post-Roadmap Phase
    19 Session 9) added exactly this RBAC check to BOTH of those sibling
    endpoints, `retry` was the one left behind."""
    await _reject_during_maintenance(x_dms_maintenance_active)
    await _require_workflow_permission(x_dms_principal, access_type="write")
    try:
        instance = await repository.retry_instance(session, instance_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.InstanceNotRunningError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except repository.ConcurrentModificationError as exc:
        # Phase 60 Session 3 (ADR 0185) - see `complete_task`'s identical
        # handling above for why this rolls back instead of committing.
        await session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception:
        # See `start_instance` - a repeated failing attempt must still be
        # committed, otherwise the instance would stay stuck at the
        # original failure point for a third `retry` attempt, instead of
        # at the actually last one.
        await session.commit()
        raise
    await session.commit()
    if instance.status == "completed":
        await publish_event(
            "workflow.instance.completed",
            subject=instance_id,
            payload={"business_key": instance.business_key},
            actor="system:retry",
        )
        await session.commit()
    return instance


@app.get("/federation/installations")
async def list_federation_installations() -> list[dict]:
    """Proxy to the Hub's address book (7.4) - ungated like other `GET`s,
    see `docs/services/process-designer.md`. An empty list without a
    configured Hub, so the Process Designer doesn't even offer federated
    process steps as an option (Concept 7.1)."""
    if app.state.federation_client is None:
        return []
    return await app.state.federation_client.list_installations()


@app.get("/federation/config", response_model=FederationConfigOut)
async def get_federation_config(session: AsyncSession = Depends(get_session)) -> FederationConfig:
    """7.4/P13-S3: currently declared version compatibility range - ungated
    like the other federation read endpoints, pure metadata (no document
    content, no secret)."""
    config = await _get_or_seed_federation_config(session)
    await session.commit()
    return config


@app.put("/federation/config", response_model=FederationConfigOut)
async def update_federation_config(
    payload: FederationConfigUpdate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> FederationConfig:
    """7.4/P13-S3: makes the version compatibility range changeable via the
    regular configuration import (7.3, `config-service`) without needing a
    container restart - gated behind the same `admin.object_config`
    capability as the BPMN upload (P6-S6 retrofit), since `config-service`
    already assigns itself this role. Immediately triggers a
    re-registration at the Hub with the new values if federation is
    active (a failure does not block the response - federation remains a
    bonus feature, not a hard dependency)."""
    await _require_object_config(x_dms_principal)
    config = await _get_or_seed_federation_config(session)
    config.version = payload.version
    config.min_compatible_peer_version = payload.min_compatible_peer_version
    config.updated_at = datetime.now(UTC)
    await session.commit()

    if app.state.federation_client is not None:
        identity = await session.get(FederationIdentity, _FEDERATION_IDENTITY_ID)
        if identity is not None:
            callback_base_url = f"{settings.installation_gateway_base_url}/api/workflow-service"
            try:
                await app.state.federation_client.register(
                    installation_id=identity.installation_id,
                    private_key_pem=identity.private_key_pem,
                    display_name=settings.installation_display_name,
                    callback_base_url=callback_base_url,
                    public_key_pem=identity.public_key_pem.decode("utf-8"),
                    version=config.version,
                    min_compatible_peer_version=config.min_compatible_peer_version,
                )
            except httpx.HTTPError:
                logger.warning("federation_hub_reregistration_after_config_update_failed")
    return config


@app.post("/federation/rotate-key")
async def rotate_federation_key(
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Key rotation (7.4, P13-S4, ADR 0039) - gated behind the same
    `admin.object_config` capability as `PUT /federation/config`. Generates
    a fresh RSA key pair locally, signs the rotation request with the
    still-current (old) private key (proof of continuity towards the Hub,
    see `federation_hub_service.repository.rotate_installation_key`), and
    only adopts the new key pair after a successful response from the Hub
    - if the rotation fails, the old, still-valid key pair remains
    unchanged in use."""
    await _require_object_config(x_dms_principal)
    if app.state.federation_client is None:
        raise HTTPException(status_code=503, detail="Federation Hub nicht konfiguriert")
    identity = await session.get(FederationIdentity, _FEDERATION_IDENTITY_ID)
    if identity is None:
        raise HTTPException(status_code=503, detail="Noch keine Federation-Identität vorhanden")

    new_private_pem, new_public_pem = federation_crypto.generate_keypair()
    try:
        await app.state.federation_client.rotate_key(
            installation_id=identity.installation_id,
            old_private_key_pem=identity.private_key_pem,
            new_public_key_pem=new_public_pem.decode("utf-8"),
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Schlüsselrotation beim Hub fehlgeschlagen: {exc}",
        ) from exc

    identity.private_key_pem = new_private_pem
    identity.public_key_pem = new_public_pem
    await session.commit()
    return {"installation_id": identity.installation_id, "rotated_at": datetime.now(UTC)}


async def _verify_hub_signature(
    session: AsyncSession, body: bytes, signature: str
) -> FederationIdentity:
    identity = await session.get(FederationIdentity, _FEDERATION_IDENTITY_ID)
    if identity is None:
        raise HTTPException(status_code=503, detail="Federation Hub nicht konfiguriert")
    if not federation_crypto.verify_body(identity.hub_public_key_pem, body, signature):
        raise HTTPException(status_code=401, detail="Ungültige oder fehlende Hub-Signatur")
    return identity


async def _handle_inbound_xdomea_handoff(
    session: AsyncSession, payload: dict, identity: FederationIdentity
) -> XdomeaHandoffInboundResultOut:
    """Reserved-`process_type` branch of `federation_inbound` (Post-Roadmap
    Phase 43 Session 1, ADR 0147/ADR 0159) - no local BPMN instance is
    started at all; the package is imported automatically via
    `archival-service`'s existing general-import endpoint instead, and the
    outcome is sent back through the Hub to the ORIGINAL sending
    installation using the exact same `send_result` mechanism
    `_dispatch_federated_return_task` already uses for the generic case -
    this is what lets the sending side's still-pending `federated` task
    complete via the completely unmodified `/federation/inbound-result`
    handler, without that handler needing to know anything special about
    this process type."""
    try:
        decrypted_payload = federation_crypto.decrypt_with(
            identity.private_key_pem, payload["encrypted_payload"]
        )
    except federation_crypto.DecryptionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    package_base64 = decrypted_payload.get("package_base64")
    if not package_base64:
        raise HTTPException(status_code=422, detail="package_base64 fehlt im Payload")
    try:
        zip_bytes = base64.b64decode(package_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"package_base64 ungültig: {exc}") from exc

    if (
        settings.xdomea_handoff_target_folder_id is None
        or settings.xdomea_handoff_process_definition_id is None
    ):
        raise HTTPException(
            status_code=422,
            detail=(
                "xdomea_handoff_target_folder_id/xdomea_handoff_process_definition_id "
                "sind auf dieser Installation nicht konfiguriert"
            ),
        )

    try:
        import_result = await app.state.archival_client.import_package(
            zip_bytes,
            folder_id=settings.xdomea_handoff_target_folder_id,
            process_definition_id=settings.xdomea_handoff_process_definition_id,
        )
    except httpx.HTTPStatusError as exc:
        result_dict: dict = {"status": "failed", "error": str(exc)}
        outcome = "failed"
    else:
        result_dict = {"status": "imported", **import_result}
        outcome = "completed"

    await repository.create_federation_task(
        session,
        process_instance_id=None,
        task_id=None,
        handover_id=payload["handover_id"],
        direction="inbound",
        origin_installation_id=payload["from_installation_id"],
        status="received",
    )
    await session.commit()

    origin = await app.state.federation_client.get_installation(payload["from_installation_id"])
    if origin is not None:
        encrypted_result = federation_crypto.encrypt_for(
            origin["public_key_pem"].encode("utf-8"), result_dict
        )
        try:
            await app.state.federation_client.send_result(
                installation_id=identity.installation_id,
                private_key_pem=identity.private_key_pem,
                handover_id=payload["handover_id"],
                outcome=outcome,
                encrypted_result=encrypted_result,
            )
        except httpx.HTTPError as exc:
            logger.warning(
                "xdomea_handoff_confirmation_send_failed: %s",
                exc,
                extra={"handover_id": payload["handover_id"]},
            )
    else:
        logger.warning(
            "xdomea_handoff_unknown_origin",
            extra={"origin_installation_id": payload["from_installation_id"]},
        )

    if outcome == "failed":
        raise HTTPException(status_code=502, detail=result_dict["error"])
    return XdomeaHandoffInboundResultOut(**result_dict)


@app.post(
    "/federation/inbound",
    response_model=ProcessInstanceOut | XdomeaHandoffInboundResultOut,
    status_code=status.HTTP_201_CREATED,
)
async def federation_inbound(
    request: Request,
    x_dms_maintenance_active: str = Header(default="false"),
    session: AsyncSession = Depends(get_session),
) -> ProcessInstanceOut | XdomeaHandoffInboundResultOut:
    """Receives a new handover mediated by the Federation Hub (7.4) - starts
    a new local instance of the process assigned via
    `settings.federation_process_type_map`. Deliberately public (no
    `X-DMS-Principal`, see `gateway-service`'s `public_routes`) -
    authentication instead happens via the `X-Federation-Hub-Signature`.
    Respects maintenance mode (4.8) like instance start/task completion -
    a federated step is everyday processing, not an admin operation.

    Post-Roadmap Phase 43 Session 1 (ADR 0147/ADR 0159): the reserved
    `xdomea.case_handoff` process type is intercepted here, BEFORE the
    generic `federation_process_type_map` lookup below - it never starts a
    BPMN instance at all, see `_handle_inbound_xdomea_handoff`."""
    await _reject_during_maintenance(x_dms_maintenance_active)
    body = await request.body()
    identity = await _verify_hub_signature(
        session, body, request.headers.get("X-Federation-Hub-Signature", "")
    )
    payload = json.loads(body)
    process_type = payload["process_type"]
    if process_type == _XDOMEA_CASE_HANDOFF_PROCESS_TYPE:
        return await _handle_inbound_xdomea_handoff(session, payload, identity)
    local_name = settings.federation_process_type_map.get(process_type)
    if local_name is None:
        raise HTTPException(
            status_code=422, detail=f"Kein lokales Prozess-Mapping für {process_type!r}"
        )
    definitions = await repository.list_process_definitions(session, name=local_name)
    if not definitions:
        raise HTTPException(status_code=422, detail=f"Keine Prozessdefinition {local_name!r}")
    try:
        decrypted_payload = federation_crypto.decrypt_with(
            identity.private_key_pem, payload["encrypted_payload"]
        )
    except federation_crypto.DecryptionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    instance = await repository.start_instance(
        session,
        definitions[0].id,  # newest version first, see list_process_definitions
        created_by="federation-hub",
        business_key=None,
        initial_data=decrypted_payload,
    )
    await repository.create_federation_task(
        session,
        process_instance_id=instance.id,
        task_id=None,
        handover_id=payload["handover_id"],
        direction="inbound",
        origin_installation_id=payload["from_installation_id"],
        status="received",
    )
    await session.commit()
    await publish_event(
        "workflow.instance.started",
        subject=instance.id,
        payload={"process_definition_id": definitions[0].id, "created_by": "federation-hub"},
        actor="system:federation-hub",
    )
    await publish_event(
        "workflow.federation.inbound_received",
        subject=instance.id,
        payload={
            "business_key": instance.business_key,
            "from_installation_id": payload["from_installation_id"],
            "process_type": process_type,
            "notify_email": decrypted_payload.get("notify_email"),
        },
        actor="system:federation-hub",
    )
    if instance.status == "completed":
        await publish_event(
            "workflow.instance.completed",
            subject=instance.id,
            payload={"business_key": instance.business_key},
            actor="system:federation-hub",
        )
    await _dispatch_pending_federation_tasks(session, instance.id)
    await session.commit()
    return instance


@app.post("/federation/inbound-result")
async def federation_inbound_result(
    request: Request,
    x_dms_maintenance_active: str = Header(default="false"),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Receives the response to a previously self-initiated handover (7.4) -
    completes the originally waiting `taskType=federated` task
    programmatically (not via the regular `.../complete` endpoint, which
    rejects exactly this task type, see
    `_reject_manual_federated_completion`). Respects maintenance mode (4.8)
    like other functional processing."""
    await _reject_during_maintenance(x_dms_maintenance_active)
    body = await request.body()
    identity = await _verify_hub_signature(
        session, body, request.headers.get("X-Federation-Hub-Signature", "")
    )
    payload = json.loads(body)
    federation_task = await repository.get_federation_task_by_handover(
        session, payload["handover_id"]
    )
    if federation_task is None or federation_task.task_id is None:
        raise HTTPException(
            status_code=404, detail=f"handover_id {payload['handover_id']!r} unbekannt"
        )
    try:
        result_data = federation_crypto.decrypt_with(
            identity.private_key_pem, payload["encrypted_result"]
        )
    except federation_crypto.DecryptionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        instance = await repository.complete_task(
            session,
            federation_task.process_instance_id,
            federation_task.task_id,
            completed_by="federation-hub",
            data=result_data,
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.TaskNotReadyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await repository.update_federation_task_status(session, federation_task, "completed")
    await session.commit()
    await publish_event(
        "workflow.task.completed",
        subject=federation_task.process_instance_id,
        payload={"task_id": federation_task.task_id, "completed_by": "federation-hub"},
        actor="system:federation-hub",
    )
    if instance.status == "completed":
        await publish_event(
            "workflow.instance.completed",
            subject=instance.id,
            payload={"business_key": instance.business_key},
            actor="system:federation-hub",
        )
    await _dispatch_pending_federation_tasks(session, instance.id)
    await session.commit()
    return {"status": "ok"}
