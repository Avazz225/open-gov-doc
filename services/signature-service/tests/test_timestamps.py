"""Timestamps over a hash (P101-S3a, ADR 0274): issued by the internal TSA,
only for audit-service, and verifiable only for the exact digest."""

import hashlib

import pytest
from fastapi.testclient import TestClient
from signature_service.connectors import internal
from signature_service.main import app
from signature_service.timestamps import HashTimestamper

AUDIT = {"X-DMS-Principal": "audit-service"}


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def test_issue_and_verify_over_a_digest(client):
    digest = hashlib.sha256(b"manifest 2026-05").hexdigest()
    issued = client.post("/timestamps", json={"sha256": digest}, headers=AUDIT)
    assert issued.status_code == 201, issued.text
    token = issued.json()["token"]
    ok = client.post("/timestamps/verify", json={"sha256": digest, "token": token}, headers=AUDIT)
    assert ok.json()["valid"] is True and ok.json()["gen_time"] == issued.json()["gen_time"]

    other = hashlib.sha256(b"manifest 2026-06").hexdigest()
    wrong = client.post(
        "/timestamps/verify", json={"sha256": other, "token": token}, headers=AUDIT
    ).json()
    assert wrong["valid"] is False and "anderen Inhalt" in wrong["errors"][0]


def test_only_audit_service_and_only_a_hash(client):
    digest = hashlib.sha256(b"x").hexdigest()
    for principal in ("", "alice", "document-service"):
        response = client.post(
            "/timestamps", json={"sha256": digest}, headers={"X-DMS-Principal": principal}
        )
        assert response.status_code == 403
    assert client.post("/timestamps", json={"sha256": "abc"}, headers=AUDIT).status_code == 422


async def test_a_token_from_another_installation_is_not_trusted():
    digest = hashlib.sha256(b"manifest").digest()
    ca, ca_key = internal.generate_root_ca()
    tsa, tsa_key = internal.issue_tsa_certificate(ca, ca_key)
    token, _ = await HashTimestamper(ca, tsa, tsa_key).issue(digest)
    other_ca, other_key = internal.generate_root_ca()
    other_tsa, other_tsa_key = internal.issue_tsa_certificate(other_ca, other_key)
    check = await HashTimestamper(other_ca, other_tsa, other_tsa_key).verify(token, digest)
    assert not check.valid and "nicht von der internen TSA" in check.errors[0]
    tampered = bytearray(token)
    tampered[-20] ^= 1
    own = HashTimestamper(ca, tsa, tsa_key)
    assert not (await own.verify(bytes(tampered), digest)).valid
    assert not (await own.verify(b"garbage", digest)).valid
