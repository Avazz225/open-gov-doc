from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class RoleCreate(BaseModel):
    name: str
    description: str = ""
    permissions: list[str] = []


class RoleUpdate(BaseModel):
    """Since P12-S3 (7.3, configuration import) - previously there was no
    way to update an existing role (only creation/listing), even though
    `folder-service`/`document-service` and similar have long had their
    update counterparts. `name` remains immutable (natural key for the
    configuration import's matching by name)."""

    description: str
    permissions: list[str]


class RoleOut(BaseModel):
    id: int
    name: str
    description: str
    permissions: list[str]

    model_config = {"from_attributes": True}


class RoleActionResult(BaseModel):
    """Like `RoleAssignmentActionResult` (P17-S3) - `POST /roles` can
    optionally be gated via the generic four-eyes mechanism since P32-S1
    (`permission.role.create`, ADR 0130). Response shape changes from a bare
    `RoleOut` to this wrapper regardless of whether approval is configured,
    same precedent as `RoleAssignmentActionResult` (P17-S3) and
    `ScopeLockActionResult` (P6-S4) always wrapping their resource."""

    status: Literal["created", "updated", "pending_approval"]
    role: RoleOut | None = None
    approval_request_id: str | None = None


class RoleAssignmentCreate(BaseModel):
    principal_type: Literal["user", "group", "service"]
    principal_id: str
    role_id: int
    resource_id: str


class RoleAssignmentOut(BaseModel):
    id: int
    principal_type: Literal["user", "group", "service"]
    principal_id: str
    role_id: int
    resource_id: str

    model_config = {"from_attributes": True}


class RoleAssignmentActionResult(BaseModel):
    """Like `ScopeLockActionResult` (4.3/4.7) - `POST /role-assignments` can
    optionally be gated via the generic four-eyes mechanism since P17-S3
    (`permission.role_assignment.create`, 14.2 "permission change")."""

    status: Literal["created", "pending_approval"]
    role_assignment: RoleAssignmentOut | None = None
    approval_request_id: str | None = None


class GroupCreate(BaseModel):
    name: str
    description: str = ""
    # Post-Roadmap Phase 35 Session 1 (ADR 0143) - see `Group.is_org_unit`'s
    # own docstring in `models.py`. Defaults `False`, same as the column.
    is_org_unit: bool = False


class GroupOut(BaseModel):
    id: str
    name: str
    description: str
    created_at: datetime
    is_org_unit: bool
    # P105-S9 (ADR 0284): "local" or "directory" (read-only, mirrored).
    source: str = "local"
    external_id: str | None = None
    in_directory: bool = True

    model_config = {"from_attributes": True}


class DirectoryGroupIn(BaseModel):
    """One directory group as auth-service sees it in Keycloak (P105-S9)."""

    external_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)
    members: list[str] = []


class DirectoryGroupsMirror(BaseModel):
    """`PUT /directory-groups`: the complete set of mirrored groups. A
    directory group missing here leaves the directory."""

    groups: list[DirectoryGroupIn]


class DirectoryGroupsResult(BaseModel):
    created: list[str]
    renamed: list[str]
    left_directory: list[str]
    deleted: list[str]
    members_added: int
    members_removed: int
    conflicts: list[str]


class GroupOrgUnitUpdate(BaseModel):
    """`PATCH /groups/{id}`'s body (Post-Roadmap Phase 35 Session 1, ADR
    0143) - the only field of an existing `Group` made editable; groups had
    no update endpoint at all before this session."""

    is_org_unit: bool


class GroupMemberCreate(BaseModel):
    principal_id: str


class GroupMemberOut(BaseModel):
    id: int
    group_id: str
    principal_id: str

    model_config = {"from_attributes": True}


class SupervisorAssignmentCreate(BaseModel):
    principal_id: str
    supervisor_principal_id: str


class SupervisorAssignmentOut(BaseModel):
    id: int
    principal_id: str
    supervisor_principal_id: str
    created_at: datetime

    model_config = {"from_attributes": True}


class SupervisorChainOut(BaseModel):
    principal_id: str
    supervisor_ids: list[str]


class ResourceNodeUpdate(BaseModel):
    inherit: bool


