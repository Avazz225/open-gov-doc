"""From domain events to deliveries (P105-S33, ADR 0287 Decision 4).

Consumes document-, folder- and case-service events, maps each to a webhook
event type (`catalog`), and creates one delivery per active subscription
that wants the type, matches its scope and whose owner may read the object.
The delivery worker (`delivery.py`) sends them.

- Read check per owner before anything is recorded: no event outlives a
  permission change, deletions included (a trashed object keeps its node, a
  purged one fails closed).
- The payload is minimal; the subscriber fetches details with its own
  rights."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from dms_eventbus_client import Event, NatsEventBusClient, SubjectNotFoundError
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from integration_service import catalog
from integration_service.lookup import Lookup, ObjectInfo
from integration_service.models import WebhookDelivery, WebhookSubscription, new_delivery_id

logger = logging.getLogger(__name__)

DURABLE = "integration-service-webhooks"


def body_for(event_type: str, occurred_at: datetime, data: dict) -> str:
    """The Standard Webhooks payload shape: type, timestamp, data."""
    return json.dumps(
        {"type": event_type, "timestamp": occurred_at.isoformat(), "data": data},
        separators=(",", ":"),
        ensure_ascii=False,
    )


class SubscriptionCache:
    """Active subscriptions, re-read at most every `ttl` seconds."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession], ttl: float) -> None:
        self._factory = session_factory
        self._ttl = ttl
        self._until = 0.0
        self._items: list[WebhookSubscription] = []

    def invalidate(self) -> None:
        self._until = 0.0

    async def active(self) -> list[WebhookSubscription]:
        from integration_service import repository

        if time.monotonic() >= self._until:
            async with self._factory() as session:
                self._items = await repository.active_subscriptions(session)
            self._until = time.monotonic() + self._ttl
        return self._items


async def _in_scope(sub: WebhookSubscription, kind: str, object_id: str, info, lookup) -> bool:
    if sub.scope_case_id is not None and not (kind == "case" and object_id == sub.scope_case_id):
        return False
    if sub.scope_object_type_id is not None and (
        info is None or info.object_type_id != sub.scope_object_type_id
    ):
        return False
    if sub.scope_folder_id is not None:
        if info is None or info.folder_id is None:
            return False
        if not await lookup.in_subtree(info.folder_id, sub.scope_folder_id):
            return False
    return True


async def handle_event(
    event: Event,
    *,
    session_factory: async_sessionmaker[AsyncSession],
    subscriptions: Callable[[], Awaitable[list[WebhookSubscription]]],
    lookup: Lookup,
) -> int:
    """Returns how many deliveries were created (for tests and logs)."""
    mapped = catalog.BY_SOURCE.get(event.event_type)
    if mapped is None or not event.subject:
        return 0
    candidates = [
        s for s in await subscriptions() if s.active and mapped.name in (s.event_types or [])
    ]
    if not candidates:
        return 0
    kind, object_id = mapped.object_type, event.subject
    info: ObjectInfo | None = await lookup.object_info(kind, object_id)
    payload = event.payload or {}
    readable: dict[str, bool] = {}
    rows = []
    now = datetime.now(UTC)
    for sub in candidates:
        if not await _in_scope(sub, kind, object_id, info, lookup):
            continue
        if sub.owner_principal not in readable:
            readable[sub.owner_principal] = await lookup.can_read(
                sub.owner_principal, kind, object_id
            )
        if not readable[sub.owner_principal]:
            continue
        data = {
            "event_id": event.event_id,
            "object_type": kind,
            "object_id": object_id,
            "folder_id": (info.folder_id if info and kind != "folder" else None)
            or payload.get("folder_id"),
            "case_id": object_id if kind == "case" else None,
            "object_type_id": info.object_type_id if info else None,
            "version": payload.get("version_number") or (info.version if info else None),
        }
        if kind == "case" and payload.get("document_id"):
            data["document_id"] = payload["document_id"]
        if kind == "folder":
            data["parent_id"] = payload.get("parent_id") or payload.get("new_parent_id")
        rows.append(
            {
                "id": new_delivery_id(),
                "subscription_id": sub.id,
                "event_id": event.event_id,
                "event_type": mapped.name,
                "body": body_for(mapped.name, event.occurred_at, data),
                "status": "pending",
                "attempts": 0,
                "schedule_offset": 0,
                "is_test": False,
                "next_attempt_at": now,
                "created_at": now,
            }
        )
    if not rows:
        return 0
    async with session_factory() as session:
        result = await session.execute(
            insert(WebhookDelivery)
            .values(rows)
            .on_conflict_do_nothing(index_elements=["subscription_id", "event_id"])
        )
        await session.commit()
    return result.rowcount if result.rowcount is not None and result.rowcount >= 0 else len(rows)


async def start_consuming(
    bus: NatsEventBusClient,
    subjects: list[str],
    *,
    session_factory: async_sessionmaker[AsyncSession],
    subscriptions: Callable[[], Awaitable[list[WebhookSubscription]]],
    lookup: Lookup,
) -> None:
    """One durable consumer per stream, `deliver_new`: a new installation
    doesn't replay history as webhooks; after that the durable resumes."""

    async def handler(payload: bytes) -> None:
        await handle_event(
            Event.from_bytes(payload),
            session_factory=session_factory,
            subscriptions=subscriptions,
            lookup=lookup,
        )

    for subject in subjects:
        stream = subject.split(".", 1)[0]
        try:
            await bus.subscribe(subject, handler, durable=f"{DURABLE}-{stream}", deliver_new=True)
        except SubjectNotFoundError:
            logger.warning("webhook_stream_missing", extra={"subject": subject})
