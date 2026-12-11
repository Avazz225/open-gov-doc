from datetime import datetime

from dms_db_base import make_declarative_base
from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("object_type")


class ObjectType(Base):
    """Object type definition (2.2): attributes, naming conventions,
    conditional rules. The schema is not applied here, but via
    ``dms-constraint-engine`` in the ``/validate`` endpoint (see main.py)."""

    __tablename__ = "object_type"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    applies_to: Mapped[str] = mapped_column(String(16))  # "document" | "folder"
    attributes: Mapped[list] = mapped_column(JSON, default=list)
    naming_constraints: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    conditions: Mapped[list] = mapped_column(JSON, default=list)
    # Enforced object hierarchy (2.2a): names of allowed parent folder classes,
    # or the sentinel "$ROOT" for placement directly under the root. None/empty
    # = can be placed anywhere (backward compatibility for types without this).
    allowed_parent_types: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Status-transition rules (4.5: "creation, modification, and status
    # transitions"; 7.1: BPMN steps carry the associated status transitions
    # through the same constraint checks) - Phase 45 Session 4, ADR 0165's
    # successor. `[{"from": str, "to": str, "requiredAttributes": [str]}]`.
    # Empty/absent = no restriction on any transition (backward
    # compatibility, same default as `allowed_parent_types`). The only
    # caller so far is case-service's `Case.status` "open"->"closed" - the
    # first (and, for now, only) real status-transition trigger anywhere in
    # this codebase, see docs/services/object-type-service.md.
    status_transitions: Mapped[list] = mapped_column(JSON, default=list)
    # Embedded-metadata mapping (P90-S5, ADR 0258) - document types only.
    # `[{"source": <key from EMBEDDED_METADATA_SOURCES>, "attribute": str,
    # "overwrite": "if_empty" | "always"}]`: on upload, document-service copies
    # the file's own properties (PDF info/XMP, Office/ODF core properties)
    # into these attributes. Empty = no extraction.
    metadata_mappings: Mapped[list] = mapped_column(JSON, default=list)
    # Office properties (P108-S7, ADR 0292 Decision 4) - document types only.
    # `[{"field": "title" | "kennzeichen" | "aktenzeichen" | "vorgangsnummer" |
    # "version" | "author" | "status" | "attr:<attribute>", "property": str}]`:
    # document-service writes them into a downloaded Office file's copy.
    # Without `property` the name is `OGDoc.<field label>`.
    office_properties: Mapped[list] = mapped_column(JSON, default=list)
    # E-invoices (P103-S2, ADR 0280) - document types only, at most one type:
    # a recognized e-invoice uploaded without a type gets this one.
    einvoice_default: Mapped[bool] = mapped_column(Boolean, default=False)
    # Evidence-preserving storage (P104-S2, ADR 0279) - document types only:
    # when archival-service hands a document to the TR-ESOR middleware.
    # "off" | "on_registration" | "on_close" (the case referencing it closes)
    # | "manual".
    preservation: Mapped[str] = mapped_column(String(16), default="off")
    # Aussonderung (P105-S14, ADR 0285): objects of this type are deleted at
    # retention expiry without being offered to the archive („nicht
    # anbietungspflichtig"), and the evaluation proposal the offer (0501)
    # carries for them: "A" archivwürdig, "V" vernichten, or none.
    aussonderung_exempt: Mapped[bool] = mapped_column(Boolean, default=False)
    aussonderung_proposal: Mapped[str | None] = mapped_column(String(1), nullable=True)
    # Aktenplan (P109-S6, ADR 0293 Decision 5) - folder types only: a new file
    # of this type must name a leaf unit of the released Aktenplan.
    requires_aktenplan_unit: Mapped[bool] = mapped_column(Boolean, default=False)
    # Only set for folder classes (applies_to == "folder") (2.2a) - display in
    # the user UI explorer before the name only follows with P5b-S4.
    icon: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Reference number generator (2.2, since P5e-S1) - only set for
    # applies_to == "document". None = no generator configured. Format string
    # with placeholders {YYYY}/{YY}/{MM}/{DD}/{Laufende_Nummer}, see
    # repository._render_kennzeichen.
    kennzeichen_format: Mapped[str | None] = mapped_column(String(256), nullable=True)
    # Tri-state override (None = no override, the global default from P5e-S2
    # applies) of the global "show reference number before filename" toggle.
    kennzeichen_display_override: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Minimum signature level (3.10, since P6-S7) - only set for
    # applies_to == "document" (folders are not signed). None = no
    # requirement. Checked by the Signature Service against the requested
    # level on every signing operation (`ses` < `aes` < `qes`), see
    # signature-service/main.py.
    required_signature_level: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # Retention (5.2, since P7-S1): default retention period in days from
    # creation, valid equally for applies_to == "document" AND "folder"
    # (applies to both Session P7-S1/P7-S1b). None = no type default, period
    # remains to be set manually.
    default_retention_days: Mapped[int | None] = mapped_column(nullable=True)
    # Tri-state override (None = no override, the global default from
    # RetentionConfig applies) - whether a deletion reason is mandatory on
    # forced deletion (5.2a), same pattern as kennzeichen_display_override.
    deletion_reason_required_override: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Records disposal (5.6, since P7-S3): default period in days from
    # creation, after which a document becomes eligible for disposal
    # (archival-service resolves Document.archive_after from this once) -
    # exactly the same pattern as default_retention_days, but independent of
    # it (per the concept, records disposal is complementary to the regular
    # retention period, not a third branch of the same decision). None = no
    # type default, only a manual trigger is possible.
    default_archive_after_days: Mapped[int | None] = mapped_column(nullable=True)
    # Whether the archive copy is encrypted before being stored at the
    # archive target (5.6) - via archival-service's KeyStore plugin
    # interface (ADR 0029), defaults to false (unencrypted).
    archive_encryption_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # Classified-documents classification (2.5, P15-S1, multi-level instead of
    # binary since P17-S2 - 14.2) - only set for applies_to == "document" (the
    # concept text explicitly names only documents, not folders). None =
    # not classified, otherwise one of the four common German classification
    # levels (see schemas.ClassificationLevel). Every set value (regardless
    # of the specific level) still triggers the same binary gate as before:
    # a classified, deleted document ends up in the structurally separate
    # classified-documents trash instead of the regular one, see
    # document-service's `admin.deletion_classified` capability check
    # (`_require_classified_deletion_permission`, ADR 0133) -
    # the specific level is purely additional information (display/audit),
    # not additional role differentiation in this reference implementation.
    # Replaces the purely binary `is_classified: bool` from before P17-S1
    # (identical schema-bound architecture pattern, see ADR 0051
    # "Rationale" - only the value space was extended).
    classification_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Enforced filing structure, parent side (P91-S2a, ADR 0255) - folder
    # classes only. `None` = open (as before); a list = only these typed
    # children, untyped ones refused. The child side (`allowed_parent_types`)
    # must agree as well, so these lists only ever narrow.
    allowed_child_folder_types: Mapped[list | None] = mapped_column(JSON, nullable=True)
    allowed_document_types: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Applied when a client creates below this class without a type (WebDAV,
    # CMIS, mail, a plain "Neuer Ordner"), so untyped clients work inside a
    # strict structure.
    default_child_folder_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    default_document_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # New child folders only by applying a structure template.
    children_from_template_only: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ObjectTypeSequence(Base):
    """Atomic, concurrency-safe yearly counter for the reference number
    generator (P5e-S1): one row per object type and year, so the counter
    automatically restarts at 1 at the turn of the year (user decision
    "reset per year", see PROGRESS.md)."""

    __tablename__ = "object_type_sequence"

    object_type_id: Mapped[int] = mapped_column(
        ForeignKey("object_type.object_type.id", ondelete="CASCADE"), primary_key=True
    )
    jahr: Mapped[int] = mapped_column(primary_key=True)
    naechste_nummer: Mapped[int] = mapped_column(default=1)


class KennzeichenConfig(Base):
    """Global display default for the reference number generator (2.2, since
    P5e-S3) - deliberately a single row with fixed ``id=1``, same pattern as
    ``OcrConfig``/``UploadConfig`` of the other services (one installation,
    no tenant separation, 3a). Individual document types can override this
    default via ``ObjectType.kennzeichen_display_override``."""

    __tablename__ = "kennzeichen_config"

    id: Mapped[int] = mapped_column(primary_key=True)
    show_before_filename: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class StructureConfig(Base):
    """Installation-wide filing-structure settings (P91-S2a, ADR 0255) - a
    singleton (`id=1`) like `KennzeichenConfig`. The root's lists are the
    parent-side counterpart of `$ROOT` in `allowed_parent_types`.
    `enforcement`: "off" (only the child-side rules, as before), "report"
    (check and log, refuse nothing - for rolling a structure out) or
    "enforce"."""

    __tablename__ = "structure_config"

    id: Mapped[int] = mapped_column(primary_key=True)
    root_allowed_folder_types: Mapped[list | None] = mapped_column(JSON, nullable=True)
    root_allowed_document_types: Mapped[list | None] = mapped_column(JSON, nullable=True)
    enforcement: Mapped[str] = mapped_column(String(16), default="off")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ObjectTypeLayout(Base):
    """Form layout per object type and usage purpose (2.2b, since P5b-S2):
    ``purpose`` is ``"display"``|``"search"``|``"upload"``. Only layouts
    that explicitly deviate from the generated "smart layout" are persisted
    here (see ``object_type_service.layout.generate_smart_layout``) -
    without its own row, it is regenerated from the current attribute list
    on every read, so an unmodified default never goes stale."""

    __tablename__ = "object_type_layout"

    object_type_id: Mapped[int] = mapped_column(
        ForeignKey("object_type.object_type.id", ondelete="CASCADE"), primary_key=True
    )
    purpose: Mapped[str] = mapped_column(String(16), primary_key=True)
    layout: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ValueList(Base):
    """A value list (P108-S2, ADR 0292 Decision 1): a central, flat catalogue
    that `choice` attributes of any type name by `name`."""

    __tablename__ = "value_list"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    description: Mapped[str] = mapped_column(String(1024), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)


class ValueListEntry(Base):
    """One entry: the stored `key` and the shown `label`. Deactivated, never
    deleted, so values stored before stay readable."""

    __tablename__ = "value_list_entry"
    __table_args__ = (UniqueConstraint("value_list_id", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    value_list_id: Mapped[int] = mapped_column(
        ForeignKey("object_type.value_list.id", ondelete="CASCADE"), index=True
    )
    key: Mapped[str] = mapped_column(String(128))
    label: Mapped[str] = mapped_column(String(512))
    description: Mapped[str] = mapped_column(String(1024), default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class AktenplanVersion(Base):
    """A version of the installation's Aktenplan (P109-S5, ADR 0293 Decision 4):
    one `released`, at most one `draft`, older ones `superseded`. An admin
    edits the draft and releases it as a whole."""

    __tablename__ = "aktenplan_version"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    number: Mapped[int] = mapped_column(Integer, unique=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    note: Mapped[str] = mapped_column(String(1024), default="")
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    released_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AktenplanUnit(Base):
    """A unit of one Aktenplan version - a grouping level or, without
    children, a leaf unit (Betreffseinheit) where files are created.
    `unit_id` stays the same across versions, so files stay attached when a
    new version is released. `stillgelegt`: no new files."""

    __tablename__ = "aktenplan_unit"
    __table_args__ = (
        UniqueConstraint("version_id", "unit_id"),
        UniqueConstraint("version_id", "kennzeichen"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(
        ForeignKey("object_type.aktenplan_version.id", ondelete="CASCADE"), index=True
    )
    unit_id: Mapped[str] = mapped_column(String(36), index=True)
    parent_unit_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    kennzeichen: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(512))
    description: Mapped[str] = mapped_column(String(2048), default="")
    # A archivwürdig, B bewerten, V vernichten (Aussonderungsart).
    aussonderungsart: Mapped[str | None] = mapped_column(String(1), nullable=True)
    retention_years: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_folder_type_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stillgelegt: Mapped[bool] = mapped_column(Boolean, default=False)


class AktenplanSequence(Base):
    """The running number of files per Aktenplan unit and year (P109-S6): a
    folder Kennzeichen with `{Aktenplankennzeichen}` counts per unit."""

    __tablename__ = "aktenplan_sequence"

    unit_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    jahr: Mapped[int] = mapped_column(Integer, primary_key=True)
    naechste_nummer: Mapped[int] = mapped_column(Integer, default=1)
