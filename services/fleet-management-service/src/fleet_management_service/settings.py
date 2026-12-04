from dms_common import BaseServiceSettings


class Settings(BaseServiceSettings):
    """The fleet-/license-management service (3a) is deliberately **not** an
    internal service of a single installation - an operator overseeing
    multiple installations runs it independently of them (same architectural
    pattern as `federation-hub-service`, ADR 0028). It therefore does not
    register with a `registry-service`
    (`BaseServiceSettings.registry_service_base_url`/`self_address` remain
    unused) and has no event-bus producer/consumer. For local
    development/testing it is nonetheless included in
    `infra/docker-compose.yml` (dev-only convenience) - an operator would run
    it separately in production, see
    docs/services/fleet-management-service.md."""

    service_name: str = "fleet-management-service"

    postgres_dsn: str = "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms"

    # Timeout for outgoing calls to a managed installation via its gateway
    # (status query/license push/provisioning) - more generous than plain
    # health checks, since `POST .../config/import` performs multiple
    # owner-service calls in sequence (see config-service).
    agent_request_timeout_seconds: float = 30.0

    # P54-S1/ADR 0172: gates every endpoint except `/healthz` via
    # `Authorization: Bearer <fleet_operator_key>` - the same
    # `hub_operator_key` mechanism `federation-hub-service` already uses
    # (ADR 0039/0162). `None` by default - fully locks the API until an
    # operator deliberately configures this, same fail-closed default.
    fleet_operator_key: str | None = None

    # P67-S1: this service is now called directly by a browser (admin-ui),
    # bypassing the gateway (which normally handles CORS for every other
    # admin-ui-visible service) - same reasoning/same default as
    # `federation-hub-service.settings.Settings.cors_allowed_origins`, never
    # needed before this session since no admin-ui ever called this service.
    cors_allowed_origins: list[str] = ["http://localhost:3000", "http://localhost:3001"]

    # --- Tenant platform (P105-S45, ADR 0288) -------------------------------
    # The platform's shared Keycloak, reached with the master realm's admin,
    # which only the platform holds: fleet-management sets up a tenant's
    # client and service account, applies its directory and SAML settings,
    # and suspends or removes it. Unset: tenants with a shared Keycloak can't
    # be created (`409`).
    platform_keycloak_url: str | None = None
    platform_keycloak_public_url: str | None = None
    platform_keycloak_admin_username: str = "admin"
    platform_keycloak_admin_password: str | None = None
    platform_tenant_realm: str = "mandanten"
    # P105-S49: how often notices about shares across tenants are relayed
    # from the sharing tenant to the home tenants (seconds; 0 = only on
    # `POST /share-notices/relay`).
    share_relay_interval_seconds: int = 60
    # How a tenant's Kubernetes release reaches the shared components (Helm
    # values in the bundle); the development platform's relays need none.
    platform_postgres_host: str = "platform-postgres"
    platform_nats_host: str = "platform-nats"
    platform_s3_endpoint: str = "http://platform-minio:9000"
    platform_keycloak_internal_url: str = "http://platform-keycloak:8080"
    # P105-S51: the Kubernetes namespace of the platform's shared components,
    # for the NetworkPolicies of a tenant release.
    platform_namespace: str = "platform"
