import uuid
from datetime import datetime

from dms_db_base import make_declarative_base
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("auth")


class FederationIdentity(Base):
    """Own federation identity for the optional federated contact directory
    search (2.5/7.4, P15-S4) - this service's first own Postgres schema
    ever (previously stateless, see README/docs/services/
    auth-service.md), deliberately justified by exactly one singleton row
    (``id=1``, same pattern as `workflow_service.FederationIdentity`).

    Registers as its OWN entry in the same address book, independent of
    `workflow-service`'s Federation Hub participation (fresh `uuid4()`
    instead of a shared `installation_id`, same generation pattern as
    there) - the Hub only knows "installation" as a generic address book
    entry that can be registered independently by any service, no
    hardwired 1:1 mapping to a specific installation. Two entries (one for
    workflow federation, one for contact directory search) per physical
    installation is a deliberate, documented simplification compared to a
    single, cross-service shared identity - see ADR 0054 "Consequences"."""

    __tablename__ = "federation_identity"

    id: Mapped[int] = mapped_column(primary_key=True)
    installation_id: Mapped[str] = mapped_column(String(128))
    private_key_pem: Mapped[bytes] = mapped_column(LargeBinary)
    public_key_pem: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SsoConfig(Base):
    """SSO/automatic login (post-roadmap feature) - installation-wide
    switch, same single-row pattern as document-service's
    `ShareLinkConfig`. `enabled=False` (default) means: `login/page.tsx`
    continues to show the password form unchanged, no automatic redirect
    to Keycloak."""

    __tablename__ = "sso_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LocalSigningKey(Base):
    """Auth decoupling from Keycloak (post-roadmap feature, Phase 18, ADR
    0063) - own RSA key pair for tokens of technical accounts
    (superuser/domain admins), issued independently of Keycloak.
    Singleton row (`id=1`), same pattern as `FederationIdentity` above.
    `kid` is the `kid` claim in the token header - stable across restarts
    (no new key on every startup), otherwise already-issued, still-valid
    tokens would suddenly find no matching key in the JWKS anymore."""

    __tablename__ = "local_signing_key"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kid: Mapped[str] = mapped_column(String(64))
    private_key_pem: Mapped[bytes] = mapped_column(LargeBinary)
    public_key_pem: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TechnicalAccount(Base):
    """Auth decoupling from Keycloak (post-roadmap feature, Phase 18, ADR
    0063) - superuser and domain admin accounts live exclusively here from
    this phase on, no longer as Keycloak user accounts. `password_hash` is
    a bcrypt hash (the first time this service hashes a password itself -
    previously Keycloak handled that entirely). `role_name` is the role to
    be submitted to `permission-service` (e.g. `domain-admin-users`),
    identical to the previous Keycloak account pattern - `NULL` for the
    superuser (P18-S2), whose special privileges don't run through a
    permission-service role but via direct name comparison at several
    points in the system (e.g. emergency shutdown, query-service's
    `_is_active_superuser`). `enabled`/`expires_at` continue to carry the
    break-glass semantics for the superuser (4.6) - now purely app-side,
    without a Keycloak attribute."""

    __tablename__ = "technical_account"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(128), unique=True)
    password_hash: Mapped[str] = mapped_column(String(128))
    account_type: Mapped[str] = mapped_column(String(32))
    role_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AdGroupRoleMapping(Base):
    """Configurable AD/Keycloak group -> internal role mapping (4.4,
    P24-S2). OWN, lean table instead of reusing
    `permission_service.models.Group`/`GroupMembership`/`RoleAssignment`
    (post-roadmap Phase 22) - those model ADMIN-CREATED groups with an
    explicit, synchronously maintained membership table, a different,
    independent function. This mapping instead maps EXTERNAL Keycloak/AD
    group claims (`groups` JWT claim, see
    `bootstrap._ensure_groups_mapper`) onto internal role names - no own
    membership table needed, since the claim comes fresh from Keycloak on
    every token acquisition anyway and is evaluated dynamically on every
    `/me` request (see `ad_group_mapping.resolve_roles_for_groups`).

    Deliberate scope cut for this session (see docs/services/auth-service.md
    "Open Points" and ADR 0093): only simple 1:1 mapping (one
    `ad_group_name` -> one `role_name`), no composite rules (group AND
    attribute, multiple groups -> one role via AND logic), which concept
    4.4 describes as the full target scope. An AD group name can occur
    multiple times (e.g. mapped to two different roles) -
    `UniqueConstraint` only prevents exact duplicate rows."""

    __tablename__ = "ad_group_role_mapping"
    __table_args__ = (
        UniqueConstraint("ad_group_name", "role_name", name="uq_ad_group_role_mapping"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ad_group_name: Mapped[str] = mapped_column(String(255), index=True)
    role_name: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(128), nullable=True)


class AdGroupRoleCompositeRule(Base):
    """AND-composite AD group -> role mapping rule (4.4, Post-Roadmap Phase
    39 Session 3, ADR 0153) - the "composite rules (group AND attribute,
    multiple groups -> one role)" half of `AdGroupRoleMapping`'s own
    documented scope cut (see its docstring above, and ADR 0093). A
    principal only receives `role_name` if their `groups` claim contains
    EVERY group linked to this rule via `AdGroupRoleCompositeRuleGroup`
    (AND logic), as opposed to `AdGroupRoleMapping`'s OR-across-rows
    semantics. Deliberately its OWN, ADDITIVE table rather than a
    replacement of `AdGroupRoleMapping` - the two mechanisms are resolved
    independently and unioned in `ad_group_mapping.resolve_roles_for_groups`,
    so every pre-existing simple 1:1 mapping keeps working completely
    unchanged (no data migration of existing rows needed at all)."""

    __tablename__ = "ad_group_role_composite_rule"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    role_name: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(128), nullable=True)


