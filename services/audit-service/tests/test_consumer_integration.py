import asyncio
import os
import uuid

import pytest
from audit_service.main import app
from dms_eventbus_client import Event, NatsEventBusClient
from fastapi.testclient import TestClient

NATS_URL = os.environ.get("TEST_NATS_URL", "nats://localhost:4222")


@pytest.fixture
def client():
    # RBAC (Post-Roadmap Phase 38 Session 2, see test_api.py) - `GET
    # /events`/`.../verify` now require `X-DMS-Principal` + `audit.read`
    # ("everyone" grants the latter to any authenticated principal).
    # P101-S3a: `audit.read` left "everyone"; read as a trusted reader.
    with TestClient(app, headers={"X-DMS-Principal": "reporting-service"}) as c:
        yield c


async def test_published_registry_event_is_consumed_and_recorded(client):
    """End-to-End: ein auf 'registry.>' publiziertes Event landet unveränderlich
    und kettenkonform im Audit Service - genau der Ablauf aus Konzept 3.4/5.3.
    """
    producer = NatsEventBusClient(NATS_URL, stream="registry")
    await producer.connect()
    try:
        event = Event(
            event_type="registry.instance.registered",
            service_name="registry-service",
            subject=f"doc-{uuid.uuid4().hex[:8]}",
            payload={"service_type": "document-service"},
            actor="alice",
        )
        await producer.publish(event.event_type, event.to_bytes())

        for _ in range(50):
            response = client.get("/events", params={"limit": 1000})
            matches = [e for e in response.json() if e["event_id"] == event.event_id]
            if matches:
                break
            await asyncio.sleep(0.1)
        else:
            pytest.fail("Event wurde nicht innerhalb des Timeouts konsumiert")

        # First-class Actor-Feld (seit P7-S2) - kommt unveraendert durch den
        # echten NATS-Roundtrip an, nicht nur ad-hoc aus payload geraten.
        assert matches[0]["actor"] == "alice"

        verify = client.get("/events/verify")
        assert verify.json()["ok"] is True
    finally:
        await producer.close()
