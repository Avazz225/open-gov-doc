"""Guests of other tenants (P105-S48, ADR 0288 Decision 5): outside
"everyone", only „Lesen"/„Bearbeiten" on folders and cases, never the root,
never an admin role, no group."""

import pytest
from fastapi.testclient import TestClient
from permission_service import repository
from permission_service.main import app
from permission_service.models import ResourceNode
from permission_service.settings import ROOT_RESOURCE_ID


async def _node(session, resource_id, resource_type="folder"):
    session.add(
        ResourceNode(
            resource_id=resource_id,
            parent_id=ROOT_RESOURCE_ID,
            inherit=True,
            resource_type=resource_type,
        )
    )
    await session.flush()


async def test_a_guest_holds_only_what_was_shared(session):
    await repository.ensure_everyone_role(session)
    await _node(session, "akte-geteilt")
    await _node(session, "akte-intern")
    await _node(session, "vorgang-1", "case")
    reader = await repository.create_role(session, "Lesen", "", ["folder.read", "document.read"])
    editor = await repository.create_role(
        session, "Bearbeiten", "", ["folder.read", "document.read", "folder.write"]
    )
    admin = await repository.create_role(session, "Fachadmin", "", ["admin.user_management"])
    group = await repository.create_group(session, "Bauamt", "")

    assert await repository.set_guest_principal(session, "bert", "t3", "Bert (t3)")
    assert not await repository.set_guest_principal(session, "bert", "t3", "Bert (t3)")

    await repository.create_role_assignment(
        session, principal_type="user", principal_id="bert", role_id=editor.id,
        resource_id="akte-geteilt",
    )  # fmt: skip
    await repository.create_role_assignment(
        session, principal_type="user", principal_id="bert", role_id=reader.id,
        resource_id="vorgang-1",
    )  # fmt: skip
    shared = await repository.get_effective_permissions(session, "bert", "akte-geteilt")
    inside = await repository.get_effective_permissions(session, "bert", "akte-intern")
    assert "folder.write" in shared.permissions
    assert inside.permissions == []  # no "everyone"
    memberships = await repository.principal_memberships(session, "bert")
    assert repository.EVERYONE_ROLE_NAME not in memberships["roles"]

    for role, resource in ((admin, "akte-geteilt"), (reader, ROOT_RESOURCE_ID)):
        with pytest.raises(repository.GuestRestrictionError):
            await repository.create_role_assignment(
                session, principal_type="user", principal_id="bert", role_id=role.id,
                resource_id=resource,
            )  # fmt: skip
    with pytest.raises(repository.GuestRestrictionError):
        await repository.add_group_member(session, group.id, "bert")

    # A person of this tenant is unaffected.
    await repository.create_role_assignment(
        session, principal_type="user", principal_id="anna", role_id=admin.id,
        resource_id=ROOT_RESOURCE_ID,
    )  # fmt: skip

    assert await repository.remove_guest_principal(session, "bert")
    again = await repository.get_effective_permissions(session, "bert", "akte-intern")
    assert "folder.write" in again.permissions  # back in "everyone"


async def test_a_group_member_cant_become_a_guest(session):
    group = await repository.create_group(session, "Kämmerei", "")
    await repository.add_group_member(session, group.id, "carla")
    with pytest.raises(repository.GuestRestrictionError):
        await repository.set_guest_principal(session, "carla", "t3", "Carla")
    await repository.set_machine_principal(session, "sa-1", "Bauamt")
    with pytest.raises(repository.GuestRestrictionError):
        await repository.set_guest_principal(session, "sa-1", "t3", "Maschine")


def test_guest_endpoints_are_for_auth_service_or_user_management():
    with TestClient(app) as client:
        nobody = {"X-DMS-Principal": "nobody"}
        assert (
            client.put(
                "/guest-principals/bert", json={"home_tenant": "t3"}, headers=nobody
            ).status_code
            == 403
        )
        service = {"X-DMS-Principal": "auth-service", "X-DMS-On-Behalf-Of": "anna"}
        assert (
            client.put(
                "/guest-principals/bert",
                json={"home_tenant": "t3", "label": "Bert"},
                headers=service,
            ).status_code
            == 204
        )
        listed = client.get("/guest-principals", headers=service).json()
        assert [(g["principal_id"], g["home_tenant"]) for g in listed] == [("bert", "t3")]
        assert client.delete("/guest-principals/bert", headers=service).status_code == 204