class ResourceNodeCreate(BaseModel):
    """`POST /resources`'s body (Post-Roadmap Phase 35 Session 2, ADR
    0144) - the first synchronous, REST-based way to create a
    `ResourceNode`; previously only possible asynchronously via a
    `"*.resource.created"` structure event, see `structure_consumer.py`."""

    resource_id: str
    parent_id: str | None = None
    resource_type: str = "folder"


class ResourceNodeOut(BaseModel):
    resource_id: str
    parent_id: str | None
    resource_type: str
    inherit: bool

    model_config = {"from_attributes": True}


class EffectivePermissionsOut(BaseModel):
    principal_id: str
    resource_id: str
    roles: list[str]
    permissions: list[str]


class ScopeLockCreate(BaseModel):
    resource_id: str
    reason: str | None = None
    blocks_read: bool = False
    expires_at: datetime | None = None


class ScopeLockRelease(BaseModel):
    """Empty since P85-S5 (ADR 0240): the actor is the request principal;
    the body is kept so existing clients that still send one keep working."""


class ScopeLockOut(BaseModel):
    id: int
    resource_id: str
    locked_by: str
    reason: str | None
    blocks_read: bool
    expires_at: datetime | None
    created_at: datetime
    released_at: datetime | None
    released_by: str | None

    model_config = {"from_attributes": True}


class CheckResult(BaseModel):
    allowed: bool
    blocked_by_scope_lock: bool = False
    scope_lock_reason: str | None = None
    scope_lock_expires_at: datetime | None = None


class BatchCheckRequest(BaseModel):
    principal_id: str
    permission: str
    access_type: Literal["read", "write"] = "read"
    resource_ids: list[str]


class BatchCheckResult(BaseModel):
    results: dict[str, bool]


class ApprovalActionConfigOut(BaseModel):
    action_type: str
    requires_approval: bool
    required_permission: str | None
    recipient_role: str | None = None
    updated_at: datetime

    model_config = {"from_attributes": True}


class ApprovalActionConfigUpdate(BaseModel):
    """`required_permission` and `recipient_role` are only changed when sent
    (P90-S3): before, a body with only `requires_approval` cleared
    `required_permission` - the configuration import did exactly that."""

    requires_approval: bool
    required_permission: str | None = None
    recipient_role: str | None = None


class ApprovalRecipientsOut(BaseModel):
    """Who is notified of a new request of this action type (P90-S3, ADR
    0247) - `source` names the rule that applied: "recipient_role",
    "required_permission" or "approval_notify"."""

    action_type: str
    source: str
    recipients: list[str]
    truncated: bool = False


class ApprovalRequestCreate(BaseModel):
    action_type: str
    payload: dict = {}


class ApprovalRequestOut(BaseModel):
    id: str
    action_type: str
    initiated_by: str
    payload: dict
    status: str
    approved_by: str | None
    rejected_by: str | None
    reason: str | None
    created_at: datetime
    decided_at: datetime | None

    model_config = {"from_attributes": True}


class ApprovalDecision(BaseModel):
    """Empty since P85-S5 (ADR 0240): the actor is the request principal;
    the body is kept so existing clients that still send one keep working."""


class ApprovalRejection(BaseModel):
    reason: str | None = None


class ScopeLockActionResult(BaseModel):
    status: Literal["created", "released", "pending_approval"]
    scope_lock: ScopeLockOut | None = None
    approval_request_id: str | None = None


class MaintenanceModeOut(BaseModel):
    active: bool
    reason: str | None
    triggered_by: str | None
    activated_at: datetime | None
    lifted_by: str | None
    lifted_at: datetime | None

    model_config = {"from_attributes": True}


class MaintenanceModeTrigger(BaseModel):
    reason: str | None = None


class MaintenanceModeLift(BaseModel):
    """Empty since P85-S5 (ADR 0240): the actor is the request principal;
    the body is kept so existing clients that still send one keep working."""


class MaintenanceModeActionResult(BaseModel):
    status: Literal["activated", "pending_approval"]
    maintenance_mode: MaintenanceModeOut | None = None
    approval_request_id: str | None = None


# --- Delegation during absence (4.4a, P14-S11) -------------------------


