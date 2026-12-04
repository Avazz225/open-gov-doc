"""Shares with tenants that have a Keycloak of their own, through the
platform's brokering (P105-S50, ADR 0288): pending shares bound at the first
sign-in, guests through SSO, the login page's „Anmelden über <Mandant>"/
„Plattform-Konto",
and the dedicated tenant's platform endpoints. Keycloak and permission-service
are stand-ins; the live check covers the real brokering."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from auth_service import dedicated, keycloak_client, main, shares
from auth_service.tenancy import TenantKeycloakAdmin
from dms_auth_client import InvalidTokenError
from keycloak.exceptions import KeycloakGetError

PLATFORM_KEY = "test-platform-key"
KEY = {"Authorization": f"Bearer {PLATFORM_KEY}"}
REDIRECT = "http://localhost:3000/login/callback/"


def _claims(token: str) -> dict:
    return jwt.decode(token, options={"verify_signature": False})


class Permissions:
    def __init__(self) -> None:
        self.guests: dict[str, str] = {}
        self.grants: list[tuple[str, str, str]] = []

    async def set_guest_principal(self, principal_id, *, home_tenant, label, initiated_by):
        self.guests[principal_id] = home_tenant

    async def set_guest_groups(self, principal_id, group_ids):
        pass

    async def ensure_guest_group(self, source, *, label, initiated_by):
        return "g1"

    async def grant_guest_role(self, principal_id, *, role, resource_id, principal_type="user"):
        self.grants.append((principal_id, role, resource_id))
        return "created"

    async def revoke_guest_role(self, principal_id, *, role, resource_id, initiated_by):
        return 0

    async def remove_guest_group(self, group_id, initiated_by):
        pass


def _fake_permissions(monkeypatch) -> Permissions:
    fake = Permissions()
    real = main.app.state.permission_client
    for name in (
        "set_guest_principal",
        "set_guest_groups",
        "ensure_guest_group",
        "grant_guest_role",
        "revoke_guest_role",
        "remove_guest_group",
    ):
        monkeypatch.setattr(real, name, getattr(fake, name))
    return fake


# --- the shared realm's side (t2) --------------------------------------------


class SharedRealm:
    """t2's view: t4 has a Keycloak of its own; dora of t4 hasn't signed in
    through the platform yet."""

    def __init__(self) -> None:
        self.users: dict[str, dict] = {}
        self.groups = {
            "/t2": {"name": "t2", "attributes": {"og_display_name": ["Kreis Nord"]}},
            "/t4": {
                "name": "t4",
                "attributes": {
                    "og_display_name": ["Zweckverband"],
                    "og_user_ui_url": ["http://zv"],
                    "og_keycloak": ["dedicated"],
                    "og_broker_alias": ["t4-broker"],
                },
            },
        }

    def broker_in_dora(self) -> None:
        """Her first sign-in through the identity provider `t4-broker`."""
        self.users["u4"] = {
            "id": "u4",
            "username": "dora@t4",
            "email": "dora@zv.test",
            "enabled": True,
            "attributes": {"og_tenant": ["t4"], "og_home_username": ["dora"]},
        }

    def get_users(self, query=None):
        query = query or {}
        if "q" in query:
            wanted = dict(part.split(":", 1) for part in query["q"].split())
            return [
                u
                for u in self.users.values()
                if all(v in (u["attributes"].get(k) or []) for k, v in wanted.items())
            ]
        return [u for u in self.users.values() if u["username"] == query.get("username")]

    def get_user(self, user_id):
        if user_id not in self.users:
            raise KeycloakGetError(error_message="nf", response_code=404)
        return self.users[user_id]

    def get_user_groups(self, user_id):
        return []

    def get_groups(self, query=None):
        return list(self.groups.values())

    def get_group_by_path(self, path):
        if path not in self.groups:
            raise KeycloakGetError(error_message="nf", response_code=404)
        return self.groups[path]


@pytest.fixture
def t2(client, monkeypatch):
    monkeypatch.setattr(main.settings, "keycloak_tenant", "t2")
    monkeypatch.setattr(main.settings, "platform_tenant", None)
    monkeypatch.setattr(main.settings, "fleet_agent_api_key", PLATFORM_KEY)
    realm = SharedRealm()
    admin = TenantKeycloakAdmin(realm, tenant="t2", client_id="t2-dms-api")
    monkeypatch.setattr(main.app.state, "keycloak_admin", admin)
    return realm, _fake_permissions(monkeypatch)


SHARE_WITH_DORA = {
    "tenant": "t4",
    "username": "dora",
    "email": "Dora@zv.test",
    "resource_id": "akte-1",
    "resource_type": "folder",
    "role": "Lesen",
    "label": "Bauakte",
}


def _sso(client, monkeypatch, *, validate, realm_claims=None):
    async def exchange(settings, *, code, redirect_uri):
        return {"access_token": "kc", "refresh_token": "", "expires_in": 60, "token_type": "b"}

    monkeypatch.setattr(keycloak_client, "exchange_code", exchange)
    monkeypatch.setattr(main._keycloak_validator, "validate", validate)
    if realm_claims is not None:
        monkeypatch.setattr(main._realm_validator, "validate", lambda token: realm_claims)
    return client.post("/oidc/callback", json={"code": "c", "redirect_uri": REDIRECT})


def _refused(token):
    raise InvalidTokenError("tenant")


def test_a_share_with_a_dedicated_tenants_person_waits_for_her_first_sign_in(
    client, domain_admin_auth_headers, t2, monkeypatch
):
    realm, permissions = t2
    h = domain_admin_auth_headers
    created = client.post("/shares", json=SHARE_WITH_DORA, headers=h)
    assert created.status_code == 201, created.text
    share = created.json()
    assert (share["state"], share["guest_sub"], share["guest_username"]) == (
        "pending_person",
        None,
        "dora",
    )
    assert permissions.grants == [] and permissions.guests == {}
    assert client.post("/shares", json=SHARE_WITH_DORA, headers=h).status_code == 409
    group = {**SHARE_WITH_DORA, "username": None, "email": None, "group": "Kasse"}
    assert client.post("/shares", json=group, headers=h).status_code == 409

    # Dora signs in at t2 through „Konto aus Zweckverband": the tenant check
    # refuses her brokered account, the pending share is bound, she's a guest.
    realm.broker_in_dora()
    claims = {"sub": "u4", "preferred_username": "dora@t4", "og_tenant": ["t4"]}
    response = _sso(client, monkeypatch, validate=_refused, realm_claims=claims)
    assert response.status_code == 200, response.text
    token = _claims(response.json()["access_token"])
    assert token["realm_access"]["roles"] == ["og-guest"]
    assert (token["preferred_username"], token["og_home_tenant"]) == ("dora", ["t4"])
    assert permissions.grants == [("u4", "Lesen", "akte-1")]
    assert permissions.guests == {"u4": "t4"}
    listed = client.get("/shares", headers=h).json()
    assert [(s["state"], s["guest_sub"]) for s in listed] == [("active", "u4")]

    # A second share with her now finds the brokered account directly.
    again = client.post("/shares", json={**SHARE_WITH_DORA, "resource_id": "akte-2"}, headers=h)
    assert (again.json()["state"], again.json()["guest_sub"]) == ("active", "u4")
    # Nobody else is bound to a share by username alone: a wrong email stays pending.
    wrong = {**SHARE_WITH_DORA, "resource_id": "akte-3", "email": "x@zv.test"}
    assert client.post("/shares", json=wrong, headers=h).json()["state"] == "pending_person"


def test_sso_refuses_a_person_of_another_tenant_without_a_share(client, t2, monkeypatch):
    realm, _ = t2
    realm.broker_in_dora()
    claims = {"sub": "u4", "preferred_username": "dora@t4", "og_tenant": ["t4"]}
    response = _sso(client, monkeypatch, validate=_refused, realm_claims=claims)
    assert response.status_code == 401
    assert response.json()["detail"] == main.KEYCLOAK_REFUSAL_CODE


def test_the_login_page_offers_the_dedicated_tenants_accounts(client, t2):
    offered = client.get("/saml-idps/public").json()
    assert {"alias": "tenant:t4", "display_name": "Zweckverband"} in offered
    r = client.get(
        "/oidc/authorize", params={"redirect_uri": REDIRECT, "state": "s", "idp": "tenant:t4"}
    )
    assert r.status_code == 200, r.text
    query = parse_qs(urlparse(r.json()["authorization_url"]).query)
    assert query["kc_idp_hint"] == ["t4-broker"]
    unknown = client.get(
        "/oidc/authorize", params={"redirect_uri": REDIRECT, "state": "s", "idp": "tenant:t9"}
    )
    assert unknown.status_code == 404


def test_tenant_mode_says_whether_the_realm_is_shared(client, domain_admin_auth_headers, t2):
    mode = client.get("/tenant-mode", headers=domain_admin_auth_headers).json()
    assert mode == {"tenant": "t2", "shared_realm": True}


# --- the dedicated tenant's side (t4) -----------------------------------------


class OwnRealm:
    """t4's own realm: anna of t2 hasn't signed in through „Plattform-Konto"."""

    def __init__(self) -> None:
        self.users: dict[str, dict] = {}

    def broker_in_anna(self) -> None:
        self.users["b1"] = {
            "id": "b1",
            "username": "anna@platform",
            "email": "anna@nord.test",
            "enabled": True,
            "attributes": {
                "og_external": ["true"],
                "og_home_username": ["anna"],
                "og_home_tenant": ["t2"],
                "og_home_groups": ["/t2/Bauamt"],
            },
        }

    def get_users(self, query=None):
        wanted = dict(part.split(":", 1) for part in (query or {}).get("q", "").split())
        return [
            u
            for u in self.users.values()
            if all(v in (u["attributes"].get(k) or []) for k, v in wanted.items())
        ]

    def get_user(self, user_id):
        if user_id not in self.users:
            raise KeycloakGetError(error_message="nf", response_code=404)
        return self.users[user_id]


