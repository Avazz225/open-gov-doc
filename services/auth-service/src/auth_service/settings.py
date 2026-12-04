from dms_common import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "auth-service"

    postgres_dsn: str = "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms"

    keycloak_base_url: str = "http://localhost:8080"
    # SSO/automatic login (post-roadmap feature): the Keycloak URL reachable
    # from the BROWSER for the redirect flow (`GET /oidc/authorize` returns
    # an `authorization_url` the browser navigates to itself). May differ
    # from `keycloak_base_url` - in the Docker Compose stack, `auth-service`
    # talks to Keycloak internally via `http://keycloak:8080`, but the
    # user's browser doesn't know this hostname and needs the externally
    # mapped `http://localhost:8080` instead. Falls back to
    # `keycloak_base_url` if not set (e.g. tests/local development without
    # Docker, where both are identical).
    keycloak_public_base_url: str | None = None
    keycloak_realm: str = "dms"
    # P105-S8 (ADR 0284): the AD/LDAP directory. The key the bind password
    # is encrypted with (base64 of 32 bytes); the networks/hosts an LDAP URL
    # may point to besides public addresses; how often the reconciliation
    # (locking after Keycloak's syncs) runs.
    directory_credentials_key: str | None = None
    directory_allowed_networks: list[str] = []
    directory_reconcile_seconds: float = 300.0
    # P105-S9: how often the directory groups are mirrored into
    # permission-service (also right after every manual sync).
    directory_group_sync_seconds: float = 300.0
    # P105-S10 (ADR 0284): the networks/hosts a SAML metadata URL may point
    # to besides public addresses (Keycloak fetches it).
    saml_allowed_networks: list[str] = []
    keycloak_client_id: str = "dms-api"
    keycloak_client_secret: str = "dms-api-dev-secret"
    keycloak_admin_username: str = "admin"
    keycloak_admin_password: str = "admin_dev_only"
    # P105-S43 (ADR 0288): set when the realm is shared by several tenant
    # installations (see tenancy.py). Then this service manages only its
    # tenant's people, roles (client roles of `keycloak_client_id`) and
    # Fachverfahren clients, accepts only tokens carrying its tenant, and
    # works with its own service account (`<tenant>-auth-admin`, created by
    # scripts/platform/tenant-keycloak.py) instead of the master admin above,
    # which it never needs in this mode.
    keycloak_tenant: str | None = None
    # P105-S50: a tenant of the platform with a Keycloak of its own names
    # itself here (its realm isn't shared, so `keycloak_tenant` stays empty).
    # Shares across tenants, their notices and brokering then work with this
    # id; the people of its realm are all its own, except those who came
    # through the platform's identity provider (guests).
    platform_tenant: str | None = None
    keycloak_admin_client_id: str | None = None
    keycloak_admin_client_secret: str | None = None

    permission_service_base_url: str = "http://localhost:8004"
    monitoring_service_base_url: str = "http://localhost:8026"
    # P55-S2: `DELETE /users/{id}` cross-service cleanup - removes the
    # deleted user's teamspace memberships too, not just Keycloak/
    # permission-service state.
    teamspace_service_base_url: str = "http://localhost:8032"

    # License limit block on new user creation (concept 9.3, Post-Roadmap
    # Phase 42 Session 2) - brings the "users" dimension to parity with
    # document-service's existing "documents"/"storage_gb" blocking
    # (`POST /users` only, matching `POST /documents`'s "only genuine new
    # creations" scope). Fail-open (TTL cache) if license-service is
    # unreachable, same convention as document-service's client.
    license_service_base_url: str = "http://localhost:8023"
    license_limit_cache_ttl_seconds: float = 30.0
    # First consumer of this service (P6-S5, superuser break-glass, 4.6).
    subjects: list[str] = ["permission.approval.approved"]

    # Break-glass activation (4.6): deliberate simplification of a single
    # absolute expiry timestamp instead of separate total-duration/
    # inactivity timers (see ADR 0023) - enforced via the same poll-loop
    # approach as workflow-service's SLA time monitoring (ADR 0020).
    superuser_activation_minutes: int = 30
    superuser_poll_interval_seconds: float = 30.0

    # Federated contact directory search (2.5/7.4, P15-S4) - own
    # registration independent of workflow-service's Federation Hub
    # participation (see models.py). Deliberately opt-in: stays
    # `None`/`False` until an installation explicitly configures this -
    # "no automatic side effect of the existing federation feature"
    # (concept 2.5, verbatim).
    federation_hub_base_url: str | None = None
    federated_directory_enabled: bool = False
    installation_gateway_base_url: str = "http://gateway-service:8000"

    # SSO/automatic login (post-roadmap feature, Kerberos/SPNEGO via
    # Keycloak): the browser redirect flow (`standardFlowEnabled` +
    # redirect URIs) is ALWAYS set up, independent of Kerberos - this is
    # the part that works even without Kerberos configuration (fallback to
    # Keycloak's own hosted login form). Only the Kerberos part itself is
    # tied to these three values; if one is missing, `_ensure_kerberos` in
    # bootstrap.py is cleanly skipped (no domain controller/keytab needed
    # in a fresh/sandbox-like installation to make SSO usable at all).
    kerberos_enabled: bool = False
    kerberos_realm: str | None = None
    kerberos_server_principal: str | None = None
    kerberos_keytab_path: str | None = None

    # Allowed origins for `redirect_uri` in `GET /oidc/authorize`
    # (open-redirect protection) - same list-setting pattern as
    # gateway-service's `cors_allowed_origins`. Deliberately only user-ui in
    # this session (see ADR) - further frontends follow the same pattern as
    # needed.
    sso_redirect_uri_allowed_origins: list[str] = ["http://localhost:3000"]

    # Auth decoupling from Keycloak (post-roadmap feature, Phase 18, ADR
    # 0063): validity duration of tokens for local technical accounts
    # (superuser, future domain admins) - independent of
    # `superuser_activation_minutes` above, which limits the break-glass
    # ACTIVATION (how long `enabled=True` stays), not the lifetime of a
    # single token. Values are oriented on Keycloak's own default token
    # lifetimes.
    local_access_token_ttl_seconds: int = 300
    local_refresh_token_ttl_seconds: int = 1800

    # Fine-grained user tracking (5.5, Post-Roadmap Phase 41 Session 3, ADR
    # 0157) - the retention period itself is a DB-backed, admin-editable
    # config (`UserTrackingRetentionConfig`, concept default 7 days), same
    # pattern as document-service's `RetentionConfig`; this is only the
    # poll cadence for the purge loop that enforces it.
    tracking_retention_poll_interval_seconds: float = 3600.0


def tenant_id(settings: "Settings") -> str | None:
    """This installation's tenant on the platform, shared realm or not."""
    return settings.keycloak_tenant or settings.platform_tenant or None


def dedicated_tenant(settings: "Settings") -> bool:
    """A platform tenant with a Keycloak of its own (P105-S50)."""
    return bool(settings.platform_tenant) and not settings.keycloak_tenant
