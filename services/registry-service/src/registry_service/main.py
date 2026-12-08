import asyncio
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
from dms_db_base import build_engine, exclusive, make_session_factory
from dms_eventbus_client import Event, NatsEventBusClient
from dms_metrics_client import (
    SensorConfigClient,
    bootstrap_http_sensors,
    metrics_payload,
    run_gauge_sampler_loop,
)
from dms_permission_client import PermissionServiceClient
from dms_registry_client import maybe_start_registration
from fastapi import Depends, FastAPI, Header, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from registry_service import consumer, metrics, migrations, replicas, repository, schema_status
from registry_service.license_client import LicenseServiceClient
from registry_service.licensing import ComponentLicenseCache
from registry_service.models import (
    AccessibilityConfig,
    BrandingConfig,
    ExpectedReplicas,
    ServiceInstance,
)
from registry_service.schemas import (
    AccessibilityConfigOut,
    AccessibilityConfigUpdate,
    BrandingConfigOut,
    BrandingConfigUpdate,
    ExpectedReplicasUpdate,
    HeartbeatIn,
    InstanceOut,
    LicensableComponentOut,
    LicenseStatusForServiceOut,
    RegisterRequest,
    ReplicaSummaryOut,
    ReplicaTypeOut,
    SchemaSummaryOut,
)
from registry_service.settings import Settings

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)

_BRANDING_CONFIG_ID = 1


async def _get_or_seed_branding_config(session: AsyncSession) -> BrandingConfig:
    """P69-S2/ADR 0201 - same lazy-seed-on-first-access singleton pattern as
    `workflow_service.main._get_or_seed_federation_config`. All fields
    start unset (`None`), meaning "use this build's static default" -
    there is no `Settings`-derived default to seed from, unlike
    `FederationConfig`."""
    config = await session.get(BrandingConfig, _BRANDING_CONFIG_ID)
    if config is None:
        config = BrandingConfig(id=_BRANDING_CONFIG_ID, updated_at=datetime.now(UTC))
        session.add(config)
        await session.flush()
    return config


async def replica_rows(session: AsyncSession) -> list[ReplicaTypeOut]:
    """`GET /replicas` and the poll loop's view (P87-S2, ADR 0241): each
    type's expectation, live counts and committed alarm state."""
    rows = await replicas.overview(
        session,
        defaults=settings.expected_replicas_defaults,
        timeout_seconds=settings.heartbeat_timeout_seconds,
    )
    states = await replicas.current_states(session)
    result = []
    for service_type, expectation, type_counts in rows:
        alarm = states.get(service_type)
        result.append(
            ReplicaTypeOut(
                service_type=service_type,
                expected_min=expectation.min,
                expected_max=expectation.max,
                source=expectation.source,
                reachable=type_counts.reachable,
                draining=type_counts.draining,
                unreachable=type_counts.unreachable,
                state=alarm.state if alarm else "unmonitored",
                since=alarm.since if alarm else None,
                pending_state=alarm.pending_state if alarm else None,
            )
        )
    return result


async def run_replica_tick(session_factory) -> dict[str, list]:
    """One tick of the replica loop (P87-S2, ADR 0241), callable from tests:
    1. forget what Decision 1 lets go, one `registry.instance.forgotten`
       (`reason: replaced`) each - this replaces the 7-day cleanup;
    2. advance every type's alarm state and publish each committed
       transition once (`registry.replicas.under`/`.over`/`.restored`);
    3. refresh the per-type replica gauges."""
    async with session_factory() as session:
        forgotten = await replicas.forget_replaced(
            session,
            defaults=settings.expected_replicas_defaults,
            timeout_seconds=settings.heartbeat_timeout_seconds,
            forget_after_seconds=settings.forget_after_seconds,
        )
        await session.commit()
    for instance_id, service_type in forgotten:
        await publish_event(
            "registry.instance.forgotten",
            subject=instance_id,
            payload={"service_type": service_type, "reason": "replaced"},
            actor="system:registry",
        )

    transitions = []
    async with session_factory() as session:
        rows = await replica_rows(session)
        observed = {
            row.service_type: replicas.observed_state(
                row.reachable, replicas.Expectation(row.expected_min, row.expected_max, row.source)
            )
            for row in rows
        }
        # A type that dropped out of the overview entirely (no instances, no
        # expectation any more) still has to leave its alarm state.
        for service_type in await replicas.current_states(session):
            observed.setdefault(service_type, "unmonitored")
        by_type = {row.service_type: row for row in rows}
        for service_type, state in observed.items():
            transition = await replicas.advance_alarm(
                session,
                service_type,
                state,
                debounce_seconds=settings.replica_alarm_after_seconds,
            )
            await session.commit()
            if transition is not None:
                transitions.append(transition)
                event_type = replicas.event_for(transition)
                row = by_type.get(service_type)
                if event_type is not None:
                    await publish_event(
                        event_type,
                        subject=service_type,
                        payload={
                            "service_type": service_type,
                            "state": transition.new,
                            "previous_state": transition.old,
                            "reachable": row.reachable if row else 0,
                            "min": row.expected_min if row else None,
                            "max": row.expected_max if row else None,
                        },
                        actor="system:registry",
                    )
        rows = await replica_rows(session)
    metrics.observe_replicas(replica_gauges, rows)
    return {"forgotten": forgotten, "transitions": transitions}


