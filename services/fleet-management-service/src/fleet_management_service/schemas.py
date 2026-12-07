from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ManagedInstallationCreate(BaseModel):
    display_name: str
    gateway_base_url: str
    # Optional: the operator can enter here the value already set on the
    # installation side via DMS_FLEET_AGENT_API_KEY, or leave it blank and
    # let this service generate one (in which case the operator must instead
    # transfer the returned value onto the installation) - exactly the same
    # pattern as migration-service's `PairedInstallationCreate`.
    fleet_agent_api_key: str | None = None


class ManagedInstallationOut(BaseModel):
    id: str
    display_name: str
    gateway_base_url: str
    created_at: datetime
    updated_at: datetime


class ManagedInstallationCreateOut(ManagedInstallationOut):
    """Only the initial response contains the plaintext key - never again
    afterward (same convention as `federation-hub-service`'s
    `InstallationRegisterOut` and `migration-service`'s
    `PairedInstallationCreateOut`)."""

    fleet_agent_api_key: str


class ManagedInstallationRotateKeyRequest(BaseModel):
    # Optional, same flexibility as `ManagedInstallationCreate` above: leave
    # it blank and let this service generate a new value (in which case the
    # operator must instead transfer it onto the installation), or enter a
    # value already set on the installation here (in which case this service
    # merely catches up).
    fleet_agent_api_key: str | None = None


class InstallationStatusOut(BaseModel):
    """Aggregated overview (3a: "basic health overview") - queried live,
    none of it is persisted here. ``reachable=False`` for every
    network/protocol error instead of a raised exception, so that an
    unreachable installation doesn't prevent the overview of the others
    (same principle as other poll loops in this project, e.g.
    `license-service`'s `poll_loop.py`)."""

    id: str
    display_name: str
    reachable: bool
    installation_id: str | None = None
    installation_display_name: str | None = None
    license_status: dict | None = None
    # P87-S3 (ADR 0241 Decision 5): `{counts: {state: n}, alarms: [...]}`
    # from the installation's registry. None when it couldn't be read (an
    # older installation without the endpoint, or no fleet-agent key there)
    # - that alone never makes the installation "unreachable".
    replica_summary: dict | None = None
    # P106-S4 (ADR 0290 Decision 5): `{converged, not_converged,
    # pending_contract, services}` from the registry's `/schema/summary`.
    # None when it couldn't be read (an older installation without the
    # endpoint) - a rollout's verify step then goes on as before.
    schema_summary: dict | None = None
    error: str | None = None


class LicenseUploadRequest(BaseModel):
    license_token: str


class ProvisionRequest(BaseModel):
    """`config_document` is deliberately a raw `dict` (identical format to
    `config-service`'s own export/import, 7.3) instead of its own, second
    configuration schema - this service does not curate a template library
    (that's Phase 17, concept §14), it just centrally passes along whatever
    the operator provides."""

    config_document: dict
    categories: list[str] | None = None


# --- Fleet update orchestration (3a extension, P13-S2b) --------------------


class GroupCreate(BaseModel):
    name: str


class GroupOut(BaseModel):
    id: str
    name: str
    created_at: datetime
    installation_ids: list[str]


class GroupMemberAdd(BaseModel):
    installation_id: str


class PlanStep(BaseModel):
    name: str
    step_type: str
    requires_approval: bool = False


class UpdatePlanCreate(BaseModel):
    name: str
    version: str
    steps: list[PlanStep]


class UpdatePlanOut(BaseModel):
    id: str
    name: str
    version: str
    steps: list[PlanStep]
    created_at: datetime


class RolloutCreate(BaseModel):
    plan_id: str
    name: str
    group_id: str | None = None
    include: list[str] = []
    exclude: list[str] = []


class RolloutStart(BaseModel):
    """Empty since P84-S4: who started the rollout is the verified operator.
    Kept so existing clients that still send ``started_by`` don't break
    (pydantic ignores unknown fields; the value is never used)."""


