"""Computed attributes (P102-S4, ADR 0276) on documents: on upload, on a
metadata change and on retyping, the stored values are the server's - what a
client sends for a computed attribute never reaches the database."""

import os
import uuid

import httpx
import pytest
from document_service.main import app
from fastapi.testclient import TestClient

OBJECT_TYPE_SERVICE_URL = os.environ.get("TEST_OBJECT_TYPE_SERVICE_URL", "http://localhost:8007")
OBJECT_CONFIG_ADMIN_HEADERS = {"X-DMS-Principal": "document-service-test-object-config-admin"}

ATTRIBUTES = [
    {"name": "Eingangsdatum", "type": "date"},
    {"name": "Netto", "type": "decimal"},
    {"name": "Frist", "type": "date", "computed": "Eingangsdatum + 14"},
    {"name": "Brutto", "type": "decimal", "computed": "round(Netto * 1.19, 2)"},
]


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "alice"}) as c:
        yield c


def _type(attributes=ATTRIBUTES) -> int:
    response = httpx.post(
        f"{OBJECT_TYPE_SERVICE_URL}/object-types",
        json={
            "name": f"computed-{uuid.uuid4().hex[:8]}",
            "applies_to": "document",
            "attributes": attributes,
        },
        headers=OBJECT_CONFIG_ADMIN_HEADERS,
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["id"]


def _upload(client, type_id, attributes):
    import json

    response = client.post(
        "/documents",
        data={
            "title": "Rechnung",
            "created_by": "alice",
            "object_type_id": str(type_id),
            "attributes": json.dumps(attributes),
        },
        files={"file": ("r.txt", b"Rechnung", "text/plain")},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_upload_and_change_store_the_computed_values(client):
    type_id = _type()
    document = _upload(
        client, type_id, {"Eingangsdatum": "2026-12-20", "Netto": 10.5, "Frist": "1999-01-01"}
    )
    assert document["attributes"]["Frist"] == "2027-01-03"  # the sent value is replaced
    assert document["attributes"]["Brutto"] == 12.5

    changed = client.patch(
        f"/documents/{document['id']}",
        json={"attributes": {**document["attributes"], "Netto": 100, "Brutto": 1}},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["attributes"]["Brutto"] == 119.0
    assert changed.json()["attributes"]["Frist"] == "2027-01-03"

    cleared = client.patch(
        f"/documents/{document['id']}", json={"attributes": {"Netto": 100}}
    ).json()
    assert "Frist" not in cleared["attributes"]  # its input is gone, so is it


def test_retyping_computes_the_new_types_attributes(client):
    untyped = client.post(
        "/documents",
        data={
            "title": "Alt",
            "created_by": "alice",
            "attributes": '{"Eingangsdatum": "2026-01-01"}',
        },
        files={"file": ("a.txt", b"alt", "text/plain")},
    ).json()
    type_id = _type()
    retyped = client.post(
        "/documents/retype",
        json={"document_ids": [untyped["id"]], "object_type_id": type_id},
        headers={"X-DMS-Principal": "document-service-test-object-config-admin"},
    )
    assert retyped.status_code == 200, retyped.text
    assert retyped.json()["updated"] == [untyped["id"]], retyped.json()
    stored = client.get(f"/documents/{untyped['id']}").json()
    assert stored["attributes"]["Frist"] == "2026-01-15"
