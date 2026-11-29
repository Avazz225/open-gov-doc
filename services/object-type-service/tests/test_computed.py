"""Computed attributes (P102-S4, ADR 0276) in object-type-service: the
definition is checked on save, `/validate` computes before it checks, and two
read-only helpers serve forms and the type editor."""

import uuid

import pytest
from fastapi.testclient import TestClient
from object_type_service.main import app

OBJECT_CONFIG_PRINCIPAL_ID = "object-type-service-tests"


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": OBJECT_CONFIG_PRINCIPAL_ID}) as c:
        yield c


def _type(**overrides):
    return {
        "name": f"Antrag-{uuid.uuid4().hex[:6]}",
        "applies_to": "document",
        "attributes": [
            {"name": "Eingangsdatum", "type": "date", "required": True},
            {"name": "Abteilung", "type": "string"},
            {"name": "Nummer", "type": "integer"},
            {"name": "Frist", "type": "date", "computed": "Eingangsdatum + 14"},
            {
                "name": "Zeichen",
                "type": "string",
                "pattern": r"[A-Z]+-\d{4}/\d{4}",
                "computed": 'upper(Abteilung) + "-" + year(Eingangsdatum) + "/" + pad(Nummer, 4)',
            },
        ],
        **overrides,
    }


def test_a_broken_expression_is_refused_on_save(client):
    broken = _type()
    broken["attributes"][3]["computed"] = "Eingangsdatm + 14"
    response = client.post("/object-types", json=broken)
    assert response.status_code == 422
    assert "Frist" in response.json()["detail"] and "Eingangsdatm" in response.json()["detail"]

    created = client.post("/object-types", json=_type()).json()
    cyclic = _type()["attributes"] + [
        {"name": "A", "type": "integer", "computed": "B + 1"},
        {"name": "B", "type": "integer", "computed": "A + 1"},
    ]
    response = client.put(f"/object-types/{created['id']}", json={"attributes": cyclic})
    assert response.status_code == 422 and "Kreis" in response.json()["detail"]

    mapped = client.put(
        f"/object-types/{created['id']}",
        json={
            "attributes": _type()["attributes"],
            "metadata_mappings": [{"source": "title", "attribute": "Zeichen"}],
        },
    )
    assert mapped.status_code == 422 and "berechnet" in mapped.json()["detail"]


def test_validate_computes_first_and_checks_the_result(client):
    type_id = client.post("/object-types", json=_type()).json()["id"]
    response = client.post(
        f"/object-types/{type_id}/validate",
        json={
            "name": "antrag.pdf",
            "attributes": {
                "Eingangsdatum": "2026-12-20",
                "Abteilung": "it",
                "Nummer": 7,
                "Frist": "1999-01-01",  # sent by a client: replaced
            },
        },
    ).json()
    assert response["valid"] is True, response
    assert response["attributes"]["Frist"] == "2027-01-03"
    assert response["attributes"]["Zeichen"] == "IT-2026/0007"
    assert response["computed"] == ["Frist", "Zeichen"]

    # A computed value is checked like an entered one: the pattern fails.
    failing = client.post(
        f"/object-types/{type_id}/validate",
        json={"name": "a.pdf", "attributes": {"Eingangsdatum": "2026-12-20", "Abteilung": "it"}},
    ).json()
    assert failing["valid"] is False
    assert any("Zeichen" in e for e in failing["errors"])


def test_compute_previews_for_a_form(client):
    type_id = client.post("/object-types", json=_type()).json()["id"]
    preview = client.post(
        f"/object-types/{type_id}/compute", json={"attributes": {"Eingangsdatum": "2026-02-20"}}
    ).json()
    assert preview["attributes"]["Frist"] == "2026-03-06"
    assert "Zeichen" in preview["attributes"]  # "-2026/" + "" padded
    assert preview["computed"] == ["Frist", "Zeichen"]
    assert client.post("/object-types/999999/compute", json={}).status_code == 404


def test_the_editor_checks_one_expression_with_sample_values(client):
    attributes = _type()["attributes"]
    ok = client.post(
        "/expressions/check",
        json={
            "attributes": attributes,
            "name": "Frist",
            "type": "date",
            "expression": "add_months(Eingangsdatum, 1)",
            "values": {"Eingangsdatum": "2026-01-31"},
        },
    ).json()
    assert ok["ok"] is True and ok["value"] == "2026-02-28"
    sample = client.post(
        "/expressions/check",
        json={"attributes": attributes, "type": "string", "expression": 'Abteilung + "/" + Nummer'},
    ).json()
    # No values given: evaluated with sample values, which come back.
    assert sample["value"] == "Beispiel/100" and sample["values"]["Nummer"] == 100
    own = client.post(
        "/expressions/check",
        json={"attributes": attributes, "name": "Frist", "type": "date", "expression": "Frist + 1"},
    ).json()
    assert own["ok"] is False and "Kreis" in own["error"]
    wrong = client.post(
        "/expressions/check",
        json={"attributes": attributes, "type": "integer", "expression": "Eingangsdatum + 1"},
    ).json()
    assert wrong["ok"] is False and wrong["error"].startswith("Attribut")
