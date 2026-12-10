"""contact-service API (P108-S4, ADR 0292 Decision 2): rights, search,
merge, anonymise, delete, vCard import and export."""

import pytest
from contact_service.main import app
from fastapi.testclient import TestClient

# The principals conftest.py grants roles to.
EDITOR = "contact-service-tests-editor"
ADMIN = "contact-service-tests-admin"
READER = "contact-service-tests-reader"


def as_(principal):
    return {"X-DMS-Principal": principal}


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


PERSON = {
    "kind": "person",
    "title": "Dr.",
    "given_name": "Erika",
    "family_name": "Mustermann",
    "channels": [{"kind": "email", "value": "erika@musterstadt.example"}],
    "addresses": [{"kind": "work", "street": "Rathausplatz", "house_number": "1",
                   "postal_code": "12345", "city": "Musterstadt"}],
}  # fmt: skip


def _create(client, body=None, principal=EDITOR):
    response = client.post("/contacts", json=body or PERSON, headers=as_(principal))
    assert response.status_code == 201, response.text
    return response.json()


def test_rights_read_for_everyone_write_and_admin_by_role(client):
    assert client.get("/contacts").status_code == 401
    assert client.post("/contacts", json=PERSON, headers=as_(READER)).status_code == 403
    created = _create(client)
    assert created["display_name"] == "Dr. Erika Mustermann"
    assert client.get(f"/contacts/{created['id']}", headers=as_(READER)).status_code == 200
    reason = {"reason": "Löschantrag"}
    assert (
        client.post(f"/contacts/{created['id']}/anonymize", json=reason, headers=as_(EDITOR))
    ).status_code == 403


def test_search_by_name_email_city_and_organisation(client):
    organisation = _create(
        client, {"kind": "organisation", "organisation_name": "Stadt Musterstadt"}
    )
    person = _create(client, {**PERSON, "organisation_id": organisation["id"]})
    assert person["organisation_name"] == "Stadt Musterstadt"
    _create(client, {"kind": "person", "family_name": "Beispiel"})

    def found(**params):
        page = client.get("/contacts", params=params, headers=as_(READER)).json()
        return {c["display_name"] for c in page["items"]}

    assert found(q="erika musterstadt") == {"Dr. Erika Mustermann"}
    assert found(q="12345") == {"Dr. Erika Mustermann"}
    assert found(q="erika@musterstadt.example") == {"Dr. Erika Mustermann"}
    assert found(kind="organisation") == {"Stadt Musterstadt"}
    assert found(organisation_id=organisation["id"]) == {"Dr. Erika Mustermann"}
    bad = client.post("/contacts", json={"kind": "person"}, headers=as_(EDITOR))
    assert bad.status_code == 422 and "Vor- oder Nachnamen" in bad.json()["detail"]
    wrong_org = client.post(
        "/contacts", json={**PERSON, "organisation_id": person["id"]}, headers=as_(EDITOR)
    )
    assert wrong_org.status_code == 422


def test_update_merge_anonymise_and_delete(client):
    target = _create(client)
    duplicate = _create(
        client,
        {
            "kind": "person",
            "given_name": "Erika",
            "family_name": "Mustermann",
            "function": "Bauamtsleitung",
            "channels": [{"kind": "phone", "value": "+49 30 1"}],
        },
    )
    changed = client.patch(
        f"/contacts/{target['id']}", json={"note": "VIP"}, headers=as_(EDITOR)
    ).json()
    assert changed["note"] == "VIP"

    merged = client.post(
        f"/contacts/{target['id']}/merge",
        json={"source_ids": [duplicate["id"]]},
        headers=as_(ADMIN),
    ).json()
    assert merged["function"] == "Bauamtsleitung"
    assert {c["kind"] for c in merged["channels"]} == {"email", "phone"}
    source = client.get(f"/contacts/{duplicate['id']}", headers=as_(READER)).json()
    assert (source["active"], source["merged_into_id"]) == (False, target["id"])
    listed = client.get("/contacts", params={"q": "mustermann"}, headers=as_(READER)).json()
    assert [c["id"] for c in listed["items"]] == [target["id"]]

    anonymised = client.post(
        f"/contacts/{target['id']}/anonymize", json={"reason": "Löschantrag"}, headers=as_(ADMIN)
    ).json()
    assert anonymised["display_name"] == "gelöschter Kontakt"
    assert (anonymised["channels"], anonymised["addresses"], anonymised["given_name"]) == (
        [],
        [],
        "",
    )
    refused = client.patch(f"/contacts/{target['id']}", json={"note": "x"}, headers=as_(EDITOR))
    assert refused.status_code == 422

    assert (
        client.delete(f"/contacts/{duplicate['id']}", headers=as_(ADMIN))
    ).status_code == 422  # a reason is required
    assert (
        client.delete(
            f"/contacts/{duplicate['id']}", params={"reason": "Dublette"}, headers=as_(ADMIN)
        )
    ).status_code == 204
    assert client.get(f"/contacts/{duplicate['id']}", headers=as_(READER)).status_code == 404


