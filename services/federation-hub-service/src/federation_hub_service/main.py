import asyncio
import hmac
import ipaddress
import json
import logging
import socket
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from urllib.parse import urlparse

import httpx
from dms_common import configure_logging
from dms_common.otel import setup_observability
from dms_common.shutdown import bounded_shutdown_step
from dms_common.version import component_version
from dms_db_base import build_engine, make_session_factory
from dms_metrics_client import (
    SensorConfigClient,
    bootstrap_http_sensors,
    metrics_payload,
    run_gauge_sampler_loop,
)
from dms_permission_client import PermissionServiceClient
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from federation_hub_service import metrics, repository
from federation_hub_service.crypto_utils import sign_body
from federation_hub_service.models import Base, Handover, Installation
from federation_hub_service.schemas import (
    CaCertificateOut,
    HandoverCreate,
    HandoverOut,
    HandoverResultSubmit,
    InstallationOut,
    InstallationRegister,
    PublicKeyOut,
    RevokeRequest,
    RotateKeyRequest,
)
from federation_hub_service.settings import Settings

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)


def _operator_key_valid(authorization: str) -> bool:
    """P62-S1: `hmac.compare_digest` instead of plain `!=` - both call sites
    below previously compared the bearer secret with `!=`, a
    variable-time comparison (theoretical timing-attack surface, no
    reported real-world exploit against this project). `not
    settings.hub_operator_key` is checked separately (fully locked with no
    key configured) rather than folded into the digest comparison itself -
    `compare_digest` on an empty expected value would still be constant-time
    but the "operator explicitly opted in" intent reads more clearly as its
    own check."""
    if not settings.hub_operator_key:
        return False
    return hmac.compare_digest(authorization, f"Bearer {settings.hub_operator_key}")


