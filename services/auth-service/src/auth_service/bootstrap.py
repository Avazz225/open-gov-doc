from dms_tenant_identity.flows import (  # noqa: F401 - moved there in P105-S45
    _KERBEROS_FLOW_ALIAS,
    ensure_spnego_browser_flow,
    reset_browser_flow,
)
from dms_tenant_identity.tenant import (  # noqa: F401 - moved there in P105-S45
    TENANT_ADMIN_ROLES,
    ensure_tenant_admin_account,
    tenant_admin_client_id,
    tenant_client_payload,
)
from keycloak import KeycloakAdmin

from auth_service import integration_clients, tenancy
from auth_service.settings import Settings


def _declare_profile_attribute(admin: KeycloakAdmin, *, name: str, display_name: str) -> None:
    """Shared declaration helper (P6-S5, extracted from the previous
    theme-specific function) - Keycloak's Declarative User Profile (the
    default since Keycloak 25) silently drops any undeclared attribute on
    `update_user`, no error, simply no effect."""
    profile = admin.get_realm_users_profile()
    if any(attribute["name"] == name for attribute in profile["attributes"]):
        return
    profile["attributes"].append(
        {
            "name": name,
            "displayName": display_name,
            "multivalued": False,
            "permissions": {"view": ["admin", "user"], "edit": ["admin", "user"]},
        }
    )
    admin.update_realm_users_profile(profile)


def _ensure_theme_attribute(admin: KeycloakAdmin) -> None:
    """Theme preference (8, P4-S6). Without this declaration,
    `admin_users.set_theme_preference` would silently have no effect."""
    _declare_profile_attribute(admin, name="dms_theme", display_name="DMS Theme-Präferenz")


def _ensure_locale_attribute(admin: KeycloakAdmin) -> None:
    """UI display language (8, Phase 47 Session 1) - same declaration
    requirement as `_ensure_theme_attribute` above (Keycloak 25+ silently
    drops undeclared attributes, see ADR 0009)."""
    _declare_profile_attribute(admin, name="dms_locale", display_name="DMS Sprach-Präferenz")


def _ensure_login_language(admin: KeycloakAdmin, realm: str) -> None:
    """Keycloak's own pages (the SSO login form, P105-S25, ADR 0286): German
    by default with English selectable, and the realm's display name „OG Doc"
    as the page title. Without internationalization the pages are English and
    carry no `lang` attribute (WCAG 3.1.1, found with axe). Only fills in what
    is unset, so an operator's own language or display name stays."""
    current = admin.get_realm(realm)
    payload: dict = {}
    if not current.get("internationalizationEnabled"):
        payload |= {
            "internationalizationEnabled": True,
            "supportedLocales": ["de", "en"],
            "defaultLocale": "de",
        }
    if not current.get("displayName"):
        payload["displayName"] = "OG Doc"
    if payload:
        admin.update_realm(realm, payload=payload)


def _ensure_dms_admin_role(admin: KeycloakAdmin) -> None:
    """Realm role for the first real role check in the entire system
    (P5e-S2, privileged reference number change in the Document Service) -
    created idempotently like the theme attribute above, `skip_exists=True`
    makes repetition harmless. Assignment to concrete users happens (for now)
    outside this service via the Keycloak Admin Console - a dedicated role
    management API/UI does not exist yet, see PROGRESS.md."""
    admin.create_realm_role(payload={"name": "dms-admin"}, skip_exists=True)


DOMAIN_ADMIN_USERS_USERNAME = "users-admin"
DOMAIN_ADMIN_CONFIG_USERNAME = "config-admin"
DOMAIN_ADMIN_NOTIFICATION_USERNAME = "notification-admin"
DOMAIN_ADMIN_REORGANISATION_USERNAME = "reorg-admin"

