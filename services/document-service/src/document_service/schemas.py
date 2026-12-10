from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class DocumentUpdate(BaseModel):
    title: str | None = None
    attributes: dict | None = None
    # Moving to a different folder (P12-S1, user request for the
    # WebDAV connector: WebDAV MOVE is a mandatory method - without this
    # field there was no server-side counterpart for documents, even though
    # folder-service has already supported the same thing for folders since
    # P3-S3 via `parent_id`).
    folder_id: str | None = None


class DocumentOut(BaseModel):
    id: str
    title: str
    folder_id: str | None
    object_type_id: int | None
    attributes: dict
    current_version_number: int
    deleted_at: datetime | None
    deleted_by: str | None
    created_by: str
    created_at: datetime
    updated_at: datetime
    derived_from_document_id: str | None
    derived_from_version_number: int | None
    originating_case_id: str | None
    retention_until: datetime | None
    full_deletion: bool
    retention_pseudonymize: bool
    pending_deletion_reason: str | None
    reminder_notify_email: str | None
    archive_after: datetime | None
    archived_at: datetime | None
    archive_format: str | None
    dehydrated_at: datetime | None
    registered_at: datetime | None
    classification_level: str | None
    derivation_type: str | None
    # Provenance of an imported record (P105-S2, ADR 0283).
    provenance: dict | None = None
    # Paper items (P108-S6, ADR 0292 Decision 3).
    medium: str = "electronic"
    location_key: str | None = None
    lent_to: str | None = None
    lent_at: datetime | None = None
    lent_due: date | None = None

    model_config = {"from_attributes": True}


class PaperDocumentIn(BaseModel):
    """A paper item (P108-S6): like an upload's form fields, without a file."""

    title: str = Field(min_length=1, max_length=512)
    folder_id: str | None = None
    object_type_id: int | None = None
    attributes: dict = Field(default_factory=dict)
    location_key: str | None = Field(default=None, max_length=128)
    draft: bool = False
    # Provenance of an imported record (import-service only, P105-S2).
    provenance: dict | None = None


class PaperLocationIn(BaseModel):
    location_key: str | None = Field(default=None, max_length=128)


class PaperLendIn(BaseModel):
    lent_to: str = Field(min_length=1, max_length=255)
    due: date


class MediaByFoldersIn(BaseModel):
    folder_ids: list[str] = Field(max_length=10000)


class MediaByFoldersOut(BaseModel):
    """Live documents per medium in the given folders, and the medium a file
    holding them has: `paper` when it holds only paper items, `electronic`
    when it holds none with paper (an empty file too), otherwise `hybrid` -
    a hybrid item carries both, so a file of hybrid items is hybrid."""

    counts: dict[str, int]
    medium: str


class VersionListingOut(BaseModel):
    """One row of `GET /document-versions` (P92-S2, service batch jobs)."""

    id: int
    document_id: str
    version_number: int
    content_type: str | None
    filename: str
    size_bytes: int
    created_at: datetime


class EinvoiceOut(BaseModel):
    """A recognized e-invoice of one version (P103-S2, ADR 0280): its format
    and kind in words, and the invoice as read (`dms_einvoice.summary`)."""

    document_id: str
    version_number: int
    format_name: str
    kind: str
    number: str | None
    invoice: dict


class DocumentVersionOut(BaseModel):
    version_number: int
    filename: str
    content_type: str | None
    size_bytes: int
    checksum_sha256: str
    is_conflict: bool
    based_on_version_number: int | None
    comment: str | None
    created_by: str
    created_at: datetime
    # Internal storage key (5.6, since P7-S3) - `archival-service`
    # needs it to address exactly the same live object identity when
    # dehydrating/retrieving as the regular upload/download path.
    storage_object_key: str
    # Snapshot at check-in time (post-roadmap phase 31 session 3, ADR 0114).
    classification_level: str | None
    # Original date/author/comment of an imported version (P105-S2, ADR 0283).
    provenance: dict | None = None

    model_config = {"from_attributes": True}


