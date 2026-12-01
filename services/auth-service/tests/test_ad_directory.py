"""The AD/LDAP directory (P105-S8, ADR 0284): Keycloak's LDAP federation as
auth-service configures it, and the locking reconciliation.

Keycloak is real in this suite, the directory isn't: every step that would
reach a directory through Keycloak (`apply`, `test`, `sync`, the user list,
the logout) is replaced by a fake here. The live check against the Samba DC
of the compose profile `directory` covers the real path."""

import base64
import os

import pytest
from auth_service import directory, main
from auth_service.consumer import make_handler
from auth_service.models import DirectoryConfig, DirectoryUser
from dms_eventbus_client import Event
from keycloak.exceptions import KeycloakPostError
from sqlalchemy import select

KEY = base64.b64encode(os.urandom(32)).decode()
URL = "ldaps://10.20.30.40"

FORM = {
    "enabled": True,
    "connection_url": URL,
    "bind_dn": "svc-ogdoc@ogdoc.test",
    "bind_password": "Geheim-1!",
    "users_dn": "OU=Users,OU=OGDoc,DC=ogdoc,DC=test",
    "groups_dn": "OU=Groups,OU=OGDoc,DC=ogdoc,DC=test",
}


@pytest.fixture
def directory_settings(monkeypatch):
    monkeypatch.setattr(main.settings, "directory_credentials_key", KEY)
    monkeypatch.setattr(main.settings, "directory_allowed_networks", ["10.0.0.0/8"])
    return main.settings


@pytest.fixture
def fake_keycloak(monkeypatch):
    """Records what would have gone to Keycloak."""
    calls: dict[str, list] = {"apply": [], "test": [], "sync": [], "logout": []}
    accounts: list[directory.DirectoryAccount] = []

    def fake_apply(admin, realm, config, password, standalone_kerberos=False):
        calls["apply"].append((config.enabled, password))
        config.component_id = config.component_id or "comp-1"
        config.group_mapper_id = "map-1" if config.groups_enabled else None

    def fake_test(admin, realm, config, password):
        calls["test"].append((config.connection_url, password))

    def fake_sync(admin, realm, config, mode):
        calls["sync"].append(mode)
        return {"mode": mode, "users": {"added": len(accounts)}, "groups": {"added": 3}}

    monkeypatch.setattr(directory, "apply", fake_apply)
    monkeypatch.setattr(directory, "test", fake_test)
    monkeypatch.setattr(directory, "sync", fake_sync)
    monkeypatch.setattr(directory, "directory_users", lambda admin, cid: list(accounts))
    calls["accounts"] = accounts
    return calls


def _patch_logout(client, monkeypatch, calls):
    monkeypatch.setattr(
        client.app.state.keycloak_admin, "user_logout", lambda uid: calls["logout"].append(uid)
    )


# --- Keycloak's configuration ------------------------------------------------


def _config(**overrides) -> DirectoryConfig:
    values = {
        "enabled": True,
        "connection_url": URL,
        "vendor": "ad",
        "start_tls": False,
        "allow_insecure": False,
        "bind_dn": "svc@x",
        "users_dn": "OU=Users,DC=x",
        "user_filter": None,
        "username_attribute": "sAMAccountName",
        "groups_enabled": True,
        "groups_dn": "OU=Groups,DC=x",
        "group_filter": None,
        "full_sync_seconds": 86400,
        "changed_sync_seconds": 0,
    }
    values.update(overrides)
    return DirectoryConfig(**values)


def test_component_config_is_a_read_only_ad_federation_of_single_value_lists():
    config = directory.component_config(_config(), "pw")
    assert all(isinstance(v, list) and len(v) == 1 for v in config.values())
    assert config["vendor"] == ["ad"]
    assert config["editMode"] == ["READ_ONLY"]
    assert config["bindCredential"] == ["pw"]
    assert config["usernameLDAPAttribute"] == ["sAMAccountName"]
    assert config["uuidLDAPAttribute"] == ["objectGUID"]
    assert config["fullSyncPeriod"] == ["86400"]
    # 0 switches Keycloak's periodic sync off.
    assert config["changedSyncPeriod"] == ["-1"]
    mapper = directory.group_mapper_config(_config())
    assert mapper["mode"] == ["READ_ONLY"]
    assert mapper["groups.dn"] == ["OU=Groups,DC=x"]


