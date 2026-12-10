"""Paper items (P108-S6, ADR 0292 Decision 3): a document without a file,
with a location from a value list, lent and returned with a reminder past
its due date; a scan makes it hybrid. Every content path answers 409
`no_content` instead of a 404 or 500."""

from datetime import UTC, date, datetime, timedelta

import pytest
from document_service import main, repository
from document_service.main import app
from fastapi.testclient import TestClient

ALICE = {"X-DMS-Principal": "alice"}
LOCATIONS = {
    "R1-S3": {"label": "Raum 1, Schrank 3", "active": True},
    "R2-S1": {"label": "Raum 2, Schrank 1", "active": True},
    "ALT": {"label": "Altes Archiv", "active": False},
}


@pytest.fixture
def client(monkeypatch):
    with TestClient(app, headers={"X-DMS-Principal": "document-service-tests"}) as c:

        async def entries(name):
            return LOCATIONS if name == "Standorte" else None

        monkeypatch.setattr(app.state.object_type_client, "value_list_entries", entries)
        yield c


@pytest.fixture
def events(monkeypatch):
    captured: list[tuple[str, str, dict]] = []

    async def capture(event_type, subject, payload, **kwargs):
        captured.append((event_type, subject, payload))

    monkeypatch.setattr(main, "publish_event", capture)
    return captured


