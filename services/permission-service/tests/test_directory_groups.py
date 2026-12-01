"""Directory groups (P105-S9, ADR 0284 Decision 3): auth-service mirrors the
AD/LDAP groups here; they are read-only, their members follow the directory,
and role assignments to them grant rights like any group's."""

import pytest
from fastapi.testclient import TestClient
from permission_service.main import app
from permission_service.settings import ROOT_RESOURCE_ID

AUTH = {"X-DMS-Principal": "auth-service"}


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def admin(client) -> dict[str, str]:
    roles = client.get("/roles").json()
    role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-users")
    client.post(
        "/role-assignments",
        json={
            "principal_type": "user",
            "principal_id": "admin",
            "role_id": role_id,
            "resource_id": ROOT_RESOURCE_ID,
        },
    )
    return {"X-DMS-Principal": "admin"}


def _mirror(client, groups):
    response = client.put("/directory-groups", json={"groups": groups}, headers=AUTH)
    assert response.status_code == 200, response.text
    return response.json()


def _group(client, external_id):
    return next((g for g in client.get("/groups").json() if g["external_id"] == external_id), None)


def _allowed(client, principal_id, permission="dir_read"):
    return client.get(
        "/check",
        params={
            "principal_id": principal_id,
            "resource_id": ROOT_RESOURCE_ID,
            "permission": permission,
        },
    ).json()["allowed"]


def test_only_auth_service_may_mirror(client, admin):
    body = {"groups": []}
    assert client.put("/directory-groups", json=body).status_code == 401
    assert client.put("/directory-groups", json=body, headers=admin).status_code == 403
    on_behalf = {**AUTH, "X-DMS-On-Behalf-Of": "admin"}
    assert client.put("/directory-groups", json=body, headers=on_behalf).status_code == 403


def test_mirror_creates_follows_and_grants(client, admin):
    result = _mirror(
        client, [{"external_id": "g-bau", "name": "Bauamt", "members": ["anna", "bernd"]}]
    )
    assert result["created"] == ["Bauamt"] and result["members_added"] == 2
    group = _group(client, "g-bau")
    assert group["source"] == "directory" and group["in_directory"] is True

    role = client.post(
        "/roles", json={"name": "DirReader", "permissions": ["dir_read"]}, headers=admin
    ).json()["role"]
    client.post(
        "/role-assignments",
        json={
            "principal_type": "group",
            "principal_id": group["id"],
            "role_id": role["id"],
            "resource_id": ROOT_RESOURCE_ID,
        },
    )
    assert _allowed(client, "anna") and _allowed(client, "bernd")

    # bernd leaves the group in AD, carla joins; the group is renamed.
    result = _mirror(
        client, [{"external_id": "g-bau", "name": "Bauamt Nord", "members": ["anna", "carla"]}]
    )
    assert result["renamed"] == ["Bauamt Nord"]
    assert result["members_added"] == 1 and result["members_removed"] == 1
    assert not _allowed(client, "bernd")
    assert _allowed(client, "carla")
    members = {m["principal_id"] for m in client.get(f"/groups/{group['id']}/members").json()}
    assert members == {"anna", "carla"}

    # Unchanged state: nothing changes.
    again = _mirror(
        client, [{"external_id": "g-bau", "name": "Bauamt Nord", "members": ["anna", "carla"]}]
    )
    assert again["members_added"] == 0 and again["members_removed"] == 0


def test_directory_groups_are_read_only(client, admin):
    _mirror(client, [{"external_id": "g-k", "name": "Kaemmerei", "members": ["dora"]}])
    group = _group(client, "g-k")
    add = client.post(f"/groups/{group['id']}/members", json={"principal_id": "x"}, headers=admin)
    assert add.status_code == 409 and "Verzeichnis" in add.json()["detail"]
    remove = client.delete(f"/groups/{group['id']}/members/dora", headers=admin)
    assert remove.status_code == 409
    assert client.delete(f"/groups/{group['id']}", headers=admin).status_code == 409
    # The org-unit flag stays an admin's choice.
    patched = client.patch(f"/groups/{group['id']}", json={"is_org_unit": True}, headers=admin)
    assert patched.status_code == 200 and patched.json()["is_org_unit"] is True


def test_a_group_leaving_the_directory_loses_its_members(client, admin):
    _mirror(
        client,
        [
            {"external_id": "g-a", "name": "Amtsleitung", "members": ["carla"]},
            {"external_id": "g-x", "name": "Projekt", "members": ["anna"]},
        ],
    )
    kept = _group(client, "g-a")
    role = client.post(
        "/roles", json={"name": "DirLead", "permissions": ["dir_lead"]}, headers=admin
    ).json()["role"]
    client.post(
        "/role-assignments",
        json={
            "principal_type": "group",
            "principal_id": kept["id"],
            "role_id": role["id"],
            "resource_id": ROOT_RESOURCE_ID,
        },
    )
    assert _allowed(client, "carla", "dir_lead")

    result = _mirror(client, [])
    # With an assignment: kept, marked, empty. Without: deleted.
    assert result["left_directory"] == ["Amtsleitung"]
    assert result["deleted"] == ["Projekt"]
    assert result["members_removed"] == 2
    assert _group(client, "g-x") is None
    marked = _group(client, "g-a")
    assert marked["in_directory"] is False
    assert client.get(f"/groups/{kept['id']}/members").json() == []
    assert not _allowed(client, "carla", "dir_lead")

    # Back in the directory: active again, same group and assignment.
    _mirror(client, [{"external_id": "g-a", "name": "Amtsleitung", "members": ["carla"]}])
    assert _group(client, "g-a")["in_directory"] is True
    assert _allowed(client, "carla", "dir_lead")


def test_a_local_group_keeps_its_name(client, admin):
    local = client.post("/groups", json={"name": "Bauamt"}, headers=admin).json()
    result = _mirror(client, [{"external_id": "g-bau", "name": "Bauamt", "members": []}])
    assert result["conflicts"] == ["Bauamt"]
    assert result["created"] == ["Bauamt (Verzeichnis)"]
    groups = {g["name"]: g for g in client.get("/groups").json()}
    assert groups["Bauamt"]["id"] == local["id"] and groups["Bauamt"]["source"] == "local"
    assert groups["Bauamt (Verzeichnis)"]["source"] == "directory"
