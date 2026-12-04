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

import httpx  # noqa: E402
from auth_service import bootstrap  # noqa: E402
from dms_tenant_identity import tenant as identity_tenant  # noqa: E402
from keycloak import KeycloakAdmin  # noqa: E402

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
    try:
        identity_tenant.ensure_platform_client(
            admin, realm, tenant, env["KEYCLOAK_CLIENT_ID"], env["AUTH_SERVICE_CLIENT_SECRET"]
        )
    except ValueError as exc:
        sys.exit(str(exc))
    identity_tenant.ensure_tenant_admin_account(
        admin, realm, tenant, secret=env["KEYCLOAK_ADMIN_CLIENT_SECRET"]
    )
    identity_tenant.set_directory_entry(
        admin,
        realm,
        tenant,
        display_name=env.get("DMS_INSTALLATION_DISPLAY_NAME") or tenant,
        user_ui_url=env.get("USER_UI_PUBLIC_BASE_URL"),
        admin_ui_url=env.get("ADMIN_UI_PUBLIC_BASE_URL"),
    )
    print(
        f"realm {realm}: client {env['KEYCLOAK_CLIENT_ID']} and service account "
        f"{identity_tenant.tenant_admin_client_id(tenant)} for tenant {tenant}"
    )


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
    report = identity_tenant.apply_identity(
        master_admin(),
        identity,
        keycloak_base_url=os.environ.get("PLATFORM_KEYCLOAK_URL", "http://localhost:8080"),
        keycloak_public_base_url=env.get("KEYCLOAK_PUBLIC_URL")
        or f"http://localhost:{env.get('KEYCLOAK_PORT', '8080')}",
        apply_all=apply_all,
    )
    if "directory" in report:
        print(f"directory: {report['directory'].get('error') or 'applied'}")
    for alias, result in report["saml"].items():
        outcome = result.get("error") or ("removed" if result.get("removed") else "applied")
        print(f"saml {alias}: {outcome}")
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
    result = identity_tenant.remove_tenant(master_admin(), realm, tenant)
    print(
        f"realm {realm}: {result['clients']} clients and {result['identity_providers']} identity "
        f"providers of tenant {tenant} removed, {result['people_deleted']} accounts deleted, "
        f"{result['people_kept']} kept for their other tenants"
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
