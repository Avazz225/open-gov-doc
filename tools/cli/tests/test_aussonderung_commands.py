"""`dms aussonderung …` and `dms abgabe …` (P105-S15, ADR 0285)."""

import json

import httpx
from dms_cli.main import app

BASE = "/api/archival-service"
RUN = {
    "id": "run-1",
    "state": "offered",
    "procedure": "full",
    "version": "4.0.0",
    "archive_name": "Stadtarchiv",
    "created_at": "2026-12-01T10:00:00Z",
    "counts": {"offered": 1},
    "items": [
        {
            "id": 7,
            "kind": "folder",
            "title": "Bauakte Parkstraße",
            "state": "offered",
            "evaluation": None,
            "archivkennung": None,
            "error": None,
        }
    ],
    "messages": [
        {
            "id": "m1",
            "code": "0501",
            "direction": "out",
            "version": "4.0.0",
            "status": "ok",
            "filename": "x_Aussonderung.Anbieteverzeichnis.0501.xml",
            "created_at": "2026-12-01T10:00:00Z",
        }
    ],
}


def _recording(calls, mock_transport_factory):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = None
        if request.content and request.headers.get("content-type", "").startswith(
            "application/json"
        ):
            body = json.loads(request.content)
        calls.append((request.method, path, body, dict(request.url.params), request))
        if path.endswith("/messages/m1"):
            return httpx.Response(200, content=b"<xml/>")
        if "/xdomea/export/" in path:
            return httpx.Response(200, content=b"PK-zip", headers={"X-Abgabe-Id": "ab-1"})
        if path.endswith("/config"):
            return httpx.Response(200, json={"enabled": True, "archive_name": "Stadtarchiv"})
        if path.endswith("/due"):
            return httpx.Response(
                200,
                json=[
                    {
                        "kind": "folder",
                        "object_id": "f1",
                        "title": "Bauakte",
                        "kennzeichen": None,
                        "due_since": None,
                    }
                ],
            )
        if path.endswith("/runs") and request.method == "GET":
            return httpx.Response(200, json=[RUN])
        if path.endswith("/inbox"):
            return httpx.Response(200, json={"run_id": "run-1", "code": "0502"})
        if path.endswith("/exchange/poll"):
            return httpx.Response(200, json={"handled": 3})
        if path.endswith("/xdomea/abgaben"):
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "ab-1",
                        "direction": "out",
                        "version": "3.1.0",
                        "object_kind": "document",
                        "object_id": "d1",
                        "partner": "Landratsamt",
                        "state": "imported",
                        "created_at": "2026-12-01T10:00:00Z",
                        "messages": [{"id": "m1", "code": "0402"}],
                    }
                ],
            )
        return httpx.Response(200, json=RUN)

    mock_transport_factory(handler)


def test_config_due_and_runs(cli_home, runner, logged_in, mock_transport_factory, tmp_path):
    calls = []
    _recording(calls, mock_transport_factory)
    shown = runner.invoke(app, ["aussonderung", "config", "show"])
    assert shown.exit_code == 0 and "Stadtarchiv" in shown.output

    settings = tmp_path / "config.json"
    settings.write_text(
        json.dumps(
            {"enabled": True, "archive_name": "A", "exchange_dir": "/srv", "updated_by": "x"}
        ),
        encoding="utf-8",
    )
    saved = runner.invoke(app, ["aussonderung", "config", "set", str(settings)])
    assert saved.exit_code == 0, saved.output
    put = next(c for c in calls if c[0] == "PUT")
    assert put[1] == f"{BASE}/aussonderung/config"
    assert put[2] == {"enabled": True, "archive_name": "A"}

    due = runner.invoke(app, ["aussonderung", "due"])
    assert due.exit_code == 0 and "Bauakte" in due.output
    runs = runner.invoke(app, ["aussonderung", "runs", "--state", "offered"])
    assert runs.exit_code == 0 and "run-1" in runs.output
    assert calls[-1][3] == {"state": "offered"}
    shown_run = runner.invoke(app, ["aussonderung", "show", "run-1"])
    assert shown_run.exit_code == 0
    assert "Bauakte Parkstraße" in shown_run.output and "0501" in shown_run.output


