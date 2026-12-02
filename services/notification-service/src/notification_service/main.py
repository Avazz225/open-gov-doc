import asyncio
import ipaddress
import logging
import socket
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from dms_common import configure_logging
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
from dms_permission_client import PermissionServiceClient
from dms_registry_client import maybe_start_registration
from fastapi import Depends, FastAPI, Header, HTTPException, Response, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from notification_service import metrics, repository
from notification_service.auth_client import AuthServiceClient
from notification_service.consumer import publish_notification_result, start_consuming
from notification_service.models import Base, Notification
from notification_service.rate_limiter import RecipientRateLimiter
from notification_service.schemas import (
    EmailTemplateIn,
    EmailTemplateOut,
    EmailTemplateUseCaseOut,
    NotificationCreate,
    NotificationOut,
)
from notification_service.settings import Settings
from notification_service.templates import EMAIL_TEMPLATE_USE_CASES

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)


async def _run_retry_tick(session_factory) -> None:
    """A single pass of the due retry attempts - factored out
    of `_notification_retry_poll_loop` so that a tick is independently testable
    (same pattern as archival-service's `run_active_transfers_tick`)."""
    async with session_factory() as session:
        due = await repository.list_due_for_retry(session)
    for stale in due:
        async with session_factory() as session:
            notification = await session.get(Notification, stale.id)
            if notification is None or notification.status != "failed":
                continue  # handled differently in the meantime (e.g. manual retry)
            await repository.attempt_delivery(
                session, settings, notification, max_attempts=settings.max_notification_attempts
            )
            await session.commit()
            await publish_notification_result(publish_event, notification)


async def _notification_retry_poll_loop(session_factory) -> None:
    """Retries failed email/webhook deliveries (post-roadmap
    Phase 20 Session 3, ADR 0079) - the first delivery attempt deliberately
    remains synchronous in the NATS handler resp. in `POST /notifications` (fast
    response in the normal case), only the RETRY runs asynchronously in this
    own poll loop, so as not to block the handler. Same idiom as
    archival-service's `_archival_poll_loop`."""
    while True:
        try:
            await _run_retry_tick(session_factory)
        except Exception:
            logger.exception(
                "Notification-Retry-Poll-Tick fehlgeschlagen - "
                "wird beim naechsten Tick erneut versucht."
            )
        await asyncio.sleep(settings.notification_retry_poll_interval_seconds)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS notification"))
        await conn.run_sync(Base.metadata.create_all)
        # Ad-hoc migration for already running installations (post-roadmap
        # Phase 20 Session 3, ADR 0079) - `create_all` only creates new tables,
        # but does not alter existing ones (same pattern as archival-service).
        await conn.execute(
            text(
                "ALTER TABLE notification.notification "
                "ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 0"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE notification.notification "
                "ADD COLUMN IF NOT EXISTS next_retry_at TIMESTAMPTZ"
            )
        )
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.auth_client = AuthServiceClient(settings.auth_service_base_url)
    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)
    app.state.notification_rate_limiter = RecipientRateLimiter(settings)

    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    # Producer (own stream "notification", `notification.sent`/`.failed`) AND
    # consumer (`workflow.task.escalated`) - two separate client instances, as
    # noted in docs/services/workflow-service.md as the convention for services
    # with both roles (audit-service has so far been a pure consumer, workflow-service
    # a pure producer - here both are actually needed for the first time).
    producer = NatsEventBusClient(settings.nats_url, stream="notification")
    await producer.connect()
    app.state.producer = producer

    consumer = NatsEventBusClient(settings.nats_url, ensure_stream=False)
    await consumer.connect()
    app.state.consumer = consumer
    await start_consuming(
        consumer,
        settings.subjects,
        app.state.session_factory,
        settings,
        publish_event,
        rate_limiter=app.state.notification_rate_limiter,
    )

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("notification-service"),
        sensors=sensor_registry.declarations(),
    )

    retry_poll_task = asyncio.create_task(_notification_retry_poll_loop(app.state.session_factory))

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis, exc_info=True)

    yield

    retry_poll_task.cancel()
    await bounded_shutdown_step("task retry_poll_task", retry_poll_task)
    sensor_config_proxy.unbind()
    await bounded_shutdown_step(
        "app.state.sensor_config_client.stop", app.state.sensor_config_client.stop()
    )
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    await bounded_shutdown_step("consumer.close", consumer.close())
    await bounded_shutdown_step("producer.close", producer.close())
    await bounded_shutdown_step("app.state.auth_client.close", app.state.auth_client.close())
    await bounded_shutdown_step(
        "app.state.permission_client.close", app.state.permission_client.close()
    )
    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name,
    version=component_version("notification-service"),
    lifespan=lifespan,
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
    event_type: str, subject: str, payload: dict, actor: str | None = None
) -> None:
    event = Event(
        event_type=event_type,
        service_name=settings.service_name,
        subject=subject,
        payload=payload,
        actor=actor,
    )
    await app.state.producer.publish(event_type, event.to_bytes())


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "service": settings.service_name}


