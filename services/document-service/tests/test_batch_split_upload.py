"""Batch scanning on upload (P103-S2b, ADR 0281): `batch_split` is checked
and handed to ocr-service in the `document.created` event; ocr-service
splits the scan (its own tests)."""

import io

import pytest
from document_service import main
from document_service.main import app
from fastapi.testclient import TestClient

ALICE = {"X-DMS-Principal": "alice"}


def _pdf() -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(3):
        writer.add_blank_page(width=595, height=842)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "document-service-tests"}) as c:
        yield c


def test_a_batch_scan_is_announced_to_ocr_service(client, monkeypatch):
    events: list[tuple[str, dict]] = []

    # Captured only: on the shared event bus the live ocr-service would try
    # to split a document that exists only in the test database.
    async def capture(event_type, subject, payload, **kwargs):
        events.append((event_type, payload))

    monkeypatch.setattr(main, "publish_event", capture)
    response = client.post(
        "/documents",
        data={"title": "Posteingang", "batch_split": "duplex"},
        files={"file": ("stapel.pdf", _pdf(), "application/pdf")},
        headers=ALICE,
    )
    assert response.status_code == 201, response.text
    created = next(payload for kind, payload in events if kind == "document.created")
    assert created["batch_split"] == "duplex" and created["created_by"] == "alice"

    # An ordinary upload says nothing about it.
    events.clear()
    client.post(
        "/documents",
        data={"title": "Brief"},
        files={"file": ("brief.pdf", _pdf(), "application/pdf")},
        headers=ALICE,
    )
    created = next(payload for kind, payload in events if kind == "document.created")
    assert "batch_split" not in created


@pytest.mark.parametrize(
    ("fields", "file", "message"),
    [
        ({"batch_split": "irgendwie"}, ("s.pdf", _pdf(), "application/pdf"), "batch_split muss"),
        ({"batch_split": "simplex"}, ("s.txt", b"Nur Text", "text/plain"), "PDF oder TIFF"),
    ],
)
def test_a_batch_scan_needs_a_known_mode_and_a_scan_format(client, fields, file, message):
    response = client.post(
        "/documents", data={"title": "Stapel", **fields}, files={"file": file}, headers=ALICE
    )
    assert response.status_code == 422 and message in response.text
