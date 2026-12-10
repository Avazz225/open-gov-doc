"""Tenants of the platform (P105-S45, ADR 0288 Decision 4): the bundle, and the
API against a stand-in tenant installation, with the shared Keycloak's side
replaced by recorders (the live check runs against the real one)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.testclient import TestClient
from fleet_management_service import bundle, main
from fleet_management_service.main import app, settings

OPERATOR_KEY = "test-operator-key"
REAL_KEYCLOAK_ADMIN = main._keycloak_admin
REPO = Path(__file__).resolve().parents[3]


# --- the bundle --------------------------------------------------------------


def test_schemas_match_the_postgres_init_script():
    script = (REPO / "infra" / "postgres-init" / "002-service-roles.sh").read_text()
    listed = re.search(r"SCHEMAS=\(\n(.*?)\n\)", script, re.S).group(1).split()
    assert listed == bundle.SCHEMAS


def test_dev_ports_match_the_compose_defaults():
    """P108-S8: a tenant on the development platform gets every host port of
    the stack plus its offset - contact-service's (P108-S4) was missing, so
    a second tenant would have collided on it."""
    compose = (REPO / "infra" / "docker-compose.yml").read_text()
    defaults = {
        name: int(port) for name, port in re.findall(r"\$\{([A-Z0-9_]+_PORT):-(\d+)\}", compose)
    }
    # Keycloak's port has its own constant (only with a dedicated Keycloak).
    known = {**bundle.DEV_PORTS, "KEYCLOAK_PORT": bundle.KEYCLOAK_DEV_PORT}
    missing = {n: p for n, p in defaults.items() if known.get(n) != p}
    assert not missing, f"ports in Compose, not (or different) in DEV_PORTS: {missing}"


def test_compose_env_holds_the_tenants_settings_and_ports():
    passwords = bundle.generate_secrets("t3")
    env = bundle.compose_env("t3", "Mandant t3", passwords, realm="mandanten", port_offset=20000)
    values = dict(line.split("=", 1) for line in env.splitlines() if line and not line[0] == "#")
    assert values["DMS_TENANT_ID"] == "t3"
    assert values["KEYCLOAK_TENANT"] == "t3" and values["KEYCLOAK_CLIENT_ID"] == "t3-dms-api"
    assert values["POSTGRES_DB"] == "dms_t3" and values["POSTGRES_ROLE_PREFIX"] == "t3_"
    assert values["GATEWAY_SERVICE_PORT"] == "28009"
    assert values["DMS_TENANT_GATEWAY_URL"] == "http://localhost:28009"
    assert values["NATS_URL"] == f"nats://t3:{passwords['nats']}@nats:4222"
    assert values["DMS_FLEET_AGENT_API_KEY"] == passwords["platform_key"]
    assert all(f"POSTGRES_PASSWORD_{s.upper()}" in values for s in bundle.SCHEMAS)
    # Never the platform's own master admin.
    assert values["KEYCLOAK_ADMIN"] == "" and values["KEYCLOAK_ADMIN_PASSWORD"] == ""
    # The UIs talk to the tenant's gateway, which admits them (P105-S49).
    assert values["USER_UI_GATEWAY_BASE_URL"] == "http://localhost:28009"
    assert values["ADMIN_UI_GATEWAY_BASE_URL"] == "http://localhost:28009"
    assert '"http://localhost:23000"' in values["GATEWAY_SERVICE_CORS_ALLOWED_ORIGINS"]
    assert '"http://localhost:23001"' in values["GATEWAY_SERVICE_CORS_ALLOWED_ORIGINS"]


def test_helm_values_reference_secrets_and_keep_dedicated_components_bundled():
    passwords = bundle.generate_secrets("t3")
    platform = {
        "postgres_host": "pg",
        "nats_host": "nats",
        "s3_endpoint": "http://s3:9000",
        "keycloak_url": "http://kc:8080",
    }
    shared = dict.fromkeys(bundle.COMPONENTS, "shared")
    values, secrets_list = bundle.helm(
        "t3", "T3", passwords, shared, realm="mandanten", platform=platform
    )
    names = {s["name"] for s in secrets_list}
    assert values["postgresql"]["external"]["existingSecret"] in names
    assert set(values["postgresql"]["serviceExistingSecrets"].values()) <= names
    assert values["keycloak"]["tenant"] == "t3"
    assert values["keycloak"]["tenantAdminExistingSecret"] in names
    tenant_secret = next(s for s in secrets_list if s["name"] == "t3-keycloak-tenant")
    assert tenant_secret["stringData"]["platform-key"] == passwords["platform_key"]
    targets = json.loads(
        next(s for s in secrets_list if s["name"] == "t3-storage-targets")["stringData"]["targets"]
    )
    assert targets[0]["bucket"] == "t3-dms-storage"
    # P105-S57: the shared Keycloak also on its HTTPS port.
    ports = {c["name"]: c["ports"] for c in values["networkPolicy"]["sharedComponents"]}
    assert ports["keycloak"] == [8080, 8443]
    # A dedicated component isn't configured as external.
    mixed = {**shared, "nats": "dedicated", "keycloak": "dedicated"}
    values, secrets_list = bundle.helm(
        "t3", "T3", passwords, mixed, realm="mandanten", platform=platform
    )
    assert "nats" not in values and "keycloak" not in values
    # P105-S51: NetworkPolicies on; only the shared components are reachable.
    shared_names = [c["name"] for c in values["networkPolicy"]["sharedComponents"]]
    assert values["networkPolicy"]["enabled"] and shared_names == ["postgres", "s3"]
    assert values["postgresql"]["external"]["keycloakUsername"] == "t3_keycloak"
    # A dedicated Keycloak: install, then the brokering step (P105-S50).
    assert bundle.steps("t3", mixed, compose=False)[-2].startswith("kubectl apply")
    assert bundle.steps("t3", mixed, compose=False)[-1] == "dms platform tenant broker-apply t3"
    with_template = bundle.steps("t3", mixed, compose=False, template=True)
    assert with_template[-2:] == [
        "dms platform tenant template-apply t3",
        "dms platform tenant broker-apply t3",
    ]


# --- the API -----------------------------------------------------------------


class Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.people = 2

    def ensure_platform_client(self, admin, realm, tenant, client_id, secret):
        self.calls.append(("client", tenant, client_id))

    def ensure_tenant_admin_account(self, admin, realm, tenant, secret=None):
        self.calls.append(("admin-account", tenant))

    def set_directory_entry(self, admin, realm, tenant, **entry):
        self.calls.append(("entry", tenant, entry))

    def set_clients_enabled(self, admin, realm, tenant, enabled):
        self.calls.append(("enabled", tenant, enabled))
        return 3

    def set_suspended_mark(self, admin, realm, tenant, suspended):
        self.calls.append(("suspended-mark", tenant, suspended))

    def tenant_people(self, admin, realm, tenant):
        return [{"id": str(i)} for i in range(self.people)]

    def remove_tenant(self, admin, realm, tenant):
        self.calls.append(("remove", tenant))
        return {"clients": 2, "identity_providers": 0, "people_deleted": 2, "people_kept": 0}

    def apply_identity(self, admin, identity, **kwargs):
        self.calls.append(("apply", identity["tenant"], kwargs.get("apply_all")))
        return {"directory": {"component_id": "c1", "group_mapper_id": None}, "saml": {}}


def _stub(received: dict) -> FastAPI:
    stub = FastAPI()

    @stub.get("/api/auth-service/platform/identity")
    def _identity(authorization: str = Header(default="")) -> dict:
        received["identity_auth"] = authorization
        return {"tenant": "t3", "realm": "mandanten", "directory": {}, "saml": []}

    @stub.post("/api/auth-service/platform/identity/result", status_code=204)
    async def _result(request: Request) -> None:
        received["report"] = await request.json()

    @stub.post("/api/config-service/config/fleet-import")
    async def _import(request: Request) -> dict:
        received["template"] = await request.json()
        return {"status": "applied"}

    return stub


@pytest.fixture
def platform(engine, monkeypatch):
    recorder = Recorder()
    received: dict = {}
    for name in (
        "ensure_platform_client",
        "ensure_tenant_admin_account",
        "set_clients_enabled",
        "set_suspended_mark",
        "set_directory_entry",
        "tenant_people",
        "remove_tenant",
        "apply_identity",
    ):
        monkeypatch.setattr(main.tenant_identity, name, getattr(recorder, name))
    monkeypatch.setattr(
        main, "_keycloak_admin", lambda: SimpleNamespace(get_realm=lambda realm: {"realm": realm})
    )
    monkeypatch.setattr(settings, "platform_keycloak_url", "http://kc:8080")
    settings.fleet_operator_key = OPERATOR_KEY
    try:
        with TestClient(app, headers={"Authorization": f"Bearer {OPERATOR_KEY}"}) as client:
            app.state.agent_transport = httpx.ASGITransport(app=_stub(received))
            yield client, recorder, received
    finally:
        settings.fleet_operator_key = None


def _create(client, **overrides):
    payload = {
        "id": "t3",
        "display_name": "Mandant t3",
        "gateway_base_url": "http://tenant-t3",
        "quotas": {"users": 1},
        "template": {"object_types": []},
        "compose_port_offset": 20000,
        **overrides,
    }
    return client.post("/tenants", json=payload)


def test_create_returns_the_bundle_once_and_sets_up_keycloak(platform):
    client, recorder, _ = platform
    response = _create(client)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["tenant"]["status"] == "active" and body["tenant"]["has_template"]
    assert "KEYCLOAK_TENANT=t3" in body["bundle"]["compose_env"]
    assert body["bundle"]["kubernetes_secrets"]
    assert recorder.calls[:2] == [("client", "t3", "t3-dms-api"), ("admin-account", "t3")]
    # The switcher's entry (P105-S47), with the development platform's UI addresses.
    assert recorder.calls[2] == (
        "entry",
        "t3",
        {
            "display_name": "Mandant t3",
            "user_ui_url": "http://localhost:23000",
            "admin_ui_url": "http://localhost:23001",
        },
    )
    assert _create(client).status_code == 409
    # Nothing of the passwords is kept: the tenant record carries none.
    shown = client.get("/tenants/t3").json()
    assert "bundle" not in shown
    assert shown["usage"] == {"users": 2, "users_over_quota": True}
    assert [t["id"] for t in client.get("/tenants").json()] == ["t3"]


def test_a_tenant_with_a_dedicated_keycloak_needs_no_platform_keycloak(platform, monkeypatch):
    client, recorder, _ = platform
    monkeypatch.setattr(settings, "platform_keycloak_url", None)
    monkeypatch.setattr(main, "_keycloak_admin", REAL_KEYCLOAK_ADMIN)
    dedicated = {"postgres": "shared", "nats": "shared", "s3": "shared", "keycloak": "dedicated"}
    response = _create(client, components=dedicated, compose_port_offset=None)
    assert response.status_code == 201, response.text
    assert "keycloak" not in response.json()["bundle"]["helm_values"]
    assert recorder.calls == []


def test_suspend_resume_switch_the_tenants_clients(platform):
    client, recorder, _ = platform
    _create(client)
    assert client.post("/tenants/t3/resume").status_code == 409
    suspended = client.post("/tenants/t3/suspend").json()
    assert suspended["status"] == "suspended" and suspended["suspended_by"] == "bootstrap"
    assert client.post("/tenants/t3/resume").json()["status"] == "active"
    assert [c for c in recorder.calls if c[0] == "enabled"] == [
        ("enabled", "t3", False),
        ("enabled", "t3", True),
    ]
    # P105-S52: the other tenants admit none of its people as guests meanwhile.
    assert [c for c in recorder.calls if c[0] == "suspended-mark"] == [
        ("suspended-mark", "t3", True),
        ("suspended-mark", "t3", False),
    ]


def test_identity_and_template_reach_the_tenant(platform):
    client, recorder, received = platform
    created = _create(client).json()
    response = client.post("/tenants/t3/identity/apply")
    assert response.status_code == 200, response.text
    assert response.json()["identity_result"]["directory"]["component_id"] == "c1"
    assert received["report"]["directory"]["component_id"] == "c1"
    assert received["identity_auth"].startswith("Bearer ") and len(received["identity_auth"]) > 20
    assert ("apply", "t3", False) in recorder.calls
    assert created["tenant"]["template_applied_at"] is None
    applied = client.post("/tenants/t3/template/apply").json()
    assert applied["template_applied_at"] and received["template"] == {"object_types": []}


def test_deletion_needs_a_second_operator(platform):
    client, recorder, _ = platform
    _create(client)
    assert client.post("/tenants/t3/deletion/approve").status_code == 409  # nothing requested
    requested = client.post("/tenants/t3/deletion").json()
    assert requested["status"] == "deletion_requested"
    assert client.post("/tenants/t3/suspend").status_code == 409
    same = client.post("/tenants/t3/deletion/approve")
    assert same.status_code == 409 and "dieselbe Person" in same.json()["detail"]
    token = client.post("/operators", json={"name": "zweite", "is_admin": False}).json()["token"]
    approved = client.post(
        "/tenants/t3/deletion/approve", headers={"Authorization": f"Bearer {token}"}
    )
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["tenant"]["status"] == "deleted" and body["tenant"]["deleted_by"] == "zweite"
    assert body["tenant"]["installation_id"] is None
    assert body["keycloak"]["people_deleted"] == 2 and ("remove", "t3") in recorder.calls
    assert any("tenant-postgres.sh" in step and "--drop" in step for step in body["removal_steps"])
    assert client.get("/installations").json() == []


def test_cancel_returns_to_the_previous_state(platform):
    client, _, _ = platform
    _create(client)
    client.post("/tenants/t3/suspend")
    client.post("/tenants/t3/deletion")
    assert client.post("/tenants/t3/deletion/cancel").json()["status"] == "suspended"


def _relay_stub(state: dict) -> FastAPI:
    """Two tenants behind one stub, told apart by the gateway's host."""
    stub = FastAPI()

    @stub.get("/api/auth-service/platform/share-notices")
    def _pending(request: Request) -> dict:
        tenant = request.url.hostname.removeprefix("tenant-")
        return {"tenant": tenant, "notices": state["pending"].get(tenant, [])}

    @stub.post("/api/auth-service/platform/share-notices/inbox")
    async def _inbox(request: Request) -> dict:
        tenant = request.url.hostname.removeprefix("tenant-")
        if tenant in state["down"]:
            raise HTTPException(status_code=503, detail="down")
        body = await request.json()
        state["inbox"].setdefault(tenant, []).append(body)
        return {"received": len(body["notices"]), "changed": len(body["notices"])}

    @stub.post("/api/auth-service/platform/share-notices/ack")
    async def _ack(request: Request) -> dict:
        tenant = request.url.hostname.removeprefix("tenant-")
        state["acked"].setdefault(tenant, []).extend((await request.json())["items"])
        return {"acknowledged": 1}

    return stub


