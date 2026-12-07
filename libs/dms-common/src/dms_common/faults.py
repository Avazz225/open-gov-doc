"""Transient faults answer 503, not 500 (P106-S1, ADR 0290).

Found in the kind rehearsal (P105-S64): while the database failed over, a
permission check that timed out and a write on a lost connection both reached
the client as `500 Internal Server Error` - "something is broken" - although
they meant "try again in a moment". 96 permission-client calls in 28 services
let httpx's transport errors through, and no service mapped a lost database
connection at all.

`register_fault_handlers(app)` - called by `setup_observability`, so every
service gets it - answers these with `503 Service Unavailable` and
`Retry-After`, which callers (reorg-service's items, curl in the CronJobs,
the gateway's clients) treat as retryable:

- **upstream calls:** any `httpx.TransportError` (connect, read and write
  timeouts, refused or dropped connections, protocol errors), and an
  `httpx.HTTPStatusError` whose upstream itself answered 502, 503 or 504;
- **the database:** what asyncpg and SQLAlchemy raise when the server can't be
  reached or goes away. Measured against PostgreSQL: a refused connection
  arrives as a bare `ConnectionRefusedError`, a connect or command timeout as
  a bare `TimeoutError`, a terminated backend as `DBAPIError` with
  `connection_invalidated`. A demoted primary refuses writes with SQLSTATE
  25006 (read-only transaction); class 08 (connection exception) and
  57P01-57P03 (shutdown, cannot connect now) are the server's own words for
  the same.

Everything else keeps its 500: a `DBAPIError` with another SQLSTATE (a bug or
bad data), an upstream's 4xx or 500. Handlers a service registers itself
after `setup_observability` (cmis-connector's for `HTTPStatusError`) take
precedence, since Starlette keeps one handler per exception class.

Nothing is retried here: a write isn't idempotent in general, so the decision
stays with the caller.
"""

from __future__ import annotations

import logging

from starlette.requests import Request
from starlette.responses import JSONResponse

logger = logging.getLogger("dms.faults")

RETRY_AFTER_SECONDS = 5
DETAIL = "Vorübergehend nicht verfügbar - bitte gleich erneut versuchen"

# PostgreSQL SQLSTATEs that mean "the server can't take this right now".
_TRANSIENT_SQLSTATE_PREFIXES = ("08",)  # connection exception
_TRANSIENT_SQLSTATES = frozenset({"25006", "57P01", "57P02", "57P03"})
_UPSTREAM_UNAVAILABLE = frozenset({502, 503, 504})


def _unavailable(request: Request, kind: str, exc: BaseException, target: str = "") -> JSONResponse:
    logger.warning(
        "transient_fault",
        extra={
            "fault": kind,
            "error": type(exc).__name__,
            "target": target,
            "path": request.url.path,
        },
    )
    return JSONResponse(
        status_code=503,
        content={"detail": DETAIL},
        headers={"Retry-After": str(RETRY_AFTER_SECONDS)},
    )


def is_transient_db_error(exc: BaseException) -> bool:
    """Whether a SQLAlchemy `DBAPIError` means the database is (briefly)
    unavailable rather than that the statement or data is wrong."""
    if getattr(exc, "connection_invalidated", False):
        return True
    state = getattr(getattr(exc, "orig", None), "sqlstate", None) or ""
    return state in _TRANSIENT_SQLSTATES or state.startswith(_TRANSIENT_SQLSTATE_PREFIXES)


def register_fault_handlers(app) -> None:
    """Adds the handlers to a FastAPI/Starlette app (idempotent per class)."""

    async def network(request: Request, exc: Exception):
        # A refused connection or a timeout: the database (asyncpg raises
        # these bare) or anything else this request was waiting on.
        return _unavailable(request, "connection", exc)

    app.add_exception_handler(ConnectionError, network)
    app.add_exception_handler(TimeoutError, network)

    try:
        import httpx
    except ImportError:  # pragma: no cover - every service has httpx
        httpx = None
    if httpx is not None:

        async def upstream(request: Request, exc: Exception):
            try:
                host = exc.request.url.host
            except RuntimeError:  # an error raised without its request
                host = ""
            return _unavailable(request, "upstream", exc, host)

        async def upstream_status(request: Request, exc: Exception):
            status = exc.response.status_code
            if status not in _UPSTREAM_UNAVAILABLE:
                raise exc  # a real error upstream: stays a 500
            return _unavailable(request, f"upstream_{status}", exc, exc.request.url.host)

        app.add_exception_handler(httpx.TransportError, upstream)
        app.add_exception_handler(httpx.HTTPStatusError, upstream_status)

    try:
        from sqlalchemy.exc import DBAPIError
    except ImportError:  # gateway-, config-service and the connectors have no database
        return

    async def database(request: Request, exc: Exception):
        if not is_transient_db_error(exc):
            raise exc
        state = getattr(getattr(exc, "orig", None), "sqlstate", None) or ""
        return _unavailable(request, "database", exc, state)

    app.add_exception_handler(DBAPIError, database)


__all__ = ["DETAIL", "RETRY_AFTER_SECONDS", "is_transient_db_error", "register_fault_handlers"]
