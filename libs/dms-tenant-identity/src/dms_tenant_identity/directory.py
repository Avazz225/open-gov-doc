"""The AD/LDAP directory as Keycloak components (P105-S8, ADR 0284), applied
by auth-service for a standalone installation and, on a realm shared by
tenants, by the platform (P105-S44/S45, ADR 0288). Moved from auth-service in
P105-S45. `config` is anything with the directory settings as attributes.

**Realm id, not name:** a component's `parentId` is the realm's id (P105-S8)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from keycloak import KeycloakAdmin

from dms_tenant_identity import flows, naming

# Any object with the settings as attributes (auth-service's ORM row, or the
# platform's copy of a tenant's settings).
DirectoryConfig = Any

COMPONENT_NAME = "og-doc-directory"


GROUP_MAPPER_NAME = "og-doc-directory-groups"


# P105-S44 (ADR 0288): on a shared realm every user the tenant's directory
# brings gets the tenant (`og_tenant`) when Keycloak imports it.
TENANT_MAPPER_NAME = "og-doc-directory-tenant"


STORAGE_TYPE = "org.keycloak.storage.UserStorageProvider"


MAPPER_TYPE = "org.keycloak.storage.ldap.mappers.LDAPStorageMapper"


class DirectoryError(Exception):
    """The configuration can't be applied or the directory answered with an
    error; `message` is shown as is."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def utcnow() -> datetime:
    return datetime.now(UTC)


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
        # P105-S11 (Decision 5): SPNEGO for directory users through this
        # provider - the ticket's principal is looked up by
        # `krbPrincipalAttribute` (AD: userPrincipalName). Passwords are
        # still checked by LDAP bind, never through Kerberos.
        "allowKerberosAuthentication": "true" if config.kerberos_enabled else "false",
        "kerberosRealm": config.kerberos_realm or "",
        "serverPrincipal": config.kerberos_server_principal or "",
        "keyTab": config.kerberos_keytab or "",
        "debug": "false",
        "useKerberosForPasswordAuthentication": "false",
        "validatePasswordPolicy": "false",
        "usePasswordModifyExtendedOp": "false",
        "krbPrincipalAttribute": "userPrincipalName" if ad else "krb5PrincipalName",
    }
    return {key: _list(value) for key, value in values.items() if value is not None}


def group_mapper_config(config: DirectoryConfig, tenant: str | None = None) -> dict:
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
        # On a shared realm below the tenant's group (P105-S44).
        "groups.path": naming.group_root(tenant) if tenant else "/",
        # P105-S9: the directory's object id lands on the Keycloak group as
        # an attribute - it marks the group as a directory group and is the
        # mirror's stable external id (a rename in AD keeps it).
        "mapped.group.attributes": guid_attribute(config),
    }
    return {key: _list(value) for key, value in values.items() if value is not None}


def guid_attribute(config: DirectoryConfig) -> str:
    return "objectGUID" if config.vendor == "ad" else "entryUUID"


def tenant_mapper_config(tenant: str) -> dict:
    return {
        "user.model.attribute": [naming.TENANT_ATTRIBUTE],
        "attribute.value": [tenant],
    }


def apply(
    admin: KeycloakAdmin,
    realm: str,
    config: DirectoryConfig,
    password: str,
    standalone_kerberos: bool = False,
    tenant: str | None = None,
) -> None:
    """Creates or updates Keycloak's components to match `config` (blocking;
    run in a thread). OG Doc always sends its own copy of the bind password,
    so a Keycloak rebuilt from scratch gets the full configuration back on
    the next apply. Disabling keeps the component (and its imported users)
    and only switches it off: deleting it would remove every directory user
    from Keycloak.

    `tenant` (P105-S44, ADR 0288): applied by the platform into the realm its
    tenants share - the component is the tenant's own
    (`og-doc-directory-<tenant>`), its users get the tenant, its groups live
    below `/<tenant>`. Kerberos is switched on for the realm when a tenant
    asks for it and only switched off by the platform (it is the realm's
    browser flow, shared by every tenant)."""
    parent = realm_id(admin, realm)
    name = naming.directory_component_name(tenant) if tenant else COMPONENT_NAME
    if tenant:
        admin.create_group({"name": tenant}, skip_exists=True)
    payload = {
        "name": name,
        "providerId": "ldap",
        "providerType": STORAGE_TYPE,
        "parentId": parent,
        "config": component_config(config, password),
    }
    existing = _find(admin, parent, STORAGE_TYPE, name)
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
            "config": group_mapper_config(config, tenant),
        }
        if mapper is None:
            config.group_mapper_id = admin.create_component(mapper_payload)
        else:
            config.group_mapper_id = mapper["id"]
            admin.update_component(mapper["id"], {**mapper_payload, "id": mapper["id"]})
    elif mapper is not None:
        admin.delete_component(mapper["id"])
        config.group_mapper_id = None
    if tenant:
        tenant_mapper = _find(admin, config.component_id, MAPPER_TYPE, TENANT_MAPPER_NAME)
        tenant_payload = {
            "name": TENANT_MAPPER_NAME,
            "providerId": "hardcoded-attribute-mapper",
            "providerType": MAPPER_TYPE,
            "parentId": config.component_id,
            "config": tenant_mapper_config(tenant),
        }
        if tenant_mapper is None:
            admin.create_component(tenant_payload)
        else:
            admin.update_component(
                tenant_mapper["id"], {**tenant_payload, "id": tenant_mapper["id"]}
            )
    # Kerberos (P105-S11): the browser flow offers SPNEGO while the
    # directory (or ADR 0062's standalone federation) does Kerberos.
    if config.enabled and config.kerberos_enabled:
        flows.ensure_spnego_browser_flow(admin, realm)
    elif not standalone_kerberos and not tenant:
        flows.reset_browser_flow(admin, realm)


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