@pytest.fixture
def t4(client, monkeypatch):
    monkeypatch.setattr(main.settings, "keycloak_tenant", None)
    monkeypatch.setattr(main.settings, "platform_tenant", "t4")
    monkeypatch.setattr(main.settings, "fleet_agent_api_key", PLATFORM_KEY)
    realm = OwnRealm()
    monkeypatch.setattr(main.app.state, "keycloak_admin", realm)
    return realm, _fake_permissions(monkeypatch)


DIRECTORY = {
    "tenants": [
        {"id": "t2", "display_name": "Kreis Nord", "user_ui_url": "http://nord"},
        {"id": "t4", "display_name": "Zweckverband", "keycloak": "dedicated"},
    ]
}


def test_the_dedicated_tenant_gets_the_platform_from_the_platform(
    client, domain_admin_auth_headers, t4, monkeypatch
):
    assert client.post("/platform/tenant-directory", json=DIRECTORY).status_code == 401
    assert client.post("/platform/tenant-directory", json=DIRECTORY, headers=KEY).json() == {
        "tenants": 2
    }
    listed = client.get("/share-tenants", headers=domain_admin_auth_headers).json()
    assert [(t["id"], t["display_name"]) for t in listed] == [("t2", "Kreis Nord")]
    assert client.get("/platform/identity", headers=KEY).status_code == 404  # shared realm only

    identity = client.get("/platform/broker", headers=KEY).json()
    assert identity["tenant"] == "t4" and identity["realm"] == main.settings.keycloak_realm
    applied = []

    def apply_broker(admin, *, client_id, payload):
        applied.append((client_id, payload["client_id"], payload["platform_realm"]))
        return {"client_id": "platform-broker", "client_secret": "s2"}

    monkeypatch.setattr(dedicated, "apply_broker", apply_broker)
    body = {
        "platform_realm": "mandanten",
        "platform_public_url": "http://localhost:8080",
        "platform_internal_url": "http://platform-keycloak:8080",
        "client_id": "t4-broker",
        "client_secret": "s1",
        "redirect_uri": "http://localhost:8080/realms/mandanten/broker/t4-broker/endpoint",
    }
    answer = client.post("/platform/broker", json=body, headers=KEY).json()
    assert answer["client_id"] == "platform-broker" and answer["client_secret"] == "s2"
    assert applied == [(main.settings.keycloak_client_id, "t4-broker", "mandanten")]
    offered = client.get("/saml-idps/public").json()
    assert {"alias": "platform", "display_name": "Plattform-Konto"} in offered
    r = client.get(
        "/oidc/authorize", params={"redirect_uri": REDIRECT, "state": "s", "idp": "platform"}
    )
    assert parse_qs(urlparse(r.json()["authorization_url"]).query)["kc_idp_hint"] == ["platform"]
    mode = client.get("/tenant-mode", headers=domain_admin_auth_headers).json()
    assert mode == {"tenant": "t4", "shared_realm": False}


