import pytest
from fastapi.testclient import TestClient
from object_type_service.main import app

# Muss mit conftest.py::OBJECT_CONFIG_PRINCIPAL_ID übereinstimmen (dort per
# `_grant_object_config_permission`-Fixture berechtigt) - kein Cross-File-
# Import von Test-Konstanten, gleiche Projektkonvention wie andernorts.
OBJECT_CONFIG_PRINCIPAL_ID = "object-type-service-tests"

RECHNUNG_PAYLOAD = {
    "name": "Rechnung",
    "applies_to": "document",
    "attributes": [
        {"name": "Rechnungsnummer", "type": "string", "required": True, "pattern": r"RE-\d{6}"},
        {"name": "Betrag", "type": "decimal", "required": True},
    ],
    "conditions": [{"if": "Betrag > 10000", "then": "require:Kostenstelle"}],
}


@pytest.fixture
def client():
    """`permission_client` stays UNMOCKED (a real call against the running
    permission-service) - the `TestClient` therefore carries a
    `X-DMS-Principal` header by default (RBAC since Post-Roadmap Phase 38
    Session 3). Individual tests can override the header via
    `headers={"X-DMS-Principal": ""}`/`headers={"X-DMS-Principal": "someone-
    else"}` to exercise the negative cases, same pattern as other services."""
    with TestClient(app, headers={"X-DMS-Principal": OBJECT_CONFIG_PRINCIPAL_ID}) as c:
        yield c


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["service"] == "object-type-service"


def test_create_and_get(client):
    create_response = client.post("/object-types", json=RECHNUNG_PAYLOAD)
    assert create_response.status_code == 201
    object_type_id = create_response.json()["id"]

    get_response = client.get(f"/object-types/{object_type_id}")
    assert get_response.status_code == 200
    assert get_response.json()["name"] == "Rechnung"


def test_duplicate_name_returns_409(client):
    client.post("/object-types", json=RECHNUNG_PAYLOAD)
    response = client.post("/object-types", json=RECHNUNG_PAYLOAD)
    assert response.status_code == 409


def test_get_unknown_returns_404(client):
    response = client.get("/object-types/999999")
    assert response.status_code == 404


def test_list_filters_by_applies_to(client):
    client.post("/object-types", json=RECHNUNG_PAYLOAD)
    client.post(
        "/object-types", json={"name": "Projektordner", "applies_to": "folder", "attributes": []}
    )

    response = client.get("/object-types", params={"applies_to": "folder"})
    names = {o["name"] for o in response.json()}
    assert names == {"Projektordner"}


def test_validate_endpoint_reports_errors(client):
    object_type_id = client.post("/object-types", json=RECHNUNG_PAYLOAD).json()["id"]

    invalid = client.post(
        f"/object-types/{object_type_id}/validate",
        json={"name": "irrelevant.pdf", "attributes": {}},
    )
    assert invalid.status_code == 200
    assert invalid.json()["valid"] is False
    assert len(invalid.json()["errors"]) > 0

    valid = client.post(
        f"/object-types/{object_type_id}/validate",
        json={
            "name": "RE-123456.pdf",
            "attributes": {"Rechnungsnummer": "RE-123456", "Betrag": 5},
        },
    )
    assert valid.json()["valid"] is True and valid.json()["errors"] == []
    # P102-S4: the values to store come back (no computed attributes here).
    assert valid.json()["attributes"] == {"Rechnungsnummer": "RE-123456", "Betrag": 5}


def test_validate_conditional_requirement(client):
    object_type_id = client.post("/object-types", json=RECHNUNG_PAYLOAD).json()["id"]

    response = client.post(
        f"/object-types/{object_type_id}/validate",
        json={
            "name": "RE-123456.pdf",
            "attributes": {"Rechnungsnummer": "RE-123456", "Betrag": 50000},
        },
    )
    assert response.json()["valid"] is False
    assert any("Kostenstelle" in e for e in response.json()["errors"])


def test_validate_unknown_object_type_returns_404(client):
    response = client.post("/object-types/999999/validate", json={"name": "x", "attributes": {}})
    assert response.status_code == 404


def test_create_and_validate_status_transitions(client):
    object_type_id = client.post(
        "/object-types",
        json={
            "name": "Umlaufmappe",
            "applies_to": "document",
            "attributes": [{"name": "Abschlussgrund", "type": "string"}],
            "status_transitions": [
                {"from": "open", "to": "closed", "requiredAttributes": ["Abschlussgrund"]}
            ],
        },
    ).json()["id"]

    get_response = client.get(f"/object-types/{object_type_id}")
    assert get_response.json()["status_transitions"] == [
        {"from": "open", "to": "closed", "requiredAttributes": ["Abschlussgrund"]}
    ]

    blocked = client.post(
        f"/object-types/{object_type_id}/validate",
        json={
            "name": "irrelevant",
            "attributes": {},
            "from_status": "open",
            "to_status": "closed",
        },
    )
    assert blocked.json()["valid"] is False
    assert any("Abschlussgrund" in e for e in blocked.json()["errors"])

    allowed = client.post(
        f"/object-types/{object_type_id}/validate",
        json={
            "name": "irrelevant",
            "attributes": {"Abschlussgrund": "Erledigt"},
            "from_status": "open",
            "to_status": "closed",
        },
    )
    assert allowed.json()["valid"] is True and allowed.json()["errors"] == []

    # No from_status/to_status at all - unaffected by the transition rule,
    # same behavior as before this field existed (e.g. plain creation).
    creation_check = client.post(
        f"/object-types/{object_type_id}/validate", json={"name": "irrelevant", "attributes": {}}
    )
    assert creation_check.json()["valid"] is True and creation_check.json()["errors"] == []


