"""Provenance of imported records (P105-S2, ADR 0283): import-service may
send the legacy system's values for the document and each version; they sit
beside `created_at`/`created_by`, and nobody else may set them."""

import json

import pytest
from document_service import main
from document_service.main import app
from fastapi.testclient import TestClient

IMPORT = {"X-DMS-Principal": "import-service", "X-DMS-On-Behalf-Of": "alice"}
ALICE = {"X-DMS-Principal": "alice"}


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "document-service-tests"}) as c:
        yield c


def test_an_import_keeps_the_legacy_values_beside_its_own(client, monkeypatch):
    events: list[tuple[str, dict]] = []

    async def capture(event_type, subject, payload, **kwargs):
        events.append((event_type, payload))

    monkeypatch.setattr(main, "publish_event", capture)
    document = {
        "system": "Altablage",
        "source_id": "akten/2019/bescheid.txt",
        "created_at": "2019-03-04T09:15:00+01:00",
        "created_by": "m.muster",
    }
    first = {"created_at": "2019-03-04T09:15:00+01:00", "created_by": "m.muster"}
    response = client.post(
        "/documents",
        data={
            "title": "Bescheid",
            "provenance": json.dumps(document),
            "version_provenance": json.dumps(first),
        },
        files={"file": ("bescheid.txt", b"Fassung 1", "text/plain")},
        headers=IMPORT,
    )
    assert response.status_code == 201, response.text
    created = response.json()
    # The import's own time and actor stay; the legacy values sit beside them.
    assert created["created_by"] == "alice"
    assert created["created_at"].startswith("20") and not created["created_at"].startswith("2019")
    assert created["provenance"]["source_id"] == "akten/2019/bescheid.txt"
    assert created["provenance"]["created_at"] == "2019-03-04T09:15:00+01:00"
    payload = next(p for kind, p in events if kind == "document.created")
    assert payload["provenance"]["system"] == "Altablage"

    second = {"created_at": "2020-01-10T12:00:00+00:00", "comment": "Korrektur"}
    response = client.post(
        f"/documents/{created['id']}/versions",
        data={"expected_base_version_number": "1", "provenance": json.dumps(second)},
        files={"file": ("bescheid.txt", b"Fassung 2", "text/plain")},
        headers=IMPORT,
    )
    assert response.status_code == 201, response.text
    versions = client.get(f"/documents/{created['id']}/versions", headers=ALICE).json()
    by_number = {v["version_number"]: v for v in versions}
    assert by_number[1]["provenance"]["created_by"] == "m.muster"
    assert by_number[2]["provenance"] == {
        "comment": "Korrektur",
        "created_at": "2020-01-10T12:00:00+00:00",
    }
    assert by_number[2]["created_by"] == "alice"


def test_nobody_else_may_set_provenance(client):
    forged = json.dumps({"system": "Altablage", "created_at": "2001-01-01T00:00:00"})
    response = client.post(
        "/documents",
        data={"title": "Gefälscht", "provenance": forged},
        files={"file": ("x.txt", b"x", "text/plain")},
        headers=ALICE,
    )
    assert response.status_code == 403
    # Another service acting for a user can't either.
    response = client.post(
        "/documents",
        data={"title": "Gefälscht", "provenance": forged},
        files={"file": ("x.txt", b"x", "text/plain")},
        headers={"X-DMS-Principal": "mail-connector", "X-DMS-On-Behalf-Of": "alice"},
    )
    assert response.status_code == 403


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("kein json", "kein JSON"),
        ("[1, 2]", "JSON-Objekt"),
        (json.dumps({"erfunden": 1}), "unbekannte Felder"),
        (json.dumps({"created_at": "gestern"}), "kein ISO-Datum"),
        (json.dumps({"system": 7}), "muss Text sein"),
        (json.dumps({"extra": {"x": "y" * 9000}}), "8 KB"),
    ],
)
def test_provenance_is_checked(client, value, message):
    response = client.post(
        "/documents",
        data={"title": "Import", "provenance": value},
        files={"file": ("x.txt", b"x", "text/plain")},
        headers=IMPORT,
    )
    assert response.status_code == 422 and message in response.text
