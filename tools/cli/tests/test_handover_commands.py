"""`dms handover …` (P107-S2, ADR 0291)."""

import json

import httpx
from dms_cli.main import app

BASE = "/api/integration-service/handover"
TARGET = {
    "id": "t-1",
    "name": "Bauamt",
    "description": "",
    "transport": "http",
    "url": "https://fv.example/eingang",
    "exchange_path": None,
    "allowed_object_type_ids": [],
    "allowed_folder_ids": [],
    "allowed_roles": ["sachbearbeitung"],
    "active": True,
    "signed": True,
}
TRANSFER = {
    "id": "x-1",
    "target_name": "Bauamt",
    "context_kind": "case",
    "context_name": "Baugenehmigung",
    "status": "failed",
    "attempts": 1,
    "requested_by": "u-1",
    "created_at": "2026-12-10T07:00:00Z",
}


def _recorder(mock_transport_factory, responses):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body, dict(request.url.params)))
        status, payload = responses.get((request.method, request.url.path), (200, [TARGET]))
        return httpx.Response(status, json=payload)

    mock_transport_factory(handler)
    return calls


def test_create_shows_the_secret_once_and_sends_restrictions(
    cli_home, runner, logged_in, mock_transport_factory
):
    calls = _recorder(
        mock_transport_factory,
        {("POST", f"{BASE}/targets"): (201, {**TARGET, "secret": "whsec_geheim"})},
    )
    result = runner.invoke(
        app,
        [
            "handover", "targets", "create", "--name", "Bauamt", "--transport", "http",
            "--url", "https://fv.example/eingang", "--role", "sachbearbeitung",
            "--object-type", "7",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert "whsec_geheim" in result.output and "nur jetzt" in result.output
    method, path, body, _ = calls[0]
    assert (method, path) == ("POST", f"{BASE}/targets")
    assert body["allowed_roles"] == ["sachbearbeitung"] and body["allowed_object_type_ids"] == [7]
    assert "allowed_folder_ids" not in body and body["active"] is True


def test_list_update_rotate_and_delete(cli_home, runner, logged_in, mock_transport_factory):
    calls = _recorder(
        mock_transport_factory,
        {
            ("PATCH", f"{BASE}/targets/t-1"): (200, TARGET),
            ("POST", f"{BASE}/targets/t-1/secret"): (200, {"secret": "whsec_neu"}),
            ("DELETE", f"{BASE}/targets/t-1"): (204, None),
        },
    )
    listed = runner.invoke(app, ["handover", "targets", "list"])
    assert listed.exit_code == 0 and "Bauamt" in listed.output, listed.output
    updated = runner.invoke(
        app, ["handover", "targets", "update", "t-1", "--clear-restrictions", "--deactivate"]
    )
    assert updated.exit_code == 0, updated.output
    assert calls[1][2] == {
        "allowed_object_type_ids": [],
        "allowed_folder_ids": [],
        "allowed_roles": [],
        "active": False,
    }
    assert runner.invoke(app, ["handover", "targets", "update", "t-1"]).exit_code != 0
    rotated = runner.invoke(app, ["handover", "targets", "rotate-secret", "t-1"])
    assert "whsec_neu" in rotated.output
    deleted = runner.invoke(app, ["handover", "targets", "delete", "t-1", "--yes"])
    assert deleted.exit_code == 0 and "gelöscht" in deleted.output
    assert calls[-1][:2] == ("DELETE", f"{BASE}/targets/t-1")


def test_transfers_list_start_and_retry(cli_home, runner, logged_in, mock_transport_factory):
    calls = _recorder(
        mock_transport_factory,
        {
            ("GET", f"{BASE}/transfers"): (200, {"items": [TRANSFER], "total": 1}),
            ("POST", f"{BASE}/transfers"): (202, {**TRANSFER, "status": "pending"}),
            ("POST", f"{BASE}/transfers/x-1/retry"): (202, {**TRANSFER, "status": "pending"}),
        },
    )
    listed = runner.invoke(app, ["handover", "transfers", "list", "--mine", "--status", "failed"])
    assert listed.exit_code == 0 and "Baugenehmigung" in listed.output, listed.output
    assert calls[0][3] == {"mine": "true", "status": "failed", "limit": "50"}
    started = runner.invoke(
        app,
        [
            "handover", "transfers", "start", "--target", "t-1", "--kind", "case",
            "--id", "case-1", "--pdf", "--note", "Zuständig: Bauamt",
        ],
    )  # fmt: skip
    assert started.exit_code == 0, started.output
    assert calls[1][2] == {
        "target_id": "t-1",
        "kind": "case",
        "id": "case-1",
        "include_original": True,
        "include_pdf": True,
        "include_metadata": True,
        "responsibility_note": "Zuständig: Bauamt",
    }
    retried = runner.invoke(app, ["handover", "transfers", "retry", "x-1"])
    assert retried.exit_code == 0 and calls[-1][:2] == ("POST", f"{BASE}/transfers/x-1/retry")