class DocumentVersionsBatchRequest(BaseModel):
    """Phase 50 Session 4: `document_ids` to fetch the CURRENT version of
    each for - the batch counterpart to `GET /documents/{id}/versions/
    {version_number}`, always the current one (the only thing a directory
    listing needs, see `DmsTreeClient.list_children`)."""

    document_ids: list[str]


class DocumentVersionsBatchResult(BaseModel):
    """Keyed by `document_id`; an id that doesn't exist, has no current
    version, or the caller can't read is simply OMITTED, not an error -
    same "return what you can" resilience already established by
    `permission-service`'s `POST /check/batch` (a single bad id in a large
    folder listing shouldn't fail the whole batch)."""

    versions: dict[str, DocumentVersionOut]


class OfficeProposalOut(BaseModel):
    """Office properties file → DMS (P108-S7b): what a checked-in file says
    differently, per attribute; applied only when a person confirms it."""

    id: str
    document_id: str
    version_number: int
    state: str
    changes: list[dict]
    created_by: str
    created_at: datetime

    model_config = {"from_attributes": True}


class OfficeProposalApplyIn(BaseModel):
    # The attributes to take; `None` takes every change of the proposal.
    attributes: list[str] | None = None


class CheckinResult(BaseModel):
    version: DocumentVersionOut
    is_conflict: bool
    # P108-S7b: the file's Office properties that differ from the metadata.
    office_proposal: OfficeProposalOut | None = None


class LockOut(BaseModel):
    document_id: str
    locked_by: str
    session_id: str
    based_on_version_number: int
    locked_at: datetime
    expires_at: datetime

    model_config = {"from_attributes": True}


class LockAcquireRequest(BaseModel):
    session_id: str
    timeout_seconds: float | None = None


class LockReleaseRequest(BaseModel):
    """Empty since P85-S5 (ADR 0240): the actor is the request principal;
    the body is kept so existing clients that still send one keep working."""


class LockForceReleaseRequest(BaseModel):
    reason: str | None = None


class ForceReleaseResult(BaseModel):
    """Two possible outcomes (4.3, P6-S4): executed immediately, or
    deferred under the four-eyes principle (see `approval_client.py`) - same
    wrapper pattern as `CheckinResult`."""

    status: Literal["released", "pending_approval"]
    lock: LockOut | None = None
    approval_request_id: str | None = None


class TrashRequest(BaseModel):
    """Empty since P85-S5 (ADR 0240): the actor is the request principal;
    the body is kept so existing clients that still send one keep working."""


class TrashResult(BaseModel):
    """Deletion request workflow for regular users (5.2, since
    P7-S1c) - same two-outcome wrapper pattern as `ForceReleaseResult`:
    executed immediately, or deferred under the four-eyes principle (action
    type `document.delete`, independent of the already existing
    retention-triggered `document.force_delete`)."""

    status: Literal["trashed", "pending_approval"]
    document: DocumentOut | None = None
    approval_request_id: str | None = None


class UploadConfigIn(BaseModel):
    # Empty = no restriction (default, see models.UploadConfig).
    allowed_content_types: list[str] = Field(default_factory=list)


class UploadConfigOut(UploadConfigIn):
    model_config = {"from_attributes": True}

    updated_at: datetime


class AuditTraceConfigIn(BaseModel):
    log_viewed: bool = True
    log_downloaded: bool = True


class AuditTraceConfigOut(AuditTraceConfigIn):
    model_config = {"from_attributes": True}

    updated_at: datetime


class AuditTraceRoleOverrideIn(BaseModel):
    # None = base applies for this category, otherwise an explicit override.
    log_viewed: bool | None = None
    log_downloaded: bool | None = None


class AuditTraceRoleOverrideOut(AuditTraceRoleOverrideIn):
    model_config = {"from_attributes": True}

    role: str
    updated_at: datetime


class RetentionUpdate(BaseModel):
    """Set retention/forced deletion (5.2/5.2a, since P7-S1). `reason`
    is checked server-side against the `RetentionConfig`/`ObjectType`
    override (required/optional) - see main.py._resolve_deletion_reason_required."""

    retention_until: datetime | None = None
    full_deletion: bool = False
    # Automatic retention-expiry pseudonymization (5.2, Phase 58 Session 1) -
    # mutually exclusive with `full_deletion`, enforced in main.py.put_retention.
    retention_pseudonymize: bool = False
    reason: str | None = None
    notify_email: str | None = None


