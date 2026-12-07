from pathlib import Path

from dms_common import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "gateway-service"

    registry_service_base_url: str = "http://localhost:8001"
    instance_cache_ttl_seconds: float = 5.0
    monitoring_service_base_url: str = "http://localhost:8026"

    keycloak_base_url: str = "http://localhost:8080"
    keycloak_realm: str = "dms"
    keycloak_client_id: str = "dms-api"
    # P105-S10: the realm's address as browsers see it - tokens from a
    # browser redirect (SSO, SAML) carry it as their issuer. None: only the
    # internal issuer.
    keycloak_public_base_url: str | None = None
    # P105-S43 (ADR 0288): set when the Keycloak realm is shared by several
    # tenant installations - only tokens carrying this tenant (`og_tenant`)
    # get in, and roles come from this tenant's client (`keycloak_client_id`)
    # instead of the realm. Unset for a standalone or dedicated Keycloak.
    keycloak_tenant: str | None = None

    # Auth decoupling from Keycloak (post-roadmap feature, Phase 18, ADR
    # 0063): since Phase 18, `auth-service` can issue tokens for local
    # technical accounts (superuser, domain admins in the future) in
    # addition to Keycloak itself - the gateway must additionally know
    # their JWKS to validate such tokens, see `_build_token_validator`.
    # Direct address (as with every other east-west call in this project),
    # no registry resolution needed, since `TokenValidator` only fetches
    # the JWKS lazily when the first local token actually needs validation.
    auth_service_base_url: str = "http://localhost:8003"

    # Browser frontends (user-ui/admin-ui, concept 8) run on a different
    # origin than the gateway - without CORS approval, the preflight
    # OPTIONS request already fails with 405, before the actual request is
    # even sent (curl-based tests don't cover this, since curl doesn't set
    # an Origin header and therefore doesn't trigger a preflight).
    cors_allowed_origins: list[str] = ["http://localhost:3000", "http://localhost:3001"]

    # "{service_type}:{path}" (path without leading slash, exact match) -
    # routes that must be reachable without a bearer token, first and
    # foremost login/refresh itself (you need a token to get a token, after
    # all). Since P6-S9, additionally the two federation-hub inbound
    # endpoints (7.4) - the hub is not a logged-in principal, it
    # authenticates instead via its own signature
    # (`X-Federation-Hub-Signature`, see
    # `workflow_service.main._verify_hub_signature`).
    # Since P13-S2, additionally four routes for the independently operated
    # `fleet-management-service` (3a) - it likewise has no logged-in
    # principal of this installation. The two read routes were already
    # ungated before gateway access (`registry-service`/`license-service`
    # never require a principal there); the two write routes instead check
    # the installation-wide `DMS_FLEET_AGENT_API_KEY` server-side (see
    # `_is_fleet_agent()` there) - the gateway itself does not know this
    # key, it only passes the `Authorization` header through untouched (no
    # more Keycloak token requirement on these four paths).
    # Since P14-S10, additionally the two public share-link endpoints
    # (4.2a) - anonymous viewers do not have a bearer token, the share
    # link's own token instead travels along as a query parameter
    # (`?token=`, see document-service.main._resolve_active_share_link),
    # so that these two entries can remain simple, static exact-match
    # strings, without changing wildcard/matching logic on the gateway
    # itself.
    # Since P15-S4, additionally the federated contact search (2.5/7.4) - a
    # peer installation has no bearer token of this installation, it
    # authenticates instead via `X-Installation-Signature` (see
    # auth_service.main.federated_search_inbound, same principle as
    # workflow-service's federation/inbound above).
    # Since P17-S1, `config-service:config/import` replaced (not just
    # supplemented) by `config-service:config/fleet-import`: the old,
    # shared path for both the fleet-agent key and real, logged-in admins
    # meant the gateway never validated a bearer token for ANY call to this
    # path - `X-DMS-Principal` therefore always stayed empty even for real
    # admins, the RBAC branch of `config-service`'s
    # `_require_import_permission` was effectively unreachable (found at
    # P17-S1, when the first admin-UI integration for configuration
    # packages, 14.1, was built). `POST /config/import` is now a regular
    # path requiring a Keycloak token; only the new, dedicated
    # `config/fleet-import` path remains public, see
    # `config_service.main.fleet_import_config`.
    public_routes: list[str] = [
        "auth-service:login",
        "auth-service:refresh",
        "auth-service:users/directory/federated-search-inbound",
        "workflow-service:federation/inbound",
        "workflow-service:federation/inbound-result",
        "registry-service:installation",
        "license-service:license/status",
        "license-service:license",
        "config-service:config/fleet-import",
        "document-service:public/share-links",
        "document-service:public/share-links/content",
        # SSO/automatic login (post-roadmap feature): the login entry point
        # itself and the code-exchange callback - at this point no DMS
        # token exists yet for the bearer check to verify.
        "auth-service:oidc/authorize",
        "auth-service:oidc/callback",
        # P105-S10: the login page asks whether SSO is on and which SAML
        # identity providers to offer - before any token exists. Until then
        # `GET /sso-config` needed a token, so the SSO redirect never
        # started from the login page. Its `PUT` stays gated.
        "GET auth-service:sso-config",
        "GET auth-service:saml-idps/public",
        # Branding config (7.3/8, P69-S2, ADR 0201) - `GET .../branding`
        # must be reachable from the LOGIN screen, before any token exists
        # (same reasoning as `registry-service:installation` above). Unlike
        # every entry above, this path's `PUT` counterpart must stay
        # gated (`admin.object_config`, checked server-side at
        # registry-service) - the first public route this project has ever
        # needed to be public for one method but not another on the exact
        # same path, hence the new `"GET "`-prefixed form below (see
        # `proxy()`'s `method_route_key` for the matching rule: a bare
        # entry like the ones above stays method-agnostic/unchanged).
        "GET registry-service:installation/branding",
        # The operator's part of the accessibility statement (P105-S25,
        # ADR 0286 Decision 5): every app's „Barrierefreiheit" page is linked
        # from the login screen and must show the feedback contact before
        # any token exists. `PUT` stays gated like branding's.
        "GET registry-service:installation/accessibility",
        # Replica summary for fleet-management (P87-S3, ADR 0241 Decision 5)
        # - like `license-service:license`, checked server-side against the
        # installation's `DMS_FLEET_AGENT_API_KEY`; GET only.
        "GET registry-service:replicas/summary",
        # Schema state for fleet-management's verify gate (P106-S4, ADR 0290):
        # gated the same way by the fleet-agent key; GET only.
        "GET registry-service:schema/summary",
        # P105-S44 (ADR 0288): the platform fetches a tenant's directory and
        # SAML settings and reports back what it applied to the shared
        # Keycloak - checked by auth-service against DMS_FLEET_AGENT_API_KEY,
        # and only on a tenant installation.
        "GET auth-service:platform/identity",
        "POST auth-service:platform/identity/result",
        # P105-S49: the platform relays share notices between tenants - the
        # same platform key, checked by auth-service.
        "GET auth-service:platform/share-notices",
        "POST auth-service:platform/share-notices/ack",
        "POST auth-service:platform/share-notices/inbox",
        # P105-S50: brokering with a tenant's own Keycloak and the platform's
        # tenant directory for it - the same platform key.
        "GET auth-service:platform/broker",
        "POST auth-service:platform/broker",
        "POST auth-service:platform/tenant-directory",
    ]

    # Emergency shutdown (4.8, P6-S6): while maintenance mode is active,
    # all proxied requests are rejected with 503, except these routes
    # (login/refresh/me/superuser status remain reachable, so at least the
    # superuser can log in - `auth-service` itself rejects any other
    # username, see `POST /login` there; the two maintenance-mode endpoints
    # themselves must naturally remain reachable during the lock).
    maintenance_mode_allowed_routes: list[str] = [
        "auth-service:login",
        "auth-service:refresh",
        "auth-service:me",
        "auth-service:superuser/status",
        # SSO/automatic login (post-roadmap feature): same reasoning as for
        # "auth-service:login" above - even during active maintenance mode,
        # at least the superuser must be able to log in, regardless of
        # which of the two login paths is used.
        "auth-service:oidc/authorize",
        "auth-service:oidc/callback",
        "GET auth-service:sso-config",
        "GET auth-service:saml-idps/public",
        "permission-service:maintenance-mode",
        "permission-service:maintenance-mode/lift",
        # Branding config (P69-S2, ADR 0201) - the login screen (reachable
        # during maintenance, see "auth-service:login" above) must still
        # render the installation's own branding; `PUT` stays blocked
        # during maintenance like any other config-mutating route.
        "GET registry-service:installation/branding",
        # The accessibility statement's contact (P105-S25): barriers must be
        # reportable during maintenance too.
        "GET registry-service:installation/accessibility",
    ]
    maintenance_cache_ttl_seconds: float = 5.0

    # User feedback: 120/60s triggered 429 very quickly during completely
    # normal interactive use - a single page load of the three-column
    # workspace already fires a dozen parallel calls (folders, documents,
    # favorites, approval configuration, reference-number config, object
    # types, maintenance-mode poll every 30s, ...), real clicking easily
    # exceeded 120 within a minute as a result - not a bug in the client or
    # auth, just a default sized too tightly for this SPA (see
    # PROGRESS.md). Sized significantly more generously, but remains a
    # real safety net against clients that genuinely run out of control.
    rate_limit_max_requests: int = 600
    rate_limit_window_seconds: float = 60.0
    # Verified principals (token `sub`, comma-separated) the limit doesn't
    # apply to (P94-S3). Empty by default; the dev stack exempts its e2e
    # account (`users-admin`, principal "2"), whose three UI suites back to
    # back exceeded the limit, failed at random and left test data behind
    # when their cleanup calls were refused. Not meant for production.
    rate_limit_exempt_principals: str = ""

    # HTTP Basic for tools that know nothing else (P105-S34, ADR 0287 Decision
    # 5: Excel, Power BI on the OData endpoint). On these route prefixes
    # (`<service>:<path prefix>`) the gateway exchanges Basic credentials for
    # a token through auth-service `POST /login` and caches it briefly.
    basic_auth_routes: list[str] = ["integration-service:odata"]
    # Whether a person's username and password are accepted there too, or
    # only a Fachverfahren client's id and secret (the default).
    basic_auth_allow_persons: bool = False
    basic_auth_cache_seconds: float = 240.0
    # Failed or new exchanges per client address and window, against guessing.
    basic_auth_max_attempts: int = 30

    @property
    def rate_limit_exempt(self) -> frozenset[str]:
        return frozenset(
            p.strip() for p in self.rate_limit_exempt_principals.split(",") if p.strip()
        )

    # Shared store for rate limiting (since P25-S3, ADR 0097) - replaces
    # the original in-process `dict` (ADR 0005), so multiple horizontally
    # scaled gateway instances see the same counter per client. Points by
    # default to the new `redis` service in `infra/docker-compose.yml`
    # (internal Compose DNS).
    redis_url: str = "redis://localhost:6379/0"
    # The published API contract (P105-S29, ADR 0287): written by
    # scripts/api-contract.py, copied into the image; the repository's copy by
    # default (services/gateway-service/src/gateway_service -> repo root).
    api_contract_path: str = str(Path(__file__).resolve().parents[4] / "docs/api/og-doc-api.json")

    upstream_timeout_seconds: float = 30.0

    # Bulkhead per upstream service type (P95-S1a, ADR 0262): concurrent
    # proxied requests per service type, each with its own connection pool.
    # A request that finds its service's share full waits at most
    # `upstream_queue_wait_seconds`, then gets `503` with `Retry-After`.
    # Overrides: "workflow-service=32,document-service=128".
    upstream_max_concurrency_default: int = 64
    upstream_max_concurrency: str = ""
    upstream_queue_wait_seconds: float = 1.0
    # The gateway's own lookups (registry resolution, maintenance-mode state)
    # get a small pool of their own, so proxied traffic can't starve them.
    control_pool_max_connections: int = 10
    control_timeout_seconds: float = 5.0
