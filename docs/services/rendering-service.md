# rendering-service

**Responsibility:** Rendering/preview + renditions (Concept 3.7/2.4) — automatically generates permanently persisted previews/renditions for new document versions and provides on-demand rendering functions (watermarking, PDF export, document redaction).
**Concept Reference:** 3.7, 2.4
**Own Postgres schema:** `rendering` (`rendition`).

## API

| Method | Path | Description |
|---|---|---|
| `GET` | `/renditions?document_id=...&version_number=...&status=...` | Generated renditions/previews for a version (`version_number` optional — without it: all versions of the document) — since **P19-S8** `rendering.read`-gated. Since **Post-Roadmap Phase 20 Session 7**, `document_id` is also optional (previously required) and a new `status` filter was added — without `document_id` this returns a cross-document list, the basis for the new Admin UI view of `failed_permanent` renditions ([ADR 0083](../adr/0083-admin-ui-processing-failures-visibility.md)), and stays behind the coarse, service-wide `rendering.read` check (no single document to scope against). **With** a `document_id` (Phase 50 Session 3): checked against that document's own `document.read` instead — see "Per-Document Permission (Phase 50 Session 3)" below |
| `GET` | `/renditions/{id}` | Single rendition (metadata) — 404 on unknown `id`; since **P19-S8** `rendering.read`-gated, **since Phase 50 Session 3** checked against the rendition's own `document_id` (`document.read`) instead — see below |
| `GET` | `/renditions/{id}/content` | Bytes of the rendition (proxy to the Storage Service) — 404 on unknown `id`, 409 on status `failed`/`failed_permanent`; since **P19-S8** `rendering.read`-gated, **since Phase 50 Session 3** checked against the rendition's own `document_id` (`document.read`) instead — see below |
| `POST` | `/renditions/{id}/retry` | Manual restart of a `failed_permanent` rendition (since **P20-S4**, [ADR 0080](../adr/0080-rendering-ocr-service-retry-backoff-failed-permanent.md)) — `404` on unknown `id`, `409` if `status != "failed_permanent"`, otherwise an immediate retry for ONLY the affected renderer; `rendering.write`-gated, **since Phase 50 Session 3** checked against the rendition's own `document_id` (`document.write`) instead — see below |
| `POST` | `/render/watermark` | Multipart (`file`: PDF, `value`, optional `stamp_type`/`position`) → on-demand output stamp, returns the stamped PDF directly, **without** persisting it; since **P19-S8** ([ADR 0073](../adr/0073-ocr-rendering-virus-scan-rbac.md)) `rendering.write`-gated. Since **Post-Roadmap Phase 31 Session 6** ([ADR 0117](../adr/0117-output-stamping-qr-barcode-position-export-pipeline.md)): `stamp_type` (`"text"`/`"qr"`/`"barcode"`) and `position` (`"diagonal-center"`/four page corners), see "Output Stamping" below |
| `POST` | `/render/convert-to-pdf` | Multipart (`file`: any `PdfArchiveRenderer`-supported format) → on-demand PDF conversion, same dispatch as the automatic pipeline but without persisting a `Rendition` row; since **Post-Roadmap Phase 28** ([ADR 0107](../adr/0107-pdf-export-two-pass-merge-subnumbering.md)) `rendering.write`-gated |
| `POST` | `/render/export/document` | Multipart (`file`, `title`, `history_position`, `history`: JSON array) → Pass A of the PDF export feature — converts + merges with the (already document-service-resolved) export history, stamps a local page-number footer; since **Post-Roadmap Phase 28** ([ADR 0107](../adr/0107-pdf-export-two-pass-merge-subnumbering.md)) `rendering.write`-gated |
| `POST` | `/render/export/folder` | Multipart (`titles`: repeated form field, `files`: repeated, each already the output of `/render/export/document`) → Pass B — table of contents, bookmarks, global page-number footer; since **Post-Roadmap Phase 28** ([ADR 0107](../adr/0107-pdf-export-two-pass-merge-subnumbering.md)) `rendering.write`-gated |
| `POST` | `/render/pdf-page-count` | Multipart (`file`: PDF) → `{page_count}`, since **Post-Roadmap Phase 31 Session 4** ([ADR 0115](../adr/0115-document-redaction-genuine-content-removal.md)) — for the redaction UI's page navigation; `rendering.write`-gated |
| `POST` | `/render/pdf-page-image` | Multipart (`file`: PDF, `page_number`) → PNG raster of that page (any PDF, not just scans — see "Document Redaction" below); `rendering.write`-gated |
| `POST` | `/render/redact` | Multipart (`file`: PDF, `regions`: JSON array of `{page_number, x, y, width, height}` fractions) → the PDF with those regions' content genuinely removed (not just covered), returned directly, **without** persisting it; `rendering.write`-gated |
| `POST` | `/render/pdf-tag-check` | Multipart (`file`: PDF) → `{is_tagged: bool, issues: [...]}` (`issues` since P89-S3, see "PDF/UA heuristics" below), since **Post-Roadmap Phase 31 Session 8** ([ADR 0119](../adr/0119-accessibility-pass-badges-gender-neutral-text-tagged-pdf-warning.md)) — `/StructTreeRoot` presence check, see "Accessibility: Tagged-PDF Check" below; `rendering.write`-gated |
| `GET` | `/healthz` | Health check |

The `id` of a rendition is a natural key `{document_id}:{version_number}:{rendition_type}` (see Data Model) — not a random UUID.

## Automatic Rendition Pipeline (2.4) Instead of a Cache

The Rendering Service consumes `document.created` (first version, `version_number` implicitly `1`) and `document.version.created` (check-in, `version_number` in the payload) from the Document Service — both dock in **after** the scan gating from P5-S1, since Document Service only publishes these events after a successful virus scan and successful write (ADR 0010). For each new version:

1. Metadata (`filename`, `content_type`) and original content are obtained via the **Document Service's HTTP API** (`GET .../versions/{n}` and `.../versions/{n}/content` respectively) — the Rendering Service knows neither its data model nor the content-addressed storage key directly (3.1).
2. All rules whose source format matches (`renderers/__init__.py`, see table below) are applied independently — if one fails (e.g. a corrupted `.pdf`), the others are still generated; the failed rule is recorded with `status="failed"` and `error_message` instead of aborting the whole process.
3. Every result is stored permanently via the **Storage Service** (`renditions/{document_id}/{version_number}/{rendition_type}`) — **no** cache/Redis/in-memory storage, as explicitly required by 2.4: resilience must not depend on the functioning of the very renderer it is meant to safeguard.
4. Reprocessing the same version (e.g. NATS redelivery) overwrites the existing row (natural primary key) instead of accumulating duplicates.

