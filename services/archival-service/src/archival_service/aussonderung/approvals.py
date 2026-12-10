"""Approved Aussonderung configuration changes (P107-S2, ADR 0291): with the
four-eyes option on, `PUT /aussonderung/config` files an approval request;
permission-service publishes `permission.approval.approved` once a second
person agrees, and this consumer applies the change as its initiator."""

from __future__ import annotations

import logging
from collections.abc import Callable

from dms_eventbus_client import Event, SubjectNotFoundError

from archival_service.aussonderung import service

logger = logging.getLogger(__name__)

SUBJECT = "permission.approval.approved"
DURABLE = "archival-service-approvals"
_FIELDS = frozenset(
    {
        "enabled",
        "archive_name",
        "archive_short_name",
        "sender_name",
        "sender_short_name",
        "version",
        "procedure",
        "transport",
        "schedule_days",
    }
)


def make_handler(runtime_factory: Callable[[], service.Runtime]):
    async def handle(payload: bytes) -> None:
        event = Event.from_bytes(payload)
        data = event.payload or {}
        if data.get("action_type") != service.CONFIG_APPROVAL_ACTION:
            return
        values = {
            k: v
            for k, v in ((data.get("payload") or {}).get("config") or {}).items()
            if k in _FIELDS
        }
        if not values:
            logger.warning("Genehmigte Aussonderungs-Konfiguration ohne Inhalt - ignoriert")
            return
        actor = data.get("initiated_by") or service.SYSTEM_ACTOR
        rt = runtime_factory()
        async with rt.session_factory() as session:
            # A failure (a neighbour down) is not acknowledged and comes back.
            await service.apply_config(rt, session, values, actor)
        logger.info("Aussonderungs-Konfiguration nach Genehmigung übernommen (%s)", actor)

    return handle


async def start_consuming(bus, runtime_factory: Callable[[], service.Runtime]) -> None:
    try:
        await bus.subscribe(
            SUBJECT, make_handler(runtime_factory), durable=DURABLE, deliver_new=True
        )
    except SubjectNotFoundError:
        logger.warning("Kein Stream für %r - genehmigte Änderungen bis zum Neustart offen", SUBJECT)
