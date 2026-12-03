"""The webhook API (P105-S33): who may manage which subscription, validation,
secret once and rotation, the test delivery, the log and redelivery, the
config export. The admin and machine-principal checks are faked (they call
permission-service); everything else runs for real against the test
database and a loopback receiver."""

import pytest
from fastapi.testclient import TestClient
from integration_service import main, signing
from integration_service.main import app

ADMIN = "admin-1"
MACHINES = {"fv-1", "fv-2"}


@pytest.fixture
def client(monkeypatch):
    async def is_admin(principal):
        return principal == ADMIN

    async def is_machine(principal):
        return principal in MACHINES

    monkeypatch.setattr(main, "_is_admin", is_admin)
    monkeypatch.setattr(main, "_is_machine_principal", is_machine)
    with TestClient(app) as c:
        yield c


def _as(principal):
    return {"X-DMS-Principal": principal}


def _create(client, principal="fv-1", **fields):
    body = {
        "url": fields.pop("url", "http://127.0.0.1:9/hook"),
        "event_types": ["document.created"],
    }
    body.update(fields)
    return client.post("/webhooks/subscriptions", json=body, headers=_as(principal))


def test_event_types_catalog(client):
    names = [e["name"] for e in client.get("/webhooks/event-types").json()]
    assert "document.created" in names and "case.document_added" in names


def test_ownership_and_admin(client):
    created = _create(client)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["secret"].startswith("whsec_") and body["owner_principal"] == "fv-1"
    sub_id = body["id"]

    # The secret isn't shown again.
    shown = client.get(f"/webhooks/subscriptions/{sub_id}", headers=_as("fv-1")).json()
    assert "secret" not in shown
    # Another client neither sees nor touches it.
    assert client.get("/webhooks/subscriptions", headers=_as("fv-2")).json() == []
    assert client.get(f"/webhooks/subscriptions/{sub_id}", headers=_as("fv-2")).status_code == 404
    assert (
        client.delete(f"/webhooks/subscriptions/{sub_id}", headers=_as("fv-2")).status_code == 404
    )
    # An admin sees all and creates for a client.
    for_client = _create(client, ADMIN, owner_principal="fv-2")
    assert for_client.status_code == 201 and for_client.json()["created_by"] == ADMIN
    assert len(client.get("/webhooks/subscriptions", headers=_as(ADMIN)).json()) == 2
    assert (
        len(
            client.get(
                "/webhooks/subscriptions", params={"owner_principal": "fv-2"}, headers=_as(ADMIN)
            ).json()
        )
        == 1
    )
    # A client can't create for another; a person can't own one.
    assert _create(client, "fv-1", owner_principal="fv-2").status_code == 403
    assert _create(client, "person-1").status_code == 422
    assert _create(client, ADMIN, owner_principal="person-1").status_code == 422
    assert client.get("/webhooks/subscriptions").status_code == 401


def test_validation(client):
    assert _create(client, event_types=["document.gibtsnicht"]).status_code == 422
    assert _create(client, event_types=[]).status_code == 422
    metadata = _create(client, url="http://169.254.169.254/latest/meta-data")
    assert metadata.status_code == 422 and "gesperrt" in metadata.json()["detail"]
    assert _create(client, url="ftp://127.0.0.1/x").status_code == 422


def test_update_pause_resume_and_delete(client):
    sub_id = _create(client).json()["id"]
    paused = client.patch(
        f"/webhooks/subscriptions/{sub_id}",
        json={"active": False, "event_types": ["folder.created", "folder.created"]},
        headers=_as("fv-1"),
    )
    assert paused.status_code == 200
    assert paused.json()["active"] is False and paused.json()["event_types"] == ["folder.created"]
    resumed = client.patch(
        f"/webhooks/subscriptions/{sub_id}", json={"active": True}, headers=_as("fv-1")
    ).json()
    assert resumed["active"] is True and resumed["paused_reason"] is None
    assert (
        client.delete(f"/webhooks/subscriptions/{sub_id}", headers=_as("fv-1")).status_code == 204
    )
    assert client.get(f"/webhooks/subscriptions/{sub_id}", headers=_as("fv-1")).status_code == 404


