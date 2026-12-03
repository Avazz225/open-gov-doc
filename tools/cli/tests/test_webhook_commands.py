"""`dms webhook …` (P105-S33, ADR 0287 Decision 4)."""

import json

import httpx
from dms_cli.main import app

BASE = "/api/integration-service/webhooks"
SUB = {
    "id": "whsub_1",
    "owner_principal": "sa-1",
    "description": "Bauamt",
    "url": "https://fv.example/hook",
    "event_types": ["document.created"],
    "active": True,
    "pending_deliveries": 0,
    "last_delivery_status": None,
}
DELIVERY = {
    "id": "msg_1",
    "event_type": "document.created",
    "status": "failed",
    "attempts": 8,
    "last_status_code": 503,
    "last_error": None,
    "created_at": "2026-12-03T07:00:00Z",
}


def test_create_shows_the_secret_once_and_sends_scope(
    cli_home, runner, logged_in, mock_transport_factory
):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body, dict(request.url.params)))
        if request.method == "POST" and request.url.path == f"{BASE}/subscriptions":
            return httpx.Response(201, json={**SUB, "secret": "whsec_geheim"})
        return httpx.Response(200, json=[SUB])

    mock_transport_factory(handler)
    created = runner.invoke(
        app,
        [
            "webhook",
            "create",
            "--url",
            "https://fv.example/hook",
            "--event",
            "document.created",
            "--event",
            "case.closed",
            "--folder",
            "akte-1",
            "--owner",
            "sa-1",
        ],
    )
    assert created.exit_code == 0, created.output
    assert "whsec_geheim" in created.output and "nur jetzt" in created.output
    assert calls[0][2] == {
        "url": "https://fv.example/hook",
        "event_types": ["document.created", "case.closed"],
        "description": "",
        "scope_folder_id": "akte-1",
        "owner_principal": "sa-1",
    }
    listed = runner.invoke(app, ["webhook", "list", "--owner", "sa-1"])
    assert listed.exit_code == 0 and "whsub_1" in listed.output
    assert calls[-1][3] == {"owner_principal": "sa-1"}


def test_update_rotate_test_log_redeliver_delete(
    cli_home, runner, logged_in, mock_transport_factory
):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body, dict(request.url.params)))
        path = request.url.path
        if request.method == "PATCH":
            return httpx.Response(200, json={**SUB, **body})
        if path.endswith("/secret"):
            return httpx.Response(
                200,
                json={"secret": "whsec_neu", "previous_secret_valid_until": "2026-12-04T07:00Z"},
            )
        if path.endswith("/test"):
            return httpx.Response(200, json={**DELIVERY, "status": "succeeded"})
        if path.endswith("/deliveries"):
            return httpx.Response(200, json={"items": [DELIVERY], "total": 1})
        if path.endswith("/redeliver"):
            return httpx.Response(200, json={**DELIVERY, "status": "pending"})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(200, json=SUB)

    mock_transport_factory(handler)
    resumed = runner.invoke(app, ["webhook", "update", "whsub_1", "--resume"])
    assert resumed.exit_code == 0, resumed.output
    assert calls[-1][:3] == ("PATCH", f"{BASE}/subscriptions/whsub_1", {"active": True})
    assert runner.invoke(app, ["webhook", "update", "whsub_1"]).exit_code != 0

    rotated = runner.invoke(app, ["webhook", "rotate-secret", "whsub_1"])
    assert "whsec_neu" in rotated.output and "2026-12-04" in rotated.output

    tested = runner.invoke(app, ["webhook", "test", "whsub_1"])
    assert tested.exit_code == 0 and "succeeded" in tested.output

    log = runner.invoke(app, ["webhook", "deliveries", "whsub_1", "--status", "failed"])
    assert log.exit_code == 0 and "msg_1" in log.output
    assert calls[-1][3] == {"status": "failed", "limit": "50"}

    again = runner.invoke(app, ["webhook", "redeliver", "msg_1"])
    assert again.exit_code == 0 and calls[-1][1] == f"{BASE}/deliveries/msg_1/redeliver"

    deleted = runner.invoke(app, ["webhook", "delete", "whsub_1", "--yes"])
    assert deleted.exit_code == 0 and "gelöscht" in deleted.output
