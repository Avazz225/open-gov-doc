# case-service

**Responsibility:** Cases (Concept 2.3) — bundle references (not their own copies) to documents belonging to a matter. Own lifecycle via a process instance in [workflow-service](../adr/0018-spiffworkflow-lgpl-license.md) (7.1, P6-S1): while the case is open, the current version of each referenced document is resolved dynamically; upon reaching the BPMN end state, the reference structure is fixed as a **closure snapshot**. UI: `user-ui`'s "Umlaufmappen" pane (Post-Roadmap Phase 34 Session 3, ADR 0141). Since Post-Roadmap Phase 19 Session 5 (ADR 0070), gated by `case.read`/`case.write` RBAC — since Post-Roadmap Phase 35 Session 2 ([ADR 0144](../adr/0144-case-per-case-resource-type.md)), against a REAL per-case `permission-service` resource, not just the installation-wide root (see "Open Points").

**Concept Reference:** 2.3, 5.6 (records disposal, since P7-S3b)
**Own Postgres Schema:** `case` (tables `cases`, `case_document_reference`, `case_archival_config`, `pseudonymized_attribute` since Phase 58 Session 1) — `"case"` is a reserved SQL keyword (`CASE WHEN`); SQLAlchemy quotes it automatically in generated DDL statements, but raw SQL strings (`main.py`, `tests/conftest.py`) must quote it themselves as `"case"`. The table for cases is therefore deliberately named `cases` (plural), not `case`, to avoid needing this quoting requirement twice.

## API

