"""`dms import …` (P105-S2, ADR 0283)."""

import io
import json
import zipfile

import httpx
from dms_cli.main import app

BASE = "/api/import-service/runs"


def _run(state="queued", **extra):
    return {
        "id": "run-1",
        "name": "akten",
        "mode": "validate",
        "state": state,
        "source_kind": "upload",
        "target_folder_id": "f1",
        "created_at": "2026-11-30T10:00:00Z",
        "counts": {"documents": {"loaded": 2}, "folders": {"loaded": 1}},
        "error": None,
        **extra,
    }


def test_start_sends_a_local_directory_file_by_file(
    cli_home, runner, logged_in, mock_transport_factory, tmp_path
):
    (tmp_path / "akten" / "2019").mkdir(parents=True)
    (tmp_path / "akten" / "a.txt").write_bytes(b"A")
    (tmp_path / "akten" / "2019" / "b.txt").write_bytes(b"B")
    (tmp_path / "akten" / ".git").mkdir()
    (tmp_path / "akten" / ".git" / "config").write_bytes(b"nicht mitnehmen")
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, dict(request.url.params), request.content))
        if request.url.path == BASE:
            return httpx.Response(201, json=_run("created"))
        if request.url.path.endswith("/files"):
            return httpx.Response(200, json={"files": 1})
        return httpx.Response(200, json=_run())

    mock_transport_factory(handler)
    result = runner.invoke(
        app, ["import", "start", str(tmp_path / "akten"), "--target", "f1", "--system", "Altablage"]
    )
    assert result.exit_code == 0, result.output
    created = json.loads(calls[0][3])
    assert created == {
        "name": "akten",
        "source_kind": "upload",
        "source_path": None,
        "source_system": "Altablage",
        "target_folder_id": "f1",
        "mode": "validate",
    }
    sent = [(c[2]["path"], c[3]) for c in calls if c[1].endswith("/files")]
    assert sent == [("2019/b.txt", b"B"), ("a.txt", b"A")]
    assert calls[-1][:2] == ("POST", f"{BASE}/run-1/start")


def test_start_with_a_zip_or_a_server_path(
    cli_home, runner, logged_in, mock_transport_factory, tmp_path
):
    archive = tmp_path / "altablage.zip"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("a.txt", "A")
    archive.write_bytes(buffer.getvalue())
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.content))
        if request.url.path == BASE:
            return httpx.Response(201, json=_run("created"))
        if request.url.path.endswith("/zip"):
            return httpx.Response(200, json={"files": 1})
        return httpx.Response(200, json=_run(state="completed", mode="production"))

    mock_transport_factory(handler)
    result = runner.invoke(
        app, ["import", "start", str(archive), "--target", "f1", "--production", "--wait"]
    )
    assert result.exit_code == 0, result.output
    assert any(path.endswith("/run-1/zip") for _, path, _ in calls)
    assert json.loads(calls[0][2])["mode"] == "production"
    assert "completed: Dokumente loaded 2; Ordner loaded 1" in result.output

    calls.clear()
    result = runner.invoke(
        app, ["import", "start", "/srv/import/bauamt", "--server-path", "--target", "f1"]
    )
    assert result.exit_code == 0, result.output
    body = json.loads(calls[0][2])
    assert body["source_kind"] == "path" and body["source_path"] == "/srv/import/bauamt"
    assert [c[1] for c in calls] == [BASE, f"{BASE}/run-1/start"]


def test_load_report_and_a_failed_wait(
    cli_home, runner, logged_in, mock_transport_factory, tmp_path
):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.content))
        if request.url.path.endswith("/report"):
            if request.url.params.get("format") == "csv":
                return httpx.Response(200, content=b"kind;source_id\r\n")
            return httpx.Response(
                200,
                json={
                    "summary": {"versions": 3, "checksum_mismatches": 0},
                    "items": [
                        {"kind": "document", "path": "a.txt", "state": "loaded", "error": None},
                        {"kind": "document", "path": "b.txt", "state": "failed", "error": "503"},
                    ],
                },
            )
        return httpx.Response(200, json=_run(state="completed_with_errors", mode="production"))

    mock_transport_factory(handler)
    result = runner.invoke(app, ["import", "load", "run-1", "--wait"])
    assert result.exit_code == 1
    started = next(c for c in calls if c[1].endswith("/start"))
    assert json.loads(started[2]) == {"mode": "production"}

    result = runner.invoke(app, ["import", "report", "run-1"])
    assert result.exit_code == 0 and "1 Einträge mit Befund" in result.output
    assert "b.txt" in result.output and "a.txt" not in result.output.split("Befund")[1]

    out = tmp_path / "abgleich.csv"
    result = runner.invoke(app, ["import", "report", "run-1", "--csv", str(out)])
    assert result.exit_code == 0 and out.read_bytes() == b"kind;source_id\r\n"


def test_a_missing_local_source(cli_home, runner, logged_in, tmp_path):
    result = runner.invoke(app, ["import", "start", str(tmp_path / "fehlt"), "--target", "f1"])
    assert result.exit_code == 2


