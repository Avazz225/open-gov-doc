# ocr-service

**Responsibility:** Text recognition including word bounding boxes for image-/PDF-based documents (Concept 3.9) — automatically detects whether a document needs OCR at all (existing usable text layer yes/no), feeds the future Search Service (P5-S4) as well as a follow-on effect in the Rendering Service, and delivers word positions for position-accurate text highlighting in the preview (user feedback after P5-S2).

**Concept reference:** 3.9
**Own Postgres schema:** `ocr` (`ocr_result`, `ocr_config`).

## API

| Method | Path | Description |
|---|---|---|
| `GET` | `/ocr-results?document_id=...&version_number=...&status=...` | OCR results for a version (`version_number` optional — without it: all versions of the document) — since **P19-S8** gated by `ocr.read`. Since **Post-Roadmap Phase 20 Session 7**, `document_id` is also optional (previously required) and a new `status` filter was added — without `document_id` this returns a cross-document list, the basis for the new Admin UI view of `failed_permanent` results ([ADR 0083](../adr/0083-admin-ui-processing-failures-visibility.md)). **Since Phase 60 Session 1** ([ADR 0183](../adr/0183-federation-hub-callback-ssrf-and-ocr-service-document-idor.md)): WITH `document_id`, checks the caller's own `document.read` on it instead, see "Authorization" below |
| `GET` | `/ocr-results/{id}` | Single OCR result (full text, word bounding boxes, confidence) — 404 on unknown `id`; since **P19-S8** gated by `ocr.read`. **Since Phase 60 Session 1**: `document.read` on the result's own `document_id` instead, see "Authorization" below |
| `GET` | `/ocr-results/{id}/page-image?page_number=...` | A page image, rasterized by the OCR Service itself (PDFs only, see below; `page_number` optional, default `1`) — 404 on unknown `id` or outside the valid page range, 409 if no standalone page image exists (raster image case); since **P19-S8** gated by `ocr.read`. **Since Phase 60 Session 1**: `document.read` on the result's own `document_id` instead, see "Authorization" below |
| `GET` | `/config` | Current configuration (`max_word_count`, `batch_size`, `allowed_content_types`, `updated_at`) — creates the default row on the very first call (P5b-S5); since **P19-S8** gated by `ocr.read` |
| `PUT` | `/config` | Updates `max_word_count`/`batch_size`/`allowed_content_types`, takes effect on the next processed document without a restart (Admin UI "OCR Settings"); since **P19-S8** ([ADR 0073](../adr/0073-ocr-rendering-virus-scan-rbac.md)) gated by `ocr.write` |
| `POST` | `/ocr-results/{id}/retry` | Manual restart of a `failed_permanent` result (since **P20-S4**, [ADR 0080](../adr/0080-rendering-ocr-service-retry-backoff-failed-permanent.md)) — `404` on unknown `id`, `409` if `status != "failed_permanent"`, otherwise an immediate reprocessing attempt; gated by `ocr.write`. **Since Phase 60 Session 1**: `document.write` on the result's own `document_id` instead, see "Authorization" below |
| `POST` | `/ocr-results/{id}/reviewed` | **Since Phase 45 Session 3**: connector-call callback from the `ocr_review.bpmn` review workflow, fired by `workflow-service` once a human completes the Manual Task — `404` on unknown `id`, `409` if `status != "needs_review"`, otherwise flips `status` back to `"ready"` and records `reviewed_at`/`reviewed_by`. Deliberately **ungated** (no `X-DMS-Principal` check) — `workflow-service`'s `_handle_connector_task` sends no principal header at all, same precedent as migration-service's own `/transfers/{id}/steps/*` connector-call targets |
| `GET` | `/batch-splits/{document_id}` | **Since P103-S2b** ([ADR 0281](../adr/0281-batch-scanning.md)): how a batch scan was split (status, parts with pages, removed separator and blank pages, what became of the scan); `document.read` on the scan; 404 while nothing is recorded |
| `GET` | `/healthz` | Health check |

The `id` of an OCR result is a natural key `{document_id}:{version_number}` (see Data Model) — unlike rendering-service, there is deliberately only one authoritative result per version here, no discriminator for multiple rules.

## Authorization (Phase 60 Session 1, [ADR 0183](../adr/0183-federation-hub-callback-ssrf-and-ocr-service-document-idor.md))