class DelegationCreate(BaseModel):
    deputy_principal_id: str
    starts_at: datetime
    ends_at: datetime
    scope_object_type_ids: list[int] | None = None
    scope_process_definition_ids: list[int] | None = None
    scope_folder_resource_ids: list[str] | None = None
    scope_case_resource_ids: list[str] | None = None


class DelegationOut(BaseModel):
    id: str
    delegator_principal_id: str
    deputy_principal_id: str
    starts_at: datetime
    ends_at: datetime
    scope_object_type_ids: list[int] | None
    scope_process_definition_ids: list[int] | None
    scope_folder_resource_ids: list[str] | None
    scope_case_resource_ids: list[str] | None = None
    created_at: datetime
    revoked_at: datetime | None
    revoked_by: str | None
    # `None` for a self-service delegation; one of the three
    # `OrgHierarchyGrantCreate.grant_kind` values for a row auto-created by
    # `POST /org-hierarchy-grants` (Post-Roadmap Phase 35 Session 1, ADR
    # 0143) - lets `GET /delegations` (and its admin-ui consumer) tell the
    # two apart, previously indistinguishable (ADR 0121 "Consequences").
    grant_kind: Literal["supervisor", "supervisor_chain", "org_unit"] | None

    model_config = {"from_attributes": True}


class DelegationCheckResult(BaseModel):
    allowed: bool


# --- Org-hierarchy-based dynamic access grants (14.2, Post-Roadmap Phase 31
# Session 10) ------------------------------------------------------------


class OrgHierarchyGrantCreate(BaseModel):
    principal_id: str
    grant_kind: Literal["supervisor", "supervisor_chain", "org_unit"]
    process_definition_id: int
    ends_at: datetime
    # Post-Roadmap Phase 39 Session 4 (ADR 0154) - optional, set by
    # workflow-service when it has already resolved the triggering
    # instance's `business_key` to a real case (see `_resolve_business_
    # key_scope`). `None` preserves the pre-existing, process-definition-
    # family-wide scope exactly.
    case_resource_id: str | None = None


class OrgHierarchyGrantOut(BaseModel):
    delegation_ids: list[str]
    deputy_principal_ids: list[str]


class GuestPrincipalIn(BaseModel):
    """P105-S48: a person of another tenant holding a share here."""

    home_tenant: str = Field(min_length=1, max_length=64)
    label: str = Field(default="", max_length=256)


class GuestPrincipalOut(BaseModel):
    model_config = {"from_attributes": True}

    principal_id: str
    home_tenant: str
    label: str
    created_at: datetime


class GuestGroupIn(BaseModel):
    """P105-S49: a group of another tenant (its path, e.g. `/t3/Bauamt`)."""

    source: str = Field(min_length=2, max_length=128)
    label: str = Field(default="", max_length=512)


class GuestGroupOut(BaseModel):
    id: str
    name: str
    source: str


class GuestGroupsIn(BaseModel):
    group_ids: list[str] = Field(default_factory=list, max_length=200)


class MachinePrincipalIn(BaseModel):
    """P105-S28 (ADR 0287): a Fachverfahren's service account."""

    label: str = ""


class MachinePrincipalOut(BaseModel):
    principal_id: str
    label: str
    created_at: datetime


# --- Signing authority (P109-S3, ADR 0293 Decision 2) ---------------------------------


class SigningRuleIn(BaseModel):
    # None: every document type.
    object_type_id: int | None = None
    kinds: list[Literal["schlusszeichnen", "billigen"]] = Field(min_length=1)
    principal_type: Literal["role", "group"]
    principal_name: str = Field(min_length=1, max_length=256)
    # Zeichnungsvorbehalt: where a type has reserved rules, only they count.
    reserved: bool = False
    note: str = Field(default="", max_length=1024)


class SigningRuleOut(BaseModel):
    id: str
    object_type_id: int | None
    kinds: list[str]
    principal_type: str
    principal_name: str
    reserved: bool
    note: str
    created_by: str
    created_at: datetime

    model_config = {"from_attributes": True}


class SigningCheckOut(BaseModel):
    allowed: bool
    # Whether any rule applied (the outcome is then signed „i.A.").
    restricted: bool
    missing: list[int | None]
    reserved: list[int | None]
