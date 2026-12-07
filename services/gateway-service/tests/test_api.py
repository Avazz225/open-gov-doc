import os
import time
import uuid

import httpx
import pytest
from dms_auth_client import TokenValidator
from fastapi.testclient import TestClient
from gateway_service.main import app
from gateway_service.rate_limiter import RateLimiter
from redis import asyncio as redis

REGISTRY_URL = os.environ.get("TEST_REGISTRY_SERVICE_URL", "http://localhost:8001")
# Drain/activate operator gate (Phase 59 Session 4) - deliberately unset
# (fully locked) in `registry-service`'s own code default; the bundled dev
# stack's `docker-compose.yml` sets a fixed dev-only value so this test can
# exercise `/drain` against the real running container (Post-Roadmap Phase
# 73 Session 5).
REGISTRY_OPERATOR_KEY = os.environ.get("TEST_REGISTRY_OPERATOR_KEY", "registry_operator_dev_only")
# Echter Redis (seit P25-S3, siehe test_rate_limiter.py) statt eines
# in-process Dicts - dieselbe Instanz wie jeder andere Testlauf.
REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/0")
# audit-service ist Teil der Standard-Compose-Umgebung und dient hier nur als
# real erreichbares Ziel, um echtes Proxying zu verifizieren (kein Mock).
REAL_TARGET_URL = os.environ.get("TEST_AUDIT_SERVICE_URL", "http://localhost:8002")
# permission-service dient hier als echtes "Echo"-Ziel für den Header-
# Spoofing-Sicherheitstest unten (`POST /delegations` spiegelt den
# empfangenen `X-DMS-Principal` 1:1 in `delegator_principal_id`, siehe
# docs/services/permission-service.md).
PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")


@pytest.fixture
async def client(jwks, issuer, audience):
    # Redis wird in diesem Projekt ausschließlich vom Rate Limiter des
    # Gateways genutzt (P25-S3) - vor jedem Test flushen hält den geteilten
    # Zähler isoliert, auch wenn dieselbe Test-Identität (Client-IP
    # "testclient" bzw. `sub` "user-123" aus `make_token`) über mehrere
    # Testfunktionen und mehrere komplette Testläufe hinweg wiederverwendet
    # wird - anders als beim alten in-process `dict`, das bei jeder neuen
    # `RateLimiter()`-Instanz automatisch leer startete (siehe
    # test_rate_limiter.py für den direkten Redis-Store-Test).
    redis_client = redis.from_url(REDIS_URL)
    await redis_client.flushdb()
    await redis_client.aclose()

    with TestClient(app) as c:
        # Ersetzt den gegen echtes Keycloak konfigurierten Validator durch einen,
        # der dieselbe echte JWT-Prüflogik gegen lokale Test-Schlüssel ausführt
        # (siehe conftest.py) - kein echter Keycloak in diesem Testlauf nötig.
        app.state.token_validator = TokenValidator(issuer=issuer, audience=audience, jwks=jwks)
        app.state.rate_limiter = RateLimiter(
            redis_url=REDIS_URL, max_requests=120, window_seconds=60.0
        )
        yield c


async def _register_instance(
    service_type: str, *, address: str, health_endpoint: str = "/healthz"
) -> str:
    """Post-Roadmap Phase 73 Session 5 (root-caused a 3-test failure that
    had gone undiagnosed across at least six ADRs since Phase 60):
    `registry-service`'s `POST /instances` has required a real
    `X-DMS-Principal` matching `service_type` since Phase 59 Session 4
    (self-registration only, closes a traffic-hijack vector) - this
    hand-rolled test helper predates that gate and was never updated,
    unlike `dms_registry_client.RegistryRegistration`, which every real
    self-registering service already sends this header through."""
    instance_id = f"{service_type}-{uuid.uuid4().hex[:8]}"
    async with httpx.AsyncClient(base_url=REGISTRY_URL) as registry:
        response = await registry.post(
            "/instances",
            headers={"X-DMS-Principal": service_type},
            json={
                "instance_id": instance_id,
                "service_type": service_type,
                "version": "0.1.0",
                "capabilities": [],
                "health_endpoint": health_endpoint,
                "address": address,
            },
        )
        response.raise_for_status()
    return instance_id