VCARDS = (
    "BEGIN:VCARD\nVERSION:3.0\nN:Mustermann;Erika;;;\nFN:Erika Mustermann\n"
    "EMAIL:erika@musterstadt.example\nEND:VCARD\n"
    "BEGIN:VCARD\nVERSION:4.0\nN:Neu;Nina;;;\nFN:Nina Neu\nEMAIL:nina@neu.example\n"
    "ADR;TYPE=home:;;Hauptstraße 5;Neustadt;;54321;\nEND:VCARD\n"
    "BEGIN:VCARD\nVERSION:4.0\nNOTE:kaputt\nEND:VCARD\n"
)


def test_vcard_preview_import_and_export(client):
    existing = _create(client)
    preview = client.post(
        "/contacts/vcard/preview", content=VCARDS.encode(), headers=as_(EDITOR)
    ).json()["cards"]
    assert [c["duplicates"][0]["id"] if c["duplicates"] else None for c in preview[:2]] == [
        existing["id"],
        None,
    ]
    assert preview[2]["error"]
    assert client.get("/contacts", headers=as_(READER)).json()["total"] == 1  # nothing created

    result = client.post(
        "/contacts/vcard/import", content=VCARDS.encode(), headers=as_(EDITOR)
    ).json()
    assert (result["created"], result["skipped"], len(result["errors"])) == (1, 1, 1)
    nina = client.get(f"/contacts/{result['ids'][0]}", headers=as_(READER)).json()
    assert nina["addresses"][0]["city"] == "Neustadt" and nina["addresses"][0]["kind"] == "home"

    card = client.get(f"/contacts/{nina['id']}/vcard", headers=as_(READER))
    assert card.headers["content-type"].startswith("text/vcard")
    assert "FN:Nina Neu" in card.text and "EMAIL:nina@neu.example" in card.text
    both = client.post(
        "/contacts/vcard/export", json=[nina["id"], existing["id"]], headers=as_(READER)
    )
    assert both.text.count("BEGIN:VCARD") == 2

    many = "".join(
        f"BEGIN:VCARD\nVERSION:4.0\nN:Massen;Nr{i};;;\nFN:Nr{i} Massen\nEND:VCARD\n"
        for i in range(21)
    )
    assert (
        client.post("/contacts/vcard/import", content=many.encode(), headers=as_(EDITOR))
    ).status_code == 403  # a bulk import is the admin's
    bulk = client.post("/contacts/vcard/import", content=many.encode(), headers=as_(ADMIN)).json()
    assert bulk["created"] == 21


def test_review_lists_old_unchanged_contacts(client):
    from datetime import timedelta

    from contact_service.models import Contact
    from sqlalchemy import update

    old = _create(client)
    _create(client, {"kind": "person", "family_name": "Frisch"})

    async def age():
        async with app.state.session_factory() as session:
            await session.execute(
                update(Contact)
                .where(Contact.id == old["id"])
                .values(updated_at=Contact.updated_at - timedelta(days=800))
            )
            await session.commit()

    client.portal.call(age)
    assert client.get("/contacts/review", headers=as_(EDITOR)).status_code == 403
    listed = client.get("/contacts/review", headers=as_(ADMIN)).json()
    assert [c["id"] for c in listed] == [old["id"]]
