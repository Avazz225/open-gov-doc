# search-service

**Responsibility:** Full-text index + facet search over document metadata and content (concept 3.7) — indexes documents from metadata events, enriches them with OCR/rendering full text as soon as it becomes available, and filters results according to the actual read permissions of the searching principal. Since P14-S7 (3.7a) with an extended query language (boolean combination with precedence/grouping, phrases, wildcards, fuzzy and proximity search).

**Concept reference:** 3.7, 3.7a
**Own Postgres schema:** `search` (`search_document`).

## API

| Method | Path | Description |
|---|---|---|
| `GET` | `/search?q=...&folder_id=...&object_type_id=...&created_by=...&created_after=...&created_before=...&registered=...&attr.{name}[.gte\|.lte]=...&limit=&offset=&sort=` | Search + facet filtering. `q` optional (empty = pure facet navigation), otherwise parsed via the extended query language (see below) — on a syntax error (e.g. a missing closing parenthesis) `400` with a plain-text error message. Requires the `X-DMS-Principal` header injected by the gateway — `401` if missing. **Since Post-Roadmap Phase 35 Session 4** ([ADR 0146](../adr/0146-hand-folder-cross-index-and-work-tray-browsing.md)): `registered=true\|false` filters on the draft/pre-registration lifecycle (ADR 0113) — installation-wide work-tray browsing (`registered=false` lists every still-unregistered document, any folder). **Since Post-Roadmap Phase 36 Session 2** ([ADR 0116](../adr/0116-records-quarantine-destruction-scheduling.md)): a document under active records quarantine is unconditionally excluded from results/facets — no opt-in query param, see "Records Quarantine Awareness" below. |
| `GET` | `/search/facets` | Available object types incl. attribute schema (for the filter UI) |
| `GET` | `/folder-references?folder_id=&document_id=&limit=&offset=` | **Since Post-Roadmap Phase 35 Session 4** ([ADR 0146](../adr/0146-hand-folder-cross-index-and-work-tray-browsing.md)): installation-wide hand-folder reference browse/reverse-lookup (ADR 0118) — permission-filtered per row against each reference's own `folder_id` via `folder.read` (same overfetch-then-batch-check-then-paginate shape as `/search`). `401` without `X-DMS-Principal`. |
| `GET` | `/healthz` | Health check |

## Query Language (3.7a, since P14-S7)

`q` is interpreted via its own, small parser (`query_language.py`, recursive descent over a hand-written tokenizer) instead of the previous direct `websearch_to_tsquery(query)`:

| Syntax | Meaning |
|---|---|
| `word1 word2` | Implicit AND |
| `word1 OR word2` | Disjunction (case-insensitive) |
| `-word` / `NOT word` | Negation |
| `(...)` | Explicit grouping/precedence (precedence otherwise: parenthesis > NOT > AND > OR) |
| `"exact phrase"` | Phrase search (exact word sequence) |
| `"word1 word2"~N` | Proximity search — exactly two words, matches if they occur in either order within `N` words of each other (`N` clamped to a maximum of 20) |
| `word*` | Wildcard/prefix search |
| `word~` / `word~N` | Fuzzy search (typo tolerance via `pg_trgm`), tolerance level `N` ∈ {1,2,3} (1 = strict, 3 = tolerant), default 2 without a number |