# Technical accounts per domain for which a real interactive admin-ui flow
# already exists (`(username, native permission-service role)`) -
# `users-admin`/"user/permission management" since P6-S5, `config-admin`/
# "object type/workflow configuration" since P6-S6 (workflow definitions/
# script task upload), `notification-admin`/"notification configuration"
# since Phase 79 Session 3 (email-template CRUD, `admin-ui`'s
# `/email-templates/` page - found missing while fixing that page's own
# stale-looking Playwright spec, which was actually failing because
# `users-admin` genuinely lacks `admin.notification_config`, not because of
# drifted UI text). The many other domains seeded in
# `permission_service.repository.DOMAIN_ADMIN_ROLES` deliberately don't get
# an account yet - only added here once a real flow needs one to log in
# interactively as, same precedent as the first two. Since P18-S3 these
# accounts live as `TechnicalAccount` in this service's own DB instead of in
# Keycloak (see `domain_admins.py`) - hence no last-name field anymore,
# that was a pure Keycloak profile requirement.
DOMAIN_ADMIN_ACCOUNTS: list[tuple[str, str]] = [
    (DOMAIN_ADMIN_USERS_USERNAME, "domain-admin-users"),
    (DOMAIN_ADMIN_CONFIG_USERNAME, "domain-admin-config"),
    (DOMAIN_ADMIN_NOTIFICATION_USERNAME, "domain-admin-notification"),
    # P105-S61 (ADR 0289 Decision 7): the reorganisation page in admin-ui.
    (DOMAIN_ADMIN_REORGANISATION_USERNAME, "domain-admin-reorganisation"),
]


_KERBEROS_COMPONENT_NAME = "dms-kerberos"


def _ensure_client_updated(admin: KeycloakAdmin, settings: Settings) -> None:
    """SSO/automatic login (post-roadmap feature) - fixes the `skip_exists`
    gap documented above for the SSO-relevant client fields: runs on EVERY
    startup (not just initial setup), enables the authorization code flow
    (`standardFlowEnabled`) and registers the redirect URIs of the allowed
    frontends. Runs INDEPENDENTLY of Kerberos - this is exactly the part
    that enables the redirect-to-Keycloak's-own-form fallback, even without
    Kerberos configured."""
    client_uuid = admin.get_client_id(settings.keycloak_client_id)
    if client_uuid is None:
        return
    redirect_uris = [
        f"{origin}/login/callback/" for origin in settings.sso_redirect_uri_allowed_origins
    ]
    admin.update_client(
        client_uuid, payload={"standardFlowEnabled": True, "redirectUris": redirect_uris}
    )


def _ensure_groups_mapper(admin: KeycloakAdmin, settings: Settings) -> None:
    """AD group -> internal role mapping (4.4, P24-S2): Keycloak does NOT
    automatically include group memberships in the access token (unlike
    roles via `realm_access.roles`) - the client needs an explicit
    `oidc-group-membership-mapper` for that. Without this claim,
    `ad_group_mapping.resolve_roles_for_groups` (see `main.py`'s `/me`)
    would always be a no-op, since `user.get("groups")` would always stay
    empty.

    Runs like `_ensure_client_updated` on EVERY startup (not just initial
    setup) - `create_client(..., skip_exists=True)` above would otherwise
    never add this mapper to an already-existing client (any installation
    predating this session), see `ensure_realm_and_client`'s "known
    limitation" docstring. `full.path=false` yields only the bare group
    name (e.g. `sales`), not a Keycloak-internal path (`/sales`) -
    consistent with this session's deliberately simple 1:1 name mapping
    (no hierarchical group matching)."""
    client_uuid = admin.get_client_id(settings.keycloak_client_id)
    if client_uuid is None:
        return
    existing_mappers = admin.get_mappers_from_client(client_uuid)
    if any(mapper.get("name") == "groups" for mapper in existing_mappers):
        return
    admin.add_mapper_to_client(
        client_uuid,
        payload={
            "name": "groups",
            "protocol": "openid-connect",
            "protocolMapper": "oidc-group-membership-mapper",
            "consentRequired": False,
            "config": {
                "full.path": "false",
                "id.token.claim": "false",
                "access.token.claim": "true",
                "userinfo.token.claim": "false",
                "claim.name": "groups",
            },
        },
    )


