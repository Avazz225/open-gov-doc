import uuid
from datetime import date, datetime

from dms_db_base import make_declarative_base
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("document")


class Document(Base):
    """Core entity (2.1). ``folder_id`` is an opaque reference to the
    Folder Service (P3-S3), ``object_type_id`` references the Object-Type
    Service (2.2) - both without FK enforcement across service boundaries,
    but actively checked against the respective service API since P3-S3
    (see main.py: existence of the folder, constraint validation of the
    attributes)."""

    __tablename__ = "document"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    title: Mapped[str] = mapped_column(String(512))
    folder_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    object_type_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Custom attributes according to the object-type schema (2.2) -
    # only set/validated at creation time, no update endpoint yet for later
    # changes.
    attributes: Mapped[dict] = mapped_column(JSON, default=dict)
    # Points to the current main version (not the most recently
    # created row - conflict copies do not advance this pointer, see
    # repository.checkin_version).
    current_version_number: Mapped[int] = mapped_column(Integer, default=0)
    # Process-specific working copy (2.3, P6-S3, e.g. a redaction
    # for file inspection): such a copy is a completely normal, independent
    # document with its own versioning/auditing, it only additionally
    # carries these three opaque provenance fields - no FK across service
    # boundaries, `derived_from_document_id` refers to `Document.id` within
    # the same schema and is therefore modeled as a genuine FK.
    derived_from_document_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("document.document.id"), nullable=True
    )
    derived_from_version_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    originating_case_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Typed cross-reference (14.2, post-roadmap phase 31 session 4, ADR
    # 0115): the P6-S3 fields above were "opaque" by design - no discriminator
    # for WHY a document was derived. This session's redaction workflow is
    # the first real consumer of `derived_from_document_id`/
    # `derived_from_version_number` (previously write-only, never read back
    # anywhere), and needs to distinguish "this copy is a redaction" from any
    # other future derivation reason (e.g. office-addin's unrelated template
    # flow, which sets the same two opaque fields for a completely different
    # purpose and does NOT set this one). `None` = no specific derivation
    # type recorded (covers every document created before this session, and
    # office-addin's template copies).
    derivation_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Who set the deletion marker (2.5, P15-S1) - prerequisite for
    # the personal trash ("only the items I marked myself"). Until now
    # `deleted_by` was accepted in several places, but never actually
    # persisted (a genuine gap found during P15-S1).
    deleted_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Cascade provenance (5.2, since P7-S1b): set when this document
    # was deleted not individually, but because its parent folder was moved
    # to the trash (`POST /documents/cascade-trash`) - when restoring the
    # folder, `POST /documents/cascade-restore` only restores documents
    # cascaded this way, not an independently, individually deleted document
    # in the same folder.
    deleted_via_folder_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Retention/forced deletion (5.2/5.2a, since P7-S1): a shared
    # field pair for both concept sections - once `retention_until` is
    # reached, `full_deletion=False` triggers the existing soft delete
    # (`deleted_at` above), `full_deletion=True` instead triggers immediate
    # physical deletion (see `_retention_poll_loop` in main.py). Set
    # manually or copied once from `ObjectType.default_retention_days`.
    retention_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    full_deletion: Mapped[bool] = mapped_column(Boolean, default=False)
    # Automatic retention-expiry pseudonymization (5.2, Phase 58 Session 1,
    # ADR 0156's own named Open Point) - a third, mutually exclusive
    # alternative to `full_deletion` at `retention_until`: instead of
    # soft-deleting or physically deleting the whole document, every
    # attribute the object-type schema marks `personal_data: true` is
    # automatically pseudonymized (same vault mechanism as the manual
    # `POST .../pseudonymize` endpoint), and `retention_until`/this flag are
    # then cleared so the document is not repeatedly reprocessed.
    retention_pseudonymize: Mapped[bool] = mapped_column(Boolean, default=False)
    # Deletion reason (5.2a) - held on the document only during the
    # planning phase (necessary because execution happens days/weeks later).
    # On actual physical deletion, the reason migrates into
    # `DeletionRegisterEntry`/the audit event, the `Document` row itself is
    # completely removed in the process - so the reason only survives the
    # object there, never as a property of a still-existing object.
    pending_deletion_reason: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # Deletion reminder (5.2a, optional) - `deletion_reminder_sent_at`
    # prevents duplicate sending across successive poll runs.
    # `reminder_notify_email` is an opaque value supplied when scheduling -
    # same pattern as `escalation_email`/`notify_email` in workflow-service
    # (no role/account resolution).
    deletion_reminder_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reminder_notify_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Prevents the poll loop, when the four-eyes principle (4.3) is
    # enabled, from creating a new approval request on every run for the
    # same due forced deletion while approval is still pending.
    force_delete_approval_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Records disposal (5.6, since P7-S3): copied once from
    # `ObjectType.default_archive_after_days` (analogous to
    # `retention_until`), independent of the regular retention period -
    # according to the concept, records disposal is supplementary, not a
    # third branch of the same decision. `None` = no type default, only a
    # manual trigger (`POST .../archive-request`) is possible.
    # `archived_at`/`archive_format` are set by `archival-service` via
    # callback once the archive copy has been verified; `dehydrated_at` once
    # the live copy has been removed after the transition period - the
    # `Document` row itself remains in place (metadata remains findable, a
    # literal requirement of the concept).
    archive_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archive_format: Mapped[str | None] = mapped_column(String(16), nullable=True)
    dehydrated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Draft / pre-registration lifecycle (post-roadmap phase 31 session 2,
    # ADR 0113): `None` while a document is a draft - created with
    # `draft=True`, no `Kennzeichen` assigned yet, excluded from anything
    # that assumes a real reference number (mail-connector matching,
    # `list_documents_by_kennzeichen`, both naturally, since the attribute
    # key is simply absent). Set once, at creation time for a regular
    # (non-draft) document or via `POST .../register` for a former draft -
    # never reset afterwards (mirrors real-world reference-number issuance,
    # which is likewise never revoked once handed out).
    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Classification level (14.2, post-roadmap phase 31 session 3, ADR
    # 0114): previously only a fixed default on `ObjectType` (object-type-
    # service) - now a genuine per-document attribute of its own. `None` =
    # unclassified. One of `object_type_service.schemas.ClassificationLevel`
    # ("VS-NfD"/"VS-VERTRAULICH"/"GEHEIM"/"STRENG GEHEIM") when set. Seeded
    # once from the object type's own `classification_level` at creation
    # time (same copy-once-as-a-default pattern as `retention_until`/
    # `archive_after` above) - afterwards independently settable/raisable via
    # `PUT .../classification-level`, gated by the new `admin.classification`
    # capability (see main.py). Never automatically lowered; a downgrade is
    # deliberately not offered by that endpoint at all (see ADR 0114).
    classification_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Provenance of an imported record (P105-S2, ADR 0283): the legacy
    # system, its id, the original creation date and author. Beside
    # `created_at`/`created_by`, never over them - those stay the time and
    # actor of the import. Only import-service may set it.
    provenance: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Paper items (P108-S6, ADR 0292 Decision 3): `electronic` (the default),
    # `paper` (a document without a version - the item lies in a cabinet) or
    # `hybrid` (a paper item whose scan was added as its first version).
    medium: Mapped[str] = mapped_column(String(16), default="electronic")
    # Where the paper lies: a key of the value list named by
    # `paper_location_value_list` (rooms and shelves the registry maintains).
    location_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Lending of the paper: who has it, since when, until when; the
    # reminder is repeated every `paper_overdue_repeat_days` after the due
    # date until the item is returned.
    lent_to: Mapped[str | None] = mapped_column(String(255), nullable=True)
    lent_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lent_due: Mapped[date | None] = mapped_column(Date, nullable=True)
    lending_reminded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DocumentVersion(Base):
    """All versions remain permanently preserved (2.1a) - even
    conflict copies (``is_conflict=True``) are independent, forever
    retrievable rows, not transient intermediate states."""

    __tablename__ = "document_version"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("document.document.id"), index=True
    )
    version_number: Mapped[int] = mapped_column(Integer)
    storage_object_key: Mapped[str] = mapped_column(String(1024))
    filename: Mapped[str] = mapped_column(String(512))
    content_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    checksum_sha256: Mapped[str] = mapped_column(String(64))
    is_conflict: Mapped[bool] = mapped_column(Boolean, default=False)
    based_on_version_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    comment: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # Classification-level snapshot (post-roadmap phase 31 session 3, ADR
    # 0114): the owning `Document.classification_level` AT THE TIME this
    # version was checked in - deliberately never retroactively updated when
    # the document's current level is later raised, so a historical version
    # keeps showing the level it actually carried when it was created (same
    # rationale as the two-stage reference model's closure snapshot in
    # case-service: a later change to current state must not silently rewrite
    # already-recorded history).
    classification_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # The version's original date, author and comment in the legacy system
    # (P105-S2, ADR 0283), as on `Document.provenance`.
    provenance: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class UploadConfig(Base):
    """Admin-UI-editable format whitelist (3.1/3.6, P5d-S1) - same
    single-row pattern as `ocr_service.OcrConfig`/`storage_service.GuardConfig`:
    deliberately one fixed row `id=1` instead of genuine multi-row support
    (exactly one installation per deployment, 3a). Empty list (default) = no
    restriction - every content type detected via sniffing is accepted,
    identical to the behavior before P5d-S1."""

    __tablename__ = "upload_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    allowed_content_types: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DocumentLock(Base):
    """Editing lock (4.2), bound to user + session. Exactly one
    active lock per document - hence ``document_id`` as the primary key
    instead of a dedicated ID/history."""

    __tablename__ = "document_lock"

    document_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("document.document.id"), primary_key=True
    )
    locked_by: Mapped[str] = mapped_column(String(128))
    session_id: Mapped[str] = mapped_column(String(128))
    # Version on which editing is based - basis for optimistic
    # conflict detection at check-in (see repository.checkin_version).
    based_on_version_number: Mapped[int] = mapped_column(Integer)
    locked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Locked-document reminder (post-roadmap phase 30 session 4, ADR 0111) -
    # same "sent once per current deadline, reset on change" dedup idiom as
    # `Document.deletion_reminder_sent_at`: reset to `None` on every
    # `acquire_lock` call (fresh lock AND renewal by the same holder both
    # restart `locked_at`, so the reminder clock restarts with it).
    reminder_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class LegalHold(Base):
    """Legal hold (5.2, since P7-S1): locks a document independently
    of its regular retention period, until the hold is explicitly released
    - overrides both the regular soft delete and forced deletion in the
    poll loop (see main.py). Active = ``released_at IS NULL``. A dedicated
    row instead of a single field on ``Document``, since the history
    (who/when set/released) is itself audit-relevant - multiple past holds
    per document remain traceable this way."""

    __tablename__ = "legal_hold"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("document.document.id"), index=True
    )
    reason: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    set_by: Mapped[str] = mapped_column(String(128))
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    released_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RecordsQuarantine(Base):
    """Records quarantine (14.2, post-roadmap phase 31 session 5, ADR 0116)
    - an administered holding area with restricted visibility and a
    configurable auto-delete condition. Deliberately a separate mechanism
    from `LegalHold` above (which BLOCKS deletion indefinitely and does NOT
    hide the document from normal listings) and from `virus-scan-service`'s
    unrelated malware-isolation quarantine (ADR 0052, holds bytes that
    never became a document at all). While active (`released_at IS NULL`):
    the document is excluded from `list_documents_by_folder` (restricted
    visibility); if `auto_delete_at` is set and reached, the document is
    permanently deleted (see `retention_actions.execute_quarantine_auto_
    delete`) unless an active `LegalHold` on the same document blocks it -
    legal hold's "prevent deletion no matter what" purpose still applies on
    top of quarantine. Same row-not-field shape as `LegalHold` (audit
    history of who/when quarantined/released), and the two mechanisms are
    independent/composable - a document can be quarantined, legally held,
    and/or in the regular trash all at once, exactly like legal hold today
    already coexists with the regular trash."""

    __tablename__ = "records_quarantine"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("document.document.id"), index=True
    )
    reason: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # `None` = no scheduled auto-deletion, quarantine stays purely a
    # visibility restriction until manually released.
    auto_delete_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    set_by: Mapped[str] = mapped_column(String(128))
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    released_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PseudonymizedAttribute(Base):
    """Reversible attribute-level pseudonymization vault (5.2, Post-Roadmap
    Phase 41 Session 2, ADR 0156) - the concept's own solution to the GDPR
    retention-vs-deletion tension: pseudonymize individual personal-data
    attributes instead of hard-deleting an entire document that's still
    under a retention obligation. `repository.pseudonymize_attribute`
    overwrites the live `Document.attributes[attribute_name]` value with a
    fixed placeholder at pseudonymization time - the ORIGINAL value lives
    ONLY here, AES-256-GCM-encrypted (`crypto.py`, same algorithm as
    `archival_service.crypto`, ADR 0029 - deliberately duplicated rather
    than shared, the same precedent that module already established for
    itself vs. `workflow_service.federation_crypto`). One row per
    pseudonymized attribute; `last_revealed_by`/`last_revealed_at` track
    only the most recent reveal for at-a-glance visibility on this row -
    the full reveal history lives in the audit trail via
    `document.attribute.revealed` events, not here."""

    __tablename__ = "pseudonymized_attribute"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("document.document.id"), index=True
    )
    attribute_name: Mapped[str] = mapped_column(String(256))
    encrypted_value: Mapped[bytes] = mapped_column(LargeBinary)
    reason: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    pseudonymized_by: Mapped[str] = mapped_column(String(128))
    pseudonymized_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_revealed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_revealed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class DeletionRegisterEntry(Base):
    """Deletion register (5.2a, since P7-S1): one entry per physical
    deletion actually carried out - both the planned forced deletion
    (``trigger="forced_deletion"``) and the routine trash retention-period
    expiry cleanup (``trigger="trash_expiry"``) create a row here.
    Deliberately NO FK on ``Document.id`` - the deleted document no longer
    exists at this point, the register is the only remaining evidence (see
    concept: reconciliation after backup restoration, checking whether
    objects deleted in the meantime came back unintentionally). Not
    hash-chained itself like audit-service - each row is additionally
    published as a regular event, which is recorded there as well (see
    docs/services/document-service.md "Open Points" on the still-missing
    separate backup policy, phase 11)."""

    __tablename__ = "deletion_register_entry"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(String(128), index=True)
    # "forced_deletion" | "trash_expiry" | "manual_purge" (the latter since P15-S1)
    trigger: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    triggered_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # The TR-ESOR middleware's answer to the deletion of the preserved copy
    # (P104-S2, ADR 0279), written by archival-service afterwards. The only
    # field that changes after the entry is written.
    preservation_note: Mapped[str | None] = mapped_column(String(1024), nullable=True)