def test_create_with_status_transition_referencing_unknown_attribute_returns_422(client):
    response = client.post(
        "/object-types",
        json={
            "name": "Umlaufmappe",
            "applies_to": "document",
            "status_transitions": [
                {"from": "open", "to": "closed", "requiredAttributes": ["Unbekannt"]}
            ],
        },
    )
    assert response.status_code == 422


def test_create_with_allowed_parent_types_referencing_unknown_type_returns_422(client):
    response = client.post(
        "/object-types",
        json={"name": "MeinDoc", "applies_to": "document", "allowed_parent_types": ["Unbekannt"]},
    )
    assert response.status_code == 422


def test_create_with_allowed_parent_types_referencing_document_type_returns_422(client):
    client.post("/object-types", json=RECHNUNG_PAYLOAD)
    response = client.post(
        "/object-types",
        json={
            "name": "AndereRechnung",
            "applies_to": "document",
            "allowed_parent_types": ["Rechnung"],
        },
    )
    assert response.status_code == 422


def test_create_icon_on_document_type_returns_422(client):
    response = client.post(
        "/object-types", json={"name": "MeinDoc2", "applies_to": "document", "icon": "file"}
    )
    assert response.status_code == 422


def test_create_folder_hierarchy_with_root_sentinel_succeeds(client):
    top = client.post(
        "/object-types",
        json={
            "name": "meinTopLevelOrd",
            "applies_to": "folder",
            "allowed_parent_types": ["$ROOT"],
            "icon": "folder-top",
        },
    )
    assert top.status_code == 201
    assert top.json()["allowed_parent_types"] == ["$ROOT"]
    assert top.json()["icon"] == "folder-top"

    second = client.post(
        "/object-types",
        json={
            "name": "meinSecondLevelOrd",
            "applies_to": "folder",
            "allowed_parent_types": ["meinTopLevelOrd"],
        },
    )
    assert second.status_code == 201

    doc = client.post(
        "/object-types",
        json={
            "name": "meinDoc",
            "applies_to": "document",
            "allowed_parent_types": ["meinSecondLevelOrd"],
        },
    )
    assert doc.status_code == 201


def test_validate_endpoint_accepts_placement_under_root(client):
    object_type_id = client.post(
        "/object-types",
        json={"name": "NurAmRoot", "applies_to": "folder", "allowed_parent_types": ["$ROOT"]},
    ).json()["id"]

    at_root = client.post(
        f"/object-types/{object_type_id}/validate",
        json={"name": "x", "attributes": {}, "parent_is_root": True},
    )
    assert at_root.json()["valid"] is True and at_root.json()["errors"] == []

    not_at_root = client.post(
        f"/object-types/{object_type_id}/validate",
        json={"name": "x", "attributes": {}, "parent_is_root": False},
    )
    assert not_at_root.json()["valid"] is False


def test_validate_endpoint_resolves_parent_object_type_id_to_name(client):
    parent_id = client.post(
        "/object-types", json={"name": "meinTopLevelOrd2", "applies_to": "folder"}
    ).json()["id"]
    child_id = client.post(
        "/object-types",
        json={
            "name": "meinSecondLevelOrd2",
            "applies_to": "folder",
            "allowed_parent_types": ["meinTopLevelOrd2"],
        },
    ).json()["id"]

    matching = client.post(
        f"/object-types/{child_id}/validate",
        json={"name": "x", "attributes": {}, "parent_object_type_id": parent_id},
    )
    assert matching.json()["valid"] is True and matching.json()["errors"] == []

    other_id = client.post(
        "/object-types", json={"name": "AndereOrdnerklasse", "applies_to": "folder"}
    ).json()["id"]
    mismatching = client.post(
        f"/object-types/{child_id}/validate",
        json={"name": "x", "attributes": {}, "parent_object_type_id": other_id},
    )
    assert mismatching.json()["valid"] is False


def test_validate_endpoint_untyped_parent_rejected_when_specific_parent_required(client):
    client.post("/object-types", json={"name": "meinTopLevelOrd3", "applies_to": "folder"})
    child_id = client.post(
        "/object-types",
        json={
            "name": "meinSecondLevelOrd3",
            "applies_to": "folder",
            "allowed_parent_types": ["meinTopLevelOrd3"],
        },
    ).json()["id"]

    response = client.post(
        f"/object-types/{child_id}/validate",
        json={"name": "x", "attributes": {}},
    )
    assert response.json()["valid"] is False