class LegalHoldCreate(BaseModel):
    document_id: str
    reason: str | None = None


class LegalHoldReleaseRequest(BaseModel):
    """Empty since P85-S5 (ADR 0240): the actor is the request principal;
    the body is kept so existing clients that still send one keep working."""


class LegalHoldOut(BaseModel):
    id: str
    document_id: str
    reason: str | None
    set_by: str
    set_at: datetime
    released_by: str | None
    released_at: datetime | None

    model_config = {"from_attributes": True}


class RecordsQuarantineCreate(BaseModel):
    document_id: str
    reason: str | None = None
    # `None` = purely a visibility restriction, no scheduled destruction
    # (post-roadmap phase 31 session 5, ADR 0116).
    auto_delete_at: datetime | None = None


class RecordsQuarantineReleaseRequest(BaseModel):
    """Empty since P85-S5 (ADR 0240): the actor is the request principal;
    the body is kept so existing clients that still send one keep working."""


class RecordsQuarantineOut(BaseModel):
    id: str
    document_id: str
    reason: str | None
    auto_delete_at: datetime | None
    set_by: str
    set_at: datetime
    released_by: str | None
    released_at: datetime | None

    model_config = {"from_attributes": True}


class ClassificationLevelUpdate(BaseModel):
    """Set/raise a document's classification level (post-roadmap phase 31
    session 3, ADR 0114) - `changed_by` mirrors `DocumentRegisterRequest.
    registered_by` below (opaque, attribution/audit only, independent of the
    `X-DMS-Principal`-based `admin.classification` permission check)."""

    classification_level: Literal["VS-NfD", "VS-VERTRAULICH", "GEHEIM", "STRENG GEHEIM"]


class DeclassifyRequest(BaseModel):
    """Lower a document's classification level by exactly one rank (14.2,
    P70-S2, ADR 0204) - no target level in the payload (unlike
    `ClassificationLevelUpdate`): single-step-only by design, so the target
    is always deterministic (current rank minus one) and computed
    server-side, not caller-specified. `reason` is mandatory (unlike e.g.
    `LockForceReleaseRequest.reason`) - a heavier, human-justified
    administrative action, not a routine one."""

    reason: str


class DeclassifyResult(BaseModel):
    """Always `"pending_approval"` - deliberately not a two-outcome wrapper
    like `TrashResult`/`ForceReleaseResult`: there is NO synchronous
    execution path for a declassification at all (ADR 0204, mirroring
    `auth.superuser.activate`'s shape, ADR 0023), so this literal only ever
    has the one value."""

    status: Literal["pending_approval"]
    approval_request_id: str


class PseudonymizeAttributeRequest(BaseModel):
    """Trigger pseudonymization of one personal-data attribute (5.2, Post-
    Roadmap Phase 41 Session 2, ADR 0156) - `pseudonymized_by` mirrors
    `ClassificationLevelUpdate.changed_by` (opaque, attribution/audit only,
    independent of the `X-DMS-Principal`-based `admin.attribute_
    pseudonymization` permission check)."""

    reason: str | None = None


class RevealAttributeRequest(BaseModel):
    """Empty since P85-S5 (ADR 0240): the actor is the request principal;
    the body is kept so existing clients that still send one keep working."""


class PseudonymizedAttributeOut(BaseModel):
    id: str
    document_id: str
    attribute_name: str
    reason: str | None
    pseudonymized_by: str
    pseudonymized_at: datetime
    last_revealed_by: str | None
    last_revealed_at: datetime | None

    model_config = {"from_attributes": True}


class RevealedAttributeOut(BaseModel):
    """The decrypted original value (5.2, Post-Roadmap Phase 41 Session 2)
    - returned transiently in this response only, never persisted in
    plaintext anywhere and never written back into `Document.attributes`.
    To permanently write it back in place, see `RestoreAttributeRequest`/
    `POST .../restore` instead (P62-S2)."""

    document_id: str
    attribute_name: str
    value: Any
    reason: str | None
    pseudonymized_by: str
    pseudonymized_at: datetime


