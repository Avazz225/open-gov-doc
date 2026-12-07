"""`dms reorg …` (P105-S61, ADR 0289 Decision 7)."""

import json

import httpx
from dms_cli.commands import reorg
from dms_cli.main import app

BASE = "/api/reorg-service"
COUNTS = {"folders": 3, "documents": 12, "cases": 2, "total": 17, "done": 0, "failed": 0,
          "skipped": 0, "planned": 17}  # fmt: skip


def _run(state: str, **extra) -> dict:
    run = {
        "id": "r1",
        "name": "Amt 61 an Amt 62",
        "state": state,
        "attribute": "Federführung",
        "renumber_on_conflict": True,
        "mapping": [{"source_folder_id": "f-61", "target_parent_id": "f-62", "value": "Amt 62"}],
        "problems": [],
        "counts": COUNTS,
        "progress_percent": 0,
        "copies_per_minute": None,
        "error": None,
    }
    run.update(extra)
    return run


def test_list_and_show(cli_home, runner, logged_in, mock_transport_factory):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"{BASE}/runs":
            return httpx.Response(200, json=[_run("planned")])
        return httpx.Response(200, json=_run("awaiting_approval"))

    mock_transport_factory(handler)
    listed = runner.invoke(app, ["reorg", "list"])
    assert listed.exit_code == 0, listed.output
    assert "Amt 61 an Amt 62" in listed.output and "Probelauf abgeschlossen" in listed.output

    shown = runner.invoke(app, ["reorg", "show", "r1"])
    assert shown.exit_code == 0, shown.output
    assert "Vier-Augen-Prinzip" in shown.output
    assert "Akten/Ordner: 3, Dokumente: 12, Vorgänge: 2" in shown.output


def test_create_from_csv_and_json(cli_home, runner, logged_in, mock_transport_factory, tmp_path):
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.path == f"{BASE}/runs"
        bodies.append(json.loads(request.content))
        return httpx.Response(201, json=_run("draft"))

    mock_transport_factory(handler)
    csv_file = tmp_path / "mapping.csv"
    csv_file.write_text(
        "source_folder_id,target_parent_id,value\nf-61,f-62,Amt 62\nf-70,,Amt 70\n,,\n",
        encoding="utf-8",
    )
    result = runner.invoke(
        app, ["reorg", "create", "Neuordnung", "--mapping", str(csv_file), "--no-renumber"]
    )
    assert result.exit_code == 0, result.output
    assert "Lauf angelegt: r1 (2 Zuordnung(en))" in result.output
    assert bodies[0] == {
        "name": "Neuordnung",
        "attribute": "Federführung",
        "renumber_on_conflict": False,
        "mapping": [
            {"source_folder_id": "f-61", "target_parent_id": "f-62", "value": "Amt 62"},
            {"source_folder_id": "f-70", "target_parent_id": None, "value": "Amt 70"},
        ],
    }

    json_file = tmp_path / "mapping.json"
    json_file.write_text(json.dumps([{"source_folder_id": "f-1", "target_parent_id": "f-2"}]))
    result = runner.invoke(
        app,
        ["reorg", "create", "X", "--mapping", str(json_file), "--attribute", "Zuständigkeit"],
    )
    assert result.exit_code == 0, result.output
    assert bodies[1]["attribute"] == "Zuständigkeit"
    assert bodies[1]["renumber_on_conflict"] is True
    assert bodies[1]["mapping"] == [
        {"source_folder_id": "f-1", "target_parent_id": "f-2", "value": None}
    ]


def test_create_refuses_a_row_without_change(cli_home, runner, logged_in, tmp_path):
    csv_file = tmp_path / "mapping.csv"
    csv_file.write_text("source_folder_id,target_parent_id,value\nf-61,,\n", encoding="utf-8")
    result = runner.invoke(app, ["reorg", "create", "X", "--mapping", str(csv_file)])
    assert result.exit_code == 2
    assert "Zeile 1" in result.output


def test_plan_wait_polls_until_planned(
    cli_home, runner, logged_in, mock_transport_factory, monkeypatch
):
    monkeypatch.setattr(reorg, "_sleep", lambda _s: None)
    gets = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            assert request.url.path == f"{BASE}/runs/r1/plan"
            return httpx.Response(202, json=_run("planning"))
        gets.append(request.url.path)
        if len(gets) < 2:
            return httpx.Response(200, json=_run("planning"))
        return httpx.Response(
            200,
            json=_run(
                "planned", problems=[{"source_folder_id": "f-99", "reason": "nicht gefunden"}]
            ),
        )

    mock_transport_factory(handler)
    result = runner.invoke(app, ["reorg", "plan", "r1", "--wait"])
    assert result.exit_code == 0, result.output
    assert len(gets) == 2
    assert "Probelauf abgeschlossen" in result.output
    assert "Problem: Quellordner f-99: nicht gefunden" in result.output


