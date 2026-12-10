import os

import httpx
import pytest
from audit_service.main import app
from fastapi.testclient import TestClient

PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")

AUDIT_TEST_PRINCIPAL_ID = "audit-service-tests"


@pytest.fixture(scope="session", autouse=True)
async def _grant_audit_role():
    """P101-S3a: `audit.read` left "everyone"; the test principal gets the
    new `domain-admin-audit` role instead."""
    async with httpx.AsyncClient(base_url=PERMISSION_SERVICE_URL) as pc:
        roles = (await pc.get("/roles")).json()
        role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-audit")
        existing = (
            await pc.get("/role-assignments", params={"principal_id": AUDIT_TEST_PRINCIPAL_ID})
        ).json()
        if any(a["role_id"] == role_id for a in existing):
            return
        response = await pc.post(
            "/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": AUDIT_TEST_PRINCIPAL_ID,
                "role_id": role_id,
                "resource_id": "root",
            },
        )
        response.raise_for_status()


@pytest.fixture
def client():
    """First HTTP-API-level test file for this service - `GET /events`/
    `.../verify` previously had NO permission check at all (Post-Roadmap
    Phase 38 Session 2, see docs/services/audit-service.md "Open Points").
    `permission_client` stays UNMOCKED (a real call against the running
    permission-service, same "no mocking of sibling services" philosophy as
    reporting-service/archival-service) - the `TestClient` therefore
    carries a `X-DMS-Principal` header by default (the "everyone" group
    grants `audit.read` to every authenticated principal, no role setup
    needed for the positive case). Individual tests can override the header
    via `headers={"X-DMS-Principal": ""}` to exercise the negative case.
    Since P101-S3a the principal holds `domain-admin-audit` (see above)."""
    with TestClient(app, headers={"X-DMS-Principal": AUDIT_TEST_PRINCIPAL_ID}) as c:
        yield c


def test_list_events_without_principal_header_is_401(client):
    response = client.get("/events", headers={"X-DMS-Principal": ""})
    assert response.status_code == 401


def test_audit_read_is_no_longer_for_everyone(client):
    """P101-S3a (ADR 0274): any logged-in user could read the whole trail."""
    for path in ("/events", "/events/verify", "/archive"):
        response = client.get(path, headers={"X-DMS-Principal": "audit-test-nobody"})
        assert response.status_code == 403, path


def test_the_audit_role_reads(client):
    assert client.get("/events").status_code == 200
    verify = client.get("/events/verify")
    assert verify.status_code == 200 and verify.json()["ok"] is True


def test_trusted_readers_read_as_themselves(client):
    """Forensic trace, query console and export history filter rows
    themselves and call as their service."""
    for reader in ("reporting-service", "query-service", "document-service"):
        response = client.get("/events", headers={"X-DMS-Principal": reader})
        assert response.status_code == 200, reader
    # Reading only: running the archive needs `audit.archive`.
    response = client.post("/archive/run", headers={"X-DMS-Principal": "reporting-service"})
    assert response.status_code == 403


def test_verify_chain_without_principal_header_is_401(client):
    response = client.get("/events/verify", headers={"X-DMS-Principal": ""})
    assert response.status_code == 401


def test_archive_status_and_a_full_verification_run(client):
    status = client.get("/archive")
    assert status.status_code == 200, status.text
    body = status.json()
    assert body["live_months"] == 6 and body["segments"] == []
    run = client.post("/verify-runs", json={"scope": "all"})
    assert run.status_code == 202
    import time

    for _ in range(100):
        current = client.get(f"/verify-runs/{run.json()['id']}").json()
        if current["status"] != "running":
            break
        time.sleep(0.05)
    assert current["status"] == "done" and current["result"]["ok"] is True
    live = client.post("/verify-runs", json={"scope": "live"})
    assert live.status_code == 202 and live.json()["scope"] == "live"
    assert client.post("/verify-runs", json={"scope": "x"}).status_code == 422


def test_retention_is_read_and_changed_within_the_floors(client):
    """P101-S3b (ADR 0274 Decision 1)."""
    current = client.get("/retention").json()
    classes = {c["name"]: c for c in current["classes"]}
    assert classes["standard"]["days"] == 3650 and classes["standard"]["floor_days"] == 2190
    assert classes["permanent"]["days"] is None
    assert "document.exported" in current["pinned_types"]

    too_short = client.put("/retention", json={"periods": {"operational": 30}, "rules": []})
    assert too_short.status_code == 422 and "183" in too_short.json()["detail"]
    downgrade = client.put(
        "/retention",
        json={
            "periods": {},
            "rules": [{"prefix": "document.force_deleted", "class": "operational"}],
        },
    )
    assert downgrade.status_code == 422

    changed = client.put(
        "/retention",
        json={
            "periods": {"operational": 1095},
            "rules": [{"prefix": "document.viewed", "class": "operational"}],
        },
    )
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert {c["name"]: c["days"] for c in body["classes"]}["operational"] == 1095
    assert body["rules"] == [{"prefix": "document.viewed", "class": "operational"}]
    # Audited in the chain itself.
    events = client.get("/events", params={"event_type": "audit.retention.changed"}).json()
    assert events and events[0]["payload"]["periods"] == {"operational": 1095}

    # Reading is allowed to trusted readers; changing needs `audit.retention`.
    denied = client.put(
        "/retention",
        json={"periods": {}, "rules": []},
        headers={"X-DMS-Principal": "query-service"},
    )
    assert denied.status_code == 403


def test_coverage_and_restore_requests(client):
    coverage = client.get("/events/coverage", params={"actor": "alice"}).json()
    assert coverage["archived_months"] == [] and coverage["missing"] == []
    missing = client.post("/archive/restores", json={"month": "2001-01"})
    assert missing.status_code == 404
    assert client.post("/archive/restores", json={"month": "Januar"}).status_code == 422
    assert client.get("/archive/restores").json() == []


def test_retention_alone_reads_the_retention_but_not_the_trail(client):
    """P107-S2 (ADR 0291): config-service holds `domain-admin-audit-retention`
    (`audit.retention` only) to export and import the retention."""
    as_config = {"X-DMS-Principal": "config-service"}
    assert client.get("/retention", headers=as_config).status_code == 200
    assert client.get("/events", headers=as_config).status_code == 403
