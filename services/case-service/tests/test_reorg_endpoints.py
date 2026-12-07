"""Reorganisation endpoints (P105-S61, ADR 0289 Decision 7).

reorg-service sets the new responsible unit on the cases linked to
re-assigned documents, on its run's starter's behalf: services only, the
starter's own `case.write` on the case decides."""

import os
import uuid

import httpx
import pytest
from case_service import repository
from case_service.main import app
from dms_eventbus_client import Event
from fastapi.testclient import TestClient

PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
OBJECT_TYPE_SERVICE_URL = os.environ.get("TEST_OBJECT_TYPE_SERVICE_URL", "http://localhost:8007")

STARTER = "reorg-starter"
REORG = {"X-DMS-Principal": "reorg-service", "X-DMS-On-Behalf-Of": STARTER}
ATTRIBUTE = "Federführung"


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def published(client, monkeypatch):
    events: list[Event] = []

    async def capture(subject: str, data: bytes) -> None:
        events.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.producer, "publish", capture)
    return events


@pytest.fixture
def object_type_id(workflow_admin_headers):
    with httpx.Client(
        base_url=OBJECT_TYPE_SERVICE_URL, timeout=10.0, headers=workflow_admin_headers
    ) as oc:
        response = oc.post(
            "/object-types",
            json={
                "name": f"reorg-mappe-{uuid.uuid4().hex[:8]}",
                "applies_to": "document",
                "attributes": [{"name": ATTRIBUTE, "type": "string"}],
            },
        )
        response.raise_for_status()
        type_id = response.json()["id"]
        yield type_id
        oc.delete(f"/object-types/{type_id}")


async def _case(session, *, object_type_id=None, attributes=None, document_ids=()):
    """A case written directly (no workflow round trip), with its permission
    resource registered the way `POST /cases` does it."""
    case = await repository.create_case(
        session,
        case_id=f"case-{uuid.uuid4()}",
        name="Umlaufmappe",
        object_type_id=object_type_id,
        attributes=attributes or {},
        process_definition_id=1,
        process_instance_id=None,
        created_by="alice",
    )
    for document_id in document_ids:
        await repository.add_document_reference(
            session, case.id, document_id=document_id, added_by="alice"
        )
    await session.commit()
    async with httpx.AsyncClient() as pc:
        (
            await pc.post(
                f"{PERMISSION_SERVICE_URL}/resources",
                json={"resource_id": case.id, "parent_id": "root", "resource_type": "case"},
            )
        ).raise_for_status()
    return case


def _reassign(client, case_id: str, value: str, run_id: str = "run-1"):
    return client.post(
        f"/reorg/cases/{case_id}/reassign",
        json={"attribute": ATTRIBUTE, "value": value, "run_id": run_id},
        headers=REORG,
    )


async def test_user_principals_are_refused(client, session):
    case = await _case(session)
    user = {"X-DMS-Principal": "alice"}
    listing = client.post(
        "/reorg/cases/by-documents",
        json={"document_ids": ["d"], "attribute": ATTRIBUTE},
        headers=user,
    )
    assert listing.status_code == 403
    reassign = client.post(
        f"/reorg/cases/{case.id}/reassign",
        json={"attribute": ATTRIBUTE, "value": "A", "run_id": "r"},
        headers=user,
    )
    assert reassign.status_code == 403


async def test_by_documents_lists_active_references_only(client, session, object_type_id):
    doc_a, doc_b, doc_c = (f"doc-{uuid.uuid4()}" for _ in range(3))
    with_both = await _case(
        session,
        object_type_id=object_type_id,
        attributes={ATTRIBUTE: "IT"},
        document_ids=[doc_a, doc_b],
    )
    removed = await _case(session, document_ids=[doc_c])
    await repository.remove_document_reference(
        session, removed.id, document_id=doc_c, removed_by="alice"
    )
    await session.commit()
    await _case(session, document_ids=[f"doc-{uuid.uuid4()}"])  # unrelated

    response = client.post(
        "/reorg/cases/by-documents",
        json={"document_ids": [doc_a, doc_b, doc_c], "attribute": ATTRIBUTE},
        headers=REORG,
    )
    assert response.status_code == 200
    assert response.json() == {
        "cases": [
            {
                "id": with_both.id,
                "name": "Umlaufmappe",
                "object_type_id": object_type_id,
                "value": "IT",
                "document_ids": sorted([doc_a, doc_b]),
            }
        ]
    }


async def test_reassign_sets_the_attribute_once(client, session, object_type_id, published):
    case = await _case(session, object_type_id=object_type_id, attributes={ATTRIBUTE: "IT"})

    response = _reassign(client, case.id, "Amt neu")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "id": case.id,
        "changed": True,
        "old_value": "IT",
        "new_value": "Amt neu",
        "skipped": None,
    }
    stored = client.get(f"/cases/{case.id}", headers={"X-DMS-Principal": "case-service-tests"})
    assert stored.json()["attributes"] == {ATTRIBUTE: "Amt neu"}
    events = [e for e in published if e.event_type == "case.reassigned"]
    assert len(events) == 1
    assert events[0].actor == STARTER
    assert events[0].payload == {
        "run_id": "run-1",
        "attribute": ATTRIBUTE,
        "old_value": "IT",
        "new_value": "Amt neu",
    }

    published.clear()
    again = _reassign(client, case.id, "Amt neu").json()
    assert again["changed"] is False
    assert again["new_value"] == "Amt neu"
    assert published == []


async def test_undefined_attribute_is_skipped(client, session):
    case = await _case(session, attributes={"foo": "bar"})
    body = _reassign(client, case.id, "Amt neu").json()
    assert body["skipped"] == "attribute_not_defined"
    assert body["changed"] is False


async def test_the_starters_case_write_is_checked(client, session, object_type_id):
    case = await _case(session, object_type_id=object_type_id, attributes={ATTRIBUTE: "IT"})
    async with httpx.AsyncClient() as pc:
        (
            await pc.patch(f"{PERMISSION_SERVICE_URL}/resources/{case.id}", json={"inherit": False})
        ).raise_for_status()
    assert _reassign(client, case.id, "Amt neu").status_code == 403


def test_unknown_case_is_404(client):
    assert _reassign(client, "gibt-es-nicht", "Amt neu").status_code == 404
