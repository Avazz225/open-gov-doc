"""Identity brokering between the platform's shared realm and a tenant with a
Keycloak of its own (P105-S50, ADR 0288 Decisions 3 and 5).

The shared realm (`mandanten`) is the hub. For a dedicated tenant D:

- **D's people into the shared realm:** an OIDC identity provider
  `<D>-broker` in the shared realm signs them in through D's Keycloak. A
  brokered account is named `<username>@<D>`, belongs to tenant D
  (`og_tenant`, set once at its first sign-in, so admitting it to another
  tenant later sticks) and keeps its home username (`og_home_username`). D's
  realm has a confidential client `platform-broker` for it.
- **The platform's people into D:** an OIDC identity provider `platform` in
  D's realm signs them in through the shared realm, with a confidential client
  `<D>-broker` there. A brokered account in D is named `<username>@platform`,
  is marked external (`og_external`) and carries its home username, tenants and
  groups (`og_home_username`, `og_home_tenant`, `og_home_groups`, refreshed at
  every sign-in). D's auth-service treats such a person as a guest, never as a
  member.

Back-channel addresses (token, userinfo, keys) are the Keycloaks' internal
ones, the authorization address the public one the browser uses. No issuer is
pinned: a token fetched over the internal address names that address.

The platform side runs in fleet-management (`brokering/apply`), D's side in
D's auth-service (`POST /platform/broker`), each with its own admin rights.
`tenant.remove_tenant` already removes the platform side: the identity
provider carries the tenant prefix, the client the tenant attribute, and the
brokered people the tenant.
"""

from __future__ import annotations

from keycloak import KeycloakAdmin

from dms_tenant_identity import naming

PLATFORM_IDP_ALIAS = "platform"
PLATFORM_BROKER_CLIENT = "platform-broker"
HOME_USERNAME = "og_home_username"
HOME_TENANT = "og_home_tenant"
HOME_GROUPS = "og_home_groups"
EXTERNAL = "og_external"
# On a dedicated tenant's root group in the shared realm.
KEYCLOAK_MODE = "og_keycloak"
BROKER_ALIAS = "og_broker_alias"


def broker_alias(tenant: str) -> str:
    """The identity provider for D in the shared realm and D's client for it
    there (`<D>-broker`)."""
    return f"{tenant}-broker"


def brokered_username(username: str, tenant: str) -> str:
    """A dedicated tenant's person in the shared realm."""
    return f"{username}@{tenant}"


def declare_attribute(
    admin: KeycloakAdmin, name: str, display_name: str, *, multivalued: bool = False
) -> None:
    """Keycloak 25's declarative user profile drops undeclared attributes;
    these are admins' only (and the broker's)."""
    profile = admin.get_realm_users_profile()
    if any(attribute["name"] == name for attribute in profile["attributes"]):
        return
    profile["attributes"].append(
        {
            "name": name,
            "displayName": display_name,
            "multivalued": multivalued,
            "permissions": {"view": ["admin"], "edit": ["admin"]},
        }
    )
    admin.update_realm_users_profile(profile)


def _attribute_mapper(name: str, *, multivalued: bool) -> dict:
    return {
        "name": name,
        "protocol": "openid-connect",
        "protocolMapper": "oidc-usermodel-attribute-mapper",
        "config": {
            "user.attribute": name,
            "claim.name": name,
            "jsonType.label": "String",
            "multivalued": "true" if multivalued else "false",
            "id.token.claim": "true",
            "access.token.claim": "true",
            "userinfo.token.claim": "true",
        },
    }


def _groups_mapper() -> dict:
    return {
        "name": "groups",
        "protocol": "openid-connect",
        "protocolMapper": "oidc-group-membership-mapper",
        "config": {
            "full.path": "true",
            "claim.name": "groups",
            "id.token.claim": "true",
            "access.token.claim": "false",
            "userinfo.token.claim": "true",
        },
    }