async def _deregister_instance(service_type: str, instance_id: str) -> None:
    async with httpx.AsyncClient(base_url=REGISTRY_URL) as registry:
        await registry.delete(
            f"/instances/{instance_id}", headers={"X-DMS-Principal": service_type}
        )


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "gateway-service"}


def test_cors_preflight_from_allowed_frontend_origin_succeeds(client):
    # Browser-Frontends senden vor dem eigentlichen Request einen
    # OPTIONS-Preflight (curl tut das nicht, deshalb blieb dieser Fall bei
    # den sonstigen curl-basierten Tests unentdeckt). Ohne CORSMiddleware
    # antwortet FastAPI hier mit 405, da OPTIONS auf der Proxy-Route nicht
    # registriert ist.
    response = client.options(
        "/api/auth-service/login",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_cors_exposes_the_form_letter_headers_to_the_frontends(client):
    """P102-S6 (ADR 0277): user-ui reads the size of a form-letter series
    and the missing fields from response headers; without exposing them the
    browser hides them."""
    response = client.get("/healthz", headers={"Origin": "http://localhost:3000"})
    exposed = response.headers["access-control-expose-headers"]
    assert "X-Form-Letter-Count" in exposed and "X-Form-Letter-Missing" in exposed
    assert "X-Form-Letter-Pages" in exposed


def test_cors_preflight_from_unknown_origin_is_rejected(client):
    response = client.options(
        "/api/auth-service/login",
        headers={
            "Origin": "http://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert "access-control-allow-origin" not in response.headers


def test_protected_route_without_token_is_rejected(client):
    response = client.get("/api/permission-service/healthz")
    assert response.status_code == 401
    assert response.json()["detail"] == "Fehlender Bearer-Token"


def test_protected_route_with_invalid_token_is_rejected(client):
    response = client.get(
        "/api/permission-service/healthz", headers={"Authorization": "Bearer not-a-real-token"}
    )
    assert response.status_code == 401
    assert response.json()["detail"] != "Fehlender Bearer-Token"


def test_public_route_bypasses_gateway_auth_check(client):
    # Kein Authorization-Header nötig, weil "auth-service:login" in
    # settings.public_routes steht - Antwort kommt vom echten Downstream
    # (oder 503, falls kein auth-service registriert ist), nie der Gateway-
    # eigenen "Fehlender Bearer-Token"-Ablehnung.
    response = client.post("/api/auth-service/login", json={"username": "x", "password": "y"})
    assert response.json().get("detail") != "Fehlender Bearer-Token"


def test_fleet_management_routes_bypass_gateway_auth_check(client):
    """3a/P13-S2: fleet-management-service hat keinen Keycloak-Token dieser
    Installation - die vier neuen Routen müssen ohne Bearer-Token durchgehen,
    die eigentliche Absicherung übernehmen registry-service/license-service/
    config-service selbst (ungegatete Reads bzw. `DMS_FLEET_AGENT_API_KEY`)."""
    for method, path in (
        ("GET", "/api/registry-service/installation"),
        ("GET", "/api/license-service/license/status"),
        ("POST", "/api/license-service/license"),
        ("POST", "/api/config-service/config/fleet-import"),
    ):
        response = client.request(method, path, json={})
        assert response.json().get("detail") != "Fehlender Bearer-Token"


def test_config_import_route_now_requires_gateway_auth_check(client):
    """P17-S1: `config-service:config/import` ist seit P17-S1 KEIN
    öffentlicher Pfad mehr (nur noch `config/fleet-import`) - vorher blieb
    der Gateway für JEDEN Aufruf dieses Pfads unvalidiert, wodurch echte,
    eingeloggte Admins nie ein `X-DMS-Principal` bekamen (siehe
    `gateway_service.settings.public_routes`-Kommentar)."""
    response = client.post("/api/config-service/config/import", json={})
    assert response.status_code == 401
    assert response.json()["detail"] == "Fehlender Bearer-Token"


def test_public_share_link_routes_bypass_gateway_auth_check(client):
    """4.2a/P14-S10: anonyme Betrachter eines Freigabelinks besitzen keinen
    Bearer-Token dieser Installation - das eigentliche Zugriffsgeheimnis ist
    der Token als Query-Parameter, den document-service selbst prüft (siehe
    dortiges `_resolve_active_share_link`)."""
    for path in ("public/share-links", "public/share-links/content"):
        response = client.get(f"/api/document-service/{path}", params={"token": "irrelevant"})
        assert response.json().get("detail") != "Fehlender Bearer-Token"


def test_branding_get_bypasses_gateway_auth_check(client):
    """P69-S2/ADR 0201: `GET .../branding` must be reachable from the login
    screen, before any token exists - see the `"GET "`-prefixed entry in
    `gateway_service.settings.public_routes`."""
    response = client.get("/api/registry-service/installation/branding")
    assert response.json().get("detail") != "Fehlender Bearer-Token"


def test_accessibility_statement_get_is_public_put_is_not(client):
    """P105-S25: the „Barrierefreiheit" pages show the operator's feedback
    contact without signing in; changing it stays gated."""
    response = client.get("/api/registry-service/installation/accessibility")
    assert response.json().get("detail") != "Fehlender Bearer-Token"
    response = client.put("/api/registry-service/installation/accessibility", json={})
    assert response.status_code == 401


def test_branding_put_still_requires_gateway_auth_check(client):
    """The first public route this project has ever needed to be public
    for one method (`GET`) but not another (`PUT`) on the exact same path
    - proves the new `method_route_key` matching does not accidentally
    make the whole path public."""
    response = client.put("/api/registry-service/installation/branding", json={})
    assert response.status_code == 401
    assert response.json()["detail"] == "Fehlender Bearer-Token"


def test_no_healthy_instance_returns_503(client, make_token):
    token = make_token()
    response = client.get(
        f"/api/unknown-service-{uuid.uuid4().hex[:8]}/healthz",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 503


async def test_valid_token_routes_via_registry_to_real_instance(client, make_token):
    service_type = f"gw-test-target-{uuid.uuid4().hex[:8]}"
    instance_id = await _register_instance(service_type, address=REAL_TARGET_URL)
    try:
        token = make_token()
        response = client.get(
            f"/api/{service_type}/healthz", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200
        # Since P105-S55 /healthz also carries the schema's migration state.
        assert response.json()["status"] == "ok"
        assert response.json()["service"] == "audit-service"
    finally:
        await _deregister_instance(service_type, instance_id)


async def test_client_supplied_x_dms_principal_header_is_overridden_by_gateway(client, make_token):
    """Sicherheitsfund (P14-S11-Live-Verifikation, siehe ADR 0049): vor dem
    Fix in `upstream.filter_headers` konnte ein Client mit gültigem Bearer-
    Token einen eigenen `X-DMS-Principal`-Header mitschicken, der NICHT
    überschrieben wurde, sondern neben dem echten, vom Gateway aus dem JWT
    abgeleiteten Header beim Downstream ankam - permission-service (echtes,
    bereits laufendes Ziel, kein Mock) übernahm dabei den vom Client
    gesendeten Wert statt der echten `sub`-Claim. `POST /delegations`
    spiegelt `X-DMS-Principal` 1:1 in `delegator_principal_id` und dient
    hier als Echo-Endpunkt."""
    service_type = f"gw-test-permission-{uuid.uuid4().hex[:8]}"
    instance_id = await _register_instance(service_type, address=PERMISSION_SERVICE_URL)
    try:
        token = make_token(extra_claims={"sub": "real-principal-from-jwt"})
        response = client.post(
            f"/api/{service_type}/delegations",
            headers={
                "Authorization": f"Bearer {token}",
                "X-DMS-Principal": "attacker-spoofed-principal",
            },
            json={
                "deputy_principal_id": f"deputy-{uuid.uuid4().hex[:8]}",
                "starts_at": "2026-01-01T00:00:00Z",
                "ends_at": "2026-01-02T00:00:00Z",
            },
        )
        assert response.status_code == 201
        assert response.json()["delegator_principal_id"] == "real-principal-from-jwt"
    finally:
        await _deregister_instance(service_type, instance_id)


async def test_refused_connection_is_retried_on_another_instance(client, make_token):
    """P105-S64 (kind rehearsal of a rolling upgrade): the gateway caches the
    registry's instances for a few seconds, so it may still pick a pod that
    is shutting down. A refused connection never reached the service; the
    gateway forgets its cache and sends the request once more to another
    registered instance. Here one instance's address refuses every
    connection (port 9 on localhost), the other is real: every request
    must succeed."""
    service_type = f"gw-test-retry-{uuid.uuid4().hex[:8]}"
    dead = await _register_instance(service_type, address="http://127.0.0.1:9")
    alive = await _register_instance(service_type, address=REAL_TARGET_URL)
    try:
        token = make_token()
        statuses = [
            client.post(
                f"/api/{service_type}/healthz", headers={"Authorization": f"Bearer {token}"}
            ).status_code
            for _ in range(12)
        ]
        # POST is not idempotent, but a refused connection is safe to retry;
        # the real target answers POST /healthz with 405, never 502.
        assert 502 not in statuses and set(statuses) == {405}, statuses
    finally:
        await _deregister_instance(service_type, dead)
        await _deregister_instance(service_type, alive)


async def test_refused_connection_without_another_instance_is_502(client, make_token):
    service_type = f"gw-test-retry-{uuid.uuid4().hex[:8]}"
    dead = await _register_instance(service_type, address="http://127.0.0.1:9")
    try:
        token = make_token()
        response = client.get(
            f"/api/{service_type}/healthz", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 502
    finally:
        await _deregister_instance(service_type, dead)


def test_retryable_upstream_failures():
    from gateway_service.main import _retryable

    request = httpx.Request("POST", "http://x/")
    assert _retryable(httpx.ConnectError("refused", request=request), None, "POST")
    assert not _retryable(httpx.ReadTimeout("slow", request=request), None, "GET")
    proxy_504 = httpx.Response(504, headers={"l5d-proxy-error": "service in fail-fast"})
    assert _retryable(None, proxy_504, "GET")
    assert not _retryable(None, proxy_504, "POST")  # the proxy may have passed it on
    assert not _retryable(None, httpx.Response(504), "GET")  # the service's own answer
    assert not _retryable(None, httpx.Response(200), "GET")


async def _drain_instance(instance_id: str) -> None:
    async with httpx.AsyncClient(base_url=REGISTRY_URL) as registry:
        response = await registry.post(
            f"/instances/{instance_id}/drain",
            headers={"Authorization": f"Bearer {REGISTRY_OPERATOR_KEY}"},
        )
        response.raise_for_status()


async def test_draining_instance_is_excluded_from_routing(client, make_token):
    """Drain-Mechanismus (10.5/3.8, P10-S2): eine draining Instanz bleibt in
    der Registry sichtbar, darf aber keine neuen Anfragen mehr bekommen -
    einzige Instanz dieses service_type -> das Gateway muss `503` liefern,
    genau wie bei gar keiner registrierten Instanz."""
    service_type = f"gw-test-drain-{uuid.uuid4().hex[:8]}"
    instance_id = await _register_instance(service_type, address=REAL_TARGET_URL)
    try:
        await _drain_instance(instance_id)
        token = make_token()
        response = client.get(
            f"/api/{service_type}/healthz", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 503
    finally:
        await _deregister_instance(service_type, instance_id)


class _StubMaintenanceState:
    """Ersetzt `app.state.maintenance_state` für kontrollierte Tests - genau
    wie `test_rate_limit_returns_429_after_threshold` unten `app.state.
    rate_limiter` ersetzt, statt echten Wartungsmodus auf dem geteilten,
    live laufenden `permission-service` zu aktivieren (dessen Zustand
    außerhalb dieses Testlaufs sichtbar bliebe, siehe PROGRESS.md "Tooling &
    Testing" - dieselbe Vorsicht wie beim NATS-/Keycloak-Sharing)."""

    def __init__(self, active: bool) -> None:
        self._active = active

    async def is_active(self) -> bool:
        return self._active


def test_maintenance_mode_blocks_non_allowlisted_routes(client, make_token):
    app.state.maintenance_state = _StubMaintenanceState(True)
    token = make_token()

    response = client.get(
        "/api/audit-service/healthz", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "Systemweite Notfallsperre aktiv - Wartungsmodus"


def test_maintenance_mode_allows_allowlisted_routes(client):
    app.state.maintenance_state = _StubMaintenanceState(True)

    response = client.post("/api/auth-service/login", json={"username": "x", "password": "y"})

    assert response.json().get("detail") != "Systemweite Notfallsperre aktiv - Wartungsmodus"


def test_rate_limit_returns_429_after_threshold(client):
    app.state.rate_limiter = RateLimiter(redis_url=REDIS_URL, max_requests=2, window_seconds=60.0)

    responses = [
        client.post("/api/auth-service/login", json={"username": "x", "password": "y"})
        for _ in range(3)
    ]

    assert responses[-1].status_code == 429
    assert responses[-1].json()["detail"] == "Rate limit überschritten"


async def test_rate_limit_state_survives_gateway_process_restart():
    """Kernpunkt von P25-S3 (siehe ADR 0097): der Zähler lebt in Redis, nicht
    im Gateway-Prozess - eine frische `RateLimiter`-Instanz (steht hier für
    einen neu gestarteten Gateway-Container/eine neue Replika) sieht den
    bereits von einer vorherigen Instanz verbrauchten Zähler weiter, statt
    bei 0 neu anzufangen."""
    redis_client = redis.from_url(REDIS_URL)
    await redis_client.flushdb()
    await redis_client.aclose()

    key = "restart-test-client"
    first_process_limiter = RateLimiter(redis_url=REDIS_URL, max_requests=2, window_seconds=60.0)
    assert await first_process_limiter.allow(key) is True
    assert await first_process_limiter.allow(key) is True
    await first_process_limiter.aclose()

    # Steht für den Neustart: komplett neue Instanz, kein geteilter
    # Python-Zustand mit der Instanz oben.
    second_process_limiter = RateLimiter(redis_url=REDIS_URL, max_requests=2, window_seconds=60.0)
    assert await second_process_limiter.allow(key) is False
    await second_process_limiter.aclose()


def test_rate_limit_exempt_principal_is_not_limited(client, make_token, monkeypatch):
    """P94-S3: a verified principal on the exempt list (the dev stack's e2e
    account) isn't counted; anyone else still is."""
    from gateway_service.main import settings as gateway_settings

    monkeypatch.setattr(gateway_settings, "rate_limit_exempt_principals", "e2e-account")
    app.state.rate_limiter = RateLimiter(redis_url=REDIS_URL, max_requests=2, window_seconds=60.0)
    exempt = {"Authorization": f"Bearer {make_token(extra_claims={'sub': 'e2e-account'})}"}
    other = {
        "Authorization": f"Bearer {make_token(extra_claims={'sub': f'other-{time.time_ns()}'})}"
    }

    exempt_codes = [
        client.get("/api/unknown-service/x", headers=exempt).status_code for _ in range(4)
    ]
    other_codes = [
        client.get("/api/unknown-service/x", headers=other).status_code for _ in range(3)
    ]

    assert 429 not in exempt_codes
    assert other_codes[-1] == 429


async def test_a_stalled_upstream_no_longer_slows_another(
    monkeypatch, jwks, issuer, audience, make_token
):
    """P95-S1a (ADR 0262): before, one shared pool let a stalled
    workflow-service starve every other route (a list_folder spent 17.6 s in
    the gateway, 21 ms in folder-service). Now the stalled service's share
    fills up and its overflow is refused fast, while another service answers
    at once."""
    import asyncio

    from gateway_service.upstream import InstanceResolver, UpstreamBulkhead

    async def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "slow-service":
            await asyncio.sleep(1.5)
        return httpx.Response(200, json={"host": request.url.host})

    async def registry(request: httpx.Request) -> httpx.Response:
        service = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(
            200, json=[{"address": f"http://{service}:8000", "healthy": True, "status": "active"}]
        )

    class _Allow:
        async def allow(self, key, max_requests=None):
            return True

    class _NoMaintenance:
        async def is_active(self):
            return False

    monkeypatch.setattr(
        app.state,
        "token_validator",
        TokenValidator(issuer=issuer, audience=audience, jwks=jwks),
        raising=False,
    )
    monkeypatch.setattr(app.state, "rate_limiter", _Allow(), raising=False)
    monkeypatch.setattr(app.state, "maintenance_state", _NoMaintenance(), raising=False)
    monkeypatch.setattr(
        app.state,
        "instance_resolver",
        InstanceResolver(
            client=httpx.AsyncClient(transport=httpx.MockTransport(registry)),
            registry_base_url="http://registry",
            cache_ttl_seconds=60,
        ),
        raising=False,
    )
    bulkhead = UpstreamBulkhead(
        default_limit=3,
        limits={},
        wait_seconds=0.2,
        timeout_seconds=10,
        transport=httpx.MockTransport(upstream),
    )
    monkeypatch.setattr(app.state, "upstream_bulkhead", bulkhead, raising=False)
    headers = {"Authorization": f"Bearer {make_token()}"}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://gw"
    ) as gw:
        slow = [
            asyncio.create_task(gw.get("/api/slow-service/x", headers=headers)) for _ in range(5)
        ]
        await asyncio.sleep(0.1)
        started = time.perf_counter()
        fast = await gw.get("/api/fast-service/x", headers=headers)
        fast_seconds = time.perf_counter() - started
        slow_responses = await asyncio.gather(*slow)

    assert fast.status_code == 200
    assert fast_seconds < 0.5
    codes = sorted(r.status_code for r in slow_responses)
    assert codes == [200, 200, 200, 503, 503]
    refused = next(r for r in slow_responses if r.status_code == 503)
    assert refused.headers["retry-after"] == "1"
    await bulkhead.aclose()


async def test_integration_client_gets_its_own_bucket_and_limit(
    monkeypatch, jwks, issuer, audience, make_token
):
    """P105-S28 (ADR 0287): a Fachverfahren's token carries its client id
    and per-minute limit; the gateway counts it in a bucket of its own with
    that limit, scaled to the window. A person keeps the default."""
    from gateway_service.main import _integration_rate_limit

    calls = []

    class _Recorder:
        async def allow(self, key, max_requests=None):
            calls.append((key, max_requests))
            return False

    class _NoMaintenance:
        async def is_active(self):
            return False

    monkeypatch.setattr(
        app.state,
        "token_validator",
        TokenValidator(issuer=issuer, audience=audience, jwks=jwks),
        raising=False,
    )
    monkeypatch.setattr(app.state, "rate_limiter", _Recorder(), raising=False)
    monkeypatch.setattr(app.state, "maintenance_state", _NoMaintenance(), raising=False)
    client_token = make_token(
        extra_claims={
            "sub": "sa-1",
            "dms_integration_client": "fv-bauamt",
            "dms_rate_limit": 300,
        }
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://gw"
    ) as gw:
        machine = await gw.get(
            "/api/document-service/documents", headers={"Authorization": f"Bearer {client_token}"}
        )
        person = await gw.get(
            "/api/document-service/documents", headers={"Authorization": f"Bearer {make_token()}"}
        )

    assert machine.status_code == 429 and person.status_code == 429
    assert calls[0] == ("integration-client:fv-bauamt", _integration_rate_limit(300))
    assert calls[1] == ("user-123", None)
    assert _integration_rate_limit("x") is None and _integration_rate_limit(0) is None


async def test_a_brokered_persons_keycloak_token_is_refused(
    monkeypatch, jwks, issuer, audience, make_token
):
    """P105-S50 (ADR 0288): a person brokered into this tenant's own Keycloak
    from the platform gets in only with auth-service's guest token; their
    Keycloak token (claim `og_external`) is refused before any rate limit."""
    from gateway_service.main import _brokered_person

    seen = []

    class _Recorder:
        async def allow(self, key, max_requests=None):
            seen.append(key)
            return False

    class _NoMaintenance:
        async def is_active(self):
            return False

    monkeypatch.setattr(
        app.state,
        "token_validator",
        TokenValidator(issuer=issuer, audience=audience, jwks=jwks),
        raising=False,
    )
    monkeypatch.setattr(app.state, "rate_limiter", _Recorder(), raising=False)
    monkeypatch.setattr(app.state, "maintenance_state", _NoMaintenance(), raising=False)
    brokered = make_token(extra_claims={"sub": "b-1", "og_external": "true"})
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://gw"
    ) as gw:
        refused = await gw.get(
            "/api/document-service/documents", headers={"Authorization": f"Bearer {brokered}"}
        )
        person = await gw.get(
            "/api/document-service/documents", headers={"Authorization": f"Bearer {make_token()}"}
        )
    assert refused.status_code == 401 and "anderen Mandanten" in refused.json()["detail"]
    assert person.status_code == 429 and seen == ["user-123"]
    assert _brokered_person({"og_external": ["true"]})
    assert not _brokered_person({"og_external": "true", "iss": "dms-auth-service-local"})
    assert not _brokered_person({})


def _fake_contract():
    return {
        "openapi": "3.1.0",
        "info": {"title": "OG Doc API", "version": "9.9.9", "description": "Test"},
        "paths": {
            "/api/document-service/documents/{document_id}": {
                "get": {
                    "tags": ["document-service"],
                    "x-stability": "public",
                    "deprecated": True,
                    "x-deprecated-since": "2027-01-01",
                    "x-sunset": "2027-07-01",
                    "parameters": [
                        {
                            "name": "document_id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/DocumentService.Doc"}
                                }
                            },
                        }
                    },
                }
            }
        },
        "components": {
            "schemas": {
                "DocumentService.Doc": {
                    "type": "object",
                    "properties": {"id": {"type": "string"}},
                    "required": ["id"],
                }
            }
        },
    }


def test_published_contract_docs_and_deprecation_headers(
    monkeypatch, jwks, issuer, audience, make_token
):
    """P105-S29 (ADR 0287 Decision 2): the contract and its reference are
    public; a deprecated operation's responses carry Deprecation/Sunset."""
    from gateway_service import contract as api_contract
    from gateway_service import main as gw_main

    fake = _fake_contract()
    monkeypatch.setattr(
        gw_main,
        "_contract_cache",
        {"contract": fake, "deprecations": api_contract.deprecations(fake)},
    )
    with TestClient(app) as client:
        spec = client.get("/api/openapi.json")
        assert spec.status_code == 200 and spec.json()["info"]["version"] == "9.9.9"
        docs = client.get("/api/docs")
        assert docs.status_code == 200
        assert '<html lang="de">' in docs.text
        assert "GET /api/document-service/documents/{document_id}" in docs.text
        assert "abgekündigt seit 2027-01-01, entfällt am 2027-07-01" in docs.text
        assert 'href="#schema-DocumentService.Doc"' in docs.text
        assert 'role="group" aria-label="Tabelle, waagerecht scrollbar" tabindex="0"' in docs.text
        assert docs.text.count("<div") == docs.text.count("</div>")

    headers = api_contract.deprecation_headers(
        api_contract.deprecations(fake), "GET", "/api/document-service/documents/abc"
    )
    assert headers["Deprecation"] == "@1798761600"
    assert headers["Sunset"] == "Thu, 01 Jul 2027 00:00:00 GMT"
    assert 'rel="deprecation"' in headers["Link"]
    assert (
        api_contract.deprecation_headers(
            api_contract.deprecations(fake), "POST", "/api/document-service/documents/abc"
        )
        == {}
    )


def test_published_contract_missing_is_404(monkeypatch):
    from gateway_service import main as gw_main

    monkeypatch.setattr(gw_main, "_contract_cache", {"contract": None, "deprecations": []})
    with TestClient(app) as client:
        assert client.get("/api/openapi.json").status_code == 404
        assert "nicht enthalten" in client.get("/api/docs").text


async def test_basic_credentials_are_exchanged_on_odata_routes_only(
    monkeypatch, jwks, issuer, audience, make_token
):
    """P105-S34 (ADR 0287 Decision 5): Excel and Power BI speak HTTP Basic.
    On the OData routes the gateway answers with a Basic challenge, exchanges
    a Fachverfahren's id and secret through auth-service `/login`, caches the
    token, and refuses a person's password unless allowed."""
    import base64

    from gateway_service import main as gateway_main

    logins = []
    machine_token = make_token(extra_claims={"sub": "sa-1", "dms_integration_client": "fv-x"})
    person_token = make_token()

    class _Login:
        async def post(self, url, json, headers):
            logins.append(json["username"])
            if json["password"] != "geheim":
                return httpx.Response(401, json={"detail": "nein"})
            token = machine_token if json["username"].startswith("fv-") else person_token
            return httpx.Response(200, json={"access_token": token, "expires_in": 300})

    class _Allow:
        async def allow(self, key, max_requests=None):
            return True

    class _NoMaintenance:
        async def is_active(self):
            return False

    class _NoInstances:
        async def resolve(self, service_type):
            return []

    monkeypatch.setattr(
        app.state,
        "token_validator",
        TokenValidator(issuer=issuer, audience=audience, jwks=jwks),
        raising=False,
    )
    monkeypatch.setattr(app.state, "control_client", _Login(), raising=False)
    monkeypatch.setattr(app.state, "rate_limiter", _Allow(), raising=False)
    monkeypatch.setattr(app.state, "maintenance_state", _NoMaintenance(), raising=False)
    monkeypatch.setattr(app.state, "instance_resolver", _NoInstances(), raising=False)
    gateway_main._basic_tokens.clear()

    def basic(user, password):
        return {
            "Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        }

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://gw"
    ) as gw:
        challenge = await gw.get("/api/integration-service/odata/Dokumente")
        assert challenge.status_code == 401
        assert challenge.headers["www-authenticate"].startswith('Basic realm="OG Doc"')
        # Accepted: past authentication, on to routing (no instance here: 503).
        ok = await gw.get(
            "/api/integration-service/odata/Dokumente", headers=basic("fv-x", "geheim")
        )
        assert ok.status_code == 503
        again = await gw.get("/api/integration-service/odata/", headers=basic("fv-x", "geheim"))
        assert again.status_code == 503 and logins == ["fv-x"]  # cached
        wrong = await gw.get("/api/integration-service/odata/", headers=basic("fv-x", "falsch"))
        assert wrong.status_code == 401 and "Basic" in wrong.headers["www-authenticate"]
        person = await gw.get("/api/integration-service/odata/", headers=basic("anna", "geheim"))
        assert person.status_code == 401 and "Fachverfahren" in person.json()["detail"]
        # Elsewhere Basic is not a way in.
        other = await gw.get(
            "/api/integration-service/webhooks/subscriptions", headers=basic("fv-x", "geheim")
        )
        assert other.status_code == 401 and other.headers["www-authenticate"] == "Bearer"
        monkeypatch.setattr(gateway_main.settings, "basic_auth_allow_persons", True)
        allowed = await gw.get("/api/integration-service/odata/", headers=basic("anna", "geheim"))
        assert allowed.status_code == 503
    gateway_main._basic_tokens.clear()