class FakeAdmin:
    def __init__(self):
        self.components: dict[str, dict] = {}
        self.deleted: list[str] = []
        self.browser_flow = "browser"
        self.flows: dict[str, list[dict]] = {}

    def get_realm(self, realm):
        return {"id": "realm-uuid", "realm": realm, "browserFlow": self.browser_flow}

    def update_realm(self, realm, payload):
        self.browser_flow = payload["browserFlow"]

    def get_authentication_flows(self):
        return [{"alias": a} for a in self.flows]

    def copy_authentication_flow(self, payload, flow_alias):
        self.flows[payload["newName"]] = [{"providerId": "auth-spnego", "requirement": "DISABLED"}]

    def get_authentication_flow_executions(self, alias):
        return self.flows[alias]

    def update_authentication_flow_executions(self, execution, alias):
        pass

    def get_components(self, query):
        return [
            c
            for c in self.components.values()
            if c["parentId"] == query["parent"] and c["providerType"] == query["type"]
        ]

    def create_component(self, payload):
        cid = f"c{len(self.components) + 1}"
        self.components[cid] = {**payload, "id": cid}
        return cid

    def update_component(self, cid, payload):
        self.components[cid] = payload

    def delete_component(self, cid):
        self.deleted.append(cid)
        self.components.pop(cid)


def test_apply_parents_the_component_by_realm_id_and_updates_in_place():
    admin = FakeAdmin()
    config = _config()
    directory.apply(admin, "dms", config, "pw")
    component = admin.components[config.component_id]
    # The realm's id, never its name (found in P105-S8).
    assert component["parentId"] == "realm-uuid"
    mapper = admin.components[config.group_mapper_id]
    assert mapper["parentId"] == config.component_id
    assert mapper["providerId"] == "group-ldap-mapper"

    first = config.component_id
    config.enabled = False
    directory.apply(admin, "dms", config, "pw")
    # Disabling switches the component off; it is never deleted (that would
    # remove every directory user from Keycloak).
    assert config.component_id == first
    assert admin.components[first]["config"]["enabled"] == ["false"]
    assert first not in admin.deleted

    config.groups_enabled = False
    directory.apply(admin, "dms", config, "pw")
    assert config.group_mapper_id is None
    assert admin.deleted == ["c2"]


def test_check_url_follows_the_outbound_rule_and_wants_encryption():
    allowed = ["10.0.0.0/8"]
    directory.check_url(URL, allowed, allow_insecure=False, start_tls=False)
    directory.check_url("ldap://10.1.1.1", allowed, allow_insecure=False, start_tls=True)
    directory.check_url("ldap://10.1.1.1", allowed, allow_insecure=True, start_tls=False)
    with pytest.raises(directory.DirectoryError, match="Unverschlüsselt"):
        directory.check_url("ldap://10.1.1.1", allowed, allow_insecure=False, start_tls=False)
    with pytest.raises(directory.DirectoryError):
        directory.check_url("ldaps://192.168.1.1", allowed, allow_insecure=False, start_tls=False)
    with pytest.raises(directory.DirectoryError):
        directory.check_url(
            "ldaps://169.254.169.254", ["0.0.0.0/0"], allow_insecure=False, start_tls=False
        )
    with pytest.raises(directory.DirectoryError):
        directory.check_url("http://10.1.1.1", allowed, allow_insecure=True, start_tls=False)


# --- Locking (Decision 2) -----------------------------------------------------


async def test_reconcile_locks_once_and_unlocks(session_factory):
    ended: list[str] = []

    async def end_sessions(user_id):
        ended.append(user_id)

    anna = directory.DirectoryAccount("u-anna", "anna.amt", True)
    dora = directory.DirectoryAccount("u-dora", "dora.dienst", True)
    async with session_factory() as session:
        first = await directory.reconcile(session, [anna, dora], end_sessions)
        await session.commit()
    assert first.locked == [] and first.seen == 2

    dora_off = directory.DirectoryAccount("u-dora", "dora.dienst", False)
    async with session_factory() as session:
        result = await directory.reconcile(session, [anna, dora_off], end_sessions)
        await session.commit()
    assert result.locked == [{"id": "u-dora", "username": "dora.dienst", "reason": "disabled"}]
    assert ended == ["u-dora"]

    async with session_factory() as session:
        again = await directory.reconcile(session, [anna, dora_off], end_sessions)
        await session.commit()
    assert again.locked == [] and ended == ["u-dora"]

    async with session_factory() as session:
        back = await directory.reconcile(session, [anna, dora], end_sessions)
        await session.commit()
    assert back.unlocked == [{"id": "u-dora", "username": "dora.dienst"}]

    # Gone from the directory: locked as removed, once.
    async with session_factory() as session:
        gone = await directory.reconcile(session, [dora], end_sessions)
        await session.commit()
        twice = await directory.reconcile(session, [dora], end_sessions)
        await session.commit()
        row = await session.get(DirectoryUser, "u-anna")
    assert gone.locked == [{"id": "u-anna", "username": "anna.amt", "reason": "removed"}]
    assert twice.locked == []
    assert row.locked and row.lock_reason == "removed"
    assert ended == ["u-dora", "u-anna"]


