"""`dms platform tenant …` (P105-S45, ADR 0288): against fleet-management with
an operator token, not an installation's gateway."""

import json

import httpx
from dms_cli.commands import platform
from dms_cli.main import app

TENANT = {"id": "t3", "display_name": "Mandant t3", "status": "active", "installation_id": "i-1"}
BUNDLE = {
    "compose_env": "DMS_TENANT_ID=t3\n",
    "helm_values": {"keycloak": {"tenant": "t3"}},
    "kubernetes_secrets": [{"name": "t3-nats", "stringData": {"url": "nats://t3:x@n:4222"}}],
    "steps": ["scripts/platform/tenant-up.sh infra/platform/tenants/t3.env"],
}


def test_create_writes_the_bundle_and_needs_an_operator_token(runner, tmp_path, monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(
            (
                request.method,
                request.url.path,
                request.headers.get("authorization"),
                json.loads(request.content) if request.content else None,
            )
        )
        return httpx.Response(201, json={"tenant": TENANT, "bundle": BUNDLE})

    monkeypatch.setattr(platform, "TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.delenv("DMS_FLEET_OPERATOR_TOKEN", raising=False)
    refused = runner.invoke(app, ["platform", "tenant", "list"])
    assert refused.exit_code != 0

    monkeypatch.setenv("DMS_FLEET_OPERATOR_TOKEN", "op-token")
    template = tmp_path / "vorlage.json"
    template.write_text('{"object_types": []}')
    result = runner.invoke(
        app,
        [
            "--output", "json", "platform", "tenant", "create", "t3",
            "--name", "Mandant t3", "--gateway", "http://host:28009",
            "--component", "keycloak=shared", "--users", "50",
            "--template", str(template), "--compose-port-offset", "20000",
            "--bundle-dir", str(tmp_path / "b"),
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    method, path, auth, body = calls[-1]
    assert (method, path, auth) == ("POST", "/tenants", "Bearer op-token")
    assert body["components"] == {"keycloak": "shared"} and body["quotas"]["users"] == 50
    assert body["template"] == {"object_types": []}
    assert (tmp_path / "b" / "t3.env").read_text() == "DMS_TENANT_ID=t3\n"
    secrets = json.loads((tmp_path / "b" / "t3-secrets.json").read_text())
    assert secrets["kind"] == "List" and secrets["items"][0]["metadata"]["name"] == "t3-nats"
    assert oct((tmp_path / "b" / "t3-secrets.json").stat().st_mode)[-3:] == "600"
    assert json.loads(result.output)["steps"] == BUNDLE["steps"]


def test_the_lifecycle_commands_call_fleet(runner, monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, dict(request.url.params)))
        return httpx.Response(200, json=TENANT)

    monkeypatch.setattr(platform, "TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.setenv("DMS_FLEET_OPERATOR_TOKEN", "op-token")
    for command in (
        ["suspend", "t3"], ["resume", "t3"], ["identity-apply", "t3", "--all"],
        ["template-apply", "t3"], ["delete", "t3"], ["delete-approve", "t3"],
    ):  # fmt: skip
        assert runner.invoke(app, ["platform", "tenant", *command]).exit_code == 0
    assert [(m, p) for m, p, _ in calls] == [
        ("POST", "/tenants/t3/suspend"),
        ("POST", "/tenants/t3/resume"),
        ("POST", "/tenants/t3/identity/apply"),
        ("POST", "/tenants/t3/template/apply"),
        ("POST", "/tenants/t3/deletion"),
        ("POST", "/tenants/t3/deletion/approve"),
    ]
    assert calls[2][2] == {"all": "true"}


def test_a_component_must_be_named_properly(runner, monkeypatch):
    monkeypatch.setenv("DMS_FLEET_OPERATOR_TOKEN", "op-token")
    result = runner.invoke(
        app,
        ["platform", "tenant", "create", "t3", "--name", "x", "--gateway", "g",
         "--component", "keycloak=halb"],
    )  # fmt: skip
    assert result.exit_code != 0


def test_user_join_and_tenants(cli_home, runner, logged_in, mock_transport_factory):
    """`dms user join` / `dms user tenants` (P105-S47) go to the installation."""
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(
            (
                request.method,
                request.url.path,
                json.loads(request.content) if request.content else None,
            )
        )
        if request.url.path.endswith("/me/tenants"):
            return httpx.Response(
                200, json=[{"id": "t2", "display_name": "Kreis Nord", "current": True}]
            )
        return httpx.Response(200, json={"id": "u3", "username": "bert", "email": "b@x"})

    mock_transport_factory(handler)
    joined = runner.invoke(app, ["user", "join", "--username", "bert", "--email", "b@x"])
    assert joined.exit_code == 0, joined.output
    assert calls[0] == (
        "POST",
        "/api/auth-service/users/join",
        {"username": "bert", "email": "b@x"},
    )
    listed = runner.invoke(app, ["user", "tenants"])
    assert listed.exit_code == 0 and "Kreis Nord" in listed.output


def test_share_relay_calls_fleet(runner, monkeypatch):
    """P105-S49: relaying share notices now."""
    paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append((request.method, request.url.path))
        return httpx.Response(200, json={"collected": 1, "delivered": 1, "errors": []})

    monkeypatch.setattr(platform, "TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.setenv("DMS_FLEET_OPERATOR_TOKEN", "op-token")
    result = runner.invoke(app, ["platform", "share-relay"])
    assert result.exit_code == 0, result.output
    assert paths == [("POST", "/share-notices/relay")]


def test_broker_apply_calls_fleet(runner, monkeypatch):
    """P105-S50: brokering with a tenant's own Keycloak."""
    paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append((request.method, request.url.path))
        return httpx.Response(200, json={**TENANT, "identity_result": {"brokering": {}}})

    monkeypatch.setattr(platform, "TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.setenv("DMS_FLEET_OPERATOR_TOKEN", "op-token")
    result = runner.invoke(app, ["platform", "tenant", "broker-apply", "t4"])
    assert result.exit_code == 0, result.output
    assert paths == [("POST", "/tenants/t4/brokering/apply")]
