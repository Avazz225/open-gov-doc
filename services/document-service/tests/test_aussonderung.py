"""document-service's Aussonderung hooks (P105-S14, ADR 0285): the hand-over
switch, the due documents, the documents of an Akte with their versions, the
run's hold, and the deletion after the archive's answer."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from document_service import aussonderung, main
from document_service.main import app
from document_service.models import DeletionRegisterEntry, Document, LegalHold
from fastapi.testclient import TestClient
from sqlalchemy import select, update

ARCHIVAL = {"X-DMS-Principal": "archival-service"}
EXEMPT_TYPE = 9902
PAST = datetime.now(UTC) - timedelta(days=2)


@pytest.fixture
def client(monkeypatch):
    with TestClient(app, headers={"X-DMS-Principal": "document-service-tests"}) as c:
        c.events = []

        async def capture(event_type, subject, payload, **kwargs):
            c.events.append((event_type, subject, payload))

        monkeypatch.setattr(main, "publish_event", capture)
        types = AsyncMock()
        types.get.side_effect = lambda type_id: {
            "id": type_id,
            "aussonderung_exempt": type_id == EXEMPT_TYPE,
        }
        monkeypatch.setattr(app.state, "object_type_client", types)
        yield c


def _upload(client, title, folder_id=None):
    data = {"title": title}
    if folder_id:
        data["folder_id"] = folder_id
    response = client.post(
        "/documents", data=data, files={"file": (f"{title}.txt", title.encode(), "text/plain")}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _set(client, document_id, **values):
    async def run():
        async with app.state.session_factory() as session:
            await session.execute(
                update(Document).where(Document.id == document_id).values(**values)
            )
            await session.commit()

    client.portal.call(run)


def _rows(client, model, **where):
    async def run():
        async with app.state.session_factory() as session:
            query = select(model)
            for key, value in where.items():
                query = query.where(getattr(model, key) == value)
            return list((await session.execute(query)).scalars().all())

    return client.portal.call(run)


def test_only_archival_service_and_the_mode(client):
    assert client.put("/aussonderung/mode", json={"active": True}).status_code == 403
    assert client.get("/aussonderung/due").status_code == 403
    assert client.put("/aussonderung/mode", json={"active": True}, headers=ARCHIVAL).json() == {
        "active": True
    }
    assert client.get("/aussonderung/mode").json() == {"active": True}
    client.put("/aussonderung/mode", json={"active": False}, headers=ARCHIVAL)


def test_due_documents_and_their_versions(client):
    due = _upload(client, "Fälliger Bescheid")
    exempt = _upload(client, "Ausgenommen")
    later = _upload(client, "Später")
    _set(client, due, retention_until=PAST, attributes={"Kennzeichen": "AZ-1"})
    _set(client, exempt, retention_until=PAST, object_type_id=EXEMPT_TYPE)
    _set(client, later, retention_until=datetime.now(UTC) + timedelta(days=30))
    listed = client.get("/aussonderung/due", headers=ARCHIVAL).json()
    ids = [d["id"] for d in listed]
    assert due in ids and exempt not in ids and later not in ids
    entry = next(d for d in listed if d["id"] == due)
    assert entry["attributes"]["Kennzeichen"] == "AZ-1"
    assert entry["versions"][0]["version_number"] == 1
    assert entry["versions"][0]["content_type"].startswith("text/plain")

    by_id = client.get(
        "/aussonderung/documents", params={"document_id": [due, later]}, headers=ARCHIVAL
    ).json()
    assert sorted(d["id"] for d in by_id) == sorted([due, later])
    assert client.get("/aussonderung/documents", headers=ARCHIVAL).json() == []


def test_hold_and_release(client):
    document = _upload(client, "Gesperrt")
    _set(client, document, retention_until=PAST)
    body = {"document_ids": [document], "run_id": "run-9"}
    assert client.post("/aussonderung/hold", json=body, headers=ARCHIVAL).json() == {"created": 1}
    assert client.post("/aussonderung/hold", json=body, headers=ARCHIVAL).json() == {"created": 0}
    hold = _rows(client, LegalHold, document_id=document)[0]
    assert hold.set_by == "archival-service" and hold.reason == "Aussonderung run-9"
    assert document not in [
        d["id"] for d in client.get("/aussonderung/due", headers=ARCHIVAL).json()
    ]
    assert client.post("/aussonderung/release", json=body, headers=ARCHIVAL).json() == {
        "released": 1
    }
    assert document in [d["id"] for d in client.get("/aussonderung/due", headers=ARCHIVAL).json()]


def test_delete_after_the_answer(client):
    document = _upload(client, "Vom Archiv übernommen")
    body = {
        "document_ids": [document],
        "trigger": "aussonderung_destroyed",
        "reason": "Vom Archiv Stadtarchiv als nicht archivwürdig bewertet",
    }
    assert (
        client.post(
            "/aussonderung/delete", json={**body, "trigger": "x"}, headers=ARCHIVAL
        ).status_code
        == 422
    )
    done = client.post("/aussonderung/delete", json=body, headers=ARCHIVAL)
    assert done.status_code == 200, done.text
    assert done.json() == {"deleted": [document]}
    assert _rows(client, Document, id=document) == []
    entry = _rows(client, DeletionRegisterEntry, document_id=document)[0]
    assert entry.trigger == "aussonderung_destroyed" and "nicht archivwürdig" in entry.reason
    forced = [e for e in client.events if e[0] == "document.force_deleted"]
    assert forced and forced[0][2]["trigger"] == "aussonderung_destroyed"
    assert ("document.resource.deleted", document, {"resource_id": document}) in client.events
    assert client.post("/aussonderung/delete", json=body, headers=ARCHIVAL).json() == {
        "deleted": []
    }


async def test_offerable_rules():
    types = AsyncMock()
    types.get.side_effect = lambda type_id: {"aussonderung_exempt": type_id == EXEMPT_TYPE}
    cache: dict = {}
    assert await aussonderung.offerable(
        Document(id="d", retention_pseudonymize=False), types, cache
    )
    assert not await aussonderung.offerable(
        Document(id="d", retention_pseudonymize=True), types, cache
    )
    assert not await aussonderung.offerable(
        Document(id="d", retention_pseudonymize=False, object_type_id=EXEMPT_TYPE), types, cache
    )
