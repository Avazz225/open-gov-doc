from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class LayoutPurpose(StrEnum):
    """Usage purpose of a form layout (2.2b) - the same layout format
    governs all three, but as separately storable/overridable rows."""

    display = "display"
    search = "search"
    upload = "upload"


SignatureLevel = Literal["ses", "aes", "qes"]

# Classified-documents classification (2.5, multi-level since P17-S2 - 14.2):
# the four common German classification levels, taken verbatim from the
# concept text.
# Evidence-preserving storage (P104-S2, ADR 0279): when a document of the
# type goes to the TR-ESOR middleware.
Preservation = Literal["off", "on_registration", "on_close", "manual"]
ClassificationLevel = Literal["VS-NfD", "VS-VERTRAULICH", "GEHEIM", "STRENG GEHEIM"]


class ObjectTypeCreate(BaseModel):
    name: str
    applies_to: Literal["document", "folder"]
    attributes: list[dict] = []
    naming_constraints: dict | None = None
    conditions: list[dict] = []
    allowed_parent_types: list[str] | None = None
    status_transitions: list[dict] = []
    icon: str | None = None
    kennzeichen_format: str | None = None
    kennzeichen_display_override: bool | None = None
    required_signature_level: SignatureLevel | None = None
    default_retention_days: int | None = None
    deletion_reason_required_override: bool | None = None
    default_archive_after_days: int | None = None
    archive_encryption_enabled: bool = False
    classification_level: ClassificationLevel | None = None
    # P90-S5 (ADR 0258), document types only.
    metadata_mappings: list[dict] = []
    # P108-S7 (ADR 0292), document types only.
    office_properties: list[dict] = []
    # P103-S2 (ADR 0280), document types only: the type for recognized
    # e-invoices uploaded without one. At most one type has it.
    einvoice_default: bool = False
    # P104-S2 (ADR 0279), document types only.
    preservation: Preservation = "off"
    # P105-S14 (ADR 0285): „nicht anbietungspflichtig", and the evaluation
    # proposal for the archive (A/V).
    aussonderung_exempt: bool = False
    aussonderung_proposal: Literal["A", "V"] | None = None
    # P109-S6 (ADR 0293), folder types only: a new file names an Aktenplan unit.
    requires_aktenplan_unit: bool = False
    # Enforced filing structure, parent side (P91-S2a, ADR 0255) - folder
    # classes only.
    allowed_child_folder_types: list[str] | None = None
    allowed_document_types: list[str] | None = None
    default_child_folder_type: str | None = None
    default_document_type: str | None = None
    children_from_template_only: bool = False


class ObjectTypeUpdate(BaseModel):
    attributes: list[dict] = []
    naming_constraints: dict | None = None
    conditions: list[dict] = []
    allowed_parent_types: list[str] | None = None
    status_transitions: list[dict] = []
    icon: str | None = None
    kennzeichen_format: str | None = None
    kennzeichen_display_override: bool | None = None
    required_signature_level: SignatureLevel | None = None
    default_retention_days: int | None = None
    deletion_reason_required_override: bool | None = None
    default_archive_after_days: int | None = None
    archive_encryption_enabled: bool = False
    classification_level: ClassificationLevel | None = None
    # P90-S5 (ADR 0258). `None` = leave unchanged: this update replaces every
    # other field, and a client that predates this one (or forgets it) must
    # not silently clear the mappings - the way status transitions were lost
    # until P88-S3.
    metadata_mappings: list[dict] | None = None
    # P108-S7 (ADR 0292). `None` = leave unchanged, like `metadata_mappings`.
    office_properties: list[dict] | None = None
    # P103-S2 (ADR 0280). `None` = leave unchanged, like `metadata_mappings`.
    einvoice_default: bool | None = None
    # P104-S2 (ADR 0279). `None` = leave unchanged, like `einvoice_default`.
    preservation: Preservation | None = None
    # P105-S14 (ADR 0285). `None` = leave unchanged; the proposal is cleared
    # with an explicit `null` (checked via `model_fields_set`).
    aussonderung_exempt: bool | None = None
    aussonderung_proposal: Literal["A", "V"] | None = None
    # P109-S6 (ADR 0293). `None` = leave unchanged.
    requires_aktenplan_unit: bool | None = None
    # P91-S2a (ADR 0255). Like `metadata_mappings`, a field left out keeps
    # its stored value (checked via `model_fields_set`, so an explicit `null`
    # still opens a list again) - clients that predate these fields must not
    # reset a structure.
    allowed_child_folder_types: list[str] | None = None
    allowed_document_types: list[str] | None = None
    default_child_folder_type: str | None = None
    default_document_type: str | None = None
    children_from_template_only: bool | None = None


