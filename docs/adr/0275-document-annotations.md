# 0275 — Document annotations: notes and markings on pages, never in the original

**Status:** accepted (P102-S1, scoping; built in P102-S2/S3)
**Context:** a user asked for comments and markings on document pages that don't change the original, as
other DMS offer. OG Doc has nothing comparable yet; the one related field is a version's `comment` (an
upload note). There are building blocks:
- the **redaction** (ADR 0115) draws rectangles on server-rasterized page images, in percent of the
  image (`/documents/{id}/redaction-preview/page-count|page-image`, current PDF version only);
- the **preview** lays OCR word boxes over the page, in percent too (`OcrWordOut`: text, left, top, width,
  height);
- the **PDF export** (rendering-service, ADR 0107/0108) assembles document, stamp and export history;
- **group memberships** come from permission-service (`GET /principals/{id}/memberships`).

User decisions this session:
- private notes need only read access, shared ones a right of their own;
- visibility private / group / everyone who may read;
- annotations stay with their version;
- one level of replies.

## Decision 1 — In document-service, one table, W3C-shaped on the way out

An annotation belongs to a document version and shares its lifecycle: trash and restore, purge, legal
hold, quarantine, permission resource. It therefore lives in **document-service**, not in a service of its
own; the volume is small.

Table `document_annotation`:
- **what:** `document_id`, `version_number`, `page` (1-based), `kind` (`highlight` = text marking,
  `area` = rectangle, `note` = pin);
- **where:** `rects` (at most 50 rectangles `{x, y, w, h}` in percent of the page image);
- **text:** `quote` (the marked text, from the OCR words) and `body` (at most 4,000 characters);
- **look:** `color` (a fixed palette of 5);
- **who sees it:** `visibility` (`private` | `group` | `all`), `group_id`;
- **who and when:** `author`, `created_at`, `updated_at`;
- **state:** `resolved_at`/`resolved_by`, `parent_id` (a reply; its parent must be a root, so there is
  exactly one level), `copied_from_id`, `deleted_at`.

`GET …/annotations?format=w3c` returns the same data as W3C Web Annotations: `target.source` = document
and version, `FragmentSelector` with page and `xywh=percent:…`, `TextQuoteSelector` with the quote,
`TextualBody` with the text. Annotations can then be exchanged without a separate storage format.

## Decision 2 — Geometry: percent of the page image of the version's PDF form

- **Page images:** the redaction's preview endpoints are generalized to any version:
  `GET /documents/{id}/versions/{n}/pages` (count) and `…/pages/{p}/image`. The source is the version
  itself if it is a PDF, otherwise its PDF rendition from rendering-service. An image is one page.
  Formats without a PDF form can't be annotated, and the UI says so.
- **Text markings** are made of the OCR word boxes the user selects; their text becomes `quote`. Without
  an OCR result only `area` and `note` are available.
- **Same reference system as redaction and preview:** percent, independent of zoom and image size.

## Decision 3 — Who may see, create, change

- **Seeing:**
  - the document needs `document.read`;
  - then by visibility: `private` only the author, `group` the members of the group (the reader's
    memberships, read once per request), `all` everyone who may read.
  - In a teamspace "all" means the teamspace, since only its members read its documents. A separate team
    level would add nothing.
- **Creating:** `private` needs `document.read`. `group` and `all` need the new right
  `document.annotate`, and for `group` the author must be in the group.
- **Granting `document.annotate`:** it goes where `document.write` already is (the role "everyone" grants
  `document.write` by default, ADR 0149). New installations get it with the role; running ones through a
  one-time seed step (P101-S3a mechanism). Administrators can narrow it like any right.
- **Replies:** they inherit visibility and group from their annotation, and need the same right as
  creating at that visibility.
- **Resolve/reopen:** everyone who may reply.
- **Changing or deleting:** only the author. A shared annotation can also be deleted (not changed) by a
  holder of the new right `annotation.moderate` (role `domain-admin-annotations`). Deleting a root
  deletes its replies.
- **Gates:** the existing scope locks and maintenance mode apply as for every document write.

## Decision 4 — Annotations stay with their version

- **Display:** the page shows only the annotations of the version on screen. The side list also lists
  those of older versions, labelled „zu Version n".
- **Taking one over to a newer version** (one click):
  - it is copied with `copied_from_id`, keeping author, visibility and text;
  - a text marking is re-anchored by searching its `quote` in the OCR words of the same page, then the
    neighbouring pages; an area keeps its position;
  - an anchor that can't be found is flagged („Stelle nicht gefunden"), and the user places it again.
- Nothing moves automatically, so no marking ends up in the wrong place silently.

## Decision 5 — Lifecycle with the document

- **Trash, quarantine, purge:**
  - trashed with the document and restored with it;
  - hidden with it while in quarantine;
  - removed physically when the document is purged (forced deletion or trash expiry);
  - a legal hold keeps both.
- **A redacted copy** (ADR 0115) takes no annotations: they could quote exactly what was removed.
- **Authorship:** a deleted user stays the author as an id; the UI shows „gelöschter Nutzer". Annotation
  texts are business notes, like the document; a GDPR request goes through the existing processes, not
  automatically.

## Decision 6 — Export only as an option, never into the archive

- **The option:** the PDF export (single and folder export) gets `annotations: none | visible`, default
  `none`. `visible` means those the exporting user may see.
- **The form:** rendering-service writes them as **native PDF annotations** (PyMuPDF: highlight,
  rectangle, text note, each with author, date and text, replies as a reply chain). They are visible in
  every PDF reader and can be removed there; the page content stays unchanged.
- **Recorded:** the export history notes the option.
- **Never in the archive:** archive copies (records disposal, PDF/A) and share links never contain
  annotations; the archive keeps the original.

## Decision 7 — Search, audit, notifications

- **No full-text index:** visibility per row would need a row filter per hit in search-service. The
  document view searches its own annotations instead (filter by text, author, state). A personal list
  „Meine Anmerkungen" can come later.
- **Audit events:** `document.annotation.created|updated|deleted|resolved|reopened` (reply = `created`
  with `parent_id`).
  - **Payload:** annotation id, version, page, kind, visibility, group, text length; **never the text**.
    Private notes are personal, and the audit trail is read by many.
  - **Retention:** the standard class (`document.*`, ADR 0274).
- **Notifications:** a reply notifies the author of the root annotation (in-app, through
  notification-service). Mentions (`@name`) are left out of this step.

## Consequences

- **Limits:** 4,000 characters per text, 50 rectangles per annotation, 1,000 annotations per document
  version.
- **Cost:** page images for annotating are rendered per version and page and cached like the redaction
  preview. The first annotation on a large Office document waits for its PDF rendition.
- **Not covered:** freehand drawing, stamps as an image, mentions, a full-text search over annotations,
  annotating non-PDF formats without a rendition.
- **Plan:**
  - **S2, backend:** table, endpoints, visibility filter, right and seed step, version takeover with
    re-anchoring, lifecycle hooks, events, W3C output, generalized page images;
  - **S3, user UI and export:** markings and notes in the preview, side list with filters and replies,
    takeover, export option in rendering-service.
