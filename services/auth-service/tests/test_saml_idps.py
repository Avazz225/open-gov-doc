"""SAML 2.0 identity providers (P105-S10, ADR 0284 Decision 4): Keycloak's
identity brokering as auth-service configures it.

Keycloak is real in this suite, the IdP isn't: `saml.apply`/`saml.remove`
are replaced where an endpoint would reach one; the Keycloak payloads are
checked against a fake admin. The live check logs in through the test IdP
realm of the compose profile `saml`."""

import json
from urllib.parse import parse_qs, urlparse

import pytest
from auth_service import main, saml
from auth_service.consumer import make_handler
from auth_service.models import SamlIdp
from dms_eventbus_client import Event

IMPORTED = {
    "idpEntityId": "http://idp.example/realms/x",
    "singleSignOnServiceUrl": "http://idp.example/realms/x/protocol/saml",
    "signingCertificate": "MIIC...",
    "postBindingAuthnRequest": "true",
    "wantAuthnRequestsSigned": "true",
    "metadataDescriptorUrl": "http://idp.example/realms/x/protocol/saml/descriptor",
}
FORM = {
    "display_name": "ADFS Stadtverwaltung",
    "metadata_url": "https://10.1.2.3/metadata",
    "groups": ["Extern", " Bauleitung "],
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


# --- Keycloak payloads -------------------------------------------------------


def test_the_idp_payload_takes_the_metadata_and_our_rules():
    payload = saml.idp_payload(main.settings, _idp(), IMPORTED)
    config = payload["config"]
    assert payload["providerId"] == "saml" and payload["trustEmail"] is True
    assert payload["firstBrokerLoginFlowAlias"] == saml.FLOW_LINK
    assert config["singleSignOnServiceUrl"] == IMPORTED["singleSignOnServiceUrl"]
    assert config["entityId"] == saml.sp_info(main.settings, "adfs")["entity_id"]
    assert config["principalType"] == "SUBJECT"
    assert config["validateSignature"] == "true" and config["wantAssertionsSigned"] == "true"
    # Names and email only on first login: a linked directory user is read-only.
    assert config["syncMode"] == "IMPORT"

    other = saml.idp_payload(
        main.settings,
        _idp(link_existing=False, principal_attribute="upn", name_id_format="persistent"),
        IMPORTED,
    )
    assert other["firstBrokerLoginFlowAlias"] == saml.FLOW_CREATE
    assert other["config"]["principalType"] == "ATTRIBUTE"
    assert other["config"]["principalAttribute"] == "upn"
    assert other["config"]["nameIDPolicyFormat"].endswith(":persistent")


def test_mappers_import_names_once_and_map_each_allowed_group():
    mappers = saml.mappers(_idp(groups=["Extern", "Bauleitung"]))
    by_name = {m["name"]: m for m in mappers}
    assert by_name["og-doc-email"]["config"] == {
        "attribute.name": "email",
        "user.attribute": "email",
        "syncMode": "IMPORT",
    }
    group = by_name["og-doc-group-Extern"]
    assert group["identityProviderMapper"] == "saml-advanced-group-idp-mapper"
    assert group["config"]["group"] == "/Extern" and group["config"]["syncMode"] == "FORCE"
    assert json.loads(group["config"]["attributes"]) == [{"key": "groups", "value": "Extern"}]
    assert "og-doc-group-Bauleitung" in by_name


def test_sp_info_names_what_the_idp_needs():
    info = saml.sp_info(main.settings, "adfs")
    assert info["acs_url"] == f"{info['entity_id']}/broker/adfs/endpoint"
    assert info["metadata_url"].endswith("/broker/adfs/endpoint/descriptor")


class FakeAdmin:
    def __init__(self, directory_groups=()):
        self.directory_groups = set(directory_groups)
        self.idps: dict[str, dict] = {}
        self.idp_mappers: list[dict] = []
        self.groups: set[str] = set()
        self.flows: dict[str, list[dict]] = {}
        self.deleted_mappers: list[str] = []

        class Connection:
            def raw_post(inner, path, data):
                return type("R", (), {"status_code": 200, "json": lambda s: dict(IMPORTED)})()

            def raw_delete(inner, path):
                self.deleted_mappers.append(path.rsplit("/", 1)[-1])

        self.connection = Connection()

    def get_groups(self, query=None):
        return [{"name": n, "attributes": {"objectGUID": ["x"]}} for n in self.directory_groups]

    def create_group(self, payload, skip_exists=False):
        self.groups.add(payload["name"])

    def get_authentication_flows(self):
        return [{"alias": a} for a in self.flows]

    def create_authentication_flow(self, payload):
        self.flows[payload["alias"]] = []

    def create_authentication_flow_execution(self, payload, alias):
        self.flows[alias].append({"providerId": payload["provider"], "requirement": "DISABLED"})

    def get_authentication_flow_executions(self, alias):
        return self.flows[alias]

    def update_authentication_flow_executions(self, execution, alias):
        pass

    def get_idps(self):
        return list(self.idps.values())

    def create_idp(self, payload):
        self.idps[payload["alias"]] = payload

    def update_idp(self, alias, payload):
        self.idps[alias] = payload

    def get_idp_mappers(self, alias):
        return [{"id": f"m{i}", "name": m["name"]} for i, m in enumerate(self.idp_mappers)]

    def add_mapper_to_idp(self, alias, payload):
        self.idp_mappers.append(payload)

    def delete_idp(self, alias):
        self.idps.pop(alias)


def test_apply_creates_flows_groups_idp_and_mappers_and_updates_in_place():
    admin = FakeAdmin()
    idp = _idp()
    saml.apply(admin, main.settings, idp)
    assert set(admin.flows) == {saml.FLOW_LINK, saml.FLOW_CREATE}
    assert [e["requirement"] for e in admin.flows[saml.FLOW_LINK]] == ["ALTERNATIVE"] * 2
    assert [e["requirement"] for e in admin.flows[saml.FLOW_CREATE]] == ["REQUIRED"]
    assert admin.groups == {"Extern"}
    assert admin.idps["adfs"]["config"]["entityId"].endswith("/realms/dms")
    assert idp.sso_url == IMPORTED["singleSignOnServiceUrl"] and idp.imported_at is not None
    first = len(admin.idp_mappers)

    saml.apply(admin, main.settings, idp)
    # Our mappers are replaced, not doubled.
    assert len(admin.deleted_mappers) == first


def test_apply_refuses_groups_the_directory_brings():
    admin = FakeAdmin(directory_groups=["Bauamt"])
    with pytest.raises(saml.SamlError, match="Bauamt"):
        saml.apply(admin, main.settings, _idp(groups=["Bauamt", "Extern"]))
    assert admin.idps == {}


def test_apply_wants_a_signing_certificate_when_assertions_must_be_signed():
    admin = FakeAdmin()
    admin.connection.raw_post = lambda path, data: type(
        "R", (), {"status_code": 200, "json": lambda s: {"singleSignOnServiceUrl": "x"}}
    )()
    with pytest.raises(saml.SamlError, match="Signaturzertifikat"):
        saml.apply(admin, main.settings, _idp())


def test_the_metadata_url_follows_the_outbound_rule():
    with pytest.raises(saml.SamlError):
        saml.check_metadata_url("http://localhost:8080/realms/x/protocol/saml/descriptor", [])
    saml.check_metadata_url(
        "http://localhost:8080/realms/x/protocol/saml/descriptor", ["localhost"]
    )
    with pytest.raises(saml.SamlError):
        saml.check_metadata_url("http://169.254.169.254/metadata", ["0.0.0.0/0"])


# --- API -----------------------------------------------------------------------


@pytest.fixture
def fake_apply(monkeypatch):
    monkeypatch.setattr(main.settings, "saml_allowed_networks", ["10.0.0.0/8"])
    applied: list[str] = []

    def apply(admin, settings, idp):
        applied.append(idp.alias)
        idp.idp_entity_id = IMPORTED["idpEntityId"]
        idp.sso_url = IMPORTED["singleSignOnServiceUrl"]

    removed: list[str] = []
    monkeypatch.setattr(saml, "apply", apply)
    monkeypatch.setattr(saml, "remove", lambda admin, alias: removed.append(alias))
    return applied, removed


def _login_headers(client, test_user) -> dict[str, str]:
    tokens = client.post("/login", json=test_user).json()
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def test_the_saml_endpoints_need_user_management(client, test_user):
    headers = _login_headers(client, test_user)
    assert client.get("/saml-idps", headers=headers).status_code == 403
    assert client.put("/saml-idps/adfs", json=FORM, headers=headers).status_code == 403
    assert client.delete("/saml-idps/adfs", headers=headers).status_code == 403


def test_create_list_offer_and_delete(client, domain_admin_auth_headers, fake_apply):
    applied, removed = fake_apply
    response = client.put("/saml-idps/adfs", json=FORM, headers=domain_admin_auth_headers)
    assert response.status_code == 200, response.text
    idp = response.json()["idp"]
    assert response.json()["status"] == "applied" and applied == ["adfs"]
    assert idp["groups"] == ["Bauleitung", "Extern"]
    assert idp["sso_url"] == IMPORTED["singleSignOnServiceUrl"]
    assert idp["sp"]["acs_url"].endswith("/broker/adfs/endpoint")
    assert idp["updated_by"] == "users-admin"

    hidden = {**FORM, "display_name": "Versteckt", "hide_on_login": True}
    client.put("/saml-idps/intern", json=hidden, headers=domain_admin_auth_headers)
    # Public, without a token: only what the login page offers.
    assert client.get("/saml-idps/public").json() == [
        {"alias": "adfs", "display_name": "ADFS Stadtverwaltung"}
    ]
    listed = client.get("/saml-idps", headers=domain_admin_auth_headers).json()
    assert [i["alias"] for i in listed] == ["adfs", "intern"]

    assert client.delete("/saml-idps/adfs", headers=domain_admin_auth_headers).status_code == 204
    assert removed == ["adfs"]
    assert client.delete("/saml-idps/adfs", headers=domain_admin_auth_headers).status_code == 404


def test_saving_refuses_a_bad_alias_and_both_metadata_kinds(
    client, domain_admin_auth_headers, fake_apply
):
    bad = client.put("/saml-idps/ADFS!", json=FORM, headers=domain_admin_auth_headers)
    assert bad.status_code == 422 and "Kürzel" in bad.json()["detail"]
    both = client.put(
        "/saml-idps/adfs",
        json={**FORM, "metadata_xml": "<EntityDescriptor/>"},
        headers=domain_admin_auth_headers,
    )
    assert both.status_code == 422
    assert client.get("/saml-idps", headers=domain_admin_auth_headers).json() == []


def test_four_eyes_defers_and_the_approval_applies(
    client, domain_admin_auth_headers, fake_apply, monkeypatch
):
    applied, _ = fake_apply
    captured: dict = {}

    async def fake_defer(action_type, initiated_by, payload):
        captured.update(action_type=action_type, payload=payload)
        return "req-9"

    monkeypatch.setattr(main, "_maybe_defer_to_approval", fake_defer)
    response = client.put("/saml-idps/adfs", json=FORM, headers=domain_admin_auth_headers)
    assert response.json()["status"] == "pending_approval" and applied == []
    assert captured["action_type"] == "auth.saml_idp.update"
    client.portal.call(main._apply_approved_saml_idp, captured["payload"], "anna", "bob")
    assert applied == ["adfs"]
    assert client.get("/saml-idps", headers=domain_admin_auth_headers).json()[0]["updated_by"] == (
        "anna"
    )


async def test_the_consumer_hands_an_approved_idp_to_main():
    received = []

    async def fake_apply(payload, initiated_by, actor):
        received.append((payload["alias"], actor))

    handler = make_handler(
        None,
        activation_minutes=1,
        publish_event=None,
        keycloak_admin=None,
        apply_saml_idp=fake_apply,
    )
    event = Event(
        event_type="permission.approval.approved",
        service_name="permission-service",
        payload={
            "action_type": "auth.saml_idp.update",
            "request_id": "r",
            "payload": {"alias": "adfs", "values": {}},
        },
        actor="bob",
    )
    await handler(event.to_bytes())
    assert received == [("adfs", "bob")]


def test_authorize_with_an_idp_hint(client, domain_admin_auth_headers, fake_apply):
    redirect = "http://localhost:3000/login/callback/"
    unknown = client.get(
        "/oidc/authorize", params={"redirect_uri": redirect, "state": "s", "idp": "adfs"}
    )
    assert unknown.status_code == 404
    client.put("/saml-idps/adfs", json=FORM, headers=domain_admin_auth_headers)
    url = client.get(
        "/oidc/authorize", params={"redirect_uri": redirect, "state": "s", "idp": "adfs"}
    ).json()["authorization_url"]
    assert parse_qs(urlparse(url).query)["kc_idp_hint"] == ["adfs"]
    plain = client.get("/oidc/authorize", params={"redirect_uri": redirect, "state": "s"}).json()
    assert "kc_idp_hint" not in plain["authorization_url"]

    client.put(
        "/saml-idps/adfs", json={**FORM, "enabled": False}, headers=domain_admin_auth_headers
    )
    off = client.get(
        "/oidc/authorize", params={"redirect_uri": redirect, "state": "s", "idp": "adfs"}
    )
    assert off.status_code == 404


def test_an_update_without_metadata_keeps_the_stored_xml(
    client, domain_admin_auth_headers, fake_apply
):
    with_xml = {"display_name": "X", "metadata_xml": "<EntityDescriptor/>"}
    first = client.put("/saml-idps/xml-idp", json=with_xml, headers=domain_admin_auth_headers)
    assert first.json()["idp"]["has_metadata_xml"] is True
    renamed = client.put(
        "/saml-idps/xml-idp", json={"display_name": "Y"}, headers=domain_admin_auth_headers
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["idp"]["has_metadata_xml"] is True
    switched = client.put(
        "/saml-idps/xml-idp", json={**FORM, "display_name": "Z"}, headers=domain_admin_auth_headers
    )
    assert switched.json()["idp"]["has_metadata_xml"] is False