async def refresh_replica_gauges(session_factory) -> None:
    """The per-type replica gauges from the shared tables (step 3 of
    `run_replica_tick`), for a replica that isn't evaluating this tick."""
    async with session_factory() as session:
        rows = await replica_rows(session)
    metrics.observe_replicas(replica_gauges, rows)


async def _replica_poll_loop(session_factory) -> None:
    """Same poll-loop idiom as before (Phase 58): an error in one tick
    doesn't abort the loop."""
    while True:
        try:
            # P106-S5b (ADR 0290): with two replicas, one evaluates and
            # forgets per tick; the other only refreshes its gauges, which
            # every instance exposes for the scrape.
            async with exclusive(app.state.engine, "registry-replica-tick") as leader:
                if leader:
                    await run_replica_tick(session_factory)
                else:
                    await refresh_replica_gauges(session_factory)
        except Exception:
            logger.exception(
                "Replica-Poll-Tick fehlgeschlagen - wird beim nächsten Tick erneut versucht."
            )
        await asyncio.sleep(settings.cleanup_poll_interval_seconds)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    # Schema migrations (P105-S55, ADR 0260): applied once, journaled,
    # under an advisory lock; `migrations.py` holds the steps.
    app.state.schema = (await migrations.build_runner(engine).run()).as_dict()
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    # Branding config (7.3/8, P69-S2, ADR 0201) - registry-service's first
    # ever `PermissionServiceClient` consumer, for `PUT /installation/
    # branding`'s `admin.object_config` gate.
    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)

    event_bus = NatsEventBusClient(settings.nats_url, stream="registry")
    await event_bus.connect()
    app.state.event_bus = event_bus

    # License mediation (concept 3.2b/9.3, P9-S2): the registry's first own
    # NATS consumer - reacts to status changes of license-service (P9-S1) by
    # invalidating the TTL cache, instead of re-querying purely on a
    # time basis.
    app.state.license_cache = ComponentLicenseCache(
        LicenseServiceClient(settings.license_service_base_url),
        licensable_components=settings.licensable_components,
        cache_ttl_seconds=settings.license_status_cache_ttl_seconds,
    )
    consumer_bus = NatsEventBusClient(settings.nats_url, ensure_stream=False)
    await consumer_bus.connect()
    app.state.consumer_bus = consumer_bus
    await consumer.start_consuming(consumer_bus, ["license.>"], app.state.license_cache)

    # The registry has been registering with itself since P4-S3
    # (registry_service_base_url points to its own address) - the basis for
    # the gateway also being able to resolve "registry-service" as a
    # service_type (e.g. for the admin UI's registry overview, which
    # consistently only talks through the gateway, never directly). The
    # very first registration inevitably fails (the own Uvicorn server only
    # starts accepting connections after the lifespan startup completes) -
    # the self-healing fix from `dms-registry-client` (re-registration on
    # 404 on the next heartbeat) therefore kicks in here for arguably the
    # most common case: self-registration at its own startup.
    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("registry-service"),
        sensors=metrics.sensor_declarations(),
    )

    # Sensor concept (10.1): registry-service was one of the original two
    # pilots (P11-S1), now covered by the full rollout's generic http.*
    # sensors too (`sensor_registry`/`active_gauge`/`heartbeat_miss_gauge`/
    # `sensor_config_proxy` are module-level names, built by
    # `bootstrap_http_sensors` right after `app = FastAPI(...)`). A fresh
    # `SensorConfigClient` per startup, bound into the module-level proxy,
    # not a module-level client itself (`SensorConfigProxy`'s docstring:
    # its httpx client can't outlive the event loop it was first used on).
    app.state.sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await app.state.sensor_config_client.start()
    sensor_config_proxy.bind(app.state.sensor_config_client)
    app.state.sensor_registry = sensor_registry
    samplers = metrics.build_samplers(
        active_gauge,
        heartbeat_miss_gauge,
        app.state.session_factory,
        heartbeat_timeout_seconds=settings.heartbeat_timeout_seconds,
    )
    sensor_sampler_task = asyncio.create_task(
        run_gauge_sampler_loop(samplers, interval_seconds=settings.sensor_sample_interval_seconds)
    )

    cleanup_poll_task = asyncio.create_task(_replica_poll_loop(app.state.session_factory))

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis, exc_info=True)

    yield

    cleanup_poll_task.cancel()
    await bounded_shutdown_step("task cleanup_poll_task", cleanup_poll_task)
    sensor_sampler_task.cancel()
    await bounded_shutdown_step("task sensor_sampler_task", sensor_sampler_task)
    sensor_config_proxy.unbind()
    await bounded_shutdown_step(
        "app.state.sensor_config_client.stop", app.state.sensor_config_client.stop()
    )
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    await bounded_shutdown_step("consumer_bus.close", consumer_bus.close())
    await bounded_shutdown_step("event_bus.close", event_bus.close())
    await bounded_shutdown_step("app.state.license_cache.close", app.state.license_cache.close())
    await bounded_shutdown_step(
        "app.state.permission_client.close", app.state.permission_client.close()
    )
    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name, version=component_version("registry-service"), lifespan=lifespan
)
setup_observability(app, settings)

