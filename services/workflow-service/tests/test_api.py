import os
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from dms_eventbus_client import Event
from fastapi.testclient import TestClient
from workflow_service import main
from workflow_service.main import app

PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
# Delegation scope resolution (4.4a, P32-S2, ADR 0130) - `document-service`/
# `object-type-service` round trips are real (no mocking); the
# `case-service` path is monkeypatched at `app.state.case_client.get_case`
# instead (see the object-type-scope tests below for why a real `POST
# /cases` call is structurally incompatible with this test suite).
DOCUMENT_SERVICE_URL = os.environ.get("TEST_DOCUMENT_SERVICE_URL", "http://localhost:8006")
OBJECT_TYPE_SERVICE_URL = os.environ.get("TEST_OBJECT_TYPE_SERVICE_URL", "http://localhost:8007")


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "workflow-service-tests"}) as c:
        yield c


def _create_delegation(
    *,
    deputy_principal_id: str,
    delegator_principal_id: str,
    process_definition_id: int | None = None,
    object_type_id: int | None = None,
    folder_resource_id: str | None = None,
) -> dict:
    """Stellvertretung bei Abwesenheit (4.4a, P14-S11) - echter Aufruf gegen
    den laufenden permission-service (kein Mocking, gleiches Prinzip wie
    `_grant_config_admin_permission` in conftest.py). `object_type_id`/
    `folder_resource_id` since P32-S2 (ADR 0130) - previously dead scope
    dimensions, now actually resolvable/enforceable at task completion."""
    now = datetime.now(UTC)
    body = {
        "deputy_principal_id": deputy_principal_id,
        "starts_at": (now - timedelta(hours=1)).isoformat(),
        "ends_at": (now + timedelta(days=1)).isoformat(),
    }
    if process_definition_id is not None:
        body["scope_process_definition_ids"] = [process_definition_id]
    if object_type_id is not None:
        body["scope_object_type_ids"] = [object_type_id]
    if folder_resource_id is not None:
        body["scope_folder_resource_ids"] = [folder_resource_id]
    response = httpx.post(
        f"{PERMISSION_SERVICE_URL}/delegations",
        json=body,
        headers={"X-DMS-Principal": delegator_principal_id},
        timeout=30.0,
    )
    response.raise_for_status()
    return response.json()


def _create_object_type(*, applies_to: str = "folder") -> int:
    """Delegation scope resolution (P32-S2) - `case-service`'s `POST /cases`
    validates a supplied `object_type_id` against a REAL object type via
    `object_type_client.validate` (no FK, but a live HTTP check), so a
    made-up integer would 400 - a minimal, unconstrained type is enough."""
    response = httpx.post(
        f"{OBJECT_TYPE_SERVICE_URL}/object-types",
        json={"name": f"wf-delegation-scope-test-{uuid.uuid4().hex[:8]}", "applies_to": applies_to},
        timeout=30.0,
        # Post-Roadmap Phase 38 Session 3: `POST /object-types` now
        # requires `admin.object_config` - reuses this file's own
        # `CONFIG_ADMIN_PRINCIPAL_ID` (conftest.py, already granted
        # `domain-admin-config` for process-definition uploads).
        headers={"X-DMS-Principal": "workflow-test-config-admin"},
    )
    response.raise_for_status()
    return response.json()["id"]


def _create_document(*, folder_id: str = "root") -> dict:
    """Delegation scope resolution (P32-S2) - fallback document-service
    path for `_resolve_business_key_scope`, and (since P66-S2) also the
    real document any `business_key`-validated `POST /instances` call in
    this file needs to resolve against. `folder_id` defaults to `"root"`,
    already a registered permission-service resource - no extra
    folder-service setup needed."""
    response = httpx.post(
        f"{DOCUMENT_SERVICE_URL}/documents",
        data={"title": "wf-delegation-scope-test", "created_by": "alice", "folder_id": folder_id},
        files={"file": ("test.txt", b"delegation scope test content", "text/plain")},
        headers={"X-DMS-Principal": "workflow-service-tests"},
        timeout=30.0,
    )
    response.raise_for_status()
    return response.json()


def _create_supervisor_assignment(
    *, principal_id: str, supervisor_principal_id: str, users_admin_headers: dict[str, str]
) -> dict:
    """Org-hierarchy foundation (P31-S9) - echter Aufruf gegen den laufenden
    permission-service, gleiches Prinzip wie `_create_delegation`."""
    response = httpx.post(
        f"{PERMISSION_SERVICE_URL}/supervisor-assignments",
        json={"principal_id": principal_id, "supervisor_principal_id": supervisor_principal_id},
        headers=users_admin_headers,
        timeout=30.0,
    )
    response.raise_for_status()
    return response.json()


def _create_group_with_members(
    *, name: str, member_ids: list[str], users_admin_headers: dict[str, str]
) -> dict:
    """`is_org_unit: True` (Post-Roadmap Phase 35 Session 1, ADR 0143) - the
    only caller of this helper is the `grant_kind="org_unit"` test below,
    which needs its group to actually count as one; before ADR 0143 every
    group counted, so this wasn't yet a distinct concern when this helper
    was first written."""
    group = httpx.post(
        f"{PERMISSION_SERVICE_URL}/groups",
        json={"name": name, "is_org_unit": True},
        headers=users_admin_headers,
        timeout=30.0,
    ).json()
    for principal_id in member_ids:
        httpx.post(
            f"{PERMISSION_SERVICE_URL}/groups/{group['id']}/members",
            json={"principal_id": principal_id},
            headers=users_admin_headers,
            timeout=30.0,
        ).raise_for_status()
    return group


def _upload_definition(
    client, xml: str, *, name: str, headers: dict[str, str], process_id: str | None = None
):
    data = {"name": name}
    if process_id is not None:
        data["process_id"] = process_id
    files = {"bpmn_xml": ("process.bpmn", xml, "application/xml")}
    return client.post("/process-definitions", data=data, files=files, headers=headers)


def _delete_definition(client, definition_id: int, headers: dict[str, str]):
    return client.delete(f"/process-definitions/{definition_id}", headers=headers)


def _upload_dmn(client, xml: str, *, name: str, headers: dict[str, str]):
    data = {"name": name}
    files = {"dmn_xml": ("decision.dmn", xml, "application/xml")}
    return client.post("/dmn-definitions", data=data, files=files, headers=headers)


def _delete_dmn(client, dmn_definition_id: int, headers: dict[str, str]):
    return client.delete(f"/dmn-definitions/{dmn_definition_id}", headers=headers)


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["service"] == "workflow-service"


def test_create_process_definition_without_permission_is_forbidden(client, manual_task_bpmn):
    response = _upload_definition(client, manual_task_bpmn, name="Approval", headers={})
    assert response.status_code == 403


def test_create_and_get_process_definition(client, manual_task_bpmn, admin_headers):
    create_response = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    )
    assert create_response.status_code == 201
    definition_id = create_response.json()["id"]
    assert create_response.json()["bpmn_process_id"] == "Process_cozt5fu"

    get_response = client.get(f"/process-definitions/{definition_id}")
    assert get_response.status_code == 200
    assert "bpmn:definitions" in get_response.json()["bpmn_xml"]


def test_create_process_definition_with_approval_required_defers_creation(
    client, manual_task_bpmn, admin_headers, users_admin_headers
):
    """Post-Roadmap Phase 21 Session 4 (ADR 0087) - mit aktivierter
    Genehmigungspflicht wird NICHT sofort angelegt, echte Integration gegen
    den lokal laufenden permission-service (kein Mocking), gleiches Muster
    wie config-service's `test_import_with_approval_required_defers_execution`.
    Der Erfolgsfall (Default, keine Genehmigungspflicht konfiguriert) bleibt
    unverändert `201` + `ProcessDefinitionOut` - siehe die zahlreichen
    anderen Tests in dieser Datei, die `_upload_definition(...).json()["id"]`
    unverändert weiterverwenden."""
    httpx.put(
        f"{PERMISSION_SERVICE_URL}/approval-config/workflow.process_definition.import",
        json={"requires_approval": True},
        headers=users_admin_headers,
    )
    try:
        name = f"Approval-Pending-{uuid.uuid4().hex[:8]}"
        response = _upload_definition(client, manual_task_bpmn, name=name, headers=admin_headers)
        assert response.status_code == 202
        body = response.json()
        assert body["status"] == "pending_approval"
        assert body["result"] is None
        assert body["approval_request_id"] is not None

        # Keine sofortige Anlage - die Prozessfamilie existiert (noch) nicht.
        # Die tatsächliche Anwendung folgt asynchron über consumer.py, sobald
        # das Approval-Event eintrifft (siehe test_consumer.py).
        list_response = client.get("/process-definitions", params={"name": name})
        assert list_response.json() == []
    finally:
        httpx.put(
            f"{PERMISSION_SERVICE_URL}/approval-config/workflow.process_definition.import",
            json={"requires_approval": False},
            headers=users_admin_headers,
        )


def test_create_process_definition_with_existing_name_creates_next_version(
    client, manual_task_bpmn, admin_headers
):
    first = _upload_definition(client, manual_task_bpmn, name="Approval", headers=admin_headers)
    second = _upload_definition(client, manual_task_bpmn, name="Approval", headers=admin_headers)
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["version"] == 1
    assert second.json()["version"] == 2