class RestoreAttributeRequest(BaseModel):
    """Un-pseudonymize an attribute (P62-S2, ADR 0156's own named follow-up
    - "a small, mechanically obvious follow-up... not built here") -
    `restored_by` mirrors `RevealAttributeRequest.revealed_by`."""


class RestoredAttributeOut(BaseModel):
    """The decrypted original value, now permanently written back into
    `Document.attributes` in place (P62-S2) - unlike `RevealedAttributeOut`,
    this IS persisted; the vault entry is deleted afterward, the attribute
    is genuinely no longer pseudonymized."""

    document_id: str
    attribute_name: str
    value: Any
    restored_by: str
    restored_at: datetime


class RedactionRegion(BaseModel):
    """One rectangle to burn out (post-roadmap phase 31 session 4, ADR
    0115). `page_number` is 1-indexed, matching every other per-page API in
    this project (see `ocr_service.OcrResult.pages`). `x`/`y`/`width`/
    `height` are fractions (0..1) of that page's own dimensions -
    resolution-independent, same convention already used by the frontend's
    OCR-word-overlay positioning."""

    page_number: int = Field(ge=1)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)


class RedactionRequest(BaseModel):
    regions: list[RedactionRegion] = Field(min_length=1)


class DocumentRegisterRequest(BaseModel):
    """Draft -> registered transition (post-roadmap phase 31 session 2,
    ADR 0113): `registered_by` is opaque, same pattern as `deleted_by`/
    `released_by` elsewhere in this service - no `X-DMS-Principal`
    enforcement for this endpoint, consistent with `create_document`/
    `update_document`."""


class DocumentPromoteRequest(BaseModel):
    """Work tray promotion (14.2, post-roadmap phase 31 session 7, ADR
    0118): register + an optional move to a real destination folder, as one
    atomic action/event - see `promote_document` in main.py. `promoted_by`
    is opaque, same pattern as `registered_by` above."""

    target_folder_id: str | None = None


class DeletionRegisterEntryOut(BaseModel):
    id: str
    document_id: str
    trigger: Literal["forced_deletion", "trash_expiry", "manual_purge", "quarantine_expiry"]
    reason: str | None
    triggered_by: str | None
    occurred_at: datetime
    preservation_note: str | None = None

    model_config = {"from_attributes": True}


class PreservationNoteIn(BaseModel):
    """The middleware's answer to deleting the preserved copy (P104-S2)."""

    note: str = Field(min_length=1, max_length=1024)


class ReconcileRestoreDeletionRequest(BaseModel):
    """Deletion reconciliation after restore (10.4, P11-S4) -
    `original_entry_id` refers to the deletion register ledger entry (see
    audit-service) whose physical forced deletion was undone by a restore
    and is now being executed again."""

    original_entry_id: str
    reason: str | None = None


class RetentionConfigIn(BaseModel):
    deletion_reason_required: bool = False
    reminder_lead_days: int | None = None
    deletion_reason_catalog: list[str] = []


class RetentionConfigOut(RetentionConfigIn):
    model_config = {"from_attributes": True}

    updated_at: datetime


class TrashConfigIn(BaseModel):
    restore_period_days: int = 30


class TrashConfigOut(TrashConfigIn):
    model_config = {"from_attributes": True}

    updated_at: datetime


class CascadeTrashRequest(BaseModel):
    """Internal service-to-service call from `folder-service` (5.2,
    since P7-S1b) - see main.py `POST /documents/cascade-trash`."""

    folder_ids: list[str]
    via_folder_id: str


class CascadeRestoreRequest(BaseModel):
    via_folder_id: str


class CascadeResult(BaseModel):
    document_ids: list[str]


class CountActiveRequest(BaseModel):
    folder_ids: list[str]


class CountActiveResult(BaseModel):
    count: int


class ImportDiscardRequest(BaseModel):
    """Discarding an import test run's records (P105-S3, ADR 0283):
    each document id with the number of versions the run loaded, and the
    run's folders (a document in one of them that the run didn't create
    blocks the discard). `dry_run` only checks."""

    run_id: str = Field(min_length=1, max_length=64)
    documents: dict[str, int] = Field(default_factory=dict, max_length=200_000)
    folder_ids: list[str] = Field(default_factory=list, max_length=200_000)
    dry_run: bool = True


