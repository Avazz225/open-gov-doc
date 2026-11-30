"""E-invoices on upload (P103-S2, ADR 0280), against the real object-type-
service: the e-invoice type for an untyped invoice, attributes filled through
the type's `metadata_mappings`, what was read recorded per version."""

import io
import uuid
from pathlib import Path

import httpx
import pytest
from document_service.main import app
from document_service.settings import Settings
from fastapi.testclient import TestClient

settings = Settings()
OBJECT_CONFIG_ADMIN_HEADERS = {"X-DMS-Principal": "document-service-test-object-config-admin"}
ALICE = {"X-DMS-Principal": "alice"}

# The made-up invoices of dms-einvoice's own tests.
_DATA = Path(__file__).resolve().parents[3] / "libs" / "dms-einvoice" / "tests" / "data"
UBL = (_DATA / "xrechnung-ubl.xml").read_bytes()
CII = (
    (_DATA / "xrechnung-cii.xml")
    .read_text(encoding="utf-8")
    .replace("{guideline}", "urn:cen.eu:en16931:2017")
    .encode()
)


# The fields `PUT /object-types/{id}` replaces (object-type-service's
# `ObjectTypeUpdate`, minus those it keeps when left out).
_REPLACED_ON_PUT = (
    "attributes",
    "naming_constraints",
    "conditions",
    "allowed_parent_types",
    "status_transitions",
    "icon",
    "kennzeichen_format",
    "kennzeichen_display_override",
    "required_signature_level",
    "default_retention_days",
    "deletion_reason_required_override",
    "default_archive_after_days",
    "archive_encryption_enabled",
    "classification_level",
)


def _zugferd_pdf() -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.add_attachment("factur-x.xml", CII)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "document-service-tests"}) as c:
        yield c


@pytest.fixture
def invoice_type():
    """A document type with e-invoice mappings, marked as the e-invoice type.
    A required attribute no mapping fills shows that a defaulted invoice is
    still accepted."""
    with httpx.Client(
        base_url=settings.object_type_service_base_url,
        timeout=10.0,
        headers=OBJECT_CONFIG_ADMIN_HEADERS,
    ) as oc:
        # The tests run against the live object-type-service: the installation's
        # own e-invoice type (e.g. the eGov package's "Eingangsrechnung") gets
        # its flag back afterwards.
        previous = oc.get("/object-types", params={"einvoice_default": "true"}).json()
        response = oc.post(
            "/object-types",
            json={
                "name": f"Eingangsrechnung-Test-{uuid.uuid4().hex[:8]}",
                "applies_to": "document",
                "attributes": [
                    {"name": "Rechnungsnummer", "type": "string"},
                    {"name": "Rechnungsdatum", "type": "date"},
                    {"name": "Lieferant", "type": "string"},
                    {"name": "Bruttobetrag", "type": "decimal"},
                    {"name": "Kostenstelle", "type": "string", "required": True},
                ],
                "metadata_mappings": [
                    {"source": "einvoice.number", "attribute": "Rechnungsnummer"},
                    {"source": "einvoice.issue_date", "attribute": "Rechnungsdatum"},
                    {"source": "einvoice.seller_name", "attribute": "Lieferant"},
                    {"source": "einvoice.gross_amount", "attribute": "Bruttobetrag"},
                ],
                "einvoice_default": True,
            },
        )
        response.raise_for_status()
        type_id = response.json()["id"]
        try:
            yield type_id
        finally:
            oc.delete(f"/object-types/{type_id}")
            for earlier in previous:
                # PUT replaces every field it is sent without, so the full
                # definition goes back (mappings and structure fields left
                # out stay as they are).
                restored = {key: earlier[key] for key in _REPLACED_ON_PUT}
                oc.put(
                    f"/object-types/{earlier['id']}", json={**restored, "einvoice_default": True}
                ).raise_for_status()


def test_an_untyped_xrechnung_gets_the_einvoice_type_and_its_values(client, invoice_type):
    response = client.post(
        "/documents",
        data={"title": "Rechnung Grünwerk"},
        files={"file": ("rechnung.xml", UBL, "application/xml")},
        headers=ALICE,
    )
    assert response.status_code == 201, response.text
    document = response.json()
    assert document["object_type_id"] == invoice_type
    assert document["attributes"] == {
        "Rechnungsnummer": "RE-2026-0815",
        "Rechnungsdatum": "2026-11-20",
        "Lieferant": "Grünwerk Garten- und Landschaftsbau GmbH",
        "Bruttobetrag": "1433.95",
    }

    read = client.get(f"/documents/{document['id']}/versions/1/einvoice", headers=ALICE)
    assert read.status_code == 200, read.text
    body = read.json()
    assert body["format_name"] == "XRechnung 3.0 (UBL)" and body["kind"] == "Rechnung"
    assert body["number"] == "RE-2026-0815"
    assert body["invoice"]["buyer_reference"] == "05315000-BAU-42"
    assert len(body["invoice"]["lines"]) == 2
    assert body["invoice"]["values"]["einvoice.payable_amount"] == "1433.95"


def test_a_zugferd_pdf_with_a_type_keeps_what_the_uploader_entered(client, invoice_type):
    response = client.post(
        "/documents",
        data={
            "title": "ZUGFeRD",
            "object_type_id": invoice_type,
            "attributes": '{"Kostenstelle": "4711", "Lieferant": "Von Hand"}',
        },
        files={"file": ("rechnung.pdf", _zugferd_pdf(), "application/pdf")},
        headers=ALICE,
    )
    assert response.status_code == 201, response.text
    attributes = response.json()["attributes"]
    assert attributes["Lieferant"] == "Von Hand"  # `if_empty`: the uploader's value wins
    assert attributes["Rechnungsnummer"] == "RE-2026-0815"
    assert attributes["Kostenstelle"] == "4711"
    read = client.get(f"/documents/{response.json()['id']}/versions/1/einvoice", headers=ALICE)
    assert read.json()["format_name"] == "ZUGFeRD/Factur-X EN 16931 (CII, in PDF)"


def test_other_documents_are_no_einvoice_and_a_new_version_can_become_one(client, invoice_type):
    created = client.post(
        "/documents",
        data={"title": "Notiz"},
        files={"file": ("notiz.txt", b"Nur eine Notiz", "text/plain")},
        headers=ALICE,
    )
    assert created.status_code == 201, created.text
    document = created.json()
    assert document["object_type_id"] is None  # no invoice, no e-invoice type
    assert (
        client.get(f"/documents/{document['id']}/versions/1/einvoice", headers=ALICE).status_code
        == 404
    )

    version = client.post(
        f"/documents/{document['id']}/versions",
        data={"expected_base_version_number": "1", "comment": "Rechnung nachgereicht"},
        files={"file": ("rechnung.xml", UBL, "application/xml")},
        headers=ALICE,
    )
    assert version.status_code == 201, version.text
    read = client.get(f"/documents/{document['id']}/versions/2/einvoice", headers=ALICE)
    assert read.status_code == 200 and read.json()["number"] == "RE-2026-0815"
    # Attributes stay as they were: mappings apply on upload only.
    assert client.get(f"/documents/{document['id']}", headers=ALICE).json()["attributes"] == {}
