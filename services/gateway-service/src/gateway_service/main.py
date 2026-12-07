import base64
import binascii
import hashlib
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from dms_auth_client import (
    InvalidTokenError,
    MultiIssuerTokenValidator,
    TokenValidator,
    keycloak_validators,
    token_roles,
)
from dms_common import configure_logging
from dms_common.otel import setup_observability
from dms_common.shutdown import bounded_shutdown_step
from dms_common.version import component_version
from dms_metrics_client import (
    SensorConfigClient,
    SensorSpec,
    bootstrap_http_sensors,
    http_sensor_declarations,
    metrics_payload,
)
from dms_registry_client import maybe_start_registration
from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

from gateway_service import contract as api_contract
from gateway_service.rate_limiter import RateLimiter
from gateway_service.settings import Settings
from gateway_service.upstream import (
    InstanceResolver,
    MaintenanceStateClient,
    UpstreamBulkhead,
    UpstreamBusyError,
    filter_headers,
    parse_limits,
)

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)

_PROXY_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]


# Auth decoupling from Keycloak (Phase 18, ADR 0063): must exactly match
# `auth_service.local_token_issuer.LOCAL_ISSUER`. Deliberately duplicated as
# its own string instead of a new shared-lib constant - no `libs/` package
# knows this value yet, `gateway-service` (like every other service)
# doesn't import any code from `auth-service` itself anyway.
_LOCAL_TOKEN_ISSUER = "dms-auth-service-local"


def _token_roles(claims: dict) -> list[str]:
    """Roles for X-DMS-Roles. On a shared realm (P105-S43, ADR 0288) a
    Keycloak token's roles are this tenant's client roles; this
    installation's own local tokens keep theirs."""
    tenant_client = (
        settings.keycloak_client_id
        if settings.keycloak_tenant and claims.get("iss") != _LOCAL_TOKEN_ISSUER
        else None
    )
    return token_roles(claims, tenant_client)


def _brokered_person(claims: dict) -> bool:
    """A Keycloak token of a person brokered from the platform (claim
    `og_external`, P105-S50); this installation's own guest tokens are
    local and never carry it."""
    if claims.get("iss") == _LOCAL_TOKEN_ISSUER:
        return False
    value = claims.get("og_external")
    if isinstance(value, list):
        value = value[0] if value else None
    return str(value).lower() == "true"


