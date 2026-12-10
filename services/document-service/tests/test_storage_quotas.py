"""Storage quotas on filing areas (P102-S7, ADR 0278): set on a folder
directly below the root, counting every stored version below it (trash
included); a user's upload, new version or move that would exceed it is
refused (507), a service's version goes through and counts."""

import os
import uuid

import httpx
import pytest
from document_service import quotas
from document_service.main import app
from fastapi.testclient import TestClient

PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
FOLDER_SERVICE_URL = os.environ.get("TEST_FOLDER_SERVICE_URL", "http://localhost:8008")
ADMIN = "document-service-test-storage-admin"


@pytest.fixture(scope="module", autouse=True)
def _storage_admin():
    roles = httpx.get(f"{PERMISSION_SERVICE_URL}/roles", timeout=30).json()
    role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-storage")
    existing = httpx.get(
        f"{PERMISSION_SERVICE_URL}/role-assignments", params={"principal_id": ADMIN}, timeout=30
    ).json()
    if not any(a["role_id"] == role_id for a in existing):
        httpx.post(
            f"{PERMISSION_SERVICE_URL}/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": ADMIN,
                "role_id": role_id,
                "resource_id": "root",
            },
            timeout=30,
        ).raise_for_status()


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "alice"}) as c:
        yield c


