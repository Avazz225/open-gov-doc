# document-service

**Purpose:** Documents as the core entity (Concept 2.1) — CRUD, permanent versioning (2.1a, no overwriting/discarding), an editing lock for external editing including force-unlock and conflict copy (4.2). Never holds file content itself — every byte access goes through the Storage Service's HTTP API (3.6).

**Concept reference:** 2.1/2.1a/4.2/3.1/3.6/5.2/5.2a (retention/legal hold/forced deletion, since P7-S1)/5.4b (audit depth for forensic trace, since P7-S2c)/5.6 (records disposal lifecycle fields, since P7-S3)/4.2a (public share link, since P14-S10)/14.2 (classification level, redaction, records quarantine, output stamping, work tray promotion, Post-Roadmap Phase 31 Sessions 3–7)
**Own Postgres schema:** `document` (tables `document`, `document_version`, `document_lock`, `upload_config`, `legal_hold`, `records_quarantine`, `deletion_register_entry`, `retention_config`, `trash_config`, `audit_trace_config`, `audit_trace_role_override`, `share_link_config`, `share_link`, `pseudonymized_attribute`, `resource_backfill_state`)

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/documents` | Create (multipart: `file`, `title`, `created_by`, optional `folder_id`/`object_type_id`/`attributes` as a JSON string, optional `derived_from_document_id`/`derived_from_version_number`/`originating_case_id` for editing copies, see below) — creates a document + version 1. Since P5-S1: `422` on a virus finding, `503` if the virus scan service is unreachable (see below). Since **P5e-S2**: with a reference number generator configured, `attributes["Kennzeichen"]` is assigned server-side; a value sent by the client for this key is discarded (see "Reference Number Generator" below). Since **Post-Roadmap Phase 31 Session 2**: optional `draft` form field skips that assignment, see "Draft / Pre-Registration Lifecycle" below |
| `POST` | `/documents/{id}/register` | Draft → registered transition (Post-Roadmap Phase 31 Session 2, ADR 0113) — assigns the reference number deferred by `draft=true` above. `409` if already registered, `422` on a missing placeholder attribute (same as at creation time), see below |
| `POST` | `/documents/{id}/promote` | Work tray promotion (Post-Roadmap Phase 31 Session 7, ADR 0118) — register (as above) plus an optional move to `target_folder_id`, as one atomic action/event. `409`/`422` same as register; `400` for an unknown target folder (document left untouched, still a draft); see "Work Tray Promotion" below |
| `PUT` | `/documents/{id}/classification-level` | Set/raise a document's classification level (14.2, Post-Roadmap Phase 31 Session 3, ADR 0114) — requires `admin.classification`. `409` on an attempted downgrade, see "Classification Level" below |
| `POST` | `/documents/{id}/classification-level/declassify` | **Since P70-S2** (14.2, ADR 0204): lowers a classification by exactly one rank — requires `admin.declassification`, mandatorily deferred under the four-eyes principle with no synchronous execution path at all, see "Declassification" below |
| `POST` | `/documents/{id}/redact` | Burns the given regions into a new, independent redacted copy (14.2, Post-Roadmap Phase 31 Session 4, ADR 0115) — requires `document.redaction.read` on the original (dedicated permission since ADR 0149, was plain `document.read`), `422` for a non-PDF source, see "Document Redaction" below |
| `GET` | `/documents/{id}/derived` | Documents derived from this one (currently only redacted copies) — the first actual reader of the P6-S3 `derived_from_document_id` field, see below |
| `GET` | `/documents/{id}/redaction-preview/page-count` | Proxies to rendering-service's `/render/pdf-page-count` — requires `document.redaction.read` (dedicated permission since ADR 0149) |
| `GET` | `/documents/{id}/annotations` | Annotations the caller may see, roots with replies (P102-S2, ADR 0275) — `version`, `q`, `author`, `state=open\|resolved`, `format=w3c`; see "Annotations" below |
| `POST` | `/documents/{id}/annotations` | Create a highlight, area or note; `group`/`all` need `document.annotate` |
| `POST` | `/documents/{id}/annotations/{aid}/replies` | Reply (one level; a reply to a reply lands on the root) |
| `PATCH`/`DELETE` | `/documents/{id}/annotations/{aid}` | Change (author) / delete with replies (author, or `annotation.moderate` for a shared one) |
| `POST` | `/documents/{id}/annotations/{aid}/resolve`, `…/reopen`, `…/take-over` | Resolve/reopen a root; copy it to a newer version, re-anchored by its quote |
| `GET` | `/documents/{id}/versions/{n}/pages`, `…/pages/{p}/image` | Page count and page images of any version for annotating: the PDF, an image as one page, or the `pdf_archive` rendition |
| `GET` | `/documents/{id}/redaction-preview/page-image?page_number=...` | Proxies to rendering-service's `/render/pdf-page-image` — requires `document.redaction.read` (dedicated permission since ADR 0149) |
| `GET` | `/documents/{id}/export/accessibility-check` | `{is_pdf, is_tagged, issues}` for the document's current version (`issues` since P89-S3: PDF/UA rules a tagged PDF still breaks, passed through from rendering-service; an older rendering-service yields `[]`) (14.2, Post-Roadmap Phase 31 Session 8, ADR 0119) — requires `document.export.read` (dedicated permission since ADR 0149), same gate as the export action itself; see "Accessibility: Export Warning for Untagged PDFs" below |
| `POST` | `/documents/from-quarantine-release` | Internal creation path exclusively for `virus-scan-service` (2.5/10.3, since P15-S2) — identical fields to `POST /documents` plus `source_scan_id`, but deliberately triggers NO virus scan. `401`/`403` without `X-DMS-Principal`/`quarantine_release_admin_role` (default `dms-admin`). See "Quarantine Area" below and [ADR 0052](../adr/0052-quarantaene-bereich-internal-creation-endpoint-bypasses-rescan.md) |
| `GET` | `/documents?folder_id=...&registered=...` | Non-deleted documents of a folder (since P4-S2, basis for user UI navigation) — an unknown `folder_id` returns `[]`, no 404. `registered` (optional `true`/`false`, Post-Roadmap Phase 31 Session 7, ADR 0118) filters on `registered_at IS (NOT) NULL`; omitted (default), unfiltered — basis for a work-tray view showing only a folder's still-unregistered drafts, see "Work Tray Promotion" below |
| `GET` | `/documents/{id}` | Metadata. Since **P7-S2c**: optionally publishes `document.viewed` on success (forensic trace, 5.4b) — depending on the audit depth configuration, see below. **Since P105-S33** never for the caller `integration-service`, which reads every changed document to match webhook scopes |
| `PATCH` | `/documents/{id}` | Change metadata after the fact (`title`/`attributes`, both optional — since P4-S4, basis for the user UI's metadata panel) — with `object_type_id` set, re-validates against the Object-Type Service, otherwise 400. Since **P5e-S2**: a change to `attributes["Kennzeichen"]` is rejected with `403` unless the `X-DMS-Roles` header contains `dms-admin` (see below). Since **P12-S1**: an optional `folder_id` moves the document to a different folder (400 for an unknown target), see below |
| `DELETE` | `/documents/{id}?deleted_by=...` | Soft delete (`deleted_at` set, metadata retained) — an ungated path, unchanged since P7-S1; no frontend currently calls it (see `POST .../trash` below) |
| `POST` | `/documents/{id}/trash` | Deletion-request workflow for regular users (`deleted_by`, 5.2, since P7-S1c) — optionally gated via the four-eyes principle (action type `document.delete`, independent of `document.force_delete`); response `TrashResult{status: "trashed"\|"pending_approval", document, approval_request_id}`, exact same pattern as `force_release_lock` |
| `GET` | `/documents/deleted?folder_id=...` | Deleted (trashed) documents of a folder (5.2, since P7-S1) — registered before `/documents/{id}` so `"deleted"` is not interpreted as `{id}`. Alternatively `?scope=personal\|admin\|admin_classified` instead of `folder_id` (installation-wide trash, 2.5, since P15-S1), see "Trash Family" below |
| `GET` | `/documents/by-kennzeichen?value=...` | Cross-object-type reference number search (2.5/3.3, since P15-S3) — registered before `/documents/{id}`. Returns a list (`Kennzeichen` is only unique per object type + year, not globally), for the new `mail-connector`, which wants to match incoming mail to a found reference number. **Since P56-S2** ([ADR 0176](../adr/0176-document-service-kennzeichen-lookup-row-level-rbac.md)): `401` without `X-DMS-Principal`, row-level RBAC filtered via `check_batch` (one batched `permission-service` round trip regardless of candidate count) — a document the caller cannot read (e.g. teamspace-isolated, `inherit=False`) is silently omitted from the result, not just individually `403` if fetched directly |
| `GET` | `/documents/checked-out` | **Since P105-S30** ([ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md)): the caller's (`X-DMS-Principal`) own documents with an active lock, read-filtered — CMIS getCheckedOutDocs. Registered before `/documents/{document_id}` |
| `POST` | `/documents/{id}/purge` | Manual, immediate permanent deletion of a document already in the trash (2.5, since P15-S1) — `409` if not in the trash, `403` without the appropriate deletion-administration capability (`admin.deletion`/`admin.deletion_classified`, see ADR 0150/ADR 0133), see "Trash Family" below |
| `POST` | `/documents/{id}/restore` | Restore from the trash (5.2, since P7-S1) — `404` if not deleted, `409` if `TrashConfig.restore_period_days` has already been exceeded |
| `PUT` | `/documents/{id}/retention` | Set retention period/forced-deletion flag (`retention_until`, `full_deletion`, optional `reason`/`notify_email`, 5.2/5.2a, since P7-S1) — `422` if a deletion reason is required (`RetentionConfig.deletion_reason_required`/`ObjectType.deletion_reason_required_override`) and missing |
| `POST` | `/legal-holds` | Set a legal hold (`document_id`, `set_by`, optional `reason`, 5.2, since P7-S1) — overrides any due action until it is released. Since **Post-Roadmap Phase 19 Session 10** ([ADR 0075](../adr/0075-legal-hold-rbac.md)) gated by `admin.legal_hold` (`401`/`403`) |
| `POST` | `/legal-holds/{id}/release` | Release a legal hold (`released_by`) — since **P19-S10** likewise gated by `admin.legal_hold` |
| `GET` | `/legal-holds?document_id=...&active_only=...` | Legal holds of a document |
| `POST` | `/records-quarantine` | Move a document into records quarantine (`document_id`, `set_by`, optional `reason`/`auto_delete_at`, 14.2, Post-Roadmap Phase 31 Session 5, ADR 0116) — requires `admin.records_quarantine`. `404` unknown document, `409` already quarantined, see "Records Quarantine" below |
| `POST` | `/records-quarantine/{id}/release` | Release a quarantine (`released_by`) — likewise gated by `admin.records_quarantine`. `404` unknown entry, `409` already released |
| `GET` | `/records-quarantine?document_id=...&active_only=...` | List quarantine entries — **gated** by `admin.records_quarantine` (unlike `GET /legal-holds`, deliberately, see below) |
| `GET` | `/deletion-register?...` | Read the deletion register (5.2a, since P7-S1) — its own, immediately queryable API, see below. **Since P106-S3** ([ADR 0290](../adr/0290-fault-tolerance-and-kubernetes-hardening.md)): `admin.deletion` or `admin.retention` (`401`/`403`); readable by anyone before |
| `PUT` | `/deletion-register/{document_id}/preservation-note` | P104-S2 ([ADR 0279](../adr/0279-tr-esor-preservation-scoping.md)): archival-service notes the TR-ESOR middleware's answer to deleting the preserved copy (`{note}`, ≤ 1024 characters) on the document's latest entry (`preservation_note`, the only field that changes after an entry is written). Needs `document.disposal_callback`; `404` without an entry |
| `POST` | `/documents/{id}/reconcile-restore-deletion` | Deletion reconciliation after restore (10.4, since P11-S4) — `X-DMS-Roles: dms-admin`, see below |
| `GET`/`PUT` | `/retention-config` | Installation-wide retention configuration (`deletion_reason_required`, `reminder_lead_days`, `deletion_reason_catalog`, since P7-S1, catalog since Post-Roadmap Phase 31 Session 1) |
| `GET`/`PUT` | `/trash-config` | Trash configuration (`restore_period_days`, since P7-S1) |
| `POST` | `/documents/cascade-trash` | Internal service-to-service call from `folder-service` (`folder_ids`, `via_folder_id`, `deleted_by`, 5.2, since P7-S1b) — soft-deletes all active documents in the given folders when their folder is moved to the trash |
| `POST` | `/documents/cascade-restore` | Counterpart to `cascade-trash` (`via_folder_id`) — restores only the documents deleted through that cascade |
| `POST` | `/documents/count-active` | Internal call from `folder-service` (`folder_ids`) — non-empty check before a folder's forced deletion |
| `GET` | `/documents/count-active-total` | Internal call from `license-service` (9.1, since P9-S1) — installation-wide document count without a folder filter, for usage checking |
| `GET` | `/documents/{id}/content` | Content of the current main version. Since **P7-S2c**: optionally publishes `document.downloaded` on success (5.4b), see below. Since **Post-Roadmap Phase 21 Session 3** ([ADR 0086](../adr/0086-html-preview-external-subresource-blocking.md)): for `content_type="text/html"`, external `src`/`href` references are stripped before delivery, see "HTML Preview Hardening" below |
| `GET` | `/documents/{id}/versions` | All versions including conflict copies (2.1a: nothing is ever discarded) |
| `GET` | `/documents/{id}/versions/{n}` | Metadata of a specific version |
| `POST` | `/documents/versions/current/batch` | **New in Phase 50 Session 4**: batch form, always the CURRENT version of each given `document_id` — the fix for `webdav-connector`'s root `PROPFIND` N+1 (`DmsTreeClient.list_children` used to call `GET .../versions/{n}` once per document in a folder listing; now one call for the whole folder, `cmis-connector` benefits too via the same shared SDK). `document.read`-gated per document (`PermissionServiceClient.check_batch`, one `POST /check/batch` round trip against `permission-service` instead of one `/check` per document) — an id that doesn't exist, has no current version, or the caller can't read is simply omitted from the result, not an error |
| `GET` | `/documents/{id}/versions/{n}/content` | Content of a specific version. Since **P7-S2c**: optionally publishes `document.downloaded` on success (`version_number` in the payload). Since **P21-S3** the same HTML neutralization as above |
| `POST` | `/documents/{id}/versions` | Check-in (multipart: `file`, `expected_base_version_number`, `created_by`, optional `comment`) — see conflict detection below. Same virus-scan gating as on creation |
| `GET` | `/documents/{id}/lock` | Current lock or `null` |
| `POST` | `/documents/{id}/lock` | Set a lock (`locked_by`, `session_id`, optional `timeout_seconds`) — 409 on a foreign lock |
| `DELETE` | `/documents/{id}/lock` | Regular unlock (`released_by`) — 403 if not the holder |
| `POST` | `/documents/{id}/lock/force-release` | Administrative force-unlock (`released_by`, optional `reason`) |
| `GET` | `/upload-config` | Read the format whitelist (`allowed_content_types`, since P5d-S1) |
| `PUT` | `/upload-config` | Change the format whitelist - takes effect immediately on the next upload |
| `GET`/`PUT` | `/audit-trace-config` | Base logging depth for the forensic trace (`log_viewed`/`log_downloaded`, default both `true`, 5.4b, since P7-S2c) — see "Audit Depth" below |
| `GET` | `/audit-trace-role-overrides` | All role overrides of the audit depth (5.4b, since P7-S2c) |
| `PUT`/`DELETE` | `/audit-trace-role-overrides/{role}` | Create/change or remove an override for a role (5.4b, since P7-S2c) — `404` on `DELETE` of an unknown role |
| `GET` | `/documents/due-for-archival` | Internal call from `archival-service` (5.6, since P7-S3) — documents with `archive_after <= now AND archived_at IS NULL` |
| `POST` | `/documents/{id}/archive-request` | Manual records-disposal trigger (5.6, since P7-S3) — sets `archive_after` to now if not already due |
| `GET` | `/documents/{id}/archive-status` | Read records-disposal status (`archive_after`/`archived_at`/`archive_format`/`dehydrated_at`, since P7-S3) |
| `GET` | `/documents/{id}/has-active-hold` | Internal call from `archival-service` (5.6, since P7-S3) — an active legal hold blocks dehydration, not archiving itself |
| `GET` | `/documents/{id}/has-active-quarantine` | Ungated (14.2, Post-Roadmap Phase 31 Session 5, ADR 0116) — same shape as `has-active-hold` above |
| `PUT` | `/documents/{id}/archived` | Internal callback from `archival-service` once the archive copy is verified (`archive_format`, since P7-S3) — publishes `document.archived` |
| `PUT` | `/documents/{id}/dehydrated` | Internal callback from `archival-service` after the live storage copy has been removed (since P7-S3) — publishes `document.dehydrated` |
| `PUT` | `/documents/{id}/rehydrated` | Internal callback from `archival-service` after a successful retrieval (since P7-S3) — publishes `document.rehydrated` |
| `GET` | `/metrics` | Own sensors in Prometheus format (10.1, P11-S1) — scraped by `monitoring-service`, not directly by Prometheus. |
| `POST` | `/reorg/documents/by-folders` | Since P105-S61 (ADR 0289 Decision 7), services only (`403` otherwise): `{folder_ids, attribute}` → `{documents: [{id, folder_id, object_type_id, value, kennzeichen}]}`, non-deleted documents directly in those folders |
| `POST` | `/reorg/documents/{id}/reassign` | Since P105-S61, services only: `{attribute, value, renumber_on_conflict, run_id}` — needs the acting user's `document.write`; sets the attribute when the type defines it (else `skipped: "attribute_not_defined"`); a Kennzeichen another non-deleted document also carries is re-issued from the generator (only with `renumber_on_conflict`), the old one kept in `Kennzeichen_vorher`; idempotent; publishes `document.reassigned` |
| `GET` | `/healthz` | Health check |
| `GET`/`PUT` | `/share-link-config` | Installation-wide switch for share links (`enabled`, `max_validity_days`, 4.2a, since P14-S10) |
| `POST` | `/documents/{id}/share-links` | Create a share link (`expires_at`, 4.2a, since P14-S10) — `401` without `X-DMS-Principal`, `404` if the feature is disabled or the document is unknown, `400` for `expires_at` in the past or beyond `max_validity_days`, `403` without `document.share_link.read` on the target folder (dedicated permission since ADR 0149, real `permission-service` check, see below). Publishes `document.share_link.created` |
| `GET` | `/documents/{id}/share-links` | All share links of a document (active + inactive, 4.2a, since P14-S10) — same auth/permission check as on creation |
| `DELETE` | `/share-links/{token}` | Revoke a share link (4.2a, since P14-S10) — `403` except for the creating person or `X-DMS-Roles: dms-admin` (configurable, `share_link_revoke_admin_role`). Idempotent, publishes `document.share_link.revoked` |
| `GET` | `/public/share-links?token=...` | **Public, unauthenticated** (4.2a, since P14-S10) — minimal metadata (`title`, `content_type`, `size_bytes`, `expires_at`), `404` for a disabled feature/unknown token, `410` for an expired/revoked link. Publishes `document.share_link.viewed` |
| `GET` | `/public/share-links/content?token=...` | **Public, unauthenticated** — file content of the current main version, same status codes as above. Publishes `document.share_link.accessed` |


**CMS signatures and `derivation_type` on upload (P92-S4, [ADR 0248](../adr/0248-validating-externally-signed-incoming-documents.md)):**
- The content sniffer recognises CMS SignedData, which libmagic calls `application/octet-stream`:
  `application/pkcs7-mime` when the content is inside (`.p7m`), `application/pkcs7-signature` when not
  (`.p7s`), for DER and PEM. A small DER reader walks to `encapContentInfo`; a BER file it can't walk
  counts as enveloping. Bare base64 stays `text/plain` (signature-service also goes by the file name).
- `POST /documents` takes `derivation_type` for `signature` (a detached signature of
  `derived_from_document_id`/`_version_number`) and `signed_content` (content extracted from a `.p7m`);
  anything else is `422`, and so is a type without a source. It needs read access to the source document,
  and `document.created` carries `derivation_type`/`derived_from_version_number`. "redaction" stays
  internal to the redaction endpoint.
- If an installation keeps an upload whitelist, `application/pkcs7-mime`/`-signature` must be on it.

**`GET /document-versions`** (P92-S2, [ADR 0248](../adr/0248-validating-externally-signed-incoming-documents.md)): versions across documents for service batch jobs (`created_from`, `created_to`, `folder_id` - the folder's own documents -, `content_type`, `after_id`, `limit` ≤ 5000), ordered by version row id. Service principals only (`403` for everyone else, since it ignores per-document permissions); deleted documents are left out. Caller: signature-service's backfill.

## Data Model

- `document`: `id`, `title`, `folder_id`/`object_type_id` (opaque references, see below), `attributes` (JSON, custom fields per object type), `current_version_number` (pointer to the main version), `deleted_at`, `created_by/at/updated_at`, `derived_from_document_id`/`derived_from_version_number`/`originating_case_id` (since P6-S3, editing copies, see below), `retention_until`/`full_deletion`/`pending_deletion_reason`/`deletion_reminder_sent_at`/`reminder_notify_email`/`force_delete_approval_requested_at` (5.2/5.2a, since P7-S1, see below), `deleted_via_folder_id` (5.2, since P7-S1b) — set when this document was deleted not individually but through a cascade via `POST /documents/cascade-trash` (because its folder was moved to the trash); `POST /documents/cascade-restore` uses this to specifically restore only the documents deleted through that cascade, not any independently, individually deleted one. `archive_after`/`archived_at`/`archive_format`/`dehydrated_at` (5.6, since P7-S3, see below). `registered_at` (nullable, since Post-Roadmap Phase 31 Session 2, ADR 0113) — `NULL` while a draft, set at creation time for a regular document or via `POST .../register` for a former draft, see "Draft / Pre-Registration Lifecycle" below. `classification_level` (nullable, since Post-Roadmap Phase 31 Session 3, ADR 0114) — `NULL` = unclassified, see "Classification Level" below. `derivation_type` (nullable, since Post-Roadmap Phase 31 Session 4, ADR 0115) — `NULL` for every document that isn't a redacted copy, `"redaction"` otherwise, see "Document Redaction" below.
- `document_version`: `document_id`, `version_number`, `storage_object_key`, `filename`, `content_type`, `size_bytes`, `checksum_sha256`, `is_conflict`, `based_on_version_number`, `comment`, `created_by/at`. Every row remains retrievable forever (2.1a). `storage_object_key` has since P7-S3 also been exposed externally via `GET .../versions/{n}` (`DocumentVersionOut`) — `archival-service` needs the exact live key for dehydration/retrieval. `classification_level` (nullable, since Post-Roadmap Phase 31 Session 3, ADR 0114) — a snapshot of the owning document's level at check-in time, never retroactively updated by a later raise, see "Classification Level" below.
- `document_lock`: exactly one active row per locked document (`document_id` as PK) — `locked_by`, `session_id`, `based_on_version_number`, `locked_at`, `expires_at`.
- `upload_config`: single row (`id=1`, since P5d-S1) — `allowed_content_types` (JSON list, empty = no restriction), `updated_at`.
- `legal_hold` (5.2, since P7-S1): `id` (UUID PK), `document_id` (FK to `document.id`), `reason` (nullable), `set_by`, `set_at`, `released_by` (nullable), `released_at` (nullable) — active as long as `released_at IS NULL`.
- `records_quarantine` (14.2, Post-Roadmap Phase 31 Session 5, [ADR 0116](../adr/0116-records-quarantine-destruction-scheduling.md)): `id` (UUID PK), `document_id` (FK to `document.id`), `reason` (nullable), `auto_delete_at` (nullable timestamp), `set_by`, `set_at`, `released_by` (nullable), `released_at` (nullable) — same row-not-field shape as `legal_hold`, active as long as `released_at IS NULL`, see "Records Quarantine" below.
- `deletion_register_entry` (5.2a, since P7-S1): `id` (UUID PK), `document_id` (**deliberately no FK** — the referenced `document` row has already been physically removed by the time of the entry), `trigger` (`"forced_deletion"`\|`"trash_expiry"`\|`"manual_purge"`\|`"quarantine_expiry"`), `reason` (nullable), `triggered_by` (nullable), `occurred_at`.
- `retention_config` (5.2/5.2a, since P7-S1): single row (`id=1`, same pattern as `UploadConfig`) — `deletion_reason_required` (boolean), `reminder_lead_days` (integer, nullable), `deletion_reason_catalog` (JSON list of strings, admin-curated `<select>` suggestions for the `reason` field, since Post-Roadmap Phase 31 Session 1 — a UX convenience only, [ADR 0112](../adr/0112-deletion-reason-catalog-ux-not-enum.md), never enforced as an enum).
- `trash_config` (5.2, since P7-S1): single row (`id=1`) — `restore_period_days` (integer, default 30).

`folder_id`/`object_type_id` are opaque references without FK enforcement across service boundaries, but have been actively validated since P3-S3: `folder_id` (if set) must exist at the Folder Service (otherwise 400), `object_type_id` (if set) validates `attributes`+`title` against the Object-Type Service (otherwise 400 with an error list). Since P4-S4 the same validation also applies to `PATCH /documents/{id}`; `object_type_id` itself remains immutable in that case (retyping is a separate operation with different consistency concerns). **`folder_id` is the exception since P12-S1**: `DocumentUpdate.folder_id` (optional) moves the document to a different folder if set and different from the current `folder_id` — a target-existence check like on creation (400 for an unknown target folder), with the object-hierarchy validation (see below) redone against the *new* parent folder. Reason: WebDAV MOVE (`webdav-connector`, see `docs/services/webdav-connector.md`) requires a move operation for documents — `folder-service`'s `PATCH /folders/{id}` has supported `parent_id` changes since P3-S3, this counterpart for documents was completely missing until then.

**Enforced object hierarchy (2.2a, since P5b-S1, ADR 0013)**: The target folder's existence check (`FolderClient.get()`, replacing the earlier plain `exists()`) now returns the full folder body including its `object_type_id` — this, together with `parent_is_root` (`true` if `folder_id` is missing or `"root"`), is passed to `POST /object-types/{id}/validate` so that an `allowedParentTypes` of the document's object type can be enforced. Always relevant on creation (`POST /documents`); for `PATCH /documents/{id}` only if `folder_id` actually triggers a move (see above) — a pure metadata update without a `folder_id` change does not re-validate the hierarchy.

**Ad hoc schema migration**: `attributes` was only added to the existing `document` table in P3-S3. Without Alembic (see `CONTRIBUTING.md`), an `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` in the lifespan startup routine applies this additive, defaulted change idempotently — this only works for exactly this kind of change (a new, nullable/defaulted column), not for renames/type changes/column removal. Once schema changes become more complex, real Alembic tooling will be needed (see "Open Decisions" in `PROGRESS.md`).

## Per-Document RBAC Resource (4.1, Post-Roadmap Phase 39 Session 4, [ADR 0154](../adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md))

Every document now registers a real `permission-service` `ResourceNode` of its own
(`resource_type="document"`, `parent_id=folder_id or "root"`) — mirroring `case-service`'s identical
ADR-0144 pattern exactly. `_persist_new_document` (the shared creation path for uploads/derived
documents/redaction copies) synchronously calls `dms_permission_client.PermissionServiceClient.
create_resource_node()` (this service's own bespoke copy of that method was deleted and fully migrated
onto the shared `dms-permission-client` library in P68-S2 — see `docs/services/permission-service.md`
for the shared client's own surface) right after the document row commits, then publishes
`document.resource.created` for symmetry/self-healing (a harmless no-op, `structure_consumer.py`'s
handler is idempotent). `permission-service`'s `structure_subjects` setting gained `"document.>"`
(config-only — the handler dispatches on event-type suffix, domain-agnostic).

**A startup backfill loop** (`repository.list_all_documents()` + `create_resource_node()` per row, run
on every startup, idempotent/self-healing) registers every document created BEFORE this session -
without it, an unregistered `resource_id` would deny every check outright, permanently locking out every
pre-existing document the instant this session's checks went live. **Bounded-concurrent, not sequential**
(`asyncio.Semaphore`, default `document_resource_backfill_concurrency=50`) - live verification against
this project's own dev database (42,699 real documents) found a naive sequential version crashed the
service's startup outright (an orphaned `parent_id` reference, see below) and, even once fixed, would
have taken minutes; bounded concurrency brought a clean run down to ~109 seconds in this environment. **Since Phase 53
Session 2**, a persisted `ResourceBackfillState` singleton marker (same pattern as `TrashConfig`/other
config tables) is checked first: once a pass over every document has completed with ZERO failures, the
marker is set and every subsequent startup skips the scan+fan-out entirely (`repository.is_resource_
backfill_completed()`), logging "ResourceNode-Backfill bereits abgeschlossen (Marker gesetzt) - wird
übersprungen." instead. Any run with even one failure does NOT set the marker, so the self-healing
retry-on-next-restart property is unchanged for an installation that hasn't fully caught up yet -
live-verified: a fresh run against this environment's current 408 real documents completed in ~1.2s and
set the marker; the immediately following restart logged the skip message and completed in ~155ms.
`permission_service.repository.create_resource_node()` itself also gained
a safety net from this same live verification: if `parent_id` doesn't correspond to an existing node
(possible for a real, pre-existing folder whose own `ResourceNode` was never registered - `folder-
service`'s registration is purely event-driven, no synchronous guarantee), it now falls back to `root`
with a logged warning instead of raising an unhandled `ForeignKeyViolationError` - protecting every
caller of that function, not just this backfill loop.

**Almost every existing-document permission check now targets the document's own `resource_id`**
(`document.id`) instead of its containing folder's - `GET`/`PATCH /documents/{id}`, `.../register`,
`.../promote`, `.../redact`, `.../redaction-preview/*`, share links, WebDAV edit tokens, locks, versions,
`.../content`, check-in, export, `.../export/accessibility-check`. Inheritance via the existing resource
tree (`ResourceNode.inherit`, default `True`) means every pre-existing folder-level `RoleAssignment`
keeps applying unchanged (a document's node parents onto its folder or root) — an admin can now
ADDITIONALLY narrow one specific document's own `RoleAssignment`s, the same guarantee ADR 0144 gave
cases. Checks that inherently precede the document's existence (`POST /documents`) or target a
DIFFERENT, destination folder (a move's target-folder check, `POST /folders/{id}/export`'s whole-folder
export, `GET /documents?folder_id=...`'s folder-level listing gate) deliberately remain folder-scoped —
migrating those would check the wrong resource entirely, not fix anything.

**Move re-parenting**: `PATCH /documents/{id}` and `POST /documents/{id}/promote` (the two paths that
change an EXISTING document's `folder_id`) publish `document.resource.moved` when a move actually
happens, mirroring `folder-service`'s own `folder.resource.moved`.

**Hard-delete cleanup, a deliberate improvement over the folder/case precedent**: all five real
hard-delete call sites (forced deletion ×2, trash-expiry/manual purge ×2, records-quarantine auto-delete)
now publish `document.resource.deleted`, removing the `ResourceNode` row. `folder-service` itself has a
known, pre-existing, undocumented gap here (`POST /folders/{id}/purge` never cleans up its `ResourceNode`
row) — not fixed by this session (a separate, independently-scoped issue), but not reproduced for
documents either, since the mechanism was being built fresh anyway.

## Reference Number Generator (2.2/4.4, since P5e-S2)

Builds on the Object-Type Service (see `docs/services/object-type-service.md` "Reference Number Generator") — this service itself knows no format, but queries `POST /object-types/{id}/next-kennzeichen` (`ObjectTypeClient.next_kennzeichen()`, `404` = no generator configured, in which case `attributes["Kennzeichen"]` simply remains unset) on every document creation with `object_type_id` set. **Since P17-S2** (14.2) this call additionally passes the already-parsed creation attributes (`parsed_attributes`) in the request body — the basis for attribute-based reference-number placeholders such as `{Federführung}` on the object type (see object-type-service.md). If a referenced attribute value is missing (attribute not marked as required), object-type-service returns `422`, which this service passes through as its own `422` to the caller (`MissingKennzeichenAttributeError` in `object_type_client.py`).

- **`Kennzeichen` is a reserved attribute key**: on `POST /documents`, a value sent by the client for this key is always discarded (regardless of whether a generator is configured) — the actual assignment happens exclusively server-side after successful object-type validation.
- **First real role check in the entire system**: `PATCH /documents/{id}` detects a change to `attributes["Kennzeichen"]` by comparing old (`document.attributes`) against new (`payload.attributes`, a full replacement rather than a merge, see below) — if they differ (even omitting the key without comment in an otherwise complete attribute replace counts as a change, since it effectively sets the value to `null`), the gateway-injected `X-DMS-Roles` header (comma-separated) must contain the role from `Settings.kennzeichen_admin_role` (default `"dms-admin"`), otherwise `403`. Until now, **no** service anywhere in the system evaluated this header (see `PROGRESS.md` "Authorization") — the role is created idempotently in the realm by the Auth Service (`ensure_realm_and_client`); **since Phase 78 Session 3** assignment to specific users can also happen via `auth-service`'s new `POST /realm-roles/{role_name}/assignments`, not exclusively via the Keycloak Admin Console anymore, see `docs/services/auth-service.md` "Realm Role Management". **Since P63-S3** ([ADR 0192](../adr/0192-document-service-kennzeichen-format-shape-validation.md)): a role-authorized, non-empty new value is additionally validated against the object type's configured `kennzeichen_format` shape (`422` on mismatch) — `_kennzeichen_format_to_pattern` converts the format template into a regex, mirroring `object_type_service.repository._render_kennzeichen`'s own rendering rules for the fixed date/counter placeholders (`YYYY`/`YY`/`MM`/`DD`/`Laufende_Nummer`); any OTHER placeholder (an attribute reference, e.g. `{Federführung}`) is matched permissively, its value shape is unconstrained. Previously only role-gated, never format-validated — a `dms-admin` could write an arbitrary string that breaks the reference-number contract other services rely on (`mail-connector`'s candidate matching, `migration-service`).
- **Where `Kennzeichen` is displayed** (before the filename, globally or with per-object-type override) is still open — follows with **P5e-S3**.

## Reference Attribute Existence Check (4.5, P64-S1, [ADR 0193](../adr/0193-cross-service-reference-validation.md))

`object-type-service`'s constraint engine only checks a `type: "reference"` attribute value's SHAPE
(non-empty string) — it stays DB/HTTP-free by design (ADR 0003). If the attribute definition additionally
declares `reference_target: "document"`, this service performs the actual existence check itself, right
after `object_type_client.validate()` confirms the shape: `_check_reference_attributes()` (`main.py`)
looks up the object type's own attribute list (`object_type_client.get()`), and for each present
`reference`-typed value with a declared target, checks `repository.document_exists()` (target
`"document"`, a plain same-DB lookup) or `folder_client.get()` (target `"folder"`, the same cross-service
client already used for parent-folder existence checks) — `422` if the referenced value doesn't exist.
Runs on `POST /documents` (via the shared `_prepare_document_fields`) and on `PATCH /documents/{id}` only
when `payload.attributes` is actually supplied (a pure move re-validates the SAME already-accepted
attributes against placement rules only, nothing there could have newly gone stale). An attribute with no
`reference_target` declared is left entirely unchecked — the pre-existing, still-supported format-only
behavior.

## Enforced Filing Structure (P91-S2a, [ADR 0255](../adr/0255-enforced-filing-structure.md))

`POST /documents` checks the target folder's class (or the root) through object-type-service's
`POST /structure/check`.
- **Untyped upload:** below a class with `default_document_type`, the document gets that type, without
  its required attributes and without a reference number if the format needs missing attributes. Both
  follow once filled.
- **Moves** (`PATCH` with `folder_id`, promotion with `target_folder_id`) are checked against the new
  folder.
- **Exempt:**
  - restores by archival-service (its principal);
  - quarantine release and redaction copies, which use the same field preparation without the check.
- **Modes:** `enforce` → `422` with `detail.errors`; `report` → a `structure_violation` warning, and the
  document is created.
- **Cost on the upload path:** while the mode is `off`, the client remembers it for 15 s and skips the
  call, so an installation without a structure pays no extra request per upload.

## Conformity and Retyping (P91-S2b, [ADR 0255](../adr/0255-enforced-filing-structure.md))

- **`GET /structure/conformity`** (`admin.object_config`): every document outside the trash against
  its folder's class (folder types via folder-service's `POST /folders/types`), the same shape as
  folder-service's report. `Kennzeichen` is never counted as a missing required attribute.
- **`POST /documents/retype`** (`admin.object_config`, `{document_ids, object_type_id | null}`):
  documents could not change type at all before.
  - A document gets the type if it then fits its folder on both sides, whatever the mode.
  - Retention, archival and classification defaults of the new type are not applied retroactively, and
    no reference number is assigned.
  - `document.write` per document; `document.metadata.updated` with `changed_fields`.
- **Dependency:** `dms-constraint-engine` is now a declared dependency. The first build crashed without
  it, because the shared test venv hides a missing declaration.


## Folder Listing Filtered per Document (P91-S4, [ADR 0259](../adr/0259-listings-show-only-what-the-caller-can-read.md))

`GET /documents?folder_id=` returns only documents with `document.read` for the caller (every document
has its own resource node since P39-S4), in one `check_batch`. A service principal gets
`X-DMS-Hidden-Count`.

## Embedded File Metadata on Upload (P90-S5, [ADR 0258](../adr/0258-embedded-metadata-mappings-on-upload.md))

`POST /documents` with an `object_type_id` reads the file's own properties and fills attributes as the
type's `metadata_mappings` say (see `docs/services/object-type-service.md`).
- **Extraction** (`embedded_metadata.extract`, pure): PDF info dictionary (pypdf) with XMP as fallback;
  Office Open XML `docProps/core.xml`/`app.xml`; OpenDocument `meta.xml`. The package layout decides
  the format, because libmagic reports some Office files as `application/zip`. Dates become
  `YYYY-MM-DD`.
- **Untrusted input:** XML through defusedxml (no entities, no external references), zip members over
  1 MiB skipped, values cut at 1,000 characters, any parsing error means "no metadata".
- **Merge** (`embedded_metadata.apply_mappings`, in `_prepare_document_fields`): `if_empty` fills only
  an attribute the uploader left empty, `always` overwrites. If the merged attributes fail the type's
  validation, the uploader's own attributes are validated and used instead (logged): a file property
  never makes an upload fail. The reference number is assigned afterwards. Since P103-S2 the test is
  "adds no error": mapped values are dropped only when they add a validation error, so a required
  attribute no mapping fills doesn't throw away what was mapped.
- **Not applied** to new versions or to the quarantine release path; see the ADR.

## E-Invoices on Upload (P103-S2, [ADR 0280](../adr/0280-e-invoices.md))

`create_document` reads every upload once with `dms_einvoice.read` (`einvoices.py`): an XRechnung (UBL or
CII) or a PDF embedding one (ZUGFeRD/Factur-X).
- **Values:** the invoice's fields (`einvoice.number`, `einvoice.gross_amount`, …) join the embedded
  metadata above, so the type's `metadata_mappings` decide what fills which attribute.
- **Type:** an invoice uploaded without a type (and not derived from another document) gets the type
  object-type-service marks `einvoice_default` (`ObjectTypeClient.einvoice_type`). This happens only
  where the structure check for it returns no error at all (`_type_fits`, any enforcement mode). Like a
  folder default it counts as defaulted: missing required attributes don't refuse the upload. A
  failing lookup means no type; an upload never fails because of e-invoices.
- **Record:** `document_einvoice` (document, version, format name, kind, number, `data` = the invoice
  as `dms_einvoice.summary`). Written after the upload and after a check-in whose file is an invoice;
  a new version's attributes stay untouched. A failure to record is logged, never raised.
- **`GET /documents/{id}/versions/{n}/einvoice`** (read access): the record, or 404 „Diese Version ist
  keine E-Rechnung".
- **Mail room:** assigned attachments go through the same `POST /documents`, so they are recognized
  too.

## Batch Scanning on Upload (P103-S2b, [ADR 0281](../adr/0281-batch-scanning.md))

- **`POST /documents` takes `batch_split`** (`simplex` | `duplex` | `separator`; 422 for anything else,
  for a derived document, or when the sniffed type isn't `application/pdf`/`image/tiff`).
- **Hand-over:** the upload itself is an ordinary one; the mode goes into the `document.created`
  payload, and ocr-service splits the scan from there.
- **The parts** come back through this same endpoint: ocr-service sends them on behalf of the uploader
  with `derivation_type="batch_split"` (now one of `CLIENT_DERIVATION_TYPES`). The scan goes to the
  trash through `POST /documents/{id}/trash`, on behalf too.
- **Tests:** `test_batch_split_upload.py`.

## Provenance of Imported Records (P105-S2, [ADR 0283](../adr/0283-third-party-migration-import-service-scoping.md))

- **Columns:** `document.provenance` and `document_version.provenance` (JSON, nullable; added by
  `ADD COLUMN IF NOT EXISTS` at startup). Both are in `DocumentOut` and `DocumentVersionOut`.
- **Who may write them:**
  - `POST /documents` takes `provenance` (the document) and `version_provenance` (version 1);
  - `POST /documents/{id}/versions` takes `provenance` (the new version).

  All three are accepted only from the `import-service` principal (`provenance.PROVENANCE_PRINCIPALS`).
  Anyone else gets `403`, including another service acting for a user, so an ordinary upload can't
  forge an origin.
- **Content** (`provenance.py`): a JSON object of at most 8 KB.
  - Text keys: `system`, `source_id`, `path`, `created_by`, `comment`, `run_id`.
  - Date keys (ISO 8601, normalized): `created_at`, `modified_at`.
  - `test` (`true`/`false`, P105-S3): a record of an import test run.
  - `extra` (an object).

  Other keys, non-text values and bad dates give `422`.
- **Beside, not over:** `created_at`/`created_by` stay the time of the import and the user who started
  the run (the actor of the on-behalf call). The legacy system's values are only in `provenance`.
- **Events:** `document.created` carries `provenance` when present, so the audit trail shows the origin.
- **Retention from the original date** (P105-S3, `_retention_from`): an object type's
  `default_retention_days` count from `provenance.created_at`, else `modified_at`, not from the upload.
  A period that ran out already is set to the upload plus `DMS_IMPORT_EXPIRED_RETENTION_GRACE_DAYS`
  (90), so the deletion reminder shows it instead of the next poll trashing it. A test record
  (`test: true`) gets no `retention_until` and no `archive_after`. Records without provenance keep the
  old rule (upload plus the period).
- **Discarding a test run** (P105-S3): `POST /documents/import-discard`, only for the `import-service`
  principal (`403` otherwise). Body `{run_id, documents: {id: versions loaded}, folder_ids, dry_run}`.
  - Checks each document: provenance with this `run_id` and `test`; no active legal hold; not archived;
    no version beyond what the run loaded; no document derived from it outside the set. With
    `folder_ids`, any document in those folders that isn't in the set is a blocker too.
  - `dry_run` returns `{blockers, discarded: [], missing}`. Without it, blockers give `409`
    (`detail.blockers`); otherwise each document's storage objects are deleted (with the governance
    bypass, like a forced deletion: a test record keeps no retention, but a target's default lock may
    apply) and its rows removed by `hard_delete_document`. **No trash, no deletion-register entry**
    (user decision in P105-S1).
  - Events per document: `document.import_discarded` (search-service drops the index row) and
    `document.resource.deleted` (permission-service drops the node and its role assignments).
  - Measured: checking 10,000 documents ≈ 6 s, removing them ≈ 151 s. import-service sends them in
    batches of 500.
- **Not yet:** search filters on provenance and a „Herkunft" view in user-ui (P105-S6).
- **Tests:** `test_provenance.py` (8), `test_import_discard.py` (8: retention rules, the test flag,
  discard, the principal gate, blockers, a foreign document).

## Draft / Pre-Registration Lifecycle (Post-Roadmap Phase 31 Session 2, [ADR 0113](../adr/0113-draft-registration-lifecycle.md))

`POST /documents` accepts an optional `draft` form field (`bool`, default `false`). When `true`, the
reference-number assignment above is skipped entirely — the document is created exactly like any other,
except `attributes["Kennzeichen"]` is never set and `Document.registered_at` stays `NULL`. A new
`POST /documents/{id}/register` endpoint performs the deferred assignment: if the document has an
`object_type_id` with a configured generator, `ObjectTypeClient.next_kennzeichen()` is called (same `422`
on a missing placeholder attribute as at creation time) and the result is written into
`attributes["Kennzeichen"]`; `registered_at` is set to the current time either way. Registration is
one-way — a second call on an already-registered document returns `409`. Unlike the PATCH-time
`kennzeichen_admin_role` gate above, `register` has no role requirement, matching `POST /documents`
itself never requiring that role for the original at-creation-time assignment.

A regular (non-draft) document is considered registered immediately — `registered_at` is set to its
creation time. Existing rows from before this session were backfilled the same way, once, the moment the
column was added (see the ad-hoc migration comment in `main.py`'s `lifespan`).

## Work Tray Promotion (14.2, Post-Roadmap Phase 31 Session 7, [ADR 0118](../adr/0118-hand-folders-and-work-trays.md))

A "work tray" is deliberately not a new entity — see ADR 0118 for the full reasoning — but the
composition of an existing `teamspace-service` teamspace (the "informal, permission-securable...
collaboration area" half) with the draft lifecycle above (the "pre-record" half) plus two small additions
that make the combination actually usable as a tray:

- **`GET /documents?folder_id=...&registered=false`**: the first query surface for `registered_at` as a
  distinct filter dimension — ADR 0113 explicitly left this undone ("nothing in the codebase currently
  needs to list-and-exclude drafts as a distinct query"). `registered=true`/`false`/omitted, implemented
  in `repository.list_documents_by_folder` as one more `WHERE` condition alongside the existing records-
  quarantine exclusion (ADR 0116) — `list_documents_for_folder_export` (Phase 28) inherits the same
  parameter with its default (`None`, unfiltered) unchanged.
- **`POST /documents/{id}/promote`** ("promotable to a real record"): combines `register` (above) with an
  optional move to `target_folder_id` into one atomic action/event, instead of a frontend having to
  orchestrate `register` then `PATCH .../folder_id` as two independently-committed calls. The target
  folder (if given) is validated **before** `register_document` runs — an unknown target folder (`400`)
  leaves the document completely untouched, still a draft, not a partially-promoted state. Reuses the
  exact same object-hierarchy validation (`object_type_client.validate(parent_object_type_id=...,
  parent_is_root=...)`) as the existing PATCH move branch. Publishes `document.promoted`
  (`{kennzeichen, target_folder_id}`). Deliberately ungated, like both primitives it replaces (`register`,
  and the PATCH move branch) — a new permission check here would be an arbitrary inconsistency, not a
  considered decision this session's scope called for.
- **Documents only, not cases**: `case-service`'s cases were considered and excluded — a case cannot be
  an "informal, no-process pre-record object" even as a draft, since `POST /cases` mandatorily starts a
  real BPMN process instance regardless of the `draft` flag (only `vorgangsnummer` assignment is
  deferred). Same scoping conclusion this project already reached for redaction (ADR 0115) and records
  quarantine (ADR 0116) after `case-service` turned out to have no realistic hook for either feature.
- **Inherits teamspace-service's own documented RBAC limitation**: a work tray built on a teamspace's
  root folder is only as securable in practice as the teamspace's own permission-service anchoring
  already is, which is not the primary enforcement mechanism anywhere except `search-service` today (see
  `docs/services/teamspace-service.md` "Open Points"). Not addressed in this session — a materially
  larger, separate RBAC-hardening effort.

## Classification Level (14.2, Post-Roadmap Phase 31 Session 3, [ADR 0114](../adr/0114-per-document-classification-level.md))

`ObjectType.classification_level` (object-type-service, 14.2) was previously the only place this
existed — a fixed, class-wide default, never a property of an actual document. `Document.
classification_level` (nullable) and `DocumentVersion.classification_level` (a snapshot taken at
check-in time) make it a genuine per-document/per-version attribute:

- **Seeded once at creation**, from the object type's own `classification_level` if set — the exact same
  copy-once pattern already used for `retention_until`/`archive_after` (see `_prepare_document_fields`).
  From then on the document's own field is authoritative; a later change to the object type's default has
  no retroactive effect.
- **`PUT /documents/{id}/classification-level`** (`classification_level`, one of the four named levels,
  `changed_by`) sets or raises it — gated by the new `admin.classification` capability (role
  `domain-admin-classification`, see `docs/services/permission-service.md`), deliberately separate from
  `admin.object_config` (which still governs the object type's own default). Rank order: `None` (never
  offered as a target by this endpoint) < VS-NfD < VS-VERTRAULICH < GEHEIM < STRENG GEHEIM. A strictly
  lower target is rejected with `409`; the same level again is an idempotent no-op. This endpoint never
  lowers/clears a classification — see "Declassification" below for that path.
- **`DocumentVersion.classification_level`** is set from the document's *current* value at check-in time,
  not retroactively rewritten by a later raise (or a later declassification, see below) — a version
  checked in while the document was VS-NfD keeps showing VS-NfD even after the document is later raised
  to GEHEIM.
- Publishes `document.classification.changed` (payload additionally carries `direction: "raised"` since
  P70-S2) on a successful raise (picked up by `audit-service`'s existing `document.>` wildcard
  subscription, no extension needed there).

## Declassification (14.2, P70-S2, [ADR 0204](../adr/0204-p70s2-declassification-build.md))

**`POST /documents/{id}/classification-level/declassify`** (`changed_by`, `reason`) lowers a document's
classification by exactly one rank — single-step-only (`VS-NfD` declassifies to unclassified/`None`,
never a direct multi-level drop; `repository.next_lower_classification_level` computes the target
server-side, the caller never specifies it). Gated by a **new** `admin.declassification` capability
(role `domain-admin-declassification`) — deliberately separate from `admin.classification` (which only
ever raises) and from `admin.deletion_classified` (which governs *purging* an already-classified
document, a materially different sensitive action).

**Mandatory, not configurable four-eyes** — deliberately mirrors `auth.superuser.activate`'s shape (ADR
0023), not the ordinary per-installation-configurable `requires_approval` toggle every other
`document-service` action type uses: this endpoint has **no synchronous execution path in code at all**.
It always creates a pending `ApprovalRequest` at `permission-service` (`action_type=
"document.classification.declassify"`, pre-seeded `requires_approval=True`) and returns
`{"status": "pending_approval", "approval_request_id": ...}` — never a "declassified" outcome. The actual
field change happens exclusively in `consumer.py`'s `permission.approval.approved` handler once a
second, distinct person approves.

**The four-eyes `required_permission` is the SAME capability (`admin.declassification`) checked on both
the initiator and the approver** — `permission-service`'s `_require_permission_if_configured` applies
identically to `create_approval_request`/`approve_request`, there is no separate "approver-only"
capability mechanism in this codebase (same single-capability shape as break-glass's
`breakglass.approve`). The "two distinct people" guarantee comes entirely from `permission-service`'s own
unconditional `approved_by == initiated_by` rejection, not from two different capabilities — an earlier
draft of this session's own design assumed two distinct capabilities were needed and possible; caught
and corrected by this session's own tests (a 403 on request creation, since the initiator itself failed
its own `required_permission` check against a capability it was never granted).

On execution, republishes `document.classification.changed` with `direction: "lowered"` (same event
type raises use, distinguished by the payload marker — no new audit-service plumbing needed, it already
subscribes to the whole `document.>` wildcard). `DocumentVersion` snapshots are **not** retroactively
rewritten — same boundary already drawn for raises above.

## Annotations (P102-S2, [ADR 0275](../adr/0275-document-annotations.md))

- **Table `document_annotation`:** per version and page; `rects` in percent of the page image,
  `quote`, `body` (≤ 4,000), `color` (5 colors), `visibility` (`private` | `group` | `all`) with
  `group_id`, `author`, `parent_id` (replies), `copied_from_id`/`anchor_status` (takeover),
  `resolved_at/by`, `deleted_at`. At most 50 rectangles per annotation and 1,000 annotations per version.
- **Seeing:** `document.read`, then the visibility. Group memberships come from permission-service once
  per request (`PermissionServiceClient.group_ids`). An unseen annotation answers 404.
- **Rights:** private needs only read; sharing needs `document.annotate` (for a group also membership);
  only the author changes; deleting someone else's shared one needs `annotation.moderate`. The list
  returns `can_edit`/`can_delete`/`can_reply` per entry and `can_share`.
- **Takeover:** `POST …/take-over` copies a root (and its replies) to a newer version. A highlight is
  re-anchored by its quote in the target version's OCR words (`OcrClient`, ocr-service,
  `DMS_OCR_SERVICE_BASE_URL`): the same page first, then outwards. Not found keeps the place and sets
  `anchor_status=not_found`; one takeover per version.
- **Page images:** `RenderingClient.pdf_rendition` fetches the ready `pdf_archive` rendition for
  non-PDF formats; images are served as they are. Browser caching for an hour.
- **Lifecycle:** 404 while the document is trashed or in quarantine; physically removed by
  `hard_delete_document`.
- **Events:** `document.annotation.created|updated|deleted|resolved|reopened` with id, version, page,
  kind, visibility, group and text length, never the text; a reply also `root_author`/`replier_name`.
- **Same pages (P102-S3):** an OCR text-layer version (`created_by` `system:ocr-service`) shares the page
  view of the version it is based on (`annotations.page_groups`); `?version=n` returns the page view, the
  list carries `page_groups`, and a takeover within one page view is refused.
- **`author_name`** (P102-S3): the display name when writing, for the UI and the export.
- **Export option (P102-S3):** `?annotations=visible` on `POST /documents/{id}/export` and
  `POST /folders/{id}/export` (job column `annotations`) - see "PDF export" and ADR 0275 Decision 6.
- **Tests:** `test_annotations.py` (16), plus one in `test_repository.py` (purge).

## Computed attributes (P102-S4, [ADR 0276](../adr/0276-computed-attributes.md))

- **Upload and metadata change** store the attributes as object-type-service's `/validate` returns them
  (`ObjectTypeClient.validate_full`). A value sent for a computed attribute is replaced, and an empty
  result removes it.
- **Bulk retype** computes the new type's attributes with `dms_constraint_engine.compute`.
- **At upload** a computed attribute can't read `Kennzeichen` yet (assigned after the check); it sees it
  from the next save.
- **Tests:** `test_computed_attributes.py` (2).

## Form letters (P102-S5, [ADR 0277](../adr/0277-form-letters.md))

- **Templates:** `form_letter_template` registers a DOCX/ODT document as a template (`scopes`, title
  pattern, default output, optional result object type).
  - `GET /form-letter-templates` lists the active ones the caller can read (`?scope=`,
    `?include_inactive=true` for managers);
  - `POST`/`PUT`/`DELETE` need `form_letter.manage`;
  - `GET …/{id}/fields` gives the fields the current version reads, or why it can't be used.
- **Letters:**
  - `POST /form-letters/preview` returns one PDF (`index`, `X-Form-Letter-Count`,
    `X-Form-Letter-Missing`);
  - `POST /form-letters` makes a single letter right away (201) or starts a series job (202);
  - `GET /form-letter-jobs/{id}` (the creator or a manager) and `GET /form-letter-jobs` (own runs).
- **Values:** the context (case via case-service, folder via folder-service, document) and the records
  (folder objects, CSV, teamspace contacts via teamspace-service) are resolved with the caller's rights
  when the job is created (`form_letters.py`). `_form_letter_poll_loop` works off series.
- **Filing:** each letter goes through `_prepare_document_fields` (structure, object type, reference
  number, retention) and is stored with its origin (`derivation_type=form_letter`, the template version,
  for a case `originating_case_id` plus the link in case-service).
- **Events:** `document.form_letter.template.*`, `document.form_letter.job.completed`.
- **P102-S6:**
  - `GET /form-letter-templates/candidates` (the admin form's DOCX/ODT documents in the root folder
    `form_letter_template_folder_name`, default „Vorlagen", or one `document_id`);
  - `page` on the preview returns that page as PNG (`X-Form-Letter-Pages`);
  - an empty record value counts as missing.
- **Tests:** `test_form_letters.py` (12).

## Storage quotas (P102-S7, [ADR 0278](../adr/0278-storage-quotas.md))

- **Table:** `storage_quota` (`folder_id` of a filing area, limit, warning threshold, running usage).
- **Usage:** every stored version of the area's documents, trash included (`quotas.usage`, folders from
  folder-service's `subtree-ids`).
- **Enforcement:** `_enforce_quota` in `_persist_new_document` (upload, redaction, quarantine release,
  form letters), `checkin_version` and a document move. It refuses users' writes with 507; services'
  versions pass and count. `_count_quota` raises/lowers the counter at once.
- **Recount:** `_storage_quota_poll_loop` every `storage_quota_refresh_seconds` (300).
- **Endpoints:** `GET /storage-quotas`, `GET /storage-quotas/areas`, `PUT|DELETE /storage-quotas/{folder_id}`
  (`admin.storage`), `POST /storage-quotas/refresh`, `GET /storage-quotas/for-folder/{id}` (any reader),
  `POST /storage-quotas/folder-move` (services; P107-S2: folder-service checks a folder changing area
  against the target's quota, `507` for a user, and counts the move after it).
- **Sensors:** `storage.quota.used_percent{area}`, `storage.quota.level{area}` (0/1/2).
- **Events:** `document.storage_quota.set|removed`.
- **Tests:** `test_storage_quotas.py` (6).

## Document Redaction (14.2, Post-Roadmap Phase 31 Session 4, [ADR 0115](../adr/0115-document-redaction-genuine-content-removal.md))

`POST /documents/{id}/redact` (`regions`: list of `{page_number, x, y, width, height}` fractions,
`created_by`) burns the given regions into a **new, independent PDF document** — genuine content
removal via rendering-service's `POST /render/redact` (PyMuPDF), not a visual overlay (see ADR 0115 for
why this matters for search indexing). Orchestration:

1. `422` if the original's current version isn't `application/pdf`.
2. Downloads the current version's bytes from storage-service, hands them plus `regions` to
   `rendering_client.redact()`.
3. Creates the result through the exact same pipeline as any other upload
   (`_prepare_document_fields`/`_persist_new_document`) — same folder, same object type and attributes as
   the original (minus `Kennzeichen`, freshly regenerated), title suffixed `" (geschwärzt)"`. No virus
   re-scan (same reasoning as `POST /documents/from-quarantine-release`, ADR 0052: server-derived from an
   already-scanned source).
4. Links back via the P6-S3 provenance fields (`derived_from_document_id`/`derived_from_version_number`,
   previously write-only) plus a new `derivation_type = "redaction"` discriminator column.
   `classification_level` is seeded from the **original's current level**, overriding what
   `_prepare_document_fields` would otherwise compute from the object type's default — redaction must
   never silently declassify.
5. Publishes the **default** `document.created` event (deliberately NOT a custom `document.redacted` type)
   with `derivation_type`/`source_document_id`/`region_count` in the payload — rendering-service's consumer
   dispatches on an exact match against `document.created`/`document.version.created` only, so a custom
   event type would silently skip the redacted copy for rendering/OCR/search-indexing entirely (found live
   during this session's verification before shipping).

`GET /documents/{id}/derived` (no gate) lists documents with `derived_from_document_id == id` — the
first actual reader of that field anywhere in the codebase, not filtered to redactions specifically.
`GET .../redaction-preview/page-count`/`.../page-image` proxy to rendering-service's new page-rasterization
endpoints so the browser never talks to rendering-service or storage-service directly.

## Records Quarantine (14.2, Post-Roadmap Phase 31 Session 5, [ADR 0116](../adr/0116-records-quarantine-destruction-scheduling.md))

A fourth, independent document-lifecycle axis alongside legal hold, the regular retention schedule, and
records disposal/archiving — an administered holding area with **restricted visibility** and an optional,
configurable **auto-delete** condition. Structurally distinct from all three: legal hold *prevents*
deletion but does not hide the document; archiving relocates content while deliberately keeping the
metadata row visible; records quarantine hides the document from normal browsing and, unlike legal hold,
can itself *trigger* destruction. See ADR 0116 for the full comparison against legal hold, the
virus-scan-service quarantine (a different, unrelated mechanism — deliberately always called "records
quarantine" in full to avoid confusion with it), and the archival pipeline.

- **`POST /records-quarantine`** (`document_id`, `set_by`, optional `reason`/`auto_delete_at`) creates a
  new `records_quarantine` row — gated by the new `admin.records_quarantine` capability (role
  `domain-admin-records-quarantine`, see `docs/services/permission-service.md`), following the same
  `_require_<x>_permission` pattern as legal hold/classification rather than reusing `admin.legal_hold`
  (opposing responsibilities: legal hold protects records, quarantine schedules their destruction — see
  ADR 0116). `404` for an unknown document, `409` if already actively quarantined (`released_at IS NULL`).
- **`POST /records-quarantine/{id}/release`** (`released_by`) ends the quarantine — same permission gate,
  `404` unknown entry, `409` already released.
- **`GET /records-quarantine`** — **gated** by `admin.records_quarantine`, unlike `GET /legal-holds`
  (deliberately ungated): listing what is currently quarantined is exactly the restricted content the
  feature exists to hide, so it needs the same gate as setting/releasing it.
- **Restricted visibility**: while a quarantine is active, the document is excluded from
  `repository.list_documents_by_folder` via a `NOT EXISTS` subquery (chosen over the N+1
  `has_active_hold`-per-candidate pattern used elsewhere in this file, since this is a hot path hit on
  every folder navigation, not a low-frequency poll-loop candidate list) — and therefore also from
  folder export (`list_documents_for_folder_export` calls the same function). **Not** extended to
  `search-service` in this session — a quarantined document remains findable via search, a known,
  deliberate gap (see ADR 0116 "Consequences" for why closing it safely needs its own session).
- **Auto-delete**: `_retention_poll_loop` gained a fourth phase — `repository.list_expired_quarantine`
  (due `auto_delete_at`, filtered by the *document's* `has_active_hold`, same "legal hold blocks
  everything" precedent as every other destruction path in this service) feeds
  `retention_actions.execute_quarantine_auto_delete` (same shape as `purge_expired_trash_entry`, no
  governance bypass, `trigger="quarantine_expiry"` in the deletion register). `hard_delete_document` also
  removes the now-terminal `records_quarantine` row itself as part of its existing dependent-row cleanup
  (mirroring how it already removes `legal_hold` history) — no separate release step is needed before or
  during auto-delete.
- **Composable, not exclusive**: a document can be quarantined, legally held, and/or sitting in the
  regular trash all at once — no mutual-exclusion validation, matching legal hold's own precedent of
  having no `deleted_at` check either.
- Publishes `document.records_quarantine.set`/`.released`/`.auto_deleted` (deliberately not reusing
  `document.deleted` for the auto-delete case, which would make `audit-service`'s verbatim event log
  incorrectly show a quarantine action as an actual deletion, see ADR 0116). **Since Post-Roadmap Phase 36
  Session 2**: consumed by `search-service` (all three, triggering a reindex that denormalizes
  `records_quarantine_active`, see `docs/services/search-service.md`) — closes the gap ADR 0116 itself
  named ("a quarantined document remains fully findable via search").
- **`case-service` has no quarantine mechanism of its own** — no destruction-scheduling primitive exists
  there to hook a quarantine gate onto (only `status` open/closed and the archival-only
  `archive_after`/`archived_at`), same scoping conclusion this project already reached for redaction (ADR
  0115). **Since Post-Roadmap Phase 36 Session 2**: `case-service` instead surfaces this service's own
  `GET /documents/{id}/has-active-quarantine` (ungated, see the API table above) per case-document
  reference — closing ADR 0116's "case-service is untouched" gap by exposing the existing status, not by
  inventing a new per-case mechanism, see `docs/services/case-service.md`.

## Editing Copies (2.3, since P6-S3)

A process-specific editing copy (classic example: a redaction for file inspection) is, per the concept, **not a new version of the original document**, but a standalone, separately stored document referencing the original document (including a specific source version) and the triggering process/case — and is meant to be "fully audited and versioned just like any other document action".

This session deliberately introduced **no new route** for this, but instead extended `POST /documents` with three optional, nullable form fields: `derived_from_document_id` (references `document.id`, a real FK within the same schema), `derived_from_version_number` (required as soon as `derived_from_document_id` is set — `400` if missing or if the referenced version does not exist per `repository.get_version()`), `originating_case_id` (an opaque reference to a case in the new `case-service`, no existence check — analogous to `folder_id`/`object_type_id`). An editing copy created this way is then a **completely standalone document**: its own `id`, its own version history, running through the same virus-scan/storage-upload/reference-number mechanism as any other document — the three fields are purely provenance metadata with no special handling anywhere else in the service.

`case-service` (P6-S3) was the originally intended caller, but has still never called this endpoint. The
actual first real consumer turned out to be `POST /documents/{id}/redact` itself (Post-Roadmap Phase 31
Session 4, see "Document Redaction" above) — document-service calling its own creation pipeline
internally, not case-service — plus a new `derivation_type` discriminator column and, for the first
time, an actual reader of `derived_from_document_id` (`GET /documents/{id}/derived`); previously both
fields were write-only, round-tripped in `DocumentOut` but never queried by anything.

## Content Storage (3.6 Integration)

Object keys are **content-addressed**: `documents/{document_id}/{sha256}`. This avoids the chicken-and-egg ordering issue of "the upload needs a version number that has not yet been assigned" and automatically deduplicates identical content within the same document (e.g. repeatedly uploading the same file). For this, Document Service talks exclusively to the Storage Service's `PUT`/`GET /objects/{key}` over HTTP — no access to its internals or direct backend usage.

## Content-Type Detection & Format Whitelist (3.1/3.6, since P5d-S1)

The `content_type` stored on every upload is **determined server-side from the
actual magic bytes** (`content_type_sniffer.py`, `python-magic`/
`libmagic`) - no longer taken from the unchecked, browser-sent
`file.content_type` header. Fixes the issue that, e.g., `.txt`/`.json` arrive
with a generic or simply wrong content type depending on the browser/operating
system (user feedback after Phase 5c, see `PROGRESS.md`).
Sniffing runs before the virus scan (no unnecessary scan call for an
already-rejected format) and applies to creation *and* check-in alike.

An admin-editable whitelist (`UploadConfig`, same
single-row pattern as `OcrConfig`/`GuardConfig` of the other services)
allows checking the detected content type against a fixed list - an
unlisted format is rejected with `400` before content/metadata
are written. Empty list (default) = no restriction, identical
behavior to before P5d-S1.

**Authorization (Post-Roadmap Phase 38 Session 3)**: `PUT /upload-config` previously had no permission check at all, same for this service's other settings pages - `PUT /export-config`, `PUT /audit-trace-config`, `PUT`/`DELETE /audit-trace-role-overrides/{role}`, and `PUT /share-link-config`. All five now require `X-DMS-Principal` + the new capability `admin.document_config` (role `domain-admin-document-config`) - one shared capability across all of them rather than one per page, since they are all the same "who administers this service's installation-wide configuration" concern (mirrors `admin.object_config`'s existing precedent on object-type-service). See [ADR 0148](../adr/0148-admin-ui-authorization-full-alignment.md). The corresponding `GET` endpoints remain ungated (broad read access is needed for creation forms/UI to render).

## HTML Preview Hardening (Post-Roadmap Phase 21 Session 3, [ADR 0086](../adr/0086-html-preview-external-subresource-blocking.md); extended Post-Roadmap Phase 32 Session 5, [ADR 0134](../adr/0134-html-preview-hardening-srcset-poster-background-css-url.md))

`user-ui`'s `PreviewPane` renders HTML documents via a `sandbox=""` iframe with `srcDoc` (no `src` pointing to its own origin) - `sandbox=""` blocks script execution/top navigation/forms, but NOT the normal loading of subresources (images, stylesheets, ...), and a CSP header has only limited effect on `srcDoc` content without its own origin. Instead of a CSP header, `document-service` therefore neutralizes external references **server-side, at the source**: `download_current_content`/`download_version_content` check `content_type == "text/html"` (sniffing-based, see above - not the unchecked client header) and, on a match, call `html_preview_guard.rewrite_external_references` before the content is delivered.

The function parses with `BeautifulSoup`/`html.parser` (a new dependency, no existing HTML parsing tool in the project so far - `lxml` exists only for XML/BPMN in other services) and removes any `src`/`href`/`poster`/`background` reference that is not `data:`/`mailto:`/`tel:` or a pure fragment anchor (`#...`) - attribute-driven, not a hardcoded tag set (automatically covers `img`/`script`/`iframe`/`link`/`a`/`audio`/`video`/`source`/`track`/`embed`/`frame` and unusual tags alike). Relative paths are also blocked, since a `srcDoc` document has no safe, resolvable base URL. Directly after each removed reference, a visible marker is inserted (`[Blocked external request: <original-URL>]`) - the visibility in the rendered document required by the plan, instead of a silent removal. An existing `<meta charset>` is normalized to `utf-8` (the function always returns UTF-8 bytes, regardless of the originally declared encoding).

**Since Post-Roadmap Phase 32 Session 5** ([ADR 0134](../adr/0134-html-preview-hardening-srcset-poster-background-css-url.md)), the four gaps ADR 0086 originally deferred are closed:

- **`srcset`** (a comma-separated list of `<url> <descriptor>` candidates) is removed wholesale, not filtered candidate-by-candidate, the moment any one candidate would be blocked - split on a comma followed by whitespace rather than a bare comma, so a `data:` URI's own internal `base64,<payload>` comma isn't mistaken for the candidate separator.
- **`poster`/`background`** reuse the identical single-URL check/marker mechanism as `src`/`href` (same attribute-driven loop, just a longer attribute list).
- **CSS `url(...)`** inside `style` attributes and `<style>` blocks is matched via a targeted regex (not a full CSS parser) and replaced with an empty `url()` preceded by a `/* Blocked external request: ... */` comment - CSS content has no rendered-text equivalent of the `<span>` marker the other attributes get, so a comment is the closest analogue.

**Still deliberately NOT covered**: `<meta http-equiv="refresh" content="...;url=...">`, CSS `@import`, and script-driven requests from inline JavaScript (the latter already blocked by the `sandbox=""` iframe's own script-execution restriction) - narrower vectors left for a future session if a real leak ever shows up through one.

## Virus Scan Before Release (10.3, since P5-S1)

Every upload (creation *and* check-in) is checked **synchronously and before any write** against the Virus Scan Service (`VirusScanClient.scan(...)`) — not asynchronously via an event, see [ADR 0010](../adr/0010-virus-scan-synchronous-gating.md) for the reasoning. **Since P66-S3** ([ADR 0196](../adr/0196-document-service-force-unlock-failure-event-and-checkin-lock-precheck.md)): for check-in specifically, the lock-conflict precondition (`repository.check_lock_for_checkin`) now runs BEFORE the scan and the storage-service upload, not only inside `repository.checkin_version` afterward — a request that was always going to `409` on a lock conflict no longer pays for either. If the scan comes back positive, the request is rejected with `422` (`{"error": "virus_detected", "threat_name": ...}`) before content lands in the Storage Service or metadata in the service's own DB. If the Virus Scan Service is unreachable, the upload is likewise rejected (`503`, fail-closed instead of silently letting it through). For details on the engine (swappable, the default only detects the EICAR test signature) see `docs/services/virus-scan-service.md`.

## Editing Lock & Conflict Handling (4.2)

- A lock is bound to `locked_by` + `session_id` and automatically expires after a configurable timeout (`default_lock_timeout_seconds`, no background check needed — expiry is evaluated on the next access, analogous to the registry-service pattern).
- **Force-unlock deletes the lock entirely** rather than moving it into a third "supervised" state (a deviation from the literal concept description, see **ADR 0002** for the reasoning). Protection against silent data loss instead comes from an **always-active optimistic conflict detection** at check-in:
  - Every check-in specifies `expected_base_version_number`.
  - If this value matches the current main version → regular check-in, new main version.
  - If it differs (e.g. because someone else has checked in in the meantime after a force-unlock) → **conflict copy**: a standalone, still-retrievable version (`is_conflict=true`, filename `<name>_conflict_<user>_<timestamp>`), the main-version pointer does not move.
- One's own check-in always ends one's own lock (even in the conflict case — the source basis was outdated anyway).
- **Two sibling services automatically check in new versions when their processing actually changes the bytes** (ADR 0025 pattern): `signature-service` after signing a PDF, and, since a round of OCR user feedback, additionally `ocr-service` after embedding an invisible text layer into a previously text-layer-less scan (`created_by="system:ocr-service"`, see `docs/services/ocr-service.md` "Searchable PDF"). Both use exactly the same `expected_base_version_number` mechanism as any other check-in — no special path, no own conflict handling needed.
- **Four-eyes principle (4.3) for force-unlock optionally wired in since P6-S4**: `POST /documents/{id}/lock/force-release` first queries `GET /approval-config/document.force_unlock` at the Permission Service (`approval_client.py`). If approval is enabled, the lock is **not** released immediately, but an approval request is created (response `{status: "pending_approval", approval_request_id}`, lock remains in place) — actual execution happens only via the new `consumer.py` (this service's first NATS consumer at all) once `permission.approval.approved` arrives. Without configuration (default), behavior is unchanged: immediate execution, response `{status: "released", lock}`. For details/the architecture decision see [ADR 0022](../adr/0022-four-eyes-approval-via-events.md) and `docs/services/permission-service.md` "Four-Eyes Approval Mechanism".
- **Locked-document reminder, the first notification hook this feature has ever had (Post-Roadmap Phase 30 Session 4, [ADR 0111](../adr/0111-configurable-email-templates.md))**: `DocumentLock` gained a `reminder_sent_at` column, reset to `NULL` on every `acquire_lock` call (a fresh lock and a same-holder renewal both restart `locked_at`, so a previously sent reminder no longer applies to the new "how long has this been locked" clock). A new `_lock_reminder_poll_loop` (`Settings.lock_reminder_poll_interval_seconds`, default 900s; same idiom as `_retention_poll_loop`) publishes `document.lock.reminder` (`{title, locked_by}`) once a lock has sat unrenewed longer than `lock_reminder_threshold_seconds` (default 14400s/4h — deliberately far above `default_lock_timeout_seconds`, so an actively renewed edit session never fires it). `notification-service` sends an in-app notification directly to `locked_by` (see `docs/services/notification-service.md`).

## Retention & Legal Hold (5.2, since P7-S1)

A shared pair of fields covers both the regular retention period (5.2) and forced deletion (5.2a): `Document.retention_until` (date) + `full_deletion` (boolean). When `retention_until` is reached without an active legal hold, `full_deletion` decides: `false` → regular trash (existing `deleted_at` logic), `true` → direct physical deletion (see "Forced Deletion & Deletion Register" below).

- **No new BPMN/timer service**: `workflow-service` has no generic "callback after N days" mechanism, only real process instances with timer/boundary events. Instead, this service gets its own `_retention_poll_loop` (`Settings.retention_poll_interval_seconds`, default 3600s) — exactly the same idiom as `workflow-service`'s `_sla_poll_loop` ([ADR 0020](../adr/0020-sla-timer-polling.md)). A BPMN integration remains a later, optional extension; the concept itself explicitly allows direct, process-independent configuration on the object/object type. Since **Phase 44 Session 3** ([ADR 0164](../adr/0164-maintenance-mode-poll-loop-coverage.md)), the whole tick is skipped while system-wide maintenance mode (4.8) is active — same fix applied to `_lock_reminder_poll_loop`/`_folder_export_poll_loop` below, this service's other two Category B poll loops. Since **Phase 51 Session 4** ([ADR 0152](../adr/0152-maintenance-mode-service-to-service-enforcement-scoping.md) "Update"), the request-triggered "Category A" side is also covered: `POST /documents`, `POST /documents/{id}/versions`, and `POST /documents/{id}/redact` — the three endpoints that cascade into `storage-service`/`virus-scan-service`/`rendering-service` — reject with `503` while the gateway-forwarded `X-DMS-Maintenance-Active` header is `true`, via a local `_reject_during_maintenance` helper (same shape `workflow-service` already had since P6-S6).
- **Default period per object type**: `default_retention_days` on `ObjectType` (see `docs/services/object-type-service.md`) is resolved **once** into a concrete `created_at + default_retention_days` date when a document is created — not looked up repeatedly if the type default later changes. A `retention_until` manually set at creation/via `PUT .../retention` takes precedence.
- **Legal hold overrides any due action** (neither trash nor physical deletion nor a deletion reminder), while it is active (`legal_hold.released_at IS NULL`) — a literal implementation of 5.2. Multiple holds per document are possible; each must be released individually for the document to become "free" again.
- **Deletion reminder** (optional, `RetentionConfig.reminder_lead_days`): no own timer, but a third branch of the same poll loop — detects "within the lead time, reminder not yet sent" (`Document.deletion_reminder_sent_at`) and publishes `document.deletion.reminder` (consumed by `notification-service`, see there).
- **Trash with a restoration period**: `TrashConfig.restore_period_days` (default 30) determines how long `POST /documents/{id}/restore` remains possible after the soft delete (`409` afterward) — expired entries are physically cleaned up by the same poll loop (`trigger="trash_expiry"` in the deletion register, see below), **without** an automatic governance bypass (see there).
- **Authorization (Post-Roadmap Phase 38 Session 3)**: `PUT /documents/{id}/retention`, `PUT /retention-config`, and `PUT /trash-config` previously had NO permission check at all — a real, separate gap from legal hold (see below), only discovered when this session's own plan text (which assumed legal hold was still the open item) was checked against the actual current code. All three now require `X-DMS-Principal` + the new capability `admin.retention` (role `domain-admin-retention`, deliberately separate from `admin.legal_hold` — a hold PREVENTS deletion, retention administration SCHEDULES it), shared with the identical three endpoints on `folder-service`. `user-ui`'s `RetentionPanel`/`FolderRetentionModal` disable their "Save" button without this capability, the same UX-only pattern already established for the legal-hold buttons (ADR 0075). See [ADR 0148](../adr/0148-admin-ui-authorization-full-alignment.md).

## Attribute-Level Pseudonymization (5.2, Post-Roadmap Phase 41 Session 2, [ADR 0156](../adr/0156-attribute-pseudonymization-reversible-vault.md))

Concept 5.2's own GDPR-tension fix: pseudonymize individual personal-data attributes instead of hard-deleting the whole document under a retention obligation. Reversible (the user's explicit choice over one-way redaction, see ADR 0156) - the original value is encrypted, not destroyed.

- **Eligibility**: an attribute is only pseudonymizable if its object-type schema entry carries `personal_data: true` (a free-form key inside the already schema-free `Attribute` definition - no `object-type-service` code change needed, `dms_constraint_engine` already ignores unrecognized keys) AND actually has a non-empty value on the document. `admin-ui`'s `ObjectTypeEditor` has a matching per-attribute checkbox.
- **`POST /documents/{id}/attributes/{name}/pseudonymize`**: encrypts the current value (AES-256-GCM, `crypto.py` - same shape as `archival_service.crypto`, ADR 0029, deliberately duplicated rather than shared) into a new `pseudonymized_attribute` vault row, then overwrites `Document.attributes[name]` with the fixed placeholder `"[PSEUDONYMISIERT]"`. `409` if the attribute already has an active vault entry. Gated by `admin.attribute_pseudonymization` (role `domain-admin-pseudonymization`).
- **`POST /documents/{id}/attributes/{name}/reveal`**: decrypts and returns the original value **transiently, in the response only** - the live attribute stays the placeholder, nothing is restored in place. Always published as `document.attribute.revealed`, unconditionally (unlike `_should_log_document_access`'s configurable viewed/downloaded logging - re-exposing personal data is security-relevant every time). Gated by a SEPARATE capability, `admin.attribute_reveal` (role `domain-admin-pii-reveal`) - pseudonymizing reduces exposure (comparatively low-risk), revealing re-exposes it (materially higher-risk), the same reasoning ADR 0075 already used to split `admin.legal_hold` from `admin.deletion`.
- **`POST /documents/{id}/attributes/{name}/restore`** (P62-S2, ADR 0156's own named follow-up): "un-pseudonymizes" an attribute - unlike `reveal` above, this permanently writes the decrypted value back into `Document.attributes` in place and deletes the vault entry (`repository.restore_pseudonymized_attribute`), the inverse of `pseudonymize`'s "no second, orphaned vault entry" invariant. `404` if the attribute isn't currently pseudonymized. Same capability as `reveal` (`admin.attribute_reveal`), not the pseudonymization capability - permanently re-exposing the value is at least as sensitive as a transient reveal. Published as `document.attribute.restored`. The attribute can be pseudonymized again afterward exactly like a fresh one (the vault row is genuinely gone, not just cleared).
- **`GET /documents/{id}/attributes/pseudonymized`**: which attributes are currently pseudonymized (no plaintext) - gated like an ordinary document read, not the reveal capability.
- **Key**: `DMS_ATTRIBUTE_PSEUDONYMIZATION_KEY` (base64, 32 bytes) - deliberately its own key, not archival-service's `DMS_ARCHIVE_ENCRYPTION_KEY` (unrelated data, no existing trust relationship between the two). No fallback to a randomly generated key (same principle as `EnvKeyStore`) - a pseudonymize/reveal call without this configured fails `503`.
- **Vault-entry retention (since Phase 52 Session 3, [ADR 0169](../adr/0169-pseudonymization-vault-retention-tied-to-document-lifecycle.md))**: a vault entry has no independent expiry of its own - it is deleted automatically the moment its own document is hard-deleted (`repository.hard_delete_document`, reached via forced deletion, trash-expiry purge, or records-quarantine auto-delete), tied exactly to the same retention/legal-hold machinery documents already have, per Konzept 5.2's "real deletion only where no legal obligation stands in the way". This also fixed a real, latent bug: `hard_delete_document`'s dependent-row cleanup never included `pseudonymized_attribute` before, and its FK to `Document.id` has no `ondelete=` clause - any document with a vault entry would have hit an actual Postgres FK violation on its first forced-deletion/trash-purge/quarantine-auto-delete.
- **Automatic retention-expiry trigger (since Phase 58 Session 1, [ADR 0177](../adr/0177-pseudonymization-retention-trigger-and-folder-case-mirroring.md))**: `Document.retention_pseudonymize` (a new boolean, mutually exclusive with `full_deletion` - `PUT .../retention` rejects setting both with `422`) makes retention expiry pseudonymize every `personal_data: true` attribute with a live value automatically, instead of only via the manual endpoint above. `_retention_poll_loop`'s "due retention action" phase checks this flag first; when set, `_pseudonymize_eligible_attributes` runs (reusing the same crypto/vault primitives, `pseudonymized_by="system:retention-poll"`), then `retention_until`/`retention_pseudonymize` are cleared (`repository.mark_retention_pseudonymized`) so the document isn't reprocessed. Publishes `document.retention.pseudonymized` (attribute names) when at least one attribute was actually pseudonymized.

## Forced Deletion & Deletion Register (5.2a, since P7-S1)

Complementary to the regular retention period: the reverse scenario, where a document must be **mandatorily physically** deleted after expiry (`full_deletion=true`), including an optional deletion reason and a separate deletion register independent of the deleted object.

- **Deletion reason only transient on the document**: `Document.pending_deletion_reason` is held only between scheduling and actual execution (days/weeks apart is possible). At the actual physical deletion, the reason moves into the persistent `deletion_register_entry` row **and** into a `document.force_deleted` event (audit trail) — the `Document` row itself is completely removed. So the reason "survives" the object only in the register + audit trail, never as a property of a still-existing object.
- **Required/optional configurable**: `RetentionConfig.deletion_reason_required` (installation-wide default) + `ObjectType.deletion_reason_required_override` (tri-state, overrides the global default for individual document classes) — `PUT /documents/{id}/retention` rejects a missing reason with `422` if it is required per resolution.
- **Four-eyes principle (4.3, optional)**: reuses the existing force-unlock precedent 1:1 (`approval_client.py`, `consumer.py`) via the new action type `document.force_delete` — no change to `permission-service` needed other than the configuration row (`PUT /approval-config/document.force_delete`). If approval is enabled, the poll loop creates an approval request instead of immediate execution (`Document.force_delete_approval_requested_at` prevents duplicate requests on every further pass); the actual deletion happens only via a new consumer handler once `permission.approval.approved` arrives with `action_type == "document.force_delete"`.
- **Physical deletion** (`retention_actions.execute_forced_deletion`): deletes every `document_version` via `storage-service` with `bypass_governance=True` — the sanctioned exception to the object-lock protection from 5.1 (see `docs/services/storage-service.md` "Object Lock/WORM", [ADR 0030](../adr/0030-storage-object-lock-governance-mode.md)) —, writes the `deletion_register_entry`, removes the `Document`+`DocumentVersion` rows and publishes `document.force_deleted`. Trash expiry (`trigger="trash_expiry"`), by contrast, runs **without** an automatic bypass (`retention_actions.purge_expired_trash_entry`) — if blocked by a governance lock, the entry remains in place for a later pass, no silent data loss from an unintended bypass.
- **Deletion register not hash-chained** (unlike `audit-service`), **but backup-differentiated since P11-S4**: every row is additionally published as a regular event, which is written both into `audit-service`'s hash-chained ledger **and** into its separate deletion-register ledger, independent of the DB restore cycle (see `docs/services/audit-service.md`, `docs/operations/backup-restore.md`). A deliberately own, immediately queryable `GET /deletion-register` API in this service, instead of a dependency on an `audit-service` filter API.
- **Deletion reconciliation after restore (10.4, P11-S4)**: `POST /documents/{id}/reconcile-restore-deletion` (gate: `X-DMS-Roles` contains `dms-admin`) re-runs `execute_forced_deletion` — for the case where a restore unintentionally brought back an already forcibly deleted document. Referenced by `scripts/restore.sh`'s detection step, but not automatically invoked from there (see `docs/operations/backup-restore.md`).
- **Legal hold role check**: gated by `admin.legal_hold` since Post-Roadmap Phase 19 Session 10 ([ADR 0075](../adr/0075-legal-hold-rbac.md)), see "Open Points".

## Deletion-Request Workflow for Regular Users (5.2, since P7-S1c)

A third, independent retention scenario alongside the regular period and forced deletion: normal users should only be able to **request** a regular trash deletion, not execute it directly — including the requirement that even a privileged person may not delete alone.

- **Own action type `document.delete`**, separate from `document.force_delete` — the latter remains for the retention-triggered, poll-loop-driven forced deletion, `document.delete` instead gates the manual, user-triggered `POST /documents/{id}/trash`. Both independently configurable via `PUT /approval-config/{action_type}`.
- **Gate check directly in the endpoint**, exact same pattern as `force_release_lock` (4.2, P6-S4): `TrashResult{status: "trashed"|"pending_approval", document, approval_request_id}`. Enforced server-side, regardless of which UI path triggered the call.
- **No new self-approval logic needed** — `permission-service` already generically prevents the initiator and approver from being identical (`NotInitiatorAllowedError`). Satisfies "even a deletion admin may not delete alone" without any new role concept.
- **Consumer handler** (`consumer.py`, `_handle_delete_approved`) executes the previously deferred `repository.delete_document` after `permission.approval.approved` with `action_type == "document.delete"` — copy-paste pattern of the existing `document.force_unlock` branch.
- **Approval inbox**: a new, minimal `ApprovalsPane` in the user UI (not the admin UI, since regular users approve each other here) — see `docs/services/user-ui.md`. Deliberately filtered to only `document.delete`/`folder.delete`, no generic all-action-types inbox.

## Trash Family: Personal & Classified-Documents Trash (2.5, since P15-S1)

Full implementation of Concept §2.5's special trash areas (regular/personal/classified-documents trash), built on the already-existing retention/trash infrastructure above. See [ADR 0051](../adr/0051-papierkorb-familie-classification-via-object-type-scoped-global-endpoints.md) for the full architecture reasoning.

- **`deleted_by` column retrofitted**: `repository.delete_document`/`cascade_trash_by_folder_ids` already accepted `deleted_by` as a parameter, but never persisted it (a real gap found in P15-S0) — now a real `Document.deleted_by` column, a prerequisite for the personal trash. Reset to `None` again on `restore_document`/`cascade_restore_by_via_folder_id`.
- **New `scope` query parameter on `GET /documents/deleted`** (`personal`/`admin`/`admin_classified`) — purely additive, without `scope` the previous, folder-scoped, ungated behavior is unchanged (existing callers/tests unaffected). With `scope=personal`, every authenticated caller sees only `deleted_by == X-DMS-Principal` (401 without a principal header). With `scope=admin`, the `admin.deletion` capability is checked (`_require_deletion_permission`, `has_permission`, role `domain-admin-deletion` — since **Post-Roadmap Phase 39 Session 1**, [ADR 0150](../adr/0150-domain-admin-deletion-capability-migration.md), replacing the previous `trash_hard_delete_admin_role` string-role setting via `X-DMS-Roles`, which no longer exists). With `scope=admin_classified`, **since Post-Roadmap Phase 32 Session 4** ([ADR 0133](../adr/0133-document-service-classified-deletion-capability.md)), the `admin.deletion_classified` capability is checked instead (`_require_classified_deletion_permission`, `has_permission`, role `domain-admin-deletion-vs`) — replaces the previous `classified_trash_hard_delete_admin_role` string-role setting, which no longer exists either. `repository.list_deleted_documents`'s `classified` parameter filters directly on `Document.classification_level IS (NOT) NULL`. **Since Post-Roadmap Phase 31 Session 3** ([ADR 0114](../adr/0114-per-document-classification-level.md)): this used to be an indirect `object_type_id IN/NOT IN (...)` filter, resolved via a live `object_type_client.list_classified_document_type_ids()` HTTP call to `object-type-service` on every request (that method has since been deleted) — now a plain column check on the document's own field, since classification is no longer purely an object-type-level property, see "Classification Level" below.
- **`POST /documents/{id}/purge`'s classified branch migrated first** (Post-Roadmap Phase 32
  Session 4, [ADR 0133](../adr/0133-document-service-classified-deletion-capability.md)): if
  `Document.classification_level` is set, `admin.deletion_classified` is required. The non-classified
  branch followed the same pattern one phase later, **Post-Roadmap Phase 39 Session 1**
  ([ADR 0150](../adr/0150-domain-admin-deletion-capability-migration.md)): `admin.deletion`
  (`_require_deletion_permission`) instead of `trash_hard_delete_admin_role`. Both branches now use the
  same kind of gate; the setting is gone from both. Live-verified end-to-end: `403` with no grant, `204`
  with the real granted `domain-admin-deletion` (regular) or `domain-admin-deletion-vs` (classified) role,
  and `403` when a classified document is purged with only the regular role or vice versa.
- **New `POST /documents/{id}/purge`**: manual, immediate permanent deletion of a document already in the trash (409 otherwise), independent of the automatic `_retention_poll_loop`. Calls the same `retention_actions.purge_expired_trash_entry()` as the poll loop, now extended with optional `trigger`/`triggered_by` parameters (`trigger="manual_purge"` instead of `"trash_expiry"`, `triggered_by` = the real `X-DMS-Principal`) — no second deletion implementation. Gate identical to the `scope` resolution above (classified vs. regular, depending on the affected document's own `classification_level` since Post-Roadmap Phase 31 Session 3 — any set level counts, no live object-type-service call needed anymore) — `admin.deletion_classified` capability check vs. `admin.deletion` capability check, respectively, both real RBAC since Post-Roadmap Phase 39 Session 1 (ADR 0150) completed what Phase 32 Session 4 (ADR 0133) started.
- **`DeletionRegisterEntry.trigger`** extended with the value `"manual_purge"` (Pydantic `Literal` + model comment updated).
- **Schema drift found live and fixed**: `object_type_id` still carried `VARCHAR(128)` in this long-lived dev stack (a leftover from an early project phase, `create_all` never changes the type of existing columns) instead of the `Integer` long since declared in the model — unnoticed for equality comparisons, but the new `NOT IN` filter for the classified-documents trash exposed it live (`operator does not exist: character varying <> integer`). A new, guarded migration check in the lifespan (`information_schema.columns` check before `ALTER COLUMN ... TYPE INTEGER`) automatically corrects this on every affected restart, see [ADR 0051](../adr/0051-papierkorb-familie-classification-via-object-type-scoped-global-endpoints.md) "Live Verification Finding".

## Quarantine Area: Internal Creation Path Without Rescanning (2.5/10.3, since P15-S2)

`virus-scan-service`'s release endpoint (`POST /scans/{id}/release`) creates a real document from quarantined bytes on a resolved false positive, bytes that never went through `POST /documents`. Since this endpoint unconditionally scans every creation (10.3, ADR 0010), a repeated call would only reproduce the same (now classified as false positive) finding — especially with the default `eicar` engine, which always detects an EICAR signature as infected, regardless of context. See [ADR 0052](../adr/0052-quarantaene-bereich-internal-creation-endpoint-bypasses-rescan.md) for the full reasoning.

- **`POST /documents/from-quarantine-release`**: a new creation path intended exclusively for `virus-scan-service`. Refactoring: `_prepare_document_fields`/`_persist_new_document` combine the validation/creation logic shared between both endpoints (derivation check, folder/object-type validation, reference number assignment, retention defaults, storage upload, `repository.create_document`, event publication) — only the `virus_scan_client.scan()` call remains exclusive to `POST /documents`.
- **Second, independent role gate**: the `quarantine_release_admin_role` setting (default `dms-admin`) checks `X-DMS-Principal`/`X-DMS-Roles`, forwarded by `virus-scan-service` from the original caller — in addition to the `quarantine_admin_role` already checked there. No internal service auth in this project (see ADR 0052), hence two independent checks instead of one.
- **Own event type `document.created_from_quarantine_release`** (instead of `document.created`) with an additional `source_scan_id` payload field — automatically falls under the already-existing `document.>` wildcard, `audit-service` needed no code change for it.

## Audit Depth for the Forensic Trace (5.4b, since P7-S2c)

**Guests of other tenants (P105-S48, ADR 0288):** a caller with the role `og-guest` in `X-DMS-Roles`
(auth-service's guest token) is always traced, whatever the base configuration and role overrides
say.

**Target folder refused (P105-S48):** filing into or moving to a folder that folder-service refuses
the caller answers `403` „Kein Zugriff auf den Zielordner" (before, an unhandled `500`).

The basis for object-related traceability (forensic trace, see `docs/services/reporting-service.md`) includes gapless visibility of read access — until P7-S2c this service published no event at all for this (`GET /documents/{id}` and the content downloads ran completely unaudited). Since this session, this is configurably loggable:

- **Two new event types**: `document.viewed` (only on the single retrieval `GET /documents/{id}`, not on the listing) and `document.downloaded` (both content endpoints) — both fall under the already-existing `document.>` wildcard, `audit-service` needed no code change for it.
- **Base configuration + role overrides**: `AuditTraceConfig` (singleton, `log_viewed`/`log_downloaded`, **default both `true`** — maximum traceability as the factory setting) determines whether logging happens at all. `AuditTraceRoleOverride` (PK `role`) allows a per-role override per category (`null` = the base applies). **Since P66-S1 ([ADR 0194](../adr/0194-p66s1-small-security-fixes-bundle.md))**: `PUT /audit-trace-role-overrides/{role}` now checks the role actually exists as a Keycloak realm role via a new `AuthServiceClient.realm_role_exists()` (auth-service's ungated `GET /realm-roles`), returning `422` otherwise — closing the gap this section used to describe as "the same existing gap as for every other role name in this system".
- **Resolution** (`repository.resolve_should_log`, invoked via `main._should_log_document_access`): the caller's roles come from the already gateway-injected `X-DMS-Roles` header (same pattern as `_has_kennzeichen_admin_role` for the reference number generator). **Conflict rule for multiple assigned roles with contradictory overrides**: if any role has an explicit `true` override, logging happens ("log" wins) — only if *all* roles with an override say `false` is nothing logged, otherwise the base applies. Security-first: a role that demands more logging cannot be silently undermined by another role of the same user.
- **The actor** (`actor` in the published event) comes from the gateway-injected `X-DMS-Username` header — if missing (e.g. a direct call not going through the gateway), `actor` stays `null`, but the event is still published (the base default remains authoritative).
- **Configured locally rather than centrally**, deliberately like every other config in this system (`UploadConfig`, `RetentionConfig`, ...) — avoids a synchronous cross-service config lookup on the hot read path (every document click/download).
- **Admin UI**: `/audit-trace-settings/` (`AuditTraceSettings`, see `docs/services/admin-ui.md`).

## Records Disposal & Long-Term Archiving (5.6, since P7-S3)

This service remains the sole authority for the document lifecycle fields (already carrying `retention_until`/`legal_hold`/audit depth), a new `archival-service` handles only the actual transfer mechanics (PDF/A conversion, archive storage, dehydration, retrieval) — the same division of responsibility as `reporting-service` has toward this service.

- **Triggered the same way as `default_retention_days`**: `ObjectType.default_archive_after_days` (see `docs/services/object-type-service.md`) is resolved once into `Document.archive_after` when a document is created. Additionally, a manual trigger: `POST /documents/{id}/archive-request` sets `archive_after=now` if not already set/due — independent of the `retention_until`/`full_deletion` branch (5.2), since records disposal per the concept is explicitly *supplementary* to the regular retention period, not a third branch of the same decision.
- **`archival-service` queries/updates exclusively via the new endpoints** (`GET .../due-for-archival`, `PUT .../archived`, `.../dehydrated`, `.../rehydrated`, `GET .../has-active-hold`) — no direct DB access, same principle as every other service boundary in this system (3.1). **Since Post-Roadmap Phase 38 Session 2**: the three disposal callbacks (`PUT .../archived`/`.../dehydrated`/`.../rehydrated`) require `X-DMS-Principal` + the new capability `document.disposal_callback` (401/403) — previously ungated, relying purely on network topology. `archival-service` asserts a fixed service identity (`X-DMS-Principal: archival-service`, see `DocumentClient` in `docs/services/archival-service.md`), granted the capability via a dedicated seeded role (`archival-service-callback`, auto-created on every fresh installation — not part of the "everyone" group, since this is a machine-to-machine callback with exactly one legitimate caller, not a regular business action). `GET .../due-for-archival`/`GET .../has-active-hold` remain deliberately ungated (read-only, no destructive effect).
- **"Dehydrating" instead of physical deletion**: the `Document` row remains fully intact on records disposal (`archived_at`/`archive_format`/`dehydrated_at` set, metadata still discoverable via `GET /documents/{id}`, a literal concept requirement) — only the content on the live storage targets is removed by `archival-service` after a configurable transition period. **Since Post-Roadmap Phase 19 Session 11** ([ADR 0076](../adr/0076-root-folder-mail-regex-dehydration-409.md)), `GET /documents/{id}/content` and `.../versions/{n}/content` check `document.dehydrated_at` BEFORE the storage call and return `409` with a retrieval hint instead of a generic `404` that could be mistaken for a real data inconsistency.
- **Legal hold blocks only dehydration, not archiving itself**: `GET /documents/{id}/has-active-hold` (new, reuses the existing `repository.has_active_hold` logic from 5.2) is queried by `archival-service` before every dehydration step — an additional, safe archive copy does no harm, but removing the live copy does.
- **Three new events** (see below) are published by this service, not by `archival-service` itself — consistent with the rule that only the domain owner (`document` stream) publishes `document.*` events.

## License-Limit Block on New Creations (Concept 9.3, since P9-S2, extended Post-Roadmap Phase 42 Session 2)

`POST /documents` checks, as its first action (before any attribute/constraint validation) via a thin `license_client.py` (`LicenseLimitClient`, 30s TTL cache, fail-open "not exceeded"), whether `license-service`'s `GET /license/status` reports the `"documents"` dimension in `limits_exceeded` — if so, `403`. Existing documents, new versions (`POST .../versions`), and restoration from the trash remain unaffected for THIS dimension ("does not retroactively block existing data, but does prevent new creations", Concept 9.3 verbatim). Direct call to `license-service`, not via registry mediation — that only concerns component license status (`licensed`/`demo`/`unlicensed`), not usage limits.

**Since Post-Roadmap Phase 42 Session 2**: the `"storage_gb"` dimension is checked too, bringing it to parity with `"documents"` (the plan's own framing: `documents`/`storage_gb`/`users` all block, not just the first). Unlike `documents`, `storage_gb` measures bytes, not document rows, so its scope is different by design rather than an oversight: it is checked once, centrally, inside the shared `_persist_new_document()` helper that `POST /documents`, `POST /documents/from-quarantine-release`, and the redaction endpoint (`POST /documents/{id}/redact`) all funnel through — one check covers all three callers (and any future one) rather than three duplicated checks. It is ALSO checked in `POST /documents/{id}/versions` (`checkin_version`), which is deliberately excluded from the `documents` dimension (no new document row) but genuinely adds new bytes to storage, so a full storage license must still block it. See `docs/services/license-service.md`'s "Usage-Limit Blocking (9.3), All Three Dimensions" for the full picture across `document-service`/`auth-service`.

## Events

**Published** (stream `document`, `ensure_stream=True`):

| event_type | payload |
|---|---|
| `document.created` | `{title, created_by, folder_id}` (since P7-S2b: `folder_id` additionally in the payload, basis for the `reporting-service` document-volume report's folder grouping, see `docs/services/reporting-service.md`), plus `{derived_from_document_id}` for an editing copy (since P6-S3, see below) | Since **P92-S1** also `{version_number, content_type, filename}` (ADR 0248).
| `document.version.created` | `{version_number, is_conflict, created_by}`, since **P92-S1** also `{content_type, filename}` ([ADR 0248](../adr/0248-validating-externally-signed-incoming-documents.md): signature-service's incoming-signature check skips versions it doesn't handle without downloading them) |
| `document.lock.force_released` | `{original_locked_by, released_by, reason}` |
| `document.force_unlock.failed` | `{approval_request_id, released_by, reason}` (since **P66-S3**, [ADR 0196](../adr/0196-document-service-force-unlock-failure-event-and-checkin-lock-precheck.md)) — an approved force-unlock's queued execution failed (e.g. the lock was already resolved another way by the time approval arrived); makes the failure visible system-wide instead of only in a local log line |
| `document.metadata.updated` | `{title}` (since P4-S4) |
| `document.reassigned` | `{run_id, attribute, old_value, new_value, kennzeichen_before, kennzeichen_after, renumbered}` (since P105-S61, ADR 0289 Decision 7), `actor` reorg-service, `on_behalf_of` the starter; only when something changed |
| `document.deleted` | `{deleted_by}` |
| `document.deletion.reminder` | `{retention_until, full_deletion}` (5.2a, since P7-S1, consumed by `notification-service`) |
| `document.lock.reminder` | `{title, locked_by}` (4.2, since Post-Roadmap Phase 30 Session 4, consumed by `notification-service`, [ADR 0111](../adr/0111-configurable-email-templates.md)) |
| `document.force_deleted` | `{trigger: "forced_deletion", reason, triggered_by}` (5.2a, since P7-S1) |
| `document.trash_purged` | `{trigger: "trash_expiry"}` (5.2a, since P7-S1) |
| `document.viewed` | `{}` (forensic trace, 5.4b, since P7-S2c) — only on `GET /documents/{id}` (single retrieval), **not** on the listing route `GET /documents?folder_id=`, to avoid generating dozens of events per folder listing. Depends on the audit depth configuration, see below |
| `document.downloaded` | `{version_number}` (forensic trace, 5.4b, since P7-S2c) — both content endpoints. Depends on the audit depth configuration, see below |
| `document.archived` | `{archive_format}` (5.6, since P7-S3) — callback from `archival-service` once the archive copy is verified |
| `document.dehydrated` | `{}` (5.6, since P7-S3) — callback from `archival-service` after the live storage copy has been removed |
| `document.rehydrated` | `{}` (5.6, since P7-S3) — callback from `archival-service` after a successful retrieval |
| `document.share_link.created` | `{token, expires_at}` (4.2a, since P14-S10) |
| `document.share_link.revoked` | `{token}` (4.2a, since P14-S10) |
| `document.share_link.viewed` | `{token}` (4.2a, since P14-S10) — public metadata retrieval, `GET /public/share-links` |
| `document.share_link.accessed` | `{token}` (4.2a, since P14-S10) — public content download, `GET /public/share-links/content` |

**Consumed** (since P6-S4, this service's first consumer at all): `permission.approval.approved` — relevant for `action_type == "document.force_unlock"` (force-unlock, since P6-S4) and, since P7-S1, additionally `action_type == "document.force_delete"` (executes the previously deferred forced deletion, see "Forced Deletion & Deletion Register" above); all other action types are ignored.

**Audit integration**: since this session, Audit Service additionally consumes `document.>` (previously only `registry.>`) — 4.2 explicitly requires complete auditing of force-unlock/conflict copy. Force-unlock and the conflict copy possibly resulting from it generate two separate events that can nonetheless be linked in the audit trail via `subject=document_id`.

**Rendering integration (since P5-S2)**: Rendering Service consumes `document.created`/`document.version.created` in order to automatically generate replacement representations/previews (see `docs/services/rendering-service.md`) — a pure consumer relationship, this service itself knows nothing about the Rendering Service.

## Self-Registration (Concept 3.2a, since P4-S1)

Registers itself with the registry on startup (`libs/dms-registry-client`: register, periodic heartbeat, deregister on shutdown) - basis for the API Gateway's routing (`docs/services/gateway-service.md`). Opt-in via `DMS_REGISTRY_SERVICE_BASE_URL`/`DMS_SELF_ADDRESS`; without both values the service runs unchanged without discovery.

## Sensors (Concept 10.1, P11-S1)

`document-service` is one of the two sensor pilots (not a full retrofit, see the P11-S0 finding): registers two sensors on self-registration — `document.upload.duration` (histogram, group `performance`, cost `expensive`, literally the Concept 10.1 example name; measured around `POST /documents`, the timer only starts if the sensor is actually active) and `document.count.active_total` (gauge, group `capacity`, cost `cheap`, uses the same `repository.count_active_total` query as `GET /documents/count-active-total`, sampled periodically). Both exposed via an own `GET /metrics`. Activation status comes via TTL poll from `monitoring-service` (`libs/dms-metrics-client.SensorConfigClient`), which also operates the actual sensor registry (catalog + on/off configuration) and scrapes this endpoint — details in `docs/services/monitoring-service.md`/`docs/operations/monitoring.md`.

## Public Share Link (4.2a, since P14-S10)

Time-limited, unauthenticated read access to exactly one document, via a `secrets.token_urlsafe(32)` token (also the primary key of the `share_link` table, no separate ID field). Installation-wide switch (`ShareLinkConfig`, `enabled`/`max_validity_days`) — when disabled, all four affected endpoints return `404` instead of `403` ("no API route reachable", the closest approximation without a restart, see ADR 0047) and already-issued links become invalid immediately as well, not only new creations blocked.

**Creation** (`POST /documents/{id}/share-links`) checks — new for this service at the time — a real check against `permission-service` (`permission_client.PermissionServiceClient.check`, `access_type="read"`), whether the requesting person holds `document.share_link.read` on the target folder (the first real read-permission check in `document-service`, which until then only knew the four-eyes-principle approval mechanism; originally checked plain `document.read`, renamed to a dedicated permission in **Post-Roadmap Phase 38 Session 4**, [ADR 0149](../adr/0149-teamspace-permission-anchoring-broad-rbac-retrofit.md), once `document.read` itself started being granted to "everyone" for ordinary document access — reusing that string here would have let any authenticated principal mint a public, anonymous link to any document). **Listing** (`GET /documents/{id}/share-links`) checks the same dedicated permission. `expires_at` must lie in the future and within `max_validity_days`, otherwise `400`.

**Public access** runs via two endpoints without `X-DMS-Principal` (`GET /public/share-links`/`GET /public/share-links/content`), reachable via `gateway-service`'s `public_routes` exception list (see `docs/services/gateway-service.md`) — the token deliberately travels as a query parameter, not as a path segment (see ADR 0047). `PublicShareLinkOut` returns only the minimum (`title`, `content_type`, `size_bytes`, `expires_at`), no `attributes`/`folder_id`/`created_by`. Expired/revoked (but known) links return `410 Gone` with a distinguishable error message — no information leak, since the requesting person already legitimately holds the token.

**Revocation** (`DELETE /share-links/{token}`) is only permitted for the creating person or `X-DMS-Roles: dms-admin` (configurable, `share_link_revoke_admin_role`), idempotent.

## Office Direct Editing: WebDAV Edit Token (Ad hoc Post-Roadmap, see ADR 0061)

A short-lived (`webdav_edit_token_ttl_hours`, default 8h), document-scoped `WebdavEditToken` — structurally modeled on `ShareLink` (`token` as PK), but additionally with `principal_id` (the identity `webdav-connector` uses as the lock holder at check-in). Issuance (`POST /documents/{id}/webdav-edit-tokens`) and listing (`GET /documents/{id}/webdav-edit-tokens`) require `document.webdav_edit.write` (`check`, `access_type="write"`), not a read-only permission — an edit token grants write access, not merely read access like a share link. Originally checked plain `document.write`; renamed to this dedicated permission in **Post-Roadmap Phase 38 Session 4** ([ADR 0149](../adr/0149-teamspace-permission-anchoring-broad-rbac-retrofit.md)) for the same reason as the share-link permission above. `GET /documents/{id}/webdav-edit-tokens` lists active tokens (basis for a later revocation UI, not yet built). `DELETE /webdav-edit-tokens/{token}` is, like the share link, only permitted for the creating person or an admin role.

`GET /internal/webdav-edit-tokens/{token}` is purely east-west (no gateway, no `X-DMS-Principal`, `webdav-connector` calls `document_service_base_url` directly) and resolves a token to `{document_id, principal_id}`, or returns 404/410 on expiry/revocation/an unknown token. Re-checking permissions during an ongoing editing session deliberately does NOT happen — checked only at issuance, the same limitation category as with the share link.

## PDF Export with Export History & Combined Folder Export (Post-Roadmap Phase 28, [ADR 0107](../adr/0107-pdf-export-two-pass-merge-subnumbering.md)/[ADR 0108](../adr/0108-export-history-as-audit-service-query.md))

"Export" alongside "Download": `POST /documents/{id}/export` returns a PDF of the document's current version plus its export history (queried from `audit-service`'s `document.exported` event log, see ADR 0108 — no dedicated storage of its own) in a configurable order. `GET`/`PUT /export-config` (`ExportConfig`, single-row, `history_position: "before"|"after"`, default `"after"`) sets the installation-wide default; an optional `?history_position=` query param overrides it per call. All PDF conversion/merge/stamping happens in `rendering-service` (`POST /render/export/document`, see docs/services/rendering-service.md) — this service only fetches content + history and orchestrates. Publishes `document.exported` unconditionally (not gated by `AuditTraceConfig`, unlike `document.downloaded` — the export history section IS the feature, not an optional trace).

**Combined folder export** (`POST /folders/{id}/export`) creates an async `FolderExportJob` (`202`, poll `GET /folder-exports/{id}` until `completed`/`failed_permanent`, then `GET /folder-exports/{id}/content`) instead of blocking the request — converting every contained document plus merging can take long for a large folder. Same resilience shape as `ArchivalTransfer` (ADR 0078): `attempts`/`next_retry_at` full-jitter backoff, `failed_permanent` as the real terminal state. `_folder_export_poll_loop`/`_run_folder_export_tick` (`main.py`) process due jobs; `list_documents_for_folder_export` (`repository.py`) orders contained documents by `Kennzeichen` (reference number, falling back to title) for a meaningful table of contents — `list_documents_by_folder`'s plain alphabetical-by-title order isn't. Combined-export bytes are stored via the existing `StorageClient.upload()` (key `folder-exports/{job_id}.pdf`), same as any other generated artifact.

`_build_document_export_pdf`/`_run_folder_export_tick` take their `storage`/`rendering_client`/`audit_client` as explicit parameters rather than reading `app.state` (unlike most poll loops in this service) — discovered during testing that httpx clients constructed on one event loop can't be reused from another; matches archival-service's `pipeline.run_active_transfers_tick`'s existing dependency-injection shape.

New settings: `rendering_service_base_url` (default `http://localhost:8011`), `audit_service_base_url` (default `http://localhost:8002`), `max_folder_export_attempts` (5, same as `archival-service`'s `max_archival_attempts`), `folder_export_poll_interval_seconds` (30.0). **Both new base URLs must be set via `DMS_RENDERING_SERVICE_BASE_URL`/`DMS_AUDIT_SERVICE_BASE_URL` in `docker-compose.yml`** — the `Settings` defaults only work outside Docker; a real, live bug (502 with no matching rendering-service log entry at all) was found and fixed during this session's own live verification when this wiring was initially missed.