`GET /ocr-results` (with `document_id`), `GET /ocr-results/{id}`, `POST /ocr-results/{id}/retry`, and `GET /ocr-results/{id}/page-image` previously checked only the coarse, "everyone"-granted `ocr.read`/`ocr.write` — any caller could read the full text/confidence/pages of, or retry, ANY OCR result regardless of the underlying document's own per-document ACL. `rendering-service` had the identical bug shape, closed at Phase 50 Session 3 with `_require_rendition_document_permission` — `_require_ocr_document_permission` mirrors it verbatim: checks the caller's own `document.read`/`.write` against `resource_id=result.document_id` (the SAME per-document `ResourceNode` `document-service` already anchors the document to, ADR 0144/0154), not a new ocr-specific resource type. `GET /ocr-results` WITHOUT `document_id` (the cross-document admin listing) keeps the coarse `ocr.read` check, since there is no single document to check against. Existence (the `OcrResult` row, `404`) is always confirmed before the permission check runs — same ordering convention as everywhere else in this project. **Deliberate consequence**: retrying a `failed_permanent` result whose `document_id` has no `ResourceNode` left at all (never registered, or the document was fully deleted/purged) now `403`s instead of the previous silent `200`/reset-attempts behavior — accepted, since such a retry could never have actually succeeded anyway.

## Automatic OCR Pipeline (3.9)

Consumes `document.created`/`document.version.created` from the Document Service — an identical pattern to rendering-service (one broad `document.>` subscription, in-handler dispatch by `event_type`, backfill on first start). For every new version:

1. Metadata/original content is fetched via the Document Service's HTTP API (no direct access to its schema/storage key, 3.1).
2. **Automatic detection of whether OCR is needed at all** (3.9): for PDFs, an attempt is first made to read the existing text layer directly (PyMuPDF `get_text("words")`) — if page 1 yields at least 20 non-empty characters, the text layer is considered usable and **no** image recognition takes place (`NativeTextLayerEngine`, confidence always 100.0, exact rather than estimated). Otherwise (a scanned PDF without a text layer, or a raster image directly), `TesseractEngine` runs.
3. Other formats (`.docx`, `.pptx`, video, ...) are not supported by any engine — no OCR result is produced, no event (their text extraction is already handled by `DocxTextExtractionRenderer`/`PptxTextExtractionRenderer` from P5-S2).
4. For PDFs, the respective engine path additionally rasterizes **a standalone page image per page** (`raster_dpi=150`) and stores it via the Storage Service — rendering-service produces **no** PDF thumbnails (`ThumbnailRenderer.supports()` only checks `image/*`), so these page images are currently the only image preview for PDFs in the system. For raster images, no standalone page image is produced — the preview uses the already existing `thumbnail` rendition from rendering-service, and OCR delivers the original image's native pixel dimensions as the reference size for the word coordinates.
5. The result is stored durably under the natural key (upsert, idempotent on redelivery) and published as `ocr.completed`/`ocr.failed`.

### Retry & Backoff (Post-Roadmap Phase 20 Session 4, [ADR 0080](../adr/0080-rendering-ocr-service-retry-backoff-failed-permanent.md))

A `status="failed"` result (engine error, unreadable document) is no longer immediately terminal since then: `attempts` is incremented, `next_retry_at` is set via `compute_backoff_seconds` (`libs/dms-retry`, full-jitter backoff) — a new, standalone `_ocr_retry_poll_loop` (interval `ocr_retry_poll_interval_seconds`, default 60s) picks up due results and calls `pipeline.process_version` again. The FIRST attempt remains synchronous in the NATS handler, only the RETRY runs asynchronously, so as not to block the handler. Only after `max_ocr_attempts` (default 5) failed attempts does `status` switch to the real terminal status `failed_permanent`, from which `POST /ocr-results/{id}/retry` allows an immediate manual restart (first resets `attempts`/`error_message`/`next_retry_at`, then a genuine new processing attempt). `status="skipped"` (word ceiling/content-type allowlist) is deliberately unaffected by this — an administrative decision, not a technical error, never eligible for retry. Since **Phase 44 Session 3** ([ADR 0164](../adr/0164-maintenance-mode-poll-loop-coverage.md)), `_ocr_retry_poll_loop` skips its whole tick while system-wide maintenance mode (4.8) is active.

**All pages, not just the first** (bugfix following user feedback, originally only page 1 was supported): `NativeTextLayerEngine`/`TesseractEngine` now process all pages of the document (`OcrExtractionResult.page_images: list[bytes]`, 1:1 with `pages`), and the pipeline stores an image per page. The text-layer availability check (`_native_text_available()`) still only checks page 1 as a heuristic for engine selection — a document therefore counts entirely or not at all as "having a usable text layer"; a page-mixed detection (e.g. page 1 native, page 2 scanned) is not supported.

