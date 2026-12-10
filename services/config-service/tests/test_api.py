"""Konfigurationsimport/-export (7.3, P12-S3). Läuft wie `webdav-connector`/
`migration-service` gegen den echten, per docker-compose laufenden Container
(kein In-Prozess-`TestClient`) - `config-service` selbst hat kein eigenes
Postgres-Schema, jede Kategorie wird direkt gegen den echten Owner-Service
(object-type-service/workflow-service/permission-service/monitoring-service)
gelesen/geschrieben, kein Mocking der Nachbar-Services."""

import os
import uuid

import httpx

# Eigenständig gelesen statt aus conftest importiert (siehe dortiger
# Kommentar: `from conftest import x` ist mit `--import-mode=importlib`
# über Testmodule hinweg nicht zuverlässig, gleiches Muster wie
# workflow-service/test_federation.py).
CONFIG_SERVICE_URL = os.environ.get("TEST_CONFIG_SERVICE_URL", "http://localhost:8029")
PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
WORKFLOW_SERVICE_URL = os.environ.get("TEST_WORKFLOW_SERVICE_URL", "http://localhost:8014")
OBJECT_TYPE_SERVICE_URL = os.environ.get("TEST_OBJECT_TYPE_SERVICE_URL", "http://localhost:8007")
AUTH_SERVICE_URL = os.environ.get("TEST_AUTH_SERVICE_URL", "http://localhost:8003")
REGISTRY_SERVICE_URL = os.environ.get("TEST_REGISTRY_SERVICE_URL", "http://localhost:8001")
DOCUMENT_SERVICE_URL = os.environ.get("TEST_DOCUMENT_SERVICE_URL", "http://localhost:8006")
FOLDER_SERVICE_URL = os.environ.get("TEST_FOLDER_SERVICE_URL", "http://localhost:8008")
MONITORING_SERVICE_URL = os.environ.get("TEST_MONITORING_SERVICE_URL", "http://localhost:8026")


def _client() -> httpx.Client:
    """Default `X-DMS-Principal` (Phase 61 Session 3, ADR 0188) -
    `config-service-tests` is granted `admin.config_read` in `conftest.py`
    (`_grant_export_read_permission`), needed since `GET /config/export`/
    `POST /config/compare` are no longer ungated."""
    # 60 s (P109-S4b): a full export reads three layouts per object type,
    # and a long-lived dev stack holds thousands of test types (~30 s).
    return httpx.Client(
        base_url=CONFIG_SERVICE_URL,
        timeout=60.0,
        headers={"X-DMS-Principal": "config-service-tests"},
    )


def test_healthz():
    with _client() as client:
        response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["service"] == "config-service"


def test_export_returns_all_categories_by_default():
    with _client() as client:
        response = client.get("/config/export")
    assert response.status_code == 200
    body = response.json()
    assert body["schema_version"] == "1.0"
    for category in (
        "object_types",
        "workflows",
        "dmn_definitions",
        "business_calendars",
        "roles",
        "approval_config",
        "realm_roles",
    ):
        assert body[category] is not None
    assert body["sensor_config"] is not None
    assert "global_default" in body["sensor_config"]
    assert body["federation_config"] is not None
    assert "min_compatible_peer_version" in body["federation_config"]
    assert body["branding_config"] is not None
    assert "product_name" in body["branding_config"]
    # P105-S25 (ADR 0286): the accessibility statement's operator part.
    assert body["accessibility_config"] is not None
    assert "contact_email" in body["accessibility_config"]
    # P105-S28 (ADR 0287): Fachverfahren clients, never with a secret.
    assert body["integration_clients"] is not None
    assert all("secret" not in str(sorted(c)) for c in body["integration_clients"])


def test_export_with_categories_filter_returns_only_requested():
    with _client() as client:
        response = client.get("/config/export", params={"categories": "roles"})
    assert response.status_code == 200
    body = response.json()
    assert body["roles"] is not None
    assert body["object_types"] is None
    assert body["workflows"] is None
    assert body["dmn_definitions"] is None
    assert body["business_calendars"] is None
    assert body["approval_config"] is None
    assert body["sensor_config"] is None
    assert body["federation_config"] is None
    assert body["branding_config"] is None


def test_export_with_unknown_category_returns_422():
    with _client() as client:
        response = client.get("/config/export", params={"categories": "does-not-exist"})
    assert response.status_code == 422


def test_export_without_principal_header_returns_401():
    """Phase 61 Session 3 (ADR 0188) - `GET /config/export` previously had no
    permission check at all, see `_require_export_permission`'s docstring."""
    with _client() as client:
        response = client.get("/config/export", headers={"X-DMS-Principal": ""})
    assert response.status_code == 401


def test_export_with_unauthorized_principal_returns_403():
    with _client() as client:
        response = client.get(
            "/config/export", headers={"X-DMS-Principal": "irgendein-nutzer-ohne-rolle"}
        )
    assert response.status_code == 403


def test_compare_without_principal_header_returns_401():
    with _client() as client:
        response = client.post(
            "/config/compare",
            json={"compare": {"schema_version": "1.0", "exported_at": "2026-01-01T00:00:00Z"}},
            headers={"X-DMS-Principal": ""},
        )
    assert response.status_code == 401


def test_compare_with_unauthorized_principal_returns_403():
    with _client() as client:
        response = client.post(
            "/config/compare",
            json={"compare": {"schema_version": "1.0", "exported_at": "2026-01-01T00:00:00Z"}},
            headers={"X-DMS-Principal": "irgendein-nutzer-ohne-rolle"},
        )
    assert response.status_code == 403


def test_compare_identical_document_against_itself_reports_no_differences():
    with _client() as client:
        exported = client.get("/config/export", params={"categories": "roles"}).json()
        response = client.post(
            "/config/compare",
            json={"compare": exported, "base": exported, "categories": ["roles"]},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["categories"]["roles"]["differing"] == {}
    assert body["categories"]["roles"]["only_in_base"] == []
    assert body["categories"]["roles"]["only_in_compare"] == []


def test_compare_without_base_uses_own_live_export():
    """7.5-Anwendungsfall: "was würde sich ändern, wenn ich dieses Dokument
    importiere" - `base` weglassen zieht den eigenen aktuellen Stand heran."""
    role_name = f"config-compare-test-{uuid.uuid4().hex[:8]}"
    with _client() as client:
        response = client.post(
            "/config/compare",
            json={
                "compare": {
                    "schema_version": "1.0",
                    "exported_at": "2026-01-01T00:00:00Z",
                    "roles": [{"name": role_name, "description": "d", "permissions": ["read"]}],
                },
                "categories": ["roles"],
            },
        )
    assert response.status_code == 200
    body = response.json()
    # Eigener Live-Export enthält bereits diverse Rollen aus dem laufenden
    # Dev-Stack - nur prüfen, dass die neue Rolle als "nur in compare" auftaucht
    # und nicht faelschlich unter "nur in base" erscheint.
    assert body["categories"]["roles"]["only_in_compare"] == [role_name]
    assert role_name not in body["categories"]["roles"]["only_in_base"]


def test_compare_detects_differing_role_permissions():
    role_name = f"config-compare-diff-{uuid.uuid4().hex[:8]}"
    base = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "roles": [{"name": role_name, "description": "d", "permissions": ["read"]}],
    }
    compare_doc = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "roles": [{"name": role_name, "description": "d", "permissions": ["read", "write"]}],
    }
    with _client() as client:
        response = client.post(
            "/config/compare",
            json={"base": base, "compare": compare_doc, "categories": ["roles"]},
        )
    assert response.status_code == 200
    differing = response.json()["categories"]["roles"]["differing"]
    assert differing[role_name]["permissions"] == {"base": ["read"], "compare": ["read", "write"]}


def test_compare_matches_names_via_ignore_regex():
    suffix = uuid.uuid4().hex[:8]
    base_name = f"100_delta_test_{suffix}"
    compare_name = f"101__delta_test_{suffix}"
    base = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "roles": [{"name": base_name, "description": "d", "permissions": ["read"]}],
    }
    compare_doc = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "roles": [{"name": compare_name, "description": "d", "permissions": ["read"]}],
    }
    with _client() as client:
        without_regex = client.post(
            "/config/compare",
            json={"base": base, "compare": compare_doc, "categories": ["roles"]},
        )
        with_regex = client.post(
            "/config/compare",
            json={
                "base": base,
                "compare": compare_doc,
                "categories": ["roles"],
                "ignore_regex": {"*": r"^\d+_+"},
            },
        )
    assert without_regex.json()["categories"]["roles"]["only_in_base"] == [base_name]
    assert without_regex.json()["categories"]["roles"]["only_in_compare"] == [compare_name]
    with_regex_roles = with_regex.json()["categories"]["roles"]
    assert with_regex_roles["only_in_base"] == []
    assert with_regex_roles["only_in_compare"] == []
    assert with_regex_roles["identical"] == [base_name]


