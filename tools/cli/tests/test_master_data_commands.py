"""`dms contact …`, `dms paper …`, `dms object-type office-properties`
(P108-S8, ADR 0292)."""

import json

import httpx
import pytest
import typer
from dms_cli.commands.object_type import parse_office_entry
from dms_cli.main import app

CONTACTS = "/api/contact-service"
DOCUMENTS = "/api/document-service"
TYPES = "/api/object-type-service"

ERIKA = {
    "id": "c1",
    "display_name": "Erika Mustermann",
    "kind": "person",
    "organisation_name": "",
    "active": True,
    "updated_at": "2026-12-10T10:00:00Z",
}


class Recorder:
    def __init__(self, routes: dict):
        self.routes = routes
        self.calls: list[tuple[str, str, object, dict]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        key = f"{request.method} {request.url.path}"
        try:
            body = json.loads(request.content) if request.content else None
        except ValueError:
            body = request.content
        self.calls.append((request.method, request.url.path, body, dict(request.url.params)))
        status, payload = self.routes.get(key, (404, {"detail": f"no route {key}"}))
        if isinstance(payload, bytes):
            return httpx.Response(status, content=payload)
        return httpx.Response(status, json=payload) if payload is not None else httpx.Response(204)


def test_contacts(cli_home, runner, logged_in, mock_transport_factory, tmp_path):
    recorder = Recorder(
        {
            f"GET {CONTACTS}/contacts": (200, {"items": [ERIKA], "total": 1}),
            f"GET {CONTACTS}/contacts/review": (200, [ERIKA]),
            f"POST {CONTACTS}/contacts/c1/merge": (200, ERIKA),
            f"POST {CONTACTS}/contacts/c2/anonymize": (200, {**ERIKA, "id": "c2"}),
            f"DELETE {CONTACTS}/contacts/c3": (204, None),
            f"POST {CONTACTS}/contacts/vcard/preview": (
                200,
                {
                    "cards": [
                        {
                            "number": 1,
                            "contact": {"given_name": "Erika", "family_name": "Mustermann"},
                            "duplicates": [{"display_name": "Erika Mustermann"}],
                            "error": None,
                        }
                    ]
                },
            ),  # fmt: skip
            f"POST {CONTACTS}/contacts/vcard/import": (
                200,
                {"created": 0, "skipped": 1, "errors": [], "ids": []},
            ),
            f"POST {CONTACTS}/contacts/vcard/export": (200, b"BEGIN:VCARD\r\nEND:VCARD\r\n"),
        }
    )
    mock_transport_factory(recorder)
    found = runner.invoke(app, ["contact", "search", "Muster", "--kind", "person"])
    assert found.exit_code == 0, found.output
    assert "Erika Mustermann" in found.output and "1 von 1" in found.output
    assert recorder.calls[-1][3] == {"q": "Muster", "kind": "person", "limit": "50"}

    assert "Erika" in runner.invoke(app, ["contact", "review", "--older-than-days", "400"]).output
    assert recorder.calls[-1][3] == {"older_than_days": "400"}

    merged = runner.invoke(app, ["contact", "merge", "c1", "c4", "c5"])
    assert merged.exit_code == 0 and recorder.calls[-1][2] == {"source_ids": ["c4", "c5"]}

    anonymized = runner.invoke(app, ["contact", "anonymize", "c2", "--reason", "Art. 17 DSGVO"])
    assert anonymized.exit_code == 0 and recorder.calls[-1][2] == {"reason": "Art. 17 DSGVO"}
    assert (
        "gelöscht" in runner.invoke(app, ["contact", "delete", "c3", "--reason", "Dublette"]).output
    )
    assert recorder.calls[-1][3] == {"reason": "Dublette"}

    card = tmp_path / "k.vcf"
    card.write_text("BEGIN:VCARD\nEND:VCARD\n")
    preview = runner.invoke(app, ["contact", "vcard-import", str(card), "--dry-run"])
    assert "Erika Mustermann" in preview.output and preview.exit_code == 0
    imported = runner.invoke(app, ["contact", "vcard-import", str(card)])
    assert "0 angelegt, 1 als Dublette übersprungen." in imported.output
    assert recorder.calls[-1][3] == {"duplicates": "skip"}

    target = tmp_path / "out.vcf"
    exported = runner.invoke(app, ["contact", "vcard-export", "c1", "c2", "-o", str(target)])
    assert exported.exit_code == 0 and target.read_bytes().startswith(b"BEGIN:VCARD")
    assert recorder.calls[-1][2] == ["c1", "c2"]


def test_paper(cli_home, runner, logged_in, mock_transport_factory):
    late = {"id": "d1", "title": "Bauakte", "lent_to": "lena", "lent_due": "2020-01-01",
            "location_key": "R1"}  # fmt: skip
    recorder = Recorder(
        {
            f"GET {DOCUMENTS}/paper/lent": (200, [late]),
            f"POST {DOCUMENTS}/documents/d1/lend": (200, late),
            f"POST {DOCUMENTS}/documents/d1/return": (200, {**late, "lent_to": None}),
            f"PUT {DOCUMENTS}/documents/d1/location": (200, {**late, "location_key": "R2"}),
        }
    )
    mock_transport_factory(recorder)
    listed = runner.invoke(app, ["paper", "lent", "--overdue"])
    assert listed.exit_code == 0, listed.output
    assert "ÜBERFÄLLIG" in listed.output and recorder.calls[-1][3] == {"overdue_only": "true"}
    lent = runner.invoke(app, ["paper", "lend", "d1", "--to", "lena", "--due", "2027-01-31"])
    assert lent.exit_code == 0 and recorder.calls[-1][2] == {"lent_to": "lena", "due": "2027-01-31"}
    assert runner.invoke(app, ["paper", "return", "d1"]).exit_code == 0
    runner.invoke(app, ["paper", "move", "d1", "--location", "R2"])
    assert recorder.calls[-1][2] == {"location_key": "R2"}
    runner.invoke(app, ["paper", "move", "d1"])
    assert recorder.calls[-1][2] == {"location_key": None}


def test_office_properties_keep_the_rest_of_the_type(
    cli_home, runner, logged_in, mock_transport_factory
):
    current = {
        "id": 7,
        "name": "Bescheid",
        "applies_to": "document",
        "attributes": [{"name": "Gemarkung", "type": "string"}],
        "conditions": [{"if": "x"}],
        "metadata_mappings": [{"source": "title", "attribute": "Gemarkung"}],
        "preservation": "on_registration",
        "office_properties": [{"field": "title"}],
    }
    recorder = Recorder(
        {
            f"GET {TYPES}/object-types/7": (200, current),
            f"PUT {TYPES}/object-types/7": (200, {**current, "office_properties": [
                {"field": "kennzeichen"}, {"field": "attr:Gemarkung", "property": "Gemarkung"}]}),
        }
    )  # fmt: skip
    mock_transport_factory(recorder)
    shown = runner.invoke(app, ["object-type", "office-properties", "7"])
    assert shown.exit_code == 0 and "title" in shown.output
    done = runner.invoke(
        app, ["object-type", "office-properties", "7", "kennzeichen", "attr:Gemarkung=Gemarkung"]
    )
    assert done.exit_code == 0, done.output
    sent = recorder.calls[-1][2]
    assert sent["office_properties"] == [
        {"field": "kennzeichen"},
        {"field": "attr:Gemarkung", "property": "Gemarkung"},
    ]
    # Everything else goes back as it was - an update replaces what it carries.
    assert sent["conditions"] == current["conditions"]
    assert sent["metadata_mappings"] == current["metadata_mappings"]
    assert sent["preservation"] == "on_registration"
    assert "name" not in sent and "applies_to" not in sent
    runner.invoke(app, ["object-type", "office-properties", "7", "--clear"])
    assert recorder.calls[-1][2]["office_properties"] == []


def test_office_entries_are_checked():
    assert parse_office_entry("title=Titel") == {"field": "title", "property": "Titel"}
    assert parse_office_entry("attr:Frist") == {"field": "attr:Frist"}
    for bad in ("farbe", "attr:", "=Name"):
        with pytest.raises(typer.BadParameter):
            parse_office_entry(bad)