def _build_token_validator(settings: Settings) -> MultiIssuerTokenValidator:
    # Since P105-S10 also the realm's public issuer: tokens from a browser
    # redirect (SSO, SAML brokering) carry the address the browser used.
    keycloak = keycloak_validators(
        settings.keycloak_base_url,
        settings.keycloak_realm,
        settings.keycloak_client_id,
        settings.keycloak_public_base_url,
        tenant=settings.keycloak_tenant or None,
    )
    local_validator = TokenValidator(
        issuer=_LOCAL_TOKEN_ISSUER,
        audience=settings.keycloak_client_id,
        jwks_url=f"{settings.auth_service_base_url}/.well-known/jwks.json",
    )
    return MultiIssuerTokenValidator([*keycloak, local_validator])


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    # The gateway's own lookups on a small pool of their own (P95-S1a).
    control_client = httpx.AsyncClient(
        timeout=settings.control_timeout_seconds,
        limits=httpx.Limits(
            max_connections=settings.control_pool_max_connections,
            max_keepalive_connections=settings.control_pool_max_connections,
        ),
    )
    app.state.control_client = control_client
    # Proxied traffic: one pool and one concurrency share per service type.
    app.state.upstream_bulkhead = UpstreamBulkhead(
        default_limit=settings.upstream_max_concurrency_default,
        limits=parse_limits(settings.upstream_max_concurrency),
        wait_seconds=settings.upstream_queue_wait_seconds,
        timeout_seconds=settings.upstream_timeout_seconds,
        on_refused=lambda service: _upstream_refused.inc(upstream=service),
    )
    app.state.instance_resolver = InstanceResolver(
        client=control_client,
        registry_base_url=settings.registry_service_base_url,
        cache_ttl_seconds=settings.instance_cache_ttl_seconds,
    )
    app.state.rate_limiter = RateLimiter(
        redis_url=settings.redis_url,
        max_requests=settings.rate_limit_max_requests,
        window_seconds=settings.rate_limit_window_seconds,
    )
    app.state.maintenance_state = MaintenanceStateClient(
        client=control_client,
        resolver=app.state.instance_resolver,
        cache_ttl_seconds=settings.maintenance_cache_ttl_seconds,
    )
    # On app.state instead of a module constant, so tests can inject an
    # instance that validates against local test keys, without needing a
    # real Keycloak (analogous to libs/dms-auth-client/tests).
    app.state.token_validator = _build_token_validator(settings)

    # Sensor concept (10.1, full rollout): a fresh `SensorConfigClient` per
    # startup, bound into the module-level `sensor_config_proxy` (its httpx
    # client can't outlive the event loop it was first used on, see
    # `SensorConfigProxy`'s docstring) - not a module-level client itself.
    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    # Self-registration (3.2a), new for gateway-service (10.1 full rollout):
    # unlike every other service, nothing needs to *discover* the gateway
    # (it's the fixed entry point everything else talks through, not a
    # load-balanced backend) - this exists purely so monitoring-service's
    # scrape-proxy can find and scrape this instance's new `/metrics`
    # endpoint. Fails open (returns None, no registration attempted) unless
    # both `registry_service_base_url`/`self_address` are configured, same
    # as every other service.
    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("gateway-service"),
        sensors=[
            *http_sensor_declarations(),
            UPSTREAM_IN_USE.as_dict(),
            UPSTREAM_REFUSED.as_dict(),
        ],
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
    await bounded_shutdown_step("upstream_bulkhead.aclose", app.state.upstream_bulkhead.aclose())
    await bounded_shutdown_step("control_client.aclose", control_client.aclose())


app = FastAPI(
    title=settings.service_name, version=component_version("gateway-service"), lifespan=lifespan
)
setup_observability(app, settings)

# Sensor concept (10.1, full rollout): must run at module level, right
# after `app` is constructed - see bootstrap_http_sensors's docstring
# for why this can't move into `lifespan` (FastAPI forbids adding
# middleware once the app has started).
sensor_config_proxy, sensor_registry, _http_requests_sensor, _http_duration_sensor = (
    bootstrap_http_sensors(app, settings.service_name)
)

# Bulkhead per upstream service type (P95-S1a, ADR 0262).
UPSTREAM_IN_USE = SensorSpec(
    name="gateway.upstream.in_use",
    group="performance",
    cost=1,
    description="Laufende Weiterleitungen je Zieldienst (Anteil am Bulkhead)",
)
UPSTREAM_REFUSED = SensorSpec(
    name="gateway.upstream.refused",
    group="reliability",
    cost=1,
    description="Abgewiesene Weiterleitungen je Zieldienst (Anteil ausgeschöpft, 503)",
)
# Label `upstream`, not `service`: monitoring-service's scrape proxy sets
# `service` itself (to the scraped service) and would overwrite it.
_upstream_in_use = sensor_registry.gauge(UPSTREAM_IN_USE, labelnames=("upstream",))
_upstream_refused = sensor_registry.counter(UPSTREAM_REFUSED, labelnames=("upstream",))

# Must be registered before the routes, so Starlette intercepts preflight
# OPTIONS requests before they would hit the generic proxy route (OPTIONS
# is not even registered as a method there).
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=False,
    # Response headers the frontends read (P102-S6, ADR 0277): the size of a
    # form-letter series and the fields a letter had no value for.
    # P105-S29 (ADR 0287): deprecation of a public operation.
    expose_headers=[
        "X-Form-Letter-Count",
        "X-Form-Letter-Missing",
        "X-Form-Letter-Pages",
        "Deprecation",
        "Sunset",
        "Link",
    ],
)


_contract_cache: dict = {}


def _contract() -> tuple[dict | None, list]:
    """The published contract and its deprecated operations, read once."""
    if "contract" not in _contract_cache:
        loaded = api_contract.load(settings.api_contract_path)
        _contract_cache["contract"] = loaded
        _contract_cache["deprecations"] = api_contract.deprecations(loaded)
    return _contract_cache["contract"], _contract_cache["deprecations"]