class AdGroupRoleCompositeRuleGroup(Base):
    """One AD group required by a composite rule (see
    `AdGroupRoleCompositeRule`) - at least two rows per `rule_id` (enforced
    in `ad_group_mapping.create_composite_rule`, not here, since a
    single-group rule would be a redundant duplicate of the plain
    `AdGroupRoleMapping` mechanism)."""

    __tablename__ = "ad_group_role_composite_rule_group"
    __table_args__ = (
        UniqueConstraint("rule_id", "ad_group_name", name="uq_ad_group_role_composite_rule_group"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_id: Mapped[int] = mapped_column(
        ForeignKey("auth.ad_group_role_composite_rule.id", ondelete="CASCADE"), index=True
    )
    ad_group_name: Mapped[str] = mapped_column(String(255), index=True)


class UserTrackingConfig(Base):
    """Per-principal opt-in for fine-grained session tracking (5.5, Post-
    Roadmap Phase 41 Session 3, ADR 0157) - one row per principal that has
    ever been explicitly toggled; a principal with no row is NOT tracked
    (default off), matching the concept's own wording ("individuell
    zuschaltbar für ... privilegierte Konten"). The activated superuser's
    own "default active while activated" (4.6) is deliberately NOT a
    persisted row here - it's tied directly to the superuser's live
    activation state (see `main.py._maybe_track_session_event`), since the
    concept literally ties the default to the activation itself, not to a
    standing flag that would need to be kept in sync across every
    activate/deactivate cycle."""

    __tablename__ = "user_tracking_config"

    principal_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_by: Mapped[str] = mapped_column(String(128))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class UserTrackingSession(Base):
    """One tracked login/refresh event (5.5) - `client_ip` comes from the
    new `X-DMS-Client-IP` header the gateway forwards unconditionally
    since this session (ADR 0157, previously computed only for rate-
    limiting, never forwarded downstream); `user_agent` is the standard
    `User-Agent` request header, the server-side ceiling of "device/
    browser fingerprint... soweit ermittelbar" (as far as determinable) -
    real client-side fingerprinting (canvas/font enumeration) would need
    new frontend instrumentation with no precedent anywhere in this
    project, deliberately not built (see ADR 0157 "Rationale"). No GeoIP/
    network-location lookup either - same reasoning, no existing
    dependency, the concept itself hedges this field as optional ("ggf.
    bekannte..."). "Session duration" (part of the concept's own non-
    exhaustive field list) is deliberately NOT a stored, correlated
    login/logout pair - approximated at query/display time instead as
    time-since-last-login, since no session-id concept exists anywhere in
    this service to correlate events by."""

    __tablename__ = "user_tracking_session"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    principal_id: Mapped[str] = mapped_column(String(128), index=True)
    username: Mapped[str] = mapped_column(String(128))
    # "login" | "refresh" - see `main.py`'s three token-minting endpoints.
    event_type: Mapped[str] = mapped_column(String(16))
    # "technical_account" | "keycloak" | "sso".
    auth_method: Mapped[str] = mapped_column(String(32))
    client_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class UserTrackingRetentionConfig(Base):
    """Singleton (`id=1`), same pattern as `SsoConfig` - configurable
    retention period for `UserTrackingSession` rows (5.5, concept default
    7 days), deliberately shorter than and independent of the regular
    audit log's own retention (5.2/5.3) - purged by its own poll loop
    (`main.py._tracking_retention_poll_loop`), never by the audit-service
    machinery."""

    __tablename__ = "user_tracking_retention_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    retention_days: Mapped[int] = mapped_column(Integer, default=7)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AdGroupMappingDefaultRole(Base):
    """Singleton (`id=1`) configurable default role granted when a
    principal's `groups` claim matches neither a simple `AdGroupRoleMapping`
    row nor a satisfied `AdGroupRoleCompositeRule` (4.4, Post-Roadmap Phase
    39 Session 3, ADR 0153) - the other named scope cut from ADR 0093
    ("no configurable default for unmapped groups, hardcoded 'no role'").
    `default_role_name=None` (the initial/reset state) reproduces the
    previous hardcoded behavior exactly - same singleton-row pattern as
    `SsoConfig` elsewhere in this service."""

    __tablename__ = "ad_group_mapping_default_role"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    default_role_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str | None] = mapped_column(String(128), nullable=True)


class DirectoryConfig(Base):
    """The AD/LDAP directory (P105-S8, ADR 0284 Decision 1): Keycloak's LDAP
    federation as OG Doc configures it. Singleton row (`id=1`). The bind
    password is AES-GCM-encrypted with `DMS_DIRECTORY_CREDENTIALS_KEY` and
    never returned; Keycloak holds its own copy in its component."""

    __tablename__ = "directory_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    connection_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    vendor: Mapped[str] = mapped_column(String(16), default="ad")  # ad | other
    start_tls: Mapped[bool] = mapped_column(Boolean, default=False)
    # Plain `ldap://` without StartTLS only with this flag (test directories).
    allow_insecure: Mapped[bool] = mapped_column(Boolean, default=False)
    bind_dn: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    bind_password_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    users_dn: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    user_filter: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    username_attribute: Mapped[str] = mapped_column(String(64), default="sAMAccountName")
    groups_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    groups_dn: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    group_filter: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # P105-S11 (Decision 5): Kerberos/SPNEGO through this federation - the
    # browser's Windows ticket logs a directory user in without a password.
    # The keytab path is on Keycloak's filesystem; the principal is
    # Keycloak's HTTP service principal (e.g. HTTP/dms.example.org@REALM).
    kerberos_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    kerberos_realm: Mapped[str | None] = mapped_column(String(256), nullable=True)
    kerberos_server_principal: Mapped[str | None] = mapped_column(String(512), nullable=True)
    kerberos_keytab: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # P105-S9 (Decision 3): mirror the directory groups into permission-
    # service (off by default), limited to `groups_allow` - exact names, or
    # prefixes ending in "*"; empty = every directory group.
    groups_mirror: Mapped[bool] = mapped_column(Boolean, default=False)
    groups_allow: Mapped[list | None] = mapped_column(JSON, nullable=True)
    last_mirror: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    full_sync_seconds: Mapped[int] = mapped_column(Integer, default=86400)
    changed_sync_seconds: Mapped[int] = mapped_column(Integer, default=300)
    # P105-S44 (ADR 0288): on a Keycloak realm shared by tenants the platform
    # applies the configuration (`pending` until then, `applied` or `failed`
    # with the error; `delete` for a SAML provider being removed).
    platform_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    platform_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    platform_applied_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Keycloak's components, once created.
    component_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    group_mapper_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # The last sync and the last reconciliation (Decision 2), for the status.
    last_sync: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    last_reconcile: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(128), nullable=True)


