import asyncio
import base64
import contextlib
import hmac
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from urllib.parse import urlparse

import httpx
from dms_auth_client import (
    InvalidTokenError,
    MultiIssuerTokenValidator,
    TokenValidator,
    keycloak_validators,
    make_current_user_dependency,
    token_roles,
    token_tenants,
)
from dms_common import configure_logging
from dms_common.api_contract import BETA, PUBLIC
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
from dms_registry_client import maybe_start_registration
from dms_tenant_identity import broker
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from keycloak.exceptions import KeycloakError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from auth_service import (
    ad_group_mapping,
    admin_users,
    dedicated,
    directory,
    directory_federation,
    domain_admins,
    federation_crypto,
    integration_clients,
    keycloak_client,
    local_token_issuer,
    metrics,
    saml,
    shares,
    superuser,
    tenancy,
    tracking,
)
from auth_service.admin_users import UserAlreadyExistsError, UserNotFoundError, build_admin_client
from auth_service.bootstrap import (
    DOMAIN_ADMIN_ACCOUNTS,
    ensure_realm_and_client,
    ensure_tenant_client,
)
from auth_service.consumer import start_consuming
from auth_service.directory_federation import CONTACT_DIRECTORY_CAPABILITY
from auth_service.federation_hub_client import FederationHubClient
from auth_service.keycloak_client import InvalidCredentialsError
from auth_service.license_client import LicenseLimitClient
from auth_service.models import (
    AdGroupRoleMapping,
    Base,
    FederationIdentity,
    SamlIdp,
    SsoConfig,
    TechnicalAccount,
    TenantShare,
    UserTrackingConfig,
)
from auth_service.permission_client import (
    GuestRefusedError,
    PermissionServiceClient,
    RoleAssignmentPendingApprovalError,
    RoleNotFoundError,
)
from auth_service.schemas import (
    AdGroupCompositeRuleActionResult,
    AdGroupCompositeRuleIn,
    AdGroupCompositeRuleOut,
    AdGroupMappingApprovalStatus,
    AdGroupMappingConfigBundle,
    AdGroupMappingDefaultRoleActionResult,
    AdGroupMappingDefaultRoleIn,
    AdGroupMappingDefaultRoleOut,
    AdGroupRoleMappingActionResult,
    AdGroupRoleMappingIn,
    AdGroupRoleMappingOut,
    DirectoryConfigActionResult,
    DirectoryConfigIn,
    DirectoryConfigOut,
    DirectoryEntryOut,
    DirectoryFederationStatusOut,
    DirectorySearchRequest,
    DirectoryStatusOut,
    DirectorySyncOut,
    DirectoryTestIn,
    FederatedDirectoryEntryOut,
    GuestShareOut,
    IntegrationClientCreate,
    IntegrationClientCreated,
    IntegrationClientExport,
    IntegrationClientImportResult,
    IntegrationClientOut,
    IntegrationClientSecret,
    IntegrationClientUpdate,
    LoginRequest,
    LogoutRequest,
    OidcAuthorizeOut,
    OidcCallbackRequest,
    PasswordReset,
    PlatformBrokerIn,
    PlatformIdentityResult,
    PreferencesUpdate,
    RealmRoleAssignmentIn,
    RealmRoleOut,
    RealmRolesRequest,
    ReceivedShareOut,
    RefreshRequest,
    SamlIdpActionResult,
    SamlIdpIn,
    SamlIdpOut,
    SamlIdpPublic,
    SamlSpInfo,
    ShareCreate,
    ShareNoticeAck,
    ShareNoticeInbox,
    ShareOut,
    SsoConfigIn,
    SsoConfigOut,
    SuperuserStatus,
    TenantDirectoryIn,
    TenantEntry,
    ThemePreference,
    TokenResponse,
    UserCreate,
    UserJoin,
    UserLookupOut,
    UserOut,
    UserTrackingConfigActionResult,
    UserTrackingConfigIn,
    UserTrackingConfigOut,
    UserTrackingRetentionConfigIn,
    UserTrackingRetentionConfigOut,
    UserTrackingSessionOut,
)
from auth_service.settings import Settings, dedicated_tenant, tenant_id
from auth_service.teamspace_client import TeamspaceClient

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)

_FEDERATION_IDENTITY_ID = 1
_SSO_CONFIG_ID = 1


async def _superuser_poll_loop() -> None:
    """Enforces the time limit of the break-glass activation (4.6) - same
    poll-instead-of-push principle as workflow-service's SLA time
    monitoring (ADR 0020), applied to a `technical_account` row instead of
    a Keycloak attribute since Phase 18 (ADR 0063)."""
    while True:
        try:
            if await superuser.deactivate_if_expired(app.state.session_factory):
                await publish_event(
                    "auth.superuser.deactivated",
                    {"reason": "expired"},
                    actor="system:superuser-poll",
                )
        except Exception:
            logger.exception(
                "Superuser-Poll-Tick fehlgeschlagen - wird beim nächsten Tick erneut versucht."
            )
        await asyncio.sleep(settings.superuser_poll_interval_seconds)


async def _tracking_retention_poll_loop() -> None:
    """Enforces the configurable retention period of fine-grained user
    tracking data (5.5, Post-Roadmap Phase 41 Session 3, ADR 0157) - same
    poll-instead-of-push idiom as `_superuser_poll_loop` above, but a
    deliberately SEPARATE loop rather than a second phase of it: purging
    tracking rows and enforcing the break-glass time limit are unrelated
    concerns, and a slow/failing purge tick must never delay superuser
    auto-deactivation (or vice versa)."""
    while True:
        try:
            async with app.state.session_factory() as session:
                config = await tracking.get_or_create_retention_config(session)
                purged = await tracking.purge_expired_sessions(
                    session, retention_days=config.retention_days
                )
                await session.commit()
                if purged:
                    logger.info("Tracking-Aufbewahrung: %s abgelaufene Einträge gelöscht.", purged)
        except Exception:
            logger.exception(
                "Tracking-Aufbewahrungs-Poll-Tick fehlgeschlagen - wird beim nächsten Tick "
                "erneut versucht."
            )
        await asyncio.sleep(settings.tracking_retention_poll_interval_seconds)


async def _end_directory_sessions(user_id: str) -> None:
    """Ends a directory user's Keycloak sessions (ADR 0284 Decision 2), so
    no refresh token works afterwards. A user Keycloak no longer has (gone
    from the directory) has none left to end."""
    try:
        await asyncio.to_thread(app.state.keycloak_admin.user_logout, user_id)
    except KeycloakError as exc:
        if exc.response_code != 404:
            logger.warning("Sitzungen von %s nicht beendet: %s", user_id, exc)


async def _publish_directory_reconcile(result, actor: str) -> None:
    if result is None:
        return
    for entry in result.locked:
        await publish_event("auth.directory.user_locked", entry, actor=actor)
    for entry in result.unlocked:
        await publish_event("auth.directory.user_unlocked", entry, actor=actor)


async def _directory_reconcile_loop() -> None:
    """Locks what the directory locked between Keycloak's own periodic
    syncs (P105-S8, ADR 0284 Decision 2) - same poll idiom as the loops
    above. Does nothing while the directory is off."""
    while True:
        await asyncio.sleep(settings.directory_reconcile_seconds)
        try:
            async with app.state.session_factory() as session:
                config = await directory.get_config(session)
                if not (config.enabled and config.component_id):
                    await session.commit()
                    continue
                try:
                    result = await directory.reconcile_now(
                        session, app.state.keycloak_admin, config, _end_directory_sessions
                    )
                except KeycloakError as exc:
                    config.last_error = f"Sperrabgleich fehlgeschlagen: {exc}"[:500]
                    result = None
                await session.commit()
            await _publish_directory_reconcile(result, "system:directory-sync")
        except Exception:
            logger.exception("Verzeichnis-Abgleich fehlgeschlagen - nächster Versuch folgt.")


async def _mirror_directory_groups(*, only_if_active: bool) -> dict | None:
    """Mirrors the directory groups into permission-service (P105-S9, ADR
    0284 Decision 3) in a session of its own; a failure lands in
    `last_error`, the next tick tries again."""
    async with app.state.session_factory() as session:
        config = await directory.get_config(session)
        if only_if_active and not directory.mirror_active(config):
            await session.commit()
            return None
        try:
            result = await directory.mirror_now(
                session, app.state.keycloak_admin, app.state.permission_client, config
            )
        except Exception as exc:
            logger.warning("Gruppenspiegel fehlgeschlagen: %s", exc, exc_info=True)
            config.last_error = f"Gruppenspiegel fehlgeschlagen: {exc}"[:500]
            result = None
        await session.commit()
        return result


async def _directory_group_mirror_loop() -> None:
    """Keeps the mirrored directory groups equal to Keycloak's (P105-S9)."""
    while True:
        await asyncio.sleep(settings.directory_group_sync_seconds)
        try:
            await _mirror_directory_groups(only_if_active=True)
        except Exception:
            logger.exception("Gruppenspiegel-Tick fehlgeschlagen - nächster Versuch folgt.")


async def _apply_approved_directory_config(payload: dict, initiated_by, actor) -> None:
    """The four-eyes path of `PUT /directory-config` (consumer.py)."""
    encrypted = payload.get("bind_password_encrypted")
    async with app.state.session_factory() as session:
        config = await directory.save_and_apply(
            session,
            app.state.keycloak_admin,
            settings,
            payload["values"],
            base64.b64decode(encrypted) if encrypted else None,
            updated_by=initiated_by,
        )
        await session.commit()
        event = _directory_event_payload(config, password_changed=encrypted is not None)
    await publish_event("auth.directory_config.updated", event, actor=actor)
    # Mirror on, off or narrowed: the groups follow right away.
    await _mirror_directory_groups(only_if_active=False)


async def _ensure_federation_identity(
    session_factory,
) -> FederationHubClient | None:
    """One-time self-registration with the Federation Hub for the federated
    contact directory search (2.5/7.4, P15-S4) - opt-in, stays `None`
    without a configured `settings.federation_hub_base_url`. Same pattern
    as `workflow_service.main._ensure_federation_identity` (ADR 0028/0039),
    deliberately a separate installation in the same address book here,
    independent of workflow-service's registration (see
    `models.FederationIdentity` docstring/ADR 0054)."""
    if not settings.federation_hub_base_url:
        return None
    client = FederationHubClient(settings.federation_hub_base_url)
    callback_base_url = f"{settings.installation_gateway_base_url}/api/auth-service"
    async with session_factory() as session:
        identity = await session.get(FederationIdentity, _FEDERATION_IDENTITY_ID)
        if identity is None:
            # Same "kein Hard-Dependency" guarantee as the re-registration
            # branch below - a Hub-side rejection/outage on this
            # installation's very FIRST registration attempt must not
            # crash startup either (previously did: an uncaught exception
            # here aborted `lifespan()` entirely, so any genuinely fresh
            # installation whose callback_base_url the Hub rejects - e.g.
            # the private-address SSRF guard, Phase 60 - or any
            # environment without the Hub reachable yet, could never start
            # at all). Left unregistered, retried on next restart.
            try:
                private_pem, public_pem = federation_crypto.generate_keypair()
                installation_id = str(uuid.uuid4())
                await client.register(
                    installation_id=installation_id,
                    private_key_pem=private_pem,
                    display_name=f"{settings.installation_display_name} (Kontakte)",
                    callback_base_url=callback_base_url,
                    public_key_pem=public_pem.decode("utf-8"),
                    version="1.0",
                    min_compatible_peer_version="1.0",
                    supported_process_types=[CONTACT_DIRECTORY_CAPABILITY],
                )
            except Exception:
                logger.warning(
                    "federation_hub_initial_registration_failed - Kontaktsuche bleibt "
                    "deaktiviert, kein Hard-Dependency dieser Installation.",
                    exc_info=True,
                )
            else:
                identity = FederationIdentity(
                    id=_FEDERATION_IDENTITY_ID,
                    installation_id=installation_id,
                    private_key_pem=private_pem,
                    public_key_pem=public_pem,
                    created_at=datetime.now(UTC),
                )
                session.add(identity)
                await session.commit()
        else:
            try:
                await client.register(
                    installation_id=identity.installation_id,
                    private_key_pem=identity.private_key_pem,
                    display_name=f"{settings.installation_display_name} (Kontakte)",
                    callback_base_url=callback_base_url,
                    public_key_pem=identity.public_key_pem.decode("utf-8"),
                    version="1.0",
                    min_compatible_peer_version="1.0",
                    supported_process_types=[CONTACT_DIRECTORY_CAPABILITY],
                )
            except Exception:
                logger.warning(
                    "federation_hub_reregistration_failed - Kontaktsuche bleibt beim vorherigen "
                    "Registrierungsstand, kein Hard-Dependency dieser Installation.",
                    exc_info=True,
                )
    return client


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    if settings.keycloak_tenant:
        # A shared realm (P105-S43, ADR 0288): only the tenant's own client,
        # with its own service account; the realm is the platform's.
        app.state.keycloak_admin = tenancy.build_tenant_admin(settings)
        ensure_tenant_client(app.state.keycloak_admin, settings)
    else:
        ensure_realm_and_client(settings)
        app.state.keycloak_admin = build_admin_client(settings)
    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)
    app.state.license_limit_client = LicenseLimitClient(
        settings.license_service_base_url, settings.license_limit_cache_ttl_seconds
    )
    app.state.teamspace_client = TeamspaceClient(settings.teamspace_service_base_url)

    engine = build_engine(settings.postgres_dsn)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS auth"))
        await conn.run_sync(Base.metadata.create_all)
        # P105-S9 (ADR 0284): columns added to an existing `directory_config`
        # (ad-hoc migration, like the other services).
        for column in (
            "groups_mirror BOOLEAN NOT NULL DEFAULT false",
            "groups_allow JSON",
            "last_mirror JSON",
            # P105-S11: Kerberos through the directory.
            "kerberos_enabled BOOLEAN NOT NULL DEFAULT false",
            "kerberos_realm VARCHAR(256)",
            "kerberos_server_principal VARCHAR(512)",
            "kerberos_keytab VARCHAR(1024)",
        ):
            await conn.execute(
                text(f"ALTER TABLE auth.directory_config ADD COLUMN IF NOT EXISTS {column}")
            )
        # P105-S44: the platform's apply step on a shared realm.
        for table in ("directory_config", "saml_idp"):
            for column in (
                "platform_state VARCHAR(16)",
                "platform_error TEXT",
                "platform_applied_at TIMESTAMPTZ",
            ):
                await conn.execute(
                    text(f"ALTER TABLE auth.{table} ADD COLUMN IF NOT EXISTS {column}")
                )
        # P105-S49: group shares and the home tenant's notice (S48's table).
        for statement in (
            "ALTER TABLE auth.tenant_share ALTER COLUMN guest_sub DROP NOT NULL",
            "ALTER TABLE auth.tenant_share ALTER COLUMN guest_username DROP NOT NULL",
            "ALTER TABLE auth.tenant_share ALTER COLUMN guest_email DROP NOT NULL",
            "ALTER TABLE auth.tenant_share ADD COLUMN IF NOT EXISTS guest_group VARCHAR(256)",
            "ALTER TABLE auth.tenant_share ADD COLUMN IF NOT EXISTS guest_group_id VARCHAR(128)",
            "ALTER TABLE auth.tenant_share ADD COLUMN IF NOT EXISTS notice_created_at TIMESTAMPTZ",
            "ALTER TABLE auth.tenant_share ADD COLUMN IF NOT EXISTS notice_revoked_at TIMESTAMPTZ",
            # P105-S52: suspended tenants in a dedicated tenant's directory.
            "ALTER TABLE auth.platform_tenant "
            "ADD COLUMN IF NOT EXISTS suspended BOOLEAN NOT NULL DEFAULT false",
        ):
            await conn.execute(text(statement))
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.federation_hub_client = await _ensure_federation_identity(app.state.session_factory)

    # Auth decoupling from Keycloak (post-roadmap feature, Phase 18, ADR 0063):
    # the local signing key needs DB access, so it's only available from here
    # on (after the engine setup above) - `_LazyValidator` (below) delays the
    # actual access to `app.state.combined_validator` until the first real
    # request, so that `get_current_user` can still exist as a finished
    # dependency already at module import time.
    signing_key = await local_token_issuer.ensure_signing_key(app.state.session_factory)
    app.state.local_signing_key = signing_key
    app.state.combined_validator = MultiIssuerTokenValidator(
        [
            *keycloak_validators(
                settings.keycloak_base_url,
                settings.keycloak_realm,
                settings.keycloak_client_id,
                settings.keycloak_public_base_url,
                tenant=settings.keycloak_tenant or None,
            ),
            TokenValidator(
                issuer=local_token_issuer.LOCAL_ISSUER,
                audience=settings.keycloak_client_id,
                jwks=local_token_issuer.build_jwks(signing_key.public_key_pem, signing_key.kid),
            ),
        ]
    )

    # Auth decoupling from Keycloak (Phase 18, ADR 0063): the superuser has
    # lived as a `TechnicalAccount` row instead of a Keycloak account since
    # this session - created idempotently right here instead of in
    # `bootstrap.ensure_realm_and_client` (that function is synchronous and
    # purely Keycloak-focused, DB access fits structurally better next to
    # the signing key above).
    await superuser.ensure_superuser_account(app.state.session_factory)

    # Auth decoupling from Keycloak (Phase 18, ADR 0065): domain admin
    # accounts have also lived as `TechnicalAccount` rows instead of
    # Keycloak accounts since this session - created right here, next to
    # the superuser above, instead of in `bootstrap.ensure_realm_and_client`
    # (purely Keycloak-focused).
    for username, role_name in DOMAIN_ADMIN_ACCOUNTS:
        await domain_admins.ensure_domain_admin_account(
            app.state.session_factory, username=username, role_name=role_name
        )

    # Bounded startup retry (previously a single best-effort attempt with
    # "no retry loop, self-heals on the next restart" - found to actually
    # bite on a fresh multi-container boot: `docker-compose.yml`'s
    # `depends_on: permission-service` uses `condition: service_started`,
    # not `service_healthy` (unlike keycloak), so this container can easily
    # start before permission-service's own HTTP server is accepting
    # requests yet. Without a retry, domain-admin accounts silently never
    # get their `admin.user_management`/etc. capability until an operator
    # happens to restart this service - these accounts are core
    # functionality (4.6), not an opt-in bonus feature like the Federation
    # Hub registration above, so a short bounded retry here (not a crash,
    # not a silent one-shot skip) is the right middle ground.
    for username, role_name in DOMAIN_ADMIN_ACCOUNTS:
        account_id = await domain_admins.get_technical_account_id(
            app.state.session_factory, username
        )
        if account_id is None:
            logger.warning(
                "Technisches Konto %r wurde nicht angelegt - Rollenzuweisung übersprungen.",
                username,
            )
            continue
        for attempt in range(5):
            try:
                await app.state.permission_client.ensure_role_assignment(
                    principal_id=account_id, role_name=role_name
                )
                break
            except Exception:
                if attempt == 4:
                    logger.warning(
                        "Rollenzuweisung für %r konnte nicht sichergestellt werden - Permission "
                        "Service auch nach mehreren Versuchen nicht erreichbar? Wird beim "
                        "nächsten Neustart erneut versucht.",
                        username,
                        exc_info=True,
                    )
                else:
                    await asyncio.sleep(1.0)

    event_bus = NatsEventBusClient(settings.nats_url, stream="auth")
    await event_bus.connect()
    app.state.event_bus = event_bus

    # First consumer of this service ever (P6-S5, 4.6): a separate client
    # (ensure_stream=False), since auth-service does not itself own the
    # "permission" stream - same two-client principle as document-service
    # since P6-S4 (ADR 0022).
    consumer_bus = NatsEventBusClient(settings.nats_url, ensure_stream=False)
    await consumer_bus.connect()
    app.state.consumer_bus = consumer_bus
    await start_consuming(
        consumer_bus,
        settings.subjects,
        app.state.session_factory,
        activation_minutes=settings.superuser_activation_minutes,
        publish_event=publish_event,
        keycloak_admin=app.state.keycloak_admin,
        apply_directory_config=_apply_approved_directory_config,
        apply_saml_idp=_apply_approved_saml_idp,
    )

    # Sensor concept (10.1, full rollout): a fresh `SensorConfigClient` per
    # startup, bound into the module-level `sensor_config_proxy` - not a
    # module-level client itself (see `SensorConfigProxy`'s docstring: its
    # httpx client can't outlive the event loop it was first used on).
    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("auth-service"),
        sensors=sensor_registry.declarations(),
    )

    superuser_poll_task = asyncio.create_task(_superuser_poll_loop())
    tracking_retention_poll_task = asyncio.create_task(_tracking_retention_poll_loop())
    directory_reconcile_task = asyncio.create_task(_directory_reconcile_loop())
    directory_group_mirror_task = asyncio.create_task(_directory_group_mirror_loop())

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis, exc_info=True)

    yield

    sensor_config_proxy.unbind()
    await bounded_shutdown_step(
        "app.state.sensor_config_client.stop", app.state.sensor_config_client.stop()
    )
    superuser_poll_task.cancel()
    await bounded_shutdown_step("task superuser_poll_task", superuser_poll_task)
    tracking_retention_poll_task.cancel()
    await bounded_shutdown_step("task tracking_retention_poll_task", tracking_retention_poll_task)
    directory_reconcile_task.cancel()
    await bounded_shutdown_step("task directory_reconcile_task", directory_reconcile_task)
    directory_group_mirror_task.cancel()
    await bounded_shutdown_step("task directory_group_mirror_task", directory_group_mirror_task)
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    await bounded_shutdown_step("consumer_bus.close", consumer_bus.close())
    await bounded_shutdown_step("event_bus.close", event_bus.close())
    await bounded_shutdown_step(
        "app.state.permission_client.close", app.state.permission_client.close()
    )
    await bounded_shutdown_step(
        "app.state.license_limit_client.close", app.state.license_limit_client.close()
    )
    await bounded_shutdown_step(
        "app.state.teamspace_client.close", app.state.teamspace_client.close()
    )
    if app.state.federation_hub_client is not None:
        await bounded_shutdown_step(
            "app.state.federation_hub_client.close", app.state.federation_hub_client.close()
        )
    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name, version=component_version("auth-service"), lifespan=lifespan
)
setup_observability(app, settings)