@app.get("/metrics")
async def get_metrics() -> Response:
    body, content_type = await refreshed_metrics_payload(app.state.sensor_registry)
    return Response(content=body, media_type=content_type)


async def _require_notification_permission(x_dms_principal: str) -> None:
    """RBAC (Post-Roadmap Phase 38 Session 2) - `POST /notifications`
    previously checked recipient existence but not caller permission at
    all: any authenticated principal could trigger a notification to any
    known user (a spam/abuse vector), see docs/services/
    notification-service.md "Open Points". Deliberately NOT part of the
    "everyone" group (unlike audit.read/virus_scan.*, same session) -
    `reporting-service`'s scheduled-report emails are, per the actual code
    search, the ONLY real caller of this HTTP endpoint today (every other
    producer - SLA/break-glass/emergency-shutdown - calls
    `repository.create_and_send` directly from the internal event
    consumer, bypassing this endpoint entirely); this was never a
    de-facto-open-to-everyone feature that merely needed preserving, same
    reasoning as virus-scan-service's `admin.quarantine`."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=PermissionServiceClient.ROOT_RESOURCE_ID,
        permission="notification.write",
        access_type="write",
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Fehlende Berechtigung 'notification.write'")


def _validate_webhook_url(url: str) -> None:
    """SSRF guard (Phase 61 Session 1, ADR 0186) - `channel="webhook"`'s
    `recipient` IS the outbound target URL (`delivery.send_webhook` posts
    to it as-is), previously with zero validation. `notification.write`
    is intended for a narrow automated caller (`reporting-service`'s
    scheduler, per `_require_notification_permission`'s own docstring),
    not a general trust boundary - any holder could otherwise target
    arbitrary internal addresses. Rejects loopback/private/link-local/
    reserved/multicast/unspecified after DNS resolution, and (unlike
    `federation_hub_service.main._validate_callback_base_url`'s more
    permissive design for a materially different real caller/test
    convention) also rejects an UNRESOLVABLE hostname outright - a real
    webhook target should be a genuine, resolvable endpoint, same
    reasoning as `migration_service.main._validate_peer_base_url`.
    `settings.allow_loopback_webhooks` exempts ONLY loopback, needed by
    this project's own test suite (`http://127.0.0.1:1/nope`, "guaranteed
    unreachable")."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(
            status_code=422, detail=f"Webhook-URL {url!r} ist keine gültige http(s)-URL"
        )
    try:
        resolved_ips = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, None)}
    except OSError as exc:
        raise HTTPException(
            status_code=422, detail=f"Webhook-Host {parsed.hostname!r} nicht auflösbar"
        ) from exc
    for ip_str in resolved_ips:
        ip = ipaddress.ip_address(ip_str)
        if ip.is_loopback and settings.allow_loopback_webhooks:
            continue
        if (
            ip.is_loopback
            or ip.is_private
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Webhook-URL {url!r} löst zu einer privaten/internen Adresse auf "
                    f"({ip_str}) - nicht erlaubt"
                ),
            )


