"""Machine principals (P105-S28, ADR 0287 Decision 1): a Fachverfahren's
service account is not in the implicit "everyone" group; it holds only the
roles assigned to it."""

from fastapi.testclient import TestClient
from permission_service import repository
from permission_service.main import app
from permission_service.models import ResourceNode
from permission_service.settings import ROOT_RESOURCE_ID


async def _child(session, resource_id):
    session.add(ResourceNode(resource_id=resource_id, parent_id=ROOT_RESOURCE_ID, inherit=True))
    await session.flush()


async def test_machine_principal_gets_only_its_own_roles(session):
    await repository.ensure_everyone_role(session)
    await _child(session, "akte-a")
    await _child(session, "akte-b")
    reader = await repository.create_role(session, "Lesen", "", ["folder.read", "document.read"])
    await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="sa-fachverfahren",
        role_id=reader.id,
        resource_id="akte-a",
    )

    # Before the mark: everyone's default-open rights, cached.
    before = await repository.get_effective_permissions(session, "sa-fachverfahren", "akte-b")
    assert "folder.write" in before.permissions

    assert await repository.set_machine_principal(session, "sa-fachverfahren", "Bauamt")
    assert not await repository.set_machine_principal(session, "sa-fachverfahren", "Bauamt")

    on_a = await repository.get_effective_permissions(session, "sa-fachverfahren", "akte-a")
    on_b = await repository.get_effective_permissions(session, "sa-fachverfahren", "akte-b")
    assert set(on_a.permissions) == {"folder.read", "document.read"}
    assert on_b.permissions == []  # the cached everyone row is gone

    batch = await repository.get_effective_permissions_batch(
        session, "sa-fachverfahren", ["akte-a", "akte-b"]
    )
    assert "folder.write" not in batch["akte-a"].permissions
    assert batch["akte-b"].permissions == []

    explained = await repository.explain_permission(
        session, "sa-fachverfahren", "akte-b", "folder.read", "read"
    )
    assert explained["allowed"] is False

    memberships = await repository.principal_memberships(session, "sa-fachverfahren")
    assert repository.EVERYONE_ROLE_NAME not in memberships["roles"]

    # A person keeps everyone's rights.
    person = await repository.get_effective_permissions(session, "anna", "akte-b")
    assert "folder.write" in person.permissions

    assert await repository.remove_machine_principal(session, "sa-fachverfahren")
    again = await repository.get_effective_permissions(session, "sa-fachverfahren", "akte-b")
    assert "folder.write" in again.permissions


def test_endpoints_are_gated_by_user_management():
    with TestClient(app) as client:
        assert client.put("/machine-principals/sa-1", json={"label": "x"}).status_code == 401
        denied = client.put(
            "/machine-principals/sa-1", json={"label": "x"}, headers={"X-DMS-Principal": "nobody"}
        )
        assert denied.status_code == 403

        roles = client.get("/roles").json()
        role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-users")
        client.post(
            "/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": "admin",
                "role_id": role_id,
                "resource_id": ROOT_RESOURCE_ID,
            },
        )
        admin = {"X-DMS-Principal": "admin"}
        assert (
            client.put(
                "/machine-principals/sa-1", json={"label": "Bauamt"}, headers=admin
            ).status_code
            == 204
        )
        listed = client.get("/machine-principals", headers=admin).json()
        assert [(m["principal_id"], m["label"]) for m in listed] == [("sa-1", "Bauamt")]
        # P105-S33: one principal, for integration-service and role managers.
        integration = {"X-DMS-Principal": "integration-service"}
        assert client.get("/machine-principals/sa-1", headers=integration).json()["label"] == (
            "Bauamt"
        )
        assert client.get("/machine-principals/anna", headers=integration).status_code == 404
        assert client.get("/machine-principals/sa-1", headers=admin).status_code == 200
        nobody = {"X-DMS-Principal": "nobody"}
        assert client.get("/machine-principals/sa-1", headers=nobody).status_code == 403
        assert client.delete("/machine-principals/sa-1", headers=admin).status_code == 204
        assert client.get("/machine-principals", headers=admin).json() == []
        # auth-service itself, on an admin's behalf.
        service = {"X-DMS-Principal": "auth-service", "X-DMS-On-Behalf-Of": "anna"}
        assert client.put("/machine-principals/sa-2", json={}, headers=service).status_code == 204
        assert client.delete("/machine-principals/sa-2", headers=service).status_code == 204