def test_share_notices_are_relayed_to_the_home_tenant(platform):
    """P105-S49: t2 shares with a person of t3; fleet-management carries the
    notice over, and acknowledges it only once t3 has it."""
    client, _, _ = platform
    _create(client, id="t2", gateway_base_url="http://tenant-t2", compose_port_offset=10000)
    _create(client, id="t3", gateway_base_url="http://tenant-t3")
    notice = {"share_id": 4, "kind": "created", "home_tenants": ["t3"], "resource_id": "a"}
    unknown_home = {"share_id": 5, "kind": "created", "home_tenants": ["t9"], "resource_id": "b"}
    state = {"pending": {"t2": [notice, unknown_home]}, "inbox": {}, "acked": {}, "down": {"t3"}}
    app.state.agent_transport = httpx.ASGITransport(app=_relay_stub(state))

    # t3 unreachable: nothing acknowledged but the notice for a tenant the
    # platform doesn't know.
    summary = client.post("/share-notices/relay").json()
    assert (summary["collected"], summary["delivered"]) == (2, 0)
    assert [e["step"] for e in summary["errors"]] == ["deliver"]
    assert state["acked"] == {"t2": [{"share_id": 5, "kind": "created"}]}

    state["down"].clear()
    state["acked"].clear()
    summary = client.post("/share-notices/relay").json()
    assert (summary["delivered"], summary["acknowledged"], summary["errors"]) == (1, 2, [])
    assert state["inbox"]["t3"] == [{"from_tenant": "t2", "notices": [notice]}]
    assert {"share_id": 4, "kind": "created"} in state["acked"]["t2"]
    # Only operators trigger it.
    assert client.post("/share-notices/relay", headers={"Authorization": "x"}).status_code == 403


