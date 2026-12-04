from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

ThemeName = Literal["light", "dark", "high-contrast", "auto"]
# UI display language (8, Phase 47 Session 1 - ADR 0007's "a second language
# is just an additional JSON file" put into practice for the first time).
LocaleName = Literal["de", "en"]


class LoginRequest(BaseModel):
    username: str
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenResponse(BaseModel):
    access_token: str
    # Empty for a Fachverfahren's client-credentials token (P105-S28): it asks
    # for a new token instead of refreshing.
    refresh_token: str = ""
    expires_in: int
    token_type: str


class LogoutRequest(BaseModel):
    refresh_token: str


class OidcAuthorizeOut(BaseModel):
    """SSO/automatic login (post-roadmap feature) - the client navigates to
    this URL itself, no server-side 307 redirect (consistent with this
    project's overall "service returns data, client navigates" style)."""

    authorization_url: str


class OidcCallbackRequest(BaseModel):
    code: str
    redirect_uri: str


class SsoConfigIn(BaseModel):
    enabled: bool = False


class SsoConfigOut(SsoConfigIn):
    model_config = {"from_attributes": True}

    updated_at: datetime


class UserTrackingConfigIn(BaseModel):
    """Toggle fine-grained session tracking for one principal (5.5, Post-
    Roadmap Phase 41 Session 3, ADR 0157) - `updated_by` mirrors
    `LegalHoldCreate.set_by`-style attribution fields elsewhere in this
    project (opaque, independent of the `X-DMS-Principal`-based
    `admin.user_tracking` permission check)."""

    enabled: bool


class UserTrackingConfigOut(BaseModel):
    principal_id: str
    enabled: bool
    updated_by: str
    updated_at: datetime

    model_config = {"from_attributes": True}


class UserTrackingConfigActionResult(BaseModel):
    """Response envelope for `PUT /user-tracking-config/{principal_id}`
    since Post-Roadmap Phase 74 Session 2 (ADR 0157's own named, still-open
    gap: "no four-eyes on the toggle action... small fix if ever pursued,
    same pattern as ADR 0171") - same "always wrapped, regardless of
    whether approval is configured" convention as
    `AdGroupRoleMappingActionResult`."""

    status: Literal["applied", "pending_approval"]
    config: UserTrackingConfigOut | None = None
    approval_request_id: str | None = None


class UserTrackingSessionOut(BaseModel):
    id: str
    principal_id: str
    username: str
    event_type: str
    auth_method: str
    client_ip: str | None
    user_agent: str | None
    occurred_at: datetime

    model_config = {"from_attributes": True}


class UserTrackingRetentionConfigIn(BaseModel):
    retention_days: int


class UserTrackingRetentionConfigOut(UserTrackingRetentionConfigIn):
    updated_at: datetime

    model_config = {"from_attributes": True}


class UserCreate(BaseModel):
    username: str
    email: str
    password: str
    first_name: str
    last_name: str


class UserJoin(BaseModel):
    """P105-S47: a person of another tenant on the shared realm, identified
    by both their username and their email."""

    username: str = Field(min_length=1, max_length=255)
    email: str = Field(min_length=3, max_length=255)


class ShareCreate(BaseModel):
    """P105-S48/S49: share a folder or case with a person or a group of
    another tenant, at most „Bearbeiten". A person by username and email
    (like admitting), a group by its name in the chosen tenant."""

    tenant: str | None = Field(default=None, max_length=64)
    username: str | None = Field(default=None, min_length=1, max_length=255)
    email: str | None = Field(default=None, min_length=3, max_length=255)
    group: str | None = Field(default=None, min_length=1, max_length=200)
    resource_id: str = Field(min_length=1, max_length=128)
    resource_type: Literal["folder", "case"]
    role: Literal["Lesen", "Bearbeiten"] = "Lesen"
    label: str | None = Field(default=None, max_length=256)

    @model_validator(mode="after")
    def _person_or_group(self) -> "ShareCreate":
        if self.group:
            if self.username or self.email:
                raise ValueError("Entweder eine Person oder eine Gruppe")
            if not self.tenant:
                raise ValueError("Eine Gruppe braucht den Mandanten")
        elif not (self.username and self.email):
            raise ValueError("Benutzername und E-Mail der Person, oder eine Gruppe")
        return self


