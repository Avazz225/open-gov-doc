"""Fachverfahren-Anbindungen (P105-S28, ADR 0287 Decision 1): machine clients
as Keycloak confidential clients with a service account, against the real
Keycloak of the test stack. Every test deletes what it creates."""

import os
import uuid

import jwt
import pytest
from auth_service import integration_clients
from auth_service.settings import Settings

settings = Settings()
PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")

CERT = """-----BEGIN CERTIFICATE-----
MIIBszCCAVmgAwIBAgIUQ2V0IGZvciB0ZXN0cyBvbmx5MAoGCCqGSM49BAMCMBQx
EjAQBgNVBAMMCWZ2LXRlc3RlcjAeFw0yNjAxMDEwMDAwMDBaFw0zNjAxMDEwMDAw
MDBaMBQxEjAQBgNVBAMMCWZ2LXRlc3RlcjBZMBMGByqGSM49AgEGCCqGSM49AwEH
A0IABFrKzK0z0QbUeGx8D6mqUVqVQX7q4JQmB0w2b5mS9vZ5ZcWbX5sF9u3uY8a7
kS6r0xg8h4mKk1vB0G3u2b7nT8ajUzBRMB0GA1UdDgQWBBQx8Y7x5w6mR3s6P0hK
-----END CERTIFICATE-----"""


@pytest.fixture
def created(client, domain_admin_auth_headers):
    """Creates clients on demand and deletes them afterwards."""
    made: list[str] = []

    def _create(**payload):
        body = {"name": f"Probe {uuid.uuid4().hex[:6]}", **payload}
        response = client.post("/integration-clients", json=body, headers=domain_admin_auth_headers)
        if response.status_code == 201:
            made.append(response.json()["client"]["client_id"])
        return response

    yield _create
    for client_id in made:
        client.delete(f"/integration-clients/{client_id}", headers=domain_admin_auth_headers)


def _claims(token: str) -> dict:
    return jwt.decode(token, options={"verify_signature": False})


def test_slug_and_certificate_parsing():
    assert integration_clients.slug("Bauamt-Software Größe 2") == "bauamt-software-groesse-2"
    assert integration_clients.is_integration_client_id("fv-x")
    assert not integration_clients.is_integration_client_id("dms-api")
    assert (
        integration_clients.certificate_body(
            "-----BEGIN CERTIFICATE-----\nQUJD\n-----END CERTIFICATE-----"
        )
        == "QUJD"
    )
    with pytest.raises(integration_clients.IntegrationClientError):
        integration_clients.certificate_body("kein zertifikat!")


def test_requires_user_management(client):
    assert client.get("/integration-clients").status_code == 401


def test_create_sign_in_with_client_credentials_and_list(
    client, domain_admin_auth_headers, created
):
    response = created(description="Bauaufsicht", rate_limit=300)
    assert response.status_code == 201
    body = response.json()
    info, secret = body["client"], body["client_secret"]
    assert info["client_id"].startswith("fv-probe-")
    assert info["auth_method"] == "client_secret" and info["enabled"] is True
    assert info["rate_limit"] == 300 and info["principal_id"]
    assert secret
    assert body["token_endpoint"].endswith("/protocol/openid-connect/token")

    # HTTP Basic connectors send client id and secret to /login.
    login = client.post("/login", json={"username": info["client_id"], "password": secret})
    assert login.status_code == 200, login.text
    tokens = login.json()
    assert tokens["refresh_token"] == ""
    claims = _claims(tokens["access_token"])
    assert claims["sub"] == info["principal_id"]
    assert settings.keycloak_client_id in (
        claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
    )
    assert claims["dms_integration_client"] == info["client_id"]
    assert claims["dms_rate_limit"] == 300
    assert claims["azp"] == info["client_id"]

    # The service account isn't in "everyone": no default-open rights.
    import httpx

    root = httpx.get(
        f"{PERMISSION_SERVICE_URL}/effective-permissions/{info['principal_id']}/root"
    ).json()
    assert root["permissions"] == []

    listed = client.get("/integration-clients", headers=domain_admin_auth_headers).json()
    mine = next(c for c in listed if c["client_id"] == info["client_id"])
    assert mine["description"] == "Bauaufsicht"
    # Keycloak stored the client-credentials sign-in as the last use.
    assert mine["last_used_at"] is not None
    # OG Doc's own client is never listed.
    assert all(c["client_id"].startswith("fv-") for c in listed)

    # P105-S33: client id -> service account, for config-service only.
    mapping = client.get(
        "/integration-clients/principals", headers={"X-DMS-Principal": "config-service"}
    ).json()
    assert {"client_id": info["client_id"], "principal_id": info["principal_id"]} in mapping
    assert (
        client.get(
            "/integration-clients/principals", headers={"X-DMS-Principal": "nobody"}
        ).status_code
        == 403
    )