class RetentionConfig(Base):
    """Admin-UI-editable base retention settings (5.2/5.2a, since
    P7-S1) - same single-row pattern as ``UploadConfig``."""

    __tablename__ = "retention_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Installation-wide default, overridable per ObjectType via
    # ``deletion_reason_required_override`` (tri-state).
    deletion_reason_required: Mapped[bool] = mapped_column(Boolean, default=False)
    # None = no deletion reminder (factory setting, "used rather
    # rarely" according to the concept).
    reminder_lead_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Admin-curated suggestions for the free-text `reason` field on
    # `PUT .../retention` (post-roadmap phase 31 session 1, ADR 0112) - a
    # UX convenience, not an enum constraint: the API still accepts any
    # non-empty string, this list only powers the frontend's dropdown (plus
    # an always-available "Sonstiges" choice that opens free text, never
    # stored in this list itself).
    deletion_reason_catalog: Mapped[list] = mapped_column(JSON, default=list)
    # Aussonderung (P105-S14, ADR 0285): set by archival-service while an
    # archive is configured - the retention loop then hands offerable due
    # documents over instead of deleting them.
    aussonderung_active: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TrashConfig(Base):
    """Trash restoration period (5.2, since P7-S1) - same single-row
    pattern as ``UploadConfig``/``RetentionConfig``."""

    __tablename__ = "trash_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    restore_period_days: Mapped[int] = mapped_column(Integer, default=30)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ResourceBackfillState(Base):
    """Marks whether the startup `ResourceNode` backfill (5.2, Post-Roadmap
    Phase 39 Session 4/ADR 0154) has already completed a clean pass over
    every document - added Phase 53 Session 2 (ADR 0154's own suggested
    fix for its documented ~109s-per-startup cost, now this installation's
    dev DB has grown past 42,699 documents). Same single-row pattern as
    `TrashConfig`/`UploadConfig`. Only set once ALL documents in a pass
    backfilled without a single failure - a run with any failures leaves
    this unset, so the next startup retries everything (the loop's
    existing self-healing property is preserved, not weakened by this
    marker)."""

    __tablename__ = "resource_backfill_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditTraceConfig(Base):
    """Base logging depth for the forensic trace (5.4b, since
    P7-S2c) - same single-row pattern as ``UploadConfig``. Controls whether
    `GET /documents/{id}` (`document.viewed`) or the content download
    endpoints (`document.downloaded`) publish an event at all. Overridable
    per role via ``AuditTraceRoleOverride``. Default per user requirement:
    both on (maximum traceability as the factory setting)."""

    __tablename__ = "audit_trace_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    log_viewed: Mapped[bool] = mapped_column(Boolean, default=True)
    log_downloaded: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditTraceRoleOverride(Base):
    """Role-specific override of the base logging depth (5.4b,
    since P7-S2c) - ``role`` is free text (no existence check against
    permission-service/Keycloak, same existing gap as everywhere else in
    the system). ``None`` per field means "base applies", a set value
    overrides the base for callers with this role. When multiple assigned
    roles have conflicting overrides, "log" wins (see
    main._resolve_should_log) - security-first, a role that demands more
    logging cannot be silently undermined by another role of the same
    user."""

    __tablename__ = "audit_trace_role_override"

    role: Mapped[str] = mapped_column(String(128), primary_key=True)
    log_viewed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    log_downloaded: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ShareLinkConfig(Base):
    """Public share link (4.2a, P14-S10) - installation-wide switch,
    same single-row pattern as ``UploadConfig``/``RetentionConfig``.
    ``enabled=False`` according to the concept's literal wording means not
    just "block server-side" but "API route unreachable" - implemented as
    `404` instead of `403` on the affected endpoints (main.py), since
    genuinely not registering the route at runtime without a restart would
    not be possible. Default deliberately chosen as an implementation
    decision of this session (the concept itself does not commit to a
    factory setting, see ADR 0047)."""

    __tablename__ = "share_link_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    max_validity_days: Mapped[int] = mapped_column(Integer, default=30)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ShareLink(Base):
    """A single share link (4.2a) - ``token`` is the primary key AND
    the value used in the public URL (``secrets.token_urlsafe``, see
    repository.py) - deliberately no separate, guessable ID field alongside
    it that would have the same access power. Read-only access to EXACTLY
    this one document (no folder/metadata access beyond that, per the
    concept's literal wording) - ``document_id`` is the only business
    reference, no folder ID is ever stored here."""

    __tablename__ = "share_link"

    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    document_id: Mapped[str] = mapped_column(String(128), index=True)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Mandatory (concept wording: "no permanently valid link") - no
    # `nullable=True` like for retention periods, which may deliberately be
    # unlimited.
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[str | None] = mapped_column(String(128), nullable=True)