def test_a_platform_person_comes_into_the_dedicated_tenant_as_a_guest(
    client, domain_admin_auth_headers, t4, monkeypatch
):
    realm, permissions = t4
    h = domain_admin_auth_headers
    client.post("/platform/tenant-directory", json=DIRECTORY, headers=KEY)
    share = {
        "tenant": "t2",
        "username": "anna",
        "email": "anna@nord.test",
        "resource_id": "akte-9",
        "resource_type": "folder",
        "role": "Bearbeiten",
    }
    unknown_tenant = client.post("/shares", json={**share, "tenant": "t9"}, headers=h)
    assert unknown_tenant.status_code == 404
    created = client.post("/shares", json=share, headers=h).json()
    assert created["state"] == "pending_person" and permissions.grants == []
    group = {**share, "username": None, "email": None, "group": "Bauamt", "resource_id": "akte-8"}
    grouped = client.post("/shares", json=group, headers=h).json()
    assert (grouped["guest_group"], grouped["state"]) == ("/t2/Bauamt", "active")

    # Her own Keycloak account in t4 isn't enough: without a share, refused.
    def own_member(token):
        return {"sub": "m1", "preferred_username": "erik"}

    member = _sso(client, monkeypatch, validate=own_member)
    assert member.status_code == 200  # t4's own person keeps Keycloak's tokens

    realm.broker_in_anna()

    def brokered(token):
        return {"sub": "b1", "preferred_username": "anna@platform", "og_external": "true"}

    response = _sso(client, monkeypatch, validate=brokered)
    assert response.status_code == 200, response.text
    token = _claims(response.json()["access_token"])
    assert token["realm_access"]["roles"] == ["og-guest"]
    assert token["og_home_tenant"] == ["t2"] and token["og_groups"] == ["/t2/Bauamt"]
    assert ("b1", "Bearbeiten", "akte-9") in permissions.grants
    guest = {"Authorization": f"Bearer {response.json()['access_token']}"}
    me = client.get("/me", headers=guest).json()
    assert me["username"] == "anna"
    assert me["guest_home_tenants"] == [{"id": "t2", "display_name": "Kreis Nord"}]
    mine = client.get("/me/guest-shares", headers=guest).json()
    assert sorted(s["resource_id"] for s in mine) == ["akte-8", "akte-9"]