def standalone_kerberos_configured(settings: Settings) -> bool:
    """The Kerberos user federation of ADR 0062 (no directory) is set up."""
    return bool(
        settings.kerberos_enabled
        and settings.kerberos_realm
        and settings.kerberos_server_principal
        and settings.kerberos_keytab_path
    )


def _ensure_kerberos(admin: KeycloakAdmin, settings: Settings) -> None:
    """Kerberos/SPNEGO realm configuration (post-roadmap feature, SSO) - runs
    ONLY if all three Kerberos settings are set (if one is missing, SSO
    stays limited to the plain OIDC redirect-to-Keycloak's-form fallback,
    see `_ensure_client_updated` - no KDC/keytab requirement for a
    fresh/sandbox-like installation). Keycloak's built-in `browser` flow
    already ships with an `auth-spnego` execution (just disabled by
    default) - `copy_authentication_flow` duplicates the entire flow
    including this disabled execution (identical to the Keycloak Admin
    Console's "Duplicate"), here it is merely enabled instead of newly
    created (`create_authentication_flow_execution` would otherwise have
    produced a second, duplicate Kerberos stage)."""
    if not standalone_kerberos_configured(settings):
        return

    ensure_spnego_browser_flow(admin, settings.keycloak_realm)

    # A realm-wide component's `parentId` is the realm's id. For a realm
    # created through the Admin API that is a generated UUID, not its name;
    # a component parented by name hangs on no realm (Keycloak answers
    # „realm is null" when it is used). Found and fixed in P105-S8.
    realm_id = admin.get_realm(settings.keycloak_realm)["id"]
    existing_components = admin.get_components(
        query={"parent": realm_id, "type": "org.keycloak.storage.UserStorageProvider"}
    )
    if not any(c.get("name") == _KERBEROS_COMPONENT_NAME for c in existing_components):
        admin.create_component(
            {
                "name": _KERBEROS_COMPONENT_NAME,
                "providerId": "kerberos",
                "providerType": "org.keycloak.storage.UserStorageProvider",
                "parentId": realm_id,
                # Keycloak's component config is `Map<String, List<String>>` -
                # every value MUST be a single-element list, not a bare
                # string.
                "config": {
                    "kerberosRealm": [settings.kerberos_realm],
                    "serverPrincipal": [settings.kerberos_server_principal],
                    "keyTab": [settings.kerberos_keytab_path],
                    "debug": ["false"],
                    "allowPasswordAuthentication": ["false"],
                    "editMode": ["UNSYNCED"],
                    "updateProfileFirstLogin": ["false"],
                    "useKerberosForPasswordAuthentication": ["false"],
                    "cachePolicy": ["DEFAULT"],
                },
            }
        )