def _parse_body(model: type[BaseModel], body: bytes):
    """`request.body()` + manual `model_validate_json()` (instead of a typed
    FastAPI body parameter) is necessary so that the endpoints below can
    verify exactly the raw, signed bytes (P13-S4, ADR 0039) - however, unlike
    with an automatic body parameter, FastAPI does NOT automatically convert
    a `pydantic.ValidationError` raised this **manually** into a `422` (only
    its own `RequestValidationError`), so it is caught explicitly here."""
    try:
        return model.model_validate_json(body)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS federation"))
        await conn.run_sync(Base.metadata.create_all)
        # Ad-hoc schema extension (no Alembic in this early phase, see
        # CONTRIBUTING.md): `create_all` creates missing tables but does not
        # alter existing ones - `revoked_at`/`revoked_reason` were only added
        # in P13-S4 (ADR 0039). `api_key_hash` is removed in the same step
        # instead of being deliberately deferred (unlike the usual approach)
        # - the old API-key model is fully replaced here by
        # signature-based authentication, not phased out gradually across
        # multiple versions (no rolling-update scenario between old/new to
        # account for), and a remaining NOT-NULL column without a server
        # default would break every new insert that (rightly) no longer
        # populates it.
        await conn.execute(
            text(
                "ALTER TABLE federation.installation "
                "ADD COLUMN IF NOT EXISTS revoked_at TIMESTAMPTZ"
            )
        )
        await conn.execute(
            text("ALTER TABLE federation.installation ADD COLUMN IF NOT EXISTS revoked_reason TEXT")
        )
        await conn.execute(
            text("ALTER TABLE federation.installation DROP COLUMN IF EXISTS api_key_hash")
        )
        # Post-Roadmap Phase 20 Session 5 (ADR 0081): retry/backoff for the
        # initial handover delivery, analogous to the four other resilience
        # spots of this phase.
        await conn.execute(
            text(
                "ALTER TABLE federation.handover "
                "ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 0"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE federation.handover ADD COLUMN IF NOT EXISTS next_retry_at TIMESTAMPTZ"
            )
        )
        # Post-Roadmap Phase 21 Session 2 (ADR 0085): certificate layer on top
        # of the existing signature check, see models.py docstrings.
        await conn.execute(
            text(
                "ALTER TABLE federation.hub_identity "
                "ADD COLUMN IF NOT EXISTS ca_certificate_pem BYTEA"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE federation.installation ADD COLUMN IF NOT EXISTS certificate_pem TEXT"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE federation.installation "
                "ADD COLUMN IF NOT EXISTS certificate_not_after TIMESTAMPTZ"
            )
        )
        # Return-path retry (Phase 40 Session 3) - same ad-hoc migration
        # pattern as the forward-delivery `attempts`/`next_retry_at` above.
        await conn.execute(
            text(
                "ALTER TABLE federation.handover "
                "ADD COLUMN IF NOT EXISTS result_attempts INTEGER NOT NULL DEFAULT 0"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE federation.handover "
                "ADD COLUMN IF NOT EXISTS result_next_retry_at TIMESTAMPTZ"
            )
        )
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    async with app.state.session_factory() as session:
        identity = await repository.get_or_create_hub_identity(session)
        # Backfill migration (ADR 0085): installations registered before this
        # session don't yet have a certificate - caught up here once so that
        # `authenticate_signed_request`'s grandfathering exception isn't
        # relied upon permanently in practice.
        installations_without_certificate = await repository.list_installations_without_certificate(
            session
        )
        for installation in installations_without_certificate:
            await repository.issue_or_renew_installation_certificate(
                session,
                installation,
                ca_certificate_pem=identity.ca_certificate_pem,
                ca_private_key_pem=identity.private_key_pem,
            )
        await session.commit()
        app.state.hub_private_key_pem = identity.private_key_pem
        app.state.hub_public_key_pem = identity.public_key_pem
        app.state.hub_ca_certificate_pem = identity.ca_certificate_pem

    # A single shared client for all outgoing deliveries to installation
    # callback URLs - swappable in tests (`app.state.http_client =
    # httpx.AsyncClient(transport=httpx.ASGITransport(app=stub))`), so that a
    # handover round trip can be tested without a real network.
    app.state.http_client = httpx.AsyncClient(timeout=settings.hub_delivery_timeout_seconds)

    # Post-Roadmap Phase 20 Session 5 (ADR 0081): the end-to-end encrypted
    # payload is deliberately NEVER persisted in the `handover` table (see
    # `models.Handover` docstring, ADR 0028) - a payload that still needs to
    # be redelivered via retry instead lives in the separate
    # `handover_retry_payload` table (`models.HandoverRetryPayload`). Since
    # Post-Roadmap Phase 73 Session 3 (ADR 0213) this is persisted there
    # rather than in an in-process dict, so a hub restart during an open
    # retry window no longer loses the ability to automatically redeliver -
    # see `HandoverRetryPayload`'s docstring and
    # `docs/services/federation-hub-service.md` "Retry & Backoff".
    app.state.permission_client = (
        PermissionServiceClient(settings.permission_service_base_url)
        if settings.permission_service_base_url
        else None
    )
    retry_poll_task = asyncio.create_task(
        _handover_retry_poll_loop(
            app.state.session_factory,
            app.state.permission_client,
        )
    )
    cleanup_poll_task = asyncio.create_task(_handover_cleanup_poll_loop(app.state.session_factory))

    # Sensor concept (10.1, Phase 40 Session 4) - this service's first
    # sensors at all (`sensor_config_proxy`/`sensor_registry`/
    # `forward_retry_cache_gauge`/`result_retry_cache_gauge` are module-
    # level names, built by `bootstrap_http_sensors`/`metrics.
    # build_sensor_registry` right after `app = FastAPI(...)`). A fresh
    # `SensorConfigClient` per startup, bound into the module-level proxy
    # (`SensorConfigProxy`'s docstring: its httpx client can't outlive the
    # event loop it was first used on) - same pattern as every other
    # sensor-using service.
    app.state.sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await app.state.sensor_config_client.start()
    sensor_config_proxy.bind(app.state.sensor_config_client)
    app.state.sensor_registry = sensor_registry
    samplers = metrics.build_samplers(
        forward_retry_cache_gauge,
        result_retry_cache_gauge,
        app.state.session_factory,
    )
    sensor_sampler_task = asyncio.create_task(
        run_gauge_sampler_loop(samplers, interval_seconds=settings.sensor_sample_interval_seconds)
    )

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis, exc_info=True)

    yield

    sensor_sampler_task.cancel()
    await bounded_shutdown_step("task sensor_sampler_task", sensor_sampler_task)
    sensor_config_proxy.unbind()
    await bounded_shutdown_step(
        "app.state.sensor_config_client.stop", app.state.sensor_config_client.stop()
    )
    retry_poll_task.cancel()
    await bounded_shutdown_step("task retry_poll_task", retry_poll_task)
    cleanup_poll_task.cancel()
    await bounded_shutdown_step("task cleanup_poll_task", cleanup_poll_task)
    if app.state.permission_client is not None:
        await bounded_shutdown_step(
            "app.state.permission_client.close", app.state.permission_client.close()
        )
    await bounded_shutdown_step("app.state.http_client.aclose", app.state.http_client.aclose())
    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name,
    version=component_version("federation-hub-service"),
    lifespan=lifespan,
)
setup_observability(app, settings)

# Sensor concept (10.1, Phase 40 Session 4): must run at module level,
# right after `app` is constructed - see `bootstrap_http_sensors`'s
# docstring for why this can't move into `lifespan` (FastAPI forbids
# adding middleware once the app has started).
sensor_config_proxy, sensor_registry, _http_requests_sensor, _http_duration_sensor = (
    bootstrap_http_sensors(app, settings.service_name)
)
forward_retry_cache_gauge, result_retry_cache_gauge = metrics.build_sensor_registry(sensor_registry)