def test_a_brokered_person_without_a_share_is_refused(client, t4, monkeypatch):
    realm, _ = t4
    realm.broker_in_anna()

    def brokered(token):
        return {"sub": "b1", "preferred_username": "anna@platform", "og_external": "true"}

    response = _sso(client, monkeypatch, validate=brokered)
    assert response.status_code == 401


async def test_the_home_side_finds_people_by_their_username(session_factory):
    """A notice from a dedicated tenant knows the person by home username."""
    async with session_factory() as session:
        notice = {
            "share_id": 1,
            "kind": "created",
            "guest_sub": "b1",
            "guest_username": "anna@platform",
            "guest_home_username": "anna",
            "resource_id": "akte-9",
            "resource_type": "folder",
            "role": "Lesen",
        }
        await shares.receive(session, "t4", [notice])
        await session.commit()
        assert [r.share_id for r in await shares.received_for(session, "u2", [], "Anna")] == [1]
        assert await shares.received_for(session, "u2", [], "bert") == []


def test_a_suspended_tenants_person_isnt_a_guest_in_the_dedicated_tenant(
    client, domain_admin_auth_headers, t4, monkeypatch
):
    realm, _ = t4
    suspended = {"tenants": [{"id": "t2", "display_name": "Kreis Nord", "suspended": True}]}
    client.post("/platform/tenant-directory", json=suspended, headers=KEY)
    share = {
        "tenant": "t2", "username": "anna", "email": "anna@nord.test",
        "resource_id": "akte-9", "resource_type": "folder",
    }  # fmt: skip
    assert client.post("/shares", json=share, headers=domain_admin_auth_headers).status_code == 201
    realm.broker_in_anna()

    def brokered(token):
        return {"sub": "b1", "preferred_username": "anna@platform", "og_external": "true"}

    assert _sso(client, monkeypatch, validate=brokered).status_code == 401
    client.post("/platform/tenant-directory", json=DIRECTORY, headers=KEY)
    assert _sso(client, monkeypatch, validate=brokered).status_code == 200