async def test_an_empty_user_list_while_users_are_known_changes_nothing(
    session_factory, monkeypatch
):
    async def end_sessions(user_id):
        raise AssertionError("no session may be ended")

    async with session_factory() as session:
        await directory.reconcile(
            session, [directory.DirectoryAccount("u-1", "x", True)], end_sessions
        )
        await session.commit()
    monkeypatch.setattr(directory, "directory_users", lambda admin, cid: [])
    async with session_factory() as session:
        config = await directory.get_config(session)
        config.component_id = "comp"
        result = await directory.reconcile_now(session, None, config, end_sessions)
        await session.commit()
        row = await session.get(DirectoryUser, "u-1")
    assert result is None
    assert "ausgesetzt" in config.last_error
    assert row.locked is False


# --- API ------------------------------------------------------------------------


def _login_headers(client, test_user) -> dict[str, str]:
    tokens = client.post("/login", json=test_user).json()
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def test_the_directory_endpoints_need_user_management(client, test_user):
    headers = _login_headers(client, test_user)
    assert client.get("/directory-config", headers=headers).status_code == 403
    assert client.put("/directory-config", json=FORM, headers=headers).status_code == 403
    assert client.post("/directory-config/test", headers=headers).status_code == 403
    assert client.post("/directory-config/sync", headers=headers).status_code == 403
    assert client.get("/directory-config/status", headers=headers).status_code == 403