# Admin UI access (Phase 40 Session 3, see `settings.cors_allowed_origins`
# docstring) - this service is called directly by a browser (admin-ui),
# bypassing the gateway (which normally handles CORS for every other
# admin-ui-visible service), since it deliberately isn't registered with
# `registry-service` for the gateway to proxy to. Registered before the
# routes, same ordering rationale as `gateway-service`'s own
# `CORSMiddleware` registration (Starlette must intercept preflight
# OPTIONS requests before any route).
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


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "service": settings.service_name}


@app.get("/metrics")
def get_metrics() -> Response:
    body, content_type = metrics_payload(app.state.sensor_registry)
    return Response(content=body, media_type=content_type)


@app.get("/public-key", response_model=PublicKeyOut)
def get_public_key() -> PublicKeyOut:
    """Installations fetch this **once** during initial registration and
    cache the key locally (trust-on-first-use, see ADR 0028) - they use it to
    verify every subsequent delivery signed by the hub
    (``X-Federation-Hub-Signature``)."""
    return PublicKeyOut(public_key_pem=app.state.hub_public_key_pem.decode("utf-8"))


@app.get("/ca-certificate", response_model=CaCertificateOut)
def get_ca_certificate() -> CaCertificateOut:
    """Self-signed root CA certificate of the hub (Post-Roadmap Phase 21
    Session 2, ADR 0085) - installations can fetch and pin it on first
    contact, analogous to `GET /public-key` (trust-on-first-use,
    certificate-pinning equivalent), to locally validate installation
    certificates issued later by the hub. Purely informational for the hub
    itself - the actual certificate check happens server-side in
    `authenticate_signed_request`, not here."""
    return CaCertificateOut(ca_certificate_pem=app.state.hub_ca_certificate_pem.decode("utf-8"))


def _validate_callback_base_url(base_url: str) -> None:
    """SSRF guard (Phase 60 Session 1) - `callback_base_url` previously had
    no validation at all. Combined with self-registration requiring no
    admin approval (ADR 0039's own deliberate open-registration model -
    unrelated to this finding, not revisited here), an attacker could
    register an installation whose `callback_base_url` points at an
    internal-only target (e.g. a cloud metadata endpoint), then force the
    hub to make a server-side HTTP call there via `POST /handovers`
    delivery, using the (deliberately ungated, address-book-style)
    `GET /handovers/{id}` status field as a blind success/failure oracle.

    Deliberately NOT https-only and NOT a hard failure on unresolvable
    hostnames, unlike `migration_service.main._validate_peer_base_url`'s
    stricter design for a materially different real caller: this
    project's federation model has no TLS anywhere (message-level
    signing via ADR 0039's certificates instead), and this service's own
    extensive existing test suite deliberately registers with genuinely
    non-resolving RFC 2606 test domains (`*.test`/`*.invalid`) while
    mocking the actual delivery transport - rejecting those at
    registration time would defeat that established, deliberate
    convention. This still closes the literal, actually-exploitable shape
    the finding describes (a metadata/loopback/private IP given directly,
    or a hostname that DOES resolve to one) - a hostname that fails to
    resolve is simply allowed through unresolved.

    **Since Phase 78 Session 1 (gap-analysis round after Phase 77)**: also
    called again from `_deliver` immediately before every actual delivery
    attempt, not just once at registration time - closes the DNS-rebinding
    TOCTOU window a registration-time-only check left open. This matters
    more here than for migration-service's equivalent guard: a handover
    delivery can retry hours after registration (`_run_retry_tick`/
    `_run_result_retry_tick`'s poll loop), a much wider real-world window
    for an attacker to flip DNS than migration-service's near-immediate
    transfer-step calls."""
    parsed = urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(
            status_code=422, detail=f"callback_base_url {base_url!r} ist keine gültige http(s)-URL"
        )
    try:
        resolved_ips = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, None)}
    except OSError:
        return
    for ip_str in resolved_ips:
        ip = ipaddress.ip_address(ip_str)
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
                    f"callback_base_url {base_url!r} löst zu einer privaten/internen Adresse "
                    f"auf ({ip_str}) - nicht erlaubt"
                ),
            )


@app.post("/installations", response_model=InstallationOut, status_code=status.HTTP_201_CREATED)
async def register_installation(
    request: Request,
    x_installation_signature: str = Header(default="", alias="X-Installation-Signature"),
    session: AsyncSession = Depends(get_session),
) -> Installation:
    """Since P13-S4 (ADR 0039) secured cryptographically instead of via a
    shared API-key secret - `payload.public_key_pem` simultaneously serves as
    identity, `X-Installation-Signature` proves possession of the
    corresponding private key. Reads the raw body instead of a typed
    parameter so that exactly these bytes (not a separately re-serialized
    object) are verified - same principle as
    `workflow_service.main.federation_inbound`, just in the reverse
    direction. **Since Phase 60 Session 1**: `callback_base_url` validated
    via `_validate_callback_base_url` before signature verification even
    runs (cheap syntactic/DNS check first, avoids the more expensive
    cryptographic verification for an obviously-malformed target)."""
    body = await request.body()
    payload = _parse_body(InstallationRegister, body)
    _validate_callback_base_url(payload.callback_base_url)
    try:
        installation = await repository.register_or_update_installation(
            session, payload, raw_body=body, presented_signature=x_installation_signature
        )
    except repository.UnauthorizedError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    # Post-Roadmap Phase 21 Session 2 (ADR 0085): reissued both on initial
    # creation and on a regular re-registration (`public_key_pem` itself
    # doesn't change on a re-registration, see
    # `register_or_update_installation`, but a fresh certificate doesn't
    # hurt and keeps the validity period consistently up to date).
    await repository.issue_or_renew_installation_certificate(
        session,
        installation,
        ca_certificate_pem=app.state.hub_ca_certificate_pem,
        ca_private_key_pem=app.state.hub_private_key_pem,
    )
    await session.commit()
    return installation


