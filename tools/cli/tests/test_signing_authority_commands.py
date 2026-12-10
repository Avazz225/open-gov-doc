"""`dms signing-authority …` (P109-S3, ADR 0293)."""

import json

import httpx
from dms_cli.main import app

BASE = "/api/permission-service"
RULE = {"id": "r1", "object_type_id": 9, "kinds": ["schlusszeichnen"], "principal_type": "role",
        "principal_name": "Amtsleitung", "reserved": True, "note": "", "created_by": "admin",
        "created_at": "2026-12-10T10:00:00Z"}  # fmt: skip


def test_list_add_remove_check(cli_home, runner, logged_in, mock_transport_factory):
    calls = []
    answers = {
        ("GET", f"{BASE}/signing-authority/rules"): [RULE],
        ("POST", f"{BASE}/signing-authority/rules"): RULE,
        ("DELETE", f"{BASE}/signing-authority/rules/r1"): None,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body, dict(request.url.params)))
        if request.url.path.endswith("/check"):
            allowed = request.url.params["principal_id"] == "leni"
            return httpx.Response(200, json={"allowed": allowed, "restricted": True,
                                             "missing": [] if allowed else [9],
                                             "reserved": [9]})  # fmt: skip
        payload = answers[(request.method, request.url.path)]
        return httpx.Response(204) if payload is None else httpx.Response(200, json=payload)

    mock_transport_factory(handler)
    listed = runner.invoke(app, ["signing-authority", "list"])
    assert listed.exit_code == 0 and "Amtsleitung" in listed.output and "Vorbehalt" in listed.output
    added = runner.invoke(
        app, ["signing-authority", "add", "--role", "Amtsleitung", "--type", "9", "--reserved",
              "--kind", "schlusszeichnen", "--kind", "billigen"],
    )  # fmt: skip
    assert added.exit_code == 0, added.output
    assert calls[-1][2] == {"object_type_id": 9, "kinds": ["schlusszeichnen", "billigen"],
                            "principal_type": "role", "principal_name": "Amtsleitung",
                            "reserved": True, "note": ""}  # fmt: skip
    assert runner.invoke(app, ["signing-authority", "add"]).exit_code != 0
    assert "entfernt" in runner.invoke(app, ["signing-authority", "remove", "r1"]).output
    ok = runner.invoke(app, ["signing-authority", "check", "leni", "--type", "9"])
    assert ok.exit_code == 0 and "i.A." in ok.output
    no = runner.invoke(app, ["signing-authority", "check", "sven", "--type", "9"])
    assert no.exit_code == 1 and "Zeichnungsvorbehalt" in no.output