def test_saving_switched_off_stores_without_keycloak_and_never_returns_the_password(
    client, domain_admin_auth_headers, directory_settings, fake_keycloak
):
    response = client.put(
        "/directory-config", json={**FORM, "enabled": False}, headers=domain_admin_auth_headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "applied"
    assert body["config"]["has_bind_password"] is True
    assert body["config"]["configured"] is False
    assert "Geheim" not in response.text
    assert fake_keycloak["apply"] == []

    got = client.get("/directory-config", headers=domain_admin_auth_headers).json()
    assert got["bind_dn"] == FORM["bind_dn"]
    assert "bind_password" not in got and "Geheim" not in str(got)


def test_switching_on_applies_with_the_stored_password(
    client, domain_admin_auth_headers, directory_settings, fake_keycloak
):
    client.put(
        "/directory-config", json={**FORM, "enabled": False}, headers=domain_admin_auth_headers
    )
    without_password = {k: v for k, v in FORM.items() if k != "bind_password"}
    response = client.put(
        "/directory-config", json=without_password, headers=domain_admin_auth_headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["config"]["configured"] is True
    assert fake_keycloak["apply"] == [(True, "Geheim-1!")]


def test_saving_refuses_plain_ldap_and_incomplete_settings(
    client, domain_admin_auth_headers, directory_settings, fake_keycloak
):
    plain = client.put(
        "/directory-config",
        json={**FORM, "connection_url": "ldap://10.1.1.1"},
        headers=domain_admin_auth_headers,
    )
    assert plain.status_code == 422
    assert "Unverschlüsselt" in plain.json()["detail"]
    incomplete = client.put(
        "/directory-config", json={**FORM, "users_dn": None}, headers=domain_admin_auth_headers
    )
    assert incomplete.status_code == 422
    assert "Benutzer-DN" in incomplete.json()["detail"]
    assert fake_keycloak["apply"] == []
    # Nothing was stored.
    got = client.get("/directory-config", headers=domain_admin_auth_headers).json()
    assert got["connection_url"] is None


def test_saving_without_a_credentials_key_is_refused(
    client, domain_admin_auth_headers, monkeypatch, fake_keycloak
):
    monkeypatch.setattr(main.settings, "directory_credentials_key", None)
    monkeypatch.setattr(main.settings, "directory_allowed_networks", ["10.0.0.0/8"])
    response = client.put("/directory-config", json=FORM, headers=domain_admin_auth_headers)
    assert response.status_code == 400
    assert "DMS_DIRECTORY_CREDENTIALS_KEY" in response.json()["detail"]


def test_four_eyes_defers_with_the_password_encrypted_and_the_approval_applies(
    client, domain_admin_auth_headers, directory_settings, fake_keycloak, monkeypatch
):
    captured: dict = {}

    async def fake_defer(action_type, initiated_by, payload):
        captured.update(action_type=action_type, payload=payload)
        return "req-1"

    monkeypatch.setattr(main, "_maybe_defer_to_approval", fake_defer)
    response = client.put("/directory-config", json=FORM, headers=domain_admin_auth_headers)
    assert response.json() == {
        "status": "pending_approval",
        "config": None,
        "approval_request_id": "req-1",
    }
    assert captured["action_type"] == "auth.directory_config.update"
    assert "Geheim" not in str(captured["payload"])
    assert fake_keycloak["apply"] == []

    # The approved request, as the consumer hands it over.
    client.portal.call(main._apply_approved_directory_config, captured["payload"], "anna", "bob")
    assert fake_keycloak["apply"] == [(True, "Geheim-1!")]
    got = client.get("/directory-config", headers=domain_admin_auth_headers).json()
    assert got["configured"] is True and got["updated_by"] == "anna"


async def test_the_consumer_hands_an_approved_directory_change_to_main():
    received = []

    async def fake_apply(payload, initiated_by, actor):
        received.append((payload, actor))

    handler = make_handler(
        None,
        activation_minutes=1,
        publish_event=None,
        keycloak_admin=None,
        apply_directory_config=fake_apply,
    )
    event = Event(
        event_type="permission.approval.approved",
        service_name="permission-service",
        payload={
            "action_type": "auth.directory_config.update",
            "request_id": "r",
            "payload": {"values": {"enabled": False}},
        },
        actor="bob",
    )
    await handler(event.to_bytes())
    assert received == [({"values": {"enabled": False}}, "bob")]


def test_the_connection_test_uses_the_form_and_reports_refusals(
    client, domain_admin_auth_headers, directory_settings, fake_keycloak, monkeypatch
):
    client.put(
        "/directory-config", json={**FORM, "enabled": False}, headers=domain_admin_auth_headers
    )
    other = {
        **{k: v for k, v in FORM.items() if k != "bind_password"},
        "connection_url": "ldaps://10.9.9.9",
    }
    ok = client.post(
        "/directory-config/test", json={"config": other}, headers=domain_admin_auth_headers
    )
    assert ok.status_code == 204, ok.text
    assert fake_keycloak["test"] == [("ldaps://10.9.9.9", "Geheim-1!")]
    # The test stored nothing.
    got = client.get("/directory-config", headers=domain_admin_auth_headers).json()
    assert got["connection_url"] == URL

    def refuse(admin, realm, config, password):
        raise KeycloakPostError(
            error_message=b'{"errorMessage":"LDAPErrorInvalidCredentials"}', response_code=400
        )

    monkeypatch.setattr(directory, "test", refuse)
    bad = client.post("/directory-config/test", headers=domain_admin_auth_headers)
    assert bad.status_code == 502
    assert "InvalidCredentials" in bad.json()["detail"]


def test_sync_locks_a_disabled_user_and_the_status_shows_it(
    client, domain_admin_auth_headers, directory_settings, fake_keycloak, monkeypatch
):
    _patch_logout(client, monkeypatch, fake_keycloak)
    off = client.post("/directory-config/sync", headers=domain_admin_auth_headers)
    assert off.status_code == 409

    client.put("/directory-config", json=FORM, headers=domain_admin_auth_headers)
    accounts = fake_keycloak["accounts"]
    accounts += [
        directory.DirectoryAccount("u-anna", "anna.amt", True),
        directory.DirectoryAccount("u-emil", "emil.ehemalig", False),
    ]
    response = client.post("/directory-config/sync?mode=full", headers=domain_admin_auth_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["sync"]["mode"] == "full"
    assert body["reconcile"]["locked"] == [
        {"id": "u-emil", "username": "emil.ehemalig", "reason": "disabled"}
    ]
    assert fake_keycloak["logout"] == ["u-emil"]

    status = client.get("/directory-config/status", headers=domain_admin_auth_headers).json()
    assert status["configured"] is True
    assert status["users"] == 2 and status["locked"] == 1
    assert status["locked_users"][0]["username"] == "emil.ehemalig"
    assert status["last_sync"]["mode"] == "full"

    assert (
        client.post(
            "/directory-config/sync?mode=sometimes", headers=domain_admin_auth_headers
        ).status_code
        == 422
    )


async def test_rows_survive_as_the_record_of_who_was_locked(session_factory):
    """A directory user Keycloak deleted stays resolvable by name here."""
    async with session_factory() as session:
        await directory.reconcile(
            session, [directory.DirectoryAccount("u-x", "xaver", True)], _noop
        )
        await directory.reconcile(session, [], _noop)
        await session.commit()
        rows = (await session.execute(select(DirectoryUser))).scalars().all()
    assert [(r.username, r.lock_reason) for r in rows] == [("xaver", "removed")]


async def _noop(user_id):
    return None


# --- Directory groups into permission-service (P105-S9) ----------------------


def test_the_group_mapper_writes_the_directory_object_id_onto_the_group():
    assert directory.group_mapper_config(_config())["mapped.group.attributes"] == ["objectGUID"]
    other = directory.group_mapper_config(_config(vendor="other"))
    assert other["mapped.group.attributes"] == ["entryUUID"]


def test_the_allow_list_takes_names_and_prefixes():
    assert directory.allowed_group("Bauamt", None)
    assert directory.allowed_group("Bauamt", [])
    assert directory.allowed_group("bauamt", ["Bauamt"])
    assert directory.allowed_group("Amt-Nord", ["Amt-*"])
    assert not directory.allowed_group("Kaemmerei", ["Bauamt", "Amt-*"])


class GroupAdmin:
    def get_groups(self, query):
        return [
            {"id": "k1", "name": "Bauamt", "attributes": {"objectGUID": ["G1"]}},
            {"id": "k2", "name": "Kaemmerei", "attributes": {"objectGUID": ["G2"]}},
            {"id": "k3", "name": "Lokal", "attributes": {}},
            {"id": "k4", "name": "Amtsleitung"},
        ]

    def get_group(self, group_id):
        return {"id": group_id, "attributes": {"objectGUID": ["G4"]}}

    def get_group_members(self, group_id):
        return {
            "k1": [
                {"id": "anna", "enabled": True, "federationLink": "comp"},
                {"id": "emil", "enabled": False, "federationLink": "comp"},
                {"id": "local-user", "enabled": True},
            ],
            "k4": [{"id": "carla", "enabled": True, "federationLink": "comp"}],
        }.get(group_id, [])


def test_directory_groups_are_those_with_an_object_id_and_only_active_directory_members():
    config = _config(component_id="comp", groups_allow=["Bauamt", "Amts*"])
    found, groups = directory.directory_groups(GroupAdmin(), config)
    assert found == 3  # Lokal is a Keycloak group of its own
    assert groups == [
        {"external_id": "G1", "name": "Bauamt", "members": ["anna"]},
        {"external_id": "G4", "name": "Amtsleitung", "members": ["carla"]},
    ]


class FakePermissionClient:
    def __init__(self):
        self.sent: list[list[dict]] = []

    async def mirror_directory_groups(self, groups):
        self.sent.append(groups)
        return {"created": [g["name"] for g in groups], "members_removed": 0}


async def test_mirror_now_mirrors_empties_once_and_guards(session_factory, monkeypatch):
    pc = FakePermissionClient()
    groups = [{"external_id": "G1", "name": "Bauamt", "members": ["anna"]}]
    monkeypatch.setattr(directory, "directory_groups", lambda admin, config: (1, groups))
    async with session_factory() as session:
        config = await directory.get_config(session)
        # Never mirrored: nothing to send (keeps test runs off permission-service).
        assert await directory.mirror_now(session, None, pc, config) is None
        assert pc.sent == []

        config.enabled, config.component_id = True, "comp"
        config.groups_enabled, config.groups_mirror = True, True
        await directory.mirror_now(session, None, pc, config)
        assert pc.sent == [groups]
        assert config.last_mirror["active"] is True and config.last_mirror["members"] == 1

        # Keycloak suddenly shows no directory group at all: a fault.
        monkeypatch.setattr(directory, "directory_groups", lambda admin, config: (0, []))
        assert await directory.mirror_now(session, None, pc, config) is None
        assert "ausgesetzt" in config.last_error and len(pc.sent) == 1

        # Switched off: emptied once, then nothing more.
        config.groups_mirror = False
        await directory.mirror_now(session, None, pc, config)
        assert pc.sent[-1] == [] and config.last_mirror["active"] is False
        assert await directory.mirror_now(session, None, pc, config) is None
        assert len(pc.sent) == 2
        await session.commit()


def test_saving_with_the_mirror_on_mirrors_and_sync_mirrors_again(
    client, domain_admin_auth_headers, directory_settings, fake_keycloak, monkeypatch
):
    _patch_logout(client, monkeypatch, fake_keycloak)
    pc = FakePermissionClient()
    monkeypatch.setattr(
        client.app.state.permission_client, "mirror_directory_groups", pc.mirror_directory_groups
    )
    groups = [{"external_id": "G1", "name": "Bauamt", "members": ["anna"]}]
    monkeypatch.setattr(directory, "directory_groups", lambda admin, config: (1, groups))

    body = {**FORM, "groups_mirror": True, "groups_allow": ["Bauamt"]}
    saved = client.put("/directory-config", json=body, headers=domain_admin_auth_headers)
    assert saved.status_code == 200, saved.text
    assert saved.json()["config"]["groups_allow"] == ["Bauamt"]
    assert pc.sent == [groups]

    synced = client.post("/directory-config/sync", headers=domain_admin_auth_headers).json()
    assert synced["mirror"]["created"] == ["Bauamt"] and len(pc.sent) == 2
    status = client.get("/directory-config/status", headers=domain_admin_auth_headers).json()
    assert status["last_mirror"]["groups"] == 1

    off = client.put(
        "/directory-config",
        json={**body, "groups_mirror": False},
        headers=domain_admin_auth_headers,
    )
    assert off.status_code == 200
    assert pc.sent[-1] == []


# --- Kerberos through the directory (P105-S11) --------------------------------

KERBEROS = {
    "kerberos_enabled": True,
    "kerberos_realm": "OGDOC.TEST",
    "kerberos_server_principal": "HTTP/localhost@OGDOC.TEST",
    "kerberos_keytab": "/opt/keycloak/kerberos/keycloak.keytab",
}


def test_kerberos_goes_through_the_ldap_provider():
    off = directory.component_config(_config(), "pw")
    assert off["allowKerberosAuthentication"] == ["false"]
    on = directory.component_config(_config(**KERBEROS), "pw")
    assert on["allowKerberosAuthentication"] == ["true"]
    assert on["kerberosRealm"] == ["OGDOC.TEST"]
    assert on["serverPrincipal"] == ["HTTP/localhost@OGDOC.TEST"]
    assert on["keyTab"] == ["/opt/keycloak/kerberos/keycloak.keytab"]
    assert on["krbPrincipalAttribute"] == ["userPrincipalName"]
    # Passwords stay an LDAP bind.
    assert on["useKerberosForPasswordAuthentication"] == ["false"]


def test_kerberos_needs_realm_principal_and_keytab():
    with pytest.raises(directory.DirectoryError, match="Kerberos-Realm.*Dienst-Principal.*Keytab"):
        directory.require_complete(_config(kerberos_enabled=True))
    directory.require_complete(_config(**KERBEROS))


def test_the_browser_flow_offers_spnego_while_the_directory_does_kerberos():
    admin = FakeAdmin()
    config = _config(**KERBEROS)
    directory.apply(admin, "dms", config, "pw")
    assert admin.browser_flow == "dms-browser-kerberos"
    assert admin.flows["dms-browser-kerberos"][0]["requirement"] == "ALTERNATIVE"

    config.kerberos_enabled = False
    directory.apply(admin, "dms", config, "pw", standalone_kerberos=True)
    # ADR 0062's standalone federation still needs it.
    assert admin.browser_flow == "dms-browser-kerberos"
    directory.apply(admin, "dms", config, "pw")
    assert admin.browser_flow == "browser"


def test_saving_kerberos_settings_stores_them(
    client, domain_admin_auth_headers, directory_settings, fake_keycloak
):
    response = client.put(
        "/directory-config", json={**FORM, **KERBEROS}, headers=domain_admin_auth_headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["config"]["kerberos_server_principal"] == "HTTP/localhost@OGDOC.TEST"
    missing = client.put(
        "/directory-config",
        json={**FORM, "kerberos_enabled": True, "kerberos_keytab": None},
        headers=domain_admin_auth_headers,
    )
    assert missing.status_code == 422 and "Keytab" in missing.json()["detail"]
