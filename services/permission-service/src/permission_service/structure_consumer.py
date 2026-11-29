import logging
from collections.abc import Awaitable, Callable

from dms_eventbus_client import Event, NatsEventBusClient, SubjectNotFoundError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from permission_service import repository
from permission_service.models import ResourceNode

logger = logging.getLogger(__name__)

"""Provisional structure event contract (see docs/services/permission-service.md):

- "*.resource.created"  payload: {resource_id, parent_id, resource_type}
- "*.resource.moved"    payload: {resource_id, new_parent_id}
- "*.resource.deleted"  payload: {resource_id}

Expected producer: Folder Service (P3-S3), not yet built - the subject
prefix and payload shape may still change once it is actually built.
"""


def make_handler(
    session_factory: async_sessionmaker[AsyncSession],
) -> Callable[[bytes], Awaitable[None]]:
    async def handle(payload: bytes) -> None:
        event = Event.from_bytes(payload)
        async with session_factory() as session:
            if event.event_type.endswith(".resource.created"):
                # No cache invalidation for a new node (P89-S4, ADR 0254),
                # see `main.create_resource`; moves and deletes clear the
                # cache rows of their subtree (P101-S4).
                # Post-Roadmap Phase 35 Session 2 (ADR 0144): shares its
                # create-if-missing logic with the new, synchronous
                # `POST /resources` REST path via `repository.
                # create_resource_node` - both must behave identically
                # (never overwrite an existing node), so the check lives in
                # exactly one place.
                await repository.create_resource_node(
                    session,
                    event.payload["resource_id"],
                    event.payload.get("parent_id"),
                    event.payload.get("resource_type", "folder"),
                )
                await session.commit()
                return
            elif event.event_type.endswith(".resource.moved"):
                node = await session.get(ResourceNode, event.payload["resource_id"])
                if node is not None:
                    # P101-S4: only the moved subtree's cache rows (before:
                    # the whole cache, for every user, on every move).
                    await repository.invalidate_subtree(session, node.resource_id)
                    node.parent_id = event.payload["new_parent_id"]
            elif event.event_type.endswith(".resource.deleted"):
                node = await session.get(ResourceNode, event.payload["resource_id"])
                if node is not None:
                    await repository.invalidate_subtree(session, node.resource_id)
                    # P98-S1 (ADR 0268): role assignments and scope locks on
                    # the node or any descendant have no ON DELETE CASCADE.
                    # Deleting the node alone failed with
                    # role_assignment_resource_id_fkey, and JetStream
                    # redelivered the event forever - blocking every later
                    # structure event (new folders stayed unregistered).
                    removed = await repository.delete_resource_subtree(session, node.resource_id)
                    if removed["role_assignments"] or removed["scope_locks"]:
                        logger.info(
                            "resource_deleted_with_dependents",
                            extra={"resource_id": node.resource_id, **removed},
                        )
            else:
                return

            await session.commit()

    return handle


async def start_consuming(
    bus: NatsEventBusClient,
    subjects: list[str],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Subscribes to every configured subject. If no stream exists (yet) for
    one - e.g. because the Folder Service has never run - the subject is
    skipped instead of preventing the entire service from starting. **Known
    limitation**: if the stream appears later, this service does not pick
    it up automatically without a restart (no retry loop implemented).
    """
    handler = make_handler(session_factory)
    for subject in subjects:
        try:
            await bus.subscribe(subject, handler, durable="permission-service")
        except SubjectNotFoundError:
            logger.warning(
                "Kein Stream für Subject %r gefunden - noch kein Producer gestartet? "
                "Wird bis zum nächsten Neustart nicht konsumiert.",
                subject,
            )
