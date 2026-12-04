"""`dms share` (P105-S48)."""

import json

import httpx
from dms_cli.main import app


def test_share_create_list_revoke(cli_home, runner, logged_in, mock_transport_factory):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.url.query.decode()))
        if request.method == "POST":
            body = json.loads(request.content)
            assert body["role"] == "Bearbeiten" and body["resource_type"] == "case"
            return httpx.Response(201, json={"id": 4, **body})
        if request.method == "GET":
            return httpx.Response(200, json=[{"id": 4, "guest_username": "bert", "role": "Lesen"}])
        return httpx.Response(200, json={"id": 4, "revoked_at": "2026-12-04T10:00:00Z"})

    mock_transport_factory(handler)
    args = ["share", "create", "v-1", "--username", "bert", "--email", "b@x.test"]
    result = runner.invoke(app, [*args, "--type", "case", "--role", "Bearbeiten"])
    assert result.exit_code == 0, result.output
    assert runner.invoke(app, ["share", "list", "--all"]).exit_code == 0
    assert runner.invoke(app, ["share", "revoke", "4"]).exit_code == 0
    assert seen == [
        ("POST", "/api/auth-service/shares", ""),
        ("GET", "/api/auth-service/shares", "include_revoked=true"),
        ("DELETE", "/api/auth-service/shares/4", ""),
    ]
    refused = runner.invoke(app, [*args, "--role", "Vollzugriff"])
    assert refused.exit_code != 0
