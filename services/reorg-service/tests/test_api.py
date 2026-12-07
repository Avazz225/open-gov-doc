"""reorg-service's API (P105-S61): `admin.reorganisation`, the states a run
moves through, four-eyes on start, items and report."""

import os

import pytest
from dms_db_base import build_engine, make_session_factory
from fastapi.testclient import TestClient
from reorg_service.main import app

ADMIN = {"X-DMS-Principal": "u-admin"}
MAPPING = [{"source_folder_id": "A", "target_parent_id": "T", "value": "Amt 2"}]


class Permissions:
    async def has_permission(self, principal, permission):
        return principal == "u-admin" and permission == "admin.reorganisation"

    async def is_maintenance_active(self):
        return False

    async def close(self):
        pass


class Approvals:
    def __init__(self, needed):
        self.needed, self.requested = needed, []

    async def requires_approval(self, action_type):
        assert action_type == "reorg.run.start"
        return self.needed

    async def request_approval(self, *, action_type, payload, actor):
        self.requested.append((action_type, payload, actor))
        return {"id": "req-7"}

    async def close(self):
        pass


@pytest.fixture
def client():
    with TestClient(app) as c:
        original = (app.state.permission_client, app.state.upstream)
        app.state.permission_client = Permissions()
        app.state.upstream = Approvals(needed=True)
        yield c
        app.state.permission_client, app.state.upstream = original


def _planned(client) -> str:
    run = client.post("/runs", json={"name": "Neuordnung 2027", "mapping": MAPPING}, headers=ADMIN)
    assert run.status_code == 201
    # The dry run itself is the job's (tests/test_jobs.py); here it's marked done.
    import asyncio

    from reorg_service.models import ReorgRun

    async def mark():
        # Its own engine: the app's pool belongs to the TestClient's loop.
        engine = build_engine(os.environ["DMS_POSTGRES_DSN"])
        async with make_session_factory(engine)() as session:
            row = await session.get(ReorgRun, run.json()["id"])
            row.state = "planned"
            row.counts = {"total": 3, "planned": 3, "done": 0, "failed": 0, "skipped": 0}
            await session.commit()
        await engine.dispose()

    asyncio.run(mark())
    return run.json()["id"]


def test_access_and_validation(client):
    assert client.get("/runs").status_code == 401
    assert client.get("/runs", headers={"X-DMS-Principal": "u-other"}).status_code == 403
    assert client.post("/runs", json={"name": "x", "mapping": []}, headers=ADMIN).status_code == 422


def test_a_run_from_draft_to_awaiting_approval(client):
    created = client.post(
        "/runs", json={"name": "Neuordnung", "mapping": MAPPING}, headers=ADMIN
    ).json()
    assert created["state"] == "draft" and created["attribute"] == "Federführung"
    assert created["renumber_on_conflict"] is True
    run_id = created["id"]
    assert client.post(f"/runs/{run_id}/start", headers=ADMIN).status_code == 409  # not planned
    edited = client.put(
        f"/runs/{run_id}",
        json={"name": "Neuordnung", "renumber_on_conflict": False,
              "mapping": [*MAPPING, {"source_folder_id": "B", "value": "Amt 3"}]},
        headers=ADMIN,
    ).json()  # fmt: skip
    assert len(edited["mapping"]) == 2 and edited["renumber_on_conflict"] is False
    planning = client.post(f"/runs/{run_id}/plan", headers=ADMIN)
    assert planning.status_code == 202 and planning.json()["state"] == "planning"
    assert client.delete(f"/runs/{run_id}", headers=ADMIN).status_code == 409  # busy

    run_id = _planned(client)
    started = client.post(f"/runs/{run_id}/start", headers=ADMIN).json()
    assert started["state"] == "awaiting_approval" and started["approval_request_id"] == "req-7"
    action, payload, actor = app.state.upstream.requested[0]
    assert payload["run_id"] == run_id and actor == "u-admin"
    assert client.delete(f"/runs/{run_id}", headers=ADMIN).status_code == 409


def test_without_four_eyes_the_run_is_queued_and_can_pause(client):
    app.state.upstream = Approvals(needed=False)
    run_id = _planned(client)
    started = client.post(f"/runs/{run_id}/start", headers=ADMIN).json()
    assert started["state"] == "queued" and started["progress_percent"] == 0.0
    paused = client.post(f"/runs/{run_id}/pause", headers=ADMIN).json()
    assert paused["state"] == "paused"
    page = client.get(f"/runs/{run_id}/items?kind=folder", headers=ADMIN).json()
    assert page == {"total": 0, "items": []}
    report = client.get(f"/runs/{run_id}/report", headers=ADMIN).json()
    assert set(report["by_kind"]) == {"folder", "document", "case"}
    assert client.delete(f"/runs/{run_id}", headers=ADMIN).status_code == 204
    assert client.get(f"/runs/{run_id}", headers=ADMIN).status_code == 404


def test_a_rights_check_that_times_out_is_503(client):
    """P106-S1 (ADR 0290), found in the kind rehearsal: while the database
    failed over, the rights check timed out and the client got a 500."""
    import httpx

    class Slow(Permissions):
        async def has_permission(self, principal, permission):
            raise httpx.ReadTimeout("slow", request=httpx.Request("GET", "http://p/check"))

    app.state.permission_client = Slow()
    response = client.get("/runs", headers=ADMIN)
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "5"