## Batch Scanning (P103-S2b, [ADR 0281](../adr/0281-batch-scanning.md))

A `document.created` whose payload carries `batch_split` (`simplex`, `duplex`, `separator`; set by
`POST /documents` on the uploader's request) is split instead of OCR'd (`consumer.py` → `batch_split.process`).
- **Analysis** (`batch_split.analyze_page`, pages at 100 dpi):
  - a page carrying `OGDOC:TRENNBLATT` (QR or Code 128, read with `zxing-cpp`) is a separator;
  - a page without a text layer and with at most one written 16-px block (4 % dark pixels) inside 8 %
    margins is blank.
- **Grouping** (`plan`, pure): separators always separate. Blank pages separate in `simplex`; in
  `duplex` only a blank sheet (page pair) separates; in `separator` they never do. Both kinds are
  removed.
- **Parts:** a PDF per part (`insert_pdf` page by page; a TIFF is converted first). Each is created via
  `DocumentServiceClient.create_document` on behalf of the uploader (`X-DMS-On-Behalf-Of`) in the
  scan's folder, as „<Titel> – Teil n", derived from version 1 (`derivation_type="batch_split"`).
- **The scan:** then to the trash (`trash_document`, on behalf). Four-eyes gives `pending_approval`; a
  failure leaves it (`kept`). With at most one part, nothing is created and the scan stays
  (`unchanged`).
- **Record:** table `batch_split` (one row per scan; a redelivered event finds it and stops) and
  event `ocr.batch_split.completed`.
- **Passing outages:** a connection error or 5xx from document-service while reading the scan
  (`_transient`) deletes the row again and re-raises, so the event comes again (`nak` with growing
  delay). Other errors are recorded as `failed`.
- **Tests:** `test_batch_split.py`:
  - generated image-only scans (specks, a skewed separator, punch holes, a page saying „Seite 2");
  - the modes; a TIFF;
  - the run against the DB with a fake document-service: parts, trash, a redelivered event,
    nothing to split, a failing trash.

## Configurability (3.9, P5b-S5, [ADR 0016](../adr/0016-ocr-configurability-compose-profile-and-live-settings.md))

Three knobs required by 3.9, deliberately implemented via two different mechanisms (see ADR for the rationale):

- **`ocrEnabled`** — a Docker Compose profile opt-out, **not** a field in `/config`: `ocr-service` carries `profiles: ["ocr"]`; if the profile (`COMPOSE_PROFILES`, default `ocr`) is not active, the container is never deployed in the first place. `rendering-service`/`search-service` therefore deliberately do not depend on `ocr-service` via `depends_on` and tolerate its absence via their HTTP clients (`get_full_text()`).
- **Maximum word ceiling** (`max_word_count`, `null` = no limit) — before the actual engine call, the word count is **estimated** (`engines.estimate_word_count()`: PDF page count × 250, raster images always count as one page) and compared against the configured limit. If exceeded → `status="skipped"`, event `ocr.skipped`, **no** engine runs (this is the actual purpose: avoiding expensive Tesseract runs on very large scans).
- **Processing batch size** (`batch_size`, default `4`) — a concurrency limit for simultaneously running `process_version()` calls. `NatsEventBusClient.subscribe()` (`dms-eventbus-client`) received a new optional `max_concurrency` parameter for this (default `1`, unchanged for all other consumers); `ocr-service` passes a callable that reads `OcrConfig.batch_size` live from the DB on every message.
- **Content-type allowlist** (`allowed_content_types`, empty = no restriction, since P5d-S1; **default since a further user feedback round is `["application/pdf"]`** instead of empty — OCR should by default only run for PDFs, everything else (especially images) requires deliberate admin approval via `PUT /config`) — this applies **in addition to** the technical `select_engine()` selection: if the list is non-empty, OCR only runs for the content types listed there, e.g. "only `application/pdf`, not `image/tiff`", even though the latter would be technically possible. Checks `metadata.content_type` (determined by the Document Service via sniffing, see `docs/services/document-service.md`) against the list before checking the word ceiling. No match → `status="skipped"`, event `ocr.skipped` with `content_type` instead of `estimated_words` in the payload. The new default only applies to **freshly created** configuration rows (`get_config()`'s first-time creation) — already existing installations with a previously stored `[]` row keep it unchanged until an admin explicitly changes it via `PUT /config`.

All three DB-backed values (`max_word_count`/`batch_size`/`allowed_content_types`) live in the single-row `OcrConfig` table (fixed `id=1`, administrable via `GET`/`PUT /config`) and take effect **without a restart** — unlike every previous `Settings` environment variable in this repo.

## Engine Plugins (3.3/3.8, same principle as storage backends/renderers)

| Engine | When | Confidence | Implementation |
|---|---|---|---|
| `NativeTextLayerEngine` (`native_text_layer`) | PDF with a usable text layer | always `100.0` (exact, not OCR'd) | PyMuPDF `get_text("words")`, scaled from PDF points into pixels of the simultaneously rasterized page image |
| `TesseractEngine` (`tesseract`) | Scanned PDF without a text layer, or a raster image directly | average of the Tesseract word confidences (`0`–`100`) | `pytesseract.image_to_data(..., lang="deu+eng")` |
| PaddleOCR | — | — | **not implemented**, see [ADR 0011](../adr/0011-ocr-tesseract-over-paddleocr.md) |

`select_engine()` (`engines/__init__.py`) picks **exactly one** engine based on text-layer detection (not, like `select_renderers()`, a list of independent rules) — OCR produces one authoritative result per version.

**Deliberate deviation from the concept's example text, the same trade-off as ClamdEngine vs. EicarSignatureEngine (ADR 0010)**: the concept names PaddleOCR as the default engine — `paddlepaddle`, as a complete ML framework (several hundred MB), is not practical in this environment. The actually wired default engine is **Tesseract** (`apt-get install tesseract-ocr tesseract-ocr-deu` in the Dockerfile, `pytesseract` as the Python wrapper) — unlike ClamdEngine (a thin protocol client that was fully implemented), there is no lightweight partial implementation for PaddleOCR that avoids the heavy framework; it is therefore only documented, not built. See ADR 0011 for details.

## Searchable PDF Instead of a Plain Scan (User Feedback)

User feedback (an assumption that turned out to be wrong upon investigation — OCR never produced a document version, only its own `OcrResult` rows): the actual underlying wish was a genuine, previously missing feature — a scan without a usable text layer should get a new, **searchable** PDF version (the original + original bytes remain unchanged as the preceding version), instead of only delivering word coordinates for the existing overlay.

- **Mechanism** (`text_layer.py`, `embed_text_layer()`): embeds Tesseract's recognized words as an **invisible text layer** (`page.insert_text(..., render_mode=3)`, PDF standard text render mode 3 — exactly the principle `ocrmypdf` also uses to embed its OCR text layer) at the correct positions into a copy of the original PDF bytes. Tesseract's word boxes are in pixel coordinates at `raster_dpi` (default 150) — conversion to PDF points via `scale = 72 / raster_dpi`, the same coordinate origin (top left, y grows downward) in pixmap and PDF page, no axis mirroring needed. The page's visible appearance remains unchanged — only its searchability changes.
- **New version instead of a new rendition** (a follow-up question at session start, the user chose the recommended option): `document_client.create_version()` checks in the changed bytes via `POST /documents/{id}/versions` — 1:1 the same pattern as `signature_service.document_client.checkin_signed_version()` (ADR 0025: processing that actually changes PDF bytes produces a new version server-side instead of overwriting the original version). `created_by="system:ocr-service"`, `comment="OCR: searchable text layer embedded"`.
- **Only for PDFs, not for images** (a follow-up question at session start): for raster images there is no equivalent "invisible text layer in image format" concept. Images keep their format unchanged; their recognized text instead remains available via `OcrResult.full_text`, which `PreviewPane.tsx` has, since the same round, additionally displayed as its own, clearly separate text extract next to the image (see `docs/services/user-ui.md`).
- **Two real bugs found during testing, both fixed before the live rollout:**
  1. A page with no recognized words at all (`extraction.pages` without a single word, e.g. a genuinely empty test page) still got a new, pointless version with an empty text layer — discovered because exactly such a test fixture PDF, in `signature-service`'s own test suite, threw off its version-number assumptions (the `ocr-service` container keeps running live during **other** services' test runs and processes every uploaded PDF, even from foreign test suites). Fix: the embedding now only runs if at least one word was recognized (`has_recognized_words`).
  2. **Missing termination of the reprocessing cycle for short recognized text**: the newly created version itself triggers `document.version.created` again and is reprocessed. The original assumption was that `_native_text_available()`'s character threshold (`min_native_text_chars=20`) would reliably end this after one pass, since the new version then has real text. Observed in reality: a single short word (under 20 characters) was not enough — the invisibly embedded words do not change the pixels Tesseract sees on re-rastering, so `TesseractEngine` ran a second time, recognized the same visible word again, and embedded a **second** copy of it, until the threshold was exceeded only by that — with even shorter text, this would have continued indefinitely. Fix: `VersionMetadata` now additionally carries `created_by`; the embedding does not run if the version currently being processed already originates from `system:ocr-service` itself (`OCR_SERVICE_ACTOR` sentinel) — an explicit, content-independent lock instead of relying on an incidental character threshold.
- **Known, accepted edge-case limitation from bug 2**: for very short recognized text (under the 20 characters of `min_native_text_chars`), the new version produced by text-layer embedding remains, on reprocessing, with an `OcrResult` of `engine="tesseract"` (not `"native_text_layer"`), even though it technically already has a real, searchable text layer — `PreviewPane.tsx`'s engine switch would, for this narrow case, still show the page-image overlay instead of the native view. For real, multi-line scans (well over 20 characters), this case does not occur; accepted as a deliberate, documented boundary rather than eliminated with additional complexity (e.g. a dedicated "already embedded" marker independent of the character threshold).

## `needs_review` Workflow Integration (3.9, Phase 45 Session 3)

3.9 optionally envisions manual review as a BPMN process step for low confidence values. Originally deferred (P5-S3/P6-S1) since the Workflow Engine did not yet exist — closed in Phase 45 Session 3, now that it has existed since Phase 6. `average_confidence < 70.0` still sets `status="needs_review"` exactly as before, **without** blocking the document's availability (unlike the virus scan, ADR 0010 — Rendering/OCR are always non-blocking side effects) — additionally, `pipeline.process_version()` now starts a real BPMN instance for it.

**`resources/ocr_review.bpmn`** (bundled, idempotently uploaded on startup via `WorkflowServiceClient.ensure_process_definition()`, same pattern as migration-service's own bundled process definitions): Start → Manual Task ("OCR-Ergebnis pruefen") → Service Task (`taskType=connector_call`, `serviceUrl=__SELF_BASE_URL__/ocr-results/{ocr_result_id}/reviewed`) → End. `start_instance()` sets `business_key` to the OCR result ID (`{document_id}:{version_number}`) and `initial_data` to `{document_id, ocr_result_id, average_confidence}` — visible to a reviewer via `reviewer-ui`'s already-existing, fully generic `GET /tasks` inbox (`TaskList.tsx`), **no reviewer-ui code change was needed** for this to work: the task's `business_key` column already shows which OCR result it's about, and the existing free-form "Data (JSON)" field on task completion is exactly the payload the connector call forwards on to `POST /ocr-results/{id}/reviewed` (so typing e.g. `{"reviewed_by": "alice"}` there records the reviewer).

Startup bootstrap: `_ensure_review_workflow_permission()` idempotently self-assigns the default `domain-admin-config` role (`admin.object_config`) to this service's own technical principal `system:ocr-service` — the same role/bootstrap pattern as migration-service's `_ensure_config_admin_permission`, needed because `POST /process-definitions` requires it. `POST /process-definitions/{id}/instances` itself only needs `workflow.write`, which the "everyone" group already grants by default (ADR 0074) — no extra bootstrap needed for that call.

**Deliberate simplifications**: (1) the workflow trigger is unconditional whenever a fresh `process_version` run ends in `needs_review` — no guard against a rare NATS-redelivery double-trigger for the exact same version, since `needs_review` results are never automatically reprocessed (only `failed` ones are, via the retry poll loop) and a duplicate reviewer-ui task is a harmless UX annoyance, not a data-integrity issue. (2) A failure to start the review instance (e.g. workflow-service transiently unreachable) is logged and swallowed, same "secondary side effect, non-blocking" idiom as the text-layer embedding step - the OCR result itself stays valid either way. (3) No reviewer-facing document/OCR-text preview is linked from the task itself - a reviewer must independently open the document in `user-ui` to actually judge the OCR result before completing the task; `reviewer-ui`'s task table does show the business key (the OCR result ID, which embeds the document ID), so the document is at least identifiable.

## Follow-On Effect in rendering-service (2.4/3.9)

rendering-service additionally subscribes to `ocr.completed` (its own durable name `rendering-service-ocr`, separate from the `document.>` subscription) and produces a `substitute_text` rendition from the OCR full text, provided none exists yet — closing the gap deliberately left open in P5-S2 for scanned/image-based documents (and, as a side effect, also for PDFs with a real text layer, for which there was previously only the `pdf_archive` copy, no text extraction). `ocr.completed` events deliberately carry only status fields, not the potentially large full text itself — rendering-service fetches it afterward via HTTP (`GET /ocr-results/{id}`), to keep NATS payloads and the audit hash chain small. See `docs/services/rendering-service.md` for details.

## Backend Integration

- **Document Service** (3.1): `GET /documents/{id}/versions/{n}` (metadata) and `.../content` (original bytes) — no direct access to its schema/storage key. Since the text-layer feature (see above), additionally write access: `POST /documents/{id}/versions` to check in the text-layer-embedded PDF as a new version (`document_client.create_version()`, same pattern as `signature-service`, which was previously the only caller of this endpoint outside the Document Service itself). **Since Post-Roadmap Phase 38 Session 4** ([ADR 0149](../adr/0149-teamspace-permission-anchoring-broad-rbac-retrofit.md)): all three calls send a fixed `X-DMS-Principal: ocr-service` header — these endpoints previously had no permission check at all.
- **Storage Service** (3.6): `PUT`/`GET /objects/ocr/{document_id}/{version_number}/page-{seitenzahl}.png` — persistence of the standalone PDF page images, one object per page (`OcrResult.page_image_storage_key` only stores the prefix without the page suffix).
- **workflow-service** (7.1, since Phase 45 Session 3): `WorkflowServiceClient` (`workflow_client.py`) — `ensure_process_definition()` at startup, `start_instance()` from `pipeline.process_version()` whenever a result becomes `needs_review`. See "`needs_review` Workflow Integration" above.

## Events

| Event | Payload | When |
|---|---|---|
| `ocr.completed` | `{version_number, status: "ready"\|"needs_review", engine, average_confidence}` | After successful extraction |
| `ocr.failed` | `{version_number, error}` | On an unreadable PDF or an engine exception |
| `ocr.skipped` | `{version_number, estimated_words}` | Estimated word count exceeds the configured ceiling (P5b-S5) — no engine ran |
| `ocr.skipped` | `{version_number, content_type}` | Content type is not on the allowlist (P5d-S1) — no engine ran |
| `ocr.reviewed` | `{version_number, ocr_result_id, reviewed_by}` | **Since Phase 45 Session 3**: a human completed the `ocr_review.bpmn` review workflow (`POST /ocr-results/{id}/reviewed`) |

The Audit Service has consumed `ocr.>` since this session (see `docs/services/audit-service.md`).

## Self-Registration (Concept 3.2a)

Registers itself with the registry on startup via `dms-registry-client` — opt-in via `DMS_REGISTRY_SERVICE_BASE_URL`/`DMS_SELF_ADDRESS`.

## Sensors (Concept 10.1)

None yet — follows in Phase 11.

## Tests

- `uv run pytest services/ocr-service/tests` (**60 passed + 9 skipped since Phase 60 Session 1** — RBAC
  coverage for the four now-document-scoped endpoints (see "Authorization" above):
  `test_list_ocr_results_unregistered_document_is_403`,
  `test_get_ocr_result_without_document_permission_is_403`,
  `test_download_page_image_without_document_permission_is_403`; renamed and re-asserted
  `test_retry_for_an_unregistered_document_is_403` (was `test_retry_for_a_permanently_missing_document_
  resets_attempts_but_stays_failed_permanent`, now expects `403` instead of the previous `200`, see
  "Authorization" above); `test_list_ocr_results_empty_for_unknown_document` changed to use a real,
  freshly uploaded document rather than a literal unregistered `document_id`. Before that, 66 tests since
  Phase 45 Session 3, +5: a repository
  test for `mark_reviewed`, two new API tests for `POST /ocr-results/{id}/reviewed` (`404`/`409`), and a
  new Tesseract-gated pipeline test confirming a real workflow-service instance is started with the
  correct `business_key` for a `needs_review` result — verified against the real, exact live count via
  a full test run (`./scripts/run-tests.sh ocr-service`: 57 passed + 9 skipped, the Tesseract-gated ones
  including the new one verified live in the real Docker container instead, see below). Previously 61
  (this session found the "53" the line previously claimed was itself already stale — several untracked
  additions across intervening sessions had never updated it; not otherwise investigated further, out
  of scope here). +2 since **Post-Roadmap Phase 20
  Session 7** ([ADR 0083](../adr/0083-admin-ui-processing-failures-visibility.md)): `document_id`
  optional in `GET /ocr-results` — a repository test and an API test confirm the cross-document
  call with the `status` filter, without a `422` coming back; before that 51, previously 48, +3 since **Post-Roadmap Phase 20 Session 4**: backoff behavior below/at exhaustion of `max_ocr_attempts`, `list_due_for_retry` filtering, `reset_for_retry` regression test — plus a new `test_main.py`/extended `test_api.py` for the new `/retry` endpoint and `_run_retry_tick`, see [ADR 0080](../adr/0080-rendering-ocr-service-retry-backoff-failed-permanent.md)): engines (`NativeTextLayerEngine`/`TesseractEngine` against real, in-memory generated PDFs/images, `select_engine()` dispatch for all cases including a corrupt PDF, `estimate_word_count()` for multi-page PDF/raster image/broken PDF), **new `test_text_layer.py`** (4 tests, no Tesseract/Document Service dependency — pure `fitz` function tests: embedded text is extractable, whitespace words are skipped, a page index beyond the document does not abort, corrupt PDF bytes raise `fitz.FileDataError` as expected by `pipeline.py`'s try/except), repository (upsert/overwrite/filter, `OcrConfig` default creation including the new `["application/pdf"]` default/update/reset), pipeline (`process_version` directly against the real running Document/Storage Service, including the `DocumentNotFoundError` path without NATS redelivery risk, the `skipped` path for a low configured word ceiling or a content type not covered by the `allowed_content_types` allowlist including a counter-check, as well as **four new Tesseract-gated tests**: a scan with recognizable text really gets a new, text-layer-embedded version with `created_by="system:ocr-service"`; an empty scan PDF with no recognizable words gets **no** new version; the newly created version itself is **not** embedded a second time on reprocessing (a regression test for the endless-reprocessing bug found during testing, see "Searchable PDF" above); a raster image likewise gets no new version despite a Tesseract run), API (including `GET`/`PUT /config`, validation errors for `batch_size` outside `1..64`, persistence of `allowed_content_types`, new `["application/pdf"]` default), consumer integration (a real NATS event triggers real OCR). All five `TesseractEngine`-dependent tests (the original raster-image test plus the four new ones) are marked with `pytest.mark.skipif(shutil.which("tesseract") is None, ...)`, since this development environment itself has no `tesseract` system binary (only the Docker container, see Dockerfile) — verification happens there via live E2E. The `max_concurrency` parameter of `NatsEventBusClient.subscribe()` continues to be tested independently in `libs/dms-eventbus-client/tests/test_nats_backend.py`.
- **Live E2E against the real gateway stack** (session wrap-up): a real PDF with a text layer uploaded → `native_text_layer` result with correct word bounding boxes and a matching page image (834×625 PNG), `average_confidence=100.0` → rendering-service automatically produces a `substitute_text` rendition with exactly the same text → the audit trail shows both `ocr.completed` and `rendering.completed`, the hash chain remains intact. Gateway routing enforces auth (401 without/with an invalid token) like every other service. P5b-S5 additionally: `PUT /config` with a low word ceiling → document upload → `status="skipped"` visible via `GET /ocr-results`.
- **Live E2E for the `needs_review` workflow integration** (Phase 45 Session 3, in the real running Docker container): temporarily allowed `image/png` via `PUT /config`, uploaded a blank PNG → `status="needs_review"` (confidence `0.0`) → confirmed via `GET /instances?business_key=...` on the real running `workflow-service` that an instance actually started, `GET /instances/{id}/tasks` showed the Manual Task with the correct `document_id`/`ocr_result_id`/`average_confidence` in its data → completed the task via `POST /instances/{id}/tasks/{task_id}/complete` with `data={"reviewed_by": "alice"}` → the instance completed (the connector call succeeded synchronously) → `GET /ocr-results/{id}` confirmed `status="ready"`, `reviewed_by="alice"`, `reviewed_at` set. Also confirmed at container startup: `GET /process-definitions?name=ocr_review` shows the bundled BPMN registered, `GET /role-assignments?principal_id=system:ocr-service` shows the self-bootstrapped `domain-admin-config` role assignment.
- **Live E2E for the text-layer embedding** (user feedback round): a synthetic scan PDF (image with text, no native text layer) was really uploaded — the `tesseract` engine recognized the word, and exactly one new version was automatically produced (`created_by="system:ocr-service"`, `comment="OCR: searchable text layer embedded"`), whose content was demonstrably extractable via `fitz`, while the visible pixels remained unchanged. The malfunction actually observed on the first attempt (three versions instead of two, due to the reprocessing bug described above) was re-verified live after the fix — exactly two versions. An uploaded image was correctly skipped with `status="skipped"` under the new default (`allowed_content_types=["application/pdf"]`); after explicit admin approval (`PUT /config`), OCR really ran for it without producing a new version (follow-up decision: images keep their format).

## Acting Identity (P85-S3, [ADR 0240](../adr/0240-acting-identity-from-verified-principal.md))

`POST /ocr-results/{id}/reviewed` (the review workflow's connector callback) records the reviewer from the
acting identity. workflow-service calls it as itself, on behalf of whoever completed the review task
(`X-DMS-On-Behalf-Of`, taken from `dms_last_completed_by`). the former `reviewed_by` body field was removed (P85-S5), and a
call without any principal is a `401`. Before, the route took no principal and read the reviewer from
the body. The `ocr.reviewed` event carries `workflow-service` as `actor` and the reviewer as
`on_behalf_of`.

## Open Points

- **PaddleOCR not implemented**: only the plugin interface allows for it, see ADR 0011.
- ~~**No batch-scan intake splitting and no structured e-invoice extraction**~~ (scoped in Phase 72,
  ADR 0209/0207) — **both built in P103**:
  - **batch scanning** with separator sheets and blank pages here in ocr-service (see „Batch
    Scanning" above, [ADR 0281](../adr/0281-batch-scanning.md));
  - **e-invoices** (XRechnung UBL/CII, ZUGFeRD/Factur-X), recognized on upload in document-service and
    shown by rendering-service ([ADR 0280](../adr/0280-e-invoices.md)). For a pure XML invoice the
    search text comes as a `substitute_text` rendition, so ocr-service needed no change.
- **Text-layer availability is decided based on page 1 only**: `select_engine()` does not check page by page whether a usable text layer exists — a PDF with, e.g., a native page 1 and a scanned page 2 would incorrectly get `NativeTextLayerEngine` for the entire document (page 2 would then have no recognized words). A deliberate simplification, no known use case for it so far.
- ~~**`needs_review` without real workflow integration**~~ — **closed in Phase 45 Session 3**: a real `ocr_review.bpmn` Manual Task workflow instance now starts automatically, see "`needs_review` Workflow Integration" above.
- **No reviewer-facing OCR-text/document preview linked from the review task itself** (Phase 45 Session 3) — a reviewer must independently open the document in `user-ui` to judge the OCR result before completing the task; the task's `business_key` (the OCR result ID, embedding the document ID) is the only identifying information shown in `reviewer-ui`'s generic task table.
- ~~**No automatic reprocessing on permanent `failed`**~~ — **fixed in Post-Roadmap Phase 20 Session 4** ([ADR 0080](../adr/0080-rendering-ocr-service-retry-backoff-failed-permanent.md)): automatic retry with full-jitter backoff up to `max_ocr_attempts`, after that `failed_permanent` + manual restart via `POST .../retry`.
- ~~No authorization~~ — **fixed in Post-Roadmap Phase 19 Session 8** ([ADR 0073](../adr/0073-ocr-rendering-virus-scan-rbac.md)): all endpoints now check `ocr.read`/`ocr.write` via `permission-service`.
- ~~Only the coarse `ocr.read`/`ocr.write` checked, never the underlying document's own per-document ACL — the identical bug `rendering-service` already fixed at Phase 50 Session 3~~ — **closed in Phase 60 Session 1** ([ADR 0183](../adr/0183-federation-hub-callback-ssrf-and-ocr-service-document-idor.md)), see "Authorization" above.
- **Word ceiling is a rough estimate** (P5b-S5): `page count × 250` instead of an exact count — can trigger too early for text-sparse multi-page PDFs and never for text-dense single images (see ADR 0016 for details/rationale).
- **Batch size only limits the number of concurrent calls, not the resource usage per call** — no real worker pool with memory/CPU accounting.
- **`ocrEnabled` is only visible/controllable as a Compose profile** — the Admin UI only shows "reachable"/"not reachable", no toggle (see ADR 0016 for the rationale).
- **Text-layer embedding for very short recognized text (under 20 characters) stays stuck in the overlay fallback** — see "Searchable PDF" above for the rationale; in practice affects no real multi-line scans.
- **No retry/no four-eyes check for the text-layer versioning itself** — a failed `create_version()` call (e.g. network error) is only logged, the scan remains permanently without a searchable version until reprocessing (e.g. by a future retry mechanism, see above) catches up on it.

## Startup bootstrap retries (P95-S1)

The review-workflow bootstrap at startup (self-granting `domain-admin-config` at permission-service, then
`ensure_process_definition` at workflow-service) retries with backoff for about two minutes
(`_bootstrap_review_workflow`). Before, a permission- or workflow-service that was briefly unreachable at
that moment crashed the service, and with no restart policy it stayed down - found when a regression run
had stopped permission-service exactly then. Verified by keeping permission-service down during a
restart: five logged `ocr_review_bootstrap_retry`, then a normal start.

## Paper items (P108-S6, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

`document.created` with `medium: "paper"` is skipped; the first scan (`document.version.created`) is
processed as usual.
