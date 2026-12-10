"""integration-service (P105-S33, ADR 0287 Decision 4): what OG Doc offers to
other systems and isn't a person's work. This session: webhook
subscriptions - managed by a Fachverfahren's own service account or by an
admin for it, delivered signed (Standard Webhooks), rights-checked per event,
retried for about 24 hours, logged per delivery. OData, the hand-over and
the FVDaten exchange follow (S34-S37). See docs/services/integration-service.md."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import httpx
from dms_common import configure_logging, outbound
from dms_common.api_contract import BETA
from dms_common.otel import setup_observability
from dms_common.shutdown import bounded_shutdown_step
from dms_common.version import component_version
from dms_db_base import build_engine, make_session_factory
from dms_eventbus_client import Event, NatsEventBusClient
from dms_metrics_client import (
    SensorConfigClient,
    bootstrap_http_sensors,
    metrics_payload,
    run_gauge_sampler_loop,
)
from dms_permission_client import PermissionServiceClient
from dms_registry_client import maybe_start_registration
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from integration_service import (
    catalog,
    delivery,
    fvdaten_routes,
    handover_routes,
    matching,
    metrics,
    migrations,
    odata_routes,
    repository,
    secrets_rotation,
)
from integration_service.fvdaten_intake import FvIntake
from integration_service.fvdaten_service import Dms, FvProcessor
from integration_service.handover import Sources
from integration_service.handover_service import HandoverService
from integration_service.lookup import Lookup
from integration_service.models import WebhookSubscription
from integration_service.odata_service import ODataBackend
from integration_service.schemas import (
    DeliveryDetail,
    DeliveryOut,
    DeliveryPage,
    EventTypeOut,
    SecretOut,
    SubscriptionCreate,
    SubscriptionCreated,
    SubscriptionExport,
    SubscriptionOut,
    SubscriptionUpdate,
)
from integration_service.settings import Settings

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)

ADMIN_CAPABILITY = "admin.user_management"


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
    sampler_task = asyncio.create_task(
        run_gauge_sampler_loop(
            metrics.build_samplers(webhook_gauges, app.state.session_factory),
            interval_seconds=settings.sensor_sample_interval_seconds,
        )
    )

    event_bus = NatsEventBusClient(settings.nats_url, stream="integration")
    await event_bus.connect()
    app.state.event_bus = event_bus

    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)
    app.state.permissions_http = httpx.AsyncClient(
        base_url=settings.permission_service_base_url, timeout=10.0
    )
    app.state.lookup = Lookup(
        document_service_base_url=settings.document_service_base_url,
        folder_service_base_url=settings.folder_service_base_url,
        permission_client=app.state.permission_client,
        subtree_cache_seconds=settings.subtree_cache_seconds,
    )
    # OData read endpoint (P105-S34): the owners' scans, checked per row.
    app.state.odata_backend = ODataBackend(
        owners={
            "document": settings.document_service_base_url,
            "folder": settings.folder_service_base_url,
            "case": settings.case_service_base_url,
        },
        object_type_service_base_url=settings.object_type_service_base_url,
        permission_client=app.state.permission_client,
        metadata_cache_seconds=settings.odata_metadata_cache_seconds,
        scan_budget=settings.odata_scan_budget,
        count_max_rows=settings.odata_count_max_rows,
        expand_max_per_entity=settings.odata_expand_max_per_entity,
    )
    app.state.subscription_cache = matching.SubscriptionCache(
        app.state.session_factory, settings.subscription_cache_seconds
    )
    # Webhook targets are other systems: no redirects, own timeout.
    app.state.webhook_http = httpx.AsyncClient(follow_redirects=False)
    if settings.webhook_consumer_enabled:
        await matching.start_consuming(
            event_bus,
            settings.webhook_subjects,
            session_factory=app.state.session_factory,
            subscriptions=app.state.subscription_cache.active,
            lookup=app.state.lookup,
        )

    # „An Fachverfahren übergeben“ (P105-S35): rights, sources, transports.
    app.state.publish_event = publish_event
    app.state.is_admin = lambda principal: _is_admin(principal)
    app.state.handover = HandoverService(
        session_factory=app.state.session_factory,
        sources=Sources(
            document_service_base_url=settings.document_service_base_url,
            folder_service_base_url=settings.folder_service_base_url,
            case_service_base_url=settings.case_service_base_url,
            rendering_service_base_url=settings.rendering_service_base_url,
            timeout=settings.handover_timeout_seconds,
        ),
        lookup=app.state.lookup,
        permission_client=app.state.permission_client,
        permissions_http=app.state.permissions_http,
        publish=publish_event,
        settings=settings,
    )
    # xdomea FVDaten (P105-S36): carried out with the Fachverfahren's client.
    app.state.is_machine_principal = lambda principal: _is_machine_principal(principal)
    app.state.fvdaten_dms = Dms(
        document_service_base_url=settings.document_service_base_url,
        folder_service_base_url=settings.folder_service_base_url,
        object_type_service_base_url=settings.object_type_service_base_url,
        search_service_base_url=settings.search_service_base_url,
    )

    async def can_write(principal: str, object_id: str, kind: str) -> bool:
        try:
            return await app.state.permission_client.check(
                principal_id=principal,
                resource_id=object_id,
                permission=f"{kind}.write",
                access_type="write",
            )
        except Exception:  # noqa: BLE001 - fail closed
            return False

    app.state.fvdaten = FvIntake(
        session_factory=app.state.session_factory,
        processor=FvProcessor(
            app.state.fvdaten_dms,
            can_write=can_write,
            publish=publish_event,
            link_base=settings.odata_link_base_url,
        ),
        publish=publish_event,
        settings=settings,
    )
    stale = await app.state.handover.mark_stale()
    if stale:
        logger.warning("handover_transfers_marked_stale", extra={"count": stale})

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("integration-service"),
        sensors=metrics.sensor_declarations(),
    )
    worker_task = asyncio.create_task(_delivery_loop())
    fvdaten_task = asyncio.create_task(_fvdaten_loop()) if settings.fvdaten_poll_enabled else None

    logger.info("Startup completed in %s ms.", round((time.time() - startup_start) * 1000, 3))
    yield

    worker_task.cancel()
    await bounded_shutdown_step("task worker_task", worker_task)
    if fvdaten_task is not None:
        fvdaten_task.cancel()
        await bounded_shutdown_step("task fvdaten_task", fvdaten_task)
    await bounded_shutdown_step("fvdaten.close", app.state.fvdaten.close())
    await bounded_shutdown_step("fvdaten_dms.close", app.state.fvdaten_dms.close())
    sampler_task.cancel()
    await bounded_shutdown_step("task sampler_task", sampler_task)
    sensor_config_proxy.unbind()
    await bounded_shutdown_step("sensor_config_client.stop", sensor_config_client.stop())
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    await bounded_shutdown_step("event_bus.close", event_bus.close())
    await bounded_shutdown_step("webhook_http.aclose", app.state.webhook_http.aclose())
    await bounded_shutdown_step("lookup.close", app.state.lookup.close())
    await bounded_shutdown_step("odata_backend.close", app.state.odata_backend.close())
    await bounded_shutdown_step("handover.close", app.state.handover.close())
    await bounded_shutdown_step("handover_sources.close", app.state.handover.sources.close())
    await bounded_shutdown_step("permissions_http.aclose", app.state.permissions_http.aclose())
    await bounded_shutdown_step("permission_client.close", app.state.permission_client.close())
    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name,
    version=component_version("integration-service"),
    lifespan=lifespan,
)
setup_observability(app, settings)
sensor_config_proxy, sensor_registry, _http_requests_sensor, _http_duration_sensor = (
    bootstrap_http_sensors(app, settings.service_name)
)
webhook_gauges = metrics.build_gauges(sensor_registry)
app.include_router(odata_routes.router)
app.include_router(handover_routes.router)
app.include_router(fvdaten_routes.router)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with app.state.session_factory() as session:
        yield session


async def publish_event(event_type: str, subject: str, payload: dict, actor: str | None) -> None:
    event = Event(
        event_type=event_type,
        service_name=settings.service_name,
        subject=subject,
        payload=payload,
        actor=actor,
    )
    await app.state.event_bus.publish(event_type, event.to_bytes())


# --- Delivery worker ----------------------------------------------------------


async def _attempt(delivery_row, sub) -> delivery.Outcome:
    result = await delivery.send_once(
        delivery_row,
        sub,
        http=app.state.webhook_http,
        key=settings.secrets_ring(),
        allowed_networks=settings.integration_allowed_networks,
        timeout_seconds=settings.webhook_timeout_seconds,
    )
    async with app.state.session_factory() as session:
        outcome = await delivery.record(
            session,
            delivery_row.id,
            result,
            now=repository.utcnow(),
            schedule=settings.webhook_retry_schedule_seconds,
            pause_after=settings.webhook_pause_after_failed_deliveries,
        )
        await session.commit()
    if outcome.status == "failed" and not delivery_row.is_test:
        await publish_event(
            "integration.webhook.delivery_failed",
            delivery_row.id,
            {
                "subscription_id": sub.id,
                "event_type": delivery_row.event_type,
                "status_code": result.status_code,
                "error": result.error,
            },
            actor="system:integration-webhooks",
        )
    if outcome.paused_reason:
        app.state.subscription_cache.invalidate()
        await publish_event(
            "integration.webhook.subscription_paused",
            sub.id,
            {"owner_principal": sub.owner_principal, "reason": outcome.paused_reason},
            actor="system:integration-webhooks",
        )
    return outcome


async def run_delivery_tick() -> int:
    """One poll: claims due deliveries, commits the lease, sends them in
    parallel. Returns how many were attempted."""
    async with app.state.session_factory() as session:
        claimed = await repository.claim_due(
            session,
            now=repository.utcnow(),
            limit=settings.delivery_batch_size,
            lease_seconds=settings.delivery_lease_seconds,
        )
        await session.commit()
    if claimed:
        await asyncio.gather(*(_attempt(d, s) for d, s in claimed))
    return len(claimed)


async def _delivery_loop() -> None:
    await asyncio.sleep(settings.delivery_poll_initial_delay_seconds)
    while True:
        try:
            await run_delivery_tick()
        except Exception:
            logger.exception("webhook_delivery_tick_failed")
        await asyncio.sleep(settings.delivery_poll_interval_seconds)


async def _fvdaten_loop() -> None:
    """Takes the messages in the FVDaten exchange folders (P105-S36)."""
    await asyncio.sleep(settings.delivery_poll_initial_delay_seconds)
    while True:
        try:
            await app.state.fvdaten.poll_all()
        except Exception:
            logger.exception("fvdaten_poll_failed")
        await asyncio.sleep(settings.fvdaten_poll_interval_seconds)


# --- Who may do what ------------------------------------------------------------


def _principal(x_dms_principal: str) -> str:
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="X-DMS-Principal fehlt")
    return x_dms_principal


async def _is_admin(principal: str) -> bool:
    try:
        return await app.state.permission_client.has_permission(principal, ADMIN_CAPABILITY)
    except Exception:  # noqa: BLE001 - fail closed
        logger.warning("webhook_admin_check_failed", exc_info=True)
        return False


async def _is_machine_principal(principal: str) -> bool:
    """A Fachverfahren's service account (P105-S28's register)."""
    try:
        response = await app.state.permissions_http.get(
            f"/machine-principals/{principal}", headers={"X-DMS-Principal": settings.service_name}
        )
    except httpx.HTTPError:
        return False
    return response.status_code == 200


async def _load_owned(session: AsyncSession, subscription_id: str, principal: str):
    """The subscription if the caller owns it or is an admin; otherwise 404,
    which doesn't tell others it exists."""
    try:
        sub = await repository.get_subscription(session, subscription_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if sub.owner_principal != principal and not await _is_admin(principal):
        raise HTTPException(status_code=404, detail=f"Kein Webhook-Abonnement {subscription_id!r}")
    return sub


async def _check_url(url: str) -> None:
    try:
        await asyncio.to_thread(
            outbound.check,
            url,
            settings.integration_allowed_networks,
            setting="DMS_INTEGRATION_ALLOWED_NETWORKS",
        )
    except outbound.OutboundRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _check_event_types(names: list[str]) -> None:
    unknown = catalog.unknown(names)
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"Unbekannte Ereignistypen: {', '.join(unknown)} (siehe /webhooks/event-types)",
        )


