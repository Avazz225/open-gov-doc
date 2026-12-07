import os
import re
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from dms_eventbus_client import Event
from dms_permission_client import PermissionServiceClient
from document_service import repository
from document_service.main import app
from fastapi.testclient import TestClient


def _extract_metric_value(exposition_text: str, metric_name: str) -> float:
    """Reads an unlabeled metric's value out of Prometheus exposition text -
    `metric_name value` on its own line, no `{...}` label suffix."""
    match = re.search(rf"^{re.escape(metric_name)} (\S+)$", exposition_text, re.MULTILINE)
    assert match is not None, f"{metric_name!r} not found in exposition text"
    return float(match.group(1))


STORAGE_SERVICE_URL = os.environ.get("TEST_STORAGE_SERVICE_URL", "http://localhost:8005")
PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
FOLDER_SERVICE_URL = os.environ.get("TEST_FOLDER_SERVICE_URL", "http://localhost:8008")
OBJECT_TYPE_SERVICE_URL = os.environ.get("TEST_OBJECT_TYPE_SERVICE_URL", "http://localhost:8007")
AUTH_SERVICE_URL = os.environ.get("TEST_AUTH_SERVICE_URL", "http://localhost:8003")
# Muss mit conftest.py::ROLE_ADMIN_PRINCIPAL_ID übereinstimmen (dort per
# `_grant_role_admin_permission`-Fixture berechtigt) - kein Cross-File-Import
# von Test-Konstanten, gleiche Projektkonvention wie andernorts.
ROLE_ADMIN_PRINCIPAL_ID = "document-service-test-role-admin"
LEGAL_HOLD_ADMIN_PRINCIPAL_ID = "document-service-test-legal-hold-admin"
LEGAL_HOLD_ADMIN_HEADERS = {"X-DMS-Principal": LEGAL_HOLD_ADMIN_PRINCIPAL_ID}
CLASSIFICATION_ADMIN_PRINCIPAL_ID = "document-service-test-classification-admin"
CLASSIFICATION_ADMIN_HEADERS = {"X-DMS-Principal": CLASSIFICATION_ADMIN_PRINCIPAL_ID}
DECLASSIFICATION_ADMIN_PRINCIPAL_ID = "document-service-test-declassification-admin"
DECLASSIFICATION_ADMIN_HEADERS = {"X-DMS-Principal": DECLASSIFICATION_ADMIN_PRINCIPAL_ID}
DECLASSIFICATION_ADMIN_2_PRINCIPAL_ID = "document-service-test-declassification-admin-2"
RECORDS_QUARANTINE_ADMIN_PRINCIPAL_ID = "document-service-test-records-quarantine-admin"
RECORDS_QUARANTINE_ADMIN_HEADERS = {"X-DMS-Principal": RECORDS_QUARANTINE_ADMIN_PRINCIPAL_ID}
CLASSIFIED_DELETION_ADMIN_PRINCIPAL_ID = "document-service-test-classified-deletion-admin"
CLASSIFIED_DELETION_ADMIN_HEADERS = {"X-DMS-Principal": CLASSIFIED_DELETION_ADMIN_PRINCIPAL_ID}
DELETION_ADMIN_PRINCIPAL_ID = "document-service-test-deletion-admin"
DELETION_ADMIN_HEADERS = {"X-DMS-Principal": DELETION_ADMIN_PRINCIPAL_ID}
# Post-Roadmap Phase 38 Session 2: the fixed principal `archival-service`
# itself asserts in production (see conftest.py's
# `_grant_disposal_callback_permission`), not a separate test-only identity.
ARCHIVAL_SERVICE_HEADERS = {"X-DMS-Principal": "archival-service"}
# Post-Roadmap Phase 38 Session 3: must match
# conftest.py::RETENTION_ADMIN_PRINCIPAL_ID/DOCUMENT_CONFIG_ADMIN_PRINCIPAL_ID.
RETENTION_ADMIN_HEADERS = {"X-DMS-Principal": "document-service-test-retention-admin"}
DOCUMENT_CONFIG_ADMIN_HEADERS = {"X-DMS-Principal": "document-service-test-document-config-admin"}
# Post-Roadmap Phase 38 Session 3: `object-type-service`'s `POST`/`DELETE
# /object-types` now require `admin.object_config` too, a cross-service
# test dependency (not this service's own gate) - must match
# conftest.py::OBJECT_CONFIG_ADMIN_PRINCIPAL_ID.
OBJECT_CONFIG_ADMIN_HEADERS = {"X-DMS-Principal": "document-service-test-object-config-admin"}


def _create_object_type(*, is_classified: bool = False) -> int:
    """Papierkorb-Familie (2.5, P15-S1, mehrstufige Einstufung seit P17-S2) -
    legt einen echten Dokument-Objekttyp im laufenden object-type-service an,
    gleiches Cross-Service-Testmuster wie `_grant_document_read` gegen
    permission-service. `is_classified` bleibt der Parametername dieses
    Test-Helpers (reines Ja/Nein genügt für alle Aufrufer hier) - übersetzt
    intern auf eine konkrete `classification_level`-Stufe."""
    response = httpx.post(
        f"{OBJECT_TYPE_SERVICE_URL}/object-types",
        json={
            "name": f"trash-test-type-{uuid.uuid4().hex[:8]}",
            "applies_to": "document",
            "classification_level": "VS-NfD" if is_classified else None,
        },
        timeout=30.0,
        headers=OBJECT_CONFIG_ADMIN_HEADERS,
    )
    response.raise_for_status()
    return response.json()["id"]


def _create_realm_role(name: str) -> None:
    """P66-S1: `PUT /audit-trace-role-overrides/{role}` now existence-checks
    the role against auth-service's real Keycloak realm roles - tests that
    exercise the happy path need a real role to exist first, same
    cross-service test pattern as `_create_object_type` above.
    `ROLE_ADMIN_PRINCIPAL_ID` already holds `admin.user_management`
    (`_grant_role_admin_permission`), the same capability `POST
    /realm-roles` itself requires."""
    response = httpx.post(
        f"{AUTH_SERVICE_URL}/realm-roles",
        json={"names": [name]},
        timeout=30.0,
        headers={"X-DMS-Principal": ROLE_ADMIN_PRINCIPAL_ID},
    )
    response.raise_for_status()


def _grant_root_permission(
    principal_id: str, permission: str, role_prefix: str, *, resource_id: str = "root"
) -> None:
    """Gemeinsamer Kern von `_grant_document_read`/`_grant_document_write` -
    vergibt `permission` auf `resource_id` (Default `root`) für
    `principal_id` (4.2a). `resource_id` optional seit Post-Roadmap Phase 28
    (ADR 0107): der Ordner-Export prüft `document.read` gegen den
    Ziel-Ordner selbst, nicht `root`. `POST
    /role-assignments` liefert seit P17-S3 einen Status-Envelope
    (`RoleAssignmentActionResult`) statt der Zuweisung direkt, IMMER mit
    `201` (auch bei `status="pending_approval"`) - `raise_for_status()`
    allein reicht seither nicht mehr. Ist `permission.role_assignment.
    create` auf dieser laufenden Installation echt Vier-Augen-pflichtig
    (z. B. durch ein zuvor angewendetes Konfigurationspaket, siehe ADR 0060
    "Berechtigungsänderung"), wird die Pflicht nur für die Dauer dieses
    Grants ausgesetzt und danach auf ihren ursprünglichen Wert
    zurückgesetzt - Testhelfer dürfen eine echte, bewusst aktivierte
    Installationseinstellung nicht dauerhaft überschreiben."""
    config = httpx.get(
        f"{PERMISSION_SERVICE_URL}/approval-config/permission.role_assignment.create",
        timeout=30.0,
    )
    originally_required = config.status_code == 200 and config.json()["requires_approval"]
    admin_headers = {"X-DMS-Principal": ROLE_ADMIN_PRINCIPAL_ID}
    if originally_required:
        httpx.put(
            f"{PERMISSION_SERVICE_URL}/approval-config/permission.role_assignment.create",
            json={"requires_approval": False},
            headers=admin_headers,
            timeout=30.0,
        )
    try:
        role = httpx.post(
            f"{PERMISSION_SERVICE_URL}/roles",
            json={
                "name": f"{role_prefix}-{uuid.uuid4().hex[:8]}",
                "permissions": [permission],
            },
            headers=admin_headers,
            timeout=30.0,
        )
        role.raise_for_status()
        assignment = httpx.post(
            f"{PERMISSION_SERVICE_URL}/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": principal_id,
                # `POST /roles` also wraps its response since P32-S1 (ADR
                # 0130, `RoleActionResult`) - unwrap `["role"]`.
                "role_id": role.json()["role"]["id"],
                "resource_id": resource_id,
            },
            timeout=30.0,
        )
        assignment.raise_for_status()
        assert assignment.json()["status"] == "created", (
            f"Rollenzuweisung wurde nicht sofort wirksam: {assignment.json()}"
        )
    finally:
        if originally_required:
            httpx.put(
                f"{PERMISSION_SERVICE_URL}/approval-config/permission.role_assignment.create",
                json={"requires_approval": True},
                headers=admin_headers,
                timeout=30.0,
            )


def _grant_document_read(principal_id: str) -> None:
    """Vergibt `document.share_link.read` auf `root` für `principal_id`
    (4.2a) - gleiches Muster wie search-service's `_grant_root_read`.
    Dokumente, die über den `upload()`-Helfer ohne `folder_id` angelegt
    werden, prüfen intern gegen die Ressource `"root"` (siehe main.py's
    Freigabelink-Endpunkte). Dedicated permission, NOT the generic
    `document.read` (Post-Roadmap Phase 38 Session 4, ADR 0149) - share-link
    creation needs its own, narrower gate now that `document.read` is
    granted to "everyone"."""
    _grant_root_permission(principal_id, "document.share_link.read", "share-link-test-role")


def _grant_document_write(principal_id: str) -> None:
    """Office-Direktbearbeitung (Post-Roadmap-Feature) - Gegenstück zu
    `_grant_document_read` mit `document.webdav_edit.write` statt
    `document.share_link.read`, da ein WebDAV-Edit-Token echte
    Bearbeitungsfähigkeit gewährt. Dedicated permission, same reasoning as
    `_grant_document_read` above (ADR 0149)."""
    _grant_root_permission(
        principal_id, "document.webdav_edit.write", "webdav-edit-token-test-role"
    )


# Standardisierte EICAR-Testdatei-Signatur (https://www.eicar.org/) - von
# echten Antivirus-Produkten zu Integrationstestzwecken erkannt, hier zum
# Verifizieren der Virenscan-Gate-Integration (10.3, ADR 0010) verwendet.
EICAR_SIGNATURE = (
    r"X5O!P%@AP[4\PZX54(P^)7CC)7}$" "EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
).encode("ascii")


@pytest.fixture
def client():
    """Post-Roadmap Phase 38 Session 4 (ADR 0149): default `X-DMS-Principal`
    - the primary document endpoints now require a valid principal, same
    established pattern as `ocr-service`/`object-type-service`'s test
    clients. Individual tests needing a specific principal (e.g. a role-
    gated admin action, or an explicit anonymous/unauthorized case) still
    override it per-call via `headers=`, which httpx merges over this
    default."""
    with TestClient(app, headers={"X-DMS-Principal": "document-service-tests"}) as c:
        yield c


def upload(
    client, *, content=b"Hallo Welt", title="Vertrag", created_by="alice", headers=None, **extra
):
    data = {"title": title, "created_by": created_by, **extra}
    files = {"file": ("vertrag.pdf", content, "application/pdf")}
    return client.post("/documents", data=data, files=files, headers=headers)


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["service"] == "document-service"


def test_metrics_endpoint_exposes_own_pilot_sensors(client):
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "document_upload_duration" in response.text
    assert "document_count_active_total" in response.text


def test_upload_sensor_records_duration_when_active(client, monkeypatch):
    """Before/after like the test below: the module-level sensor registry
    keeps counts from earlier test files' uploads (since P102-S2
    `test_annotations.py` runs first)."""
    monkeypatch.setattr(app.state.upload_duration_sensor, "_is_active", lambda name: True)
    count_before = _extract_metric_value(
        client.get("/metrics").text, "document_upload_duration_count"
    )
    upload(client)
    count_after = _extract_metric_value(
        client.get("/metrics").text, "document_upload_duration_count"
    )
    assert count_after == count_before + 1


def test_upload_sensor_skips_recording_when_inactive(client, monkeypatch):
    """Keine Erfassung bei Deaktivierung (10.1) - nicht nur unsichtbar: der
    Timer wird nie gestartet, `observe()` nie aufgerufen, der Zähler bleibt
    unveränderte (das Histogramm selbst bleibt im Export sichtbar, das ist
    normales `prometheus_client`-Verhalten für einmal registrierte Metriken
    - entscheidend ist der unveränderte Wert). Compares before/after rather
    than asserting an absolute `0.0`: the sensor registry now lives at
    module level (10.1 full rollout, shared across a process's whole
    lifetime, same as in production) instead of being rebuilt fresh on
    every `TestClient(app)` cycle, so its counters can carry state from
    other tests in the same session."""
    monkeypatch.setattr(app.state.upload_duration_sensor, "_is_active", lambda name: False)
    count_before = _extract_metric_value(
        client.get("/metrics").text, "document_upload_duration_count"
    )
    upload(client)
    count_after = _extract_metric_value(
        client.get("/metrics").text, "document_upload_duration_count"
    )
    assert count_after == count_before


def test_create_and_get_document(client):
    response = upload(client)
    assert response.status_code == 201
    body = response.json()
    assert body["current_version_number"] == 1
    assert body["title"] == "Vertrag"

    get_response = client.get(f"/documents/{body['id']}")
    assert get_response.status_code == 200
    assert get_response.json()["id"] == body["id"]


def test_create_document_publishes_event_with_actor(client, monkeypatch):
    """First-class Actor-Feld (5.4b-Voraussetzung, seit P7-S2) - der
    publizierte `document.created`-Event trägt den Hochlader als `actor`,
    nicht nur ad-hoc unter `payload["created_by"]`."""
    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)

    # The uploader is the principal (P85-S4, ADR 0240), not the form field.
    response = upload(client, created_by="spoofed-name", headers={"X-DMS-Principal": "alice"})
    assert response.status_code == 201

    created_events = [e for e in published if e.event_type == "document.created"]
    assert len(created_events) == 1
    assert created_events[0].actor == "alice"


def test_download_current_content_roundtrips_bytes(client):
    body = upload(client, content=b"Original-Inhalt").json()

    response = client.get(f"/documents/{body['id']}/content")
    assert response.status_code == 200
    assert response.content == b"Original-Inhalt"


def test_download_content_returns_404_instead_of_crashing_if_object_missing(client):
    """Regressionstest: eine Inkonsistenz zwischen Document Service (kennt die
    Version) und Storage Service (Objekt fehlt, z. B. weil dessen Metadaten-
    Zeile verloren ging) darf nicht zu einem unbehandelten 500 führen (siehe
    storage_client.ObjectNotFoundError)."""
    body = upload(client, content=b"wird gleich verwaist").json()
    document_id = body["id"]
    checksum = client.get(f"/documents/{document_id}/versions/1").json()["checksum_sha256"]

    # X-DMS-Principal: document-service (Phase 59 Session 2, ADR 0179) -
    # storage-service's object-CRUD endpoints now gate on a fixed trusted-
    # caller set; this test bypasses document-service's own StorageClient
    # (which already sends this header) to simulate a Storage Service
    # inconsistency, so it must assert one of the six trusted identities
    # itself. Pre-existing gap left unnoticed since P59-S2 - fixed here
    # (same fix already applied to ocr-service/rendering-service's
    # identical helpers).
    delete_response = httpx.delete(
        f"{STORAGE_SERVICE_URL}/objects/documents/{document_id}/{checksum}",
        headers={"X-DMS-Principal": "document-service"},
    )
    assert delete_response.status_code == 204

    response = client.get(f"/documents/{document_id}/content")
    assert response.status_code == 404

    response_by_version = client.get(f"/documents/{document_id}/versions/1/content")
    assert response_by_version.status_code == 404


