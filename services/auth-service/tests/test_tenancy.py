"""The tenant's view of a shared Keycloak realm (P105-S43, ADR 0288): the
facade in front of python-keycloak, against an in-memory stand-in."""

from __future__ import annotations

import pytest
from auth_service import tenancy
from auth_service.integration_clients import import_clients
from auth_service.tenancy import SharedPersonError, TenantKeycloakAdmin, tenant_client_id
from keycloak.exceptions import KeycloakDeleteError, KeycloakGetError, KeycloakPutError


class FakeAdmin:
    """Just the calls the facade makes."""

    def __init__(self) -> None:
        self.users = {
            "u2": {"id": "u2", "username": "anna", "attributes": {"og_tenant": ["t2"]}},
            "u3": {"id": "u3", "username": "bert", "attributes": {"og_tenant": ["t3"]}},
            "u23": {"id": "u23", "username": "carl", "attributes": {"og_tenant": ["t2", "t3"]}},
        }
        self.clients = {
            "c2": {"id": "c2", "clientId": "t2-dms-api", "attributes": {"dms.tenant": "t2"}},
            "c3": {"id": "c3", "clientId": "t3-dms-api", "attributes": {"dms.tenant": "t3"}},
            "f3": {
                "id": "f3",
                "clientId": "fv-t3-bau",
                "attributes": {"dms.tenant": "t3", "dms.integration": "true"},
            },
        }
        self.client_roles: dict[str, dict[str, list[str]]] = {"c2": {}, "c3": {}}
        self.queries: list[dict] = []
        self.deleted: list[str] = []
        self.passwords: dict[str, str] = {}
        self.created_clients: list[dict] = []

    def get_users(self, query=None):
        self.queries.append(query)
        wanted = (query or {}).get("q", "").split(":")[-1]
        return [u for u in self.users.values() if wanted in u["attributes"]["og_tenant"]]

    def get_user(self, user_id, *args, **kwargs):
        if user_id not in self.users:
            raise KeycloakGetError(error_message="nf", response_code=404)
        return self.users[user_id]

    def create_user(self, payload, exist_ok=False):
        self.users["new"] = {"id": "new", **payload}
        return "new"

    def update_user(self, user_id, payload):
        self.users[user_id] = {**self.users[user_id], **payload}

    def set_user_password(self, user_id, password, temporary=True):
        self.passwords[user_id] = password

    def delete_user(self, user_id):
        self.deleted.append(user_id)
        del self.users[user_id]

    def get_client_id(self, client_id):
        return next(c["id"] for c in self.clients.values() if c["clientId"] == client_id)

    def get_client_roles_of_user(self, user_id, client_uuid):
        return [
            {"name": name}
            for name, holders in self.client_roles[client_uuid].items()
            if user_id in holders
        ]

    def delete_client_roles_of_user(self, user_id, client_uuid, roles):
        for role in roles:
            self.client_roles[client_uuid][role["name"]].remove(user_id)

    def assign_client_role(self, user_id, client_uuid, roles):
        for role in roles:
            self.client_roles[client_uuid].setdefault(role["name"], []).append(user_id)

    def create_client_role(self, client_uuid, payload, skip_exists=False):
        self.client_roles[client_uuid].setdefault(payload["name"], [])

    def get_client_roles(self, client_uuid):
        return [{"name": name} for name in self.client_roles[client_uuid]]

    def get_client_role_members(self, client_uuid, role_name, **query):
        return [self.users[u] for u in self.client_roles[client_uuid].get(role_name, [])]

    def get_clients(self):
        return list(self.clients.values())

    def get_client(self, client_uuid):
        return self.clients[client_uuid]

    def create_client(self, payload, skip_exists=False):
        self.created_clients.append(payload)
        new_id = f"n{len(self.created_clients)}"
        self.clients[new_id] = {"id": new_id, **payload}
        return new_id

    def delete_client(self, client_uuid):
        del self.clients[client_uuid]

    def get_client_sessions_stats(self):
        return [{"clientId": "t2-dms-api", "active": 2}, {"clientId": "t3-dms-api", "active": 5}]

    def generate_client_secrets(self, client_uuid):
        return {"value": "s"}

    def get_client_service_account_user(self, client_uuid):
        return {"id": f"sa-{client_uuid}"}

    def update_client(self, client_uuid, payload):
        self.clients[client_uuid].update(payload)

    def get_events(self, query=None):
        return []


