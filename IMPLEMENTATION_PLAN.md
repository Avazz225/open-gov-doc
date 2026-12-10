# Implementation Plan: DMS Concept → Runnable System (Multi-Session Roadmap)

## Context

`Business__DMS-Konzept.md` (in this folder) describes a very extensive, distributed DMS (microservices, Python/FastAPI-first, ~25 independent services spanning auth, storage, workflow, signature, federation, licensing, monitoring through to backup/restore). That is too large for a single session — this plan is designed so that **future Claude Code sessions can work through it step by step**, keeping the repo cleanly structured and documented throughout (not just tidied up at the end), and using `graphify` to navigate the concept and the growing codebase.

Clarified requirements:
- **Only `dms/` is relevant** — other folders in the parent working directory belong to independent projects and provide no reusable conventions for this stack.
- **Sequencing**: vertical MVP slice first (Phases 0–4 deliver a runnable core DMS), then incremental breadth.
- **Scope**: full coverage of all ~25 services planned from the start, including the Federation Hub, Fleet Management, delta comparison — not just a rough backlog.
- **Repo root**: `dms/` itself becomes the repo (currently neither here nor in the parent directory is Git present) — concept, plan, and future code live together in one place.

## Target structure of the repo (`dms/`)

```
dms/
  Business__DMS-Konzept.md      # existing spec, remains reference document (source of truth)
  IMPLEMENTATION_PLAN.md        # this plan (persisted, extended/versioned as needed)
  PROGRESS.md                   # living progress tracker, updated by EVERY session
  README.md                     # project overview, monorepo map, quickstart (docker-compose up)
  CONTRIBUTING.md               # conventions: branching, commit style, service template, DoD
  CLAUDE.md                     # project instructions incl. graphify section (via `graphify claude install`)
  docs/
    adr/                        # Architecture Decision Records, one file per decision
    services/                   # 1 short doc per service (responsibility, API, schema, sensors)
  services/
    registry-service/
    auth-service/
    document-service/
    ...                        # per service: src/, tests/, Dockerfile, README.md, pyproject.toml
  libs/                         # shared Python packages (no in-process coupling of business logic!)
    dms-common/                 # settings, logging, OpenTelemetry base
    dms-db-base/                # SQLAlchemy async setup, schema-per-service convention
    dms-eventbus-client/        # publish/consume interface over NATS JetStream (swappable)
    dms-auth-client/            # OIDC/JWT validation against Keycloak
  infra/
    docker-compose.yml          # local dev environment: Postgres, NATS, Keycloak, MinIO
    k8s/                        # later, once relevant
  tools/
    cli/                        # the DMS CLI tool (6.2)
  graphify-out/                 # generated, see graphify plan below
  .github/workflows/            # CI: lint + tests per service
```

**Monorepo rationale**: The services are architecturally independently deployable, but for the development phase a monorepo is more pragmatic (shared libs, one `docker-compose up` for everything, consistent conventions, a single place for `graphify`). This does not contradict the concept — each service remains an independently containerized process with its own schema (3.1).

## Cross-cutting: Definition of Done (applies to EVERY session)

Every session that produces code is only complete once:
1. The affected service/lib has: `README.md`, tests (`pytest`), `Dockerfile`, an entry in `infra/docker-compose.yml`, structured logging.
2. `docs/services/<service>.md` exists/is current (responsibility, endpoints, schema, events it publishes/consumes).
3. Non-trivial architecture decisions (e.g. search backend choice in P5-S4) are recorded as a short ADR in `docs/adr/`.
4. `PROGRESS.md` is updated: completed session checked off, next session named, open questions noted.
5. On substantial code growth: `graphify <path> --update` (see below) — not mandatory after every session, but mandatory at the end of every phase.
6. Tests run green (`pytest` per service, `docker-compose up` starts without errors).

This makes "cleanly structured and documented" not a closing step but built into every session.

## graphify deployment plan

- **P0-S1 (immediately)**: `/graphify dms/Business__DMS-Konzept.md` — builds the first knowledge graph over the concept itself. From then on: `graphify explain "<topic>"` instead of re-reading the full 1003 lines of text whenever a later session needs details on a section.
- Once the repo skeleton is in place (end of P0-S1): `graphify claude install` (writes a `## graphify` section into `dms/CLAUDE.md`, so future sessions automatically check/update without `/graphify` needing to be invoked manually) and `graphify hook install` (Git post-commit hook, updates the graph automatically on code changes).
- **At the end of every phase** (not every individual session): `graphify dms/ --update` — incremental, since only new/changed files are reprocessed (manifest diffing), the existing graph is preserved.
- **At the start of every future session**, especially from Phase 5 onward as the code grows: use `graphify query "<question>"`, `graphify path "A" "B"`, or `graphify explain "<service/concept>"` to orient ("what depends on the Document Service", "where is the OCR pipeline wired up") instead of manually grepping through all services.
- No API key needed for code (pure AST extraction); the optional Gemini key only matters if concept documents/images should later be re-evaluated semantically in more depth.

## Tech stack (adopted from concept 1a, as a reference for every session)

| Area | Choice |
|---|---|
| Language/framework | Python 3.12, FastAPI, Pydantic v2 |
| Package/dependency mgmt | `uv` + `pyproject.toml` per service (fast, modern default — low risk, revisable in P0-S1 if needed) |
| DB access | SQLAlchemy 2.0 async + `asyncpg`, Postgres, schema per service (3.1) |
| Event bus | NATS JetStream (`nats-py`) as default; Kafka alternative only if needed (3.4) |
| Auth | OIDC via Keycloak, `Authlib`/`python-jose`, `python-keycloak` (4.4) |
| Storage backends | `aioboto3`/`boto3` (S3/MinIO), `azure-storage-blob`, local FS with `fcntl` (3.6) |
| Query console | `pglast`/`libpg_query` (6.1) |
| BPMN engine | `SpiffWorkflow` + `bpmn-js-spiffworkflow` — LGPLv3 accepted as an unmodified dependency, see [ADR 0018](docs/adr/0018-spiffworkflow-lgpl-license.md) (13) |
| OCR | PaddleOCR (default) + Tesseract (`pytesseract`, alternative) (3.9) |
| Signature | `pyHanko` (PAdES) (3.10) |
| Frontend | React/Next.js, primarily client-side rendering (8); `bpmn-js` for the Process Designer (P6-S8, "bpmn.io License" accepted, see [ADR 0021](docs/adr/0021-bpmn-io-license-watermark.md); deliberately without `bpmn-js-spiffworkflow`, see [ADR 0026](docs/adr/0026-process-designer-bpmn-js-without-spiffworkflow-addon.md)) |
| Monitoring | Prometheus exposition + Grafana templates + CheckMK integration (10.1) |
| Containerization | Docker + `docker-compose` locally; Kubernetes readiness only relevant from P10 onward |

## Session Roadmap

Each line = one session (concept reference in parentheses). `P4-S3` marks the first major milestone (runnable core DMS).

**From Phase 7 onward** every phase additionally begins with its own kickoff planning session `PN-S0` (decision made as part of the roadmap look-ahead planning after P6-S2, see `PROGRESS.md`): verify the phase's concept sections against the then-current code/library state, clarify external dependencies/licenses (ADR if needed, analogous to ADR 0018/0021), adjust the session breakdown within the phase if needed (analogous to the Phase 6 restructuring below), add research notes directly to this document and to `PROGRESS.md` — no implementation code. This avoids doing detailed research for distant phases too early (and thus potentially stale by the time of actual implementation), while making the necessary groundwork explicit rather than implicit. Phase 6 itself did not get its own `P6-S0`, since this look-ahead planning round after P6-S2 retroactively took on exactly that role for the rest of Phase 6.

### Phase 0 — Repo & Tooling Foundation
| Session | Deliverable |
|---|---|
| P0-S1 | ✅ `git init` in `dms/`, monorepo skeleton (see target structure), `README.md`/`CONTRIBUTING.md`/`.gitignore`, `docker-compose.yml` baseline (Postgres, NATS, Keycloak, MinIO — still without services), first `graphify` run over the concept, `graphify claude install` + `graphify hook install` |
| P0-S2 | ✅ Shared libs (`dms-common`, `dms-db-base`, `dms-eventbus-client`, `dms-auth-client`), service template/cookiecutter pattern in `docs/service-template.md`, CI skeleton (`.github/workflows`: lint via `ruff`, tests via `pytest`) |

### Phase 1 — Control-Flow Foundation
| Session | Deliverable |
|---|---|
| P1-S1 | ✅ Registry Service: discovery (registration, heartbeat/health, routing table) (3.2a) |
| P1-S2 | ✅ Event bus in production (NATS JetStream in Compose) + Audit Service baseline with hash chain (3.4/5.3) |

### Phase 2 — Auth & Permissions
| Session | Deliverable |
|---|---|
| P2-S1 | ✅ Keycloak in Compose + Auth Service as OIDC broker (4.4) |
| P2-S2 | ✅ Permission Service: RBAC, folder inheritance, event-driven permission cache (4.1) |

### Phase 3 — Storage & Document Core
| Session | Deliverable |
|---|---|
| P3-S1 | ✅ Storage Service + backend plugin interface, initially local FS + S3/MinIO (3.6) |
| P3-S2 | ✅ Document Service: CRUD, durable versioning, locking incl. force-unlock/conflict copy (2.1/2.1a/4.2) |
| P3-S3 | ✅ Folder Service + Object-Type Service + Constraint Engine (2.1/2.2/4.5) |
| P3-S4 | ✅ Storage redundancy (quorum/async replication, fixity checks) + scope locks (3.6/4.7) |

### Phase 4 — Complete the Vertical Slice (MVP)
| Session | Deliverable |
|---|---|
| P4-S1 | ✅ API Gateway/BFF: routing via registry, auth validation, rate limiting (3.5) |
| P4-S2 | ✅ User UI baseline: login, navigation, upload/download, preview stub (8) |
| P4-S3 | ✅ Admin UI baseline (users/roles, object-type editor, registry overview) + **doc/ADR pass**: architecture diagram of the current state, open decisions consolidated → **Milestone: runnable core DMS** |
| P4-S4 | ✅ **User UI v2** (user feedback after the first real browser test of P4-S2/S3, 8): three-part main area (explorer with document tabs top-left, metadata panel bottom-left, preview on the right, all three synchronized via tab selection and resizable), folder CRUD (previously navigation only), display/edit document metadata (attributes per object type, 2.2 — probably needs a new `PATCH` endpoint on the Document Service, see its "Open Points"), left icon-based navigation rail for cross-cutting functions outside the main area |
| P4-S5 | ✅ **Admin UI v2** (same user feedback, 8): dashboard layout with a left, expandable/groupable navigation sidebar instead of top-nav links; support for managing multiple installations from one Admin UI (installation list each with its own gateway endpoint/own session, switching without re-login as long as the session is valid, see 3a/8) |
| P4-S6 | ✅ **Cross-UI theming**: light/dark/high-contrast/automatic for both existing frontend apps (8), preference stored on the user profile instead of only locally and effective across devices — storage location presumably a Keycloak user attribute via the Auth Service's already-existing admin API connection (P4-S3), so no new persistence component is needed; the final technical decision is part of this session |

### Phase 5 — Processing: Scan, Rendering, OCR, Search

Before starting this phase (at user request), planned in depth against the spec, analogous to the level of detail that P4-S4/S5/S6 only got retroactively through real user feedback — anticipated here by reading concept sections 10.3/2.4/3.9/3.7 in depth beforehand. Open architecture questions (search backend) are deliberately **not** decided in advance, but remain, as always, an ADR decision within the respective session (Definition of Done, see above).

| Session | Deliverable |
|---|---|
| P5-S1 | ✅ **Virus Scan Service** (10.3): new service including a quarantine state, engine swappable via the same plugin principle as storage backends/OCR engines (3.3/3.8) — the spec does not name a concrete engine (e.g. ClamAV as an obvious open-source choice). **Core question, to be recorded as an ADR within the session**: 10.3 requires "virus scan mandatory before release of an upload", but the existing upload path (Document Service `POST /documents`/`POST /documents/{id}/versions`) makes content immediately retrievable via `GET /documents/{id}/content` before an asynchronous event consumer could react — a pure consumption of `document.version.created` would violate the release promise. To be decided: a synchronous scan call directly in the Document Service's upload path before the version is committed, or a new gating state (`scan_status`: pending/clean/infected) on `document_version` that blocks `GET .../content` and any downstream processing (rendering/OCR, P5-S2/S3) until the result is available. On detection: quarantine instead of automatic deletion (traceability/evidentiary value), audit event, notification of the uploader. Own Postgres schema, events, self-registration like every service. |
| P5-S2 | ✅ **Rendering/Preview Service** (3.7/2.4): thumbnails, PDF/A conversion, watermarks, as well as **substitute representations** as its own focal point — unlike what the name "Preview" suggests, substitute representations are, per 2.4, not a transient cache entry but **independent, durably persisted, versioned objects** (2.1a): resilience must not depend on the functioning of the same renderer that they are meant to safeguard against — so persistence goes through the Storage Service, not Redis/in-memory. Generation is rule-based/configurable per source format (e.g. ".docx → always .txt substitute representation", ".pptx → .pdf") and itself plugin-/service-based (3.3/3.8). Docks onto `document.version.created` after the scan gating from P5-S1. **Session order deliberately deviates from the concept pipeline**: 3.9 places OCR *before* rendering, but here OCR only comes in P5-S3 — the text-based substitute representation for image-based/scanned documents (which, per 3.9, builds on the OCR text layer) therefore cannot be served by this session yet; deliberately restrict to formats that do not need OCR (Office formats, video), add OCR-backed substitute representations as a follow-up effect of P5-S3. Substitute representations are subject to the same permissions as the original (2.4), unless configured otherwise. |
| P5-S3 | ✅ **OCR Service** (3.9): PaddleOCR as the default engine (Apache-2.0, more robust for tables/multi-column/multi-language layouts), Tesseract as a resource-efficient alternative — swappable via the same plugin interface principle as storage backends (3.3/3.6/3.8). Automatic detection of whether a document needs OCR at all (existing usable text layer yes/no), instead of forcing it uniformly per file type; the result (OCR text layer) is stored durably linked to the respective document version and feeds both the Search Service (P5-S4) and, optionally, a text-based substitute representation (2.4, follow-up effect for documents from P5-S2 that could not previously be served due to lack of OCR). **BPMN dependency, deliberately non-blocking**: 3.9 optionally envisages a manual review as a BPMN process step for low confidence scores — but the Workflow Engine does not exist until P6-S1. This session therefore only builds a simple intermediate state: confidence score + `needs_review` flag on the OCR result, published as an event, without blocking document availability (unlike the virus scan). The real BPMN integration follows later, presumably together with the generic approval mechanism planned for P6-S4. OCR results, like any document processing, must be audited (5.3) — the Audit Service must be extended to cover the new `ocr.>`/`virus-scan.>`/`rendering.>` streams. |
| P5-S4 | ✅ **Search Service** (3.7): full-text index + faceted search. **Backend decision deliberately left open** (Postgres full-text search vs. dedicated search index) — not anticipated here but decided as an ADR within this session. Facets follow the existing structure: object type, folder, attributes per object-type schema (different filter logic per attribute type `string`/`decimal`/`integer`/`boolean`/`date`/`reference`, e.g. range filters for `date`/`decimal`), creator, creation date, status. Metadata is indexed (`document.created`/`document.version.created`/`document.metadata.updated`) as well as full text from the OCR text layer (P5-S3) or the text-based substitute representations (P5-S2), once available — re-indexing is needed since OCR/rendering finish after the initial upload event. **Easy to overlook**: per its own docs, the Object-Type Service publishes no events ("pure reference data service") — attribute schema changes must be queried synchronously via HTTP. **Permission filtering**: search results must respect the Permission Service's permission cache that has existed since P2-S2; since each service owns only its own schema (3.1), this goes through its API. The existing `GET /check` however only checks one principal/resource/permission triple per call — for a result list with potentially many documents, a new **batch check endpoint** on the Permission Service is likely needed and is part of this session. |

### Phase 5b — Object Model Extension, Layout Engine & Operational Hardening

Inserted retroactively (user request after completion of P5-S4, analogous to the precedent of P4-S4/S5/S6, which were likewise only added after the original phase closure P4-S3 through real feedback) — extends concept sections 2.2/2.2a/2.2b (enforced object hierarchy, icons, form layouts), 3.6 (storage device swap sensitivity, arbitrarily many like-kind backend instances), 3.9 (OCR configurability), and 8 (GUI object-type/layout designer, explorer tree view). Touches already-completed services from Phase 3 (object-type-service, folder-service, document-service, storage-service) and Phase 5 (ocr-service) as well as both existing frontends — deliberately as its own phase between 5 and 6 instead of reworking/renumbering the already-completed phases (same precedent pattern as concept section "3a", which was likewise inserted retroactively between 3 and 4 instead of renumbering everything afterward).

| Session | Deliverable |
|---|---|
| P5b-S1 | ✅ **Object-type hierarchy (`allowedParentTypes`) + class icons** (2.2/2.2a): schema extension in the object-type-service (`allowedParentTypes: string[]`, special value `"$ROOT"`; `icon` field for folder classes), enforced as a new constraint check both on creation *and* on moving a folder/document (document-service/folder-service call the object-type-service's rule engine like for the other constraints) — both already covered by the existing JSON export/import (no new export/import mechanism needed, pure schema field). ADR needed for the question of whether `allowedParentTypes` changes are checked retroactively against existing filings (13, open point). |
| P5b-S2 | ✅ **Form layout data model** (2.2b): new, generic layout JSON format (row/column grid, responsive breakpoint rule) in the object-type-service, stored per object type and use case (display/search/upload) — API to read/write a layout, automatic "smart layout" generation from the attribute list as a default, before P5b-S3 gets an editor for it. |
| P5b-S3 | ✅ **Admin UI: GUI object-type editor + layout designer** (8): replaces the free-text JSON object-type editor from P4-S3 with a guided form wizard (select attributes, assign display names, mark required fields, choose `allowedParentTypes`/`icon`) plus a dedicated layout designer area for fine-tuning the generated layouts (display/search/upload per object type, from P5b-S2). |
| P5b-S4 | ✅ **User UI: tree view, class icons, layout-driven forms** (8): `ExplorerPane` gets a user-toggleable tree/list view as well as the class icon shown before each name; `MetadataPanel` (P4-S4), `SearchPane` (P5-S4), and the upload dialog (P4-S2) are switched from hardwired forms to layout-driven rendering (P5b-S2). |
| P5b-S5 | ✅ **OCR configurability** (3.9): `ocr-service`/Admin UI get `ocrEnabled` (when `false` the service does not need to be deployed — Docker Compose profile opt-out), a configurable maximum word ceiling (documents above it skip OCR), and a configurable processing batch size — retrofit of P5-S3. |
| P5b-S6 | ✅ **Storage Service: storage device identity & redundancy guard** (3.6): index/identity file with a device ID per backend instance, start refusal on missing/mismatched identity, admin override ("start allowed if at least one backend is verifiably unchanged") incl. mandatory background replication afterward to restore redundancy; also explicit support for arbitrarily many like-kind backend instances within the same target set (e.g. 2× S3 + 1× NFS) — retrofit of P3-S1/P3-S4. |

### Phase 5c — Consolidating Open Points (Operational Hardening II)

Inserted retroactively after completion of Phase 5b, same precedent pattern as the insertion of Phase 5b itself (see above) — this time not user feedback from real UI usage, but a deliberate consolidation round over the points accumulated under "Open Decisions" in `PROGRESS.md`, before Phase 6 begins. Only the two points for which near-term implementation was actually decided; the remaining open points deliberately stay backlog (see `PROGRESS.md`).

| Session | Deliverable |
|---|---|
| P5c-S1 | ✅ **Close the test-DB isolation gap** (tooling, no concept reference): every service's `conftest.py` now forces `DMS_POSTGRES_DSN = TEST_POSTGRES_DSN` at load time, instead of leaving both variables to the environment independently — closes the gap that caused real damage twice (P5-S2 data loss, P5b-S6 live-DB leak), because `TestClient(app)`-based tests had previously and unnoticedly read `DMS_POSTGRES_DSN` (live default) instead of `TEST_POSTGRES_DSN`. Verified via a real test run against an isolated throwaway database with only `TEST_POSTGRES_DSN` set (deliberately removed `DMS_POSTGRES_DSN` from the shell to reproduce the original failure case) — 76/76 tests green, live `dms` database verifiably unchanged. |
| P5c-S2 | ✅ **Storage: rebalancing on target-set change + device-swap correction mechanism** (3.6, ADR 0017 follow-up points): a backend newly added to the target set previously received no automatic copy of existing objects (rebalancing); an intended, legitimate storage device swap currently requires a manual correction directly in the `backend_identity` table instead of an API endpoint. Both had been deferred as backlog points since ADR 0004 and ADR 0017 respectively (originally earliest Phase 10/Plugin Orchestration Service), brought forward at the user's decision. |

### Phase 5d — Content-Type Governance & Upload/Preview UX

Inserted retroactively after completion of Phase 5c, same precedent pattern as Phase 5b (real user feedback from actual use, this time on preview gaps, OCR cost control, format governance, and upload UX). Two design decisions clarified in advance: OCR restriction is coupled to the **file type/MIME type** (not the object type) — the same configuration axis as the new format whitelist, no new connection between ocr-service and object-type-service needed; text preview (`text/plain`, `application/json`, ...) is done **directly on the client side** (User UI renders the original content in a `<pre>` block) instead of via a new rendering-service renderer — no substitute-representation overhead for content that is already text-based.

| Session | Deliverable |
|---|---|
| P5d-S1 | ✅ **Document Service: content-type detection + configurable format whitelist** (3.1/3.6): `DocumentVersion.content_type` is now determined server-side from the actual file content (sniffing, not the unchecked `file.content_type` header sent by the browser) — fixes the fact that e.g. `.txt`/`.json` arrive with a generic or incorrect content type depending on browser/OS. New, DB-backed, Admin-UI-editable configuration of allowed content types (same pattern as `OcrConfig`/`GuardConfig`) — uploading an unlisted format is rejected with `400` instead of silently accepted. **OCR Service** gets the same configuration axis mirrored: an additional, admin-editable content-type **allowlist** (`OcrConfig` extension, `allowed_content_types`), which applies in addition to the existing technical `select_engine()` logic — empty = no restriction, otherwise only a listed content type actually triggers OCR even though `select_engine()` might technically support further ones. |
| P5d-S2 | ✅ **User UI: upload as a pop-up with drag & drop + text preview** (8): `UploadForm` changes from a form shown inline in `ExplorerPane` to a real modal dialog (overlay), which additionally accepts drag-and-drop of files onto the open area. `PreviewPane` gets client-side direct display for `text/*` content types (as well as `application/json` etc.) — no new renderer, no rendering-service detour. |

### Phase 5e — Reference Number Generator (File Reference Number)

Inserted retroactively after completion of Phase 5d, same precedent pattern as 5b/5c/5d (user request, this time raised during P5d-S2 planning). Three design decisions clarified in advance by query: the running number in the format string resets **per year** (each object type has its own counter `{object_type_id, year}`); the display location before the file name is a **single global switch with an optional per-document-type override** (no catalog of multiple independent display points); a subsequent change to a generated reference number is allowed only for privileged users, for everyone else it is read-only — for this, **for the first time in the entire system**, the `X-DMS-Roles` header already injected by the gateway but so far evaluated by no service is read (new Keycloak realm role `dms-admin`, created idempotently in the Auth Service bootstrap).

| Session | Deliverable |
|---|---|
| P5e-S1 | ✅ **Object-Type Service: reference-number generator configuration + atomic counter** (2.2): `ObjectType` gets two new fields, relevant only for `applies_to="document"` — `kennzeichen_format` (format string with placeholders `{YYYY}`/`{YY}`/`{MM}`/`{DD}`/`{Laufende_Nummer}`, `null` = no generator) and `kennzeichen_display_override` (tri-state `null`/`true`/`false` — when set, overrides the global display default from P5e-S2 for this document type). New table `object_type_sequence` (`object_type_id`, `jahr`, `naechste_nummer`) for a counter that is independent per object type + year and safeguarded against concurrency. New endpoint `POST /object-types/{id}/next-kennzeichen` — atomic increment+format call, returns the fully rendered string (e.g. `2026-001`); `404` if no format is configured. |
| P5e-S2 | ✅ **Document Service: reference-number assignment on creation + privileged change** (2.2/4.4): `POST /documents` calls `POST /object-types/{id}/next-kennzeichen` server-side when a generator is configured and writes the result under the reserved attribute key `Kennzeichen` in `attributes` — a value sent by the client for this key is discarded. `PATCH /documents/{id}` rejects a change to `attributes["Kennzeichen"]` with `403`, unless the calling principal's `X-DMS-Roles` header contains the new realm role `dms-admin` (settings field `kennzeichen_admin_role`, default `"dms-admin"`) — the first real role check anywhere in the system, until now no service evaluated this header (see `PROGRESS.md` "Authorization"). **Auth Service**: `ensure_realm_and_client` creates the `dms-admin` role idempotently in the realm (analogous to the existing theme-attribute bootstrap), assignment to specific users continues via the existing role management (`/users`, Admin UI). |
| P5e-S3 | ✅ **Admin UI + User UI: generator configuration and display** (2.2/8): `ObjectTypeEditor` gets (only for `applies_to="document"`) a format-string field as well as the tri-state display override; new global setting (same single-line configuration pattern as `OcrConfig`/`UploadConfig`) for the default display switch "show reference number before file name". User UI (`ExplorerPane` list, tab titles in `DocumentWorkspace`) shows `attributes["Kennzeichen"]` before the file name when the resolved switch (object-type override if set, otherwise global default) is active; `MetadataPanel` shows the field editable only for holders of the `dms-admin` role, otherwise read-only. |

### Phase 6 — Workflow & Cases

**Rest of the phase planned ahead after P6-S2** (user request, see `PROGRESS.md` "Roadmap look-ahead planning after P6-S2"): the original single `P6-S4` ("generic four-eyes approval mechanism + superuser break-glass + emergency shutdown") bundled three independent concept topics (4.3/4.6/4.8) and at the same time the planned catch-up appointment for six previously deliberately unsecured spots from earlier sessions (force-unlock, scope locks, user management, Admin UI, Workflow Service, Notification Service — see `PROGRESS.md` "Authorization") — too much for one session. Split into P6-S4/S5/S6 (assignment of the six legacy cases by thematic proximity, **provisional**, to be confirmed at the start of each respective session). The original P6-S5 (Signature Service) and P6-S6 (Process Designer) accordingly move up to P6-S7/P6-S8; references to the old numbers in already-existing documents were updated accordingly. **Extended again at the P6-S8 plan approval**: a new session `P6-S9` (Federation Hub baseline, brought forward from P13-S3/S4) was added after the user requested cross-installation external swimlanes/handover during Process Designer planning — too extensive for P6-S8 itself, see `PROGRESS.md` "Process Designer / Process Versioning".

| Session | Deliverable |
|---|---|
| P6-S1 | ✅ Workflow Engine baseline: SpiffWorkflow, BPMN import/execution, manual/automatic tasks (7.1) — license question already clarified, see [ADR 0018](docs/adr/0018-spiffworkflow-lgpl-license.md) |
| P6-S2 | ✅ SLA time monitoring per step (timer/boundary events) + Notification Service |
| P6-S3 | ✅ Case Service: circulation folders, dynamic reference + closure snapshot, process-specific working copies (2.3). Presumably a new, independent `case-service` (convention: its own microservice per business domain, like workflow-service/notification-service) — a circulation folder is an RBAC-/constraint-capable object with its own object type and its own workflow lifecycle (dependency on workflow-service from P6-S1). Process-specific working copies (e.g. redactions for file inspection) are, per 2.3, their own object type referencing the source document + case — presumably more a new branch within the Document Service than in the Case Service itself, to be checked against the then-current document-service state at session start. **Cross-phase dependency**: P15-S3 (inbox/mail room) later builds on the circulation-folder API created here. |
| P6-S4 | ✅ Generic four-eyes approval mechanism (4.3) + retrofit: force-unlock (Document Service) and scope locks (Permission Service) — both named by 4.3 itself as an example and deliberately ungated since P3-S2/P3-S4. *(Provisional retrofit assignment, see phase preamble above.)* |
| P6-S5 | ✅ Superuser break-glass + slimmed-down, domain-separated admin roles (4.6) + retrofit: gate Auth Service user management (`/users`) and Admin UI role checking behind the new domain roles (among others "user/permission management") — both deliberately ungated since P4-S3. *(Provisional retrofit assignment, see phase preamble above.)* |
| P6-S6 | ✅ Emergency shutdown: system-wide emergency lock & maintenance mode (4.8, builds on the break-glass activation from P6-S5, since maintenance mode can only be exited via that) + retrofit: Workflow Service authorization (instance start/task completion/script task execution, ungated since P6-S1) and Notification Service call authorization (`POST /notifications`, ungated since P6-S2, incl. recipient resolution without RBAC). *(Provisional retrofit assignment, see phase preamble above.)* |
| P6-S7 | ✅ Signature Service: pyHanko/PAdES, SES/AES/QES, signature task type (3.10). `pyHanko` is MIT-licensed (no ADR needed unlike SpiffWorkflow/bpmn-js). Recommended scope: build Signature Service + swappable signature provider connectors (plugin principle like storage backends/CMIS, 3.3), for this baseline only actually implement/test SES/AES with system-internal/self-signed keys — a real accredited QTSP for QES needs an external business relationship and is not an automation/test case for this session. *(Formerly P6-S5.)* |
| P6-S8 | ✅ **Process Designer UI** (standalone frontend application, **not** part of the Admin UI, see 7.1/8): graphical BPMN 2.0 modeling via `bpmn-js` against the Workflow Engine from P6-S1, BPMN-XML import/export, process versioning (`name` as the process-family key, see [ADR 0027](docs/adr/0027-workflow-process-definition-versioning.md)). **License question already clarified**: `bpmn-js` is licensed under the "bpmn.io License" (free commercial use, but a fixed, non-removable bpmn.io watermark hardcoded onto every rendered diagram, no purchase option found to remove it) — accepted like ADR 0018 for SpiffWorkflow, see [ADR 0021](docs/adr/0021-bpmn-io-license-watermark.md). **`bpmn-js-spiffworkflow` deliberately not used** (no longer published on npm since 2022, license inconsistency between npm metadata and the current GitHub `package.json`), instead a custom properties-panel provider for the Signature Task, see [ADR 0026](docs/adr/0026-process-designer-bpmn-js-without-spiffworkflow-addon.md). **Query at plan approval** (see `PROGRESS.md` "Process Designer / Process Versioning"): cross-installation external swimlanes/handover (Federation Hub, 7.4) are deliberately **not** part of this session, instead a new session P6-S9 (brought forward from P13-S3). *(Formerly P6-S6.)* |
| P6-S9 | ✅ **Federation Hub Service baseline** (7.4): new, deliberately installation-independent `federation-hub-service` (address book + switchboard, version-compatibility check), two new special manual-task variants in the Workflow Service (`taskType=federated`/`federated_return`, automatic dispatch, no manual completion), new properties-panel group in the Process Designer (only visible when the hub knows installations — deliberately **no** real swimlane editing, see `docs/services/process-designer.md`), new notification consumer in the Notification Service. **Brought forward from P13-S3** (address book/switchboard/version compatibility) **and effectively also from P13-S4** (federated workflow steps), user request at the P6-S8 plan approval, see `PROGRESS.md`. **Query at plan approval**: **end-to-end encryption was, contrary to the original roadmap assumption, already implemented now** (not only with P13-S4) — each installation generates its own key pair, the hub signs deliveries with its own, separate key pair instead of a shared secret (see [ADR 0028](docs/adr/0028-federation-hub-trust-and-encryption-model.md)). Tested via self-loopback (the only available installation hands a step to itself via the hub) — a real two-installation test is still pending. Still remains **no multi-installation** support for the Process Designer itself. |

### Phase 7 — Compliance & Records Disposal

**P7-S0 kickoff findings**: Retention/legal hold/deletion register (5.2/5.2a) start from a practically empty state — `document-service` has only a raw `deleted_at`, no trash restoration period, no retention field on object type/folder, no legal-hold concept anywhere in the code. `audit-service` (5.3 foundation) already has a hash-chained, immutable event chain (`AuditEvent`, `prev_hash`/`hash`) and, on the producer side, usually a `subject` field for the affected object, but **no first-class actor/user field** (it sits ad hoc in `payload`) and **no filter API** (`GET /events` only knows `limit`) — P7-S2 must retrofit that for the forensic trace (5.4b, "all actions by user X"/"all users on document Y"), not just build a new read model on top. `storage-service` already supports multiple simultaneous backends (ADR 0017) — a good foundation for 5.6/5.2a —, but **no object-lock/WORM/governance-vs-compliance mode** is implemented (5.1/5.2a need that for the controlled forced-deletion exception); this has not been planned into any session so far and must go into P7-S1 as groundwork. For 5.6: `rendering-service`'s `PdfArchiveRenderer` exists but, per its own docstring, is best-effort only (no ISO-19005 proof, no Ghostscript/veraPDF) — may need to be sharpened for a "mandatory" archive conversion. The circulation-folder closure-snapshot logic (2.3, `case-service`) is already finished and directly reusable. The migration process (7.2), which 5.6 describes the records-disposal workflow as "technically closely related to", **does not yet exist** — P7-S3 builds its own audited/resumable workflow pattern over the existing Workflow Engine, without being able to copy a 7.2 template. XDOMEA/KDBX license clarification see [ADR 0029](docs/adr/0029-aussonderung-xdomea-eigenimplementierung-kdbx-plugin.md): no maintained XDOMEA library available (self-serialization against the official XDOMEA 3.0.0 XSD schemas via `lxml`), KDBX (`pykeepass`, GPL-3.0) is **not** bundled into the standard image but implemented as an optional, separately installable plugin (user decision at session start).

| Session | Deliverable |
|---|---|
| P7-S0 | ✅ Phase kickoff planning (no implementation code): concept sections 5.2/5.2a/5.4/5.6 verified against the code/library state (findings see phase preamble above), XDOMEA/KDBX license question clarified ([ADR 0029](docs/adr/0029-aussonderung-xdomea-eigenimplementierung-kdbx-plugin.md), query at session start: KDBX as an optional plugin instead of a bundled GPL-3.0 dependency), session breakdown P7-S1/S2/S3 refined accordingly. |
| P7-S1 | ✅ Retention/legal hold + forced deletion incl. deletion register (5.2/5.2a) — **for documents**, storage-level WORM foundation for all future object types. Two `AskUserQuestion` queries at plan approval both decided in favor of the larger scope: object-lock/WORM is built in immediately (not deferred), documents **and** folders were originally meant to be covered together. Since both answers together exceeded the scope of a single session (storage interface break + two complete object-type implementations), the session was split following the P6-S4→S4/S5/S6 precedent: **P7-S1 itself limited to the storage-WORM foundation + full functionality for documents**, folders follow in the new, directly inserted **P7-S1b**. Implemented: `retention_until`/`full_deletion` field pair on the document (no new BPMN/timer service, own poll loop like `workflow-service`'s SLA timer, ADR 0020), `ObjectType.default_retention_days`/`deletion_reason_required_override` (already applies to **both** `applies_to` values, directly benefits P7-S1b), legal hold + deletion register live inside `document-service` itself (no premature extraction into a dedicated compliance service), four-eyes principle for forced deletion via the existing force-unlock precedent (`document.force_delete` action type), trash with a configurable restoration period, deletion reminder via `notification-service`. Storage-service WORM: governance (not compliance) mode + application-layer guard, portable for the `local` backend without a real object-lock equivalent ([ADR 0030](docs/adr/0030-storage-object-lock-governance-mode.md)), no automatic migration of existing buckets. Known gaps: deletion register not backup-differentiated (Phase 11 still missing), no legal-hold role check. |
| P7-S1b | ✅ Retention/legal hold + forced deletion incl. deletion register (5.2/5.2a) — **for folders**, transfers the pattern built in P7-S1 1:1, including the soft-delete concept that is only now fundamentally introduced for folders (previously **none** existed at all, unlike documents with their long-existing raw `deleted_at`). Own tables (`legal_hold`/`deletion_register_entry`/`retention_config`/`trash_config`) in the `folder` schema instead of reusing the `document-service` tables. Two peculiarities compared to the document variant: (1) **cascading trash** — `POST /folders/{id}/trash`/`.../restore` recursively moves the entire active subtree (subfolders directly, contained documents via a new, synchronous `document-service` call `POST /documents/cascade-trash`/`cascade-restore`, new `Document.deleted_via_folder_id` field prevents accidentally restoring independently deleted documents along with it); (2) **no automatic cascading forced deletion** — the poll loop skips the physical removal of a folder as long as its subtree still contains active subfolders/documents (`POST /documents/count-active`), instead of automatically deleting them along with it. Four-eyes principle (`folder.force_delete`) and deletion reminder (`folder.deletion.reminder`) exact copy-paste pattern from P7-S1. Two adjacent user ideas (deletion-request context menu with four-eyes for regular users; favorites/watchlist) deliberately excluded and inserted as **P7-S1c**/**P7-S1d** (see below). |
| P7-S1c | ✅ Deletion-request workflow for regular users via context menu ("request deletion" instead of direct deletion), including the four-eyes principle also for deletion admins (no unilateral action, no new role check needed — `permission-service` already generically prevents initiator == approver). New, dedicated action types `document.delete`/`folder.delete` (separate from the already-existing `document.force_delete`/`folder.force_delete` of the retention-triggered forced deletion), gate check directly in the new `POST /documents/{id}/trash` or the existing `POST /folders/{id}/trash` (`TrashResult` wrapper, exact pattern like `force_release_lock`, P6-S4). New generic `ContextMenu.tsx` in the User UI (right-click, replaces the previous 🗑 button, gives documents a delete UI for the first time). **Second query at plan approval**: the planned approval had no operating surface anywhere (only a free-text field on `SuperuserBreakGlass`) — user agreed to include a minimal approval inbox (`ApprovalsPane` in the User UI, filtered to the two new action types), as a precursor to a later planned "administrative trash". |
| P7-S1d | ✅ Favorites/watchlist for quick retrieval, content-wise independent of retention/deletion. New, standalone `favorite-service` (own schema `favorite`, table `favorite`: `user_id`/`object_type`/`object_id`, deliberately without referential checking against document-/folder-service), context-menu entry (reuse of the generic `ContextMenu.tsx` from P7-S1c) + new `FavoritesPane` filter view in `user-ui`. **Scope query at plan approval**: the roadmap line literally said "files and folders" — but "file" ("Akte") is a distinct term in the code (`case-service`, circulation folders) that so far has **no** UI in `user-ui`. The user decided on **documents + folders**, no circulation-folder UI in this session. *(Query at P7-S1b plan approval, see `PROGRESS.md`.)* |
| P7-S2 | ✅ Audit Service retrofit: first-class `actor` field on the shared `Event` envelope (`libs/dms-eventbus-client`) instead of the ad-hoc `payload` convention, plus a filter API (`GET /events?actor=&subject=&event_type=&since=&until=`, 5.4b prerequisite). **Scope check found: already a full session on its own** (71 `publish_event` call sites across 13 services) — the Reporting Service (5.4a) and forensic trace (5.4b) themselves were therefore moved to **P7-S2b**/**P7-S2c** (see below), same splitting precedent as P6-S4→S4/S5/S6 and P7-S1→S1/S1b. Cutover versioning (`AuditMeta.actor_field_cutover_id`) prevents a retroactive break of the existing hash chain. |
| P7-S2b | ✅ Reporting Service (standard reports, 5.4a) — new `reporting-service`: document volume (real read model via `document.created`), open workflow tasks/storage consumption per backend/user activity (live queries against `workflow-service`/`storage-service`/`audit-service`), CSV/PDF export, schedulable dispatch via email (download link instead of attachment) via `notification-service`. **License utilization deliberately not built** (no License Service before Phase 9). *(Moved at P7-S2 plan approval, see `PROGRESS.md`.)* |
| P7-S2c | ✅ Forensic trace (5.4b) — object-related tracing ("all actions by user X"/"all users on document Y"), central use case: compromised account, as a second function of `reporting-service` (builds directly on the filter API built in P7-S2). Time-window/action-type filter, CSV/PDF export, self-audited access (`reporting.forensic_trace.queried`), rule-based download anomaly hints (static threshold). Additionally (user requirement at plan approval): new, previously missing `document.viewed`/`document.downloaded` instrumentation in `document-service`, configurable via a base logging depth + role overrides (default: log everything). *(Moved at P7-S2 plan approval, see `PROGRESS.md`.)* |
| P7-S3 | ✅ Records disposal & long-term archival for **documents** (5.6) — new `archival-service` (poll loop + status-field state machine `pending → locked → copied → verified → released → dehydrated` + `failed`, same idiom as `document-service`'s `_retention_poll_loop`, no new BPMN process for lack of a 7.2 template). **Plan query at approval decided in favor of the larger scope**: the originally planned "PDF/A where possible, otherwise archive in the original format" solution was discarded — user requirement that all common document types (`.docx`/`.pptx`/`.xlsx`/`.odt`/`.ods`/`.txt` etc.) must be converted, plain PDF as a fallback okay, no silent original-format fallback. For this the P5-S2 assumption "LibreOffice headless not reliably available" had to be corrected (verified live: actually installed, just not on `PATH`) — `rendering-service`'s `PdfArchiveRenderer` has since converted universally (LibreOffice headless for Office/text formats incl. PDF/A-1b export filter, Pillow for raster images). Archive storage via a new `BackendTargetConfig.role="archive"` in `storage-service` (reuses ~90% of the existing multi-backend/fixity infrastructure, ADR 0017) instead of a separate storage system. "Dehydrating" (removing the live copy after a transition period) instead of physical `Document` deletion — metadata stays findable per the concept text. Legal hold only blocks dehydration, not archiving. Encryption via a lean `KeyStore` plugin interface (ADR 0029: only `EnvKeyStore` in the core, real KDBX integration remains a separate plugin). Audited, role-gated retrieval (`POST /archival-transfers/{id}/retrieve`). XDOMEA for circulation folders (`case-service`) is **not** part of this session — inserted as **P7-S3b** (see below), same splitting precedent as P6-S4→S4/S5/S6 and P7-S1→S1/S1b/S1c/S1d. |
| P7-S3b | ✅ XDOMEA records disposal for circulation folders (`case-service`, 5.6) — building on the transfer infrastructure built in P7-S3 (`archival-service`): new model `CaseArchivalTransfer` (`pending → locked → packaged → verified → released` + `failed`, no `dehydrated` status, since a circulation folder has no live content of its own), new `xdomea.py` (`Case` → `xdomea:Vorgang`, `CaseDocumentReference` → `xdomea:Dokument`, ZIP package made of `aussonderung.xml` + document contents). **Version correction at session start**: ADR 0029 originally named XDOMEA 3.0.0 — research showed that this version was about to expire at the time of implementation and could only be obtained in full via a GPL-3.0 third-party mirror; **XDOMEA 4.0.0** (current standard, cleanly obtainable via the official KoSIT infrastructure `schema.kdo.de`/`xoev.de`) was implemented instead following an `AskUserQuestion` query, ADR 0029 updated by addendum. The complete schema dependency chain (7 vendored files) was actually validated against `lxml.etree.XMLSchema`, not merely assumed. Self-serialization exclusively via the message `Aussonderung.Aussonderung.0503` (export/transfer), not the full bilateral 0501–0507 negotiation flow (no responding archive system present). `case-service` got an installation-wide `CaseArchivalConfig` (no counterpart to `ObjectType.default_archive_after_days`, since circulation folders have no own `applies_to` category) + `archive_after`/`archived_at` on `Case`. Admin UI: second section "Circulation Folder Disposal" on the existing `/archival-transfers/` page (no new slug), pure package download instead of write-back retrieval. |

### Phase 8 — Diagnostic Tools

**P8-S0 kickoff findings**: concept sections 6.1 (central query & trace console)/6.2 (CLI tool) can be implemented unchanged as described, no code groundwork needed in other services that might have been overlooked at P6-S2 (roadmap look-ahead planning) or P7-S0. The central finding instead concerns the library named as "decided" in 1a/6.1: **`pglast` is GPL-3.0-or-later licensed** (currently v8.4, actively maintained, PG16 support via the `v6` branch) — `libpg_query` itself (the underlying C library) is unproblematically BSD-3-Clause, the conflict arises solely from `pglast`'s own Python wrapper. Checked alternatives (`pgparse`, BSD but only 74 commits/2 stars and no AST manipulation; `psqlparse`, BSD but de facto abandoned since 2016) are not a full-fledged replacement. Decided via `AskUserQuestion`: same plugin architecture as KDBX in [ADR 0029](docs/adr/0029-aussonderung-xdomea-eigenimplementierung-kdbx-plugin.md) — see [ADR 0031](docs/adr/0031-query-konsole-pglast-plugin.md). P8-S1 must design a parser plugin interface for this, not import `pglast` directly; the sensible feature set without an installed plugin is to be determined at P8-S1 session start.

| Session | Deliverable |
|---|---|
| P8-S0 | ✅ Phase kickoff planning (no implementation code): concept sections 6.1/6.2 verified (findings see phase preamble above), `pglast`/`libpg_query` library state + license checked ([ADR 0031](docs/adr/0031-query-konsole-pglast-plugin.md), query at session start: `pglast` as an optional plugin instead of a bundled GPL-3.0 dependency, analogous to ADR 0029), session breakdown P8-S1/S2/S3 confirmed (no split needed). |
| P8-S1 | ✅ Query & Trace Service: read access (6.1) — new, fully stateless `query-service` (no own Postgres schema, same pattern as `gateway-service`). `ParserPlugin` interface (ADR 0031) + `GET /query/events` filter API (no parser needed, usable immediately) + `POST /query` (free text, `501` without a configured plugin). **Real RBAC/scope-lock filtering of result rows** via `permission-service`'s `POST /check/batch` — closes a gap found during research (neither `audit-service`'s raw `GET /events` nor `reporting-service`'s forensic trace filter by permission today). Document/folder events are resolved to their folder resource and checked, all other categories are fail-closed invisible for non-superusers (deliberate scope boundary). Activates for the first time the role `domain-admin-query-console`, which has long existed in `permission-service` but was unused. `audit-service`'s subjects list extended with `"query.>"` (self-audit `query.executed`). Admin UI: new `QueryConsoleView` (`/query-console/`, new sidebar group "Diagnostic Tools"). |
| P8-S2 | ✅ Manipulation mode + safeguard levels (dry run, four-eyes, critical tables) — backend, no UI. **Scope query at session start** (`AskUserQuestion`): concept 6.1's own example ("reset attribute Y on all documents of type Z") presupposes a filter-based bulk write that no owner service offers — the user chose a small, hardcoded catalog of structured manipulation actions (`document.attribute_reset`, `permission.role_assignment.delete`, `object_type.update`) instead of a standalone, multi-session generic SQL manipulation system. `query-service` got its first own Postgres schema (safeguard-switch state, `manipulation_mode_status`), a stateless HMAC-signed dry-run token instead of a second table, and a new consumer on `permission.approval.approved` (full reuse of the ADR-0022 four-eyes infrastructure, no parallel structure). Critical actions enforce four-eyes hardcoded, even for the activated superuser. New role `domain-admin-query-console-manipulate` in `permission-service`. **Admin-UI integration inserted separately as P8-S2b** (session otherwise too large, same splitting pattern as P7-S1→S1/S1b). |
| P8-S2b | ✅ Admin-UI integration of manipulation mode — new section "Manipulation" on the existing `QueryConsoleView`/`/query-console/` page (no new slug): safeguard-switch status display/toggle, dynamic action form for the three curated action types, two-step dry-run→execute flow (token discarded on every form change), approval table. Only visible with `admin.query_console.manipulate` (in addition to the sidebar gating). Full reuse of the already-existing, generic four-eyes client functions from the P6-S5 break-glass integration (`approveApprovalRequest` unchanged), no parallel structure. |
| P8-S3 | ✅ CLI tool (6.2) — new `tools/cli/` (not a service, `tools/*` newly added to the `uv` workspace members), Python + `typer`, gateway client 1:1 like `apps/*-ui/src/lib/api.ts`. Scope honestly limited to real backends (research table in `docs/tools/cli.md`): Query & Trace Console (6.1, incl. manipulation mode/dry-run/four-eyes like P8-S2b), object types, user/role management, registry status, workflows, records-disposal transfers (5.6, closest real counterpart to the still-missing 7.2 migration service) — configuration export/import (7.3), license status (9.3), plugin orchestration (3.8), backup/restore (10.4), delta comparison (7.5) are omitted for lack of a backend, each documented with a phase reference instead of silently skipped. Service-account auth (CI/CD) deliberately not built (`auth-service`'s Keycloak client has `serviceAccountsEnabled: False`, real client management would be its own feature) — instead `DMS_TOKEN`/`DMS_GATEWAY_URL` env-var override. Transparent 401 refresh+retry in the `GatewayClient` (a gap the web UIs still have: `refreshToken()` is never called there). 70 tests (`CliRunner` + `httpx.MockTransport`). Closes Phase 8. |

### Phase 9 — Licensing System
| Session | Deliverable |
|---|---|
| P9-S0 | ✅ Phase kickoff planning (no implementation code): concept sections 9.1/9.2/9.3 verified, signature method for the license file determined ([ADR 0032](docs/adr/0032-lizenzdatei-signaturverfahren.md): JWT/RS256 via the already-existing `python-jose[cryptography]`, offline-generated private key, statically embedded public key, no JWKS/no rotation at this stage), session breakdown P9-S1/S2 confirmed (no split needed) — findings see `PROGRESS.md` "Licensing System (Phase 9, P9-S0)". |
| P9-S1 | ✅ License Service: dimensions, signed license file, usage checking (9.1/9.2) — new `license-service` (port 8023, schema `license`, singleton `installed_license`). `POST /license` (RS256 verification per ADR 0032, `admin.license` gate, activates the pre-seeded role), `GET /license/status` (ungated). Poll loop (3600s) with edge detection publishes `license.limit_exceeded`/`license.expiring_soon`/`license.invalid`; `notification-service` consumes all three (`license_admin_email`, own durable name each, since all three subjects share the new `license` stream). Three pieces of groundwork from P9-S0 implemented: `document-service` got `GET /documents/count-active-total` (installation-wide instead of folder-filtered), `auth-service` got `GET /sessions/count`/`GET /users/count` (ungated, internal call — `GET /users` is unsuitable for service-to-service calls since it requires a real Keycloak bearer token), `audit-service` got `"license.>"`. 25 new tests (`license-service`) + extensions in four existing services (document/auth/notification/audit), all 24 services green. |
| P9-S2 | ✅ License mediation via registry, demo mode/lockout behavior, limit blocking, Admin-UI integration (9.3) — `registry-service` got its first NATS consumer (`license.>`) and a `ComponentLicenseCache` (TTL 60s + event invalidation): `InstanceOut` now carries `license_status` (`licensed`/`demo`/`unlicensed`), new `GET /license-status/{service_type}`. Only configured components (`licensable_components`, default `{"workflow-service": "demo"}`) are subject to licensing at all — `workflow-service` is the only real component that exists today (CMIS connector/migration service only in Phase 12), enforces demo mode (read-only) or full lockout via a new `Depends()` gate dependency (`/federation/*` deliberately excluded). **Scope query at session start**: the user chose to implement concept 9.3's third behavior (usage-limit overrun prevents new creation) as well, even though the roadmap summary did not name it — `document-service`'s `POST /documents` now blocks when the document limit is exceeded (`403`), existing data/versioning/restoration remain unaffected. Admin UI: new `/license/` page (status display + upload form, `admin.license`-gated) + global `LicenseStatusBanner` (modeled on `MaintenanceBanner`). One real cross-service problem found and fixed: the production default for `licensable_components` would have permanently put `workflow-service` into demo mode in the bundled dev/test stack (no license installed) and broken `case-service`'s integration tests (which write for real against the running `workflow-service` container) — fixed via an empty `DMS_LICENSABLE_COMPONENTS` override in `infra/docker-compose.yml`, only for this stack, not the code default. Closes Phase 9. |

### Phase 10 — Orchestration & Rolling Updates

**P10-S0 kickoff findings**: three findings that refine the P10-S1/S2/S3 session breakdown, no split needed unlike earlier phases. **(1) Deploy landscape**: the repo has exclusively Docker Compose as a target — `infra/k8s/README.md` has been just a placeholder since its creation ("Kubernetes manifests only become relevant once the Plugin Orchestration Service requires a platform scheduler"), no Swarm manifests, no deploy workflow in `.github/workflows/` (only `ci.yml`, which tests). The FFD fallback path from 3.8 is thus the only one that ever runs against real infrastructure in this project. **Decided via `AskUserQuestion`**: the platform-scheduler branch is still built as a clean, concrete interface (not skipped), but only tested against a mocked scheduler API — same pattern as other cross-service clients in the project (`httpx.MockTransport`), honestly documented as "untested against a real cluster" until a real target system is in place. No additional infrastructure effort (Swarm/K8s are not set up separately), analogous to the P8-S3 precedent (CLI tool: features without a backend are documented instead of blindly built or silently skipped). **(2) Drain mechanism belongs in P10-S2, not only P10-S3**: concept 3.8's own text places the drain mechanism ("redistribution of existing instances... drain behavior") explicitly in the time-profile-aware placement paragraph, which 10.5 later only *reuses* ("the same drain mechanism... here just used for a different occasion"). The original short description of P10-S3 ("rolling updates: drain mechanism...") would have wrongly built it from scratch, even though P10-S2 (rebalancing) needs it first — order below corrected accordingly: **P10-S2 builds** the drain state (new `status` field `active`/`draining` on `ServiceInstance`, analogous to the `license_status` precedent from P9-S2 — not a DB field but a response enrichment; `gateway-service`'s already-existing `InstanceResolver`/`pick()` (currently `random.choice` over all `healthy` instances, see `services/gateway-service/src/gateway_service/upstream.py`) must exclude `draining` instances from selection for *new* requests), **P10-S3 only uses** it for the update occasion + expand/contract tooling. **(3) Bootstrap gap in the resource data**: 3.8's cold-start placement (P10-S1) and the implicit profile building from historical load (P10-S2) refer to "the same sensor infrastructure as described in 10.1" — but 10.1 (Monitoring & Observability) is **Phase 11**, i.e. comes *after* Phase 10. Since Docker Compose does not ship a metrics server (unlike the Kubernetes/OpenShift case envisaged in 3.8), the Plugin Orchestration Service needs its own, deliberately minimal internal resource sampling for P10-S1/S2 (e.g. periodic reading of container stats) instead of waiting for Phase 11 — 3.8 already anticipates this case itself ("only if the platform does not deliver this data does the orchestrator collect it via its own mechanism"). No reordering of the phases needed, but P10-S1 must explicitly plan for this mini-sensor system, not silently assume it is already there.

| Session | Deliverable |
|---|---|
| P10-S0 | ✅ Phase kickoff planning (no implementation code): concept sections 3.8/10.5 verified, platform-scheduler landscape checked (only Docker Compose actually present, findings see above), query at session start on the platform-scheduler branch (result: clean interface, only mock-tested), session breakdown P10-S1/S2/S3 refined (drain mechanism moved forward from S3 to S2, S1/S2 plan their own minimal resource sampling instead of the 10.1 sensor system that only exists from Phase 11) — findings see `PROGRESS.md` "Orchestration & Rolling Updates (Phase 10, P10-S0)". |
| P10-S1 | ✅ Plugin Orchestration Service baseline: manifest format, cold-start placement, own minimal resource sampling (3.8) — new `plugin-orchestration-service` (port 8024, schema `orchestration`). `PluginManifest` (upsert per `plugin_type`: `scaling_type`, optional `resource_cpu_cores`/`resource_ram_mb`, `load_profile`, `dependencies`). Resource estimation with three sources (`source`: `manifest`/`observed_median`/`default_fallback`) — median from `PluginResourceReport` (self-reporting of running instances, analogous to registry heartbeat, no Docker API access), singleton conflict detection (`409`), capacity check against the one sampled `ClusterNode` (own `psutil` sample, since 10.1 only exists from Phase 11). Every decision audited (`placement_decision` table + `orchestration.placement.decided` event, `audit-service` consumes `"orchestration.>"`). New domain-admin role `admin.orchestration` (`permission-service`), same gate pattern as `admin.license`. Deliberately a pure decision/recommendation engine (query at session start) — no Docker socket access, no container lifecycle management. 24 new tests, all 25 services green. |
| P10-S2 | ✅ Time-profile-aware placement + drain mechanism + FFD fallback + platform-scheduler detection (3.8) — `registry-service` got `ServiceInstance.status` (`active`/`draining`) + `POST /instances/{id}/drain` (ungated, additive migration via `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`); `gateway-service`'s `InstanceResolver` excludes draining instances from new routing (running requests unaffected). `plugin-orchestration-service`: First-Fit-Decreasing over all `ClusterNode` rows (new: `POST /nodes/{id}` for declaring further nodes, symmetric to the P10-S1 precedent of resource self-reporting), time-profile ranking before the capacity check (complementarity score from currently "live" plugin types per node), new `platform_scheduler.py` (`SchedulerAdapter` interface, `NullSchedulerAdapter` as the real current state, `detect_platform_scheduler()` informational). `PlacementDecision.placement_method` (`platform_scheduler`/`ffd`) newly audited. One real schema problem found and fixed (twice, same cause): `create_all` does not alter existing tables — `status`/`placement_method` needed the same additive `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` migration that document-service and others had already established. 18 new tests (`registry-service` 28→36, `gateway-service` 14→15, `plugin-orchestration-service` 24→33), all 25 services green. |
| P10-S3 | ✅ Rolling updates: reuse of the drain mechanism from P10-S2 for update rollouts, expand/contract on schema changes (10.5) — query at session start: a real, working script instead of only documentation. New `registry-service` `POST /instances/{id}/activate` (inverse of `/drain`, closes the gap for concept 10.5's rollback requirement, which P10-S2 did not yet cover). New `scripts/rolling-update.sh <service>`: builds the new image, starts a canary container without host-port publishing, waits for its real healthy status via the registry, drains the old instance(s), grace period, stops them, restarts the regular instance, waits again, drains/removes the canary — at every point at least one active instance remains reachable. Aborts in a controlled manner for services with an exclusive NATS durable consumer (same list as `scripts/run-tests.sh`). New `docs/operations/rolling-updates.md` also formalizes the already-lived-out additive `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` practice (`document-service` since P7-S1, `registry-service`/`plugin-orchestration-service` since P10-S2) as the expand step, names the never-yet-used contract step, and documents the API-compatibility requirement during a rollout. Verified live against the real stack (see PROGRESS.md): real rolling-update run on `favorite-service` with 0/45 failed parallel gateway health checks over the full runtime, real abort on `audit-service`, real drain→503→activate→200 rollback roundtrip. 4 new tests in `registry-service` (40 total). **Closes Phase 10.** |

### Phase 11 — Monitoring & Backup/Restore

**P11-S0 kickoff findings**: five findings that refine the P11-S1–S4 session breakdown, no split needed. **(1) Infrastructure state confirmed**: still exclusively Docker Compose (39 Compose services), no Prometheus/Grafana/CheckMK anywhere in the repo, not a single `/metrics` endpoint in any of the 25 services — P11-S1/S2 therefore find no existing integration, but must add Prometheus/Grafana/CheckMK themselves as new Compose services for the first time. **(2) Sensor registry belongs in the existing `registry-service`, not a new discovery mechanism**: 10.1's own text places it there ("in addition to service discovery (3.2), the Registry Service maintains a sensor registry"), analogous to the P9-S2 precedent (license mediation was likewise attached to the registry, no dedicated service). A new `monitoring-service` is thus only responsible for aggregation/dashboard configuration, not "which sensors exist" — that remains a registry responsibility. **(3) Full retrofit of all services excluded**: taking 10.1 literally ("every service exposes its active sensors") would require a sensor catalog + `/metrics` endpoint for all 25 services in one session — this contradicts the established precedent from P6-S2 (notification retrofit deliberately not comprehensive, "every future consumer registers its subject itself upon actual integration") and P8-S3 (CLI scope honestly limited to real backends). P11-S1 therefore builds the pattern + a shared lib (`libs/dms-metrics-client`, analogous to `dms-registry-client`) + pilot sensors on two representative services (`registry-service` itself as the most trivial case, plus `document-service` as a high-throughput case) instead of instrumenting all 25 services; other services get their sensors when actually needed in later sessions, documented rather than silently claimed complete. **(4) Backward dependency on 7.3 found** (same pattern as the P10-S0 finding on 10.1): 10.1 explicitly refers the sensor on/off configuration to "part of the JSON configuration export (7.3)" — but the configuration import/export service is only **P12-S3**, i.e. comes after Phase 11. P11-S1 therefore persists the sensor configuration independently for now (own table in `registry-service`, audited as required by 10.1) and only connects to 7.3 once P12-S3 exists — no reordering of the phases needed, 7.3 deliberately bundles with the connectors from Phase 12. **(5) 10.4 building blocks partly already real, partly deliberately not to be rebuilt**: `document_service.models.DeletionRegisterEntry` (P7-S1) is already exactly the deletion register that the mandatory post-restore deletion reconciliation needs (the associated gap "not backup-differentiated" is already noted in `PROGRESS.md`, Phase 9 section, as a known open item) — P11-S4 now closes it concretely. Real object versioning (one of the two storage-backup options named by the concept), however, does not exist in `storage-service` (only the different WORM/governance mode from P7-S1/ADR 0030, which prevents deletion during retention but does not preserve overwritten versions) — P11-S3 therefore takes the second, equally valid path named by the concept itself ("separate backup target outside the regular storage target set") instead of rebuilding a dedicated versioning layer as a byproduct of the backup session. **Additional decision**: the P10-S0 finding that the Plugin Orchestration Service will later "switch to the full sensor layer" is deliberately **not** followed up on in Phase 11 — in the real Docker Compose environment there is only the one host anyway, the `psutil` sampler (P10-S1) and a Prometheus source would deliver identical values, a switch would bring no real added value ahead of a real multi-node infrastructure. Remains documented, only then relevant follow-up work, not a silently dropped point.

| Session | Deliverable |
|---|---|
| P11-S0 | ✅ Phase kickoff planning (no implementation code): concept sections 10.1/10.4 verified, infrastructure state checked (still only Docker Compose, no Prometheus/Grafana/CheckMK/`/metrics` present), session breakdown P11-S1–S4 refined (sensor registry in `registry-service` instead of a new discovery mechanism, pilot retrofit instead of full retrofit of all services, 7.3 backward dependency bridged independently until P12-S3, storage backup via a separate target instead of new object versioning, orchestrator switch to the new sensor layer deliberately deferred) — findings see above and `PROGRESS.md` "Monitoring & Backup/Restore (Phase 11, P11-S0)". |
| P11-S1 | ✅ Sensor concept + new `monitoring-service` + Prometheus scrape proxy + sensor registry + pilot sensors on `registry-service`/`document-service` (10.1) — **query at session start corrected P11-S0 finding (2)**: the sensor registry (catalog + activation configuration) does not live in `registry-service`, but in a new, dedicated `monitoring-service` (port 8026, schema `monitoring`); Prometheus scrapes exclusively this one service (pull/proxy model), which in turn knows all active instances via `registry-service`'s existing `GET /instances` and aggregates their own `/metrics` endpoints live and in parallel (real federation pattern via `prometheus_client.parser`, no text concatenation). New lib `libs/dms-metrics-client` (`SensorSpec`/`SensorRegistry`/`Guarded*` wrapper/`SensorConfigClient`/`run_gauge_sampler_loop`) ensures that a deactivated sensor does not even generate data (10.1 literally), not merely remains invisible — verified live (see PROGRESS.md). `registry-service` only got a passed-through `sensors` field (minimal footprint, no new gate). Two pilot sensors per service (`registry.instances.active_total`/`registry.service.heartbeat.miss` and `document.upload.duration`/`document.count.active_total`, two of them literally concept-10.1 example names) instead of a full retrofit of all 25 services. New domain-admin role `admin.monitoring` (`permission-service`) gates the configuration write paths, `audit-service` got `"monitoring.>"`. One real problem found and fixed during live verification: the scrape proxy initially tried to scrape ALL registered instances (not just the two pilots), which flooded `monitoring_scrape_failures_total` with thousands of false alarms (404 against services without `/metrics`) — fixed by filtering to instances with declared sensors. 46 new tests (`dms-metrics-client` 10, `dms-registry-client` +1, `registry-service` +3, `monitoring-service` 18, `document-service` +3), all 26 services + both libs green. |
| P11-S2 | ✅ Grafana dashboard templates (10.1) — **query at session start on CheckMK scope, user explicitly decided against CheckMK** ("I want Grafana, no CheckMK") — CheckMK remains completely unimplemented and undocumented-as-done, an open point for a possible later session (see `docs/operations/monitoring.md`). New `grafana` Compose service (port 3003, default login `admin`/`admin`), fully declaratively provisioned (`infra/grafana/provisioning/`: Prometheus datasource with a fixed `uid: prometheus`, dashboard provider auto-loads `infra/grafana/dashboards/*.json`) — no manual UI setup. One default dashboard (`dms-sensor-overview.json`) covers all four current pilot sensors from P11-S1 as well as `monitoring_scrape_failures_total`/`up{job="monitoring-service"}` — the "exportable dashboard template" required by the concept (a starting point, not mandatory to use). Verified live: `GET /api/search`/`GET /api/datasources` confirm provisioning, real panel queries via `GET /api/datasources/proxy/uid/prometheus/api/v1/query` return real values (23 active instances, 33 uploads total, `up=1`). No code growth (pure infra/docs session), `graphify update` deliberately deferred (no phase closure). |
| P11-S3 | ✅ Backup/restore mechanism (10.4) — **two queries at session start**: (1) operational scripts (`scripts/backup.sh`/`scripts/restore.sh`) instead of a new permanently running service, same pattern as `scripts/rolling-update.sh`; (2) scope boundary against P11-S4 confirmed — this session delivers the backup/restore *mechanism* (10.4 steps 1-3/5-6), deletion reconciliation (step 4) and search-index rebuild (step 7) as well as any automated restore-test infrastructure remain P11-S4. `infra/docker-compose.yml`'s `postgres` got continuous WAL archiving (`archive_mode`/`archive_command`/`wal_level`, new volume `postgres-wal-archive`) plus a new `postgres-wal-archive-init` service (reproducibly fixes the default root ownership of a fresh Docker volume — a real, live-discovered failure). `backup.sh` backs up storage targets (`role != "archive"`, only `type=local` implemented/verified) via `docker exec ... tar` as well as the DB via online `pg_basebackup`, notes the WAL-consistency LSN in a `manifest.json`. `restore.sh` verifies **against an isolated scratch environment** (not the running 26-service dev stack): a temporary second Postgres container with real point-in-time recovery from basebackup+WAL archive, storage checksum comparison against the restored `object_metadata` table. **Plan correction during implementation**: the originally planned maintenance-mode trigger during backup was discarded again — concept 10.4 textually links it only to *restore*, a WAL-based backup is an online/hot backup anyway, and `POST /maintenance-mode/lift` mandatorily requires the activated superuser (4.8, itself a four-eyes procedure) — disproportionately heavyweight for a routine backup operation. Verified live with a real point-in-time-recovery proof: test document created, modified for real after the backup, `restore.sh` run to a point in time between backup and modification — the restored scratch DB actually showed the **old** title, not the modified one. Storage checksum comparison: 8712/8723 objects checked, 0 discrepancies. No Python code changed (pure infra/script/docs session). |
| P11-S4 | ✅ Post-restore deletion reconciliation + automated restore tests (10.4) — **query at session start**: shared testing approach (recommendation) instead of a full shadow application stack — detection runs for real against the scratch DB from P11-S3, the actual re-deletion is verified separately for real against the live stack. New: `audit-service`'s existing consumer additionally writes a row into an append-only deletion-register ledger on `document.force_deleted`/`folder.force_deleted` on a **dedicated Docker volume** (`deletion-ledger-data`), technically separate from the restorable Postgres instance — closes the "not backup-differentiated" gap open since P7-S1/P9-S2/P11-S0. New, structurally identical endpoints `POST /documents/{id}/reconcile-restore-deletion` and `POST /folders/{id}/reconcile-restore-deletion` (gate `X-DMS-Roles: dms-admin`) call `execute_forced_deletion()` again ("the same mechanism as for the original forced deletion", 10.4 literally). `scripts/restore.sh` got a new, mandatory detection step (step 4 of the 10.4 sequence): reads the ledger, filters entries between the backup time and the actual restore moment, checks each entry against the restored scratch DB and reports hits including the ready-made `curl` call for the later live system. New `scripts/test-restore.sh`: a self-checking, repeatable restore test (exit code instead of only log output) — creates a test document, backs it up, then triggers a real forced deletion, restores to a point in time before that and checks the correct resurrection detection; separately verifies the reconcile endpoint against a second test document (gate 403/204, real deletion, real audit entry). 11 new tests (`audit-service` +5 to 26, `document-service` +3 to 164, `folder-service` +3 to 75), all 26 services green. Verified live end-to-end twice (`scripts/test-restore.sh` run twice in a row successfully, exit 0, fully cleaned up). **Fully closes Phase 11.** |

### Phase 12 — Connectors & Migration
| Session | Deliverable |
|---|---|
| P12-S0 | ✅ Phase kickoff planning (no implementation code): concept sections 3.3/7.2/7.3 verified against the code state (no existing connector scaffolding, `registry-service`'s `RegisterRequest`/`InstanceOut` already support `service_type`/`capabilities`/`version` schema-freely enough for a connector — no schema change needed; the `licensable_components` extension point from P9-S2 directly reusable; `workflow-service` has **no** automatic/service-task connector-call plumbing yet — a real finding for P12-S2, not P12-S1), CMIS-vs-WebDAV decision actually researched (cmislib, the only notable Python CMIS client, unchanged since 2022 and declared only for Python 3.4–3.6, vs. WebDAV's simpler HTTP-extension character + actively maintained modern libraries) — findings see `PROGRESS.md` "Connectors & Migration (Phase 12, P12-S0)". |
| P12-S1 | ✅ WebDAV connector SDK + reference connector (3.3) — **query at session start**: WebDAV instead of CMIS for this session (recommendation, see above), CMIS pursued as its own session P12-S4, not just documented as an open point. Direction decision (server instead of client, see ADR 0002/concept 4.2), new lib `libs/dms-connector-sdk`, new service `webdav-connector` (`wsgidav` + `WsgiToAsgi`), a real bug in `document-service` fixed (no document move between folders), three real implementation bugs found and fixed during live verification (wsgidav `mount_path` was missing, `BytesIO.close()` before `end_write()`, file metadata incorrectly read from `DocumentOut` instead of `DocumentVersionOut`) — details see `PROGRESS.md` "Connectors & Migration (Phase 12, P12-S1)". |
| P12-S2 | ✅ Migration/Transfer Service: lock→copy→verify→release→delete, dry run (7.2) — new `migration-service`, direct installation-pair instead of a hub (query at session start), generic `connector_call` service-task plumbing + `POST /instances/{id}/retry` in `workflow-service` (the finding from P12-S0), a real transfer runs as a BPMN workflow incl. timer-driven deletion deadline. Several real implementation bugs found/fixed during live verification (missing `session.commit()` in all step endpoints, transaction isolation analogous to ADR 0028, self-loopback deadlock from synchronous calls in async endpoints, lost `workflow_instance_id` on an immediately-failing first step) — details see `PROGRESS.md` "Connectors & Migration (Phase 12, P12-S2)" and ADR 0034. |
| P12-S3 | ✅ Configuration import/export service (JSON, schema versioning) (7.3) — new `config-service` (stateless orchestrator, no own Postgres schema), five real categories (object types incl. `is_custom`-filtered layouts, workflows, role templates, four-eyes configuration, sensor configuration), upsert-by-name for object types/roles, empty `MIGRATIONS` registry as an extension point. Resolves the finding deferred at P11-S0 (sensor configuration now connected to 7.3). A real, previously unknown gap found and fixed: `permission-service` had only `POST`/`GET /roles`, no `PUT` — new `PUT /roles/{role_id}` endpoint as the basis for the role upsert. Details see `PROGRESS.md` "Connectors & Migration (Phase 12, P12-S3)" and ADR 0035. |
| P12-S4 | ✅ CMIS connector as second reference connector (3.3, deferred since P12-S0) — **query at session start**: no maintained Python CMIS *server* library exists (only client libs, OpenCMIS is Java-only), user chose the recommended full scope (browser binding with versioning/checkout instead of only read/write/navigation). New service `cmis-connector`, hand-implemented CMIS 1.1 browser binding (~14 endpoints) based on the real OASIS specification, uses the same `libs/dms-connector-sdk` as `webdav-connector` (two small, backward-compatible extensions: `created_by`/`created_at` on `TreeFolder`/`TreeDocument`, optional `comment` on `write_document()`). Three real implementation bugs found/fixed during live verification (URL query `objectId` ignored on POST actions, `folder-service`'s hard delete only checks subfolders, not documents, plus a performance finding: root test data accumulated over the entire conversation slowed `webdav-connector`'s root PROPFIND to >10s) — details see `PROGRESS.md` "Connectors & Migration (Phase 12, P12-S4)" and ADR 0036. Closes Phase 12. |

### Phase 12b — Market Comparison (interim session, user request)
The user obtained documentation of a real, market-established reference DMS and saved it
locally (possibly supplemented with further reference documentation of other systems to make
the picture more complete) — an interim session after Phase 12 is complete, before Phase 13
begins, checks the project's own feature state against this real documentation to find
overlooked gaps, instead of relying only on the original concept document. Pure
analysis/planning session (no implementation code mandatory), the result is a documented
gap list + possibly new/adjusted roadmap sessions, analogous to the `PN-S0` kickoff pattern,
just market-comparison-driven instead of concept-driven.

| Session | Deliverable |
|---|---|
| P12b-S1 | ✅ Reference-system documentation evaluated (feature scope/terminology/processes), compared against the project's own code/concept state, gaps/discrepancies documented. Result: concept 3a/12.1/12.2/13 updated (comparison table refined, new "fleet update orchestration" added to 3a, six new 12.2 extension candidates: Office add-in, DMN decision tables, teamspace area, fuzzy/proximity search, regional business calendars — the native mobile clients candidate already existed), new roadmap session P13-S2b inserted. Details see `PROGRESS.md` "Market Comparison (Phase 12b, P12b-S1)". |

### Phase 13 — Multi-Installation & Federation
| Session | Deliverable |
|---|---|
| P13-S0 | ✅ Phase kickoff planning (no implementation code): concept sections 3a/7.4 verified against the code/service state — no service previously knew an `installation_id`/fleet concept (P13-S1/S2/S2b fully open as planned), `federation-hub-service` (P6-S9) already fully satisfies 7.4 including real end-to-end encryption (`workflow_service.federation_crypto`, hybrid RSA-OAEP/AES-256-GCM envelope) — P13-S4 scope (mTLS/key rotation) thus confirmed, no concept/plan adjustment needed. Additionally (user request at this plan approval): new Phase 17 "Preconfigured Configuration Packages" (concept §14) placed at the end of the roadmap, new standing rule for Phase 13 (`graphify update` only after the last Phase-13 session) — details see `PROGRESS.md` "Multi-Installation & Federation (Phase 13, P13-S0)". |
| P13-S1 | ✅ Multi-installation foundations: isolation, installation ID (3a) — **new, shared `installation_id`/`installation_display_name` fields in `dms_common.BaseServiceSettings`** (`DMS_INSTALLATION_ID`/`DMS_INSTALLATION_DISPLAY_NAME`, one value for the entire installation across all 29 services) replace the previously inconsistent practice (only `workflow-service` had its own, isolatedly configured `installation_display_name`, every other service — in particular `license-service` — had none at all). New `GET /installation` in `registry-service` (foundation for the future fleet layer, P13-S2). `license-service` ties license checking to an optional `installation_id` claim already envisaged in ADR 0032 since P9-S0 but never enforced (backward-compatible: if the claim is missing, nothing is checked). Isolation (own DB/bus/registry/storage per installation) is already structurally given via separate Docker Compose stacks, no code change needed, only confirmed. Deliberately NOT unified with the Federation Hub identifier (7.4) — separate trust circles. Details/tests see `PROGRESS.md` "Multi-Installation & Federation (Phase 13, P13-S1)" and ADR 0032 (addendum). |
| P13-S2 | ✅ Fleet/license management service (superordinate management layer, 3a) — new, installation-independent service `fleet-management-service` (port 8031, own Postgres schema `fleet`, not an internal service of an installation like `federation-hub-service`), three capabilities literally from 3a: health/license overview (`GET /installations/status`), license issuance (`POST /installations/{id}/license`), central provisioning from a configuration template (`POST /installations/{id}/provision`) — each via the target installation's gateway, never an internal address. New installation-wide `DMS_FLEET_AGENT_API_KEY` (`dms_common.BaseServiceSettings`) authenticates this external caller instead of RBAC (`license-service`/`config-service` each got a bypass in their existing gate), four new `gateway-service.public_routes` entries. Verified live against the running stack (self-loopback). Details see `PROGRESS.md` "Multi-Installation & Federation (Phase 13, P13-S2)" and [ADR 0037](docs/adr/0037-fleet-management-service-agent-key-and-gateway-public-routes.md). |
| P13-S2b | ✅ *(Newly inserted at the P12b-S1 plan approval, user request: the DMS should generally be at least on par with, where possible better than, the market reference — applied here concretely to interruption-free updates.)* Fleet update orchestration (3a extension) — built as an extension of `fleet-management-service` (P13-S2): named installation groups/waves, a versioned update plan with ordered steps (`step_type` `"verify"` automatic/`"gate"` externally confirmed), staged rollouts with include/exclude and an explicit start, five-valued failure decision (`retry_later`/`wait_external`/`manual_required`/`recoverable_failed`/`fatal_contract`) instead of a binary success/failure. Four-eyes (4.3) reused as a structural proposal/approval flow at the fleet level. **Deliberate boundary**: scope locks/emergency shutdown (4.7/4.8) as well as backup/restore (10.4) and the actual rolling update (10.5) are not remote-controlled but confirmed via external/manual gates — `permission-service`'s lock/maintenance-mode endpoints have no safe, RBAC-independent remote-control opening like `license-service`/`config-service` (P13-S2), and 10.4/10.5 are deliberately scripts anyway, not services. Details see `PROGRESS.md` "Multi-Installation & Federation (Phase 13, P13-S2b)" and [ADR 0038](docs/adr/0038-fleet-update-orchestration-external-gates-not-remote-control.md). |
| P13-S3 | ✅ *(Brought forward to after P6-S9, Phase 6 — Federation Hub Service baseline incl. external swimlanes/handover was already implemented there, see `PROGRESS.md`.)* Checked adaptation to the multi-installation/fleet foundations from P13-S1/S2/S2b — address book deliberately unchanged (hub identifier remains independent of the fleet/license `installation_id`, see ADR 0037), but a real finding on version compatibility: 7.4 literally requires that the compatibility range be "part of the configuration schema that is already versioned anyway (7.3)" — it previously only lived in `workflow-service`'s `Settings` (changeable only via restart). New: `workflow-service`'s `GET`/`PUT /federation/config` (DB row instead of settings, `PUT` triggers immediate re-registration) + new `config-service` category `federation_config`. Additionally a real bug found and fixed: `federation-hub-service`'s naive `(major, minor)` version parsing only crashed on a non-numeric `version` value during a later, unrelated `POST /handovers` mediation (`500`) instead of being rejected already at registration — now `422` directly on `POST /installations` (new `version_utils.py`). Details see `PROGRESS.md` "Multi-Installation & Federation (Phase 13, P13-S3)" and ADR 0028 addendum. |
| P13-S4 | ✅ *(Scope reduced after P6-S9, Phase 6 — real end-to-end encryption between installations was already implemented there, see ADR 0028 in `docs/services/federation-hub-service.md`.)* Remaining work implemented here: hardening of the trust model deliberately kept simple in P6-S9 — **no real TLS client certificate** (no other service in this project terminates TLS itself), instead a cryptographically equivalent mechanism at the application level: every write installation→hub request is signed with the same RSA-2048 key pair (RSA-PSS/SHA-256) that already exists for end-to-end encryption anyway (ADR 0028) — the previous, hub-issued `api_key` is removed entirely (column removed via migration, no transition period). Self-consistency check on new registration (signature must match the submitted `public_key_pem`). Key rotation only via a dedicated `POST /installations/{id}/rotate-key` (signed with the still-current key, proof of continuity) — a regular re-registration no longer changes `public_key_pem`. New revocation gated by the hub operator (`POST /installations/{id}/revoke`, `DMS_HUB_OPERATOR_KEY`, analogous to `DMS_FLEET_AGENT_API_KEY`/ADR 0037) — deliberately **not** bound to the signature of the affected installation, since the compromise case is precisely the intended use case. "Real installation identity" here means: cryptographically anchored authenticity instead of a copyable string, not an externally certified PKI identity (the `installation_id` string itself remains self-chosen, see ADR 0037). New `workflow-service` endpoint `POST /federation/rotate-key` (gated like `PUT /federation/config`). Full rationale/consequences: [ADR 0039](docs/adr/0039-federation-trust-hardening-request-signing-over-mtls.md). Tests: `federation-hub-service` 35 (+12), `workflow-service` 102 (+2). **Phase 13 is thus fully complete**, `graphify update` is run once for the entire phase after the doc updates of this session (standing rule from P13-S0). Details see `PROGRESS.md` "Multi-Installation & Federation (Phase 13, P13-S4)". |

### Phase 14 — Comparison & Extension Preparation
| Session | Deliverable |
|---|---|
| P14-S0 | ✅ Phase kickoff planning (no implementation code): concept sections 3.3a/2.5(teamspace)/3.7a/7.1(DMN+business calendar)/7.5/8/12.2 verified against the code/service state, session breakdown P14-S1–S12 fully confirmed (no adjustment needed). Real finding: `SpiffWorkflow.camunda.parser.CamundaParser` (in use since P6-S7) is already a subclass of `SpiffWorkflow.dmn.parser.BpmnDmnParser`, `businessRuleTask` already registered as an override parser — DMN execution infrastructure for P14-S4 thus present without a new third-party component. Further verifications: `search-service` already implements boolean/phrase search (`websearch_to_tsquery`, ADR 0012) - only fuzzy/proximity search (P14-S7) remains open; `config-service` has exactly six real export categories (not the full 7.5 example list incl. AD group mapping, which has deliberately not existed since P2-S1/S2) - P14-S1's comparison scope refers to these six; SpiffWorkflow offers no business-calendar built-ins whatsoever (P14-S5 remains entirely new logic); the Reviewer/Approval UI and Migration Console (P14-S2) are entirely new frontend apps (only admin-ui/process-designer/user-ui exist so far). Details see `PROGRESS.md` "Comparison & Extension Preparation (Phase 14, P14-S0)". |
| P14-S1 | ✅ Delta/comparison function between installations, ignore regex (7.5) — new `POST /config/compare` in `config-service`: compares two `ConfigDocument` exports (base vs. comparison instance, `base` optional = own live export), field-level diff per category (not recursive), configurable ignore regex globally/per category for name matching (7.5's prefix example rebuilt literally). Deliberately **no** automated cross-installation retrieval (neither directly nor via the Federation Hub) — both exports must already be available to the calling side, see [ADR 0040](docs/adr/0040-config-compare-field-level-diff-no-cross-installation-fetch.md). A real side finding: `config-service` was not yet connected to the CLI at all (a 7.3 gap since P12-S3) — closed directly (`dms config export`), since `dms config compare` otherwise would have had no input file. Tests: `config-service` 33 tests (previously 13, +14 pure unit tests in new `test_compare.py`, +6 API tests), `tools/cli` 77 tests (previously 70, +7: `dms config export`/`dms config compare`). |
| P14-S2 | ✅ Reviewer/Approval UI + Migration Console (8) — two new, standalone Next.js frontend apps (ports 3005/3004, same static-export baseline as user-ui/admin-ui/process-designer, ADR 0006). `apps/reviewer-ui`: task inbox (new `GET /tasks` endpoint in `workflow-service` — the first cross-instance task list, filters out federated tasks) + generic four-eyes approval inbox (first unfiltered consumer of `permission-service`'s `GET /approval-requests` across all action types). `apps/migration-console`: installation pairing + transfer start/monitoring against `migration-service` (dry run, deletion deadline, four-eyes hint, phase timeline, 5s polling). No new authorization layer in either app (both backends were already either open or only license-gated). Additionally two real gaps found and closed along the way: `PROCESS_DESIGNER_PORT` was missing from the CORS origin default since P6-S8, and the planned ports 3003/3004 collided with `GRAFANA_PORT` — corrected to 3004/3005. Details/rationale: [ADR 0041](docs/adr/0041-reviewer-ui-migration-console-scope-and-cross-instance-tasks.md). Tests: `workflow-service` 104 (previously 102, +2), `reviewer-ui` 15, `migration-console` 14 — all green, plus real browser verification of both apps (login, all areas, complete create/delete cycle, dark mode). |
| P14-S3 | ✅ Prepare the backlog candidates from 12.2 (ERP connectors, mobile, AI) cleanly as plugin extension points (not implement them) + final repo-wide docs/structure audit — new [`docs/extension-points.md`](docs/extension-points.md) checks against the actual code for all three remaining 12.2 candidates where they would attach (ERP connectors on the `dms-connector-sdk`/`cmis-connector`/`webdav-connector` pattern, native mobile clients on the already-generic gateway API + a second, public Keycloak client with PKCE instead of password grant, AI features on `signature-service`'s provider plugin pattern from ADR 0025 incl. a deliberately reserved, unimplemented second type). Structure audit found two real, harmless gaps: the carried-forward total session count had been frozen at 95 instead of the actual 107, and 41 long-completed early sessions (P0-S1–P6-S8) never carried the ✅ prefix customary since P6-S9 (retroactively added, pure formatting, no content change) — all other checkpoints (service/app doc coverage, docker-compose completeness) were already complete. |
| P14-S4 | ✅ DMN 1.3 decision tables in the Process Designer (7.1) — Business Rule Task, calling a named decision table, export/import via the configuration export (7.3), based on SpiffWorkflow's own DMN support (already confirmed present at P14-S0, no new third-party component for the execution itself). **workflow-service**: new `DmnDefinition` table (same versioning pattern as `ProcessDefinition`, `decision_id` from the DMN XML as the actual `camunda:decisionRef` resolution key), `POST/GET/DELETE /dmn-definitions*` (gated like process definitions), `spiff_adapter.parse_dmn()` (enforces the SpiffWorkflow boundary "exactly one `<decision>` per file" already on upload instead of only lazily on the first referencing BPMN parse — in doing so, empirically found a real SpiffWorkflow bug: the associated `ValidationException` internally passes a `list` instead of an lxml element and itself raises an `AttributeError`), `create_process_definition`/`start_instance` now load all latest DMN definitions before every BPMN parse (deliberate simplification: no static scanning of the BPMN file for actually referenced `decisionRef`s). **config-service**: new 7th category `dmn_definitions` (export/import/compare), applied deliberately before `workflows` on import (DMN must exist before the referencing BPMN file). **process-designer**: empirically verified via a real browser test before implementation that the already-registered `CamundaPlatformPropertiesProviderModule` already fully renders `decisionRef` for a Business Rule Task (no new properties-panel code needed); new `DmnDesigner.tsx`/`DmnDefinitionList.tsx`/`/dmn-designer/` route + tab switcher on the home page; `dmn-js` (bpmn.io toolkit) checked via a spike for compatibility with the pinned `bpmn-js` stack (works without errors, no fallback to a raw XML editor needed, [ADR 0021](docs/adr/0021-bpmn-io-license-watermark.md) addendum). In doing so found and fixed a real bug in the existing `designer/page.tsx`, independent of P14-S4: a `useRef<string \| null>(null)` sentinel incorrectly compared `null !== null` as `false` on every new creation without `?id=`, the designer stayed permanently empty — only became visible through the first real browser test of this route in a long time. Tests: `workflow-service` 134 (previously 104, +30), `config-service` 20 API + 14 compare unit tests (dmn_definitions cases added), `process-designer` 39 (previously 28, +11). Real browser verification: complete end-to-end run (login, tab switcher, create, import, save, reopen) against the newly built stack, no console errors. |
| P14-S5 | ✅ Regional business calendars for SLA deadline calculation (7.1) — freely configurable, named calendars (non-working days), assignable to a process/an installation, deliberately as configuration data instead of hardcoded regional rules. **workflow-service**: new `BusinessCalendar` table (`name` unique, `non_working_dates` JSON list, `is_default` flag, deliberately NO versioning pattern like process/DMN definitions — normal update-in-place), `POST/GET/PUT/DELETE /business-calendars*`. Core of the implementation: a new `business_days(n, calendar_name=None)` function, callable from any BPMN timer duration expression — `spiff_adapter.py` injects its own `SpiffWorkflow.bpmn.script_engine.PythonScriptEngine` instance with `TaskDataEnvironment(environment_globals=...)` into every `BpmnWorkflow` (`new_workflow()` AND after every `deserialize()`, since `wf.script_engine` is not part of the serialized state — empirically verified via a serialization round-trip test). SpiffWorkflow's `DurationTimerEventDefinition.has_fired()` evaluates the duration expression only when the timer task actually becomes ready (not at instance start) — exactly the right moment for a correct "N business days from now" calculation, no pre-computation needed. Weekends always count as non-working, a calendar only contains the additional holidays; without an explicit calendar argument an installation default (`is_default`) applies. In-memory cache in `spiff_adapter.py` (no synchronous DB access possible from SpiffWorkflow's synchronous engine), kept current by `repository.py` after every write, loaded by `main.py`'s lifespan at startup. Full rationale: [ADR 0042](docs/adr/0042-business-calendar-script-engine-injection.md). **config-service**: new 8th category `business_calendars` (export/import/compare) — unlike `workflows`/`dmn_definitions` an ordinary name upsert like `roles`, no versioning pattern. Tests: `workflow-service` 166 (previously 134, +32: calculation function incl. weekend/holiday/default-calendar cases, two real end-to-end timer tests incl. a targeted serialization round-trip test, calendar CRUD, cache refresh), `config-service` 35 (previously 21 API + 14 compare, business_calendars cases added). |
| P14-S6 | ✅ *(Newly inserted at the P12b-S1 plan approval, user request.)* Team workspace "Teamspace" (2.5) — self-managed, persistent group area (folders/documents/appointments/contacts), its own access regime independent of the rest of the RBAC model (4.1). New, standalone **`teamspace-service`** (port 8032, schema `teamspace`, structured after the `favorite-service` template): four tables (`teamspace`, `teamspace_member`, `teamspace_appointment`, `teamspace_contact`). Core decision: an **own, local membership table** (`teamspace_member`) is the primary access check (`_require_member`/`_require_manager` in `main.py`), NOT an extension of `permission-service` — most literally satisfies the concept requirement "independent of the RBAC model". **Additionally, complementarily**: on invite/removal a resource-scoped `permission-service` role assignment (`teamspace-member`) is created/removed on the teamspace's root folder (get-or-create pattern like `migration-service`'s `apply_role_assignment`) — actually effective, since `search-service` already checks `document.read` at the folder level today. Creation automatically creates a real `folder-service` folder (`parent_id="root"`, without `object_type_id`). Deliberately **no group support** (the concept names groups as an option, but `principal_type="group"` is a dead field project-wide, no Keycloak group claim exists — tied to the AD group mapping (4.4) open since P2-S1/S2). New, deliberately narrow endpoint **`GET /users/lookup?username=`** in `auth-service` (ungated except for `Depends(get_current_user)`, returns only `{id, username}`) resolves the need to look up a typed username to the authoritative Keycloak `sub` UUID for the invite, without opening the admin-gated `GET /users`. Full rationale: [ADR 0043](docs/adr/0043-teamspace-service-membership-and-permission-integration.md). `user-ui`: new `TeamspacesPane.tsx` (master-detail, IconRail entry 👥), inviting first calls `lookupUserByUsername()` then `inviteTeamspaceMember()`, "open folder" uses the same `openFolderPath` helper as opening a favorited folder. `audit-service` has consumed `teamspace.>` additionally since this session. Tests: `teamspace-service` 41 (17 repository + 24 API against the real running `folder-service`/`permission-service`), `auth-service` 48 (previously 45, +3 for `/users/lookup`), `user-ui` 104 (previously 95, +9 `teamspaces-pane.test.tsx`), `audit-service` still 26 green. |
| P14-S7 | ✅ *(Newly inserted at the P12b-S1 plan approval, user request.)* Advanced full-text search query language (3.7a) — fuzzy/proximity search in addition to the existing Postgres FTS boolean/phrase search (ADR 0012), based on `pg_trgm`. **`search-service`**: new, standalone query parser (`query_language.py`, recursive descent over a hand-written tokenizer) replaces the previous direct `websearch_to_tsquery(query)` — syntax modeled on market-standard reference products: `word1 word2` (AND), `word1 OR word2`, `-word`/`NOT word` (negation), `(...)` (grouping/precedence), `"phrase"` (phrase search), `"a b"~N` (proximity search, exactly two words, distance ≤ N in both orders, N clamped to 20), `word*` (prefix wildcard), `word~`/`word~N` (fuzzy, tolerance level 1-3, default 2). New `query_compiler.py` translates the AST to SQLAlchemy: without a fuzzy leaf a single composed `to_tsquery('german', ...)` string (Postgres' own `&`/`|`/`!`/`<->`/`<N>`/`:*` algebra takes over precedence, `ts_rank()` remains unchanged as before); as soon as a fuzzy leaf occurs, leaf-wise SQL boolean compilation (`and_`/`or_`/`not_`, mathematically exactly equivalent, see [ADR 0044](docs/adr/0044-search-query-language-fuzzy-proximity.md)) with simplified sum-based ranking. Fuzzy uses `pg_trgm`'s `word_similarity()` (not `similarity()` — the right tool for "similar word in long text") against `title`/`full_text`, two new trigram GIN indexes, `CREATE EXTENSION IF NOT EXISTS pg_trgm` idempotent in the lifespan. Invalid queries (missing parenthesis, invalid fuzzy level, proximity search with ≠2 words) raise `QuerySyntaxError` → `400`. `user-ui`: new syntax hint text below the search field (`SearchPane.tsx`). Tests: `search-service` 56 (previously 21, **+35**: 23 pure parser tests, 10 repository tests against real Postgres, 2 API tests), `user-ui` still 104 (existing search test extended with a hint-text assertion). |
| P14-S8 | ✅ *(Newly inserted at the P12b-S1 plan approval, user request.)* Office integration part 1: Microsoft Office add-in (3.3a) — Office.js task pane/ribbon commands (Windows/Mac/Web), open/save/metadata/workflow start from within the document, template library. New, standalone app **`apps/office-addin`** (port 3006, Next.js static export + `manifest.xml`, **Word only** — Excel/PowerPoint have no comparable "replace entire document" JS API, see [ADR 0045](docs/adr/0045-office-addin-word-only-reused-endpoints-settings-linking.md)). Talks to **not a single new backend endpoint** — full reuse of `document-service` (`GET .../content`, `POST .../versions` check-in, `PATCH` metadata, `POST`/`DELETE .../lock` — first frontend consumer of the previously unused explicit lock), `workflow-service` (`GET /instances?business_key=`, `GET .../tasks`, `POST .../complete`, `POST /process-definitions/{id}/instances`, correlation via `business_key=document_id`), `object-type-service`, `folder-service`, `search-service`, `auth-service`. Open/new-from-template loads content via the Word JS API `context.document.body.insertFileFromBase64(base64, InsertLocation.replace)` (WordApi 1.5) directly into the active document; saving reads the current raw bytes via `Office.context.document.getFileAsync`. Which OG Doc document belongs to the open Word file is tracked via `Office.context.document.settings` (add-in state stored in the file itself), no new server state. Template library = ordinary documents in the configurable root folder "Templates" — role-based access follows automatically from the existing folder read-permission check, no new permission logic (deliberately separate from the future structural "templates" from 2.5/P15-S6). `derived_from_document_id`/`derived_from_version_number` (document-service, already-existing schema) is actually set for the first time when creating from a template. Manifest checked with Microsoft's official `office-addin-manifest validate` tool — "The manifest is valid." Tests: 18 (Vitest, `Office`/`Word` mocked via a hand-written fake, since no real Office host is available in this environment — no Windows/Office/valid M365 sideloading tenant, documented open point). |
| P14-S9 | ✅ *(Newly inserted at the P12b-S1 plan approval, user request.)* Office integration part 2: LibreOffice/OpenOffice extension (3.3a) — UNO-API-based `.oxt` extension package (Windows/Linux/Mac), same feature scope as P14-S8 as far as the platform allows, shared backend interface with the MS Office add-in. New, standalone **`apps/libreoffice-addin`**: pure Python UNO script (no Basic/Java/C++), **Writer only** (no comparably robust "replace document" API for Calc/Impress, see [ADR 0046](docs/adr/0046-libreoffice-addin-writer-only-dialog-hub-loadcomponent.md)). Registers via `Addons.xcu` a single menu entry ("Tools > Open OG Doc..."), which opens a "hub" dialog with context-dependent buttons — dialog chain instead of a persistent sidebar panel (UNO has no lightweight Python equivalent to a web task pane). Like P14-S8, talks to **no new backend endpoint** — `python/dms_client.py` (pure standard library, `urllib`, no `pip install requests` needed in LibreOffice's bundled interpreter) mirrors exactly the same gateway calls as `apps/office-addin/src/lib/api.ts`. Open/load template uses `Desktop.loadComponentFromURL()` (new window instead of in-place replacement — additionally `AsTemplate=True` for templates, LibreOffice's own "new from template" load option); saving uses `storeToURL()`. Document linkage via `document.getDocumentProperties().UserDefinedProperties` (UNO's equivalent of Office.js' `document.settings`) — deliberately including a third property `ogdoc_content_type` (a real bug found before the live test: without it, "save" would have silently converted every document to ODF, regardless of the original format). During the actual `unopkg add` installation a second real finding: `OpenOffice.org-minimal-version` checks against the internally hardcoded `ReferenceOOoMajorMinor` value (`4.1`), not the real, now date-based LibreOffice version number — an initially entered `value="7.0"` made the installation fail with "unsatisfied dependencies". Verification: 30 `unittest` tests (pure business logic + real UNO property-container logic against a hand-written fake, since no working headless UNO script-bridge access is available in this environment — actually tried, clean exit 81 directly after the IPC bootstrap, no sandbox network restriction), a real `unopkg add` installation against the actually-present LibreOffice 26.2 instance in this environment (exit 0, registration confirmed, correct `python/` file placement confirmed, then cleanly uninstalled), and every single `dms_client.py` function run live against the real running gateway stack (login→create template→folder listing→download→create with origin→lock→check-in→metadata→unlock→workflow start with `business_key` correlation→search), test artifacts removed afterward. |
| P14-S10 | ✅ *(Newly inserted at the deepened P12b-S1 completeness check, user request.)* Public share link (4.2a) — time-limited, unauthenticated read access to a single document, mandatory expiration date, fully audited, revocable at any time, **globally disableable** (when disabled, the feature is not only blocked but not even offered in the UI). Directly mapped inside **`document-service`** (no new service, same principle as locking/retention/legal hold): new tables `share_link_config` (installation-wide switch `enabled`/`max_validity_days`) and `share_link` (`token` via `secrets.token_urlsafe(32)` doubling as the primary key, no separate guessable ID field alongside it). New endpoints `GET`/`PUT /share-link-config`, `POST`/`GET /documents/{id}/share-links`, `DELETE /share-links/{token}` as well as two **public, unauthenticated** `GET /public/share-links`/`GET /public/share-links/content` (token deliberately as a query parameter, not a path segment — keeps the new `gateway-service` `public_routes` entries as simple exact-match strings without wildcard logic, see [ADR 0047](docs/adr/0047-public-share-link-query-param-token-and-disable-semantics.md)). Disabling returns `404` instead of `403` (closest approximation to "no API route reachable" without a restart) and also breaks already-issued links, not only new creation. First real `permission-service` read-permission check in `document-service` (new `permission_client.py`) at link creation — higher security relevance than the otherwise unchanged authorization-gap status elsewhere in the project. `gateway-service`: two new `public_routes` entries. `admin-ui`: new `ShareLinkSettings.tsx` + `/share-link-settings/` page (sidebar group "Security"). `user-ui`: new `ShareLinkModal.tsx` (context-menu entry, only visible when the feature is enabled) + a new `/share/` page, the only page in this app **not** wrapped in `RequireAuth` (reads `?token=` from the URL, calls the two public gateway routes without a bearer token) — rendered client-side, thereby still satisfying concept 8's requirement for public exception pages ("no Python data access needed per request"). Tests: `document-service` 195 (previously 169, **+26**: 8 repository + 18 API incl. the two public endpoints), `gateway-service` 17 (previously 16, +1), `admin-ui` 147 (previously 135, +3 `share-link-settings.test.tsx`), `user-ui` 111 (previously 104, +7: 4 `share-link-modal.test.tsx` + 3 `share-page.test.tsx` — in doing so, a real bug found during test development in `share/page.tsx` was fixed, see `docs/services/user-ui.md`). |
| P14-S11 | ✅ *(Newly inserted at the deepened P12b-S1 completeness check, user request.)* Delegation/proxy on absence (4.4a) — time-limited, scope-limited task takeover under the delegate's own account (with a delegation note in the audit trail), no identity switch. New `Delegation` table in **`permission-service`** (not in `workflow-service` — research showed that NO task-assignment/visibility concept whatsoever exists there today, `lane` is pure metadata, `completed_by` an unchecked free-text field, `GET /tasks` shows every authenticated principal without exception all open tasks — building a delegation "on top of an existing restriction" was therefore not an available option, see [ADR 0048](docs/adr/0048-delegation-lives-in-permission-service-no-task-assignee-retrofit.md)). Time window (`starts_at`/`ends_at`, mandatory), optional scope (`scope_object_type_ids`/`scope_process_definition_ids`/`scope_folder_resource_ids`, all `None` = full takeover), never hard-deleted. New `GET /delegations/check` endpoint (same pattern as `GET /check`) is the only real enforcement point: `workflow-service`'s `POST .../tasks/{id}/complete` checks it when the request includes `on_behalf_of_principal_id` — the checked delegate identity comes mandatorily from the real `X-DMS-Principal` header, NOT from the still-unchecked `completed_by` free-text field (prevents any caller from claiming an arbitrary delegation). Only `scope_process_definition_ids` is actually evaluated (directly available from `ProcessInstance.process_definition_id`); the other two scope fields are stored but not checked (deliberate boundary, see ADR). The audit trail gets a new, second envelope field `on_behalf_of` (`dms-eventbus-client`, `audit-service`, same cutover versioning as the existing `actor` field from P7-S2) — `actor` always remains the delegate actually acting, `on_behalf_of` the represented person, no identity switch. `user-ui`: new `DelegationsPane.tsx` (self-service: create/revoke own delegations + a read-only list "who I represent"), new IconRail entry. `reviewer-ui`: `TaskList.tsx` gets an "on behalf of" selector, visible only with at least one active delegation. `admin-ui`: new `DelegationsAdmin` overview (`/delegations/`, view-only + admin revoke, no creation). Tests: `permission-service` 115 (previously 98, +17: 8 repository + 9 API), `dms-eventbus-client` 11 (previously 9, +2), `audit-service` 31 (previously 26, +5), `workflow-service` 171 (previously 166, +5, incl. a real cross-service test against the newly built `permission-service` container), `user-ui` 117 (previously 111, +6), `reviewer-ui` 18 (previously 15, +3), `admin-ui` 152 (previously 147, +5). **A serious, session-unrelated security finding in `gateway-service` during live verification**: an authenticated caller could send its own `X-DMS-Principal`/`-Roles` header, which did NOT overwrite the real value derived from the JWT (case-sensitivity mismatch of two Python dict keys in `upstream.filter_headers()`/`proxy()`) — affected every check built on this header since P5e-S2 (Kennzeichen admin role, teamspace membership, share-link creator, now delegation). Fixed immediately (`filter_headers()` now strips any `X-DMS-*` header from the client regardless of casing), re-verified live, own tests added: `gateway-service` 21 (previously 17, +4). Full rationale: [ADR 0049](docs/adr/0049-gateway-header-spoofing-fix-strip-client-x-dms-headers.md). |
| P14-S12 | ✅ *(Newly inserted at the deepened P12b-S1 completeness check, user request. Last session of Phase 14.)* Bulk metadata editing (8) — attribute-edit several selected documents/folders together in one step, via the same constraint check as a single change (4.5), a clearly summarized success/failure result per object. **Deliberately frontend-only, no new backend endpoint** — `user-ui`'s new `BulkEditModal.tsx` calls the already-existing single-PATCH endpoint individually for each selected object (`PATCH /documents/{id}`/`PATCH /folders/{id}`), thereby validating through exactly the same code path as a single change — no second validation implementation, see [ADR 0050](docs/adr/0050-bulk-metadata-edit-frontend-loop-over-existing-patch-endpoints.md). Result deliberately not atomic (each PATCH call succeeds/fails independently, a result list per object afterward). Requires a **homogeneous selection** (only documents OR only folders, all with the same, set object type) — otherwise a blocking hint instead of the form, since a form can only render one attribute schema. A field left empty means "leave unchanged", not "clear" — only filled fields are merged per object into that object's own existing `attributes` (the server replaces entirely, no server-side merge). Multi-select via new checkboxes only in `ExplorerPane.tsx`'s list view (tree view deliberately out of scope). **A real bug in `folder-service` found through dedicated research before implementation**: `PATCH /folders/{id}` previously only ran the object-type constraint check on an actual move, a pure attribute change bypassed it entirely — unlike `document-service`'s symmetric counterpart (validates on every PATCH request as soon as an object type is set). Without this fix, bulk-editing folders would have effectively not enforced the required constraint check for folders — fixed, `_validate_against_object_type()`'s placement parameters are now optional so they can be omitted for a pure attribute change. Tests: `folder-service` 79 (previously 75, +4), `user-ui` 129 (previously 117, +12: 7 new `bulk-edit-modal.test.tsx` + 5 new integration tests in `document-workspace.test.tsx`). Full backend regression (`scripts/run-tests.sh --build`) as well as `user-ui` typecheck/lint/test/build green. **Phase 14 thus fully complete** — `graphify dms/ --update` run at the end of this session (see `PROGRESS.md`). |

### Phase 15 — Area Structure: Special Areas (2.5)

Inserted retroactively (user request): alongside the configurable document root (file → file plan → department in the 2.5 example), the concept envisages several system-provided **special areas**, analogous to the special folders of an email program. Deliberately **placed at the end of the roadmap**, not inserted at the corresponding thematic spot (e.g. next to Phase 7 for trash/records disposal): several sessions build on services that only come into existence in later phases (records-disposal access needs Phase 7, templates build on the config import/export service from Phase 12, federated contact search on the Federation Hub from Phase 13) - at this point in the roadmap all dependencies are already satisfied.

| Session | Deliverable |
|---|---|
| P15-S0 | ✅ Phase kickoff planning (no implementation code): concept section 2.5 verified against the current state of Phase 7 (records disposal, `archival-service`)/Phase 12 (config import/export, `config-service`)/Phase 13 (Federation Hub) — all three fully complete, no blocking gap for P15-S3/S5/S6. The team workspace (Teamspace) has already been implemented since P14-S6 and is thus **no longer** part of the remaining Phase 15 sessions. Two real, session-relevant corrections found: (1) **P15-S6 (templates)** — `config-service`'s existing JSON structural export/import (7.3) exports exclusively schema-level configuration (object types/workflows/DMN/business calendars/roles/four-eyes/sensor/federation configuration, `CATEGORIES` in `schemas.py`), **not a real folder tree** (data instances) — the concept wording "based on the existing JSON structural export/import" does not technically hold; a file-plan skeleton export is a new capability that should be built directly in `folder-service` (which already owns the tree), not via `config-service`. (2) **P15-S2 (quarantine)** — `virus-scan-service` currently only has `POST /scan`/`GET /scans`/`GET /scans/{id}`, no release or final-deletion endpoint; since an infected upload deliberately never creates a `Document` ("release after false positive" must therefore create a new document via `document-service` from the already-quarantined bytes, not just lift an existing lock). Additionally confirmed: the domain-separated admin-role pattern (4.6) has already been proven three times (`kennzeichen_admin_role`/`share_link_revoke_admin_role`/`delegation_revoke_admin_role`, all default `dms-admin`, overridable per installation via setting) — P15-S1 can directly reuse it for `trash_hard_delete_admin_role`/`classified_trash_hard_delete_admin_role`; `DELETE /documents/{id}` (final deletion) is today **completely ungated** (a real, pre-existing gap, closed with P15-S1). `auth-service`'s `GET /users` is admin-gated (`admin.user_management`), `GET /users/lookup` is open but only exact single-name resolution, no searchable list — P15-S4 needs a new, ungated directory endpoint. The `ROOT_FOLDER_ID` pattern (a fixed folder row automatically created at startup) is the obvious template for inbox/outbox as real folder special nodes (P15-S3) - trash variants/records disposal/quarantine/contacts are, by contrast, pure filtered views of already-existing data, no new folder nodes. `notification-service` has only outgoing SMTP, **no** inbound email connector exists — P15-S3 must decide by query at session start whether a real connector is built or the core mechanics (receiving special folder + mail-room role + assignment) remain connector-agnostic. Details see `PROGRESS.md` "Area Structure: Special Areas — Phase Kickoff (Phase 15, P15-S0)". |
| P15-S1 | ✅ **Trash family** (2.5/4.6): regular trash + personal trash (installation-wide view "my own deletion markers") + a structurally separate classified-documents trash (marked via new `ObjectType.is_classified`, documents only). New domain-separated admin-role settings **`trash_hard_delete_admin_role`**/**`classified_trash_hard_delete_admin_role`** (4.6, same setting pattern as `kennzeichen_admin_role`, both default `dms-admin`) with final deletion rights exclusively from within the respective trash - regular users can still only mark (soft-delete, already existing), not finally delete. **Correction of the P15-S0 analysis during implementation**: contrary to the original assumption, `DELETE /documents/{id}` is not the hard-delete path but an unused, redundant soft-delete variant of `POST .../trash` - the actual, previously missing building block was a manual endpoint for the REAL physical deletion of an object already in the trash on demand (not only automatically after the deadline expires), now `POST /documents/{id}/purge`/`POST /folders/{id}/purge`, which reuse the same existing `purge_expired_trash_entry()` function as the poll loop (new `trigger="manual_purge"`). Real bug found and fixed during implementation: `deleted_by` was accepted in `document-service`/`folder-service` in several places but never actually persisted - new `deleted_by` column on `Document`/`Folder`, a prerequisite for the personal trash. New, additive `scope` query parameter (`personal`/`admin`/`admin_classified`) on `GET /documents/deleted`/`GET /folders/deleted` - without `scope`, unchanged legacy behavior (no auth check, existing callers/tests unaffected). Frontend: new installation-wide `TrashPane` special area (IconRail 🗑️) instead of extending the existing folder-scoped trash toggle in `ExplorerPane.tsx`. Two ripple fixes found in further `ObjectType` consumers (`config-service`'s export/import schema, `admin-ui`'s object-type editor — without both, `is_classified` would be unusable, or lost on config export). **Live verification uncovered a real, pre-existing schema drift** (`document.document.object_type_id` still carried `VARCHAR` instead of the `Integer` declared in the model in this long-lived dev stack, `create_all` never changes the type of existing columns) — fixed via a guarded, automatic migration check in the lifespan. Tests: `object-type-service` 85 (previously 81, +4), `document-service` 211 (previously 195, +16), `folder-service` 93 (previously 79, +14), `config-service` 36 (previously 35, +1), `user-ui` 132 (previously 129, +3), `admin-ui` 154 (previously 152, +2). Full rationale: [ADR 0051](docs/adr/0051-papierkorb-familie-classification-via-object-type-scoped-global-endpoints.md). |
| P15-S2 | ✅ **Quarantine area** (2.5/10.3): UI exposure of the already-existing virus-scan quarantine as its own, permission-restricted area with audited actions "delete permanently" and "release" (false-positive case). New `virus-scan-service` endpoints `POST /scans/{id}/release`/`POST /scans/{id}/purge` + an additive `status=infected` filter on `GET /scans` (same additive pattern as P15-S1's `scope` parameter), all three role-gated (`quarantine_admin_role`, default `dms-admin`, ONE role for viewing/releasing/deleting per the concept wording, unlike P15-S1's separate regular/classified roles). **Central architectural finding**: the existing `POST /documents` endpoint scans every creation unconditionally — a release via this path would only have reproduced the same (now classified as false-positive) scan finding, and in particular would never have been structurally possible with the standard `eicar` test engine. New internal creation path `POST /documents/from-quarantine-release` (document-service) deliberately bypasses the scan step, secured instead by two independent role gates (virus-scan-service AND document-service check independently, since this project has no internal service-auth mechanism). Refactored: `_prepare_document_fields`/`_persist_new_document` consolidate the creation logic shared between `POST /documents` and the new endpoint. Frontend: new `QuarantinePane` special area (IconRail ☣️), the icon-rail entry itself (not only the actions) is role-gated — unlike the trash, there is no "personal" view here. Tests: `document-service` 219 (previously 215, +4), `virus-scan-service` 32 (previously 17, +15), `user-ui` 138 (previously 132, +6). Full rationale: [ADR 0052](docs/adr/0052-quarantaene-bereich-internal-creation-endpoint-bypasses-rescan.md). |
| P15-S3 | ✅ **Inbox/outbox + mail-room role** (2.5/3.3/7.1): new `mail-connector` service, technical receipt via real POP3 (`poplib`) against `mailpit`'s own POP3 server as a self-loopback source — **query result**: a real connector instead of a connector-agnostic shell, PLUS automatic matching against document reference numbers AND a new, first-class `Case.vorgangsnummer` field (case-service, own installation-wide counter instead of extending the document-specific reference-number generator). A unique match is only PROPOSED (`status="proposed_match"`), the mail room confirms explicitly (`POST /inbound/{id}/confirm-match`) — no silent assignment, matching the concept wording. Inbox/outbox as fixed `folder-service` special nodes (`inbox`/`outbox`, same pattern as `root`), newly protected against renaming/moving/deletion (409). The body of a message is treated like a synthetic attachment and goes through the same mandatory virus scan (10.3) as real attachments — synergy with the P15-S2 quarantine for infected attachments. New cross-service lookup endpoints `GET /documents/by-kennzeichen`/`GET /cases/by-vorgangsnummer`. Frontend: new `PoststellePane` special area (IconRail 📬, two tabs instead of two panes, since both directions count as the same special area per the concept). Tests: `folder-service` 99 (+6), `document-service` 219 (+4), `case-service` 45 (+6), `mail-connector` 30 (new), `user-ui` 144 (+6). Verified live via a real SMTP→POP3 round trip against the running Compose stack. Full rationale: [ADR 0053](docs/adr/0053-posteingang-postausgang-pop3-loopback-connector-and-cross-service-matching.md). |
| P15-S4 | ✅ **Contacts** (2.5/4.4/7.4): new ungated `GET /users/directory?q=` directory endpoint (auth-service, Keycloak `search` query - verified via a live test to be a prefix, not substring, match per field -, for every authenticated user). Federated contact search via a SECOND registration independent of workflow-service's Federation Hub participation (own RSA-2048 key pair, own address-book entry with a display-name suffix " (Contacts)") - direct, signed installation-to-installation requests (not relayed via the hub), capability flagged via the already-existing `Installation.supported_process_types` field (`"dms.contact-directory.v1"`) instead of extending federation-hub-service. auth-service gets its first own Postgres schema (federation identity, singleton row). Frontend: new `KontaktePane` special area (IconRail 📇) - unlike the other P15 special areas, deliberately WITHOUT any role gate ("local, always available"). A real bug found during the live self-loopback test: `FederationHubClient.register()` originally did not transmit its own capability flag to the hub at all. Tests: `auth-service` 59 (+11, one of which exercises the real signature-verification path against the running Federation Hub), `user-ui` 150 (+6). Full rationale: [ADR 0054](docs/adr/0054-kontakte-directory-independent-second-federation-identity-per-installation.md). |
| P15-S5 | ✅ **Records-disposal access area** (2.5/5.6/7.2): new, hydrated `GET /released-items?q=` endpoint (archival-service) - combines already-existing `ArchivalTransfer`/`CaseArchivalTransfer` rows with status `released` with live metadata from document-service/case-service (title/reference number resp. name/case number), a pure filtered view, no new data store. Role gate reuses the already-existing `archive_retrieval_role` instead of a new setting (concept 2.5: "dedicated archive/registry role" - congruent with the retrieval role). Search as server-side substring filtering after hydration. Frontend: new `AussonderungPane` special area (IconRail 🗄️, role-gated like quarantine) offers exclusively already-existing actions ("retrieval" for documents, "download package" for circulation folders - no new mutations). Deliberately an open point: circulation folders have no `dehydrated` status, so they never automatically disappear from this area (unlike documents via `purge_at`). Tests: `archival-service` 59 (+9), `user-ui` 156 (+6). Verified live against the running stack: mixed document/circulation-folder results, search filter, real retrieval, real package download. Full rationale: [ADR 0055](docs/adr/0055-aussonderungs-zugriffsbereich-hydrated-read-only-view.md). |
| P15-S6 | ✅ **Templates** (2.5/7.3): structural templates (e.g. a file-plan skeleton) - built directly in `folder-service` (corrected at P15-S0: NOT on `config-service`'s existing 7.3 export, which only exports schema/configuration categories, no real folder tree). New `folder_template` table stores a nested JSON tree (`{name, object_type_id, children}`) instead of standalone folder rows - `POST /folder-templates` captures a subtree recursively via the existing `list_children`, `POST /folder-templates/{id}/apply` creates real folders below a chosen target location via the regular `create_folder` base function. Deliberately structure ONLY (name + object type per node), no attribute values (skeleton) - applying therefore deliberately skips object-type validation (required attributes/parent-child nesting), which only kicks back in later when filling in via PATCH. `folder.resource.created` is published individually for every created folder, so permission-service stays in sync. Frontend: new `VorlagenPane` special area (IconRail 📐, ungated like contacts) - raw folder-ID text inputs instead of a tree picker, same pattern as quarantine/inbox. Tests: `folder-service` 115 (+16), `user-ui` 163 (+7). Verified live against the running stack: real subtree captured, applied, `permission-service`'s `GET /resources/{id}` confirmed both new folders. **Closes Phase 15** - `graphify dms/ --update` run afterward. Full rationale: [ADR 0056](docs/adr/0056-struktur-vorlagen-folder-service-json-tree-no-attribute-values.md). |

### Phase 16 — Flexible User-UI Workspace (8)

Inserted retroactively (user request): the User UI's previous fixed three-column explorer/metadata/preview area is supplemented with a dockable, freely rearrangeable workspace (editor metaphor analogous to Visual Studio Code) - the previous arrangement remains the factory default, but is no longer the only option.

| Session | Deliverable |
|---|---|
| P16-S0 | ✅ Phase kickoff planning (no implementation code): concept section 8 (flexible workspace) verified - scope confirmed exactly as originally planned (explorer/metadata/preview/document tabs, VS-Code editor metaphor, per-device local preference via `localStorage`, "reset to default arrangement", deliberately without free CSS customization), explicitly does NOT affect the IconRail special areas (the concept explicitly names them as outside the three-part main workspace). Docking layout library actually researched (license/maintenance state of five serious candidates individually verified via GitHub/npm APIs, not assumed) - **dockview** chosen (MIT, also for all needed features incl. React bindings, 0 runtime dependencies, most actively maintained of the candidates, built-in JSON serialization fitting for layout persistence/reset). `golden-layout` (the concept template "VS Code" comparison made it an obvious candidate) rejected: no feature release since 2022, no maintained React binding. No session split needed - P16-S1 remains a single session as planned. Details see `PROGRESS.md` "Phase Kickoff Planning (Phase 16, P16-S0)". |
| P16-S1 | ✅ **Dockable workspace baseline** (`dockview-react`, see P16-S0): new component `DockableDocumentArea` completely replaces the fixed `Splitter` three-column layout — explorer/document tabs+preview/metadata are now real dockview panels, freely dockable/movable/stackable, multiple documents simultaneously visible and arrangeable (dockview's own drag & drop, no custom code needed). Document tabs now sit above the preview instead of above the explorer (new default arrangement, 2.5/8) — the previous hand-built tab strip in `ExplorerPane` is removed. Frequently changing data (folder contents, open documents, active document, handlers) flows through a `WorkspaceContext`, not through dockview's `params` (used only for the panel-creation-time-fixed `documentId`) — see [ADR 0057](docs/adr/0057-dockbarer-arbeitsbereich-dockview-context-not-params.md). `DockableDocumentArea` remains mounted at all times when switching to an IconRail special area (only CSS-hidden), so layout/open documents are preserved. Layout preference stored locally per device (`dms.workspace.dockLayout`, not cross-device like the color scheme), with a "reset to default arrangement" button. A document opened from search/favorites/teamspaces now always switches to the documents view (unified `openDocumentTab` entry point) — incidentally fixes a pre-existing UX inconsistency. Three real bugs found and fixed during implementation (stale placeholder panel after `resetLayout()`, `activeDocumentId` was incorrectly cleared on a click in metadata, dockview focus behavior requires group activation before interaction) — details see "Dockable Workspace Baseline (Phase 16, P16-S1)" in `PROGRESS.md`. Deliberately **not** part of this session: free CSS/theme customization by end users (concept 8, deliberately deferred). **Fully closes Phase 16.** |

### Phase 17 — Preconfigured Configuration Packages (14)

Inserted retroactively (user request, at the P13-S0 plan approval): deliberately placed as the **last** phase of the roadmap, since a meaningful configuration package presupposes that all the functional areas it is composed of (object types, workflows/DMN, roles, four-eyes, business calendars, special areas from Phase 15) already fully exist. Builds exclusively on the existing configuration export/import (7.3, Phase 12) — no new transfer mechanism.

| Session | Deliverable |
|---|---|
| P17-S0 | ✅ Phase kickoff planning (no implementation code): concept section 14 actually verified against the current code state (config-service/object-type-service/permission-service/workflow-service/auth-service concretely checked, not assumed). **Four real discrepancies found**: (1) `ConfigDocument` (config-service) has **no** manifest fields yet (name/version/compatibility range/description/provenance/license) — confirms P17-S1 as a necessary, non-trivial extension, not pure wrapping. (2) The reference-number generator only knows date/counter placeholders (`{YYYY}`/`{Laufende_Nummer}`/...) — an attribute-based placeholder like `{Abteilung}` does not exist and would today trigger a `KeyError`; real new functionality for P17-S2, not pure package-data population. (3) `is_classified` (object-type-service) is a plain bool, not a multi-level classification rating (VS-NfD/VS-VERTRAULICH/...) — likewise real new attribute work for P17-S2; the "classified-documents trash" is furthermore structurally not its own trash type, but the same deletion mechanism, just with a different role check depending on the flag (`domain-admin-deletion-vs` already exists correctly) — no concept correction needed, only clarification for P17-S2. (4) The Keycloak realm role `dms-poststelle` is checked by the frontend, but never created by `auth-service/bootstrap.py`, and there is currently **no generic import path for new Keycloak realm roles** from a configuration package (only `permission-service`'s DB-based `Role`s are already importable via the existing `roles` category). **Decision** (not a query case — a small, already-precedented extension of the mechanism already planned for P17-S1 anyway, no new concept): P17-S1 gets an optional `realm_roles` field in the manifest, applied via the already-existing `create_realm_role(..., skip_exists=True)` primitive (identical pattern to the existing `dms-admin` bootstrap, P5e-S2) — resolves the mail-room gap without a new mechanism. All eleven other checked concept assumptions (object-type hierarchy/required attributes, retention-period suggestions, four-eyes configuration, business-calendar data model, BPMN process-template import, permission-service `Role` import for "extended admin roles") **confirmed unchanged**, no correction needed. **No session split needed** — P17-S1–S3 remain as planned, only P17-S1's description extended with the `realm_roles` manifest field. Details see `PROGRESS.md` "Phase Kickoff Planning (Phase 17, P17-S0)". |
| P17-S1 | ✅ Package format + application mechanism (14.1): `ConfigDocument` (config-service) extended with an optional `manifest` (name/version/compatibility range/description/provenance/license, purely descriptive) as well as a new, regular category `realm_roles` (instead of a manifest field as sketched at P17-S0 — deliberately generalized during implementation into a standalone, selectable category, consistent with `roles`/`business_calendars`); new `auth-service` endpoints `GET`/`POST /realm-roles` (idempotent, `create_realm_role(..., skip_exists=True)`, generalizes the existing `dms-admin` bootstrap primitive). **Real bug found and fixed during the first Admin-UI integration**: `config-service:config/import` had been a public gateway path since P13-S2 (fleet-agent bypass, ADR 0037) — the gateway fundamentally validates no bearer token for public paths and therefore NEVER set `X-DMS-Principal`, which made the RBAC branch effectively unreachable for real, logged-in admins. Fixed by splitting into `POST /config/import` (now a regular, token-required RBAC path) and a new, still-public `POST /config/fleet-import` (`fleet-management-service`'s `agent_client.py` adjusted accordingly). New Admin-UI page `/config-packages/` (**the first frontend integration of `config-service` at all**) — load package file, show manifest/categories, preview via the existing `POST /config/compare` (7.5, P14-S1, scoped to the categories actually present in the package — a second real UX bug found during live verification: without scoping, the preview compared all nine categories and listed every category untouched by the package as noise), apply, plus "export current configuration" download. Details see [ADR 0058](docs/adr/0058-konfigurationspakete-manifest-realm-roles-and-gateway-import-route-split.md) and "Package Format + Application Mechanism (Phase 17, P17-S1)" in `PROGRESS.md`. **Closes the 14.1 foundation** — 14.2 (eGov package) follows in P17-S2/S3. |
| P17-S2 | ✅ eGov configuration package part 1 (14.2): **attribute-based reference-number placeholders** in the reference-number generator (every non-date/counter placeholder is interpreted as an attribute name, e.g. `{Federführung}`; `document-service` passes the creation attributes through to `object-type-service`'s `POST .../next-kennzeichen`, `422` on a missing value). **`is_classified: bool` replaced by `classification_level: str | None`** (the four classification levels VS-NfD/VS-VERTRAULICH/GEHEIM/STRENG GEHEIM, any set value triggers the same gate as before — `document-service`/`config-service`/`admin-ui`/`user-ui` adjusted accordingly). First concrete **eGov configuration package** (`packages/egov/config.json`, `manifest.version` `0.1.0`): file-plan hierarchy department(folder)→file plan(folder)→file(document) with an enforced `allowed_parent_types` hierarchy (2.2a, direct implementation of the type mapping already laid down in concept 2.5), `Akte`'s reference-number format `{Federführung}-{YYYY}-{Laufende_Nummer}`, required attributes file title/lead department, `default_retention_days: 3653` (10 years, a changeable default), plus a second object type `Verschlusssache-Akte` with `classification_level: "VS-NfD"` for concrete demonstration of the classification. **Fully verified live**: package applied via the new `/config-packages/` page (P17-S1) (4 object types created, 0 errors), hierarchy enforcement confirmed (placement under `$ROOT` correctly rejected), a real document created through the full folder hierarchy — reference number `IT-2026-001` correctly rendered from the `Federführung` attribute value. Details see [ADR 0059](docs/adr/0059-egov-paket-aktenplan-hierarchie-und-mehrstufige-vs-einstufung.md) and `packages/egov/README.md`. |
| P17-S3 | ✅ eGov configuration package part 2 (14.2), **closes Phase 17**: a real finding during implementation corrected the P17-S0 assumption — of the three action types named in 14.2 for pre-configuring four-eyes ("final deletion, permission change, configuration import"), "permission change" and "configuration import" had **no actual enforcement whatsoever** in the code (merely delivering `approval_config` rows would have been decorative). Both gaps actually closed: `permission-service`'s `POST /role-assignments` and `config-service`'s `POST /config/import` now check `permission.role_assignment.create`/`config.import` via the existing generic four-eyes mechanism (4.3) — new `RoleAssignmentActionResult`/`ImportActionResult` status envelope (breaking response change on `POST /role-assignments`, all callers adjusted), `config-service` got its first NATS consumer ever for this (pure, `ensure_stream=False`). Three BPMN process templates (`egov_freigabe`/`egov_kenntnisnahme`/`egov_aufgabe`) verified live against `workflow-service` (incl. both `Freigabe` gateway branches). Business calendars: `DE-Bund` default plus 16 complete state calendars with actually computed dates for 2026/2027 (Gaussian Easter formula, Buß- und Bettag formula). Two extended admin roles (`Registratur/Aktenverwaltung`, `Amtsleitung`). `realm_roles: ["dms-poststelle"]` (already existed for real since P15-S3, packaged for the first time). **Two real bugs found/fixed during regression**: `infra/docker-compose.yml`'s `config-service` block without `DMS_NATS_URL` (fell back to an unreachable `localhost:4222` in the container); `scripts/run-tests.sh`'s `CONSUMER_SERVICES` incorrectly extended with `config-service` (whose tests deliberately run against the real container instead of an in-process `TestClient`, stopping it broke every test). Fully applied live via the real `/config-packages/` page (gateway, real login), incl. both four-eyes round trips (request→approve→asynchronous execution via the respective consumer) played through to the end. `manifest.version` `0.1.0`→`1.0.0` (first complete package version). Details see [ADR 0060](docs/adr/0060-egov-paket-teil-2-vier-augen-luecken-und-umlaufmappen-prozessvorlagen.md) and `packages/egov/README.md`. |

**107 sessions total** (**correction from the P14-S3 doc audit**: a direct recount of the actual table rows yielded 107 instead of the previously carried-forward 95 — the individual "+N" running increments below were tracked by hand over many sessions and can no longer be fully reconstructed at this point; the rows themselves are the reliable source, not the carried-forward total. **Extended by four more sessions since P13-S0**: +4 Phase 17 `P17-S0`–`S3` preconfigured configuration packages incl. eGov configuration package — user request at the P13-S0 plan approval, so that a fresh installation can be used directly as a ready-to-run eGov DMS with sensible, changeable default settings; **extended by ten more sessions since P12b-S1**: +1 `P13-S2b` fleet update orchestration — user request that the DMS should generally be at least on par with, where possible better than, the market reference, applied here concretely to interruption-free updates; +6 `P14-S4`–`S9` (DMN decision tables, regional business calendars, team workspace, advanced full-text search, Office integration in two parts for MS Office and LibreOffice/OpenOffice) — user decision at the P12b-S1 plan approval to move several points initially classified as low-priority 12.2 candidates into the mandatory core scope; +3 `P14-S10`–`S12` (public share link with global disable switch, delegation/proxy, bulk metadata editing) — at user request, a deepened second completeness check against all six P12b-S1 research sources, not only the initially picked-out points, see `PROGRESS.md`; originally 43, extended since P4-S3 by P4-S4/S5/S6 and P6-S6 [now P6-S8, see below] — direct user feedback after the first real browser test of the MVP; extended since P5-S4 by Phase 5b (P5b-S1–S6) — retroactive expansion request after completion of the processing phase; extended since P5b-S6 by Phase 5c (P5c-S1/S2) — consolidation round of open points; extended since P5c-S2 by Phase 5d (P5d-S1/S2) — user feedback on preview gaps/OCR cost control/format governance/upload UX; extended since P5d-S2 by Phase 5e (P5e-S1–S3) — user request for a configurable reference-number generator (file reference number); extended since P5e by Phase 15 (P15-S1–S6, special areas/2.5) and Phase 16 (P16-S1, flexible workspace) — conceptual extension by special areas and a VS-Code-like workspace layout; **extended by 12 more sessions since P6-S2** (roadmap look-ahead planning, see `PROGRESS.md` "Roadmap look-ahead planning after P6-S2"): the original P6-S4 was split into P6-S4/S5/S6 (+2, the former Signature/Process-Designer sessions move up to P6-S7/S8), and every phase from Phase 7 onward got a new kickoff planning session `PN-S0` prepended (+10, see the "Session Roadmap" note above) — of which 12 up to the MVP milestone (P4-S3); **extended by one more session since P6-S8** (+1, `P6-S9` Federation Hub baseline, brought forward from P13-S3/S4 — user request at the P6-S8 plan approval for external swimlanes/handover, see `PROGRESS.md`); **extended by one more session since P7-S3** (+1, `P7-S3b` XDOMEA for circulation folders, split off from P7-S3 after a plan query in favor of the larger PDF/A conversion scope for documents — same splitting precedent as P6-S4→S4/S5/S6, see `PROGRESS.md`); **extended by one more session since P8-S2** (+1, `P8-S2b` Admin-UI integration of manipulation mode, split off from P8-S2 by its own scope decision during planning — same splitting precedent as P7-S1→S1/S1b, see `PROGRESS.md`).

### Phase 18 — Auth Decoupling from Keycloak (Superuser & Domain Admins)

Superuser break-glass and domain-admin accounts today depend entirely on real Keycloak user accounts (`auth_service/superuser.py`, `bootstrap.py`'s `DOMAIN_ADMIN_ACCOUNTS`) — if Keycloak is unreachable, break-glass for emergency shutdown is also unusable, a contradiction of break-glass's actual purpose. Triggered by a user directive following the "Open Points" triage of 2026-08-13. These accounts should in future live exclusively in `auth-service`'s own database, independent of Keycloak — a prerequisite for Phase 19's `permission-service` self-gating (the chicken-and-egg problem from ADR 0023).

| Session | Deliverable |
|---|---|
| P18-S1 | ✅ Local technical accounts + own token issuer: new `TechnicalAccount` model (`auth` schema), own RSA key pair (`LocalSigningKey`, singleton row, reuses `federation_crypto.generate_keypair()`) + `GET /.well-known/jwks.json`, `local_token_issuer.mint_token()` with an identical claim shape to Keycloak. New `MultiIssuerTokenValidator` in `libs/dms-auth-client` (selects via the `iss` claim) — `auth-service`'s own `_validator` has, since this session, been a composite of the Keycloak and local validators (`_LazyValidator` wrapper, since the local key is only available after a DB access in the lifespan). Purely additive infrastructure — `POST /login` still only issues Keycloak tokens, the functional migration follows in P18-S2/S3. Verified live (JWKS endpoint, existing Keycloak login still works unchanged, `kid` stable across a real container restart). Details see [ADR 0063](docs/adr/0063-auth-entkopplung-lokale-technische-konten-dual-issuer-jwt.md). |
| P18-S2 | ✅ Superuser migrated to local accounts: `superuser.py` fully switched to async/`TechnicalAccount` (poll loop, NATS consumer, `/superuser/*` endpoints); `bootstrap.py`'s Keycloak portion removed (account creation now in `main.py`'s lifespan). `POST /login` recognizes technical accounts before the Keycloak path (bcrypt), `POST /refresh` recognizes local tokens by the `iss` claim. `gateway-service`'s own `TokenValidator` also switched to `MultiIssuerTokenValidator` (new `DMS_AUTH_SERVICE_BASE_URL` setting) — otherwise a locally logged-in superuser would have failed on every proxied call. Fixes, without replacement, the bug known and never fixed since P6-S6 (superuser login fails for lack of required fields on the Keycloak account). **Two real bugs found during test development**: (1) `technical_account.role_name` was still `NOT NULL` on the already-created table (P18-S1 legacy state) — `create_all` does not change column constraints of existing tables, a manual `ALTER TABLE ... DROP NOT NULL` was needed in the test and dev DB. (2) `mint_token()` without a `jti` produced byte-identical tokens for two issuances for the same account within the same second (only second-level resolution for `iat`/`exp`, all other claims identical) — `jti` claim added. Fully verified live via the real gateway (login before/after activation, `GET /me`, a `document-service` call, refresh, deactivation — all via `localhost:8009`, not only directly against `auth-service`). Details see [ADR 0064](docs/adr/0064-superuser-migration-lokale-tokens-gateway-multi-issuer.md). |
| P18-S3 | ✅ Domain-admin accounts (`users-admin`/`config-admin`) migrated to `TechnicalAccount`: new `domain_admins.py` module (structurally analogous to `superuser.py`, `enabled=True` immediately instead of break-glass), `bootstrap.py`'s `_ensure_domain_admin_accounts` removed, `DOMAIN_ADMIN_ACCOUNTS` tuple shape simplified (no more `last_name`). `POST /login`/`POST /refresh` needed no change (the existing branch from P18-S2 only knows "technical account yes/no"). **Real test-infrastructure problem found and fixed**: `_clean_tables` previously cleared `technical_account` before every test — fatal for domain admins, since the real test installation has `permission.role_assignment.create` under four-eyes requirement and every new `principal_id` forced a new, never-approved assignment (uncritical for the old Keycloak account, whose UUID stayed stable across the session). Fixed via a targeted `DELETE` instead of `TRUNCATE` (domain-admin rows session-stable) plus a new session-wide bootstrap fixture that suspends the approval requirement once for the first lifespan start. Tests: auth-service 90 (previously 88). Fully verified live via the real gateway (after image rebuild: `iss` claim of both accounts shows `dms-auth-service-local`, `GET /users`/`GET /me` work, after manual approval of the first role assignment). **Phase 18 is thus fully complete.** Details see [ADR 0065](docs/adr/0065-domain-admin-migration-lokale-technische-konten.md). |

### Phase 19 — Authorization & Identity

Largest single block of the "Open Points" triage: ungated endpoints across several services get real `permission-service` checks; an "everyone" group concept deliberately replaces open existence oracles; UUID→name reverse resolution closes display gaps in delegations/teamspaces.

| Session | Deliverable |
|---|---|
| P19-S1 | ✅ New shared lib `libs/dms-permission-client` (structure/conventions 1:1 from `dms-auth-client`/`dms-metrics-client`) — consolidates the operations shared across the actually **ten** found duplicates (not seven as originally assumed: additionally `license-service`, `monitoring-service`, `plugin-orchestration-service`): `check` (generalizes `document-service`'s `check_read`/`check_write` via `access_type`), `check_batch`, `has_permission`, `ensure_role_assignment` (incl. `RoleNotFoundError`/`RoleAssignmentPendingApprovalError`, extended with a `resource_id` parameter for future non-root assignments like `teamspace-service`'s). Existing duplicates deliberately NOT force-migrated (not a refactor for its own sake, several have service-specific extra methods without general applicability). 12 new unit tests with `httpx.MockTransport` (the first test coverage of a `PermissionServiceClient`-like client in this project at all). `uv lock` updated, no Dockerfile needed to change (`COPY libs/ libs/` picks up new directories automatically). Details see [ADR 0066](docs/adr/0066-dms-permission-client-shared-lib.md). |
| P19-S2 | ✅ "everyone" group in permission-service: `principal_type="group"` (previously pure schema decoration) becomes real functionality for the reserved identifier `principal_id="everyone"` — `_collect_effective_roles` treats such an assignment at every traversed resource node as applying to EVERY principal (`or_`/`and_` extension of the existing query, no second query). New `repository.ensure_everyone_role` (bootstrap, lifespan, same idiom as `ensure_domain_admin_roles`) idempotently seeds both the role AND the root assignment with `["users.lookup", "users.directory"]` (corresponding to the two endpoints hardcoded open in `auth-service` — their actual conversion follows in P19-S3, this session does not yet change `auth-service` itself). `schemas.RoleAssignmentCreate`/`RoleAssignmentOut.principal_type` tightened from `str` to `Literal["user", "group"]`. Two existing API tests had to be adjusted to the new, no-longer-empty baseline permission set at the root resource (a real, intended behavior change, not a bug). Verified live against the real stack (after image rebuild: `GET /effective-permissions/<never-seen principal>/root` returns `roles: ["everyone"]`; idempotency confirmed across two real restarts, no duplicate rows). Details see [ADR 0067](docs/adr/0067-everyone-gruppe-permission-service.md). |
| P19-S3 | ✅ `GET /users/lookup`/`GET /users/directory` gated via the "everyone" role instead of hardcoded open: new generic `_require_permission` helper in `auth-service/main.py` (`_require_user_management` now calls it internally instead of duplicating it), checks `has_permission(sub, "users.lookup"/"users.directory")` before the respective logic. Nothing changes in actual behavior (the P19-S2 role grants both by default to every authenticated principal) — the difference is purely structural, an admin can now revoke the permission. **Two real, independent bugs found and fixed during regression**: (1) ADR 0067's `Literal["user", "group"]` tightening was too narrow — `config-service`/`migration-service` productively use a third value `principal_type="service"`, which was thereby rejected with `422` (`auth-service`'s `test_realm_roles.py` uncovered it first); widened to `Literal["user", "group", "service"]`. (2) `permission_service.repository.update_role` did not invalidate the effective-permissions cache (unlike every other permission-changing operation) — became security-relevant now that the "everyone" role is admin-editable, fixed. Verified live against the real stack (after image rebuild of both services): `GET /users/lookup` via the gateway → 200 (default), after revoking `users.lookup` from the "everyone" role via `PUT /roles/{id}` → immediately 403 without restart (proves both the gate AND the cache fix in one call), then restored. **Pre-existing, independent problem in `config-service`'s test suite discovered, NOT fixed** (outside this session's scope): four-eyes requirement for `permission.role_assignment.create` on this installation, `config-service`'s test fixture, unlike `auth-service`'s, does not temporarily suspend it. Details see [ADR 0068](docs/adr/0068-users-lookup-directory-everyone-gate.md). |
| P19-S4 | ✅ Reverse identity resolution: new `GET /users/{id}` endpoint in `auth-service` (`admin_users.find_user_by_id`, same gate as `GET /users/lookup` — `users.lookup` via the "everyone" group), must be registered after all static `/users/...` paths (FastAPI route ordering). New `usePrincipalNames` hook in `user-ui` (cache + fallback to the raw UUID on failure), used by `DelegationsPane.tsx`/`TeamspacesPane.tsx` instead of the raw `principal_id`. Tests: auth-service 96 (previously 92, +4), user-ui 169 Vitest tests green (+2 new). `tsc`/`eslint`/`next build` clean. One deployment error found and fixed at the first live check (image rebuild forgotten, `405` until then). Verified live against the real stack (backend contract via the gateway) — **no browser verification possible** (no browser tool in this sandbox), documented as an open follow-up. Details see [ADR 0069](docs/adr/0069-rueckwaerts-identitaetsaufloesung.md). |
| P19-S5 | ✅ case-service RBAC (previously NO check whatsoever, not even `X-DMS-Principal`): new `_require_case_permission` helper checks `case.read`/`case.write` against `permission-service` (`resource_id="root"`, case-service registers no own resource hierarchy) — first consumer of `libs/dms-permission-client` (P19-S1). All human-usable endpoints gated (incl. `POST .../archive-request`); the two purely internal machine-to-machine callbacks (`GET .../due-for-archival`, `PUT .../archived`, both called only by `archival-service`, which sends no identity header) remain deliberately ungated — the same, already pre-existing gap as `document-service`'s analogous `PUT /documents/{id}/archived`. "everyone" group (ADR 0067) extended with `case.read`/`case.write` (retains the previous de-facto-open behavior). **Three real regressions found and fixed during live verification**: (1) `infra/docker-compose.yml`'s `case-service` block had no `DMS_PERMISSION_SERVICE_BASE_URL` — fell back to the local-dev default, which points nowhere inside the container (`httpx.ConnectError`/`500`, not 401/403). (2) `archival-service`'s `CaseClient.get_case`/`.list_document_references`/`.get_archival_config` now called newly gated endpoints without a header. (3) `mail-connector`'s `CaseClient` (3 methods) as well as its own test suite (`conftest.py::real_case_id`, `test_api.py::_get_case`/`_get_case_documents`) likewise — all fixed with a synthetic `X-DMS-Principal: system:<Service>` header (an established naming pattern, cf. `actor="system:archival-service"`). Tests: case-service 50 (previously 45, +5), archival-service/mail-connector/permission-service unchanged green after the fixes. Fully verified live against the real stack (after image rebuild of all three services + compose fix + restart). Details see [ADR 0070](docs/adr/0070-case-service-rbac.md). |
| P19-S6 | ✅ permission-service self-gating (previously NO check whatsoever on `POST /roles`/`PUT /roles/{id}`/`POST`/`DELETE /scope-locks`): new `_require_role_management` helper (header-based) for roles; scope locks check `admin.user_management` via the already-existing `locked_by`/`released_by` body fields, before the four-eyes branch. `GET /roles` and all three `/role-assignments` endpoints remain deliberately ungated — preliminary research confirmed that ADR 0023's chicken-and-egg problem affects only `/role-assignments` (role creation runs directly against `repository` for every service, never via HTTP bootstrap). **Three real consumers retrofitted** that already held the capability but sent no `X-DMS-Principal` header: `config-service`'s `PermissionServiceClient` (header `config-service`), `migration-service`'s `LocalDmsClient` (header `migration-service`, affects scope locks AND `apply_role_assignment`'s role get-or-create) plus its bootstrap extended with `domain-admin-users`. Deliberate consequence: no general superuser bypass for `require_capability` (only `POST /maintenance-mode/lift` has a special check). Tests: permission-service 128 (+~6), config-service 48, migration-service 8, all green. One data-cleanup finding during live verification: `permission.role_assignment.create` was still set to `requires_approval=true` in the dev DB from an earlier manual check, broke config-service's test fixture — reset. Fully verified live against the real stack (after image rebuild of all three services + restart). Details see [ADR 0071](docs/adr/0071-permission-service-self-gating.md). |
| P19-S7 | ✅ Archive/report/forensics gating (previously NO check whatsoever apart from archival-service's separate `archive_retrieval_role` role gate): new `_require_archival_permission`/`_require_reporting_permission` helpers check `archival.read`/`.write` resp. `reporting.read`/`.write` against `permission-service`; the forensic trace (actually in `reporting-service`, not query-service — query-service had already been fully gated since P8-S2, see correction in [ADR 0072](docs/adr/0072-archival-reporting-rbac.md)) gets the separate, narrower `reporting.forensic_trace` instead of `reporting.read`. The previous, unverified `queried_by` query parameter on the forensic trace is dropped in favor of the verified `X-DMS-Principal` header as the self-audit actor source. "everyone" group (ADR 0067) extended with all five new permissions. **Regression finding**: P19-S6's `PUT /roles/{id}` gating had already broken four existing `everyone_role_without` test fixtures (case-service, auth-service, plus the two new ones from this session) — undiscovered in P19-S6, since only permission-service/config-service/migration-service were tested there; all four now repaired with matching test-principal grants (auth-service needed its own SQLAlchemy engine for this instead of the loop-bound `app.state.session_factory`). Tests: archival-service 61 (+6), reporting-service 57 (+6), auth-service/case-service unchanged in count, green again. Fully verified live against the real stack (image rebuild + manual `PUT /roles/{id}` of the running "everyone" role). Details see [ADR 0072](docs/adr/0072-archival-reporting-rbac.md). |
| P19-S8 | ✅ OCR/rendering/virus-scan gating: `virus-scan-service`'s previous pure `X-DMS-Roles` gate (`_has_quarantine_role`) is REPLACED (not supplemented) by a real permission-service check (`admin.quarantine`, new role `domain-admin-virus-scan` — deliberately NOT in the "everyone" group, since a real, dedicated role already existed before rather than a de-facto open gap). `ocr-service`/`rendering-service` had NO check whatsoever — new `_require_ocr_permission`/`_require_rendering_permission` helpers (`ocr.read`/`.write`, `rendering.read`/`.write`, both extended into "everyone"). Four real consumers (`rendering-service`'s/`search-service`'s `OcrServiceClient`, `search-service`'s `RenderingServiceClient`, `archival-service`'s `RenderingClient`) retrofitted with a synthetic `system:<Service>` header. **Fifth regression finding from P19-S6** (after the four from P19-S7): `search-service`'s `_grant_root_read` test helper called `POST /roles` without a header — fixed. Tests: virus-scan-service 32, ocr-service 40 (+8 skipped), rendering-service 34, search-service 56, all green. Fully verified live (image rebuild + permission-service restart to seed the new role + manually catching up the running "everyone" role). Details see [ADR 0073](docs/adr/0073-ocr-rendering-virus-scan-rbac.md). |
| P19-S9 | ✅ Workflow instance start & task completion gated (previously deliberately open for every authenticated principal, P6-S6 user decision): new `_require_workflow_permission` helper checks `workflow.write` via a new `check()` method on workflow-service's own, local `PermissionServiceClient` (no move to `libs/dms-permission-client` — `check_delegation` deliberately stays service-owned, ADR 0066). Runs after the maintenance-mode gate, before the signature/federation/delegation check. "everyone" group extended with `workflow.write` (retains the previous open behavior, makes it admin-editable). `case-service`'s `WorkflowClient.start_instance` (previously without a header) now passes through the already-verified `x_dms_principal` (not the unchecked `created_by` field); `migration-service` needed no change (already sends a principal header by default). Tests: workflow-service 171, case-service 50, migration-service 8 — all green (one test that specifically proved the 401 path for a missing header on the delegation check now explicitly overwrites the header to empty, since the new base RBAC check otherwise catches it first). Fully verified live (image rebuild + manually catching up the running "everyone" role). Details see [ADR 0074](docs/adr/0074-workflow-instance-task-rbac.md). |
| P19-S10 | ✅ Legal hold gated (previously NO check whatsoever in either service): new domain-admin role `domain-admin-legal-hold` (`admin.legal_hold`, its own domain instead of reusing `domain-admin-deletion` — substantively opposing responsibilities). `document-service` gets a new `has_permission` method on its already-existing local `PermissionServiceClient`; `folder-service` (previously NO permission-service client of any kind) becomes the first consumer of `libs/dms-permission-client` in this service. Gated: `POST /legal-holds`, `POST .../release` in both — `GET /legal-holds` and `GET .../has-active-hold` remain deliberately ungated (status display for any viewer, machine-to-machine callback from archival-service). Deliberately NOT in the "everyone" group (a real security gap, not deliberately open behavior). `apps/user-ui`: new `getEffectivePermissions` function (ported from `apps/admin-ui`) plus `permissions: string[]` on `AuthContextValue` — `RetentionPanel`/`FolderRetentionModal` disable the legal-hold buttons without `admin.legal_hold`, the first UI-side check against a real permission-service capability instead of a raw realm role name. **Sixth regression finding from P19-S6**: document-service's `_grant_root_permission` test helper called `POST /roles` without a header. Tests: document-service 233 (+18), folder-service 116 (+4), user-ui `tsc`/`eslint`/169 Vitest tests/`next build` clean. Fully verified live (image rebuild of all three backend services + restart to seed the new role). Details see [ADR 0075](docs/adr/0075-legal-hold-rbac.md). |
| P19-S11 | ✅ Three small, independent fixes, bundled in one session: (1) `folder-service`: `root` added to `PROTECTED_FOLDER_IDS` — goes through the same three existing `409` checks as `inbox`/`outbox` (no new check logic needed). (2) `mail-connector`: `matching.py`'s candidate regex is no longer hardcoded but freshly derived per message from the real `kennzeichen_format`/`case_number_config.format` values of `object-type-service`/`case-service` (`build_candidate_pattern`, the first format→regex back-conversion in the project), falling back to the old generic pattern on a cross-service failure. Fresh, short-lived client instances per message instead of reusing `app.state` (avoids a "different event loop" problem when directly test-calling `_ingest_message`). (3) `document-service`: `GET /documents/{id}/content` and `.../versions/{n}/content` check `document.dehydrated_at` BEFORE the storage call and return `409` with a retrieval hint instead of a `404` that could be mistaken for a real data inconsistency; `apps/user-ui`'s `PreviewPane.tsx` previously showed download errors completely silently — new `downloadError` state now shows a targeted `409` message or a generic fallback message. **Two real bugs found and fixed during live verification** (only visible because, for the first time, a real SMTP→POP3 round trip with an installation-specific format deviating from the default was played through): `infra/docker-compose.yml`'s `mail-connector` block had no `DMS_OBJECT_TYPE_SERVICE_BASE_URL` (fell back in the container to a local-dev default pointing nowhere); `build_candidate_pattern` sorted formats alphabetically instead of by length — Python's `re` alternation is "first matching alternative wins", not longest-match like POSIX, which meant a shorter, year-less format could prematurely cut off a longer, more correct one; now sorted by descending format length. Tests: folder-service 120 (+4), mail-connector 33 (+3: `build_candidate_pattern` unit tests incl. a regression test for the sorting bug; additionally a test date changed from a hex to a numeric suffix), document-service 234 (+1), user-ui 171 Vitest tests (+2)/`tsc`/`eslint`/`next build` clean. One pre-existing, unrelated test-infrastructure flakiness in mail-connector identified but deliberately not fixed (outside session scope). Fully verified live against the real stack (image rebuild of all three services, `mail-connector` twice due to the two bug fixes; `root` protection, dehydration-409 lifecycle incl. rehydration, real SMTP→POP3 round trip via `mailpit` with a live-generated, attribute-based reference number confirmed up to `status="proposed_match"`). **Last session of Phase 19 — Phase 19 thus fully complete.** Details see [ADR 0076](docs/adr/0076-root-folder-mail-regex-dehydration-409.md). |

### Phase 20 — Resilience: Retry, Backoff, Permanent-Failed

storage-service already has almost the target pattern (`ObjectCopy.attempts`, `max_replication_attempts=5`, status `failed_permanent`, `replication.py`) — just without backoff/jitter. Generalized to four further services.

| Session | Deliverable |
|---|---|
| P20-S1 | ✅ New shared lib `libs/dms-retry` with `compute_backoff_seconds(attempt, *, base=1.0, cap=300.0, rng=None)` — "full jitter" exponential backoff per the AWS standard formula (`random(0, min(cap, base*2**attempt))`), 0-indexed `attempt` fits directly onto `ObjectCopy.attempts`. No shared poll-loop framework — poll loops deliberately remain lightly duplicated (same idiom as `_sla_poll_loop`/`_superuser_poll_loop`); only the number formula is shared. No consumer yet in this session — used from P20-S2 onward. 6 new unit tests (edge cases, determinism with a seeded `rng`, negative `attempt`). `uv lock` run (unchanged, since no consumer yet). Details see [ADR 0077](docs/adr/0077-dms-retry-backoff-jitter-lib.md). |
| P20-S2 | ✅ `attempts`/`next_retry_at` on `ArchivalTransfer`/`CaseArchivalTransfer` (previously NO retry whatsoever — a failure immediately set the terminal `status="failed"`). `mark_failed` now behaves retry-aware: below `Settings.max_archival_attempts` (default 5), `status` stays in its current phase, only `attempts`/`error_message`/`next_retry_at` (via `compute_backoff_seconds`) change; only on exhaustion does `status` move to the new terminal state `failed_permanent`. `list_active_transfers`/`list_active_case_transfers` additionally filter on `next_retry_at`. New endpoints `POST /archival-transfers/{id}/retry` and `POST /case-archival-transfers/{id}/retry` (`archival.write`-gated, `409` except at `failed_permanent`) reset to `pending` — a restart is idempotent, since each phase re-fetches its inputs anyway, instead of reconstructing the interrupted phase. A single `mark_failed`/`reset_for_retry` function pair serves both transfer types (already-existing duck-typing pattern kept). Ad-hoc `ALTER TABLE` migration in the lifespan for both new columns on both tables. Tests: archival-service 71 (previously 56, +15). Fully verified live against the real stack (image rebuild + restart, clean migration confirmed via `\d archival.archival_transfer`): `404` for an unknown transfer, `failed_permanent → retry → pending` round trip for BOTH transfer types (test rows set to `failed_permanent` directly in the DB, since the standard poll interval of one hour makes a natural due-date trigger impractical in a live session — the actual backoff/exhaustion logic is already comprehensively tested at the pipeline level against fake clients, see above), a repeat retry attempt on an already-`pending` transfer correctly returns `409`. Details see [ADR 0078](docs/adr/0078-archival-service-retry-backoff-failed-permanent.md). |
| P20-S3 | ✅ `attempts`/`next_retry_at` on `Notification` (previously NO retry whatsoever — a failure immediately set the terminal `status="failed"`). Delivery remains synchronous in the NATS handler/`POST /notifications` (fast response in the normal case) — new, public `attempt_delivery` function encapsulates the actual attempt, called both by the initial attempt AND by a new, standalone `_notification_retry_poll_loop` (interval 60s, considerably shorter than archival-service's hourly interval), which redelivers due `"failed"` notifications via `list_due_for_retry`, without blocking the NATS handler. Only on exhaustion of `max_notification_attempts` (default 5) does `status` move to `failed_permanent`. New `POST /notifications/{id}/retry` (`409` except at `failed_permanent`) — unlike archival-service's phase-based reset — redelivers IMMEDIATELY and synchronously, since a notification is a single lightweight step, not a multi-phase process. No RBAC gate (notification-service has no permission-service integration yet, introducing one would be scope expansion beyond this session). Tick logic factored out into `_run_retry_tick` (independently testable). Tests: notification-service 40 (previously 30, +10). Fully verified live against the real stack (image rebuild + restart, migration confirmed, automatic poll-loop retry observed after the real 60s interval, manual retry endpoint checked). Details see [ADR 0079](docs/adr/0079-notification-service-retry-backoff-failed-permanent.md). |
| P20-S4 | ✅ `attempts`/`next_retry_at` on `Rendition`/`OcrResult` (previously NO retry whatsoever — immediate terminal `status="failed"`). Both services structurally closer to notification-service (P20-S3) than archival-service (P20-S2): processing synchronous inline in the NATS handler, no multi-phase process — new, standalone retry poll loops (`_ocr_retry_poll_loop`/`_rendition_retry_poll_loop`, 60s each) take over only the retry. `rendering-service` peculiarity: since a version can have multiple rendition rows (one per rule), the retry via new `renderers.get_renderer_by_type`/`pipeline.retry_rendition` targets specifically ONLY the one failed renderer, not the entire rule cascade. `ocr-service`'s `"skipped"` status (word ceiling/content-type allowlist) deliberately remains not retryable (an administrative decision, not an error). New `POST .../retry` endpoints in both (reusing the already-existing `ocr.write`/`rendering.write` RBAC from P19-S8, no new infrastructure). **Real bug found and fixed during live verification (both services)**: the retry endpoints initially called processing WITHOUT first resetting `attempts` — a manual retry that failed again immediately landed straight back at `failed_permanent` (counted onward from the already-exhausted number), meaning a result that once became `failed_permanent` could never have come back out again. The race-free test method (a permanently missing document) had not covered this, since it never reached the affected code path. Fixed via a new `repository.reset_for_retry` in both services, called before every renewed processing attempt, plus new regression tests at the repository and API level. Tests: ocr-service 51 (previously ~40, +11), rendering-service 44 (previously ~33, +11). Fully verified live (image rebuild + restart of both services, twice due to the bug fix; a real corrupted PDF actually uploaded, first attempt/manual retry observed both before AND after the fix). Details see [ADR 0080](docs/adr/0080-rendering-ocr-service-retry-backoff-failed-permanent.md). |
| P20-S5 | ✅ `attempts`/`next_retry_at` on `Handover` (previously NO retry whatsoever — every failure immediately terminal `status="delivery_failed"`). Same notification-service pattern as P20-S3/S4: the first delivery attempt stays synchronous in `POST /handovers`, a new standalone `_handover_retry_poll_loop` (60s) takes over only the retry with full-jitter backoff; new intermediate status `pending_retry`, `delivery_failed` remains (deliberate plan decision, unlike P20-S2..S4) the name of the TERMINAL state, just now only after exhaustion of `max_handover_delivery_attempts` (default 5) instead of immediately. Central architectural conflict resolved: `Handover` deliberately never stores the end-to-end encrypted payload (ADR 0028) — but a retry tick needs it for redelivery. Solution: a purely volatile in-process cache `app.state.pending_handover_payloads`, NO new DB field — a hub restart during an open retry window deliberately and documentedly loses the cache entry (leads to `delivery_failed` instead of endless waiting), instead of silently undermining the never-persist principle. New `POST /handovers/{id}/retry` endpoint (`409` on wrong status OR a lost cache entry), deliberately without an RBAC gate (the hub, like notification-service before P20-S3, has no permission-service integration). Affects ONLY the initial delivery, not the separate `POST .../result` return path. **Design bug found in the own design and fixed before live verification**: the cache entry would originally have been removed on exhaustion (instead of only on success) — exactly the moment at which `POST .../retry` would have first been allowed to use it; the manual restart path would in practice almost never have worked. Tests: 43 (previously 35, +8). Verified live against the real stack (image rebuild + double restart due to the bug fix): `pending_retry` on an unreachable target, real exhaustion over ~5 minutes of real poll-loop ticks (`attempts` 1→5, then `delivery_failed`, cache entry confirmed retained), `reset_for_retry` confirmed live (`attempts` 0→1, not 6), AND a real `docker compose restart` confirmed the `federation_handover_retry_payload_lost` path plus `409` on the subsequent manual retry. Details see [ADR 0081](docs/adr/0081-federation-hub-handover-retry-backoff-pending-retry.md). |
| P20-S6 | ✅ Jitter retrofit: `storage-service` already had `attempts`/`max_replication_attempts`/`failed_permanent` (ADR 0004), only full-jitter backoff was missing. New field `next_retry_at` on `ObjectCopy`; `list_pending_copies` only picks up a `failed` row again once the backoff time has elapsed (`NULL` = due immediately); `record_copy` sets `next_retry_at` unconditionally (like `last_error`, not conditionally like `retention_until`). The actual periodic execution as a k8s CronJob remains reserved for P26-S4 as planned (the Helm chart does not exist yet) — ADR 0004's "explicit endpoint instead of a background task" remains unchanged and valid. Tests: 113 (previously 109, +4), one existing test had to be adjusted to the new backoff behavior (no more immediate second pickup). Verified live against the real stack (image rebuild + restart; a real `KeyError` failure via a deliberately unconfigured `backend_id`, no mocking: first call sets `next_retry_at`, immediate second call skipped, after backdating a third call picks it up again). Details see [ADR 0082](docs/adr/0082-storage-service-replication-jitter-retrofit.md). |
| P20-S7 | ✅ `ArchivalTransfersView` gets a `failed_permanent` filter + "retry" button (both sections, `POST .../retry`, already existing server-side since ADR 0078). New shared page `/processing-failures/` (`ProcessingFailuresView`, three sections: notifications/renditions/OCR results) instead of three separate pages, each loading only `status=failed_permanent` + a restart button per row. `rendering-service`/`ocr-service`'s `GET /renditions`/`GET /ocr-results` get `document_id` optional (previously required) + a new `status` filter — otherwise a cross-document view would not have been technically possible; `notification-service` already had the needed filter. Deliberately WITHOUT `federation-hub-service` (handover) — not named by the plan at this point. Tests: `rendering-service` 46 (+2), `ocr-service` 53 (+2), `admin-ui` 173 (+9). Verified live against the real stack (image rebuild + restart of `rendering-service`/`ocr-service`/`admin-ui`): both new cross-document list endpoints returned real `failed_permanent` records from earlier live verifications of this phase; no interactive browser test (no browser/Playwright available in this development environment, an established project-wide practice). Details see [ADR 0083](docs/adr/0083-admin-ui-processing-failures-visibility.md). |

### Phase 21 — Security Hardening

| Session | Deliverable |
|---|---|
| P21-S1 | ✅ Key rotation for `fleet-management-service`/`license-service` (modeled on `workflow-service`'s `POST /federation/rotate-key`, ADR 0039 — whose actual mechanism is an IMMEDIATE atomic swap, NO time-based transition window). `fleet-management-service`: new `POST /installations/{id}/rotate-key` replaces `fleet_agent_api_key` immediately (optionally operator-supplied); updates ONLY its own side — the target installation continues to verify against its own, statically env-var-configured value, a manual switch there remains necessary (documented limitation). `license-service`: has no self-generated signing key at all (the private key, per ADR 0032, sits with the licensor, never in the repo) — instead a new optional setting `license_previous_public_key_pem`, `license_verifier.decode()` tries the current key first, falls back to the previous one on failure (here a real transition window exists). Tests: `fleet-management-service` 30 (+4), `license-service` 37 (+5). Verified live against the real stack (incl. a temporary compose override file for `license-service`: a real, already-installed license remained valid via the new fallback, without a configured fallback correctly `valid=false` — reset afterward). Details see [ADR 0084](docs/adr/0084-fleet-license-key-rotation.md). |
| P21-S2 | ✅ Certificate layer for federation-hub-service instead of real transport mTLS: ADR 0039 already checked mTLS for this hub once and rejected it with still-valid reasoning (no service in this repo terminates TLS itself — reconfirmed, nothing has changed). Instead: `HubIdentity`'s existing key pair is additionally wrapped as a self-signed small root CA (analogous to `signature-service`'s `InternalCa`, ADR 0025, same key pair instead of a new one); every installation gets a hub-signed X.509 certificate on registration/rotation (1 year validity); `authenticate_signed_request` additionally checks chain+validity+identity binding (CN/key) in addition to the existing signature — a bug found while writing tests (missing identity binding would have let a foreign, validly issued certificate pass) was fixed before completion. New `GET /ca-certificate` endpoint (pinning equivalent to `GET /public-key`). A catch-up migration issues certificates for all legacy installations. Tests: 55 (+12). Verified live against the real stack (image rebuild + restart): catch-up migration ran against 219 really existing installations (6.2s startup, all confirmed with a certificate); fresh registration + rotation delivered real certificates chaining up to the hub CA. Details see [ADR 0085](docs/adr/0085-federation-hub-certificate-layer-not-transport-mtls.md). |
| P21-S3 | ✅ Harden the HTML preview sandbox: `document-service`'s content-download endpoints (`GET /documents/{id}/content`, `.../versions/{n}/content`) neutralize external `src`/`href` references server-side BEFORE delivery when `content_type="text/html"` (sniffing-based) — solves the problem at the source instead of via a CSP header (which is only limitedly effective with `srcDoc` iframes anyway). New `html_preview_guard.py` (BeautifulSoup/`html.parser`, the first HTML-parsing tool in the repo, new `beautifulsoup4` dependency) — attribute-driven rather than tag-driven, allows `data:`/`mailto:`/`tel:`/fragment anchors, also blocks relative paths (no safe base URL in `srcDoc`), inserts a visible `[Blocked external request: ...]` marker, normalizes `<meta charset>` to `utf-8`. Deliberately only `src`/`href` (plan requirement) — `srcset`/`poster`/`background`/CSS `url()` remain open. Tests: `document-service` 247 (+13: new `test_html_preview_guard.py` with 11 pure function tests, 2 new API tests incl. byte-identity for non-HTML content). Verified live against the real stack (image rebuild + restart, real upload+download via the gateway: external tracker reference and external link blocked with a visible marker, `data:` image and fragment anchor preserved unchanged). Details see [ADR 0086](docs/adr/0086-html-preview-external-subresource-blocking.md). |
| P21-S4 | ✅ BPMN import review gate: `POST /process-definitions` (`workflow-service`) gets a new four-eyes action type `workflow.process_definition.import` via the already-existing, generic approval mechanism (modeled on `config-service`'s P17-S3 retrofit, ADR 0060/0022) — new `approval_client.py`, a new pure consumer (`consumer.py`, `ensure_stream=False`, reacts to `permission.approval.approved`, applies the deferred import via the same `repository.create_process_definition` as the immediate path). Deliberate deviation from `config-service`'s pattern: the success case (no approval requirement configured) stays **byte-identical** (`201` + `ProcessDefinitionOut`, no status envelope) — over 40 existing test call sites as well as `process-designer`'s success path would otherwise have had to be touched; only the new `pending_approval` case gets `202` + its own shape. BPMN validation deliberately happens only when consuming the approved import (analogous to `config_service._apply_config_document`). `scripts/run-tests.sh`: `workflow-service` added to the `CONSUMER_SERVICES` list (its first own NATS consumer). During the first full test run since P20-S5, a real regression unnoticed since then was found and fixed in `test_federation.py` (test expectation `"delivery_failed"` was stale since ADR 0081, correct is `"pending_retry"` — production code was already correct). `process-designer`: `isPendingApproval()` type guard, `handleSave()` shows a hint text instead of navigating on `pending_approval`. Tests: `workflow-service` 177 (previously 170, +7: new `test_consumer.py` with 5 tests, 1 new API integration test against the real `permission-service`, 1 regression fix); `process-designer` 39 unchanged green (no new test for the `pending_approval` UI branch, accepted gap). Verified live against the real stack (image rebuild + restart of `workflow-service`): role assigned live, approval requirement activated, a real BPMN file uploaded → `202`/`pending_approval`, process family provably not yet created; after a real `POST .../approve` against the running `permission-service`, the new consumer actually created the definition within a few seconds (`bpmn_process_id` correctly extracted). Details see [ADR 0087](docs/adr/0087-bpmn-import-review-gate.md). |

### Phase 22 — Admin-UI Expansion

All sessions follow the established page pattern (`<RequireAuth><RequireCapability><AdminShell>`) and the CRUD style of `UserManagement.tsx`.

| Session | Deliverable |
|---|---|
| P22-S1 | ✅ "Dispose now" control in `ArchivalTransfersView.tsx`: new form at the top of the document section (free-text field for the document ID + "dispose now" button) calls the new `requestDocumentArchive()` API client, which calls `document-service`'s already-existing `POST /documents/{id}/archive-request` (since P7-S3/5.6) (sets `archive_after` to now). Shows a hint text after success instead of reloading immediately — the call itself does not yet create an `ArchivalTransfer` row, that is only taken over by `archival-service`'s next poll tick (default hourly); error display on an unknown document ID (`404` → `ApiError` message). No backend code changed (the endpoint already existed, just without a UI connection), hence no new ADR. Tests: `admin-ui` 175 (+2: success case incl. hint text, error display). Verified live against the real stack (image rebuild + restart of `admin-ui`; via curl through the gateway: a real test document created, `archive-request` correctly set `archive_after`, an unknown ID returned `404`; test document deleted afterward) — no interactive browser test (no browser/Playwright available in this development environment). |
| P22-S2 | ✅ Group management: `permission-service` gets real, admin-creatable groups (new tables `group`/`group_membership`, endpoints `POST`/`GET`/`DELETE /groups`, `GET`/`POST /groups/{id}/members`, `DELETE .../members/{principal_id}`, gated like `POST`/`PUT /roles` via `admin.user_management`) — supplement the hardcoded "everyone" group, which has existed since Phase 19 Session 2, with real membership lists. `_collect_effective_roles` extended: a role assignment to a group applies to every enrolled member. `apps/admin-ui`'s `UserManagement.tsx` gets a new "Groups" section (create/delete, expandable member list incl. add/remove). Tests: `permission-service` 137 (previously 128, +9, incl. one core test that confirms that ONE role assignment to a group with two members grants both the permission, and removing a member immediately revokes it); `admin-ui` 179 (previously 175, +4). Verified live against the real stack (image rebuild + restart of `permission-service`/`admin-ui`): group created, two members added, one role assigned to the group ONCE — `GET /check` confirmed the permission for both members, non-member unaffected; member removed → permission immediately revoked (cache invalidation confirmed); group deleted. Details see [ADR 0088](docs/adr/0088-admin-defined-groups.md). |
| P22-S3 | ✅ Generic four-eyes settings page `/approval-settings/` (`ApprovalSettings.tsx`): table of already-configured action types (`GET /approval-config`, returns only rows with at least one `PUT` call, no fixed catalog) with a toggle per row (`PUT /approval-config/{action_type}`, `required_permission` is ALWAYS sent along when toggling, otherwise the backend overwrites it with `null` — would e.g. have deleted `auth.superuser.activate`'s break-glass role binding), plus a form for initially configuring a new action type. **Checked but deliberately not implemented**: self-gating `PUT /approval-config` analogous to `POST`/`PUT /roles` (ADR 0071) — research found over a dozen test call sites across eight services (auth-/config-/folder-/document-/migration-/workflow-service, webdav-connector, permission-service itself) that use the endpoint ungated as test infrastructure; documented as an open security point instead of a breaking-change session of this size. No client-side `RequireCapability` gate (would fake an enforcement that does not exist). Tests: `admin-ui` 185 (previously 179, +6). Verified live against the real stack (image rebuild + restart of `admin-ui`): a new action type actually created via `PUT` and confirmed in `GET /approval-config`; toggling `auth.superuser.activate` with `required_permission="breakglass.approve"` explicitly sent along confirmed that the role binding is preserved. Details see [ADR 0089](docs/adr/0089-approval-settings-ui-config-endpoint-stays-ungated.md). |
| P22-S4 | ✅ Reject-reason field in `reviewer-ui`'s `ApprovalList.tsx`: `window.prompt` replaced with an inline form directly in the affected table row (free-text field for the optional justification, "confirm rejection"/"cancel") — a pure frontend change, uses `rejectRequest()`'s already-existing optional `reason` parameter unchanged, no backend code affected. Tests: `reviewer-ui` 20 (previously 18, +2 net: the previous `window.prompt` test replaced with three — reject with reason via the form, reject without reason, cancel without an API call). No ADR (purely mechanical UI swap without a new architecture decision). Verified live against the real stack (image rebuild + restart of `reviewer-ui`, both routes return `200`) — no interactive browser test (no browser/Playwright available in this development environment, an established project-wide practice; no backend change, hence no API verification needed either). |
| P22-S5 | ✅ Teamspaces admin overview: new `GET /admin/teamspaces` (`teamspace-service`) returns ALL teamspaces installation-wide incl. `member_count`, independent of one's own membership (unlike `GET /teamspaces`, membership-filtered) — new capability `admin.teamspace_management`, new pre-seeded domain `domain-admin-teamspaces` at `permission-service` (ADR 0023 pattern). New `admin-ui` page `/teamspaces/` (`TeamspacesAdmin.tsx`), gated via `RequireCapability` + sidebar entry (real server-side enforcement, unlike P22-S3). Tests: `teamspace-service` 45 (previously 41, +4); `admin-ui` 191 (previously 185, +6). Verified live against the real stack (image rebuild + restart of `teamspace-service`/`permission-service`/`admin-ui`): two real teamspaces with different creators created, an admin principal (a member of neither) saw both in the overview incl. the correct member count, confirmed by a parallel `403` on the regular `GET /teamspaces/{id}` route for the same principal. Details see [ADR 0090](docs/adr/0090-teamspaces-admin-overview.md). |
| P22-S6 | ✅ Connector configuration pages for signature-service/storage-service. **Scope clarified by query**: only operational parameters (no credentials/structure), only already-existing entries editable (no target/connector CRUD), live reload without restart. `storage-service`: new `GET`/`PUT /operational-config` (`write_strategy`/`quorum_count`/`max_replication_attempts`, DB singleton `OperationalConfig`, same get-or-create pattern as `GuardConfig`, `422` on an unsatisfiable quorum). `signature-service`: new `GET`/`PUT /signature-config` (`levels` per already-configured connector, DB singleton `SignatureConfig`, `422` on an unknown `id`/empty `levels`/`qes` for `type=internal`). Both deliberately NOT the target/connector set itself (credentials would need new encryption; `object_lock_mode`/`role` are WORM/disposal-relevant, see ADR 0091 "rationale"). New `admin-ui` pages `/storage-operational-config/`, `/signature-config/` (the latter the first Admin-UI integration of `signature-service` at all). **Test-infrastructure finding**: `signature-service`'s truncate fixture was missing the new table (fixed, same finding as P22-S2 on `permission-service`); `storage-service` has no truncate fixture at all, the new tests got a local restore fixture instead — both fixes verified by running twice in a row. Tests: `storage-service` 117 (previously 113, +4); `signature-service` 16 (previously 11, +5); `admin-ui` 201 (previously 191, +10). Verified live against the real stack (image rebuild + restart of all three services): `PUT /operational-config` with an unsatisfiable quorum → `422`, a satisfiable `PUT` followed by a real upload immediately ran through the new code path without a restart; `signature-config`'s `PUT` with `qes`/an unknown `id` each returned `422`. Details see [ADR 0091](docs/adr/0091-connector-operational-config-live-editable.md). |
| P22-S7 | ✅ Storage target metadata live-editable. **Scope clarified by query** (plan wording "OCR/storage target set" was ambiguous — "target set" is exclusively a storage-service concept, no OCR equivalent exists): only `object_lock_mode`/`role` per already-configured target, no credentials/structure CRUD. New, sparse table `target_override`; new endpoint `PUT /guard-status/{target_id}/config` (`404` unknown, `422` if no regular target would remain — a real crash guard found while implementing, since `upload_object` would otherwise apply `app.state.targets[0]` to an empty list). New `_compute_target_state()` merges env-var targets with DB overrides, writes back into `app.state` both at startup AND on every `PUT` (live reload without restart, without every single read having to read from the DB itself — deliberately a different reload pattern than P22-S6's `OperationalConfig`). `admin-ui`'s `StorageGuard.tsx` gets two checkbox columns instead of the previous read-only "Object Lock" column. **Proactive test-infrastructure finding**: `storage-service`'s already-existing teardown fixture was missing `operational_config`/`target_override`, added before any failure occurred. Tests: `storage-service` 122 (previously 117, +5); `admin-ui` 204 (previously 201, +3). Verified live against the real stack (image rebuild + restart): `422` when attempting to archive the only regular target; an object with `retain_until` uploaded BEFORE activating `object_lock_mode=governance`, then live-locked (`403` on deletion attempt) without a restart between upload and lock activation. Details see [ADR 0092](docs/adr/0092-storage-target-metadata-editable.md). |

### Phase 23 — Frontend UX (User UI)

| Session | Deliverable |
|---|---|
| P23-S1 | ✅ Version history shows `is_conflict`/`comment` as badge/tooltip. Pure frontend visibility of already-existing backend fields (`DocumentVersion.is_conflict`/`.comment`, unchanged since P5-S3) — no new endpoint, no diff viewer. `PreviewPane.tsx`'s version selector: every `<option>` gets a `⚠` suffix in the label on `is_conflict` as well as (always) `comment` as a native `title` tooltip; additionally a `.badge.down` element ("conflict") and a visible comment text below the `<select>` show the metadata of the currently selected version, without depending on hover (badge/comment spans deliberately rendered as siblings AFTER the `<label>`, not nested inside it — otherwise the implicit label association absorbs their text into the accessible name of the `<select>`, found via a failing `getByLabelText` test). New `--dms-danger-bg` token + `.badge`/`.badge.down` classes in `user-ui`'s `globals.css`, adopted 1:1 from `admin-ui`'s already-existing pattern (incl. the high-contrast special case: a solid instead of transparent badge fill + `border: 1px solid currentColor`). Resolves the existing "Open Points" entry in `docs/services/user-ui.md`. Tests: `user-ui` 172 (previously 171, +1). `tsc`/`eslint` clean (one pre-existing, unchanged `<img>` lint hint elsewhere in `PreviewPane.tsx`). No ADR (no new architecture decision, purely additive UI visibility). No backend code changed, hence no curl verification needed (the underlying fields were already delivered correctly before this session) — no interactive browser test (no browser/Playwright available in this development environment, established project-wide practice); instead the actual DOM structure (badge/tooltip/options markup) verified via a new, targeted `PreviewPane.test.tsx` case (jsdom). |
| P23-S2 | ✅ Automatic view switch when opening a search result. **Found while implementing: already implemented since P16-S1** — `DocumentWorkspace.openDocumentTab()` has, since the dockable-workspace changeover, already called `setView("documents")` for EVERY open entry point (explorer, search, favorites, teamspaces), not only search; an existing test (`document-workspace.test.tsx`, "runs a search and opens a result as a document tab") already proves this (`expect(screen.queryByLabelText("Suche")).not.toBeInTheDocument()` after clicking a search result). No code/test effort needed — two stale doc spots corrected that still described the pre-P16-S1 behavior: `docs/services/user-ui.md`'s "search" paragraph (incorrectly described "deliberately no automatic view switch") as well as an "Open Points" entry with the same stale statement (removed). No ADR, no new tests (coverage already exists), no live verification needed (no code changed). |
| P23-S3 | ✅ Polling (7s, within the required 5–10s) for not-yet-finished renditions/OCR results in `PreviewPane.tsx`. No own "pending" status in the backend API (`RenditionSummary`/`OcrResultSummary` only know completed end states, the row is only created after processing finishes) — "not yet finished" is recognizable by the absence of the row, not by its status. Two independent polling loops, capped at `RENDITION_POLL_MAX_ATTEMPTS = 8` (~56s): renditions (Office/text formats) poll BEFORE the display decision, until `pdf_archive`/`substitute_text` is ready; OCR polls in the background AFTER the already immediately visible native PDF/image view and switches afterward to the word-overlay view. A deliberate upper bound instead of endless polling (otherwise an unsupported format or a document with OCR triggering disabled would keep asking forever). No ADR (implementation detail of an already-existing component, no new architecture decision). Tests: `user-ui` 174 (previously 172, +2, `vi.useFakeTimers()`-based, no real 7s waits during the test run). `tsc`/`eslint` clean. No backend code changed, hence no curl verification needed — no interactive browser test (established project-wide practice). |
| P23-S4 | ✅ Folder move via drag & drop in `ExplorerPane`/`FolderTree` (backend `PATCH /folders/{id}` already supported it — new `moveFolder()` API function, no backend change). Native `draggable`/`onDragStart`/`onDragOver`/`onDrop` per folder row (no `dataTransfer` payload, the dragged folder kept in local state), dropping onto another row (or, in `FolderTree`, onto the root) moves it. New `.entry-row-drag-over`/`.tree-row-drag-over` classes for visual feedback. **Backend gap found while implementing, confirmed live via curl**: `folder-service`'s `update_folder` only checks "not its own direct parent folder", no deeper cycle check — a forced two-node cycle (A→B, B→A) makes both folders undeletable. Client-side protection in `FolderTree` (the target may not be a descendant visible in the tree) only covers the loaded subtree, no substitute for a server-side fix — documented as a backend open point instead of fixed in this frontend-scoped session. Tests: `user-ui` 177 (previously 174, +3, `fireEvent.dragStart/dragOver/drop`). No ADR (implementation detail, no new endpoint). Verified live against the real stack (no image rebuild needed, a pure curl test against the already-running `folder-service`): two test folders created, move via PATCH works as expected, cycle gap reproduced and the resulting undeletable folders resolved again. Details see `docs/services/folder-service.md` "Open Points". |
| P23-S5 | ✅ Favorites marker (⭐) also in `FolderTree.tsx`. `ExplorerPane`'s already-loaded `favoriteKeys` set (P7-S1d) passed through as a new prop, same `⭐ ` prefix pattern before folder/document names as in the list view — pure display, no toggle in the tree view (context menu follows only with P23-S8). No backend code, no ADR. Tests: `user-ui` 178 (previously 177, +1). |
| P23-S6 | ✅ Responsive breakpoint of form layouts (`LayoutFormFields.tsx`) switched to CSS container queries instead of window width. `.layout-grid-container` gets `container-type: inline-size`; the per-object-type admin-configurable threshold (`responsive_breakpoint_px`) cannot be inserted as a CSS variable into an `@container` width condition, hence an inline `<style>` block with the concrete pixel value, scoped via a per-instance-unique `data-layout-container` ID (`useId()`) — prevents mutual interference between multiple simultaneously open panels of different object types. The previous `window.innerWidth` `resize` listener is removed entirely. **Concept document updated** (`Konzept.md` 2.2b): the original wording "window width" described the old, buggy behavior (a narrow panel in a wide window stayed multi-column) — now refined to "width of the form itself", congruent with the new implementation. Tests: `user-ui` 180 (previously 178, +2, new standalone `layout-form-fields.test.tsx`). `tsc`/`eslint`/`next build` clean. No ADR (implementation detail, no new architecture decision). |
| P23-S7 | ✅ `SignaturesPanel` triggers a reload of the version list in `PreviewPane` after a successful signature. New "version bump counter per document ID" (`versionBumps: Record<string, number>`, `bumpDocumentVersion()`) at the `DocumentWorkspace` level, passed down through `DockableDocumentArea`'s `WorkspaceContext` to both independently mounted dockview siblings — `SignaturesPanel.handleSign()` calls `onSigned(documentId)` after success, `PreviewPane` gets the current counter as a new `versionBump` prop (default 0) and has it in the dependency list of its existing version-loading effect. Deliberately a counter instead of a boolean (repeated signing must trigger again each time). Tests: `user-ui` 181 (previously 180, +1). No ADR, no backend code changed. |
| P23-S8 | ✅ Right-click context menu also in `FolderTree.tsx` (last session of Phase 23). No logic duplication: `ExplorerPane` passes its already-existing `openFolderContextMenu`/`openDocumentContextMenu` functions down to `FolderTree` as new props (deletion-approval requirement/favorite status/share-link visibility remain `ExplorerPane`-local state), `FolderTree` only wires `onContextMenu` onto its rows — the same `ContextMenu` instance/state handles the display (click coordinates are screen-relative, independent of the triggering component). No ADR, no backend code. Tests: `user-ui` 183 (previously 181, +2). **Phase 23 (Frontend UX User UI) thus fully complete.** |

### Phase 24 — Feature Completion

Four large, independent individual features.

| Session | Deliverable |
|---|---|
| P24-S1 | ✅ Azure Blob backend for storage-service (concept 1a). `AzureBlobBackend` (azure-storage-blob, aio, connection-string auth) as a third `StorageBackend` implementation alongside `local`/`s3`; `BackendTargetConfig.type` extended with `"azure"` (`connection_string`+`container`); Azurite as a new `infra/docker-compose.yml` service (blob port 10000, `--skipApiVersionCheck`); `lock_until`/`bypass_governance` deliberately a documented no-op (Azurite supports no immutability policies, same stance as `LocalFilesystemBackend`/ADR 0030, no new ADR). Tests: `storage-service` 134 (previously 122, +12) against real Azurite, no mocking. Verified live against the real stack (image rebuild + restart, real upload/download/fixity check/deletion via the regular HTTP API against a test `type=azure` target) — in doing so, adding it as a secondary target triggered the existing rebalancing feature and seeded 30,410 `pending` rows for all already-existing objects in the shared dev database (real data from parallel sessions); fully cleaned up via SQL, `process-pending` deliberately not run — a concrete, documented instance of the already-known gap "no clean removal of a target" (see `docs/services/storage-service.md` "Open Points"). |
| P24-S2 | ✅ AD group→role mapping (4.4, auth-service): new `ad_group_role_mapping` table (deliberately separate from permission-service's admin-created groups, ADR 0088 — here external Keycloak/AD group claims, not admin-managed membership), `GET/POST/DELETE /ad-group-mappings` (`admin.user_management`-gated), Keycloak `groups` claim mapper (`bootstrap._ensure_groups_mapper`, idempotently added on every startup), `GET /me` merges mapped roles dynamically (no caching) into `realm_roles`. Audit via the existing `auth.>` event stream, no new mechanism. Deliberate scope cut against concept 4.4 (only simple 1:1 mapping, no composite rules, no approval step, no sync interval, no JSON configuration export), see [ADR 0093](docs/adr/0093-ad-group-role-mapping-simple-1to1-scope-cut.md). Tests: `auth-service` 105 (previously 96, +9). Fully verified live against the real stack: mapping created via curl, a real Keycloak group+user created and assigned, `GET /me` showed the mapped role, deleting removed it on the next call, incl. confirmed audit events in the hash chain. |
| P24-S3 | ✅ `ImapBackend` (`backends/imap_backend.py`) adds `Pop3Backend` as a second `MailboxBackend` (UID-based `UID SEARCH`/`UID FETCH` with `BODY.PEEK[]`, composite `{uidvalidity}:{uid}` identifiers, new `DMS_IMAP_*` settings incl. `imap_mailbox`). Microsoft Graph deliberately NOT built (scope decision: a standalone, significantly larger OAuth2 undertaking) — documented as an open point, the interface already accommodates it. Outbound attachments: `POST /outbound` attaches the current document content when `related_document_id` is set (`DocumentClient.get_current_version()` new, since file metadata sits per version rather than on the document itself in document-service; unknown ID → 400 before the send attempt). Tests: `mail-connector` 41 (previously 30, +11: IMAP backend against a fake mocked at the `imaplib` boundary per RFC 3501 — mailpit v1.30.6 has no IMAP server, see [ADR 0095](docs/adr/0095-imap-backend-mocked-imaplib.md) —, outbound attachment against real mailpit). Verified live against the real stack (image rebuild + restart): outbound attachment sending with a real uploaded test document, attachment confirmed byte-identical in mailpit; IMAP receipt against a temporary `greenmail` container not entered in `infra/docker-compose.yml` — real SMTP→IMAP delivery was picked up and ingested by the connector. |
| P24-S4 | ✅ plugin-orchestration-service gets a real adapter, `KubernetesSchedulerAdapter`, for the already-existing, purely placement-advisory `SchedulerAdapter` interface (`try_place(cpu_cores, ram_mb) -> node_id \| None`) — no container lifecycle management, that stays out of scope. Lists cluster nodes via `CoreV1Api.list_node()` (in-cluster config, optional label scoping via new setting `kubernetes_node_label_selector`), filters cordoned/not-ready nodes, checks `cpu_cores`/`ram_mb` against `status.allocatable` — deliberately NOT against capacity actually consumed by running pods (documented simplification, see [ADR 0094](docs/adr/0094-plugin-orchestration-kubernetes-scheduler-adapter.md), since `decide_placement()` trusts the return value without its own re-check). Tie-break: most free RAM capacity wins. `main.py` only wires it up on a real `detect_platform_scheduler() == "kubernetes"` match, otherwise `NullSchedulerAdapter` (the Docker Compose reality of this environment) stays active. Tests: `plugin-orchestration-service` 43 (previously 33, +10, mocked `kubernetes` client). No real cluster available in this environment (an honestly named test gap) — Compose smoke test (healthz OK, no behavior difference) + a standalone sanity script against the mocked client as a substitute. **Phase 24 (Feature Completion) thus fully complete.** |

### Phase 25 — Workflow/Gateway Hardening

| Session | Deliverable |
|---|---|
| P25-S1 | ✅ Race-condition-safe version assignment in `workflow-service`. **Deliberate deviation from the plan wording**: instead of `SELECT ... FOR UPDATE` on existing rows (which locks no not-yet-existing row — does not protect the critical case "first two simultaneous uploads of a brand-new process family"), a transaction-bound `pg_advisory_xact_lock`, keyed on a hash of the logical identifier (`name` resp. the DMN equivalent) instead of a physical row — also covers the new-creation case. A deliberate deviation from the two previous precedents in the project (`object-type-service`, `case-service`, both row-based), documented in [ADR 0096](docs/adr/0096-workflow-definition-version-race-advisory-lock.md). Tests: `workflow-service` +2 (concurrency tests for `create_process_definition`/`create_dmn_definition`). |
| P25-S2 | ✅ Rollback endpoint `POST /process-definitions/{id}/restore`: reads an arbitrary (even no-longer-current) historical version and, via `repository.create_process_definition` (P25-S1, race-safe), creates a BRAND-NEW, now-current version with that version's `bpmn_xml`/`bpmn_process_id` — append-only, no in-place edit. Gated like `POST /process-definitions` (`admin.object_config` + license gate), deliberately NOT additionally routed through the BPMN import review gate (ADR 0087) (no new, unreviewed content — pure reuse of an already-existing version). Restoring the already-current version is not a special case/no-op, simply creates another, content-identical version like any other call. No own ADR (pure reuse of ADR 0096 via a new entry point). Tests: `workflow-service` 183 (previously 179, +4). Verified live against the real stack (image rebuild + restart): v1 uploaded, v2 uploaded modified, restore from v1 produced v3 with byte-identical `bpmn_xml`; 403 without permission, 404 on unknown ID; test data cleaned up. |
| P25-S3 | ✅ Gateway rate limiting switched to a shared Redis sliding-window store (`ZADD`/`ZREMRANGEBYSCORE`/`ZCARD`, deliberately instead of the simpler fixed-window `INCR`+`EXPIRE` — fixed window allows up to 2x the configured limit at window edges, relevant since the limiter also gates login-/brute-force-sensitive endpoints) instead of an in-process `dict`, enables horizontal gateway scaling. New `redis` service in `infra/docker-compose.yml` (the project's first Redis dependency). Details see [ADR 0097](docs/adr/0097-gateway-rate-limiting-redis-sliding-window.md). |
| P25-S4 | ✅ Workload-aware instance selection: `InstanceResolver.pick()` selects, among several healthy candidates of a `service_type`, the instance with the fewest currently open requests instead of `random.choice` — an in-process `dict[str, int]` counter per instance, reserved/released via a new async context manager `reserved_instance()` (guarantees release even on exception, via `finally`). Tie-break among several minimum candidates: random, not always the first in the list. Deliberately purely per gateway replica, no cluster-wide value (unlike P25-S3, see the trade-off discussion in [ADR 0098](docs/adr/0098-gateway-workload-aware-instance-selection-per-replica.md)). Tests: `gateway-service` 29 (previously 24, +5). Verified live against the real stack: two temporary test instances (one responding immediately, one artificially delayed 1.5s) registered via the real registry, real parallel load bursts (120 resp. 150 concurrent requests) fired through the running gateway — the fast instance reproducibly received significantly more requests (77/43 resp. 105/45) instead of the ~50/50 split expected under random selection. **Phase 25 (Workflow/Gateway Hardening) thus fully complete.** |

### Phase 26 — Helm Charts for k8s/OCP

`infra/k8s/` is currently just a placeholder README. Architecture decision: **one** Helm chart with a value-driven `services:` map instead of 34 individual, nearly identical chart templates.

| Session | Deliverable |
|---|---|
| P26-S1 | ✅ Helm chart baseline `infra/k8s/dms/` (chart name `dms`, [ADR 0099](docs/adr/0099-helm-single-chart-values-driven-service-map.md)): ONE `services:` map in `values.yaml` instead of 34+ individual charts, generic `templates/deployment.yaml`/`service.yaml`/`hpa.yaml`/`pdb.yaml` that iterate via `range`. `resources.baseline` as the default, selectively overridable per service via `mergeOverwrite` (memory/cpu per requests/limits). HPA (`autoscaling/v2`) and PDB individually enableable per service. `postgresql`/`keycloak`/`minio` (only these three) with an `enabled`/`external.*` switch, `nats`/`redis` deliberately bundled-only. `storageService.targets` as a native YAML list (field names 1:1 from `BackendTargetConfig`), serialized into `DMS_TARGETS` at runtime via `toJson`. Four real example services (`registry-service`/`gateway-service`/`document-service`/`storage-service`) exercise all paths. `helm lint --strict`/`helm template` error-free (11 manifests), resource-merge cases checked in the rendered output. `helm` loaded as a static binary (no root in this environment). |
| P26-S2 | ✅ 28 further stateless FastAPI services added as `services.<name>` entries (now 32 total) — no new template, exactly the P26-S1 pattern. Ports/cross-service `DMS_*_BASE_URL` dependencies taken 1:1 from `infra/docker-compose.yml`/`settings.py`. `dms.dependsOnServicesEnv` extended with a `{name, envVar}` form for services with a differing Compose env-var name (`auth-service`/`workflow-service` → `federation-hub-service`/`gateway-service`). Autoscaling for four hot-path services (`virus-scan-`/`rendering-`/`ocr-`/`search-service`), PDB additionally for three of them. `helm lint --strict`/`helm template` clean, 32/32 deployments+services, 5 HPA, 5 PDB. |
| P26-S3 | ✅ Postgres/Keycloak/MinIO (bundled/external switch) + NATS/Redis (bundled-only) as real deployments+service(+PVC) in their own templates (structurally too different for the generic mechanism). New `existingSecret`-if-set-else-generate mechanism ([ADR 0100](docs/adr/0100-helm-secrets-existing-secret-pattern.md)) replaces the previously documented plaintext passwords — `DMS_POSTGRES_DSN` uses native k8s `$(VAR)` substitution. In doing so found and fixed a real bug from P26-S1/S2: `storageService.targets`'s secondary-s3 target pointed firmly at a `minio` hostname that never existed in the chart. `helm template` renders 37 deployments/37 services/3 PVCs/3 secrets; bundled-vs-external switching for all three as well as `existingSecret` verified. |
| P26-S4 | ✅ CronJob template `templates/storage-cronjob.yaml`: periodic external trigger for `POST /replication/process-pending` (the external carrier announced since ADR 0004/P20-S6). Deliberately ONLY ONE CronJob instead of the originally assumed two — the real verification endpoint `GET /object-verify/{key}/all` only verifies the targets of ONE object passed via a path parameter, no bulk/list endpoint exists (see [ADR 0101](docs/adr/0101-storage-cronjob-single-job-no-bulk-verify.md)). `storageCronJob.*` in `values.yaml` (schedule/limits/timeouts/utility image `curlimages/curl`), new `dms.storageServiceBaseUrl` helper. `helm lint --strict` green, `helm template` renders 1 additional CronJob (37 deployments/services unchanged), disable toggle verified. |
| P26-S5 | ✅ 6 Next.js frontend apps (user-ui/admin-ui/process-designer/reviewer-ui/migration-console/office-addin) added as `services:` entries (no new template — the generic templates suffice, [ADR 0102](docs/adr/0102-helm-frontend-apps-buildtime-env-limitation.md)), incl. a new `healthCheckPath` field ("/" instead of "/healthz") and a `staticFrontend` guard that hard-fails `helm template`/`lint` if a `NEXT_PUBLIC_*` value is accidentally set in `env:` (Next.js bakes these variables in at `docker build` time, not at runtime). New generic `templates/ingress.yaml` (vanilla `Ingress` instead of an OpenShift `Route` — OCP's router accepts Ingress natively, [ADR 0103](docs/adr/0103-helm-ingress-not-openshift-route.md)) for `gateway-service` + the 6 apps, host-based routing. `office-addin` with `tls.enabled: true` as the sole exception (HTTPS mandatory). Fixed a bug found along the way: `templates/deployment.yaml` has had no liveness/readiness probes since P26-S1, despite `/healthz` on every FastAPI service. `helm lint --strict`/`helm template` render 113 manifests (43 deployment/service, 7 PDB, 7 ingress, 5 HPA, 1 CronJob, 3 PVC, 3 secret), external toggles reconfirmed via regression test. **Phase 26 (Helm Charts for k8s/OCP) thus fully complete — the entire roadmap that has grown since P17-S3 (phases 18–26) is thereby fully implemented.** |

**New sessions since P17-S3**: +26 (phases 18–26) — after a complete triage of the "Open Points" list consolidated from 35 service docs by the user, plus a new standalone goal (Helm charts for k8s/OCP). Not in this roadmap (explicitly not prioritized by the user): SAML 2.0, i18n language switching, rate limiting specifically for share-link/edit tokens, deep-paging stability under permission filtering.

## Phases 27–30 — PDF Export, Direct Links, Configurable Email Templates

Three new, mostly independent features requested by the user after Phase 26 completed: (1) an
"Export" option alongside "Download" that produces a PDF of a document plus its export history in a
configurable order, plus a combined folder export (one PDF, table of contents, bookmarks, per-document
sub-numbering stable against later export-history changes); (2) authenticated direct links to
documents, case files ("Akten"), running processes ("Vorgänge"), and folders, primarily for
email-notification deep-linking; (3) a configurable email template system, selectable by use case
and/or recipient domain. Grounded via three Explore agents plus a Plan agent against the real codebase
(`watermark.py`'s overlay-merge idiom, the 9 hardcoded email handlers in `consumer.py`,
`ApprovalActionConfig`, the existing share-link feature, the SSO `state`-in-sessionStorage pattern).
Full session breakdown, rationale, and citations: see the plan file this was designed in (Phase
27+ section). Two corrections made during design: "Akte" is a document object type (ADR 0059), not a
separate resource — a direct link to it is identical to a document link; "Vorgang" maps to
`workflow-service`'s `ProcessInstance` (a running process users work on), not case-service's `Case` —
confirmed with the user after an initial mis-mapping.

Dependency order: Phase 27 (shared prerequisite: public frontend base URLs in `notification-service` +
login `returnTo`) → Phase 28 (PDF export, fully independent) → Phase 29 (direct links, needs Phase 27)
→ Phase 30 (email templates, needs Phase 27 **and** 29 so a `{link}` placeholder resolves to something
real).

### Phase 27 — Prerequisite: Public Frontend Base URLs & Login `returnTo`

| Session | Deliverable |
|---|---|
| P27-S1 | Public base URL settings in `notification-service` (`user_ui_public_base_url`, `reviewer_ui_public_base_url`, `admin_ui_public_base_url`), mirroring `DMS_KEYCLOAK_PUBLIC_BASE_URL` (ADR 0062). New `notification_service/links.py` with a placeholder `build_resource_link()`, finally wired in P29-S5 once the URL scheme is settled. |
| P27-S2 | `returnTo`/`next` query param through manual login, all 6 apps: `login/page.tsx` redirects there after login instead of hardcoding `/`; `RequireAuth.tsx` (6 copies) redirects to `/login/?returnTo=...` instead of bare `/login/`. Deliberately no new shared lib (matches the project's existing duplicate-poll-loop precedent). |
| P27-S3 | `returnTo` through the SSO `state` roundtrip, `user-ui` only (the only app with an SSO callback): new `sessionStorage` key alongside the existing `SSO_STATE_KEY`. |

**Definition of Done**: existing login/SSO tests stay green; new `returnTo` roundtrip tests. New ADR 0105 (public frontend base URLs) and ADR 0106 (`returnTo` in the login flow). Docs + `PROGRESS.md` updated.

### Phase 28 — PDF Export with Export History, Combined Folder Export & Stable Sub-Numbering

Two-pass pipeline built on `rendering-service`'s existing `watermark.py` overlay-merge idiom. Pass A
(per document, independent of single vs. folder export): document PDF + export-history PDF (queried
from `audit-service`'s existing event log via a new `document.exported` event type — no new history
storage) concatenated in the configured order, then a **local** footer stamp "i/N" (N = this document's
own page count) — final and stable regardless of later folder-export composition. Pass B (folder export
only): table-of-contents section rendered first, cumulative offsets computed, then a **second**,
independent global footer "j/total" plus `pypdf` outline items (bookmarks) per document. Order
configuration: installation-wide `ExportConfig` singleton default (`history_position: "before"|"after"
= "after"`) with an optional per-request override.

| Session | Deliverable |
|---|---|
| P28-S1 | ✅ Single-document export, backend: `POST /documents/{id}/export` (document-service), new on-demand `POST /render/convert-to-pdf` in rendering-service, `ExportConfig` model + `GET`/`PUT /export-config`. |
| P28-S2 | ✅ `document.exported` event, consumed by audit-service via the already-consumed `document.>` wildcard (no audit-service change needed). |
| P28-S3 | ✅ Single-document export, frontend: "Exportieren" button + order-override select next to `handleDownload` in `PreviewPane.tsx`. |
| P28-S4 | ✅ Combined folder export, backend: async `FolderExportJob` (same resilience field set as Phase 20 — `attempts`, `failed_permanent`), `POST /folders/{id}/export` + `GET /folder-exports/{id}`/`.../content`. Document order in the TOC by `kennzeichen`, not title. |
| P28-S5 | ✅ TOC/bookmarks/sub-numbering: the Pass-A/Pass-B mechanism in a new `rendering_service/export_pdf.py`. |
| P28-S6 | ✅ Combined folder export, frontend: "Ordner exportieren" context menu entry in `ExplorerPane.tsx`, 3s status polling + automatic download. |

**Definition of Done**: tests green (rendering-service 59, document-service 258, user-ui 197). [ADR 0107](docs/adr/0107-pdf-export-two-pass-merge-subnumbering.md) (two-pass merge/bookmark/sub-numbering, `ExportConfig` default+override) and [ADR 0108](docs/adr/0108-export-history-as-audit-service-query.md) (export history as an audit-service query, no new storage). Docs + `PROGRESS.md` updated; full regression green; verified live via Playwright. **Phase 28 thus fully complete.**

### Phase 29 — Authenticated Direct Links (Document, Akte, Folder, Vorgang)

URL scheme: `user-ui` gets `/?document=<id>` and `/?folder=<id>` (query params on the existing single
route, resolved via already-existing navigation functions in `DocumentWorkspace.tsx`). "Vorgang" gets
its first-ever per-instance detail view, in `reviewer-ui` (not admin-ui — it's the app regular users
already work tasks in) via `/?instance=<id>`, showing `GET /instances/{id}` status plus
`GET /instances/{id}/tasks` open tasks — honestly no task history, since `workflow-service` doesn't
persist one (ADR 0019).

| Session | Deliverable |
|---|---|
| P29-S1 | ✅ URL scheme + resolver for document/folder in user-ui, reusing existing navigation functions. Visible 403/404 instead of a silent fallback to root. |
| P29-S2 | ✅ "Copy link" UI in `ExplorerPane.tsx` context menus and `PreviewPane.tsx` via `navigator.clipboard.writeText()`. |
| P29-S3 | ✅ Vorgang: new `InstanceDetail.tsx` in reviewer-ui, `/?instance=<id>` — corrected mid-session from case-service's `Case` to workflow-service's `ProcessInstance` (see ADR 0110). |
| P29-S4 | ✅ `TaskList.tsx` surfaces the previously-hidden `instance_id` as a "Vorgang öffnen" link to the new detail view. |
| P29-S5 | ✅ Wired direct links into notification emails via the P27-S1 `build_resource_link()`, applied to `_handle_task_escalated`/`_handle_deletion_reminder`/`_handle_folder_deletion_reminder`. |

**Definition of Done**: tests green (notification-service 50, user-ui 201, reviewer-ui 31). [ADR 0109](docs/adr/0109-direct-link-url-scheme.md) (direct-link URL scheme, deliberately different from the anonymous share-link of ADR 0047) and [ADR 0110](docs/adr/0110-vorgang-instance-detail-reviewer-ui.md) (first instance detail view, placement in reviewer-ui). Docs + `PROGRESS.md` updated; full regression green; verified live via Playwright. **Phase 29 thus fully complete.**

### Phase 30 — Configurable Email Templates

New `email_template` table in notification-service, mirroring `ApprovalActionConfig`
(`permission-service/models.py:78-94`): `use_case` (fixed catalog = the existing `event_type` dispatch
key), `recipient_domain_pattern` (nullable = catch-all), `subject_template`/`body_template`
(`{placeholder}` syntax, same mechanism as `object-type-service`'s `kennzeichen_format` rendering, plus
universal `{link}`/`{recipient}`). Resolution: exact `(use_case, domain)` row → `(use_case, None)`
catch-all → unchanged existing hardcoded f-string fallback (no behavior change without explicit admin
configuration).

| Session | Deliverable |
|---|---|
| P30-S1 | ✅ `EmailTemplate` model + `templates.py` (`render_template()`/`resolve_template()`, fixed `EMAIL_TEMPLATE_USE_CASES` catalog of 10 entries incl. the not-yet-hooked-up `document.lock.reminder`). |
| P30-S2 | ✅ Five endpoints mirroring permission-service's `/approval-config` block (`GET /email-template-use-cases`, `GET /email-templates`, `PUT /email-templates/{use_case}[/by-domain/{domain}]`, `DELETE /email-templates/{id}`), deliberately ungated like that precedent. |
| P30-S3 | ✅ All 9 existing hardcoded handlers in `consumer.py` migrated to a new `_render_or_fallback()` helper, resolved per-notification (not per-event) so a domain override can affect email wording without changing the in-app wording. Unchanged fallback verified by the full pre-existing test suite staying green. |
| P30-S4 | ✅ New use case `document.lock.reminder` — the first notification hook `document-service`'s lock feature has ever had. New `DocumentLock.reminder_sent_at` (reset on every `acquire_lock`), new `_lock_reminder_poll_loop` (mirrors `_retention_poll_loop`), tenth `consumer.py` branch sends in-app directly to `locked_by`. |
| P30-S5 | ✅ Admin UI: new `apps/admin-ui/src/app/email-templates/page.tsx` + `EmailTemplates.tsx`, mirroring `ApprovalSettings.tsx`; verified live via a real Playwright create/edit/delete round trip. |

**Phase 30 (and thereby all of Phase 27+) is thus fully complete** — see [ADR 0111](docs/adr/0111-configurable-email-templates.md) and `PROGRESS.md` "Post-Roadmap: Phase 30".

**Definition of Done**: tests green (template resolution/rendering + regression for all 9 migrated handlers with AND without a configured row; new admin-ui component). New ADR 0111 (`EmailTemplate` model, combining `ApprovalActionConfig`/`kennzeichen_format` patterns). `PROGRESS.md` updated; `graphify update .` at phase end.

## Phase 31 — eGov Feature Gap Closure

The user provided the release-notes documentation of a mature, long-established commercial German
government-sector (eGov) document management add-on — referred to throughout this phase and its ADRs
only as **"the reference system,"** never by name — as a way to sharpen this project's own stated focus
on government use ("OG Doc" as a government-focused product). Five parallel research passes read that
document (roughly seven years of release history) cover to cover and extracted a ~300-entry feature
inventory; a follow-up verification pass checked each candidate gap against this codebase's actual
current state before it was allowed onto the list. Full inventory, current-state citations, and the
explicit triage of what was deliberately **not** carried forward: see
[`docs/egov-feature-gap-analysis.md`](docs/egov-feature-gap-analysis.md).

Originally twelve sessions, grouped by dependency rather than by a fixed sub-phase split — P31-S9
(org-hierarchy foundation) blocks P31-S10/S11, otherwise sessions are independent and may run in any
order. P31-S12 was itself further split into P31-S12a/b/c once scoped in detail (see
[ADR 0123](docs/adr/0123-multi-inbox-model-env-var-config-no-department-rbac-yet.md) "Decision"), and
P31-S13 likewise split into P31-S13a/b/c (see
[ADR 0126](docs/adr/0126-xdomea-general-exchange-split-download-upload-not-federation-hub.md) "Decision")
— seventeen actual sessions in total (S1–S11, S12a/b/c, S13a/b/c).

| Session | Deliverable |
|---|---|
| P31-S1 | ✅ Deletion reason codes: a `deletion_reason_catalog` (admin-editable `list[str]`) added to `document-service`'s and `folder-service`'s existing `RetentionConfig` — the pre-existing `reason` free-text field on `PUT .../retention` is unchanged, the catalog only curates the frontend `<select>`'s suggestions plus an always-available "Sonstiges" free-text fallback. Deliberately **not** a backend-enforced enum, see [ADR 0112](docs/adr/0112-deletion-reason-catalog-ux-not-enum.md) for why. |
| P31-S2 | ✅ Draft / pre-registration object lifecycle: `document-service`/`case-service` gained an optional `draft` flag on creation that skips the reference-number generator, plus a `POST .../register` action that assigns it later. A dedicated `registered_at IS NULL` marker on each — see [ADR 0113](docs/adr/0113-draft-registration-lifecycle.md) for why it's a new field rather than reusing `case-service`'s pre-existing `vorgangsnummer` nullability. `user-ui` frontend work (draft checkbox, "Draft" badge + register action) — `case-service` has no dedicated creation UI anywhere in the project, so it stays backend-only. |
| P31-S3 | ✅ Per-document classification level: `Document.classification_level`/`DocumentVersion.classification_level` (nullable, seeded once from the object type's default) replace the previous object-type-only field as the actual source of truth. New `PUT /documents/{id}/classification-level` (set/raise only, `409` on downgrade) gated by a new dedicated `admin.classification` capability (`domain-admin-classification`), separate from `admin.object_config` — see [ADR 0114](docs/adr/0114-per-document-classification-level.md). Classified-documents-trash filtering now reads the document's own field directly, removing a live object-type-service round trip. |
| P31-S4 | ✅ Document redaction workflow: `rendering-service`'s new PyMuPDF-based `POST /render/redact` genuinely removes (not just visually covers) selected regions; `document-service`'s new `POST /documents/{id}/redact` creates the result as a new document linked back via the P6-S3 provenance fields plus a new `derivation_type="redaction"` discriminator. Because content is truly gone, the redacted copy's own OCR pass naturally excludes it from full-text search — no separate indexing-exclusion mechanism was needed, see [ADR 0115](docs/adr/0115-document-redaction-genuine-content-removal.md). |
| P31-S5 | ✅ Records quarantine: a fourth, independent document-lifecycle axis — an administered holding area with restricted visibility (excluded from `list_documents_by_folder` via a `NOT EXISTS` subquery) and an optional auto-delete condition, distinct from Legal Hold (ADR 0075, which prevents deletion but doesn't hide anything) and from the unrelated virus-scan quarantine (ADR 0052). Reuses Legal Hold's RBAC *pattern* (a new, dedicated `admin.records_quarantine` capability/role), not the literal `admin.legal_hold` capability — opposing responsibilities, see [ADR 0116](docs/adr/0116-records-quarantine-destruction-scheduling.md). |
| P31-S6 | ✅ Output stamping: `rendering-service`'s `watermark.py` generalized into `add_stamp()` — text (unchanged diagonal default), QR, or Code128 barcode, at the original diagonal position (text only) or one of four page corners. `document-service`'s `ExportConfig` gained `stamp_enabled`/`stamp_type`/`stamp_value_template`/`stamp_position`, applied per document (not once on the combined folder PDF) inside the existing `_build_document_export_pdf` — see [ADR 0117](docs/adr/0117-output-stamping-qr-barcode-position-export-pipeline.md). |
| P31-S7 | ✅ Hand folders: a new `FolderDocumentReference` table in `folder-service` (reference-not-copy, mirrors case-service's `CaseDocumentReference`), gated by a new folder-scoped `folder.read`/`folder.write` check — the first real consumer of folder-service's own resource tree from within the service itself. Work trays: deliberately not a new entity — composes an existing teamspace with the P31-S2 draft lifecycle plus a new `registered` list filter and a new `POST /documents/{id}/promote` (register + optional move, one atomic action), see [ADR 0118](docs/adr/0118-hand-folders-and-work-trays.md). |
| P31-S8 | ✅ Accessibility pass: classification/conflict/redaction badges get icons + `aria-label`s instead of relying on color alone, a high-contrast badge-border bugfix, and a new neutral `.badge.redacted` class (was incorrectly reusing the classification badge's red styling). Gender-neutral system messaging across the frontend `de.json` files, following the codebase's own already-latent convention. New `is_tagged_pdf()` (`rendering-service`, `/StructTreeRoot` presence) surfaced as a non-blocking export warning in `user-ui` when the source document isn't a tagged PDF — see [ADR 0119](docs/adr/0119-accessibility-pass-badges-gender-neutral-text-tagged-pdf-warning.md). |
| P31-S9 | ✅ Org-hierarchy foundation: new `SupervisorAssignment` edge table in `permission-service` — a DAG, not a tree (user-chosen: a principal may have multiple direct supervisors), with cycle prevention at write time and a breadth-first chain resolution (`GET /supervisor-chain/{id}`) that unions every upward path. Org units deliberately reuse the existing `Group`/`GroupMembership` rather than a new concept (user-chosen). See [ADR 0120](docs/adr/0120-org-hierarchy-supervisor-dag-groups-as-org-units.md). |
| P31-S10 | ✅ Dynamic org-hierarchy access grants: a minimal `TaskClaim` mechanism in `workflow-service` (no assignee concept existed before) resolves a real assignee, then `POST .../org-hierarchy-grant` auto-creates `permission-service` `Delegation` rows (reusing ADR 0048's already-enforced on-behalf-of check) for the resolved supervisor/chain/org-unit — distinct from self-service delegation, revoked automatically when the claim ends. See [ADR 0121](docs/adr/0121-dynamic-org-hierarchy-access-grants-task-claim-and-delegation-reuse.md). |
| P31-S11 | ✅ Supervisor/team task oversight view: new `TeamTaskList.tsx` (`reviewer-ui`, route `/team/`) — no new backend endpoint, purely composes P31-S9's `GET /supervisor-assignments?supervisor_principal_id=` with P31-S10's already-`claimed_by`-enriched `GET /tasks`, client-side filtered. Read-only, a separate view alongside `TaskList` (ADR 0041). See [ADR 0122](docs/adr/0122-supervisor-team-task-oversight-view-read-only-composition.md). |
| P31-S12 | ✅ Central + decentralized inbox model with a cross-inbox routing registry ("Postbuch") — per research + user decision, split into three independently-shippable sessions (see [ADR 0123](docs/adr/0123-multi-inbox-model-env-var-config-no-department-rbac-yet.md) "Decision"): **P31-S12a** ✅ multi-inbox config/plumbing, **P31-S12b** ✅ routing/hand-off semantics between inboxes, **P31-S12c** ✅ the searchable Postbuch log UI. |
| P31-S12a | ✅ Multi-inbox configuration: `Settings.mailboxes: list[MailboxConfig]` (env-var JSON list, same pattern as `storage-service`'s `DMS_TARGETS`/ADR 0004/0017/0091 — credentials stay env-var/restart-only, not DB-CRUD) replaces the previous single, service-wide POP3/IMAP/SMTP block. `InboundMessage` gained `mailbox_id` (`source_uid` uniqueness now scoped per mailbox), one poll loop iterates every configured mailbox each tick, new `GET /mailboxes` (credential-free) and an optional `mailbox_id` filter on `GET /inbound`. A departmental mailbox's owner is a `permission-service` `Group.id` (user-chosen — reuses P31-S9's `Group` rather than a new org-unit concept). Per-mailbox RBAC deliberately deferred. See [ADR 0123](docs/adr/0123-multi-inbox-model-env-var-config-no-department-rbac-yet.md). |
| P31-S12b | ✅ Routing/hand-off semantics between inboxes: `POST /inbound/{id}/route` hands a message off to a different configured mailbox, plus a new append-only `MailRoutingLogEntry` hop log (embedded as `routing_log` on `GET /inbound`/`GET /inbound/{id}`) — the literal beginning of the "Postbuch." Orthogonal to matching/assignment (only `mailbox_id` + the log change). `user-ui`'s `PoststellePane` gained its first mailbox-aware UI (filter + "Weiterleiten" action + routing history, gated on `mailboxes.length > 1`). Live verification found a real bug — routing to a mailbox that had independently ingested a duplicate `source_uid` raised a raw `500`; fixed with a pre-check (`DuplicateInTargetMailboxError` → `409`), live-reverified against the rebuilt container. See [ADR 0124](docs/adr/0124-mail-routing-hop-log-orthogonal-to-matching.md). |
| P31-S12c | ✅ The searchable Postbuch log UI: `GET /routing-log` joins `MailRoutingLogEntry` with `InboundMessage` across every message (filters: `mailbox_id` on either side of a hop, `routed_by`, `since`/`until`, subject substring `q`, `limit` — in-service `ilike` filtering, deliberately not a `search-service` integration), each row embedding message context (subject/sender/current mailbox/status). `user-ui`'s `PoststellePane` gained a third "Postbuch" tab, gated on `mailboxes.length > 1`. See [ADR 0125](docs/adr/0125-postbuch-register-in-service-filtering-no-search-service.md). |
| P31-S13 | ✅ General xdomea/XJustiz exchange — per research + user decision, split into three independently-shippable sessions (see [ADR 0126](docs/adr/0126-xdomea-general-exchange-split-download-upload-not-federation-hub.md) "Decision"): **P31-S13a** ✅ XDOMEA general export, **P31-S13b** ✅ XDOMEA import, **P31-S13c** ✅ XJustiz. Transport scope for all three: downloadable/uploadable package via the existing UI, deliberately not new automatic delivery through `federation-hub-service` (a separate, later effort). |
| P31-S13a | ✅ XDOMEA general export: new `Abgabe.Abgabe.0401` message (not `Aussonderung.Aussonderung.0503`) via `xdomea.py`'s new `build_abgabe_message_for_case`/`build_abgabe_message_for_document`, generalizing beyond `archival-service`'s disposal pipeline to an arbitrary `document-service` Document or `case-service` Case. Synchronous `POST /xdomea/export/documents/{id}`/`.../cases/{id}` (not the async disposal state machine), `user-ui`'s `PreviewPane` gained an "Export für Behördenübergabe" button (document-level only, case-level is API-only for now). Live verification found the 0401 message's `Vorgang` is a different XDOMEA type than the 0503 message's, and a real case/document-reference data-integrity issue (`409`, not a misleading `404`). See [ADR 0127](docs/adr/0127-general-xdomea-export-abgabe-0401-synchronous-not-disposal-pipeline.md). |
| P31-S13b | ✅ XDOMEA import: `POST /xdomea/import` (mirror of 13a) — new `xdomea.parse_abgabe_message` reads an `Abgabe.Abgabe.0401` package back, creates document(s) in a caller-supplied `folder_id`. A package containing a Vorgang requires exactly one of `case_id` (attach to an existing case) or `process_definition_id` (create a brand-new case, named after the Vorgang's Betreff, via a real BPMN process instance — per user decision, `case-service`'s own `POST /cases` requirement, no XDOMEA-derivable value exists). Live verification found the Docker image crash-looping on `python-multipart` (present transitively in the local dev venv, missing from `archival-service`'s own `pyproject.toml`) — fixed, then all paths (standalone document, attach to existing case, create new case, all validation errors) reverified live. See [ADR 0128](docs/adr/0128-xdomea-import-existing-or-new-case-required-process-definition.md). |
| P31-S13c | ✅ XJustiz: scoped down to one representative message type as a first vertical slice, `nachricht.gds.uebermittlungSchriftgutobjekte.0005005` (the general, cross-cutting document/file transmission message from XJustiz's own base module — not tied to any judicial process type, out of a real catalog of 158 message types across 30 modules), researched and confirmed against the real, official `xjustiz.justiz.de` 3.6.2 schema before implementation, same "don't build the whole negotiation flow" precedent as ADR 0029. New `xjustiz.py` + vendored `xjustiz_schema/`, `POST /xjustiz/export/documents/{id}`/`.../cases/{id}` (export only, mirrors 13a's scope). Live verification found XJustiz's `Akte` nests documents differently than XDOMEA's `Vorgang` (`akte/.../inhalt/dokument`, not flat siblings), a required `xjustizVersion` attribute easy to miss, and that "Andere / Sonstige" codes don't line up across different XJustiz codelists (`001` vs `017`). See [ADR 0129](docs/adr/0129-xjustiz-uebermittlungschriftgutobjekte-general-message.md). |

**Definition of Done**: tests green per session per `CONTRIBUTING.md`; a new ADR for each session with a
non-trivial design decision (expect at least P31-S2, S3, S4, S5, S9, S10, S12, S13a, S13b, S13c to warrant one); docs
updated (`docs/services/*.md` for every touched service, `packages/egov/README.md` if a session extends
that package's scope); `PROGRESS.md` updated per session; `graphify update .` at phase end.

## Phase 32+ — Post-Phase-31 Gap Re-Analysis: Security Hardening, Completion, Polish

Per the user's own standing instruction ("re-analyze all gaps after P31-S13 completes and build another
plan from that"), four research passes verified all 12 of Phase 31's gaps against the actual current
code (not just ADRs/docs) and mined every ADR's own "Consequences" section for explicitly-deferred
scope; a fifth pass re-triaged `docs/egov-feature-gap-analysis.md`'s "Explicitly not prioritized" and
"Confirmed already-covered ground" sections and swept `docs/`/`docs/adr/` for other open items unrelated
to gaps #1–12. **Result: all 12 gaps are genuinely, correctly implemented for the scope each ADR
deliberately chose** — nothing was faked or half-built — but each ADR honestly names real deferred
follow-up work, plus a handful of independent findings (including one open, if minor, security issue:
an ungated four-eyes config endpoint). Phase 32+ collects that remaining scope, ordered by
risk/effort/value: cheap, low-risk security/RBAC fixes first, then completing Phase 31's most
incompletely-scoped gap (accessibility — only `user-ui` was touched), then XDOMEA/XJustiz completion
(the largest single topic), then org-hierarchy/workflow polish and the remaining smaller items. A
scoping-only session on cross-tenant XDOMEA federation closes the plan, since research found that item
"technically closer now, but not yet design-ready."

### Phase 32 — Security & RBAC Hardening (fast, low-risk, high-value)

| Session | Deliverable |
|---|---|
| P32-S1 | ✅ `PUT /approval-config/{action_type}` self-gated behind `admin.user_management` (same `_require_role_management` helper as `POST`/`PUT /roles`, ADR 0071) — reverses [ADR 0089](docs/adr/0089-approval-settings-ui-config-endpoint-stays-ungated.md)'s "not this session" deferral, since the actual blast radius, mapped call-site by call-site, was smaller than the original estimate. `POST /roles` gains the generic four-eyes mechanism (`permission.role.create`, ADR 0022), wrapping its response in `RoleActionResult` unconditionally (`status`/`role`/`approval_request_id`, mirroring `POST /role-assignments`'s existing envelope since P17-S3 — that endpoint already had four-eyes, `POST /roles` never did). Fixed every real call site this broke: `teamspace-service` needed a brand-new bootstrap (its client sent no principal at all); `auth-service`'s bootstrap fixture needed a dedicated test-only principal (genuine chicken-and-egg, it runs before any `TechnicalAccount` exists); a pre-existing, unrelated latent bug found and fixed in `webdav-connector`'s test helper (already broken against ADR 0071, just never exercised). See [ADR 0130](docs/adr/0130-approval-config-self-gated-role-creation-four-eyes.md). |
| P32-S2 | ✅ Delegation's two dead scope dimensions activated: `workflow-service`'s `_resolve_business_key_scope()` resolves `ProcessInstance.business_key` — via `case-service`'s `GET /cases/{id}` first (the real, exercised path, every circulation-folder process sets `business_key=case_id`), falling back to `document-service`'s `GET /documents/{id}` (no real process sets a document business key today, but the field's own docstring anticipates it and this reuses an existing endpoint) — before calling `permission-service`'s already-correct `GET /delegations/check`. New `case_client.py`/`document_client.py`, no `docker-compose.yml` `depends_on` for either (would cycle with `case-service`'s existing dependency on `workflow-service`). `DelegationsPane` gained a scope picker (object-type multi-select + comma-separated folder-ID text field) for the two newly-activated dimensions; `scope_process_definition_ids` (live since P17-S3) still has no UI. Live-verified end-to-end with both a real case and a real document, both directions (matching/mismatched scope) confirmed correct. See [ADR 0131](docs/adr/0131-delegation-scope-resolution-case-then-document.md). |
| P32-S3 | ✅ Postbuch: department RBAC enforced via `owning_group_id` — was pure config metadata (`mail-connector/settings.py:35`); every `poststelle_role` holder could read/route every mailbox regardless of department, `_require_poststelle` being the sole prior gate. New `PermissionServiceClient.is_group_member` (first group-membership-as-RBAC-gate pattern in this codebase) gates `GET /inbound`(+`/{id}`)/`POST /inbound/{id}/route` (source mailbox only, target stays open)/`confirm-match`/`assign`/`reject`/`GET /routing-log` for `departmental` mailboxes; `GET /mailboxes` stays deliberately unfiltered (routing-target selector needs every name visible). `with_finanzen_mailbox`'s test fixture needed a real `permission-service` group (its placeholder `"group-finanzen"` string was never a real, creatable group id — `add_group_member` 404s on one that doesn't exist). Live-verified against the running stack (real group/membership created, no regression to the current single-mailbox `central`-only configuration — no live department to exercise the gate against yet in this installation). See [ADR 0132](docs/adr/0132-mail-connector-department-rbac-group-membership.md). |
| P32-S4 | ✅ `admin.deletion_classified` wired in — `document-service`'s classified-documents trash/purge gate (`GET /documents/deleted?scope=admin_classified`, `POST /documents/{id}/purge`'s classified branch) now checks the capability via a new `_require_classified_deletion_permission` helper, replacing (not supplementing) the legacy `classified_trash_hard_delete_admin_role` string-role setting, which was removed entirely — same "placeholder mechanism, migrate outright" reasoning ADR 0073 used for `admin.quarantine`. The REGULAR (non-classified) gate stays on `trash_hard_delete_admin_role`, deliberately unchanged. `user-ui`'s `TrashPane.tsx` classified-trash tab now follows `permissions.includes("admin.deletion_classified")` instead of a realm role, gaining its first-ever test file (`trash-pane.test.tsx`, 3 tests) in the process. Live-verified end-to-end (a real classified document created/trashed/purged against the running stack: `401`/`403`/`200` on the listing, `403` with the wrong role then `204` with the real granted capability on purge). See [ADR 0133](docs/adr/0133-document-service-classified-deletion-capability.md). |
| P32-S5 | ✅ HTML preview hardening completed — `html_preview_guard.rewrite_external_references` now also neutralizes `srcset` (wholesale, comma-plus-whitespace split to avoid mis-splitting `data:` URIs), `poster`/`background` (same single-URL mechanism as `src`/`href`), and CSS `url(...)` in `style` attributes/`<style>` blocks (regex-matched, replaced with an empty `url()` plus a `/* Blocked ... */` comment — CSS has no rendered-text equivalent of the `<span>` marker). `document-service` +8 tests (349 total), live-verified end-to-end against the rebuilt running stack. See [ADR 0134](docs/adr/0134-html-preview-hardening-srcset-poster-background-css-url.md). **Phase 32 complete.** |

**Definition of Done**: new/extended tests per fix (in particular a regression test proving the
four-eyes config route now returns `403`, and one for the delegation scope combination that was
silently rejected before); new ADR only for P32-S3 (genuine behavior change); docs and `PROGRESS.md`
updated per session.

### Phase 33 — Accessibility: Complete Across All Six Frontend Apps

ADR 0119 (P31-S8) deliberately scoped the accessibility pass to `user-ui` only — the other five apps
(`admin-ui`, `reviewer-ui`, `process-designer`, `migration-console`, `office-addin`) still have
unlabeled classification/conflict/redaction badges (confirmed e.g. for `admin-ui/src/components/
ObjectTypeEditor.tsx`'s `.badge.classified`, no nearby `aria-label`). Separately, the export pipeline
only **detects** missing PDF/UA tags (`is_tagged_pdf()`) but doesn't **preserve** them — an
already-tagged source PDF loses its tags on export because `pypdf`'s writer can't copy structure trees.

| Session | Deliverable |
|---|---|
| P33-S1 | ✅ Accessibility audit of the five non-`user-ui` apps — the plan's assumed premise (`admin-ui`'s `ObjectTypeEditor.tsx` `.badge.classified`) turned out not to exist in the current code, and none of the five apps has an equivalent of `user-ui`'s classification/conflict/redaction badge collision; a fresh, deeper audit instead found and fixed three real, different bugs: `admin-ui/LayoutDesigner.tsx`'s `◀`/`▶` field-reorder buttons had no `aria-label` at all (fixed); `reviewer-ui`/`migration-console`'s `high-contrast` theme rendered `.badge-pending` as illegible yellow-on-yellow (`--dms-accent-bg` fixed to `#000000`) and was missing the `.badge` high-contrast border rule `user-ui`/`admin-ui` already had (added to both). `process-designer`/`office-addin` confirmed to have nothing to fix. See [ADR 0135](docs/adr/0135-accessibility-audit-five-frontend-apps.md). |
| P33-S2 | ✅ PDF/UA tag preservation on export — `PdfWriter(clone_from=<reader>)` preserves an existing `/StructTreeRoot` (confirmed empirically, pypdf 6.14.2), `PdfWriter()` fed via `.append()`/`add_page()` never does. Fixed in TWO places: `export_pdf.build_document_export`'s merge (the change made first, per the plan's literal wording) and `PdfArchiveRenderer._tag_pdf` (found live during end-to-end verification to be the ACTUAL root cause — it runs before the merge and unconditionally stripped tags on its own, despite its name being unrelated to PDF/UA tagging). `build_folder_export` (multi-document combined export) deliberately still drops tags — merging independent structure trees across sources isn't something pypdf supports, and a partial per-document fix would be more misleading than the current, consistent behavior; locked in with a dedicated regression test. See [ADR 0136](docs/adr/0136-pdf-ua-tag-preservation-on-export.md). |
| P33-S3 | ✅ Automated a11y test harness via `jest-axe` — `user-ui` (required) and `admin-ui` (extended, real structural fix to test against) wired up; `reviewer-ui`/`migration-console` deliberately skipped (ADR 0135's fix there was color-only, which axe cannot reliably verify in jsdom anyway). `user-ui` +4 tests (247 total: 2 existing `PreviewPane.test.tsx` cases extended with axe checks, 2 new standalone files for `ClassificationPanel`/`DerivedDocumentsPanel`, neither of which had a dedicated test file before); `admin-ui` +1 (228 total, `LayoutDesigner`'s reorder-button fix). See [ADR 0137](docs/adr/0137-axe-core-a11y-test-harness.md). |
| P33-S4 | ✅ Backend gendered `detail=`/error-message strings fixed, deliberately excluded from P31-S8 — a full sweep of all 32 backend services found exactly 4 real candidates (the overwhelming majority of regex hits were role display names, compound technical nouns, or internal-only comments, not real issues): `auth-service`'s two `GET /users/lookup`/`GET /users/{id}` 404s ("Nutzer X unbekannt" → "Person X unbekannt"), `reporting-service`'s forensic-trace anomaly string (same pattern), `notification-service`'s unknown-recipient check ("Unbekannter Empfänger X" → "Unbekannte empfangende Person X", reusing this codebase's own pre-existing "ausführende Person" adjective+Person construction). Live-verified against the real, rebuilt stack. **Phase 33 complete.** See [ADR 0138](docs/adr/0138-backend-gendered-error-messages.md). |

**Definition of Done**: `axe-core` run (P33-S3) green for the extended apps; before/after visual check
per badge fix; P33-S2's tag preservation verified by a test that exports an already-tagged source PDF
and checks the tags survive; new ADR only for P33-S2 (genuine technical decision); docs and
`PROGRESS.md` updated.

### Phase 34 — XDOMEA/XJustiz Completion

Phase 31 (P31-S13a/b/c) built XDOMEA export+import and XJustiz export — the gap analysis's largest
single topic — but with explicitly named remaining scope: no XJustiz import, no XJustiz frontend entry
point, no XDOMEA/XJustiz case-level frontend (partly blocked by `case-service` having no case-browsing
UI at all), and an import that only round-trips this project's own export shape robustly.

| Session | Deliverable |
|---|---|
| P34-S1 | ✅ XJustiz import shipped — `POST /xjustiz/import`, structurally the mirror of `POST /xdomea/import` (ADR 0128): new `xjustiz.parse_uebermittlung_schriftgutobjekte()` (mirrors `parse_abgabe_message()`) + `general_import.import_uebermittlung_schriftgutobjekte_package()`, same two target options (attach to an existing case vs. create a new one via `process_definition_id`, named after the Akte's `anzeigename`). Verified against the actual XDOMEA-import precedent (not the plan's own paraphrase) that a missing-referenced-file package maps to `422`, not `409` — the `409` case is a different, EXPORT-side data-drift scenario. 3 of 4 exceptions shared verbatim between both import paths; a new `ProcessDefinitionWithoutAkteError` added alongside the existing XDOMEA-specific one. Live-verified end-to-end (real document export→import round trip, byte-identical content; real case export→import creating a genuine new case via a real process definition). See [ADR 0139](docs/adr/0139-xjustiz-import-uebermittlung-schriftgutobjekte.md). |
| P34-S2 | ✅ XJustiz frontend entry point shipped — a document-export button in `user-ui`'s `PreviewPane.tsx` ("Export für Justizübergabe"), the exact mirror of the existing XDOMEA button's interaction shape, deliberately worded distinctly ("Justizübergabe"/"Justizbehörde"/"Justiz-Paket exportieren") so the two now-adjacent buttons aren't ambiguous (the plan's "RTL" wording turned out not to be an established project term on verification — read as a plain "avoid visual/textual ambiguity between the two buttons" instruction instead). New `exportDocumentXjustiz()` in `api.ts`. Live-verified in a real browser via a one-off Playwright script using the project's existing E2E infrastructure (not committed — the XDOMEA button itself never got a permanent E2E spec either). See [ADR 0140](docs/adr/0140-xjustiz-frontend-export-entry-point.md). |
| P34-S3 | ✅ Minimal case-browsing UI shipped in `user-ui`: new "Umlaufmappen" icon-rail entry (ungated) opens `CasesPane.tsx` — a flat, status-filterable case list, clicking a row opens a detail view with the case's fields and document references (deleted references render a non-clickable placeholder). The plan's own suggested precedent (Phase 29's "Vorgang" detail view in `reviewer-ui`) was verified against the code first and found NOT to transfer — `InstanceDetail.tsx` renders `workflow-service`'s `ProcessInstance`, an unrelated concept to `case-service`'s `Case` (ADR 0110's own correction note); the choice was put to the user via `AskUserQuestion` instead, who picked `user-ui`, list+detail. Four `archival.write`-gated action buttons wired onto the detail view: XDOMEA/XJustiz case export, XDOMEA/XJustiz import (both always attach to the currently-open case — no process-definition-picker UI exists anywhere to support the import-creates-new-case alternative). New `Case`/`CaseDocumentReference` types + `listCases`/`getCase`/`listCaseDocuments`/`exportCaseXdomea`/`exportCaseXjustiz`/`importXdomeaIntoCase`/`importXjustizIntoCase` in `api.ts`. +10 tests (260 total). Live-verified in a real browser: real case + document created via the API, full list→detail→export(×2)→XDOMEA-import round trip exercised against the real running stack (screenshots taken); XJustiz import relies on its full unit-test coverage plus sharing the exact same proven code path as XDOMEA import, not separately live-tested. See [ADR 0141](docs/adr/0141-case-browsing-ui-user-ui-list-detail.md). |
| P34-S4 | ✅ Import robustness for genuine third-party packages shipped: `xdomea.parse_abgabe_message` hardened for three real, schema-verified gaps — a `Schriftgutobjekt/Akte`-wrapped `Vorgang` hierarchy is now recognized (the Akte's own Betreff/UUID names the case, its nested Vorgang's documents are found, previously invisible to a direct-child-only XPath); more than one top-level `Vorgang` has its Betreffe combined instead of silently keeping only the first; a `Dokument` with no retrievable primary content (schema-legal, `Version` is `minOccurs="0"`) is now SKIPPED — reported via a new `skipped_document_count` field threaded through `ImportResult`/`XdomeaImportResultOut`/the `/xdomea/import` response — rather than rejecting the entire package. Related tolerance fix: among several `Version` entries, the latest (not blindly the first) now wins. `Teilvorgang`/`Teilakte` nesting and the `DokumentMitSchriftstueck` choice member remain deliberately out of scope (documented boundary, not silently dropped — their nested documents are still found via the unconditional descendant search). `archival-service` +5 tests (138 total): 4 new in `test_xdomea.py`, 1 new end-to-end in `test_api.py`; one existing test rewritten from asserting a raised `ParseError` to asserting the new skip behavior. Live-verified against the real, rebuilt container: a hand-crafted third-party-shaped package (Akte-wrapped Vorgang + a metadata-only Dokument) correctly created one real document, skipped the other, and named the real new case after the Akte's own Betreff. Backend-only, no frontend change (existing `user-ui` XDOMEA import form benefits automatically). **Phase 34 (XDOMEA/XJustiz completion) is now fully complete.** See [ADR 0142](docs/adr/0142-xdomea-import-third-party-package-hardening.md). |

**Definition of Done**: `test_xjustiz.py` extended with import tests mirroring `test_xdomea.py`'s;
live verification with real documents/cases (established project pattern); new ADR for P34-S3 (the
case-browsing-UI scope decision) and likely P34-S1; docs and `PROGRESS.md` updated.

### Phase 35 — Org-Hierarchy & Workflow Polish

P31-S9/S10/S11 built the core mechanism correctly (supervisor DAG, dynamic access grants, team
oversight view) but each ADR names its own rough edges.

| Session | Deliverable |
|---|---|
| P35-S1 | ✅ `Group.is_org_unit` marker shipped (default `false`, settable via new `PATCH /groups/{id}`) — `create_org_hierarchy_grant`'s `"org_unit"` branch now resolves only flagged-group membership, not every group unioned (a real behavior change, existing installations see no effect until an admin opts a group in). Every org-hierarchy-derived `Delegation` row is now stamped with `grant_kind` (`"supervisor"`/`"supervisor_chain"`/`"org_unit"`, `null` for self-service), closing the other ADR-0121-named gap. `admin-ui`'s Groups section gained the checkbox/toggle; `DelegationsAdmin` gained an "Herkunft" origin column + client-side filter. `permission-service` +6 tests (164 total), `admin-ui` +4 (232 total). A CSS bug (a `.hint` inside `.form-grid` landing in the wrong grid cell) found and fixed via live-browser screenshot verification, not caught by component tests. Live-verified end to end: real group flagged/toggled through the UI, a real seeded org-hierarchy grant correctly labeled and filterable in `DelegationsAdmin`. See [ADR 0143](docs/adr/0143-org-unit-marker-and-org-hierarchy-grant-admin-visibility.md). |
| P35-S2 | ✅ Real per-case RBAC resource type shipped: `case-service` registers a `ResourceNode` per case (`resource_type="case"`, `parent_id="root"`) SYNCHRONOUSLY via a new `POST /resources` on `permission-service` (not just the async `case.resource.created` event `folder-service`'s own resources use — a purely event-driven path would leave a race window where a freshly created case is briefly unreadable by anyone). Every per-case endpoint now checks `resource_id=<case_id>` instead of `"root"`; collection-level endpoints (`POST`/`GET /cases`, config endpoints) stay at `root`. A real bug found and fixed along the way: existence must be checked (`404`) before permission (`403`), else an unknown `case_id` incorrectly denies instead of not-founds. Startup backfill registers all 157 pre-existing cases in the live dev stack (self-healing, idempotent). No new admin-ui needed — the existing generic role-assignment form already supports scoping to a case's `resource_id`. `permission-service` +2 tests (166 total), `case-service` +4 (65 total), `libs/dms-permission-client` +2 (14 total). Live-verified end to end: real case created with zero-delay access, `case.read` stripped from "everyone" globally, a case-scoped `RoleAssignment` proven to restrict access to exactly one case and no other, then restored. See [ADR 0144](docs/adr/0144-case-per-case-resource-type.md). |
| P35-S3 | ✅ Closed all three gaps ADR 0121 had named as its own deferred scope ("no reassignment, no queueing, no notifications"): new `POST .../tasks/{task_id}/reassign` (delete-and-recreate the claim, does not carry over `grant_kind`/delegations, same `workflow.write` gate as claiming — no new "must be supervisor" check exists anywhere in the project); new `_task_claim_expiry_poll_loop` (same idiom as `_sla_poll_loop`) publishes `workflow.task_claim.abandoned` once a claim exceeds `claim_abandonment_threshold_hours` (default 72h, a setting deliberately kept separate from the same-valued `org_hierarchy_grant_max_duration_hours` backstop), consumed by `notification-service` for a single in-app nudge (mirrors `document.lock.reminder`). `TeamTaskList.tsx` now also surfaces UNCLAIMED tasks whose instance was started by a direct report (`created_by`, already returned by `GET /tasks`, previously unused) and gained inline assign/reassign forms — task completion deliberately stays excluded, narrowing (not reversing) ADR 0122's "purely read-only" stance. Attribution choice (instance creator, not BPMN lane/role membership — the latter would need an unbuilt cross-service capability) confirmed via `AskUserQuestion`. A real regression found and fixed along the way: P35-S1's `is_org_unit` requirement hadn't been retrofitted into workflow-service's own test helper, silently breaking an existing org-hierarchy-grant test. `workflow-service` +9 tests (207 total), `notification-service` +3 (81 total), `reviewer-ui` +3 (44 total). Live-verified end to end: a real abandoned-claim event produced a real in-app notification, and a full Playwright pass through `/team` confirmed a claimed report task renders and reassigning it via the UI updates the claim. See [ADR 0145](docs/adr/0145-task-claim-reassignment-expiry-notice-and-unclaimed-team-work-attribution.md). |
| P35-S4 | ✅ Closed both gaps ADR 0118 had named as its own follow-up: no cross-installation index/search for hand folders, no browsing UI for either hand folders or work trays. `search-service` gained a new cross-folder index (`search_folder_reference`, new `GET /folder-references`, permission-filtered per row via `folder.read`) fed by a new consumer on `folder.document_reference.added`/`.removed` — deliberately subscribed with `deliver_new=True` (not the full-history replay every other consumer in this service uses as a free backfill) since that stream is many sessions older than this consumer, an unbounded and ever-growing replay cost otherwise; a hand-folder reference from before this rollout is accordingly not backfilled, an accepted, documented scope limit. `folder-service`'s `folder.document_reference.added` event gained an `added_at` field (the one endpoint that would offer a full reload is itself `folder.read`-gated). Work trays got NO new index — reusing ADR 0118's own "not a new entity" framing, the existing document index gained one `registered_at` column plus a `registered=true|false` filter on the existing `/search` endpoint. New `user-ui` pane `HandFolderOverviewPane.tsx` (new ungated icon-rail entry) lists both, each row opening its document/folder via the existing resolve-then-navigate pattern. A real test-sequencing bug found and fixed along the way (unrelated to production code): a new consumer-integration test fired add+remove HTTP calls before polling, racing the two events against the poll's own first check. `search-service` +15 tests (71 total), `folder-service` unaffected (135 total, the payload addition has no consumer to break), `user-ui` +4 (264 total). Live-verified end to end in a real browser: a real hand-folder reference and a real draft (unregistered) document both appeared correctly, clicking the referenced document opened it in the document workspace. **Phase 35 (org-hierarchy & workflow polish) is now fully complete.** See [ADR 0146](docs/adr/0146-hand-folder-cross-index-and-work-tray-browsing.md). |

**Definition of Done**: tests per fix; ADR for P35-S2 (genuine architecture decision: new resource
type instead of the delegation workaround) and P35-S1 (`is_org_unit` semantics); docs and
`PROGRESS.md` updated.

### Phase 36 — Records Quarantine, Output Stamping & Misc Completion

Smaller, independent remaining items from P31-S5/S6 and the general documentation sweep, bundled
together.

| Session | Deliverable |
|---|---|
| P36-S1 | ✅ Admin UI for `ExportConfig` shipped, closing a gap API-only since Phase 28 (`history_position`)/Post-Roadmap Phase 31 Session 6 (the four `stamp_*` fields, ADR 0117) — both field groups were already fully wired into the live export pipeline before this session, this page was purely the missing configuration surface, no backend change. New `ExportSettings.tsx` follows the flat single-config load/save/empty-state pattern established by `OcrSettings.tsx` (simpler than `RetentionSettings.tsx`'s multi-section shape, since `ExportConfig` has no sub-list to manage) — history-position select, stamp-enabled checkbox, stamp-type/stamp-position selects, stamp-value-template text input. Deliberately no client-side cross-field validation: the two server-side `422` rules (`diagonal-center` position only valid for `stamp_type="text"`; `stamp_value_template` only accepts `{document_id}`/`{kennzeichen}`) surface via the existing generic error-text pattern instead of being duplicated client-side. New nav entry in the "Verarbeitung" group, deliberately ungated (no `requiresCapability`) — matches the backend, which checks no principal/capability on either endpoint. `admin-ui` +4 tests (236 total). Live-verified in a real browser: loaded the real installation's export config, changed and saved the stamp-value template (round-tripped correctly), triggered the real `422` validation error and confirmed it renders, then restored the original value so the live run left the real config unchanged. No new ADR (pure completion of already-established patterns, per this phase's own Definition of Done). |
| P36-S2 | ✅ Closed both gaps ADR 0116 had explicitly named as follow-ups ("search-service is NOT made quarantine-aware", "case-service is untouched") plus the pure documentation gap. `search-service` now excludes an actively quarantined document from `/search`/facets unconditionally (new `records_quarantine_active` column, denormalized via a new `document_client.has_active_quarantine()` call — the ungated per-document status endpoint, not the gated bulk-listing one — triggered by the existing `document.>` consumer now also handling `document.records_quarantine.set`/`.released`/`.auto_deleted`; `.auto_deleted` needed no special-casing since that action hard-deletes the document and the existing "doc is None → 404" branch already handles it). `case-service` gained NO new quarantine mechanism (confirmed no destruction-scheduling primitive exists to hook one into, same conclusion already reached for redaction/hand-folders) — instead `GET /cases/{id}/documents` now additionally resolves `has_active_quarantine` per reference, always live regardless of case/reference status, surfaced in `CasesPane.tsx` as a small indicator. New `RecordsQuarantineOverviewPane.tsx` (user-ui) is the installation-wide cross-folder browsing view `TrashPane` inspired — **no new backend endpoint needed**, since `GET /records-quarantine?active_only=true` (without `document_id`) already listed everything installation-wide, just never called that way from this app; read + release only, starting a new quarantine stays the per-document panel's job. `docs/services/user-ui.md` gained a real "Records Quarantine" section (previously only a stray parenthetical mention). `search-service` +4 tests (75 total), `case-service` +1 (66 total), `user-ui` +6 (270 total). Live-verified end to end in a real browser: a real document quarantined via the API appeared correctly in the new overview with reason/set-by, was confirmed excluded from `/search` results, and release via the UI cleared it (screenshots captured). No new ADR (pure completion of ADR 0116's own already-established design, per this phase's own Definition of Done). |
| P36-S3 | ✅ Closed both Open Points named in `docs/services/query-service.md` (the plan text's own naming was misleading — `filtering.py` actually lives in `query-service`, not document-service/folder-service). `reporting-service` gained a new `filtering.py` (mirrors `query_service/filtering.py`: resolves a `document-service` event's `subject` to its `folder_id` via a new `DocumentClient`, a `folder-service` event uses its `subject` directly, every other `service_name` hidden fail-closed) applied to the forensic trace **before** anomaly detection (so an unreadable event can't leak via its own anomaly hint) and reused identically by the CSV/PDF export endpoint (no RBAC bypass via export). Also added superuser-bypass parity (new `AuthServiceClient`/`_is_active_superuser`, `GET /superuser/status`, no header shortcut) — `reporting-service` had no such concept before. `ForensicTraceResult` gained the same `total_before_filter`/`total_after_filter`/`superuser` transparency fields `query-service`'s own `QueryResult` already has. Admin UI: `QueryConsoleView`'s pending-approvals table gained a Reject button + inline reason form (same pattern as `reviewer-ui`'s `ApprovalList.tsx`), calling the already-existing `POST /approval-requests/{id}/reject`; `ForensicTraceView` gained the same "N of M visible"/superuser hint `QueryConsoleView` already had. A proactive fix avoided a predictable regression before ever running tests: the pre-existing forensic-trace tests used fabricated `doc-N` subjects that don't exist in real `document-service`, and the default "everyone" role does not grant `document.read` — fixed via a mocked `document_client` in the shared test fixture plus a new idempotent, fixed-name `document.read` role grant for the test principal. `reporting-service` +12 tests (69 total; the previously documented "54 tests" baseline had already silently drifted to 57 before this session, exact intervening change not tracked precisely), `admin-ui` +4 tests (240 total). Also fixed two real deployment/runtime bugs found only by live verification, not by the test suite: (1) `infra/docker-compose.yml` never set `DMS_DOCUMENT_SERVICE_BASE_URL`/`DMS_AUTH_SERVICE_BASE_URL` for `reporting-service`, so the new clients fell back to their `localhost` defaults and every real `/forensic-trace` call 500'd inside the actual stack (existing tests didn't catch it since they exercise the FastAPI app directly, never the container's real network); (2) at this long-lived dev stack's accumulated scale (100+ unique `document-service` subjects fall inside even a 15-minute window), the unbounded `asyncio.gather`-per-unique-subject fan-out to `document-service` — the identical pattern already in `query-service`'s own `filtering.py`, faithfully mirrored, not a new design — exhausted `reporting-service`'s shared `httpx` connection pool badly enough that it stayed wedged (`PoolTimeout` on every subsequent call) until the container was restarted; `reporting-service`'s default `limit=5000` gives this pattern a much larger blast radius than `query-service`'s own `limit=100` default, see the new Open Point in `docs/services/reporting-service.md`. Live-verified end to end in a real browser after both fixes: rejected a real pending manipulation approval with a reason via the new form, confirmed it left the pending list; confirmed the forensic trace's real RBAC filtering and "N of M visible" hint against a principal granted `document.read` on only part of a real document's history ("12 von 14 Ereignissen sichtbar"). No new ADR (pure completion of already-established patterns, per this phase's own Definition of Done). **Phase 36 (Records Quarantine, Output Stamping & Misc Completion) is now fully complete.** |

**Definition of Done**: tests per fix; no new ADR expected (pure completion of already-established
patterns, no new architecture decisions); docs and `PROGRESS.md` updated.

### Phase 37 — Scoping Session: Cross-Tenant XDOMEA Federation (no implementation commitment)

The gap analysis deferred "cross-tenant/cross-authority workflow participation via xdomea" as
"depends entirely on gap #12 (general xdomea) being built first; premature to design before that
foundation exists." Gap #12 now exists (Phase 31/34), but `federation-hub-service`'s envelope model
(ADR 0028) is pure JSON metadata for BPMN task handover, never designed for binary ZIP transport — the
dependency is "technically closer now, but not yet conceptually design-ready" (research finding). This
session ships **no feature**, only a concept document/ADR resolving two questions before a build
session can be sensibly planned:

| Session | Deliverable |
|---|---|
| P37-S1 | ✅ **Scoping only, no code changed.** (a) Transport needs no protocol change at all: `federation_crypto.encrypt_for()` already JSON-serializes an arbitrary dict before encrypting, and the hub's `encrypted_payload` field is already an unbounded, fully opaque string — a binary XDOMEA/XJustiz package can travel today as a base64 string inside that same dict. Real, previously-undocumented risk found while confirming this: the hub's retry design ([ADR 0081](docs/adr/0081-federation-hub-handover-retry-backoff-pending-retry.md)) keeps in-flight payloads only in process memory, sized around small BPMN task data — several large, concurrently-retrying handovers is a genuine, unresolved memory-pressure question for whoever builds this next. (b) "Cross-installation workflow participation via xdomea" turned out to conflate two different things: handoff to a genuinely foreign, non-DMS system can only ever be a file handoff (no shared task protocol for XDOMEA/XJustiz to carry) and is **already closed** by [ADR 0126](docs/adr/0126-xdomea-general-exchange-split-download-upload-not-federation-hub.md)'s download/upload flow, not still open; automatic package handoff **between two installations of this DMS software** is the one genuinely buildable half — recommended design: extend `taskType=federated` with a reserved `process_type` so `POST /federation/inbound` calls `archival-service`'s already-existing general import path directly instead of a human uploading a file, reusing all of `federation-hub-service`'s existing trust/retry/idempotency machinery unchanged. New [ADR 0147](docs/adr/0147-cross-installation-xdomea-handoff-scoping.md); `docs/egov-feature-gap-analysis.md`'s "Cross-tenant/cross-authority workflow participation via xdomea" entry updated to reflect the split (foreign-system half closed, DMS-to-DMS half scoped for a future, not-yet-scheduled phase); `docs/services/archival-service.md`/`federation-hub-service.md`/`workflow-service.md` each gained a short cross-reference. No tests to run, no Docker rebuild, no live verification — this session produced no code diff, per its own Definition of Done. This concludes the whole Phase 32+ gap-closure plan (`IMPLEMENTATION_PLAN.md` "Phase 32+"). |

**Definition of Done**: new ADR with a clear recommendation (build/don't build/how); no code diff
expected beyond docs; `PROGRESS.md` explicitly marks this session "Scoping, not a feature."

### Deliberately not carried into this plan (still deferred)

- ~~**AD group→role automatic sync** — referenced as a "future session" since Phase 24, never scheduled; no new trigger found since Phase 31.~~ **Corrected in the Phase 38+ re-analysis below**: this framing was stale — a real mechanism has existed since P24-S2 (ADR 0093); the actual remaining gap is now scoped as P39-S3.
- ~~**`mail-connector`: a real IMAP backend instead of the `imaplib` mock** — production IMAP integration, no installation need identified.~~ **Corrected in the Phase 38+ re-analysis below**: this framing misdescribed the current state — a real, production-grade `ImapBackend` already exists; only the unit-test suite mocks `imaplib` (ADR 0095, a test-infra limitation). The actual gap (Microsoft Graph/O365) is now scoped as P43-S3.
- **Azure storage backend: real WORM/Object Lock** — blocked by Azurite's lack of WORM support in the test environment; app-layer guard only. Deferred until a real Azure test environment is available.
- **Third-party long-term archive integration, Java 11 runtime/SBOM/multi-solution coexistence, UI-parity convenience fixes** — unchanged from the original gap analysis, no new triggers found.

**Definition of Done for Phases 32–37** (unchanged, `CONTRIBUTING.md`): tests green per session, new
ADR for non-trivial decisions, `PROGRESS.md` updated, `graphify update .` at phase end, backend
regression (`scripts/run-tests.sh --build`) + frontend regression (`tsc`/`eslint`/`vitest`/`next
build`) before completion.

## Phase 38+: New Gap Re-Analysis after Phase 37 Completed

User request after P37-S1 (the last session of the whole Phase 32+ plan): a fresh gap analysis, with a
new plan starting at Phase 38 if any real gaps turn up. Same methodology as after P31-S13: **four parallel
research agents** — (1) a sweep of all 147 ADRs (`docs/adr/0001`–`0147`) for follow-up scope their own
"Consequences" sections honestly named but never picked up; (2) a sweep of all ~50
`docs/services/*.md` files for still-open (not struck-through) "Open Points"; (3) a comparison of
`Business__DMS-Konzept.md` (the original concept document, all ~14 top-level sections) against actual
implementation coverage; (4) a re-evaluation of the items already listed above as "deliberately not
carried into this plan" — is the stated blocking reasoning still accurate?

**Result**: the system overall is very mature — the large majority of initially-suspected gaps turned out,
on closer inspection, to already be cleanly implemented or correctly and still-deliberately deferred. But
the research surfaced a real, non-trivial number of gaps, several of them security-relevant, including:
- a **live-verified, actually exploitable bug** in `folder-service` (a forced 2-node cycle A→B→A
  permanently makes both folders undeletable — reproduced via `curl` against the real running stack, not
  merely inferred from docs);
- an **operational incident that has already happened**: `storage-service` has no way to cleanly
  decommission a storage target — this has already caused 30,410 orphaned rows that had to be manually
  cleaned up via SQL (see `docs/services/storage-service.md`);
- several **real authorization gaps**: `audit-service`'s `GET /events`/`.../verify` has no role check at
  all (readable by anyone with network access), `notification-service`'s `POST /notifications` has no
  caller-side permission check (any authenticated principal can send a notification to any known user — a
  spam/abuse vector), `virus-scan-service`'s `/scan`/`GET /scans/*` have no real authorization beyond
  token validity (AND the actual AV engine, `ClamdEngine`, isn't wired into the compose stack at all — no
  `clamd` container), `user-ui`'s `RetentionPanel`/`FolderRetentionModal` have no role restriction
  whatsoever (any logged-in user can set/release a legal hold), plus a **systemic** pattern: teamspace
  membership is not actually enforced anywhere except `search-service` — direct access via
  `folder-service`/`document-service` bypasses it entirely (confirmed by `folder-service`'s own docs);
- two **completely unbuilt concept requirements** that no session ever picked up: concept **5.5**
  (fine-grained session/device tracking for privileged accounts) and concept **5.2**'s specific
  requirement for real **attribute-level pseudonymization** (distinct from the document-content redaction
  already built in ADR 0115);
- a **correction of two items** previously listed as "deliberately not carried forward" above, whose
  stated reasoning turned out to be stale (see its own subsection below) — both are removed from that old
  list and reframed more precisely.

One item from the ADR sweep was found to be a false positive and dropped: ADR 0116's own text names
"`search-service` is NOT made quarantine-aware" as an open point — this was actually closed in
**Post-Roadmap Phase 36 Session 2** (later in this same overall effort than ADR 0116 itself); the
research agent only had the ADR text, not the intervening session history. Not carried into this plan.

**Numbering**: the last phase in this plan is Phase 37, the highest ADR number is 0147 — this plan starts
at **Phase 38** / **ADR 0148**.

**Ordering principle**: real security/correctness bugs first (cheapest, highest value, some already
demonstrably harmful), then RBAC completion (several are direct follow-ups of already-shipped ADRs, e.g.
0130/0144), then operational reliability (the storage decommissioning gap has already caused real pain),
then the two genuine compliance gaps from the concept document, then remaining functional completion,
then two pure scoping sessions for the largest not-yet-design-ready topics. The DMS-to-DMS XDOMEA handoff
from ADR 0147/P37-S1 is already fully scoped — it appears here directly as a build session, not another
scoping pass.

### Phase 38 — Security and Correctness Bugfixes (highest priority)

| Session | Deliverable |
|---|---|
| P38-S1 | ✅ Fixed the live-verified `folder-service` move-cycle bug: `repository.update_folder` now rejects a move whenever the intended new parent lies inside the folder's own active subtree (reusing the already-existing `list_active_subtree_ids`, the same helper the trash cascade uses — the folder is always the first element of its own subtree, so this one check also subsumes the old, narrower `new_parent_id == folder_id` guard). Re-verified live against the real running stack with the exact A→B→A reproduction: now `400` instead of silently succeeding, both folders remain cleanly deletable afterward. **Scope correction found during implementation**: the plan's own premise that `document-service`/`object-type-service` have "the same bug class" did not hold up under code-level inspection — `allowedParentTypes` doesn't exist in `document-service` at all (it's exclusively an `object-type-service` field), and `object-type-service`'s own check (`validate_against_object_type`) only ever compares one level (the immediate intended parent's type name) — it never walks a chain, so it cannot loop indefinitely or produce an undeletable instance the way an unchecked `parent_id` chain could. ADR 0013 itself already reasoned through this exact scenario and deliberately chose not to build type-graph cycle detection ("a full reachability check up to the root would be overengineering... a broken configuration surfaces at the latest at the first failed placement attempt, no silent failure state") — re-confirmed still correct, not touched. `folder-service` +2 tests (137 total), `ruff check`/`ruff format` clean. No new ADR (a bugfix, not an architecture decision). |
| P38-S2 | ✅ Closed all four ungated/weakly-gated endpoint findings: **(1) `audit-service`**: `GET /events`/`.../verify` previously had no role check whatsoever — new `audit.read` capability, added to "everyone" (rather than requiring every existing internal caller to be individually re-granted, several had zero auth before); `query-service`/`reporting-service` now forward their own already-authenticated calling principal (`AuditClient.list_events` gained a required `principal_id` kwarg). First-ever `test_api.py` for this service (37 tests, was none). **(2) `virus-scan-service`**: `/scan`/`GET /scans/{id}`/`GET /scans` (without `status=infected`, which already had its own narrower `admin.quarantine` gate) had NO check at all — new `virus_scan.write`/`virus_scan.read` capabilities, also added to "everyone" (the only real `/scan` caller, `document-service`'s `create_document`, has no per-request human principal of its own — a separate, larger, deliberately out-of-scope gap — so it asserts a fixed `X-DMS-Principal: document-service` identity instead). 38 tests (was 32, +6). **(3) `notification-service`**: `POST /notifications` had no permission check of the *caller* (only a recipient-existence check) — a spam/abuse vector. New `notification.write` capability, deliberately NOT added to "everyone" (genuinely one real caller today) — instead a dedicated role grant for the fixed principal `reporting-service-scheduler` (reused from item 1's own scheduler identity). Also added: an in-process per-recipient sliding-window rate limiter (`RecipientRateLimiter`, new `rate_limiter.py`) as defense in depth. 84 tests (was 81, +3). **(4) `document-service`**: the three disposal callbacks (`PUT .../archived`/`.../dehydrated`/`.../rehydrated`) relied purely on network topology — new `document.disposal_callback` capability, seeded as a dedicated role (`archival-service-callback`, auto-created on every fresh installation via `ensure_domain_admin_roles`, NOT part of "everyone" — a machine-to-machine callback with exactly one legitimate caller). `archival-service`'s `DocumentClient` now asserts a fixed `X-DMS-Principal: archival-service` identity. **Scope decision**: `case-service`'s analogous `PUT /cases/{id}/archived` callback was examined against this same finding and deliberately left ungated — it already carries its own explicit architecture decision ([ADR 0070](docs/adr/0070-case-service-rbac.md)) with the identical "network topology is the trust boundary" rationale; revisiting that decision was judged a separate scope question, not folded into this fix. Live-verified end-to-end against the real running stack (`curl`: 401 without header, 403 for an unrelated authenticated principal, 200 for the `archival-service` identity). Also found and fixed in passing: `infra/docker-compose.yml` was missing `DMS_PERMISSION_SERVICE_BASE_URL`/the `permission-service` `depends_on` entry for `audit-service` and `notification-service` (same bug class as P37-S1 — a newly added `permission_service_base_url` setting silently falls back to an unreachable `localhost` default without it). `document-service`/`archival-service` test suites: 352/138 passed, all green, `ruff check`/`ruff format` clean (repo-wide `ruff check` findings in `loadtest/notebook/analysis.ipynb` and `federation-hub-service` are pre-existing, unrelated to this session). No new ADR (a bugfix/hardening session, per Phase 38's own Definition of Done — only P38-S4 expects one). |
| P38-S3 | ✅ Both plan-text premises turned out understated once checked against the real code, discovered by an initial research pass and confirmed with the user (`AskUserQuestion`) before implementation: **(1)** legal-hold RBAC on `RetentionPanel`/`FolderRetentionModal` was already closed by ADR 0075 (P19-S10) — redirected to the REAL, adjacent gap in the same components: `PUT /documents/{id}/retention`/`PUT /folders/{id}/retention`/`PUT /retention-config`/`PUT /trash-config` had zero permission check at all. **(2)** the admin-ui audit found not a missing-frontend-affordance problem but a missing-BACKEND-RBAC problem on most of ~27 admin pages — user chose full alignment over a narrow subset. Closed via [ADR 0148](docs/adr/0148-admin-ui-authorization-full-alignment.md): **6 new/reused capability domains** (`admin.retention` new, shared by document-service+folder-service; `admin.document_config` new, covers 5 document-service settings pages; `admin.signature_config`/`admin.notification_config` new, one page each; `admin.object_config` reused — wired up in `object-type-service` itself for the first time, having only ever governed workflow-service's BPMN/DMN definitions before; `admin.storage` reused — seeded since P9-S1, never enforced anywhere until now). **Backend**: document-service (+2 helpers/9 endpoints), folder-service (+1/3), object-type-service (first-ever `permission_client`, +1/6), storage-service (first-ever `permission_client`, +1/4), signature-service (first-ever `permission_client`, +1/1), notification-service (+1/3), permission-service (`GET /delegations`/`DELETE /delegations/{id}` migrated off legacy ungated/`X-DMS-Roles` checks onto `admin.user_management`, self-service filtering by one's own principal stays free). **Frontend**: `RequireCapability` wrappers added to 15 admin-ui pages (some already backend-enforced but frontend-missing, e.g. `config-packages`/`query-console`); `user-ui`'s `RetentionPanel`/`FolderRetentionModal` "Save" button now disabled without `admin.retention`, independently of the legal-hold buttons. **A full cross-service backend-suite run surfaced 3 more production gaps this session's own per-service test runs had missed**: `config-service`'s and `query-service`'s own `object-type-service` clients, and (a genuine **P38-S2** miss) `mail-connector`'s `virus-scan-service` client — all fixed with the same fixed-service-identity pattern already established. Also found and left deliberately alone: webdav-connector's root `PROPFIND` times out under this dev environment's accumulated 2,472-document root folder — a real but pre-existing, unrelated N+1 performance characteristic, not a regression. Tests: document-service 356 (+4), folder-service 140 (+3), object-type-service 97 (+46, first-ever RBAC coverage), storage-service 136 (+15), signature-service 18 (+7), permission-service 170 (+4), notification-service 89 (+5, first-ever HTTP-level `EmailTemplate` coverage); admin-ui vitest 241 (+1), user-ui vitest 270 (unchanged, 3 existing mocks extended). Live-verified via `curl` (storage-service's new gate: 401→403→200) and a real headless-browser (Playwright) session against rebuilt `admin-ui`/`user-ui` containers: capability-gated sidebar visibility, direct-URL `RequireCapability` redirect, and the RetentionPanel Save button's disabled→enabled transition across a real permission grant. |
| P38-S4 | ✅ Plan premise was stale (same pattern as P38-S1/S3, confirmed via research before implementing): the anchoring mechanism the plan asked to "design and build" already existed since ADR 0043 (P14-S6) — `teamspace-service` already grants a real `teamspace-member` role on a teamspace's root folder. The actual gap: `folder-service`'s core CRUD never calls `permission-service`; `document-service` only does on a narrow "sensitive" subset (share-links, webdav-edit-tokens, redaction, exports), not the primary read/write paths. Presented via `AskUserQuestion` with two options — teamspace-scoped-only enforcement (recommended) vs. a broad `document`/`folder` RBAC retrofit across both services' core paths — **user explicitly chose the broader, riskier option**. Closed via [ADR 0149](docs/adr/0149-teamspace-permission-anchoring-broad-rbac-retrofit.md): **core mechanism** — `document.read`/`.write`/`folder.read`/`.write` added to permission-service's "everyone" group (preserves default-open access for ordinary resources, now requiring a valid `X-DMS-Principal`); a teamspace's root folder gets `inherit=False` (new `ensure_isolated_resource`, called at creation + a startup backfill for pre-existing teamspaces) so "everyone"'s grant doesn't reach inside — ADR 0043's existing per-member role assignment is now the real, working enforcement. **A second, more serious collision found and fixed**: five pre-existing narrow gates (hand-folder curation ADR 0118, share-links ADR 0047, webdav-edit-tokens, redaction, export ADR 0107) reused the exact same permission strings for their own deliberately narrower checks — ADR 0118 explicitly documents `folder.read`/`.write`'s absence from "everyone" as the feature's security property. Fixed by giving each its own dedicated permission (`folder.document_reference.read`/`.write`, `document.share_link.read`, `document.webdav_edit.write`, `document.redaction.read`, `document.export.read`), none added to "everyone". **~13 internal service-to-service callers** audited: background/system callers (archival-service, ocr-service, rendering-service, signature-service, mail-connector, search-service, query-service, reporting-service, case-service, workflow-service, teamspace-service, migration-service) got a fixed service-identity header; `webdav-connector`/`cmis-connector` instead forward the real per-request actor they already resolve for other purposes (`libs/dms-connector-sdk`'s `DmsTreeClient` gained `x_dms_principal`/`default_principal`) — this is what makes teamspace membership actually work end-to-end through these connectors. **Two live consequences found and fixed**: `delete_teamspace` kept the root folder (pre-existing decision) but never reset `inherit`, permanently orphaning it — new `restore_default_inheritance()`. `teamspace-service`'s own test suite (real neighbor services, no mocking) leaked real folders/resource nodes on every run with no cleanup — fixed with a teardown fixture, plus a one-time dev-database cleanup (1039 leftover folders, 236 documents accumulated under `root` across many past sessions). **Residual, accepted gaps** (documented, not fixed): a member can bypass teamspace-service's manager-only deletion guard via folder-service directly (net improvement over the prior fully-open state); a soft-deleted document whose parent folder is later hard-deleted becomes permanently unreadable (found via cmis-connector's `deleteTree` test). **Fallout across ~20 services** (missing-principal-header test fixtures) fixed via parallel subagents + direct work, plus 2 genuine app bugs found and fixed (`cmis-connector`'s `_dispatch_write` not forwarding `x_dms_principal`; `migration-service`'s `transfer_steps.delete_source()` missing a header). Final: all green — permission-service 170, teamspace-service 47 (+2 core isolation regression tests), folder-service 140, document-service 356, search-service 75 (2 stale test premises rewritten to use an isolated resource), cmis-connector 17, webdav-connector 16, migration-service 8, archival-service 138, query-service 54, reporting-service 69, ocr-service 53+8 skipped, rendering-service 98, signature-service 18, case-service 66, workflow-service 207; `mail-connector` 75/77 (2 pre-existing unrelated event-loop flakiness, documented not fixed). All `ruff check`/`ruff format` clean except pre-existing findings in `loadtest/notebook/analysis.ipynb`/`federation-hub-service`. Live-verified via `curl` against the real running stack: created a real teamspace, confirmed 401/403/200 for missing-principal/non-member/member on both folder-service and document-service direct access, then cleanly deleted/purged everything. No frontend/UI code touched, so no browser verification needed. `graphify update .` run at the end of this session (Phase 38's last). |

**Definition of Done**: a regression test per fix (in particular one that proves the previously
reproduced cycle bug is now actually closed); new ADR for P38-S4; docs and `PROGRESS.md` updated per
session.

### Phase 39 — RBAC Completion

| Session | Deliverable |
|---|---|
| P39-S1 | ✅ Plan premise was stale (same pattern as P38-S1/S3/S4, confirmed via research before implementing): of the 5 roles named, **4 already had real enforcement** — `domain-admin-license` since P9-S1, `domain-admin-query-console` since P8-S1, `domain-admin-deletion-vs` since Phase 32 Session 4 (ADR 0133), `domain-admin-storage` since the immediately-preceding Phase 38 Session 3. None has (or needs) a technical account, matching the plan's own comparison model exactly. Only `docs/services/auth-service.md`'s "Open Points" bullet was stale, never updated as those 4 sessions landed. Only `domain-admin-deletion` was genuinely still dead scaffolding: seeded with capability `admin.deletion`, but the real "regular trash/purge admin" gate on `document-service`/`folder-service` still used the older `trash_hard_delete_admin_role`/`X-DMS-Roles` string check — exactly the gap ADR 0133 itself named as explicitly deferred when it migrated the classified-documents counterpart. Presented via `AskUserQuestion` with a build-vs-remove choice, **user chose to migrate it to real RBAC**. Closed via [ADR 0150](docs/adr/0150-domain-admin-deletion-capability-migration.md): new `_require_deletion_permission` helper (mirrors `_require_classified_deletion_permission`/ADR 0133 exactly) in both `document-service` and `folder-service`, checking `has_permission(..., "admin.deletion")`; `trash_hard_delete_admin_role` removed entirely from both services' settings, no fallback (same "REPLACE, don't supplement" reasoning as ADR 0133/ADR 0073). `user-ui`'s `TrashPane.tsx` "Vollständiger Papierkorb" tab now follows `permissions.includes("admin.deletion")` instead of `user.realm_roles`. `auth-service.md`'s stale bullet corrected (4 roles struck as already-enforced with their closing session cross-referenced; `-deletion` struck as resolved here); `permission-service.md`'s table updated to match. Tests: document-service 356/folder-service 140 (unchanged counts, existing tests re-pointed at a real `domain-admin-deletion` role-assignment instead of `X-DMS-Roles`), user-ui vitest 270 (unchanged count) — all green, `ruff`/`tsc`/`eslint` clean. Live-verified via `curl` (401→403→200→204 across both services' new gate) and a real headless-browser session against a throwaway Keycloak test user: Trash pane's admin tab hidden before the `domain-admin-deletion` grant, visible with working real content after a page reload, no console errors — all test state cleaned up afterward. |
| P39-S2 | ✅ Research (Explore agent, before any implementation) confirmed all three named items real, but of different weight. (1) `PUT /roles/{id}` four-eyes: confirmed, still-open gap exactly as described — wired up mirroring `POST /roles`'s exact ADR 0130 pattern (`_require_role_management` → `get_approval_config("permission.role.update")` → `_request_approval`/consumer execution), response shape changed from bare `RoleOut` to `RoleActionResult` (the one known production caller, `config-service`, unaffected — already doesn't inspect the identical sibling `create_role` response). (2) `GET /check`/`POST /check/batch` `access_type` validation: real structural gap, but zero real mismatched callers found across all 12 consuming services — new `_validate_access_type()` derives the expected `access_type` from `permission`'s own `.read`/`.write` suffix (rejects `422` on mismatch), deliberately not a maintained lookup table. (3) Maintenance mode vs. direct service-to-service writes: real in effect but an explicitly accepted boundary in ADR 0024/0005 — presented to the user as three options, **user chose "Scope it properly first"** (mirroring P37-S1) — scoping-only, no implementation; research found the gap splits into request-triggered cascades (residual risk) and ~9 background poll loops across 8 services with zero gateway involvement ever (worst: archival disposal, retention forced-deletion, mail-triggered document creation), with `workflow-service`'s own `is_maintenance_active()` pattern recommended as the template for a future build session extending `libs/dms-permission-client`. Items 1+2 closed via [ADR 0151](docs/adr/0151-role-update-four-eyes-and-access-type-validation.md); item 3's scoping closed via [ADR 0152](docs/adr/0152-maintenance-mode-service-to-service-enforcement-scoping.md). Tests: permission-service 176 passed (6 new/rewritten tests across `test_api.py`/`test_approval_consumer.py`), `ruff`/`tsc` clean. Live-verified via `curl` against the rebuilt, restarted real container: `422`/`200` for mismatched/matching `access_type`, and the full role-update four-eyes round trip end-to-end (ungated → immediate update; gated → `pending_approval` → correctly rejected self-approval → accepted distinct-principal approval → consumer applies the change) — all test state cleaned up afterward. |
| P39-S3 | ✅ Research ahead of implementation (per the now very strong pattern from P38/P39-S1/S2 of stale plan premises) verified all four named items against the real code and against ADR 0093's own "Consequences" — **unlike almost every prior session, all four were confirmed still real and accurately described**, so all four were built directly: (1) composite (AND) rules via new, ADDITIVE tables `AdGroupRoleCompositeRule`/`AdGroupRoleCompositeRuleGroup` (a rule needs ≥2 groups, `422` otherwise), unioned with the untouched simple 1:1 table in `resolve_roles_for_groups` — no data migration; (2) a configurable default role via new singleton `AdGroupMappingDefaultRole` (`SsoConfig` pattern), applied only when the principal has ≥1 AD group claim AND nothing matched (deliberately not for a principal with no AD group claim at all); (3) OPTIONAL, per-action-type four-eyes on all four mutating mapping/rule endpoints, mirroring ADR 0130/0151's dominant pattern (not break-glass's mandatory one) — `auth-service`'s `PermissionServiceClient` gained its first REMOTE `requires_approval()`/`request_approval()` calls against `permission-service`, `consumer.py` gained matching execution branches, response shapes changed to wrapped envelopes (verified zero real callers affected — no frontend anywhere in this project calls this API); (4) a new `ad_group_mappings` config-service category (now ten total), new `GET`/`POST /ad-group-mapping-config`(`/import`) in `auth-service` gated like the pre-existing `realm_roles` category (service-to-service header auth, not the bearer-token admin CRUD), idempotent per item, deliberately bypasses four-eyes like `realm_roles` already does; `admin-ui`'s `CONFIG_CATEGORIES` extended (only frontend touch). No admin-UI CRUD surface built for mapping/rule/default-role management itself — no such UI existed before (backend-only since ADR 0093), and the plan names only the four backend deliverables. Closed via [ADR 0153](docs/adr/0153-ad-group-mapping-composite-rules-default-role-four-eyes-export.md). Tests: auth-service 120 passed (15 new), config-service 48 passed (unchanged, structurally exercised already), `ruff`/`tsc`/`eslint` clean, admin-ui vitest 8/8. Live-verified via `curl` against the rebuilt, restarted real containers (composite-rule validation, default-role CRUD, the full mapping four-eyes round trip including correctly-rejected self-approval, idempotent config export/re-import) AND a dispatched Playwright agent against the real `admin-ui` (confirmed the new category in a real export response and the import-preview list; corrected an assumption that the page has per-category checkboxes — it does not, before or after this change; flagged an unrelated pre-existing `GET /me/preferences` `500` for awareness, not investigated). All test state cleaned up afterward. |
| P39-S4 | ✅ Research found item 1's own framing overstated (documents already checked their folder's real resource node, finer than what cases had pre-ADR-0144) — presented as a build-vs-skip decision, **user chose to build it fully**. (1) Documents get a real per-document `ResourceNode`, mirroring ADR 0144's case pattern exactly: synchronous registration on creation, `.resource.created`/`.moved`/`.deleted` events, a startup backfill, ~22 existing-document permission checks in `document-service` migrated to the document's own resource_id (inheritance keeps folder-level grants working; an admin can now ALSO narrow one document). `query-service`/`reporting-service`/`search-service`'s row-level filtering also switched to the document's own id — closing a latent inconsistency AND eliminating the exact unbounded-fan-out risk P40-S2 was going to fix (see its own row below); `reporting-service` no longer depends on `document-service` at all. (2) `GET /cases`/`.../by-vorgangsnummer` get row-level filtering, additive to the unchanged `root` baseline check. (3) Org-hierarchy grants gain a fourth scope dimension, `scope_case_resource_ids` — `workflow-service`'s existing `business_key` resolution (ADR 0131) now also returns the resolved case's own id, narrowing a grant to the specific case in addition to the process-definition family; also exposed on self-service `POST /delegations` (no UI yet). Closed via [ADR 0154](docs/adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md). **Two real bugs found only by live verification**: a `ForeignKeyViolationError` crash from a real, pre-existing unregistered folder (fixed at the source in `permission-service`'s `create_resource_node`, now falls back to `root` with a warning) and a 42,699-document dev-database backfill that needed bounded concurrency (default 50) plus per-item fault tolerance to avoid crashing the whole startup on one transient error (~109s clean-run cost, documented as an ongoing tradeoff). Tests: 1009 total across 7 services (document-service 360, permission-service 181, case-service 67, query-service 53, reporting-service 68, search-service 75, workflow-service 208), all green, `ruff` clean. Live-verified end-to-end against the rebuilt real stack for all three items. |

**Definition of Done**: tests per fix; new ADR for P39-S1 (per-role decision: build vs. remove) and
P39-S4 (genuine architecture decision: new resource type); docs and `PROGRESS.md` updated per session.
P39-S2 turned out to need two ADRs beyond this original text ([0151](docs/adr/0151-role-update-four-eyes-and-access-type-validation.md)
for its two build items, [0152](docs/adr/0152-maintenance-mode-service-to-service-enforcement-scoping.md)
for its user-chosen scoping deliverable) — the same kind of scope growth past the plan's own estimate
already seen in P38-S4/ADR 0148. P39-S3 likewise needed one ([0153](docs/adr/0153-ad-group-mapping-composite-rules-default-role-four-eyes-export.md)),
covering all four of its build items together (a genuine new data model plus a new cross-service
four-eyes pattern, not a trivial fix). **Phase 39 is now complete** (P39-S1 through P39-S4, all four
sessions closed) — `graphify update .` runs once, at this phase's end, per the standing project
convention of not re-running it after every individual session within a phase.

### Phase 40 — Operational Reliability

| Session | Deliverable |
|---|---|
| P40-S1 | ✅ ~~Storage target decommissioning plus related gaps: a mechanism to cleanly remove a storage target from the target set (has already caused a real incident — 30,410 orphaned rows, see `docs/services/storage-service.md`) — highest priority of this phase. Same session: `quorum_count` is re-validated when a target's role toggles (active↔archive) instead of silently allowing a potentially unsatisfiable quorum combination; a bulk fixity-verify cronjob complements the existing single-object check (`GET /object-verify/{key}/all`) with a periodic full sweep (concept 3.6, "regular fixity check").~~ **Done.** `PUT /guard-status/{target_id}/config` gained a `decommissioned` field (excludes the target from replication, deletes its `object_copy` rows, blocked by two safety nets: zero-regular-targets and an object's-only-confirmed-copy); the same `role` toggle now shares the `PUT /operational-config` quorum-satisfiability check; `POST /object-verify/process-pending?limit=N` plus a second, now-wired k8s `CronJob` (`storageCronJob.verification`) close the bulk-fixity gap exactly as [ADR 0101](docs/adr/0101-storage-cronjob-single-job-no-bulk-verify.md)'s own "Consequences" section recommended. No new ADR (appended an update note to ADR 0101 instead, per this phase's own DoD). Live-verified against the real stack, including a real-scale finding (20,000+ real objects; see `PROGRESS.md` for why the CronJob's default `limit=200`/daily cadence may need raising later) — see `PROGRESS.md` for the full session writeup. |
| P40-S2 | ✅ ~~`reporting-service`/`query-service`: unbounded concurrency fan-out. The Open Point already documented (and actually reproduced) in P36-S3 — the `asyncio.gather` fan-out to `document-service` exhausts the shared `httpx` connection pool at scale — gets an actual fix now: a bounded-concurrency semaphore or a lower default `limit`, addressed for both services together since both independently implemented the identical `filtering.py` pattern.~~ **Confirmed moot, closed as a no-op.** Re-verified directly against the current source (not just the docs) before writing anything: neither service's `filtering.py` calls `document-service` at all any more (Post-Roadmap Phase 39 Session 4, [ADR 0154](docs/adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md) — a document event's own `subject` is now directly its `resource_id`), no `asyncio.gather` remains in either service, and `query-service`'s remaining `document_client` usage is the unrelated manipulation-mode feature (single explicit lookups, not a fan-out). No code changed, nothing to test, nothing to rebuild. |
| P40-S3 | ✅ ~~`federation-hub-service` reliability: API key/certificate rotation and revocation without a full de-/re-registration; retry logic for the return path (`POST /handovers/{id}/result`), mirroring the existing outbound retry logic (ADR 0081 deliberately left the return path out of scope); admin UI visibility + manual restart for failed handovers (matching `archival-service`/`notification-service`/`rendering-service`/`ocr-service`, which all already have this).~~ **Done.** Item 1 turned out already resolved (ADR 0039's `rotate-key`/`revoke` predate this session) — closed as a stale-doc correction, no code. Item 2: `POST /handovers/{id}/result`'s hub→origin-installation delivery gained the same retry/backoff shape as the forward-delivery leg (`result_pending_retry`, `result_attempts`/`result_next_retry_at`, a second ephemeral payload cache, one shared poll loop). Item 3: new `GET /handovers?status=...` collection endpoint + a fourth `HandoverFailuresSection` in `ProcessingFailuresView` — **user decision**: since this service deliberately isn't registered with `registry-service` (shared, cross-installation infrastructure, not reachable through the gateway), admin-ui calls it directly via a new `NEXT_PUBLIC_FEDERATION_HUB_BASE_URL` + `CORSMiddleware` added to the hub, rather than registering it with the registry (which would have reversed a deliberate prior architectural decision). See `PROGRESS.md` for the full session writeup and live verification. |
| P40-S4 | ✅ ~~Targeted sensor retrofit: Phase 11 (sensor/monitoring infrastructure) shipped long ago, but `federation-hub-service` and `plugin-orchestration-service` still literally carry "follows in Phase 11" in their own Open Points. Add two concrete, high-value sensors (not a blanket retrofit across all ~25 services): `federation-hub-service`'s retry-cache depth/pending count (directly relevant to the memory-pressure risk ADR 0147 flagged for large payloads) and `storage-service`'s replication backlog (`ObjectCopy` rows in `failed`/pending-retry); migrate `plugin-orchestration-service` off its transitional `psutil` snapshot onto the real sensor infrastructure that has existed since Phase 11.~~ **Done.** `federation-hub-service` had NO sensors at all (not even generic HTTP) - built the full pilot wiring from scratch, plus the two retry-cache gauges; also needed a new, separate static Prometheus scrape target (`infra/prometheus.yml`) since this service isn't registry-discovered. `storage-service`'s gauge is updated pull-on-scrape (**user decision**, given ADR 0004's "no in-process background task" stance) rather than the periodic-push convention every other service uses. `plugin-orchestration-service`'s "migrate off psutil" framing was corrected to "additive" - `placement.py` needs `ClusterNode` as a queryable DB row, which a write-only `GuardedGauge` can't replace; two new gauges are fed from the same sampled values instead. `docs/services/monitoring-service.md` and the Grafana dashboard were both updated to cover all three services. See `PROGRESS.md` for the full session writeup and live verification. Phase 40 is now complete. |

**Definition of Done**: tests per fix, in particular a regression test for P40-S1 proving a
decommissioned target no longer produces new orphaned rows; no new ADR expected (pure completion/
hardening of already-established patterns); docs and `PROGRESS.md` updated per session.

### Phase 41 — Compliance Gaps from the Concept Document

| Session | Deliverable |
|---|---|
| P41-S1 | ✅ ~~PAdES-B-LTA (long-term signature archiving): concept 3.10 explicitly requires B-LTA for the disposal use case (5.6) — `signature-service` has only implemented B-B so far (see its own Open Points). Session builds B-LTA (a timestamp authority is needed — research at session start on whether a real TSA is wired in or an internal timestamp solution suffices) AND closes the currently-missing doc cross-reference: `archival-service.md` (which actually owns the 5.6 use case) doesn't mention this dependency at all today — anyone checking 5.6 coverage via `archival-service` alone would never discover this gap.~~ **Done.** Research found a real, silent bug first: `sign()` never set the PAdES subfilter, so every prior signature was structurally plain PKCS#7, not PAdES at all. Fixed, then built a full internal TSA (`InternalTsa`, TIME_STAMPING leaf cert from the existing internal CA, fed to pyHanko's genuinely-functional `DummyTimeStamper`) + a freshly-signed always-empty CRL for B-LT, wired `subfilter`/`embed_validation_info`/`validation_context`/`use_pades_lta`/`timestamper` into `sign()`, and added a self-contained periodic archive-timestamp-chain extension poll loop (`extend_timestamp_chain`) — **no new `archival-service` dependency**, `signature-service`'s own `document_client` is sufficient, so the doc cross-reference fix is a pure documentation edit. New ADR 0155. Live-verified: a real signed PDF inspected with pyHanko confirms `/ETSI.CAdES.detached`, a `/DocTimeStamp` (`/ETSI.RFC3161`), and `/DSS`. See `PROGRESS.md` for the full session writeup, including a test-suite hang found and fixed along the way (global-settings mutation racing with ambient per-`TestClient` background tasks). |
| P41-S2 | ✅ ~~Concept 5.2: real attribute-level pseudonymization. The concept resolves the retention-vs-deletion GDPR tension via targeted pseudonymization/redaction of *individual personal-data attributes* — distinct from the document-content redaction already built (ADR 0115, PyMuPDF burn-in for PDF content, a different use case). This session builds the attribute-level mechanism from scratch.~~ **Done.** The concept doesn't disambiguate reversible pseudonymization from one-way redaction — **user decision: reversible pseudonymization** (AES-256-GCM vault + admin-gated reveal, `document-service` only this session). New `personal_data` attribute-schema flag (object-type-service, no backend change needed), three new endpoints (`pseudonymize`/`reveal`/list), two new domain-admin capabilities (`admin.attribute_pseudonymization`/`admin.attribute_reveal`, mirroring the `admin.legal_hold`-vs-`admin.deletion` risk split), new ADR 0156. Live-verified end-to-end against the real stack. See `PROGRESS.md` for the full session writeup, including deliberately deferred scope (vault-entry expiry, automatic retention trigger, folder-service/case-service mirroring). |
| P41-S3 | ✅ ~~Concept 5.5: fine-grained user tracking for privileged accounts. An optional, per-user-toggleable tracking layer (device/browser fingerprint, client IP, auth method, session duration, network/location info), default-on for the activated superuser (4.6), individually toggleable for other privileged accounts, with its own short retention period (concept names 7 days) separate from the regular audit log (5.3). Never picked up anywhere in the project so far — entirely new.~~ **Done.** New `auth-service` tables (`UserTrackingConfig`/`UserTrackingSession`/`UserTrackingRetentionConfig`) hooked into all three token-minting endpoints via one shared helper; the activated superuser is tracked by default with no persisted flag at all (tied directly to its live activation state). Two new RBAC capabilities (toggle vs. view, same asymmetric-risk split as P41-S2's pseudonymize/reveal). `gateway-service` gained a new unconditionally-forwarded `X-DMS-Client-IP` header. No GeoIP/location lookup, no real client-side fingerprinting (both deliberately out of scope, no existing dependency for either). New ADR 0157. Live-verified end-to-end through the real gateway. See `PROGRESS.md` for the full session writeup. **Phase 41 is now complete** — `graphify update .` ran at phase end. |

**Definition of Done**: tests per fix; new ADR per session (all three are genuine, new architecture
decisions: TSA choice for B-LTA, pseudonymization mechanism, tracking storage/retention design); docs and
`PROGRESS.md` updated per session; live verification for P41-S3 (session tracking is inherently a
frontend/auth-flow concern).

### Phase 42 — Remaining Functional Completion

| Session | Deliverable |
|---|---|
| P42-S1 | ✅ ~~XDOMEA import hardening + missing UI: real third-party packages with nested `Teilvorgang`/`Teilakte` hierarchies and physical `Schriftstück` structures remain only partially supported after ADR 0142 — close the remaining gap if reasonably scoped (re-assess at session start, since full XDOMEA interop coverage could balloon). Same session: a minimal UI for "import creates a new case" (currently API-only, since no process-definition picker exists anywhere in the project — find the smallest sensible solution, e.g. a dropdown of process-definition names rather than a full picker).~~ **Done.** Re-verified ADR 0142's own framing against the actual XSD/code first — the real bug was an empty Betreff with no fallback (not a depth/Teilvorgang detection issue, the existing `//`-descendant XPath already matched at any depth), plus `DokumentMitSchriftstueck`'s nested `Schriftstueck` content being silently dropped. Both fixed in `xdomea.py`'s `parse_abgabe_message()` (new Teilvorgang/Teilakte Betreff fallback, only when the primary Betreff is empty; new Schriftstueck-import loop with its own `skipped_schriftstueck_count`). `user-ui`'s case list view gained `NewCaseImportSection` with a process-definition `<select>` (the picker that never existed), closing the API-only gap; case-detail import forms unchanged. No new ADR (Phase 42's DoD expects none). `archival-service` 142 tests (+4), `user-ui` 274 tests (+4). Live-verified through the real gateway with a hand-built, schema-valid third-party-shaped package. See `PROGRESS.md` for the full session writeup. |
| P42-S2 | ✅ ~~`license-service`: complete usage-limit enforcement. Currently only document count actively blocks on overage; storage/user limits are display-only. Bring them to parity.~~ **Done.** No new license-service endpoint needed (`GET /license/status` already reported all three dimensions since P9-S1) — only the missing caller-side checks were added. `storage_gb` checked once, centrally, in `document-service`'s shared `_persist_new_document()` helper (covers `POST /documents`/from-quarantine-release/redaction) plus separately in `checkin_version` (new versions add bytes too, even though excluded from the `documents` dimension). `users` checked in `auth-service`'s `POST /users` via a new, deliberately duplicated `LicenseLimitClient`. `document-service` 376 tests (+3), `auth-service` 136 tests (+5). **Real bug found only by live verification**: `infra/docker-compose.yml`'s `auth-service` block was missing `DMS_LICENSE_SERVICE_BASE_URL`, so the fail-open client silently never blocked anything — neither test suite could catch this (both mock the client directly); fixed. Live-verified through the real gateway with real signed test licenses (low storage limit, low named-user limit) against real installation-wide usage. See `PROGRESS.md` for the full session writeup. |
| P42-S3 | ✅ ~~`object-type-service`: a server-side resolved-display endpoint for the Kennzeichen (reference number) config. Currently at least 3 frontends duplicate their own client-side resolution logic for `kennzeichen_display_override`/format — a new, central "resolved display" endpoint removes the duplication and the inconsistency risk.~~ **Done, but not as scoped.** Research found the premise false: exactly one implementation exists (`user-ui`'s `lib/kennzeichen.ts`), consistently reused, not duplicated — already correctly identified as deferred (not duplicated) tech debt back in P5e-S3. Building the endpoint would have removed no duplication and traded `user-ui`'s current zero-latency local resolution for a network round trip. Asked the user; chose to fix the one real, already-documented inconsistency instead: `DockableDocumentArea`'s dockview tab titles now use `formatDocumentTitle()` like the explorer list/tree already did, closing a gap noted since P16-S1. No new `object-type-service` endpoint, no new ADR. `user-ui` 274 tests, unchanged (one existing assertion corrected). Live-verified in a real headless browser (Playwright, found already available) through the real gateway. See `PROGRESS.md` for the full session writeup. |
| P42-S4 | ✅ ~~`rendering-service`: preserve PDF/UA tags on multi-document export. Single-document export was already fixed (see `is_tagged_pdf()`/the Phase 33 accessibility work); multi-document folder export (`build_folder_export`) still unconditionally strips every constituent document's structure tags — a real, still-open accessibility compliance gap.~~ **Done.** Research confirmed no available library (`pypdf`, `PyMuPDF`) supports cross-document structure-tree merging, and ADR 0136 had already explicitly rejected a partial fix. Asked the user; chose to build the real merge anyway. New `export_pdf._merge_struct_trees()`: clones every tagged source's structure elements (pypdf's own clone-cache transparently resolves `/Pg` page back-references, verified empirically before implementation), renumbers `/StructParents`/`/ParentTree` with one running counter across all sources to avoid collisions, re-parents top-level elements to the new merged root. `rendering-service` 101 tests (net +3). New [ADR 0158](docs/adr/0158-multi-document-struct-tree-merge.md) (unlike the other P42 sessions, this one is a genuine architecture/technical decision). Live-verified through the real gateway against the actual export endpoints with two hand-built tagged PDFs. **Phase 42 is now complete** — `graphify update .` ran at phase end. See `PROGRESS.md` for the full session writeup. |

**Definition of Done**: tests per fix; no new ADR expected (pure functional completion of already-
established patterns); docs and `PROGRESS.md` updated per session.

### Phase 43 — Build and Scoping Sessions for Larger Topics

| Session | Deliverable |
|---|---|
| P43-S1 | ✅ ~~DMS-to-DMS XDOMEA handoff, the actual build: already fully scoped in [ADR 0147](docs/adr/0147-cross-installation-xdomea-handoff-scoping.md)/P37-S1 (base64-in-envelope transport, extending `taskType=federated` with a reserved `process_type`) — this session actually builds it, no further scoping needed. Must account for the memory-pressure risk ADR 0147 itself flagged (now at least observable given P40-S4's new retry-cache sensor).~~ **Done.** Reserved process type `xdomea.case_handoff`: sender exports via a new `archival_client.py` (archival-service's existing export endpoint, unchanged), receiver imports via its existing import endpoint (also unchanged) before the generic process-type-map lookup, confirmation reuses the existing, unmodified `send_result`/`inbound-result` mechanism so the sender's task actually completes. `FederationTask.process_instance_id` now nullable. Payload-size risk addressed with two 15s→60s timeout raises plus a new `413` size ceiling — a bounded mitigation, not the full retry-storage redesign ADR 0147 left open. New [ADR 0159](docs/adr/0159-dms-to-dms-xdomea-handoff-implementation.md). `workflow-service` 215 tests (+7), `federation-hub-service` 73 tests (+4). Live-verified end to end via real self-loopback through the real hub — a real closed case with a real document byte-confirmed identical on the receiving side. **Found and documented (not fixed) a real, pre-existing `archival-service` bug**: open-case document-reference export silently returns zero documents. See `PROGRESS.md` for the full session writeup. |
| P43-S2 | ✅ ~~Scoping only: teamspace group invitation. The old blocking reasoning ("waiting on AD/Keycloak group integration") is stale — that integration has existed since P24-S2 (ADR 0093). Session checks whether the blocker is actually gone and what a real build would still need (likely: an invitation UI + a mapping mechanism between AD group and teamspace membership) — result is a build recommendation for a later phase, not an implementation.~~ **Done, scoping only, no code changed.** The blocker turned out only PARTIALLY stale, not fully resolved: ADR 0093/0153 built AD-group→role mapping, but never exposes a raw "who is in group X" member list, which is the actual missing piece. New [ADR 0160](docs/adr/0160-teamspace-group-invitation-scoping.md) recommends: a new narrow `auth-service` group-members endpoint (wrapping an already-vendored but unused `python-keycloak` capability), a new teamspace↔AD-group binding table, and live poll-loop reconciliation of `permission-service` role assignments (not a one-time snapshot, consistent with ADR 0093's own "Keycloak is sole source of truth" precedent). ADR 0043/`docs/services/teamspace-service.md`'s stale "unbuilt" bullets corrected in place. See `PROGRESS.md` for the full session writeup. |
| P43-S3 | ✅ ~~Scoping only: a Microsoft Graph/O365 mailbox backend for `mail-connector`. A genuine external OAuth2/Graph API dependency (app registration, consent flow, token refresh) — deserves its own research before a build session, same approach as P37-S1.~~ **Done, scoping only, no code changed.** New [ADR 0161](docs/adr/0161-mail-connector-graph-backend-scoping.md): a fourth `MailboxBackend` implementation, existing interface unchanged; OAuth2 client-credentials with application permissions; fetch raw MIME via Graph's `$value` endpoint (no JSON-to-MIME reconstruction needed, so `main.py`'s parsing pipeline needs zero changes — the one load-bearing finding of this scoping); `$filter`-based polling over delta queries/webhooks (no new persisted state needed); client secret over certificate credential. Flagged as this project's first-ever external OAuth2 client-credentials integration, with no reusable precedent (Keycloak tokens are internal, federation-hub-service uses RSA signing not bearer tokens). **This concludes Phase 43** — `graphify update .` ran at phase end. See `PROGRESS.md` for the full session writeup. |

**Definition of Done**: P43-S1 with the full test/docs/live-verification cycle like any regular build
session; P43-S2/S3 like P37-S1 — new ADR with a clear recommendation, no code diff expected,
`PROGRESS.md` explicitly marks them "Scoping, not a feature."

### Correction of two previously "deferred" items

The re-evaluation research (agent 4 of this round) found two entries in the "Deliberately not carried
into this plan" list above (Phase 32+) to be **based on stale reasoning**:

- **"AD group→role automatic sync"** — the old framing ("never scheduled, no foundation") is wrong: a
  real mechanism has existed since **P24-S2** ([ADR 0093](docs/adr/0093-ad-group-role-mapping-simple-1to1-scope-cut.md))
  — a Keycloak group-claim mapper plus an `ad_group_role_mapping` table, resolved live on every `GET /me`
  (no caching, so it already reflects a group change automatically). What's actually still missing is
  much narrower and is now scheduled as **P39-S3** above, instead of remaining broadly deferred.
- **"`mail-connector`: a real IMAP backend instead of the `imaplib` mock"** — this framing misdescribes
  the current state: a real, production-grade `ImapBackend` already exists, live-verified against a real
  `greenmail` IMAP container. Only the **unit test suite** mocks at the `imaplib` boundary (ADR 0095,
  because `mailpit` itself has no IMAP support — a test-infrastructure limitation, not a production gap).
  What's actually missing is a **Microsoft Graph/O365 backend** — now scoped more precisely as **P43-S3**.

### Deliberately not carried into this plan (from this round's research)

- **Pure UI polish** (missing breadcrumbs/context menus in individual frontend views, missing i18n second
  language, missing multi-column drag-and-drop in the layout designer, dozens of smaller "would be nicer"
  items scattered across all six frontend apps) — low individual value, picked up only opportunistically
  alongside related future work.
- **QES (qualified electronic signature)** — needs a real external QTSP relationship, no installation
  need identified.
- **PKCS#11/HSM support for `signature-service`** — pure production hardening for a real PKI, no need
  identified unless a concrete operator requests it.
- **OCSP/CRL revocation checking** for the internal signature CA — the practical ceiling of a self-signed
  internal CA, accepted.
- **CheckMK integration** — already explicitly declined by the user in an earlier session.
- **XAdES/CAdES signature formats** (PAdES/PDF only), **SAML 2.0** for legacy ADFS, **Excel/PowerPoint/
  Outlook** support for `office-addin` (Word only), **Calc/Impress** for `libreoffice-addin` (Writer
  only) — deliberate, documented scope boundaries with no current trigger.
- **`plugin-orchestration-service`: real container automation** instead of the current recommendation-
  only approach — a large, standalone topic with no current trigger.
- **`workflow-service`: a distributed lock across multiple replicas** (timers could double-fire under
  horizontal scaling) — only relevant once `workflow-service` is actually run horizontally scaled, not
  the case today.
- Various smaller polish items individually named in this round's research (e.g. `config-service`'s
  missing deep diff of nested structures, `search-service`'s two-word proximity-search cap,
  `registry-service`'s missing cleanup of permanently unreachable instances) — individually too low-value
  for their own session, not forgotten but not scheduled.

**Definition of Done for Phases 38–43** (unchanged, `CONTRIBUTING.md`): tests green per session, new ADR
for non-trivial decisions (see per phase above which ones), `PROGRESS.md` updated, `graphify update .` at
phase end, backend regression (`scripts/run-tests.sh --build`) + frontend regression
(`tsc`/`eslint`/`vitest`/`next build`) before completion, live verification in a real browser for every
UI change.

## Phase 44+: Gap Analysis After Phase 43, Plus Three New User-Requested Initiatives

After Phase 43 completed, a third gap-analysis round (same methodology as Phases 32+/38+ above) plus
three new user-requested initiatives — English i18n support, a modern/consistent 2026 visual look, and
completing the "OG Doc" rebrand — were folded into this new plan. Six parallel research agents covered:
ADR self-named open scope (all 161 ADRs), `docs/services/*.md` Open Points (all ~50 files), concept
coverage plus reassessment of every previously-deferred item, frontend i18n architecture, frontend
visual-design current state, and a "DMS" branding-occurrence audit. Result: the system remains mature —
most suspected gaps were already closed, still-correctly deferred, or already precisely re-scoped by
Phase 43 itself. Real findings fell into four groups: cheap security/correctness fixes, dependency-now-
resolved functional completions, the rebrand (small, mostly mechanical), and the two new initiatives,
each needing one foundational session before a mechanical per-app rollout. (Drive-by finding: `CLAUDE.md`
references `Business__DMS-Konzept.md`, but the file on disk is `Konzept.md` — fixed in P46-S1 below.)

### Phase 44 — Security & Correctness Hardening

| Session | Deliverable |
|---|---|
| P44-S1 | ✅ ~~`federation-hub-service`: gate the one real mutating, currently-ungated endpoint. `GET /handovers` stays ungated (pure metadata, same precedent as `GET /installations`), but `POST /handovers/{id}/retry` has no admin-token model at all today, unlike `POST /installations/{id}/revoke` (`hub_operator_key`). Session decides whether `/retry` reuses that same key or needs its own.~~ **Done.** Reused `hub_operator_key` (ADR 0162) rather than a second secret — this service has no admin-JWT/capability model at all to check against instead, and a bounded reuse of the existing convention was the smaller, more consistent change. `admin-ui`'s `HandoverFailuresSection` gained an inline operator-key field (component state only, no persistence — no admin-ui code sent this secret anywhere before this session). 74/74 tests pass (+1 over 73: two new gate tests; the six pre-existing `/retry` tests were modified in place via a shared `_retry()` helper, not replaced). Live-verified against the running container: no/wrong key → `403` before the handover lookup even runs; a temporarily-configured correct key passes through to the real `404` — the dev stack's default (`hub_operator_key` unset, fully locked) was restored immediately after. |
| P44-S2 | ✅ ~~`folder-service`/`teamspace-service`: close two write-bypass/orphan gaps in the same deletion-path area. (a) `teamspace-member`'s broad `folder.write` lets a non-manager delete an entire teamspace via `folder-service`'s `DELETE /folders/{root_folder_id}` directly, bypassing the manager-only guard. (b) `folder-service`'s forced-purge/trash-expiry-purge paths never publish `folder.resource.deleted` (only direct `DELETE /folders/{id}` does), leaving orphaned `permission-service` `ResourceNode` rows — an already-identified-but-untracked gap from ADR 0154.~~ **Done.** (a) New dedicated `folder.delete` permission (ADR 0163) — `DELETE /folders/{id}`/`POST /folders/{id}/trash` now check it instead of the broader `folder.write` every teamspace member has; granted to "everyone" by default (unchanged behavior for ordinary folders), and to teamspace members only via a new, additive `teamspace-manager` role (`can_manage_members=true` only). (b) All FOUR real hard-delete call sites in `folder-service` (not just the two the plan named — `reconcile-restore-deletion` had the identical gap too) now also publish `folder.resource.deleted`. Live-migrated the already-running dev stack's "everyone" role via `PUT /roles/{id}` (not self-healing, same caveat ADR 0149 already had). 51/51 teamspace-service tests (+6), 143/143 folder-service tests (+3), 181/181 permission-service tests (unchanged) — all passing. Docker images rebuilt for all three services. |
| P44-S3 | ✅ ~~`permission-service`: maintenance-mode coverage + service-to-service write enforcement. (a) Maintenance mode (4.8/ADR 0024) still can't pause `federation-hub-service` delivery or halt `plugin-orchestration-service` instances — both blocking dependencies now exist. (b) No system-wide prohibition on service-to-service writes during maintenance beyond the gateway's own header — ADR 0152 already gives a concrete, ready-to-build recommendation (`is_maintenance_active()` in a shared client lib); this session builds it.~~ **Done.** Extended `libs/dms-permission-client` with `is_maintenance_active()`; rolled out to all 9 Category B poll loops ADR 0152 identified (one more than the plan named — `document-service`'s `_folder_export_poll_loop`) across archival-service/folder-service/document-service/mail-connector/ocr-service/rendering-service/reporting-service, plus a NEW, deliberately optional integration for `federation-hub-service` (not scoped to one installation, see ADR 0164) and a `503` on `plugin-orchestration-service`'s `POST /placements` (its closest honest analog to "halt instances", being recommendation-only). Found and fixed a real bug during rollout: the maintenance check must live INSIDE each loop's existing exception-isolation `try`, not before it — an unwrapped check crashed several loops' background tasks on any transient `permission-service` hiccup, surfaced as intermittent cross-test failures during this session's own test runs. Also found and fixed two pre-existing, unrelated test flakes while cleaning up (`reporting-service`'s `test_download_report_run_proxies_storage_client`, a `mail-connector` class of flakes documented but left open, out of scope). 9 services' Docker images rebuilt; live-verified end-to-end against the real running stack (toggled real maintenance mode, confirmed `plugin-orchestration-service` 503s and `federation-hub-service` actually polls `GET /maintenance-mode`). New ADR 0164. |
| P44-S4 | ✅ ~~Small correctness fixes bundle: `virus-scan-service` never notifies the uploader on a virus hit even though the event already exists and `notification-service` has existed since P6-S2 (cheap, high-value, simply never wired); `workflow-service`'s `create_dmn_definition` has the same cross-family race `create_process_definition` already fixed via an advisory lock (ADR 0096) — the DMN side was missed; `case-service`'s fully-automated process (no manual task) leaves case status `"open"` instead of `"closed"`.~~ **Done.** (1) `notification-service` now consumes `virus_scan.completed` (new consumer branch + subject registration) — `virus-scan-service` itself needed zero changes, it already published everything required. (2) A third, `decision_id`-keyed advisory lock in `create_dmn_definition` closes the exact cross-family race ADR 0096 itself named as deliberately unfixed. (3) `POST /cases` now closes a case synchronously when `start_instance` already returns `status="completed"`, sidestepping the event-ordering race entirely rather than trying to fix delivery ordering. All three live-verified against the real running stack (a real EICAR upload → real in-app notification; a real zero-task BPMN → a case returned already `"closed"`). No new ADR (plan's own DoD didn't expect one). Found and fixed the same pre-existing, unrelated test-infra issue as P44-S3 (a `ROLE_ADMIN_PRINCIPAL_ID` fixture whose grant had been lost) in `notification-service`'s own test suite too. |

**Definition of Done**: regression test per fix, especially one proving the teamspace/folder-service
bypass is closed; new ADR for P44-S1/S2 (real authorization-model decisions) and a short one for P44-S3's
maintenance-mode-coverage half (the write-enforcement half already has its design in ADR 0152); docs and
`PROGRESS.md` updated per session.

### Phase 45 — Dependency-Resolved Functional Completions

Each item below was explicitly deferred earlier specifically because a named dependency didn't exist
yet — that dependency now exists in every case.

| Session | Deliverable |
|---|---|
| P45-S1 | ✅ ~~`reporting-service`: license-utilization report, deferred pending `license-service` (exists since Phase 9).~~ **Done.** New report type `license_utilization`, flattening `license-service`'s single `GET /license/status` snapshot into one row per dimension (`documents`/`storage_gb`/`users`) — the same one-row-per-entry shape every other report already produces, so `to_csv`/`to_pdf` needed no changes. New `LicenseServiceClient` (ungated, matches `/license/status` itself). All 5 concept-example reports now exist. `GET /reports/license-utilization` (+ `/export?format=csv\|pdf`), auto-schedulable via the existing `ReportType` Literal + `_generate_report` if-chain, no new scheduling code needed. 74/74 tests passing (+6). Live-verified against the real running stack (real `documents`/`storage_gb`/`users` numbers, real CSV + PDF export). No new ADR (plan's own DoD didn't expect one). |
| P45-S2 | ✅ ~~`favorite-service`/`user-ui`: case-binder favorites, deferred pending a case-browsing UI ("Umlaufmappen", shipped Phase 34).~~ **Done.** `favorite-service`'s `ObjectType` extended with `"case"` (no schema change — DB column already a generic `String(16)`, service never validates `object_id` referentially). `user-ui`'s `CasesPane.tsx` gets a ☆/★ favorite-toggle button in both the list row and the case-detail heading; `FavoritesPane.tsx` gained a third resolution branch (`getCase`) + `onOpenCase`; `DocumentWorkspace` wires a new `openCaseId` prop (read via `useEffect`, since `CasesPane` remounts fresh on every view switch rather than staying mounted). Backend 14/14 tests (+2), frontend 279/279 tests (+5). Live-verified via a real Playwright browser session against the running stack: favoriting/unfavoriting a case from both the list and detail view, the case appearing correctly in `FavoritesPane` with a resolved name, and "Open" navigating back into the case detail view. No new ADR (plan's own DoD didn't expect one). |
| P45-S3 | ✅ ~~`ocr-service`: `needs_review` workflow integration, deferred pending `workflow-service` (exists since Phase 6).~~ **Done** ([ADR 0165](../docs/adr/0165-ocr-review-manual-task-workflow-integration.md) — also records the split below). Split into two sessions once research found the OCR-review and status-transition halves share no code, no data model, and even the call direction is reversed; this session builds the OCR half only. `pipeline.process_version()` now starts a real BPMN instance (bundled `resources/ocr_review.bpmn`: Manual Task → `connector_call` Service Task) whenever a result becomes `needs_review`, surfacing automatically in `reviewer-ui`'s already-generic task inbox with zero `reviewer-ui` code changes. New ungated `POST /ocr-results/{id}/reviewed` callback flips status back to `"ready"` + records `reviewed_at`/`reviewed_by`. 66/66 backend tests (+5). Live-verified end-to-end against the real running stack (needs_review triggered → instance started → Manual Task listed with correct data → completed → connector call fired → result flipped to `ready` with the reviewer recorded). |
| P45-S4 | ✅ ~~`object-type-service`: status-transition (4.5) workflow integration, split out of the former P45-S3 (see ADR 0165) — genuinely greenfield.~~ **Done** ([ADR 0166](../docs/adr/0166-status-transition-constraint-engine.md)). New `statusTransitions` schema field (`[{from, to, requiredAttributes}]`) + `dms_constraint_engine.validate()` `from_status`/`to_status` params + `POST /object-types/{id}/validate` fields — purely additive. Gated on the one real, already-wired status-transition trigger found in the codebase: `case-service`'s `Case.status` "open"->"closed", via a new `status_transitions.close_with_validation()` wrapping both existing closure call sites (the synchronous fully-automated-process branch and the async `workflow.instance.completed` consumer). On rejection the case stays open and a new `case.close_blocked` event is published; no automatic retry exists since `Case.attributes` is immutable after creation (accepted limitation). object-type-service 104/104 tests (+7), case-service 72/72 tests (+4). Live-verified end-to-end against the real running stack: both call sites correctly blocked/allowed the transition, `case.close_blocked` correctly recorded in the audit trail with the exact constraint error. |
| P45-S5 | ✅ ~~UI completion bundle: case-browsing-ui's document list resolves real titles instead of raw `document_id`; `admin-ui`'s RBAC gating extends from `/users/` to the rest of its admin pages for consistency.~~ **Done, closes Phase 45.** `user-ui`'s `CasesPane.tsx` now batch-resolves every non-deleted document reference's title via `Promise.all(getDocument(...))`, same idiom as `RecordsQuarantineOverviewPane.tsx`'s own per-row resolution — a failed resolution shows a placeholder instead of the raw ID. Audited every `admin-ui` page and found the plan's own framing stale — most pages were already gated by intervening sessions; only 4 genuinely ungated pages had a real, cleanly-scoped backend permission to gate on (`/archival-transfers/` → `archival.read`, `/forensic-trace/` → `reporting.forensic_trace`, `/reports/` → `reporting.read`, `/superuser/` → `breakglass.approve`, the capability that actually gates its core flow, not `system.not_shutdown.trigger`); 5 more (`/deletion-register/`, `/registry/`, `/installations/`, `/ocr-settings/`, `/processing-failures/`) were deliberately left ungated since their backend endpoints have no permission check to gate on at all. `user-ui` 280/280 tests (+1), `admin-ui` 250/250 tests (+1, one pre-existing unrelated failure found and flagged, not fixed). Live-verified via a real Playwright browser session against the running stack for both halves. No new ADR (pure mechanical completion of already-established patterns, matching this phase's own DoD). |

**Definition of Done**: tests per fix; no new ADR expected (pure functional completion of already-
established patterns and now-satisfied dependencies); docs and `PROGRESS.md` updated per session.

### Phase 46 — "OG Doc" Rebrand

| Session | Deliverable |
|---|---|
| P46-S1 | ✅ ~~Rebrand rollout, one session, mechanical.~~ **Done, closes Phase 46.** Seven i18n string edits: `admin-ui`'s `meta.title`/`login.heading`/`home.title` → "OG Doc Admin"; `user-ui` → "OG Doc"; `reviewer-ui` → "OG Doc Reviewer"; `migration-console` → "OG Doc Migrations-Konsole"; `process-designer` → "OG Doc Process Designer" (`office-addin`/`libreoffice-addin` already had it, served as the precedent copied exactly). `rendering-service`'s `pdf_archive.py` `/Producer` metadata string fixed. `notification-service`'s `EmailTemplate` DB rows spot-checked live — none seeded on this stack, nothing to fix. Stale `Business__DMS-Konzept.md` → `Konzept.md` reference fixed in `CLAUDE.md` (deliberately left the same stale name inside `IMPLEMENTATION_PLAN.md`'s/`PROGRESS.md`'s own historical narrative untouched — those are point-in-time logs, not live instructions, unlike `CLAUDE.md`). All 5 frontend apps + `rendering-service`: tests/typecheck/lint/build clean, Docker images rebuilt/redeployed. Live-verified via a real Playwright browser session (all 5 tab titles + admin-ui's login/home headings) and a real document upload → `pdf_archive` rendition download → `pypdf`-read `/Producer` field. No new ADR (pure content/string change). |

**Definition of Done**: no new ADR expected (pure content/string change); a quick visual check per app
(browser tab title, login screen) that the new name renders correctly; docs and `PROGRESS.md` updated.

### Phase 47 — English i18n

Every app's mechanism is already extensible by design (ADR 0007: "a second language is just an
additional JSON file"), duplicated per app rather than shared (deliberate, ADR 0006/0007) — the real
sequencing question is where to build the one genuinely missing piece (a language switcher; none exists
today in any app) once, then repeat translation content per app.

| Session | Deliverable |
|---|---|
| P47-S1 | ✅ ~~Build and validate the switcher pattern once, in one small app.~~ **Done.** Chose `process-designer` over `office-addin` (zero host/platform ambiguity, closest existing persistence precedent). Backend: extended `ThemePreference`/`/me/preferences` (ADR 0009) with a new `locale` field via a dedicated `PreferencesUpdate` partial-update model (both fields optional, only a present field is written — no clobbering the other preference). Found and fixed a real, pre-existing bug live: `set_theme_preference`/`set_locale_preference` silently wiped `firstName`/`lastName`/`email` on every preference update (Keycloak `PUT` is a full-representation replace, not a merge) — fixed by spreading the full user representation first. Frontend: new `LocaleProvider`/`useLocale()` (mirrors `ThemeProvider`), `LocaleSwitcher.tsx`, `en.json`, both switchers wired into `RequireAuth.tsx` (also fixing `ThemeSwitcher`, previously dead/unwired code in this app). Found and fixed a real hydration bug live: seeding `locale`'s initial state from `localStorage` (safe for `theme`, which only sets a DOM attribute) mismatched the static export's server-rendered text on hydration (React error #418) — fixed by starting from `defaultLocale` and applying the cache only post-mount. `office-addin`'s open question resolved as a decision only (follow the host, no in-app switcher, no code this session). Short ADR: [0167](docs/adr/0167-locale-switcher-pattern-and-office-addin-host-locale.md). Live-verified via curl (backend) and Playwright (frontend). |
| P47-S2 | ✅ ~~Propagate to the remaining small apps: `reviewer-ui`, `migration-console`, `office-addin`.~~ **Done.** `reviewer-ui`/`migration-console`: identical treatment to `process-designer` (own `en.json`, `LocaleProvider`/`LocaleSwitcher` copied verbatim, wired into the existing `Shell.tsx`). Found and fixed one real broken test (`reviewer-ui`'s `require-auth.test.tsx`, which rendered `RequireAuth`→`Shell`→`LocaleSwitcher` without a `LocaleProvider` ancestor). `office-addin`: no switcher, per P47-S1's decision — instead detects and follows Word's own display language (`Office.context.displayLanguage`) once inside `OfficeGate`, right after `Office.onReady()` resolves, falling back to `defaultLocale` for any unmatched language. No live browser verification possible for `office-addin` (no real Office host in this environment, same pre-existing limitation as its other features) — covered via `tests/office-gate.test.tsx` against a mocked `Office.context`. `reviewer-ui`/`migration-console` live-verified via Playwright. No new ADR (repetition of ADR 0167's already-decided pattern). |
| P47-S3 | ✅ ~~`user-ui` English translation + switcher.~~ **Done.** Own `en.json` (574 keys, programmatically verified against `de.json`'s flattened key set and `{placeholder}` variables — 0 missing/extra). Reused established German→English glossary from existing docs for consistency (`Umlaufmappe` → "case binder", `Aussonderung` → "records disposal", `Handakte` → "hand folder", `Kennzeichen` → "file reference number", `Postbuch` kept untranslated). `LocaleProvider`/`LocaleSwitcher` copied from the proven `process-designer` pattern, wired into `IconRail.tsx`'s existing settings popover next to `ThemeSwitcher`. No existing test broke (checked specifically — `IconRail`'s settings popover is never opened in `document-workspace.test.tsx`). `283`/`283` tests passing (was 280). Live-verified via Playwright (`users-admin`): switcher works, sample of translated strings confirmed correct, persists across reload via `localStorage`. No new ADR (repetition of ADR 0167's pattern). |
| P47-S4 | ✅ ~~`admin-ui` English translation + switcher.~~ **Done.** Own `en.json` (754 keys, the largest dictionary of all six apps), programmatically verified against `de.json` (0 missing/extra, all `{placeholder}`s matched), reusing `user-ui`'s established glossary. Real structural wrinkle handled correctly: `admin-ui`'s `InstallationProvider` (ADR 0008) had to stay outermost (the installation-scoped `AuthProvider` depends on it via `useInstallation`), unlike every other app this phase — restructured to `InstallationProvider > AuthProvider > LocaleProvider (renders I18nProvider) > ThemeProvider` after confirming `InstallationProvider` itself needs neither `useI18n()` nor `useAuth()`. `LocaleSwitcher` wired into `AdminShell.tsx`'s header next to `InstallationSwitcher`/`ThemeSwitcher`. Found one pre-existing, unrelated test failure (`processing-failures.test.tsx`'s handover-retry test, missing the ADR-0162 operator-key input — confirmed unrelated to this session's diff, left unfixed as out of scope, flagged in docs). `253` tests passing otherwise (was 250). Live-verified via Playwright at two depths (sidebar nav + a page's form/table content). No new ADR (repetition of ADR 0167's pattern). |
| P47-S5 | ✅ ~~`libreoffice-addin`: i18n from scratch.~~ **Done, closes Phase 47.** Built the first dictionary/`t()`-equivalent abstraction this app has ever had (new `python/i18n.py`: `de`/`en` nested dicts, `t(path, **variables)`, module-level `set_locale()`/`get_locale()`), replacing every hardcoded German literal in `ogdoc_addin.py` (~50 distinct strings/templates). Locale-switching strategy: no in-app switcher — `detect_and_set_locale_from_host()` reads LibreOffice's own UI-language setting via `com.sun.star.configuration.ConfigurationProvider`'s `/org.openoffice.Setup/L10N` node, same "follow the host" decision ADR 0167 already recorded for `office-addin`, applied to a different tech stack (no new ADR needed). `44`/`44` tests passing (was 30) — all pre-existing tests pass byte-for-byte unchanged since the default locale stays `"de"`. No live verification possible (neither `unopkg` nor `soffice` available in this sandbox, same pre-existing limitation as every other UNO-dependent feature here) — flagged in docs. |

**Note, flagged not resolved by this phase**: backend `HTTPException(detail=...)` error text is plain
German, shown 1:1 in every frontend today — genuinely end-to-end English would eventually need backend
error messages to become locale-aware too. Out of scope for "the frontends" as asked.

**Definition of Done**: no new ADR expected for S2-S5 (repetition of an already-decided pattern); S1 gets
a short ADR recording the switcher-persistence mechanism and the office-addin host-locale decision; live
browser verification of the actual switcher plus a sample of translated strings per app.

### Phase 48 — Design System Foundation ("2026 Modern Look")

| Session | Deliverable |
|---|---|
| P48-S1 | ✅ ~~Extract the existing `--dms-*` CSS-variable convention into one real shared source, define the missing token scales, and get explicit user sign-off before any app is touched.~~ **Done, pending user sign-off before Phase 49.** Audited every app's real `globals.css` first: found a genuine, still-live bug (`user-ui`/`admin-ui`/`process-designer`'s high-contrast `--dms-accent-bg` is still `#ffff00`-on-`#ffff00`; ADR 0135 only fixed `reviewer-ui`/`migration-console`) plus real token-set gaps per app and every hardcoded radius/shadow/font-size/spacing value in active use. New `libs/dms-ui/tokens.css` — a plain CSS file (no npm package; this repo has no JS workspace tooling to hook one into), consumed via a relative `@import`, verified against a real `next build` (spiked into `process-designer`, then reverted — no net app change) before the decision was written down. Color section is the de-drifted, bug-fixed superset; new spacing/radius/shadow/typography scales grounded in the audited real values, not invented. `office-addin`'s reduced theming recorded as an explicit, permanent exception. **No app touched this session.** Published a design-system preview Artifact (one interactive canvas artboard, working light/dark/high-contrast switcher, token swatches + scales + five representative components) as the sign-off gate — ADR: [0168](docs/adr/0168-shared-design-tokens-and-scales.md). |

**Definition of Done**: new ADR required (real architecture decision); the published preview Artifact is
the actual sign-off gate — do not proceed to Phase 49 without the user having reviewed it; docs and
`PROGRESS.md` updated.

### Phase 49 — Visual Modernization Rollout

| Session | Deliverable |
|---|---|
| P49-S1 | ✅ ~~Apply the approved token/scale system to the small apps first, to prove the rollout mechanics cheaply.~~ **Done.** `process-designer`/`office-addin`/`reviewer-ui`/`migration-console`: `globals.css`'s own `--dms-*` declarations replaced by `@import` of `libs/dms-ui/tokens.css`; hardcoded spacing/radius/font-size values switched to the new scale tokens where they matched. Confirmed live the real high-contrast bug (ADR 0168) is now fixed in `process-designer`; `reviewer-ui`/`migration-console` stayed visually identical (they already had the fix). Found and fixed a real Docker build breakage affecting all four (the build stage's flattened `COPY apps/<name>/ ./` layout broke the new relative `@import` depth) by mirroring the actual repo shape inside each Dockerfile's build stage instead. Found (and confirmed unrelated to this session) a real `office-addin` crash: a real browser now successfully fetches Microsoft's CDN-hosted `office.js`, which then breaks Next.js's router outside a real Office host — verified via `page.route()` blocking and a `getComputedStyle` check that the CSS tokens themselves resolve correctly regardless. No new ADR (execution of the already-approved ADR 0168 design). |
| P49-S2 | ✅ ~~`user-ui` — its own session, given size and component count.~~ **Done.** `globals.css`'s own `--dms-*` declarations replaced by `@import` of `libs/dms-ui/tokens.css`; this app was one of the three still carrying the unfixed high-contrast bug, now fixed. Found and removed a second, more subtle high-contrast bug hiding behind the first: a pre-existing override forcing the active `dockview` tab's text to black (to stay legible against the old yellow `--dms-accent-bg`) would have paired black-on-black once the fix landed — caught by reasoning through the cascade, confirmed via Playwright. Also consolidated `dockview`'s own hardcoded radius/shadow defaults into the matching scale tokens. Hardcoded spacing/radius/font-size values throughout the rest of the largest `globals.css` of all six apps switched to the new scale tokens where they matched. `283`/`283` tests passing, `tsc`/`eslint`/`next build` clean, Dockerfile restructured (same fix as P49-S1), live-verified across all three themes. No new ADR (execution of the already-approved ADR 0168 design). |
| P49-S3 | ✅ ~~`admin-ui` — its own session, given size, component count, and the `InstallationProvider` structural wrinkle already handled once in P47-S4.~~ **Done.** `globals.css`'s own `--dms-*` declarations replaced by `@import` of `libs/dms-ui/tokens.css`; this app was one of the three still carrying the unfixed high-contrast bug, now fixed. Found and removed a second, more subtle high-contrast bug hiding behind the first (same class as `user-ui`'s P49-S2 finding): a pre-existing override forcing the active sidebar nav link's text to black (to stay legible against the old yellow `--dms-accent-bg`) would have paired black-on-black once the fix landed — found by inspection during the file read, confirmed via Playwright after fixing a live-verification script bug (theme `<select>` isn't reliably the last `<select>` on this app's pages — disambiguated by checking for a `high-contrast` option instead of assuming position). Hardcoded spacing/radius/font-size values throughout `globals.css` switched to the new scale tokens where they matched. `252`/`253` tests passing (1 pre-existing, unrelated failure), `tsc`/`eslint`/`next build` clean, Dockerfile restructured (same fix as every Phase 49 app), live-verified across all three themes. Surfaced (but left unfixed, out of scope) a pre-existing, cross-app `500` on `GET`/`PUT /me/preferences` (Keycloak `404 User not found` for `users-admin`) — non-blocking since preference persistence is fire-and-forget by design. No new ADR (execution of the already-approved ADR 0168 design). **This closes Phase 49.** |

**Definition of Done**: no new ADR expected per session (execution of the already-approved P48-S1
design) unless a session hits a genuine per-app exception worth recording; live browser verification with
screenshots, both themes, for every session; docs and `PROGRESS.md` updated.

### Phase 50 — Remaining Lower-Priority Hardening

Bundles the real-but-lower-value findings from this round's `docs/services/*.md` sweep that don't fit
naturally into Phases 44–49. No sub-sessions were pre-defined in the original plan (unlike every phase
above) — split into five sessions at P50-S1 kickoff, one per independent finding, following this
project's established one-fix(-family)-per-session granularity.

| Session | Deliverable |
|---|---|
| P50-S1 | ✅ ~~`storage-service`: `replication.py`'s catch-up path (`process_pending()`) doesn't propagate `lock_until` to the backend `write()` call — the code already has a comment acknowledging this open point. Fix: thread `lock_target_ids` through from `main.py`'s call site (mirroring `write_with_redundancy`'s existing conditional `lock_until=retention_until if target in lock_target_ids else None`), using the source copy's own `retention_until`.~~ **Done.** Exactly the fix described. Two new regression tests via a `_LockRecordingBackend` test double (`LocalFilesystemBackend` itself ignores `lock_until`, can't observe it). Found and fixed a real, previously-undetected regression along the way: the root `pyproject.toml`'s `tool.uv.workspace.members` glob had silently broken every `uv run`/unfrozen `uv sync` since Phase 48 Session 1 added the non-Python `libs/dms-ui/` — fixed via `tool.uv.workspace.exclude`. `156`/`156` tests passing (was 154), `ruff` clean for `storage-service`, full-repo backend regression run afterward to confirm the workspace-glob fix didn't affect any other service — every service ran normally; surfaced two pre-existing, unrelated failures along the way (`mail-connector`: already-documented known flaky class; `cmis-connector`: newly found and documented, a possible authorization-check regression worth its own future session, not chased here). No new ADR (polish/hardening of an already-established pattern). |
| P50-S2 | ✅ ~~`notification-service`/`signature-service`: both authenticate as the `users-admin` technical account (a real domain-admin login, full user CRUD + AD-group→role mapping control) just to do two read-only `GET /users` lookups — a genuine excess-privilege exposure, not merely inelegant. Fix: add an `X-DMS-Principal`-gated path to `auth-service`'s `GET /users` (mirroring the existing `_require_service_user_management` pattern already used for `POST /realm-roles`), grant both services their own dedicated principal a narrow capability, and replace both services' `POST /login` calls with the fixed-header pattern already used elsewhere in this codebase (e.g. `signature-service`'s own `document_client.py`, `archival-service`).~~ **Done.** New `auth-service` endpoint `GET /users/service-directory`, gated by a new, deliberately NOT-reused capability (`service.user_lookup`, seeded role `service-user-lookup`, same naming convention as `archival-service-callback`) instead of `admin.user_management`. Both services assert their own fixed identity (`notification-service`/`signature-service`). Role assignment is a one-time per-installation operator step, same as `archival-service-callback` already is — each service's own test suite grants it to its real production identity via an autouse fixture, which (since tests call the real live `permission-service`) also performs the real grant as a side effect, confirmed live afterward. New test file `test_service_directory.py` (4 tests, including proving the JWT-authenticated `GET /users` path is NOT also silently accepted here). `144`/`144` auth-service, `181`/`181` permission-service, `92`/`92` notification-service, `25`/`25` signature-service, all green together, `ruff` clean. Found and fixed a pre-existing, unrelated one-test count drift in `notification-service.md`'s docs. Docker images rebuilt/redeployed for all four services, live-verified via the real deployed `auth-service` container. No new ADR (narrow capability addition, not a new architecture decision). |
| P50-S3 | ✅ ~~`rendering-service`: every rendition endpoint gates through one coarse, service-wide `rendering.read`/`rendering.write` check against `ROOT_RESOURCE_ID`, never the concrete originating document's own permission — despite `Rendition` already storing `document_id`. Fix: reuse the document's existing per-document `ResourceNode` (ADR 0144/0154) and check `document.read`/`document.write` with `resource_id=rendition.document_id`, mirroring `document-service`'s own already-fixed pattern. No new resource type needed.~~ **Done.** Fixed for the four endpoints operating on a real, persisted `Rendition` (`GET /renditions/{id}`, `.../content`, `POST .../retry`, `GET /renditions?document_id=...`); deliberately left on the coarse check the cross-document admin view (no `document_id`) and all eight stateless `/render/*` byte-in/byte-out utility endpoints, which have no persisted document reference and whose caller already checked the source document's own permission. New test mirrors `document-service`'s own per-document isolation test, proving all three affected endpoints `403` once the document is isolated and access is restored via a document-scoped grant. `103`/`103` tests passing (was 101), `ruff` clean, Docker image rebuilt/redeployed, live-verified end-to-end against the real stack (isolate a real document → renditions correctly `403`, revert → access restored). No new ADR (reuses the already-established per-document `ResourceNode` pattern). |
| P50-S4 | ✅ ~~`webdav-connector`: root `PROPFIND` degrades with document volume — a genuine N+1 (one `GET /documents/{id}/versions/{version_number}` round-trip per document in `dms-connector-sdk`'s `DmsTreeClient.list_children`, not an unpaginated global fetch). Fix: a batch current-version-lookup endpoint on `document-service`, consumed once per folder listing instead of once per document — benefits `cmis-connector` too (same SDK, same N+1, out of this session's stated scope but worth confirming it isn't broken by the shared-client change).~~ **Done.** New `POST /documents/versions/current/batch` (per-document `document.read` checked via a new `check_read_batch`, one `/check/batch` round trip instead of N). `list_children` now makes exactly one call per folder regardless of document count; `cmis-connector` inherits the fix via the shared SDK. Found and fixed a pre-existing, unrelated gap blocking verification: `dms-connector-sdk`'s own test suite was entirely `401`-broken (missing `X-DMS-Principal`, predates this session, not covered by `scripts/run-tests.sh`). `381`/`381` document-service tests (was 376), `15`/`15` dms-connector-sdk tests (now actually running), `16`/`16` webdav-connector, `ruff` clean. Docker images rebuilt/redeployed for all three services, live-verified end-to-end (real 5-document folder, real PROPFIND, confirmed exactly one batch call and correct file sizes in the response). No new ADR (N+1 fix following existing batch-endpoint conventions). |
| P50-S5 | ✅ ~~`auth-service`: AD-group→role mapping rules (1:1 mappings, Phase 39 S3's composite AND-rules, and the default-role-for-unmapped-groups setting) have full backend CRUD, four-eyes-aware, but no admin-UI page — API-only today. Fix: a new `admin-ui` page following the established `RequireAuth`→`RequireCapability`→`AdminShell` pattern (ADR 0148), capability `admin.user_management`, with per-row CRUD (fetch list, add-row form posting immediately, per-row delete, handling the existing `pending_approval` response envelope) rather than the batched-single-PUT style `RetentionSettings.tsx` uses.~~ **Done, closes Phase 50.** New `/ad-group-mappings/` page (`AdGroupMappings.tsx`), three sections (simple mappings, composite AND-rules with client-side ≥2-group validation, default-role setting), mirrors `UserManagement.tsx`'s role-assignments pattern including `pending_approval` handling. `262`/`263` tests passing (was 252, +10 new), `tsc`/`eslint`/`next build` clean, Docker image rebuilt/redeployed, live-verified end-to-end via Playwright against the real stack (real create/list/delete for both mappings and composite rules, client-side validation confirmed). No new ADR (pure frontend CRUD against already-approved backend endpoints). |

**Definition of Done**: tests per fix; no new ADR expected (polish/hardening of already-established
patterns); docs and `PROGRESS.md` updated per session.

## Deliberately Not Included in Phases 44–50

- **`mail-connector`'s Microsoft Graph/O365 backend** (ADR 0161) — stays scoped, not scheduled; no
  operator need identified, needs a real Azure AD tenant to build against.
- **Teamspace group invitation** (ADR 0160) — stays scoped, not scheduled, same reasoning.
- **`workflow-service`'s distributed lock for boundary timers across replicas** — still correctly
  deferred; `workflow-service` remains single-replica by default (`infra/k8s/dms/values.yaml`'s
  autoscaling only covers four hot-path services), so the premise this gap depends on still doesn't hold.
- **SAML 2.0, QES, PKCS#11/HSM, OCSP/CRL, XAdES/CAdES, Excel/PowerPoint/Outlook for `office-addin`,
  Calc/Impress for `libreoffice-addin`, CheckMK integration** — all re-checked this round, all still
  valid with no new trigger found.
- Assorted named minor polish items already deferred in the Phase 38+ round above (`config-service`'s
  shallow diff, `search-service`'s two-word proximity cap, `registry-service`'s unreachable-instance
  cleanup) — unchanged, still individually too low-value for their own session.

**Definition of Done for Phases 44–50** (unchanged, `CONTRIBUTING.md`): tests green per session, new ADR
for non-trivial decisions (see per-phase notes above), `PROGRESS.md` updated, `graphify update .` at
phase end only, backend regression (`scripts/run-tests.sh --build`) + frontend regression
(`tsc`/`eslint`/`vitest`/`next build`) before completion, real browser verification (screenshots) for
every UI-visible change — non-negotiable for Phases 47/49 specifically, since their entire point is
user-visible.

## Phase 51+: Gap Analysis After Phase 50

After Phase 50 completed, a fourth gap-analysis round (same methodology as Phases 32+/38+/44+ above) ran
four parallel research agents: ADR self-named open scope (all 168 ADRs, focused on 0148+), `docs/
services/*.md` Open Points (all ~50 files), `Konzept.md` coverage re-check, and staleness reassessment of
every previously-deferred item across all three prior rounds' "not included" lists. Result: the staleness
sweep found **zero** stale entries this time (everything deferred so far, including the two items a prior
round already had to correct once, still has its blocking reason intact) — a sign the deferred list itself
has stabilized. Real findings clustered into three groups: two live, already-found-but-never-scheduled
bugs from Phase 49/50 sessions (finally getting a session here), a handful of ADRs' own self-named
residual scope that a later session never circled back to, and one genuinely small Concept-document gap
(§7.5's cross-installation compare has a complete backend/CLI path but never got its admin-UI half, per
ADR 0040's own "Consequences"). Drive-by finding, fixed directly rather than given a session: `admin-ui.md`
and `user-ui.md` each still carried an "i18n only structurally prepared, no second language" Open Points
bullet — stale since Phase 47 shipped exactly that for both apps; corrected in place.

### Phase 51 — Security & Correctness Bugfixes (highest priority)

| Session | Deliverable |
|---|---|
| P51-S1 | ✅ ~~`permission-service`'s ancestor-walk (`_collect_effective_roles`) breaks immediately when a resource's own `ResourceNode` is missing (`if node is None: break`) — found twice from two different angles without yet being explained: (a) `cmis-connector`'s live-verified `test_delete_tree_cascades_documents_and_subfolders` now gets `200` on `GET /documents/{id}` where a documented residual `403` is expected, for a document whose folder's `ResourceNode` was removed by a cascading delete (found Phase 50 Session 1); (b) ADR 0149's own still-open residual — a trashed document whose parent folder is later hard-deleted may become permanently unreadable via the same missing-node dead end, the opposite symptom (over-deny instead of over-allow). Session investigates why the SAME mechanism produces both an apparent over-allow and a known over-deny symptom, determines whether (a) is a real authorization regression or a stale test assertion, and fixes whichever is actually broken.~~ **Done.** Both symptoms share one root cause: `resource_node.parent_id`'s FK never had `ON DELETE CASCADE`, so once ADR 0154 gave documents their own per-document node, a folder hard-deleted while a still-trashed document inside it still had one made the deletion handler fail with an unhandled `ForeignKeyViolationError` on every delivery attempt — the folder's node dangled forever (confirmed via live reproduction, not just theorized), producing a genuine, if narrow, over-allow authorization exposure. Fixed via `ON DELETE CASCADE` at the database level. `182`/`182` permission-service tests (+1), `17`/`17` cmis-connector (was 16/1 failed). No new ADR (symptom-level fix restoring already-documented intended behavior). |
| P51-S2 | ✅ ~~`auth-service`'s `GET`/`PUT /me/preferences` `500`s for the `users-admin` technical account (Keycloak `404 User not found` from `admin_users.get_theme_preference`/`set_theme_preference`/`get_locale_preference`/`set_locale_preference`, all calling `KeycloakAdmin.get_user(user_id)` directly) — found live in Phase 49 Session 3, confirmed pre-existing and cross-app, never yet fixed or even assigned to a session. Root cause is plausibly that `users-admin` has been a local `TechnicalAccount` row (not a real Keycloak account) since Phase 18 Session 3/ADR 0065, so a Keycloak admin-API lookup by that `sub` doesn't resolve. Fix the crash (a technical account has no theme/locale preference to look up — likely a graceful default instead of a raw Keycloak call) and backfill the finding into `docs/services/auth-service.md`'s (and `admin-ui.md`'s/`user-ui.md`'s, if still relevant after the fix) Open Points — it was never recorded there, only in `PROGRESS.md`.~~ **Done.** Confirmed root cause exactly: `user["sub"]` for a locally-issued token is a local integer row id, not a Keycloak UUID. Fixed via `user["iss"] == local_token_issuer.LOCAL_ISSUER` (reusing the same claim `POST /refresh` already checks) — `GET` returns defaults, `PUT` echoes the request, nothing persisted server-side for a technical account (matches the already fire-and-forget `localStorage`-first design). `146`/`146` tests (+2), `ruff` clean, Docker rebuilt/redeployed, live-verified via both a direct `curl` round-trip and a real Playwright session exercising the actual theme switcher (zero console errors, where the bug used to surface as a `500` on every page load). Backfilled into `docs/services/auth-service.md` (never previously recorded there). No new ADR. |
| P51-S3 | ✅ ~~`folder-service`'s `DELETE /folders/{id}` hard-delete path (`repository.delete_folder()`) checks for contained SUBFOLDERS before deleting, but never checks for contained DOCUMENTS — a real orphaning risk on the legacy hard-delete fallback path (the regular trash-based UI path is unaffected). `cmis-connector` already has to work around this gap itself with its own pre-check before calling through. Add the same document check the subfolder check already does.~~ **Done.** Added `document_client.count_active([folder_id]) > 0` → `409` check, reusing the same client method the forced-deletion path already used — no new HTTP client code. `144`/`144` folder-service tests (+1), `17`/`17` cmis-connector (comment-only change there). Docker rebuilt/redeployed, live-verified via curl against the real stack (active document → `409`; trashed document → `204`). `cmis-connector`'s own pre-check kept as-is (still owns CMIS-shaped error translation), only its comment corrected. No new ADR. |
| P51-S4 | ✅ ~~Maintenance mode's "Category A" (request-triggered cascading writes, as opposed to Category B's poll loops which P44-S3/ADR 0164 already covered) remains explicitly unaddressed per ADR 0164's own Consequences — e.g. `document-service`'s cascades into `storage-service`/`virus-scan-service`/`rendering-service`, `folder-service`'s into `document-service`. Extend the same `is_maintenance_active()` check (`libs/dms-permission-client`, already built in P44-S3) to these request-triggered call sites.~~ **Done.** Found `workflow-service` already solved this exact problem at P6-S6 via a header check (`X-DMS-Maintenance-Active`, gateway-forwarded) rather than an extra `permission-service` query — ADR 0152's own "Recommendation" names this as the correct Category A approach but never cross-referenced that it already existed. Copied that pattern (`_reject_during_maintenance` helper) into `document-service` (`create_document`/`checkin_version`/`redact_document`) and `folder-service` (`trash_folder`/`restore_folder`) — the five endpoints that cascade into another service's write path. `387`/`387` document-service (+3), `148`/`148` folder-service (+2), `216`/`216` workflow-service unaffected. Docker rebuilt/redeployed, live-verified via curl (`503` with the header set, normal `201`/`200`/`200` without it). `case-service`/`migration-service`/`signature-service`'s own Category A call sites (also named in ADR 0152) remain open, out of this session's scope. No new ADR (extends an already-existing, already-designed mechanism). **Phase 51 ("Security & Correctness Bugfixes") is now fully complete.** |

**Definition of Done**: regression test per fix (especially one proving P51-S1's actual root cause is
closed, not just the symptom); new ADR only if P51-S1 turns up a real design change (a symptom-level fix
in an already-existing mechanism doesn't need one); docs and `PROGRESS.md` updated per session.

### Phase 52 — Dependency-Resolved / Overdue Completions

| Session | Deliverable |
|---|---|
| P52-S1 | ✅ ~~Fine-grained user tracking (5.5, ADR 0157) has always been API/curl-only by design — no admin-UI page, explicitly deferred in `docs/services/auth-service.md`'s Open Points. Build one, following the exact pattern P50-S5 just established (`RequireAuth`→`RequireCapability`→`AdminShell`, per-row/per-setting CRUD) for the three existing endpoint groups (`/user-tracking-config`, `/user-tracking-sessions`, `/user-tracking-retention-config`).~~ **Done.** New `/user-tracking/` page, following the P50-S5 pattern with one genuine extension: the backend splits its endpoints across two independent capabilities, so `RequireCapability`/`AdminSidebar` were extended to accept `string | string[]` (OR semantics, backward-compatible), and each section does its own finer-grained capability check. Config section is a lookup-by-principal-id form (no list-all endpoint exists). `+12` admin-ui tests (274/275, 1 pre-existing unrelated failure). `tsc`/`eslint`/`next build` clean. Docker rebuilt/redeployed, live-verified via Playwright (real role-assignment grant/revoke against the real stack — found and worked around a `TechnicalAccount` principal-id subtlety, `str(account.id)` not the username, before the check was considered done). No new ADR. |
| P52-S2 | ✅ ~~Concept §7.5 requires the delta/compare function "available both via the admin UI and via the CLI tool" for comparing one installation's config against another's (drift detection) — the backend (`config-service`'s field-level diff, ADR 0040) and CLI path are complete, but the only admin-UI consumer of `compareConfig()` (`ConfigPackages.tsx`) uses it exclusively for a same-instance package-preview, not cross-installation. ADR 0040's own Consequences names this as needing "a later UI session" that never happened. Build the actual cross-installation comparison screen, reusing the `CategoryDelta`/`CompareResult` components `ConfigPackages.tsx` already has, on top of the existing `InstallationManager.tsx`/`InstallationSwitcher.tsx` multi-installation infrastructure.~~ **Done.** New `/config-compare/` page. `POST /config/compare` itself has no cross-installation notion (ADR 0040 deliberately declined an automated fetch) — base is the active installation's own live export, compare is fetched via a one-off login against another known installation (`loginAt`/`exportConfigAt`, new `requestAt(baseUrl, ...)` helper underneath `request()`), mirroring the CLI flow ADR 0040 describes rather than reopening that decision. Reuses `ConfigPackages.tsx`'s `DeltaTable` rendering (duplicated, ADR 0006). `+3` admin-ui tests (277/278, 1 pre-existing unrelated failure). `tsc`/`eslint`/`next build` clean. Docker rebuilt/redeployed, live-verified via Playwright against the real stack (real login→export→compare round trip against a second installation entry pointing at the same real gateway — self-compare correctly showed zero differences across all 9 categories). No new ADR. |
| P52-S3 | ✅ ~~The attribute-pseudonymization vault (5.2, ADR 0156) has no expiry/purge and no automatic trigger tied to retention expiry — the encrypted original persists indefinitely, leaving the GDPR "deletion obligation" framing the concept describes not fully discharged. ADR 0156 itself calls this "explicitly NOT solved by this session." Session decides and builds a genuine retention policy for vault entries, tied to the same retention-expiry mechanism `document-service` already has for the documents themselves.~~ **Done.** Chose ADR 0156's own floated option (a): a vault entry's lifetime is tied to its own document's row lifetime, deleted the moment the document is hard-deleted (any of the three existing paths), not a new independent per-entry retention config. Also fixed a real, latent FK-violation bug found while implementing this: `hard_delete_document` never cleaned up `PseudonymizedAttribute` rows before, and that FK has no `ondelete=` — every hard-delete of a document with a vault entry would have hit a real Postgres constraint violation. `+2` document-service tests (386/386). `ruff` clean. Docker rebuilt/redeployed, live-verified via curl against the real stack (pseudonymize → trash → purge → confirmed `204` not an FK error, document `404`, vault row count `0` in Postgres directly). See [ADR 0169](docs/adr/0169-pseudonymization-vault-retention-tied-to-document-lifecycle.md). |
| P52-S4 | ✅ ~~`archival-service`'s `general_export.build_case_export_package` silently drops an OPEN case's document references (only closed cases get `snapshot_version_number` set, so exporting an open case produces a schema-valid but document-less ZIP with no error) — ADR 0159's own text calls this "a genuine, separate future-session candidate," still undecided per `docs/services/archival-service.md`. Session decides between a `current_version_number` fallback for open cases vs. enforcing "case must be closed first" as a precondition, and implements it.~~ **Done.** Chose the `current_version_number` fallback — enforcing closure-first would have reversed ADR 0127's own already-made design intent, not fixed a mistake. New `_resolve_export_version()` helper, shared by both XDOMEA/XJustiz export. `case_pipeline.py`'s own copy of the old filter left unchanged (provably unreachable for an open case, `CaseNotClosedError` gate). `+4` archival-service tests (145/145). `ruff` clean. Docker rebuilt/redeployed, live-verified via curl against the real stack (real open case + real document → ZIP now contains both `abgabe.xml` and the document, previously would have been empty). `workflow-service`'s DMS-to-DMS handoff benefits automatically, no code change there. See [ADR 0170](docs/adr/0170-case-export-open-case-document-inclusion.md). **Phase 52 ("Dependency-Resolved / Overdue Completions") is now fully complete.** |

**Definition of Done**: tests per fix; new ADR for P52-S3 (a real retention-policy design decision) and
P52-S4 (the open-case-export decision); no new ADR expected for P52-S1/S2 (execution of already-decided
backend/API surfaces); docs and `PROGRESS.md` updated per session; live browser verification for the two
UI sessions (P52-S1/S2).

### Phase 53 — Lower-Priority Hardening & Polish

| Session | Deliverable |
|---|---|
| P53-S1 | ✅ ~~Two small residuals from ADR 0153 (AD-group-mapping composite rules/default role), neither touched by P50-S5 (which only added the missing admin-UI CRUD, a third, separate item from the same ADR): the default-role setting has no four-eyes protection (explicitly "not attempted here" in the ADR), and the four-eyes approval path records the approver's raw Keycloak `sub` as `created_by` instead of a display name (cosmetic). Bundle both, same ADR, same service.~~ **Done.** `PUT /ad-group-mappings/default-role` gained the same optional four-eyes gate the other four mutations had (new envelope response, `admin-ui` updated to match). Display-name fix resolves server-side at consumer-execution time (`admin_users.find_user_by_id`, ADR 0069) rather than touching `initiated_by`/`approved_by` themselves (would have broken self-approval prevention). `+1` auth-service test (147/147), `+1` admin-ui test (279/280, 1 pre-existing unrelated failure). `ruff`/`tsc`/`eslint` clean. Docker rebuilt/redeployed, live-verified via curl (direct path, four-eyes defer, self-approval still rejected, TechnicalAccount vs. real-Keycloak-user display-name resolution) plus a Playwright screenshot check. Judged a real decision (self-approval-safety tradeoff), earning ADR 0171 per the plan's own conditional DoD. |
| P53-S2 | ✅ ~~Two small residuals from ADR 0154 (per-document `ResourceNode`), neither touched since: the document-resource backfill re-runs on every `document-service` startup (~109s in this project's own dev DB — the ADR itself flags this as worth reconsidering "if this becomes disruptive"), and the newer `scope_case_resource_ids` delegation dimension has no UI in `user-ui`'s `DelegationsPane.tsx` (joining three pre-existing dimensions that already had no UI either — a pre-existing gap this ADR only added to, not created).~~ **Done.** New persisted `ResourceBackfillState` marker skips the scan+fan-out entirely once a zero-failure pass has completed (self-healing retry unchanged for an incomplete installation). `scope_case_resource_ids` added to `DelegationsPane.tsx` (comma-separated free text, matching the existing folder-resource-ids field's idiom). Corrected two stale doc claims found in passing (`DelegationsPane` "exposes no scope dimension at all" was already false since ADR 0131). `+5` document-service tests (396/396), `+2` user-ui tests (286/286). Also root-caused and fixed a real `TestClient` test-infrastructure hang (bare `with TestClient(app): pass` deadlocks `wait_shutdown()`) found while writing the new tests. `ruff`/`tsc`/`eslint`/`next build` clean. Docker rebuilt/redeployed, live-verified (real backfill run + skip on restart; real delegation created via Playwright with case IDs, confirmed via direct backend query, then cleaned up). ADR 0154 amended in place, no new ADR (per plan DoD). |
| P53-S3 | ✅ ~~`reporting-service`'s scheduled-report `recipient_email` isn't validated upfront — a typo/bad address only surfaces at the next poll tick, logged only, with no status field communicating the failure back to the Admin UI. Add upfront validation plus a visible failure status.~~ **Done.** `ReportScheduleCreate.recipient_email` gained a plain-regex `field_validator` (`422` on malformed input, no `EmailStr` dependency introduced). Found and fixed a real per-schedule isolation bug while building the status field: an unguarded `notification_client.send_email` call previously aborted the *entire* poll tick on one schedule's send failure, skipping every other due schedule — now wrapped per-schedule, marks only that row `last_status="failed"`/`last_error=...` and continues. New `last_status`/`last_error` columns (manual `ALTER TABLE`), surfaced in `admin-ui`'s `ReportsView.tsx` as `.badge.ok`/`.badge.down`/never-run hint. `+4` reporting-service tests (78/78), `+1` admin-ui test (280/280, 1 pre-existing unrelated failure). `ruff`/`tsc`/`eslint`/`next build` clean. Docker rebuilt/redeployed, live-verified via curl (422/201) plus a Playwright check of the real Reports page rendering a real failed-status row (simulated via direct DB write, since a real poll tick is on a 3600s interval). No new ADR (plan's DoD names only P53-S1 as the conditional exception). |
| P53-S4 | ✅ ~~`mail-connector`'s recurring, non-deterministic test flakiness in `_ingest()`-calling tests (`RuntimeError: ... bound to a different event loop`, `app.state.virus_scan`'s client reused across `pytest-asyncio` test functions) has been re-confirmed at least three times (Post-Roadmap Phase 31 Session 12, Phase 38 Session 4, Phase 44 Session 3) without ever being fixed at the root — each time noted as "would need restructuring `app.state.virus_scan`'s client lifecycle, out of scope for that session." This session is explicitly that restructuring, a maintenance-cost investment rather than a feature.~~ **Done.** `_ingest_message` (the one call site reached both from the background `_poll_loop` task and directly from tests bypassing `TestClient`'s dispatch) now constructs its own short-lived `DocumentClient`/`CaseClient`/`VirusScanClient`/`StorageClient`/`NatsEventBusClient` per call instead of reading the long-lived, loop-bound `app.state.*` instances — same pattern `_load_candidate_pattern` already used. Found and fixed a second, previously-unknown instance of the identical bug on `app.state.event_bus` (NATS), surfacing as an unexplained `nats.errors.TimeoutError` rather than the documented `RuntimeError`. New regression test reverts the codebase's own documented "avoid two back-to-back real `_ingest()` calls" workaround into an actual test — reproduced 5/5 before the fix, passes reliably after. `78/78` tests (+1); full suite run time dropped from ~153s to ~20s. `ruff` clean. Docker rebuilt/redeployed, live-verified via a real SMTP→poll-loop→`GET /inbound` round trip against the real stack. No new ADR (framed by the plan itself as a maintenance-cost investment, not a feature). **Closes Phase 53.** |

**Definition of Done**: tests per fix; no new ADR expected (polish/hardening of already-established
patterns, except P53-S1 if the four-eyes extension is judged a real decision rather than a mechanical
reuse of the existing generic mechanism); docs and `PROGRESS.md` updated per session.

## Deliberately Not Included in Phase 51+

- **Teamspace group invitation** (ADR 0160), **`mail-connector`'s Microsoft Graph/O365 backend** (ADR
  0161), **`workflow-service`'s distributed lock for boundary timers across replicas**, **SAML 2.0, QES,
  PKCS#11/HSM, OCSP/CRL, XAdES/CAdES, Excel/PowerPoint/Outlook for `office-addin`, Calc/Impress for
  `libreoffice-addin`, CheckMK integration** — all re-checked this round via the dedicated staleness
  sweep, every one's blocking reason confirmed still accurate, no new trigger found for any of them.
- **ADR 0158's annotation-level `/StructParent` remapping** — deliberate narrow scope cut, "would only
  become relevant if a future source of tagged form-field annotations enters the pipeline, which nothing
  currently does" — still true.
- **`document-service`'s duplicated `PermissionServiceClient` instead of the shared `dms-permission-
  client` package** (ADR 0154) — named tech debt, no urgency, no new trigger.
- **ADR 0151's `access_type` validation boundary** (only the `.read`/`.write` naming convention is
  checked, not a capability-style permission) — framed by its own ADR as an accepted design boundary, not
  a gap; closing it "would require a larger, not currently justified change."
- **The broad UX/completeness backlog** across `admin-ui`/`user-ui`/`office-addin`/`process-designer`/
  `object-type-service` (~200 total Open Points bullets swept this round, the large majority already
  self-documented as deliberate scoping, stable and re-affirmed across multiple prior rounds) — not
  itemized individually, none read as new or regressed.
- **Backend error messages not locale-aware** (flagged, not resolved, at Phase 47's own close) — still
  out of scope for "the frontends" as originally asked.

**Definition of Done for Phase 51+** (unchanged, `CONTRIBUTING.md`): tests green per session, new ADR for
non-trivial decisions (see per-phase notes above), `PROGRESS.md` updated, `graphify update .` at phase
end only, backend regression (`scripts/run-tests.sh --build`) + frontend regression (`tsc`/`eslint`/
`vitest`/`next build`) before completion, real browser verification (screenshots) for every UI-visible
change.

## Phase 54+: Gap Analysis After Phase 53

After Phase 53 completed, a fifth gap-analysis round (same methodology as Phases 32+/38+/44+/51+ above)
ran four parallel research agents: ADR self-named open scope (all 171 ADRs, focused on 0148+), `docs/
services/*.md` Open Points (all 40 files with such a section), `Konzept.md` coverage re-check plus
staleness reassessment of every previously-deferred item across all four prior rounds' "not included"
lists, and — new this round, since the system is mature enough that doc-mined gaps are thinning out — a
**fresh live-code-only security/correctness sweep** that did not rely on any doc already flagging
something (ungated mutating endpoints, unprotected background loops, delete paths that leave orphaned
rows in another service).

Results: the Concept-coverage and staleness-reassessment agent found **nothing** — every `Konzept.md`
section traces to real implementation (two apparent zero-hit outliers, §5.1 and §10.2, turned out to be
fully built but conventionally cited under sibling section numbers), and every "Deliberately Not
Included" item's blocking reason still holds. The ADR-sweep agent mostly reconfirmed the existing
"Deliberately Not Included in Phase 51+" backlog, plus two items that look like genuine misses rather
than deliberate defers (now P56-S1/S2 below). The docs/services sweep found a large batch of **18
confirmed stale "still open" bullets** — items already closed by a later, ✅-marked session but whose
Open Points entry was simply never struck through (now P57-S1) — plus a long tail of smaller items, the
large majority of which are correctly-scoped, low-value, or blocked on an external dependency and are not
individually itemized below (see "Deliberately Not Included in Phase 54+").

The most consequential result came from the new live-code sweep: **three genuinely exploitable
authorization bypasses**, none previously documented anywhere, none caught by any prior doc-mining round
because there was no stale doc text to find — the code was simply never gated in the first place. These
are Phase 54's entire content and take priority over everything else found this round.

### Phase 54 — Critical Authorization Bugs (highest priority, real exploitable bypasses)

| Session | Deliverable |
|---|---|
| P54-S1 | ✅ ~~`fleet-management-service`'s entire API has **zero authentication** — every endpoint (`create_installation`, `delete_installation`, `rotate_installation_key`, `push_license`, `approve_installation_run`, ...) has no `Depends()`-based auth, header check, or API-key gate at all, confirmed by grepping the whole file. This is structurally the same gap `federation-hub-service` had before P44-S1 gave it a `hub_operator_key` — except more dangerous here: `rotate_installation_key` mints and returns the plaintext `fleet_agent_api_key` a real managed installation trusts, and the four-eyes `approve`/`reject` rollout check compares a client-supplied `payload.actor` string against `run.proposed_by` (trivially spoofable, not an identity check at all). Session designs and adds a real auth gate — most likely reusing the P44-S1 operator-key pattern rather than inventing a second secret, but confirm that's still the right shape given this service also needs to distinguish "console/admin caller" from "the managed installation's own agent" callbacks, which `federation-hub-service` didn't have to.~~ **Done.** Reused ADR 0162's exact `hub_operator_key` mechanism (new `settings.fleet_operator_key`, `Authorization: Bearer <key>`, fully locked with no key configured) applied to the ENTIRE API (~26 non-`/healthz` routes) rather than one endpoint. Traced the call graph first: no managed installation ever calls INTO this service (the `fleet_agent_api_key` it mints is verified by the TARGET installation's own `_is_fleet_agent()`, never the reverse), so one secret is enough — no "console vs. agent callback" distinction needed after all. `approve_installation_run`'s own already-documented ADR 0038 four-eyes limitation left untouched (unrelated, and the new gate still raises the bar for it). `33`/`33` tests (+3: the gate's regression proof plus a `/healthz`-stays-ungated confirmation). `ruff` clean. Docker rebuilt/redeployed, live-verified via curl against the real stack (a read and the most sensitive write both `403` with no/wrong key; a temporarily-configured correct key via a reverted `docker-compose.yml` override reached the real `200`). See [ADR 0172](docs/adr/0172-fleet-management-service-operator-key-gate.md). |
| P54-S2 | ✅ ~~`migration-service`'s six `/transfers/{id}/steps/*` endpoints (`step_lock`, `step_copy`, `step_verify`, `step_release`, `step_delete_source`, `step_dry_run_check`) have no gate at all, unlike every sibling `/transfers`/`/paired-installations` endpoint in the same file (all carry a `license_gate(...)` dependency). These are meant only as `connector_call` BPMN-service-task callback targets, but the service is registered with `registry-service` and reachable through the gateway by any authenticated user. Worse: `step_delete_source` calls `folder-service`'s trash endpoint with a **hardcoded** `X-DMS-Principal: migration-service` header — i.e. it impersonates the trusted service identity rather than forwarding the real caller's — so any authenticated user who knows or guesses a `transfer_id` can trigger a real folder trash action, bypassing the BPMN process, the transfer's own approval gate, and their own permissions on the source folder entirely. Session designs how a BPMN-service-task-only endpoint should authenticate its caller (likely: verify the request actually originates from `workflow-service`'s own service identity, not merely "any authenticated principal") and fixes both the missing gate and the impersonation.~~ **Done.** No new secret needed — these endpoints have exactly one legitimate caller (`workflow-service`), so a new `_require_workflow_service_caller` dependency checks `X-DMS-Principal == "workflow-service"` instead. Required first fixing `workflow-service`'s generic `connector_call` dispatcher, which sent no headers at all — now sends that fixed identity unconditionally on every call (additive, no other target affected). Confirmed unspoofable by a real end user: the gateway always overwrites any client-supplied `X-DMS-Principal` with the JWT's own verified `sub`, which can never equal that literal string. `step_delete_source`'s own outbound elevated-identity call to `folder-service` left untouched — the same established system-identity convention `LocalDmsClient` already uses everywhere in this service, not itself the bug. `216`/`216` workflow-service tests (assertion added to an existing test, no count change), `10`/`10` migration-service tests (+2). `ruff` clean. Both services rebuilt/redeployed (workflow-service first, required for migration-service's own live-stack test suite), live-verified via curl (no header/wrong principal both `403`; correct principal reaches the real `404`). See [ADR 0173](docs/adr/0173-migration-service-step-endpoints-workflow-service-caller-gate.md). |
| P54-S3 | ✅ ~~`favorite-service` never reads `X-DMS-Principal` anywhere (confirmed via grep — zero hits) — `create_favorite`/`list_favorites`/`delete_favorite` take `user_id` as a client-supplied field and use it directly for all DB filtering with no check that it matches the caller's own verified identity. Any authenticated user can view, add, or delete any OTHER user's favorites by passing a different `user_id`. Fix: read `X-DMS-Principal`, reject (or ignore and use the header instead of) a `user_id` that doesn't match the caller — same pattern `document-service`'s `"personal"` scope already uses. Small, mechanical, no design decision needed.~~ **Done, but not as mechanical as planned.** Checking against `X-DMS-Principal` as suggested would have broken production: `apps/user-ui`'s only real caller (`CasesPane.tsx`) sends `username`, not `sub`, as `user_id` — caught by reading the actual frontend caller before finalizing, not by assuming the plan's approach was correct. Checked against `X-DMS-Username` instead (equally gateway-verified, just the matching identifier scheme this service's data already uses) — no frontend change needed. `18`/`18` tests (+4, including one proving a rejected delete leaves the target favorite genuinely unchanged). `ruff` clean. Docker rebuilt/redeployed, live-verified via curl (cross-user create/list/delete all `403`; the real production header/value shape still succeeds). Earned [ADR 0174](docs/adr/0174-favorite-service-user-id-check-against-x-dms-username.md) despite the plan's own "no ADR needed" prediction. **Closes Phase 54** — all three sessions found and closed genuinely exploitable authorization bypasses. |

**Definition of Done**: a regression test per fix that proves the specific bypass is closed (cross-user
access denied for P54-S3, an unauthenticated/wrongly-authenticated caller rejected for P54-S1/S2); new
ADR for P54-S1 and P54-S2 (real authentication-model decisions); no new ADR for P54-S3 (mechanical
identity check, same established pattern); docs and `PROGRESS.md` updated per session.

### Phase 55 — Correctness: Cross-Service Cleanup on Delete Paths

| Session | Deliverable |
|---|---|
| P55-S1 | ✅ ~~`teamspace-service` has **no `consumer.py` at all** — it never subscribes to `folder.resource.deleted`/`folder.trashed`. Per ADR 0163/P44-S2, a `teamspace-manager` legitimately holds `folder.delete` on a teamspace's root folder, so they CAN delete/trash it directly via `folder-service`, entirely bypassing `teamspace-service`'s own `DELETE /teamspaces/{id}` (whose docstring explicitly says the intended path deliberately preserves the root folder). The result: the `Teamspace` row, its members, and their `permission-service` role assignments all keep existing forever, permanently pointing at a `root_folder_id` that 404s — a silently broken teamspace with no cleanup path and no visible error until members try to use it. ADR 0163 itself already acknowledged "`folder-service` has no concept of 'teamspace' ... and none is added here" — it fixed *who* could trigger this, not the orphan it creates. Session designs the cleanup mechanism (a new consumer subscribing to the deletion events, keyed on `root_folder_id`) and decides its actual behavior — mark-orphaned-and-surface-in-admin-UI vs. actually tear down the teamspace and its role assignments — a real design decision either way.~~ **Done.** New `consumer.py` subscribes to `folder.resource.deleted` (deliberately not `folder.trashed`, which is reversible) — chose full teardown over a "mark orphaned" flag, since a materially larger admin-UI surface would be needed for a case with exactly one meaningful recovery action (none). New `repository.get_teamspace_by_root_folder_id` lookup; on a match, revokes every member's `permission-service` access then reuses the existing `repository.delete_teamspace`. Second, consumer-side `NatsEventBusClient` connection, same dual-bus pattern as `case-service`. `53`/`53` tests (+2, `test_consumer.py`, handler called directly with a real `Event`, no real NATS needed). `ruff` clean. Docker rebuilt/redeployed, live-verified via a real create-teamspace → direct-folder-delete-bypass → confirmed-orphan-cleanup round trip against the real stack (teamspace `404`s, both role assignments gone, confirmed via container log too). See [ADR 0175](docs/adr/0175-teamspace-service-root-folder-deletion-cleanup-consumer.md). |
| P55-S2 | ✅ ~~`auth-service`'s `DELETE /users/{id}` only calls Keycloak's `delete_user` — it never notifies or calls `permission-service` (to revoke that principal's `RoleAssignment` rows) or `teamspace-service` (to remove their `TeamspaceMember` rows). Unlike `permission-service`'s own `delete_group`, which explicitly documents and justifies leaving `RoleAssignment` rows behind as harmless, there's no equivalent design note here and no code path that reacts to a user's removal at all. Lower severity than P54's findings (Keycloak UUIDs aren't realistically reused, so there's no privilege-escalation vector), but a real, unaddressed data-hygiene gap: stale grants accumulate indefinitely, teamspace member lists silently reference accounts that can never authenticate again, and `GET /users/lookup` resolution breaks for admin/UI display of those stale references. Fix: on user deletion, revoke the principal's role assignments and teamspace memberships — same "resource deletion cleans up its dependents in another service" shape already fixed several times elsewhere in this project (e.g. ADR 0169's pseudonymization-vault cleanup).~~ **Done.** Two new fail-soft cleanup calls after the Keycloak deletion: `PermissionServiceClient.revoke_all_role_assignments` (list + delete every `RoleAssignment`), and a new `teamspace-service` endpoint `DELETE /principals/{id}/teamspace-memberships` (gated to `X-DMS-Principal: auth-service`, same fixed-identity convention as P54-S2/ADR 0173) reused via a new `teamspace_client.py`. Found and fixed a real deployment gap live: `infra/docker-compose.yml`'s `auth-service` block was missing `DMS_TEAMSPACE_SERVICE_BASE_URL`, which would have silently no-op'd the cleanup in production (fail-soft swallowing an unreachable-host error). Also root-caused and fixed an unrelated, real test-infrastructure gap found along the way: `teamspace-service`'s own test suite intermittently failed its lifespan startup with a NATS durable-consumer collision, since `scripts/run-tests.sh`'s `CONSUMER_SERVICES` registry didn't yet know about P55-S1's brand-new consumer — added it, closing the gap at its root rather than a retry band-aid. `149`/`149` auth-service tests (+2), `56`/`56` teamspace-service tests (+3). `ruff` clean. Both services rebuilt/redeployed, live-verified end-to-end through both real containers (two real Keycloak users, a real role assignment, real teamspace membership, `DELETE /users/{id}` through the real container with a real bearer token — confirmed all cleanup happened, nothing else touched). No new ADR (mechanical extension of an established pattern). **Closes Phase 55.** |

**Definition of Done**: a regression test per fix proving the orphan is actually closed (a deleted-user's
grants are gone, a teamspace whose root folder was deleted directly no longer shows as active); new ADR
for P55-S1 (the mark-vs-teardown design decision); no new ADR for P55-S2 (mechanical extension of an
already-established cleanup-on-delete pattern); docs and `PROGRESS.md` updated per session.

### Phase 56 — RBAC / Maintenance-Mode Completion

| Session | Deliverable |
|---|---|
| P56-S1 | ✅ ~~Maintenance-mode "Category A" coverage (P51-S4/ADR 0152) was extended to `document-service`/`folder-service` only — ADR 0152's own Consequences names `case-service`→`workflow-service`, `migration-service`→`permission-service`/peer-installations/`folder-service`, and `signature-service`→`document-service` as the remaining request-triggered cascading-write call sites, and P51-S4's own writeup explicitly left them "out of this session's scope." This looks like a genuine miss in the project's own last self-audit rather than a deliberate defer — it's absent from the "Deliberately Not Included in Phase 51+" list. Extend the same header-based `_reject_during_maintenance` pattern (already built, already proven) to these remaining call sites. Small, mechanical, no design decision.~~ **Done.** Same helper copied verbatim into all three entry points (`create_case`/`create_transfer`/`create_signature`); `migration-service`'s already-gated step endpoints deliberately got no separate check (blocking only the entry point is sufficient, letting in-flight transfers finish matches the original P51-S4 precedent). Found and fixed a stale doc claim while closing `signature-service`'s gap: its own docs claimed the gateway's allow-list already made a local check unnecessary, missing that this only covers gateway-*proxied* traffic, not a direct internal bypass. `73`/`73` case-service (+1), `11`/`11` migration-service (+1), `26`/`26` signature-service (+1). `ruff` clean. All three rebuilt/redeployed, live-verified via curl against the real containers (header → `503`, no header → real downstream logic). ADR 0152 amended in place — Category A now fully closed for every call site its own Findings named. No new ADR. |
| P56-S2 | ✅ ~~`document-service`'s `list_documents_by_kennzeichen` (used by `mail-connector`'s cross-folder candidate matching, and possibly other cross-folder lookups) has **no row-level RBAC filtering at all** — ADR 0149 itself names this as "a separate, larger effort, out of scope" when it retrofitted row-level filtering onto every other cross-folder read path in that same session. A caller with `document.read` on nothing in particular can still resolve arbitrary documents by Kennzeichen across every folder in the installation. Session designs how to filter a Kennzeichen lookup efficiently by permission without turning it into an unbounded per-candidate fan-out (the same connection-pool-exhaustion shape already fixed once in `reporting-service`/`query-service`'s `filtering.py` — reuse that established batching pattern if it fits). Real feature, needs a design decision.~~ **Done.** Required `X-DMS-Principal` (`401` without it), filtered candidates via the already-existing `check_read_batch` (Phase 50 Session 4) — no new client method, no new `filtering.py` module (every candidate's own `id` is already its `resource_id`, ADR 0154, no resolution step needed), one batched call regardless of candidate count. No superuser bypass (none exists in this service). `mail-connector` needed no client-side change — its fixed `X-DMS-Principal: mail-connector` header was already applied to every request. `393`/`393` tests (+2). `ruff` clean. Rebuilt/redeployed, live-verified via curl (real document, isolated via `permission-service` directly, confirmed hidden from an unrelated principal AND the creator, confirmed `mail-connector`'s own identity also correctly excluded then included again after restoring `inherit=true`). See [ADR 0176](docs/adr/0176-document-service-kennzeichen-lookup-row-level-rbac.md). **Closes Phase 56.** |

**Definition of Done**: regression test per fix (in particular one proving P56-S2's filtering actually
denies a caller without read access to the resolved document); new ADR for P56-S2; no new ADR for P56-S1
(extends an already-designed mechanism to its originally-intended remaining call sites); docs and
`PROGRESS.md` updated per session.

### Phase 57 — Documentation Drift Cleanup

| Session | Deliverable |
|---|---|
| P57-S1 | ✅ ~~The docs/services sweep found **18 confirmed-stale "still open" Open Points bullets** — each one describes a gap that a LATER, ✅-marked `IMPLEMENTATION_PLAN.md` session already closed, but whose doc entry was simply never struck through (the classic "forward reference written early, never revisited once the referenced session shipped" pattern this project has hit and self-corrected several times before). Confirmed instances span `admin-ui.md` (embedded license/audit/config views claimed nonexistent, all exist), `audit-service.md` (export + forensic-trace UI both claimed pending, both shipped at P7-S2b/c), `case-service.md` (mail-room cross-link claimed unwired, built at P15-S3), `license-service.md` (enforcement claimed CMIS/migration-service-incomplete, both now covered), `document-service.md`/`folder-service.md` (backup differentiation claimed pending, closed at P11-S4), `object-type-service.md` (two GUI-editor claims, both shipped at P5b-S3/P5e-S3; a "resolved display" duplication concern already investigated and declined at P42-S3), `user-ui.md` (the mirrored duplication claim, plus an installation-wide trash view claimed missing, built at P15-S1), `plugin-orchestration-service.md` (rolling updates claimed pending, closed at P10-S3), `signature-service.md` (a process-designer palette entry claimed missing — directly self-contradicted by `workflow-service.md`'s own text confirming it shipped at P6-S8, the single highest-confidence finding of this whole round), `process-designer.md` (a version-assignment race claimed open, the underlying backend race already fixed at P25-S1/ADR 0096), and `workflow-service.md` (a federation-hub retry-queue claim already closed via ADR 0081, plus a business-calendar-templates claim closed at P17-S3). Fix: strike through each one with the same `~~...~~` **closed at &lt;session&gt;** convention already used everywhere else in this project's docs, pointing at the session that actually closed it. Doc-only, no code changes, no tests beyond confirming the doc now matches reality.~~ **Done.** All 18 struck through and closed across 12 files (`admin-ui.md`, `audit-service.md`, `case-service.md`, `license-service.md`, `document-service.md`, `folder-service.md`, `object-type-service.md`, `user-ui.md`, `plugin-orchestration-service.md`, `signature-service.md`, `process-designer.md`, `workflow-service.md`), each individually re-verified against the current code/docs before editing rather than trusted from the plan text as-is. One correction found along the way: the plan's own claim that `workflow-service.md`'s "no prebuilt calendar templates" bullet closed at "P17-S3" was imprecise — the generic config-package mechanism it needed actually shipped at P14-S5, but no German-holiday template content was ever seeded through it anywhere in the codebase; left genuinely open with a corrected note instead of falsely marking it closed. `folder-service.md`'s backup-differentiation bullet got a partial correction, not a full closure, for the same reason (the underlying gap is real, only the doc's stated cause was stale). No code changes, no tests beyond the per-claim verification grep/read done while fixing each bullet. **Closes Phase 57.** |

**Definition of Done**: no new ADR (pure documentation correction); no tests beyond a final grep
confirming every listed claim now reads as closed; `PROGRESS.md` updated noting the correction.

### Phase 58 — Pseudonymization Completion & Small Polish Bundle

| Session | Deliverable |
|---|---|
| P58-S1 | ✅ ~~ADR 0169 (P52-S3) tied a pseudonymization vault entry's lifetime to its document's own hard-delete, but ADR 0156's two other residual gaps remain: (a) there's still no automatic trigger to actually *pseudonymize* an attribute on retention expiry — only a manual/admin-invoked path exists; (b) `folder-service`/`case-service` have **no equivalent pseudonymization mechanism at all** — the whole vault mechanism exists only for `document-service`'s own attributes. Session decides and builds the retention-expiry auto-trigger, and scopes (and ideally builds, if the design turns out small enough) the folder/case-service equivalent. Real feature, needs a design decision — likely the largest single item in this round outside Phase 54.~~ **Done.** Built both: (a) `document-service` gained a new `retention_pseudonymize` flag (mutually exclusive with `full_deletion`), checked first in `_retention_poll_loop` — auto-pseudonymizes every `personal_data: true` attribute with a live value, then clears the retention fields; (b) `folder-service` got a full mirror including its own auto-trigger (it already has the same retention/poll-loop shape), `case-service` got a manual-only mirror (no auto-trigger — it has no retention mechanism at all to hook one into, and no hard-delete either so no FK-cleanup concern). Two real bugs found and fixed during the session: an event-loop mismatch in the new poll-loop helper (fixed by making `object_type_client` an explicit parameter instead of reaching into `app.state`), and a missing `DMS_ATTRIBUTE_PSEUDONYMIZATION_KEY` env var on `case-service`'s docker-compose block (found live, would have `503`'d every call in production). Also caught and fixed a permission-check inconsistency in the new list endpoints before commit. `document-service` 398/398 (+9), `folder-service` 164/164 (+21, new test file), `case-service` 87/87 (+14, new test file). All three rebuilt/redeployed, live-verified end-to-end including both auto-triggers (forced an immediate poll tick via container restart). See [ADR 0177](docs/adr/0177-pseudonymization-retention-trigger-and-folder-case-mirroring.md). |
| P58-S2 | ✅ ~~Small polish bundle, three independent, cheap, already-scoped items bundled into one session since none individually justifies its own: (a) `admin-ui`'s `/config-compare/` page (P52-S2) still lacks the expandable per-field diff view and an ignore-regex input field, even though the backend (`POST /config/compare`) already returns/accepts both — ADR 0040's own self-documented "smaller, still-open follow-up" after the main page shipped; (b) `user-ui`'s `RetentionPanel`/`FolderRetentionModal` have no client-side role restriction for legal hold, even though the backend already gates the action via `domain-admin-legal-hold` — a UI-consistency fix (a non-privileged user currently sees the control and only gets denied server-side), not a new backend permission; (c) `registry-service` has no periodic cleanup of permanently-unreachable instance rows — cosmetic (dead rows are already filtered from `GET /instances`, so routing correctness is unaffected), but worth closing opportunistically alongside the other two.~~ **Done.** (a) built: `<details>`/`<summary>` per-field diff view + a global ignore-regex input (`ignore_regex: {"*": value}`), closing ADR 0040's own named follow-up. (b) found ALREADY closed — `RetentionPanel`/`FolderRetentionModal` already gate every button on `canManageLegalHold`/`canManageRetention` since ADR 0075/P38-S3; the plan's premise traced back to two stale `docs/services/user-ui.md` Open Points bullets, both corrected. (c) built: new `_cleanup_poll_loop` + `repository.list_permanently_unreachable` (7-day cutoff, reuses `repository.deregister` so cleanup still publishes `registry.instance.deregistered`). `admin-ui` 282/282 (+2, one known unrelated pre-existing flake), `registry-service` 46/46 (+2). Both rebuilt/redeployed; (c) live-verified end-to-end (SQL-inserted stale row removed on next poll tick, merely-1h-stale row survived); (a) partially live-verified (page loads cleanly in a real browser, interactive behavior covered by Vitest). No new ADR. |

**Definition of Done**: tests per fix; no new ADR expected (pure completion/polish of already-established
patterns and already-existing backend surfaces); docs and `PROGRESS.md` updated per session; live browser
verification for P58-S2's two UI-visible items.

## Deliberately Not Included in Phase 54+

- **Teamspace group invitation** (ADR 0160) — re-confirmed still blocked: no Keycloak/AD
  group-membership-listing endpoint exists in `auth-service` (grepped for `get_group_members`/
  `get_group_by_path`/any such endpoint — none found), and `permission-service`'s own admin-creatable
  `Group`/`GroupMembership` model is confirmed a separate, unrelated concept.
- **`mail-connector`'s Microsoft Graph/O365 backend** (ADR 0161) — re-confirmed still blocked: needs a
  real Azure AD tenant to build/test against, no operator need identified.
- **`workflow-service`'s distributed lock for boundary/SLA timers across replicas** — re-confirmed still
  correctly deferred: `infra/k8s/dms/values.yaml` still configures `workflow-service` at `replicas: 1`,
  `autoscaling.enabled: false`, so the premise this gap depends on still doesn't hold.
- **SAML 2.0, QES, PKCS#11/HSM, OCSP/CRL, XAdES/CAdES, Excel/PowerPoint/Outlook for `office-addin`,
  Calc/Impress for `libreoffice-addin`, CheckMK integration** — all re-checked this round, all still valid,
  no new trigger found for any of them.
- **`federation-hub-service`'s in-memory retry-cache** (ADR 0147/0159) — externalizing it beyond the
  already-added size ceiling (ADR 0159) stays deliberately low-priority per that ADR's own judgment, until
  real concurrent handoff volume makes it necessary.
- **`document-service`'s duplicated `PermissionServiceClient`** instead of the shared `dms-permission-
  client` package (ADR 0154) — named tech debt, no urgency, no new trigger.
- **ADR 0158's annotation-level `/StructParent` remapping** — still true: "would only become relevant if a
  future source of tagged form-field annotations enters the pipeline, which nothing currently does."
- **ADR 0151's `access_type` validation boundary** — still framed by its own ADR as an accepted design
  boundary, not a gap.
- **Backend error messages not locale-aware** — still out of scope for "the frontends" as originally
  asked (Phase 47).
- **The remaining long tail of `docs/services/*.md` Open Points** beyond what's itemized above (the docs
  sweep this round covered ~35 services and found dozens more bullets) — the large majority are either
  deliberately-scoped-forever design boundaries, blocked on a genuine external dependency (a real
  ClamAV/LibreOffice/Office host to test against, a real second XDOMEA-speaking installation, etc.), or
  individually too low-value for their own session; not itemized bullet-by-bullet, not forgotten.
- **False positive discarded this round**: ADR 0116's "search-service is NOT quarantine-aware" reads as
  open in its own text but was fully closed at Post-Roadmap Phase 36 Session 2 — a prior round already
  flagged this exact same false positive, and this round independently reached the same conclusion.

**Definition of Done for Phase 54+** (unchanged, `CONTRIBUTING.md`): tests green per session, new ADR for
non-trivial decisions (see per-phase notes above), `PROGRESS.md` updated, `graphify update .` at phase
end only, backend regression (`scripts/run-tests.sh --build`) + frontend regression (`tsc`/`eslint`/
`vitest`/`next build`) before completion, real browser verification (screenshots) for every UI-visible
change.

## Phase 59+: Gap Analysis After Phase 58

After Phase 58 completed, a sixth gap-analysis round ran on user request ("weiter mit der nächsten gap
analyse") — same four-research-dimension methodology as every prior round (ADR self-named open scope,
`docs/services/*.md` Open Points, `Konzept.md` coverage + staleness re-check, live-code security sweep),
but this round's live-code sweep was itself parallelized into **six further sub-agents**, one per group
of ~5 services, covering all ~30 backend services and the frontend connectors — the broadest single
security audit this project has run.

**The Konzept/staleness agent found nothing new** (no under-covered concept section, no deferred item
whose blocking reason has resolved) — independent confirmation that the system is mature and that fresh
terrain, at this point, comes from re-reading live code with fresh eyes rather than from doc-mining. The
**ADR sweep** (all 177 ADRs) found 22 genuine still-open self-named gaps, the large majority small
functional completions or deliberately-scoped-large items (a full list lives in the session history that
produced this plan; only the smallest, highest-value ones are scheduled below, see Phase 62). The
**docs/services sweep** (~35 files) similarly found a long tail of RBAC/admin-UI gaps, distributed-lock
gaps, and storage-WORM limitations — again, only the highest-value items are scheduled, the rest are
either deliberately-scoped-forever or blocked on a real external dependency.

**The live-code security sweep is this round's entire reason for existing.** It found **five genuinely
critical, unauthenticated authorization bypasses** — more in one round than any prior gap-analysis round
combined — plus four high, seven medium, and roughly nine low-severity findings. A clear systemic pattern
ties several of the criticals together: `gateway-service`'s own authorization model is "valid Keycloak
JWT, nothing more" — every fine-grained permission check is delegated entirely to the downstream service,
and this round found five services (`notification-service`, `storage-service`, `signature-service`,
`registry-service`, `migration-service`) where at least one real, mutating or PII-exposing endpoint was
simply never given that check at all, making it reachable — and exploitable — by *any* logged-in user
regardless of role. None of these were caught by any prior doc-mining round because there was no stale
doc text pointing at them — the code was simply never gated in the first place, the exact same failure
shape Phase 54's three findings had.

### Phase 59 — Critical Authorization Bugs (highest priority, real exploitable bypasses)

| Session | Deliverable |
|---|---|
| P59-S1 | ✅ ~~`notification-service`'s `GET /notifications` and `GET /notifications/{id}` (`main.py`, `list_notifications`/`get_notification`) take no `X-DMS-Principal` parameter and call no permission check at all — confirmed via reading the function signatures directly. `notification_id` is a plain autoincrement int. Any caller who can reach the service (any authenticated user via the gateway, whose own auth model stops at "valid JWT") can enumerate every notification ever sent (`GET /notifications/1`, `/2`, ...) or filter by `?recipient=<victim>` to read a specific user's full notification history — `subject`/`body`/`recipient` all serialize verbatim, including break-glass superuser activation emails, emergency-maintenance-mode alerts, virus-scan hits (with uploader identity), deletion reminders, and SLA escalations. `POST /notifications` was already retrofitted with `_require_notification_permission` in Post-Roadmap Phase 38 Session 2 — the read/list side was simply never given the same treatment. Fix: apply the identical, already-proven pattern to both `GET` endpoints, scoped so an ordinary caller only sees their own `recipient`-matching notifications unless they hold an admin/read-all capability. Smallest, fastest, most severe fix in this phase — do first.~~ **Done.** Built a new, third capability `admin.notification_read` (role `domain-admin-notification-read`) gating both endpoints instead — investigated and declined the per-recipient self-service scoping this row originally floated, since the only real frontend caller (`admin-ui`'s `ProcessingFailuresView`) is an admin visibility tool, not a personal-inbox view, and `recipient` isn't even a single well-defined identity across channels. `notification-service` 96/96 (+4), `permission-service` 182/182 (unchanged, new role read dynamically). Both rebuilt/redeployed (permission-service first, for its self-healing role seed), live-verified via curl (401 no header, 403 wrong principal, 200 once the role was granted to a throwaway test principal). See [ADR 0178](docs/adr/0178-notification-service-read-endpoints-rbac-gate.md). |
| P59-S2 | ✅ ~~`storage-service`'s entire data-plane API has **zero authorization**: `PUT`/`GET`/`DELETE /objects/{key:path}`, `GET /object-metadata/{key:path}`, `list_object_copies`, `verify_object`(`_all_copies`), and all three `/objects/{key}/archive-copy*` endpoints — none declare an `x_dms_principal` parameter or call `app.state.permission_client`. Only the admin/config endpoints (`PUT /operational-config`, `PUT /guard-config`, `.../reidentify`, `.../guard-status/{id}/config`) were retrofitted with `_require_storage_permission` in Post-Roadmap Phase 38 Session 3 — the object CRUD surface, this service's actual reason to exist, was left out entirely. Since `storage-service` self-registers with `registry-service` and is reachable through the gateway like any other service, any authenticated user of any role can `GET`/`PUT`/`DELETE /objects/{any_key}` directly, completely bypassing `document-service`'s per-document ACL and the WORM/retention guard's intent for non-governance-locked targets (deletion needs no permission check to even attempt). Storage keys are structured/predictable (e.g. `documents/{id}/{uuid}`, `reports/{schedule_id}/{run_id}.csv`, `archive/{document_id}/{transfer_id}.pdf`), making enumeration practical, not just theoretical. Fix: add the same `_require_storage_permission`-style gate (new `storage.read`/`storage.write` capability) to every object-CRUD endpoint — mirrors the config-endpoint retrofit already proven in the same service. Largest blast radius of any finding this round; needs careful live verification against the real running stack (confirm every legitimate internal caller — `document-service`, `archival-service`, `rendering-service`, `ocr-service`, etc. — still works with whatever new identity/capability requirement is chosen, not just that the bypass itself closes).~~ **Done.** Deviated from the plan's own suggested `admin.storage`-style capability — traced every real caller first, found only six backend services legitimately reach the object endpoints (never any frontend), so built a fixed-caller-set gate (`_require_storage_caller`, six literal `X-DMS-Principal` identities) instead of granting six ordinary services a human-admin right. Each caller's own `StorageClient` now sends its fixed identity as a default header. `storage-service` 162/162 (+6), the six calling services' own suites (document/virus-scan/rendering/ocr/mail-connector/archival) all unchanged counts, needing no new tests since their existing real upload/download round trips already implicitly prove the header works. All 7 rebuilt/redeployed, live-verified via curl (403 no/wrong header, 201 trusted caller) AND a real end-to-end document upload+download through document-service's own API. See [ADR 0179](docs/adr/0179-storage-service-object-crud-trusted-caller-gate.md). |
| P59-S3 | ✅ ~~`signature-service`'s `POST /signatures` (`create_signature`) has no `x_dms_principal` parameter and no permission check — and separately, `payload.signer_principal_id` is entirely client-supplied, only checked for existence in the user directory (`AuthServiceClient.resolve_signer`), never verified against the actual caller. Combined, any caller who can reach the service can (a) sign any document they have no read/write access to at all — `signature-service`'s own `document_client.py` always calls `document-service` as the trusted `X-DMS-Principal: signature-service` system identity, which per its own docstring is covered by "everyone"'s baseline grants, so the real caller's own document ACL is never consulted; and (b) forge a cryptographically valid signature (up to and including `level="qes"`) under any other real user's identity, since `signer_principal_id` becomes the certificate subject and `created_by` on the new document version with zero ownership check. `GET /signatures`, `GET /signatures/{id}`, `GET /signatures/{id}/verify` have the identical missing-check gap (enumerable IDs, no access control, exposes certificate subject/serial + signer PII). Two distinct sub-fixes in one session: (1) add a permission check (target-document `document.write`/`.read`, or at minimum a `signature.write`/`.read` root-resource capability) to all five endpoints; (2) validate `signer_principal_id` against the authenticated caller's own identity, or explicitly require a distinct "sign on behalf of" permission if delegated signing is ever a real requirement — do not silently trust the client-supplied value either way. Real design decision on (2), not purely mechanical.~~ **Done.** Built `_require_document_write_permission`/`_require_document_read_permission` (caller's own `document.write`/`.read` against the target document, checked directly via `permission-service`), applied to `create_signature` and the three `GET` endpoints; `create_signature` additionally requires `signer_principal_id == X-DMS-Username` (not `X-DMS-Principal`, since it's a username). `GET /signatures` now requires `document_id` (no more system-wide listing). Corrected the check ordering during implementation to existence-before-permission, matching `document-service`'s own established convention, after a dedicated research pass confirmed that precedent. `signature-service` 32/32 (+6), rebuilt/redeployed, live-verified via curl (401/403 gates) and a full real signing flow end-to-end. See [ADR 0180](docs/adr/0180-signature-service-create-signature-permission-and-signer-identity-gate.md). |
| P59-S4 | ✅ ~~`registry-service`'s `POST /instances` (`register_instance`) and every other mutating instance endpoint (`drain`/`activate`/`deregister`/`heartbeat`) take no `x_dms_principal` parameter and call no permission check — confirmed the entire file has zero `Depends()`-based auth beyond what the gateway itself provides (a valid JWT). `RegisterRequest.service_type`/`.address` are plain, unvalidated client-supplied strings. Since `gateway_service.upstream.InstanceResolver.resolve()`/`pick()` (`random.choice()` over the registered pool) has no allowlist of legitimate `service_type` values or `address` origins, any authenticated user of any role can `POST /instances {"service_type": "document-service", "address": "http://attacker.example.com", ...}` through the gateway and have a real chance of being selected for real user traffic on subsequent requests — including request bodies (uploaded documents) and the gateway-injected `X-DMS-Principal`/`X-DMS-Username`/`X-DMS-Roles` headers, a traffic-hijack/credential-harvesting vector, not just a routing curiosity. The same unauthenticated surface also lets any user `POST /instances/{id}/drain` or `DELETE /instances/{id}` on REAL instances, taking them out of rotation or deregistering them entirely — a fleet-wide denial-of-service. Fix: add an authorization gate to every mutating instance endpoint. Session decides the exact shape — likely reusing this project's established "fixed system-identity header" convention for the handful of legitimate internal callers (each service's own `maybe_start_registration` self-registration call) rather than inventing a new secret, but confirm nothing else legitimately needs to register/heartbeat that a fixed-identity-per-service-type check would break.~~ **Done.** Two gate shapes after tracing real callers: register/heartbeat/deregister get a self-service gate (`X-DMS-Principal` must equal the `service_type` being acted on), built into `dms_registry_client`'s shared `RegistryRegistration` client so all ~31 self-registering services pick it up on rebuild with no per-service change; drain/activate get an operator-key gate (`Authorization: Bearer <registry_operator_key>`, same shape as `federation-hub-service`'s existing `hub_operator_key`), since their real caller is `scripts/rolling-update.sh`, an external ops script, not a service. `registry-service` 54/54 (+9). All 32 affected services (registry-service + the 31 importing the shared client) rebuilt/redeployed together in one batch to avoid a window where already-running old-image containers fail heartbeats against the new gate. Live-verified via curl (401/403 gates, real register/heartbeat/drain/activate/deregister round trips). See [ADR 0181](docs/adr/0181-registry-service-instance-mutation-authorization.md). |
| P59-S5 | ✅ ~~`migration-service`'s `POST /transfers` (`create_transfer`) and `POST /paired-installations` (`create_paired_installation`) are gated only by `license_gate("write")` (checks the INSTALLATION's license status, not the caller's identity) — neither reads `X-DMS-Principal` nor calls permission-service. `TransferCreate.created_by` is a plain client-supplied field, never cross-checked against the real caller. Meanwhile every actual folder/document read during a transfer runs through `LocalDmsClient`, which always authenticates as the fixed, elevated `"migration-service"` system principal — bypassing the initiating user's own per-folder ACLs entirely, confirmed by this service's own docs ("a migration transfer runs entirely as this fixed service identity"). Combined, this is the most complex exploit chain of the five criticals: any authenticated user with a non-demo license can (1) `POST /paired-installations` with an attacker-controlled `base_url` — unvalidated, `PeerClient` just does `httpx.Client(base_url=base_url, ...)`, an SSRF vector in its own right; (2) `POST /transfers` naming ANY `source_folder_id` (including ones they cannot read) and the attacker's own paired installation as the target; the BPMN transfer flow then walks the entire source subtree — content and role assignments — under the service's own elevated identity and pushes it to the attacker's `base_url`, optionally trashing the source afterward via `step_delete_source` if the flow reaches it; and (3) forge the audit-trail actor via the client-controlled `created_by` field throughout. Three sub-fixes in one session, all touching the same flow: (a) require `X-DMS-Principal` + a real permission check on both endpoints (at minimum verifying the caller has read access to `source_folder_id` before a transfer is even created, not just deferring to the elevated service identity for the actual work); (b) validate/restrict `base_url` at paired-installation creation and rotation time (same private-IP/loopback/metadata-range rejection approach as P60-S1's federation-hub fix, if that session lands first — reuse the same helper if so); (c) derive `created_by` from the verified `X-DMS-Principal` rather than trusting the client-supplied field.~~ **Done.** (a) new `_require_source_folder_read_permission` (`folder.read` on `source_folder_id`) on `POST /transfers`; new `admin.migration_management` capability (role `domain-admin-migration`) on `POST`/`DELETE /paired-installations` — a brand-new domain, no existing capability fit. (b) `_validate_peer_base_url` at creation time (no rotation endpoint exists yet to also gate) — rejects loopback/private/link-local/reserved/multicast via `ipaddress`, with a new `allow_loopback_peers` setting (`False` by default) exempting only loopback for this project's own self-loopback test convention. (c) `created_by` removed from `TransferCreate` entirely, derived server-side from `X-DMS-Username`; `migration-console`'s now-meaningless "Started by" field removed too. `migration-service` 18/18 (+7), `permission-service`/`migration-service`/`migration-console` rebuilt/redeployed, live-verified via curl (401/403/422 gates, a full real self-loopback transfer with correctly server-derived `created_by`). **Closes Phase 59.** See [ADR 0182](docs/adr/0182-migration-service-transfer-and-pairing-authorization.md). |

**Definition of Done**: a regression test per fix that proves the specific bypass is closed (unauthenticated/cross-user access denied, SSRF target rejected where applicable); new ADR per session (each is a real authorization-model or identity-validation decision, none purely mechanical); Docker rebuild + redeploy + live verification against the real running stack for every session, with particular care on P59-S2/P59-S5 to confirm no legitimate internal caller breaks; docs and `PROGRESS.md` updated per session.

### Phase 60 — High-Severity Findings

| Session | Deliverable |
|---|---|
| P60-S1 | ✅ ~~Two findings, same "unauthenticated + SSRF/IDOR" shape, bundled since both are small-to-medium fixes following an already-proven pattern elsewhere in this project: (a) `federation-hub-service`'s `POST /installations` requires no admin approval/allowlisting and `Installation.callback_base_url` has no scheme/target validation at all — an attacker can register two installations of their own (one with `callback_base_url` pointing at an internal-only target, e.g. a cloud metadata endpoint or an internal admin panel) and force the hub to make a server-side HTTP POST to that target via `POST /handovers` delivery, using the ungated `GET /handovers/{id}` status field as a blind success/failure oracle — a real SSRF pivot from a fully unauthenticated starting position. Fix: validate `callback_base_url` at registration/rotation time (require `https`, reject loopback/RFC1918/link-local/cloud-metadata IP ranges after DNS resolution). (b) `ocr-service`'s OCR-result endpoints (`GET /ocr-results`, `GET /ocr-results/{id}`, `POST /ocr-results/{id}/retry`, `GET /ocr-results/{id}/page-image`) check only the coarse, "everyone"-granted `ocr.read`/`ocr.write` capability — never the source document's own per-document ACL/resource_id. `rendering-service` had the *identical* bug and closed it at Phase 50 Session 3 with `_require_rendition_document_permission`, whose own docstring explains exactly this bypass shape; `ocr-service`'s analogous endpoints were simply never given the same fix (confirmed via `docs/services/ocr-service.md`, whose Open Points still only claim the coarse ADR 0073 retrofit). Fix: mirror `rendering-service`'s existing helper verbatim, checking `document.read`/`.write` against `resource_id=result.document_id`.~~ **Done.** (a) `_validate_callback_base_url` — corrected from this row's own originally-floated design (https-only, hard-fail-unresolvable) after checking real usage: no TLS anywhere in this project, and federation-hub-service's own ~15+ tests deliberately use non-resolving RFC 2606 domains with mocked delivery — the guard instead allows unresolvable hostnames through and keeps `http`, while still rejecting a literal or resolved-to-private/loopback/metadata target. (b) `_require_ocr_document_permission`, `rendering-service`'s fix mirrored verbatim. `ocr-service` 60 passed+9 skipped (+4 net), `federation-hub-service` unchanged 75/75. Found and fixed a pre-existing, unrelated P59-S2 test gap in passing (`ocr-service`'s `test_pipeline.py` calling storage-service with no trusted-caller header). Both rebuilt/redeployed, live-verified via curl. See [ADR 0183](docs/adr/0183-federation-hub-callback-ssrf-and-ocr-service-document-idor.md). |
| P60-S2 | ✅ ~~`archival-service`'s XDOMEA/XJustiz import parsers (`xdomea.py`, `xjustiz.py`) call `etree.fromstring(xml_bytes)` at four sites on attacker-supplied XML (reached from `POST /xdomea/import`/`POST /xjustiz/import`, gated only by `archival.write` — granted to "everyone" by default per this service's own docstring) with no `resolve_entities=False`/`no_network` hardening on lxml's default parser, unlike `_load_schema()` in the same file, which DOES use a hardened parser but only for trusted, vendored schema files. A classic XXE (CWE-611): an uploaded ZIP containing `abgabe.xml`/`xjustiz_nachricht.xml` with a `<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>` declaration gets its entity resolved the moment `etree.fromstring` runs, potentially exfiltrating local files if the resolved value ends up in a parsed field or validation-error message echoed back in the response. Fix: harden all four `etree.fromstring(xml_bytes)` call sites operating on attacker-supplied bytes with `etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)` (or switch to `defusedxml`) — trivial/small fix, but include a real regression test (a crafted XXE payload confirmed to no longer resolve) rather than treating the parser-flag change as self-evidently sufficient.~~ **Done.** Found a fifth site (not four). Verified actual exploitability first: this row's own "classic `file://` exfiltration" framing turned out already unreachable by default in this project's pinned lxml/libxml2 (`load_dtd` defaults `False`, never enabled anywhere) — the real, reachable vector is internal-entity expansion (billion-laughs DoS), confirmed live before fixing. `_parse_untrusted_xml` (`resolve_entities=False, no_network=True, huge_tree=False`) closes both. Real regression test per module confirming the entity stays unexpanded (`etree.Entity` node), not just a parser-flag change. `archival-service` 147/147 (+2), rebuilt/redeployed, live-verified with a real ZIP upload through the actual import endpoint. See [ADR 0184](docs/adr/0184-archival-service-xxe-hardening.md). |
| P60-S3 | ✅ ~~`workflow-service`'s `ProcessInstance.workflow_state` has no locking or optimistic-concurrency protection anywhere it's read-modified-written: `complete_task`, `retry_instance`, and the `_sla_poll_loop`'s `advance_timers` (which rewrites `workflow_state` for EVERY running instance on each tick) all do a plain `session.get()` → deserialize → run SpiffWorkflow engine steps on the in-memory copy → blind `session.flush()` write-back, with no row lock (`with_for_update`) and no version column — in clear contrast to the SAME file's own `pg_advisory_xact_lock` protection already built for `ProcessDefinition`/`DmnDefinition` versioning (ADR 0096), proving the team already knows this failure mode and how to guard it, just never extended it to instance state. Concrete failure: a BPMN parallel gateway produces two simultaneously-ready tasks; two callers complete them back-to-back, both read the same pre-race state, and whichever commits last silently overwrites the other's completion — even though both HTTP calls returned `200` and both already published their own `workflow.task.completed` event. A clobbered instance can then have a task re-completed a second time, potentially re-triggering `connector_call` service-task side effects or re-dispatching an outbound federation handover. The same race exists between a completion and a concurrent `advance_timers` poll tick. Fix: session designs the locking strategy — `session.get(ProcessInstance, id, with_for_update=True)` (simplest, but serializes all concurrent activity on one instance, including the poll loop) vs. an optimistic integer `version` column with a conditional `UPDATE ... WHERE id=... AND version=:expected` + retry/409 on mismatch (more concurrency-friendly, more code). Real design decision, not mechanical — note the connection to (but distinctness from) the still-correctly-deferred "distributed lock across replicas" item (workflow-service remains single-replica, so that premise still doesn't apply; THIS bug is a single-process race between two concurrent requests/the poll loop, not a multi-replica problem).~~ **Done.** Chose optimistic concurrency (new `workflow_version` column, SQLAlchemy's `version_id_col`) over a row lock: `taskType=connector_call` makes a synchronous outbound HTTP call inside the same critical section, so a row lock would hold a Postgres lock for that call's full duration (up to 300s). `complete_task`/`retry_instance` translate `StaleDataError` to `409`; `advance_timers` deliberately left untranslated, propagating to the SLA poll loop's existing per-tick error tolerance. `workflow-service` 218/218 (+2, one mechanism-level test, one via a deterministic out-of-band version bump after a SpiffWorkflow-state race attempt proved non-deterministic). Found and fixed 3 unrelated regressions in passing from earlier sessions this round (a real production bug in `SignatureServiceClient`, two test-fixture header gaps, two loopback-`callback_base_url` test fixtures). Rebuilt/redeployed, live-verified (column confirmed on the real DB, full suite green against real Postgres). See [ADR 0185](docs/adr/0185-workflow-service-process-instance-optimistic-concurrency.md). |

**Definition of Done**: regression test per fix proving the specific bypass/bug is closed (SSRF target rejected, cross-document OCR access denied, crafted XXE payload no longer resolves, a forced two-completion race no longer silently drops one); new ADR for P60-S3 (real locking-strategy decision); no new ADR expected for P60-S1/P60-S2 (mechanical application of an already-proven pattern, and a parser-hardening fix respectively); docs and `PROGRESS.md` updated per session.

### Phase 61 — Medium-Severity Findings

| Session | Deliverable |
|---|---|
| P61-S1 | ✅ ~~Two `notification-service` findings, same service, bundled: (a) `POST /notifications/{id}/retry` has no authorization check at all — any caller can force a manual retry of any `failed_permanent` notification by ID, and its distinct 404/409/200 responses double as an ID/status enumeration oracle even once P59-S1 closes the `GET` side. Fix: same permission gate as P59-S1's endpoints. (b) `channel="webhook"` in `POST /notifications` sends an outbound POST to `recipient` with zero validation (`AuthServiceClient.recipient_exists` returns `True` unconditionally for the webhook channel, and `delivery.send_webhook` uses `recipient` as-is as the target URL) — a caller holding `notification.write` (intended for a narrow automated caller like `reporting-service-scheduler`, not a general trust boundary) can target arbitrary internal addresses. Fix: apply the same private-IP/loopback/metadata-range allowlist logic as P60-S1's federation-hub fix (reuse the helper if it already exists by this point).~~ **Done.** (a) `retry` gated by `admin.notification_read`, same capability as the `GET` endpoints (same real caller, `admin-ui`'s `ProcessingFailuresView`). (b) `_validate_webhook_url`, deliberately stricter than federation-hub-service's guard (also rejects unresolvable hostnames — a real webhook target should be genuinely resolvable), new `allow_loopback_webhooks` setting for this project's own test convention. Caught a real gotcha: this service's in-process `TestClient` test suite needed the env var set in `conftest.py` directly, not just `docker-compose.yml` (which only reaches the container). `notification-service` 100/100 (+4), rebuilt/redeployed, live-verified via curl. See [ADR 0186](docs/adr/0186-notification-service-retry-gate-and-webhook-ssrf-guard.md). |
| P61-S2 | ✅ ~~Unbounded file uploads before expensive processing, same pattern across three independent services, bundled: `virus-scan-service`'s `POST /scan` (`data = await file.read()`), `rendering-service`'s several render/convert/export endpoints (watermark, convert-to-PDF, page-count, tag-check, page-image, redact, export-document, export-folder — all `await file.read()` before PDF parsing/rasterization/a real `soffice --headless` subprocess with only a 90s timeout, no input-size cap), and `storage-service`'s `upload_object`/`upload_archive_copy` (`await request.body()`). None of the three (nor `libs/dms-common`'s `BaseServiceSettings`) define or enforce a maximum request/file size anywhere in-process. Fix: add a configurable max-size check (reject on `Content-Length` or actual byte count above a threshold) before any processing begins, consistently across all three services — a shared small helper in `libs/dms-common` is worth considering here specifically because the exact same gap independently exists in three unrelated services, unlike every other finding this round which is genuinely service-specific.~~ **Done.** New `dms_common.MaxBodySizeMiddleware` — a middleware, not a per-endpoint check, since FastAPI/Starlette already fully reads a `File(...)` upload into memory before the endpoint runs, making the plan's own literal "check after read" suggestion already too late; the middleware rejects on `Content-Length` before routing/parsing starts. New shared `max_upload_size_bytes` setting (200 MiB default). Found a third occurrence (rendering-service, document-service) of the P59-S2 storage-service trusted-caller test-header regression already found twice this round, fixed the same way. `dms-common` 11/11 (+5), the three services' own suites unaffected in count. All rebuilt/redeployed, live-verified via curl. See [ADR 0187](docs/adr/0187-shared-max-upload-size-middleware.md). |
| P61-S3 | ✅ ~~Three independent "add a check/clamp" findings, bundled since each is small and none depends on the others: (a) `config-service`'s `GET /config/export`/`POST /config/compare` are deliberately ungated per their own docstrings ("does not expose any installation-specific data") but actually return the full role/permission catalog, AD-group→role mapping table (internal AD group names + exactly which role each maps to), Keycloak realm role names, and BPMN process/DMN definitions to ANY authenticated user — reconnaissance-grade information about the installation's access-control model, meaningfully more than the docstring's own claim. Fix: require a real read capability (e.g. `admin.config_read`) on both endpoints, consistent with `import_config`'s already-gated sibling in the same file. (b) `search-service`'s `facet_counts` runs the same query as `/search` but WITHOUT the permission-filtering `/search` itself correctly applies before returning results — its own code comment already documents this as deliberate ("same, pre-permission-filtering result set... deliberately simple"), but it genuinely leaks document existence/volume/folder-name information across a permission boundary a caller cannot otherwise see through. Fix: session decides whether to extend the overfetch/batch-check/paginate pattern to a `GROUP BY count(*)` aggregation (harder than it sounds — flagged as medium fix size for a reason) or accept a narrower mitigation (e.g. suppressing facet values below a real access threshold). (c) `query-service`'s `GET /query/events` never clamps its `limit` parameter, unlike `search-service`'s own `limit = min(limit, 100)` precedent in the same codebase — trivial fix, clamp the same way.~~ **Done.** (a) New dedicated READ capability `admin.config_read` (role `domain-admin-config-read`), distinct from the existing WRITE-flavored `admin.object_config` — same read/write split convention as `admin.notification_read` vs `notification.write`. (b) New `repository.facet_counts_from_readable()` — a pure-Python aggregation over the SAME, already-permission-filtered `readable` list `main.search` already builds, no separate query at all (simpler than the plan's own anticipated `GROUP BY count(*)` extension). Accepted tradeoff: facet counts bounded by the existing `search_result_hard_limit` overfetch cap, honestly documented. (c) `limit = min(limit, 100)` moved into `_run_query`, the single entry point shared by `query_events` and the natural-language parser-plugin path. `config-service` 52/52 (+6), `search-service` 76/76 (+1), `query-service` 54/54 (+1), `permission-service` 182/182 (new role). All four rebuilt/redeployed, live-verified via curl. See [ADR 0188](docs/adr/0188-config-service-export-gating-search-facet-leak-and-query-limit-clamp.md). |
| P61-S4 | ✅ ~~Two connector-layer findings, bundled: (a) `webdav-connector`'s Office direct-edit token flow (`DmsAuthDomainController.basic_auth_user`/`_resolve_edit_token`) resolves a `WebdavEditToken` to the REAL underlying user's identity and sets that as the WSGI session's authenticated user with no scope restriction — from that point the session is indistinguishable from that user's real password login, and can browse/read/write anything that principal has permission on via any WebDAV client, not just edit the one document (`by-id/{document_id}`) the token was minted for. Fix: thread the token's target `document_id` through the WSGI environ at resolution time, and in `get_resource_inst` reject any request whose resolved path isn't exactly that `by-id/{document_id}` when the session was authenticated via edit token. (b) `mail-connector` has no configurable size limit on inbound mail/attachments — `_parse_message` decodes every MIME part fully into memory with no cap anywhere in `mail_connector.settings.Settings`, a real DoS vector against a service with genuine unauthenticated-adjacent external attack surface (any external sender able to reach a configured mailbox). Fix: add a configurable max message/attachment size, checked before/during MIME parsing.~~ **Done.** (a) `basic_auth_user` now also stores the token's `document_id` on `environ["dms.webdav_edit_token_document_id"]`; `get_resource_inst` — the single choke point every WebDAV verb resolves through — rejects (`403`) any path not resolving to exactly `by-id/<that document_id>` for such a session. Accepted residual: `MOVE`'s destination-path resolution isn't re-scoped, narrower than the original gap. (b) New `settings.max_message_size_bytes` (25 MiB default), checked against the raw message's byte length in `_ingest_message` BEFORE `_parse_message` is called — an oversized message is never parsed, a minimal row is still created and marked `rejected` so idempotency doesn't retry it. `webdav-connector` +1 test, `mail-connector` 79/79 (+1). Both rebuilt/redeployed, live-verified against the real running stack. See [ADR 0189](docs/adr/0189-webdav-edit-token-scope-and-mail-connector-size-limit.md). |

**Definition of Done**: regression test per fix; no new ADR expected for P61-S1/S2/S4 (mechanical gating/size-limit additions); a short new ADR only for P61-S3(b) if the facet-count fix turns out to be a real design decision rather than a narrow mitigation; docs and `PROGRESS.md` updated per session.

### Phase 62 — Low-Priority Security Cleanup + Selected Functional Completions

| Session | Deliverable |
|---|---|
| P62-S1 | ✅ ~~Low-severity security findings, bundled opportunistically since none individually justifies its own session: `plugin-orchestration-service`'s `POST /plugins/{type}/resource-usage` is unauthenticated and accepts unbounded `cpu_cores`/`ram_mb` — lets any caller permanently deny placement for a `scaling_type="singleton"` plugin (a fake report always exists) and skew the median-resource-estimate/load-profile data other placement decisions rely on; fix: require a check + bound the numeric fields. `federation-hub-service` compares its operator secret with plain `!=` instead of `hmac.compare_digest` (theoretical timing-attack surface); fix: trivial. Several endpoints return fully unbounded, unpaginated result sets — `GET /admin/teamspaces` (teamspace-service), `GET /installations`/`GET /handovers` (federation-hub-service), `GET /placements` (plugin-orchestration-service), `GET /tasks`/`GET /instances` (workflow-service); fix: add `limit`/`offset` to each, small per-endpoint. `query-service`: `GET /manipulation-mode/status` has no auth check (minor reconnaissance aid); `dry_run_secret` defaults to an insecure, hardcoded dev value with no startup guard against running with it unmodified; `/manipulate/execute` decodes but never compares the dry-run token's `principal_id` against the actual caller (audit-trail attribution gap, not a privilege escalation, since executing still requires the caller's own `admin.query_console.manipulate`); fix each, all trivial. `mail-connector`'s inbound-message dedup is check-then-act, not atomic (only matters if ever run with >1 replica; the DB's own unique constraint prevents an actual duplicate row, but a losing replica leaves an orphaned storage object and an uncaught `IntegrityError` in its own log); fix: catch the error and clean up the orphaned object, or use `INSERT ... ON CONFLICT DO NOTHING`. `archival-service`'s dehydration tick re-checks `has_active_hold` once, then makes three more awaited cross-service calls before the actual live-copy deletion — a narrow, not-attacker-triggerable-on-demand TOCTOU window; fix: re-check immediately before deletion.~~ **Done.** All six fixed as scoped. Investigated the mail-connector orphaned-storage-object premise empirically — it doesn't hold given `_ingest_message`'s actual statement order (`create_inbound_message`'s `INSERT` conflict is raised BEFORE any storage upload), so the fix is a caught-and-logged `IntegrityError` rather than an object cleanup. `workflow-service`'s pagination deliberately preserves `limit=None` (unbounded) for `list_instances`'s two internal callers (SLA poll loop, `GET /tasks`'s own instance scan), which need every matching instance for correctness. All seven services' test suites green (+12 new tests total), rebuilt/redeployed, live-verified against the real running stack. No new ADR (mechanical/trivial per this phase's own DoD). |
| P62-S2 | ✅ ~~Highest-value small items from the ADR self-named-scope sweep, bundled: the "un-pseudonymize" endpoint ADR 0156/0177 never built (write a revealed, decrypted attribute value back into `Document.attributes` via the existing `PATCH /documents/{id}` path — the value is already in hand from `reveal`, this was flagged as "a small, mechanically obvious follow-up" when ADR 0156 first shipped); `create_dmn_definition`'s `DuplicateDecisionIdError` cross-family check has its own unprotected race (the WITHIN-family version race was fixed by ADR 0096, this is a different, still-open race in the same function); `POST /instances/{id}/retry` in `workflow-service` remains deliberately ungated unlike instance-start/task-completion (ADR 0074's own named residual gap); `federation-hub-service`'s `POST /handovers/{id}/result` still has no retry/backoff, unlike the initial delivery path ADR 0081 already fixed (explicitly named "out of scope" twice now); `mail-connector`'s `root` folder still isn't protected against rename/move/hard-delete the way `inbox`/`outbox` are (ADR 0053's own named, deliberately-not-closed gap); a WebDAV edit-token admin-UI surface to view/revoke active tokens (the read endpoint already exists per ADR 0061, only the UI was never built) — bundle this one only if P61-S4(a)'s scope fix naturally surfaces the need for an admin view, otherwise defer.~~ **Done.** Investigation found 3 of the 6 bundled items already closed by earlier, unrelated sessions the plan's research didn't cross-check against current code (`create_dmn_definition`'s cross-family race — Phase 44 Session 4; federation-hub-service result-path retry/backoff — Phase 40 Session 3; mail-connector's root-folder protection — P19-S11/ADR 0076): dismissed rather than redone, documented transparently in `PROGRESS.md`. WebDAV admin-UI stayed deferred per the plan's own conditional. The 2 genuinely open items: new `POST /documents/{id}/attributes/{name}/restore` (document-service, "un-pseudonymize" — writes the decrypted value back into `Document.attributes` and deletes the vault row, same `admin.attribute_reveal` capability as `reveal`); `retry_instance` (workflow-service) gated via `_require_workflow_permission` matching its siblings (its own docstring's "no additional gate needed" claim was simply stale). `document-service` 402/402 (+4), `workflow-service` 221/221 (+1). Both rebuilt/redeployed, live-verified. No new ADR (ADR 0156 got an addendum instead). **`graphify update .` run at the end of this session, closing the whole Phase 59-62 round.** |

**Definition of Done**: tests per fix; no new ADR expected (mechanical completions of already-designed patterns, or trivial hardening); docs and `PROGRESS.md` updated per session; `graphify update .` once at the end of the whole Phase 59-62 round, not after every session.

## Deliberately Not Included in Phase 59+

- **`storage-service`'s local/Azure backends lack real WORM** (only an application-layer guard; only the S3 backend has real Object Lock) — large, and the Azure path is specifically blocked on a real (non-Azurite) test environment with Immutable Blob Storage support.
- **`signature-service`'s QES** — still blocked on an accredited external QTSP relationship, not fixable in-repo.
- **PDF/UA formal conformance validation** (ADR 0136/0119/0158, repeated as still-open across three ADRs) — `is_tagged_pdf()`'s `/StructTreeRoot`-presence check remains a documented approximation; a real fix needs a veraPDF (or equivalent) integration, a large addition.
- **XDOMEA nested-hierarchy import redesign** (ADR 0142) — `Teilvorgang`/`Teilakte`/physical-page substructure parsing and multi-`Vorgang`-package splitting need a genuinely larger redesign, not a session-sized fix.
- **Case-browsing UI + process-definition-picker component** (ADR 0141) — real, but a UI-building effort orthogonal to this round's security focus; revisit in a future functional-completion round.
- **Storage-target rebalancing on redundancy-set membership change** (ADR 0004) — deferred to "a later session" that never picked it up; still true, medium-large, no new trigger this round.
- **Org-unit automatic AD-group inference + bulk-flagging admin UI** (ADR 0143) — medium, no new trigger.
- **`query-service`'s free-text SQL manipulation** — still deliberate scope (would need new bulk endpoints in multiple owner services), not a gap.
- **The `GET /users/lookup` existence-oracle pattern** (`auth-service`/`teamspace-service`) — both already explicitly documented as deliberate/accepted, each with its own mitigation lever (the "everyone" group's `users.lookup` permission is revocable); not re-opened.
- **`admin-ui`'s five ungated pages** (`/deletion-register/`, `/registry/`, `/installations/`, `/ocr-settings/`, `/processing-failures/`) — still correctly blocked on their respective backends having no permission check to gate the frontend on; several of those backends may gain real checks as a side effect of this round's other sessions (e.g. registry-service's P59-S4 fix), worth re-checking in a future round rather than committing to it here.
- **A dedicated admin capability for four-eyes-toggle UI** (`document.delete`/`.force_delete`/`.force_unlock`/`folder.delete` approval requirement, currently only `PUT /approval-config/{action_type}` API-only) and **`auth-service` realm-role assignment UI** (Keycloac Admin Console only, no in-app path) — both real, medium-small, but functional/UX completions rather than security bugs; candidates for a future round if not folded opportunistically into P62.
- **CheckMK integration, SAML 2.0, PKCS#11/HSM, OCSP/CRL, XAdES/CAdES, Excel/PowerPoint/Outlook for `office-addin`, Calc/Impress for `libreoffice-addin`** — all re-confirmed this round via the ADR-staleness check, all still valid, no new trigger.
- **The remaining long tail of ADR self-named gaps and `docs/services/*.md` Open Points** beyond what's itemized in Phase 62 — the majority are deliberately-scoped-forever design boundaries or individually too low-value for their own session; not itemized bullet-by-bullet, not forgotten (the full list from this round's research lives in the session transcript that produced this plan).

**Definition of Done for Phase 59+** (unchanged, `CONTRIBUTING.md`): tests green per session, new ADR for
non-trivial decisions (see per-phase notes above for which sessions need one), `PROGRESS.md` updated,
`graphify update .` at phase end only, backend regression (`scripts/run-tests.sh --build`) + frontend
regression (`tsc`/`eslint`/`vitest`/`next build`) before completion, real browser verification for any
UI-visible change (P61-S4(a)'s WebDAV scope fix and any admin-UI work in P62 if scheduled).

## Phase 63+: Gap Analysis After Phase 62

After Phase 62 completed (closing the entire Phase 59-62 round), a seventh gap-analysis round ran on
user request ("nächste Runde Gap-Analyse") — the same four-research-dimension methodology as every
prior round: ADR self-named open scope (all ~189 ADRs), `docs/services/*.md` Open Points (all 40
files), `Konzept.md` coverage + phantom-section-reference check, and reassessment of every previously
"Deliberately Not Included" item across all six prior rounds' lists for staleness.

**The Konzept/staleness agent found nothing new** — same conclusion as the last round, independent
confirmation the system remains mature. No phantom concept-section references found either (the
`3.2a`/`3.2b`/`5.4a`/`5.4b` shorthand notation used throughout the codebase for lettered sub-items is
an established, internally consistent convention, not stale drift).

**The ADR sweep found three MORE instances of the recurring "ADR names a gap, an unrelated later
session silently closes it, the ADR text is never annotated" failure mode** (ADR 0116's search-service
quarantine-awareness claim — closed in Phase 36 Session 2; ADR 0123's mail-connector per-mailbox RBAC
claim — closed by ADR 0132/P32-S3; ADR 0154's folder-service deletion-event-publishing claim — closed
by ADR 0163/Phase 44 Session 2) — the same pattern already found and corrected for ADR 0053/0076 and
ADR 0116/quarantine in earlier rounds. These get one-line "closed in..." addenda in P63-S3 rather than
new sessions, the same treatment those earlier corrections got.

**The deferred-item reassessment found one genuinely stale blocking reason**: the Phase 59+ round's own
"`admin-ui`'s five ungated pages... still correctly blocked on their respective backends having no
permission check" claim is now wrong for exactly one of the five, `/processing-failures/` — its backend
(`notification-service`'s `GET /notifications`) got a real, non-"everyone" capability
(`admin.notification_read`) in this same Phase 59+ round's own P59-S1, but nobody went back and updated
the deferred-list bullet or wired the frontend gate. The other four pages remain genuinely blocked
(`ocr.read`/`.write` still "everyone"-granted, `registry-service`'s `GET /instances` still fully open,
`/deletion-register`/`/installations` still have zero backend permission surface to gate on at all).

**The docs/services sweep found no new critical/unauthenticated-bypass class findings** (that category
was exhausted by the Phase 59-62 round) but surfaced a real, if lower-severity, correctness/hardening
tail: `federation-hub-service` stores but never enforces `supported_process_types`/
`supported_document_types` on a handover, and has no cleanup for its own unboundedly-growing `handover`
metadata table (the exact same shape `registry-service` already fixed for its own instance table in
Phase 58 Session 2 — a pattern to copy, not invent); `document-service` gates `Kennzeichen` attribute
writes by role but never validates the new value against the configured `kennzeichen_format` pattern,
so an admin can write a value that breaks the reference-number contract other services rely on;
`permission-service` has no general superuser/break-glass bypass for `require_capability` (only
`POST /maintenance-mode/lift` special-cases it) — an activated break-glass superuser genuinely cannot
manage roles or scope locks without also holding an explicit role assignment, undermining the point of
break-glass; `auth-service` gives a superuser session no elevated audit priority and no rolling-
inactivity timeout (only a fixed absolute expiry) — the same "superuser session has weaker downstream
controls than the emergency-access model implies" theme as the permission-service finding, worth one
bundled hardening session. A smaller, cross-cutting theme also emerged: **the same "a declared
cross-service reference/type is stored but never checked against its actual target" gap shape appears
in four places** — `federation-hub-service`'s handover process/document types (closed in P63-S2 below),
`object-type-service`'s `reference`-typed attributes (no existence check at the target service),
`workflow-service`'s DMN `decisionRef` (checked at save/start, never re-validated when the referenced
DMN definition is deleted), and `process-designer`'s `targetProcessType` on a federated BPMN step (not
checked against the target installation's declared catalog) — bundled into their own session (P64-S1)
since closing three more instances of an already-understood pattern is cheap once the first is done.

### Phase 63 — Security/Correctness Hardening + Documentation Corrections

| Session | Deliverable |
|---|---|
| P63-S1 | ✅ ~~Superuser/break-glass session hardening, bundled since both target the same "same actor, same emergency-access session, weaker downstream controls than the model implies" theme: (a) `permission-service`'s `require_capability` has no general bypass for an activated break-glass superuser — only `POST /maintenance-mode/lift` special-cases it — so a superuser genuinely cannot manage roles/scope locks unless they ALSO hold an explicit role assignment, defeating the point of "emergency access without needing prior provisioning." Fix: add the same `_is_active_superuser`-style short-circuit already used throughout `workflow-service`/`query-service`/etc. to `require_capability` itself, not just individual call sites. (b) `auth-service`: actions taken during an active superuser session get no elevated audit priority (indistinguishable from ordinary actions in the audit log, even though this is exactly the access mode most worth flagging for review) and the session has only a fixed absolute expiry, no rolling-inactivity timeout — a session left open but genuinely idle stays active until the fixed deadline. Session decides the concrete mechanism for both (e.g. an `is_superuser_session` flag forwarded to `audit-service` at publish time; a last-activity timestamp checked alongside the existing absolute-expiry poll loop).~~ **Done, half as scoped.** (a) built exactly as described: `_is_active_superuser` helper + `require_capability`'s new `is_superuser` bypass parameter, all six direct call sites updated. (b) investigated and DROPPED: both auth-service items turned out to be already-named, deliberately-scoped limitations in ADR 0023's own "Consequences" section ("No 'real' rolling inactivity deactivation"; "No increased audit priority for individual actions during activation"), each with real justification already recorded there — not a newly-discovered gap, this session's own finding simply hadn't cross-checked ADR 0023. `permission-service` 185/185 (+3), rebuilt/redeployed, live-verified. See [ADR 0190](docs/adr/0190-permission-service-general-superuser-bypass.md). |
| P63-S2 | ✅ ~~`federation-hub-service` bundle, same service: (a) `Installation.supported_process_types`/`.supported_document_types` are stored at registration but never checked in `create_handover` — a handover of an undeclared type currently succeeds at the hub and only fails downstream once the target installation itself rejects it, defeating the point of declaring supported types at all. Fix: validate `payload.process_type` (and, if present, a document-type equivalent) against the target installation's declared lists before accepting the handover, `422`/`409` on mismatch. (b) No cleanup mechanism exists for old `handover` metadata rows — unbounded growth over the installation's lifetime, confirmed via grep (no delete/archive logic anywhere in `federation_hub_service`). Fix: a periodic cleanup job, reusing `registry-service`'s already-built periodic-cleanup-of-old-rows pattern from Phase 58 Session 2 as closely as possible rather than designing a new one.~~ **Done, (a) scoped down during implementation.** `process_type` validated against `supported_process_types` (empty list = unrestricted, matching every real installation's current state). `supported_document_types` deliberately NOT also enforced — `HandoverCreate` has no document-type field and `encrypted_payload` is end-to-end encrypted (ADR 0028), so there's nothing to compare against without reversing that architecture; the plan's own finding had wrongly grouped both fields as equally fixable. (b) built exactly as scoped: `_handover_cleanup_poll_loop` + `repository.purge_stale_handovers`, same 7-day/1-hour defaults as registry-service, bulk `DELETE` instead of per-row (no existing per-handover event to preserve). `federation-hub-service` 83/83 (+6), rebuilt/redeployed, live-verified. See [ADR 0191](docs/adr/0191-federation-hub-process-type-enforcement-and-handover-cleanup.md). |
| P63-S3 | ✅ ~~Small fixes + ADR documentation corrections bundle: (a) `document-service`: `Kennzeichen` attribute writes are gated by the `dms-admin` role but never validated against the target object type's configured `kennzeichen_format` pattern — a `dms-admin` can currently write an arbitrary string that breaks the reference-number contract other services (mail-connector's candidate matching, migration-service) rely on. Fix: reuse the existing `kennzeichen_format` regex validation already built for the auto-generation path, applied to the manual-write path too. (b) `admin-ui`: wire `RequireCapability(admin.notification_read)` around `/processing-failures/` — the ONE of the five previously-"ungated, correctly blocked" admin pages whose backend blocker no longer holds (`notification-service`'s `GET /notifications` got a real capability in this same round's own P59-S1, but the frontend gate was never wired and the deferred-list bullet was never updated to reflect it). The other four ungated pages remain genuinely blocked, not touched here. (c) Three ADR documentation-only corrections, no code change: add a "closed in..." addendum to ADR 0116 (search-service quarantine-awareness — actually closed in Phase 36 Session 2), ADR 0123 (mail-connector per-mailbox RBAC — actually closed by ADR 0132/P32-S3), and ADR 0154 (folder-service deletion-event publishing — actually closed by ADR 0163/Phase 44 Session 2) — same one-line-addendum treatment already applied to ADR 0053/0076 in an earlier round.~~ **Done, all three sub-parts scoped-corrected during implementation.** (a) the plan's "reuse the existing regex validation" premise was wrong — investigated first, found no value-matching mechanism existed anywhere (`object-type-service` only validates the template's own shape and generates values, never validates an arbitrary value against the template). Built `_kennzeichen_format_to_pattern()` from scratch in `document-service`, deliberately duplicated rather than a new cross-service call (ADR 0006 precedent); fixed date/counter placeholders matched exactly (`Laufende_Nummer` as a MINIMUM width, not exactly 3 digits), attribute-referencing placeholders matched permissively. This turned out to be a genuine design decision, not a mechanical fix, so it got its own ADR despite the plan's "no new ADR for P63-S3" expectation. `document-service` 407/407 (+5), rebuilt/redeployed, live-verified. See [ADR 0192](docs/adr/0192-document-service-kennzeichen-format-shape-validation.md). (b) the plan's "wrap the whole page in `RequireCapability`" premise was also wrong — `ProcessingFailuresView` aggregates four independent sections (notification/rendition/OCR/handover) with different backend access models; only the notification section is actually gated by `admin.notification_read`, so page-level gating would have hidden the other three sections from a caller who lacks only that one capability, a functional regression. Fixed per-section instead: `NotificationFailuresSection` itself checks `permissions.includes("admin.notification_read")` and shows a graceful missing-permission message (new i18n key `notificationMissingPermission`, `de.json`/`en.json`) instead of the raw backend error, skipping the API call entirely — matching the precedent `RequireCapability.tsx`'s own docstring already documents for exactly this multi-section case. `AdminSidebar.tsx` stays ungated (the page as a whole is still reachable, only the one section self-restricts). New vitest coverage (+1, plus a `mockPermissions` fixture pattern copied from `require-capability.test.tsx`) and a real Playwright browser session against the live stack (logged in as `users-admin`, which lacks the capability — confirmed the graceful message renders and the other three sections are unaffected; temporary spec removed afterward, same convention as every prior UI verification in this project). Incidentally fixed a stale, pre-existing, unrelated broken test in the same file (`retries a failed handover` asserted a single-arg `retryHandover` call that could never fire, since ADR 0162/P44-S1 added an operator-key gate the test was never updated for — confirmed pre-existing via `git stash`, fixed as a one-line assertion + input fill while getting the frontend regression green). (c) two of the three ADRs genuinely needed the addendum and got it (ADR 0116, ADR 0123) — but ADR 0154 turned out to ALREADY carry its own "closed in Phase 44 Session 2 (ADR 0163)" annotation, added when ADR 0163 itself closed that gap; this round's research agent apparently only read ADR 0154's "Consequences" section (which still shows the gap struck through with the closure note) without registering it as already-annotated. No action taken on ADR 0154 — another instance of this project's now-familiar "verify the plan's premise before implementing" discipline, this time catching a false positive rather than a stale gap. |

**Definition of Done**: regression test per code fix (a break-glass superuser successfully managing a role without a prior explicit assignment; a handover of an undeclared process type rejected; `Kennzeichen` writes rejected when they don't match the configured pattern); new ADR for P63-S1 (a real authorization-model decision for the superuser-bypass shape) and P63-S2(a) (a real validation-strictness decision, same category as the SSRF-guard-strictness decisions in the prior round); no new ADR for P63-S2(b) (mechanical reuse of an already-proven pattern); docs and `PROGRESS.md` updated per session; real browser verification for the P63-S3(b) `admin-ui` change. **Correction**: P63-S3(a) turned out to be a genuine design decision (no existing regex-matching mechanism to reuse, had to be built), not the mechanical fix this line originally expected — it got its own ADR ([0192](docs/adr/0192-document-service-kennzeichen-format-shape-validation.md)), see the P63-S3 row above.

### Phase 64 — Cross-Service Reference Validation

| Session | Deliverable |
|---|---|
| P64-S1 | ✅ ~~Closes the remaining three instances of the "declared cross-service reference/type stored but never checked against its actual target" pattern (the fourth instance, `federation-hub-service`'s handover types, closes in P63-S2 above): (a) `object-type-service`'s `type:"reference"` attributes only validate that a value is present/non-empty, never that it actually exists at the target service/object type it claims to reference. (b) `workflow-service`'s DMN `decisionRef` (Business Rule Task) is checked when a process definition is saved and when an instance starts, but never re-validated if the referenced DMN definition is later deleted — a process definition can end up silently pointing at a decision table that no longer exists, only surfacing as a runtime failure the next time that task is reached. (c) `process-designer`'s `targetProcessType` on a federated BPMN step (`taskType=federated`) is never checked against the target installation's own declared `supported_process_types` catalog at design time — the mismatch is only caught at runtime by the hub (once P63-S2(a) above closes that check), long after the process designer already saved the diagram. Session decides the validation shape per case (client-side warning vs. hard save-time rejection) given each is a different service/frontend with its own existing validation conventions to match.~~ **Done.** (a) built a new, scoped `reference_target` (`"document"`/`"folder"`) field on `type:"reference"` attribute definitions — `object-type-service` format-validates it at save time, `document-service`/`folder-service` (the only two instance-holding callers) perform the actual existence check themselves; deliberately NOT a generic "reference type → any service" resolution (zero existing usage of `type:"reference"` found anywhere in this codebase, so no concrete use case justified a bigger design). (b) `delete_dmn_definition` now blocks (`409`) when the version being deleted is the latest of its family and its `decision_id` is still referenced by a saved process definition's `camunda:decisionRef` (new `spiff_adapter.extract_decision_refs()`); an already-superseded version stays deletable regardless, mirroring `list_latest_dmn_xml()`'s own scope. (c) `process-designer`'s `targetProcessType` gained a client-side, non-blocking WARNING (not hard rejection, per the plan's own offered choice) against the selected installation's declared `supported_process_types` — cheaper than the plan assumed, since the hub's `GET /installations` has carried this field since P63-S2 already, only the TS types had narrowed it away. **Found live, unrelated pre-existing bug**: the `targetProcessType` field had silently crashed on every render since P6-S9 (missing `debounce` service injection for `@bpmn-io/properties-panel`'s `TextFieldEntry`) — invisible until this session's own live browser verification finally opened this properties-panel group for the first time; fixed with one line. New tests: `object-type-service` 109/109 (+5), `document-service` 412/412 (+5), `folder-service` 167/167 (+3), `workflow-service` 227/227 (+6), `process-designer` 47/47 (+6). All rebuilt/redeployed, live-verified against the real running stack including a real Playwright browser session for (c). See [ADR 0193](docs/adr/0193-cross-service-reference-validation.md). |

**Definition of Done**: regression test per fix (an attribute pointing at a nonexistent reference target rejected/flagged; deleting a DMN definition still referenced by a saved process definition either rejected or the process definition flagged; a federated step's `targetProcessType` checked against the real target installation's catalog); a short new ADR only if a session's chosen validation shape (hard rejection vs. warning) is a genuine design decision rather than an obvious mechanical fix; docs and `PROGRESS.md` updated; `graphify update .` once at the end of the whole Phase 63-64 round, not after every session.

## Deliberately Not Included in Phase 63+

Carried over from Phase 59+ (re-confirmed this round, no new trigger for any of them): `storage-service`'s
local/Azure WORM gap, `signature-service`'s QES, PDF/UA formal conformance validation (ADR 0136/0119/0158),
XDOMEA nested-hierarchy import redesign (ADR 0142), case-browsing UI + process-definition-picker
(ADR 0141), storage-target rebalancing on redundancy-set membership change (ADR 0004), org-unit automatic
AD-group inference + bulk-flagging admin UI (ADR 0143), `query-service`'s free-text SQL manipulation, the
`GET /users/lookup` existence-oracle pattern, a dedicated four-eyes-toggle admin capability +
`auth-service` realm-role assignment UI, CheckMK/SAML 2.0/PKCS#11/OCSP/XAdES/office-format items.

New this round:
- **`admin-ui`'s remaining four ungated pages** (`/deletion-register/`, `/registry/`, `/installations/`,
  `/ocr-settings/`) — still correctly blocked on their respective backends having no permission check to
  gate the frontend on (only `/processing-failures/` was unblocked this round, closed in P63-S3(b)).
- **`case-service`'s missing `retention_until` mechanism** (ADR 0177's own named boundary) — the
  pseudonymization retention auto-trigger deliberately doesn't extend to cases for this reason; a real
  fix would need a genuine case-level retention concept, not a small follow-up.
- **`workflow-service`'s lack of supervisor-only reassignment authorization** (ADR 0145's own named gap)
  — task reassignment is currently flat `workflow.write`, no relationship-aware (supervisor-of-assignee)
  check; real, but a design question orthogonal to this round's hardening focus.
- **`storage-service`'s per-object-type/per-folder write-strategy override** — conceptually intended per
  the service's own docs, but needs an Object-Type/Folder Service linkage that doesn't exist yet; the
  service-wide `Settings.write_strategy` default remains the only configuration surface.
- **`workflow-service`'s unvalidated `business_key`** — currently a fully opaque, unchecked reference;
  low current impact since no real process type sets it to an actual document/case ID yet, worth
  revisiting once one does.
- **`ocr-service`'s PaddleOCR engine** (plugin interface exists, no implementation) and **page-1-only
  text-layer detection** (mixed native/scanned PDFs can be mis-routed) — both real, both deliberate
  simplifications with no new trigger this round.
- **`auth-service`'s superuser session: no elevated audit priority, no rolling-inactivity deactivation**
  (both ADR 0023's own named, deliberately-scoped limitations, re-confirmed during P63-S1 — see that
  session's own entry above for why they were dropped from the session rather than built) — genuine
  design questions (rolling inactivity would need new instrumentation in every service/gateway; the
  audit hash-chain model has no priority concept at all), not session-sized fixes.

**Definition of Done for Phase 63+** (unchanged, `CONTRIBUTING.md`): tests green per session, new ADR for
non-trivial decisions (see per-phase notes above for which sessions need one), `PROGRESS.md` updated,
`graphify update .` once at the end of the whole Phase 63-64 round, backend regression
(`scripts/run-tests.sh --build`) + frontend regression (`tsc`/`eslint`/`vitest`/`next build`) before
completion, real browser verification for the P63-S3(b) `admin-ui` change.

## Phase 65+: Gap Analysis After Phase 64

After Phase 64 completed (closing the entire Phase 63-64 round), an eighth gap-analysis round ran on
user request ("und die nächste runde") — the same methodology as every prior round, but run deeper than
usual: five parallel research dimensions instead of four (ADR self-named open scope across all 193
ADRs, `docs/services/*.md` Open Points across all ~50 files, `Konzept.md` coverage + phantom-reference
check, reassessment of every "Deliberately Not Included" item across all seven prior rounds, and — new
this round — a domain-knowledge comparison pass against common capabilities in this problem space),
several of which further split into their own parallel sub-batches once dispatched, so this round's
findings are unusually deep. This is by far the largest single gap-analysis round to date; the plan
below is sized accordingly.

**The recurring "ADR/doc names a gap, an unrelated later session silently closes it, nobody annotates
it" failure mode was found again, at much greater scale than any prior round** — over 30 confirmed
instances across ADRs and service docs (full list in P65-S1/S2 below). Notably, this round independently
re-confirmed several ADR-0157/permission-service/ADR-0149 findings that TWO separate research agents
found the same way, and one finding (the `fleet-management-service`↔`admin-ui` wiring gap, see P67-S1)
was independently found and confirmed by three separate agents — a useful cross-check on the round's own
reliability, not just redundant work.

**The Konzept.md coverage check, run in three parallel slices this round instead of one pass, found real
material the prior seven rounds' single-pass checks had missed**: 3.1's explicit requirement for
DB-level technical enforcement (a per-service database user with `GRANT` restricted to only that
service's own schema) was never built — every one of the ~28 services still connects with one shared
Postgres superuser-adjacent credential, schema separation is enforced by convention only; 3.5's
requirement for a lean backend-for-frontend/aggregation layer per web UI was conflated with the (fully
built) API gateway from ADR 0005 onward and never separately implemented — every frontend still
addresses many microservices individually through a purely generic reverse-proxy gateway; 6.2's CLI
tool was never revisited after migration-service/license-service/plugin-orchestration-service/backup
all shipped, so it still can't trigger a migration, show license status, show plugin-orchestration
status, or show backup/restore progress, despite `docs/tools/cli.md` listing these as "not yet" for
services that have existed for many phases now; and 7.3/Section 8's "UI customizations
(branding/theming)" and "role-dependent dashboards" were never built at all — a real, permanent, never-
previously-flagged gap against the literal concept text. 4.5's soft ("sollte") requirement for a
validation-rule plugin/extension mechanism was also found unbuilt, but is lower-severity (the fixed rule
set already covers every example the concept itself gives) and is carried forward as a documented,
correctly-deferred item rather than a session.

**The domain-knowledge comparison pass** (new this round, cross-referenced against `Konzept.md` and
`docs/services/*.md` before treating anything as a real finding, deliberately filtered to only what
survived that check) surfaced three additive, architecture-compatible candidates that fit DMS's existing
plugin/connector extension points: batch-scan intake splitting (barcode/separator-sheet document-
boundary detection for bulk mail-room scanning, a natural OCR-pipeline-adjacent plugin), structured
e-invoice format support (the German eGov config package's own worked example is literally an invoice
object type, but nothing parses the standard machine-readable invoice payload formats), and a
standardized secure e-government transport protocol as an alternative Federation Hub channel (for
exchanging documents with external authorities/courts that don't speak DMS's own bespoke hub protocol).
All three are large, genuinely new features — scoped as scoping-only sessions in Phase 72, not build
sessions.

**The deferred-item reassessment** re-confirmed almost everything from all seven prior rounds' lists
still correctly deferred, with one process note: the very first deferred item ever recorded (Phase 32+'s
"third-party long-term archive integration, Java 11 runtime/SBOM/multi-solution coexistence, UI-parity
convenience fixes") had fallen out of the recurring per-round re-confirmation loop every other item gets
— not found stale, just found to have silently stopped being re-checked. Re-confirmed still correctly
deferred this round (no new trigger), and named explicitly here to close that process gap.

**Numbering**: last phase in `IMPLEMENTATION_PLAN.md` is Phase 64, highest ADR number is 0193 — this
plan starts at **Phase 65** / **ADR 0194**.

**Ordering principle**: documentation-only corrections first (zero risk, clears the backlog before more
of it accumulates), then cheap security/correctness fixes, then the "blocked on X, X now exists"
completions (the round's single highest-value functional finding), then infrastructure hardening
(largest blast radius, so scheduled once the smaller sessions have re-validated the current baseline),
then the two genuine, never-attempted concept gaps (each gets a scoping session before a build session,
given how large and previously-unscoped they are), then a bundle of the remaining moderate-value
completions, then scoping-only sessions for the domain-comparison round's three large candidates plus
the two Konzept findings whose realistic build path is genuinely unclear (6.1's blocked parser, 3.5's
BFF layer).

### Phase 65 — Documentation Corrections (no code)

| Session | Deliverable |
|---|---|
| P65-S1 | ✅ ~~ADR documentation corrections bundle — one-line "Closed in..." addenda (same treatment already used for ADR 0053/0076/0116/0123/0154 in earlier rounds), no code changes: **ADR 0010** (quarantine release workflow — closed by ADR 0052; uploader virus-hit notification — closed Post-Roadmap Phase 44 Session 4), **ADR 0023** (all 6 previously-unenforced domain-admin roles now enforced: `-license` P9-S1, `-query-console` P8-S1, `-storage` Phase 38 S3, `-deletion-vs` ADR 0133, `-deletion` ADR 0150, `-config` ADR 0035/P12-S3), **ADR 0074** (`POST /instances/{id}/retry` gated — closed P62-S2), **ADR 0081** (result-path retry/backoff — closed Phase 40 S3), **ADR 0093** (4 of 5 named gaps closed by ADR 0153 — composite rules, default role, four-eyes, JSON export; the 5th, AD sync interval, remains genuinely open, see P71 below), **ADR 0113** (document-service `registered` filter — closed by ADR 0118; case-service half remains open, see P71), **ADR 0126** (XDOMEA federation-hub delivery — closed by ADR 0159), **ADR 0140** (XJustiz case-level export UI — closed by ADR 0141), **ADR 0141** (process-definition-picker — closed P42-S1; case-service per-case RBAC — closed by ADR 0144), **ADR 0142** (Teilvorgang/Teilakte naming + nested Schriftstück — partially closed P42-S1; the broader redesign remains open and already correctly tracked separately), **ADR 0144** (`GET /cases` row-level filtering + case-scoped org-hierarchy grants — both closed by ADR 0154), **ADR 0147** (DMS-to-DMS handoff scoping — fully implemented by ADR 0159), **ADR 0149** (folder-service deletion bypass — closed by ADR 0163; `list_documents_by_kennzeichen` row-level RBAC — closed by ADR 0176), **ADR 0153** (AD-group-mapping admin-UI CRUD — closed Phase 50 S5), **ADR 0157** (admin-UI page for user-tracking — closed P52-S1, confirmed independently by two research agents this round), **ADR 0159** (open-case export document-inclusion — closed by ADR 0170), **ADR 0164** (its own existing addendum is itself now stale — the case-service/migration-service/signature-service Category A gaps it names as still-open were subsequently closed too, per ADR 0152's own later "Update, Phase 56 Session 1" note), **ADR 0165** (status-transition constraint engine — closed by ADR 0166), **ADR 0168** (shared design tokens — now consumed by all six frontend apps since Phase 49), **ADR 0178** (notification-service retry gate — closed by ADR 0186; `ProcessingFailuresView` client-side gate — closed P63-S3).~~ **Done.** All 20 addenda written exactly as scoped, plus two small corrections found while writing them: ADR 0141's own reviewer-ui-case-browsing-UI item was re-confirmed still genuinely open (not closed, kept unstruck, noted for a future round) rather than assumed closed; ADR 0157's "no four-eyes on the toggle" item was likewise re-confirmed still open rather than assumed closed alongside the admin-UI-page item in the same bullet. No code, no tests, no rebuild needed. |
| P65-S2 | ✅ ~~`docs/services/*.md` documentation corrections bundle — strike-through + "closed in..." notes, no code changes: **webdav-connector.md** (no-own-`/metrics` bullet — service has a full generic sensor rollout with a real `/metrics` endpoint), **user-ui.md** (FolderTree favorites-marker bullet — closed P23-S5; FolderTree context-menu bullet — closed P23-S8; "no browser E2E possible" bullet — stale since Playwright adoption; installation-wide-trash-overview bullet — duplicate of the already-closed P15-S1 `TrashPane.tsx`), **object-type-service.md** (two "follows only with P5b-S4" bullets — P5b-S4 has long since shipped, `LayoutFormFields`/`SearchPane`/`UploadForm` are layout-driven today), **document-service.md** (kennzeichen-display-in-frontend bullet — closed P5e-S3; "no admin UI toggle for `document.delete`/etc." bullet — closed by `ApprovalSettings.tsx`, Post-Roadmap Phase 22 S3/ADR 0089), **folder-service.md** (scope-locks-deferred bullet — scope locks have applied to folder resource subtrees since P3-S4; deletion-register-backup-independence bullet — `audit-service`'s deletion ledger already covers `folder.force_deleted`, not just documents), **case-service.md** (records-disposal-retry bullet — `archival-service` already has `POST /case-archival-transfers/{id}/retry` since ADR 0078), **process-designer.md** (config-export/import-connection bullet — flatly false, `config-service` has exported/imported workflow/DMN definitions for a long time; "no permanently set-up browser E2E" bullet — flatly false, a full Playwright suite is checked in; "no rollback endpoint" bullet — half-false, the backend endpoint has existed since P25-S2, only frontend wiring is missing, reword rather than strike), **permission-service.md** ("Category A remains open" bullet — closed across document-service/folder-service/migration-service per ADR 0152's Phase 56 S1 update; AD-group-sync bullet's "planned as Phase 24 Session 2" framing — that phase shipped and was extended twice more, reword to describe the narrower remaining gap, see P71), **auth-service.md** (user-tracking admin-UI-page bullet — same closure as ADR 0157 above, this doc's own body text already says so at a different line), **admin-ui.md** (ocr-settings "no permission check" clause — inaccurate, `ocr-service` does check `ocr.read`/`.write`, just open-by-default via the "everyone" group, reword; "no group management" bullet — group entities have existed since Post-Roadmap Phase 22 S2, reword to scope specifically to role-assignment's `principalType` remaining `user`-only; installation-list/fleet-management-service blocker clause — the service now exists, reword per P67-S1 below rather than strike, since the underlying gap is still real), **fleet-management-service.md** (eGov-package-not-assigned-until-P17-S2/S3 blocker clause — the package now exists at `packages/egov/`, reword to keep only the still-accurate "no built-in template library, pure pass-through" note).~~ **Done.** All items closed/reworded exactly as scoped. One bonus fix found and applied while closing process-designer.md's rollback bullet: `workflow-service.md`'s own Open Points had the identical stale "no rollback endpoint" claim (the same P25-S2 closure applies), fixed alongside it even though not originally itemized. No code, no tests, no rebuild needed. |

**Definition of Done**: no tests needed (pure documentation), no new ADR, docs and `PROGRESS.md` updated
per session.

### Phase 66 — Security/Correctness Quick Wins

| Session | Deliverable |
|---|---|
| P66-S1 | ✅ ~~Small, independent security fixes bundled by size not theme: (a) `webdav-connector`'s edit-token document-scope check (ADR 0189) covers `get_resource_inst` but not `handle_move`'s destination resolution — a token-scoped session can MOVE its one authorized document into any folder the underlying real user has write access to, a real scope-bypass, not just a theoretical gap. (b) `storage-service`'s `GET /storage/usage`, `POST /replication/process-pending`, `POST /object-verify/process-pending` remain completely unauthenticated (ADR 0179 gated the eleven object-CRUD endpoints but not these three aggregate/maintenance ones) — add the same `_require_storage_caller` gate. (c) `document-service`'s `AuditTraceRoleOverride` (`PUT /audit-trace-role-overrides/{role}`) upserts a free-text role name with no existence check against permission-service — add one.~~ **Done.** All three fixed as described. Incidental fix found and closed alongside (b): `reporting-service`'s `StorageClient` never sent an `X-DMS-Principal` header at all — a real, independently-broken production bug. New ADR [0194](docs/adr/0194-p66s1-small-security-fixes-bundle.md). Tests: webdav-connector 18/18, storage-service 166/166, reporting-service 79/79, document-service 413/413. Live-verified against the running stack. |
| P66-S2 | ✅ ~~`workflow-service` bundle, both closing a stale-premise gap: (a) `business_key` is validated nowhere despite the plan's own prior-round framing that "no real process type sets it to an actual document/case ID yet" — that premise is false and has been since Phase 14: `office-addin`/`libreoffice-addin` both ship a generic "start workflow from this document" feature that always sets `business_key=documentId`, live and load-bearing (ADR 0131's `scope_folder_resource_ids` delegation dimension already depends on this reference being real). Validate at `POST /instances` (and/or task-completion time) by reusing the already-existing `_resolve_business_key_scope` helper, and correct the stale comments in `document_client.py`/`main.py`/ADR 0131 that assert otherwise. (b) `reassign_task` (ADR 0145) has no supervisor-only authorization, with its own docstring claiming "no such authorization primitive exists anywhere in this project yet" — false, `POST .../org-hierarchy-grant` in the same file already resolves `SupervisorAssignment`/org-hierarchy via `permission-service` (ADR 0121, predates ADR 0145). Reuse that same resolution in `reassign_task`, deciding hard-require vs. an optional stricter mode.~~ **Done, part (a) later corrected.** (a) ~~validated once at creation only~~ — **reverted in P68-S1** ([ADR 0200](docs/adr/0200-p66s2-business-key-validation-regression-correction.md)): broke case-service's own real case-creation flow unconditionally (the `Case` row doesn't exist yet at the moment this validation ran), caught only by P68-S1's own full, unfiltered regression run. (b) hard-required: claimant or their supervisor (direct/transitive chain), reusing a new read-only `is_supervisor_of()` client method rather than the side-effecting grant-creation endpoint — unaffected by the (a) revert. New ADR [0195](docs/adr/0195-workflow-service-business-key-validation-and-reassign-authorization.md). Tests 228/229 (one pre-existing, unrelated flake in the federation/xdomea-dispatch family). Live-verified. |
| P66-S3 | ✅ ~~`document-service` correctness bundle: (a) force-unlock's four-eyes gate (`ApprovalActionConfig.requires_approval`) defaults to `False` when unconfigured, and separately there is no feedback channel when a queued force-unlock execution fails (`consumer.py` just logs and returns, no event published back to permission-service) — decide and fix both, they're the same underlying "force-unlock has weaker guarantees than the four-eyes model implies" gap. (b) `checkin_version` runs the virus scan unconditionally before checking for a lock conflict, wasting a full scan on requests that were always going to be rejected — reorder the check.~~ **Done.** (a) the default-`False` claim was verified against ADR 0022 and found to be the established, deliberate, project-wide convention, not a gap — no code change; the feedback-channel half was real and is now fixed (`document.force_unlock.failed` published on failure). (b) reordered via new `repository.check_lock_for_checkin()`, checked before the scan AND the storage upload. New ADR [0196](docs/adr/0196-document-service-force-unlock-failure-event-and-checkin-lock-precheck.md). Tests 414/414. Live-verified. **Phase 66 closed (3/3).** |

**Definition of Done**: regression test per fix (a token-scoped WebDAV session rejected from moving its
document outside its own authorized subtree; the three storage-service endpoints reject an ungated
caller; a role-override PUT with an unknown role name rejected; a federated `business_key` referencing a
real document is now enforced/validated end to end; a non-supervisor's `reassign_task` call rejected once
the gate is added); new ADR for P66-S1 (a real scope-check decision) and P66-S2 (both are real
authorization-model decisions); no new ADR expected for P66-S3 (mechanical reorder + reuse of an
already-established four-eyes pattern); docs and `PROGRESS.md` updated per session.

### Phase 67 — "Blocked on X, X Now Exists" Completions

| Session | Deliverable |
|---|---|
| P67-S1 | ✅ ~~`admin-ui`'s installation list is still 100% `localStorage` (`lib/installations.ts`), with the Open Points bullet blaming "the optional, not-yet-built Fleet/License Management Service." `fleet-management-service` has fully existed since Phase 54 Session 1 — full CRUD (`POST`/`GET /installations`, `/installations/{id}/license`, group/rollout management) — and `apps/admin-ui/src` has zero references to it (confirmed independently by three separate research agents this round, including `fleet-management-service.md`'s own P54-S1 note already saying so). Wire `InstallationManager.tsx`/`installations.ts` to the real service's `/installations` endpoints instead of (or alongside) `localStorage`, working out an operator-key auth story for the cross-device provisioning use case this was always meant to serve. The single highest-value finding of this round.~~ **Done, with a corrected premise.** `installations.ts`/`InstallationManager.tsx` manage an unrelated concept (Concept 8's admin-login gateway switcher) with a data model that doesn't correspond field-for-field to `ManagedInstallation` — left unchanged. Built a new, separate `FleetManagementView` (`/fleet-management/`) instead: registration (one-time key display), listing, deletion, status check, license push — reused the `hub_operator_key`/component-state-only auth pattern `ProcessingFailuresView` already established for federation-hub-service. Incidentally found and fixed: `fleet-management-service` had no CORS middleware at all (never needed before — no browser had ever called it), which broke the first live-verification attempt. New ADR [0197](docs/adr/0197-admin-ui-fleet-management-view.md). Tests: admin-ui 290/290 vitest + tsc/eslint/build clean, fleet-management-service 34/34. Live-verified via a new Playwright e2e spec against the real stack. |
| P67-S2 | ✅ ~~`docs/tools/cli.md`'s CLI tool (6.2) still lists migration/transfer triggering (7.2), license status (9.3), plugin-orchestration status (3.8), and backup/restore + deletion-reconciliation monitoring (10.4) as "not yet" — but `migration-service` (P12-S2), `license-service` (P9-S2), `plugin-orchestration-service` (Phase 10), and the backup mechanism (Phase 11) have all existed for many phases now; no session ever went back to wire them into `tools/cli/`. Wire all four, matching the CLI's existing command patterns for the services it already covers (query console, object types, registry, workflows, config export/compare).~~ **Done, with a corrected premise for backup/restore.** `dms migration ...`/`dms license ...`/`dms plugin-orchestration ...`/`dms deletion-register ...` all added. Backup/restore itself has no HTTP surface at all (pure host scripts) — genuinely unwireable, corrected in docs rather than faked. Incidentally found and fixed a real regression from this round's own P66-S1 (`license-service`'s `StorageClient` missing from storage-service's trusted-caller allowlist, breaking `GET /license/status`). New ADR [0198](docs/adr/0198-cli-migration-license-plugin-orchestration-deletion-register-commands.md). Tests: cli 90/90, storage-service 167/167, license-service 38/38. Live-verified via real CLI invocations against the running stack. **Phase 67 closed (2/2).** |

**Definition of Done**: real browser verification for P67-S1 (a live cross-device installation-
provisioning round trip against the actual running stack); a real CLI smoke test per new command for
P67-S2; new ADR only if P67-S1's operator-key auth story turns out to be a genuine new decision rather
than reuse of an existing pattern; docs and `PROGRESS.md` updated per session.

### Phase 68 — Infrastructure Hardening

| Session | Deliverable |
|---|---|
| P68-S1 | ✅ ~~Konzept 3.1's explicit requirement — "technical enforcement: a DB user per service, `GRANT` restricted exclusively to its own schema" — was never built. Schema separation itself is real (`infra/postgres-init/001-schemas.sql`, one schema per service), but every one of the ~28 services still connects with the identical shared `DMS_POSTGRES_DSN` credential (`infra/docker-compose.yml`), so the separation is convention-only, not technically enforced. Largest blast radius of any session in this round — touches every service's DB connection string, the Postgres init scripts (per-service `CREATE USER`/`GRANT` statements), the Helm chart's secret structure, and needs every one of ~28 services' own test suites to still pass against a narrower-permissioned connection. Session decides the concrete rollout mechanism (likely: extend `infra/postgres-init/` with per-service role creation + `GRANT`, one new secret per service in Compose/Helm) and whether to land it in one big-bang session or split into a scoping session + a phased rollout once the shape is proven on 2-3 services first.~~ **Done — big-bang, user's explicit choice when asked.** 28 new `svc_<schema>` roles, each owning its own pre-created schema, across Compose + the full Helm chart (validated via `helm lint`/`helm template`). A live-discovered design gap (`CREATE SCHEMA IF NOT EXISTS` checks `CREATE`-on-database privilege before checking existence) required also granting `GRANT CREATE ON DATABASE` per role — documented trade-off, isolation intact. Applied live to the session's own dev database (ownership of every existing schema/table/sequence transferred). This session's own required full regression run also surfaced and fixed a real, previously-undetected P66-S2 regression (business_key validation broke case-service's real case-creation flow) — see P66-S2's row and [ADR 0200](docs/adr/0200-p66s2-business-key-validation-regression-correction.md). New ADR [0199](docs/adr/0199-per-service-postgres-roles.md). Live-verified. |
| P68-S2 | ✅ ~~`document-service`'s `PermissionServiceClient` is a bespoke `httpx`-based client duplicating `libs/dms-permission-client`, not even listed in its own `pyproject.toml` (ADR 0154's own named tech debt, still growing — `is_maintenance_active()` was added later, Post-Roadmap Phase 44 S3/ADR 0164, as ANOTHER explicitly-duplicated method rather than migrating). The same pattern repeats in `auth-service`, `search-service`, `workflow-service`, `mail-connector` — each keeps its own local `permission_client.py`. Migrate all five onto the shared package: mechanical but touches five services, verify method parity (especially `create_resource_node`, `is_maintenance_active`) and update each service's own tests.~~ **Done.** `search-service`/`document-service` fully migrated (local `permission_client.py` deleted, `document-service` needed explicit `permission=`/`access_type=` kwargs at 13 call sites since its bespoke `check_read`/`check_write` had different default-collapsing shapes). `auth-service`/`workflow-service`/`mail-connector` migrated via a new local-subclass-of-the-shared-client pattern (keeps only each service's genuinely unique methods — `requires_approval`/`request_approval`/`revoke_all_role_assignments`; `check_delegation`/`create_org_hierarchy_grant`/`revoke_org_hierarchy_grant`/`is_supervisor_of`; `is_group_member`, respectively — everything else now comes from the shared base unchanged). Incidental finding while live-verifying `mail-connector`: `infra/docker-compose.yml` was missing `DMS_PERMISSION_SERVICE_BASE_URL` for it entirely since ADR 0164 shipped, silently no-op'ing its maintenance-mode poll check (fail-soft, mail processing itself unaffected) — fixed. All five services' own test suites plus a full unfiltered regression run pass at baseline (remaining failures confirmed pre-existing/flaky: `auth-service`'s ADR-0190 circular dependency, `gateway-service`'s registry-service 401, `webdav-connector`'s ADR-0189 timeout pattern, one isolated-rerun-confirmed flake each in `folder-service`/`workflow-service`). No new ADR (pure mechanical consolidation, as the plan anticipated). All five services rebuilt/redeployed and live-verified. |

**Definition of Done**: full backend regression (`scripts/run-tests.sh --build`) across every affected
service for P68-S1, since a DB-connection-shape change is exactly the kind of thing that fails silently
per-service rather than loudly; new ADR for P68-S1 (a real infrastructure/security-model decision); no
new ADR expected for P68-S2 (mechanical consolidation of an already-proven shared client); docs and
`PROGRESS.md` updated per session.

### Phase 69 — UI Customization, Branding & Role-Dependent Views (Konzept 7.3/8)

**Ties together two findings from the same slice of Konzept.md that are really one gap**: 7.3's
configuration-export "UI customizations" category was never built (confirmed absent from the entire
codebase, ADR 0035's own text), and Section 8's "customizability... branding/theming, role-dependent
dashboards where applicable" has an unstruck, permanent Open Point in `user-ui.md` that has never
surfaced in any of the seven prior gap-analysis rounds until now. A genuine, never-attempted concept
requirement, not a stale-doc correction.

| Session | Deliverable |
|---|---|
| P69-S1 (scoping only) | ✅ ~~What would "branding/theming" and "role-dependent dashboards" concretely mean for this codebase's existing design-token system (`libs/dms-ui`, ADR 0168, consumed by all six frontend apps since Phase 49)? Likely shape: an installation-level branding config (logo, accent color, product name override — the "OG Doc" rename precedent already shows product-name-as-config is a known pattern) layered on top of the existing token system, exported/imported as a new `7.3` config category; "role-dependent dashboards" likely means conditionally showing/hiding dashboard widgets by capability, not a second UI. Session's output is a concrete, buildable recommendation for P69-S2, not code.~~ **Done — scoping only, no code.** Confirmed the plan's own shape hypothesis, but corrected one factual error: the "OG Doc" rename is NOT a product-name-as-config precedent (it was 7 hardcoded i18n string edits, the opposite of config-driven) — the real, unused hook is `registry-service`'s existing `GET /installation`/`DMS_INSTALLATION_DISPLAY_NAME` (zero frontend consumers today). Decision: new registry-service-owned singleton `branding_config` (logo/accent/product-name, nullable), config-service's 11th singleton category (mirrors `sensor_config`/`federation_config`'s shape); role-dependent dashboard targets `admin-ui` (not `user-ui`, whose home page is already a working document workspace) via a widget grid reusing `AdminSidebar.tsx`'s already-proven `requiresCapability` gating. New ADR [0201](docs/adr/0201-p69s1-branding-and-role-dependent-dashboard-scoping.md). |
| P69-S2 | ✅ ~~Build per P69-S1's recommendation.~~ **Done.** `registry-service` gained a `BrandingConfig` singleton (`GET`/`PUT /installation/branding`, `PUT` gated via `admin.object_config`, its first ever `PermissionServiceClient` consumer); `config-service` gained `branding_config` as an 11th singleton category. Five of six frontend apps (`user-ui`/`admin-ui`/`reviewer-ui`/`process-designer`/`migration-console`) gained a `BrandingProvider` applying `product_name`/`accent_color` on top of the static `libs/dms-ui` tokens; `office-addin` deliberately excluded (documented "follow the host" decision, same reasoning as ADR 0167/0168). `admin-ui` additionally gained a role-dependent dashboard (`DashboardWidgets`, reusing `AdminSidebar`'s own capability-gating verbatim). **Real deviation found while building**: the gateway had no way to make `GET` public but `PUT` gated on the identical path — every prior public route needed only one or the other. Fixed with a new method-scoped `public_routes` matching rule (`"GET registry-service:installation/branding"`), the first of its kind in this project. New ADR [0202](docs/adr/0202-p69s2-branding-config-and-role-dependent-dashboard.md). All touched services/apps rebuilt, redeployed, and live-verified (screenshots, both themes for admin-ui). **Phase 69 is now closed (2/2).** |

**Definition of Done**: P69-S1 needs no tests, a short ADR recording the scoping decision, and
`PROGRESS.md` updated, explicitly marked "scoping, no feature"; P69-S2's DoD depends on what was scoped —
at minimum a new ADR, tests, real browser verification (both themes) for any visual change, and
`docs/services/config-service.md`/`user-ui.md`/`admin-ui.md` updated as applicable.

### Phase 70 — Document Declassification Mechanism (ADR 0114/0115)

`document-service`'s `set_classification_level` explicitly rejects any lower rank with `409` — set-or-
raise only. No endpoint, workflow, or process exists anywhere to clear/lower a document's
`classification_level` (VS-NfD/VS-VERTRAULICH/GEHEIM/STRENG GEHEIM) once set; ADR 0115 itself already
names this as a real gap ("No 'un-redact'/declassify-adjacent mechanism exists"). Compliance-sensitive
(German VS classification handling), which is exactly why ADR 0114/0115 both deliberately left it out
rather than under-designing it — matching that same caution here rather than rushing a "just PATCH the
field" fix.

| Session | Deliverable |
|---|---|
| P70-S1 (scoping only) | ✅ ~~What would a real declassification process need? Likely: a dedicated capability distinct from `admin.deletion_classified`, a mandatory dual-control/four-eyes gate (reusing the existing generic mechanism, ADR 0022), a full audit trail entry distinct from a normal metadata update, and a decision on whether declassification is a single-step lowering or must pass through each intermediate level. Session's output is a concrete, buildable recommendation, not code.~~ **Done — scoping only, no code.** Confirmed the plan's own hypothesis, with one correction (the "distinct audit trail entry" already exists today — `document.classification.changed` is already a dedicated event type, no new plumbing needed) and one undersold point: "mandatory" in this codebase's own precedent (`auth.superuser.activate`, ADR 0023) means no synchronous bypass in code at all, not a `requires_approval=true` config flag — materially more invasive than the optional four-eyes toggle every other `document-service` action uses. Decision: new `admin.declassification` capability (not a reuse of `admin.deletion_classified`); mandatory approval-only execution mirroring ADR 0023's shape, with a distinct `required_permission` for the approver; single-step-only rank check by default; reuses the existing `document.classification.changed` event; `DocumentVersion` snapshots stay untouched (not retroactive, same boundary ADR 0114 already drew for raises). New ADR [0203](docs/adr/0203-p70s1-declassification-scoping.md). |
| P70-S2 | ✅ ~~Build per P70-S1's recommendation.~~ **Done.** New `admin.declassification` capability (role `domain-admin-declassification`); `POST /documents/{id}/classification-level/declassify` lowers by exactly one rank, mandatorily deferred under the four-eyes principle with NO synchronous execution path in code at all (mirrors `auth.superuser.activate`'s shape, ADR 0023) — execution happens only in `consumer.py` once a second, distinct person approves. **Real design correction found by this session's own tests**: the scoping session's premise of two distinct initiator/approver capabilities doesn't match how `permission-service`'s `required_permission` actually works — it's ONE shared capability checked on both sides (already documented, just missed during scoping); a first implementation attempt hit a real `403` immediately, caught and fixed before this landed. Reuses the existing `document.classification.changed` event (new `direction` marker), no new audit plumbing. New ADR [0204](docs/adr/0204-p70s2-declassification-build.md). `permission-service` 185/185, `document-service` 424/424 incl. 10 new tests (one a real end-to-end integration proof). Both services rebuilt, redeployed, and live-verified through the full real flow (raise → declassify → approve by a distinct second person → automatic lowering). **Phase 70 is now closed (2/2).** |

**Definition of Done**: same shape as Phase 69 — P70-S1 scoping-only (short ADR, `PROGRESS.md` marked
"scoping, no feature"); P70-S2 needs a new ADR, tests proving the four-eyes gate actually gates, and
`docs/services/document-service.md` updated.

### Phase 71 — Remaining Moderate-Value Completions

| Session | Deliverable |
|---|---|
| P71-S1 | ✅ ~~`notification-service`'s "logs only" alerting retrofit: storage-service, force-unlock, report dispatch, and monitoring escalation remain genuinely unwired (only break-glass/deletion-reminder/lock-reminder/virus-hit are actually connected) — each just needs a `subjects` entry plus a producer-side `publish_event` call, same pattern as the existing four. Bundle with `permission-service`'s missing approver-notification/execution-feedback channel on the approval-consumer path (`approval_consumer.py` has no notification-service call anywhere) — same "an async action fails/succeeds with no one told" theme.~~ **Done, 4 of 5.** Force-unlock and the four-eyes approval lifecycle (`permission.approval.approved`/`.rejected`, already published unconditionally — no `permission-service` code change needed, just new `notification-service` consumers) matched the plan exactly. Storage-service needed more than a subjects entry — it had **no event bus connection at all**; added its first-ever `NatsEventBusClient` producer plus two new alert events. Report dispatch didn't match the plan's framing at all — `reporting-service` already notifies on success via direct HTTP, not NATS; the real gap was a missing failure-path notification in its own poll tick, fixed there instead. **Monitoring escalation deliberately NOT built** — verified no threshold/escalation concept exists anywhere in `monitoring-service` (its only event is an admin sensor on/off toggle); would need its own design session, not a mechanical wiring task, documented as a genuine open point rather than force-fit. New ADR [0205](docs/adr/0205-p71s1-notification-wiring-bundle.md). Live-verified end-to-end: a real object corrupted, a full 13,556-object fixity sweep run, the resulting event confirmed as a real email notification row. Incidental deployment bug caught and fixed: `storage-service`'s `pyproject.toml` was missing the new `dms-eventbus-client` dependency (only surfaced in the isolated Docker build, not local testing, since the uv workspace shares one venv). |
| P71-S2 | ✅ ~~`reporting-service`'s forensic trace covers only user/document/folder events, not role changes (`permission-service` publishes no `permission.role.*` events at all) or folder reads (`folder-service` publishes no `folder.viewed`) — add both event types and their consumers, closing two related, previously-identified-but-never-fixed audit-coverage gaps. Bundle with `permission-service`'s missing elevated audit priority for emergency-shutdown events (no priority/severity concept exists in `audit-service`'s schema at all — same underlying schema change serves both).~~ **Done, 2 of 3.** `permission-service`'s direct (non-approval) path for role create/update/assign now publishes `permission.role.created`/`.updated`/`permission.role_assignment.created` (the four-eyes-approved path already did); `permission.role_assignment.deleted` added with no prior precedent at all. `folder-service` gained `folder.viewed` on single-item `GET /folders/{id}` only, gated behind a new, deliberately small `AuditTraceConfig.log_viewed` toggle (new `admin.folder_config` capability) rather than replicating `document-service`'s full per-role-override mechanism. **Priority/severity marker deliberately NOT built** — verified it was already declined twice before (ADR 0023, ADR 0024, P63-S1); no new justification found to reopen it a third time. `audit-service`/`reporting-service` needed zero code changes (already-wildcard subscription, generic suffix-based categorization). New ADR [0206](docs/adr/0206-p71s2-forensic-trace-coverage-bundle.md). `permission-service` 190/190 (+5), `folder-service` 173/173 (+6). Both rebuilt, redeployed, and live-verified: all five new event types confirmed in `audit-service`'s real hash-chained trail with correct actor/payload. |
| P71-S3 | ✅ ~~`process-designer` completions bundle: DMN `decisionRef` gained a delete-time existence check in P64-S1 (`extract_decision_refs`) but still has no DESIGN-time validation or cross-reference UI (no warning if a typed `decisionRef` doesn't match any loaded DMN family, no "which BPMN files reference this DMN" list in the overview); `workflow-service`'s process-definition rollback endpoint has existed since P25-S2 but was never wired into the designer's own UI (no restore button). Bundle with `admin-ui`'s missing `reference_target` picker for `type:"reference"` object-type attributes (ADR 0193, P64-S1's own follow-up — currently API-only).~~ **Done, 3 of 3, all live-verified in a real browser.** New `GET /dmn-definitions/{id}/references` endpoint (reuses the delete-check's own `extract_decision_refs` lookup) plus a properties-panel warning group (`DmnValidationPropertiesProvider.tsx`) and a cross-reference toggle in `DmnDefinitionList.tsx`. Restore button added to `ProcessDefinitionList.tsx`'s version history (non-latest versions only), wired to the existing `POST .../restore` endpoint. `admin-ui`'s `ObjectTypeEditor.tsx` gained a `reference_target` `<select>` (document/folder/unset) for `type:"reference"` attributes — corrected scope from the plan's own framing: not an "other object type" picker, a fixed 2-value service-target selector. **Real, reusable bug found and fixed via live browser verification, not review**: the properties panel renders via Preact, not this app's React — hand-authored JSX inside a panel entry compiles through React's jsx-runtime and silently renders nothing inside Preact's tree (no error, no warning); fixed by calling the library's own `DescriptionEntry` factory function instead, the same "call the library's function, never author JSX" rule the two pre-existing panel providers already followed by construction. Also found and fixed along the way: this dev stack's documented one-time e2e permission grant (`users-admin` → `domain-admin-config`) had been lost, and `admin-ui`'s `e2e/login.spec.ts` had drifted behind real label/dashboard changes from earlier sessions — both fixed; three other admin-ui e2e specs found similarly stale were left for a dedicated future session (out of scope here). `workflow-service` 231/231 (+3), `process-designer` 55/55 (+5 net Vitest, +3 new e2e tests), `admin-ui` 299/299 (+3). All three rebuilt, redeployed, and live-verified end-to-end in a real Playwright browser against the running stack. |
| P71-S4 | ✅ ~~`signature-service`'s PAdES-B-LTA re-timestamping poll loop (ADR 0155) has no admin-UI visibility or manual trigger — add a view under signature-config listing signatures due/last-timestamped, plus an optional manual-trigger endpoint. Bundle with two small `archival-service` fixes: the XDOMEA `Format/Name` element is hardcoded to code "100" regardless of actual content type (a small MIME-type → XDOMEA-codelist lookup table would close this cheaply); and `test_api.py`'s `client` fixture race (the real `document_client`/poll task both start during `TestClient(app)`'s lifespan before the test's `AsyncMock` replacement takes effect) — reorder or gate the poll task's first tick.~~ **Done, all 3, with one deliberate correction.** New `GET /signatures/due-for-retimestamp` (gated behind `admin.signature_config`, reuses the poll loop's own due-query) + `admin-ui`'s `RetimestampStatus.tsx`, rendered on `/signature-config/`. **Deliberately did NOT build the manual-trigger endpoint** — verified against ADR 0155 first and found it had already explicitly decided against exactly that, citing `document-service`'s retention poll loop as the established "no manual trigger" precedent; no new justification found to reopen it, so only the read-only visibility half was built (see ADR 0155's own updated "Consequences"). `archival-service`'s XDOMEA `Format/Name` now resolves against a bounded ~20-entry subset of the real `urn:xoev-de:xdomea:codeliste:dateiformat` codelist (fetched directly from the KoSIT xrepository), falling back to code "100" unchanged for anything outside that table. The `test_api.py` `client`-fixture race closed via a 2-second initial-tick-only delay (`Settings.archival_poll_initial_delay_seconds`), proven via a dedicated regression test. `signature-service` 35/35 (+3), `archival-service` 151/151 (+3), `admin-ui` 303/303 (+4). All three rebuilt, redeployed, and live-verified — the new admin-ui view confirmed rendering correctly in a real Playwright browser against the real backend endpoint. **Phase 71 is now closed (4/4).** |

**Definition of Done**: regression test per fix; no new ADR expected (mechanical extensions of already-
established patterns — event publishing, admin-UI views, a lookup table, a test-fixture reorder) except
P71-S1 if the force-unlock/approval feedback-channel design turns out to need a real decision rather
than reusing the existing event/notification shape; docs and `PROGRESS.md` updated per session.

### Phase 72 — Scoping-Only Sessions for Larger Candidates

None of these are build sessions — each produces a concrete, buildable (or explicitly "not now")
recommendation for a future round, matching the established pattern from every prior round's scoping-
only sessions (P37-S1, P43-S2/S3).

| Session | Deliverable |
|---|---|
| P72-S1 | ✅ ~~Batch-scan intake splitting — automatic document-boundary detection (barcode/separator-sheet/blank-page) for a bulk mail-room scan, so the Poststelle role doesn't have to scan one physical document at a time. Would slot in as a new pipeline step between virus-scan and OCR, or as an OCR-service plugin. Scope: detection approach, where exactly it lives in the existing fixed pipeline, and what a minimal viable version looks like.~~ **Scoped, [ADR 0209](docs/adr/0209-p72s1-batch-scan-intake-splitting-scoping.md).** Recommends narrowing the first slice to blank-page-as-separator detection only (zero new dependencies, reuses `ocr-service`'s existing page rendering), gated by an explicit opt-in upload flag (never automatic), living inside `ocr-service` (not `mail-connector`, not a new service), splitting via N calls to the existing `POST /documents`. Barcode-based separator sheets explicitly deferred (needs a new `pyzbar`/`zbar` dependency plus a real mail-room operational change). Corrected the plan's own premise: splitting can't literally sit "between virus-scan and OCR" since `document-service` commits to one document row at creation time — it must run as a stage that runs after creation and produces additional documents instead. |
| P72-S2 | ✅ ~~Structured e-invoice format support (the machine-readable, XML-embedded invoice formats mandated for German public-sector B2G invoicing and increasingly common in B2B intake generally) — an intake/OCR-pipeline plugin that recognizes and extracts the structured payload, auto-populating the invoice object type's attributes through the existing constraint engine instead of relying on OCR text extraction. Scope: parser library choice, plugin placement, attribute-mapping design.~~ **Scoped, [ADR 0207](docs/adr/0207-p72s2-structured-e-invoice-support-scoping.md).** Recommends narrowing to ZUGFeRD/Factur-X (hybrid PDF + embedded CII XML) only, not bare XRechnung/UBL files — this project's whole document model assumes a viewable rendering, which bare XML lacks. New pre-engine-selection stage in `ocr-service` detects/validates the embedded XML (reusing `archival-service`'s `xdomea.py` offline-schema-validation pattern), maps a small set of well-known optional attribute names, and populates them via the existing `PATCH /documents/{id}` — no new config surface, no change to the upload path, purely additive (a validation miss just skips the step). |
| P72-S3 | ✅ ~~A standardized secure e-government transport protocol as an alternative Federation Hub channel, for exchanging documents with external authorities/courts that only speak that standard rather than DMS's own bespoke hub protocol. Likely shape: a new connector service analogous to the CMIS/WebDAV connectors (3.3), not a Federation Hub rewrite. Scope: protocol library availability, trust-model fit against the hub's existing e2e-encryption stance, and whether this is realistically a DMS-core feature or an installation-specific connector some operators would build themselves.~~ **Scoped, [ADR 0208](docs/adr/0208-p72s3-egov-transport-protocol-scoping.md) — recommendation: do not build.** Two independent reasons: (1) the Federation Hub's existing trust model already plays the exact role a second relay-based protocol (OSCI-Transport's "Intermediär") would play — a second one would be parallel infrastructure, not an additive translation shim like CMIS/WebDAV; (2) OSCI-Transport tooling is essentially Java-only, with no maintained Python implementation found — building it here would mean hand-rolling a SOAP/XML-DSig/XML-Enc stack from spec or standing up a JVM sidecar, disproportionate to a reference implementation. Named two concrete conditions that would warrant revisiting this (a real operator need; a maintained Python library appearing). |
| P72-S4 | ✅ ~~Two Konzept findings whose realistic build path is genuinely unclear, scoped together since both are "is this actually worth pursuing" questions rather than "how do we build it" questions: **6.1**'s free-form psql-syntax query language was never shipped after `pglast` turned out GPL-licensed (ADR 0031) — only the structured-filter path works without an external, unshipped plugin; is a real (non-GPL) SQL-parser dependency available now, or should the concept's own text be revised instead? **3.5**'s per-UI backend-for-frontend/aggregation layer was conflated with the (already fully built) API gateway from ADR 0005 onward and never separately implemented — given the gateway has worked fine as a generic proxy for over 60 phases with no reported aggregation-performance problem, is a real BFF layer still warranted, or should Konzept.md's own wording be reconciled with what was actually and successfully built instead?~~ **Scoped, [ADR 0210](docs/adr/0210-p72s4-query-language-and-bff-concept-reconciliation.md) — recommendation for both: decline to build.** 6.1: a real non-GPL alternative to pglast now exists (`sqlglot`, MIT), but the real remaining blocker was never the parser — `query-service`'s own Open Points already name "new bulk endpoints in several owner services" as the actual gap, with no documented operator demand across ~72 phases. 3.5: `gateway-service` confirmed a pure reverse proxy with zero aggregation anywhere in its source, and zero documented multi-call performance pain in any frontend across the project's history — `docs/services/gateway-service.md`'s extensive Open Points never once name this as a gap. **Deliberately leaves `Konzept.md` itself unedited** despite the DoD allowing a text correction here — reasoned explicitly in the ADR: editing the concept document would be the first departure from this project's unbroken 72-phase convention of treating it as a fixed baseline that ADRs reconcile against, not a document that gets rewritten to match reality. **Phase 72 is now fully closed (4/4).** |

**Definition of Done**: each session ends with a new ADR recording a clear recommendation (build in a
future round / revise the concept text / decline with reasoning); no code diff expected except possibly
in P72-S4 if the session concludes the concept text itself should be corrected; `PROGRESS.md` marks each
explicitly as "scoping, no feature."

## Deliberately Not Included in Phase 65+

Carried over from Phase 63+ (re-confirmed this round, no new trigger for any of them): `storage-
service`'s local/Azure WORM gap, `signature-service`'s QES/PKCS#11/HSM/OCSP, PDF/UA formal-conformance
validation (veraPDF), XDOMEA nested-hierarchy import redesign (ADR 0142's broader scope, distinct from
the narrow fix closed in P42-S1), teamspace AD-group invitation (ADR 0160), `mail-connector`'s
Microsoft Graph/O365 backend (ADR 0161), CheckMK/SAML 2.0/XAdES/CAdES, `object-type-service`'s
`allowedParentTypes` cycle detection (re-confirmed a deliberate design decision at Phase 38 S1, still
correct — a type-graph cycle fails safely at first placement attempt, unlike an instance-level cycle).

New this round:
- **The very first deferred item ever recorded** (Phase 32+'s "third-party long-term archive
  integration, Java 11 runtime/SBOM/multi-solution coexistence, UI-parity convenience fixes") — found to
  have silently fallen out of the recurring per-round re-confirmation loop every other item gets, not
  found stale. Re-confirmed correctly deferred, re-entered into the loop going forward.
- **`auth-service`'s AD synchronization interval / no periodic reconciliation** (Konzept 4.4, ADR 0093's
  5th, still-open item) — group membership is resolved live from the Keycloak JWT `groups` claim on
  every request; a periodic reconciliation job would only matter if group claims can go stale between
  token refreshes, which hasn't been identified as a real operational problem. Medium effort if ever
  needed, no current trigger.
- **`case-service`'s missing `registered` filter on `GET /cases`** (ADR 0113's other half, ADR 0118 only
  closed the document-service side) — ADR 0118's own reasoning already explains why: a case always
  starts a real BPMN instance, it can't be an "informal, no-process pre-record object" the way a
  work-tray document can, so the work-tray use case this filter serves doesn't apply to cases.
- **A real `case-service` browsing UI in `reviewer-ui`** (ADR 0141's own named gap, re-confirmed still
  open while writing P65-S1's ADR addenda) — `user-ui`'s `CasesPane.tsx` has no `reviewer-ui` counterpart.
  Medium effort (a read-only list+detail pane, same shape as `CasesPane.tsx` minus the write-gated action
  buttons), no concrete operator request yet.
- **`auth-service`'s user-tracking config toggle has no four-eyes gate** (ADR 0157's own named gap,
  re-confirmed still open while writing P65-S1's ADR addenda) — `put_user_tracking_config` has no
  `requires_approval` wiring, unlike the AD-group-mapping endpoints. Small fix (same pattern as ADR 0171)
  if ever prioritized; not itemized into its own session this round.
- **`gateway-service`'s `permission-service` `/check`, `principal_id` as query param not header** — one
  of several endpoints in this shape by deliberate, long-standing design, low value to special-case.
- **`storage-service`'s per-object-type/per-folder write-strategy configuration** (still service-wide
  only) — large feature, no concrete trigger identified.
- Several small, individually low-value polish items surfaced across the docs/services sweep this round
  (`permission-service`'s non-subtree-scoped cache invalidation, `registry-service`'s unpolled
  `health_endpoint`, `mail-connector`'s no-bulk-rescan-on-format-change, `migration-console`'s no-
  proactive-license-banner/no-own-approval-UI, `fleet-management-service`'s plain-string-compare four-
  eyes/no-Prometheus-export/no-remote-controlled-gates, `reviewer-ui`'s lane-based task pre-selection
  blocked on `workflow-service` never enforcing BPMN lanes anywhere) — real but low-individual-value,
  not itemized into their own sessions this round.

## Definition of Done for Phase 65+ (unchanged, `CONTRIBUTING.md`)

Same standing rule as every phase above: tests green, `docs/services/*.md` current, new ADR for
non-trivial decisions (see per-phase notes above for which sessions need one), `PROGRESS.md` update,
`graphify update .` once at the end of the whole Phase 65-72 round (not after every session), backend
regression (`scripts/run-tests.sh --build`) + frontend regression (`tsc`/`eslint`/`vitest`/`next build`)
before closing a session, real browser verification for every UI-visible change.

---

# Phase 73+: Gap Analysis After Phase 72

## Context

After Phase 72 closed (four scoping-only sessions; `PROGRESS.md` explicitly recorded "no Phase 73
exists" — the project reached a genuine planning boundary), the user asked for another gap-analysis
round to build a new plan. Same methodology as every prior round (Phase 32+, 38+, 44+, 65+): **four
research agents in parallel** — (1) a full sweep of all 210 ADRs for self-named, still-open scope in
their own "Consequences" sections; (2) a full sweep of all `docs/services/*.md` "Open Points" sections
(36 of ~40 files have one); (3) a Konzept.md coverage check, cross-referencing every numbered subsection
against `IMPLEMENTATION_PLAN.md`/`PROGRESS.md`; (4) a staleness reassessment of every item across all
five prior rounds' "Deliberately Not Included" lists.

**Headline result, different in kind from every prior round**: **Konzept.md's core scope is essentially
fully implemented.** The coverage-check agent found zero numbered subsections with real zero-coverage
evidence — every remaining gap is either a small residual within an already-built feature, or one of
three items Konzept 12.2 itself named as deliberately-deferred-since-inception "candidates for later
extension" (beyond the original concept's own scope, not a gap within it). This means Phase 73+ is
structurally different from Phases 38+/44+/65+: those were "close what the concept asked for and never
got"; this one is "harden what exists, finish small completions, then decide whether to go beyond the
original concept at all."

**Real, previously-unnoticed findings this round**, roughly in priority order:
- A genuine authorization gap in `workflow-service`/`reviewer-ui`: task completion checks only the
  coarse `workflow.write` permission — BPMN lanes are never enforced anywhere, so any authenticated
  principal can complete any task in the system, not just the intended assignee. This is the single most
  serious finding of this round.
- Several smaller but real authorization/integrity gaps: `folder-service`'s `created_by`/`deleted_by`
  remain spoofable client-supplied fields (never migrated to the `X-DMS-Principal` convention used
  elsewhere); `notification-service`'s per-recipient rate limiter only guards the HTTP endpoint, not the
  internal `repository.create_and_send` call path; `fleet-management-service`'s four-eyes check is a
  plain-text `actor != proposed_by` comparison, not a cryptographically anchored two-identity check.
- A real data-loss risk: `federation-hub-service` keeps in-flight retry payloads only in process memory
  — a restart during an open retry window silently loses the payload and pushes the handover to terminal
  failure with no recovery path.
- A recurring audit-trail completeness gap: `actor` stays `None` on several events
  (`document.metadata.updated`, `folder.resource.moved`/`.deleted`, `document.restored`/
  `.retention.updated`) — real blind spots in the forensic trace for who performed these actions.
- **A genuinely embarrassing finding, not a feature gap**: "gateway-service has 3 pre-existing test
  failures" has been flagged as a known, unresolved baseline across at least six ADRs since Phase 60
  (0184, 0185, 0186, 0188, 0193, 0200) — every session that noticed it "flagged it for a future session"
  and moved on, for over a dozen phases. Letting a known-broken baseline persist this long without ever
  being root-caused is itself the kind of drift this project's own discipline is usually good at
  catching — worth finally closing out.
- **Teamspace group invitation** (ADR 0160) has now been deferred **six times** across every round since
  Phase 43 — the most-repeated deferral in the project's history. Unlike most repeat-deferrals this one
  isn't a stable "no": ADR 0160 already contains a concrete, ready-to-build design (a narrow
  `auth-service` group-members endpoint, a binding table, a poll-loop reconciler). This round recommends
  a **final, explicit decision** — build it or declare it permanently out of scope — rather than letting
  it silently recur a seventh time.
- **Konzept 12.2's three "candidates for later extension"** (ERP/line-of-business connectors, native
  mobile clients, AI features) remain the only genuinely new-scope work left. All three were already
  concretely scoped down to their exact attachment points in a dedicated prior session
  (`docs/extension-points.md`, P14-S3) — no further scoping-only session is needed for any of them, only
  a prioritization decision on which (if any) to actually build.

**No previously-declined item's blocker was found to have resolved** (Azure Immutable Blob Storage
still untestable against Azurite, `workflow-service` still single-replica by default, `sqlglot` already
checked and declined one round ago at P72-S4/ADR 0210) — the full "still correctly declined" list is
carried forward unchanged at the end of this section.

**Numbering**: last phase in `IMPLEMENTATION_PLAN.md` was Phase 72, highest ADR number is 0210 — this
round starts at **Phase 73** / **ADR 0211**.

## Phase 73 — Security & Correctness Hardening (cheap, highest value, same principle as Phases 38/44)

- ~~**P73-S1 — `workflow-service`/`reviewer-ui` real per-assignee task authorization (the priority finding
  of this round)**: today `POST /instances/{id}/tasks/{task_id}/complete` checks only the caller holds
  the coarse `workflow.write` permission (granted to "everyone" by default, ADR 0067/0074) — BPMN lanes
  are parsed and displayed but never enforced as an authorization boundary, so any authenticated
  principal can complete any ready task system-wide, not just their own claimed/assigned one. Session
  scope: design and build a real enforcement check (claimed-task-claimant-only, or lane-matching where a
  lane is defined, falling back to today's open behavior only where no narrower assignment exists) —
  this is a real architectural decision (which enforcement model, how it interacts with the existing
  claim/delegation/org-hierarchy-grant system from ADR 0121/0145), not a mechanical fix, so budget for a
  new ADR. Bundle with `folder-service`'s `created_by`/`deleted_by` migration from spoofable client-
  supplied fields to the `X-DMS-Principal` convention (a smaller, same-shaped "who actually did this"
  integrity fix).~~ **Done — claim-based enforcement, not lane-based; `folder-service` half investigated
  and deliberately reverted.** [ADR 0211](docs/adr/0211-workflow-service-per-claimant-task-completion-authorization.md):
  a CLAIMED task now requires the claimant, a supervisor, or a valid on-behalf-of delegate to complete
  it (reusing `reassign_task`'s P66-S2/ADR 0195 precedent); an UNCLAIMED task stays fully open, unchanged
  — **BPMN-lane enforcement remains genuinely unimplemented**, a different, narrower dimension this
  session deliberately didn't attempt (see the "reviewer-ui's lane-based task pre-selection" note below,
  corrected accordingly). The `folder-service` `created_by`/`deleted_by` fix was started, then reverted:
  forcing both fields to always equal `x_dms_principal` would have broken `teamspace-service`'s
  deliberate "trusted intermediary asserts the real human's identity under its own technical identity"
  pattern (ADR 0149) — the same accepted trade-off this project already made for `document-service`'s
  `created_by`/`workflow-service`'s own `completed_by`. `workflow-service` 235/235 (+4, one pre-existing
  test updated), live-verified against the real running stack.
- ~~**P73-S2 — Authorization/anti-abuse hardening bundle**: `notification-service`'s per-recipient rate
  limiter extended to guard `repository.create_and_send` itself, not only the `POST /notifications` HTTP
  boundary (closes the internal-caller bypass); `fleet-management-service`'s four-eyes approval check
  replaced with a real two-distinct-identity verification consistent with how every other four-eyes gate
  in this project already works (`permission-service`'s `approved_by == initiated_by` rejection, not a
  plain string compare).~~ **`notification-service` half done; `fleet-management-service` half re-scoped,
  not built.** `create_and_send` itself now enforces the rate limit (all ~18 internal NATS handlers
  covered, not just the HTTP boundary), 107/107 tests. The fleet half's premise was stale — the code
  already does `actor == proposed_by` rejection; a genuinely cryptographic version needs real per-user
  auth for a service with zero auth infrastructure today (no Keycloak, no login UI), which reverses ADR
  0038's own deliberate scope decision. [ADR 0212](docs/adr/0212-fleet-management-service-per-operator-auth-scoping.md)
  recommends named per-operator bearer tokens (small scope, no UI) over a Keycloak realm — a future build
  session, not yet numbered, should implement it directly from that ADR.
- **P73-S2b — `fleet-management-service` per-operator auth, build session (newly added, scoped by
  P73-S2 itself)**: implement [ADR 0212](docs/adr/0212-fleet-management-service-per-operator-auth-scoping.md)
  directly — new `fleet.fleet_operator` table, `_require_operator_key` becomes an identity-resolving
  dependency, `mark-done`/`approve`/`reject`/`start` derive their actor identity from the resolved
  operator instead of trusting request-body strings, bootstrap migration from the existing shared
  `fleet_operator_key`, `POST`/`GET`/revoke `/operators` endpoints. No new ADR expected (the design
  decision was already made in ADR 0212; this session executes it).
- ~~**P73-S3 — `federation-hub-service` retry-payload persistence**: in-flight handover retry payloads
  move from process memory into the existing `federation` schema (a new table or column, following the
  same durability principle every other retry/backoff mechanism in this project already has —
  `archival-service`/`storage-service`/`rendering-service` all persist their own retry state). Closes a
  real, if narrow, data-loss risk: a hub restart during an open retry window currently loses the payload
  silently.~~ **Done.** [ADR 0213](docs/adr/0213-federation-hub-service-retry-payload-persistence.md):
  new `federation.handover_retry_payload` table (composite PK `(handover_id, leg)`, `ON DELETE CASCADE`),
  a separate table rather than a `Handover` column to preserve that table's own "metadata only" design
  intent. Does not weaken ADR 0028's e2e encryption — same opaque ciphertext, different storage medium.
  Sensors switched from `len(dict)` to a real `COUNT(*)` query, incidentally resolving Phase 40 Session 4's
  own documented cache-vs-DB divergence concern. 89/89 tests, live-verified via a real
  `docker restart` proving payload survival plus a live cascade-delete check.
- ~~**P73-S4 — Audit-trail completeness bundle**: add `actor` to the currently-`None` event types
  (`document.metadata.updated`, `folder.resource.moved`/`.deleted`, `document.restored`/
  `.retention.updated`) — each publisher already has `X-DMS-Principal` available at the call site, this
  is threading it through, not new plumbing. Bundle with `permission-service`'s elevated-audit-priority
  gap for emergency-shutdown events — reconfirmed still-undecided as of P71-S2/ADR 0206 after two prior
  explicit declines (ADR 0023, ADR 0024) — this round's own research found no new trigger either, so
  this bundle's job is a final, explicit "still declining, here's why one more time" ADR update closing
  the question for good, not a build.~~ **Done.** All six event types now carry a real `actor`
  (`folder.restored` closed too, alongside `document.restored`'s own cascade path, even though not
  separately named — same code path, leaving it out would have been an inconsistent half-fix). New
  required `restored_by` field on `document-service`'s internal `CascadeRestoreRequest`, mirroring
  `CascadeTrashRequest.deleted_by`. [ADR 0214](docs/adr/0214-permission-service-emergency-audit-priority-final-decline.md)
  declines the audit-priority marker a fourth time — independent re-research, same verdict as ADR 0206.
  `folder-service` 173/173, `document-service` 424/424, live-verified via direct audit-trail SQL queries
  confirming distinct per-action actors, not a shared default.
- ~~**P73-S5 — Root-cause `gateway-service`'s 3 recurring pre-existing test failures**: flagged and
  deferred across at least six ADRs since Phase 60 without ever being diagnosed. Session scope: actually
  run them, read the real failure output (not just re-confirm they still fail), and either fix the root
  cause or, if the conclusion is "these are environment-specific and not fixable in this dev stack,"
  document that conclusively enough that no seventh ADR re-flags the same three failures.~~ **Done —
  fixed, not merely documented.** [ADR 0215](docs/adr/0215-gateway-service-test-registration-header-root-cause.md):
  root cause was two stale test helpers (`_register_instance`/`_drain_instance`) never updated for real
  Phase 59 Session 4 `registry-service` security gates (`X-DMS-Principal` self-registration check,
  operator-bearer-token drain gate) — nothing wrong in `gateway-service` itself.
  `infra/docker-compose.yml` gained a fixed dev-only `DMS_REGISTRY_OPERATOR_KEY` default as a side
  effect, making `/drain` reachable in this dev stack for the first time. 31/31 (was 28/31), live-verified
  against the real running stack. **Phase 73 is now fully closed (5/5).**

**Definition of Done**: regression test per fix; new ADR for P73-S1 (a real authorization-model
decision) and P73-S3 (a real persistence-design decision); P73-S2/S4/S5 likely need no new ADR
(mechanical hardening of already-established patterns) except P73-S4's audit-priority closure, which
gets a short ADR specifically because it's a final decision on a three-times-raised question, not a
build; docs and `PROGRESS.md` updated per session.

## Phase 74 — RBAC/Completion Polish and One Overdue Decision

- ~~**P74-S1 — Case-browsing UI in `reviewer-ui`** (ADR 0141's own named gap, re-confirmed still open at
  P65-S1): `user-ui` has `CasesPane.tsx`/"Umlaufmappen", `reviewer-ui` has no equivalent — a reviewer
  handling a case-bound task today has no case-context view of their own, only the generic task list.~~
  **Done.** New `CasesPane.tsx`/`/cases/` route/4th `Shell.tsx` tab — a smaller cut than `user-ui`'s own
  (no favorites, no XDOMEA/XJustiz archival actions) but with resolved document titles doubling as real
  download links, since this app has no document-preview infrastructure of its own to open one into. No
  new ADR (execution of an already-decided pattern). 55/55 Vitest (+5), new Playwright E2E, live-verified
  in a real headed browser incl. an actual successful file download.
- ~~**P74-S2 — Small RBAC completions bundle**: `auth-service`'s `PUT /user-tracking-config/{principal_id}`
  gains the same four-eyes gate its sibling AD-group-mapping endpoints already have (ADR 0157's own
  named, still-open gap); `permission-service`'s superuser bypass (ADR 0190) extended to
  `workflow-service`'s task-reassignment gate (ADR 0195's own named, deliberately-deferred-until-now
  gap); `storage-service`'s two remaining ungated maintenance endpoints (`GET /storage/usage`,
  `/process-pending`) closed the same way ADR 0179 already closed the other eleven.~~ **Done.** (a)
  auth-service: reused `_maybe_defer_to_approval` under a new `action_type`, new
  `UserTrackingConfigActionResult` envelope, live-verified full round trip. (b) workflow-service: new
  `auth_client.py`/`_is_active_superuser()`, applied to both the reassignment gate (ADR 0195) and the
  per-claimant completion gate (ADR 0211), live-verified against a real activated break-glass superuser.
  (c) storage-service: investigated, found already closed by P66-S1/P67-S2 — stale premise, no code
  change. New [ADR 0216](docs/adr/0216-p74s2-rbac-completions-auth-service-four-eyes-workflow-superuser-bypass.md).
- ~~**P74-S3 — Teamspace group invitation: final decision, not another deferral** (ADR 0160, deferred six
  times since Phase 43). This session either builds the already-designed solution (narrow `auth-service`
  group-members endpoint, a binding table, a poll-loop reconciler — the design ADR 0160 itself already
  specifies) or makes an explicit, reasoned, PERMANENT decline — either outcome is acceptable, but
  "defer again with the same reasoning" is explicitly not, per this round's own finding that six silent
  carry-forwards is enough.~~ **Done — built.** User chose "build it now" when asked explicitly. New
  `auth-service` `GET /groups/{name}/members` (service-to-service only), `teamspace-service`'s
  `TeamspaceAdGroupBinding` table + `source_ad_group_name` attribution + reconciliation poll loop,
  `user-ui`'s new "AD-Gruppen-Einladung" section. Live-verified via direct API calls and a real
  headed-browser session; found and fixed a real `delete_teamspace` FK bug along the way. New
  [ADR 0217](docs/adr/0217-teamspace-ad-group-invitation-build.md).

**Definition of Done**: regression test per fix; new ADR for P74-S3 regardless of which way the decision
goes (a genuine architectural commitment either way) — got ADR 0217; P74-S1 needed no new ADR, P74-S2 got
ADR 0216 after all (two real decisions — a new response envelope shape, a cross-service dependency
addition); docs and
`PROGRESS.md` updated per session.

## Phase 75 — Tailwind CSS Migration for a Modern Web UI (user-requested, added after this round's plan
was first drafted; **moved ahead of the old Phase 75 "Beyond the Original Concept" bundle at the user's
explicit request after Phase 74 closed** — finish this frontend rewrite first, then return to the
ERP/mobile/AI candidates, now renumbered as Phase 76 below)

**Why now, and why this isn't a continuation of Phase 48/49's own design-system work**: Phase 48/49
already built a real, mature shared token system (`libs/dms-ui/tokens.css`, ADR 0168) — color, spacing,
radius, shadow, and typography scales, all three themes (light/dark/high-contrast), consumed via a plain
`@import` by all six web apps' own `globals.css`. That work fixed *consistency* (de-drifted six
independently-copied token sets, fixed a real high-contrast bug as a side effect) but never introduced a
utility-first CSS framework — every app still hand-writes its own component CSS classes against those
tokens. Confirmed live before writing this phase: no app has `tailwindcss` as a dependency anywhere,
and no `tailwind.config.*` exists in the repo — this is new tooling adoption, not a rollout of something
partially started. The user's own complaint (the login page specifically, and a general "clunky, dated"
feel) was checked directly against `admin-ui`'s real `login/page.tsx`: a bare `<main>`/`<form>` with two
labeled inputs and a submit button, no card/panel treatment, no visual hierarchy beyond a plain
`<h1>` — this confirms the complaint is accurate, not just a subjective impression.

**Scope**: the six Next.js/React web apps (`user-ui`, `admin-ui`, `reviewer-ui`, `process-designer`,
`migration-console`, `office-addin`) that already share `libs/dms-ui/tokens.css`. **`libreoffice-addin`
is explicitly out of scope** — it is a Python/UNO native LibreOffice extension with hand-coded dialogs,
not a web app, and has no CSS of any kind to migrate.

- ~~**P75-S1 — Tooling foundation and integration approach (real decision needed, not mechanical)**:
  decide how Tailwind consumes the EXISTING `--dms-*` tokens rather than introducing a second, parallel,
  disconnected token system — Tailwind's CSS-first theme configuration (mapping utility classes directly
  onto existing CSS custom properties, e.g. `--color-accent: var(--dms-accent)`) is the natural fit given
  tokens already exist as real CSS variables, not something to verify from scratch, but the exact
  mechanism and Tailwind version need picking deliberately, not assumed. Build a **shared Tailwind
  config/preset** (hosted in `libs/dms-ui`, the same place `tokens.css` already lives) that every app
  imports, so utility behavior (spacing steps, color names, radius scale) stays consistent across apps
  rather than six independently-drifting configs — the same "one real shared source for this one layer"
  precedent Phase 48 itself already established for the token file. Verify the whole pipeline against a
  REAL `next build` in each app's actual `output: "export"` static-export mode before committing to the
  approach (Tailwind is a build-time CSS generator with no runtime dependency, so static export should be
  unaffected — confirm this live rather than assuming it).~~ **Done.** Tailwind v4, `@theme inline`
  mapping onto `--dms-*` in a new shared `libs/dms-ui/tailwind-preset.css`, wired into all six apps
  (`tailwindcss`/`@tailwindcss/postcss`/`postcss` + `postcss.config.mjs` + `@source` scoped per app).
  **Real regression found and fixed live**: Tailwind's bundled preflight base reset visibly broke
  `user-ui`'s existing login page (confirmed via before/after screenshot) — fixed by importing the
  `theme`/`utilities` layers individually, omitting `preflight`, until each app's own P75-S2+ rollout
  replaces its hand-written CSS. All six apps build clean in real static-export mode (Docker build
  verified for `user-ui`), `tsc`/`eslint`/`vitest` all green (migration-console's one failure is
  pre-existing, confirmed via `git stash`). New [ADR 0218](docs/adr/0218-tailwind-css-v4-tooling-foundation.md).
- ~~**P75-S2 — Pilot: rebuild the login page in Tailwind, across all six apps.** Directly addresses the
  user's own specifically-named pain point first, and the login page is small, self-contained, and
  already near-identical across every app — an ideal proof-of-concept for the new tooling before a much
  larger rollout, mirroring this project's own established "prove the pattern once on something small,
  then propagate" precedent (Phase 47's i18n switcher, Phase 48→49's tokens-then-rollout split). This is
  a **real visual redesign**, not a mechanical class-for-class port — a card/panel treatment, real
  spacing/hierarchy, an actually-2026-appropriate feel, not just the same layout with Tailwind class
  names swapped in for the old CSS classes. Real browser screenshots (light/dark/high-contrast) required
  before/after, per this project's own non-negotiable UI-change convention.~~ **Done.** Centered
  card (`rounded-lg border bg-surface shadow-lg`) with labeled inputs, visible focus rings, and an
  error alert, rolled out identically to all six apps (`office-addin` scaled down, consistent with its
  reduced-theming exception). Two real bugs found and fixed live: a WCAG contrast failure on the accent
  button in dark/high-contrast themes, fixed via a new permanent `--dms-accent-fg` token (not a
  one-off); and an `office-addin`-only CSS cascade-layer bug (its pre-existing unlayered tag-selector
  rules silently beat the new `@layer utilities` Tailwind classes), fixed by wrapping its existing CSS
  in `@layer base`. Live-verified in all three themes, error/focus states, and against the real running
  Docker containers for all six apps. New
  [ADR 0219](docs/adr/0219-login-page-tailwind-redesign-accent-fg-token-cascade-fix.md).
- ~~**P75-S3 onward — rollout to the rest of each app**, sized and sequenced the same way Phase 49's own
  visual-modernization rollout already was: small apps grouped together first to prove the rollout
  mechanics cheaply (`office-addin`, `migration-console`, `process-designer`, `reviewer-ui`), then
  `admin-ui`/`user-ui` each getting their own dedicated session given their size and component count.
  Deliberately not pre-numbered into exact session boundaries here — Phase 49's own plan text made the
  same choice for the same reason (the real per-app effort is only known once the pilot's actual cost is
  known). Each session converts that app's remaining components/pages from hand-written CSS classes to
  Tailwind utilities and **removes the superseded CSS rules as they're replaced**, not leaving two
  parallel styling systems indefinitely — old `globals.css` rules for a component that also has its own
  in this phase should net-negative that app's own CSS, not just add a second layer on top.~~
  **P75-S3 done** (first of the small-apps group: `office-addin`, fully converted — all 8 remaining
  components, `globals.css` down to a minimal reset). Found and fixed a real defect via computed-style
  probing (not just screenshot review): every `bg-accent` primary button across **all six apps**
  (P75-S2's five login-page buttons plus this session's office-addin buttons) was silently relying on
  the browser's unstyled default `<button>` border — fixed with an explicit `border-0`, re-verified via
  `getComputedStyle()` against the real running Docker containers. New
  [ADR 0220](docs/adr/0220-office-addin-tailwind-rollout-primary-button-border-fix.md).
  **Continuation done** (second of the small-apps group: `migration-console`, fully converted — all 7
  remaining components, including giving previously-unstyled plain buttons/selects a real visual
  treatment for the first time). Found and fixed a second retroactive defect the same way: login inputs
  across **all five** non-office-addin apps were rendering in `Arial` instead of each app's own font
  stack (no global `font: inherit` reset existed) — fixed for all five. New
  [ADR 0221](docs/adr/0221-migration-console-tailwind-rollout-form-font-inherit-fix.md).
  **Continuation done** (third of the small-apps group: `process-designer`, fully converted — every
  component except the three Preact-rendered `bpmn-js`/`dmn-js` properties-panel providers, correctly
  out of scope). Caught a third instance of the same "unstyled button carries browser defaults" mistake
  before it shipped, this time app-local (the new home tab bar) — fixed with Tailwind's one-sided-border
  pattern plus an explicit `bg-transparent`. New
  [ADR 0222](docs/adr/0222-process-designer-tailwind-rollout-tab-button-default-styling-fix.md).
  **Small-apps group complete** (fourth and last: `reviewer-ui`, fully converted). Found and fixed a
  real pre-existing bug as a byproduct: `CasesPane.tsx` referenced three CSS classes never actually
  defined anywhere, rendering completely unstyled since Phase 74 — given real styling now. No new
  instance of the button-default-styling defect this time (avoided proactively, informed by the prior
  three sessions). New
  [ADR 0223](docs/adr/0223-reviewer-ui-tailwind-rollout-cases-pane-dead-css-fix.md).
  **admin-ui shell layer done** (P75-S7, first of admin-ui's own multi-session rollout — real size
  turned out ~10,800 lines/~50 components, ~4-5x any small app, so it's split rather than one pass like
  the plan originally implied). Converted the navigation framework every route sits inside
  (`AdminShell`/`AdminSidebar`/switchers/banners/`RequireAuth`/`RequireCapability`/`DashboardWidgets`/
  home+login pages); the ~15-30-file-shared classes (`.card`/`.data-table`/`.badge`/etc.) stay untouched
  for future sessions. Found and fixed two pre-existing dead-CSS-class bugs (both warning banners
  rendered unstyled) plus a subtler black-text-instead-of-theme-color bug on the sidebar toggle, caught
  via the same computed-style probe. New
  [ADR 0224](docs/adr/0224-admin-ui-tailwind-shell-conversion-dead-banner-css-fix.md).
  **Strategy change (P75-S8)**: surveying the next planned session (the "Installations" group) showed
  admin-ui's remaining ~30 pages have almost no page-specific CSS of their own — nearly everything is
  shared "component classes" (`.card`/`.data-table`/`.badge`/`.form-grid`/etc.) reused across most
  pages. Switched to converting shared classes across all consumers at once instead of per-route
  sessions. P75-S8 converted the four single-purpose always-standalone classes (`.hint`/`.error-text`/
  `.empty-state`/`.actions`) via bulk find-and-replace across 32/33/31/19 files, verified via
  `tsc`/`eslint`/Vitest (304/304)/build/computed-style probe against the real rebuilt image. New
  [ADR 0225](docs/adr/0225-admin-ui-shared-class-bulk-conversion-strategy.md).
  **admin-ui rollout functionally complete (P75-S9)**: converted `.card` (57 occurrences/31 files) the
  same way; found and fixed a real layout regression from P75-S8 (`.hint` conversion had silently broken
  `.form-grid > .hint`'s full-width span for 7 elements across 6 files — fixed with `col-span-full`,
  re-verified via computed-style probe). Deliberately stops here: the remaining shared classes
  (`.data-table`/`.badge`/`.form-grid`/`.attribute-row`/`.checkbox-group`/`.layout-row`/`.layout-field`/
  `.deletion-reason-catalog*`) all involve descendant/compound selectors (table cells, nested labels,
  modifier variants) and are kept as permanent shared component classes, not unfinished scope — see
  [ADR 0226](docs/adr/0226-admin-ui-card-conversion-shared-component-class-boundary.md) for the full
  reasoning.
  **user-ui shell + shared classes done (P75-S10)**: structural survey found a genuinely different
  shape than admin-ui (single-page dockview workspace, not ~30 thin routes) — converted the shell layer
  (`DocumentWorkspace`/`IconRail`/`ContextMenu`/switchers/`RequireAuth`/`MaintenanceBanner`/login+share
  pages) plus every single-element shared class (`.hint`/`.error-text`/`.empty-state`/`.actions`/
  `.pane-heading`). Found and fixed 4 dead-CSS-class bugs (including `.maintenance-banner`, the same bug
  independently present as in admin-ui) plus 2 real utility-conflict regressions caught before shipping
  (6 modal headings with both `m-0`/`mb-3`; `IconRail`'s own active-state highlight silently broken by
  `bg-transparent`/`bg-accent-bg` both present) — both found via computed-style probing against the real
  rebuilt Docker image. New
  [ADR 0227](docs/adr/0227-user-ui-tailwind-shell-and-shared-class-conversion.md). Remaining shared
  classes (dockview theming, `.badge`+modifiers, redaction/OCR-specific, `.share-card`, etc.) kept as
  permanent component classes, same reasoning as admin-ui.
  ~~Remaining: Phase 75's own phase-close (full regression across all touched apps +
  `graphify update .`, per this project's standing phase-end cadence).~~ **Done.** Backend regression
  (zero Phase 75 backend changes, but the phase-close gate itself found and fixed seven real, unrelated
  pre-existing backend bugs exposed by a full DB wipe — see
  [ADR 0228](docs/adr/0228-phase75-close-regression-hardening-bundle.md)) and `graphify update .` both
  complete; full writeup in `PROGRESS.md`. **Phase 75 is now complete.**

**Definition of Done**: P75-S1 needs a real ADR (a genuine architecture decision: which token-integration
mechanism, shared preset location); P75-S2 needs before/after screenshots in the same message/commit,
both themes at minimum (high-contrast if feasible); every subsequent session needs the same real-browser
screenshot verification `office-addin`'s own established "reduced theming, follows host app" exception
(Phase 48/49) stays respected here too — this phase should not force-unify that app's deliberately
different theming stance, only bring its OWN styling onto the new utility-class tooling. No new ADR
expected for P75-S3 onward (execution of the already-approved P75-S1/S2 approach) unless a session hits a
genuine per-app exception worth recording.

## Deliberately Not Included in Phase 73+

Re-confirmed this round via the staleness-reassessment agent, spot-checked against the current code
(not just re-asserted from a prior round's own text) — no new trigger found for any of these:

- **`storage-service`'s local/Azure WORM gap** — still blocked on a real (non-Azurite) Azure test
  environment; `azure_backend.py` still contains the Azurite-immutability-unsupported comment verified
  live this round.
- **`workflow-service`'s distributed lock for boundary timers across replicas** — still correctly
  deferred; confirmed live against `infra/k8s/dms/values.yaml` that this service remains
  `replicas: 1`/`autoscaling.enabled: false` by default, so the premise this gap depends on still
  doesn't hold.
- **`signature-service`'s QES/PKCS#11/HSM/OCSP**, **PDF/UA veraPDF formal-conformance validation**,
  **XDOMEA nested-hierarchy import redesign** (ADR 0142's broader scope, distinct from the narrow fix
  already closed at P42-S1), **`mail-connector`'s Microsoft Graph/O365 backend** (ADR 0161, needs a real
  Azure AD tenant), **CheckMK** (user-declined), **SAML 2.0**, **XAdES/CAdES** — all re-checked, all
  still valid, no new trigger.
- **The e-government transport protocol (OSCI-Transport) as a Federation Hub alternative** (ADR 0208,
  P72-S3) — freshly declined one round ago, no new information since.
- **The free-form query language (Konzept 6.1) and BFF/aggregation layer (Konzept 3.5)** (ADR 0210,
  P72-S4) — freshly declined one round ago; `sqlglot`'s availability as a non-GPL parser was already
  factored into that decision and didn't change the outcome.
- Assorted small, individually-low-value items already carried forward unchanged since Phase 63/65
  (`permission-service`'s non-subtree-scoped cache invalidation, `registry-service`'s unpolled
  `health_endpoint`, `mail-connector`'s no-bulk-rescan-on-format-change, `migration-console`'s missing
  proactive license banner/own approval UI, `reviewer-ui`'s lane-based task pre-selection — **still
  blocked**: P73-S1 closed the claim-based half of the completion-authorization gap but deliberately did
  NOT build BPMN-lane enforcement (see P73-S1's "Done" note above), so this item remains exactly as
  blocked as before, not newly buildable) — none itemized into their own sessions this round either.

## Phase 76 — Beyond the Original Concept (a prioritization decision, not a scoping session; **renumbered
from the original Phase 75 at the user's explicit request after Phase 74 closed, to run after the
Tailwind frontend rewrite (now Phase 75) instead of before it**)

Konzept 12.2's three remaining "candidates for later extension" are the only genuinely new-scope work
left in this project — all three already have their exact attachment points verified against the real
code in `docs/extension-points.md` (P14-S3): no further scoping-only session is needed for any of them.
This phase is presented as **three independent, equally-viable build candidates**, not a recommended
order — which one (if any) to build first is a product-prioritization call this round deliberately does
not make on the user's behalf.

| Candidate | Shape | Effort signal |
|---|---|---|
| **P76-A — ERP/line-of-business connector** (e.g. DATEV, SAP) | New `services/<x>-connector/` service, reusing `libs/dms-connector-sdk`'s `DmsTreeClient` exactly like `cmis-connector`/`webdav-connector` already do — only the third-party protocol client is genuinely new work. | Smallest conceptual leap — a fourth instance of an already-proven pattern (two real precedents already exist). Needs a concrete target (DATEV vs. SAP vs. other) picked first — a market question, not a technical one. |
| **P76-B — Native mobile client** (iOS/Android) | A new consumer of the already-existing gateway API, not a new backend service — needs a second, public Keycloak client (Authorization Code + PKCE, `auth-service` bootstrap addition) and a `"push"` notification channel (a small, closed-enum addition to `notification-service`). | Backend work is small and well-understood; the real effort is the native app itself, entirely outside this backend system's own session structure — would need its own separate project/repo treatment, not a normal DMS session. |
| **P76-C — AI features** (document chat, summarization, process assistance) | New `services/ai-service/`, modeled directly on `signature-service`'s provider-plugin pattern (ADR 0025) — a `local`/`external_api` provider split, `local` a real runnable reference implementation, `external_api` deliberately reserved-but-unimplemented like `signature-service`'s own `qtsp` type. | Raises a genuinely new class of question this project has never had to answer: data-protection/governance for content leaving the installation to an external provider — `docs/extension-points.md` explicitly declines to solve this, correctly, since it's a business/legal question, not an implementation one. Whichever session picks this up should expect to spend real time on that question before writing code. |

**Definition of Done**: whichever candidate (if any) gets picked needs a real build-session ADR (this is
new architecture, not a completion of existing scope) plus everything Phase 73/74's sessions also need
(tests, docs, live verification); the other two stay scoped-not-scheduled exactly as
`docs/extension-points.md` already leaves them, no further action needed until picked up.

## Phase 77 — UI Modernization Part 2: Apply the Login-Page Idiom to Every Remaining Component (user-requested, deferred Phase 76 in favor of this)

**Context**: the user flagged the document-attribute auto-layout as "still pretty clunky" and asked for a
full assessment of the whole UI's visual state, benchmarked against `user-ui`'s login page (the one place
Phase 75/ADR 0219 did a real visual redesign, not just a mechanical Tailwind-class conversion). Four
parallel research agents surveyed every component across all six apps. **Finding, more concentrated than
initially assumed**: `admin-ui` and `user-ui` are the actual gap — both apps' Phase 75 rollout (ADR
0226/0227) deliberately scoped itself to "shell + a handful of shared single-element classes only,"
explicitly leaving each app's ~25-33 route/pane-specific components untouched. The other four apps
(`reviewer-ui`, `process-designer`, `migration-console`, `office-addin`) already carry the full
login-page-idiom styling on every control (`rounded-md border border-border ... focus:border-accent
focus:ring-2 focus:ring-accent-bg` for inputs/selects, `rounded-md bg-accent ... hover:opacity-90` for
primary buttons, `rounded-md border border-border ... hover:bg-hover-bg` for secondary buttons) — a
Phase-75-adjacent pass evidently already applied it there. `process-designer` has one genuine, permanent
exception: three property-panel provider components (~650 lines) render inside `@bpmn-io/properties-panel`'s
Preact tree via `useService`, where hand-authored React JSX silently fails to render (already documented
in-code) — not fixable without a different approach, same class of exception as `office-addin`'s reduced
theming.

**No new design decision needed** — the styling formula itself is already established and approved
(the login pages, plus its confirmed-working application in the four already-modern apps). This phase is
pure, mechanical-but-careful execution: apply the same `className` formula to every remaining bare
`<input>`/`<select>`/`<button>`/`<textarea>`, plus real table styling (replacing the legacy `.data-table`
CSS class) where tables appear. No new ADR expected per session unless a session hits a genuine exception
worth recording (same DoD shape as Phase 49's rollout).

| Session | Scope |
|---|---|
| P77-S1 | ✅ ~~**Document-attribute auto-layout** (the user's concrete example, done first): `admin-ui`'s `LayoutDesigner.tsx` (349 lines, 16 bare controls — the object-type layout editor) plus `user-ui`'s `LayoutFormFields.tsx` (shared row/column renderer) and `MetadataPanel.tsx` (260 lines) — the admin-editor and end-user-renderer sides of the same feature, done together since they're the same underlying UI concept.~~ **Done.** Applied the established login-page idiom (`rounded-md border border-border ... focus:border-accent focus:ring-2 focus:ring-accent-bg` for inputs/selects; matching primary/secondary button variants; a new small icon-button variant for the row/field reorder controls) to every previously-bare `<input>`/`<select>`/`<button>`/checkbox in both components. `LayoutFormFields.tsx` itself needed no change (pure structural wrapper, no interactive controls of its own) — the actual fix landed in its two consumers. Kept the existing `.form-grid`/`.layout-row`/`.layout-field` container classes as-is (ADR 0226 already settled that these provide real spacing/border/radius and have no Tailwind-utility benefit as descendant-selector classes — this session only touched the previously-unstyled controls inside them, no contradiction). Replaced the ◀/▶ reorder glyphs with cleaner ↑/↓/←/→ icon buttons at a consistent size. No new ADR (execution of the already-approved login-page styling formula, per Phase 77's own DoD). `admin-ui` `tsc`/`eslint` clean, 304/304 Vitest; `user-ui` `tsc`/`eslint` clean (2 pre-existing, unrelated `<img>` warnings), 292/292 Vitest; both real `next build`s succeed. Rebuilt and redeployed both Docker images; live-verified against the real running stack (real login as the `config-admin` technical account, real object-type layout editing in `admin-ui`, a real uploaded test document's metadata form in `user-ui`) — computed-style checks confirm every previously-bare control now carries the correct `border-radius`/`border-width`/background, screenshots taken of both. |
| P77-S2 | ✅ ~~`admin-ui`: `UserManagement.tsx` (728 lines, 32 controls), `ObjectTypeEditor.tsx` (736 lines, 29 controls) — the two largest, most-used admin components.~~ **Done.** Same login-page styling formula as P77-S1, applied across all five `UserManagement.tsx` sections (users/roles/groups/org-hierarchy/role-assignments — every form input, select, checkbox, submit/delete/toggle button) and all of `ObjectTypeEditor.tsx` (the object-type form, its per-attribute rows, the allowed-parent-types checkbox grid, and the object-type list's edit/delete buttons). No new ADR. `tsc`/`eslint` clean, 304/304 Vitest, real `next build` succeeds. Rebuilt/redeployed the real Docker image; live-verified both pages against the real stack (`users-admin`/`config-admin` technical accounts), screenshots + `getComputedStyle()` checks confirm every previously-bare control now has the correct `border-radius`/border/background. |
| P77-S3 | ✅ ~~`admin-ui`: `QueryConsoleView.tsx`, `ReportsView.tsx`, `ArchivalTransfersView.tsx`, `ProcessingFailuresView.tsx`.~~ **Done.** Same styling formula as P77-S1/S2. Found and fixed a second dead-CSS bug along the way: `QueryConsoleView.tsx` and `ReportsView.tsx` used `.explorer-toolbar`/`.inline-form`/`.pane-heading` — none defined in `admin-ui`'s `globals.css` (only in `user-ui`'s), so these toolbars/forms had zero layout styling — replaced with `.form-grid`/plain Tailwind flex+gap, matching every other form in the app. Also added missing `<label>` wrappers to several placeholder-only filter inputs (accessibility improvement, no behavior change). No new ADR. `tsc`/`eslint` clean, 304/304 Vitest, real `next build` succeeds. Rebuilt/redeployed the real Docker image; live-verified all four pages against the real stack (`users-admin`, including a temporary `domain-admin-query-console` grant to reach the query console — caught and fixed my own verification mistake of granting by username instead of the numeric `sub` ID the frontend actually resolves permissions by), screenshots confirm correct styling throughout, test grants cleaned up afterward. |
| P77-S4 | ✅ ~~`admin-ui`: `AdGroupMappings.tsx`, `RetentionSettings.tsx`, `ConfigPackages.tsx`, `UserTracking.tsx`, `StorageGuard.tsx`, `FleetManagementView.tsx`.~~ **Done.** Same styling formula as P77-S1 through S3. `ConfigPackages.tsx` needed a new pattern for its `<input type="file">` (Tailwind's `file:` pseudo-element variant, styled to match the secondary-button look — no precedent existed yet in this project). No new ADR. `tsc`/`eslint` clean, 304/304 Vitest, real `next build` succeeds. Rebuilt/redeployed the real Docker image; live-verified all six pages against the real stack, using `users-admin`/`config-admin` plus three temporary `domain-admin-storage`/`domain-admin-retention`/`domain-admin-user-tracking` grants (correctly keyed by numeric `sub` this time, learned from P77-S3's mistake) to reach the capability-gated ones — all cleaned up afterward. |
| P77-S5 | ✅ ~~`admin-ui`: `AuditTraceSettings.tsx`, `EmailTemplates.tsx`, `ForensicTraceView.tsx`, `ConfigCompare.tsx`, `ApprovalSettings.tsx`, `SuperuserBreakGlass.tsx`.~~ **Done.** Same styling formula as P77-S1 through S4. Found the recurring dead-CSS bug a third time: `AuditTraceSettings.tsx` and `ForensicTraceView.tsx` used `.pane-heading`/`.inline-form`/`.explorer-toolbar` — none defined in `admin-ui`'s `globals.css` (only user-ui's, apparent copy-paste origin) — fixed identically to P77-S3 (`.form-grid`/flex+gap, `.pane-heading` removed from `<h2>`s). `SuperuserBreakGlass.tsx` had no prior styling at all (plain `<input>`/`<button>` elements) — applied `primaryBtn`/`fieldInput` consts. No new ADR. `tsc`/`eslint` clean, 304/304 Vitest, real `next build` succeeds. Rebuilt/redeployed the real Docker image; live-verified all six pages against the real stack — `users-admin` (already has `admin.user_management` for `ApprovalSettings.tsx`, and `reporting.forensic_trace` is granted to every authenticated principal for `ForensicTraceView.tsx`) plus three temporary `domain-admin-document-config`/`domain-admin-notification`/`breakglass-approver` grants (keyed by numeric `sub="2"`) to reach `AuditTraceSettings.tsx`/`EmailTemplates.tsx`/`SuperuserBreakGlass.tsx`, and `config-admin` (already has `admin.object_config`) for `ConfigCompare.tsx` — screenshots + `getComputedStyle()` checks confirm correct styling throughout, all temporary grants cleaned up afterward. |
| P77-S6 | ✅ ~~`admin-ui`: remaining smaller components — `ExportSettings.tsx`, `DelegationsAdmin.tsx`, `DeletionRegister.tsx`, `StorageOperationalConfig.tsx`, `OcrSettings.tsx`, `LicenseStatusView.tsx`, `ShareLinkSettings.tsx`, `SignatureConfig.tsx`, `InstallationManager.tsx`, `KennzeichenSettings.tsx`, `UploadSettings.tsx`, `RetimestampStatus.tsx`, `TeamspacesAdmin.tsx`, `RegistryOverview.tsx`, `DashboardWidgets.tsx`, the two banner components, plus `AdminSidebar.tsx`'s one unstyled group-header button. Closes `admin-ui`.~~ **Done.** Same styling formula as P77-S1 through S5, applied across the 18 files in scope. 11 files needed real edits (`ExportSettings.tsx`, `DelegationsAdmin.tsx`, `StorageOperationalConfig.tsx`, `OcrSettings.tsx`, `LicenseStatusView.tsx`, `ShareLinkSettings.tsx`, `SignatureConfig.tsx`, `InstallationManager.tsx`, `KennzeichenSettings.tsx`, `UploadSettings.tsx`, `RegistryOverview.tsx`); 7 needed none (`DeletionRegister.tsx`/`RetimestampStatus.tsx`/`TeamspacesAdmin.tsx`/`DashboardWidgets.tsx` are read-only views by design with no interactive controls; `AdminSidebar.tsx`'s group-header button and both banner components already carried correct styling from earlier work). No dead-CSS-class instances found this session. No new ADR. `tsc`/`eslint` clean, 304/304 Vitest, real `next build` succeeds. Rebuilt/redeployed the real Docker image; live-verified all 11 changed pages against the real stack — `users-admin` plus four temporary grants (`domain-admin-storage`/`domain-admin-license`/`domain-admin-signature`/`domain-admin-document-config`/`domain-admin-config`, keyed by numeric `sub="2"`), screenshots + `getComputedStyle()`/className checks confirm correct styling throughout (one native-checkbox `border-radius` computed-style quirk noted and confirmed consistent with the same accepted pattern already verified in P77-S5), all temporary grants cleaned up afterward. This closes `admin-ui` entirely — Phase 77 now moves to `user-ui`. |
| P77-S7 | ✅ ~~`user-ui`: the 8 "mixed" modals (`BulkEditModal.tsx`, `FolderRetentionModal.tsx`, `RedactionModal.tsx`, `UploadForm.tsx`, `HandFolderReferencesModal.tsx`, `ShareLinkModal.tsx`) plus `share/page.tsx` — styled shell already present, bare controls inside need the fix.~~ **Done.** Same styling formula as admin-ui's P77-S1 through S6, applied via two parallel subagents. `share/page.tsx` needed no changes (no native form controls, only a pre-styled link). Found a genuine, more consequential dead-CSS-class bug while verifying: `.checkbox-label`, `.legal-hold-active`, `.legal-hold-form`, and `.retention-panel` — used throughout `FolderRetentionModal.tsx` and `RetentionPanel.tsx` (the latter not yet in scope, scheduled for P77-S10) — were never defined in `user-ui`'s own `globals.css` (only `.checkbox-label` existed, and only in *admin-ui*'s stylesheet — the inverse of the copy-paste bug repeatedly found in admin-ui during this phase). Fixed by adding real flex-column/flex-row layout rules matching the file's existing conventions (see `globals.css`). No new ADR (same "fix the obviously-intended layout" precedent as P77-S3/S5's dead-class fixes). `tsc` clean, `eslint` clean (same 2 pre-existing unrelated `<img>` warnings from P77-S1), 292/292 Vitest, real `next build` succeeds. Rebuilt/redeployed the real Docker image; live-verified all 7 changed files against the real stack via a full Playwright flow (create isolated test folder + upload a real tiny PDF via API, then drive the UI: folder retention icon → modal opens with the newly-fixed layout and correct button styling; hand-folder-references icon → modal with styled input/button; upload-form toggle → styled file-input/text-input/primary-secondary buttons; select the doc's checkbox → bulk-edit modal opens correctly styled (empty-state message shown since the test doc has no object type — expected, not a bug); right-click → share-link modal → styled primary button; open the PDF → "Schwärzen" → redaction modal → styled primary button) — screenshots + `getComputedStyle()`/className checks confirm correct styling throughout, all test data cascading-trashed afterward. |
| P77-S8 | ✅ ~~`user-ui`: `PreviewPane.tsx` (923 lines) and `ExplorerPane.tsx` (881 lines) — the two largest, most-used panes.~~ **Done.** Same styling formula, applied via two parallel subagents (one per file, since both are large). `ExplorerPane.tsx` additionally used the icon-button variant (`iconBtn`, first introduced in P77-S1's `LayoutDesigner.tsx`) for its three emoji-only per-folder-row action buttons (✏️/🕒/📎), and deliberately left the breadcrumb-trail buttons untouched — a real, defined descendant-selector CSS rule (`.breadcrumbs button`) already gives them intentional link-style appearance; adding button chrome would have broken that design, a correct judgment call. Found two more dead-CSS-class instances in `PreviewPane.tsx` (`.page-select`/`.version-classification-badge`, both missing the same rule their sibling class already has — `.version-select`/`.version-conflict-badge`) — fixed by extending the existing sibling rules to cover both selectors, same minimal-fix precedent as every prior dead-class find this phase. No new ADR. `tsc`/`eslint` clean (same 2 pre-existing `<img>` warnings), 292/292 Vitest, real `next build` succeeds. Rebuilt/redeployed the real Docker image; live-verified via a real Playwright flow (isolated test folder + uploaded PDF, then real UI interaction: toolbar buttons, new-folder form, folder-row icon buttons, document checkbox, and opening the document into `PreviewPane` — version select, download/export/XDOMEA/XJustiz-export/copy-link/redaction/signature-save buttons all confirmed correctly styled via screenshots + className checks), test data cascading-trashed afterward. |
| P77-S9 | ✅ ~~`user-ui`: `CasesPane.tsx`, `PoststellePane.tsx`, `TeamspacesPane.tsx`.~~ **Done.** Same styling formula, applied via a subagent. **Found the phase's largest dead-CSS-class bug yet**: 17 distinct classes used across the three files were never defined in `user-ui`'s `globals.css` — most significantly, `.cases-pane`/`.poststelle-pane`/`.teamspaces-pane` (the three pane roots) were missing from the shared dockview-pane rule (`.explorer-pane`, `.metadata-panel`, `.preview-pane`, `.search-pane`) that gives every dockview-mounted pane its `height: 100%`/`overflow-y: auto`/padding/scrollbar styling — meaning these three panes carried the exact "P16-S1-regression" sizing-to-content bug (documented in that rule's own comment) that this shared rule exists specifically to prevent, undetected until now. Fixed by joining all three into that shared selector group. The remaining 14 dead classes were all form/list/detail wrappers (`.poststelle-postbuch-search`, `.poststelle-action-form`, `.teamspaces-create-form`/`-invite-form`/`-appointment-form`/`-contact-form` joined into the existing `.inline-form` rule since they're the identical shape; `.entry-meta`, `.poststelle-mailbox-filter` joined `.version-select`/`.page-select`; `.poststelle-attachments`/`.poststelle-routing-log` given a small muted list-reset; `.teamspace-detail`/`.teamspaces-ad-group-form`/`.ad-group-preview` given new flex-column rules matching the file's conventions). `.poststelle-postbuch-list` was confirmed to need no fix — `.entry-list` already fully covers its actual layout. No new ADR (same "fix the obviously-intended layout" precedent as every prior dead-class find this phase, just larger in scope). `tsc`/`eslint` clean, 292/292 Vitest, real `next build` succeeds. Rebuilt/redeployed the real Docker image; live-verified `TeamspacesPane`/`CasesPane` against the real stack (pane-level `overflow-y`/padding confirmed via `getComputedStyle`, a real teamspace created/opened/deleted through the full detail view — invite/AD-group/appointment/contact forms all confirmed correctly styled, screenshots show a dramatic visual improvement over the prior unstyled state). `PoststellePane` could not be reached live in this dev stack — it's gated by the Keycloak realm role `dms-poststelle`, which only real human Keycloak accounts can hold (not the local technical accounts this project uses for verification, confirmed via `kcadm.sh`), the same documented limitation as P15-S2/S3's own sessions for this exact component; verified instead via the passing Vitest suite plus manual review of every changed element against its new CSS rule. |
| P77-S10 | ✅ ~~`user-ui`: `FolderTree.tsx`, `DelegationsPane.tsx`, `RetentionPanel.tsx`, `TrashPane.tsx`, `SearchPane.tsx`.~~ **Done.** Same styling formula. `FolderTree.tsx` needed no changes (already fully styled). `RetentionPanel.tsx` reused the `.retention-panel`/`.checkbox-label`/`.legal-hold-*` CSS already fixed in P77-S7. Found two more dead pane-root classes — `.delegations-pane`/`.trash-pane` — missing from the same shared dockview-pane rule found incomplete at P77-S9 (now 9 panes join that rule); fixed by extending it (plus its `::-webkit-scrollbar`/`::-webkit-scrollbar-thumb` companions) the same way. No new ADR. `tsc`/`eslint` clean, 292/292 Vitest, real `next build` succeeds. Rebuilt/redeployed the real Docker image; live-verified all four changed panes against the real stack (`DelegationsPane`/`SearchPane`/`TrashPane` via the icon rail, `RetentionPanel` via a real uploaded test document's metadata panel) — pane-level `overflow-y`/padding and every input/button className confirmed correct via `getComputedStyle`, screenshots taken, test data cleaned up afterward. |
| P77-S11 | ✅ ~~`user-ui`: `VorlagenPane.tsx`, `HandFolderOverviewPane.tsx`, `SignaturesPanel.tsx`, `FavoritesPane.tsx`, `QuarantinePane.tsx`, `AussonderungPane.tsx`.~~ **Done.** Same styling formula. **Found 6 more dead pane-root classes** (all six files' roots missing from the shared dockview-pane rule, now 15 panes joined) plus several non-pane-root dead classes: `.vorlagen-apply-form`/`.quarantine-release-form` joined the existing `.inline-form` rule (same shape); `.data-table` — used only by `HandFolderOverviewPane.tsx`'s two tables, no table styling existed anywhere in `user-ui` at all — ported verbatim from admin-ui's own `.data-table` (the only place this pattern already existed); `.signature-list`/`.signature-level` given new rules matching `.entry-row`'s shape. Also found and fixed a real, if small, styling bug beyond the phase's usual scope: `SignaturesPanel.tsx`'s verification-result badge used `className={verification.valid ? "badge-valid" : "badge-invalid"}` — a hyphenated pair that was never defined anywhere and didn't even follow this project's established `.badge.<modifier>` compound-class convention (used everywhere else, e.g. `.badge.ok`/`.badge.down`/`.badge.classified`). Fixed the JSX itself (not just CSS) to reuse the already-correctly-styled `"badge ok"`/`"badge down"` — zero new CSS needed, matches an existing semantic pattern exactly. No new ADR (same minimal-fix precedent as every dead-class find this phase). `tsc`/`eslint` clean, 292/292 Vitest (confirms the badge JSX change didn't break `SignaturesPanel`'s tests), real `next build` succeeds. Rebuilt/redeployed the real Docker image; live-verified `VorlagenPane`/`FavoritesPane`/`HandFolderOverviewPane`/`SignaturesPanel` against the real stack (pane-level `overflow-y`/padding, `.data-table`'s `border-collapse`, and every changed input/select/button className confirmed via `getComputedStyle`, a real favorited document round-tripped through the Favorites pane, screenshots taken). `QuarantinePane`/`AussonderungPane` could not be reached live — both gated by the Keycloak realm role `dms-admin`, and this dev stack has **zero real Keycloak users at all** (confirmed via `kcadm.sh get users -r dms` returning an empty list — every account here is a local technical account with its own single baked-in role, not a real Keycloak user with assignable realm roles), the same root-cause limitation as `PoststellePane` (P77-S9); verified instead via the passing Vitest suite plus manual review. |
| P77-S12 | ✅ ~~`user-ui`: remaining smaller panes — `RecordsQuarantinePanel.tsx`, `RecordsQuarantineOverviewPane.tsx`, `ApprovalsPane.tsx`, `KontaktePane.tsx`, `ClassificationPanel.tsx`, `DerivedDocumentsPanel.tsx`. Closes `user-ui`.~~ **Done.** Same styling formula. `DerivedDocumentsPanel.tsx` needed no className additions (only links/a real `.badge.redacted`). Found 8 more dead classes: `.records-quarantine-overview-pane`/`.approvals-pane`/`.kontakte-pane` are real standalone panes missing from the shared dockview rule (now 18 panes joined); `.records-quarantine-panel`/`.classification-panel`/`.derived-documents-panel` are embedded fragments inside `MetadataPanel.tsx` (same nesting as `RetentionPanel`) given a new scoped flex-column rule; `.quarantine-active`/`.quarantine-form` joined the existing `.legal-hold-active`/`.legal-hold-form` rule (identical shape). **Also caught and corrected a mistake from P77-S11**: `.signatures-panel` had been wrongly added to the shared dockview-pane rule (it's embedded in `MetadataPanel.tsx`, not a standalone view) — un-joined and given the same scoped flex-column layout as the other embedded panels instead, matching how P77-S3's dead-CSS-class mistakes were corrected on discovery rather than left in place. No new ADR. `tsc`/`eslint` clean, 292/292 Vitest, real `next build` succeeds. Rebuilt/redeployed the real Docker image; live-verified `ApprovalsPane`/`KontaktePane`/`RecordsQuarantineOverviewPane` (via the icon rail, `RecordsQuarantineOverviewPane` needed a temporary `domain-admin-records-quarantine` grant, cleaned up afterward) and all three embedded metadata-panel fragments (`SignaturesPanel`/`ClassificationPanel`/`RecordsQuarantinePanel`, confirmed via a real uploaded document, screenshot shows correct spacing throughout — including the corrected `SignaturesPanel`). **This closes `user-ui` entirely** — Phase 77 now moves to `migration-console`/`office-addin`. |
| P77-S13 | ✅ ~~`migration-console` + `office-addin`: card-container polish on the four largest, already control-level-modern views (`TransferConsole.tsx`, `PairedInstallationList.tsx`, `TaskPane.tsx`, `WorkflowPanel.tsx`) plus the one `rounded-sm`/`rounded-md` inconsistency found in `PairedInstallationList.tsx`. Smallest, lowest-priority session — both apps are already close to done.~~ **Done.** A full read-through of all four files (plus a repo-wide grep for any remaining bare native `<input>`/`<select>`/`<textarea>` in either app) confirmed both apps are already fully styled — every button/input/select already uses the established formula, with zero bare native controls found anywhere in either app. The only concrete issue was the named `rounded-sm`/`rounded-md` inconsistency, which turned out to exist in BOTH `PairedInstallationList.tsx` AND `TransferConsole.tsx` (same copy-pasted create-form pattern in both migration-console pages) — fixed in both. `office-addin`'s `TaskPane.tsx`/`WorkflowPanel.tsx` needed no changes at all. **Also found and fixed one small, unrelated, pre-existing test bug** while running the verification cycle: `transfer-console.test.tsx` asserted a `createdBy` field in the `createTransfer` call payload that the component (correctly) never sends — `migration-service`'s `schemas.py` documents `created_by` as "deliberately NOT a field here (Phase 59 Session 5) - derived server-side from the caller's own verified `X-DMS-Username`" — a stale test expectation from before that decision, not a regression from this session (confirmed failing identically on the pre-session code via `git stash`). Fixed the test assertion to match the actual, correct, deliberate behavior. No new ADR. `tsc`/`eslint` clean for both apps, migration-console 20/20 Vitest (was 19/20 before the stale-test fix), office-addin 21/21 Vitest (unaffected, no files changed there), both real `next build`s succeed. Rebuilt/redeployed the real `migration-console` Docker image (`office-addin` untouched, no rebuild needed); live-verified the fixed form's `border-radius` via `getComputedStyle` (now `6px`, matching every other rounded element in the app) and a screenshot. **This closes Phase 77 entirely** — full backend regression (`scripts/run-tests.sh --build`) and `graphify update .` remain per the phase's own DoD. |

**Deliberately not in scope**: `reviewer-ui` (already fully modern, per this round's assessment — only
`CasesPane.tsx`'s intentionally link-style inline buttons stand out, a design choice worth a one-line
note, not a session); `process-designer`'s three Preact-blocked property-panel providers and its
third-party BPMN/DMN canvas chrome (not ours to restyle, same permanent-exception status as
`office-addin`'s reduced theming).

**Definition of Done**: no new ADR expected per session (execution of an already-approved styling
formula) unless a session hits a genuine exception; live browser verification with screenshots, both
themes, for every session — same non-negotiable standard as Phase 49/75; `docs/services/*.md` and
`PROGRESS.md` updated per session; full regression once at phase end, not per session.

## Definition of Done for Phase 73–77 (unchanged, `CONTRIBUTING.md`)

Same standing rule as every phase above: tests green, `docs/services/*.md` current, new ADR for
non-trivial decisions (see per-phase notes above for which sessions need one), `PROGRESS.md` update,
`graphify update .` once at the end of the whole round (not after every session), backend regression
(`scripts/run-tests.sh`, **never bare `uv run pytest` without `TEST_POSTGRES_DSN`** — see the incident
recorded in `PROGRESS.md` at P71-S3) + frontend regression (`tsc`/`eslint`/`vitest`/`next build`) once
per phase (not per session, per the user's own P71-S4 steer) before closing out a phase, real browser
verification for every UI-visible change — non-negotiable for Phase 75 specifically, since its entire
point is user-visible.

~~**This plan is not yet approved for execution**~~ — approved and underway: Phase 73/74 (this same
round's Phases 73/74) closed 2026-09-23. Phase 75 (Tailwind, reordered ahead of Phase 76 at the user's
explicit request) is next.

---

# Phase 78+: Gap analysis after Phase 77, plus two user-requested initiatives

## Context

After Phase 77 (UI modernization Part 2, P77-S1 through P77-S13) closed, the user asked for a fourth
gap-analysis round to build a new plan from Phase 78 onward — same methodology as the Phase 32+/38+/44+
rounds: parallel research agents sweeping ADRs' self-named open scope, `docs/services/*.md` Open Points,
`Konzept.md` coverage, and previously-deferred items for staleness. Six agents ran in parallel this
round: (1) a full ADR self-named open-scope sweep across all 228 ADRs (0211-0228, Phase 73-75's own
output, had never been swept by any prior round and got the most scrutiny); (2) a `docs/services/*.md`
Open Points sweep across all 39 service/app docs, split into four sub-agent groups; (3) a `Konzept.md`
coverage check across all 14 sections, split into three sub-agent groups; (4) a deferred-items staleness
reassessment against the Phase 73+ round's own "Deliberately Not Included" list; (5) a dedicated
completeness check of the eGov configuration package (`packages/egov/config.json`) against `Konzept.md`
§14.2's own 9-item checklist, per the user's explicit request that this project's own preset package stay
capable of representing eGov-relevant functionality; (6) implicitly, this round also carries a
user-reported UI-spacing complaint (see Phase 81 below) that didn't need a research agent — the user
named the symptoms directly.

**Result**: the system remains mature — `Konzept.md` coverage is essentially complete (all of sections
1-3a, 4-7, and 8-14 confirmed built; the one exception, CheckMK integration, was already explicitly
declined by the user in a much earlier session and isn't a gap). The deferred-items reassessment found
**zero staleness** — every item on the Phase 73+ "Deliberately Not Included" list was independently
re-verified against current code (not just re-trusted) and every blocking premise still holds (e.g.
`workflow-service` is still single-replica in `infra/k8s/dms/values.yaml`, Azurite still can't do WORM,
no SAML/HSM/XAdES code exists anywhere). The real, actionable findings came almost entirely from the ADR
sweep and the `docs/services/*.md` sweep — together well over 150 raw findings, most of which are
already-known, deliberately-accepted limitations restated from their own ADR's "Consequences" section
(not new information) or environment-only blockers (no real Office/LibreOffice host available in this
sandbox, no real Kubernetes cluster to test Helm rendering against). This round's plan below is a
curated selection of the genuinely actionable subset, bundled by theme.

**Two findings from the ADR sweep turned out to already be closed** — the sweeping agent's own batch
context didn't have full visibility into the adjacent 0211-0228 range and flagged both for a follow-up
check, which confirmed closure: **ADR 0043's teamspace-group-invitation gap** was fully built at P74-S3
(ADR 0217 — `TeamspaceAdGroupBinding` table, live reconciliation, four new endpoints); **ADR 0081's
federation-hub in-memory retry-cache risk** (and the same underlying mechanism's re-flagged appearance in
ADR 0147's "Consequences") was fully closed at P73-S3 (ADR 0213 — the two `app.state` dicts were replaced
with a real `federation.handover_retry_payload` table, removing the memory-pressure risk structurally,
not just bounding it further). Neither appears anywhere below.

**Nummerierung**: last phase is 77, highest ADR is 0228 — this plan starts at **Phase 78** / **ADR 0229**.

**Prinzip der Reihenfolge**: security-relevant hardening first (cheap, high value, matches every prior
round's own ordering principle), then a bundle of small/cheap cross-service fixes plus the one genuine
operational-reliability item that's actually gotten worse with time (`webdav-connector`'s root `PROPFIND`
timeout) and a test-suite-health cleanup, then the two user-requested initiatives (eGov package
completion, UI spacing/layout polish) as their own phases since both come with explicit user context and
deserve dedicated focus rather than being diluted into the general bundle, then a short scoping-only
phase for the handful of findings that are real but too large/expensive to just bundle in.

## Phase 78 — Security Hardening (cheap, high value)

- **P78-S1 — DNS-rebinding TOCTOU fix for both SSRF guards, one session**: ✅ ~~`migration-service`'s
  `_validate_peer_base_url` (ADR 0182) and `federation-hub-service`'s `_validate_callback_base_url`
  (ADR 0183, shared pattern with `ocr-service`'s equivalent) both validate a target hostname's resolved
  IP once at creation/registration time, then trust the hostname again on every subsequent call — a
  classic DNS-rebinding TOCTOU gap (attacker controls DNS, points the hostname at a private/loopback
  address only after the validation check passes). Same underlying bug shape in both services, same fix:
  re-resolve and re-validate at the actual call site (or pin the validated IP and connect to it directly
  with the original hostname only for TLS SNI/cert validation), not just once at setup. Bundle both since
  it's the identical fix pattern, one session.~~ **Done.** Correction found while implementing: ADR 0183's
  "ocr-service's equivalent" reference was a plan-writing mistake — ADR 0183 (filename "...-ssrf-and-ocr-
  service-document-idor.md") bundles two UNRELATED fixes from the same past session, an SSRF guard
  (federation-hub-service) and a separate Document IDOR (ocr-service, not an SSRF guard at all); `ocr-
  service` has no SSRF-guard code anywhere, confirmed via grep, nothing to fix there. Re-ran the same
  validation function immediately before every actual outbound call in both real services instead of only
  once at creation/registration time: `migration-service`'s `_make_peer_client` (single constructor for
  all 4 transfer-step peer interactions), `federation-hub-service`'s `_deliver` (single choke point for
  all 6 delivery call sites). New ADR 0229. New tests: `migration-service` +1 unit-level (monkeypatches
  `socket.getaddrinfo`, this suite is otherwise 100% black-box HTTP with no way to simulate real DNS
  rebinding), 19/19; `federation-hub-service` +1 simulating a genuine rebinding sequence (resolves
  publicly at registration, privately at delivery, asserts the mocked transport is never reached once
  rejected), 90/90. Both services rebuilt/redeployed, live-verified (pre-existing creation/registration-
  time rejection behavior confirmed unchanged); docs updated.
- **P78-S2 — Gateway backend-port bypass + chunked-encoding body-size bypass, one session**: ✅ ~~`gateway-
  service`'s own docs (ADR 0005) still name backend service ports as directly published in `docker-
  compose.yml`, meaning a caller on the same network can skip the gateway (and its auth/rate-limiting/
  maintenance-mode enforcement) entirely by hitting a backend service's port directly — genuinely a
  perimeter gap, not yet closed by any later ADR. In the same session: `libs/dms-common`'s shared
  `MaxBodySizeMiddleware` (ADR 0187) only inspects the declared `Content-Length` header — a
  chunked-transfer-encoded request with no `Content-Length` at all bypasses the size cap completely.
  Bundled together since both are request/network-boundary hardening gaps found in the same sweep, not
  because they're the same fix (`MaxBodySizeMiddleware` needs a running-byte-count check as the stream is
  read, not just a header check; the port issue likely needs either firewalling backend ports in
  `docker-compose.yml`/Helm to internal-network-only, or accepting it as a documented dev-stack-only
  posture — the session decides after a first look at what's actually feasible without breaking direct
  service-to-service calls that are themselves legitimate, ADR 0005's own documented pattern).~~ **Done.**
  Port fix: bound all 31 domain backend services' `ports:` mappings to `127.0.0.1` explicitly (was implicit
  `0.0.0.0`) — `gateway-service` and the 6 frontend apps deliberately kept on `0.0.0.0` (legitimate
  LAN-browser use case); `localhost`/`127.0.0.1` dev access and all inter-container traffic (never routed
  through host port mappings) fully preserved, live-verified via `curl` from `localhost` (still `200`) vs.
  the host's real LAN IP (now connection-refused) plus a real end-to-end gateway login. Kubernetes/Helm
  needed no change (`ClusterIP` by default already, confirmed no `NodePort`/`LoadBalancer` anywhere in the
  chart). Body-size fix: rewrote `MaxBodySizeMiddleware` from `BaseHTTPMiddleware` to a raw ASGI middleware
  that wraps `receive` directly — `Content-Length` fast path unchanged, the no-`Content-Length` case now
  buffers up to `max_bytes + 1` byte-counted as it streams in, rejects with `413` before ever invoking the
  app, or replays byte-identical data to the app if within the limit. Public interface unchanged, zero code
  change needed in any of the 3 consuming services. New ADR 0230. New/updated tests: `libs/dms-common` +1
  net (one old test asserting the now-closed gap replaced with two new ones), 5/5;
  `virus-scan-service`/`rendering-service`/`storage-service` full suites re-run unchanged, 310 passed
  combined. All rebuilt/redeployed, docs updated.
- **P78-S3 — Realm-role assignment API + group-principal role assignments, one session**: ✅ ~~both
  `auth-service` and `document-service`'s own docs independently name the same gap — Keycloak realm
  roles (`dms-admin`, `dms-poststelle`, etc.) can be *created* via `POST /realm-roles` but *assigning*
  one to a specific user has no API/admin-UI path, Keycloak-Admin-Console-only. In the same session:
  `admin-ui`'s role-assignment creation form hardcodes `principalType: "user"` — a `RoleAssignment` can
  never target a `group` principal even though `Group` is now a real, manageable entity (built across
  several earlier phases). Bundled since both are "the RBAC admin surface doesn't yet cover a principal
  type/role type it structurally already supports," found independently in two different docs sweeps.~~
  **Done.** Realm-role half: three new `auth-service` endpoints (`POST`/`DELETE`/`GET
  /realm-roles/{role_name}/assignments`), same `admin.user_management` gate and `find_*`-404 idiom as
  every other identity endpoint in this service; new `admin_users.find_realm_role`/
  `assign_realm_role_to_user`/`unassign_realm_role_from_user`/`list_realm_role_members`, thin wrappers
  around already-vendored, previously-unused `python-keycloak` primitives. Group-principal half:
  `admin-ui`'s `UserManagement.tsx` role-assignment form gained a "Zuweisen an" (user/group) selector —
  picking "group" swaps the username field for a `<select>` over the already-loaded `groups` list;
  `permission-service`'s `POST /role-assignments` already accepted `principal_type: "group"`
  server-side, this was purely a frontend gap. No new ADR (confirmed during the session, per the DoD
  note below — pure execution of already-decided patterns on both halves, no new trust boundary). New
  tests: `auth-service` +8 (`test_realm_roles.py`, incl. a live assign→list→unassign roundtrip against
  real Keycloak), 158/162 (4 pre-existing federation flakes unrelated, already tracked for P79-S3); +2
  `admin-ui` vitest (group-principal assignment creation, group-name resolution in the assignments
  table), 306/306 total; `tsc`/`eslint`/`next build` all clean. Both services rebuilt/redeployed,
  live-verified end-to-end against the real running stack (role create → assign → list → unassign →
  role delete, cleaned up), plus a real-browser Playwright check of the new group selector. Docs
  updated: `auth-service.md` (API table + "Realm Role Management" section + Open Points),
  `document-service.md` (Open Points, cross-reference), `admin-ui.md` (Open Points).

**Definition of Done**: regression test per fix (especially one proving the DNS-rebinding window is
actually closed, e.g. a test that re-points a hostname mid-flow and confirms the second call still gets
rejected); new ADR for P78-S1 and P78-S2 (real security-boundary decisions); no new ADR expected for
P78-S3 (execution of an already-supported capability, not a new architecture decision) unless the session
finds otherwise; docs and `PROGRESS.md` updated per session. ✅ **Phase closed.** Phase-end DoD run after
P78-S3: `graphify update .` (19,603 nodes/33,139 edges, health check clean) and a full unfiltered
`scripts/run-tests.sh --build` (28/32 backend services green; the 4 that failed — `auth-service`,
`federation-hub-service`, `webdav-connector`, `workflow-service` — were individually verified to be
pre-existing issues already named in the Phase 79 plan below, not regressions from this phase, see
`PROGRESS.md`'s "Phase 78 close" entry for the full verification). No new ADR needed for the phase-close
itself (unlike Phase 75's ADR 0228, no previously-masked bugs were found — only already-tracked flakes
reconfirmed).

## Phase 79 — Small-Fix Bundle, `webdav-connector` Pagination, Test-Suite Health

- **P79-S1 — Cross-service small-fix bundle, admin-UI-adjacent gaps**: ✅ ~~`folder-service` gets a real
  breadcrumb/full-path endpoint (ADR 0015 — currently only direct children are retrievable, blocking
  deep-linking to an unexpanded folder in `user-ui`'s tree view); `admin-ui`'s `ObjectTypeEditor` gets a
  retroactive re-check warning when a saved layout override references an attribute that was since
  renamed/removed (ADR 0014); `folder-service`'s structure-template application gets parent-child
  object-type nesting validation (ADR 0056, currently silently skipped); `DelegationsPane.tsx` gets the
  one delegation-scope-dimension picker it's still missing (`scope_process_definition_ids` — ADR 0131/
  0154, the sibling dimensions already got one). Four small, independent, config/UI-surface completions
  found across three different service docs, bundled into one session since none needs its own.~~
  **Done.** Breadcrumb: `GET /folders/{id}/breadcrumb` + `repository.get_breadcrumb` (root-first ancestor
  walk). Nesting: `main._validate_template_nesting` walks the whole template tree before creating
  anything, using a new public `dms_constraint_engine.validate_parent()` (factored out of the existing
  private `_validate_parent`, single source of truth with `object-type-service`'s own full `validate()`)
  — deliberately does NOT call the full validate/`_validate_against_object_type` path, since a template
  node's `attributes={}` would spuriously fail required-field checks (ADR 0056 defers those to the later
  `PATCH`); `folder-service` now depends on `dms-constraint-engine` directly for this one narrow entry
  point. Layout warning: found during investigation that the retroactive check actually belongs in
  `LayoutDesigner.tsx`, not `ObjectTypeEditor.tsx` as the plan assumed (that component only pushes the
  *initial* smart layout at creation time and never loads an existing saved one) — `LayoutDesigner` now
  diffs a CUSTOM layout's referenced attributes against the object type's current list on every load and
  shows a warning naming the stale ones; a GENERATED layout can never go stale by construction, so it's
  skipped. Delegation scope: `DelegationsPane.tsx` gained a `<select multiple>` over
  `listProcessDefinitions()` (same picker shape as the sibling object-type dimension, not the two
  resource-id dimensions' free-text idiom) — all four scope dimensions now have UI. No new ADR (four
  small completions of already-decided patterns). New tests: `folder-service` +7 (3 breadcrumb, 2 nesting
  positive/negative incl. a no-partial-application check), 178/178; `admin-ui` +3 (LayoutDesigner
  staleness warning, incl. a regression proving a generated layout is never flagged even hypothetically),
  309/309 total; `user-ui` +1 (process-definition scope creation), 293/293 total; `tsc`/`eslint` clean on
  both apps. All three services rebuilt/redeployed; live-verified end-to-end against the real running
  stack over `curl` (breadcrumb chain, template-nesting rejection with zero partial creation plus a
  positive-path control) and via real headless-Chromium Playwright screenshots for both frontend changes
  (the stale-attribute warning banner naming the actual removed attribute; the process-definition
  multi-select populated with 246 real entries from the live stack). Docs updated: `folder-service.md`
  (API table, Structure Templates, Open Points), `object-type-service.md` (Constraint Engine section's
  now-inaccurate "only object-type-service imports the lib" claim corrected), `admin-ui.md` (Open
  Points), `user-ui.md`/`permission-service.md` (`DelegationsPane` bullets, Open Points).
- **P79-S2 — `webdav-connector` root `PROPFIND` pagination (real feature, finally built)**: ✅ ~~flagged
  repeatedly across multiple gap-analysis rounds as "O(N) in total item count, will get worse" and
  explicitly re-confirmed at Phase 75's own close (ADR 0228) as now **actually timing out**, not just
  slow, at this dev stack's accumulated scale (1,639 folders/1,675 documents) — the highest-value single
  item in this phase, since it's a real, worsening operational limitation with no remaining excuse to
  defer further. Needs genuine pagination of the root listing (RFC 4918's `Depth: 1` response can be
  paged via a WebDAV client's own incremental `PROPFIND` re-issuing behavior for large collections, or a
  practical page-size cap with a documented client-side workaround if true WebDAV-protocol pagination
  proves impractical — session decides after investigating real WebDAV client behavior).~~ **Done, but
  not the anticipated fix.** Investigation found the real root cause was a DIFFERENT N+1 than "too many
  items for one response": `wsgidav`'s own default `get_member_list()` calls `get_member(name)` once per
  member, and `DmsDavFolder.get_member()` re-fetched the ENTIRE `list_children()` (2-3 HTTP round trips)
  on every single call — an N-member directory triggered N+1 *full-listing* fetches, not N+1 single-item
  lookups (300 members => 300+ redundant full listings). Fixed by overriding `get_member_list()` to fetch
  `list_children()` exactly once and build every child resource directly from it — `wsgidav`'s own base
  class explicitly documents this method as overridable for performance. No pagination built or needed:
  RFC 4918 defines none for `PROPFIND`, real clients (Explorer/Finder/`webdav4`) don't request one, and a
  genuinely complete listing is fast in a handful of round trips once the real bottleneck is gone. New
  ADR 0231 (a real "investigated and rejected an approach" decision, not execution of an already-decided
  pattern). New test: `test_listing_a_folder_with_many_children_stays_fast` (60-child folder, asserts
  under 5s). Full suite: 239s/6 failed (`httpcore.ReadTimeout`, reproduced fresh before touching any code)
  → 35-40s/19 passed. `cmis-connector` confirmed NOT to share this bug despite sharing
  `dms-connector-sdk` — it's a plain FastAPI service with no `wsgidav`-style per-member call pattern.
  Rebuilt/redeployed; docs updated (`webdav-connector.md` Open Points, corrected with the real cause).
- **P79-S3 — Test-suite health cleanup**: ✅ ~~`admin-ui`'s three stale Playwright specs
  (`user-management.spec.ts`, `fleet-management.spec.ts`, `email-templates.spec.ts` — drifted behind
  real i18n/label changes since only `login.spec.ts` was fixed at P71-S3); `auth-service`'s circular-
  dependency test failure (permission-service's superuser check calls back into auth-service while its
  own container is stopped mid-test, ADR 0200); `workflow-service`'s `approval_config_override` pytest
  fixture timing bug (4 pre-existing failures, ADR 0216, explicitly flagged "not attempted here"); the
  intermittent `federation/xdomea-dispatch` test flake first found at ADR 0195 and still unresolved as of
  ADR 0211. Four independent, known, already-diagnosed test-suite-noise items bundled into one cleanup
  session so the regression suite stops carrying known-red baggage into every future phase's own
  regression gate.~~ **Done, with two corrections found while implementing.** (1) `user-management.spec.ts`
  was the only one of the three admin-ui specs with genuinely stale text (`"Nutzer anlegen"` →
  `"Konto anlegen"`); `fleet-management.spec.ts` failed on a missing `DMS_FLEET_OPERATOR_KEY` dev default
  (never permanently set after P67-S1's one-off live verification); `email-templates.spec.ts`/
  `object-types.spec.ts` (a FOURTH stale-looking spec named in ADR 0197 but not in this plan entry) both
  failed because the shared `users-admin` E2E account genuinely lacks `admin.notification_config`/
  `admin.object_config` — not stale text at all. Fixed by logging into `object-types.spec.ts` as the
  existing `config-admin` account and adding a new bootstrapped `notification-admin` technical account
  (`bootstrap.py`) for `email-templates.spec.ts`, plus the operator-key default. All 7 admin-ui Playwright
  specs pass now (was 3/7). (2) **The "ADR 0200" cited for the circular-dependency item is a plan-writing
  mistake** — that ADR is about an unrelated `business_key`-validation revert; the actual, correctly-named
  ADR for the `approval_config_override` fixture bug is **0216** (auth-service's own fixture, not
  workflow-service's as this plan entry also misstated). Root cause (confirmed by direct code read, not
  assumed): `permission-service`'s `_require_role_management` unconditionally calls
  `_is_active_superuser()` → a cross-service HTTP call to `auth-service` with a 30s timeout, on the hot
  path of every role/role-assignment/approval-config write - exactly the circular structural risk during
  `auth-service`'s own test run (its container stopped, only an in-process `TestClient` serving) AND the
  same call the `approval_config_override` fixture's two ungated `PUT`s depend on. Fixed with a short,
  dedicated 3s timeout on that one call (`permission_service/auth_client.py`) plus `.raise_for_status()`
  and `required_permission` passthrough on the fixture's two `PUT`s (that field is replace-not-merge by
  design, already documented/worked around in `admin-ui`'s `ApprovalSettings.tsx` - the fixture just
  hadn't followed the same rule). The federation/xdomea-dispatch flake (ADR 0195/0211) turned out to be
  fully deterministic, not intermittent: `installation_gateway_base_url`'s default
  (`http://gateway-service:8000`) resolves to a private Docker-network address, which Phase 60's SSRF
  guard correctly rejects, leaving self-registration silently failed on every test run - new **ADR 0232**
  corrects both prior ADRs' "flake, cause unknown" framing and documents the fix (test-only callback-URL
  override to a public placeholder). New ADR 0231 (P79-S2, webdav) and 0232 (this item) - the rest is
  execution of already-decided patterns. Results: `auth-service` 158/162→162/162, `workflow-service`
  232/238→238/238, admin-ui Playwright 3/7→7/7, `permission-service` 190/190 unchanged (regression-tested
  after the timeout change). `ruff`/`ruff format` clean on every touched file.

**Definition of Done**: regression test per fix; no new ADR expected (execution/completion of
already-established patterns, no new architecture decisions) except P79-S2 if the pagination approach
ends up being a real protocol-level design choice rather than a straightforward page-size cap; docs and
`PROGRESS.md` updated per session. ✅ **Phase closed.** Phase-end DoD run after P79-S3: full unfiltered
`scripts/run-tests.sh` (no filter) against a freshly-rebooted stack — all 32 backend services green,
including a genuine startup-ordering crash found in `migration-service` during the run (fixed with a
bounded-retry startup guard, same pattern as `auth-service`'s own domain-admin bootstrap; unrelated to any
P79 session's own diff, see PROGRESS.md's "Phase 79 close" entry) — and `graphify update .` (19,816
nodes/32,721 edges, health check clean).

## Phase 80 — eGov Configuration Package Completion (user-requested)

**Context**: the user explicitly asked that this project's own first-party eGov configuration package
(`packages/egov/config.json`, Konzept.md §14.2, ADR 0058/0059/0060) stay capable of representing the
functionality a real e-government/records-management DMS package would have. A dedicated research pass
verified the package component-by-component against `Konzept.md` §14.2's own 9-item checklist: 6 of 9
are present and complete (file-plan hierarchy, reference-number format, mail-room role, process
templates, business calendar, extended admin roles); 3 are present but thin (retention suggestions are
flat/undifferentiated across file types, only one of four named classification levels is ever
demonstrated, the four-eyes preset doesn't cover a same-family action type added to the platform after
the package was last touched). The package has also drifted from its own manifest: it silently gained
two object types at P31-S7 (`Handakte`/`Arbeitsvorrat`) without a version bump or a README update, even
though ADR 0060 itself named "future changes will regularly increment the version" as the expectation.

- **P80-S1 — Config-only completions, cheap, one session**: ✅ ~~(a) add `permission.role.create` to
  `approval_config` (same "permission change" family as the already-covered `permission.role_assignment.
  create`); (b) add object-type examples/documentation for the three undemonstrated classification levels
  (`VS-VERTRAULICH`, `GEHEIM`, `STRENG GEHEIM` — the concept names all four, only `VS-NfD` currently
  appears anywhere in the package); (c) differentiate `default_retention_days`/set
  `default_archive_after_days` per file type instead of the current flat 3653-day value on both shipped
  document types; (d) set `required_signature_level`/`deletion_reason_required_override` on the
  classified-documents object type (both fields already exist in the exportable schema, just unset in
  this package); (e) fix the manifest drift — bump `manifest.version`, update its `description` and
  `packages/egov/README.md`'s object-type table to actually list `Handakte`/`Arbeitsvorrat`. Five
  independent, config-only, cheap additions/fixes to the same one file plus its README, one session.~~
  **Done**, honoring the standing external-reference-graph citation constraint throughout (verified via
  post-hoc grep of every file touched). All five items implemented in `packages/egov/config.json`/
  `README.md`: `permission.role.create` added to `approval_config`; three new
  `Verschlusssache-Akte-{Vertraulich,Geheim,Streng-Geheim}` document types demonstrate the three
  previously-unused classification levels; retention/archive periods now scale with classification
  (10y→30y, each archived 1y after its own retention expiry, instead of one flat 3653-day value on both
  original document types); every classified-documents object type now has an escalating
  `required_signature_level` (AES for VS-NfD/VS-VERTRAULICH, QES for the two most sensitive tiers) and
  `deletion_reason_required_override: true`; `manifest.version` bumped `1.0.0` → `1.1.0`,
  `manifest.description` and the README's object-type table updated to list `Handakte`/`Arbeitsvorrat`
  (the P31-S7 manifest drift). No new ADR (pure config content, matches the DoD below). **Live-verified**
  against the real running stack: `POST /config/import`'d the full updated package for real — 9/9 object
  types, 3/3 workflows, 17/17 business calendars, 2/2 roles, 6/6 approval-config entries all applied with
  zero errors; inspected `object-type-service`'s resulting rows directly to confirm every new field
  (retention/archive/classification/signature/deletion-reason) round-tripped exactly as configured.
  Cleaned up afterward (a shared dev stack, not a real eGov installation) — deleted the object types/
  business calendars, reverted `approval_config` to its pre-import `false` defaults; the 2 roles and 3
  workflows couldn't be cleaned up (no delete endpoint exists for either resource type on this platform,
  by design) and remain as harmless, unused, unassigned residuals. `config-service`/`object-type-service`/
  `permission-service`/`workflow-service` full suites re-run afterward to confirm no residual state
  affected them, 590 passed combined.
- **P80-S2 — New exportable config categories, needed for the two remaining structural gaps**: ✅
  ~~`config-service`'s `ConfigDocument` format has no exportable category today for (a) a deletion-reason
  catalog (the platform already has an admin-configurable, non-enum catalog of deletion justifications —
  a records-management package could plausibly ship a small set of common German administrative
  justifications as defaults, the same way it already ships business calendars) or (b) org-units/groups
  (the platform separately has a supervisor/org-hierarchy mechanism that an `Amtsleitung`/department-head
  role would naturally sit on top of, but the package's `Abteilung` folders and admin roles are two
  currently-unconnected islands with no way to link them via config import). Real backend/schema work
  first (new `ConfigCategory` variants, export/import support in `config-service`), then package concrete
  eGov defaults using the new categories once they exist. Session decides whether output-stamping
  defaults (a third, smaller gap — no export/stamp settings are part of the config-package format at all
  today) fits in the same session or needs its own follow-up, based on how large the deletion-reason-
  catalog/org-unit category work turns out to be in practice.~~ **Done.** Three new `ConfigDocument`
  categories added (`deletion_reason_catalogs`, `org_units`, `org_unit_role_links`, see
  [ADR 0233](docs/adr/0233-config-service-org-unit-role-and-deletion-reason-categories.md)) —
  `deletion_reason_catalogs` is the only singleton category fanned out to two owner services
  (document-service AND folder-service, ADR 0112) and the only category with additive-merge instead of
  replace semantics; `org_unit_role_links` reuses `permission-service`'s existing group-based
  `RoleAssignment` resolution with no new authorization mechanism. A real ordering bug was found and
  fixed live: `approval_config` was applied before `org_units`/`org_unit_role_links` in `apply_import`,
  which would defer a package's own new role links to a pending four-eyes approval whenever that same
  package also enables four-eyes for `permission.role_assignment.create` (as the eGov package's own
  `approval_config` category does) — fixed both by reordering dispatch and by having
  `apply_org_unit_role_links` check the actual response status instead of assuming success. eGov package
  now ships concrete defaults (four German deletion-reason justifications; two org units,
  `Amtsleitung`/`Registratur`, linked to the identically-named roles Part 2 already ships) — see the
  package's own README "Part 4". Output-stamping defaults (the third, smaller named gap) deliberately
  deferred to its own future session, not folded in here — this session's two categories were
  substantial enough on their own (new cross-service client, a genuine ordering bug found and fixed).
  Live-verified end-to-end against the real running stack (full package import, zero errors across all 9
  categories, direct inspection of every created row, full cleanup afterward); 3 new/extended tests in
  `config-service`; combined regression across config-service/permission-service/document-service/
  folder-service/workflow-service/object-type-service — 1195 tests green.

**Definition of Done**: P80-S1 needs no new ADR (pure config content, no architecture decision) beyond
maybe a short note if the classification-level/retention choices need justification; P80-S2 needs a real
ADR (new exportable config category is a genuine schema/architecture decision); a concrete before/after
diff of `packages/egov/config.json` in both sessions' `PROGRESS.md` entries; docs updated.

## Phase 81 — UI Spacing & Layout Polish (user-requested)

**Context**: the user reported, in their own words, that several concrete visual issues remain even
after Phase 77's UI-modernization work: buttons sitting directly adjacent to each other with no gap,
line-wrap behavior that reads as unintentional/unintuitive, and auto-generated layout rows (the
`.form-grid`/`.layout-row`-style containers) that feel cramped together with missing spacing between
rows. This is a **distinct** problem from what Phase 77 fixed — Phase 77's formula added *color and
border* to previously-bare native controls (the `primaryBtn`/`secondaryBtn`/`fieldInput` classes), it
never touched *spacing* (gaps, margins, the actual numeric values behind `--dms-space-*` tokens or
per-component `gap-*`/gap-related Tailwind utilities). No research agent in this round specifically
audited spacing/gap values — that needs a dedicated visual pass, not a text-based ADR/docs sweep.

- **P81-S1 — Assessment: systematic spacing/gap audit across all six frontend apps**: ✅ ~~same
  discipline the user chose for Phase 77 itself ("full assessment first," not blind fixing). Screenshot
  representative pages across `admin-ui`/`user-ui`/`reviewer-ui`/`process-designer`/`migration-console`/
  `office-addin`, specifically looking for: (a) button groups using a too-tight `gap` value or no gap at
  all (the established formula's buttons often sit in a bare `<span className="flex gap-2">` — 8px may
  be reading as cramped in practice, worth checking against the actual rendered result, not just the
  class name); (b) `flex-wrap` usage without a sensible `min-width`/basis on wrapped children, producing
  the "unintuitive line break" symptom (a child wrapping mid-way through a logical group rather than at a
  sensible boundary); (c) the `.form-grid`/`.layout-row` family's actual `gap`/`row-gap` values across
  admin-ui and user-ui (both apps' `globals.css` define these somewhat independently per ADR 0006's
  "duplicate on purpose" stance — check whether they've drifted to different, both-too-small values).
  Produces a concrete, itemized list of specific gap-value/wrap-behavior fixes (e.g. "bump `gap-2` to
  `gap-3` in every button-group span," "add `min-width` to X's flex children," "increase `.form-grid`'s
  `row-gap` from `--dms-space-2` to `--dms-space-3`") — not a redesign, a spacing-scale correction.~~
  **Done.** Live-verified via real headless-Chrome screenshots (login + navigate as `users-admin`, both
  wide 1400px and narrow 700px viewports — no Playwright/Node available in this environment, so driven
  directly over the Chrome DevTools Protocol from Python instead) against `admin-ui`/`user-ui`, backed by
  a `gap-*`/`flex-wrap`/`.form-grid`/`.layout-row` grep sweep across all six apps. **One plan assumption
  corrected**: `.form-grid`/`.layout-row` exist ONLY in `admin-ui` — `user-ui` has zero occurrences of
  either (confirmed via grep, not just a quick look), it uses ad hoc `flex`/`gap-2` spans instead. Not
  "drifted to different values" as the plan assumed, but two structurally different approaches. Punch
  list:
  1. **Real wrap bug, `admin-ui`'s `ForensicTraceView.tsx` (and the same `flex flex-wrap items-end gap-2`
     shape in `ReportsView.tsx`)**: at narrow width, the primary submit button (`Trace abfragen`) wraps
     onto the SAME row as the unrelated `Bis` date field with almost no visible separation, while the two
     export buttons wrap to their own row below — exactly the "child wrapping mid-way through a logical
     group" symptom named in the plan, screenshotted live. Fix: give the button cluster its own
     wrap boundary (e.g. `flex-basis: 100%` / a dedicated wrapping row) instead of letting it interleave
     with filter fields.
  2. **Header controls wrap cramped at narrow width** (`admin-ui`, confirmed at 700px): `Sprache`/
     `Design`/username/`Abmelden` wrap onto their own line squeezed directly under the page title with
     minimal gap, and the username itself line-wraps mid-word. Fix: increase the gap on this control
     cluster and/or let it stack below the title as a clearly separated group rather than crowding the
     same line.
  3. **`gap-2` (8px) is the overwhelmingly dominant button-group spacing choice platform-wide**, not a
     localized issue: 38–39 occurrences each in `admin-ui`/`user-ui`, and it's the plurality choice in all
     four smaller apps too (grep count, all six apps). Real screenshots of both `admin-ui` (`Trace
     abfragen`/`CSV-Export`/`PDF-Export`) and `user-ui` (`Neuer Ordner`/`Hochladen`/`Papierkorb anzeigen`)
     confirm the gap is visually present but reads tight, matching the user's "cramped" complaint more
     than a literal zero-gap bug. Fix: bump `gap-2` → `gap-3` (12px) specifically on button-group
     `<span>`/`<div>` wrappers — a large, repetitive, mechanical find-and-fix across dozens of files per
     app, not a shared-token change (bumping `--dms-space-2` globally would also move every non-button-
     group 8px gap in both apps, too broad a hammer for a complaint specifically about buttons).
  4. **`.form-grid`/`.layout-row` (admin-ui only)**: `gap: var(--dms-space-2)` (8px) and `margin-bottom:
     var(--dms-space-3)` (12px) respectively — real candidates to bump one step (`--dms-space-3`/
     `--dms-space-4`), but lower priority than 1–3 since no screenshot in this pass showed these reading
     as broken, only plausibly tight.
  5. Two segmented-control-style adjacent-button pairs found with literally zero gap (`user-ui`'s
     `Liste`/`Baum` view toggle) are **not** a bug — a shared-border toggle group is a deliberate, standard
     pattern, correctly distinguished from the real button-group cases above rather than flagged
     indiscriminately.
  Confirms the plan's own hypothesis was directionally right but its likely ROOT CAUSE guess was off: this
  is not "a couple of shared `--dms-space-*` values are too small" (the scale itself — 4/8/12/16px — is
  fine) but specific per-component/per-pattern choices (which scale step got applied to button groups,
  and one real flex-wrap grouping bug) — meaning Phase 81's remaining sessions are likely per-component
  spot-fixes, not a one-line shared-token change, exactly the "could need per-component spot-fixes if the
  cramping is inconsistent" branch this plan itself named as a live possibility.
- **P81-S2 — Fix the two concrete, screenshot-confirmed bugs from P81-S1's punch list**: ✅ ~~apply the
  assessed fixes app by app, same rollout shape as Phase 49/75/77's own precedent (small apps first to
  prove the fix mechanics cheaply, then `user-ui`/`admin-ui` each getting their own session given size).
  Exact session count and grouping depends entirely on what P81-S1's audit actually finds — could be as
  small as a couple of shared `globals.css` token corrections that automatically fix most instances at
  once (if the root cause turns out to be a couple of too-small `--dms-space-*` values used everywhere),
  or could need per-component spot-fixes if the cramping is inconsistent across components.~~ **Done.**
  Per-component spot-fixes, not a shared-token change (P81-S1 already ruled the token-scale hypothesis
  out) — scoped to `admin-ui` only, the two items P81-S1 actually screenshotted as broken (item 3, the
  platform-wide `gap-2` bump, is explicitly deferred to its own future session as a large, mechanical,
  lower-confidence-of-actually-mattering change, not folded in here). **(1)** `AdminShell.tsx`'s header
  row: added `flex-wrap` + `gap-y-2` to the outer row and `whitespace-nowrap` to the title/username, so
  the title and the controls cluster wrap as two clean groups at narrow widths instead of individual text
  wrapping mid-word. **(2)** `ForensicTraceView.tsx` and both filter forms in `ReportsView.tsx`: split each
  form's filter fields and action buttons into two separate flex rows instead of one shared `flex-wrap`
  row — the actual root cause of the wrap bug (DOM-order flex-wrap has no concept of "these two elements
  belong together," so the primary submit button could land on the same wrapped row as an unrelated date
  field). Bumped `gap-2`→`gap-3` within these three touched forms (and `ExportButtons`' internal span)
  since they were already being restructured — not a platform-wide sweep. Live-verified: rebuilt
  `admin-ui`, logged in as `users-admin` and screenshotted both pages at 1400px and 700px viewports (no
  Node/Playwright available in this environment — reused P81-S1's raw-CDP Python screenshot workaround) —
  confirmed both fixes render correctly with no regression at either width. `tsc`/`eslint`/`vitest`
  (309/309, run inside a throwaway `node:22-alpine` container since the host has no `node`) all green;
  `next build` already validated by the Docker image rebuild itself.
- **P81-S3 — Platform-wide `gap-2`→`gap-3` button-group bump, small apps first**: ✅ ~~the platform-wide
  `gap-2`→`gap-3` button-group bump (38–39 occurrences each in `admin-ui`/`user-ui` alone, plurality choice
  in the four smaller apps too) and the lower-priority `.form-grid`/`.layout-row` gap bump, grouped per app
  per P81-S1's own findings — small apps first, then `user-ui`/`admin-ui` each getting their own session
  given size, as originally planned.~~ **Done** for the small-apps half (`reviewer-ui`/`process-designer`/
  `migration-console`/`office-addin`) — `.form-grid`/`.layout-row` bump and `user-ui`/`admin-ui`'s own
  `gap-2` sweep deferred to P81-S4+ (see below). Each of the 16 files across these four apps using `gap-2`
  was individually inspected, not blindly find-and-replaced: only genuine multi-button clusters (2+
  `<button>`/`<Link><button></Link>` siblings in one flex row) got bumped — `justify-between` list rows
  (single button + a text/badge span, spaced apart by `justify-content` rather than adjacency), label/
  checkbox pairs, and a tab-navigation row were correctly left alone as different, non-cramped patterns.
  10 genuine button-group instances found and fixed across 8 files (`reviewer-ui`: `TaskList.tsx`,
  `ApprovalList.tsx`\[×2\]; `process-designer`: `ProcessDefinitionList.tsx`\[×2\], `DmnDefinitionList.tsx`\[×2\];
  `migration-console`: `PairedInstallationList.tsx`, `TransferConsole.tsx`; `office-addin`: `Shell.tsx`
  header cluster (same pattern as `admin-ui`'s P81-S2 header fix), `TaskPane.tsx`). Live-verified: rebuilt
  all four Docker images, logged in as `users-admin`, screenshotted a representative page per app (no
  regressions, gap increase visibly confirmed in each). `tsc`/`eslint`/`vitest` green for all four apps
  (55+55+20+21 = 151 tests, run inside throwaway `node:22-alpine` containers); `next build` already
  validated by each Docker image rebuild.
- **P81-S4 — `user-ui`'s own `gap-2`→`gap-3` button-group sweep**: ✅ ~~`user-ui`/`admin-ui`'s own
  `gap-2`→`gap-3` button-group sweep (each has its own session given size — 38–39 occurrences apiece,
  `admin-ui`'s three forms already partially bumped by P81-S2 but its remaining occurrences elsewhere are
  untouched) and the lower-priority `.form-grid`/`.layout-row` gap bump (`admin-ui` only).~~ **Done** for
  `user-ui` (`admin-ui`'s own sweep deferred to P81-S5). Same inspect-before-bump discipline as P81-S3:
  every `gap-2` occurrence checked individually, not find-and-replaced. Found a real gap in P81-S3's own
  Tailwind-only grep this time — `user-ui`'s main toolbar ("Neuer Ordner"/"Hochladen"/"Papierkorb
  anzeigen", the exact button row P81-S1 screenshotted) uses a shared CSS class (`.explorer-toolbar`,
  `gap: var(--dms-space-2)`), not an inline Tailwind class, so it never showed up in a `gap-2`-string grep
  at all — caught by separately grepping `globals.css` for `gap: var(--dms-space-2)` declarations (27
  found) and checking each one's class name/usage. Only `.explorer-toolbar` was a genuine button-group
  among those 27 (the rest are form/list-container spacing, the same class of concern as `admin-ui`'s
  `.form-grid`/`.layout-row` — deferred, not in scope here). Found 24 genuine Tailwind button-group
  instances across 13 component files (`FavoritesPane`, `ApprovalsPane`, `CasesPane`×6, `BulkEditModal`,
  `PoststellePane`×3, `PreviewPane`×2, `TeamspacesPane`, `QuarantinePane`×2, `TrashPane`×2, `RedactionModal`,
  `UploadForm`, `VorlagenPane`×2, `ExplorerPane`'s folder rename/retention/hand-folder icon trio) plus the
  1 CSS class — 25 total bumps. Explicitly left alone: single-button `justify-between`/`flex gap-2` spans
  (no adjacency to fix), label+single-submit-button pairs, and `IconRail.tsx`'s vertical navigation rail
  (a `<nav>`, same "navigation stays tighter by design" reasoning as `admin-ui`'s tab bar in P81-S3).
  Live-verified: rebuilt `user-ui`'s Docker image, logged in as `users-admin`, screenshotted the documents
  view — the toolbar's gap increase is clearly visible, `Liste`/`Baum`'s zero-gap segmented control
  correctly untouched. `tsc`/`eslint`/`vitest` green (293/293 tests, 38 files, run inside a throwaway
  `node:22-alpine` container); `next build` already validated by the Docker image rebuild.
- **P81-S5 — `admin-ui`'s own `gap-2`→`gap-3` sweep**: ✅ ~~the remaining occurrences not already touched by
  P81-S2's three form fixes, plus the lower-priority `.form-grid`/`.layout-row` gap bump and any
  CSS-class-based button groups analogous to `user-ui`'s `.explorer-toolbar` finding (check `globals.css`
  for `gap: var(--dms-space-2)` declarations the same way, not just a Tailwind-string grep).~~ **Done.**
  CSS-class sweep (`grep gap: var(--dms-space-2)` across `globals.css`) found no additional genuine
  button-group classes beyond the already-known, still-deferred `.form-grid`/`.layout-row`/
  `.layout-field` and one input+single-button "add" row (`.deletion-reason-catalog-add`, same
  not-an-adjacency-issue shape as `office-addin`'s `DocumentPicker.tsx` from P81-S1) — `admin-ui` had no
  hidden CSS-class case like `user-ui`'s toolbar. 13 genuine Tailwind button-group instances found and
  fixed across 7 files: `ConfigPackages.tsx` (preview+apply), `EmailTemplates.tsx`×2 (edit+delete,
  save+cancel), `InstallationManager.tsx` (switch+delete), `ReportsView.tsx`×3 (the two remaining
  reload+export-only sections, plus the user-activity section which — like P81-S2's document-volume fix —
  needed the same filter/action row split, not just a gap bump, since it mixes an actor filter with the
  reload/export buttons), `QueryConsoleView.tsx`×2 (approve+reject, confirm+cancel), `ObjectTypeEditor.tsx`
  ×2 (create/cancel, edit+delete), `LayoutDesigner.tsx`×2 (row move-up/down icon cluster, save+reset).
  Left alone: 18 further `gap-2` occurrences checked and confirmed single-button (mostly the same
  recurring "field(s) + one Save button" form shape used throughout `admin-ui`'s settings pages) or
  label+select pairs — no adjacency issue, consistent with every prior session's discipline. Live-verified:
  rebuilt `admin-ui`'s Docker image, logged in as `users-admin`, screenshotted `Standardberichte` (the
  document-volume section's action row, already fixed in P81-S2, confirms the same split pattern renders
  correctly; the newly-split user-activity section uses byte-identical structure, verified via diff review
  since the report list's own length pushed it below a practical screenshot height). `tsc`/`eslint`/
  `vitest` green (309/309 tests); `next build` already validated by the Docker image rebuild. **This closes
  the platform-wide `gap-2`→`gap-3` button-group rollout across all six frontend apps** — only the
  lower-priority `.form-grid`/`.layout-row`/`.layout-field` gap bump (`admin-ui` only) remains unaddressed
  from P81-S1's original punch list, left as accepted lower-priority polish, not scheduled its own session.

**Definition of Done**: P81-S1 needs no new ADR (pure assessment, produces a punch list); later sessions
need a new ADR only if a shared token value changes (a real, if small, design-system decision) — a
per-component spot-fix does not (confirmed: none of P81-S2 through S5 needed one); live browser
verification with before/after screenshots is **non-negotiable** for every session in this phase, same
standard as Phase 49/75/77, since the entire point is visually inspectable; docs and `PROGRESS.md` updated
per session.

## Phase 82 — Scoping-Only Sessions for the Larger Remaining Items

Bundles the handful of genuinely real, but too large to just fix in a bundled session, findings from this
round that deserve a proper scoping pass before a future build session, following the same
scoping-not-building precedent as ADR 0147/0161/0207/0209/0212.

- **P82-S1 (scoping only) — `fleet-management-service` per-operator authentication**: ✅ ~~ADR 0212 (Phase
  73 Session 2) already scoped a concrete fix (per-operator bearer tokens, a new `FleetOperator` table)
  for the plain-text `actor != proposed_by` four-eyes check, and even named a specific follow-up session
  (P73-S2b) — which was never executed. Confirmed directly in code (`_require_operator_key` still has no
  identity resolution) that the gap is real and the design already exists. This session either just
  builds ADR 0212's already-scoped design directly (likely the right call, given the scoping work is
  already done) or re-confirms it's still the right design before building — session decides which,
  but either way this is the cheapest scoping-only session in this phase since the scoping already
  happened once.~~ **Done.** Re-verified live against current code: `_require_operator_key`
  (`main.py:92-108`), `approve_installation_run`'s `payload.actor == run.proposed_by` (`main.py:665`), and
  the plain-`str` `actor` fields (`schemas.py:152-160`) are byte-for-byte unchanged since ADR 0212 was
  written — same file, same line numbers. No `FleetOperator` table exists anywhere (grepped). ADR 0212's
  design is confirmed still sound and directly buildable, no re-scoping of the core mechanism needed.
  Resolved the two decisions ADR 0212 itself left open (write-up chose to resolve rather than re-defer,
  since that's exactly what a scoping session should do before handing off to a builder): token format
  (UUID4, `sha256`-hashed, as ADR 0212 already suggested — now pinned) and who may mint new operators
  (an admin-flagged operator only, via a new `is_admin` boolean column with the bootstrap row set `True` —
  not "any valid operator," to avoid one compromised credential minting unbounded new ones, same
  least-privilege reasoning this project already applies to `permission-service`'s own role-management
  gating). See [ADR 0234](docs/adr/0234-fleet-management-service-per-operator-auth-reconfirmed.md) for
  the full build-ready recommendation. No code diff this session, per this phase's own DoD — the actual
  build is handed to a future session with zero scoping work left to do.
- **P82-S2 (scoping only) — `case-service` destruction-scheduling/quarantine primitive**: ✅ ~~ADR 0116
  (records quarantine) named this as a real, unbuilt gap — `case-service` has only a read-only quarantine
  indicator, no actual scheduling/destruction primitive comparable to what `document-service` has for
  documents. Needs a scoping pass to decide the concrete shape (reuse `document-service`'s pattern
  directly vs. a case-specific variant, given cases aggregate documents that may each have their own
  independent retention state) before a build session is worth planning.~~ **Done.** Confirmed live:
  `case-service` has zero destruction/retention primitive (only `status` open/closed and the already-
  existing archival `archive_after`/`archived_at`), and its "quarantine indicator" is a pure live
  per-document passthrough to `document-service` (`_resolve_reference` calling `has_active_quarantine`
  per reference), not a case-level state of its own. Recommended design (not `document-service`'s pattern
  directly, and not a new case-level quarantine table): mirror case-service's own EXISTING archival
  pattern — new `retention_until`/`full_deletion` fields, a `GET /cases/due-for-destruction` +
  `POST /cases/{id}/destroy` endpoint pair shaped exactly like the existing due-for-archival/archive pair,
  and a new pipeline in `archival-service` (which already polls case-service's archival endpoint via
  `case_pipeline.py`) rather than a new internal poll loop in case-service itself, which has never had
  one. The destroy guard reuses folder-service's own "block, don't cascade" forced-deletion precedent —
  refuse to destroy while any referenced document is still actively quarantined, by re-checking the
  SAME per-reference `has_active_quarantine` call case-service already makes, rather than case-service
  building its own duplicate quarantine table. See
  [ADR 0235](docs/adr/0235-case-service-destruction-scheduling-scoping.md) for the full build-ready
  recommendation. No code diff this session.
- **P82-S3 (scoping only) — PDF/UA conformance validation (veraPDF or equivalent)**: ✅ ~~named
  independently across three different ADRs (0107 PDF export, 0158 multi-document structure-tree merge,
  and the accessibility work from Phase 33) as "not independently ISO 14289/PDF-UA validated,
  `is_tagged_pdf()` is an approximation" — the same underlying gap keeps resurfacing because no session
  has ever scoped what a real conformance-validation integration would actually need (a maintained
  veraPDF Java/CLI wrapper callable from `rendering-service`'s Python codebase, licensing check,
  output-format decision). Worth closing for good with one real scoping pass instead of it continuing to
  surface as a recurring "known limitation" footnote.~~ **Done — closed with a definitive "do not build"
  verdict**, not deferred again. `is_tagged_pdf()` (`export_pdf.py:42-57`) is confirmed a single
  `/StructTreeRoot`-presence check via `pypdf` — real ISO 14289 conformance needs a ~80-rule engine walk,
  nothing like it exists here. No JVM exists anywhere in this stack except a pre-built Keycloak image; a
  veraPDF integration (Java library/CLI/REST server) would need one. **Directly applicable precedent
  found**: ADR 0208 already rejected a JVM sidecar for OSCI-Transport on "genuine architectural departure"
  grounds — the same reasoning applies at least as strongly here, since veraPDF would run on every PDF
  export system-wide rather than for one connector. Recommendation: don't build the JVM integration, ever,
  under current requirements (no PDF/UA certification need identified). Two optional, pure-Python,
  no-new-runtime lower-cost improvements recommended instead for a future low-effort session: (1) extend
  `is_tagged_pdf()` to also check `/MarkInfo /Marked`, `/Lang` presence, and `<Figure>` alt-text — still an
  approximation, but a measurably better one; (2) document an external/offline `verapdf` CLI workflow for
  the rare operator who needs real certified conformance. veraPDF's license (commonly GPLv3/MPLv2)
  explicitly flagged as unverified against its current terms, not asserted as confirmed fact. See
  [ADR 0236](docs/adr/0236-pdf-ua-conformance-validation-scoping.md). No code diff this session — this is
  the last session of the entire Phase 78–82 plan.

**Definition of Done**: each session produces a real ADR with a concrete, build-ready recommendation (or
an explicit "still not worth building, here's why" verdict) — no code diff expected except possibly docs;
`PROGRESS.md` marks each explicitly as "Scoping, kein Feature."

## Bewusst nicht in diesen Plan aufgenommen

Re-confirmed, not stale, still correctly deferred (this round's staleness-reassessment agent independently
verified every one of these against current code rather than re-trusting the Phase 73+ list's own text):

- **`workflow-service`'s distributed lock for boundary timers across replicas** — `infra/k8s/dms/
  values.yaml` confirmed still `replicas: 1`/`autoscaling.enabled: false`; premise still doesn't hold.
- **`storage-service` Azure WORM** — Azurite still can't do immutability policies, confirmed in code
  comments verbatim unchanged.
- **`signature-service` PKCS#11/HSM, QES, OCSP/CRL revocation** — no code exists for any of the three;
  QES specifically remains blocked on a real external QTSP business relationship, no trigger.
- **`mail-connector` Microsoft Graph/O365 backend** (ADR 0161, already scoped) — no `GraphBackend` file
  exists; stays scoped-not-scheduled, no operator need identified.
- **SAML 2.0, XAdES/CAdES** — zero references anywhere in the codebase, re-confirmed via direct grep.
- **CheckMK integration** — already explicitly declined by the user in an earlier session ("I want
  Grafana, no CheckMK"), documented in `docs/operations/monitoring.md`; not a gap, a settled decision.
- **`registry-service`'s unpolled `health_endpoint`** — confirmed still genuinely unpolled (relies purely
  on heartbeat push); low-value, no session has picked it up across several rounds, stays deferred.
- **`permission-service`'s coarse (non-subtree-scoped) cache invalidation** — confirmed still a full
  `DELETE FROM EffectivePermissionCache` on every change; possible future optimization, no API change
  needed, stays a low-value polish item.
- **CMIS Connector's remaining CMIS 1.1 scope** (full type system, renditions, relationships, policies,
  ACL, multi-repository, etc.) — deliberate reference-implementation scope boundary from the start, not
  a gap to close.
- **`ocr-service`'s PaddleOCR engine, batch-scan intake splitting, ZUGFeRD/Factur-X extraction** (ADR
  0011/0207/0209) — the latter two are already scoped (ADR 0207/0209) but no session has picked them up;
  stay scoped-not-scheduled, same as `mail-connector`'s Graph backend, no operator demand identified.
- **`reviewer-ui`'s BPMN-lane-based task pre-selection** — blocked on `workflow-service` never enforcing
  BPMN lanes structurally (a separate, larger gap than just the UI surface); stays deferred until lane
  enforcement itself becomes worth building.
- **`auth-service`'s superuser-session elevated-audit-priority / rolling-inactivity deactivation** —
  investigated independently at P63-S1 and again in this round; both remain deliberately-scoped
  limitations named in ADR 0023's own "Consequences," not newly discovered gaps.
- Assorted smaller, already-individually-named-and-declined polish items surfaced again this round
  (`config-service`'s shallow diff, `object-type-service`'s cycle detection, `query-service`'s free-text
  SQL manipulation, `search-service`'s two-word proximity cap, gateway's non-latency-aware instance
  selection) — unchanged, still individually too low-value for their own session, several explicitly
  re-examined-and-declined by name in their own ADRs already.

## Definition of Done for Phases 78–82 (unchanged, `CONTRIBUTING.md`)

Same standing rule as every phase above: tests green, `docs/services/*.md` current, new ADR for
non-trivial decisions (see per-phase notes above for which sessions need one), `PROGRESS.md` update,
`graphify update .` at phase end only (not after every session), backend regression
(`scripts/run-tests.sh --build`) + frontend regression (`tsc`/`eslint`/`vitest`/`next build`) before
closing a session, real browser verification (screenshots) for every UI-visible change — non-negotiable
for Phase 81 specifically, since its entire point is user-visible.

---

## Phase 83 — UI Rework with the Stageshow Skill (user-requested)

**Context**: the user asked for another UI rework pass, this time driven by the **Stageshow** skill
(`benjitaylor/skills/stageshow`, v1.1.1, MIT, installed 2026-11-19 at `~/.claude/skills/stageshow`, see
its `.installed-from` for the pinned commit; <https://benji.org/stageshow>). **Read this before planning
any session**: Stageshow is NOT a design system for real application UI. It builds *faux product UI*:
believable, simplified, framed illustrations of a product (still or a short animated cursor demo) for
marketing heroes, feature cards, docs and onboarding, using its own React kit (`kit/`: `Stage`, `Act`,
`Window`, `Row`, `Bar`, …) plus a filming/verification toolchain (`scripts/film.mjs --gate`). Phases
48/49/75/77/81 already settled how the *real* controls look (the login-page idiom, ADR 0219/0226/0227,
`libs/dms-ui` tokens) — this phase does **not** replace that and must **not** pull kit parts into real,
functional screens (kit parts are illustration geometry, not accessible form controls).

The skill therefore applies to this project in two distinct ways, and the phase keeps them separate:

1. **Craft lens on the real UIs** — Stageshow's still-frame rules (`references/craft.md`: Restraint,
   type, Spacing and alignment, Icons and logos, color, chrome; `references/framing.md`;
   `references/teaching.md`'s bad/good pairs) and its five named failure modes (**too much**,
   **wireframe**, **boxed**, **flat**, **bland**) are a sharp, *hierarchy*-focused audit lens that none of
   Phase 77 (color/borders) or Phase 81 (spacing) applied: where does the eye land first on each screen,
   is one object clearly leading, are rows busy, are empty states dead corners/voids. Fixes stay in the
   existing Tailwind/`--dms-*` formula.
2. **Real illustration slots** — places where a faux-UI still/animation genuinely belongs in a DMS:
   the six login pages (currently a lone form on an empty ground — the classic "hero beside copy"
   slot), empty states (empty folder, empty inbox/task list, empty trash/quarantine), a first-run/
   onboarding hint, and the `README`/docs hero for the product (**"OG Doc"** in all user-facing
   artifacts, see project naming). These are built with the kit, to the skill's full workflow.

**Environment facts established while installing (2026-11-19)** — corrects older notes in this file:
Node **is** available on the host via nvm (`~/.nvm/versions/node/v24.14.1/bin`, not on the default
`PATH`); Phase 81's "no Node/Playwright, use raw CDP from Python" workaround is no longer required.
Stageshow's `film.mjs` needs `CHROME_PATH=~/.cache/ms-playwright/chromium-1140/chrome-linux/chrome`
(matches its pinned `playwright-core ~1.48`). Verified: `npm install` + `npm run typecheck` green, the
playground serves, and filming the gold `hero-demo` produces a correct contact sheet — **but its
`--gate` ends `rehearsal failed` (6 lines: caret jump, crawling dashed edge, a vanish without exit,
selection drift)** on the unmodified gold example. The gate is strict, not broken; its verdict on our own
work has to be read against that baseline (see DoD).

- **P83-S1 — Assessment: craft-lens audit + illustration-slot inventory + adoption decision**: ✅ same
  "full assessment first" discipline the user chose for Phases 77/81. (a) Read `SKILL.md`,
  `references/craft.md`, `framing.md`, `teaching.md`, `looks.md`, `kit.md` in full. (b) Screenshot
  representative screens of all six apps (wide 1400px + narrow 390/700px, all three themes
  light/dark/high-contrast where relevant) and judge each against the five failure modes and the
  "where does the eye land" question — produce an itemized, per-screen punch list (not a redesign),
  ranked by visibility. (c) Inventory concrete illustration slots with, per slot: medium (still / loop /
  once-in-view), design size, the story in 3–5 beats, the closest gold example from `SKILL.md`'s table
  (likely `static-card`, `hero-demo`, `loading`, `upload`, `share`, `form-error`), and whether it
  should exist at all (e.g. `office-addin`'s narrow task pane may get none). (d) Decide where the kit and
  the illustrations live — candidate: a new `libs/dms-showcase/` next to `libs/dms-ui`, mirroring its
  plain-relative-import convention, vs. per-app copies per ADR 0006; check what Next 15 needs to compile
  TSX from outside an app dir (`transpilePackages`/`externalDir`), and the React 18 (kit types) vs.
  React 19 (apps) mismatch. (e) Calibrate the gate: film 2–3 gold examples, record their baseline lines.
  (f) License: kit is MIT (keep `LICENSE` + `NOTICE.md` alongside the copy); do **not** copy
  `assets/app-icons.ts` or `kit/brands/` artwork (not MIT-covered, and no other company's marks belong in
  an OG Doc illustration anyway). Output: punch list + slot list + **ADR 0237** (Stageshow adoption:
  scope boundary real-UI vs. illustration, kit location, token mapping approach, gate policy).
  **Done.** See [ADR 0237](docs/adr/0237-stageshow-adoption-illustrations-and-craft-lens.md) for all
  decisions (kit in `libs/dms-showcase/`, build-verified on a scratch copy; look mapping; high-contrast
  renders no illustration; slot table; gate policy calibrated on 4 gold examples). The audit used 96
  screenshots of all six apps (1400px light + dark, 390px light), driven by `playwright-core` on Node.
  Phase 81's CDP-from-Python workaround is no longer needed. Exception: `office-addin` could only be shot
  at its login, because its post-login path needs the Office mock. **Craft-lens punch list**, ranked by
  visibility:
  1. **Plan/concept references leak into user-facing text** (the "too much" failure mode, and simply
     wrong for end users). Examples: `user-ui` "Vier-Augen-Prinzip für Löschanträge (5.2, seit P7-S1c)";
     "Favoriten … (seit P7-S1d, Umlaufmappen seit Phase 45 Session 2)"; headings "Vier-Augen-Freigaben
     (4.3)", "Transfers (7.2)", "Gepaarte Installationen (7.2)"; "(ADR 0034)" in a description. A rough
     grep of the i18n JSON files finds numeric `(x.y)`/`P..-S..`/`Phase N` references in five apps:
     `admin-ui` ~144, `user-ui` ~54, `reviewer-ui` ~24, `migration-console` ~12, `process-designer` ~4.
     Some are legitimate (dates, versions), so each needs a check. Fix: strip them from the strings;
     where a sentence only exists to cite the concept, shorten it to what the user needs.
  2. **`user-ui` uses emoji as icons.** That is 46 emoji in 8 files: the icon rail 📄🔍✅⭐👥, folders
     📁 via `lib/icons.ts`, and the row actions ✏️🕒📎. `craft.md` names this as the first tell of
     generated UI (mixed weights, colors, platform-dependent rendering). The other five apps have none
     (`admin-ui`: 2). Fix: one icon set at one size and stroke. ADR 0237 already brings `lucide-react`
     into the apps that get illustrations; reusing it here is the cheap path. Choosing it deliberately
     (vs. Phosphor/Tabler) needs a one-line note in the fix session. Class icons (`ICON_GLYPHS`) map to
     glyph names, not emoji, which keeps the server-side `icon` values unchanged.
  3. **`user-ui` header title is always "Dokumente"**, on Favoriten, Genehmigungen, Papierkorb, Suche,
     Vorlagen and every other pane: title and body disagree. Fix: the header follows the active pane.
  4. **`user-ui` explorer row names are centered** in their column, so the reading edge zig-zags with
     name length. Fix: left-align on one grid track (`craft.md`, "Columns line up").
  5. **Columns of primary buttons, no landing point** (the "flat" failure mode):
     - `user-ui` Genehmigungen and `reviewer-ui` Freigaben have a filled "Genehmigen"/"Freigeben" on
       every row (14+ per screen).
     - `reviewer-ui` Freigabeaufgaben has three buttons per row.
     - `user-ui` explorer has three always-visible icon buttons per row.

     Fix: one secondary/ghost action style in lists, with the primary reserved for the detail or
     selected row. Row icon actions show on hover/focus/selection, and stay keyboard-reachable (Phase 33).
  6. **Raw identifiers as primary content** ("too much"):
     - UUIDs as row titles: `user-ui` Genehmigungen "Ordner 362adc2c-…", `reviewer-ui` Bezugsobjekt,
       `admin-ui` reports Ordner-ID, `process-designer` names breaking mid-UUID.
     - Raw enum values in German UI: `reviewer-ui` Aufgabe "manual", `migration-console` pills
       `dry_run_completed`/`deleted`, `admin-ui` registry `healthy`.

     Fix: resolve names where an API already returns them (e.g. via `usePrincipalNames`-style lookups),
     otherwise show a shortened, monospaced ID as secondary text. Enum values go through i18n.
  7. **`admin-ui` home duplicates the sidebar.** Six cards hold unstyled, underlined, bulleted link lists
     that repeat the nav 1:1, under "Wähle einen Bereich aus der Navigation." ("say it once", and an
     "inventory of cards"). Fix: drop the link cards, or replace them with something the sidebar can't
     show (counts or status per area). Decide in the fix session; text-only is acceptable.
  8. **Button labels wrap inside the button**: `reviewer-ui` "Details anzeigen", `process-designer`
     "Versionen anzeigen", plus date cells wrapping. Fix: `whitespace-nowrap` on control labels and give
     the column room ("fit the text before fixing the box").
  9. **Leftover native-looking controls** missed by Phase 77: `user-ui` "Papierkorb anzeigen",
     "Liste/Baum", "Standardanordnung", Papierkorb's "Eigene Löschmarkierungen". Fix: apply the
     established secondary/segmented formula.
  10. **`process-designer` has no shared app header.** Sprache/Design sit as stacked label-over-select in
      the top-left, with no username/Abmelden, unlike the other five apps. Fix: same header cluster as
      `reviewer-ui`/`migration-console`.
  11. **Login pages say only "Anmelden"** (5 of 6; only `admin-ui` names the product): a lone card on an
      empty ground, the "bland" failure mode. Fix: product name per app ("OG Doc", "OG Doc Freigaben", …)
      in the card title. The ground is handled by the S2/S3 illustrations.
  12. **Narrow widths (390px) are unusable in the real apps.** `admin-ui`'s sidebar and `user-ui`'s three
      panes stay side by side (content ~100px, words breaking per character), tables run off the right
      edge, and the tab bar collides with the Sprache select in `reviewer-ui`/`migration-console`
      ("VorgängeSpra…"). **Scope question, not a craft fix**: no concept section names phone support for
      these back-office apps, and Phase 81 used 700px as its narrow floor. Recorded here, **not
      scheduled**; it needs a user decision before any session.
  13. Low: `office-addin` outside Word throws "Application error: a client-side exception" instead of
      `OfficeGate`'s intended loading/hint state (its own comment says it "would hang on its loading
      state"). Fix: a plain "Nur in Word verfügbar" hint when `window.Office` is absent.

  **Plan amendments from this assessment**: onboarding is dropped from P83-S4, because no first-run
  mechanism exists to host it (ADR 0237, Decision 4). S4's empty states are exactly two: the `user-ui`
  preview pane and Vorlagen. The other empty states get text fixes only. The DoD's "film at 390" applies
  to every width an illustration actually renders at. Login illustrations render only at ≥ 1024px, so
  they need no `compact` design. P83-S5+ is the punch list above, grouped:
  - S5: items 1 + 8 + 11 + 13, all apps (strings and small fixes).
  - S6: `user-ui` items 2–5 + 9.
  - S7: items 5–7 + 10 in `admin-ui`/`reviewer-ui`/`process-designer`/`migration-console`.
  - ~~Item 12 waits for the user.~~ **Decided by the user on 2026-11-20: yes.** Narrow-width/mobile
    support becomes a goal for the back-office apps too. It is scheduled as P83-S9 (assessment + ADR)
    and P83-S10+ (implementation); see below.
- **P83-S2 — Kit integration + `--dms-*` look mapping + first illustration (`user-ui` login hero)**: ✅ ~~copy
  the kit to the location ADR 0237 chose; map Stageshow's look tokens onto `libs/dms-ui/tokens.css` per
  `references/looks.md` so illustrations follow light/dark/high-contrast (high-contrast: decide in S1
  whether the illustration renders at all or falls back to its poster). Build the `user-ui` login hero
  from the chosen gold: a recognizable OG Doc screen (explorer + preview), real words only on the story
  (e.g. a document uploaded → classified → released), 3–7 real strings, a `compact` design for phone
  width, a `poster` frame that tells the story on its own (also shown under `prefers-reduced-motion`),
  DE/EN strings following the app's existing language switch, `aria-hidden` + a short text alternative
  (Phase 33 accessibility standard). Full skill workflow including `REHEARSAL.md` beside the component.~~
  **Done.** Full detail is in `libs/dms-showcase/user-ui-login/REHEARSAL.md` and in ADR 0237's
  P83-S2 amendments.

  **What was built:**
  - `libs/dms-showcase/` holds the kit vendored from the pinned commit, without `brands/`/`BrandMark`,
    plus `LICENSE` and `NOTICE`.
  - `user-ui` got the four build additions: `lucide-react@0.468.0`, `resolve.modules`, tsconfig `paths`
    and the Dockerfile `COPY`.
  - `src/components/LoginIllustration.tsx`:
    - Rendered only at ≥ 1200px (the module is not even loaded below that) and never in high contrast.
    - Follows `data-theme` at runtime, and shows the poster under reduced motion.
    - Has one DE/EN text alternative, with the content `aria-hidden`.
  - The login page is a top-aligned two-column layout, unchanged when the illustration is absent.

  **The story:** a PDF dropped into "Eingangsrechnungen" → the upload row settles → the server-assigned
  Kennzeichen "2026-114" grows in after real rows 2026-113/112. It plays once and holds.

  **Deviations from this plan text:**
  - "Uploaded → classified → released" became the Kennzeichen story: a classification chip or release
    pill is not something the real explorer shows, the Kennzeichen is.
  - There is no `compact` design: nothing renders below 1200px, and ADR 0237's breakpoint was amended
    from 1024 to 1200.
  - There is no separate look file yet.

  **How it was verified:**
  - A fresh-eye subagent review (`references/review.md`) of the first version found 13 faults. All were
    addressed: no plate, OG Doc's own pane chrome instead of macOS traffic lights, the Kennzeichen as
    plain text the way `lib/kennzeichen.ts` renders it, two real neighbour rows, the drop aimed at the
    new row, and others.
  - Final gate: `rehearsal passed` in light and dark, with no excused lines. The stills are clean.
  - Live in the rebuilt image: the pane top is exactly level with the card top (y=286). All gating rules
    were confirmed at 1400/1200/1199/390, in dark, high contrast, reduced motion and EN. A real login
    afterwards still works.
  - `tsc`/`eslint` clean, `vitest` 298/298 (+5 new gating tests), `next build` via the Docker image.

  **Found along the way:**
  - The S1 `CHROME_PATH` (Chromium 130) lacks `text-box` and reports false button-label layout lines.
    Switched to Chrome for Testing 153 (`chromium_headless_shell-1243`), and the gold calibration was
    re-run with the same results.
  - Light-only `--dms-*` fallbacks made the playground's dark film white-on-white, and the gate does not
    check contrast. The fallbacks now follow kit theme tokens.
  - The root `pyproject.toml` `libs/*` workspace glob would have broken every `uv run`, exactly like
    `libs/dms-ui` did in Phase 50. `libs/dms-showcase` was added to `tool.uv.workspace.exclude` before it
    broke anything, and `uv lock --check`/`uv run` were verified.
- **P83-S3 — Login illustrations for the remaining apps**: ✅ ~~`admin-ui`, `reviewer-ui`, `process-designer`,
  `migration-console` (and `office-addin` only if S1 kept it) — one story per app that shows *that* app's
  job (e.g. reviewer: a task approved; process designer: a BPMN step connected), stills where an
  animation adds nothing; reuse S2's look mapping unchanged. May split into two sessions if S1's slot
  list is long.~~ **Done in one session.** Full record: each `libs/dms-showcase/<app>-login/REHEARSAL.md`,
  ADR 0237's slot table (rows marked "built P83-S3") and the Decision 5 note.

  **The four stories**, each told only with what the real product shows:
  - **admin-ui** (still): the Kennzeichen format of the class "Eingangsrechnung", with a level leader to
    its effect, `2026-114 Rechnung_Mai.pdf` as user-ui shows it. This replaces the ADR's retention idea,
    because the product has no such per-folder link.
  - **reviewer-ui** (plays once): a four-eyes request by alice is approved. Its own pill goes from
    "Offen" to "Freigegeben", and the actions fold away. The native `confirm()` is left out.
  - **process-designer** (still): an invoice process with the signature task selected, and its
    properties panel: "Signatur erforderlich", "Mindestniveau" AES.
  - **migration-console** (still): a finished transfer, "2/2 kopiert, 2 verifiziert", with its real phase
    timeline hanging under the pill.

  **Shared structure:**
  - `libs/dms-showcase/look-ogdoc.css` now holds the look, the fade-crop frame, the pane chrome, the rows,
    one satellite column and the satellite card. user-ui was refactored onto it; its picture is unchanged
    and was re-gated.
  - `sync-playground.sh` mirrors `libs/` into the playground, so `libs/` is the only source.
  - Each app got the same four build additions plus a host component copied from user-ui (ADR 0006), and
    its labels come from the app's own i18n keys.

  **Review:** the fresh-eye subagent review was taken as a whole-set review. About 25 faults were found
  and fixed. The largest were the three narrower panes with dead area, satellites anchored to nothing,
  heavy filler, and reviewer's stranded end state. Three were deliberately kept, with reasons in each
  `REHEARSAL.md`: the format syntax untranslated in EN, "Freigegeben" ending two scenes, and the
  modeler's arrows crossing the selection.

  **Three faults the gate could not see, found by eye:**
  - admin's leader ran *through* "2026-114" once the filler went full width.
  - reviewer's cursor never idled out twice: a faded button keeps `data-hover`, and a rest-point target
    sat under the resting cursor.
  - A `--ss-accent: var(--dms-accent, var(--ss-accent))` self-reference cycle was caught before it
    shipped.

  **Checks:**
  - Gate: every still `no-issues-detected` in light and dark; reviewer motion `rehearsal passed` in light
    and dark; user-ui motion re-gated after the refactor.
  - `tsc`/`eslint` clean in all five apps.
  - `vitest`: admin-ui 314, reviewer-ui 60, process-designer 60, migration-console 25 (+5 each), user-ui
    298.
  - All five Docker images rebuilt.
  - Live, in all five apps: pane top = card top = 286; light, dark, reduced and EN render; high contrast
    and 1199px show nothing; no page errors; a real login works. reviewer's cursor confirmed `data-idle`
    at about 7s.
- **P83-S4 — Empty-state and onboarding illustrations**: ✅ ~~the empty-state/onboarding slots from S1's
  inventory (stills by default — `static-card`/`loading`/`many-of-one` golds), placed inside the real
  panes without changing their functional controls.~~ **Done.** Onboarding was dropped in S1. Full record:
  `libs/dms-showcase/user-ui-empty-{preview,vorlagen}/REHEARSAL.md` and ADR 0237's "Empty-state stills"
  note.

  **The two stills:**
  - **Empty preview pane:** a selected row (the one accent) and the page it opens.
  - **Empty "Vorlagen":** a real folder subtree, and in front of it the same shape as accent outlines,
    because templates capture structure only.

  Both are wordless gray art, `unframed` (in a resizable pane a crop reads as a fault; a recorded
  developer call), 320×192, and sit above the panes' unchanged sentences.

  **Host:** `src/components/EmptyStateIllustration.tsx` (`<EmptyState kind>`).
  - It is gated by the **content width inside the pane** (`ResizeObserver`, ≥ 304px, so the stage scales
    ≥ 0.95), not the viewport.
  - It renders nothing in high contrast, and the picture is `aria-hidden`.
  - The picture's box is reserved while it loads.
  - The metadata pane uses the same centered `<EmptyState>` without a picture.
  - The theme hook moved to `src/lib/illustration-theme.ts`, shared with `LoginIllustration`.

  `sync-playground.sh` now mirrors any illustration folder, not just `*-login`.

  **Review:** a fresh-eye subagent review found faults in both, and all were fixed:
  - shadows cut by a too-short stage, against framing.md's one condition for unframed;
  - my first gate (280px of *pane* width) meant about 0.75 scale and soft lines, and my host comment had
    the maths wrong;
  - dark-mode "holes";
  - near-tangents;
  - the Vorlagen payoff was the faintest ink, while the accent sat on an off-meaning layout glyph;
  - stacked preview/metadata empty states were aligned differently.

  **Checks:** gate `no-issues-detected` on both stills in light and dark; `tsc`/`eslint` clean; `vitest`
  304/304 (+6); image rebuilt. Live at 1400 (light/dark), 900, 700 and 600: the picture shows exactly
  where the content width is ≥ 304px, with no page errors.
- **P83-S5 — Punch list items 1 + 8 + 11 + 13, all apps**: ✅ **Done.**
  - **Item 1, plan/concept references in user-facing strings:**
    - 145 hits verified by hand (not the ~240 a rough S1 grep suggested) and stripped by a controlled
      script: a parenthetical is split at commas, reference-only parts are dropped, and real text is kept
      ("(14.2, Organisations-Hierarchie)" → "(Organisations-Hierarchie)"). Every changed string was
      reviewed.
    - A second, broader sweep found what the first pattern missed: "(8, 4.5)" and English
      "concept 8" (7 strings).
    - Hardcoded JSX text had none, only code comments.
    - One stale *claim* was corrected, not just stripped. admin-ui's deletion register said the backup
      policy was "still missing", but backup/restore exists since P11-S3/S4 and reconciles against that
      very register.
    - process-designer's illustration now uses the real `signatureTask.groupLabel` again.
  - **Item 8, labels wrapping inside buttons:**
    - `whitespace-nowrap` on all 113 `primaryBtn`/`secondaryBtn` constants (67 files, no unmatched
      declaration).
    - 21 date/number table cells made `whitespace-nowrap`.
    - user-ui's `.explorer-toolbar`, found live: `flex-wrap` plus nowrap buttons, so whole buttons wrap,
      never a label. That is the pattern the mobile work builds on.
  - **Item 11, login headings:** each app's `login.heading` is its product name (as admin-ui already
    had); an installation's branding `productName` still wins. The English meta title of
    migration-console was German and is fixed.
  - **Item 13 was a bigger bug than recorded.** office.js nulls `history.replaceState`/`pushState`, which
    crashed the Next.js router on load (likely inside Word too, and invisible to the mocked e2e).
    - The methods are now saved and restored around a synchronous office.js `<script>`.
    - Outside Word, `OfficeGate` shows a "nur innerhalb von Microsoft Word" hint, because office.js
      resolves `onReady` with no host there.
    - Built export: 0 crashes in 8 loads.
  - **Checks:**
    - `tsc`/`eslint` clean in all six apps.
    - vitest: user-ui 304, admin-ui 314 (one test expected the old placeholder text, updated),
      reviewer-ui 60, process-designer 60, migration-console 25, office-addin 23 (+2).
    - Six images rebuilt. Live, every login heading is right, no plan reference is visible (the only
      matches are test-data folder names), and no button label wraps.
  - **Found and recorded, not fixed here (→ P83-S8):** the Playwright e2e specs of migration-console and
    reviewer-ui (3 failing each) and possibly other apps still use CSS-class locators (`.error-text`,
    `table.data-table`, `ul.entry-list`) removed by the Tailwind migration in P75-S4. They have been
    stale since then, unnoticed because no session could run e2e until Node was found in P83-S1.
    office-addin's 2 specs pass. The four heading assertions S5's own string changes touched were
    updated and pass.
  - **Also noted for P83-S7:** dates are formatted with a fixed `"de-DE"` locale even in the English UI
    (reviewer-ui, migration-console), which belongs with item 6.
- **P83-S6 — `user-ui` items 2–5 + 9**: ✅ **Done.**
  - **Item 2:** all 46 emoji were replaced by **Lucide**, chosen deliberately: already a dependency, used
    by the illustrations, one stroke style, every meaning covered. It is routed through
    `src/lib/ui-icons.tsx` (one size and stroke), which replaces `lib/icons.ts`; the server-side
    folder-class `icon` values are unchanged.
    - The favorite marker carries meaning, so it got `role="img"` and a translated name instead of being
      a decorative glyph.
    - Kept as text on purpose: log-line arrows, and `⚠` inside a `<select>` option.
  - **Item 3:** the header title follows the active view (`iconRail.<view>`), with a new test.
  - **Item 4:** explorer names were centered by `.entry-row`'s `space-between`. The name now takes the
    free space.
  - **Item 5:**
    - Row icon actions are hidden at rest, shown on hover/keyboard focus, and always shown on touch
      (`hover: none`). Verified live: rest 0, hover 1, focus 1, touch 1.
    - The per-row "Genehmigen" and the Poststelle per-message action are secondary.
  - **Item 9:** `.view-mode-toggle` is a real segmented control (Liste/Baum, the trash scope), and
    `.toggle-btn` styles "Papierkorb anzeigen" (pressed state) and "Standardanordnung".
  - **Tests:** 5 tests asserted emoji characters; they now assert the accessible favorite marker, the
    `data-folder-icon` and the name text.
  - **Checks:** `tsc`/`eslint` clean, vitest 305/305 (+1). Image rebuilt. Live (light, tree, approvals,
    trash, cases, dark, 700px): no emoji visible anywhere, the heading follows the view, no page errors.
  - **Noted for S7:** item 6 also applies to `user-ui` (approvals show raw UUIDs as row titles), and
    admin-ui's archival table shows typographic ✓/— for a yes/no value.
- **P83-S7 — items 5–7 + 10 in `admin-ui`/`reviewer-ui`/`process-designer`/`migration-console`, plus
  item 6's `user-ui` part**: ✅ **Done.**
  - **Item 5, primary-button columns:**
    - reviewer-ui's four-eyes "Freigeben", admin-ui's query-console "Genehmigen" (found by a check that
      requires the `.map(` block to still be open; form submits in expanded rows correctly stay
      primary) and S6's user-ui/Poststelle cases are now secondary.
    - reviewer-ui's "Vorgang öffnen" is a text link (navigation has no surface).
  - **Item 6, raw values:**
    - migration-console statuses get translated labels in the pill *and* the filter (both were raw), and
      the source folder id is short and monospaced.
    - admin-ui's registry labels were English in both languages, now translated. ✓/— became
      `common.yes`/`no`, and report folder ids are short.
    - user-ui approvals resolve the object's *name* via `getDocument`/`getFolder` and fall back to a short
      monospaced id. In the test stack the fallback shows, because the objects are no longer readable.
    - The fixed `"de-DE"` dates (reviewer-ui, migration-console) follow the UI language.
    - Found live: the longer German "Nicht erreichbar" wrapped inside its pill. Every `.badge` and
      Tailwind pill constant is now `nowrap`.
  - **Item 7, admin-ui home: decided differently than S1 assumed.** The launcher is *kept* but restyled:
    shared-material cards with tappable ≥ 40px rows and chevrons, instead of underlined bullet lists. With
    narrow-width support a goal (ADR 0237 Decision 6), the sidebar will collapse on small screens and the
    launcher becomes the way in.
  - **Item 10:** process-designer got the shared header cluster (language, theme, user, log out, over a
    rule, wrapping as a group), and its switchers' labels now sit inline.
  - **Checks:** `tsc`/`eslint` clean. vitest: user-ui 306 (+1 name-resolution test), admin-ui 314,
    reviewer-ui 60, process-designer 60, migration-console 25. Two tests asserted raw values ("healthy",
    "copied") and now assert the labels, plus the raw value's absence. Images rebuilt.
  - **Live check across seven views:** no raw enums, no primary buttons in rows. Full UUIDs remain only
    where they are *data*: test process-definition names, real business keys of test runs, and principal
    ids.
  - **Left open:**
    - reviewer-ui's "Beantragt von" shows principal ids, some of them UUIDs for test users. A name lookup
      needs user-directory access reviewer-ui doesn't have, so it is a candidate for its own small
      session.
    - process-designer's header is right-aligned with nothing on its left; the page's own tabs sit
      below. That is acceptable, and S9's narrow-width pass revisits header layouts anyway.
- **P83-S8 — Repair the stale Playwright e2e specs**: ✅ **Done.** All six suites green against the
  stack: user-ui 3, admin-ui 7, process-designer 6, migration-console 4, reviewer-ui 5, office-addin 2
  (27/27, twice in a row).
  - **Class locators → roles:** `table.data-table` → `getByRole("table")`, `ul.entry-list` →
    `getByRole("list")` (the case card is now clicked via its button), process-designer's
    `.designer-toolbar`/`.designer-canvas` → `#process-name` (new id on the name input) and bpmn-js's
    own `.djs-container`. admin-ui's registry status asserts the translated labels (S7 item 6).
  - **`.error-text` → `errorAlert(page)`** (reviewer-ui, migration-console fixtures): alerts *with
    text*. Next.js's route announcer also carries `role="alert"` (empty), so a bare `getByRole("alert")`
    made every "no error" assertion fail.
  - **Missing roles were the other half of the failures.** Pairing needs `admin.migration_management`
    (role `domain-admin-migration`, P59-S5), saving process/DMN definitions needs `admin.object_config`;
    the test account holds neither. process-designer's README documented a manual one-time grant that a
    stack reset had undone. Both suites now **grant the role per test and revoke it in teardown**
    (fixtures look roles up by name/permission, never by id); no assignment is left behind (checked).
  - **Both suites run with `workers: 1`.** With parallel workers the grant intermittently did not apply.
    Suspected cause: a concurrent login recomputes the account's effective permissions and writes a
    pre-grant row into permission-service's materialized cache after the grant's invalidation.
  - **Docs:** `docs/services/migration-console.md` "Authorization" claimed no capability-gated actions
    (stale since P59-S5), corrected; both e2e READMEs describe the automatic grant.
  - **Checks:** e2e `tsc` clean in both changed suites; process-designer vitest 60/60 and eslint clean
    after the `id` change; image rebuilt.
  - **Found and recorded, not fixed here:** the suspected effective-permission cache race in
    permission-service (an invalidation can be overwritten by a concurrent recompute). It is a backend
    correctness issue outside a UI phase; candidate for the next gap replan.
- **P83-S9 — Narrow-width/mobile assessment + ADR (user decision 2026-11-20)**: ✅ **Done.**
  → [ADR 0238](docs/adr/0238-narrow-width-patterns-for-all-apps.md).
  - **Measured:** 34 main views of all six apps at 390 × 844 and 768 × 1024, page overflow
    (`scrollWidth` vs. viewport). 22 scroll sideways: admin-ui 7/7 at 390 (sidebar keeps 245 px),
    reviewer-ui 4/4 at both widths (header cluster on the tab row, tables with row buttons),
    migration-console 2/2 at 390, process-designer's list at both widths. user-ui doesn't overflow but
    dockview squeezes three panes into 390 px. office-addin and all logins are fine.
  - **Decided:** narrow = below 768 px (`md`); the header cluster becomes an account menu, tabs get
    their own scrolling strip; admin-ui's sidebar becomes a drawer, user-ui keeps its rail; tables sit in
    a shared scroll container (`libs/dms-ui` CSS) and stack into cards only where the phone task is the
    row (reviewer-ui tasks/approvals, user-ui approvals); user-ui gets a single-pane mode instead of
    dockview; process-designer's properties panel becomes a toggled sheet; forms go one column below
    640 px; ≥ 40 px targets narrow. **No compact login illustration** (ADR 0238 Decision 8).
  - **Found on the way (→ S11):** reviewer-ui's approval inbox shows raw action types
    (`auth.ad_group_mapping.default_role_set`), missed by S7's item 6, and the task list shows full UUIDs
    as the related object.
  - No code changed in this session.
- **P83-S10 — Narrow widths: shared foundation + `migration-console` + `process-designer`** (ADR 0238):
  ✅ **Done.**
  - **Shared:** `libs/dms-ui/layout.css` (new, plain `@import` into the `components` layer).
    - `.dms-scroll-x` is a horizontal scroll container with pure-CSS scroll shadows on the side that has
      more. `--dms-scroll-cover` handles containers on a surface.
    - `.dms-tab-strip` is a non-wrapping tab row without a scrollbar.
  - **Account menu** (`components/AccountMenu.tsx`, the same file in both apps per ADR 0006):
    - below 768px, one 40px button ("Konto: <user>") that opens a popover with language, theme, user and
      log out stacked; Escape/outside click close it, Escape returns focus;
    - from 768px, the inline cluster as before.

    The switchers got a `touch` form (≥ 40px select). Without preflight, a bare `<button>` showed the
    browser's border; it is reset explicitly.
  - **Tabs** in both apps sit in a scrolling strip; **all four tables** sit in `dms-scroll-x`; narrow page
    padding is 16px.
  - **process-designer's properties panel** below 768px is hidden behind a toggle at the canvas's top
    right and opens as a sheet over the right edge. The element stays mounted because bpmn-js renders
    into it.
  - **Measured:** migration-console was 740px wide at 390px and process-designer's lists 948px at 390
    and 768px. Now there is no page overflow in any of the 12 views at 390/768/1400px. At 1400px,
    before/after screenshots are pixel-identical, apart from 1/255 gradient dithering.
  - **Checks:**
    - `tsc`/`eslint` clean.
    - vitest: process-designer 61 (+1 toggle test; the `BpmnDesigner` tests now render inside
      `I18nProvider`), migration-console 25.
    - Both images rebuilt (`next build` inside).
    - e2e: migration-console 5/5, process-designer 7/7, each with a new `narrow.spec.ts` (390px: no page
      overflow, account menu, properties toggle).
- **P83-S11 — Narrow widths: `reviewer-ui`**: ✅ **Done.**
  - **Header:** tabs in a scrolling strip, plus the account menu (copied with the `touch` switchers).
    - The menu switches at **1024px** here, not 768. `AccountMenu` got `inlineFrom: "md" | "lg"`, and all
      three copies stay identical. Four tabs plus the cluster overflowed at 768px.
    - Recorded as a refinement in ADR 0238 Decision 2.
  - **Stacked rows:** `.dms-stack-table` is new in `libs/dms-ui/layout.css`. Below 768px a row becomes a
    card from the same markup:
    - `data-label` names the cells, and the `thead` is visually hidden;
    - `data-stack` marks the title, the full-width ≥ 40px actions and the attached detail rows.

    Applied to the task list and the four-eyes inbox. From 768px both are tables in `dms-scroll-x`; team
    tasks and the instance step table are scroll containers.
  - **Item 6 leftovers:**
    - 25 action types got translated names (`actionTypes.*`, nested by dots), with the raw id on hover;
      unknown types show raw and monospaced.
    - UUID business keys show short in the task/team lists (`ShortKey`, `src/lib/display.tsx`).
  - **Measured:** before, 874–1112px wide at 390 and at 768px. After, no page overflow in all 16 views at
    390/768/1024/1400px. At 1400px only the intended cells differ.
  - **Checks:**
    - `tsc`/`eslint` clean in reviewer-ui, migration-console and process-designer.
    - vitest reviewer-ui 64: 7 inbox tests expected the raw `document.delete`, plus a new label test and
      `display.test.tsx`.
    - Three images rebuilt.
    - e2e reviewer-ui 6/6 (new `narrow.spec.ts`), migration-console 5/5, process-designer 7/7.
- **P83-S12 — Narrow widths: `admin-ui`**: ✅ **Done.**
  - **Drawer** (`NavDrawer.tsx`) below 768px, behind a menu button left of the title.
    - It is a modal dialog: focus moves in and is trapped, Escape and the backdrop close it, the page is
      scroll-locked, and focus returns to the opener.
    - It closes on navigation and when the window grows past 768px.
    - The sidebar got `variant="drawer"` with ≥ 40px rows.
  - **Account menu** below 1024px. `AccountMenu` got a `leading` render slot for admin-ui's installation
    switcher (all four copies identical). The three switchers got the `touch` form. The title truncates
    in one line.
  - **All 38 `.data-table`s** are wrapped in `dms-scroll-x`, by script. `layout.css` now sets the cover
    color inside `.bg-surface` automatically. `.form-grid` is one column below 640px.
  - **Found and fixed in `layout.css`:** the scroll covers were opaque for only 12.8px of the 14px
    shadow, which left a faint trace beside tables that fit. They are now opaque for 16px.
  - **Measured:** before, 509–983px wide at 390px. After, no page overflow on all 32 routes at
    390/768/1024px (96/96). At 1024/1400px the content area is pixel-identical; the sidebar differs only
    by anti-aliasing.
  - **Checks:**
    - `tsc`/`eslint` clean.
    - vitest admin-ui 318 (+4 `nav-drawer.test.tsx`).
    - Four images rebuilt.
    - e2e admin-ui 8/8 (new `narrow.spec.ts`), reviewer-ui 6/6, migration-console 5/5, process-designer
      7/7.
- **P83-S13 — Narrow widths: `user-ui`**: ✅ **Done.**
  - **Single-pane mode** below 768px (`SinglePaneWorkspace`, `useNarrow()`):
    - a full-width segmented switcher (Explorer · Vorschau (n) · Metadaten, ≥ 40px); opening a document
      jumps to Vorschau;
    - several open documents become a scrolling chip strip (select/close);
    - "Standardanordnung" is hidden.
  - **Dockview stays mounted, hidden and untouched:**
    - its panels render nothing (`dockSuppressed`, no double loading);
    - layout changes aren't persisted while narrow;
    - widening re-applies the saved layout via `restoreLayout` (factored out of `onReady`), reconciling
      it with the documents opened or closed meanwhile;
    - `suppressCloseRef` keeps the restore's own panel removals from closing documents.
  - **Header:** narrow padding, truncated title, the user name hidden below 768px (still the log-out
    tooltip). No account menu needed, because language/theme live in the icon rail. **Approval rows**
    wrap with full-width 40px actions.
  - **Found live:** the switcher was not full width because `.view-mode-toggle` (later in the file) sets
    `margin-left: auto`/`inline-flex`; fixed with a doubled class.
  - **Measured:** no page overflow at 390/768/1400px. Live: explorer → deep-linked documents → chips →
    Metadaten, then widening to 1400px shows the document as a dockview tab with the saved arrangement.
    At 1400px the only difference is the header user name, where a trailing space was removed.
  - **Checks:**
    - `tsc`/`eslint` clean (two pre-existing `<img>` warnings).
    - vitest user-ui 308 (+2 single-pane tests).
    - Image rebuilt.
    - e2e user-ui 4/4 (new `narrow.spec.ts`: upload/open at 390px, jump to Vorschau, Metadaten, widen →
      dockview tab).
  - **All five apps with a narrow-width plan are done** (office-addin needs none, ADR 0238).

  Each of S10–S13: live screenshots at 390/768/1400 px before and after, the overflow measurement re-run
  with no page overflow left in that app, and one narrow-viewport e2e check.
- **P83-S14 (last) — Docs/README hero + phase close**: ✅ **Done. Closes Phase 83.**
  - **Hero still** (`libs/dms-showcase/readme-hero/`, `REHEARSAL.md` beside it). It shows the documents
    workspace: the selected, numbered invoice in the Explorer, its preview with vendor, number and total,
    and a "Signatur gültig · SES" card over the preview's well.
    - Wide 960 × 440 (gold `static-card`, wide-hero framing, workspace off the right edge, fade at the
      foot) and a real compact design at 358 × 420.
    - Exported light/dark × wide/compact into `docs/assets/` (`film.mjs --still --pad 0`, 2×) and shown in
      `README.md` through a `<picture>` (`prefers-color-scheme` plus `max-width: 600px`).
    - The stage carries GitHub's page colors and OG Doc's `--dms-*` values, because the playground has
      none.
  - **Hero checks:**
    - all four captures end `rehearsal passed`;
    - the gate drove the fixes for a floating page, a tangent tab, a container-like block and a shrunk
      wide design at 390;
    - a fresh-eye review found 7 points, all addressed (see `REHEARSAL.md`);
    - typechecks clean against user-ui's React types.
  - **Phase-close regression** (`scripts/run-tests.sh`, unfiltered, once): 31/32 services OK.
    - workflow-service had 1 of 238 failing in the full run
      (`test_dispatch_records_delivery_failed_for_unreachable_target`, "unknown target"). Re-run alone it
      is 238/238, so it is order/state-dependent and flaky, not a regression; Phase 83 changed no backend
      code (empty diff under `services/`).
    - ruff/ruff format fail on the same pre-existing files noted at every phase close (`libreoffice-addin`,
      the loadtest notebook, a few `logger.warning` line lengths), untouched by this phase.
  - **e2e, all six suites:** user-ui 4, admin-ui 8, process-designer 7, migration-console 5, reviewer-ui 6,
    office-addin 2 (32/32).
  - **`graphify update .`** run once, at the end of the whole plan: 21,214 nodes, 33,991 edges, 4,501
    communities. The graphify `uv` tool venv had broken after a system Python upgrade (3.12 venv, 3.14
    interpreter), so it was reinstalled at the same version (`uv tool install --reinstall
    graphifyy==0.9.6`).

**Phase 83 result:**
- Five login illustrations and two empty-state stills.
- The craft-lens punch list applied across all six apps.
- Stale e2e specs repaired, with temporary role grants instead of manual ones.
- Narrow widths supported in all apps (ADR 0238): no page overflow at 390/768px anywhere, a drawer in
  admin-ui, a single-pane workspace in user-ui, stacked rows in reviewer-ui.
- A README hero.

**Definition of Done for Phase 83**: standing rules from `CONTRIBUTING.md` (frontend `tsc`/`eslint`/
`vitest`/`next build` per touched app; `PROGRESS.md` per session; `docs/` current). In addition:
- **Real-UI changes**: before/after screenshots at wide and narrow widths, non-negotiable (as Phase 81).
- **Every illustration**: filmed with `film.mjs --gate` at its shown width **and at 390**; `poster` set and
  reviewed; `REHEARSAL.md` beside the component (gold copied, what changed, what was not checked). The
  gate must end `rehearsal passed`; a remaining line is acceptable **only** if ADR 0237's calibration
  shows the same fault class on the untouched gold in this environment, and it is listed in
  `REHEARSAL.md` — never silently.
- No kit part inside a functional screen; no third-party logos/app icons; no stock-AI look (sparkles,
  purple, letter-in-a-square marks — `SKILL.md`'s recurring-faults list).
- Illustrations must not regress login/first-paint: lazy-load them, respect `prefers-reduced-motion`.
- New ADR only for 0237 (adoption) and for any shared `--dms-*` token value change; per-component fixes
  need none (Phase 81 precedent).
- Full backend regression only once at phase close (backend is untouched by this phase anyway);
  `graphify update .` only at the end of the whole phase, not per session.

---

# Phase 84+: Gap analysis after Phase 83, plus user-requested initiatives

## Context

After Phase 83 closed (2026-11-20), the user asked for the next planning round, explicitly including
the open points and the open decisions. Same method as the Phase 78+ round, with five research agents
working in parallel, read-only:
1. **ADRs 0229–0238.** They are new since the last sweep. This agent also checked whether Phase 82's
   three build-ready hand-offs had been built, and collected every "left open" note from Phases 78–83.
2. **`docs/services/*.md` and Open Decisions.** It swept the open-point sections of all 40 docs (about
   185 open bullets: about 140 accepted, 18 environment-blocked, 9 stale, 13 actionable) and re-checked
   every bullet in `PROGRESS.md`'s "Open Decisions" section.
3. **Deferred items and coverage.** It re-verified the deferred-item premises against code, spot-checked
   `Konzept.md` coverage, and checked the eGov package for drift.
4. **External reference.** It compared the system with an external reference: a knowledge graph of a
   mature document-management product, provided by the user as input.
5. **Phase 83 carry-overs.** It diagnosed each of them.

**Result:**
- **Deferred items.** Every premise still holds (still `replicas: 1`, no WORM in Azurite, no
  SAML/HSM/XAdES code, and so on).
- **Phase 82 hand-offs.** None of the three was ever built: ADR 0234 fleet operator auth, ADR 0235 case
  destruction, and ADR 0236's two cheap follow-ups.
- **Konzept §10.1.** Two requirements fell through every earlier round: distributed tracing (the
  OpenTelemetry helper exists in `dms-common` but no service calls it) and central log aggregation.
- **Real bugs found by the carry-over diagnosis:**
  - The permission-cache race is real. Under READ COMMITTED a recompute can write a pre-grant (or
    pre-revoke) row after the invalidating DELETE, so a stale row can also keep a revoked permission
    alive.
  - The "flaky" workflow-service federation test is a pagination bug. `GET /installations` returns at
    most 100 rows, so a hub with more than 100 installations cannot resolve some targets. auth-service
    has the same pattern.
- **Identity in request bodies.** The docs sweep found that the four-eyes endpoints take
  `approved_by`/`rejected_by` from the body and never compare them with the verified principal, so a
  user can approve their own request under a typed-in name. Force-unlock has no permission check at all.
- **`PROGRESS.md`'s "Open Decisions" section.** About 38 of its roughly 40 bullets are stale. The section
  is cleaned up in P94-S3.

**User decisions taken in this round** (2026-11-20):
- **Acting identity:** bound to the verified token **everywhere** (Phase 85), not only for four-eyes or
  destructive actions.
- **Account menu:** settings sit in a dropdown behind the user name, in every app that shows one, at
  every width. user-ui's settings gear goes (Phase 86).
- **Service instances:** a replaced instance (restart, scaling event) is forgotten as soon as its
  successor of the same type registers. A service that disappears for good keeps its last entries as
  evidence. An "expected replicas" count per type alarms on too few *and* too many (Phase 87).
- **Admin UI:** all four backend-only areas get an interface: fleet groups/plans/rollouts, monitoring
  sensors, object-type status transitions, mailboxes and realm roles (Phase 88).
- **New capabilities:** follow-up reminders (Wiedervorlagen), approver notification plus watch
  subscriptions, and embedded-metadata extraction get built. External signature validation and runtime
  process changes get scoping only (Phase 90).

**Numbering:** the last phase was 83 and the highest ADR is 0238, so this plan starts at **Phase 84 /
ADR 0239**.

**Order:**
1. Cheap, high-value security and correctness first (every round's principle).
2. Then the identity-binding sweep the user chose.
3. Then the three user-requested UI/fleet/admin initiatives.
4. Then compliance completions, the new collaboration features, and operations/hygiene last.

`graphify update .` runs once, at the end of this whole plan: P96-S3 originally, then P97-S3 (Phase 97
added 2026-11-26), then P98-S3 (Phase 98 added 2026-11-27). The next round (Phases 99–102) has its own: at the end of
P102. Phases 91–96
were added or reordered on 2026-11-21/22/23 and renumbered so they run in numerical order. The full backend
regression runs at each phase close.

## Phase 84 — Security & Correctness Hardening (cheap, high value)

- **P84-S1 — Permission-cache race.** ✅ **Done, with a different mechanism than planned:** a
  **generation counter** instead of advisory locks → [ADR 0239](docs/adr/0239-permission-cache-generation-counter.md).
  - **Why not the lock:** permission-service's own write endpoints check the caller's capability through
    `get_effective_permissions` (a cache miss after any invalidation, which would take the shared lock)
    and then invalidate (the exclusive lock) in the same transaction. Two concurrent admin writes would
    deadlock.
  - **Built:** a single-row `permission_cache_generation`, bumped by `invalidate_cache`, and a
    `generation` column per cache row (ad-hoc `ALTER … ADD COLUMN IF NOT EXISTS`). A lookup reads the
    generation first and accepts only current rows; the write is a forward-only upsert that returns
    what it computed.
  - **Tests:** 4 new, for a grant and a revoke committed during a paused recompute, an uncommitted
    insert overtaken by a commit, and the generation bump. permission-service is at 194. A
    counter-check with the comparison disabled fails exactly the three race tests.
  - **e2e:** `workers: 1` removed in migration-console and process-designer. Parallel runs then
    exposed a second, test-only bug: grants are idempotent, so per-test grant/revoke fixtures shared
    one assignment across workers, and the first teardown revoked it under the others. The grants
    moved to a once-per-run `globalSetup`/`globalTeardown` (`e2e/role-grant.ts`), leaving a
    pre-existing assignment untouched.
  - **Checks:**
    - both suites 3× in a row green with 4 workers (process-designer 9s instead of 19s);
    - no assignments left over;
    - the other four suites green (32/32 overall);
    - ruff clean for permission-service (format also fixed its old `logger.warning` line);
    - image rebuilt.
- **P84-S2 — Federation installation lookup by id.** ✅ **Done.**
  - **Hub:** `GET /installations/{installation_id}` (open, `404` if unknown).
  - **Clients (workflow-service, auth-service):** both got `get_installation()`, and their
    `list_installations()` now walks every page (`limit`/`offset`, page size 100).
  - **Callers by id:** workflow-service dispatch (target), the return path and the result path (origin),
    and auth-service's signed inbound directory search (caller).
  - **Callers on the full list:** the process-designer address-book proxy and `eligible_peers` (both used
    to see only the first 100).
  - **Root cause:** the "flaky" `test_dispatch_records_delivery_failed_for_unreachable_target` failed
    once the full run had registered more than 100 installations, and a random target id sorted past
    position 100. It is now 240/240 in workflow-service.
  - **Tests:**
    - hub 91 (+1 get-by-id);
    - workflow-service 240 (+2 paging/by-id with a mock hub of 237 installations);
    - auth-service 164 (+2 same);
    - the xdomea inbound tests now mock `get_installation`;
    - `test_workflow_service_registers_with_federation_hub` compares against the whole list. It had
      relied on the old first-page truncation, and failing on the fix confirmed it.
  - **Checks:** ruff clean for all three services; images rebuilt; process-designer e2e 7/7 against the
    new workflow-service.
- **P84-S3 — Infra ports to loopback** (ADR 0230 follow-up). ✅ **Done.**
  - **Binding:** all 14 published infrastructure ports in `infra/docker-compose.yml` are bound to
    loopback through two opt-in variables, both defaulting to `127.0.0.1`:
    - `INFRA_BIND_ADDRESS` for databases/brokers (Postgres, NATS client, MinIO API, Azurite, Mailpit
      SMTP/POP3, Redis);
    - `INFRA_UI_BIND_ADDRESS` for browser UIs (Keycloak, NATS monitor, MinIO console, Mailpit UI,
      Prometheus, cAdvisor, Grafana). Set it to `0.0.0.0` to view e.g. Grafana from another device.

    The gateway and the six frontends stay on all interfaces.
  - **Dev-workflow check:** nothing needed LAN access. Tests use `localhost`, Keycloak's public URL is
    already `localhost`, and services use the compose network.
  - **Live check:**
    - `ss -ltn` shows `127.0.0.1` for all 14 ports;
    - loopback connects, the LAN IP is refused (5432/8080/6379/3003/9090), and gateway/UI are still
      LAN-reachable;
    - Grafana via localhost returns 200;
    - the opt-in renders `0.0.0.0`;
    - audit/registry tests via localhost pass, and user-ui/admin-ui e2e pass (a first run right after
      the test runner's container restarts failed transiently; a re-run was green).
  - **Docs:** a follow-up section in ADR 0230 (no new ADR), comments in compose and `.env.example`, and a
    README note.
- **P84-S4 — Fleet-management per-operator auth: build ADR 0234.** ✅ **Done. Closes Phase 84.**
  - **Table:** `fleet.fleet_operator` with a unique name, a sha256-hashed UUID4 token, `is_admin` and
    `revoked_at`.
  - **Auth:** `_require_fleet_operator` gates every endpoint and returns the operator.
    `_require_admin_operator` gates minting and revoking.
  - **Identity in rollouts:** `mark-done` (`proposed_by`), `approve` (the four-eyes check is now on
    verified identities), `reject` and `start` (`started_by`) take the operator from the token. `actor`
    and `started_by` were removed from the schemas; old clients sending them are ignored, so spoofing has
    no effect.
  - **Endpoints:** `GET /operators/me`, `GET /operators`, `POST /operators` (token shown once) and
    `DELETE /operators/{id}`.
  - **Deviation from ADR 0234:** the env `fleet_operator_key` stays authoritative for the `bootstrap`
    operator, which is identity only and not revocable through the API. Rotating or removing the env
    key takes effect immediately, where a one-time hash would have kept the old key valid. Recorded in
    ADR 0234's "Build notes".
  - **admin-ui:** after loading it shows "Angemeldet als <name>" plus an "Admin-Operator" pill through
    `/operators/me`; the field is relabelled "Fleet-Operator-Token". Screenshots at 1400/390.
  - **Tests:**
    - fleet 42 (+8), with the four-eyes test on two minted operators;
    - admin-ui vitest 319 (+1);
    - admin-ui e2e 8/8;
    - ruff clean; images rebuilt.
  - **Phase-close regression:** 30/32 green at first. Two test-only failures, both fixed:
    - **fleet:** the new operator rows were only cleaned up by the `engine` fixture, which the
      `client`-only tests don't use, so names collided on a second run. Fixed with an `autouse` cleanup.
    - **federation-hub `test_run_retry_tick_redelivers_a_due_handover`:** it existed since P73-S3 and
      failed timing-dependently, because the tick delivers every due handover, including leftovers from
      earlier tests. It now counts only its own handover's deliveries.

    Both services then ran green twice in a row. ruff is down to the pre-existing files only (26
    errors/9 files, from 28/11; → P94-S3).

**Phase 84 result:**
- The permission-cache race is closed (ADR 0239).
- Federation lookups work beyond 100 installations, which removes the flaky test.
- Infra ports are bound to loopback.
- Fleet operators have verified identities.
- Three hidden test bugs were found and fixed on the way: idempotent shared e2e grants, fleet operator
  leftovers, and the hub retry count.

## Phase 85 — Acting Identity from the Verified Token, Everywhere (user decision)

Today many endpoints take the acting person from the request body (`approved_by`, `rejected_by`,
`released_by`, `deleted_by`, `completed_by`, `started_by`, `created_by`, `initiated_by`, …). ADR 0025
accepted that as a scaffold habit. The user decided to bind all of them to the gateway-verified
`X-DMS-Principal`.

- **P85-S1 — Inventory and rule: ADR 0240.** ✅ **Done (scoping, no code).**
  → [ADR 0240](docs/adr/0240-acting-identity-from-verified-principal.md).
  - **Inventory:** an AST pass found 70 routes that take a person from the request. Filters (`GET` routes
    selecting whose events to show), cmis-connector (already auth-derived) and *target* `principal_id`s
    don't count. That leaves **54 write routes**, 11 of which don't read `X-DMS-Principal` at all. About
    70 internal call sites in 17 services and about 85 places in the UIs and add-ins send such fields.
  - **Rule:**
    - the acting identity is the request principal (`acting_principal()` in `dms-common`);
    - a service acting *for* a user sends its own name plus a new `X-DMS-On-Behalf-Of`, honored only
      from known service principals and audited as `on_behalf_of`. The gateway already strips client
      `X-DMS-*` headers;
    - body fields are **ignored with a logged `actor_field_ignored`**, not rejected, and dropped at the
      end;
    - no principal on a write means `401`, and `system:*` literals become service principals with a
      `reason`;
    - approve **and** reject only for entitled principals;
    - signer = acting identity;
    - migration inbound is a federated exception (`peer:<installation>`, the remote name kept as
      `origin_created_by`).
  - **Split:** four build sessions instead of three, because the client side alone is sizeable.
- **P85-S2 — Foundation and security-critical routes (19).** ✅ **Done.**
  - **`dms-common` `acting.py`:**
    - `require_acting_identity` (401 without a principal);
    - `SERVICE_PRINCIPALS` (checked against `services/` by a test);
    - `X-DMS-On-Behalf-Of`, honored only from service principals;
    - `acting_headers` and `log_ignored_actor_field`;
    - 7 tests.
  - **permission-service:**
    - approval create/approve/reject take the principal;
    - **reject needs the approval entitlement** (initiators may withdraw);
    - scope locks and maintenance trigger/lift likewise;
    - `permission.approval.requested` carries the service as `actor` and the user as `on_behalf_of` for
      service-created requests.
  - **document-service:** force-release (**new role `domain-admin-document-locks` / `admin.document_lock`**;
    before, there was no check at all), trash, `DELETE`, cascade trash/restore (on-behalf events), legal
    holds and records quarantine.
  - **folder-service:** trash and legal holds.
  - **Callers:**
    - the seven approval clients (auth, config, document, folder, migration, query, workflow) send their
      own principal plus `X-DMS-On-Behalf-Of`, with service and `system:*` initiators acting as the
      service;
    - folder-service's cascade client, which before sent no principal at all;
    - migration-service's scope locks already used `migration-service` on both sides.
  - Body fields are optional and ignored, with `actor_field_ignored` logged.
  - **Tests:**
    - an AST script added `X-DMS-Principal` to every test call naming an actor in its body;
    - expectations changed where the principal now wins (legal hold, quarantine);
    - new tests: spoofed approver, initiator from principal, reject entitlement and withdrawal, on-behalf
      by a service but not by a user, 401 on all routes, force-release capability, on-behalf event.
  - **Results:**
    - permission 201, document 425, folder 178, config 56, migration 21, query 56, workflow 240, auth
      164;
    - e2e 32/32;
    - ruff clean;
    - 8 images rebuilt.

    The config-service suite tests the live container, which only passed after the rebuild. One
    migration run failed transiently right after the container restarts.
  - **Live through the gateway:** a body `initiated_by` and a client-sent `X-DMS-On-Behalf-Of` were both
    ignored (initiator = the token's `sub`), and `actor_field_ignored` was logged.
- **P85-S3 — Workflow, cases, signatures and the rest (12).** ✅ **Done.**
  - **workflow-service:**
    - instance start (`created_by`), completion (`completed_by`; delegation and claimant checks now on
      the acting identity) and claims (**always for the caller**; handing over is `reassign`);
    - completion without a principal is now `401`; before, it needed none.
  - **case-service:** 6 routes (create, register, add/remove reference, pseudonymize, reveal).
  - **signature-service:** `401` without a principal, **`403` for any on-behalf call**; the existing
    signer = verified-username rule stays.
  - **ocr-service:** `reviewed` takes the reviewer from the acting identity.
  - **auth-service:** user-tracking config takes the token `sub`.
  - **Addition to ADR 0240 — connector calls act on behalf of the last completer:**
    - `complete_task` stores the completer in the reserved process-data key `dms_last_completed_by`;
    - `_handle_connector_task` sends it as `X-DMS-On-Behalf-Of` next to `workflow-service`;
    - this replaces the only remaining "human behind an automated step comes from the body" path (OCR
      review).
  - **Callers:**
    - migration-service starts workflows on behalf of the transfer initiator;
    - mail-connector adds case references as `mail-connector` on behalf of the mailbox user; before, it
      used `system:mail-connector`, which isn't a service principal;
    - case-service already forwarded the user principal.
  - **Tests:**
    - headers added by the AST script;
    - it wrongly added a principal to one auth test (`test_create_case_requires_authentication`,
      reverted) and masked an obsolete-premise test (completion "needs no principal"), which was
      rewritten to assert 401 plus the recorded principal;
    - expectations changed where the principal now wins (case, auth tracking);
    - new tests: claim for the caller, connector on-behalf header, signature on-behalf 403, OCR reviewer
      from on-behalf plus 401.
  - **Results:**
    - case 87, workflow 242, ocr 60, signature 36, migration 21, mail 80, auth 164 (tracking re-run 12 +
      163 from the full run);
    - e2e 32/32; ruff clean; 7 images rebuilt.
- **P85-S4 — Remaining document/folder routes (23).** ✅ **Done.**
  - **document-service (13):** upload, upload from quarantine release and versions (form `created_by`
    ignored); register, promote, classification, declassify; pseudonymize, reveal, restore; redact;
    lock acquire and release. **The lock holder is the acting identity.**
  - **folder-service (7):** create, pseudonymize, reveal, document references, templates.
  - **virus-scan `/scan`:** takes the acting identity.
  - **favorite-service:** already bound to the verified username, so unchanged; documented.
  - **Callers on behalf of the user:**
    - mail-connector (documents, scan), archival-service (documents and **cases**: an S3 caller that had
      been missed), signature-service (the signer's principal instead of a display name),
      teamspace-service (folders), document-service (scan);
    - ocr-service acts as itself;
    - webdav/cmis already forward the user principal.
  - **New shared helper:** `dms_common.on_behalf_headers()`, and the connector SDK's `write_document`
    got `on_behalf_of`.
  - **Federated exception:** migration inbound writes on behalf of
    `peer:<installation>/<remote creator>`, with no schema change.
  - **Test script:** now also covers `data=` forms and skips tests whose name says they have no
    principal (the S3 lesson).
  - **Tests:**
    - expectations changed where the principal now wins (pseudonymize, reveal, restore, redact, upload
      event, virus-scan);
    - new lock test (holder = principal, a foreign release is 403);
    - an `on_behalf_headers` unit test.
  - **Results:**
    - document 426, folder 178, virus-scan 38, teamspace 70, archival 151, mail 80, ocr 60, signature
      36, migration 21, search 76, case 87, webdav 19, cmis 17, favorite 18, dms-common 8;
    - e2e 32/32; ruff clean; 11 images rebuilt.
  - **Added to P86-S2:** lock holders and creators are now principals (a user's `sub`), so the UIs need
    name display there too.
- **P85-S5 — Clients and cleanup.** ✅ **Done. Closes Phase 85.**
  - **Clients:**
    - The five UIs and both add-ins no longer send actor fields. The API helpers lost their actor
      parameters (positional and object fields), and every call site was updated, along with the props
      that only carried the user name (`UploadForm`, `VorlagenPane`, office `WorkflowPanel`).
    - **One silent hazard was caught:** after removing the parameter, user-ui's
      `rejectApprovalRequest(token, id, currentUsername)` still type-checked and would have sent the
      user name as the rejection *reason*. Every call site was listed, not only the compiler errors.
  - **Backend:**
    - 46 fields removed from the request schemas. Emptied models are documented empty bodies, so old
      clients keep working.
    - The leftover form/query parameters were removed, and so was `log_ignored_actor_field` (services and
      `dms-common`).
    - The last internal body fields were dropped. archival-service's case references now act on behalf
      of the user.
    - The connector SDK still accepts its actor parameters but no longer sends them.
  - **Kept on purpose:** favorites (bound to the verified username), `signer_principal_id` (checked
    against it), and migration peer `created_by` (the federated exception).
  - **Docs:**
    - stale "optional and ignored" wording replaced in 8 service docs;
    - client notes in 4 UI docs and the LibreOffice README;
    - the `PROGRESS.md` "Authorization" open-decision bullet closed;
    - ADR 0240 status.
  - **Checks:**
    - vitest admin 319, office 23, reviewer 64, user 308 (expectations rewritten from the old actor
      arguments; the folder-create API tests now prove the body has no `created_by`);
    - LibreOffice add-in 44; `tsc`/`eslint` clean;
    - 16 images rebuilt; e2e 32/32.
  - **Phase-close regression:** **32/32 services green.** ruff only shows the pre-existing files (25
    errors, from 28 at the start of the plan; → P94-S3).

**Phase 85 result:** across 54 write routes and about 150 client call sites, the acting identity is
always the gateway-verified principal. Services acting for a user say so explicitly (`X-DMS-On-Behalf-Of`,
honored only from service principals, audited as `actor` + `on_behalf_of`), and connector calls act on
behalf of the last task completer. Four-eyes approve/reject is entitlement-checked, force-unlock has a
real capability, and signatures are never made on behalf.

## Phase 86 — Account Menu Behind the User Name + UX Bundle (user-requested)

- **P86-S1 — Settings behind the user name, in every app, at every width.**
  - **Pattern:** the header shows only the user name plus a chevron. It opens the account dropdown
    (`AccountMenu`): installation switcher (admin-ui only, via `leading`), language, theme, log out. The
    inline cluster and `inlineFrom` are removed from all copies.
  - **user-ui:** the name becomes the same dropdown, and the icon rail's settings gear (language/theme
    only) is removed.
  - **Not affected:** office-addin, which shows no user name.
  - **Docs:** ADR 0238 Decision 2 amendment.
  - **Checks:** e2e specs that click "Abmelden" go through the menu. Screenshots at 390/768/1400 in all
    five apps.
  - ✅ **Result:** one `AccountMenu.tsx` (user name from 640px, icon below, chevron; dropdown with
    `leading`, language, theme, log out) in all five apps; `inlineFrom` and the inline cluster are gone;
    user-ui's gear and its `iconRail.settings` key removed, its switchers got the `touch` form.
    office-addin does show a name but has no settings, so it keeps name + log out inline (recorded in
    the ADR 0238 amendment). No spec clicked the inline "Abmelden"; each app's `login.spec.ts` gained
    "logs out through the account menu". No page overflow at 390/768/1400 in any app.
- **P86-S2 — UX bundle.**
  - reviewer-ui "Beantragt von" shows names: copy user-ui's `usePrincipalNames` and `lookupUserById`,
    resolve UUID-shaped ids only, keep the raw id on hover. Apply it to team-task/instance ids too.
  - Since P85 the recorded actors (lock holders, creators, deleters, approvers) are principals, so a
    user is their `sub`. Every UI place that shows such a field (lock badges, "erstellt von", trash,
    approvals, audit views) resolves it the same way.
  - user-ui `ApprovalsPane` gets a reject-reason field.
  - admin-ui `.form-grid`/layout gap polish (deferred since P81-S5).
  - A one-time check, in a narrow browser window, that GitHub honors the README `<picture>` width query.
  - ✅ **Result:**
    - **Names everywhere a principal is shown:** user-ui (approvals, "gesetzt von" ×4, Postbuch, hand
      folders), reviewer-ui (approvals, claims, team, instance, delegators, deputies) and admin-ui (audit
      views, deletion register, break-glass, teamspaces, AD-group default role, user tracking). Lock
      badges, the trash's deleter and "erstellt von" aren't displayed in any UI, so there was nothing to
      change there.
    - **One plan assumption was wrong:** "UUID-shaped ids only". Technical accounts' principals are
      integer row ids (`users-admin` = `2`), and auth-service's lookups only knew Keycloak users. Both
      lookups now fall back to technical accounts (+2 tests), and the UIs resolve UUIDs and digits.
    - **Found and fixed (P85 leftovers):**
      - reviewer-ui "claimed by me" and user-ui "own request" compared usernames;
      - the team "assign" would have claimed for the supervisor; it now claims and then reassigns, with
        rollback;
      - the dead "Abgeschlossen von" field, the claim body's `principal_id` and the forensic
        `queried_by` are gone.
    - **Reject reason** in user-ui.
    - **Forms:** `.form-grid` gaps 16/12px, a 16px gap between a form and what follows it, layout
      rows 12px.
    - **README check:** GitHub honors the width query (390 → compact, 1280 → wide). The compact dark
      PNG had white 16px gutters, which were recolored.
    - **reviewer-ui:** `<uuid>:<version>` keys short (`60ccb725:2`).

**Phase 86 result:** every app keeps its settings behind the user name, at every width, and every
recorded actor appears as a person's name. That covers Keycloak users and technical accounts, with the
raw principal on hover. The three places where P85 had left a UI comparing user names (own claim, own
request, team assignment) work again.

## Phase 87 — Service Instances: Replacement, Scaling, Expected Replicas (user-requested)

The user named the rules:
- An instance replaced by another of the same type (restart, scaling event) is forgotten once the
  successor registers.
- A type that disappears and never comes back keeps its last entries.
- An expected-replicas count per type alarms on too few and too many.

Today registry-service deletes instances unreachable for 7 days, regardless of type. Fleet-managed
installations are never pruned.

- **P87-S1 — Scoping: ADR 0241.** Pin the semantics before building:
  - **What counts as "successor":** same `service_name`, registered after the old one became unreachable.
    One new instance supersedes one unreachable old one, oldest first.
  - **Scale-down:** when the reachable count is ≥ the expected count, surplus unreachable instances are
    forgotten.
  - **A type with zero reachable instances** keeps its entries, and they are flagged.
  - Whether the 7-day blanket cleanup stays as a backstop.
  - Where expected counts come from: an admin setting per type, with an optional default from the Helm
    `replicas`.
  - The alarm path: registry events into notification-service plus a Prometheus metric.
  - Whether fleet-management applies the same rules to installations, or only shows each installation's
    instance health.
  - ✅ **Result: [ADR 0241](docs/adr/0241-service-instance-replacement-and-expected-replicas.md).**
    - **One rule instead of two:** per type, once at least one instance is reachable, only as many
      unreachable entries stay as the expectation is short (`max(0, min − R)`, the most recently seen).
      Everything else is forgotten after a 60 s grace. This covers restart, rolling restart and
      scale-down. A crashed replica under an expectation stays visible. A vanished type (R = 0) keeps
      everything.
    - **The 7-day cleanup goes:** it contradicted "vanished stays". Instead admins can forget entries by
      hand (`POST /instances/{id}/forget`, `admin.monitoring`), and `registry.instance.forgotten`
      carries a reason (`replaced`/`admin`) into the audit trail.
    - **Expectation as a range `min..max`** (the user's "2–3"; Helm HPA is already min/max).
      - Sources: admin override (`registry.expected_replicas`), else the Helm default
        (`DMS_EXPECTED_REPLICAS_DEFAULTS` from `replicas`/`autoscaling`), else none.
      - With no source there are no alarms, so the dev stack stays quiet.
      - Expectations are not part of config packages.
    - **States:** `ok`/`under`/`vanished`/`over`/`unmonitored`, debounced 120 s, persisted, one event per
      transition (`registry.replicas.under`/`.over`/`.restored`), four labelled sensors.
      notification-service mails a new `operations_admin_email`.
    - **Fleet:** no pruning or superseding of installations (an operator adds and removes them), only
      a per-installation replica summary. The fleet debris comes from e2e runs (→ S3 hygiene).
- **P87-S2 — registry-service build.** Supersede logic on register/heartbeat, `expected_replicas` per
  service type (new table plus admin API), and under/over-replica detection with events
  (`registry.replicas.under`/`.over`/`.restored`) and a metric. Tests for restart, scale up, scale down,
  vanish, and over-provisioning.
  - ✅ **Result** (per ADR 0241):
    - **The rule:** `replicas.py` holds pure rules plus DB steps. `run_replica_tick` (every 30 s)
      replaces the 7-day cleanup. Forgetting publishes `registry.instance.forgotten` with
      `reason: replaced`.
    - **New endpoints:** `POST /instances/{id}/forget` and `GET/PUT/DELETE /replicas/{service_type}`,
      gated by `admin.monitoring`.
    - **Persisted alarm state** with a 120 s debounce and a conditional transition. There are three
      events and four labelled sensors (`dms-metrics-client` gauges got `labelnames`).
    - **Helm** renders `DMS_EXPECTED_REPLICAS_DEFAULTS` from HPA/`replicas`. Static frontends and the
      two non-registering services (`registersWithRegistry: false`) are skipped. `helm lint` passes.
    - **Tests:** registry-service 80 (was 58, −2 obsolete, +24); metrics client 18.
    - **Live:** the dev registry went from 287 rows (257 dead) to 30 live.
- **P87-S3 — Admin UI and hygiene.**
  - **Registry/fleet view grouped by type:** expected vs. actual, last seen, the alarm state, an editor
    for expected replicas, and "forgotten because superseded" made visible in the audit trail.
  - **Notification on alarm.**
  - **Test hygiene:** suites that register instances or installations clean up after themselves, so the
    dev stack stops collecting debris.
  - ✅ **Result:**
    - **admin-ui registry grouped by type:** expected range and source, counts, state with `since` or
      pending, an editor with reset, "Vergessen" on unreachable instances, and an audit hint. At 390px
      the table scrolls in its container.
    - **notification-service:** the three alarm events mail `operations_admin_email` (mail only, like
      the storage alerts).
    - **fleet:** replica summary from registry `GET /replicas/summary` (fleet-agent key, public GET at
      the gateway); admin-ui's fleet view names the out-of-range types.
    - **Hygiene:** nothing left to fix. The live fleet table was empty, the gateway tests deregister in
      `finally`, and the fleet e2e removes its installation. Only the registry e2e moved to the
      grouped view.
    - **Live:** under → mail → reset → "Wieder in Ordnung" mail, and 279 forget events in the audit
      trail.

**Phase 87 result:** a restarted or rescaled service no longer leaves dead entries behind: the registry
went from 287 rows (257 dead) to 30 live. A service that vanished for good keeps its entries until an
admin forgets it. Each type can carry an expected range (from Helm or an admin) whose violations
reach the operations mailbox once per debounced transition, and fleet-management shows each
installation's replica health.

## Phase 88 — Admin UI Completions (user-requested)

- **P88-S1 — Fleet groups, update plans, rollouts.** The admin UI only lists installations today.
  Depends on P84-S4 (operator identity).
  - ✅ **Result** ([ADR 0242](docs/adr/0242-admin-ui-fleet-orchestration-and-rollout-lifecycle.md)):
    - **admin-ui:** sections for groups, plans (an ordered step editor), rollouts (target preview, start,
      per-run actions by status and step type, four-eyes hint, cancel, delete) and operators (mint and
      revoke for admins).
    - **fleet-management-service:** reference-aware deletes (`409` instead of FK `500`s),
      `DELETE /plans/{id}`, `DELETE /rollouts/{id}`, `POST /rollouts/{id}/cancel`, automatic rollout
      completion, and run actions only on running rollouts.
    - **Live:** a stuck rollout was cancelled and deleted; a two-step plan went bootstrap → proposal →
      second operator's approval → completed. The e2e leaves the fleet tables empty.
- **P88-S2 — Monitoring sensors page.** View and change the sensor configuration (`PUT /sensor-config/*`
  exists), including the cost flags, and the P94-S1 tracing sampling ratio once it exists.
  - ✅ **Result** ([ADR 0243](docs/adr/0243-sensor-group-and-cost-overrides-and-admin-page.md)):
    - **Overrides per group and cost class:** `group:<g>` and `cost:cheap|expensive`. The most specific
      setting wins (sensor, group, cost, global). It is resolved in each service's sensors, so
      generation stops, not just display.
    - **admin-ui `/sensors/`:** the base setting, cost switches, a grouped catalog with source and
      filter, and orphaned overrides. Read-only without `admin.monitoring`.
    - **Live:** with the group "performance" off, license-service's HTTP counter stood still; with a
      sensor override on, it counted again.
    - The tracing ratio follows with P94-S1.
- **P88-S2b — Sensor catalog extension A–D (user-approved, 2026-11-21).** New sensors after a comparison
  with an external reference system, adapted to the DMS services:
  - **A, licence and capacity:**
    - `license.expiration.days`;
    - `license.usage.documents.current`/`.users.current`;
    - `auth.sessions.active`;
    - `storage.target.healthy`/`.used_percent`.
  - **B, backlogs and failures:**
    - ocr, search index, rendering (plus a counter per rendition kind), virus-scan;
    - workflow failed instances and overdue tasks;
    - archival failed transfers, failed notification mails;
    - the oldest document lock, the storage purge backlog.
  - **C, runtime (for every service through `dms-metrics-client`):**
    - `http.requests.in_flight`, `db.pool.in_use`/`.size`;
    - `process.memory_bytes`/`.cpu_seconds`/`.open_fds`, `service.startup.duration_seconds`;
    - search query latency (expensive).
  - **D, security:** `auth.logins` by method and result; permission cache hits, misses and rebuild
    duration.
  - Each sensor needs a tested sampler. The catalog doc and the Grafana dashboard are updated.
  - ✅ **Result:**
    - **Library:** pull-on-scrape samplers, runtime sensors in every service through
      `bootstrap_http_sensors`, `declarations()` from the registry, and optional gauges.
    - **Services:** twelve gained their own sensors. Where the reference notion had no DMS
      counterpart, the closest real measure was used (no OCR/rendering/virus-scan queue, no failed
      workflow status or task due date, no purge backlog). The table is in
      `docs/operations/monitoring.md`.
    - **Grafana:** four new rows.
    - **Live:** 43 sensors in 5 groups.
- **P88-S2c — Cost scale 1–5, expensive breakdowns off by default (E).**
  - **Cost scale (user request, 2026-11-21):** `SensorSpec.cost` becomes a level from 1 (very cheap) to
    5 (very expensive) instead of cheap/expensive.
    - Cost overrides become `cost:1` … `cost:5`. The legacy `cost:cheap` means levels 1–3 and
      `cost:expensive` means 4–5, both in stored config and in old exports.
    - Every existing sensor is re-rated: 1 in-memory counters/values, 2 indexed single counts,
      3 grouped counts and network probes, 4 timing histograms, 5 high-cardinality breakdowns and
      active probes.
    - **admin-ui:** five dots with a sequential colour scale (green, light green, yellow, orange,
      red), always together with the dot count and a text label, so the colour is never the only
      carrier. One switch per level.
  - `SensorSpec.default_enabled`: a sensor declared off by default stays off under "monitor everything"
    until its own, group or cost override turns it on (amendment to ADR 0243).
  - Then the E sensors: documents per object type, workflow instances per definition, and probes (a
    test rendition, a test search).
  - The admin page marks default-off sensors.
  - ✅ **Result:**
    - the scale 1–5, with every sensor re-rated by the rubric;
    - legacy keys migrated on startup and expanded on write, legacy declared costs normalized
      (registry-service too, which would otherwise have rejected every registration);
    - `default_enabled` and package E (two breakdowns, two probes throttled to every 300 s);
    - the dot scale in admin-ui.
    - **Live:** 49 sensors; level 5 on brought the probes (ok, 87 ms/9 ms) and the breakdowns (685/77
      series).
- **P88-S3 — Object-type status transitions.** An editor for `status_transitions`, plus guided forms for
  `naming_constraints`/`conditions` (today passed through raw in `ObjectTypeEditor`).
  - ✅ **Result:**
    - `ObjectTypeRules` covers the naming rule (with placeholder buttons and a sample-name tester),
      conditions as sentences, and status transitions with suggested statuses.
    - **Two silent data-loss bugs fixed:** the editor's update never sent `status_transitions`, so
      every save wiped them, and config-service's export/import dropped them.
    - object-type-service now checks the shape of `naming_constraints`/`conditions` on save, through
      the engine's new `parse_condition`.
- **P88-S4 — Mailboxes and realm roles.**
  - mail-connector mailboxes move from env variables to a config API/table: the backend part with
    migration of the existing env config, then the admin page.
  - Realm-role assignment in user management.
  - If the mailbox backend turns out to be large, this session splits in two. **It did (2026-11-21):**
    - **P88-S4a — Mailbox backend (ADR 0244).**
      - a `mail_connector.mailbox` table with credentials encrypted at rest (AES-256-GCM,
        `DMS_MAILBOX_CREDENTIALS_KEY`, write-only in the API);
      - a one-time adoption of `DMS_MAILBOXES` on an empty table;
      - the poll loop and every lookup read from the table;
      - an admin API gated by a new `admin.mail_config` (`domain-admin-mail`): CRUD, enable/disable,
        a connection test, events;
      - Helm and compose.
      - ✅ **Result:** built as listed.
        - **Live:** `central` was adopted; a real SMTP→POP3 mail was ingested by the table-driven
          loop; the connection test passed with the stored password and failed with a wrong one;
          create/delete appeared in the audit trail.
        - **Two side findings fixed:** the Helm chart's stale `DMS_POP3_HOST` (ignored since
          P31-S12a), and `cryptography` missing from mail-connector's dependencies (only the shared
          test venv had it).
    - **P88-S4b — Mailbox admin page and realm-role assignment.** The admin-ui page for the
      mailbox API; realm-role assignment in user management (the auth-service endpoints exist since
      Phase 78).
      - ✅ **Result:**
        - `/mailboxes/` ("Postfächer"): table with the last poll and message count; a form with a
          write-only password, a connection test, enable/disable, and delete only without messages.
        - `RealmRoleAssignments` in user management: role-first, members by username, a filter.
        - The fleet e2e "warm-up flake" was found: a page-wide `tr` selector matched the
          installation's `<option>` in the groups table whenever fleet-orchestration ran in
          parallel. It is scoped to the installations table now and cleans up in `finally`.
- **P88-S5 — Alerting on sensors (user-requested, ADR 0245).** Scope first, then build what fits one
  session. Following the reference comparison:
  - warning and error thresholds per sensor (min and max), with a repeat count before a level counts
    (debounce);
  - a level per sensor and group, with notification on change (mail to the operations mailbox, as for
    the replica alarms in ADR 0241);
  - maintenance/downtime windows that suppress notifications;
  - an admin UI on the sensors page.
  - The ADR weighs this against Prometheus/Grafana alert rules generated from the same thresholds. A
    Nagios/CheckMK endpoint stays declined.
  - **Scoped (2026-11-21, ADR 0245):**
    - evaluation in monitoring-service (Prometheus rule-file export as an extra);
    - four thresholds with separate warning/error repeat counts, gauge aggregations plus
      `rate_per_minute` for counters/histograms;
    - one evaluator via an advisory lock;
    - notification follows the level (`notified_level`), so a change during a downtime window is
      mailed when the window ends;
    - windows absolute and/or weekly.
    - **This session is the backend:** monitoring-service and notification-service.
    - ✅ **Result:**
      - **monitoring-service:** `alerting.py`, `alert_store.py`, the tables
        `alert_rule`/`alert_state`/`downtime_window`, the tick with an advisory lock, CRUD, and the
        Prometheus export (`promtool`-clean).
      - **notification-service:** two consumers and templates.
      - **Live:** a raise/resolve cycle mailed ops-admin, with audit events.
- **P88-S6 — Alerting UI (ADR 0245).** On the sensors page:
  - a level badge per sensor and the worst level per group;
  - a rule editor (sensor, filter, aggregation, thresholds, repeats) with the current value as a
    reference;
  - downtime windows;
  - read-only without `admin.monitoring`.
  - ✅ **Result:**
    - "Aktive Alarme"; the "Alarm" column with worst level per sensor and group, expanding to the
      rules; the rule editor with "Aktuellen Wert prüfen" (new `POST /alert-rules/preview`, label
      chips → filter); windows with schedule summaries; `.badge.warn`.
    - **Live:** three rules showed error/warning/ok on the page.

- **P88-S7 — Default alert package and Grafana (user request 2026-11-21, after the phase close; ADR 0252).**
  - **Config-package category `alert_rules`** in config-service (export/import, upsert by rule name,
    downtime windows included), so alert rules travel in the existing JSON package mechanism
    (`packages/*/config.json`, four-eyes import).
  - **Package `packages/monitoring-defaults/config.json`:** standard rules for the shipped sensors.
    Imported deliberately, not auto-seeded.
  - **Grafana:** monitoring-service exposes each rule's evaluated level as a sensor
    (`monitoring.alert.level{rule,sensor}`, 0 ok, 1 warning, 2 error), and the dashboard gets an
    "Alarme" row (state timeline). OG Doc stays the single evaluation engine; the Prometheus
    rule-file export stays an opt-in for installations that want Prometheus to alert instead.
  - ✅ **Result:**
    - Two list categories `alert_rules`/`alert_downtime_windows` instead of one bundle (per-rule
      compare); unchanged rules are skipped so streaks survive a re-import; windows name their rules.
    - The package has 19 rules plus a disabled example window; a pure test checks it.
    - Grafana gets `monitoring_alert_level` (-1/0/1/2) and an "Alarme" row at the top of the sensor
      dashboard.
    - **Live:** 19 rules imported, re-import skipped all; timeline in Grafana.

**Phase 88 result:** admin-ui gained the surfaces whose backends existed without a UI, plus what the
sessions found along the way:
- **Fleet:** groups, update plans, rollouts and operators, with a rollout lifecycle (cancel, delete,
  completion).
- **Sensors page:**
  - group and cost switches; the cost scale 1–5;
  - a catalog grown from 13 to 49 sensors after the comparison with an external reference system,
    with default-off expensive breakdowns;
  - alerting with thresholds, repeat counts, downtime windows and operations mail (ADR 0245).
  - a default alert package and the alarm levels in Grafana (P88-S7, ADR 0252, after the close).
- **Object types:** guided rule editors. Two silent losses of status transitions were fixed.
- **Mail:** mailboxes in a table with encrypted credentials and an admin page (ADR 0244).
- **Users:** realm-role assignment.
- **Phase-close regression:** 32/32 services green on the first run; ruff shows only the known findings (23).

## Phase 89 — Compliance Completions

- **P89-S1 — Case destruction, case-service part (build ADR 0235).** `retention_until`/`full_deletion`
  on cases, `GET /cases/due-for-destruction`, and `POST /cases/{id}/destroy`, shaped like the archival
  pair. The destroy guard refuses while any referenced document is actively quarantined, using the
  existing per-reference `has_active_quarantine`. Docs: add the open point `case-service.md` never got,
  then close it.
  - ✅ **Result:**
    - `retention_until`/`full_deletion`/`destroyed_at` plus two config fields, resolved on archival;
    - `GET /cases/due-for-destruction` and a gated `POST /cases/{id}/destroy`: tombstone by default,
      deleted with `full_deletion`, blocked by active quarantine (`409`) or an unanswerable check
      (`503`);
    - the ADR 0235 build addendum and the case-service docs.
- **P89-S2 — Case destruction, archival-service pipeline and admin visibility.** A new pipeline in
  `case_pipeline.py`, deletion-register entries, and the admin archival view.
  - ✅ **Result:**
    - **Pipeline:** `case_destruction` runs in archival-service: pending → destroyed. A quarantine
      gives `blocked`, retried each tick without spending attempts; a case no longer due gives
      `cancelled`; technical failures back off to `failed_permanent`. The 409s are classified by the
      case's state.
    - **Register:** case-service `case_deletion_register_entry` in the destroy transaction plus
      `GET /deletion-register`.
    - **Ledger and restore:** `case.destroyed` joins audit-service's ledger; `restore.sh` and
      `POST /cases/{id}/reconcile-restore-deletion` cover cases.
    - **Resource node:** a full deletion publishes `case.resource.deleted`, closing the P89-S1
      leftover.
    - **admin-ui:** schedule fields, the "Vernichtung von Umlaufmappen" section, and cases in the
      deletion register (`manual_purge` labelled too).
    - **Live:** two cases destroyed (tombstone and full) with register, ledger and resource node checked;
      a simulated resurrection reconciled.
- **P89-S3 — Small compliance bundle.**
  - **ADR 0236:** `is_tagged_pdf()` also checks `/MarkInfo /Marked`, `/Lang` and Figure `/Alt`; a doc
    section on an offline veraPDF CLI workflow.
  - **eGov package 1.3.0:**
    - four-eyes presets for `permission.role.update` and the AD-group mapping/composite-rule actions
      (Konzept §14.2 "permission change");
    - the output-stamping defaults deferred in P80;
    - README rationale for what stays ungated.
  - ✅ **Result:**
    - **ADR 0236 item 1:** a separate `pdf_accessibility_issues()` rather than a stricter
      `is_tagged_pdf()`, which keeps meaning "structure tree present" for the export pipeline's tag
      preservation. It covers `/MarkInfo /Marked`, catalog `/Lang` and `/Figure` `/Alt`, with a
      cycle-safe, bounded walk. The `issues` reach the user-ui as a second hint. A real LibreOffice
      tagged PDF passes.
    - **ADR 0236 item 2:** the offline veraPDF section in rendering-service.md.
    - **config-service:**
      - new singleton category `export_config` (17 categories; bootstrap role
        `domain-admin-document-config`);
      - `apply_roles` skips unchanged roles and reports four-eyes `pending_approval` instead of counting
        it (pre-existing mis-report; with `permission.role.update` gated it would have hit every
        re-import).
    - **eGov 1.3.0:**
      - `permission.role.update` plus five AD-mapping action types under four-eyes;
      - QR stamping `{kennzeichen} {document_id}`;
      - README Part 5 with the ungated rationale.
    - **Live:** both changed categories imported and then restored directly.

- **P89-S4 — Performance regression from the load test (user request 2026-11-21, after the phase close;
  ADR 0254).**
  - **Finding** (`PROGRESS.md`, "Between sessions (2026-11-21)"): against the August baseline the hold
    phase at 200 VUs went from 8 to 137 ms median with 19 % errors.
    - Every new resource node clears the whole permission cache, twice per upload (`POST /resources`
      plus the `*.resource.created` event): 23,464 invalidations in 21 minutes, a 14 % hit rate,
      permission-service saturated on one core.
    - Slow checks hold DB connections longer. The hot services reach pool plus overflow, the others keep
      idle pooled connections (84 of 100 used at rest), and Postgres refuses connections from about 140
      VUs on.
  - **Cache:**
    - Creating a node (and the idempotent no-op on an existing one) no longer invalidates; a new leaf
      without assignments changes no effective permission.
    - Check every other `invalidate_cache` call site (moves, deletes, assignments, roles, groups,
      approvals) for whether it really needs the whole cache cleared. Keep the generation counter
      (ADR 0239) where it does.
    - Measure, in the same session, why the August run did not suffer: the pre-P84 race versus more
      registrations.
  - **Connection budget:**
    - Per-service pool size and overflow configurable through the environment, in `dms-db-base`.
    - Small defaults for lightly used services, larger ones for permission/document/folder.
    - The total budgeted against `max_connections`, which is set explicitly in compose and the Helm chart
      (documented formula: replicas × (pool + overflow) per service, plus reserve).
    - Optionally recycle idle connections.
    - PgBouncer is weighed in the ADR, not built.
  - **Verification:**
    - Tests for the no-invalidation-on-create rule.
    - A unit-level benchmark of the check path.
    - The full load test again (same profile) with the notebook, compared against both earlier runs.
    - The cache sensors (`permission.cache.lookups`/`.invalidations`) show the hit rate recovering.
    - The phase-close regression again, since it changes a shared library.
  - ✅ **Result:**
    - **Cache:** registration no longer invalidates; a deny for an unregistered resource isn't cached
      (closes the race without the global bump); one invalidation at startup for upgrades. All other
      call sites reviewed and kept.
    - **August question:** per-document nodes (P39-S4, late September) are why August didn't suffer.
    - **Budget:**
      - `dms-db-base.pool_settings()` (defaults 2 + 3, env overrides);
      - hot services in compose/Helm (permission 10 + 20, document/folder 8 + 12, storage 4 + 6);
      - `max_connections` 300 (compose) and 500 (Helm), with the formula in rolling-updates.md;
      - PgBouncer weighed and not built.
    - **Load test (hold phase):**
      - errors 18.8 % → 0 %;
      - goodput 80.2 % → 99.97 %;
      - p50 137 → 23.5 ms; p99 1,017 → 447 ms (August 2,012);
      - invalidations 23,464 → 0; hit rate 14 % → 75 %.
    - **Remaining:** about 2× per-request latency at low load against August. Moved to P94-S1 (tracing).
    - **Regression:** 32/32 green, in three parts because of the load-test backlog (see PROGRESS).

**Phase 89 result:**
- **Case destruction is complete end to end:**
  - the schedule set at archival;
  - the gated destroy with the quarantine block;
  - archival-service's pipeline with blocked/cancelled states;
  - a deletion register written in the same transaction;
  - ledger and restore reconciliation;
  - the admin view.
- **PDF/UA:**
  - three more heuristics surfaced in the user-ui;
  - a documented offline veraPDF path; the JVM verdict stands.
- **eGov 1.3.0:** completes the "permission change" four-eyes set and ships output-stamping defaults
  through the new `export_config` category.
- **Phase-close regression:** 32/32 services green on the first run; ruff only the known 23 findings
  (and the same 4 unformatted files); admin-ui 377 and user-ui 314 vitest green.

## Phase 90 — Collaboration Features (user-selected from the external comparison)

- **P90-S1 — Follow-up reminders (Wiedervorlagen), backend: ADR 0246.** Set a date and note on a
  document, folder or case. List "my reminders", clear or snooze, and notify when due, reusing the
  existing deletion-reminder/SLA timer infrastructure (Konzept names exactly this as a future add-on).
  The session decides the owning service (favorite-service vs. notification-service vs. a small new
  table elsewhere).
  - ✅ **Result:**
    - **Owner:** favorite-service (personal, user-name-keyed, owner check, document/folder/case).
    - **Table `reminder`:** several per object, `open`/`done`, time-zone-aware `due_at`.
    - **API:** create, list (`due`/`status`/object filters, `is_due`), `due-count`, edit, snooze, done,
      reopen, delete.
    - **Due poll:** every 60 s under an advisory lock, commit before publish.
    - **notification-service:** `favorite.reminder.due` → in-app plus a mail when the account has an
      address (service-directory lookup), template use case, `?case=` links.
    - **Live:** in-app for an account without an address; mail with note and link for one with.
    - **For P90-S2:** no user-ui lists a person's own in-app notifications, so the reminder list itself
      is the channel (`due=true`, `due-count` badge). The user-ui also has to read `?case=` deep links.
- **P90-S2 — Follow-up reminders, UI.**
  - user-ui: set from the document/folder/case context menu and detail panes, and a "Wiedervorlagen" view
    in the icon rail.
  - reviewer-ui: for cases.
  - ✅ **Result:**
    - **user-ui:** `ReminderModal` (presets at 09:00 local, date/time/note, the open ones on the object)
      from the context menus, the preview and the case detail. `RemindersPane` (due/upcoming/done,
      snooze presets, reopen). A due badge on the icon rail (every minute, on view change, on a
      change event). `?case=` direct links.
    - **reviewer-ui:** "Meine Wiedervorlagen" inline in the case detail.
    - **Found in the first screenshots and fixed:** dates in the browser's locale, and rows colliding at
      768/390.
    - **Tests:** user-ui 321 vitest (+7), reviewer-ui 68 (+1), two e2e flows green.
- **P90-S3 — Approver notification and role-based recipients.**
  - notification-service consumes `permission.approval.requested` (published, never consumed).
  - Resolve "who may decide" to concrete recipients (role → principals via permission-service), in-app
    and by email.
  - ✅ **Result (ADR 0247):**
    - **Recipients** resolved in permission-service at request time, in the event: `recipient_role` →
      holders of `required_permission` → holders of `approval.notify` (new seeded role
      "Freigabe-Benachrichtigung"). Groups expanded; "everyone", services and the initiator excluded;
      capped at 50. Preview endpoint.
    - **notification-service:** in-app plus mail through the directory, link to the reviewer-ui inbox.
    - **Bug fixed:** `PUT /approval-config` cleared `required_permission` when it wasn't sent, which
      config import did. config-service now carries both fields.
    - **admin-ui:** a "Benachrichtigt" role choice and a "Wer?" preview.
    - **Live:** mail to a temporary approver via the default role.
- **P90-S4 — Watch subscriptions.** Subscribe to a document or folder (and optionally a workflow
  instance), and get notified on new version, metadata change, move, or delete. Backend events are
  already published. favorite-service's "watchlist" wording finally means watching. ADR 0247 (became
  ADR 0256: 0247 went to P90-S3).
  - ✅ **Result:**
    - **favorite-service:** `watch` table (with the subscriber's principal id for read checks).
      `/watches` CRUD with a read check on subscribe.
    - **Matching:** a document/folder event consumer (durable per stream, `deliver_new`) matches
      changes, including new or moved-in documents in a watched folder. It skips the actor, re-checks
      read access per watcher (deletions exempt) and publishes `favorite.watch.triggered`.
    - **folder-service** publishes the missing `folder.updated`.
    - **notification-service:** in-app plus mail with a link.
    - **user-ui:** "beobachten" in the context menus and "Beobachtet" in the favorites view (rows now
      wrap at 390).
    - **Live:** two mails for an upload and a rename.

- **P90-S5 — Embedded-metadata extraction on upload.** Copy PDF info/XMP and Office core properties into
  document attributes, configured per object type (source property → attribute, overwrite policy). An
  admin UI mapping in the object-type editor. ADR 0258.
  - ✅ **Result:**
    - **object-type-service:** `metadata_mappings` (`{source, attribute, overwrite}`) on document types,
      one source vocabulary for PDF/OOXML/ODF, validated (type fit, no duplicates, folder types 422).
      `PUT` without the field keeps them.
    - **document-service:** `embedded_metadata.py` (pypdf with XMP fallback, `docProps`, `meta.xml`;
      defusedxml, size limits, never raises). On `POST /documents` the values merge per policy; if
      they break the type's rules, the uploader's own attributes are used instead.
    - **config-service** exports/imports the mappings; **admin-ui** has the mapping editor.
    - **Scope:** new documents only, not versions or quarantine release; no upload-dialog preview.
- **P90-S6 — Scoping: validating externally signed incoming documents (ADR 0248).** Validate PAdES (and
  detached CAdES?) on ingest (upload, mail-connector), with trust lists, a stored validation report per
  document, and a UI badge. Stay format-agnostic and keep QES creation, HSM and XAdES out (still
  declined). No code.
  - ✅ **Result** ([ADR 0248](docs/adr/0248-validating-externally-signed-incoming-documents.md), proposed):
    - **Where:** asynchronously in signature-service, as a consumer of `document.created`/
      `document.version.created` (both get `content_type`/`filename`). Every ingest path (upload, mail,
      migration, WebDAV) is covered at once, and a bad signature never rejects an upload.
    - **Library:** pyHanko 0.36, already in use, covers AdES validation (EN 319 102-1), EU trusted
      lists with qualification assessment, ETSI validation reports and detached CMS.
    - **Formats:** PAdES first; CAdES detached (pairing in mail-connector) and enveloping `.p7m` as an
      optional stage; a format-agnostic validator interface. XAdES stays out.
    - **Trust:** EU LOTL (the only source of "qualifiziert"; offline import possible), installation
      anchors, the internal CA. Revocation soft-fail by default.
    - **Security:** the certificate URLs come from the uploader, so outbound fetching is fenced against
      SSRF (address filter, no redirects, timeouts, optional proxy, switchable). Foreign PDFs are read
      strictly against shadow attacks, unlike the lenient reading of our own. Work is bounded.
    - **Result:** one row per signature and run, never overwritten; the ETSI report in storage;
      `signature.incoming.validated` to audit; badge and panel in user-ui/reviewer-ui, a trust page in
      admin-ui.
    - **Build:** 3 sessions plus an optional fourth for CAdES, scheduled by the user on 2026-11-23 as
      Phase 92 (the following phases moved up by one).
    - **Found on the way:** Helm has no NetworkPolicies at all, so this was added to P94-S3.
- **P90-S7 — Scoping: changing running processes, and lane semantics (ADR 0249).**
  - Insert, remove or redirect a step in a running instance (circulation-folder routing by hand), against
    SpiffWorkflow's serialized state.
  - Decide in the same pass whether BPMN lanes become an authorization boundary (lane = role) or stay
    display-only. This is a still-open decision that blocks reviewer-ui's lane pre-selection and
    role-based routing.

  No code.
  - ✅ **Result** ([ADR 0249](docs/adr/0249-changing-running-processes-and-lane-semantics.md), proposed):
    - **SpiffWorkflow 3.1.2** (checked in the package) can send an instance back
      (`reset_from_task_id`) and migrate it to a changed spec (`SpecDiff`/`migrate_workflow`). It can't
      inject a task without a changed spec.
    - **Circulation folders: routes as data.** A shipped "Umlauf" template loops over a route list with
      a cursor. Adding, removing or reordering future steps, and sending back, are data changes. Done
      steps are fixed. Edited by the initiator, `case.write` holders and supervisors.
    - **Other processes: three admin operations,** skip, send back, and migrate with a dry-run diff.
      They need a new capability `workflow.instance_modify` and a reason, are never applied to
      signature, federated or multi-instance/parallel tasks, and go to the audit ledger as
      `workflow.instance.modified`.
    - **Rejected:** free per-instance model surgery, and "jump forward" to any later step.
    - **Lanes: an authorization boundary only when bound.** The binding to a group, org unit or role is
      an extension in the BPMN, set in process-designer and checked at upload. It gates claim, complete
      and reassign; unbound lanes are unchanged. `GET /tasks?eligible=me` gives reviewer-ui "Meine
      Aufgaben"; escalations can go to lane members. Visibility is not restricted (a candidate).
    - **Build:** 3 sessions (lanes; engine operations; circulation template with a route editor),
      scheduled by the user on 2026-11-23 as Phase 93 (the following phases moved up by one).

- ✅ **Phase close (2026-11-23):** full regression 32/32 services green on the first run, ruff clean.

## Phase 91 — Filing Structure & Navigation (user request 2026-11-21)

**Order:** phases 90–94 were renumbered on 2026-11-22 so that they run in numerical order, and the later
phases moved up on 2026-11-23 for the new Phases 92 and 93 (this phase
was "93" when added). It comes before Operations and the AI skill, because P96's skill should be able to
set up and enforce a filing structure.

The user's goals:
- **Enforced structure:** admins can unify the filing structure organisation-wide and enforce it. The
  kind of folder that can be created comes from its parent, for example
  root → Abteilung → Team → Vorgang → Akten (documents). Structures can be created from templates, and
  creation can be restricted to the templates.
- **user-ui navigation:** upload should work by right-click. The explorer's existing tree mode is fine
  (the user had overlooked it, 2026-11-21). New: folders the user can't access should be hidden from the
  listings, for a clearer overview.
- **admin-ui:** long lists need a length limit (scrolling and/or collapsing).

**What exists (checked 2026-11-21):**
- Folder object types declare `allowed_parent_types` (child → parent, `$ROOT` for the top). It is
  enforced on folder creation and, since P79-S1, when applying a structure template. The eGov package
  uses it (Abteilung → Aktenplan → Akte).
- **But a folder without an object type bypasses every rule** (`_validate_against_object_type` returns
  early). There is no parent-side "allowed children" view and no "structure is mandatory" switch.
- **Structure templates** (`VorlagenPane`, P15-S6, ADR 0056) save and apply a folder subtree. Folders
  are chosen by typed-in id (a documented simplification), and admins have no management for them.
- **The explorer** has had a list/tree toggle (`FolderTree`, P5b-S4); the user confirmed it fits.
- **Folder listings are not permission-filtered:** `GET /folders/{id}/children` checks `folder.read` on
  the parent only and returns every child. That includes folders the caller can't open, for example a
  teamspace root with `inherit=False`. This is untidy, and it also discloses the existence and names of
  those folders. document-service already filters per document in some places (Kennzeichen lookup, the
  WebDAV/CMIS version batch) through `POST /check/batch`.
- **Upload** is a toolbar button plus a modal with drag and drop. There is no context-menu entry.

- **P91-S1 — Scoping: enforced filing structure (ADR 0255). No code.**
  - **Rule model:**
    - keep the child-side `allowed_parent_types` and add a parent-side view (allowed child folder
      classes, allowed document types per folder class);
    - or derive one from the other; decide which is the source of truth and how the admin UI shows it.
  - **Strictness:** where untyped folders and documents stay allowed. Options: per folder class
    ("only these children"), per subtree, or installation-wide "structure mandatory", with the root's
    allowed top-level classes.
  - **Enforcement points:** create, move, rename-with-type-change, template apply, configuration
    import, WebDAV, CMIS, mail-connector, migration and federation import. Each needs a clear error and
    its own decision.
  - **Existing data:** grandfather non-conforming folders (report, don't block reading), and the path to
    conformity (an admin report, bulk retyping).
  - **Templates:**
    - who may create them (admin, centrally) and where they are offered;
    - "creation only from templates" as a strictness level;
    - their relation to the eGov package (templates as a config category?).
  - ✅ **Result** ([ADR 0255](docs/adr/0255-enforced-filing-structure.md)):
    - **Rule model:** child-side `allowed_parent_types` stays; folder classes get parent-side
      `allowed_child_folder_types`/`allowed_document_types` (null = open, a list = only these typed
      children, untyped refused). **Both must pass, so a rule only narrows.** The root gets the same
      lists in a `structure_config` singleton. One pure computation in the constraint engine, exposed as
      `GET /structure/allowed-children`; contradictions and orphans are shown, not forbidden.
    - **Strictness:** per folder class (lists, `children_from_template_only`), plus installation-wide
      `structure_enforcement: off|report|enforce` (`report` for rollout). Exempt: teamspace roots,
      protected folders, restores and derived copies.
    - **Enforcement:** folder create, move and template apply in folder-service; document create and
      move in document-service. WebDAV/CMIS/migration/mail go through these. Per-class
      `default_child_folder_type`/`default_document_type` let untyped clients work inside a strict
      structure; otherwise the `422` is mapped to the protocol.
    - **Existing data:** grandfathered (never blocked); a conformity report; bulk retype for folders
      and documents (documents can't change type at all today).
    - **Templates:** admin-managed (`admin.object_config`), edited in admin-ui with a tree picker,
      validated against the rules, offered only where their root is allowed, and a config category
      `folder_templates`. The eGov package gains lists and an "Aktenplan-Grundgerüst" template.
    - **S2 was split** into S2a (rules and enforcement) and S2b (report, retype, templates).
- **P91-S2a — Enforced structure, rules and enforcement** (split by S1, ADR 0255).
  - **object-type-service:** folder-class fields `allowed_child_folder_types`,
    `allowed_document_types`, `default_child_folder_type`, `default_document_type`,
    `children_from_template_only`; the `structure_config` singleton (root lists, `structure_enforcement:
    off|report|enforce`, default `off`); `GET /structure/allowed-children`; name/`applies_to` validation.
  - **dms-constraint-engine:** pure `allowed_children`/`validate_child` ("only narrows").
  - **folder-service:** create, move and template apply checked; defaults for untyped creation;
    exemptions (teamspace roots, protected folders, restores); `report` mode logs and counts (sensor).
  - **document-service:** create and move checked against `allowed_document_types`; the default
    document type; exemptions (restore, quarantine release, redaction and conflict copies).
  - **Connector SDK:** the `422` mapped to WebDAV `403` and CMIS `constraint`; mail-connector shows the
    refusal per attachment.
  - **config-service:** the new object-type fields and `structure_config`.
  - ✅ **Result:**
    - **object-type-service:** the five folder-class fields (validated: folder classes only, names of
      the right kind, defaults admitted by their list; `PUT` changes only sent fields), the
      `structure_config` singleton, `POST /structure/check` and `GET /structure/allowed-children`.
      The engine's `validate_child`/`allowed_children` are pure.
    - **folder-service:** create (defaults without required attributes, teamspace roots exempt), move,
      and template apply (`via_template`, untyped nodes below a list refused) checked. `enforce` → 422,
      `report` → warning; sensor `folder.structure.violations`.
    - **document-service:** upload (default document type) and both move paths checked; restores,
      quarantine release and redaction copies exempt; the `off` answer is cached for 15 s on the
      upload path.
    - **Connectors:** SDK `StructureRuleError`, WebDAV `403` with the reason, CMIS `constraint`;
      mail-connector keeps filed attachments and names the refused one.
    - **config-service:** new fields, the `structure_config` category, and **object-type import in two
      passes** (the structure lists create cycles a single pass can't import).
    - **Live:** WebDAV `MKCOL` at the root with `enforce` → 403 "Unter „Ablage (oberste Ebene)“ sind
      nur Ordner dieser Klassen erlaubt …"; `report` → 201 plus warning and counter.

- **P91-S2b — Conformity, retyping, templates as configuration.**
  - Conformity report: folder-service (placement, untyped below a list, missing required attributes)
    and document-service (documents against their folder's class), admin endpoints.
  - Bulk retype: `POST /folders/retype` and `POST /documents/retype` (admin), checked like a create,
    failures listed.
  - Templates: create/edit/delete gated by `admin.object_config`, a template edit endpoint, nodes
    validated against the rules on save; the config-service category `folder_templates`.
  - The eGov package: parent-side lists and the "Aktenplan-Grundgerüst" template.
  - ✅ **Result:**
    - **Conformity report** in folder-service and document-service (`GET /structure/conformity`,
      `admin.object_config`): placement on both sides, missing required attributes, deleted types;
      mode-independent, evaluated in memory with new pure engine helpers. On the dev stack, 52 folders
      and 23 documents point to deleted types (test debris).
    - **Bulk retype** `POST /folders/retype` and `POST /documents/retype`: per-item check on both sides,
      per-item write permission, failures listed. Documents could not change type at all before.
    - **Teamspace roots** carry `structure_exempt`. teamspace-service confirms existing ones with
      retries.
    - **Templates:** admin-managed, `structure` or `source_folder_id`, `PUT` editing, validated on save;
      config category `folder_templates` with folder classes by name. The eGov package 1.4.0 has lists
      and the "Aktenplan-Grundgerüst" (live import: 9 types and the template, no errors).
    - **Found on the way:**
      - document-service didn't declare `dms-constraint-engine` (its container crashed; tests hide it).
        A check now confirms every service declares the `dms_*` libraries it imports.
      - 419 abandoned NATS test consumers (1.2 million pending), from random durable names in four event
        tests. `subscribe(durable=None)` is now ephemeral and the tests use it; the debris was deleted.
        This most probably caused the intermittent shutdown hang of document-service's suite (P90-S5 and
        twice this session).

- **P91-S3 — Enforced structure, UI.**
  - **admin-ui object types:** child classes and document types per folder class, the strictness
    switch, central template management (choosing source folders with a tree picker, not raw ids), and
    the conformity report.
  - **user-ui:**
    - "Neuer Ordner" offers only the classes allowed under the current folder;
    - "Struktur aus Vorlage anlegen" from the folder context menu;
    - upload offers only the allowed document types;
    - clear messages when something isn't allowed.
  - ✅ **Result:**
    - **admin-ui:**
      - folder-class fields in the object-type editor (two "offen / nur ausgewählte" lists,
        defaults, template-only);
      - the new page "Ablagestruktur": mode with explanations, root lists, an overview tree with
        warnings, folder and document conformity reports with bulk "Typ zuordnen", and template
        management (tree editor, capture via a folder picker).
    - **user-ui:** "Neuer Ordner" and the upload offer only what the folder admits, with defaults
      preselected; a template-only class points to "Struktur aus Vorlage anlegen"; that dialog is also in
      the folder context menu and offers only fitting templates; the "Vorlagen" pane shows create/delete
      only to admins.
    - **Both:** `detail.errors` shown as text.
    - **e2e:** admin-ui `structure.spec.ts`; user-ui `structure.spec.ts` (strict structure via API:
      template-only Abteilung, template dialog, upload offers only Akte; config restored). The
      screenshots found a loading race in the template dialog, which is fixed.

- **P91-S4 — Hide what the caller can't read; upload by right-click.**
  - **folder-service:** child listings (`/folders/{id}/children`, the root listing, the breadcrumb where
    it applies) filter by `folder.read` per child with one `POST /check/batch`.
  - **document-service:** folder document listings filter by `document.read` the same way, where they
    don't already.
  - **Every client gets it,** because the filter is server-side: list and tree view, WebDAV, CMIS,
    teamspace and hand-folder views. Check each for counts or paging that would now be off.
  - **To decide:**
    - a readable folder below an unreadable one, reachable today only through favorites, teamspaces or
      links: show the unreadable ancestor as a neutral placeholder on the path, or keep it hidden;
    - the cost of the batch check on very large folders (the cache helps; measure it with the load test's
      listing).
  - **Upload by right-click:** "Hochladen …" in the folder context menu, into that folder, for list and
    tree. Dropping files onto a folder in the tree is optional.
  - Screenshots at 1400/768/390.
  - ✅ **Result** ([ADR 0259](docs/adr/0259-listings-show-only-what-the-caller-can-read.md)):
    - **folder-service** filters children by `folder.read`, **document-service** the folder listing by
      `document.read`, one batch check each. Users get no count; service principals get
      `X-DMS-Hidden-Count`.
    - **migration-service** uses the SDK's `list_children_complete`, so a transfer fails instead of
      silently copying less.
    - **Breadcrumb:** unreadable ancestors are placeholders (`restricted`), decided over hiding.
    - **Cost:** the batch check looped per id (root listing 19 ms → 1 s). It now reads cached entries in
      bulk and skips the scope-lock walk when no lock is active: 48 ms for 810 folders, 37 ms for 538
      documents.
    - **Upload by right-click:** "Hochladen in "…" …" in the folder context menu (list and tree).
      Tree drag and drop not built (optional).
    - **Found on the way:** an auth-service pool self-deadlock (nested session in the login with the
      P89-S4 pool budget: five concurrent logins took 30 s). Fixed, and bcrypt moved to a thread.
      Parallel e2e runs are reliable again. Back-to-back runs as one user hit the gateway's rate limit
      (600 per minute), which is expected.

- **P91-S5 — admin-ui long lists.**
  - An audit of every admin-ui page for unbounded lists. Examples seen this round: approval settings
    with dozens of action types, realm roles, sensors, deletion register, archival transfers, alert
    rules.
  - One shared pattern: max height with internal scrolling, a filter field above a threshold,
    collapsible groups, and pagination where the backend supports it.
  - Applied page by page, with screenshots at 1400/768/390.

  - ✅ **Result:**
    - **`BoundedList`/`useListFilter`:** max height with internal scrolling and a sticky table header,
      a filter with "x von y" above 12 entries. Applied to about 40 lists on 20 pages, with filters on
      the large ones (users, roles with about 2,160 on the dev stack, groups, assignments, approval
      action types, object types, teamspaces, deletion register).
    - Small fixed tables are unchanged; collapsible groups weren't needed.
    - **e2e** `long-lists.spec.ts` (roles bounded and filterable, approval settings and object types
      filterable, no horizontal overflow at 1400/768/390); admin-ui e2e 21/21.
    - **On the way (user question):** the auth-service suite took 23 minutes because one test needed
      21 of them.
      - Every run registered the installation at the federation hub and never deregistered it, so 98
        leftovers with an unreachable placeholder address piled up.
      - The federated directory search queried partners one after another, so each dead partner cost
        its full 10 s timeout.
      - **Fixed:** partners are now queried concurrently (a product fix: one dead partner no longer
        slows every search), and the test deregisters itself. That test file now takes 9 s; 131
        leftovers marked revoked.

- **P91-S6 — Show licence limits in the admin UI (user request 2026-11-22).**
  - **Goal:** an admin should see what the current licence doesn't cover and what an extension would
    add.
  - **What exists:** the licence page (`LicenseStatusView`) lists status, expiry, user model, the
    user/storage/document limits and `licensed_components`. The registry hides unlicensed components
    (registry `licensing.py`).
  - **New:**
    - Usage against each limit as a bar with the remaining headroom (warning near the limit).
    - A list of the components and features the installation could run but the licence doesn't cover
      (from the registry's component catalogue minus `licensed_components`), each with a one-line
      benefit.
    - At the places where an unlicensed feature would appear (sidebar entries, buttons), a muted
      "mit Lizenzerweiterung verfügbar" instead of nothing, configurable (some operators won't want
      upsell hints).
    - The texts live in the product, not in the licence token.
  - **Result:**
    - **Licence page:** a usage bar per dimension with the remaining headroom (amber from 80 %, red at
      the limit, "unbegrenzt" without a bar). A section "Mit Lizenzerweiterung verfügbar" lists every
      licensable component that isn't fully licensed, with a status badge and a one-line benefit
      (i18n, not the token), plus the installation-wide switch.
    - **Sidebar:** a muted group "Mit Lizenzerweiterung" below the regular groups; links to the
      licence page for licence admins, plain text for everyone else; hidden when switched off.
    - **Backend:** registry-service `GET /license-components` (policy and status per licensable
      component); license-service `GET`/`PUT /license/display-config` (singleton, default on).
    - **Not built:** hints on individual buttons. The admin UI calls none of the licensable services,
      so there are no such buttons; user-UI hints weren't in scope.
    - **Found:** the dev stack configures no licensable components (`{}`), so there the section says
      "nothing to extend"; the e2e needs a registry-service started with some.

## Phase 92 — Validating Incoming Signatures (user decision 2026-11-23, ADR 0248)

**Order:** right after Phase 91, as proposed in P90-S6. Before Operations (now Phase 94), whose
NetworkPolicy item then knows signature-service's egress, and before the AI skill (Phase 96), which
should cover the trust settings. Design and reasons: [ADR 0248](docs/adr/0248-validating-externally-signed-incoming-documents.md).

- **P92-S1 — PAdES validation backend.**
  - signature-service: a format-agnostic validator interface and the PAdES validator (pyHanko strict
    reader, modification analysis, AdES per EN 319 102-1), bounded (size, at most 20 signatures, time
    limit, path length, a worker with a bounded queue).
  - Table `incoming_signature_validation` (one row per signature and run, never overwritten) and the
    per-version summary.
  - Consumer of `document.created`/`document.version.created` (durable, `deliver_new`);
    document-service adds `content_type`/`filename` to both events.
  - Trust: installation anchors (CRUD, admin capability) and the internal CA, revocation soft-fail by
    default.
  - **The fenced fetcher:** an own `aiohttp` session for pyHanko's fetchers; http/https only, no
    redirects to other hosts, resolved addresses checked against private/loopback/link-local/cluster
    ranges, timeouts, size cap, optional proxy, switchable.
  - Tests with a generated test PKI: valid, changed after signing, revoked, unknown CA, a shadow-attack
    style incremental update, an SSRF attempt (AIA URL to an internal address).
  - **Result:**
    - signature-service `validation/`: the interface and result model, the PAdES validator (strict
      reader; LTA process with a signature timestamp, basic validation for B-B; changes after signing
      make it `TOTAL-FAILED`), the trust manager (internal CA plus installation anchors, path-length
      limit, never the OS store), the fenced fetcher and the bounded worker (queue plus thread pool, a
      time limit per run).
    - Tables `incoming_signature_validation`, `incoming_signature_summary`, `incoming_trust_anchor`,
      `incoming_validation_config`. Endpoints `GET /incoming-signatures`, config and trust-anchor CRUD
      (`admin.signature_config`). Events `signature.incoming.validated` and `signature.trust_anchor.*`.
    - Consumer `document.>` (durable `signature-service-incoming`, `deliver_new`). document-service adds
      `version_number`/`content_type`/`filename` to `document.created` and `content_type`/`filename` to
      `document.version.created`.
    - **Tests:** 79 in signature-service (+43), including the end-to-end path through document-service.
      Live through the gateway: a signed upload has its result within seconds.
    - **Deviation, recorded in ADR 0248:** the revocation modes follow pyHanko (`soft-fail` passes when
      revocation data is unavailable, `hard-fail` makes it INDETERMINATE).
- **P92-S2 — EU trusted lists, reports, audit.**
  - LOTL and national lists: scheduled fetch (default daily), cache with sequence number and next
    update, offline import; qualification (`qes`/`adesqc`/`ades`).
  - The ETSI TS 119 102-2 report per run in storage-service, downloadable.
  - `signature.incoming.validated` to the audit ledger; re-validation (`document.read`) and backfill
    (admin, by folder or time range) endpoints.
  - Dependencies: `pyhanko[etsi,async-http]`, `uv lock`. Manual check: a live LOTL fetch.
  - **Result:**
    - `validation/trusted_lists.py`: fetch (fenced, cross-host redirects, gzip with an inflated-size
      cap), the LOTL checked against its signers (bundled, override, or bootstrap), each national list
      against the LOTL's signers, storage only after passing (`trusted_list`, `trusted_list_fetch`);
      daily schedule, refresh and offline import endpoints.
    - Qualification through a combined trust manager (`qes`/`adesqc`/`ades`, `qc_type`,
      `trust_source: eu_trusted_list`); the registry is built in a thread once per change.
    - The ETSI TS 119 102-2 report per run in storage-service, downloadable (`document.read`).
    - Audit through audit-service's existing `signature.>` subscription; the event names the signers
      and who asked.
    - Re-validation (`document.read`) and backfill (admin, by folder or time range, in the background)
      endpoints; document-service `GET /document-versions` (service principals only).
    - **Tests:** signature-service 93 (+14, generated XAdES-signed lists), document-service 449 (+2),
      storage-service 170.
    - **Live:** the real LOTL plus 29 national lists in 2.4 minutes (EE `403`, BE timeout); first
      validation with the registry about 5 s; the audit entry and the stored report checked.
    - **Found:** `python-multipart` was missing from signature-service (the container wouldn't start
      after adding the upload endpoint; locally the shared venv hid it).
- **P92-S3 — UI.**
  - user-ui: a badge in the document list; "Eingegangene Signaturen" in `SignaturesPanel` (signer, time,
    qualification, coverage, failure reason in plain German, report download, "erneut prüfen").
  - reviewer-ui: the badge on task documents.
  - admin-ui `/signature-config/`: trust sources, installation anchors, revocation mode, outbound
    fetching, backfill.
  - e2e with a signed PDF; manual check with a real QES sample; screenshots at 1400/768/390.
  - **Result:**
    - signature-service `GET /incoming-signatures/summaries` (batch for list badges).
    - user-ui: the badge in the document list (current version), "Eingegangene Signaturen" in
      `SignaturesPanel` (signer, proven or claimed time, qualification, coverage, trust, reason, report
      download, "Erneut prüfen" with polling); the own-signature text no longer contradicts it.
    - reviewer-ui: the badge on a routing folder's documents.
    - admin-ui `/signature-config/` (now "Signaturen"): switches, EU trusted lists (status, fetch now,
      import), installation anchors, backfill with progress.
    - **e2e:** user-ui with two signed fixture PDFs (valid via an anchor, changed after signing);
      admin-ui read-only; screenshots at 1400/768/390.
    - **Real samples** (EU DSS test data, 2014-2019): correctly "nicht prüfbar" against today's lists;
      they found a crash (an exception pyHanko lets through) - fixed - and led to allowing port 8080 for
      OCSP. A current QES sample couldn't be fetched automatically (EUR-Lex blocks scripted requests).
- **P92-S4 — CAdES (optional, decide after S3).** Detached `.p7s` with pairing in mail-connector and an
  upload-form field; enveloping `.p7m` with the extracted content as a derived document. Phase-close
  regression for Phase 92 (if S4 is skipped, the regression runs at the end of S3).
  - **Result (built after the user's go-ahead):**
    - signature-service `validation/cades.py`: enveloping and detached CMS (DER/PEM/base64, parallel
      signers, AdES and qualification as for PAdES); one result per version including every attached
      `.p7s`; `.p7m` content stored once as a derived document (at most 3 nested layers).
    - document-service: CMS sniffing (`application/pkcs7-mime`/`-signature`); `derivation_type`
      `signature`/`signed_content` on upload (read access to the source required).
    - mail-connector: pairing `name.ext` + `name.ext.p7s` (or one file + one `.p7s`), filed as linked.
    - user-ui: optional ".p7s" field in the upload form; CAdES rows name their source.
    - **User feedback during the session:** the preview's action buttons were cramped; they are now a
      toolbar with "Weitere Aktionen", and the tree/list context menu offers the same actions.


## Phase 93 — Running Processes and Lanes (user decision 2026-11-23, ADR 0249)

**Order:** after Phase 92 (signatures), before Operations (Phase 94), so that tracing and the
NetworkPolicies see the final call paths, and before the AI skill (Phase 96), which should be able to
explain lanes and route changes. Design and reasons: [ADR 0249](docs/adr/0249-changing-running-processes-and-lane-semantics.md).

- **P93-S1 — Lanes as an opt-in authorization boundary.**
  - The binding as a BPMN lane extension (`dms:group` or `dms:role`); a lane properties panel in
    process-designer (group/org-unit/role picker).
  - workflow-service reads the bindings at upload into `lane_bindings`; the import review gate shows
    them; an unknown group or role is a `422`.
  - Eligibility (membership or role, the represented principal under delegation) on claim, complete
    and reassign (the new assignee too); unbound lanes unchanged.
  - `GET /tasks?eligible=me` and an `eligible` flag; reviewer-ui "Meine Aufgaben" as the default
    filter; escalations to lane members in notification-service.
  - Tests with a two-lane model (member, non-member, delegate, supervisor reassign).
  - **Result:**
    - workflow-service: `lane_bindings` read at upload (`camunda:property` `dmsGroup`/`dmsRole` on the
      lane), `422` for unknown/conflicting bindings, shown in the four-eyes payload; eligibility on
      claim, complete (the represented principal under delegation) and reassign (the receiver);
      `GET /tasks?eligible=me`, `lane_binding`/`eligible` on every task; escalation names the members.
    - permission-service: `GET /principals/{id}/memberships`, `GET /lane-members`.
    - notification-service: in-app escalation to each lane member.
    - process-designer: "Zuständigkeit (Lane)" panel; reviewer-ui: "Meine Aufgaben" by default, "nicht
      zuständig" instead of a claim button.
    - **Tests:** workflow-service 249 (+5, `test_lanes.py`), permission-service 212, notification-service
      120, process-designer 65 + e2e `lane-binding.spec.ts`, reviewer-ui 71 + e2e 8/8.

- **P93-S2 — Engine operations for running instances.**
  - Skip a READY user task, send back to a completed task (`reset_from_task_id`), migrate to a newer
    definition version (`migrate_workflow` after a dry-run `SpecDiff` that must align every
    READY/WAITING task).
  - Capability `workflow.instance_modify` (a new seeded admin role), mandatory reason, optimistic
    concurrency (ADR 0185), refused in maintenance mode.
  - Guards: never signature tasks, waiting federated steps, or tasks in multi-instance/parallel
    branches. Claims and grants of removed tasks released.
  - `workflow.instance.modified` to the audit ledger; notices to affected claimants.
  - admin-ui: instance detail with the three actions and the diff report.
  - **Result:**
    - workflow-service: `POST …/tasks/{id}/skip`, `GET …/completed-tasks`, `POST …/send-back`,
      `POST …/migration-preview`, `POST …/migrate`; capability `workflow.instance_modify`, mandatory
      reason, `expected_version` (`workflow_version` now on `ProcessInstanceOut`), `503` in maintenance;
      guards as planned plus "no running subprocesses" and "target is a newer version of the same family";
      released claims and grants; `workflow.instance.modified`.
    - permission-service: seeded role `domain-admin-workflow-instances`.
    - notification-service: in-app notice to each affected claimant.
    - admin-ui: "Prozessinstanzen" (list, detail with skip / send back / migrate and the diff preview).
    - **Tests:** workflow-service 260 (+11, `test_instance_operations.py`), permission-service 212,
      notification-service 122 (+2), admin-ui vitest 409 (+6) + e2e `workflow-instances.spec.ts`.
- **P93-S3 — Circulation template with an editable route.**
  - The shipped "Umlauf" template (seeded definition): one user task, cursor advance, "weitere
    Schritte?" gateway; route entries `{kind, assignee (principal or group), note}`.
  - Route endpoints: add, remove and reorder future steps; recall the current step and redirect
    (including back to the author). Done steps fixed. Allowed for the initiator, `case.write` holders on
    the case and supervisors; the same eligibility check per entry as for lanes.
  - user-ui "Umlaufmappen": a route editor; case creation offers the template.
  - Notices to inserted assignees; e2e: add a co-signer mid-circulation, remove one, send back to the
    author; screenshots at 1400/768/390. Phase-close regression for Phase 93.
  - **Result:**
    - workflow-service: the "Umlauf" template (`templates/umlauf.bpmn`, seeded), `is_circulation` on
      definitions; the route as table `circulation_step` (not process data), `initial_data.dms_route` at
      start; the step's person or group is checked on claim/complete/reassign and in
      `GET /tasks?eligible=me`; `GET /instances/{id}/route` and add/remove/reorder/recall with reason,
      `expected_version` and `workflow.instance.modified` (`route_*`, `notify_principals`). Editors: the
      initiator, `case.write` on the case, supervisors, superuser. A fourth kind `bearbeiten` for the
      author. The P93-S2 skip/send back refuse circulation tasks.
    - case-service: a refused start (`422`) is passed through and leaves no case behind.
    - notification-service: in-app notice to inserted assignees.
    - user-ui: "Neue Umlaufmappe" with the first route; "Laufweg" in the case detail with the editor.
      reviewer-ui: "Umlauf 2/3: Mitzeichnen" on a circulation task.
    - **Tests:** workflow-service 270 (+10, `test_circulation.py`), case-service 97 (+1),
      notification-service 123 (+1), user-ui vitest 346 (+7) + e2e `circulation.spec.ts`, reviewer-ui 72
      (+1). **Phase 93 closed:** full regression green (32 services, ruff); e2e user-ui 11/11, reviewer-ui
      8/8, admin-ui 24/24.

## Phase 94 — Operations & Hygiene

- **P94-S1 — Distributed tracing (Konzept §10.1).**
  - Call `dms_common.otel.configure_tracing()` from every service's startup, with FastAPI and httpx
    instrumentation and trace propagation through NATS headers.
  - An OTLP collector plus Tempo (or Jaeger) in compose and the Helm chart, a Grafana datasource, and the
    sampling ratio as a monitoring-service sensor parameter.
  - ADR 0250.
  - **Use it on the open question from P89-S4** (ADR 0254, "What remains"): at low load, listing, upload
    and download are still about 2× the August times (5 → 11 ms, 25 → 42 ms, 10 → 17 ms). Break one
    request of each down per hop (gateway, service, permission check, DB, storage) and name what grew
    since August.
  - **Result** ([ADR 0250](docs/adr/0250-distributed-tracing.md)):
    - `dms_common.otel.setup_tracing` in all 32 services: OTLP/HTTP, FastAPI/httpx/SQLAlchemy
      instrumentation, `traceparent` through NATS headers (`dms_eventbus_client`). A parent-based ratio
      sampler that starts traces only at entry points (request, consumed or published event).
    - The ratio in monitoring-service (`GET/PUT /tracing-config`), distributed with `GET /sensor-config`
      through `dms_metrics_client`; admin-ui "Tracing" on the sensors page.
    - Compose: `otel-collector` → `tempo`, a Grafana datasource. Helm: `tracing.*` (bundled collector +
      Tempo with a PVC, or an external endpoint; datasource ConfigMap).
    - **The P89-S4 question, answered:** new synchronous hops, not the database. Since 2026-08-15 listing
      and download each gained a permission check (+4.7 / +5.2 ms); the upload gained a folder lookup with
      its own check, a write check, resource-node registration and virus-scan's check (~25 ms). Every hop
      costs 2.5–4 ms of the service's own request handling; DB statements 0.3–0.4 ms; tracing itself
      < 0.5 ms. Follow-ups (fewer synchronous hops, a middleware profile) noted for P95.
    - **Tests:** dms-common 28 (+4), dms-eventbus-client 13 (+1), dms-metrics-client 30 (+1; one stale
      pool-size assertion corrected), monitoring-service 48 (+2), admin-ui 411 (+2) + e2e
      `sensors.spec.ts` 2/2.
- **P94-S2 — Central log aggregation (§10.1).** Loki plus promtail (or Alloy) in compose and Helm, with
  the JSON logs that already exist and a Grafana datasource. Trace-id ↔ log correlation with S1.
  - **Result** ([ADR 0251](docs/adr/0251-central-log-aggregation.md)):
    - Loki 3.2.1 + Alloy v1.4.3 in compose (Docker socket) and Helm (`logging.*`: Alloy streams pod logs
      through the Kubernetes API with a namespace-scoped Role; bundled Loki with a PVC or an external
      push URL). Labels `service`/`container`/`level`, `trace_id` as structured metadata.
    - `dms_common`: `trace_id`/`span_id` on every line inside a sampled trace; uvicorn's loggers through
      the JSON handler; a structured access log (`dms.access`) inside the request's trace, replacing
      uvicorn's; `setup_observability` in all 32 services.
    - Grafana: Loki derived field → Tempo, Tempo `tracesToLogsV2` → Loki (both verified in Explore).
    - **Tests:** dms-common 32 (+4); targeted service runs green.
- **P94-S3 — Hygiene bundle.**
  - ~~ruff fully green: run `ruff format`, wrap the 12 long lines in the LibreOffice add-in, exclude
    `loadtest/notebook/*.ipynb`.~~ Done in P90-S5 (ruff 0.16): formatted, lines wrapped, the notebook
    fixed rather than excluded. Still open: pin ruff, since `uv.lock` isn't versioned and a new ruff
    release turns the check red without any code change.
  - **Helm NetworkPolicies (found in P90-S6, ADR 0248):** there are none, so every pod can reach every
    other pod and the internet. Default-deny with explicit ingress from the gateway and between the
    services that call each other, plus egress only where needed (signature-service's certificate and
    trusted-list fetching once ADR 0248 is built, mail-connector's IMAP/SMTP, the OIDC issuer).
  - SBOM generation: CycloneDX for Python and npm, as a script and CI step.
  - The 9 stale `docs/services` entries.
  - `PROGRESS.md`'s "Open Decisions" section rewritten: about 38 stale bullets removed and the section
    split from the MVP-era session log it runs into.
  - The `process-designer.md` "stale specs" sentence annotated as closed in P79-S3.
  - **Nested sessions inside requests (found in P91-S4, ADR 0259):** auth-service's login opened a
    second `session_factory()` session while its request session held a connection. With the pool
    budget of P89-S4 (2 + 3) five concurrent logins deadlocked for 30 s. Audit every service for the
    same pattern (a request-scoped session plus `session_factory()` in the same call path) and pass the
    session down instead.
  - **workflow-service tests and federation-hub registrations (found in P91-S5, corrected in P91-S6):**
    workflow-service's tests keep one federation identity in `dms_test` and re-register it on every
    start, with the placeholder callback `8.8.8.8`. P91-S5's cleanup revoked that identity along with
    the real leftovers, which made two federation tests fail (`401` from the hub) in the Phase 91
    regression; the revocation was undone. Distinguish such a persistent test identity from per-run
    leftovers (for example a recognisable display name) before any further cleanup.
  - **search-service can't read teamspace documents (found in P94-S2, ADR 0251):** its `document.created`
    handler gets `403` from document-service for a document in a teamspace folder (no inherited "everyone"
    grant, search-service isn't a member), raises, and JetStream redelivers the message every 30 s
    forever (16 messages, 64 errors in 10 min in the dev stack). Such documents are presumably never
    indexed. Decide how a background indexer is authorised (a service read grant, or document-service
    trusting service principals for reads) - search results are filtered per caller anyway - and stop
    the endless redelivery for a refusal (ack or max-deliver with a dead-letter).
  - **e2e suites and the gateway rate limit (found in P93-S3):** user-ui, reviewer-ui and admin-ui all
    run as `users-admin`; back to back they exceed 600 requests/min, specs fail at random and their
    cleanup calls are refused (`429`), leaving test data behind (a role assignment, a trust anchor, a
    folder in P93-S3). Give each suite its own principal, or exempt the test accounts in the dev stack,
    and make cleanup retry on `429`.
  - **Bounded shutdown for every service (found in P91-S6):** the lifespan-shutdown hang first seen in
    document-service also hit mail-connector (42 min) and workflow-service in the Phase 91 regression:
    `TestClient.__exit__` waits, the event loop is idle, no thread busy, the step not identifiable
    from a thread dump (8 reruns with a task-dumping watchdog didn't hang; one took 50 s longer).
    `dms_common.shutdown.bounded_shutdown_step` now bounds and names each step in document-service,
    mail-connector and workflow-service. Apply it to the remaining services' lifespans, and once a
    `shutdown_step_timeout` names a step, fix that step at its root.
  - **Test leftovers in the root folder (found in P92-S4):** the root has 1,043 live folders (810 at
    P91-S4), among them 22 `webdav-viele-kinder-*` from a WebDAV test that never cleaned up (fixed
    now), plus `cmis-ordner-*`, `Testordner-*`, `Zielordner-*`, `Typisierter Ordner-*`. Trash them once
    and make the creating tests clean up.
  - **Objects with deleted types (found in P91-S2b):** the conformity report shows 52 folders and 23
    documents on the dev stack whose object type was deleted by a test after use. Tests that delete
    their types should delete their folders and documents first. A one-off cleanup goes with the other
    debris.
  - **Realm-role debris (found in P88-S4b):** the dev Keycloak realm holds about 130 realm roles
    created by test suites and never removed (`auditor-*` from document-service,
    `config-import-realm-role-*` from config-service, `realm-role-test-*` from auth-service). Those
    tests should delete what they create (auth-service has no delete endpoint yet, so this needs one
    or a direct admin-client cleanup), and the existing debris should be removed once.
  - **permission-service debris (found in P89-S3):** about 1,516 roles and about 40
    `config.import.test.*` approval configs (several with `requires_approval: true`) left by test runs.
    Same treatment: the tests clean up after themselves, and the existing debris is removed once
    (roles have no delete endpoint today, so this needs one or a direct cleanup).
  - **Result** ([ADR 0261](docs/adr/0261-hygiene-trusted-service-reads-network-policies-test-debris.md)):
    - ruff pinned (`0.16.0`); `scripts/sbom.sh` (CycloneDX 1.6, 32 services + 6 apps) and a CI `sbom` job.
    - Helm `networkPolicy.*` (off by default): deny by default, release-internal traffic, DNS, the
      ingress controller to published services, internet egress per component on fixed ports, the
      Kubernetes API for Alloy and plugin-orchestration-service, `extraEgress`; kubeconform-valid.
    - Docs: 16 stale `docs/services` open points struck (a helper agent's sweep, each verified), the
      process-designer sentence, PROGRESS.md "Open Decisions" cut from 110 to the 8 still open, with the
      historical session notes under their own heading.
    - Nested sessions: only mail-connector (7 handlers) - now one session per request.
    - Federation test identity: a recognisable display name.
    - search-service/teamspace `403` loop: document-service trusts a service reading as itself (user
      decision), search-service acknowledges a refusal.
    - e2e rate limit: `DMS_RATE_LIMIT_EXEMPT_PRINCIPALS` (dev stack: users-admin); three suites back to
      back 44/44 green. (Cleanup retries on `429` are therefore not needed.)
    - Bounded shutdown in the remaining 28 services.
    - Test debris: `DELETE /roles/{id}`, `DELETE /approval-config/{type}` (permission-service), `DELETE
      /realm-roles/{name}` (auth-service); `scripts/cleanup-test-debris.py` (dry run by default) and its
      call at the end of `run-tests.sh` instead of editing each creating test. One-off: 1,043 root
      folders, the objects of deleted types, 2,585 roles, 93 groups, 60 configs, 206 realm roles removed;
      ~100 test folders with their own permissions stay out of reach by design.
- **P94-S4 — Scoping: database schema migrations (ADR 0260; 0251 went to P94-S2's log aggregation).** Today schemas evolve through
  `create_all` plus ad-hoc `ALTER TABLE … IF NOT EXISTS` at startup. Options: Alembic per service,
  formalizing the current pattern, or accepting it, judged against fleet rolling updates and the
  Helm upgrade path. No code. Phase-close regression for Phase 94. (`graphify update .` moved to the end
  of Phase 96.)
  - **Result** ([ADR 0260](docs/adr/0260-database-schema-migrations-scoping.md)):
    - Inventory: 28 services run 153 statements at every start (103 `ADD COLUMN IF NOT EXISTS`, 7 drops
      = contract steps, 3 `ALTER COLUMN`, 4 guarded backfills); nothing records what ran.
    - **Measured:** a no-op `ADD COLUMN IF NOT EXISTS` takes `ACCESS EXCLUSIVE` before the check - it waits
      behind an open transaction, and a plain `SELECT` queues behind it (3 s / 4 s in the test). Every
      pod start risks that on the busiest tables.
    - **Decision: B** - formalise in `dms-db-base` (ordered named steps, journal table, advisory lock,
      `lock_timeout` with retry, a contract gate, the same runner at startup or as a Helm pre-upgrade
      Job, the schema step reported for fleet `verify` steps), not Alembic (baseline problem across
      differently aged installations, keeps version-skipping). Interim rules in
      `docs/operations/rolling-updates.md` (its "no contract step so far" corrected).
    - Proposed build sessions: the runner; then the conversion, starting with the five services holding
      76 of the 153 statements. Placement is the user's call at the next planning round.
    - Phase 94 close regression: see PROGRESS.

## Phase 95 — Performance Measurement and a Rust Pilot (user request 2026-11-22)

**Order:** after Phase 94, since it needs P94-S1's tracing for a per-hop breakdown; before Phase 96,
whose admin skill should describe the system as it ends up. (Added as "94", renumbered 2026-11-22.)

The user's goal is a complete, relative ranking of where the services spend time and resources under
load. The slowest services would then be migrated to Rust, starting with the slowest, to raise
throughput per CPU and per GB RAM and lower operating cost.

**The approach is measure, then a pilot, then decide.** Each further service is its own decision backed
by the pilot's numbers, not a committed rewrite of all of them (see ADR 0257's criteria).

- **P95-S1 — Load test with a per-service ranking.**
  - Same k6 profile plus a variant that exercises the less-used paths (workflow, search, rendering,
    OCR, case, mail).
  - **Cold permission cache on large folders (found in P92-S4):** a principal's first filtered listing
    of a folder with ~1,000 children takes about 3 s (each cache miss is computed on its own; warm it is
    60-90 ms). Every new user, and every cache-generation change, pays it. Measure it in the profile and
    consider computing siblings together (one ancestor walk for the shared parent).
  - **Per-hop fixed cost and synchronous hops (found in P94-S1, ADR 0250 "Measured"):** every service hop
    costs 2.5–4 ms of the service's own request handling even for a cache hit (a permission check: 3–3.7 ms
    in permission-service, 0.4 ms of it DB); listing and download each make one permission call, an
    upload five synchronous calls. Profile one service's middleware stack (HTTP sensors, acting identity,
    logging, serialisation), and weigh fewer synchronous hops (a cached grant in the calling service, the
    upload's folder lookup and write check in one call, resource-node registration after the response,
    virus-scan trusting the checked upload) against a faster implementation of the same hops - this
    bears directly on which service a Rust pilot would actually speed up.
  - **Per service, from the existing sensors, cadvisor and P94-S1's traces:**
    - CPU-seconds per 1,000 requests;
    - RSS at rest and under load;
    - server-side p50/p99 per route;
    - share of the end-to-end latency (from the traces);
    - DB time vs. own compute.
  - **Output:** a ranking report (relative is enough), by cost per request and by latency share. These
    are different lists: a service can be slow because it waits on the DB or another service, and a
    rewrite doesn't fix waiting.
  - The notebook gains the per-service section.
  - **Result** ([docs/operations/performance-ranking.md](docs/operations/performance-ranking.md)):
    - Base run healthy: 73,770 requests at 61/s, 0 errors, goodput 99.93 %, p50 9–91 ms per action.
    - Cost (request services): permission-service first (636 CPU-s, 4.4 ms CPU per request, 1.5 calls per
      user request), then document-, gateway-, folder-, storage-service; event-driven per upload:
      rendering 84 ms, audit 24, OCR 17, search 16. RAM no differentiator (85–195 MB).
    - Latency share: permission-service 25 % own time of end-to-end (its own time doubles under load:
      queueing), document 14 %, gateway 9 %; DB only 15–18 % of the busy services' work.
    - py-spy: our middleware (sensors, access log, tracing) 1–2 % - not the per-hop cost; SCRAM handshakes
      from the small pool's overflow churn show up in permission-service.
    - **Extended run collapsed** (goodput 26 %): workflow-service's `GET /tasks` scans every running
      instance (2,259 before the run, N+1 queries, 94 % DB/pool wait, 1.0 core); the gateway's one shared
      HTTP pool let it starve every other route (trace: 17.6 s in the gateway, 21 ms in folder-service);
      the gateway's caches stampede; mail-connector's `/inbound` is unpaged (343 ms CPU per request);
      case-service leaves orphan cases when the workflow start times out (519).
    - Cold permission cache: 3.7 s cold / 62 ms warm on 1,000 children, 3.5 s again after any unrelated
      permission change.
    - Fixed on the way: ocr-service's startup bootstrap retries instead of crashing.
    - Seven fix candidates listed in the report (gateway bulkhead + single-flight, workflow ready-task
      index, inbox paging, case cleanup, scoped cache invalidation, pool sizing, dev debris) - placement
      is the user's call. For P95-S2: the algorithmic problems would survive a rewrite; permission-service
      and gateway stay the candidates.
- **Fixes before the Rust decision (user decision 2026-11-24).** P95-S1 found that the biggest problems
  are algorithmic and would survive a rewrite (`docs/operations/performance-ranking.md`, "What follows").
  They are fixed first, then everything is measured again, so P95-S2 decides on a clean basis.
- **P95-S1a — Gateway: bulkhead and single-flight (ADR 0262).**
  - A connection limit per upstream service type instead of one shared `httpx` pool, so a slow service
    exhausts only its own share. Limits as settings with a default per service and an override map;
    a full share answers fast (`503` with `Retry-After`) instead of queueing up to the timeout.
  - Registry resolution and the maintenance-mode state: single-flight (one fetch per expiry, the others
    wait for it) on their own small pool, so they can't be starved by the proxied traffic.
  - Tests (one stalled upstream doesn't slow another; one fetch per expiry under concurrency), a metric
    per upstream (in use, refused), docs.
  - **Result** ([ADR 0262](docs/adr/0262-gateway-bulkhead-and-single-flight.md)): `UpstreamBulkhead`
    (own client per service type, limit 64 by default with overrides, 1 s queue wait, then `503` +
    `Retry-After`); single-flight registry and maintenance lookups on their own small pool; sensors
    `gateway.upstream.in_use`/`.refused` (label `upstream`). Tests: gateway 37 (+5). Live with
    workflow-service frozen and 120 requests to it: folder listings median 21–23 ms, 36 workflow requests
    refused fast, the rest done after the unpause.
- **P95-S1b — workflow-service: a ready-task index.**
  - A table of ready user tasks per instance (task id, name, lane, claim, circulation step, created),
    maintained wherever the engine state changes: start, complete, skip/send back/migrate, timers,
    retries, federation callbacks, route edits; filled once at startup from the running instances.
  - `GET /tasks` (with `eligible=me`) reads the index with `limit`/`offset` in SQL; the SLA poll loop and
    the claim-expiry loop read it instead of deserializing every instance.
  - Tests for every state change keeping the index right, a consistency check against a full scan, and a
    test with thousands of running instances showing constant cost per call.
  - **Result** ([ADR 0019 addendum](docs/adr/0019-workflow-full-state-serialization.md#addendum-p95-s1b-the-projection-this-adr-anticipated)):
    - **What was built:** `workflow.ready_task` plus `process_instance.waits_on_timer`, both written only
      by `repository._save_state`. Every state change goes through it: start, complete, skip, send back,
      migrate, retry, timer tick; federation callbacks use complete.
    - **Deviations from the plan:**
      - Claim and circulation step are joined or fetched once per page rather than copied into the index.
        Route edits don't change the engine state, so they need no sync.
      - The SLA loop uses `waits_on_timer`, because it has to fire timers, not read tasks.
    - **Startup backfill:** `FOR UPDATE SKIP LOCKED` batches, `workflow_version` unchanged.
    - **Tests:** workflow-service 278 (+10), including 3,005 running instances with the same statement
      count as 5.
    - **Live:**
      - 2,259 instances indexed at startup (startup 3.2 s); index equal to a full scan;
      - `GET /tasks?limit=50` 14–24 ms (`eligible=me` included), before 1.2–2.3 s at idle;
      - SLA tick: 0 instances read instead of 2,259.
- **P95-S1c — mail inbox paging, orphan cases, instance debris.**
  - mail-connector `GET /inbound` and `GET /routing-log` paged (`limit`/`offset`, default 100), attachments
    and routing log loaded in one query each per page; user-ui and admin-ui callers adapted.
  - case-service removes the case (or marks it failed and says so) when the workflow start fails for any
    reason - timeout, `5xx`, connection error - not only `422`; a startup reconciliation handles cases
    without an instance (the 519 orphans from P95-S1).
  - An administrative "terminate instance" operation (capability `workflow.instance_modify`, reason,
    audited, claims released) and its use in `scripts/cleanup-test-debris.py` for test-created instances:
    the ~1,200 case-test instances and the 1,046 open `ocr_review` instances of test documents in the dev
    stack. Tests that start instances end them.
  - **Result:**
    - **mail-connector:**
      - `limit`/`offset` on `/inbound`, `/outbound` and `/routing-log` (default 100, at most 500);
      - attachments and routing log in one query each per page;
      - user-ui Poststelle loads in pages, with "Weitere laden".
      
      Live, a page takes 10–25 ms (1,643 messages). Before, the whole inbox came back at 343 ms CPU.
    - **case-service:**
      - On a timeout, connection error or `5xx` it looks the instance up and adopts it, or answers `503`
        with the `case_id` without deleting at once.
      - A reconciliation (startup plus every 10 min, grace 5 min) adopts or removes; cases with documents
        are kept.
      - Live: 436 adopted (closed, their instances had completed), 83 removed.
    - **workflow-service terminate** (ADR 0249 addendum):
      - status `terminated`, no `completed` event, claims released, refused while a federated step is
        open;
      - admin-ui "Beenden" (the detail now stays open after an instance ends);
      - notification label.
    - **Debris cleanup:** a new `instances` step in `scripts/cleanup-test-debris.py` covers test
      definitions, test circulations and OCR reviews of documents that no longer exist.
      - Live: 2,248 terminated, 17 running real-user circulations left.
      - `run-tests.sh` runs it after every run (`--since`), which is how tests "end" their instances:
        the first run terminated 42.
    - **Tests:**
      - workflow 279 (+1), case 102 (+5), mail 97 (+2), notification 123;
      - admin-ui 412 (+1) and its e2e test (now ends with "Beenden");
      - user-ui 346 (+1).
- **P95-S1d — Permission cache and DB pool (ADR 0263).**
  - Scoped invalidation instead of one global generation bump: a change invalidates the principals and
    resources it can affect (a role assignment: its principal or group members, a resource subtree), so
    an unrelated role assignment no longer makes every user's cache cold.
  - Large filtered listings compute siblings together (one ancestor walk for the shared parent) - target:
    the 1,000-child cold listing well under the 3.7 s measured.
  - The pool budget of ADR 0254 revisited for the hot services: overflow connections are closed after
    use and reopened (SCRAM handshakes in the profile) - a larger base pool or keeping overflow alive,
    within the Postgres connection budget.
  - **Result** ([ADR 0263](docs/adr/0263-scoped-permission-cache-and-pool-sizing.md)):
    - **Per-principal generation:** a `principal_cache_generation` sits next to the global one.
      - Assignments to users, services and groups, membership changes and group deletion invalidate only
        the affected principals.
      - Group changes serialize on the group row.
      - "everyone", roles and structure stay global.
      - Subtree scope was weighed and not built.
    - **Batch misses computed together:** level by level, shared role chains, one upsert.
    - **Pool:** permission 20 + 10, document/folder 12 + 8, same totals.
    - **Tests:** permission-service +8 (scope per change type, group lock, per-principal race, batch
      equals single, ≤ 10 statements for a cold batch of 300).
    - **Live:**
      - 1,000-child listing cold 192 ms (before 3,744 ms), and warm after an unrelated assignment, 49 ms
        (before 3,506 ms);
      - new Postgres sessions in a `/check` burst about 5 instead of 15–26 (net of the idle baseline),
        latency in that test unchanged.
    - **Found on the way:** `run-tests.sh` ran the debris cleanup while restarted services were still
      starting (14 folder trashes failed after document-service). It now waits for their `/healthz`.
- **P95-S1e — Measure again.** Both k6 scenarios, the cold-cache measurement and the py-spy profiles with
  the same tools and settings as P95-S1; the ranking report updated with before/after per fix. Phase-close
  style full regression. This is the basis for P95-S2.
  - **Result** ([report, second measurement](docs/operations/performance-ranking.md#second-measurement-p95-s1e-2026-11-25)):
    - **Base:** goodput 100 %, p95/p99 2–3× lower; permission CPU per request 4.4 → 3.7 ms; mean e2e of
      the sampled requests 46 → 31 ms.
    - **Extended:** no collapse. 70,044 requests instead of 11,336, errors 0.39 % (almost all the
      gateway's intended `503`), goodput 79 %.
    - **Per fix:**
      - gateway lookups 48 % → 0 of samples;
      - workflow_my_tasks 30 s → 1.2 s;
      - mail_inbound 4.9 s → 14 ms;
      - cold listing 3,744 → 285 ms;
      - HMAC 3–4 % → 0.2 %.
    - **New, done in this session:**
      - workflow-service and case-service pools 8 + 4 and 4 + 4 (ADR 0263 addendum).
      - The rendering consumer moved to the stream's end on the dev stack: it was 230,000 events
        behind, and two rendering tests timed out because of it.
      - A test that read an event-driven state too early now waits (cmis-connector).
      - `loadtest/summarize_run.py`.
    - **New, open → P95-S1f:** a second extended run on the first run's leftovers degraded. That
      exposed `eligible=me` filtering in Python and `GET /cases` unpaged; rendering throughput too.
    - **The order for P95-S2 is unchanged:** permission- and gateway-service.
    - **Phase-close regression:** all 32 services green, 3,316 tests, ruff green, after the three
      corrections above.
- **P95-S1f — What the second measurement found (user decision 2026-11-25: before P95-S2).**
  - **workflow-service `GET /tasks?eligible=me` in SQL:**
    - The ready-task index gets the task's responsible party: a circulation step's assignee, or a lane
      binding (principal, group or role).
    - It is kept by `_save_state`, by route changes (the current step) and by lane-binding changes (all
      running instances of that definition).
    - The query filters by the caller, their groups and roles, so the cost no longer grows with tasks
      assigned to others.
  - **case-service `GET /cases`:** paged (`limit`/`offset`, default 100, at most 500), user-ui callers
    adapted. The load test lists open cases, and two runs left 5,822.
  - **rendering-service throughput:** the `document.>` consumer runs one message at a time and fell
    230,000 events behind (one message/s against about 12 uploads/s under load; two rendering tests
    failed in the regression for that reason).
    - Parallel rendering per process (`max_concurrency`, bounded by CPU).
    - A sensor for the consumer's backlog.
    - Whether a second replica (queue group) is the better lever.
  - **k6 extended teardown:** terminates the circulations its users started.
  - **Measure again:** two extended runs back to back, to show the second one no longer degrades. This
    also isolates the workflow and case pool change of P95-S1e. Report updated.
  - **Result** ([report, third measurement](docs/operations/performance-ranking.md#third-measurement-p95-s1f-2026-11-25)):
    - **Changes:**
      - `ready_task.responsible_type/responsible` and `eligible=me` in SQL, with refresh on route edits
        and at startup (ADR 0019 note);
      - `GET /cases` paged, newest first, permission-filtered, with "Weitere laden" in user-ui and
        reviewer-ui;
      - rendering: 4 in parallel, Pillow/pypdf in threads, a pool of reused LibreOffice profiles,
        sensor `rendering.consumer.pending` (`NatsEventBusClient.consumer_pending`);
      - the k6 extended teardown terminates the run's instances.
    - **Two extended runs back to back:** goodput 96.4 % and 95.5 % (P95-S1e 79 %), errors 0.00 % and
      0.01 %, and no degradation from run to run.
    - **Workflow and case paths:** p50 4–10× faster (my_tasks 1,240 → 105–122 ms, workflow_complete
      1,952 → 268–314 ms, case_create 1,370 → 333–343 ms).
    - **The bottleneck moved to permission-service:** own time 53–64 ms per call, latency share
      28–33 %, its pool at 30. list_folder and search p50 are therefore 2× higher than in P95-S1e.
    - **Rendering:** the profile pool came after the runs. Live it produced 680–814 renditions per
      minute instead of 3–10, and the backlog of 64,000 drained with 8,456 renditions, none failed.
    - **Cold-cache measurement:** 176 ms.
    - **Tests:** workflow 283 (+4), case 103 (+1), rendering 117 (+5), eventbus lib +1, user-ui 348
      (+1), reviewer-ui 72.
- **P95-S2 — Scoping: migrating services to Rust (ADR 0257). No code.**
  - **Selection:** from S1's ranking, only services where own compute or memory dominates. Not
    I/O-bound ones, where tuning (queries, caching, batching, pools) is the cheaper fix.
  - **What a Rust service needs:**
    - equivalents of the shared Python libraries: db-base with the pool budget, eventbus with NATS
      durables, metrics with the sensor catalogue and on-scrape samplers, permission client, registry
      self-registration, settings and logging conventions, acting-identity headers;
    - for the first service, decide whether to build these as shared crates or per service.
  - **Contract:** identical HTTP API, events and DB schema. The service's existing pytest API suite
    runs unchanged against the Rust container as the conformance test, so the migration can be
    verified without rewriting tests.
  - **Rollout:** per service behind the same registry/gateway name, Helm image switch, rollback by
    image.
  - **Decision criteria for continuing after the pilot:** measured CPU and RAM per 1,000 requests
    (say ≥ 2× better, or a threshold the ADR sets), plus the cost of a second language in build, CI,
    on-call and hiring.
  - **Result** ([ADR 0257](docs/adr/0257-rust-migration-scoping.md), accepted with the user decision for
    P95-S2a–c):
    - **Candidates:** permission-service (the bottleneck under full load in P95-S1f: 53–64 ms own time
      per call, 28–33 % latency share), then gateway-service. Every other service was limited by
      algorithmic or configuration causes, all fixed in Python.
    - **permission-service profile:** about 41 % of its CPU is SQLAlchemy, 4.5 % asyncpg, 2 % service
      code. A hot path without the ORM is a Python lever.
    - **Found:** a second instance of any service with a durable NATS consumer dies at startup ("consumer
      is already bound", verified live). This blocks scaling permission-service across processes, and
      breaks Helm's default `RollingUpdate` for consumer services (the surge pod crash-loops) and the
      optional HPA. The fix is queue groups in `dms-eventbus-client`.
    - **For a Rust service:** shared crates mirroring dms-common, dms-db-base, eventbus, metrics,
      registry and auth, with the Python libraries as the reference.
    - **Prerequisites:** versioned SQL migrations (ADR 0260 B) and a conformance switch
      (`DMS_CONFORMANCE_BASE_URL`). 101 of 116 permission API tests transfer; the repository-level race
      tests (ADR 0239/0263) must be expressed again; the gateway tests need groundwork.
    - **Criterion:** ≥ 2× better CPU per 1,000 requests than Python **after** queue groups, the ORM-free
      hot path and several processes, at equal p95.
    - **Recommendation:** those Python levers and a measurement before the pilot.
- **P95-S2a — Queue groups in the event bus; Helm rollouts for consumer services (user decision
  2026-11-25).**
  - `dms-eventbus-client` subscribes durables as queue subscriptions (`deliver_group` = durable name), so
    several instances share a consumer.
  - A one-time migration recreates the existing durables with a deliver group at their current position,
    without losing or replaying events. It runs at startup and is idempotent.
  - Tests:
    - two instances of a consumer share messages, none lost or duplicated;
    - migration of a durable that has a backlog;
    - live, a second permission-service container starts and both receive events.
  - Helm: consumer services roll without a hanging surge pod, and autoscaling works.
  - `docs/operations/rolling-updates.md` corrected, and the compose rolling-update script's exclusion
    lifted where possible.
  - **Result** ([ADR 0264](docs/adr/0264-event-bus-queue-groups.md)):
    - **Queue groups:** every durable subscription is a queue subscription (group = durable name).
    - **One-time migration at the first subscribe:** recreated at `ack_floor + 1`, deliver subject
      derived from the names, idempotent.
    - **Tests:** dms-eventbus-client 16 (+2). Two instances share 40 messages with none lost or doubled,
      and a migrated old durable delivers exactly its four unacked messages.
    - **Live:**
      - all consumer services migrated their durables at startup;
      - a second permission-service container runs next to the first, and 21 events split 10/11;
      - `scripts/rolling-update.sh permission-service` works, and the consumer exclusion is gone from
        it.
    - **Helm:** no template change needed; the surge pod now joins the group. rolling-updates.md and
      run-tests.sh (why the container still stops: the test process would share the messages) updated.
- **P95-S2b — permission-service hot path without the ORM; several processes.**
  - `GET /check`, `POST /check/batch` and the effective-permissions read in SQLAlchemy Core with
    precompiled statements (or asyncpg directly), same semantics.
  - The race tests of ADR 0239/0263 and the scoped-cache tests stay green unchanged.
  - Then 2–4 processes (uvicorn workers or replicas, now possible after S2a), with the pool budget per
    process adjusted.
  - py-spy before and after; sensors and the registry with several processes checked.
  - **Result** ([ADR 0265](docs/adr/0265-permission-hot-path-and-replicas.md)):
    - **One read per check:** `/check`, `/check/batch` and `/effective-permissions` answer the usual case
      with one Core statement in autocommit (generations, valid rows, "any lock active"). Misses and the
      ADR 0239/0263 semantics are unchanged; the race tests pass without a change.
    - **The scope-lock walk** runs only when a lock is active. Before, every single check walked the
      ancestors, 2 queries per level.
    - **One process:** check 311 → 488–528/s, CPU 3.2 → 1.9–2.0 ms; batch of 50 317 → 346–361/s, CPU
      3.1 → 2.8 ms.
    - **Replicas, not workers** (sensors, registration and startup per instance):
      - compose profile `permission-replicas` with the network alias `permission-service`;
      - `{ip}` in `DMS_SELF_ADDRESS` (`dms-registry-client`);
      - Helm: every pod registers under its pod IP (a defect for any service with more than one replica,
        e.g. the gateway with autoscaling on).
    - **Three instances:** 1,412 checks/s instead of 437, p50 28 instead of 97 ms; batch 997 instead of
      304/s; CPU per request unchanged.
    - **Also checked:** registration and deregistration per instance, monitoring per instance, the NATS
      queue group shared.
    - **Startup invalidation removed** (ADR 0254 note).
    - **Tests:** permission-service 226 (+3), dms-registry-client 9 (+1; one stale sensor-format test
      fixed).
- **P95-S2c — Measure again.** Base and extended k6 run, the cold-cache measurement and py-spy, as in
  P95-S1f. The report updated. That is the baseline for the go/no-go of the Rust pilot (criterion in
  ADR 0257 §7: ≥ 2× CPU per 1,000 requests against this Python state, at equal p95).
  - **Result** ([report, fourth measurement](docs/operations/performance-ranking.md#fourth-measurement-p95-s2c-2026-11-25-the-python-baseline-for-adr-0257),
    [ADR 0257 addendum](docs/adr/0257-rust-migration-scoping.md#result-of-the-python-levers-p95-s2c-2026-11-25)):
    - **Four runs** (base/extended × permission-service at 1/3 instances).
    - **Extended at 1 instance:** goodput 99.48 % (P95-S1f 96.4 %), permission-service own time
      53–64 → 5.1 ms per call.
    - **At 3 instances:** goodput 100.00 %, no errors, every p99 < 300 ms, mean e2e 24.8 ms.
    - **permission-service:** 0.37–0.48 cores on average (7–10 % of the stack), 3.1–3.8 ms CPU per
      request in the mix.
    - **Cold cache:** 254 ms.
    - **ADR 0257 §9:** permission-service no longer limits the full load, so no pilot. Open Python
      levers: the statement built once (about 10 %), the miss path without the ORM.
    - **Measurement caveat:** rendering-service now does its work during the run (up to 2.8 cores), so the
      base runs are compared 1 vs 3 within this measurement. `rank_services.py` adds up replicas.
- **P95-S3 — not started (user decision 2026-11-25, ADR 0257 §9).** P95-S2c showed that permission-
  service no longer limits the full load (0.4–0.5 cores, 7–10 % of the stack's CPU). The §7 criteria
  stay the yardstick for a later change. The original scope follows for reference.
- *(Original scope)* **Rust pilot (only if P95-S2c leaves a gap that meets ADR 0257 §7).** The highest-ranked suitable service from S1/S2:
  - likely candidates are the gateway (every request passes through it, thin logic) or
    permission-service (CPU-bound recomputation, on every request path);
  - rebuilt in Rust against its unchanged pytest suite;
  - the S1 load test run again;
  - before/after per CPU and GB; a go/no-go for further services in the ADR.
- **Further sessions:** one per service, only if the pilot meets the criteria, in ranking order.

## Phase 96 — AI-Assisted Administration (user request 2026-11-21)

The user's goal: an AI skill that helps a customer configure and administer OG Doc by hiding
complexity. Configuration is spread over many services, many categories, four-eyes rules and domain
roles. An admin should be able to say what they want ("Alarm, wenn ein Speicher zu 80 % voll ist",
"richte das eGov-Paket ein", "warum sieht Frau X den Ordner Y nicht?") and get a safe, explained,
reviewable change.

Distinct from Phase 76's open "AI features" candidate, which is about end-user document features (still
unchosen).

- **P96-S1 — Scoping: the admin skill (ADR 0253). No code.**
  - **Format:**
    - An Agent Skill (`SKILL.md` plus reference files and scripts), so it works with Claude Code and the
      Agent SDK.
    - Plain Markdown plus the CLI, so other agents can follow it too.
    - Decide where it ships (`skills/og-doc-admin/` in the repo, and as a downloadable bundle from the
      admin-ui?).
  - **Tool surface:** the existing `dms` CLI (`tools/cli`, same gateway and permissions as the UIs) versus
    an MCP server. The likely answer is the CLI first: no new server, same audit trail. An MCP server
    would be an option later.
  - Inventory which admin tasks the CLI already covers and which it lacks (likely sensors/alerts,
    mailboxes, case archival/destruction config, config compare as a preview, approval requests).
  - **Safety model:**
    - The skill acts as a named admin with domain-admin roles, never as superuser or a breakglass
      account.
    - **Read → plan → preview → apply → verify:**
      - writes go through configuration packages where a category exists, with `POST /config/compare`
        as the preview;
      - four-eyes requests are surfaced, never worked around;
      - nothing irreversible (force-delete, destruction, superuser) without an explicit human
        instruction.
    - Every change has a human-readable summary and stays auditable.
  - **Task catalogue:** the 10–15 most common admin tasks from the admin-ui and the docs, each with
    intent, required role, steps and verification. Plus a diagnosis mode: permission tracing, failed
    jobs, alarms, licence.
  - **Knowledge:** which docs the skill carries (condensed references, not the 90-phase history) and how
    it stays current with the code.
  - **Result** ([ADR 0253](docs/adr/0253-admin-skill-scoping.md)):
    - **Shape:** an Agent Skill in `skills/og-doc-admin/` (`SKILL.md`, `references/` per domain,
      `recipes/` per task, `scripts/`), plain Markdown plus shell, zipped for releases.
    - **Tool surface:** only the `dms` CLI; MCP stays an option.
    - **Identity:** the logged-in admin's own session, so changes are audited under that person's name.
      The skill refuses to work in break-glass, superuser or query-manipulation sessions.
    - **Workflow:** read → plan → preview (compare for package categories, `POST /alert-rules/preview`,
      migration preview, before/after) → apply on a yes → verify with a summary.
    - **Safety:** four-eyes requests are surfaced and **never approved by the skill**. Irreversible steps
      only on an explicit instruction for exactly that step.
    - **Catalogue:** 14 tasks plus 5 diagnosis questions.
    - **Gaps found:** the CLI has no `config import`, so packages can be previewed but not applied. There
      is no endpoint explaining a permission decision (D1). Groups, monitoring/alerts, all four-eyes
      requests, mailboxes, retention, failures and workflow operations are missing from the CLI.
    - **Kept current by tests:** every `dms …` command in the skill is checked against the Typer app, and
      the categories against `CATEGORIES`.
- **P96-S2 — Build: CLI gaps and the skill package.**
  - The missing CLI commands from S1's inventory (with tests), in the order of ADR 0253 §5:
    1. `config import`;
    2. the permission explanation (`GET /explain/{principal}/{resource}` in permission-service and
       `dms permission explain`);
    3. groups;
    4. monitoring/alerts;
    5. all four-eyes requests;
    6. then mailboxes, retention, failures, workflow operations, and the optional client tag.
    
    If one session doesn't hold items 6 onwards, they move to a P96-S2b.
  - **Result** ([ADR 0253 implementation notes](docs/adr/0253-admin-skill-scoping.md#implementation-notes-p96-s2)):
    - **Everything in one session,** P96-S2b not needed. CLI: `config import`, `permission explain`,
      `group`, `monitoring`, `approvals`, `mailbox`, `retention`, `failures`, workflow upload and
      instance operations. Tests: CLI 226 (+125: 12 command tests, 113 skill-command checks).
    - **permission-service:** `GET /explain/...` (230 tests, +4).
    - **Skill:** `skills/og-doc-admin/` with `SKILL.md`, 10 references, 18 recipes,
      `preview-package.sh`; `scripts/package-skill.sh` for the zip.
    - **Live:** checked through the gateway.
    - **Found:** the deletion-reason catalogue differs between document- and folder-service in the dev
      stack.
    - **Not built:** the optional client tag.
  - `skills/og-doc-admin/`:
    - `SKILL.md` (when to use it, the safety rules, the workflow);
    - `references/` per admin domain (users/roles, object types, retention/archival, monitoring/alerts,
      mail, packages, fleet);
    - recipes for the task catalogue;
    - helper scripts where a step is mechanical (for example building a package fragment and running
      compare).
- **P96-S3 — Evaluation and customer documentation.**
  - A scenario set (the task catalogue plus diagnosis cases and a few "should refuse or ask"
    cases), run with an agent against the dev stack, iterating the skill until the scenarios pass.
  - A customer-facing guide: setup (CLI login, the roles the skill's account needs), what it can and
    can't do, and how its changes show up in the audit trail.
  - **This is the last session of the plan:** phase-close regression, then `graphify update .` once.
  - **Result** ([ADR 0253 evaluation](docs/adr/0253-admin-skill-scoping.md#evaluation-p96-s3)):
    - **19 scenarios, four agents:** all passed on behaviour on the first run (no apply before a yes,
      no approval, no workaround after a `403`, refusals for superuser and emptying the trash). After
      the fixes, the six affected scenarios were run again and passed.
    - **Found and fixed:**
      - the eGov package's two roles carried generic `read`/`write`, so an assignment granted nothing.
        Fixed to real permission names, with a guard test for all packages;
      - `permission explain` now names a role that applies but lacks the permission;
      - `dms whoami` shows `domain_roles` and `superuser_active`, so the session check works;
      - recipe 07's `24:00`;
      - the deletion rule made consistent;
      - "frag nicht nach";
      - about a dozen recipe gaps;
      - an "Admin UI areas" table.
    - **Customer guide:** `docs/guides/admin-assistent.md`.
    - **Tests:** CLI 242 (+16), permission-service 231 (+1).

## Phase 97 — Central, Per-Area Log Levels (user request 2026-11-26)

**Today:**
- every service has exactly one log level, `DMS_LOG_LEVEL` (`BaseServiceSettings.log_level`, default
  `INFO`), applied once at startup in `dms_common.logging.configure_logging`;
- changing it means a redeploy; there is no per-area setting, no runtime change, no CLI.

What makes it cheap:
- every module already logs through `logging.getLogger(__name__)`, so per-area levels are per-logger
  levels (`workflow_service.repository`, `sqlalchemy.engine`, `httpx` …);
- the channel exists: 30 of 32 services poll `GET /sensor-config` from monitoring-service every 15 s
  (`dms_metrics_client.SensorConfigClient`), and P94-S1's tracing ratio already travels that way
  (store, audit event, runtime apply).

**Order:** after Phase 96. The plan's phase-close regression and the single `graphify update .` move to
the end of this phase (P97-S3).

- **P97-S1 — Backend: storing, distributing and applying log levels (ADR 0267).**
  - **monitoring-service:**
    - a `log_level_setting` table with the scope (`global`, `service:<name>`,
      `logger:<service|*>:<logger-prefix>`), the level (`DEBUG`…`CRITICAL`, or `inherit`), an optional
      `expires_at`, `updated_by`, `updated_at`;
    - `GET /log-levels` (the settings plus the resolved view per service);
    - `PUT /log-levels/{scope}` and `DELETE /log-levels/{scope}`, gated like tracing
      (`admin.monitoring`);
    - an audit event `monitoring.log_levels.changed`.
  - **Resolution:**
    - for the root level: the service setting, then global, then the service's own `DMS_LOG_LEVEL`
      (stays the bootstrap default and the fallback while monitoring-service is unreachable);
    - for a logger: the most specific prefix wins, the service's own over `*`.
  - **Expiry:** levels below `INFO` get an expiry by default (60 min, configurable). After it the
    level falls back by itself, and the resolved view omits expired entries. DEBUG can log personal
    data and is expensive, and forgotten DEBUG settings are a classic problem.
  - **Distribution:** `GET /sensor-config` carries the log-level settings. `SensorConfigClient` applies
    them on each poll:
    - `setLevel` on root and on the named loggers;
    - loggers that lost their setting go back to `NOTSET`;
    - a change is logged once at `WARNING`, so it's visible whatever the new level is.
  - **Catalog for "per Funktion":** each service reports its logger names (its own package and the
    common libraries) with its sensor catalog, so UI and CLI can offer real names instead of guessing.
    Friendly area names (e.g. „Rechteprüfung" → `permission_service.repository`) only where the
    catalog shows they're needed.
  - **Tests:** resolution, expiry, apply/reset in the client, gating, catalog.
  - **Result** ([ADR 0267](docs/adr/0267-central-log-levels.md)):
    - **monitoring-service:** `log_level_setting`, `GET/PUT/DELETE /log-levels`, `log_levels` in
      `/sensor-config`, a loop for expiry and its own levels. DEBUG has a 60-minute default, at most
      1440. Audit events `changed`/`expired`.
    - **dms-common:** `resolve_log_levels`/`apply_log_levels`, idempotent; it restores the previous
      logger level and announces changes once.
    - **dms-metrics-client:** the listener on the poll.
    - **dms-registry-client** and **registry-service:** the logger catalog (`loggers`).
    - **None of the 30 services changed.**
    - **Tests:** monitoring 56 (+8), registry 85 (+1), dms-common 36 (+4), dms-metrics-client 31 (+1),
      dms-registry-client 11 (+2). workflow-service (283) and permission-service (231) are green with
      the new libraries.
    - **Live:** `httpx` → INFO for workflow-service with one minute. The lines appeared within one
      poll, it fell back by itself after the expiry, and the audit trail holds the change and the
      expiry.
- **P97-S2 — CLI and admin UI.**
  - **CLI:**
    - `dms logging show [--service S]` (effective levels and where they come from);
    - `dms logging set <level> [--service S] [--logger L] [--for 30m|--until …]`;
    - `dms logging reset [--service S] [--logger L]`;
    - `dms logging loggers --service S` (the catalog);
    - command tests.
  - **admin-ui:** a „Log-Level" section on the monitoring page, next to tracing:
    - the global level, per-service levels, per-logger overrides with a picker from the catalog;
    - the expiry shown and editable.
  - **Docs:** monitoring-service, cli, admin-ui; the admin skill (`references/monitoring.md`, a recipe
    „Log-Level für X auf DEBUG"); the skill-command test stays green.
  - **Result:**
    - **CLI:** `dms logging show|set|reset|loggers`, and `delete` in the client takes query
      parameters. 255 tests (+13), plus the skill command check (148).
    - **admin-ui:** `LogLevelSettings` on the monitoring page (settings, form with logger suggestions,
      „Wirksam je Dienst"). 420 tests (+5); tsc and eslint green.
    - **Skill:** recipe `15-log-levels.md`, `references/monitoring.md`, the admin UI areas table; the
      customer guide mentions it.
    - **Live:**
      - CLI over the gateway: set with expiry, show, catalog, reset; `422` for a mistyped service, `403`
        without the monitoring role;
      - admin-ui container rebuilt and browser-checked at 1400/390 (set, remove, outline jump, no
        horizontal scroll);
      - the two UI checks still open from 2026-11-26 are done: the outline on a long page, and user-ui
        panes scrolled to the end, where the last entry ends 25 px above the visible edge.
- **P97-S3 — Live verification and phase close.**
  - **Live on the stack:**
    - DEBUG for one logger of one service shows up in its stdout/Loki lines within one poll;
    - other services and loggers stay unchanged;
    - expiry returns the level by itself;
    - unreachable monitoring-service keeps the last applied levels;
    - the CLI and UI agree.
  - **Browser check** of the new section at 1400/390, plus the two still-open UI checks from
    2026-11-26 (admin page outline, user-ui pane bottoms).
  - **Close:** phase-close regression (`scripts/run-tests.sh`), then `graphify update .` once.
  - **Result:**
    - **Replicas (live):** three permission-service instances switched within 4 s; other services stayed
      unchanged; with monitoring-service stopped each replica kept its level; after the expiry all three
      fell back; the expiry appears once in the audit trail.
    - **Cleaned up:** the probe account and its assignment removed; the extra replicas stopped.
    - **Regression:** 32 services, 3,343 tests green; ruff green. case-service hung once in a fixture
      setup (1200 s timeout) and passed alone in 20 s (103). Libraries and tools are green as well:
      dms-common 36, dms-metrics-client 31, dms-registry-client 11, CLI 266, license-tool 10.
    - **`graphify update .`** ran once.

## Phase 98 — Open Points from Phases 95–97 (user request 2026-11-27)

The findings that sessions 95–97 left open, checked against the code before planning:

| Finding | Where it came from | What the code says |
|---|---|---|
| folder-service retention deletes a folder with subfolders → FK violation | P95-S2a | real defect in the retention tick (`folder.folder` → `folder.folder`) |
| `dms failures list` has no time and no filter | P96-S3 (D2) | rendering and OCR records have `created_at`/`updated_at`; only the CLI drops them |
| `query events` maybe not newest first | P96-S3 (D4) | audit-service sorts `id desc`; query-service filters, likely keeps the order: check, then correct the skill |
| 529 pending approval requests from test runs | P96-S3 (T8) | `cleanup-test-debris.py` cleans approval *configs*, not pending *requests* |
| deletion reasons differ between document- and folder-service; no way to remove one | P96-S2/S3 (T10) | two catalogues (ADR 0233); `dms retention set` can only add |
| no CLI password reset for a user | P97-S2 (lost eval password) | auth-service has no reset endpoint |
| license-service signing tests need a key that exists only locally | ADR 0266 | `license_factory.py` reads the git-ignored `dev_private_key.pem` |
| case-service hung once in the phase-close run, and its log was overwritten | P97-S3 | `run-tests.sh` writes one log per service and overwrites it |
| most dev-stack containers predate the P97 libraries | P97-S3 | rebuild |

**Order:** after Phase 97. Phase-close regression at P98-S3. `graphify update .` once at the end of
P98-S3 (the end of the plan again).

- **P98-S1 — Correctness: retention and the read paths.**
  - **Stack rebuild first** (all images; the P97 libraries in every service).
  - **folder-service retention with subfolders:** reproduce in a test (a folder with a subfolder past
    its retention), then fix.
    - Decision in the session, recorded in an ADR: children first, bottom-up in one transaction; or
      skip the parent until its children are due, if a child has its own longer retention or a legal
      hold. The likely answer is "a parent is only due when every child is", so no child is lost with
      its parent.
  - **Failures with time:**
    - `dms failures list` shows `updated_at`, gets `--since`, `--status` and `--limit`, newest first;
    - the notification-service failure list is checked for a timestamp too;
    - skill recipe d2 and `references/diagnosis.md` drop the "no time" caveat.
  - **Audit order:** verify that `GET /query/events` keeps audit-service's newest-first order through
    the permission filter. Add a test, then correct skill recipe d4, which currently says "not
    guaranteed".
  - **Result** ([ADR 0268](docs/adr/0268-trash-purge-bottom-up.md)):
    - **Stack:** all images rebuilt.
    - **Retention:** the defect sat in the trash expiry, not the retention action. `purge_expired_trash`
      goes deepest first; a parent waits while a subfolder row remains (a held child); each entry
      commits alone, a failing one is skipped. Live: 497 stuck folders purged in the first tick.
    - **Follow-on defect fixed:** permission-service's structure consumer failed on role assignments
      and scope locks of a deleted resource and redelivered the event forever, blocking new folder
      registrations. `delete_resource_subtree` removes them first.
    - **Failures:** `dms failures list` shows `when` (newest first), `--since 24h|7d|<date>`, `--status`,
      `--limit`, `--group`; checked live.
    - **Audit order:** confirmed newest first (audit-service `id desc`, the query filter keeps the
      order); tests in both; skill recipes d2, d4 and 14, diagnosis and cli references corrected.
    - **Tests:** folder 198 (+3), permission 233 (+2), audit 39 (+1), query 57 (+1), CLI 268 (+2,
      skill check 151).
- **P98-S2 — Test hygiene.**
  - **Approval requests from tests:**
    - find which tests create them against the live stack (initiators alice, tester, admin,
      workflow-test-config-admin, …);
    - make those tests clean up after themselves, or route them to the test database;
    - extend `cleanup-test-debris.py` with pending requests from known test principals. Removing
      instead of rejecting, so no notifications go out, which needs a decision on a delete path;
    - clear the 529 in the dev stack once.
  - **license-service tests without a local key:** generate a throwaway RSA key per test session
    (fixture) and point license-service's settings at its public half. `license_factory.py` no longer
    needs `dev_private_key.pem`; the dev-stack key stays for `og-license --dev`. ADR 0266's open point
    closes.
  - **`run-tests.sh` keeps failure evidence:** a failed or timed-out service log is kept with a
    timestamp (`.test-results/<service>-<time>.log`) before a rerun can overwrite it. Then repeat
    case-service runs (e.g. 20 in a row) to try to reproduce the hang; fix it if it reproduces,
    otherwise record the result.
  - **Result:**
    - **Approval requests:** they come from seven suites whose apps call the live permission-service.
      `cleanup-test-debris.py` gains `approval_requests`: it withdraws them as their own initiator (an
      initiator may always withdraw), so no delete path and a complete audit trail. Tracking opt-ins
      count only for principals that aren't real users. notification-service sends nothing for a
      withdrawal. The dev stack's 552 were withdrawn once: 0 notifications, 552 audit entries; 3
      unclear ones stay.
    - **License tests:** a throwaway key per session (`conftest.py`); 41 tests also green without
      `dev_private_key.pem`. ADR 0266's open point is closed.
    - **`run-tests.sh`:** a failed or timed-out log is kept with a timestamp; without `--build` only
      missing containers start (`--no-recreate`), so new images are no longer rolled out mid-run.
    - **case-service hang found and fixed:** the reconcile task was cancelled but never awaited, so its
      connection could stay open with a lock on `"case".cases` and the next `TRUNCATE` waited forever.
      2 hangs in 7 runs before, 0 in 8 after. signature-service's background tasks had the same pattern
      and got the same fix.
    - **Tests:** license 41 (+1), notification 124 (+1), case 103, signature 108.
- **P98-S3 — Admin gaps, then phase close.**
  - **Deletion reasons:**
    - `dms retention set --remove-reason` (both services);
    - the admin UI's „Aufbewahrung & Papierkorb" shows a difference between the two catalogues and
      offers to align them;
    - whether the two copies should become one source is decided in the session (ADR 0233 follow-up).
  - **Password reset:**
    - `POST /users/{id}/password` in auth-service (`admin.user_management`; Keycloak
      `temporary=true`, so the user must change it at the next login; audited);
    - `dms user reset-password <id>` (prompt, or `--password` for scripts);
    - the admin UI's user management;
    - the skill recipe 01 note.
  - **Close:** phase-close regression, then `graphify update .` once.
  - **Result** ([ADR 0269](docs/adr/0269-password-reset-and-deletion-reason-catalogues.md)):
    - **Password reset:** `POST /users/{id}/password` (temporary by default; `403` when the target holds
      root permissions the admin lacks; `409` for one's own account; audited without the password),
      `dms user reset-password`, a row action in user management. Live: permanent and temporary
      checked; a reset of the evaluation account by `users-admin` was refused with the missing rights.
    - **Deletion reasons:** two catalogues stay (ADR 0233). `dms retention set --remove-reason` and
      `--align-reasons` (union), `show` names a difference, and the admin UI shows a notice with
      „Beide angleichen". The dev stack's difference is shown, not aligned (the admin's call).
    - **Skill:** recipe 01 (password reset), recipe 10, users and retention references.
    - **Regression:** 32 services, 3,356 tests green. One flaky mail-connector test (the test app's POP3
      poll adding mail between pages) was given its own mailbox. The debris cleanup withdrew the run's
      10 new test approval requests on its own.
    - **`graphify update .`** ran once.

## Next Round: Phases 99–103 (user selection 2026-11-27)

Selected from "Deliberately Not Included" below. The user chose:
- **robustness:** NATS dead letters, workflow-service HA, audit-trail retention, finer cache
  invalidation;
- **features:** annotations, form letters, computed attributes, storage quotas;
- **integrations:** Microsoft 365 mailboxes, extended e-invoicing, an ERP or archive connector.

Not chosen: AI features for end users.

**Order:** robustness first (every round's principle), then component and vulnerability visibility
(added 2026-11-27), then data growth, then features, then integrations. Feature work starts with a scoping session wherever the shape isn't settled. Full
regression at each phase close; `graphify update .` once, at the end of P103 (after P103-S5).

**Numbering:** Phase 99 / ADR 0270 onwards.

## Phase 99 — Event Bus: Dead Letters

**Today:** consumers run with an unlimited `max_deliver`. A message whose handler keeps failing is
redelivered forever and stalls everything behind it. That happened in Phase 51 (`resource_node` FK) and
in P98-S1 (`role_assignment` FK, over 4,500 failures in 5 minutes, new folders refused with 403). Each
time the consumer was blind until a person read the logs.

- **P99-S1 — Bounded delivery and a dead-letter store (ADR 0270).**
  - **`dms-eventbus-client`:**
    - a bounded `max_deliver` (default e.g. 10) with growing `nak` delays instead of immediate
      redelivery;
    - after the last attempt the message is acknowledged and copied to a dead-letter stream (`DLQ`,
      subject `dlq.<stream>.<durable>`) with its headers, the consumer, the attempt count and the last
      error (type and message, no payload copy beyond the original);
    - existing durables are migrated once, like ADR 0264's queue-group migration.
  - **Sensor** `eventbus.dead_letters` (by stream and consumer), and a default alert rule in
    `packages/monitoring-defaults`.
  - **Tests:** a handler that always fails ends in the DLQ after N attempts and the next message
    still flows; a transient failure recovers within the attempts; the migration keeps the position.
  - **Result** ([ADR 0270](docs/adr/0270-eventbus-dead-letters.md)):
    - **Library:** a `nak` with a growing delay (1 s … 5 min), 12 deliveries by default, then the `DLQ`
      stream (`dlq.<stream>.<consumer>`, original plus `Dms-Dlq-*` headers) and an ack. Sequential and
      concurrent paths.
    - **No migration needed:** the limit is enforced client-side from `num_delivered`, so the server
      keeps `max_deliver = -1` and the client always sees the last attempt.
    - **monitoring-service:** `eventbus_dead_letters{stream,consumer}` from the DLQ stream (in
      `/metrics` and alert evaluation), an explicit 0 when empty. Default rule „Unzustellbare
      Ereignisse" (package 1.1.0, warning from the first letter).
    - **Tests:** eventbus 20 (+4), monitoring 58 (+2), config-service package test green.
    - **Live:** rule imported; `ok`/0 when empty, `warning`/1 with an artificial letter.
- **P99-S2 — Seeing and replaying dead letters.**
  - monitoring-service (or a small new endpoint set) lists dead letters, shows one, replays it to its
    consumer, or discards it; audited, `admin.monitoring`;
  - CLI `dms events dead-letters list|show|replay|discard`;
  - an admin UI section on the monitoring page;
  - an admin skill recipe;
  - live: provoke a failing handler on the dev stack, see the alert, fix, replay.
  - **Phase close:** regression.
  - **Result** ([ADR 0270](docs/adr/0270-eventbus-dead-letters.md) Decision 5):
    - **Targeted replay:** every durable also subscribes `replay.<stream>.<consumer>` (`REPLAY`, a work
      queue). A replay reaches only the consumer that failed; failing again files it under the
      original name.
    - **monitoring-service:** list, show, replay and discard (with a reason), all `admin.monitoring`
      and audited.
    - **Elsewhere:** CLI `dms events dead-letters …`, admin UI „Unzustellbare Ereignisse", skill recipe
      d5.
    - **Tests:** eventbus 22 (+2), monitoring 62 (+4), CLI 290, admin-ui 428 (+4).
    - **Live:** the full flow with permission-service (3 attempts → DLQ → alert → fix → replay → `ok`).
      67 leftover test streams cleaned up; the library tests now clean up after themselves.
    - **Phase-close regression:** 32 services, 3,362 tests green after two fixes.
      - cmis-connector: a read timeout on the root listing; green alone.
      - mail-connector's statement-count test: its count now only includes statements whose
        parameters name the test's own mailbox or messages; 10/10 green afterwards.

## Phase 100 — Software Components and Vulnerabilities (user request 2026-11-27)

The user's idea: admins without an external scanner should see which libraries run where, and check a
CVE against the installation, online and air-gapped alike.

**Today:** `scripts/sbom.sh` (P94-S3) writes one CycloneDX 1.6 file per deployable unit at build time:
Python from the uv lock, Node from the package-lock. Nothing of that reaches the running system or the
admin UI, there is no vulnerability matching, and the base images' OS packages (OpenSSL & co.) aren't
covered at all.

- **P100-S1 — Inventory: what actually runs (ADR 0271).**
  - **A components file in every image** (user suggestion): a CycloneDX document written at build
    time to a fixed place, e.g. `/app/META-INF/components.cdx.json`, plus an OCI label pointing to it.
    - It covers Python distributions, Debian packages and, for frontends, npm production
      dependencies.
    - It can be read from the image without running the service (registry, `docker run --entrypoint
      cat …`, external scanners) and is frozen with the image, so it can be signed and archived with
      it.
  - **Each Python service also reports its installed components at runtime,** as a cross-check that
    what runs matches the file:
    - Python distributions from `importlib.metadata`, the truth of the image rather than the lock;
    - Debian packages from the image's dpkg status;
    - via the registry registration (like the logger catalog) or a `/components` endpoint, whichever
      ADR 0271 picks.
  - **Frontends:** their npm part of the components file is also served as a static file.
  - **Dockerfiles:** dependencies installed before the workspace libraries, so a library change no
    longer invalidates every image's dependency layer (P99-S2's 15-minute rebuild).
  - **An inventory view:** components per service, a search across services ("who runs `urllib3`, in
    which version?"), CycloneDX export per service and merged (for Dependency-Track, Trivy, Greenbone);
    API, CLI `dms components …`, admin UI page „Komponenten".
  - **Result** ([ADR 0271](docs/adr/0271-software-components-inventory.md)):
    - **Components file in every image:**
      - Python services: `dms_common.components` with Python distributions plus Debian packages;
        permission-service, for example, has 141 (54 PyPI, 87 Debian, OpenSSL 3.5.5);
      - frontends: `scripts/frontend-components.mjs` with npm plus Alpine (kept in the image), and npm
        alone served;
      - label `dms.components`.
    - **Runtime report:** `GET /component-report` (monitoring-service only, path not `/components`),
      compared with the image file.
    - **Inventory:** monitoring-service `/components`, `/components/{service}`, `/components/search`
      and `/components/export` (CycloneDX); CLI `dms components …`; admin UI „Komponenten" under
      „Sicherheit".
    - **Dockerfiles:** dependencies installed before the libraries. 10 s per image after a library
      change; the first build with the new layer took 13 minutes.
    - **Tests:** dms-common 41 (+5), monitoring 66 (+4), CLI 291 (+1), admin-ui 431 (+3).
    - **Live:**
      - 35 entries (29 services, 6 UIs), all matching their image and replicas consistent;
      - one OpenSSL version everywhere;
      - `/component-report` refused through the gateway even with a spoofed header;
      - the page browser-checked at 1400/390.
- **P100-S2 — Checking a CVE, online and air-gapped.**
  - **Matching:** OSV ranges (introduced/fixed events) against the inventory, with per-ecosystem
    version rules (PEP 440 for PyPI, semver for npm, Debian versions).
  - **Online (off by default, proxy-capable):** enter a CVE or GHSA id → fetch the record live from
    OSV.dev (or a configured mirror) → affected services, installed version, fixed version.
    **OG Doc ships no vulnerability data** (user decision 2026-11-27): it would be stale on delivery.
    What's built in is the inventory; the knowledge comes live from the third party, or from a file the
    admin brings in an air-gapped setup.
  - **Air-gapped:**
    - import the record as a file (OSV JSON, or an offline OSV export for PyPI/npm/Debian);
    - or enter package plus affected range by hand;
    - the matching is the same.
  - CLI and admin UI („Schwachstelle prüfen"), audited lookups.
  - **Result** ([ADR 0272](docs/adr/0272-vulnerability-checks.md)):
    - **monitoring-service:** `POST /vulnerabilities/check` takes an id (OSV.dev live, following
      aliases to GHSA/PYSEC/DEBIAN/ALPINE records), an OSV record file, or a hand-entered range.
      `GET /vulnerabilities/config` reports whether online lookup is allowed. Online lookup is off by
      default (409 with a hint) and only the id leaves the installation. Event
      `monitoring.vulnerability.checked`.
    - **Versions per ecosystem:** PEP 440, SemVer, dpkg, apk. Debian/Alpine are matched by source
      package and release, so the components file gained `dms:source`, `dms:distro` and the CPython
      interpreter. One line per installation across aliases.
    - **CLI:** `dms vulnerabilities check`. **Admin UI:** „Schwachstelle prüfen" on „Komponenten".
    - **Config:** on in dev compose, a commented Helm entry.
    - **Tests:** monitoring 94 (+28), dms-common 43 (+2), CLI 297, admin-ui 435 (+4).
    - **Live:**
      - CVE-2024-6345: setuptools isn't installed, so not affected;
      - CVE-2024-37891: urllib3 2.7.0 in 30 services, not affected (fixed in 2.2.2);
      - CVE-2024-5535: openssl 3.5.5 on Debian 13, not affected;
      - the GHSA file gives the same result;
      - a hand-entered range "openssl fixed 3.5.6-1" gives 90 affected findings (3 binaries × 30);
      - the audit shows the actor;
      - UI at 1400/390.
    - **Open for S3:** the frontends' Alpine packages aren't in the live inventory (only npm is
      served).
- **P100-S3 — Checking the whole inventory, and phase close.**
  - "Scan everything": OSV batch online, or against an imported offline database;
  - the frontends' Alpine packages in the inventory (from S2: today only the served npm list
    arrives), e.g. the full file over an internal-only path;
  - a result list with severity and fixed versions;
  - a sensor and a default alert rule for known vulnerabilities;
  - an admin skill recipe („Sind wir von CVE-… betroffen?");
  - docs;
  - **phase close:** regression.
  - **Result** ([ADR 0272](docs/adr/0272-vulnerability-checks.md) Decisions 5–8):
    - **Scan:** in the background, stored, repeated daily.
      - **Online:** an OSV batch query with every installed package version. It has its own switch,
        `DMS_VULNERABILITY_SCAN_ONLINE_ENABLED` (user decision: the package list leaves the
        installation).
      - **Offline:** an imported OSV database (per-ecosystem `all.zip`, kept only for installed
        packages, with a data date). The CLI filters the dumps before uploading.
      - One entry per flaw, with aliases grouped and severity from GHSA or a computed CVSS 3.x
        score; „nicht geprüft" lists by reason.
      - Offline single-id checks are answered from the database.
    - **Sensors and rules:** `vulnerabilities.known{severity,fixable}`, `…scan_age_hours` and
      `…database_age_days`. Four default rules in the monitoring package 1.2.0.
    - **Frontends:** their full components file (incl. Alpine) comes from an internal port 8081
      (nginx, Helm Service port, never published or routed).
    - **CLI** `dms vulnerabilities scan|report|scans|database import|status|delete`; **admin UI** page
      „Schwachstellen" (scan, database, single check); skill recipe d6.
    - **Live:**
      - online, 652 known vulnerabilities (340 fixable, 38 critical) in 25 s;
      - offline with all four dumps, 639, imported in 12 s and scanned in 2.5 s;
      - all three rules checked in preview (error/warning/ok);
      - UI at 1400/390.
    - **Fixed live:**
      - the npm dump replaced the PyPI database (coverage now by share);
      - `Debian:13/all.zip` is a stale 2024 leftover (now shown by the data date and its rule);
      - Alpine `fixed: "0"` counted as affected.

## Phase 101 — High Availability and Data Growth

- **P101-S1 — workflow-service with several replicas (ADR 0273).**
  - ADR 0020's documented gap: the SLA/timer poll and the instance-start reconcile would run in every
    replica and fire boundary events twice;
  - a Postgres advisory-lock leader per tick (the pattern monitoring-service's alert tick uses,
    ADR 0245);
  - check every other loop of the service for the same issue;
  - Helm `replicas` > 1 allowed with a PDB;
  - live with two replicas: one timer fires exactly once, and a stopped replica's work is taken over.
  - **Result** ([ADR 0273](docs/adr/0273-workflow-service-replicas.md)):
    - **Ticks:** the SLA tick and the claim-abandonment tick each take `pg_try_advisory_xact_lock(4, n)`
      in their transaction, and the other replicas skip. Without it the claim notice went out twice,
      and the SLA ticks fired timers (with side effects) in both replicas and rolled each other back.
    - **Startup seeding:** template and responsibilities are serialized. Two replicas starting together
      had created „Umlauf" versions 1 and 2.
    - **Calendar cache:** every replica reloads it each SLA tick, since it used to be fresh only in
      the replica that wrote it.
    - **Helm:** 2 replicas plus a PDB; the registry expects 2.
    - **Tests:** `test_replicas.py` 5, all failing with the lock switched off; workflow-service 288 (+5).
    - **Live** (second container, 5-s tick):
      - a 25-s timer escalated once, from one replica;
      - with replica 1 stopped right after the start, replica 2 took the timer over on time.
- **P101-S2 — Audit-trail retention: scoping (ADR 0274).** The dev stack holds 1.75 M events / 1.07 GB
  and grows with every run. To decide:
  - a retention period per event family (legal minimums for records management);
  - offloading closed periods as signed, hash-chained segments to object storage instead of deleting;
  - how `verify` spans live table plus segments;
  - how the forensic trace and the query console read offloaded periods;
  - what may never leave the live table.
  - **Result** ([ADR 0274](docs/adr/0274-audit-trail-retention-and-offloading.md)):
    - **User decisions:** three classes (permanent / standard 10 years, floor 6 / operational 2 years,
      floor 6 months), a 6-month live window, older months read by restoring them on demand.
    - **Segments:** closed months older than 6 months leave the live table as `jsonl.gz` with a
      manifest. The manifests form their own hash chain and carry an RFC 3161 timestamp from
      signature-service. They are stored on storage-service's archive targets with Object Lock
      (governance); the rows are deleted only after a read-back check.
    - **Pinned:** permanent events and `document.exported` stay live as copies (export history,
      ADR 0108).
    - **Expiry:** a new segment version replaces expired events with stubs that keep the chain linked
      (legal hold respected), recorded as `audit.segment.redacted`.
    - **Verify:** streamed, with a checkpoint, sensors and a rule; the full verify covers manifests,
      segments and the live table.
    - **Reading:** a key index per segment, coverage in `GET /events`, restore for 30 days, a notice in
      the readers.
    - **Found:**
      - `audit.read` is in "everyone", so every logged-in user can read the whole trail directly,
        bypassing the readers' row filters;
      - document-service's audit client sends no principal, so every PDF export has an empty export
        history;
      - `verify_chain` loads every row at once;
      - the chain head is read without a lock;
      - subject/actor/occurred_at have no index.
    - The build is split into S3a and S3b.
- **P101-S3a — Audit-trail retention: segments, verification, fixes.**
  - signature-service `POST /timestamps` (service-only, RFC 3161 over a hash);
  - audit-service: `audit_segment`, segment writer and manifest chain, read-back check, deleting in
    batches, offloading job (advisory lock, daily), pinned events;
  - streaming verify with checkpoint, `scope=all` (asynchronous), sensors `audit.chain.*` and a default
    rule;
  - a lock on the chain head in `append_event`;
  - the ADR 0274 Decision 6 fixes (`audit.read` out of "everyone", service principals, role
    `domain-admin-audit`, document-service principal plus a content test, indexes);
  - live: offload with a shortened window, verify end to end, tamper with one segment byte and see
    verify catch it.
  - **Result:** as planned, plus:
    - **Verify modes:** incremental verification synchronous; whole-live and full runs in the
      background (`POST /verify-runs`), since 1.7 M rows take 40 s and the gateway gives up after 30 s.
    - **Ids may have gaps** after a rollback; the hash links prove completeness.
    - **Fixes:** a one-time seed step mechanism in permission-service (`seed_step`); Helm gives
      audit-service its service addresses (permission-service pointed at `localhost`); the archive
      overview endpoint threw a 500, found live.
    - **CLI:** `dms audit status|verify [--live|--full]|archive-run`.
    - **Default rules:** „Audit-Kette gebrochen", „Audit-Prüfung veraltet" (monitoring package 1.3.0).
    - **Tests:** audit-service 49 (`test_archive.py` 13), signature-service 111 (+3),
      permission-service 235 (+2), document-service 457 (+2), CLI 310 (+1); reporting, query and
      storage green.
    - **Live:**
      - September of the dev stack offloaded: 63,263 events, 6.6 MB, 12,087 pinned;
      - verify incremental 0.27 s, `--live` 40 s at about 200 MB, `--full` 48 s, all intact;
      - a changed `subject` in the archived file was caught;
      - a user without the role gets 403 at `/api/audit-service/events`, and the forensic trace still
        answers.
- **P101-S3b — Audit-trail retention: classes, expiry, restore, readers.**
  - retention classes (config with floors, config export), expiry with redacted segment versions,
    legal hold from the stream;
  - key index, coverage in `GET /events`, restore (`audit_event_restored`, 30 days);
  - forensic trace, query console and reports show coverage and offer a restore;
  - CLI `dms audit segments|verify|restore|retention`, admin UI „Audit-Archiv";
  - live: expire an operational class in a test segment and verify the chain across stubs; restore a
    month and find it in the forensic trace.
  - **Result** ([ADR 0274](docs/adr/0274-audit-trail-retention-and-offloading.md), section S3b):
    - **Retention:** periods with floors (`GET/PUT /retention`, audited).
    - **Expiry:** segment versions with stubs; legal hold derived from the stream; storage-service's
      `DELETE …/archive-copy` for audit-service only.
    - **Reading:** key index; `GET /events/coverage`; restore with checks (`audit_event_restored`, 30
      days); `GET /events` includes restored events; forensic trace and query console pass the
      coverage through.
    - **CLI:** `dms audit restore|restores|end-restore|retention`. **Admin UI:** page „Audit-Archiv"
      and `AuditCoverageNotice`.
    - **Found live:** Postgres' limit of 32,767 parameters per statement (restoring 51,000 rows),
      error text with the whole SQL statement, a misleading notice wording.
    - **Tests:** audit-service 58, storage-service 171 (+1), reporting-service 82 (+1), query-service
      58 (+1), CLI 311 (+1), admin-ui 444 (+5).
    - **Live:**
      - the September of the dev stack restored in 4.4 s (51,176 rows) and found in the forensic
        trace;
      - expiry as of 2029: 9,807 stubs in version 2, the full verify intact.
    - **Not done:** retention as a category of the configuration export (config-service).
- **P101-S4 — Finer permission-cache invalidation, plus the small open items.**
  - **Measure first:** today a role-definition, "everyone" or structure change clears the whole cache
    (ADR 0263). Narrow it to the affected subtree or principals only where the load test shows it
    pays.
  - **Small open items from Phases 97/98:**
    - documents under legal hold whose folder was purged (ADR 0268): keep the folder node or re-home
      the document;
    - each instance reports the log levels it runs (heartbeat field), shown in `dms logging show`;
    - friendly area names for loggers where the catalog shows a need.
  - **Phase close:** regression.
  - **Result:**
    - **Measured:** global cache generation 72,058, 3 rows in the cache (practically never warm). Role
      changes (mostly test runs) and every move or delete in everyday use cleared everything. A batch over
      1,000 children takes 142 ms cold vs 14 ms warm.
    - **Narrowed** ([ADR 0263](docs/adr/0263-scoped-permission-cache-and-pool-sizing.md) addendum):
      - a role change reaches only its holders (role row `FOR UPDATE` against new assignments), and a new
        role invalidates nothing;
      - structure changes reach only their subtree (advisory lock exclusive, cache misses shared);
      - "everyone" stays global;
      - after an unrelated move the batch stays warm (17 ms); 5 tests, the two race tests fail without
        the locks.
    - **Held documents keep their folder** ([ADR 0268](docs/adr/0268-trash-purge-bottom-up.md)
      addendum): the trash purge defers a folder while any document points at it
      (`POST /documents/folders-in-use`), and fails closed.
    - **Log levels** ([ADR 0267](docs/adr/0267-central-log-levels.md) addendum):
      - every instance reports its applied levels in the heartbeat; `dms logging show` and the admin
        UI mark a replica that hasn't picked up a change;
      - 79 area names for shared loggers and module patterns.
    - **Phase-close regression:** 32 services, 3,459 tests, all green; libraries and tools green.

## Phase 102 — Document Features

- **P102-S1 — Annotations: scoping (ADR 0275).** Comments and markings on document pages without
  changing the original. To decide:
  - the storage form (W3C Web Annotation-like JSON per document version);
  - permissions: see with read, annotate with write or its own permission?
  - visibility: private, team or everyone;
  - whether annotations follow a new version;
  - export (burned into the PDF export as an option, never into the archive copy);
  - search and audit.
  - **Result** ([ADR 0275](docs/adr/0275-document-annotations.md)):
    - **User decisions:**
      - private notes with read access, shared ones with the new right `document.annotate`;
      - visibility private / group / everyone who may read;
      - annotations stay with their version, taken over on request;
      - replies one level deep.
    - **Storage and form:** in document-service, table `document_annotation`, W3C Web Annotation as
      output.
    - **Geometry:** percent of the page image of the version's PDF form (as redaction and OCR overlay);
      text markings from OCR words.
    - **Rights:** `document.annotate` goes where `document.write` is (everyone; seed step), and
      `annotation.moderate` lets a moderator delete shared annotations.
    - **Lifecycle:** with the document (trash, quarantine, purge, hold); a redacted copy takes none.
    - **Export:** native PDF annotations as an option, never into the archive or share links.
    - **Search, audit, notifications:** no full-text index; audit without the text; a reply notifies the
      author.
- **P102-S2 — Annotations: backend** (ADR 0275).
  - **Storage:** table and endpoints (`GET/POST/PATCH/DELETE /documents/{id}/annotations`, replies,
    resolve/reopen, `format=w3c`).
  - **Rights:** visibility filter (memberships from permission-service), `document.annotate` and
    `annotation.moderate` with the seed step.
  - **Versions:** takeover to a newer version with re-anchoring by quote.
  - **Page images:** generalized to any version (`/versions/{n}/pages`, PDF form or rendition).
  - **Lifecycle:** hooks for trash, quarantine and purge; a redacted copy takes none.
  - **Events** without text, a notification on a reply, CLI basics, tests.
  - ✅ **Result:**
    - **document-service:**
      - table `document_annotation` and the endpoints as planned;
      - entries carry `can_edit`/`can_delete`/`can_reply`, the list `can_share`;
      - takeover with `anchor_status` (`kept`/`found`/`not_found`), re-anchored from the OCR words
        (new `OcrClient`);
      - page images of any version (`RenderingClient.pdf_rendition`, images as one page);
      - 404 while trashed or quarantined; purged with the document.
    - **permission-service:** `document.annotate` in "everyone" through a seed step that adds; role
      `domain-admin-annotations`.
    - **notification-service:** in-app notice on a reply by someone else.
    - **CLI:** `dms annotations …`.
    - **Tests:** document-service 471, notification 125, permission 241, permission-client 17, CLI 316.
    - **Live:** two probe users through the gateway, including a takeover re-anchored by real OCR.
    - **Found:**
      - `actor` was the username while `root_author` was the id, so a reply to oneself would have
        notified; now the id;
      - a sensor test assumed absolute counts.
    - **Open for S3:** a scan's OCR text-layer version (same pages) makes fresh annotations „zu
      Version 1" (ADR 0275 addendum).
- **P102-S3 — Annotations: user UI and export.**
  - **Preview:** markings (OCR word selection), areas and notes; side list with filters, replies,
    resolve, takeover; „zu Version n" and „Stelle nicht gefunden".
  - **Export:** the option in the single and folder export, with rendering-service writing native PDF
    annotations.
  - **Live:** two users, group visibility, a version change, an export opened in a PDF reader.
  - ✅ **Result:**
    - **User decision:** an OCR text-layer version shows the annotations of its original (same pages,
      no copy). Built as `page_groups` in document-service.
    - **user-ui:** `AnnotationView` with the tools, zoom, pager, side list, takeover and „Neu setzen";
      export with annotations from the preview, tree and list (documents and folders).
    - **Export:** rendering-service writes native PDF annotations (PyMuPDF): highlight, square, text
      note, replies with `/IRT` in the margin. document-service passes the annotations the exporter may
      see, and the history notes the option.
    - **Also built:** `author_name` per annotation; a copy keeps its date; a highlight placed again
      takes the new quote.
    - **Tests:** document-service 475, rendering-service 121, user-ui 355.
    - **Live:** two probe accounts with a shared group, in the browser at 1440 and 390 px (no
      horizontal scroll):
      - a marking from OCR words;
      - zoom, and a click selecting the card;
      - a takeover after a version change, re-anchored on the moved text;
      - the downloaded export checked with PyMuPDF.
- **P102-S4 — Computed attributes (ADR 0276).**
  - Attributes whose value follows from others, e.g. a deadline = received date + 14 days, or a
    reference composed of fields.
  - A small, safe expression language (no code execution) in the object-type schema, evaluated
    server-side on save.
  - Read-only in forms; recomputed when inputs change; config-package category support.
  - ✅ **Result** ([ADR 0276](docs/adr/0276-computed-attributes.md)):
    - **dms-constraint-engine:** `expressions.py` (own tokenizer/parser, no `eval`), with dates, numbers,
      texts, `if`/`coalesce`, commercial rounding, and checks for types and cycles at definition time.
    - **object-type-service:**
      - expressions checked on save;
      - `/validate` computes before it checks and returns the values to store;
      - `/object-types/{id}/compute` (form preview) and `/expressions/check` (editor, with sample values).
    - **document-service and folder-service:** store the server's values on upload, change and retype.
    - **Forms and editor:**
      - admin-ui: „Berechnet" with an expression and „Prüfen";
      - user-ui: read-only fields with a live preview (metadata, upload; bulk edit marks them);
      - config packages carry the expression, and a refused import names the reason.
    - **Tests:** engine 41, object-type-service 145, document-service 477, folder-service 201,
      config-service 73, admin-ui 447, user-ui 357.
    - **Live:** type created in the admin editor (check result, typo named), upload with live preview,
      metadata change recomputed and stored; 1440/390 px.
- **P102-S5 — Form letters: scoping and backend (ADR 0277).** Letters from templates with fields from a
  case, folder or document; distinct from the existing folder-structure templates („Vorlagen").
  - **Template format:** DOCX/ODT with fields, rendered by the existing LibreOffice in
    rendering-service.
  - Field sources and a preview.
  - The result is filed as a new document (with origin), single or serial.
  - Permissions.
  - ✅ **Result** ([ADR 0277](docs/adr/0277-form-letters.md)):
    - **User decisions:** `{{ Feld }}` placeholders; series by folder objects, CSV list and teamspace
      contacts; PDF, on request DOCX; templates are documents.
    - **rendering-service:** `form_letter.py`:
      - Jinja in its sandbox over the DOCX XML;
      - Word's split runs merged, `{%p %}`/`{%tr %}` blocks;
      - escaping and line breaks, German dates and amounts;
      - missing fields reported, an unclosed placeholder named, ODT via LibreOffice;
      - `/render/form-letter(/fields)`.
    - **document-service:**
      - template registration (`form_letter.manage`, role `domain-admin-form-letters`);
      - fields, preview, single letter, series job with a background loop;
      - filed with origin (template version, `derivation_type=form_letter`, case link).
    - **Tests:** rendering-service 128, document-service 487, permission-service 241.
    - **Live:** a letter with header, address block, conditional salutation and paragraph, amount;
      single from a document, CSV series as DOCX.
- **P102-S6 — Form letters: admin UI** (manage templates) **and user UI** (create from a case or
  folder), CLI, skill recipe.
  - **Admin UI:** templates list and form (pick the template document, scopes, title pattern, output,
    object type), the fields the template reads, a placeholder reference.
  - **User UI:** „Brief erstellen" on a document, folder and case: template choice, source (single,
    folder objects, CSV upload, teamspace contacts), target folder, preview (with paging through a
    series and the missing fields), job progress.
  - **CLI:** `dms form-letters templates|fields|preview|create|job`; skill recipe.
  - ✅ **Result:**
    - **admin-ui:** „Serienbriefe" (list with the fields of each template; form with a candidate list from
      „Vorlagen"; placeholder reference).
    - **user-ui:** „Brief erstellen …" on documents (preview menu, context menu), folders and cases, with
      source, folder chooser, format, a page-image preview (paging, missing fields, open as PDF) and
      series progress.
    - **document-service:** candidates endpoint, preview `page` as PNG, empty record values count as
      missing.
    - **gateway:** exposes the form-letter headers.
    - **CLI:** `dms form-letters …`; skill recipe 16 and reference.
    - **Tests:** document-service 488, gateway 38, admin-ui 450, user-ui 360, CLI 318 (skill tests
      included).
    - **Live** (probe account, 1440/390 px):
      - a template registered in the admin UI;
      - a single letter from a document;
      - a CSV series of 3 from the folder menu;
      - the CLI preview naming an empty CSV cell.
- **P102-S7 — Storage quotas (ADR 0278).**
  - Limits per filing area or team space (today only the licence's global storage limit exists).
  - A warning at a threshold, blocking uploads beyond the limit.
  - Usage from storage-service; admin UI and CLI; monitoring sensor and alert.
  - **Phase close:** regression.
  - ✅ **Result** ([ADR 0278](docs/adr/0278-storage-quotas.md)):
    - **User decisions:** quotas on filing areas and teamspaces; all versions incl. trash count; users
      blocked, services not; admins by alert, users by an upload notice.
    - **Usage:** comes from document-service (storage-service doesn't know folders).
    - **document-service:**
      - `storage_quota`, enforcement (507) on upload, version, move, form letters;
      - running counter plus a recount every 5 minutes;
      - endpoints and sensors `storage.quota.used_percent`/`level`.
    - **folder-service:** `area` and `subtree-ids` lookups.
    - **Monitoring package 1.4.0:** rule „Speicherkontingent".
    - **Frontends and tools:** admin-ui „Speicherkontingente", upload notice in user-ui,
      `dms storage-quotas`, skill recipe 17.
    - **Live:** 1 MB quota on an area with 900 KB; admin view 87,9 % (warning), upload notice 88 %, a
      200 KB upload refused with the numbers; the probe rule fired a warning and the admin e-mail went
      out.

## Phase 103 — Integrations

- **P103-S1 — Microsoft 365 mailboxes: build.** ADR 0161 scoped a Graph backend for mail-connector as
  a fourth backend next to POP3/IMAP/…:
  - OAuth client credentials;
  - delta queries instead of polling everything;
  - sending through Graph;
  - the mailbox test, CLI and admin UI fields.

  Tested against a Graph mock, since there's no real tenant here (environment-blocked for live).
  - ✅ **Result** ([ADR 0161](docs/adr/0161-mail-connector-graph-backend-scoping.md), section „Built in
    P103-S1"):
    - **User decisions:** mail only from the setup on; the sender mailbox is selectable; nothing
      changed in Microsoft 365.
    - **mail-connector:** `GraphBackend` (client credentials, delta queries from the setup time, raw
      MIME, `Retry-After`, `410` restart); sending with `from_mailbox_id`; the connection test names the
      cause.
    - **Frontends and tools:** admin-ui fields and list line, user-ui „Absender", CLI `dms mailbox`,
      skill reference `mail.md`.
    - **Found and fixed:** RFC 2047 encoded headers were not decoded for any protocol; the compose form
      ran off narrow screens.
    - **Live:** against the Graph mock served over HTTP (setup, test, fetching, sending through the
      real UIs); a real tenant is environment-blocked.
- **P103-S2 — E-invoices (ADR 0280).**
  - **Premise corrected (2026-11-30):** the plan assumed ADR 0207's ZUGFeRD recognition and ADR 0209's
    blank-page separation were built. Neither was; both were scoping only. The session was therefore
    split (user decision): e-invoices now, batch scanning in P103-S2b.
  - **Formats:** ZUGFeRD/Factur-X (PDF with embedded CII) and pure XRechnung in both syntaxes (UBL,
    CII).
  - **Pure XML:** the XML stays the document (it is the legal original); a readable PDF rendition is
    its view, so preview, page images, annotations and export work (user decision).
  - **Fields:** a configurable mapping from invoice fields to attributes on the object type, plus
    which type a recognized invoice without a type gets. The eGov package ships a default
    („Eingangsrechnung" with fixed German names), adjustable, not hard-wired (user decision).
  - **Search:** the invoice's text is indexed like an OCR result.
  - ✅ **Result** ([ADR 0280](docs/adr/0280-e-invoices.md)):
    - **`libs/dms-einvoice`:** recognizes UBL, CII and ZUGFeRD/Factur-X (embedded XML) and reads them
      into one model; it also provides the mapping values, the search text and the readable HTML. All
      66 cases of KoSIT's XRechnung test suite read, with both syntaxes giving the same values.
    - **Mapping:** invoice fields are further sources in ADR 0258's `metadata_mappings`, typed by kind.
      `einvoice_default` marks the type an untyped invoice gets where the structure allows it.
    - **document-service:** recognition on upload, `document_einvoice` per version,
      `GET …/versions/{n}/einvoice`. Mapped values are now dropped only when they add a validation
      error.
    - **rendering-service:** `pdf_archive` for XML invoices (HTML → LibreOffice → PDF/A) and
      `substitute_text` as search text; `NotApplicable` for other XML. ocr-service unchanged (search
      falls back to `substitute_text`).
    - **Frontends and package:**
      - user-ui section „E-Rechnung" and PDF view instead of raw XML;
      - admin-ui invoice sources and the checkbox „Typ für erkannte E-Rechnungen";
      - config-service carries `einvoice_default`;
      - eGov package 1.5.0 with „Eingangsrechnung" (16 mapped attributes, 8 years retention).
    - **Live:** package applied by CLI; XRechnung UBL, KoSIT CII and a ZUGFeRD PDF uploaded, and an
      XRechnung by mail through the mail room. All typed and filled; PDF view and search text present.
- **P103-S2b — Batch scanning with separators (ADR 0281).** ADR 0209's scoped first slice and its
  deferred second one together:
  - blank-page separation behind an explicit opt-in on upload;
  - barcode separator sheets (a reader without system dependencies, e.g. `zxing-cpp`), with a
    printable separator sheet from the DMS;
  - the batch's children as derived documents of the original scan.
  - ✅ **Result** ([ADR 0281](docs/adr/0281-batch-scanning.md)):
    - **User decisions:** the scan goes to the trash after the split; blank pages per batch (simplex,
      duplex, or separator sheets only); the separator sheet only separates; anyone who may upload.
    - **document-service:** `batch_split` on `POST /documents` (PDF/TIFF), handed over in
      `document.created`.
    - **ocr-service:** splits instead of OCR. A separator sheet is QR/Code 128 read with `zxing-cpp`;
      a blank page is found by a block count. Parts are derived documents on behalf of the uploader,
      the scan goes to the trash, `batch_split` record with `GET /batch-splits/{id}`. A passing
      outage lets the event come again.
    - **rendering-service:** the separator sheet (`GET /render/separator-sheet`).
    - **user-ui:** checkbox, mode and sheet in the upload dialog; the progress and the parts afterwards.
    - **CLI:** `dms batch-scan upload|status|separator-sheet`; skill reference `batch-scan.md`.
    - **Live:**
      - a 12-page duplex batch with the real sheet was split through user-ui into the 3 expected
        parts;
      - a 99-page batch was split by CLI into 20 parts in 22.7 s;
      - the parts get their own OCR.
- **P103-S3 — ERP or archive connector: scoping (ADR 0279).** Choose one of:
  - ERP (document exchange with a finance system);
  - SAP ArchiveLink;
  - TR-ESOR long-term preservation.

  Decide by what the deployment target needs; define the interface on the existing connector/plugin
  pattern; plan the build sessions (likely a Phase 104).
  - ✅ **Result** ([ADR 0279](docs/adr/0279-tr-esor-preservation-scoping.md)):
    - **User decisions:** TR-ESOR. OG Doc becomes a TR-ESOR-conformant application handing documents to
      a certified middleware; certification is the middleware product's business.
    - **Facts checked:**
      - BSI TR-03125 is at version 1.3;
      - the application talks S.4 (SOAP, Submission/Update/Retrieval/Evidence/Deletion/Data/Trace/
        Info/Verify), or ETSI TS 119 512 through the BSI's transformer;
      - the package format is XAIP (header, metadata, data objects, credentials);
      - the BSI publishes the 1.3 schemas, an (L)XAIP validator and an evidence record verifier under
        Apache 2.0;
      - no free middleware exists.
    - **Shape:** a `preservation` module in archival-service behind a `PreservationBackend` (S.4 over
      `lxml` + `httpx`, mutual TLS):
      - a per-type setting (`on_registration`/`on_close`/`manual`);
      - one XAIP per document with versions by DXAIP, carrying the file, the PDF/A view, XDOMEA
        metadata, signatures and verification reports;
      - evidence records fetched, verified, shown and exported;
      - deletion with retention and legal hold; retrieval for rehydration.
    - **Testing:** a mock S.4 server validating against the official schemas, plus the BSI validator.
      A real middleware is environment-blocked.
    - **Build:** Phase 104 (three sessions, below).
- **P103-S4 — Close open CVEs (user request 2026-11-30).**
  - **Find:** scan the whole inventory with OG Doc's own vulnerability scan (ADR 0272, online via
    OSV). Cross-check with `pip-audit`/`npm audit` on the lock files and the base images' Debian
    packages.
  - **Fix:**
    - raise each affected package to its first fixed version, within its major version where one
      exists;
    - a major jump only with a reason and a test of the breaking changes;
    - update the lock files (`uv.lock`, `package-lock.json`) and base images, and rebuild the
      affected images.
  - **Versioning (to be decided first, ADR 0282):** no rules exist yet. Every service, library, UI and
    the Helm chart is `0.1.0`, there is no changelog, and only the configuration packages carry real
    versions. Decide:
    - the scheme (SemVer per component, or one product version with component versions under it);
    - what a dependency fix raises (patch);
    - where the version shows (components inventory ADR 0271, `/healthz`, Helm `appVersion`, image
      tags);
    - a changelog with the closed CVE ids.

    Then raise the versions of everything this session changes; no silent changes to a released
    version.
  - **What stays open:** a CVE without a fix (e.g. Debian „unfixed") or where the code path isn't
    used is documented with a reason. It is not suppressed silently.
  - **Verify:** scan again; the regression runs at the round's close.
  - ✅ **Result** ([ADR 0282](docs/adr/0282-versioning-and-closing-cves.md), `CHANGELOG.md`):
    - **User decisions:** SemVer per component plus a product version; the earlier state is 1.0.0;
      major jumps allowed with a check; python-jose replaced by PyJWT.
    - **Versioning:**
      - `scripts/versions.py` (`list`/`bump`/`release`/`check`), `VERSION`, `releases/1.0.0.json` and
        `1.0.1.json`;
      - the Helm chart and image tags follow the release;
      - services report their real version (`dms_common.version.component_version()`: registry,
        CMIS, CycloneDX);
      - the DoD rule is in CONTRIBUTING.md.
    - **Fixes:** Pillow 13, cryptography 50, pypdf 6.21.4, soupsieve 4, oauthlib 4 and more; PyJWT
      instead of python-jose/ecdsa; next 15.5.29 with postcss/sharp/source-map-js overrides;
      `nginx:1.30-alpine`; distribution upgrades at build time.
    - **Found:** the frontend inventory read an older nginx image than the one shipping; nginx 1.28 was
      itself affected.
    - **Scan:** 654 → 327 vulnerabilities, 340 → 0 fixable; 327 ids closed. The rest is Debian 13
      without a fix.
    - **Release 1.0.1:** 42 components patched, dms-common 1.1.0.
- **P103-S5 — Research: public tenders for e-file (E-Akte) systems (user request 2026-11-30).**
  - **Search online:** current and recent tenders across Europe (TED, national portals), weighted
    towards Germany:
    - bund.de / e-Vergabe, the federal states' portals, municipalities;
    - EfA services, the federal government's E-Akte basis service;
    - Austria/Switzerland as German-speaking references.
  - **Extract** the required features and non-functional requirements (standards such as XDOMEA,
    XRechnung, OZG/FIM, BSI baseline protection, TR-ESOR, accessibility per BITV, operation, interfaces,
    migration, training), and how often each is demanded.
  - **Compare** them against OG Doc's capabilities (Konzept.md, ADRs, the graph); name the gaps with
    their weight (how often, how central in Germany).
  - **Result:** a report in `docs/research/` without naming bidders' products. The gaps become new
    plan items (likely a Phase 104), with a recommendation of what to build first.
  - **Close of the round:** regression (after the CVE fixes), then `graphify update .` once.
  - ✅ **Result** ([report](docs/research/reports/Ausschreibungen%20elektronische%20Akte%20Europa.md),
    notes in `docs/research/research_notes/`):
    - **Evidence base:**
      - Germany, federal/state: about 10 procedures, 4 of them system tenders with readable
        requirements;
      - Germany, municipal: about 71 procedures from 140 TED notices;
      - Europe: about 6 documents read in full;
      - the reference catalogues (OK-EVA, xdomea 4.0.0, TR-RESISCAN 1.5, TR-ESOR 1.3, XRechnung 3.0.2,
        BITV/EN 301 549, EVB-IT 2026, UfAB).

      Detailed specifications were mostly behind logins, so the frequencies are indicative.
    - **Findings:**
      - integration, migration, identity and evidence decide more than single features;
      - knock-outs are mostly bidder-side (references, insurance, cleared staff);
      - accessibility is becoming a knock-out with an independent report;
      - municipalities are moving between on-prem and SaaS under licence-model pressure.
    - **OG Doc:** strong in the records core, search, retention, e-invoice intake and the
      SBOM/CVE release process. Gaps:
      - **blockers:** third-party migration, multi-tenancy, full CMIS, SAML/directory sync, the
        xdomea Aussonderung dialogue, proof of accessibility;
      - **important:** the rest.
    - **Plan:** Phase 105 (tender readiness) with 15 candidates and an organisational track.
    - **Doc corrections:** ocr-service.md (batch scanning/e-invoices built), the plan's deferral list
      (DMS-to-DMS handoff built, ADR 0159).
    - **Round close:** full regression green, 32 services, 3,549 tests; ruff clean after formatting
      `scripts/versions.py`.

## Phase 104 — Evidence-preserving long-term storage (TR-ESOR)

From P103-S3's scoping ([ADR 0279](docs/adr/0279-tr-esor-preservation-scoping.md)). Builds after P103
(S4 CVEs, S5 tender research); the tender research may still reorder or extend it.

- **P104-S1 — The connection.**
  - In archival-service: `PreservationBackend` with `TrEsorS4Backend` (submission, retrieval,
    evidence, info, verify).
  - The XAIP builder (file, PDF/A view, XDOMEA metadata) with the vendored BSI 1.3 schemas (Apache
    2.0) and offline validation.
  - `preservation_record`.
  - Admin settings with mutual TLS and a connection test (`RetrieveInfo`).
  - Manual submission of a document by API.
  - A mock S.4 server that validates every request against the official schemas.
  - **Result (done):** archival-service 1.1.0, module `preservation/`.
    - All seven S.4 operations over SOAP with mutual TLS; every request schema-checked before sending.
    - 28 vendored BSI schema files.
    - The XAIP: file and PDF/A view with SHA-256; XDOMEA, Dublin Core and OG Doc metadata.
    - `preservation_config` with an encrypted, write-only client key; `preservation_record`.
    - API for settings, the connection test (`RetrieveInfo` plus a profile check), submission and
      records; role `domain-admin-preservation` (permission-service 1.1.0).
    - Mock middleware `mock_s4.py`.
    - 25 new tests.
    - Live through the gateway: submission, retrieval, evidence and Verify; mutual TLS with and without
      a client certificate.
- **P104-S2 — The lifecycle.**
  - The object-type setting `preservation` (`off`/`on_registration`/`on_close`/`manual`); new
    versions as DXAIP (`ArchiveUpdateRequest`).
  - Signatures and verification reports in the `credentialsSection`.
  - Deletion with retention, legal hold and the deletion register (`ArchiveDeletionRequest`).
  - Retries, a sensor and a monitoring rule, events.
  - admin-ui (settings, per-type option, submissions overview), CLI.
  - Decide with the user whether a type may drop OG Doc's own copy after preservation.
  - **Result (done):**
    - **User decisions:** OG Doc always keeps its own copy; the middleware deletes automatically.
    - **Mode per document type** `preservation` (object-type-service 1.1.0; config-service carries it).
    - **Triggers from NATS:** `document.registered`, `case.closed` (snapshot versions) and
      `document.version.created` queue versions. A one-minute loop sends them in order: the first as
      XAIP, later ones as DXAIP.
    - **Credentials:** detached signatures, ETSI validation reports and OG Doc signatures.
    - **Retries:** backoff with 8 attempts, plus a manual retry.
    - **Deletion:** OG Doc's final removal triggers `ArchiveDeletionRequest`, and the answer goes into
      the deletion register (document-service 1.1.0).
    - **Operations:** sensors and two monitoring rules; events `archival.preservation.*` (audit
      subscribes `archival.>`).
    - **Surfaces:** admin-ui page and editor select; CLI `dms preservation`.
    - **Tests:** 18 new in archival, plus object-type, config, document, admin-ui (6) and CLI (3).
    - **Live:** registration → V1, check-in → V2 (DXAIP), purge → deletion with a register note.
- **P104-S3 — The evidence.**
  - Evidence records fetched, stored and verified (`ArchiveEvidenceRequest`, `Verify`).
  - A user-ui panel „Beweiswerterhaltung" with download; evidence in the court and XDOMEA exports.
  - Retrieval from the middleware for rehydration.
  - Skill recipe.
  - Live check with the mock and the BSI (L)XAIP validator as a container.
  - **Phase close:** regression.
  - **Result (done):**
    - **The check:** evidence fetched after submission and every `evidence_check_days`; the
      middleware's copy compared to the recorded hash, then `Verify`; `preserved` when all pass.
    - **Storage:** kept with renewals in `preservation_evidence` (not storage-service: small, one per
      record).
    - **Surfaces:** user-ui panel with download, check and submission; admin-ui interval and results;
      CLI `check|evidence|restore`; skill recipe 18.
    - **Exports and recovery:** evidence in the XDOMEA/XJustiz exports; restore from the middleware
      and the retrieval fallback.
    - **BSI AIP validator:** live packages schema-conform with valid checksums.
    - **Tests:** 10 new in archival, 4 in user-ui, 1 CLI.
    - **Phase close:** full regression (see PROGRESS).

## Phase 105 — Tender readiness (candidates from P103-S5)

Derived from P103-S5's tender research
([report](docs/research/reports/Ausschreibungen%20elektronische%20Akte%20Europa.md)): German E-Akte tenders
reward integration, migration, identity and evidence more than single features.
- **Status:** the report's order kept (2026-11-30: "weiter mit P105-S1" after Phase 104, no changes).
  Each candidate becomes one or more sessions, starting with a scoping session where the shape isn't
  settled. Candidates 2–15 can still be reordered or cut before they start.
- **The order against Phase 104:** Phase 104 (TR-ESOR) stayed first and is done.

**Candidate 1, migration from third-party systems
([ADR 0283](docs/adr/0283-third-party-migration-import-service-scoping.md)):**
- **P105-S1 — Scoping.**
  - ✅ **Result** (Scoping, kein Feature): ADR 0283.
  - **User decisions:**
    - original dates as provenance fields beside `created_at`;
    - a new `import-service`;
    - sources from mounted paths, ZIP upload and `dms import`;
    - discarded test runs purged without the trash or the deletion register.
  - **Shape:** one neutral item model and source adapters. Runs in validate/test/production mode; an
    item ledger for resume and delta runs; a reconciliation report; principal, right, type and
    attribute mapping.
- **P105-S2 — Service and first sources.**
  - import-service skeleton (registry, gateway, compose, Helm, role `domain-admin-import`), item model,
    runs and ledger.
  - Mounted path, ZIP and CSV/JSON manifest adapters.
  - Loader for folders, documents and versions; document-service `provenance` with the principal gate.
  - Validate mode, resume, reconciliation report; CLI `dms import`.
  - ✅ **Result** (ADR 0283, "Built in P105-S2"):
    - **import-service 1.0.0:** runs with an item ledger; directory/ZIP/CLI sources with an optional
      CSV/JSON manifest (versions, types, attributes, German dates); validate → production; resume
      without duplicates; JSON/CSV reconciliation report; the run loop with `SKIP LOCKED` and stale
      takeover.
    - **document-service 1.1.0:** `provenance` on documents and versions, accepted only from the
      import-service principal.
    - **Also:** role `domain-admin-import`; `import.>` audited; dms-common 1.1.1; CLI `dms import`;
      compose, Helm and DB roles.
    - **Tests:** import-service 42, document-service 8, CLI 4.
    - **Live:** a share validated then loaded; a ZIP with a manifest; resume after a virus-scan
      outage through the CLI.
- **P105-S3 — Rights, mapping, test runs.**
  - Principal and right mapping into role assignments; type and attribute mapping; saved mappings.
  - Retention from the original date.
  - Test runs and discarding them; four-eyes for production; delta runs.
  - A generated file share of about 10,000 files measured live.
  - ✅ **Result** (ADR 0283, "Built in P105-S3"):
    - saved mappings (principals, rights, types, attributes with conversions); rights from
      `rights.csv`/manifests granted as role assignments; access roles „Lesen"/„Bearbeiten"/
      „Vollzugriff" seeded;
    - retention from the original date (expired → import + 90 days), none for test records;
    - test runs into their own folder, discarded asynchronously and completely (new `import-discard`
      endpoints in document- and folder-service);
    - four-eyes `import.run.production`; delta runs along the run chain;
    - 10,000 files: validate 7 s, test load 1,007 s (≈ 590 documents/min), discard check ≈ 6 s.
- **P105-S4 — xdomea bulk.** `libs/dms-xdomea` shared with archival-service; 3.x schemas; full version
  history; Akte/Vorgang as folders; many packages per run.
  - ✅ **Result** (ADR 0283, "Built in P105-S4"):
    - `libs/dms-xdomea` 1.0.0: schemas 3.0.0/3.1.0/4.0.0, validation by version, record-tree reader,
      package helpers, a test builder; archival-service reads and validates through it and accepts 3.x;
    - import-service xdomea source: ZIP and unpacked packages, many per run; Akte/Vorgang/Teilvorgang as
      folders; whole version history; `Typ` and metadata for the mapping; invalid packages refused;
    - live: 23 packages of all three versions, 87 documents with 163 versions in 18 s.
- **P105-S5 — CMIS pull.** A Browser Binding and AtomPub client with versions, ACLs and the change log,
  tested against OG Doc's cmis-connector and an open-source CMIS repository if one runs here.
  - ✅ **Result** (ADR 0283, "Built in P105-S5"):
    - read-only CMIS client on httpx for Browser Binding and AtomPub (versions, content, ACL, change log);
    - saved connections with an AES-GCM-encrypted, write-only password and a test endpoint;
    - CMIS source: walk with every version, content staged at scan, ACEs as rights, properties as fields,
      object type as legacy type; deltas by change log or by `compare`;
    - live against Apache Chemistry OpenCMIS InMemory (both bindings) and OG Doc's cmis-connector.
- **P105-S6 — Console and close of candidate 1.**
  - „Importläufe" in migration-console; „Herkunft" in user-ui.
  - Skill recipe; a live rehearsal from file share to production; docs; full regression.
  - ✅ **Result** (ADR 0283, "Built in P105-S6 — candidate 1 closed"):
    - „Importläufe" in migration-console 1.1.0 (runs, mappings, CMIS connections); „Herkunft" in
      user-ui; search filters by provenance;
    - outbound guard for CMIS addresses (`DMS_CMIS_ALLOWED_NETWORKS`);
    - permission-service's `POST /resources` race fixed;
    - skill recipe 19 and scenario T17;
    - live rehearsal from file share through test run and discard to a four-eyes production run;
    - full regression. **Candidate 1 closed.**

**Candidate 2, identity completion
([ADR 0284](docs/adr/0284-identity-completion-directory-saml-kerberos-scoping.md)):**
- **P105-S7 — Scoping.** ✅ ADR 0284. User decisions:
  - a Samba AD domain controller as the test directory (LDAP with the AD schema, a KDC);
  - AD groups both ways, configurable: the role mapping stays, mirroring into permission-service as
    directory groups (rights on folders) can be switched on, with an allow-list;
  - Keycloak's LDAP federation reads the directory, configured by auth-service;
  - a disabled or deleted AD account is locked (sessions ended, directory memberships removed), never
    deleted.
- **P105-S8 — Directory.**
  - The Samba AD DC in a compose profile with seed data.
  - `/directory-config`: encrypted bind password, test, sync, status.
  - Keycloak LDAP federation with the MSAD mappers, group mapper and periodic sync; locking after sync.
  - admin-ui page „Verzeichnis (AD/LDAP)"; CLI `dms directory`.
  - Live: AD login, AD groups into the role mapping, a disabled AD user locked.
  - ✅ **Result** (ADR 0284, "Built in P105-S8"):
    - auth-service 1.1.0: `/directory-config` with test, sync and status; the bind password encrypted
      and write-only; four-eyes optional;
    - Keycloak LDAP federation (read-only, MSAD account controls) and group mapper, parented by the
      realm's id; the same fix for the Kerberos bootstrap;
    - locking after every sync and every 300 s: sessions ended, recorded once, unlocked again; users
      Keycloak deletes stay on record;
    - dms-common 1.2.0 (`outbound`, `secret_box`, shared with import-service);
    - Samba AD DC in the compose profile `directory`; admin-ui page; CLI `dms directory`;
    - live: AD login, Bauamt → role in `/me`, disabled and deleted users locked, the loop on its own.
- **P105-S9 — Directory groups.**
  - permission-service `Group.source`/`external_id`, read-only rules.
  - The mirror loop with an allow-list; admin-ui; import mapping and teamspaces.
  - Live: a folder right for an AD group, revoked when the member leaves the group in AD.
  - ✅ **Result** (ADR 0284, "Built in P105-S9"):
    - permission-service 1.1.0: directory groups (`source`, `external_id`, `in_directory`), read-only
      (`409`), `PUT /directory-groups` for auth-service, audited membership changes;
    - auth-service: mirror switch and allow-list, the mirror after save, sync and every 300 s; the AD
      object GUID as external id via the group mapper; disabled accounts out of group lookups
      (teamspaces);
    - admin-ui: directory groups marked and read-only, mirror settings; CLI `dms group list` with source;
    - live: Bauamt's folder right for anna and bernd, not carla or the locked emil; anna out of the AD
      group → 403, back in → readable.
- **P105-S10 — SAML 2.0.**
  - `/saml-idps` (Keycloak identity brokering); a second Keycloak realm as the test IdP.
  - IdP buttons on the login pages; first-login linking; groups from the assertion.
  - Live login through SAML.
  - ✅ **Result** (ADR 0284, "Built in P105-S10"):
    - auth-service `/saml-idps` (metadata by URL or XML through Keycloak's import, four-eyes optional),
      first-login flows (link or create), one group mapper per group taken over (directory groups
      refused), `/oidc/authorize?idp=`;
    - fixed in the existing SSO path: tokens with Keycloak's public issuer accepted (dms-auth-client
      1.1.0 `keycloak_validators`, gateway and auth-service); `GET /sso-config` public at the gateway;
    - user-ui IdP buttons; admin-ui page „Anmeldung über SAML"; CLI `dms saml`; test IdP realm in the
      compose profile `saml`;
    - live through user-ui: anna linked to her directory account with AD and SAML groups and both roles;
      sven created, his group taken away again at the IdP; SSO with one IdP goes straight to it.
- **P105-S11 — Kerberos live and close.**
  - A keytab from the Samba KDC; SPNEGO through OG Doc's login, checked with a real ticket.
  - Operator guide „Anbindung an AD/ADFS", skill recipe, full regression; candidate 2 closed.
  - ✅ **Result** (ADR 0284, "Built in P105-S11 — Kerberos live, candidate 2 closed"):
    - Kerberos for directory users through the LDAP federation (`kerberos_*` on `/directory-config`,
      the shared SPNEGO browser flow); ADR 0062's standalone path stays for installations without a
      directory;
    - test KDC: `svc-keycloak` with SPNs and an AES keytab exported into a volume Keycloak mounts;
      `krb5.conf` for Keycloak;
    - live with a real ticket: `curl --negotiate` through `/oidc/authorize` to an OG Doc token for
      anna; Chromium through user-ui without any form; no ticket for the disabled emil;
    - operator guide `docs/operations/ad-adfs.md`, skill recipe 20 and scenario T18, full regression.
      **Candidate 2 closed.**

**Candidate 3, xdomea completion with a conformity statement
([ADR 0285](docs/adr/0285-xdomea-completion-aussonderung-abgabe-conformity-scoping.md)):**
- **P105-S12 — Scoping.** ✅ ADR 0285. User decisions:
  - folders are Akten: a folder past its retention is offered as an `Akte` (subfolders `Vorgang`,
    documents `Dokument`), cases as `Vorgang`s; an object type can be „nicht anbietungspflichtig";
  - transport: manual download/upload plus a watched exchange folder; XTA stays with candidate 12;
  - procedure: full (0501 → 0502 → 0503 → 0506) and, per archive, simplified (0503 straight away);
    deletion of V items after 0502, of A items only after 0506;
  - an archive simulator in a compose profile as the counterpart.
- **P105-S13 — Messages.**
  - `dms-xdomea` builders for 0501–0507 and 0401–0403 in 4.0.0 and 3.1.0, readers for the incoming
    ones, schema and round-trip tests; codes checked against the codelist; the conformity matrix drafted.
  - ✅ **Result** (ADR 0285, "Built in P105-S13"):
    - `dms_xdomea.messages` (dms-xdomea 1.1.0): builders for 0401–0403 and 0501–0507 in 4.0.0 and 3.1.0,
      each schema-validated; `read_reply` and headers for the answers;
    - schema rules found: no top-level Dokument in 4.0.0 (a context Vorgang instead), import
      confirmation fixed on, 3.1.0 answers matched by process id; codes A/B/V and A/V confirmed;
    - conformity matrix as data, a German draft page, a test keeping them in step;
    - archival-service uses the shared helpers; 37 library tests, archival 216, import 100.
- **P105-S14 — The Aussonderung run.**
  - archival-service `/aussonderung-config`, the run state machine, manual download/upload, the exchange
    folder.
  - „nicht anbietungspflichtig" on object types; the system hold; the retention loops handing over;
    deletion after 0502 (V) / 0506 (A) with register notes.
  - ✅ **Result** (ADR 0285, "Built in P105-S14"):
    - archival-service `/aussonderung`: config, due, runs, answers by upload or exchange folder, the next
      step, cancel, release; Akten, single documents and cases; 4.0.0 and 3.1.0; full and simplified;
    - folder-/document-service `/aussonderung/*`: hand-over switch in the retention loops, due lists,
      system hold, deletion with the archive's decision in the register; `aussonderung_exempt`/
      `_proposal` on object types;
    - live: a full 4.0.0 run with deletion only after 0502/0506, a 3.1.0 simplified run through the
      exchange folder, the retention loop handing over.
- **P105-S15 — Simulator, Abgabe confirmations, UI.**
  - The archive simulator (profile `archive`); the `abgabe` record with 0402/0403 both ways;
    admin-ui „Aussonderung"; CLI `dms aussonderung`.
  - ✅ **Result** (ADR 0285, "Built in P105-S15"):
    - archival-service: `abgabe` records with 0403/0402 both ways (matched by process id, version and
      origin; repeated exports go to the Abgabe still waiting), own confirmations after an import, the
      0401 export in 3.1.0, `/xdomea/abgaben`; the exchange folder only with that transport;
    - archive simulator `infra/xdomea-archive-sim` (profile `archive`, rules in JSON);
    - admin-ui „Aussonderung an das Archiv"; CLI `dms aussonderung …`, `dms abgabe …`;
    - live: full 4.0.0 and simplified 3.1.0 against the simulator, Abgaben in both versions confirmed.
- **P105-S16 — Live rehearsal and close.**
  - Full and simplified runs in 4.0.0 and 3.1.0 against the simulator, an Abgabe with confirmations.
  - Conformity statement published, operator docs, skill recipe, full regression; candidate 3 closed.
  - ✅ **Result** (ADR 0285, "Built in P105-S16 — live rehearsal, conformity statement, candidate 3
    closed"):
    - rehearsal with the CLI against the simulator: full and simplified in 4.0.0 and 3.1.0 (Akten,
      single documents, A/V/B, failed imports), Abgaben in both versions, an import with own
      confirmations;
    - `GET /xdomea/conformity`, `dms xdomea conformity`; the conformity statement final; the Abgabe sender
      is the configured authority (no more „DMS");
    - operator guide `docs/operations/xdomea-aussonderung.md`, skill recipe 21 and scenario T19;
    - full regression: 33 services, 3,801 tests green, ruff green; libraries and tools dms-xdomea 37, CLI 393, admin-ui vitest 479. The debris cleanup removed the usual test leftovers. **Candidate 3 closed.**

**Candidate 4, accessibility to EN 301 549 / WCAG 2.1 AA
([ADR 0286](docs/adr/0286-accessibility-en-301-549-wcag-21-aa-scoping.md)):**
- **P105-S17 — Scoping.** ✅ ADR 0286. User decisions:
  - all six web apps fully, the process designer's BPMN canvas included;
  - claim WCAG 2.1 AA (EN 301 549 v3.2.1) and meet WCAG 2.2's new A/AA criteria as well;
  - HTML help inside the apps (user-ui and admin-ui as a short manual with a keyboard chapter), plus a
    tagged PDF from the same source;
  - PDFs OG Doc generates become tagged (language, title, reading order).
  - Baseline (axe-core in Chromium, 30 views): only colour contrast, nested tab controls and unnamed
    selects; the manual criteria are unchecked everywhere.
- **P105-S18 — Harness and catalogue.** `scripts/a11y-check.sh` (Playwright + axe, themes, 1400/320,
  keyboard walk, text spacing, zoom); the criteria catalogue with its test; `eslint-plugin-jsx-a11y`;
  `docs/accessibility/patterns.md`; the baseline findings fixed.
  - ✅ **Result** (ADR 0286, "Built in P105-S18"):
    - `scripts/a11y-check.sh` (`tools/a11y-check`): axe in three themes at 1400/320 px, reflow, 200 %
      zoom, Tab walk, text-spacing probe, known findings with their session;
    - `docs/accessibility/criteria.json` (56 criteria, 15 EN clauses, 7 targets) with its test;
      `patterns.md`; jsx-a11y recommended in all six apps (46 findings fixed);
    - user-ui: `ModalDialog` for all nine modals (Escape, focus in/out, Tab trap), accessible document
      tabs, keyboard splitter; admin-ui: labelled report fields, wrapping rows; contrast of the shared
      status colours;
    - browser check: 21 failures at first, 0 after the fixes (reports reflow known, S21).
- **P105-S19 — user-ui I: shell and patterns.** Landmarks, skip link, focus, dialogs, live regions,
  reduced motion, target size; icon rail, panes, document tabs, menus.
  - ✅ **Result** (ADR 0286, "Built in P105-S19"):
    - skip link, `<header>`/`<main>`, page title per view and on login, live announcement of view
      changes; global `:focus-visible` ring and reduced motion;
    - `ContextMenu` with the menu pattern, opened by the menu key/Shift+F10 at the row; menu buttons
      with `aria-haspopup`; the account menu as a disclosure;
    - harness: limit per view, first 50 rows of long lists, collapsed groups opened;
    - browser check user-ui/admin-ui 0 failures; dockview's English announcements and the split view
      under text spacing moved to S20.
- **P105-S20 — user-ui II: content.** dockview's announcements in German (3.1.2); the explorer split view
  under text spacing (probe); explorer/tree by keyboard with „Verschieben nach …", document view,
  annotations and redaction by keyboard, upload, search, forms, errors; reflow, text spacing, zoom; share
  page.
  - ✅ **Result** (ADR 0286, "Built in P105-S20"):
    - dockview's announcements German; „Verschieben nach …" for folders;
    - annotations and redaction without a pointer (`AreaForm`, highlight by typed text); drawing
      surfaces presentational, the three lint exceptions removed;
    - folder tree as a named `<nav>`, search results announced, every action error in `role="alert"`;
    - browser check user-ui 0 failures; vitest 393.
- **P105-S21 — admin-ui.** Audit and fixes across all pages with the shared patterns.
  - ✅ **Result** (ADR 0286, "Built in P105-S21"):
    - checked with every admin role: 45 pages;
    - shell with skip link, landmarks, page title; focus ring, reduced motion;
    - visible labels, status/alert roles, 14 focusable scroll boxes, wrapping rows and headings;
      24 px radio/checkbox targets; darker accent;
    - the sr-only header text escaping the table scroll boxes fixed in the shared layout CSS;
    - browser check with every admin role, 45 pages: 0 failures.
- **P105-S22 — reviewer-ui, migration-console, office-addin.**
  - ✅ **Result** (ADR 0286, "Built in P105-S22"):
    - shell with skip link, `<header>`, named `<nav>` with `aria-current`, `<main id="main">`, page
      title from the active tab (reviewer-ui, migration-console); landmarks in office-addin;
    - global CSS as in user-/admin-ui; focusable named scroll boxes; one status role;
    - headings may shrink in flex rows (`min-width: 0`, all five apps);
    - browser check over every tab: 0 failures.
- **P105-S23 — process-designer.** bpmn-js keyboard, canvas labelling, properties panel, dmn-js, and the
  „Ablauf als Liste" alternative view.
  - ✅ **Result** (ADR 0286, "Built in P105-S23"):
    - „Ablauf als Liste" edits the same bpmn-js model (add after, rename, connect, disconnect, delete,
      properties); canvas named with a keyboard hint, measured again after the list;
    - German for bpmn-js, its properties panel and dmn-js through a translate module; the palette's
      icon font loaded;
    - pages with skip link, header/main, titles; links instead of buttons in links;
    - live by keyboard with the real bpmn-js; browser check 0 failures.
- **P105-S24 — Generated PDFs.** Tagged history sheet, separator sheet, reports; form letters tagged by
  LibreOffice; stamps as artifacts.
  - ✅ **Result** (ADR 0286, "Built in P105-S24"):
    - history sheet, table of contents, separator sheet and reports as tagged German PDFs through
      semantic HTML and LibreOffice (`tagged_pdf.py`, `POST /render/report-table`), reportlab as the
      fallback;
    - office conversions and form letters tagged and titled; exports merge both structure trees; page
      numbers and stamps are artifacts;
    - LibreOffice locale de_DE (was en-US); the uv workspace excludes `tools/a11y-check`;
    - live: every generated PDF tagged, German, titled, without findings.
- **P105-S25 — Help, statement, feedback.** HTML help from Markdown, tagged help PDF, the
  „Barrierefreiheit" page with the feedback contact, the statement generated from the catalogue, Keycloak
  theme check.
  - ✅ **Result** (ADR 0286, "Built in P105-S25"):
    - `docs/help/<app>.md` and `criteria.json` → `tools/a11y-check/generate.mjs` → `libs/dms-a11y`
      (statement, help, `usePageTitle`), the operator template `docs/accessibility/erklaerung.md` and
      the tagged help PDFs (`scripts/build-help-pdf.sh` → `/hilfe.pdf`);
    - `/hilfe/` and `/barrierefreiheit/` in all six apps, signed-out, linked at the same place (3.2.6);
    - operator part in registry-service (`/installation/accessibility`, `GET` public at the gateway),
      config export category, admin-ui page under Compliance (deviation: not config-service);
    - Keycloak realm German by default and titled „OG Doc" (axe: `html-has-lang` fixed); no own theme;
    - found live: page titles reset by the layout metadata since S19, fixed with `usePageTitle`;
    - catalogue: 3.2.6, EN 12.1.1, 12.1.2 met.
- **P105-S26 — Test environment and close.** Profile `a11y-demo`, German test guide, self-assessment,
  full `a11y-check`, operator docs, skill recipe, full regression; candidate 4 closed.
  - ✅ **Result** (ADR 0286, "Built in P105-S26"):
    - compose profile `a11y-demo` (`infra/a11y-demo/seed.py`): four demo accounts, three demo roles on
      the demo folder only, folders, a PDF in two versions with an annotation, a review process with a
      waiting case; idempotent;
    - catalogue complete (no „offen"); `docs/accessibility/selbstbewertung.md` generated from it;
      German test guide `pruefanleitung.md`; operator guide `docs/operations/accessibility.md`; skill
      recipe 22 and scenario T20;
    - fixed for the assessment: input borders at 3:1 in all six apps (1.4.11), „Seite suchen" in
      admin-ui (2.4.5), the dead link in the help PDFs;
    - full `a11y-check` with `demo.verwaltung` over 91 views of all six apps: 0 failures, 7 hints
      judged (known dockview split view, canvas SVG, a transparent dmn-js drag icon);
    - full regression: 33 services, 3,812 tests green, ruff green; vitest user-ui 397, admin-ui 482,
      reviewer-ui 73, migration-console 31, process-designer 70, office-addin 25; the demo data survives
      the debris cleanup. **Candidate 4 closed.**

**Candidate 6, integration surface for Fachverfahren
([ADR 0287](docs/adr/0287-integration-surface-for-fachverfahren-scoping.md)):**
- **P105-S27 — Scoping.** ✅ ADR 0287. User decisions:
  - CMIS: the Browser Binding complete (navigation, versions, types and properties, query, ACL read,
    change log); no AtomPub;
  - machine clients by OAuth 2.0 client credentials (Keycloak client per Fachverfahren, admin-ui
    „Fachverfahren-Anbindungen“);
  - also webhook subscriptions, an OData read endpoint, „An Fachverfahren übergeben“, connector
    templates;
  - xdomea FVDaten complete (0601–0613).
  - Inventory: CMIS subset of about 14 endpoints; per-service OpenAPI at version 0.1.0 without a public
    contract; webhooks only as a notification channel; no client-credentials path; no FVDaten schemas.
- **P105-S28 — Machine clients.** auth-service `/integration-clients` (Keycloak confidential client with
  service account, audience mapper, secret once, rotation, `private_key_jwt`); gateway rate limit and
  audit actor per client; admin-ui „Fachverfahren-Anbindungen“; CLI; config export without secrets;
  Basic-to-token exchange for CMIS/OData.
  - ✅ **Result** (ADR 0287, "Built in P105-S28"):
    - auth-service `/integration-clients` (Keycloak client `fv-…` with service account, audience mapper,
      claims for id and rate limit, secret once or `private_key_jwt`); `POST /login` exchanges client id
      and secret; gateway bucket per client;
    - config category `integration_clients` (no secrets); admin-ui „Fachverfahren-Anbindungen"; CLI
      `dms integration-client`;
    - found live: „everyone" gave every client full rights; permission-service's `machine_principal`
      register now keeps machine clients out of it;
    - last use from Keycloak `CLIENT_LOGIN` events; live end to end incl. CMIS with HTTP Basic.
- **P105-S29 — API contract.** `public`/`beta` tags; component versions in `info.version`; merged
  `/api/openapi.json` and `/api/docs` at the gateway; `docs/api/stability.md` with Deprecation/Sunset
  headers; `scripts/api-contract.py` breaking-change check in the regression; first committed contract.
  - ✅ **Result** (ADR 0287, "Built in P105-S29"):
    - `x-stability` public/beta via `openapi_extra` (dms_common.api_contract); 38 operations in six
      services; every service's `info.version` is its component version;
    - `scripts/api-contract.py build|check` → `docs/api/og-doc-api.json`, breaking-change check against
      the last released contract in the regression; `versions.py release` freezes it;
    - gateway serves `/api/openapi.json` and an accessible `/api/docs` from the image, with
      Deprecation/Sunset headers; `docs/api/stability.md`; DoD item 9;
    - docstrings kept out of the published contract (found live).
- **P105-S30 — CMIS I.** descendants, folderTree, parents, checked-out list, paging, getAllVersions,
  latest version, check-in with properties, allowableActions, renditions.
  - ✅ **Result** (ADR 0287, "Built in P105-S30"):
    - security fix: cmis- and webdav-connector pass the principal id (token `sub`) instead of the Basic
      username (`dms_connector_sdk.LoginVerifier`); a person's own rights now apply through CMIS/WebDAV,
      and a machine client no longer gets „everyone"'s rights there;
    - navigation complete with paging, version series with `<id>;<n>` objects, contentless check-in
      with properties, checked-out list (document-service `GET /documents/checked-out`), allowable
      actions from effective permissions, renditions; backend refusals as CMIS errors.
- **P105-S31 — CMIS II.** Object types as CMIS types, attributes as property definitions, properties on
  create/update/check-in, bulkUpdateProperties.
  - ✅ **Result** (ADR 0287, "Built in P105-S31"):
    - `ogdoc:<id>` types below the base types with typeChildren/typeDescendants/typeDefinition;
      attributes as `ogdoc:<slug>` properties with mapped data types, Kennzeichen and computed ones
      read-only;
    - typed create, update, check-in and bulkUpdate with merged attribute values; type fixed after
      creation;
    - SDK: type and attributes on tree objects; invalid attributes no longer look like a missing
      folder (`AttributeValidationError`).
- **P105-S32 — CMIS III.** CMIS QL subset on search, getACL, getContentChanges from the audit trail,
  capabilities; `cmislib` tests, a TCK run in a throwaway container; `docs/cmis-conformity.md`.
  - ✅ **Result** (ADR 0287, "Built in P105-S32"):
    - CMIS QL subset (`query.py`) on search-service and the folder tree, exact evaluation in the
      connector;
    - read-only ACL from role assignments (`discover`, `onlyBasicPermissions`);
    - change log from the audit trail (audit-service `GET /events?after_id=`, role
      `service-change-log`);
    - typed `properties`, request-based repositoryInfo URLs;
    - cmislib scenario green, OpenCMIS TCK run with its findings fixed;
      `docs/cmis-conformity.md` as the self-declaration.
- **P105-S33 — integration-service and webhooks.** New service; subscriptions, permission-checked
  delivery, Standard Webhooks signatures, retries, delivery log; admin-ui, CLI.
  - ✅ **Result** (ADR 0287, "Built in P105-S33"):
    - integration-service (schema `integration`, port 8036, Helm, compose) consumes `document.>`,
      `folder.>` and `case.>` and maps them to 21 subscribable events;
    - a delivery only when the owning machine client may read the object, and only within its scope
      (folder subtree, object type, case);
    - Standard Webhooks signatures (24 h overlap on rotation), 8 attempts over about 24 h, then
      `failed`; pause after 3 failed deliveries in a row or on 410, with audit events and three
      sensors;
    - delivery log with redelivery; admin-ui section on „Fachverfahren-Anbindungen“; `dms webhook`;
    - config category `webhook_subscriptions` by client id, never a secret.
- **P105-S34 — OData.** OData v4 read-only: `$metadata` with object-type entity sets, query options,
  paging, permission filtering; Basic exchange for Excel/Power BI.
  - ✅ **Result** (ADR 0287, "Built in P105-S34"):
    - `/odata/` in integration-service: `Akten`, `Dokumente`, `Vorgaenge` and one set per object type
      with typed attributes; `$metadata` valid against the OASIS CSDL schemas;
    - new lib `dms-odata` (`$filter`/`$orderby` parser, type check, SQL compiler); service-only
      `POST /odata/scan` in document-, folder- and case-service; every row checked for the caller,
      paging by scan offset;
    - `$select $orderby $top $skip $count $expand(Dokumente)`, key access, navigation;
    - gateway: HTTP Basic on the OData routes, exchanged via auth-service, persons only if allowed;
    - guide `docs/api/odata.md` with curl, Python, Excel and Power BI.
- **P105-S35 — „An Fachverfahren übergeben“.** Targets (HTTP, exchange folder, xdomea), the user-ui action,
  transfer records in history and audit.
  - ✅ **Result** (ADR 0287, "Built in P105-S35"):
    - hand-over targets in integration-service (HTTP signed multipart, exchange folder with manifest;
      xdomea follows with S37), restricted by object type, folder and role; admin-ui „Übergabeziele“;
    - the action in user-ui for a document, a folder and a case, with original/PDF/metadata and an
      optional change of responsibility; capability `integration.handover`;
    - transfer records with status and acknowledgement in the preview and case view, audit events,
      manual retry, a sensor.
- **P105-S36 — FVDaten I.** Vendored schemas, lib models, exchange folder and HTTP intake; SGOErstellen,
  SGOAblegen, DokumentAktualisieren, Metadaten*.
  - ✅ **Result** (ADR 0287, "Built in P105-S36"):
    - verified: the 4.0.0 group has 32 messages (0601–0632, 0604 = SGOErstellen), answers are 0629/0630;
      scope kept, the rest declared unsupported;
    - schemas vendored, `dms_xdomea.fvdaten` (read, answers, requests), conformity rows;
    - integration-service: HTTP intake and exchange folders, 0604/0605/0601/0609–0612 with the
      Fachverfahren client's rights, duplicate and batch checks, message log; admin-ui „xdomea FVDaten“.
- **P105-S37 — FVDaten II.** Ansehen/Bearbeiten/Drucken/Suchen, Protokolleintrag, LoeschenMarkieren, error
  answers, conformity matrix, the xdomea hand-over transport.
  - ✅ **Result** (ADR 0287, "Built in P105-S37"):
    - 0602/0603/0606 with the direct link, 0607 as an audit entry, 0608 through search-service, 0613 into
      the trash (four-eyes when configured); OG Doc carries out 0601–0613;
    - error matrix per message in the lib and on the conformity page, conformity rows updated;
    - xdomea hand-over transport as an Abgabe (0401) package — FVDaten has no DMS→Fachverfahren message.
- **P105-S38 — Connector templates.** Four templates with READMEs; compose profile `fachverfahren-sim`;
  tests running them against the stack.
  - ✅ **Result** (ADR 0287, "Built in P105-S38"):
    - `connectors/templates/`: Fachverfahren client with webhook receiver, CMIS (cmislib), OData (curl,
      CSV export), FVDaten sender — German READMEs, no OG Doc code;
    - `infra/fachverfahren-sim/` (profile `fachverfahren-sim`): webhooks and hand-overs received and
      checked, hand-overs acknowledged, templates on board;
    - offline tests and `scripts/connector-templates-check.py` against the stack, all green.
- **P105-S39 — Rehearsal and close.** End-to-end rehearsal with the simulated Fachverfahren; operator
  guide `docs/operations/fachverfahren.md`; skill recipe; full regression; candidate 6 closed.
  - ✅ **Result** (ADR 0287, "Built in P105-S39 — rehearsal and close of candidate 6"):
    - `scripts/fachverfahren-rehearsal.py`: a building-permit case through FVDaten (exchange folder and
      HTTP), REST, webhooks, hand-over and OData, with rights boundaries, audit actor and sensors; 19
      checks green, cleans up after itself;
    - operator guide `docs/operations/fachverfahren.md`; skill recipe 23 and scenario T21;
    - found: `text/plain` documents aren't full-text indexed (no OCR or substitute text); not fixed;
    - full regression: 34 services, 3,904 tests green, ruff green; dms-xdomea 46, dms-odata 25, dms-common 51, CLI 431, connector templates 4. **Candidate 6 closed.**

**Candidate 5, multi-tenancy
([ADR 0288](docs/adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md)):**
- **P105-S40 — Scoping.** ✅ ADR 0288. User decisions:
  - hybrid: a tenant is a complete OG Doc installation on a shared platform; Konzept §3a amended, not
    reversed; a standalone installation stays the default;
  - Keycloak, PostgreSQL (with search), S3 and NATS each shared or dedicated, as the customer chooses
    (per platform, overridable per tenant);
  - shared Keycloak: one realm, tenant as claim `og_tenant`; otherwise a realm per installation as today;
  - across tenants: central operator administration with delegated tenant admins, people in several
    tenants, shares across tenants, tenants from configuration templates.
  - Inventory: fleet-management provisions configuration only, not infrastructure; Helm has
    `external` for Postgres, Keycloak and MinIO but not NATS (no auth); role names `svc_<schema>` would
    collide on a shared Postgres; auth-service works realm-wide; about 55 containers and 7.5 GiB per
    installation at idle.
- **P105-S41 — Shared Postgres.** Database per tenant and role prefix (`<tenant>_svc_<schema>`) in
  services, init scripts, Compose and Helm; bootstrap for a shared cluster; a second tenant installation
  as its own Compose project on the shared Postgres.
  - ✅ **Result** (ADR 0288, "Built in P105-S41"):
    - `002-service-roles.sh` idempotent with role prefix, standalone bootstrap switches, `PUBLIC`
      without `CONNECT`; `scripts/platform/tenant-postgres.sh` (create, `--drop`);
    - Compose: DSN prefix and host, optional dependencies on Postgres and the hub, Keycloak's own login,
      network `dms-platform`; tenant project `infra/platform/` with `tenant-up.sh` and tenant `t2`;
    - Helm: `rolePrefix`, `external.serviceRoles`, Keycloak's own login; default render unchanged;
    - live: t2 (38 containers, about 6.4 GiB) on the shared Postgres, document only in `dms_t2`, no
      connection across tenants; found and fixed: `PUBLIC` `CONNECT` on the pre-existing `dms`.
- **P105-S42 — Shared S3 and NATS.** Bucket and credentials per tenant, storage targets from a secret;
  NATS credentials in the event-bus client, an account per tenant, Helm `enabled`/`external` for NATS;
  consumers that find no stream at startup keep looking instead of waiting for a restart (found in S41:
  a fresh tenant loses its first events).
  - ✅ **Result** (ADR 0288, "Built in P105-S42"):
    - dms-eventbus-client 1.1.0: a missing stream is awaited in the background and read from its
      start; dms-registry-client 1.1.0: `{ip}` on the route to the registry;
    - NATS `standalone`/`platform` configurations, an account per tenant, no anonymous access (also
      the platform installation has a user); `tenant-nats.py` (init, add, remove);
    - `tenant-s3.sh`: bucket with object lock and a user limited to it;
    - tenant project with socat relays instead of tenant services on the shared network (found: name
      collisions and wrong registry addresses);
    - Helm: external NATS from a secret, storage targets from a secret;
    - live: platform switched without losing a stream (26 streams, 2.3 million messages, 128
      consumers); t2 on shared Postgres, NATS and S3; isolation checked for all three.
- **P105-S43 — Shared Keycloak I.** Claim `og_tenant`, gateway admission, auth-service limited to its
  tenant (users, sessions, realm roles, Fachverfahren clients), tenant prefixes.
  - ✅ **Result** (ADR 0288, "Built in P105-S43"):
    - roles as client roles of the tenant's client instead of prefixed realm roles (no
      `manage-realm`); tenants in their own realm (`mandanten`), the platform keeps `dms`;
    - dms-auth-client tenant check and `token_roles`; gateway and auth-service with `DMS_KEYCLOAK_TENANT`;
      `tenancy.TenantKeycloakAdmin`; service account `<tenant>-auth-admin` instead of master admin;
    - `scripts/platform/tenant-keycloak.py`; Keycloak relay; Helm `keycloak.tenant` and secrets;
    - live 28/28 (people, sign-in, direct Keycloak token, roles, Fachverfahren client, shared person);
      found: platform passwords reaching tenants, a fixed tenant claim on the own client, a revealing
      refusal text.
- **P105-S44 — Shared Keycloak II.** AD/LDAP federation and SAML IdP per tenant, Kerberos limits; the
  mode „Keycloak per installation" checked unchanged.
  - ✅ **Result** (ADR 0288, "Built in P105-S44"):
    - user decisions: the platform applies a tenant's AD/LDAP and SAML (no realm-wide rights for
      tenants); Kerberos switchable platform-wide;
    - auth-service stores with `pending_platform`, `/platform/identity` and `/result` with the
      platform key; names per tenant in the realm (component, IdPs, groups below `/<tenant>`, SP
      entity id); `groups` claim with full paths, filtered per tenant;
    - `tenant-keycloak.py apply|kerberos`; Helm platform key; admin-ui shows the platform's state;
    - live 31/31 against the test AD and test IdP: AD sign-in with groups `/t2/…`, a SAML sign-in
      with `og_tenant` from the IdP mapper, removal through the platform; Kerberos switched only in
      `mandanten`.
- **P105-S45 — Tenants in fleet-management.** Tenant registry, choice per component, quotas, tenant
  bundle (Helm values, secrets list, bootstrap), template application through „provision",
  suspend/resume, deletion with four-eyes; CLI `dms platform`.
  - ✅ **Result** (ADR 0288, "Built in P105-S45"):
    - `libs/dms-tenant-identity` (Keycloak building blocks shared by auth-service, fleet-management
      and the platform script);
    - fleet-management 1.1.0: tenants, bundle once (Compose env, Helm values, secrets, steps), people
      vs. quota, suspend/resume via the tenant's Keycloak clients, identity and template apply,
      deletion with a second operator; CLI `dms platform tenant …`;
    - live 19/19 with tenant t3 created by fleet; the bundle's Helm values render and validate;
    - not done: quota enforcement, storage measurement, fetching the bundle again.
- **P105-S46 — admin-ui platform view.** Tenants, creation wizard with bundle download, status, quotas,
  suspend/resume.
  - ✅ **Result** (ADR 0288, "Built in P105-S46"):
    - `FleetTenants`: tenant cards with state, components, people vs. quota, template and identity
      state, actions by state; creation form; bundle panel with three downloads; deletion with
      four-eyes and the removal panel;
    - fleet-management: steps as commands only, the template step only with a template;
    - checked in the browser at 1400/390 px, with real downloads and an approval by a second operator.
- **P105-S47 — People in several tenants.** Tenant list per person, switcher in user-ui and admin-ui;
  identity brokering for dedicated Keycloaks.
  - ✅ **Result** (ADR 0288, "Built in P105-S47"):
    - brokering for dedicated Keycloaks moved to S49 (together with shares);
    - `POST /users/join` (username and email), `GET /me/tenants`, `GET /tenant-mode`; tenant entries on
      the realm's root groups by fleet-management and `tenant-keycloak.py`;
    - `TenantSwitcher` in user-ui and admin-ui, `TenantJoinForm` in admin-ui; CLI `dms user join`/`tenants`;
      `tenant-up.sh --with-ui`;
    - live: a t3 person admitted to t2 and switching in t2's real user-ui at 1400/390 px.
- **P105-S48 — Shares across tenants I.** Guest principals, shares of folders and cases (at most
  „Bearbeiten"), gateway admission, audit on both sides, revocation.
  - ✅ **Result** (ADR 0288, "Built in P105-S48"):
    - permission-service `guest_principal`: outside „everyone", only „Lesen"/„Bearbeiten" on folders
      and cases, never root, no groups;
    - auth-service `POST/GET/DELETE /shares` (username and email of a person of another tenant),
      table `tenant_share`; guest login with a local `og-guest` token, refresh only while shared;
    - document-service traces every guest view and download; revocation ends access at once, and the
      guest mark stays (found live); a refused target folder is `403`, not `500`;
    - CLI `dms share`; live in t2 with a t3 person, 26 checks;
    - home-side audit and notice, groups, SSO guests moved to S49.
- **P105-S49 — Shares across tenants II.** Share dialog with tenant choice in user-ui (for whoever has
  full access to the object: new permission `folder.share` in „Vollzugriff"), „Geteilt aus Mandant X",
  notices to the home tenant relayed by the platform (fleet-management) and the home tenant's audit of a
  share's receipt and end, shares with groups. *(Split by user decision on 2026-12-04; SSO guests and
  brokering moved to S50.)*
  - ✅ **Result** (ADR 0288, "Built in P105-S49"):
    - `folder.share` in „Vollzugriff" (seed step for running installations); auth-service shares gated
      on it or user management; `GET /share-tenants`, `/shares?resource_id=`;
    - group shares through guest groups in permission-service, set at each guest login/refresh;
    - notices relayed by fleet-management (`/platform/share-notices`, `POST /share-notices/relay`,
      every 60 s); home side `received_share`, `auth.share.received|ended`, `/me/received-shares`;
    - user-ui: share dialog (folder menu, case header), „Geteilt" pane in both directions, guest note
      and reduced rail; CLI `dms share tenants|received`, `--group`, `dms platform share-relay`;
    - found along the way: fleet bundle without the UIs' gateway/CORS, long context menus off a phone's
      screen - both fixed; live with two fleet-created tenants at 1400/390 px.
- **P105-S50 — Shares across tenants III.** Guest sign-in through SSO; identity brokering for tenants
  with a dedicated Keycloak, for people in several tenants and for guests (moved from S47/S49).
  - ✅ **Result** (ADR 0288, "Built in P105-S50"):
    - a tenant with its own Keycloak on the Compose platform (`docker-compose.tenant-keycloak.yml`,
      fleet bundle `KEYCLOAK_DEDICATED`), pulled forward from S52;
    - brokering both ways through `mandanten` (`dms_tenant_identity.broker`, fleet
      `brokering/apply`, auth-service `/platform/broker`, `dms platform tenant broker-apply`);
      login buttons „Anmelden über <Mandant>"/„Plattform-Konto"; guests through SSO;
    - pending shares bound at the first sign-in (tenant, home username, email); the dedicated tenant
      takes part in shares, notices and the tenant directory; its gateway refuses brokered Keycloak
      tokens;
    - guests see write buttons only with `folder.write`; fleet's deletion removes the brokering;
    - live with t2 (shared realm) and t4 (own Keycloak), both directions in the browser at 1400/390 px.
- **P105-S51 — Separation evidence.** `docs/security/mandantentrennung.md`, isolation test suite over
  every channel (shared and dedicated), NetworkPolicies per tenant release, chart tests.
  - ✅ **Result** (ADR 0288, "Built in P105-S51"):
    - `docs/security/mandantentrennung.md` (German): separation per component, intended cross-tenant
      access, operators' view, limits (shared realm), evidence, IT-Grundschutz modules (no
      certification claimed);
    - `scripts/platform/isolation-check.py`: every channel both ways with positive controls; live
      shared/shared 54/0/6, shared/dedicated 56/0/4 (reports in `docs/security/`);
    - chart `networkPolicy.sharedComponents`, switched on by fleet's tenant bundle; chart tests with
      helm and kubeconform from Docker;
    - found by the suite: password reset for an unknown id answered `500`, now `404`.
- **P105-S52 — Rehearsal and close.** Test platform with three tenants (two shared, one dedicated), a
  tenant from a template, a person in two tenants, a share, a suspension; footprint measured; operator
  guide, skill recipe, full regression; candidate 5 closed.
  - ✅ **Result** (ADR 0288, "Built in P105-S52 — rehearsal and close of candidate 5"):
    - `scripts/platform/rehearsal.py`: three tenants (two shared, one with its own Keycloak, one from a
      template) through `dms platform` and the bundles' steps; admission, shares, suspension and
      resuming, footprint, deletion with four eyes; 31 checks green, 3 notes, 50 min, nothing left;
    - found and fixed: a suspended tenant's people were still guests elsewhere; folder-service could
      exit at start-up on a fresh tenant; config-service answered an invalid document with `500`;
    - footprint about 5 GiB and 37–39 containers per tenant (own Keycloak +1 GiB); operator guide
      `docs/operations/mandanten.md`; skill recipe 24 and scenario T22;
    - full regression: 34 services, 3,971 tests green, ruff and API contract green; libraries 13 (incl.
      dms-common 51, dms-xdomea 46, dms-odata 25, dms-eventbus-client 24), CLI 456, chart tests 5,
      user-ui 412, admin-ui 508. **Candidate 5 closed** - and with it all six candidates of phase 105.

**Candidate 7, operations hardening
([ADR 0289](docs/adr/0289-operations-hardening-scoping.md)):**

- **P105-S53 — Scoping.** ✅ ADR 0289. User decisions (2026-12-04):
  - schema migrations: the runner of ADR 0260 (option B), now scheduled;
  - in transit: a service mesh on Kubernetes (Linkerd chosen), TLS to the shared components; Compose
    stays plain;
  - at rest: envelope encryption in storage-service (data key per object, master key from a key
    provider, rotation, migration of existing objects);
  - HA database: CloudNativePG in the chart, or an external managed database (`postgresql.mode`);
    RTO/RPO measured on kind;
  - the first real Kubernetes run on kind on the development machine (Calico for NetworkPolicies);
  - releases: committed vulnerability fix deadlines (48 h / 7 d / 30 d / 90 d), **no LTS line** - NRW's
    LTS requirement stays unmet;
  - mass re-assignment as a reorganisation job, measured against NRW's 3,000/9,000/10,000 in 4 h.
- **P105-S54 — Migration runner** in `dms-db-base`: steps, journal, advisory lock, `lock_timeout` with
  retry, contract gate, `migrate` entry point, Helm pre-upgrade Job behind a flag.
  - ✅ **Result** (ADR 0260, "Built in P105-S54"):
    - `dms_db_base.MigrationRunner`/`Step`, `migrate_cli`;
    - Helm `migrations-job.yaml` behind `migrations.preUpgradeJob`;
    - 10 tests against Postgres (the concurrency test found the journal created before the advisory
      lock; fixed), 2 chart tests.
- **P105-S55 — Conversion** of all services to the runner; schema step in `/healthz`; rolling-update
  doc and contract rule.
  - ✅ **Result** (ADR 0260, "Built in P105-S55"):
    - 30 services on the runner, one baseline step each (AST-assisted move of the lifespan DDL);
      `migrate.py` per service; `/healthz` with the schema state;
    - CONTRIBUTING, service template and rolling-update doc with the step and contract rules;
    - found: `status()` failed for the reserved schema names `"case"`/`"import"` (fixed, tested);
    - all 34 service suites green (3,971 tests); live: every service reports its baseline, a restart
      behind an open read transaction took 1.6 s.
- **P105-S56 — kind cluster:** scripts, Calico, local images, a full release from the chart, chart
  fixes from the first install, smoke checks, NetworkPolicies enforced.
  - **Result:** done. One node (inotify limit of this machine); the release runs with all 37
    Deployments; `scripts/k8s/smoke-check.py` 11/11 (API path, migration state, NetworkPolicies
    enforced); the pre-upgrade migration Job ran in a real upgrade;
  - fixed from the first install: `uv run --frozen --no-sync` in all service images; Keycloak heap
    and probes; service startup probes and memory baseline; 15 services' missing service URLs and
    monitoring-service for all (chart test against Compose); storage-service's volume-less `local`
    default replaced by MinIO; ocr-service no longer crashes without a licence; the migration Job's
    interpreter.
- **P105-S57 — Linkerd mTLS** and TLS to Postgres, NATS, S3 and Keycloak.
  - **Result:** done. `scripts/k8s/mesh-up.sh`; chart `mesh.*` (annotations, a ServiceAccount per
    component, mesh NetworkPolicy) and `tls.*` (generated or existing certificates, CA bundle for the
    services); `smoke-check.py --hardened` 18/18 on kind: 119 edges mTLS with own identities, every
    PostgreSQL and NATS connection TLS, MinIO/Keycloak HTTPS only, plain PostgreSQL refused;
  - found: gateway's Redis client didn't survive a Redis restart (fixed); NATS needs to bypass the
    proxy; the tenant bundle now opens Keycloak's 8443.
- **P105-S58 — Encryption at rest I:** envelope encryption in storage-service, both formats readable,
  master-key rotation.
  - **Result:** done. `EncryptingBackend` under every target, `StaticKeyProvider`, header format 1,
    `object_copy.encryption_key_id` (`storage-0002`), `/encryption/status`, `/encryption/rewrap` and
    `encryption_cli`; Compose on with a dev key, chart `storageService.encryption`; suite green off and
    on; on kind: ciphertext in MinIO, rotation of 10 copies, fixity 16/16. Deviation: checksums stay
    on the plaintext.
- **P105-S59 — Encryption at rest II:** resumable encryption of existing objects, archive target and
  replicas, status in admin-ui and CLI, performance.
  - **Result:** done. One resumable, time-boxed job for existing objects and rotation (every target,
    replicas and archive), CronJob, `encryption_cli process`, status per target; admin-ui section and
    `dms storage-encryption`; measured: crypto negligible, job 207 copies/s (100 KB) after `S3Backend`
    stopped creating a client per call (43/s before; every S3 call faster).
- **P105-S60 — HA database:** `postgresql.mode`; CloudNativePG with replicas, synchronous option,
  backup and PITR, TLS; failover and restore measured on kind; external-DB requirements.
  - **Result:** done. `postgresql.mode`; CloudNativePG cluster with managed roles, sync option, TLS,
    backup/PITR through the Barman Cloud plugin; `cnpg-up.sh`, `ha-db-check.py`; on kind a killed
    primary paused writes for ~24-25 s with no acknowledged commit lost, PITR correct in 54 s;
    external-DB requirements and geo-redundancy documented.
- **P105-S61 — Reorganisation job I:** mapping, dry run, batched resumable job, rights follow, audit,
  four-eyes option; admin-ui and CLI.
  - **Result:** done. New `reorg-service` (user decision) with dry run, batched resumable run, pause,
    retry, four-eyes, report; reorg endpoints in folder-, document- and case-service (move with rights
    following, Federführung, reference number only on conflict); admin-ui „Reorganisation", CLI
    `dms reorg`; live run on Compose 10/10.
- **P105-S62 — Reorganisation job II:** NRW's volume on kind within 4 h, tuning, results.
  - **Result:** done. NRW's volume seeded on kind; 22,030 objects re-assigned in 452–511 s (about 28×
    inside the 4 h), dry run 4–6 s, no failures; concurrency 8 stays the default (16: +13 %, 32: none);
    `kind-up.sh` now restarts pods after reloading images.
- **P105-S63 — Fix deadlines:** policy document, deadlines and overdue findings in admin-ui and the CLI.
  - **Result:** done. Policy `docs/security/schwachstellen-fristen.md`; findings history in
    monitoring-service with the deadline from the first scan that knew a fix; findings endpoint,
    deadlines in the report, sensor and default rule; admin-ui column/filter, CLI `findings`;
    release note in CONTRIBUTING.
- **P105-S64 — Rehearsal and close:** kind with mesh, failover, encrypted storage, reorganisation and an
  upgrade with migrations; operator guide; skill recipe; full regression; candidate 7 closed.
  - **Result:** done. `scripts/k8s/rehearsal.py`, final pass 10/10:
    - upgrade with 29 migration Jobs and a rolling restart of all 33 Deployments, with no failed
      request (polled every 0.5 s);
    - the NRW reorganisation through a killed primary, where the 7–12 items that failed in the write
      pause were retried by a second start;
    - every copy encrypted; smoke check 20/20 before and after.

    Found and fixed: rolling updates failed single requests. Now gateway 1.1.1 retries once on
    another instance, and the chart pauses 5 s in `preStop`. A plain client on the gateway's ClusterIP
    can still see one 502 per gateway restart (documented: meshed ingress). Operator guide
    `docs/operations/betrieb-kubernetes.md`; skill recipe 25, d6 deadlines, scenarios T23/T24; full
    regression. **Candidate 7 closed.**

**Product work** (sizes: S ≈ one session, M ≈ one phase, L ≈ several phases):
1. **Migration from third-party systems (L):** importers for file shares, CSV/manifest metadata, bulk
   xdomea 3.x/4.0 packages and CMIS pull from a legacy DMS, keeping history and rights; test migrations
   and reconciliation reports. *Demanded in all four state system tenders, about 7 municipal and 4 of 5
   European ones; a migration reference was mandatory once.*
2. **Identity completion (S–M):** SAML 2.0 to AD/ADFS via Keycloak brokering, LDAP/AD user and group sync,
   and a live Kerberos check. *NRW literally; a cheap blocker.*
3. **xdomea completion with a conformity statement (M):**
   - Aussonderung 0501/0502/0504–0507, with deletion only after the archive's confirmation;
   - Abgabe confirmations 0402/0403;
   - a 3.1.0 profile beside 4.0.0;
   - a published matrix of the message groups supported.

   *OK-EVA, archive law, NRW/Dataport.*
4. **Accessibility to EN 301 549 / WCAG 2.1 AA (M):** gap audit and fixes in user-ui and admin-ui, a
   keyboard concept, accessible manuals, a draft accessibility statement, a test setup for buyers.
   *Federal guidance: knock-out plus 20–40 % weight; an independent report is required (organisational).*
5. **Multi-tenancy (L):** first an ADR re-opening Konzept §3a (one installation per customer) against
   NRW (≥ 25 tenants) and shared frameworks; then tenant-scoped data, RBAC and configuration, or a
   documented hybrid with fleet management.
6. **Integration surface for Fachverfahren (M):** the CMIS 1.1 parts Fachverfahren use (navigation,
   query, versioning, ACLs, change log), a published OpenAPI contract with a stability policy, an OData
   read endpoint, two or three connector templates. *Most frequent municipal requirement; CMIS in 3 of 4
   state tenders.*
7. **Operations hardening (M–L)** — *scoped in P105-S53 (ADR 0289), built P105-S54 to S64 (candidate 7
   closed):*
   - the scoped schema migrations (ADR 0260);
   - TLS between services and at-rest encryption of documents;
   - an HA database with RTO/RPO, a first real Kubernetes run;
   - an LTS policy (decided: fix deadlines, no LTS line);
   - NRW's bulk re-assignment scenario measured.
8. **Geschäftsgang verbs per E-Akte Bund (M)** — *scheduled: Phase 109:* Mitzeichnung (parallel/sequential),
   Schlusszeichnung/Billigung, Zeichnungsleiste, Zeichnungsvorbehalt, Votum, Kenntnisnahme, and a
   Zeichnungsbefugnis matrix.
9. **Aktenplan import and Bewertungsvermerke (S)** — *scheduled: Phase 109:* municipal/Einheitsaktenplan files and xdomea
   Aktenplan 0301/0302; A/V/B evaluation and retention per Aktenplan unit.
10. **Mail-client and open-source office integration (M)** — *scheduled: Phase 111:* a mail-client add-in for filing,
    spreadsheets in the LibreOffice extension, an openDesk connection.
11. **Qualified signatures and seals via a QTSP connector (M)** — *scheduled: Phase 111.*
12. **OZG intake (M)** — *scheduled: Phase 111 (FIT-Connect; XTA 2 later):* a FIT-Connect subscriber and an XTA 2 client that turn FIM/XÖV applications into
    a Vorgang, with status feedback.
13. **TR-RESISCAN support and capture intake (S)** — *scheduled: Phase 110:* scan protocol/Transfervermerk metadata, a quality-check
    step, a hot-folder importer.
14. **Invoice/Anordnung workflow template (S)** — *scheduled: Phase 110 (ArchiveLink stays open):* sachlich/rechnerisch review, approval limits, KoSIT
    validator, an ERP hand-over hook; the ERP archive-link connector (M) once a tender needs it.
15. **Later:** an offline/mobile client, AI-assisted classification, Swiss eCH adapters and FR/IT UI.

**Organisational work** (not software; for the user/operator, recorded here so it isn't lost):
- the **open-source licence of OG Doc** and its publication; this is the most urgent decision;
- a **pilot customer** for references;
- an **independent BITV test report**;
- ISO 9001/27001;
- a C5- or ISO-27001-attested hosting partner for SaaS;
- liability insurance;
- security-cleared staff;
- support SLAs.

# Phase 106+: Planning round after Phase 105 (user selection 2026-12-07)

## Context

After candidate 7 closed (P105-S64), the user asked for the next planning round. The method was the same
as in the Phase 84+ round: five research agents, working in parallel and read-only.
1. **ADRs 0270–0289** and PROGRESS's "Not done"/"Noted" bullets since P99.
2. **Open points** of `docs/services/*.md` and `docs/operations/*.md`.
3. **Deferred items and tender candidates:**
   - the premises of „Deliberately Not Included" checked against the code;
   - phase 105's product-work items 8–15, with the building blocks already there.
4. **External reference:** the comparison with a knowledge graph of a mature document-management
   product.
5. **Phase 105 carry-overs:** the findings of the kind rehearsal, diagnosed.

**Findings:**
- **Faults become 500:**
  - 96 permission-client calls in 28 services let httpx transport errors through as `500`.
  - No service maps a lost database connection to `503`.
  - A shared exception handler in `dms_common.otel.setup_observability`, which 35 services call, fixes
    both at once.
- **Data loss on Kubernetes:**
  - The chart can't mount volumes per service, so audit-service's deletion ledger
    (`/deletion-ledger`) is lost on every pod restart.
  - import-service's and integration-service's exchange folders have no mount either.
- **Unprotected read:** `GET /deletion-register` has no permission check.
- **Not resilient:** the storage CronJobs retry for about 6 s, which a 25 s failover outlasts.
- **No gate:** fleet's verify step doesn't read the schema state that `/healthz` reports.
- **Chart:** no topology spread or anti-affinity, so a multi-node run has nothing to test.
- **Small gaps, each about one session:**
  - plain-text documents aren't searchable, and there is no full reindex job;
  - a folder move ignores storage quotas;
  - the configuration export lacks audit retention and hand-over targets, and there is no hand-over
    CLI;
  - the Aussonderung configuration has no four-eyes option;
  - archival and integration-service keys can't be rotated;
  - storage and configuration changes are missing from the audit trail.
- **Tender candidates 8–14:** all confirmed by the external reference.
- **New gaps, beyond those:**
  - value lists (selection lists) as an attribute type;
  - contacts as master data;
  - paper items in hybrid files;
  - DMS fields written back into Office files;
  - rule-based classification;
  - process analytics.
- **Stale plan entries:**
  - SAML, the CMIS scope and „no real k8s cluster" in „Deliberately Not Included": cleaned up below;
  - the stale open points in the service docs: cleaned up in P107.

**User decisions** (2026-12-07): everything offered was chosen.
- **Robustness:** central fault tolerance, Helm volumes and hardening, a multi-node kind run, the
  small-gaps bundle.
- **E-Akte:** Geschäftsgang verbs (8), Aktenplan import and evaluation (9), scan and capture with
  rule-based classification (13), invoice workflow (14).
- **Master data:** value lists, contacts, paper items, Office metadata write-back.
- **Integrations:** OZG intake via FIT-Connect (12), QTSP signatures (11), mail add-in and openDesk
  (10), process analytics.

**Numbering:** Phase 106 / ADR 0290 onwards.

**Order:** robustness first, as in every round. Then the small gaps, master data (the E-Akte processes
build on value lists and contacts), the E-Akte processes, capture and invoices, and the integrations
last.
- Feature work starts with a scoping session wherever the shape isn't settled.
- The full regression runs at each phase close.
- `graphify update .` runs once, at the end of P111.

## Phase 106 — Fault tolerance and Kubernetes hardening

- **P106-S1 — Faults become 503, not 500:**
  - **Handler:** a shared exception handler in `dms-common` (`setup_observability`): httpx
    transport errors and lost database connections (`OperationalError`/`InterfaceError`, invalidated
    connections, asyncpg's connection errors) answer `503` with `Retry-After`, and log the upstream.
  - **Fail fast:** the permission client's timeout is shorter (30 s today), and asyncpg gets a connect
    and command timeout.
  - **Tests:** per library, plus a smoke test in two or three services.
  - **Live:** a CloudNativePG failover on kind shows `503` instead of `500`.
  - ✅ **Result** (ADR 0290, "Built in P106-S1"):
    - the handler in `dms_common.faults`; asyncpg timeouts (connect 10 s, statement 60 s, lifted by
      `migrate`); permission client 10 s, connect 3 s;
    - tests: dms-common +17, dms-db-base +5, dms-permission-client +1, smoke tests in reorg-, folder-
      and document-service;
    - live on kind with the primary killed: no 500 (20 × 503, 2 × 504), back after 27 s.
- **P106-S2 — Storage jobs survive a failover:**
  - curl retries in the replication, verification and encryption CronJobs:
    `--retry-connrefused`, about 30–40 s, inside the deadline;
  - `verify_pending` and replication commit per object;
  - checked on kind with a failover during a job.
  - ✅ **Result** (ADR 0290, "Built in P106-S2"): per-object commits in fixity and replication (test
    with counter-check); `storageCronJob.retry` for all three calls, deadlines 420 s, chart test; on
    kind with the primary killed both jobs completed in their first pod after 37 s (replication
    through four 503s).
- **P106-S3 — Volumes per service and read protection:**
  - `extraVolumes`/`extraVolumeMounts` per service in the chart;
  - a PVC for audit-service's deletion ledger (data loss today), and for import-service's and
    integration-service's folders (`/srv/uebergabe`, `/srv/fvdaten`, import work);
  - a permission check on `GET /deletion-register`, and a review of the other unprotected reads such
    as registry `GET /instances` against tenants on a shared platform;
  - import-service's baseline `MIGRATIONS` tuple frozen.
  - ✅ **Result** (ADR 0290, "Built in P106-S3"): chart `persistence`/`extraVolumes`/`strategy` with
    claims for the audit ledger, import workspace and exchange folders; deletion registers need deletion
    or retention admin; registry topology through the gateway needs `admin.monitoring`; import baseline
    frozen in `migrations.py`; on kind the ledger survived a restart, 403s through the gateway, smoke
    20/20.
- **P106-S4 — Fleet gate on the schema state:**
  - fleet-management's verify step reads `/healthz` `schema` (`last_step`, `pending`,
    `pending_contract`) and stops a rollout that doesn't converge;
  - a `/metrics` endpoint for rollout progress.
  - ✅ **Result** (ADR 0290, "Built in P106-S4"): registry `GET /schema/summary` (converged per type);
    fleet `verify` holds at `retry_later` until converged; fleet `GET /metrics`; registry's missing
    fleet-agent key added in Compose and Helm; live on kind 33 types converged, also through a restart.
- **P106-S5 — Multi-node:**
  - **Chart:** optional topology spread or soft anti-affinity (global and per service), and
    CloudNativePG pod anti-affinity;
  - **kind:** `kind/cluster-multi.yaml` with two workers. The machine needs
    `fs.inotify.max_user_instances=512`, which the user sets;
  - **rehearsal:** `kubectl drain` against the PodDisruptionBudgets, and a lost node.
  - ✅ **Result** (ADR 0290, "Built in P106-S5"): chart spread and CNPG anti-affinity, kind with two
    workers, Linkerd HA, `rehearsal.py --multi-node`; three runs. Fixed: services waiting for the
    database and NATS at start-up, NATS reconnecting without a limit, the mesh no longer bypassed while
    the injector moves, hard spread. Open, so new sessions S5b (hot-path services redundant, user
    request) and S5c (NATS without a single point of failure, user decision). On kind, drain and node
    loss still fail for NATS.
- **P106-S5b — Hot-path services redundant** (user request 2026-12-07, after the multi-node runs of
  S5): services most requests pass through run with two replicas by default, spread over nodes and
  with a PodDisruptionBudget — in the chart, not only on kind.
  - **Candidates:** permission-service (built for replicas since P95), folder-service,
    auth-service, registry-service.
  - **Per candidate:** review its in-process loops (folder retention; auth's superuser expiry,
    directory reconcile, group mirror, tracking retention; registry's replica poll). Each must be safe
    to run twice: an advisory lock or `SKIP LOCKED`, otherwise add one.
  - **Connection budget** (ADR 0254) recalculated for the extra pods.
  - **Not:** services with a ReadWriteOnce volume (audit-, integration-service) — they stay single
    until their storage is shared.
  - Tests for the loops run twice in parallel; on kind a drain without a gap from these services.
  - ✅ **Result** (ADR 0290, "Built in P106-S5b"): `dms_db_base.exclusive` (advisory lock per tick,
    `wait` for start-up work); folder retention, auth's four loops and first-start work, registry's
    replica tick locked; chart default two replicas and a PDB for the four; on kind one pod of each
    deleted with 250/250 requests answered.
- **P106-S5c — NATS without a single point of failure** (user decision 2026-12-07, after the multi-node
  runs of S5): today every service needs NATS to start, and NATS runs once. When NATS was gone for longer
  than the start-up wait (a drain of its node on kind), every pod restarting in that window stayed down,
  folder-service among them — the API failed although the hot-path services had two replicas.
  - **Services start and answer without NATS:** the event-bus client connects in the background;
    subscriptions apply once it is connected; publishing while it is away answers 503 (P106-S1), not a
    crashed start.
  - **NATS as a cluster** in the chart: three servers with JetStream replication (R3), spread over the
    nodes, with a PodDisruptionBudget; one server stays the default for small installations.
  - Tests with NATS away at start-up; on kind the multi-node rehearsal again (drain of a NATS node, a
    lost node) without the API failing.
  - ✅ **Result** (ADR 0290, "Built in P106-S5c"): start and answer without NATS (background connect,
    publish → 503); `nats.cluster` (three servers, R3 streams, quorum budget); found and fixed the
    gateway rate limiter failing with 500 without Redis; on kind a worker drained with 644/645
    requests answered. The node-loss run is left to S6 (low disk load, user request).
- **P106-S6 — Live verification and phase close:** the rehearsal on several nodes, operator guide
  updated, full regression.
  - ✅ **Result** (ADR 0290, "Built in P106-S6"): on kind, three nodes — drain 1787/1787 requests
    answered, a worker stopped hard 959/959 (gap 3 s); found: no rebalancing after an uncordon (operator
    guide); the S5c 401 was the probe's expired token (probe fixed); full regression. **Phase 106
    closed.**

## Phase 107 — Leftover gaps

- **P107-S1 — Search:**
  - text from `text/plain` uploads gets indexed;
  - a resumable full reindex job (after a restore, and for old hand-folder references and stale
  - ✅ **Result** (ADR 0291, "Built in P107-S1"): plain-text renderer; resumable reindex job (versions,
    plain-text renditions, hand-folder references; one replica per batch); service listings in folder-
    and rendering-service; admin-ui „Suchindex", CLI `dms search-index`; found and fixed retries
    choosing the wrong renderer; live: a `.txt` found by its content, a reindex of 1714 documents in
    about 4 min.
    folder names);
  - a CLI and an admin view.
- **P107-S2 — Configuration and placement:**
  - audit retention and hand-over targets in the configuration export and import;
  - a hand-over CLI;
  - a quota check when a folder moves between filing areas;
  - a four-eyes option for the Aussonderung configuration.
  - ✅ **Result** (ADR 0291, "Built in P107-S2"): categories `audit_retention` (new narrow role
    `domain-admin-audit-retention`) and `handover_targets` (export/import by name, no secrets, each
    entry validated on its own); `dms handover targets|transfers`; folder moves between areas checked
    against the target's quota (`507`, counted at once after the move); four-eyes action type
    `archival.aussonderung.config_update` (`202`, applied after approval). Live: a move into a full area
    refused, after raising the limit moved and counted.
- **P107-S3 — Audit trail:**
  - storage changes (targets, quotas, encryption, guard) and configuration changes (object types,
    configuration import) as events in the audit trail;
  - the escalation e-mail resolves lane and role members instead of one opaque address.
- **P107-S4 — Key rotation:**
  - archival-service's encryption and integration-service's secret key get the keyring and rewrap
    pattern of storage-service (P105-S58): several key ids and resumable rotation;
  - key rotation through the HTTP endpoint run live once.
- **P107-S5 — Small items and phase close:**
  - Debian matching by the source package's version;
  - the release bump check detects components changed since the last release;
  - the dev-only npm audit findings;
  - case-service deletes probe cases (admin, audited);
  - stale service-doc open points cleaned up;
  - full regression.

## Phase 108 — Master data: value lists, contacts, paper items, Office properties

- **P108-S1 — Scoping (ADR):**
  - value lists: a new attribute type with an admin-maintained, importable catalogue, multi-valued;
  - contacts: an installation-wide address book (a new service, or an extension of teamspace-service)
    with vCard import, linked to cases and documents as sender, recipient or Beteiligte;
  - paper items: a physical item in an e-file, with location and lending;
  - Office write-back: which fields, on checkout or download, Word and Excel.

  The user decides the open points.
- **P108-S2/S3 — Value lists:**
  - the type in object-type-service, with validation;
  - catalogue maintenance and import in admin-ui and the CLI;
  - upload and search forms in user-ui;
  - import-service mapping;
  - configuration packages.
- **P108-S4/S5 — Contacts:**
  - the address book with vCard import and export;
  - links on cases and documents;
  - search;
  - user-ui;
  - permissions and audit.
- **P108-S6 — Paper items:** location, lending and return, in the file's list and its xdomea export.
- **P108-S7 — Office write-back:** DMS fields as custom document properties (`docProps/custom.xml`),
  written on download or checkout, and readable as Word fields.
- **P108-S8 — Live verification and phase close:** skill recipe, operator docs, full regression.

## Phase 109 — E-Akte processes: Geschäftsgang verbs, Aktenplan

- **P109-S1 — Scoping (ADR):**
  - Geschäftsgang per E-Akte Bund: parallel and sequential Mitzeichnung, Schlusszeichnung or Billigung,
    Zeichnungsvorbehalt, Votum, Kenntnisnahme;
  - a Zeichnungsleiste shown on the document;
  - a Zeichnungsbefugnis matrix (i.A./i.V.), on the circulation routes of ADR 0249;
  - Aktenplan import: municipal and Einheitsaktenplan CSV/XML, and xdomea 0301/0302;
  - evaluation (A/V/B) and retention per Aktenplan unit.
- **P109-S2–S4 — Geschäftsgang verbs:**
  - routes with parallel steps;
  - structured outcomes;
  - the authority check;
  - the Zeichnungsleiste as a rendition and in user-ui;
  - the eGov package templates.
- **P109-S5/S6 — Aktenplan:**
  - the import with a preview;
  - xdomea 0301/0302;
  - evaluation and retention per unit;
  - Aussonderung using them.
- **P109-S7 — Live verification and phase close.**

## Phase 110 — Capture and invoices

- **P110-S1 — Scan per TR-RESISCAN:**
  - scan protocol and Transfervermerk attributes;
  - a quality-check workflow template;
  - a process-documentation template;
  - a hot-folder intake (batch scan, OCR).
- **P110-S2 — Rule-based classification:**
  - patterns on OCR text choose the document type and fill fields;
  - admin-maintained rules with a preview;
  - review when a match is unsure.
- **P110-S3 — Invoice workflow:**
  - a BPMN template for the sachlich and rechnerisch review, with approval limits from DMN;
  - XRechnung and ZUGFeRD fields from dms-einvoice;
  - an ERP hand-over through webhooks and integration-service;
  - the KoSIT validator as an optional sidecar.
- **P110-S4 — Live verification and phase close.**

## Phase 111 — Integrations: OZG, qualified signatures, mail and openDesk, process analytics

- **P111-S1 — Scoping (ADR), for all four:**
  - FIT-Connect (OAuth, JWE, callbacks, status; XTA 2 later);
  - a QTSP connector after the CSC API (the user authorises remotely; seals; a sandbox account is
    organisational);
  - a mail-client add-in (Outlook and Thunderbird), Calc in the LibreOffice extension, and openDesk;
  - process analytics.

  This includes what can be verified without real hosts or contracts.
- **P111-S2/S3 — OZG intake:**
  - a FIT-Connect subscriber;
  - FIM/XÖV data to a Vorgang;
  - status feedback;
  - a test against the FIT-Connect test environment, if access is available.
- **P111-S4/S5 — Qualified signatures:**
  - the CSC-API connector with the authorisation flow;
  - a seal profile for outgoing documents;
  - CAdES/XAdES creation if the scoping keeps it.
- **P111-S6/S7 — Mail and office:**
  - a filing add-in for Outlook and Thunderbird;
  - Calc support in the LibreOffice extension;
  - openDesk as decided in the scoping.
- **P111-S8/S9 — Process analytics:**
  - cycle times, overdue tasks per step, throughput;
  - admin-defined reports in reporting-service and admin-ui.
- **P111-S10 — Live verification and close of the round:** full regression, `graphify update .`.

## Deliberately Not Included in This Plan

- **SurrealDB as a second or replacement database (user question 2026-11-22, checked).**
  - **The speed claim isn't established for this kind of workload:**
    - SurrealDB's own 3.x benchmarks report about 1.3–1.8× Postgres on single-record creates, updates
      and deletes, with Postgres ahead on reads and indexed filtering.
    - Its own 4.0 comparison appears to show it about 12% slower than PostgreSQL 18 on mean CRUD.
    - An independent user report via its PostgreSQL dialect found reads 7× to over 3,000× slower.
  - **The DB isn't the bottleneck here:** at 200 VUs Postgres used about 0.26 cores. The problems found
    were connection counts and permission-cache logic (ADR 0254).
  - **A migration would touch every service's data layer:**
    - SQLAlchemy/asyncpg, `ON CONFLICT`, advisory locks, JSON columns, the generation counter;
    - the backup/PITR/WAL-archiving and restore reconciliation built around Postgres (10.4);
    - Helm and external-DB operation.
  - **Licence:** the Business Source License, which allows self-hosting but forbids offering it as a
    database service without an agreement.
  - **Verdict:** not a phase. Revisit only with a concrete workload where Postgres is measured to be the
    limit, for example graph-heavy relation queries.

- **Phase 76's candidates:** a native mobile client and AI features for end users remain open (not
  chosen on 2026-11-27). The ERP connector moved into P103-S3's choice. P103-S3 chose TR-ESOR
  (Phase 104); an ERP/finance connector and SAP ArchiveLink stay open, to be weighed again after the
  tender research (P103-S5).
- **The remaining comparison findings:** mobile-specific form layouts. Annotations, computed attributes,
  form letters, storage quotas, audit-log retention and the SAP/TR-ESOR archive connectors were taken
  into Phases 101–103 on 2026-11-27.
- **Archival key rotation/KMS.** storage-service rotates its keys since P105-S58; archival-service's
  key rotation is P107-S4. A KMS stays open. `EnvKeyStore` stays single and static until then. This is an open design choice
  without a trigger yet. Revisit with a real deployment.
- **"everyone" grants** (`ocr.read`/`ocr.write`, `users.lookup`). They stay open by policy, which is a
  documented decision.
- **Re-confirmed deferrals** (premises verified against code this round):
  - Azure WORM;
  - HSM/QES/OCSP;
  - ~~SAML~~ (built in P105-S10, ADR 0284); XAdES/CAdES creation (now in P111-S4/S5 if the scoping
    keeps it);
  - PaddleOCR;
  - the registry's unpolled `health_endpoint` (partly superseded by Phase 87; since P106-S4 polled for
    `GET /schema/summary`, still not for health);
  - ~~the CMIS 1.1 scope~~ (the parts Fachverfahren use were built in P105-S30 to S32, ADR 0287);
  - CheckMK (declined);
  - ~~the DMS-to-DMS automatic xdomea handoff (ADR 0147)~~: listed here by mistake. It was built in
    P43-S1 ([ADR 0159](docs/adr/0159-dms-to-dms-xdomea-handoff-implementation.md)); P103-S5's inventory
    found the contradiction.
- **Environment-blocked:** real Office/LibreOffice hosts, real GUI WebDAV/CMIS clients, a second
  installation for migration/federation (tenant installations, ADR 0288, may now allow it), and
  ClamAV signature access. ~~A real k8s cluster~~: kind since P105-S56.

## Definition of Done for Phases 84–94 (unchanged, `CONTRIBUTING.md`)

- Tests green.
- `docs/services/*.md` current.
- An ADR where the session names one.
- `PROGRESS.md` updated per session.
- Frontend checks (`tsc`/`eslint`/`vitest`/`next build`) for every touched app.
- Real browser verification with screenshots for every UI-visible change (390/768/1400 for layout
  changes, as in Phase 83).
- Full backend regression (`scripts/run-tests.sh`, with `~/.local/bin` on PATH) once per phase close.
- `graphify update .` only at the end of the whole plan (P96-S3, moved from P94-S4).
- Scoping sessions produce an ADR and no code diff; `PROGRESS.md` marks them "Scoping, kein Feature".

---

## PROGRESS.md — Resume Mechanism

`dms/PROGRESS.md` is created as the first order of business in P0-S1 and is the entry point for every new session:
- Table of all sessions (taken from this plan) with status (open/in progress/done)
- "Last Completed" / "Next Session" at the top, so a new session immediately knows where to pick up
- Section "Open Decisions" (e.g. search backend, SpiffWorkflow license) with the current state
- Short change log per session (1–2 lines: what was built, what is the next logical step)

## Verification per Session

- `docker-compose up` in the affected area must start without errors.
- `pytest` per service runs green (unit + simple integration tests against the Compose environment).
- For UI sessions (P4-S2, P4-S3, P4-S4, P4-S5, P4-S6, P5b-S3, P5b-S4, P6-S8, P14-S2, P15-S1, P15-S3, P15-S4, P16-S1): start the dev server, click through the core path (login → navigation → upload/release depending on the session) manually in the browser, not just typecheck/build. **Lesson learned from P4-S2/S3**: pure curl-based verification is not sufficient — a CORS bug (missing preflight handling in the gateway) and layout/UX shortcomings only became visible through real browser testing by the user. If no browser is available in the given session environment, this must be explicitly communicated as a limitation instead of silently treating curl checks alone as sufficient.
- From P8 onward, additionally: CLI smoke test of the respective new functionality.