def _folder(name: str, parent: str | None = None) -> str:
    body = {"name": name, "created_by": "alice"}
    if parent:
        body["parent_id"] = parent
    response = httpx.post(
        f"{FOLDER_SERVICE_URL}/folders",
        json=body,
        headers={"X-DMS-Principal": "alice"},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["id"]


def _area() -> tuple[str, str]:
    area = _folder(f"Kontingent-{uuid.uuid4().hex[:6]}")
    return area, _folder("Akten", area)


def _upload(client, folder_id, size, *, principal="alice"):
    return client.post(
        "/documents",
        data={"title": "Datei", "created_by": principal, "folder_id": folder_id},
        files={"file": ("d.txt", b"x" * size, "text/plain")},
        headers={"X-DMS-Principal": principal},
    )


def _set(client, folder_id, limit, warn=80):
    return client.put(
        f"/storage-quotas/{folder_id}",
        json={"limit_bytes": limit, "warn_percent": warn},
        headers={"X-DMS-Principal": ADMIN},
    )


def test_levels_and_sizes():
    assert quotas.level(79, 100, 80) == 0
    assert quotas.level(80, 100, 80) == 1
    assert quotas.level(100, 100, 80) == 2
    assert quotas.percent(1, 3) == 33.3
    assert quotas.format_bytes(10 * 1024**3) == "10 GB"
    assert quotas.format_bytes(int(9.8 * 1024**3)) == "9,8 GB"
    assert quotas.format_bytes(512) == "512 B"


def test_only_an_admin_sets_quotas_and_only_on_a_filing_area(client):
    area, sub = _area()
    refused = client.put(f"/storage-quotas/{area}", json={"limit_bytes": 1000})
    assert refused.status_code == 403
    nested = _set(client, sub, 1000)
    assert nested.status_code == 422 and "Ablagebereich" in nested.json()["detail"]
    assert _set(client, area, 1000, warn=40).status_code == 422  # at least 50 %


def test_usage_warning_and_full(client):
    area, sub = _area()
    assert _upload(client, sub, 300).status_code == 201
    quota = _set(client, area, 1000).json()
    assert quota["used_bytes"] == 300 and quota["level"] == 0
    assert quota["label"].startswith("Kontingent-")

    assert _upload(client, sub, 550).status_code == 201  # 850 of 1000: warning
    seen = client.get(f"/storage-quotas/for-folder/{sub}").json()
    assert seen["used_bytes"] == 850 and seen["level"] == 1 and seen["percent"] == 85.0

    # Not full yet, but this file doesn't fit: said as such.
    no_room = _upload(client, sub, 200)
    assert no_room.status_code == 507
    assert "nicht genug Platz" in no_room.json()["detail"]
    assert "frei sind 150 B, gebraucht werden 200 B" in no_room.json()["detail"]

    # A service's version (OCR text layer, signature) goes through and counts.
    document = _upload(client, sub, 10).json()
    version = client.post(
        f"/documents/{document['id']}/versions",
        data={"expected_base_version_number": 1},
        files={"file": ("d.txt", b"y" * 300, "text/plain")},
        headers={"X-DMS-Principal": "system:ocr-service"},
    )
    assert version.status_code == 201, version.text
    after = client.get(f"/storage-quotas/for-folder/{sub}").json()
    assert after["used_bytes"] == 1160 and after["level"] == 2
    # ... a user's new version doesn't.
    refused = client.post(
        f"/documents/{document['id']}/versions",
        data={"expected_base_version_number": 2},
        files={"file": ("d.txt", b"z", "text/plain")},
        headers={"X-DMS-Principal": "alice"},
    )
    assert refused.status_code == 507 and "ist voll" in refused.json()["detail"]

    # Trash still occupies storage; the recount agrees with the running total.
    client.post(f"/documents/{document['id']}/trash", json={}, headers={"X-DMS-Principal": "alice"})
    refreshed = client.post("/storage-quotas/refresh", headers={"X-DMS-Principal": ADMIN}).json()
    mine = next(q for q in refreshed if q["folder_id"] == area)
    assert mine["used_bytes"] == 1160

    metrics = client.get("/metrics").text
    assert f'storage_quota_level{{area="{mine["label"]}"}} 2.0' in metrics


def test_a_move_into_a_full_area_is_refused_and_counted_otherwise(client):
    full_area, full_sub = _area()
    roomy_area, roomy_sub = _area()
    _set(client, full_area, 100)
    _set(client, roomy_area, 10_000)
    document = _upload(client, roomy_sub, 400).json()
    moved = client.patch(f"/documents/{document['id']}", json={"folder_id": full_sub})
    assert moved.status_code == 507
    other = _folder("Woanders")  # an area without a quota
    assert (
        client.patch(f"/documents/{document['id']}", json={"folder_id": other}).status_code == 200
    )
    assert client.get(f"/storage-quotas/for-folder/{roomy_sub}").json()["used_bytes"] == 0
    back = client.patch(f"/documents/{document['id']}", json={"folder_id": roomy_sub})
    assert back.status_code == 200
    assert client.get(f"/storage-quotas/for-folder/{roomy_sub}").json()["used_bytes"] == 400


def test_areas_list_and_removing_a_quota(client):
    area, sub = _area()
    _set(client, area, 5000)
    areas = client.get("/storage-quotas/areas", headers={"X-DMS-Principal": ADMIN}).json()
    mine = next(a for a in areas if a["folder_id"] == area)
    assert mine["quota"]["limit_bytes"] == 5000
    assert any(a["quota"] is None for a in areas)
    assert (
        client.delete(f"/storage-quotas/{area}", headers={"X-DMS-Principal": ADMIN}).status_code
        == 204
    )
    assert client.get(f"/storage-quotas/for-folder/{sub}").json() is None
    assert _upload(client, sub, 10_000).status_code == 201


def test_a_folder_moving_areas_is_checked_and_counted(client):
    """P107-S2 (ADR 0291): folder-service asks before a folder subtree changes
    area and reports after it; only services may ask."""
    full_area, _ = _area()
    roomy_area, roomy_sub = _area()
    _set(client, full_area, 100)
    _set(client, roomy_area, 10_000)
    _upload(client, roomy_sub, 400)
    body = {"folder_ids": [roomy_sub], "source_area_id": roomy_area, "actor": "alice"}
    service = {"X-DMS-Principal": "folder-service"}

    assert client.post("/storage-quotas/folder-move", json=body).status_code == 403
    refused = client.post(
        "/storage-quotas/folder-move",
        json={**body, "target_area_id": full_area},
        headers=service,
    )
    assert refused.status_code == 507 and "nicht genug Platz" in refused.json()["detail"]
    # A service's move goes through, as with versions.
    as_service = client.post(
        "/storage-quotas/folder-move",
        json={**body, "target_area_id": full_area, "actor": "system:reorg"},
        headers=service,
    )
    assert as_service.json() == {"moved_bytes": 400}

    # Out to the root (a new area without a quota): allowed, and counted.
    checked = client.post("/storage-quotas/folder-move", json=body, headers=service)
    assert checked.json() == {"moved_bytes": 400}
    client.post("/storage-quotas/folder-move", json={**body, "apply": True}, headers=service)
    assert client.get(f"/storage-quotas/for-folder/{roomy_area}").json()["used_bytes"] == 0
