import os
import uuid
from unittest.mock import AsyncMock

import httpx
import pytest
from dms_eventbus_client import Event
from fastapi.testclient import TestClient
from folder_service.main import app

PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
# Hand folders (post-roadmap phase 31 session 7, ADR 0118).
ROLE_ADMIN_PRINCIPAL_ID = "folder-service-test-role-admin"


@pytest.fixture
def client():
    """`app.state.document_client` zeigt nach dem Lifespan-Start real auf
    `document-service` - für API-Tests hier durch einen Fake ersetzt, damit
    diese Tests unabhängig davon laufen, ob/wie `document-service` gerade
    deployed ist (die reine Kaskaden-LOGIK wird bereits in
    test_repository.py/test_retention.py gegen einen Fake geprüft; das echte
    Zusammenspiel verifiziert der Live-Docker-Smoke-Test, siehe PROGRESS.md).
    Default `X-DMS-Principal` (Post-Roadmap Phase 38 Session 4, ADR 0149):
    core folder CRUD now requires a valid principal - same established
    pattern as `ocr-service`/`object-type-service`'s test clients. Individual
    tests that need a specific principal (e.g. for a resource-scoped hand-
    folder role, or an explicit anonymous/unauthorized case) still override
    it per-call via `headers=`, which httpx merges over this default."""
    with TestClient(app, headers={"X-DMS-Principal": "folder-service-tests"}) as c:
        fake_document_client = AsyncMock()
        fake_document_client.cascade_trash.return_value = []
        fake_document_client.cascade_restore.return_value = []
        fake_document_client.count_active.return_value = 0
        # Hand folders (ADR 0118) - default "unknown document" (`None`),
        # overridden per test where a resolvable document is needed.
        fake_document_client.get.return_value = None
        # P107-S2: a folder changing area finds room by default.
        fake_document_client.folder_move_quota.return_value = httpx.Response(
            200, json={"moved_bytes": 0}
        )
        app.state.document_client = fake_document_client
        yield c


def _grant_folder_permission(principal_id: str, folder_id: str, *, permissions: list[str]) -> None:
    """Hand folders (ADR 0118) - creates a throwaway role with the given
    permissions and grants it to `principal_id` on `folder_id` specifically
    (not `root`) - the real, resource-scoped RBAC this feature is gated by.
    Same pattern as document-service's `test_export.py::_grant_read`."""
    role = httpx.post(
        f"{PERMISSION_SERVICE_URL}/roles",
        json={"name": f"hand-folder-test-role-{uuid.uuid4().hex[:8]}", "permissions": permissions},
        headers={"X-DMS-Principal": ROLE_ADMIN_PRINCIPAL_ID},
        timeout=30.0,
    )
    role.raise_for_status()
    assignment = httpx.post(
        f"{PERMISSION_SERVICE_URL}/role-assignments",
        json={
            "principal_type": "user",
            "principal_id": principal_id,
            # `POST /roles` also wraps its response since P32-S1 (ADR
            # 0130, `RoleActionResult`) - unwrap `["role"]`.
            "role_id": role.json()["role"]["id"],
            "resource_id": folder_id,
        },
        timeout=30.0,
    )
    assignment.raise_for_status()
    assert assignment.json()["status"] == "created"


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["service"] == "folder-service"


def test_root_folder_exists(client):
    response = client.get("/folders/root")
    assert response.status_code == 200
    assert response.json()["parent_id"] is None


def test_inbox_and_outbox_folders_exist_under_root(client):
    inbox = client.get("/folders/inbox")
    outbox = client.get("/folders/outbox")
    assert inbox.status_code == 200
    assert inbox.json()["parent_id"] == "root"
    assert inbox.json()["name"] == "Posteingang"
    assert outbox.status_code == 200
    assert outbox.json()["parent_id"] == "root"
    assert outbox.json()["name"] == "Postausgang"


def test_inbox_folder_cannot_be_renamed(client):
    response = client.patch("/folders/inbox", json={"name": "Umbenannt"})
    assert response.status_code == 409