def test_test_runs_mappings_delta_and_discard(
    cli_home, runner, logged_in, mock_transport_factory, tmp_path
):
    mapping_file = tmp_path / "bauamt.json"
    mapping_file.write_text(json.dumps({"pass_through_users": True}), encoding="utf-8")
    calls = []
    saved = [{"id": "m-1", "name": "Bauamt"}]

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body))
        path = request.url.path
        if path == "/api/import-service/mappings":
            if request.method == "GET":
                return httpx.Response(200, json=saved)
            return httpx.Response(201, json={"id": "m-2", "name": body["name"]})
        if path.startswith("/api/import-service/mappings/"):
            return httpx.Response(200, json={"id": "m-1", "name": body["name"]})
        if path == BASE:
            return httpx.Response(201, json=_run("created"))
        if path.endswith("/discard"):
            return httpx.Response(200, json={"documents": 3, "folders": 2, "missing": 0})
        if path.endswith("/start"):
            return httpx.Response(
                200, json=_run("awaiting_approval", mode="production", approval_request_id="r-9")
            )
        return httpx.Response(200, json=_run("completed", mode="test"))

    mock_transport_factory(handler)
    args = ["import", "start", "/srv/import/bau", "--server-path", "--target", "f1"]
    result = runner.invoke(app, [*args, "--mode", "test", "--mapping", "Bauamt"])
    assert result.exit_code == 0, result.output
    created = next(c[2] for c in calls if c[1] == BASE)
    assert created["mode"] == "test" and created["mapping_id"] == "m-1"

    calls.clear()
    result = runner.invoke(app, [*args, "--mapping", str(mapping_file), "--delta-of", "run-0"])
    created = next(c[2] for c in calls if c[1] == BASE)
    assert created["mapping"] == {"pass_through_users": True}
    assert created["delta_of"] == "run-0"
    assert runner.invoke(app, [*args, "--mapping", "Fehlt"]).exit_code == 2
    assert runner.invoke(app, [*args[:-2], "--mode", "x"]).exit_code == 2

    # A test run with errors resumes as a test run.
    calls.clear()
    result = runner.invoke(app, ["import", "load", "run-1"])
    assert next(c[2] for c in calls if c[1].endswith("/start")) == {"mode": "test"}
    assert "awaiting_approval" in result.output

    result = runner.invoke(app, ["import", "discard", "run-1"])
    assert result.exit_code == 0 and "3 Dokumente, 2 Ordner" in result.output

    result = runner.invoke(app, ["import", "mapping", "save", "Bauamt", str(mapping_file)])
    assert result.exit_code == 0, result.output
    assert calls[-1][0] == "PUT" and calls[-1][1].endswith("/mappings/m-1")
    result = runner.invoke(app, ["import", "mapping", "save", "Neu", str(mapping_file)])
    assert calls[-1][0] == "POST" and "Neu gespeichert" in result.output


def test_cmis_connections_and_runs(cli_home, runner, logged_in, mock_transport_factory):
    calls = []
    saved = [{"id": "c-1", "name": "Altes DMS"}]

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body))
        path = request.url.path
        if path == "/api/import-service/connections":
            if request.method == "GET":
                return httpx.Response(200, json=saved)
            return httpx.Response(201, json={"id": "c-2", "name": body["name"]})
        if path.endswith("/test"):
            return httpx.Response(200, json={"repository_id": "A1", "capability_changes": "all"})
        if path == BASE:
            return httpx.Response(201, json=_run("created"))
        return httpx.Response(200, json=_run("queued", source_kind="cmis"))

    mock_transport_factory(handler)
    result = runner.invoke(
        app,
        [
            "import",
            "connection",
            "save",
            "Neu",
            "https://cmis.example/browser",
            "--username",
            "m",
            "--password-stdin",
        ],
        input="geheim\n",
    )
    assert result.exit_code == 0, result.output
    assert calls[-1][2]["password"] == "geheim" and calls[-1][0] == "POST"
    result = runner.invoke(app, ["import", "connection", "test", "Altes DMS"])
    assert result.exit_code == 0 and "A1" in result.output
    result = runner.invoke(
        app, ["import", "start", "/Sites/bauamt", "--cmis", "Altes DMS", "--target", "f1"]
    )
    assert result.exit_code == 0, result.output
    created = next(c[2] for c in calls if c[1] == BASE)
    assert created["source_kind"] == "cmis" and created["connection_id"] == "c-1"
    assert created["source_path"] == "/Sites/bauamt" and created["cmis_delta"] == "changes"
    calls.clear()
    args = [
        "import",
        "start",
        "/Sites/bauamt",
        "--cmis",
        "c-1",
        "--delta-of",
        "r-1",
        "--cmis-compare",
    ]
    assert runner.invoke(app, args).exit_code == 0
    assert next(c[2] for c in calls if c[1] == BASE)["cmis_delta"] == "compare"
    assert (
        runner.invoke(app, ["import", "start", "/x", "--cmis", "Fehlt", "--target", "f"]).exit_code
        == 2
    )