def test_update_and_delete(client):
    object_type_id = client.post("/object-types", json=RECHNUNG_PAYLOAD).json()["id"]

    update_response = client.put(
        f"/object-types/{object_type_id}",
        json={"attributes": [{"name": "Neu", "type": "string"}], "conditions": []},
    )
    assert update_response.status_code == 200
    assert len(update_response.json()["attributes"]) == 1

    delete_response = client.delete(f"/object-types/{object_type_id}")
    assert delete_response.status_code == 204
    assert client.get(f"/object-types/{object_type_id}").status_code == 404


def test_get_layout_without_override_returns_generated_smart_layout(client):
    object_type_id = client.post("/object-types", json=RECHNUNG_PAYLOAD).json()["id"]

    response = client.get(f"/object-types/{object_type_id}/layouts/display")
    assert response.status_code == 200
    body = response.json()
    assert body["is_custom"] is False
    assert body["responsive_breakpoint_px"] == 600
    assert body["rows"][0]["columns"][0]["attribute"] == "Rechnungsnummer"
    assert body["rows"][0]["columns"][0]["required"] is True


def test_get_layout_unknown_object_type_returns_404(client):
    response = client.get("/object-types/999999/layouts/display")
    assert response.status_code == 404


def test_get_layout_invalid_purpose_returns_422(client):
    object_type_id = client.post("/object-types", json=RECHNUNG_PAYLOAD).json()["id"]
    response = client.get(f"/object-types/{object_type_id}/layouts/irgendwas")
    assert response.status_code == 422


def test_put_layout_persists_override_and_get_returns_it(client):
    object_type_id = client.post("/object-types", json=RECHNUNG_PAYLOAD).json()["id"]

    put_response = client.put(
        f"/object-types/{object_type_id}/layouts/upload",
        json={
            "rows": [
                {"columns": [{"attribute": "Betrag", "label": "Rechnungsbetrag", "required": True}]}
            ],
            "responsive_breakpoint_px": 480,
        },
    )
    assert put_response.status_code == 200
    assert put_response.json()["is_custom"] is True
    assert put_response.json()["responsive_breakpoint_px"] == 480

    get_response = client.get(f"/object-types/{object_type_id}/layouts/upload")
    assert get_response.json()["is_custom"] is True
    assert get_response.json()["rows"][0]["columns"][0]["label"] == "Rechnungsbetrag"

    other_purpose = client.get(f"/object-types/{object_type_id}/layouts/display")
    assert other_purpose.json()["is_custom"] is False


def test_put_layout_referencing_unknown_attribute_returns_422(client):
    object_type_id = client.post("/object-types", json=RECHNUNG_PAYLOAD).json()["id"]

    response = client.put(
        f"/object-types/{object_type_id}/layouts/search",
        json={"rows": [{"columns": [{"attribute": "Unbekannt", "label": "Unbekannt"}]}]},
    )
    assert response.status_code == 422


def test_put_layout_unknown_object_type_returns_404(client):
    response = client.put("/object-types/999999/layouts/display", json={"rows": []})
    assert response.status_code == 404


def test_delete_layout_resets_to_generated_default(client):
    object_type_id = client.post("/object-types", json=RECHNUNG_PAYLOAD).json()["id"]
    client.put(
        f"/object-types/{object_type_id}/layouts/display",
        json={"rows": [{"columns": [{"attribute": "Betrag", "label": "Betrag"}]}]},
    )
    assert client.get(f"/object-types/{object_type_id}/layouts/display").json()["is_custom"] is True

    delete_response = client.delete(f"/object-types/{object_type_id}/layouts/display")
    assert delete_response.status_code == 204

    reset = client.get(f"/object-types/{object_type_id}/layouts/display")
    assert reset.json()["is_custom"] is False


def test_delete_layout_unknown_object_type_returns_404(client):
    response = client.delete("/object-types/999999/layouts/display")
    assert response.status_code == 404


def test_create_with_kennzeichen_format_on_folder_type_is_accepted(client):
    """Since P109-S6 (ADR 0293): the Aktenzeichen of a folder type."""
    response = client.post(
        "/object-types",
        json={
            "name": "OrdnerMitKennzeichenAPI",
            "applies_to": "folder",
            "kennzeichen_format": "{Laufende_Nummer}",
        },
    )
    assert response.status_code == 201
    assert response.json()["kennzeichen_format"] == "{Laufende_Nummer}"


def test_create_with_kennzeichen_format_missing_laufende_nummer_returns_422(client):
    response = client.post(
        "/object-types",
        json={
            "name": "MeinDocOhneNummerAPI",
            "applies_to": "document",
            "kennzeichen_format": "{YYYY}",
        },
    )
    assert response.status_code == 422