@pytest.fixture
def fake() -> FakeAdmin:
    return FakeAdmin()


@pytest.fixture
def t2(fake) -> TenantKeycloakAdmin:
    return TenantKeycloakAdmin(fake, tenant="t2", client_id="t2-dms-api")


def test_only_the_tenants_people_exist(t2, fake):
    assert {u["username"] for u in t2.get_users()} == {"anna", "carl"}
    assert fake.queries[-1] == {"q": "og_tenant:t2"}
    t2.get_users({"search": "an", "q": "x:y"})
    assert fake.queries[-1] == {"search": "an", "q": "x:y og_tenant:t2"}
    assert t2.get_user("u2")["username"] == "anna"
    with pytest.raises(KeycloakGetError) as exc:
        t2.get_user("u3")
    assert exc.value.response_code == 404


def test_a_new_person_belongs_to_the_tenant(t2, fake):
    t2.create_user({"username": "dora", "attributes": {"og_tenant": ["t3"], "x": ["1"]}})
    assert fake.users["new"]["attributes"] == {"og_tenant": ["t2"], "x": ["1"]}


def test_a_tenant_cannot_change_tenant_membership(t2, fake):
    t2.update_user("u2", {"attributes": {"og_tenant": ["t2", "t3"], "dms_theme": ["dark"]}})
    assert fake.users["u2"]["attributes"] == {"og_tenant": ["t2"], "dms_theme": ["dark"]}
    with pytest.raises(KeycloakPutError):
        t2.update_user("u3", {"enabled": False})


def test_deleting_removes_only_this_tenant_from_a_shared_person(t2, fake):
    fake.client_roles["c2"]["dms-admin"] = ["u23"]
    t2.delete_user("u23")
    assert "u23" not in fake.deleted
    assert fake.users["u23"]["attributes"]["og_tenant"] == ["t3"]
    assert fake.client_roles["c2"]["dms-admin"] == []
    t2.delete_user("u2")
    assert fake.deleted == ["u2"]
    with pytest.raises(KeycloakDeleteError):
        t2.delete_user("u3")


def test_password_only_for_a_person_of_this_tenant_alone(t2, fake):
    t2.set_user_password("u2", "neu-123456")
    assert fake.passwords == {"u2": "neu-123456"}
    with pytest.raises(SharedPersonError):
        t2.set_user_password("u23", "x" * 10)
    with pytest.raises(KeycloakPutError):
        t2.set_user_password("u3", "x" * 10)
    with pytest.raises(KeycloakPutError):  # unknown to the realm (P105-S51)
        t2.set_user_password("u-unknown", "x" * 10)
    with pytest.raises(KeycloakDeleteError):
        t2.delete_user("u-unknown")


def test_realm_roles_are_the_tenants_client_roles(t2, fake):
    t2.create_realm_role({"name": "dms-admin"}, skip_exists=True)
    assert "dms-admin" in fake.client_roles["c2"] and "dms-admin" not in fake.client_roles["c3"]
    t2.assign_realm_roles("u23", [{"name": "dms-admin"}])
    fake.client_roles["c2"]["dms-admin"].append("u3")  # stray, e.g. set by hand
    assert [u["username"] for u in t2.get_realm_role_members("dms-admin")] == ["carl"]
    assert [r["name"] for r in t2.get_realm_roles()] == ["dms-admin"]
    with pytest.raises(KeycloakGetError):
        t2.assign_realm_roles("u3", [{"name": "dms-admin"}])


def test_only_the_tenants_clients_and_sessions(t2, fake):
    assert {c["clientId"] for c in t2.get_clients()} == {"t2-dms-api"}
    with pytest.raises(KeycloakGetError):
        t2.get_client("f3")
    with pytest.raises(KeycloakDeleteError):
        t2.delete_client("c3")
    assert t2.get_client_sessions_stats() == [{"clientId": "t2-dms-api", "active": 2}]