@app.get("/api/openapi.json", include_in_schema=False)
def published_contract() -> Response:
    """OG Doc's published API contract (P105-S29, ADR 0287 Decision 2): the
    public and beta operations of every service, as OpenAPI 3.1. Public, so
    a Fachverfahren can read it before it has credentials."""
    contract, _ = _contract()
    if contract is None:
        raise HTTPException(status_code=404, detail="API-Vertrag nicht enthalten")
    return JSONResponse(contract, headers={"Cache-Control": "public, max-age=300"})


@app.get("/api/docs", include_in_schema=False, response_class=HTMLResponse)
def published_docs() -> HTMLResponse:
    """The contract as a readable, accessible reference, rendered here."""
    contract, _ = _contract()
    return HTMLResponse(api_contract.render_docs(contract))


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "service": settings.service_name}


@app.get("/metrics")
def get_metrics() -> Response:
    body, content_type = metrics_payload(app.state.sensor_registry)
    return Response(content=body, media_type=content_type)


def _integration_rate_limit(value: object) -> int | None:
    """The per-minute limit a Fachverfahren's token carries, scaled to the
    configured window; `None` (the default limit) when absent or invalid."""
    try:
        per_minute = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if per_minute <= 0:
        return None
    return max(1, round(per_minute * settings.rate_limit_window_seconds / 60))


_BASIC_CHALLENGE = 'Basic realm="OG Doc", charset="UTF-8"'
_basic_tokens: dict[str, tuple[float, str]] = {}


def _basic_route(route_key: str) -> bool:
    return any(route_key.startswith(prefix) for prefix in settings.basic_auth_routes)


def _unauthorized_basic(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": f"{_BASIC_CHALLENGE}, Bearer"},
    )


async def _exchange_basic(request: Request, authorization: str, client_host: str) -> str:
    """Basic credentials -> an access token via auth-service `POST /login`
    (which runs the client-credentials grant for a `fv-…` id, P105-S28).
    Cached by a hash of the header for less than the token's lifetime."""
    cache_key = hashlib.sha256(authorization.encode()).hexdigest()
    now = time.monotonic()
    cached = _basic_tokens.get(cache_key)
    if cached is not None and cached[0] > now:
        return cached[1]
    if not await request.app.state.rate_limiter.allow(
        f"basic-auth:{client_host}", settings.basic_auth_max_attempts
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Zu viele Anmeldeversuche"
        )
    try:
        decoded = base64.b64decode(authorization.split(" ", 1)[1].strip(), validate=True)
        username, _, password = decoded.decode("utf-8").partition(":")
    except (binascii.Error, UnicodeDecodeError, IndexError) as exc:
        raise _unauthorized_basic("Ungültige Basic-Anmeldedaten") from exc
    if not username or not password:
        raise _unauthorized_basic("Ungültige Basic-Anmeldedaten")
    try:
        response = await request.app.state.control_client.post(
            f"{settings.auth_service_base_url}/login",
            json={"username": username, "password": password},
            headers={"X-DMS-Client-IP": client_host},
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Anmeldung nicht erreichbar"
        ) from exc
    if response.status_code != 200:
        raise _unauthorized_basic("Anmeldung fehlgeschlagen")
    body = response.json()
    token = body.get("access_token") or ""
    if not token:
        raise _unauthorized_basic("Anmeldung fehlgeschlagen")
    lifetime = float(body.get("expires_in") or 300)
    ttl = max(0.0, min(settings.basic_auth_cache_seconds, lifetime - 30))
    if len(_basic_tokens) > 10000:
        _basic_tokens.clear()
    _basic_tokens[cache_key] = (now + ttl, token)
    return token


