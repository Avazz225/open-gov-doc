"""Reorganisation endpoints (P105-S61, ADR 0289 Decision 7).

reorg-service sets the new responsible unit on its run's starter's behalf:
services only, the starter's own `document.write` decides, and a Kennzeichen
is re-issued only when another non-deleted document carries the same one."""

import json
import os
import uuid
from datetime import UTC, datetime

import httpx
import pytest
from dms_eventbus_client import Event
from document_service import repository
from document_service.main import app
from fastapi.testclient import TestClient

PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
FOLDER_SERVICE_URL = os.environ.get("TEST_FOLDER_SERVICE_URL", "http://localhost:8008")
OBJECT_TYPE_SERVICE_URL = os.environ.get("TEST_OBJECT_TYPE_SERVICE_URL", "http://localhost:8007")
OBJECT_CONFIG_ADMIN_HEADERS = {"X-DMS-Principal": "document-service-test-object-config-admin"}

STARTER = "reorg-starter"
REORG = {"X-DMS-Principal": "reorg-service", "X-DMS-On-Behalf-Of": STARTER}
ATTRIBUTE = "Federführung"


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "document-service-tests"}) as c:
        yield c


@pytest.fixture
def published(client, monkeypatch):
    events: list[Event] = []
    original = app.state.event_bus.publish

    async def capture(subject: str, data: bytes) -> None:
        events.append(Event.from_bytes(data))
        await original(subject, data)

    monkeypatch.setattr(app.state.event_bus, "publish", capture)
    return events


@pytest.fixture
def object_type_id():
    """A document type numbering `{Federführung}-{Laufende_Nummer}`."""
    with httpx.Client(
        base_url=OBJECT_TYPE_SERVICE_URL, timeout=30.0, headers=OBJECT_CONFIG_ADMIN_HEADERS
    ) as oc:
        response = oc.post(
            "/object-types",
            json={
                "name": f"reorg-akte-{uuid.uuid4().hex[:8]}",
                "applies_to": "document",
                "attributes": [{"name": ATTRIBUTE, "type": "string"}],
                "kennzeichen_format": "{Federführung}-{Laufende_Nummer}",
            },
        )
        response.raise_for_status()
        type_id = response.json()["id"]
        yield type_id
        oc.delete(f"/object-types/{type_id}")