def test_inbox_folder_cannot_be_moved(client):
    new_parent = client.post(
        "/folders",
        json={"name": "Ziel", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    response = client.patch("/folders/inbox", json={"parent_id": new_parent["id"]})
    assert response.status_code == 409


def test_inbox_folder_cannot_be_hard_deleted(client):
    response = client.delete("/folders/inbox")
    assert response.status_code == 409


def test_outbox_folder_cannot_be_trashed(client):
    response = client.post(
        "/folders/outbox/trash", json={"deleted_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    )
    assert response.status_code == 409


def test_root_folder_cannot_be_renamed(client):
    response = client.patch("/folders/root", json={"name": "Umbenannt"})
    assert response.status_code == 409


def test_root_folder_cannot_be_moved(client):
    new_parent = client.post(
        "/folders",
        json={"name": "Ziel", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    response = client.patch("/folders/root", json={"parent_id": new_parent["id"]})
    assert response.status_code == 409


def test_root_folder_cannot_be_hard_deleted(client):
    response = client.delete("/folders/root")
    assert response.status_code == 409


def test_root_folder_cannot_be_trashed(client):
    response = client.post(
        "/folders/root/trash", json={"deleted_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    )
    assert response.status_code == 409


def test_attribute_only_patch_on_inbox_still_allowed(client):
    """Der Schutz gilt gezielt Name/Elternteil (2.5) - eine reine
    Attribut-Änderung (kein `name`/`parent_id` im Payload) bleibt möglich."""
    response = client.patch("/folders/inbox", json={"attributes": {"note": "x"}})
    assert response.status_code == 200


def test_create_folder_defaults_to_root_parent(client):
    response = client.post(
        "/folders",
        json={"name": "Projekte", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201
    assert response.json()["parent_id"] == "root"


def test_create_folder_publishes_event_with_actor(client, monkeypatch):
    """First-class Actor-Feld (5.4b-Voraussetzung, seit P7-S2) - der
    publizierte `folder.resource.created`-Event trägt den Ersteller als
    `actor`, nicht nur ad-hoc unter `payload["created_by"]`."""
    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)

    response = client.post(
        "/folders",
        json={"name": "Projekte", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201

    created_events = [e for e in published if e.event_type == "folder.resource.created"]
    assert len(created_events) == 1
    assert created_events[0].actor == "alice"


def test_create_folder_unknown_parent_returns_404(client):
    response = client.post(
        "/folders",
        json={"name": "X", "parent_id": "nope", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 404


def test_list_children(client):
    created = client.post(
        "/folders",
        json={"name": "Projekte", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()

    response = client.get("/folders/root/children")
    assert response.status_code == 200
    assert created["id"] in {f["id"] for f in response.json()}


def test_update_rename(client):
    created = client.post(
        "/folders",
        json={"name": "Alt", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()

    response = client.patch(f"/folders/{created['id']}", json={"name": "Neu"})
    assert response.status_code == 200
    assert response.json()["name"] == "Neu"


def test_rename_publishes_folder_updated(client, monkeypatch):
    """P90-S4 (ADR 0256): a rename is visible to watchers and the audit trail;
    a pure move publishes only `folder.resource.moved`."""
    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    created = client.post(
        "/folders",
        json={"name": "Alt", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    target = client.post(
        "/folders",
        json={"name": "Ziel", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)

    client.patch(
        f"/folders/{created['id']}", json={"name": "Neu"}, headers={"X-DMS-Principal": "alice"}
    )
    client.patch(
        f"/folders/{created['id']}",
        json={"parent_id": target["id"]},
        headers={"X-DMS-Principal": "alice"},
    )

    updated = [e for e in published if e.event_type == "folder.updated"]
    assert len(updated) == 1
    assert updated[0].payload == {"name": "Neu", "changed_fields": ["name"]}
    assert updated[0].actor == "alice"
    assert [e.event_type for e in published].count("folder.resource.moved") == 1


def test_move_to_self_returns_400(client):
    created = client.post(
        "/folders", json={"name": "X", "created_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    ).json()

    response = client.patch(f"/folders/{created['id']}", json={"parent_id": created["id"]})
    assert response.status_code == 400


def test_move_into_own_descendant_returns_400(client):
    """Regression test (Post-Roadmap Phase 38 Session 1) for a live-verified
    bug: moving a folder under one of its own deeper descendants (A -> B ->
    A) previously succeeded with 200, creating a cycle that makes both
    folders permanently undeletable."""
    parent = client.post(
        "/folders", json={"name": "A", "created_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    ).json()
    child = client.post(
        "/folders",
        json={"name": "B", "parent_id": parent["id"], "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()

    response = client.patch(f"/folders/{parent['id']}", json={"parent_id": child["id"]})
    assert response.status_code == 400


def test_delete_non_empty_folder_returns_409(client):
    parent = client.post(
        "/folders",
        json={"name": "Parent", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    client.post(
        "/folders",
        json={"name": "Child", "parent_id": parent["id"], "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.delete(f"/folders/{parent['id']}")
    assert response.status_code == 409


def test_delete_empty_folder(client):
    created = client.post(
        "/folders",
        json={"name": "Leer", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()

    response = client.delete(f"/folders/{created['id']}")
    assert response.status_code == 204
    assert client.get(f"/folders/{created['id']}").status_code == 404


def test_delete_folder_with_active_documents_returns_409(client):
    """Regression test (Phase 51 Session 3): `DELETE /folders/{id}`'s hard-
    delete path previously only ever checked for contained SUBFOLDERS
    (`repository.delete_folder`'s local `list_children` query) - documents
    live in `document-service`, a different service, and were never checked
    at all on this legacy fallback path, a real orphaning risk. The regular
    trash-based path (`POST .../trash`) is unaffected - it cascades onto
    documents itself via `document_client.cascade_trash`, exercised by
    `test_trash_and_restore_folder_calls_document_cascade` above."""
    created = client.post(
        "/folders",
        json={"name": "Mit Dokument", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    app.state.document_client.count_active.return_value = 1

    response = client.delete(f"/folders/{created['id']}")

    assert response.status_code == 409
    # Not actually deleted - still resolvable afterward, same as the
    # existing non-empty-subfolder case above.
    assert client.get(f"/folders/{created['id']}").status_code == 200


def test_trash_and_restore_folder_calls_document_cascade(client):
    """Verifiziert die Endpunkt-Verdrahtung zum Kaskaden-Aufruf an
    document-service (5.2, seit P7-S1b) - die reine Kaskaden-Logik
    (deleted_via_folder_id-Filterung etc.) prüft test_retention.py bereits
    direkt gegen das Repository."""
    parent = client.post(
        "/folders",
        json={"name": "Akte", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()

    trash_response = client.post(
        f"/folders/{parent['id']}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert trash_response.status_code == 200
    trash_result = trash_response.json()
    assert trash_result["status"] == "trashed"
    assert trash_result["folder"]["deleted_at"] is not None
    assert trash_result["approval_request_id"] is None
    assert client.get(f"/folders/{parent['id']}").status_code == 404
    app.state.document_client.cascade_trash.assert_awaited_once_with(
        [parent["id"]], via_folder_id=parent["id"], deleted_by="alice"
    )

    restore_response = client.post(f"/folders/{parent['id']}/restore")
    assert restore_response.status_code == 200
    assert restore_response.json()["deleted_at"] is None
    app.state.document_client.cascade_restore.assert_awaited_once_with(
        parent["id"], restored_by="folder-service-tests"
    )


def test_trash_folder_rejected_during_maintenance_mode(client):
    """Maintenance mode (4.8), Category A (Phase 51 Session 4, ADR 0152) -
    reads the gateway-forwarded `X-DMS-Maintenance-Active` header (no
    gateway in this test run, simulated directly), same pattern as
    `workflow-service`'s `test_start_instance_rejected_during_maintenance_
    mode`. Fires before the document-service cascade this check exists to
    guard - the folder remains untouched afterward."""
    created = client.post(
        "/folders", json={"name": "X", "created_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    ).json()

    response = client.post(
        f"/folders/{created['id']}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice", "X-DMS-Maintenance-Active": "true"},
    )

    assert response.status_code == 503
    assert client.get(f"/folders/{created['id']}").status_code == 200


def test_restore_folder_rejected_during_maintenance_mode(client):
    """Same as above, for the other endpoint that cascades into
    document-service (`cascade_restore`)."""
    created = client.post(
        "/folders", json={"name": "X", "created_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    ).json()
    client.post(
        f"/folders/{created['id']}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.post(
        f"/folders/{created['id']}/restore",
        headers={"X-DMS-Maintenance-Active": "true"},
    )

    assert response.status_code == 503


def test_trash_folder_with_approval_required_defers_execution(client):
    """Löschantrag-Workflow für reguläre Nutzer (5.2, seit P7-S1c) - echte
    Integration gegen den lokal laufenden permission-service, gleiches
    Muster wie document-service's analoger Test."""
    httpx.put(
        f"{PERMISSION_SERVICE_URL}/approval-config/folder.delete",
        json={"requires_approval": True},
        headers={"X-DMS-Principal": ROLE_ADMIN_PRINCIPAL_ID},
    )
    try:
        created = client.post(
            "/folders",
            json={"name": "X", "created_by": "alice"},
            headers={"X-DMS-Principal": "alice"},
        ).json()

        response = client.post(
            f"/folders/{created['id']}/trash",
            json={"deleted_by": "alice"},
            headers={"X-DMS-Principal": "alice"},
        )

        assert response.status_code == 200
        result = response.json()
        assert result["status"] == "pending_approval"
        assert result["approval_request_id"] is not None
        assert result["folder"] is None

        # Ordner ist weiterhin nicht gelöscht.
        assert client.get(f"/folders/{created['id']}").status_code == 200
    finally:
        httpx.put(
            f"{PERMISSION_SERVICE_URL}/approval-config/folder.delete",
            json={"requires_approval": False},
            headers={"X-DMS-Principal": ROLE_ADMIN_PRINCIPAL_ID},
        )


def test_restore_folder_not_deleted_returns_409(client):
    created = client.post(
        "/folders", json={"name": "X", "created_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    ).json()
    response = client.post(f"/folders/{created['id']}/restore")
    assert response.status_code == 409


def test_restore_unknown_folder_returns_404(client):
    response = client.post("/folders/does-not-exist/restore")
    assert response.status_code == 404


def test_list_deleted_folders_shows_only_trash(client):
    kept = client.post(
        "/folders",
        json={"name": "Bleibt", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    deleted = client.post(
        "/folders",
        json={"name": "Weg", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    client.post(
        f"/folders/{deleted['id']}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.get("/folders/deleted", params={"parent_id": "root"})

    assert response.status_code == 200
    ids = [f["id"] for f in response.json()]
    assert deleted["id"] in ids
    assert kept["id"] not in ids


def test_list_deleted_folders_without_scope_requires_parent_id(client):
    response = client.get("/folders/deleted")
    assert response.status_code == 422


def test_trash_folder_persists_deleted_by(client):
    """P15-S0-Fund: `deleted_by` wurde bislang entgegengenommen, aber nie
    tatsächlich gespeichert - Voraussetzung für den persönlichen Papierkorb
    (2.5, P15-S1)."""
    created = client.post(
        "/folders",
        json={"name": "Weg", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    client.post(
        f"/folders/{created['id']}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.get(
        "/folders/deleted", params={"scope": "personal"}, headers={"X-DMS-Principal": "alice"}
    )
    assert response.status_code == 200
    body = response.json()
    assert created["id"] in [f["id"] for f in body]
    assert next(f for f in body if f["id"] == created["id"])["deleted_by"] == "alice"


def test_list_deleted_folders_personal_scope_hides_other_users_items(client):
    own = client.post(
        "/folders",
        json={"name": "Eigener", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    other = client.post(
        "/folders",
        json={"name": "Fremder", "created_by": "bob"},
        headers={"X-DMS-Principal": "bob"},
    ).json()
    client.post(
        f"/folders/{own['id']}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    client.post(
        f"/folders/{other['id']}/trash",
        json={"deleted_by": "bob"},
        headers={"X-DMS-Principal": "bob"},
    )

    response = client.get(
        "/folders/deleted", params={"scope": "personal"}, headers={"X-DMS-Principal": "alice"}
    )

    ids = [f["id"] for f in response.json()]
    assert own["id"] in ids
    assert other["id"] not in ids


def test_list_deleted_folders_personal_scope_without_principal_returns_401(client):
    # The `client` fixture sends a default `X-DMS-Principal` (Post-Roadmap
    # Phase 38 Session 4) - explicitly overridden to empty here to actually
    # exercise the "no principal at all" case this test is named for.
    response = client.get(
        "/folders/deleted", params={"scope": "personal"}, headers={"X-DMS-Principal": ""}
    )
    assert response.status_code == 401


def test_list_deleted_folders_admin_scope_requires_role(client):
    created = client.post(
        "/folders",
        json={"name": "Weg", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    client.post(
        f"/folders/{created['id']}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.get("/folders/deleted", params={"scope": "admin"})
    assert response.status_code == 403

    response = client.get(
        "/folders/deleted", params={"scope": "admin"}, headers=DELETION_ADMIN_HEADERS
    )
    assert response.status_code == 200
    assert created["id"] in [f["id"] for f in response.json()]


def test_purge_folder_not_in_trash_returns_409(client):
    created = client.post(
        "/folders", json={"name": "X", "created_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    ).json()
    response = client.post(f"/folders/{created['id']}/purge", headers=DELETION_ADMIN_HEADERS)
    assert response.status_code == 409


def test_purge_folder_unknown_returns_404(client):
    response = client.post(
        "/folders/does-not-exist/purge",
        headers=DELETION_ADMIN_HEADERS,
    )
    assert response.status_code == 404


def test_purge_folder_without_principal_returns_401(client):
    created = client.post("/folders", json={"name": "Weg", "created_by": "alice"}).json()
    client.post(
        f"/folders/{created['id']}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    # Same default-header override as the personal-scope test above.
    response = client.post(f"/folders/{created['id']}/purge", headers={"X-DMS-Principal": ""})
    assert response.status_code == 401


def test_purge_folder_without_admin_role_returns_403(client):
    created = client.post(
        "/folders",
        json={"name": "Weg", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    client.post(
        f"/folders/{created['id']}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    response = client.post(f"/folders/{created['id']}/purge", headers={"X-DMS-Principal": "alice"})
    assert response.status_code == 403


def test_purge_folder_with_admin_role_hard_deletes(client):
    created = client.post(
        "/folders",
        json={"name": "Weg", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    client.post(
        f"/folders/{created['id']}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.post(f"/folders/{created['id']}/purge", headers=DELETION_ADMIN_HEADERS)
    assert response.status_code == 204

    still_there = client.get(
        "/folders/deleted", params={"scope": "admin"}, headers=DELETION_ADMIN_HEADERS
    ).json()
    assert created["id"] not in [f["id"] for f in still_there]
    register = client.get("/deletion-register", headers=RETENTION_ADMIN_HEADERS).json()
    entry = next(e for e in register if e["folder_id"] == created["id"])
    assert entry["trigger"] == "manual_purge"
    assert entry["triggered_by"] == DELETION_ADMIN_HEADERS["X-DMS-Principal"]


def test_purge_folder_with_remaining_child_row_returns_409(client):
    """Gleiche Sicherheitsprüfung wie die automatische Zwangslöschung
    (`_execute_or_defer_forced_deletion`/`has_any_child_folder_row`) - der
    Unterordner wird beim Trashen des Elternordners mitkaskadiert (bleibt
    aber als Zeile bestehen), ein physisches Entfernen des Elternordners
    würde sonst mit einer FK-Violation fehlschlagen."""
    parent = client.post(
        "/folders",
        json={"name": "Eltern", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    client.post(
        "/folders",
        json={"name": "Kind", "parent_id": parent["id"], "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    client.post(
        f"/folders/{parent['id']}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.post(f"/folders/{parent['id']}/purge", headers=DELETION_ADMIN_HEADERS)
    assert response.status_code == 409


def test_put_retention_sets_fields(client):
    created = client.post(
        "/folders", json={"name": "X", "created_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    ).json()

    response = client.put(
        f"/folders/{created['id']}/retention",
        json={"retention_until": "2030-01-01T00:00:00Z", "full_deletion": False, "reason": None},
        headers=RETENTION_ADMIN_HEADERS,
    )

    assert response.status_code == 200
    assert response.json()["retention_until"] is not None


def test_put_retention_requires_reason_when_configured(client):
    client.put(
        "/retention-config",
        json={"deletion_reason_required": True, "reminder_lead_days": None},
        headers=RETENTION_ADMIN_HEADERS,
    )
    created = client.post(
        "/folders", json={"name": "X", "created_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    ).json()

    response = client.put(
        f"/folders/{created['id']}/retention",
        json={"retention_until": "2030-01-01T00:00:00Z", "full_deletion": True, "reason": None},
        headers=RETENTION_ADMIN_HEADERS,
    )

    assert response.status_code == 422
    client.put(
        "/retention-config",
        json={"deletion_reason_required": False, "reminder_lead_days": None},
        headers=RETENTION_ADMIN_HEADERS,
    )


def test_put_retention_unknown_folder_returns_404(client):
    response = client.put(
        "/folders/does-not-exist/retention",
        json={"retention_until": None, "full_deletion": False, "reason": None},
        headers=RETENTION_ADMIN_HEADERS,
    )
    assert response.status_code == 404


def test_put_retention_without_permission_is_403(client):
    created = client.post(
        "/folders", json={"name": "X", "created_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    ).json()
    response = client.put(
        f"/folders/{created['id']}/retention",
        json={"retention_until": None, "full_deletion": False, "reason": None},
        headers={"X-DMS-Principal": "some-random-authenticated-caller"},
    )
    assert response.status_code == 403


LEGAL_HOLD_ADMIN_HEADERS = {"X-DMS-Principal": "folder-service-test-legal-hold-admin"}
# Post-Roadmap Phase 38 Session 3: `PUT /folders/{id}/retention`/`PUT
# /retention-config`/`PUT /trash-config` require `admin.retention` - must
# match conftest.py::RETENTION_ADMIN_PRINCIPAL_ID.
RETENTION_ADMIN_HEADERS = {"X-DMS-Principal": "folder-service-test-retention-admin"}
# Post-Roadmap Phase 39 Session 1 (ADR 0150): `GET /folders/deleted?
# scope=admin`/`POST /folders/{id}/purge` require `admin.deletion` - must
# match conftest.py::DELETION_ADMIN_PRINCIPAL_ID.
DELETION_ADMIN_HEADERS = {"X-DMS-Principal": "folder-service-test-deletion-admin"}


def test_create_legal_hold_without_permission_is_403(client):
    created = client.post(
        "/folders", json={"name": "X", "created_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    ).json()
    response = client.post(
        "/legal-holds",
        json={"folder_id": created["id"], "set_by": "alice", "reason": "Rechtsstreit"},
        headers={"X-DMS-Principal": "no-legal-hold-permission-user"},
    )
    assert response.status_code == 403


def test_legal_hold_lifecycle(client):
    created = client.post(
        "/folders", json={"name": "X", "created_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    ).json()

    create_response = client.post(
        "/legal-holds",
        json={"folder_id": created["id"], "set_by": "alice", "reason": "Rechtsstreit"},
        headers=LEGAL_HOLD_ADMIN_HEADERS,
    )
    assert create_response.status_code == 201
    hold_id = create_response.json()["id"]

    list_response = client.get(
        "/legal-holds", params={"folder_id": created["id"], "active_only": True}
    )
    assert len(list_response.json()) == 1

    release_response = client.post(
        f"/legal-holds/{hold_id}/release",
        json={"released_by": "bob"},
        headers=LEGAL_HOLD_ADMIN_HEADERS,
    )
    assert release_response.status_code == 200
    assert release_response.json()["released_at"] is not None


def test_release_legal_hold_twice_returns_409(client):
    created = client.post(
        "/folders", json={"name": "X", "created_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    ).json()
    hold_id = client.post(
        "/legal-holds",
        json={"folder_id": created["id"], "set_by": "alice", "reason": None},
        headers=LEGAL_HOLD_ADMIN_HEADERS,
    ).json()["id"]
    client.post(
        f"/legal-holds/{hold_id}/release",
        json={"released_by": "bob"},
        headers=LEGAL_HOLD_ADMIN_HEADERS,
    )

    response = client.post(
        f"/legal-holds/{hold_id}/release",
        json={"released_by": "bob"},
        headers=LEGAL_HOLD_ADMIN_HEADERS,
    )
    assert response.status_code == 409


def test_create_legal_hold_unknown_folder_returns_404(client):
    response = client.post(
        "/legal-holds",
        json={"folder_id": "does-not-exist", "set_by": "alice", "reason": None},
        headers=LEGAL_HOLD_ADMIN_HEADERS,
    )
    assert response.status_code == 404


def test_deletion_register_lists_entries(client):
    created = client.post(
        "/folders", json={"name": "X", "created_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    ).json()
    client.put(
        f"/folders/{created['id']}/retention",
        json={"retention_until": None, "full_deletion": True, "reason": "Aufgeräumt"},
    )
    # Direkt terminiert, aber noch nicht fällig - Löschregister bleibt leer.
    response = client.get(
        "/deletion-register", params={"folder_id": created["id"]}, headers=RETENTION_ADMIN_HEADERS
    )
    assert response.status_code == 200
    assert response.json() == []


def test_reconcile_restore_deletion_requires_admin_role(client):
    created = client.post(
        "/folders", json={"name": "X", "created_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    ).json()
    response = client.post(
        f"/folders/{created['id']}/reconcile-restore-deletion",
        json={"original_entry_id": "led-1", "reason": None},
    )
    assert response.status_code == 403
    assert client.get(f"/folders/{created['id']}").status_code == 200


def test_reconcile_restore_deletion_performs_real_forced_deletion(client):
    """10.4/P11-S4: derselbe Mechanismus wie die ursprüngliche Zwangslöschung
    - Ordner ist danach wirklich weg, mit echtem DeletionRegisterEntry."""
    created = client.post(
        "/folders", json={"name": "X", "created_by": "alice"}, headers={"X-DMS-Principal": "alice"}
    ).json()

    response = client.post(
        f"/folders/{created['id']}/reconcile-restore-deletion",
        json={"original_entry_id": "led-42", "reason": "Restore-Abgleich"},
        headers={"X-DMS-Roles": "dms-admin"},
    )
    assert response.status_code == 204
    assert client.get(f"/folders/{created['id']}").status_code == 404

    register = client.get(
        "/deletion-register", params={"folder_id": created["id"]}, headers=RETENTION_ADMIN_HEADERS
    ).json()
    assert len(register) == 1
    assert register[0]["trigger"] == "forced_deletion"
    assert register[0]["triggered_by"] == "system:restore-reconciliation"


def test_reconcile_restore_deletion_unknown_folder_returns_404(client):
    response = client.post(
        "/folders/does-not-exist/reconcile-restore-deletion",
        json={"original_entry_id": "led-1", "reason": None},
        headers={"X-DMS-Roles": "dms-admin"},
    )
    assert response.status_code == 404
    assert client.get("/deletion-register", headers=RETENTION_ADMIN_HEADERS).json() == []


def test_retention_config_get_and_put(client):
    response = client.put(
        "/retention-config",
        json={
            "deletion_reason_required": True,
            "reminder_lead_days": 5,
            "deletion_reason_catalog": ["Vorgang abgeschlossen"],
        },
        headers=RETENTION_ADMIN_HEADERS,
    )
    assert response.status_code == 200
    assert response.json()["reminder_lead_days"] == 5
    assert response.json()["deletion_reason_catalog"] == ["Vorgang abgeschlossen"]

    get_response = client.get("/retention-config")
    assert get_response.json()["deletion_reason_required"] is True
    assert get_response.json()["deletion_reason_catalog"] == ["Vorgang abgeschlossen"]
    client.put(
        "/retention-config",
        json={"deletion_reason_required": False, "reminder_lead_days": None},
        headers=RETENTION_ADMIN_HEADERS,
    )


FOLDER_CONFIG_ADMIN_HEADERS = {"X-DMS-Principal": "folder-service-test-folder-config-admin"}


def test_get_folder_publishes_viewed_event(client, monkeypatch):
    """P71-S2: forensic-trace coverage gap closed - mirrors
    `document_service.get_document`'s own `document.viewed` exactly, only
    on the single retrieval, never on `GET /folders/{id}/children`."""
    folder_id = client.post(
        "/folders",
        json={"name": "Akten", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()["id"]

    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)

    response = client.get(f"/folders/{folder_id}", headers={"X-DMS-Principal": "bob"})

    assert response.status_code == 200
    viewed_events = [e for e in published if e.event_type == "folder.viewed"]
    assert len(viewed_events) == 1
    assert viewed_events[0].actor == "bob"


def test_list_children_does_not_publish_viewed_event(client, monkeypatch):
    """The listing route must NOT fire `folder.viewed` per child - same
    "avoid dozens of events per listing" reasoning as document-service's
    own precedent."""
    parent_id = client.post(
        "/folders",
        json={"name": "Eltern", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()["id"]
    client.post(
        "/folders",
        json={"name": "Kind", "created_by": "alice", "parent_id": parent_id},
        headers={"X-DMS-Principal": "alice"},
    )

    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)

    response = client.get(f"/folders/{parent_id}/children")

    assert response.status_code == 200
    assert [e for e in published if e.event_type == "folder.viewed"] == []


def test_get_folder_does_not_publish_viewed_event_when_disabled(client, monkeypatch):
    client.put(
        "/audit-trace-config", json={"log_viewed": False}, headers=FOLDER_CONFIG_ADMIN_HEADERS
    )
    folder_id = client.post(
        "/folders",
        json={"name": "Akten2", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()["id"]

    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)

    try:
        response = client.get(f"/folders/{folder_id}")
        assert response.status_code == 200
        assert [e for e in published if e.event_type == "folder.viewed"] == []
    finally:
        client.put(
            "/audit-trace-config", json={"log_viewed": True}, headers=FOLDER_CONFIG_ADMIN_HEADERS
        )


def test_audit_trace_config_get_and_put(client):
    response = client.put(
        "/audit-trace-config", json={"log_viewed": False}, headers=FOLDER_CONFIG_ADMIN_HEADERS
    )
    assert response.status_code == 200
    assert response.json()["log_viewed"] is False
    assert client.get("/audit-trace-config").json()["log_viewed"] is False
    client.put(
        "/audit-trace-config", json={"log_viewed": True}, headers=FOLDER_CONFIG_ADMIN_HEADERS
    )


def test_put_audit_trace_config_without_permission_is_403(client):
    response = client.put(
        "/audit-trace-config",
        json={"log_viewed": False},
        headers={"X-DMS-Principal": "some-random-authenticated-caller"},
    )
    assert response.status_code == 403


def test_put_audit_trace_config_without_principal_is_401(client):
    response = client.put(
        "/audit-trace-config", json={"log_viewed": False}, headers={"X-DMS-Principal": ""}
    )
    assert response.status_code == 401


def test_trash_config_get_and_put(client):
    response = client.put(
        "/trash-config", json={"restore_period_days": 10}, headers=RETENTION_ADMIN_HEADERS
    )
    assert response.status_code == 200
    assert response.json()["restore_period_days"] == 10
    client.put("/trash-config", json={"restore_period_days": 30}, headers=RETENTION_ADMIN_HEADERS)


def test_put_retention_config_without_permission_is_403(client):
    response = client.put(
        "/retention-config",
        json={"deletion_reason_required": True, "reminder_lead_days": None},
        headers={"X-DMS-Principal": "some-random-authenticated-caller"},
    )
    assert response.status_code == 403


def test_put_trash_config_without_permission_is_403(client):
    response = client.put(
        "/trash-config",
        json={"restore_period_days": 10},
        headers={"X-DMS-Principal": "some-random-authenticated-caller"},
    )
    assert response.status_code == 403


def _create_folder(client, *, name, parent_id="root", object_type_id=None):
    response = client.post(
        "/folders",
        json={
            "name": name,
            "parent_id": parent_id,
            "object_type_id": object_type_id,
            "attributes": {},
            "created_by": "alice",
        },
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201
    return response.json()


def test_create_and_list_folder_template(client):
    projekte = _create_folder(client, name="Projekte")
    _create_folder(client, name="Vertraege", parent_id=projekte["id"])

    response = client.post(
        "/folder-templates",
        json={
            "source_folder_id": projekte["id"],
            "name": "Aktenplan-Rohbau",
            "description": "Standard-Struktur",
            "created_by": "alice",
        },
        headers={"X-DMS-Principal": "folder-service-test-object-config-admin"},
    )
    assert response.status_code == 201
    template = response.json()
    assert template["name"] == "Aktenplan-Rohbau"

    listed = client.get("/folder-templates").json()
    assert [t["id"] for t in listed] == [template["id"]]


def test_create_folder_template_unknown_source_returns_404(client):
    response = client.post(
        "/folder-templates",
        json={
            "source_folder_id": "does-not-exist",
            "name": "X",
            "description": None,
            "created_by": "alice",
        },
        headers={"X-DMS-Principal": "folder-service-test-object-config-admin"},
    )
    assert response.status_code == 404


def test_get_folder_template_returns_structure(client):
    projekte = _create_folder(client, name="Projekte")
    _create_folder(client, name="Vertraege", parent_id=projekte["id"])
    template = client.post(
        "/folder-templates",
        json={
            "source_folder_id": projekte["id"],
            "name": "Vorlage",
            "description": None,
            "created_by": "alice",
        },
        headers={"X-DMS-Principal": "folder-service-test-object-config-admin"},
    ).json()

    response = client.get(f"/folder-templates/{template['id']}")

    assert response.status_code == 200
    body = response.json()
    assert body["structure"]["name"] == "Projekte"
    assert body["structure"]["children"][0]["name"] == "Vertraege"
    assert body["structure"]["children"][0]["object_type_id"] is None


def test_get_folder_template_returns_404_for_unknown_id(client):
    response = client.get("/folder-templates/does-not-exist")
    assert response.status_code == 404


def test_delete_folder_template(client):
    projekte = _create_folder(client, name="Projekte")
    template = client.post(
        "/folder-templates",
        json={
            "source_folder_id": projekte["id"],
            "name": "Vorlage",
            "description": None,
            "created_by": "alice",
        },
        headers={"X-DMS-Principal": "folder-service-test-object-config-admin"},
    ).json()

    response = client.delete(
        f"/folder-templates/{template['id']}",
        headers={"X-DMS-Principal": "folder-service-test-object-config-admin"},
    )

    assert response.status_code == 204
    assert client.get("/folder-templates").json() == []


def test_delete_folder_template_returns_404_for_unknown_id(client):
    response = client.delete(
        "/folder-templates/does-not-exist",
        headers={"X-DMS-Principal": "folder-service-test-object-config-admin"},
    )
    assert response.status_code == 404


def test_apply_folder_template_creates_folders_under_target(client):
    projekte = _create_folder(client, name="Projekte")
    _create_folder(client, name="Vertraege", parent_id=projekte["id"])
    template = client.post(
        "/folder-templates",
        json={
            "source_folder_id": projekte["id"],
            "name": "Vorlage",
            "description": None,
            "created_by": "alice",
        },
        headers={"X-DMS-Principal": "folder-service-test-object-config-admin"},
    ).json()
    target = _create_folder(client, name="Neues Projekt")

    response = client.post(
        f"/folder-templates/{template['id']}/apply",
        json={"target_parent_id": target["id"], "created_by": "bob"},
        headers={"X-DMS-Principal": "bob"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["created_count"] == 2
    assert body["root_folder"]["name"] == "Projekte"
    assert body["root_folder"]["parent_id"] == target["id"]

    children = client.get(f"/folders/{body['root_folder']['id']}/children").json()
    assert [c["name"] for c in children] == ["Vertraege"]
    # Angewendete Ordner sind unabhängige Kopien - keine Attributwerte aus
    # dem Rohbau übernommen (es gab keine), aber auch keine Verknüpfung
    # zurück zur Vorlage.
    assert children[0]["attributes"] == {}


def test_apply_folder_template_unknown_template_returns_404(client):
    target = _create_folder(client, name="Ziel")
    response = client.post(
        "/folder-templates/does-not-exist/apply",
        json={"target_parent_id": target["id"], "created_by": "bob"},
        headers={"X-DMS-Principal": "bob"},
    )
    assert response.status_code == 404


def test_get_breadcrumb_returns_ancestor_chain_root_first(client):
    """Phase 79 Session 1 - closes ADR 0015's own long-standing "no endpoint
    for breadcrumb/full path" gap."""
    top = _create_folder(client, name="Top")
    middle = _create_folder(client, name="Mitte", parent_id=top["id"])
    leaf = _create_folder(client, name="Blatt", parent_id=middle["id"])

    response = client.get(f"/folders/{leaf['id']}/breadcrumb")

    assert response.status_code == 200
    ids = [f["id"] for f in response.json()]
    names = [f["name"] for f in response.json()]
    assert ids == ["root", top["id"], middle["id"], leaf["id"]]
    assert names[1:] == ["Top", "Mitte", "Blatt"]


def test_get_breadcrumb_for_root_itself_returns_single_entry(client):
    response = client.get("/folders/root/breadcrumb")
    assert response.status_code == 200
    assert [f["id"] for f in response.json()] == ["root"]


def test_get_breadcrumb_for_unknown_folder_returns_404(client):
    response = client.get("/folders/does-not-exist/breadcrumb")
    assert response.status_code == 404


def test_apply_folder_template_unknown_target_returns_404(client):
    projekte = _create_folder(client, name="Projekte")
    template = client.post(
        "/folder-templates",
        json={
            "source_folder_id": projekte["id"],
            "name": "Vorlage",
            "description": None,
            "created_by": "alice",
        },
        headers={"X-DMS-Principal": "folder-service-test-object-config-admin"},
    ).json()

    response = client.post(
        f"/folder-templates/{template['id']}/apply",
        json={"target_parent_id": "does-not-exist", "created_by": "bob"},
        headers={"X-DMS-Principal": "bob"},
    )

    assert response.status_code == 404


# --- Hand folders (14.2, post-roadmap phase 31 session 7, ADR 0118) ---


def test_add_folder_document_reference_without_permission_is_403(client):
    folder = _create_folder(client, name="Handakte-Test")
    response = client.post(
        f"/folders/{folder['id']}/document-references",
        json={"document_id": "doc-1", "added_by": "alice"},
        headers={"X-DMS-Principal": f"principal-{uuid.uuid4().hex[:8]}"},
    )
    assert response.status_code == 403


def test_add_folder_document_reference_without_principal_is_401(client):
    folder = _create_folder(client, name="Handakte-Test")
    # Same default-header override as the personal-scope/purge tests above.
    response = client.post(
        f"/folders/{folder['id']}/document-references",
        json={"document_id": "doc-1", "added_by": "alice"},
        headers={"X-DMS-Principal": ""},
    )
    assert response.status_code == 401


def test_add_folder_document_reference_unknown_document_returns_400(client):
    folder = _create_folder(client, name="Handakte-Test")
    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_folder_permission(
        principal,
        folder["id"],
        permissions=["folder.document_reference.write", "folder.document_reference.read"],
    )
    # `client` fixture's fake_document_client.get defaults to None ("unknown").

    response = client.post(
        f"/folders/{folder['id']}/document-references",
        json={"document_id": "doc-unknown", "added_by": principal},
        headers={"X-DMS-Principal": principal},
    )
    assert response.status_code == 400


def test_add_folder_document_reference_unknown_folder_returns_404(client):
    """404 (folder existence) is checked before 403 (folder-scoped
    permission) - resolving whether the resource even exists has to happen
    before asking "does X have permission on it", so no grant is needed
    here at all to observe the 404."""
    response = client.post(
        "/folders/does-not-exist/document-references",
        json={"document_id": "doc-1", "added_by": "alice"},
        headers={"X-DMS-Principal": f"principal-{uuid.uuid4().hex[:8]}"},
    )
    assert response.status_code == 404


def test_folder_document_reference_lifecycle(client):
    """Add, resolve live document metadata, list (including a removed
    entry, soft-removed for traceability), remove, 404 on a second removal
    of the same reference."""
    folder = _create_folder(client, name="Handakte-Test")
    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_folder_permission(
        principal,
        folder["id"],
        permissions=["folder.document_reference.write", "folder.document_reference.read"],
    )
    app.state.document_client.get.return_value = {
        "current_version_number": 3,
        "deleted_at": None,
    }

    add_response = client.post(
        f"/folders/{folder['id']}/document-references",
        json={"document_id": "doc-1", "added_by": principal},
        headers={"X-DMS-Principal": principal},
    )
    assert add_response.status_code == 201
    body = add_response.json()
    assert body["document_id"] == "doc-1"
    assert body["current_version_number"] == 3
    assert body["removed_at"] is None

    list_response = client.get(
        f"/folders/{folder['id']}/document-references",
        headers={"X-DMS-Principal": principal},
    )
    assert list_response.status_code == 200
    assert len(list_response.json()) == 1

    remove_response = client.request(
        "DELETE",
        f"/folders/{folder['id']}/document-references/doc-1",
        json={"removed_by": principal},
        headers={"X-DMS-Principal": principal},
    )
    assert remove_response.status_code == 200
    assert remove_response.json()["removed_at"] is not None

    # Soft-removed - still listed, not gone.
    list_after_remove = client.get(
        f"/folders/{folder['id']}/document-references",
        headers={"X-DMS-Principal": principal},
    ).json()
    assert len(list_after_remove) == 1
    assert list_after_remove[0]["removed_at"] is not None

    second_remove = client.request(
        "DELETE",
        f"/folders/{folder['id']}/document-references/doc-1",
        json={"removed_by": principal},
        headers={"X-DMS-Principal": principal},
    )
    assert second_remove.status_code == 404


def test_list_folder_document_references_without_permission_is_403(client):
    folder = _create_folder(client, name="Handakte-Test")
    response = client.get(
        f"/folders/{folder['id']}/document-references",
        headers={"X-DMS-Principal": f"principal-{uuid.uuid4().hex[:8]}"},
    )
    assert response.status_code == 403


def test_folder_read_permission_does_not_grant_write(client):
    """`folder.document_reference.read` alone must not be enough to curate
    the compilation - only `folder.document_reference.write` may add/
    remove references."""
    folder = _create_folder(client, name="Handakte-Test")
    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_folder_permission(
        principal, folder["id"], permissions=["folder.document_reference.read"]
    )

    list_response = client.get(
        f"/folders/{folder['id']}/document-references",
        headers={"X-DMS-Principal": principal},
    )
    assert list_response.status_code == 200

    add_response = client.post(
        f"/folders/{folder['id']}/document-references",
        json={"document_id": "doc-1", "added_by": principal},
        headers={"X-DMS-Principal": principal},
    )
    assert add_response.status_code == 403


def test_the_deletion_register_needs_deletion_or_retention_administration(client):
    """P106-S3 (ADR 0290): readable by anyone who reached the service until
    then; now deletion or retention administration."""
    assert client.get("/deletion-register", headers={"X-DMS-Principal": ""}).status_code == 401
    other = {"X-DMS-Principal": "folder-service-test-nobody"}
    assert client.get("/deletion-register", headers=other).status_code == 403


def test_all_document_references_are_for_services_only(client):
    """P107-S1 (ADR 0291): search-service's reindex pages through every active
    hand-folder reference; an end user may not."""
    assert (
        client.get("/document-references", headers={"X-DMS-Principal": "alice"}).status_code == 403
    )
    response = client.get(
        "/document-references", params={"limit": 5}, headers={"X-DMS-Principal": "search-service"}
    )
    assert response.status_code == 200 and isinstance(response.json(), list)


def test_a_move_into_a_full_filing_area_is_refused(client):
    """P107-S2 (ADR 0291): a folder changing area asks document-service about
    the target's storage quota first and reports the move after it; within
    one area nothing is asked."""

    def folder(name, parent=None):
        body = {"name": name, "created_by": "alice", **({"parent_id": parent} if parent else {})}
        return client.post("/folders", json=body, headers={"X-DMS-Principal": "alice"}).json()

    source_area = folder(f"Quelle-{uuid.uuid4().hex[:6]}")
    target_area = folder(f"Ziel-{uuid.uuid4().hex[:6]}")
    moving = folder("Akte", source_area["id"])
    sibling = folder("Neben", source_area["id"])
    quota = app.state.document_client.folder_move_quota
    quota.return_value = httpx.Response(507, json={"detail": "Der Bereich „Ziel“ ist voll"})

    refused = client.patch(f"/folders/{moving['id']}", json={"parent_id": target_area["id"]})
    assert refused.status_code == 507 and "ist voll" in refused.json()["detail"]
    kwargs = quota.await_args.kwargs
    assert (kwargs["source_area_id"], kwargs["target_area_id"]) == (
        source_area["id"],
        target_area["id"],
    )
    assert kwargs["apply"] is False and moving["id"] in quota.await_args.args[0]

    quota.reset_mock()
    within = client.patch(f"/folders/{moving['id']}", json={"parent_id": sibling["id"]})
    assert within.status_code == 200 and quota.await_count == 0

    quota.return_value = httpx.Response(200, json={"moved_bytes": 0})
    moved = client.patch(f"/folders/{moving['id']}", json={"parent_id": target_area["id"]})
    assert moved.status_code == 200, moved.text
    assert [c.kwargs["apply"] for c in quota.await_args_list] == [False, True]


def test_a_files_medium_comes_from_its_subtree(client):
    """P108-S6 (ADR 0292): document-service counts the media of the folder
    and every live folder below; a deleted subfolder doesn't count."""
    akte = client.post("/folders", json={"name": "Bauakte", "created_by": "alice"}).json()
    sub = client.post(
        "/folders", json={"name": "Vorgang", "parent_id": akte["id"], "created_by": "alice"}
    ).json()
    gone = client.post(
        "/folders", json={"name": "Alt", "parent_id": akte["id"], "created_by": "alice"}
    ).json()
    client.delete(f"/folders/{gone['id']}")
    app.state.document_client.media.return_value = {
        "counts": {"electronic": 2, "paper": 1, "hybrid": 0},
        "medium": "hybrid",
    }
    response = client.get(f"/folders/{akte['id']}/medium")
    assert response.status_code == 200, response.text
    assert response.json()["medium"] == "hybrid"
    [ids] = app.state.document_client.media.call_args.args
    assert set(ids) == {akte["id"], sub["id"]}
    assert client.get("/folders/unknown-folder/medium").status_code == 404

    app.state.document_client.media.side_effect = httpx.ConnectError("down")
    assert client.get(f"/folders/{akte['id']}/medium").status_code == 503