def _scope_fields(source) -> dict:
    return {
        "scope_folder_id": source.scope_folder_id or None,
        "scope_object_type_id": source.scope_object_type_id,
        "scope_case_id": source.scope_case_id or None,
    }


async def _out(session: AsyncSession, subs: list[WebhookSubscription]) -> list[SubscriptionOut]:
    stats = await repository.delivery_stats(session, [s.id for s in subs])
    result = []
    for sub in subs:
        out = SubscriptionOut.model_validate(sub)
        entry = stats.get(sub.id, {})
        out.pending_deliveries = entry.get("pending", 0)
        out.last_delivery_status = entry.get("last_status")
        out.last_delivery_at = entry.get("last_at")
        result.append(out)
    return result


# --- Endpoints --------------------------------------------------------------------


@app.get("/healthz")
def healthz() -> dict:
    return {
        "status": "ok",
        "service": settings.service_name,
        "schema": getattr(app.state, "schema", None),
    }


@app.get("/metrics")
def get_metrics() -> Response:
    body, content_type = metrics_payload(app.state.sensor_registry)
    return Response(content=body, media_type=content_type)


# --- Key rotation (P107-S4, ADR 0291) --------------------------------------------


@app.get("/secrets/keys")
async def secrets_key_status(x_dms_principal: str = Header(default="")) -> dict:
    """Which key seals how many stored secrets, and how many still wait for
    the current one. Admin with user management."""
    if not await _is_admin(_principal(x_dms_principal)):
        raise HTTPException(status_code=403, detail="Fehlende Rolle 'Nutzer-/Rechteverwaltung'")
    async with app.state.session_factory() as session:
        return await secrets_rotation.status(session, settings.secrets_ring())


