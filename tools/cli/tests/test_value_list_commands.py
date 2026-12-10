"""`dms value-list …` (P108-S2, ADR 0292)."""

import json

import httpx
from dms_cli.main import app

BASE = "/api/object-type-service/value-lists"
LIST = {
    "name": "Gemarkungen",
    "description": "",
    "updated_at": "2026-12-10T08:00:00Z",
    "updated_by": "admin",
    "used_by": ["Bauantrag"],
    "entries": [
        {"key": "001", "label": "Altstadt", "description": "", "sort_order": 0, "active": True},
        {"key": "002", "label": "Neustadt", "description": "", "sort_order": 1, "active": False},
    ],
}


def _recorder(mock_transport_factory, responses):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.raw_path.decode(), request.content))
        status, payload = responses.get((request.method, request.url.path), (200, LIST))
        return httpx.Response(status, json=payload)

    mock_transport_factory(handler)
    return calls


def test_show_lists_entries_and_users(cli_home, runner, logged_in, mock_transport_factory):
    _recorder(mock_transport_factory, {})
    result = runner.invoke(app, ["value-list", "show", "Gemarkungen"])
    assert result.exit_code == 0, result.output
    assert "Altstadt" in result.output and "Genutzt von: Bauantrag" in result.output


def test_create_with_csv_and_deactivate(
    cli_home, runner, logged_in, mock_transport_factory, tmp_path
):
    imported = {"created": 2, "updated": 0, "unchanged": 0, "errors": []}
    calls = _recorder(
        mock_transport_factory,
        {
            ("POST", BASE): (201, LIST),
            ("POST", f"{BASE}/Gemarkungen/import"): (200, imported),
            ("PUT", f"{BASE}/Gemarkungen/entries/002"): (200, LIST["entries"][1]),
        },
    )
    csv_file = tmp_path / "g.csv"
    csv_file.write_text("key;label\n001;Altstadt\n002;Neustadt\n", encoding="utf-8")
    created = runner.invoke(app, ["value-list", "create", "Gemarkungen", "--csv", str(csv_file)])
    assert created.exit_code == 0, created.output
    assert "2 neu" in created.output
    assert calls[1][0] == "POST" and calls[1][2].startswith(b"key;label")

    deactivated = runner.invoke(app, ["value-list", "deactivate", "Gemarkungen", "002"])
    assert deactivated.exit_code == 0, deactivated.output
    assert calls[-1][:2] == ("PUT", f"{BASE}/Gemarkungen/entries/002")
    assert json.loads(calls[-1][2]) == {"active": False}


def test_names_are_quoted_and_import_errors_fail(
    cli_home, runner, logged_in, mock_transport_factory, tmp_path
):
    bad = {
        "created": 0,
        "updated": 1,
        "unchanged": 0,
        "errors": ["Zeile 3: Ungültiger Schlüssel ''"],
    }
    calls = _recorder(mock_transport_factory, {("POST", f"{BASE}/Sach gebiete/import"): (200, bad)})
    csv_file = tmp_path / "s.csv"
    csv_file.write_text("key,label\nA,Bau\n,leer\n", encoding="utf-8")
    result = runner.invoke(app, ["value-list", "import", "Sach gebiete", str(csv_file)])
    assert result.exit_code == 1 and "1 Fehler" in result.output
    assert calls[0][1] == f"{BASE}/Sach%20gebiete/import"
