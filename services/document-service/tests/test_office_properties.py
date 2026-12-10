# ruff: noqa: E501 - literal package XML reads best unbroken
"""Office properties DMS → file (P108-S7, ADR 0292 Decision 4): written into a
copy of docx/xlsx/pptx (`docProps/custom.xml`) and odt/ods/odp
(`meta:user-defined`), never into the stored version; signed files, services
and WebDAV/CMIS get the stored file."""

import io
import zipfile
from importlib import resources

import pytest
from document_service import main, office_properties
from document_service.main import app
from fastapi.testclient import TestClient

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
ODT = "application/vnd.oasis.opendocument.text"


def _zip(members: list[tuple[str, bytes]], stored_first: bool = False) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for index, (name, data) in enumerate(members):
            stored = stored_first and index == 0
            archive.writestr(
                name, data, compress_type=zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
            )
    return out.getvalue()


def minimal_docx(extra: list[tuple[str, bytes]] | None = None) -> bytes:
    types = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        b'<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        b"</Types>"
    )
    rels = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        b'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        b"</Relationships>"
    )
    body = b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body/></w:document>'
    return _zip(
        [("[Content_Types].xml", types), ("_rels/.rels", rels), ("word/document.xml", body)]
        + (extra or [])
    )


def minimal_odt(with_meta: bool = True) -> bytes:
    manifest = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">'
        b'<manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/>'
        b'<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
        b"</manifest:manifest>"
    )
    meta = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        b'xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" office:version="1.2">'
        b'<office:meta><meta:user-defined meta:name="Eigenes">bleibt</meta:user-defined>'
        b"</office:meta></office:document-meta>"
    )
    members = [
        ("mimetype", ODT.encode()),
        ("content.xml", b"<office:document-content/>"),
        ("META-INF/manifest.xml", manifest),
    ]
    if with_meta:
        members.append(("meta.xml", meta))
    return _zip(members, stored_first=True)


VALUES = {"OGDoc.Kennzeichen": "63-12/2026-7", "OGDoc.Titel": "Bescheid <Bau> & Co"}


def test_ooxml_gets_custom_properties_and_keeps_its_own():
    original = minimal_docx()
    written = office_properties.write(original, DOCX, VALUES)
    assert office_properties.read(written, DOCX) == VALUES
    with zipfile.ZipFile(io.BytesIO(written)) as archive:
        assert "docProps/custom.xml" in archive.namelist()
        assert b"custom-properties" in archive.read("_rels/.rels")
        assert b'PartName="/docProps/custom.xml"' in archive.read("[Content_Types].xml")
        with zipfile.ZipFile(io.BytesIO(original)) as before:
            assert archive.read("word/document.xml") == before.read("word/document.xml")
    # A second pass replaces ours, keeps a property the user set in Word, and
    # adds the relationship only once.
    in_word = office_properties.write(written, DOCX, {"Firma": "Muster GmbH"})
    again = office_properties.write(in_word, DOCX, {"OGDoc.Kennzeichen": "neu"})
    read = office_properties.read(again, DOCX)
    assert read["OGDoc.Kennzeichen"] == "neu" and read["OGDoc.Titel"] == VALUES["OGDoc.Titel"]
    assert read["Firma"] == "Muster GmbH"
    with zipfile.ZipFile(io.BytesIO(again)) as archive:
        assert archive.read("_rels/.rels").count(b"custom-properties") == 1


@pytest.mark.parametrize(
    ("module", "path", "content_type"),
    [
        ("docx", "templates/default.docx", DOCX),
        (
            "pptx",
            "templates/default.pptx",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ),
    ],
)
def test_real_office_templates(module, path, content_type):
    package = pytest.importorskip(module)
    data = resources.files(package).joinpath(path).read_bytes()
    written = office_properties.write(data, content_type, VALUES)
    assert office_properties.read(written, content_type) == VALUES
    with zipfile.ZipFile(io.BytesIO(written)) as archive:
        assert archive.testzip() is None


def test_odf_gets_user_defined_metadata_and_keeps_mimetype_first():
    written = office_properties.write(minimal_odt(), ODT, VALUES)
    assert office_properties.read(written, ODT) == {**VALUES, "Eigenes": "bleibt"}
    with zipfile.ZipFile(io.BytesIO(written)) as archive:
        first = archive.infolist()[0]
        assert (first.filename, first.compress_type) == ("mimetype", zipfile.ZIP_STORED)
    # Without meta.xml it is created and named in the manifest.
    created = office_properties.write(minimal_odt(with_meta=False), ODT, VALUES)
    assert office_properties.read(created, ODT) == VALUES
    with zipfile.ZipFile(io.BytesIO(created)) as archive:
        assert b'full-path="meta.xml"' in archive.read("META-INF/manifest.xml")


