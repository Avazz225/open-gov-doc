"""Connect and statement timeouts (P106-S1, ADR 0290): a statement that
outlasts `DMS_DB_COMMAND_TIMEOUT_SECONDS` raises `TimeoutError` instead of
waiting for the operating system's TCP timeout, and the `migrate` command
switches the statement limit off."""

import os

import pytest
from dms_db_base import build_engine, timeout_settings
from dms_db_base.engine import DEFAULT_COMMAND_TIMEOUT_SECONDS, DEFAULT_CONNECT_TIMEOUT_SECONDS
from sqlalchemy import text

DSN = os.environ.get(
    "TEST_POSTGRES_DSN",
    "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ("DMS_DB_CONNECT_TIMEOUT_SECONDS", "DMS_DB_COMMAND_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)


def test_defaults():
    assert timeout_settings() == {
        "timeout": DEFAULT_CONNECT_TIMEOUT_SECONDS,
        "command_timeout": DEFAULT_COMMAND_TIMEOUT_SECONDS,
    }


def test_zero_switches_the_statement_limit_off_but_never_the_connect_limit(monkeypatch):
    monkeypatch.setenv("DMS_DB_COMMAND_TIMEOUT_SECONDS", "0")
    monkeypatch.setenv("DMS_DB_CONNECT_TIMEOUT_SECONDS", "0")
    assert timeout_settings() == {"timeout": DEFAULT_CONNECT_TIMEOUT_SECONDS}


async def test_a_statement_over_the_limit_raises_timeout_error(monkeypatch):
    monkeypatch.setenv("DMS_DB_COMMAND_TIMEOUT_SECONDS", "1")
    engine = build_engine(DSN)
    try:
        async with engine.connect() as conn:
            assert await conn.scalar(text("SELECT 1")) == 1
            with pytest.raises(TimeoutError):
                await conn.execute(text("SELECT pg_sleep(3)"))
    finally:
        await engine.dispose()


async def test_an_unreachable_server_raises_promptly(monkeypatch):
    monkeypatch.setenv("DMS_DB_CONNECT_TIMEOUT_SECONDS", "1")
    # A non-routable address: nothing answers, nothing refuses.
    engine = build_engine("postgresql+asyncpg://dms:x@10.255.255.1:5432/dms")
    try:
        with pytest.raises(TimeoutError):
            async with engine.connect():
                pass
    finally:
        await engine.dispose()


def test_the_migrate_command_lifts_the_statement_limit(monkeypatch):
    from dms_db_base import migrate_cli

    seen = {}

    class _Runner:
        schema = "probe"

        class engine:  # noqa: N801 - stands in for the AsyncEngine
            @staticmethod
            async def dispose():
                pass

        async def status(self):
            seen["limit"] = timeout_settings().get("command_timeout")
            return {}

    monkeypatch.setenv("DMS_DB_COMMAND_TIMEOUT_SECONDS", "60")
    with pytest.raises(SystemExit) as exit_:
        migrate_cli.main(lambda: _Runner(), ["--status"])
    assert exit_.value.code == 0
    assert seen["limit"] is None
