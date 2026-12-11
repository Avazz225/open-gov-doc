# config-service

**Purpose:** Configuration import/export (Concept 7.3, P12-S3): the complete
system configuration (object types including form layouts, workflows, since P14-S4 additionally
DMN 1.3 decision tables, since P14-S5 additionally business calendars, role/permission templates,
four-eyes principle settings per action type, sensor configuration, since P17-S1 additionally
Keycloak realm roles, since Post-Roadmap Phase 39 Session 3 additionally AD group→role mapping
config) exportable as a single JSON document and re-importable into another (or the
same, e.g. staging→production) system — versioning of the configuration schema itself, so that an
export from an older version can be imported into a newer one. **Since P17-S1** the same document
optionally carries a `manifest` (name/version/compatibility range/description/
origin/license), turning it into a named **configuration package** (14.1) — see
"Configuration Packages" below.

**Concept reference:** 7.3, 7.5, 14.1, 14.2
**Own Postgres schema:** none — pure orchestrator, every category is read/written directly at the
respective owner service (`object-type-service`, `workflow-service`,
`permission-service`, `monitoring-service`, since P17-S1 additionally `auth-service`, since P69-S2
additionally `registry-service`), same
"stateless orchestrator" pattern as `webdav-connector` (P12-S1). Since **P17-S3**, nonetheless a
pure NATS **consumer** with no own stream (`ensure_stream=False`) — see "Four-Eyes Principle for
`config.import`" below.
**ADR:** [0035 — Export scope, upsert semantics, gating reuse](../adr/0035-config-service-scope-and-upsert-semantics.md),
[0040 — Delta comparison: field-level diff, no automatic cross-installation fetch](../adr/0040-config-compare-field-level-diff-no-cross-installation-fetch.md),
[0058 — Configuration packages: manifest + `realm_roles`, gateway route split](../adr/0058-konfigurationspakete-manifest-realm-roles-and-gateway-import-route-split.md),
[0060 — eGov package part 2: four-eyes gaps closed](../adr/0060-egov-paket-teil-2-vier-augen-luecken-und-umlaufmappen-prozessvorlagen.md),
[0188 — Export/compare authorization gating](../adr/0188-config-service-export-gating-search-facet-leak-and-query-limit-clamp.md)

## API

| Method | Path | Description |
|---|---|---|
| `GET` | `/config/export` | Exports a `ConfigDocument` — optionally `?categories=roles&categories=workflows` to restrict scope, otherwise all eleven categories. **Since P61-S3** requires an `X-DMS-Principal` header with `admin.config_read` permission (`401` with no header, `403` without the permission) — see "Authorization for Export/Compare" below |
| `POST` | `/config/compare` | **Since P14-S1**: delta/comparison function (7.5) — body `{compare, base?, categories?, ignore_regex?}`; if `base` is missing, the service's own current live export is used as the base instance. Purely read-only/diagnostic. **Since P61-S3** requires the same `admin.config_read` permission as `GET /config/export` (previously ungated — see "Authorization for Export/Compare" below). `422` for an unknown category or invalid `ignore_regex` |
| `POST` | `/config/import` | Applies a `ConfigDocument` (upsert per category) — requires an `X-DMS-Principal` header with `admin.object_config` permission, otherwise `403`; an unknown `schema_version` with no migration path → `422`. **Since P17-S1 NO LONGER a public gateway route** (see "Gateway Route Split" below). **Since P17-S3** optionally gated via the four-eyes principle (`config.import`, see below) — response `ImportActionResult` (`status: "applied"\|"pending_approval"`, `result`, `approval_request_id`) instead of the previous flat `ImportResult` |
| `POST` | `/config/fleet-import` | **Since P17-S1** (previously the same route as `/config/import`): identical application logic, but exclusively for `fleet-management-service` — requires `Authorization: Bearer <DMS_FLEET_AGENT_API_KEY>` (3a/P13-S2, [ADR 0037](../adr/0037-fleet-management-service-agent-key-and-gateway-public-routes.md)), no RBAC branch. Remains the public gateway route. **Deliberately still ungated** (see below) |
| `GET` | `/healthz` | Health check (ungated) |

## Authorization for Export/Compare (since P61-S3, ADR 0188)

`GET /config/export` and `POST /config/compare` previously had no permission check at all, despite
`export_config` returning the full role/permission catalog, the AD-group→role mapping table, Keycloak
realm role names, and BPMN process/DMN definitions to any authenticated caller — reconnaissance-grade
information about the installation's access-control model. Both endpoints now require an
`X-DMS-Principal` header (`401` if missing) with the `admin.config_read` capability (`403` otherwise),
granted via the new `domain-admin-config-read` role. Deliberately a dedicated READ capability, not a
reuse of `admin.object_config` (the existing WRITE-flavored capability gating `POST /config/import`) —
same read/write split convention as e.g. `admin.notification_read` vs `notification.write`.