def test_signed_broken_and_foreign_files_stay_unchanged():
    signed = minimal_docx([("_xmlsignatures/sig1.xml", b"<Signature/>")])
    with pytest.raises(office_properties.Unchanged, match="signiert"):
        office_properties.write(signed, DOCX, VALUES)
    signed_odt = _zip(
        [("mimetype", ODT.encode()), ("META-INF/documentsignatures.xml", b"<x/>")],
        stored_first=True,
    )
    with pytest.raises(office_properties.Unchanged, match="signiert"):
        office_properties.write(signed_odt, ODT, VALUES)
    with pytest.raises(office_properties.Unchanged):
        office_properties.write(b"not a zip", DOCX, VALUES)
    with pytest.raises(office_properties.Unchanged, match="kein Office-Format"):
        office_properties.write(b"%PDF-1.7", "application/pdf", VALUES)
    assert office_properties.read(b"not a zip", DOCX) == {}


def test_values_are_cleaned_and_names_default_to_ogdoc():
    assert office_properties.clean("a\x00b\x1fc") == "abc"
    assert len(office_properties.clean("x" * 1000)) == 255
    entries = office_properties.entries(
        [{"field": "kennzeichen"}, {"field": "attr:Antragsteller"}, {"field": "title",
                                                                     "property": "Titel"}]
    )  # fmt: skip
    assert [e.name for e in entries] == ["OGDoc.Kennzeichen", "OGDoc.Antragsteller", "Titel"]


# --- download -------------------------------------------------------------------------

ALICE = {"X-DMS-Principal": "alice"}
TYPE = {
    "id": 4711,
    "name": "Bescheid",
    "attributes": [
        {"name": "Gemarkung", "type": "choice", "value_list": "Gemarkungen"},
        {"name": "Eilig", "type": "boolean"},
    ],
    "office_properties": [
        {"field": "title"},
        {"field": "version"},
        {"field": "status"},
        {"field": "attr:Gemarkung"},
        {"field": "attr:Eilig", "property": "Eilt"},
    ],
}


@pytest.fixture
def client(monkeypatch):
    with TestClient(app, headers={"X-DMS-Principal": "document-service-tests"}) as c:

        async def get(type_id):
            return TYPE if type_id == 4711 else None

        async def entries(name):
            if name != "Gemarkungen":
                return None
            return {
                "001": {"label": "Altstadt", "active": True},
                "002": {"label": "Neustadt", "active": True},
            }

        async def validate_full(type_id, *, name, attributes, previous_attributes=None, **kw):
            return {"errors": [], "attributes": attributes}

        monkeypatch.setattr(app.state.object_type_client, "get", get)
        monkeypatch.setattr(app.state.object_type_client, "value_list_entries", entries)
        monkeypatch.setattr(app.state.object_type_client, "validate_full", validate_full)
        yield c


def _typed_docx(client) -> str:
    docx = pytest.importorskip("docx")
    data = resources.files(docx).joinpath("templates/default.docx").read_bytes()
    created = client.post(
        "/documents",
        data={"title": "Bescheid Altstadt"},
        files={"file": ("bescheid.docx", data, DOCX)},
        headers=ALICE,
    )
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]

    async def set_type():
        from document_service import repository

        async with app.state.session_factory() as session:
            document = await repository.get_document(session, document_id)
            document.object_type_id = 4711
            document.attributes = {"Gemarkung": "001", "Eilig": True}
            await session.commit()

    client.portal.call(set_type)
    return document_id


def test_a_download_carries_the_types_properties_but_the_version_stays(client):
    document_id = _typed_docx(client)
    stored = client.get(
        f"/documents/{document_id}/content", params={"office_properties": "false"}, headers=ALICE
    )
    assert stored.headers[main.OFFICE_PROPERTIES_HEADER].startswith("unchanged")
    assert office_properties.read(stored.content, DOCX) == {}

    response = client.get(f"/documents/{document_id}/content", headers=ALICE)
    assert response.status_code == 200
    assert response.headers[main.OFFICE_PROPERTIES_HEADER] == "written"
    assert office_properties.read(response.content, DOCX) == {
        "OGDoc.Titel": "Bescheid Altstadt",
        "OGDoc.Version": "1",
        "OGDoc.Status": "Registriert",
        "OGDoc.Gemarkung": "Altstadt",
        "Eilt": "Ja",
    }
    version = client.get(f"/documents/{document_id}/versions/1/content", headers=ALICE)
    assert office_properties.read(version.content, DOCX)["OGDoc.Version"] == "1"
    # The stored version is untouched: its checksum still matches the original.
    import hashlib

    versions = client.get(f"/documents/{document_id}/versions", headers=ALICE).json()
    assert versions[0]["checksum_sha256"] == hashlib.sha256(stored.content).hexdigest()


def test_services_get_the_stored_file(client):
    document_id = _typed_docx(client)
    response = client.get(
        f"/documents/{document_id}/content", headers={"X-DMS-Principal": "rendering-service"}
    )
    assert response.headers[main.OFFICE_PROPERTIES_HEADER] == "unchanged: nicht angefordert"
    assert office_properties.read(response.content, DOCX) == {}


# --- file → DMS (P108-S7b) -------------------------------------------------------------

