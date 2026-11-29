"""`dms annotations …` (P102-S2, ADR 0275)."""

import json

import httpx
from dms_cli.main import app

PATH = "/api/document-service/documents/d1/annotations"
NOTE = {
    "id": "a1",
    "version_number": 2,
    "page": 3,
    "kind": "note",
    "visibility": "all",
    "author": "alice",
    "body": "Bitte prüfen",
    "quote": None,
    "resolved_at": None,
    "anchor_status": None,
    "replies": [
        {
            "id": "r1",
            "version_number": 2,
            "page": 3,
            "kind": "reply",
            "visibility": "all",
            "author": "bob",
            "body": "Erledigt",
            "quote": None,
            "resolved_at": None,
        }
    ],
}


class Recorder:
    def __init__(self, routes: dict):
        self.routes = routes
        self.calls: list[tuple[str, str, dict, object]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        key = f"{request.method} {request.url.path}"
        body = json.loads(request.content) if request.content else None
        self.calls.append((request.method, request.url.path, dict(request.url.params), body))
        status, payload = self.routes.get(key, (404, {"detail": f"no route {key}"}))
        return httpx.Response(status, json=payload)


def test_list_add_reply_take_over(cli_home, runner, logged_in, mock_transport_factory):
    recorder = Recorder(
        {
            f"GET {PATH}": (200, {"items": [NOTE], "can_share": True}),
            f"POST {PATH}": (201, {**NOTE, "replies": []}),
            f"POST {PATH}/a1/replies": (201, NOTE["replies"][0]),
            f"POST {PATH}/a1/take-over": (
                201,
                {**NOTE, "id": "a2", "version_number": 3, "anchor_status": "not_found"},
            ),
        }
    )
    mock_transport_factory(recorder)

    listed = runner.invoke(app, ["annotations", "list", "d1", "--state", "open"])
    assert listed.exit_code == 0, listed.output
    assert "Bitte prüfen" in listed.output and "reply" in listed.output
    assert recorder.calls[-1][2] == {"state": "open"}

    added = runner.invoke(
        app, ["annotations", "add", "d1", "Bitte prüfen", "--page", "3", "--visibility", "all"]
    )
    assert added.exit_code == 0, added.output
    body = recorder.calls[-1][3]
    assert body["kind"] == "note" and body["page"] == 3 and body["visibility"] == "all"

    replied = runner.invoke(app, ["annotations", "reply", "d1", "a1", "Erledigt"])
    assert replied.exit_code == 0 and recorder.calls[-1][3] == {"body": "Erledigt"}

    taken = runner.invoke(app, ["annotations", "take-over", "d1", "a1"])
    assert taken.exit_code == 0, taken.output
    assert "nicht gefunden" in taken.output and "Version 3" in taken.output