# Sensor concept (10.1, full rollout): must run at module level, right
# after `app` is constructed - see bootstrap_http_sensors's docstring
# for why this can't move into `lifespan` (FastAPI forbids adding
# middleware once the app has started).
sensor_config_proxy, sensor_registry, _http_requests_sensor, _http_duration_sensor = (
    bootstrap_http_sensors(app, settings.service_name)
)
# The sampler is defined further down; resolved at scrape time.
metrics.build_sensors(sensor_registry, lambda: _sample_active_sessions())

# The realm under its internal and, since P105-S10, its public address: a
# token from a browser redirect (SSO, SAML) carries the issuer the browser
# used (`dms_auth_client.keycloak_validators`).
_keycloak_validator = MultiIssuerTokenValidator(
    keycloak_validators(
        settings.keycloak_base_url,
        settings.keycloak_realm,
        settings.keycloak_client_id,
        settings.keycloak_public_base_url,
        tenant=settings.keycloak_tenant or None,
    )
)

# The whole shared realm, no tenant check (P105-S48): who a refused person is,
# to admit them as a guest when this tenant shared something with them.
_realm_validator = MultiIssuerTokenValidator(
    keycloak_validators(
        settings.keycloak_base_url,
        settings.keycloak_realm,
        settings.keycloak_client_id,
        settings.keycloak_public_base_url,
        tenant=None,
    )
)


# Keycloak's own answers to a failed grant - a tenant's refusal repeats them
# word for word, so it can't tell anyone that an account exists elsewhere.
KEYCLOAK_REFUSAL_PASSWORD = "Invalid user credentials"
KEYCLOAK_REFUSAL_CLIENT = "Invalid client or Invalid client credentials"
KEYCLOAK_REFUSAL_REFRESH = "Token is not active"
KEYCLOAK_REFUSAL_CODE = "Code not valid"


async def _require_tenant(raw_tokens: dict, refusal: str = KEYCLOAK_REFUSAL_PASSWORD) -> None:
    """On a shared realm (P105-S43, ADR 0288) Keycloak signs in every person
    of the realm - only members of this tenant may get tokens here. Anyone
    else gets exactly Keycloak's answer for wrong credentials (`refusal`;
    nothing tells them the account exists), and the session Keycloak opened
    is ended."""
    if not settings.keycloak_tenant:
        return
    try:
        _keycloak_validator.validate(raw_tokens["access_token"])
    except InvalidTokenError as exc:
        if raw_tokens.get("refresh_token"):
            with contextlib.suppress(Exception):
                await keycloak_client.end_session(settings, raw_tokens["refresh_token"])
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=refusal) from exc


class _LazyValidator:
    """Auth decoupling (Phase 18): `app.state.combined_validator` only
    exists after lifespan startup (needs DB access for the local signing
    key, see `lifespan()`) - this wrapper delays the actual access until
    the first real request. `make_current_user_dependency` itself still
    gets an immediately available object with `.validate()` as usual
    (pure duck typing)."""

    def validate(self, token: str) -> dict:
        return app.state.combined_validator.validate(token)


get_current_user = make_current_user_dependency(_LazyValidator())


async def get_session() -> AsyncIterator[AsyncSession]:
    async with app.state.session_factory() as session:
        yield session


async def publish_event(event_type: str, payload: dict, actor: str | None = None) -> None:
    event = Event(
        event_type=event_type, service_name=settings.service_name, payload=payload, actor=actor
    )
    await app.state.event_bus.publish(event_type, event.to_bytes())


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "service": settings.service_name}


@app.get("/metrics")
async def get_metrics() -> Response:
    body, content_type = await refreshed_metrics_payload(app.state.sensor_registry)
    return Response(content=body, media_type=content_type)


@app.get("/.well-known/jwks.json")
def get_local_jwks() -> dict:
    """Auth decoupling from Keycloak (post-roadmap feature, Phase 18, ADR
    0063) - JWKS for tokens of technical accounts (superuser/domain admins),
    analogous to Keycloak's `/protocol/openid-connect/certs`. Ungated like
    any JWKS endpoint (public key, no sensitive data)."""
    return local_token_issuer.build_jwks(
        app.state.local_signing_key.public_key_pem, app.state.local_signing_key.kid
    )


def _mint_technical_account_tokens(account: TechnicalAccount) -> TokenResponse:
    """Auth decoupling from Keycloak (Phase 18, ADR 0063) - builds the same
    `TokenResponse` shape as a Keycloak login, just with locally signed
    tokens. `role_name` (if set, e.g. for future domain admins) is carried
    as the sole role in `realm_access.roles` - the superuser itself has no
    role (`role_name=None`), its special privileges run through a direct
    name comparison (`SUPERUSER_USERNAME`) at several points in the system,
    not through RBAC."""
    signing_key = app.state.local_signing_key
    roles = [account.role_name] if account.role_name else []
    access_token = local_token_issuer.mint_token(
        private_key_pem=signing_key.private_key_pem,
        kid=signing_key.kid,
        audience=settings.keycloak_client_id,
        subject=str(account.id),
        username=account.username,
        roles=roles,
        expires_in_seconds=settings.local_access_token_ttl_seconds,
    )
    refresh_token = local_token_issuer.mint_token(
        private_key_pem=signing_key.private_key_pem,
        kid=signing_key.kid,
        audience=settings.keycloak_client_id,
        subject=str(account.id),
        username=account.username,
        roles=roles,
        expires_in_seconds=settings.local_refresh_token_ttl_seconds,
    )
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.local_access_token_ttl_seconds,
        token_type="bearer",
    )


async def _login_technical_account(account: TechnicalAccount, password: str) -> TokenResponse:
    # Deliberately the same generic error message for a wrong password AND
    # for a (not yet) activated/expired account - distinguishable messages
    # would reveal whether an account exists or is merely currently
    # disabled (identical principle to Keycloak's own, equally opaque error
    # message for a disabled account).
    invalid = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED, detail="Ungültige Anmeldedaten"
    )
    # bcrypt takes ~0.2 s of CPU: in a worker thread, so concurrent logins
    # don't queue every other request to this service behind it (P91-S4).
    if not await asyncio.to_thread(
        local_token_issuer.verify_password, password, account.password_hash
    ):
        raise invalid
    if not account.enabled:
        raise invalid
    if account.expires_at is not None and account.expires_at < datetime.now(UTC):
        raise invalid
    return _mint_technical_account_tokens(account)


async def _maybe_track_session_event(
    session: AsyncSession,
    *,
    access_token: str,
    event_type: str,
    auth_method: str,
    client_ip: str | None,
    user_agent: str | None,
) -> None:
    """Fine-grained user tracking (5.5, Post-Roadmap Phase 41 Session 3,
    ADR 0157) - decodes the JUST-ISSUED access token (not any claims the
    caller might have supplied) so this one helper works identically for
    every token-minting endpoint (technical-account/Keycloak login, both
    refresh branches, SSO callback), regardless of which path produced the
    tokens. The activated superuser (4.6) is tracked unconditionally, tied
    directly to its live activation state rather than a persisted flag
    (see `UserTrackingConfig`'s docstring); every other principal needs an
    explicit `UserTrackingConfig.enabled` row. Never allowed to propagate -
    a tracking bug must not lock anyone out of logging in or refreshing."""
    try:
        claims = app.state.combined_validator.validate(access_token)
        principal_id = claims.get("sub", "")
        enabled = await tracking.is_tracking_enabled(session, principal_id)
        if not enabled:
            # The request's own session, never a second one (P91-S4): nested
            # sessions deadlocked the small pool under concurrent logins.
            enabled = principal_id == await superuser.active_principal_id(session)
        if not enabled:
            return
        await tracking.record_session_event(
            session,
            principal_id=principal_id,
            username=claims.get("preferred_username", ""),
            event_type=event_type,
            auth_method=auth_method,
            client_ip=client_ip,
            user_agent=user_agent,
        )
    except Exception:
        logger.exception(
            "Sitzungs-Tracking-Erfassung fehlgeschlagen - Login/Refresh bleibt unberührt."
        )


@app.post("/login", openapi_extra=BETA, response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_client_ip: str | None = Header(default=None),
    user_agent: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> TokenResponse:
    """Emergency shutdown (4.8, P6-S6): the gateway broadcasts the
    maintenance mode status via header on every request it passes through,
    instead of every backend service having to poll `permission-service`
    itself (see ADR 0024). If maintenance mode is active, new logins are
    rejected except for the superuser - the superuser login only works
    independently of that anyway if the account was previously activated
    via break-glass (4.6).

    Auth decoupling from Keycloak (Phase 18, ADR 0063): if the username
    matches a `TechnicalAccount` (currently only the superuser, domain
    admins follow in P18-S3), this endpoint authenticates locally instead
    of forwarding to Keycloak - Keycloak's reachability therefore no longer
    matters for the superuser login.

    `x_dms_client_ip` (5.5, Post-Roadmap Phase 41 Session 3, ADR 0157): the
    gateway forwards the real client IP unconditionally since this
    session (previously computed only for its own rate limiting, never
    passed downstream) - used only for tracking, see
    `_maybe_track_session_event`."""
    maintenance_active = x_dms_maintenance_active.lower() == "true"
    if maintenance_active and payload.username != superuser.SUPERUSER_USERNAME:
        metrics.count_login("password", "maintenance")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Systemweite Notfallsperre aktiv - Login nur für den Superuser möglich",
        )

    technical_account = await session.scalar(
        select(TechnicalAccount).where(TechnicalAccount.username == payload.username)
    )
    if technical_account is not None:
        try:
            tokens = await _login_technical_account(technical_account, payload.password)
        except HTTPException:
            metrics.count_login("technical_account", "rejected")
            raise
        auth_method = "technical_account"
    elif integration_clients.is_integration_client_id(payload.username):
        # A Fachverfahren signing in with client id and secret (P105-S28): the
        # client-credentials grant, so connectors that only speak HTTP Basic
        # (CMIS, WebDAV, OData) work unchanged.
        try:
            raw_tokens = await keycloak_client.client_credentials(
                settings, payload.username, payload.password
            )
        except InvalidCredentialsError as exc:
            metrics.count_login("integration_client", "rejected")
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
        await _require_tenant(raw_tokens, KEYCLOAK_REFUSAL_CLIENT)
        tokens = TokenResponse(**raw_tokens)
        auth_method = "integration_client"
    else:
        try:
            raw_tokens = await keycloak_client.login(settings, payload.username, payload.password)
        except InvalidCredentialsError as exc:
            metrics.count_login("keycloak", "rejected")
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
        try:
            await _require_tenant(raw_tokens)
            tokens = TokenResponse(**raw_tokens)
            auth_method = "keycloak"
        except HTTPException:
            # Not a person of this tenant - perhaps a guest (P105-S48).
            guest_tokens = await _guest_tokens_for(raw_tokens["access_token"], session)
            if guest_tokens is None:
                metrics.count_login("keycloak", "rejected")
                raise
            tokens, auth_method = guest_tokens, "guest"
    metrics.count_login(auth_method, "success")
    await _maybe_track_session_event(
        session,
        access_token=tokens.access_token,
        event_type="login",
        auth_method=auth_method,
        client_ip=x_dms_client_ip,
        user_agent=user_agent,
    )
    await session.commit()
    return tokens


def _mint_guest_tokens(*, subject: str, username: str, extra: dict) -> TokenResponse:
    """A guest's token pair (P105-S48): this installation's own issuer, the
    single role `og-guest` - never the roles of the guest's home tenant."""
    signing_key = app.state.local_signing_key

    def mint(ttl: int) -> str:
        return local_token_issuer.mint_token(
            private_key_pem=signing_key.private_key_pem,
            kid=signing_key.kid,
            audience=settings.keycloak_client_id,
            subject=subject,
            username=username,
            roles=[shares.GUEST_ROLE],
            expires_in_seconds=ttl,
            extra_claims=extra,
        )

    return TokenResponse(
        access_token=mint(settings.local_access_token_ttl_seconds),
        refresh_token=mint(settings.local_refresh_token_ttl_seconds),
        expires_in=settings.local_access_token_ttl_seconds,
        token_type="bearer",
    )


async def _guest_profile(sub: str) -> dict | None:
    """The guest's home facts: from the shared realm, or - in a tenant with a
    Keycloak of its own (P105-S50) - from the brokered account in its realm."""
    if settings.keycloak_tenant:
        return await asyncio.to_thread(app.state.keycloak_admin.guest_profile, sub)
    if dedicated_tenant(settings):
        return await asyncio.to_thread(dedicated.guest_profile, app.state.keycloak_admin, sub)
    return None