def test_plan_failed_exits_1(cli_home, runner, logged_in, mock_transport_factory, monkeypatch):
    monkeypatch.setattr(reorg, "_sleep", lambda _s: None)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, json=_run("planning"))
        return httpx.Response(
            200, json=_run("plan_failed", error="folder-service nicht erreichbar")
        )

    mock_transport_factory(handler)
    result = runner.invoke(app, ["reorg", "plan", "r1", "--wait"])
    assert result.exit_code == 1
    assert "Probelauf fehlgeschlagen" in result.output


def test_start_awaiting_approval(cli_home, runner, logged_in, mock_transport_factory):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"{BASE}/runs/r1/start"
        return httpx.Response(200, json=_run("awaiting_approval", approval_request_id="a1"))

    mock_transport_factory(handler)
    result = runner.invoke(app, ["reorg", "start", "r1", "--wait"])
    assert result.exit_code == 0, result.output
    assert "wartet auf Freigabe durch eine zweite Person" in result.output


def test_start_wait_shows_progress_and_exits_1_on_errors(
    cli_home, runner, logged_in, mock_transport_factory, monkeypatch
):
    monkeypatch.setattr(reorg, "_sleep", lambda _s: None)
    states = iter(
        [
            _run("running", progress_percent=50, copies_per_minute=120.0,
                 counts={**COUNTS, "done": 8, "failed": 1, "planned": 8}),
            _run("completed_with_errors", progress_percent=100,
                 counts={**COUNTS, "done": 16, "failed": 1, "planned": 0}),
        ]
    )  # fmt: skip

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json=_run("queued"))
        return httpx.Response(200, json=next(states))

    mock_transport_factory(handler)
    result = runner.invoke(app, ["reorg", "start", "r1", "--wait"])
    assert result.exit_code == 1, result.output
    assert "Fortschritt: 50 % - 8 erledigt, 1 fehlgeschlagen" in result.output
    assert "120 pro Minute" in result.output
    assert "abgeschlossen mit Fehlern" in result.output


def test_pause_items_report_delete(cli_home, runner, logged_in, mock_transport_factory):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, dict(request.url.params)))
        path = request.url.path
        if path.endswith("/pause"):
            return httpx.Response(200, json=_run("paused"))
        if path.endswith("/items"):
            return httpx.Response(
                200,
                json={"total": 1, "items": [{
                    "id": "i1", "kind": "document", "object_id": "d-2", "label": "Bescheid.pdf",
                    "source_folder_id": "f-61", "new_parent_id": None, "value": "Amt 62",
                    "state": "failed", "result": None, "error": "keine Schreibberechtigung",
                    "updated_at": None}]},
            )  # fmt: skip
        if path.endswith("/report"):
            return httpx.Response(
                200,
                json={
                    "run": _run("completed_with_errors"),
                    "by_kind": {
                        "folder": {"done": 3, "failed": 0, "skipped": 0, "planned": 0},
                        "document": {"done": 11, "failed": 1, "skipped": 0, "planned": 0},
                    },
                    "renumbered": [
                        {"document_id": "d-1", "before": "61-2026-001", "after": "62-2026-014"}
                    ],
                    "errors": [
                        {
                            "kind": "document",
                            "object_id": "d-2",
                            "error": "keine Schreibberechtigung",
                        }
                    ],
                },
            )
        return httpx.Response(204)

    mock_transport_factory(handler)
    paused = runner.invoke(app, ["reorg", "pause", "r1"])
    assert paused.exit_code == 0 and "pausiert" in paused.output

    items = runner.invoke(
        app, ["reorg", "items", "r1", "--kind", "document", "--state", "failed", "--limit", "10"]
    )
    assert items.exit_code == 0, items.output
    assert "Bescheid.pdf" in items.output and "keine Schreibberechtigung" in items.output
    assert seen[-1][2] == {"kind": "document", "state": "failed", "limit": "10", "offset": "0"}

    report = runner.invoke(app, ["reorg", "report", "r1"])
    assert report.exit_code == 1
    assert "d-1: 61-2026-001 -> 62-2026-014" in report.output
    assert "Dokument d-2: keine Schreibberechtigung" in report.output

    deleted = runner.invoke(app, ["reorg", "delete", "r1"])
    assert deleted.exit_code == 0 and "Lauf gelöscht." in deleted.output
    assert seen[-1][:2] == ("DELETE", f"{BASE}/runs/r1")


def test_json_output(cli_home, runner, logged_in, mock_transport_factory):
    mock_transport_factory(lambda request: httpx.Response(200, json=[_run("draft")]))
    result = runner.invoke(app, ["-o", "json", "reorg", "list"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)[0]["state"] == "draft"
