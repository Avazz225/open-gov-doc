"""Shares with people of other tenants (P105-S48, ADR 0288 Decision 5): the
guest lookup, the share's record and right, the guest token at login and
refresh, and revoking. Keycloak's answers and permission-service are stand-ins
here; the live check covers them for real."""

from __future__ import annotations

import copy

import jwt
import pytest
from auth_service import keycloak_client, local_token_issuer, main
from auth_service.permission_client import GuestRefusedError
from auth_service.tenancy import TenantKeycloakAdmin
from dms_auth_client import InvalidTokenError
from keycloak.exceptions import KeycloakGetError

BERT = {
    "id": "u3",
    "username": "bert",
    "email": "Bert@Example.test",
    "enabled": True,
    "attributes": {"og_tenant": ["t3"]},
}


class GuestAdmin:
    def __init__(self) -> None:
        self.users = {
            "bert": copy.deepcopy(BERT),
            "anna": {"id": "u2", "username": "anna", "email": "a@x", "attributes": {}},
        }

    def get_users(self, query=None):
        user = self.users.get((query or {}).get("username"))
        return [user] if user else []

    def update_user(self, user_id, payload):
        for user in self.users.values():
            if user["id"] == user_id:
                user.update(payload)

    def get_user(self, user_id):
        for user in self.users.values():
            if user["id"] == user_id:
                return user
        raise KeycloakGetError(error_message="nf", response_code=404)


def test_finding_a_guest_needs_username_and_email():
    admin = GuestAdmin()
    t2 = TenantKeycloakAdmin(admin, tenant="t2", client_id="t2-dms-api")
    assert t2.find_guest("bert", "wrong@example.test") is None
    assert t2.find_guest("nobody", "bert@example.test") is None
    assert t2.find_guest("anna", "a@x") is None  # in no tenant at all
    assert t2.find_guest("bert", " bert@example.test ")["id"] == "u3"
    assert t2.guest_still_active("u3")
    admin.users["bert"]["enabled"] = False
    assert t2.find_guest("bert", "bert@example.test") is None
    assert not t2.guest_still_active("u3")
    assert not t2.guest_still_active("u9")


def test_a_guest_token_carries_extra_claims_but_never_overrides_registered_ones():
    private_pem, _ = local_token_issuer.federation_crypto.generate_keypair()
    token = local_token_issuer.mint_token(
        private_key_pem=private_pem,
        kid="k",
        audience="t2-dms-api",
        subject="u3",
        username="bert",
        roles=["og-guest"],
        expires_in_seconds=60,
        extra_claims={"og_guest": True, "sub": "evil", "iss": "evil"},
    )
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims["og_guest"] is True
    assert claims["sub"] == "u3" and claims["iss"] == local_token_issuer.LOCAL_ISSUER


class FakePermissions:
    def __init__(self) -> None:
        self.guests: dict[str, str] = {}
        self.grants: list[tuple[str, str, str]] = []
        self.refuse = False

    async def set_guest_principal(self, principal_id, *, home_tenant, label, initiated_by):
        self.guests[principal_id] = home_tenant

    async def remove_guest_principal(self, principal_id, initiated_by):
        self.guests.pop(principal_id, None)

    async def grant_guest_role(self, principal_id, *, role, resource_id):
        if self.refuse:
            raise GuestRefusedError("Gäste nur an Akten und Vorgängen")
        self.grants.append((principal_id, role, resource_id))
        return "created"

    async def revoke_guest_role(self, principal_id, *, role, resource_id, initiated_by):
        before = len(self.grants)
        self.grants = [g for g in self.grants if g != (principal_id, role, resource_id)]
        return before - len(self.grants)


@pytest.fixture
def shared_realm(client, monkeypatch):
    monkeypatch.setattr(main.settings, "keycloak_tenant", "t2")
    admin = TenantKeycloakAdmin(GuestAdmin(), tenant="t2", client_id="t2-dms-api")
    monkeypatch.setattr(main.app.state, "keycloak_admin", admin)
    permissions = FakePermissions()
    real = main.app.state.permission_client
    # Gates still ask the real permission-service; only the guest calls are faked.
    for name in (
        "set_guest_principal",
        "remove_guest_principal",
        "grant_guest_role",
        "revoke_guest_role",
    ):
        monkeypatch.setattr(real, name, getattr(permissions, name))
    return permissions


SHARE = {
    "username": "bert",
    "email": "bert@example.test",
    "resource_id": "akte-1",
    "resource_type": "folder",
    "role": "Bearbeiten",
    "label": "Bauantrag 12",
}


