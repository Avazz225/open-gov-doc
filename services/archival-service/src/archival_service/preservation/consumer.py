"""Events that put document versions into the preservation queue (P104-S2,
ADR 0279).

archival-service consumes `document.>` and `case.>` with its own durables
(`deliver_new`: a new durable starts with events from now on, not the
stream's history) and passes the few relevant types to
`service.handle_event`:
- `document.registered` - types with `preservation: on_registration`;
- `case.closed` - the case's snapshot versions, for types with `on_close`;
- `document.version.created` - a further version of a document already in
  preservation (any mode);
- `document.force_deleted`, `document.trash_purged`,
  `document.records_quarantine.auto_deleted` - OG Doc removed the document
  for good, so the middleware deletes it too.

A failing handler is not acknowledged and comes back with the event bus's
growing delay, then lands in the dead letters (ADR 0270)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from dms_eventbus_client import Event, SubjectNotFoundError

from archival_service.preservation import service

logger = logging.getLogger(__name__)

RELEVANT = {
    "document.registered",
    "document.version.created",
    "case.closed",
    *service.DELETION_EVENT_TYPES,
}
SUBSCRIPTIONS = (
    ("document.>", "archival-service-preservation"),
    ("case.>", "archival-service-preservation"),
)


def make_handler(
    runtime_factory: Callable[[], service.Runtime],
) -> Callable[[bytes], Awaitable[None]]:
    async def handle(payload: bytes) -> None:
        event = Event.from_bytes(payload)
        if event.event_type not in RELEVANT:
            return
        await service.handle_event(
            runtime_factory(), event.event_type, event.subject, event.payload or {}, event.actor
        )

    return handle


async def start_consuming(bus, runtime_factory: Callable[[], service.Runtime]) -> None:
    handler = make_handler(runtime_factory)
    for subject, durable in SUBSCRIPTIONS:
        try:
            await bus.subscribe(subject, handler, durable=durable, deliver_new=True)
        except SubjectNotFoundError:
            logger.warning(
                "Kein Stream für %r - Beweiswerterhaltung hört bis zum Neustart nicht darauf",
                subject,
            )
