from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ProcessDefinitionOut(BaseModel):
    id: int
    name: str
    version: int
    bpmn_process_id: str
    created_at: datetime
    updated_at: datetime
    # P93-S1 (ADR 0249): lane name -> {"group": …} | {"role": …}.
    lane_bindings: dict[str, dict[str, str]] = {}
    # P93-S3: instances of this definition run along a route.
    is_circulation: bool = False

    model_config = {"from_attributes": True}


class ProcessDefinitionDetailOut(ProcessDefinitionOut):
    bpmn_xml: str


class ProcessDefinitionImportResult(BaseModel):
    """Like `config_service.schemas.ImportActionResult`/`document_service`'s
    `ForceReleaseResult` - since Post-Roadmap Phase 21 Session 4 (ADR 0087),
    `POST /process-definitions` can optionally be gated via the generic
    four-eyes mechanism (`workflow.process_definition.import`)."""

    status: Literal["applied", "pending_approval"]
    result: ProcessDefinitionOut | None = None
    approval_request_id: str | None = None


class DmnDefinitionOut(BaseModel):
    id: int
    name: str
    version: int
    decision_id: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class DmnDefinitionDetailOut(DmnDefinitionOut):
    dmn_xml: str


class ProcessInstanceCreate(BaseModel):
    business_key: str | None = None
    # For a circulation definition (P93-S3), `initial_data["dms_route"]` holds
    # the route: `[{kind, assignee_type, assignee, note?}, …]`. It is stored
    # as route steps, not as process data.
    initial_data: dict = {}
    # Optional: the caller determines its own instance ID instead of
    # accepting a server-generated one (P12-S2, same pattern as
    # federation-hub-service's `handover_id`, ADR 0028) - important when the
    # very first automatic step can fail: without an ID known in advance,
    # the caller would have no way, on a failure of `POST .../instances`
    # itself, to find the instance again (which was nonetheless already
    # created, see repository.start_instance) for a later `/retry` call.
    instance_id: str | None = None


class ProcessInstanceOut(BaseModel):
    id: str
    process_definition_id: int
    business_key: str | None
    status: str
    created_by: str
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    # Optimistic-concurrency token (ADR 0185); the admin instance operations
    # (P93-S2) take it back as `expected_version`.
    workflow_version: int | None = None

    model_config = {"from_attributes": True}


class ReadyTaskOut(BaseModel):
    id: str
    name: str
    lane: str | None
    data: dict
    # Camunda `extensionElements` properties (3.10, P6-S7) - in particular
    # `taskType=signature`/`requiredLevel=...` for a Signature Task, see
    # spiff_adapter.py. Empty for every ordinary Manual Task.
    extensions: dict[str, str] = {}
    # Task-claim mechanism (Post-Roadmap Phase 31 Session 10) - `None` if
    # unclaimed. Enriched by `main.py` from `TaskClaim` (a side table, not
    # part of the transient task itself, see `models.TaskClaim`).
    claimed_by: str | None = None
    grant_kind: str | None = None
    # Lane eligibility (P93-S1, ADR 0249) for the calling principal: whether
    # they may work on this task now (unbound lane or their lane, and not
    # claimed by someone else). `None` without a caller principal.
    lane_binding: dict[str, str] | None = None
    eligible: bool | None = None
    # P93-S3: for a circulation task, the route step it stands for
    # (`{id, kind, assignee_type, assignee, note, position, total}`).
    circulation_step: dict | None = None


class ReadyTaskWithInstanceOut(ReadyTaskOut):
    """`GET /tasks` (8, P14-S2) - the same task information as `ReadyTaskOut`,
    additionally augmented with the instance-related context that first
    needs to be made visible in a cross-instance list (with
    `GET /instances/{id}/tasks` the instance is already known via the
    URL)."""

    instance_id: str
    process_definition_id: int
    business_key: str | None
    # "Unclaimed team work" view (Post-Roadmap Phase 35 Session 3, ADR
    # 0145) - the only existing attribution signal an UNCLAIMED task has at
    # all (`claimed_by` is `None`). Reused, not new: `ProcessInstance.
    # created_by` already existed for org-unit resolution
    # (`org_unit_of="creator"`), just never surfaced on this endpoint.
    created_by: str
    # P109-S3: listed because the caller stands in for this principal - the
    # value to pass as `on_behalf_of_principal_id`.
    deputy_for: str | None = None


