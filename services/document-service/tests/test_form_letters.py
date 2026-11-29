"""Form letters (P102-S5, ADR 0277): templates registered by an
administrator, letters filled from a document, folder or case, single or as a
series (folder objects, CSV list, teamspace contacts), filed with their
origin. Against the running rendering-, folder- and permission-service."""

import io
import os
import time
import uuid

import httpx
import pytest
from document_service import form_letters
from document_service.main import app
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from pypdf import PdfReader

PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
FOLDER_SERVICE_URL = os.environ.get("TEST_FOLDER_SERVICE_URL", "http://localhost:8008")
MANAGER = "document-service-test-form-letter-admin"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.fixture(scope="module", autouse=True)
def _manager_role():
    roles = httpx.get(f"{PERMISSION_SERVICE_URL}/roles", timeout=30).json()
    role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-form-letters")
    existing = httpx.get(
        f"{PERMISSION_SERVICE_URL}/role-assignments", params={"principal_id": MANAGER}, timeout=30
    ).json()
    if not any(a["role_id"] == role_id for a in existing):
        httpx.post(
            f"{PERMISSION_SERVICE_URL}/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": MANAGER,
                "role_id": role_id,
                "resource_id": "root",
            },
            timeout=30,
        ).raise_for_status()


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "alice", "X-DMS-Username": "alice"}) as c:
        yield c


def _docx(*paragraphs: str) -> bytes:
    document = DocxDocument()
    for text in paragraphs:
        document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _upload(client, data, *, title, filename, content_type, folder_id=None, attributes=None):
    import json

    form = {"title": title, "created_by": "alice"}
    if folder_id:
        form["folder_id"] = folder_id
    if attributes:
        form["attributes"] = json.dumps(attributes)
    response = client.post("/documents", data=form, files={"file": (filename, data, content_type)})
    assert response.status_code == 201, response.text
    return response.json()