class WebdavEditToken(Base):
    """Short-lived token scoped to exactly one document, for direct
    Office editing from the browser (post-roadmap feature, Office URI
    scheme `ms-word:ofe|u|<url>` against `webdav-connector`) - structurally
    almost identical to `ShareLink` (`token` is again the PK AND the value
    used in the start URL, `secrets.token_urlsafe`), but unlike `ShareLink`
    NOT purely read-only: `principal_id` is the identity that
    `webdav-connector`'s `DmsAuthDomainController` inserts as
    `environ["wsgidav.auth.user_name"]` upon successful resolution, and
    which is therefore used as `created_by`/lock owner during the later
    check-in (`POST /documents/{id}/versions`) - a share link never needs
    this, since it never writes. `expires_at` is deliberately sized more
    generously than for `ShareLink` (hours instead of minutes, see
    `settings.webdav_edit_token_ttl_hours`), since an Office editing session
    makes WebDAV requests (lock/read/cache/unlock) throughout the entire
    duration, not just when opening."""

    __tablename__ = "webdav_edit_token"

    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    document_id: Mapped[str] = mapped_column(String(128), index=True)
    principal_id: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[str | None] = mapped_column(String(128), nullable=True)


class ExportConfig(Base):
    """Installation-wide default for the PDF export feature (post-roadmap
    phase 28, ADR 0107) - same single-row pattern as `ShareLinkConfig`/
    `UploadConfig`. `history_position` controls whether a document's export
    history section is appended after or prepended before the document
    content itself; an optional `?history_position=` query param on
    `POST /documents/{id}/export` overrides this default per call without
    changing it.

    `stamp_*` (post-roadmap phase 31 session 6, ADR 0117): an optional
    automatic output-stamping step layered on top of every export (single-
    document and, per contained document, folder export alike) - reuses
    rendering-service's generic `POST /render/watermark` primitive (extended
    the same session with QR/barcode support and configurable position)
    rather than building export-specific stamping logic. `stamp_value_
    template` is a `str.format()` template resolved server-side against the
    exported document (`{document_id}`/`{kennzeichen}`), same mechanism as
    object-type-service's `kennzeichen_format` placeholders. Deliberately
    config-only, no per-call override (unlike `history_position` above) -
    see ADR 0117."""

    __tablename__ = "export_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    history_position: Mapped[str] = mapped_column(String(16), default="after")
    stamp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    stamp_type: Mapped[str] = mapped_column(String(16), default="qr")
    stamp_value_template: Mapped[str] = mapped_column(String(256), default="{kennzeichen}")
    stamp_position: Mapped[str] = mapped_column(String(16), default="bottom-right")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FolderExportJob(Base):
    """Combined-folder PDF export (post-roadmap phase 28, ADR 0107) - runs
    as a background job instead of a synchronous request, since converting
    every contained document via LibreOffice and merging the results can
    take long for a folder with many documents. Same resilience shape as
    `ArchivalTransfer` (post-roadmap phase 20 session 2, ADR 0078):
    `attempts`/`next_retry_at` drive full-jitter backoff between attempts,
    `failed_permanent` is the real terminal failure state (not a bare
    `failed`) once `max_folder_export_attempts` is exhausted.

    `stamp_*` (post-roadmap phase 31 session 6, ADR 0117): resolved from
    `ExportConfig` once at job-creation time and frozen onto the job row,
    same reasoning as `history_position` above - a job can sit `pending` for
    a while before its tick runs, and shouldn't pick up a stamping config
    change made after the export was actually requested."""

    __tablename__ = "folder_export_job"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    folder_id: Mapped[str] = mapped_column(String(128), index=True)
    history_position: Mapped[str] = mapped_column(String(16))
    stamp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    stamp_type: Mapped[str] = mapped_column(String(16), default="qr")
    stamp_value_template: Mapped[str] = mapped_column(String(256), default="{kennzeichen}")
    stamp_position: Mapped[str] = mapped_column(String(16), default="bottom-right")
    # P102-S3 (ADR 0275 Decision 6): `none` or `visible` (those the job's
    # creator may see), written as native PDF annotations.
    annotations: Mapped[str] = mapped_column(String(16), default="none")
    status: Mapped[str] = mapped_column(String(16), default="pending")
    storage_object_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DocumentAnnotation(Base):
    """A note or marking on a page of a document version (P102-S2, ADR 0275)
    - never part of the document's content. `rects` are in percent of the
    page image of the version's PDF form (the reference system of redaction
    and the OCR overlay). A reply has `parent_id` (one level: its parent is
    always a root) and inherits visibility and group from it. Deleted ones
    keep their row (`deleted_at`) until the document itself is purged."""

    __tablename__ = "document_annotation"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("document.document.id"), index=True
    )
    version_number: Mapped[int] = mapped_column(Integer)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String(16))  # highlight | area | note | reply
    rects: Mapped[list] = mapped_column(JSON, default=list)
    quote: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    body: Mapped[str] = mapped_column(String(4000), default="")
    color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    visibility: Mapped[str] = mapped_column(String(16))  # private | group | all
    group_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    author: Mapped[str] = mapped_column(String(128), index=True)
    # The author's display name when writing (P102-S3) - for the UI and the
    # exported PDF; the id stays the reference.
    author_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    parent_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    copied_from_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # `kept` / `found` (re-anchored by quote) / `not_found` after a takeover.
    anchor_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FormLetterTemplate(Base):
    """A form-letter template (P102-S5, ADR 0277): the registration of an
    ordinary DOCX/ODT document as a template. The document itself stays where
    it is, versioned and permissioned like any other; a letter always uses its
    current version and records which one."""

    __tablename__ = "form_letter_template"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(256), unique=True)
    description: Mapped[str] = mapped_column(String(2000), default="")
    template_document_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("document.document.id"), index=True
    )
    # Where it can be used from: any of "case", "folder", "document".
    scopes: Mapped[list] = mapped_column(JSON, default=list)
    # The title of each letter, with `{{ Feld }}` placeholders.
    title_pattern: Mapped[str] = mapped_column(String(512), default="")
    output_default: Mapped[str] = mapped_column(String(8), default="pdf")
    # Optional object type of the letters it creates.
    result_object_type_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FormLetterJob(Base):
    """One run of a template: a single letter or a series (P102-S5). The
    records are resolved when the job is created (with the caller's rights),
    so processing only renders and files."""

    __tablename__ = "form_letter_job"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    template_id: Mapped[str] = mapped_column(String(36), index=True)
    template_document_id: Mapped[str] = mapped_column(String(128))
    template_version: Mapped[int] = mapped_column(Integer)
    context_kind: Mapped[str] = mapped_column(String(16))  # case | folder | document
    context_id: Mapped[str] = mapped_column(String(128))
    source: Mapped[str] = mapped_column(String(16))  # single | folder | csv | contacts
    target_folder_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    output: Mapped[str] = mapped_column(String(8), default="pdf")
    # Common values (built-ins and the context) and one dict per letter.
    base_values: Mapped[dict] = mapped_column(JSON, default=dict)
    records: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    total: Mapped[int] = mapped_column(Integer, default=0)
    done: Mapped[int] = mapped_column(Integer, default=0)
    document_ids: Mapped[list] = mapped_column(JSON, default=list)
    errors: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[str] = mapped_column(String(128))
    created_by_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class StorageQuota(Base):
    """A storage quota on a filing area (P102-S7, ADR 0278): a folder directly
    below the root - a teamspace root is one too - with everything beneath.
    `used_bytes` counts every stored version of its documents, trashed ones
    included (renditions and archive copies not); recomputed regularly and
    raised right away when something is added."""

    __tablename__ = "storage_quota"

    folder_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    label: Mapped[str] = mapped_column(String(512), default="")
    limit_bytes: Mapped[int] = mapped_column(BigInteger)
    warn_percent: Mapped[int] = mapped_column(Integer, default=80)
    used_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    computed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DocumentEinvoice(Base):
    """A recognized e-invoice (P103-S2, ADR 0280): what dms-einvoice read from
    one version - XRechnung (UBL/CII) or ZUGFeRD/Factur-X. `data` is the
    invoice as the user interface shows it (`dms_einvoice.summary`); the
    file itself stays the version's content."""

    __tablename__ = "document_einvoice"

    document_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("document.document.id", ondelete="CASCADE"), primary_key=True
    )
    version_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    format_name: Mapped[str] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(64))
    number: Mapped[str | None] = mapped_column(String(256), nullable=True)
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class OfficePropertyProposal(Base):
    """Office properties file → DMS (P108-S7b, ADR 0292 Decision 4): what a
    checked-in version's custom properties say differently from the
    document's attributes. Applied only when a person confirms it; a
    rejected or superseded one is not shown again. `changes` is a list of
    `{attribute, current, proposed, current_text, proposed_text}`."""

    __tablename__ = "office_property_proposal"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("document.document.id", ondelete="CASCADE"), index=True
    )
    version_number: Mapped[int] = mapped_column(Integer)
    changes: Mapped[list] = mapped_column(JSON)
    # open | applied | rejected | superseded
    state: Mapped[str] = mapped_column(String(16), default="open")
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