**Throughput (P95-S1f):** the consumer used to process one event at a time and fell 229,819 events
behind under the load tests of P95-S1/S1e.
- **Why it was slow:** a small `.txt` upload costs a `soffice` subprocess, about a second and a core.
- **Parallel renditions:** the consumer now processes `DMS_DOCUMENT_CONSUMER_CONCURRENCY` renditions in
  parallel (default 4).
- **Pillow and pypdf work** (thumbnail, image to PDF, archive tagging) runs in a thread
  (`asyncio.to_thread`), so it no longer blocks the event loop and with it the other renditions.
- **Sensor `rendering.consumer.pending`:** how many `document` events the consumer still has to see (not
  yet delivered plus unacknowledged), from `NatsEventBusClient.consumer_pending`.
- **Reused LibreOffice profiles:** most of a small conversion's cost was building a fresh LibreOffice user
  profile, about 960 ms against 200–260 ms with a reused one (measured in the container).
  `convert_via_libreoffice` now takes a profile from a small pool (`_ProfilePool`,
  `DMS_LIBREOFFICE_PROFILES`, default 4). Each profile serves one `soffice` at a time, and a failed or
  timed-out conversion discards its profile.
- **Effect, live:** 3–10 renditions per minute before (with the parallelism alone), 680–814 per minute
  after, while draining a backlog of about 64,000 events.
- **A second replica** would share the durable push consumer only with a queue group, which the client
  doesn't set up today. Not done: parallelism inside one process uses the cores first.

A single broad subject subscription (`document.>`, not two individual subscriptions) with in-handler dispatch by `event_type` — the same pattern as `permission-service/structure_consumer.py`, since a JetStream durable consumer name would be reserved per subscribed subject. Other `document.>` events (metadata update, deletion, force unlock) do not trigger rendering.

### Retry & Backoff (Post-Roadmap Phase 20 Session 4, [ADR 0080](../adr/0080-rendering-ocr-service-retry-backoff-failed-permanent.md))

A `status="failed"` (renderer plugin error) is no longer **immediately terminal** since then: `attempts`
is incremented, `next_retry_at` is set via `compute_backoff_seconds` (`libs/dms-retry`) — a new,
standalone `_rendition_retry_poll_loop` (interval `rendering_retry_poll_interval_seconds`, default
60s) picks up due renditions. **Difference from `ocr-service`**: since a version CAN have MULTIPLE
rendition rows (one per applicable rule), the retry specifically calls back ONLY the one
affected renderer (`renderers.get_renderer_by_type`/`pipeline.retry_rendition`), not the
entire `process_version` rule cascade — otherwise already-successful renditions would be needlessly
regenerated. Only after `max_rendering_attempts` (default 5) unsuccessful attempts does `status` switch to the
true terminal status `failed_permanent`, at which point `POST /renditions/{id}/retry` allows an immediate manual
restart (first resets `attempts`/`error_message`/`next_retry_at`, then performs a genuine new
attempt). Since **Phase 44 Session 3** ([ADR 0164](../adr/0164-maintenance-mode-poll-loop-coverage.md)),
`_rendition_retry_poll_loop` skips its whole tick while system-wide maintenance mode (4.8) is active.

**Retroactive processing on first start**: since no `deliver_new` is set (unlike `permission-service`/`audit-service`), a fresh durable consumer catches up on the entire past event history on its very first start — documents uploaded before this session are thus retroactively fitted with renditions once the service runs for the first time. This is intended behavior (backfill), not a race condition.

## Rendition Rules (Plugin Principle Like Storage Backends, 3.3/3.8)

| Source Format | Target | Renderer | `rendition_type` |
|---|---|---|---|
| Raster images (`image/*`) | PNG thumbnail, max. 256×256 | `ThumbnailRenderer` (Pillow) | `thumbnail` |
| `.docx` | `.txt` text extraction | `DocxTextExtractionRenderer` (python-docx) | `substitute_text` |
| `.pptx` | `.txt` text extraction per slide | `PptxTextExtractionRenderer` (python-pptx) | `substitute_text` |
| `.ods` | `.txt` text extraction per sheet | `OdsTextExtractionRenderer` (odfpy, added later as a bugfix after user feedback — `.ods` previously had no renderer at all) | `substitute_text` |
| `.pdf`/raster images/office formats (`.docx`/`.pptx`/`.xlsx`/`.odt`/`.ods`/`.odp`/`.rtf`/`.txt`) | Universal PDF/A archive copy | `PdfArchiveRenderer` (see below) | `pdf_archive` |
| XML that is an XRechnung (UBL/CII), since P103-S2 | Readable invoice page (PDF/A) | `PdfArchiveRenderer` (see "E-Invoices" below) | `pdf_archive` |
| XML that is an XRechnung, since P103-S2 | `.txt` search text | `EinvoiceTextRenderer` (dms-einvoice) | `substitute_text` |

New rules are added by registering another `Renderer` class in `renderers/__init__.py`, without changing existing code (`RENDERERS` list, `select_renderers()`).

**Deliberate deviations from the concept's example text, the same trade-off as ClamdEngine vs. EicarSignatureEngine in P5-S1/ADR 0010** — real functionality reachable without an external system dependency instead of a placeholder:

- **Image-based/scanned documents were deliberately not served in P5-S2** (they would have needed an OCR text layer as a basis, 3.9) — the follow-up effect from P5-S3 (see section below) closes this gap retroactively.
- **No video transcription plugin**: 2.4 itself calls this optional ("provided a transcription plugin is available") — no transcription engine exists yet, so there is no rule for video formats in this session.

## Universal PDF/A Conversion (5.6, since P7-S3)

Until P5-S2, `PdfArchiveRenderer` only produced an archive copy for already-PDF documents (pure `pypdf` metadata tagging) — the rationale at the time: "LibreOffice headless not reliably available." This assumption was explicitly **corrected** in P7-S3: LibreOffice is in fact installed on the target host (just not on `PATH`) and was verified live against real conversions. User directive from P7-S3 (records disposal, 5.6): **all common document types must be archivable**, PDF/A preferred, plain PDF acceptable as a fallback — no silent "original format" fallback for documents that fail to convert.

`PdfArchiveRenderer.render()` dispatches by source format into three paths:

