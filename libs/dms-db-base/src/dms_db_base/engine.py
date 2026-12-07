import os
import weakref

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

# Every engine this process built and still holds (P88-S2b): the runtime
# sensors in `dms-metrics-client` read pool usage from here on scrape,
# without each service wiring its engine into the sensor registry. Weak, so
# a disposed and dropped engine (tests build many) disappears by itself.
_live_engines: "weakref.WeakSet[AsyncEngine]" = weakref.WeakSet()


# Connection budget (P89-S4, ADR 0254). A pool never closes idle connections
# by itself, so every process can hold up to `pool_size + max_overflow`
# connections - with about 30 database-backed services that has to fit into
# Postgres' `max_connections`. SQLAlchemy's own defaults (5 + 10 = 15 per
# process) did not: the load test ran Postgres out of connections. Small
# defaults here; the few services that serve every request (permission,
# document, folder, storage) get more through the environment (compose and
# the Helm values). A busy pool makes a request wait (`DMS_DB_POOL_TIMEOUT_
# SECONDS`) instead of Postgres refusing it outright.
DEFAULT_POOL_SIZE = 2
DEFAULT_MAX_OVERFLOW = 3
DEFAULT_POOL_TIMEOUT_SECONDS = 30


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    value = int(raw)
    if value < 0:
        raise ValueError(f"{name} must not be negative, got {value}")
    return value


def pool_settings() -> dict[str, int]:
    """The pool arguments from `DMS_DB_POOL_SIZE`, `DMS_DB_MAX_OVERFLOW` and
    `DMS_DB_POOL_TIMEOUT_SECONDS`, falling back to the budget defaults."""
    return {
        "pool_size": _env_int("DMS_DB_POOL_SIZE", DEFAULT_POOL_SIZE),
        "max_overflow": _env_int("DMS_DB_MAX_OVERFLOW", DEFAULT_MAX_OVERFLOW),
        "pool_timeout": _env_int("DMS_DB_POOL_TIMEOUT_SECONDS", DEFAULT_POOL_TIMEOUT_SECONDS),
    }


# Fail fast instead of hanging (P106-S1, ADR 0290; found in the kind rehearsal
# P105-S64). A primary killed in a failover leaves its connections without a
# peer: nothing answers and nothing resets them, so a statement waited for
# the operating system's TCP timeout (minutes) and the request with it. asyncpg
# gives up on a connect after `DMS_DB_CONNECT_TIMEOUT_SECONDS` and on a single
# statement after `DMS_DB_COMMAND_TIMEOUT_SECONDS`; both raise `TimeoutError`,
# which `dms_common.faults` answers with 503. 0 switches the statement limit
# off - the one-off `migrate` command does that, since a migration step may
# legitimately run longer (`migrate_cli`).
DEFAULT_CONNECT_TIMEOUT_SECONDS = 10
DEFAULT_COMMAND_TIMEOUT_SECONDS = 60


def timeout_settings() -> dict[str, float]:
    """asyncpg's `connect_args` from the environment (see above)."""
    args: dict[str, float] = {
        "timeout": _env_int("DMS_DB_CONNECT_TIMEOUT_SECONDS", DEFAULT_CONNECT_TIMEOUT_SECONDS)
        or DEFAULT_CONNECT_TIMEOUT_SECONDS
    }
    command = _env_int("DMS_DB_COMMAND_TIMEOUT_SECONDS", DEFAULT_COMMAND_TIMEOUT_SECONDS)
    if command:
        args["command_timeout"] = command
    return args


def build_engine(dsn: str, *, echo: bool = False) -> AsyncEngine:
    """Creates the async engine for a service.

    ``dsn`` must use the ``postgresql+asyncpg://`` driver (1a). The pool is
    sized by `pool_settings()` (P89-S4) - see the budget note above - and the
    connect and statement timeouts come from `timeout_settings()` (P106-S1).
    """
    engine = create_async_engine(
        dsn,
        echo=echo,
        pool_pre_ping=True,
        connect_args=timeout_settings(),
        **pool_settings(),
    )
    _live_engines.add(engine)
    return engine


def live_engines() -> list[AsyncEngine]:
    return list(_live_engines)