class ImportDiscardResult(BaseModel):
    blockers: list[dict]
    discarded: list[str]
    missing: list[str]


class MarkArchivedRequest(BaseModel):
    """Callback from `archival-service` once the archive copy has
    been verified (5.6, since P7-S3) - `archive_format` is `"pdf_a"`
    (LibreOffice PDF/A export filter or existing `pypdf` tagging logic)."""

    archive_format: str


class ArchiveStatusOut(BaseModel):
    document_id: str
    archive_after: datetime | None
    archived_at: datetime | None
    archive_format: str | None
    dehydrated_at: datetime | None


class HasActiveHoldOut(BaseModel):
    has_active_hold: bool


class HasActiveQuarantineOut(BaseModel):
    has_active_quarantine: bool


# --- Public share link (4.2a, P14-S10) ------------------------------


class ShareLinkConfigIn(BaseModel):
    enabled: bool = True
    max_validity_days: int = 30


class ShareLinkConfigOut(ShareLinkConfigIn):
    model_config = {"from_attributes": True}

    updated_at: datetime


class ShareLinkCreate(BaseModel):
    expires_at: datetime


class ShareLinkOut(BaseModel):
    model_config = {"from_attributes": True}

    token: str
    document_id: str
    created_by: str
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    revoked_by: str | None


class PublicShareLinkOut(BaseModel):
    """Deliberately ONLY the minimum needed for display (concept's
    literal wording) - no `attributes`/`folder_id`/`created_by` or similar,
    which would reveal something about the document or its context beyond a
    plain preview/download."""

    title: str
    content_type: str | None
    size_bytes: int
    expires_at: datetime


class WebdavEditTokenOut(BaseModel):
    """Direct Office editing (post-roadmap feature) - deliberately
    does NOT return `principal_id` to the client (the client already knows
    its own identity via `X-DMS-Principal`, the token itself is the only
    information `webdav-connector` needs later)."""

    token: str
    expires_at: datetime


class WebdavEditTokenSummary(BaseModel):
    """For the list of active/past tokens (`GET
    .../webdav-edit-tokens`) - unlike `WebdavEditTokenOut`, this includes
    the full picture including `principal_id`, since this endpoint already
    requires an existing write permission (no public/token-based access
    like with share links)."""

    model_config = {"from_attributes": True}

    token: str
    document_id: str
    principal_id: str
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    revoked_by: str | None


class WebdavEditTokenResolveOut(BaseModel):
    """Intended only for the internal (east-west, no gateway) call
    from `webdav-connector` - see `GET /internal/webdav-edit-tokens/
    {token}`."""

    document_id: str
    principal_id: str


# --- PDF export with export history & combined folder export
# (post-roadmap phase 28, ADR 0107) ----------------------------------


# Output stamping (post-roadmap phase 31 session 6, ADR 0117): shared
# between the config schema below and `FolderExportJobOut` - same three
# stamp types/five positions rendering-service's `/render/watermark`
# accepts (validated there too; duplicated here at the config-write
# boundary for immediate 422 feedback instead of a deferred failure at
# export time).
StampType = Literal["text", "qr", "barcode"]
StampPosition = Literal["diagonal-center", "top-left", "top-right", "bottom-left", "bottom-right"]


class ExportConfigIn(BaseModel):
    history_position: Literal["before", "after"] = "after"
    stamp_enabled: bool = False
    stamp_type: StampType = "qr"
    stamp_value_template: str = "{kennzeichen}"
    stamp_position: StampPosition = "bottom-right"


class ExportConfigOut(ExportConfigIn):
    model_config = {"from_attributes": True}

    updated_at: datetime


