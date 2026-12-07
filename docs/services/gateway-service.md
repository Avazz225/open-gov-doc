# gateway-service

**Responsibility:** Central API gateway/BFF — the sole intended public entry point: bearer-token validation, rate limiting, dynamic routing to backend services via the registry (concept 3.5). Since P6-S6, additionally the central enforcement point for the system-wide maintenance mode (emergency shutdown, 4.8) — see [ADR 0024](../adr/0024-not-shutdown-gateway-enforced.md).

**Concept Reference:** 3.5, 4.8
**Own Postgres Schema:** none (stateless)

## API

| Method | Path | Description |
|---|---|---|
| `ANY` | `/api/{service_type}/{path:path}` | Proxy to a healthy instance of `service_type` resolved via the registry |
| `GET` | `/healthz` | Own health check |

## Routing

Queries `GET {registry-service}/instances/{service_type}` (cache TTL
`instance_cache_ttl_seconds`, default 5s), picks one instance among the healthy,
**non-draining** instances (drain mechanism, 10.5/3.8, P10-S2 — a
`status="draining"` instance remains reachable but no longer receives new
requests, see `docs/services/registry-service.md`) (see
"Instance Selection / Load Balancing" below) and forwards the method, query
string, body, and headers (minus hop-by-hop headers: `Connection`,
`Keep-Alive`, `Transfer-Encoding`, `Host`, ...) unchanged to
`{instance.address}/{path}`. No registered/healthy/active target → `503`.
Downstream unreachable → `502`.