## Four-Eyes Principle for `config.import` (4.3/14.2, since P17-S3)

`POST /config/import` queries `ApprovalClient.requires_approval("config.import")`
at `permission-service` before applying (identical client pattern to `document-service`'s
force-unlock gate) — by default (`requires_approval=false`) behavior is unchanged: immediate
application, `status="applied"`. If the approval requirement is enabled (e.g. via the eGov
package, see `packages/egov/`), an `ApprovalRequest` is created instead (`{document, categories}`
as `payload`) and `status="pending_approval"` is returned — `result` remains `null` until a second
person confirms via `POST /approval-requests/{id}/approve`. The actual application then runs
asynchronously via a new, pure NATS consumer (`consumer.py`, `durable="config-service"`,
subscribed to `permission.approval.approved` on the `permission` stream owned by
`permission-service`, `ensure_stream=False`), which for `action_type="config.import"` invokes the
same `_apply_config_document()` application logic as the immediate path. `POST /config/fleet-import`
deliberately remains ungated — the automated fleet-agent provisioning path has no
human in the loop who could meaningfully confirm a later pending approval request
([ADR 0037](../adr/0037-fleet-management-service-agent-key-and-gateway-public-routes.md)).

**Since P107-S3** ([ADR 0291](../adr/0291-leftover-gaps-search-configuration-audit-keys.md)) config-service also publishes (stream `config`): `config.import.applied` after
every applied import — `source` (`import`, `fleet`, `approval`), the package's name and version when it
has a manifest, and per category the counts and the number of errors; never the document. The actor is
the admin, the approval's initiator, or `fleet-agent`. audit-service consumes `config.>`.

Since `config-service` otherwise has no own event bus connection, the consumer requires
`DMS_NATS_URL` (`infra/docker-compose.yml`: `nats://nats:4222`) — without this variable
`BaseServiceSettings` falls back to `nats://localhost:4222`, which is unreachable in the container
(a bug found by P17-S3 itself, see [ADR 0060](../adr/0060-egov-paket-teil-2-vier-augen-luecken-und-umlaufmappen-prozessvorlagen.md)).

## The seventeen categories