class AccessibilityCheckOut(BaseModel):
    """Accessibility pass (14.2, post-roadmap phase 31 session 8) -
    "explicit warning in the Phase 28 export flow when the source document
    isn't tagged/accessible-PDF". `is_pdf=False` implies `is_tagged=False`
    (an Office document/image is never tagged after the export pipeline's
    LibreOffice/Pillow conversion, regardless of source) - both fields
    returned separately so the frontend can phrase the warning precisely
    ("not a PDF at all" vs. "a PDF without a structure tree")."""

    is_pdf: bool
    is_tagged: bool
    # P89-S3 (ADR 0236 item 1): PDF/UA rules a tagged PDF still breaks -
    # "not_marked", "no_lang", "figure_without_alt". Empty when untagged
    # (nothing to judge) or when the three checks pass; an approximation,
    # not conformance.
    issues: list[str] = []


class FolderExportJobOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    folder_id: str
    history_position: str
    stamp_enabled: bool
    stamp_type: str
    stamp_value_template: str
    stamp_position: str
    annotations: str = "none"
    status: Literal["pending", "processing", "completed", "failed_permanent"]
    error_message: str | None
    attempts: int
    next_retry_at: datetime | None
    created_by: str
    created_at: datetime
    updated_at: datetime


class DocumentRetypeRequest(BaseModel):
    """Bulk retype (P91-S2b, ADR 0255): `object_type_id=None` removes the type."""

    document_ids: list[str]
    object_type_id: int | None


class DocumentRetypeFailure(BaseModel):
    id: str
    errors: list[str]


class DocumentRetypeResult(BaseModel):
    updated: list[str]
    failed: list[DocumentRetypeFailure]


# --- Annotations (P102-S2, ADR 0275) -------------------------------------------------


class AnnotationRect(BaseModel):
    x: float
    y: float
    w: float
    h: float


class AnnotationCreate(BaseModel):
    version_number: int | None = None  # default: the current version
    page: int = Field(ge=1)
    kind: Literal["highlight", "area", "note"]
    rects: list[AnnotationRect] = Field(default_factory=list)
    quote: str | None = Field(default=None, max_length=2000)
    body: str = ""
    color: str | None = None
    visibility: Literal["private", "group", "all"] = "private"
    group_id: str | None = None


class AnnotationReplyCreate(BaseModel):
    body: str = Field(min_length=1)


class AnnotationUpdate(BaseModel):
    """Only the author. Fields left out stay as they are."""

    body: str | None = None
    color: str | None = None
    rects: list[AnnotationRect] | None = None
    # A highlight placed again on other words takes their text (P102-S3).
    quote: str | None = Field(default=None, max_length=2000)
    visibility: Literal["private", "group", "all"] | None = None
    group_id: str | None = None


class AnnotationTakeOver(BaseModel):
    version_number: int | None = None  # default: the current version


class AnnotationOut(BaseModel):
    id: str
    document_id: str
    version_number: int
    page: int | None
    kind: str
    rects: list[dict]
    quote: str | None
    body: str
    color: str | None
    visibility: str
    group_id: str | None
    author: str
    author_name: str | None = None
    parent_id: str | None
    copied_from_id: str | None
    anchor_status: str | None
    resolved_at: datetime | None
    resolved_by: str | None
    created_at: datetime
    updated_at: datetime
    # What the caller may do - so the UI doesn't repeat the rules.
    can_edit: bool = False
    can_delete: bool = False
    can_reply: bool = False
    replies: list["AnnotationOut"] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class AnnotationListOut(BaseModel):
    items: list[AnnotationOut]
    # Annotatable at all: the caller's right to share (`document.annotate`).
    can_share: bool
    # Version -> the version whose pages it shows (P102-S3): an OCR text-layer
    # version has the same pages as the one it was made from, so their
    # annotations share a page view.
    page_groups: dict[int, int] = Field(default_factory=dict)


# --- Form letters (P102-S5, ADR 0277) --------------------------------------------------

FormLetterScope = Literal["case", "folder", "document"]


class FormLetterTemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    description: str = Field(default="", max_length=2000)
    template_document_id: str
    scopes: list[FormLetterScope] = Field(min_length=1)
    title_pattern: str = Field(default="", max_length=512)
    output_default: Literal["pdf", "docx"] = "pdf"
    result_object_type_id: int | None = None
    active: bool = True


