"""CMIS II (P105-S31, ADR 0287 Decision 3): object types as CMIS types,
attributes as properties on create, update, check-in and bulk update.
Against the running containers; the object types are made for the test
and deleted afterwards."""

import os
import uuid

import httpx
import pytest

CMIS_CONNECTOR_URL = os.environ.get("TEST_CMIS_CONNECTOR_URL", "http://localhost:8030")
OBJECT_TYPE_SERVICE_URL = os.environ.get("TEST_OBJECT_TYPE_SERVICE_URL", "http://localhost:8007")
PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
REPO = f"{CMIS_CONNECTOR_URL}/browser/default"
ROOT = f"{REPO}/root"
ADMIN = "cmis-connector-test-object-config-admin"


@pytest.fixture(scope="module")
def object_types():
    with httpx.Client(timeout=30.0) as client:
        roles = client.get(f"{PERMISSION_SERVICE_URL}/roles").json()
        role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-config")
        client.post(
            f"{PERMISSION_SERVICE_URL}/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": ADMIN,
                "role_id": role_id,
                "resource_id": "root",
            },
        )
        headers = {"X-DMS-Principal": ADMIN}
        suffix = uuid.uuid4().hex[:6]
        document_type = client.post(
            f"{OBJECT_TYPE_SERVICE_URL}/object-types",
            headers=headers,
            json={
                "name": f"CMIS-Probe Antrag {suffix}",
                "applies_to": "document",
                "attributes": [
                    {"name": "Aktenzeichen", "type": "string", "required": True},
                    {"name": "Betrag", "type": "decimal"},
                    {"name": "Anzahl", "type": "integer"},
                    {"name": "Frist", "type": "date"},
                    {"name": "Eilig", "type": "boolean"},
                    {"name": "Größe der Fläche", "type": "string"},
                ],
            },
        )
        assert document_type.status_code == 201, document_type.text
        folder_type = client.post(
            f"{OBJECT_TYPE_SERVICE_URL}/object-types",
            headers=headers,
            json={
                "name": f"CMIS-Probe Akte {suffix}",
                "applies_to": "folder",
                "attributes": [{"name": "Bereich", "type": "string"}],
            },
        )
        assert folder_type.status_code == 201, folder_type.text
        yield document_type.json(), folder_type.json()
        for created in (document_type.json(), folder_type.json()):
            client.delete(
                f"{OBJECT_TYPE_SERVICE_URL}/object-types/{created['id']}", headers=headers
            )


def _get(auth, url=ROOT, **params) -> httpx.Response:
    return httpx.get(url, auth=auth, params=params, timeout=30.0)


def _post(auth, url=ROOT, files=None, params=None, **data) -> httpx.Response:
    return httpx.post(url, auth=auth, params=params or {}, data=data, files=files, timeout=30.0)


def _properties(pairs: dict) -> dict:
    form = {}
    for index, (pid, value) in enumerate(pairs.items()):
        form[f"propertyId[{index}]"] = pid
        form[f"propertyValue[{index}]"] = value
    return form


def _create_folder(auth, type_id="cmis:folder", **props):
    return _post(
        auth,
        cmisaction="createFolder",
        **_properties(
            {"cmis:name": f"f-{uuid.uuid4().hex[:8]}", "cmis:objectTypeId": type_id, **props}
        ),
    )


def _create_document(auth, folder, type_id, **props):
    return _post(
        auth,
        params={"objectId": folder},
        files={"content": ("a.txt", b"Antrag", "text/plain")},
        cmisaction="createDocument",
        **_properties(
            {"cmis:name": f"d-{uuid.uuid4().hex[:8]}.txt", "cmis:objectTypeId": type_id, **props}
        ),
    )


def test_type_hierarchy_and_definitions(real_user, object_types):
    document_type, folder_type = object_types
    tid = f"ogdoc:{document_type['id']}"

    bases = _get(real_user, REPO, cmisselector="typeChildren").json()
    assert [t["id"] for t in bases["types"]] == ["cmis:document", "cmis:folder"]

    page = _get(
        real_user, REPO, cmisselector="typeChildren", typeId="cmis:document", maxItems=1
    ).json()
    assert len(page["types"]) == 1 and page["numItems"] >= 1
    assert "propertyDefinitions" not in page["types"][0]

    definition = _get(real_user, REPO, cmisselector="typeDefinition", typeId=tid).json()
    assert definition["parentId"] == "cmis:document" and definition["baseId"] == "cmis:document"
    assert definition["displayName"] == document_type["name"] and definition["versionable"] is True
    props = definition["propertyDefinitions"]
    assert props["ogdoc:Aktenzeichen"]["required"] is True
    assert props["ogdoc:Aktenzeichen"]["updatability"] == "readwrite"
    assert props["ogdoc:Frist"]["propertyType"] == "datetime"
    assert props["ogdoc:Betrag"]["propertyType"] == "decimal"
    assert props["ogdoc:Eilig"]["propertyType"] == "boolean"
    assert props["ogdoc:Groesse_der_Flaeche"]["displayName"] == "Größe der Fläche"
    assert props["ogdoc:Kennzeichen"]["updatability"] == "readonly"
    assert props["cmis:name"]["inherited"] is True
    assert props["cmis:objectTypeId"]["required"] is True
    assert props["cmis:objectId"]["required"] is False
    assert props["cmis:secondaryObjectTypeIds"]["cardinality"] == "multi"
    assert definition["contentStreamAllowed"] == "required"

    folder_def = _get(
        real_user, REPO, cmisselector="typeDefinition", typeId=f"ogdoc:{folder_type['id']}"
    ).json()
    assert folder_def["parentId"] == "cmis:folder"

    tree = _get(real_user, REPO, cmisselector="typeDescendants", depth=1).json()
    assert [n["type"]["id"] for n in tree] == ["cmis:document", "cmis:folder"]
    assert all(n["children"] == [] for n in tree)

    assert _get(real_user, REPO, cmisselector="typeDefinition", typeId="ogdoc:0").status_code == 404
    assert _get(real_user, REPO, cmisselector="typeDefinition", typeId="fremd:1").status_code == 404