def test_list_process_definitions_returns_only_latest_version_by_default(
    client, manual_task_bpmn, admin_headers
):
    _upload_definition(client, manual_task_bpmn, name="Approval", headers=admin_headers)
    _upload_definition(client, manual_task_bpmn, name="Approval", headers=admin_headers)
    response = client.get("/process-definitions")
    [approval] = [d for d in response.json() if d["name"] == "Approval"]
    assert approval["version"] == 2


def test_list_process_definitions_with_name_filter_returns_full_history(
    client, manual_task_bpmn, admin_headers
):
    _upload_definition(client, manual_task_bpmn, name="Approval", headers=admin_headers)
    _upload_definition(client, manual_task_bpmn, name="Approval", headers=admin_headers)
    response = client.get("/process-definitions", params={"name": "Approval"})
    assert [d["version"] for d in response.json()] == [2, 1]


def test_create_process_definition_invalid_bpmn_returns_422(client, admin_headers):
    response = client.post(
        "/process-definitions",
        data={"name": "Kaputt"},
        files={"bpmn_xml": ("process.bpmn", "not valid xml", "application/xml")},
        headers=admin_headers,
    )
    assert response.status_code == 422


def test_get_unknown_process_definition_returns_404(client):
    response = client.get("/process-definitions/999999")
    assert response.status_code == 404


def test_list_process_definitions(client, manual_task_bpmn, admin_headers):
    _upload_definition(client, manual_task_bpmn, name="Approval", headers=admin_headers)
    response = client.get("/process-definitions")
    assert response.status_code == 200
    assert any(d["name"] == "Approval" for d in response.json())


def test_delete_process_definition_without_permission_is_forbidden(
    client, manual_task_bpmn, admin_headers
):
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]

    response = _delete_definition(client, definition_id, headers={})

    assert response.status_code == 403


def test_delete_process_definition_with_instance_returns_409(
    client, manual_task_bpmn, admin_headers
):
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]
    client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    response = _delete_definition(client, definition_id, headers=admin_headers)
    assert response.status_code == 409


def test_delete_process_definition_without_instances_succeeds(
    client, manual_task_bpmn, admin_headers
):
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]
    response = _delete_definition(client, definition_id, headers=admin_headers)
    assert response.status_code == 204
    assert client.get(f"/process-definitions/{definition_id}").status_code == 404


def test_restore_process_definition_without_permission_is_forbidden(
    client, manual_task_bpmn, admin_headers
):
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]

    response = client.post(f"/process-definitions/{definition_id}/restore", headers={})

    assert response.status_code == 403


def test_restore_unknown_process_definition_returns_404(client, admin_headers):
    response = client.post("/process-definitions/999999/restore", headers=admin_headers)
    assert response.status_code == 404


def test_restore_process_definition_creates_next_version_with_matching_content(
    client, manual_task_bpmn, admin_headers
):
    """Rollback (P25-S2): restore aus einer älteren Version legt eine
    BRANDNEUE, nächste Version derselben Familie mit exakt deren Inhalt an -
    append-only, kein In-Place-Edit. Version 2 (ein zweiter regulärer Upload
    "dazwischen") bleibt unverändert bestehen, Version 3 (das Restore-
    Ergebnis) hat wieder exakt den `bpmn_xml`/`bpmn_process_id`-Inhalt von
    Version 1."""
    name = f"Restore-{uuid.uuid4().hex[:8]}"
    v1 = _upload_definition(client, manual_task_bpmn, name=name, headers=admin_headers).json()
    v1_detail = client.get(f"/process-definitions/{v1['id']}").json()

    # Eine zweite, inhaltlich andere Version "dazwischen" - stellt sicher,
    # dass restore tatsächlich den Inhalt der ZIELVERSION (v1) zurückbringt,
    # nicht einfach zufällig irgendeine ältere/neuere Version trifft.
    modified_bpmn = manual_task_bpmn.replace(
        'id="manual" name="manual"', 'id="manual" name="manual-geaendert"'
    )
    assert modified_bpmn != manual_task_bpmn
    v2 = _upload_definition(client, modified_bpmn, name=name, headers=admin_headers).json()
    assert v2["version"] == 2

    restore_response = client.post(
        f"/process-definitions/{v1['id']}/restore", headers=admin_headers
    )
    assert restore_response.status_code == 201
    v3 = restore_response.json()
    assert v3["version"] == 3
    assert v3["name"] == name
    assert v3["bpmn_process_id"] == v1_detail["bpmn_process_id"]
    assert v3["id"] != v1["id"]

    v3_detail = client.get(f"/process-definitions/{v3['id']}").json()
    assert v3_detail["bpmn_xml"] == v1_detail["bpmn_xml"]

    # Die Zwischenversion (v2) und die Ursprungsversion (v1) bleiben dabei
    # unverändert abrufbar - kein Überschreiben.
    history = client.get("/process-definitions", params={"name": name}).json()
    assert [d["version"] for d in history] == [3, 2, 1]


def test_restore_from_already_latest_version_creates_redundant_version(
    client, manual_task_bpmn, admin_headers
):
    """Bewusste Design-Entscheidung (P25-S2): ein Restore aus der bereits
    aktuellsten Version ist KEIN Sonderfall/No-Op - append-only wie jeder
    andere Aufruf, legt einfach eine weitere, inhaltlich identische Version
    an."""
    name = f"Restore-Latest-{uuid.uuid4().hex[:8]}"
    v1 = _upload_definition(client, manual_task_bpmn, name=name, headers=admin_headers).json()

    restore_response = client.post(
        f"/process-definitions/{v1['id']}/restore", headers=admin_headers
    )

    assert restore_response.status_code == 201
    assert restore_response.json()["version"] == 2


def test_create_dmn_definition_without_permission_is_forbidden(client, approval_level_dmn):
    response = _upload_dmn(client, approval_level_dmn, name="Freigabestufe", headers={})
    assert response.status_code == 403


def test_create_and_get_dmn_definition(client, approval_level_dmn, admin_headers):
    create_response = _upload_dmn(
        client, approval_level_dmn, name="Freigabestufe", headers=admin_headers
    )
    assert create_response.status_code == 201
    assert create_response.json()["decision_id"] == "approval-level"
    dmn_definition_id = create_response.json()["id"]

    get_response = client.get(f"/dmn-definitions/{dmn_definition_id}")
    assert get_response.status_code == 200
    assert "definitions" in get_response.json()["dmn_xml"]


def test_create_dmn_definition_with_existing_name_creates_next_version(
    client, approval_level_dmn, admin_headers
):
    first = _upload_dmn(client, approval_level_dmn, name="Freigabestufe", headers=admin_headers)
    second = _upload_dmn(client, approval_level_dmn, name="Freigabestufe", headers=admin_headers)
    assert first.json()["version"] == 1
    assert second.json()["version"] == 2


def test_create_dmn_definition_invalid_dmn_returns_422(client, admin_headers):
    response = client.post(
        "/dmn-definitions",
        data={"name": "Kaputt"},
        files={"dmn_xml": ("decision.dmn", "not valid xml", "application/xml")},
        headers=admin_headers,
    )
    assert response.status_code == 422


def test_create_dmn_definition_duplicate_decision_id_returns_409(
    client, approval_level_dmn, admin_headers
):
    _upload_dmn(client, approval_level_dmn, name="Freigabestufe", headers=admin_headers)
    response = _upload_dmn(client, approval_level_dmn, name="Andere Familie", headers=admin_headers)
    assert response.status_code == 409


def test_get_unknown_dmn_definition_returns_404(client):
    response = client.get("/dmn-definitions/999999")
    assert response.status_code == 404


def test_list_dmn_definitions_returns_only_latest_version_by_default(
    client, approval_level_dmn, admin_headers
):
    _upload_dmn(client, approval_level_dmn, name="Freigabestufe", headers=admin_headers)
    _upload_dmn(client, approval_level_dmn, name="Freigabestufe", headers=admin_headers)
    response = client.get("/dmn-definitions")
    [freigabestufe] = [d for d in response.json() if d["name"] == "Freigabestufe"]
    assert freigabestufe["version"] == 2


def test_delete_dmn_definition_without_permission_is_forbidden(
    client, approval_level_dmn, admin_headers
):
    dmn_definition_id = _upload_dmn(
        client, approval_level_dmn, name="Freigabestufe", headers=admin_headers
    ).json()["id"]
    response = _delete_dmn(client, dmn_definition_id, headers={})
    assert response.status_code == 403


def test_delete_dmn_definition_succeeds(client, approval_level_dmn, admin_headers):
    dmn_definition_id = _upload_dmn(
        client, approval_level_dmn, name="Freigabestufe", headers=admin_headers
    ).json()["id"]
    response = _delete_dmn(client, dmn_definition_id, headers=admin_headers)
    assert response.status_code == 204
    assert client.get(f"/dmn-definitions/{dmn_definition_id}").status_code == 404


