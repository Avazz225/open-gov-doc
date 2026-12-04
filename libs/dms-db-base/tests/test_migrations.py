"""The migration runner against PostgreSQL (P105-S54, ADR 0260 option B)."""

import asyncio
import logging
import os
import time
import uuid

import pytest
from dms_db_base import MigrationError, MigrationLockTimeout, MigrationRunner, Step, build_engine
from dms_db_base.migrate_cli import main
from sqlalchemy import Integer, MetaData, String, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

DSN = os.environ.get(
    "TEST_POSTGRES_DSN",
    "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms",
)


@pytest.fixture
async def schema():
    name = f"mig_{uuid.uuid4().hex[:8]}"
    yield name
    engine = build_engine(DSN)
    async with engine.begin() as conn:
        await conn.execute(text(f'DROP SCHEMA IF EXISTS "{name}" CASCADE'))
    await engine.dispose()


@pytest.fixture
async def engine():
    e = build_engine(DSN)
    yield e
    await e.dispose()


def _steps(schema: str) -> list[Step]:
    return [
        # Not idempotent on purpose: a second run would fail if it re-ran it.
        Step("t-0001", f'CREATE TABLE "{schema}".widget (id int PRIMARY KEY)'),
        Step("t-0002", [f'ALTER TABLE "{schema}".widget ADD COLUMN name text']),
    ]


async def _journal(engine, schema) -> list[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(f'SELECT step_id FROM "{schema}".schema_migrations ORDER BY applied_at, step_id')
        )
        return [r.step_id for r in rows]


async def test_applies_once_and_skips_applied_steps(engine, schema):
    runner = MigrationRunner(engine, schema=schema, steps=_steps(schema), service_version="1.2.3")
    first = await runner.run()
    assert first.applied == ["t-0001", "t-0002"] and first.last_step == "t-0002"
    second = await runner.run()
    assert second.applied == [] and second.skipped == 2 and second.last_step == "t-0002"
    assert await _journal(engine, schema) == ["t-0001", "t-0002"]
    status = await runner.status()
    assert status == {
        "schema": schema,
        "last_step": "t-0002",
        "applied": 2,
        "pending": [],
        "pending_contract": [],
    }


async def test_status_before_the_first_run(engine, schema):
    runner = MigrationRunner(engine, schema=schema, steps=_steps(schema))
    status = await runner.status()
    assert status["applied"] == 0 and status["pending"] == ["t-0001", "t-0002"]


async def test_an_applied_step_takes_no_lock_behind_a_long_reader(engine, schema):
    runner = MigrationRunner(engine, schema=schema, steps=_steps(schema))
    await runner.run()
    reader = build_engine(DSN)
    async with reader.connect() as held:
        await held.execute(text(f'SELECT * FROM "{schema}".widget'))  # holds ACCESS SHARE
        started = time.monotonic()
        report = await MigrationRunner(
            engine, schema=schema, steps=_steps(schema), lock_timeout_ms=5000
        ).run()
        assert report.skipped == 2 and time.monotonic() - started < 2
        await held.rollback()
    await reader.dispose()


async def test_a_pending_step_behind_a_long_reader_fails_visibly(engine, schema):
    steps = _steps(schema)
    await MigrationRunner(engine, schema=schema, steps=steps).run()
    steps.append(Step("t-0003", f'ALTER TABLE "{schema}".widget ADD COLUMN extra int'))
    runner = MigrationRunner(
        engine, schema=schema, steps=steps, lock_timeout_ms=200, retries=2, retry_delay_s=0.05
    )
    reader = build_engine(DSN)
    async with reader.connect() as held:
        await held.execute(text(f'SELECT * FROM "{schema}".widget'))
        with pytest.raises(MigrationLockTimeout, match="t-0003"):
            await runner.run()
        # Nobody else queued for long behind the waiting ALTER.
        started = time.monotonic()
        async with engine.connect() as other:
            await other.execute(text(f'SELECT count(*) FROM "{schema}".widget'))
        assert time.monotonic() - started < 1
        await held.rollback()
    await reader.dispose()
    assert "t-0003" not in await _journal(engine, schema)
    # The reader is gone: the next start applies it.
    assert (await runner.run()).applied == ["t-0003"]


async def test_a_retry_succeeds_once_the_reader_finishes(engine, schema):
    steps = _steps(schema)
    await MigrationRunner(engine, schema=schema, steps=steps).run()
    steps.append(Step("t-0003", f'ALTER TABLE "{schema}".widget ADD COLUMN extra int'))
    reader = build_engine(DSN)
    held = await reader.connect()
    await held.execute(text(f'SELECT * FROM "{schema}".widget'))

    async def release_soon():
        await asyncio.sleep(0.5)
        await held.rollback()
        await held.close()

    runner = MigrationRunner(
        engine, schema=schema, steps=steps, lock_timeout_ms=200, retries=10, retry_delay_s=0.1
    )
    report, _ = await asyncio.gather(runner.run(), release_soon())
    assert report.applied == ["t-0003"]
    await reader.dispose()


