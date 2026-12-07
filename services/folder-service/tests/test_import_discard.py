"""Discarding an import test run's folders (P105-S3, ADR 0283 Decision 4):
the test folder and what the run created below it go completely, deepest
first - no trash, no deletion register - unless something in the subtree
isn't the run's."""

import os
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient
from folder_service import main
from folder_service.main import app

# The folders are created by the test client's own principal, which stands in
# for the run's starter.
IMPORT = {"X-DMS-Principal": "import-service", "X-DMS-On-Behalf-Of": "folder-service-tests"}
OTHER_STARTER = {"X-DMS-Principal": "import-service", "X-DMS-On-Behalf-Of": "alice"}
ALICE = {"X-DMS-Principal": "alice"}
LEGAL_HOLD_ADMIN = {"X-DMS-Principal": "folder-service-test-legal-hold-admin"}
PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")


@pytest.fixture
def client(monkeypatch):
    with TestClient(app, headers={"X-DMS-Principal": "folder-service-tests"}) as c:
        documents = AsyncMock()
        documents.folders_in_use.return_value = set()
        app.state.document_client = documents
        c.events = []

        async def capture(event_type, subject, payload, actor=None):
            c.events.append((event_type, subject))

        monkeypatch.setattr(main, "publish_event", capture)
        yield c


def _folder(client, name, parent="root"):
    response = client.post("/folders", json={"name": name, "parent_id": parent})
    assert response.status_code == 201, response.text
    folder_id = response.json()["id"]
    # Without NATS in the tests, the resource node the structure event would
    # register is registered directly, so a subfolder may be created in it.
    httpx.post(
        f"{PERMISSION_SERVICE_URL}/resources",
        json={"resource_id": folder_id, "parent_id": parent, "resource_type": "folder"},
        timeout=10,
    ).raise_for_status()
    return folder_id


def _tree(client):
    root = _folder(client, "Testlauf Bauamt")
    akten = _folder(client, "Akten", root)
    jahr = _folder(client, "2019", akten)
    return root, [akten, jahr]


def _discard(client, root, folders, *, dry_run=False, headers=IMPORT):
    return client.post(
        "/folders/import-discard",
        json={
            "run_id": "lauf-1",
            "root_folder_id": root,
            "folder_ids": folders,
            "dry_run": dry_run,
        },
        headers=headers,
    )


def test_the_test_folder_goes_deepest_first(client):
    root, folders = _tree(client)
    checked = _discard(client, root, folders, dry_run=True)
    assert checked.status_code == 200 and checked.json()["blockers"] == []

    done = _discard(client, root, folders)
    assert done.status_code == 200, done.text
    assert done.json()["discarded"] == [folders[1], folders[0], root]
    for folder_id in (root, *folders):
        assert client.get(f"/folders/{folder_id}").status_code == 404
    # Not in the deletion register.
    register = client.get(
        "/deletion-register",
        params={"folder_id": root},
        headers={"X-DMS-Principal": "folder-service-test-retention-admin"},
    )
    if register.status_code == 200:
        assert register.json() == []
    kinds = [kind for kind, _ in client.events]
    assert kinds.count("folder.import_discarded") == 3
    assert kinds.count("folder.resource.deleted") == 3
    # Gone already: nothing to do.
    assert _discard(client, root, folders).json() == {"blockers": [], "discarded": []}


def test_only_import_service_may_discard(client):
    root, folders = _tree(client)
    assert _discard(client, root, folders, headers=ALICE).status_code == 403


def test_what_isnt_the_runs_blocks_it(client):
    root, folders = _tree(client)
    foreign = _folder(client, "Von Hand", folders[0])
    hold = client.post(
        "/legal-holds",
        json={"folder_id": folders[1], "set_by": "alice", "reason": "Rechtsstreit"},
        headers=LEGAL_HOLD_ADMIN,
    )
    assert hold.status_code == 201, hold.text

    checked = _discard(client, root, folders, dry_run=True).json()
    reasons = {b["folder_id"]: b["reason"] for b in checked["blockers"]}
    assert reasons == {
        foreign: "stammt nicht aus dem Lauf",
        folders[1]: "Aufbewahrungssperre (Legal Hold)",
    }
    refused = _discard(client, root, folders)
    assert refused.status_code == 409
    assert client.get(f"/folders/{root}").status_code == 200


def test_folders_someone_else_created_block_it(client):
    root, folders = _tree(client)
    checked = _discard(client, root, folders, dry_run=True, headers=OTHER_STARTER).json()
    assert {b["reason"] for b in checked["blockers"]} == {"von jemand anderem angelegt"}
    assert len(checked["blockers"]) == 3


def test_documents_left_in_the_tree_block_it(client):
    root, folders = _tree(client)
    app.state.document_client.folders_in_use.return_value = {folders[1]}
    refused = _discard(client, root, folders)
    assert refused.status_code == 409
    assert refused.json()["detail"]["blockers"][0]["reason"] == "enthält noch Dokumente"