def test_delete_dmn_definition_referenced_by_a_process_definition_returns_409(
    client, business_rule_task_bpmn, approval_level_dmn, admin_headers
):
    """P64-S1 (4.5): API-level translation of
    `repository.DmnDefinitionInUseError`, same `409` convention already
    used for `DELETE /process-definitions/{id}`'s own in-use check."""
    dmn_definition_id = _upload_dmn(
        client, approval_level_dmn, name="Freigabestufe", headers=admin_headers
    ).json()["id"]
    _upload_definition(
        client, business_rule_task_bpmn, name="Freigabe-Workflow", headers=admin_headers
    )

    response = _delete_dmn(client, dmn_definition_id, headers=admin_headers)

    assert response.status_code == 409
    assert client.get(f"/dmn-definitions/{dmn_definition_id}").status_code == 200


def test_list_dmn_references_returns_the_referencing_process_definition(
    client, business_rule_task_bpmn, approval_level_dmn, admin_headers
):
    """P71-S3 (7.1): read-time counterpart to the delete-time in-use check
    above - the process-designer's cross-reference view."""
    dmn_definition_id = _upload_dmn(
        client, approval_level_dmn, name="Freigabestufe", headers=admin_headers
    ).json()["id"]
    process_definition_id = _upload_definition(
        client, business_rule_task_bpmn, name="Freigabe-Workflow", headers=admin_headers
    ).json()["id"]

    response = client.get(f"/dmn-definitions/{dmn_definition_id}/references")

    assert response.status_code == 200
    [reference] = response.json()
    assert reference["id"] == process_definition_id
    assert reference["name"] == "Freigabe-Workflow"


def test_list_dmn_references_empty_when_unreferenced(client, approval_level_dmn, admin_headers):
    dmn_definition_id = _upload_dmn(
        client, approval_level_dmn, name="Freigabestufe", headers=admin_headers
    ).json()["id"]

    response = client.get(f"/dmn-definitions/{dmn_definition_id}/references")

    assert response.status_code == 200
    assert response.json() == []


def test_list_dmn_references_unknown_dmn_definition_returns_404(client):
    response = client.get("/dmn-definitions/999999/references")
    assert response.status_code == 404


def test_business_rule_task_process_definition_evaluates_dmn_end_to_end(
    client, business_rule_task_bpmn, approval_level_dmn, admin_headers
):
    """Ende-zu-Ende über die HTTP-API (P14-S4): DMN hochladen, referenzierende
    Prozessdefinition hochladen, Instanz starten - die Freigabestufe landet in
    den Task-Daten des abgeschlossenen Business Rule Task."""
    _upload_dmn(client, approval_level_dmn, name="Freigabestufe", headers=admin_headers)
    definition_id = _upload_definition(
        client, business_rule_task_bpmn, name="Freigabe-Workflow", headers=admin_headers
    ).json()["id"]

    response = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice", "initial_data": {"amount": 1500}},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201
    assert response.json()["status"] == "completed"


def test_create_business_calendar_without_permission_is_forbidden(client):
    response = client.post(
        "/business-calendars", json={"name": "de-national", "non_working_dates": []}
    )
    assert response.status_code == 403


def test_create_and_get_business_calendar(client, admin_headers):
    create_response = client.post(
        "/business-calendars",
        json={"name": "de-national", "non_working_dates": ["2026-12-25"], "is_default": False},
        headers=admin_headers,
    )
    assert create_response.status_code == 201
    calendar_id = create_response.json()["id"]
    assert create_response.json()["non_working_dates"] == ["2026-12-25"]

    get_response = client.get(f"/business-calendars/{calendar_id}")
    assert get_response.status_code == 200
    assert get_response.json()["name"] == "de-national"


def test_create_business_calendar_duplicate_name_returns_409(client, admin_headers):
    client.post(
        "/business-calendars",
        json={"name": "de-national", "non_working_dates": []},
        headers=admin_headers,
    )
    response = client.post(
        "/business-calendars",
        json={"name": "de-national", "non_working_dates": []},
        headers=admin_headers,
    )
    assert response.status_code == 409


def test_create_business_calendar_invalid_date_returns_422(client, admin_headers):
    response = client.post(
        "/business-calendars",
        json={"name": "broken", "non_working_dates": ["not-a-date"]},
        headers=admin_headers,
    )
    assert response.status_code == 422


def test_get_unknown_business_calendar_returns_404(client):
    response = client.get("/business-calendars/999999")
    assert response.status_code == 404


def test_list_business_calendars(client, admin_headers):
    client.post(
        "/business-calendars",
        json={"name": "de-national", "non_working_dates": []},
        headers=admin_headers,
    )
    response = client.get("/business-calendars")
    assert response.status_code == 200
    assert any(c["name"] == "de-national" for c in response.json())


def test_update_business_calendar_without_permission_is_forbidden(client, admin_headers):
    calendar_id = client.post(
        "/business-calendars",
        json={"name": "de-national", "non_working_dates": []},
        headers=admin_headers,
    ).json()["id"]
    response = client.put(
        f"/business-calendars/{calendar_id}",
        json={"name": "de-national", "non_working_dates": []},
    )
    assert response.status_code == 403


def test_update_business_calendar_changes_fields(client, admin_headers):
    calendar_id = client.post(
        "/business-calendars",
        json={"name": "de-national", "non_working_dates": []},
        headers=admin_headers,
    ).json()["id"]
    response = client.put(
        f"/business-calendars/{calendar_id}",
        json={"name": "de-national", "non_working_dates": ["2026-12-25"], "is_default": True},
        headers=admin_headers,
    )
    assert response.status_code == 200
    assert response.json()["non_working_dates"] == ["2026-12-25"]
    assert response.json()["is_default"] is True


def test_delete_business_calendar_succeeds(client, admin_headers):
    calendar_id = client.post(
        "/business-calendars",
        json={"name": "de-national", "non_working_dates": []},
        headers=admin_headers,
    ).json()["id"]
    response = client.delete(f"/business-calendars/{calendar_id}", headers=admin_headers)
    assert response.status_code == 204
    assert client.get(f"/business-calendars/{calendar_id}").status_code == 404


def test_business_days_timer_process_respects_calendar_end_to_end(
    client, business_days_timer_bpmn, admin_headers
):
    """Ende-zu-Ende über die HTTP-API (P14-S5): ein hochgeladener Kalender wirkt
    sich über `business_days()` tatsächlich auf eine gestartete Instanz aus -
    hier mit `n=0` deterministisch fast sofort abschließend."""
    client.post(
        "/business-calendars",
        json={"name": "de-national", "non_working_dates": []},
        headers=admin_headers,
    )
    definition_id = _upload_definition(
        client, business_days_timer_bpmn, name="Wartezeit-Workflow", headers=admin_headers
    ).json()["id"]
    response = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201


def test_start_instance_with_manual_task_stays_running(client, manual_task_bpmn, admin_headers):
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]
    response = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice", "business_key": "doc-1"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201
    assert response.json()["status"] == "running"
    assert response.json()["business_key"] == "doc-1"


def test_start_instance_fully_automatic_completes_immediately(client, no_tasks_bpmn, admin_headers):
    definition_id = _upload_definition(
        client, no_tasks_bpmn, name="NoTasks", headers=admin_headers
    ).json()["id"]
    response = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201
    assert response.json()["status"] == "completed"


def test_start_instance_unknown_definition_returns_404(client):
    response = client.post(
        "/process-definitions/999999/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 404


def test_start_instance_with_explicit_instance_id_uses_it(client, no_tasks_bpmn, admin_headers):
    """Caller-bestimmte Instanz-ID (P12-S2, gleiches Muster wie
    `federation-hub-service`s `handover_id`, ADR 0028) - wichtig für einen
    Aufrufer, der die ID bereits VOR dem Start persistieren will, um eine bei
    einem Fehlschlag trotzdem angelegte Instanz später wiederzufinden."""
    definition_id = _upload_definition(
        client, no_tasks_bpmn, name="NoTasksExplicitId", headers=admin_headers
    ).json()["id"]
    chosen_id = "caller-chosen-instance-id"
    response = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice", "instance_id": chosen_id},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201
    assert response.json()["id"] == chosen_id
    assert client.get(f"/instances/{chosen_id}").status_code == 200


def test_start_instance_rejected_during_maintenance_mode(client, manual_task_bpmn, admin_headers):
    """Retrofit P6-S6 (4.8): Instanzstart bleibt für jeden authentifizierten
    Principal offen, respektiert aber die Notfallsperre - der Header wird vom
    Gateway gesetzt, hier direkt simuliert (kein Gateway im Testlauf)."""
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]

    response = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice", "X-DMS-Maintenance-Active": "true"},
    )

    assert response.status_code == 503


def test_get_ready_tasks_and_complete_it(client, manual_task_bpmn, admin_headers):
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()

    tasks_response = client.get(f"/instances/{instance['id']}/tasks")
    assert tasks_response.status_code == 200
    tasks = tasks_response.json()
    assert len(tasks) == 1
    assert tasks[0]["name"] == "manual"

    complete_response = client.post(
        f"/instances/{instance['id']}/tasks/{tasks[0]['id']}/complete",
        json={"completed_by": "bob", "data": {"decision": "approved"}},
        headers={"X-DMS-Principal": "bob"},
    )
    assert complete_response.status_code == 200
    assert complete_response.json()["status"] == "completed"

    assert client.get(f"/instances/{instance['id']}/tasks").json() == []


