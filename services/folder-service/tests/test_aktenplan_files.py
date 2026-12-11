"""Files at Aktenplan units (P109-S6, ADR 0293 Decision 5): only at a leaf
unit of the released plan that isn't stillgelegt; the unit's retention and
Aussonderungsart are inherited, the Aktenzeichen counts per unit and year;
a folder type can require a unit."""

import os
import uuid
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from folder_service.main import app
from folder_service.settings import Settings

OBJECT_TYPE_SERVICE_URL = Settings().object_type_service_base_url
PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
CONFIG = {"X-DMS-Principal": "folder-service-test-object-config-admin"}
AKTENPLAN_ADMIN = "folder-service-test-aktenplan-admin"


@pytest.fixture(scope="module", autouse=True)
def _grant_aktenplan_role():
    roles = httpx.get(f"{PERMISSION_SERVICE_URL}/roles", timeout=30).json()
    role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-aktenplan")
    existing = httpx.get(f"{PERMISSION_SERVICE_URL}/role-assignments",
                         params={"principal_id": AKTENPLAN_ADMIN}, timeout=30).json()  # fmt: skip
    if not any(a["role_id"] == role_id for a in existing):
        httpx.post(
            f"{PERMISSION_SERVICE_URL}/role-assignments",
            json={"principal_type": "user", "principal_id": AKTENPLAN_ADMIN, "role_id": role_id,
                  "resource_id": "root"},
            timeout=30,
        ).raise_for_status()  # fmt: skip


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "alice"}) as c:
        yield c


@pytest.fixture
def plan():
    """A released plan with a leaf unit (V, 7 years), a group and a
    stillgelegt unit, by unique Kennzeichen; added into the dev plan."""
    top = f"F{uuid.uuid4().hex[:6]}"
    admin = {"X-DMS-Principal": AKTENPLAN_ADMIN}
    with httpx.Client(base_url=OBJECT_TYPE_SERVICE_URL, timeout=30, headers=admin) as oc:
        units = [
            {"kennzeichen": top, "title": "Gruppe"},
            {"kennzeichen": f"{top}.1", "title": "Bauanträge", "parent_kennzeichen": top,
             "aussonderungsart": "V", "retention_years": 7},
            {"kennzeichen": f"{top}.9", "title": "Alt", "parent_kennzeichen": top,
             "stillgelegt": True},
        ]  # fmt: skip
        oc.post("/aktenplan/draft/package-import", json={"units": units}).raise_for_status()
        oc.post("/aktenplan/draft/release").raise_for_status()
        released = {u["kennzeichen"]: u for u in oc.get("/aktenplan/released/units").json()}
    return {k[len(top) :] or "group": v for k, v in released.items() if k.startswith(top)} | {
        "top": top
    }


@pytest.fixture
def akte_type():
    with httpx.Client(base_url=OBJECT_TYPE_SERVICE_URL, timeout=10, headers=CONFIG) as oc:
        response = oc.post(
            "/object-types",
            json={"name": f"Sachakte-{uuid.uuid4().hex[:6]}", "applies_to": "folder",
                  "requires_aktenplan_unit": True, "default_retention_days": 30,
                  "kennzeichen_format": "{Aktenplankennzeichen}-{YYYY}/{Laufende_Nummer}"},
        )  # fmt: skip
        response.raise_for_status()
        yield response.json()
        oc.delete(f"/object-types/{response.json()['id']}")


def _create(client, akte_type, unit_id=None):
    return client.post(
        "/folders",
        json={"name": "Bauantrag Musterstraße 1", "object_type_id": akte_type["id"],
              "aktenplan_unit_id": unit_id},
    )  # fmt: skip


def test_a_file_at_a_leaf_unit_inherits_and_gets_its_aktenzeichen(client, plan, akte_type):
    leaf = plan[".1"]
    created = _create(client, akte_type, leaf["unit_id"])
    assert created.status_code == 201, created.text
    folder = created.json()
    year = datetime.now(UTC).year
    assert folder["kennzeichen"] == f"{plan['top']}.1-{year}/001"
    assert (folder["aktenplan_unit_id"], folder["aussonderungsart"]) == (leaf["unit_id"], "V")
    # The unit's 7 years replace the type's 30 days.
    until = datetime.fromisoformat(folder["retention_until"])
    assert until.year == year + 7
    second = _create(client, akte_type, leaf["unit_id"]).json()
    assert second["kennzeichen"].endswith("/002")
    tree = client.get(f"/folders/{folder['id']}").json()
    assert tree["kennzeichen"] == folder["kennzeichen"]


def test_a_file_needs_a_leaf_unit_that_is_not_stillgelegt(client, plan, akte_type):
    missing = _create(client, akte_type)
    assert missing.status_code == 422 and "verlangt eine Aktenplaneinheit" in missing.text
    group = _create(client, akte_type, plan["group"]["unit_id"])
    assert group.status_code == 422 and "Betreffseinheit" in group.text
    closed = _create(client, akte_type, plan[".9"]["unit_id"])
    assert closed.status_code == 422 and "stillgelegt" in closed.text
    unknown = _create(client, akte_type, str(uuid.uuid4()))
    assert unknown.status_code == 422
