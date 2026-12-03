#!/usr/bin/env python3
"""Tenants on the platform's shared Keycloak realm (P105-S43, ADR 0288).

    scripts/platform/tenant-keycloak.py add infra/platform/tenants/t2.env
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

`remove` deletes the tenant's clients (its own, its admin account, its
Fachverfahren clients) and its people: an account only in this tenant is
deleted, one also in another tenant loses only this tenant.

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

from auth_service import bootstrap, tenancy  # noqa: E402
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


def remove(env_file: str) -> None:
    env = tenant_settings(env_file)
    tenant, realm = env["KEYCLOAK_TENANT"], env["KEYCLOAK_REALM"]
    admin = master_admin()
    admin.change_current_realm(realm)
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
    if len(sys.argv) == 3 and sys.argv[1] in ("add", "remove"):
        (add if sys.argv[1] == "add" else remove)(sys.argv[2])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
