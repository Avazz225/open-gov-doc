"""`dms search-index …` (P107-S1, ADR 0291)."""

import httpx
from dms_cli.main import app

RUN = {
    "id": "r1",
    "state": "running",
    "phase": "documents",
    "started_by": "ops",
    "created_at": "2026-12-10T08:00:00Z",
    "started_at": "2026-12-10T08:00:01Z",
    "finished_at": None,
    "documents_done": 120,
    "documents_failed": 0,
    "renditions_requested": 3,
    "references_done": 0,
    "error": None,
}


def test_rebuild_waits_until_done_and_status_lists(
    cli_home, runner, logged_in, mock_transport_factory
):
    calls = {"get": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/search-service/reindex"
        if request.method == "POST":
            return httpx.Response(202, json={**RUN, "state": "queued"})
        calls["get"] += 1
        state = "running" if calls["get"] < 2 else "completed"
        return httpx.Response(200, json=[{**RUN, "state": state, "phase": "references",
                                           "references_done": 9}])  # fmt: skip

    mock_transport_factory(handler)
    rebuilt = runner.invoke(app, ["search-index", "rebuild", "--wait", "--interval", "0"])
    assert rebuilt.exit_code == 0, rebuilt.output
    assert "fertig" in rebuilt.output and "Handakten-Verweise" in rebuilt.output
    status = runner.invoke(app, ["search-index", "status"])
    assert status.exit_code == 0 and "r1" in status.output


def test_a_failed_rebuild_exits_with_1(cli_home, runner, logged_in, mock_transport_factory):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, json={**RUN, "state": "queued"})
        return httpx.Response(200, json=[{**RUN, "state": "failed", "error": "ConnectError: x"}])

    mock_transport_factory(handler)
    failed = runner.invoke(app, ["search-index", "rebuild", "--wait", "--interval", "0"])
    assert failed.exit_code == 1
    assert "ConnectError: x" in failed.output