class DirectoryUser(Base):
    """What the reconciliation last saw of a directory user (P105-S8, ADR
    0284 Decision 2): locking happens on the change from enabled to disabled
    or present to gone, and unlocking on the way back - once each."""

    __tablename__ = "directory_user"

    keycloak_user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    username: Mapped[str] = mapped_column(String(256))
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    lock_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)  # disabled | removed
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SamlIdp(Base):
    """A SAML 2.0 identity provider (P105-S10, ADR 0284 Decision 4), e.g.
    ADFS: Keycloak's identity brokering as OG Doc configures it. One row per
    Keycloak identity provider (`alias`)."""

    __tablename__ = "saml_idp"

    alias: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(128))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # Not offered as a button on the login page (still usable by hint).
    hide_on_login: Mapped[bool] = mapped_column(Boolean, default=False)
    # The IdP's metadata: a URL Keycloak reads, or the XML itself.
    metadata_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    metadata_xml: Mapped[str | None] = mapped_column(Text, nullable=True)
    # unspecified | email | persistent | transient
    name_id_format: Mapped[str] = mapped_column(String(16), default="unspecified")
    # The username from this attribute instead of the NameID (e.g. ADFS's upn).
    principal_attribute: Mapped[str | None] = mapped_column(String(256), nullable=True)
    email_attribute: Mapped[str] = mapped_column(String(256), default="email")
    first_name_attribute: Mapped[str] = mapped_column(String(256), default="givenName")
    last_name_attribute: Mapped[str] = mapped_column(String(256), default="surname")
    groups_attribute: Mapped[str] = mapped_column(String(256), default="groups")
    # Group names taken from the assertion into Keycloak groups of the same
    # name; directory groups are refused (the directory decides those).
    groups: Mapped[list | None] = mapped_column(JSON, nullable=True)
    want_assertions_signed: Mapped[bool] = mapped_column(Boolean, default=True)
    # First login: link an existing account with the same username or email
    # automatically (else only create, and a duplicate is refused).
    link_existing: Mapped[bool] = mapped_column(Boolean, default=True)
    # From the metadata, for the admin to check.
    # P105-S44 (ADR 0288): on a Keycloak realm shared by tenants the platform
    # applies the configuration (`pending` until then, `applied` or `failed`
    # with the error; `delete` for a SAML provider being removed).
    platform_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    platform_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    platform_applied_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    idp_entity_id: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    sso_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    imported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(128), nullable=True)