@app.post("/secrets/rewrap")
async def secrets_rewrap(
    limit: int = Query(default=500, ge=1, le=5000), x_dms_principal: str = Header(default="")
) -> dict:
    """Moves up to `limit` stored secrets onto the current key; repeat while
    `more`. The secrets themselves don't change - receivers notice nothing."""
    principal = _principal(x_dms_principal)
    if not await _is_admin(principal):
        raise HTTPException(status_code=403, detail="Fehlende Rolle 'Nutzer-/Rechteverwaltung'")
    ring = settings.secrets_ring()
    if not ring.current_key_id:
        raise HTTPException(
            status_code=409,
            detail=(
                "Kein aktueller Schlüssel (DMS_INTEGRATION_SECRETS_CURRENT_KEY) - "
                "nichts umzuschlüsseln"
            ),
        )
    async with app.state.session_factory() as session:
        result = await secrets_rotation.rewrap(session, ring, limit=limit)
    app.state.subscription_cache.invalidate()
    await publish_event(
        "integration.secrets.rewrapped",
        "secrets",
        {k: result[k] for k in ("current_key", "rewrapped", "failed", "more")},
        principal,
    )
    return result


@app.get("/webhooks/event-types", openapi_extra=BETA, response_model=list[EventTypeOut])
async def list_event_types() -> list[EventTypeOut]:
    """The event types a subscription can name."""
    return [
        EventTypeOut(name=e.name, label=e.label, object_type=e.object_type)
        for e in catalog.EVENT_TYPES
    ]