class TaskCompleteRequest(BaseModel):
    data: dict = {}
    # Required if the task is marked via `extensions["taskType"] == "signature"`
    # (3.10) - references a signature previously created at the Signature
    # Service, see main.py._require_valid_signature_if_needed.
    signature_id: str | None = None
    # Deputizing during absence (4.4a, P14-S11): set when this task is
    # completed on behalf of an absent person - the person actually acting
    # remains the caller reported via `X-DMS-Principal` (not `completed_by`,
    # which remains an unvalidated free-text field, see
    # main.py.complete_task), NOT this field - `on_behalf_of_principal_id`
    # is only the person being represented.
    on_behalf_of_principal_id: str | None = None


class TaskClaimCreate(BaseModel):
    """Empty since P85-S5 (ADR 0240): the actor is the request principal;
    the body is kept so existing clients that still send one keep working."""


class TaskReassignRequest(BaseModel):
    """`POST .../tasks/{task_id}/reassign` (Post-Roadmap Phase 35 Session 3,
    ADR 0145) - like `TaskClaimCreate`, `new_principal_id` is an explicit
    field, not always `X-DMS-Principal`: a supervisor reassigning FROM one
    report TO another is acting on neither person's own behalf."""

    new_principal_id: str


class TaskClaimOut(BaseModel):
    id: int
    instance_id: str
    task_id: str
    principal_id: str
    claimed_at: datetime
    grant_kind: str | None
    granted_delegation_ids: list[str] | None

    model_config = {"from_attributes": True}


class OrgHierarchyGrantRequest(BaseModel):
    """Dynamic org-hierarchy-based temporary access grant (14.2,
    Post-Roadmap Phase 31 Session 10) - requires the task to already be
    claimed (`TaskClaim`), since the grant is always resolved FROM the
    claim's principal (`grant_kind="supervisor"`/`"supervisor_chain"`) or,
    for `grant_kind="org_unit"`, from either the claim's principal
    (assignee) or the process instance's `created_by` (creator) -
    `org_unit_of` picks which, required only for that grant kind."""

    grant_kind: Literal["supervisor", "supervisor_chain", "org_unit"]
    org_unit_of: Literal["assignee", "creator"] | None = None


class OrgHierarchyGrantResultOut(BaseModel):
    grant_kind: str
    deputy_principal_ids: list[str]


class FederationConfigOut(BaseModel):
    version: str
    min_compatible_peer_version: str


class FederationConfigUpdate(BaseModel):
    version: str
    min_compatible_peer_version: str


class XdomeaHandoffInboundResultOut(BaseModel):
    """Response shape for the reserved `xdomea.case_handoff` process type on
    `POST /federation/inbound` (Post-Roadmap Phase 43 Session 1, ADR
    0147/ADR 0159) - `status` plus every field of
    `archival_service.schemas.XdomeaImportResultOut` unchanged, since this
    is genuinely that same result, just relayed one hop further. `POST
    /federation/inbound` returns either this or `ProcessInstanceOut`,
    depending on whether `process_type` was the reserved value (no BPMN
    instance is started for it) or a mapped one. Only ever constructed on
    the success path - a failed import raises `HTTPException` instead."""

    status: str
    case_id: str | None
    case_created: bool
    vorgang_betreff: str | None
    document_ids: list[str]
    skipped_document_count: int
    skipped_schriftstueck_count: int


class BusinessCalendarOut(BaseModel):
    id: int
    name: str
    non_working_dates: list[str]
    is_default: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class BusinessCalendarCreate(BaseModel):
    name: str
    non_working_dates: list[str] = []
    is_default: bool = False


class BusinessCalendarUpdate(BaseModel):
    name: str
    non_working_dates: list[str] = []
    is_default: bool = False


# --- Administrative instance operations (P93-S2, ADR 0249 Part A c) -------


class _InstanceOperationBase(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)
    expected_version: int | None = None


class SkipTaskRequest(_InstanceOperationBase):
    pass


class TerminateInstanceRequest(_InstanceOperationBase):
    pass


class SendBackRequest(_InstanceOperationBase):
    target_task_id: str = Field(min_length=1)


class MigrateRequest(_InstanceOperationBase):
    target_definition_id: int


class MigrationPreviewRequest(BaseModel):
    target_definition_id: int


class CompletedTaskOut(BaseModel):
    id: str
    name: str
    lane: str | None
    completed_at: datetime | None


class MigrationReportOut(BaseModel):
    possible: bool
    reasons: list[str]
    removed: list[str]
    added: list[str]
    changed: list[str]
    active_tasks: list[dict]


class InstanceModificationOut(BaseModel):
    instance: ProcessInstanceOut
    operation: str
    target: str
    tasks_before: list[str]
    tasks_after: list[str]
    released_claims: list[str]


# --- Circulation routes (P93-S3, ADR 0249 Part A b) ------------------------