def test_typed_create_update_check_in_and_bulk(real_user, object_types):
    document_type, folder_type = object_types
    doc_type = f"ogdoc:{document_type['id']}"

    folder = _create_folder(
        real_user, f"ogdoc:{folder_type['id']}", **{"ogdoc:Bereich": "Bauaufsicht"}
    )
    assert folder.status_code == 201, folder.text
    fprops = folder.json()["succinctProperties"]
    assert fprops["cmis:objectTypeId"] == f"ogdoc:{folder_type['id']}"
    assert fprops["ogdoc:Bereich"] == "Bauaufsicht"
    folder_id = fprops["cmis:objectId"]

    created = _create_document(
        real_user,
        folder_id,
        doc_type,
        **{
            "ogdoc:Aktenzeichen": "AZ-2026-17",
            "ogdoc:Betrag": "1250.50",
            "ogdoc:Anzahl": "3",
            "ogdoc:Frist": "1798761600000",
            "ogdoc:Eilig": "true",
        },
    )
    assert created.status_code == 201, created.text
    props = created.json()["succinctProperties"]
    assert props["cmis:objectTypeId"] == doc_type
    assert props["ogdoc:Aktenzeichen"] == "AZ-2026-17"
    assert props["ogdoc:Betrag"] == 1250.5 and props["ogdoc:Anzahl"] == 3
    assert props["ogdoc:Frist"] == 1798761600000 and props["ogdoc:Eilig"] is True
    doc_id = props["cmis:objectId"]

    updated = _post(
        real_user, cmisaction="update", objectId=doc_id, **_properties({"ogdoc:Anzahl": "7"})
    )
    assert updated.status_code == 200, updated.text
    after = updated.json()["succinctProperties"]
    assert after["ogdoc:Anzahl"] == 7 and after["ogdoc:Aktenzeichen"] == "AZ-2026-17"

    readonly = _post(
        real_user, cmisaction="update", objectId=doc_id, **_properties({"ogdoc:Kennzeichen": "X"})
    )
    assert readonly.status_code == 409 and readonly.json()["exception"] == "constraint"
    unknown = _post(
        real_user, cmisaction="update", objectId=doc_id, **_properties({"ogdoc:Gibtsnicht": "x"})
    )
    assert unknown.status_code == 400
    retype = _post(
        real_user,
        cmisaction="update",
        objectId=doc_id,
        **_properties({"cmis:objectTypeId": "cmis:document"}),
    )
    assert retype.status_code == 409
    bad_value = _post(
        real_user, cmisaction="update", objectId=doc_id, **_properties({"ogdoc:Anzahl": "viele"})
    )
    assert bad_value.status_code == 400

    assert _post(real_user, cmisaction="checkOut", objectId=doc_id).status_code == 201
    checked_in = _post(
        real_user, cmisaction="checkIn", objectId=doc_id, **_properties({"ogdoc:Eilig": "false"})
    )
    assert checked_in.status_code == 201, checked_in.text
    assert checked_in.json()["succinctProperties"]["ogdoc:Eilig"] is False
    assert checked_in.json()["succinctProperties"]["cmis:versionLabel"] == "2"

    second = _create_document(
        real_user, folder_id, doc_type, **{"ogdoc:Aktenzeichen": "AZ-2026-18"}
    )
    second_id = second.json()["succinctProperties"]["cmis:objectId"]
    bulk = _post(
        real_user,
        REPO,
        cmisaction="bulkUpdate",
        **{"objectId[0]": doc_id, "objectId[1]": second_id},
        **_properties({"ogdoc:Betrag": "99"}),
    )
    assert bulk.status_code == 200, bulk.text
    assert {r["id"] for r in bulk.json()} == {doc_id, second_id}
    for oid in (doc_id, second_id):
        assert (
            _get(real_user, objectId=oid, cmisselector="object").json()["succinctProperties"][
                "ogdoc:Betrag"
            ]
            == 99
        )


def test_type_rules(real_user, object_types):
    document_type, folder_type = object_types
    folder_id = _create_folder(real_user).json()["succinctProperties"]["cmis:objectId"]
    wrong_base = _create_document(real_user, folder_id, f"ogdoc:{folder_type['id']}")
    assert wrong_base.status_code == 409 and wrong_base.json()["exception"] == "constraint"
    untyped_with_attributes = _create_document(
        real_user, folder_id, "cmis:document", **{"ogdoc:Aktenzeichen": "x"}
    )
    assert untyped_with_attributes.status_code == 400
    missing_required = _create_document(real_user, folder_id, f"ogdoc:{document_type['id']}")
    assert missing_required.status_code == 409, missing_required.text
    assert missing_required.json()["exception"] == "constraint"