## Output Stamping in the Export Pipeline (Post-Roadmap Phase 31 Session 6, [ADR 0117](../adr/0117-output-stamping-qr-barcode-position-export-pipeline.md))

`ExportConfig` gained four new fields making output stamping (rendering-service's generalized
`watermark.py`, see `docs/services/rendering-service.md` "Output Stamping") an **optional automatic step**
of every export, single-document and folder alike: `stamp_enabled` (default `false` — a fresh
installation's export behavior is unchanged), `stamp_type` (`"text"`/`"qr"`/`"barcode"`, default `"qr"`),
`stamp_value_template` (a `str.format()` template resolved against the exported document —
`{document_id}`/`{kennzeichen}`, default `"{kennzeichen}"` — same placeholder mechanism as
object-type-service's `kennzeichen_format`), `stamp_position` (one of rendering-service's four page corners
or, text-only, `"diagonal-center"`, default `"bottom-right"`).

- **`PUT /export-config` validates both new cross-field rules immediately**: `422` if `stamp_position=
  "diagonal-center"` together with a non-`"text"` `stamp_type` (a rotated QR/barcode would be unscannable),
  and `422` if `stamp_value_template` contains a placeholder other than `{document_id}`/`{kennzeichen}`
  (a dry-run `.format()` call against throwaway values) — a bad template is caught at configuration time,
  not discovered only the next time someone exports.
- **Applied per document, inside the already-existing `_build_document_export_pdf` helper** — the same
  function already shared by the single-document export endpoint and the folder-export job's per-document
  loop — right after `RenderingClient.export_document()` produces the Pass-A PDF (document + history +
  local footer) and before it's returned. A new `RenderingClient.stamp()` proxies to rendering-service's
  `POST /render/watermark` with the resolved value/type/position. Because this runs per document rather
  than once on a folder export's final combined PDF, every page of a combined export still carries the
  identity of its own source document after the merge — the point of "paper-trail reconciliation": a stray
  printed page must be traceable back to which document it came from.
- **`FolderExportJob` freezes the four resolved stamp fields at job-creation time**, same reasoning as the
  pre-existing `history_position` freeze on the same model — a job can sit `pending` for a while before its
  tick runs, and shouldn't silently pick up a stamping-policy change made after the export was requested.
- **Deliberately config-only, no per-call override** (unlike `history_position`'s `?history_position=`
  query override) — stamping is an installation-wide compliance/reconciliation policy, not a per-export
  stylistic choice; adding an override matrix wasn't asked for and would be speculative scope.

## Accessibility: Export Warning for Untagged PDFs (14.2, Post-Roadmap Phase 31 Session 8, [ADR 0119](../adr/0119-accessibility-pass-badges-gender-neutral-text-tagged-pdf-warning.md))

`GET /documents/{id}/export/accessibility-check` answers one question — "will this document's export be a
tagged, screen-reader-friendly PDF?" — checked against the **source**, not the export output (the pipeline
never produces a tagged PDF regardless of input, see `docs/services/rendering-service.md` "Accessibility:
Tagged-PDF Check"). Resolution shortcuts on `content_type` first: any non-PDF current version returns
`{is_pdf: false, is_tagged: false}` immediately, no storage download and no `rendering-service` call — an
Office document or image is never structurally a tagged PDF after conversion, so there's nothing to check.
Only an already-`application/pdf` source triggers the real check: content is fetched from `storage-service`
and handed to `rendering_client.check_tagged_pdf()` (`POST /render/pdf-tag-check`). Same `document.export.read`
gate as export itself (dedicated permission since [ADR 0149](../adr/0149-teamspace-permission-anchoring-broad-rbac-retrofit.md),
was plain `document.read`) — the response reveals nothing more sensitive than the export action already would.
`user-ui`'s `PreviewPane` fetches this proactively per active document/version and shows a non-blocking,
dismissable-by-navigation `role="status"` warning next to the "Exportieren" button — never a confirmation
dialog gating the click, matching the plan's own wording ("an explicit warning", not a required gate).

## Acting Identity (P85-S2, [ADR 0240](../adr/0240-acting-identity-from-verified-principal.md))

These routes record the request principal as the actor, no longer a body/query field: force-release,
trash, `DELETE /documents/{id}`, cascade trash/restore, legal holds (set/release) and records quarantine
(set/release).
- **Force-release** additionally requires the new capability `admin.document_lock` (role
  `domain-admin-document-locks`). Before, any authenticated principal could release anyone's lock.
- **Cascade trash/restore** are called by folder-service *on behalf of* the user who trashed or restored
  the folder (`X-DMS-On-Behalf-Of`). The documents' `deleted_by` is that user, and the events carry
  `folder-service` as `actor` and the user as `on_behalf_of`.
- **Permission checks** keep their existing subject (the principal).
- **The former body fields** (`deleted_by`, `restored_by`, `set_by`, `released_by`) were ignored during
  P85 and removed from the request schemas in P85-S5. A client that still sends one is not rejected; the
  value is simply dropped.
- **No principal means `401`.**

**Since P85-S4 the remaining write routes follow the same rule:**
- **Routes:** upload, upload from quarantine release and new versions (the form field `created_by` is
  ignored); register, promote, classification and declassify; pseudonymize, reveal and restore; redact;
  lock acquire and release.
- **The lock holder is the acting identity.** Releasing and checking in need that same identity. For
  users that means the token's `sub`, not the user name; showing names in the UIs is P86-S2.
- **Internal callers that create documents or versions act on behalf of the user:** mail-connector
  (mailbox user), archival-service (importer), signature-service (the signer's principal, before a
  display name), teamspace-service (folders, the creator) and the virus-scan call from upload.
  ocr-service acts as itself.
- **Inbound migration** writes on behalf of `peer:<installation>/<remote creator>` (ADR 0240 Decision 8).

## Folders in use (P101-S4)

`POST /documents/folders-in-use {folder_ids}` (only `X-DMS-Principal: folder-service`) returns the folders
any document still points at, deleted and held ones included. folder-service keeps an expired trash folder
until none is left (ADR 0268 addendum).

## Open Points

- ~~**Reference number display in the frontend** (before the filename, globally or overridable per object type) not yet wired up — follows with P5e-S3.~~ — **closed at P5e-S3**: `apps/user-ui/src/lib/kennzeichen.ts` (`resolveKennzeichenDisplay`/`formatDocumentTitle`) is wired into `ExplorerPane.tsx`/`FolderTree.tsx`, plus admin-ui's `ObjectTypeEditor`/`/kennzeichen-settings/` page. Stale forward-reference, found and struck during Phase 65+'s gap-analysis round.
- ~~**`document.viewed`/`document.downloaded` cover only documents** (5.4b, since P7-S2c) — folder read access (`folder-service`) remains unaudited, was not part of the concept text ("read ... documents").~~ — **closed in P71-S2** ([ADR 0206](../adr/0206-p71s2-forensic-trace-coverage-bundle.md)): `folder-service` now publishes `folder.viewed` on single-item `GET /folders/{id}`, gated behind a new `AuditTraceConfig.log_viewed` toggle — deliberately a smaller cut than this service's own `AuditTraceConfig`/`AuditTraceRoleOverride` mechanism, see `docs/services/folder-service.md` "Audit Depth". ~~Likewise no existence check of role names in `AuditTraceRoleOverride` against `permission-service`/Keycloak — the same existing gap as for every other role name in the system.~~ — **closed in P66-S1** ([ADR 0194](../adr/0194-p66s1-small-security-fixes-bundle.md)): `PUT /audit-trace-role-overrides/{role}` now validates against auth-service's `GET /realm-roles`.
- ~~**No role assignment API/UI**: `dms-admin` currently must be assigned directly via the Keycloak Admin Console (see above, "Reference Number Generator").~~ — **API closed in Phase 78 Session 3**, see `docs/services/auth-service.md` "Realm Role Management". Still no admin-UI page for this specific capability, Keycloak Admin Console remains the practical path for a human operator.
- Four-eyes principle for force-unlock optionally available since P6-S4 (see above) — default remains ungated **by deliberate, project-wide design** (ADR 0022: "configurable per action type, not globally enforced" applies uniformly to every gated action type except the one, `auth.superuser.activate`, intentionally pre-seeded otherwise — force-unlock following the same default as every other action type is not itself a gap, confirmed during **P66-S3**'s review, [ADR 0196](../adr/0196-document-service-force-unlock-failure-event-and-checkin-lock-precheck.md)). ~~likewise no feedback channel that notifies `permission-service` of a failed (e.g. meanwhile otherwise resolved) execution~~ — **partially closed in P66-S3**: `consumer.py` now publishes `document.force_unlock.failed` on this exact failure, making it visible system-wide (audit-service records every event) — `permission-service` itself does not yet consume it to update `ApprovalRequest.status` (a larger state-machine change, e.g. adding an `"execution_failed"` status, that ADR 0022 already named as future work and this session did not attempt).
- **Folders have had their own, parallel retention/legal-hold/forced-deletion pattern since P7-S1b** (`folder-service`, own tables instead of reusing the ones here) — this service is synchronously integrated via the new `cascade-trash`/`cascade-restore`/`count-active` endpoints (see above) when a folder is moved to/restored from the trash, or checked for non-emptiness before forced deletion. See `docs/services/folder-service.md`.
- ~~No legal hold role check (5.2, since P7-S1) — who may set/release a hold is unrestricted~~ — **resolved in Post-Roadmap Phase 19 Session 10** ([ADR 0075](../adr/0075-legal-hold-rbac.md)): new domain-admin role `domain-admin-legal-hold` (`admin.legal_hold`). `GET /legal-holds`/`GET .../has-active-hold` deliberately remain ungated.
- ~~Deletion register not backup-differentiated (5.2a) — compensated only via the Audit Service hash chain, see above; real backup separation only arrives with Phase 11.~~ — **closed at P11-S4**, see above ("Deletion register not hash-chained... but backup-differentiated since P11-S4"). Duplicate bullet, left un-struck when that session shipped.
- **Deletion register/legal hold tables live in this service instead of a dedicated compliance service** — deliberate, to avoid a premature extraction before the need is established across more than one object type (to be re-evaluated once, e.g., cases also need retention, Phase 15).
- ~~**No admin UI toggle for `document.delete`/`document.force_delete`/`document.force_unlock`** (5.2, since P7-S1c) — an identical, already-existing gap, configurable only via the raw `PUT /approval-config/{action_type}` API. A generic "four-eyes principle settings" page for all action types would be a sensible but separate future cut.~~ — **closed at Post-Roadmap Phase 22 Session 3** ([ADR 0089](../adr/0089-approval-settings-ui-config-endpoint-stays-ungated.md)): `ApprovalSettings.tsx` is exactly this generic page. Stale bullet, found and struck during Phase 65+'s gap-analysis round.
- **Approval inbox filtered only for `document.delete`/`folder.delete`** (5.2, since P7-S1c) — not a general replacement for a full deletion-register/restoration cockpit; per user feedback, a precursor to a later-planned "administrative trash" (presumably Phase 15 "special areas").
- **Case references (2.3, since P6-S3)**: the new `case-service` only accesses `current_version_number`/`deleted_at` read-only via `GET /documents/{id}` — nothing needed to change here for that. Editing copies (also 2.3), by contrast, are this session (see above) — no new endpoint, three optional provenance fields on `POST /documents`. Replacement representations (2.4) have been implemented since P5-S2 (see `docs/services/rendering-service.md`), without this service needing any change for it — the Rendering Service consumes the already-existing `document.>` events and calls the already-existing version/content endpoints.
- **No existence check for `originating_case_id`**: an opaque reference to a case in `case-service`, analogous to `folder_id`/`object_type_id` — an unknown value is not rejected.
- Virus-scan gating increases upload latency by the scan time and also scans even when a check-in would be rejected anyway due to an outdated `expected_base_version_number`/lock conflict (unnecessary but not incorrect work) — see ADR 0010 "Consequences".
- No retroactive check and no cycle detection for `allowedParentTypes` (see ADR 0013) — the same limitation as in the Object-Type/Folder Service.
- ~~**`GET /documents/{id}/content` returns a plain `404` after dehydration** (5.6, since P7-S3) instead of a more specific 409 with a retrieval reference~~ — **resolved in Post-Roadmap Phase 19 Session 11** ([ADR 0076](../adr/0076-root-folder-mail-regex-dehydration-409.md)), see "Records Disposal & Long-Term Archiving" above.
- ~~**No existence check that `archival-service` is the calling instance of the internal records-disposal endpoints** (5.6, since P7-S3) — `PUT .../archived`/`.../dehydrated`/`.../rehydrated` are, like most endpoints in this system, ungated~~ — **resolved in Post-Roadmap Phase 38 Session 2**, see "Records Disposal & Long-Term Archiving" above. ~~`create_document` itself still has no per-request human principal/permission check of its own caller (a separate, larger gap, deliberately not retrofitted in this session — see `docs/services/virus-scan-service.md` "Authorization" for how `POST /scan`'s equivalent gap was worked around instead of requiring this fix first).~~ — **resolved in Post-Roadmap Phase 38 Session 4** ([ADR 0149](../adr/0149-teamspace-permission-anchoring-broad-rbac-retrofit.md)): `create_document` now requires `X-DMS-Principal` and checks `document.write` on the target folder, its first-ever principal parameter. Note also: `case-service`'s analogous `PUT /cases/{id}/archived` callback was examined against this same finding and deliberately left ungated — it already carries its own explicit architecture decision ([ADR 0070](../adr/0070-case-service-rbac.md)) with the identical "machine-to-machine, network topology is the trust boundary" rationale; revisiting that decision was judged a separate scope question, not folded into this fix.
- ~~**Beyond the "sensitive" endpoints above (share links, WebDAV edit tokens, redaction, export), the PRIMARY document paths (`POST /documents`, `GET /documents/{id}`, `.../content`, `PATCH`, check-in, trash/restore, listing, locks) had NO permission check at all**~~ — **resolved in Post-Roadmap Phase 38 Session 4** ([ADR 0149](../adr/0149-teamspace-permission-anchoring-broad-rbac-retrofit.md)): all of these now check real `document.read`/`document.write` against `permission-service`'s resource tree, granted to "everyone" for ordinary documents (preserving default openness) while a teamspace's root folder is excluded via `inherit=False` — teamspace membership (ADR 0043) is now the actual, working enforcement for direct document-service access, not just for `search-service`. `cascade-trash`/`cascade-restore` (internal, called only by `folder-service`), pure counts, and status-visibility endpoints (`archive-request`/`.../status`, `has-active-hold`, `has-active-quarantine`) remain deliberately ungated, same network-topology-trust precedent as elsewhere in this file. ~~`list_documents_by_kennzeichen` (cross-folder global search used by `mail-connector`) also remains ungated — row-level filtering there would be a separate, larger effort.~~ — **closed in P56-S2** ([ADR 0176](../adr/0176-document-service-kennzeichen-lookup-row-level-rbac.md)): now requires `X-DMS-Principal` and row-level filters via the already-existing `check_batch` primitive — no new client method, no per-candidate fan-out (one batched call regardless of candidate count). `mail-connector`'s own call site needed no change — its `DocumentClient` already sent a fixed `X-DMS-Principal: mail-connector` on every request (Phase 38 Session 4), just never had a server-side check to satisfy before this session.
- **No rate limiting specific to share link tokens** (4.2a, since P14-S10) beyond the gateway-wide generic IP rate limiting — with ~256 bits of entropy per token, deemed sufficient for a reference implementation, see ADR 0047. `max_validity_days` changes also only affect newly created links, not retroactively already-issued ones (unlike full deactivation).
- ~~**Attribute pseudonymization (5.2, Post-Roadmap Phase 41 Session 2, [ADR 0156](../adr/0156-attribute-pseudonymization-reversible-vault.md)) has no vault-entry expiry/purge** — the encrypted original persists in `pseudonymized_attribute` indefinitely, still regulated personal data under GDPR for as long as it exists; a future session would need a genuine retention policy for vault entries themselves before the concept's own "deletion obligation" framing is fully discharged.~~ — **resolved in Phase 52 Session 3** ([ADR 0169](../adr/0169-pseudonymization-vault-retention-tied-to-document-lifecycle.md)): tied to the document's own hard-delete, see "Attribute-Level Pseudonymization" above. ~~**No automatic trigger on pseudonymization ITSELF on retention expiry** — a different, still-open question, this session is manual/admin-invoked only, and **`folder-service`/`case-service` have no equivalent mechanism** — both explicitly deferred, see ADR 0156 "Consequences".~~ — **closed in Phase 58 Session 1** ([ADR 0177](../adr/0177-pseudonymization-retention-trigger-and-folder-case-mirroring.md)): the new `retention_pseudonymize` auto-trigger, see "Attribute-Level Pseudonymization" above; `folder-service` got the full mirror including its own auto-trigger, `case-service` got a manual-only mirror (no retention concept to hook an auto-trigger into) — see `docs/services/folder-service.md`/`docs/services/case-service.md`. ~~No "restore in place" endpoint either — `reveal` is transient by design; restoring the decrypted value into `Document.attributes` would be a small, mechanically obvious follow-up via the existing `PATCH /documents/{id}` path, not built here.~~ — **closed in P62-S2**: new `POST /documents/{id}/attributes/{name}/restore`, see "Attribute-Level Pseudonymization" above.

## Trusted service reads (P94-S3, user decision 2026-11-24)

A service principal (`dms_common.SERVICE_PRINCIPALS`) reading **as itself** - no `X-DMS-On-Behalf-Of`
header - passes every `document.read` check: `_require_document_permission` with `access_type="read"` and
the batch filters of the folder listing, the Kennzeichen lookup and `POST /documents/versions/current/batch`
(`_readable_documents`). Reason: an indexer or event handler must not be lockable out by a narrowed
resource - a teamspace folder doesn't inherit "everyone", and search-service had looped forever on `403`s
(ADR 0251). Not covered: writes (always checked), and a service acting for a user (checked as before; the
`X-DMS-On-Behalf-Of` header is captured per request by `_OnBehalfOfMiddleware`). A user can't claim a
service name: the gateway strips client `X-DMS-*` headers and sets the principal from the token, and the
connectors pass the user's own principal. A service listing as itself now gets `X-DMS-Hidden-Count: 0`.
Tests: `test_per_document_rbac.py` (`test_a_service_reading_as_itself_is_trusted_but_not_for_writes_or_on_behalf`,
the listing test updated).

## Aussonderung hooks (P105-S14, [ADR 0285](../adr/0285-xdomea-completion-aussonderung-abgabe-conformity-scoping.md))

archival-service offers documents past their retention to the competent archive (`aussonderung.py`,
router `/aussonderung`, capability `document.disposal_callback`, i.e. archival-service only).

- **`PUT /aussonderung/mode`** (`GET` ungated): the hand-over switch, stored as
  `retention_config.aussonderung_active`.
  - **While on:** the retention loop skips an offerable due object instead of trashing or force-deleting it.
  - **Offerable means** not pseudonymised at expiry and the object type not `aussonderung_exempt`; for
    folders also not a teamspace root.
- **`GET /aussonderung/due`**, plus the due documents and `GET /aussonderung/documents?folder_id=&document_id=` with versions; deletion through `retention_actions.execute_forced_deletion` (new `trigger` parameter), publishing `document.force_deleted` (with `trigger`) and `document.resource.deleted` as a forced deletion does.
- **`POST /aussonderung/hold` / `release`** (`{ids, run_id}`): legal-hold rows `set_by="archival-service"`,
  reason „Aussonderung <run>"; idempotent. Every deletion path already refuses an object under an active
  hold.
- **`POST /aussonderung/delete`** (`{ids, trigger, reason}`, trigger `aussonderung_archived` |
  `aussonderung_destroyed`): final deletion with a deletion-register entry per object carrying the
  archive's decision as the reason. An object already gone counts as deleted.


## OData scan (P105-S34, [ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md))

`POST /odata/scan`, services only (`SERVICE_PRINCIPALS`, `403` otherwise): integration-service's read of
documents for its OData endpoint. Body `{filter, orderby, object_type_id, offset, limit}` — `filter`/`orderby`
are a resolved `libs/dms-odata` tree, never SQL; it is compiled over a whitelist of this service's
columns plus `attr:<name>` for the attribute JSON (cast only where the stored text fits the type). Sorted
with the id last, `limit` ≤ 2,000; answers `{rows, more}`, `422` for keys outside the whitelist. No
permission check here: integration-service checks each row for its caller. Shown only: not trashed, no active records quarantine (as a folder listing).

## Paper items (P108-S6, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md) Decision 3)

- **Model:** a document with `medium = "paper"` and no version (`current_version_number = 0`).
  Title, object type, attributes, retention, rights and its place in a file work as for any document.
  - New columns (migration `document-0002`): `medium` (`electronic` default, `paper`, `hybrid`),
    `location_key`, `lent_to`, `lent_by`, `lent_at`, `lent_due`, `lending_reminded_at`.
  - A scan checked in as the first version (`POST /documents/{id}/versions` with
    `expected_base_version_number=0`) turns `paper` into `hybrid`; the paper keeps its location and lending.
- **API** (beta, `document.write` on the item):
  - `POST /documents/paper` (JSON: title, folder, type, attributes, `location_key`, `draft`; provenance for
    import-service only). Same checks as an upload, without virus scan, storage and quota;
  - `PUT /documents/{id}/location {location_key}` → `document.paper.moved` (`from`, `to`);
  - `POST /documents/{id}/lend {lent_to, due}` → `document.paper.lent`; `409` when already lent or due
    in the past;
  - `POST /documents/{id}/return` → `document.paper.returned` (with the lending that ended);
  - all three `409` for an electronic document.
- **Location:** a key of the **active** entries of the value list `paper_location_value_list` (default
  „Standorte", read from object-type-service); `422` otherwise, also when the list doesn't exist.
- **No content:** every path that reads the current or a named version answers `409 {"detail":
  "Papierstück ohne elektronischen Inhalt", "error": "no_content"}` (`repository.NoContentError`, raised
  by `get_version`/`get_current_version`, one exception handler) - content, version content, pages,
  redaction preview, export and the rest. Tested: content, version content, redaction preview. The
  current-version batch leaves paper items out; a folder export skips them.
- **Events:** `document.created` of a paper item carries `medium: "paper"` and no `version_number`,
  `content_type` or `filename`, so content consumers skip it.
- **Overdue reminder:** `_paper_overdue_poll_loop` (every `paper_overdue_poll_interval_seconds`, default
  1 h). For each lent item past `lent_due` and not reminded within `paper_overdue_repeat_days` (7) it
  publishes `document.paper.overdue` with the borrower and the members of `paper_overdue_role` (default
  `paper-registry`, resolved via permission-service `/lane-members`). notification-service tells them.
- **For folder-service:** `POST /documents/media-by-folders {folder_ids}` (services only) → counts per
  medium and the file's medium (`paper` only paper items; `electronic` none with paper; else `hybrid`).
- **Tests:** `test_paper_items.py` (6).

## Aussonderung hook: medium and location (P108-S6b)

`GET /aussonderung/documents` also returns `medium` and `location_key`, for xdomea `Medium` and
`Standort` (archival-service).

## Office properties DMS → file (P108-S7, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md) Decision 4)

- **Where:** `GET /documents/{id}/content` and `…/versions/{n}/content` - the download in user-ui and
  the checkout of the Office and LibreOffice add-ins. The type's `office_properties` (object-type-service)
  are written into a **copy**; the stored version, its checksum, signatures and archive copies stay as
  they are. The header `X-DMS-Office-Properties` says `written` or `unchanged: <reason>`.
- **Formats (`office_properties.py`):** docx/xlsx/pptx as `docProps/custom.xml` (content type and package
  relationship added when missing, properties the user set kept); odt/ods/odp as `meta:user-defined` in
  `meta.xml` (created and named in the manifest when missing; `mimetype` stays first and stored). A
  generic zip type is recognised by the package layout. Values are cleaned of control characters and cut
  at 255 characters.
- **Unchanged:**
  - for services (`SERVICE_PRINCIPALS`), which archive, render, sign or compare checksums;
  - with `?office_properties=false` - the connector SDK (WebDAV, CMIS, migration) asks so, since their
    sizes and ETags come from the version;
  - for a signed package (`_xmlsignatures/`, `META-INF/documentsignatures.xml`), an archived document,
    one in a records quarantine, no type or no configured property, or a package it can't read safely
    (defusedxml, member and package size limits).
- **Values:**
  - `title`; `kennzeichen`;
  - `aktenzeichen` - the Kennzeichen of the document's folder, else of the nearest one above;
  - `vorgangsnummer` - of the originating case;
  - `version` - the delivered version's number;
  - `author` - who created the document;
  - `status` - Entwurf/Registriert;
  - `attr:<name>`: a choice by its label, a contact by its name (contact-service `/internal/contacts/lookup`,
    setting `contact_service_base_url`), a list joined with „; ", a boolean as Ja/Nein.
  - A value that can't be read (a service unreachable) stays empty; the download never fails for it.
- `read()` returns a file's custom properties (for P108-S7b).
- **Tests:** `test_office_properties.py` (8): both formats incl. the real python-docx/python-pptx
  templates, signed/broken/foreign files, names and cleaning, the download with a typed docx, services.

## Office properties file → DMS (P108-S7b, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md) Decision 4)

- **On check-in** (`POST /documents/{id}/versions`, a person's, not a conflict copy): the type's `attr:`
  properties are read from the new version. Those that say something else than the metadata become an
  **open proposal** (table `office_property_proposal`, `changes` = `{attribute, current, proposed,
  current_text, proposed_text}`); an older open one is superseded. The check-in answer carries it as
  `office_proposal`. Never applied here, and never a reason for the check-in to fail.
- **What is taken:**
  - only attributes - system fields (title, Kennzeichen, …) never, nor computed or contact
    attributes;
  - a choice by key or label, Ja/Nein for a boolean, a German or ISO date, a number with comma or
    point;
  - a value that doesn't fit is left out.
- **API** (beta):
  - `GET /documents/{id}/office-proposal` (`document.read`) - the open proposal of the current version, or
    `null`;
  - `POST …/office-proposal/{proposal_id}/apply {attributes?}` (`document.write`) - the chosen changes
    through the same path as `PATCH` (object-type validation, computed attributes, references), audited as
    `document.metadata.updated` with `source: office_properties`, `proposal_id` and the attributes;
  - `POST …/reject` - not shown again for that version.
- **Events:** `document.office_proposal.created`, `document.office_proposal.rejected`.
- **Tests:** `test_office_properties.py` (+3).

## Lent paper items (P108-S8, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

`GET /paper/lent [?overdue_only=true&limit=]` (beta): the lent paper items the caller may read, the
longest overdue first - the registry's overview (`dms paper lent`). `test_paper_items.py` (+1).

## Zeichnungsleiste on the Export Sheet (P109-S4b, [ADR 0293](../adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md) Decision 3)

The single and the folder export ask workflow-service (`GET /route-signatures`, as `document-service`)
for the circulation steps that saw the document and hand them to rendering-service, which adds the
Zeichnungsleiste to the export sheet. Best effort: without workflow-service the export works as before,
without that section. New setting `workflow_service_base_url` (Compose
`DMS_WORKFLOW_SERVICE_BASE_URL`, Helm `dependsOnServices`). Test:
`test_export_sheet_carries_the_signing_strip`.