def test_create_with_kennzeichen_format_unknown_attribute_placeholder_returns_422(client):
    """P17-S2 (14.2): ein Platzhalter, der weder Datum/Zähler noch ein am
    Objekttyp definiertes Attribut ist, wird schon beim Speichern des Formats
    abgelehnt, nicht erst beim ersten tatsächlichen Anlegen eines Dokuments."""
    response = client.post(
        "/object-types",
        json={
            "name": "TippfehlerPlatzhalterAPI",
            "applies_to": "document",
            "attributes": [{"name": "Federführung", "type": "string", "required": True}],
            "kennzeichen_format": "{Federfuehrung}-{Laufende_Nummer}",
        },
    )
    assert response.status_code == 422


def test_create_with_kennzeichen_format_attribute_placeholder_succeeds(client):
    response = client.post(
        "/object-types",
        json={
            "name": "AttributPlatzhalterAPI",
            "applies_to": "document",
            "attributes": [{"name": "Federführung", "type": "string", "required": True}],
            "kennzeichen_format": "{Federführung}-{YYYY}-{Laufende_Nummer}",
        },
    )
    assert response.status_code == 201
    assert response.json()["kennzeichen_format"] == "{Federführung}-{YYYY}-{Laufende_Nummer}"


def test_create_with_required_signature_level_on_folder_type_returns_422(client):
    response = client.post(
        "/object-types",
        json={
            "name": "OrdnerMitSignaturniveauAPI",
            "applies_to": "folder",
            "required_signature_level": "aes",
        },
    )
    assert response.status_code == 422


def test_create_with_required_signature_level_on_document_type_succeeds(client):
    response = client.post(
        "/object-types",
        json={
            "name": "VertragMitSignaturpflichtAPI",
            "applies_to": "document",
            "required_signature_level": "aes",
        },
    )
    assert response.status_code == 201
    assert response.json()["required_signature_level"] == "aes"


def test_create_with_default_retention_days_on_folder_type_succeeds(client):
    """Aufbewahrung (5.2) gilt anders als Kennzeichen/Signatur für beide
    applies_to-Werte."""
    response = client.post(
        "/object-types",
        json={
            "name": "OrdnerMitFristAPI",
            "applies_to": "folder",
            "default_retention_days": 365,
        },
    )
    assert response.status_code == 201
    assert response.json()["default_retention_days"] == 365


def test_create_with_negative_default_retention_days_returns_422(client):
    response = client.post(
        "/object-types",
        json={
            "name": "DokMitUngueltigerFristAPI",
            "applies_to": "document",
            "default_retention_days": -5,
        },
    )
    assert response.status_code == 422


