"""One replica at a time for a background loop's tick (P106-S5b, ADR 0290).

Services that most requests pass through run with two replicas; their
in-process loops (retention sweeps, directory reconcile, the registry's
replica evaluation, ...) must then not do the same work twice - two
reminders, two deletions, a directory mirrored by both at once. Each tick
runs inside `exclusive(engine, name)`: a PostgreSQL session-level advisory
lock on a connection of its own, held for the tick. The replica that gets it
does the work; the others skip this tick and try again at their next one.

The lock lives as long as that connection: when a replica dies mid-tick,
PostgreSQL drops the connection and with it the lock, so another replica
takes over at its next tick - no lease, no expiry to tune.

    async with exclusive(app.state.engine, "folder-retention") as leader:
        if leader:
            ...  # the tick
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


@asynccontextmanager
async def exclusive(engine: AsyncEngine, name: str, *, wait: bool = False) -> AsyncIterator[bool]:
    """Yields whether this replica holds `name` for the duration of the block.
    With `wait`, it waits for the holder to finish instead (always True) -
    for start-up work two replicas must not do at once, such as creating
    keys or accounts on a first start."""
    key = f"dms-loop:{name}"
    async with engine.connect() as conn:
        if wait:
            await conn.execute(text("SELECT pg_advisory_lock(hashtext(:key))"), {"key": key})
            got = True
        else:
            got = bool(
                await conn.scalar(text("SELECT pg_try_advisory_lock(hashtext(:key))"), {"key": key})
            )
        await conn.commit()
        try:
            yield got
        finally:
            if got:
                await conn.execute(text("SELECT pg_advisory_unlock(hashtext(:key))"), {"key": key})
                await conn.commit()


__all__ = ["exclusive"]
