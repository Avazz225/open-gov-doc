"""Signing authority (P109-S3, ADR 0293 Decision 2): a rule table of who may
give the Schlusszeichnung and the Billigung per document type, by role or
org unit, with the Zeichnungsvorbehalt; a type no rule names is
unrestricted."""

import pytest
from fastapi.testclient import TestClient
from permission_service.main import app
from permission_service.settings import ROOT_RESOURCE_ID


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _grant(client, principal, role_name):
    role_id = next(r["id"] for r in client.get("/roles").json() if r["name"] == role_name)
    client.post(
        "/role-assignments",
        json={"principal_type": "user", "principal_id": principal, "role_id": role_id,
              "resource_id": ROOT_RESOURCE_ID},
    )  # fmt: skip


@pytest.fixture
def admin(client) -> dict[str, str]:
    _grant(client, "admin", "domain-admin-users")
    _grant(client, "signing-admin", "domain-admin-signing-authority")
    return {"X-DMS-Principal": "signing-admin"}


def _setup_people(client):
    users = {"X-DMS-Principal": "admin"}
    unit = client.post("/groups", json={"name": "Bauamt", "is_org_unit": True}, headers=users)
    client.post(f"/groups/{unit.json()['id']}/members", json={"principal_id": "sven"},
                headers=users)  # fmt: skip
    client.post("/roles", json={"name": "Amtsleitung", "permissions": ["x.lead"]}, headers=users)
    _grant(client, "leni", "Amtsleitung")


def _check(client, principal, kind="schlusszeichnen", types=()):
    return client.get(
        "/signing-authority/check",
        params={"principal_id": principal, "kind": kind, "object_type_id": list(types)},
    ).json()


def test_rules_decide_by_type_role_and_org_unit(client, admin):
    _setup_people(client)
    # No rule: nobody is restricted.
    assert _check(client, "sven", types=[7]) == {
        "allowed": True, "restricted": False, "missing": [], "reserved": []}  # fmt: skip

    refused = client.post(
        "/signing-authority/rules",
        json={"kinds": ["schlusszeichnen"], "principal_type": "group", "principal_name": "Bauamt"},
        headers={"X-DMS-Principal": "sven"},
    )
    assert refused.status_code == 403
    unknown = client.post(
        "/signing-authority/rules",
        json={"kinds": ["billigen"], "principal_type": "role", "principal_name": "Gibtsnicht"},
        headers=admin,
    )
    assert unknown.status_code == 422

    every_type = client.post(
        "/signing-authority/rules",
        json={"kinds": ["schlusszeichnen", "billigen"], "principal_type": "group",
              "principal_name": "Bauamt", "note": "Sachgebiet zeichnet"},
        headers=admin,
    )  # fmt: skip
    assert every_type.status_code == 201, every_type.text
    assert _check(client, "sven", types=[7])["allowed"] is True
    assert _check(client, "sven", types=[7])["restricted"] is True
    assert _check(client, "otto", types=[7]) == {
        "allowed": False, "restricted": True, "missing": [7], "reserved": []}  # fmt: skip

    # Type 9 is under a Zeichnungsvorbehalt: only the Amtsleitung.
    client.post(
        "/signing-authority/rules",
        json={"object_type_id": 9, "kinds": ["schlusszeichnen"], "principal_type": "role",
              "principal_name": "Amtsleitung", "reserved": True},
        headers=admin,
    )  # fmt: skip
    sven = _check(client, "sven", types=[7, 9])
    assert (sven["allowed"], sven["missing"], sven["reserved"]) == (False, [9], [9])
    assert _check(client, "leni", types=[9])["allowed"] is True
    # The Billigung of type 9 isn't reserved: the Bauamt rule still holds.
    assert _check(client, "sven", kind="billigen", types=[9])["allowed"] is True

    rules = client.get("/signing-authority/rules").json()
    assert [(r["object_type_id"], r["principal_name"], r["reserved"]) for r in rules] == [
        (None, "Bauamt", False),
        (9, "Amtsleitung", True),
    ]
    assert (
        client.delete(f"/signing-authority/rules/{rules[1]['id']}", headers=admin).status_code
        == 204
    )
    assert _check(client, "sven", types=[9])["allowed"] is True
