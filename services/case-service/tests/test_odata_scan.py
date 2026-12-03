"""`POST /odata/scan` (P105-S34, ADR 0287 Decision 5): cases for
integration-service's OData endpoint. Services only; destroyed cases don't
appear."""

from datetime import UTC, datetime

from case_service.main import app
from case_service.models import Case
from fastapi.testclient import TestClient

SERVICE = {"X-DMS-Principal": "integration-service"}


def _case(case_id, name, status="open", destroyed=False, number=None):
    now = datetime.now(UTC)
    return Case(
        id=case_id,
        name=name,
        status=status,
        process_definition_id=1,
        created_by="alice",
        created_at=now,
        vorgangsnummer=number,
        attributes={},
        destroyed_at=now if destroyed else None,
    )


async def test_scan_filters_status_and_hides_destroyed(session):
    session.add_all(
        [
            _case("c-1", "Baugenehmigung", number="V-2026-1"),
            _case("c-2", "Widerspruch", status="closed", number="V-2026-2"),
            _case("c-3", "Vernichtet", destroyed=True),
        ]
    )
    await session.commit()
    with TestClient(app) as client:
        assert (
            client.post("/odata/scan", json={}, headers={"X-DMS-Principal": "x"}).status_code == 403
        )
        everything = client.post("/odata/scan", json={}, headers=SERVICE).json()["rows"]
        assert [r["id"] for r in everything] == ["c-1", "c-2"]
        closed = client.post(
            "/odata/scan",
            json={
                "filter": {
                    "fn": "startswith",
                    "args": [
                        {"ref": "vorgangsnummer", "type": "string"},
                        {"lit": "V-2026", "type": "string"},
                    ],
                },
                "orderby": [{"ref": "status", "type": "string", "desc": False}],
            },
            headers=SERVICE,
        ).json()["rows"]
        assert [(r["id"], r["status"]) for r in closed] == [("c-2", "closed"), ("c-1", "open")]
