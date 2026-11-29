# 0277 — Form letters: DOCX/ODT templates with `{{ Feld }}`, filled from a case, folder or document

**Status:** accepted (P102-S5, scoping and backend; P102-S6 admin and user UI, CLI and skill recipe — done)
**Context:** a user asked for letters from templates, filled with fields from a case, folder or document,
single or as a series. OG Doc has related but different pieces:
- **„Vorlagen":** folder-structure templates (ADR 0056), not documents;
- **Office add-in:** a library of Office templates, ordinary documents in the root folder „Vorlagen",
  opened in Word and filled by hand (3.3a);
- **rendering-service:** has LibreOffice (PDF/A, ADR 0107);
- **document-service:** knows the origin of a derived document (`derived_from_*`, `derivation_type`,
  `originating_case_id`).

User decisions this session:
- placeholders `{{ Feld }}` in the text;
- a series by objects in a folder, by an uploaded CSV list and by teamspace contacts;
- the result as PDF, on request DOCX;
- templates are documents in the DMS.

## Decision 1 — Templates are documents, registered

- **The template:** an ordinary DOCX or ODT document, versioned and permissioned like any other, e.g. in
  „Vorlagen" as the add-in uses.
- **The registration** (`form_letter_template` in document-service) gives it:
  - a name and a description;
  - where it may be used (`scopes`: case, folder, document);
  - a title pattern for the letters (`Eingangsbestätigung {{ Aktenzeichen }} {{ Name }}`);
  - the default output and an optional object type for the letters.
- **Rights:** registering needs the new right `form_letter.manage` (role `domain-admin-form-letters`).
  Using a template needs read access to its document, so whoever can't read it doesn't see it in the
  list.
- **Versions:** a letter uses the template's current version and records it as its origin. A new version
  of the template applies to the next letters.
- **Removing:** deleting a registration leaves the template document and the letters.

## Decision 2 — `{{ Feld }}` with Jinja in its sandbox, in rendering-service

`rendering_service.form_letter` fills the XML parts of the DOCX (body, headers, footers, footnotes):
- **Placeholders:** `{{ Aktenzeichen }}`, filters (`{{ Name | upper }}`, `| datum`, `| betrag`), inline
  `{% if %}`.
- **Block tags:** `{%p if … %}` / `{%p endif %}` alone in a paragraph remove whole paragraphs;
  `{%tr for p in Positionen %}` / `{%tr endfor %}` alone in a table row repeat rows.
- **Safe:** Jinja's `SandboxedEnvironment`, so a template can't reach Python objects.
- **Values:** XML-escaped; a line break in a value becomes a Word line break, so an address block keeps
  its lines.
- **Word's split runs:** Word often stores a typed placeholder in several runs (spell check, edits). The
  runs of each placeholder are merged into its first run before rendering, keeping its formatting.
  Typographic quotes and XML entities inside a placeholder are read as plain quotes.