async def _suspended(session: AsyncSession, tenants: list[str]) -> set[str]:
    """Which of these tenants the platform has suspended."""
    if settings.keycloak_tenant:
        admin = app.state.keycloak_admin
        flags = await asyncio.gather(
            *(asyncio.to_thread(admin.tenant_is_suspended, t) for t in tenants)
        )
        return {t for t, flag in zip(tenants, flags, strict=True) if flag}
    if dedicated_tenant(settings):
        return await dedicated.suspended_tenants(session, tenants)
    return set()


async def _bind_pending_shares(sub: str, profile: dict, session: AsyncSession) -> None:
    """Shares that waited for this person's first sign-in (P105-S50): bound
    to the account by tenant, home username and email, and their right
    granted now."""
    pending = await shares.pending_for(
        session,
        home_username=profile["home_username"],
        email=profile.get("email"),
        tenants=profile["tenants"],
    )
    if not pending:
        return
    client = app.state.permission_client
    home = [t for t in profile["tenants"] if t != tenant_id(settings)]
    await client.set_guest_principal(
        sub,
        home_tenant=",".join(home),
        label=f"{profile['home_username']} ({', '.join(home)})",
        initiated_by="auth-service",
    )
    for share in pending:
        try:
            state = await client.grant_guest_role(
                sub, role=share.role, resource_id=share.resource_id
            )
        except RoleAssignmentPendingApprovalError:
            state = "pending_approval"
        except (GuestRefusedError, RoleNotFoundError):
            logger.warning("pending_share_refused", extra={"share_id": share.id})
            continue
        share.guest_sub = sub
        share.state = "active" if state == "created" else "pending_approval"
    await session.commit()
    for share in pending:
        if share.guest_sub == sub:
            await publish_event(
                "auth.share.bound",
                {"share_id": share.id, "guest_sub": sub, "guest_username": share.guest_username},
                actor="auth-service",
            )


async def _admit_guest(sub: str, raw_claims: dict, session: AsyncSession) -> TokenResponse | None:
    """A guest token for a person of another tenant when a share here applies
    to them or one of their home groups (P105-S48/S49), else None. Marks the
    guest and sets their guest groups first: permission-service must hold
    what the token promises (and nothing a dropped group gave). Shares that
    waited for the person's first sign-in are bound first (P105-S50)."""
    profile = await _guest_profile(sub)
    if profile is None:
        return None
    home = [t for t in profile["tenants"] if t != tenant_id(settings)]
    if not home:
        return None  # a person of this tenant meanwhile
    if set(home) <= await _suspended(session, home):
        return None  # their tenant is suspended by the platform (P105-S52)
    await _bind_pending_shares(sub, profile, session)
    applying = await shares.applicable_shares(session, sub, profile["groups"])
    if not applying:
        return None
    groups = sorted({s.guest_group for s in applying if s.guest_group})
    client = app.state.permission_client
    await client.set_guest_principal(
        sub,
        home_tenant=",".join(home),
        label=f"{profile['home_username']} ({', '.join(home)})",
        initiated_by="auth-service",
    )
    await client.set_guest_groups(
        sub, sorted({s.guest_group_id for s in applying if s.guest_group_id})
    )
    return _mint_guest_tokens(
        subject=sub,
        username=profile["home_username"],
        extra=shares.guest_claims({**raw_claims, "email": profile["email"]}, home, groups),
    )


async def _sso_tokens(raw_tokens: dict, session: AsyncSession) -> tuple[TokenResponse, str]:
    """What a successful code exchange yields (P105-S50): this tenant's own
    person keeps Keycloak's tokens; a person of another tenant - refused by
    the shared realm's tenant check, or brokered into this tenant's own
    Keycloak from the platform - gets a guest token when a share applies,
    and otherwise exactly the answer for an invalid code."""
    if settings.keycloak_tenant:
        try:
            await _require_tenant(raw_tokens, KEYCLOAK_REFUSAL_CODE)
            return TokenResponse(**raw_tokens), "sso"
        except HTTPException:
            guest = await _guest_tokens_for(raw_tokens["access_token"], session)
            if guest is None:
                raise
            return guest, "guest"
    if dedicated_tenant(settings):
        try:
            claims = _keycloak_validator.validate(raw_tokens["access_token"])
        except InvalidTokenError as exc:
            raise HTTPException(status_code=401, detail=KEYCLOAK_REFUSAL_CODE) from exc
        if dedicated.is_external(claims):
            if raw_tokens.get("refresh_token"):
                with contextlib.suppress(Exception):
                    await keycloak_client.end_session(settings, raw_tokens["refresh_token"])
            guest = await _admit_guest(claims["sub"], claims, session)
            if guest is None:
                raise HTTPException(status_code=401, detail=KEYCLOAK_REFUSAL_CODE)
            return guest, "guest"
    return TokenResponse(**raw_tokens), "sso"


async def _guest_tokens_for(access_token: str, session: AsyncSession) -> TokenResponse | None:
    """A person the tenant check refused, signed in by the shared realm: a
    guest token when a share applies, else None (the caller then answers
    exactly like for wrong credentials). Keycloak's session was already
    ended by the tenant check."""
    if not settings.keycloak_tenant:
        return None
    try:
        claims = _realm_validator.validate(access_token)
    except InvalidTokenError:
        return None
    if not claims.get("sub"):
        return None
    return await _admit_guest(claims["sub"], claims, session)


async def _refresh_guest_token(claims: dict, session: AsyncSession) -> TokenResponse:
    """Only while a share still applies (to the person or a group they are
    still in at home) and the account is enabled - a revoked share ends the
    guest's session at the next refresh."""
    tokens = await _admit_guest(claims["sub"], claims, session)
    if tokens is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Keine Freigabe mehr")
    return tokens


async def _refresh_technical_account_token(
    refresh_token_value: str, session: AsyncSession
) -> TokenResponse:
    """Auth decoupling from Keycloak (Phase 18, ADR 0063) - counterpart to
    `keycloak_client.refresh` for locally issued refresh tokens: no real
    Keycloak refresh grant possible (purely local accounts have no Keycloak
    session), instead a renewed signature check via the already-existing
    `combined_validator` and a fresh token pair, provided the underlying
    account is still active."""
    try:
        claims = app.state.combined_validator.validate(refresh_token_value)
    except InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Ungültiges Refresh-Token"
        ) from exc
    if shares.is_guest_token(claims):
        return await _refresh_guest_token(claims, session)
    account = await session.get(TechnicalAccount, int(claims["sub"]))
    if account is None or not account.enabled:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Konto nicht aktiv")
    if account.expires_at is not None and account.expires_at < datetime.now(UTC):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Aktivierung abgelaufen"
        )
    return _mint_technical_account_tokens(account)


