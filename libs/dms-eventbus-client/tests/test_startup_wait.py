"""Waiting for NATS at start-up (P106-S5, ADR 0290): an unreachable server
is retried until the deadline; an established connection reconnects
without a limit."""

import os
import time

import nats.errors
import pytest
from dms_eventbus_client.nats_backend import _connect_waiting

NATS_URL = os.environ.get("TEST_NATS_URL", "nats://localhost:4222")


async def test_an_unreachable_server_is_retried_until_the_deadline():
    started = time.monotonic()
    with pytest.raises((OSError, TimeoutError, nats.errors.NoServersError)):
        await _connect_waiting("nats://127.0.0.1:9", seconds=4)
    assert 2.5 <= time.monotonic() - started <= 15


async def test_a_connection_reconnects_without_a_limit():
    nc = await _connect_waiting(NATS_URL, seconds=10)
    try:
        assert nc.is_connected
        assert nc.options["max_reconnect_attempts"] == -1
        assert nc.options["allow_reconnect"] is True
    finally:
        await nc.close()
