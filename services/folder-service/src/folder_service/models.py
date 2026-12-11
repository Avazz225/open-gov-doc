import uuid
from datetime import datetime

from dms_db_base import make_declarative_base
from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("folder")


class Folder(Base):
    """Folder as a hierarchical container (2.1). Publishes structure events
    that the Permission Service consumes to keep its `ResourceNode` tree in
    sync (see docs/services/permission-service.md)."""

    __tablename__ = "folder"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(512))
    parent_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("folder.folder.id"), nullable=True, index=True
    )
    # Opaque reference to object-type-service - no FK enforcement across
    # service boundaries (analogous to document-service).
    object_type_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attributes: Mapped[dict] = mapped_column(JSON, default=dict)
    # Retention/legal hold/forced deletion for folders (5.2/5.2a, since
    # P7-S1b) - exactly the same field-pair pattern as
    # `document_service.Document` (see P7-S1), here additionally extended
    # with the cascade origin.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Who set the deletion marker (2.5, P15-S1) - prerequisite for the
    # personal trash, same retrofit gap found at P15-S0 as in
    # document-service (`deleted_by` was accepted but never persisted).
    deleted_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Set when this folder was not deleted individually but as a cascade
    # because a parent folder was moved to trash - when restoring the
    # parent folder, `restore_folder` restores ONLY subfolders that were
    # cascaded this way.
    deleted_via_folder_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    retention_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Aktenplan (P109-S6, ADR 0293 Decision 5): the leaf unit the file stands
    # at, its Aktenzeichen (generated at creation, kept afterwards) and the
    # Aussonderungsart taken over from the unit (A, B or V).
    aktenplan_unit_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    kennzeichen: Mapped[str | None] = mapped_column(String(256), nullable=True)
    aussonderungsart: Mapped[str | None] = mapped_column(String(1), nullable=True)
    full_deletion: Mapped[bool] = mapped_column(Boolean, default=False)
    # An area root outside the filing structure (P91-S2b, ADR 0255): set for
    # teamspace roots, on creation and confirmed by teamspace-service at its
    # startup, so the conformity report doesn't list them under the root.
    structure_exempt: Mapped[bool] = mapped_column(Boolean, default=False)
    # Automatic retention-expiry pseudonymization (5.2, Phase 58 Session 1) -
    # mirrors `document_service.Document.retention_pseudonymize` exactly,
    # see that model's docstring.
    retention_pseudonymize: Mapped[bool] = mapped_column(Boolean, default=False)
    pending_deletion_reason: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    deletion_reminder_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reminder_notify_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    force_delete_approval_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FolderTemplate(Base):
    """Structure templates (2.5/7.3, since P15-S6) - a folder subtree as a
    named, reusable template (e.g. a file plan skeleton). `structure` is a
    nested tree ({"name", "object_type_id", "children"}) - deliberately
    captures ONLY structure (name + object type per node), no attribute
    values: a "skeleton" is only populated after being applied, see
    ADR 0056. No FK on `Folder` - a template remains valid independent of
    whether its original source folder continues to exist."""

    __tablename__ = "folder_template"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(256))
    description: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    structure: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FolderDocumentReference(Base):
    """Hand folder document reference (14.2, post-roadmap phase 31 session
    7, ADR 0118) - a folder's reference to a document living elsewhere in
    the hierarchy (possibly under a completely different case/department),
    NOT a copy or move of the document into this folder: "assembles
    references, not copies, into one working compilation." Structurally
    mirrors case-service's `CaseDocumentReference` (2.3) - a container's
    reference-not-copy join to a document - minus the case-closure
    snapshot mechanism, since a folder has no terminating lifecycle the
    way a circulation folder does. Soft-removed (removed_by/removed_at)
    like its case-service counterpart, for traceability. Deliberately not
    restricted to folders of any particular object type - any folder can
    hold references, the same way any folder can hold legal holds/
    retention settings above; a "Handakte" object type exists only as a
    naming/icon convenience, not an enforced precondition."""

    __tablename__ = "folder_document_reference"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    folder_id: Mapped[str] = mapped_column(String(128), ForeignKey("folder.folder.id"), index=True)
    document_id: Mapped[str] = mapped_column(String(128))
    added_by: Mapped[str] = mapped_column(String(128))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    removed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LegalHold(Base):
    """Legal hold for folders (5.2, since P7-S1b) - structurally identical
    to `document_service.LegalHold` (P7-S1), but a standalone table in the
    `folder` schema instead of reuse across service boundaries.
    Active = ``released_at IS NULL``."""

    __tablename__ = "legal_hold"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    folder_id: Mapped[str] = mapped_column(String(128), ForeignKey("folder.folder.id"), index=True)
    reason: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    set_by: Mapped[str] = mapped_column(String(128))
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    released_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DeletionRegisterEntry(Base):
    """Deletion register for folders (5.2a, since P7-S1b) - structurally
    identical to `document_service.DeletionRegisterEntry`. Deliberately no
    FK on ``Folder.id`` - the deleted folder no longer exists at this
    point."""

    __tablename__ = "deletion_register_entry"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    folder_id: Mapped[str] = mapped_column(String(128), index=True)
    # "forced_deletion" | "trash_expiry" | "manual_purge" (the latter since P15-S1)
    trigger: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    triggered_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RetentionConfig(Base):
    """Admin-UI-editable base retention settings for folders (5.2/5.2a,
    since P7-S1b) - separate configuration, independent of
    `document_service.RetentionConfig` (an installation operator may need
    different rules for folders than for documents)."""

    __tablename__ = "retention_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    deletion_reason_required: Mapped[bool] = mapped_column(Boolean, default=False)
    reminder_lead_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Admin-curated suggestions for the free-text `reason` field on
    # `PUT .../retention` (post-roadmap phase 31 session 1, ADR 0112) - same
    # UX-only mechanism as document-service's own copy of this field.
    deletion_reason_catalog: Mapped[list] = mapped_column(JSON, default=list)
    # Aussonderung (P105-S14, ADR 0285): set by archival-service while an
    # archive is configured - the retention loop then hands offerable due
    # folders over instead of deleting them.
    aussonderung_active: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PseudonymizedAttribute(Base):
    """Reversible attribute-level pseudonymization vault for folders (5.2,
    Phase 58 Session 1) - mirrors `document_service.PseudonymizedAttribute`
    exactly (ADR 0156's own named Open Point: "a future mirroring session
    would reuse the same vault-table/crypto/RBAC shape"), a standalone
    table in the `folder` schema, no FK across service boundaries."""

    __tablename__ = "pseudonymized_attribute"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    folder_id: Mapped[str] = mapped_column(String(128), ForeignKey("folder.folder.id"), index=True)
    attribute_name: Mapped[str] = mapped_column(String(256))
    encrypted_value: Mapped[bytes] = mapped_column(LargeBinary)
    reason: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    pseudonymized_by: Mapped[str] = mapped_column(String(128))
    pseudonymized_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_revealed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_revealed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class TrashConfig(Base):
    """Trash restore period for folders (5.2, since P7-S1b) - separate
    configuration, independent of `document_service.TrashConfig`."""

    __tablename__ = "trash_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    restore_period_days: Mapped[int] = mapped_column(Integer, default=30)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditTraceConfig(Base):
    """Base logging depth for the forensic trace (5.4b, P71-S2) - single-
    row toggle for whether `GET /folders/{id}` publishes `folder.viewed`
    at all. Deliberately a SMALLER cut than `document_service.
    AuditTraceConfig`/`AuditTraceRoleOverride` (no per-role override table,
    no `log_downloaded` field - folders have no downloadable content of
    their own): folder-service had no equivalent audit-depth concept at
    all before this session, and the plan's own scope was "add
    folder.viewed", not "replicate the full document-service role-override
    mechanism." Default matches document-service's own default (on -
    maximum traceability as the factory setting)."""

    __tablename__ = "audit_trace_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    log_viewed: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
