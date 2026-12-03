"""Event matching and delivery (P105-S33): scope, read check, idempotency;
signed sending, retries, failure, pausing, the SSRF guard. Against the test
database and a loopback receiver; the services behind are faked."""

import json
from datetime import UTC, datetime, timedelta

import httpx
from dms_eventbus_client import Event
from integration_service import delivery, matching, repository, signing
from integration_service.lookup import ObjectInfo
from integration_service.models import WebhookDelivery, WebhookSubscription
from sqlalchemy import select

KEY = "u7Qz0m8dJ0X8pG8m2Y0rO1d5mJ6l2a0vX7c3QhK9b2E="
LOOPBACK = ["127.0.0.0/8"]


class FakeLookup:
    def __init__(self, info=None, readers=(), subtree=None):
        self.info = info
        self.readers = set(readers)
        # scope folder -> folders below it
        self.subtree = subtree or {}
        self.read_checks = 0

    async def object_info(self, object_type, object_id):
        return self.info

    async def can_read(self, principal, object_type, object_id):
        self.read_checks += 1
        return principal in self.readers

    async def in_subtree(self, folder_id, scope_folder_id):
        return folder_id == scope_folder_id or folder_id in self.subtree.get(scope_folder_id, ())


async def _subscription(factory, url="http://127.0.0.1:9/hook", **fields):
    async with factory() as session:
        sub, secret = await repository.create_subscription(
            session,
            key=KEY,
            created_by="admin",
            owner_principal=fields.pop("owner_principal", "fv-1"),
            url=url,
            event_types=fields.pop("event_types", ["document.created"]),
            **fields,
        )
        await session.commit()
        return sub, secret


async def _all(factory, model=WebhookDelivery):
    async with factory() as session:
        return list((await session.execute(select(model))).scalars().all())


def _event(event_type="document.created", subject="doc-1", payload=None):
    return Event(
        event_type=event_type,
        service_name="document-service",
        subject=subject,
        payload=payload or {},
    )


async def _active(factory):
    async with factory() as session:
        return await repository.active_subscriptions(session)


async def test_matching_filters_by_type_scope_and_rights(session_factory):
    wanted, _ = await _subscription(session_factory, owner_principal="fv-1")
    await _subscription(session_factory, owner_principal="fv-2")  # may not read
    await _subscription(session_factory, owner_principal="fv-3", event_types=["folder.created"])
    scoped_in, _ = await _subscription(
        session_factory, owner_principal="fv-1", scope_folder_id="akte", scope_object_type_id=7
    )
    await _subscription(session_factory, owner_principal="fv-1", scope_folder_id="anderswo")
    await _subscription(session_factory, owner_principal="fv-1", scope_case_id="case-9")
    lookup = FakeLookup(
        info=ObjectInfo(folder_id="unterakte", object_type_id=7, version=1),
        readers={"fv-1", "fv-3"},
        subtree={"akte": {"unterakte"}},
    )

    async def subscriptions():
        return await _active(session_factory)

    event = _event()
    created = await matching.handle_event(
        event, session_factory=session_factory, subscriptions=subscriptions, lookup=lookup
    )
    assert created == 2
    rows = await _all(session_factory)
    assert {r.subscription_id for r in rows} == {wanted.id, scoped_in.id}
    body = json.loads(rows[0].body)
    assert body["type"] == "document.created"
    assert body["data"] == {
        "event_id": event.event_id,
        "object_type": "document",
        "object_id": "doc-1",
        "folder_id": "unterakte",
        "case_id": None,
        "object_type_id": 7,
        "version": 1,
    }
    # One read check per owner, not per subscription.
    assert lookup.read_checks == 2

    # The same NATS message again (redelivery): nothing new.
    await matching.handle_event(
        event, session_factory=session_factory, subscriptions=subscriptions, lookup=lookup
    )
    assert len(await _all(session_factory)) == 2
    # Unmapped event types are ignored.
    assert (
        await matching.handle_event(
            _event("document.viewed"),
            session_factory=session_factory,
            subscriptions=subscriptions,
            lookup=lookup,
        )
        == 0
    )


async def test_case_events_and_unknown_objects(session_factory):
    case_sub, _ = await _subscription(
        session_factory, event_types=["case.document_added"], scope_case_id="case-9"
    )
    await _subscription(session_factory, event_types=["document.created"], scope_folder_id="akte")
    lookup = FakeLookup(info=None, readers={"fv-1"})

    async def subscriptions():
        return await _active(session_factory)

    added = await matching.handle_event(
        _event("case.document.added", "case-9", {"document_id": "doc-5"}),
        session_factory=session_factory,
        subscriptions=subscriptions,
        lookup=lookup,
    )
    assert added == 1
    data = json.loads((await _all(session_factory))[0].body)["data"]
    assert data["case_id"] == "case-9" and data["document_id"] == "doc-5"
    # Without object info a scoped subscription gets nothing.
    assert (
        await matching.handle_event(
            _event(), session_factory=session_factory, subscriptions=subscriptions, lookup=lookup
        )
        == 0
    )
    assert case_sub.id


