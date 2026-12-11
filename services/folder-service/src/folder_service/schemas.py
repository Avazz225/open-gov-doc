from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class FolderCreate(BaseModel):
    name: str
    parent_id: str = "root"
    object_type_id: int | None = None
    attributes: dict = {}
    # P109-S6 (ADR 0293): a leaf unit of the released Aktenplan.
    aktenplan_unit_id: str | None = None


class FolderUpdate(BaseModel):
    name: str | None = None
    parent_id: str | None = None
    attributes: dict | None = None


class FolderOut(BaseModel):
    id: str
    name: str
    parent_id: str | None
    object_type_id: int | None
    attributes: dict
    deleted_at: datetime | None
    deleted_by: str | None
    retention_until: datetime | None
    full_deletion: bool
    retention_pseudonymize: bool
    pending_deletion_reason: str | None
    reminder_notify_email: str | None
    created_by: str
    created_at: datetime
    updated_at: datetime
    # P109-S6 (ADR 0293): the file's Aktenplan unit, Aktenzeichen and
    # Aussonderungsart.
    aktenplan_unit_id: str | None = None
    kennzeichen: str | None = None
    aussonderungsart: str | None = None
    # A placeholder on a breadcrumb for an ancestor the caller can't read
    # (P91-S4, ADR 0259): only its id and position, no name or content.
    restricted: bool = False

    model_config = {"from_attributes": True}


# --- Retention/legal hold/forced deletion for folders (5.2/5.2a, since P7-S1b) ---


class TrashRequest(BaseModel):
    """Empty since P85-S5 (ADR 0240): the actor is the request principal;
    the body is kept so existing clients that still send one keep working."""


class TrashResult(BaseModel):
    """Deletion request workflow for regular users (5.2, since P7-S1c) -
    two possible outcomes, same wrapper pattern as
    `document_service.ForceReleaseResult`/`TrashResult`: executed
    immediately, or deferred via the four-eyes principle (action type
    `folder.delete`, independent of the already-existing
    retention-triggered `folder.force_delete`)."""

    status: Literal["trashed", "pending_approval"]
    folder: FolderOut | None = None
    approval_request_id: str | None = None


class RetentionUpdate(BaseModel):
    retention_until: datetime | None = None
    full_deletion: bool = False
    # Automatic retention-expiry pseudonymization (5.2, Phase 58 Session 1) -
    # mutually exclusive with `full_deletion`, enforced in main.py.put_retention.
    retention_pseudonymize: bool = False
    reason: str | None = None
    notify_email: str | None = None


class PseudonymizeAttributeRequest(BaseModel):
    """Trigger pseudonymization of one personal-data attribute (5.2, Phase
    58 Session 1, mirrors document-service's ADR 0156)."""

    reason: str | None = None


class RevealAttributeRequest(BaseModel):
    """Empty since P85-S5 (ADR 0240): the actor is the request principal;
    the body is kept so existing clients that still send one keep working."""


class PseudonymizedAttributeOut(BaseModel):
    id: str
    folder_id: str
    attribute_name: str
    reason: str | None
    pseudonymized_by: str
    pseudonymized_at: datetime
    last_revealed_by: str | None
    last_revealed_at: datetime | None

    model_config = {"from_attributes": True}


class RevealedAttributeOut(BaseModel):
    folder_id: str
    attribute_name: str
    value: Any
    reason: str | None
    pseudonymized_by: str
    pseudonymized_at: datetime


class FolderDocumentReferenceAdd(BaseModel):
    document_id: str


class FolderDocumentReferenceRemove(BaseModel):
    """Empty since P85-S5 (ADR 0240): the actor is the request principal;
    the body is kept so existing clients that still send one keep working."""


class FolderDocumentReferenceOut(BaseModel):
    """Combines the reference row with a live-resolved snapshot of the
    referenced document (14.2, post-roadmap phase 31 session 7, ADR 0118) -
    same shape/reasoning as case-service's `CaseDocumentReferenceOut`. No
    `from_attributes`, since the resolved fields don't live on the DB model
    itself."""

    document_id: str
    added_by: str
    added_at: datetime
    removed_by: str | None
    removed_at: datetime | None
    current_version_number: int | None
    document_deleted_at: datetime | None


class LegalHoldCreate(BaseModel):
    folder_id: str
    reason: str | None = None


class LegalHoldReleaseRequest(BaseModel):
    """Empty since P85-S5 (ADR 0240): the actor is the request principal;
    the body is kept so existing clients that still send one keep working."""