def test_fachverfahren_clients_carry_the_tenant_but_the_own_client_doesnt(t2, fake):
    result = import_clients(
        t2,
        [{"client_id": "fv-bau", "name": "Bau", "rate_limit": 60}],
        audience="t2-dms-api",
        tenant="t2",
    )
    assert result["created"] == 1, result
    created = fake.created_clients[-1]
    assert created["clientId"] == "fv-t2-bau"
    assert created["attributes"]["dms.tenant"] == "t2"
    claim = next(m for m in created["protocolMappers"] if m["name"] == "og_tenant")
    assert claim["config"]["claim.value"] == "t2"
    # The tenant's own API client: the claim comes from the person, never fixed.
    t2.create_client(
        {"clientId": "t2-dms-api", "protocolMappers": [tenancy.user_attribute_mapper()]}
    )
    own = fake.created_clients[-1]
    assert [m["protocolMapper"] for m in own["protocolMappers"]] == [
        "oidc-usermodel-attribute-mapper"
    ]


def test_tenant_client_ids():
    assert tenant_client_id("fv-bau", "t2") == "fv-t2-bau"
    assert tenant_client_id("fv-t2-bau", "t2") == "fv-t2-bau"
    assert tenant_client_id("bau", "t2") == "fv-t2-bau"


class JoinAdmin:
    """Just what admitting and the tenant list need (P105-S47)."""

    def __init__(self) -> None:
        self.users = {
            "bert": {
                "id": "u3",
                "username": "bert",
                "email": "Bert@Example.test",
                "firstName": "Bert",
                "attributes": {"og_tenant": ["t3"]},
            },
            "anna": {
                "id": "u2",
                "username": "anna",
                "email": "anna@example.test",
                "attributes": {"og_tenant": ["t2"]},
            },
        }
        self.updates: list[tuple[str, dict]] = []
        self.groups = {
            "/t2": {
                "attributes": {
                    "og_display_name": ["Kreis Nord"],
                    "og_user_ui_url": ["https://nord"],
                }
            },
            "/t3": {"attributes": {"og_display_name": ["Amt Süd"]}},
        }

    def get_users(self, query=None):
        user = self.users.get((query or {}).get("username"))
        return [user] if user else []

    def update_user(self, user_id, payload):
        self.updates.append((user_id, payload))

    def get_group_by_path(self, path):
        if path not in self.groups:
            raise KeycloakGetError(error_message="nf", response_code=404)
        return self.groups[path]


def test_admitting_needs_username_and_email_and_keeps_other_tenants():
    admin = JoinAdmin()
    t2 = TenantKeycloakAdmin(admin, tenant="t2", client_id="t2-dms-api")
    assert t2.join_user("bert", "wrong@example.test") is None
    assert t2.join_user("nobody", "bert@example.test") is None
    assert t2.join_user("anna", "anna@example.test") is None  # already here
    assert admin.updates == []
    joined = t2.join_user("bert", " bert@example.test ")
    assert joined["attributes"]["og_tenant"] == ["t3", "t2"]
    user_id, payload = admin.updates[0]
    assert user_id == "u3" and payload["attributes"]["og_tenant"] == ["t3", "t2"]
    assert payload["firstName"] == "Bert" and "credentials" not in payload


def test_the_tenant_list_names_each_tenant_of_the_token():
    t2 = TenantKeycloakAdmin(JoinAdmin(), tenant="t2", client_id="t2-dms-api")
    entries = t2.directory_entries(["t2", "t3", "t9"])
    assert entries == [
        {
            "id": "t2",
            "display_name": "Kreis Nord",
            "user_ui_url": "https://nord",
            "admin_ui_url": None,
            "current": True,
        },
        {
            "id": "t3",
            "display_name": "Amt Süd",
            "user_ui_url": None,
            "admin_ui_url": None,
            "current": False,
        },
        {
            "id": "t9",
            "display_name": "t9",
            "user_ui_url": None,
            "admin_ui_url": None,
            "current": False,
        },
    ]