class TenantShare(Base):
    """A folder or case shared with a person of another tenant of the shared
    realm (P105-S48, ADR 0288 Decision 5). The right itself is a role
    assignment in permission-service; this row is the share's record (who,
    what, by whom, until when) and admits the guest at login."""

    __tablename__ = "tenant_share"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # A person (sub, username, email) or, since P105-S49, a group of the other
    # tenant (`guest_group`, its path like `/t3/Bauamt`, and the guest group
    # in permission-service that holds the right).
    guest_sub: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    guest_username: Mapped[str | None] = mapped_column(String(256), nullable=True)
    guest_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    guest_group: Mapped[str | None] = mapped_column(String(256), index=True, nullable=True)
    guest_group_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # The guest's tenants when shared, comma-separated (for the record).
    home_tenants: Mapped[str] = mapped_column(String(256))
    resource_id: Mapped[str] = mapped_column(String(128))
    resource_type: Mapped[str] = mapped_column(String(16))  # folder | case
    label: Mapped[str | None] = mapped_column(String(256), nullable=True)
    role: Mapped[str] = mapped_column(String(32))  # Lesen | Bearbeiten
    # active | pending_approval (the role assignment waits for four eyes)
    state: Mapped[str] = mapped_column(String(24), default="active")
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The home tenant's notice (P105-S49): when the platform delivered the
    # share and its end; None while pending.
    notice_created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notice_revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ReceivedShare(Base):
    """A share another tenant made with a person or group of this tenant, as
    the platform delivered it (P105-S49, ADR 0288 Decision 5): the home
    tenant's record of the share's receipt and end, and the source of
    „Geteilt aus Mandant X"."""

    __tablename__ = "received_share"
    __table_args__ = (UniqueConstraint("from_tenant", "share_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    from_tenant: Mapped[str] = mapped_column(String(64))
    share_id: Mapped[int] = mapped_column(Integer)
    guest_sub: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    guest_username: Mapped[str | None] = mapped_column(String(256), nullable=True)
    guest_group: Mapped[str | None] = mapped_column(String(256), nullable=True)
    resource_id: Mapped[str] = mapped_column(String(128))
    resource_type: Mapped[str] = mapped_column(String(16))
    label: Mapped[str | None] = mapped_column(String(256), nullable=True)
    role: Mapped[str] = mapped_column(String(32))
    shared_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PlatformTenant(Base):
    """The platform's tenants as fleet-management delivers them (P105-S50) -
    for a tenant with a Keycloak of its own, which can't read them from the
    shared realm: the share dialog's tenant choice and the names and links
    of „Geteilt aus Mandant X"."""

    __tablename__ = "platform_tenant"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(256))
    user_ui_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    admin_ui_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    keycloak: Mapped[str] = mapped_column(String(16), default="shared")
    # P105-S52: suspended by the platform - its people aren't guests here.
    suspended: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PlatformBroker(Base):
    """A dedicated tenant's identity provider for the platform's people, as
    the platform last applied it (P105-S50) - the login page offers
    „Plattform-Konto" once it exists. A single row (`id=1`)."""

    __tablename__ = "platform_broker"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    display_name: Mapped[str] = mapped_column(String(256))
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