@app.post("/notifications", response_model=NotificationOut, status_code=status.HTTP_201_CREATED)
async def create_notification(
    payload: NotificationCreate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> NotificationOut:
    """Retrofit P6-S6 (call authorization): since this session, the public
    endpoint checks that `recipient` for `channel in {"email","in_app"}` is
    a real `auth-service` account, instead of accepting it blindly -
    `channel="webhook"` remains unchecked for identity (the target is a
    URL, not an identity) but IS validated as a safe target since Phase 61
    Session 1 (`_validate_webhook_url`, SSRF guard, see ADR 0186).
    The internal alerting path (SLA/break-glass/emergency-shutdown) never runs
    through this endpoint, see `auth_client.py`. Post-Roadmap Phase 38
    Session 2: caller permission (`_require_notification_permission`) and a
    per-recipient rate limit, defense in depth against a misconfigured/
    fast-cycling caller."""
    await _require_notification_permission(x_dms_principal)
    if payload.channel == "webhook":
        _validate_webhook_url(payload.recipient)
    if not await app.state.auth_client.recipient_exists(payload.recipient, channel=payload.channel):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unbekannte empfangende Person {payload.recipient!r} für Kanal "
            f"{payload.channel!r}",
        )
    notification = await repository.create_and_send(
        session,
        settings,
        channel=payload.channel,
        recipient=payload.recipient,
        subject=payload.subject,
        body=payload.body,
        rate_limiter=app.state.notification_rate_limiter,
    )
    if notification is None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit für Empfänger {payload.recipient!r} überschritten",
        )
    await session.commit()
    await publish_notification_result(publish_event, notification)
    return notification