class InstallationRunOut(BaseModel):
    id: str
    installation_id: str
    installation_display_name: str
    current_step_index: int
    current_step_name: str | None
    status: str
    last_outcome: str | None
    error_message: str | None
    proposed_by: str | None
    started_at: datetime | None
    updated_at: datetime
    completed_at: datetime | None


class RolloutOut(BaseModel):
    id: str
    plan_id: str
    name: str
    group_id: str | None
    status: str
    created_at: datetime
    started_at: datetime | None
    started_by: str | None
    runs: list[InstallationRunOut]


class MarkDoneRequest(BaseModel):
    # `actor` was removed in P84-S4: the proposer is the verified operator.
    # A client still sending it is not rejected, the value is just ignored.
    outcome: str = "success"
    detail: str | None = None


class ApprovalDecision(BaseModel):
    # `actor` removed in P84-S4, see MarkDoneRequest.
    reason: str | None = None


class OperatorCreate(BaseModel):
    """P84-S4: minting a new operator (admins only)."""

    name: str
    is_admin: bool = False


class OperatorOut(BaseModel):
    id: str
    name: str
    is_admin: bool
    created_at: datetime
    revoked_at: datetime | None = None


class OperatorCreateOut(OperatorOut):
    # Returned exactly once, at creation - only its sha256 is stored.
    token: str


# --- Tenants (P105-S45, ADR 0288) ------------------------------------------

ComponentMode = Literal["shared", "dedicated"]


class TenantComponents(BaseModel):
    postgres: ComponentMode = "shared"
    nats: ComponentMode = "shared"
    s3: ComponentMode = "shared"
    keycloak: ComponentMode = "shared"


class TenantQuotas(BaseModel):
    users: int | None = Field(default=None, ge=1)
    storage_gb: int | None = Field(default=None, ge=1)


class TenantCreate(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9-]{1,30}$")
    display_name: str = Field(min_length=1, max_length=256)
    gateway_base_url: str = Field(min_length=1, max_length=512)
    # Where the tenant's people find its UIs - the switcher for people in
    # several tenants links there (P105-S47).
    user_ui_url: str | None = Field(default=None, max_length=512)
    admin_ui_url: str | None = Field(default=None, max_length=512)
    components: TenantComponents = TenantComponents()
    quotas: TenantQuotas = TenantQuotas()
    template: dict | None = None
    # Development platform only: the tenant's host ports are the stack's plus
    # this offset (a Compose env file is part of the bundle when given).
    compose_port_offset: int | None = Field(default=None, ge=100, le=50000)
    # P105-S50, a dedicated Keycloak only: its address for browsers and for
    # the platform's Keycloak (back channel). On the development platform
    # both follow from the port offset.
    keycloak_public_url: str | None = Field(default=None, max_length=512)
    keycloak_internal_url: str | None = Field(default=None, max_length=512)


class TenantUsage(BaseModel):
    users: int | None = None
    users_over_quota: bool = False


class TenantOut(BaseModel):
    id: str
    display_name: str
    status: str
    components: TenantComponents
    quotas: TenantQuotas
    installation_id: str | None
    has_template: bool
    template_applied_at: datetime | None
    identity_applied_at: datetime | None
    identity_result: dict | None
    suspended_at: datetime | None
    suspended_by: str | None
    deletion_requested_by: str | None
    deletion_requested_at: datetime | None
    deleted_by: str | None
    deleted_at: datetime | None
    created_by: str
    created_at: datetime
    updated_at: datetime
    usage: TenantUsage | None = None


class TenantBundle(BaseModel):
    """Shown once: it carries the tenant's passwords."""

    compose_env: str | None
    helm_values: dict
    kubernetes_secrets: list[dict]
    steps: list[str]


class TenantCreated(BaseModel):
    tenant: TenantOut
    bundle: TenantBundle


class TenantDeleted(BaseModel):
    tenant: TenantOut
    keycloak: dict | None
    removal_steps: list[str]