def test_wrong_secret_rotation_and_disabling(client, domain_admin_auth_headers, created):
    info, secret = (lambda b: (b["client"], b["client_secret"]))(created().json())
    cid = info["client_id"]
    assert client.post("/login", json={"username": cid, "password": "falsch"}).status_code == 401

    rotated = client.post(f"/integration-clients/{cid}/secret", headers=domain_admin_auth_headers)
    assert rotated.status_code == 200
    new_secret = rotated.json()["client_secret"]
    assert new_secret != secret
    assert client.post("/login", json={"username": cid, "password": secret}).status_code == 401
    assert client.post("/login", json={"username": cid, "password": new_secret}).status_code == 200

    disabled = client.patch(
        f"/integration-clients/{cid}", json={"enabled": False}, headers=domain_admin_auth_headers
    )
    assert disabled.status_code == 200 and disabled.json()["enabled"] is False
    assert client.post("/login", json={"username": cid, "password": new_secret}).status_code == 401

    client.patch(
        f"/integration-clients/{cid}",
        json={"enabled": True, "rate_limit": 50},
        headers=domain_admin_auth_headers,
    )
    token = client.post("/login", json={"username": cid, "password": new_secret}).json()
    assert _claims(token["access_token"])["dms_rate_limit"] == 50


def test_duplicate_invalid_certificate_and_unknown(client, domain_admin_auth_headers, created):
    first = created(client_id="fv-probe-doppelt-" + uuid.uuid4().hex[:4]).json()["client"]
    again = created(client_id=first["client_id"])
    assert again.status_code == 409
    assert created(certificate="kein zertifikat!").status_code == 422
    assert (
        client.get(
            "/integration-clients/fv-gibt-es-nicht", headers=domain_admin_auth_headers
        ).status_code
        == 404
    )
    # OG Doc's own client can't be reached through this API.
    assert (
        client.delete(
            f"/integration-clients/{settings.keycloak_client_id}", headers=domain_admin_auth_headers
        ).status_code
        == 404
    )


def test_certificate_client_has_no_secret(client, domain_admin_auth_headers, created):
    body = created(certificate=CERT).json()
    assert body["client_secret"] is None
    assert body["client"]["auth_method"] == "private_key_jwt"
    cid = body["client"]["client_id"]
    rotate = client.post(f"/integration-clients/{cid}/secret", headers=domain_admin_auth_headers)
    assert rotate.status_code == 409


def test_delete_revokes_role_assignments(client, domain_admin_auth_headers, created, monkeypatch):
    from auth_service.main import app

    revoked = []

    async def _revoke(principal_id):
        revoked.append(principal_id)

    monkeypatch.setattr(app.state.permission_client, "revoke_all_role_assignments", _revoke)
    info = created().json()["client"]
    response = client.delete(
        f"/integration-clients/{info['client_id']}", headers=domain_admin_auth_headers
    )
    assert response.status_code == 204
    assert revoked == [info["principal_id"]]
    assert (
        client.get(
            f"/integration-clients/{info['client_id']}", headers=domain_admin_auth_headers
        ).status_code
        == 404
    )
