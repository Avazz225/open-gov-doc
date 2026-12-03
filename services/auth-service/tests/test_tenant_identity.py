"""Directory, SAML and groups of a tenant on a shared Keycloak realm (P105-S44,
ADR 0288): the names in the realm, the tenant's side of the platform's apply
step, and the groups claim."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from auth_service import directory, main, saml, tenancy
from auth_service.models import DirectoryConfig, SamlIdp
from auth_service.tenancy import TenantKeycloakAdmin
from keycloak.exceptions import KeycloakGetError

PLATFORM_KEY = "test-platform-key"
TENANT_SETTINGS = SimpleNamespace(
    keycloak_realm="mandanten",
    keycloak_tenant="t2",
    keycloak_base_url="http://keycloak:8080",
    keycloak_public_base_url="http://localhost:8080",
)
FORM = {
    "display_name": "ADFS Bauamt",
    "metadata_url": "https://10.1.2.3/metadata",
    "groups": ["Extern"],
}


def _idp(**overrides) -> SamlIdp:
    values = {
        "alias": "adfs",
        "display_name": "ADFS",
        "enabled": True,
        "hide_on_login": False,
        "metadata_url": "https://idp.example/metadata",
        "metadata_xml": None,
        "name_id_format": "unspecified",
        "principal_attribute": None,
        "email_attribute": "email",
        "first_name_attribute": "givenName",
        "last_name_attribute": "surname",
        "groups_attribute": "groups",
        "groups": ["Extern"],
        "want_assertions_signed": True,
        "link_existing": True,
    }
    values.update(overrides)
    return SamlIdp(**values)


# --- names in the shared realm ----------------------------------------------


def test_groups_claim_keeps_only_the_tenants_groups():
    groups = ["/t2/Bauamt", "/t3/Bauamt", "/t2/Amt/Leitung", "/t22/X", "Bauamt"]
    assert tenancy.tenant_groups(groups, "t2") == ["Bauamt", "Amt/Leitung"]


def test_saml_names_and_mappers_carry_the_tenant():
    info = saml.sp_info(TENANT_SETTINGS, "adfs")
    assert info["entity_id"] == "http://localhost:8080/realms/mandanten/tenants/t2"
    assert info["acs_url"].endswith("/realms/mandanten/broker/t2-adfs/endpoint")
    mappers = saml.mappers(_idp(), TENANT_SETTINGS)
    assert {m["identityProviderAlias"] for m in mappers} == {"t2-adfs"}
    group = next(m for m in mappers if m["identityProviderMapper"].endswith("group-idp-mapper"))
    assert group["config"]["group"] == "/t2/Extern"
    tenant = next(
        m for m in mappers if m["identityProviderMapper"] == "hardcoded-attribute-idp-mapper"
    )
    assert tenant["config"] == {
        "attribute": "og_tenant",
        "attribute.value": "t2",
        "syncMode": "IMPORT",
    }
    payload = saml.idp_payload(TENANT_SETTINGS, _idp(), {"singleSignOnServiceUrl": "x"})
    assert payload["alias"] == "t2-adfs" and payload["config"]["entityId"] == info["entity_id"]


def test_standalone_saml_names_are_unchanged():
    plain = SimpleNamespace(**{**vars(TENANT_SETTINGS), "keycloak_tenant": None})
    assert saml.sp_info(plain, "adfs")["acs_url"].endswith("/realms/mandanten/broker/adfs/endpoint")
    assert all(m["identityProviderAlias"] == "adfs" for m in saml.mappers(_idp(), plain))
    assert not any(
        m["identityProviderMapper"] == "hardcoded-attribute-idp-mapper"
        for m in saml.mappers(_idp(), plain)
    )


def test_directory_groups_live_below_the_tenant():
    config = DirectoryConfig(vendor="ad", groups_dn="OU=Groups,DC=x")
    assert directory.group_mapper_config(config, "t2")["groups.path"] == ["/t2"]
    assert directory.group_mapper_config(config)["groups.path"] == ["/"]
    assert directory.tenant_mapper_config("t2") == {
        "user.model.attribute": ["og_tenant"],
        "attribute.value": ["t2"],
    }


class GroupAdmin:
    def __init__(self) -> None:
        self.groups = {
            "/t2": {"id": "g2", "path": "/t2"},
            "/t2/Bauamt": {"id": "g2b", "path": "/t2/Bauamt"},
            "/t3/Bauamt": {"id": "g3b", "path": "/t3/Bauamt"},
        }
        self.created: list[dict] = []

    def get_group_by_path(self, path):
        if path not in self.groups:
            raise KeycloakGetError(error_message="nf", response_code=404)
        return self.groups[path]

    def create_group(self, payload, parent=None, skip_exists=False):
        self.created.append(payload)
        self.groups[f"/{payload['name']}"] = {"id": "new", "path": f"/{payload['name']}"}

    def get_group_children(self, group_id, query=None, full_hierarchy=False):
        return [g for g in self.groups.values() if g["path"].startswith("/t2/")]

    def get_group(self, group_id, full_hierarchy=False):
        return next(g for g in self.groups.values() if g["id"] == group_id)

    def get_group_members(self, group_id, query=None):
        return [{"id": "u", "attributes": {"og_tenant": ["t2"]}}]


def test_the_facade_shows_only_the_tenants_groups():
    t2 = TenantKeycloakAdmin(GroupAdmin(), tenant="t2", client_id="t2-dms-api")
    assert [g["path"] for g in t2.get_groups()] == ["/t2/Bauamt"]
    assert t2.get_group_by_path("/Bauamt")["id"] == "g2b"
    with pytest.raises(KeycloakGetError):
        t2.get_group("g3b")
    with pytest.raises(KeycloakGetError):
        t2.get_group_members("g3b")
    assert len(t2.get_group_members("g2b")) == 1
    fresh = TenantKeycloakAdmin(GroupAdmin(), tenant="t9", client_id="t9-dms-api")
    fresh.tenant_root_id()
    assert fresh._admin.created == [{"name": "t9"}]


# --- the tenant's side of the platform's apply step ------------------------


@pytest.fixture
def tenant_mode(monkeypatch):
    monkeypatch.setattr(main.settings, "keycloak_tenant", "t2")
    monkeypatch.setattr(main.settings, "fleet_agent_api_key", PLATFORM_KEY)
    monkeypatch.setattr(main.settings, "saml_allowed_networks", ["10.0.0.0/8"])

    def must_not_apply(*args, **kwargs):
        raise AssertionError("a tenant never applies to the shared realm itself")

    monkeypatch.setattr(saml, "apply", must_not_apply)
    monkeypatch.setattr(saml, "remove", must_not_apply)
    monkeypatch.setattr(directory, "apply", must_not_apply)


def test_saml_waits_for_the_platform(client, domain_admin_auth_headers, tenant_mode):
    response = client.put("/saml-idps/adfs", json=FORM, headers=domain_admin_auth_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "pending_platform"
    assert body["idp"]["platform_state"] == "pending"
    assert body["idp"]["sp"]["acs_url"].endswith("/broker/t2-adfs/endpoint")
    # Not offered at the login page before the platform has applied it.
    assert client.get("/saml-idps/public").json() == []

    key = {"Authorization": f"Bearer {PLATFORM_KEY}"}
    assert client.get("/platform/identity").status_code == 401
    assert (
        client.get("/platform/identity", headers={"Authorization": "Bearer x"}).status_code == 401
    )
    identity = client.get("/platform/identity", headers=key).json()
    assert identity["tenant"] == "t2"
    assert [i["alias"] for i in identity["saml"]] == ["adfs"]
    assert identity["saml"][0]["platform_state"] == "pending"

    result = {"saml": {"adfs": {"idp_entity_id": "urn:adfs", "sso_url": "https://10.1.2.3/sso"}}}
    assert client.post("/platform/identity/result", json=result, headers=key).status_code == 204
    assert client.get("/saml-idps/public").json() == [
        {"alias": "adfs", "display_name": "ADFS Bauamt"}
    ]

    # Deleting: off at once, gone after the platform removed it.
    assert client.delete("/saml-idps/adfs", headers=domain_admin_auth_headers).status_code == 204
    assert client.get("/saml-idps/public").json() == []
    listed = client.get("/saml-idps", headers=domain_admin_auth_headers).json()
    assert listed[0]["platform_state"] == "delete"
    removed = {"saml": {"adfs": {"removed": True}}}
    assert client.post("/platform/identity/result", json=removed, headers=key).status_code == 204
    assert client.get("/saml-idps", headers=domain_admin_auth_headers).json() == []


def test_the_platform_endpoints_exist_only_for_a_tenant(client, monkeypatch):
    monkeypatch.setattr(main.settings, "keycloak_tenant", None)
    monkeypatch.setattr(main.settings, "fleet_agent_api_key", PLATFORM_KEY)
    key = {"Authorization": f"Bearer {PLATFORM_KEY}"}
    assert client.get("/platform/identity", headers=key).status_code == 404


def test_the_directory_waits_for_the_platform(client, domain_admin_auth_headers, tenant_mode):
    response = client.post("/directory-config/test", json={}, headers=domain_admin_auth_headers)
    assert response.status_code == 409
    response = client.post("/directory-config/sync", headers=domain_admin_auth_headers)
    assert response.status_code == 409
