"""A tenant in the platform's shared Keycloak realm (P105-S43-S45, ADR 0288):
its client and service account, applying its directory and SAML settings,
suspending and removing it. Used by fleet-management (and the platform
scripts) with the master realm's admin, which only the platform holds."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from keycloak import KeycloakAdmin
from keycloak.exceptions import KeycloakError

from dms_tenant_identity import directory, naming, saml

TENANT_ADMIN_ROLES = (
    "view-users",
    "query-users",
    "manage-users",
    "query-groups",
    "view-clients",
    "query-clients",
    "manage-clients",
    "view-events",
)


def tenant_admin_client_id(tenant: str) -> str:
    return f"{tenant}-auth-admin"


def tenant_client_payload(client_id: str, secret: str) -> dict:
    return {
        "clientId": client_id,
        "secret": secret,
        "publicClient": False,
        "directAccessGrantsEnabled": True,
        "standardFlowEnabled": False,
        "serviceAccountsEnabled": False,
        "enabled": True,
        "protocolMappers": [
            {
                "name": "audience-mapper",
                "protocol": "openid-connect",
                "protocolMapper": "oidc-audience-mapper",
                "consentRequired": False,
                "config": {
                    "included.client.audience": client_id,
                    "id.token.claim": "false",
                    "access.token.claim": "true",
                },
            },
            naming.user_attribute_mapper(),
        ],
    }


def ensure_tenant_admin_account(
    admin: KeycloakAdmin, realm: str, tenant: str, secret: str | None = None
) -> str:
    """The tenant's service account for auth-service (master admin, once per
    tenant): user and client management in the realm, nothing realm-wide.
    `secret` sets its secret (else Keycloak generates one); returns it."""
    admin.change_current_realm(realm)
    client_id = tenant_admin_client_id(tenant)
    admin.create_client(
        payload={
            **({"secret": secret} if secret else {}),
            "clientId": client_id,
            "publicClient": False,
            "serviceAccountsEnabled": True,
            "standardFlowEnabled": False,
            "directAccessGrantsEnabled": False,
            "enabled": True,
            "attributes": {naming.CLIENT_TENANT_ATTRIBUTE: tenant},
        },
        skip_exists=True,
    )
    client_uuid = admin.get_client_id(client_id)
    account = admin.get_client_service_account_user(client_uuid)
    management = admin.get_client_id("realm-management")
    wanted = [
        role for role in admin.get_client_roles(management) if role["name"] in TENANT_ADMIN_ROLES
    ]
    admin.assign_client_role(account["id"], management, wanted)
    if secret and admin.get_client_secrets(client_uuid).get("value") != secret:
        client = admin.get_client(client_uuid)
        admin.update_client(client_uuid, payload={**client, "secret": secret})
    return admin.get_client_secrets(client_uuid)["value"]


def _error(exc: Exception) -> str:
    if isinstance(exc, KeycloakError):
        body = exc.error_message
        if isinstance(body, bytes):
            body = body.decode(errors="replace")
        return f"Keycloak: {str(body)[:300]}"
    return (getattr(exc, "message", None) or str(exc))[:300]


def ensure_platform_client(
    admin: KeycloakAdmin, realm: str, tenant: str, client_id: str, secret: str
) -> None:
    """The tenant's client in the shared realm with the given secret; refuses
    a client of that id that belongs to another tenant."""
    admin.change_current_realm(realm)
    payload = tenant_client_payload(client_id, secret)
    payload["attributes"] = {naming.CLIENT_TENANT_ATTRIBUTE: tenant}
    admin.create_client(payload=payload, skip_exists=True)
    client_uuid = admin.get_client_id(client_id)
    client = admin.get_client(client_uuid)
    if (client.get("attributes") or {}).get(naming.CLIENT_TENANT_ATTRIBUTE) != tenant:
        raise ValueError(f"client {client_id!r} exists and belongs to another tenant")
    if admin.get_client_secrets(client_uuid).get("value") != secret:
        admin.update_client(client_uuid, payload={**client, "secret": secret})


def tenant_clients(admin: KeycloakAdmin, tenant: str) -> list[dict]:
    return [
        c
        for c in admin.get_clients()
        if (c.get("attributes") or {}).get(naming.CLIENT_TENANT_ATTRIBUTE) == tenant
    ]


def set_clients_enabled(admin: KeycloakAdmin, realm: str, tenant: str, enabled: bool) -> int:
    """Suspending a tenant: its clients (its own, its Fachverfahren clients,
    its admin account) are switched off, so nobody of the tenant gets a
    token any more; resuming switches them on. Returns how many."""
    admin.change_current_realm(realm)
    clients = tenant_clients(admin, tenant)
    for client in clients:
        if client.get("enabled") != enabled:
            admin.update_client(client["id"], payload={**client, "enabled": enabled})
    return len(clients)


def tenant_people(admin: KeycloakAdmin, realm: str, tenant: str) -> list[dict]:
    admin.change_current_realm(realm)
    return [
        u
        for u in admin.get_users({"q": f"{naming.TENANT_ATTRIBUTE}:{tenant}"})
        if tenant in naming.user_tenants(u)
    ]


def remove_tenant(admin: KeycloakAdmin, realm: str, tenant: str) -> dict:
    """Everything of the tenant in the shared realm: its directory component
    (with the people it imported), identity providers, groups, clients and
    people - except people still in another tenant, who lose only this one."""
    admin.change_current_realm(realm)
    parent = directory.realm_id(admin, realm)
    for component in admin.get_components(query={"parent": parent, "type": directory.STORAGE_TYPE}):
        if component.get("name") == naming.directory_component_name(tenant):
            admin.delete_component(component["id"])
    providers = [p["alias"] for p in admin.get_idps() if p["alias"].startswith(f"{tenant}-")]
    for alias in providers:
        admin.delete_idp(alias)
    try:
        admin.delete_group(admin.get_group_by_path(naming.group_root(tenant))["id"])
    except KeycloakError:
        pass
    clients = tenant_clients(admin, tenant)
    for client in clients:
        admin.delete_client(client["id"])
    deleted = kept = 0
    for user in tenant_people(admin, realm, tenant):
        remaining = [t for t in naming.user_tenants(user) if t != tenant]
        if remaining:
            attributes = dict(user.get("attributes") or {})
            attributes[naming.TENANT_ATTRIBUTE] = remaining
            admin.update_user(user["id"], payload={**user, "attributes": attributes})
            kept += 1
        else:
            admin.delete_user(user["id"])
            deleted += 1
    return {
        "clients": len(clients),
        "identity_providers": len(providers),
        "people_deleted": deleted,
        "people_kept": kept,
    }


def apply_identity(
    admin: KeycloakAdmin,
    identity: dict,
    *,
    keycloak_base_url: str,
    keycloak_public_base_url: str,
    apply_all: bool = False,
) -> dict:
    """Applies what a tenant's admins configured (its `GET
    /platform/identity`) to the shared realm and returns the report for its
    `POST /platform/identity/result` (P105-S44): the directory as the
    tenant's component, synced; each pending SAML provider applied or, when
    deleted, removed. Only what is pending or failed unless `apply_all`."""
    tenant, realm = identity["tenant"], identity["realm"]
    admin.change_current_realm(realm)
    settings = SimpleNamespace(
        keycloak_realm=realm,
        keycloak_tenant=tenant,
        keycloak_base_url=keycloak_base_url,
        keycloak_public_base_url=keycloak_public_base_url,
    )
    report: dict[str, Any] = {"saml": {}}
    wanted = identity["directory"]
    if apply_all or wanted.get("platform_state") in ("pending", "failed"):
        config = SimpleNamespace(**wanted)
        if not config.enabled and not config.component_id:
            report["directory"] = {"component_id": None, "group_mapper_id": None}
        else:
            try:
                directory.apply(
                    admin, realm, config, wanted.get("bind_password") or "", tenant=tenant
                )
                result: dict[str, Any] = {
                    "component_id": config.component_id,
                    "group_mapper_id": config.group_mapper_id,
                }
                if config.enabled:
                    result["sync"] = directory.sync(admin, realm, config, "full")
                report["directory"] = result
            except Exception as exc:  # noqa: BLE001 - reported to the tenant
                report["directory"] = {"error": _error(exc)}
    for item in identity["saml"]:
        alias, state = item["alias"], item.get("platform_state")
        if not apply_all and state not in ("pending", "failed", "delete"):
            continue
        try:
            if state == "delete":
                saml.remove(admin, alias, settings)
                report["saml"][alias] = {"removed": True}
            else:
                idp = SimpleNamespace(**item)
                idp.idp_entity_id = idp.sso_url = idp.imported_at = None
                saml.apply(admin, settings, idp)
                report["saml"][alias] = {"idp_entity_id": idp.idp_entity_id, "sso_url": idp.sso_url}
        except Exception as exc:  # noqa: BLE001 - reported to the tenant
            report["saml"][alias] = {"error": _error(exc)}
    return report


def set_directory_entry(
    admin: KeycloakAdmin,
    realm: str,
    tenant: str,
    *,
    display_name: str,
    user_ui_url: str | None,
    admin_ui_url: str | None,
    extra: dict[str, str] | None = None,
) -> None:
    """The tenant's public facts for the switcher of people in several
    tenants (P105-S47): name and UI addresses on its root group `/<tenant>`,
    which each tenant's auth-service reads for the tenants a person's token
    names."""
    admin.change_current_realm(realm)
    admin.create_group({"name": tenant}, skip_exists=True)
    group = admin.get_group_by_path(naming.group_root(tenant))
    attributes = dict(group.get("attributes") or {})
    attributes["og_display_name"] = [display_name]
    for key, value in (("og_user_ui_url", user_ui_url), ("og_admin_ui_url", admin_ui_url)):
        if value:
            attributes[key] = [value]
        else:
            attributes.pop(key, None)
    # P105-S50: a dedicated tenant's root group also says so, and names the
    # identity provider its people sign in through.
    for key, value in (extra or {}).items():
        attributes[key] = [value]
    admin.update_group(group["id"], {"name": group["name"], "attributes": attributes})


SUSPENDED = "og_suspended"


def set_suspended_mark(admin: KeycloakAdmin, realm: str, tenant: str, suspended: bool) -> None:
    """A suspended tenant's root group says so (P105-S52): the other tenants
    then admit none of its people as guests. Nothing to mark without a root
    group (a dedicated tenant before brokering)."""
    admin.change_current_realm(realm)
    try:
        group = admin.get_group_by_path(naming.group_root(tenant))
    except KeycloakError:
        return
    attributes = dict(group.get("attributes") or {})
    if suspended:
        attributes[SUSPENDED] = ["true"]
    else:
        attributes.pop(SUSPENDED, None)
    admin.update_group(group["id"], {"name": group["name"], "attributes": attributes})