def test_list_ready_tasks_spans_multiple_running_instances(client, manual_task_bpmn, admin_headers):
    """`GET /tasks` (8, P14-S2 Reviewer/Approval-UI) - bislang gab es nur die
    instanzgebundene `GET /instances/{id}/tasks`. Startet zwei Instanzen,
    schließt eine davon vollständig ab, und prüft, dass nur die noch offene
    Task der laufenden Instanz auftaucht, angereichert um `instance_id`."""
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="CrossInstanceTasks", headers=admin_headers
    ).json()["id"]
    running = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    to_complete = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task_to_complete = client.get(f"/instances/{to_complete['id']}/tasks").json()[0]
    client.post(
        f"/instances/{to_complete['id']}/tasks/{task_to_complete['id']}/complete",
        json={"completed_by": "bob"},
        headers={"X-DMS-Principal": "bob"},
    )

    all_tasks = client.get("/tasks").json()
    matching = [t for t in all_tasks if t["instance_id"] == running["id"]]
    assert len(matching) == 1
    assert matching[0]["name"] == "manual"
    assert matching[0]["process_definition_id"] == definition_id
    assert matching[0]["business_key"] == running["business_key"]
    assert all(t["instance_id"] != to_complete["id"] for t in all_tasks)


def test_list_ready_tasks_respects_limit(client, manual_task_bpmn, admin_headers):
    """P62-S1: previously fully unbounded - applied to the flattened task
    list, not the underlying instance scan (see `list_ready_tasks`'s own
    docstring for why)."""
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="LimitTasks", headers=admin_headers
    ).json()["id"]
    client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.get("/tasks", params={"limit": 1})
    assert response.status_code == 200
    assert len(response.json()) == 1


def test_complete_task_rejected_during_maintenance_mode(client, manual_task_bpmn, admin_headers):
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    tasks = client.get(f"/instances/{instance['id']}/tasks").json()

    response = client.post(
        f"/instances/{instance['id']}/tasks/{tasks[0]['id']}/complete",
        json={"completed_by": "bob"},
        headers={"X-DMS-Principal": "bob", "X-DMS-Maintenance-Active": "true"},
    )

    assert response.status_code == 503


def test_complete_unknown_task_returns_409(client, manual_task_bpmn, admin_headers):
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()

    response = client.post(
        f"/instances/{instance['id']}/tasks/does-not-exist/complete",
        json={"completed_by": "bob"},
        headers={"X-DMS-Principal": "bob"},
    )
    assert response.status_code == 409


# --- Task-Claim & dynamische Org-Hierarchie-Zugriffsfreigaben (14.2,
# Post-Roadmap Phase 31 Session 10) ------------------------------------------


def _start_instance_with_one_task(client, manual_task_bpmn, admin_headers, *, name: str) -> dict:
    definition_id = _upload_definition(
        client, manual_task_bpmn, name=name, headers=admin_headers
    ).json()["id"]
    return client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "carla-creator"},
        headers={"X-DMS-Principal": "carla-creator"},
    ).json()


def test_claim_task_and_it_is_visible_in_task_listing(client, manual_task_bpmn, admin_headers):
    instance = _start_instance_with_one_task(client, manual_task_bpmn, admin_headers, name="Claim1")
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee"},
        headers={"X-DMS-Principal": "dora-assignee"},
    )
    assert response.status_code == 200
    assert response.json()["principal_id"] == "dora-assignee"

    tasks = client.get(f"/instances/{instance['id']}/tasks").json()
    assert tasks[0]["claimed_by"] == "dora-assignee"
    cross_instance = [t for t in client.get("/tasks").json() if t["instance_id"] == instance["id"]]
    assert cross_instance[0]["claimed_by"] == "dora-assignee"


def test_claim_is_always_for_the_caller(client, manual_task_bpmn, admin_headers):
    """P85-S3 (ADR 0240): `principal_id` in the body is ignored - claiming
    for someone else is `reassign`'s job (claimant/supervisor-checked)."""
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "someone-else"},
        headers={"X-DMS-Principal": "carla"},
    )
    assert response.status_code == 200
    assert response.json()["principal_id"] == "carla"


def test_connector_call_acts_on_behalf_of_the_last_completer(monkeypatch):
    """P85-S3 (ADR 0240): a connector call carries the person who completed
    the preceding user task as `X-DMS-On-Behalf-Of` (recorded in process data
    by `complete_task`), so the target can attribute the step to them."""
    seen = {}

    def stub(request: httpx.Request) -> httpx.Response:
        seen.update(request.headers)
        return httpx.Response(200, json={})

    monkeypatch.setattr(
        main, "_connector_http_client", httpx.Client(transport=httpx.MockTransport(stub))
    )
    main._handle_connector_task(
        {"serviceUrl": "http://target.invalid/step"}, {main.LAST_COMPLETED_BY_KEY: "rita"}
    )
    assert seen["x-dms-principal"] == "workflow-service"
    assert seen["x-dms-on-behalf-of"] == "rita"

    seen.clear()
    main._handle_connector_task({"serviceUrl": "http://target.invalid/step"}, {})
    assert "x-dms-on-behalf-of" not in seen


def test_claim_task_by_same_principal_is_idempotent(client, manual_task_bpmn, admin_headers):
    instance = _start_instance_with_one_task(client, manual_task_bpmn, admin_headers, name="Claim2")
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]

    first = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee"},
        headers={"X-DMS-Principal": "dora-assignee"},
    ).json()
    second = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee"},
        headers={"X-DMS-Principal": "dora-assignee"},
    ).json()
    assert first["id"] == second["id"]


def test_claim_task_already_claimed_by_different_principal_returns_409(
    client, manual_task_bpmn, admin_headers
):
    instance = _start_instance_with_one_task(client, manual_task_bpmn, admin_headers, name="Claim3")
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee"},
        headers={"X-DMS-Principal": "dora-assignee"},
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "someone-else"},
        headers={"X-DMS-Principal": "someone-else"},
    )
    assert response.status_code == 409


def test_claim_unknown_task_returns_409(client, manual_task_bpmn, admin_headers):
    instance = _start_instance_with_one_task(client, manual_task_bpmn, admin_headers, name="Claim4")
    response = client.post(
        f"/instances/{instance['id']}/tasks/does-not-exist/claim",
        json={"principal_id": "dora-assignee"},
        headers={"X-DMS-Principal": "dora-assignee"},
    )
    assert response.status_code == 409


def test_release_task_claim_clears_it(client, manual_task_bpmn, admin_headers):
    instance = _start_instance_with_one_task(client, manual_task_bpmn, admin_headers, name="Claim5")
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee"},
        headers={"X-DMS-Principal": "dora-assignee"},
    )

    response = client.delete(f"/instances/{instance['id']}/tasks/{task_id}/claim")
    assert response.status_code == 204

    tasks = client.get(f"/instances/{instance['id']}/tasks").json()
    assert tasks[0]["claimed_by"] is None


def test_release_unknown_task_claim_returns_404(client, manual_task_bpmn, admin_headers):
    instance = _start_instance_with_one_task(client, manual_task_bpmn, admin_headers, name="Claim6")
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    response = client.delete(f"/instances/{instance['id']}/tasks/{task_id}/claim")
    assert response.status_code == 404


def test_get_tasks_includes_created_by(client, manual_task_bpmn, admin_headers):
    """ "Unclaimed team work" view (Post-Roadmap Phase 35 Session 3, ADR
    0145) - the only attribution signal an UNCLAIMED task has."""
    instance = _start_instance_with_one_task(client, manual_task_bpmn, admin_headers, name="Claim7")

    tasks = [t for t in client.get("/tasks").json() if t["instance_id"] == instance["id"]]

    assert tasks[0]["created_by"] == "carla-creator"
    assert tasks[0]["claimed_by"] is None


def test_reassign_task_moves_claim_to_new_principal(client, manual_task_bpmn, admin_headers):
    instance = _start_instance_with_one_task(
        client, manual_task_bpmn, admin_headers, name="Reassign1"
    )
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee"},
        headers={"X-DMS-Principal": "dora-assignee"},
    )

    # P66-S2: reassignment is now restricted to the current claimant
    # themselves or their supervisor - self-service handoff here.
    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/reassign",
        json={"new_principal_id": "erik-new-assignee"},
        headers={"X-DMS-Principal": "dora-assignee"},
    )

    assert response.status_code == 200
    assert response.json()["principal_id"] == "erik-new-assignee"
    tasks = client.get(f"/instances/{instance['id']}/tasks").json()
    assert tasks[0]["claimed_by"] == "erik-new-assignee"


