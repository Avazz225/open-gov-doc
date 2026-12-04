import logging

import httpx
from dms_common import SERVICE_PRINCIPALS, acting_headers
from dms_permission_client import PermissionServiceClient as _BasePermissionServiceClient
from dms_permission_client import RoleAssignmentPendingApprovalError, RoleNotFoundError

logger = logging.getLogger(__name__)

__all__ = [
    "GuestRefusedError",
    "PermissionServiceClient",
    "RoleAssignmentPendingApprovalError",
    "RoleNotFoundError",
]


_SERVICE_PRINCIPAL = "auth-service"


class GuestRefusedError(Exception):
    """permission-service refused a guest's mark or right (P105-S48)."""


def _on_behalf_headers(initiated_by: str) -> dict[str, str]:
    """This service as principal, acting for ``initiated_by`` - unless the
    initiator is a service or a ``system:*`` job itself, which then simply is
    the service (ADR 0240)."""
    if not initiated_by or initiated_by in SERVICE_PRINCIPALS or initiated_by.startswith("system:"):
        return acting_headers(_SERVICE_PRINCIPAL)
    return acting_headers(_SERVICE_PRINCIPAL, on_behalf_of=initiated_by)


class PermissionServiceClient(_BasePermissionServiceClient):
    """auth-service's local extension of the shared `dms-permission-client`
    base (P68-S2 migration) - keeps only the methods with no shared-lib
    equivalent: `requires_approval`/`request_approval` (Post-Roadmap Phase 39
    Session 3, ADR 0153 - cross-service four-eyes retrofit) and
    `revoke_all_role_assignments` (P55-S2 - user-deletion cleanup).
    `get_role_id`/`ensure_role_assignment`/`has_permission`/`close` now come
    from the shared base unchanged; `ROOT_RESOURCE_ID` likewise."""

    async def root_permissions(self, principal_id: str) -> set[str]:
        """Everything a principal may do at the root (P98-S3): compared
        before a password reset, so nobody takes over an account that holds
        more rights than they do."""
        response = await self._client.get(
            f"/effective-permissions/{principal_id}/{self.ROOT_RESOURCE_ID}"
        )
        response.raise_for_status()
        return set(response.json()["permissions"])

    async def mirror_directory_groups(self, groups: list[dict]) -> dict:
        """The complete set of mirrored directory groups (P105-S9, ADR 0284
        Decision 3) - this service itself, never on anyone's behalf."""
        response = await self._client.put(
            "/directory-groups",
            json={"groups": groups},
            headers=acting_headers(_SERVICE_PRINCIPAL),
            timeout=120.0,
        )
        response.raise_for_status()
        return response.json()

    async def set_machine_principal(self, principal_id: str, label: str, initiated_by: str) -> None:
        """Registers a Fachverfahren's service account (P105-S28, ADR 0287):
        it leaves the implicit "everyone" group. Raises on failure - a client
        must not keep everyone's default-open rights."""
        response = await self._client.put(
            f"/machine-principals/{principal_id}",
            json={"label": label},
            headers=_on_behalf_headers(initiated_by),
        )
        response.raise_for_status()

    async def remove_machine_principal(self, principal_id: str, initiated_by: str) -> None:
        """Fail-soft, like `revoke_all_role_assignments`: the client is gone
        already, so a leftover mark affects no one."""
        try:
            response = await self._client.delete(
                f"/machine-principals/{principal_id}", headers=_on_behalf_headers(initiated_by)
            )
            response.raise_for_status()
        except httpx.HTTPError:
            logger.warning("machine_principal_remove_failed", extra={"principal_id": principal_id})

    async def set_guest_principal(
        self, principal_id: str, *, home_tenant: str, label: str, initiated_by: str
    ) -> None:
        """Marks a person of another tenant as a guest (P105-S48, ADR 0288):
        outside "everyone", only „Lesen"/„Bearbeiten" on folders and cases.
        Raises on failure - a share must never hand out everyone's rights.
        A refusal (machine principal, group member) is `GuestRefusedError`."""
        response = await self._client.put(
            f"/guest-principals/{principal_id}",
            json={"home_tenant": home_tenant, "label": label},
            headers=_on_behalf_headers(initiated_by),
        )
        if response.status_code == 409:
            raise GuestRefusedError(response.json().get("detail", ""))
        response.raise_for_status()

    async def remove_guest_principal(self, principal_id: str, initiated_by: str) -> None:
        """After the last share: fail-soft, the guest holds no right anymore."""
        try:
            response = await self._client.delete(
                f"/guest-principals/{principal_id}", headers=_on_behalf_headers(initiated_by)
            )
            response.raise_for_status()
        except httpx.HTTPError:
            logger.warning("guest_principal_remove_failed", extra={"principal_id": principal_id})

    async def grant_guest_role(
        self, principal_id: str, *, role: str, resource_id: str, principal_type: str = "user"
    ) -> str:
        """The share's right: `created`, or `pending_approval` when role
        assignments need four eyes here. `GuestRefusedError` when
        permission-service refuses it (wrong role or resource type)."""
        role_id = await self.get_role_id(role)
        if role_id is None:
            raise RoleNotFoundError(f"Rolle {role!r} ist im Permission Service unbekannt")
        response = await self._client.post(
            "/role-assignments",
            json={
                "principal_type": principal_type,
                "principal_id": principal_id,
                "role_id": role_id,
                "resource_id": resource_id,
            },
        )
        if response.status_code in (404, 409):
            raise GuestRefusedError(response.json().get("detail", ""))
        response.raise_for_status()
        return response.json()["status"]

    async def revoke_guest_role(
        self, principal_id: str, *, role: str, resource_id: str, initiated_by: str
    ) -> int:
        """Removes the share's role assignment(s); the number removed. Raises
        on failure - a revoked share must not keep its right."""
        role_id = await self.get_role_id(role)
        response = await self._client.get(
            "/role-assignments", params={"principal_id": principal_id, "resource_id": resource_id}
        )
        response.raise_for_status()
        removed = 0
        for assignment in response.json():
            if assignment["role_id"] != role_id:
                continue
            deleted = await self._client.delete(
                f"/role-assignments/{assignment['id']}",
                headers=_on_behalf_headers(initiated_by),
            )
            deleted.raise_for_status()
            removed += 1
        return removed

    async def ensure_guest_group(self, source: str, *, label: str, initiated_by: str) -> str:
        """The guest group for a group of another tenant (P105-S49); its id."""
        response = await self._client.post(
            "/guest-groups",
            json={"source": source, "label": label},
            headers=_on_behalf_headers(initiated_by),
        )
        response.raise_for_status()
        return response.json()["id"]

    async def remove_guest_group(self, group_id: str, initiated_by: str) -> None:
        """After the group's last share: fail-soft, the group holds no right."""
        try:
            response = await self._client.delete(
                f"/guest-groups/{group_id}", headers=_on_behalf_headers(initiated_by)
            )
            response.raise_for_status()
        except httpx.HTTPError:
            logger.warning("guest_group_remove_failed", extra={"group_id": group_id})

    async def set_guest_groups(self, principal_id: str, group_ids: list[str]) -> None:
        """A guest's guest groups, at each guest login (P105-S49). Raises:
        the token must not promise what permission-service doesn't hold."""
        response = await self._client.put(
            f"/guest-principals/{principal_id}/groups",
            json={"group_ids": group_ids},
            headers=acting_headers(_SERVICE_PRINCIPAL),
        )
        response.raise_for_status()

    async def requires_approval(self, action_type: str) -> bool:
        """Post-Roadmap Phase 39 Session 3 (ADR 0153) - `auth-service`'s
        first REMOTE check of `permission-service`'s approval-config, as
        opposed to `permission-service`'s own gated endpoints (e.g. `POST
        /roles`, ADR 0130/0151) which read `ApprovalActionConfig` directly
        from their own database. Cross-service four-eyes retrofits before
        this session (`auth.superuser.activate`, ADR 0023/0024) never had
        this check at all - there is no direct/bypass endpoint for
        superuser activation, so approval is unconditionally mandatory for
        it. AD-group-mapping changes are meaningfully less sensitive, so
        this mirrors the OPTIONAL, per-action-type-configurable pattern
        used everywhere else in this project instead."""
        response = await self._client.get(f"/approval-config/{action_type}")
        response.raise_for_status()
        return bool(response.json()["requires_approval"])

    async def request_approval(self, *, action_type: str, initiated_by: str, payload: dict) -> str:
        """Creates a pending approval request on `permission-service` via
        its existing generic `POST /approval-requests` endpoint (unlike
        `permission-service`'s own gated endpoints, which call their
        internal `_request_approval` directly) - returns the new request's
        id."""
        response = await self._client.post(
            "/approval-requests",
            json={"action_type": action_type, "payload": payload},
            # P85-S2 (ADR 0240): the initiator is the acting identity - this
            # service, acting on behalf of the user who triggered the action.
            headers=_on_behalf_headers(initiated_by),
        )
        response.raise_for_status()
        return str(response.json()["id"])

    async def revoke_all_role_assignments(self, principal_id: str) -> None:
        """P55-S2: called from `DELETE /users/{id}` - `permission-service`'s
        own `delete_group` deliberately documents leaving `RoleAssignment`
        rows behind as harmless once a group no longer matches any
        principal, but a deleted USER has no equivalent existing
        precedent/justification here, and the stale rows are real
        data-hygiene debt (e.g. breaking `GET /users/lookup` resolution for
        admin/UI display of a reference to an account that can never
        authenticate again). Idempotent - a principal with no assignments
        is a silent no-op. Fail-soft (logs and returns): by the time this
        runs, the Keycloak account is already gone - the security-relevant
        part of the deletion already succeeded, this is best-effort hygiene
        cleanup, not itself worth failing the whole `DELETE /users/{id}`
        call over if `permission-service` happens to be unreachable."""
        try:
            response = await self._client.get(
                "/role-assignments", params={"principal_id": principal_id}
            )
            response.raise_for_status()
            for assignment in response.json():
                delete_response = await self._client.delete(f"/role-assignments/{assignment['id']}")
                delete_response.raise_for_status()
        except httpx.HTTPError:
            logger.warning(
                "role_assignment_cleanup_failed: principal_id=%s", principal_id, exc_info=True
            )