def test_compare_with_invalid_ignore_regex_returns_422():
    with _client() as client:
        response = client.post(
            "/config/compare",
            json={
                "compare": {"schema_version": "1.0", "exported_at": "2026-01-01T00:00:00Z"},
                "ignore_regex": {"*": "("},
            },
        )
    assert response.status_code == 422


def test_compare_with_unknown_category_returns_422():
    with _client() as client:
        response = client.post(
            "/config/compare",
            json={
                "compare": {"schema_version": "1.0", "exported_at": "2026-01-01T00:00:00Z"},
                "categories": ["does-not-exist"],
            },
        )
    assert response.status_code == 422


def test_import_without_principal_header_returns_403():
    """Explicit empty `X-DMS-Principal` override (Phase 61 Session 3) -
    `_client()`'s default header would otherwise always send one, defeating
    this test's own "without header" premise."""
    with _client() as client:
        response = client.post(
            "/config/import",
            json={"schema_version": "1.0", "exported_at": "2026-01-01T00:00:00Z"},
            headers={"X-DMS-Principal": ""},
        )
    assert response.status_code == 403


def test_import_with_unauthorized_principal_returns_403():
    with _client() as client:
        response = client.post(
            "/config/import",
            json={"schema_version": "1.0", "exported_at": "2026-01-01T00:00:00Z"},
            headers={"X-DMS-Principal": "irgendein-nutzer-ohne-rolle"},
        )
    assert response.status_code == 403


def test_import_with_fleet_agent_key_no_longer_bypasses_rbac_on_config_import():
    """P17-S1: `POST /config/import` verlangt seit der Trennung von
    `POST /config/fleet-import` ausschließlich RBAC - ein Fleet-Agent-
    Schlüssel ohne `X-DMS-Principal` wird hier jetzt abgelehnt (vorher, als
    beide Zugriffswege denselben Pfad teilten, war das ein Bypass). Explicit
    empty `X-DMS-Principal` override (Phase 61 Session 3) - `_client()`'s
    default header would otherwise always send one, defeating this test's
    own "without header" premise."""
    with _client() as client:
        response = client.post(
            "/config/import",
            json={"schema_version": "1.0", "exported_at": "2026-01-01T00:00:00Z"},
            headers={"Authorization": "Bearer dev-fleet-agent-key", "X-DMS-Principal": ""},
        )
    assert response.status_code == 403


def test_fleet_import_with_fleet_agent_key_bypasses_rbac():
    """3a/P13-S2, seit P17-S1 unter eigenem Pfad `POST /config/fleet-import`:
    derselbe installationsweite Fleet-Agent-Schlüssel wie bei license-service
    (`DMS_FLEET_AGENT_API_KEY`, hier per Compose-Default `dev-fleet-agent-key`
    im gebündelten Dev-/Test-Stack) - kein `X-DMS-Principal` nötig."""
    with _client() as client:
        response = client.post(
            "/config/fleet-import",
            json={"schema_version": "1.0", "exported_at": "2026-01-01T00:00:00Z"},
            headers={"Authorization": "Bearer dev-fleet-agent-key"},
        )
    assert response.status_code == 200


def test_fleet_import_of_an_invalid_document_is_422():
    """P105-S52: a template without `exported_at` was a 500."""
    with _client() as client:
        response = client.post(
            "/config/fleet-import",
            json={"schema_version": "1.0", "object_types": []},
            headers={"Authorization": "Bearer dev-fleet-agent-key"},
        )
    assert response.status_code == 422, response.text
    assert any(e["loc"] == ["exported_at"] for e in response.json()["detail"])


def test_fleet_import_with_wrong_fleet_agent_key_returns_403():
    with _client() as client:
        response = client.post(
            "/config/fleet-import",
            json={"schema_version": "1.0", "exported_at": "2026-01-01T00:00:00Z"},
            headers={"Authorization": "Bearer not-the-right-key"},
        )
    assert response.status_code == 403


def test_fleet_import_without_any_header_returns_403():
    with _client() as client:
        response = client.post(
            "/config/fleet-import",
            json={"schema_version": "1.0", "exported_at": "2026-01-01T00:00:00Z"},
        )
    assert response.status_code == 403


def test_import_with_unsupported_schema_version_returns_422(authorized_principal):
    with _client() as client:
        response = client.post(
            "/config/import",
            json={"schema_version": "99.0", "exported_at": "2026-01-01T00:00:00Z"},
            headers={"X-DMS-Principal": authorized_principal},
        )
    assert response.status_code == 422


def test_import_returns_applied_status_by_default(authorized_principal):
    """Seit P17-S3 (4.3/14.2) liefert `POST /config/import` das gegatete
    `ImportActionResult` - ohne aktivierte Genehmigungspflicht (Default)
    bleibt das Verhalten unverändert: sofortige Anwendung, `status="applied"`,
    `result` sofort gesetzt."""
    role_name = f"config-import-applied-{uuid.uuid4().hex[:8]}"
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "roles": [{"name": role_name, "description": "d", "permissions": ["read"]}],
    }
    with _client() as client:
        response = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "applied"
    assert body["approval_request_id"] is None
    assert body["result"]["results"]["roles"]["created"] == 1


def test_import_with_approval_required_defers_execution(authorized_principal):
    """Vier-Augen-Vorbelegung des eGov-Pakets (14.2 "Konfigurationsimport") -
    mit aktivierter Genehmigungspflicht wird NICHT sofort importiert, echte
    Integration gegen den lokal laufenden permission-service, gleiches "kein
    Mocking von Sibling-Services"-Muster wie document-service's
    `test_force_release_with_approval_required_defers_execution`."""
    role_name = f"config-import-pending-{uuid.uuid4().hex[:8]}"
    # Gegatet seit P32-S1 (ADR 0130) - reuses the running `config-service`
    # container's own bootstrapped principal (`main.py::
    # _ensure_bootstrap_permissions`, granted `domain-admin-users` at
    # startup), same reuse pattern as `migration-service`'s tests.
    config_admin_headers = {"X-DMS-Principal": "config-service"}
    httpx.put(
        f"{PERMISSION_SERVICE_URL}/approval-config/config.import",
        json={"requires_approval": True},
        headers=config_admin_headers,
    )
    try:
        payload = {
            "schema_version": "1.0",
            "exported_at": "2026-01-01T00:00:00Z",
            "roles": [{"name": role_name, "description": "d", "permissions": ["read"]}],
        }
        with _client() as client:
            response = client.post(
                "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
            )
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "pending_approval"
        assert body["result"] is None
        assert body["approval_request_id"] is not None

        # Keine sofortige Ausführung - die Rolle ist (noch) nicht angelegt.
        # Die tatsächliche Anwendung folgt asynchron über consumer.py, sobald
        # das Approval-Event eintrifft (siehe test_consumer.py).
        with httpx.Client(base_url=PERMISSION_SERVICE_URL) as permission_client:
            roles = permission_client.get("/roles").json()
        assert role_name not in [r["name"] for r in roles]

        with httpx.Client(base_url=PERMISSION_SERVICE_URL) as permission_client:
            permission_client.post(
                f"/approval-requests/{body['approval_request_id']}/reject",
                json={"rejected_by": "supervisor"},
                headers={"X-DMS-Principal": "supervisor"},
            )
    finally:
        httpx.put(
            f"{PERMISSION_SERVICE_URL}/approval-config/config.import",
            json={"requires_approval": False},
            headers=config_admin_headers,
        )


def test_import_role_creates_then_updates_by_name(authorized_principal):
    role_name = f"config-import-test-{uuid.uuid4().hex[:8]}"
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "roles": [{"name": role_name, "description": "erste Version", "permissions": ["read"]}],
    }
    with _client() as client:
        first = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
        assert first.status_code == 200
        assert first.json()["result"]["results"]["roles"] == {
            "created": 1,
            "updated": 0,
            "skipped": 0,
            "errors": [],
        }

        payload["roles"][0]["description"] = "zweite Version"
        payload["roles"][0]["permissions"] = ["read", "write"]
        second = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
        assert second.status_code == 200
        assert second.json()["result"]["results"]["roles"] == {
            "created": 0,
            "updated": 1,
            "skipped": 0,
            "errors": [],
        }

    with httpx.Client(base_url=PERMISSION_SERVICE_URL) as permission_client:
        roles = permission_client.get("/roles").json()
    role = next(r for r in roles if r["name"] == role_name)
    assert role["description"] == "zweite Version"
    assert role["permissions"] == ["read", "write"]


