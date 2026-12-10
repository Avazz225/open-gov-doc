# permission-service

**Responsibility:** RBAC — roles, assignments to principals (users/groups) on resources, inheritance along a resource hierarchy, a materialized event-driven permissions cache (Concept 4.1). Since P3-S4, additionally scope locks (4.7): temporary, RBAC-overriding locking of entire resource subtrees. Since P6-S4, additionally the generic four-eyes approval mechanism (4.3), also used by other services (e.g. Document Service). Since P6-S5, additionally home of the system's own, domain-separated admin roles (4.6) — completely separate from Keycloak realm roles, see [ADR 0023](../adr/0023-superuser-breakglass-and-domain-admin-accounts.md). Since P6-S6, additionally home of the system-wide maintenance-mode state (emergency shutdown, 4.8) — see [ADR 0024](../adr/0024-not-shutdown-gateway-enforced.md).

**Concept reference:** 4.1, 4.3, 4.6, 4.7, 4.8, 4.4a (deputizing during absence, since P14-S11), 14.2 (org-hierarchy foundation, Post-Roadmap Phase 31 Session 9)
**Own Postgres schema:** `permission` (tables `role`, `role_assignment`, `resource_node`, `effective_permission_cache`, `permission_cache_generation`, `principal_cache_generation`, `scope_lock`, `approval_action_config`, `approval_request`, `system_maintenance_mode`, `delegation`, `group`, `group_membership`, `supervisor_assignment`, `machine_principal` (P105-S28), `guest_principal` (P105-S48))

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/roles` | Create a role — since P19-S6 gated: `X-DMS-Principal` must hold `admin.user_management` ([ADR 0071](../adr/0071-permission-service-self-gating.md)), otherwise `401`/`403`. Since Post-Roadmap Phase 32 Session 1 ([ADR 0130](../adr/0130-approval-config-self-gated-role-creation-four-eyes.md)) also optionally gated via the generic four-eyes mechanism (`permission.role.create`) — response `{status: "created"\|"pending_approval", role, approval_request_id}`, `201` |
| `GET` | `/roles` | All roles — deliberately still ungated, see ADR 0071 "Rationale" |
| `PUT` | `/roles/{role_id}` | Update description/permissions (`name` immutable) — since P12-S3, the basis for `config-service`'s role upsert by name (7.3); since P19-S6 also gated by `admin.user_management`. Since Post-Roadmap Phase 39 Session 2 ([ADR 0151](../adr/0151-role-update-four-eyes-and-access-type-validation.md)) also optionally gated via the generic four-eyes mechanism (`permission.role.update`) — response `{status: "updated"\|"pending_approval", role, approval_request_id}` (bare `RoleOut` before this session), `200` |
| `POST` | `/groups` | Create a group (Post-Roadmap Phase 22 Session 1) — gated by `admin.user_management` like `POST /roles`; since Post-Roadmap Phase 35 Session 1 ([ADR 0143](../adr/0143-org-unit-marker-and-org-hierarchy-grant-admin-visibility.md)) accepts `is_org_unit` (default `false`) |
| `GET` | `/groups` | All groups — deliberately still ungated, same rationale as `GET /roles` |
| `PATCH` | `/groups/{id}` | Set `is_org_unit` (Post-Roadmap Phase 35 Session 1, ADR 0143) — the only editable field, gated like `POST /groups`, `404` on unknown ID |
| `DELETE` | `/groups/{id}` | Delete a group including memberships (`404` on unknown ID) — gated |
| `GET` | `/groups/{id}/members` | List a group's members — ungated |
| `POST` | `/groups/{id}/members` | Add a member (`principal_id`) — idempotent, `404` on unknown group, gated |
| `DELETE` | `/groups/{id}/members/{principal_id}` | Remove a member — `404` if no membership exists, gated |
| `PUT` | `/directory-groups` | **P105-S9** ([ADR 0284](../adr/0284-identity-completion-directory-saml-kerberos-scoping.md)): the complete set of directory groups `{groups: [{external_id, name, members}]}`, applied in one transaction — only `X-DMS-Principal: auth-service`, never on anyone's behalf (`403`). Returns `{created, renamed, left_directory, deleted, members_added, members_removed, conflicts}`. See „Directory Groups" |
| `POST` | `/supervisor-assignments` | Create a direct-supervisor edge (Post-Roadmap Phase 31 Session 9, [ADR 0120](../adr/0120-org-hierarchy-supervisor-dag-groups-as-org-units.md)) — gated like `POST /groups`; idempotent on an exact duplicate, `422` on self-supervision, `409` if the edge would close a cycle in the DAG |
| `GET` | `/supervisor-assignments?principal_id=&supervisor_principal_id=` | `principal_id` filter → that principal's direct supervisors; `supervisor_principal_id` filter → direct reports; neither → every assignment. Ungated |
| `DELETE` | `/supervisor-assignments/{id}` | Remove an edge — `404` on unknown ID, gated |
| `GET` | `/supervisor-chain/{principal_id}` | The full transitive supervisor chain (union of every upward DAG path, not a single line) — ungated, see "Org-Hierarchy Foundation" below |
| `POST` | `/role-assignments` | Create an assignment — response `{status: "created"\|"pending_approval", role_assignment, approval_request_id}` (since P17-S3, `permission.role_assignment.create`, see below), `404` on unknown role/resource |
| `GET` | `/role-assignments?principal_id=...&resource_id=...` | List assignments, optionally filtered (since P4-S3, the basis for the Admin UI) |
| `DELETE` | `/role-assignments/{id}` | Remove an assignment |
| `POST` | `/resources` | Create a `ResourceNode` synchronously (Post-Roadmap Phase 35 Session 2, ADR 0144) — idempotent create-if-missing, the REST counterpart to the `"*.resource.created"` structure event; deliberately ungated, see "Structure Synchronization" below |
| `GET` | `/resources/{id}` | Read a resource node |
| `PATCH` | `/resources/{id}` | Toggle `inherit` |
| `GET` | `/effective-permissions/{principal_id}/{resource_id}` | Cached effective roles/permissions |
| `GET` | `/check?...&access_type=read\|write` | Authorization check including scope-lock overlay. Since Post-Roadmap Phase 39 Session 2 ([ADR 0151](../adr/0151-role-update-four-eyes-and-access-type-validation.md)) rejects with `422` if `permission` ends in `.read`/`.write` and contradicts `access_type` |
| `POST` | `/check/batch` | Batch form of `/check` (since P5-S4, Search Service) — multiple `resource_ids` in a single call |
| `POST` | `/scope-locks` | Set a scope lock — response `{status: "created"\|"pending_approval", scope_lock, approval_request_id}` (since P6-S4, see below), `404` on unknown resource. Since P19-S6 gated: `locked_by` must hold `admin.user_management` (ADR 0071), otherwise `403` — the check runs before the four-eyes branch |
| `DELETE` | `/scope-locks/{id}` | Lift a scope lock (`released_by`) — same response contract (`status: "released"\|"pending_approval"`); since P19-S6 likewise gated by `admin.user_management` via `released_by` |
| `GET` | `/scope-locks?resource_id=` | List locks (optionally filtered) |
| `GET` | `/scope-locks/effective/{resource_id}` | Active locks affecting this resource (including inherited ones) |
| `GET` | `/approval-config` | All configured action types (4.3, since P6-S4) |
| `GET` | `/approval-config/{action_type}` | Configuration for an action type — default `requires_approval=false` if never set |
| `GET` | `/approval-config/{action_type}/recipients` | P90-S3 ([ADR 0247](../adr/0247-approver-notification-and-role-based-recipients.md)): who a new request of this type would notify - `{source, recipients, truncated}`, gated like `PUT` |
| `PUT` | `/approval-config/{action_type}` | Set the approval requirement for an action type (upsert). Since P90-S3 `required_permission` and the new `recipient_role` change only when sent (before, an omitted `required_permission` was cleared); an unknown `recipient_role` is `422`. Self-gated since Post-Roadmap Phase 32 Session 1 ([ADR 0130](../adr/0130-approval-config-self-gated-role-creation-four-eyes.md), supersedes [ADR 0089](../adr/0089-approval-settings-ui-config-endpoint-stays-ungated.md)): `X-DMS-Principal` must hold `admin.user_management`, otherwise `401`/`403` |
| `POST` | `/approval-requests` | Create an approval request (`action_type`, `initiated_by`, `payload`) — `403` if the action type has a `required_permission` (since P6-S5) that `initiated_by` does not hold |
| `GET` | `/approval-requests?status=&action_type=` | List requests, optionally filtered |
| `GET` | `/approval-requests/{id}` | Request detail (`404`) |
| `POST` | `/approval-requests/{id}/approve` | Approve (`approved_by`) — `403` if identical to `initiated_by` **or** if the `required_permission` configured for the action type is missing (since P6-S5), `409` if already decided |
| `POST` | `/approval-requests/{id}/reject` | Reject (`rejected_by`, optional `reason`) — `409` if already decided |
| `GET` | `/maintenance-mode` | Maintenance-mode status (4.8, since P6-S6): `{active, reason, triggered_by, activated_at, lifted_by, lifted_at}` |
| `POST` | `/maintenance-mode/trigger` | Trigger (`triggered_by`, optional `reason`) — always checks the `system.not_shutdown.trigger` capability on `triggered_by` first (`403` otherwise), then either direct activation or four-eyes approval depending on `approval-config`; response `{status: "activated"\|"pending_approval", maintenance_mode, approval_request_id}` |
| `POST` | `/maintenance-mode/lift` | Lift (`lifted_by`) — `403` if `lifted_by` does not match the currently active superuser (cross-service check against `auth-service`, see below) |
| `GET` | `/healthz` | Health check |
| `POST` | `/delegations` | Record a deputizing arrangement (4.4a, since P14-S11) — `delegator_principal_id` is always `X-DMS-Principal` (`401` without the header), `400` if `ends_at <= starts_at`. Publishes `permission.delegation.created` |
| `GET` | `/delegations?delegator_principal_id=&deputy_principal_id=&active_only=` | List delegations, optionally filtered. `401` without `X-DMS-Principal`. Self-service is ungated (a filter matching only the caller's own principal) — querying with NO filter, or for a DIFFERENT principal, requires `admin.user_management` (`403` otherwise, Post-Roadmap Phase 38 Session 3) |
| `GET` | `/delegations/active-for-deputy/{principal_id}` | For whom `principal_id` is currently recorded as an active deputy — the basis for the "on behalf of" selection in `reviewer-ui`/`user-ui` |
| `GET` | `/delegations/check?deputy_principal_id=&delegator_principal_id=&process_definition_id=&object_type_id=&folder_resource_id=&case_resource_id=` | The actual enforcement endpoint (same response format as `/check`) — called by `workflow-service` on task completion "on behalf of". `case_resource_id` added Post-Roadmap Phase 39 Session 4, ADR 0154 |
| `POST` | `/org-hierarchy-grants` | Dynamic org-hierarchy-based access grant (Post-Roadmap Phase 31 Session 10, [ADR 0121](../adr/0121-dynamic-org-hierarchy-access-grants-task-claim-and-delegation-reuse.md)) — resolves `principal_id`'s deputy set for `grant_kind` (`"supervisor"`\|`"supervisor_chain"`\|`"org_unit"`) and creates one `Delegation` per deputy, scoped to `process_definition_id`. Since **Post-Roadmap Phase 39 Session 4** ([ADR 0154](../adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md)), optionally ALSO scoped to `case_resource_id` (both dimensions must match) when the caller has resolved the triggering instance's `business_key` to a real case. Deliberately ungated (called only by `workflow-service`), empty resolved set is a graceful `200`, not an error |
| `DELETE` | `/org-hierarchy-grants/{delegation_id}` | Revokes a delegation created via the endpoint above — a SEPARATE, likewise ungated endpoint from `DELETE /delegations/{id}` (that one requires the caller to be the delegator, an identity `workflow-service`'s automated cleanup call has no natural way to present), `404` on unknown ID |
| `DELETE` | `/delegations/{id}` | Early revocation — only the deputized person or (Post-Roadmap Phase 38 Session 3) `admin.user_management`, `404` on unknown ID, idempotent. Publishes `permission.delegation.revoked` |

## Data Model

- `resource_node`: `resource_id` (PK), `parent_id` (self-FK, nullable), `resource_type`, `inherit` (bool). The root node `"root"` is created idempotently on startup.
- `role`: `id`, `name` (unique), `description`, `permissions` (JSON list of capability strings, e.g. `["read","write"]`).
- `role_assignment`: `principal_type` (`user`|`group`), `principal_id`, `role_id`, `resource_id` — unique on the combination. `principal_type="group"` was, until Phase 19 Session 2, pure schema decoration (never evaluated anywhere) — since that session, exactly one reserved value (`principal_id="everyone"`) is actually processed, see "'everyone' group" below.
- `effective_permission_cache`: `(principal_id, resource_id)` → `roles`, `permissions`, `computed_at`. Is **fully cleared** on every permission/structure change (a deliberate simplification, see README) rather than being invalidated granularly per subtree. **Cache population is concurrency-safe since Post-Roadmap Phase 31 Session 4** ([ADR 0115](../adr/0115-document-redaction-genuine-content-removal.md), found live via the new document-redaction UI): `repository.get_effective_permissions` uses `INSERT ... ON CONFLICT DO NOTHING` + re-read (same pattern as object-type-service's counter rows, P5e-S1) instead of the previous non-atomic `session.merge()`, which could raise `IntegrityError` when two requests raced a cold cache for the same `(principal_id, resource_id)`. **Race-free against concurrent permission changes since P84-S1** ([ADR 0239](../adr/0239-permission-cache-generation-counter.md)): every row carries a `generation`, and `invalidate_cache` bumps the single-row `permission_cache_generation` in the same transaction as the change. A lookup reads the generation first and only accepts a row of the current generation, and the write is a forward-only upsert. A recompute that raced a grant or revoke can no longer leave a stale row that answers later lookups. It could do that before, including keeping a revoked permission alive.
**Registering a resource no longer clears the cache, since P89-S4** ([ADR 0254](../adr/0254-permission-cache-on-registration-and-db-connection-budget.md)):
- **The finding:** `POST /resources` and the `*.resource.created` event used to invalidate the whole
  cache, twice per uploaded document since documents got their own resource node (P39-S4). The load test
  showed a 14 % hit rate and permission-service saturated on one core.
- **What changed:**
  - A new node has no assignments of its own and changes no existing effective permission.
  - A deny for a not-yet-registered resource is no longer cached, so no stale answer for it can exist
    when it registers.
  - One invalidation at startup dropped such rows left from before the upgrade. It was removed in
    P95-S2b (ADR 0265): every installation has started since, and with replicas each new instance would
    have made the whole cache cold.
- **Invalidation per principal, since P95-S1d** ([ADR 0263](../adr/0263-scoped-permission-cache-and-pool-sizing.md)):
  - **Assignments and memberships:** a role assignment to a user, service or group, a group membership
    change or a group deletion bumps only the affected principals' counters
    (`principal_cache_generation`, `invalidate_principals`). Every cache row carries `principal_generation`
    as well, and a hit needs both generations to match.
  - **Groups:** a group's member and assignment changes serialize on the group row (`FOR UPDATE`), so
    nothing slips between them.
  - **Still global:** "everyone" assignments, role definitions, moves, deletes and `inherit` changes.
  - **Effect:** after an unrelated role assignment, a 1,000-child listing stays warm (49 ms instead of
    3,506 ms).
  - **Sensor:** `permission.cache.invalidations` has a `scope` label (`global`/`principal`).
- `scope_lock`: `id` (PK), `resource_id` (FK), `locked_by`, `reason`, `blocks_read` (bool, default `false`), `expires_at` (nullable), `created_at`, `released_at`/`released_by` (nullable) — never hard-deleted; the lifting is documented rather than removing the row (the audit trail remains complete).
- `approval_action_config` (4.3, since P6-S4): `action_type` (PK, free-form string), `requires_approval` (bool, default `false`), `required_permission` (nullable string, since **P6-S5**, 4.6), `updated_at`. If a row is missing for an action type, `requires_approval=false`/`required_permission=null` applies implicitly (a transient default object, not persisted).
- `approval_request` (4.3, since P6-S4): `id` (UUID str), `action_type`, `initiated_by`, `payload` (JSON — enough information to execute the action later), `status` (`pending`|`approved`|`rejected`), `approved_by`/`rejected_by`/`reason` (nullable), `created_at`, `decided_at` (nullable).
- `system_maintenance_mode` (4.8, since P6-S6): a singleton (`id=1`, fixed, same pattern as `OcrConfig`/`GuardConfig`), `active` (bool), `reason` (nullable), `triggered_by` (nullable), `activated_at` (nullable), `lifted_by`/`lifted_at` (nullable) — on reactivation after a lift, `lifted_by`/`lifted_at` are reset.
- `delegation` (4.4a, since P14-S11): `id` (UUID str, PK), `delegator_principal_id`/`deputy_principal_id`, `starts_at`/`ends_at` (both required), `scope_object_type_ids`/`scope_process_definition_ids`/`scope_folder_resource_ids`/`scope_case_resource_ids` (each a JSON list, `null` = unrestricted on that dimension; the fourth, `scope_case_resource_ids`, added Post-Roadmap Phase 39 Session 4, [ADR 0154](../adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md)), `created_at`, `revoked_at`/`revoked_by` (nullable), `grant_kind` (nullable string, since Post-Roadmap Phase 35 Session 1, ADR 0143 — `null` for self-service, else `"supervisor"`/`"supervisor_chain"`/`"org_unit"`) — never hard-deleted, same pattern as `scope_lock` above.
- `group`/`group_membership` (Post-Roadmap Phase 22 Session 2): `group` — `id` (UUID str, PK), `name` (unique), `description`, `created_at`, `is_org_unit` (bool, default `false`, since Post-Roadmap Phase 35 Session 1, ADR 0143). `group_membership` — `id` (PK), `group_id` (FK), `principal_id`, unique on `(group_id, principal_id)`. See "Admin-Creatable Groups" below.

## Scope Locks (4.7, since P3-S4)

- A scope lock always applies to the **entire subtree** starting at `resource_id` — regardless of the individual node's `inherit` flag, which controls RBAC inheritance exclusively (see `repository.get_active_scope_locks_for_resource`, which walks the same ancestor chain as permission evaluation, but without stopping at an `inherit=false` node).
- `blocks_read=false` (default) blocks only write access, `blocks_read=true` additionally blocks read access. `GET /check` expects an explicit `access_type` parameter for this (`read`|`write`, default `write`) — the calling service must specify which kind of access is being checked.
- **Overlays RBAC rather than modifying it**: an active, blocking lock results in `allowed=false` regardless of the actually assigned permissions. Exception: principals with the `scope_lock.bypass` capability (granted via a normal role assignment) bypass the lock — after it is lifted, the original permissions apply immediately again, without anything having had to be manually revoked/reassigned.
- **Clear feedback instead of a generic error**: on a blocking lock, `CheckResult` additionally returns `blocked_by_scope_lock`, `scope_lock_reason`, and `scope_lock_expires_at`, so calling services (future API gateway/UI) can display a reason and expected duration instead of an unspecific "no permission".
- **Who may set/lift locks remains unenforced**: the endpoints themselves are ungated (analogous to the force-unlock precedent in the Document Service, P3-S2). The API gateway that has existed since P4-S1 (3.5) only checks that a valid bearer token is present at all, not whether the principal is authorized to lock — real authorization ("only admin roles may lock") would require evaluating the identity headers forwarded by the gateway within this service itself. Since **P6-S4**, a four-eyes principle can optionally be activated (see below) — this does not replace a role check, but adds a second person to the approval flow.
- **Auditing**: `POST /scope-locks` and `DELETE /scope-locks/{id}` publish `permission.scope_lock.created`/`.released` on immediate execution via a dedicated producer client (separate from the pure structure consumer, see below) — the Audit Service has additionally consumed `permission.>` since P3-S4. On approval-gated execution (see below), the same events are only published after approval, by `approval_consumer.py`.

## Four-Eyes Approval Mechanism (4.3, since P6-S4)

A generic, per-action-type configurable approval mechanism — see [ADR 0022](../adr/0022-four-eyes-approval-via-events.md) for the full architectural decision. In short:

- **Configuration per action type** (`approval_action_config`): without an explicit `PUT /approval-config/{action_type} {"requires_approval": true}`, every action remains ungated (default `false`) — "configurable per action type, not globally enforced" implemented literally.
- **Flow when approval is enabled**: the gated endpoint (here: `POST`/`DELETE /scope-locks`, externally: `document-service`'s force unlock) creates an `ApprovalRequest` instead of executing directly (`status="pending"`) and publishes `permission.approval.requested`. A second person calls `POST /approval-requests/{id}/approve` (`403` if `approved_by == initiated_by`) — this publishes `permission.approval.approved` with the original `payload`. **The actual action is not executed here**, but by a consumer of this event.
- **Self-consumption for its own action types**: `permission-service` itself consumes `permission.approval.approved` (`approval_consumer.py`) for `permission.scope_lock.create`/`.release` — exactly the same mechanism as for a foreign service, no special handling in the `approve` handler. `document-service` consumes the same event for `document.force_unlock` (its very first consumer ever, see `docs/services/document-service.md`). Since **P8-S2**, `query-service` also consumes the same event for its three manipulation action types (`document.attribute_reset`, `permission.role_assignment.delete`, `object_type.update`), see `docs/services/query-service.md`.
- **Also usable via the CLI tool** (since P8-S3, 6.2) — `dms role list/assignment ...` (`/roles`, `/role-assignments`) and `dms query approvals list/approve` (`/approval-requests`) talk to the same endpoints as Admin UI/web clients, see `docs/tools/cli.md`.
- **No execution feedback channel**: an externally executed but failed action (e.g. the lock already lifted elsewhere in the meantime) remains logged at the executing service, `ApprovalRequest.status` stays `"approved"` — see ADR 0022 "Consequences".
- **Permission/role changes wired up since P17-S3**: `POST /role-assignments` checks `permission.role_assignment.create` via the same mechanism (14.2 "permission change", one of the three action types gated by default by the eGov package, see `packages/egov/`) — response `RoleAssignmentActionResult` (`status`/`role_assignment`/`approval_request_id`), the same envelope pattern as with scope locks. For lack of its own requester field on `RoleAssignmentCreate`, `initiated_by` is the `principal_id` (the person who is to receive the role) — the same compromise as with the scope locks. Approved assignments are carried out in the same self-consumption branch of `approval_consumer.py` as scope locks/emergency shutdown.
- **Role creation wired up since Post-Roadmap Phase 32 Session 1** ([ADR 0130](../adr/0130-approval-config-self-gated-role-creation-four-eyes.md)): `POST /roles` checks `permission.role.create` the same way — response `RoleActionResult` (`status`/`role`/`approval_request_id`). Unlike `RoleAssignmentCreate`, `RoleCreate` has no actor field at all, so `initiated_by` reuses the already-mandatory `X-DMS-Principal` header (the same one the baseline `admin.user_management` check consumes) rather than a body field.
- **`required_permission` (4.6, since P6-S5)**: a generic extension of `ApprovalActionConfig` — if set, both `initiated_by` and `approved_by` must hold this capability per `GET /effective-permissions/.../root` (in addition to the initiator≠approver rule), otherwise `403` (`MissingRequiredPermissionError`). Fixed to `breakglass.approve` at startup for `auth.superuser.activate` (superuser break-glass, see below and `docs/services/auth-service.md`) — a stricter implementation of "two different members of a permission group" (4.6) than the mere "any second person" from 4.3. Remains `null` for scope locks/force unlock, unchanged behavior. **Since P70-S2** ([ADR 0204](../adr/0204-p70s2-declassification-build.md)): fixed to `admin.declassification` for `document.classification.declassify` (document-service, 14.2) — the SAME shared-capability shape as break-glass, not two distinct initiator/approver capabilities (a real design mistake caught by that session's own tests: the caller must pass the authenticated principal, already verified to hold this capability, as `initiated_by` — not an unrelated attribution field — or `create_approval_request` itself rejects it with `403` before an approver is ever involved).

## Approver notification (P90-S3, [ADR 0247](../adr/0247-approver-notification-and-role-based-recipients.md))

`_request_approval` resolves who is told about the new request (`repository.resolve_approval_recipients`)
and puts the list into `permission.approval.requested`: `recipients` (principal ids),
`recipient_source` and `recipients_truncated`. notification-service delivers.

**Order:**
1. the action type's `recipient_role` (new column);
2. the holders of its `required_permission`;
3. the holders of `approval.notify`, a new seeded role "approval-recipients" ("Freigabe-Benachrichtigung")
   for the "any second person" case.

**Holders:**
- user principals with the role at root, directly or through a real group;
- not "everyone", not service principals, never the initiator;
- at most 50.

It only decides who is told, never who may decide.

## Acting Identity (P85-S2, [ADR 0240](../adr/0240-acting-identity-from-verified-principal.md))

The four-eyes routes, scope locks and maintenance mode take the acting person from the request principal
(`require_acting_identity` from `dms-common`), no longer from the body:
- **Approval requests:** `initiated_by`, `approved_by` and `rejected_by` come from the principal. Before,
  someone could approve their own request by typing another name.
- **Rejecting** now needs the same entitlement as approving: the action type's `required_permission`.
  Before, anyone could reject any pending request. The initiator may always withdraw their own request.
- **Scope locks and maintenance mode:** the same applies to `locked_by`/`released_by` (scope locks) and
  `triggered_by`/`lifted_by` (maintenance mode). The superuser check for lifting runs on the principal.
- **Services acting for a user** (the approval clients of auth, config, document, folder, migration,
  query and workflow) send their own name plus `X-DMS-On-Behalf-Of: <user>`. The user becomes the
  initiator, and the `permission.approval.requested` event carries the service as `actor` and the user as
  `on_behalf_of`. A `system:*` or service initiator is simply the service itself.
- **The former body fields** were ignored during P85 and removed from the request schemas in P85-S5.
  Some request bodies are now empty; they stay accepted so older clients keep working.
- **No principal on these writes means `401`.**

## Domain-Separated Admin Roles (4.6, since P6-S5)

**Since P85-S2:** `domain-admin-document-locks` ("Dokumentsperren-Verwaltung", `admin.document_lock`) for document-service's force-release, which had no permission check before.

Native to the system (not Keycloak realm roles) — full architectural rationale in [ADR 0023](../adr/0023-superuser-breakglass-and-domain-admin-accounts.md). `repository.ensure_domain_admin_roles` idempotently seeds all `DOMAIN_ADMIN_ROLES` rows on every startup (if not already present, checked by name):

| Role | Capability | Associated technical account |
|---|---|---|
| `domain-admin-users` | `admin.user_management` | `users-admin` (created since P6-S5, `auth-service`) |
| `domain-admin-config` | `admin.object_config` | `config-admin` (created since **P6-S6**, `auth-service`) |
| `domain-admin-storage` | `admin.storage` | none yet |
| `domain-admin-license` | `admin.license` | none (enforcement directly in `license-service`, since **P9-S1**, see below) |
| `domain-admin-query-console` | `admin.query_console` | none (enforcement directly in `query-service`, since **P8-S1**, see below) |
| `domain-admin-query-console-manipulate` | `admin.query_console.manipulate` | none (enforcement directly in `query-service`, since **P8-S2**) |
| `domain-admin-deletion` | `admin.deletion` | none (since **Post-Roadmap Phase 39 Session 1**, [ADR 0150](../adr/0150-domain-admin-deletion-capability-migration.md) — enforcement in `document-service`'s `GET /documents/deleted?scope=admin`/`POST /documents/{id}/purge` regular branch and `folder-service`'s structurally identical `GET /folders/deleted?scope=admin`/`POST /folders/{id}/purge`, replacing the previous `trash_hard_delete_admin_role` string-role setting on both services; `user-ui`'s `TrashPane` shows/hides the full-trash tab accordingly) |
| `domain-admin-deletion-vs` | `admin.deletion_classified` | none (since **Post-Roadmap Phase 32 Session 4**, [ADR 0133](../adr/0133-document-service-classified-deletion-capability.md) — enforcement in `document-service`'s `GET /documents/deleted?scope=admin_classified`/`POST /documents/{id}/purge` classified branch, replacing the previous `classified_trash_hard_delete_admin_role` string-role setting; `user-ui`'s `TrashPane` shows/hides the classified-trash tab accordingly) |
| `breakglass-approver` | `breakglass.approve` | none (real humans, manually assigned) |
| `domain-admin-emergency` | `system.not_shutdown.trigger` | none (since **P6-S6**, real humans, manually assigned — see "Emergency Shutdown" below) |
| `domain-admin-virus-scan` | `admin.quarantine` | none (since **Post-Roadmap Phase 19 Session 8**, [ADR 0073](../adr/0073-ocr-rendering-virus-scan-rbac.md) — enforcement directly in `virus-scan-service`, replacing its previous plain `X-DMS-Roles` gate) |
| `domain-admin-legal-hold` | `admin.legal_hold` | none (since **Post-Roadmap Phase 19 Session 10**, [ADR 0075](../adr/0075-legal-hold-rbac.md) — enforcement in `document-service`/`folder-service`, `user-ui`'s `RetentionPanel`/`FolderRetentionModal` show/hide the action button accordingly) |
| `domain-admin-teamspaces` | `admin.teamspace_management` | none (since **Post-Roadmap Phase 22 Session 5**, [ADR 0090](../adr/0090-teamspaces-admin-overview.md) — enforcement directly in `teamspace-service`'s new `GET /admin/teamspaces`, `admin-ui`'s new `/teamspaces/` page) |
| `domain-admin-classification` | `admin.classification` | none (since **Post-Roadmap Phase 31 Session 3**, [ADR 0114](../adr/0114-per-document-classification-level.md) — enforcement in `document-service`'s new `PUT .../classification-level`, deliberately separate from `admin.object_config`; `user-ui`'s new `ClassificationPanel` shows/hides the raise action accordingly) |
| `domain-admin-records-quarantine` | `admin.records_quarantine` | none (since **Post-Roadmap Phase 31 Session 5**, [ADR 0116](../adr/0116-records-quarantine-destruction-scheduling.md) — enforcement in `document-service`'s new `POST /records-quarantine`/`.../release`/`GET /records-quarantine`, deliberately a new domain rather than reusing `admin.legal_hold` — opposing responsibilities, same reasoning ADR 0075 gives for legal hold's own domain) |
| `domain-admin-pseudonymization` | `admin.attribute_pseudonymization` | none (since **Post-Roadmap Phase 41 Session 2**, [ADR 0156](../adr/0156-attribute-pseudonymization-reversible-vault.md) — enforcement in `document-service`'s new `POST /documents/{id}/attributes/{name}/pseudonymize`) |
| `domain-admin-pii-reveal` | `admin.attribute_reveal` | none (since **Post-Roadmap Phase 41 Session 2**, [ADR 0156](../adr/0156-attribute-pseudonymization-reversible-vault.md) — enforcement in `document-service`'s new `POST .../reveal`, deliberately a SEPARATE domain from pseudonymization above — reduces vs. re-exposes personal data, opposing risk profile, same reasoning ADR 0075 gives for legal hold vs. deletion) |
| `domain-admin-user-tracking` | `admin.user_tracking` | none (since **Post-Roadmap Phase 41 Session 3**, [ADR 0157](../adr/0157-fine-grained-user-tracking-privileged-accounts.md) — enforcement in `auth-service`'s new `PUT /user-tracking-config/{principal_id}`/`PUT /user-tracking-retention-config`) |
| `domain-admin-user-tracking-view` | `admin.user_tracking_view` | none (since **Post-Roadmap Phase 41 Session 3**, [ADR 0157](../adr/0157-fine-grained-user-tracking-privileged-accounts.md) — enforcement in `auth-service`'s new `GET /user-tracking-sessions`, deliberately a SEPARATE domain from the toggle above — same reasoning as pseudonymization vs. reveal) |
| `domain-admin-migration` | `admin.migration_management` | none (since **P59-S5**, [ADR 0182](../adr/0182-migration-service-transfer-and-pairing-authorization.md) — enforcement in `migration-service`'s `POST`/`DELETE /paired-installations`) |
| `domain-admin-config-read` | `admin.config_read` | none (since **P61-S3**, [ADR 0188](../adr/0188-config-service-export-gating-search-facet-leak-and-query-limit-clamp.md) — enforcement in `config-service`'s `GET /config/export`/`POST /config/compare`, deliberately a SEPARATE domain from `domain-admin-config`/`admin.object_config` above — read vs. write, same reasoning as pseudonymization vs. reveal) |
| `domain-admin-declassification` | `admin.declassification` | none (since **P70-S2**, [ADR 0204](../adr/0204-p70s2-declassification-build.md) — enforcement in `document-service`'s `POST /documents/{id}/classification-level/declassify`; this same capability is ALSO this action type's `required_permission`, checked again on whoever approves — see "Four-Eyes Principle" above) |
| `domain-admin-folder-config` | `admin.folder_config` | none (since **P71-S2**, [ADR 0206](../adr/0206-p71s2-forensic-trace-coverage-bundle.md) — enforcement in `folder-service`'s new `PUT /audit-trace-config`; deliberately a new domain rather than reusing `admin.retention`, which covers a materially different concern) |

`domain-admin-users` and (since **P6-S6**) `domain-admin-config` have their own technical Keycloak account (`auth-service`'s `/users` or `workflow-service`'s process-definition endpoints, Admin UI gating). `domain-admin-query-console`/`-manipulate` (since **P8-S1**/**P8-S2**) as well as, since **P9-S1**, `domain-admin-license` are likewise actually enforced, but **without** their own technical account — the respective service checks the role assignment directly via `GET /effective-permissions/{principal}/root`, no dedicated account needed (see `docs/services/query-service.md`/`docs/services/license-service.md`). The remaining ones are predefined ("shipped by default", 4.6), but without an account/enforcement. `breakglass-approver` and (since P6-S6) `domain-admin-emergency` deliberately get no automatic account — the four-eyes rule from 4.6, or the trigger permission from 4.8, requires a real, individually attributable person, not a shared technical identity; assignment to actual humans happens via the existing, self-gated `POST /role-assignments` usage in the Admin UI.

## `POST /resources` under a concurrent registration (P105-S6)

The endpoint checks for the node and then inserts it. When the structure event's consumer registers the
same node in between (a folder created a moment ago, then registered synchronously by import-service or
a test), the insert hit the primary key and the endpoint answered `500`. Since P105-S6 it rolls back and
answers with the node that now exists, as an idempotent call should
(`test_registering_a_resource_survives_a_concurrent_registration`).

## Access Roles „Lesen", „Bearbeiten", „Vollzugriff" (P105-S3, [ADR 0283](../adr/0283-third-party-migration-import-service-scoping.md))

Seeded beside the domain-admin roles (`repository.ACCESS_ROLES`), for assignment on a folder or
document:

| Role | Permissions |
|---|---|
| Lesen | `folder.read`, `document.read` |
| Bearbeiten | + `folder.write`, `document.write`, `document.annotate` |
| Vollzugriff | + `folder.delete` |

import-service maps a legacy system's read/write/delete/full rights to them by default (each run's
mapping can name other roles). Editable like any role, never deletable (`protected_role_names`).
Seeded once by name: an installation with its own role of the same name keeps it.

## Emergency Shutdown (4.8, since P6-S6)

System-wide emergency lock + maintenance mode — full architectural rationale in [ADR 0024](../adr/0024-not-shutdown-gateway-enforced.md). In short:

- **Trigger** (`POST /maintenance-mode/trigger`): **always** directly checks the `system.not_shutdown.trigger` capability on `triggered_by` via a new `repository.require_capability()` function extracted from `_require_permission_if_configured` — unlike the previous four-eyes cases (scope locks, break-glass), there is here a baseline permission check even **without** the four-eyes principle activated, since 4.8 literally requires "freely configurable who may trigger it". If `ApprovalActionConfig("system.not_shutdown.trigger").requires_approval` is set (default `false`, **not** hardcoded to `true` like break-glass), the actual activation instead runs through the existing four-eyes mechanism (P6-S4).
- **Lift** (`POST /maintenance-mode/lift`): only the currently active superuser (4.6) may lift it — checked via a new `auth_client.py` (`GET /superuser/status` on the Auth Service, extended by `principal_id`). `403` if no superuser is active or `lifted_by` does not match their `principal_id`. **The Permission Service's first cross-service call in this direction** (the Auth Service has already called the Permission Service since P6-S5) — deliberately no Docker Compose `depends_on` for this, since the call is at request time, not at its own startup (see ADR 0024). Since P63-S1 (below), this same client's `get_active_superuser()` is also on the hot path of every `_require_role_management`-gated write (`POST`/`PUT /roles`, `POST /role-assignments`, `PUT /approval-config/*`), not just this one lift endpoint. **Since Phase 79 Session 3**: this client's own `httpx.AsyncClient` timeout was lowered from the generic `30.0`s to a dedicated `3.0`s — it has exactly one caller (`_is_active_superuser`, already fails safe on any exception), and a hung/unreachable auth-service previously meant every one of those writes could silently wait up to 30s before falling back, a real (if rare) latency risk in production during an auth-service restart, and the structural root of `auth-service`'s own occasionally-flaky test runs against a deliberately-stopped auth-service container.
- **Self-consumption**: with approval enabled, this service consumes `permission.approval.approved` for `action_type="system.not_shutdown.trigger"` itself (a third branch in `approval_consumer.py`, same principle as scope locks).
- **The lock is not enforced here but by the gateway** (`docs/services/gateway-service.md`) — this service only delivers the state (`GET /maintenance-mode`) and the activation/lifting logic.

## Batch Check (since P5-S4, Search Service)

`POST /check/batch` (body: `{principal_id, permission, access_type, resource_ids: [...]}`, response: `{results: {resource_id: bool}}`) was added for the new Search Service: a search result list can involve many different folders, and the existing `GET /check` only checks one principal/resource/permission triple per call — many individual roundtrips would be impractical for a results page. The implementation repeats exactly the same logic as `/check` (including the scope-lock overlay) in a loop over the (deduplicated) `resource_ids` — each pass hits the already existing `effective_permission_cache`, so there is no expensive recomputation despite the loop; a mega SQL query would be overengineering for the scope relevant here (search result pages, not bulk operations). Search Service uses folder `resource_id`s (not document IDs) as the object to check — documents are not themselves permission resources, see `docs/services/search-service.md`.

## Inheritance Algorithm

Starting from the requested resource, the ancestor chain (`parent_id`) is walked upward, and the principal's assignments are collected at every node. A node with `inherit=false` ends the walk-up **after** evaluating its own assignments — standard DMS behavior (SharePoint/Alfresco), as required by Concept 4.1.

## "everyone" Group (Post-Roadmap Phase 19, since Session 2, see [ADR 0067](../adr/0067-everyone-gruppe-permission-service.md))

`principal_type="group"` was pure schema decoration until this session — `_collect_effective_roles` only checked
`RoleAssignment.principal_id == principal_id`. Since Session 2, at every traversed
resource node it additionally checks whether an assignment with `principal_type="group",
principal_id="everyone"` exists — **every** authenticated principal is thereby implicitly considered a
member, regardless of their own `principal_id`. The inheritance algorithm itself (ancestor chain,
`inherit=false` stops the walk-up) applies identically to "everyone" assignments as to individual assignments.

- **`repository.ensure_everyone_role`** (bootstrap, lifespan, the same idempotent pattern as
  `ensure_domain_admin_roles`) creates both the `Role("everyone")` and its `RoleAssignment` at the
  root resource — unlike domain admin roles, "everyone" has no external account to which the
  assignment could otherwise be attributed.
- **Currently seeded permissions**: `users.lookup`, `users.directory` — these correspond to the two endpoints
  hardcoded as open in `auth-service` since P14-S6/P15-S4 (`GET /users/lookup`, `GET
  /users/directory`, previously without any RBAC check). **This session does not yet change `auth-service` itself**
  — the actual conversion of the two endpoints to a real `has_permission` check follows
  in P19-S3. **Since P19-S5** ([ADR 0070](../adr/0070-case-service-rbac.md)) additionally `case.read`/
  `case.write` — `case-service` previously had no permission check at all; the extension preserves the
  previous de-facto-open behavior. **Since P19-S7** ([ADR 0072](../adr/0072-archival-reporting-rbac.md))
  additionally `archival.read`, `archival.write`, `reporting.read`, `reporting.write`,
  `reporting.forensic_trace` — the same principle for `archival-service`/`reporting-service`. **Since P19-S8**
  ([ADR 0073](../adr/0073-ocr-rendering-virus-scan-rbac.md)) additionally `ocr.read`, `ocr.write`,
  `rendering.read`, `rendering.write` — the same principle for `ocr-service`/`rendering-service`.
  **Deliberately NOT included**: `admin.quarantine` (`virus-scan-service`, the same session) — unlike
  the others, the quarantine area was already, before P19-S8, a real permission restricted to a
  dedicated role (`domain-admin-virus-scan`), not a previously de-facto-open gap. **Since Post-Roadmap
  Phase 38 Session 4** ([ADR 0149](../adr/0149-teamspace-permission-anchoring-broad-rbac-retrofit.md))
  additionally `document.read`, `document.write`, `folder.read`, `folder.write` — `folder-service`'s
  core CRUD and `document-service`'s primary document paths previously had no permission check at all
  (a materially different case from every entry above: not "checked but too permissive," these two
  services simply never called this service for their main endpoints). **Deliberately NOT included this
  time either**: the five dedicated permissions this same session introduced for pre-existing narrower
  gates that used to reuse these two strings (`folder.document_reference.read`/`.write`,
  `document.share_link.read`, `document.webdav_edit.write`, `document.redaction.read`,
  `document.export.read`) — see each service's own docs for why. **Important for
  future extensions of this list**:
  `ensure_everyone_role` does NOT automatically update an already-created "everyone" role (no
  migration mechanism, see its docstring) — on an already running installation, a new permission
  must be manually applied once via `PUT /roles/{id}`.
- ~~No complete group management system: `"everyone"` is the only reserved
  group identifier, no custom groups with their own membership management.~~ — **partially
  fixed in Post-Roadmap Phase 22 Session 2**, see "Admin-Creatable Groups" below. Real
  AD group synchronization (concept extension "AD group → internal role mapping rule engine", **Phase
  24 Session 2**) remains a separate, still-open point — the groups added here are
  purely manually admin-maintained, no automatic reconciliation with an external directory service.

## Admin-Creatable Groups (Post-Roadmap Phase 22 Session 2)

Extends the hardcoded "everyone" group described above with real, admin-managed groups with
explicit membership. Unlike `"everyone"` (implicit membership for every authenticated
principal, no own data row), every group created via `POST /groups` needs explicit
`group_membership` rows (`POST /groups/{id}/members`) to be effective.

- **`_collect_effective_roles`** collects, once, before traversing the resource ancestor chain, all
  `group_id`s the requested `principal_id` belongs to via `group_membership` (`_group_ids_for_
  principal`), and at every node additionally treats, in addition to `principal_id == principal_id` and the
  "everyone" condition, every assignment with `principal_type="group", principal_id IN (member groups)` as
  matching. A role assignment to a group (instead of to each individual principal) thereby applies to
  every enrolled member.
- **Same self-gating as `POST`/`PUT /roles`** (ADR 0071, `admin.user_management`) for
  `POST`/`DELETE /groups` and `POST`/`DELETE /groups/{id}/members` — a group is ultimately just another
  building block of permission management. `GET /groups`/`GET /groups/{id}/members` remain deliberately
  ungated, same rationale as `GET /roles`.
- **Adding a member is idempotent** (a second `POST` with the same `principal_id` returns the
  already existing membership instead of a duplicate error) — matches the otherwise deliberately
  low-error style of this service (cf. `ensure_everyone_role`).
- **Deleting a group** also removes its `group_membership` rows, but deliberately does NOT check whether
  `RoleAssignment` rows still reference this group ID (no FK from `role_assignment` to `group`,
  `principal_id` is a free-form string there) — an orphaned assignment simply no longer matches any
  principal afterward, the same behavior as a group that was never assigned any members. Consistent with
  `Role`, which likewise has no delete endpoint/reference check.
- **Every membership/deletion change invalidates the cache of the principals it affects** (since
  P95-S1d the member, or the members of a deleted group, not the entire cache; see ADR 0263). A removed
  member thereby immediately loses the permissions held via the group, not only at the next independent
  cache clear.
- **Admin UI integration**: `apps/admin-ui`'s `UserManagement` page got a new section
  "Groups" (see `docs/services/admin-ui.md`).
- **`is_org_unit` marker** (Post-Roadmap Phase 35 Session 1, [ADR 0143](../adr/0143-org-unit-marker-and-org-hierarchy-grant-admin-visibility.md)):
  a `Group` can now be flagged as an organizational unit — see "Org-Hierarchy Foundation Put to Use"
  below for what this changes. `PATCH /groups/{id}` (new, same self-gating) is the first update endpoint
  `Group` has ever had; `name`/`description` remain immutable after creation.

## Directory Groups (P105-S9, [ADR 0284](../adr/0284-identity-completion-directory-saml-kerberos-scoping.md) Decision 3)

auth-service mirrors the AD/LDAP groups Keycloak's group mapper imports (when the directory's
„groups mirror" is on) as ordinary `Group` rows, so they can hold role assignments on folders and
documents like any group.

- **Columns:**
  - `source` — `local` (default) or `directory`;
  - `external_id` — the directory's object GUID, so a rename in AD keeps the group and its
    assignments;
  - `in_directory`.
  All three are returned by `GET /groups`. `ALTER TABLE … ADD COLUMN IF NOT EXISTS` runs at startup.
- **`PUT /directory-groups`** (`repository.mirror_directory_groups`) makes the directory groups equal to
  the given set:
  - **new id:** a new group;
  - **known id:** follows a rename and gets exactly the given members. Only the members that change
    are invalidated (P95-S1d), and each change is the event `permission.group.member_added`/`_removed`
    with `actor="system:directory-sync"`;
  - **no longer given:** loses its members. It is deleted unless role assignments point at it; then it
    stays as `in_directory=false` („nicht mehr im Verzeichnis") until it returns or the assignments go;
  - **name conflict:** a name a local group already holds gets the suffix „(Verzeichnis)"; the local
    group keeps its name (`conflicts`).
- **Read-only:**
  - adding or removing members of a directory group, or deleting it, answers `409`;
  - the `is_org_unit` flag stays an admin's choice.
- **Manual membership changes** of local groups are audited too since this session
  (`permission.group.member_added`/`_removed`, `source: "local"`, the admin as actor).
- **Usable like any group:**
  - role assignments, import-service's principal mapping (by name or id);
  - the teamspace binding, which reads the Keycloak group of the same name through auth-service.

## Org-Hierarchy Foundation (14.2, Post-Roadmap Phase 31 Session 9, [ADR 0120](../adr/0120-org-hierarchy-supervisor-dag-groups-as-org-units.md))

`SupervisorAssignment` (`principal_id`, `supervisor_principal_id`) records a principal's direct
supervisor(s) — prerequisite for P31-S10 (dynamic org-hierarchy-based access grants) and P31-S11
(supervisor/team task oversight view). Per the plan's own explicit call to validate the shape against real
org-chart forms before committing, this was a **user-decided data-model choice**, not an assumed default —
see ADR 0120 for the full reasoning.

- **A DAG, not a tree**: a principal may have more than one direct supervisor (dotted-line/matrix
  reporting) — unlike `ResourceNode`'s single-parent resource hierarchy above, there is no single
  `parent_id` column here, only edges.
- **`repository.get_supervisor_chain`** (backing `GET /supervisor-chain/{id}`) is a breadth-first union of
  every upward path, not a single-line walk — two supervisors whose own chains reconverge onto a shared
  ancestor contribute that ancestor only once. This is the concrete meaning P31-S10 must use for "grant
  the full supervisor chain access": a set of grantees, not an ordered escalation sequence.
- **Cycle prevention at write time**: `create_supervisor_assignment` rejects self-supervision (`422`) and
  any edge that would close a loop in the existing DAG (`409`, checked by testing whether the principal is
  already in the candidate supervisor's own chain) — a cycle would corrupt the chain resolution P31-S10
  depends on. Idempotent on an exact duplicate, same precedent as `add_group_member`.
- **Same self-gating as `POST`/`DELETE /groups`** (`admin.user_management`) for the write endpoints; the
  two `GET` endpoints stay ungated, same rationale as `GET /groups`/`GET /role-assignments` — org-structure
  shape is no more sensitive than group membership already exposed.
- **Deliberately no cache invalidation call** — unlike `Group`/`GroupMembership`, this table doesn't feed
  `_collect_effective_roles`/the permission cache (same as `Delegation`, which likewise never invalidates
  it); P31-S10 is expected to query it directly at grant-resolution time rather than folding it into the
  existing cached-role machinery.
- **Org units are deliberately NOT a new concept here** — by explicit user decision, P31-S10 will resolve
  "the assignee's/creator's org unit" via the existing `Group`/`GroupMembership` rather than a second,
  competing grouping mechanism (see ADR 0120 "Consequences" for the open question this leaves for that
  session: how to pick *which* group counts as "the" org unit for a principal in several — resolved in
  Post-Roadmap Phase 35 Session 1 via `Group.is_org_unit`, [ADR 0143](../adr/0143-org-unit-marker-and-org-hierarchy-grant-admin-visibility.md)).
- **Admin UI integration**: `apps/admin-ui`'s `UserManagement` page got a new section
  "Organisations-Hierarchie" (see `docs/services/admin-ui.md`) — create/list/delete assignments plus a
  chain-lookup tool, same page and pattern as Groups.

## Structure Synchronization (Contract Confirmed Since P3-S3)

The Folder Service (P3-S3) implements exactly the contract provisionally assumed in P2-S2 — no adjustment needed. `structure_consumer.py` subscribes to `settings.structure_subjects` (default `["folder.>", "case.>"]`, `case.>` added Post-Roadmap Phase 35 Session 2 — see below) via `NatsEventBusClient(ensure_stream=False)`:

| event_type (suffix) | payload |
|---|---|
| `*.resource.created` | `{resource_id, parent_id, resource_type}` |
| `*.resource.moved` | `{resource_id, new_parent_id}` |
| `*.resource.deleted` | `{resource_id}` |

Verified live end-to-end (P3-S3): a folder created via the real Folder Service API immediately appears as a `ResourceNode` in this service, including the correct `parent_id`.

**No stream at startup** (since P105-S42, [ADR 0288](../adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md)): if no stream exists yet for a configured subject (no producer has run - a fresh event bus, e.g. a new tenant installation), `dms-eventbus-client` keeps looking in the background and subscribes from the stream's start once it appears, so no structure event is lost. Before, the subject was skipped until the next restart, which lost a fresh tenant's first folders.

**Second producer since Post-Roadmap Phase 35 Session 2** ([ADR 0144](../adr/0144-case-per-case-resource-type.md)): `case-service` now also publishes `case.resource.created` per case (`resource_type="case"`, `parent_id="root"`), the identical contract above under the `case.>` prefix — `structure_consumer.py` itself needed no code change, only the `structure_subjects` config addition, confirming the contract's own "any producer can plug in" design.

- **`POST /resources`** (new at the time) — a SYNCHRONOUS, REST-based counterpart to the `"*.resource.created"` event above, added specifically for `case-service`'s own per-case checks: at the time, unlike `folder-service` (whose own CRUD did not yet self-check per-resource), `case-service`'s endpoints self-check immediately, and a purely event-driven registration would leave a race window where a freshly created case is briefly unreadable by anyone (an unregistered `resource_id` denies every check outright, no fallback to `root`). Shares `repository.create_resource_node`'s idempotent create-if-missing logic with the event handler — a second call for an already-registered `resource_id` never overwrites its `parent_id`/`resource_type`. Deliberately ungated, same reasoning as `POST /org-hierarchy-grants` (ADR 0121): no internal service-to-service auth exists anywhere in this project, and the event bus this endpoint mirrors carries no auth either. **Two more consumers since Post-Roadmap Phase 38 Session 4** ([ADR 0149](../adr/0149-teamspace-permission-anchoring-broad-rbac-retrofit.md)): `folder-service` itself now uses it at startup to register `inbox`/`outbox` (bootstrapped directly into its own DB, never went through the async event), and `teamspace-service`'s `ensure_isolated_resource` uses it (together with `PATCH /resources/{id}`'s `inherit` toggle, same reasoning as below) to anchor a teamspace's root folder — `folder-service`'s own CRUD now DOES self-check per-resource too (see "'everyone' Group" above), so the "unlike folder-service" framing above is now historical, not current. **`create_resource_node` gained a `parent_id` safety net in Post-Roadmap Phase 39 Session 4** ([ADR 0154](../adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md)): found via live verification of `document-service`'s new startup backfill loop against this project's own dev database — a real, pre-existing folder had no `ResourceNode` of its own (a consequence of `folder-service`'s purely event-driven registration having no synchronous guarantee), so registering anything under it as `parent_id` raised an unhandled `ForeignKeyViolationError`. Now falls back to `root` with a logged warning instead, protecting every caller (this endpoint, the NATS handler, and any future one), not just the new backfill loop.

- **`ON DELETE CASCADE` on `resource_node.parent_id` (Phase 51 Session 1)** — the DELETE-side counterpart to the CREATE-side safety net directly above, and it took exactly as long to notice: ADR 0154 (Post-Roadmap Phase 39 Session 4) gave documents their own per-document `ResourceNode`, parented to their containing folder's — but the `*.resource.deleted` handler's plain `session.delete(node)` was never updated to account for a parent that might still have live children at delete time. A folder hard-deleted while a still-trashed (not yet purged) document inside it still had its own `ResourceNode` hit an unhandled `ForeignKeyViolationError` on every JetStream delivery attempt (redelivered indefinitely, since the handler doesn't ack on failure — see "Events" below) — the folder's node dangled **forever**, not just for a race window, since the underlying FK violation never resolved itself on retry. Live-verified consequence, found during the Phase 51+ gap-analysis round: `cmis-connector`'s `test_delete_tree_cascades_documents_and_subfolders` expected `GET /documents/{id}` to `403` for everyone afterward (the intended, ADR-0149-documented residual: an orphaned resource fails closed) but actually got `200`, since the ancestor walk from the still-existing document node successfully reached the still-undeleted folder node and inherited "everyone"'s root-level grant — the opposite of the intended fail-closed behavior, and a genuine, if narrow, authorization exposure (briefly-or-indefinitely-too-permissive, not merely too-restrictive). Fixed at the database level (`ON DELETE CASCADE`, migrated via the same ad-hoc `ALTER TABLE` pattern as every other schema change in this service — Postgres has no `ALTER CONSTRAINT ... ON DELETE CASCADE`, drop-and-recreate is the only way) rather than special-casing this one call site, so any resource hierarchy of any depth self-heals: deleting a node now also removes every descendant's node, not just its own row.

- **Role assignments and scope locks on a deleted resource (P98-S1, [ADR 0268](../adr/0268-trash-purge-bottom-up.md))**:
  - These two FKs have no `ON DELETE CASCADE`. A `*.resource.deleted` for a folder that still carried a
    role assignment failed on `role_assignment_resource_id_fkey`, and JetStream redelivered it forever.
    That blocked every later structure event, so new folders stayed unregistered and were refused (`403`).
  - It surfaced once folder-service's trash expiry worked again: 497 stuck folders were purged at once.
  - `repository.delete_resource_subtree` now removes the assignments and locks of the node and all its
    descendants, then the node. Descendant nodes go with the parent's cascade.
  - What was removed is logged (`resource_deleted_with_dependents`, with principals).
  - Tests: `test_structure_consumer.py` (2).

## Deputizing During Absence (4.4a, since P14-S11)

Time-limited, scope-restricted transfer of task handling from an absent person (`delegator_principal_id`) to a deputy (`deputy_principal_id`) — deliberately NOT an identity switch: the deputy continues to act under their own account, this record is only the basis for the permission check and the "on behalf of" audit note. Full rationale, in particular why delegation lives here rather than in `workflow-service` and why only `scope_process_definition_ids` is actually evaluated: [ADR 0048](../adr/0048-delegation-lives-in-permission-service-no-task-assignee-retrofit.md).

- **`POST /delegations`** is a self-service endpoint — `delegator_principal_id` always comes from `X-DMS-Principal`; no one can create a delegation on behalf of a third person.
- **`GET /delegations/check`** is the only real enforcement point — `workflow-service`'s `POST .../tasks/{id}/complete` calls it whenever a completion includes `on_behalf_of_principal_id` (see `docs/services/workflow-service.md`).
- **Revocation** (`DELETE /delegations/{id}`) only by the deputized person or (since Post-Roadmap Phase 38 Session 3) a principal holding `admin.user_management` — NOT by the deputy themselves.
- `admin-ui` (`/delegations/`) offers a pure installation-wide overview + admin revocation; creation remains purely self-service (`user-ui`'s `DelegationsPane`). Since Post-Roadmap Phase 35 Session 1 ([ADR 0143](../adr/0143-org-unit-marker-and-org-hierarchy-grant-admin-visibility.md)), an "Origin" column and a filter distinguish self-service delegations from org-hierarchy-derived grants — see "Org-Hierarchy Foundation Put to Use" below.
- **Authorization (Post-Roadmap Phase 38 Session 3)**: both `GET /delegations` (the installation-wide overview branch, no filter or a filter for someone else's principal) and `DELETE /delegations/{id}`'s admin-role branch previously relied on legacy mechanisms — `GET /delegations` had NO check at all beyond the query parameters themselves, and `DELETE` checked a plain `X-DMS-Roles: dms-admin` string comparison (`delegation_revoke_admin_role` setting, now removed). Both now check the real `admin.user_management` capability directly against this service's own `repository` (a self-check via `repository.require_capability`, not an HTTP round trip — `permission-service` has no client to itself) — same "replace, don't supplement, a placeholder mechanism" precedent as P32-S4's `admin.deletion_classified` migration. `GET /delegations` self-service (a caller filtering by their OWN principal) remains ungated, matching `user-ui`'s `DelegationsPane.tsx`, which always filters this way. See [ADR 0148](../adr/0148-admin-ui-authorization-full-alignment.md).

## Org-Hierarchy Foundation Put to Use: Dynamic Access Grants (14.2, Post-Roadmap Phase 31 Session 10, [ADR 0121](../adr/0121-dynamic-org-hierarchy-access-grants-task-claim-and-delegation-reuse.md))

`repository.create_org_hierarchy_grant()` is where P31-S9's org-hierarchy foundation (`SupervisorAssignment`
DAG, reused `Group`/`GroupMembership`) becomes actually consequential: it resolves a deputy SET (not one
hand-picked deputy, unlike self-service delegation above) and creates one `Delegation` row per deputy via
the existing `create_delegation` — no parallel creation path, no new table.

- **`grant_kind="supervisor"`**: every direct supervisor (`list_supervisor_assignments(principal_id=...)`)
  — plural, since P31-S9's DAG allows more than one.
- **`grant_kind="supervisor_chain"`**: the full transitive union (`get_supervisor_chain`) — everyone
  reachable upward, deduplicated across reconverging paths (a diamond shape contributes its shared
  ancestor only once).
- **`grant_kind="org_unit"`**: every member of every `is_org_unit=True` group the principal belongs to
  (`_org_unit_group_ids_for_principal` + `list_group_members`), minus the principal itself (a
  self-delegation would be meaningless). Until Post-Roadmap Phase 35 Session 1
  ([ADR 0143](../adr/0143-org-unit-marker-and-org-hierarchy-grant-admin-visibility.md)), no `is_org_unit`
  marker existed on `Group` (a deliberate P31-S9 decision, ADR 0120) and EVERY group the principal
  belonged to counted, unioned — a principal in no flagged group now yields an empty deputy set, whereas
  it previously granted through whichever unrelated groups happened to exist.
- **An empty resolved deputy set is a graceful, successful empty result**, not an error — same posture as
  `get_supervisor_chain` for a principal with no configured supervisor.
- **Every created `Delegation` row is stamped with `grant_kind`** (Post-Roadmap Phase 35 Session 1, ADR
  0143) — `"supervisor"`/`"supervisor_chain"`/`"org_unit"`, `null` for a self-service delegation. Makes
  `GET /delegations` (and `admin-ui`'s consumer of it) able to tell an org-hierarchy-derived row apart
  from a self-service one, previously only guessable from `scope_process_definition_ids`' shape.
- **Called exclusively by `workflow-service`**, never a browser directly — `POST /instances/{id}/tasks/
  {task_id}/org-hierarchy-grant` there requires an existing task claim first (see
  `docs/services/workflow-service.md` "Task Claim & Dynamic Org-Hierarchy Access Grants"), resolves the
  target principal from the claim (or the process instance's creator, for `org_unit`), and calls this
  endpoint with `scope_process_definition_ids=[process_definition_id]` — the one delegation-scope
  dimension `GET /delegations/check` actually evaluates.
- **`DELETE /org-hierarchy-grants/{id}` is a deliberately separate endpoint from `DELETE /delegations/{id}`**
  — that one requires the caller to BE the delegator or hold the delegation-admin role, an identity
  `workflow-service`'s automated cleanup call (claim released, or task completed) has no natural way to
  present. Both new endpoints are, like `GET /delegations/check`, deliberately ungated — no internal
  service-to-service auth exists anywhere in this project (a documented, accepted gap), and this pair's
  only intended caller is `workflow-service` itself.

## Events

**Consumes:** `folder.>` (contract confirmed, see above); since P6-S4 additionally its own `permission.approval.approved` (self-consumption, see above).
**Publishes** (stream `permission`, `ensure_stream=True`, since P3-S4):

| event_type | payload |
|---|---|
| `permission.scope_lock.created` | `{scope_lock_id, resource_id, locked_by, reason, blocks_read}` |
| `permission.scope_lock.released` | `{scope_lock_id, resource_id, released_by}` |
| `permission.approval.requested` | `{request_id, action_type, initiated_by}` (since P6-S4) |
| `permission.approval.approved` | `{request_id, action_type, initiated_by, approved_by, payload}` (since P6-S4) |
| `permission.approval.rejected` | `{request_id, action_type, initiated_by, rejected_by, reason}` (since P6-S4) |
| `permission.maintenance_mode.activated` | `{triggered_by, reason}` (since P6-S6, 4.8) |
| `permission.maintenance_mode.lifted` | `{lifted_by}` (since P6-S6, 4.8) |
| `permission.delegation.created` | `{delegation_id, deputy_principal_id}` (since P14-S11, 4.4a) |
| `permission.delegation.revoked` | `{delegation_id}` (since P14-S11, 4.4a) |
| `permission.role.created` | `{role_id, name, description, permissions}` (direct-path, since **P71-S2**, [ADR 0206](../adr/0206-p71s2-forensic-trace-coverage-bundle.md); already published on the four-eyes-approved path since Post-Roadmap Phase 32 Session 1) |
| `permission.role.updated` | `{role_id, name, description, permissions}` (direct-path, since **P71-S2**; already published on the approved path since Post-Roadmap Phase 39 Session 2) |
| `permission.role_assignment.created` | `{role_assignment_id, principal_type, principal_id, role_id, resource_id}` (direct-path, since **P71-S2**; already published on the approved path since P17-S3) |
| `permission.role_assignment.deleted` | `{role_assignment_id, principal_type, principal_id, role_id, resource_id}` (since **P71-S2** — no four-eyes precedent exists for this action type at all, `DELETE /role-assignments/{id}` stays ungated as before, `actor` is attribution-only from an optional `X-DMS-Principal` header) |
| `permission.group.member_added` / `permission.group.member_removed` | `{group_id, group_name?, principal_id, source}` (since **P105-S9**: manual changes with the admin as actor, the directory mirror's with `actor="system:directory-sync"`) |
| `permission.group.created` / `permission.group.deleted` / `permission.group.left_directory` | `{group_id, name, source?}` (since **P105-S9**, directory mirror only, `actor="system:directory-sync"`) |

## Self-Registration (Concept 3.2a, since P4-S1)

Registers itself with the registry on startup (`libs/dms-registry-client`: register, periodic heartbeat, deregister on shutdown) — the basis for the API gateway's routing (`docs/services/gateway-service.md`). Opt-in via `DMS_REGISTRY_SERVICE_BASE_URL`/`DMS_SELF_ADDRESS`; without both values the service runs unchanged, without discovery.

## Sensors (Concept 10.1)

None yet — follows in Phase 11.


## Permission Explanation (P96-S2, [ADR 0253](../adr/0253-admin-skill-scoping.md) D1)

`GET /explain/{principal_id}/{resource_id}?permission=&access_type=` explains a decision. It is gated by
`admin.user_management`, because it reveals who holds what where. It walks like `_collect_effective_roles`
and reports for every node:
- its id, type and `inherit`;
- each matching assignment with its source (`direct`, `group:<name>`, `everyone`), its role, and whether
  that role grants the permission;
- the scope locks active there.

Then it gives the verdict with a reason:
- granted at a given node;
- assignments apply, but none of their roles holds the permission (the roles are named; P96-S3, after a
  package role with generic `read`/`write` names was reported as "no matching assignment");
- no assignment along the path;
- inheritance ended at an `inherit=false` node;
- blocked by a scope lock;
- resource not registered.

It is computed fresh, never from or into the cache. The valid cached entry, if any, is reported next to
it (`cached.agrees`), so a stale cache shows up. CLI: `dms permission explain`. Tests: the source and
deciding node of a group assignment two levels up (agreeing with `/check`), broken inheritance, a
blocking lock with `401`/`403` for the endpoint itself, an unregistered resource, a role that lacks the
permission.

## One Read per Check; Replicas (P95-S2b, [ADR 0265](../adr/0265-permission-hot-path-and-replicas.md))

- **One read per check:** `GET /check`, `POST /check/batch` and `GET /effective-permissions/...` read
  through `repository.cached_effective_permissions`. That is one SQLAlchemy Core statement in autocommit,
  returning both generations, the valid cached rows and whether any scope lock is active.
  - Misses go through the unchanged computing path.
  - The scope-lock walk runs only when a lock is active (before, it ran on every single check: two
    queries per ancestor level).
  - A warm check is one statement (test `test_a_warm_check_is_one_database_statement`).
- **Effect, one process:** single check 311 → 488–528/s, CPU 3.2 → 1.9–2.0 ms. Batch of 50 317 →
  346–361/s, CPU 3.1 → 2.8 ms.
- **Replicas:**
  - Compose profile `permission-replicas` (`permission-service-replica`, network alias
    `permission-service`, `PERMISSION_SERVICE_EXTRA_REPLICAS`).
  - Each instance registers under its own IP (`DMS_SELF_ADDRESS: http://{ip}:8000`).
  - Three instances: 1,412 checks/s instead of 437, p50 28 ms instead of 97 ms.

## Batch Check as a Real Batch (P91-S4, [ADR 0259](../adr/0259-listings-show-only-what-the-caller-can-read.md))

`POST /check/batch` reads every cached entry of the principal in one query
(`get_effective_permissions_batch`) and computes only the misses individually. Active scope locks are
loaded once, and the per-resource ancestor walk only runs when any lock is active.
- **Before:** two cache queries plus two queries per ancestor level, per id. A root listing of 810
  folders took about 1 s.
- **Now:** 48 ms.
- **Since P95-S1d** ([ADR 0263](../adr/0263-scoped-permission-cache-and-pool-sizing.md)), the misses are
  computed together as well (`_collect_effective_roles_many`):
  - level by level up the tree, one query for nodes and one for assignments per level;
  - every node's role chain once, shared by its siblings;
  - one role query and one upsert.
  
  A cold listing of 1,000 children: 192 ms instead of 3,744 ms.

## Lane Bindings (P93-S1, [ADR 0249](../adr/0249-changing-running-processes-and-lane-semantics.md))

Two read-only endpoints for workflow-service's lanes:
- `GET /principals/{principal_id}/memberships` - `{groups: [{id, name, is_org_unit}], roles: [names]}`;
  roles directly assigned or through one of the principal's groups (including the implicit "everyone"
  group), on any resource.
- `GET /lane-members?group=…|role=…[&limit=200]` - `{principal_ids}`: a group's members, or a role's
  holders (direct user assignments plus members of assigned groups; "everyone" has no member list).
  `404` unknown group/role, `422` unless exactly one is given.

## Instance Operations Role (P93-S2)

Seeded domain-admin role `domain-admin-workflow-instances` ("Laufende Prozessinstanzen ändern") with the
capability `workflow.instance_modify` - workflow-service's skip / send back / migrate (ADR 0249).

## Audit role and one-time seed steps (P101-S3a, [ADR 0274](../adr/0274-audit-trail-retention-and-offloading.md))

- **New role** `domain-admin-audit` („Audit-Trail und Audit-Archiv"): `audit.read`, `audit.archive`,
  `audit.retention`.
- **`audit.read` left "everyone":** any logged-in user could read the whole audit trail directly. The
  readers (reporting-service, query-service, document-service) now call as their own service, and
  audit-service trusts them for reading.
- **Seed steps:** running installations get this through `SEED_STEPS` / `apply_seed_steps` at startup,
  a named one-time change recorded in `permission.seed_step`, under an advisory lock. An admin who later
  grants the right again deliberately keeps it.
- **Tests:** `test_seed_steps.py` (2).

## Annotation rights (P102-S2, [ADR 0275](../adr/0275-document-annotations.md))

- **`document.annotate`** (share an annotation with a group or everyone) is granted to "everyone",
  like `document.write`; running installations get it through the seed step
  `p102-s2-document-annotate-for-everyone`. `apply_seed_steps` handles `add` as well as `remove`.
- **New role** `domain-admin-annotations` („Anmerkungen moderieren"): `annotation.moderate`.
- **Tests:** `test_seed_steps.py` (now 3).

## Form-letter templates (P102-S5, [ADR 0277](../adr/0277-form-letters.md))

New seeded role `domain-admin-form-letters` („Serienbrief-Vorlagen verwalten") with `form_letter.manage`:
registering, changing and removing templates in document-service. Using a template needs only read
access to its document.

## Narrower invalidation (P101-S4, [ADR 0263](../adr/0263-scoped-permission-cache-and-pool-sizing.md) addendum)

- **Role definitions:** creating a role invalidates nothing; changing or deleting one invalidates only its
  holders (`invalidate_role_holders`, role row `FOR UPDATE`). A role held by "everyone" still clears
  everything.
- **Structure:** moves, deletions and `inherit` changes delete the cache rows of their subtree only
  (`invalidate_subtree`, advisory lock exclusive), and every cache-miss computation holds the lock shared
  until commit (`hold_structure_shared`).
- **Measured:** after an unrelated move a 1,000-child batch stays warm (17 ms instead of 142 ms cold).
- **Sensor:** `permission.cache.invalidations{scope="subtree"}`.
- **Tests:** `test_narrow_invalidation.py` (5).

## Machine principals (P105-S28, [ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md))

- **Table `machine_principal`** (`principal_id`, `label`, `created_at`): the service accounts of
  Fachverfahren clients. They are **not members of the implicit „everyone" group**: they hold only
  the roles assigned to them, never the default-open rights people get (ADR 0067).
- **Where it applies:** the three permission queries (effective roles, `explain`, batch) and
  `principal_memberships` (workflow lanes) leave out „everyone" for them. It is a correlated
  `NOT EXISTS`, so there is no extra round trip. Registering or removing one invalidates that
  principal's cache.
- **API:** `GET /machine-principals` (user management), `PUT`/`DELETE /machine-principals/{id}`. These
  are allowed for auth-service itself (also on an admin's behalf) or a principal with user management.
  Events `permission.machine_principal.set|removed`.
- **Single lookup (P105-S33):** `GET /machine-principals/{id}` for services and role managers; `404`
  when the principal isn't a machine client. integration-service lets only machine clients own webhook
  subscriptions.
- **Consequence:** a machine client sees the root only with a right there; it addresses its folders by
  id (or through CMIS, which lists what it may read).

## Guest principals (P105-S48, [ADR 0288](../adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md))

- **Table `guest_principal`** (`principal_id`, `home_tenant`, `label`, `created_at`): people of
  another tenant that this tenant shared a folder or case with. Like machine principals they are
  **outside „everyone"** (the same `NOT EXISTS`, and `principal_memberships`).
- **Restrictions** (`409`): role assignments only „Lesen" or „Bearbeiten", only on resources of type
  `folder` or `case`, never at the root; no group membership; a machine principal or an existing
  group member can't become a guest.
- **API:** `GET /guest-principals`, `PUT`/`DELETE /guest-principals/{id}`, for auth-service (also on
  an admin's behalf) or user management. Events `permission.guest_principal.set|removed`. auth-service
  sets the mark with a share and removes it only when the person is admitted to the tenant; revoking
  a share leaves it, so the person never falls back into „everyone" while a guest token is alive.

## Sharing right and guest groups (P105-S49, [ADR 0288](../adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md))

- **`folder.share`** in the seeded role „Vollzugriff": whoever has full access to a folder or case may
  share it with another tenant. Running installations get it once through `SEED_STEPS`, which now name
  their role (before, always „everyone"). „everyone" doesn't get it.
- **Guest groups:** a share with a group of another tenant gets a group with `source="guest"` and the
  home group's path in `external_id` (`/t3/Bauamt`).
  - Its role assignments obey the guest rules.
  - Nobody joins by hand (like directory groups, `409`); members are set only through
    `PUT /guest-principals/{id}/groups {group_ids}`, for guests only.
  - `POST /guest-groups {source, label}` (idempotent) and `DELETE /guest-groups/{id}`, for auth-service
    or user management. Events `permission.guest_group.ensured|removed`.
  - A guest's guest-group memberships don't block marking them as a guest. Removing the guest mark
    (admitted to the tenant) drops them.

## Seeded role `service-change-log` (P105-S32, [ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md))

`audit.read` for cmis-connector's change log. The connector assigns it to its own principal at start
(`principal_type=service`, at the root) and passes on only what the CMIS caller may read.

## Seeded role `handover-users` (P105-S35, [ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md))

`integration.handover`: who may hand documents over to a Fachverfahren („An Fachverfahren übergeben“).
Assigned to nobody by default; a hand-over target can narrow it further to named roles, which
integration-service reads from `GET /principals/{id}/memberships`.

## Seeded contact roles (P108-S4, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

- `contacts.read` is part of „Jeder" (everyone). Running installations get it once through the seed step
  `p108-s4-contacts-read-for-everyone`.
- `contacts-editors` „Kontakte pflegen": `contacts.read`, `contacts.write`.
- `domain-admin-contacts` „Kontaktverwaltung": additionally `admin.contacts` (merge, anonymise, delete,
  review, bulk import).
- Neither role is assigned by default. See `docs/services/contact-service.md`.

## Open Points

- ~~Real, custom group membership continues to go unresolved~~ — **admin-defined groups with real membership resolution added in Post-Roadmap Phase 22 Session 2**, see "Admin-Creatable Groups" above. **Reworded during Phase 65+'s gap-analysis round** (the "planned as a standalone Phase 24 Session 2" framing was stale — that phase shipped long ago and was extended twice more, ADR 0153/ADR 0171): AD group → internal **role** mapping is real and live (since **P24-S2**, [ADR 0093](../adr/0093-ad-group-role-mapping-simple-1to1-scope-cut.md), extended by ADR 0153/0171), but it maps straight to roles, bypassing this service's own `Group`/`GroupMembership` model entirely — an AD group membership change does NOT automatically populate/sync an admin-defined `Group`'s membership here. That narrower gap remains genuinely open, no concrete trigger identified.
- More granular cache invalidation: per principal since P95-S1d (ADR 0263). Subtree-scoped invalidation for structure changes (move, delete, `inherit`) remains possible as a later optimization, without changing the API.
- ~~`PUT /approval-config/{action_type}` remains deliberately ungated~~ — **fixed in Post-Roadmap Phase 32 Session 1** ([ADR 0130](../adr/0130-approval-config-self-gated-role-creation-four-eyes.md), supersedes [ADR 0089](../adr/0089-approval-settings-ui-config-endpoint-stays-ungated.md)): self-gated behind `admin.user_management`, same helper as `POST`/`PUT /roles`. The full call-site mapping (rather than the earlier estimate) found the actual blast radius smaller than expected — see ADR 0130 for the per-service breakdown.
- **The four-eyes principle (4.3) has been generically available since P6-S4, since P6-S5 also with optional role binding (`required_permission`)** — wired up for scope locks, Document Service force unlock, superuser break-glass (`auth.superuser.activate`), role assignments (`POST /role-assignments`, since P17-S3) and, since **Post-Roadmap Phase 32 Session 1** ([ADR 0130](../adr/0130-approval-config-self-gated-role-creation-four-eyes.md)), role creation (`POST /roles`, `permission.role.create`) and, since **Post-Roadmap Phase 39 Session 2**
([ADR 0151](../adr/0151-role-update-four-eyes-and-access-type-validation.md)), role update
(`PUT /roles/{role_id}`, `permission.role.update`) — mirroring creation's exact wiring, the precedent
P32-S1 itself said was missing at the time.
- ~~A delegation's `scope_object_type_ids`/`scope_folder_resource_ids` (4.4a, since P14-S11) are currently not evaluated by any endpoint~~ — **fixed in Post-Roadmap Phase 32 Session 2** ([ADR 0131](../adr/0131-delegation-scope-resolution-case-then-document.md)): `workflow-service` now resolves `business_key` (via `case-service`, falling back to `document-service`) before calling `GET /delegations/check`, so both dimensions are genuinely evaluated. `scope_object_type_ids` is exercised by every real circulation-folder process today; `scope_folder_resource_ids` is correctly wired but has no real caller yet, since no process type sets a document-keyed `business_key`. **A fourth dimension, `scope_case_resource_ids`, added in Post-Roadmap Phase 39 Session 4** ([ADR 0154](../adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md)): org-hierarchy grants (`POST /org-hierarchy-grants`) now narrow onto the SPECIFIC case resolved from the triggering instance's `business_key`, in addition to `scope_process_definition_ids` — closes the gap ADR 0121 itself named ("scoped only by `process_definition_id`", the whole process-definition family, even though ADR 0144 gave cases their own real resource type). Exposed on self-service `POST /delegations` too. ~~With no dedicated `user-ui` field yet (`DelegationsPane` exposes no scope dimension at all today, not even the three pre-existing ones).~~ — this claim was already stale when written (`scope_object_type_ids`/`scope_folder_resource_ids` had UI since ADR 0131, above); the `scope_case_resource_ids` field itself gained UI in **Phase 53 Session 2**, same comma-separated free-text idiom as `scope_folder_resource_ids`. ~~Only `scope_process_definition_ids` remains without a `user-ui` field.~~ — **closed in Phase 79 Session 1**, see `docs/services/user-ui.md`'s `DelegationsPane.tsx` bullet. All four scope dimensions now have UI.
- ~~"I deputize for"/"On behalf of" displays (4.4a) show raw principal IDs, not usernames~~ — **fixed in Post-Roadmap Phase 19 Session 4** ([ADR 0069](../adr/0069-rueckwaerts-identitaetsaufloesung.md)): a new `GET /users/{id}` reverse identity resolution endpoint in `auth-service`, `user-ui`'s `DelegationsPane` now uses it for both lists ("My Deputizations"/"I Deputize For").
- ~~No enforcement of who may set/lift scope locks~~ — **fixed in Post-Roadmap Phase 19 Session 6** ([ADR 0071](../adr/0071-permission-service-self-gating.md)): `POST`/`DELETE /scope-locks` now check `locked_by`/`released_by` against `admin.user_management`, before the existing four-eyes branch.
- ~~**No execution feedback channel / no approver notification** for the approval mechanism — see [ADR 0022](../adr/0022-four-eyes-approval-via-events.md) "Consequences".~~ — **closed in P71-S1 and P90-S3**: `notification-service` tells the initiator about `permission.approval.approved`/`.rejected` (P71-S1) and tells the resolved approvers about `permission.approval.requested` (P90-S3, [ADR 0247](../adr/0247-approver-notification-and-role-based-recipients.md)), see `consumer.py`.
- ~~`GET /check` relies on the caller to pass the correct `access_type` (`read`/`write`) — the service itself has no fixed mapping of permission name → access type~~ — **fixed in Post-Roadmap Phase 39 Session 2** ([ADR 0151](../adr/0151-role-update-four-eyes-and-access-type-validation.md)): `GET /check`/`POST /check/batch` now reject (`422`) a `permission` whose `.read`/`.write` suffix contradicts `access_type`. Deliberately still uncheckable for permissions without that suffix (capability-style permissions, `reporting.forensic_trace`) — no maintained lookup table, see ADR 0151 "Rationale".
- ~~`POST`/`GET`/`PUT /roles` and `POST`/`GET`/`DELETE /role-assignments` remain ungated~~ — **`POST`/`PUT /roles` fixed in Post-Roadmap Phase 19 Session 6** (ADR 0071, `admin.user_management`). `GET /roles` as well as all three `/role-assignments` endpoints remain deliberately ungated: `GET /roles` is relied upon by many services for get-or-create-role-by-name, and `POST /role-assignments` would have placed `auth-service`'s bootstrap seeding call (which creates the very first role assignment) in front of the chicken-and-egg problem described in ADR 0023 (see ADR 0071 "Rationale" for confirmation that this problem does not affect `/roles` itself). The actual configuration import that calls `PUT /roles/{id}` in practice was already self-gated before (`config-service`, `admin.object_config`) — since this session it additionally holds `admin.user_management`.
- ~~**No general superuser bypass for `require_capability`** (since Post-Roadmap Phase 19 Session 6, ADR 0071 "Rationale"): only `POST /maintenance-mode/lift` has a hardcoded superuser special check. A break-glass superuser without an explicit `admin.user_management` assignment can, since this session, no longer create/modify roles or set/lift scope locks — a larger, architectural change outside previous sessions.~~ — **fixed in P63-S1** ([ADR 0190](../adr/0190-permission-service-general-superuser-bypass.md)): new `_is_active_superuser`-based bypass, centralized in `repository.require_capability` itself (an `is_superuser` keyword parameter, resolved by the caller in `main.py`), covering all six direct call sites (`_require_role_management`, `create_scope_lock`, `release_scope_lock`, `trigger_maintenance_mode`, and the admin branches of `list_delegations`/`revoke_delegation`) — `lift_maintenance_mode`'s own pre-existing inline version was refactored to reuse the same shared helper. Deliberately NOT extended to the four-eyes-initiation-eligibility check (`_require_permission_if_configured`) — see the ADR's own "Decision" for why bypassing that specifically would undermine the established "superuser doesn't bypass four-eyes" invariant.
- ~~5 of the 7 domain admin roles from 4.6 have no associated technical account~~ — **re-audited in Post-Roadmap Phase 39 Session 1** ([ADR 0150](../adr/0150-domain-admin-deletion-capability-migration.md)): most of the 5 were already actually enforced (directly via role-assignment checks, no technical account needed — same pattern as `domain-admin-query-console`), just undocumented as such; only `domain-admin-deletion` was genuine dead scaffolding, now migrated to real enforcement. `breakglass-approver`/`domain-admin-emergency` remain deliberately without an automatic account (4.6's own accountability requirement, see "Domain-Separated Admin Roles" above), not an open point.
- ~~**Federation Hub (7.4) and plugin instances (3.8) do not exist** (4.8, since P6-S6): maintenance mode can therefore neither "pause federation operations" nor "halt plugin instances" — both effects from 4.8 remain unimplemented...~~ — **closed in Phase 44 Session 3** ([ADR 0164](../adr/0164-maintenance-mode-poll-loop-coverage.md)): both services now exist and both are covered — `federation-hub-service`'s retry poll loop skips its tick while maintenance mode is active (via a NEW, deliberately optional `permission_client`, since this service isn't scoped to one installation — see the ADR for why), and `plugin-orchestration-service` rejects new placement decisions (`503`) during a lockdown, the closest honest analog to "halt instances" this recommendation-only service can build.
- ~~**No system-wide write prohibition beyond the gateway** (4.8, since P6-S6): direct service-to-service write calls bypassing the gateway remain possible during maintenance mode...~~ — **Category B (background poll loops) closed in Phase 44 Session 3** ([ADR 0164](../adr/0164-maintenance-mode-poll-loop-coverage.md)), implementing [ADR 0152](../adr/0152-maintenance-mode-service-to-service-enforcement-scoping.md)'s own recommendation in full: `libs/dms-permission-client` gained `is_maintenance_active()`, rolled out to all nine identified Category B poll loops (archival-service, folder-service, document-service ×3, mail-connector, ocr-service, rendering-service, reporting-service, federation-hub-service) plus `plugin-orchestration-service`'s placement endpoint. ~~**Category A (request-triggered cascading writes) remains open** — ADR 0152's own lower-priority second half, not attempted in this session.~~ — **closed in two rounds**: Phase 51 Session 4 closed `document-service`/`folder-service`'s cascading endpoints (reject during maintenance mode via the gateway-forwarded header); ADR 0152's own later "Update, Phase 56 Session 1" note confirms `case-service`/`migration-service`/`signature-service` closed too (each via `_reject_during_maintenance`). Found and struck during Phase 65+'s gap-analysis round.
- **No elevated audit priority for emergency-shutdown events** (4.8, since P6-S6): `AuditEvent` still has no priority field, see ADR 0023/0024. Re-examined and declined again at P63-S1 and P71-S2 ([ADR 0206](../adr/0206-p71s2-forensic-trace-coverage-bundle.md)). **Re-examined a fourth time and declined again in Post-Roadmap Phase 73 Session 4** ([ADR 0214](../adr/0214-permission-service-emergency-audit-priority-final-decline.md)) — independent research reached the same verdict before cross-checking ADR 0206, still no new trigger found. Four examination rounds, zero changes in verdict; treat as settled unless one of the three concrete conditions ADR 0214 names actually occurs.
- ~~No `is_org_unit` marker on `Group` / no admin visibility for active org-hierarchy grants beyond raw `GET /delegations`~~ — **fixed in Post-Roadmap Phase 35 Session 1** ([ADR 0143](../adr/0143-org-unit-marker-and-org-hierarchy-grant-admin-visibility.md)): see "Admin-Creatable Groups"/"Org-Hierarchy Foundation Put to Use" above.

## Deleting roles and four-eyes configs (P94-S3, [ADR 0261](../adr/0261-hygiene-trusted-service-reads-network-policies-test-debris.md))

- `DELETE /roles/{id}` (`admin.user_management`): removes the role with its assignments, invalidates
  the cache, publishes `permission.role.deleted`. `409` for seeded roles (`repository.protected_role_names`:
  every `domain-admin-*`, `everyone`, `teamspace-member`, `teamspace-manager`), `404` unknown.
- `DELETE /approval-config/{action_type}` (same gate): the type then needs no approval, as any
  unconfigured one.
- Used by `scripts/cleanup-test-debris.py`. Tests: `test_delete_role_removes_it_with_its_assignments`,
  `test_seeded_roles_cannot_be_deleted`, `test_delete_approval_config`.
- **Pending requests left by test suites (P98-S2):**
  - The suites' apps call this live service, so every run added requests: 600+ by P98, nearly all from
    test principals.
  - `cleanup-test-debris.py`'s `approval_requests` step withdraws them through
    `POST /approval-requests/{id}/reject` as their own initiator (an initiator may always withdraw).
    No delete path was added, and the audit trail keeps every request.
  - Rules: initiator plus action type for the fixed test principals. A tracking opt-in
    (`auth.user_tracking_config.update`) counts only if its principal is no real user; with an
    unreadable user list it is left alone.

## Seeded registry role (P108-S6, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

`paper-registry` („Registratur", permission `paper.notify`): its members are told about overdue paper
items. Only a notification: lending, returning and moving need `document.write` on the item. Not
assigned to anyone by default. Created on start like every default role.

## Signing authority (P109-S3, [ADR 0293](../adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md) Decision 2)

- **Rule table** `signing_authority_rule`:
  - `object_type_id` (or every type), `kinds` (`schlusszeichnen`, `billigen`);
  - `principal_type` `role` | `group` with the name;
  - `reserved` (Zeichnungsvorbehalt), `note`.
- **Endpoints:**
  - `GET /signing-authority/rules` (open);
  - `POST` and `DELETE /signing-authority/rules[/{id}]` (`admin.signing_authority`, seeded role
    `domain-admin-signing-authority` „Zeichnungsbefugnisse verwalten"; events
    `permission.signing_rule.created|deleted`, audited).
- **P109-S5:** seeded role `domain-admin-aktenplan` „Aktenplan verwalten" (`admin.aktenplan`) for
  object-type-service's Aktenplan; config-service bootstraps it for the `aktenplan` category.
- **Check:** `GET /signing-authority/check?principal_id=&kind=&object_type_id=…[&any_type=true]` →
  `{allowed, restricted, missing, reserved}`:
  - per type the rules naming it or every type; where some are reserved, only those;
  - a type no rule names is unrestricted;
  - membership by role (directly or through a group) or by group/org unit name.
- **Tests:** `test_signing_authority.py` (1), seed test.
