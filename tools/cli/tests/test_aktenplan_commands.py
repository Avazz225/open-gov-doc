"""`dms aktenplan …` (P109-S5, ADR 0293)."""

import json

import httpx
from dms_cli.main import app

BASE = "/api/object-type-service"
UNITS = [
    {"unit_id": "u1", "parent_unit_id": None, "kennzeichen": "01", "title": "Organisation",
     "description": "", "aussonderungsart": None, "retention_years": None,
     "default_folder_type_id": None, "stillgelegt": False, "leaf": False},
    {"unit_id": "u2", "parent_unit_id": "u1", "kennzeichen": "01.2", "title": "Personal",
     "description": "", "aussonderungsart": "A", "retention_years": 10,
     "default_folder_type_id": None, "stillgelegt": True, "leaf": True},
]  # fmt: skip
PREVIEW = {"columns": ["Nr", "Titel"], "mapping": {"kennzeichen": "Nr", "title": "Titel"},
           "rows": [{"row": 2, "kennzeichen": "03", "title": "Finanzen", "status": "new",
                     "parent_kennzeichen": None, "changes": [], "error": None}],
           "counts": {"new": 1}, "applied": False}  # fmt: skip


def test_show_import_and_release(cli_home, runner, logged_in, mock_transport_factory, tmp_path):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, dict(request.url.params)))
        path = request.url.path
        if path == f"{BASE}/aktenplan":
            return httpx.Response(200, json={"released": {"id": 1}, "draft": None,
                                             "versions": []})  # fmt: skip
        if path == f"{BASE}/aktenplan/versions/1/units":
            return httpx.Response(200, json=UNITS)
        if path.endswith("/import/preview") or path.endswith("/import"):
            return httpx.Response(200, json=PREVIEW)
        if path.endswith("/release"):
            return httpx.Response(200, json={"id": 2, "number": 2, "status": "released"})
        return httpx.Response(404, json={"detail": "?"})

    mock_transport_factory(handler)
    shown = runner.invoke(app, ["aktenplan", "show"])
    assert shown.exit_code == 0, shown.output
    assert "  01.2" in shown.output and "stillgelegt" in shown.output

    table = tmp_path / "plan.csv"
    table.write_text("Nr;Titel\n03;Finanzen\n", encoding="utf-8")
    previewed = runner.invoke(app, ["aktenplan", "import", str(table)])
    assert previewed.exit_code == 0, previewed.output
    assert "new: 1" in previewed.output
    # Guessed first, then the preview with that mapping - nothing applied.
    assert [c[1].rsplit("/", 1)[-1] for c in calls[-2:]] == ["preview", "preview"]
    assert json.loads(calls[-1][2]["mapping"]) == {"kennzeichen": "Nr", "title": "Titel"}

    args = ["aktenplan", "import", str(table), "--column", "kennzeichen=Nr", "--column",
            "title=Titel", "--apply"]  # fmt: skip
    applied = runner.invoke(app, args)
    assert applied.exit_code == 0 and calls[-1][1] == f"{BASE}/aktenplan/draft/import"
    assert runner.invoke(app, ["aktenplan", "release"]).exit_code == 0


def test_xdomea_import_and_export(cli_home, runner, logged_in, mock_transport_factory, tmp_path):
    """P109-S6b: a received 0301 into the draft with the 0302 written out;
    the released plan as a 0301."""
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, dict(request.url.params)))
        if request.url.path.endswith("/xdomea/import"):
            return httpx.Response(
                200,
                json={
                    "version": "4.0.0",
                    "sender": "Nachbarort",
                    "bezeichnung": "Plan",
                    "plan_version": "5",
                    "counts": {"created": 2},
                    "rows": [],
                    "receipt": "<r/>",
                },
            )
        return httpx.Response(200, content=b"<xdomea-0301/>")  # fmt: skip

    mock_transport_factory(handler)
    message = tmp_path / "0301.xml"
    message.write_text("<x/>", encoding="utf-8")
    receipt = tmp_path / "0302.xml"
    imported = runner.invoke(app, ["aktenplan", "xdomea-import", str(message), "--own-name",
                                   "Stadt", "--receipt", str(receipt)])  # fmt: skip
    assert imported.exit_code == 0, imported.output
    assert "created: 2" in imported.output and receipt.read_text() == "<r/>"
    assert calls[-1][2] == {"own_name": "Stadt"}
    target = tmp_path / "out.xml"
    exported = runner.invoke(app, ["aktenplan", "xdomea-export", "-o", str(target),
                                   "--version", "3.1.0"])  # fmt: skip
    assert exported.exit_code == 0 and target.read_bytes() == b"<xdomea-0301/>"
    assert calls[-1][2]["version"] == "3.1.0"
