"""A lost database connection answers 503, not 500 (P106-S1, ADR 0290):
the shared handler of `dms_common.faults`, seen through folder-service."""

import httpx
from fastapi.testclient import TestClient
from folder_service.main import app, get_session
from sqlalchemy.exc import DBAPIError


async def _lost_connection():
    raise DBAPIError("SELECT 1", {}, Exception("terminated"), connection_invalidated=True)
    yield  # pragma: no cover - makes this a generator dependency


async def _refused():
    raise ConnectionRefusedError("database down")
    yield  # pragma: no cover


def test_a_lost_or_refused_database_connection_is_503():
    with TestClient(app, raise_server_exceptions=False) as client:
        for broken in (_lost_connection, _refused):
            app.dependency_overrides[get_session] = broken
            try:
                response = client.get("/folders/root", headers={"X-DMS-Principal": "alice"})
            finally:
                app.dependency_overrides.pop(get_session, None)
            assert response.status_code == 503, broken.__name__
            assert response.headers["Retry-After"] == "5"


def test_a_permission_check_that_cannot_connect_is_503(monkeypatch):
    with TestClient(app, raise_server_exceptions=False) as client:

        async def refused(*args, **kwargs):
            raise httpx.ConnectError("refused", request=httpx.Request("GET", "http://p/check"))

        monkeypatch.setattr(app.state.permission_client, "check", refused)
        monkeypatch.setattr(app.state.permission_client, "has_permission", refused)
        monkeypatch.setattr(app.state.permission_client, "check_batch", refused)
        response = client.get("/folders/root", headers={"X-DMS-Principal": "alice"})
        assert response.status_code == 503
