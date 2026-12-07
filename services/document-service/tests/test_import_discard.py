"""Import test runs and retention (P105-S3, ADR 0283 Decisions 3 and 4):
retention counts from the original date, a test record keeps none, and a
test run's records are discarded completely - no trash, no deletion
register - unless one of them is no longer the import's alone."""

import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from document_service import main
from document_service.main import _retention_from, app
from document_service.settings import Settings
from fastapi.testclient import TestClient

IMPORT = {"X-DMS-Principal": "import-service", "X-DMS-On-Behalf-Of": "alice"}
ALICE = {"X-DMS-Principal": "alice"}
LEGAL_HOLD_ADMIN = {"X-DMS-Principal": "document-service-test-legal-hold-admin"}


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "document-service-tests"}) as c:
        yield c


@pytest.fixture
def events(monkeypatch):
    captured: list[tuple[str, str]] = []

    async def capture(event_type, subject, payload, **kwargs):
        captured.append((event_type, subject))

    monkeypatch.setattr(main, "publish_event", capture)
    return captured


def _imported(client, run_id, *, test=True, folder_id=None, title="Bescheid"):
    provenance = {"system": "Altablage", "source_id": title, "run_id": run_id, "test": test}
    data = {"title": title, "provenance": json.dumps(provenance)}
    if folder_id:
        data["folder_id"] = folder_id
    response = client.post(
        "/documents",
        data=data,
        files={"file": (f"{title}.txt", f"Inhalt {title}".encode(), "text/plain")},
        headers=IMPORT,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _discard(client, run_id, documents, *, folder_ids=(), dry_run=False, headers=IMPORT):
    return client.post(
        "/documents/import-discard",
        json={
            "run_id": run_id,
            "documents": documents,
            "folder_ids": list(folder_ids),
            "dry_run": dry_run,
        },
        headers=headers,
    )


# --- retention ----------------------------------------------------------------


def test_retention_counts_from_the_original_date():
    now = datetime.now(UTC)
    created = (now - timedelta(days=100)).isoformat()
    due = _retention_from({"created_at": created}, 365)
    assert abs((due - (now + timedelta(days=265))).total_seconds()) < 5
    # Without a creation date, the legacy modification date counts.
    modified = (now - timedelta(days=10)).isoformat()
    due = _retention_from({"modified_at": modified}, 30)
    assert abs((due - (now + timedelta(days=20))).total_seconds()) < 5
    # A naive date is taken as UTC.
    assert _retention_from({"created_at": "2999-01-01T00:00:00"}, 1).tzinfo is not None


def test_retention_that_ran_out_already_gets_the_grace_period(monkeypatch):
    monkeypatch.setattr(main.settings, "import_expired_retention_grace_days", 90)
    now = datetime.now(UTC)
    due = _retention_from({"created_at": "2001-02-03T00:00:00+00:00"}, 3650)
    assert abs((due - (now + timedelta(days=90))).total_seconds()) < 5


def test_an_ordinary_record_and_a_test_record():
    now = datetime.now(UTC)
    assert abs((_retention_from(None, 10) - (now + timedelta(days=10))).total_seconds()) < 5
    assert _retention_from({"test": True, "created_at": now.isoformat()}, 10) is None


def test_the_test_flag_is_only_true_or_false(client):
    response = client.post(
        "/documents",
        data={"title": "X", "provenance": json.dumps({"test": "ja"})},
        files={"file": ("x.txt", b"x", "text/plain")},
        headers=IMPORT,
    )
    assert response.status_code == 422 and "true/false" in response.text


# --- discarding -------------------------------------------------------------


def test_a_test_run_is_discarded_without_trace(client, events):
    run_id = str(uuid.uuid4())
    first = _imported(client, run_id, title="Eins")
    second = _imported(client, run_id, title="Zwei")
    documents = {first["id"]: 1, second["id"]: 1}

    checked = _discard(client, run_id, documents, dry_run=True)
    assert checked.status_code == 200
    assert checked.json() == {"blockers": [], "discarded": [], "missing": []}
    assert client.get(f"/documents/{first['id']}", headers=ALICE).status_code == 200

    done = _discard(client, run_id, {**documents, "schon-weg": 1})
    assert done.status_code == 200, done.text
    assert sorted(done.json()["discarded"]) == sorted(documents)
    assert done.json()["missing"] == ["schon-weg"]
    for document_id in documents:
        assert client.get(f"/documents/{document_id}", headers=ALICE).status_code == 404
        # Not in the trash, not in the deletion register.
        assert (
            client.get(
                "/deletion-register",
                params={"document_id": document_id},
                headers={"X-DMS-Principal": "document-service-test-retention-admin"},
            ).json()
            == []
        )
    kinds = {kind for kind, _ in events}
    assert {"document.import_discarded", "document.resource.deleted"} <= kinds


def test_only_import_service_may_discard(client):
    run_id = str(uuid.uuid4())
    document = _imported(client, run_id)
    refused = _discard(client, run_id, {document["id"]: 1}, headers=ALICE)
    assert refused.status_code == 403


def test_records_that_are_not_the_imports_alone_block_it(client):
    run_id = str(uuid.uuid4())
    production = _imported(client, run_id, test=False, title="Echt")
    other_run = _imported(client, str(uuid.uuid4()), title="Anderer")
    changed = _imported(client, run_id, title="Geändert")
    held = _imported(client, run_id, title="Gesperrt")
    response = client.post(
        f"/documents/{changed['id']}/versions",
        data={"expected_base_version_number": "1"},
        files={"file": ("x.txt", b"neue Fassung", "text/plain")},
        headers=ALICE,
    )
    assert response.status_code == 201, response.text
    hold = client.post(
        "/legal-holds",
        json={"document_id": held["id"], "set_by": "alice", "reason": "Rechtsstreit"},
        headers=LEGAL_HOLD_ADMIN,
    )
    assert hold.status_code == 201, hold.text
    documents = {d["id"]: 1 for d in (production, other_run, changed, held)}

    checked = _discard(client, run_id, documents, dry_run=True).json()
    reasons = {b["document_id"]: b["reason"] for b in checked["blockers"]}
    assert reasons[production["id"]] == "nicht aus diesem Testlauf"
    assert reasons[other_run["id"]] == "nicht aus diesem Testlauf"
    assert reasons[changed["id"]] == "nach dem Import geändert (1 neue Version(en))"
    assert reasons[held["id"]] == "Aufbewahrungssperre (Legal Hold)"

    refused = _discard(client, run_id, documents)
    assert refused.status_code == 409
    assert len(refused.json()["detail"]["blockers"]) == 4
    # Nothing was removed.
    for document_id in documents:
        assert client.get(f"/documents/{document_id}", headers=ALICE).status_code == 200


def test_a_foreign_document_in_the_test_folder_blocks_it(client):
    run_id = str(uuid.uuid4())
    folder = httpx.post(
        f"{Settings().folder_service_base_url}/folders",
        json={"name": f"Testlauf-{uuid.uuid4().hex[:6]}"},
        headers=ALICE,
        timeout=30,
    )
    folder.raise_for_status()
    folder_id = folder.json()["id"]
    ours = _imported(client, run_id, folder_id=folder_id, title="Unseres")
    foreign = client.post(
        "/documents",
        data={"title": "Fremd", "folder_id": folder_id},
        files={"file": ("f.txt", b"fremd", "text/plain")},
        headers=ALICE,
    )
    assert foreign.status_code == 201, foreign.text
    checked = _discard(client, run_id, {ours["id"]: 1}, folder_ids=[folder_id], dry_run=True).json()
    assert checked["blockers"] == [
        {
            "document_id": foreign.json()["id"],
            "title": "Fremd",
            "reason": "liegt im Testordner, stammt nicht aus dem Lauf",
        }
    ]