def test_compose_env_for_a_tenant_with_its_own_keycloak():
    """P105-S50: a dedicated Keycloak on the development platform."""
    passwords = bundle.generate_secrets("t4")
    env = bundle.compose_env(
        "t4", "Zweckverband", passwords, realm="mandanten", port_offset=30000,
        keycloak_dedicated=True,
    )  # fmt: skip
    values = dict(line.split("=", 1) for line in env.splitlines() if line and not line[0] == "#")
    assert values["KEYCLOAK_DEDICATED"] == "true" and values["KEYCLOAK_TENANT"] == ""
    assert values["DMS_PLATFORM_TENANT"] == "t4" and values["KEYCLOAK_REALM"] == "dms"
    assert values["KEYCLOAK_PORT"] == "38080"
    assert values["KEYCLOAK_ADMIN_PASSWORD"] == passwords["keycloak_admin"]
    dedicated = {"postgres": "shared", "nats": "shared", "s3": "shared", "keycloak": "dedicated"}
    assert bundle.steps("t4", dedicated, compose=True)[-1] == "dms platform tenant broker-apply t4"


def _broker_stub(state: dict) -> FastAPI:
    stub = FastAPI()

    @stub.get("/api/auth-service/platform/broker")
    def _identity() -> dict:
        return {"tenant": "t4", "realm": "dms", "public_base_url": "http://localhost:38080"}

    @stub.post("/api/auth-service/platform/broker")
    async def _apply(request: Request) -> dict:
        state["applied"] = await request.json()
        return {"client_id": "platform-broker", "client_secret": "s2", "realm": "dms"}

    @stub.post("/api/auth-service/platform/tenant-directory")
    async def _directory(request: Request) -> dict:
        state.setdefault("directories", []).append((await request.json())["tenants"])
        return {"tenants": 1}

    @stub.get("/api/auth-service/platform/share-notices")
    def _pending() -> dict:
        return {"tenant": "t4", "notices": []}

    return stub


