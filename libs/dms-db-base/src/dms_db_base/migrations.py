"""Schema migrations for a service's own schema (P105-S54, ADR 0260 option B,
ADR 0289 Decision 1).

Until now every service ran idempotent DDL in its lifespan on every start.
PostgreSQL takes `ACCESS EXCLUSIVE` before it checks `IF NOT EXISTS`, so even
a no-op `ALTER TABLE … ADD COLUMN IF NOT EXISTS` waited behind any long reader,
and every request on the table queued behind it (measured in P94-S4). The
runner here keeps the statements but runs each of them **once**:

- a service declares an ordered list of named steps (`Step`), SQL or a Python
  callable, each an `expand` (compatible with the previous release), a
  `contract` (drops or tightens what the previous release still uses), a
  `seed` or a `backfill`;
- `MigrationRunner` records applied steps in `<schema>.schema_migrations`
  and **skips them entirely** afterwards: no statement, no lock;
- it holds a PostgreSQL advisory lock per schema for the run, so replicas
  starting together run one after the other (including `create_all`, whose
  concurrent table creation could fail on the system catalog);
- each step runs in its own transaction with a `lock_timeout` and a few
  retries, so a start fails visibly instead of stalling the table and every
  request behind it;
- a `contract` step runs only once the operator (or a fleet gate) confirms
  that no older version runs: `contract_up_to` (`DMS_SCHEMA_CONTRACT_UP_TO`)
  names the last contract step allowed. Until then it is reported as pending.

The existing statements become the first steps unchanged: they are
idempotent, so on first contact with an installation of any age the runner
applies them once and records them, and an installation can still skip
versions.

The same runner works at start-up and as a one-off command
(`python -m <service>.migrate`, see `dms_db_base.migrate_cli`), for example
in a Helm pre-upgrade Job.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import MetaData, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

logger = logging.getLogger(__name__)

StepKind = Literal["expand", "contract", "seed", "backfill"]
StepAction = str | Sequence[str] | Callable[[AsyncConnection], Awaitable[None]]

JOURNAL_TABLE = "schema_migrations"
# SQLSTATE 55P03: lock_not_available (a `lock_timeout` ran out).
LOCK_NOT_AVAILABLE = "55P03"


@dataclass(frozen=True)
class Step:
    """One named migration step. `id` is unique within the service and never
    reused; the list order is the order of application."""

    id: str
    action: StepAction
    kind: StepKind = "expand"
    description: str = ""

    def statements(self) -> list[str]:
        if isinstance(self.action, str):
            return [self.action]
        if callable(self.action):
            return []
        return list(self.action)

    def checksum(self) -> str:
        """Of the SQL text (empty for a callable): a changed step is logged,
        never re-run - a step is immutable once released."""
        body = "\n".join(self.statements()) or getattr(self.action, "__qualname__", "")
        return hashlib.sha256(body.encode()).hexdigest()[:16]


class MigrationError(RuntimeError):
    """A step failed; the start (or the migrate command) fails visibly."""


class MigrationLockTimeout(MigrationError):
    """A step couldn't get its table lock within `lock_timeout`, retries
    included: something holds the table (a long transaction)."""


@dataclass
class MigrationReport:
    schema: str
    applied: list[str] = field(default_factory=list)
    skipped: int = 0
    pending_contract: list[str] = field(default_factory=list)
    last_step: str | None = None
    seconds: float = 0.0

    def as_dict(self) -> dict:
        return {
            "schema": self.schema,
            "applied": self.applied,
            "skipped": self.skipped,
            "pending_contract": self.pending_contract,
            "last_step": self.last_step,
            "seconds": round(self.seconds, 3),
        }


def _quoted(name: str) -> str:
    if not name.replace("_", "").isalnum():
        raise ValueError(f"invalid schema name {name!r}")
    return f'"{name}"'


def _is_lock_timeout(exc: BaseException) -> bool:
    orig = getattr(exc, "orig", None)
    code = getattr(orig, "sqlstate", None) or getattr(
        getattr(orig, "__cause__", None), "sqlstate", None
    )
    return code == LOCK_NOT_AVAILABLE or "lock timeout" in str(exc).lower()


# Waiting for the database at start-up (P106-S5, ADR 0290; found in the kind
# rehearsal with several nodes). Every service migrates first thing in its
# lifespan; when the database was briefly unreachable - a failover, its node
# lost or drained - the process exited, Kubernetes restarted it with a
# growing back-off (up to five minutes) and the service stayed down long
# after the database was back. Now `run()` waits for a connection, up to
# `DMS_DB_STARTUP_WAIT_SECONDS` (240, inside the chart's five-minute
# startup probe), and only then gives up.
DEFAULT_STARTUP_WAIT_SECONDS = 240.0


def _is_unreachable(exc: BaseException) -> bool:
    if isinstance(exc, OSError | TimeoutError):
        return True
    if isinstance(exc, DBAPIError):
        if exc.connection_invalidated:
            return True
        state = getattr(exc.orig, "sqlstate", None) or ""
        return state.startswith("08") or state in {"57P01", "57P02", "57P03"}
    try:
        import asyncpg
    except ImportError:  # pragma: no cover
        return False
    return isinstance(exc, asyncpg.CannotConnectNowError | asyncpg.PostgresConnectionError)


async def wait_for_database(engine: AsyncEngine, seconds: float | None = None) -> None:
    """Returns once a connection works; re-raises the last error when the
    database stayed unreachable for `seconds`, and any other error at once
    (a wrong password won't heal by waiting)."""
    if seconds is None:
        seconds = float(
            os.environ.get("DMS_DB_STARTUP_WAIT_SECONDS") or DEFAULT_STARTUP_WAIT_SECONDS
        )
    deadline = time.monotonic() + seconds
    delay = 1.0
    while True:
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return
        except Exception as exc:  # noqa: BLE001 - sorted below
            if not _is_unreachable(exc) or time.monotonic() + delay > deadline:
                raise
            logger.warning(
                "database_unreachable_at_startup",
                extra={"error": type(exc).__name__, "retry_in_seconds": delay},
            )
            await asyncio.sleep(delay)
            delay = min(delay * 2, 10.0)


class MigrationRunner:
    def __init__(
        self,
        engine: AsyncEngine,
        *,
        schema: str,
        steps: Sequence[Step],
        metadata: MetaData | None = None,
        service_version: str = "",
        contract_up_to: str | None = None,
        lock_timeout_ms: int = 3000,
        retries: int = 5,
        retry_delay_s: float = 2.0,
        advisory_wait_s: float = 600.0,
    ) -> None:
        ids = [s.id for s in steps]
        duplicates = {i for i in ids if ids.count(i) > 1}
        if duplicates:
            raise ValueError(f"duplicate migration step ids: {sorted(duplicates)}")
        if contract_up_to and contract_up_to not in ids:
            raise ValueError(f"contract_up_to {contract_up_to!r} names no step of {schema}")
        self.engine = engine
        self.schema = schema
        self.steps = list(steps)
        self.metadata = metadata
        self.service_version = service_version
        self.contract_up_to = contract_up_to or None
        self.lock_timeout_ms = lock_timeout_ms
        self.retries = retries
        self.retry_delay_s = retry_delay_s
        self.advisory_wait_s = advisory_wait_s

    # --- the journal ----------------------------------------------------------

    @property
    def _journal(self) -> str:
        return f"{_quoted(self.schema)}.{JOURNAL_TABLE}"

    async def _ensure_journal(self, conn: AsyncConnection) -> None:
        async with conn.begin():
            await conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {_quoted(self.schema)}"))
            await conn.execute(
                text(
                    f"CREATE TABLE IF NOT EXISTS {self._journal} ("
                    " step_id VARCHAR(128) PRIMARY KEY,"
                    " kind VARCHAR(16) NOT NULL,"
                    " checksum VARCHAR(32) NOT NULL,"
                    " service_version VARCHAR(64) NOT NULL DEFAULT '',"
                    " applied_at TIMESTAMPTZ NOT NULL)"
                )
            )

    async def _applied(self, conn: AsyncConnection) -> dict[str, str]:
        rows = await conn.execute(text(f"SELECT step_id, checksum FROM {self._journal}"))
        return {row.step_id: row.checksum for row in rows}

    async def status(self) -> dict:
        """What is applied and what is still to come - read only (for
        `/healthz` and the migrate command's `--status`)."""
        async with self.engine.connect() as conn:
            exists = await conn.scalar(
                text("SELECT to_regclass(:name) IS NOT NULL"),
                # Quoted: "case" and "import" are reserved words.
                {"name": f"{_quoted(self.schema)}.{JOURNAL_TABLE}"},
            )
            applied = await self._applied(conn) if exists else {}
            await conn.rollback()
        pending = [s.id for s in self.steps if s.id not in applied]
        last = next((s.id for s in reversed(self.steps) if s.id in applied), None)
        return {
            "schema": self.schema,
            "last_step": last,
            "applied": len(applied),
            "pending": pending,
            "pending_contract": [
                s.id for s in self.steps if s.kind == "contract" and s.id not in applied
            ],
        }

    # --- running ---------------------------------------------------------------

    def _contract_allowed(self, step: Step) -> bool:
        if not self.contract_up_to:
            return False
        ids = [s.id for s in self.steps]
        return ids.index(step.id) <= ids.index(self.contract_up_to)

    async def _advisory_lock(self, conn: AsyncConnection) -> None:
        """Waits for another runner on the same schema (another replica)."""
        deadline = time.monotonic() + self.advisory_wait_s
        while True:
            got = await conn.scalar(
                text("SELECT pg_try_advisory_lock(hashtext(:key))"),
                {"key": f"dms-migrate:{self.schema}"},
            )
            await conn.commit()
            if got:
                return
            if time.monotonic() > deadline:
                raise MigrationLockTimeout(
                    f"another migration of {self.schema} still runs after {self.advisory_wait_s} s"
                )
            await asyncio.sleep(0.5)

    async def _advisory_unlock(self, conn: AsyncConnection) -> None:
        await conn.execute(
            text("SELECT pg_advisory_unlock(hashtext(:key))"), {"key": f"dms-migrate:{self.schema}"}
        )
        await conn.commit()

    async def _apply(self, conn: AsyncConnection, step: Step) -> None:
        for attempt in range(self.retries + 1):
            try:
                async with conn.begin():
                    await conn.execute(
                        text(f"SET LOCAL lock_timeout = '{int(self.lock_timeout_ms)}ms'")
                    )
                    if callable(step.action):
                        await step.action(conn)
                    else:
                        for statement in step.statements():
                            await conn.execute(text(statement))
                    await conn.execute(
                        text(
                            f"INSERT INTO {self._journal} "
                            "(step_id, kind, checksum, service_version, applied_at) "
                            "VALUES (:id, :kind, :checksum, :version, :at)"
                        ),
                        {
                            "id": step.id,
                            "kind": step.kind,
                            "checksum": step.checksum(),
                            "version": self.service_version,
                            "at": datetime.now(UTC),
                        },
                    )
                return
            except DBAPIError as exc:
                if not _is_lock_timeout(exc):
                    raise MigrationError(f"{self.schema} step {step.id} failed: {exc}") from exc
                if attempt == self.retries:
                    raise MigrationLockTimeout(
                        f"{self.schema} step {step.id}: table lock not available after "
                        f"{self.retries + 1} attempts of {self.lock_timeout_ms} ms - a long "
                        "transaction holds the table"
                    ) from exc
                logger.warning(
                    "migration_lock_timeout",
                    extra={"schema": self.schema, "step": step.id, "attempt": attempt + 1},
                )
                await asyncio.sleep(self.retry_delay_s)

    async def run(self) -> MigrationReport:
        """Applies what's missing, in order. Contract steps beyond
        `contract_up_to` stay pending (reported, not an error)."""
        started = time.monotonic()
        report = MigrationReport(schema=self.schema)
        await wait_for_database(self.engine)
        async with self.engine.connect() as conn:
            # The lock first: even `CREATE SCHEMA/TABLE IF NOT EXISTS` of the
            # journal collides on the system catalog when two replicas start
            # together (the concurrency test found it).
            await self._advisory_lock(conn)
            try:
                await self._ensure_journal(conn)
                if self.metadata is not None:
                    async with conn.begin():
                        await conn.execute(
                            text(f"SET LOCAL lock_timeout = '{int(self.lock_timeout_ms)}ms'")
                        )
                        await conn.run_sync(self.metadata.create_all)
                applied = await self._applied(conn)
                await conn.commit()
                for step in self.steps:
                    if step.id in applied:
                        report.skipped += 1
                        if applied[step.id] != step.checksum():
                            logger.warning(
                                "migration_step_changed_after_release",
                                extra={"schema": self.schema, "step": step.id},
                            )
                        continue
                    if step.kind == "contract" and not self._contract_allowed(step):
                        report.pending_contract.append(step.id)
                        continue
                    await self._apply(conn, step)
                    report.applied.append(step.id)
                    logger.info(
                        "migration_step_applied",
                        extra={"schema": self.schema, "step": step.id, "kind": step.kind},
                    )
            finally:
                await self._advisory_unlock(conn)
        done = set(report.applied) | set(applied)
        report.last_step = next((s.id for s in reversed(self.steps) if s.id in done), None)
        report.seconds = time.monotonic() - started
        return report
