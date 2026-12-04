"""Shares with people and groups of other tenants (P105-S48/S49, ADR 0288
Decision 5): the guest lookup, the share's record and right, who may share,
the guest token at login and refresh, revoking, and the home tenant's notice
relayed by the platform. Keycloak's answers and permission-service's guest
calls are stand-ins here; the live check covers them for real."""

from __future__ import annotations

import copy

import jwt
import pytest
from auth_service import keycloak_client, local_token_issuer, main, shares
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
PLATFORM_KEY = "test-platform-key"


class GuestAdmin:
    def __init__(self) -> None:
        self.users = {
            "bert": copy.deepcopy(BERT),
            "anna": {"id": "u2", "username": "anna", "email": "a@x", "attributes": {}},
        }
        self.user_groups = {"u3": ["/t3/Bauamt"]}
        self.groups = {
            "/t2": {"name": "t2", "attributes": {"og_display_name": ["Kreis Nord"]}},
            "/t3": {
                "name": "t3",
                "attributes": {
                    "og_display_name": ["Amt Süd"],
                    "og_user_ui_url": ["http://sued"],
                },
            },
            "/t3/Bauamt": {"name": "Bauamt", "path": "/t3/Bauamt"},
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

    def get_user_groups(self, user_id):
        return [{"path": p} for p in self.user_groups.get(user_id, [])]

    def get_groups(self, query=None):
        return [g for path, g in self.groups.items() if path.count("/") == 1]

    def get_group_by_path(self, path):
        if path not in self.groups:
            raise KeycloakGetError(error_message="nf", response_code=404)
        return self.groups[path]


def test_finding_a_guest_and_their_home_groups():
    admin = GuestAdmin()
    t2 = TenantKeycloakAdmin(admin, tenant="t2", client_id="t2-dms-api")
    assert t2.find_guest("bert", "wrong@example.test") is None
    assert t2.find_guest("nobody", "bert@example.test") is None
    assert t2.find_guest("anna", "a@x") is None  # in no tenant at all
    assert t2.find_guest("bert", " bert@example.test ")["id"] == "u3"
    profile = t2.guest_profile("u3")
    assert (profile["tenants"], profile["groups"]) == (["t3"], ["/t3/Bauamt"])
    assert t2.platform_tenants() == [
        {"id": "t3", "display_name": "Amt Süd", "user_ui_url": "http://sued", "admin_ui_url": None}
    ]
    assert t2.tenant_group_exists("t3", "Bauamt") == "/t3/Bauamt"
    assert t2.tenant_group_exists("t3", "Kasse") is None
    admin.users["bert"]["enabled"] = False
    assert t2.find_guest("bert", "bert@example.test") is None
    assert t2.guest_profile("u3") is None
    assert t2.guest_profile("u9") is None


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
        self.guest_groups: dict[str, str] = {}
        self.memberships: dict[str, list[str]] = {}
        self.refuse = False

    async def set_guest_principal(self, principal_id, *, home_tenant, label, initiated_by):
        self.guests[principal_id] = home_tenant

    async def remove_guest_principal(self, principal_id, initiated_by):
        self.guests.pop(principal_id, None)

    async def ensure_guest_group(self, source, *, label, initiated_by):
        return self.guest_groups.setdefault(source, f"g{len(self.guest_groups) + 1}")

    async def remove_guest_group(self, group_id, initiated_by):
        self.guest_groups = {k: v for k, v in self.guest_groups.items() if v != group_id}

    async def set_guest_groups(self, principal_id, group_ids):
        self.memberships[principal_id] = list(group_ids)

    async def grant_guest_role(self, principal_id, *, role, resource_id, principal_type="user"):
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
    monkeypatch.setattr(main.settings, "fleet_agent_api_key", PLATFORM_KEY)
    admin = TenantKeycloakAdmin(GuestAdmin(), tenant="t2", client_id="t2-dms-api")
    monkeypatch.setattr(main.app.state, "keycloak_admin", admin)
    permissions = FakePermissions()
    real = main.app.state.permission_client
    # Gates still ask the real permission-service; only the guest calls are faked.
    for name in (
        "set_guest_principal",
        "remove_guest_principal",
        "ensure_guest_group",
        "remove_guest_group",
        "set_guest_groups",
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
GROUP_SHARE = {
    "tenant": "t3",
    "group": "Bauamt",
    "resource_id": "akte-2",
    "resource_type": "folder",
    "role": "Lesen",
}


def test_sharing_and_revoking(client, domain_admin_auth_headers, shared_realm):
    h = domain_admin_auth_headers
    assert client.post("/shares", json=SHARE).status_code == 401
    wrong = client.post("/shares", json={**SHARE, "email": "x@example.test"}, headers=h)
    assert wrong.status_code == 404
    other_tenant = client.post("/shares", json={**SHARE, "tenant": "t4"}, headers=h)
    assert other_tenant.status_code == 404  # bert isn't in t4
    refused = client.post("/shares", json={**SHARE, "role": "Vollzugriff"}, headers=h)
    assert refused.status_code == 422
    neither = {k: v for k, v in SHARE.items() if k not in ("username", "email")}
    assert client.post("/shares", json=neither, headers=h).status_code == 422

    created = client.post("/shares", json={**SHARE, "tenant": "t3"}, headers=h)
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
    shared_realm.refuse = False

    assert len(client.get("/shares", headers=h).json()) == 2
    assert [s["id"] for s in client.get("/shares?resource_id=akte-1", headers=h).json()] == [
        share["id"]
    ]
    revoked = client.delete(f"/shares/{share['id']}", headers=h)
    assert revoked.status_code == 200 and revoked.json()["revoked_at"]
    assert shared_realm.grants == [("u3", "Bearbeiten", "vorgang-7")]
    assert client.delete(f"/shares/{share['id']}", headers=h).status_code == 404
    client.delete(f"/shares/{second['id']}", headers=h)
    # No right left, but still a guest: back in "everyone" a guest token still
    # within its lifetime would carry everyone's rights (found live in S48).
    assert shared_realm.grants == [] and shared_realm.guests == {"u3": "t3"}
    assert client.get("/shares", headers=h).json() == []
    assert len(client.get("/shares?include_revoked=true", headers=h).json()) == 2


def test_sharing_with_a_group(client, domain_admin_auth_headers, shared_realm):
    h = domain_admin_auth_headers
    missing = client.post("/shares", json={**GROUP_SHARE, "group": "Kasse"}, headers=h)
    assert missing.status_code == 404
    no_tenant = {k: v for k, v in GROUP_SHARE.items() if k != "tenant"}
    assert client.post("/shares", json=no_tenant, headers=h).status_code == 422
    own = client.post("/shares", json={**GROUP_SHARE, "tenant": "t2"}, headers=h)
    assert own.status_code == 409

    first = client.post("/shares", json=GROUP_SHARE, headers=h)
    assert first.status_code == 201, first.text
    assert (first.json()["guest_group"], first.json()["guest_sub"]) == ("/t3/Bauamt", None)
    second = client.post("/shares", json={**GROUP_SHARE, "resource_id": "akte-3"}, headers=h)
    assert shared_realm.guest_groups == {"/t3/Bauamt": "g1"}
    assert shared_realm.grants == [("g1", "Lesen", "akte-2"), ("g1", "Lesen", "akte-3")]
    assert shared_realm.guests == {}  # nobody is a guest before signing in

    client.delete(f"/shares/{first.json()['id']}", headers=h)
    assert shared_realm.guest_groups == {"/t3/Bauamt": "g1"}  # still shared once
    client.delete(f"/shares/{second.json()['id']}", headers=h)
    assert shared_realm.grants == [] and shared_realm.guest_groups == {}


def test_who_may_share(client, domain_admin_auth_headers, shared_realm, monkeypatch):
    """Full access on the object (`folder.share`) or user management."""
    permissions = main.app.state.permission_client
    checked = []

    async def no_admin(principal_id, permission):
        return False

    async def full_access_on_akte_1(*, principal_id, resource_id, permission, access_type="read"):
        checked.append((resource_id, permission))
        return resource_id == "akte-1"

    monkeypatch.setattr(permissions, "has_permission", no_admin)
    monkeypatch.setattr(permissions, "check", full_access_on_akte_1)
    h = domain_admin_auth_headers
    assert client.post("/shares", json=SHARE, headers=h).status_code == 201
    other = client.post("/shares", json={**SHARE, "resource_id": "akte-9"}, headers=h)
    assert other.status_code == 403 and "Vollzugriff" in other.json()["detail"]
    assert client.get("/shares?resource_id=akte-1", headers=h).status_code == 200
    assert client.get("/shares", headers=h).status_code == 403  # all of them: admins only
    assert ("akte-1", "folder.share") in checked


def test_a_person_of_this_tenant_isnt_shared_with(client, domain_admin_auth_headers, shared_realm):
    main.app.state.keycloak_admin._admin.users["bert"]["attributes"]["og_tenant"] = ["t3", "t2"]
    response = client.post("/shares", json=SHARE, headers=domain_admin_auth_headers)
    assert response.status_code == 409 and "direkt" in response.json()["detail"]


@pytest.fixture
def realm_login(monkeypatch):
    realm_claims = {"sub": "u3", "preferred_username": "bert", "og_tenant": ["t3"]}

    async def keycloak_login(settings, username, password):
        return {"access_token": "kc", "refresh_token": "", "expires_in": 60, "token_type": "b"}

    def not_this_tenant(token):
        raise InvalidTokenError("tenant")

    monkeypatch.setattr(keycloak_client, "login", keycloak_login)
    monkeypatch.setattr(main._keycloak_validator, "validate", not_this_tenant)
    monkeypatch.setattr(main._realm_validator, "validate", lambda token: realm_claims)


def _claims(token):
    return jwt.decode(token, options={"verify_signature": False})


def test_a_guest_signs_in_only_while_shared(
    client, domain_admin_auth_headers, shared_realm, realm_login
):
    def login():
        return client.post("/login", json={"username": "bert", "password": "pw"})

    assert login().status_code == 401  # nothing shared yet
    created = client.post("/shares", json=SHARE, headers=domain_admin_auth_headers)
    share = created.json()
    response = login()
    assert response.status_code == 200, response.text
    tokens = response.json()
    claims = _claims(tokens["access_token"])
    assert claims["iss"] == local_token_issuer.LOCAL_ISSUER
    assert claims["realm_access"]["roles"] == ["og-guest"]
    assert (claims["sub"], claims["og_guest"], claims["og_home_tenant"]) == ("u3", True, ["t3"])
    assert claims["email"] == "Bert@Example.test" and claims["og_groups"] == []
    guest = {"Authorization": f"Bearer {tokens['access_token']}"}
    me = client.get("/me", headers=guest).json()
    assert me["realm_roles"] == ["og-guest"]
    assert me["guest_home_tenants"] == [{"id": "t3", "display_name": "Amt Süd"}]
    mine = client.get("/me/guest-shares", headers=guest).json()
    assert [(s["resource_id"], s["label"]) for s in mine] == [("akte-1", "Bauantrag 12")]
    # A guest shares nothing on, and sees no tenant list for sharing.
    assert client.post("/shares", json=GROUP_SHARE, headers=guest).status_code == 403
    assert client.get("/share-tenants", headers=guest).status_code == 403

    refreshed = client.post("/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200, refreshed.text
    assert _claims(refreshed.json()["access_token"])["og_guest"] is True

    client.delete(f"/shares/{share['id']}", headers=domain_admin_auth_headers)
    assert (
        client.post("/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401
    )
    assert login().status_code == 401


def test_a_group_member_signs_in_as_a_guest(
    client, domain_admin_auth_headers, shared_realm, realm_login
):
    h = domain_admin_auth_headers
    share = client.post("/shares", json=GROUP_SHARE, headers=h).json()
    response = client.post("/login", json={"username": "bert", "password": "pw"})
    assert response.status_code == 200, response.text
    tokens = response.json()
    assert _claims(tokens["access_token"])["og_groups"] == ["/t3/Bauamt"]
    assert shared_realm.guests == {"u3": "t3"} and shared_realm.memberships == {"u3": ["g1"]}
    guest = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert [s["guest_group"] for s in client.get("/me/guest-shares", headers=guest).json()] == [
        "/t3/Bauamt"
    ]

    # He leaves the group at home: the next refresh finds no share any more.
    main.app.state.keycloak_admin._admin.user_groups["u3"] = []
    assert (
        client.post("/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401
    )
    main.app.state.keycloak_admin._admin.user_groups["u3"] = ["/t3/Bauamt"]
    client.delete(f"/shares/{share['id']}", headers=h)
    assert client.post("/login", json={"username": "bert", "password": "pw"}).status_code == 401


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


def test_the_tenant_list_for_sharing(client, domain_admin_auth_headers, shared_realm):
    listed = client.get("/share-tenants", headers=domain_admin_auth_headers).json()
    assert [(t["id"], t["display_name"]) for t in listed] == [("t3", "Amt Süd")]


def test_notices_go_out_through_the_platform(client, domain_admin_auth_headers, shared_realm):
    h = domain_admin_auth_headers
    key = {"Authorization": f"Bearer {PLATFORM_KEY}"}
    assert client.get("/platform/share-notices").status_code == 401
    share = client.post("/shares", json=SHARE, headers=h).json()
    pending = client.get("/platform/share-notices", headers=key).json()
    assert pending["tenant"] == "t2"
    assert [(n["share_id"], n["kind"], n["home_tenants"]) for n in pending["notices"]] == [
        (share["id"], "created", ["t3"])
    ]
    ack = {"items": [{"share_id": share["id"], "kind": "created"}]}
    assert client.post("/platform/share-notices/ack", json=ack, headers=key).json() == {
        "acknowledged": 1
    }
    assert client.get("/platform/share-notices", headers=key).json()["notices"] == []
    client.delete(f"/shares/{share['id']}", headers=h)
    pending = client.get("/platform/share-notices", headers=key).json()["notices"]
    assert [(n["kind"], n["revoked_at"] is not None) for n in pending] == [("revoked", True)]


def test_the_home_tenant_records_notices(client, shared_realm, monkeypatch):
    """t2 here plays the home tenant of a share made by t4."""
    published = []

    async def record(event_type, payload, actor=None):
        published.append((event_type, payload["share_id"]))

    monkeypatch.setattr(main, "publish_event", record)
    key = {"Authorization": f"Bearer {PLATFORM_KEY}"}
    notice = {
        "share_id": 7,
        "kind": "created",
        "home_tenants": ["t2"],
        "guest_sub": "u2",
        "guest_username": "anna",
        "resource_id": "akte-x",
        "resource_type": "folder",
        "label": "Gutachten",
        "role": "Lesen",
        "shared_at": "2026-12-04T09:00:00+00:00",
    }
    elsewhere = {**notice, "share_id": 8, "home_tenants": ["t5"]}
    body = {"from_tenant": "t4", "notices": [notice, elsewhere]}
    assert client.post("/platform/share-notices/inbox", json=body).status_code == 401
    result = client.post("/platform/share-notices/inbox", json=body, headers=key).json()
    assert result == {"received": 1, "changed": 1}
    again = client.post("/platform/share-notices/inbox", json=body, headers=key).json()
    assert again == {"received": 1, "changed": 0}  # delivered twice: nothing new
    ended = {**notice, "kind": "revoked", "revoked_at": "2026-12-04T10:00:00+00:00"}
    client.post(
        "/platform/share-notices/inbox", json={"from_tenant": "t4", "notices": [ended]}, headers=key
    )
    assert published == [("auth.share.received", 7), ("auth.share.ended", 7)]
    own = {"from_tenant": "t2", "notices": [notice]}
    assert client.post("/platform/share-notices/inbox", json=own, headers=key).status_code == 409


async def test_what_other_tenants_share_with_me(session_factory):
    async with session_factory() as session:
        notices = [
            {
                "share_id": 1,
                "kind": "created",
                "guest_sub": "u2",
                "resource_id": "a",
                "resource_type": "folder",
                "role": "Lesen",
            },
            {
                "share_id": 2,
                "kind": "created",
                "guest_group": "/t2/Kasse",
                "resource_id": "v",
                "resource_type": "case",
                "role": "Bearbeiten",
            },
            {
                "share_id": 3,
                "kind": "revoked",
                "guest_sub": "u2",
                "resource_id": "b",
                "resource_type": "folder",
                "role": "Lesen",
            },
        ]
        await shares.receive(session, "t4", notices)
        await session.commit()
        mine = await shares.received_for(session, "u2", ["/t2/Kasse"])
        assert sorted(r.share_id for r in mine) == [1, 2]
        assert [r.share_id for r in await shares.received_for(session, "u2", [])] == [1]
        assert await shares.received_for(session, "u9", []) == []


def test_a_suspended_tenants_people_arent_guests(
    client, domain_admin_auth_headers, shared_realm, realm_login
):
    """P105-S52: the platform suspended t3 - bert of t3 gets no guest token
    at t2, even with a share; resumed, he does again."""
    client.post("/shares", json=SHARE, headers=domain_admin_auth_headers)
    groups = main.app.state.keycloak_admin._admin.groups
    groups["/t3"]["attributes"]["og_suspended"] = ["true"]
    assert client.post("/login", json={"username": "bert", "password": "pw"}).status_code == 401
    groups["/t3"]["attributes"].pop("og_suspended")
    assert client.post("/login", json={"username": "bert", "password": "pw"}).status_code == 200