# Sensor concept (10.1): must run at module level, right after `app` is
# constructed - see `bootstrap_http_sensors`'s docstring for why this can't
# move into `lifespan` (FastAPI forbids adding middleware once the app has
# started). `sensor_registry` is shared with registry-service's own
# pre-existing pilot sensors below (one registry per service).
sensor_config_proxy, sensor_registry, _http_requests_sensor, _http_duration_sensor = (
    bootstrap_http_sensors(app, settings.service_name)
)
active_gauge, heartbeat_miss_gauge = metrics.build_sensor_registry(sensor_registry)
replica_gauges = metrics.build_replica_gauges(sensor_registry)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with app.state.session_factory() as session:
        yield session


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


@app.get("/healthz")
def healthz() -> dict:
    return {
        "status": "ok",
        "service": settings.service_name,
        "schema": getattr(app.state, "schema", None),
    }


@app.get("/installation")
def get_installation() -> dict:
    """Installation identity (3a, P13-S1): a service, a tool (CLI, admin
    UI), or the future fleet/license management layer (P13-S2) can query
    here which installation is currently responding - unauthenticated and
    without DB access like `/healthz`, since `installation_id`/
    `installation_display_name` are plain configuration values (see
    `dms_common.BaseServiceSettings`), not secret data."""
    return {"id": settings.installation_id, "display_name": settings.installation_display_name}


_ACCESSIBILITY_CONFIG_ID = 1


async def _get_or_seed_accessibility_config(session: AsyncSession) -> AccessibilityConfig:
    config = await session.get(AccessibilityConfig, _ACCESSIBILITY_CONFIG_ID)
    if config is None:
        config = AccessibilityConfig(id=_ACCESSIBILITY_CONFIG_ID, updated_at=datetime.now(UTC))
        session.add(config)
        await session.flush()
    return config


@app.get("/installation/accessibility", response_model=AccessibilityConfigOut)
async def get_accessibility_config(
    session: AsyncSession = Depends(get_session),
) -> AccessibilityConfig:
    """The operator's part of the accessibility statement (P105-S25,
    ADR 0286): publisher, feedback contact, conciliation body. Ungated like
    branding: every app links its „Barrierefreiheit" page from the login
    page, and the feedback contact must be reachable without an account."""
    config = await _get_or_seed_accessibility_config(session)
    await session.commit()
    return config