def test_reassign_task_by_a_non_claimant_non_supervisor_is_403(
    client, manual_task_bpmn, admin_headers
):
    """P66-S2: previously any caller with `workflow.write` (the "everyone"-
    granted default) could reassign ANY claimed task to anyone - now
    requires the current claimant themselves or their supervisor."""
    instance = _start_instance_with_one_task(
        client, manual_task_bpmn, admin_headers, name="Reassign1b"
    )
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee-1b"},
        headers={"X-DMS-Principal": "dora-assignee-1b"},
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/reassign",
        json={"new_principal_id": "erik-new-assignee"},
        headers={"X-DMS-Principal": "unrelated-bystander-1b"},
    )

    assert response.status_code == 403


def test_reassign_task_bypassed_by_active_superuser_without_being_claimant_or_supervisor(
    client, manual_task_bpmn, admin_headers, monkeypatch
):
    """Superuser bypass (Post-Roadmap Phase 74 Session 2, ADR 0190/ADR
    0195's own named, deliberately-deferred-until-now gap) - boundary-
    patches `app.state.auth_client.get_active_superuser`, same "patch the
    client, not the mechanism it wraps" convention as permission-service's
    own `test_create_role_bypassed_by_active_superuser_without_explicit_role`."""

    async def fake_get_active_superuser():
        return True, "root-admin"

    monkeypatch.setattr(app.state.auth_client, "get_active_superuser", fake_get_active_superuser)

    instance = _start_instance_with_one_task(
        client, manual_task_bpmn, admin_headers, name="Reassign1c"
    )
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee-1c"},
        headers={"X-DMS-Principal": "dora-assignee-1c"},
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/reassign",
        json={"new_principal_id": "erik-new-assignee"},
        headers={"X-DMS-Principal": "root-admin"},
    )

    assert response.status_code == 200
    assert response.json()["principal_id"] == "erik-new-assignee"


def test_reassign_task_not_bypassed_by_a_different_principal_than_the_active_superuser(
    client, manual_task_bpmn, admin_headers, monkeypatch
):
    """The bypass must check that the SPECIFIC caller is the currently
    active superuser, not merely that some superuser is active somewhere -
    same "actor must match" check permission-service's own bypass has."""

    async def fake_get_active_superuser():
        return True, "root-admin"

    monkeypatch.setattr(app.state.auth_client, "get_active_superuser", fake_get_active_superuser)

    instance = _start_instance_with_one_task(
        client, manual_task_bpmn, admin_headers, name="Reassign1d"
    )
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee-1d"},
        headers={"X-DMS-Principal": "dora-assignee-1d"},
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/reassign",
        json={"new_principal_id": "erik-new-assignee"},
        headers={"X-DMS-Principal": "unrelated-bystander-1d"},
    )

    assert response.status_code == 403


def test_reassign_task_without_existing_claim_returns_404(client, manual_task_bpmn, admin_headers):
    instance = _start_instance_with_one_task(
        client, manual_task_bpmn, admin_headers, name="Reassign2"
    )
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/reassign",
        json={"new_principal_id": "erik-new-assignee"},
    )

    assert response.status_code == 404


def test_reassign_task_revokes_the_old_org_hierarchy_grant(
    client, manual_task_bpmn, admin_headers, users_admin_headers
):
    """Same discriminating-precheck pattern as
    `test_completing_task_auto_releases_claim_and_revokes_grant` above - a
    reassignment ends the OLD assignee's grant immediately, exactly like
    completion/release already do (ADR 0145 extends the same "for the
    task's duration" principle ADR 0121 established)."""
    _create_supervisor_assignment(
        principal_id="dora-assignee-r3",
        supervisor_principal_id="petra-supervisor-r3",
        users_admin_headers=users_admin_headers,
    )
    instance = _start_instance_with_one_task(
        client, manual_task_bpmn, admin_headers, name="Reassign3"
    )
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee-r3"},
        headers={"X-DMS-Principal": "dora-assignee-r3"},
    )
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/org-hierarchy-grant",
        json={"grant_kind": "supervisor"},
    )
    check_params = {
        "deputy_principal_id": "petra-supervisor-r3",
        "delegator_principal_id": "dora-assignee-r3",
        "process_definition_id": instance["process_definition_id"],
    }
    assert (
        httpx.get(f"{PERMISSION_SERVICE_URL}/delegations/check", params=check_params).json()[
            "allowed"
        ]
        is True
    )

    # P66-S2: reassignment now requires the claimant's supervisor (or the
    # claimant themselves) - petra is dora's supervisor, set up above.
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/reassign",
        json={"new_principal_id": "erik-new-assignee-r3"},
        headers={"X-DMS-Principal": "petra-supervisor-r3"},
    )

    check = httpx.get(f"{PERMISSION_SERVICE_URL}/delegations/check", params=check_params).json()
    assert check["allowed"] is False


def test_org_hierarchy_grant_requires_existing_claim_returns_404(
    client, manual_task_bpmn, admin_headers
):
    instance = _start_instance_with_one_task(client, manual_task_bpmn, admin_headers, name="Grant1")
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/org-hierarchy-grant",
        json={"grant_kind": "supervisor"},
    )
    assert response.status_code == 404


def test_org_hierarchy_grant_supervisor_grants_the_assignees_direct_supervisor(
    client, manual_task_bpmn, admin_headers, users_admin_headers
):
    _create_supervisor_assignment(
        principal_id="dora-assignee-g2",
        supervisor_principal_id="petra-supervisor-g2",
        users_admin_headers=users_admin_headers,
    )
    instance = _start_instance_with_one_task(client, manual_task_bpmn, admin_headers, name="Grant2")
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee-g2"},
        headers={"X-DMS-Principal": "dora-assignee-g2"},
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/org-hierarchy-grant",
        json={"grant_kind": "supervisor"},
    )
    assert response.status_code == 200
    assert response.json()["deputy_principal_ids"] == ["petra-supervisor-g2"]

    # Now a real, active delegation exists at permission-service.
    check = httpx.get(
        f"{PERMISSION_SERVICE_URL}/delegations/check",
        params={
            "deputy_principal_id": "petra-supervisor-g2",
            "delegator_principal_id": "dora-assignee-g2",
            "process_definition_id": instance["process_definition_id"],
        },
    ).json()
    assert check["allowed"] is True

    tasks = client.get(f"/instances/{instance['id']}/tasks").json()
    assert tasks[0]["grant_kind"] == "supervisor"


def test_org_hierarchy_grant_narrows_to_the_resolved_case(
    client, manual_task_bpmn, admin_headers, users_admin_headers, monkeypatch
):
    """Post-Roadmap Phase 39 Session 4 (ADR 0154) - when the instance's
    `business_key` resolves to a real case, the resulting delegation is
    scoped to that SPECIFIC case in addition to the process-definition
    family (previously only the latter). Same `case_client.get_case`
    boundary-patch precedent as `test_complete_task_on_behalf_of_respects_
    object_type_scope` above, for the identical structural reason (a real
    `POST /cases` would call back into this same, stopped-for-tests
    `workflow-service`)."""
    _create_supervisor_assignment(
        principal_id="dora-assignee-g3",
        supervisor_principal_id="petra-supervisor-g3",
        users_admin_headers=users_admin_headers,
    )
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="CaseScopedGrant", headers=admin_headers
    ).json()["id"]
    business_key = f"fake-case-{uuid.uuid4().hex[:8]}"

    async def fake_get_case(case_id: str, *, x_dms_principal: str) -> dict | None:
        if case_id == business_key:
            return {"id": case_id, "object_type_id": None}
        return None

    monkeypatch.setattr(app.state.case_client, "get_case", fake_get_case)

    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice", "business_key": business_key},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee-g3"},
        headers={"X-DMS-Principal": "dora-assignee-g3"},
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/org-hierarchy-grant",
        json={"grant_kind": "supervisor"},
    )
    assert response.status_code == 200
    assert response.json()["deputy_principal_ids"] == ["petra-supervisor-g3"]

    matching_case = httpx.get(
        f"{PERMISSION_SERVICE_URL}/delegations/check",
        params={
            "deputy_principal_id": "petra-supervisor-g3",
            "delegator_principal_id": "dora-assignee-g3",
            "process_definition_id": instance["process_definition_id"],
            "case_resource_id": business_key,
        },
    ).json()
    assert matching_case["allowed"] is True

    other_case = httpx.get(
        f"{PERMISSION_SERVICE_URL}/delegations/check",
        params={
            "deputy_principal_id": "petra-supervisor-g3",
            "delegator_principal_id": "dora-assignee-g3",
            "process_definition_id": instance["process_definition_id"],
            "case_resource_id": "some-other-case",
        },
    ).json()
    assert other_case["allowed"] is False


def test_org_hierarchy_grant_org_unit_without_org_unit_of_returns_422(
    client, manual_task_bpmn, admin_headers
):
    instance = _start_instance_with_one_task(client, manual_task_bpmn, admin_headers, name="Grant3")
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee-g3"},
        headers={"X-DMS-Principal": "dora-assignee-g3"},
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/org-hierarchy-grant",
        json={"grant_kind": "org_unit"},
    )
    assert response.status_code == 422