class ObjectTypeOut(BaseModel):
    id: int
    name: str
    applies_to: str
    attributes: list[dict]
    naming_constraints: dict | None
    conditions: list[dict]
    allowed_parent_types: list[str] | None
    status_transitions: list[dict]
    icon: str | None
    kennzeichen_format: str | None
    kennzeichen_display_override: bool | None
    required_signature_level: str | None
    default_retention_days: int | None
    deletion_reason_required_override: bool | None
    default_archive_after_days: int | None
    archive_encryption_enabled: bool
    classification_level: str | None
    metadata_mappings: list[dict] = []
    office_properties: list[dict] = []
    einvoice_default: bool = False
    preservation: str = "off"
    aussonderung_exempt: bool = False
    aussonderung_proposal: str | None = None
    requires_aktenplan_unit: bool = False
    allowed_child_folder_types: list[str] | None = None
    allowed_document_types: list[str] | None = None
    default_child_folder_type: str | None = None
    default_document_type: str | None = None
    children_from_template_only: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class KennzeichenOut(BaseModel):
    kennzeichen: str


class NextKennzeichenRequest(BaseModel):
    """Attribute values of the document being created (since P17-S2, 14.2) -
    basis for attribute-based reference number placeholders like
    `{Federfuehrung}` (every placeholder that is not a date/counter
    placeholder is interpreted as an attribute name, see
    repository._render_kennzeichen). Empty/omitted has no effect for a
    purely date-/counter-based format string as before (P5e-S1)."""

    attributes: dict = {}
    # P109-S6 (ADR 0293): the file's Aktenplan unit, for `{Aktenplankennzeichen}`.
    aktenplan_unit_id: str | None = Field(default=None, max_length=36)


class KennzeichenConfigIn(BaseModel):
    show_before_filename: bool


class KennzeichenConfigOut(KennzeichenConfigIn):
    updated_at: datetime

    model_config = {"from_attributes": True}


class ValidateRequest(BaseModel):
    name: str
    attributes: dict = {}
    # Placement information resolved by the caller (Folder/Document Service)
    # (2.2a) - deliberately transmitted as object_type_id/root flag instead
    # of an already-resolved name, so that Object-Type Service serves as the
    # single source of name resolution (no extra roundtrip needed by the
    # caller).
    parent_object_type_id: int | None = None
    parent_is_root: bool = False
    # Status-transition validation (4.5/7.1, Phase 45 Session 4) - both
    # unset (the default) means "not a status transition", identical
    # behavior to before this field existed.
    from_status: str | None = None
    to_status: str | None = None
    # P108-S2 (ADR 0292): the record's attributes before this change, so a
    # deactivated value-list key it already holds may stay. Unset for a new
    # record.
    previous_attributes: dict | None = None


StructureEnforcement = Literal["off", "report", "enforce"]


class StructureConfigIn(BaseModel):
    """Partial update: fields left out keep their value (P91-S2a)."""

    root_allowed_folder_types: list[str] | None = None
    root_allowed_document_types: list[str] | None = None
    enforcement: StructureEnforcement | None = None


class StructureConfigOut(BaseModel):
    root_allowed_folder_types: list[str] | None
    root_allowed_document_types: list[str] | None
    enforcement: str
    updated_at: datetime

    model_config = {"from_attributes": True}


class StructureCheckRequest(BaseModel):
    """One new child below a parent (P91-S2a, ADR 0255): folder-service and
    document-service ask this before creating or moving."""

    parent_object_type_id: int | None = None
    parent_is_root: bool = False
    child_kind: Literal["folder", "document"]
    child_object_type_id: int | None = None
    via_template: bool = False


class StructureCheckResult(BaseModel):
    enforcement: str
    errors: list[str]
    # Set when the child has no type and the parent names a default that is
    # itself allowed there; the caller creates the child with this type.
    default_object_type_id: int | None = None


class AllowedChildrenOut(BaseModel):
    enforcement: str
    folder_types: list[dict]
    document_types: list[dict]
    untyped_folders: bool
    untyped_documents: bool
    children_from_template_only: bool
    default_child_folder_type: str | None = None
    default_document_type: str | None = None


class ValidateResult(BaseModel):
    valid: bool
    errors: list[str]
    # P102-S4 (ADR 0276): the values as they are to be stored - computed
    # attributes set from their expressions (checked like any other value).
    attributes: dict = {}
    computed: list[str] = []


class ComputeRequest(BaseModel):
    """Live preview for a form: the values entered so far."""

    attributes: dict = {}


class ComputeResult(BaseModel):
    attributes: dict
    computed: list[str]


class ExpressionCheckRequest(BaseModel):
    """The object-type editor's check of one expression (P102-S4): the
    attribute list as edited (not yet saved), the expression, the target
    attribute type and sample values to evaluate it with."""

    attributes: list[dict] = []
    expression: str
    type: str = "string"
    # The attribute being edited: its definition is replaced, so a reference
    # to itself or a cycle through it is found.
    name: str | None = None
    values: dict = {}


class ExpressionCheckResult(BaseModel):
    ok: bool
    error: str | None = None
    value: object = None
    # The values it was evaluated with - the sample values when none were
    # given, so the editor can say what the result is based on.
    values: dict = {}


class LayoutField(BaseModel):
    attribute: str
    label: str
    required: bool = False


class LayoutRow(BaseModel):
    columns: list[LayoutField]


class LayoutIn(BaseModel):
    rows: list[LayoutRow] = []
    responsive_breakpoint_px: int = 600


