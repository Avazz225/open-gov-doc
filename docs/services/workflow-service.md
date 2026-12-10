# workflow-service

**Responsibility:** Workflow engine foundation (Concept 7.1) — BPMN 2.0 import and execution via [SpiffWorkflow](https://github.com/sartography/SpiffWorkflow) (LGPLv3, [ADR 0018](../adr/0018-spiffworkflow-lgpl-license.md)), Manual/Automatic Tasks, since P6-S2 also Timer/Boundary Events (SLA time monitoring, [ADR 0020](../adr/0020-sla-timer-polling.md)), since **P6-S7** additionally the "Signature Task" (3.10, technically a special form of the Manual Task), since **P6-S9** additionally federated process steps via the Federation Hub (7.4, technically also Manual Task special forms), since **P12-S2** additionally generic connector service tasks (7.1 "triggering a connector call" — first user `migration-service`, 7.2) + `POST /instances/{id}/retry` (resumability for failed automatic steps), since **P14-S4** additionally DMN 1.3 decision tables/Business Rule Task (own SpiffWorkflow DMN support, `dmn-definitions` CRUD + export/import via the configuration export 7.3), since **P14-S5** additionally regional business calendars for SLA deadline calculation (`business-calendars` CRUD + a new `business_days(n, calendar_name)` function callable in BPMN timer duration expressions, [ADR 0042](../adr/0042-business-calendar-script-engine-injection.md)). UI follows with P6-S8 (`apps/process-designer`). Since **P6-S6** partially gated: creating/deleting process definitions requires the capability `admin.object_config` (4.6 retrofit); since **Post-Roadmap Phase 19 Session 9** ([ADR 0074](../adr/0074-workflow-instance-task-rbac.md)) instance start/task completion require `workflow.write` (granted to "everyone" by default, ADR 0067); since **P62-S2** `POST /instances/{id}/retry` requires the same `workflow.write` check (previously the one sibling endpoint left ungated). All three respect the system-wide maintenance mode (emergency shutdown, 4.8) — see [ADR 0024](../adr/0024-not-shutdown-gateway-enforced.md).

**Concept reference:** 7.1, 4.6, 4.8, 3.10, 7.4, 7.2
**Own Postgres schema:** `workflow` (tables `process_definition`, `process_instance`, since P6-S9 additionally `federation_identity`, `federation_task`, since P14-S4 additionally `dmn_definition`, since P14-S5 additionally `business_calendar`)

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/process-definitions` | Create (multipart: `bpmn_xml` file, `name`, optional `process_id`) — parses the BPMN XML via SpiffWorkflow; without `process_id` it is resolved automatically, but only if the file contains exactly one executable top-level process. `422` for unparsable/ambiguous BPMN file. **Since P6-S6**: requires `X-DMS-Principal` with the capability `admin.object_config` (4.6), otherwise `403`. **Since P6-S8**: `name` is the process family key — an already existing name automatically creates the next `version` instead of `409` (see "Versioning" below). **Since Post-Roadmap Phase 21 Session 4** ([ADR 0087](../adr/0087-bpmn-import-review-gate.md)): optionally gated via a four-eyes mechanism (`workflow.process_definition.import`) — by default (no approval requirement configured) behavior is unchanged, `201` + `ProcessDefinitionOut`; with the approval requirement enabled, instead `202` + `{status: "pending_approval", approval_request_id}`, creation only happens asynchronously after approval, see "BPMN import review gate" below |
| `GET` | `/process-definitions?name=` | Without `name`: newest version per process family. **Since P6-S8** with `name`: complete version history of this family, newest first (metadata only, without `bpmn_xml`) |
| `GET` | `/process-definitions/{id}` | Detail incl. `bpmn_xml` — `404` |
| `DELETE` | `/process-definitions/{id}` | Delete — `409` if process instances still exist, otherwise `204`. **Since P6-S6**: gated like `POST /process-definitions` |
| `POST` | `/process-definitions/{id}/restore` | **Since P25-S2**: rollback — `id` can be ANY version of a family (not just the newest), creates a BRAND-NEW, now-current version from it with exactly its `bpmn_xml`/`bpmn_process_id` (append-only, no in-place edit/overwrite of any version). Calls the same (since P25-S1, [ADR 0096](../adr/0096-workflow-definition-version-race-advisory-lock.md)) race-safe `repository.create_process_definition` as the regular upload path — inherits its advisory-lock protection, no own version numbering logic. `201` + `ProcessDefinitionOut` (same shape as `POST /process-definitions`), `404` for unknown `id`. Gated like `POST /process-definitions` (`admin.object_config` + license gate) — deliberately NOT additionally routed through the optional BPMN import review gate ([ADR 0087](../adr/0087-bpmn-import-review-gate.md)), since its four-eyes check targets externally uploaded content unknown to the system so far, not an already regularly created version of the same family. No special case for restoring the already-newest version — like any other call, it simply creates another, content-identical version (no `409`/no-op), consistent with the append-only model. Publishes no event (the regular upload path doesn't either) |
| `POST` | `/process-definitions/{id}/instances` | Start instance (`created_by`, optional `business_key`, `initial_data`, since **P12-S2** optional `instance_id`) — immediately executes all ready automatic tasks (`do_engine_steps()`), status is `"completed"` if the process runs through without a Manual Task, otherwise `"running"`. **Since P6-S6**: `503` when the `X-DMS-Maintenance-Active` header is active (4.8). **Since Post-Roadmap Phase 19 Session 9** ([ADR 0074](../adr/0074-workflow-instance-task-rbac.md)) additionally `workflow.write`-gated (`401` without `X-DMS-Principal`, `403` without permission) — the "everyone" group grants it by default, preserving the previous open behavior. **Since P12-S2**: `instance_id` lets the caller determine their own reference instead of accepting a server-generated one (same pattern as `federation-hub-service`'s `handover_id`, ADR 0028) — important when even the first automatic step can fail, see "Connector service tasks" below. ~~**Since P66-S2**: a non-`None` `business_key` is now validated via `_resolve_business_key_scope()` against case-service/document-service, `422` if it resolves against neither.~~ — **reverted in P68-S1** ([ADR 0200](../adr/0200-p66s2-business-key-validation-regression-correction.md)): that validation broke case-service's own real case-creation flow unconditionally (the `Case` row doesn't exist yet at the moment this call is made) — `business_key` is genuinely unvalidated at creation time again, same as before P66-S2 |
| `POST` | `/instances/{id}/retry` | **Since P12-S2**: resumability for a failed automatic step (e.g. a `connector_call` whose `serviceUrl` was unreachable) — moves `ERROR` tasks back to `READY` and runs `do_engine_steps()` again, without restarting the instance. `404` for unknown instance, `409` if it is not `running`. **Since P62-S2** gated via `_require_workflow_permission` (`workflow.write`), the same check `start_instance`/`complete_task` already have (ADR 0074) — this endpoint's own docstring previously claimed no additional gate was needed, which was out of date. **Since Phase 60 Session 3** ([ADR 0185](../adr/0185-workflow-service-process-instance-optimistic-concurrency.md)): also `409` on a lost optimistic-concurrency race against another concurrent write to the same instance, see "Optimistic Concurrency" below |
| `GET` | `/instances/{id}` | Status/metadata — `404` |
| `GET` | `/instances?process_definition_id=&status=&business_key=` | Filtered list |
| `GET` | `/tasks` | **Since P14-S2**: ready Manual/Signature tasks across **all** `running` instances (basis for `reviewer-ui`'s task inbox, 8) — same field set as `GET /instances/{id}/tasks`, additionally `instance_id`/`process_definition_id`/`business_key` per entry. `federated`/`federated_return` tasks (7.4) are filtered out server-side, since they can never be completed directly by a human anyway. `limit`/`offset` since P62-S1 (previously fully unbounded, default `limit=100`) — applied to the flattened task list, NOT to the underlying `running`-instance scan (every running instance still needs to be scanned for correctness, a page of instances could silently omit ready tasks that legitimately exist beyond that page) |
| `GET` | `/instances` | Filterable by `process_definition_id`/`status`/`business_key`. `limit`/`offset` since P62-S1 (previously fully unbounded, default `limit=100`) — `None`/unbounded preserved internally for `repository.list_instances`'s two other callers (the SLA timer poll loop, `GET /tasks`'s own instance scan above), which both need every matching instance for correctness |
| `GET` | `/instances/{id}/tasks` | Currently ready Manual/User Tasks (`id`, `name`, `lane`, `data`, since **P6-S7** additionally `extensions` — Camunda `extensionElements` properties, empty for ordinary Manual Tasks, `{taskType: "signature", requiredLevel: ...}` for a Signature Task; since **Post-Roadmap Phase 31 Session 10** additionally `claimed_by`/`grant_kind`, enriched from `TaskClaim`, see "Task Claim & Dynamic Org-Hierarchy Access Grants" below) |
| `POST` | `/instances/{id}/tasks/{task_id}/claim` | **Since Post-Roadmap Phase 31 Session 10** (`principal_id`): claims a task for a principal — idempotent for the same principal, `409` if already claimed by someone else or if `task_id` isn't ready, `workflow.write`-gated like task completion |
| `DELETE` | `/instances/{id}/tasks/{task_id}/claim` | **Since Post-Roadmap Phase 31 Session 10**: releases a claim, revoking any org-hierarchy grant created for it — `404` if not claimed |
| `POST` | `/instances/{id}/tasks/{task_id}/reassign` | **Since Post-Roadmap Phase 35 Session 3** (`new_principal_id`) ([ADR 0145](../adr/0145-task-claim-reassignment-expiry-notice-and-unclaimed-team-work-attribution.md)): replaces the current claim with a fresh one for the new principal (deletes-and-recreates, does not carry over `grant_kind`/`granted_delegation_ids`), revoking any existing org-hierarchy grant for the old claim — `404` if not currently claimed. **Since P66-S2** ([ADR 0195](../adr/0195-workflow-service-business-key-validation-and-reassign-authorization.md)): ~~gated like `POST .../claim` (`workflow.write`, no additional "must be supervisor" check)~~ — now additionally requires the caller to be the current claimant themselves or their supervisor (direct or transitive chain, via `GET /supervisor-chain/{id}`), `403` otherwise |
| `POST` | `/instances/{id}/tasks/{task_id}/org-hierarchy-grant` | **Since Post-Roadmap Phase 31 Session 10** (`grant_kind: "supervisor"\|"supervisor_chain"\|"org_unit"`, `org_unit_of: "assignee"\|"creator"` required only for `org_unit`) — `404` if the task isn't claimed yet, `422` if `org_unit_of` is missing for `org_unit`. A second request on the same claim replaces the previous grant. See "Task Claim & Dynamic Org-Hierarchy Access Grants" below |
| `POST` | `/instances/{id}/tasks/{task_id}/complete` | Complete task (`completed_by`, optional `data`, since **P6-S7** optional `signature_id`, since **P14-S11** optional `on_behalf_of_principal_id`) — `404` for unknown instance, `409` if `task_id` is not (or no longer) ready (already completed, wrong ID). **Since P6-S6**: `503` when maintenance mode is active, same pattern as instance start. **Since Post-Roadmap Phase 19 Session 9** ([ADR 0074](../adr/0074-workflow-instance-task-rbac.md)): additionally `workflow.write`-gated (runs before the signature/federation/delegation check). **Since P6-S7**: if the task is a Signature Task per `extensions`, `signature_id` is mandatory and must reference a signature existing at the `signature-service` that matches the task's document and reaches a sufficient level — otherwise `400` (see "Signature Task" below). **Since P6-S9**: a `taskType=federated`/`federated_return` task rejects direct calls with `409` (completed exclusively automatically via the Federation Hub, see "Federation" below). **Since P14-S11**: if `on_behalf_of_principal_id` is set, the call requires a real `X-DMS-Principal` header (`401` otherwise) and an active delegation matching the process at the Permission Service (`403` otherwise), see "Delegation" below. **Since Post-Roadmap Phase 31 Session 10**: on success, also releases any existing claim for this task and revokes its org-hierarchy grant (best-effort). **Since Phase 60 Session 3** ([ADR 0185](../adr/0185-workflow-service-process-instance-optimistic-concurrency.md)): also `409` on a lost optimistic-concurrency race, see "Optimistic Concurrency" below |
| `GET` | `/federation/installations` | **Since P6-S9**: proxy on the address book of the configured Federation Hub (7.4) — empty list without a configured hub, ungated like other `GET`s |
| `POST` | `/federation/inbound` | **Since P6-S9**: public endpoint (no `X-DMS-Principal`), called by the Federation Hub — starts a new local instance from an incoming federated handover. Authenticated via `X-Federation-Hub-Signature` instead of a principal, `401` for invalid/missing signature, `422` for unknown process type mapping or an undecryptable payload |
| `POST` | `/federation/inbound-result` | **Since P6-S9**: public endpoint, called by the Federation Hub — programmatically completes the originally waiting `federated` task with the returned result |
| `POST` | `/dmn-definitions` | **Since P14-S4**: create DMN 1.3 decision table (multipart: `dmn_xml` file, `name`) — validates via SpiffWorkflow and extracts the internal `decision_id` (`<decision id="...">`). `422` for unparsable DMN file or more than one `<decision>` per file (SpiffWorkflow limitation, see "DMN 1.3 decision tables" below), `409` if the extracted `decision_id` is already used by the respectively newest version of ANOTHER family. Gated like `POST /process-definitions` (`admin.object_config`). Same versioning pattern as process definitions — `name` is the family key |
| `GET` | `/dmn-definitions?name=` | **Since P14-S4**: without `name` the newest version per DMN family, with `name` the complete version history |
| `GET` | `/dmn-definitions/{id}` | **Since P14-S4**: detail incl. `dmn_xml` — `404` |
| `DELETE` | `/dmn-definitions/{id}` | **Since P14-S4**: delete, `204`. **Since P64-S1** ([ADR 0193](../adr/0193-cross-service-reference-validation.md)): now DOES check "in use" — `409` if the version being deleted is the latest of its family and a saved process definition still references its `decision_id` — see "DMN 1.3 decision tables" below |
| `GET` | `/dmn-definitions/{id}/references` | **Since P71-S3**: which (latest-per-family) process definitions currently reference this DMN version's `decision_id` — the read-time counterpart to the delete-time "in use" check above, reusing the same `extract_decision_refs` lookup so the two never drift apart. `404` for unknown `id`. Basis for `process-designer`'s new cross-reference view, see `docs/services/process-designer.md` |
| `POST` | `/business-calendars` | **Since P14-S5**: create business calendar (`name`, `non_working_dates` as a list of ISO date strings, `is_default`). Gated like `POST /dmn-definitions`. NO versioning pattern (see "Business calendars" below) - `409` for an already-used `name`, `422` for invalid date format |
| `GET` | `/business-calendars` | **Since P14-S5**: all calendars |
| `GET` | `/business-calendars/{id}` | **Since P14-S5**: detail - `404` |
| `PUT` | `/business-calendars/{id}` | **Since P14-S5**: update-in-place (no `POST`/new version) - setting `is_default=true` automatically resets all other calendars (at most one default at a time) |
| `DELETE` | `/business-calendars/{id}` | **Since P14-S5**: delete, `204`. Deliberately NO "in use" check, see "Business calendars" below |
| `POST` | `/federation/rotate-key` | **Since P13-S4**: generates a new own RSA-2048 key pair, reports the new public key to the hub signed with the still-current private key (`POST /installations/{id}/rotate-key`, ADR 0039), on success adopts both keys into the own `FederationIdentity`. Gated behind the same `admin.object_config` capability as `PUT /federation/config`. `502` on a failed rotation at the hub (old key remains active unchanged), `503` without a configured hub/without an existing identity |
| `GET` | `/healthz` | Health check |

## Data Model

- `process_definition`: `id`, `name` (since P6-S8 the process family key, no longer globally unique, see "Versioning" below), `version` (integer, default 1, unique together with `name`), `bpmn_process_id` (the internal process ID from the BPMN XML itself, `<bpmn:process id="...">`), `bpmn_xml` (text, the complete uploaded file), `created_at`/`updated_at`.
- `process_instance`: `id` (UUID), `process_definition_id` (FK), `business_key` (string, nullable, opaque cross-service reference — a `case_id` for every circulation-folder process, a `document_id` for office-addin/libreoffice-addin's "start workflow from this document" feature — genuinely unvalidated at creation time; P66-S2 briefly validated it against case-service/document-service, reverted in P68-S1, [ADR 0200](../adr/0200-p66s2-business-key-validation-regression-correction.md), since it broke case-service's own case-creation flow: the `Case` row doesn't exist yet at the moment this field is set), `status` (`"running"`\|`"completed"`), `workflow_state` (text — the full execution state serialized by SpiffWorkflow, see "State persistence" below), `created_by`, `created_at`/`updated_at`/`completed_at` (nullable).
- `dmn_definition` (since P14-S4): `id`, `name` (family key, same versioning pattern as `process_definition`), `version`, `decision_id` (the internal `<decision id="...">` from the DMN XML — the actual key by which a `businessRuleTask`'s `camunda:decisionRef` references it, NOT `name`), `dmn_xml` (text), `created_at`/`updated_at`.
- `business_calendar` (since P14-S5): `id`, `name` (unique, NO versioning pattern — update-in-place via `PUT`), `non_working_dates` (JSON list of ISO date strings, only the ADDITIONAL, calendar-specific non-working days — weekends always count as non-working regardless, see "Business calendars" below), `is_default` (boolean, at most one row `true` at a time), `created_at`/`updated_at`.
- `task_claim` (Post-Roadmap Phase 31 Session 10): `id`, `instance_id` (FK), `task_id` (the same address `complete_task` uses, NOT a normalized task row — see "Task Claim & Dynamic Org-Hierarchy Access Grants" below), `principal_id`, `claimed_at`, `grant_kind`/`granted_delegation_ids` (nullable — populated only once an org-hierarchy grant has been requested for this claim), since **Post-Roadmap Phase 35 Session 3** additionally `expiry_notified_at` (nullable — the "sent once per deadline" dedup marker for the claim-abandonment notice, see below).

## Versioning (since P6-S8, ADR 0027)

`name` is the process family key: `POST /process-definitions` under an already existing name automatically creates the next `version` (`max(version per name) + 1`), instead of being rejected with `409` — two definitions with the same name are the normal case. `GET /process-definitions` returns by default only the newest version per family (`DISTINCT ON`), `GET /process-definitions?name=X` the complete history. Process instances remain bound, unchanged, to a specific `id` (i.e. a specific version) — a new version never affects already-running or already-completed instances retroactively; `POST .../{id}/instances`/`DELETE /process-definitions/{id}` did not need to change for this. Basis for the "save" flow of the new Process Designer (`apps/process-designer`, P6-S8): leaving the name unchanged creates a new version, a changed name creates a new family.

**Since P25-S2**: `POST /process-definitions/{id}/restore` is a second creation entry point alongside the regular upload (`POST /process-definitions`) — instead of newly uploaded content, it reuses the `bpmn_xml`/`bpmn_process_id` of an already existing (even no-longer-current) version of the same family to create the next version from it. Both entry points run through the same `repository.create_process_definition` and therefore through the same version numbering/advisory-lock logic, see the API table above.

**Since P25-S1 ([ADR 0096](../adr/0096-workflow-definition-version-race-advisory-lock.md))**: assignment of `next_version` (for both process and DMN definitions, see below) is protected against real concurrency — `create_process_definition`/`create_dmn_definition` take a transaction-bound Postgres advisory lock on `name` before reading `max(version)` (`pg_advisory_xact_lock`, own namespace per definition type), instead of reading unlocked as before. Multiple genuinely simultaneous save attempts under the same `name` (even for a brand-new family without a prior row) are thereby guaranteed distinct, gapless consecutive version numbers instead of an unhandled `IntegrityError`/`500` at the `(name, version)` unique constraint. Details/rationale (in particular why no counter-table pattern like `object-type-service`/`case-service`) see ADR 0096.

## Optimistic Concurrency for `ProcessInstance` (Phase 60 Session 3, [ADR 0185](../adr/0185-workflow-service-process-instance-optimistic-concurrency.md))

Unlike the "Versioning" section above (which protects `ProcessDefinition`/`DmnDefinition` FAMILY version
assignment via a Postgres advisory lock), `ProcessInstance.workflow_state` had NO protection at all against
two concurrent requests racing the same running instance — `complete_task`, `retry_instance`, and the SLA
poll loop's `advance_timers` all read-modify-wrote it with a plain `session.get()` → SpiffWorkflow engine
steps → blind `session.flush()`, so whichever of two racing completions committed last silently overwrote
the other's. New `workflow_version` column (`__mapper_args__`, SQLAlchemy's built-in
`version_id_col` mechanism — deliberately named distinctly from `ProcessDefinition.version` above, an
unrelated field) makes `complete_task`/`retry_instance` `409` instead, via a new
`repository.ConcurrentModificationError`. **Optimistic concurrency chosen over a row lock deliberately**:
`taskType=connector_call` service tasks make a synchronous, potentially slow outbound HTTP call INSIDE the
same critical section (`main._handle_connector_task`) — a real row lock (`with_for_update=True`) would
hold a Postgres lock for that call's full duration (up to migration-service's own 300s
`peer_call_timeout_seconds` for calls routed there), a real risk of blocking the SLA poll loop and other
concurrent requests for minutes. `advance_timers` (the SLA poll loop's own batched write, all running
instances in one flush) deliberately does NOT translate a lost race into anything special — it propagates
to `main._sla_poll_loop`'s existing "a single broken blob fails the whole tick, retried next tick" error
tolerance (that function's own pre-existing docstring), rather than restructuring into per-instance
transactions for a narrow edge case.

## SpiffWorkflow integration (`spiff_adapter.py`)

The entire SpiffWorkflow API surface is isolated in a single module (`src/workflow_service/spiff_adapter.py`) — `repository.py` does not know SpiffWorkflow classes directly, only the service's own wrapper functions. Reason: SpiffWorkflow's API is not formally documented as stable; a future version bump then only needs to be followed up in one place. Verified against the actually installed version (**3.1.2**) via `help()`/`inspect`, not just taken from the documentation — among other things it was empirically established that `BpmnWorkflow.set_data()` is **not** sufficient to make process variables visible at start (data is passed to a task's children upon its completion, not read retroactively from the workflow-wide `data` dict) — `initial_data` is therefore set directly on the start task that is ready at the beginning.

- **Manual/User Tasks** (`<bpmn:manualTask>`/`<bpmn:userTask>`, both have `task_spec.manual == True`): remain ready after `do_engine_steps()` until `POST .../complete` is called. `task_spec.lane` (lane/role name from the BPMN model, `None` if the model defines no lanes) is delivered with every task; since **P93-S1** a lane can be bound and then enforced, see "Lanes as an Authorization Boundary".
- **Automatic Tasks (Script Tasks)**: run automatically via SpiffWorkflow's built-in standard Python scripting environment as soon as they are ready — no own connector/delegate registration in this foundation.
- **Timer/Boundary Events (P6-S2, SLA time monitoring, 7.1)**: `spiff_adapter.check_timers()` wraps `wf.refresh_waiting_tasks()`+`do_engine_steps()` and reports fired boundary timers (detected via `isinstance(task_spec, BoundaryEvent)`) back. Both BPMN semantics tested for real against the installed version: non-interrupting (`cancelActivity="false"`) lets the original task keep running, interrupting (`cancelActivity="true"`, BPMN default) cancels it — both entirely SpiffWorkflow's own semantics, see module docstring.

**Since P6-S7**: parser switched to `SpiffWorkflow.camunda.parser.CamundaParser` (still identical `add_bpmn_str`/`get_process_ids`/`get_spec` surface, `manualTask` still maps to `ManualTask`), since only this parser reads `bpmn:extensionElements/camunda:properties` into `task_spec.extensions` (basis of the Signature Task, see below). Had to be accompanied by a matching serializer config: `CamundaParser` additionally maps `<bpmn:userTask>` to Camunda's own `UserTask` spec class instead of the BPMN default class — `_SERIALIZER` has since used `SpiffWorkflow.camunda.serializer.config.CAMUNDA_CONFIG` instead of `BpmnWorkflowSerializer.configure()`, otherwise JSON serialization of already-existing `userTask` fixtures (e.g. the P6-S2 boundary timer test) fails. All 52 previous tests remain green unchanged after this switch (see [ADR 0025](../adr/0025-signature-service-internal-ca-and-connector-plugin.md)).

## DMN 1.3 decision tables / Business Rule Task (7.1, since P14-S4)

`CamundaParser` (base class since P6-S7) is itself already a subclass of `SpiffWorkflow.dmn.parser.BpmnDmnParser` (empirically verified via `CamundaParser.__mro__`) — `businessRuleTask` is already mapped there via `OVERRIDE_PARSER_CLASSES` to `BusinessRuleTaskParser`/`BusinessRuleTask`, no own override needed (unlike for the connector service task, see above). `parser.add_dmn_str(xml)` loads a DMN file into the same parser, keyed by its own `<decision id="...">` — `BusinessRuleTaskParser.create_task()` reads `camunda:decisionRef` from the `<bpmn:businessRuleTask>` element and resolves it exactly against this key. Both `add_dmn_str`/`add_bpmn_str` must be called BEFORE `parser.get_spec()` — the order between the two doesn't matter, so `_new_parser()` loads all given DMN definitions before the BPMN file itself. `DMNEngine` (evaluation at runtime) is called transparently by SpiffWorkflow itself from `BusinessRuleTaskMixin._run_hook()`, exactly as for any other automatic task (`do_engine_steps()`) — this module never instantiates it directly, the evaluation is SpiffWorkflow's own simplified Python expression semantics (not a full OMG FEEL implementation), inputs/outputs read/write the same generic `task.data` dict as any other task type.

**"Exactly one `<decision>` per DMN file" limit**: SpiffWorkflow itself supports only exactly one decision per file (`ValidationException("Multiple decision tables are not current supported.")`), but this check only happens LAZILY inside `DMNParser.parse()`, triggered by `BpmnDmnParser.get_decision()` when resolving a referencing `businessRuleTask` — a pure DMN upload without an accompanying BPMN reference would never see the error. `spiff_adapter.parse_dmn()` therefore explicitly calls `dmn_parser.parse()` itself, to enforce the check already at upload time (empirically verified: `len(parser.dmn_parsers)` alone CANNOT check this limit, since `add_dmn_xml()` always creates exactly one entry per file, keyed by the ID of the FIRST decision in the document). A bug in the installed SpiffWorkflow version: the `ValidationException` for the multiple-decision case internally passes a `list` instead of an lxml element and thereby itself throws an `AttributeError` instead of surfacing cleanly — `parse_dmn()` catches both cases via `except Exception`.

**"Always load all newest DMN definitions" simplification**: `repository.list_latest_dmn_xml()` loads the respectively newest version of EVERY DMN family into the parser before EVERY BPMN parse (`create_process_definition`/`start_instance`) — not just the ones actually referenced by the specific BPMN file. A deliberate, documented simplification for this reference implementation (no static scanning of the BPMN XML for `camunda:decisionRef` attributes before parsing): unreferenced decisions are harmless, only costing a bit of extra parse time. Consequence: a DMN family must already exist BEFORE a BPMN file referencing it is uploaded/re-parsed (`start_instance` re-parses on every instance start) — otherwise `422` (`InvalidBpmnError`, SpiffWorkflow's own `ValidationException` when resolving the unknown `decisionRef`).

**`DELETE /dmn-definitions/{id}` now DOES check "in use" (P64-S1, [ADR 0193](../adr/0193-cross-service-reference-validation.md))**: `spiff_adapter.extract_decision_refs()` (namespace-aware `camunda:decisionRef` extraction via the standard library's `ElementTree`) scans every LATEST-per-family `ProcessDefinition.bpmn_xml` for the DMN's `decision_id` — the delete is blocked (`DmnDefinitionInUseError`, `409`) only when the version being deleted is itself the latest of its family AND that `decision_id` is referenced. An already-superseded version is never loaded by `list_latest_dmn_xml()` (see below), so it cannot be what a `businessRuleTask` actually resolves against, and stays deletable regardless of any reference. Already-running instances remain unaffected either way (their `workflow_state` already fully contains the decision loaded at start time, see "State persistence" below) — this only prevents a FUTURE `start_instance` from failing.

**Frontend (`apps/process-designer`, P14-S4)**: the already-registered `CamundaPlatformPropertiesProviderModule` (in use since P6-S7/P6-S9 for Signature/Federation tasks) already renders an "Implementation" group with `Type: DMN`/`Decision reference`/`Binding`/`Tenant ID`/`Result variable` for a selected Business Rule Task fully, without this project having to write its own properties panel provider for it (empirically confirmed via a real Playwright browser test, not just taken from the `bpmn-js-properties-panel` docs). The decision tables themselves are edited via a new standalone list + an own `dmn-js` editor (see `docs/services/process-designer.md`, [ADR 0021](../adr/0021-bpmn-io-license-watermark.md) addendum).

## Business calendars (7.1, since P14-S5, [ADR 0042](../adr/0042-business-calendar-script-engine-injection.md))

Freely named, CRUD-maintained calendars of additional non-working days (holidays) - weekends (Sat/Sun) ALWAYS count as non-working regardless. Effective via a new function callable in any BPMN timer duration expression: `business_days(n, calendar_name=None)` returns an ISO 8601 duration (`"P<x>D"`) that converts `n` business days from "now" into the corresponding number of calendar days - a BPMN file writes e.g. `<bpmn:timeDuration>business_days(3, "de-national")</bpmn:timeDuration>` instead of a static `"P3D"` literal.

**Technical basis**: SpiffWorkflow's `DurationTimerEventDefinition.has_fired()` evaluates the duration expression exactly once - on the very first call, as soon as the associated timer task becomes `WAITING` - via a `script_engine` configurable per workflow. `spiff_adapter.py` constructs its own `PythonScriptEngine` instance for this with `TaskDataEnvironment(environment_globals={"business_days": ...})` and assigns it both on `new_workflow()` and again after every `deserialize()` (`wf.script_engine` is not part of the serialized state). This evaluation point is already exactly the right one ("now, when this specific task actually becomes ready") - no precomputation at instance start needed, see ADR 0042 for the full rationale.

**Assignment (Concept 7.1: "assignable to a process/an installation")**: an explicitly named calendar (`business_days(3, "de-national")`) is the process assignment (lives directly in the BPMN model). Without a `calendar_name` argument, the installation default calendar (`is_default=true`) is used instead, if one is maintained, otherwise just the weekend rule.

**No versioning pattern** (unlike `ProcessDefinition`/`DmnDefinition`, ADR 0027) - a calendar is a continuously maintained reference-data row (e.g. adding new holidays yearly), `name` remains permanently unique, editing runs via `PUT`.

**In-memory cache instead of DB access from within the evaluation**: SpiffWorkflow's engine is consistently synchronous, an `async` DB read would not be callable from within `has_fired()` - `spiff_adapter.py` therefore holds a module-wide cache (`register_business_calendars()`), which `repository.py` refreshes after every write access and `main.py`'s lifespan loads once at service startup.

## State persistence (ADR 0019)

Every process instance stores exclusively the complete JSON blob produced by `BpmnWorkflowSerializer.serialize_json()` — **no** separate, normalized task table. Rationale/consequences: see [ADR 0019](../adr/0019-workflow-full-state-serialization.md).

### Ready-task index (P95-S1b, [ADR 0019 addendum](../adr/0019-workflow-full-state-serialization.md#addendum-p95-s1b-the-projection-this-adr-anticipated))

The blob stays the truth. A derived index makes cross-instance reads cheap:
- **`workflow.ready_task`:** one row per ready user task (task id, position, name, lane, `taskType`,
  extensions, data, `ready_since`, `instance_created_at`).
- **`process_instance.waits_on_timer`:** whether a timer waits in the engine state.
- **Written only by `repository._save_state`:**
  - every state change goes through it: start, complete, skip, send back, migrate, retry, timer tick;
  - it flushes the instance first (the ADR 0185 version check), then brings the instance's rows in line;
  - a task that stays ready keeps its row and its `ready_since`.
- **Read by:**
  - **`GET /tasks`:** one query per page; claims are joined, federated task types are filtered in SQL,
    `limit`/`offset` apply in SQL (`limit` capped at 1,000), and circulation routes are fetched once per
    page.
  - **`GET /tasks?eligible=me`:** entirely in SQL since P95-S1f. The index carries who is responsible
    for an unclaimed task (`responsible_type`/`responsible`):
    - a circulation task's current route step (`principal`/`group`), otherwise its lane's binding
      (`principal`/`group`/`role`), otherwise anyone;
    - the query matches the caller, their group names and roles, and a claim decides over
      responsibility;
    - the columns are kept by `_sync_ready_tasks` and, after a route edit (a recall moves the current
      step), by `refresh_responsible`;
    - lane bindings belong to a definition version and never change, so they need no sync;
    - at startup, `refresh_all_responsible` fills rows from before the columns existed.

    Until P95-S1f lanes and routes were checked in Python over chunks of the index, so a call read
    every task assigned to someone else (3 s p50 with about 6,000 foreign tasks in P95-S1e).
  - **The claim-expiry loop:** reads task names from the index.
  - **The SLA poll loop:** deserializes only instances whose `waits_on_timer` is not false.
- **Backfill:** at startup, instances with `waits_on_timer IS NULL` (saved before the index) are indexed
  once, in `FOR UPDATE SKIP LOCKED` batches. A plain UPDATE leaves `workflow_version` alone. An unreadable
  blob is marked as waiting on a timer, so the SLA loop keeps reporting it.
- **Order of `GET /tasks`:** newest instance first, then the engine's order (unchanged), served by the
  index `ix_ready_task_page`.

## SLA poll loop (P6-S2, ADR 0020)

An asyncio background task (`_sla_poll_loop` in `main.py`, started in `lifespan`) checks every `sla_poll_interval_seconds` (default 30s, `DMS_SLA_POLL_INTERVAL_SECONDS`) every instance with `status="running"` that waits on a timer (since P95-S1b: `waits_on_timer` not false; before, every running instance): deserialize, `spiff_adapter.check_timers()`, re-persist the blob, publish fired boundary events as `workflow.task.escalated`. No push mechanism; see [ADR 0020](../adr/0020-sla-timer-polling.md) for the rationale. **Since P101-S1 ([ADR 0273](../adr/0273-workflow-service-replicas.md))**, each tick runs in one replica at a time (`pg_try_advisory_xact_lock(4, 1)` in the tick's transaction; the others skip; a stopped replica's work is taken over by the next tick of another). Every replica reloads the business-calendar cache at the start of each tick. The claim-abandonment loop works the same way (key 2), and the startup seeding (circulation template, task responsibilities) waits for key 3. Helm runs two replicas with a PDB. Tests: `test_replicas.py` (5). **Since P6-S6**: before every tick, additionally checks directly via the new `permission_client.py` (`is_maintenance_active()`, `GET /maintenance-mode` at the Permission Service) whether system-wide maintenance mode (4.8) is active, and then skips the tick entirely — no incoming request to which the gateway could attach an `X-DMS-Maintenance-Active` header, hence the only place in this service with its own polling connection to the Permission Service instead of header evaluation.

## Authorization & maintenance mode (4.6/4.8, since P6-S6)

Deliberately limited retrofit (user decision: "gate admin actions, leave everyday usage open", see [ADR 0024](../adr/0024-not-shutdown-gateway-enforced.md)):

- **Creating/deleting process definitions** (BPMN/script task upload) require the capability `admin.object_config` — a real call against the Permission Service via a new, thin `permission_client.py` (same pattern as `auth-service`'s role client from P6-S5), `403` without the capability or without the `X-DMS-Principal` header. `auth-service` creates a second technical account `config-admin`/`config-admin` for this (domain "workflow configuration"). Since script code only enters the system via this now-gated upload (no separate execution route), this effectively also secures script task execution, without needing an own check for it.
- **Instance start/task completion** respect system-wide maintenance mode (4.8): `503` as long as the gateway-injected `X-DMS-Maintenance-Active` header is `"true"`. Since **Post-Roadmap Phase 19 Session 9** ([ADR 0074](../adr/0074-workflow-instance-task-rbac.md)) both additionally check `workflow.write` via `permission-service` (replaces the earlier, deliberately hardcoded-open P6-S6 decision "normal business use shouldn't need a domain admin role" with an admin-editable "everyone" permission with the same de facto behavior).
- **`created_by`/`completed_by` remain purely unchecked strings** — the gating decision only affects *whether* an action may be performed, not whether the given name is correct (unchanged since P6-S1).
- **Since P6-S9**: `POST /federation/inbound`/`.../inbound-result` are public routes (`gateway-service`'s `public_routes`, no `X-DMS-Principal` — the Federation Hub is not a logged-in user), but still respect maintenance mode (a calling hub would itself have to interpret 503 behavior as a delivery failure) — deliberately *not* included in `maintenance_mode_allowed_routes`, since a federated step is functionally everyday processing, not an admin action (no special case as with ADR 0025). Authentication instead runs via `X-Federation-Hub-Signature` (ADR 0028).

## BPMN import review gate (Post-Roadmap Phase 21 Session 4, ADR 0087)

`POST /process-definitions` additionally asks `permission-service` before actual creation whether the action type `workflow.process_definition.import` currently requires approval (`GET /approval-config/{action_type}`, new, plain `approval_client.py`, identical pattern to `config_service`'s/`document_service`'s classes of the same name). By default (no approval requirement configured) behavior is **byte-identical** to before — `201` + `ProcessDefinitionOut`. If the approval requirement is enabled, instead an approval request is created at `permission-service` (BPMN text, name and optional `process_id` as `payload`), `202` with `{status: "pending_approval", approval_request_id}` is returned — **no** creation, no BPMN validation at this point. A new, plain consumer (`consumer.py`, `ensure_stream=False`, own durable name `workflow-service-approval`) reacts to the already-existing `permission.approval.approved` event, filters on this action type and applies the deferred import via the same `repository.create_process_definition` function also used by the immediate path (including the BPMN validation already present there — invalid BPMN fails while consuming, logged instead of reported, since there is no longer an HTTP caller). `apps/process-designer` recognizes the `202` case (`isPendingApproval()`) and shows a notice instead of navigating to the (not yet existing) definition. Full rationale, in particular why the success case is deliberately NOT wrapped in a uniform status envelope as with `config-service`: [ADR 0087](../adr/0087-bpmn-import-review-gate.md).

## Delegation during absence (4.4a, since P14-S11)

`POST .../tasks/{id}/complete` requires the base permission `workflow.write` for EVERY completion since Post-Roadmap Phase 19 Session 9 (ADR 0074, `completed_by` still remains an unchecked free-text field, see above) — only if the request additionally passes `on_behalf_of_principal_id` does a further, more specific check apply: `_require_delegation_if_on_behalf_of()` requires a real `X-DMS-Principal` header (`401` otherwise, NOT `completed_by` — otherwise any caller could claim an arbitrary delegation) and calls `permission_client.py`'s `check_delegation()` against `GET /delegations/check` at the Permission Service (`403` without a matching active delegation). A delegation's process scope (`scope_process_definition_ids`) is checked against `ProcessInstance.process_definition_id`. **Since Post-Roadmap Phase 32 Session 2** ([ADR 0131](../adr/0131-delegation-scope-resolution-case-then-document.md)): `_resolve_business_key_scope()` additionally resolves `ProcessInstance.business_key` — first via `case-service`'s `GET /cases/{business_key}` (the real, exercised path, every circulation-folder process sets `business_key=case_id`), falling back to `document-service`'s `GET /documents/{business_key}` (the real, exercised path since office-addin/libreoffice-addin's "start workflow from this document" feature shipped — an earlier version of this text claimed no real process sets a document business key, false, corrected P66-S2) — so `scope_object_type_ids`/`scope_folder_resource_ids` are also checked, not just `scope_process_definition_ids`. **Since Post-Roadmap Phase 39 Session 4** ([ADR 0154](../adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md)): `_resolve_business_key_scope()` now returns a THIRD value, `case_resource_id` — when `business_key` resolves to a real case, its own `id` IS its `resource_id` (ADR 0144), no extra case-service field needed — also passed to `check_delegation()`/checked as `scope_case_resource_ids`. **Since Post-Roadmap Phase 38 Session 4** ([ADR 0149](../adr/0149-teamspace-permission-anchoring-broad-rbac-retrofit.md)): `document_client.py`'s `get_document()` (used both here and for Signature Task validation below) sends a fixed `X-DMS-Principal: workflow-service` header — `GET /documents/{id}` previously had no permission check at all. On success, the published `workflow.task.completed`/`workflow.instance.completed` events additionally carry the new `on_behalf_of` field (= the represented person) alongside the existing `actor` (= `completed_by`). Full architectural rationale: [ADR 0048](../adr/0048-delegation-lives-in-permission-service-no-task-assignee-retrofit.md).

## Task Claim & Dynamic Org-Hierarchy Access Grants (14.2, Post-Roadmap Phase 31 Session 10, [ADR 0121](../adr/0121-dynamic-org-hierarchy-access-grants-task-claim-and-delegation-reuse.md))

Distinct from and additional to the delegation mechanism above (ADR 0048: a person explicitly naming ONE
deputy for themselves) — this feature auto-resolves SEVERAL deputies from `permission-service`'s
org-hierarchy data (`SupervisorAssignment`/`Group`, Post-Roadmap Phase 31 Session 9) and grants them
`Delegation`-based access for the duration of a specific claimed task, not a standing arrangement.

- **`TaskClaim` is deliberately minimal** — this service had no task-assignee concept at all before this
  session (ADR 0019: a "task" is transient, derived from the opaque `workflow_state` blob on every
  request). A claim records who is currently working a task, keyed by the same `(instance_id, task_id)`
  pair `complete_task` already uses to address one — no reassignment, no queueing, no notifications. It
  exists exactly far enough to give the grant below a real assignee to resolve a supervisor/org unit FROM,
  not as a general task-assignment feature.
- **`POST .../claim`** (`principal_id`, explicit body field, not always `X-DMS-Principal` — a claim can be
  made on someone else's behalf, e.g. by an admin distributing work, same posture as `TaskCompleteRequest.
  completed_by`) is idempotent for a repeat claim by the same principal, `409` if already claimed by
  someone else. **`DELETE .../claim`** releases it and revokes any org-hierarchy grant created for it.
- **`POST .../org-hierarchy-grant`** (`grant_kind: "supervisor"|"supervisor_chain"|"org_unit"`,
  `org_unit_of: "assignee"|"creator"` required only for `org_unit`) requires an existing claim (`404`
  otherwise) — there is no assignee to resolve a supervisor/org unit from without one. Calls
  `permission_client.create_org_hierarchy_grant()` (new `POST /org-hierarchy-grants` at permission-service,
  see `docs/services/permission-service.md` "Org-Hierarchy Foundation Put to Use") with the resolved target
  principal (the claim's principal for `supervisor`/`supervisor_chain`, either the claim's principal or
  `ProcessInstance.created_by` for `org_unit`) and `scope_process_definition_ids=[process_definition_id]` —
  the same scope dimension the existing delegation check already evaluates. **Since Post-Roadmap Phase 39
  Session 4** ([ADR 0154](../adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md)):
  also resolves `ProcessInstance.business_key` via the same `_resolve_business_key_scope()` the on-behalf-of
  completion check uses, and passes the resolved `case_resource_id` through as `case_resource_id` - narrowing
  the grant to the SPECIFIC case (both dimensions must match) instead of the whole process-definition family,
  whenever the instance's `business_key` resolves to a real case. The resulting `Delegation` IDs
  are stored on the claim (`granted_delegation_ids`) so they can be revoked again later. A second grant
  request on the same claim first revokes the previous one — "a" grant per claim, not an accumulating set.
- **Revocation is tied to the claim's actual lifetime, not only the grant's backstop `ends_at`**
  (`Settings.org_hierarchy_grant_max_duration_hours`, default 72h): both `DELETE .../claim` and a
  successful `POST .../complete` call `_revoke_claim_grants()` (`DELETE /org-hierarchy-grants/{id}` at
  permission-service, best-effort — a failure is logged, never propagated to fail the primary action). "For
  the task's duration" ends when the claim ends, the backstop only guards an abandoned claim that's never
  released or completed.
- **`GET /tasks`/`GET /instances/{id}/tasks` enrich each task with `claimed_by`/`grant_kind`** from
  `TaskClaim` (a per-instance lookup, one query, not one per task) — `null`/`null` for an unclaimed task.
- **`reviewer-ui` integration**: `TaskList.tsx` gained claim/release buttons and, once claimed by the
  logged-in person, an inline grant form inside the existing expandable task-detail row (see
  `docs/services/reviewer-ui.md`). `InstanceDetail.tsx` stays a read-only "claimed by" column — claim/grant
  actions deliberately stay a `TaskList.tsx` concern, consistent with that view already omitting the
  "on behalf of" delegation selector (ADR 0110).

### Reassignment, expiry notification, and unclaimed team-work visibility (Post-Roadmap Phase 35 Session 3, [ADR 0145](../adr/0145-task-claim-reassignment-expiry-notice-and-unclaimed-team-work-attribution.md))

Closes the three gaps the section above's own `TaskClaim` description named as deliberately out of scope
("no reassignment, no queueing, no notifications"):

- **`POST .../tasks/{task_id}/reassign`** (`new_principal_id`) — `repository.reassign_task_claim()` deletes
  the current claim row and inserts a fresh one for the new principal, rather than updating `principal_id`
  in place, so any `grant_kind`/`granted_delegation_ids` do NOT carry over (the old claim's grant, if any,
  is revoked via the existing `_revoke_claim_grants()` first). `404` if the task isn't currently claimed.
  ~~Gated identically to `POST .../claim` (`workflow.write`) — no new "must be the supervisor" restriction,
  see ADR 0145's Rationale.~~ — **closed in P66-S2** ([ADR 0195](../adr/0195-workflow-service-business-key-validation-and-reassign-authorization.md)): now additionally requires the
  caller to be the current claimant or a supervisor (direct/transitive) of the current claimant.
  **Since Post-Roadmap Phase 74 Session 2** ([ADR 0190](../adr/0190-permission-service-general-superuser-bypass.md)):
  an activated break-glass superuser bypasses both this check and ADR 0211's completion check below, via
  a new `auth_client.py`/`_is_active_superuser()` (same shape as `permission-service`/`query-service`/
  `plugin-orchestration-service`'s own helper) — this service previously had none at all.
- **`_task_claim_expiry_poll_loop`** (new poll loop, same `while True`/skip-during-maintenance/
  `finally: sleep` idiom as `_sla_poll_loop`, wired up and torn down identically in `lifespan`) finds claims
  older than `Settings.claim_abandonment_threshold_hours` (default 72h) that haven't already been notified
  (`TaskClaim.expiry_notified_at IS NULL`) via `repository.list_claims_due_for_expiry_notice()`, stamps
  `expiry_notified_at`, and publishes `workflow.task_claim.abandoned` (`task_id`, `task_name`,
  `principal_id`, `business_key`, subject = `instance_id`) — consumed by `notification-service` for a
  single in-app nudge to the claim holder, see `docs/services/notification-service.md`. Polled on
  `Settings.task_claim_expiry_poll_interval_seconds` (default 1800s). Deliberately a SEPARATE setting from
  `org_hierarchy_grant_max_duration_hours` despite sharing the same 72h default — one is a hard access
  backstop, the other a soft reminder independent of whether a grant was ever requested at all (see ADR
  0145).
- **`GET /tasks`/`GET /instances/{id}/tasks` now also return `created_by`** (the owning `ProcessInstance`'s
  creator) on every entry — the only attribution signal an UNCLAIMED task has, now put to use by
  `TeamTaskList.tsx` (below) to surface unclaimed team-created work, previously invisible to a supervisor.
- **`reviewer-ui`'s `TeamTaskList.tsx`** (Post-Roadmap Phase 31 Session 11, [ADR 0122](../adr/0122-supervisor-team-task-oversight-view-read-only-composition.md)) now also lists a task that is
  unclaimed but whose instance's `created_by` is a direct report, and gained inline assign/reassign forms
  (same UI idiom as `TaskList.tsx`'s existing claim/grant forms) — still deliberately NOT a completion
  action, narrowing (not reversing) ADR 0122's original "purely read-only" framing. See
  `docs/services/reviewer-ui.md`.

### Per-claimant completion authorization (Post-Roadmap Phase 73 Session 1, [ADR 0211](../adr/0211-workflow-service-per-claimant-task-completion-authorization.md))

`POST .../complete` previously checked only the coarse `workflow.write` permission (granted to "everyone"
by default) — any caller could complete any ready task, claimed by someone else or not. Now, only when
the task has an existing `TaskClaim` (an unclaimed task stays fully permissive, exactly as before —
claiming remains optional/informational, not a completion prerequisite), the effective principal
(`on_behalf_of_principal_id` if set, else `x_dms_principal`) must be either the claim's own `principal_id`
or a supervisor of it (`is_supervisor_of`, the same precedent `reassign_task` established at P66-S2/ADR
0195), else `403`. Composes with, not replaces, the existing on-behalf-of delegation check above — the
represented principal, not the deputy caller, is what's checked against the claim.

## License demo mode/lock behavior (Concept 9.3, since P9-S2)

`workflow-service` is the only currently real, separately licensable "application component" from Concept 9.1 (CMIS Connector/Migration Service only exist from Phase 12 onward). A new, thin `license_client.py` (`LicenseStatusClient`, modeled on `permission_client.py`) queries its own license status at `registry-service` (`GET /license-status/workflow-service`, TTL cache 15s, fail-open `"licensed"`) — **not** directly at `license-service`, the registry remains the sole intermediary (3.2b).

A new `_license_gate(action)` dependency (`Depends(...)` instead of manually in the function body as with maintenance mode, since an async cross-service call is needed here instead of a simple header read):

- `"unlicensed"` blocks entirely, including read access (`403`).
- `"demo"` allows read access only (verbatim concept example) — write endpoints (`POST`/`DELETE /process-definitions*`, `POST .../instances`, `POST .../tasks/{id}/complete`) respond with `403`.
- `"licensed"` lets everything through.

`/federation/*` endpoints deliberately remain ungated — federation is a standalone topic anchored in Phase 13, no pre-decision made here.

## Signature Task (3.10, since P6-S7)

A `<bpmn:manualTask>` with `bpmn:extensionElements/camunda:properties` `taskType=signature`/`requiredLevel=ses|aes|qes` is recognized as a Signature Task — technically it remains an ordinary Manual Task (`.manual is True`, `ready_manual_tasks`/`find_ready_task` unchanged), but functionally its completion requires a real signature:

- The `document_id` to be signed runs through the existing generic `data` process variable (no new schema field — workflow-service knows no document concept), e.g. set via `initial_data` at instance start.
- `POST .../tasks/{id}/complete` requires `signature_id` in the body in this case. A new, thin `signature_client.py` (pattern like `permission_client.py` from P6-S6) queries `signature-service` (`GET /signatures/{id}`): the signature must exist, match the task data's `document_id` value and reach at least `requiredLevel` (rank order `ses < aes < qes`) — otherwise `400`.
- No new BPMN element, no modeler tooling change needed — matching the concept wording "technically a special form of the Manual Task". Example fixture: `tests/fixtures/signature_task.bpmn`.
- ~~No process designer palette entry in this session — a Signature Task's extension attributes must be set by hand in the uploaded BPMN XML.~~ — **closed at P6-S8**, see "Signature Tasks with modeler support since P6-S8" below. Duplicate bullet, left un-struck when that session shipped.

## Federation (7.4, since P6-S9)

Two further Manual Task special forms for cross-installation process steps, mediated via a [Federation Hub](federation-hub-service.md) — technically both remain ordinary `bpmn:manualTask` elements with `camunda:properties`, no new BPMN element, same basic pattern as the Signature Task:

- **`taskType=federated`** (sender side): additionally `targetInstallationId`/`targetProcessType`. As soon as ready, the task is dispatched **automatically** (`main.py._dispatch_pending_federation_tasks`, called after instance start/task completion/SLA poll tick) — never completed by a human, a direct `.../complete` call returns `409`. The current task process data is encrypted end-to-end with the target installation's public key (`federation_crypto.py`) and handed to the hub via `federation_client.py` (`POST /handovers`). The task stays "ready" (functionally: waiting) until `POST /federation/inbound-result` reports a result back and completes it programmatically.
- **`taskType=federated_return`** (receiver side): is also dispatched automatically as soon as ready — encrypts the current task data for the originating installation (from the linked `federation_task` record, see below) and sends it back via the hub (`POST /handovers/{id}/result`), then completes itself.
- **Self-registration** (`main.py._ensure_federation_identity`): opt-in via `Settings.federation_hub_base_url`. On the very first start with a configured hub, an own RSA-2048 key pair is generated (`federation_crypto.generate_keypair`), the hub's public key is fetched once (trust-on-first-use), and the installation is registered at the hub (`FederationIdentity` singleton, `id=1`, same pattern as `signature-service`'s `InternalCa`) — on every further start, an idempotent re-registration (updates `callback_base_url`/`version` if settings have changed; an unreachable hub does not block the service's own startup). `callback_base_url` deliberately points to the **own gateway** (`{installation_gateway_base_url}/api/workflow-service`), not to the internal container address — only this way does an incoming delivery respect the same maintenance-mode logic as any other request (see below). The `display_name` reported to the hub has, since P13-S1, come from the shared `settings.installation_display_name` (`dms_common.BaseServiceSettings`, 3a) instead of a service-own setting known only here — the randomly generated hub `installation_id` itself deliberately remains independent from the installation-wide fleet/license `installation_id` (see `docs/services/registry-service.md`). **Since P13-S4**: every registration/re-registration is additionally signed with the own private key (`federation_client._signed_headers`, `X-Installation-Signature`) — no more hub-issued `api_key`, see "Trust hardening" below.
- **Trust hardening/key rotation (P13-S4, ADR 0039)**: `federation_client.py` now signs every write request to the hub (registration, deregistration, handover creation, result report) with the own `FederationIdentity.private_key_pem` instead of a hub-issued `api_key` (the `api_key` column is dropped entirely, removed via migration). `POST /federation/rotate-key` (see API table above) allows a controlled key change with proof of continuity. Full rationale/consequences (deliberately no real mTLS, revocation remains an operator action at the hub, no enforced rotation cadence): see [ADR 0039](../adr/0039-federation-trust-hardening-request-signing-over-mtls.md) and [federation-hub-service.md](federation-hub-service.md).
- **`GET`/`PUT /federation/config`** (since P13-S3): the version compatibility range (`version`/`min_compatible_peer_version`) has, since this session, lived in an own `FederationConfig` DB row instead of directly in `Settings` - 7.4 literally requires it to be "part of the already-versioned configuration schema (7.3)". `GET` is ungated (pure metadata), `PUT` requires the same `admin.object_config` capability as the BPMN upload and, if federation is active, immediately triggers a re-registration at the hub with the new values (no container restart needed anymore). New `config-service` category `federation_config` (see `docs/services/config-service.md`) makes this range reachable via the regular configuration import.
- **`GET /federation/installations`**: proxy on the **whole** hub address book (since P84-S2 the client pages through the hub's `limit`/`offset`; before, it returned only the first 100), basis for the target installation selection in the Process Designer (`apps/process-designer`'s `FederatedStepPropertiesProvider`) — empty list without a configured hub, no auth needed (like other `GET`s).
- **`POST /federation/inbound`**: receives a new handover. Public route (see `gateway-service`'s `public_routes`) — authentication runs via `X-Federation-Hub-Signature` (`federation_crypto.verify_body` against the hub's public key fetched during self-registration), not via `X-DMS-Principal`. Resolves `targetProcessType` via `Settings.federation_process_type_map` (JSON, `{"<targetProcessType>": "<local process_definition name>"}`) to the **newest version** of the assigned local process definition, decrypts the payload with the own private key and starts a new instance (`created_by="federation-hub"`). Additionally publishes `workflow.federation.inbound_received` (see Events).
- **`POST /federation/inbound-result`**: receives the result of a self-initiated handover, decrypts the result and programmatically completes the waiting `federated` task (`completed_by="federation-hub"`).
- **`FederationIdentity`/`FederationTask`** (new tables, additive via `create_all`, no alter migration needed): `FederationIdentity` holds the own key pair/the hub API key/the cached hub public key. `FederationTask` links a local task/instance with a `handover_id` at the hub (`direction="outbound"|"inbound"`) — prevents duplicate dispatching and, for an incoming handover, records which `origin_installation_id` a later `federated_return` task sends its result back to. Uniqueness applies to `(handover_id, direction)`, not `handover_id` alone — in the self-loopback smoke test (an installation hands over to itself), two rows with the same `handover_id` would otherwise end up in the same database (see "Bugs found only during the live smoke test" below).
- **`handover_id` is generated by the sending installation itself** (`uuid.uuid4()`), not by the hub — its own `FederationTask` row is committed **before** the hub call, so that a nested callback from the hub reaching back into the same installation (self-loopback) already sees the row (Postgres transaction isolation). See `docs/services/federation-hub-service.md` for the full failure analysis.
- **Notification** (roadmap note "notification of the target installation"): `workflow.federation.inbound_received` carries an optional `notify_email` field (from the sender side's payload, same pattern as `escalation_email` for the SLA timer) — `notification-service` sends an email when a value is present, see `docs/services/notification-service.md`.
- No own palette entry needed in the Process Designer (as with the Signature Task) — a new "Federation" properties panel group on Manual Tasks, visible only when the hub knows at least one installation (see `docs/services/process-designer.md`).
- **DMS-to-DMS XDOMEA handoff, built in Post-Roadmap Phase 43 Session 1** ([ADR 0147](../adr/0147-cross-installation-xdomea-handoff-scoping.md) scoped it, [ADR 0159](../adr/0159-dms-to-dms-xdomea-handoff-implementation.md) implements it) — see its own subsection below.

### DMS-to-DMS XDOMEA handoff (7.4/14.2, Post-Roadmap Phase 43 Session 1, [ADR 0159](../adr/0159-dms-to-dms-xdomea-handoff-implementation.md))

The reserved `process_type` value `xdomea.case_handoff` on an ordinary `taskType=federated` task turns the generic mechanism above into an automatic, DMS-to-DMS case handoff — reusing its dispatch/trust/idempotency machinery unchanged, only the payload's *meaning* differs.

- **Sender side** (`_dispatch_outbound_federated_task`): when `targetProcessType == "xdomea.case_handoff"`, the task's `case_id` (read from `task.data`, the BPMN process's own data — a missing value skips dispatch with a warning, same convention as a missing `targetInstallationId`) is exported via a new `archival_client.py` (`ArchivalServiceClient.export_case`, calling `archival-service`'s already-existing `POST /xdomea/export/cases/{id}`, ADR 0127) and base64-encoded under `package_base64` in the encrypted payload — instead of raw SpiffWorkflow `task.data`. `leser_name` (the XDOMEA package's "receiving authority" field) defaults to the target installation's `display_name`. Everything else about dispatch (handover creation, `FederationTask` bookkeeping, no immediate task completion) is unchanged.
- **Receiver side** (`_handle_inbound_xdomea_handoff`, called from `POST /federation/inbound` **before** the generic `federation_process_type_map` lookup — no BPMN instance is started for this reserved type at all): decrypts the payload, base64-decodes `package_base64`, and calls a new `ArchivalServiceClient.import_package` — a synthesized multipart request against `archival-service`'s already-existing `POST /xdomea/import` (ADR 0128), exactly as a human uploading via the UI would, just built from already-decoded bytes instead of a browser file picker (the lower-risk alternative to a new JSON-body import endpoint, per ADR 0147's own flagged decision point). The receiving-side target (`Settings.xdomea_handoff_target_folder_id`/`xdomea_handoff_process_definition_id`, both `None` until an operator explicitly configures them — same "stays empty until configured" convention as `federation_process_type_map`) is installation-wide, not per-sender.
- **Confirmation, not a silent one-way drop**: the sending installation's `federated` task would otherwise never complete (nothing else ever calls `complete_task` for it) — `_handle_inbound_xdomea_handoff` sends the import outcome (success or failure) back through the hub to the origin installation using the **exact same, completely unmodified** `send_result`/`POST /federation/inbound-result` mechanism `_dispatch_federated_return_task` already uses for the generic `federated_return` case. `POST /federation/inbound-result` needed no changes at all to support this — it was already fully agnostic to payload content.
- **`FederationTask.process_instance_id` is nullable since this session**: an inbound row for this reserved type has no local `ProcessInstance` to reference (idempotent `ALTER TABLE ... DROP NOT NULL` migration, `main.py` lifespan).
- **Response shape**: `POST /federation/inbound` now returns `ProcessInstanceOut | XdomeaHandoffInboundResultOut` (the latter mirrors `archival_service.schemas.XdomeaImportResultOut` plus a `status` field) — a `union` `response_model`, not a new endpoint.
- **`federation_hub_request_timeout_seconds`** (workflow-service, default 60s, was hardcoded 15s) and **`hub_delivery_timeout_seconds`**/**`max_handover_payload_chars`** (federation-hub-service, defaults 60s/~100MB) address ADR 0147's own flagged risk (small-JSON-shaped-payload assumptions breaking down for a multi-megabyte case export) — see [federation-hub-service.md](federation-hub-service.md).
- ~~**A real, pre-existing gap in `archival-service` found only by this session's own live verification, out of scope to fix here**: `general_export.build_case_export_package` only includes a case's document references where `snapshot_version_number is not None` — a field that is only ever set when a case is **closed** (the disposal pipeline's own filter, reused as-is for the general-handoff export). ADR 0127 explicitly states "unlike disposal, the case does NOT need to be closed first," but the export silently produces a Betreff-only package with zero documents for an open case in practice. Confirmed live: exporting a freshly created, still-open case's real document reference produced a 1-file ZIP (`abgabe.xml` only); closing the case (completing its own BPMN task) immediately made the identical export include the document. This affects the pre-existing, human-driven `POST /xdomea/export/cases/{id}` endpoint too, not just this session's new automatic path — flagged here and in `docs/services/archival-service.md` "Open Points" as a genuine, separate gap for a future session, not silently worked around.~~ — **closed in Phase 52 Session 4** ([ADR 0170](../adr/0170-case-export-open-case-document-inclusion.md)): `archival-service` now falls back to each reference's live `current_version_number` when it isn't yet closure-snapshotted. This service's own `archival_client.py`/`export_case` needed no change — it already just forwards `archival-service`'s response bytes — so the DMS-to-DMS handoff feature above now correctly includes documents for an open local case too, closing the exact exposure this session's own live verification found for it.

## Connector service tasks (7.1 "triggering a connector call", since P12-S2)

Unlike the Signature Task/Federation (both special forms of the **Manual** Task, since a human or an external mediation service decides on completion), a connector service task is a real `bpmn:serviceTask` — runs **automatically** like a Script Task, without waiting on anything. The first user is `migration-service` (7.2), but the pattern is deliberately generic — `workflow-service` does not know `migration-service`. **Since Phase 45 Session 3**: `ocr-service` became its second user (3.9's `needs_review` review workflow) — the connector call there follows a real Manual Task instead of running immediately at instance start, closing the loop back to `ocr-service` once a human completes the review (see `docs/services/ocr-service.md`).

- **`taskType=connector_call`/`serviceUrl=...`** (`camunda:properties` on a `bpmn:serviceTask`): `spiff_adapter.py`'s `ConnectorServiceTask` spec class (registered via `OVERRIDE_PARSER_CLASSES`, SpiffWorkflow's own documented extension point) calls a module-wide callback, injectable via `register_connector_task_handler()`, in `_execute()`. `main.py` registers a handler for this that synchronously runs `httpx.post(serviceUrl, json=dict(task.data))` (SpiffWorkflow/`do_engine_steps()` is consistently synchronous, no new async/sync break) and merges the JSON response back into the process data. A `serviceTask` **without** `taskType=connector_call` remains an unchanged, real no-op (backward compatibility). **Since P54-S2** ([ADR 0173](../adr/0173-migration-service-step-endpoints-workflow-service-caller-gate.md)): this call now unconditionally sends `X-DMS-Principal: workflow-service` — a fixed system-identity header, the same established "trusted internal caller sends a fixed principal string" convention already used elsewhere in this service (`document_client.py`'s `_SYSTEM_PRINCIPAL_HEADERS`). Purely additive — no existing `connector_call` target checked this header before this session; `migration-service` is the first to gate on it (its step-callback endpoints previously had no caller verification at all).
- **`{placeholder}` substitution in `serviceUrl`** (`str.format(**data)` with the current process data) — allows e.g. a per-instance different `transfer_id` in the URL, without needing to generate the BPMN file individually per instance.
- **Real SpiffWorkflow quirks found** (not obvious from the docs): (1) `ServiceTask` is not registered in any default serializer configuration — `ConnectorServiceTask` must be explicitly mapped to `BpmnTaskSpecConverter`, otherwise serialization fails with "not JSON serializable". (2) `_execute()` must return `True` to actually complete the task — a falsy return value (SpiffWorkflow's own `ServiceTask` default) leaves it permanently stuck in `STARTED`. (3) Only `CamundaTaskParser` (not the base `TaskParser`) reads `camunda:properties` into `task_spec.extensions` at all.

### Resumability: `POST /instances/{id}/retry`

A failed `connector_call` (e.g. target unreachable) puts SpiffWorkflow's task into `ERROR` — a simple re-run of `do_engine_steps()` is not enough (only `READY` tasks are processed). `spiff_adapter.retry_errored_tasks()` uses SpiffWorkflow's official `reset_branch()` API to move `ERROR` tasks back to `READY`/`FUTURE` (task data is preserved), after which `POST /instances/{id}/retry` runs `do_engine_steps()` again.

`start_instance`/`complete_task`/`retry_instance` in `repository.py` persist the `workflow_state` blob for this in a `try`/`finally` rather than only after successful completion — without this there would be no instance row at all with the correct intermediate state to resume from if the very first automatic step failed (found in practice). `main.py`'s three affected endpoints commit for the same reason in the `except` branch too, before the exception is re-raised — otherwise `get_session()`'s context manager would roll back the already-flushed intermediate state when closing the session.

### Caller-determined instance ID

`ProcessInstanceCreate.instance_id` (optional) lets the caller determine their own reference for a new instance instead of accepting a server-generated one — same pattern as `federation-hub-service`'s `handover_id` (ADR 0028). Important for a caller like `migration-service`, which wants to persist the ID already **before** starting: if even the first automatic step fails, the (still-created) instance would otherwise not be findable for a later `/retry` call.

## Lanes as an Authorization Boundary (P93-S1, [ADR 0249](../adr/0249-changing-running-processes-and-lane-semantics.md))

- **The binding** lives in the BPMN, on the `bpmn:lane`, as `camunda:properties` `dmsGroup` (a group or
  org unit, by name) or `dmsRole` (a role, by name) - the extension format of signature and federated
  steps. process-designer sets it in its "Zuständigkeit (Lane)" panel.
- **At upload** `spiff_adapter.parse_lane_bindings` reads them into `process_definition.lane_bindings`
  (lane name -> `{"group": …}` | `{"role": …}`; lanes are keyed by name because that is what SpiffWorkflow
  puts on a task). `422` for a lane bound to both, for one lane name bound differently twice, and for a
  group or role that doesn't exist in permission-service - checked before a four-eyes request, whose
  payload then carries `lane_bindings` for the reviewer. `ProcessDefinitionOut` returns the bindings.
  An instance uses the bindings of the version it started with.
- **Enforced** (`_require_lane_eligibility`, membership from permission-service
  `GET /principals/{id}/memberships` - groups, and roles directly or through a group):
  - **claim:** the claimant must belong to the lane;
  - **complete:** the effective principal - under delegation the represented one, not the deputy;
  - **reassign:** the receiver must belong to the lane - also when a supervisor or superuser reassigns;
    who may reassign is unchanged (claimant, supervisor, superuser);
  - an active superuser may claim and complete regardless; unbound lanes and models without lanes are
    unchanged.
- **`GET /tasks?eligible=me`** lists what the caller may work on now: claimed by them, or unclaimed in an
  unbound lane or one of theirs. Every task in `GET /tasks` carries `lane_binding` and, with a caller
  principal, `eligible`. Visibility isn't restricted (ADR 0249).
- **Escalation:** a fired boundary timer in a bound lane adds `lane_binding` and `lane_members` to
  `workflow.task.escalated`; notification-service notifies each member in-app.
- **Not covered:** a deputy's "Meine Aufgaben" doesn't include the tasks of the person they stand in for
  (they switch to "Alle Aufgaben", completing for them works).
- **Tests:** `test_lanes.py` with `fixtures/lane_bindings.bpmn` (a group lane, a role lane, an unbound
  lane) against the real permission-service: upload checks, member and non-member, the role lane,
  supervisor reassign to a member only, a deputy completing for a member, the "Meine Aufgaben" filter and
  the flag.

## Changing a Running Instance (P93-S2, [ADR 0249](../adr/0249-changing-running-processes-and-lane-semantics.md))

Three administrative interventions, capability `workflow.instance_modify` (seeded role
`domain-admin-workflow-instances`, not part of `workflow.write`). Each takes a mandatory `reason`
(3-2000 characters) and an optional `expected_version` (`ProcessInstanceOut.workflow_version`, ADR 0185:
a stale one is `409`, as is a concurrent write); each is refused in maintenance mode (`503`) and for an
instance that isn't `running` (`409`). A guard that refuses is `422` with the reason in plain German.

| Endpoint | Effect |
|---|---|
| `POST /instances/{id}/tasks/{task_id}/skip` | Completes a ready user task without its work. The task data gets `dms_skipped: {by, reason, at}`. |
| `GET /instances/{id}/completed-tasks` | Completed user tasks, oldest first - the targets for send back. |
| `POST /instances/{id}/send-back` `{target_task_id}` | `reset_from_task_id`: the target is ready again, everything after it is undone. |
| `POST /instances/{id}/migration-preview` `{target_definition_id}` | Dry run (`SpecDiff` + `diff_workflow`): `{possible, reasons, removed, added, changed, active_tasks: [{name, state, aligned_to}]}`. Changes nothing. |
| `POST /instances/{id}/migrate` `{target_definition_id}` | `migrate_workflow`, after repeating the dry run on the live state; the instance then points at the target definition. |
| `POST /instances/{id}/terminate` (P95-S1c) | Cancels every unfinished task (`wf.cancel()`); the status becomes `terminated` (a status of its own, `completed_at` set), every claim is released, the ready-task index empties. |

- **Guards** (`spiff_adapter`, `InstanceOperationRefused`): never a signature task (skip), never while a
  federated step is waiting (its counterpart would be orphaned), never inside a multi-instance task or
  while the instance runs in parallel branches (more than one ready user task, or a gateway waiting for
  its other branches). A migration target must be a newer version of the same process family; instances
  with running subprocesses aren't migrated; every READY/WAITING task must align with a task of the new
  version.
- **Claims:** after the change, claims on tasks that are no longer ready are deleted and their
  org-hierarchy grants revoked (`_modify_instance` in `repository.py`, one read-modify-write with the
  version check).
- **Event** `workflow.instance.modified` (audit ledger via `workflow.>`), actor = the administrator:
  `{operation: skip|send_back|migrate, reason, target, business_key, tasks_before, tasks_after,
  affected_claimants: [{principal_id, task_id, task_name}], task_id | target_task_id |
  target_definition_id}`. notification-service notifies each affected claimant (not the administrator
  themself). `workflow.instance.completed` follows if a skip finished the instance.
- **Terminate (P95-S1c):**
  - same event with `operation: terminate`;
  - deliberately **no** `workflow.instance.completed`: the process didn't reach its end, so a case waiting
    for it stays open;
  - refused while a federated step is open;
  - a terminated instance is final (`409` on every further operation).
  
  `scripts/cleanup-test-debris.py` uses it for instances that tests leave behind.
- **UI:** admin-ui "Prozessinstanzen". Since P95-S1c it has a "Beenden" section (reason plus a
  confirmation), and the detail stays open after an instance ends, so the outcome is visible.
- **Tests:** `test_instance_operations.py` (11) with `fixtures/instance_ops.bpmn` (three sequential steps;
  the tests derive a version with an added and one with a removed step): capability and reason, skip with
  a claim released and the event, signature and parallel guards, stale version, maintenance, send back,
  preview and migration possible and refused, wrong target family.

## Circulation Template with an Editable Route (P93-S3, [ADR 0249](../adr/0249-changing-running-processes-and-lane-semantics.md))

- **The template:** `templates/umlauf.bpmn`, seeded at startup as definition family "Umlauf"
  (`repository.ensure_circulation_template`, idempotent - an existing family of that name is left alone).
  One user task with `taskType=circulation`, then the gateway "Weitere Schritte?" on `dms_route_more`.
  `ProcessDefinitionOut.is_circulation` marks every definition with such a task.
- **The route is data,** table `circulation_step` (`kind`: mitzeichnen | zeichnen | kenntnis | bearbeiten;
  `assignee_type` principal | group, a group by name; `note`; `status` done | current | pending |
  removed | recalled; who closed it, when, why). Rows are never deleted.
- **Start:** `initial_data.dms_route` (at least one entry, groups must exist; `422` otherwise) becomes the
  steps, the first one current. It is not stored as process data.
- **Running:** the circulation task's assignee is the current step - claim, complete and reassign accept
  only that person or a member of that group (the lane check, `_require_lane_eligibility`, extended);
  `GET /tasks?eligible=me` and the `circulation_step` field (`{kind, assignee…, note, position, total}`)
  on every task follow it. Completing marks the step done and makes the next pending one current; the
  engine loops back to the same user task (a new task id per step).
- **Endpoints** (each with mandatory `reason`, optional `expected_version`, `503` in maintenance):

  | Endpoint | Effect |
  |---|---|
  | `GET /instances/{id}/route` | Steps with history, `can_edit` for the caller; `404` if not a circulation |
  | `POST /instances/{id}/route/steps` `{step, index?}` | Add a future step (`index` 0 = next, omitted = end) |
  | `POST /instances/{id}/route/steps/{step_id}/remove` | Strike a pending step |
  | `PUT /instances/{id}/route/order` `{step_ids}` | New order of exactly the pending steps |
  | `POST /instances/{id}/route/recall` `{redirect}` | The current step becomes `recalled`, a new current step (e.g. back to the author) is inserted after it; its claim is released and its grants revoked |

  Done steps can't be changed (`422`); the instance must be running (`409`); a stale version or a
  concurrent completion is `409` (the instance row is touched on every route change).
- **Who may edit:** the initiator (`created_by`), whoever holds `case.write` on the case (the business
  key), the initiator's supervisors, an active superuser - else `403`. `case.write` is granted to
  "everyone" at root by default (ADR 0070), so by default every user may edit an open circulation's route
  until an admin narrows the case.
- **Event:** `workflow.instance.modified` with `operation` `route_add` | `route_remove` |
  `route_reorder` | `route_recall`, plus `inserted_steps` and `notify_principals` (the inserted person,
  or the group's members, without the actor) - notification-service tells them.
- **Not for the admin operations:** skip and send back refuse a circulation task (`422`, the route is
  edited instead).
- **Tests:** `test_circulation.py` (10).

### Geschäftsgang verbs (P109-S2, [ADR 0293](../adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md) Decision 1)

- **Positions:** steps with the same `position` run in parallel; at the start an entry with
  `"parallel": true` joins the one before it. The engine task stands for the current position: it is
  completed (and the next position opened) only when every open step of it is closed. `GET /tasks`
  (`eligible=me`) and the task's `circulation_step` (`position`/`total` counted in positions, all open
  steps under `open_steps`) follow every open step.
- **Kinds:** `mitzeichnen`, `votum`, `kenntnis`, `bearbeiten`, `billigen`, `schlusszeichnen`; `zeichnen`
  is accepted and stored as `schlusszeichnen` (older rows keep `zeichnen`, read the same way); `ruecklauf`
  is set by the service only.
- **Closing a step:** `POST /instances/{{id}}/route/steps/{{step_id}}/close {{outcome?, votum?,
  expected_version?}}` - the step's person or a member of its group (or an active superuser). Outcomes:

  | Kind | Outcomes (first = default) | Votum required |
  |---|---|---|
  | `mitzeichnen` | `mitgezeichnet`, `mitgezeichnet_mit_anmerkung`, `verweigert` | the last two |
  | `billigen` | `gebilligt`, `nicht_gebilligt` | the last |
  | `schlusszeichnen` | `gezeichnet`, `zurueckgegeben` | the last |
  | `votum` | `erledigt` | always |
  | `kenntnis`, `bearbeiten` | `erledigt` | no |
  | `ruecklauf` | `erneut_vorlegen`, `beenden` | no |

  A plain task completion still works with exactly one open step (`data.dms_outcome`/`dms_votum`);
  with several it is refused (`422`).
- **Versions seen:** each closed step stores `versions_seen` - every document of the circulation folder
  (the business key is the case: case-service `/cases/{{id}}/document-ids`, document-service's current
  versions) with its version, `0` for a paper item. Unreadable: an empty list, never a refusal.
- **Refusal:** `verweigert`, `nicht_gebilligt` or `zurueckgegeben` - when the position's other open steps
  are closed, a `ruecklauf` step for the initiator follows (note: the Voten; `refers_to`: the refused
  steps). `erneut_vorlegen` puts copies of the refused steps next, `beenden` strikes the remaining steps
  and the process ends.
- **Edits with positions:** add `{{step, index?, parallel?, with_current?}}` (`parallel`: beside the future
  position at `index`, the last one when omitted; `with_current`: another open step at the current
  position); reorder `{{groups: [[ids…], …]}}` (or `step_ids`, one per position); recall `{{redirect,
  step_id?}}` - `step_id` required when several steps are open.
- **Event:** `workflow.route.step_closed` (`step_id`, `kind`, `assignee`, `outcome`, `votum`,
  `versions_seen`, `position_complete`, `returned`, `ended`, `inserted_steps`) for the audit trail.
  Since P109-S4 also `next_steps` (the steps open now), `notify_principals` (their people, groups
  resolved to members, without the actor), `completed` and `initiator` - for notification-service. A
  step closed by a plain task completion publishes it too.
- **`closable`** (P109-S4) in `GET …/route`: the open steps the caller may close - their own, their
  groups', or (`on_behalf_of`) one of a person they stand in for through an active delegation. Best
  effort: without permission-service the list is empty and closing checks for itself.
- **Data:** `circulation_step.outcome`, `.votum`, `.versions_seen`, `.refers_to` (migration
  `workflow-0002`).
- **Tests:** `test_route_verbs.py` (7; since P109-S4 with `closable` and the notification fields).

## Events

**Published** (stream `workflow`, `ensure_stream=True`):

| event_type | payload |
|---|---|
| `workflow.instance.started` | `{process_definition_id, created_by}` |
| `workflow.instance.completed` | `{business_key}` |
| `workflow.task.completed` | `{task_id, completed_by}` — since P14-S11 additionally the envelope field `on_behalf_of` set when completion used a delegation (4.4a); `workflow.instance.completed` also carries this field in the same call when status `completed` is reached |
| `workflow.task.escalated` | `{process_definition_id, business_key, task_name, lane, escalation_email}`, since **P93-S1** also `{lane_binding, lane_members}` (the bound lane's members, resolved through permission-service, at most 200), since **P107-S3** also `{escalation_role, escalation_role_members}` (the process datum `escalation_role` names a role; its members, resolved the same way) (P6-S2, fired by the SLA poll loop on a triggered boundary timer; `escalation_email` is an opaque process datum from `initial_data`, see SLA poll loop section) |
| `workflow.instance.modified` | since **P93-S2**: `{operation, reason, target, business_key, tasks_before, tasks_after, affected_claimants, …}` - see "Changing a Running Instance" |
| `workflow.federation.inbound_received` | `{business_key, from_installation_id, process_type, notify_email}` (P6-S9, fired by `POST /federation/inbound` after a successful instance start; `notify_email` is an opaque process datum from the sender side's payload, same pattern as `escalation_email`) |

**Consumed:** none — pure producer. `notification-service` (P6-S2) is the first consumer of `workflow.task.escalated` (since P6-S9 also of `workflow.federation.inbound_received`), `case-service` (P6-S3) the first consumer of `workflow.instance.completed` (triggers the completion snapshot of a circulation folder there, see `docs/services/case-service.md`), see per service. No other existing service currently emits anything that workflow-service would need to react to (e.g. the `needs_review` flag from `ocr.completed`, see `docs/services/ocr-service.md` "Open Points") — this integration remains deferred to a later Phase 6 session, presumably together with the generic approval mechanism (P6-S4).

## Self-registration (Concept 3.2a, since P4-S1)

Registers itself with the registry at startup (`libs/dms-registry-client`), identical pattern to every other service. Opt-in via `DMS_REGISTRY_SERVICE_BASE_URL`/`DMS_SELF_ADDRESS`.

## Sensors (Concept 10.1)

None yet — follows in Phase 11.

## Tests

`uv run pytest services/workflow-service/tests`:
- `test_spiff_adapter.py` — isolated test of the SpiffWorkflow wrapper against real BPMN test fixtures (`tests/fixtures/`, taken from the official SpiffWorkflow GitHub repo or — for Signature Task/Connector Service Task — written from scratch, see below): parsing/auto-detection of the process ID, execution of a Script Task in parallel with a waiting Manual Task, serialization round trip (task ID stays stable), task completion through to full process termination, lane extraction with and without BPMN lanes in the model, since P6-S2: `check_timers()` fires a non-interrupting boundary timer, `escalation_email` from `initial_data` is visible in the data snapshot, the original task remains normally completable afterward. Since **P6-S7**: an ordinary Manual Task without extensions returns an empty `extensions` dict, `signature_task.bpmn` returns `{taskType: "signature", requiredLevel: "aes"}`. Since **P12-S2**: a `connector_call` service task correctly calls the registered handler and merges its result, throws without a registered handler, survives a serialization round trip, `retry_errored_tasks()` successfully moves a task that ended up in `ERROR` after a failed call back to `READY` (a second attempt then succeeds), a timer can reference a process variable instead of a static literal.
- `test_repository.py`/`test_api.py` — creation + duplicate/invalid cases, instance start (with a waiting Manual Task vs. fully automatic immediate completion), listing ready tasks, completing a task through to instance completion, double-completing the same task rejected, deletion of a referenced process definition rejected, filtering the instance list by status, since P6-S2: `advance_timers()` fires the boundary event and persists the updated blob, since **P6-S6**: `create_process_definition`/`delete_process_definition` without `admin.object_config` → `403` (real call against the live-running Permission Service, no mocking — a session-scoped `admin_headers` fixture in `conftest.py` idempotently assigns the capability to a test principal), instance start/task completion with an active `X-DMS-Maintenance-Active` header → `503`. Since **P6-S7**: `GET .../tasks` surfaces the signature task extensions; task completion without `signature_id`/with an unknown `signature_id`/with a signature belonging to the wrong document/with too low a level → `400` in each case (real signatures created against the live-running `signature-service`/`document-service`/`auth-service`, no mocking); with a real, sufficient signature → `200`. Since **P12-S2**: a real `POST /process-definitions/{id}/instances` drives a `connector_call` service task against an in-process HTTP stub (`httpx.MockTransport`, only the outgoing network transport is stubbed); `serviceUrl` supports `{transfer_id}` substitution from `initial_data`; a failing call leaves the instance `running` with the task in `ERROR`, `POST /instances/{id}/retry` then succeeds through to completion; `retry` on an already-`completed` instance → `409`; `instance_id` in the request body is adopted as the instance ID instead of generating a new one.
- Runs against real infrastructure like every other service (Postgres, NATS) — no mocking. As always: never against the running development database, see `PROGRESS.md` "Tooling & Testing".
- The full poll loop itself (`_sla_poll_loop`) is not checked via a sleep wait in the test suite (not deterministic enough) — instead verified via a live smoke test with a short `DMS_SLA_POLL_INTERVAL_SECONDS` against the built container.
- Since **P6-S8**: creating under an existing name generates version 2 (repository + API), the list endpoint returns only the newest version per name without a filter, with `?name=` the full history sorted descending.
- Since **P6-S9**: `test_federation.py` — crypto round trip (envelope encryption, signing/verifying, incl. tamper/wrong-key rejection), real self-registration against the live-running `federation-hub-service` (`GET /federation/installations` mirrors the hub address book), `401` for missing/invalid hub signature on both inbound endpoints, `409` for a direct `.../complete` call on a `federated` task, dispatch logic with a real but deliberately unreachable registered target (`delivery_failed` reproduced deterministically, real `Handover` record at the hub verified), unknown target is skipped (task stays ready). Since **P84-S2** the dispatch, return and result paths resolve installations by id (`GET /installations/{id}`) instead of searching the list. The list search had made `test_dispatch_records_delivery_failed_for_unreachable_target` flaky in full runs, once other suites had registered more than 100 installations. `test_federation_client_paging.py` covers the paging and the by-id lookup. A full end-to-end round trip (hub actually delivers to a listening server) cannot be represented with `TestClient` (in-process ASGI, no real network socket) — deliberately left to the live smoke test, as with the SLA poll loop. Since **P13-S4**: `_register_throwaway_installation()` generates a real RSA key pair and signs its own registration itself (instead of a hub-issued `api_key`), `test_rotate_federation_key_requires_admin` (without `admin.object_config` → `403`), `test_rotate_federation_key_updates_hub_registration` (real round trip against the live-running hub: the own installation's `public_key_pem` changes, other installations remain unaffected).
- Since **P13-S3**: `GET`/`PUT /federation/config` — always returns a value (even without a prior `PUT`, seeded from `Settings`), `PUT` without `admin.object_config` → `403`, round trip with a purely numeric test value (a previous, accidentally hex-like test value actually crashed `federation-hub-service`'s naive version parsing in real testing - since then caught there via a Pydantic validator at registration, see ADR 0028 addendum).
- Since **P14-S4**: `test_spiff_adapter.py` — `parse_dmn()` extracts the `decision_id`, rejects invalid XML and DMN files with more than one `<decision>`; `parse_bpmn()` with a `businessRuleTask` fails without a loaded DMN definition, with a loaded definition the Business Rule Task evaluates the decision table and writes the result into `task.data` (two cases: below/above the threshold), an unknown `decisionRef` fails. `test_repository.py` — DMN CRUD/versioning (creation, duplicate name creates a new version, invalid/multiple-decision XML rejected, `decision_id` collision between TWO families rejected, the same family may keep its own `decision_id` across versions, deletion, listing with/without name filter), as well as a real end-to-end test: `create_process_definition` only resolves a `businessRuleTask` if the referenced DMN family exists beforehand, `start_instance` actually evaluates the decision and completes the instance automatically. `test_api.py` — the same cases via the HTTP API (`POST/GET/DELETE /dmn-definitions*`, incl. `403` without `admin.object_config`, `422` for invalid XML, `409` for `decision_id` collision, `404` for unknown ID) as well as an end-to-end test via the real upload endpoints.
- Since **P14-S5**: `test_spiff_adapter.py` — `business_days_duration()` (a pure calculation function, testable via an optional `start` parameter): weekend alone is respected without a calendar, an additional holiday correctly extends further, unknown calendar name/negative `n` fail, an explicit calendar overrides the installation default, without a default only the weekend applies. Two real end-to-end tests: `business_days(0)` as a timer duration expression in a real BPMN file fires via the service's own `PythonScriptEngine` instance (no mocking of SpiffWorkflow), and a second test specifically confirms that the engine is reassigned after a serialization round trip (the timer there deliberately follows a Manual Task first, so that `has_fired()` is guaranteed not to have been called yet before serialization). `test_repository.py` — calendar CRUD (creation, duplicate name rejected, invalid date format rejected, setting `is_default` resets the previous default, listing sorted alphabetically, update, deletion), as well as two tests confirming that creation/deletion actually update the `spiff_adapter` cache immediately (no restart needed). `test_api.py` — the same cases via the HTTP API (incl. `403`/`404`/`409`/`422`) as well as an end-to-end test via a real instance start.
- **79 tests** (previously 64, 15 new: see above, incl. a regression test for the `(handover_id, direction)` disambiguation); **100 tests since P13-S3** (+3 federation config endpoints); **102 tests since P13-S4** (+2 key rotation tests, see ADR 0039); **104 tests since P14-S2** (+2: `GET /tasks` collects ready tasks across multiple running instances and correctly excludes an already-completed instance, `test_federation.py` additionally confirms that a `federated` task does not appear in it); **134 tests since P14-S4** (+30: DMN parsing/CRUD/versioning/Business Rule Task execution, see above); **166 tests since P14-S5** (+32: business calendar calculation/CRUD/timer integration, see above).
- **177 tests since Post-Roadmap Phase 21 Session 4** (previously 170, +7, see "BPMN import review gate" above and [ADR 0087](../adr/0087-bpmn-import-review-gate.md)): new `test_consumer.py` (5 tests, mirrors `config-service`'s test pattern of the same name, calls `consumer.make_handler()` directly with a fake `Event`), a new API integration test against the real running `permission-service` (`test_create_process_definition_with_approval_required_defers_creation`: activates the approval requirement live, confirms `202`/`pending_approval`/empty result list, resets the configuration afterward). Additionally a regression fix in `test_federation.py`: `test_dispatch_records_delivery_failed_for_unreachable_target` still expected the status expectation `"delivery_failed"` valid before ADR 0081 (Post-Roadmap Phase 20 Session 5) for a single failure — since ADR 0081 the hub marks that as retryable `"pending_retry"`; `workflow-service` had always correctly passed the status through, only the test had gone unnoticed as stale since that session (the full test suite had not run completely since then).
- **179 tests since P25-S1** (previously 177, +2, see "Versioning" above and [ADR 0096](../adr/0096-workflow-definition-version-race-advisory-lock.md)): `test_repository.py` — one real concurrency test each for `create_process_definition`/`create_dmn_definition`, which actually starts five parallel calls under the same, brand-new `name` simultaneously via `asyncio.gather` with an OWN `AsyncSession`/DB transaction each (a single `AsyncSession` is not usable concurrently) and confirms that all five receive distinct, gapless versions `[1, 2, 3, 4, 5]` without an `IntegrityError`.
- **194 tests since Post-Roadmap Phase 31 Session 10** (previously 179, +15, see "Task Claim & Dynamic Org-Hierarchy Access Grants" above and [ADR 0121](../adr/0121-dynamic-org-hierarchy-access-grants-task-claim-and-delegation-reuse.md)): `test_api.py` — claim/idempotent-claim/already-claimed-`409`/claim-unknown-task-`409`/release/release-unknown-`404`, grant-without-claim-`404`, a real diamond-free single-supervisor grant creates an active `Delegation` (verified via a real `GET /delegations/check` round trip against the live-running `permission-service`) and is reflected in `claimed_by`/`grant_kind` on the task listing, `org_unit` without `org_unit_of` → `422`, `org_unit_of="creator"` resolves from `ProcessInstance.created_by` (not the claim's principal) via a real `Group`/`GroupMembership` round trip, and — the actual "for the task's duration" proof — completing a claimed, granted task revokes the delegation immediately (checked active before completion, inactive after), not only at its backstop `ends_at`. All new fixtures use a session-scoped `users_admin_headers` fixture (new in `conftest.py`, mirrors the existing `admin_headers`/`CONFIG_ADMIN_PRINCIPAL_ID` pattern but for `admin.user_management`, which `permission-service`'s `/supervisor-assignments`/`/groups` require instead of `admin.object_config`) and real calls against the live-running `permission-service` (no mocking, same principle as `_create_delegation`).
- **227 tests since P64-S1** (actual current count immediately before this session was 221 — this doc's
  own running history had already drifted stale before P64-S1, same "count history left un-updated by an
  intervening session" pattern already seen and corrected in this project's other service docs; +6 here:
  `test_repository.py` — `test_delete_dmn_definition_referenced_by_a_saved_process_definition_raises`,
  `test_delete_a_superseded_dmn_definition_version_always_succeeds`; `test_api.py` —
  `test_delete_dmn_definition_referenced_by_a_process_definition_returns_409`; `test_spiff_adapter.py` —
  `test_extract_decision_refs_finds_the_referenced_decision_id`,
  `_empty_for_a_bpmn_without_any_business_rule_task`, `_empty_for_invalid_xml`. See "DMN 1.3 decision
  tables" above and [ADR 0193](../adr/0193-cross-service-reference-validation.md).
- **218 tests since Phase 60 Session 3** (previously 216, +2, see "Optimistic Concurrency for `ProcessInstance`" above and [ADR 0185](../adr/0185-workflow-service-process-instance-optimistic-concurrency.md)): `test_repository.py` — `test_process_instance_version_conflict_raises_stale_data_error` (direct proof that `workflow_version` raises `StaleDataError` on a genuine two-session race, no SpiffWorkflow involvement), `test_complete_task_translates_version_conflict_to_concurrent_modification_error` (`complete_task` translates it to `409`, via a deterministic out-of-band version bump rather than a second session racing SpiffWorkflow's own task-readiness state, which turned out non-deterministic in practice across independently-deserialized copies — see the ADR's own Rationale). Also fixed three pre-existing, unrelated regressions surfaced by this session's own full-suite run: `signature_client.py` (a real production bug — sent no `X-DMS-Principal`, broken since P59-S3's signature-service gate), two test fixtures calling `signature-service` directly with no identity headers, and two federation/xdomea-handoff test fixtures using a literal loopback `callback_base_url` now rejected by P60-S1's SSRF guard.
- **198 tests since Post-Roadmap Phase 32 Session 2** (previously 194, +4, see "Delegation" above and [ADR 0131](../adr/0131-delegation-scope-resolution-case-then-document.md)): `test_api.py` — `test_complete_task_on_behalf_of_respects_object_type_scope`/`_allows_matching_object_type_scope` (a real object type via `object-type-service`, `app.state.case_client.get_case` monkeypatched — a real `POST /cases` call would itself trigger `case-service`'s own `workflow_client.start_instance` against the live `workflow-service` container, which this test suite requires stopped for NATS-consumer isolation, a genuine structural conflict, not a shortcut), `test_complete_task_on_behalf_of_respects_folder_resource_scope`/`_allows_matching_folder_resource_scope` (a real document via `document-service`, `folder_id="root"`, no patch needed since document reads don't call back into `workflow-service`). Both scope dimensions additionally verified live against the real running stack outside the test suite (a real case and a real document, both directions confirmed to allow/deny task completion correctly).
- **207 tests since Post-Roadmap Phase 35 Session 3** (previously 198, +9, see "Reassignment, expiry notification, and unclaimed team-work visibility" above and [ADR 0145](../adr/0145-task-claim-reassignment-expiry-notice-and-unclaimed-team-work-attribution.md)): `test_repository.py` — `reassign_task_claim` (the old claim row is gone, the new one carries no `grant_kind`/`granted_delegation_ids` even if the old claim had an active grant), `list_claims_due_for_expiry_notice` (a claim past the threshold is returned, one already notified is excluded, one still within the threshold is excluded). `test_api.py` — reassigning a claimed task succeeds and the task listing reflects the new `claimed_by`, reassigning an unclaimed task → `404`, `GET /tasks` returns `created_by` for both a claimed and an unclaimed task. A drive-by fix: `_create_group_with_members()` (the shared test helper) gained `is_org_unit: True` on its `POST /groups` body, fixing a real regression from Post-Roadmap Phase 35 Session 1 (`is_org_unit` had not been retrofitted into this service's own test helper, silently breaking `test_org_hierarchy_grant_org_unit_of_creator_resolves_from_instance_creator` — unrelated to this session's own changes, fixed as a drive-by).
- **216 tests since Phase 44 Session 4** (previously 215, +1: `test_create_dmn_definition_concurrent_different_families_same_decision_id` — two concurrent first-time creations under different `name`s whose `dmn_xml` extracts the same `decision_id`, via the same `asyncio.gather`-with-separate-sessions pattern as the two existing version-race tests above; asserts exactly one succeeds and the other raises `DuplicateDecisionIdError`, closing ADR 0096's own named remaining gap, see "Definitions" above). Before that, 215 tests since Post-Roadmap Phase 43 Session 1 (previously 208, +7, see "DMS-to-DMS XDOMEA handoff" above and [ADR 0159](../adr/0159-dms-to-dms-xdomea-handoff-implementation.md)): new `test_xdomea_handoff.py` — outbound dispatch guards run against the real, running `federation-hub-service` (same convention as `test_federation.py`): the reserved process type builds `package_base64` from a boundary-patched `ArchivalServiceClient.export_case` instead of raw `task.data` (spied via `federation_crypto.encrypt_for`), dispatch skips cleanly with no `FederationTask` row when `case_id` is missing from `task.data` or when export itself fails. The receiving side's own import/confirmation logic (`_handle_inbound_xdomea_handoff`) is called directly with a boundary-patched `archival_client`/`federation_client` — a full round trip through a real HTTP callback needs a real listening socket `TestClient` cannot provide (same limitation this file's own docstring names for the generic case): import succeeds and sends a decryptable confirmation back with the real result fields, `422` when the receiving-side config is unset or `package_base64` is missing, a failed import still sends a `"failed"` confirmation (so the origin's own pending task never hangs forever) and surfaces `502`.
- **231 tests since P71-S3** (actual current count immediately before this session was 228 — 12 higher
  than this doc's own last-recorded 216, the same running-count drift already noted repeatedly above;
  +3 in `test_api.py`: `test_list_dmn_references_returns_the_referencing_process_definition`,
  `test_list_dmn_references_empty_when_unreferenced`,
  `test_list_dmn_references_unknown_dmn_definition_returns_404`, see the new endpoint in the API table
  above). Live-verified against the real running stack: a real DMN uploaded (no references), a real
  BPMN with a `businessRuleTask` referencing it uploaded, the endpoint's response updates to include it;
  the existing `POST /process-definitions/{id}/restore` endpoint (unchanged) exercised through
  `process-designer`'s new restore button, see `docs/services/process-designer.md`.
- **235 tests since Post-Roadmap Phase 73 Session 1** (previously 231, +4, see "Per-claimant completion
  authorization" above and [ADR 0211](../adr/0211-workflow-service-per-claimant-task-completion-authorization.md)):
  `test_api.py` — `test_complete_claimed_task_by_a_non_claimant_non_supervisor_is_403`,
  `test_complete_claimed_task_by_the_claimant_succeeds`,
  `test_complete_claimed_task_by_claimants_supervisor_succeeds`,
  `test_complete_unclaimed_task_stays_permissive_for_any_caller`; a pre-existing test
  (`test_completing_task_auto_releases_claim_and_revokes_grant`) updated to complete as the claimant with a
  real `X-DMS-Principal` header, now correctly required by the new gate for a claimed task. Live-verified
  against the real running stack (see ADR 0211's Consequences).
- **Live smoke test**: `docker compose build workflow-service` + `up -d`, real BPMN file uploaded via curl, instance started, ready tasks listed, task completed, instance status `"completed"` confirmed — test data deleted afterward. Since P6-S2 additionally: BPMN file with boundary timer + `escalation_email` started, after a short wait confirmed via `notification-service` that an escalation notification was delivered. Since **P6-S9** additionally: a real self-loopback handover round trip (see ADR 0028) against the bundled `federation-hub-service`. Since **Post-Roadmap Phase 35 Session 3**: a real `workflow.task_claim.abandoned` event published directly against the running stack and confirmed to produce a real in-app notification at `notification-service`; a full Playwright pass through `reviewer-ui`'s `/team` page confirming a claimed report task renders and reassigning it via the UI updates the claim (see `docs/services/reviewer-ui.md`). Since **Post-Roadmap Phase 43 Session 1**: a real, full DMS-to-DMS self-loopback XDOMEA handoff against the rebuilt, restarted stack — a real closed case with a real document reference, a `taskType=federated`/`targetProcessType="xdomea.case_handoff"` task pointed at the installation's own registered ID, dispatched through the real hub, imported automatically on the receiving side into a brand-new case (correctly named after the original case, `created_by="federation-hub"`) with the document's real content byte-identical, confirmed back through the hub, and the original task/instance completing end to end with no manual intervention. This same live pass is what found the pre-existing `archival-service` gap noted above (an open case's document references are silently excluded from export).
- Pure backend session, no browser test needed (not on the UI sessions list of `IMPLEMENTATION_PLAN.md`).

## Acting Identity (P85-S3, [ADR 0240](../adr/0240-acting-identity-from-verified-principal.md))

- **Instance start** (`created_by`), **task completion** (`completed_by`) and **claims** take the acting
  identity (`require_acting_identity`). A write without a principal is a `401`. Before, completing
  worked without any principal and `completed_by` was free text.
- **A claim is always for the caller.** The former `principal_id` field was removed (P85-S5); handing work to someone else is
  `POST .../reassign` (claimant or supervisor only).
- **Completion checks** run against the acting identity: the delegation check (`on_behalf_of_principal_id`)
  and the claimant/supervisor check. So a service completing for a user satisfies that user's claim.
- **`complete_task` records the completer** in the reserved process-data key `dms_last_completed_by`.
  A following `connector_call` sends it as `X-DMS-On-Behalf-Of`, next to the fixed
  `X-DMS-Principal: workflow-service` (ADR 0173). The target can then attribute the automated step to
  the person behind it; ocr-service's reviewer is the first user of this.
- **Callers:** case-service already forwarded the user's principal. migration-service now starts
  transfer workflows as `migration-service` on behalf of the transfer's initiator; inbound and
  self-initiated transfers act as the service.
- The former body fields (`created_by`, `completed_by`, `principal_id`) were removed in P85-S5.

## Open Points

- ~~Role check since P6-S6 only for process definitions (`admin.object_config`) — instance start/task completion deliberately remain open to every authenticated principal~~ — **fixed in Post-Roadmap Phase 19 Session 9** ([ADR 0074](../adr/0074-workflow-instance-task-rbac.md)): both now check `workflow.write` via `permission-service` (the "everyone" group retains the previous open behavior, but makes it admin-editable). `completed_by`/`created_by` remain purely unchecked strings — the gating decision only affects *whether* an action may be performed, not whether the given name is correct.
- ~~`workflow.write` alone meant ANY caller could complete ANY ready task system-wide, claimed by someone else or not — BPMN lanes are parsed and displayed but never enforced as an authorization boundary~~ — **claim-based half closed in Post-Roadmap Phase 73 Session 1** ([ADR 0211](../adr/0211-workflow-service-per-claimant-task-completion-authorization.md), see "Per-claimant completion authorization" above): a CLAIMED task now requires the claimant, a supervisor, or a valid delegate to complete it. An UNCLAIMED task stays fully open, unchanged. ~~**Lane-based enforcement (`task_spec.lane`, see "SpiffWorkflow integration" above) remains genuinely unimplemented**~~ **built in P93-S1** (see "Lanes as an Authorization Boundary") — a different, narrower authorization dimension (BPMN-modeled roles, not claim-based assignees) this session deliberately didn't attempt. **Scoped in P90-S7** ([ADR 0249](../adr/0249-changing-running-processes-and-lane-semantics.md), built in Phase 93): lanes become a boundary only when bound to a group, org unit or role in the BPMN.
- ~~**Running instances can't be changed** (no skip, send back, or route change; an instance stays on its start version). Scoped in P90-S7 ([ADR 0249](../adr/0249-changing-running-processes-and-lane-semantics.md)): data-driven circulation routes plus three guarded admin operations built on SpiffWorkflow's `reset_from_task_id` and `migrate_workflow`.~~ — **closed in P93-S2 and P93-S3**: skip, send back and version migration exist (`spiff_adapter.py`, see "Changing a Running Instance" above), and circulation routes are editable at runtime (see "Circulation Template with an Editable Route" above).
- ~~Script Tasks execute arbitrary Python code embedded in the BPMN XML server-side (SpiffWorkflow's standard scripting environment) — effectively secured since P6-S6 by the `admin.object_config` gating at the upload endpoint, but a single domain admin could previously enable this unobserved~~ — **optional four-eyes gate added in Post-Roadmap Phase 21 Session 4** ([ADR 0087](../adr/0087-bpmn-import-review-gate.md), see "BPMN import review gate" above): with the approval requirement enabled, a second admin must confirm every BPMN import before the contained script code becomes instance-startable. Deliberately *optional* (default remains ungated, as with `config-service`'s P17-S3 retrofit) — an installation without multiple trusted domain admins can leave the gate unused.
- ~~**Intermittent "federation/xdomea-dispatch" test flake**, first observed in ADR 0195 and reconfirmed still unresolved in ADR 0211~~ — **root-caused and closed in Phase 79 Session 3** ([ADR 0232](../adr/0232-federation-self-registration-ssrf-guard-test-conflict.md)): not actually intermittent — `installation_gateway_base_url`'s dev-stack default (`http://gateway-service:8000`) resolves to a private Docker-network address, which Phase 60's callback SSRF guard correctly rejects, leaving this service's federation self-registration silently failed on every single test run (this service's own `conftest.py` enables federation unconditionally for all tests). Fixed by overriding the callback URL to a public placeholder (`8.8.8.8`) for tests only — no production behavior change.
- **SLA poll precision is tied to the poll interval** (default 30s) — no real-time escalation detection, see ADR 0020.
- ~~No distributed lock across multiple `workflow-service` replicas~~ **resolved in P101-S1** ([ADR 0273](../adr/0273-workflow-service-replicas.md)): one replica per tick, startup seeding serialized, calendar cache refreshed per tick. A timer fired by a replica that dies before committing fires again on the next tick (at least once, as before).
- ~~**No locking/optimistic-concurrency protection on `ProcessInstance.workflow_state`** — two concurrent requests racing the same instance (e.g. both branches of a parallel gateway completed back-to-back) could silently overwrite each other's write~~ — **closed in Phase 60 Session 3** ([ADR 0185](../adr/0185-workflow-service-process-instance-optimistic-concurrency.md)), see "Optimistic Concurrency for `ProcessInstance`" above.
- **Only `DurationTimerEventDefinition`-based boundary timers actually tested** (P6-S2) — `CycleTimerEventDefinition` (recurring escalation) and `TimeDateEventDefinition` (fixed point in time) are natively supported by SpiffWorkflow, but are not covered by an own test this session.
- **Case Service integration since P6-S3**: `case-service` consumes `workflow.instance.completed` and matches via `business_key` (which it sets to its own case ID at instance start) — workflow-service itself did not need to change for this, see `docs/services/case-service.md`.
- **Signature Tasks with modeler support since P6-S8** (`apps/process-designer`'s `SignatureTaskPropertiesProvider`) — the extension attributes no longer need to be set by hand in the BPMN XML.
- **Federated process steps implemented since P6-S9** (see "Federation" above) — open limitations of this foundation: no enforcement of declared `supported_process_types`/`supported_document_types` on the hub side, ~~no retry queue for a temporarily unreachable target (immediate `delivery_failed`)~~ — **closed via [ADR 0081](../adr/0081-federation-hub-handover-retry-backoff-pending-retry.md)** (`federation-hub-service`: `pending_retry` status, attempt/backoff tracking, a standalone retry poll loop, `POST /handovers/{id}/retry`), process type mapping on the receiver side is purely configuration-based (no automatic catalog matching between installations), exactly one incoming handover assumed per locally started instance (`get_inbound_federation_task_for_instance`). **Closed since P13-S4 (ADR 0039)**: installation→hub authentication is now signature-based instead of a copyable API key, incl. rotation (`POST /federation/rotate-key`); still open: no monitoring hookup for repeatedly failing signature checks at the hub, no enforced rotation cadence.
- **Import validation is purely structural** (SpiffWorkflow can parse the file, process ID resolvable) — the deeper validation described in 7.1 against object types/folder targets/instance targets available in the system requires task types that don't yet exist in this foundation (e.g. a "create document" task type).
- **`business_key` is an unvalidated opaque reference** — no check against the Document Service whether a given `document_id` actually exists. P66-S2 briefly closed this, but the validation broke case-service's own real case-creation flow unconditionally (the `Case` row doesn't exist yet at the moment `POST /instances` is called with `business_key=case_id`) — reverted in P68-S1, see [ADR 0200](../adr/0200-p66s2-business-key-validation-regression-correction.md). Genuinely open again, same as before P66-S2 — closing it for real would need either a materially larger test-infrastructure change (case-service's own tests run in-process, so a live workflow-service container can never resolve a business_key against them during a test run) or a trusted-caller bypass mechanism, judged disproportionate to the validation's own (data-quality-only) value.
- ~~**No rollback to an older version as the new "newest" version** — an old version remains openable/startable, re-"promoting" it to the front would need a manual re-upload of its `bpmn_xml`, no own endpoint (since P6-S8, see ADR 0027).~~ — **closed at P25-S2**: `POST /process-definitions/{id}/restore` creates a brand-new, now-current version from any historical version. ~~Only `process-designer`'s own UI wiring is still missing (no restore button in that app), a separate, narrower frontend gap — see `docs/services/process-designer.md`.~~ — **UI wiring closed in P71-S3**, see `docs/services/process-designer.md`. Found and struck during Phase 65+'s gap-analysis round.
- ~~No race condition lock for version assignment (no `SELECT ... FOR UPDATE`) — a real parallel conflict of two simultaneous save attempts under the same name fails unhandled at the `(name, version)` unique constraint (`500`), the same deliberate simplification as with document-service's version number assignment.~~ — **fixed in P25-S1** ([ADR 0096](../adr/0096-workflow-definition-version-race-advisory-lock.md), see "Versioning" above): a transaction-bound Postgres advisory lock on `name` serializes concurrent save attempts of the same family, instead of a `SELECT ... FOR UPDATE` counter row (which doesn't exist here unlike with `object-type-service`/`case-service`). ~~Still open: `create_dmn_definition`'s `DuplicateDecisionIdError` check against OTHER families (cross-family, not the version-assignment race condition WITHIN a family fixed here) has its own, analogous race condition, deliberately not fixed here as well, see ADR 0096 "Consequences".~~ — **closed in Phase 44 Session 4**: a THIRD advisory-lock namespace, keyed on the DMN's own extracted `decision_id` (not `name`), taken right before the cross-family check — two concurrent first-time creations of different families whose `dmn_xml` extracts the same `decision_id` now genuinely serialize against each other (`repository._DMN_DECISION_ID_LOCK_NAMESPACE`), where before they raced independently since each only locked on its OWN `name`.
- **No retroactive check at task level when deleting a process definition** — only the existence of any instance is checked, not whether it is actually still running.
- ~~**DMN (P14-S4)**: `DELETE /dmn-definitions/{id}` does not check whether a BPMN process definition still references it via `camunda:decisionRef`~~ — **closed in P64-S1** ([ADR 0193](../adr/0193-cross-service-reference-validation.md)): now checks and blocks with `409` when the version being deleted is the latest of its family and still referenced, see "DMN 1.3 decision tables" above. Every BPMN parse still always loads ALL newest DMN definitions (no static analysis of which `decisionRef`s a specific file actually needs) — to be revisited with very many DMN families and correspondingly more parse time, uncritical for a reference implementation. Evaluation is SpiffWorkflow's own simplified expression semantics, not a full OMG FEEL implementation (e.g. no FEEL-native date/list functions beyond what the underlying Python expression already offers).
- **Business calendars (P14-S5, ADR 0042)**: `DELETE /business-calendars/{id}` does not check whether a BPMN file still references the calendar name via `business_days(n, "...")` — such an instance only fails with an `UnknownBusinessCalendarError` when it reaches the affected timer task. Only a single global timezone (UTC) for weekday calculation, no installation-specific timezone. No prebuilt calendar templates (e.g. German holidays) — the generic mechanism this was reserved for (config-package export/import of the `business_calendars` category, verified against `config-service`) shipped at **P14-S5**, but no actual German-holiday (or other) template content was ever authored/seeded through it. Corrected during Phase 57 Session 1: this is not "closed," the "reserved for Phase 17" framing was simply imprecise about which session built the mechanism — genuinely still open for the template content itself.
- ~~Delegation (4.4a, P14-S11) only checks the process scope of a delegation~~ — **fixed in Post-Roadmap Phase 32 Session 2** ([ADR 0131](../adr/0131-delegation-scope-resolution-case-then-document.md)): `scope_object_type_ids`/`scope_folder_resource_ids` are now also resolved and checked, via `_resolve_business_key_scope()`. A regular, non-delegated completion remains fully ungated — the delegation check only applies when `on_behalf_of_principal_id` is explicitly set. ~~`scope_folder_resource_ids` still has no real caller in practice (no process type sets a document-keyed `business_key`), a limitation of this codebase's process types, not of the resolution logic itself.~~ — already false when written: office-addin/libreoffice-addin's "start workflow from this document" feature is a real, document-keyed `business_key` caller, confirmed during P66-S2 ([ADR 0195](../adr/0195-workflow-service-business-key-validation-and-reassign-authorization.md)). **A fourth dimension, `scope_case_resource_ids`, added in Post-Roadmap Phase 39 Session 4** ([ADR 0154](../adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md)) - `_resolve_business_key_scope()` returns it directly (a resolved case's own `id` IS its `resource_id`, ADR 0144, no extra field needed) - the org-hierarchy-grant endpoint now uses it to narrow grants onto the specific case, not just the process-definition family (closes ADR 0121's own named gap).

### Signing authority (P109-S3, [ADR 0293](../adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md) Decision 2)

- **When:** closing `schlusszeichnen` (`zeichnen`) as `gezeichnet` or `billigen` as `gebilligt` - through
  `…/route/steps/{id}/close` or a plain task completion - asks permission-service for the circulation
  folder's document types (`[None]` without documents).
- **Outcome of the check:**
  - on behalf of someone (`on_behalf_of_principal_id`, a real delegation, the step must be theirs):
    they must be authorised, and the step is recorded as `i.V.` for them;
  - else the actor by a rule: `i.A.`;
  - else an authorised person the actor stands in for (an active delegation covering the circulation):
    `i.V.` for them;
  - else `403`, naming the types and a Vorbehalt;
  - no rule for the types: nothing checked or recorded;
  - refusals (`zurueckgegeben`, `nicht_gebilligt`) need no authority;
  - permission-service unreachable: `503`.
- **Recorded:** `circulation_step.signing_basis`, `.acting_for` (migration `workflow-0003`).
- **Zeichnungsvorbehalt:** `POST /instances/{id}/route/reserve {reason, expected_version}` - a supervisor
  of the initiator (or an active superuser):
  - takes the Schlusszeichnung: open Schlusszeichnung steps of others are struck (a current one
    recalled), and one for them takes the first one's place, or is appended;
  - event `workflow.instance.modified` with `route_reserve`;
  - their own authority is checked when they sign.
- **Deputies:** `GET /tasks?eligible=me` includes the tasks of whoever the caller stands in for (self-
  service delegations; the person, their groups and roles) with `deputy_for` - the value for
  `on_behalf_of_principal_id`.
- **Tests:** `test_signing_authority.py` (6).

### Route presets and signatures per document (P109-S4b, [ADR 0293](../adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md) Decision 3)

- **Presets** (table `route_preset`, no migration step - `create_all` adds it): a named route an
  initiator starts from. Steps are route entries whose person or group may stay empty.
  - `GET /route-presets` (`workflow.write`, everyone who may start a circulation);
  - `PUT /route-presets/{name}` creates or replaces, `DELETE /route-presets/{name}`
    (`admin.object_config`, like process definitions); events `workflow.route_preset.saved|deleted`.
  - Travels as the config category `route_presets`; the eGov package ships three.
- **`GET /route-signatures?document_id=`** (services only): every closed step whose `versions_seen`
  names the document, oldest first, with the version seen - for the Zeichnungsleiste page of the PDF
  export (document-service) and the archive copy (archival-service).
- **Tests:** `test_route_presets.py` (3).