class RouteEntryIn(BaseModel):
    # P109-S2 (ADR 0293): the Geschäftsgang verbs; `zeichnen` (from before)
    # is stored as `schlusszeichnen`.
    kind: Literal[
        "mitzeichnen", "votum", "kenntnis", "bearbeiten", "billigen", "schlusszeichnen", "zeichnen"
    ]
    assignee_type: Literal["principal", "group"]
    assignee: str = Field(min_length=1, max_length=256)
    note: str | None = Field(default=None, max_length=2000)
    # At the start: beside the entry before it (same position).
    parallel: bool = False


class RouteStepOut(BaseModel):
    id: str
    position: int
    kind: str
    assignee_type: str
    assignee: str
    note: str | None
    status: str
    added_by: str
    added_at: datetime
    closed_by: str | None
    closed_at: datetime | None
    close_reason: str | None
    # P109-S2: the outcome, the Votum, the document versions seen, and for a
    # Rücklauf the refused steps it hands back.
    outcome: str | None = None
    votum: str | None = None
    versions_seen: list[dict] | None = None
    refers_to: list[str] | None = None
    # P109-S3: „i.A." or „i.V." and for whom.
    signing_basis: str | None = None
    acting_for: str | None = None

    model_config = {"from_attributes": True}


class RouteClosableOut(BaseModel):
    step_id: str
    on_behalf_of: str | None = None


class RouteOut(BaseModel):
    instance_id: str
    instance_status: str
    workflow_version: int | None
    created_by: str
    can_edit: bool
    steps: list[RouteStepOut]
    # P109-S4: the open steps the caller may close - their own, a group's
    # they belong to, or (`on_behalf_of`) one of someone they stand in for.
    closable: list[RouteClosableOut] = []


class RouteAddRequest(_InstanceOperationBase):
    step: RouteEntryIn
    # 0 = right after the current position; omitted = at the end.
    index: int | None = Field(default=None, ge=0)
    # P109-S2: beside the future position at `index` (omitted: the last), or
    # beside the open steps of the current position.
    parallel: bool = False
    with_current: bool = False


class RouteRemoveRequest(_InstanceOperationBase):
    pass


class RouteReorderRequest(_InstanceOperationBase):
    # One step per position, or (P109-S2) `groups`: each a position of steps
    # that run in parallel.
    step_ids: list[str] | None = None
    groups: list[list[str]] | None = None


class RouteRecallRequest(_InstanceOperationBase):
    redirect: RouteEntryIn
    # P109-S2: which open step, when several run in parallel.
    step_id: str | None = None


class RouteStepCloseRequest(BaseModel):
    """Closing one open step (P109-S2, ADR 0293 Decision 1): an outcome of
    its kind (omitted: the kind's first, e.g. mitgezeichnet) and a Votum -
    required for a refusal or an Anmerkung and for a `votum` step."""

    outcome: str | None = Field(default=None, max_length=32)
    votum: str | None = Field(default=None, max_length=10000)
    expected_version: int | None = None
    # P109-S3: closing a step of someone the caller stands in for (an active
    # delegation); a Schlusszeichnung is then given „i.V.".
    on_behalf_of_principal_id: str | None = Field(default=None, max_length=256)


class RoutePresetStep(BaseModel):
    """One step of a route preset (P109-S4b): `assignee` may stay empty for
    the initiator to fill in."""

    kind: Literal[
        "mitzeichnen", "votum", "kenntnis", "bearbeiten", "billigen", "schlusszeichnen", "zeichnen"
    ]
    assignee_type: Literal["principal", "group"] = "principal"
    assignee: str | None = Field(default=None, max_length=256)
    note: str | None = Field(default=None, max_length=2000)
    parallel: bool = False


class RoutePresetIn(BaseModel):
    description: str | None = Field(default=None, max_length=2000)
    steps: list[RoutePresetStep] = Field(min_length=1, max_length=100)


class RoutePresetOut(BaseModel):
    id: str
    name: str
    description: str | None
    steps: list[RoutePresetStep]
    updated_by: str
    updated_at: datetime

    model_config = {"from_attributes": True}


class RouteSignatureOut(BaseModel):
    """A closed step that saw a document (P109-S4b), for the Zeichnungsleiste
    page of its PDF export and archive copy."""

    instance_id: str
    business_key: str | None
    step_id: str
    kind: str
    outcome: str | None
    votum: str | None
    closed_by: str | None
    closed_at: datetime | None
    signing_basis: str | None
    acting_for: str | None
    version_number: int | None


class RouteReserveRequest(_InstanceOperationBase):
    """Zeichnungsvorbehalt (P109-S3): a supervisor of the initiator takes the
    Schlusszeichnung."""