class LayoutOut(LayoutIn):
    # False = generated smart layout (not persisted), True = deviation
    # explicitly saved via PUT (see ADR 0014).
    is_custom: bool


# --- Value lists (P108-S2, ADR 0292 Decision 1) -------------------------------------------


class ValueListEntryIn(BaseModel):
    key: str = Field(min_length=1, max_length=128)
    label: str = Field(default="", max_length=512)
    description: str = Field(default="", max_length=1024)
    sort_order: int | None = None
    active: bool = True


class ValueListEntryUpdate(BaseModel):
    label: str | None = Field(default=None, max_length=512)
    description: str | None = Field(default=None, max_length=1024)
    sort_order: int | None = None
    active: bool | None = None


class ValueListEntryOut(BaseModel):
    key: str
    label: str
    description: str
    sort_order: int
    active: bool

    model_config = {"from_attributes": True}


class ValueListCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=1024)
    entries: list[ValueListEntryIn] = Field(default_factory=list, max_length=20000)


class ValueListUpdate(BaseModel):
    description: str | None = Field(default=None, max_length=1024)


class ValueListSummary(BaseModel):
    name: str
    description: str
    entries: int
    active_entries: int
    updated_at: datetime
    updated_by: str | None


class ValueListOut(BaseModel):
    name: str
    description: str
    updated_at: datetime
    updated_by: str | None
    used_by: list[str] = []
    entries: list[ValueListEntryOut]


class ValueListImportResult(BaseModel):
    created: int
    updated: int
    unchanged: int
    errors: list[str]


# --- Aktenplan (P109-S5, ADR 0293 Decision 4) ------------------------------------


class AktenplanVersionOut(BaseModel):
    id: int
    number: int
    status: str
    note: str
    created_by: str
    created_at: datetime
    released_by: str | None
    released_at: datetime | None
    units: int = 0

    model_config = {"from_attributes": True}


class AktenplanOut(BaseModel):
    released: AktenplanVersionOut | None
    draft: AktenplanVersionOut | None
    versions: list[AktenplanVersionOut]


class AktenplanUnitOut(BaseModel):
    unit_id: str
    parent_unit_id: str | None
    kennzeichen: str
    title: str
    description: str
    aussonderungsart: str | None
    retention_years: int | None
    default_folder_type_id: int | None
    stillgelegt: bool
    # No child units: a Betreffseinheit, where files are created.
    leaf: bool = False

    model_config = {"from_attributes": True}


class AktenplanDraftCreate(BaseModel):
    note: str = Field(default="", max_length=1024)


class AktenplanUnitIn(BaseModel):
    kennzeichen: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=512)
    description: str = Field(default="", max_length=2048)
    aussonderungsart: Literal["A", "B", "V"] | None = None
    retention_years: int | None = Field(default=None, ge=0, le=200)
    default_folder_type_id: int | None = None
    stillgelegt: bool = False
    parent_unit_id: str | None = None


class AktenplanUnitUpdate(BaseModel):
    """Only the fields sent change; `parent_unit_id` moves the unit."""

    kennzeichen: str | None = Field(default=None, min_length=1, max_length=64)
    title: str | None = Field(default=None, min_length=1, max_length=512)
    description: str | None = Field(default=None, max_length=2048)
    aussonderungsart: Literal["A", "B", "V"] | None = None
    retention_years: int | None = Field(default=None, ge=0, le=200)
    default_folder_type_id: int | None = None
    stillgelegt: bool | None = None
    parent_unit_id: str | None = None


class AktenplanChangedUnit(BaseModel):
    unit: AktenplanUnitOut
    fields: list[str]


class AktenplanDiffOut(BaseModel):
    new: list[AktenplanUnitOut]
    changed: list[AktenplanChangedUnit]
    stillgelegt: list[AktenplanUnitOut]
    removed: list[AktenplanUnitOut]


class AktenplanImportRow(BaseModel):
    row: int
    kennzeichen: str
    title: str
    status: str
    parent_kennzeichen: str | None
    changes: list[str]
    error: str | None


class AktenplanImportOut(BaseModel):
    columns: list[str]
    mapping: dict[str, str]
    rows: list[AktenplanImportRow]
    counts: dict[str, int]
    applied: bool = False


class AktenplanPackageUnit(BaseModel):
    """One unit as a configuration package carries it (P109-S5): the parent
    by Kennzeichen, the folder type already resolved to this installation's
    id by config-service."""

    kennzeichen: str
    title: str
    parent_kennzeichen: str | None = None
    description: str = ""
    aussonderungsart: str | None = None
    retention_years: int | None = None
    default_folder_type_id: int | None = None
    stillgelegt: bool = False


class AktenplanPackageImport(BaseModel):
    units: list[AktenplanPackageUnit] = Field(max_length=20_000)


class AktenplanXdomeaImportOut(BaseModel):
    """A received xdomea 0301 written into the draft (P109-S6b)."""

    version: str
    sender: str | None
    bezeichnung: str
    plan_version: str
    counts: dict[str, int]
    rows: list[AktenplanImportRow]
    # The receipt 0302 to send back, when the 0301 asked for one.
    receipt: str | None = None