def _ensure_confidential_client(
    admin: KeycloakAdmin,
    client_id: str,
    redirect_uri: str,
    *,
    attributes: dict | None = None,
    mappers: list[dict] | None = None,
) -> str:
    """Creates or updates the client and returns a fresh secret."""
    payload = {
        "clientId": client_id,
        "name": client_id,
        "enabled": True,
        "publicClient": False,
        "standardFlowEnabled": True,
        "directAccessGrantsEnabled": False,
        "serviceAccountsEnabled": False,
        "redirectUris": [redirect_uri],
        "attributes": attributes or {},
    }
    client_uuid = admin.get_client_id(client_id)
    if client_uuid is None:
        admin.create_client({**payload, "protocolMappers": mappers or []})
        client_uuid = admin.get_client_id(client_id)
    else:
        current = admin.get_client(client_uuid)
        admin.update_client(client_uuid, {**current, **payload})
        names = {m.get("name") for m in admin.get_mappers_from_client(client_uuid)}
        for mapper in mappers or []:
            if mapper["name"] not in names:
                admin.add_mapper_to_client(client_uuid, payload=mapper)
    return admin.generate_client_secrets(client_uuid)["value"]


def _idp_mapper(alias: str, name: str, mapper_type: str, config: dict) -> dict:
    return {
        "name": name,
        "identityProviderAlias": alias,
        "identityProviderMapper": mapper_type,
        "config": config,
    }


def _ensure_idp(
    admin: KeycloakAdmin,
    alias: str,
    *,
    display_name: str,
    endpoints: dict,
    client_id: str,
    client_secret: str,
    hide_on_login: bool,
    mappers: list[dict],
) -> None:
    payload = {
        "alias": alias,
        "displayName": display_name,
        "providerId": "oidc",
        "enabled": True,
        "trustEmail": True,
        "storeToken": False,
        "firstBrokerLoginFlowAlias": "first broker login",
        "config": {
            "authorizationUrl": endpoints["authorization_url"],
            "tokenUrl": endpoints["token_url"],
            "userInfoUrl": endpoints["userinfo_url"],
            "jwksUrl": endpoints["jwks_url"],
            "logoutUrl": endpoints.get("logout_url", ""),
            "useJwksUrl": "true",
            # The claims come from the ID token (the mappers put them there):
            # a userinfo call over the internal address would carry a token
            # issued for the public one, which Keycloak refuses there.
            "disableUserInfo": "true",
            "validateSignature": "true",
            "clientId": client_id,
            "clientSecret": client_secret,
            "clientAuthMethod": "client_secret_post",
            "defaultScope": "openid profile email",
            "syncMode": "FORCE",
            "pkceEnabled": "false",
            # Keycloak 25 keeps it in the config (a top-level field only later).
            "hideOnLoginPage": "true" if hide_on_login else "false",
        },
    }
    existing = {idp["alias"] for idp in admin.get_idps()}
    if alias in existing:
        admin.update_idp(alias, payload)
    else:
        admin.create_idp(payload)
    present = {m.get("name"): m for m in admin.get_idp_mappers(alias)}
    for mapper in mappers:
        if mapper["name"] in present:
            admin.update_mapper_in_idp(alias, present[mapper["name"]]["id"], {
                **present[mapper["name"]],
                **mapper,
            })  # fmt: skip
        else:
            admin.add_mapper_to_idp(alias, mapper)


def realm_endpoints(public_base: str, internal_base: str, realm: str) -> dict:
    """The OIDC addresses of a realm: authorization (and logout) for the
    browser, the rest for the back channel."""
    pub = f"{public_base.rstrip('/')}/realms/{realm}/protocol/openid-connect"
    internal = f"{internal_base.rstrip('/')}/realms/{realm}/protocol/openid-connect"
    return {
        "authorization_url": f"{pub}/auth",
        "logout_url": f"{pub}/logout",
        "token_url": f"{internal}/token",
        "userinfo_url": f"{internal}/userinfo",
        "jwks_url": f"{internal}/certs",
    }


def broker_endpoint(public_base: str, realm: str, alias: str) -> str:
    """Where a realm's identity provider receives the other side's answer."""
    return f"{public_base.rstrip('/')}/realms/{realm}/broker/{alias}/endpoint"


# --- the platform's side (fleet-management, shared realm) -------------------


def ensure_broker_client(admin: KeycloakAdmin, realm: str, tenant: str, redirect_uri: str) -> str:
    """The shared realm's client for D's `platform` identity provider; its
    tokens name the person's tenants and groups. Returns a fresh secret."""
    admin.change_current_realm(realm)
    return _ensure_confidential_client(
        admin,
        broker_alias(tenant),
        redirect_uri,
        attributes={naming.CLIENT_TENANT_ATTRIBUTE: tenant, "dms.broker": "true"},
        mappers=[_attribute_mapper(naming.TENANT_ATTRIBUTE, multivalued=True), _groups_mapper()],
    )