def test_org_hierarchy_grant_org_unit_of_creator_resolves_from_instance_creator(
    client, manual_task_bpmn, admin_headers, users_admin_headers
):
    """`created_by` beim Instanzstart ist hier immer "carla-creator" (siehe
    `_start_instance_with_one_task`) - die Gruppe muss also carla-creator
    enthalten, nicht die Assignee."""
    _create_group_with_members(
        name=f"OrgUnitWorkflowG4-{uuid.uuid4().hex[:8]}",
        member_ids=["carla-creator", "erik-colleague-g4"],
        users_admin_headers=users_admin_headers,
    )
    instance = _start_instance_with_one_task(client, manual_task_bpmn, admin_headers, name="Grant4")
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee-g4"},
        headers={"X-DMS-Principal": "dora-assignee-g4"},
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/org-hierarchy-grant",
        json={"grant_kind": "org_unit", "org_unit_of": "creator"},
    )
    assert response.status_code == 200
    assert response.json()["deputy_principal_ids"] == ["erik-colleague-g4"]


def test_completing_task_auto_releases_claim_and_revokes_grant(
    client, manual_task_bpmn, admin_headers, users_admin_headers
):
    _create_supervisor_assignment(
        principal_id="dora-assignee-g5",
        supervisor_principal_id="petra-supervisor-g5",
        users_admin_headers=users_admin_headers,
    )
    instance = _start_instance_with_one_task(client, manual_task_bpmn, admin_headers, name="Grant5")
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee-g5"},
        headers={"X-DMS-Principal": "dora-assignee-g5"},
    )
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/org-hierarchy-grant",
        json={"grant_kind": "supervisor"},
    )
    check_params = {
        "deputy_principal_id": "petra-supervisor-g5",
        "delegator_principal_id": "dora-assignee-g5",
        "process_definition_id": instance["process_definition_id"],
    }
    # Discriminating pre-check: the grant is genuinely active before
    # completion, so the post-completion assertion below actually proves
    # revocation happened, rather than the grant having never existed.
    assert (
        httpx.get(f"{PERMISSION_SERVICE_URL}/delegations/check", params=check_params).json()[
            "allowed"
        ]
        is True
    )

    # Post-Roadmap Phase 73 Session 1 (ADR 0211): the task is claimed, so
    # completing it now requires a real `X-DMS-Principal` header matching
    # the claimant (or their supervisor) - `completed_by` alone no longer
    # suffices once a claim exists.
    complete_response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/complete",
        json={"completed_by": "dora-assignee-g5"},
        headers={"X-DMS-Principal": "dora-assignee-g5"},
    )
    assert complete_response.status_code == 200

    # "for the task's duration" - completion ends the grant immediately,
    # not only at its backstop `ends_at`.
    check = httpx.get(f"{PERMISSION_SERVICE_URL}/delegations/check", params=check_params).json()
    assert check["allowed"] is False


# --- Stellvertretung bei Abwesenheit (4.4a, P14-S11) -------------------------


def test_complete_task_on_behalf_of_without_principal_header_returns_401(
    client, manual_task_bpmn, admin_headers
):
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task = client.get(f"/instances/{instance['id']}/tasks").json()[0]

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task['id']}/complete",
        json={"completed_by": "bob", "on_behalf_of_principal_id": "alice"},
        headers={"X-DMS-Principal": ""},
    )

    assert response.status_code == 401


def test_complete_task_on_behalf_of_without_active_delegation_returns_403(
    client, manual_task_bpmn, admin_headers
):
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task = client.get(f"/instances/{instance['id']}/tasks").json()[0]
    deputy = f"deputy-{uuid.uuid4().hex[:8]}"

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task['id']}/complete",
        json={"completed_by": "bob", "on_behalf_of_principal_id": "someone-without-delegation"},
        headers={"X-DMS-Principal": deputy},
    )

    assert response.status_code == 403


def test_complete_task_on_behalf_of_with_active_delegation_succeeds_and_annotates_event(
    client, manual_task_bpmn, admin_headers, monkeypatch
):
    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)

    definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task = client.get(f"/instances/{instance['id']}/tasks").json()[0]

    delegator = f"delegator-{uuid.uuid4().hex[:8]}"
    deputy = f"deputy-{uuid.uuid4().hex[:8]}"
    _create_delegation(deputy_principal_id=deputy, delegator_principal_id=delegator)

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task['id']}/complete",
        json={"completed_by": deputy, "on_behalf_of_principal_id": delegator},
        headers={"X-DMS-Principal": deputy},
    )

    assert response.status_code == 200

    completed_events = [e for e in published if e.event_type == "workflow.task.completed"]
    assert len(completed_events) == 1
    assert completed_events[0].actor == deputy
    assert completed_events[0].on_behalf_of == delegator


def test_complete_task_on_behalf_of_respects_process_definition_scope(
    client, manual_task_bpmn, admin_headers
):
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]
    other_definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval2", headers=admin_headers
    ).json()["id"]
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task = client.get(f"/instances/{instance['id']}/tasks").json()[0]

    delegator = f"delegator-{uuid.uuid4().hex[:8]}"
    deputy = f"deputy-{uuid.uuid4().hex[:8]}"
    # Delegation gilt nur für einen ANDEREN Prozess als den, dessen Aufgabe
    # hier abgeschlossen werden soll - muss trotz existierender Delegation
    # abgelehnt werden.
    _create_delegation(
        deputy_principal_id=deputy,
        delegator_principal_id=delegator,
        process_definition_id=other_definition_id,
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task['id']}/complete",
        json={"completed_by": deputy, "on_behalf_of_principal_id": delegator},
        headers={"X-DMS-Principal": deputy},
    )

    assert response.status_code == 403


def test_complete_task_on_behalf_of_respects_object_type_scope(
    client, manual_task_bpmn, admin_headers, monkeypatch
):
    """P32-S2 (ADR 0130) - activates `scope_object_type_ids`, previously
    dead: `business_key` resolves via `case-service` to a real
    `object_type_id`. The case-service HTTP call itself is monkeypatched
    at `app.state.case_client.get_case` (same boundary-patch precedent as
    `test_complete_task_on_behalf_of_with_active_delegation_succeeds_and_
    annotates_event`'s event-bus patch above) - a real `POST /cases` call
    would itself trigger case-service's OWN `workflow_client.start_instance`
    against the live `workflow-service` container, which this test suite
    requires stopped (NATS durable-consumer isolation, `scripts/
    run-tests.sh`) - a genuine, unavoidable structural conflict, not a
    shortcut of convenience. `object_type_id` itself is still a real,
    live object-type-service row (`_create_object_type`) - only the case
    lookup is stubbed, not the object-type validation this ultimately
    depends on. A delegation scoped to a DIFFERENT object type must still
    be rejected, even though the process-definition scope (unset here)
    would otherwise allow it."""
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="ObjectTypeScope", headers=admin_headers
    ).json()["id"]
    matching_type_id = _create_object_type()
    other_type_id = _create_object_type()
    business_key = f"fake-case-{uuid.uuid4().hex[:8]}"

    async def fake_get_case(case_id: str, *, x_dms_principal: str) -> dict | None:
        if case_id == business_key:
            return {"id": case_id, "object_type_id": matching_type_id}
        return None

    monkeypatch.setattr(app.state.case_client, "get_case", fake_get_case)

    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice", "business_key": business_key},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task = client.get(f"/instances/{instance['id']}/tasks").json()[0]

    delegator = f"delegator-{uuid.uuid4().hex[:8]}"
    deputy = f"deputy-{uuid.uuid4().hex[:8]}"
    _create_delegation(
        deputy_principal_id=deputy, delegator_principal_id=delegator, object_type_id=other_type_id
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task['id']}/complete",
        json={"completed_by": deputy, "on_behalf_of_principal_id": delegator},
        headers={"X-DMS-Principal": deputy},
    )

    assert response.status_code == 403


def test_complete_task_on_behalf_of_allows_matching_object_type_scope(
    client, manual_task_bpmn, admin_headers, monkeypatch
):
    """Counterpart to the mismatch test above - a delegation scoped to the
    SAME object type as the resolved case must succeed, confirming the
    resolution path (not just the fail-closed rejection path) genuinely
    works end to end. Same `case_client.get_case` boundary patch as above,
    for the same structural reason."""
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="ObjectTypeScopeMatch", headers=admin_headers
    ).json()["id"]
    type_id = _create_object_type()
    business_key = f"fake-case-{uuid.uuid4().hex[:8]}"

    async def fake_get_case(case_id: str, *, x_dms_principal: str) -> dict | None:
        if case_id == business_key:
            return {"id": case_id, "object_type_id": type_id}
        return None

    monkeypatch.setattr(app.state.case_client, "get_case", fake_get_case)

    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice", "business_key": business_key},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task = client.get(f"/instances/{instance['id']}/tasks").json()[0]

    delegator = f"delegator-{uuid.uuid4().hex[:8]}"
    deputy = f"deputy-{uuid.uuid4().hex[:8]}"
    _create_delegation(
        deputy_principal_id=deputy, delegator_principal_id=delegator, object_type_id=type_id
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task['id']}/complete",
        json={"completed_by": deputy, "on_behalf_of_principal_id": delegator},
        headers={"X-DMS-Principal": deputy},
    )

    assert response.status_code == 200


