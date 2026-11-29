"""`dms form-letters …` (P102-S6, ADR 0277)."""

import json

import httpx
from dms_cli.main import app

BASE = "/api/document-service"
JOB_DONE = {
    "id": "j1",
    "status": "completed",
    "total": 2,
    "done": 2,
    "document_ids": ["a", "b"],
    "errors": [],
    "target_folder_id": "f1",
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
        if isinstance(payload, bytes):
            return httpx.Response(
                status,
                content=payload,
                headers={"X-Form-Letter-Count": "3", "X-Form-Letter-Missing": "Frist,Stra%C3%9Fe"},
            )
        return httpx.Response(status, json=payload)


def test_templates_fields_preview_and_a_csv_series(
    cli_home, runner, logged_in, mock_transport_factory, tmp_path
):
    recorder = Recorder(
        {
            f"GET {BASE}/form-letter-templates": (
                200,
                [
                    {
                        "id": "t1",
                        "name": "Eingang",
                        "template_title": "Vorlage",
                        "scopes": ["document", "case"],
                        "output_default": "pdf",
                        "active": True,
                    }
                ],
            ),
            f"GET {BASE}/form-letter-templates/t1/fields": (
                200,
                {"fields": ["Name", "heute"], "error": None},
            ),
            f"POST {BASE}/form-letters/preview": (200, b"%PDF-1.7"),
            f"POST {BASE}/form-letters": (202, {**JOB_DONE, "status": "pending", "done": 0}),
            f"GET {BASE}/form-letter-jobs/j1": (200, JOB_DONE),
        }
    )
    mock_transport_factory(recorder)

    listed = runner.invoke(app, ["form-letters", "templates", "--scope", "case"])
    assert listed.exit_code == 0, listed.output
    assert "Eingang" in listed.output and "document,case" in listed.output
    assert recorder.calls[-1][2] == {"scope": "case"}

    assert "Name, heute" in runner.invoke(app, ["form-letters", "fields", "t1"]).output

    csv = tmp_path / "liste.csv"
    csv.write_text("Name\nA\nB\nC\n", encoding="utf-8")
    out = tmp_path / "v.pdf"
    preview = runner.invoke(
        app,
        [
            "form-letters",
            "preview",
            "t1",
            "--context",
            "folder:f1",
            "--csv",
            str(csv),
            "--index",
            "1",
            "-o",
            str(out),
        ],
    )
    assert preview.exit_code == 0, preview.output
    assert out.read_bytes() == b"%PDF-1.7"
    assert "Brief 2 von 3" in preview.output and "Ohne Wert: Frist, Straße" in preview.output
    sent = recorder.calls[-1][3]
    assert sent["source"] == {"kind": "csv", "csv": "Name\nA\nB\nC\n"} and sent["index"] == 1

    created = runner.invoke(
        app, ["form-letters", "create", "t1", "--context", "folder:f1", "--csv", str(csv), "--docx"]
    )
    assert created.exit_code == 0, created.output
    assert "2 von 2 Briefen abgelegt in f1" in created.output
    assert [c for c in recorder.calls if c[0] == "POST"][-1][3]["output"] == "docx"


def test_a_bad_context_and_two_sources_are_refused(cli_home, runner, logged_in, tmp_path):
    bad = runner.invoke(app, ["form-letters", "create", "t1", "--context", "akte:1"])
    assert bad.exit_code != 0 and "document:<id>" in bad.output
    csv = tmp_path / "l.csv"
    csv.write_text("Name\nA\n", encoding="utf-8")
    both = runner.invoke(
        app,
        [
            "form-letters",
            "create",
            "t1",
            "--context",
            "folder:f",
            "--csv",
            str(csv),
            "--contacts",
            "ts1",
        ],
    )
    assert both.exit_code != 0 and "Nur eine Serienquelle" in both.output