async def test_guest_groups_follow_the_guest_rules(session):
    """P105-S49: a share with a group of another tenant."""
    await repository.ensure_everyone_role(session)
    await _node(session, "akte-bau")
    reader = await repository.create_role(session, "Lesen", "", ["folder.read"])
    admin = await repository.create_role(session, "Fachadmin", "", ["admin.user_management"])
    group = await repository.ensure_guest_group(session, "/t3/Bauamt", "Bauamt (t3)")
    assert (await repository.ensure_guest_group(session, "/t3/Bauamt", "x")).id == group.id

    await repository.create_role_assignment(
        session, principal_type="group", principal_id=group.id, role_id=reader.id,
        resource_id="akte-bau",
    )  # fmt: skip
    for role, resource in ((admin, "akte-bau"), (reader, ROOT_RESOURCE_ID)):
        with pytest.raises(repository.GuestRestrictionError):
            await repository.create_role_assignment(
                session, principal_type="group", principal_id=group.id, role_id=role.id,
                resource_id=resource,
            )  # fmt: skip
    # Nobody joins a guest group by hand, and only guests are put in.
    with pytest.raises(repository.DirectoryGroupReadOnlyError):
        await repository.add_group_member(session, group.id, "anna")
    with pytest.raises(repository.GuestRestrictionError):
        await repository.set_guest_groups(session, "anna", [group.id])

    await repository.set_guest_principal(session, "bert", "t3", "Bert")
    await repository.set_guest_groups(session, "bert", [group.id])
    shared = await repository.get_effective_permissions(session, "bert", "akte-bau")
    assert shared.permissions == ["folder.read"]
    # Re-marking an existing guest with guest-group memberships is fine.
    await repository.set_guest_principal(session, "bert", "t3", "Bert")
    await repository.set_guest_groups(session, "bert", [])
    gone = await repository.get_effective_permissions(session, "bert", "akte-bau")
    assert gone.permissions == []

    await repository.set_guest_groups(session, "bert", [group.id])
    await repository.remove_guest_principal(session, "bert")  # admitted to the tenant
    with pytest.raises(repository.GuestRestrictionError):
        await repository.set_guest_groups(session, "bert", [group.id])
    assert await repository.remove_guest_group(session, group.id)
    assert not await repository.remove_guest_group(session, group.id)


async def test_full_access_brings_the_right_to_share(session):
    """P105-S49: `folder.share` in „Vollzugriff", also on a running installation."""
    assert "folder.share" in dict((n, p) for n, _, p in repository.ACCESS_ROLES)["Vollzugriff"]
    await repository.create_role(session, "Vollzugriff", "", ["folder.read", "folder.delete"])
    applied = await repository.apply_seed_steps(session)
    assert "p105-s49-folder-share-for-vollzugriff" in applied
    role = await repository.get_role_by_name(session, "Vollzugriff")
    assert "folder.share" in role.permissions
    assert "p105-s49-folder-share-for-vollzugriff" not in await repository.apply_seed_steps(session)


def test_guest_group_endpoints():
    with TestClient(app) as client:
        nobody = {"X-DMS-Principal": "nobody"}
        body = {"source": "/t3/Bauamt", "label": "Bauamt"}
        assert client.post("/guest-groups", json=body, headers=nobody).status_code == 403
        service = {"X-DMS-Principal": "auth-service", "X-DMS-On-Behalf-Of": "anna"}
        created = client.post("/guest-groups", json=body, headers=service)
        assert created.status_code == 200, created.text
        group_id = created.json()["id"]
        assert client.post("/guest-groups", json=body, headers=service).json()["id"] == group_id
        put = client.put(
            "/guest-principals/bert/groups", json={"group_ids": [group_id]}, headers=service
        )
        assert put.status_code == 409  # not a guest yet
        client.put("/guest-principals/bert", json={"home_tenant": "t3"}, headers=service)
        put = client.put(
            "/guest-principals/bert/groups", json={"group_ids": [group_id]}, headers=service
        )
        assert put.status_code == 204
        assert client.delete(f"/guest-groups/{group_id}", headers=service).status_code == 204
        client.delete("/guest-principals/bert", headers=service)