def test_create_with_archive_fields_on_folder_type_succeeds(client):
    """Aussonderung (5.6, seit P7-S3) gilt wie die Aufbewahrungsfrist für
    beide applies_to-Werte."""
    response = client.post(
        "/object-types",
        json={
            "name": "OrdnerMitAussonderungAPI",
            "applies_to": "folder",
            "default_archive_after_days": 730,
            "archive_encryption_enabled": True,
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["default_archive_after_days"] == 730
    assert body["archive_encryption_enabled"] is True


def test_create_with_negative_default_archive_after_days_returns_422(client):
    response = client.post(
        "/object-types",
        json={
            "name": "DokMitUngueltigerAussonderungAPI",
            "applies_to": "document",
            "default_archive_after_days": -5,
        },
    )
    assert response.status_code == 422


def test_create_with_classification_level_on_document_type_succeeds(client):
    """Verschlusssachen-Einstufung (2.5, P15-S1, mehrstufig seit P17-S2/14.2)."""
    response = client.post(
        "/object-types",
        json={
            "name": "VerschlusssacheAPI",
            "applies_to": "document",
            "classification_level": "VS-NfD",
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["classification_level"] == "VS-NfD"


def test_create_with_classification_level_on_folder_type_returns_422(client):
    response = client.post(
        "/object-types",
        json={
            "name": "OrdnerAlsVerschlusssacheAPI",
            "applies_to": "folder",
            "classification_level": "GEHEIM",
        },
    )
    assert response.status_code == 422


def test_create_with_invalid_classification_level_returns_422(client):
    response = client.post(
        "/object-types",
        json={
            "name": "UngueltigeStufeAPI",
            "applies_to": "document",
            "classification_level": "TOP SECRET",
        },
    )
    assert response.status_code == 422


def test_update_with_classification_level_on_folder_type_returns_422(client):
    object_type_id = client.post(
        "/object-types", json={"name": "OrdnerFuerUpdateAPI", "applies_to": "folder"}
    ).json()["id"]
    response = client.put(
        f"/object-types/{object_type_id}",
        json={"classification_level": "STRENG GEHEIM"},
    )
    assert response.status_code == 422


def test_create_without_classification_level_defaults_to_none(client):
    object_type_id = client.post("/object-types", json=RECHNUNG_PAYLOAD).json()["id"]
    response = client.get(f"/object-types/{object_type_id}")
    assert response.json()["classification_level"] is None


def test_next_kennzeichen_returns_incrementing_formatted_values(client):
    object_type_id = client.post(
        "/object-types",
        json={
            "name": "RechnungMitKennzeichenAPI",
            "applies_to": "document",
            "kennzeichen_format": "{YYYY}-{Laufende_Nummer}",
        },
    ).json()["id"]

    first = client.post(f"/object-types/{object_type_id}/next-kennzeichen")
    second = client.post(f"/object-types/{object_type_id}/next-kennzeichen")
    assert first.status_code == 200
    assert second.status_code == 200
    first_kennzeichen = first.json()["kennzeichen"]
    second_kennzeichen = second.json()["kennzeichen"]
    assert first_kennzeichen != second_kennzeichen
    assert first_kennzeichen.endswith("-001")
    assert second_kennzeichen.endswith("-002")


def test_next_kennzeichen_without_configured_format_returns_404(client):
    object_type_id = client.post("/object-types", json=RECHNUNG_PAYLOAD).json()["id"]
    response = client.post(f"/object-types/{object_type_id}/next-kennzeichen")
    assert response.status_code == 404


def test_next_kennzeichen_unknown_object_type_returns_404(client):
    response = client.post("/object-types/999999/next-kennzeichen")
    assert response.status_code == 404


def test_next_kennzeichen_with_attribute_placeholder_renders_attribute_value(client):
    """P17-S2 (14.2), wörtliches Konzept-Beispiel `{Abteilung}-{YYYY}-
    {Laufende_Nummer}` - hier mit `{Federführung}` als konkretem, am
    eGov-Paket verwendetem Attributnamen (siehe packages/egov/)."""
    object_type_id = client.post(
        "/object-types",
        json={
            "name": "AkteMitFederfuehrungAPI",
            "applies_to": "document",
            "attributes": [{"name": "Federführung", "type": "string", "required": True}],
            "kennzeichen_format": "{Federführung}-{YYYY}-{Laufende_Nummer}",
        },
    ).json()["id"]

    response = client.post(
        f"/object-types/{object_type_id}/next-kennzeichen",
        json={"attributes": {"Federführung": "IT"}},
    )
    assert response.status_code == 200
    kennzeichen = response.json()["kennzeichen"]
    assert kennzeichen.startswith("IT-")
    assert kennzeichen.endswith("-001")


def test_next_kennzeichen_with_missing_attribute_value_returns_422(client):
    object_type_id = client.post(
        "/object-types",
        json={
            "name": "AkteOhneWertAPI",
            "applies_to": "document",
            "attributes": [{"name": "Federführung", "type": "string"}],
            "kennzeichen_format": "{Federführung}-{Laufende_Nummer}",
        },
    ).json()["id"]

    response = client.post(f"/object-types/{object_type_id}/next-kennzeichen", json={})
    assert response.status_code == 422


def test_get_kennzeichen_config_defaults_to_show_before_filename(client):
    response = client.get("/kennzeichen-config")
    assert response.status_code == 200
    assert response.json()["show_before_filename"] is True


def test_put_kennzeichen_config_persists(client):
    put_response = client.put("/kennzeichen-config", json={"show_before_filename": False})
    assert put_response.status_code == 200
    assert put_response.json()["show_before_filename"] is False

    get_response = client.get("/kennzeichen-config")
    assert get_response.json()["show_before_filename"] is False


def test_create_object_type_without_principal_header_is_401():
    with TestClient(app) as anon_client:
        response = anon_client.post("/object-types", json=RECHNUNG_PAYLOAD)
        assert response.status_code == 401


def test_create_object_type_without_object_config_permission_is_403():
    with TestClient(app, headers={"X-DMS-Principal": "some-random-authenticated-caller"}) as c:
        response = c.post("/object-types", json=RECHNUNG_PAYLOAD)
        assert response.status_code == 403


def test_update_object_type_without_object_config_permission_is_403(client):
    object_type_id = client.post("/object-types", json=RECHNUNG_PAYLOAD).json()["id"]
    response = client.put(
        f"/object-types/{object_type_id}",
        json={"name": "Rechnung2"},
        headers={"X-DMS-Principal": "some-random-authenticated-caller"},
    )
    assert response.status_code == 403


def test_delete_object_type_without_object_config_permission_is_403(client):
    object_type_id = client.post("/object-types", json=RECHNUNG_PAYLOAD).json()["id"]
    response = client.delete(
        f"/object-types/{object_type_id}",
        headers={"X-DMS-Principal": "some-random-authenticated-caller"},
    )
    assert response.status_code == 403


def test_put_layout_without_object_config_permission_is_403(client):
    object_type_id = client.post("/object-types", json=RECHNUNG_PAYLOAD).json()["id"]
    response = client.put(
        f"/object-types/{object_type_id}/layouts/display",
        json={"rows": []},
        headers={"X-DMS-Principal": "some-random-authenticated-caller"},
    )
    assert response.status_code == 403


def test_put_kennzeichen_config_without_object_config_permission_is_403(client):
    response = client.put(
        "/kennzeichen-config",
        json={"show_before_filename": False},
        headers={"X-DMS-Principal": "some-random-authenticated-caller"},
    )
    assert response.status_code == 403


def test_validate_and_next_kennzeichen_remain_ungated(client):
    """`POST .../validate`/`POST .../next-kennzeichen` are called during
    regular document/folder creation by any authenticated user, not an
    administrative action - deliberately NOT gated by `admin.object_config`."""
    object_type_id = client.post(
        "/object-types",
        json={
            "name": "AkteUngegated",
            "applies_to": "document",
            "attributes": [],
            "kennzeichen_format": "{Laufende_Nummer}",
        },
    ).json()["id"]

    with TestClient(app, headers={"X-DMS-Principal": ""}) as anon_client:
        validate_response = anon_client.post(
            f"/object-types/{object_type_id}/validate",
            json={"name": "x", "attributes": {}, "parent_is_root": True},
        )
        assert validate_response.status_code == 200

        next_kennzeichen_response = anon_client.post(
            f"/object-types/{object_type_id}/next-kennzeichen", json={}
        )
        assert next_kennzeichen_response.status_code == 200


# --- P88-S3: shape checks for namingConstraints and conditions ---------------


def _typed(name: str, **fields) -> dict:
    return {
        "name": name,
        "applies_to": "document",
        "attributes": [{"name": "Betrag", "type": "decimal"}, {"name": "Kostenstelle"}],
        **fields,
    }


@pytest.mark.parametrize(
    "fields",
    [
        {"naming_constraints": {"mustcontain": ["Betrag"]}},
        {"naming_constraints": {"mustContain": "Betrag"}},
        {"naming_constraints": {"pattern": 5}},
        {"conditions": [{"if": "Betrag ist gross", "then": "require:Kostenstelle"}]},
        {"conditions": [{"if": "Betrag > 10", "then": "Kostenstelle"}]},
        {"conditions": [{"if": "Betrag > 10", "then": "require: "}]},
        {"conditions": [{"op": "required"}]},
    ],
)
def test_malformed_naming_or_conditions_are_refused(client, fields):
    import uuid

    response = client.post("/object-types", json=_typed(f"Kaputt-{uuid.uuid4().hex[:8]}", **fields))
    assert response.status_code == 422, response.text


def test_wellformed_naming_and_conditions_are_stored(client):
    import uuid

    naming = {"mustContain": ["Betrag"], "pattern": "RE-{Betrag}"}
    conditions = [{"if": "Betrag >= 10000", "then": "require:Kostenstelle"}]
    response = client.post(
        "/object-types",
        json=_typed(
            f"Gut-{uuid.uuid4().hex[:8]}", naming_constraints=naming, conditions=conditions
        ),
    )
    assert response.status_code == 201, response.text
    assert response.json()["naming_constraints"] == naming
    assert response.json()["conditions"] == conditions


# --- Embedded-metadata mapping (P90-S5, ADR 0258) ----------------------------

_MAPPED = {
    "name": "Eingangsrechnung",
    "applies_to": "document",
    "attributes": [
        {"name": "Betreff", "type": "string"},
        {"name": "Verfasser", "type": "string"},
        {"name": "Erstellt", "type": "date"},
        {"name": "Betrag", "type": "decimal"},
    ],
    "metadata_mappings": [
        {"source": "title", "attribute": "Betreff", "overwrite": "if_empty"},
        {"source": "author", "attribute": "Verfasser", "overwrite": "always"},
        {"source": "created", "attribute": "Erstellt", "overwrite": "if_empty"},
    ],
}


def test_metadata_mappings_are_stored_and_survive_an_update_without_them(client):
    created = client.post("/object-types", json=_MAPPED)
    assert created.status_code == 201, created.text
    object_type_id = created.json()["id"]
    assert created.json()["metadata_mappings"] == _MAPPED["metadata_mappings"]

    # An update that doesn't mention the field (an older client) keeps them.
    update = {
        key: value
        for key, value in _MAPPED.items()
        if key not in ("name", "applies_to", "metadata_mappings")
    }
    assert client.put(f"/object-types/{object_type_id}", json=update).status_code == 200
    assert (
        client.get(f"/object-types/{object_type_id}").json()["metadata_mappings"]
        == _MAPPED["metadata_mappings"]
    )

    # Removing a mapped attribute is refused instead of leaving an orphan.
    without_author = {
        **update,
        "attributes": [a for a in _MAPPED["attributes"] if a["name"] != "Verfasser"],
    }
    assert client.put(f"/object-types/{object_type_id}", json=without_author).status_code == 422

    # An explicit empty list clears them.
    cleared = client.put(
        f"/object-types/{object_type_id}", json={**update, "metadata_mappings": []}
    )
    assert cleared.json()["metadata_mappings"] == []


@pytest.mark.parametrize(
    "mapping",
    [
        {"source": "colour", "attribute": "Betreff"},  # unknown source
        {"source": "title", "attribute": "Unbekannt"},  # unknown attribute
        {"source": "title", "attribute": "Erstellt"},  # text into a date
        {"source": "created", "attribute": "Betrag"},  # unsupported target type
        {"source": "title", "attribute": "Betreff", "overwrite": "manchmal"},
    ],
)
def test_invalid_metadata_mappings_are_rejected(client, mapping):
    payload = {
        **_MAPPED,
        "name": f"Kaputt-{mapping['source']}-{mapping['attribute']}",
        "metadata_mappings": [mapping],
    }
    assert client.post("/object-types", json=payload).status_code == 422


# --- E-invoices (P103-S2, ADR 0280) -------------------------------------------------

_INVOICE_ATTRIBUTES = [
    {"name": "Rechnungsnummer", "type": "string"},
    {"name": "Rechnungsdatum", "type": "date"},
    {"name": "Bruttobetrag", "type": "decimal"},
    {"name": "Lieferant", "type": "string"},
]


def _invoice_type(name: str, **fields) -> dict:
    return {"name": name, "applies_to": "document", "attributes": _INVOICE_ATTRIBUTES, **fields}


def test_einvoice_sources_map_by_kind(client):
    import uuid

    good = [
        {"source": "einvoice.number", "attribute": "Rechnungsnummer"},
        {"source": "einvoice.issue_date", "attribute": "Rechnungsdatum"},
        {"source": "einvoice.gross_amount", "attribute": "Bruttobetrag", "overwrite": "always"},
        {"source": "einvoice.seller_name", "attribute": "Lieferant"},
    ]
    created = client.post(
        "/object-types",
        json=_invoice_type(f"Rechnung-{uuid.uuid4().hex[:8]}", metadata_mappings=good),
    )
    assert created.status_code == 201, created.text
    assert created.json()["metadata_mappings"][2]["source"] == "einvoice.gross_amount"

    for wrong in (
        {"source": "einvoice.gross_amount", "attribute": "Rechnungsdatum"},  # amount into a date
        {"source": "einvoice.number", "attribute": "Bruttobetrag"},  # text into a decimal
        {"source": "einvoice.colour", "attribute": "Lieferant"},  # not in the catalog
    ):
        refused = client.post(
            "/object-types",
            json=_invoice_type(f"Kaputt-{uuid.uuid4().hex[:8]}", metadata_mappings=[wrong]),
        )
        assert refused.status_code == 422, wrong


def test_only_one_type_is_the_einvoice_type(client):
    import uuid

    first = client.post(
        "/object-types", json=_invoice_type(f"Erste-{uuid.uuid4().hex[:8]}", einvoice_default=True)
    ).json()
    second = client.post(
        "/object-types", json=_invoice_type(f"Zweite-{uuid.uuid4().hex[:8]}", einvoice_default=True)
    ).json()
    flagged = client.get("/object-types", params={"einvoice_default": True}).json()
    assert [t["id"] for t in flagged] == [second["id"]]

    # An update without the field keeps it; setting it on the first moves it back.
    update = {"attributes": _INVOICE_ATTRIBUTES}
    assert client.put(f"/object-types/{second['id']}", json=update).json()["einvoice_default"]
    moved = client.put(f"/object-types/{first['id']}", json={**update, "einvoice_default": True})
    assert moved.json()["einvoice_default"] is True
    flagged = client.get("/object-types", params={"einvoice_default": True}).json()
    assert [t["id"] for t in flagged] == [first["id"]]

    folder = {
        "name": f"Ordner-{uuid.uuid4().hex[:8]}",
        "applies_to": "folder",
        "einvoice_default": True,
    }
    assert client.post("/object-types", json=folder).status_code == 422


def test_metadata_mappings_are_for_document_types_only(client):
    folder = {
        "name": "Ordner mit Mapping",
        "applies_to": "folder",
        "attributes": [{"name": "Betreff", "type": "string"}],
        "metadata_mappings": [{"source": "title", "attribute": "Betreff"}],
    }
    assert client.post("/object-types", json=folder).status_code == 422


def test_preservation_mode_per_document_type(client):
    """P104-S2 (ADR 0279): when documents of a type go to the TR-ESOR
    middleware. Document types only; an update without the field keeps it;
    the list filters by mode for archival-service."""
    import uuid

    created = client.post(
        "/object-types",
        json={
            "name": f"Akte-TR-{uuid.uuid4().hex[:8]}",
            "applies_to": "document",
            "preservation": "on_registration",
        },
    )
    assert created.status_code == 201, created.text
    object_type = created.json()
    assert object_type["preservation"] == "on_registration"

    kept = client.put(f"/object-types/{object_type['id']}", json={"attributes": []}).json()
    assert kept["preservation"] == "on_registration"
    changed = client.put(
        f"/object-types/{object_type['id']}", json={"attributes": [], "preservation": "on_close"}
    ).json()
    assert changed["preservation"] == "on_close"

    listed = client.get("/object-types", params={"preservation": "on_close,manual"}).json()
    assert object_type["id"] in [t["id"] for t in listed]
    assert all(t["preservation"] in ("on_close", "manual") for t in listed)

    refused = client.post(
        "/object-types",
        json={
            "name": f"Ordner-TR-{uuid.uuid4().hex[:8]}",
            "applies_to": "folder",
            "preservation": "manual",
        },
    )
    assert refused.status_code == 422
    unknown = client.put(
        f"/object-types/{object_type['id']}", json={"attributes": [], "preservation": "sometimes"}
    )
    assert unknown.status_code == 422


def test_aussonderung_exemption_and_proposal(client):
    """P105-S14 (ADR 0285): „nicht anbietungspflichtig" and the evaluation
    proposal; an update without the fields keeps them, an explicit null
    clears the proposal."""
    import uuid

    created = client.post(
        "/object-types",
        json={
            "name": f"Akte-AS-{uuid.uuid4().hex[:8]}",
            "applies_to": "folder",
            "aussonderung_proposal": "A",
        },
    )
    assert created.status_code == 201, created.text
    object_type = created.json()
    assert object_type["aussonderung_exempt"] is False
    assert object_type["aussonderung_proposal"] == "A"

    kept = client.put(f"/object-types/{object_type['id']}", json={"attributes": []}).json()
    assert kept["aussonderung_proposal"] == "A"
    changed = client.put(
        f"/object-types/{object_type['id']}",
        json={"attributes": [], "aussonderung_exempt": True, "aussonderung_proposal": None},
    ).json()
    assert changed["aussonderung_exempt"] is True and changed["aussonderung_proposal"] is None

    refused = client.post(
        "/object-types",
        json={
            "name": f"x-{uuid.uuid4().hex[:6]}",
            "applies_to": "folder",
            "aussonderung_proposal": "B",
        },
    )
    assert refused.status_code == 422


def test_configuration_changes_are_published_for_the_audit_trail(client, monkeypatch):
    """P107-S3 (ADR 0291): created, updated (with the changed fields), layout
    and deleted go to the audit trail with the acting admin - names, not
    whole definitions."""
    from object_type_service import main

    events = []

    async def record(event_type, subject, payload, actor):
        events.append((event_type, subject, payload, actor))

    monkeypatch.setattr(main, "publish_event", record)
    created = client.post("/object-types", json=RECHNUNG_PAYLOAD).json()
    type_id = str(created["id"])
    update = {k: RECHNUNG_PAYLOAD[k] for k in ("attributes", "conditions")}
    updated = client.put(f"/object-types/{type_id}", json={**update, "status_transitions": []})
    assert updated.status_code == 200, updated.text
    assert (
        client.put(f"/object-types/{type_id}/layouts/display", json={"rows": []}).status_code == 200
    )
    client.put("/kennzeichen-config", json={"show_before_filename": True})
    assert client.delete(f"/object-types/{type_id}").status_code == 204

    assert [(e[0], e[1]) for e in events] == [
        ("object_type.created", type_id),
        ("object_type.updated", type_id),
        ("object_type.layout.changed", type_id),
        ("object_type.kennzeichen_config.changed", "kennzeichen-config"),
        ("object_type.deleted", type_id),
    ]
    assert events[0][2] == {"name": "Rechnung", "applies_to": "document"}
    assert events[1][2] == {
        "name": "Rechnung",
        "changed_fields": ["attributes", "conditions", "status_transitions"],
    }
    assert events[4][2] == {"name": "Rechnung"}
    assert {e[3] for e in events} == {OBJECT_CONFIG_PRINCIPAL_ID}


# --- Office properties (P108-S7, ADR 0292) -------------------------------------------


def test_office_properties_are_stored_checked_and_kept(client):
    import uuid

    attributes = [{"name": "Gemarkung", "type": "string"}, {"name": "Frist", "type": "date"}]
    office = [
        {"field": "kennzeichen"},
        {"field": "title", "property": "Dokumenttitel"},
        {"field": "attr:Gemarkung"},
    ]
    created = client.post(
        "/object-types",
        json={
            "name": f"Bescheid-{uuid.uuid4().hex[:8]}",
            "applies_to": "document",
            "attributes": attributes,
            "office_properties": office,
        },
    )
    assert created.status_code == 201, created.text
    object_type_id = created.json()["id"]
    assert created.json()["office_properties"] == office

    # An update without the field (an older client) keeps them.
    kept = client.put(f"/object-types/{object_type_id}", json={"attributes": attributes})
    assert kept.status_code == 200 and kept.json()["office_properties"] == office
    # Removing a written attribute is refused rather than left as an orphan.
    orphan = client.put(f"/object-types/{object_type_id}", json={"attributes": attributes[1:]})
    assert orphan.status_code == 422

    for wrong in (
        [{"field": "farbe"}],  # unknown system field
        [{"field": "attr:Unbekannt"}],  # unknown attribute
        [{"field": "kennzeichen"}, {"field": "title", "property": "OGDoc.Kennzeichen"}],  # twice
        [{"field": "title", "property": "Zeile\nUmbruch"}],  # control character
    ):
        refused = client.put(
            f"/object-types/{object_type_id}",
            json={"attributes": attributes, "office_properties": wrong},
        )
        assert refused.status_code == 422, wrong
    folder = {
        "name": f"Ordner-{uuid.uuid4().hex[:8]}",
        "applies_to": "folder",
        "office_properties": [{"field": "title"}],
    }
    assert client.post("/object-types", json=folder).status_code == 422
