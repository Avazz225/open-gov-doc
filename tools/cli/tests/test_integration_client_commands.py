"""`dms integration-client …` (P105-S28, ADR 0287)."""

import json

import httpx
from dms_cli.main import app

BASE = "/api/auth-service/integration-clients"
CLIENT = {
    "client_id": "fv-bauamt",
    "name": "Bauamt",
    "description": "",
    "enabled": True,
    "auth_method": "client_secret",
    "rate_limit": 1200,
    "principal_id": "sa-1",
    "certificate": None,
    "created_at": None,
    "last_used_at": None,
}


def test_create_shows_the_secret_once_then_rotate_set_and_delete(
    cli_home, runner, logged_in, mock_transport_factory, tmp_path
):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body))
        if request.method == "POST" and request.url.path == BASE:
            return httpx.Response(201, json={"client": CLIENT, "client_secret": "geheim-1"})
        if request.url.path.endswith("/secret"):
            return httpx.Response(200, json={"client_id": "fv-bauamt", "client_secret": "geheim-2"})
        if request.method == "DELETE":
            return httpx.Response(204)
        if request.method == "PATCH":
            return httpx.Response(200, json={**CLIENT, **body})
        return httpx.Response(200, json=[CLIENT])

    mock_transport_factory(handler)
    created = runner.invoke(
        app, ["integration-client", "create", "--name", "Bauamt", "--rate-limit", "300"]
    )
    assert created.exit_code == 0, created.output
    assert "geheim-1" in created.output and "nur jetzt" in created.output
    assert calls[0][2] == {"name": "Bauamt", "description": "", "rate_limit": 300}

    cert = tmp_path / "fv.pem"
    cert.write_text("-----BEGIN CERTIFICATE-----\nQUJD\n-----END CERTIFICATE-----\n")
    with_cert = runner.invoke(
        app, ["integration-client", "create", "--name", "X", "--certificate", str(cert)]
    )
    assert with_cert.exit_code == 0 and "BEGIN CERTIFICATE" in calls[-1][2]["certificate"]

    rotated = runner.invoke(app, ["integration-client", "rotate-secret", "fv-bauamt"])
    assert rotated.exit_code == 0 and "geheim-2" in rotated.output

    disabled = runner.invoke(app, ["integration-client", "set", "fv-bauamt", "--disable"])
    assert disabled.exit_code == 0, disabled.output
    assert calls[-1] == ("PATCH", f"{BASE}/fv-bauamt", {"enabled": False})

    listed = runner.invoke(app, ["integration-client", "list"])
    assert listed.exit_code == 0 and "fv-bauamt" in listed.output

    deleted = runner.invoke(app, ["integration-client", "delete", "fv-bauamt", "--yes"])
    assert deleted.exit_code == 0 and "gelöscht" in deleted.output
    assert calls[-1][:2] == ("DELETE", f"{BASE}/fv-bauamt")