async def _require_notification_read_permission(x_dms_principal: str) -> None:
    """RBAC (Phase 59 Session 1): `GET /notifications`/`GET /notifications/
    {id}` previously had NO permission check at all - complete
    unauthenticated disclosure of every notification's full `subject`/
    `body`/`recipient`, including break-glass superuser activation emails,
    emergency-maintenance-mode alerts, virus-scan hits (with uploader
    identity), and deletion reminders. Deliberately a THIRD capability
    (`admin.notification_read`), not reused with `notification.write`
    (governs who may TRIGGER one, e.g. `reporting-service`'s scheduler) or
    `admin.notification_config` (governs template wording) - reading the
    delivery log is a different concern with a different risk profile from
    either. The one real caller of these endpoints today, `admin-ui`'s
    `ProcessingFailuresView` (an operational visibility/retry tool, not a
    personal-inbox view - no frontend anywhere lists "my own"
    notifications), needs full read access, not a per-recipient scope -
    an admin-only gate matches actual usage more accurately than the
    per-recipient self-service scoping the plan text originally floated,
    which would have had no real consumer (`recipient` is a username for
    most channels but an email address for `channel="email"`, so "the
    caller's own notifications" isn't even a single well-defined
    comparison)."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=PermissionServiceClient.ROOT_RESOURCE_ID,
        permission="admin.notification_read",
        access_type="read",
    )
    if not allowed:
        raise HTTPException(
            status_code=403, detail="Fehlende Domain-Admin-Rolle 'Notification-Protokoll einsehen'"
        )


@app.get("/notifications", response_model=list[NotificationOut])
async def list_notifications(
    recipient: str | None = None,
    channel: str | None = None,
    status: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[NotificationOut]:
    await _require_notification_read_permission(x_dms_principal)
    return await repository.list_notifications(
        session, recipient=recipient, channel=channel, status=status
    )


@app.get("/notifications/{notification_id}", response_model=NotificationOut)
async def get_notification(
    notification_id: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> NotificationOut:
    await _require_notification_read_permission(x_dms_principal)
    try:
        return await repository.get_notification(session, notification_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/notifications/{notification_id}/retry", response_model=NotificationOut)
async def retry_notification(
    notification_id: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> NotificationOut:
    """Manual restart of a permanently failed delivery
    (post-roadmap Phase 20 Session 3, ADR 0079) - only useful for
    `failed_permanent` (409 otherwise); immediately makes a new synchronous
    delivery attempt instead of waiting for the next poll tick. **Since
    Phase 61 Session 1** (ADR 0186): gated by `_require_notification_read_
    permission`, same capability as `GET /notifications`/`GET
    /notifications/{id}` (P59-S1) rather than a new, dedicated one -
    `admin-ui`'s `ProcessingFailuresView` is the one real caller of ALL
    THREE endpoints, the same admin actor who can already see a
    `failed_permanent` entry is the one who should be able to retry it.
    Previously completely ungated - any caller could force a retry of any
    notification by ID, and the distinct `404`/`409`/`200` responses
    doubled as an ID/status enumeration oracle even after P59-S1 closed
    the `GET` side."""
    try:
        notification = await repository.get_notification(session, notification_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_notification_read_permission(x_dms_principal)
    if notification.status != "failed_permanent":
        raise HTTPException(
            status_code=409,
            detail=(
                f"Notification hat Status {notification.status!r}, nur "
                "'failed_permanent' kann erneut versucht werden"
            ),
        )
    await repository.retry_now(
        session, settings, notification, max_attempts=settings.max_notification_attempts
    )
    await session.commit()
    await publish_notification_result(publish_event, notification)
    return notification


# --- Configurable email templates (post-roadmap phase 30, ADR 0111) -------
# Endpoint shape mirrors permission-service's `/approval-config` block
# (`main.py:522-543` there) - deliberately still ungated, same rationale as
# that block (ADR 0089): a new admin-only capability gate for this single
# new endpoint set would be inconsistent with every other still-ungated
# write endpoint in this project and is better addressed as a system-wide
# retrofit, not per-feature.


@app.get("/email-template-use-cases", response_model=list[EmailTemplateUseCaseOut])
def list_email_template_use_cases() -> list[EmailTemplateUseCaseOut]:
    return [EmailTemplateUseCaseOut(**entry) for entry in EMAIL_TEMPLATE_USE_CASES]


@app.get("/email-templates", response_model=list[EmailTemplateOut])
async def list_email_templates(
    use_case: str | None = None, session: AsyncSession = Depends(get_session)
) -> list[EmailTemplateOut]:
    return await repository.list_email_templates(session, use_case=use_case)


async def _require_notification_config_permission(x_dms_principal: str) -> None:
    """RBAC (Post-Roadmap Phase 38 Session 3) - editing/deleting configured
    `EmailTemplate` rows previously had NO permission check at all. New
    capability `admin.notification_config` (role "domain-admin-
    notification") - deliberately a separate domain from `notification.
    write` (P38-S2's own new capability, see `_require_notification_
    permission` above): that one governs who may TRIGGER a notification,
    this one governs who may change the wording every future notification
    of a given use case is sent with - materially different concerns
    (one-off action vs. installation-wide configuration), same "who may
    use vs. who may configure" distinction this project draws elsewhere
    (e.g. `admin.legal_hold` vs. `admin.retention`)."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(
        x_dms_principal, "admin.notification_config"
    ):
        raise HTTPException(
            status_code=403,
            detail="Fehlende Domain-Admin-Rolle 'Notification-Konfiguration'",
        )


@app.put("/email-templates/{use_case}", response_model=EmailTemplateOut)
async def put_email_template_default(
    use_case: str,
    payload: EmailTemplateIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> EmailTemplateOut:
    """Upserts the catch-all row (`recipient_domain_pattern IS NULL`) for
    `use_case` - applies to a recipient of any domain not more specifically
    matched by `PUT .../by-domain/{domain}`. Gated by `admin.notification_
    config` since Post-Roadmap Phase 38 Session 3, see `_require_
    notification_config_permission`."""
    await _require_notification_config_permission(x_dms_principal)
    template = await repository.upsert_email_template(
        session,
        use_case=use_case,
        recipient_domain_pattern=None,
        subject_template=payload.subject_template,
        body_template=payload.body_template,
    )
    await session.commit()
    return template


@app.put("/email-templates/{use_case}/by-domain/{domain}", response_model=EmailTemplateOut)
async def put_email_template_for_domain(
    use_case: str,
    domain: str,
    payload: EmailTemplateIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> EmailTemplateOut:
    await _require_notification_config_permission(x_dms_principal)
    template = await repository.upsert_email_template(
        session,
        use_case=use_case,
        recipient_domain_pattern=domain.lower(),
        subject_template=payload.subject_template,
        body_template=payload.body_template,
    )
    await session.commit()
    return template


@app.delete("/email-templates/{template_id}", status_code=204)
async def delete_email_template(
    template_id: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Removes a configured row - the affected `(use_case, domain)`
    combination falls back to the existing hardcoded default in
    `consumer.py` again (see `resolve_template`), same "no row = fallback"
    principle as `ApprovalActionConfig`. Gated by `admin.notification_
    config` since Post-Roadmap Phase 38 Session 3, see `_require_
    notification_config_permission`."""
    await _require_notification_config_permission(x_dms_principal)
    try:
        await repository.delete_email_template(session, template_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
