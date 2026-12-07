"""Reorganisation endpoints (P105-S61, ADR 0289 Decision 7).

reorg-service calls them on its run's starter's behalf: services only, the
starter's own `folder.write` decides, a move takes the PATCH path."""

import time
import uuid

import httpx
import pytest
from dms_eventbus_client import Event
from fastapi.testclient import TestClient
from folder_service.main import app
from folder_service.settings import Settings

settings = Settings()
PERMISSION_SERVICE_URL = settings.permission_service_base_url
OBJECT_TYPE_SERVICE_URL = settings.object_type_service_base_url
OBJECT_CONFIG_ADMIN_HEADERS = {"X-DMS-Principal": "folder-service-test-object-config-admin"}

STARTER = "reorg-starter"
REORG = {"X-DMS-Principal": "reorg-service", "X-DMS-On-Behalf-Of": STARTER}
ATTRIBUTE = "Federführung"


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "folder-service-tests"}) as c:
        yield c


@pytest.fixture
def published(monkeypatch):
    events: list[Event] = []
    original = app.state.event_bus.publish

    async def capture(subject: str, data: bytes) -> None:
        events.append(Event.from_bytes(data))
        await original(subject, data)

    monkeypatch.setattr(app.state.event_bus, "publish", capture)
    return events


@pytest.fixture
def object_type_id():
    with httpx.Client(
        base_url=OBJECT_TYPE_SERVICE_URL, timeout=10.0, headers=OBJECT_CONFIG_ADMIN_HEADERS
    ) as oc:
        response = oc.post(
            "/object-types",
            json={
                "name": f"Reorg-Akte-{uuid.uuid4().hex[:6]}",
                "applies_to": "folder",
                "attributes": [{"name": ATTRIBUTE, "type": "string", "required": False}],
            },
        )
        response.raise_for_status()
        type_id = response.json()["id"]
        yield type_id
        oc.delete(f"/object-types/{type_id}")


def _folder(client, name: str, parent_id: str = "root", **extra) -> dict:
    response = client.post("/folders", json={"name": name, "parent_id": parent_id, **extra})
    assert response.status_code == 201, response.text
    folder = response.json()
    # Folder resource nodes arrive via `folder.resource.created`.
    for _ in range(50):
        if httpx.get(f"{PERMISSION_SERVICE_URL}/resources/{folder['id']}").status_code == 200:
            return folder
        time.sleep(0.1)
    raise AssertionError(f"resource node for {folder['id']} never appeared")


def test_user_principals_are_refused(client):
    folder = _folder(client, "Akte")
    user = {"X-DMS-Principal": "alice"}
    body = {"folder_ids": [folder["id"]], "attribute": ATTRIBUTE}
    assert client.post("/reorg/folders/details", json=body, headers=user).status_code == 403
    assert (
        client.post(
            f"/reorg/folders/{folder['id']}/check-move",
            json={"new_parent_id": "root"},
            headers=user,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/reorg/folders/{folder['id']}/reassign",
            json={"attribute": ATTRIBUTE, "value": "A", "run_id": "r1"},
            headers=user,
        ).status_code
        == 403
    )


def test_details_report_value_and_definedness(client, object_type_id):
    typed = _folder(
        client, "Typisiert", object_type_id=object_type_id, attributes={ATTRIBUTE: "Amt 1"}
    )
    untyped = _folder(client, "Ohne Typ")
    response = client.post(
        "/reorg/folders/details",
        json={"folder_ids": [typed["id"], untyped["id"], "gibt-es-nicht"], "attribute": ATTRIBUTE},
        headers=REORG,
    )
    assert response.status_code == 200
    assert response.json()["folders"] == [
        {
            "id": typed["id"],
            "name": "Typisiert",
            "parent_id": "root",
            "object_type_id": object_type_id,
            "value": "Amt 1",
            "attribute_defined": True,
        },
        {
            "id": untyped["id"],
            "name": "Ohne Typ",
            "parent_id": "root",
            "object_type_id": None,
            "value": None,
            "attribute_defined": False,
        },
    ]


def test_check_move_reports_reasons_and_changes_nothing(client):
    parent = _folder(client, "Eltern")
    child = _folder(client, "Kind", parent["id"])
    target = _folder(client, "Ziel")

    ok = client.post(
        f"/reorg/folders/{parent['id']}/check-move",
        json={"new_parent_id": target["id"]},
        headers=REORG,
    )
    assert ok.json() == {"ok": True, "reason": None}
    assert client.get(f"/folders/{parent['id']}").json()["parent_id"] == "root"

    into_subtree = client.post(
        f"/reorg/folders/{parent['id']}/check-move",
        json={"new_parent_id": child["id"]},
        headers=REORG,
    ).json()
    assert into_subtree["ok"] is False
    assert "Zyklus" in into_subtree["reason"]

    unknown = client.post(
        f"/reorg/folders/{parent['id']}/check-move",
        json={"new_parent_id": "gibt-es-nicht"},
        headers=REORG,
    ).json()
    assert unknown["ok"] is False

    protected = client.post(
        "/reorg/folders/inbox/check-move", json={"new_parent_id": target["id"]}, headers=REORG
    ).json()
    assert protected["ok"] is False

    assert (
        client.post(
            "/reorg/folders/gibt-es-nicht/check-move",
            json={"new_parent_id": target["id"]},
            headers=REORG,
        ).status_code
        == 404
    )