def test_complete_task_on_behalf_of_respects_folder_resource_scope(
    client, manual_task_bpmn, admin_headers
):
    """P32-S2 (ADR 0130) - activates `scope_folder_resource_ids` via the
    document-service fallback path: no real process sets a document
    business_key today, but the resolution must still work correctly if
    one does. A delegation scoped to a folder OTHER than the resolved
    document's own folder must be rejected."""
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="FolderScope", headers=admin_headers
    ).json()["id"]
    document = _create_document(folder_id="root")
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice", "business_key": document["id"]},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task = client.get(f"/instances/{instance['id']}/tasks").json()[0]

    delegator = f"delegator-{uuid.uuid4().hex[:8]}"
    deputy = f"deputy-{uuid.uuid4().hex[:8]}"
    _create_delegation(
        deputy_principal_id=deputy,
        delegator_principal_id=delegator,
        folder_resource_id="not-the-documents-folder",
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task['id']}/complete",
        json={"completed_by": deputy, "on_behalf_of_principal_id": delegator},
        headers={"X-DMS-Principal": deputy},
    )

    assert response.status_code == 403


def test_complete_task_on_behalf_of_allows_matching_folder_resource_scope(
    client, manual_task_bpmn, admin_headers
):
    """Counterpart to the mismatch test above - a delegation scoped to
    `"root"` (the resolved document's own folder) must succeed."""
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="FolderScopeMatch", headers=admin_headers
    ).json()["id"]
    document = _create_document(folder_id="root")
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice", "business_key": document["id"]},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task = client.get(f"/instances/{instance['id']}/tasks").json()[0]

    delegator = f"delegator-{uuid.uuid4().hex[:8]}"
    deputy = f"deputy-{uuid.uuid4().hex[:8]}"
    _create_delegation(
        deputy_principal_id=deputy, delegator_principal_id=delegator, folder_resource_id="root"
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task['id']}/complete",
        json={"completed_by": deputy, "on_behalf_of_principal_id": delegator},
        headers={"X-DMS-Principal": deputy},
    )

    assert response.status_code == 200


def test_complete_task_records_the_principal_and_needs_one(
    client, manual_task_bpmn, admin_headers, monkeypatch
):
    """A regular, non-delegated completion. Until P85-S3 it worked without
    any X-DMS-Principal and `completed_by` was free text; since then the
    acting identity is required (ADR 0240: no principal, no write) and is
    what gets recorded - a spoofed body `completed_by` is ignored."""
    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    assert instance["created_by"] == "alice"
    task = client.get(f"/instances/{instance['id']}/tasks").json()[0]

    anonymous = client.post(
        f"/instances/{instance['id']}/tasks/{task['id']}/complete",
        json={"completed_by": "bob"},
        headers={"X-DMS-Principal": ""},
    )
    assert anonymous.status_code == 401

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task['id']}/complete",
        json={"completed_by": "someone-else"},
        headers={"X-DMS-Principal": "bob"},
    )
    assert response.status_code == 200
    completed = [e for e in published if e.event_type == "workflow.task.completed"]
    assert completed[-1].actor == "bob"
    assert completed[-1].payload["completed_by"] == "bob"


def test_complete_claimed_task_by_a_non_claimant_non_supervisor_is_403(
    client, manual_task_bpmn, admin_headers
):
    """Post-Roadmap Phase 73 Session 1 (ADR 0211) - previously any caller
    with `workflow.write` (the "everyone"-granted default) could complete
    ANY task, claimed by someone else or not. Mirrors P66-S2's
    `reassign_task` fix."""
    instance = _start_instance_with_one_task(
        client, manual_task_bpmn, admin_headers, name="Complete-Claim-1"
    )
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee-cc1"},
        headers={"X-DMS-Principal": "dora-assignee-cc1"},
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/complete",
        json={"completed_by": "unrelated-bystander-cc1"},
        headers={"X-DMS-Principal": "unrelated-bystander-cc1"},
    )

    assert response.status_code == 403


def test_complete_claimed_task_by_the_claimant_succeeds(client, manual_task_bpmn, admin_headers):
    instance = _start_instance_with_one_task(
        client, manual_task_bpmn, admin_headers, name="Complete-Claim-2"
    )
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee-cc2"},
        headers={"X-DMS-Principal": "dora-assignee-cc2"},
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/complete",
        json={"completed_by": "dora-assignee-cc2"},
        headers={"X-DMS-Principal": "dora-assignee-cc2"},
    )

    assert response.status_code == 200


def test_complete_claimed_task_by_claimants_supervisor_succeeds(
    client, manual_task_bpmn, admin_headers, users_admin_headers
):
    _create_supervisor_assignment(
        principal_id="dora-assignee-cc3",
        supervisor_principal_id="petra-supervisor-cc3",
        users_admin_headers=users_admin_headers,
    )
    instance = _start_instance_with_one_task(
        client, manual_task_bpmn, admin_headers, name="Complete-Claim-3"
    )
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee-cc3"},
        headers={"X-DMS-Principal": "dora-assignee-cc3"},
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/complete",
        json={"completed_by": "petra-supervisor-cc3"},
        headers={"X-DMS-Principal": "petra-supervisor-cc3"},
    )

    assert response.status_code == 200


def test_complete_claimed_task_bypassed_by_active_superuser(
    client, manual_task_bpmn, admin_headers, monkeypatch
):
    """Superuser bypass (Post-Roadmap Phase 74 Session 2, ADR 0190/ADR
    0211's own named, deliberately-deferred-until-now gap)."""

    async def fake_get_active_superuser():
        return True, "root-admin"

    monkeypatch.setattr(app.state.auth_client, "get_active_superuser", fake_get_active_superuser)

    instance = _start_instance_with_one_task(
        client, manual_task_bpmn, admin_headers, name="Complete-Claim-4b"
    )
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]
    client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/claim",
        json={"principal_id": "dora-assignee-cc4b"},
        headers={"X-DMS-Principal": "dora-assignee-cc4b"},
    )

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/complete",
        json={"completed_by": "root-admin"},
        headers={"X-DMS-Principal": "root-admin"},
    )

    assert response.status_code == 200


def test_complete_unclaimed_task_stays_permissive_for_any_caller(
    client, manual_task_bpmn, admin_headers
):
    """Claiming remains optional/informational, not a completion
    prerequisite (`TaskClaim`'s own docstring) - an UNCLAIMED task must
    stay fully permissive even for a caller unrelated to anyone, unlike a
    CLAIMED one."""
    instance = _start_instance_with_one_task(
        client, manual_task_bpmn, admin_headers, name="Complete-Claim-4"
    )
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/complete",
        json={"completed_by": "some-unrelated-caller-cc4"},
        headers={"X-DMS-Principal": "some-unrelated-caller-cc4"},
    )

    assert response.status_code == 200


def test_get_unknown_instance_returns_404(client):
    response = client.get("/instances/does-not-exist")
    assert response.status_code == 404


def test_get_ready_tasks_surfaces_signature_task_extensions(
    client, signature_task_bpmn, admin_headers
):
    definition_id = _upload_definition(
        client, signature_task_bpmn, name="Vertragsunterschrift", headers=admin_headers
    ).json()["id"]
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice", "initial_data": {"document_id": "doc-1"}},
        headers={"X-DMS-Principal": "alice"},
    ).json()

    tasks = client.get(f"/instances/{instance['id']}/tasks").json()
    assert len(tasks) == 1
    assert tasks[0]["extensions"] == {"taskType": "signature", "requiredLevel": "aes"}


def test_complete_signature_task_without_signature_id_returns_400(
    client, signature_task_bpmn, admin_headers
):
    definition_id = _upload_definition(
        client, signature_task_bpmn, name="Vertragsunterschrift", headers=admin_headers
    ).json()["id"]
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice", "initial_data": {"document_id": "doc-1"}},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/complete",
        json={"completed_by": "bob"},
        headers={"X-DMS-Principal": "bob"},
    )
    assert response.status_code == 400


def test_complete_signature_task_with_unknown_signature_id_returns_400(
    client, signature_task_bpmn, admin_headers
):
    definition_id = _upload_definition(
        client, signature_task_bpmn, name="Vertragsunterschrift", headers=admin_headers
    ).json()["id"]
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice", "initial_data": {"document_id": "doc-1"}},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/complete",
        json={"completed_by": "bob", "signature_id": "999999"},
        headers={"X-DMS-Principal": "bob"},
    )
    assert response.status_code == 400


def test_complete_signature_task_with_mismatched_document_returns_400(
    client, signature_task_bpmn, admin_headers, real_signature
):
    document_id, signature_id, _level = real_signature
    definition_id = _upload_definition(
        client, signature_task_bpmn, name="Vertragsunterschrift", headers=admin_headers
    ).json()["id"]
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice", "initial_data": {"document_id": "ein-anderes-dokument"}},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/complete",
        json={"completed_by": "bob", "signature_id": str(signature_id)},
        headers={"X-DMS-Principal": "bob"},
    )
    assert response.status_code == 400
    assert document_id != "ein-anderes-dokument"


