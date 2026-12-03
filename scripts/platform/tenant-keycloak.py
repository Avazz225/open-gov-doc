#!/usr/bin/env python3
"""Tenants on the platform's shared Keycloak realm (P105-S43, ADR 0288).

    scripts/platform/tenant-keycloak.py add infra/platform/tenants/t2.env
    scripts/platform/tenant-keycloak.py apply infra/platform/tenants/t2.env [--all]
    scripts/platform/tenant-keycloak.py kerberos on|off infra/platform/tenants/t2.env
    scripts/platform/tenant-keycloak.py remove infra/platform/tenants/t2.env

The tenants of a platform share one realm (KEYCLOAK_REALM in the tenant's env
file, `mandanten` in development; the platform installation keeps its own).
`add` - with the master realm's admin, which only the platform holds:
- the realm itself if missing, with the admin-only user attribute `og_tenant`,
  the login language and client-login events (auth-service's own bootstrap);
- the tenant's client KEYCLOAK_CLIENT_ID (secret AUTH_SERVICE_CLIENT_SECRET)
  with the audience and the `og_tenant` claim from the person's attribute;
- the tenant's service account `<tenant>-auth-admin`
  (KEYCLOAK_ADMIN_CLIENT_SECRET): user and client management in the realm,
  nothing realm-wide - the only Keycloak access the tenant's auth-service gets.
Safe to run again.

`apply` (P105-S44) applies what the tenant's admins configured for its
directory (AD/LDAP) and its SAML identity providers - which needs realm-wide
rights the tenant doesn't have. It fetches the settings through the tenant's
gateway (DMS_TENANT_GATEWAY_URL, key DMS_FLEET_AGENT_API_KEY from the tenant's
env file), applies them as the tenant's own (component
`og-doc-directory-<tenant>`, identity providers `<tenant>-<alias>`, groups below
`/<tenant>`, people tagged with the tenant), syncs the directory and reports
the result back. Only what is pending or failed, unless `--all`.

`kerberos on|off` switches Kerberos (SPNEGO) for the whole shared realm: it is
the realm's browser flow, so it affects every tenant's browser sign-in. Each
tenant's directory carries its own keytab.

`remove` deletes the tenant's clients (its own, its admin account, its
Fachverfahren clients), its directory component, identity providers and
groups, and its people: an account only in this tenant is deleted, one also
in another tenant loses only this tenant.

Environment: PLATFORM_KEYCLOAK_URL (default http://localhost:8080, the
platform's published port), PLATFORM_KEYCLOAK_ADMIN (default admin),
PLATFORM_KEYCLOAK_ADMIN_PASSWORD (required). Runs with the repository's .venv
(python-keycloak and auth-service's code)."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "auth-service" / "src"))

from types import SimpleNamespace  # noqa: E402

import httpx  # noqa: E402
from auth_service import bootstrap, directory, saml, tenancy  # noqa: E402
from auth_service.models import DirectoryConfig, SamlIdp  # noqa: E402
from keycloak import KeycloakAdmin  # noqa: E402
from keycloak.exceptions import KeycloakError  # noqa: E402

TENANT_ID = re.compile(r"^[a-z0-9-]+$")


def read_env(path: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in Path(path).read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def master_admin() -> KeycloakAdmin:
    password = os.environ.get("PLATFORM_KEYCLOAK_ADMIN_PASSWORD")
    if not password:
        sys.exit("PLATFORM_KEYCLOAK_ADMIN_PASSWORD is required")
    return KeycloakAdmin(
        server_url=os.environ.get("PLATFORM_KEYCLOAK_URL", "http://localhost:8080"),
        username=os.environ.get("PLATFORM_KEYCLOAK_ADMIN", "admin"),
        password=password,
        realm_name="master",
        user_realm_name="master",
    )


def tenant_settings(env_file: str) -> dict[str, str]:
    env = read_env(env_file)
    tenant = env.get("KEYCLOAK_TENANT", "")
    if not TENANT_ID.match(tenant):
        sys.exit(f"{env_file}: KEYCLOAK_TENANT missing or not a-z, 0-9, -")
    for key in (
        "KEYCLOAK_REALM",
        "KEYCLOAK_CLIENT_ID",
        "AUTH_SERVICE_CLIENT_SECRET",
        "KEYCLOAK_ADMIN_CLIENT_SECRET",
    ):
        if not env.get(key):
            sys.exit(f"{env_file}: {key} is required")
    if env.get("KEYCLOAK_ADMIN_CLIENT_ID", bootstrap.tenant_admin_client_id(tenant)) != (
        bootstrap.tenant_admin_client_id(tenant)
    ):
        sys.exit(f"{env_file}: KEYCLOAK_ADMIN_CLIENT_ID must be {tenant}-auth-admin")
    if env["KEYCLOAK_REALM"] in ("master", "dms"):
        sys.exit(f"{env_file}: tenants share their own realm, not {env['KEYCLOAK_REALM']!r}")
    return env


def add(env_file: str) -> None:
    env = tenant_settings(env_file)
    tenant, realm = env["KEYCLOAK_TENANT"], env["KEYCLOAK_REALM"]
    admin = master_admin()
    bootstrap.ensure_shared_realm(admin, realm)
    admin.change_current_realm(realm)
    client_id = env["KEYCLOAK_CLIENT_ID"]
    payload = bootstrap.tenant_client_payload(client_id, env["AUTH_SERVICE_CLIENT_SECRET"])
    payload["attributes"] = {tenancy.CLIENT_TENANT_ATTRIBUTE: tenant}
    admin.create_client(payload=payload, skip_exists=True)
    client_uuid = admin.get_client_id(client_id)
    client = admin.get_client(client_uuid)
    if (client.get("attributes") or {}).get(tenancy.CLIENT_TENANT_ATTRIBUTE) != tenant:
        sys.exit(f"client {client_id!r} exists and belongs to another tenant")
    if admin.get_client_secrets(client_uuid).get("value") != env["AUTH_SERVICE_CLIENT_SECRET"]:
        admin.update_client(
            client_uuid, payload={**client, "secret": env["AUTH_SERVICE_CLIENT_SECRET"]}
        )
    bootstrap.ensure_tenant_admin_account(
        admin, realm, tenant, secret=env["KEYCLOAK_ADMIN_CLIENT_SECRET"]
    )
    print(
        f"realm {realm}: client {client_id} and service account "
        f"{bootstrap.tenant_admin_client_id(tenant)} for tenant {tenant}"
    )


def _error(exc: Exception) -> str:
    if isinstance(exc, KeycloakError):
        body = exc.error_message
        if isinstance(body, bytes):
            body = body.decode(errors="replace")
        return f"Keycloak: {str(body)[:300]}"
    message = getattr(exc, "message", None) or str(exc)
    return message[:300]


def tenant_api(env: dict[str, str]) -> httpx.Client:
    url = env.get("DMS_TENANT_GATEWAY_URL")
    key = env.get("DMS_FLEET_AGENT_API_KEY")
    if not url or not key:
        sys.exit("the tenant's env file needs DMS_TENANT_GATEWAY_URL and DMS_FLEET_AGENT_API_KEY")
    return httpx.Client(
        base_url=f"{url.rstrip('/')}/api/auth-service",
        headers={"Authorization": f"Bearer {key}"},
        timeout=60.0,
    )


def apply(env_file: str, apply_all: bool = False) -> None:
    env = tenant_settings(env_file)
    tenant, realm = env["KEYCLOAK_TENANT"], env["KEYCLOAK_REALM"]
    api = tenant_api(env)
    response = api.get("/platform/identity")
    response.raise_for_status()
    identity = response.json()
    if identity["tenant"] != tenant or identity["realm"] != realm:
        sys.exit(f"the tenant answered as {identity['tenant']}/{identity['realm']}")
    admin = master_admin()
    admin.change_current_realm(realm)
    settings = SimpleNamespace(
        keycloak_realm=realm,
        keycloak_tenant=tenant,
        keycloak_base_url=os.environ.get("PLATFORM_KEYCLOAK_URL", "http://localhost:8080"),
        keycloak_public_base_url=env.get("KEYCLOAK_PUBLIC_URL")
        or f"http://localhost:{env.get('KEYCLOAK_PORT', '8080')}",
    )
    report: dict = {"saml": {}}

    wanted = identity["directory"]
    if apply_all or wanted.get("platform_state") in ("pending", "failed"):
        config = DirectoryConfig(
            **{f: wanted[f] for f in directory.FIELDS},
            component_id=wanted.get("component_id"),
            group_mapper_id=wanted.get("group_mapper_id"),
        )
        if not config.enabled and not config.component_id:
            report["directory"] = {"component_id": None, "group_mapper_id": None}
        else:
            try:
                directory.apply(admin, realm, config, wanted["bind_password"] or "", tenant=tenant)
                result = {
                    "component_id": config.component_id,
                    "group_mapper_id": config.group_mapper_id,
                }
                if config.enabled:
                    result["sync"] = directory.sync(admin, realm, config, "full")
                report["directory"] = result
            except Exception as exc:  # noqa: BLE001 - reported to the tenant
                report["directory"] = {"error": _error(exc)}
        print(f"directory: {report['directory'].get('error') or 'applied'}")

    for item in identity["saml"]:
        alias, state = item["alias"], item.get("platform_state")
        if not apply_all and state not in ("pending", "failed", "delete"):
            continue
        try:
            if state == "delete":
                saml.remove(admin, alias, settings)
                report["saml"][alias] = {"removed": True}
            else:
                idp = SamlIdp(alias=alias, **{f: item[f] for f in saml.FIELDS})
                saml.apply(admin, settings, idp)
                report["saml"][alias] = {"idp_entity_id": idp.idp_entity_id, "sso_url": idp.sso_url}
        except Exception as exc:  # noqa: BLE001 - reported to the tenant
            report["saml"][alias] = {"error": _error(exc)}
        print(f"saml {alias}: {report['saml'][alias].get('error') or 'applied'}")

    api.post("/platform/identity/result", json=report).raise_for_status()
    print(f"tenant {tenant}: result reported")


def kerberos(switch: str, env_file: str) -> None:
    env = tenant_settings(env_file)
    admin = master_admin()
    realm = env["KEYCLOAK_REALM"]
    admin.change_current_realm(realm)
    if switch == "on":
        bootstrap.ensure_spnego_browser_flow(admin, realm)
    else:
        bootstrap.reset_browser_flow(admin, realm)
    print(f"realm {realm}: Kerberos {switch} for every tenant")


def remove(env_file: str) -> None:
    env = tenant_settings(env_file)
    tenant, realm = env["KEYCLOAK_TENANT"], env["KEYCLOAK_REALM"]
    admin = master_admin()
    admin.change_current_realm(realm)
    parent = directory.realm_id(admin, realm)
    for component in admin.get_components(query={"parent": parent, "type": directory.STORAGE_TYPE}):
        if component.get("name") == tenancy.directory_component_name(tenant):
            admin.delete_component(component["id"])
    for provider in admin.get_idps():
        if provider["alias"].startswith(f"{tenant}-"):
            admin.delete_idp(provider["alias"])
    try:
        root = admin.get_group_by_path(tenancy.group_root(tenant))
        admin.delete_group(root["id"])
    except KeycloakError:
        pass
    clients = [
        c
        for c in admin.get_clients()
        if (c.get("attributes") or {}).get(tenancy.CLIENT_TENANT_ATTRIBUTE) == tenant
    ]
    for client in clients:
        admin.delete_client(client["id"])
    deleted = kept = 0
    for user in admin.get_users({"q": f"{tenancy.TENANT_ATTRIBUTE}:{tenant}"}):
        tenants = tenancy.user_tenants(user)
        if tenant not in tenants:
            continue
        remaining = [t for t in tenants if t != tenant]
        if remaining:
            attributes = dict(user.get("attributes") or {})
            attributes[tenancy.TENANT_ATTRIBUTE] = remaining
            admin.update_user(user["id"], payload={**user, "attributes": attributes})
            kept += 1
        else:
            admin.delete_user(user["id"])
            deleted += 1
    print(
        f"realm {realm}: {len(clients)} clients of tenant {tenant} removed, "
        f"{deleted} accounts deleted, {kept} kept for their other tenants"
    )


def main() -> None:
    args = sys.argv[1:]
    if len(args) == 2 and args[0] in ("add", "remove"):
        (add if args[0] == "add" else remove)(args[1])
    elif args[:1] == ["apply"] and len(args) in (2, 3):
        apply(args[1], apply_all=args[2:] == ["--all"])
    elif len(args) == 3 and args[0] == "kerberos" and args[1] in ("on", "off"):
        kerberos(args[1], args[2])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
