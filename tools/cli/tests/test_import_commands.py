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
    assert json.loads(calls[0][2]) == {"mode": "production"}

    result = runner.invoke(app, ["import", "report", "run-1"])
    assert result.exit_code == 0 and "1 Einträge mit Befund" in result.output
    assert "b.txt" in result.output and "a.txt" not in result.output.split("Befund")[1]

    out = tmp_path / "abgleich.csv"
    result = runner.invoke(app, ["import", "report", "run-1", "--csv", str(out)])
    assert result.exit_code == 0 and out.read_bytes() == b"kind;source_id\r\n"


def test_a_missing_local_source(cli_home, runner, logged_in, tmp_path):
    result = runner.invoke(app, ["import", "start", str(tmp_path / "fehlt"), "--target", "f1"])
    assert result.exit_code == 2
