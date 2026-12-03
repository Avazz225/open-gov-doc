import httpx
import pytest
from fastapi.testclient import TestClient
from folder_service.main import app
from folder_service.settings import Settings

OBJECT_TYPE_SERVICE_URL = Settings().object_type_service_base_url
# Muss mit conftest.py::OBJECT_CONFIG_ADMIN_PRINCIPAL_ID übereinstimmen (dort
# per `_grant_object_config_permission_for_test_setup`-Fixture berechtigt) -
# kein Cross-File-Import von Test-Konstanten, gleiche Projektkonvention wie
# andernorts. Post-Roadmap Phase 38 Session 3: `object-type-service`'s
# `POST`/`DELETE /object-types` now require `admin.object_config` too.
OBJECT_CONFIG_ADMIN_HEADERS = {"X-DMS-Principal": "folder-service-test-object-config-admin"}


@pytest.fixture
def client():
    """Post-Roadmap Phase 38 Session 4 (ADR 0149): default `X-DMS-Principal`,
    same pattern as `test_api.py`'s `client` fixture - core folder CRUD now
    requires a valid principal."""
    with TestClient(app, headers={"X-DMS-Principal": "folder-service-tests"}) as c:
        yield c


@pytest.fixture
def object_type_id():
    with httpx.Client(
        base_url=OBJECT_TYPE_SERVICE_URL, timeout=10.0, headers=OBJECT_CONFIG_ADMIN_HEADERS
    ) as oc:
        response = oc.post(
            "/object-types",
            json={
                "name": "Projektordner",
                "applies_to": "folder",
                "attributes": [{"name": "Projektnummer", "type": "string", "required": True}],
            },
        )
        response.raise_for_status()
        type_id = response.json()["id"]
        yield type_id
        oc.delete(f"/object-types/{type_id}")


