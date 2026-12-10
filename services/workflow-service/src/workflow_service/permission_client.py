from datetime import datetime

from dms_permission_client import PermissionServiceClient as _BasePermissionServiceClient


class PermissionServiceClient(_BasePermissionServiceClient):
    """workflow-service's local extension of the shared `dms-permission-client`
    base (P68-S2 migration) - keeps only the methods with no shared-lib
    equivalent: `check_delegation` (deliberately excluded from the shared
    package per ADR 0066 - a service-specific extra), plus
    `create_org_hierarchy_grant`/`revoke_org_hierarchy_grant`/
    `is_supervisor_of` (org-hierarchy dynamic access grants, Post-Roadmap
    Phase 31 Session 10/P66-S2, likewise not shared-lib material).
    `has_permission`/`check`/`is_maintenance_active`/`close` now come from
    the shared base unchanged; `ROOT_RESOURCE_ID` likewise."""

    async def check_delegation(
        self,
        *,
        deputy_principal_id: str,
        delegator_principal_id: str,
        process_definition_id: int,
        object_type_id: int | None = None,
        folder_resource_id: str | None = None,
        case_resource_id: str | None = None,
    ) -> bool:
        """Deputizing during absence (4.4a, P14-S11) - true if
        ``deputy_principal_id`` is currently registered as an active
        deputy for ``delegator_principal_id`` (time window + optional
        process/object-type/folder/case scope), see main.py's
        ``complete_task``. ``object_type_id``/``folder_resource_id``
        activate the previously dead scope dimensions since P32-S2 (ADR
        0048's own anticipated "additional resolution step") - see
        main.py's ``_resolve_business_key_scope``, which resolves them
        (and, since Post-Roadmap Phase 39 Session 4/ADR 0154,
        ``case_resource_id``) from the instance's ``business_key`` before
        this call."""
        params: dict[str, str | int] = {
            "deputy_principal_id": deputy_principal_id,
            "delegator_principal_id": delegator_principal_id,
            "process_definition_id": process_definition_id,
        }
        if object_type_id is not None:
            params["object_type_id"] = object_type_id
        if folder_resource_id is not None:
            params["folder_resource_id"] = folder_resource_id
        if case_resource_id is not None:
            params["case_resource_id"] = case_resource_id
        response = await self._client.get("/delegations/check", params=params)
        response.raise_for_status()
        return bool(response.json()["allowed"])

    async def create_org_hierarchy_grant(
        self,
        *,
        principal_id: str,
        grant_kind: str,
        process_definition_id: int,
        ends_at: datetime,
        case_resource_id: str | None = None,
    ) -> dict:
        """Dynamic org-hierarchy-based temporary access grant (14.2,
        Post-Roadmap Phase 31 Session 10) - resolves ``principal_id``'s
        supervisor(s)/chain/org-unit at permission-service and auto-creates
        one ``Delegation`` per resolved deputy. Returns the raw response
        dict (``{"delegation_ids": [...], "deputy_principal_ids": [...]}``)
        - callers need both: the delegation IDs to store for later
        revocation (``main.py``'s ``TaskClaim.granted_delegation_ids``) and
        the deputy IDs to report back to whoever requested the grant.
        ``case_resource_id`` (Post-Roadmap Phase 39 Session 4, ADR 0154) -
        when the triggering instance's ``business_key`` resolved to a real
        case, narrows the grant to that specific case in addition to the
        process-definition family."""
        response = await self._client.post(
            "/org-hierarchy-grants",
            json={
                "principal_id": principal_id,
                "grant_kind": grant_kind,
                "process_definition_id": process_definition_id,
                "ends_at": ends_at.isoformat(),
                "case_resource_id": case_resource_id,
            },
        )
        response.raise_for_status()
        return response.json()

    async def revoke_org_hierarchy_grant(self, delegation_id: str) -> None:
        """Cleanup counterpart (Post-Roadmap Phase 31 Session 10) - ends an
        auto-created delegation early instead of waiting for its backstop
        `ends_at`, called when a claim is released or its task completes.
        Tolerant of an already-revoked/unknown ID (`404`) - best-effort
        cleanup must not fail the primary action (claim release/task
        completion) that triggered it."""
        response = await self._client.delete(f"/org-hierarchy-grants/{delegation_id}")
        if response.status_code == 404:
            return
        response.raise_for_status()

    async def is_supervisor_of(self, principal_id: str, *, of_principal_id: str) -> bool:
        """P66-S2: read-only supervisor check for `reassign_task`'s new
        authorization gate - reuses `GET /supervisor-chain/{principal_id}`
        (P31-S9, the same transitive-chain lookup `create_org_hierarchy_grant`'s
        "supervisor chain" grant kind already resolves internally), rather
        than `create_org_hierarchy_grant` itself, which has the side effect
        of creating a `Delegation`. `supervisor_ids` is the full transitive
        chain, not just the direct supervisor, so a skip-level supervisor is
        also authorized."""
        response = await self._client.get(f"/supervisor-chain/{of_principal_id}")
        response.raise_for_status()
        return principal_id in response.json()["supervisor_ids"]

    async def memberships(self, principal_id: str) -> dict:
        """Groups and roles of a principal, roles also through its groups
        (P93-S1, ADR 0249: lane eligibility)."""
        response = await self._client.get(f"/principals/{principal_id}/memberships")
        response.raise_for_status()
        return response.json()

    async def lane_members(self, binding: dict[str, str], *, limit: int = 200) -> list[str]:
        """Principal ids behind a lane binding (escalation to a lane, P93-S1).
        An unknown group or role yields none."""
        response = await self._client.get("/lane-members", params={**binding, "limit": limit})
        if response.status_code == 404:
            return []
        response.raise_for_status()
        return response.json()["principal_ids"]

    async def binding_exists(self, binding: dict[str, str]) -> bool:
        """Whether a lane binding's group or role exists (upload check)."""
        response = await self._client.get("/lane-members", params={**binding, "limit": 1})
        if response.status_code == 404:
            return False
        response.raise_for_status()
        return True

    async def signing_check(
        self, principal_id: str, kind: str, object_type_ids: list[int | None]
    ) -> dict:
        """Signing authority (P109-S3, ADR 0293): may the principal give
        `kind` (schlusszeichnen | billigen) for documents of these types? A
        `None` among the types checks the rules for every type too."""
        params: list[tuple[str, str]] = [("principal_id", principal_id), ("kind", kind)]
        params += [("object_type_id", str(t)) for t in object_type_ids if t is not None]
        if None in object_type_ids or not object_type_ids:
            params.append(("any_type", "true"))
        response = await self._client.get("/signing-authority/check", params=params)
        response.raise_for_status()
        return response.json()

    async def delegators_of(self, deputy_principal_id: str) -> list[str]:
        """Who the principal currently stands in for (self-service
        delegations, not the grants a supervisor's claim creates)."""
        response = await self._client.get(f"/delegations/active-for-deputy/{deputy_principal_id}")
        response.raise_for_status()
        return list(
            dict.fromkeys(
                d["delegator_principal_id"] for d in response.json() if not d.get("grant_kind")
            )
        )
