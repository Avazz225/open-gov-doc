"""`POST /odata/scan` (P105-S34, ADR 0287 Decision 5): folders for
integration-service's OData endpoint. Services only; neither trashed folders
nor the root appear."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from folder_service.main import app
from folder_service.models import Folder

SERVICE = {"X-DMS-Principal": "integration-service"}


def _folder(folder_id, name, attributes=None, deleted=False, object_type_id=None):
    now = datetime.now(UTC)
    return Folder(
        id=folder_id,
        name=name,
        parent_id="root",
        object_type_id=object_type_id,
        attributes=attributes or {},
        created_by="alice",
        created_at=now,
        updated_at=now,
        deleted_at=now if deleted else None,
    )


async def test_scan_filters_by_type_and_attributes(session):
    session.add_all(
        [
            _folder("odata-a", "Akte A", {"Bereich": "Bauaufsicht"}, object_type_id=3),
            _folder("odata-b", "Akte B", {"Bereich": "Ordnungsamt"}, object_type_id=3),
            _folder("odata-c", "Akte C", object_type_id=4),
            _folder("odata-x", "Weg", deleted=True),
        ]
    )
    await session.commit()
    with TestClient(app) as client:
        assert (
            client.post("/odata/scan", json={}, headers={"X-DMS-Principal": "x"}).status_code == 403
        )
        ids = [
            r["id"]
            for r in client.post("/odata/scan", json={"limit": 2000}, headers=SERVICE).json()[
                "rows"
            ]
        ]
        assert {"odata-a", "odata-b", "odata-c"} <= set(ids)
        assert "odata-x" not in ids and "root" not in ids

        typed = client.post(
            "/odata/scan",
            json={
                "object_type_id": 3,
                "filter": {
                    "op": "eq",
                    "args": [
                        {"ref": "attr:Bereich", "type": "string"},
                        {"lit": "Bauaufsicht", "type": "string"},
                    ],
                },
            },
            headers=SERVICE,
        ).json()
        assert [r["id"] for r in typed["rows"]] == ["odata-a"]
        assert typed["rows"][0]["parent_id"] == "root"