class ShareOut(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    guest_sub: str | None
    guest_username: str | None
    guest_email: str | None
    guest_group: str | None = None
    home_tenants: str
    resource_id: str
    resource_type: str
    label: str | None
    role: str
    state: str
    created_by: str
    created_at: datetime
    revoked_by: str | None
    revoked_at: datetime | None
    notice_created_at: datetime | None = None
    notice_revoked_at: datetime | None = None


class GuestShareOut(BaseModel):
    """What a guest sees of a share with them (P105-S49)."""

    model_config = {"from_attributes": True}

    id: int
    resource_id: str
    resource_type: str
    label: str | None
    role: str
    guest_group: str | None = None
    created_at: datetime


class ReceivedShareOut(BaseModel):
    """„Geteilt aus Mandant X" at the home tenant (P105-S49)."""

    id: int
    from_tenant: str
    from_tenant_name: str
    resource_id: str
    resource_type: str
    label: str | None
    role: str
    via_group: str | None
    shared_at: datetime
    url: str | None


class ShareNotice(BaseModel):
    share_id: int
    kind: Literal["created", "revoked"]
    home_tenants: list[str]
    guest_sub: str | None = None
    guest_username: str | None = None
    guest_home_username: str | None = None
    guest_group: str | None = None
    resource_id: str
    resource_type: str
    label: str | None = None
    role: str
    shared_at: str | None = None
    revoked_at: str | None = None


class ShareNoticeInbox(BaseModel):
    from_tenant: str = Field(min_length=1, max_length=64)
    notices: list[ShareNotice] = Field(max_length=500)


class ShareNoticeKey(BaseModel):
    share_id: int
    kind: Literal["created", "revoked"]


class ShareNoticeAck(BaseModel):
    items: list[ShareNoticeKey] = Field(max_length=500)


class PlatformBrokerIn(BaseModel):
    """P105-S50: the platform's brokering step for a tenant with a Keycloak
    of its own - the shared realm's addresses and its client for this realm."""

    platform_realm: str = Field(min_length=1, max_length=64)
    platform_public_url: str = Field(min_length=1, max_length=512)
    platform_internal_url: str = Field(min_length=1, max_length=512)
    client_id: str = Field(min_length=1, max_length=128)
    client_secret: str = Field(min_length=1, max_length=256)
    redirect_uri: str = Field(min_length=1, max_length=1024)
    display_name: str = Field(default="Plattform-Konto", max_length=128)


class PlatformTenantIn(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    display_name: str = Field(default="", max_length=256)
    user_ui_url: str | None = Field(default=None, max_length=512)
    admin_ui_url: str | None = Field(default=None, max_length=512)
    keycloak: str = Field(default="shared", max_length=16)
    suspended: bool = False


class TenantDirectoryIn(BaseModel):
    tenants: list[PlatformTenantIn] = Field(max_length=1000)


class TenantEntry(BaseModel):
    id: str
    display_name: str
    user_ui_url: str | None = None
    admin_ui_url: str | None = None
    current: bool = False


class PasswordReset(BaseModel):
    """P98-S3: a new password for another account. Temporary by default -
    the user must choose their own at the next login."""

    password: str = Field(min_length=8, max_length=256)
    temporary: bool = True


class UserOut(BaseModel):
    id: str
    username: str
    email: str | None
    enabled: bool
    first_name: str | None
    last_name: str | None


class UserLookupOut(BaseModel):
    """Minimal response for `GET /users/lookup` (2.5, P14-S6) - deliberately
    only `id`/`username`, see `admin_users.find_user_by_username`."""

    id: str
    username: str


class DirectoryEntryOut(BaseModel):
    """Directory entry (2.5/4.4, P15-S4) - deliberately without `enabled`
    (an account's enabled status is an administrative matter, not
    information needed for merely finding a person), otherwise identical
    field set to `UserOut`."""

    id: str
    username: str
    email: str | None
    first_name: str | None
    last_name: str | None


class FederatedDirectoryEntryOut(DirectoryEntryOut):
    """Like `DirectoryEntryOut`, extended with the originating installation
    (2.5, "cross-installation contact directory search") - necessary since
    two installations maintain independent user populations with
    potentially colliding `id`s/names."""

    installation_id: str
    installation_display_name: str


class DirectorySearchRequest(BaseModel):
    """Payload of an incoming, signed directory search request from a peer
    installation (`POST /users/directory/federated-search-inbound`)."""

    query: str


class DirectoryFederationStatusOut(BaseModel):
    enabled: bool
    peer_installation_count: int


class ThemePreference(BaseModel):
    theme: ThemeName = "auto"
    locale: LocaleName = "de"


class PreferencesUpdate(BaseModel):
    """Request body for `PUT /me/preferences` (Phase 47 Session 1) - both
    fields are optional and default to `None`, NOT to `ThemePreference`'s
    own defaults: an existing caller that only ever sent `{"theme": ...}`
    (every app before this session) must not accidentally reset the other,
    unrelated preference back to its default on every unrelated update.
    Only a field actually present in the request is written."""

    theme: ThemeName | None = None
    locale: LocaleName | None = None


class RealmRoleOut(BaseModel):
    name: str


class RealmRolesRequest(BaseModel):
    """Configuration packages (14.1, P17-S1) can bring new Keycloak realm
    roles (e.g. `dms-poststelle`, 2.5), for which there was previously no
    import path - see `bootstrap._ensure_dms_admin_role` for the same
    primitive, generalized here to arbitrary names supplied by the
    package."""

    names: list[str]


class RealmRoleAssignmentIn(BaseModel):
    """Body for `POST /realm-roles/{role_name}/assignments` (Phase 78
    Session 3) - the missing counterpart to `RealmRolesRequest` above
    (create-only): assigning an already-existing realm role to a specific
    user previously had no path but the Keycloak Admin Console."""

    username: str


class AdGroupRoleMappingIn(BaseModel):
    """Payload for `POST /ad-group-mappings` (4.4, P24-S2) - deliberately
    only simple 1:1 mapping, see `models.AdGroupRoleMapping` docstring."""

    ad_group_name: str
    role_name: str


class AdGroupRoleMappingOut(AdGroupRoleMappingIn):
    model_config = {"from_attributes": True}

    id: int
    created_at: datetime
    created_by: str | None = None


class AdGroupRoleMappingActionResult(BaseModel):
    """Response envelope for `POST /ad-group-mappings` since Post-Roadmap
    Phase 39 Session 3 (ADR 0153, four-eyes retrofit) - same "always
    wrapped, regardless of whether approval is configured" convention as
    `permission_service.schemas.RoleActionResult`."""

    status: Literal["created", "pending_approval"]
    mapping: AdGroupRoleMappingOut | None = None
    approval_request_id: str | None = None


class AdGroupMappingApprovalStatus(BaseModel):
    """Shared response envelope for the delete endpoints of both mapping
    kinds (simple/composite) since Post-Roadmap Phase 39 Session 3 (ADR
    0153) - no resource-specific payload needed on a delete beyond the
    approval outcome itself, unlike the create envelopes above/below."""

    status: Literal["deleted", "pending_approval"]
    approval_request_id: str | None = None


class AdGroupCompositeRuleIn(BaseModel):
    """Payload for `POST /ad-group-composite-rules` (4.4, Post-Roadmap
    Phase 39 Session 3, ADR 0153) - AND-composite counterpart of
    `AdGroupRoleMappingIn`, see `models.AdGroupRoleCompositeRule`."""

    role_name: str
    ad_group_names: list[str]


class AdGroupCompositeRuleOut(BaseModel):
    id: int
    role_name: str
    ad_group_names: list[str]
    created_at: datetime
    created_by: str | None = None


class AdGroupCompositeRuleActionResult(BaseModel):
    status: Literal["created", "pending_approval"]
    rule: AdGroupCompositeRuleOut | None = None
    approval_request_id: str | None = None


class AdGroupMappingDefaultRoleIn(BaseModel):
    """Payload for `PUT /ad-group-mappings/default-role` (4.4, Post-Roadmap
    Phase 39 Session 3, ADR 0153) - `None`/omitted resets to "no default"
    (the previous hardcoded behavior)."""

    default_role_name: str | None = None


class AdGroupMappingDefaultRoleOut(BaseModel):
    model_config = {"from_attributes": True}

    default_role_name: str | None
    updated_at: datetime
    updated_by: str | None = None


class AdGroupMappingDefaultRoleActionResult(BaseModel):
    """Response envelope for `PUT /ad-group-mappings/default-role` since
    Phase 53 Session 1 (ADR 0171) - ADR 0153 deliberately left this single
    scalar setting without four-eyes ("gating it would be scope beyond what
    was asked"); this session reverses that scope boundary on explicit
    request. Same "always wrapped, regardless of whether approval is
    configured" convention as `AdGroupRoleMappingActionResult`/
    `AdGroupCompositeRuleActionResult` above - `GET` stays a plain
    `AdGroupMappingDefaultRoleOut`, unchanged."""

    status: Literal["set", "pending_approval"]
    config: AdGroupMappingDefaultRoleOut | None = None
    approval_request_id: str | None = None


class AdGroupMappingConfigBundle(BaseModel):
    """`GET`/`POST /ad-group-mapping-config` (4.4/7.3, Post-Roadmap Phase
    39 Session 3, ADR 0153) - the config-service export/import shape for
    ALL of this session's AD-group-mapping state in one bundle (simple
    mappings, composite rules, the default role), service-to-service-
    gated (`X-DMS-Principal`/`_require_service_user_management`) like
    `POST /realm-roles`, not the bearer-token admin CRUD endpoints above -
    see ADR 0153 "Rationale" for why. Import is idempotent (skips an
    exact existing mapping/rule instead of erroring, unconditionally
    overwrites `default_role_name`) and does NOT go through the four-eyes
    checks of the admin CRUD endpoints, the same pre-existing precedent as
    `POST /realm-roles`."""

    mappings: list[AdGroupRoleMappingIn] = []
    composite_rules: list[AdGroupCompositeRuleIn] = []
    default_role_name: str | None = None


class SuperuserStatus(BaseModel):
    active: bool
    expires_at: str | None = None
    # Since P6-S6 (4.8): permission-service must be able to check whether a
    # `POST /maintenance-mode/lift` caller is actually the active superuser.
    principal_id: str | None = None


# --- The AD/LDAP directory (P105-S8, ADR 0284) ------------------------------


class DirectoryConfigIn(BaseModel):
    """`bind_password` is write-only: `None` keeps the stored one. Sync
    intervals in seconds; 0 switches Keycloak's periodic sync off."""

    enabled: bool = False
    connection_url: str | None = Field(default=None, max_length=1024)
    vendor: Literal["ad", "other"] = "ad"
    start_tls: bool = False
    allow_insecure: bool = False
    bind_dn: str | None = Field(default=None, max_length=1024)
    bind_password: str | None = Field(default=None, max_length=1024)
    users_dn: str | None = Field(default=None, max_length=1024)
    user_filter: str | None = Field(default=None, max_length=1024)
    username_attribute: str = Field(default="sAMAccountName", min_length=1, max_length=64)
    groups_enabled: bool = True
    groups_dn: str | None = Field(default=None, max_length=1024)
    group_filter: str | None = Field(default=None, max_length=1024)
    # P105-S9: mirror the directory groups into permission-service.
    groups_mirror: bool = False
    groups_allow: list[str] = Field(default_factory=list, max_length=500)
    # P105-S11: Kerberos/SPNEGO through the directory.
    kerberos_enabled: bool = False
    kerberos_realm: str | None = Field(default=None, max_length=256)
    kerberos_server_principal: str | None = Field(default=None, max_length=512)
    kerberos_keytab: str | None = Field(default=None, max_length=1024)
    full_sync_seconds: int = Field(default=86400, ge=0)
    changed_sync_seconds: int = Field(default=300, ge=0)


class DirectoryConfigOut(BaseModel):
    model_config = {"from_attributes": True}

    enabled: bool
    connection_url: str | None
    vendor: str
    start_tls: bool
    allow_insecure: bool
    bind_dn: str | None
    has_bind_password: bool
    users_dn: str | None
    user_filter: str | None
    username_attribute: str
    groups_enabled: bool
    groups_dn: str | None
    group_filter: str | None
    groups_mirror: bool
    groups_allow: list[str]
    kerberos_enabled: bool
    kerberos_realm: str | None
    kerberos_server_principal: str | None
    kerberos_keytab: str | None
    full_sync_seconds: int
    changed_sync_seconds: int
    configured: bool
    updated_at: datetime | None
    updated_by: str | None
    # P105-S44: the platform's apply step on a shared Keycloak realm.
    platform_state: str | None = None
    platform_error: str | None = None


class DirectoryConfigActionResult(BaseModel):
    status: Literal["applied", "pending_approval", "pending_platform"]
    config: DirectoryConfigOut | None = None
    approval_request_id: str | None = None


class DirectoryTestIn(BaseModel):
    """Optional: the form's unsaved values to test before saving."""

    config: DirectoryConfigIn | None = None


class DirectoryLockedUser(BaseModel):
    id: str
    username: str
    reason: str | None
    since: str


class DirectoryStatusOut(BaseModel):
    enabled: bool
    configured: bool
    last_sync: dict | None
    last_reconcile: dict | None
    last_mirror: dict | None = None
    last_error: str | None
    # P105-S44: the platform's apply step on a shared Keycloak realm.
    platform_state: str | None = None
    platform_error: str | None = None
    platform_applied_at: str | None = None
    users: int
    locked: int
    locked_users: list[DirectoryLockedUser]


class DirectorySyncOut(BaseModel):
    sync: dict
    reconcile: dict | None
    mirror: dict | None = None


# --- SAML 2.0 identity providers (P105-S10, ADR 0284 Decision 4) -----------


class SamlIdpIn(BaseModel):
    """The IdP's metadata as a URL Keycloak reads, or the XML itself."""

    display_name: str = Field(min_length=1, max_length=128)
    enabled: bool = True
    hide_on_login: bool = False
    metadata_url: str | None = Field(default=None, max_length=1024)
    metadata_xml: str | None = Field(default=None, max_length=1_000_000)
    name_id_format: Literal["unspecified", "email", "persistent", "transient"] = "unspecified"
    principal_attribute: str | None = Field(default=None, max_length=256)
    email_attribute: str = Field(default="email", max_length=256)
    first_name_attribute: str = Field(default="givenName", max_length=256)
    last_name_attribute: str = Field(default="surname", max_length=256)
    groups_attribute: str = Field(default="groups", min_length=1, max_length=256)
    groups: list[str] = Field(default_factory=list, max_length=500)
    want_assertions_signed: bool = True
    link_existing: bool = True


class SamlSpInfo(BaseModel):
    entity_id: str
    acs_url: str
    metadata_url: str


class SamlIdpOut(BaseModel):
    alias: str
    display_name: str
    enabled: bool
    hide_on_login: bool
    metadata_url: str | None
    has_metadata_xml: bool
    name_id_format: str
    principal_attribute: str | None
    email_attribute: str
    first_name_attribute: str
    last_name_attribute: str
    groups_attribute: str
    groups: list[str]
    want_assertions_signed: bool
    link_existing: bool
    idp_entity_id: str | None
    sso_url: str | None
    imported_at: datetime | None
    updated_at: datetime | None
    updated_by: str | None
    sp: SamlSpInfo
    # P105-S44: the platform's apply step on a shared Keycloak realm.
    platform_state: str | None = None
    platform_error: str | None = None


class SamlIdpActionResult(BaseModel):
    status: Literal["applied", "pending_approval", "pending_platform"]
    idp: SamlIdpOut | None = None
    approval_request_id: str | None = None


class SamlIdpPublic(BaseModel):
    alias: str
    display_name: str


# --- Fachverfahren-Anbindungen (P105-S28, ADR 0287 Decision 1) ---------------


class IntegrationClientOut(BaseModel):
    client_id: str
    name: str
    description: str
    enabled: bool
    auth_method: Literal["client_secret", "private_key_jwt"]
    rate_limit: int
    # The service account's id: the principal roles are assigned to.
    principal_id: str | None
    # The base64 DER body of the certificate for `private_key_jwt` (public).
    certificate: str | None = None
    created_at: str | None
    last_used_at: datetime | None


class IntegrationClientCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=500)
    rate_limit: int = Field(default=1200, ge=10, le=100_000)
    # A PEM certificate for `private_key_jwt`; without it the client gets a secret.
    certificate: str | None = Field(default=None, max_length=20_000)
    # Optional explicit id (`fv-…`), e.g. from a configuration import.
    client_id: str | None = Field(default=None, pattern=r"^fv-[a-z0-9][a-z0-9-]{0,40}$")


class IntegrationClientUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    enabled: bool | None = None
    rate_limit: int | None = Field(default=None, ge=10, le=100_000)
    certificate: str | None = Field(default=None, max_length=20_000)


class IntegrationClientCreated(BaseModel):
    client: IntegrationClientOut
    # Shown once; OG Doc doesn't keep it. None for certificate authentication.
    client_secret: str | None
    # Where the Fachverfahren asks for its tokens (client-credentials grant).
    token_endpoint: str


class IntegrationClientSecret(BaseModel):
    client_id: str
    client_secret: str
    token_endpoint: str


class IntegrationClientExport(BaseModel):
    """One client in a configuration export: never a secret."""

    client_id: str = Field(pattern=r"^fv-[a-z0-9][a-z0-9-]{0,40}$")
    name: str
    description: str = ""
    enabled: bool = True
    rate_limit: int = 1200
    auth_method: Literal["client_secret", "private_key_jwt"] = "client_secret"
    certificate: str | None = None


class IntegrationClientImportResult(BaseModel):
    created: int
    updated: int
    errors: list[str]


# --- The platform's apply step on a shared Keycloak realm (P105-S44) --------


class PlatformDirectoryResult(BaseModel):
    error: str | None = None
    component_id: str | None = None
    group_mapper_id: str | None = None
    sync: dict | None = None


class PlatformSamlResult(BaseModel):
    error: str | None = None
    idp_entity_id: str | None = None
    sso_url: str | None = None
    removed: bool = False


class PlatformIdentityResult(BaseModel):
    directory: PlatformDirectoryResult | None = None
    saml: dict[str, PlatformSamlResult] = {}