@app.get("/webhooks/subscriptions", openapi_extra=BETA, response_model=list[SubscriptionOut])
async def list_subscriptions(
    owner_principal: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[SubscriptionOut]:
    """The caller's own subscriptions; an admin sees all (or one owner's)."""
    principal = _principal(x_dms_principal)
    if await _is_admin(principal):
        subs = await repository.list_subscriptions(session, owner=owner_principal)
    else:
        if owner_principal not in (None, principal):
            raise HTTPException(status_code=403, detail="Nur die eigenen Abonnements")
        subs = await repository.list_subscriptions(session, owner=principal)
    return await _out(session, subs)


@app.post(
    "/webhooks/subscriptions",
    openapi_extra=BETA,
    response_model=SubscriptionCreated,
    status_code=status.HTTP_201_CREATED,
)
async def create_subscription(
    payload: SubscriptionCreate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> SubscriptionCreated:
    """The signing secret is in the answer once and never again."""
    principal = _principal(x_dms_principal)
    owner = payload.owner_principal or principal
    if owner != principal and not await _is_admin(principal):
        raise HTTPException(
            status_code=403, detail="Abonnements für andere legt nur die Administration an"
        )
    if not await _is_machine_principal(owner):
        raise HTTPException(
            status_code=422,
            detail="Besitzer muss eine Fachverfahren-Anbindung (Dienstkonto) sein",
        )
    _check_event_types(payload.event_types)
    await _check_url(payload.url)
    sub, secret = await repository.create_subscription(
        session,
        key=settings.secrets_ring(),
        created_by=principal,
        owner_principal=owner,
        description=payload.description,
        url=payload.url,
        event_types=sorted(set(payload.event_types)),
        active=payload.active,
        **_scope_fields(payload),
    )
    await session.commit()
    app.state.subscription_cache.invalidate()
    await publish_event(
        "integration.webhook.subscription_created",
        sub.id,
        {"owner_principal": owner, "url": sub.url, "event_types": sub.event_types},
        actor=principal,
    )
    out = (await _out(session, [sub]))[0]
    return SubscriptionCreated(**out.model_dump(), secret=secret)


@app.get(
    "/webhooks/subscriptions/export",
    response_model=list[SubscriptionExport],
)
async def export_subscriptions(
    x_dms_principal: str = Header(default=""), session: AsyncSession = Depends(get_session)
) -> list[SubscriptionExport]:
    """For config-service's export (without secrets)."""
    if not await _is_admin(_principal(x_dms_principal)):
        raise HTTPException(status_code=403, detail="Fehlende Rolle 'Nutzer-/Rechteverwaltung'")
    return [
        SubscriptionExport.model_validate(s, from_attributes=True)
        for s in await repository.list_subscriptions(session)
    ]


@app.post("/webhooks/subscriptions/import")
async def import_subscriptions(
    entries: list[SubscriptionExport],
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """For config-service's import: by owner and URL, existing ones are
    updated, new ones created with a fresh secret the admin rotates to see.
    Entries are checked like a save (event types, target, owner)."""
    principal = _principal(x_dms_principal)
    if not await _is_admin(principal):
        raise HTTPException(status_code=403, detail="Fehlende Rolle 'Nutzer-/Rechteverwaltung'")
    existing = {(s.owner_principal, s.url): s for s in await repository.list_subscriptions(session)}
    created = updated = 0
    errors: list[str] = []
    for entry in entries:
        # One bad entry (an unknown event type, a refused target) doesn't
        # stop the others; the result names it.
        try:
            _check_event_types(entry.event_types)
            await _check_url(entry.url)
            if not await _is_machine_principal(entry.owner_principal):
                raise HTTPException(status_code=422, detail="Keine Fachverfahren-Anbindung")
        except HTTPException as exc:
            errors.append(f"{entry.url}: {exc.detail}")
            continue
        fields = {
            "description": entry.description,
            "event_types": sorted(set(entry.event_types)),
            "active": entry.active,
            **_scope_fields(entry),
        }
        sub = existing.get((entry.owner_principal, entry.url))
        if sub is None:
            await repository.create_subscription(
                session,
                key=settings.secrets_ring(),
                created_by=principal,
                owner_principal=entry.owner_principal,
                url=entry.url,
                **fields,
            )
            created += 1
        else:
            for name, value in fields.items():
                setattr(sub, name, value)
            sub.updated_at = repository.utcnow()
            updated += 1
    await session.commit()
    app.state.subscription_cache.invalidate()
    return {"created": created, "updated": updated, "errors": errors}


@app.get(
    "/webhooks/subscriptions/{subscription_id}",
    openapi_extra=BETA,
    response_model=SubscriptionOut,
)
async def get_subscription(
    subscription_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> SubscriptionOut:
    sub = await _load_owned(session, subscription_id, _principal(x_dms_principal))
    return (await _out(session, [sub]))[0]


@app.patch(
    "/webhooks/subscriptions/{subscription_id}",
    openapi_extra=BETA,
    response_model=SubscriptionOut,
)
async def update_subscription(
    subscription_id: str,
    payload: SubscriptionUpdate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> SubscriptionOut:
    """Activating a paused subscription clears its pause and failure count;
    its pending deliveries continue."""
    principal = _principal(x_dms_principal)
    sub = await _load_owned(session, subscription_id, principal)
    changes = payload.model_dump(exclude_unset=True)
    if "event_types" in changes:
        _check_event_types(changes["event_types"])
        changes["event_types"] = sorted(set(changes["event_types"]))
    if "url" in changes:
        await _check_url(changes["url"])
    for name in ("scope_folder_id", "scope_case_id"):
        if name in changes and not changes[name]:
            changes[name] = None
    resumed = changes.get("active") is True and not sub.active
    for name, value in changes.items():
        setattr(sub, name, value)
    if resumed:
        sub.paused_reason = None
        sub.paused_at = None
        sub.consecutive_failures = 0
    sub.updated_at = repository.utcnow()
    await session.commit()
    app.state.subscription_cache.invalidate()
    await publish_event(
        "integration.webhook.subscription_updated",
        sub.id,
        {"owner_principal": sub.owner_principal, "changed_fields": sorted(changes)},
        actor=principal,
    )
    return (await _out(session, [sub]))[0]


@app.delete(
    "/webhooks/subscriptions/{subscription_id}",
    openapi_extra=BETA,
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_subscription(
    subscription_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    """With its delivery log."""
    principal = _principal(x_dms_principal)
    sub = await _load_owned(session, subscription_id, principal)
    owner = sub.owner_principal
    await session.delete(sub)
    await session.commit()
    app.state.subscription_cache.invalidate()
    await publish_event(
        "integration.webhook.subscription_deleted",
        subscription_id,
        {"owner_principal": owner},
        actor=principal,
    )


@app.post(
    "/webhooks/subscriptions/{subscription_id}/secret",
    openapi_extra=BETA,
    response_model=SecretOut,
)
async def rotate_secret(
    subscription_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> SecretOut:
    """A new secret, shown once. The previous one keeps signing alongside
    (two signatures per delivery) for a transition period."""
    principal = _principal(x_dms_principal)
    sub = await _load_owned(session, subscription_id, principal)
    secret = await repository.rotate_secret(
        session,
        sub,
        key=settings.secrets_ring(),
        keep_hours=settings.webhook_previous_secret_hours,
    )
    await session.commit()
    app.state.subscription_cache.invalidate()
    await publish_event(
        "integration.webhook.secret_rotated",
        sub.id,
        {"owner_principal": sub.owner_principal},
        actor=principal,
    )
    return SecretOut(secret=secret, previous_secret_valid_until=sub.previous_secret_expires_at)


@app.post(
    "/webhooks/subscriptions/{subscription_id}/test",
    openapi_extra=BETA,
    response_model=DeliveryDetail,
)
async def send_test(
    subscription_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DeliveryDetail:
    """Sends a `webhook.test` event right away, once, also to a paused
    subscription, and answers with the attempt."""
    principal = _principal(x_dms_principal)
    sub = await _load_owned(session, subscription_id, principal)
    now = datetime.now(UTC)
    test = repository.add_test_delivery(
        session,
        sub,
        matching.body_for(catalog.TEST_EVENT, now, {"subscription_id": sub.id}),
    )
    await session.commit()
    await _attempt(test, sub)
    return await _delivery_detail(session, test.id)


async def _delivery_detail(session: AsyncSession, delivery_id: str) -> DeliveryDetail:
    session.expire_all()
    row = await repository.get_delivery(session, delivery_id)
    attempts = await repository.attempts_of(session, delivery_id)
    return DeliveryDetail(
        **DeliveryOut.model_validate(row).model_dump(),
        body=row.body,
        attempts_log=attempts,
    )


@app.get(
    "/webhooks/subscriptions/{subscription_id}/deliveries",
    openapi_extra=BETA,
    response_model=DeliveryPage,
)
async def list_deliveries(
    subscription_id: str,
    delivery_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DeliveryPage:
    """The delivery log, newest first."""
    await _load_owned(session, subscription_id, _principal(x_dms_principal))
    rows, total = await repository.list_deliveries(
        session, subscription_id, status=delivery_status, limit=limit, offset=offset
    )
    return DeliveryPage(items=rows, total=total)


async def _owned_delivery(session: AsyncSession, delivery_id: str, principal: str):
    try:
        row = await repository.get_delivery(session, delivery_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    sub = await _load_owned(session, row.subscription_id, principal)
    return row, sub


@app.get(
    "/webhooks/deliveries/{delivery_id}",
    openapi_extra=BETA,
    response_model=DeliveryDetail,
)
async def get_delivery(
    delivery_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DeliveryDetail:
    """One delivery with its body and every attempt."""
    await _owned_delivery(session, delivery_id, _principal(x_dms_principal))
    return await _delivery_detail(session, delivery_id)


@app.post(
    "/webhooks/deliveries/{delivery_id}/redeliver",
    openapi_extra=BETA,
    response_model=DeliveryOut,
)
async def redeliver(
    delivery_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DeliveryOut:
    """Sends a delivery again (same `webhook-id`, so a receiver that already
    has it can tell), with a fresh retry schedule."""
    principal = _principal(x_dms_principal)
    row, sub = await _owned_delivery(session, delivery_id, principal)
    if row.status == "pending":
        raise HTTPException(status_code=409, detail="Die Zustellung läuft noch")
    if row.is_test:
        raise HTTPException(status_code=409, detail="Testzustellungen werden nicht wiederholt")
    row.status = "pending"
    row.schedule_offset = row.attempts
    row.next_attempt_at = repository.utcnow()
    row.finished_at = None
    await session.commit()
    await publish_event(
        "integration.webhook.redelivered",
        row.id,
        {"subscription_id": sub.id, "event_type": row.event_type},
        actor=principal,
    )
    return DeliveryOut.model_validate(row)