def test_import_object_type_roundtrips_classification_level(authorized_principal):
    """Verschlusssachen-Einstufung (2.5, P15-S1, mehrstufig seit P17-S2/14.2)
    - `classification_level` muss den Export/Import-Roundtrip überleben,
    sonst geht die Einstufung einer Dokumentklasse beim Verteilen einer
    Konfiguration stillschweigend verloren (echter, bei P15-S1 selbst
    gefundener Bug in `ObjectTypeExport`/`_OBJECT_TYPE_MUTABLE_FIELDS` für das
    damals noch binäre `is_classified` - dieselbe Klasse Fehler wäre beim
    P17-S2-Umbenennen ebenso leicht wieder möglich gewesen)."""
    type_name = f"config-import-classified-{uuid.uuid4().hex[:8]}"
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "object_types": [
            {
                "name": type_name,
                "applies_to": "document",
                "classification_level": "VS-VERTRAULICH",
            }
        ],
    }
    with _client() as client:
        first = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
        assert first.status_code == 200
        assert first.json()["result"]["results"]["object_types"]["created"] == 1

    with httpx.Client(base_url=OBJECT_TYPE_SERVICE_URL) as object_type_client:
        created = next(
            t for t in object_type_client.get("/object-types").json() if t["name"] == type_name
        )
        assert created["classification_level"] == "VS-VERTRAULICH"

    with _client() as client:
        payload["object_types"][0]["classification_level"] = None
        second = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
        assert second.status_code == 200
        assert second.json()["result"]["results"]["object_types"]["updated"] == 1

    with httpx.Client(base_url=OBJECT_TYPE_SERVICE_URL) as object_type_client:
        updated = next(
            t for t in object_type_client.get("/object-types").json() if t["name"] == type_name
        )
        assert updated["classification_level"] is None

    with _client() as client:
        export = client.get("/config/export", params={"categories": "object_types"})
    exported = next(t for t in export.json()["object_types"] if t["name"] == type_name)
    assert exported["classification_level"] is None


def test_import_and_export_roundtrip_status_transitions(authorized_principal):
    """P88-S3: `status_transitions` were missing from `ObjectTypeExport` and
    `_OBJECT_TYPE_MUTABLE_FIELDS`, so distributing a configuration silently
    dropped every status-transition rule - the same class of bug as the
    classification level above."""
    type_name = f"config-import-transitions-{uuid.uuid4().hex[:8]}"
    transitions = [{"from": "open", "to": "closed", "requiredAttributes": ["Abschlussvermerk"]}]
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "object_types": [
            {
                "name": type_name,
                "applies_to": "folder",
                "attributes": [{"name": "Abschlussvermerk", "type": "string"}],
                "status_transitions": transitions,
            }
        ],
    }
    with _client() as client:
        created = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
        assert created.json()["result"]["results"]["object_types"]["created"] == 1
        # A second import updates (the update path has its own field list).
        payload["object_types"][0]["status_transitions"] = [
            {**transitions[0], "requiredAttributes": []}
        ]
        updated = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
        assert updated.json()["result"]["results"]["object_types"]["updated"] == 1
        export = client.get("/config/export", params={"categories": "object_types"})

    exported = next(t for t in export.json()["object_types"] if t["name"] == type_name)
    assert exported["status_transitions"] == [
        {"from": "open", "to": "closed", "requiredAttributes": []}
    ]


def test_import_and_export_roundtrip_metadata_mappings(authorized_principal):
    """P90-S5 (ADR 0258): embedded-metadata mappings travel with the type, on
    create and on update."""
    type_name = f"config-import-mappings-{uuid.uuid4().hex[:8]}"
    mapping = {"source": "title", "attribute": "Betreff", "overwrite": "if_empty"}
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "object_types": [
            {
                "name": type_name,
                "applies_to": "document",
                "attributes": [{"name": "Betreff", "type": "string"}],
                "metadata_mappings": [mapping],
            }
        ],
    }
    with _client() as client:
        created = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
        assert created.json()["result"]["results"]["object_types"]["created"] == 1
        payload["object_types"][0]["metadata_mappings"] = [{**mapping, "overwrite": "always"}]
        updated = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
        assert updated.json()["result"]["results"]["object_types"]["updated"] == 1
        export = client.get("/config/export", params={"categories": "object_types"})

    exported = next(t for t in export.json()["object_types"] if t["name"] == type_name)
    assert exported["metadata_mappings"] == [{**mapping, "overwrite": "always"}]


def test_office_properties_travel_and_an_older_export_keeps_them(authorized_principal):
    """P108-S7 (ADR 0292): the type's Office properties go out with the export
    and in with an import; an entry without them leaves them as they are."""
    type_name = f"config-import-office-{uuid.uuid4().hex[:8]}"
    office = [{"field": "kennzeichen"}, {"field": "attr:Betreff", "property": "Betreff"}]
    entry = {
        "name": type_name,
        "applies_to": "document",
        "attributes": [{"name": "Betreff", "type": "string"}],
        "office_properties": office,
    }
    payload = {"schema_version": "1.0", "exported_at": "2026-01-01T00:00:00Z",
               "object_types": [entry]}  # fmt: skip
    headers = {"X-DMS-Principal": authorized_principal}
    with _client() as client:
        created = client.post("/config/import", json=payload, headers=headers)
        assert created.json()["result"]["results"]["object_types"]["created"] == 1
        older = {k: v for k, v in entry.items() if k != "office_properties"}
        client.post("/config/import", json={**payload, "object_types": [older]}, headers=headers)
        export = client.get("/config/export", params={"categories": "object_types"})
    exported = next(t for t in export.json()["object_types"] if t["name"] == type_name)
    assert exported["office_properties"] == office


def test_import_keeps_or_sets_the_einvoice_type(authorized_principal):
    """P103-S2 (ADR 0280): `einvoice_default` and e-invoice mappings travel
    with the type; an entry without the field (an older export) leaves the
    installation's setting as it is."""
    type_name = f"config-import-einvoice-{uuid.uuid4().hex[:8]}"
    entry = {
        "name": type_name,
        "applies_to": "document",
        "attributes": [{"name": "Bruttobetrag", "type": "decimal"}],
        "metadata_mappings": [
            {
                "source": "einvoice.gross_amount",
                "attribute": "Bruttobetrag",
                "overwrite": "if_empty",
            }
        ],
        "einvoice_default": True,
    }
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "object_types": [entry],
    }
    admin = {"X-DMS-Principal": "config-service"}
    try:
        with _client() as client:
            created = client.post(
                "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
            )
            assert created.json()["result"]["results"]["object_types"]["created"] == 1, created.text
            without = {k: v for k, v in entry.items() if k != "einvoice_default"}
            client.post(
                "/config/import",
                json={**payload, "object_types": [without]},
                headers={"X-DMS-Principal": authorized_principal},
            )
            export = client.get("/config/export", params={"categories": "object_types"}).json()
        exported = next(t for t in export["object_types"] if t["name"] == type_name)
        assert exported["einvoice_default"] is True
        assert exported["metadata_mappings"][0]["source"] == "einvoice.gross_amount"
    finally:
        # Never leave a test type as the installation's e-invoice type.
        for t in httpx.get(f"{OBJECT_TYPE_SERVICE_URL}/object-types").json():
            if t["name"] == type_name:
                httpx.delete(f"{OBJECT_TYPE_SERVICE_URL}/object-types/{t['id']}", headers=admin)


def test_import_carries_the_preservation_mode(authorized_principal):
    """P104-S2 (ADR 0279): `preservation` travels with the type; an entry
    without it (an older export) leaves the installation's mode as it is."""
    type_name = f"config-import-preservation-{uuid.uuid4().hex[:8]}"
    entry = {"name": type_name, "applies_to": "document", "preservation": "on_close"}
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "object_types": [entry],
    }
    admin = {"X-DMS-Principal": "config-service"}
    try:
        with _client() as client:
            created = client.post(
                "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
            )
            assert created.json()["result"]["results"]["object_types"]["created"] == 1, created.text
            without = {k: v for k, v in entry.items() if k != "preservation"}
            client.post(
                "/config/import",
                json={**payload, "object_types": [without]},
                headers={"X-DMS-Principal": authorized_principal},
            )
            export = client.get("/config/export", params={"categories": "object_types"}).json()
        exported = next(t for t in export["object_types"] if t["name"] == type_name)
        assert exported["preservation"] == "on_close"
    finally:
        for t in httpx.get(f"{OBJECT_TYPE_SERVICE_URL}/object-types").json():
            if t["name"] == type_name:
                httpx.delete(f"{OBJECT_TYPE_SERVICE_URL}/object-types/{t['id']}", headers=admin)


