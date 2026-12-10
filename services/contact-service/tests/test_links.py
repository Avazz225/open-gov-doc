"""Links of contacts to documents, files and cases (P108-S5, ADR 0292):
the object's own right decides, a linked contact can't be deleted, a merge
moves links, the review leaves linked contacts out, and other services read
names through the internal endpoints."""

import pytest
from contact_service.main import app
from fastapi.testclient import TestClient

EDITOR = "contact-service-tests-editor"
ADMIN = "contact-service-tests-admin"
USER = "contact-service-tests-reader"


def as_(principal):
    return {"X-DMS-Principal": principal}


@pytest.fixture
def client(monkeypatch):
    with TestClient(app) as c:
        # The objects' rights: USER may write doc-1 and read doc-2 only.
        rights = {
            ("doc-1", "write"): True,
            ("doc-1", "read"): True,
            ("doc-2", "read"): True,
        }

        async def check(*, principal_id, resource_id, permission, access_type="read"):
            if principal_id in (EDITOR, ADMIN):
                return True
            return rights.get((resource_id, access_type), False)

        async def check_batch(*, principal_id, permission, access_type="read", resource_ids):
            return {
                r: await check(
                    principal_id=principal_id,
                    resource_id=r,
                    permission=permission,
                    access_type=access_type,
                )
                for r in resource_ids
            }

        monkeypatch.setattr(app.state.permission_client, "check", check)
        monkeypatch.setattr(app.state.permission_client, "check_batch", check_batch)
        yield c


def _contact(client, family_name="Mustermann", **extra):
    response = client.post(
        "/contacts",
        json={"kind": "person", "given_name": "Erika", "family_name": family_name, **extra},
        headers=as_(EDITOR),
    )
    assert response.status_code == 201, response.text
    return response.json()


def _link(client, contact_id, target_id="doc-1", role="sender", principal=USER, **extra):
    return client.post(
        "/links",
        json={"contact_id": contact_id, "target_kind": "document", "target_id": target_id,
              "role": role, **extra},
        headers=as_(principal),
    )  # fmt: skip


def test_the_objects_right_decides(client):
    contact = _contact(client)
    created = _link(client, contact["id"], role_label=" Antragstellerin ")
    assert created.status_code == 201, created.text
    assert created.json()["role_label"] == "Antragstellerin"
    assert _link(client, contact["id"]).status_code == 422  # same role twice
    assert _link(client, contact["id"], target_id="doc-2").status_code == 403  # read only

    listed = client.get(
        "/links", params={"target_kind": "document", "target_id": "doc-1"}, headers=as_(USER)
    ).json()
    assert [(link["role"], link["contact"]["display_name"]) for link in listed] == [
        ("sender", "Erika Mustermann")
    ]
    hidden = client.get(
        "/links", params={"target_kind": "document", "target_id": "doc-3"}, headers=as_(USER)
    )
    assert hidden.status_code == 403
    assert client.delete(f"/links/{created.json()['id']}", headers=as_(USER)).status_code == 204


def test_a_linked_contact_is_anonymised_not_deleted(client):
    contact = _contact(client)
    _link(client, contact["id"])
    _link(client, contact["id"], target_id="doc-3", role="recipient", principal=EDITOR)
    # Where it is used - only what the caller may read.
    used = client.get(f"/contacts/{contact['id']}/links", headers=as_(USER)).json()
    assert [link["target_id"] for link in used] == ["doc-1"]
    refused = client.delete(
        f"/contacts/{contact['id']}", params={"reason": "Löschantrag"}, headers=as_(ADMIN)
    )
    assert refused.status_code == 409 and "2-mal verknüpft" in refused.json()["detail"]
    client.post(
        f"/contacts/{contact['id']}/anonymize", json={"reason": "Löschantrag"}, headers=as_(ADMIN)
    )
    still = client.get(
        "/links", params={"target_kind": "document", "target_id": "doc-1"}, headers=as_(USER)
    ).json()
    assert still[0]["contact"]["display_name"] == "gelöschter Kontakt"
    again = _link(client, contact["id"], target_id="doc-1", role="participant")
    assert again.status_code == 422  # an anonymised contact isn't linked anew