def _extract_bearer_token(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Fehlender Bearer-Token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return authorization.split(" ", 1)[1]


_IDEMPOTENT = {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}


def _retryable(exc: httpx.HTTPError | None, response: httpx.Response | None, method: str) -> bool:
    """Whether a failed upstream call may go to another instance (P105-S64,
    found in the kind rehearsal of a rolling upgrade): a refused or timed-out
    connection never reached the service, so any request is safe to send
    again; an error the mesh's proxy produced itself (`l5d-proxy-error`, e.g.
    the 504 after its 3 s fail-fast towards a pod that is gone) only for
    idempotent methods, since the proxy may have passed the request on."""
    if exc is not None:
        return isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout)
    return (
        response is not None
        and response.status_code in (502, 503, 504)
        and "l5d-proxy-error" in response.headers
        and method in _IDEMPOTENT
    )


async def _forward_with_one_retry(
    resolver: InstanceResolver,
    upstream_client: httpx.AsyncClient,
    service_type: str,
    instances: list[dict],
    request: Request,
    path: str,
    headers: dict[str, str],
    body: bytes,
) -> httpx.Response:
    """Sends the request to an instance; if that instance is going away
    (`_retryable`), forgets the cached instances and tries once more on
    another one the registry still lists - a rolling update then costs no
    failed request even while the gateway's cache still names the old pod."""
    tried: set[str] = set()
    for attempt in (1, 2):
        candidates = [i for i in instances if i["address"] not in tried]
        if not candidates:
            break
        async with resolver.reserved_instance(candidates) as instance:
            exc: httpx.HTTPError | None = None
            response: httpx.Response | None = None
            try:
                response = await upstream_client.request(
                    request.method,
                    f"{instance['address'].rstrip('/')}/{path}",
                    params=request.query_params,
                    headers=headers,
                    content=body,
                )
            except httpx.HTTPError as e:
                exc = e
        if attempt == 1 and _retryable(exc, response, request.method):
            tried.add(instance["address"])
            resolver.invalidate(service_type)
            instances = await resolver.resolve(service_type)
            if any(i["address"] not in tried for i in instances):
                continue
        if exc is not None:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Upstream-Fehler: {exc}"
            ) from exc
        assert response is not None
        return response
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"Kein aktiver Dienst für service_type={service_type!r} registriert",
    )