**RBAC since Post-Roadmap Phase 19 Session 5** ([ADR 0070](../adr/0070-case-service-rbac.md)): every endpoint below requires `X-DMS-Principal` (`401` without it) and checks `case.read`/`case.write` against `permission-service` (`403` on rejection) — **except** `GET /cases/due-for-archival` and `PUT /cases/{id}/archived`, both purely internal callbacks from `archival-service` with no human caller, deliberately ungated. Since **Post-Roadmap Phase 35 Session 2** ([ADR 0144](../adr/0144-case-per-case-resource-type.md)): collection-level endpoints (`POST`/`GET /cases`, `GET /cases/by-vorgangsnummer`, `case-archival-config`, `case-number-config`) still check `resource_id="root"` as their baseline gate, but every per-case endpoint (`POST .../register`, `GET /cases/{id}`, the document-reference endpoints, `archive-request`/`archive-status`) now checks `resource_id=<case_id>` — a real, admin-scopable `permission-service` `ResourceNode` per case, registered synchronously on creation (`POST /resources`, not just the async `case.resource.created` event `folder-service`'s own resources use). Every per-case endpoint checks the case actually EXISTS (`404`) before checking permission (`403`) - see ADR 0144 "Rationale" for why the order matters. Since **Post-Roadmap Phase 39 Session 4** ([ADR 0154](../adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md)): `GET /cases`/`GET /cases/by-vorgangsnummer` ALSO row-level-filter their results (`_filter_cases_by_permission`, `check_batch` against each returned case's own `resource_id`) after the unchanged `root` baseline check — closes the previously all-or-nothing listing gap (a case narrowed via its own `ResourceNode`'s `inherit=False`/a dedicated `RoleAssignment` is now correctly excluded from the LIST too, not just individually `403` if fetched directly).

| Method | Path | Description |
|---|---|---|
| `POST` | `/cases` | Create (`name`, optional `object_type_id`/`attributes`, `process_definition_id`, `created_by`, optional `initial_data`) — validates `object_type_id` (if set) against the Object-Type Service (always as a root object, no folder parentage). Since **P15-S3**, also automatically assigns a `vorgangsnummer` (case reference number, 2.3/2.5), see below. Since **Post-Roadmap Phase 31 Session 2**: optional `draft` field skips that assignment, see "Draft / Pre-Registration Lifecycle" below. **Since P56-S1** ([ADR 0152](../adr/0152-maintenance-mode-service-to-service-enforcement-scoping.md) "Category A"): `503` while system-wide maintenance mode is active, checked before authentication. **Since P68-S1** ([ADR 0200](../adr/0200-p66s2-business-key-validation-regression-correction.md)): the `Case` row is now created and committed **before** the process instance is started in workflow-service (with `business_key = case_id`, `process_instance_id` filled in via a follow-up update once the instance exists) — previously the instance was started first, which briefly (P66-S2 only) broke case creation entirely once workflow-service started validating `business_key` against this service's own `GET /cases/{id}`, since the case genuinely didn't exist yet at that moment. `400` for an unknown `process_definition_id` — the already-committed row is removed again via a narrowly-scoped `repository.delete_unstarted_case` before returning, preserving "nothing persisted on a 400" |
| `POST` | `/cases/{id}/register` | Draft → registered transition (Post-Roadmap Phase 31 Session 2, ADR 0113) — assigns the Vorgangsnummer deferred by `draft=true` above. `409` if already registered, see below |
| `GET` | `/cases` | List, filter by `status`/`object_type_id` |
| `GET` | `/cases/by-vorgangsnummer?value=...` | Case reference number lookup (2.5/3.3, since P15-S3) — registered before `/cases/{id}`. Returns a list (consistent with document-service's file reference number lookup), even though `vorgangsnummer` is globally unique by construction. For the new `mail-connector` |
| `GET` | `/cases/due-for-archival` | Internal call from `archival-service` (5.6, since P7-S3b) — registered before `/cases/{id}` so that `"due-for-archival"` is not interpreted as `{case_id}` |
| `GET` | `/cases/{id}` | Detail — `404` |
| `POST` | `/cases/{id}/documents` | Add document reference (`document_id`, `added_by`) — `400` if `document_id` is unknown according to the Document Service, `404` if the case is unknown, `409` if it is already closed |
| `DELETE` | `/cases/{id}/documents/{document_id}` | Soft-remove a reference (`removed_by`) — the row is retained (traceability), `404`/`409` analogous |
| `GET` | `/cases/{id}/documents` | All references (active + removed) including resolved version: open → live `current_version_number`/`deleted_at` from the Document Service, closed → fixed `snapshot_version_number`, no more Document Service calls needed. **Since Post-Roadmap Phase 36 Session 2**: additionally `has_active_quarantine` (ADR 0116), always live-resolved regardless of case/reference status, see "Two-Stage Reference Model" below |
| `POST` | `/cases/{id}/archive-request` | Manual records-disposal trigger (5.6, since P7-S3b) — `409` if the case is not yet closed |
| `GET` | `/cases/{id}/archive-status` | Read disposal status (`archive_after`/`archived_at`, since P7-S3b) |
| `PUT` | `/cases/{id}/archived` | Internal callback from `archival-service`, once the XDOMEA package is verified (since P7-S3b) — publishes `case.archived`. Since P89-S1 it also resolves `retention_until`/`full_deletion` from the config |
| `GET` | `/cases/due-for-destruction` | P89-S1 ([ADR 0235](../adr/0235-case-service-destruction-scheduling-scoping.md)): archived cases whose `retention_until` has passed and that aren't destroyed. Ungated like `due-for-archival`; registered before `/cases/{id}` |
| `GET` | `/deletion-register?case_id=` | P89-S2: the deletion register for cases, newest first. Ungated until P106-S3; since then `admin.deletion` or `admin.retention` ([ADR 0290](../adr/0290-fault-tolerance-and-kubernetes-hardening.md)) |
| `POST` | `/cases/{id}/reconcile-restore-deletion` | P89-S2: deletion reconciliation after a restore (10.4), `X-DMS-Roles: dms-admin` (`403` otherwise). Destroys a case that came back with the restored database again, without the due/quarantine checks; a tombstone is a no-op `204`; `404` for an unknown case |
| `POST` | `/cases/{id}/destroy` | P89-S1: destroys a due case. **Gated** by the disposal-callback capability (`document.disposal_callback`, role `archival-service-callback`) because it is irreversible. `409` when not due/already destroyed or while a referenced document is actively quarantined; `503` when that can't be checked. Returns `{case_id, vorgangsnummer, mode, destroyed_at, document_reference_count}`, publishes `case.destroyed` |
| `GET`/`PUT` | `/case-archival-config` | Installation-wide disposal configuration (`default_archive_after_days_closed`, `archive_encryption_enabled`, since P7-S3b) |
| `GET`/`PUT` | `/case-number-config` | Case reference number format string (2.5, since P15-S3, default `{YYYY}-{Laufende_Nummer}`) — `400` on an unknown placeholder or missing `{Laufende_Nummer}` |
| `POST` | `/cases/{id}/attributes/{name}/pseudonymize` | Pseudonymize one `personal_data: true` attribute (5.2, Phase 58 Session 1) — gated by `admin.attribute_pseudonymization`, see "Attribute-Level Pseudonymization" below |
| `POST` | `/cases/{id}/attributes/{name}/reveal` | Decrypt and transiently return the original value (5.2, Phase 58 Session 1) — gated by `admin.attribute_reveal` |
| `GET` | `/cases/{id}/attributes/pseudonymized` | Which attributes are currently pseudonymized (5.2, Phase 58 Session 1) — gated by `case.read`, no plaintext exposed |
| `POST` | `/reorg/cases/by-documents` | Since P105-S61 (ADR 0289 Decision 7), services only (`403` otherwise): `{document_ids, attribute}` → `{cases: [{id, name, object_type_id, value, document_ids}]}`, active references only, destroyed cases left out |
| `POST` | `/reorg/cases/{id}/reassign` | Since P105-S61, services only: `{attribute, value, run_id}` — needs the acting user's `case.write` on the case; sets the attribute when the type defines it (else `skipped: "attribute_not_defined"`), validated like a new case; idempotent; publishes `case.reassigned` |
| `GET` | `/healthz` | Health check |

## Data Model

- `cases`: `id` (UUID), `name`, `object_type_id` (opaque reference, optional), `attributes` (JSON), `status` (`"open"`|`"closed"`), `process_definition_id`/`process_instance_id` (opaque references to workflow-service), `created_by`/`created_at`, `closed_at` (nullable), `archive_after`/`archived_at` (both nullable, 5.6, since P7-S3b), `vorgangsnummer` (nullable — only assigned for cases newly created from P15-S3 onward, 2.3/2.5), `registered_at` (nullable, since Post-Roadmap Phase 31 Session 2, ADR 0113 — `NULL` while a draft, see "Draft / Pre-Registration Lifecycle" below).
- `case_document_reference`: `id`, `case_id` (FK), `document_id` (opaque reference to document-service), `added_by`/`added_at`, `removed_by`/`removed_at` (both nullable — soft deletion instead of hard delete), `snapshot_version_number` (nullable, only set after closure).
- `case_archival_config` (5.6, since P7-S3b): single row (`id=1`, same singleton pattern as document-service's `RetentionConfig`) — `default_archive_after_days_closed` (integer, nullable), `archive_encryption_enabled` (boolean), `updated_at`.
- `case_number_config`/`case_sequence` (2.5, since P15-S3): see "Case Reference Number" below.
- `pseudonymized_attribute` (5.2, since Phase 58 Session 1): see "Attribute-Level Pseudonymization" below.

The `business_key` of the started process instance is deliberately **identical to the case ID** (no separate field) — the sole basis on which `consumer.py` matches a later instance completion to the right case (see "Closure Snapshot" below).

## Two-Stage Reference Model (2.3)

- **While the case is open**: `GET /cases/{id}/documents` resolves `current_version_number`/`deleted_at` live for every active reference via `GET /documents/{id}` (document-service) — no own state, always the current status. A soft-deleted original remains retrievable through this endpoint (`deleted_at` set instead of `404`) — this alone already covers the concept requirement "reference remains traceable when the original is deleted," without any extra logic in this service. **Since Post-Roadmap Phase 38 Session 4** ([ADR 0149](../adr/0149-teamspace-permission-anchoring-broad-rbac-retrofit.md)): `document_client.py`'s `get()` sends a fixed `X-DMS-Principal: case-service` header — `GET /documents/{id}` previously had no permission check at all.
- **Closure snapshot**: once the associated process instance reaches the BPMN end state (`workflow.instance.completed`, see below), the then-current version is fixed in `snapshot_version_number` for every reference still active at that point. Later changes to the referenced original document no longer affect this case afterward. References already removed (soft-deleted before closure) remain without a snapshot.
- If a referenced document is no longer reachable via document-service at closure time, the reference remains without a `snapshot_version_number` (no error, no lost reference) — the same "remains traceable" handling as for regular read access.
- **`has_active_quarantine`** (14.2, [ADR 0116](../adr/0116-records-quarantine-destruction-scheduling.md), since Post-Roadmap Phase 36 Session 2) is a THIRD, independent resolution on every reference — always live via the ungated `GET /documents/{id}/has-active-quarantine`, regardless of `case.status`/`removed_at`, since quarantine is a visibility flag that can change at any time and is not part of the closure-snapshot concept above. This surfaces the document's own already-existing quarantine status; case-service itself has **no** quarantine mechanism of its own and none is planned — it has no destruction-scheduling primitive to hook one into, the same "no realistic entry point" conclusion already reached for redaction (ADR 0115) and hand-folders/work-trays (ADR 0118).

## Closure Snapshot: Event Instead of Polling

case-service is the **first consumer** of workflow-service's `workflow.instance.completed` (previously a pure producer, see `docs/services/workflow-service.md`). The handler (`consumer.py`) looks up the case directly via `business_key` — if it finds no matching case (instance does not originate from case-service) or it is already `closed`, the event is ignored. There is no polling endpoint in workflow-service; this event is the only available mechanism.

~~**Known race condition** (not fixed, see "Open Points"): if `POST /cases` starts a fully automated process without a manual task, workflow-service may already publish `workflow.instance.completed` before this service's own `Case` row is committed within the same request — the event would then find no matching case and be lost, leaving the case incorrectly `open`.~~ — **closed in Phase 44 Session 4**: `POST /cases` now checks `instance["status"]` immediately after `start_instance` returns (already known synchronously, no need to wait for or race against the event) and, if it's already `"completed"`, closes the case itself right there (`repository.close_case(session, case, snapshots={})` + `case.closed` publish) instead of relying on the NATS event for this specific, already-known-at-creation-time case. The event-driven path (`consumer.py`) is untouched and remains the mechanism for every OTHER case (one with a manual task, completing well after `POST /cases` already returned) — its own `case.status != "open"` guard means it simply no-ops if it happens to still see this event for an already-closed case, so there's no double-close risk regardless of delivery timing.

## Object Type Integration (2.2)

Like document-service/folder-service: `object_type_id` is optional; if set, `POST /object-types/{id}/validate` is called. Unlike documents/folders, this **always assumes a root object** (`parent_object_type_id=None`, `parent_is_root=True`) — a case does not conceptually live in the folder tree (2.2a), but is a standalone object type.

**Status-transition gating (4.5/7.1, Phase 45 Session 4, split out of the former P45-S3, see [ADR 0165](../adr/0165-ocr-review-manual-task-workflow-integration.md) and [ADR 0166](../adr/0166-status-transition-constraint-engine.md))**: `Case.status`'s `"open"`→`"closed"` transition is the first (and, for now, only) real status-transition trigger anywhere in this codebase. `status_transitions.close_with_validation()` gates BOTH existing closure call sites (`main.py`'s synchronous branch for a fully-automated process, and `consumer.py`'s `workflow.instance.completed` handler) through the SAME `POST /object-types/{id}/validate` call already made at creation, now additionally passing `status_transition={"from": "open", "to": "closed"}`. A no-op (always allowed) when `object_type_id` is unset — the same "absence = no restriction" default every other optional per-object-type integration already follows.

**On rejection**, the case stays `"open"` (the BPMN instance itself still completes normally either way — only the case's own status is gated, not the workflow) and a new `case.close_blocked` event is published with the constraint engine's error messages, visible in the audit trail. **There is deliberately no automatic retry mechanism**: `Case.attributes` is immutable after creation (no `PATCH` endpoint exists) — the one exception since P105-S61 is the services-only `POST /reorg/cases/{id}/reassign`, which sets a single attribute, so an object type declaring a `requiredAttributes` rule for this transition effectively requires the caller to supply that attribute already at `POST /cases` time if auto-closure should ever succeed — a known, accepted limitation (see ADR 0166), not a bug.

## Records Disposal (5.6, since P7-S3b)

Only **closed** cases are eligible for records disposal — the actual transfer mechanics (generating the XDOMEA 4.0.0 message, packaging referenced document contents, encrypting, archiving) live entirely in `archival-service` (see `docs/services/archival-service.md` "XDOMEA Records Disposal for Cases"), this service remains the sole authority for the case lifecycle fields.

- **Triggering**: unlike documents (`ObjectType.default_archive_after_days`, per object type), there is **no per-object-type default** here — `ObjectType.applies_to` is strictly `"document"`|`"folder"`, cases use `object_type_id` only loosely for attribute validation, with no own `applies_to` category. Instead, an **installation-wide** `CaseArchivalConfig.default_archive_after_days_closed` (singleton, same pattern as `RetentionConfig`), resolved in `close_case()` at closure time (`archive_after = closed_at + default_archive_after_days_closed`) — not at creation as with documents, since records disposal is not possible before that. Additionally a manual trigger `POST /cases/{id}/archive-request`, which returns `409` if the case is not yet closed.
- **Encryption**: also installation-wide (`CaseArchivalConfig.archive_encryption_enabled`), for the same reason there is no counterpart to `ObjectType.archive_encryption_enabled`.
- **No dehydration for cases themselves** — a case has no own live content (only references); only the referenced documents go through their own, independent P7-S3 archiving/dehydration cycle.
- **`GET /cases/due-for-archival`** filters on `status="closed" AND archive_after <= now AND archived_at IS NULL` — registered before `/cases/{id}` (route ordering, see above).

## Destruction (P89-S1, [ADR 0235](../adr/0235-case-service-destruction-scheduling-scoping.md))

The archival lifecycle had no end: an archived case stayed forever. Destruction mirrors archival.
- **Schedule:** `retention_until`/`full_deletion` on `Case` are resolved when archival-service reports
  the case archived (`mark_archived`), from two new `CaseArchivalConfig` fields:
  `default_retention_days_after_archived` (null = never due) and `default_full_deletion`.
  - `PUT /case-archival-config` writes them only when sent, so admin-ui's older two-field form can't
    reset them.
  - A `retention_until` set earlier stays.
- **Due:** `GET /cases/due-for-destruction` lists archived, not yet destroyed cases with `retention_until
  <= now`. archival-service polls it (since P89-S2, see `docs/services/archival-service.md` "Case
  Destruction"), as it does `due-for-archival`.
- **Destroy:** `POST /cases/{id}/destroy`.
  - **Always removed:** the case's document references and pseudonymized attribute values, its
    contents.
  - **`full_deletion=false` (default) → tombstone:** the row stays with id, Vorgangsnummer, the
    lifecycle dates and `destroyed_at`; name and attributes are cleared (both can hold personal data).
    It stays readable by id, but drops out of `GET /cases` and the due list. A second destroy is `409`.
  - **`full_deletion=true` → deleted:** the row goes; a later `GET` is `404`.
  - **Referenced documents are not touched:** they have their own retention (5.2).
- **Block, don't cascade (ADR 0235 Decision 4):**
  - while any referenced document is under active records quarantine, the destroy is refused (`409`
    naming the documents);
  - if document-service can't answer, `503`, fail closed. The pipeline retries.
- **Gate:** archival-service's existing disposal-callback capability rather than a new `case.*` one.
  Seeded roles aren't updated on existing installations, so a new capability would need a manual
  migration everywhere.
- **Deletion register (P89-S2):** every destruction writes a `case_deletion_register_entry`
  in the same transaction: case id, Vorgangsnummer, `trigger` (`retention_expiry`/
  `restore_reconciliation`), `mode`, `document_reference_count`, `reason`, `triggered_by` and the time.
  So there is no destruction without its entry.
  - `case.destroyed` carries the same fields plus `register_entry_id`. audit-service appends it to its
    append-only deletion ledger, the copy a database restore can't roll back.
  - A full deletion also publishes `case.resource.deleted`, and permission-service drops the case's
    resource node. A tombstone keeps its node because it stays readable.
- **Restore (10.4, P89-S2):** `scripts/restore.sh` checks ledger entries of type `case` against the
  restored database. A case "came back" when its row exists and `destroyed_at` is null; for such a case
  it prints the `reconcile-restore-deletion` call.

## Attribute-Level Pseudonymization (5.2, Phase 58 Session 1, [ADR 0177](../adr/0177-pseudonymization-retention-trigger-and-folder-case-mirroring.md))

Manual-only mirror of `document-service`'s own mechanism ([ADR 0156](../adr/0156-attribute-pseudonymization-reversible-vault.md)) — same eligibility rule (`personal_data: true` in the object-type schema, non-empty live value), same reversible AES-256-GCM vault (`crypto.py`, its own copy, not shared with `document-service`'s/`folder-service`'s), same RBAC (`admin.attribute_pseudonymization`/`admin.attribute_reveal`, the identical GLOBAL capabilities those two services already use). `GET .../pseudonymized` is gated by `case.read`, same existence-before-permission ordering every other per-case endpoint uses (ADR 0144).

- **Key**: `DMS_ATTRIBUTE_PSEUDONYMIZATION_KEY` — a SEPARATE key from `document-service`'s/`folder-service`'s own.
- **No automatic retention-expiry trigger** — deliberately not built. Unlike `document-service`/`folder-service`, `case-service` has no `retention_until`/`full_deletion` mechanism or `_retention_poll_loop` at all (cases are only ever open → closed → optionally archived via records disposal above, a conceptually different mechanism), so there is no poll-loop phase to hook an automatic trigger into.
- **No vault-entry cleanup on hard delete needed** — unlike documents/folders, a `Case` row is never physically removed in this codebase (only closed/archived), so the FK-violation risk [ADR 0169](../adr/0169-pseudonymization-vault-retention-tied-to-document-lifecycle.md) fixed for `document-service`/`folder-service` does not exist here.

## Case Reference Number (2.3/2.5, since P15-S3)

Every new case automatically gets a server-generated, **installation-wide unique** `vorgangsnummer` (case reference number) (`POST /cases` internally calls `repository.next_vorgangsnummer()` before the row is created) — basis for the new `mail-connector` (2.5/3.3), which needs to be able to automatically match incoming mail to a case based on a case reference number found in the subject/body.

- **A single installation-wide counter instead of a per-object-type counter** (unlike document-service's file reference number generator, P5e-S1) — `ObjectType.applies_to` does not recognize `"case"` as its own category (see "Object Type Integration" above); a separate, simpler generator directly in this service avoids an invasive extension of `object-type-service`. Format configurable via `GET`/`PUT /case-number-config` (default `{YYYY}-{Laufende_Nummer}`, placeholders `{YYYY}`/`{YY}`/`{Laufende_Nummer}`), atomic year counter (`case_sequence`, `SELECT ... FOR UPDATE`, identical idiom to `object_type_service.ObjectTypeSequence`).
- **Not changeable via PATCH** (unlike `Kennzeichen`, the file reference number) — a stable, purely system-assigned reference is a prerequisite for reliable matching, no use case for a subsequent admin change in this session.
- **`GET /cases/by-vorgangsnummer?value=...`** returns a list (consistent with the analogous document endpoint), even though the case reference number is globally unique by construction.
- Complete architecture rationale: [ADR 0053](../adr/0053-posteingang-postausgang-pop3-loopback-connector-and-cross-service-matching.md).

## Draft / Pre-Registration Lifecycle (Post-Roadmap Phase 31 Session 2, [ADR 0113](../adr/0113-draft-registration-lifecycle.md))

`POST /cases` accepts an optional `draft` field (`bool`, default `false`). When `true`, the Vorgangsnummer
assignment above is skipped entirely — `Case.vorgangsnummer` and the new `Case.registered_at` (nullable
timestamp) both stay `NULL`, everything else (workflow instance start, object-type validation) proceeds
unchanged. A new `POST /cases/{id}/register` endpoint (same `case.write` permission as create) performs
the deferred assignment and sets `registered_at`; `409` if the case is already registered. Unlike
document-service's equivalent, this can never fail with a "no generator configured" `422` —
`next_vorgangsnummer()` is a single, always-configured, installation-wide generator, not a per-object-type
one.

`registered_at` is a deliberately separate field from `vorgangsnummer`'s existing nullability (which
predates this session, for the unrelated reason that P15-S3 never backfilled it onto older rows) — see
ADR 0113 for why the two can't be conflated. A regular (non-draft) case is registered immediately;
existing rows were backfilled the same way, once, the moment the column was added.

## Events

**Publishes** (stream `case`, `ensure_stream=True`):

| event_type | payload |
|---|---|
| `case.created` | `{name, created_by}` |
| `case.document.added` | `{document_id, added_by}` |
| `case.document.removed` | `{document_id, removed_by}` |
| `case.closed` | `{process_instance_id}` |
| `case.close_blocked` | `{errors}` (**since Phase 45 Session 4**) — the object type rejected the `"open"`→`"closed"` transition, see "Object Type Integration" above |
| `case.reassigned` | `{run_id, attribute, old_value, new_value}` (since P105-S61, ADR 0289 Decision 7), actor = the acting user; only when the value changed |
| `case.archived` | `{}` (5.6, since P7-S3b) — callback from `archival-service`, once the XDOMEA package is verified |
| `case.destroyed` | `{mode, vorgangsnummer, document_reference_count, trigger, reason, triggered_by, register_entry_id}` (+ `reconciliation_of_entry_id` on a restore reconciliation), **since P89-S1/S2** — also lands in audit-service's deletion ledger |
| `case.resource.deleted` | `{resource_id}` (**since P89-S2**) — only for a full deletion, consumed by permission-service's `structure_consumer.py` |
| `case.resource.created` | `{resource_id, parent_id, resource_type}` (Post-Roadmap Phase 35 Session 2, ADR 0144) — same generic structure-event contract `folder-service` produces (`permission-service`'s `structure_consumer.py` is prefix-agnostic); published for symmetry/self-healing alongside the SYNCHRONOUS `POST /resources` call that's the actual authoritative registration, see "Open Points" |

**Consumes:** `workflow.instance.completed` (see "Closure Snapshot" above).

**Audit integration**: since this session, the Audit Service also consumes `case.>` (same immediate-addition pattern as for every previous new producer stream).

## Self-Registration (Concept 3.2a)

Registers itself with the registry at startup (`libs/dms-registry-client`), identical pattern to every other service. Opt-in via `DMS_REGISTRY_SERVICE_BASE_URL`/`DMS_SELF_ADDRESS`. The gateway needs no code change of its own — routing runs fully dynamically via `service_type="case-service"`.

## Sensors (Concept 10.1)

None yet — follows in Phase 11.

## Tests

**Intermittent hang fixed (P98-S2):** `lifespan` cancelled `reconcile_task` but never awaited it.
- The reconcile runs once right at startup. Cancelled mid-transaction, its connection stayed open in
  Postgres after `engine.dispose()`, holding a lock on `"case".cases`.
- The next test's `_clean_tables` (`TRUNCATE`) then waited forever. Seen in the P97-S3 regression and
  reproduced in P98-S2: 2 hangs in 7 runs at the same test, the 14th.
- The task is now awaited (`bounded_shutdown_step`), as in the other services. signature-service had
  the same pattern for its background tasks and got the same fix.

`uv run pytest services/case-service/tests` (**87 tests since Phase 58 Session 1**, +14: new
`test_attribute_pseudonymization.py` — RBAC/eligibility/round-trip/409 for the manual pseudonymize/
reveal/list endpoints, mirroring `document-service`'s/`folder-service`'s own test files).

Older history: 73 tests since P56-S1, +1:
`test_create_case_rejected_during_maintenance_mode` — `X-DMS-Maintenance-Active: true` → `503`, fires
before authentication and before the `workflow_client.start_instance` cascade this check exists to
guard, see [ADR 0152](../adr/0152-maintenance-mode-service-to-service-enforcement-scoping.md) "Category
A". Before that, 72 tests since Phase 45 Session 4, +4: two new
`test_api.py` cases (`object_type_with_close_requirement` fixture, a real object type with a
`status_transitions` rule against the real running object-type-service) proving a fully-automated
process leaves the case `"open"` when the required attribute is missing and closes it immediately
when present; two new `test_consumer.py` cases (`FakeObjectTypeClient`) proving the same for the
async `workflow.instance.completed` path — see "Object Type Integration" above and
[ADR 0166](../adr/0166-status-transition-constraint-engine.md). Previously 68 tests, +1:
`test_create_case_for_a_fully_automated_process_closes_immediately` — a real `POST /cases` against a
genuinely zero-manual-task BPMN, `fixtures/no_tasks.bpmn`, asserts the returned case is already
`"closed"`, not `"open"`, closing the real race condition documented under "Closure Snapshot" above.
Before that, 67 tests, of which 1 new since **Post-Roadmap Phase 39
Session 4** ([ADR 0154](../adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md)):
isolating one case via `inherit=False` correctly excludes it from `GET /cases`'s result list while a
non-isolated case stays visible — the decisive proof that row-level filtering, not just the unchanged
`root` baseline check, is actually enforced; before that, 66 tests, of which 1 new since **Post-Roadmap Phase 36 Session 2** ([ADR 0116](../adr/0116-records-quarantine-destruction-scheduling.md)): a real set/release round trip against the live-running `document-service` confirms `GET /cases/{id}/documents` reflects `has_active_quarantine` correctly at each stage — before that, 65 tests, of which 4 new since **Post-Roadmap Phase 35 Session 2** ([ADR 0144](../adr/0144-case-per-case-resource-type.md)): a case's `ResourceNode` exists the instant `POST /cases` returns, no polling needed; the `case.resource.created` event is also published (symmetry); a `RoleAssignment` scoped to one specific case's `resource_id` genuinely restricts read access to just that case (the decisive proof of real value, not just plumbing); collection-level endpoints still check `root` unchanged — one existing test (a case created via direct `repository` access, bypassing `POST /cases`'s registration) additionally updated in place to register the `ResourceNode` explicitly, no net count change from that one — the exact prior count was not tracked precisely across the many intervening sessions this doc's own "Tests" section had fallen behind on documenting (last precisely updated at P15-S3, **45 tests**), so the delta above isn't stated as a precise "+N" against that stale figure. Since **P15-S3**, 6 new: unique `vorgangsnummer` for each new case, `GET /cases/by-vorgangsnummer` hit/empty, `case-number-config` roundtrip including rejection of a format without `{Laufende_Nummer}`/with an unknown placeholder; previously 39 tests, of which 13 new since P7-S3b):
- `test_repository.py` — pure DB logic (creating, adding/removing references, closure snapshot including edge cases: a removed reference stays without a snapshot, a missing `document_id` in the snapshot dict stays without a snapshot) — runs against real Postgres as everywhere in the project, no HTTP calls (`repository.py` knows nothing about sibling services). Since P7-S3b additionally: `archive_after` resolution in `close_case` (with/without a configured default), `CaseArchivalConfig` CRUD, `list_due_for_archival` filter, `request_archive` including `CaseNotClosedError` for an open case, `mark_archived`.
- `test_consumer.py` — a simulated `workflow.instance.completed` event sent directly to the handler (no real NATS needed, same pattern as `notification-service/tests/test_consumer.py`), fake `DocumentClient` instead of real HTTP.
- `test_api.py` — real integration tests against locally reachable `workflow-service`/`document-service`/`object-type-service` instances (same pattern as document-service's `folder_client`/`object_type_client` tests) — each test case creates its own process definition/test document. Deliberately does **not** cover actual asynchronous event delivery (see `test_consumer.py` for consumer logic, live smoke test for end-to-end wiring). Since P7-S3b additionally: `/cases/due-for-archival`, `/case-archival-config` roundtrip, `409` for a records-disposal request on an open case, complete trigger→callback roundtrip for a case closed directly via `session`/`repository` (no full BPMN run needed to test only the records-disposal endpoints).
- **Live smoke test**: `docker compose build case-service document-service` + `up -d`, uploaded a BPMN process with a manual task, created a case (`process_instance_id` set), referenced two documents, checked in a new document version (dynamic reference confirmed: `GET .../documents` shows the new version), completed the manual task, waited briefly, confirmed closure (`status="closed"`, `snapshot_version_number` fixed, further version changes to the original no longer take effect) — test data subsequently deleted.
- **Live smoke test for status-transition gating** (Phase 45 Session 4): created a real object type (`status_transitions`: `open`→`closed` requires `Abschlussgrund`) against the real running object-type-service; a case created against a zero-manual-task process WITHOUT the attribute stayed `"open"` after the BPMN instance completed, with `case.close_blocked` recorded in the audit trail (exact constraint-engine error message); a case created WITH the attribute closed immediately as before. Repeated the blocked scenario via a manual-task process (real task completion → `workflow.instance.completed` → `consumer.py`'s path) to confirm BOTH call sites are gated identically — same block, same audit event.
- Pure backend session, no browser test needed (not on the UI sessions list in `IMPLEMENTATION_PLAN.md`).

## Acting Identity (P85-S3, [ADR 0240](../adr/0240-acting-identity-from-verified-principal.md))

Case creation, registration, adding or removing document references, and pseudonymize/reveal record the
request principal (`created_by`, `registered_by`, `added_by`, `removed_by`, `pseudonymized_by`,
`revealed_by`); the body fields were removed in P85-S5. mail-connector adds mail-created documents to a
case as `mail-connector` on behalf of the mailbox's user (before: the non-service principal
`system:mail-connector`, plus `added_by` in the body).

## Paged Listing (P95-S1f)

`GET /cases` takes `limit` (default 100, at most 500) and `offset` and returns newest first.
- Rows are read in chunks and filtered by permission (ADR 0154) until the page is full, so `offset` counts
  cases the caller may read.
- Before, every case came back at once: 5,822 open ones after two load-test runs, with p50 2.5 s.
- The internal `repository.list_cases` without `limit` still returns everything, oldest first (startup
  backfill).
- user-ui and reviewer-ui load 100 at a time, with "Weitere laden".

## Workflow Start Without a Known Outcome (P95-S1c)

Before, a timeout, connection error or `5xx` from workflow-service while creating a case gave the caller a
`500`, and left the case in the database without a process instance. Often the start had gone through
anyway: P95-S1's load test left 520 such cases, 436 of them with an instance.

Now:
- **Lookup first:** `WorkflowClient.start_instance` raises `WorkflowUnavailableError` for these failures,
  and `create_case` looks the instance up (`GET /instances?business_key=<case_id>`). If it exists, the
  case is adopted and the creation finishes normally (`201`).
- **Otherwise `503`:** the response has `Retry-After: 5` and
  `detail: {message, case_id}`. The case is **not** deleted at once, because a start that is still running
  would then leave an instance without a case.
- **Reconciliation** (`_reconcile_unstarted_cases`, at startup and every
  `DMS_UNSTARTED_CASE_RECONCILE_INTERVAL_SECONDS`, default 600 s). It handles open cases without an
  instance that are older than `DMS_UNSTARTED_CASE_GRACE_SECONDS` (default 300 s):
  - **Instance found:** linked and finished like a normal creation (resource node, `case.created`, closed
    at once if the instance already completed).
  - **No instance:** the case is removed. It was never returned to anyone.
  - **Documents added meanwhile:** the case is kept and logged.
  - **workflow-service unreachable:** the reconciliation pauses until the next tick.
  - **Replicas:** batches are taken with `FOR UPDATE SKIP LOCKED`.
- **Live at the first start (2026-11-25):** 436 cases adopted (and closed, their load-test instances had
  completed), 83 removed. One closed test case from P89 without an instance was left alone, because only
  open cases are reconciled.

## Circulation Folders (P93-S3, [ADR 0249](../adr/0249-changing-running-processes-and-lane-semantics.md))

A case created from a circulation definition (workflow-service's seeded "Umlauf" template) passes its route
as `initial_data.dms_route`. When workflow-service refuses the start with `422` (no route, an unknown
group), `POST /cases` now answers `422` with that detail and removes the just-created row - before, the
`422` surfaced as a `500` and left an unstarted case behind. Test: `test_circulation_case_needs_a_route`.

## Deleting probe cases (P107-S5, [ADR 0291](../adr/0291-leftover-gaps-search-configuration-audit-keys.md))

- `POST /cases/{id}/delete {reason}` (records disposal administration, `admin.deletion`) removes a case
  left behind by a test or a load run.
- **Only a probe case:** no active document reference, never archived, no running process. A process
  still running is named with its terminate call (`POST /instances/{id}/terminate`) - a terminated
  process leaves its case open, so case-service asks workflow-service for the state; anything else
  goes through retention and destruction. `409` with the reason otherwise.
- **The trail:** the same as a destruction: a deletion-register entry with trigger `admin_deletion`, the
  reason and the admin, and `case.destroyed` for audit-service's ledger. The row goes entirely
  (`mode: deleted`), and its permission resource with it.

## Open Points

- ~~**No destruction for cases**~~ (ADR 0235, never listed here before) — **built in P89-S1/S2**:
  schedule on archival, the due list and a gated destroy with quarantine block (P89-S1); archival-service's
  pipeline, the deletion register, the ledger/restore integration and the admin visibility (P89-S2). See
  "Destruction".
- ~~**A fully deleted case leaves its permission `ResourceNode`**~~ — **closed in P89-S2**: a full deletion
  publishes `case.resource.deleted`, which permission-service's structure consumer already handled.

- ~~No role check/RBAC~~ — **fixed in Post-Roadmap Phase 19 Session 5** ([ADR 0070](../adr/0070-case-service-rbac.md)): all human-usable endpoints now check `case.read`/`case.write` against `permission-service` (`X-DMS-Principal` required). The two purely internal machine-to-machine callbacks (`GET /cases/due-for-archival`, `PUT /cases/{id}/archived`) remain deliberately ungated, see ADR 0070 "Decision".
- ~~No resource tree entry in permission-service~~ — **fixed in Post-Roadmap Phase 35 Session 2** ([ADR 0144](../adr/0144-case-per-case-resource-type.md)): `case-service` now registers a real `ResourceNode` per case (`resource_type="case"`, `parent_id="root"`) via a new, synchronous `POST /resources` on `permission-service` (not just an async `case.resource.created` event, unlike `folder-service`'s own registration — a purely event-driven path would leave a race window where a freshly created case is briefly unreadable by anyone, since an unregistered resource_id denies every check outright). Every per-case endpoint now checks `resource_id=<case_id>`; an admin can scope a `RoleAssignment` to one specific case through the already-generic `POST /role-assignments` (`resource_id` free-text), no new admin-ui needed. A startup backfill loop registers every case created before this session (self-healing, idempotent, re-run on every restart). ~~Documents still have no per-document resource tree entry~~ — **closed in Post-Roadmap Phase 39 Session 4** ([ADR 0154](../adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md)): `document-service` now registers an identical per-document `ResourceNode`, mirroring this exact pattern — see `docs/services/document-service.md`.
- ~~**Race condition for fully automated processes without a manual task** — see "Closure Snapshot" above. Not fixed (outside this session's core scope), cases with a process that already completes synchronously at start incorrectly remain `"open"` in this rare case.~~ — **closed in Phase 44 Session 4**, see "Closure Snapshot" above.
- **Process-specific working copies (2.3)** deliberately do not live here, but as an extension of document-service (`derived_from_document_id`/`derived_from_version_number`/`originating_case_id` on `POST /documents`, since this session) — see `docs/services/document-service.md` "Working Copies". case-service itself does not create working copies.
- **No existence check for `object_type_id` outside of validation** — like document-service/folder-service, no retroactive check for subsequently changed object type constraints.
- ~~No cross-phase link to P15-S3 wired up yet — the mail inbox/mail room functionality there is planned to build on this case API, but is not part of this session.~~ — **closed at P15-S3 itself**: `mail-connector`'s `CaseClient` (`services/mail-connector/src/mail_connector/case_client.py`) calls `GET /cases/by-vorgangsnummer` for candidate matching and `GET /case-number-config` for reference-number rendering. Stale bullet, left un-struck when that session shipped.
- ~~No role/permission check on the new records-disposal endpoints~~ (5.6, since P7-S3b) — **partially fixed in P19-S5** (ADR 0070): `POST /cases/{id}/archive-request` (human action) is now gated (`case.write`). `PUT /cases/{id}/archived` (internal callback from `archival-service`, no human caller) remains deliberately ungated — consistent with document-service's own, likewise ungated `PUT /documents/{id}/archived`.
- ~~**No retry for a failed records disposal** — a `failed` `CaseArchivalTransfer` in `archival-service` remains terminal; a repeated `POST /cases/{id}/archive-request` here would fail on the active-transfer exclusion there, as long as the old row is not handled separately.~~ — **closed**: `archival-service` already has `POST /case-archival-transfers/{id}/retry` (since ADR 0078, Post-Roadmap Phase 20 Session 2), the case counterpart to the document-level retry endpoint — resets a `failed_permanent` row back to `pending`, picked up by the existing poll loop automatically. This is exactly the "old row handled separately" case this bullet's own conditional clause anticipated. Found and struck during Phase 65+'s gap-analysis round.
- **No retry mechanism for a status-transition-blocked close** (Phase 45 Session 4) — `Case.attributes` is immutable after creation (no `PATCH` endpoint), so a case blocked from auto-closing by a `status_transitions` rule has no path to ever close automatically again; the caller must supply the required attribute already at `POST /cases` time. A known, accepted limitation, see [ADR 0166](../adr/0166-status-transition-constraint-engine.md) "Consequences".


## OData scan (P105-S34, [ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md))

`POST /odata/scan`, services only (`SERVICE_PRINCIPALS`, `403` otherwise): integration-service's read of
cases for its OData endpoint. Body `{filter, orderby, object_type_id, offset, limit}` — `filter`/`orderby`
are a resolved `libs/dms-odata` tree, never SQL; it is compiled over a whitelist of this service's
columns plus `attr:<name>` for the attribute JSON (cast only where the stored text fits the type). Sorted
with the id last, `limit` ≤ 2,000; answers `{rows, more}`, `422` for keys outside the whitelist. No
permission check here: integration-service checks each row for its caller. Shown only: not destroyed.

## Document ids for a hand-over (P105-S35)

`GET /cases/{id}/document-ids`, services only: the documents currently referenced in a case (removed
references left out). integration-service hands a whole case over after checking the user's own rights
on the case and on each document.