def test_brokering_with_a_tenants_own_keycloak(platform, monkeypatch):
    client, recorder, _ = platform
    dedicated = {"postgres": "shared", "nats": "shared", "s3": "shared", "keycloak": "dedicated"}
    created = _create(
        client, id="t4", display_name="Zweckverband", components=dedicated,
        gateway_base_url="http://tenant-t4", compose_port_offset=30000,
    )  # fmt: skip
    assert created.status_code == 201, created.text
    assert "KEYCLOAK_DEDICATED=true" in created.json()["bundle"]["compose_env"]
    state: dict = {}
    calls = []
    monkeypatch.setattr(
        main.broker,
        "ensure_broker_client",
        lambda admin, realm, tenant, redirect: calls.append(("client", tenant, redirect)) or "s1",
    )
    monkeypatch.setattr(
        main.broker,
        "apply_broker_idp",
        lambda admin, realm, tenant, **kw: calls.append(("idp", tenant, kw)),
    )
    app.state.agent_transport = httpx.ASGITransport(app=_broker_stub(state))
    response = client.post("/tenants/t4/brokering/apply")
    assert response.status_code == 200, response.text
    assert response.json()["identity_result"] == {
        "brokering": {"platform_idp": "t4-broker", "tenant_idp": "platform"}
    }
    entry = next(c for c in recorder.calls if c[0] == "entry" and c[1] == "t4")
    assert entry[2]["extra"] == {"og_keycloak": "dedicated", "og_broker_alias": "t4-broker"}
    assert calls[0] == (
        "client",
        "t4",
        "http://localhost:38080/realms/dms/broker/platform/endpoint",
    )
    assert (
        state["applied"]["client_id"] == "t4-broker" and state["applied"]["client_secret"] == "s1"
    )
    assert state["applied"]["redirect_uri"].endswith("/realms/mandanten/broker/t4-broker/endpoint")
    idp = calls[1][2]
    assert idp["client_secret"] == "s2" and idp["display_name"] == "Konto aus Zweckverband"
    assert idp["endpoints"]["authorization_url"].startswith("http://localhost:38080/realms/dms/")
    assert idp["endpoints"]["token_url"].startswith("http://t4-keycloak:8080/realms/dms/")
    assert [t["id"] for t in state["directories"][-1]] == ["t4"]
    # A shared-realm tenant has nothing to broker.
    _create(client, id="t3", gateway_base_url="http://tenant-t3")
    assert client.post("/tenants/t3/brokering/apply").status_code == 409
    # The relay hands the dedicated tenant the platform's tenants every run.
    state["directories"].clear()
    summary = client.post("/share-notices/relay").json()
    assert [t["id"] for t in state["directories"][0]] == ["t3", "t4"]
    assert [e for e in summary["errors"] if e["tenant"] == "t4"] == []
    # Deleting it removes its side in the shared realm too.
    client.post("/tenants/t4/deletion")
    second = client.post("/operators", json={"name": "zweite"}).json()["token"]
    approved = client.post(
        "/tenants/t4/deletion/approve", headers={"Authorization": f"Bearer {second}"}
    )
    assert approved.status_code == 200, approved.text
    assert ("remove", "t4") in recorder.calls
