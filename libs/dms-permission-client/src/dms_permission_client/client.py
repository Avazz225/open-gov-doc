from typing import Literal

import httpx

# A permission check guards a request, so it must not hold it for long
# (P106-S1, ADR 0290): 30 s used to let a request hang for half a minute while
# the database failed over, then end as a 500. A refused or slow check now
# fails within seconds as `httpx.TransportError`, which `dms_common.faults`
# answers with 503.
DEFAULT_TIMEOUT = httpx.Timeout(10.0, connect=3.0)


# Who may read the deletion registers of document-, folder- and case-service
# (P106-S3, ADR 0290; they were readable by anyone until then): deletion
# administration and retention administration - the two roles that decide
# about deletions.
DELETION_REGISTER_READERS = ("admin.deletion", "admin.retention")


class RoleNotFoundError(Exception):
    pass


class RoleAssignmentPendingApprovalError(Exception):
    pass


class PermissionServiceClient:
    """HTTP client against the Permission Service - consolidates the
    `PermissionServiceClient` class previously duplicated per service
    (Post-Roadmap Phase 19 Session 1) into a shared package. Covers the four
    operations shared across the service duplicates (`check`, `check_batch`,
    `has_permission`, `ensure_role_assignment`) - service-specific extra
    methods (e.g. `workflow-service`'s `check_delegation`, `query-service`'s
    four-eyes principle endpoints, `teamspace-service`'s role bootstrap)
    deliberately remain in their respective services; this is not a
    refactor-for-its-own-sake of the existing duplicates. New consumers from
    this session onward use this package directly."""

    ROOT_RESOURCE_ID = "root"

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float | httpx.Timeout | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._client = client or httpx.AsyncClient(
            base_url=base_url, timeout=timeout if timeout is not None else DEFAULT_TIMEOUT
        )

    async def check(
        self,
        *,
        principal_id: str,
        resource_id: str,
        permission: str,
        access_type: Literal["read", "write"] = "read",
    ) -> bool:
        """Single check against `GET /check` - generalizes the
        `check_read`/`check_write` pair previously duplicated in
        `document-service` via the `access_type` parameter."""
        response = await self._client.get(
            "/check",
            params={
                "principal_id": principal_id,
                "resource_id": resource_id,
                "permission": permission,
                "access_type": access_type,
            },
        )
        response.raise_for_status()
        return bool(response.json()["allowed"])

    async def check_batch(
        self,
        *,
        principal_id: str,
        permission: str,
        access_type: Literal["read", "write"] = "read",
        resource_ids: list[str],
    ) -> dict[str, bool]:
        if not resource_ids:
            return {}
        response = await self._client.post(
            "/check/batch",
            json={
                "principal_id": principal_id,
                "permission": permission,
                "access_type": access_type,
                "resource_ids": resource_ids,
            },
        )
        response.raise_for_status()
        return response.json()["results"]

    async def has_permission(self, principal_id: str, permission: str) -> bool:
        response = await self._client.get(
            f"/effective-permissions/{principal_id}/{self.ROOT_RESOURCE_ID}"
        )
        response.raise_for_status()
        return permission in response.json()["permissions"]

    async def has_any_permission(self, principal_id: str, permissions: tuple[str, ...]) -> bool:
        """Whether the principal holds at least one of `permissions` at the
        root (P106-S3) - one lookup instead of one per permission."""
        response = await self._client.get(
            f"/effective-permissions/{principal_id}/{self.ROOT_RESOURCE_ID}"
        )
        response.raise_for_status()
        return bool(set(permissions) & set(response.json()["permissions"]))

    async def group_ids(self, principal_id: str) -> set[str]:
        """The groups a principal belongs to (P102-S2: annotations visible to
        a group). From `GET /principals/{id}/memberships`."""
        response = await self._client.get(f"/principals/{principal_id}/memberships")
        response.raise_for_status()
        return {group["id"] for group in response.json().get("groups") or []}

    async def role_members(self, role: str, *, limit: int = 200) -> list[str]:
        """Principal ids holding a role by name, directly or through a group
        (`GET /lane-members?role=`); none for an unknown role. Used to tell a
        role's people about something, e.g. the registry about an overdue
        paper item (P108-S6)."""
        response = await self._client.get("/lane-members", params={"role": role, "limit": limit})
        if response.status_code == 404:
            return []
        response.raise_for_status()
        return response.json()["principal_ids"]

    async def is_maintenance_active(self) -> bool:
        """Post-Roadmap Phase 44 Session 3 (ADR 0164) - extends this shared
        client with the one method `workflow-service`'s own, still-local
        `permission_client.py` already had (`GET /maintenance-mode`, no
        caching, matching that low-call-frequency poll-loop precedent
        exactly per ADR 0152's recommendation). Intended for Category B
        callers (background poll loops with no inbound request to read
        `X-DMS-Maintenance-Active` off) - a request-scoped caller should
        prefer that header instead of an extra round trip."""
        response = await self._client.get("/maintenance-mode")
        response.raise_for_status()
        return bool(response.json()["active"])

    async def create_resource_node(
        self, *, resource_id: str, parent_id: str | None, resource_type: str = "folder"
    ) -> None:
        """`POST /resources` (Post-Roadmap Phase 35 Session 2, ADR 0144) -
        synchronous, idempotent create-if-missing for a `ResourceNode`.
        First consumer: `case-service`'s own per-case RBAC resource, whose
        subsequent permission checks against `resource_id=case_id` need the
        node to exist by the time case creation RETURNS - purely
        event-driven registration (`"*.resource.created"`, the pattern
        `folder-service` already uses) would leave a race window where a
        freshly created case is briefly unreadable by anyone, since an
        unregistered `resource_id` denies every check outright rather than
        falling back to root."""
        response = await self._client.post(
            "/resources",
            json={
                "resource_id": resource_id,
                "parent_id": parent_id,
                "resource_type": resource_type,
            },
        )
        response.raise_for_status()

    async def get_role_id(self, name: str) -> int | None:
        response = await self._client.get("/roles")
        response.raise_for_status()
        for role in response.json():
            if role["name"] == name:
                return role["id"]
        return None

    async def ensure_role_assignment(
        self, *, principal_id: str, role_name: str, resource_id: str = ROOT_RESOURCE_ID
    ) -> None:
        """Idempotent: assigns `principal_id` the role identified by name on
        the given resource (default: root resource), unless that assignment
        already exists."""
        role_id = await self.get_role_id(role_name)
        if role_id is None:
            raise RoleNotFoundError(f"Rolle {role_name!r} ist im Permission Service unbekannt")

        existing = await self._client.get(
            "/role-assignments", params={"principal_id": principal_id}
        )
        existing.raise_for_status()
        for assignment in existing.json():
            same_role = assignment["role_id"] == role_id
            same_resource = assignment["resource_id"] == resource_id
            if same_role and same_resource:
                return

        response = await self._client.post(
            "/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": principal_id,
                "role_id": role_id,
                "resource_id": resource_id,
            },
        )
        response.raise_for_status()
        # `POST /role-assignments` always returns 2xx, even when
        # `permission.role_assignment.create` requires the four-eyes
        # principle on this installation (ADR 0060) - in that case the
        # assignment itself does NOT yet exist, only an open approval
        # request. Without this check the method would falsely report
        # success.
        if response.json()["status"] != "created":
            raise RoleAssignmentPendingApprovalError(
                f"Rollenzuweisung für {principal_id!r}/{role_name!r} wartet auf Genehmigung "
                "(permission.role_assignment.create ist auf dieser Installation Vier-Augen-"
                "pflichtig) - noch nicht wirksam"
            )

    async def close(self) -> None:
        await self._client.aclose()
