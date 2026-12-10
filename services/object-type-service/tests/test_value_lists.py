"""Value lists (P108-S2, ADR 0292 Decision 1): central catalogues, the
attribute type `choice`, the CSV import and validation against active,
deactivated and kept keys."""

import pytest
from fastapi.testclient import TestClient
from object_type_service.main import app

ADMIN = "object-type-service-tests"


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": ADMIN}) as c:
        yield c


def _list(client, name="Gemarkungen", entries=None):
    body = {
        "name": name,
        "entries": entries
        or [{"key": "001", "label": "Altstadt"}, {"key": "002", "label": "Neustadt"}],
    }
    response = client.post("/value-lists", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _type(client, **attribute):
    body = {
        "name": "Bauantrag",
        "applies_to": "document",
        "attributes": [{"name": "Gemarkung", "type": "choice", "value_list": "Gemarkungen",
                        **attribute}],
    }  # fmt: skip
    return client.post("/object-types", json=body)


def test_lists_are_admin_only_to_change_and_open_to_read(client):
    created = _list(client)
    assert [e["key"] for e in created["entries"]] == ["001", "002"]
    other = {"X-DMS-Principal": "someone-else"}
    assert client.post("/value-lists", json={"name": "X"}, headers=other).status_code == 403
    assert client.get("/value-lists", headers=other).json()[0]["entries"] == 2
    assert client.post("/value-lists", json={"name": "Gemarkungen"}).status_code == 422  # exists
    assert client.post("/value-lists", json={"name": "a/b"}).status_code == 422
    duplicate = client.post(
        "/value-lists", json={"name": "Doppelt", "entries": [{"key": "1"}, {"key": "1"}]}
    )
    assert duplicate.status_code == 422 and "doppelt" in duplicate.json()["detail"]


def test_a_choice_attribute_needs_an_existing_list(client):
    refused = _type(client)
    assert refused.status_code == 422 and "gibt es nicht" in refused.json()["detail"]
    _list(client)
    assert _type(client, multiple=True).status_code == 201
    used = client.get("/value-lists/Gemarkungen").json()
    assert used["used_by"] == ["Bauantrag"]
    blocked = client.delete("/value-lists/Gemarkungen")
    assert blocked.status_code == 409 and "Bauantrag" in blocked.json()["detail"]


def test_validation_with_deactivated_and_kept_keys(client):
    _list(client)
    type_id = _type(client).json()["id"]

    def check(value, previous=None):
        body = {"name": "n", "attributes": {"Gemarkung": value}}
        if previous is not None:
            body["previous_attributes"] = {"Gemarkung": previous}
        return client.post(f"/object-types/{type_id}/validate", json=body).json()

    assert check("001")["valid"] is True
    assert "kein Eintrag" in check("999")["errors"][0]
    entry = client.put("/value-lists/Gemarkungen/entries/002", json={"active": False}).json()
    assert entry["active"] is False
    assert "deaktiviert" in check("002")["errors"][0]  # a new record can't choose it
    assert check("002", previous="002")["valid"] is True  # an old one keeps it
    assert client.get("/value-lists/Gemarkungen", params={"active_only": True}).json()[
        "entries"
    ] == [{"key": "001", "label": "Altstadt", "description": "", "sort_order": 0, "active": True}]


def test_csv_import_updates_by_key_and_never_deletes(client):
    _list(client)
    csv = (
        "Schlüssel;Bezeichnung;Beschreibung;Aktiv\n"
        "001;Altstadt (Kern);;ja\n"
        "003;Hafen;am Fluss;\n"
        "a/b;kaputt;;\n"
        "002;Neustadt;;nein\n"
    )
    result = client.post(
        "/value-lists/Gemarkungen/import",
        content=csv.encode("cp1252"),
        headers={"Content-Type": "text/csv"},
    ).json()
    assert (result["created"], result["updated"], result["unchanged"]) == (1, 2, 0)
    assert result["errors"] == ["Zeile 4: Ungültiger Schlüssel 'a/b' (1 bis 128 Zeichen, ohne /)"]
    entries = {e["key"]: e for e in client.get("/value-lists/Gemarkungen").json()["entries"]}
    assert entries["001"]["label"] == "Altstadt (Kern)"
    assert entries["002"]["active"] is False and entries["003"]["description"] == "am Fluss"
    empty = client.post("/value-lists/Gemarkungen/import", content=b"label\nx\n")
    assert empty.status_code == 422 and "key" in empty.json()["detail"]


def test_a_contact_attribute_names_an_existing_active_contact(client, monkeypatch):
    """P108-S5 (ADR 0292): the id is looked up in contact-service; an inactive
    contact only stays where the record held it; unreachable is 503."""
    from object_type_service import contacts

    book = {"c1": {"display_name": "Erika", "active": True},
            "c9": {"display_name": "gelöschter Kontakt", "active": False}}  # fmt: skip

    async def lookup(ids):
        return {i: book[i] for i in ids if i in book}

    monkeypatch.setattr(contacts, "lookup", lookup)
    body = {
        "name": "Antrag",
        "applies_to": "document",
        "attributes": [{"name": "Antragsteller", "type": "contact"}],
    }
    type_id = client.post("/object-types", json=body).json()["id"]
    computed = {**body, "name": "Antrag2"}
    computed["attributes"] = [{"name": "A", "type": "contact", "computed": "'x'"}]
    assert client.post("/object-types", json=computed).status_code == 422

    def check(value, previous=None):
        request = {"name": "n", "attributes": {"Antragsteller": value}}
        if previous is not None:
            request["previous_attributes"] = {"Antragsteller": previous}
        return client.post(f"/object-types/{type_id}/validate", json=request)

    assert check("c1").json()["valid"] is True
    assert "gibt es nicht" in check("c2").json()["errors"][0]
    assert "nicht mehr aktiv" in check("c9").json()["errors"][0]
    assert check("c9", previous="c9").json()["valid"] is True
    assert check("c2", previous="c2").json()["valid"] is True  # deleted since

    async def down(ids):
        raise contacts.ContactsUnavailableError("Kontakte nicht prüfbar: down")

    monkeypatch.setattr(contacts, "lookup", down)
    assert check("c1").status_code == 503
