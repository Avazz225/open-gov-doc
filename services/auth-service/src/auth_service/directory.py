"""The AD/LDAP directory through Keycloak's LDAP federation (P105-S8, ADR 0284).

OG Doc doesn't read the directory itself (Decision 1). It configures Keycloak:
- a user-storage component of provider `ldap` (vendor `ad`): Keycloak creates
  its default mappers itself, among them „MSAD account controls", which
  turns a disabled AD account into a disabled Keycloak user;
- a read-only `group-ldap-mapper`, so AD groups become Keycloak groups and
  reach the token's `groups` claim (ADR 0093's role mapping);
- the periodic full and changed-users syncs.

After every sync, and on its own interval, `reconcile` locks what the
directory locked (Decision 2): a directory user disabled or gone has their
Keycloak sessions ended and is recorded as locked, once; a user enabled
again is unlocked. Nothing is ever deleted by OG Doc.

**Realm id, not name:** a component's `parentId` is the realm's id. For a
realm created through the API that is a UUID, not its name; a component
parented by name hangs on no realm and fails with „realm is null" (found in
P105-S8; the Kerberos bootstrap had the same assumption)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from dms_common import outbound, secret_box
from dms_tenant_identity.directory import (  # noqa: F401 - moved there in P105-S45
    COMPONENT_NAME,
    GROUP_MAPPER_NAME,
    MAPPER_TYPE,
    STORAGE_TYPE,
    TENANT_MAPPER_NAME,
    DirectoryError,
    _find,
    _list,
    _raw_post,
    apply,
    component_config,
    group_mapper_config,
    guid_attribute,
    realm_id,
    sync,
    tenant_mapper_config,
    test,
    utcnow,
)
from keycloak import KeycloakAdmin
from keycloak.exceptions import KeycloakError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth_service import bootstrap
from auth_service.models import DirectoryConfig, DirectoryUser

logger = logging.getLogger(__name__)

PLATFORM_PENDING = "pending"
SECRET_SETTING = "DMS_DIRECTORY_CREDENTIALS_KEY"
NETWORK_SETTING = "DMS_DIRECTORY_ALLOWED_NETWORKS"
# The fields an admin sets; the bind password travels separately.
FIELDS = (
    "enabled",
    "connection_url",
    "vendor",
    "start_tls",
    "allow_insecure",
    "bind_dn",
    "users_dn",
    "user_filter",
    "username_attribute",
    "groups_enabled",
    "groups_dn",
    "group_filter",
    "groups_mirror",
    "groups_allow",
    "kerberos_enabled",
    "kerberos_realm",
    "kerberos_server_principal",
    "kerberos_keytab",
    "full_sync_seconds",
    "changed_sync_seconds",
)


async def get_config(session: AsyncSession) -> DirectoryConfig:
    config = await session.get(DirectoryConfig, 1)
    if config is None:
        config = DirectoryConfig(id=1, enabled=False)
        session.add(config)
        await session.flush()
    return config


def check_url(url: str, allowed: list[str], *, allow_insecure: bool, start_tls: bool) -> None:
    """`ldaps://`, or `ldap://` with StartTLS; plain `ldap://` only with
    `allow_insecure` (test directories). The address follows the shared
    outbound rule (internal only when listed, link-local never)."""
    try:
        outbound.check(url, allowed, schemes=("ldap", "ldaps"), setting=NETWORK_SETTING)
    except outbound.OutboundRefused as exc:
        raise DirectoryError(str(exc)) from exc
    if url.startswith("ldap://") and not start_tls and not allow_insecure:
        raise DirectoryError(
            "Unverschlüsseltes LDAP: ldaps:// oder StartTLS verwenden (oder ausdrücklich "
            "„unverschlüsselt erlauben“ für ein Testverzeichnis)"
        )


def decrypt_password(config: DirectoryConfig, key: str | None) -> str | None:
    if config.bind_password_encrypted is None:
        return None
    try:
        return secret_box.decrypt(config.bind_password_encrypted, key, setting=SECRET_SETTING)
    except secret_box.SecretKeyError as exc:
        raise DirectoryError(str(exc), 400) from exc


@dataclass
class DirectoryAccount:
    id: str
    username: str
    enabled: bool


def directory_users(admin: KeycloakAdmin, component_id: str) -> list[DirectoryAccount]:
    """Every Keycloak user linked to the directory (blocking). Listing makes
    Keycloak validate imported users; one gone from the directory drops out."""
    found: list[DirectoryAccount] = []
    first = 0
    while True:
        page = admin.get_users({"first": first, "max": 200, "briefRepresentation": "false"})
        for user in page:
            if user.get("federationLink") == component_id:
                enabled = bool(user.get("enabled"))
                found.append(DirectoryAccount(user["id"], user["username"], enabled))
        if len(page) < 200:
            return found
        first += 200


@dataclass
class ReconcileResult:
    locked: list[dict]
    unlocked: list[dict]
    seen: int

    def to_json(self) -> dict:
        return {
            "at": utcnow().isoformat(),
            "seen": self.seen,
            "locked": self.locked,
            "unlocked": self.unlocked,
        }


async def reconcile(
    session: AsyncSession, accounts: list[DirectoryAccount], end_sessions
) -> ReconcileResult:
    """Locks what the directory locked, once (Decision 2):
    - disabled in AD (Keycloak `enabled=false` through the MSAD mapper) or
      gone from it: the user's sessions are ended (`end_sessions(user_id)`,
      a no-op for a user Keycloak no longer has) and the user is recorded as
      locked;
    - enabled again: recorded as unlocked.
    The caller publishes the events and, in P105-S9, removes the directory
    group memberships."""
    now = utcnow()
    rows = (await session.execute(select(DirectoryUser))).scalars()
    known = {row.keycloak_user_id: row for row in rows}
    current = {a.id: a for a in accounts}
    locked: list[dict] = []
    unlocked: list[dict] = []
    for account in accounts:
        row = known.get(account.id)
        if row is None:
            row = DirectoryUser(
                keycloak_user_id=account.id,
                username=account.username,
                locked=False,
                seen_at=now,
                changed_at=now,
            )
            session.add(row)
        row.username = account.username
        row.seen_at = now
        if not account.enabled and not row.locked:
            await end_sessions(account.id)
            row.locked, row.lock_reason, row.changed_at = True, "disabled", now
            locked.append({"id": account.id, "username": account.username, "reason": "disabled"})
        elif account.enabled and row.locked:
            row.locked, row.lock_reason, row.changed_at = False, None, now
            unlocked.append({"id": account.id, "username": account.username})
    for user_id, row in known.items():
        if user_id not in current and not (row.locked and row.lock_reason == "removed"):
            await end_sessions(user_id)
            row.locked, row.lock_reason, row.changed_at = True, "removed", now
            locked.append({"id": user_id, "username": row.username, "reason": "removed"})
    await session.flush()
    return ReconcileResult(locked=locked, unlocked=unlocked, seen=len(accounts))


# --- The steps the API, the four-eyes consumer and the loop share ----------


def require_complete(config: DirectoryConfig) -> None:
    required = (("connection_url", "Adresse"), ("bind_dn", "Bind-DN"), ("users_dn", "Benutzer-DN"))
    missing = [label for attr, label in required if not getattr(config, attr)]
    if config.groups_enabled and not config.groups_dn:
        missing.append("Gruppen-DN")
    if config.kerberos_enabled:
        kerberos = (
            ("kerberos_realm", "Kerberos-Realm"),
            ("kerberos_server_principal", "Dienst-Principal"),
            ("kerberos_keytab", "Keytab"),
        )
        missing += [label for attr, label in kerberos if not getattr(config, attr)]
    if missing:
        raise DirectoryError("Es fehlt: " + ", ".join(missing))


def encrypt_password(password: str, key: str | None) -> bytes:
    try:
        return secret_box.encrypt(password, key, setting=SECRET_SETTING)
    except secret_box.SecretKeyError as exc:
        raise DirectoryError(str(exc), 400) from exc


def _keycloak_message(exc: KeycloakError) -> str:
    body = exc.error_message
    if isinstance(body, bytes):
        body = body.decode(errors="replace")
    return f"Keycloak hat abgelehnt: {str(body)[:300]}"


async def save_and_apply(
    session: AsyncSession,
    admin: KeycloakAdmin,
    settings,
    values: dict,
    password_encrypted: bytes | None,
    updated_by: str | None,
) -> DirectoryConfig:
    """Stores the values and, when the directory is on or was set up
    before, applies them to Keycloak. The caller commits; on an error
    nothing is stored (the caller rolls back)."""
    config = await get_config(session)
    for field in FIELDS:
        if field in values:
            setattr(config, field, values[field])
    if password_encrypted is not None:
        config.bind_password_encrypted = password_encrypted
    if config.connection_url:
        check_url(
            config.connection_url,
            settings.directory_allowed_networks,
            allow_insecure=config.allow_insecure,
            start_tls=config.start_tls,
        )
    if settings.keycloak_tenant:
        # A shared realm (P105-S44, ADR 0288): the platform applies it with
        # realm-wide rights this tenant doesn't have.
        if config.enabled:
            require_complete(config)
            if decrypt_password(config, settings.directory_credentials_key) is None:
                raise DirectoryError("Das Bind-Passwort fehlt")
        config.platform_state = PLATFORM_PENDING
        config.platform_error = None
    elif config.enabled or config.component_id:
        require_complete(config)
        password = decrypt_password(config, settings.directory_credentials_key)
        if password is None:
            raise DirectoryError("Das Bind-Passwort fehlt")
        try:
            await asyncio.to_thread(
                apply,
                admin,
                settings.keycloak_realm,
                config,
                password,
                bootstrap.standalone_kerberos_configured(settings),
            )
        except KeycloakError as exc:
            raise DirectoryError(_keycloak_message(exc), 502) from exc
    config.last_error = None
    config.updated_at = utcnow()
    config.updated_by = updated_by
    await session.flush()
    return config


async def test_connection(
    session: AsyncSession, admin: KeycloakAdmin, settings, values: dict | None, password: str | None
) -> None:
    """Tests the stored configuration, or the form's unsaved values with
    the stored password when none is typed in. Nothing is stored."""
    if settings.keycloak_tenant:
        raise DirectoryError(
            "Im gemeinsamen Keycloak prüft die Plattform die Verbindung beim Anwenden", 409
        )
    stored = await get_config(session)
    probe = DirectoryConfig(**{field: getattr(stored, field) for field in FIELDS})
    for field, value in (values or {}).items():
        if field in FIELDS:
            setattr(probe, field, value)
    if not probe.connection_url or not probe.bind_dn:
        raise DirectoryError("Es fehlt: Adresse oder Bind-DN")
    check_url(
        probe.connection_url,
        settings.directory_allowed_networks,
        allow_insecure=probe.allow_insecure,
        start_tls=probe.start_tls,
    )
    if password is None:
        password = decrypt_password(stored, settings.directory_credentials_key)
    if password is None:
        raise DirectoryError("Das Bind-Passwort fehlt")
    try:
        await asyncio.to_thread(test, admin, settings.keycloak_realm, probe, password)
    except KeycloakError as exc:
        raise DirectoryError(_keycloak_message(exc), 502) from exc


EndSessions = Callable[[str], Awaitable[None]]


async def reconcile_now(
    session: AsyncSession, admin: KeycloakAdmin, config: DirectoryConfig, end_sessions: EndSessions
) -> ReconcileResult | None:
    """Reads the directory users from Keycloak and locks what changed. An
    empty answer while users are known is taken as a fault (a directory
    can't lose every user at once without one) and changes nothing."""
    accounts = await asyncio.to_thread(directory_users, admin, config.component_id)
    if not accounts:
        known = (await session.execute(select(DirectoryUser.keycloak_user_id).limit(1))).first()
        if known is not None:
            config.last_error = (
                "Keycloak meldet keine Verzeichnisbenutzer mehr - Sperrabgleich ausgesetzt"
            )
            return None
    result = await reconcile(session, accounts, end_sessions)
    config.last_reconcile = result.to_json()
    return result


async def sync_and_reconcile(
    session: AsyncSession, admin: KeycloakAdmin, settings, mode: str, end_sessions: EndSessions
) -> tuple[dict, ReconcileResult | None]:
    config = await get_config(session)
    if not config.enabled:
        raise DirectoryError("Das Verzeichnis ist ausgeschaltet", 409)
    if settings.keycloak_tenant:
        # Keycloak's sync needs realm-wide rights; its own schedule
        # (full/changed sync periods) and the platform's apply sync it.
        raise DirectoryError(
            "Im gemeinsamen Keycloak gleicht Keycloak nach Zeitplan ab, die Plattform beim "
            "Anwenden",
            409,
        )
    try:
        result = await asyncio.to_thread(sync, admin, settings.keycloak_realm, config, mode)
    except KeycloakError as exc:
        raise DirectoryError(_keycloak_message(exc), 502) from exc
    config.last_sync = result
    config.last_error = None
    return result, await reconcile_now(session, admin, config, end_sessions)


async def status(session: AsyncSession) -> dict:
    config = await get_config(session)
    rows = (await session.execute(select(DirectoryUser))).scalars().all()
    locked = sorted((r for r in rows if r.locked), key=lambda r: r.changed_at, reverse=True)
    return {
        "enabled": config.enabled,
        "configured": config.component_id is not None,
        "last_sync": config.last_sync,
        "last_reconcile": config.last_reconcile,
        "last_mirror": config.last_mirror,
        "last_error": config.last_error,
        # P105-S44: on a shared realm, the platform's apply step.
        "platform_state": config.platform_state,
        "platform_error": config.platform_error,
        "platform_applied_at": (
            config.platform_applied_at.isoformat() if config.platform_applied_at else None
        ),
        "users": len(rows),
        "locked": len(locked),
        "locked_users": [
            {
                "id": r.keycloak_user_id,
                "username": r.username,
                "reason": r.lock_reason,
                "since": r.changed_at.isoformat(),
            }
            for r in locked[:50]
        ],
    }


# --- Directory groups into permission-service (P105-S9, Decision 3) --------


def allowed_group(name: str, allow: list[str] | None) -> bool:
    """Empty allow-list: every directory group. Otherwise exact names, or
    prefixes written as „Amt-*"; case-insensitive like AD itself."""
    if not allow:
        return True
    lowered = name.casefold()
    for entry in allow:
        entry = entry.strip().casefold()
        if not entry:
            continue
        if entry.endswith("*") and lowered.startswith(entry[:-1]):
            return True
        if lowered == entry:
            return True
    return False


def mirror_active(config: DirectoryConfig) -> bool:
    return bool(
        config.enabled and config.component_id and config.groups_enabled and config.groups_mirror
    )


def directory_groups(admin: KeycloakAdmin, config: DirectoryConfig) -> tuple[int, list[dict]]:
    """The Keycloak groups the group mapper brought from the directory (they
    carry the directory's object id), with their active directory members
    (blocking). A locked account - disabled, so `enabled=false` - is no
    member; one gone from the directory is gone from Keycloak. Returns the
    number of directory groups found and the allowed ones."""
    attribute = guid_attribute(config)
    found = 0
    result: list[dict] = []
    for group in admin.get_groups(query={"briefRepresentation": "false"}):
        attributes = group.get("attributes")
        if attributes is None:
            attributes = admin.get_group(group["id"]).get("attributes") or {}
        guid = (attributes.get(attribute) or [None])[0]
        if not guid:
            continue
        found += 1
        if not allowed_group(group["name"], config.groups_allow):
            continue
        members = [
            member["id"]
            for member in admin.get_group_members(group["id"])
            if member.get("enabled") and member.get("federationLink") == config.component_id
        ]
        result.append({"external_id": guid, "name": group["name"], "members": sorted(members)})
    return found, result


async def mirror_now(
    session: AsyncSession, admin: KeycloakAdmin, permission_client, config: DirectoryConfig
) -> dict | None:
    """Mirrors the directory groups, or - mirror off, groups off or the
    directory off - empties the mirror once (the groups lose their members
    and leave). Keycloak answering no directory groups at all while groups were
    mirrored before is taken as a fault and changes nothing."""
    groups: list[dict] = []
    if not mirror_active(config) and not (config.last_mirror or {}).get("active"):
        # Nothing mirrored before: nothing to empty.
        return None
    if mirror_active(config):
        found, groups = await asyncio.to_thread(directory_groups, admin, config)
        if found == 0 and (config.last_mirror or {}).get("groups"):
            config.last_error = (
                "Keycloak meldet keine Verzeichnisgruppen mehr - Gruppenspiegel ausgesetzt"
            )
            return None
    result = await permission_client.mirror_directory_groups(groups)
    config.last_mirror = {
        "at": utcnow().isoformat(),
        "active": mirror_active(config),
        "groups": len(groups),
        "members": sum(len(g["members"]) for g in groups),
        **result,
    }
    return result
