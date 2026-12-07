"""Waiting for the database at start-up (P106-S5, ADR 0290): an unreachable
database is retried until the deadline, a reachable one returns at once,
and an error that waiting can't heal (a wrong password) is raised at once."""

import os
import time

import pytest
from dms_db_base import build_engine, wait_for_database

DSN = os.environ.get(
    "TEST_POSTGRES_DSN",
    "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms",
)


async def test_a_reachable_database_returns_at_once():
    engine = build_engine(DSN)
    try:
        started = time.monotonic()
        await wait_for_database(engine, seconds=30)
        assert time.monotonic() - started < 5
    finally:
        await engine.dispose()


async def test_an_unreachable_database_is_retried_until_the_deadline():
    engine = build_engine("postgresql+asyncpg://dms:x@127.0.0.1:9/dms")  # nothing listens
    try:
        started = time.monotonic()
        with pytest.raises(OSError):
            await wait_for_database(engine, seconds=4)
        assert 2.5 <= time.monotonic() - started <= 10  # retried, then gave up
    finally:
        await engine.dispose()


async def test_a_wrong_password_is_raised_at_once():
    user_part, host_part = DSN.split("@", 1)
    wrong = user_part.rsplit(":", 1)[0] + ":definitely-wrong@" + host_part
    engine = build_engine(wrong)
    try:
        started = time.monotonic()
        with pytest.raises(Exception) as caught:
            await wait_for_database(engine, seconds=30)
        assert not isinstance(caught.value, OSError | TimeoutError)
        assert time.monotonic() - started < 5
    finally:
        await engine.dispose()
