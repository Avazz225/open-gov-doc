# fleet-management-service

**Responsibility:** Overarching, installation-independent management layer for multiple DMS installations (concept 3a "Central management layer, optional, separate building block"). Not an internal service of any single installation — an operator running/overseeing multiple installations deploys this service independently of them (same architectural pattern as `federation-hub-service`, ADR 0028).

Since P13-S2b, additionally **fleet update orchestration** (3a extension): named installation groups/waves, versioned update plans, staged rollouts using the concept's own five-valued failure decision.

**Concept Reference:** 3a
**Own Postgres Schema:** `fleet` (tables `managed_installation`, `installation_group`, `installation_group_member`, `update_plan`, `rollout`, `installation_run`)

## Architecture Decisions

See [ADR 0037](../adr/0037-fleet-management-service-agent-key-and-gateway-public-routes.md) for the full rationale. Summary:

- **Three capabilities, taken literally from 3a**: health/license overview (`GET /installations/status`), license assignment/renewal (`POST /installations/{id}/license`), central provisioning from a configuration template (`POST /installations/{id}/provision`).
- **Reaches every managed installation exclusively through its gateway** (`{gateway_base_url}/api/{service}/...`), never an internal container address — and exclusively `registry-service`/`license-service`/`config-service`, never `document-service`/`folder-service` (3a: "no access to document content of individual installations").
- **Authentication via a dedicated, installation-wide `DMS_FLEET_AGENT_API_KEY`** instead of RBAC — this service has no Keycloak principal in any managed installation. Same API-key-instead-of-RBAC approach as `federation-hub-service`/`migration-service`.
- **Pure pass-through, no template library**: `POST /installations/{id}/provision` accepts a raw 7.3 configuration document (e.g., the export of a reference installation) — a curated package library is concept §14/Phase 17, not part of this session.
- **`fleet_agent_api_key` stored in plaintext** (not hashed) — this service must present it on every outgoing call, never verify it itself (identical rationale to `migration-service`'s `PairedInstallation`, ADR 0034).

**Since P54-S1** ([ADR 0172](../adr/0172-fleet-management-service-operator-key-gate.md)): every endpoint except `/healthz` requires `Authorization: Bearer <fleet_operator_key>` — before this session, this service's ENTIRE API had no authentication of any kind (confirmed by a dedicated live-code security sweep, not a doc-flagged gap — nothing had previously documented this). `settings.fleet_operator_key` defaults to `None`, fully locking the API in every environment that doesn't explicitly configure it, including the dev stack — the same fail-closed `hub_operator_key` mechanism `federation-hub-service` already uses (ADR 0039/0162), reused rather than building a first admin-JWT/capability model just for this service. Unlike `hub_operator_key` (which only gates two of `federation-hub-service`'s many endpoints), this session gates the whole surface: every one of this service's endpoints returns sensitive data (`GET /installations` still enumerates every managed installation's `gateway_base_url`; `GET /plans`/`GET /rollouts` expose the fleet's entire update state) or performs a sensitive mutation (`rotate_installation_key` mints a fresh plaintext `fleet_agent_api_key`, the credential a real managed installation trusts). ~~No admin-UI currently calls this service (confirmed via grep of `apps/admin-ui/src/lib/api.ts` — no call site exists), so this remains a pure `curl`/operator-CLI-driven service with nothing on the frontend side to update.~~ — **closed in P67-S1** ([ADR 0197](../adr/0197-admin-ui-fleet-management-view.md)): `admin-ui`'s new `FleetManagementView` (`/fleet-management/`) now calls installation registration/listing/deletion/status/license-push directly from the browser. This surfaced that the service had no `CORSMiddleware` at all (never needed before, since no browser had ever called it) — now added, same origins/shape as `federation-hub-service`'s own (`settings.cors_allowed_origins`). While touching `_require_operator_key` for this, also switched its comparison to `hmac.compare_digest` (timing-safety fix `federation-hub-service`'s own equivalent check already got at P62-S1, never ported here). Group/plan/rollout management remain `curl`/operator-CLI-only — a separate, larger UI surface, not built in this session.

## Operators (P84-S4, [ADR 0234](../adr/0234-fleet-management-service-per-operator-auth-reconfirmed.md))

Each operator has their own bearer token, so the service knows **who** calls it, not only that some
operator does. Before, the four-eyes check on rollout steps compared two free-text `actor` fields.
- **Table** `fleet.fleet_operator`: `id`, unique `name`, `token_hash` (sha256 of a random UUID4 token),
  `is_admin`, `created_at`, `revoked_at`.
- **`_require_fleet_operator`** gates every endpoint except `/healthz` and returns the operator. Two ways
  in:
  - **The environment's `fleet_operator_key`** is the operator `bootstrap`, an admin created on first
    use. The env value stays authoritative: rotating it switches the accepted token at once, and
    removing it locks that path, fail-closed as since ADR 0172. This deviates on purpose from ADR 0234's
    "hash the env key into the row once", which would have kept an old key valid after rotation. The
    bootstrap row is therefore an identity only (`token_hash` empty) and cannot be revoked through the
    API.
  - **A minted token**, matched by sha256 with a timing-safe linear scan over active operators.
- **Identity comes from the token now:** `mark-done` (`proposed_by`), `approve` (must differ from
  `proposed_by`), `reject` (named in the error message) and `start` (`started_by`). The body fields
  `actor`/`started_by` were removed from the schemas. Old clients that still send them aren't rejected;
  the values are ignored, so a spoofed name has no effect.
- **Endpoints:**

  | Method | Path | Who | What |
  |---|---|---|---|
  | `GET` | `/operators/me` | any operator | whom the token belongs to |
  | `GET` | `/operators` | any operator | list, never returns tokens |
  | `POST` | `/operators` | admin | mints an operator; the token appears in this response only (`409` on a duplicate or the reserved name `bootstrap`) |
  | `DELETE` | `/operators/{id}` | admin | sets `revoked_at`, effective immediately (`400` for `bootstrap`) |

  Admin-only minting keeps one compromised ordinary token from minting more.
- **admin-ui** shows "Angemeldet als <name>" (plus an admin badge) after loading, through
  `/operators/me`. The token field accepts env and minted tokens alike. Rollout/approval UI: P88-S1, see "admin-ui and the rollout lifecycle" below.

## Fleet Update Orchestration (3a extension, P13-S2b)

See [ADR 0038](../adr/0038-fleet-update-orchestration-external-gates-not-remote-control.md) for the full rationale. Summary:

- **Waves/groups**: `InstallationGroup` groups installations under a name; a `Rollout` applies an `UpdatePlan` to group members ∪ `include` − `exclude` and must be started explicitly (`POST /rollouts/{id}/start`) — no automatic chain reaction to the next wave, which is its own, separately created `Rollout`.
- **Declarative, versioned update plan**: `UpdatePlan.steps` is an ordered list of `{name, step_type, requires_approval}`. Two `step_type` values: `"verify"` (automatic, queries the target installation's `_fetch_status()`) and `"gate"` (confirmed via `POST .../mark-done` — stands in for any action outside this service: setting a scope lock/maintenance mode, performing the rolling update, taking a backup, final release).
- **Deliberate boundary**: `fleet-management-service` does **not** trigger `gate` steps itself via HTTP on the target installation (see ADR 0038 — `permission-service`'s scope-lock/maintenance-mode endpoints have no secure, RBAC-independent remote-control opening like `license-service`/`config-service`, and 10.4/10.5 are deliberately scripts, not services, anyway). The operator who performed the action confirms it via the fleet console.
- **Five-valued failure decision** (3a, literally) as `InstallationRun.status`: `retry_later`/`wait_external`/`manual_required`/`recoverable_failed`/`fatal_contract`, plus the two structural states `pending`/`completed`. `mark-done` lets the operator choose any of the four reportable decisions (`success` is the default).
- **Four-eyes principle (4.3) as a structural propose/approve flow**: a `requires_approval` step transitions to `manual_required` after `mark-done` (`proposed_by` stored); `approve` requires `actor != proposed_by`. No real two-identity cryptography (this service does not run its own user management), see ADR 0038.
- **`retry`** for `retry_later`/`recoverable_failed` (resets the same step back to the waiting state); **`acknowledge-fatal`** for `fatal_contract` (its own, explicit endpoint instead of `retry` — enforces a deliberate confirmation that the plan/configuration have been corrected).

### API (Orchestration)

| Method | Path | Description |
|---|---|---|
| `POST` | `/groups` | Create group/wave |
| `GET` | `/groups` | List, including member installation IDs |
| `POST` | `/groups/{id}/members` | Add installation to group |
| `DELETE` | `/groups/{id}/members/{installation_id}` | Remove from group |
| `DELETE` | `/groups/{id}` | Delete group |
| `POST` | `/plans` | Create update plan (`422` on unknown `step_type`/empty steps) |
| `GET` | `/plans`, `GET /plans/{id}` | List/detail |
| `POST` | `/rollouts` | Create wave (`422` on empty target set) — status `draft` |
| `GET` | `/rollouts`, `GET /rollouts/{id}` | List/detail, including all `InstallationRun`s |
| `POST` | `/rollouts/{id}/start` | Explicit start (`409` if not `draft`) |
| `POST` | `/rollouts/{id}/installations/{iid}/advance` | Only for `"verify"` steps — automatic check: reachable, licence valid, and **since P106-S4** ([ADR 0290](../adr/0290-fault-tolerance-and-kubernetes-hardening.md)) the schema converged (the installation's `GET /api/registry-service/schema/summary`). Old and new pods on different steps, or a pending step, give `retry_later` naming the service types; an installation without the endpoint is checked as before |
| `GET` | `/metrics` | **Since P106-S4**: rollout progress for Prometheus, rendered from the tables: `fleet_rollouts{status}`, `fleet_rollout_installations{rollout_id,status}` and `fleet_rollout_progress_ratio{rollout_id}` for open rollouts. Ungated like `/healthz` (ids and counts only) |
| `POST` | `/rollouts/{id}/installations/{iid}/mark-done` | Only for `"gate"` steps — report result |
| `POST` | `/rollouts/{id}/installations/{iid}/approve`, `.../reject` | Four-eyes decision for `manual_required` |
| `POST` | `/rollouts/{id}/installations/{iid}/retry` | For `retry_later`/`recoverable_failed` |
| `POST` | `/rollouts/{id}/installations/{iid}/acknowledge-fatal` | For `fatal_contract` |
| `DELETE` | `/plans/{id}` | P88-S1: `409` while a rollout uses the plan |
| `POST` | `/rollouts/{id}/cancel` | P88-S1: `running` → `cancelled`, runs keep their state (`409` otherwise) |
| `DELETE` | `/rollouts/{id}` | P88-S1: `draft`, `completed` or `cancelled` only, with its runs (`409` while running) |

### admin-ui and the rollout lifecycle (P88-S1, [ADR 0242](../adr/0242-admin-ui-fleet-orchestration-and-rollout-lifecycle.md))

admin-ui's fleet page now covers groups, plans, rollouts and operators (see `docs/services/admin-ui.md`).
That needed these backend changes:
- **Deleting follows references.**
  - Group and installation memberships go along.
  - A rollout's group, plan or installations block deletion (`409` instead of a foreign-key `500`).
  - A duplicate group name is `409`.
- **Completion:** a running rollout becomes `completed` once all its runs are.
- **Cancel:** a running rollout that can't finish is cancelled, then deletable.
- **Run actions need a running rollout:** they answer `409` on drafts and on cancelled rollouts.

## API (Fleet/License Basics, P13-S2)

| Method | Path | Description |
|---|---|---|
| `GET` | `/healthz` | Own health check |
| `POST` | `/installations` | Register a managed installation — `fleet_agent_api_key` optional (otherwise generated), included in plaintext only in this response |
| `GET` | `/installations` | List of all managed installations, without keys |
| `DELETE` | `/installations/{id}` | Remove a managed installation |
| `POST` | `/installations/{id}/rotate-key` | Key rotation (since **Post-Roadmap Phase 21 Session 1**, [ADR 0084](../adr/0084-fleet-license-key-rotation.md)) — replaces `fleet_agent_api_key` immediately, optional body value (otherwise generated), included in plaintext only in this response; updates ONLY this side, see "Open Points" |
| `GET` | `/installations/{id}/status` | Live status retrieval for an installation (identity + license status via its gateway) — `reachable=false` instead of an exception on network/auth errors |
| `GET` | `/installations/status` | Status retrieval for all managed installations, in parallel (`asyncio.gather`) |
| `POST` | `/installations/{id}/license` | Forward a license token to the target installation (`POST .../license` via its gateway) |
| `POST` | `/installations/{id}/provision` | Forward a configuration document to the target installation (`POST .../config/fleet-import` via its gateway — **since P17-S1**, previously `.../config/import`, see "Counterpart on the Managed Installation" below) |

## Data Model

`fleet.managed_installation`: `id` (PK, UUID), `display_name`, `gateway_base_url`, `fleet_agent_api_key` (plaintext), `created_at`, `updated_at`.

Since P13-S2b, additionally: `installation_group` (`id`, `name` unique, `created_at`), `installation_group_member` (`group_id`+`installation_id`, composite PK), `update_plan` (`id`, `name`, `version`, `steps` JSON, `created_at`), `rollout` (`id`, `plan_id`, `name`, `group_id` nullable, `include`/`exclude` JSON lists, `status`, `created_at`, `started_at`, `started_by`), `installation_run` (`id`, `rollout_id`, `installation_id`, `current_step_index`, `status`, `last_outcome`, `error_message`, `proposed_by`, `started_at`, `updated_at`, `completed_at`).

## Counterpart on the Managed Installation

No new role/no new service on the target side — three existing endpoints extended or reused:

- `registry-service` `GET /installation` (P13-S1, unchanged, ungated) — returns `{id, display_name}`.
- `license-service` `GET /license/status` (P9-S2, unchanged, ungated) as well as `POST /license` (new: additionally accepts `Authorization: Bearer <DMS_FLEET_AGENT_API_KEY>` instead of RBAC, see its `_is_fleet_agent()`).
- `config-service` `POST /config/fleet-import` (same bypass as `license-service`, see its `_is_fleet_agent()`) — **since P17-S1 its own, dedicated path instead of shared with `POST /config/import`** (RBAC callers). Reason: paths in `gateway-service.settings.public_routes` NEVER get a validated bearer token/`X-DMS-Principal` from the gateway, regardless of whether the caller sends one — as long as both access paths shared the same path, `config-service`'s import gate's RBAC branch was effectively unreachable for real, logged-in admins (only discovered at the first admin-UI hookup of `config-service`, P17-S1 — see [ADR 0058](../adr/0058-konfigurationspakete-manifest-realm-roles-and-gateway-import-route-split.md)). `agent_client.py`'s `provision_config()` calls the new path accordingly.
- **Since P87-S3** ([ADR 0241](../adr/0241-service-instance-replacement-and-expected-replicas.md) Decision 5): `registry-service` `GET /replicas/summary`, gated by the same `DMS_FLEET_AGENT_API_KEY` and public at the gateway for `GET` only. It returns per-state counts of the installation's service types plus the types in an alarm state, with no instance ids or addresses. `_fetch_status` adds it as `replica_summary`. If it can't be read (an older installation, or another key there), the summary is `null`, and that alone never makes the installation "unreachable". admin-ui's fleet view names the out-of-range types under the status ("ocr-service: Zu wenige"). Installations themselves are not pruned or superseded: operators add and remove them.
- `gateway-service.settings.public_routes` (four entries, so these paths are reachable through the gateway without a Keycloak token — the actual securing of the two write paths remains with the target services themselves).

## Self-Registration

None — this service does not belong to any single installation, so no `dms-registry-client` call (`DMS_REGISTRY_SERVICE_BASE_URL`/`DMS_SELF_ADDRESS` remain unused), no event bus producer/consumer.

## Tests

`services/fleet-management-service/tests/` — **52 tests since P88-S1** (+9: duplicate group name, memberships deleted with group or installation, group/plan/installation blocked by a rollout and freed by deleting it, completion and its deletion, a rollout staying running while one run is open, unknown plan/rollout `404`, cancel-then-delete with frozen runs, run actions refused on a draft). Before that, **43 since P87-S3**; **42 tests since P84-S4** (+8 operator tests: bootstrap identity, minted token works and is never listed, admin-only mint/revoke, revoked token stops working, unique and reserved names, bootstrap not revocable via the API, removing the env key locks bootstrap but not minted operators, verified `started_by`; the four-eyes test now uses two minted operators and proves a spoofed body `actor` is ignored). Before that, **33 tests since P54-S1** (+3: `test_installations_requires_fleet_operator_key`/`test_installations_with_wrong_operator_key_returns_403` — the new gate's regression proof, and `test_healthz_stays_ungated_without_operator_key` confirming the one deliberate exception — see [ADR 0172](../adr/0172-fleet-management-service-operator-key-gate.md)). The shared `client` fixture now sets `settings.fleet_operator_key` and applies the resulting bearer header as a `TestClient`-level default (not per call site) — every one of this service's tests needed the header once the whole API was gated, so a global fixture default was used instead of `federation-hub-service`'s own per-test set/reset pattern (ADR 0162), which only ever had to cover two endpoints. Before P54-S1, 30 tests (previously 26, +4 since **Post-Roadmap Phase 21 Session 1**, [ADR 0084](../adr/0084-fleet-license-key-rotation.md): default generation of a new key, operator-supplied value, actual use of the new value on an outgoing call, `404` for an unknown installation), before that 26 (since P13-S2b, previously 13), in-process `TestClient` against an ASGI stub of the target installation (`httpx.ASGITransport`, same pattern as `federation-hub-service`): installation CRUD including key-shown-only-once, status retrieval (reachable/unreachable), aggregation across multiple installations, license push, provisioning, 404 cases, as well as (P13-S2b) group membership, plan validation, rollout resolution (group/include/exclude, empty target set), a complete rollout happy path across all step types including four-eyes, `recoverable_failed`→`retry`, `fatal_contract`→`acknowledge-fatal`, `verify` for an unreachable installation → `retry_later`, rejection of an approval. The P13-S2 capabilities additionally verified live against the running Docker Compose stack (self-loopback). **Since P54-S1**: live-verified directly against the real, rebuilt container — every previously-open endpoint now returns `403` with no header and with a wrong key (confirmed for both a read, `GET /installations`, and the most sensitive write, `POST /installations`); a temporarily-configured `DMS_FLEET_OPERATOR_KEY` (added to `infra/docker-compose.yml`, then removed again immediately after verification) passed the gate and reached the real `200`; `/healthz` confirmed still reachable with no header throughout.


## Tenants of the platform (P105-S45, [ADR 0288](../adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md))

A tenant is a managed installation with a platform record (table `tenant`). It holds:
- the choice per component (`postgres`, `nats`, `s3`, `keycloak`: `shared` or `dedicated`);
- quotas (`users`, `storage_gb`);
- its configuration template (a 7.3 document);
- the state `active` → `suspended` → `deletion_requested` → `deleted`.

Its passwords are never stored. Only its platform key is kept, as the managed installation's
`fleet_agent_api_key`.

| Method | Path | |
|---|---|---|
| `POST` | `/tenants` | Creates the tenant and its managed installation. With a shared Keycloak it also sets up the tenant's client `<id>-dms-api` and service account `<id>-auth-admin` in the shared realm (`dms_tenant_identity.tenant`). Returns the **bundle**, once: a Compose env file (development platform, with `compose_port_offset`), Helm values and the Kubernetes secrets they name, and the steps for the database, NATS account and bucket (`scripts/platform/tenant-*`; ADR 0038: no remote control). `409` when the tenant exists, the shared realm is missing or the platform Keycloak isn't configured |
| — | (P105-S47) | `POST /tenants` also takes `user_ui_url`/`admin_ui_url` (on the development platform derived from the port offset) and writes them, with the display name, onto the tenant's root group in the shared realm, for the switcher of people in several tenants |
| `GET` | `/tenants`, `/tenants/{id}` | The single tenant with `usage.users` (people with its `og_tenant`) and `users_over_quota`; storage isn't measured yet |
| `POST` | `/tenants/{id}/suspend`, `/resume` | Switches its clients in the shared realm off or on, so nobody of it gets a token (issued tokens run out within minutes). Maintenance mode on the installation stays an operator gate there. With a dedicated Keycloak only the state changes |
| `POST` | `/tenants/{id}/identity/apply[?all=true]` | Fetches its directory and SAML settings (`/api/auth-service/platform/identity` with the platform key), applies them to the shared realm and reports back (P105-S44) |
| `POST` | `/tenants/{id}/template/apply` | Its template through the provisioning path (config-service `config/fleet-import`) |
| `POST` | `/tenants/{id}/deletion`, `/deletion/approve`, `/deletion/cancel` | Four-eyes: one operator asks, another approves (`409` for the same person). Approving removes its Keycloak side (people too, except those in another tenant) and the managed installation, and returns the removal steps. The record stays as `deleted` |

**Settings:**
- `DMS_PLATFORM_KEYCLOAK_URL`, `_PUBLIC_URL`, `_ADMIN_USERNAME` and `_ADMIN_PASSWORD`: the master realm's
  admin, which only the platform holds;
- `DMS_PLATFORM_TENANT_REALM` (default `mandanten`);
- `DMS_PLATFORM_POSTGRES_HOST`, `_NATS_HOST`, `_S3_ENDPOINT` and `_KEYCLOAK_INTERNAL_URL`, for the Helm
  values.

**In development:** fleet reaches tenant gateways as `http://host.docker.internal:<port>`. CLI:
`dms platform tenant …`.

## Share notices between tenants (P105-S49, [ADR 0288](../adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md))

The platform carries a sharing tenant's notices to the home tenants: tenants never call each other.

- **Every `share_relay_interval_seconds`** (default 60; 0 = only on demand) and on
  `POST /share-notices/relay` (operator): for every active or suspended tenant (since P105-S50 also
  with a dedicated Keycloak),
  - `GET /api/auth-service/platform/share-notices` at the sharing tenant;
  - per home tenant `POST …/platform/share-notices/inbox`;
  - `POST …/platform/share-notices/ack` at the sharing tenant for the notices every home tenant got.
- **Failure handling:** a home tenant the platform doesn't know is skipped (its notice is
  acknowledged); an unreachable one keeps the notice pending for the next run. The answer lists
  `collected`, `delivered`, `acknowledged` and `errors`.
- **Data:** share metadata only (who, object id and label, role, times), no document content (3a).
- **CLI:** `dms platform share-relay`.
- **Compose bundle (fixed in P105-S49):** the env file now carries the UIs' `*_GATEWAY_BASE_URL` and
  `GATEWAY_SERVICE_CORS_ALLOWED_ORIGINS`, so `tenant-up.sh --with-ui` builds UIs that talk to the
  tenant's own gateway.

## Brokering with a tenant's own Keycloak (P105-S50, [ADR 0288](../adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md))

- **Creating** a tenant with `components.keycloak=dedicated` stores its directory entry and its
  Keycloak's addresses (`keycloak_public_url`, `keycloak_internal_url`; on the development platform
  derived from the port offset: `localhost:8080+offset`, `<id>-keycloak:8080`). The Compose bundle
  carries `KEYCLOAK_DEDICATED=true` and its own master admin; its last step is
  `dms platform tenant broker-apply <id>`.
- **`POST /tenants/{id}/brokering/apply`** (operator, dedicated tenants only):
  - asks the tenant who it is (`GET …/platform/broker`);
  - writes its root group in `mandanten` (directory entry, `og_keycloak=dedicated`,
    `og_broker_alias`) and the client `<id>-broker`;
  - has the tenant set up its side (`POST …/platform/broker`), and creates the identity provider
    `<id>-broker` with the tenant's client;
  - delivers the tenant directory. The result is in `identity_result.brokering`.
- **Relay:** share notices now also go to and from dedicated tenants, and every run delivers them the
  platform's tenants (`POST …/platform/tenant-directory`).
- **Deletion:** once brokering was applied, deleting the tenant also removes its side in `mandanten`
  (identity provider and client `<id>-broker`, root group, the people brokered from it).

## Suspension and the other tenants (P105-S52)

Suspending also marks the tenant's root group in the shared realm (`og_suspended`, also for a dedicated
tenant with brokering). The tenant directory delivered to dedicated tenants carries `suspended`. The
other tenants then admit none of its people as guests; resuming removes the mark.

## NetworkPolicies of a tenant release (P105-S51)

The Helm values of a tenant's bundle switch the chart's NetworkPolicies on. `sharedComponents` gets
one entry per shared component: the platform's namespace (`platform_namespace`, default `platform`)
and its ports. The tenant's pods reach nothing else of the platform.

## Open Points

- ~~No key rotation~~ — **partially resolved in Post-Roadmap Phase 21 Session 1** ([ADR 0084](../adr/0084-fleet-license-key-rotation.md)): `POST /installations/{id}/rotate-key` replaces the stored value immediately. **Remaining, deliberately documented limitation**: this service only PRESENTS the key, never verifies it itself — the target installation still checks against its own value, statically configured via `DMS_FLEET_AGENT_API_KEY`. A compromised key therefore still requires a manual change on the installation side (env var + restart); the rotation endpoint only makes this service's own side more secure/easier to operate, but does not replace the second, manual step.
- No template library for `POST .../provision` — pure pass-through (confirmed still accurate: `provision_installation`'s own docstring states "this service itself does not curate a template library"). Since P17-S1 the forwarded document can carry an optional `manifest` (concept §14.1, `config-service`). ~~The first concrete, curated package (eGov, 14.2) is not assigned until P17-S2/S3~~ — **corrected during Phase 65+'s gap-analysis round**: P17-S2/S3 have long since shipped, `packages/egov/config.json` is the completed package, and its own README already documents this service as the intended application path ("Fleet Management: `POST /installations/{id}/provision` with the contents of this file as the body").
- No proactive notification on license expiry/exceedance at the fleet level — purely pull-based (`GET .../status`), no push/webhook from the managed installation back to this service.
- **`gate` steps are not remote-controlled, only confirmed** (see ADR 0038; a `verify` step checks the schema state since P106-S4, a `gate` still doesn't) — `fleet-management-service` does not verify that a scope lock/backup/rolling update actually took place before `mark-done` marks the step complete. A tighter, action-/installation-specific remote control remains a possible future extension, to be designed in detail.
- ~~**Four-eyes principle without its own user management** (ADR 0038) — `approve` only enforces `actor != proposed_by` as a plain-text comparison, not a real, cryptographically anchored two-identity check.~~ **Closed in P84-S4** (built from ADR 0234): per-operator tokens, see "Operators" above.
- ~~Group/plan/rollout management is `curl`-only~~ — **closed in P88-S1** ([ADR 0242](../adr/0242-admin-ui-fleet-orchestration-and-rollout-lifecycle.md)).
- ~~No sensor/Prometheus export for rollout progress~~ — **closed in P106-S4**: `GET /metrics` (see the table above).