async def test_two_replicas_starting_together_run_one_after_the_other(schema):
    class Base(DeclarativeBase):
        metadata = MetaData(schema=schema)

    class Gadget(Base):
        __tablename__ = "gadget"
        id: Mapped[int] = mapped_column(Integer, primary_key=True)
        label: Mapped[str] = mapped_column(String(32))

    steps = [
        Step("g-0001", f'ALTER TABLE "{schema}".gadget ADD COLUMN IF NOT EXISTS note text'),
        Step("g-0002", f'CREATE INDEX ix_note ON "{schema}".gadget (note)'),
    ]
    engines = [build_engine(DSN), build_engine(DSN)]
    reports = await asyncio.gather(
        *(
            MigrationRunner(e, schema=schema, steps=steps, metadata=Base.metadata).run()
            for e in engines
        )
    )
    assert sorted(len(r.applied) for r in reports) == [0, 2]
    assert sum(r.skipped for r in reports) == 2
    assert await _journal(engines[0], schema) == ["g-0001", "g-0002"]
    for e in engines:
        await e.dispose()


async def test_contract_steps_wait_for_the_gate(engine, schema):
    steps = [
        *_steps(schema),
        Step("t-0003", f'ALTER TABLE "{schema}".widget DROP COLUMN name', kind="contract"),
        Step("t-0004", f'ALTER TABLE "{schema}".widget ADD COLUMN later int'),
    ]
    report = await MigrationRunner(engine, schema=schema, steps=steps).run()
    assert report.applied == ["t-0001", "t-0002", "t-0004"]
    assert report.pending_contract == ["t-0003"]
    status = await MigrationRunner(engine, schema=schema, steps=steps).status()
    assert status["pending_contract"] == ["t-0003"] and status["last_step"] == "t-0004"
    gated = await MigrationRunner(engine, schema=schema, steps=steps, contract_up_to="t-0003").run()
    assert gated.applied == ["t-0003"] and gated.pending_contract == []
    with pytest.raises(ValueError, match="names no step"):
        MigrationRunner(engine, schema=schema, steps=steps, contract_up_to="t-9999")
    with pytest.raises(ValueError, match="duplicate"):
        MigrationRunner(engine, schema=schema, steps=[*steps, steps[0]])


async def test_a_failing_step_is_rolled_back_and_not_recorded(engine, schema):
    steps = [
        *_steps(schema),
        Step("t-0003", [f'ALTER TABLE "{schema}".widget ADD COLUMN a int', "SELECT 1/0"]),
    ]
    with pytest.raises(MigrationError, match="t-0003"):
        await MigrationRunner(engine, schema=schema, steps=steps).run()
    assert await _journal(engine, schema) == ["t-0001", "t-0002"]
    async with engine.connect() as conn:
        columns = await conn.scalar(
            text(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = 'widget' AND column_name = 'a'"
            ),
            {"s": schema},
        )
    assert columns == 0  # the step's first statement went with it


async def test_python_steps_and_a_changed_step_warns(engine, schema, caplog):
    calls = []

    async def seed(conn):
        calls.append(1)
        await conn.execute(text(f"INSERT INTO \"{schema}\".widget (id, name) VALUES (1, 'a')"))

    steps = [*_steps(schema), Step("t-0003", seed, kind="seed")]
    await MigrationRunner(engine, schema=schema, steps=steps).run()
    await MigrationRunner(engine, schema=schema, steps=steps).run()
    assert calls == [1]
    changed = [
        Step("t-0001", f'CREATE TABLE "{schema}".widget (id bigint PRIMARY KEY)'),
        *steps[1:],
    ]
    with caplog.at_level(logging.WARNING, logger="dms_db_base.migrations"):
        report = await MigrationRunner(engine, schema=schema, steps=changed).run()
    assert report.applied == []
    assert any(r.message == "migration_step_changed_after_release" for r in caplog.records)


def test_the_migrate_command(schema, capsys):
    def build():
        return MigrationRunner(build_engine(DSN), schema=schema, steps=[
            *_steps(schema),
            Step("t-0003", f'ALTER TABLE "{schema}".widget DROP COLUMN name', kind="contract"),
        ])  # fmt: skip

    with pytest.raises(SystemExit) as status:
        main(build, ["--status"])
    assert status.value.code == 0 and '"applied": 0' in capsys.readouterr().out
    with pytest.raises(SystemExit) as done:
        main(build, [])
    assert done.value.code == 0 and '"pending_contract": ["t-0003"]' in capsys.readouterr().out
    with pytest.raises(SystemExit) as incomplete:
        main(build, ["--require-complete"])
    assert incomplete.value.code == 3

    def broken():
        return MigrationRunner(build_engine(DSN), schema=schema, steps=[Step("x-1", "SELECT 1/0")])

    with pytest.raises(SystemExit) as failed:
        main(broken, [])
    assert failed.value.code == 1


async def test_a_reserved_word_as_schema_name(engine):
    """case-service's schema is "case", import-service's "import" - reserved
    words; here "order", which nothing else in the database uses."""
    reserved = "order"
    async with engine.begin() as conn:
        await conn.execute(text(f'DROP SCHEMA IF EXISTS "{reserved}" CASCADE'))
    try:
        runner = MigrationRunner(
            engine, schema=reserved, steps=[Step("r-1", f'CREATE TABLE "{reserved}".t (id int)')]
        )
        assert (await runner.status())["applied"] == 0
        assert (await runner.run()).applied == ["r-1"]
        assert (await runner.status())["applied"] == 1
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{reserved}" CASCADE'))
