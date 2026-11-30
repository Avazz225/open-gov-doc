"""`dms mailbox …` with a Microsoft 365 mailbox (P103-S1, ADR 0161 addendum)."""

import json

import httpx
from dms_cli.main import app

BASE = "/api/mail-connector"
GRAPH = {
    "id": "m365",
    "name": "Poststelle M365",
    "kind": "central",
    "inbound_protocol": "graph",
    "graph_tenant_id": "tenant-1",
    "graph_client_id": "client-1",
    "graph_mailbox": "poststelle@contoso.test",
    "password": "geheim",
}


def test_graph_mailbox_from_a_file(cli_home, runner, logged_in, mock_transport_factory, tmp_path):
    calls = []
    out = {k: v for k, v in GRAPH.items() if k != "password"} | {
        "host": None,
        "enabled": True,
        "last_poll_ok": None,
        "message_count": 0,
        "has_password": True,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body))
        if request.url.path == f"{BASE}/mailbox-config/test":
            return httpx.Response(200, json={"ok": True, "error": None})
        if request.method == "POST":
            return httpx.Response(201, json=out)
        return httpx.Response(200, json=[out])

    mock_transport_factory(handler)
    file = tmp_path / "m365.json"
    file.write_text(json.dumps(GRAPH), encoding="utf-8")

    tested = runner.invoke(app, ["mailbox", "test", str(file)])
    assert tested.exit_code == 0, tested.output
    created = runner.invoke(app, ["mailbox", "create", str(file)])
    assert created.exit_code == 0, created.output
    assert calls[1][2]["inbound_protocol"] == "graph" and calls[1][2]["password"] == "geheim"

    listed = runner.invoke(app, ["mailbox", "list"])
    assert listed.exit_code == 0, listed.output
    assert "poststelle@contoso.test" in listed.output and "graph" in listed.output
