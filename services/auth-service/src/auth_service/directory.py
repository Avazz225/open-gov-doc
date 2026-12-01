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
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from dms_common import outbound, secret_box
from keycloak import KeycloakAdmin
from keycloak.exceptions import KeycloakError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth_service.models import DirectoryConfig, DirectoryUser

logger = logging.getLogger(__name__)

COMPONENT_NAME = "og-doc-directory"
GROUP_MAPPER_NAME = "og-doc-directory-groups"
STORAGE_TYPE = "org.keycloak.storage.UserStorageProvider"
MAPPER_TYPE = "org.keycloak.storage.ldap.mappers.LDAPStorageMapper"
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
    "full_sync_seconds",
    "changed_sync_seconds",
)


class DirectoryError(Exception):
    """The configuration can't be applied or the directory answered with an
    error; `message` is shown as is."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def utcnow() -> datetime:
    return datetime.now(UTC)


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


def realm_id(admin: KeycloakAdmin, realm: str) -> str:
    return admin.get_realm(realm)["id"]


def _list(value) -> list[str]:
    return [str(value)]


def component_config(config: DirectoryConfig, password: str) -> dict:
    ad = config.vendor == "ad"
    values = {
        "enabled": "true" if config.enabled else "false",
        "priority": "0",
        "vendor": "ad" if ad else "other",
        "connectionUrl": config.connection_url,
        "startTls": "true" if config.start_tls else "false",
        "useTruststoreSpi": "always",
        "connectionPooling": "true",
        "connectionTrace": "false",
        "authType": "simple",
        "bindDn": config.bind_dn,
        "bindCredential": password,
        "usersDn": config.users_dn,
        "customUserSearchFilter": config.user_filter or "",
        "searchScope": "2",
        "usernameLDAPAttribute": config.username_attribute or ("sAMAccountName" if ad else "uid"),
        "rdnLDAPAttribute": "cn" if ad else "uid",
        "uuidLDAPAttribute": "objectGUID" if ad else "entryUUID",
        "userObjectClasses": (
            "person, organizationalPerson, user" if ad else "inetOrgPerson, organizationalPerson"
        ),
        "editMode": "READ_ONLY",
        "importEnabled": "true",
        "syncRegistrations": "false",
        "pagination": "true",
        "batchSizeForSync": "1000",
        "fullSyncPeriod": str(config.full_sync_seconds or -1),
        "changedSyncPeriod": str(config.changed_sync_seconds or -1),
        "trustEmail": "true",
        "cachePolicy": "DEFAULT",
        "allowKerberosAuthentication": "false",
        "useKerberosForPasswordAuthentication": "false",
        "validatePasswordPolicy": "false",
        "usePasswordModifyExtendedOp": "false",
        "krbPrincipalAttribute": "userPrincipalName" if ad else "krb5PrincipalName",
    }
    return {key: _list(value) for key, value in values.items() if value is not None}


def group_mapper_config(config: DirectoryConfig) -> dict:
    ad = config.vendor == "ad"
    values = {
        "groups.dn": config.groups_dn,
        "groups.ldap.filter": config.group_filter or "",
        "group.name.ldap.attribute": "cn",
        "group.object.classes": "group" if ad else "groupOfNames",
        "preserve.group.inheritance": "false",
        "ignore.missing.groups": "true",
        "membership.ldap.attribute": "member",
        "membership.attribute.type": "DN",
        "membership.user.ldap.attribute": "cn" if ad else "uid",
        "mode": "READ_ONLY",
        "user.roles.retrieve.strategy": "LOAD_GROUPS_BY_MEMBER_ATTRIBUTE",
        "memberof.ldap.attribute": "memberOf",
        "drop.non.existing.groups.during.sync": "false",
        "groups.path": "/",
    }
    return {key: _list(value) for key, value in values.items() if value is not None}


def decrypt_password(config: DirectoryConfig, key: str | None) -> str | None:
    if config.bind_password_encrypted is None:
        return None
    try:
        return secret_box.decrypt(config.bind_password_encrypted, key, setting=SECRET_SETTING)
    except secret_box.SecretKeyError as exc:
        raise DirectoryError(str(exc), 400) from exc


def apply(admin: KeycloakAdmin, realm: str, config: DirectoryConfig, password: str) -> None:
    """Creates or updates Keycloak's components to match `config` (blocking;
    run in a thread). OG Doc always sends its own copy of the bind password,
    so a Keycloak rebuilt from scratch gets the full configuration back on
    the next apply. Disabling keeps the component (and its imported users)
    and only switches it off: deleting it would remove every directory user
    from Keycloak."""
    parent = realm_id(admin, realm)
    payload = {
        "name": COMPONENT_NAME,
        "providerId": "ldap",
        "providerType": STORAGE_TYPE,
        "parentId": parent,
        "config": component_config(config, password),
    }
    existing = _find(admin, parent, STORAGE_TYPE, COMPONENT_NAME)
    if existing is None:
        config.component_id = admin.create_component(payload)
    else:
        config.component_id = existing["id"]
        admin.update_component(existing["id"], {**payload, "id": existing["id"]})
    mapper = _find(admin, config.component_id, MAPPER_TYPE, GROUP_MAPPER_NAME)
    if config.groups_enabled and config.groups_dn:
        mapper_payload = {
            "name": GROUP_MAPPER_NAME,
            "providerId": "group-ldap-mapper",
            "providerType": MAPPER_TYPE,
            "parentId": config.component_id,
            "config": group_mapper_config(config),
        }
        if mapper is None:
            config.group_mapper_id = admin.create_component(mapper_payload)
        else:
            config.group_mapper_id = mapper["id"]
            admin.update_component(mapper["id"], {**mapper_payload, "id": mapper["id"]})
    elif mapper is not None:
        admin.delete_component(mapper["id"])
        config.group_mapper_id = None


def _find(admin: KeycloakAdmin, parent: str, kind: str, name: str) -> dict | None:
    for component in admin.get_components(query={"parent": parent, "type": kind}):
        if component.get("name") == name:
            return component
    return None


def _raw_post(admin: KeycloakAdmin, path: str, body: dict | None = None) -> tuple[int, dict | str]:
    response = admin.connection.raw_post(path, data=json.dumps(body) if body is not None else "")
    try:
        content = response.json() if response.content else {}
    except ValueError:
        content = response.text[:300]
    return response.status_code, content


def test(admin: KeycloakAdmin, realm: str, config: DirectoryConfig, password: str) -> None:
    """Keycloak's own connection and bind test with the given settings
    (blocking). Keycloak opens the connection, the same way the federation
    will."""
    body = {
        "action": "testAuthentication",
        "connectionUrl": config.connection_url,
        "bindDn": config.bind_dn,
        "bindCredential": password,
        "useTruststoreSpi": "always",
        "connectionTimeout": "5000",
        "startTls": "true" if config.start_tls else "false",
        "authType": "simple",
    }
    status, content = _raw_post(admin, f"admin/realms/{realm}/testLDAPConnection", body)
    if status >= 400:
        detail = content.get("errorMessage") if isinstance(content, dict) else content
        raise DirectoryError(f"Verbindung oder Anmeldung abgelehnt: {detail or status}", 502)


def sync(admin: KeycloakAdmin, realm: str, config: DirectoryConfig, mode: str) -> dict:
    """A full or changed-users sync now, then the groups (blocking)."""
    if not config.component_id:
        raise DirectoryError("Das Verzeichnis ist noch nicht eingerichtet", 409)
    action = "triggerFullSync" if mode == "full" else "triggerChangedUsersSync"
    status, users = _raw_post(
        admin, f"admin/realms/{realm}/user-storage/{config.component_id}/sync?action={action}"
    )
    if status >= 400:
        detail = users.get("errorMessage") if isinstance(users, dict) else users
        raise DirectoryError(f"Abgleich fehlgeschlagen: {detail or status}", 502)
    result = {"mode": mode, "at": utcnow().isoformat(), "users": users}
    if config.group_mapper_id:
        status, groups = _raw_post(
            admin,
            f"admin/realms/{realm}/user-storage/{config.component_id}/mappers/"
            f"{config.group_mapper_id}/sync?direction=fedToKeycloak",
        )
        result["groups"] = groups if status < 400 else {"error": groups}
    return result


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
    if config.enabled or config.component_id:
        require_complete(config)
        password = decrypt_password(config, settings.directory_credentials_key)
        if password is None:
            raise DirectoryError("Das Bind-Passwort fehlt")
        try:
            await asyncio.to_thread(apply, admin, settings.keycloak_realm, config, password)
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
        "last_error": config.last_error,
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
