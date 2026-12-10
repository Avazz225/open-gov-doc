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


async def test_a_service_starts_without_nats_and_connects_later(monkeypatch):
    """P106-S5c (ADR 0290): `connect()` returns without NATS; publishing
    meanwhile raises `EventBusUnavailableError` (a ConnectionError, so 503);
    a subscription made meanwhile applies once the background task has
    connected, and messages then arrive."""
    import asyncio
    import uuid

    from dms_eventbus_client import EventBusUnavailableError, NatsEventBusClient, nats_backend

    real = nats_backend._connect_waiting
    attempts = {"n": 0}

    async def flaky(url, seconds=None):
        attempts["n"] += 1
        if attempts["n"] <= 2:  # NATS "away" for the first two attempts
            raise nats.errors.NoServersError()
        return await real(url, seconds=5)

    monkeypatch.setattr(nats_backend, "_connect_waiting", flaky)
    monkeypatch.setattr(nats_backend, "RECONNECT_FIRST_SECONDS", 0.2)
    stream = f"test_{uuid.uuid4().hex[:8]}"
    bus = NatsEventBusClient(NATS_URL, stream)
    received = asyncio.Event()

    async def handler(payload: bytes) -> None:
        received.set()

    try:
        await bus.connect()  # returns although the first attempt failed
        assert not bus.connected
        with pytest.raises(EventBusUnavailableError):
            await bus.publish(f"{stream}.ping", b"x")
        assert isinstance(EventBusUnavailableError("x"), ConnectionError)
        await bus.subscribe(f"{stream}.ping", handler, durable=None)  # deferred

        for _ in range(50):
            if bus.connected:
                break
            await asyncio.sleep(0.1)
        assert bus.connected and attempts["n"] >= 3
        await asyncio.sleep(0.2)
        await bus.publish(f"{stream}.ping", b"hello")
        await asyncio.wait_for(received.wait(), timeout=5)
    finally:
        await bus.close()


async def test_dead_letter_reads_answer_unavailable_without_nats(monkeypatch):
    from dms_eventbus_client import EventBusUnavailableError, NatsEventBusClient, nats_backend

    async def away(url, seconds=None):
        raise nats.errors.NoServersError()

    monkeypatch.setattr(nats_backend, "_connect_waiting", away)
    bus = NatsEventBusClient("nats://127.0.0.1:9", ensure_stream=False)
    try:
        await bus.connect()
        with pytest.raises(EventBusUnavailableError):
            await bus.list_dead_letters()
    finally:
        await bus.close()


class _FakeJetStream:
    """Stands in for nats-py's JetStream context: one server can't keep a
    stream on three, so the replication is checked against this."""

    def __init__(self, existing=None):
        from types import SimpleNamespace

        self.streams = {
            name: SimpleNamespace(config=SimpleNamespace(num_replicas=r))
            for name, r in (existing or {}).items()
        }
        self.added, self.updated = [], []

    async def stream_info(self, name):
        from nats.js.errors import NotFoundError

        if name not in self.streams:
            raise NotFoundError()
        return self.streams[name]

    async def add_stream(self, name, num_replicas, **config):
        self.added.append((name, num_replicas))

    async def update_stream(self, config):
        self.updated.append(config.num_replicas)


async def test_streams_are_created_and_raised_to_the_cluster_replicas(monkeypatch):
    """P106-S5c: with `DMS_NATS_STREAM_REPLICAS=3` a new stream gets three
    copies, an existing one with one copy is raised to three, one already at
    three is left alone; without the variable a stream keeps one."""
    from dms_eventbus_client.nats_backend import ensure_stream

    monkeypatch.setenv("DMS_NATS_STREAM_REPLICAS", "3")
    js = _FakeJetStream({"old": 1, "fine": 3})
    await ensure_stream(js, "new", subjects=["new.>"])
    await ensure_stream(js, "old", subjects=["old.>"])
    await ensure_stream(js, "fine", subjects=["fine.>"])
    assert js.added == [("new", 3)] and js.updated == [3]

    monkeypatch.delenv("DMS_NATS_STREAM_REPLICAS")
    js = _FakeJetStream()
    await ensure_stream(js, "single", subjects=["single.>"])
    assert js.added == [("single", 1)]