`query_compiler.py` translates the resulting AST into SQLAlchemy expressions: without a fuzzy leaf, the whole tree is assembled into ONE `to_tsquery('german', ...)` string (Postgres' own operator algebra handles precedence/grouping, ranking remains a single `ts_rank()` as before this session); as soon as a fuzzy leaf occurs anywhere, it is instead compiled leaf-by-leaf into SQL boolean expressions (mathematically exactly equivalent, see [ADR 0044](../adr/0044-search-query-language-fuzzy-proximity.md) for the rationale), where ranking is a simple sum of independent per-leaf scores. Fuzzy matching uses `pg_trgm`'s `word_similarity()` against `title`/`full_text`, with dedicated trigram GIN indexes (`CREATE EXTENSION IF NOT EXISTS pg_trgm` + two `gin_trgm_ops` indexes, created idempotently in the lifespan like every other ad-hoc schema change in this project).

`attr.*` filters require `object_type_id` (the attribute type is only known via the object-type schema) — without `object_type_id`, an `attr.*` parameter returns `400`.

## Data Model

`search_document`: one entry per **document** (natural key `document_id`, not per version — search reflects the current state, not the history). Fields: `title`, `folder_id`/`folder_name` (denormalized), `object_type_id`, `attributes` (`postgresql.JSONB` — deliberately not the generic `JSON` used by document-service/ocr-service, since JSONB cleanly supports the `->>` operations needed for attribute filters), `current_version_number`, `full_text`, `created_by`/`created_at`/`updated_at`, since **Post-Roadmap Phase 35 Session 4** additionally `registered_at` (nullable, denormalized from ADR 0113's draft/pre-registration lifecycle — powers `registered=` work-tray browsing, see [ADR 0146](../adr/0146-hand-folder-cross-index-and-work-tray-browsing.md)), since **Post-Roadmap Phase 36 Session 2** additionally `records_quarantine_active` (boolean, default `false`, denormalized from ADR 0116's `RecordsQuarantine` — see "Records Quarantine Awareness" below), `indexed_at`, `search_vector` (`TSVECTOR`, GIN-indexed). Soft-deleted documents are **hard-removed from the index** (`DELETE`), not just marked — there is no UX requirement to display deleted hits. Since P14-S7, additionally two trigram GIN indexes on `title`/`full_text` (`gin_trgm_ops`, for fuzzy search, see above).

`search_folder_reference` (**since Post-Roadmap Phase 35 Session 4**, [ADR 0146](../adr/0146-hand-folder-cross-index-and-work-tray-browsing.md)): cross-folder index of `folder-service`'s `FolderDocumentReference` rows ("hand folders", ADR 0118). Composite natural key `(folder_id, document_id)` — deliberately NOT mirroring the source table's own surrogate `id`/soft-remove columns; the source table allows the same document to be referenced into the same folder twice (no uniqueness constraint), but this index is a browse aid, not a system of record, and collapsing duplicate pairs into one row is an accepted simplification. Fields: `folder_name` (denormalized), `added_by`, `added_at` (NOT set locally — travels in the triggering event's payload, since the one endpoint that would offer a full reload, `GET /folders/{id}/document-references`, is itself `folder.read`-gated, unlike every other single-resource `GET` this service reloads from), `indexed_at`.

`search_vector` is computed in `repository.upsert_document()` via a raw SQL `UPDATE` after every flush (`setweight(to_tsvector('german', title), 'A') || setweight(to_tsvector('german', full_text), 'B')`, title hits are weighted higher) — deliberately not a generated Postgres column, so the weighting logic stays visible/testable here instead of being hidden in the DDL.

## Indexing Pipeline

Consumes **four** NATS subject groups via the same `event_bus` client, across three separate durable consumers (no publisher — Search Service publishes no events of its own, the same pure consumer role as audit-service):

- **Provenance filters (P105-S6, ADR 0283):** the index keeps an imported record's legacy system
  (`source_system`, from `provenance.system`) and original date (`original_date`, from
  `provenance.created_at`, else `modified_at`; a naive date as UTC). `GET /search` filters by
  `source_system` (case-insensitive), `original_after` and `original_before`; results carry both
  fields. Columns added by `ADD COLUMN IF NOT EXISTS`. Documents indexed before need a reindex to get
  them.
- **`document.>`** (durable `search-service`): `document.deleted` deletes the index row, and since P105-S3 so does `document.import_discarded` (a discarded import test run's records, hard-deleted without `document.deleted`); `document.created`/`document.version.created`/`document.metadata.updated` trigger `reindex_document()`. **Since Post-Roadmap Phase 35 Session 4**, additionally `document.registered`/`document.promoted` (both change `registered_at`, the latter also `folder_id`) — a work-tray document must disappear from the `registered=false` filter promptly, not just on its next unrelated metadata touch. **Since Post-Roadmap Phase 36 Session 2**, additionally `document.records_quarantine.set`/`.released`/`.auto_deleted` — see "Records Quarantine Awareness" below.
- **`ocr.>` + `rendering.>`** (durable `search-service-text`): `ocr.completed` (status `ready`/`needs_review`) and `rendering.completed` (only `rendition_type=="substitute_text"`, status `ready`) likewise trigger `reindex_document()`.
- **`folder.document_reference.>`** (durable `search-service-folder-references`, **since Post-Roadmap Phase 35 Session 4**, [ADR 0146](../adr/0146-hand-folder-cross-index-and-work-tray-browsing.md)): `.added` upserts a `FolderReference` row (folder name resolved via the ungated `GET /folders/{id}`, `added_at` read from the event payload — see Data Model above), `.removed` deletes it. Deliberately subscribed with `deliver_new=True`, unlike every other consumer in this service — see ADR 0146 for why a first-ever full-history replay would be an unbounded, growing cost for a stream this much older than the consumer, and the resulting scope limit (pre-rollout references aren't backfilled).

**Document events are deliberately thin** (`document.created` only supplies `{title, created_by}`, `document.version.created` only `{version_number, is_conflict, created_by}`, `document.metadata.updated` only `{title}`) — `reindex_document()` reloads the full record via `GET /documents/{id}` on every call, regardless of which event triggered the call.

**Cross-stream backfill race, deliberately resolved via a single code path**: `document.>` and `ocr.>`/`rendering.>` are separate JetStream streams with no ordering guarantee relative to each other — on the very first start of a fresh search-service consumer (no `deliver_new`, replays the complete history), an `ocr.completed` for a document can arrive before its `document.created` has been processed. Since `reindex_document()` reloads the full document state via HTTP in both cases (instead of relying on an already-existing index row), the arrival order is irrelevant — there is only one code path for "what should this document's index row look like right now", not two diverging ones ("create new" vs. "just update text").

**Full-text origin**: the OCR result (`GET /ocr-results` on the OCR Service) is preferred; the `substitute_text` rendition (`GET /renditions` on the Rendering Service, filtered client-side to `rendition_type=="substitute_text"`, since the endpoint itself does not filter by it) is the fallback once neither is available. On a version change (`current_version_number` differs from the already-indexed state), `full_text` is first reset until the new version has received its own OCR/rendering result — no carrying over of stale content.

## Permission Filtering (3.1, critical finding of this session)

**Documents themselves are not permission resources.** `permission-service` only registers folders as `ResourceNode` (`structure_subjects = ["folder.>"]`) — `document-service` never calls `permission-service` anywhere. A search result is therefore checked via its **`folder_id`**, not via `document_id` (documents without a `folder_id` are mapped to the resource `"root"`).

Flow in `GET /search`: `principal_id` is read from the `X-DMS-Principal` header injected by the gateway (JWT `sub`, `services/gateway-service/src/gateway_service/main.py`) — **not** a query parameter, to rule out forgery by the client. The SQL search first runs with an overfetch margin (`(limit+offset) * search_result_overfetch_factor`, hard-capped at `search_result_hard_limit`), since only afterward is it checked via `POST /check/batch` on the Permission Service (new in this session, see `docs/services/permission-service.md`) which of the affected `folder_id`s the principal is allowed to read — unreadable hits are removed from the list (no "locked" marker, since there is no existing UI pattern for that), and only then is pagination applied. **Since Post-Roadmap Phase 39 Session 4** ([ADR 0154](../adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md)): the batch check is against each result's own `document_id` directly, not its `folder_id` — documents are real `permission-service` `ResourceNode`s now, so this closes a latent inconsistency the per-document RBAC retrofit would otherwise have introduced (an admin narrowing one specific document's permission would previously have had no effect on search results, which would still only check the coarser folder).

**Since P61-S3** ([ADR 0188](../adr/0188-config-service-export-gating-search-facet-leak-and-query-limit-clamp.md)): `facet_counts` is computed by `repository.facet_counts_from_readable()`, a pure-Python aggregation over the SAME, already-permission-filtered `readable` list built above — previously a separate, unfiltered SQL `GROUP BY` query genuinely leaked folder names/counts across this same permission boundary (a caller with no access to a folder could still learn its name and how many matching documents it contains via the facet counts, even though the main `results` list correctly excluded it). Accepted tradeoff: since `readable` is itself bounded by `search_result_hard_limit`, facet counts for a query whose true matching set exceeds that cap become an undercount — the same "eventually consistent under a cap" ceiling pagination already has.

## Records Quarantine Awareness (14.2, Post-Roadmap Phase 36 Session 2, [ADR 0116](../adr/0116-records-quarantine-destruction-scheduling.md))

Closes the gap ADR 0116 itself named ("search-service is NOT made quarantine-aware... a quarantined document remains fully findable via search"). `reindex_document()` calls a new `DocumentServiceClient.has_active_quarantine()` (`GET /documents/{id}/has-active-quarantine`, deliberately the ungated variant — a document's own status isn't restricted-visibility content, only bulk listing is, per that endpoint's own docstring) and denormalizes the result onto `records_quarantine_active`. `repository._apply_common_filters()` then **unconditionally** excludes `records_quarantine_active = true` rows from `search()` — no opt-in query parameter exists to see them through this endpoint. **Since P61-S3**, `facet_counts_from_readable()` no longer runs its own query at all (see "Permission Filtering" above) — it inherits the same exclusion transitively, since it only ever aggregates over `search()`'s own already-quarantine-filtered `readable` rows. The installation-wide records-quarantine browsing view added in the same session (`RecordsQuarantineOverviewPane.tsx`, `apps/user-ui`) reads `GET /records-quarantine` directly from `document-service` instead (already gated by `admin.records_quarantine`, already installation-wide with no `document_id` filter — no new search-service endpoint needed for it).

`document.records_quarantine.auto_deleted` needs no special-case handling in the consumer: that particular quarantine-expiry action performs a genuine **hard delete** of the document (`repository.execute_quarantine_auto_delete` → `hard_delete_document`, deliberately never publishing `document.deleted` itself — ADR 0116's own audit-trail rationale) — routing it through the same `reindex_document()` call as `.set`/`.released` works correctly because that function's existing `document_client.get()` call already returns `404` for a hard-deleted document, which the existing "doc is None" branch already routes to `repository.delete_document()`.

## Backend Connection

- **Document Service** (3.1): `GET /documents/{id}` — full metadata state after every event. **Since Post-Roadmap Phase 36 Session 2**: also `GET /documents/{id}/has-active-quarantine` (ADR 0116) — the quarantine flag is a joined `RecordsQuarantine` row, not a column on the document response itself, hence the separate call. **Since Post-Roadmap Phase 38 Session 4** ([ADR 0149](../adr/0149-teamspace-permission-anchoring-broad-rbac-retrofit.md)): `document_client.get()` sends a fixed `X-DMS-Principal: search-service` header — `GET /documents/{id}` previously had no permission check at all.
- **Folder Service** (3.1): `GET /folders/{id}` — denormalization of `folder_name` (no code change needed on Folder Service). **Since Post-Roadmap Phase 35 Session 4**: also the publisher of `folder.document_reference.added`/`.removed` (ADR 0146) — the `added_at` field on the `.added` event's payload is the one Folder Service change this session needed (that endpoint's own reference-listing GET is `folder.read`-gated, so it couldn't be used for a full reload instead). **Since Post-Roadmap Phase 38 Session 4** (ADR 0149): `folder_client.get()` sends the same fixed `X-DMS-Principal: search-service` header — `GET /folders/{id}` previously had no permission check at all.
- **Object-Type Service** (3.1, a pure reference-data service without its own events): `GET /object-types`/`GET /object-types/{id}` — queried synchronously for facet definitions and attribute-filter type resolution (no code change needed).
- **Permission Service** (3.1): `POST /check/batch` — permission filtering, see above.
- **OCR Service** (3.9, P5-S3) / **Rendering Service** (3.7, P5-S2): full-text sources, see indexing pipeline above.

## Why No Audit Extension (deliberately assessed and rejected)

Search Service publishes no events of its own — 5.3 requires auditing of document-processing operations (upload, scan, rendering, OCR), not of read/search operations. `audit-service` therefore remains unchanged.

## Self-Registration (Concept 3.2a)

Registers itself with the registry on startup via `dms-registry-client` — opt-in via `DMS_REGISTRY_SERVICE_BASE_URL`/`DMS_SELF_ADDRESS`.

## Sensors (Concept 10.1)

None yet — follows in Phase 11.

## Tests

- `uv run pytest services/search-service/tests`: repository (upsert/delete, `search_vector` weighting title vs. full text, attribute filters per type — exact string, decimal/date range —, facet grouping), pipeline (`reindex_document` against the real running Document/Folder Service incl. folder-name denormalization, version-change reset, deleted/unknown document), consumer integration (a real NATS event triggers real indexing; an explicit regression test for the cross-stream backfill race — an `ocr.completed` event without a previously processed `document.created` still produces a complete index row), API (`/search`/`/search/facets` incl. real permission filtering against the running Permission Service, `401` without the principal header).
- **Since P14-S7: 56 tests** (previously 21, **+35**) — new `test_query_language.py` (23 pure parser/tokenizer tests without a DB: AND/OR/NOT precedence, grouping, phrases, proximity search incl. word-count/distance validation, fuzzy-level validation, the `E-Mail` hyphen special case, syntax errors), ten new `test_repository.py` cases against real Postgres (boolean AND/OR/NOT, grouping, phrase word order, prefix wildcard, fuzzy — both an actual typo hit and a deliberately too-dissimilar query with no hit even at the strict level —, proximity search incl. a "too far apart" counter-example, `QuerySyntaxError` on an invalid query), two new `test_api.py` cases (`400` on a missing closing parenthesis over HTTP, a fuzzy hit via the full `TestClient` path).
- **Important test finding of this session**: `TestClient(app)`-based tests (API/consumer integration tests) connect via the `DMS_POSTGRES_DSN` environment variable read by the service itself — **not** via `TEST_POSTGRES_DSN`, which only affects the engines built directly in `conftest.py`/repository tests. For an isolated test database, **both** variables must therefore be set, otherwise the real FastAPI app continues to write/read against the live database while the remaining tests are already correctly isolated (observed live in this session: an initial test run without `DMS_POSTGRES_DSN` created a real, harmless but unintended test row in the live `dms` database and caused an assertion against the isolated database to fail — fixed, the row was cleaned up, the test run repeated with both variables: green).
- **Live E2E via the real gateway stack**: a real PDF with a text layer from P5-S3 found via `GET /search?q=Rechnung` incl. correct ranking/snippet; search without the `X-DMS-Principal` header → `401`; a search with a principal that has no folder read permission does not return the document, and it appears after creating a role assignment on `"root"` via the real Permission Service; gateway routing enforces auth like every other service.
- **Additionally verified live since P14-S7**: two real documents uploaded via the gateway (`config-admin`, a real `document.read` role assignment on `"root"`) — prefix wildcard (`Rechnung*`) and fuzzy (typo `Rechnugnswesen~`) match the title; boolean AND/grouped OR/NOT via real HTTP calls; phrase search respects word order (correct order matches, swapped does not); proximity search (`~2`) matches; a deliberately broken query (missing parenthesis) returns `400`. Test documents were then deleted again, confirmed to have disappeared from the index.
- **75 tests since Post-Roadmap Phase 36 Session 2** (previously 71, +4, see "Records Quarantine Awareness" above and [ADR 0116](../adr/0116-records-quarantine-destruction-scheduling.md)): `test_pipeline.py` — `reindex_document` denormalizes `records_quarantine_active` via a real set/release round trip against the live-running `document-service`. `test_repository.py` — `search()`/`facet_counts()` both unconditionally exclude a quarantined row (2 cases). `test_api.py` — `/search` never returns a quarantined document over real HTTP, even when its title would otherwise match. A new session-scoped `_grant_records_quarantine_admin_permission` fixture (`conftest.py`) mirrors the existing `_grant_role_admin_permission` pattern, granting `admin.records_quarantine` to a dedicated test principal so these tests can set/release a real quarantine.
- **71 tests since Post-Roadmap Phase 35 Session 4** (previously 56, +15, see "Indexing Pipeline"/Data Model above and [ADR 0146](../adr/0146-hand-folder-cross-index-and-work-tray-browsing.md)): `test_pipeline.py` — `reindex_document` denormalizes `registered_at` (`None` for a real draft upload, set after a real `POST /documents/{id}/register` round trip). `test_consumer_integration.py` — a real `folder.document_reference.added`/`.removed` round trip against the live-running `folder-service` indexes/deletes the expected row (a real test-sequencing bug found and fixed along the way: firing both HTTP calls before polling raced the two events against the poll's own first check, see ADR 0146 Rationale). `test_repository.py` — `search(registered=True|False|None)` filtering (3 cases), and the new `FolderReference` functions: upsert-then-list, LEFT JOIN onto `search_document` for the title (present/absent), re-adding the same `(folder_id, document_id)` pair overwrites in place rather than duplicating, delete removes the row, `folder_id`/`document_id` filters. `test_api.py` — `/search?registered=false` over real HTTP with permission filtering, `/folder-references` `401` without a principal and permission-filtered to only folders the caller may read (a real `folder.read` grant via the live-running `permission-service`).

- **76 tests since P61-S3** (previously 75, +1, see "Permission Filtering" above and [ADR 0188](../adr/0188-config-service-export-gating-search-facet-leak-and-query-limit-clamp.md)): `test_api.py` — `test_search_facet_counts_exclude_documents_the_principal_may_not_read` (isolated folder, one principal granted `folder.read`, one denied, asserts the denied principal's `facet_counts.folder` omits the isolated folder while the allowed principal's includes it). `test_repository.py`'s two existing `facet_counts` tests updated to call `search()` first and pass its `rows` into the new `facet_counts_from_readable()`.

## Full reindex (P107-S1, [ADR 0291](../adr/0291-leftover-gaps-search-configuration-audit-keys.md))

The index follows events. A **full reindex** catches up what they missed: documents brought back by a
restore, hand-folder references older than the cross-index, folder names changed since indexing, and
plain-text documents uploaded before they got a search text.

- **Start:** `POST /reindex` (202; `409` while one is queued or running), list with `GET /reindex`.
  Both need `admin.monitoring`. Clients: admin-ui „Registry" → „Suchindex", CLI `dms search-index
  rebuild [--wait]`/`status`.
- **Phase `documents`:** pages through document-service's service listing (`/document-versions`)
  and reindexes each document with the consumers' own `reindex_document`, 4 at a time.
  - A current plain-text version without search text gets its renditions from rendering-service
    (`POST /renditions/process`).
  - A failing document is counted (`documents_failed`), and the run goes on.
- **Phase `references`:** pages through folder-service's `/document-references` and upserts every
  active hand-folder reference with its folder's current name.
- **Resumable:** each batch of 200 commits its cursor (`reindex_run`). A loop under
  `dms_db_base.exclusive` works one batch per tick on one replica; a restart or another replica goes
  on from the cursor.
- **Measured** on the development stack: 1714 documents in about four minutes.

## Value lists (P108-S3, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

- **Full text:** `choice_text.attribute_text` puts the keys and labels of a document's `choice` values into
  the search vector with weight C, so a search for „Altstadt" finds a document storing `001`.
  - Object types and lists are read from object-type-service and kept for five minutes.
  - When it can't be reached, the document is indexed without labels (logged) and gets them at its next
    reindex.
- **Filter:** repeated `attr.<choice>=<key>` parameters are one „any of" filter. It matches a single
  stored key and a list holding the key (JSONB `@>`). The attribute parameters are read with
  `multi_items()`.
- A changed label reaches documents at their next reindex (P107-S1's job, or any change to them).
- **Tests:** `test_choice_text.py` (2), two repository tests (filter, label search).

## Contacts (P108-S5, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

- **Index:** `choice_text.attribute_text` adds the names of a `contact` attribute's contacts and of the
  contacts linked to the document (sender, recipient, Beteiligte), read from contact-service's internal
  endpoints as `search-service`. Without contact-service the document is indexed without them.
- **Consumer** (`contact.>`, durable `search-service-contacts`, from now on):
  - `contact.linked|unlinked` on a document re-index it;
  - `contact.updated|merged|anonymized` re-index every document the contact is linked to
    (`GET /internal/contacts/{id}/targets`).
  - A contact only named in an attribute reaches its documents at their next reindex.
- **Tests:** `test_contact_consumer.py` (2).

## Open Points

- **Deep paging under heavy permission filtering is not pagination-stable**: the overfetch margin (fixed factor + hard upper bound) can, for a principal with very restricted folder permissions, make a late page appear emptier than the actually available number of hits — an SQL-side join with the Permission Service is not possible due to 3.1 (no cross-service database access); a fully stable solution would be overengineering for the current scope. `GET /folder-references` (ADR 0146) shares this same limitation, same reasoning.
- ~~**A hand-folder reference created before Post-Roadmap Phase 35 Session 4's rollout is not backfilled into the cross-index**~~ — the full reindex (P107-S1) backfills them. ([ADR 0146](../adr/0146-hand-folder-cross-index-and-work-tray-browsing.md)) — the new consumer subscribes with `deliver_new=True` rather than replaying the "folder" stream's full history, a deliberate choice to avoid an unbounded, ever-growing first-startup cost on an old stream. `folder-service`'s own table remains authoritative and unaffected; only this new cross-installation browse view has the limit. A reference is picked up once it's touched again (re-added).
- ~~No `pg_trgm` fuzzy matching (see ADR 0012) — only exact full-text search via Postgres' stemming logic.~~ Closed in P14-S7 — see "Query Language" above and [ADR 0044](../adr/0044-search-query-language-fuzzy-proximity.md).
- **`attr.*` filters require `object_type_id`** — without a known object type, the attribute type (exact vs. range filter) cannot be resolved.
- **Folder rename does not retroactively update `folder_name`** (a full reindex, P107-S1, refreshes every name) — only on the next re-index of the respective document (an accepted inconsistency, the same pattern as other "eventually consistent, updated on next touch" cases in this system).
- **No further authorization beyond the folder read-permission check** — Search Service was the first service to evaluate the `X-DMS-Principal` header injected by the gateway at all. Until **Post-Roadmap Phase 38 Session 4** ([ADR 0149](../adr/0149-teamspace-permission-anchoring-broad-rbac-retrofit.md)), this made search results MORE restrictive than direct browsing for ordinary content — `folder.read` was a narrow permission nobody held by default, while `folder-service`/`document-service`'s own core CRUD had no check at all, so a document could be fully browsable directly yet invisible in search. That session closed the gap the other way: `folder.read`/`.write`/`document.read`/`.write` are now checked (and granted to "everyone") on both direct access AND search's own row filtering, so ordinary content is now consistently visible in both, while a teamspace's root folder is consistently excluded from both for non-members (`inherit=False`). This service's own filtering logic did not change at all — only what the permission it already checked actually means installation-wide.
- **Proximity search is limited to exactly two words** (since P14-S7, concept wording "two terms") — a general N-word sloppy phrase (like Elasticsearch/Lucene's `"a b c"~5`) was deliberately not built, see ADR 0044.
- **Fuzzy/mixed ranking is a simple sum of independent per-leaf scores** (since P14-S7), no boolean-structure-aware `ts_rank` like in the pure non-fuzzy path — see ADR 0044 "Rationale".
- **`OR`/`NOT` are reserved, case-insensitive keywords** (since P14-S7) — the actual words "or"/"not" cannot be entered directly as search terms, the same limitation as with practically every search language that has boolean keywords.
- **No minimum length for wildcard prefixes** (since P14-S7) — a very short prefix (`a*`) can match many lexemes and is potentially slower; deliberately not artificially restricted (no concept requirement for it).

## Refusals are acknowledged (P94-S3)

`reindex_document` acknowledges an event whose reindex is refused (`403` from document- or folder-service)
instead of re-raising it: asking again wouldn't change the answer, and such events had been redelivered
every 30 s forever. It logs `search_reindex_refused` and counts `search.index.failures`; other errors still
raise for redelivery. Since P94-S3 document-service trusts service reads, so a `403` should no longer occur
for search-service itself. Test: `test_a_refusal_is_acknowledged_not_redelivered_forever`.