def test_versions_batch_without_principal_returns_401(client):
    response = client.post(
        "/documents/versions/current/batch",
        json={"document_ids": []},
        headers={"X-DMS-Principal": ""},
    )
    assert response.status_code == 401


def test_versions_batch_empty_list_returns_empty_dict(client):
    response = client.post("/documents/versions/current/batch", json={"document_ids": []})
    assert response.status_code == 200
    assert response.json() == {"versions": {}}


def test_versions_batch_omits_unknown_and_deleted_document_ids(client):
    """Phase 50 Session 4: a stale/nonexistent id in the batch is simply
    omitted from the result, not an error - the point being that a single
    bad id in a large folder listing (e.g. a document deleted between the
    folder-children call and this one) shouldn't fail the whole batch."""
    real = upload(client, content=b"echt").json()

    response = client.post(
        "/documents/versions/current/batch",
        json={"document_ids": [real["id"], "unbekannt", real["id"]]},
    )

    assert response.status_code == 200
    versions = response.json()["versions"]
    assert set(versions.keys()) == {real["id"]}
    assert versions[real["id"]]["checksum_sha256"]


def test_versions_batch_returns_current_version_for_each_of_several_documents(client):
    """The actual point of this session: several documents' CURRENT version
    metadata in a single call, matching what a folder listing needs -
    proves the batch isn't just a degenerate single-item wrapper."""
    first = upload(client, content=b"eins", title="a.pdf").json()
    second = upload(client, content=b"zwei-zwei", title="b.pdf").json()
    # A second version on `second` - the batch must return the CURRENT one
    # (version 2), not the first.
    client.post(
        f"/documents/{second['id']}/versions",
        data={"expected_base_version_number": 1, "created_by": "alice"},
        files={"file": ("b.pdf", b"zwei-zwei-neu", "application/pdf")},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.post(
        "/documents/versions/current/batch",
        json={"document_ids": [first["id"], second["id"]]},
    )

    assert response.status_code == 200
    versions = response.json()["versions"]
    assert versions[first["id"]]["size_bytes"] == len(b"eins")
    assert versions[second["id"]]["version_number"] == 2
    assert versions[second["id"]]["size_bytes"] == len(b"zwei-zwei-neu")


def test_versions_batch_omits_a_document_the_caller_cannot_read(client):
    """Same isolation mechanism P50-S3 proved for `rendering-service`,
    applied here: an individually isolated document is omitted from the
    batch result for a principal without an explicit grant, even though it
    exists and has a current version."""
    isolated = upload(client, content=b"isoliert").json()
    httpx.patch(
        f"{PERMISSION_SERVICE_URL}/resources/{isolated['id']}",
        json={"inherit": False},
        timeout=10.0,
    ).raise_for_status()

    scoped_principal = "document-service-tests-versions-batch-scoped"
    response = client.post(
        "/documents/versions/current/batch",
        json={"document_ids": [isolated["id"]]},
        headers={"X-DMS-Principal": scoped_principal},
    )

    assert response.status_code == 200
    assert response.json()["versions"] == {}


def test_download_content_returns_409_if_dehydrated(client):
    """Post-Roadmap Phase 19 Session 11: ein ausgesonderter Dokumentinhalt
    liegt nicht mehr im Storage Service (archival-service hat ihn entfernt) -
    ein generisches 404 wäre hier irreführend (klingt nach einem Datenfehler
    statt einer erwarteten Aussonderung), daher ein eigenes 409 VOR dem
    Storage-Aufruf."""
    document_id = upload(client, content=b"wird ausgesondert").json()["id"]

    dehydrated = client.put(
        f"/documents/{document_id}/dehydrated", headers=ARCHIVAL_SERVICE_HEADERS
    )
    assert dehydrated.status_code == 200

    response = client.get(f"/documents/{document_id}/content")
    assert response.status_code == 409

    response_by_version = client.get(f"/documents/{document_id}/versions/1/content")
    assert response_by_version.status_code == 409

    rehydrated = client.put(
        f"/documents/{document_id}/rehydrated", headers=ARCHIVAL_SERVICE_HEADERS
    )
    assert rehydrated.status_code == 200

    response_after_rehydrate = client.get(f"/documents/{document_id}/content")
    assert response_after_rehydrate.status_code == 200
    assert response_after_rehydrate.content == b"wird ausgesondert"


def test_download_content_rewrites_external_references_in_html_documents(client):
    """Post-Roadmap Phase 21 Session 3 (ADR 0086): `user-ui`s HTML-Vorschau
    rendert über ein `sandbox=""`-`srcDoc`-iframe, das externe Subressourcen-
    Requests NICHT selbst blockiert - `download_current_content`/
    `download_version_content` neutralisieren sie deshalb serverseitig.
    Since Post-Roadmap Phase 32 Session 5 (ADR 0134), also `srcset`/CSS
    `url(...)` - see `test_html_preview_guard.py` for the full, pure-function
    coverage of every attribute/CSS case; this end-to-end test only proves
    the wiring itself still applies to the newer cases too."""
    html = (
        b'<html><body><img src="https://tracker.example/pixel.gif" alt="x">'
        b'<img src="data:image/png;base64,AAAA" alt="ok">'
        b'<img srcset="https://tracker.example/hires.png 2x" alt="y">'
        b'<div style="background-image: url(https://tracker.example/bg.png);"></div>'
        b"</body></html>"
    )
    files = {"file": ("preview.html", html, "text/html")}
    response = client.post(
        "/documents",
        data={"title": "HTML-Dokument", "created_by": "alice"},
        files=files,
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201, response.text
    document_id = response.json()["id"]

    for path in (
        f"/documents/{document_id}/content",
        f"/documents/{document_id}/versions/1/content",
    ):
        download = client.get(path)
        assert download.status_code == 200
        body = download.content.decode("utf-8")
        assert b'src="https://tracker.example/pixel.gif"'.decode() not in body
        assert "Blockierte externe Anfrage: https://tracker.example/pixel.gif" in body
        # data: URIs sind bereits vollständig im Dokument eingebettet - kein
        # Netzwerk-Request, bleiben deshalb unverändert erhalten.
        assert 'src="data:image/png;base64,AAAA"' in body
        assert "srcset=" not in body
        assert "Blockierte externe Anfrage: https://tracker.example/hires.png 2x" in body
        assert "/* Blockierte externe Anfrage: https://tracker.example/bg.png */url()" in body


def test_download_content_leaves_non_html_content_byte_identical(client):
    """Regressionsschutz: die neue HTML-Umschreibung darf keinen anderen
    Content-Type betreffen (siehe auch `test_download_current_content_
    roundtrips_bytes` oben, hier zusätzlich mit einem Inhalt, der zufällig
    wie ein HTML-Fragment aussieht, aber als anderer Content-Type hochgeladen
    wurde)."""
    content = b"<img src='https://example.test/pixel.gif'>"
    files = {"file": ("notiz.txt", content, "text/plain")}
    response = client.post(
        "/documents",
        data={"title": "Textnotiz", "created_by": "alice"},
        files=files,
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201, response.text
    document_id = response.json()["id"]

    download = client.get(f"/documents/{document_id}/content")
    assert download.status_code == 200
    assert download.content == content


def test_get_unknown_document_returns_404(client):
    response = client.get("/documents/does-not-exist")
    assert response.status_code == 404


def test_list_documents_by_folder(client):
    in_folder = upload(client, title="Im Ordner", folder_id="root").json()
    upload(client, title="Ohne Ordner")

    response = client.get("/documents", params={"folder_id": "root"})

    assert response.status_code == 200
    ids = [d["id"] for d in response.json()]
    assert in_folder["id"] in ids
    assert all(d["folder_id"] == "root" for d in response.json())


def test_list_documents_excludes_deleted(client):
    body = upload(client, folder_id="root").json()
    client.delete(f"/documents/{body['id']}", params={"deleted_by": "alice"})

    response = client.get("/documents", params={"folder_id": "root"})

    assert body["id"] not in [d["id"] for d in response.json()]


def test_list_documents_unknown_folder_returns_empty(client):
    response = client.get("/documents", params={"folder_id": "does-not-exist"})
    assert response.status_code == 200
    assert response.json() == []


def test_create_document_rejected_during_maintenance_mode(client):
    """Maintenance mode (4.8), Category A (Phase 51 Session 4, ADR 0152) -
    reads the gateway-forwarded `X-DMS-Maintenance-Active` header (no
    gateway in this test run, simulated directly), same pattern as
    `workflow-service`'s `test_start_instance_rejected_during_maintenance_
    mode`. Fires before the virus-scan/storage cascade this check exists to
    guard - here also before folder/license validation, since it's checked
    right after the principal header."""
    response = client.post(
        "/documents",
        data={"title": "X", "created_by": "alice"},
        files={"file": ("x.pdf", b"data", "application/pdf")},
        headers={"X-DMS-Principal": "alice", "X-DMS-Maintenance-Active": "true"},
    )
    assert response.status_code == 503


def test_checkin_version_rejected_during_maintenance_mode(client):
    """Same as above, for the other endpoint that cascades into
    virus-scan-service/storage-service. Fires before the document even
    needs to exist (the maintenance check runs unconditionally, the
    permission check only when `target_document` resolves) - an unknown
    `document_id` still gets `503`, not `404`."""
    response = client.post(
        "/documents/does-not-exist/versions",
        data={"expected_base_version_number": 1, "created_by": "alice"},
        files={"file": ("v2.pdf", b"v2", "application/pdf")},
        headers={"X-DMS-Principal": "alice", "X-DMS-Maintenance-Active": "true"},
    )
    assert response.status_code == 503


def test_create_document_rejects_infected_upload(client):
    response = upload(client, content=EICAR_SIGNATURE)

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "virus_detected"
    assert response.json()["detail"]["threat_name"] == "Eicar-Test-Signature"


def test_checkin_rejects_infected_version_without_creating_it(client):
    body = upload(client, content=b"v1").json()
    document_id = body["id"]

    response = client.post(
        f"/documents/{document_id}/versions",
        data={"expected_base_version_number": 1, "created_by": "alice"},
        files={"file": ("infiziert.pdf", EICAR_SIGNATURE, "application/pdf")},
        headers={"X-DMS-Principal": "alice"},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "virus_detected"

    versions = client.get(f"/documents/{document_id}/versions").json()
    assert len(versions) == 1

    download = client.get(f"/documents/{document_id}/content")
    assert download.content == b"v1"


def test_checkin_normal_version_and_download(client):
    body = upload(client, content=b"v1").json()
    document_id = body["id"]

    response = client.post(
        f"/documents/{document_id}/versions",
        data={"expected_base_version_number": 1, "created_by": "alice"},
        files={"file": ("vertrag.pdf", b"v2", "application/pdf")},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201
    result = response.json()
    assert result["is_conflict"] is False
    assert result["version"]["version_number"] == 2

    download = client.get(f"/documents/{document_id}/content")
    assert download.content == b"v2"


def test_checkin_stale_base_produces_conflict_copy_without_moving_current(client):
    body = upload(client, content=b"v1").json()
    document_id = body["id"]

    client.post(
        f"/documents/{document_id}/versions",
        data={"expected_base_version_number": 1, "created_by": "bob"},
        files={"file": ("vertrag.pdf", b"bobs-version", "application/pdf")},
        headers={"X-DMS-Principal": "bob"},
    )

    conflict_response = client.post(
        f"/documents/{document_id}/versions",
        data={"expected_base_version_number": 1, "created_by": "alice"},
        files={"file": ("vertrag.pdf", b"alice-stale-version", "application/pdf")},
        headers={"X-DMS-Principal": "alice"},
    )
    assert conflict_response.status_code == 201
    conflict_result = conflict_response.json()
    assert conflict_result["is_conflict"] is True
    assert "_conflict_alice_" in conflict_result["version"]["filename"]

    current = client.get(f"/documents/{document_id}/content")
    assert current.content == b"bobs-version"


def test_lock_conflict_returns_409(client):
    body = upload(client).json()
    document_id = body["id"]

    first = client.post(
        f"/documents/{document_id}/lock",
        json={"locked_by": "alice", "session_id": "s1"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert first.status_code == 201

    second = client.post(
        f"/documents/{document_id}/lock",
        json={"locked_by": "bob", "session_id": "s2"},
        headers={"X-DMS-Principal": "bob"},
    )
    assert second.status_code == 409


def test_checkin_lock_conflict_returns_409_without_scanning_or_uploading(client, monkeypatch):
    """P66-S3: the lock-conflict precondition previously ran only inside
    `repository.checkin_version`, AFTER the virus scan and the full
    storage-service upload had already happened unconditionally - wasting
    both on a request that was always going to 409. `check_lock_for_checkin`
    now runs first; this asserts the scan is never even attempted."""
    body = upload(client, content=b"v1").json()
    document_id = body["id"]
    client.post(
        f"/documents/{document_id}/lock",
        json={"locked_by": "alice", "session_id": "s1"},
        headers={"X-DMS-Principal": "alice"},
    )

    scan_called = False

    async def fake_scan(**kwargs):
        nonlocal scan_called
        scan_called = True

    monkeypatch.setattr(app.state.virus_scan_client, "scan", fake_scan)

    response = client.post(
        f"/documents/{document_id}/versions",
        data={"expected_base_version_number": 1, "created_by": "bob"},
        files={"file": ("vertrag.pdf", b"v2", "application/pdf")},
        headers={"X-DMS-Principal": "bob"},
    )

    assert response.status_code == 409
    assert scan_called is False


def test_release_lock_wrong_holder_returns_403(client):
    body = upload(client).json()
    document_id = body["id"]
    client.post(
        f"/documents/{document_id}/lock",
        json={"locked_by": "alice", "session_id": "s1"},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.request(
        "DELETE",
        f"/documents/{document_id}/lock",
        json={"released_by": "bob"},
        headers={"X-DMS-Principal": "bob"},
    )
    assert response.status_code == 403


def test_force_release_then_conflicting_checkin(client):
    body = upload(client, content=b"v1").json()
    document_id = body["id"]
    client.post(
        f"/documents/{document_id}/lock",
        json={"locked_by": "alice", "session_id": "s1"},
        headers={"X-DMS-Principal": "alice"},
    )

    force_response = client.post(
        f"/documents/{document_id}/lock/force-release",
        json={"released_by": "admin", "reason": "Mitarbeiter im Urlaub"},
        headers={"X-DMS-Principal": "admin"},
    )
    assert force_response.status_code == 200
    assert force_response.json()["status"] == "released"
    assert force_response.json()["lock"]["locked_by"] == "alice"

    # Sperre ist wirklich weg - Bob kann jetzt normal einchecken.
    bob_response = client.post(
        f"/documents/{document_id}/versions",
        data={"expected_base_version_number": 1, "created_by": "bob"},
        files={"file": ("vertrag.pdf", b"bobs-version", "application/pdf")},
        headers={"X-DMS-Principal": "bob"},
    )
    assert bob_response.json()["is_conflict"] is False

    # Alice versucht danach ebenfalls einzuchecken - landet als Konfliktkopie.
    alice_response = client.post(
        f"/documents/{document_id}/versions",
        data={"expected_base_version_number": 1, "created_by": "alice"},
        files={"file": ("vertrag.pdf", b"alice-stale", "application/pdf")},
        headers={"X-DMS-Principal": "alice"},
    )
    assert alice_response.json()["is_conflict"] is True


def test_force_release_requires_the_document_lock_capability(client):
    """P85-S2 (ADR 0240): force-releasing someone else's lock had no
    permission check at all; now it needs `admin.document_lock`."""
    document_id = upload(client).json()["id"]
    client.post(
        f"/documents/{document_id}/lock",
        json={"locked_by": "alice", "session_id": "s1"},
        headers={"X-DMS-Principal": "alice"},
    )

    unprivileged = client.post(
        f"/documents/{document_id}/lock/force-release",
        json={"released_by": "admin", "reason": "spoofed name"},
        headers={"X-DMS-Principal": "mallory"},
    )
    assert unprivileged.status_code == 403

    anonymous = client.post(
        f"/documents/{document_id}/lock/force-release",
        json={"released_by": "admin", "reason": "no principal"},
        headers={"X-DMS-Principal": ""},  # the client fixture sets one by default
    )
    assert anonymous.status_code == 401


def test_force_release_with_approval_required_defers_execution(client):
    """Vier-Augen-Retrofit (4.3, P6-S4): mit aktivierter Genehmigungspflicht
    wird die Sperre NICHT sofort aufgehoben - echte Integration gegen den
    lokal laufenden permission-service, gleiches "kein Mocking von
    Sibling-Services"-Muster wie folder_client/object_type_client."""
    httpx.put(
        f"{PERMISSION_SERVICE_URL}/approval-config/document.force_unlock",
        json={"requires_approval": True},
        headers={"X-DMS-Principal": ROLE_ADMIN_PRINCIPAL_ID},
    )
    try:
        body = upload(client, content=b"v1").json()
        document_id = body["id"]
        client.post(
            f"/documents/{document_id}/lock",
            json={"locked_by": "alice", "session_id": "s1"},
            headers={"X-DMS-Principal": "alice"},
        )

        response = client.post(
            f"/documents/{document_id}/lock/force-release",
            json={"released_by": "admin", "reason": "Test"},
            headers={"X-DMS-Principal": "admin"},
        )
        assert response.status_code == 200
        result = response.json()
        assert result["status"] == "pending_approval"
        assert result["approval_request_id"] is not None
        assert result["lock"] is None

        # Sperre ist weiterhin aktiv - keine sofortige Ausfuehrung, die
        # tatsaechliche Ausfuehrung folgt asynchron ueber consumer.py, sobald
        # das Approval-Event eintrifft (siehe test_consumer.py).
        lock_response = client.get(f"/documents/{document_id}/lock")
        assert lock_response.json()["locked_by"] == "alice"
    finally:
        httpx.put(
            f"{PERMISSION_SERVICE_URL}/approval-config/document.force_unlock",
            json={"requires_approval": False},
            headers={"X-DMS-Principal": ROLE_ADMIN_PRINCIPAL_ID},
        )


def test_update_document_metadata(client):
    body = upload(client, title="Alt").json()
    document_id = body["id"]

    response = client.patch(
        f"/documents/{document_id}",
        json={"title": "Neu", "attributes": {"foo": "bar"}},
    )

    assert response.status_code == 200
    updated = response.json()
    assert updated["title"] == "Neu"
    assert updated["attributes"] == {"foo": "bar"}

    get_response = client.get(f"/documents/{document_id}")
    assert get_response.json()["title"] == "Neu"


def test_update_document_metadata_partial_update_keeps_title(client):
    body = upload(client, title="Bleibt").json()
    document_id = body["id"]

    response = client.patch(f"/documents/{document_id}", json={"attributes": {"foo": "bar"}})

    assert response.status_code == 200
    assert response.json()["title"] == "Bleibt"


def test_update_document_metadata_unknown_document_returns_404(client):
    response = client.patch("/documents/does-not-exist", json={"title": "x"})
    assert response.status_code == 404


def test_update_document_moves_to_new_folder(client):
    """P12-S1 (WebDAV-Connector-Nutzerwunsch): Dokumente konnten bislang nicht
    zwischen Ordnern verschoben werden, anders als folder-service seit P3-S3
    für Ordner selbst (`PATCH /folders/{id}` mit `parent_id`)."""
    new_folder = httpx.post(
        f"{FOLDER_SERVICE_URL}/folders",
        json={"name": "Zielordner", "parent_id": "root", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    document_id = upload(client, folder_id="root").json()["id"]

    response = client.patch(f"/documents/{document_id}", json={"folder_id": new_folder["id"]})

    assert response.status_code == 200
    assert response.json()["folder_id"] == new_folder["id"]
    get_response = client.get(f"/documents/{document_id}")
    assert get_response.json()["folder_id"] == new_folder["id"]


def test_update_document_move_to_unknown_folder_returns_400(client):
    document_id = upload(client, folder_id="root").json()["id"]

    response = client.patch(f"/documents/{document_id}", json={"folder_id": "does-not-exist"})

    assert response.status_code == 400
    assert response.json()["detail"] == "folder_id 'does-not-exist' unbekannt"
    # Unveraendert bei fehlgeschlagenem Move.
    assert client.get(f"/documents/{document_id}").json()["folder_id"] == "root"


def test_update_document_without_folder_id_keeps_current_folder(client):
    document_id = upload(client, title="Bleibt im Ordner", folder_id="root").json()["id"]

    response = client.patch(f"/documents/{document_id}", json={"title": "Umbenannt"})

    assert response.status_code == 200
    assert response.json()["folder_id"] == "root"


def test_create_document_discards_client_supplied_kennzeichen(client):
    response = upload(client, attributes='{"Kennzeichen": "FAKE-001"}')
    assert response.status_code == 201
    assert "Kennzeichen" not in response.json()["attributes"]


def test_create_document_renders_kennzeichen_attribute_placeholder(client):
    """P17-S2 (14.2) - attributbasierter Kennzeichen-Platzhalter, echter
    End-zu-Ende-Durchlauf gegen den laufenden object-type-service. Grundlage
    für das eGov-Aktenzeichen-Format `{Federführung}-{YYYY}-{Laufende_Nummer}`
    (siehe packages/egov/)."""
    object_type_id = httpx.post(
        f"{OBJECT_TYPE_SERVICE_URL}/object-types",
        json={
            "name": f"akte-test-type-{uuid.uuid4().hex[:8]}",
            "applies_to": "document",
            "attributes": [{"name": "Federführung", "type": "string", "required": True}],
            "kennzeichen_format": "{Federführung}-{Laufende_Nummer}",
        },
        timeout=30.0,
        headers=OBJECT_CONFIG_ADMIN_HEADERS,
    ).json()["id"]

    response = upload(
        client, object_type_id=str(object_type_id), attributes='{"Federführung": "IT"}'
    )
    assert response.status_code == 201
    kennzeichen = response.json()["attributes"]["Kennzeichen"]
    assert kennzeichen.startswith("IT-")


def test_create_document_missing_kennzeichen_attribute_returns_422(client):
    object_type_id = httpx.post(
        f"{OBJECT_TYPE_SERVICE_URL}/object-types",
        json={
            "name": f"akte-ohne-wert-test-type-{uuid.uuid4().hex[:8]}",
            "applies_to": "document",
            # Bewusst NICHT `required`, sonst würde bereits `validate()` mit
            # `400` ablehnen, bevor `next_kennzeichen()` überhaupt aufgerufen
            # wird - dieser Test prüft gezielt den Fallback-Pfad in
            # `object_type_client.next_kennzeichen()`/`MissingKennzeichenAttributeError`.
            "attributes": [{"name": "Federführung", "type": "string"}],
            "kennzeichen_format": "{Federführung}-{Laufende_Nummer}",
        },
        timeout=30.0,
        headers=OBJECT_CONFIG_ADMIN_HEADERS,
    ).json()["id"]

    response = upload(client, object_type_id=str(object_type_id))
    assert response.status_code == 422


def test_update_kennzeichen_without_admin_role_returns_403(client):
    body = upload(client, attributes='{"foo": "bar"}').json()
    document_id = body["id"]

    response = client.patch(
        f"/documents/{document_id}",
        json={"attributes": {"foo": "bar", "Kennzeichen": "2026-001"}},
    )
    assert response.status_code == 403


def test_update_kennzeichen_with_admin_role_succeeds(client):
    body = upload(client, attributes='{"foo": "bar"}').json()
    document_id = body["id"]

    response = client.patch(
        f"/documents/{document_id}",
        json={"attributes": {"foo": "bar", "Kennzeichen": "2026-001"}},
        headers={"X-DMS-Roles": "dms-admin"},
    )
    assert response.status_code == 200
    assert response.json()["attributes"]["Kennzeichen"] == "2026-001"


def test_update_kennzeichen_with_other_roles_still_returns_403(client):
    body = upload(client, attributes='{"foo": "bar"}').json()
    document_id = body["id"]

    response = client.patch(
        f"/documents/{document_id}",
        json={"attributes": {"foo": "bar", "Kennzeichen": "2026-001"}},
        headers={"X-DMS-Roles": "some-other-role,another-role"},
    )
    assert response.status_code == 403


def test_update_attributes_without_touching_kennzeichen_needs_no_role(client):
    body = upload(client, attributes='{"foo": "bar"}').json()
    document_id = body["id"]

    response = client.patch(f"/documents/{document_id}", json={"attributes": {"foo": "baz"}})
    assert response.status_code == 200
    assert response.json()["attributes"] == {"foo": "baz"}


def test_removing_existing_kennzeichen_via_attribute_replace_needs_admin_role(client):
    body = upload(client, attributes='{"foo": "bar"}').json()
    document_id = body["id"]
    client.patch(
        f"/documents/{document_id}",
        json={"attributes": {"Kennzeichen": "2026-001"}},
        headers={"X-DMS-Roles": "dms-admin"},
    )

    response = client.patch(f"/documents/{document_id}", json={"attributes": {"foo": "bar"}})
    assert response.status_code == 403


def _kennzeichen_format_object_type_id(
    kennzeichen_format: str, *, attributes: list | None = None
) -> str:
    """P63-S3: a fresh object type with a configured `kennzeichen_format`
    but no REQUIRED attributes, so `upload()` without `attributes` still
    succeeds - the format-shape check under test here only fires on the
    manual `PATCH` path, not document creation. `attributes` still needs
    to declare any attribute-name placeholder the format references
    (`_validate_kennzeichen_format` rejects an unrecognized placeholder at
    object-type save time otherwise), just not as `required`."""
    response = httpx.post(
        f"{OBJECT_TYPE_SERVICE_URL}/object-types",
        json={
            "name": f"kennzeichen-shape-test-type-{uuid.uuid4().hex[:8]}",
            "applies_to": "document",
            "kennzeichen_format": kennzeichen_format,
            "attributes": attributes or [],
        },
        timeout=30.0,
        headers=OBJECT_CONFIG_ADMIN_HEADERS,
    )
    response.raise_for_status()
    return str(response.json()["id"])


def test_update_kennzeichen_rejects_a_value_not_matching_the_configured_format(client):
    """P63-S3 (ADR 0192): previously only role-gated, never validated
    against the object type's own `kennzeichen_format` shape - a
    `dms-admin` could write an arbitrary string that breaks the
    reference-number contract other services rely on."""
    object_type_id = _kennzeichen_format_object_type_id("{YYYY}-{Laufende_Nummer}")
    document_id = upload(client, object_type_id=object_type_id).json()["id"]

    response = client.patch(
        f"/documents/{document_id}",
        json={"attributes": {"Kennzeichen": "not-shaped-like-the-format-at-all"}},
        headers={"X-DMS-Roles": "dms-admin"},
    )
    assert response.status_code == 422


def test_update_kennzeichen_accepts_a_value_matching_the_configured_format(client):
    object_type_id = _kennzeichen_format_object_type_id("{YYYY}-{Laufende_Nummer}")
    document_id = upload(client, object_type_id=object_type_id).json()["id"]

    response = client.patch(
        f"/documents/{document_id}",
        json={"attributes": {"Kennzeichen": "2026-001"}},
        headers={"X-DMS-Roles": "dms-admin"},
    )
    assert response.status_code == 200
    assert response.json()["attributes"]["Kennzeichen"] == "2026-001"


def test_update_kennzeichen_accepts_a_larger_laufende_nummer_than_the_minimum_width(client):
    """`Laufende_Nummer` renders as AT LEAST 3 digits
    (`object_type_service.repository._render_kennzeichen`'s own
    `f"{n:03d}"` is a minimum width, not a truncation) - a real counter
    that has grown past 999 must still be accepted."""
    object_type_id = _kennzeichen_format_object_type_id("{YYYY}-{Laufende_Nummer}")
    document_id = upload(client, object_type_id=object_type_id).json()["id"]

    response = client.patch(
        f"/documents/{document_id}",
        json={"attributes": {"Kennzeichen": "2026-12345"}},
        headers={"X-DMS-Roles": "dms-admin"},
    )
    assert response.status_code == 200


def test_update_kennzeichen_with_attribute_placeholder_accepts_any_shape_for_that_segment(client):
    """A placeholder referencing an object-type attribute (P17-S2, e.g.
    `{Federführung}`) has an unconstrained value shape - the format-shape
    check must not reject a legitimate value just because it can't model
    what that segment should look like."""
    object_type_id = _kennzeichen_format_object_type_id(
        "{Federführung}-{Laufende_Nummer}",
        attributes=[{"name": "Federführung", "type": "string"}],
    )
    document_id = upload(
        client, object_type_id=object_type_id, attributes='{"Federführung": "IT"}'
    ).json()["id"]

    response = client.patch(
        f"/documents/{document_id}",
        json={"attributes": {"Federführung": "IT", "Kennzeichen": "Any-Free-Form-Text-Here-001"}},
        headers={"X-DMS-Roles": "dms-admin"},
    )
    assert response.status_code == 200


def test_update_kennzeichen_clearing_the_value_needs_no_format_match(client):
    """Clearing the field is a legitimate admin action - nothing to
    validate a format-shape against. The object type's `kennzeichen_format`
    auto-generates a real `Kennzeichen` on upload (see
    `test_create_document_renders_kennzeichen_attribute_placeholder`) -
    its exact value doesn't matter here, only that clearing it afterward
    succeeds."""
    object_type_id = _kennzeichen_format_object_type_id("{YYYY}-{Laufende_Nummer}")
    document_id = upload(client, object_type_id=object_type_id).json()["id"]

    response = client.patch(
        f"/documents/{document_id}",
        json={"attributes": {}},
        headers={"X-DMS-Roles": "dms-admin"},
    )
    assert response.status_code == 200
    assert "Kennzeichen" not in response.json()["attributes"]


def _reference_object_type_id(reference_target: str | None) -> str:
    """P64-S1 (4.5): a fresh document object type with one non-required
    `type: "reference"` attribute, optionally declaring `reference_target`
    (`"document"`/`"folder"`) - non-required so uploading without setting
    it still succeeds (the value's own presence/shape is what
    `dms_constraint_engine` already checked before P64-S1; the existence
    check under test here is layered on top, only for a NON-empty value)."""
    attribute: dict = {"name": "Verweis", "type": "reference"}
    if reference_target is not None:
        attribute["reference_target"] = reference_target
    response = httpx.post(
        f"{OBJECT_TYPE_SERVICE_URL}/object-types",
        json={
            "name": f"reference-test-type-{uuid.uuid4().hex[:8]}",
            "applies_to": "document",
            "attributes": [attribute],
        },
        timeout=30.0,
        headers=OBJECT_CONFIG_ADMIN_HEADERS,
    )
    response.raise_for_status()
    return str(response.json()["id"])


def test_create_document_rejects_a_reference_attribute_pointing_at_a_nonexistent_document(client):
    """P64-S1 (4.5): existence check for `reference_target: "document"` -
    the value's own shape (non-empty string) is already accepted by
    `dms_constraint_engine`, which stays DB-free per ADR 0003 and cannot
    check existence itself - this is the caller-side half of that split."""
    object_type_id = _reference_object_type_id("document")

    response = upload(
        client,
        object_type_id=object_type_id,
        attributes='{"Verweis": "00000000-0000-0000-0000-000000000000"}',
    )
    assert response.status_code == 422


def test_create_document_accepts_a_reference_attribute_pointing_at_an_existing_document(client):
    object_type_id = _reference_object_type_id("document")
    target_document_id = upload(client).json()["id"]

    response = upload(
        client,
        object_type_id=object_type_id,
        attributes=f'{{"Verweis": "{target_document_id}"}}',
    )
    assert response.status_code == 201
    assert response.json()["attributes"]["Verweis"] == target_document_id


def test_update_document_rejects_a_reference_attribute_pointing_at_a_nonexistent_folder(client):
    object_type_id = _reference_object_type_id("folder")
    document_id = upload(client, object_type_id=object_type_id).json()["id"]

    response = client.patch(
        f"/documents/{document_id}",
        json={"attributes": {"Verweis": "00000000-0000-0000-0000-000000000000"}},
    )
    assert response.status_code == 422


def test_update_document_accepts_a_reference_attribute_pointing_at_an_existing_folder(client):
    # "root" (settings.ROOT_FOLDER_ID) is a real, always-seeded row in
    # folder-service, not a sentinel this check would need to special-case.
    object_type_id = _reference_object_type_id("folder")
    document_id = upload(client, object_type_id=object_type_id).json()["id"]

    response = client.patch(
        f"/documents/{document_id}",
        json={"attributes": {"Verweis": "root"}},
    )
    assert response.status_code == 200
    assert response.json()["attributes"]["Verweis"] == "root"


def test_reference_attribute_without_reference_target_is_left_unchecked(client):
    """No `reference_target` declared on the attribute definition -
    pre-existing, still-supported format-only behavior, no existence
    check performed at all (a value that couldn't possibly exist is
    nonetheless accepted)."""
    object_type_id = _reference_object_type_id(None)

    response = upload(
        client,
        object_type_id=object_type_id,
        attributes='{"Verweis": "definitely-does-not-exist-anywhere"}',
    )
    assert response.status_code == 201


# --- Draft / pre-registration lifecycle (post-roadmap phase 31 session 2,
# ADR 0113) -----------------------------------------------------------


def test_create_document_without_draft_is_registered_immediately(client):
    response = upload(client)
    assert response.status_code == 201
    assert response.json()["registered_at"] is not None


def test_create_document_as_draft_has_no_registered_at_or_kennzeichen(client):
    object_type_id = httpx.post(
        f"{OBJECT_TYPE_SERVICE_URL}/object-types",
        json={
            "name": f"draft-test-type-{uuid.uuid4().hex[:8]}",
            "applies_to": "document",
            "attributes": [{"name": "Federführung", "type": "string", "required": True}],
            "kennzeichen_format": "{Federführung}-{Laufende_Nummer}",
        },
        timeout=30.0,
        headers=OBJECT_CONFIG_ADMIN_HEADERS,
    ).json()["id"]

    response = upload(
        client,
        object_type_id=str(object_type_id),
        attributes='{"Federführung": "IT"}',
        draft="true",
    )
    assert response.status_code == 201
    body = response.json()
    assert body["registered_at"] is None
    assert "Kennzeichen" not in body["attributes"]


def test_register_draft_document_assigns_kennzeichen(client):
    object_type_id = httpx.post(
        f"{OBJECT_TYPE_SERVICE_URL}/object-types",
        json={
            "name": f"draft-register-test-type-{uuid.uuid4().hex[:8]}",
            "applies_to": "document",
            "attributes": [{"name": "Federführung", "type": "string", "required": True}],
            "kennzeichen_format": "{Federführung}-{Laufende_Nummer}",
        },
        timeout=30.0,
        headers=OBJECT_CONFIG_ADMIN_HEADERS,
    ).json()["id"]
    document_id = upload(
        client,
        object_type_id=str(object_type_id),
        attributes='{"Federführung": "IT"}',
        draft="true",
    ).json()["id"]

    response = client.post(
        f"/documents/{document_id}/register",
        json={"registered_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["registered_at"] is not None
    assert body["attributes"]["Kennzeichen"].startswith("IT-")


def test_register_draft_document_without_object_type_just_sets_registered_at(client):
    document_id = upload(client, draft="true").json()["id"]

    response = client.post(
        f"/documents/{document_id}/register",
        json={"registered_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["registered_at"] is not None
    assert "Kennzeichen" not in body["attributes"]


def test_register_already_registered_document_returns_409(client):
    document_id = upload(client).json()["id"]

    response = client.post(
        f"/documents/{document_id}/register",
        json={"registered_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    assert response.status_code == 409


def test_register_unknown_document_returns_404(client):
    response = client.post(
        "/documents/does-not-exist/register",
        json={"registered_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 404


def test_list_documents_registered_filter(client):
    """`registered` (post-roadmap phase 31 session 7, ADR 0118)."""
    draft_id = upload(client, title="Entwurf", folder_id="root", draft="true").json()["id"]
    regular_id = upload(client, title="Regulär", folder_id="root").json()["id"]

    unfiltered = {d["id"] for d in client.get("/documents?folder_id=root").json()}
    assert {draft_id, regular_id} <= unfiltered

    drafts_only = {d["id"] for d in client.get("/documents?folder_id=root&registered=false").json()}
    assert draft_id in drafts_only
    assert regular_id not in drafts_only

    registered_only = {
        d["id"] for d in client.get("/documents?folder_id=root&registered=true").json()
    }
    assert regular_id in registered_only
    assert draft_id not in registered_only


# --- Work tray promotion (post-roadmap phase 31 session 7, ADR 0118) --


def test_promote_draft_document_without_target_folder_just_registers(client):
    """No `target_folder_id` given - identical outcome to `register`."""
    document_id = upload(client, draft="true").json()["id"]

    response = client.post(
        f"/documents/{document_id}/promote",
        json={"promoted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["registered_at"] is not None
    assert body["folder_id"] is None


def test_promote_draft_document_moves_to_target_folder(client):
    new_folder = httpx.post(
        f"{FOLDER_SERVICE_URL}/folders",
        json={"name": "Zielordner-Promote", "parent_id": "root", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    document_id = upload(client, folder_id="root", draft="true").json()["id"]

    response = client.post(
        f"/documents/{document_id}/promote",
        json={"promoted_by": "alice", "target_folder_id": new_folder["id"]},
        headers={"X-DMS-Principal": "alice"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["registered_at"] is not None
    assert body["folder_id"] == new_folder["id"]
    get_response = client.get(f"/documents/{document_id}")
    assert get_response.json()["folder_id"] == new_folder["id"]


def test_promote_already_registered_document_returns_409(client):
    document_id = upload(client).json()["id"]

    response = client.post(
        f"/documents/{document_id}/promote",
        json={"promoted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    assert response.status_code == 409


def test_promote_unknown_document_returns_404(client):
    response = client.post(
        "/documents/does-not-exist/promote",
        json={"promoted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 404


def test_promote_draft_document_unknown_target_folder_returns_400(client):
    document_id = upload(client, folder_id="root", draft="true").json()["id"]

    response = client.post(
        f"/documents/{document_id}/promote",
        json={"promoted_by": "alice", "target_folder_id": "does-not-exist"},
        headers={"X-DMS-Principal": "alice"},
    )

    assert response.status_code == 400
    # Not registered either - a failed move doesn't partially apply the
    # promotion (both steps share one commit).
    assert client.get(f"/documents/{document_id}").json()["registered_at"] is None


def test_upload_content_type_is_sniffed_not_trusted(client):
    """P5d-S1: der vom Browser gesendete Header wird nicht mehr übernommen -
    hier klar sichtbar, da `upload()` Klartext-Inhalt als "application/pdf"
    deklariert, aber das tatsächliche Byte-Sniffing "text/plain" ermittelt."""
    body = upload(client, content=b"Hallo Welt").json()
    version = client.get(f"/documents/{body['id']}/versions/1").json()
    assert version["content_type"] == "text/plain"


def test_checkin_content_type_is_sniffed_not_trusted(client):
    body = upload(client, content=b"v1").json()
    document_id = body["id"]

    client.post(
        f"/documents/{document_id}/versions",
        data={"expected_base_version_number": 1, "created_by": "alice"},
        files={"file": ("daten.json", b'{"a": 1}', "application/pdf")},
        headers={"X-DMS-Principal": "alice"},
    )

    version = client.get(f"/documents/{document_id}/versions/2").json()
    assert version["content_type"] == "application/json"


def test_upload_rejects_content_type_not_on_whitelist(client):
    config_response = client.put(
        "/upload-config",
        json={"allowed_content_types": ["application/pdf"]},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )
    assert config_response.status_code == 200

    response = upload(client, content=b"Hallo Welt")  # sniffed als text/plain

    assert response.status_code == 400


def test_upload_allows_content_type_on_whitelist(client):
    client.put(
        "/upload-config",
        json={"allowed_content_types": ["text/plain"]},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )

    response = upload(client, content=b"Hallo Welt")

    assert response.status_code == 201


def test_upload_config_empty_whitelist_means_no_restriction(client):
    response = client.get("/upload-config")
    assert response.status_code == 200
    assert response.json()["allowed_content_types"] == []

    response = upload(client, content=b"Hallo Welt")
    assert response.status_code == 201


def test_put_upload_config_persists(client):
    put_response = client.put(
        "/upload-config",
        json={"allowed_content_types": ["application/pdf", "text/plain"]},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )
    assert put_response.status_code == 200
    assert put_response.json()["allowed_content_types"] == ["application/pdf", "text/plain"]

    get_response = client.get("/upload-config")
    assert get_response.json()["allowed_content_types"] == ["application/pdf", "text/plain"]


def test_put_upload_config_without_principal_header_is_401(client):
    response = client.put(
        "/upload-config",
        json={"allowed_content_types": []},
        headers={"X-DMS-Principal": ""},
    )
    assert response.status_code == 401


def test_put_upload_config_without_document_config_permission_is_403(client):
    response = client.put(
        "/upload-config",
        json={"allowed_content_types": []},
        headers={"X-DMS-Principal": "some-random-authenticated-caller"},
    )
    assert response.status_code == 403


def test_audit_trace_config_defaults_to_logging_everything(client):
    response = client.get("/audit-trace-config")
    assert response.status_code == 200
    body = response.json()
    assert body["log_viewed"] is True
    assert body["log_downloaded"] is True


def test_put_audit_trace_config_persists(client):
    put_response = client.put(
        "/audit-trace-config",
        json={"log_viewed": False, "log_downloaded": True},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )
    assert put_response.status_code == 200
    assert put_response.json()["log_viewed"] is False

    get_response = client.get("/audit-trace-config")
    assert get_response.json()["log_viewed"] is False
    assert get_response.json()["log_downloaded"] is True


def test_audit_trace_role_override_create_list_delete(client):
    role = f"auditor-{uuid.uuid4().hex[:8]}"
    _create_realm_role(role)
    create_response = client.put(
        f"/audit-trace-role-overrides/{role}",
        json={"log_viewed": True, "log_downloaded": None},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )
    assert create_response.status_code == 200
    assert create_response.json()["role"] == role

    list_response = client.get("/audit-trace-role-overrides")
    assert [o["role"] for o in list_response.json()] == [role]

    delete_response = client.delete(
        f"/audit-trace-role-overrides/{role}", headers=DOCUMENT_CONFIG_ADMIN_HEADERS
    )
    assert delete_response.status_code == 204
    assert client.get("/audit-trace-role-overrides").json() == []


def test_audit_trace_role_override_with_unknown_role_returns_422(client):
    # P66-S1: previously any free-text role name was accepted with no
    # existence check against auth-service's real Keycloak realm roles.
    response = client.put(
        f"/audit-trace-role-overrides/definitely-not-a-real-role-{uuid.uuid4().hex[:8]}",
        json={"log_viewed": True, "log_downloaded": None},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )
    assert response.status_code == 422


def test_delete_unknown_audit_trace_role_override_returns_404(client):
    response = client.delete(
        "/audit-trace-role-overrides/does-not-exist", headers=DOCUMENT_CONFIG_ADMIN_HEADERS
    )
    assert response.status_code == 404


def _published_event_types(published: list[Event]) -> list[str]:
    return [e.event_type for e in published]


def test_get_document_publishes_viewed_event_by_default(client, monkeypatch):
    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)

    body = upload(client).json()
    published.clear()  # nur den Read-Zugriff selbst betrachten

    response = client.get(f"/documents/{body['id']}", headers={"X-DMS-Username": "bob"})
    assert response.status_code == 200

    viewed = [e for e in published if e.event_type == "document.viewed"]
    assert len(viewed) == 1
    assert viewed[0].subject == body["id"]
    assert viewed[0].actor == "bob"


def test_download_content_publishes_downloaded_event_by_default(client, monkeypatch):
    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)

    body = upload(client).json()
    published.clear()

    response = client.get(f"/documents/{body['id']}/content", headers={"X-DMS-Username": "bob"})
    assert response.status_code == 200

    downloaded = [e for e in published if e.event_type == "document.downloaded"]
    assert len(downloaded) == 1
    assert downloaded[0].actor == "bob"


def test_get_document_does_not_publish_when_base_config_disables_viewed(client, monkeypatch):
    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)

    client.put(
        "/audit-trace-config",
        json={"log_viewed": False, "log_downloaded": True},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )
    body = upload(client).json()
    published.clear()

    client.get(f"/documents/{body['id']}")

    assert "document.viewed" not in _published_event_types(published)


def test_filing_into_a_folder_the_caller_may_not_read_is_403(client, monkeypatch):
    """P105-S48: folder-service's 403 was an unhandled 500 (a revoked guest)."""
    from document_service.folder_client import FolderAccessDeniedError

    async def refused(folder_id, *, x_dms_principal=""):
        raise FolderAccessDeniedError(folder_id)

    monkeypatch.setattr(app.state.folder_client, "get", refused)
    response = upload(client, folder_id="fremd")
    assert response.status_code == 403
    assert response.json()["detail"] == "Kein Zugriff auf den Zielordner"


def test_a_guest_of_another_tenant_is_always_traced(client, monkeypatch):
    """P105-S48: views by a guest token are logged even with the trace off."""
    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)
    client.put(
        "/audit-trace-config",
        json={"log_viewed": False, "log_downloaded": False},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )
    body = upload(client).json()
    published.clear()

    client.get(f"/documents/{body['id']}", headers={"X-DMS-Roles": "user"})
    assert "document.viewed" not in _published_event_types(published)
    client.get(
        f"/documents/{body['id']}", headers={"X-DMS-Roles": "og-guest", "X-DMS-Username": "bert"}
    )
    client.get(f"/documents/{body['id']}/content", headers={"X-DMS-Roles": "og-guest"})
    types = _published_event_types(published)
    assert "document.viewed" in types and "document.downloaded" in types


def test_role_override_can_disable_viewed_for_specific_role(client, monkeypatch):
    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)

    _create_realm_role("quiet-role")
    client.put(
        "/audit-trace-role-overrides/quiet-role",
        json={"log_viewed": False, "log_downloaded": None},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )
    body = upload(client).json()
    published.clear()

    client.get(f"/documents/{body['id']}", headers={"X-DMS-Roles": "quiet-role"})

    assert "document.viewed" not in _published_event_types(published)


def test_role_override_conflict_logging_wins(client, monkeypatch):
    """Sicherheits-first-Konfliktregel: Basis aus, aber eine der zugewiesenen
    Rollen verlangt explizit Protokollierung -> Event wird trotzdem publiziert."""
    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)

    client.put(
        "/audit-trace-config",
        json={"log_viewed": False, "log_downloaded": False},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )
    _create_realm_role("quiet-role")
    _create_realm_role("loud-role")
    client.put(
        "/audit-trace-role-overrides/quiet-role",
        json={"log_viewed": False, "log_downloaded": None},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )
    client.put(
        "/audit-trace-role-overrides/loud-role",
        json={"log_viewed": True, "log_downloaded": None},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )
    body = upload(client).json()
    published.clear()

    client.get(f"/documents/{body['id']}", headers={"X-DMS-Roles": "quiet-role,loud-role"})

    assert "document.viewed" in _published_event_types(published)


def test_delete_document(client):
    body = upload(client).json()
    document_id = body["id"]

    response = client.request("DELETE", f"/documents/{document_id}?deleted_by=admin")
    assert response.status_code == 200
    assert response.json()["deleted_at"] is not None


def test_create_document_with_derived_from_fields_creates_independent_document(client):
    """Bearbeitungskopie (2.3, P6-S3, z. B. Schwaerzung fuer die Akteneinsicht):
    kein neues Endpunkt noetig - die Herkunftsfelder laufen ueber die normale
    Upload-Pipeline und das Ergebnis ist ein ganz eigenstaendiges Dokument."""
    original = upload(client, title="Original").json()

    copy_response = upload(
        client,
        title="Schwaerzung",
        content=b"geschwaerzter Inhalt",
        derived_from_document_id=original["id"],
        derived_from_version_number=1,
        originating_case_id="case-123",
    )
    assert copy_response.status_code == 201
    copy = copy_response.json()
    assert copy["id"] != original["id"]
    assert copy["derived_from_document_id"] == original["id"]
    assert copy["derived_from_version_number"] == 1
    assert copy["originating_case_id"] == "case-123"

    # Unabhaengige Versionierung/Auditierung - eigener current_version_number,
    # das Original bleibt unveraendert.
    assert copy["current_version_number"] == 1
    original_still_unchanged = client.get(f"/documents/{original['id']}").json()
    assert original_still_unchanged["derived_from_document_id"] is None


def test_create_document_without_derived_fields_has_null_origin(client):
    body = upload(client).json()
    assert body["derived_from_document_id"] is None
    assert body["derived_from_version_number"] is None
    assert body["originating_case_id"] is None


def test_create_document_derived_from_without_version_number_returns_400(client):
    original = upload(client).json()
    response = upload(client, derived_from_document_id=original["id"])
    assert response.status_code == 400


def test_create_document_derived_from_unknown_version_returns_400(client):
    original = upload(client).json()
    response = upload(
        client, derived_from_document_id=original["id"], derived_from_version_number=99
    )
    assert response.status_code == 400


def test_create_document_derived_from_unknown_document_returns_400(client):
    response = upload(
        client, derived_from_document_id="does-not-exist", derived_from_version_number=1
    )
    assert response.status_code == 400


# --- Aufbewahrung/Legal Hold/Zwangslöschung (5.2/5.2a, seit P7-S1) ---------


def test_put_retention_sets_fields(client):
    document_id = upload(client).json()["id"]

    response = client.put(
        f"/documents/{document_id}/retention",
        json={"retention_until": "2030-01-01T00:00:00Z", "full_deletion": True, "reason": "Test"},
        headers=RETENTION_ADMIN_HEADERS,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["retention_until"].startswith("2030-01-01")
    assert body["full_deletion"] is True
    assert body["pending_deletion_reason"] == "Test"


def test_put_retention_without_principal_header_is_401(client):
    document_id = upload(client).json()["id"]
    response = client.put(
        f"/documents/{document_id}/retention",
        json={"retention_until": None, "full_deletion": False},
        headers={"X-DMS-Principal": ""},
    )
    assert response.status_code == 401


def test_put_retention_without_retention_permission_is_403(client):
    document_id = upload(client).json()["id"]
    response = client.put(
        f"/documents/{document_id}/retention",
        json={"retention_until": None, "full_deletion": False},
        headers={"X-DMS-Principal": "some-random-authenticated-caller"},
    )
    assert response.status_code == 403


def test_put_retention_unknown_document_returns_404(client):
    response = client.put(
        "/documents/does-not-exist/retention",
        json={"retention_until": None, "full_deletion": False},
        headers=RETENTION_ADMIN_HEADERS,
    )
    assert response.status_code == 404


def test_put_retention_requires_reason_when_configured(client):
    client.put(
        "/retention-config",
        json={"deletion_reason_required": True, "reminder_lead_days": None},
        headers=RETENTION_ADMIN_HEADERS,
    )
    document_id = upload(client).json()["id"]

    response = client.put(
        f"/documents/{document_id}/retention",
        json={"retention_until": "2030-01-01T00:00:00Z", "full_deletion": True},
        headers=RETENTION_ADMIN_HEADERS,
    )

    assert response.status_code == 422
    # Aufräumen für nachfolgende Tests.
    client.put(
        "/retention-config",
        json={"deletion_reason_required": False, "reminder_lead_days": None},
        headers=RETENTION_ADMIN_HEADERS,
    )


def test_put_retention_reason_not_required_for_regular_soft_delete(client):
    """Löschgrund-Pflicht (5.2a) gilt nur für `full_deletion=True` - eine
    reguläre Aufbewahrungsfrist ohne Zwangslöschung braucht keinen Grund."""
    client.put(
        "/retention-config",
        json={"deletion_reason_required": True, "reminder_lead_days": None},
        headers=RETENTION_ADMIN_HEADERS,
    )
    document_id = upload(client).json()["id"]

    response = client.put(
        f"/documents/{document_id}/retention",
        json={"retention_until": "2030-01-01T00:00:00Z", "full_deletion": False},
        headers=RETENTION_ADMIN_HEADERS,
    )

    assert response.status_code == 200
    client.put(
        "/retention-config",
        json={"deletion_reason_required": False, "reminder_lead_days": None},
        headers=RETENTION_ADMIN_HEADERS,
    )


def test_trash_document_immediate_by_default(client):
    """Löschantrag-Workflow (5.2, seit P7-S1c) - ohne konfigurierte
    Genehmigungspflicht bleibt das Verhalten identisch zum bestehenden
    `DELETE /documents/{id}`: sofortige Ausführung."""
    document_id = upload(client).json()["id"]

    response = client.post(
        f"/documents/{document_id}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "trashed"
    assert result["document"]["deleted_at"] is not None
    assert result["approval_request_id"] is None


def test_trash_document_with_approval_required_defers_execution(client):
    """Echte Integration gegen den lokal laufenden permission-service,
    gleiches Muster wie `test_force_release_with_approval_required_defers_
    execution` (4.3, P6-S4)."""
    httpx.put(
        f"{PERMISSION_SERVICE_URL}/approval-config/document.delete",
        json={"requires_approval": True},
        headers={"X-DMS-Principal": ROLE_ADMIN_PRINCIPAL_ID},
    )
    try:
        document_id = upload(client).json()["id"]

        response = client.post(
            f"/documents/{document_id}/trash",
            json={"deleted_by": "alice"},
            headers={"X-DMS-Principal": "alice"},
        )

        assert response.status_code == 200
        result = response.json()
        assert result["status"] == "pending_approval"
        assert result["approval_request_id"] is not None
        assert result["document"] is None

        # Dokument ist weiterhin nicht gelöscht - die tatsächliche Ausführung
        # folgt asynchron über consumer.py (siehe test_consumer.py).
        assert client.get(f"/documents/{document_id}").json()["deleted_at"] is None
    finally:
        httpx.put(
            f"{PERMISSION_SERVICE_URL}/approval-config/document.delete",
            json={"requires_approval": False},
            headers={"X-DMS-Principal": ROLE_ADMIN_PRINCIPAL_ID},
        )


def test_restore_document_within_period(client):
    document_id = upload(client).json()["id"]
    client.request("DELETE", f"/documents/{document_id}?deleted_by=admin")

    response = client.post(f"/documents/{document_id}/restore")

    assert response.status_code == 200
    assert response.json()["deleted_at"] is None


def test_restore_document_not_deleted_returns_409(client):
    document_id = upload(client).json()["id"]

    response = client.post(f"/documents/{document_id}/restore")

    assert response.status_code == 409


def test_restore_unknown_document_returns_404(client):
    response = client.post("/documents/does-not-exist/restore")
    assert response.status_code == 404


def test_list_deleted_documents_shows_only_trash(client):
    kept = upload(client, folder_id="root").json()
    deleted = upload(client, folder_id="root").json()
    client.request("DELETE", f"/documents/{deleted['id']}?deleted_by=admin")

    response = client.get("/documents/deleted", params={"folder_id": "root"})

    assert response.status_code == 200
    ids = [d["id"] for d in response.json()]
    assert deleted["id"] in ids
    assert kept["id"] not in ids
    # Der reguläre Listing-Endpunkt zeigt weiterhin nur nicht-gelöschte Dokumente.
    regular = client.get("/documents", params={"folder_id": "root"}).json()
    assert deleted["id"] not in [d["id"] for d in regular]


def test_list_deleted_documents_without_scope_requires_folder_id(client):
    response = client.get("/documents/deleted")
    assert response.status_code == 422


def test_trash_document_persists_deleted_by(client):
    """P15-S0-Fund: `deleted_by` wurde bislang entgegengenommen, aber nie
    tatsächlich gespeichert - Voraussetzung für den persönlichen Papierkorb."""
    document_id = upload(client, folder_id="root").json()["id"]
    client.post(
        f"/documents/{document_id}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.get(
        "/documents/deleted", params={"scope": "personal"}, headers={"X-DMS-Principal": "alice"}
    )
    assert response.status_code == 200
    ids = [d["id"] for d in response.json()]
    assert document_id in ids
    assert response.json()[0]["deleted_by"] == "alice"


def test_list_deleted_documents_personal_scope_hides_other_users_items(client):
    own_id = upload(client, folder_id="root").json()["id"]
    other_id = upload(client, folder_id="root").json()["id"]
    client.post(
        f"/documents/{own_id}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    client.post(
        f"/documents/{other_id}/trash",
        json={"deleted_by": "bob"},
        headers={"X-DMS-Principal": "bob"},
    )

    response = client.get(
        "/documents/deleted", params={"scope": "personal"}, headers={"X-DMS-Principal": "alice"}
    )

    ids = [d["id"] for d in response.json()]
    assert own_id in ids
    assert other_id not in ids


def test_list_deleted_documents_personal_scope_without_principal_returns_401(client):
    # The `client` fixture sends a default `X-DMS-Principal` (Post-Roadmap
    # Phase 38 Session 4) - explicitly overridden to empty here.
    response = client.get(
        "/documents/deleted", params={"scope": "personal"}, headers={"X-DMS-Principal": ""}
    )
    assert response.status_code == 401


def test_list_deleted_documents_admin_scope_requires_role(client):
    document_id = upload(client, folder_id="root").json()["id"]
    client.post(
        f"/documents/{document_id}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.get("/documents/deleted", params={"scope": "admin"})
    assert response.status_code == 403

    response = client.get(
        "/documents/deleted",
        params={"scope": "admin"},
        headers=DELETION_ADMIN_HEADERS,
    )
    assert response.status_code == 200
    assert document_id in [d["id"] for d in response.json()]


def test_list_deleted_documents_admin_scope_excludes_classified(client):
    classified_type_id = _create_object_type(is_classified=True)
    regular_id = upload(client, folder_id="root").json()["id"]
    classified_id = upload(client, folder_id="root", object_type_id=str(classified_type_id)).json()[
        "id"
    ]
    client.post(
        f"/documents/{regular_id}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    client.post(
        f"/documents/{classified_id}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.get(
        "/documents/deleted",
        params={"scope": "admin"},
        headers=DELETION_ADMIN_HEADERS,
    )

    ids = [d["id"] for d in response.json()]
    assert regular_id in ids
    assert classified_id not in ids


def test_list_deleted_documents_admin_classified_scope_requires_principal(client):
    response = client.get(
        "/documents/deleted", params={"scope": "admin_classified"}, headers={"X-DMS-Principal": ""}
    )
    assert response.status_code == 401


def test_list_deleted_documents_admin_classified_scope_without_permission_returns_403(client):
    response = client.get(
        "/documents/deleted",
        params={"scope": "admin_classified"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 403


def test_list_deleted_documents_admin_classified_scope_shows_only_classified(client):
    classified_type_id = _create_object_type(is_classified=True)
    regular_id = upload(client, folder_id="root").json()["id"]
    classified_id = upload(client, folder_id="root", object_type_id=str(classified_type_id)).json()[
        "id"
    ]
    client.post(
        f"/documents/{regular_id}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    client.post(
        f"/documents/{classified_id}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.get(
        "/documents/deleted",
        params={"scope": "admin_classified"},
        headers=CLASSIFIED_DELETION_ADMIN_HEADERS,
    )
    ids = [d["id"] for d in response.json()]
    assert classified_id in ids
    assert regular_id not in ids


def test_purge_document_not_in_trash_returns_409(client):
    document_id = upload(client, folder_id="root").json()["id"]
    response = client.post(f"/documents/{document_id}/purge", headers=DELETION_ADMIN_HEADERS)
    assert response.status_code == 409


def test_purge_document_unknown_returns_404(client):
    response = client.post(
        "/documents/does-not-exist/purge",
        headers=DELETION_ADMIN_HEADERS,
    )
    assert response.status_code == 404


def test_purge_document_without_principal_returns_401(client):
    document_id = upload(client, folder_id="root").json()["id"]
    client.post(
        f"/documents/{document_id}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    response = client.post(f"/documents/{document_id}/purge", headers={"X-DMS-Principal": ""})
    assert response.status_code == 401


def test_purge_document_without_admin_role_returns_403(client):
    document_id = upload(client, folder_id="root").json()["id"]
    client.post(
        f"/documents/{document_id}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    response = client.post(f"/documents/{document_id}/purge", headers={"X-DMS-Principal": "alice"})
    assert response.status_code == 403


def test_purge_document_with_admin_role_hard_deletes(client):
    document_id = upload(client, folder_id="root").json()["id"]
    client.post(
        f"/documents/{document_id}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    response = client.post(f"/documents/{document_id}/purge", headers=DELETION_ADMIN_HEADERS)
    assert response.status_code == 204

    still_there = client.get(
        "/documents/deleted",
        params={"scope": "admin"},
        headers=DELETION_ADMIN_HEADERS,
    ).json()
    assert document_id not in [d["id"] for d in still_there]
    register = client.get("/deletion-register", headers=RETENTION_ADMIN_HEADERS).json()
    entry = next(e for e in register if e["document_id"] == document_id)
    assert entry["trigger"] == "manual_purge"
    assert entry["triggered_by"] == DELETION_ADMIN_PRINCIPAL_ID


def test_purge_classified_document_requires_classified_deletion_permission(client):
    classified_type_id = _create_object_type(is_classified=True)
    document_id = upload(client, folder_id="root", object_type_id=str(classified_type_id)).json()[
        "id"
    ]
    client.post(
        f"/documents/{document_id}/trash",
        json={"deleted_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )

    # The REGULAR trash permission does not suffice for a classified
    # document - `admin.deletion_classified` is a distinct capability
    # (ADR 0133) from `admin.deletion` (ADR 0150).
    wrong_role = client.post(f"/documents/{document_id}/purge", headers=DELETION_ADMIN_HEADERS)
    assert wrong_role.status_code == 403

    response = client.post(
        f"/documents/{document_id}/purge",
        headers=CLASSIFIED_DELETION_ADMIN_HEADERS,
    )
    assert response.status_code == 204


# --- Classification level (post-roadmap phase 31 session 3, ADR 0114) ----


def test_upload_seeds_classification_level_from_object_type(client):
    classified_type_id = _create_object_type(is_classified=True)
    response = upload(client, object_type_id=str(classified_type_id))
    assert response.status_code == 201
    assert response.json()["classification_level"] == "VS-NfD"


def test_upload_without_classified_type_has_no_classification_level(client):
    response = upload(client)
    assert response.json()["classification_level"] is None


def test_set_classification_level_without_principal_returns_401(client):
    document_id = upload(client).json()["id"]
    response = client.put(
        f"/documents/{document_id}/classification-level",
        json={"classification_level": "VS-NfD", "changed_by": "alice"},
        headers={"X-DMS-Principal": ""},
    )
    assert response.status_code == 401


def test_set_classification_level_without_capability_returns_403(client):
    document_id = upload(client).json()["id"]
    response = client.put(
        f"/documents/{document_id}/classification-level",
        json={"classification_level": "VS-NfD", "changed_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 403


def test_set_classification_level_with_capability_succeeds(client):
    document_id = upload(client).json()["id"]
    response = client.put(
        f"/documents/{document_id}/classification-level",
        json={"classification_level": "VS-NfD", "changed_by": "alice"},
        headers=CLASSIFICATION_ADMIN_HEADERS,
    )
    assert response.status_code == 200
    assert response.json()["classification_level"] == "VS-NfD"


def test_set_classification_level_can_raise(client):
    document_id = upload(client).json()["id"]
    client.put(
        f"/documents/{document_id}/classification-level",
        json={"classification_level": "VS-NfD", "changed_by": "alice"},
        headers=CLASSIFICATION_ADMIN_HEADERS,
    )

    response = client.put(
        f"/documents/{document_id}/classification-level",
        json={"classification_level": "GEHEIM", "changed_by": "alice"},
        headers=CLASSIFICATION_ADMIN_HEADERS,
    )
    assert response.status_code == 200
    assert response.json()["classification_level"] == "GEHEIM"


def test_set_classification_level_rejects_downgrade(client):
    document_id = upload(client).json()["id"]
    client.put(
        f"/documents/{document_id}/classification-level",
        json={"classification_level": "GEHEIM", "changed_by": "alice"},
        headers=CLASSIFICATION_ADMIN_HEADERS,
    )

    response = client.put(
        f"/documents/{document_id}/classification-level",
        json={"classification_level": "VS-NfD", "changed_by": "alice"},
        headers=CLASSIFICATION_ADMIN_HEADERS,
    )
    assert response.status_code == 409


def test_set_classification_level_unknown_document_returns_404(client):
    response = client.put(
        "/documents/does-not-exist/classification-level",
        json={"classification_level": "VS-NfD", "changed_by": "alice"},
        headers=CLASSIFICATION_ADMIN_HEADERS,
    )
    assert response.status_code == 404


# --- Declassification (14.2, P70-S2, ADR 0204) -------------------------------


def test_declassify_without_principal_returns_401(client):
    document_id = upload(client).json()["id"]
    response = client.post(
        f"/documents/{document_id}/classification-level/declassify",
        json={"changed_by": "alice", "reason": "Testfall"},
        headers={"X-DMS-Principal": ""},
    )
    assert response.status_code == 401


def test_declassify_without_capability_returns_403(client):
    document_id = upload(client).json()["id"]
    response = client.post(
        f"/documents/{document_id}/classification-level/declassify",
        json={"changed_by": "alice", "reason": "Testfall"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 403


def test_declassify_unknown_document_returns_404(client):
    response = client.post(
        "/documents/does-not-exist/classification-level/declassify",
        json={"changed_by": "alice", "reason": "Testfall"},
        headers=DECLASSIFICATION_ADMIN_HEADERS,
    )
    assert response.status_code == 404


def test_declassify_already_unclassified_returns_409(client):
    document_id = upload(client).json()["id"]
    response = client.post(
        f"/documents/{document_id}/classification-level/declassify",
        json={"changed_by": "alice", "reason": "Testfall"},
        headers=DECLASSIFICATION_ADMIN_HEADERS,
    )
    assert response.status_code == 409


def test_declassify_always_defers_and_never_executes_synchronously(client):
    """P70-S2/ADR 0204: unlike `trash_document`'s OPTIONAL four-eyes toggle,
    declassification has NO synchronous execution path at all - this is
    unconditionally true regardless of any `approval-config` setting
    (mirrors `auth.superuser.activate`'s mandatory shape). Actual execution
    follows asynchronously via `consumer.py` (see `test_consumer.py`)."""
    document_id = upload(client).json()["id"]
    client.put(
        f"/documents/{document_id}/classification-level",
        json={"classification_level": "GEHEIM", "changed_by": "alice"},
        headers=CLASSIFICATION_ADMIN_HEADERS,
    )

    response = client.post(
        f"/documents/{document_id}/classification-level/declassify",
        json={"changed_by": "alice", "reason": "Fehleingabe korrigiert"},
        headers=DECLASSIFICATION_ADMIN_HEADERS,
    )

    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "pending_approval"
    assert result["approval_request_id"] is not None

    # Klassifizierung ist unverändert - die tatsächliche Herabstufung folgt
    # ausschließlich über consumer.py, nie über diesen Endpunkt selbst.
    assert client.get(f"/documents/{document_id}").json()["classification_level"] == "GEHEIM"


def test_declassify_approval_gate_accepts_a_second_distinct_holder_of_the_same_capability(client):
    """Real integration against the running `permission-service` (no
    mocking) - proves the capability-reuse fix actually works: `admin.
    declassification` is the SAME capability required from both the
    initiator and the approver (`ApprovalActionConfig.required_permission`,
    ADR 0204), not two distinct capabilities as an earlier draft of this
    session's own design mistakenly assumed (caught by this exact test
    initially failing with a 403 on the approval call). Does not wait for/
    poll the asynchronous consumer execution - that path is covered by
    `test_consumer.py`, same established split this codebase already uses
    for `document.delete`/`document.force_unlock`."""
    document_id = upload(client).json()["id"]
    client.put(
        f"/documents/{document_id}/classification-level",
        json={"classification_level": "GEHEIM", "changed_by": "alice"},
        headers=CLASSIFICATION_ADMIN_HEADERS,
    )
    request_id = client.post(
        f"/documents/{document_id}/classification-level/declassify",
        json={"changed_by": DECLASSIFICATION_ADMIN_PRINCIPAL_ID, "reason": "Testfall"},
        headers=DECLASSIFICATION_ADMIN_HEADERS,
    ).json()["approval_request_id"]

    approve_response = httpx.post(
        f"{PERMISSION_SERVICE_URL}/approval-requests/{request_id}/approve",
        json={"approved_by": DECLASSIFICATION_ADMIN_2_PRINCIPAL_ID},
        headers={"X-DMS-Principal": DECLASSIFICATION_ADMIN_2_PRINCIPAL_ID},
    )

    assert approve_response.status_code == 200
    assert approve_response.json()["status"] == "approved"


def test_checkin_snapshots_classification_level_on_new_version(client):
    document_id = upload(client).json()["id"]
    client.put(
        f"/documents/{document_id}/classification-level",
        json={"classification_level": "VS-VERTRAULICH", "changed_by": "alice"},
        headers=CLASSIFICATION_ADMIN_HEADERS,
    )

    response = client.post(
        f"/documents/{document_id}/versions",
        data={"expected_base_version_number": "1", "created_by": "alice"},
        files={"file": ("vertrag-v2.pdf", b"Neuer Inhalt", "application/pdf")},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201
    assert response.json()["version"]["classification_level"] == "VS-VERTRAULICH"


def test_cascade_trash_and_restore_roundtrip(client):
    """Interner Kaskaden-Weg für folder-service (5.2, seit P7-S1b) - siehe
    docs/services/folder-service.md."""
    document_id = upload(client, folder_id="root").json()["id"]

    trash_response = client.post(
        "/documents/cascade-trash",
        json={
            "folder_ids": ["root"],
            "via_folder_id": "root",
            "deleted_by": "system:folder-cascade",
        },
        headers={"X-DMS-Principal": "system:folder-cascade"},
    )
    assert trash_response.status_code == 200
    assert trash_response.json()["document_ids"] == [document_id]
    assert client.get(f"/documents/{document_id}").json()["deleted_at"] is not None

    restore_response = client.post(
        "/documents/cascade-restore",
        json={"via_folder_id": "root", "restored_by": "system:folder-cascade"},
        headers={"X-DMS-Principal": "system:folder-cascade"},
    )
    assert restore_response.status_code == 200
    assert restore_response.json()["document_ids"] == [document_id]
    assert client.get(f"/documents/{document_id}").json()["deleted_at"] is None


def test_count_active_excludes_deleted(client):
    upload(client, folder_id="root")
    deleted_id = upload(client, folder_id="root").json()["id"]
    client.request("DELETE", f"/documents/{deleted_id}?deleted_by=admin")

    response = client.post("/documents/count-active", json={"folder_ids": ["root"]})

    assert response.status_code == 200
    assert response.json()["count"] == 1


def test_count_active_total_counts_across_all_folders(client):
    """Installationsweite Dokumentenzahl (9.1, seit P9-S1) - `license-service`s
    Nutzungspruefung."""
    upload(client, folder_id="root")
    deleted_id = upload(client, folder_id="root").json()["id"]
    client.request("DELETE", f"/documents/{deleted_id}?deleted_by=admin")

    response = client.get("/documents/count-active-total")

    assert response.status_code == 200
    assert response.json()["count"] == 1


def test_create_legal_hold_without_permission_is_403(client):
    document_id = upload(client).json()["id"]
    response = client.post(
        "/legal-holds",
        json={"document_id": document_id, "set_by": "alice", "reason": "Rechtsstreit"},
        headers={"X-DMS-Principal": "no-legal-hold-permission-user"},
    )
    assert response.status_code == 403


def test_legal_hold_lifecycle(client):
    document_id = upload(client).json()["id"]

    create_response = client.post(
        "/legal-holds",
        json={"document_id": document_id, "set_by": "alice", "reason": "Rechtsstreit"},
        headers=LEGAL_HOLD_ADMIN_HEADERS,
    )
    assert create_response.status_code == 201
    hold = create_response.json()
    assert hold["released_at"] is None

    list_response = client.get(
        "/legal-holds", params={"document_id": document_id, "active_only": True}
    )
    assert len(list_response.json()) == 1

    release_response = client.post(
        f"/legal-holds/{hold['id']}/release",
        json={"released_by": "bob"},
        headers=LEGAL_HOLD_ADMIN_HEADERS,
    )
    assert release_response.status_code == 200
    # The actor is the principal, the body's "bob" is ignored (P85-S2, ADR 0240).
    assert release_response.json()["released_by"] == LEGAL_HOLD_ADMIN_HEADERS["X-DMS-Principal"]
    assert hold["set_by"] == LEGAL_HOLD_ADMIN_HEADERS["X-DMS-Principal"]

    list_after_release = client.get(
        "/legal-holds", params={"document_id": document_id, "active_only": True}
    )
    assert list_after_release.json() == []


def test_release_legal_hold_twice_returns_409(client):
    document_id = upload(client).json()["id"]
    hold = client.post(
        "/legal-holds",
        json={"document_id": document_id, "set_by": "alice", "reason": None},
        headers=LEGAL_HOLD_ADMIN_HEADERS,
    ).json()
    client.post(
        f"/legal-holds/{hold['id']}/release",
        json={"released_by": "alice"},
        headers=LEGAL_HOLD_ADMIN_HEADERS,
    )

    response = client.post(
        f"/legal-holds/{hold['id']}/release",
        json={"released_by": "alice"},
        headers=LEGAL_HOLD_ADMIN_HEADERS,
    )

    assert response.status_code == 409


def test_create_legal_hold_unknown_document_returns_404(client):
    response = client.post(
        "/legal-holds",
        json={"document_id": "does-not-exist", "set_by": "alice", "reason": None},
        headers=LEGAL_HOLD_ADMIN_HEADERS,
    )
    assert response.status_code == 404


# --- Records quarantine (post-roadmap phase 31 session 5, ADR 0116) -------


def test_create_records_quarantine_without_permission_is_403(client):
    document_id = upload(client).json()["id"]
    response = client.post(
        "/records-quarantine",
        json={"document_id": document_id, "set_by": "alice", "reason": "Prüfung"},
        headers={"X-DMS-Principal": "no-records-quarantine-permission-user"},
    )
    assert response.status_code == 403


def test_records_quarantine_lifecycle(client):
    document_id = upload(client).json()["id"]

    create_response = client.post(
        "/records-quarantine",
        json={"document_id": document_id, "set_by": "alice", "reason": "Prüfung Aussonderung"},
        headers=RECORDS_QUARANTINE_ADMIN_HEADERS,
    )
    assert create_response.status_code == 201
    quarantine = create_response.json()
    assert quarantine["released_at"] is None
    assert quarantine["auto_delete_at"] is None

    list_response = client.get(
        "/records-quarantine",
        params={"document_id": document_id, "active_only": True},
        headers=RECORDS_QUARANTINE_ADMIN_HEADERS,
    )
    assert len(list_response.json()) == 1

    release_response = client.post(
        f"/records-quarantine/{quarantine['id']}/release",
        json={"released_by": "bob"},
        headers=RECORDS_QUARANTINE_ADMIN_HEADERS,
    )
    assert release_response.status_code == 200
    # The actor is the principal, the body's "bob" is ignored (P85-S2, ADR 0240).
    assert (
        release_response.json()["released_by"]
        == RECORDS_QUARANTINE_ADMIN_HEADERS["X-DMS-Principal"]
    )

    list_after_release = client.get(
        "/records-quarantine",
        params={"document_id": document_id, "active_only": True},
        headers=RECORDS_QUARANTINE_ADMIN_HEADERS,
    )
    assert list_after_release.json() == []


def test_list_records_quarantine_without_permission_is_403(client):
    response = client.get("/records-quarantine", headers={"X-DMS-Principal": "unpriv"})
    assert response.status_code == 403


def test_create_records_quarantine_twice_returns_409(client):
    document_id = upload(client).json()["id"]
    client.post(
        "/records-quarantine",
        json={"document_id": document_id, "set_by": "alice", "reason": None},
        headers=RECORDS_QUARANTINE_ADMIN_HEADERS,
    )

    response = client.post(
        "/records-quarantine",
        json={"document_id": document_id, "set_by": "bob", "reason": None},
        headers=RECORDS_QUARANTINE_ADMIN_HEADERS,
    )

    assert response.status_code == 409


def test_release_records_quarantine_twice_returns_409(client):
    document_id = upload(client).json()["id"]
    quarantine = client.post(
        "/records-quarantine",
        json={"document_id": document_id, "set_by": "alice", "reason": None},
        headers=RECORDS_QUARANTINE_ADMIN_HEADERS,
    ).json()
    client.post(
        f"/records-quarantine/{quarantine['id']}/release",
        json={"released_by": "alice"},
        headers=RECORDS_QUARANTINE_ADMIN_HEADERS,
    )

    response = client.post(
        f"/records-quarantine/{quarantine['id']}/release",
        json={"released_by": "alice"},
        headers=RECORDS_QUARANTINE_ADMIN_HEADERS,
    )

    assert response.status_code == 409


def test_create_records_quarantine_unknown_document_returns_404(client):
    response = client.post(
        "/records-quarantine",
        json={"document_id": "does-not-exist", "set_by": "alice", "reason": None},
        headers=RECORDS_QUARANTINE_ADMIN_HEADERS,
    )
    assert response.status_code == 404


def test_quarantined_document_is_hidden_from_folder_listing(client):
    document_id = upload(client, folder_id="root").json()["id"]
    assert document_id in [d["id"] for d in client.get("/documents?folder_id=root").json()]

    client.post(
        "/records-quarantine",
        json={"document_id": document_id, "set_by": "alice", "reason": None},
        headers=RECORDS_QUARANTINE_ADMIN_HEADERS,
    )

    response = client.get("/documents?folder_id=root")
    assert document_id not in [d["id"] for d in response.json()]


def test_has_active_quarantine_reflects_quarantine_state(client):
    document_id = upload(client).json()["id"]
    assert client.get(f"/documents/{document_id}/has-active-quarantine").json() == {
        "has_active_quarantine": False
    }

    quarantine = client.post(
        "/records-quarantine",
        json={"document_id": document_id, "set_by": "alice", "reason": None},
        headers=RECORDS_QUARANTINE_ADMIN_HEADERS,
    ).json()
    assert client.get(f"/documents/{document_id}/has-active-quarantine").json() == {
        "has_active_quarantine": True
    }

    client.post(
        f"/records-quarantine/{quarantine['id']}/release",
        json={"released_by": "alice"},
        headers=RECORDS_QUARANTINE_ADMIN_HEADERS,
    )
    assert client.get(f"/documents/{document_id}/has-active-quarantine").json() == {
        "has_active_quarantine": False
    }


def test_deletion_register_empty_by_default(client):
    response = client.get("/deletion-register", headers=RETENTION_ADMIN_HEADERS)
    assert response.status_code == 200


def test_reconcile_restore_deletion_requires_admin_role(client):
    document_id = upload(client).json()["id"]
    response = client.post(
        f"/documents/{document_id}/reconcile-restore-deletion",
        json={"original_entry_id": "led-1", "reason": None},
    )
    assert response.status_code == 403
    # Unveraendert - der 403 darf keine Nebenwirkung haben.
    assert client.get(f"/documents/{document_id}").status_code == 200


def test_reconcile_restore_deletion_performs_real_forced_deletion(client):
    """10.4/P11-S4: derselbe Mechanismus wie die ursprüngliche Zwangslöschung
    (execute_forced_deletion) - Dokument ist danach wirklich weg, mit einem
    echten DeletionRegisterEntry als Nachweis."""
    document_id = upload(client).json()["id"]

    response = client.post(
        f"/documents/{document_id}/reconcile-restore-deletion",
        json={"original_entry_id": "led-42", "reason": "Restore-Abgleich"},
        headers={"X-DMS-Roles": "dms-admin"},
    )
    assert response.status_code == 204
    assert client.get(f"/documents/{document_id}").status_code == 404

    register = client.get(
        "/deletion-register", params={"document_id": document_id}, headers=RETENTION_ADMIN_HEADERS
    ).json()
    assert len(register) == 1
    assert register[0]["trigger"] == "forced_deletion"
    assert register[0]["triggered_by"] == "system:restore-reconciliation"


def test_archival_service_notes_the_tr_esor_deletion_on_the_register_entry(client):
    """P104-S2 (ADR 0279): archival-service writes the middleware's answer to
    deleting the preserved copy onto the document's register entry; only
    with the disposal-callback permission."""
    document_id = upload(client).json()["id"]
    client.post(
        f"/documents/{document_id}/reconcile-restore-deletion",
        json={"original_entry_id": "led-7", "reason": "Test"},
        headers={"X-DMS-Roles": "dms-admin"},
    )
    path = f"/deletion-register/{document_id}/preservation-note"
    note = {"note": "TR-ESOR-Archivobjekt A-1 gelöscht (…#ok)"}
    assert client.put(path, json=note, headers={"X-DMS-Principal": "someone"}).status_code == 403
    saved = client.put(path, json=note, headers=ARCHIVAL_SERVICE_HEADERS)
    assert saved.status_code == 200, saved.text
    register = client.get(
        "/deletion-register", params={"document_id": document_id}, headers=RETENTION_ADMIN_HEADERS
    ).json()
    assert register[0]["preservation_note"] == note["note"]
    missing = client.put(
        "/deletion-register/never-deleted/preservation-note",
        json=note,
        headers=ARCHIVAL_SERVICE_HEADERS,
    )
    assert missing.status_code == 404


def test_reconcile_restore_deletion_unknown_document_returns_404(client):
    response = client.post(
        "/documents/does-not-exist/reconcile-restore-deletion",
        json={"original_entry_id": "led-1", "reason": None},
        headers={"X-DMS-Roles": "dms-admin"},
    )
    assert response.status_code == 404
    assert client.get("/deletion-register", headers=RETENTION_ADMIN_HEADERS).json() == []


def test_retention_config_get_and_put(client):
    get_response = client.get("/retention-config")
    assert get_response.status_code == 200
    assert get_response.json()["deletion_reason_required"] is False
    assert get_response.json()["deletion_reason_catalog"] == []

    put_response = client.put(
        "/retention-config",
        json={
            "deletion_reason_required": True,
            "reminder_lead_days": 5,
            "deletion_reason_catalog": ["Aufbewahrungsfrist abgelaufen"],
        },
        headers=RETENTION_ADMIN_HEADERS,
    )
    assert put_response.status_code == 200
    assert put_response.json()["reminder_lead_days"] == 5
    assert put_response.json()["deletion_reason_catalog"] == ["Aufbewahrungsfrist abgelaufen"]
    # Aufräumen.
    client.put(
        "/retention-config",
        json={"deletion_reason_required": False, "reminder_lead_days": None},
        headers=RETENTION_ADMIN_HEADERS,
    )


def test_trash_config_get_and_put(client):
    get_response = client.get("/trash-config")
    assert get_response.status_code == 200
    assert get_response.json()["restore_period_days"] == 30

    put_response = client.put(
        "/trash-config", json={"restore_period_days": 10}, headers=RETENTION_ADMIN_HEADERS
    )
    assert put_response.status_code == 200
    assert put_response.json()["restore_period_days"] == 10
    # Aufräumen.
    client.put("/trash-config", json={"restore_period_days": 30}, headers=RETENTION_ADMIN_HEADERS)


def test_archive_request_and_status_roundtrip(client):
    body = upload(client).json()
    document_id = body["id"]

    status_response = client.get(f"/documents/{document_id}/archive-status")
    assert status_response.status_code == 200
    assert status_response.json()["archive_after"] is None

    request_response = client.post(f"/documents/{document_id}/archive-request")
    assert request_response.status_code == 200
    assert request_response.json()["archive_after"] is not None

    status_after = client.get(f"/documents/{document_id}/archive-status")
    assert status_after.json()["archive_after"] is not None
    assert status_after.json()["archived_at"] is None


def test_documents_due_for_archival_lists_fällige_documents(client):
    body = upload(client).json()
    document_id = body["id"]
    client.post(f"/documents/{document_id}/archive-request")

    response = client.get("/documents/due-for-archival")

    assert response.status_code == 200
    assert document_id in [d["id"] for d in response.json()]


def test_mark_archived_dehydrated_rehydrated_lifecycle(client):
    body = upload(client).json()
    document_id = body["id"]

    archived = client.put(
        f"/documents/{document_id}/archived",
        json={"archive_format": "pdf_a"},
        headers=ARCHIVAL_SERVICE_HEADERS,
    )
    assert archived.status_code == 200
    assert archived.json()["archive_format"] == "pdf_a"
    assert archived.json()["archived_at"] is not None

    dehydrated = client.put(
        f"/documents/{document_id}/dehydrated", headers=ARCHIVAL_SERVICE_HEADERS
    )
    assert dehydrated.status_code == 200
    assert dehydrated.json()["dehydrated_at"] is not None

    rehydrated = client.put(
        f"/documents/{document_id}/rehydrated", headers=ARCHIVAL_SERVICE_HEADERS
    )
    assert rehydrated.status_code == 200
    assert rehydrated.json()["dehydrated_at"] is None


# --- Öffentlicher Freigabelink (4.2a, P14-S10) ------------------------------


def _future(days: float) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


def test_share_link_config_get_and_put_roundtrip(client):
    get_response = client.get("/share-link-config")
    assert get_response.status_code == 200
    assert get_response.json() == {
        "enabled": True,
        "max_validity_days": 30,
        "updated_at": get_response.json()["updated_at"],
    }

    put_response = client.put(
        "/share-link-config",
        json={"enabled": True, "max_validity_days": 7},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )
    assert put_response.status_code == 200
    assert put_response.json()["max_validity_days"] == 7
    # Aufräumen.
    client.put(
        "/share-link-config",
        json={"enabled": True, "max_validity_days": 30},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )


def test_create_share_link_requires_principal_header(client):
    document_id = upload(client).json()["id"]

    response = client.post(
        f"/documents/{document_id}/share-links",
        json={"expires_at": _future(1)},
        headers={"X-DMS-Principal": ""},
    )
    assert response.status_code == 401


def test_create_share_link_returns_404_for_unknown_document(client):
    response = client.post(
        "/documents/does-not-exist/share-links",
        json={"expires_at": _future(1)},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 404


def test_create_share_link_rejects_expiry_in_the_past(client):
    document_id = upload(client).json()["id"]

    response = client.post(
        f"/documents/{document_id}/share-links",
        json={"expires_at": _future(-1)},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 400


def test_create_share_link_rejects_expiry_beyond_max_validity(client):
    document_id = upload(client).json()["id"]

    response = client.post(
        f"/documents/{document_id}/share-links",
        json={"expires_at": _future(365)},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 400


def test_create_share_link_requires_read_permission(client):
    document_id = upload(client).json()["id"]

    response = client.post(
        f"/documents/{document_id}/share-links",
        json={"expires_at": _future(1)},
        headers={"X-DMS-Principal": f"principal-{uuid.uuid4().hex[:8]}"},
    )
    assert response.status_code == 403


def test_create_share_link_returns_404_when_feature_disabled(client):
    document_id = upload(client).json()["id"]
    client.put(
        "/share-link-config",
        json={"enabled": False, "max_validity_days": 30},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )
    try:
        response = client.post(
            f"/documents/{document_id}/share-links",
            json={"expires_at": _future(1)},
            headers={"X-DMS-Principal": "alice"},
        )
        assert response.status_code == 404
    finally:
        client.put(
            "/share-link-config",
            json={"enabled": True, "max_validity_days": 30},
            headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
        )


def test_create_share_link_succeeds_and_publishes_event(client, monkeypatch):
    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)

    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_document_read(principal)
    document_id = upload(client).json()["id"]

    response = client.post(
        f"/documents/{document_id}/share-links",
        json={"expires_at": _future(1)},
        headers={"X-DMS-Principal": principal},
    )
    assert response.status_code == 201
    body = response.json()
    assert len(body["token"]) >= 32
    assert body["document_id"] == document_id
    assert body["created_by"] == principal
    assert body["revoked_at"] is None

    created_events = [e for e in published if e.event_type == "document.share_link.created"]
    assert len(created_events) == 1


def test_list_share_links_requires_read_permission(client):
    document_id = upload(client).json()["id"]

    response = client.get(
        f"/documents/{document_id}/share-links",
        headers={"X-DMS-Principal": f"principal-{uuid.uuid4().hex[:8]}"},
    )
    assert response.status_code == 403


def test_list_share_links_returns_all_links_for_the_document(client):
    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_document_read(principal)
    document_id = upload(client).json()["id"]

    client.post(
        f"/documents/{document_id}/share-links",
        json={"expires_at": _future(1)},
        headers={"X-DMS-Principal": principal},
    )
    client.post(
        f"/documents/{document_id}/share-links",
        json={"expires_at": _future(2)},
        headers={"X-DMS-Principal": principal},
    )

    response = client.get(
        f"/documents/{document_id}/share-links", headers={"X-DMS-Principal": principal}
    )
    assert response.status_code == 200
    assert len(response.json()) == 2


def test_revoke_share_link_requires_creator_or_admin_role(client):
    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_document_read(principal)
    document_id = upload(client).json()["id"]
    token = client.post(
        f"/documents/{document_id}/share-links",
        json={"expires_at": _future(1)},
        headers={"X-DMS-Principal": principal},
    ).json()["token"]

    forbidden = client.delete(f"/share-links/{token}", headers={"X-DMS-Principal": "someone-else"})
    assert forbidden.status_code == 403

    admin = client.delete(
        f"/share-links/{token}",
        headers={"X-DMS-Principal": "an-admin", "X-DMS-Roles": "dms-admin"},
    )
    assert admin.status_code == 204


def test_revoke_share_link_by_creator_succeeds(client):
    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_document_read(principal)
    document_id = upload(client).json()["id"]
    token = client.post(
        f"/documents/{document_id}/share-links",
        json={"expires_at": _future(1)},
        headers={"X-DMS-Principal": principal},
    ).json()["token"]

    response = client.delete(f"/share-links/{token}", headers={"X-DMS-Principal": principal})
    assert response.status_code == 204


def test_revoke_share_link_unknown_token_returns_404(client):
    response = client.delete("/share-links/does-not-exist", headers={"X-DMS-Principal": "alice"})
    assert response.status_code == 404


def test_public_share_link_returns_minimal_metadata_without_authentication(client):
    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_document_read(principal)
    document_id = upload(client, title="Öffentliches Dokument", content=b"geheimer Inhalt").json()[
        "id"
    ]
    token = client.post(
        f"/documents/{document_id}/share-links",
        json={"expires_at": _future(1)},
        headers={"X-DMS-Principal": principal},
    ).json()["token"]

    response = client.get("/public/share-links", params={"token": token})
    assert response.status_code == 200
    body = response.json()
    assert body == {
        "title": "Öffentliches Dokument",
        "content_type": "text/plain",
        "size_bytes": len(b"geheimer Inhalt"),
        "expires_at": body["expires_at"],
    }
    assert "attributes" not in body
    assert "created_by" not in body


def test_public_share_link_content_downloads_original_bytes(client):
    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_document_read(principal)
    document_id = upload(client, content=b"Freigegebener Inhalt").json()["id"]
    token = client.post(
        f"/documents/{document_id}/share-links",
        json={"expires_at": _future(1)},
        headers={"X-DMS-Principal": principal},
    ).json()["token"]

    response = client.get("/public/share-links/content", params={"token": token})
    assert response.status_code == 200
    assert response.content == b"Freigegebener Inhalt"


def test_public_share_link_unknown_token_returns_404(client):
    response = client.get("/public/share-links", params={"token": "does-not-exist"})
    assert response.status_code == 404


def test_public_share_link_revoked_returns_410(client):
    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_document_read(principal)
    document_id = upload(client).json()["id"]
    token = client.post(
        f"/documents/{document_id}/share-links",
        json={"expires_at": _future(1)},
        headers={"X-DMS-Principal": principal},
    ).json()["token"]
    client.delete(f"/share-links/{token}", headers={"X-DMS-Principal": principal})

    response = client.get("/public/share-links", params={"token": token})
    assert response.status_code == 410


def test_public_share_link_returns_404_when_feature_disabled(client):
    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_document_read(principal)
    document_id = upload(client).json()["id"]
    token = client.post(
        f"/documents/{document_id}/share-links",
        json={"expires_at": _future(1)},
        headers={"X-DMS-Principal": principal},
    ).json()["token"]

    client.put(
        "/share-link-config",
        json={"enabled": False, "max_validity_days": 30},
        headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
    )
    try:
        response = client.get("/public/share-links", params={"token": token})
        assert response.status_code == 404
    finally:
        client.put(
            "/share-link-config",
            json={"enabled": True, "max_validity_days": 30},
            headers=DOCUMENT_CONFIG_ADMIN_HEADERS,
        )


def test_create_webdav_edit_token_requires_principal_header(client):
    document_id = upload(client).json()["id"]

    response = client.post(
        f"/documents/{document_id}/webdav-edit-tokens", headers={"X-DMS-Principal": ""}
    )
    assert response.status_code == 401


def test_create_webdav_edit_token_returns_404_for_unknown_document(client):
    response = client.post(
        "/documents/does-not-exist/webdav-edit-tokens", headers={"X-DMS-Principal": "alice"}
    )
    assert response.status_code == 404


def test_create_webdav_edit_token_requires_write_permission(client):
    document_id = upload(client).json()["id"]

    response = client.post(
        f"/documents/{document_id}/webdav-edit-tokens",
        headers={"X-DMS-Principal": f"principal-{uuid.uuid4().hex[:8]}"},
    )
    assert response.status_code == 403


def test_create_webdav_edit_token_succeeds_and_publishes_event(client, monkeypatch):
    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)

    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_document_write(principal)
    document_id = upload(client).json()["id"]

    response = client.post(
        f"/documents/{document_id}/webdav-edit-tokens", headers={"X-DMS-Principal": principal}
    )
    assert response.status_code == 201
    body = response.json()
    assert len(body["token"]) >= 32
    # `principal_id` wird bewusst NICHT an den Client zurückgegeben.
    assert "principal_id" not in body

    created_events = [e for e in published if e.event_type == "document.webdav_edit_token.created"]
    assert len(created_events) == 1


def test_list_webdav_edit_tokens_requires_write_permission(client):
    document_id = upload(client).json()["id"]

    response = client.get(
        f"/documents/{document_id}/webdav-edit-tokens",
        headers={"X-DMS-Principal": f"principal-{uuid.uuid4().hex[:8]}"},
    )
    assert response.status_code == 403


def test_list_webdav_edit_tokens_returns_all_tokens_for_the_document(client):
    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_document_write(principal)
    document_id = upload(client).json()["id"]

    client.post(
        f"/documents/{document_id}/webdav-edit-tokens", headers={"X-DMS-Principal": principal}
    )
    client.post(
        f"/documents/{document_id}/webdav-edit-tokens", headers={"X-DMS-Principal": principal}
    )

    response = client.get(
        f"/documents/{document_id}/webdav-edit-tokens", headers={"X-DMS-Principal": principal}
    )
    assert response.status_code == 200
    assert len(response.json()) == 2
    # Der Listen-Endpunkt setzt echte Schreibrechte voraus - hier DARF
    # `principal_id` sichtbar sein (anders als beim Ausstellungs-Endpunkt).
    assert all(item["principal_id"] == principal for item in response.json())


def test_revoke_webdav_edit_token_requires_creator_or_admin_role(client):
    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_document_write(principal)
    document_id = upload(client).json()["id"]
    token = client.post(
        f"/documents/{document_id}/webdav-edit-tokens", headers={"X-DMS-Principal": principal}
    ).json()["token"]

    forbidden = client.delete(
        f"/webdav-edit-tokens/{token}", headers={"X-DMS-Principal": "someone-else"}
    )
    assert forbidden.status_code == 403

    admin = client.delete(
        f"/webdav-edit-tokens/{token}",
        headers={"X-DMS-Principal": "an-admin", "X-DMS-Roles": "dms-admin"},
    )
    assert admin.status_code == 204


def test_revoke_webdav_edit_token_unknown_token_returns_404(client):
    response = client.delete(
        "/webdav-edit-tokens/does-not-exist", headers={"X-DMS-Principal": "alice"}
    )
    assert response.status_code == 404


def test_resolve_webdav_edit_token_returns_document_and_principal(client):
    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_document_write(principal)
    document_id = upload(client).json()["id"]
    token = client.post(
        f"/documents/{document_id}/webdav-edit-tokens", headers={"X-DMS-Principal": principal}
    ).json()["token"]

    response = client.get(f"/internal/webdav-edit-tokens/{token}")
    assert response.status_code == 200
    assert response.json() == {"document_id": document_id, "principal_id": principal}


def test_resolve_webdav_edit_token_unknown_token_returns_404(client):
    response = client.get("/internal/webdav-edit-tokens/does-not-exist")
    assert response.status_code == 404


def test_resolve_webdav_edit_token_revoked_returns_410(client):
    principal = f"principal-{uuid.uuid4().hex[:8]}"
    _grant_document_write(principal)
    document_id = upload(client).json()["id"]
    token = client.post(
        f"/documents/{document_id}/webdav-edit-tokens", headers={"X-DMS-Principal": principal}
    ).json()["token"]
    client.delete(f"/webdav-edit-tokens/{token}", headers={"X-DMS-Principal": principal})

    response = client.get(f"/internal/webdav-edit-tokens/{token}")
    assert response.status_code == 410


def test_archive_endpoints_return_404_for_unknown_document(client):
    assert client.post("/documents/does-not-exist/archive-request").status_code == 404
    assert client.get("/documents/does-not-exist/archive-status").status_code == 404
    assert (
        client.put(
            "/documents/does-not-exist/archived",
            json={"archive_format": "pdf_a"},
            headers=ARCHIVAL_SERVICE_HEADERS,
        ).status_code
        == 404
    )
    assert (
        client.put(
            "/documents/does-not-exist/dehydrated", headers=ARCHIVAL_SERVICE_HEADERS
        ).status_code
        == 404
    )
    assert (
        client.put(
            "/documents/does-not-exist/rehydrated", headers=ARCHIVAL_SERVICE_HEADERS
        ).status_code
        == 404
    )


def test_mark_archived_without_principal_header_is_401(client):
    document_id = upload(client).json()["id"]
    response = client.put(
        f"/documents/{document_id}/archived",
        json={"archive_format": "pdf_a"},
        headers={"X-DMS-Principal": ""},
    )
    assert response.status_code == 401


def test_mark_archived_without_disposal_callback_permission_is_403(client):
    document_id = upload(client).json()["id"]
    response = client.put(
        f"/documents/{document_id}/archived",
        json={"archive_format": "pdf_a"},
        headers={"X-DMS-Principal": "some-random-authenticated-caller"},
    )
    assert response.status_code == 403


def test_mark_dehydrated_and_rehydrated_without_principal_header_is_401(client):
    document_id = upload(client).json()["id"]
    no_principal = {"X-DMS-Principal": ""}
    assert (
        client.put(f"/documents/{document_id}/dehydrated", headers=no_principal).status_code == 401
    )
    assert (
        client.put(f"/documents/{document_id}/rehydrated", headers=no_principal).status_code == 401
    )


def test_has_active_hold_reflects_legal_hold_state(client):
    body = upload(client).json()
    document_id = body["id"]

    assert client.get(f"/documents/{document_id}/has-active-hold").json() == {
        "has_active_hold": False
    }

    hold_response = client.post(
        "/legal-holds",
        json={"document_id": document_id, "set_by": "alice"},
        headers=LEGAL_HOLD_ADMIN_HEADERS,
    )
    assert hold_response.status_code == 201

    assert client.get(f"/documents/{document_id}/has-active-hold").json() == {
        "has_active_hold": True
    }


def _release_from_quarantine(client, *, content=EICAR_SIGNATURE, title="Fehlalarm", **headers):
    data = {"title": title, "created_by": "reviewer-1", "source_scan_id": "scan-1"}
    files = {"file": ("verdaechtig.pdf", content, "application/pdf")}
    return client.post(
        "/documents/from-quarantine-release", data=data, files=files, headers=headers
    )


def test_lookup_by_kennzeichen_finds_matching_document(client):
    body = upload(client).json()
    patched = client.patch(
        f"/documents/{body['id']}",
        json={"attributes": {"Kennzeichen": "2026-lookup-test"}},
        headers={"X-DMS-Roles": "dms-admin"},
    )
    assert patched.status_code == 200

    response = client.get("/documents/by-kennzeichen", params={"value": "2026-lookup-test"})

    assert response.status_code == 200
    ids = [d["id"] for d in response.json()]
    assert ids == [body["id"]]


def test_lookup_by_kennzeichen_returns_empty_list_when_unknown(client):
    response = client.get("/documents/by-kennzeichen", params={"value": "does-not-exist"})
    assert response.status_code == 200
    assert response.json() == []


def test_lookup_by_kennzeichen_excludes_deleted_documents(client):
    body = upload(client, folder_id="root").json()
    client.patch(
        f"/documents/{body['id']}",
        json={"attributes": {"Kennzeichen": "2026-lookup-deleted"}},
        headers={"X-DMS-Roles": "dms-admin"},
    )
    client.delete(f"/documents/{body['id']}", params={"deleted_by": "alice"})

    response = client.get("/documents/by-kennzeichen", params={"value": "2026-lookup-deleted"})

    assert response.json() == []


def test_lookup_by_kennzeichen_can_return_multiple_documents():
    """`Kennzeichen` ist nur je Objekttyp+Jahr eindeutig (P5e-S1), nicht
    global - zwei unterschiedliche Dokumente können denselben Wert tragen
    (siehe P15-S3, `mail-connector`s Matching muss damit umgehen können)."""
    with TestClient(app, headers={"X-DMS-Principal": "document-service-tests"}) as c:
        first = upload(c, title="Erstes").json()
        second = upload(c, title="Zweites").json()
        for doc_id in (first["id"], second["id"]):
            response = c.patch(
                f"/documents/{doc_id}",
                json={"attributes": {"Kennzeichen": "2026-lookup-ambiguous"}},
                headers={"X-DMS-Roles": "dms-admin"},
            )
            assert response.status_code == 200

        response = c.get("/documents/by-kennzeichen", params={"value": "2026-lookup-ambiguous"})

    assert response.status_code == 200
    assert {d["id"] for d in response.json()} == {first["id"], second["id"]}


def test_lookup_by_kennzeichen_without_principal_returns_401(client):
    response = client.get(
        "/documents/by-kennzeichen",
        params={"value": "does-not-matter"},
        headers={"X-DMS-Principal": ""},
    )
    assert response.status_code == 401


def test_lookup_by_kennzeichen_omits_a_document_the_caller_cannot_read(client):
    """P56-S2/ADR 0176 - same isolation mechanism `test_versions_batch_
    omits_a_document_the_caller_cannot_read` above already proved for the
    versions-batch endpoint, applied here: an individually isolated
    document (`inherit=False`, simulating a teamspace-isolated document
    without needing a real teamspace-service round trip) is omitted from
    the by-kennzeichen result for a principal without an explicit grant,
    even though it genuinely matches."""
    isolated = upload(client, content=b"isoliert").json()
    client.patch(
        f"/documents/{isolated['id']}",
        json={"attributes": {"Kennzeichen": "2026-lookup-isolated"}},
        headers={"X-DMS-Roles": "dms-admin"},
    )
    httpx.patch(
        f"{PERMISSION_SERVICE_URL}/resources/{isolated['id']}",
        json={"inherit": False},
        timeout=10.0,
    ).raise_for_status()

    scoped_principal = "document-service-tests-kennzeichen-scoped"
    response = client.get(
        "/documents/by-kennzeichen",
        params={"value": "2026-lookup-isolated"},
        headers={"X-DMS-Principal": scoped_principal},
    )

    assert response.status_code == 200
    assert response.json() == []

    # The default test principal ("everyone" baseline, no explicit grant on
    # this resource either) is likewise excluded - confirms this isn't
    # merely a per-principal allowlist quirk of `scoped_principal`.
    default_response = client.get(
        "/documents/by-kennzeichen", params={"value": "2026-lookup-isolated"}
    )
    assert default_response.json() == []


def test_quarantine_release_requires_principal(client):
    # Same default-header override as the other "without_principal" tests
    # above - the `client` fixture now sends one by default.
    response = _release_from_quarantine(client, **{"X-DMS-Principal": ""})
    assert response.status_code == 401


def test_quarantine_release_requires_admin_role(client):
    response = _release_from_quarantine(
        client, **{"X-DMS-Principal": "reviewer-1", "X-DMS-Roles": "nothing-relevant"}
    )
    assert response.status_code == 403


def test_quarantine_release_bypasses_virus_scan(client):
    """Der interne Anlage-Pfad (2.5, P15-S2) muss EICAR-Inhalt akzeptieren -
    genau der (jetzt als Fehlalarm eingestufte) Scan-Befund ist der Anlass
    der Freigabe, ein erneuter Scan würde ihn nur reproduzieren."""
    response = _release_from_quarantine(
        client, **{"X-DMS-Principal": "reviewer-1", "X-DMS-Roles": "dms-admin"}
    )

    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "Fehlalarm"
    assert body["created_by"] == "reviewer-1"

    fetched = client.get(f"/documents/{body['id']}")
    assert fetched.status_code == 200


def test_quarantine_release_publishes_dedicated_event(client, monkeypatch):
    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)

    response = _release_from_quarantine(
        client, **{"X-DMS-Principal": "reviewer-1", "X-DMS-Roles": "dms-admin"}
    )

    assert response.status_code == 201
    events = [e for e in published if e.event_type == "document.created_from_quarantine_release"]
    assert len(events) == 1
    assert events[0].payload["source_scan_id"] == "scan-1"


# --- Resource backfill skip marker (5.2, Phase 53 Session 2, ADR 0154) ----


async def test_resource_backfill_is_skipped_once_marked_completed(session, monkeypatch):
    """Regression test: before this fix, the startup backfill fanned out
    one HTTP round trip to permission-service per document on EVERY
    restart, even once an installation had long since caught up (the
    ~109s/42,699-document cost ADR 0154 itself documented). Pre-seeds a
    document AND the completion marker directly in the DB, then proves a
    fresh startup's `create_resource_node` is never called at all - not
    merely that it tolerates an already-registered resource (permission-
    service's own server-side existence check already covered that), but
    that the client-side call, and the `list_all_documents()` scan behind
    it, never happen."""
    await repository.create_document(
        session,
        document_id=str(uuid.uuid4()),
        title="Backfill-Skip-Test",
        filename="x.pdf",
        content_type="application/pdf",
        size_bytes=1,
        checksum_sha256="a" * 64,
        storage_object_key="documents/x/aaaa",
        folder_id=None,
        object_type_id=None,
        attributes={},
        created_by="alice",
    )
    await repository.mark_resource_backfill_completed(session)
    await session.commit()

    calls: list[str] = []

    async def _tracked_create_resource_node(
        self, *, resource_id: str, parent_id: str | None, resource_type: str = "folder"
    ) -> None:
        calls.append(resource_id)

    monkeypatch.setattr(
        PermissionServiceClient, "create_resource_node", _tracked_create_resource_node
    )

    # The `c.get("/healthz")` is load-bearing, not decorative: a bare
    # `with TestClient(app) as c: pass` (no request at all) was found to
    # deadlock `TestClient.__exit__`'s `wait_shutdown()` indefinitely in
    # this project's starlette/anyio version combination - every other
    # existing use of a raw `with TestClient(app, ...)` block in this test
    # suite happens to always issue at least one request already, so this
    # was never hit before this session's first bare-block test.
    with TestClient(app, headers={"X-DMS-Principal": "document-service-tests"}) as c:
        c.get("/healthz")

    assert calls == []


async def test_resource_backfill_runs_and_marks_completed_when_not_yet_marked(session, monkeypatch):
    """Positive-control counterpart to the skip test above: with the
    marker unset (the default, e.g. every fresh installation and every
    installation mid-catch-up), the backfill still runs exactly as before
    this session - calls `create_resource_node` for the pre-existing
    document, and marks the completion marker afterward since the (single,
    successful) call raised nothing."""
    document = await repository.create_document(
        session,
        document_id=str(uuid.uuid4()),
        title="Backfill-Run-Test",
        filename="x.pdf",
        content_type="application/pdf",
        size_bytes=1,
        checksum_sha256="b" * 64,
        storage_object_key="documents/x/bbbb",
        folder_id=None,
        object_type_id=None,
        attributes={},
        created_by="alice",
    )
    await session.commit()

    calls: list[str] = []

    async def _tracked_create_resource_node(
        self, *, resource_id: str, parent_id: str | None, resource_type: str = "folder"
    ) -> None:
        calls.append(resource_id)

    monkeypatch.setattr(
        PermissionServiceClient, "create_resource_node", _tracked_create_resource_node
    )

    with TestClient(app, headers={"X-DMS-Principal": "document-service-tests"}) as c:
        c.get("/healthz")

    assert calls == [document.id]
    assert await repository.is_resource_backfill_completed(session) is True


def test_lock_holder_is_the_principal_not_the_body_field(client):
    """P85-S4 (ADR 0240): `locked_by`/`released_by` are ignored - the lock
    belongs to the acting identity, and only that identity releases it."""
    document_id = upload(client).json()["id"]
    lock = client.post(
        f"/documents/{document_id}/lock",
        json={"locked_by": "someone-else", "session_id": "s1"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert lock.status_code == 201
    assert lock.json()["locked_by"] == "alice"

    foreign = client.request(
        "DELETE",
        f"/documents/{document_id}/lock",
        json={"released_by": "alice"},
        headers={"X-DMS-Principal": "bob"},
    )
    assert foreign.status_code == 403
    own = client.request(
        "DELETE", f"/documents/{document_id}/lock", json={}, headers={"X-DMS-Principal": "alice"}
    )
    assert own.status_code == 204


def test_metrics_report_lock_age_and_overdue_trash(client):
    """P88-S2b: both computed on scrape (the sensor config is unreachable
    in tests: fail-open, all on)."""
    text = client.get("/metrics").text
    assert _extract_metric_value(text, "document_locks_oldest_age_hours") >= 0.0
    assert _extract_metric_value(text, "document_trash_overdue") >= 0.0


def test_p88_s2c_breakdown_is_off_by_default_and_on_with_its_cost_level(client):
    """P88-S2c: document.count.by_type is declared level 5 and off by default, so it stays
    off under "monitor everything" until a `cost:5` override switches it on
    (set directly on the running app's config client)."""
    from document_service.main import app as running_app

    declared = {d["name"]: d for d in running_app.state.sensor_registry.declarations()}
    spec = declared["document.count.by_type"]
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


def test_folders_in_use_counts_deleted_and_held_documents_and_only_for_folder_service(client):
    """P101-S4: folder-service keeps a trashed folder while any document -
    deleted or under legal hold - still points at it."""
    import uuid as _uuid

    used, unused = "root", f"f-{_uuid.uuid4().hex[:8]}"
    created = upload(client, title="Gesperrt", folder_id=used)
    assert created.status_code == 201, created.text
    doc_id = created.json()["id"]
    # Trashed - still points at the folder.
    client.delete(f"/documents/{doc_id}", params={"deleted_by": "alice"})
    answer = client.post(
        "/documents/folders-in-use",
        json={"folder_ids": [used, unused]},
        headers={"X-DMS-Principal": "folder-service"},
    )
    assert answer.status_code == 200
    assert answer.json()["folder_ids"] == [used]
    denied = client.post(
        "/documents/folders-in-use",
        json={"folder_ids": [used]},
        headers={"X-DMS-Principal": "someone"},
    )
    assert denied.status_code == 403


def test_the_deletion_register_needs_deletion_or_retention_administration(client):
    """P106-S3 (ADR 0290): readable by anyone who reached the service until
    then; now deletion or retention administration."""
    assert client.get("/deletion-register", headers={"X-DMS-Principal": ""}).status_code == 401
    other = {"X-DMS-Principal": "document-service-test-nobody"}
    assert client.get("/deletion-register", headers=other).status_code == 403