| Category | Owner service | Natural key (upsert) | Special notes |
|---|---|---|---|
| `object_types` | object-type-service | `name` | Layouts only if `is_custom=true` (2.2b) — computed smart-layout defaults are never exported |
| `workflows` | workflow-service | — (always a new version) | Only the most recent version per process definition family; the target `workflow-service` automatically re-versions on import (ADR 0027) |
| `dmn_definitions` | workflow-service | — (always a new version) | **Since P14-S4**: DMN 1.3 decision tables (7.1) — same pattern as `workflows`, only the most recent version per family, target re-versions automatically on import. Deliberately applied **before** `workflows` on import (`imports.py`), since a `businessRuleTask`'s `camunda:decisionRef` can only be resolved if the referenced DMN family already exists on the target `workflow-service` |
| `business_calendars` | workflow-service | `name` | **Since P14-S5**: business calendars for SLA deadline calculation (7.1, [ADR 0042](../adr/0042-business-calendar-script-engine-injection.md)) — unlike `workflows`/`dmn_definitions`, an ordinary upsert like `roles` (NO versioning pattern, a calendar is maintained continuously rather than versioned) |
| `roles` | permission-service | `name` | Role templates (`Role`), **not** resource-bound `role_assignment` rows. **Since P89-S3:** an unchanged role (same description, same permission set) is `skipped`, not rewritten. With `permission.role.update` under four-eyes, every re-import would otherwise open an approval request per role. A create/update that went to four-eyes (`pending_approval`) is reported in `errors` with its request id instead of being counted as created/updated |
| `approval_config` | permission-service | `action_type` | Four-eyes principle configuration (4.3) — target endpoint is already an upsert. **Since P90-S3** ([ADR 0247](../adr/0247-approver-notification-and-role-based-recipients.md)) also `required_permission` and `recipient_role`: exported, and on import sent only when the entry contains them. Before, the round trip dropped `required_permission`, and a package entry with only `requires_approval` cleared an installation's `required_permission` |
| `sensor_config` | monitoring-service | — (singleton + overrides) | Global default + sensor overrides (10.1, P11-S1) |
| `federation_config` | workflow-service | — (singleton) | Version compatibility range for federated workflows (7.4, P13-S3) — a `PUT` there immediately triggers a re-registration with the Federation Hub, see `docs/services/workflow-service.md` "Federation" |
| `realm_roles` | auth-service | Name (plain `list[str]`, not `list[dict]`) | **Since P17-S1** (14.1): Keycloak realm roles (e.g. `dms-poststelle`, 2.5) — unlike `roles` above (permission-service's DB-based `Role`s), a completely separate system. Application is idempotent via `create_realm_role(..., skip_exists=True)`, identical primitive to `bootstrap._ensure_dms_admin_role` |
| `ad_group_mappings` | auth-service | `ad_group_name`+`role_name` (mappings), `role_name`+group set (composite rules), overwrite (default role) | **Since Post-Roadmap Phase 39 Session 3** ([ADR 0153](../adr/0153-ad-group-mapping-composite-rules-default-role-four-eyes-export.md)): AD/Keycloak group→role mapping config (4.4) — a bundle of simple mappings, composite (AND) rules, and the configurable default role, via `GET`/`POST /ad-group-mapping-config`(`/import`). Idempotent per item like `realm_roles`; import deliberately bypasses this category's own four-eyes, same pre-existing precedent as `realm_roles` |
| `branding_config` | registry-service | — (singleton) | **Since P69-S2** ([ADR 0201](../adr/0201-p69s1-branding-and-role-dependent-dashboard-scoping.md)/[ADR 0202](../adr/0202-p69s2-branding-config-and-role-dependent-dashboard.md)): installation-level branding (7.3/8) — nullable `product_name`/`accent_color`/`logo_url`, same singleton shape as `sensor_config`/`federation_config`. `registry-service`'s first ever `PermissionServiceClient` consumer; `PUT /installation/branding` requires `admin.object_config` (reused, not a new capability), `GET` stays deliberately ungated (must render on the login screen, before any token exists) |
| `accessibility_config` | registry-service | — (singleton) | **Since P105-S25** ([ADR 0286](../adr/0286-accessibility-en-301-549-wcag-21-aa-scoping.md)): the operator's part of the accessibility statement — nullable `publisher`, `contact_email`, `contact_url`, `conciliation_body`, `conciliation_url`, `reviewed_on`. Same singleton shape and gating as `branding_config` (`PUT` needs `admin.object_config`, `GET` ungated) |
| `integration_clients` | auth-service | `client_id` | **Since P105-S28** ([ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md)): Fachverfahren machine clients — name, description, enabled, rate limit, auth method, certificate; **never a secret**. Import creates missing clients (marked as machine principals) and updates existing ones; a newly created secret client's secret is unseen, so the admin rotates it to hand it over |
| `webhook_subscriptions` | integration-service | `url` | **Since P105-S33** ([ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md)): webhook subscriptions — URL, events, scope, active; **never the signing secret**. The owner is exported as its connection's `client_id` (auth-service `GET /integration-clients/principals`), because a service account's id differs per installation; on import it resolves to the target's service account, so `integration_clients` is applied first. A subscription whose connection is gone isn't exported; an entry whose connection is missing on the target lands in `errors`. integration-service checks each entry like a save (event types, outbound target, machine principal). Scope ids (folder, case) are the source installation's own ids |
| `deletion_reason_catalogs` | document-service AND folder-service | — (singleton) | **Since P80-S2** ([ADR 0233](../adr/0233-config-service-org-unit-role-and-deletion-reason-categories.md)): the admin-curated deletion-reason catalog (ADR 0112). The only singleton category fanned out to **two** owner services (the catalog is duplicated per-service). The only category with **additive-merge** semantics on import instead of replace — a repeated import extends an installation's own existing catalog, it never truncates it. New bootstrap dependency: `config-service` needs `admin.retention` (`domain-admin-retention`) to write `PUT /retention-config` on both owners |
| `org_units` | permission-service | `name` | **Since P80-S2** (ADR 0233): upserts a `Group` with `is_org_unit=True` (ADR 0143) — promotes an existing group of the same name if needed, never demotes one |
| `org_unit_role_links` | permission-service | `org_unit_name` (compare only — see caveat below) | **Since P80-S2** (ADR 0233): grants a role to every member of an org-unit group via the already-existing group-based `RoleAssignment(principal_type="group", ...)` mechanism (Phase 19's `"everyone"` group uses the same resolution) — no new authorization logic. Depends on `org_units`/`roles` already existing; applied after both in `apply_import`. Idempotent (checked against `GET /role-assignments` first, since the unique constraint would otherwise reject a repeated import) |
| `alert_rules` | monitoring-service | `name` | **Since P88-S7** ([ADR 0252](../adr/0252-alert-rules-as-config-category-default-package-and-grafana.md)): threshold rules on sensors (ADR 0245), without their evaluated state. An unchanged rule is `skipped`, not saved again, because a save restarts the rule's streaks and rate and re-applying a package must not reset alarms that are building up. Rule names aren't unique in monitoring-service; with duplicates the first one is matched. monitoring-service's `422` detail is passed through into `errors` |
| `export_config` | document-service | — (singleton) | **Since P89-S3:** PDF export and output-stamping settings (`history_position`, `stamp_enabled`/`_type`/`_value_template`/`_position`, ADR 0107/0117), so packages can ship stamping defaults (the gap deferred in P80-S2). A full replace like `branding_config`; document-service's own `422` (unknown placeholder, `diagonal-center` for a non-text stamp) reaches `errors` with its detail. New bootstrap role for `config-service`: `domain-admin-document-config` (`admin.document_config`) |
| `alert_downtime_windows` | monitoring-service | `name` | **Since P88-S7** (ADR 0252): downtime windows. Rules are named by `rule_names` (ids are local to an installation) and resolved on import, so this category is applied after `alert_rules`. A name with no rule is an error for that window, not a silent narrowing; `null` means every rule |
| `audit_retention` | audit-service | — (singleton) | **Since P107-S2** ([ADR 0291](../adr/0291-leftover-gaps-search-configuration-audit-keys.md)): the audit retention — every class's period in days (`null` = kept for good) and the installation's own prefix rules; a full replace via `PUT /retention`. Floors and pinned event types are audit-service's own and don't travel; a period below its floor lands in `errors`. config-service holds `domain-admin-audit-retention` (`audit.retention`, not `audit.read`) for it |
| `handover_targets` | integration-service | `name` | **Since P107-S2** (ADR 0291): hand-over targets — transport, URL or exchange path, restrictions, active; **never the signing secret**. Matched by name; a new HTTP target gets a fresh secret the admin rotates to see (`dms handover targets rotate-secret`); a changed transport lands in `errors`. integration-service validates each entry like an admin's save (outbound target, relative path). Object type and folder ids are the source installation's own ids. Applied last |
| `aktenplan` | object-type-service | `kennzeichen` | **Since P109-S5** (ADR 0293): the released Aktenplan's units - Kennzeichen, title, parent by Kennzeichen, description, Aussonderungsart, retention, default folder type **by name**, stillgelegt. An import writes into the **draft** (`POST /aktenplan/draft/package-import`, a draft is started if none), by Kennzeichen; **nothing is released** - comparing and releasing stay the admin's step. An unknown folder type is an error for that unit. config-service bootstraps `domain-admin-aktenplan` |
| `route_presets` | workflow-service | `name` | **Since P109-S4b** ([ADR 0293](../adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md)): circulation route presets - description and steps (kind, optional person or group, note, parallel). Upsert by name via `PUT /route-presets/{name}`; an unchanged preset is `skipped`. config-service's `domain-admin-config` (`admin.object_config`) covers it |
| `signing_authority_rules` | permission-service | derived `name` (`<type or *> / <role|group>:<name>`) | **Since P109-S4b** (ADR 0293): who may give the Schlusszeichnung or the Billigung. The document type travels **by name** and is resolved on import; an unknown type is an error for that rule, never a rule for every type. Same rule = same type, principal type and name; unchanged → `skipped`, changed kinds/Vorbehalt/note → replaced (permission-service has no update). Applied after `object_types`. config-service now also bootstraps `domain-admin-signing-authority` |
| `value_lists` | object-type-service | `name` | **Since P108-S3** ([ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md)): value lists with every entry (key, label, description, order, active — deactivated ones included). Applied **before** `object_types`, whose `choice` attributes name them. A missing list is created; entries are matched by key, added or updated, never deleted; a list without a change is `skipped` |

"UI customizations" (branding/theming) is no longer missing — closed at P69-S2 by the `branding_config`
category above. AD group mapping rules WERE also in this "not included" list until Post-Roadmap Phase 39
Session 3 (ADR 0153), which closed that gap the same way. The deletion-reason catalog and org-unit→role
linking gaps named in the eGov package's own Phase 80 Session 1 review were closed at P80-S2 by the three
categories above.

## Upsert Semantics

**Object types carry `status_transitions` since P88-S3.** `ObjectTypeExport` and
`_OBJECT_TYPE_MUTABLE_FIELDS` lacked them, so a configuration export/import silently dropped every
status-transition rule. This is the same class of bug P15-S1 found for the classification level, and
`test_import_and_export_roundtrip_status_transitions` now covers it. An export from an older
installation without the field imports as "no transitions".

**Object types carry `metadata_mappings` since P90-S5** ([ADR 0258](../adr/0258-embedded-metadata-mappings-on-upload.md)),
on create and update (`test_import_and_export_roundtrip_metadata_mappings`). An export without the
field imports as "no mappings" on create; on update the server keeps a type's existing mappings when
the field is missing, but an export from this version always carries it.

**Object types carry `einvoice_default` since P103-S2** ([ADR 0280](../adr/0280-e-invoices.md)): the type
recognized e-invoices without a type get.
- **Missing field:** an entry without it (`None`, an older export or package) leaves the target's
  setting alone. On create it's left out, on update object-type-service keeps the stored value.
- **Compare:** `compare` doesn't count a missing value as a difference (`_KEEP_WHEN_ABSENT`).
- **Taking the flag:** importing an entry with `true` takes the flag from the type that had it.
- **Tests:** `test_import_keeps_or_sets_the_einvoice_type` (it deletes its type afterwards, so the
  installation's e-invoice type stays as it was) and `test_an_unnamed_einvoice_default_is_no_difference`.

**Object types carry `preservation` since P104-S2** ([ADR 0279](../adr/0279-tr-esor-preservation-scoping.md)):
the TR-ESOR mode.
- **Missing field:** handled like `einvoice_default`. A missing field (`None`) leaves the target's mode
  alone; on create it defaults to `off`.
- **Compare:** `compare` doesn't count it as a difference (`_KEEP_WHEN_ABSENT`).
- **Tests:** `test_import_carries_the_preservation_mode`,
  `test_an_unnamed_preservation_mode_is_no_difference`.

**Filing structure since P91-S2a** ([ADR 0255](../adr/0255-enforced-filing-structure.md)):
- object types carry `allowed_child_folder_types`, `allowed_document_types`,
  `default_child_folder_type`, `default_document_type` and `children_from_template_only`;
- a new singleton category `structure_config` (root lists, enforcement mode), applied after
  `object_types`.
- **Object types import in two passes now:**
  1. create missing types without the fields that name other types (`allowed_parent_types` and the
     four above);
  2. apply every entry's full definition.
- Entry order no longer matters, and cycles import cleanly (Team lists Vorgang, Vorgang names Team as
  its parent). `test_import_structure_cycle_and_structure_config_roundtrip` covers it.

**Structure templates since P91-S2b** ([ADR 0255](../adr/0255-enforced-filing-structure.md)):
- new category `folder_templates`, owned by folder-service, applied after `object_types` and matched by
  name (update or create);
- nodes carry their folder class by **name** (`object_type`), since ids differ between installations;
- an unknown name is an error for that template only;
- folder-service validates the tree against the rules.

Import matches object types, roles, and (since P14-S5) business calendars by `name` (unique
within their respective DB schema) — an already-existing name is updated rather than duplicated.
`approval_config`/`sensor_config` use their owner services' already-existing upsert endpoints
directly. Workflows/DMN definitions always count as `created` (every import creates a new
version, see above) — business calendars do NOT, they instead follow the same
pattern as roles (`created` for a new name, `updated` for an existing one). Each entry is
processed individually within a `try`/`except` — a faulty entry (e.g. an attribute that
violates a constraint on the target system) ends up in `CategoryResult.errors` without
aborting the entire import.

## Configuration Packages (14.1, since P17-S1)

A configuration package is technically still exactly a `ConfigDocument` — merely extended with an
optional `manifest` field:

```json
{
  "schema_version": "1.0",
  "exported_at": "2026-08-11T00:00:00Z",
  "manifest": {
    "name": "eGov-Konfigurationspaket",
    "version": "1.0.0",
    "compatibility_range": ">=1.0,<2.0",
    "description": "Standardkonfiguration für die deutsche öffentliche Verwaltung",
    "origin": "dms-project",
    "license": "MIT"
  },
  "object_types": [...],
  "realm_roles": ["dms-poststelle"]
}
```

`manifest` is purely descriptive — `compatibility_range` is **not** automatically checked against
the running system version (analogous to `federation_config`'s compatibility range, which is
likewise purely informational). Application runs entirely through the already-existing
`POST /config/import` (additive/upsert, repeatably applicable — 14.1 verbatim: "also applicable to
an already running, partially differently configured installation"). A `ConfigDocument` without
a `manifest` remains an ordinary 7.3 export/import as before P17-S1. Preview before application
uses the already-existing `POST /config/compare` (7.5, P14-S1) — no new endpoint, omitting `base`
automatically pulls in the service's own live export ("what would change if I import this
package"). First concrete user interface: the new admin UI page `/config-packages/`
(see `docs/services/admin-ui.md`) — before this, `config-service` had no frontend connection at
all. See [ADR 0058](../adr/0058-konfigurationspakete-manifest-realm-roles-and-gateway-import-route-split.md) for details/reasoning.

## Gateway Route Split: `config/import` vs. `config/fleet-import` (since P17-S1)

Until P17-S1, RBAC callers (real, logged-in `config-admin` users) and the fleet agent key
(3a/P13-S2) shared the same gateway route `config-service:config/import`, marked since
ADR 0037 as public (no Keycloak token required). **Real bug found during the first
admin UI integration**: for public routes, the gateway fundamentally validates
no bearer token and never sets `X-DMS-Principal` (`gateway_service.main.proxy`) — the
RBAC branch of `_require_import_permission` was thus effectively unreachable for ANY call via
the gateway, even for real admins. Since P17-S1: `POST /config/import` is a
regular, Keycloak-token-required route (pure RBAC, no more fleet bypass); the fleet agent
instead calls the new, still-public `POST /config/fleet-import`. See
[ADR 0058](../adr/0058-konfigurationspakete-manifest-realm-roles-and-gateway-import-route-split.md) for details.

## Gating (7.3 Import)

`POST /config/import` requires the same `admin.object_config` capability as `workflow-service`'s
process definition upload (no new, own domain-admin role) — a full configuration import is an
extension of the same responsibility. Since sensor configuration write access additionally requires
`admin.monitoring` (P11-S1) and the `realm_roles` category additionally requires `admin.user_management`
(P17-S1, `auth-service`'s new `POST /realm-roles`), `config-service` bootstraps itself
**three** roles on startup (`domain-admin-config`, `domain-admin-monitoring`,
`domain-admin-users`) — idempotent self-assignment, identical pattern to `migration-service`'s
`_ensure_config_admin_permission()` (P12-S2). Since Post-Roadmap Phase 19 Session 6, `clients.py`'s
`PermissionServiceClient` additionally sends an `X-DMS-Principal: config-service` header (the
client already held `admin.user_management` via `domain-admin-users`, but sent no header) —
needed because `permission-service`'s own `POST`/`PUT /roles` has since required the same capability
([ADR 0071](../adr/0071-permission-service-self-gating.md)). **Since Post-Roadmap Phase 38 Session 3**:
`clients.py`'s `ObjectTypeServiceClient` (`POST`/`PUT /object-types`, `PUT .../layouts/{purpose}`)
gained the identical fixed-header treatment, for the identical reason — `object-type-service` started
requiring `admin.object_config` on these endpoints in that same session (previously fully ungated),
and this service's own `config-service` identity already held the capability from the self-bootstrap
above, so no new grant was needed, only the missing header on this one client. Found via that
session's own full backend-suite live run (`test_import_object_type_roundtrips_classification_level`
silently created 0 object types instead of 1, masked by `raise_for_status()` never firing on a
same-process 401 that the test itself did not check for).

## Schema Versioning

`SCHEMA_VERSION = "1.0"` (so far the only version). `migrations.py` already defines the
extension point: a `MIGRATIONS: dict[str, Callable[[dict], dict]]` registry plus
`upgrade_to_current()`, which operates on the **raw dict** before Pydantic validates against the
current version (an older export version with fields renamed in the meantime would otherwise
already fail validation). An unreachable `schema_version` value (no migration path,
or a cycle) is rejected with `422` instead of being silently misinterpreted. Deliberately
**no** invented migration for a version that does not yet exist.

## Integration of the P11-S0 Finding (Sensor Configuration)

`monitoring-service`'s `SensorConfigEntry` was deliberately persisted **independently** in P11-S1
("Deliberately no integration with 7.3 — configuration export does not exist until P12-S3"). This
session closes that gap: `sensor_config` is now a regular export/import category like any
other.

## Integration of the P13-S3 Finding (Version Compatibility)

Concept 7.4 explicitly requires that the version compatibility range of federated installations be
"part of the already-versioned configuration schema (7.3)" - before P13-S3 it lived
exclusively in `workflow-service`'s `Settings`, changeable only via a container restart. The new
category `federation_config` closes this gap following the same pattern as `sensor_config`
(P11-S0 finding) - `WorkflowServiceClient.get_federation_config()`/`put_federation_config()`.

## Delta/Comparison Function (7.5, since P14-S1)

`POST /config/compare` compares two `ConfigDocument` exports against each other — base instance
(reference) against comparison instance, result is a directed delta report per category
(`CategoryDelta`: `only_in_base`, `only_in_compare`, `differing`, `identical`). Purely
read-only/diagnostic, changes nothing on either side (7.5). See
[ADR 0040](../adr/0040-config-compare-field-level-diff-no-cross-installation-fetch.md) for details/reasoning.

- **Matching per category**: list categories (`object_types`/`workflows`/`roles` by `name`,
  `approval_config` by `action_type`) are matched to each other via their name field;
  `sensor_config`/`federation_config` are singletons, no name matching needed.
- **Field-level comparison**, not a recursive deep diff — `differing` lists, for each matched
  entry, exactly the top-level fields that differ (`{"base": ..., "compare": ...}`),
  not a line-precise breakdown of nested structures such as object-type layouts.
- **Ignore regex** (`ignore_regex: {"<category>": "<pattern>"}`, `"*"` as global default) is
  applied to both names before matching (`re.sub`, substring removal — 7.5's example:
  numeric prefixes like `100_`/`101__` are removed, so `100_testobjekt_typ_alpha` and
  `101__testobjekt_typ_alpha` are treated as the same object). Affects **only** the
  matching — the attribute comparison of the remaining fields continues independently in full,
  the display name in the report always remains the raw base-instance value.
- **`base` optional**: if missing, `config-service` builds its own current live export as the
  base instance (`export.build_export`, the same function as `GET /config/export`) —
  use case "what would change if I import this document" (7.5).
- **Installation-specific data is structurally excluded**: license status/
  registry reachability are not part of `ConfigDocument` at all, so 7.5's exclusion rule is
  automatically satisfied.
- **CLI**: `dms config export [--category X]... [--file out.json]` and
  `dms config compare <compare.json> [--base base.json] [--category X]... [--ignore-regex '{"*": "..."}']`
  — fulfilling 7.5's "via the CLI tool (6.2) in structured, script-friendly output"
  (`-o json` returns the full `CompareResult`, the default table a
  category summary with counts).

## Computed attributes in packages (P102-S4, [ADR 0276](../adr/0276-computed-attributes.md))

A computed attribute's expression travels inside `attributes`. When object-type-service refuses a type,
for example over a broken expression, the import result now carries the service's reason
(`clients._raise_with_detail`) instead of the bare HTTP status.

## Deliberate Limitations

- **No selection of individual entries within a category** — only coarse-grained category
  filtering. With many accumulated workflow families (e.g. from test runs), `categories=workflows`
  therefore exports all current families; a name allowlist would be an
  obvious future feature.
- **No compatibility check between source and target system** before import (unlike
  `migration-service`'s dry run, ADR 0034) — values are applied unchanged, a
  constraint-violating entry ends up as an error in `CategoryResult.errors`.
- **No automated cross-installation fetch for `POST /config/compare`** (P14-S1, see
  ADR 0040) — both exports must already be available to the calling side (each produced via
  its own, regularly authenticated `GET /config/export` access to the respective installation,
  e.g. via `dms config export`), even if both installations participate in a shared Federation
  Hub. Deliberately scoped smaller than 7.5's optionally mentioned hub automation, in order
  to not turn `config-service` into its own federation participant. (Since P61-S3/ADR 0188,
  `GET /config/export` itself is RBAC-gated — see "Authorization for Export/Compare" above; this
  point is about cross-installation automation, not the endpoint's own access control.)
- **No deep diff of nested structures** — a change deep within an
  object-type layout is reported as "the entire `layouts` field differs", not line-precisely.
- ~~**No admin UI visualization of the comparison** in this session — CLI and raw API only,
  see ADR 0040.~~ — **closed in P52-S2**: `apps/admin-ui/src/components/ConfigCompare.tsx`
  (`/config-compare/`) shows the `POST /config/compare` result, see `docs/services/admin-ui.md`.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `DMS_OBJECT_TYPE_SERVICE_BASE_URL` | `http://localhost:8007` | object-type-service |
| `DMS_WORKFLOW_SERVICE_BASE_URL` | `http://localhost:8014` | workflow-service |
| `DMS_PERMISSION_SERVICE_BASE_URL` | `http://localhost:8004` | permission-service |
| `DMS_MONITORING_SERVICE_BASE_URL` | `http://localhost:8026` | monitoring-service |
| `DMS_AUTH_SERVICE_BASE_URL` | `http://localhost:8003` | auth-service (`realm_roles` category, since P17-S1) |
| `CONFIG_SERVICE_PORT` | `8029` | Host port in the dev compose stack |

## Tests

`test_compare.py` — pure unit tests of the comparison logic (since P14-S1), without a running container:
`normalize()`/`resolve_pattern()`, `diff_list_category()`/`diff_singleton_category()` each for
only-in-base/only-in-compare/identical/differing, the ignore-regex example from 7.5 rebuilt verbatim
(numeric prefixes, content comparison remains complete regardless), plus
`compare_documents()` across all eleven categories.

`test_packages.py` (P88-S7, pure): the shipped `packages/monitoring-defaults/config.json` parses as a
`ConfigDocument`, every rule would pass monitoring-service's validation (thresholds ascending, a known
aggregation, repeats ≥ 1), and rule names are unique. Since **P17-S1**: `diff_string_list_category()`
(new third diff mode for the pure `list[str]` category `realm_roles`) individually as well as as part
of `compare_documents()`.

`test_api.py` — runs like `webdav-connector`/`migration-service` against the real, running
container (no in-process `TestClient`, no mocking of neighboring services) — **therefore NOT** in
`scripts/run-tests.sh`'s `CONSUMER_SERVICES` (the container must remain reachable during the test
run, see [ADR 0060](../adr/0060-egov-paket-teil-2-vier-augen-luecken-und-umlaufmappen-prozessvorlagen.md)) —
`tests/conftest.py`'s `authorized_principal` fixture temporarily assigns
`domain-admin-config` to a test principal and removes the assignment afterward. Covers: export with/without
category filter, unknown category (`422`), import without/with wrong principal (`403`), unsupported
`schema_version` (`422`), role upsert (create→update by name),
four-eyes-principle config upsert, a full export→re-import round trip, plus the
`federation_config` import (actually affects the running `workflow-service` container). Since
**P14-S1**: `POST /config/compare` against itself (no differences), without `base` (pulls the
service's own live export), with real content differences, with ignore-regex matching. Since
**P17-S3**: `status="applied"` by default, the `config.import` four-eyes gate returns
`pending_approval` and imports nothing (yet) (`test_import_with_approval_required_defers_execution`).
Since **P88-S7**: `alert_rules`/`alert_downtime_windows` create → skip (unchanged) → update, with an
export round trip translating window rule ids to names, and an unknown rule name or an invalid rule
reported per entry.
`test_consumer.py` (new) — pure unit test of `consumer.make_handler` with a fake `apply_import`
callback instead of real DB/downstream calls: an approved `config.import` correctly
invokes the callback, foreign action types are ignored, a missing `document` in the payload is
logged instead of crashing, a failing callback does not propagate (no unacknowledged NATS message)
(same case compared with/without regex), invalid regex → `422`, unknown category → `422`.
Since **P14-S4**: `dmn_definitions` in the export's default category list,
creating `dmn_definitions` repeatedly under the same name automatically produces a new
version each time (`created: 1` on every call, same pattern as `workflows`), verified live against
the running `workflow-service` container. Since **P14-S5**: `business_calendars` in the
export's default category list, an import under a new name counts as `created`, a
repeated import with a changed `non_working_dates` under the same name counts as `updated`
(upsert semantics, unlike `dmn_definitions`), verified live against the running `workflow-service`
container. Since **P17-S1**: the fleet-agent-key bypass moved from `/config/import`
to its own tests for `/config/fleet-import` (success with correct key, `403` for wrong/
missing key), a new test explicitly confirms that a fleet agent key on
`/config/import` NO LONGER works (RBAC-only), plus a `realm_roles` import/export round trip
(verifies live against the running `auth-service` container that the realm role exists in
Keycloak).

**`tools/cli`**: `test_config_commands.py` covers `dms config export` (JSON output, file export,
`--category` query parameter) and `dms config compare` (reads file(s), sends the correct
request body including optional `base`/`ignore_regex`, table vs. JSON output) — mocked
gateway (`httpx.MockTransport`), no running stack needed.

## Invalid documents (P105-S52)

An import whose document fails validation (`POST /config/import`, `/config/fleet-import`, also a
tenant template through fleet-management) answers `422` with pydantic's error list; it was an
unhandled `500` before (found by the platform rehearsal: a template without `exported_at`).

## Office properties (P108-S7, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

Object types carry `office_properties` in the export and the import; an entry without the field (an
older export) leaves the target installation's list as it is.

**P109-S6:** `object_types` also carries `requires_aktenplan_unit` (folder types). `None` from an older
export leaves the setting as it is, and a folder type's `kennzeichen_format` may use
`{Aktenplankennzeichen}`.