@app.put("/installation/accessibility", response_model=AccessibilityConfigOut)
async def update_accessibility_config(
    payload: AccessibilityConfigUpdate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> AccessibilityConfig:
    """Same gate as branding (`admin.object_config`); exported and imported
    by config-service as `accessibility_config`."""
    allowed = bool(x_dms_principal) and await app.state.permission_client.has_permission(
        x_dms_principal, "admin.object_config"
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Fehlende Domain-Admin-Rolle 'Objekttyp-/Workflow-Konfiguration'",
        )
    config = await _get_or_seed_accessibility_config(session)
    for field, value in payload.model_dump().items():
        setattr(config, field, (value or "").strip() or None)
    config.updated_at = datetime.now(UTC)
    config.updated_by = x_dms_principal
    await session.commit()
    return config


@app.get("/installation/branding", response_model=BrandingConfigOut)
async def get_branding_config(session: AsyncSession = Depends(get_session)) -> BrandingConfig:
    """Installation branding (7.3/8, P69-S2, ADR 0201) - deliberately
    ungated, same reasoning as `GET /installation` above: a frontend must
    be able to render the correct product name/logo/accent color on the
    LOGIN screen, before any principal exists to check a permission
    against. All fields `None` means "use this build's static default" -
    every consumer must already handle that as a valid, common case, not
    an error."""
    config = await _get_or_seed_branding_config(session)
    await session.commit()
    return config


@app.put("/installation/branding", response_model=BrandingConfigOut)
async def update_branding_config(
    payload: BrandingConfigUpdate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> BrandingConfig:
    """P69-S2/ADR 0201 - gated behind the already-established domain admin
    capability `admin.object_config` (the same one `workflow-service`'s
    federation config / BPMN upload and `config-service`'s own import gate
    use), rather than minting a new, narrower capability for a single
    write endpoint on a service that has never needed RBAC before this
    session. Reachable via `config-service`'s regular 7.3 export/import
    (see `config-service`'s `CATEGORIES`), same singleton-category shape
    as `sensor_config`/`federation_config`."""
    allowed = bool(x_dms_principal) and await app.state.permission_client.has_permission(
        x_dms_principal, "admin.object_config"
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Fehlende Domain-Admin-Rolle 'Objekttyp-/Workflow-Konfiguration'",
        )
    config = await _get_or_seed_branding_config(session)
    config.product_name = payload.product_name
    config.accent_color = payload.accent_color
    config.logo_url = payload.logo_url
    config.updated_at = datetime.now(UTC)
    await session.commit()
    return config


@app.get("/metrics")
def get_metrics() -> Response:
    """Prometheus exposition of the two own sensors (10.1, P11-S1) - scraped
    by `monitoring-service`, not directly by Prometheus."""
    body, content_type = metrics_payload(app.state.sensor_registry)
    return Response(content=body, media_type=content_type)


def _require_operator_key(authorization: str) -> None:
    """Operator gate for drain/activate (Phase 59 Session 4) - same bearer-
    secret pattern as `federation_hub_service.main`'s `hub_operator_key`
    check (ADR 0039): fully locked (`403`) without a configured
    `registry_operator_key`, a registry operator must deliberately enable
    drain/rollback. Not an `X-DMS-Principal` check like register/heartbeat/
    deregister below - the real caller is an external ops tool/human
    operator (`scripts/rolling-update.sh`), not a self-registering service,
    confirmed by tracing every real caller before choosing a gate shape."""
    if (
        not settings.registry_operator_key
        or authorization != f"Bearer {settings.registry_operator_key}"
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Fehlender oder ungültiger Registry-Operator-Schlüssel",
        )


@app.post("/instances", response_model=InstanceOut, status_code=status.HTTP_201_CREATED)
async def register_instance(
    payload: RegisterRequest,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> InstanceOut:
    """Self-registration only (Phase 59 Session 4) - the caller's own
    `X-DMS-Principal` must equal the `service_type` it is registering as
    (`dms_registry_client.RegistryRegistration` now sends this as a fixed
    default header, one shared-library change covering every self-
    registering service at once). Previously ungated: any caller reachable
    through the gateway could register a fake instance of an arbitrary
    `service_type` at an attacker-controlled `address`, with a real chance
    of being selected for real user traffic by `gateway_service.upstream.
    InstanceResolver` - a traffic-hijack/credential-harvesting vector, not
    just a routing curiosity."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if x_dms_principal != payload.service_type:
        raise HTTPException(
            status_code=403,
            detail="X-DMS-Principal muss dem registrierten service_type entsprechen",
        )
    result = await repository.register(session, payload)
    await session.commit()
    result.license_status = await app.state.license_cache.status_for(result.service_type)
    await publish_event(
        "registry.instance.registered",
        subject=payload.instance_id,
        payload={"service_type": payload.service_type, "version": payload.version},
        actor=f"system:{payload.service_type}",
    )
    return result


@app.post("/instances/{instance_id}/heartbeat", response_model=InstanceOut)
async def send_heartbeat(
    instance_id: str,
    payload: HeartbeatIn | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> InstanceOut:
    """Same self-service gate as `register_instance` above (Phase 59
    Session 4) - the caller's own `X-DMS-Principal` must equal the target
    instance's own `service_type`. Existence (`404`) is checked before
    identity, same ordering convention as the rest of this project - unlike
    `register_instance` (which has no existing row to protect), a missing
    header here is indistinguishable from a mismatched one (both fail the
    same `!=` comparison against a real `service_type`), so this collapses
    to a single `403` rather than a separate `401` pre-check that would
    have to run before the existence check to keep the same ordering."""
    try:
        result = await repository.heartbeat(
            session,
            instance_id,
            x_dms_principal,
            log_levels=payload.log_levels if payload else None,
        )
    except repository.InstanceNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Instance not registered") from exc
    except repository.PermissionDeniedError as exc:
        raise HTTPException(
            status_code=403,
            detail="X-DMS-Principal muss dem service_type der Instanz entsprechen",
        ) from exc
    await session.commit()
    result.license_status = await app.state.license_cache.status_for(result.service_type)
    return result


@app.post("/instances/{instance_id}/drain", response_model=InstanceOut)
async def drain_instance(
    instance_id: str,
    authorization: str = Header(default="", alias="Authorization"),
    session: AsyncSession = Depends(get_session),
) -> InstanceOut:
    """Drain mechanism (10.5/3.8, P10-S2). **Since Phase 59 Session 4**:
    gated via `_require_operator_key` - WHEN draining happens is decided
    by an external deploy tool/operator (`scripts/rolling-update.sh`), not
    by the registry itself or by the instance's own service identity, so
    this uses the same operator-bearer-secret shape as
    `federation-hub-service`'s `hub_operator_key`, not an `X-DMS-Principal`
    check."""
    _require_operator_key(authorization)
    try:
        result = await repository.mark_draining(session, instance_id)
    except repository.InstanceNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Instance not registered") from exc
    await session.commit()
    result.license_status = await app.state.license_cache.status_for(result.service_type)
    return result


@app.post("/instances/{instance_id}/activate", response_model=InstanceOut)
async def activate_instance(
    instance_id: str,
    authorization: str = Header(default="", alias="Authorization"),
    session: AsyncSession = Depends(get_session),
) -> InstanceOut:
    """Reversal of `/drain` (10.5, P10-S3) - enables a genuine rollback path
    as long as the old instance has not yet been stopped. **Since Phase 59
    Session 4**: same `_require_operator_key` gate as `/drain` above."""
    _require_operator_key(authorization)
    try:
        result = await repository.activate(session, instance_id)
    except repository.InstanceNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Instance not registered") from exc
    await session.commit()
    result.license_status = await app.state.license_cache.status_for(result.service_type)
    return result


@app.delete("/instances/{instance_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deregister_instance(
    instance_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Same self-service gate as `register_instance`/`send_heartbeat` above
    (Phase 59 Session 4) - same missing-header-collapses-into-403 reasoning
    as `send_heartbeat`."""
    try:
        deregistered = await repository.deregister(session, instance_id, x_dms_principal)
    except repository.InstanceNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Instance not registered") from exc
    except repository.PermissionDeniedError as exc:
        raise HTTPException(
            status_code=403,
            detail="X-DMS-Principal muss dem service_type der Instanz entsprechen",
        ) from exc
    await session.commit()
    await publish_event(
        "registry.instance.deregistered",
        subject=instance_id,
        payload={"service_type": deregistered.service_type},
        actor=f"system:{deregistered.service_type}",
    )


async def _with_license_status(instances: list[InstanceOut]) -> list[InstanceOut]:
    for instance in instances:
        instance.license_status = await app.state.license_cache.status_for(instance.service_type)
    return instances


async def _require_topology_reader(x_dms_client_ip: str, x_dms_principal: str) -> None:
    """The installation's topology - instance addresses, versions, replicas -
    for people only with `admin.monitoring` (P106-S3, ADR 0290); until then
    every signed-in user could read it through the gateway. The gateway marks
    every request it forwards with `X-DMS-Client-IP` (and replaces a
    client's own); the services' own lookups (the gateway's resolver, the
    registry clients, monitoring's scraper) come from inside the
    installation without it and stay ungated - the NetworkPolicies keep
    everyone else out."""
    if not x_dms_client_ip:
        return
    await _require_monitoring_admin(x_dms_principal)


@app.get("/instances", response_model=list[InstanceOut])
async def list_instances(
    session: AsyncSession = Depends(get_session),
    x_dms_client_ip: str = Header(default=""),
    x_dms_principal: str = Header(default=""),
) -> list[InstanceOut]:
    await _require_topology_reader(x_dms_client_ip, x_dms_principal)
    instances = await repository.list_all(
        session, heartbeat_timeout_seconds=settings.heartbeat_timeout_seconds
    )
    return await _with_license_status(instances)


@app.get("/instances/{service_type}", response_model=list[InstanceOut])
async def list_active_instances(
    service_type: str,
    session: AsyncSession = Depends(get_session),
    x_dms_client_ip: str = Header(default=""),
    x_dms_principal: str = Header(default=""),
) -> list[InstanceOut]:
    await _require_topology_reader(x_dms_client_ip, x_dms_principal)
    instances = await repository.list_active_by_type(
        session, service_type, heartbeat_timeout_seconds=settings.heartbeat_timeout_seconds
    )
    return await _with_license_status(instances)


@app.get("/license-status/{service_type}", response_model=LicenseStatusForServiceOut)
async def get_license_status(service_type: str) -> LicenseStatusForServiceOut:
    status_value = await app.state.license_cache.status_for(service_type)
    return LicenseStatusForServiceOut(service_type=service_type, status=status_value)


@app.get("/license-components", response_model=list[LicensableComponentOut])
async def list_license_components() -> list[LicensableComponentOut]:
    """Every separately licensable component with its current status
    (P91-S6) - the admin UI shows what a licence extension would add. Same
    source as `/license-status/{service_type}`, so the two never disagree;
    ungated like it."""
    return [
        LicensableComponentOut(
            service_type=service_type,
            policy=policy,
            status=await app.state.license_cache.status_for(service_type),
        )
        for service_type, policy in sorted(settings.licensable_components.items())
    ]


async def _require_monitoring_admin(x_dms_principal: str) -> None:
    """Expectations and manual forgetting (P87-S2, ADR 0241) are operations
    settings - gated by `admin.monitoring` (`domain-admin-monitoring`), the
    capability monitoring-service's sensor configuration already uses."""
    allowed = bool(x_dms_principal) and await app.state.permission_client.has_permission(
        x_dms_principal, settings.monitoring_permission
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Fehlende Domain-Admin-Rolle 'Monitoring-/Sensor-Konfiguration'",
        )


@app.get("/replicas", response_model=list[ReplicaTypeOut])
async def list_replicas(
    session: AsyncSession = Depends(get_session),
    x_dms_client_ip: str = Header(default=""),
    x_dms_principal: str = Header(default=""),
) -> list[ReplicaTypeOut]:
    """Expected vs. actual per service type (P87-S2, ADR 0241). Gated like
    `GET /instances` (P106-S3): it describes the installation's topology."""
    await _require_topology_reader(x_dms_client_ip, x_dms_principal)
    return await replica_rows(session)


def _require_fleet_agent_key(authorization: str) -> None:
    """The installation-wide `DMS_FLEET_AGENT_API_KEY` (P87-S3): without a
    configured key the fleet paths are closed."""
    if not settings.fleet_agent_api_key or authorization != (
        f"Bearer {settings.fleet_agent_api_key}"
    ):
        raise HTTPException(
            status_code=403, detail="Fehlender oder ungültiger Fleet-Agent-Schlüssel"
        )


@app.get("/schema/summary", response_model=SchemaSummaryOut)
async def schema_summary(
    authorization: str = Header(default="", alias="Authorization"),
    session: AsyncSession = Depends(get_session),
) -> SchemaSummaryOut:
    """fleet-management's verify gate on the schema state (P106-S4, ADR 0290
    Decision 5): asks every active instance's health endpoint and reports
    per service type whether it has converged on its last migration step.
    Public at the gateway (GET only) and gated like `/replicas/summary`."""
    _require_fleet_agent_key(authorization)
    instances = await repository.list_all(
        session, heartbeat_timeout_seconds=settings.heartbeat_timeout_seconds
    )
    async with httpx.AsyncClient() as client:
        return SchemaSummaryOut(**await schema_status.collect(instances, client))


@app.get("/replicas/summary", response_model=ReplicaSummaryOut)
async def replica_summary(
    authorization: str = Header(default="", alias="Authorization"),
    session: AsyncSession = Depends(get_session),
) -> ReplicaSummaryOut:
    """fleet-management's per-installation replica health (P87-S3, ADR 0241
    Decision 5). Public at the gateway (GET only), so it is gated here by
    the installation-wide `DMS_FLEET_AGENT_API_KEY`, the same opt-in key
    license-service checks for fleet license uploads: without a configured
    key the path is closed."""
    _require_fleet_agent_key(authorization)
    rows = await replica_rows(session)
    counts = {state: 0 for state in ("ok", "under", "vanished", "over", "unmonitored")}
    for row in rows:
        counts[row.state] += 1
    return ReplicaSummaryOut(
        counts=counts, alarms=[row for row in rows if row.state in replicas.ALARM_STATES]
    )


@app.put("/replicas/{service_type}", response_model=ReplicaTypeOut)
async def set_expected_replicas(
    service_type: str,
    payload: ExpectedReplicasUpdate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ReplicaTypeOut:
    """The admin override (Decision 3); it wins over the Helm default. The
    alarm state follows on the next poll tick, after the debounce."""
    await _require_monitoring_admin(x_dms_principal)
    row = await session.get(ExpectedReplicas, service_type)
    if row is None:
        row = ExpectedReplicas(service_type=service_type)
        session.add(row)
    row.min_replicas = payload.min_replicas
    row.max_replicas = payload.max_replicas
    row.updated_by = x_dms_principal
    row.updated_at = datetime.now(UTC)
    await session.commit()
    await publish_event(
        "registry.replicas.expectation_set",
        subject=service_type,
        payload={"min": payload.min_replicas, "max": payload.max_replicas},
        actor=x_dms_principal,
    )
    return next(r for r in await replica_rows(session) if r.service_type == service_type)


@app.delete("/replicas/{service_type}", status_code=status.HTTP_204_NO_CONTENT)
async def reset_expected_replicas(
    service_type: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Drops the admin override; the Helm default (or none) applies again."""
    await _require_monitoring_admin(x_dms_principal)
    row = await session.get(ExpectedReplicas, service_type)
    if row is None:
        raise HTTPException(status_code=404, detail="Keine Vorgabe für diesen Service-Typ")
    await session.delete(row)
    await session.commit()
    await publish_event(
        "registry.replicas.expectation_reset",
        subject=service_type,
        payload={},
        actor=x_dms_principal,
    )


@app.post("/instances/{instance_id}/forget", status_code=status.HTTP_204_NO_CONTENT)
async def forget_instance(
    instance_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Manual forgetting (ADR 0241 Decision 2) - for a service that was
    decommissioned for good. A vanished type keeps its entries until then,
    since the 7-day cleanup is gone. `DELETE /instances/{id}` stays the
    instance's own self-deregistration."""
    await _require_monitoring_admin(x_dms_principal)
    instance = await session.get(ServiceInstance, instance_id)
    if instance is None:
        raise HTTPException(status_code=404, detail="Instance not registered")
    service_type = instance.service_type
    await session.delete(instance)
    await session.commit()
    await publish_event(
        "registry.instance.forgotten",
        subject=instance_id,
        payload={"service_type": service_type, "reason": "admin"},
        actor=x_dms_principal,
    )