def test_sharing_and_revoking(client, domain_admin_auth_headers, shared_realm):
    h = domain_admin_auth_headers
    assert client.post("/shares", json=SHARE).status_code == 401
    wrong = client.post("/shares", json={**SHARE, "email": "x@example.test"}, headers=h)
    assert wrong.status_code == 404
    refused = client.post("/shares", json={**SHARE, "role": "Vollzugriff"}, headers=h)
    assert refused.status_code == 422

    created = client.post("/shares", json=SHARE, headers=h)
    assert created.status_code == 201, created.text
    share = created.json()
    assert (share["guest_sub"], share["home_tenants"], share["state"]) == ("u3", "t3", "active")
    assert shared_realm.guests == {"u3": "t3"}
    assert shared_realm.grants == [("u3", "Bearbeiten", "akte-1")]
    assert client.post("/shares", json=SHARE, headers=h).status_code == 409
    second = client.post("/shares", json={**SHARE, "resource_id": "vorgang-7"}, headers=h).json()

    shared_realm.refuse = True
    response = client.post("/shares", json={**SHARE, "resource_id": "root"}, headers=h)
    assert response.status_code == 409 and "Akten" in response.json()["detail"]
    assert shared_realm.guests == {"u3": "t3"}

    assert len(client.get("/shares", headers=h).json()) == 2
    revoked = client.delete(f"/shares/{share['id']}", headers=h)
    assert revoked.status_code == 200 and revoked.json()["revoked_at"]
    assert shared_realm.grants == [("u3", "Bearbeiten", "vorgang-7")]
    assert shared_realm.guests == {"u3": "t3"}
    assert client.delete(f"/shares/{share['id']}", headers=h).status_code == 404
    client.delete(f"/shares/{second['id']}", headers=h)
    # No right left, but still a guest: back in "everyone" a guest token still
    # within its lifetime would carry everyone's rights (found live).
    assert shared_realm.grants == [] and shared_realm.guests == {"u3": "t3"}
    assert client.get("/shares", headers=h).json() == []
    assert len(client.get("/shares?include_revoked=true", headers=h).json()) == 2


def test_a_person_of_this_tenant_isnt_shared_with(client, domain_admin_auth_headers, shared_realm):
    main.app.state.keycloak_admin._admin.users["bert"]["attributes"]["og_tenant"] = ["t3", "t2"]
    response = client.post("/shares", json=SHARE, headers=domain_admin_auth_headers)
    assert response.status_code == 409 and "direkt" in response.json()["detail"]


def test_a_guest_signs_in_only_while_shared(
    client, domain_admin_auth_headers, shared_realm, monkeypatch
):
    realm_claims = {
        "sub": "u3",
        "preferred_username": "bert",
        "email": "bert@example.test",
        "og_tenant": ["t3"],
    }

    async def keycloak_login(settings, username, password):
        return {"access_token": "kc", "refresh_token": "", "expires_in": 60, "token_type": "b"}

    def not_this_tenant(token):
        raise InvalidTokenError("tenant")

    monkeypatch.setattr(keycloak_client, "login", keycloak_login)
    monkeypatch.setattr(main._keycloak_validator, "validate", not_this_tenant)
    monkeypatch.setattr(main._realm_validator, "validate", lambda token: realm_claims)

    def login():
        return client.post("/login", json={"username": "bert", "password": "pw"})

    assert login().status_code == 401  # nothing shared yet
    created = client.post("/shares", json=SHARE, headers=domain_admin_auth_headers)
    assert created.status_code == 201, created.text
    share = created.json()
    response = login()
    assert response.status_code == 200, response.text
    tokens = response.json()
    claims = jwt.decode(tokens["access_token"], options={"verify_signature": False})
    assert claims["iss"] == local_token_issuer.LOCAL_ISSUER
    assert claims["realm_access"]["roles"] == ["og-guest"]
    assert (claims["sub"], claims["og_guest"], claims["og_home_tenant"]) == ("u3", True, ["t3"])
    me = client.get("/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}).json()
    assert me["realm_roles"] == ["og-guest"]

    refreshed = client.post("/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200, refreshed.text
    again = jwt.decode(refreshed.json()["access_token"], options={"verify_signature": False})
    assert again["og_guest"] is True and again["realm_access"]["roles"] == ["og-guest"]

    client.delete(f"/shares/{share['id']}", headers=domain_admin_auth_headers)
    assert (
        client.post("/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401
    )
    assert login().status_code == 401


def test_admitting_a_guest_ends_the_guest_mark(
    client, domain_admin_auth_headers, shared_realm, monkeypatch
):
    async def within_limit(kind):
        return False

    monkeypatch.setattr(main.app.state.license_limit_client, "is_exceeded", within_limit)
    h = domain_admin_auth_headers
    client.post("/shares", json=SHARE, headers=h)
    assert shared_realm.guests == {"u3": "t3"}
    body = {"username": "bert", "email": "bert@example.test"}
    joined = client.post("/users/join", json=body, headers=h)
    assert joined.status_code == 200, joined.text
    assert shared_realm.guests == {}