def test_merge_moves_links_and_review_leaves_linked_ones_out(client):
    from datetime import timedelta

    from contact_service.models import Contact
    from sqlalchemy import update

    target = _contact(client)
    duplicate = _contact(client, family_name="Musterfrau")
    _link(client, duplicate["id"])  # moves
    _link(client, target["id"])  # same document, role: the duplicate's copy is dropped
    _link(client, duplicate["id"], role="recipient")  # moves
    merged = client.post(
        f"/contacts/{target['id']}/merge",
        json={"source_ids": [duplicate["id"]]},
        headers=as_(ADMIN),
    )
    assert merged.status_code == 200, merged.text
    roles = sorted(
        link["role"]
        for link in client.get(
            "/links", params={"target_kind": "document", "target_id": "doc-1"}, headers=as_(USER)
        ).json()
    )
    assert roles == ["recipient", "sender"]
    assert _link(client, duplicate["id"], role="participant").status_code == 422  # merged away

    lonely = _contact(client, family_name="Alleinstehend")

    async def age():
        async with app.state.session_factory() as session:
            await session.execute(
                update(Contact).values(updated_at=Contact.updated_at - timedelta(days=800))
            )
            await session.commit()

    client.portal.call(age)
    review = client.get("/contacts/review", headers=as_(ADMIN)).json()
    assert [c["id"] for c in review] == [lonely["id"]]


def test_internal_endpoints_are_for_services(client):
    contact = _contact(client)
    _link(client, contact["id"])
    body = {"ids": [contact["id"], "unknown"]}
    assert client.post("/internal/contacts/lookup", json=body, headers=as_(USER)).status_code == 403
    found = client.post(
        "/internal/contacts/lookup", json=body, headers=as_("object-type-service")
    ).json()
    assert found == {contact["id"]: {"display_name": "Erika Mustermann", "active": True}}
    names = client.post(
        "/internal/links/names",
        json={"target_kind": "document", "target_ids": ["doc-1", "doc-9"]},
        headers=as_("search-service"),
    ).json()
    assert names == {"doc-1": ["Erika Mustermann"]}
    targets = client.get(
        f"/internal/contacts/{contact['id']}/targets", headers=as_("search-service")
    ).json()
    assert targets == [{"target_kind": "document", "target_id": "doc-1"}]


def test_export_and_import_of_linked_contacts(client):
    """P108-S5b: the whole contacts of a record for an xdomea export, and
    contacts received with an imported record matched or created, then
    linked."""
    contact = _contact(client, channels=[{"kind": "email", "value": "erika@example.org"}])
    _link(client, contact["id"], role="participant", role_label="Gutachterin")
    body = {"target_kind": "document", "target_ids": ["doc-1", "doc-9"]}
    assert client.post("/internal/links/contacts", json=body, headers=as_(USER)).status_code == 403
    exported = client.post(
        "/internal/links/contacts", json=body, headers=as_("archival-service")
    ).json()
    assert list(exported) == ["doc-1"]
    [entry] = exported["doc-1"]
    assert (entry["role"], entry["role_label"]) == ("participant", "Gutachterin")
    assert entry["contact"]["channels"][0]["value"] == "erika@example.org"

    entries = [
        {  # same e-mail address: matched, not created again
            "role": "sender",
            "contact": {
                "kind": "person",
                "family_name": "Mustermann",
                "channels": [{"kind": "email", "value": "erika@example.org"}],
            },
        },
        {"role": "recipient", "contact": {"kind": "organisation", "organisation_name": "Bauamt"}},
        {"role": "recipient", "contact": {"kind": "person"}},  # no name: an error
    ]
    payload = {"target_kind": "folder", "target_id": "f-1", "actor": USER, "entries": entries}
    refused = client.post("/internal/links/import", json=payload, headers=as_(USER))
    assert refused.status_code == 403
    imported = client.post("/internal/links/import", json=payload, headers=as_("import-service"))
    assert imported.status_code == 200, imported.text
    result = imported.json()
    assert (result["created"], result["matched"], result["linked"]) == (1, 1, 2)
    assert len(result["errors"]) == 1 and result["errors"][0].startswith("Kontakt 3")
    # Importing the same record again links nothing twice.
    again = client.post(
        "/internal/links/import", json=payload, headers=as_("import-service")
    ).json()
    assert (again["created"], again["matched"], again["linked"]) == (0, 2, 2)
    linked = client.get(
        "/links", params={"target_kind": "folder", "target_id": "f-1"}, headers=as_(EDITOR)
    ).json()
    assert sorted((link["role"], link["contact"]["display_name"]) for link in linked) == [
        ("recipient", "Bauamt"),
        ("sender", "Erika Mustermann"),
    ]