def _paper(client, **extra):
    response = client.post(
        "/documents/paper", json={"title": "Bauakte Hauptstraße 1", **extra}, headers=ALICE
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_a_paper_item_has_no_content_and_says_so(client, events):
    created = _paper(client, location_key="R1-S3")
    assert (created["medium"], created["current_version_number"]) == ("paper", 0)
    assert created["location_key"] == "R1-S3"
    [(kind, subject, payload)] = [e for e in events if e[0] == "document.created"]
    assert subject == created["id"] and payload["medium"] == "paper"
    assert "version_number" not in payload and "content_type" not in payload

    doc_id = created["id"]
    for path in (
        f"/documents/{doc_id}/content",
        f"/documents/{doc_id}/versions/1/content",
        f"/documents/{doc_id}/redaction-preview/page-count",
    ):
        response = client.get(path, headers=ALICE)
        assert response.status_code == 409, (path, response.text)
        assert response.json()["error"] == "no_content"
    assert client.get(f"/documents/{doc_id}/versions", headers=ALICE).json() == []
    batch = client.post(
        "/documents/versions/current/batch", json={"document_ids": [doc_id]}, headers=ALICE
    )
    assert batch.status_code == 200 and batch.json()["versions"] == {}


def test_a_location_must_be_an_active_entry(client, events):
    assert (
        client.post(
            "/documents/paper", json={"title": "X", "location_key": "ALT"}, headers=ALICE
        ).status_code
        == 422
    )
    created = _paper(client)
    assert created["location_key"] is None
    moved = client.put(
        f"/documents/{created['id']}/location", json={"location_key": "R2-S1"}, headers=ALICE
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["location_key"] == "R2-S1"
    assert ("document.paper.moved", created["id"]) in [(e[0], e[1]) for e in events]
    unknown = client.put(
        f"/documents/{created['id']}/location", json={"location_key": "R9"}, headers=ALICE
    )
    assert unknown.status_code == 422

    electronic = client.post(
        "/documents",
        data={"title": "Elektronisch"},
        files={"file": ("e.txt", b"inhalt", "text/plain")},
        headers=ALICE,
    ).json()
    assert electronic["medium"] == "electronic"
    refused = client.put(
        f"/documents/{electronic['id']}/location", json={"location_key": "R1-S3"}, headers=ALICE
    )
    assert refused.status_code == 409


def test_lend_and_return(client, events):
    doc_id = _paper(client, location_key="R1-S3")["id"]
    due = (date.today() + timedelta(days=14)).isoformat()
    lent = client.post(
        f"/documents/{doc_id}/lend", json={"lent_to": " lena ", "due": due}, headers=ALICE
    )
    assert lent.status_code == 200, lent.text
    assert (lent.json()["lent_to"], lent.json()["lent_due"]) == ("lena", due)
    assert lent.json()["lent_at"] is not None
    again = client.post(
        f"/documents/{doc_id}/lend", json={"lent_to": "lars", "due": due}, headers=ALICE
    )
    assert again.status_code == 409 and "lena" in again.json()["detail"]

    returned = client.post(f"/documents/{doc_id}/return", headers=ALICE)
    assert returned.status_code == 200
    assert returned.json()["lent_to"] is None
    assert client.post(f"/documents/{doc_id}/return", headers=ALICE).status_code == 409
    past = (date.today() - timedelta(days=1)).isoformat()
    assert (
        client.post(
            f"/documents/{doc_id}/lend", json={"lent_to": "lena", "due": past}, headers=ALICE
        ).status_code
        == 409
    )
    kinds = [e[0] for e in events if e[1] == doc_id]
    assert kinds.count("document.paper.lent") == 1
    returned_event = next(e[2] for e in events if e[0] == "document.paper.returned")
    assert (returned_event["lent_to"], returned_event["lent_due"]) == ("lena", due)


def test_a_scan_makes_the_paper_item_hybrid(client, events):
    doc_id = _paper(client)["id"]
    scanned = client.post(
        f"/documents/{doc_id}/versions",
        data={"expected_base_version_number": "0"},
        files={"file": ("scan.txt", b"gescannt", "text/plain")},
        headers=ALICE,
    )
    assert scanned.status_code == 201, scanned.text
    document = client.get(f"/documents/{doc_id}", headers=ALICE).json()
    assert (document["medium"], document["current_version_number"]) == ("hybrid", 1)
    content = client.get(f"/documents/{doc_id}/content", headers=ALICE)
    assert content.status_code == 200 and content.content == b"gescannt"
    # The paper is still there: it keeps a location and can be lent.
    moved = client.put(
        f"/documents/{doc_id}/location", json={"location_key": "R1-S3"}, headers=ALICE
    )
    assert moved.status_code == 200


def test_overdue_lendings_are_reminded_again_after_the_repeat_days(client, events):
    doc_id = _paper(client)["id"]
    due = (date.today() + timedelta(days=1)).isoformat()
    client.post(f"/documents/{doc_id}/lend", json={"lent_to": "lena", "due": due}, headers=ALICE)

    class Permissions:
        async def role_members(self, role):
            assert role == "paper-registry"
            return ["sub-rita"]

    async def set_lending(due_date, reminded_at=None):
        async with app.state.session_factory() as session:
            document = await repository.get_document(session, doc_id)
            document.lent_due = due_date
            document.lending_reminded_at = reminded_at
            await session.commit()

    def tick():
        return client.portal.call(
            main._paper_overdue_tick, app.state.session_factory, Permissions()
        )

    def overdue_events():
        return [e for e in events if e[0] == "document.paper.overdue" and e[1] == doc_id]

    tick()
    assert overdue_events() == []  # not yet due
    client.portal.call(set_lending, date.today() - timedelta(days=2))
    tick()
    [(_, _, payload)] = overdue_events()
    assert payload["lent_to"] == "lena" and payload["registry_members"] == ["sub-rita"]
    tick()
    assert len(overdue_events()) == 1  # reminded within the repeat days
    client.portal.call(
        set_lending, date.today() - timedelta(days=9), datetime.now(UTC) - timedelta(days=8)
    )
    tick()
    assert len(overdue_events()) == 2
    client.post(f"/documents/{doc_id}/return", headers=ALICE)
    client.portal.call(set_lending, None)
    tick()
    assert len(overdue_events()) == 2


def test_the_files_medium_is_derived_and_for_services_only(client):
    async def place():
        async with app.state.session_factory() as session:
            for number, (folder, medium) in enumerate(
                [("mf-a", "electronic"), ("mf-a", "paper"), ("mf-b", "paper"), ("mf-c", "hybrid")]
            ):
                document = await repository.create_paper_document(
                    session,
                    document_id=f"medium-test-{folder}-{number}-{datetime.now(UTC).timestamp()}",
                    title="t",
                    folder_id=folder,
                    object_type_id=None,
                    attributes={},
                    created_by="alice",
                    location_key=None,
                )
                document.medium = medium
            await session.commit()

    client.portal.call(place)
    refused = client.post(
        "/documents/media-by-folders", json={"folder_ids": ["mf-a"]}, headers=ALICE
    )
    assert refused.status_code == 403

    def medium(ids):
        response = client.post(
            "/documents/media-by-folders",
            json={"folder_ids": ids},
            headers={"X-DMS-Principal": "folder-service"},
        )
        assert response.status_code == 200, response.text
        return response.json()

    both = medium(["mf-a"])
    assert both["medium"] == "hybrid" and both["counts"]["paper"] >= 1
    assert medium(["mf-b"])["medium"] == "paper"
    assert medium(["mf-c"])["medium"] == "hybrid"
    assert medium(["mf-empty"]) == {
        "counts": {"electronic": 0, "paper": 0, "hybrid": 0},
        "medium": "electronic",
    }
    assert repository.file_medium({"electronic": 3}) == "electronic"


def test_the_registry_lists_lent_and_overdue_items(client, events):
    """P108-S8: `GET /paper/lent` - lent items the caller may read, overdue
    first; `overdue_only` leaves the rest out."""
    soon = _paper(client)["id"]
    late = _paper(client)["id"]
    due = (date.today() + timedelta(days=5)).isoformat()
    for doc_id in (soon, late):
        client.post(
            f"/documents/{doc_id}/lend", json={"lent_to": "lena", "due": due}, headers=ALICE
        )

    async def overdue():
        async with app.state.session_factory() as session:
            document = await repository.get_document(session, late)
            document.lent_due = date.today() - timedelta(days=3)
            await session.commit()

    client.portal.call(overdue)
    every = [d["id"] for d in client.get("/paper/lent", headers=ALICE).json()]
    assert every.index(late) < every.index(soon)
    only = [
        d["id"]
        for d in client.get("/paper/lent", params={"overdue_only": True}, headers=ALICE).json()
    ]
    assert late in only and soon not in only