**One retry on an instance that is going away** (since **P105-S64**,
[ADR 0289](../adr/0289-operations-hardening-scoping.md)). In a rolling update the cache can still name a pod
that is shutting down. Found in the kind rehearsal: 3 of 445 requests failed during an upgrade (two 504s
after the mesh proxy's 3 s fail-fast, one 502). Now the gateway forgets the cached instances, asks the
registry again and sends the request **once** to another instance it lists, when:

- the connection was refused or timed out, for any method, since the request never reached the
  service;
- the mesh's proxy answered `502`/`503`/`504` itself (`l5d-proxy-error` header), only for idempotent
  methods (`GET`, `HEAD`, `OPTIONS`, `PUT`, `DELETE`), since the proxy may have passed the request on.

A read timeout or the service's own error answer is never retried. Without another instance the client
gets the `502` as before. The chart's `shutdown.preStopSeconds` (5 s) adds a pause for the Service
endpoints, the ingress and the mesh, so a replaced pod keeps serving before it stops. A client holding
one connection to the gateway's ClusterIP across a gateway restart is the one case left
(`infra/k8s/README.md`, „Graceful shutdown").

## Instance Selection / Load Balancing

**Since P25-S4 workload-aware instead of random** (previously `random.choice`,
ADR 0005; design decision see [ADR 0098](../adr/0098-gateway-workload-aware-instance-selection-per-replica.md)):
`InstanceResolver.pick()` selects, among the candidates returned by the
registry call, the instance with the **fewest currently open requests**
(instances with no prior reservation count as 0). `proxy()` reserves the
chosen instance for the duration of the upstream call via
`resolver.reserved_instance(instances)` — an async context manager that calls
`pick()`, increments the counter before the actual `http_client.request(...)`,
and releases it again in a `finally` block, i.e. **even if the upstream call
fails with an `httpx.HTTPError`** (no permanent leaking of a reserved slot).
Anyone wanting to control the counter manually outside this context manager
can alternatively use the two underlying methods `reserve(instance)`/
`release(instance)` directly.

**Tie-break when multiple instances share the same minimum**: random among
the minimum candidates, rather than e.g. always the first instance in the
list — particularly at rest (all counters at 0, e.g. right after startup),
"first in the list" would otherwise send every request to the same instance
until it is the first to have an open request, instead of spreading the load
evenly from the start.

**Important: purely per gateway replica, not a cluster-wide value.** The
open-request counter lives exclusively in the process memory of the
respective `InstanceResolver` instance (`dict[str, int]`, key = instance
address) — with multiple horizontally scaled gateway replicas behind a load
balancer, each replica only sees the requests it ITSELF is currently
forwarding to a target instance, not the sum across all replicas. This is a
deliberate design decision of this session, **not an oversight** — and an
intentional contrast to the directly adjacent P25-S3 (see "Rate Limiting"
above): there, the counter was deliberately moved to Redis because a purely
local rate-limit counter could be circumvented by a client distributing
requests across multiple replicas (a genuine security problem). For load
balancing, this incentive to circumvent is absent — in the worst case, the
instance selections of multiple replicas are somewhat less optimally
coordinated with each other, which distributes load noticeably unevenly but
without security relevance. A genuine cluster-wide view (e.g. likewise via
Redis, with `INCR`/`DECR` per instance address) would be possible but was
deliberately NOT implemented here: the additional Redis round trip on every
single proxied request (two extra network hops per request, both BEFORE and
AFTER the actual upstream call) is out of proportion to the benefit for a
value that is only a load-balancing heuristic anyway, not a hard access
barrier like rate limiting.

## Auth Validation

JWT check, central for all proxied requests. **Since Phase 18 Session 2**
([ADR 0064](../adr/0064-superuser-migration-lokale-tokens-gateway-multi-issuer.md)):
`app.state.token_validator` is a `MultiIssuerTokenValidator` (new in
`libs/dms-auth-client`) composed of two `TokenValidator` instances — Keycloak
JWKS (as before) and `auth-service`'s `/.well-known/jwks.json` (new
`DMS_AUTH_SERVICE_BASE_URL` setting, direct east-west address) for tokens of
local technical accounts (superuser, later domain admins). Without this
change, a freshly, locally logged-in superuser would fail with `401` on every
proxied call, even though `auth-service` correctly validates its own token —
verified live (`GET /me` and a `document-service` call with a locally issued
token, both via the real gateway, were correctly passed through). With the exception of the routes
listed in `settings.public_routes` (default: `auth-service:login`,
`auth-service:refresh`, since a token is needed first to obtain those; since
P6-S9 additionally the two federation-hub inbound endpoints; since P13-S2
additionally four routes for the independently operated
`fleet-management-service` — `registry-service:installation`,
`license-service:license/status`, `license-service:license`,
`config-service:config/fleet-import` (**until P17-S1**: `config-service:
config/import`, see "Correction" below), see
[ADR 0037](../adr/0037-fleet-management-service-agent-key-and-gateway-public-routes.md);
since the ad-hoc post-roadmap SSO feature additionally `auth-service:oidc/authorize` and
`auth-service:oidc/callback` (the login entry point itself, same rationale as
`login`/`refresh` — no token exists before login has even taken place; both also
in `maintenance_mode_allowed_routes`, see [ADR 0062](../adr/0062-sso-automatischer-login-oidc-redirect-und-optionales-kerberos.md));
since P14-S10 additionally `document-service:public/share-links` and
`document-service:public/share-links/content` for the public
share link (4.2a) — anonymous viewers hold no bearer token for this
installation, the actual access secret instead being the
share-link token itself, which travels as a query parameter (`?token=...`,
not as a path segment) and is checked by `document-service`; as a result,
these two new entries remain simple, static exact-match strings
without wildcard matching logic at the gateway itself, see
[ADR 0047](../adr/0047-public-share-link-query-param-token-and-disable-semantics.md));
since P69-S2 additionally `"GET registry-service:installation/branding"` (installation branding, 7.3/8,
[ADR 0202](../adr/0202-p69s2-branding-config-and-role-dependent-dashboard.md)) — the first entry ever
scoped to one HTTP method instead of every method on that path, see "Method-Scoped Public Routes"
below.
Since P105-S25 also `"GET registry-service:installation/accessibility"` (the operator's part of the
accessibility statement, [ADR 0286](../adr/0286-accessibility-en-301-549-wcag-21-aa-scoping.md)): every
app's „Barrierefreiheit" page shows the feedback contact without signing in. It is in
`maintenance_mode_allowed_routes` too; `PUT` stays gated
(`test_accessibility_statement_get_is_public_put_is_not`).
On success, the identity claims are forwarded to the downstream as
`X-DMS-Principal`/`X-DMS-Username`/`X-DMS-Roles` headers — originally
(ADR 0005) consumed by no backend service, but meanwhile the basis of
several real checks (`search-service`/`teamspace-service` since P14-S6/P5-S4,
`document-service` since P14-S10, `permission-service`/`workflow-service`
since P14-S11, among others). For a public `public_routes` route, the
gateway passes an `Authorization` header already present in the original
request through to the downstream unchanged (no overwriting with empty
identity headers) — the basis for the fleet-agent key bypass mentioned
above, which only the respective target service itself checks, not the
gateway.

**`X-DMS-Client-IP` (Post-Roadmap Phase 41 Session 3, 5.5, [ADR 0157](../adr/0157-fine-grained-user-tracking-privileged-accounts.md)):**
forwarded to every downstream service, unconditionally — unlike `X-DMS-Principal`/`-Username`/`-Roles`, which are only set for non-public routes (the JWT they're derived from doesn't exist yet at that point). `client_host` was previously computed only for this service's own rate limiting, never passed downstream; `auth-service`'s three token-minting endpoints (`/login`/`/refresh`/`/oidc/callback`) are exactly the ones that need it and are all public routes, so this had to be set OUTSIDE the `if route_key not in settings.public_routes` branch (via `.update()` on `identity_headers`, not a reassignment, so the value survives into the authenticated-route branch too).

**Security finding + fix (P14-S11 live verification, [ADR 0049](../adr/0049-gateway-header-spoofing-fix-strip-client-x-dms-headers.md)):**
until this finding, a client with a valid bearer token could send its own
`X-DMS-Principal`/`-Roles` header, which was NOT overwritten by the real,
JWT-derived value — a case of case-sensitivity mismatch between Python dict
keys (`upstream.filter_headers()` retained the ASGI-normalized, lowercase
spelling of the incoming header, while `identity_headers` in the source code
is uppercase — both ended up as two separate headers at the downstream).
`filter_headers()` has since removed every incoming `X-DMS-*` header
regardless of its casing, before the real identity headers are set. Verified
live: the same spoofing attempt has since demonstrably returned the real
identity.

**Correction to `public_routes` (P17-S1 finding, [ADR 0058](../adr/0058-konfigurationspakete-manifest-realm-roles-and-gateway-import-route-split.md)):**
`config-service:config/import` shared a single public path between RBAC
callers (real, logged-in `config-admin` users) and the fleet-agent key (ADR 0037)
until P17-S1. For paths in `public_routes`, `proxy()` **fundamentally
validates no bearer token and never sets `X-DMS-Principal`** — regardless of
whether a valid token is present in the request. This meant: the RBAC branch
of `config-service`'s import gate was effectively unreachable for ANY call to
this path via the gateway, even for real admins — only discovered at the
first admin-UI hookup of `config-service` (P17-S1; there was no frontend page
for it before then). Fix: a dedicated, still-public path
`config-service:config/fleet-import` exclusively for the fleet agent;
`config-service:config/import` has since been a regular, token-required path.
Test `test_config_import_route_now_requires_gateway_auth_check` explicitly
confirms that this path has since required a bearer token.

**Since P105-S10** ([ADR 0284](../adr/0284-identity-completion-directory-saml-kerberos-scoping.md)):
- **Two issuers per realm:** `dms_auth_client.keycloak_validators` builds the Keycloak part for the
  internal issuer (`DMS_KEYCLOAK_BASE_URL`, e.g. `http://keycloak:8080`) and, with
  `DMS_KEYCLOAK_PUBLIC_BASE_URL` set, for the public one (`http://localhost:8080`). Both take their keys
  from the internal JWKS address.
- **Why:** a token from a browser redirect (SSO, SAML brokering) carries the issuer the browser used.
  Before, the gateway answered `401 Unbekannter Issuer` to every SSO login in the compose stack.

## Tenant on a shared Keycloak realm (P105-S43, [ADR 0288](../adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md))

With `DMS_KEYCLOAK_TENANT` set (a tenant installation on the platform's shared realm):
- a Keycloak token is only valid when its claim `og_tenant` contains the tenant; another tenant's person
  or Fachverfahren client gets `401 Token gehört nicht zu diesem Mandanten`
  (`dms_auth_client.TokenValidator(tenant=…)`);
- `X-DMS-Roles` are the client roles of this tenant's client (`DMS_KEYCLOAK_CLIENT_ID`, e.g.
  `t2-dms-api`), not the realm roles. This installation's local tokens keep their roles.

Unset (standalone or a dedicated Keycloak), nothing changes.

## Method-Scoped Public Routes (P69-S2, [ADR 0202](../adr/0202-p69s2-branding-config-and-role-dependent-dashboard.md))

Every `public_routes`/`maintenance_mode_allowed_routes` entry before this session was either strictly
read-only on its own path, or used only pre-auth on a path with no authenticated counterpart —
`route_key = f"{service_type}:{path}"` never needed to know the HTTP method. Installation branding
broke that assumption: `GET`/`PUT /installation/branding` share the exact same path but need opposite
authorization (`GET` must be public, reachable from the login screen before any token exists; `PUT`
must stay gated behind `admin.object_config`, checked server-side at `registry-service`). Making the
whole path public would have silently broken the authenticated `PUT` flow too — for a public route,
`proxy()` never sets `X-DMS-Principal` at all (see the P17-S1 "Correction" below, the same failure mode
recurring), so a real admin's `PUT` would always reach `registry-service` with an empty principal and
get rejected regardless of their actual permissions.

Fix: `proxy()` now also computes `method_route_key = f"{request.method} {route_key}"` and checks it
alongside the existing `route_key` against both route lists. A bare entry (no method prefix) keeps
matching every method on that path, unchanged from before this session. A `"<METHOD> "`-prefixed entry
(currently only `"GET registry-service:installation/branding"`) matches that one method only — `PUT`
on the same path falls through to the ordinary bearer-token check. Tests
`test_branding_get_bypasses_gateway_auth_check`/`test_branding_put_still_requires_gateway_auth_check`
cover both halves.

**Public since P105-S10:** `GET auth-service:sso-config` and `GET auth-service:saml-idps/public`.
The login page asks both before any token exists. `GET /sso-config` had needed a token, so the SSO
redirect never started; `PUT /sso-config` stays gated. Both are also allowed during maintenance mode.

## Emergency Shutdown / Maintenance Mode (4.8, since P6-S6)

At the start of every request (before the `public_routes` check), `proxy()` queries the Permission Service's maintenance-mode status via a new `MaintenanceStateClient` — analogous to the `InstanceResolver` pattern, resolved via the registry rather than a fixed URL, with short caching (`maintenance_cache_ttl_seconds`, default 5s). If maintenance mode is active, every request outside `settings.maintenance_mode_allowed_routes` (login/refresh/me/superuser status, Permission Service maintenance-mode status/lift) is rejected with `503`. If the status query itself fails (Permission Service unreachable), **the client fails open** (last cached value, default `false`) — an unreachable Permission Service should not block all proxied traffic.

Every request passed through (even outside maintenance mode) additionally carries an `X-DMS-Maintenance-Active: true`/`false` header — backend services that need to react to the state themselves (`auth-service`'s `/login`, `workflow-service`'s instance start/task completion) read it directly instead of setting up their own polling connection to the Permission Service (header-broadcast pattern instead of N×polling, see [ADR 0024](../adr/0024-not-shutdown-gateway-enforced.md)). **The login call itself must consequently go through the gateway** for the maintenance-mode header to be set at all — a direct call to the Auth Service bypassing the gateway never sees the header and is thus unaffected by maintenance mode (the same structural limitation as with the directly published backend ports, ADR 0005).

## CORS

The browser frontends (`user-ui`, `admin-ui`) run on a different origin than the gateway — `CORSMiddleware` allows `settings.cors_allowed_origins` (default: `http://localhost:3000`/`:3001`, the default ports of both frontends), `allow_credentials=False` (auth runs via the `Authorization` header, not cookies). **Incident & fix**: initially missing entirely — curl-based verification did not reveal this, since curl does not trigger a preflight `OPTIONS` request. In a real browser, this caused login to already fail with `405` on the preflight, before the actual `POST /login` was even sent. When `USER_UI_PORT`/`ADMIN_UI_PORT` are changed, `DMS_CORS_ALLOWED_ORIGINS` (JSON array) must be adjusted accordingly.

## Rate Limiting

Sliding window per client (`sub` claim for authenticated clients, otherwise
client IP), `rate_limit_max_requests`/`rate_limit_window_seconds` (default
**600/60s**, see below). Also applies to public routes (login protection). On
exceedance, `429`.

**Since P25-S3 ([ADR 0097](../adr/0097-gateway-rate-limiting-redis-sliding-window.md))
a shared Redis store instead of an in-process `dict`**: originally
(ADR 0005) a purely local counter with no shared counting across multiple
gateway instances — under horizontal scaling of the gateway (multiple
replicas behind a load balancer), a client could effectively multiply the
limit by distributing its requests across multiple replicas. `RateLimiter`
now stores the counter in Redis (new `redis_url` setting, new
`redis` service in `infra/docker-compose.yml`, default `redis://redis:6379/0`
in the Compose environment) — all gateway instances see the same counter per
client key. `allow()` is accordingly `async` (Redis access is
inherently asynchronous), the sole caller in `proxy()` calls it with `await`.

**Sliding window via sorted set instead of fixed window**: implemented over a
Redis sorted set per client key (`ZADD`/`ZREMRANGEBYSCORE`/`ZCARD` in
a MULTI/EXEC transaction), not via the simpler fixed-window
variant (`INCR`+`EXPIRE`). A fixed window briefly allows up to
`2 × max_requests` through at the window edge (the end of window N and the
start of window N+1 coincide in time for a client) — a real weakness for a
login protection. The sorted-set approach reproduces the original
`deque` semantics almost 1:1; the cost is one sorted-set member per request
instead of a single counter, negligible at the window sizes typical here.
See ADR 0097 for details/trade-off discussion.

Redis is deliberately run without persistence in this stack (`--save ""`,
no AOF, no volume) — the rate-limit data is purely transient (TTL per
client key), a restart of Redis itself harmlessly resets the limit. Verified
live (P25-S3): the limit was lowered to 3 requests/120s, the fourth request
returned `429`; the `gateway-service` container was then restarted (fresh process, new
`RateLimiter` instance) — the immediately following request from the same client
still returned `429`, thereby proving that the counter actually lives in
Redis and does not end up in a new in-process cache.

**Default raised from 120 to 600 following user feedback**: the original default (120
requests/60s) triggered `429` very quickly under entirely normal interactive use — not a
bug in the client, Auth Service, or Keycloak (all three genuinely checked and ruled out),
but simply sized too tight for this SPA. A single page load of the three-column
workspace alone fires a good dozen parallel calls (folders, documents, favorites,
approval configuration, reference-number config, object types, `auth-service:me`/`me/preferences`),
plus `MaintenanceBanner`'s 30-second poll in both frontends — normal, active clicking
trivially exceeds 120 calls per minute for a single logged-in user (own
`sub` key, see above). Confirmed live in the running gateway log: a real burst
showed `429` simultaneously on `document-service`/`folder-service`/`object-type-service`/
`permission-service`/`auth-service` routes. 600/60s gives real usage substantially more
headroom while remaining a genuine safety net against clients that actually run out of control.

## Events

Publishes/consumes no events of its own — a pure synchronous proxy.

## Self-Registration

Does **not** register itself with the registry — it is the
entry point where clients arrive directly via a fixed published port,
not something other services need to look up.

## Sensors (Concept 10.1)

None yet — to follow in Phase 11.

## Open Points

- ~~**3 tests (`test_valid_token_routes_via_registry_to_real_instance`, `test_client_supplied_x_dms_principal_header_is_overridden_by_gateway`, `test_draining_instance_is_excluded_from_routing`) failed on every full regression run since at least Phase 60, re-noted across many sessions as "pre-existing, unrelated" without ever being root-caused** ([ADR 0200](../adr/0200-p66s2-business-key-validation-regression-correction.md) got closest: identified the `401` symptom, didn't trace further).~~ — **root-caused and fixed in Post-Roadmap Phase 73 Session 5** ([ADR 0215](../adr/0215-gateway-service-test-registration-header-root-cause.md)): the test suite's own `_register_instance()`/`_drain_instance()` helpers were calling `registry-service`'s real `POST /instances`/`.../drain` without the `X-DMS-Principal`/operator-bearer-token headers those endpoints have required since Phase 59 Session 4 — nothing wrong in `gateway-service` itself, a stale test helper predating a `registry-service` security fix. `infra/docker-compose.yml` also gained a fixed dev-only `DMS_REGISTRY_OPERATOR_KEY` default so `/drain` is reachable in this dev stack at all (previously unconfigured anywhere, permanently locked by design). 31/31 tests pass now.
- **No BFF/aggregation layer, only a generic reverse proxy** (Konzept 3.5 named both in one breath,
  ADR 0005 built only the proxy half) — **examined and declined in P72-S4**
  ([ADR 0210](../adr/0210-p72s4-query-language-and-bff-concept-reconciliation.md)): confirmed this
  service does zero multi-service aggregation anywhere in its source, and confirmed no frontend has ever
  needed more than a trivial 2-call client-side `Promise.all` for a screen that needs two related pieces
  of data — no documented N+1-style performance pain anywhere in ~72 phases of usage. Not a missing
  feature, an aspirational phrase that never became a distinct requirement; stays an accepted gap, not a
  scheduled one, unless a real multi-call performance problem surfaces in a specific screen.
- Identity headers (`X-DMS-Principal`/`X-DMS-Username`/`X-DMS-Roles`) are
  still not consumed by EVERY backend service — many endpoints that need a
  principal still accept it explicitly as a parameter/body field (e.g.
  `permission-service`'s older `/check`, whose `principal_id` comes as a
  query parameter rather than from the header). Real header consumers by now:
  `search-service` (since P5-S4), `teamspace-service`/`auth-service`'s
  `/users/lookup` (since P14-S6), `document-service`'s
  share-link endpoints (since P14-S10), `permission-service`'s
  delegation endpoints/`workflow-service`'s task completion "on behalf of"
  (since P14-S11). **Until P14-S11, this header was incorrectly considered
  fully trustworthy** — a client could send it itself and thereby overwrite
  the real, JWT-derived identity (fixed, see
  [ADR 0049](../adr/0049-gateway-header-spoofing-fix-strip-client-x-dms-headers.md)).
  **The `X-DMS-Maintenance-Active` header (4.8, since P6-S6) is consumed by
  two services** (`auth-service`'s `/login`, `workflow-service`'s
  instance start/task completion) — see "Emergency Shutdown / Maintenance Mode" above.
  **`X-DMS-Client-IP` (Post-Roadmap Phase 41 Session 3, 5.5, ADR 0157) has exactly one consumer**
  (`auth-service`'s fine-grained user tracking) — no dedicated gateway-level test for the forwarding
  itself (would need a synthetic header-echoing test target with no existing precedent in this
  service's test suite); verified instead via live E2E through the real running gateway with a real
  login, see `docs/services/auth-service.md` "Fine-Grained User Tracking".
- ~~Backend service ports remain directly published in the Docker Compose
  environment (developer convenience) — a genuine network perimeter that
  makes backends reachable exclusively via the gateway is a later
  deployment step.~~ — **closed in Phase 78 Session 2** (gap-analysis round
  after Phase 77, ADR 0230): all 31 domain backend services' `ports:`
  mappings in `infra/docker-compose.yml` now bind to `127.0.0.1` explicitly
  instead of the implicit `0.0.0.0` — unreachable from another machine on
  the same network (the actual exploitable shape this gap named), while
  `localhost`/`127.0.0.1` access on the host itself (this project's own
  extensively-used dev/test convention, and legitimate inter-container
  traffic, which never goes through host port mappings at all) is
  completely unaffected. `gateway-service` itself and the six frontend apps
  deliberately stay on `0.0.0.0` — a browser on another machine on the LAN
  is a legitimate use case for those two, unlike a direct backend-service
  call. Kubernetes/Helm deployments were already unaffected (`ClusterIP`
  Services by default, no `NodePort`/`LoadBalancer` anywhere in the chart) —
  this was a Docker Compose-only gap.
- Since P25-S4, least-open-connections selection is used instead of random
  instance selection (see "Instance Selection / Load Balancing" above), but it remains
  **not latency-aware** — an instance with few open requests, but a high
  response time, is neither detected nor avoided as a result. The
  counter is also purely per gateway replica (not a
  cluster-wide value, deliberately so — see above), unlike the
  rate-limit counter shared via Redis since P25-S3.
- Redis runs without auth/TLS in the bundled dev/test stack (dev-only, the
  same stance as Postgres/NATS/MinIO in this stack) — a real installation
  would need to provide its own credentials/network segmentation for the
  `redis` service, which is not modeled here.

## Published API contract (P105-S29, [ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md))

- **Endpoints:**
  - `GET /api/openapi.json` (public, `Cache-Control: max-age=300`): the contract;
  - `GET /api/docs`: the reference as plain HTML rendered by `contract.py` — German, skip link,
    tables in named focusable scroll boxes, no script or CDN; axe without findings at 1400 and
    320 px, light and dark.
- **Source:** the file `docs/api/og-doc-api.json`, copied into the image (`api_contract_path`). It is
  served from the image rather than merged from the live services, so it stays complete while one is
  down and is exactly what the release was checked against.
- **Deprecation:** a response of an operation the contract marks `deprecated` gets `Deprecation`
  (`@<epoch>` from `x-deprecated-since`), `Sunset` (HTTP date from `x-sunset`) and
  `Link: </api/docs#…>; rel="deprecation"`. The match runs against the contract's path templates;
  the headers are exposed through CORS.

## Rate limit per Fachverfahren (P105-S28, [ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md))

A token with the claim `dms_integration_client` (a Fachverfahren's machine client) is counted in a
bucket of its own, `integration-client:<id>`, with the limit from its `dms_rate_limit` claim. The claim
is per minute and scaled to `rate_limit_window_seconds`; when it is missing or invalid the default
applies. An integration never eats into people's limits, and an admin sets the limit per client.
`RateLimiter.allow(key, max_requests=None)` takes the override.

## Rate-limit exemption (P94-S3, [ADR 0261](../adr/0261-hygiene-trusted-service-reads-network-policies-test-debris.md))

`DMS_RATE_LIMIT_EXEMPT_PRINCIPALS`: verified token `sub`s (comma-separated) the per-principal limit doesn't
count. Empty by default; only a principal set after the token check can match, client headers are
stripped. The dev compose stack exempts `2` (the e2e account `users-admin`), whose three UI suites back to
back had exceeded 600/min. Test: `test_rate_limit_exempt_principal_is_not_limited`.

## Bulkhead per upstream and single-flight lookups (P95-S1a, [ADR 0262](../adr/0262-gateway-bulkhead-and-single-flight.md))

- **Per upstream service type** its own `httpx.AsyncClient` and a concurrency limit
  (`DMS_UPSTREAM_MAX_CONCURRENCY_DEFAULT`, default 64; overrides `DMS_UPSTREAM_MAX_CONCURRENCY`, e.g.
  `workflow-service=32`). A full share waits at most `DMS_UPSTREAM_QUEUE_WAIT_SECONDS` (1 s), then `503`
  with `Retry-After: 1`. Before, one shared pool let a stalled service starve every route (P95-S1).
- **Registry resolution and maintenance-mode state:** fetched once per expiry (single-flight), on a pool
  of their own (`DMS_CONTROL_POOL_MAX_CONNECTIONS`, 10; `DMS_CONTROL_TIMEOUT_SECONDS`, 5).
- **Sensors:** `gateway.upstream.in_use` and `gateway.upstream.refused`, label `upstream`.
- **Tests:** `test_upstream.py` (single-flight, bulkhead, limit parsing),
  `test_a_stalled_upstream_no_longer_slows_another` in `test_api.py`.

## Exposed response headers (P102-S6, [ADR 0277](../adr/0277-form-letters.md))

`CORSMiddleware` gets `expose_headers` for `X-Form-Letter-Count`, `X-Form-Letter-Missing` and
`X-Form-Letter-Pages`: user-ui reads the size of a form-letter series, the fields without a value and a
letter's page count from document-service's preview. Without exposing them the browser hides them.

## HTTP Basic on OData routes (P105-S34, [ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md))

Excel and Power BI speak only HTTP Basic. On the route prefixes in `basic_auth_routes` (default
`integration-service:odata`):
- a request without `Authorization` gets `401` with `WWW-Authenticate: Basic realm="OG Doc", charset="UTF-8", Bearer`,
  so the tools ask for credentials;
- `Authorization: Basic …` is exchanged through auth-service `POST /login` (a `fv-…` id runs the client
  credentials grant, P105-S28) and the token validated as usual; it is cached in memory by a hash of the
  header for `basic_auth_cache_seconds` (240), at most its lifetime less 30 s;
- new exchanges are rate-limited per client address (`basic_auth_max_attempts` per window);
- a person's credentials are refused unless `basic_auth_allow_persons` is set; a token without the
  `dms_integration_client` claim is a person's;
- a Bearer token works there as everywhere. Elsewhere Basic is never accepted.

## Tenants: platform routes and brokered people (P105-S49/S50, [ADR 0288](../adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md))

- **Public platform routes:** `GET auth-service:platform/share-notices`, `POST …/ack` and
  `POST …/inbox` (P105-S49), and `GET`/`POST auth-service:platform/broker` and
  `POST auth-service:platform/tenant-directory` (P105-S50) pass without a token, like
  `platform/identity`. auth-service checks the platform key; fleet-management relays share notices and
  applies brokering through them.
- **Brokered people:** in a tenant with a Keycloak of its own, a person who came through the
  platform's identity provider carries `og_external` in their Keycloak token. The gateway refuses
  such a token (`401`) before any rate limit: they get in only with auth-service's local guest token,
  which never carries the claim.