async def _claim_and_send(factory, http, *, now=None, schedule=(5, 60), pause_after=2):
    now = now or repository.utcnow()
    async with factory() as session:
        claimed = await repository.claim_due(session, now=now, limit=10, lease_seconds=60)
        await session.commit()
    outcomes = []
    for row, sub in claimed:
        result = await delivery.send_once(
            row, sub, http=http, key=KEY, allowed_networks=LOOPBACK, timeout_seconds=5
        )
        async with factory() as session:
            outcomes.append(
                await delivery.record(
                    session,
                    row.id,
                    result,
                    now=now,
                    schedule=list(schedule),
                    pause_after=pause_after,
                )
            )
            await session.commit()
    return outcomes


async def _queue(factory, sub, count=1):
    async with factory() as session:
        for index in range(count):
            session.add(
                WebhookDelivery(
                    subscription_id=sub.id,
                    event_id=f"e-{index}-{datetime.now(UTC).timestamp()}",
                    event_type="document.created",
                    body=matching.body_for(
                        "document.created", datetime.now(UTC), {"object_id": f"d{index}"}
                    ),
                    next_attempt_at=repository.utcnow() - timedelta(seconds=1),
                    created_at=repository.utcnow(),
                )
            )
        await session.commit()


async def test_signed_delivery_succeeds(session_factory, receiver):
    sub, secret = await _subscription(session_factory, url=receiver.url)
    await _queue(session_factory, sub)
    async with httpx.AsyncClient() as http:
        outcomes = await _claim_and_send(session_factory, http)
    assert [o.status for o in outcomes] == ["succeeded"]
    request = receiver.requests[0]
    headers = request["headers"]
    assert headers["webhook-id"].startswith("msg_")
    now = int(headers["webhook-timestamp"])
    assert signing.verify(secret, headers, request["body"], now=now)
    row = (await _all(session_factory))[0]
    assert row.status == "succeeded" and row.attempts == 1 and row.last_status_code == 200


async def test_retries_then_fails_and_pauses(session_factory, receiver):
    receiver.statuses = [500]
    sub, _ = await _subscription(session_factory, url=receiver.url)
    await _queue(session_factory, sub, count=2)
    start = repository.utcnow()
    async with httpx.AsyncClient() as http:
        first = await _claim_and_send(session_factory, http, now=start)
        assert [o.status for o in first] == ["pending", "pending"]
        # Not due before its next attempt.
        assert await _claim_and_send(session_factory, http, now=start + timedelta(seconds=4)) == []
        second = await _claim_and_send(session_factory, http, now=start + timedelta(seconds=6))
        assert [o.status for o in second] == ["pending", "pending"]
        third = await _claim_and_send(session_factory, http, now=start + timedelta(seconds=70))
    # Schedule (5, 60): three attempts, then failed; the second failed delivery
    # in a row pauses the subscription.
    assert sorted(o.status for o in third) == ["failed", "failed"]
    assert [o.paused_reason for o in third].count(None) == 1
    async with session_factory() as session:
        stored = await session.get(WebhookSubscription, sub.id)
        assert stored.active is False and "nacheinander" in stored.paused_reason
        assert stored.consecutive_failures == 2
    assert len(receiver.requests) == 6
    # A paused subscription's deliveries aren't claimed.
    await _queue(session_factory, sub)
    async with httpx.AsyncClient() as http:
        assert await _claim_and_send(session_factory, http) == []


async def test_gone_pauses_at_once_and_guard_refuses(session_factory, receiver):
    receiver.statuses = [410]
    sub, _ = await _subscription(session_factory, url=receiver.url)
    await _queue(session_factory, sub)
    async with httpx.AsyncClient() as http:
        outcomes = await _claim_and_send(session_factory, http)
    assert outcomes[0].status == "failed" and "410" in outcomes[0].paused_reason

    metadata, _ = await _subscription(session_factory, url="http://169.254.169.254/latest")
    await _queue(session_factory, metadata)
    async with httpx.AsyncClient() as http:
        outcomes = await _claim_and_send(session_factory, http)
    assert outcomes[0].status == "pending"
    rows = [r for r in await _all(session_factory) if r.subscription_id == metadata.id]
    assert "gesperrt" in rows[0].last_error and rows[0].last_status_code is None