- **Dates and amounts:** an ISO date prints as `20.12.2026`; `| betrag` gives `1.234,50`.
- **Mistakes:** a missing field prints empty and is reported (`X-Form-Letter-Missing`). An unclosed
  placeholder is named as typed („Ein Platzhalter ist nicht geschlossen: „{{ Name“"), not as the XML
  Jinja sees.
- **ODT:** converted to DOCX by LibreOffice first, so there is one code path.
- **PDF:** made by LibreOffice from the filled DOCX.
- **Endpoints:** `POST /render/form-letter/fields` (the fields a template reads, or why it can't be used)
  and `POST /render/form-letter` (one letter, PDF or DOCX).

## Decision 3 — The fields of a letter

Later ones win:
1. **Helpers:** `heute` and `ersteller`.
2. **The context:**
   - its attributes flat (`{{ Aktenzeichen }}`);
   - the context as `kontext`: `kontext.name`, `kontext.id`, `kontext.kennzeichen`, for a case
     `kontext.vorgangsnummer`, and `kontext.attribute`.
3. **For a series:** the record's fields flat, and the record as `eintrag`.

Data fields are capitalized like attributes and CSV columns:
- a document or folder of a series gives `Titel`, `Name` and `Id` plus its attributes (its own
  attributes win);
- a contact gives `Name`, `Email`, `Telefon` and `Notiz`.

## Decision 4 — Single, series, preview; filed with the origin

- **`POST /form-letters/preview`:** one letter as PDF, filed nowhere. `index` picks the letter of a series,
  and `X-Form-Letter-Count` gives the series' size.
- **`POST /form-letters`:**
  - a single letter is made in the request (201, a completed job);
  - a series becomes a job (202, `GET /form-letter-jobs/{id}`), worked off by a background loop (claimed
    by a conditional update, so replicas don't share a job).
- **Records are resolved when the job is created, with the caller's rights:**
  - only readable documents of the folder;
  - the subfolders folder-service lists for the caller;
  - contacts of a teamspace the caller is a member of;
  - CSV rows (`;`, `,` or tab, first row = field names, at most 1 MB).

  At most 1,000 letters per job.
- **Filing:** each letter is a new document. It goes through the same preparation as an upload (filing
  structure, the optional object type with its required attributes, reference number, retention), and
  then gets its origin:
  - `derived_from_document_id`/`_version_number` = the template version;
  - `derivation_type` = `form_letter`;
  - for a case `originating_case_id`.
- **Where it goes:** beside its context (the folder, or the document's folder). A case has no folder of
  its own, so its letters need a target folder; the letter is then linked to the case (case-service
  checks the caller's rights).
- **A failed letter** (e.g. a required attribute of the object type) is noted in the job and the next one
  made.
- **Events:**
  - `document.created` with the template and the job;
  - `document.form_letter.job.completed` with counts;
  - `document.form_letter.template.created|updated|deleted`.

  They go on the existing „document" stream.

## Consequences

- **Not covered:**
  - a combined print PDF of a series;
  - sending letters (mail, e-post);
  - postal addresses on teamspace contacts (they have name, e-mail, phone only, so a CSV list is the way
    to bring addresses);
  - Word merge fields (MERGEFIELD).
- **Cost:** one LibreOffice conversion per letter (PDF), about a second; a series of 1,000 letters runs for
  minutes in the background.
- **Dependencies:** document-service now calls case-service and teamspace-service (Helm `dependsOn`,
  compose environment).
- **Next:** P102-S6 builds the admin UI for templates, creating letters from a case or folder in user-ui,
  the CLI and a skill recipe.

## Built in P102-S6 (admin UI, user UI, CLI, skill)

- **admin-ui** („Serienbriefe", `form_letter.manage`):
  - **List:** the templates, with the fields each one reads, so a broken placeholder shows in the list
    with its reason.
  - **Form:**
    - the template document from the root folder „Vorlagen" (`GET /form-letter-templates/candidates`:
      the DOCX/ODT documents there that the caller can read), or any document by id;
    - uses, title pattern, default format, object type of the letters, active;
    - a placeholder reference.
- **user-ui** („Brief erstellen …"): in the preview's menu and the tree/list context menu of a document,
  the context menu of a folder, and a case's detail view.
  - **Template:** the dialog offers the templates registered for that kind of context.
  - **Source:**
    - one letter;
    - one per document or subfolder (not for a case, which has no folder);
    - one per row of an uploaded CSV;
    - one per contact of a teamspace.
  - **Target folder:** a small folder chooser, preset with the context's folder; for a case it has to be
    chosen.
  - **Format:** PDF or DOCX.
  - **Preview:**
    - a page image (`page` on the preview: an embedded PDF doesn't show in every browser, many mobile
      ones);
    - paging through the letters of a series and the pages of a letter;
    - the fields without a value;
    - „Als PDF öffnen".
  - **Creating:** a series shows its progress and the letters that failed.
- **Empty values:** an empty value of a record (an empty CSV cell) counts as missing. The preview names it,
  and a context attribute of the same name applies.
- **gateway:** exposes `X-Form-Letter-Count`, `-Missing` and `-Pages` to the browser
  (`expose_headers`).
- **CLI:** `dms form-letters templates|register|fields|preview|create|job`.
- **Skill:** recipe `16-form-letters.md` and reference `form-letters.md` (register, check the fields,
  offer a preview; create letters only when asked).