class LegalHoldOut(BaseModel):
    id: str
    folder_id: str
    reason: str | None
    set_by: str
    set_at: datetime
    released_by: str | None
    released_at: datetime | None

    model_config = {"from_attributes": True}


class DeletionRegisterEntryOut(BaseModel):
    id: str
    folder_id: str
    trigger: Literal["forced_deletion", "trash_expiry", "manual_purge"]
    reason: str | None
    triggered_by: str | None
    occurred_at: datetime

    model_config = {"from_attributes": True}


class ReconcileRestoreDeletionRequest(BaseModel):
    """Deletion reconciliation after restore (10.4, P11-S4) - structurally
    identical to
    `document_service.schemas.ReconcileRestoreDeletionRequest`."""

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


class AuditTraceConfigIn(BaseModel):
    """Forensic trace base logging depth (5.4b, P71-S2) - whether
    `GET /folders/{id}` publishes `folder.viewed` at all."""

    log_viewed: bool = True


class AuditTraceConfigOut(AuditTraceConfigIn):
    model_config = {"from_attributes": True}

    updated_at: datetime


# --- Structure templates (2.5/7.3, since P15-S6) ---


class FolderTemplateNode(BaseModel):
    """A node in the nested structure tree of a template - deliberately no
    `attributes` field, a skeleton captures only name + object type."""

    name: str
    object_type_id: int | None = None
    children: list["FolderTemplateNode"] = []


FolderTemplateNode.model_rebuild()


class FolderTemplateCreate(BaseModel):
    """Either captured from `source_folder_id` (as before) or, since P91-S2b,
    given as `structure` directly (the admin-ui editor, configuration
    import). Exactly one of the two."""

    source_folder_id: str | None = None
    structure: "FolderTemplateNode | None" = None
    name: str
    description: str | None = None


class FolderTemplateUpdate(BaseModel):
    """Template editing (P91-S2b): every field optional, left out = unchanged."""

    name: str | None = None
    description: str | None = None
    structure: "FolderTemplateNode | None" = None


class FolderRetypeRequest(BaseModel):
    """Bulk retype (P91-S2b, ADR 0255): `object_type_id=None` removes the type."""

    folder_ids: list[str]
    object_type_id: int | None


class RetypeFailure(BaseModel):
    id: str
    errors: list[str]


class RetypeResult(BaseModel):
    updated: list[str]
    failed: list[RetypeFailure]


class FolderTypesRequest(BaseModel):
    ids: list[str]


class FolderTemplateOut(BaseModel):
    id: str
    name: str
    description: str | None
    created_by: str
    created_at: datetime

    model_config = {"from_attributes": True}


class FolderTemplateDetailOut(FolderTemplateOut):
    structure: FolderTemplateNode


class FolderTemplateApplyRequest(BaseModel):
    target_parent_id: str


class FolderTemplateApplyResult(BaseModel):
    root_folder: FolderOut
    created_count: int


class ImportDiscardRequest(BaseModel):
    """Discarding an import test run's folders (P105-S3, ADR 0283): the
    run's test folder and every folder the run created below it."""

    run_id: str = Field(min_length=1, max_length=64)
    root_folder_id: str = Field(min_length=1, max_length=128)
    folder_ids: list[str] = Field(default_factory=list, max_length=200_000)
    dry_run: bool = True


class ImportDiscardResult(BaseModel):
    blockers: list[dict]
    discarded: list[str]


# --- Reorganisation (P105-S61, ADR 0289 Decision 7): services only ---


class ReorgFolderDetailsRequest(BaseModel):
    folder_ids: list[str] = Field(default_factory=list, max_length=10_000)
    attribute: str = Field(min_length=1, max_length=256)


class ReorgFolderDetail(BaseModel):
    id: str
    name: str
    parent_id: str | None
    object_type_id: int | None
    value: Any = None
    attribute_defined: bool


class ReorgFolderDetailsResult(BaseModel):
    folders: list[ReorgFolderDetail]


class ReorgCheckMoveRequest(BaseModel):
    new_parent_id: str = Field(min_length=1, max_length=128)


class ReorgCheckMoveResult(BaseModel):
    ok: bool
    reason: str | None = None


class ReorgFolderReassignRequest(BaseModel):
    new_parent_id: str | None = Field(default=None, max_length=128)
    attribute: str = Field(min_length=1, max_length=256)
    value: str | None = None
    run_id: str = Field(min_length=1, max_length=64)


class ReorgFolderReassignResult(BaseModel):
    id: str
    moved: bool
    old_parent_id: str | None
    changed: bool
    old_value: Any = None
    new_value: Any = None
    skipped: str | None = None