1. **Already PDF** — unchanged, the existing `pypdf` tagging logic (info metadata, PDF structure tree rewritten).
2. **Raster images** (`.png`/`.jpg`/`.bmp`/`.tiff`/...) — directly via **Pillow** (`Image.save(buffer, format="PDF")`), no new library, faster than a LibreOffice subprocess for the simplest case.
3. **Office/text formats** (`.docx`/`.pptx`/`.xlsx`/`.odt`/`.ods`/`.odp`/`.rtf`/`.txt`) — `renderers/_libreoffice.py` invokes `soffice --headless --convert-to pdf:writer_pdf_Export:{"SelectPdfVersion":{"type":"long","value":1}}` via subprocess (PDF/A-1b export filter, embedded fonts/XMP metadata). Every call gets an isolated `-env:UserInstallation=file://<tmp-profile>` to avoid "another instance running" lock conflicts on parallel calls. Binary path resolution first via `PATH` (`soffice`/`libreoffice`), then known absolute paths (`/opt/libreoffice*/program/soffice`) — covers both the slim Docker image (`apt-get install libreoffice-writer libreoffice-calc libreoffice-impress`) and this dev environment.

If a conversion technically fails (missing binary path, timeout), `_libreoffice.ConversionError` is raised — the rendition gets `status="failed"` with `error_message`, no silent fallback. LibreOffice itself is surprisingly permissive when parsing corrupted input (it even tries to import garbage data with the wrong extension as text, rather than reliably failing) — the only reliably testable failure case is a missing/wrong binary path.

**Still not independently veraPDF-validated**: LibreOffice's own PDF/A export filter is technically more conformant than the previous pure `pypdf` post-processing, but this remains an unchanged limitation, now merely communicated transparently.

**"OG Doc" rebrand (Phase 46 Session 1)**: path 1's `/Producer` metadata string (real, delivered branding embedded into every archival-copy PDF) was hardcoded as `"DMS Rendering Service - PDF-Archivkopie ..."` — corrected to `"OG Doc Rendering Service - ..."`, verified live via a real upload → download of the resulting `pdf_archive` rendition, `pypdf`-read `/Producer` field.

## Separator Sheet for Batch Scanning (P103-S2b, [ADR 0281](../adr/0281-batch-scanning.md))

- **`GET /render/separator-sheet`** (`rendering.read`) returns a one-page A4 PDF
  (`separator_sheet.py`, reportlab).
- **Content:** „TRENNBLATT", a 95-mm QR code with `OGDOC:TRENNBLATT`, a Code 128 with
  `OGDOC-TRENNBLATT` (two codes, so a damaged sheet still separates) and a short instruction.
- **Recognition:** ocr-service recognizes it and removes it from the parts. One sheet serves
  everything; it can be copied.

## E-Invoices (P103-S2, [ADR 0280](../adr/0280-e-invoices.md))

- **The view:** `PdfArchiveRenderer` takes XML (`dms_einvoice.is_xml`). An XRechnung becomes
  `dms_einvoice.to_html` → LibreOffice with the import filter „HTML (StarWriter)" (the new `infilter` of
  `convert_via_libreoffice`) → PDF/A-1b. The XML stays the document; preview, page images, annotations
  and the PDF export use this rendition like an Office file's.
- **Search text:** `EinvoiceTextRenderer` writes `dms_einvoice.to_text` as `substitute_text`, which
  search-service indexes where there's no OCR result.
- **Not every XML:** a file that isn't an invoice raises `NotApplicable` (`renderers/interface.py`). The
  pipeline then records nothing, neither a rendition nor a failure, and a retry returns nothing either.
- **ZUGFeRD PDFs** take the ordinary PDF path; their own text layer goes through OCR.

## Follow-up Effect: OCR Full Text as a `substitute_text` Rendition (P5-S3, 2.4/3.9)

In addition to the `document.>` subscription, rendering-service has consumed `ocr.completed` from the new `ocr-service` since P5-S3 (its own durable name `rendering-service-ocr`, separate from the `document.>` subscription, since both live on different streams — the same `event_bus` client, two subscriptions). For every `ocr.completed` with status `ready`/`needs_review`:

1. Checks via `repository.get_rendition_optional()` whether a rendition already exists for `(document_id, version_number, "substitute_text")` (e.g. generated by `DocxTextExtractionRenderer`/`PptxTextExtractionRenderer`) — if so, does nothing (no duplicate, no unnecessary work).
2. Fetches the OCR full text via HTTP from the OCR Service (`GET /ocr-results/{document_id}:{version_number}`, new `OcrServiceClient`) — `ocr.completed` events deliberately carry only status fields (`version_number`, `status`, `engine`, `average_confidence`), not the potentially large full text itself, to keep NATS payloads and the audit hash chain small.
3. Creates a `substitute_text` rendition if the text is non-empty (`pipeline.process_ocr_text()`) — the same rendition type string as `DocxTextExtractionRenderer`/`PptxTextExtractionRenderer`, consistently treated as "the text-based rendition of this version, regardless of origin."

This closes the gap deliberately left open in P5-S2: scanned/image-based documents now also get a text-based rendition once OCR completes — and, as an intended side effect, so do PDFs with a real text layer, for which previously only the `pdf_archive` archive copy existed, no text extraction.

**Since P5b-S5, tolerant of a missing `ocr-service`** ([ADR 0016](../adr/0016-ocr-configurability-compose-profile-and-live-settings.md)): `ocr-service` is now optionally deployable via a Docker Compose profile (`ocrEnabled`). A legacy `ocr.completed` event from when OCR was still running would otherwise throw an unhandled exception during the HTTP lookup and be redelivered endlessly without ever being processable — `get_full_text()` is therefore now wrapped in `try`/`except` (the same pattern search-service already had beforehand).

## Output Stamping: Text/QR/Barcode, Configurable Position (3.7, extended Post-Roadmap Phase 31 Session 6, [ADR 0117](../adr/0117-output-stamping-qr-barcode-position-export-pipeline.md))

`POST /render/watermark` remains **not** an automatic pipeline step and **not** persisted on its own — a
stamp (e.g. "CONFIDENTIAL", a recipient name, a QR code for paper-trail reconciliation) is typically
either a deliberate one-off action for a specific occasion or, since this session, a configured automatic
step of the export pipeline (see below), never a default step for every uploaded PDF's regular renditions.

