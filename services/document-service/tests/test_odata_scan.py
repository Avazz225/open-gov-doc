"""`POST /odata/scan` (P105-S34, ADR 0287 Decision 5): integration-service's
filtered, sorted, paged read of documents. Services only; trashed and
quarantined documents never appear; attribute values are cast safely."""

from datetime import UTC, datetime

from document_service import repository
from document_service.main import app
from document_service.models import RecordsQuarantine
from fastapi.testclient import TestClient

SERVICE = {"X-DMS-Principal": "integration-service"}


async def _doc(session, document_id, title, attributes, folder_id="akte-1"):
    await repository.create_document(
        session,
        document_id=document_id,
        title=title,
        filename="x.pdf",
        content_type="application/pdf",
        size_bytes=1,
        checksum_sha256="abc",
        storage_object_key=f"documents/{document_id}/abc",
        folder_id=folder_id,
        object_type_id=7,
        attributes=attributes,
        created_by="alice",
    )


def _ref(key, kind):
    return {"ref": key, "type": kind}


def _lit(value, kind):
    return {"lit": value, "type": kind}


async def test_scan_filters_sorts_pages_and_hides(session):
    await _doc(session, "d-1", "Bauantrag Müller", {"Eingang": "2026-11-20", "Gebühr": "150"})
    await _doc(session, "d-2", "Bauantrag Schulz", {"Eingang": "2026-12-01", "Gebühr": 238.0})
    await _doc(session, "d-3", "Bauantrag kaputt", {"Eingang": "kein Datum", "Gebühr": "x"})
    await _doc(session, "d-4", "Gelöscht", {}, folder_id="akte-1")
    await _doc(session, "d-5", "Gesperrt", {}, folder_id="akte-1")
    await session.flush()
    trashed = await repository.get_document(session, "d-4")
    trashed.deleted_at = datetime.now(UTC)
    session.add(
        RecordsQuarantine(document_id="d-5", reason="Prüfung", set_by="x", set_at=datetime.now(UTC))
    )
    await session.commit()

    with TestClient(app) as client:
        assert (
            client.post("/odata/scan", json={}, headers={"X-DMS-Principal": "anna"}).status_code
            == 403
        )
        everything = client.post("/odata/scan", json={}, headers=SERVICE).json()
        assert [r["id"] for r in everything["rows"]] == ["d-1", "d-2", "d-3"]
        assert everything["rows"][0]["attributes"]["Gebühr"] == "150"

        # Typed attributes: "kein Datum" and "x" count as null, not as an error.
        tree = {
            "op": "and",
            "args": [
                {"op": "ge", "args": [_ref("attr:Eingang", "date"), _lit("2026-11-01", "date")]},
                {"op": "gt", "args": [_ref("attr:Gebühr", "decimal"), _lit("100", "decimal")]},
            ],
        }
        typed = client.post(
            "/odata/scan",
            json={
                "filter": tree,
                "orderby": [{"ref": "attr:Gebühr", "type": "decimal", "desc": True}],
            },
            headers=SERVICE,
        ).json()
        assert [r["id"] for r in typed["rows"]] == ["d-2", "d-1"]

        # not(...) is two-valued: the invalid date counts as "not before".
        negated = client.post(
            "/odata/scan",
            json={
                "filter": {
                    "op": "not",
                    "args": [
                        {
                            "op": "lt",
                            "args": [_ref("attr:Eingang", "date"), _lit("2026-12-01", "date")],
                        }
                    ],
                }
            },
            headers=SERVICE,
        ).json()
        assert [r["id"] for r in negated["rows"]] == ["d-2", "d-3"]

        page = client.post("/odata/scan", json={"limit": 2}, headers=SERVICE).json()
        assert len(page["rows"]) == 2 and page["more"] is True
        rest = client.post("/odata/scan", json={"limit": 2, "offset": 2}, headers=SERVICE).json()
        assert [r["id"] for r in rest["rows"]] == ["d-3"] and rest["more"] is False

        contains = client.post(
            "/odata/scan",
            json={
                "filter": {
                    "fn": "contains",
                    "args": [_ref("title", "string"), _lit("Schulz", "string")],
                }
            },
            headers=SERVICE,
        ).json()
        assert [r["id"] for r in contains["rows"]] == ["d-2"]

        # Only the owner's own keys.
        refused = client.post(
            "/odata/scan",
            json={
                "filter": {"op": "eq", "args": [_ref("deleted_by", "string"), _lit("x", "string")]}
            },
            headers=SERVICE,
        )
        assert refused.status_code == 422