def test_the_starters_folder_write_on_the_new_parent_is_checked(client):
    folder = _folder(client, "Akte")
    closed = _folder(client, "Geschlossen")
    # Out of the "everyone" grant, like a teamspace root.
    httpx.patch(
        f"{PERMISSION_SERVICE_URL}/resources/{closed['id']}", json={"inherit": False}
    ).raise_for_status()

    check = client.post(
        f"/reorg/folders/{folder['id']}/check-move",
        json={"new_parent_id": closed["id"]},
        headers=REORG,
    ).json()
    assert check["ok"] is False
    assert "folder.write" in check["reason"]

    response = client.post(
        f"/reorg/folders/{folder['id']}/reassign",
        json={"new_parent_id": closed["id"], "attribute": ATTRIBUTE, "value": None, "run_id": "r"},
        headers=REORG,
    )
    assert response.status_code == 403
    assert client.get(f"/folders/{folder['id']}").json()["parent_id"] == "root"


def test_reassign_moves_sets_the_attribute_and_is_idempotent(client, object_type_id, published):
    old_place = _folder(client, "Amt alt")
    new_place = _folder(client, "Amt neu")
    folder = _folder(
        client,
        "Akte",
        old_place["id"],
        object_type_id=object_type_id,
        attributes={ATTRIBUTE: "Amt alt"},
    )
    body = {
        "new_parent_id": new_place["id"],
        "attribute": ATTRIBUTE,
        "value": "Amt neu",
        "run_id": "run-1",
    }

    first = client.post(f"/reorg/folders/{folder['id']}/reassign", json=body, headers=REORG)
    assert first.status_code == 200, first.text
    assert first.json() == {
        "id": folder["id"],
        "moved": True,
        "old_parent_id": old_place["id"],
        "changed": True,
        "old_value": "Amt alt",
        "new_value": "Amt neu",
        "skipped": None,
    }
    stored = client.get(f"/folders/{folder['id']}").json()
    assert stored["parent_id"] == new_place["id"]
    assert stored["attributes"][ATTRIBUTE] == "Amt neu"

    moved_events = [e for e in published if e.event_type == "folder.resource.moved"]
    assert [e.payload for e in moved_events] == [
        {"resource_id": folder["id"], "new_parent_id": new_place["id"]}
    ]
    reassigned = [e for e in published if e.event_type == "folder.reassigned"]
    assert len(reassigned) == 1
    assert reassigned[0].actor == STARTER
    assert reassigned[0].payload == {
        "run_id": "run-1",
        "attribute": ATTRIBUTE,
        "old_value": "Amt alt",
        "new_value": "Amt neu",
        "old_parent_id": old_place["id"],
        "new_parent_id": new_place["id"],
        "moved": True,
        "changed": True,
    }

    published.clear()
    second = client.post(f"/reorg/folders/{folder['id']}/reassign", json=body, headers=REORG)
    assert second.status_code == 200
    assert second.json()["moved"] is False
    assert second.json()["changed"] is False
    assert second.json()["new_value"] == "Amt neu"
    assert published == []


def test_reassign_skips_an_undefined_attribute_but_still_moves(client):
    target = _folder(client, "Ziel")
    folder = _folder(client, "Ohne Typ")
    response = client.post(
        f"/reorg/folders/{folder['id']}/reassign",
        json={
            "new_parent_id": target["id"],
            "attribute": ATTRIBUTE,
            "value": "Amt neu",
            "run_id": "run-2",
        },
        headers=REORG,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["moved"] is True
    assert body["changed"] is False
    assert body["skipped"] == "attribute_not_defined"
    stored = client.get(f"/folders/{folder['id']}").json()
    assert stored["parent_id"] == target["id"]
    assert ATTRIBUTE not in stored["attributes"]


def test_reassign_refuses_a_move_into_its_own_subtree(client):
    parent = _folder(client, "Eltern")
    child = _folder(client, "Kind", parent["id"])
    response = client.post(
        f"/reorg/folders/{parent['id']}/reassign",
        json={"new_parent_id": child["id"], "attribute": ATTRIBUTE, "value": None, "run_id": "r"},
        headers=REORG,
    )
    assert response.status_code == 409
    assert "Zyklus" in response.json()["detail"]
    assert client.get(f"/folders/{parent['id']}").json()["parent_id"] == "root"


def test_reassign_unknown_folder_is_404(client):
    response = client.post(
        "/reorg/folders/gibt-es-nicht/reassign",
        json={"attribute": ATTRIBUTE, "value": "A", "run_id": "r"},
        headers=REORG,
    )
    assert response.status_code == 404