def _upload(client, *, object_type_id=None, attributes=None, folder_id=None) -> dict:
    data = {"title": "Akte", "created_by": "alice"}
    if object_type_id is not None:
        data["object_type_id"] = str(object_type_id)
    if attributes is not None:
        data["attributes"] = json.dumps(attributes)
    if folder_id is not None:
        data["folder_id"] = folder_id
    response = client.post(
        "/documents", data=data, files={"file": ("akte.pdf", b"Inhalt", "application/pdf")}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _reassign(client, document_id: str, value: str, *, renumber=True, run_id="run-1"):
    return client.post(
        f"/reorg/documents/{document_id}/reassign",
        json={
            "attribute": ATTRIBUTE,
            "value": value,
            "renumber_on_conflict": renumber,
            "run_id": run_id,
        },
        headers=REORG,
    )


async def _set_kennzeichen(session, document_id: str, kennzeichen: str) -> None:
    document = await repository.get_document(session, document_id)
    attributes = {**document.attributes, "Kennzeichen": kennzeichen}
    await repository.update_document_metadata(
        session, document_id, title=None, attributes=attributes
    )
    await session.commit()


def test_user_principals_are_refused(client):
    document = _upload(client)
    user = {"X-DMS-Principal": "alice"}
    listing = client.post(
        "/reorg/documents/by-folders",
        json={"folder_ids": ["x"], "attribute": ATTRIBUTE},
        headers=user,
    )
    assert listing.status_code == 403
    reassign = client.post(
        f"/reorg/documents/{document['id']}/reassign",
        json={"attribute": ATTRIBUTE, "value": "A", "renumber_on_conflict": True, "run_id": "r"},
        headers=user,
    )
    assert reassign.status_code == 403


@pytest.fixture
def folder_id():
    response = httpx.post(
        f"{FOLDER_SERVICE_URL}/folders",
        json={"name": "Reorg-Ordner", "parent_id": "root"},
        headers={"X-DMS-Principal": "alice"},
        timeout=10.0,
    )
    response.raise_for_status()
    return response.json()["id"]


async def test_by_folders_lists_value_and_kennzeichen(client, session, object_type_id, folder_id):
    folder = {"id": folder_id}
    typed = _upload(
        client, object_type_id=object_type_id, attributes={ATTRIBUTE: "IT"}, folder_id=folder["id"]
    )
    untyped = _upload(client, folder_id=folder["id"])
    trashed = _upload(client, folder_id=folder["id"])
    (await repository.get_document(session, trashed["id"])).deleted_at = datetime.now(UTC)
    await session.commit()
    _upload(client)  # elsewhere

    response = client.post(
        "/reorg/documents/by-folders",
        json={"folder_ids": [folder["id"]], "attribute": ATTRIBUTE},
        headers=REORG,
    )
    assert response.status_code == 200
    documents = {d["id"]: d for d in response.json()["documents"]}
    assert documents == {
        typed["id"]: {
            "id": typed["id"],
            "folder_id": folder["id"],
            "object_type_id": object_type_id,
            "value": "IT",
            "kennzeichen": typed["attributes"]["Kennzeichen"],
        },
        untyped["id"]: {
            "id": untyped["id"],
            "folder_id": folder["id"],
            "object_type_id": None,
            "value": None,
            "kennzeichen": None,
        },
    }


def test_the_starters_document_write_is_checked(client, object_type_id):
    document = _upload(client, object_type_id=object_type_id, attributes={ATTRIBUTE: "IT"})
    httpx.patch(
        f"{PERMISSION_SERVICE_URL}/resources/{document['id']}",
        json={"inherit": False},
        timeout=10.0,
    ).raise_for_status()
    response = _reassign(client, document["id"], "Amt neu")
    assert response.status_code == 403


def test_undefined_attribute_is_skipped(client):
    document = _upload(client, attributes={"foo": "bar"})
    response = _reassign(client, document["id"], "Amt neu")
    assert response.status_code == 200
    body = response.json()
    assert body["skipped"] == "attribute_not_defined"
    assert body["changed"] is False
    assert body["renumbered"] is False
    assert client.get(f"/documents/{document['id']}").json()["attributes"] == {"foo": "bar"}


def test_unknown_document_is_404(client):
    assert _reassign(client, "gibt-es-nicht", "Amt neu").status_code == 404


def test_without_conflict_the_kennzeichen_stays(client, object_type_id, published):
    document = _upload(client, object_type_id=object_type_id, attributes={ATTRIBUTE: "IT"})
    kennzeichen = document["attributes"]["Kennzeichen"]

    response = _reassign(client, document["id"], "Amt neu")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "id": document["id"],
        "changed": True,
        "old_value": "IT",
        "new_value": "Amt neu",
        "kennzeichen_before": kennzeichen,
        "kennzeichen_after": kennzeichen,
        "renumbered": False,
        "skipped": None,
        "renumber_skipped": None,
    }
    stored = client.get(f"/documents/{document['id']}").json()["attributes"]
    assert stored[ATTRIBUTE] == "Amt neu"
    assert stored["Kennzeichen"] == kennzeichen
    assert "Kennzeichen_vorher" not in stored

    events = [e for e in published if e.event_type == "document.reassigned"]
    assert len(events) == 1
    assert events[0].actor == "reorg-service"
    assert events[0].on_behalf_of == STARTER
    assert events[0].payload == {
        "run_id": "run-1",
        "attribute": ATTRIBUTE,
        "old_value": "IT",
        "new_value": "Amt neu",
        "kennzeichen_before": kennzeichen,
        "kennzeichen_after": kennzeichen,
        "renumbered": False,
    }


async def test_a_conflicting_kennzeichen_is_renumbered_once(
    client, session, object_type_id, published
):
    first = _upload(client, object_type_id=object_type_id, attributes={ATTRIBUTE: "IT"})
    second = _upload(client, object_type_id=object_type_id, attributes={ATTRIBUTE: "IT"})
    shared = first["attributes"]["Kennzeichen"]
    await _set_kennzeichen(session, second["id"], shared)

    response = _reassign(client, second["id"], "Amt neu")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["renumbered"] is True
    assert body["kennzeichen_before"] == shared
    assert body["kennzeichen_after"].startswith("Amt neu-")
    stored = client.get(f"/documents/{second['id']}").json()["attributes"]
    assert stored["Kennzeichen"] == body["kennzeichen_after"]
    assert stored["Kennzeichen_vorher"] == shared
    assert stored[ATTRIBUTE] == "Amt neu"

    # Idempotent: nothing more to do, nothing published.
    published.clear()
    again = _reassign(client, second["id"], "Amt neu").json()
    assert again["changed"] is False
    assert again["renumbered"] is False
    assert again["kennzeichen_after"] == body["kennzeichen_after"]
    assert published == []

    # The conflict is gone, so the other document keeps its number.
    other = _reassign(client, first["id"], "Amt neu").json()
    assert other["renumbered"] is False
    assert other["kennzeichen_after"] == shared


async def test_no_renumbering_when_not_asked(client, session, object_type_id):
    first = _upload(client, object_type_id=object_type_id, attributes={ATTRIBUTE: "IT"})
    second = _upload(client, object_type_id=object_type_id, attributes={ATTRIBUTE: "IT"})
    shared = first["attributes"]["Kennzeichen"]
    await _set_kennzeichen(session, second["id"], shared)

    body = _reassign(client, second["id"], "Amt neu", renumber=False).json()
    assert body["changed"] is True
    assert body["renumbered"] is False
    stored = client.get(f"/documents/{second['id']}").json()["attributes"]
    assert stored["Kennzeichen"] == shared
    assert "Kennzeichen_vorher" not in stored