def _folder(name="Serienbriefe") -> str:
    response = httpx.post(
        f"{FOLDER_SERVICE_URL}/folders",
        json={"name": f"{name}-{uuid.uuid4().hex[:6]}", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["id"]


TEMPLATE_TEXT = (
    "Sehr geehrte Damen und Herren,",
    "Betreff: {{ kontext.name }} - Ihr Zeichen {{ Zeichen }}",
    "An {{ Name }}, Betrag {{ Betrag | betrag }} €, vom {{ heute }}.",
    "Erstellt von {{ ersteller }}.",
)


def _template(client, *, scopes=("document", "folder", "case"), title="Brief an {{ Name }}"):
    document = _upload(
        client,
        _docx(*TEMPLATE_TEXT),
        title=f"Vorlage {uuid.uuid4().hex[:6]}",
        filename="vorlage.docx",
        content_type=DOCX,
    )
    response = client.post(
        "/form-letter-templates",
        json={
            "name": f"Anschreiben {uuid.uuid4().hex[:6]}",
            "template_document_id": document["id"],
            "scopes": list(scopes),
            "title_pattern": title,
        },
        headers={"X-DMS-Principal": MANAGER},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _pdf_text(data: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)


def _wait(client, job_id, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"/form-letter-jobs/{job_id}").json()
        if job["status"] in ("completed", "failed"):
            return job
        time.sleep(1)
    raise AssertionError(f"job {job_id} not finished: {job}")


# --- Pure helpers -------------------------------------------------------------------------


def test_csv_lists_with_any_usual_separator():
    assert form_letters.parse_csv("﻿Name;Ort\nMüller;Köln\n;\nSchmidt;Bonn\n") == [
        {"Name": "Müller", "Ort": "Köln"},
        {"Name": "Schmidt", "Ort": "Bonn"},
    ]
    assert form_letters.parse_csv('Name,Ort\n"A, B",X') == [{"Name": "A, B", "Ort": "X"}]
    for bad, message in (("", "leer"), ("Name;Name\nx;y", "doppelt"), ("Name\n", "keine Zeilen")):
        with pytest.raises(form_letters.FormLetterError, match=message):
            form_letters.parse_csv(bad)
    with pytest.raises(form_letters.FormLetterError, match="Höchstens"):
        form_letters.parse_csv("Name\n" + "x\n" * 1001)


def test_records_name_their_fields_like_attributes():
    contact = form_letters.record_from_contact({"name": "Erika", "email": "e@x", "phone": None})
    assert contact == {"Name": "Erika", "Email": "e@x", "Telefon": "", "Notiz": ""}
    folder = form_letters.record_from_folder(
        {"id": "f1", "name": "Akte", "attributes": {"Name": "X"}}
    )
    assert folder["Titel"] == "Akte" and folder["Name"] == "X"  # its attribute wins


def test_titles_and_values():
    base = form_letters.base_values(
        {"name": "Akte", "attribute": {"Zeichen": "AZ-1", "Name": "Kontext"}}, creator_name="alice"
    )
    values = form_letters.letter_values(base, {"Name": "Müller", "Frist": "2027-01-03"})
    assert values["Name"] == "Müller" and values["eintrag"]["Name"] == "Müller"
    assert values["Zeichen"] == "AZ-1" and values["kontext"]["name"] == "Akte"
    # An empty CSV cell counts as missing: the context's value applies.
    empty = form_letters.letter_values(base, {"Name": "", "Zeichen": "Z-9"})
    assert empty["Name"] == "Kontext" and "Name" not in empty["eintrag"]
    assert (
        form_letters.render_title(
            "Brief an {{ Name }} bis {{ eintrag.Frist }}", values, fallback="x"
        )
        == "Brief an Müller bis 03.01.2027"
    )
    assert form_letters.render_title("{{ Fehlt }}", values, fallback="Anschreiben") == "Anschreiben"


# --- Templates ----------------------------------------------------------------------------


def test_only_a_manager_registers_templates_and_only_docx_or_odt(client):
    pdf_document = _upload(
        client, b"%PDF-1.4 x", title="Kein Word", filename="x.pdf", content_type="application/pdf"
    )
    payload = {"name": "x", "template_document_id": pdf_document["id"], "scopes": ["document"]}
    assert client.post("/form-letter-templates", json=payload).status_code == 403
    wrong = client.post(
        "/form-letter-templates", json=payload, headers={"X-DMS-Principal": MANAGER}
    )
    assert wrong.status_code == 422 and "DOCX" in wrong.json()["detail"]

    template = _template(client)
    fields = client.get(f"/form-letter-templates/{template['id']}/fields").json()
    assert fields == {
        "fields": ["Betrag", "Name", "Zeichen", "ersteller", "heute", "kontext"],
        "error": None,
    }
    listed = client.get("/form-letter-templates", params={"scope": "folder"}).json()
    assert template["id"] in [t["id"] for t in listed]
    assert template["template_title"].startswith("Vorlage")


def test_candidates_are_the_docx_and_odt_documents_of_the_template_folder(client, monkeypatch):
    """P102-S6: the admin UI picks the template document from the root folder
    „Vorlagen" (`form_letter_template_folder_name`); any other document can
    be named by id. The test uses a folder name of its own, so it never
    creates a real „Vorlagen" folder in the running stack."""
    import document_service.main as main

    name = f"Vorlagen-{uuid.uuid4().hex[:6]}"
    monkeypatch.setattr(main.settings, "form_letter_template_folder_name", name)
    folder_id = httpx.post(
        f"{FOLDER_SERVICE_URL}/folders",
        json={"name": name, "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
        timeout=30,
    ).json()["id"]
    word = _upload(
        client,
        _docx("x"),
        title="Kandidat",
        filename="k.docx",
        content_type=DOCX,
        folder_id=folder_id,
    )
    _upload(
        client,
        b"text",
        title="Kein Kandidat",
        filename="t.txt",
        content_type="text/plain",
        folder_id=folder_id,
    )
    assert client.get("/form-letter-templates/candidates").status_code == 403
    listed = client.get(
        "/form-letter-templates/candidates", headers={"X-DMS-Principal": MANAGER}
    ).json()
    assert [(c["id"], c["folder_name"]) for c in listed] == [(word["id"], name)]
    named = client.get(
        "/form-letter-templates/candidates",
        params={"document_id": word["id"]},
        headers={"X-DMS-Principal": MANAGER},
    ).json()
    assert [c["id"] for c in named] == [word["id"]]


def test_an_unclosed_placeholder_is_named(client):
    document = _upload(
        client, _docx("Hallo {{ Name"), title="Kaputt", filename="k.docx", content_type=DOCX
    )
    template = client.post(
        "/form-letter-templates",
        json={
            "name": f"Kaputt {uuid.uuid4().hex[:6]}",
            "template_document_id": document["id"],
            "scopes": ["document"],
        },
        headers={"X-DMS-Principal": MANAGER},
    ).json()
    fields = client.get(f"/form-letter-templates/{template['id']}/fields").json()
    assert fields["fields"] == [] and "nicht geschlossen" in fields["error"]


# --- Letters ------------------------------------------------------------------------------


def test_a_single_letter_from_a_document_is_filed_with_its_origin(client):
    folder_id = _folder()
    template = _template(client)
    context = _upload(
        client,
        b"Antrag",
        title="Antrag Müller",
        filename="a.txt",
        content_type="text/plain",
        folder_id=folder_id,
        attributes={"Zeichen": "AZ-7", "Name": "Frau Müller", "Betrag": "1234.5"},
    )
    request = {"template_id": template["id"], "context": {"kind": "document", "id": context["id"]}}

    preview = client.post("/form-letters/preview", json=request)
    assert preview.status_code == 200, preview.text
    assert preview.headers["X-Form-Letter-Count"] == "1"
    text = _pdf_text(preview.content)
    assert "Antrag Müller - Ihr Zeichen AZ-7" in text and "1.234,50" in text
    # P102-S6: a page as PNG, for browsers that don't show an embedded PDF.
    image = client.post("/form-letters/preview", json={**request, "page": 1})
    assert image.status_code == 200 and image.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert image.headers["X-Form-Letter-Pages"] == "1"
    too_far = client.post("/form-letters/preview", json={**request, "page": 2})
    assert too_far.status_code == 422 and "1 Seite" in too_far.json()["detail"]

    job = client.post("/form-letters", json=request)
    assert job.status_code == 201, job.text
    job = job.json()
    assert job["status"] == "completed" and job["errors"] == [] and len(job["document_ids"]) == 1
    letter = client.get(f"/documents/{job['document_ids'][0]}").json()
    assert letter["title"] == "Brief an Frau Müller"
    assert letter["folder_id"] == folder_id  # beside its context
    assert letter["derived_from_document_id"] == template["template_document_id"]
    assert letter["derived_from_version_number"] == 1
    content = client.get(f"/documents/{letter['id']}/content")
    assert content.content.startswith(b"%PDF") and "alice" in _pdf_text(content.content)

    docx = client.post("/form-letters", json={**request, "output": "docx"}).json()
    stored = client.get(f"/documents/{docx['document_ids'][0]}/content").content
    assert "AZ-7" in "\n".join(p.text for p in DocxDocument(io.BytesIO(stored)).paragraphs)


def test_a_template_not_meant_for_the_context_is_refused(client):
    template = _template(client, scopes=("case",))
    context = _upload(client, b"x", title="Doc", filename="x.txt", content_type="text/plain")
    response = client.post(
        "/form-letters",
        json={"template_id": template["id"], "context": {"kind": "document", "id": context["id"]}},
    )
    assert response.status_code == 422 and "nicht vorgesehen" in response.json()["detail"]


def test_series_from_a_csv_list_and_from_the_folders_documents(client):
    folder_id = _folder()
    template = _template(client, title="{{ Name }} - Mahnung")
    request = {
        "template_id": template["id"],
        "context": {"kind": "folder", "id": folder_id},
        "source": {"kind": "csv", "csv": "Name;Betrag\nMüller;10\nSchmidt;20,5\nKlein;30\n"},
    }
    preview = client.post("/form-letters/preview", json={**request, "index": 1})
    assert preview.headers["X-Form-Letter-Count"] == "3"
    assert "Schmidt" in _pdf_text(preview.content)

    started = client.post("/form-letters", json=request)
    assert started.status_code == 202, started.text
    job = _wait(client, started.json()["id"])
    assert job["status"] == "completed" and job["done"] == 3 and len(job["document_ids"]) == 3
    titles = sorted(client.get(f"/documents/{i}").json()["title"] for i in job["document_ids"])
    assert titles == ["Klein - Mahnung", "Müller - Mahnung", "Schmidt - Mahnung"]

    # One per document of the folder: the three letters just filed there.
    by_documents = client.post(
        "/form-letters",
        json={**request, "source": {"kind": "folder", "items": "documents"}},
    )
    assert by_documents.status_code == 202
    second = _wait(client, by_documents.json()["id"])
    assert second["total"] == 3 and second["status"] == "completed"


def test_series_from_teamspace_contacts_and_a_case_context(client, monkeypatch):
    folder_id = _folder()
    template = _template(client)
    linked = []

    async def contacts(teamspace_id, *, x_dms_principal):
        assert teamspace_id == "ts-1" and x_dms_principal == "alice"
        return [
            {"name": "Erika Muster", "email": "erika@example.org", "phone": "", "note": ""},
            {"name": "Max Muster", "email": None, "phone": "0123", "note": ""},
        ]

    async def case(case_id, *, x_dms_principal):
        return {
            "id": case_id,
            "name": "Bauantrag 12",
            "vorgangsnummer": "V-12",
            "attributes": {"Zeichen": "BA-12"},
        }

    async def add_document(case_id, document_id, *, x_dms_principal):
        linked.append((case_id, document_id, x_dms_principal))

    monkeypatch.setattr(app.state.teamspace_client, "contacts", contacts)
    monkeypatch.setattr(app.state.case_client, "get", case)
    monkeypatch.setattr(app.state.case_client, "add_document", add_document)

    # A case has no folder of its own: the target folder is needed.
    request = {
        "template_id": template["id"],
        "context": {"kind": "case", "id": "case-12"},
        "source": {"kind": "contacts", "teamspace_id": "ts-1"},
    }
    missing = client.post("/form-letters", json=request)
    assert missing.status_code == 422 and "Ablageordner" in missing.json()["detail"]
    started = client.post("/form-letters", json={**request, "target_folder_id": folder_id})
    assert started.status_code == 202, started.text
    job = _wait(client, started.json()["id"])
    assert job["status"] == "completed" and len(job["document_ids"]) == 2
    assert sorted(d for _, d, _ in linked) == sorted(job["document_ids"])
    letter = client.get(f"/documents/{job['document_ids'][0]}").json()
    assert letter["originating_case_id"] == "case-12"
    assert letter["title"] in ("Brief an Erika Muster", "Brief an Max Muster")
    assert "Bauantrag 12" in _pdf_text(client.get(f"/documents/{letter['id']}/content").content)


def test_someone_elses_job_is_not_visible(client):
    folder_id = _folder()
    template = _template(client)
    job = client.post(
        "/form-letters",
        json={
            "template_id": template["id"],
            "context": {"kind": "folder", "id": folder_id},
            "source": {"kind": "csv", "csv": "Name\nA\n"},
        },
    ).json()
    other = client.get(f"/form-letter-jobs/{job['id']}", headers={"X-DMS-Principal": "mallory"})
    assert other.status_code == 404
    assert (
        client.get(
            f"/form-letter-jobs/{job['id']}", headers={"X-DMS-Principal": MANAGER}
        ).status_code
        == 200
    )
