# 0275 — Document annotations: notes and markings on pages, never in the original

**Status:** accepted (P102-S1, scoping; backend built in P102-S2, UI and export in P102-S3 — done)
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

## Built in P102-S2 (backend)

- **document-service:**
  - table `document_annotation` (created by `create_all`) with an extra `anchor_status`
    (`kept` | `found` | `not_found`) for takeovers; helpers in `annotations.py`;
  - `GET /documents/{id}/annotations` (`version`, `q`, `author`, `state=open|resolved`,
    `format=json|w3c`): roots with their replies; each carries `can_edit`, `can_delete` and
    `can_reply`, and the list carries `can_share`, so the UI doesn't repeat the rules;
  - `POST …/annotations`, `POST …/{aid}/replies`, `PATCH …/{aid}` (author only), `DELETE …/{aid}`,
    `POST …/{aid}/resolve|reopen`, `POST …/{aid}/take-over`;
  - `GET /documents/{id}/versions/{n}/pages` (`{page_count, source}` with `source` = `original` |
    `image` | `rendition`) and `…/pages/{p}/image`. PNG, JPEG, GIF and WebP are one page, the image
    itself. Other formats use the ready `pdf_archive` rendition (422 if there is none yet). Page
    images may be cached by the browser for an hour (`Cache-Control: private`): a version never
    changes, so nothing has to be cached on the server.
- **Rights as decided:**
  - an annotation the caller may not see answers 404, as if it didn't exist;
  - a reply to a reply lands on the root;
  - a takeover of someone else's annotation keeps its author and so needs the right to share.
- **Takeover:**
  - re-anchoring uses the newest usable OCR result (`ready`/`needs_review`) of the target version
    from ocr-service, read with the caller's principal;
  - not found means the same place, flagged `not_found`; placing it again by hand (`PATCH rects`)
    sets `kept`;
  - replies go along; a second takeover to the same version is refused (409).
- **Lifecycle:**
  - all endpoints answer 404 while the document is in the trash or in quarantine; the annotations
    reappear with a restore;
  - `hard_delete_document` removes the rows physically, deleted ones included;
  - a redacted copy is a new document and takes none.
- **Events:** `actor` is the principal id, as for every document event. A reply also carries
  `root_author` and `replier_name` for the notification; no event carries the text.
- **permission-service:** `document.annotate` in "everyone", role `domain-admin-annotations`
  (`annotation.moderate`), seed step `p102-s2-document-annotate-for-everyone` (`apply_seed_steps` now
  adds as well as removes).
- **notification-service:** consumes `document.annotation.created` (own durable name on the
  "document" stream). Only a reply by someone else notifies, in-app, use case
  `document.annotation.reply` (placeholders `document_id`, `replier`, `page`, `link`).
- **CLI:** `dms annotations list|add|reply|resolve|reopen|delete|take-over`; `add` places a note,
  since markings need the OCR words from the UI.

**Found live:** for a scan (Tesseract runs), ocr-service embeds a searchable text layer as a version
of its own („OCR: durchsuchbarer Textlayer eingebettet", see the ocr-service docs, „Searchable PDF").
Such an upload soon has a version 2 whose pages look the same, but by Decision 4 an annotation made on
version 1 in the meantime then shows as „zu Version 1". (The live test PDF had under 20 characters of
text and so counted as a scan.) P102-S3 has to decide whether the UI
treats such a text-layer version as the same page geometry (show and take over without asking) or
leaves it at the one-click takeover.

## Built in P102-S3 (user UI and export)

**User decision on the open point from S2:** a version that ocr-service checked in with an embedded
text layer counts as the same pages as the version it was made from. Its annotations show there
directly: no copy, no takeover click. Real new versions keep the one-click takeover.
- **document-service:**
  - `annotations.page_groups(versions)` maps every version to the version whose pages it shows: itself,
    or for a version by `system:ocr-service` the group of the version it is based on;
  - `GET …/annotations?version=n` returns the whole page view, and the list carries `page_groups`;
  - a takeover within one page view is refused (422).
- **Author name:** new column `author_name` (the display name when writing) for the UI and the PDF. The
  id stays the reference.
- **Takeover:** a copy keeps the original `created_at`; `updated_at` says when it was taken over.
- **Placing again:** `PATCH` takes `quote`, so a highlight placed on other words carries their text. The
  UI offers „Neu setzen" for a not-found anchor and for any taken-over annotation of one's own.
- **Export (Decision 6):**
  - `POST /documents/{id}/export?annotations=visible` and `POST /folders/{id}/export?annotations=visible`
    (job column `annotations`);
  - the annotations of the exported version's page view that the exporter may see (for a folder job:
    its creator) go to rendering-service as JSON;
  - the `document.exported` event carries `annotations` and `annotation_count`, and the export history
    shows „exported with annotations".
- **rendering-service** (`annotations_pdf.py`, PyMuPDF):
  - highlight → `Highlight` (one quad per rectangle), area → `Square`, note → `Text` (Note icon);
  - author as title, text as content, creation date; a resolved one ends with „(erledigt)";
  - replies are `Text` annotations with `/IRT` to their annotation, their icon in the right page margin
    at its height;
  - rectangles map from percent of the displayed page through the derotation matrix (rotated pages);
  - written onto the document's own pages before the history pages are merged; history, footer and the
    folder merge keep them.
- **user-ui** (`AnnotationView.tsx`):
  - the preview's „Anmerkungen (n)" button (open ones of the version on screen) swaps the preview for
    the page view;
  - tools: select, mark text (OCR words, one rectangle per line), area, note;
  - zoom 100–300 % in a scrolling page frame, a pager;
  - side list:
    - search, „Alle Versionen" / „Nur diese Version", state;
    - cards with author, date, page, visibility, „zu Version n", „Stelle nicht gefunden",
      „Erledigt";
    - quote, text, replies;
    - actions as the server allows (`can_*`), and „In Version n übernehmen" for an older version's
      annotation;
  - clicking a marking selects its card;
  - the export menu has „Exportieren mit Anmerkungen", the tree/list context menu offers it for
    documents and folders.