def test_test_delivery_rotation_log_and_redelivery(client, receiver):
    created = _create(client, url=receiver.url).json()
    sub_id, first_secret = created["id"], created["secret"]

    tested = client.post(f"/webhooks/subscriptions/{sub_id}/test", headers=_as("fv-1"))
    assert tested.status_code == 200, tested.text
    detail = tested.json()
    assert detail["status"] == "succeeded" and detail["event_type"] == "webhook.test"
    assert detail["attempts_log"][0]["status_code"] == 200
    request = receiver.requests[-1]
    now = int(request["headers"]["webhook-timestamp"])
    assert signing.verify(first_secret, request["headers"], request["body"], now=now)

    rotated = client.post(f"/webhooks/subscriptions/{sub_id}/secret", headers=_as("fv-1")).json()
    assert rotated["secret"] != first_secret and rotated["previous_secret_valid_until"]
    client.post(f"/webhooks/subscriptions/{sub_id}/test", headers=_as("fv-1"))
    request = receiver.requests[-1]
    now = int(request["headers"]["webhook-timestamp"])
    # Both secrets verify during the transition.
    assert signing.verify(rotated["secret"], request["headers"], request["body"], now=now)
    assert signing.verify(first_secret, request["headers"], request["body"], now=now)

    receiver.statuses = [503]
    failed = client.post(f"/webhooks/subscriptions/{sub_id}/test", headers=_as("fv-1")).json()
    assert failed["status"] == "failed" and failed["last_status_code"] == 503

    log = client.get(f"/webhooks/subscriptions/{sub_id}/deliveries", headers=_as("fv-1")).json()
    assert log["total"] == 3 and log["items"][0]["status"] == "failed"
    only_failed = client.get(
        f"/webhooks/subscriptions/{sub_id}/deliveries",
        params={"status": "failed"},
        headers=_as("fv-1"),
    ).json()
    assert only_failed["total"] == 1
    assert (
        client.get(f"/webhooks/deliveries/{failed['id']}", headers=_as("fv-2")).status_code == 404
    )
    # Test deliveries aren't redelivered; the subscription stays active.
    assert (
        client.post(
            f"/webhooks/deliveries/{failed['id']}/redeliver", headers=_as("fv-1")
        ).status_code
        == 409
    )
    sub = client.get(f"/webhooks/subscriptions/{sub_id}", headers=_as("fv-1")).json()
    assert sub["active"] is True and sub["consecutive_failures"] == 0
    assert sub["last_delivery_status"] == "failed"


async def test_redeliver_restarts_the_schedule(client, session_factory):
    from integration_service import matching, repository
    from integration_service.models import WebhookDelivery

    sub_id = _create(client).json()["id"]
    async with session_factory() as session:
        row = WebhookDelivery(
            subscription_id=sub_id,
            event_id="e-1",
            event_type="document.created",
            body=matching.body_for("document.created", repository.utcnow(), {}),
            status="failed",
            attempts=8,
            created_at=repository.utcnow(),
            finished_at=repository.utcnow(),
        )
        session.add(row)
        await session.commit()
        delivery_id = row.id
    again = client.post(f"/webhooks/deliveries/{delivery_id}/redeliver", headers=_as("fv-1"))
    assert again.status_code == 200
    assert again.json()["status"] == "pending" and again.json()["next_attempt_at"]
    async with session_factory() as session:
        stored = await session.get(WebhookDelivery, delivery_id)
        assert stored.schedule_offset == 8


def test_export_and_import(client):
    _create(client, description="Bauamt", scope_folder_id="akte-1")
    exported = client.get("/webhooks/subscriptions/export", headers=_as(ADMIN))
    assert exported.status_code == 200
    entries = exported.json()
    assert entries[0]["description"] == "Bauamt" and "secret" not in entries[0]
    assert client.get("/webhooks/subscriptions/export", headers=_as("fv-1")).status_code == 403

    entries[0]["description"] = "Bauamt neu"
    entries.append({**entries[0], "url": "http://127.0.0.1:9/zweiter", "owner_principal": "fv-2"})
    entries.append({**entries[0], "url": "http://169.254.169.254/x"})
    entries.append({**entries[0], "url": "http://127.0.0.1:9/dritter", "owner_principal": "anna"})
    result = client.post("/webhooks/subscriptions/import", json=entries, headers=_as(ADMIN)).json()
    assert (result["created"], result["updated"]) == (1, 1)
    assert len(result["errors"]) == 2 and "169.254.169.254" in result["errors"][0]
    subs = client.get("/webhooks/subscriptions", headers=_as(ADMIN)).json()
    assert sorted(s["description"] for s in subs) == ["Bauamt neu", "Bauamt neu"]