def apply_broker_idp(
    admin: KeycloakAdmin,
    realm: str,
    tenant: str,
    *,
    display_name: str,
    endpoints: dict,
    client_id: str,
    client_secret: str,
) -> None:
    """The shared realm's identity provider for D's people. Hidden on the
    realm's own login page: a tenant's login page offers it by name."""
    admin.change_current_realm(realm)
    declare_attribute(admin, HOME_USERNAME, "OG Doc Benutzername im Heimatmandanten")
    alias = broker_alias(tenant)
    _ensure_idp(
        admin,
        alias,
        display_name=display_name,
        endpoints=endpoints,
        client_id=client_id,
        client_secret=client_secret,
        hide_on_login=True,
        mappers=[
            _idp_mapper(
                alias,
                "username",
                "oidc-username-idp-mapper",
                {"template": "${CLAIM.preferred_username}@" + tenant, "syncMode": "IMPORT"},
            ),
            # Once, at the first sign-in: admitting the person to another
            # tenant later adds to it, and FORCE would undo that.
            _idp_mapper(
                alias,
                "tenant",
                "hardcoded-attribute-idp-mapper",
                {
                    "attribute": naming.TENANT_ATTRIBUTE,
                    "attribute.value": tenant,
                    "syncMode": "IMPORT",
                },
            ),
            _idp_mapper(
                alias,
                "home-username",
                "oidc-user-attribute-idp-mapper",
                {
                    "claim": "preferred_username",
                    "user.attribute": HOME_USERNAME,
                    "syncMode": "FORCE",
                },
            ),
        ],
    )


# --- D's side (D's auth-service, its own realm) ------------------------------


def apply_platform_idp(
    admin: KeycloakAdmin,
    *,
    display_name: str,
    endpoints: dict,
    client_id: str,
    client_secret: str,
) -> None:
    """D's identity provider for the platform's people, with what the guest
    logic needs on every brokered account."""
    for name, label, multi in (
        (EXTERNAL, "OG Doc Person eines anderen Mandanten", False),
        (HOME_USERNAME, "OG Doc Benutzername im Heimatmandanten", False),
        (HOME_TENANT, "OG Doc Heimatmandanten", True),
        (HOME_GROUPS, "OG Doc Gruppen im Heimatmandanten", True),
    ):
        declare_attribute(admin, name, label, multivalued=multi)
    alias = PLATFORM_IDP_ALIAS

    def attribute(name: str, claim: str) -> dict:
        return _idp_mapper(
            alias,
            name,
            "oidc-user-attribute-idp-mapper",
            {"claim": claim, "user.attribute": name, "syncMode": "FORCE"},
        )

    _ensure_idp(
        admin,
        alias,
        display_name=display_name,
        endpoints=endpoints,
        client_id=client_id,
        client_secret=client_secret,
        hide_on_login=False,
        mappers=[
            _idp_mapper(
                alias,
                "username",
                "oidc-username-idp-mapper",
                {"template": "${CLAIM.preferred_username}@platform", "syncMode": "IMPORT"},
            ),
            _idp_mapper(
                alias,
                "external",
                "hardcoded-attribute-idp-mapper",
                {"attribute": EXTERNAL, "attribute.value": "true", "syncMode": "FORCE"},
            ),
            attribute(HOME_USERNAME, "preferred_username"),
            attribute(HOME_TENANT, naming.TENANT_CLAIM),
            attribute(HOME_GROUPS, "groups"),
        ],
    )


def ensure_platform_broker_client(admin: KeycloakAdmin, redirect_uri: str) -> str:
    """D's client for the shared realm's `<D>-broker` identity provider."""
    return _ensure_confidential_client(admin, PLATFORM_BROKER_CLIENT, redirect_uri)


def ensure_guest_claims(admin: KeycloakAdmin, client_id: str) -> None:
    """The brokered person's marks in the tokens of D's own client, for the
    gateway (which refuses an external person's Keycloak token) and
    auth-service (which issues a guest token instead)."""
    client_uuid = admin.get_client_id(client_id)
    if client_uuid is None:
        return
    names = {m.get("name") for m in admin.get_mappers_from_client(client_uuid)}
    for name, multi in (
        (EXTERNAL, False),
        (HOME_USERNAME, False),
        (HOME_TENANT, True),
        (HOME_GROUPS, True),
    ):
        if name not in names:
            admin.add_mapper_to_client(
                client_uuid, payload=_attribute_mapper(name, multivalued=multi)
            )