`watermark.py`'s original single function (`add_text_watermark`) is generalized into `add_stamp(data, *,
stamp_type, value, position)`:

- **`stamp_type`**: `"text"` (default — same diagonal, semi-transparent, page-centered stamp as before,
  unchanged when `position` is also left at its default), `"qr"` (`qrcode` library, new dependency), or
  `"barcode"` (Code128 via `python-barcode`, new dependency — rendered without its usual printed digits
  below the bars, `write_text=False`, since the small corner footprint has no room for both).
- **`position`**: `"diagonal-center"` (text-only, rotated 45°, unreadable for a scannable code — rejected
  with `422` in combination with `stamp_type="qr"`/`"barcode"`) or one of the four page corners
  (`top-left`/`top-right`/`bottom-left`/`bottom-right`), drawn upright. All three stamp types support the
  corner positions; only `"text"` also supports the diagonal.
- QR/barcode content is generated as a PNG (via Pillow, already a dependency) and embedded with
  reportlab's `drawImage`, then merged into every page via the exact same `pypdf.PdfWriter.merge_page()`
  overlay idiom the original diagonal text stamp already used — no new PDF-mutation technique, just a new
  overlay content type.
- **Validation is the caller's responsibility, not `add_stamp()`'s**: the function stays a lenient, pure
  renderer (same precedent as `export_pdf.build_document_export`'s `history_position` handling) — the
  `stamp_type`/`position` enum check and the diagonal-center/non-text rejection both happen once, at the
  `POST /render/watermark` endpoint.

## Form letters (P102-S5, [ADR 0277](../adr/0277-form-letters.md))

- **`form_letter.py`:** fills a DOCX template with Jinja in its sandbox:
  - the runs of each `{ Feld }` are merged first (Word splits them);
  - `{%p …%}`/`{%tr …%}` control whole paragraphs and table rows;
  - values are XML-escaped, line breaks become Word breaks, ISO dates print German, and `| betrag`
    formats amounts;
  - a missing field prints empty and is reported, and an unclosed placeholder is named.
- **Endpoints:** `POST /render/form-letter/fields` and `POST /render/form-letter` (`values` JSON,
  `output` pdf|docx; header `X-Form-Letter-Missing`).
- **ODT and PDF:** an ODT template is converted to DOCX first (`convert_via_libreoffice(target="docx")`),
  and the PDF comes from LibreOffice.
- **Tests:** `test_form_letter.py` (7).

## Annotations in the PDF Export (P102-S3, [ADR 0275](../adr/0275-document-annotations.md))

- **Endpoint:** `POST /render/export/document` takes an optional form field `annotations` (a JSON list from
  document-service: `page`, `kind`, `rects` in percent, `body`, `color`, `author`, `created_at`,
  `resolved`, `replies`).
- **What it writes:** `annotations_pdf.add_annotations` writes native PDF annotations with PyMuPDF onto
  the converted document before the history pages are merged:
  - highlight, square or text note, each with author, content and date;
  - replies as text notes with `/IRT`, their icon in the right margin.
- **Geometry:** the page as displayed, so rotated pages map through the derotation matrix.
- **Through the pipeline:** the footer pass and the folder merge keep them.
- **Tests:** `test_annotations_pdf.py` (4).

## Output Stamping Wired Into the Export Pipeline (Post-Roadmap Phase 31 Session 6, [ADR 0117](../adr/0117-output-stamping-qr-barcode-position-export-pipeline.md))

`document-service`'s `ExportConfig` (Phase 28) can now enable stamping as an **optional automatic step**
of both `POST /documents/{id}/export` and the combined folder export — this service's role is unchanged:
`document-service` resolves the configured template into a concrete value and calls this service's
existing `POST /render/watermark` on its own already-composed Pass-A export PDF, exactly like an on-demand
caller would. No export-specific stamping logic lives in `rendering-service` — see
`docs/services/document-service.md` "Output Stamping in the Export Pipeline" for the full mechanism
(per-document application inside a folder export, template resolution, the config-write-time validation).

## Document Redaction: Genuine Content Removal (14.2, Post-Roadmap Phase 31 Session 4, [ADR 0115](../adr/0115-document-redaction-genuine-content-removal.md))

`redaction.py` is a deliberately different PDF-mutation technique from `watermark.py`: it uses **PyMuPDF**
(`fitz`), not pypdf/reportlab, because only PyMuPDF's redaction API (`page.add_redact_annot()` +
`page.apply_redactions()`) actually **removes** the covered text/graphics from the content stream —
`watermark.py`'s `page.merge_page()` only overlays a stamp on top of unchanged content. This distinction
is why redaction needs its own module rather than extending the watermark one. `pymupdf` was already a
proven dependency in this project (`ocr-service`, since early phases) — this session adds the identical
version constraint here.

- **`get_page_count()`/`render_page_image()`**: any PDF page can be rasterized this way (`page.get_pixmap()`),
  regardless of whether it has a native text layer or is a scan — unlike `ocr-service`'s page images
  (`OcrResult.page_image_storage_key`), which only exist for the Tesseract-processed subset. Used by
  `document-service`'s redaction-preview proxy endpoints to feed the redaction UI.
- **`apply_redactions()`**: `x`/`y`/`width`/`height` are fractions (0..1) of each page's own dimensions —
  resolution-independent, converted to PDF-point rectangles per page. PyMuPDF's coordinate system is
  top-left-origin, y-grows-downward (verified empirically, matching `ocr_service.text_layer`'s existing
  assumption for the same reason) — no axis mirroring needed against the frontend's percentage-based
  region coordinates.
- Consequence for downstream services: since content is genuinely gone, a redacted copy's later OCR
  pass (native-text-layer extraction or Tesseract) naturally omits the removed text — no separate
  "exclude from search index" mechanism was needed anywhere (see ADR 0115).

## PDF Export: Two-Pass Merge/Bookmark/Sub-Numbering (Post-Roadmap Phase 28, [ADR 0107](../adr/0107-pdf-export-two-pass-merge-subnumbering.md))

`export_pdf.py` owns the PDF export feature's actual mechanics, reusing `watermark.py`'s overlay-merge idiom for footer stamping (a small corner label instead of a diagonal stamp):

- **Pass A** (`build_document_export`, per document): the converted document PDF + a reportlab-rendered export-history table (`render_history_pdf`, fed by document-service from an `audit-service` query, see [ADR 0108](../adr/0108-export-history-as-audit-service-query.md)) are concatenated in the caller-specified order, then stamped with a **local** "i/N" footer, N = this document's own page count — final and stable regardless of whether/how the document is later embedded in a folder export. Since **Post-Roadmap Phase 33 Session 2** ([ADR 0136](../adr/0136-pdf-ua-tag-preservation-on-export.md)): the writer is constructed via `PdfWriter(clone_from=<document reader>)` rather than an empty `PdfWriter()` fed via `.append()` — the former preserves an already-tagged document's `/StructTreeRoot`, the latter never does. See "Accessibility: Tagged-PDF Check" below.
- **Pass B** (`build_folder_export`, folder export only): a table-of-contents section is rendered first (a throwaway probe determines its own page count before the real offsets are known), cumulative page offsets are computed from each document's already-known Pass-A page count, then a **second, independent** global "j/total" footer (different vertical position than the local one) plus a `pypdf.PdfWriter.add_outline_item()` bookmark per document are added.

`POST /render/convert-to-pdf` (on-demand, no persisted `Rendition`) reuses `PdfArchiveRenderer`'s format dispatch directly rather than duplicating it — the same conversion logic the automatic pipeline uses for the `pdf_archive` rendition type. `POST /render/export/document`/`POST /render/export/folder` compose `export_pdf.py`'s functions with that same conversion step.

## Accessibility: Tagged-PDF Check (14.2, Post-Roadmap Phase 31 Session 8, [ADR 0119](../adr/0119-accessibility-pass-badges-gender-neutral-text-tagged-pdf-warning.md))

`is_tagged_pdf(data: bytes) -> bool` (`export_pdf.py`) checks the actual technical basis of a "tagged"
PDF — presence of a `/StructTreeRoot` entry in the document catalog (`pypdf.PdfReader(...).root_object`) —
not merely whether the bytes parse as a PDF at all. Malformed/unparseable input is reported `False`
(untagged) rather than raising, mirroring the same fail-soft posture already used elsewhere in this module
(e.g. `build_document_export`'s lenient `history_position` handling) — a warning path should never itself
become a new failure mode. `POST /render/pdf-tag-check` is a thin wrapper exposing this to `document-service`
(see `docs/services/document-service.md` "Accessibility: Export Warning for Untagged PDFs"), which proxies it
into the export UI. Deliberately **not** a full PDF/UA conformance check — the same documented limitation
category as this service's existing PDF/A-without-veraPDF gap (see "Open Points" below).

**Since Post-Roadmap Phase 33 Session 2** ([ADR 0136](../adr/0136-pdf-ua-tag-preservation-on-export.md)):
a tagged source's `/StructTreeRoot` now actually survives single-document export (`POST
/render/export/document`), closing the gap this check could previously only surface, not fix. The real
root cause, found live during this session's own end-to-end verification, was `PdfArchiveRenderer._tag_pdf`
(the already-PDF passthrough step of the format-conversion dispatch, unrelated despite its name to PDF/UA
accessibility tagging — it marks `/Producer`/`/Title` metadata for the records-disposal archival-copy
feature) — it ran BEFORE `export_pdf.py`'s own merge/stamp pass and unconditionally dropped any existing
struct tree via `PdfWriter()` + per-page `add_page()`. Both this and `build_document_export`'s own merge
now use `PdfWriter(clone_from=<reader>)`, which preserves an already-present struct tree (confirmed
empirically, pypdf 6.14.2) — `.append()`/`.merge()` afterward for additional (untagged) pages does not
clear it. `build_folder_export` (multiple documents combined into one PDF) had, at that point, still been
left **unchanged and still dropping tags** — deliberately: real structure-tree merging across independent
sources needs manual PDF object-graph work pypdf has no built-in feature for, and a partial fix (only the
first document keeping tags) would have been more misleading than the current, consistent behavior. See
ADR 0136 for the full reasoning at the time.

**Since Post-Roadmap Phase 42 Session 4** ([ADR 0158](../adr/0158-multi-document-struct-tree-merge.md)):
that gap is now closed by actually doing the manual object-graph work ADR 0136 declined to attempt —
`export_pdf._merge_struct_trees` clones every tagged source's structure elements into the combined
writer (reusing pypdf's own object-clone cache, which already resolves each element's `/Pg` page
back-reference to the correct already-appended page with no extra code) and renumbers every page's
`/StructParents` with one running counter across all sources into a freshly built `/ParentTree`, since
each source independently numbers its own pages from 0 and would otherwise collide once combined. See
ADR 0158 for the full spec-level mechanism and its one deliberate scope cut.

## PDF/UA heuristics and the offline veraPDF path (P89-S3, [ADR 0236](../adr/0236-pdf-ua-conformance-validation-scoping.md))

ADR 0236 ruled out a veraPDF/JVM integration and named two cheaper steps. Both are built.

**1. Three more checks for a tagged PDF** (`pdf_accessibility_issues`, `export_pdf.py`, pure pypdf).
`/render/pdf-tag-check` returns them as `issues`:

| Code | PDF/UA rule (ISO 14289-1) | Checked as |
|---|---|---|
| `not_marked` | The document declares itself tagged | `/MarkInfo /Marked` is `true` in the catalog |
| `no_lang` | The natural language is specified | a non-empty `/Lang` in the catalog |
| `figure_without_alt` | Figures have alternative text | every `/Figure` structure element has a non-empty `/Alt` or `/ActualText` |

- **Only for tagged PDFs:** an untagged PDF has no structure to judge; its verdict stays `is_tagged: false`.
  `is_tagged_pdf()` keeps its meaning (a structure tree is present) because the export pipeline's tag
  preservation is tested against it.
- **Robust against hostile files:** the structure-tree walk visits each indirect object once (cycles end)
  and stops after 20,000 elements. Unreadable input yields no issues instead of an error.
- **Still an approximation, not conformance:** reading order, tag-to-content correctness, table headers,
  font Unicode mapping and the other roughly 80 machine-checkable rules aren't checked. The user-ui hint
  says "vereinfachte Prüfung, keine PDF/UA-Zertifizierung".
- **Checked against real output:** a LibreOffice tagged export passes all three. In this LibreOffice
  version a default export is tagged too, and passes as well. So the checks don't flag what the platform
  produces itself.

**2. Certified conformance, offline.** For an installation that must prove PDF/UA (or PDF/A) conformance,
for example for an audit, run the veraPDF CLI on exported files, outside OG Doc's request path.
- **Get the files:** export them as usual ("Exportieren" in the user-ui, or
  `POST /api/document-service/documents/{id}/export`).
- **Run veraPDF** on a machine with Java and the veraPDF CLI installed:

```bash
# PDF/UA-1 for one file, as a readable report
verapdf --flavour ua1 --format text export.pdf
# A whole directory of exports, as machine-readable XML
verapdf --flavour ua1 --format xml --recurse exports/ > ua-report.xml
# PDF/A: let veraPDF pick the flavour from the file's own claim
verapdf --flavour 0 --format text export.pdf
```

  The flag names follow current veraPDF releases; `verapdf --help` shows those of the installed version.
- **Check the licence yourself:** ADR 0236 notes that veraPDF's licence wasn't verified there. It is an
  operator tool and isn't shipped with OG Doc.

## Per-Document Permission (Phase 50 Session 3)

Every rendition endpoint used to gate through one coarse, service-wide `_require_rendering_permission`
(`rendering.read`/`.write` on `PermissionServiceClient.ROOT_RESOURCE_ID`) — granted to "everyone" by
default (ADR 0073), so in practice a near-no-op check on most installations. This meant an isolated
document (ADR 0149's `inherit=False`, revoking the default "everyone" grant on that document's own
`ResourceNode`) stayed fully readable/retryable via its renditions regardless — a real bypass of the
document's own access control.

Fixed for the four endpoints that operate on a real, persisted `Rendition` tied to a real `document_id`
(`GET /renditions/{id}`, `GET /renditions/{id}/content`, `POST /renditions/{id}/retry`, and
`GET /renditions?document_id=...` when `document_id` is given): a new `_require_rendition_document_permission`
checks `document.read`/`document.write` against `resource_id=<document_id>` — the SAME per-document
`ResourceNode` `document-service` already anchors the source document to (ADR 0144/0154), not a new
rendering-specific resource type. Renditions don't need their own `ResourceNode`; they piggyback on the
document's existing one, the same way `document-service`'s own redaction-preview endpoints already do
when calling into this service. Since the rendition row (not the caller) is the only place `document_id`
is known for the three single-rendition endpoints, each fetches the row FIRST (resolving `404` for an
unknown `id`) before the permission check can even run — same ordering `document-service`'s own
`_require_document_permission` already established.

**Deliberately left on the coarse check**: `GET /renditions` without a `document_id` (the cross-document
admin view behind `ProcessingFailuresView`, ADR 0083 — there is no single document to scope a check
against) and all eight `/render/*` utility endpoints (`watermark`, `convert-to-pdf`, `pdf-page-count`,
`pdf-tag-check`, `pdf-page-image`, `redact`, `export/document`, `export/folder`) — these take raw
uploaded bytes with no persisted document reference at all; the caller (typically `document-service`
proxying for a UI action) has already checked the source document's own permission before forwarding
bytes here, so there is nothing for rendering-service itself to additionally scope against.

Live-verified against the real running stack: uploaded a real document via `document-service` (real
`ResourceNode` created automatically), confirmed `GET /renditions?document_id=...` succeeds for an
unrelated principal (default "everyone" access, unchanged behavior), then isolated the document
(`PATCH /resources/{id}` `{"inherit": false}`) and confirmed the SAME call now correctly `403`s for that
same unrelated principal — closing the exact bypass this session fixed.

## Backend Integration

- **Document Service** (3.1): `GET /documents/{id}/versions/{n}` (metadata) and `.../content` (original bytes) — no direct access to its schema/storage key. **Since Post-Roadmap Phase 38 Session 4** ([ADR 0149](../adr/0149-teamspace-permission-anchoring-broad-rbac-retrofit.md)): both calls send a fixed `X-DMS-Principal: rendering-service` header — these endpoints previously had no permission check at all.
- **Storage Service** (3.6): `PUT`/`GET /objects/renditions/{document_id}/{version_number}/{rendition_type}` — persistence of all results.
- **OCR Service** (3.9, since P5-S3): `GET /ocr-results/{document_id}:{version_number}` — full-text lookup for the follow-up effect above.

## Events

| Event | Payload | When |
|---|---|---|
| `rendering.completed` | `{version_number, rendition_type, target_filename, status: "ready"\|"failed", error}` | After **every** applied rule — even on `status="failed"`, so the audit trail (5.3) shows failures without gaps too. Also after the OCR follow-up effect (`rendition_type="substitute_text"`). |

Additionally consumed (not published): `ocr.completed` from the OCR Service (see follow-up effect above).

The Audit Service has consumed `rendering.>` since this session (see `docs/services/audit-service.md`).

## Self-Registration (Concept 3.2a)

Registers itself with the registry at startup via `dms-registry-client` — opt-in via `DMS_REGISTRY_SERVICE_BASE_URL`/`DMS_SELF_ADDRESS`.

## Sensors (Concept 10.1)

None yet — follows in Phase 11.

## Tests

- `uv run pytest services/rendering-service/tests` (**103 tests since Phase 50 Session 3** — +2 over the
  previous 101: `test_list_renditions_empty_for_unknown_document` split into
  `test_list_renditions_empty_for_a_document_with_no_renditions` (now creates a real `ResourceNode` for
  its synthetic `document_id` first, via a new `_ensure_document_resource` test helper — `POST
  /resources` is idempotent and ungated) and
  `test_list_renditions_returns_403_for_a_document_without_a_resource_node` (proves a `document_id` with
  no `ResourceNode` at all now fails closed instead of silently returning an empty list); a new
  `test_isolating_a_document_blocks_its_renditions_until_explicitly_granted` mirrors
  `document-service/tests/test_per_document_rbac.py`'s isolation pattern applied to renditions — the
  actual point of this session, proving `GET /renditions/{id}`, `GET /renditions?document_id=...`, and
  `POST /renditions/{id}/retry` all correctly `403` once the underlying document is isolated
  (`inherit=False`), then restoring access via a document-scoped role grant. The two existing
  synthetic-`document_id` retry tests (`test_retry_returns_409_for_a_still_retryable_rendition`,
  `..._for_a_permanently_missing_document...`) also needed `_ensure_document_resource` added, since they
  bypass `document-service` entirely (direct DB fixture via `repository.record_failure`) and would
  otherwise now `403` before reaching the state they actually test. Before that, 101 tests, net +3 since
  **Post-Roadmap Phase 42
  Session 4** ([ADR 0158](../adr/0158-multi-document-struct-tree-merge.md)): `test_export_pdf.py` gained
  a real, navigable structure-tree fixture (`_add_real_struct_tree` — one genuine `/StructElem` linked to
  page 0 via a real `/ParentTree` entry, replacing the old bare-presence-only marker for these specific
  tests) plus a resolution helper (`_resolve_struct_tag_for_page`, walks `/StructParents` ->
  `/ParentTree` -> `/StructElem` exactly like a real assistive-technology consumer would) and 4 new
  tests: a single tagged document now correctly comes out tagged through `build_folder_export` (was
  previously dropped unconditionally, regardless of source count), two independently tagged documents
  (each internally numbering `/StructParents` from 0, as real producers do) are merged into one correctly
  renumbered structure tree with no `/ParentTree` key collision, an all-untagged folder still fabricates
  nothing, and a mixed tagged/untagged folder preserves exactly the tagged document's tag and nothing
  for the untagged one. The old regression-lock test that pinned down the previous "always drops tags in
  `build_folder_export`" behavior was removed (its premise no longer holds) — net +3, not +4, since one
  test was replaced rather than purely added. Before that 98 tests, +5 since **Post-Roadmap Phase 33
  Session 2** ([ADR 0136](../adr/0136-pdf-ua-tag-preservation-on-export.md)): `test_export_pdf.py` (4:
  `build_document_export` preserves a tagged source's struct tree for both `history_position` values,
  leaves an untagged source untagged, and a regression-lock test confirming `build_folder_export` still
  drops tags even for a single already-tagged document — deliberate, not yet another gap) and
  `test_renderers.py` (1: `PdfArchiveRenderer` preserves a tagged source's struct tree through its
  already-PDF passthrough step, the fix's actual real root cause) — before that 93 tests, +6 since
  **Post-Roadmap Phase 31 Session 8** ([ADR 0119](../adr/0119-accessibility-pass-badges-gender-neutral-text-tagged-pdf-warning.md)):
  `test_export_pdf.py` (4, `is_tagged_pdf` against a real, manually-constructed `/StructTreeRoot` catalog
  entry, an untagged PDF, and malformed bytes) and `test_api.py` (2, `/render/pdf-tag-check` against an
  untagged real PDF and garbage input, both reporting `is_tagged: false` rather than an error) — the base
  this session started from was actually 87, not the 59 this doc had last recorded; the doc's count had
  fallen out of sync across the intervening Post-Roadmap Phase 31 sessions (S4 redaction, S6 output
  stamping) that added tests without updating this line, not re-audited further here; before that 59, +13
  since **Post-Roadmap Phase 28** ([ADR 0107](../adr/0107-pdf-export-two-pass-merge-subnumbering.md)): `test_export_pdf.py` (6, `build_document_export`/`build_folder_export`/`render_history_pdf` — local vs. global footer stability, TOC offsets, bookmark page indices) and `test_api.py` (7, `/render/convert-to-pdf`/`/render/export/document`/`/render/export/folder` incl. format-rejection and mismatched-titles/files cases); before that 46, previously 44, +2 since **Post-Roadmap Phase
  20 Session 7** ([ADR 0083](../adr/0083-admin-ui-processing-failures-visibility.md)): `document_id`
  optional in `GET /renditions` — a repository test and an API test confirm the cross-document
  call with the `status` filter, without a `422` being returned; before that 44, +11 since **Post-Roadmap Phase 20 Session 4** — backoff behavior, `list_due_for_retry` filtering, `reset_for_retry` regression test, `process_version`'s `failed_permanent` path, new `/retry` endpoint, new `test_main.py` for `_run_retry_tick`, see [ADR 0080](../adr/0080-rendering-ocr-service-retry-backoff-failed-permanent.md)): renderer behavior against real, in-memory generated files (real PNG/`.docx`/`.pptx`/PDF, no fixture files, no mocks), repository (upsert/overwrite/filter), pipeline (`process_version` directly against the real running Document/Storage Service, incl. error isolation on a corrupted PDF; since P5-S3 additionally `process_ocr_text` for the follow-up effect), API (`/renditions` endpoints, watermarking incl. rejection on an invalid PDF), consumer integration (a real NATS event `document.created`/`document.version.created` triggers real rendering; since P5-S3 additionally `test_ocr_consumer.py` for the `ocr.completed` dispatch incl. duplicate check, with a fake `OcrServiceClient` instead of a real OCR service call; since P5b-S5 additionally a regression test with an `OcrServiceClient` that simulates a connection error — the handler must not crash in that case).
- Verified live against the real stack via the API gateway: upload → automatic thumbnail generation → download of the rendition (correctly downscaled real PNG) → `rendering.completed` visible in the audit trail, hash chain still intact. Since P5-S3, additionally: PDF with a text layer uploaded → OCR Service produces a `native_text_layer` result → rendering-service automatically produces a `substitute_text` rendition with exactly the same full text. Since P7-S3, additionally: a `.txt` file and a real `.docx` file (generated via `python-docx`) converted live via `soffice --headless` into a valid PDF/A-tagged PDF.
- Since P7-S3, additionally `_libreoffice.py` tests (binary path resolution incl. the failure case of a missing binary via `monkeypatch` on `_BINARY_CANDIDATES`) as well as extended `PdfArchiveRenderer` tests for image/office formats.


## Tagged PDFs for what OG Doc generates (P105-S24, [ADR 0286](../adr/0286-accessibility-en-301-549-wcag-21-aa-scoping.md))

`tagged_pdf.py` writes generated pages as semantic HTML and converts them with LibreOffice (`UseTaggedPDF`,
`DisplayPDFDocumentTitle`, no bookmarks). `finalize` then sets `/Lang`, the shown title and `/MarkInfo`.
- **Pages:**
  - the export history sheet and the folder export's table of contents, both German;
  - the separator sheet (codes as figures with alternative text, the Code 128 drawn with PIL);
  - reports via **`POST /render/report-table`** (`{title, headers, rows}`, `rendering.read`). Cells are
    escaped; there is no endpoint taking HTML.
- **Fallback:** each page falls back to its reportlab version if LibreOffice fails, untagged as before.
- **Office conversions:** `convert_via_libreoffice` tags PDF/A output by default (`tagged=True`) and runs
  soffice in `DMS_LIBREOFFICE_LOCALE` (default `de_DE.UTF-8`, the default document language; it was en-US).
  Form letters are titled after their template and keep their language.
- **Exports:**
  - **Merging:** a tagged history sheet is merged with the document's structure tree
    (`_merge_struct_trees`);
  - **Language and title:** the document's `/Lang` is kept, and the export gets its title (folder export:
    „Ordnerexport");
  - **Artifacts:** the page numbers („Seite i von n") and stamps are marked as artifacts.
- **Still an approximation:** `pdf_accessibility_issues` is a heuristic, not veraPDF (ADR 0236).

## Open Points

- **Image-based/scanned documents**: served since P5-S3 via the follow-up effect (text) — a real image rendition (thumbnail) for scanned/image-based PDFs still does not originate in rendering-service itself, only as OCR's own page image (see `docs/services/ocr-service.md`).
- **PDF/A still not ISO 19005 validated** (see above, since P7-S3 at least via LibreOffice's own export filter instead of pure `pypdf` tagging) — an independent veraPDF check is not part of this service.
- **Larger Docker image** due to the LibreOffice installation (since P7-S3) — a deliberate trade-off for the required format coverage (5.6), no way around it without proprietary cloud APIs.
- **No video transcription plugin**: optional per the concept itself, no engine available.
- ~~**Several render/convert/export endpoints read entire uploaded files into memory with no size cap anywhere** (watermark, convert-to-PDF, page-count, tag-check, page-image, redact, export-document, export-folder — all before PDF parsing/rasterization/a real `soffice --headless` subprocess with only a 90s timeout)~~ — **closed in Phase 61 Session 2** ([ADR 0187](../adr/0187-shared-max-upload-size-middleware.md)): `dms_common.MaxBodySizeMiddleware`, `413` above `max_upload_size_bytes` (200 MiB default), applied globally to every route via one middleware registration. Same fix shared with `virus-scan-service`/`storage-service`. **Since Phase 78 Session 2** ([ADR 0230](../adr/0230-gateway-port-perimeter-and-chunked-body-size-bypass.md)): the middleware now also enforces the same cap for a request with no `Content-Length` at all (a genuinely chunked-encoded body) — previously an accepted, documented residual gap.
- ~~**No cleanup of failed renditions**~~ — **fixed in Post-Roadmap Phase 20 Session 4** ([ADR 0080](../adr/0080-rendering-ocr-service-retry-backoff-failed-permanent.md)): automatic retry with full-jitter backoff up to `max_rendering_attempts`, after that `failed_permanent` + manual restart via `POST .../retry` (targeted only at the affected renderer).
- ~~No authorization~~ — **fixed in Post-Roadmap Phase 19 Session 8** ([ADR 0073](../adr/0073-ocr-rendering-virus-scan-rbac.md)): all endpoints now check `rendering.read`/`rendering.write` via `permission-service`. ~~Still open: per 2.4, renditions should inherit the same permissions as the original (fine-grained, document-specific) — the new check is a coarse, service-wide `read`/`write`, not inheritance of the concrete document permission.~~ — **closed in Phase 50 Session 3** for the four `/renditions/*` endpoints, which operate on a real, persisted `Rendition` tied to a real `document_id` — see "Per-Document Permission (Phase 50 Session 3)" below. The eight stateless `/render/*` utility endpoints (raw bytes in, bytes out, no persisted document reference — the caller, typically `document-service` proxying for a UI action, has already checked the source document's own permission before forwarding bytes here) deliberately stay on the coarse, service-wide check — there is no document to scope against.
- **Watermark endpoint deliberately minimal**: fixed diagonal stamp, no ~~position/~~repetition/color configuration. **Position half closed in P31-S6** ([ADR 0117](../adr/0117-output-stamping-qr-barcode-position-export-pipeline.md)): `POST /render/watermark` takes `stamp_type` (`text`/`qr`/`barcode`) and, for QR/barcode, one of four corner `position`s. The text stamp stays diagonal; repetition and color are still not configurable.
- **`is_tagged_pdf()` is a `/StructTreeRoot`-presence check, not full PDF/UA validation** — **settled in
  P89-S3 as a deliberate scope boundary** ([ADR 0236](../adr/0236-pdf-ua-conformance-validation-scoping.md)):
  three further PDF/UA rules are now checked (see "PDF/UA heuristics"), and certified conformance has a
  documented offline veraPDF path; no JVM integration. Original note (Post-Roadmap
  Phase 31 Session 8, ADR 0119) — same documented limitation category as the PDF/A-without-veraPDF gap
  above. ~~The export pipeline itself also still doesn't preserve a tagged source PDF's structure tree
  through conversion~~ — **fixed for single-document export in Post-Roadmap Phase 33 Session 2** ([ADR
  0136](../adr/0136-pdf-ua-tag-preservation-on-export.md)): both `PdfArchiveRenderer._tag_pdf` and
  `export_pdf.build_document_export` now use `PdfWriter(clone_from=...)`, which preserves an existing
  struct tree. ~~**Still open**: `build_folder_export` (multiple documents combined into one PDF) still
  drops every constituent document's tags — deliberately, since preserving more than one independent
  structure tree in a single merged PDF is a genuinely harder problem pypdf doesn't support, and a
  partial fix would be more misleading than the current, consistent behavior.~~ — **closed in
  Post-Roadmap Phase 42 Session 4** ([ADR 0158](../adr/0158-multi-document-struct-tree-merge.md)): pypdf
  still has no built-in multi-source structure-tree merge, but the object graph is plain PDF objects pypdf
  already exposes low-level access to, so `export_pdf._merge_struct_trees` builds the merge by hand —
  cloning each tagged source's `/K` entries (pypdf's own object-clone cache transparently resolves their
  `/Pg` back-references to the already-appended correct page, no manual page remapping needed) and
  renumbering every page's `/StructParents` with one running counter across all sources into a freshly
  built `/ParentTree`, since each source independently numbers its own pages starting at 0 and would
  otherwise collide once merged. See ADR 0158 for the full spec-level rationale and the one deliberate
  scope cut (annotation-level `/StructParent` is not remapped — not produced by this project's own
  rendering pipeline in practice).

## Trusted service reads (P105-S35)

`GET /renditions…` with a `document_id` and `GET /renditions/{id}/content` let a service reading as
itself (`SERVICE_PRINCIPALS`) through without a per-document check — the rule document-service has had
since P94-S3. integration-service needs it to send a PDF rendition after it checked the user's read
right itself. Writes (retry) stay checked.

## Plain text and processing on request (P107-S1, [ADR 0291](../adr/0291-leftover-gaps-search-configuration-audit-keys.md))

- **`PlainTextRenderer`:** plain-text uploads (`.txt`, `.csv`, `.md`, `.log`, or no extension with a
  text content type) get a `substitute_text`. That is their content, as UTF-8 (UTF-8 with or without
  BOM, else Windows-1252), without NUL bytes and cut at 5 MB. A file with another extension stays out,
  even when its bytes look like text (a broken `.pdf`).
- **`POST /renditions/process`** `{document_id, version_number}`, for service principals only: applies
  the rule table to that version now. search-service's full reindex uses it for older plain-text
  versions.
- **Retries pick the right renderer:** several renderers share `substitute_text` (Word, slides,
  spreadsheets, e-invoices, plain text). A retry now chooses by type and source format; before, it
  always took the Word renderer.

## Paper items (P108-S6, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

`document.created` with `medium: "paper"` is skipped: there is no version. The first scan arrives as
`document.version.created` and is rendered as usual.

## Zeichnungsleiste (P109-S4b, [ADR 0293](../adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md) Decision 3)

- **Export sheet:** `POST /render/export/document` takes an optional `signatures` form field (a JSON list
  of closed circulation steps). The history sheet then gets a section „Zeichnungsleiste": step, person
  (with „i.A." or „i.V. für"), outcome, Votum, time, the version seen („Papier" for a paper item).
  The sheet is tagged like the history; the reportlab fallback carries the same table.
- **Archive copy:** `POST /render/signing-strip` (file, title, signatures) appends the Zeichnungsleiste as
  a page of its own - PDF/A-1b and tagged via LibreOffice, with the structure trees merged
  (`export_pdf.merge_sheet`, split out of `build_document_export`), no page footer. Without signatures
  the PDF comes back unchanged.
- **Tests:** `test_api.py` (+2), `test_tagged_pdf.py` (+1).