class FormLetterTemplateOut(FormLetterTemplateIn):
    id: str
    template_title: str | None = None
    created_by: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class FormLetterCandidateOut(BaseModel):
    """A DOCX/ODT document that can be registered as a template (P102-S6)."""

    id: str
    title: str
    filename: str
    folder_id: str | None
    folder_name: str | None = None


class FormLetterFieldsOut(BaseModel):
    fields: list[str]
    error: str | None = None


class FormLetterContext(BaseModel):
    kind: FormLetterScope
    id: str


class FormLetterSource(BaseModel):
    """`single`: one letter. A series: `folder` (one per document or
    subfolder of `folder_id`, default the context folder), `csv` (one per row
    of `csv`), `contacts` (one per contact of `teamspace_id`)."""

    kind: Literal["single", "folder", "csv", "contacts"] = "single"
    folder_id: str | None = None
    items: Literal["documents", "folders"] = "documents"
    csv: str | None = None
    teamspace_id: str | None = None


class FormLetterRequest(BaseModel):
    template_id: str
    context: FormLetterContext
    source: FormLetterSource = Field(default_factory=FormLetterSource)
    target_folder_id: str | None = None
    output: Literal["pdf", "docx"] | None = None


class FormLetterPreviewRequest(FormLetterRequest):
    # Which letter of a series to show (0 = the first).
    index: int = Field(default=0, ge=0)
    # P102-S6: a page of the letter as PNG instead of the PDF - an embedded
    # PDF doesn't show in every browser (many mobile ones).
    page: int | None = Field(default=None, ge=1)


class FormLetterJobOut(BaseModel):
    id: str
    template_id: str
    template_document_id: str
    template_version: int
    context_kind: str
    context_id: str
    source: str
    target_folder_id: str | None
    output: str
    status: str
    total: int
    done: int
    document_ids: list[str]
    errors: list[dict]
    created_by: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# --- Storage quotas (P102-S7, ADR 0278) ------------------------------------------------


class StorageQuotaIn(BaseModel):
    limit_bytes: int = Field(gt=0)
    warn_percent: int = Field(default=80, ge=50, le=99)


class FolderMoveQuotaIn(BaseModel):
    """A folder subtree changing filing area (P107-S2, ADR 0291): checked
    before folder-service moves it, counted (`apply`) after."""

    folder_ids: list[str] = Field(max_length=100_000)
    source_area_id: str | None = None
    target_area_id: str | None = None
    actor: str = ""
    apply: bool = False


class FolderMoveQuotaOut(BaseModel):
    moved_bytes: int


class StorageQuotaOut(BaseModel):
    folder_id: str
    label: str
    limit_bytes: int
    warn_percent: int
    used_bytes: int
    percent: float
    # 0 fine, 1 warning threshold reached, 2 full.
    level: int
    computed_at: datetime | None
    updated_at: datetime


class StorageAreaOut(BaseModel):
    folder_id: str
    name: str
    quota: StorageQuotaOut | None = None


# --- Reorganisation (P105-S61, ADR 0289 Decision 7): services only -----------------------


class ReorgDocumentsByFoldersRequest(BaseModel):
    folder_ids: list[str] = Field(default_factory=list, max_length=10_000)
    attribute: str = Field(min_length=1, max_length=256)


class ReorgDocumentEntry(BaseModel):
    id: str
    folder_id: str | None
    object_type_id: int | None
    value: Any = None
    kennzeichen: str | None = None


class ReorgDocumentsByFoldersResult(BaseModel):
    documents: list[ReorgDocumentEntry]


class ReorgDocumentReassignRequest(BaseModel):
    attribute: str = Field(min_length=1, max_length=256)
    value: str
    renumber_on_conflict: bool = True
    run_id: str = Field(min_length=1, max_length=64)


class ReorgDocumentReassignResult(BaseModel):
    id: str
    changed: bool
    old_value: Any = None
    new_value: Any = None
    kennzeichen_before: str | None = None
    kennzeichen_after: str | None = None
    renumbered: bool
    skipped: str | None = None
    # Why a conflicting Kennzeichen stayed: "no_generator" (the type has no
    # format) or "missing_attribute" (the format needs a value that's empty).
    renumber_skipped: str | None = None
