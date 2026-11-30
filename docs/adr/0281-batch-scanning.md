# 0281 — Batch scanning: a scan split into its documents by separator sheets and blank pages

**Status:** accepted (P103-S2b, built in the same session)
**Context:** ADR 0209 scoped batch splitting in P72-S1 and recommended a first slice with blank pages
only, barcode sheets later. Nothing was built; the plan for P103 assumed it was (corrected in
P103-S2). This session builds both:
- **Barcode reader:** `zxing-cpp` (Apache 2.0) ships wheels with its own native code, so no system
  library such as `zbar` is needed.
- **Building blocks that exist:** ocr-service already pages through PDFs (PyMuPDF, Pillow);
  document-service has derived documents (`derived_from_*`, `derivation_type`); a service may act on
  behalf of a user (ADR 0240).

User decisions this session:
- after the split the scan goes to the trash;
- blank pages are chosen per batch: simplex or duplex;
- the separator sheet only separates;
- anyone who may upload can ask for a split, by a checkbox.

## Decision 1 — Only on request, at upload

- **The field:** `POST /documents` takes `batch_split`: `simplex`, `duplex` or `separator`.
  - The upload must be a PDF or TIFF (422 otherwise), and not derived from another document.
  - The rest is an ordinary upload: virus scan, quota, permissions.
- **Hand-over:** the mode travels in the `document.created` event. Without the field nothing changes,
  so an ordinary multi-page document is never split.
- **user-ui:** the checkbox „Stapelscan in einzelne Dokumente trennen" appears only for a PDF or TIFF,
  and only where untyped documents may go, because the parts come without a type. With it come the
  mode select and „Trennblatt zum Ausdrucken". Type, draft and signature are hidden.

## Decision 2 — What separates

ocr-service reads the scan instead of OCR'ing it (it would go to the trash anyway). Each page is
rendered at 100 dpi:
- **Separator sheet:** a page with OG Doc's code (QR or Code 128, `OGDOC:TRENNBLATT`) is a boundary
  and is removed. A sheet fed a little askew is still read.
- **Blank page:** no text layer, and at most one written 4-mm block in the inner area.
  - The margins are cropped (8 %), so punch holes and a footer page number don't count.
  - A block is written when 4 % of its pixels are dark, which single scanner specks never reach.
- **Modes:**
  - `simplex`: a blank page is a boundary;
  - `duplex`: a blank sheet (both sides of a page pair) is a boundary, a blank back side only goes;
  - `separator`: blank pages only go.

  Blank pages never end up in a part.
- **Calibration** on generated image-only scans (noise, specks, a hair, punch holes, a skewed sheet):
  - **A median filter against specks was dropped:** it also erased thin print, so a page saying only
    „Seite 2" counted as blank and would have been lost.
  - **The block count keeps even „Ja.":** losing a page with little text weighs more than missing a
    dirty blank page. A hair on a blank back side therefore counts as writing, so that page stays in
    a part and doesn't separate. Separator sheets are the reliable way.

## Decision 3 — Parts as derived documents, the scan to the trash

- **Each part:**
  - a new PDF in the scan's folder, „<Titel> – Teil n";
  - created by ocr-service on behalf of the uploader (`X-DMS-On-Behalf-Of`, so `created_by` is the
    uploader);
  - derived from the scan's version 1 (`derivation_type="batch_split"`).

  Its own `document.created` then brings OCR, renditions and e-invoice recognition (ADR 0280) as
  for any upload.
- **The scan** then goes to the trash on behalf of the uploader. Under four-eyes it waits for approval
  (`pending_approval`). If the trash fails, the scan stays (`kept`), and the split stands.
- **Nothing to split:** with at most one part, the scan stays as uploaded (`unchanged`).
- **Partial failure:** if creating a part fails, the parts made so far stay, the scan stays, and the
  error is recorded. It isn't retried, so no part is made twice.
- **A passing outage:** if document-service can't be reached or answers 5xx while the scan is read,
  nothing is recorded. The error goes up, and NATS delivers the event again with a growing delay. The
  live check found this: the scan was marked failed for good while document-service restarted.

## Decision 4 — The record and the separator sheet

- **`batch_split` table** (ocr-service): mode, status (`running`, `done`, `unchanged`, `failed`), page
  count, parts with their page numbers, removed separator and blank pages, what became of the scan,
  error.
  - `GET /batch-splits/{document_id}` needs read access to the scan.
  - The event `ocr.batch_split.completed` is published.
  - One run per document: a redelivered event finds the record.
- **user-ui:** after the upload the dialog stays open and shows the progress, then the parts with their
  pages, what was removed and where the scan went. The folder reloads.
- **The sheet:** `GET /render/separator-sheet` (rendering-service) is one A4 page: „TRENNBLATT", a
  large QR code, a Code 128 and a short instruction. It can be copied and reused.
- **CLI:** `dms batch-scan upload <file> --folder <id> --mode duplex` (waits and lists the parts),
  `status <id>`, `separator-sheet -o trennblatt.pdf`.

## Consequences

- **Not covered:**
  - separator sheets that set a type or target folder (the user's choice: they only separate);
  - hardware patch codes of scanners (Kodak Patch T);
  - splitting by page count;
  - splitting in folders whose structure admits only typed documents (the option isn't offered
    there);
  - a hot folder or a scanner connection (the CLI command can serve a script).
- **Cost (measured live):** a 99-page batch with 19 separator sheets was split into 20 documents in
  22.7 s. That is about 0.23 s per page, including creating the parts; a 200-page batch takes under a
  minute. At most 2,000 pages per scan.
- **Dependencies:** `zxing-cpp` in ocr-service.
- **Supersedes:** ADR 0209's scoping, built with both slices.
