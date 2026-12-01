"""Test SAML identity provider (P105-S10, ADR 0284 Decision 4): a second
Keycloak realm `ogdoc-idp` that acts as a SAML 2.0 IdP - the stand-in for
ADFS, which can't run here. Idempotent; test data only.

- users anna.amt (same name as the directory's anna, so first login links
  to her) and sven.saml (unknown to OG Doc, so first login creates him),
  password SEED_PASSWORD;
- groups Bauamt (anna) and Extern (sven), sent as the attribute „groups";
- a SAML client for OG Doc's broker (client id = OG Doc's SP entity id),
  signing its responses, NameID = the username, and attributes email,
  givenName, surname, groups.

Standard library only, so it runs in a plain python image."""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

KC = os.environ.get("KEYCLOAK_URL", "http://keycloak:8080")
ADMIN = os.environ.get("KEYCLOAK_ADMIN", "admin")
ADMIN_PASSWORD = os.environ.get("KEYCLOAK_ADMIN_PASSWORD", "admin_dev_only")
REALM = os.environ.get("IDP_REALM", "ogdoc-idp")
PASSWORD = os.environ.get("SEED_PASSWORD", "Probe-1234!")
# OG Doc's SP entity id and the broker endpoints as the browser sees them.
PUBLIC = os.environ.get("KEYCLOAK_PUBLIC_URL", "http://localhost:8080")
SP_REALM = os.environ.get("SP_REALM", "dms")
SP_ENTITY_ID = os.environ.get("SP_ENTITY_ID", f"{PUBLIC}/realms/{SP_REALM}")


def call(method, path, body=None, token=None, form=False):
    data = None
    headers = {}
    if body is not None:
        if form:
            data = urllib.parse.urlencode(body).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(f"{KC}{path}", data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
            return response.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(errors="replace")


def admin_token():
    for attempt in range(60):
        try:
            status, body = call(
                "POST",
                "/realms/master/protocol/openid-connect/token",
                {
                    "grant_type": "password",
                    "client_id": "admin-cli",
                    "username": ADMIN,
                    "password": ADMIN_PASSWORD,
                },
                form=True,
            )
            if status == 200:
                return body["access_token"]
        except OSError:
            pass
        print(f"waiting for Keycloak ({attempt + 1})")
        time.sleep(5)
    raise SystemExit("Keycloak not reachable")


def main():
    token = admin_token()
    base = f"/admin/realms/{REALM}"
    realm = {"realm": REALM, "enabled": True, "displayName": "Test-IdP (ADFS-Ersatz)"}
    status, _ = call("GET", base, token=token)
    if status != 200:
        status, body = call("POST", "/admin/realms", realm, token=token)
        if status not in (201, 409):
            raise SystemExit(f"realm not created: {status} {body}")
        print("realm", REALM)
    else:
        call("PUT", base, realm, token=token)

    for group in ("Bauamt", "Extern"):
        status, _ = call("POST", f"{base}/groups", {"name": group}, token=token)
        if status == 201:
            print("group", group)
    status, listed = call("GET", f"{base}/groups", token=token)
    if status != 200:
        raise SystemExit(f"groups not readable: {status} {listed}")
    groups = {g["name"]: g["id"] for g in listed}

    users = [
        ("anna.amt", "Anna", "Amt", "anna.amt@ogdoc.test", "Bauamt"),
        ("sven.saml", "Sven", "Saml", "sven.saml@extern.test", "Extern"),
    ]
    for username, first, last, email, group in users:
        status, _ = call(
            "POST",
            f"{base}/users",
            {
                "username": username,
                "firstName": first,
                "lastName": last,
                "email": email,
                "emailVerified": True,
                "enabled": True,
                "credentials": [{"type": "password", "value": PASSWORD, "temporary": False}],
            },
            token=token,
        )
        if status == 201:
            print("user", username)
        found = call("GET", f"{base}/users?exact=true&username={username}", token=token)[1]
        call("PUT", f"{base}/users/{found[0]['id']}/groups/{groups[group]}", token=token)

    query = urllib.parse.quote(SP_ENTITY_ID)
    clients = call("GET", f"{base}/clients?clientId={query}", token=token)[1]
    client = {
        "clientId": SP_ENTITY_ID,
        "name": "OG Doc",
        "protocol": "saml",
        "enabled": True,
        "frontchannelLogout": True,
        "redirectUris": [f"{PUBLIC}/realms/{SP_REALM}/broker/*"],
        "attributes": {
            "saml.server.signature": "true",
            "saml.assertion.signature": "true",
            "saml.client.signature": "false",
            "saml.authnstatement": "true",
            "saml_name_id_format": "username",
            "saml_force_name_id_format": "true",
            "saml.signature.algorithm": "RSA_SHA256",
        },
        "protocolMappers": [
            _property("email", "email"),
            _property("firstName", "givenName"),
            _property("lastName", "surname"),
            {
                "name": "groups",
                "protocol": "saml",
                "protocolMapper": "saml-group-membership-mapper",
                "config": {
                    "attribute.name": "groups",
                    "attribute.nameformat": "Basic",
                    "full.path": "false",
                    "single": "true",
                },
            },
        ],
    }
    if clients:
        call("PUT", f"{base}/clients/{clients[0]['id']}", {**clients[0], **client}, token=token)
    else:
        call("POST", f"{base}/clients", client, token=token)
        print("client", SP_ENTITY_ID)
    print(f"metadata: {PUBLIC}/realms/{REALM}/protocol/saml/descriptor")
    print("seed done")


def _property(attribute, name):
    return {
        "name": name,
        "protocol": "saml",
        "protocolMapper": "saml-user-property-mapper",
        "config": {
            "user.attribute": attribute,
            "attribute.name": name,
            "attribute.nameformat": "Basic",
            "friendly.name": name,
        },
    }


if __name__ == "__main__":
    main()