def test_create_folder_with_invalid_attributes_is_rejected(client, object_type_id):
    response = client.post(
        "/folders",
        json={"name": "Projekt X", "created_by": "alice", "object_type_id": object_type_id},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 400
    assert "Projektnummer" in str(response.json()["detail"])


def test_create_folder_with_valid_attributes_succeeds(client, object_type_id):
    response = client.post(
        "/folders",
        json={
            "name": "Projekt X",
            "created_by": "alice",
            "object_type_id": object_type_id,
            "attributes": {"Projektnummer": "P-001"},
        },
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201


def test_update_folder_attributes_without_move_is_validated(client, object_type_id):
    """Bugfix (P14-S12): eine reine Attributänderung ohne Verschiebung muss
    exakt wie eine Neuanlage gegen den Objekttyp validiert werden - vorher
    griff die Prüfung nur bei einer tatsächlichen Verschiebung (`is_move`)."""
    folder = client.post(
        "/folders",
        json={
            "name": "Projekt X",
            "created_by": "alice",
            "object_type_id": object_type_id,
            "attributes": {"Projektnummer": "P-001"},
        },
        headers={"X-DMS-Principal": "alice"},
    ).json()

    response = client.patch(f"/folders/{folder['id']}", json={"attributes": {}})

    assert response.status_code == 400
    assert "Projektnummer" in str(response.json()["detail"])


def test_update_folder_attributes_without_move_accepts_valid_attributes(client, object_type_id):
    folder = client.post(
        "/folders",
        json={
            "name": "Projekt X",
            "created_by": "alice",
            "object_type_id": object_type_id,
            "attributes": {"Projektnummer": "P-001"},
        },
        headers={"X-DMS-Principal": "alice"},
    ).json()

    response = client.patch(
        f"/folders/{folder['id']}", json={"attributes": {"Projektnummer": "P-002"}}
    )

    assert response.status_code == 200
    assert response.json()["attributes"] == {"Projektnummer": "P-002"}


def test_update_folder_name_only_without_move_is_still_validated_against_existing_attributes(
    client, object_type_id
):
    """Ein reines Umbenennen ohne mitgeschickte `attributes` darf die
    bestehenden, bereits gespeicherten Attribute nicht unter den Tisch fallen
    lassen - die Validierung muss gegen `current.attributes` laufen, wenn
    `payload.attributes` nicht gesetzt ist (siehe document-service-Analogie)."""
    folder = client.post(
        "/folders",
        json={
            "name": "Projekt X",
            "created_by": "alice",
            "object_type_id": object_type_id,
            "attributes": {"Projektnummer": "P-001"},
        },
        headers={"X-DMS-Principal": "alice"},
    ).json()

    response = client.patch(f"/folders/{folder['id']}", json={"name": "Projekt Y"})

    assert response.status_code == 200
    assert response.json()["name"] == "Projekt Y"


def test_update_folder_without_object_type_is_unaffected(client):
    folder = client.post(
        "/folders",
        json={"name": "Untypisiert", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()

    response = client.patch(f"/folders/{folder['id']}", json={"attributes": {"anything": "goes"}})

    assert response.status_code == 200


@pytest.fixture
def top_level_type_id():
    with httpx.Client(
        base_url=OBJECT_TYPE_SERVICE_URL, timeout=10.0, headers=OBJECT_CONFIG_ADMIN_HEADERS
    ) as oc:
        response = oc.post(
            "/object-types",
            json={
                "name": "meinTopLevelOrd",
                "applies_to": "folder",
                "allowed_parent_types": ["$ROOT"],
            },
        )
        response.raise_for_status()
        type_id = response.json()["id"]
        yield type_id
        oc.delete(f"/object-types/{type_id}")


@pytest.fixture
def second_level_type_id(top_level_type_id):
    with httpx.Client(
        base_url=OBJECT_TYPE_SERVICE_URL, timeout=10.0, headers=OBJECT_CONFIG_ADMIN_HEADERS
    ) as oc:
        response = oc.post(
            "/object-types",
            json={
                "name": "meinSecondLevelOrd",
                "applies_to": "folder",
                "allowed_parent_types": ["meinTopLevelOrd"],
            },
        )
        response.raise_for_status()
        type_id = response.json()["id"]
        yield type_id
        oc.delete(f"/object-types/{type_id}")


def test_create_folder_with_root_only_type_at_root_succeeds(client, top_level_type_id):
    response = client.post(
        "/folders",
        json={"name": "Top", "created_by": "alice", "object_type_id": top_level_type_id},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201


def test_create_folder_with_root_only_type_under_another_folder_is_rejected(
    client, top_level_type_id
):
    other = client.post(
        "/folders",
        json={"name": "Anderer", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    response = client.post(
        "/folders",
        json={
            "name": "Top",
            "created_by": "alice",
            "object_type_id": top_level_type_id,
            "parent_id": other["id"],
        },
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 400
    assert "Elternordner" in str(response.json()["detail"])


def test_create_folder_under_correct_parent_class_succeeds(
    client, top_level_type_id, second_level_type_id
):
    top = client.post(
        "/folders",
        json={"name": "Top", "created_by": "alice", "object_type_id": top_level_type_id},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    response = client.post(
        "/folders",
        json={
            "name": "Second",
            "created_by": "alice",
            "object_type_id": second_level_type_id,
            "parent_id": top["id"],
        },
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201


def test_create_folder_under_wrong_parent_class_is_rejected(client, second_level_type_id):
    wrong_parent = client.post(
        "/folders",
        json={"name": "Falsch", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    response = client.post(
        "/folders",
        json={
            "name": "Second",
            "created_by": "alice",
            "object_type_id": second_level_type_id,
            "parent_id": wrong_parent["id"],
        },
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 400


def test_move_folder_to_disallowed_parent_is_rejected(
    client, top_level_type_id, second_level_type_id
):
    top = client.post(
        "/folders",
        json={"name": "Top", "created_by": "alice", "object_type_id": top_level_type_id},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    second = client.post(
        "/folders",
        json={
            "name": "Second",
            "created_by": "alice",
            "object_type_id": second_level_type_id,
            "parent_id": top["id"],
        },
        headers={"X-DMS-Principal": "alice"},
    ).json()
    other_top = client.post(
        "/folders",
        json={"name": "AndererTop", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    ).json()

    response = client.patch(f"/folders/{second['id']}", json={"parent_id": other_top["id"]})
    assert response.status_code == 400


def test_move_folder_to_allowed_parent_succeeds(client, top_level_type_id, second_level_type_id):
    top1 = client.post(
        "/folders",
        json={"name": "Top1", "created_by": "alice", "object_type_id": top_level_type_id},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    top2 = client.post(
        "/folders",
        json={"name": "Top2", "created_by": "alice", "object_type_id": top_level_type_id},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    second = client.post(
        "/folders",
        json={
            "name": "Second",
            "created_by": "alice",
            "object_type_id": second_level_type_id,
            "parent_id": top1["id"],
        },
        headers={"X-DMS-Principal": "alice"},
    ).json()

    response = client.patch(f"/folders/{second['id']}", json={"parent_id": top2["id"]})
    assert response.status_code == 200
    assert response.json()["parent_id"] == top2["id"]


def test_folder_without_object_type_is_unaffected_by_parent_constraints(client):
    response = client.post(
        "/folders",
        json={"name": "Untypisiert", "created_by": "alice"},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201


# Phase 79 Session 1 - closes ADR 0056's own documented "Structure templates
# check neither required attributes nor parent-child object-type nesting
# rules when applying" gap (the nesting half only, see that ADR's own
# "Rationale" for why required-attribute checks stay deliberately deferred).


def test_apply_folder_template_with_root_only_type_succeeds_at_root(client, top_level_type_id):
    """Positive-path regression: the new nesting check at apply time must
    not reject a structurally VALID placement."""
    source = client.post(
        "/folders",
        json={"name": "Vorlagequelle", "created_by": "alice", "object_type_id": top_level_type_id},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    template = client.post(
        "/folder-templates",
        json={
            "source_folder_id": source["id"],
            "name": "Vorlage-Root",
            "description": None,
            "created_by": "alice",
        },
        headers={"X-DMS-Principal": "folder-service-test-object-config-admin"},
    ).json()

    response = client.post(
        f"/folder-templates/{template['id']}/apply",
        json={"target_parent_id": "root", "created_by": "bob"},
        headers={"X-DMS-Principal": "bob"},
    )

    assert response.status_code == 200


def test_apply_folder_template_rejects_invalid_nesting(
    client, top_level_type_id, second_level_type_id
):
    """A `second_level_type_id`-typed node (only allowed under
    `meinTopLevelOrd`) captured as a template and then applied directly
    under `root` must now be rejected with `400`, matching what
    `POST /folders` already rejects for the identical placement
    (`test_create_folder_under_wrong_parent_class_is_rejected` above) -
    before this fix, `apply_template` bypassed this check entirely and
    would have silently created a structurally invalid folder."""
    top = client.post(
        "/folders",
        json={"name": "Top", "created_by": "alice", "object_type_id": top_level_type_id},
        headers={"X-DMS-Principal": "alice"},
    ).json()
    second = client.post(
        "/folders",
        json={
            "name": "Second",
            "created_by": "alice",
            "object_type_id": second_level_type_id,
            "parent_id": top["id"],
        },
        headers={"X-DMS-Principal": "alice"},
    ).json()
    template = client.post(
        "/folder-templates",
        json={
            "source_folder_id": second["id"],
            "name": "Vorlage-Second",
            "description": None,
            "created_by": "alice",
        },
        headers={"X-DMS-Principal": "folder-service-test-object-config-admin"},
    ).json()

    response = client.post(
        f"/folder-templates/{template['id']}/apply",
        json={"target_parent_id": "root", "created_by": "bob"},
        headers={"X-DMS-Principal": "bob"},
    )

    assert response.status_code == 400
    detail = str(response.json()["detail"])
    assert "Second" in detail
    assert "meinTopLevelOrd" in detail

    # No partial application - since the invalid node was the template's own
    # root, nothing at all should have been created under "root" from this.
    root_children = client.get("/folders/root/children").json()
    assert "Second" not in [c["name"] for c in root_children]


@pytest.fixture
def reference_type_id():
    """P64-S1 (4.5): a fresh folder object type with one non-required
    `type: "reference"` attribute pointing at `reference_target: "folder"` -
    symmetric to `document-service.tests.test_api._reference_object_type_id`."""
    with httpx.Client(
        base_url=OBJECT_TYPE_SERVICE_URL, timeout=10.0, headers=OBJECT_CONFIG_ADMIN_HEADERS
    ) as oc:
        response = oc.post(
            "/object-types",
            json={
                "name": "Referenzordner",
                "applies_to": "folder",
                "attributes": [
                    {"name": "Verweis", "type": "reference", "reference_target": "folder"}
                ],
            },
        )
        response.raise_for_status()
        type_id = response.json()["id"]
        yield type_id
        oc.delete(f"/object-types/{type_id}")


def test_create_folder_rejects_a_reference_attribute_pointing_at_a_nonexistent_folder(
    client, reference_type_id
):
    response = client.post(
        "/folders",
        json={
            "name": "Mit Verweis",
            "created_by": "alice",
            "object_type_id": reference_type_id,
            "attributes": {"Verweis": "00000000-0000-0000-0000-000000000000"},
        },
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 422


def test_create_folder_accepts_a_reference_attribute_pointing_at_an_existing_folder(
    client, reference_type_id
):
    # "root" (settings.ROOT_FOLDER_ID) is a real, always-seeded row.
    response = client.post(
        "/folders",
        json={
            "name": "Mit Verweis",
            "created_by": "alice",
            "object_type_id": reference_type_id,
            "attributes": {"Verweis": "root"},
        },
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201
    assert response.json()["attributes"]["Verweis"] == "root"


def test_update_folder_rejects_a_reference_attribute_pointing_at_a_nonexistent_folder(
    client, reference_type_id
):
    folder = client.post(
        "/folders",
        json={
            "name": "Mit Verweis",
            "created_by": "alice",
            "object_type_id": reference_type_id,
            "attributes": {"Verweis": "root"},
        },
        headers={"X-DMS-Principal": "alice"},
    ).json()

    response = client.patch(
        f"/folders/{folder['id']}",
        json={"attributes": {"Verweis": "00000000-0000-0000-0000-000000000000"}},
    )
    assert response.status_code == 422


def test_computed_folder_attributes_are_stored_as_computed(client):
    """P102-S4 (ADR 0276): a folder's computed attribute is set by the server
    on create and update, whatever the client sent for it."""
    with httpx.Client(
        base_url=OBJECT_TYPE_SERVICE_URL, timeout=10.0, headers=OBJECT_CONFIG_ADMIN_HEADERS
    ) as oc:
        type_id = oc.post(
            "/object-types",
            json={
                "name": "Bauakte-berechnet",
                "applies_to": "folder",
                "attributes": [
                    {"name": "Bezirk", "type": "string"},
                    {"name": "Nummer", "type": "integer"},
                    {
                        "name": "Aktenzeichen",
                        "type": "string",
                        "computed": 'upper(Bezirk) + "-" + pad(Nummer, 5)',
                    },
                ],
            },
        ).json()["id"]
        try:
            created = client.post(
                "/folders",
                json={
                    "name": "Bauakte Nord",
                    "created_by": "alice",
                    "object_type_id": type_id,
                    "attributes": {"Bezirk": "nord", "Nummer": 42, "Aktenzeichen": "gefälscht"},
                },
                headers={"X-DMS-Principal": "alice"},
            )
            assert created.status_code == 201, created.text
            assert created.json()["attributes"]["Aktenzeichen"] == "NORD-00042"
            updated = client.patch(
                f"/folders/{created.json()['id']}",
                json={"attributes": {"Bezirk": "süd", "Nummer": 7}},
                headers={"X-DMS-Principal": "alice"},
            )
            assert updated.status_code == 200, updated.text
            assert updated.json()["attributes"]["Aktenzeichen"] == "SÜD-00007"
        finally:
            oc.delete(f"/object-types/{type_id}")


def test_area_and_subtree_ids_for_storage_quotas(client):
    """P102-S7 (ADR 0278): document-service asks which filing area a folder
    belongs to and which folders an area spans (trashed ones included).
    Services only."""
    headers = {"X-DMS-Principal": "alice"}
    area = client.post(
        "/folders", json={"name": "Bereich", "created_by": "alice"}, headers=headers
    ).json()
    child = client.post(
        "/folders",
        json={"name": "Unter", "parent_id": area["id"], "created_by": "alice"},
        headers=headers,
    ).json()
    grandchild = client.post(
        "/folders",
        json={"name": "Tiefer", "parent_id": child["id"], "created_by": "alice"},
        headers=headers,
    ).json()
    client.post(f"/folders/{grandchild['id']}/trash", json={}, headers=headers)

    service = {"X-DMS-Principal": "document-service"}
    assert client.get(f"/folders/{child['id']}/area", headers=headers).status_code == 403
    assert client.get(f"/folders/{child['id']}/area", headers=service).json() == {
        "area_id": area["id"],
        "area_name": "Bereich",
    }
    ids = client.get(f"/folders/{area['id']}/subtree-ids", headers=service).json()["ids"]
    assert set(ids) == {area["id"], child["id"], grandchild["id"]}
    assert client.get("/folders/nope/area", headers=service).status_code == 404


def test_folder_meta_for_webhook_scopes(client):
    """P105-S33: integration-service reads a folder's parent and type to match
    webhook scopes, without a permission check of its own. Services only."""
    headers = {"X-DMS-Principal": "alice"}
    parent = client.post(
        "/folders", json={"name": "Meta-Eltern", "created_by": "alice"}, headers=headers
    ).json()
    child = client.post(
        "/folders",
        json={"name": "Meta-Kind", "parent_id": parent["id"], "created_by": "alice"},
        headers=headers,
    ).json()
    service = {"X-DMS-Principal": "integration-service"}
    assert client.get(f"/folders/{child['id']}/meta", headers=headers).status_code == 403
    meta = client.get(f"/folders/{child['id']}/meta", headers=service).json()
    assert meta == {
        "id": child["id"],
        "parent_id": parent["id"],
        "object_type_id": None,
        "deleted": False,
    }
    client.post(f"/folders/{child['id']}/trash", json={}, headers=headers)
    assert client.get(f"/folders/{child['id']}/meta", headers=service).json()["deleted"] is True
    assert client.get("/folders/nope/meta", headers=service).status_code == 404