@app.api_route("/api/{service_type}/{path:path}", methods=_PROXY_METHODS)
async def proxy(service_type: str, path: str, request: Request) -> Response:
    route_key = f"{service_type}:{path}"
    # P69-S2/ADR 0201: lets a public_routes entry be scoped to one HTTP
    # method (`"GET registry-service:installation/branding"`) instead of
    # every method on that path - a bare entry (no leading method) keeps
    # matching regardless of method, unchanged from before this session.
    method_route_key = f"{request.method} {route_key}"
    client_host = request.client.host if request.client else "unknown"
    rate_limit_key = client_host
    # Fine-grained user tracking (5.5, Post-Roadmap Phase 41 Session 3, ADR
    # 0157): forwarded unconditionally, unlike Principal/Username/Roles
    # below - `auth-service`'s login/refresh/oidc-callback endpoints are
    # exactly the ones this header exists for, and all three are public
    # routes (no bearer token yet at that point), so they never enter the
    # `identity_headers` branch that used to be the only place this dict
    # was populated.
    identity_headers: dict[str, str] = {"X-DMS-Client-IP": client_host}
    rate_limit_override: int | None = None

    # Emergency shutdown (4.8, P6-S6): single central enforcement point,
    # since every proxied request passes through this function. A small
    # allow list remains reachable (login/refresh/me/superuser status, the
    # two maintenance-mode endpoints themselves) - `auth-service` also
    # rejects logins server-side for anyone except the superuser (see
    # below).
    maintenance_active = await request.app.state.maintenance_state.is_active()
    if (
        maintenance_active
        and route_key not in settings.maintenance_mode_allowed_routes
        and method_route_key not in settings.maintenance_mode_allowed_routes
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Systemweite Notfallsperre aktiv - Wartungsmodus",
        )

    if route_key not in settings.public_routes and method_route_key not in settings.public_routes:
        authorization = request.headers.get("authorization")
        basic_route = _basic_route(route_key)
        via_basic = False
        if basic_route and not authorization:
            # Excel and Power BI ask for credentials only after a Basic challenge.
            raise _unauthorized_basic("Anmeldung erforderlich")
        if basic_route and authorization and authorization.lower().startswith("basic "):
            token = await _exchange_basic(request, authorization, client_host)
            via_basic = True
        else:
            token = _extract_bearer_token(authorization)
        try:
            claims = request.app.state.token_validator.validate(token)
        except InvalidTokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(exc),
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc
        if _brokered_person(claims):
            # A person of another tenant brokered into this tenant's own
            # Keycloak (P105-S50): only as a guest, with auth-service's guest
            # token - never with Keycloak's own, which knows nothing of shares.
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Person eines anderen Mandanten - Anmeldung nur über die Anmeldeseite",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if (
            via_basic
            and not claims.get("dms_integration_client")
            and not settings.basic_auth_allow_persons
        ):
            raise _unauthorized_basic("Basic-Anmeldung nur mit einer Fachverfahren-Anbindung")
        rate_limit_key = claims.get("sub", client_host)
        # A Fachverfahren's machine client (P105-S28, ADR 0287 Decision 1):
        # its own bucket and limit, both from claims its Keycloak client
        # sets, so an integration never eats into people's limits.
        integration_client = claims.get("dms_integration_client")
        if integration_client:
            rate_limit_key = f"integration-client:{integration_client}"
            rate_limit_override = _integration_rate_limit(claims.get("dms_rate_limit"))
        # `.update()`, not reassignment - keeps the `X-DMS-Client-IP` entry
        # set unconditionally above.
        identity_headers.update(
            {
                "X-DMS-Principal": claims.get("sub", ""),
                "X-DMS-Username": claims.get("preferred_username", ""),
                "X-DMS-Roles": ",".join(_token_roles(claims)),
            }
        )

    # Only a verified token's principal can be exempt (P94-S3) - the header
    # is set above solely after the token check, never from the client.
    exempt = identity_headers.get("X-DMS-Principal", "") in settings.rate_limit_exempt
    if not exempt and not await request.app.state.rate_limiter.allow(
        rate_limit_key, rate_limit_override
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Rate limit überschritten"
        )

    resolver: InstanceResolver = request.app.state.instance_resolver
    instances = await resolver.resolve(service_type)
    if not instances:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Kein aktiver Dienst für service_type={service_type!r} registriert",
        )

    body = await request.body()
    headers = filter_headers(request.headers)
    headers.update(identity_headers)
    # Broadcast instead of polling (ADR 0024): every backend service that
    # requests get through can evaluate the maintenance-mode status without
    # establishing its own connection to permission-service (e.g.
    # auth-service `POST /login`).
    headers["X-DMS-Maintenance-Active"] = "true" if maintenance_active else "false"

    # Workload-aware instance selection (P25-S4): `reserved_instance()`
    # picks the instance with the fewest currently open requests and keeps
    # the counter open for the entire duration of the upstream call - the
    # `finally` in `reserved_instance()` releases the slot again even on an
    # `httpx.HTTPError` below, no permanent leaking.
    bulkhead: UpstreamBulkhead = request.app.state.upstream_bulkhead
    try:
        async with bulkhead.slot(service_type) as upstream_client:
            _upstream_in_use.set(bulkhead.in_use(service_type), upstream=service_type)
            upstream_response = await _forward_with_one_retry(
                resolver, upstream_client, service_type, instances, request, path, headers, body
            )
    except UpstreamBusyError:
        # P95-S1a: this service's share is full - answer now instead of
        # queueing until the timeout and starving everything else.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"{service_type} ist ausgelastet - bitte gleich erneut versuchen",
            headers={"Retry-After": "1"},
        ) from None
    finally:
        _upstream_in_use.set(bulkhead.in_use(service_type), upstream=service_type)

    response_headers = filter_headers(upstream_response.headers)
    # A deprecated public operation says so on every response (RFC 9745/8594).
    _, deprecated_ops = _contract()
    if deprecated_ops:
        response_headers.update(
            api_contract.deprecation_headers(
                deprecated_ops, request.method, f"/api/{service_type}/{path}"
            )
        )
    return Response(
        content=upstream_response.content,
        status_code=upstream_response.status_code,
        headers=response_headers,
        media_type=upstream_response.headers.get("content-type"),
    )
