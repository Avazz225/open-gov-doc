"""folder-service's Aussonderung hooks (P105-S14, ADR 0285): the hand-over
switch, the due Akten, the tree, the run's hold, and the deletion after the
archive's answer."""

import os
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient
from folder_service import aussonderung, main
from folder_service.main import app
from folder_service.models import DeletionRegisterEntry, Folder, LegalHold
from sqlalchemy import select, update

ARCHIVAL = {"X-DMS-Principal": "archival-service"}
NOBODY = {"X-DMS-Principal": "folder-service-tests"}
PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
EXEMPT_TYPE = 9901


@pytest.fixture
def client(monkeypatch):
    with TestClient(app, headers=NOBODY) as c:
        documents = AsyncMock()
        documents.count_active.return_value = 0
        documents.folders_in_use.return_value = set()
        app.state.document_client = documents
        types = AsyncMock()
        types.get.side_effect = lambda type_id: {
            "id": type_id,
            "aussonderung_exempt": type_id == EXEMPT_TYPE,
        }
        app.state.object_type_client = types
        c.events = []

        async def capture(event_type, subject=None, payload=None, actor=None):
            c.events.append((event_type, subject))

        monkeypatch.setattr(main, "publish_event", capture)
        yield c


def _folder(client, name, parent="root"):
    response = client.post("/folders", json={"name": name, "parent_id": parent})
    assert response.status_code == 201, response.text
    folder_id = response.json()["id"]
    httpx.post(
        f"{PERMISSION_SERVICE_URL}/resources",
        json={"resource_id": folder_id, "parent_id": parent, "resource_type": "folder"},
        timeout=10,
    ).raise_for_status()
    return folder_id


def _set(client, folder_id, **values):
    async def run():
        async with app.state.session_factory() as session:
            await session.execute(update(Folder).where(Folder.id == folder_id).values(**values))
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


PAST = datetime.now(UTC) - timedelta(days=3)
FUTURE = datetime.now(UTC) + timedelta(days=300)


def test_only_archival_service(client):
    assert client.put("/aussonderung/mode", json={"active": True}).status_code == 403
    assert client.get("/aussonderung/due").status_code == 403
    assert (
        client.post("/aussonderung/hold", json={"folder_ids": ["x"], "run_id": "r"}).status_code
        == 403
    )
    assert client.get("/aussonderung/mode").json() == {"active": False}
    on = client.put("/aussonderung/mode", json={"active": True}, headers=ARCHIVAL)
    assert on.json() == {"active": True}
    assert client.get("/aussonderung/mode").json() == {"active": True}
    client.put("/aussonderung/mode", json={"active": False}, headers=ARCHIVAL)


def test_due_lists_topmost_offerable_folders(client):
    akte = _folder(client, "Bauakte Parkstraße")
    vorgang = _folder(client, "Bauantrag", akte)
    exempt = _folder(client, "Handakte")
    later = _folder(client, "Noch nicht fällig")
    _set(client, akte, retention_until=PAST, attributes={"Kennzeichen": "63-12/2019"})
    _set(client, vorgang, retention_until=PAST)
    _set(client, exempt, retention_until=PAST, object_type_id=EXEMPT_TYPE)
    _set(client, later, retention_until=FUTURE)
    due = client.get("/aussonderung/due", headers=ARCHIVAL).json()
    ids = [f["id"] for f in due]
    assert akte in ids
    # The subfolder goes with its Akte, the exempt type isn't offered.
    assert vorgang not in ids and exempt not in ids and later not in ids
    entry = next(f for f in due if f["id"] == akte)
    assert entry["attributes"]["Kennzeichen"] == "63-12/2019"

    tree = client.get(f"/aussonderung/tree/{akte}", headers=ARCHIVAL).json()
    assert tree["name"] == "Bauakte Parkstraße"
    assert [c["id"] for c in tree["children"]] == [vorgang]


def test_hold_keeps_a_folder_out_and_release_returns_it(client):
    akte = _folder(client, "Akte mit Sperre")
    _set(client, akte, retention_until=PAST)
    held = client.post(
        "/aussonderung/hold", json={"folder_ids": [akte], "run_id": "run-1"}, headers=ARCHIVAL
    )
    assert held.json() == {"created": 1}
    again = client.post(
        "/aussonderung/hold", json={"folder_ids": [akte], "run_id": "run-1"}, headers=ARCHIVAL
    )
    assert again.json() == {"created": 0}
    holds = _rows(client, LegalHold, folder_id=akte)
    assert holds[0].set_by == "archival-service" and holds[0].reason == "Aussonderung run-1"
    assert akte not in [f["id"] for f in client.get("/aussonderung/due", headers=ARCHIVAL).json()]
    released = client.post(
        "/aussonderung/release", json={"folder_ids": [akte], "run_id": "run-1"}, headers=ARCHIVAL
    )
    assert released.json() == {"released": 1}
    assert akte in [f["id"] for f in client.get("/aussonderung/due", headers=ARCHIVAL).json()]


def test_delete_after_the_answer_with_register_entries(client):
    akte = _folder(client, "Akte zur Löschung")
    vorgang = _folder(client, "Vorgang", akte)
    teil = _folder(client, "Teilvorgang", vorgang)
    body = {
        "folder_ids": [akte],
        "trigger": "aussonderung_archived",
        "reason": "An Archiv Stadtarchiv übergeben, Archivkennung StA 1/2",
    }
    app.state.document_client.count_active.return_value = 2
    refused = client.post("/aussonderung/delete", json=body, headers=ARCHIVAL)
    assert refused.status_code == 409 and "2 Dokument" in refused.json()["detail"]
    app.state.document_client.count_active.return_value = 0
    bad = client.post("/aussonderung/delete", json={**body, "trigger": "x"}, headers=ARCHIVAL)
    assert bad.status_code == 422
    done = client.post("/aussonderung/delete", json=body, headers=ARCHIVAL)
    assert done.status_code == 200, done.text
    assert done.json()["deleted"] == [teil, vorgang, akte]
    for fid in (akte, vorgang, teil):
        assert _rows(client, Folder, id=fid) == []
        entry = _rows(client, DeletionRegisterEntry, folder_id=fid)[0]
        assert entry.trigger == "aussonderung_archived"
        assert "StA 1/2" in entry.reason and entry.triggered_by == "archival-service"
    assert ("folder.aussonderung.deleted", akte) in client.events
    assert ("folder.resource.deleted", teil) in client.events
    # Already gone: nothing to do.
    assert client.post("/aussonderung/delete", json=body, headers=ARCHIVAL).json() == {
        "deleted": []
    }


async def test_offerable_rules():
    types = AsyncMock()
    types.get.side_effect = lambda type_id: {"aussonderung_exempt": type_id == EXEMPT_TYPE}
    cache: dict = {}

    def folder(**values):
        defaults = {
            "structure_exempt": False,
            "retention_pseudonymize": False,
            "object_type_id": None,
        }
        defaults.update(values)
        return Folder(id="f", name="f", **defaults)

    assert await aussonderung.offerable(folder(), types, cache)
    assert not await aussonderung.offerable(folder(structure_exempt=True), types, cache)
    assert not await aussonderung.offerable(folder(retention_pseudonymize=True), types, cache)
    assert not await aussonderung.offerable(folder(object_type_id=EXEMPT_TYPE), types, cache)
    assert await aussonderung.offerable(folder(object_type_id=1), types, cache)
