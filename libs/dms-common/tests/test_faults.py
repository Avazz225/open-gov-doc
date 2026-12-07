"""Transient faults answer 503 with Retry-After, real errors stay 500
(P106-S1, ADR 0290). The exceptions are the ones measured against
PostgreSQL and httpx (see `dms_common.faults`)."""

from __future__ import annotations

import httpx
import pytest
from dms_common.faults import RETRY_AFTER_SECONDS, is_transient_db_error, register_fault_handlers
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import DBAPIError, ProgrammingError


class _Orig(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


def _db_error(sqlstate: str = "", invalidated: bool = False, cls=DBAPIError) -> DBAPIError:
    return cls("SELECT 1", {}, _Orig(sqlstate), connection_invalidated=invalidated)


_REQUEST = httpx.Request("GET", "http://permission-service:8000/check")

FAULTS = {
    "refused": ConnectionRefusedError("refused"),
    "timeout": TimeoutError(),
    "read-timeout": httpx.ReadTimeout("slow", request=_REQUEST),
    "connect-error": httpx.ConnectError("refused", request=_REQUEST),
    "upstream-503": httpx.HTTPStatusError(
        "503", request=_REQUEST, response=httpx.Response(503, request=_REQUEST)
    ),
    "invalidated": _db_error(invalidated=True),
    "read-only": _db_error("25006", cls=ProgrammingError),
    "admin-shutdown": _db_error("57P01"),
    "connection-failure": _db_error("08006"),
}
REAL_ERRORS = {
    "division-by-zero": _db_error("22012"),
    "syntax": _db_error("42601", cls=ProgrammingError),
    "upstream-404": httpx.HTTPStatusError(
        "404", request=_REQUEST, response=httpx.Response(404, request=_REQUEST)
    ),
    "upstream-500": httpx.HTTPStatusError(
        "500", request=_REQUEST, response=httpx.Response(500, request=_REQUEST)
    ),
    "bug": ValueError("a bug"),
}


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    register_fault_handlers(app)
    errors = {**FAULTS, **REAL_ERRORS}

    @app.get("/raise/{name}")
    async def boom(name: str):
        raise errors[name]

    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("name", sorted(FAULTS))
def test_transient_faults_answer_503_with_retry_after(client, name):
    response = client.get(f"/raise/{name}")
    assert response.status_code == 503, name
    assert response.headers["Retry-After"] == str(RETRY_AFTER_SECONDS)
    assert "erneut versuchen" in response.json()["detail"]


@pytest.mark.parametrize("name", sorted(REAL_ERRORS))
def test_real_errors_stay_500(client, name):
    assert client.get(f"/raise/{name}").status_code == 500, name


def test_transient_db_error_classification():
    assert is_transient_db_error(_db_error(invalidated=True))
    assert is_transient_db_error(_db_error("08001"))
    assert is_transient_db_error(_db_error("57P03"))
    assert not is_transient_db_error(_db_error("23505"))  # unique violation: the caller's error
    assert not is_transient_db_error(_db_error())


def test_a_service_handler_registered_later_wins():
    app = FastAPI()
    register_fault_handlers(app)

    @app.exception_handler(httpx.HTTPStatusError)
    async def own(request, exc):
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=418, content={})

    @app.get("/x")
    async def x():
        raise REAL_ERRORS["upstream-404"]

    assert TestClient(app, raise_server_exceptions=False).get("/x").status_code == 418


def test_setup_observability_registers_the_handlers(monkeypatch):
    from dms_common.otel import setup_observability
    from dms_common.settings import BaseServiceSettings

    monkeypatch.setenv("DMS_SERVICE_NAME", "probe-service")
    app = FastAPI()
    setup_observability(app, BaseServiceSettings())

    @app.get("/x")
    async def x():
        raise TimeoutError()

    assert TestClient(app, raise_server_exceptions=False).get("/x").status_code == 503