@app.post("/refresh", response_model=TokenResponse)
async def refresh_token(
    payload: RefreshRequest,
    x_dms_client_ip: str | None = Header(default=None),
    user_agent: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> TokenResponse:
    if local_token_issuer.is_local_token(payload.refresh_token):
        tokens = await _refresh_technical_account_token(payload.refresh_token, session)
        auth_method = "technical_account"
    else:
        try:
            raw_tokens = await keycloak_client.refresh(settings, payload.refresh_token)
        except InvalidCredentialsError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
        await _require_tenant(raw_tokens, KEYCLOAK_REFUSAL_REFRESH)
        tokens = TokenResponse(**raw_tokens)
        auth_method = "keycloak"
    await _maybe_track_session_event(
        session,
        access_token=tokens.access_token,
        event_type="refresh",
        auth_method=auth_method,
        client_ip=x_dms_client_ip,
        user_agent=user_agent,
    )
    await session.commit()
    return tokens


@app.get("/me")
async def me(
    user: dict = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> dict:
    """Normalized identity from the token (4.4) - the translation into
    internal DMS roles is handled by the Permission Service (4.1, P2-S2),
    not the Auth Service itself.

    Since P24-S2: `realm_roles` contains, in addition to Keycloak's raw
    `realm_access.roles`, also the roles derived from the `groups` JWT
    claim (`ad_group_mapping.resolve_roles_for_groups`, configurable AD
    group->role mapping, 4.4) - deliberately merged into the same list
    instead of a separate field, since every existing caller
    (`permission-service`'s role assignment reconciliation, frontend role
    checks) already reads `realm_roles`, and a role should be treated the
    same from the rest of the system's perspective regardless of whether it
    was assigned directly as a Keycloak realm role or derived via a group
    membership - duplicates (e.g. the same role both assigned directly and
    derived via a group) are deduplicated."""
    # On a shared realm (P105-S43) a Keycloak token's roles are this
    # tenant's client roles; local tokens keep their own.
    tenant_client = (
        settings.keycloak_client_id
        if settings.keycloak_tenant and user.get("iss") != local_token_issuer.LOCAL_ISSUER
        else None
    )
    realm_roles = token_roles(user, tenant_client)
    groups = user.get("groups", []) or []
    if settings.keycloak_tenant and user.get("iss") != local_token_issuer.LOCAL_ISSUER:
        # A shared realm (P105-S44): full group paths; only this tenant's
        # count, by their own name.
        groups = tenancy.tenant_groups(groups, settings.keycloak_tenant)
    if shares.is_guest_token(user):
        # A guest of another tenant (P105-S49): no group mapping here, and the
        # UIs name the guest's home tenants („Gast aus Mandant …").
        homes = list(user.get(shares.HOME_TENANT_CLAIM) or [])
        entries = await _directory_entries(session, homes)
        return {
            "sub": user.get("sub"),
            "username": user.get("preferred_username"),
            "email": user.get("email"),
            "realm_roles": realm_roles,
            "guest_home_tenants": [
                {"id": e["id"], "display_name": e["display_name"]} for e in entries
            ],
        }
    mapped_roles = await ad_group_mapping.resolve_roles_for_groups(session, groups)
    return {
        "sub": user.get("sub"),
        "username": user.get("preferred_username"),
        "email": user.get("email"),
        "realm_roles": list(dict.fromkeys(realm_roles + mapped_roles)),
    }


@app.get("/me/preferences", response_model=ThemePreference)
def get_my_preferences(user: dict = Depends(get_current_user)) -> ThemePreference:
    """Cross-UI theming (8, P4-S6) - the preference is attached to the user
    account (Keycloak attribute), not a single installation/single browser,
    so it applies across devices (user feedback after P4-S5). Since Phase 47
    Session 1 additionally the UI display language, same cross-device
    reasoning, own independent Keycloak attribute (see `admin_users.
    get_locale_preference`).

    **Since Phase 51 Session 2**: a locally-issued token (`TechnicalAccount`
    - `users-admin`, `config-admin`, `superuser`, etc., decoupled from
    Keycloak since Phase 18 Session 3/ADR 0065) has no corresponding
    Keycloak user at all - `user["sub"]` is that account's own local integer
    row id, not a Keycloak UUID, so `KeycloakAdmin.get_user()` 404s. Found
    live in Phase 49 Session 3 (surfaced as a cross-app `500` on every
    admin-ui page load while logged in as such an account, since every page
    loads the theme/locale switcher), left unfixed until this session.
    Returns `ThemePreference`'s own defaults instead of crashing - a
    technical account has no Keycloak profile to persist a cross-device
    preference on; the frontend's `localStorage` cache still applies the
    chosen theme/locale immediately within the same browser (ADR 0009's
    already-established fire-and-forget design), the only loss is
    cross-device sync, which a shared technical account arguably shouldn't
    have anyway (device A's operator choosing dark mode has no reason to
    also flip device B's)."""
    if user.get("iss") == local_token_issuer.LOCAL_ISSUER:
        return ThemePreference()
    theme = admin_users.get_theme_preference(app.state.keycloak_admin, user["sub"])
    locale = admin_users.get_locale_preference(app.state.keycloak_admin, user["sub"])
    return ThemePreference(theme=theme, locale=locale)


@app.put("/me/preferences", response_model=ThemePreference)
def update_my_preferences(
    payload: PreferencesUpdate, user: dict = Depends(get_current_user)
) -> ThemePreference:
    """Partial update (Phase 47 Session 1, see `PreferencesUpdate`'s own
    docstring): only a field actually present in the request body is
    written, so an existing caller that only ever sends `{"theme": ...}`
    (every app before this session) cannot accidentally reset the other
    preference back to its default.

    **Since Phase 51 Session 2**: same locally-issued-token short-circuit as
    `GET /me/preferences` above - echoes back whatever was requested (not
    the defaults; a caller that just asked to set `theme="dark"` should not
    see the response claim `theme="auto"`) instead of attempting a Keycloak
    write that would 404. Nothing is actually persisted server-side for a
    technical account, matching `GET`'s own now-stateless behavior for the
    same caller."""
    if user.get("iss") == local_token_issuer.LOCAL_ISSUER:
        defaults = ThemePreference()
        return ThemePreference(
            theme=payload.theme if payload.theme is not None else defaults.theme,
            locale=payload.locale if payload.locale is not None else defaults.locale,
        )
    if payload.theme is not None:
        admin_users.set_theme_preference(app.state.keycloak_admin, user["sub"], payload.theme)
    if payload.locale is not None:
        admin_users.set_locale_preference(app.state.keycloak_admin, user["sub"], payload.locale)
    theme = admin_users.get_theme_preference(app.state.keycloak_admin, user["sub"])
    locale = admin_users.get_locale_preference(app.state.keycloak_admin, user["sub"])
    return ThemePreference(theme=theme, locale=locale)


async def _require_permission(user: dict, permission: str, message: str) -> None:
    """Generic capability check against permission-service (post-roadmap
    Phase 19 Session 3, ADR 0068) - `_require_user_management` below
    remains as a named special case with its own error message, new callers
    (`lookup_user`/`search_directory`) use this helper directly."""
    allowed = await app.state.permission_client.has_permission(user["sub"], permission)
    if not allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=message)


async def _require_user_management(user: dict) -> None:
    """Retrofit (P6-S5, 4.6): user management has been ungated since P4-S3 -
    "user/permission management" domain, now enforced via a real
    permission-service check instead of an `X-DMS-Roles` string comparison
    (the role natively lives in permission-service, not Keycloak)."""
    await _require_permission(
        user, "admin.user_management", "Fehlende Domain-Admin-Rolle 'Nutzer-/Rechteverwaltung'"
    )


@app.get("/users", response_model=list[UserOut])
async def list_users(user: dict = Depends(get_current_user)) -> list[dict]:
    """User management for the admin UI (8, since P4-S3) - reads directly
    from Keycloak, no own user table (see README: accounts are already
    fully covered by Keycloak)."""
    await _require_user_management(user)
    return admin_users.list_users(app.state.keycloak_admin)


@app.get("/users/lookup", openapi_extra=PUBLIC, response_model=UserLookupOut)
async def lookup_user(
    username: str,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Exact name resolution (2.5, P14-S6) - deliberately WITHOUT the
    `admin.user_management` gate like `GET /users` above, see
    `admin_users.find_user_by_username`. Since post-roadmap Phase 19
    Session 3 (ADR 0068), gated via the "everyone" group from
    permission-service (`users.lookup`, pre-seeded since P19-S2) instead of
    being completely open - the actual behavior doesn't change (every
    authenticated principal is implicitly a member), but the permission is
    now natively admin-editable instead of hardcoded."""
    await _require_permission(
        user, "users.lookup", "Fehlende Berechtigung 'users.lookup' (everyone-Gruppe entzogen?)"
    )
    match = admin_users.find_user_by_username(app.state.keycloak_admin, username)
    if match is None:
        # Since P86-S2, the counterpart of `get_user`'s technical-account
        # fallback: the audit views filter by a typed name, and a technical
        # account's events carry its integer id (ADR 0240).
        account = (
            await session.execute(
                select(TechnicalAccount).where(TechnicalAccount.username == username)
            )
        ).scalar_one_or_none()
        if account is not None:
            match = {"id": str(account.id), "username": account.username}
    if match is None:
        raise HTTPException(status_code=404, detail=f"Person {username!r} unbekannt")
    return match


async def _require_service_user_lookup(x_dms_principal: str) -> None:
    """Phase 50 Session 2: `notification-service`/`signature-service` each
    used to log in as the `users-admin` technical account (full
    domain-admin: user CRUD + AD-group->role mapping control) just to do a
    read-only `GET /users` lookup - a real excess-privilege exposure, not
    merely inelegant. Narrow, service-to-service alternative: a dedicated
    capability (`service.user_lookup`, seeded role `service-user-lookup`,
    permission-service `repository.py`), gated via `X-DMS-Principal` like
    `_require_service_user_management` above, but WITHOUT that function's
    broad `admin.user_management` check - this is deliberately its own,
    narrower capability, not a reuse."""
    allowed = bool(x_dms_principal) and await app.state.permission_client.has_permission(
        x_dms_principal, "service.user_lookup"
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Fehlende Berechtigung 'service.user_lookup'",
        )


async def _require_service_group_lookup(x_dms_principal: str) -> None:
    """Post-Roadmap Phase 74 Session 3 (ADR 0160/ADR 0217) - same shape as
    `_require_service_user_lookup` above, its own dedicated, narrower
    capability (`service.group_lookup`, seeded role `service-group-lookup`)
    rather than reusing `service.user_lookup`: a full group roster is a
    genuinely wider disclosure than an individual directory lookup (ADR
    0160's own "Rationale"), so it gets its own independently-revocable
    permission instead of piggy-backing on an existing one."""
    allowed = bool(x_dms_principal) and await app.state.permission_client.has_permission(
        x_dms_principal, "service.group_lookup"
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Fehlende Berechtigung 'service.group_lookup'",
        )


@app.get("/groups/{name}/members", response_model=list[UserLookupOut])
async def get_group_members(name: str, x_dms_principal: str = Header(default="")) -> list[dict]:
    """Group-member listing (2.5, Post-Roadmap Phase 74 Session 3, ADR
    0160/ADR 0217) - the specific missing piece a teamspace AD-group
    invitation needs, closing ADR 0043's own "Group invitation remains
    completely unbuilt" residual for real this time (see ADR 0160's
    scoping). Service-to-service only (`teamspace-service` is the only
    caller, both for its own bind-time preview and its reconciliation poll
    loop, see `docs/services/teamspace-service.md`) - deliberately NOT
    exposed to interactive callers directly, unlike `GET /users/lookup`:
    a full group roster is a wider disclosure than a single name's
    existence (ADR 0160's own flagged design fork), so `teamspace-service`
    fronts it behind its own `_require_manager` gate instead of this
    service exposing it broadly via an "everyone" permission. `404` if no
    group with this exact name exists."""
    await _require_service_group_lookup(x_dms_principal)
    members = admin_users.find_group_members_by_name(app.state.keycloak_admin, name)
    if members is None:
        raise HTTPException(status_code=404, detail=f"Gruppe {name!r} unbekannt")
    return members


@app.get("/users/service-directory", response_model=list[DirectoryEntryOut])
async def service_directory(x_dms_principal: str = Header(default="")) -> list[dict]:
    """Service-to-service counterpart to `GET /users` (Phase 50 Session 2):
    the caller needs to scan the full directory (recipient existence check
    by email/username, signer display-name/email resolution by username) -
    neither `GET /users/lookup` (exact username only) nor
    `GET /users/directory` (prefix search only) can answer either question
    reliably, so a full list is genuinely needed, same as `GET /users`
    itself provides to the admin UI. Deliberately returns `DirectoryEntryOut`
    (no `enabled`) like `GET /users/directory` - an account's enabled status
    remains an administrative matter, not directory information."""
    await _require_service_user_lookup(x_dms_principal)
    return admin_users.list_users(app.state.keycloak_admin)


@app.get("/users/directory", response_model=list[DirectoryEntryOut])
async def search_directory(q: str, user: dict = Depends(get_current_user)) -> list[dict]:
    """Directory for finding other employees (2.5/4.4, P15-S4) - no
    `admin.user_management` gate, see `admin_users.search_users`. Since
    post-roadmap Phase 19 Session 3 (ADR 0068), gated via the "everyone"
    group from permission-service (`users.directory`, pre-seeded since
    P19-S2) instead of being completely open - same principle as
    `lookup_user` above."""
    await _require_permission(
        user,
        "users.directory",
        "Fehlende Berechtigung 'users.directory' (everyone-Gruppe entzogen?)",
    )
    return admin_users.search_users(app.state.keycloak_admin, q)


@app.get("/users/directory/federation-status", response_model=DirectoryFederationStatusOut)
async def directory_federation_status(
    session: AsyncSession = Depends(get_session),
) -> DirectoryFederationStatusOut:
    """Whether the federated contact directory search is enabled on this
    installation (2.5: "own, explicitly opt-in configurable capability") -
    the frontend only shows the corresponding UI section when
    `enabled=true`."""
    if not settings.federated_directory_enabled or app.state.federation_hub_client is None:
        return DirectoryFederationStatusOut(enabled=False, peer_installation_count=0)
    identity = await session.get(FederationIdentity, _FEDERATION_IDENTITY_ID)
    if identity is None:
        return DirectoryFederationStatusOut(enabled=False, peer_installation_count=0)
    installations = await app.state.federation_hub_client.list_installations()
    peers = directory_federation.eligible_peers(installations, identity.installation_id)
    return DirectoryFederationStatusOut(enabled=True, peer_installation_count=len(peers))


@app.get("/users/directory/federated", response_model=list[FederatedDirectoryEntryOut])
async def search_federated_directory(
    q: str,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    """Cross-installation contact directory search (2.5/7.4, P15-S4) -
    queries every peer installation known via the Federation Hub and
    approved for the contact directory search DIRECTLY (not relayed
    through the Hub, see ADR 0054). Returns exclusively hits from OTHER
    installations - the frontend additionally calls `GET /users/directory`
    for local ones."""
    if not settings.federated_directory_enabled or app.state.federation_hub_client is None:
        raise HTTPException(
            status_code=403,
            detail="Föderierte Kontaktsuche ist auf dieser Installation nicht aktiviert",
        )
    identity = await session.get(FederationIdentity, _FEDERATION_IDENTITY_ID)
    if identity is None:
        raise HTTPException(status_code=503, detail="Federation Hub noch nicht registriert")
    installations = await app.state.federation_hub_client.list_installations()
    return await directory_federation.search_all_peers(installations, identity, q)


@app.post("/users/directory/federated-search-inbound", response_model=list[DirectoryEntryOut])
async def federated_search_inbound(request: Request) -> list[dict]:
    """Receives a signed directory search request from a peer installation
    (2.5/7.4, P15-S4) - deliberately public (no `X-DMS-Principal`,
    analogous to `workflow_service.main.federation_inbound`), instead
    authenticates via `X-Installation-Signature`, verified against the
    REQUESTING installation's public key stored at the Hub (fetched live,
    no locally cached peer key store - see ADR 0054)."""
    if not settings.federated_directory_enabled or app.state.federation_hub_client is None:
        raise HTTPException(
            status_code=403,
            detail="Föderierte Kontaktsuche ist auf dieser Installation nicht aktiviert",
        )
    body = await request.body()
    caller_installation_id = request.headers.get("X-Installation-Id", "")
    signature = request.headers.get("X-Installation-Signature", "")
    # By id (P84-S2): the hub's list is paged, a list search missed callers.
    caller = (
        await app.state.federation_hub_client.get_installation(caller_installation_id)
        if caller_installation_id
        else None
    )
    if (
        caller is None
        or caller.get("revoked_at") is not None
        or CONTACT_DIRECTORY_CAPABILITY not in caller.get("supported_process_types", [])
    ):
        raise HTTPException(
            status_code=401,
            detail="Unbekannte oder nicht für Kontaktsuche freigegebene Installation",
        )
    if not federation_crypto.verify_body(caller["public_key_pem"].encode("utf-8"), body, signature):
        raise HTTPException(status_code=401, detail="Ungültige Installations-Signatur")
    payload = DirectorySearchRequest.model_validate_json(body)
    return admin_users.search_users(app.state.keycloak_admin, payload.query)


@app.get("/users/count")
def count_users() -> dict:
    """Installation-wide user count (9.1 "named accounts" model, since
    P9-S1) - ungated for `license-service`'s internal call (no service has
    a real Keycloak bearer token for `Depends(get_current_user)`, see the
    PROGRESS.md research)."""
    return {"count": len(admin_users.list_users(app.state.keycloak_admin))}


def _active_session_count() -> int:
    stats = app.state.keycloak_admin.get_client_sessions_stats()
    for entry in stats:
        if entry.get("clientId") == settings.keycloak_client_id:
            return int(entry.get("active", 0))
    return 0


async def _sample_active_sessions() -> float:
    """`auth.sessions.active` sensor (P88-S2b): the Keycloak admin client
    is synchronous, so it runs in a thread instead of blocking the loop."""
    return float(await asyncio.to_thread(_active_session_count))


@app.get("/sessions/count")
def count_sessions() -> dict:
    """Installation-wide count of concurrent sessions (9.1 "concurrent
    users" model, since P9-S1) - ready-made Keycloak admin API method, no
    new session tracking needed. Ungated, same rationale as
    `/users/count`."""
    return {"count": _active_session_count()}


@app.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(payload: UserCreate, user: dict = Depends(get_current_user)) -> dict:
    await _require_user_management(user)
    # License limit block (concept 9.3, Post-Roadmap Phase 42 Session 2) -
    # "users" dimension brought to parity with document-service's existing
    # "documents"/"storage_gb" blocking; this is the one and only endpoint
    # that creates a new named account in this codebase (no AD/Keycloak
    # self-registration flow exists anywhere in the repo).
    if await app.state.license_limit_client.is_exceeded("users"):
        raise HTTPException(status_code=403, detail="Nutzerlimit der Lizenz überschritten")
    try:
        return admin_users.create_user(
            app.state.keycloak_admin,
            username=payload.username,
            email=payload.email,
            password=payload.password,
            first_name=payload.first_name,
            last_name=payload.last_name,
        )
    except UserAlreadyExistsError as exc:
        detail = str(exc)
        if settings.keycloak_tenant:
            # A shared realm (P105-S47): the person may belong to another
            # tenant; then they are admitted, not created again.
            detail += (
                " – gehört die Person zu einem anderen Mandanten, nehmen Sie sie mit "
                "Benutzername und E-Mail auf"
            )
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail) from exc


@app.get("/tenant-mode")
async def tenant_mode(user: dict = Depends(get_current_user)) -> dict:
    """Whether this installation is a tenant of the platform (P105-S47; since
    P105-S50 also with a Keycloak of its own) - the UIs offer sharing with
    other tenants then, and admin-ui admitting people of other tenants on
    the shared realm (`shared_realm`)."""
    return {"tenant": tenant_id(settings), "shared_realm": bool(settings.keycloak_tenant)}


@app.get("/me/tenants", response_model=list[TenantEntry])
async def my_tenants(user: dict = Depends(get_current_user)) -> list[dict]:
    """The tenants the signed-in person belongs to, with their addresses
    (P105-S47) - for the switcher in the UIs. Empty for a standalone
    installation and for this installation's local accounts."""
    if not settings.keycloak_tenant or user.get("iss") == local_token_issuer.LOCAL_ISSUER:
        return []
    tenants = token_tenants(user)
    return await asyncio.to_thread(app.state.keycloak_admin.directory_entries, tenants)


@app.post("/users/join", response_model=UserOut)
async def join_user(payload: UserJoin, user: dict = Depends(get_current_user)) -> dict:
    """Admits a person of another tenant of the shared realm (P105-S47).
    Username and email must both match; otherwise, and when the person is
    already here, `404` without saying which (nobody learns about accounts
    by guessing)."""
    await _require_user_management(user)
    if not settings.keycloak_tenant:
        raise HTTPException(status_code=404, detail="Nur im gemeinsamen Keycloak der Plattform")
    if await app.state.license_limit_client.is_exceeded("users"):
        raise HTTPException(status_code=403, detail="Nutzerlimit der Lizenz überschritten")
    joined = await asyncio.to_thread(
        app.state.keycloak_admin.join_user, payload.username, payload.email
    )
    if joined is None:
        raise HTTPException(
            status_code=404,
            detail="Keine Person mit diesem Benutzernamen und dieser E-Mail, "
            "die noch nicht zu diesem Mandanten gehört",
        )
    # A former guest is now a person of this tenant (P105-S48): back in
    # "everyone", groups allowed.
    await app.state.permission_client.remove_guest_principal(joined["id"], initiated_by=user["sub"])
    await publish_event(
        "auth.user.joined",
        {"user_id": joined["id"], "username": joined["username"], "joined_by": user["sub"]},
        actor=user["sub"],
    )
    return admin_users._to_user_dict(joined)


async def _require_share_right(user: dict, resource_id: str | None) -> None:
    """Sharing with other tenants (P105-S49): user management everywhere, or
    full access (`folder.share`, in „Vollzugriff") on the object. Never a
    guest - a guest's „Bearbeiten" doesn't carry it, and a guest token is
    refused outright."""
    if shares.is_guest_token(user):
        raise HTTPException(status_code=403, detail="Gäste teilen nicht weiter")
    client = app.state.permission_client
    if await client.has_permission(user["sub"], "admin.user_management"):
        return
    if resource_id is not None and await client.check(
        principal_id=user["sub"], resource_id=resource_id, permission="folder.share"
    ):
        return
    raise HTTPException(
        status_code=403, detail="Teilen braucht Vollzugriff auf das Objekt (folder.share)"
    )


def _require_tenant_mode() -> None:
    """A tenant of the platform: on the shared realm, or - since P105-S50 -
    with a Keycloak of its own."""
    if not tenant_id(settings):
        raise HTTPException(status_code=404, detail="Nur bei Mandanten der Plattform")


async def _platform_tenants(session: AsyncSession) -> list[dict]:
    if settings.keycloak_tenant:
        return await asyncio.to_thread(app.state.keycloak_admin.platform_tenants)
    return await dedicated.other_tenants(session, tenant_id(settings))


async def _directory_entries(session: AsyncSession, tenants: list[str]) -> list[dict]:
    """Name and addresses of tenants: from the shared realm's root groups,
    or as the platform delivered them to a dedicated tenant (P105-S50)."""
    if settings.keycloak_tenant:
        return await asyncio.to_thread(app.state.keycloak_admin.directory_entries, tenants)
    return await dedicated.directory_entries(session, tenants, tenant_id(settings))


@app.get("/share-tenants", response_model=list[TenantEntry])
async def share_tenants(
    user: dict = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> list[dict]:
    """The platform's other tenants, for the share dialog's tenant choice
    (P105-S49): name and addresses only, as in the tenant switcher."""
    _require_tenant_mode()
    if shares.is_guest_token(user):
        raise HTTPException(status_code=403, detail="Gäste teilen nicht weiter")
    entries = await _platform_tenants(session)
    return [{**entry, "current": False} for entry in entries]


_NO_PERSON = HTTPException(
    status_code=404,
    detail="Keine Person eines anderen Mandanten mit diesem Benutzernamen und dieser E-Mail",
)


async def _resolve_person(payload: ShareCreate, session: AsyncSession) -> dict:
    """Who a person share is for: the account (`person`, `home`,
    `home_username`), or - for a person the sharing side can't see yet, of or
    in a tenant with a Keycloak of its own (P105-S50) - a pending share
    (`person=None`), bound at their first sign-in."""
    own = tenant_id(settings)
    if payload.tenant == own:
        raise HTTPException(status_code=409, detail="Eine Person dieses Mandanten - direkt")
    admin = app.state.keycloak_admin
    if settings.keycloak_tenant:
        if payload.tenant and await asyncio.to_thread(admin.tenant_is_dedicated, payload.tenant):
            person = await asyncio.to_thread(
                admin.find_brokered_guest, payload.tenant, payload.username, payload.email
            )
            if person is None:
                return {"person": None, "home": [payload.tenant], "home_username": payload.username}
        else:
            person = await asyncio.to_thread(admin.find_guest, payload.username, payload.email)
            if person is None or (
                payload.tenant and payload.tenant not in tenancy.user_tenants(person)
            ):
                raise _NO_PERSON
        home = tenancy.user_tenants(person)
        attributes = person.get("attributes") or {}
        home_username = (attributes.get(broker.HOME_USERNAME) or [person["username"]])[0]
    else:
        if not payload.tenant:
            raise HTTPException(status_code=422, detail="Den Mandanten der Person angeben")
        if not await dedicated.is_platform_tenant(session, payload.tenant):
            raise _NO_PERSON
        person = await asyncio.to_thread(
            dedicated.find_brokered_guest, admin, payload.tenant, payload.username, payload.email
        )
        if person is None:
            return {"person": None, "home": [payload.tenant], "home_username": payload.username}
        attributes = person.get("attributes") or {}
        home = list(attributes.get(broker.HOME_TENANT) or [payload.tenant])
        home_username = (attributes.get(broker.HOME_USERNAME) or [payload.username])[0]
    if own in home:
        raise HTTPException(
            status_code=409,
            detail="Die Person gehört zu diesem Mandanten - Rechte direkt vergeben, nicht teilen",
        )
    return {"person": person, "home": home, "home_username": home_username}


async def _resolve_group(payload: ShareCreate, session: AsyncSession) -> str:
    """The full path of the other tenant's group. A dedicated tenant can't
    see the shared realm's groups: it takes the name as given, and the group
    applies when its members sign in (P105-S50)."""
    if payload.tenant == tenant_id(settings):
        raise HTTPException(status_code=409, detail="Eine Gruppe dieses Mandanten - direkt")
    admin = app.state.keycloak_admin
    if settings.keycloak_tenant:
        if await asyncio.to_thread(admin.tenant_is_dedicated, payload.tenant):
            raise HTTPException(
                status_code=409,
                detail="Gruppen eines Mandanten mit eigenem Keycloak lassen sich nicht teilen",
            )
        path = await asyncio.to_thread(admin.tenant_group_exists, payload.tenant, payload.group)
        if path is None:
            raise HTTPException(status_code=404, detail="Keine solche Gruppe in diesem Mandanten")
        return path
    if not await dedicated.is_platform_tenant(session, payload.tenant):
        raise HTTPException(status_code=404, detail="Kein solcher Mandant auf der Plattform")
    return f"/{payload.tenant}/{payload.group.strip().strip('/')}"


@app.post("/shares", response_model=ShareOut, status_code=201)
async def create_share(
    payload: ShareCreate,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TenantShare:
    """Shares a folder or case with a person or a group of another tenant of
    the platform (P105-S48/S49/S50, ADR 0288 Decision 5), at most
    „Bearbeiten". A person is identified by username and email (`404`
    without saying which part didn't match); a group by its name in the
    chosen tenant. A person of or in a tenant with a Keycloak of its own who
    hasn't signed in through the platform yet gets a pending share
    (`pending_person`), bound at their first sign-in. Allowed for user
    management or with full access to the object. The home tenant is told
    through the platform."""
    _require_tenant_mode()
    await _require_share_right(user, payload.resource_id)
    client = app.state.permission_client
    person: dict | None = None
    group_path: str | None = None
    pending = False
    if payload.group:
        group_path = await _resolve_group(payload, session)
        home = [payload.tenant]
        home_username = None
        existing = await shares.find_active(
            session, resource_id=payload.resource_id, role=payload.role, group=group_path
        )
    else:
        resolved = await _resolve_person(payload, session)
        person, home, home_username = (
            resolved["person"],
            resolved["home"],
            resolved["home_username"],
        )
        pending = person is None
        if pending:
            existing = await shares.find_pending(
                session,
                resource_id=payload.resource_id,
                role=payload.role,
                username=home_username,
                tenant=home[0],
            )
        else:
            existing = await shares.find_active(
                session, resource_id=payload.resource_id, role=payload.role, guest_sub=person["id"]
            )
    if existing is not None:
        raise HTTPException(status_code=409, detail="Diese Freigabe besteht bereits")
    group_id: str | None = None
    state = shares.PENDING_PERSON
    try:
        if person is not None:
            await client.set_guest_principal(
                person["id"],
                home_tenant=",".join(home),
                label=f"{home_username} ({', '.join(home)})",
                initiated_by=user["sub"],
            )
            principal_type, principal_id = "user", person["id"]
        elif group_path is not None:
            group_id = await client.ensure_guest_group(
                group_path, label=payload.label or group_path, initiated_by=user["sub"]
            )
            principal_type, principal_id = "group", group_id
        if not pending:
            # The guest mark stays even when this fails (see `revoke_share`).
            state = await client.grant_guest_role(
                principal_id,
                role=payload.role,
                resource_id=payload.resource_id,
                principal_type=principal_type,
            )
    except (GuestRefusedError, RoleNotFoundError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RoleAssignmentPendingApprovalError:
        state = "pending_approval"
    share = TenantShare(
        guest_sub=person["id"] if person else None,
        # The person's own username at home (P105-S50: a brokered account is
        # named differently), and the email given or on record.
        guest_username=home_username,
        guest_email=((person or {}).get("email") or payload.email) if not group_path else None,
        guest_group=group_path,
        guest_group_id=group_id,
        home_tenants=",".join(home),
        resource_id=payload.resource_id,
        resource_type=payload.resource_type,
        label=payload.label,
        role=payload.role,
        state=(
            shares.PENDING_PERSON
            if pending
            else "active"
            if state == "created"
            else "pending_approval"
        ),
        created_by=user["sub"],
        created_at=datetime.now(UTC),
    )
    session.add(share)
    await session.commit()
    await session.refresh(share)
    await publish_event(
        "auth.share.created",
        {
            "share_id": share.id,
            "guest_sub": share.guest_sub,
            "guest_username": share.guest_username,
            "guest_group": share.guest_group,
            "home_tenants": home,
            "resource_id": share.resource_id,
            "resource_type": share.resource_type,
            "role": share.role,
            "state": share.state,
        },
        actor=user["sub"],
    )
    return share


@app.get("/shares", response_model=list[ShareOut])
async def list_shares(
    include_revoked: bool = False,
    resource_id: str | None = None,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[TenantShare]:
    """This tenant's shares with other tenants (P105-S48). With
    `resource_id` (P105-S49, the share dialog) those of one object, for
    whoever may share it; all of them only for user management."""
    _require_tenant_mode()
    await _require_share_right(user, resource_id)
    return await shares.list_shares(
        session, include_revoked=include_revoked, resource_id=resource_id
    )


@app.delete("/shares/{share_id}", response_model=ShareOut)
async def revoke_share(
    share_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TenantShare:
    """Revokes a share (P105-S48): its role assignment goes, so access ends at
    once; a guest token can't be refreshed without another share that
    applies. A guest's mark stays: without it the person would be back in
    "everyone" here, and a guest token still within its lifetime would
    carry everyone's rights. It goes only when the person is admitted to
    this tenant (`POST /users/join`). A group's guest group goes with its
    last share. The home tenant is told through the platform."""
    share = await session.get(TenantShare, share_id)
    if share is None or share.revoked_at is not None:
        raise HTTPException(status_code=404, detail="Keine aktive Freigabe mit dieser Nummer")
    await _require_share_right(user, share.resource_id)
    client = app.state.permission_client
    if share.guest_group:
        siblings = await shares.active_group_shares(session, share.guest_group)
        principal_id = share.guest_group_id
    else:
        siblings = await shares.active_shares(session, share.guest_sub)
        principal_id = share.guest_sub
    others = [s for s in siblings if s.id != share.id]
    if principal_id and not any(
        s.resource_id == share.resource_id and s.role == share.role for s in others
    ):
        await client.revoke_guest_role(
            principal_id, role=share.role, resource_id=share.resource_id, initiated_by=user["sub"]
        )
    share.revoked_at = datetime.now(UTC)
    share.revoked_by = user["sub"]
    await session.commit()
    await session.refresh(share)
    if share.guest_group_id and not others:
        await client.remove_guest_group(share.guest_group_id, initiated_by=user["sub"])
    await publish_event(
        "auth.share.revoked",
        {
            "share_id": share.id,
            "guest_sub": share.guest_sub,
            "guest_username": share.guest_username,
            "guest_group": share.guest_group,
            "resource_id": share.resource_id,
            "role": share.role,
        },
        actor=user["sub"],
    )
    return share


@app.get("/me/guest-shares", response_model=list[GuestShareOut])
async def my_guest_shares(
    user: dict = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> list[TenantShare]:
    """For a guest (P105-S49): what this tenant shares with them or their
    home groups - the guest's way in, since they see no root here."""
    if not shares.is_guest_token(user):
        return []
    return await shares.applicable_shares(
        session, user["sub"], list(user.get(shares.GUEST_GROUPS_CLAIM) or [])
    )


@app.get("/me/received-shares", response_model=list[ReceivedShareOut])
async def my_received_shares(
    user: dict = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> list[dict]:
    """„Geteilt aus Mandant X" (P105-S49): what other tenants currently share
    with the signed-in person or one of their groups here, with the sharing
    tenant's name and a link into its user interface."""
    if not tenant_id(settings) or user.get("iss") == local_token_issuer.LOCAL_ISSUER:
        return []
    groups = list(user.get("groups") or [])
    received = await shares.received_for(
        session, user["sub"], groups, user.get("preferred_username")
    )
    if not received:
        return []
    tenants = sorted({r.from_tenant for r in received})
    entries = await _directory_entries(session, tenants)
    by_id = {e["id"]: e for e in entries}
    result = []
    for row in received:
        entry = by_id.get(row.from_tenant, {})
        base = (entry.get("user_ui_url") or "").rstrip("/")
        key = "case" if row.resource_type == "case" else "folder"
        result.append(
            {
                "id": row.id,
                "from_tenant": row.from_tenant,
                "from_tenant_name": entry.get("display_name") or row.from_tenant,
                "resource_id": row.resource_id,
                "resource_type": row.resource_type,
                "label": row.label,
                "role": row.role,
                "via_group": row.guest_group,
                "shared_at": row.shared_at,
                "url": f"{base}/?{key}={row.resource_id}" if base else None,
            }
        )
    return result


# --- the platform relays share notices (P105-S49) --------------------------


@app.get("/platform/share-notices")
async def pending_share_notices(
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """The notices this tenant's shares owe their home tenants, for
    fleet-management to deliver (platform key)."""
    _require_platform(authorization, shared_realm=False)
    return {
        "tenant": tenant_id(settings),
        "notices": await shares.pending_notices(session),
    }


@app.post("/platform/share-notices/ack")
async def acknowledge_share_notices(
    payload: ShareNoticeAck,
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> dict:
    _require_platform(authorization, shared_realm=False)
    marked = await shares.acknowledge(session, [i.model_dump() for i in payload.items])
    await session.commit()
    return {"acknowledged": marked}


@app.post("/platform/share-notices/inbox")
async def receive_share_notices(
    payload: ShareNoticeInbox,
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Notices from another tenant about shares with this tenant's people or
    groups (platform key). Recorded, and audited as `auth.share.received`/
    `auth.share.ended` - the home side of ADR 0288 Decision 5."""
    _require_platform(authorization, shared_realm=False)
    own = tenant_id(settings)
    if payload.from_tenant == own:
        raise HTTPException(status_code=409, detail="Eigene Freigaben kommen nicht als Hinweis")
    mine = [n.model_dump() for n in payload.notices if own in n.home_tenants]
    changes = await shares.receive(session, payload.from_tenant, mine)
    await session.commit()
    for kind, row in changes:
        await publish_event(
            f"auth.share.{kind}",
            {
                "from_tenant": row.from_tenant,
                "share_id": row.share_id,
                "guest_sub": row.guest_sub,
                "guest_username": row.guest_username,
                "guest_group": row.guest_group,
                "resource_id": row.resource_id,
                "resource_type": row.resource_type,
                "label": row.label,
                "role": row.role,
            },
            actor="platform",
        )
    return {"received": len(mine), "changed": len(changes)}


@app.get("/users/{user_id}", openapi_extra=PUBLIC, response_model=UserLookupOut)
async def get_user(
    user_id: str,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Reverse identity resolution (post-roadmap Phase 19 Session 4, ADR
    0069) - counterpart to `GET /users/lookup` above (name -> UUID):
    `teamspace-service`'s member lists and `permission-service`'s
    delegations only know the raw `principal_id` UUID, no frontend could
    previously resolve it into a username. Same gate as `lookup_user`
    (`users.lookup`, "everyone" group) - same trust level, just the search
    direction is reversed. **Must be registered after all static
    `/users/...` routes** (`/users/lookup`, `/users/directory`,
    `/users/count`, ...) - FastAPI matches paths in registration order, an
    earlier-registered `/users/{user_id}` would otherwise shadow them."""
    await _require_permission(
        user, "users.lookup", "Fehlende Berechtigung 'users.lookup' (everyone-Gruppe entzogen?)"
    )
    match = admin_users.find_user_by_id(app.state.keycloak_admin, user_id)
    if match is None and user_id.isdigit():
        # Since P86-S2: a technical account (`users-admin`, `config-admin`,
        # ...; ADR 0065) has no Keycloak user - its principal is its own
        # integer row id. Since P85 (ADR 0240) such ids are recorded as
        # actors (creators, approvers, claimants), so the UIs resolve them
        # here too, under the same `users.lookup` gate.
        account = await session.get(TechnicalAccount, int(user_id))
        if account is not None:
            match = {"id": user_id, "username": account.username}
    if match is None:
        raise HTTPException(status_code=404, detail=f"Person {user_id!r} unbekannt")
    return match


@app.post("/users/{user_id}/password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_user_password(
    user_id: str, payload: PasswordReset, user: dict = Depends(get_current_user)
) -> None:
    """Password reset by an admin (P98-S3, `admin.user_management`).

    - Refused (`403`) when the target account holds rights at the root that
      the acting admin lacks: otherwise a user admin could reset a config
      admin's password and log in with it.
    - Temporary by default: Keycloak asks for a new password at the next login.
    - Audited as `auth.user.password_reset` (who, for whom, temporary - never
      the password)."""
    await _require_user_management(user)
    if user_id == user["sub"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Das eigene Passwort bitte über die Kontoverwaltung ändern",
        )
    target_rights = await app.state.permission_client.root_permissions(user_id)
    own_rights = await app.state.permission_client.root_permissions(user["sub"])
    beyond = sorted(target_rights - own_rights)
    if beyond:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Das Zielkonto hat Rechte, die Sie nicht haben "
                f"({', '.join(beyond[:5])}{' …' if len(beyond) > 5 else ''}) - "
                "das Passwort kann nur jemand mit mindestens diesen Rechten zurücksetzen"
            ),
        )
    try:
        admin_users.reset_password(
            app.state.keycloak_admin, user_id, payload.password, temporary=payload.temporary
        )
    except UserNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except tenancy.SharedPersonError as exc:
        # P105-S43: the password is the realm's - another tenant's person too.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await publish_event(
        "auth.user.password_reset",
        {"user_id": user_id, "temporary": payload.temporary, "reset_by": user["sub"]},
        actor=user["sub"],
    )


@app.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(user_id: str, user: dict = Depends(get_current_user)) -> None:
    """P55-S2: previously only deleted the Keycloak account - never
    notified `permission-service` (stale `RoleAssignment` rows) or
    `teamspace-service` (stale `TeamspaceMember` rows), leaving both
    accumulate indefinitely for every deleted user. Both cleanup calls run
    AFTER the Keycloak deletion (the security-relevant part) and are
    fail-soft - a `permission-service`/`teamspace-service` outage doesn't
    turn a completed user deletion into a confusing partial-failure `500`,
    see each client's own docstring."""
    await _require_user_management(user)
    try:
        admin_users.delete_user(app.state.keycloak_admin, user_id)
    except UserNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await app.state.permission_client.revoke_all_role_assignments(user_id)
    await app.state.teamspace_client.delete_memberships(user_id)


# --- Fachverfahren-Anbindungen (P105-S28, ADR 0287 Decision 1) ---------------


async def _mark_machine_principal_or_undo(client: dict, initiated_by: str) -> None:
    """The new client's service account leaves the "everyone" group
    (permission-service). If that fails, the client is deleted again: it must
    never exist with everyone's default-open rights."""
    try:
        await app.state.permission_client.set_machine_principal(
            client["principal_id"], client["name"], initiated_by
        )
    except httpx.HTTPError as exc:
        await asyncio.to_thread(
            integration_clients.delete_client, app.state.keycloak_admin, client["client_id"]
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Rechteverwaltung nicht erreichbar - Anbindung nicht angelegt",
        ) from exc


def _integration_client_404(exc: Exception) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"Unbekannte Anbindung: {exc}"
    )


@app.get("/integration-clients/export", response_model=list[IntegrationClientExport])
async def export_integration_clients(x_dms_principal: str = Header(default="")) -> list[dict]:
    """config-service's export of the `integration_clients` category: the
    clients' metadata, never a secret."""
    await _require_service_user_management(x_dms_principal)
    clients = await asyncio.to_thread(integration_clients.list_clients, app.state.keycloak_admin)
    return [
        {
            key: c[key]
            for key in (
                "client_id",
                "name",
                "description",
                "enabled",
                "rate_limit",
                "auth_method",
                "certificate",
            )
        }
        for c in clients
    ]


@app.post("/integration-clients/import", response_model=IntegrationClientImportResult)
async def import_integration_clients(
    payload: list[IntegrationClientExport], x_dms_principal: str = Header(default="")
) -> dict:
    """config-service's import of the `integration_clients` category, by
    client id."""
    await _require_service_user_management(x_dms_principal)
    result = await asyncio.to_thread(
        integration_clients.import_clients,
        app.state.keycloak_admin,
        [entry.model_dump() for entry in payload],
        audience=settings.keycloak_client_id,
        tenant=settings.keycloak_tenant or None,
    )
    imported = {entry.client_id for entry in payload}
    for client in await asyncio.to_thread(
        integration_clients.list_clients, app.state.keycloak_admin
    ):
        if client["client_id"] in imported and client["principal_id"]:
            try:
                await app.state.permission_client.set_machine_principal(
                    client["principal_id"], client["name"], x_dms_principal
                )
            except httpx.HTTPError as exc:
                result["errors"].append(f"{client['client_id']}: Rechteregister: {exc}")
    await publish_event(
        "auth.integration_client.imported",
        {"created": result["created"], "updated": result["updated"]},
        actor=x_dms_principal,
    )
    return result


@app.get("/integration-clients/principals")
async def integration_client_principals(x_dms_principal: str = Header(default="")) -> list[dict]:
    """Which service account belongs to which client id (P105-S33): config-
    service exports webhook subscriptions by client id, since a service
    account's id differs between installations. Services only."""
    await _require_service_user_management(x_dms_principal)
    clients = await asyncio.to_thread(integration_clients.list_clients, app.state.keycloak_admin)
    return [{"client_id": c["client_id"], "principal_id": c["principal_id"]} for c in clients]


@app.get("/integration-clients", response_model=list[IntegrationClientOut])
async def list_integration_clients(user: dict = Depends(get_current_user)) -> list[dict]:
    """The Fachverfahren's machine clients, with their principal and last use.
    Same gate as user management: they hold roles like people."""
    await _require_user_management(user)
    return await asyncio.to_thread(integration_clients.list_clients, app.state.keycloak_admin)


@app.get("/integration-clients/{client_id}", response_model=IntegrationClientOut)
async def get_integration_client(client_id: str, user: dict = Depends(get_current_user)) -> dict:
    await _require_user_management(user)
    try:
        return await asyncio.to_thread(
            integration_clients.get_client, app.state.keycloak_admin, client_id
        )
    except integration_clients.IntegrationClientNotFoundError as exc:
        raise _integration_client_404(exc) from exc


@app.post(
    "/integration-clients",
    response_model=IntegrationClientCreated,
    status_code=status.HTTP_201_CREATED,
)
async def create_integration_client(
    payload: IntegrationClientCreate, user: dict = Depends(get_current_user)
) -> dict:
    """Creates the Keycloak client with its service account. The secret is in
    this response only; OG Doc doesn't keep it."""
    await _require_user_management(user)
    try:
        client, secret = await asyncio.to_thread(
            integration_clients.create_client,
            app.state.keycloak_admin,
            name=payload.name,
            description=payload.description,
            rate_limit=payload.rate_limit,
            audience=settings.keycloak_client_id,
            certificate=payload.certificate,
            tenant=settings.keycloak_tenant or None,
            client_id=payload.client_id,
        )
    except integration_clients.IntegrationClientExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except integration_clients.IntegrationClientError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await _mark_machine_principal_or_undo(client, user["sub"])
    await publish_event(
        "auth.integration_client.created",
        {
            "client_id": client["client_id"],
            "name": client["name"],
            "principal_id": client["principal_id"],
            "auth_method": client["auth_method"],
        },
        actor=user["sub"],
    )
    return {
        "client": client,
        "client_secret": secret,
        "token_endpoint": keycloak_client.public_token_endpoint(settings),
    }


@app.patch("/integration-clients/{client_id}", response_model=IntegrationClientOut)
async def update_integration_client(
    client_id: str, payload: IntegrationClientUpdate, user: dict = Depends(get_current_user)
) -> dict:
    await _require_user_management(user)
    try:
        client = await asyncio.to_thread(
            integration_clients.update_client,
            app.state.keycloak_admin,
            client_id,
            **payload.model_dump(exclude_unset=True),
        )
    except integration_clients.IntegrationClientNotFoundError as exc:
        raise _integration_client_404(exc) from exc
    except integration_clients.IntegrationClientError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # Field names only; never the certificate itself.
    changed = sorted(payload.model_dump(exclude_unset=True))
    event = "auth.integration_client.updated"
    if payload.enabled is not None and set(changed) == {"enabled"}:
        event = "auth.integration_client." + ("enabled" if payload.enabled else "disabled")
    await publish_event(event, {"client_id": client_id, "changed": changed}, actor=user["sub"])
    return client


@app.post("/integration-clients/{client_id}/secret", response_model=IntegrationClientSecret)
async def rotate_integration_client_secret(
    client_id: str, user: dict = Depends(get_current_user)
) -> dict:
    """A new secret; the old one stops working at once."""
    await _require_user_management(user)
    try:
        secret = await asyncio.to_thread(
            integration_clients.rotate_secret, app.state.keycloak_admin, client_id
        )
    except integration_clients.IntegrationClientNotFoundError as exc:
        raise _integration_client_404(exc) from exc
    except integration_clients.IntegrationClientError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await publish_event(
        "auth.integration_client.secret_rotated", {"client_id": client_id}, actor=user["sub"]
    )
    return {
        "client_id": client_id,
        "client_secret": secret,
        "token_endpoint": keycloak_client.public_token_endpoint(settings),
    }


@app.delete("/integration-clients/{client_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_integration_client(client_id: str, user: dict = Depends(get_current_user)) -> None:
    """Deletes the client and revokes its role assignments (fail-soft, like a
    user's deletion)."""
    await _require_user_management(user)
    try:
        principal_id = await asyncio.to_thread(
            integration_clients.delete_client, app.state.keycloak_admin, client_id
        )
    except integration_clients.IntegrationClientNotFoundError as exc:
        raise _integration_client_404(exc) from exc
    if principal_id:
        await app.state.permission_client.revoke_all_role_assignments(principal_id)
        await app.state.permission_client.remove_machine_principal(principal_id, user["sub"])
    await publish_event(
        "auth.integration_client.deleted",
        {"client_id": client_id, "principal_id": principal_id},
        actor=user["sub"],
    )


# Keycloak creates these realm roles itself (default behavior since
# forever) - a package-driven list (14.1/P17-S1) should not list them as an
# "own" DMS role.
_KEYCLOAK_BUILTIN_REALM_ROLE_PREFIXES = ("default-roles-",)
_KEYCLOAK_BUILTIN_REALM_ROLE_NAMES = {"offline_access", "uma_authorization"}


def _is_builtin_realm_role(name: str) -> bool:
    return name in _KEYCLOAK_BUILTIN_REALM_ROLE_NAMES or name.startswith(
        _KEYCLOAK_BUILTIN_REALM_ROLE_PREFIXES
    )


async def _require_service_user_management(x_dms_principal: str) -> None:
    """Like `_require_user_management` above, but for service-to-service
    calls without a Keycloak JWT (`X-DMS-Principal` header instead of
    `Depends(get_current_user)`) - identical pattern to
    `workflow_service.main._require_object_config`. Used by
    `config-service`'s configuration package import (14.1, P17-S1), which
    needs to be able to create new realm roles under its own name
    (`X-DMS-Principal: config-service`)."""
    allowed = bool(x_dms_principal) and await app.state.permission_client.has_permission(
        x_dms_principal, "admin.user_management"
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Fehlende Domain-Admin-Rolle 'Nutzer-/Rechteverwaltung'",
        )


@app.get("/realm-roles", response_model=list[RealmRoleOut])
def list_realm_roles() -> list[dict]:
    """Currently existing Keycloak realm roles (14.1, P17-S1) - basis for
    the export branch of a configuration package (`config-service`'s
    `realm_roles` category). Ungated like `GET /users/count` etc. - returns
    only names, no sensitive data, identical trust model to
    `permission-service`'s `GET /roles`, which is likewise ungated."""
    roles = app.state.keycloak_admin.get_realm_roles()
    return [{"name": role["name"]} for role in roles if not _is_builtin_realm_role(role["name"])]


@app.post("/realm-roles", status_code=status.HTTP_204_NO_CONTENT)
async def ensure_realm_roles(
    payload: RealmRolesRequest, x_dms_principal: str = Header(default="")
) -> None:
    """Creates the given realm roles idempotently (14.1, P17-S1) - identical
    primitive to `bootstrap._ensure_dms_admin_role`
    (`create_realm_role(..., skip_exists=True)`), here for arbitrary names
    supplied by a configuration package (e.g. `dms-poststelle`, 2.5)
    instead of hardcoded for `dms-admin`. Only creates the role, does not
    assign it to anyone - assignment continues to happen outside this
    service via the Keycloak Admin Console (see `bootstrap.py`)."""
    await _require_service_user_management(x_dms_principal)
    for name in payload.names:
        app.state.keycloak_admin.create_realm_role(payload={"name": name}, skip_exists=True)


# Realm roles the system creates or relies on (P94-S3): never deletable.
_PROTECTED_REALM_ROLE_PREFIXES = ("domain-admin-",)
_PROTECTED_REALM_ROLE_NAMES = frozenset({"dms-admin", "dms-poststelle"})


def _is_protected_realm_role(name: str) -> bool:
    return (
        _is_builtin_realm_role(name)
        or name in _PROTECTED_REALM_ROLE_NAMES
        or name.startswith(_PROTECTED_REALM_ROLE_PREFIXES)
    )


@app.delete("/realm-roles/{role_name}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_realm_role(role_name: str, x_dms_principal: str = Header(default="")) -> None:
    """Deletes a realm role (P94-S3) - test suites had left ~130 behind and
    there was no way to remove one. Keycloak's built-ins, `dms-admin`,
    `dms-poststelle` and every `domain-admin-*` role are `409`. Same gate as
    `POST /realm-roles`."""
    await _require_service_user_management(x_dms_principal)
    if _is_protected_realm_role(role_name):
        raise HTTPException(
            status_code=409, detail=f"Realm-Rolle {role_name!r} ist systemseitig und nicht löschbar"
        )
    if admin_users.find_realm_role(app.state.keycloak_admin, role_name) is None:
        raise HTTPException(status_code=404, detail=f"Rolle {role_name!r} unbekannt")
    app.state.keycloak_admin.delete_realm_role(role_name)


@app.post("/realm-roles/{role_name}/assignments", status_code=status.HTTP_204_NO_CONTENT)
async def assign_realm_role(
    role_name: str, payload: RealmRoleAssignmentIn, user: dict = Depends(get_current_user)
) -> None:
    """The missing counterpart to `POST /realm-roles` above (Phase 78
    Session 3): that endpoint only creates a role, its own docstring
    explicitly says "assignment continues to happen outside this service
    via the Keycloak Admin Console" - this closes that gap for real.
    Gated like `POST /users`/`GET /users` (`admin.user_management`), the
    same "user/permission management" domain as every other admin-facing
    identity mutation in this service."""
    await _require_user_management(user)
    role = admin_users.find_realm_role(app.state.keycloak_admin, role_name)
    if role is None:
        raise HTTPException(status_code=404, detail=f"Rolle {role_name!r} unbekannt")
    target = admin_users.find_user_by_username(app.state.keycloak_admin, payload.username)
    if target is None:
        raise HTTPException(status_code=404, detail=f"Benutzer {payload.username!r} unbekannt")
    admin_users.assign_realm_role_to_user(app.state.keycloak_admin, role=role, user_id=target["id"])


@app.delete(
    "/realm-roles/{role_name}/assignments/{username}", status_code=status.HTTP_204_NO_CONTENT
)
async def unassign_realm_role(
    role_name: str, username: str, user: dict = Depends(get_current_user)
) -> None:
    await _require_user_management(user)
    role = admin_users.find_realm_role(app.state.keycloak_admin, role_name)
    if role is None:
        raise HTTPException(status_code=404, detail=f"Rolle {role_name!r} unbekannt")
    target = admin_users.find_user_by_username(app.state.keycloak_admin, username)
    if target is None:
        raise HTTPException(status_code=404, detail=f"Benutzer {username!r} unbekannt")
    admin_users.unassign_realm_role_from_user(
        app.state.keycloak_admin, role=role, user_id=target["id"]
    )


@app.get("/realm-roles/{role_name}/assignments", response_model=list[UserLookupOut])
async def list_realm_role_assignments(
    role_name: str, user: dict = Depends(get_current_user)
) -> list[dict]:
    """Same trimmed `UserLookupOut` shape as `GET /groups/{name}/members` -
    deliberately minimal, not a general directory function (see that
    endpoint's docstring)."""
    await _require_user_management(user)
    role = admin_users.find_realm_role(app.state.keycloak_admin, role_name)
    if role is None:
        raise HTTPException(status_code=404, detail=f"Rolle {role_name!r} unbekannt")
    return admin_users.list_realm_role_members(app.state.keycloak_admin, role_name)


async def _maybe_defer_to_approval(
    *, action_type: str, initiated_by: str, payload: dict
) -> str | None:
    """Post-Roadmap Phase 39 Session 3 (ADR 0153) - shared four-eyes gate
    for the AD-group-mapping admin endpoints below, mirroring
    `permission-service`'s own `get_approval_config`/`_request_approval`
    pattern (ADR 0130/0151) but via the remote calls added to
    `PermissionServiceClient` for this session, since the approval-config
    itself lives in `permission-service`'s database, not this service's.
    Returns the new pending request's id if the action is gated, `None` if
    it should proceed immediately."""
    if not await app.state.permission_client.requires_approval(action_type):
        return None
    return await app.state.permission_client.request_approval(
        action_type=action_type, initiated_by=initiated_by, payload=payload
    )


@app.get("/ad-group-mappings", response_model=list[AdGroupRoleMappingOut])
async def list_ad_group_mappings(
    user: dict = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> list[AdGroupRoleMapping]:
    """AD group->internal role mapping (4.4, P24-S2, admin CRUD) - gated
    like `GET /users` (`admin.user_management`, same "user/permission
    management" domain, since a misconfigured mapping can silently grant
    users additional roles)."""
    await _require_user_management(user)
    return await ad_group_mapping.list_mappings(session)


@app.post("/ad-group-mappings", response_model=AdGroupRoleMappingActionResult, status_code=201)
async def create_ad_group_mapping(
    payload: AdGroupRoleMappingIn,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AdGroupRoleMappingActionResult:
    """Creates a new mapping - takes effect starting with the next `GET
    /me` resolution (no caching delay, see
    `ad_group_mapping.resolve_roles_for_groups`). Since Post-Roadmap Phase
    39 Session 3 (ADR 0153), optionally gated via the generic four-eyes
    mechanism (`auth.ad_group_role_mapping.create`) - response shape
    changes from a bare `AdGroupRoleMappingOut` to this wrapper regardless
    of whether approval is configured, same convention as
    `permission_service.schemas.RoleActionResult`. Audited via
    `auth.ad_group_role_mapping.created` (`audit-service` already consumes
    `auth.>`, no new audit mechanism needed) as well as `created_by`/
    `created_at` directly on the row."""
    await _require_user_management(user)
    principal_id = user.get("sub")
    request_id = await _maybe_defer_to_approval(
        action_type="auth.ad_group_role_mapping.create",
        initiated_by=principal_id,
        payload={"ad_group_name": payload.ad_group_name, "role_name": payload.role_name},
    )
    if request_id is not None:
        return AdGroupRoleMappingActionResult(
            status="pending_approval", approval_request_id=request_id
        )
    mapping = await ad_group_mapping.create_mapping(
        session,
        ad_group_name=payload.ad_group_name,
        role_name=payload.role_name,
        created_by=user.get("preferred_username") or principal_id,
    )
    await session.commit()
    await publish_event(
        "auth.ad_group_role_mapping.created",
        {
            "id": mapping.id,
            "ad_group_name": mapping.ad_group_name,
            "role_name": mapping.role_name,
        },
        actor=principal_id,
    )
    return AdGroupRoleMappingActionResult(status="created", mapping=mapping)


@app.delete("/ad-group-mappings/{mapping_id}", response_model=AdGroupMappingApprovalStatus)
async def delete_ad_group_mapping(
    mapping_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AdGroupMappingApprovalStatus:
    """Deletes a mapping - takes effect the same way as creation, starting
    with the next `GET /me` resolution. `404` for an unknown `mapping_id`.
    Since Post-Roadmap Phase 39 Session 3 (ADR 0153), optionally gated via
    the generic four-eyes mechanism (`auth.ad_group_role_mapping.delete`) -
    response changes from `204 No Content` to `200` with a body regardless
    of whether approval is configured (no frontend caller existed before
    this session to break, see ADR 0153 "Consequences"), mirroring ADR
    0151's identical `PUT /roles/{id}` precedent."""
    await _require_user_management(user)
    principal_id = user.get("sub")
    request_id = await _maybe_defer_to_approval(
        action_type="auth.ad_group_role_mapping.delete",
        initiated_by=principal_id,
        payload={"mapping_id": mapping_id},
    )
    if request_id is not None:
        return AdGroupMappingApprovalStatus(
            status="pending_approval", approval_request_id=request_id
        )
    try:
        mapping = await ad_group_mapping.delete_mapping(session, mapping_id)
    except ad_group_mapping.MappingNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "auth.ad_group_role_mapping.deleted",
        {
            "id": mapping_id,
            "ad_group_name": mapping.ad_group_name,
            "role_name": mapping.role_name,
        },
        actor=principal_id,
    )
    return AdGroupMappingApprovalStatus(status="deleted")


@app.get("/ad-group-composite-rules", response_model=list[AdGroupCompositeRuleOut])
async def list_ad_group_composite_rules(
    user: dict = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> list[dict]:
    """AND-composite counterpart of `GET /ad-group-mappings` (4.4,
    Post-Roadmap Phase 39 Session 3, ADR 0153) - same gate, same domain."""
    await _require_user_management(user)
    return await ad_group_mapping.list_composite_rules(session)


@app.post(
    "/ad-group-composite-rules", response_model=AdGroupCompositeRuleActionResult, status_code=201
)
async def create_ad_group_composite_rule(
    payload: AdGroupCompositeRuleIn,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AdGroupCompositeRuleActionResult:
    """Creates an AND-composite rule (4.4, Post-Roadmap Phase 39 Session 3,
    ADR 0153) - a principal must belong to EVERY group in
    `payload.ad_group_names` (at least 2, `422` otherwise) to receive
    `payload.role_name`, as opposed to `POST /ad-group-mappings`'s
    OR-across-rows semantics. Same optional four-eyes wiring
    (`auth.ad_group_role_composite_rule.create`) as the simple mapping
    endpoint above."""
    await _require_user_management(user)
    if len(dict.fromkeys(payload.ad_group_names)) < 2:
        raise HTTPException(
            status_code=422,
            detail=(
                "Eine Verbund-Regel braucht mindestens 2 unterschiedliche Gruppen (AND-Logik) - "
                "fuer eine einzelne Gruppe die einfache Zuordnung verwenden"
            ),
        )
    principal_id = user.get("sub")
    request_id = await _maybe_defer_to_approval(
        action_type="auth.ad_group_role_composite_rule.create",
        initiated_by=principal_id,
        payload={"role_name": payload.role_name, "ad_group_names": payload.ad_group_names},
    )
    if request_id is not None:
        return AdGroupCompositeRuleActionResult(
            status="pending_approval", approval_request_id=request_id
        )
    rule = await ad_group_mapping.create_composite_rule(
        session,
        role_name=payload.role_name,
        ad_group_names=payload.ad_group_names,
        created_by=user.get("preferred_username") or principal_id,
    )
    await session.commit()
    await publish_event("auth.ad_group_role_composite_rule.created", rule, actor=principal_id)
    return AdGroupCompositeRuleActionResult(status="created", rule=AdGroupCompositeRuleOut(**rule))


@app.delete("/ad-group-composite-rules/{rule_id}", response_model=AdGroupMappingApprovalStatus)
async def delete_ad_group_composite_rule(
    rule_id: int,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AdGroupMappingApprovalStatus:
    """Deletes a composite rule (4.4, Post-Roadmap Phase 39 Session 3,
    ADR 0153) - `404` for an unknown `rule_id`, same optional four-eyes
    wiring as the other three mutating endpoints on this admin surface."""
    await _require_user_management(user)
    principal_id = user.get("sub")
    request_id = await _maybe_defer_to_approval(
        action_type="auth.ad_group_role_composite_rule.delete",
        initiated_by=principal_id,
        payload={"rule_id": rule_id},
    )
    if request_id is not None:
        return AdGroupMappingApprovalStatus(
            status="pending_approval", approval_request_id=request_id
        )
    try:
        rule = await ad_group_mapping.delete_composite_rule(session, rule_id)
    except ad_group_mapping.CompositeRuleNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
    await publish_event("auth.ad_group_role_composite_rule.deleted", rule, actor=principal_id)
    return AdGroupMappingApprovalStatus(status="deleted")


@app.get("/ad-group-mappings/default-role", response_model=AdGroupMappingDefaultRoleOut)
async def get_ad_group_mapping_default_role(
    user: dict = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> AdGroupMappingDefaultRoleOut:
    """Configurable default role for AD groups matching neither a simple
    mapping nor a composite rule (4.4, Post-Roadmap Phase 39 Session 3,
    ADR 0153 - the other named scope cut from ADR 0093). Deliberately
    plain-gated - reads are never four-eyes-relevant, same as every other
    `GET` in this file. `PUT` below gained optional four-eyes since Phase 53
    Session 1 (ADR 0171), reversing ADR 0153's own deliberate scope cut on
    explicit request."""
    await _require_user_management(user)
    existing = await ad_group_mapping.get_default_role_config(session)
    return AdGroupMappingDefaultRoleOut(
        default_role_name=existing.default_role_name if existing else None,
        updated_at=existing.updated_at if existing else datetime.now(UTC),
        updated_by=existing.updated_by if existing else None,
    )


@app.put("/ad-group-mappings/default-role", response_model=AdGroupMappingDefaultRoleActionResult)
async def set_ad_group_mapping_default_role(
    payload: AdGroupMappingDefaultRoleIn,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AdGroupMappingDefaultRoleActionResult:
    """Sets/resets (`default_role_name=null`) the default role above.
    Optionally four-eyes-gated since Phase 53 Session 1 (ADR 0171, action
    type `auth.ad_group_mapping.default_role_set`) - same
    `_maybe_defer_to_approval` pattern the other three AD-group-mapping
    mutations already use (ADR 0153), applied here for the first time. A
    compromised `admin.user_management` account could previously grant a
    broad default role to every otherwise-unmapped AD group member with no
    second approver - ADR 0153 itself named this as the accepted risk of
    deliberately not building it; this session builds it, on request."""
    await _require_user_management(user)
    principal_id = user.get("sub")
    request_id = await _maybe_defer_to_approval(
        action_type="auth.ad_group_mapping.default_role_set",
        initiated_by=principal_id,
        payload={"default_role_name": payload.default_role_name},
    )
    if request_id is not None:
        return AdGroupMappingDefaultRoleActionResult(
            status="pending_approval", approval_request_id=request_id
        )
    config = await ad_group_mapping.set_default_role(
        session,
        default_role_name=payload.default_role_name,
        updated_by=user.get("preferred_username") or principal_id,
    )
    await session.commit()
    await publish_event(
        "auth.ad_group_mapping.default_role_set",
        {"default_role_name": config.default_role_name},
        actor=principal_id,
    )
    return AdGroupMappingDefaultRoleActionResult(
        status="set",
        config=AdGroupMappingDefaultRoleOut(
            default_role_name=config.default_role_name,
            updated_at=config.updated_at,
            updated_by=config.updated_by,
        ),
    )


@app.get("/ad-group-mapping-config", response_model=AdGroupMappingConfigBundle)
async def export_ad_group_mapping_config(
    x_dms_principal: str = Header(default=""), session: AsyncSession = Depends(get_session)
) -> AdGroupMappingConfigBundle:
    """`config-service`'s export target for the new `ad_group_mappings`
    category (7.3, Post-Roadmap Phase 39 Session 3, ADR 0153) - service-
    to-service-gated (`X-DMS-Principal`/`_require_service_user_management`)
    like `GET`/`POST /realm-roles`, not the bearer-token admin CRUD
    endpoints above (see `schemas.AdGroupMappingConfigBundle`'s docstring
    for why)."""
    await _require_service_user_management(x_dms_principal)
    mappings = await ad_group_mapping.list_mappings(session)
    rules = await ad_group_mapping.list_composite_rules(session)
    default_role_name = await ad_group_mapping.get_default_role(session)
    return AdGroupMappingConfigBundle(
        mappings=[
            AdGroupRoleMappingIn(ad_group_name=m.ad_group_name, role_name=m.role_name)
            for m in mappings
        ],
        composite_rules=[
            AdGroupCompositeRuleIn(role_name=r["role_name"], ad_group_names=r["ad_group_names"])
            for r in rules
        ],
        default_role_name=default_role_name,
    )


@app.post("/ad-group-mapping-config/import", status_code=status.HTTP_204_NO_CONTENT)
async def import_ad_group_mapping_config(
    payload: AdGroupMappingConfigBundle,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    """`config-service`'s import target for the `ad_group_mappings`
    category. Idempotent per item (skips an exact existing mapping/rule
    instead of erroring, same `skip_exists` reasoning as `POST
    /realm-roles`) and unconditionally overwrites `default_role_name`
    (matching how every other singleton-config category in this project's
    config-import behaves, e.g. `apply_sso_config`). Deliberately bypasses
    the four-eyes checks of the admin CRUD endpoints - the same
    pre-existing precedent as `POST /realm-roles`, not a new gap
    introduced by this session (see ADR 0153 "Rationale")."""
    await _require_service_user_management(x_dms_principal)
    for mapping in payload.mappings:
        if not await ad_group_mapping.mapping_exists(
            session, ad_group_name=mapping.ad_group_name, role_name=mapping.role_name
        ):
            await ad_group_mapping.create_mapping(
                session,
                ad_group_name=mapping.ad_group_name,
                role_name=mapping.role_name,
                created_by=x_dms_principal,
            )
    for rule in payload.composite_rules:
        if not await ad_group_mapping.composite_rule_exists(
            session, role_name=rule.role_name, ad_group_names=rule.ad_group_names
        ):
            await ad_group_mapping.create_composite_rule(
                session,
                role_name=rule.role_name,
                ad_group_names=rule.ad_group_names,
                created_by=x_dms_principal,
            )
    # Unconditional, including `None` (explicit reset) - the category is
    # only ever passed here when it was actually part of the import
    # package (`config_service.imports.apply_import`'s own `is not None`
    # guard on the OUTER `doc.ad_group_mappings`), so `None` here means
    # the SOURCE environment's default role genuinely was unset, not "no
    # opinion" the way an absent category would be.
    await ad_group_mapping.set_default_role(
        session, default_role_name=payload.default_role_name, updated_by=x_dms_principal
    )
    await session.commit()


@app.get("/superuser/status", response_model=SuperuserStatus)
async def get_superuser_status() -> SuperuserStatus:
    """Break-glass status (4.6) for the admin UI banner display - activation
    itself runs through the Permission Service's already-existing generic
    approval flow (`POST /approval-requests` with
    `action_type="auth.superuser.activate"`), not through an endpoint
    here."""
    try:
        active, expires_at = await superuser.get_status(app.state.session_factory)
    except superuser.SuperuserNotConfiguredError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return SuperuserStatus(
        active=active,
        expires_at=expires_at.isoformat() if expires_at else None,
        principal_id=await superuser.get_principal_id(app.state.session_factory),
    )


@app.post("/superuser/deactivate", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_superuser() -> None:
    """Early, voluntary termination of the activation (4.6) - complements
    the automatic expiry via the poll loop."""
    try:
        await superuser.deactivate(app.state.session_factory)
    except superuser.SuperuserNotConfiguredError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    # No authenticated caller context at this endpoint - the deactivated
    # superuser account itself is the next-best attribution (there's only
    # one, see get_superuser_status).
    await publish_event(
        "auth.superuser.deactivated",
        {"reason": "manual"},
        actor=await superuser.get_principal_id(app.state.session_factory),
    )


# --- SSO/automatic login (post-roadmap feature, Kerberos/SPNEGO via
# Keycloak) --------------------------------------------------------------


async def _get_or_create_sso_config(session: AsyncSession) -> SsoConfig:
    config = await session.get(SsoConfig, _SSO_CONFIG_ID)
    if config is None:
        config = SsoConfig(id=_SSO_CONFIG_ID, enabled=False, updated_at=datetime.now(UTC))
        session.add(config)
        await session.flush()
    return config


def _redirect_uri_origin_allowed(redirect_uri: str) -> bool:
    """Open-redirect protection for `GET /oidc/authorize`/`POST /oidc/
    callback` - `redirect_uri` comes from the client, so it must be checked
    against a fixed allow list, exactly the same principle as
    gateway-service's `cors_allowed_origins`."""
    parsed = urlparse(redirect_uri)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    return origin in settings.sso_redirect_uri_allowed_origins


@app.get("/oidc/authorize", response_model=OidcAuthorizeOut)
async def oidc_authorize(
    redirect_uri: str,
    state: str,
    idp: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> OidcAuthorizeOut:
    """SSO/automatic login - the login entry point itself, therefore public
    (no DMS token exists at this point yet). Returns only the URL, the
    client navigates there itself (no server-side redirect, consistent with
    the rest of this project's service style). Since P105-S10 `idp` names
    a configured SAML identity provider: Keycloak then goes straight to it
    (`kc_idp_hint`)."""
    if not _redirect_uri_origin_allowed(redirect_uri):
        raise HTTPException(status_code=400, detail="redirect_uri nicht erlaubt")
    hint = None
    if idp is not None:
        # P105-S50: the platform's brokering, offered by `GET /saml-idps/public`.
        offered = {b.alias for b in await _broker_logins(session)}
        if idp in offered and idp.startswith(BROKER_IDP_PREFIX):
            hint = broker.broker_alias(idp.removeprefix(BROKER_IDP_PREFIX))
        elif idp in offered:
            hint = idp
        else:
            row = await session.get(SamlIdp, idp)
            if row is None or not row.enabled:
                raise HTTPException(status_code=404, detail=f"Anmeldedienst {idp!r} unbekannt")
            hint = saml.keycloak_alias(settings, idp)
    state_param = state or str(uuid.uuid4())
    return OidcAuthorizeOut(
        authorization_url=keycloak_client.authorization_url(
            settings, redirect_uri=redirect_uri, state=state_param, idp_hint=hint
        )
    )


@app.post("/oidc/callback", response_model=TokenResponse)
async def oidc_callback(
    payload: OidcCallbackRequest,
    x_dms_maintenance_active: str = Header(default="false"),
    x_dms_client_ip: str | None = Header(default=None),
    user_agent: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> TokenResponse:
    """Exchanges the `code` delivered by Keycloak's redirect for tokens
    server-side - identical response format to `POST /login`, so nothing
    needs to change in the frontend's token storage mechanism. Public like
    `/oidc/authorize` (the caller has no DMS token yet).

    Same emergency-shutdown lock as `POST /login` (4.8) - there it's
    checked BEFORE the actual login, here only AFTERWARD (the username is
    not known before the code exchange): if maintenance mode is active and
    the token does not belong to the superuser, the freshly issued tokens
    are discarded instead of being returned - otherwise SSO would bypass
    the lock that the form login already enforces."""
    if not _redirect_uri_origin_allowed(payload.redirect_uri):
        raise HTTPException(status_code=400, detail="redirect_uri nicht erlaubt")
    try:
        raw_tokens = await keycloak_client.exchange_code(
            settings, code=payload.code, redirect_uri=payload.redirect_uri
        )
    except InvalidCredentialsError as exc:
        metrics.count_login("sso", "rejected")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    # P105-S50: guests of other tenants come through SSO too.
    tokens, auth_method = await _sso_tokens(raw_tokens, session)

    if x_dms_maintenance_active.lower() == "true":
        claims = app.state.combined_validator.validate(tokens.access_token)
        if claims.get("preferred_username") != superuser.SUPERUSER_USERNAME:
            metrics.count_login("sso", "maintenance")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Systemweite Notfallsperre aktiv - Login nur für den Superuser möglich",
            )
    metrics.count_login(auth_method, "success")
    await _maybe_track_session_event(
        session,
        access_token=tokens.access_token,
        event_type="login",
        auth_method=auth_method,
        client_ip=x_dms_client_ip,
        user_agent=user_agent,
    )
    await session.commit()
    return tokens


@app.get("/sso-config", response_model=SsoConfigOut)
async def get_sso_config(session: AsyncSession = Depends(get_session)) -> SsoConfigOut:
    """Ungated like `GET /share-link-config` in document-service - purely
    information about whether SSO is active, no sensitive data.
    `login/page.tsx` queries this BEFORE showing the password form."""
    config = await _get_or_create_sso_config(session)
    await session.commit()
    return config


@app.put("/sso-config", response_model=SsoConfigOut)
async def put_sso_config(
    payload: SsoConfigIn,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> SsoConfigOut:
    """Unlike `GET`, gated - turning SSO on/off is security-relevant
    (`admin.user_management`, same domain as user management itself)."""
    await _require_user_management(user)
    config = await _get_or_create_sso_config(session)
    config.enabled = payload.enabled
    config.updated_at = datetime.now(UTC)
    await session.commit()
    return config


# --- The AD/LDAP directory (P105-S8, ADR 0284) -----------------------------


def _directory_out(config) -> DirectoryConfigOut:
    return DirectoryConfigOut(
        **{field: getattr(config, field) for field in directory.FIELDS if field != "groups_allow"},
        groups_allow=config.groups_allow or [],
        has_bind_password=config.bind_password_encrypted is not None,
        configured=config.component_id is not None,
        updated_at=config.updated_at,
        updated_by=config.updated_by,
        platform_state=config.platform_state,
        platform_error=config.platform_error,
    )


def _directory_event_payload(config, *, password_changed: bool) -> dict:
    """What the audit trail records of a change: never the password."""
    return {
        "enabled": config.enabled,
        "connection_url": config.connection_url,
        "bind_dn": config.bind_dn,
        "users_dn": config.users_dn,
        "groups_enabled": config.groups_enabled,
        "groups_dn": config.groups_dn,
        "groups_mirror": config.groups_mirror,
        "groups_allow": config.groups_allow or [],
        "password_changed": password_changed,
    }


def _directory_http_error(exc: directory.DirectoryError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


@app.get("/directory-config", response_model=DirectoryConfigOut)
async def get_directory_config(
    user: dict = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> DirectoryConfigOut:
    await _require_user_management(user)
    config = await directory.get_config(session)
    await session.commit()
    return _directory_out(config)


@app.put("/directory-config", response_model=DirectoryConfigActionResult)
async def put_directory_config(
    payload: DirectoryConfigIn,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> DirectoryConfigActionResult:
    """Stores the configuration and applies it to Keycloak. Optionally
    four-eyes (`auth.directory_config.update`); the approval request then
    carries the new bind password only in encrypted form."""
    await _require_user_management(user)
    values = payload.model_dump(exclude={"bind_password"})
    try:
        encrypted = (
            directory.encrypt_password(payload.bind_password, settings.directory_credentials_key)
            if payload.bind_password
            else None
        )
    except directory.DirectoryError as exc:
        raise _directory_http_error(exc) from exc
    request_id = await _maybe_defer_to_approval(
        action_type="auth.directory_config.update",
        initiated_by=user.get("sub"),
        payload={
            "values": values,
            "bind_password_encrypted": base64.b64encode(encrypted).decode() if encrypted else None,
        },
    )
    if request_id is not None:
        return DirectoryConfigActionResult(
            status="pending_approval", approval_request_id=request_id
        )
    updated_by = user.get("preferred_username") or user.get("sub")
    try:
        config = await directory.save_and_apply(
            session, app.state.keycloak_admin, settings, values, encrypted, updated_by
        )
    except directory.DirectoryError as exc:
        await session.rollback()
        raise _directory_http_error(exc) from exc
    await session.commit()
    await publish_event(
        "auth.directory_config.updated",
        _directory_event_payload(config, password_changed=encrypted is not None),
        actor=user.get("sub"),
    )
    # Mirror on, off or narrowed: the groups follow right away (P105-S9).
    await _mirror_directory_groups(only_if_active=False)
    return DirectoryConfigActionResult(
        # P105-S44: on a shared realm the platform still has to apply it.
        status="pending_platform" if settings.keycloak_tenant else "applied",
        config=_directory_out(config),
    )


@app.post("/directory-config/test", status_code=status.HTTP_204_NO_CONTENT)
async def test_directory_config(
    payload: DirectoryTestIn | None = None,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Connection and bind, tested by Keycloak itself - with the stored
    configuration, or the form's unsaved values."""
    await _require_user_management(user)
    form = payload.config if payload is not None else None
    try:
        await directory.test_connection(
            session,
            app.state.keycloak_admin,
            settings,
            form.model_dump(exclude={"bind_password"}) if form is not None else None,
            form.bind_password if form is not None and form.bind_password else None,
        )
    except directory.DirectoryError as exc:
        raise _directory_http_error(exc) from exc
    finally:
        await session.rollback()


@app.post("/directory-config/sync", response_model=DirectorySyncOut)
async def sync_directory(
    mode: str = Query(default="changed", pattern="^(full|changed)$"),
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> DirectorySyncOut:
    """A sync now (full or changed users), then the locking reconciliation."""
    await _require_user_management(user)
    try:
        result, reconciled = await directory.sync_and_reconcile(
            session, app.state.keycloak_admin, settings, mode, _end_directory_sessions
        )
    except directory.DirectoryError as exc:
        await session.rollback()
        raise _directory_http_error(exc) from exc
    await session.commit()
    await publish_event(
        "auth.directory.synced",
        {"mode": mode, "users": result.get("users"), "groups": result.get("groups")},
        actor=user.get("sub"),
    )
    await _publish_directory_reconcile(reconciled, user.get("sub") or "system:directory-sync")
    mirrored = await _mirror_directory_groups(only_if_active=True)
    return DirectorySyncOut(
        sync=result, reconcile=reconciled.to_json() if reconciled else None, mirror=mirrored
    )


@app.get("/directory-config/status", response_model=DirectoryStatusOut)
async def directory_status(
    user: dict = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> DirectoryStatusOut:
    await _require_user_management(user)
    result = await directory.status(session)
    await session.commit()
    return DirectoryStatusOut(**result)


# --- SAML 2.0 identity providers (P105-S10, ADR 0284 Decision 4) -----------


def _saml_out(idp: SamlIdp) -> SamlIdpOut:
    return SamlIdpOut(
        **{f: getattr(idp, f) for f in saml.FIELDS if f not in ("metadata_xml", "groups")},
        alias=idp.alias,
        has_metadata_xml=bool(idp.metadata_xml),
        groups=idp.groups or [],
        idp_entity_id=idp.idp_entity_id,
        sso_url=idp.sso_url,
        imported_at=idp.imported_at,
        updated_at=idp.updated_at,
        updated_by=idp.updated_by,
        sp=SamlSpInfo(**saml.sp_info(settings, idp.alias)),
        platform_state=idp.platform_state,
        platform_error=idp.platform_error,
    )


def _saml_event(idp: SamlIdp) -> dict:
    return {
        "alias": idp.alias,
        "display_name": idp.display_name,
        "enabled": idp.enabled,
        "metadata_url": idp.metadata_url,
        "idp_entity_id": idp.idp_entity_id,
        "groups": idp.groups or [],
        "link_existing": idp.link_existing,
    }


@app.get("/saml-idps/public", response_model=list[SamlIdpPublic])
async def list_public_saml_idps(session: AsyncSession = Depends(get_session)) -> list:
    """What the login page offers as „Anmelden über …" - public, like
    `GET /sso-config` (no token exists yet)."""
    rows = (await session.execute(select(SamlIdp).order_by(SamlIdp.display_name))).scalars()
    offered = [
        SamlIdpPublic(alias=r.alias, display_name=r.display_name)
        for r in rows
        if r.enabled
        and not r.hide_on_login
        # On a shared realm only what the platform has applied (P105-S44).
        and (not settings.keycloak_tenant or r.platform_state == "applied")
    ]
    return offered + await _broker_logins(session)


BROKER_IDP_PREFIX = "tenant:"


async def _broker_logins(session: AsyncSession) -> list[SamlIdpPublic]:
    """Sign-in through the platform's brokering (P105-S50): on the shared
    realm one entry per tenant with a Keycloak of its own (its name, alias
    `tenant:<id>`: „Anmelden über Zweckverband"), in such a tenant
    „Plattform-Konto" (`platform`)."""
    try:
        if settings.keycloak_tenant:
            logins = await asyncio.to_thread(app.state.keycloak_admin.broker_logins)
            return [
                SamlIdpPublic(
                    alias=f"{BROKER_IDP_PREFIX}{entry['tenant']}",
                    display_name=entry["display_name"],
                )
                for entry in logins
            ]
        if dedicated_tenant(settings):
            row = await dedicated.broker_applied(session)
            if row is not None:
                return [
                    SamlIdpPublic(alias=broker.PLATFORM_IDP_ALIAS, display_name=row.display_name)
                ]
    except Exception:
        logger.warning("broker_logins_unavailable", exc_info=True)
    return []


@app.get("/saml-idps", response_model=list[SamlIdpOut])
async def list_saml_idps(
    user: dict = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> list[SamlIdpOut]:
    await _require_user_management(user)
    rows = (await session.execute(select(SamlIdp).order_by(SamlIdp.alias))).scalars()
    return [_saml_out(r) for r in rows]


@app.put("/saml-idps/{alias}", response_model=SamlIdpActionResult)
async def put_saml_idp(
    alias: str,
    payload: SamlIdpIn,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> SamlIdpActionResult:
    """Creates or updates an identity provider and applies it to Keycloak.
    An IdP decides who a user is (and, with `link_existing`, may log into an
    existing account), so a change may be four-eyes
    (`auth.saml_idp.update`)."""
    await _require_user_management(user)
    values = payload.model_dump()
    request_id = await _maybe_defer_to_approval(
        action_type="auth.saml_idp.update",
        initiated_by=user.get("sub"),
        payload={"alias": alias, "values": values},
    )
    if request_id is not None:
        return SamlIdpActionResult(status="pending_approval", approval_request_id=request_id)
    try:
        idp = await saml.save_and_apply(
            session,
            app.state.keycloak_admin,
            settings,
            alias,
            values,
            user.get("preferred_username") or user.get("sub"),
        )
    except saml.SamlError as exc:
        await session.rollback()
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    await session.commit()
    await publish_event("auth.saml_idp.updated", _saml_event(idp), actor=user.get("sub"))
    return SamlIdpActionResult(
        status="pending_platform" if settings.keycloak_tenant else "applied", idp=_saml_out(idp)
    )


@app.delete("/saml-idps/{alias}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_saml_idp(
    alias: str,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Removes the identity provider. Accounts it created or linked stay;
    they log in by other means (directory password, another IdP)."""
    await _require_user_management(user)
    try:
        idp = await saml.delete(session, app.state.keycloak_admin, alias, settings)
    except saml.SamlError as exc:
        await session.rollback()
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    await session.commit()
    await publish_event(
        "auth.saml_idp.deleted",
        {"alias": alias, "display_name": idp.display_name},
        actor=user.get("sub"),
    )


async def _apply_approved_saml_idp(payload: dict, initiated_by, actor) -> None:
    """The four-eyes path of `PUT /saml-idps/{alias}` (consumer.py)."""
    async with app.state.session_factory() as session:
        idp = await saml.save_and_apply(
            session,
            app.state.keycloak_admin,
            settings,
            payload["alias"],
            payload["values"],
            initiated_by,
        )
        await session.commit()
        event = _saml_event(idp)
    await publish_event("auth.saml_idp.updated", event, actor=actor)


# --- The platform's apply step on a shared Keycloak realm (P105-S44, ADR 0288) --
#
# On a realm shared by tenants this tenant can't create directory components or
# identity providers (realm-wide rights). The platform fetches what the tenant's
# admins configured and applies it with the master admin
# (scripts/platform/tenant-keycloak.py apply; fleet-management from P105-S45),
# then reports back. Both endpoints answer only on a tenant installation and only
# to the platform's key (DMS_FLEET_AGENT_API_KEY, as for license and
# configuration); public at the gateway like those.


def _require_platform(authorization: str | None, *, shared_realm: bool = True) -> None:
    """The platform's key. Identity endpoints exist only on the shared realm;
    share notices and brokering on every platform tenant (P105-S50)."""
    key = settings.fleet_agent_api_key
    tenant = settings.keycloak_tenant if shared_realm else tenant_id(settings)
    if not tenant or not key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    if not authorization or not hmac.compare_digest(authorization, f"Bearer {key}"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Plattform-Schlüssel fehlt"
        )


@app.get("/platform/broker")
async def platform_broker_identity(authorization: str | None = Header(default=None)) -> dict:
    """For the platform's brokering step (P105-S50): which tenant this is,
    its realm and its Keycloak's public address. A tenant with a Keycloak
    of its own only."""
    _require_platform(authorization, shared_realm=False)
    if not dedicated_tenant(settings):
        raise HTTPException(status_code=409, detail="Dieser Mandant nutzt den gemeinsamen Realm")
    return {
        "tenant": settings.platform_tenant,
        "realm": settings.keycloak_realm,
        "public_base_url": settings.keycloak_public_base_url or settings.keycloak_base_url,
    }


@app.post("/platform/broker")
async def apply_platform_broker(
    payload: PlatformBrokerIn,
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """This tenant's side of the brokering, applied by the platform
    (P105-S50): the identity provider `platform` in its own realm, the client
    `platform-broker` for the shared realm, and the guest marks in its own
    client's tokens. Answers with that client."""
    _require_platform(authorization, shared_realm=False)
    if not dedicated_tenant(settings):
        raise HTTPException(status_code=409, detail="Dieser Mandant nutzt den gemeinsamen Realm")
    try:
        answer = await asyncio.to_thread(
            dedicated.apply_broker,
            app.state.keycloak_admin,
            client_id=settings.keycloak_client_id,
            payload=payload.model_dump(),
        )
    except KeycloakError as exc:
        raise HTTPException(status_code=502, detail=f"Keycloak: {exc}") from exc
    await dedicated.record_broker(session, payload.display_name)
    await session.commit()
    await publish_event(
        "auth.platform_broker.applied",
        {"identity_provider": broker.PLATFORM_IDP_ALIAS, "platform_realm": payload.platform_realm},
        actor="platform",
    )
    return {**answer, "realm": settings.keycloak_realm}


@app.post("/platform/tenant-directory")
async def receive_tenant_directory(
    payload: TenantDirectoryIn,
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """The platform's tenants for a tenant with a Keycloak of its own, which
    can't read them from the shared realm (P105-S50)."""
    _require_platform(authorization, shared_realm=False)
    if not dedicated_tenant(settings):
        raise HTTPException(status_code=409, detail="Dieser Mandant nutzt den gemeinsamen Realm")
    stored = await dedicated.store_directory(session, [t.model_dump() for t in payload.tenants])
    await session.commit()
    return {"tenants": stored}


@app.get("/platform/identity")
async def platform_identity(
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """The tenant's directory and SAML providers as the platform applies them -
    the bind password decrypted (the platform holds Keycloak's master admin
    anyway, and Keycloak needs the password)."""
    _require_platform(authorization)
    config = await directory.get_config(session)
    password = directory.decrypt_password(config, settings.directory_credentials_key)
    rows = (await session.execute(select(SamlIdp).order_by(SamlIdp.alias))).scalars().all()
    await session.commit()
    return {
        "tenant": settings.keycloak_tenant,
        "realm": settings.keycloak_realm,
        "directory": {
            **{field: getattr(config, field) for field in directory.FIELDS},
            "bind_password": password,
            "component_id": config.component_id,
            "group_mapper_id": config.group_mapper_id,
            "platform_state": config.platform_state,
        },
        "saml": [
            {
                **{field: getattr(r, field) for field in saml.FIELDS},
                "alias": r.alias,
                "platform_state": r.platform_state,
            }
            for r in rows
        ],
    }


@app.post("/platform/identity/result", status_code=status.HTTP_204_NO_CONTENT)
async def platform_identity_result(
    payload: PlatformIdentityResult,
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> None:
    """What the platform's apply did, per item."""
    _require_platform(authorization)
    now = datetime.now(UTC)
    if payload.directory is not None:
        config = await directory.get_config(session)
        result = payload.directory
        if result.error:
            config.platform_state, config.platform_error = "failed", result.error
        else:
            config.platform_state, config.platform_error = "applied", None
            config.platform_applied_at = now
            config.component_id = result.component_id
            config.group_mapper_id = result.group_mapper_id
            if result.sync is not None:
                config.last_sync = result.sync
    for alias, result in payload.saml.items():
        idp = await session.get(SamlIdp, alias)
        if idp is None:
            continue
        if result.error:
            idp.platform_state, idp.platform_error = "failed", result.error
        elif result.removed:
            await session.delete(idp)
        else:
            idp.platform_state, idp.platform_error = "applied", None
            idp.platform_applied_at = now
            idp.idp_entity_id = result.idp_entity_id
            idp.sso_url = result.sso_url
            idp.imported_at = now
    await session.commit()


# --- Fine-grained user tracking (5.5, Post-Roadmap Phase 41 Session 3, ADR
# 0157) ---------------------------------------------------------------------


async def _require_user_tracking_permission(user: dict) -> None:
    """Toggling tracking for a principal REDUCES how much is captured
    about them going forward - comparatively low-risk, but still a
    deliberately separate capability from viewing already-collected data
    below (same asymmetric-risk split this project already uses for
    `admin.attribute_pseudonymization`/`admin.attribute_reveal`, Post-
    Roadmap Phase 41 Session 2, ADR 0156)."""
    await _require_permission(
        user, "admin.user_tracking", "Fehlende Domain-Admin-Rolle 'Nutzer-Tracking-Verwaltung'"
    )


async def _require_user_tracking_view_permission(user: dict) -> None:
    """Viewing collected session data (client IP, User-Agent, auth method)
    EXPOSES behavioral information about a specific principal - materially
    higher-risk than the toggle above, hence its own capability. Matches
    the concept's own wording (5.5): access to the tracking data itself is
    restricted to "nur wenige, explizit berechtigte Rollen"."""
    await _require_permission(
        user,
        "admin.user_tracking_view",
        "Fehlende Domain-Admin-Rolle 'Nutzer-Tracking einsehen'",
    )


@app.get("/user-tracking-config/{principal_id}", response_model=UserTrackingConfigOut)
async def get_user_tracking_config(
    principal_id: str,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserTrackingConfigOut:
    await _require_user_tracking_permission(user)
    config = await session.get(UserTrackingConfig, principal_id)
    if config is None:
        # No row yet = not tracked (default off) - synthesize the same
        # shape a real row would have, rather than a `404` for what is, in
        # this feature, a perfectly normal/expected state.
        return UserTrackingConfigOut(
            principal_id=principal_id, enabled=False, updated_by="", updated_at=datetime.now(UTC)
        )
    return config


@app.put("/user-tracking-config/{principal_id}", response_model=UserTrackingConfigActionResult)
async def put_user_tracking_config(
    principal_id: str,
    payload: UserTrackingConfigIn,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserTrackingConfigActionResult:
    """Since Post-Roadmap Phase 74 Session 2, optionally gated via the
    generic four-eyes mechanism (`auth.user_tracking_config.update`) -
    closes ADR 0157's own named, still-open gap ("no four-eyes on the
    toggle action... small fix if ever pursued, same pattern as ADR
    0171"). Response shape changes from a bare `UserTrackingConfigOut` to
    this wrapper regardless of whether approval is configured, same
    convention as `AdGroupRoleMappingActionResult`."""
    await _require_user_tracking_permission(user)
    request_id = await _maybe_defer_to_approval(
        action_type="auth.user_tracking_config.update",
        initiated_by=user.get("sub"),
        payload={"principal_id": principal_id, "enabled": payload.enabled},
    )
    if request_id is not None:
        return UserTrackingConfigActionResult(
            status="pending_approval", approval_request_id=request_id
        )
    # P85-S3 (ADR 0240): the actor is the verified token's subject;
    # (the body's former `updated_by` field was removed in P85-S5).
    updated_by = user.get("sub") or ""
    config = await tracking.set_tracking_enabled(
        session, principal_id, enabled=payload.enabled, updated_by=updated_by
    )
    await session.commit()
    await publish_event(
        "auth.user_tracking.config_changed",
        {"principal_id": principal_id, "enabled": payload.enabled},
        actor=updated_by,
    )
    return UserTrackingConfigActionResult(status="applied", config=config)


@app.get("/user-tracking-sessions", response_model=list[UserTrackingSessionOut])
async def list_user_tracking_sessions(
    principal_id: str | None = None,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[UserTrackingSessionOut]:
    await _require_user_tracking_view_permission(user)
    return await tracking.list_tracked_sessions(session, principal_id=principal_id)


@app.get("/user-tracking-retention-config", response_model=UserTrackingRetentionConfigOut)
async def get_user_tracking_retention_config(
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserTrackingRetentionConfigOut:
    await _require_user_tracking_permission(user)
    config = await tracking.get_or_create_retention_config(session)
    await session.commit()
    return config


@app.put("/user-tracking-retention-config", response_model=UserTrackingRetentionConfigOut)
async def put_user_tracking_retention_config(
    payload: UserTrackingRetentionConfigIn,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserTrackingRetentionConfigOut:
    await _require_user_tracking_permission(user)
    if payload.retention_days < 1:
        raise HTTPException(status_code=422, detail="retention_days muss mindestens 1 sein")
    config = await tracking.update_retention_config(session, retention_days=payload.retention_days)
    await session.commit()
    return config


@app.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(payload: LogoutRequest) -> None:
    """Actually ends the session on Keycloak's side (see
    `keycloak_client.end_session` docstring) - without this endpoint there
    was previously NO logout mechanism at all, "log out" only deleted
    local tokens. Best-effort from the frontend's perspective
    (`auth-context.tsx`'s `logout()` does not block the local logout on an
    error here)."""
    await keycloak_client.end_session(settings, payload.refresh_token)