DEFINITIONS = [
    {"name": "Gemarkung", "type": "choice", "value_list": "Gemarkungen"},
    {"name": "Eilig", "type": "boolean"},
    {"name": "Frist", "type": "date"},
    {"name": "Betrag", "type": "decimal"},
    {"name": "Antragsteller", "type": "contact"},
    {"name": "Summe", "type": "decimal", "computed": "Betrag * 2"},
]
CONFIG = [{"field": "title"}] + [{"field": f"attr:{d['name']}"} for d in DEFINITIONS]
LABELS = {"Gemarkungen": {"001": "Altstadt", "002": "Neustadt"}}


def test_a_proposal_names_what_the_file_says_differently():
    current = {"Gemarkung": "001", "Eilig": True, "Frist": "2026-12-01", "Betrag": "10.5"}
    file_values = {
        "OGDoc.Titel": "Anderer Titel",  # a system field: never taken
        "OGDoc.Gemarkung": "Neustadt",  # by label
        "OGDoc.Eilig": "Ja",  # unchanged
        "OGDoc.Frist": "24.12.2026",  # German date
        "OGDoc.Betrag": "10,50",  # same number
        "OGDoc.Antragsteller": "Erika Mustermann",  # a contact: never taken
        "OGDoc.Summe": "99",  # computed: never taken
    }
    changes = office_properties.proposal(
        CONFIG, DEFINITIONS, current, file_values, LABELS, {"Gemarkung": "Altstadt"}
    )
    assert [(c["attribute"], c["current"], c["proposed"]) for c in changes] == [
        ("Gemarkung", "001", "002"),
        ("Frist", "2026-12-01", "2026-12-24"),
    ]
    assert changes[0]["current_text"] == "Altstadt" and changes[0]["proposed_text"] == "Neustadt"
    # A value that doesn't fit is left out, never an error.
    odd = office_properties.proposal(
        CONFIG, DEFINITIONS, current, {"OGDoc.Gemarkung": "Mond", "OGDoc.Eilig": "vielleicht"},
        LABELS, {},
    )  # fmt: skip
    assert odd == []


def _download(client, document_id) -> bytes:
    return client.get(f"/documents/{document_id}/content", headers=ALICE).content


def _checkin(client, document_id, data, base, headers=ALICE):
    response = client.post(
        f"/documents/{document_id}/versions",
        data={"expected_base_version_number": str(base)},
        files={"file": ("bescheid.docx", data, DOCX)},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_changed_properties_are_proposed_and_applied_on_confirmation(client, monkeypatch):
    events = []

    async def capture(event_type, subject, payload, **kwargs):
        events.append((event_type, payload))

    monkeypatch.setattr(main, "publish_event", capture)
    document_id = _typed_docx(client)
    edited = office_properties.write(
        _download(client, document_id), DOCX,
        {"OGDoc.Gemarkung": "Neustadt", "Eilt": "Nein", "OGDoc.Titel": "Umbenannt"},
    )  # fmt: skip
    result = _checkin(client, document_id, edited, 1)
    proposal = result["office_proposal"]
    assert proposal["version_number"] == 2
    assert {c["attribute"]: c["proposed"] for c in proposal["changes"]} == {
        "Gemarkung": "002",
        "Eilig": False,
    }
    # Nothing is applied on its own.
    document = client.get(f"/documents/{document_id}", headers=ALICE).json()
    assert document["attributes"]["Gemarkung"] == "001" and document["title"] == "Bescheid Altstadt"
    shown = client.get(f"/documents/{document_id}/office-proposal", headers=ALICE).json()
    assert shown["id"] == proposal["id"]

    applied = client.post(
        f"/documents/{document_id}/office-proposal/{proposal['id']}/apply",
        json={"attributes": ["Gemarkung"]},
        headers=ALICE,
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["attributes"]["Gemarkung"] == "002"
    assert applied.json()["attributes"]["Eilig"] is True  # not chosen, kept
    updated = next(p for kind, p in events if kind == "document.metadata.updated")
    assert updated["source"] == "office_properties" and updated["attributes"] == ["Gemarkung"]
    assert client.get(f"/documents/{document_id}/office-proposal", headers=ALICE).json() is None
    again = client.post(
        f"/documents/{document_id}/office-proposal/{proposal['id']}/apply",
        json={},
        headers=ALICE,
    )
    assert again.status_code == 409


def test_a_rejected_proposal_stays_rejected_and_services_get_none(client):
    document_id = _typed_docx(client)
    edited = office_properties.write(
        _download(client, document_id), DOCX, {"OGDoc.Gemarkung": "Neustadt"}
    )
    proposal = _checkin(client, document_id, edited, 1)["office_proposal"]
    rejected = client.post(
        f"/documents/{document_id}/office-proposal/{proposal['id']}/reject", headers=ALICE
    )
    assert rejected.status_code == 204
    assert client.get(f"/documents/{document_id}/office-proposal", headers=ALICE).json() is None

    # A service's version (OCR layer, signature) never makes a proposal.
    by_service = _checkin(
        client, document_id, edited, 2, headers={"X-DMS-Principal": "ocr-service"}
    )
    assert by_service["office_proposal"] is None