def _dmn_xml(decision_id: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="https://www.omg.org/spec/DMN/20191111/MODEL/"
             id="Definitions_1" name="definitions"
             namespace="http://camunda.org/schema/1.0/dmn">
  <decision id="{decision_id}" name="Testentscheidung">
    <decisionTable id="DecisionTable_1" hitPolicy="UNIQUE">
      <input id="Input_1" label="Betrag">
        <inputExpression id="InputExpression_1" typeRef="number">
          <text>amount</text>
        </inputExpression>
      </input>
      <output id="Output_1" label="Stufe" name="level" typeRef="string" />
      <rule id="Rule_1">
        <inputEntry id="InputEntry_1"><text>&lt; 1000</text></inputEntry>
        <outputEntry id="OutputEntry_1"><text>"sachbearbeiter"</text></outputEntry>
      </rule>
    </decisionTable>
  </decision>
</definitions>
"""


def test_import_dmn_definition_creates_new_version_at_workflow_service(authorized_principal):
    """7.1/7.3 (P14-S4): `dmn_definitions` ist eine reguläre Kategorie wie
    `workflows` - workflow-service versioniert beim Hochladen unter demselben
    Namen automatisch neu (siehe `apply_dmn_definitions`), jeder Import zählt
    also als "created"."""
    name = f"config-import-dmn-test-{uuid.uuid4().hex[:8]}"
    decision_id = f"decision-{uuid.uuid4().hex[:8]}"
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "dmn_definitions": [{"name": name, "dmn_xml": _dmn_xml(decision_id)}],
    }
    with _client() as client:
        first = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
        assert first.status_code == 200
        assert first.json()["result"]["results"]["dmn_definitions"] == {
            "created": 1,
            "updated": 0,
            "skipped": 0,
            "errors": [],
        }

        second = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
        assert second.status_code == 200
        assert second.json()["result"]["results"]["dmn_definitions"]["created"] == 1

    with httpx.Client(base_url=WORKFLOW_SERVICE_URL) as workflow_client:
        definitions = workflow_client.get("/dmn-definitions", params={"name": name}).json()
    assert [d["version"] for d in definitions] == [2, 1]
    assert definitions[0]["decision_id"] == decision_id


def test_import_business_calendar_creates_then_updates_by_name(authorized_principal):
    """7.1/7.3 (P14-S5): `business_calendars` ist - anders als `workflows`/
    `dmn_definitions` - eine Upsert-Kategorie wie `roles` (siehe
    `apply_business_calendars`), kein Versionierungsmuster."""
    name = f"config-import-cal-test-{uuid.uuid4().hex[:8]}"
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "business_calendars": [
            {"name": name, "non_working_dates": ["2026-12-25"], "is_default": False}
        ],
    }
    with _client() as client:
        first = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
        assert first.status_code == 200
        assert first.json()["result"]["results"]["business_calendars"] == {
            "created": 1,
            "updated": 0,
            "skipped": 0,
            "errors": [],
        }

        payload["business_calendars"][0]["non_working_dates"] = ["2026-12-25", "2026-12-26"]
        second = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
        assert second.status_code == 200
        assert second.json()["result"]["results"]["business_calendars"] == {
            "created": 0,
            "updated": 1,
            "skipped": 0,
            "errors": [],
        }

    with httpx.Client(base_url=WORKFLOW_SERVICE_URL) as workflow_client:
        calendars = workflow_client.get("/business-calendars").json()
    calendar = next(c for c in calendars if c["name"] == name)
    assert calendar["non_working_dates"] == ["2026-12-25", "2026-12-26"]


def test_import_approval_config_is_upsert(authorized_principal):
    action_type = f"config.import.test.{uuid.uuid4().hex[:8]}"
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "approval_config": [{"action_type": action_type, "requires_approval": True}],
    }
    with _client() as client:
        response = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
    assert response.status_code == 200
    assert response.json()["result"]["results"]["approval_config"] == {
        "created": 0,
        "updated": 1,
        "skipped": 0,
        "errors": [],
    }

    with httpx.Client(base_url=PERMISSION_SERVICE_URL) as permission_client:
        configs = permission_client.get("/approval-config").json()
    entry = next(c for c in configs if c["action_type"] == action_type)
    assert entry["requires_approval"] is True


def test_export_import_roundtrip_preserves_role_count(authorized_principal):
    with _client() as client:
        exported = client.get("/config/export", params={"categories": "roles"}).json()
        reimport = client.post(
            "/config/import",
            json=exported,
            params={"categories": "roles"},
            headers={"X-DMS-Principal": authorized_principal},
        )
    assert reimport.status_code == 200
    result = reimport.json()["result"]["results"]["roles"]
    # Every existing role is found by name -> no duplicates (upsert, 7.3).
    # Since P89-S3 an unchanged role is skipped instead of rewritten, so a
    # round trip of the live state touches nothing.
    assert result["created"] == 0
    assert result["errors"] == []
    assert result["updated"] == 0
    assert result["skipped"] == len(exported["roles"])


def test_import_realm_roles_creates_new_keycloak_realm_role(authorized_principal):
    """14.1/P17-S1: `realm_roles` ist eine Namensliste, keine `RoleExport`-
    artige Kategorie - Anwendung erfolgt über `auth-service`s
    `POST /realm-roles` (idempotent, `create_realm_role(..., skip_exists=True)`)."""
    role_name = f"config-import-realm-role-{uuid.uuid4().hex[:8]}"
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "realm_roles": [role_name],
    }
    with _client() as client:
        response = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
    assert response.status_code == 200
    assert response.json()["result"]["results"]["realm_roles"] == {
        "created": 0,
        "updated": 1,
        "skipped": 0,
        "errors": [],
    }

    with httpx.Client(base_url=AUTH_SERVICE_URL) as auth_client:
        roles = auth_client.get("/realm-roles").json()
    assert role_name in [r["name"] for r in roles]

    with _client() as client:
        export = client.get("/config/export", params={"categories": "realm_roles"})
    assert role_name in export.json()["realm_roles"]


def test_import_federation_config_updates_workflow_service(authorized_principal):
    """7.4/P13-S3: Versionskompatibilitätsspanne ist jetzt eine reguläre
    7.3-Kategorie - Import wirkt tatsächlich auf `workflow-service`."""
    new_version = f"9.{uuid.uuid4().hex[:6]}"
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "federation_config": {"version": new_version, "min_compatible_peer_version": "1.0"},
    }
    with _client() as client:
        response = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
    assert response.status_code == 200
    assert response.json()["result"]["results"]["federation_config"] == {
        "created": 0,
        "updated": 1,
        "skipped": 0,
        "errors": [],
    }

    with httpx.Client(base_url=WORKFLOW_SERVICE_URL) as workflow_client:
        config = workflow_client.get("/federation/config").json()
    assert config["version"] == new_version


def test_import_branding_config_updates_registry_service(authorized_principal):
    """P69-S2/ADR 0201: `branding_config` ist eine reguläre 7.3-Kategorie -
    Import wirkt tatsächlich auf `registry-service`. Singleton-Zeile,
    geteilt mit jedem anderen Test dieses Moduls - stellt den vorherigen
    Stand am Ende wieder her, gleiches Muster wie `workflow-service`'s
    `test_update_federation_config_round_trip`."""
    with httpx.Client(base_url=REGISTRY_SERVICE_URL) as registry_client:
        previous = registry_client.get("/installation/branding").json()

    new_product_name = f"P69-S2-Test-{uuid.uuid4().hex[:8]}"
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "branding_config": {
            "product_name": new_product_name,
            "accent_color": "#abcdef",
            "logo_url": None,
        },
    }
    try:
        with _client() as client:
            response = client.post(
                "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
            )
        assert response.status_code == 200
        assert response.json()["result"]["results"]["branding_config"] == {
            "created": 0,
            "updated": 1,
            "skipped": 0,
            "errors": [],
        }

        with httpx.Client(base_url=REGISTRY_SERVICE_URL) as registry_client:
            config = registry_client.get("/installation/branding").json()
        assert config["product_name"] == new_product_name
        assert config["accent_color"] == "#abcdef"
    finally:
        with httpx.Client(base_url=REGISTRY_SERVICE_URL) as registry_client:
            registry_client.put(
                "/installation/branding",
                json={
                    "product_name": previous["product_name"],
                    "accent_color": previous["accent_color"],
                    "logo_url": previous["logo_url"],
                },
                headers={"X-DMS-Principal": authorized_principal},
            )


def test_import_deletion_reason_catalog_merges_additively(authorized_principal):
    """P80-S2: unlike every other category, `deletion_reason_catalogs` is an
    additive MERGE, not a replace - a repeated import (or a second config
    package) must extend, not clobber, an installation's own existing
    catalog entries. Fanned out to both owner services (ADR 0112)."""
    with httpx.Client(base_url=DOCUMENT_SERVICE_URL) as document_client:
        previous_document = document_client.get("/retention-config").json()
    with httpx.Client(base_url=FOLDER_SERVICE_URL) as folder_client:
        previous_folder = folder_client.get("/retention-config").json()

    reason_a = f"P80S2-Grund-A-{uuid.uuid4().hex[:8]}"
    reason_b = f"P80S2-Grund-B-{uuid.uuid4().hex[:8]}"
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "deletion_reason_catalogs": {"catalog": [reason_a]},
    }
    try:
        with _client() as client:
            first = client.post(
                "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
            )
        assert first.status_code == 200
        assert first.json()["result"]["results"]["deletion_reason_catalogs"] == {
            "created": 0,
            "updated": 2,
            "skipped": 0,
            "errors": [],
        }

        with httpx.Client(base_url=DOCUMENT_SERVICE_URL) as document_client:
            after_first = document_client.get("/retention-config").json()
        assert set(previous_document["deletion_reason_catalog"]) | {reason_a} == set(
            after_first["deletion_reason_catalog"]
        )

        # A second import with a DIFFERENT reason must ADD to, not replace,
        # the entry the first import already added - the actual behavior a
        # plain replace-by-name category (like every other one in this
        # module) would get wrong.
        payload["deletion_reason_catalogs"]["catalog"] = [reason_b]
        with _client() as client:
            second = client.post(
                "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
            )
        assert second.status_code == 200

        with httpx.Client(base_url=DOCUMENT_SERVICE_URL) as document_client:
            after_second = document_client.get("/retention-config").json()
        assert reason_a in after_second["deletion_reason_catalog"]
        assert reason_b in after_second["deletion_reason_catalog"]
        with httpx.Client(base_url=FOLDER_SERVICE_URL) as folder_client:
            folder_after_second = folder_client.get("/retention-config").json()
        assert reason_a in folder_after_second["deletion_reason_catalog"]
        assert reason_b in folder_after_second["deletion_reason_catalog"]
    finally:
        # `authorized_principal` only holds `domain-admin-config`
        # (`admin.object_config`) - `PUT /retention-config` needs
        # `admin.retention` instead (P80-S2's own new bootstrap
        # dependency), so cleanup authenticates as `config-service` itself
        # (already granted `domain-admin-retention` at its own startup,
        # same technical identity `RetentionConfigClient` uses).
        with httpx.Client(base_url=DOCUMENT_SERVICE_URL) as document_client:
            document_client.put(
                "/retention-config",
                json={
                    "deletion_reason_required": previous_document["deletion_reason_required"],
                    "reminder_lead_days": previous_document["reminder_lead_days"],
                    "deletion_reason_catalog": previous_document["deletion_reason_catalog"],
                },
                headers={"X-DMS-Principal": "config-service"},
            )
        with httpx.Client(base_url=FOLDER_SERVICE_URL) as folder_client:
            folder_client.put(
                "/retention-config",
                json={
                    "deletion_reason_required": previous_folder["deletion_reason_required"],
                    "reminder_lead_days": previous_folder["reminder_lead_days"],
                    "deletion_reason_catalog": previous_folder["deletion_reason_catalog"],
                },
                headers={"X-DMS-Principal": "config-service"},
            )


def test_import_org_unit_creates_group_flagged_as_org_unit(authorized_principal):
    """P80-S2: `org_units` upserts a `permission-service` `Group` with
    `is_org_unit=True` (ADR 0143) by name, like `roles`."""
    name = f"P80S2-Abteilung-{uuid.uuid4().hex[:8]}"
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "org_units": [{"name": name, "description": "Testabteilung"}],
    }
    with _client() as client:
        first = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
    assert first.status_code == 200
    assert first.json()["result"]["results"]["org_units"] == {
        "created": 1,
        "updated": 0,
        "skipped": 0,
        "errors": [],
    }

    with httpx.Client(base_url=PERMISSION_SERVICE_URL) as permission_client:
        groups = permission_client.get("/groups").json()
        group = next(g for g in groups if g["name"] == name)
        assert group["is_org_unit"] is True

        # Re-import (upsert-by-name) must not create a duplicate.
        with _client() as client:
            second = client.post(
                "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
            )
        assert second.status_code == 200
        assert second.json()["result"]["results"]["org_units"] == {
            "created": 0,
            "updated": 1,
            "skipped": 0,
            "errors": [],
        }

        permission_client.delete(
            f"/groups/{group['id']}", headers={"X-DMS-Principal": "config-service"}
        )


def test_import_org_unit_role_link_grants_role_to_group(authorized_principal):
    """P80-S2: `org_unit_role_links` creates a `permission-service`
    `RoleAssignment(principal_type="group", ...)` for the named org unit -
    every member of that group receives the role via the EXISTING
    group-based RBAC resolution (`_collect_effective_roles`), no new
    resolution mechanism. Depends on `org_units`/`roles` being applied in
    the same or an earlier import (dispatch order in `apply_import`)."""
    org_unit_name = f"P80S2-Amt-{uuid.uuid4().hex[:8]}"
    role_name = f"P80S2-Rolle-{uuid.uuid4().hex[:8]}"
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "roles": [{"name": role_name, "description": "Testrolle", "permissions": ["read"]}],
        "org_units": [{"name": org_unit_name, "description": ""}],
        "org_unit_role_links": [{"org_unit_name": org_unit_name, "role_name": role_name}],
    }
    with _client() as client:
        response = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
    assert response.status_code == 200
    assert response.json()["result"]["results"]["org_unit_role_links"] == {
        "created": 1,
        "updated": 0,
        "skipped": 0,
        "errors": [],
    }

    with httpx.Client(base_url=PERMISSION_SERVICE_URL) as permission_client:
        group = next(
            g for g in permission_client.get("/groups").json() if g["name"] == org_unit_name
        )
        role = next(r for r in permission_client.get("/roles").json() if r["name"] == role_name)
        assignments = permission_client.get("/role-assignments").json()
        match = next(
            a
            for a in assignments
            if a["principal_type"] == "group"
            and a["principal_id"] == group["id"]
            and a["role_id"] == role["id"]
        )
        assert match["resource_id"] == "root"

        # Re-import must be a no-op (skipped), not a duplicate assignment -
        # the unique constraint on (principal_type, principal_id, role_id,
        # resource_id) would otherwise make a repeated import of the same
        # package fail outright.
        with _client() as client:
            second = client.post(
                "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
            )
        assert second.status_code == 200
        assert second.json()["result"]["results"]["org_unit_role_links"] == {
            "created": 0,
            "updated": 0,
            "skipped": 1,
            "errors": [],
        }

        permission_client.delete(
            f"/role-assignments/{match['id']}", headers={"X-DMS-Principal": "config-service"}
        )
        permission_client.delete(
            f"/groups/{group['id']}", headers={"X-DMS-Principal": "config-service"}
        )


def _monitoring_cleanup(rule_prefix: str) -> None:
    """Removes the rules/windows a test created - as `config-service`, the
    principal that holds `admin.monitoring` by bootstrap."""
    headers = {"X-DMS-Principal": "config-service"}
    with httpx.Client(base_url=MONITORING_SERVICE_URL, headers=headers) as client:
        for window in client.get("/downtime-windows").json():
            if window["name"].startswith(rule_prefix):
                client.delete(f"/downtime-windows/{window['id']}")
        for rule in client.get("/alert-rules").json():
            if rule["name"].startswith(rule_prefix):
                client.delete(f"/alert-rules/{rule['id']}")


def test_import_alert_rules_and_windows_upsert_by_name_and_roundtrip(authorized_principal):
    """P88-S7 (ADR 0252): rules upsert by name and skip when unchanged (a save
    restarts streaks); windows name their rules, resolved to local ids."""
    prefix = f"config-import-alert-{uuid.uuid4().hex[:8]}"
    rule = {
        "name": f"{prefix} Speicher",
        "sensor": "storage.target.used_percent",
        "aggregation": "max",
        "max_warning": 80,
        "max_error": 95,
        "error_repeat": 2,
    }
    window = {
        "name": f"{prefix} Nacht",
        "weekdays": [5, 6],
        "daily_start": "22:00",
        "daily_end": "06:00",
        "rule_names": [rule["name"]],
    }
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "alert_rules": [rule],
        "alert_downtime_windows": [window],
    }
    headers = {"X-DMS-Principal": authorized_principal}
    try:
        with _client() as client:
            results = client.post("/config/import", json=payload, headers=headers).json()["result"][
                "results"
            ]
            assert results["alert_rules"]["created"] == 1
            assert results["alert_downtime_windows"]["created"] == 1

            again = client.post("/config/import", json=payload, headers=headers).json()
            assert again["result"]["results"]["alert_rules"]["skipped"] == 1
            assert again["result"]["results"]["alert_downtime_windows"]["updated"] == 1

            rule["max_warning"] = 85
            changed = client.post("/config/import", json=payload, headers=headers).json()
            assert changed["result"]["results"]["alert_rules"]["updated"] == 1

            exported = client.get(
                "/config/export",
                params=[("categories", "alert_rules"), ("categories", "alert_downtime_windows")],
            ).json()
        ours = next(r for r in exported["alert_rules"] if r["name"] == rule["name"])
        assert (ours["max_warning"], ours["error_repeat"]) == (85, 2)
        ours_window = next(
            w for w in exported["alert_downtime_windows"] if w["name"] == window["name"]
        )
        assert ours_window["rule_names"] == [rule["name"]]
        assert ours_window["daily_start"] == "22:00"
    finally:
        _monitoring_cleanup(prefix)


def test_import_alert_window_with_unknown_rule_name_is_an_entry_error(authorized_principal):
    prefix = f"config-import-alert-{uuid.uuid4().hex[:8]}"
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "alert_rules": [
            {"name": f"{prefix} kaputt", "sensor": "x.y", "max_warning": 9, "max_error": 1}
        ],
        "alert_downtime_windows": [
            {"name": f"{prefix} Fenster", "weekdays": [0], "rule_names": [f"{prefix} fehlt"]}
        ],
    }
    try:
        with _client() as client:
            results = client.post(
                "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
            ).json()["result"]["results"]
        # monitoring-service's 422 detail is passed through, not a bare status line.
        assert results["alert_rules"]["created"] == 0
        assert "422" in results["alert_rules"]["errors"][0]
        assert "unbekannt" in results["alert_downtime_windows"]["errors"][0]
    finally:
        _monitoring_cleanup(prefix)


def test_import_export_config_roundtrips_and_reports_invalid_stamps(authorized_principal):
    """P89-S3: `export_config` (document-service's PDF export and stamping
    settings) as a singleton category. The live setting is put back."""
    headers = {"X-DMS-Principal": authorized_principal}
    with _client() as client:
        original = client.get("/config/export", params={"categories": "export_config"}).json()[
            "export_config"
        ]
        wanted = {
            "history_position": "before",
            "stamp_enabled": True,
            "stamp_type": "qr",
            "stamp_value_template": "Az. {kennzeichen}",
            "stamp_position": "top-right",
        }
        try:
            payload = {"schema_version": "1.0", "exported_at": "2026-01-01T00:00:00Z"}
            result = client.post(
                "/config/import", json={**payload, "export_config": wanted}, headers=headers
            ).json()["result"]["results"]["export_config"]
            assert (result["updated"], result["errors"]) == (1, [])
            exported = client.get("/config/export", params={"categories": "export_config"}).json()
            assert exported["export_config"] == wanted

            # document-service's own validation comes back as an entry error.
            bad = {**wanted, "stamp_value_template": "{unbekannt}"}
            errors = client.post(
                "/config/import", json={**payload, "export_config": bad}, headers=headers
            ).json()["result"]["results"]["export_config"]["errors"]
            assert errors and "422" in errors[0]
        finally:
            client.post(
                "/config/import",
                json={**payload, "export_config": original},
                headers=headers,
            )


def test_import_role_skips_unchanged_and_reports_a_four_eyes_update(authorized_principal):
    """P89-S3: an unchanged role is skipped (no write, so no approval request
    under four-eyes); a gated update is an entry error naming the request,
    not a silent "updated"."""
    role_name = f"config-import-gated-{uuid.uuid4().hex[:8]}"
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "roles": [{"name": role_name, "description": "d", "permissions": ["read", "write"]}],
    }
    headers = {"X-DMS-Principal": authorized_principal}
    config_admin_headers = {"X-DMS-Principal": "config-service"}
    with _client() as client:
        client.post("/config/import", json=payload, headers=headers).raise_for_status()
        httpx.put(
            f"{PERMISSION_SERVICE_URL}/approval-config/permission.role.update",
            json={"requires_approval": True},
            headers=config_admin_headers,
        ).raise_for_status()
        try:
            # Same content, permissions in another order: unchanged.
            payload["roles"][0]["permissions"] = ["write", "read"]
            same = client.post("/config/import", json=payload, headers=headers).json()
            assert same["result"]["results"]["roles"]["skipped"] == 1

            payload["roles"][0]["description"] = "geändert"
            changed = client.post("/config/import", json=payload, headers=headers).json()
            roles_result = changed["result"]["results"]["roles"]
            assert roles_result["updated"] == 0
            assert "wartet auf Genehmigung" in roles_result["errors"][0]
            request_id = roles_result["errors"][0].split("approval_request_id=")[1].rstrip(")")
            httpx.post(
                f"{PERMISSION_SERVICE_URL}/approval-requests/{request_id}/reject",
                json={"rejected_by": "supervisor"},
                headers={"X-DMS-Principal": "supervisor"},
            )
        finally:
            httpx.put(
                f"{PERMISSION_SERVICE_URL}/approval-config/permission.role.update",
                json={"requires_approval": False},
                headers=config_admin_headers,
            )


def test_import_approval_config_carries_and_preserves_permission_and_recipient_role(
    authorized_principal,
):
    """P90-S3 (ADR 0247): `required_permission` and `recipient_role` travel
    with the category, and an entry without them leaves them alone - before,
    importing `{requires_approval}` cleared `required_permission`."""
    action_type = f"config.import.test.{uuid.uuid4().hex[:8]}"
    headers = {"X-DMS-Principal": authorized_principal}
    base = {"schema_version": "1.0", "exported_at": "2026-01-01T00:00:00Z"}
    full = {
        "action_type": action_type,
        "requires_approval": True,
        "required_permission": "breakglass.approve",
        "recipient_role": "domain-admin-users",
    }
    with _client() as client:
        client.post(
            "/config/import", json={**base, "approval_config": [full]}, headers=headers
        ).raise_for_status()
        # A package entry with only the flag keeps both fields.
        client.post(
            "/config/import",
            json={
                **base,
                "approval_config": [{"action_type": action_type, "requires_approval": False}],
            },
            headers=headers,
        ).raise_for_status()
        exported = client.get("/config/export", params={"categories": "approval_config"}).json()
    entry = next(c for c in exported["approval_config"] if c["action_type"] == action_type)
    assert entry == {**full, "requires_approval": False}


def test_import_structure_cycle_and_structure_config_roundtrip(authorized_principal):
    """P91-S2a (ADR 0255): a fresh import where Team lists Vorgang and
    Vorgang names Team as its parent - a cycle no entry order could create in
    one pass - plus the `structure_config` singleton. The installation's own
    structure config is put back afterwards."""
    suffix = uuid.uuid4().hex[:8]
    team, vorgang = f"Team-{suffix}", f"Vorgang-{suffix}"
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "object_types": [
            {
                "name": team,
                "applies_to": "folder",
                "allowed_child_folder_types": [vorgang],
                "default_child_folder_type": vorgang,
                "children_from_template_only": True,
            },
            {"name": vorgang, "applies_to": "folder", "allowed_parent_types": [team]},
        ],
        "structure_config": {
            "root_allowed_folder_types": [team],
            "root_allowed_document_types": None,
            "enforcement": "report",
        },
    }
    admin = {"X-DMS-Principal": "config-service"}
    saved = httpx.get(f"{OBJECT_TYPE_SERVICE_URL}/structure-config").json()
    try:
        with _client() as client:
            response = client.post(
                "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
            )
            results = response.json()["result"]["results"]
            assert results["object_types"]["created"] == 2
            assert results["object_types"]["updated"] == 0
            assert results["object_types"]["errors"] == []
            assert results["structure_config"]["errors"] == []
            export = client.get(
                "/config/export", params={"categories": ["object_types", "structure_config"]}
            ).json()
        exported = {t["name"]: t for t in export["object_types"]}
        assert exported[team]["allowed_child_folder_types"] == [vorgang]
        assert exported[team]["default_child_folder_type"] == vorgang
        assert exported[team]["children_from_template_only"] is True
        assert exported[vorgang]["allowed_parent_types"] == [team]
        assert export["structure_config"] == payload["structure_config"]
    finally:
        httpx.put(
            f"{OBJECT_TYPE_SERVICE_URL}/structure-config",
            json={k: saved[k] for k in payload["structure_config"]},
            headers=admin,
        )
        for t in httpx.get(f"{OBJECT_TYPE_SERVICE_URL}/object-types").json():
            if t["name"] in (team, vorgang):
                httpx.delete(f"{OBJECT_TYPE_SERVICE_URL}/object-types/{t['id']}", headers=admin)


def test_folder_templates_roundtrip_by_type_name(authorized_principal):
    """P91-S2b (ADR 0255): templates travel with their folder classes by
    NAME, are matched by name on a second import, and a template naming an
    unknown type is reported, not half-imported."""
    suffix = uuid.uuid4().hex[:8]
    team, vorgang = f"Team-{suffix}", f"Vorgang-{suffix}"
    template_name = f"Teamgeruest-{suffix}"
    structure = {
        "name": "Team",
        "object_type": team,
        "children": [{"name": "Vorgang 1", "object_type": vorgang, "children": []}],
    }
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "object_types": [
            {"name": team, "applies_to": "folder", "allowed_child_folder_types": [vorgang]},
            {"name": vorgang, "applies_to": "folder", "allowed_parent_types": [team]},
        ],
        "folder_templates": [
            {"name": template_name, "description": "Gerüst", "structure": structure},
            {
                "name": f"Kaputt-{suffix}",
                "structure": {"name": "X", "object_type": "gibt-es-nicht", "children": []},
            },
        ],
    }
    admin = {"X-DMS-Principal": "config-service"}
    principal = {"X-DMS-Principal": authorized_principal}
    try:
        with _client() as client:
            first = client.post("/config/import", json=payload, headers=principal).json()
            templates = first["result"]["results"]["folder_templates"]
            assert templates["created"] == 1
            assert "gibt-es-nicht" in templates["errors"][0]

            payload["folder_templates"] = [
                {"name": template_name, "description": "Neu", "structure": structure}
            ]
            second = client.post("/config/import", json=payload, headers=principal).json()
            assert second["result"]["results"]["folder_templates"]["updated"] == 1

            export = client.get(
                "/config/export", params={"categories": ["folder_templates"]}
            ).json()
        exported = next(t for t in export["folder_templates"] if t["name"] == template_name)
        assert exported["description"] == "Neu"
        assert exported["structure"] == structure
    finally:
        for t in httpx.get(f"{FOLDER_SERVICE_URL}/folder-templates").json():
            if t["name"].endswith(suffix):
                httpx.delete(f"{FOLDER_SERVICE_URL}/folder-templates/{t['id']}", headers=admin)
        for t in httpx.get(f"{OBJECT_TYPE_SERVICE_URL}/object-types").json():
            if t["name"] in (team, vorgang):
                httpx.delete(f"{OBJECT_TYPE_SERVICE_URL}/object-types/{t['id']}", headers=admin)


def test_import_carries_computed_attributes_and_names_a_broken_expression(authorized_principal):
    """P102-S4 (ADR 0276): a computed attribute's expression travels inside
    `attributes`; a broken one is refused by object-type-service with its
    reason, and the import result says which type and why."""
    good, bad = (f"config-computed-{uuid.uuid4().hex[:8]}" for _ in range(2))
    attributes = [
        {"name": "Eingangsdatum", "type": "date"},
        {"name": "Frist", "type": "date", "computed": "Eingangsdatum + 14"},
    ]
    payload = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "object_types": [
            {"name": good, "applies_to": "document", "attributes": attributes},
            {
                "name": bad,
                "applies_to": "document",
                "attributes": [{"name": "Frist", "type": "date", "computed": "Eingangsdatm + 14"}],
            },
        ],
    }
    with _client() as client:
        response = client.post(
            "/config/import", json=payload, headers={"X-DMS-Principal": authorized_principal}
        )
        assert response.status_code == 200
        result = response.json()["result"]["results"]["object_types"]
        assert result["created"] == 1
        assert any(bad in e and "Eingangsdatm" in e for e in result["errors"]), result
        export = client.get("/config/export", params={"categories": "object_types"})
    exported = next(t for t in export.json()["object_types"] if t["name"] == good)
    assert exported["attributes"][1]["computed"] == "Eingangsdatum + 14"


def test_webhook_subscriptions_travel_by_client_id_without_secret():
    """P105-S33 (ADR 0287 Decision 4): the category is exported by client id,
    never with a signing secret; an entry whose connection doesn't exist on
    this installation is refused by name, not guessed."""
    with _client() as client:
        exported = client.get("/config/export", params={"categories": "webhook_subscriptions"})
        assert exported.status_code == 200, exported.text
        entries = exported.json()["webhook_subscriptions"]
        assert entries is not None
        assert all("secret" not in str(sorted(e)) and "owner_client_id" in e for e in entries)

        response = client.post(
            "/config/fleet-import",
            params={"categories": "webhook_subscriptions"},
            json={
                "schema_version": "1.0",
                "exported_at": "2026-01-01T00:00:00Z",
                "webhook_subscriptions": [
                    {
                        "owner_client_id": "fv-gibt-es-nicht",
                        "url": "https://fv.example/hook",
                        "event_types": ["document.created"],
                    }
                ],
            },
            headers={"Authorization": "Bearer dev-fleet-agent-key"},
        )
    assert response.status_code == 200, response.text
    result = response.json()["results"]["webhook_subscriptions"]
    assert result["created"] == 0
    assert "fv-gibt-es-nicht" in result["errors"][0]


def test_audit_retention_and_handover_targets_categories():
    """P107-S2 (ADR 0291): the audit retention travels as a singleton (an
    unchanged re-import is a no-op replace, a period below its floor is
    refused by audit-service); hand-over targets travel by name, without
    secrets, and integration-service validates each entry."""
    fleet = {"Authorization": "Bearer dev-fleet-agent-key"}
    with _client() as client:
        exported = client.get(
            "/config/export", params={"categories": ["audit_retention", "handover_targets"]}
        )
        assert exported.status_code == 200, exported.text
        body = exported.json()
        retention = body["audit_retention"]
        assert retention is not None and retention["periods"]
        assert body["handover_targets"] is not None
        assert all("secret" not in str(sorted(t)) for t in body["handover_targets"])

        doc = {"schema_version": "1.0", "exported_at": "2026-01-01T00:00:00Z"}
        same = client.post(
            "/config/fleet-import",
            params={"categories": "audit_retention"},
            json={**doc, "audit_retention": retention},
            headers=fleet,
        )
        assert same.status_code == 200, same.text
        result = same.json()["results"]["audit_retention"]
        assert (result["updated"], result["errors"]) == (1, []), result

        name = next(n for n, d in retention["periods"].items() if d is not None)
        too_short = {**retention, "periods": {**retention["periods"], name: 1}}
        refused = client.post(
            "/config/fleet-import",
            params={"categories": "audit_retention"},
            json={**doc, "audit_retention": too_short},
            headers=fleet,
        ).json()["results"]["audit_retention"]
        assert refused["updated"] == 0 and refused["errors"], refused

        bad = client.post(
            "/config/fleet-import",
            params={"categories": "handover_targets"},
            json={
                **doc,
                "handover_targets": [
                    {"name": "p107-ziel", "transport": "folder", "exchange_path": "../x"}
                ],
            },
            headers=fleet,
        ).json()["results"]["handover_targets"]
    assert bad["created"] == 0 and bad["errors"][0].startswith("p107-ziel:"), bad


def test_an_applied_import_reaches_the_audit_trail():
    """P107-S3 (ADR 0291): `config.import.applied` names the path and per
    category the counts - never the document - and audit-service records it."""
    import os
    import time

    audit_url = os.environ.get("TEST_AUDIT_SERVICE_URL", "http://localhost:8002")
    permission_url = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
    reader = "config-service-tests-audit-reader"
    roles = httpx.get(f"{permission_url}/roles", timeout=30).json()
    role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-audit")
    existing = httpx.get(
        f"{permission_url}/role-assignments", params={"principal_id": reader}, timeout=30
    ).json()
    if not any(a["role_id"] == role_id for a in existing):
        httpx.post(
            f"{permission_url}/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": reader,
                "role_id": role_id,
                "resource_id": "root",
            },
            timeout=30,
        ).raise_for_status()

    def applied_events():
        return httpx.get(
            f"{audit_url}/events",
            params={"event_type": "config.import.applied"},
            headers={"X-DMS-Principal": reader},
            timeout=30,
        ).json()

    before = {e["id"] for e in applied_events()}
    with _client() as client:
        response = client.post(
            "/config/fleet-import",
            params={"categories": "alert_rules"},
            json={
                "schema_version": "1.0",
                "exported_at": "2026-01-01T00:00:00Z",
                "alert_rules": [],
            },
            headers={"Authorization": "Bearer dev-fleet-agent-key"},
        )
    assert response.status_code == 200, response.text
    for _ in range(50):
        new = [e for e in applied_events() if e["id"] not in before]
        if new:
            break
        time.sleep(0.2)
    assert new, "config.import.applied did not reach the audit trail"
    event = new[0]
    assert event["actor"] == "fleet-agent"
    assert event["payload"]["source"] == "fleet"
    assert event["payload"]["categories"] == {
        "alert_rules": {"created": 0, "updated": 0, "skipped": 0, "errors": 0}
    }


def test_value_lists_travel_before_object_types():
    """P108-S3 (ADR 0292): a package carries a list and a type whose choice
    names it; the list is applied first. Entries go by key, nothing is
    deleted, and an unchanged list is skipped."""
    import os
    import uuid

    object_type_url = os.environ.get("TEST_OBJECT_TYPE_SERVICE_URL", "http://localhost:8007")
    name = f"P108-Liste-{uuid.uuid4().hex[:6]}"
    type_name = f"P108-Typ-{uuid.uuid4().hex[:6]}"
    fleet = {"Authorization": "Bearer dev-fleet-agent-key"}
    package = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "value_lists": [
            {
                "name": name,
                "entries": [
                    {"key": "001", "label": "Altstadt"},
                    {"key": "002", "label": "Neustadt", "active": False},
                ],
            }
        ],
        "object_types": [
            {
                "name": type_name,
                "applies_to": "document",
                "attributes": [{"name": "Gemarkung", "type": "choice", "value_list": name}],
            }
        ],
    }
    admin = {"X-DMS-Principal": "config-service-tests"}
    try:
        with _client() as client:
            first = client.post(
                "/config/fleet-import",
                params={"categories": ["value_lists", "object_types"]},
                json=package,
                headers=fleet,
            )
            assert first.status_code == 200, first.text
            results = first.json()["results"]
            assert results["value_lists"]["created"] == 1, results
            assert results["object_types"]["created"] == 1, results

            again = client.post(
                "/config/fleet-import",
                params={"categories": "value_lists"},
                json=package,
                headers=fleet,
            ).json()["results"]["value_lists"]
            assert (again["skipped"], again["errors"]) == (1, []), again

            exported = client.get("/config/export", params={"categories": "value_lists"}).json()
            mine = next(v for v in exported["value_lists"] if v["name"] == name)
            assert [(e["key"], e["active"]) for e in mine["entries"]] == [
                ("001", True),
                ("002", False),
            ]
    finally:
        types = httpx.get(f"{object_type_url}/object-types", timeout=30).json()
        for found in types:
            if found["name"] == type_name:
                httpx.delete(f"{object_type_url}/object-types/{found['id']}", headers=admin)
        httpx.delete(f"{object_type_url}/value-lists/{name}", headers=admin)


def test_route_presets_and_signing_rules_travel_by_name():
    """P109-S4b (ADR 0293): presets go by name; a signing rule names its
    document type by name and is the same rule by type and principal. An
    unknown type is an error for that rule, an unchanged entry is skipped,
    and a changed rule is replaced."""
    import os
    import uuid

    object_type_url = os.environ.get("TEST_OBJECT_TYPE_SERVICE_URL", "http://localhost:8007")
    workflow_url = os.environ.get("TEST_WORKFLOW_SERVICE_URL", "http://localhost:8014")
    permission_url = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
    suffix = uuid.uuid4().hex[:6]
    type_name, preset_name = f"P109-Typ-{suffix}", f"P109-Vorlage-{suffix}"
    # An existing role (permission-service checks it); the probe type keeps
    # the rule from restricting anything else.
    role = "domain-admin-config"
    rule = {"object_type": type_name, "kinds": ["schlusszeichnen"], "principal_type": "role",
            "principal_name": role}  # fmt: skip
    package = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "object_types": [{"name": type_name, "applies_to": "document"}],
        "route_presets": [
            {
                "name": preset_name,
                "steps": [
                    {"kind": "mitzeichnen"},
                    {
                        "kind": "schlusszeichnen",
                        "assignee_type": "group",
                        "assignee": "Amtsleitung",
                    },
                ],
            }
        ],
        "signing_authority_rules": [
            rule,
            {**rule, "object_type": f"Gibt-es-nicht-{suffix}"},
        ],
    }
    categories = ["object_types", "route_presets", "signing_authority_rules"]
    fleet = {"Authorization": "Bearer dev-fleet-agent-key"}
    service = {"X-DMS-Principal": "config-service"}
    try:
        with _client() as client:

            def run(doc):
                response = client.post(
                    "/config/fleet-import", params={"categories": categories}, json=doc,
                    headers=fleet,
                )  # fmt: skip
                assert response.status_code == 200, response.text
                return response.json()["results"]

            first = run(package)
            assert first["route_presets"]["created"] == 1, first
            rules = first["signing_authority_rules"]
            assert rules["created"] == 1 and len(rules["errors"]) == 1, rules
            assert "Gibt-es-nicht" in rules["errors"][0]

            again = run(package)
            assert again["route_presets"]["skipped"] == 1, again
            assert again["signing_authority_rules"]["skipped"] == 1, again

            changed = {**package, "signing_authority_rules": [{**rule, "reserved": True}]}
            assert run(changed)["signing_authority_rules"]["updated"] == 1

            exported = client.get("/config/export", params={"categories": categories}).json()
            preset = next(p for p in exported["route_presets"] if p["name"] == preset_name)
            assert [s["assignee"] for s in preset["steps"]] == [None, "Amtsleitung"]
            mine = next(
                r for r in exported["signing_authority_rules"] if r["object_type"] == type_name
            )
            assert (mine["object_type"], mine["reserved"], mine["name"]) == (
                type_name, True, f"{type_name} / role:{role}",
            )  # fmt: skip
    finally:
        type_ids = {
            t["id"]
            for t in httpx.get(f"{object_type_url}/object-types", timeout=60).json()
            if t["name"] == type_name
        }
        for found in httpx.get(f"{permission_url}/signing-authority/rules", timeout=30).json():
            if found["object_type_id"] in type_ids:
                httpx.delete(
                    f"{permission_url}/signing-authority/rules/{found['id']}", headers=service
                )
        httpx.delete(f"{workflow_url}/route-presets/{preset_name}", headers=service)
        for found in httpx.get(f"{object_type_url}/object-types", timeout=30).json():
            if found["name"] == type_name:
                httpx.delete(
                    f"{object_type_url}/object-types/{found['id']}",
                    headers={"X-DMS-Principal": "config-service-tests"},
                )


def test_aktenplan_package_fills_the_draft():
    """P109-S5 (ADR 0293): the units go into the draft by Kennzeichen; an
    unknown folder type is an error for its unit; nothing is released."""
    import os
    import uuid

    object_type_url = os.environ.get("TEST_OBJECT_TYPE_SERVICE_URL", "http://localhost:8007")
    service = {"X-DMS-Principal": "config-service"}
    suffix = uuid.uuid4().hex[:6]
    top = f"P109-{suffix}"
    package = {
        "schema_version": "1.0",
        "exported_at": "2026-01-01T00:00:00Z",
        "aktenplan": [
            {"kennzeichen": top, "title": "Probe"},
            {"kennzeichen": f"{top}.1", "title": "Probe-Einheit", "parent_kennzeichen": top,
             "aussonderungsart": "B", "retention_years": 6},
            {"kennzeichen": f"{top}.2", "title": "Falscher Typ", "parent_kennzeichen": top,
             "default_folder_type": f"Gibt-es-nicht-{suffix}"},
        ],
    }  # fmt: skip
    had_draft = httpx.get(f"{object_type_url}/aktenplan", timeout=30).json()["draft"] is not None
    released_before = httpx.get(f"{object_type_url}/aktenplan", timeout=30).json()["released"]
    try:
        with _client() as client:
            response = client.post(
                "/config/fleet-import",
                params={"categories": "aktenplan"},
                json=package,
                headers={"Authorization": "Bearer dev-fleet-agent-key"},
            )
            assert response.status_code == 200, response.text
            result = response.json()["results"]["aktenplan"]
            assert result["created"] == 2 and len(result["errors"]) == 1, result
            assert "Gibt-es-nicht" in result["errors"][0]
        state = httpx.get(f"{object_type_url}/aktenplan", timeout=30).json()
        assert state["released"] == released_before  # nothing released
        units = httpx.get(
            f"{object_type_url}/aktenplan/versions/{state['draft']['id']}/units", timeout=30
        ).json()
        mine = {u["kennzeichen"]: u for u in units if u["kennzeichen"].startswith(top)}
        assert mine[f"{top}.1"]["parent_unit_id"] == mine[top]["unit_id"]
        assert mine[f"{top}.1"]["aussonderungsart"] == "B"
    finally:
        if not had_draft:
            httpx.delete(f"{object_type_url}/aktenplan/draft", headers=service, timeout=30)
        else:
            state = httpx.get(f"{object_type_url}/aktenplan", timeout=30).json()
            units = httpx.get(
                f"{object_type_url}/aktenplan/versions/{state['draft']['id']}/units", timeout=30
            ).json()
            for unit in sorted(units, key=lambda u: -len(u["kennzeichen"])):
                if unit["kennzeichen"].startswith(top):
                    httpx.delete(
                        f"{object_type_url}/aktenplan/draft/units/{unit['unit_id']}",
                        headers=service, timeout=30,
                    )  # fmt: skip


async def test_aktenplan_export_names_parents_and_folder_types():
    from config_service.export import export_aktenplan

    class Fake:
        async def released_aktenplan_units(self):
            return [
                {"unit_id": "u1", "parent_unit_id": None, "kennzeichen": "01", "title": "A",
                 "description": "", "aussonderungsart": None, "retention_years": None,
                 "default_folder_type_id": None, "stillgelegt": False},
                {"unit_id": "u2", "parent_unit_id": "u1", "kennzeichen": "01.1", "title": "B",
                 "description": "x", "aussonderungsart": "V", "retention_years": 5,
                 "default_folder_type_id": 7, "stillgelegt": True},
            ]  # fmt: skip

        async def list_object_types(self):
            return [{"id": 7, "name": "Sachakte"}]

    units = await export_aktenplan(Fake())
    assert [(u.kennzeichen, u.parent_kennzeichen, u.default_folder_type) for u in units] == [
        ("01", None, None), ("01.1", "01", "Sachakte"),
    ]  # fmt: skip
    assert units[1].stillgelegt and units[1].retention_years == 5