def test_create_with_selection_and_the_run_actions(
    cli_home, runner, logged_in, mock_transport_factory
):
    calls = []
    _recording(calls, mock_transport_factory)
    created = runner.invoke(
        app, ["aussonderung", "create", "--select", "folder:f1", "--select", "document:d1"]
    )
    assert created.exit_code == 0, created.output
    assert calls[-1][2] == {
        "selection": [
            {"kind": "folder", "object_id": "f1"},
            {"kind": "document", "object_id": "d1"},
        ]
    }
    everything = runner.invoke(app, ["aussonderung", "create"])
    assert everything.exit_code == 0 and calls[-1][2] == {"selection": None}
    bad = runner.invoke(app, ["aussonderung", "create", "--select", "akte:1"])
    assert bad.exit_code != 0

    for args, path in (
        (["advance", "run-1"], "/aussonderung/runs/run-1/advance"),
        (["cancel", "run-1"], "/aussonderung/runs/run-1/cancel"),
        (["release", "run-1", "7"], "/aussonderung/runs/run-1/items/7/release"),
    ):
        result = runner.invoke(app, ["aussonderung", *args])
        assert result.exit_code == 0, result.output
        assert calls[-1][0] == "POST" and calls[-1][1] == f"{BASE}{path}"


def test_messages_upload_download_and_poll(
    cli_home, runner, logged_in, mock_transport_factory, tmp_path
):
    calls = []
    _recording(calls, mock_transport_factory)
    listed = runner.invoke(app, ["aussonderung", "messages", "--status", "unmatched"])
    assert listed.exit_code == 0 and calls[-1][3] == {"status": "unmatched"}

    out = tmp_path / "nachricht.xml"
    got = runner.invoke(app, ["aussonderung", "download", "m1", "--out", str(out)])
    assert got.exit_code == 0 and out.read_bytes() == b"<xml/>"

    answer = tmp_path / "antwort.xml"
    answer.write_bytes(b"<antwort/>")
    uploaded = runner.invoke(app, ["aussonderung", "upload", str(answer)])
    assert uploaded.exit_code == 0 and "0502" in uploaded.output
    assert b"antwort.xml" in calls[-1][4].content

    polled = runner.invoke(app, ["aussonderung", "poll"])
    assert polled.exit_code == 0 and "3 Antwort(en)" in polled.output


def test_abgabe_export_list_and_download(
    cli_home, runner, logged_in, mock_transport_factory, tmp_path
):
    calls = []
    _recording(calls, mock_transport_factory)
    out = tmp_path / "abgabe.zip"
    exported = runner.invoke(
        app,
        [
            "abgabe",
            "export",
            "document",
            "d1",
            "--to",
            "Landratsamt",
            "--out",
            str(out),
            "--version",
            "3.1.0",
        ],
    )
    assert exported.exit_code == 0, exported.output
    assert out.read_bytes() == b"PK-zip" and "ab-1" in exported.output
    assert calls[-1][1] == f"{BASE}/xdomea/export/documents/d1"
    assert calls[-1][3] == {"leser_name": "Landratsamt", "version": "3.1.0"}

    listed = runner.invoke(app, ["abgabe", "list"])
    assert listed.exit_code == 0 and "Landratsamt" in listed.output and "0402:m1" in listed.output

    message = tmp_path / "0402.xml"
    got = runner.invoke(app, ["abgabe", "download", "m1", "--out", str(message)])
    assert got.exit_code == 0 and message.read_bytes() == b"<xml/>"
    assert calls[-1][1] == f"{BASE}/xdomea/abgaben/messages/m1"


def test_xdomea_conformity(cli_home, runner, logged_in, mock_transport_factory):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"{BASE}/xdomea/conformity"
        return httpx.Response(
            200,
            json={
                "standard": "xdomea",
                "product": "OG Doc",
                "product_version": "1.1.0",
                "built_versions": ["3.1.0", "4.0.0"],
                "read_versions": ["3.0.0", "3.1.0", "4.0.0"],
                "messages": [
                    {
                        "code": "0506",
                        "message": "Aussonderung.AussonderungImportBestaetigen.0506",
                        "role": "empfängt",
                        "built": ["3.1.0", "4.0.0"],
                        "read": ["3.0.0", "3.1.0", "4.0.0"],
                        "status": "produkt",
                    }
                ],
                "notes": ["Selbsterklärung von OG Doc."],
            },
        )

    mock_transport_factory(handler)
    result = runner.invoke(app, ["xdomea", "conformity"])
    assert result.exit_code == 0, result.output
    assert "0506" in result.output and "produkt" in result.output
    assert "Selbsterklärung" in result.output and "erzeugt 3.1.0, 4.0.0" in result.output
