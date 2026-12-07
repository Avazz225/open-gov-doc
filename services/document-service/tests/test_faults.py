"""A database that times out answers 503, not 500 (P106-S1, ADR 0290): the
shared handler of `dms_common.faults`, seen through document-service. In the
kind rehearsal (P105-S64) its reorganisation calls failed with 500 while the
database failed over."""

from document_service.main import app, get_session
from fastapi.testclient import TestClient


async def _timeout():
    raise TimeoutError()
    yield  # pragma: no cover - makes this a generator dependency


def test_a_database_timeout_is_503():
    with TestClient(app, raise_server_exceptions=False) as client:
        app.dependency_overrides[get_session] = _timeout
        try:
            response = client.get("/documents", headers={"X-DMS-Principal": "alice"})
        finally:
            app.dependency_overrides.pop(get_session, None)
        assert response.status_code == 503
        assert response.headers["Retry-After"] == "5"