def test_complete_signature_task_with_insufficient_level_returns_400(
    client, signature_task_bpmn, admin_headers, real_ses_signature
):
    document_id, signature_id, level = real_ses_signature
    assert level == "ses"
    definition_id = _upload_definition(
        client, signature_task_bpmn, name="Vertragsunterschrift", headers=admin_headers
    ).json()["id"]
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice", "initial_data": {"document_id": document_id}},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/complete",
        json={"completed_by": "bob", "signature_id": str(signature_id)},
        headers={"X-DMS-Principal": "bob"},
    )
    assert response.status_code == 400


def test_complete_signature_task_with_valid_signature_succeeds(
    client, signature_task_bpmn, admin_headers, real_signature
):
    document_id, signature_id, level = real_signature
    assert level == "aes"
    definition_id = _upload_definition(
        client, signature_task_bpmn, name="Vertragsunterschrift", headers=admin_headers
    ).json()["id"]
    instance = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice", "initial_data": {"document_id": document_id}},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    task_id = client.get(f"/instances/{instance['id']}/tasks").json()[0]["id"]

    response = client.post(
        f"/instances/{instance['id']}/tasks/{task_id}/complete",
        json={"completed_by": "bob", "signature_id": str(signature_id)},
        headers={"X-DMS-Principal": "bob"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "completed"


def test_list_instances_filters_by_status(client, manual_task_bpmn, no_tasks_bpmn, admin_headers):
    running_id = _upload_definition(
        client, manual_task_bpmn, name="Approval", headers=admin_headers
    ).json()["id"]
    completed_id = _upload_definition(
        client, no_tasks_bpmn, name="NoTasks", headers=admin_headers
    ).json()["id"]
    client.post(
        f"/process-definitions/{running_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    client.post(
        f"/process-definitions/{completed_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    running = client.get("/instances", params={"status": "running"}).json()
    completed = client.get("/instances", params={"status": "completed"}).json()
    assert len(running) == 1
    assert len(completed) == 1


def test_list_instances_respects_limit(client, manual_task_bpmn, admin_headers):
    """P62-S1: previously fully unbounded."""
    definition_id = _upload_definition(
        client, manual_task_bpmn, name="LimitTest", headers=admin_headers
    ).json()["id"]
    client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.get("/instances", params={"limit": 1})
    assert response.status_code == 200
    assert len(response.json()) == 1


def test_instance_with_connector_service_task_completes_via_stub(
    client, connector_service_task_bpmn, admin_headers, monkeypatch
):
    """Ende-zu-Ende (7.1, P12-S2): ein echter `POST /process-definitions/{id}/instances`
    treibt einen `connector_call`-Service-Task, der synchron gegen einen In-Prozess-
    HTTP-Stub aufgerufen wird (kein Mocking der eigenen Geschäftslogik, nur des
    ausgehenden Netzwerktransports - gleiches Prinzip wie `federation-hub-service`s
    Tests, dort mit `AsyncClient`/`ASGITransport`, hier synchron mit `MockTransport`)."""

    def stub(request: httpx.Request) -> httpx.Response:
        assert request.url == "http://connector-stub.invalid/step"
        # P54-S2/ADR 0173: sent unconditionally on every connector_call, the
        # fixed system-identity header a target like `migration-service`
        # now gates its own step-callback endpoints on.
        assert request.headers["X-DMS-Principal"] == "workflow-service"
        return httpx.Response(200, json={"result": "ok"})

    monkeypatch.setattr(
        main, "_connector_http_client", httpx.Client(transport=httpx.MockTransport(stub))
    )

    definition_id = _upload_definition(
        client, connector_service_task_bpmn, name="ConnectorCall", headers=admin_headers
    ).json()["id"]
    response = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201
    assert response.json()["status"] == "completed"


def test_connector_service_task_service_url_supports_process_data_templating(
    client, connector_service_task_templated_bpmn, admin_headers, monkeypatch
):
    """`serviceUrl` kann `{platzhalter}` aus den aktuellen Prozessdaten referenzieren
    (P12-S2, Grundlage für migration-service's pro-Transfer unterschiedliche
    Schritt-Endpunkte) - hier `{transfer_id}`, gesetzt über `initial_data`."""
    called_urls = []

    def stub(request: httpx.Request) -> httpx.Response:
        called_urls.append(str(request.url))
        return httpx.Response(200, json={"result": "ok"})

    monkeypatch.setattr(
        main, "_connector_http_client", httpx.Client(transport=httpx.MockTransport(stub))
    )

    definition_id = _upload_definition(
        client,
        connector_service_task_templated_bpmn,
        name="ConnectorCallTemplated",
        headers=admin_headers,
    ).json()["id"]
    response = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice", "initial_data": {"transfer_id": "abc-123"}},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201
    assert called_urls == ["http://connector-stub.invalid/transfers/abc-123/steps/lock"]


def test_retry_instance_resumes_after_a_failed_connector_call(
    connector_service_task_bpmn, admin_headers, monkeypatch
):
    # Eigener `TestClient` mit `raise_server_exceptions=False` statt der geteilten
    # `client`-Fixture: Starlettes Default-Verhalten reicht eine unbehandelte
    # Exception zu Debug-Zwecken direkt an den Aufrufer durch, statt sie (wie ein
    # echter uvicorn-Prozess) als reguläre 500-Antwort zurückzugeben - genau diese
    # reale 500-Antwort will dieser Test aber tatsächlich sehen und weiterverarbeiten.
    with TestClient(
        app, raise_server_exceptions=False, headers={"X-DMS-Principal": "workflow-service-tests"}
    ) as client:
        attempts = {"count": 0}

        def stub(request: httpx.Request) -> httpx.Response:
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise httpx.ConnectError("Ziel nicht erreichbar", request=request)
            return httpx.Response(200, json={"result": "ok"})

        monkeypatch.setattr(
            main, "_connector_http_client", httpx.Client(transport=httpx.MockTransport(stub))
        )

        definition_id = _upload_definition(
            client, connector_service_task_bpmn, name="ConnectorCallRetry", headers=admin_headers
        ).json()["id"]
        start_response = client.post(
            f"/process-definitions/{definition_id}/instances",
            json={"created_by": "alice"},
            headers={"X-DMS-Principal": "alice"},
        )
        # A connector that can't be reached is a transient fault: 503 since
        # P106-S1 (dms_common.faults, ADR 0290), 500 before.
        assert start_response.status_code == 503

        instance_id = client.get("/instances").json()[0]["id"]
        assert client.get(f"/instances/{instance_id}").json()["status"] == "running"

        retry_response = client.post(f"/instances/{instance_id}/retry")
    assert retry_response.status_code == 200
    assert retry_response.json()["status"] == "completed"
    assert attempts["count"] == 2


def test_retry_instance_on_completed_instance_returns_409(client, no_tasks_bpmn, admin_headers):
    definition_id = _upload_definition(
        client, no_tasks_bpmn, name="NoTasksRetry", headers=admin_headers
    ).json()["id"]
    instance_id = client.post(
        f"/process-definitions/{definition_id}/instances",
        json={"created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()["id"]

    response = client.post(f"/instances/{instance_id}/retry")
    assert response.status_code == 409


def test_retry_unknown_instance_returns_404(client):
    response = client.post("/instances/does-not-exist/retry")
    assert response.status_code == 404


def test_retry_instance_requires_principal_header(no_tasks_bpmn, admin_headers):
    """P62-S2: previously ungated - the sibling `start_instance`/`complete_task`
    endpoints already require `workflow.write` (ADR 0074), `retry` was the
    one left behind."""
    with TestClient(app) as anonymous_client:
        definition_id = _upload_definition(
            anonymous_client, no_tasks_bpmn, name="NoTasksRetryAuth", headers=admin_headers
        ).json()["id"]
        instance_id = anonymous_client.post(
            f"/process-definitions/{definition_id}/instances",
            json={"created_by": "alice"},
            headers={"X-DMS-Principal": "workflow-service-tests"},
        ).json()["id"]

        response = anonymous_client.post(f"/instances/{instance_id}/retry")
    assert response.status_code == 401


def test_metrics_report_the_p88_s2b_sensors(client):
    """P88-S2b: running instances (computed on scrape) and the escalation
    counter (the sensor config is unreachable in tests: fail-open, all on)."""
    text = client.get("/metrics").text
    assert "workflow_instances_running " in text
    assert "# TYPE workflow_tasks_escalated_total counter" in text


def test_p88_s2c_breakdown_is_off_by_default_and_on_with_its_cost_level(client):
    """P88-S2c: workflow.instances.by_definition is declared level 5 and off by default, so it stays
    off under "monitor everything" until a `cost:5` override switches it on
    (set directly on the running app's config client)."""
    from workflow_service.main import app as running_app

    declared = {d["name"]: d for d in running_app.state.sensor_registry.declarations()}
    spec = declared["workflow.instances.by_definition"]
    assert (spec["cost"], spec["default_enabled"]) == (5, False)

    config = running_app.state.sensor_config_client

    def active() -> bool:
        return config.is_active(
            spec["name"], group=spec["group"], cost=spec["cost"], default_enabled=False
        )

    assert active() is False
    config._overrides = {"cost:5": True}
    try:
        assert active() is True
    finally:
        config._overrides = {}
