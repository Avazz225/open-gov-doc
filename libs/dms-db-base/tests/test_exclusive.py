"""One replica at a time for a loop's tick (P106-S5b, ADR 0290): while one
holder runs, another gets False; after it, the next one gets the tick; an
error inside the block still releases it."""

import asyncio
import os
import uuid

import pytest
from dms_db_base import build_engine, exclusive

DSN = os.environ.get(
    "TEST_POSTGRES_DSN",
    "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms",
)


@pytest.fixture
async def engines():
    # Two engines stand for two replicas (separate pools, separate sessions).
    a, b = build_engine(DSN), build_engine(DSN)
    yield a, b
    await a.dispose()
    await b.dispose()


async def test_only_one_replica_runs_a_tick(engines):
    a, b = engines
    name = f"test-{uuid.uuid4().hex[:8]}"
    async with exclusive(a, name) as first:
        async with exclusive(b, name) as second:
            assert first is True and second is False
    async with exclusive(b, name) as later:
        assert later is True  # released after the first tick


async def test_two_replicas_ticking_together_do_the_work_once(engines):
    a, b = engines
    name = f"test-{uuid.uuid4().hex[:8]}"
    done: list[str] = []

    async def tick(engine, who):
        async with exclusive(engine, name) as leader:
            if leader:
                await asyncio.sleep(0.3)  # the work, long enough to overlap
                done.append(who)

    await asyncio.gather(tick(a, "a"), tick(b, "b"))
    assert len(done) == 1


async def test_an_error_in_the_tick_releases_it(engines):
    a, b = engines
    name = f"test-{uuid.uuid4().hex[:8]}"
    with pytest.raises(RuntimeError):
        async with exclusive(a, name) as leader:
            assert leader
            raise RuntimeError("tick failed")
    async with exclusive(b, name) as again:
        assert again is True


async def test_waiting_for_start_up_work_serialises_it(engines):
    """`wait=True`: the second replica waits for the first instead of
    skipping (start-up work such as creating accounts)."""
    a, b = engines
    name = f"test-{uuid.uuid4().hex[:8]}"
    order: list[str] = []

    async def start(engine, who, pause):
        await asyncio.sleep(pause)
        async with exclusive(engine, name, wait=True) as held:
            assert held is True
            order.append(f"{who}-in")
            await asyncio.sleep(0.3)
            order.append(f"{who}-out")

    await asyncio.gather(start(a, "a", 0), start(b, "b", 0.05))
    assert order == ["a-in", "a-out", "b-in", "b-out"]