def ensure_realm_and_client(settings: Settings) -> None:
    """Idempotent initial setup (analogous to the `CREATE SCHEMA IF NOT EXISTS`
    pattern of the other services): creates the realm and OIDC client if they
    don't already exist. Runs on every startup - ``skip_exists=True`` makes
    repetition harmless.

    Known limitation: if the client payload (e.g. the audience mapper below)
    is changed later, an already-existing client does not pick that up
    automatically - `skip_exists` skips creation entirely. Not critical for
    the dev/test environment (the realm is manually recreated when needed).
    """
    admin = KeycloakAdmin(
        server_url=settings.keycloak_base_url,
        username=settings.keycloak_admin_username,
        password=settings.keycloak_admin_password,
        realm_name="master",
        user_realm_name="master",
    )
    admin.create_realm(
        payload={"realm": settings.keycloak_realm, "enabled": True}, skip_exists=True
    )
    admin.change_current_realm(settings.keycloak_realm)
    admin.create_client(
        payload={
            "clientId": settings.keycloak_client_id,
            "secret": settings.keycloak_client_secret,
            "publicClient": False,
            "directAccessGrantsEnabled": True,
            "standardFlowEnabled": False,
            "serviceAccountsEnabled": False,
            "enabled": True,
            # Without an audience mapper, the access token only carries
            # "account" as aud (Keycloak default) - but TokenValidator checks
            # specifically against this service's own client name (4.4).
            "protocolMappers": [
                {
                    "name": "audience-mapper",
                    "protocol": "openid-connect",
                    "protocolMapper": "oidc-audience-mapper",
                    "consentRequired": False,
                    "config": {
                        "included.client.audience": settings.keycloak_client_id,
                        "id.token.claim": "false",
                        "access.token.claim": "true",
                    },
                }
            ],
        },
        skip_exists=True,
    )
    _ensure_theme_attribute(admin)
    _ensure_locale_attribute(admin)
    _ensure_dms_admin_role(admin)
    _ensure_login_language(admin, settings.keycloak_realm)
    integration_clients.ensure_client_login_events(admin, settings.keycloak_realm)
    _ensure_client_updated(admin, settings)
    _ensure_groups_mapper(admin, settings)
    _ensure_kerberos(admin, settings)


# --- A realm shared by several tenants (P105-S43, ADR 0288 Decision 3) -------
#
# The platform sets up the realm and each tenant's client and admin account
# with the master realm's admin (scripts/platform/tenant-keycloak.py); the
# tenant's auth-service then only runs `ensure_tenant_client` with its own,
# narrower service account, never the master admin.


def ensure_shared_realm(admin: KeycloakAdmin, realm: str) -> None:
    """Realm-wide parts, once per platform (master admin): the realm, the
    declared attributes - `og_tenant` only editable by admins - the login
    language and the client-login events."""
    admin.create_realm(payload={"realm": realm, "enabled": True}, skip_exists=True)
    admin.change_current_realm(realm)
    _ensure_theme_attribute(admin)
    _ensure_locale_attribute(admin)
    profile = admin.get_realm_users_profile()
    if not any(
        attribute["name"] == tenancy.TENANT_ATTRIBUTE for attribute in profile["attributes"]
    ):
        profile["attributes"].append(
            {
                "name": tenancy.TENANT_ATTRIBUTE,
                "displayName": "OG Doc Mandanten",
                "multivalued": True,
                "permissions": {"view": ["admin"], "edit": ["admin"]},
            }
        )
        admin.update_realm_users_profile(profile)
    _ensure_login_language(admin, realm)
    integration_clients.ensure_client_login_events(admin, realm)


def ensure_tenant_client(admin: tenancy.TenantKeycloakAdmin, settings: Settings) -> None:
    """The tenant's own client, run by its auth-service on every start with
    its service account: the client itself (if the platform hasn't created
    it), the tenant claim, SSO redirect URIs, the groups claim and the
    `dms-admin` role - as a client role of this client."""
    admin.create_client(
        payload=tenant_client_payload(settings.keycloak_client_id, settings.keycloak_client_secret),
        skip_exists=True,
    )
    client_uuid = admin.get_client_id(settings.keycloak_client_id)
    if not any(
        mapper.get("name") == tenancy.TENANT_CLAIM
        for mapper in admin.get_mappers_from_client(client_uuid)
    ):
        admin.add_mapper_to_client(client_uuid, payload=tenancy.user_attribute_mapper())
    _ensure_client_updated(admin, settings)
    _ensure_groups_mapper(admin, settings)
    # The tenant's groups live below `/<tenant>`, so its token carries full
    # paths and auth-service keeps only its own (P105-S44).
    for mapper in admin.get_mappers_from_client(client_uuid):
        if mapper.get("name") == "groups" and mapper["config"].get("full.path") != "true":
            mapper["config"]["full.path"] = "true"
            admin.update_client_mapper(client_uuid, mapper["id"], mapper)
    admin.tenant_root_id()
    _ensure_dms_admin_role(admin)