@app.get("/installations", response_model=list[InstallationOut])
async def list_installations(
    limit: int = 100, offset: int = 0, session: AsyncSession = Depends(get_session)
) -> list[InstallationOut]:
    """The address book is deliberately readable without gating (per 7.4, a
    process designer only needs the public identifiers/display names to
    select a target) - analogous to `registry-service`'s open
    `GET /instances`. `limit`/`offset` since P62-S1 (previously fully
    unbounded)."""
    return await repository.list_installations(session, limit=limit, offset=offset)


@app.get("/installations/{installation_id}", response_model=InstallationOut)
async def get_installation(
    installation_id: str, session: AsyncSession = Depends(get_session)
) -> InstallationOut:
    """One installation by id (P84-S2), open like the list above. Callers
    that need a single, known installation (a federated task's target, a
    handover's origin, a signed request's caller) used to fetch the list
    and search it - but the list is paged (default 100, ordered by id), so
    on a hub with more installations some targets were never found. That
    also made workflow-service's federation test flaky in full runs."""
    installation = await repository.get_installation(session, installation_id)
    if installation is None:
        raise HTTPException(
            status_code=404, detail=f"installation_id {installation_id!r} unbekannt"
        )
    return installation


@app.delete("/installations/{installation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deregister_installation(
    installation_id: str,
    x_installation_signature: str = Header(default="", alias="X-Installation-Signature"),
    session: AsyncSession = Depends(get_session),
) -> None:
    try:
        await repository.deregister_installation(
            session, installation_id, presented_signature=x_installation_signature
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.UnauthorizedError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    await session.commit()


@app.post("/installations/{installation_id}/rotate-key", response_model=InstallationOut)
async def rotate_installation_key(
    installation_id: str,
    request: Request,
    x_installation_signature: str = Header(default="", alias="X-Installation-Signature"),
    session: AsyncSession = Depends(get_session),
) -> Installation:
    """Controlled key rotation (P13-S4, ADR 0039) - the request body
    (``{"new_public_key_pem": ...}``) must be signed with the still
    **current** private key, see `repository.rotate_installation_key`."""
    body = await request.body()
    payload = _parse_body(RotateKeyRequest, body)
    try:
        installation = await repository.rotate_installation_key(
            session,
            installation_id,
            raw_body=body,
            new_public_key_pem=payload.new_public_key_pem,
            presented_signature=x_installation_signature,
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.UnauthorizedError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    # Post-Roadmap Phase 21 Session 2 (ADR 0085): MUST be reissued - the
    # previous certificate bound the now-replaced old key.
    await repository.issue_or_renew_installation_certificate(
        session,
        installation,
        ca_certificate_pem=app.state.hub_ca_certificate_pem,
        ca_private_key_pem=app.state.hub_private_key_pem,
    )
    await session.commit()
    return installation


@app.post("/installations/{installation_id}/revoke", response_model=InstallationOut)
async def revoke_installation(
    installation_id: str,
    payload: RevokeRequest,
    authorization: str = Header(default="", alias="Authorization"),
    session: AsyncSession = Depends(get_session),
) -> Installation:
    """Operator action (P13-S4, ADR 0039 "Revocation") - gated via
    `settings.hub_operator_key`, not via the signature of the affected
    installation (which could be compromised, see `repository.
    revoke_installation`). Fully locked (`403`) without a configured
    `hub_operator_key` - a hub operator must deliberately enable
    revocation."""
    if not _operator_key_valid(authorization):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Fehlender oder ungültiger Hub-Operator-Schlüssel",
        )
    try:
        installation = await repository.revoke_installation(
            session, installation_id, reason=payload.reason
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    return installation


async def _deliver(url: str, body: dict) -> bool:
    """Sends ``body`` as a JSON request signed by the hub to ``url`` - the
    exact, sent bytes are signed (not a separately re-serialized object), so
    the receiving side can verify over exactly these bytes. Network
    errors/non-2xx responses count as a failed delivery but do not raise an
    exception - the caller decides the handover status based on the return
    value. **Since Phase 78 Session 1**: re-runs `_validate_callback_base_url`
    against `url` right before the actual call, on every one of the 6 call
    sites (immediate delivery + both retry-tick loops, forward and result
    legs) - see that function's own docstring for why a registration-time-
    only check left a real DNS-rebinding TOCTOU window open. An SSRF-guard
    rejection here is treated exactly like any other delivery failure
    (`HTTPException` caught, `False` returned) - the existing retry/
    exhaustion machinery already handles "this target couldn't be reached"
    correctly, no new status/handling needed."""
    try:
        _validate_callback_base_url(url)
    except HTTPException:
        logger.warning("federation_delivery_rejected_ssrf_guard", extra={"url": url})
        return False
    raw = json.dumps(body).encode("utf-8")
    signature = sign_body(app.state.hub_private_key_pem, raw)
    try:
        response = await app.state.http_client.post(
            url,
            content=raw,
            headers={
                "Content-Type": "application/json",
                "X-Federation-Hub-Signature": signature,
            },
        )
        return response.is_success
    except httpx.HTTPError:
        logger.warning("federation_delivery_failed", extra={"url": url})
        return False


async def _run_retry_tick(session_factory) -> None:
    """A single pass over the due handover retry attempts - factored out of
    `_handover_retry_poll_loop` so that a tick is independently testable
    (same pattern as notification-service's `_run_retry_tick`, ADR 0079)."""
    async with session_factory() as session:
        due = await repository.list_due_for_retry(session)
    for stale in due:
        async with session_factory() as session:
            handover = await session.get(Handover, stale.id)
            if handover is None or handover.status != "pending_retry":
                continue  # handled differently in the meantime (e.g. manual retry)
            cached = await repository.get_pending_payload(session, handover.id, leg="forward")
            if cached is None:
                logger.warning(
                    "federation_handover_retry_payload_lost", extra={"handover_id": handover.id}
                )
                handover.status = "delivery_failed"
                handover.next_retry_at = None
                await session.commit()
                continue
            to_installation = await session.get(Installation, handover.to_installation_id)
            delivered = False
            if to_installation is not None:
                delivered = await _deliver(
                    to_installation.callback_base_url.rstrip("/") + "/federation/inbound", cached
                )
            await repository.mark_handover_delivered(
                session,
                handover,
                success=delivered,
                max_attempts=settings.max_handover_delivery_attempts,
            )
            # ONLY remove on success - stays in the cache even after
            # exhaustion (`delivery_failed`), otherwise the cache entry would
            # be gone exactly at the moment `POST .../retry` could first use
            # it (both transitions happen in the same tick).
            if delivered:
                await repository.delete_pending_payload(session, handover.id, leg="forward")
            await session.commit()


async def _run_result_retry_tick(session_factory) -> None:
    """Return-path counterpart of `_run_retry_tick` (Phase 40 Session 3) -
    same shape exactly, but retries the hub's outbound delivery to
    `from_installation_id` (the handover's origin) inside
    `submit_handover_result`, not the forward delivery to
    `to_installation_id`."""
    async with session_factory() as session:
        due = await repository.list_due_for_result_retry(session)
    for stale in due:
        async with session_factory() as session:
            handover = await session.get(Handover, stale.id)
            if handover is None or handover.status != "result_pending_retry":
                continue  # handled differently in the meantime (e.g. manual retry)
            cached = await repository.get_pending_payload(session, handover.id, leg="result")
            if cached is None:
                logger.warning(
                    "federation_handover_result_retry_payload_lost",
                    extra={"handover_id": handover.id},
                )
                handover.status = "result_delivery_failed"
                handover.result_next_retry_at = None
                handover.completed_at = datetime.now(UTC)
                await session.commit()
                continue
            origin = await session.get(Installation, handover.from_installation_id)
            delivered = False
            if origin is not None:
                delivered = await _deliver(
                    origin.callback_base_url.rstrip("/") + "/federation/inbound-result", cached
                )
            await repository.mark_handover_result_delivered(
                session,
                handover,
                success=delivered,
                max_attempts=settings.max_handover_delivery_attempts,
            )
            if delivered:
                await repository.delete_pending_payload(session, handover.id, leg="result")
            await session.commit()


async def _handover_retry_poll_loop(
    session_factory,
    permission_client: PermissionServiceClient | None,
) -> None:
    """Retries failed initial handover deliveries (Post-Roadmap Phase 20
    Session 5, ADR 0081) - the first delivery attempt deliberately stays
    synchronous in `POST /handovers` (fast response in the normal case), only
    the RETRY runs asynchronously in this dedicated poll loop. Same idiom as
    notification-service's `_notification_retry_poll_loop` (ADR 0079). Since
    Phase 40 Session 3, the same loop/interval also drives the return path's
    retry tick - one poll loop, two independent legs, rather than a second
    `asyncio.create_task`/lifespan-managed loop for a symmetric concern.

    Since Post-Roadmap Phase 44 Session 3 (4.8, ADR 0164): skips the whole
    tick (both legs) while `permission_client` is configured AND reports
    maintenance mode active - see `Settings.permission_service_base_url`'s
    own docstring for why this is optional/unset by default, unlike every
    other Category B poll loop this ADR's rollout touches. The check gets
    its own try/except, failing OPEN (proceeds with the tick) on error -
    this loop has no single enclosing `try` (two independent legs, each
    isolated on its own), and unwrapped, a transient `permission-service`
    error would otherwise kill the whole background task outright."""
    while True:
        if permission_client is not None:
            try:
                skip_tick = await permission_client.is_maintenance_active()
            except Exception:
                logger.exception(
                    "Wartungsmodus-Check fehlgeschlagen - Tick wird trotzdem ausgefuehrt."
                )
                skip_tick = False
            if skip_tick:
                await asyncio.sleep(settings.handover_retry_poll_interval_seconds)
                continue
        try:
            await _run_retry_tick(session_factory)
        except Exception:
            logger.exception(
                "Federation-Handover-Retry-Poll-Tick fehlgeschlagen - "
                "wird beim naechsten Tick erneut versucht."
            )
        try:
            await _run_result_retry_tick(session_factory)
        except Exception:
            logger.exception(
                "Federation-Handover-Result-Retry-Poll-Tick fehlgeschlagen - "
                "wird beim naechsten Tick erneut versucht."
            )
        await asyncio.sleep(settings.handover_retry_poll_interval_seconds)


async def _handover_cleanup_poll_loop(session_factory) -> None:
    """Periodic cleanup of terminal-status `handover` rows (P63-S2) - same
    poll-loop idiom as `registry-service`'s equivalent
    (`_cleanup_poll_loop`, Phase 58 Session 2). Unlike that one, this uses
    a plain bulk `DELETE` (`repository.purge_stale_handovers`) rather than
    reusing a single-row deletion function - there is no existing
    per-handover lifecycle event this needs to preserve by going row by
    row. An error in one tick doesn't abort the loop."""
    while True:
        try:
            async with session_factory() as session:
                deleted = await repository.purge_stale_handovers(
                    session, cleanup_after_seconds=settings.handover_cleanup_after_seconds
                )
                await session.commit()
                if deleted:
                    logger.info("handover_cleanup_purged_rows count=%d", deleted)
        except Exception:
            logger.exception(
                "Handover-Cleanup-Poll-Tick fehlgeschlagen - "
                "wird beim naechsten Tick erneut versucht."
            )
        await asyncio.sleep(settings.handover_cleanup_poll_interval_seconds)


async def _authenticate(
    session: AsyncSession, *, installation_id: str, body: bytes, signature: str
) -> Installation:
    try:
        return await repository.authenticate_signed_request(
            session,
            installation_id=installation_id,
            body=body,
            signature=signature,
            hub_ca_certificate_pem=app.state.hub_ca_certificate_pem,
        )
    except repository.UnauthorizedError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc


@app.post("/handovers", response_model=HandoverOut, status_code=status.HTTP_201_CREATED)
async def create_handover(
    request: Request,
    x_installation_id: str = Header(default="", alias="X-Installation-Id"),
    x_installation_signature: str = Header(default="", alias="X-Installation-Signature"),
    session: AsyncSession = Depends(get_session),
) -> HandoverOut:
    body = await request.body()
    from_installation = await _authenticate(
        session, installation_id=x_installation_id, body=body, signature=x_installation_signature
    )
    payload = _parse_body(HandoverCreate, body)
    if len(payload.encrypted_payload) > settings.max_handover_payload_chars:
        raise HTTPException(
            status_code=413,
            detail=(
                f"encrypted_payload zu groß ({len(payload.encrypted_payload)} Zeichen, "
                f"Limit {settings.max_handover_payload_chars})"
            ),
        )
    to_installation = await session.get(Installation, payload.to_installation_id)
    if to_installation is None:
        raise HTTPException(
            status_code=404, detail=f"to_installation_id {payload.to_installation_id!r} unbekannt"
        )
    if to_installation.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"to_installation_id {payload.to_installation_id!r} wurde widerrufen",
        )
    if not repository.is_version_compatible(from_installation, to_installation):
        raise HTTPException(
            status_code=409,
            detail=(
                f"Versionen nicht kompatibel: {from_installation.id!r} "
                f"({from_installation.version}, min. Peer "
                f"{from_installation.min_compatible_peer_version}) <-> "
                f"{to_installation.id!r} ({to_installation.version}, "
                f"min. Peer {to_installation.min_compatible_peer_version})"
            ),
        )
    # P63-S2: `supported_process_types` was previously stored at
    # registration but never checked - a handover of an undeclared type
    # succeeded at the hub and only failed downstream once the target
    # installation itself rejected it. An empty list (the default, and
    # still every real installation's actual state today - nothing sets
    # this field yet) means "no restriction declared", not "accepts
    # nothing" - otherwise this check would reject every handover that
    # exists in practice. `supported_document_types` is deliberately NOT
    # checked here alongside it: `encrypted_payload` is end-to-end
    # encrypted (ADR 0028, "the hub never sees content") and
    # `HandoverCreate` has no document-type field at all - there is
    # nothing for the hub to compare it against without breaking that
    # design, not an oversight.
    if (
        to_installation.supported_process_types
        and payload.process_type not in to_installation.supported_process_types
    ):
        raise HTTPException(
            status_code=422,
            detail=(
                f"process_type {payload.process_type!r} wird von "
                f"to_installation_id {payload.to_installation_id!r} nicht unterstützt "
                f"(deklariert: {to_installation.supported_process_types})"
            ),
        )

    handover = await repository.create_handover(
        session,
        handover_id=payload.handover_id,
        from_installation_id=from_installation.id,
        to_installation_id=to_installation.id,
        process_type=payload.process_type,
    )
    # Must be committed before delivery: the target installation can call
    # back synchronously into the same hub while processing
    # `/federation/inbound` (e.g. a `federated_return` task that immediately
    # calls `POST /handovers/{id}/result`, see ADR 0028 "self-loopback").
    # This nested call runs in its own DB transaction and would otherwise not
    # yet see the handover row (Postgres transaction isolation) - a
    # `GET`/`POST .../result` on a handover that hasn't been committed yet
    # would otherwise reproducibly fail with 404.
    await session.commit()

    delivery_body = {
        "handover_id": handover.id,
        "from_installation_id": from_installation.id,
        "process_type": payload.process_type,
        "encrypted_payload": payload.encrypted_payload,
    }
    delivered = await _deliver(
        to_installation.callback_base_url.rstrip("/") + "/federation/inbound", delivery_body
    )
    await repository.mark_handover_delivered(
        session, handover, success=delivered, max_attempts=settings.max_handover_delivery_attempts
    )
    if not delivered:
        # Stays in the cache even after exhaustion (`delivery_failed`) - a
        # manual `POST .../retry` needs it precisely then. Only a
        # SUCCESSFUL attempt (here or later in the poll loop/retry endpoint)
        # removes the entry again. Persisted (ADR 0213) rather than kept
        # only in process memory (ADR 0028, ADR 0081) - see `lifespan`'s
        # comment.
        await repository.save_pending_payload(
            session, handover.id, leg="forward", payload=delivery_body
        )
    await session.commit()
    return handover


@app.post("/handovers/{handover_id}/result", response_model=HandoverOut)
async def submit_handover_result(
    handover_id: str,
    request: Request,
    x_installation_id: str = Header(default="", alias="X-Installation-Id"),
    x_installation_signature: str = Header(default="", alias="X-Installation-Signature"),
    session: AsyncSession = Depends(get_session),
) -> HandoverOut:
    body = await request.body()
    caller = await _authenticate(
        session, installation_id=x_installation_id, body=body, signature=x_installation_signature
    )
    payload = _parse_body(HandoverResultSubmit, body)
    if len(payload.encrypted_result) > settings.max_handover_payload_chars:
        raise HTTPException(
            status_code=413,
            detail=(
                f"encrypted_result zu groß ({len(payload.encrypted_result)} Zeichen, "
                f"Limit {settings.max_handover_payload_chars})"
            ),
        )
    try:
        handover = await repository.get_handover(session, handover_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if handover.to_installation_id != caller.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Nur die Zielinstallation dieses Handover darf ein Ergebnis zurückmelden",
        )

    result_body = {
        "handover_id": handover.id,
        "outcome": payload.outcome,
        "encrypted_result": payload.encrypted_result,
    }
    origin = await session.get(Installation, handover.from_installation_id)
    delivered = origin is not None and await _deliver(
        origin.callback_base_url.rstrip("/") + "/federation/inbound-result", result_body
    )
    await repository.mark_handover_result_delivered(
        session, handover, success=delivered, max_attempts=settings.max_handover_delivery_attempts
    )
    if not delivered:
        # Same retry-cache principle as the forward-delivery leg in
        # `create_handover` (Phase 40 Session 3) - stays cached even after
        # exhaustion (`result_delivery_failed`), a manual `POST .../retry`
        # needs it precisely then. Persisted (ADR 0213), see `create_handover`.
        await repository.save_pending_payload(
            session, handover.id, leg="result", payload=result_body
        )
    await session.commit()
    return handover


@app.get("/handovers", response_model=list[HandoverOut])
async def list_handovers(
    status: str | None = None,
    limit: int = 100,
    offset: int = 0,
    session: AsyncSession = Depends(get_session),
) -> list[HandoverOut]:
    """Collection endpoint (Phase 40 Session 3) - previously only a
    single-``id`` `GET` existed. Basis for the admin UI's failure-
    visibility view (``?status=delivery_failed``/``?status=
    result_delivery_failed``), analogous to `rendering-service`/
    `ocr-service`/`notification-service`'s equivalent list-with-status-
    filter endpoints. Deliberately ungated, same rationale as
    `GET /installations` (7.4: metadata, not content). `limit`/`offset`
    since P62-S1 (previously fully unbounded)."""
    return await repository.list_handovers(session, status=status, limit=limit, offset=offset)


@app.get("/handovers/{handover_id}", response_model=HandoverOut)
async def get_handover(
    handover_id: str, session: AsyncSession = Depends(get_session)
) -> HandoverOut:
    try:
        return await repository.get_handover(session, handover_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


async def _retry_forward_delivery(session: AsyncSession, handover: Handover) -> None:
    """Forward-delivery leg of a manual retry (Post-Roadmap Phase 20
    Session 5, ADR 0081) - `retry_handover` dispatches here for
    `delivery_failed`. MUST reset `attempts`/`next_retry_at` BEFORE the new
    attempt (`repository.reset_for_retry`) - see ADR 0080 "Consequences"
    for the bug this guards against."""
    cached = await repository.get_pending_payload(session, handover.id, leg="forward")
    if cached is None:
        raise HTTPException(
            status_code=409,
            detail=(
                "Verschlüsselter Payload ist nicht (mehr) im Hub gespeichert - "
                "die Absenderinstallation muss einen neuen Handover mit neuer "
                "handover_id einreichen"
            ),
        )
    await repository.reset_for_retry(session, handover)
    await session.commit()

    to_installation = await session.get(Installation, handover.to_installation_id)
    delivered = False
    if to_installation is not None:
        delivered = await _deliver(
            to_installation.callback_base_url.rstrip("/") + "/federation/inbound", cached
        )
    await repository.mark_handover_delivered(
        session, handover, success=delivered, max_attempts=settings.max_handover_delivery_attempts
    )
    # Only remove on success - stays in the cache on renewed failure, so a
    # further manual retry (or a poll loop resumed in the meantime, if
    # attempts hadn't been exhausted yet) can still use it.
    if delivered:
        await repository.delete_pending_payload(session, handover.id, leg="forward")
    await session.commit()


async def _retry_result_delivery(session: AsyncSession, handover: Handover) -> None:
    """Return-path counterpart (Phase 40 Session 3) - `retry_handover`
    dispatches here for `result_delivery_failed`, mirroring
    `_retry_forward_delivery` exactly but for the hub's outbound delivery
    to `from_installation_id`."""
    cached = await repository.get_pending_payload(session, handover.id, leg="result")
    if cached is None:
        raise HTTPException(
            status_code=409,
            detail=(
                "Verschlüsselter Ergebnis-Payload ist nicht (mehr) im Hub gespeichert - "
                "die Zielinstallation muss das Ergebnis erneut über "
                "POST /handovers/{id}/result einreichen"
            ),
        )
    await repository.reset_for_result_retry(session, handover)
    await session.commit()

    origin = await session.get(Installation, handover.from_installation_id)
    delivered = False
    if origin is not None:
        delivered = await _deliver(
            origin.callback_base_url.rstrip("/") + "/federation/inbound-result", cached
        )
    await repository.mark_handover_result_delivered(
        session, handover, success=delivered, max_attempts=settings.max_handover_delivery_attempts
    )
    if delivered:
        await repository.delete_pending_payload(session, handover.id, leg="result")
    await session.commit()


@app.post("/handovers/{handover_id}/retry", response_model=HandoverOut)
async def retry_handover(
    handover_id: str,
    authorization: str = Header(default="", alias="Authorization"),
    session: AsyncSession = Depends(get_session),
) -> HandoverOut:
    """Manual restart of a permanently failed handover (Post-Roadmap Phase 20
    Session 5, ADR 0081; extended Phase 40 Session 3 to also cover the
    return path) - dispatches on the handover's CURRENT status so the admin
    UI can call this single endpoint uniformly regardless of which of the
    two independent legs failed (409 for any other status). Makes a new
    synchronous delivery attempt immediately instead of waiting for the next
    poll tick, same pattern as ocr-/rendering-service (ADR 0080). Since
    Post-Roadmap Phase 73 Session 3 (ADR 0213) the relevant encrypted
    payload is persisted (`handover_retry_payload`) rather than kept only in
    the hub's process memory, so this now also works across a hub restart -
    the 409 below is only reached for a genuinely missing/corrupted row
    (should not happen in practice), not merely "hub was restarted".

    Gated via the same `settings.hub_operator_key` bearer secret as
    `POST /installations/{id}/revoke` (Post-Roadmap Phase 44 Session 1,
    ADR 0162) rather than a second, dedicated key - this is a real mutating
    action reachable by anyone who can reach this service's network address,
    and this service has no admin-JWT/capability model of its own to check
    against instead (see `docs/services/federation-hub-service.md`)."""
    if not _operator_key_valid(authorization):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Fehlender oder ungültiger Hub-Operator-Schlüssel",
        )
    try:
        handover = await repository.get_handover(session, handover_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if handover.status == "delivery_failed":
        await _retry_forward_delivery(session, handover)
    elif handover.status == "result_delivery_failed":
        await _retry_result_delivery(session, handover)
    else:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Handover hat Status {handover.status!r}, nur 'delivery_failed' "
                "oder 'result_delivery_failed' kann erneut versucht werden"
            ),
        )
    return handover
