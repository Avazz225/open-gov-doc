"""`dms directory …` (P105-S8, ADR 0284)."""

import json

import httpx
from dms_cli.main import app

BASE = "/api/auth-service/directory-config"
CURRENT = {
    "enabled": False,
    "connection_url": "ldaps://dc1.ogdoc.test",
    "vendor": "ad",
    "start_tls": False,
    "allow_insecure": False,
    "bind_dn": "svc-ogdoc@ogdoc.test",
    "has_bind_password": True,
    "users_dn": "OU=Users,DC=ogdoc,DC=test",
    "user_filter": None,
    "username_attribute": "sAMAccountName",
    "groups_enabled": True,
    "groups_dn": "OU=Groups,DC=ogdoc,DC=test",
    "group_filter": None,
    "full_sync_seconds": 86400,
    "changed_sync_seconds": 300,
    "configured": False,
    "updated_at": None,
    "updated_by": None,
}


def test_set_merges_the_file_into_the_current_configuration(
    cli_home, runner, logged_in, mock_transport_factory, tmp_path
):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body, dict(request.url.params)))
        if request.method == "GET":
            return httpx.Response(200, json=CURRENT)
        if request.url.path == f"{BASE}/test":
            return httpx.Response(204)
        if request.url.path == f"{BASE}/sync":
            return httpx.Response(200, json={"sync": {"mode": "full"}, "reconcile": None})
        return httpx.Response(
            200, json={"status": "applied", "config": {**CURRENT, "enabled": True}}
        )

    mock_transport_factory(handler)
    file = tmp_path / "dir.json"
    file.write_text(json.dumps({"enabled": True}), encoding="utf-8")

    result = runner.invoke(app, ["directory", "set", str(file)])
    assert result.exit_code == 0, result.output
    put = next(c for c in calls if c[0] == "PUT")
    # Only `enabled` changed; the rest is the current configuration, the
    # stored password is kept and read-only fields aren't sent back.
    assert put[2]["enabled"] is True
    assert put[2]["users_dn"] == CURRENT["users_dn"]
    assert put[2]["bind_password"] is None
    assert "has_bind_password" not in put[2] and "configured" not in put[2]

    tested = runner.invoke(app, ["directory", "test"])
    assert tested.exit_code == 0, tested.output
    assert "erfolgreich" in tested.output

    synced = runner.invoke(app, ["directory", "sync", "--full"])
    assert synced.exit_code == 0, synced.output
    assert calls[-1][3] == {"mode": "full"}


def test_set_reports_a_pending_approval(
    cli_home, runner, logged_in, mock_transport_factory, tmp_path
):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=CURRENT)
        return httpx.Response(
            200, json={"status": "pending_approval", "config": None, "approval_request_id": "r-7"}
        )

    mock_transport_factory(handler)
    file = tmp_path / "dir.json"
    file.write_text(json.dumps({"bind_password": "neu"}), encoding="utf-8")
    result = runner.invoke(app, ["directory", "set", str(file)])
    assert result.exit_code == 0, result.output
    assert "r-7" in result.output


def test_group_list_marks_directory_groups(cli_home, runner, logged_in, mock_transport_factory):
    groups = [
        {
            "id": "g1",
            "name": "Bauamt",
            "description": "Aus dem Verzeichnis",
            "is_org_unit": False,
            "source": "directory",
            "external_id": "J/x1",
            "in_directory": True,
            "created_at": "2026-12-01T00:00:00Z",
        }
    ]
    mock_transport_factory(lambda request: httpx.Response(200, json=groups))
    result = runner.invoke(app, ["group", "list"])
    assert result.exit_code == 0, result.output
    assert "directory" in result.output and "Bauamt" in result.output
