from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, model_validator

# Current schema (7.3: "Versioning the configuration schema itself,
# so an export from an older version can be imported into a newer
# one"). So far there is only this one version - see `migrations.py` for
# the intended extension point once the schema changes in the future.
SCHEMA_VERSION = "1.0"

CATEGORIES = (
    "object_types",
    "workflows",
    "dmn_definitions",
    "business_calendars",
    "roles",
    "approval_config",
    "sensor_config",
    "federation_config",
    "realm_roles",
    "ad_group_mappings",
    "branding_config",
    "accessibility_config",
    "integration_clients",
    "webhook_subscriptions",
    "deletion_reason_catalogs",
    "org_units",
    "org_unit_role_links",
    "alert_rules",
    "alert_downtime_windows",
    "export_config",
    "structure_config",
    "folder_templates",
    "audit_retention",
    "handover_targets",
    "value_lists",
    # P109-S4b (ADR 0293): circulation route presets and signing authority.
    "route_presets",
    "signing_authority_rules",
    # P109-S5 (ADR 0293): the Aktenplan's units.
    "aktenplan",
)


class ObjectTypeLayoutExport(BaseModel):
    purpose: str
    rows: list[dict] = []
    responsive_breakpoint_px: int = 600


class ObjectTypeExport(BaseModel):
    name: str
    applies_to: str
    attributes: list[dict] = []
    naming_constraints: dict | None = None
    conditions: list[dict] = []
    allowed_parent_types: list[str] | None = None
    # Status-transition rules (4.5/7.1, ADR 0166) - missing from the export
    # until P88-S3, so an export/import round trip silently dropped them.
    status_transitions: list[dict] = []
    icon: str | None = None
    kennzeichen_format: str | None = None
    kennzeichen_display_override: bool | None = None
    required_signature_level: str | None = None
    default_retention_days: int | None = None
    deletion_reason_required_override: bool | None = None
    default_archive_after_days: int | None = None
    archive_encryption_enabled: bool = False
    # Classified documents classification level (2.5, P15-S1, multi-level since P17-S2, 14.2) -
    # without this field, a configuration export/import would silently
    # drop the classification.
    classification_level: str | None = None
    # Embedded-metadata mappings (P90-S5, ADR 0258): file property -> attribute.
    metadata_mappings: list[dict] = []
    # Office properties (P108-S7, ADR 0292). `None` (an older export) leaves
    # the target installation's list as it is.
    office_properties: list[dict] | None = None
    # The type for recognized e-invoices (P103-S2, ADR 0280). `None` (an older
    # export) leaves the target installation's setting as it is.
    einvoice_default: bool | None = None
    # When documents of the type go to the TR-ESOR middleware (P104-S2,
    # ADR 0279). `None` (an older export) leaves the setting as it is.
    preservation: str | None = None
    # Aussonderung (P105-S14, ADR 0285): „nicht anbietungspflichtig" and the
    # evaluation proposal. `None` (an older export) leaves them as they are.
    aussonderung_exempt: bool | None = None
    aussonderung_proposal: str | None = None
    # P109-S6 (ADR 0293): a folder type whose files name an Aktenplan unit.
    # `None` (an older export) leaves it as it is.
    requires_aktenplan_unit: bool | None = None
    # Enforced filing structure, parent side (P91-S2a, ADR 0255). Names of
    # other types, so the import applies them in a second pass.
    allowed_child_folder_types: list[str] | None = None
    allowed_document_types: list[str] | None = None
    default_child_folder_type: str | None = None
    default_document_type: str | None = None
    children_from_template_only: bool = False
    layouts: list[ObjectTypeLayoutExport] = []


class WorkflowExport(BaseModel):
    name: str
    bpmn_xml: str


class DmnDefinitionExport(BaseModel):
    """DMN 1.3 decision tables (7.1/7.3, P14-S4) - a separate category instead of
    being part of `WorkflowExport`: a DMN family is versioned independently of
    any individual process definition (see `models.DmnDefinition`) and
    can be referenced by multiple `businessRuleTask`s."""

    name: str
    dmn_xml: str


class BusinessCalendarExport(BaseModel):
    """Regional business calendar for SLA deadline calculation (7.1/7.3,
    P14-S5) - unlike `workflows`/`dmn_definitions`, NO
    versioning pattern (see `workflow_service.models.BusinessCalendar`):
    upsert by `name`, like `roles`/`approval_config`."""

    name: str
    non_working_dates: list[str] = []
    is_default: bool = False


class RoleExport(BaseModel):
    name: str
    description: str
    permissions: list[str]


class ApprovalConfigExport(BaseModel):
    """Since P90-S3 also `required_permission` and `recipient_role` (ADR
    0247) - before, an export/import round trip dropped `required_permission`
    (break-glass needs `breakglass.approve`). Both are only written on import
    when the entry contains them, so a package that only sets
    `requires_approval` leaves an installation's own values alone."""

    action_type: str
    requires_approval: bool
    required_permission: str | None = None
    recipient_role: str | None = None


class SensorConfigExport(BaseModel):
    global_default: bool
    overrides: dict[str, bool]


class RoutePresetExport(BaseModel):
    """A circulation route preset (P109-S4b, ADR 0293 Decision 3) - upsert by
    `name`. `steps` are route entries whose `assignee` may be empty, for the
    initiator to fill in (workflow-service validates them)."""

    name: str
    description: str | None = None
    steps: list[dict]


class SigningAuthorityRuleExport(BaseModel):
    """Who may give the Schlusszeichnung or the Billigung (P109-S3/S4b, ADR
    0293 Decision 2). The document type travels by NAME (`None`: every type);
    a rule is the same rule by type, principal type and principal name.
    `name` is that identity as a label, for the comparison (7.5) - derived
    when a package leaves it out."""

    name: str = ""
    object_type: str | None = None
    kinds: list[str]
    principal_type: str
    principal_name: str
    reserved: bool = False
    note: str = ""

    @model_validator(mode="after")
    def _label(self) -> "SigningAuthorityRuleExport":
        if not self.name:
            self.name = signing_rule_label(
                self.object_type, self.principal_type, self.principal_name
            )
        return self


def signing_rule_label(object_type: str | None, principal_type: str, principal_name: str) -> str:
    return f"{object_type or '*'} / {principal_type}:{principal_name}"


class AktenplanUnitExport(BaseModel):
    """One unit of the released Aktenplan (P109-S5, ADR 0293 Decision 4). The
    parent and the default folder type travel by Kennzeichen and name; unit
    ids are the installation's own. An import writes into the draft -
    releasing stays an admin's step."""

    kennzeichen: str
    title: str
    parent_kennzeichen: str | None = None
    description: str = ""
    aussonderungsart: str | None = None
    retention_years: int | None = None
    default_folder_type: str | None = None
    stillgelegt: bool = False


class AlertRuleExport(BaseModel):
    """Threshold rule on a sensor (ADR 0245; exportable since P88-S7, ADR
    0252). Mirrors `monitoring_service.schemas.AlertRuleIn` - upsert by
    `name`. The evaluated state (level, streaks) is runtime data of the
    installation and is never exported."""

    name: str
    sensor: str
    label_filter: dict[str, str] = {}
    aggregation: str = "max"
    min_error: float | None = None
    min_warning: float | None = None
    max_warning: float | None = None
    max_error: float | None = None
    warning_repeat: int = 1
    error_repeat: int = 1
    enabled: bool = True
    description: str | None = None


class AlertDowntimeWindowExport(BaseModel):
    """Downtime window (ADR 0245 Decision 5) - upsert by `name`. Rules are
    referenced by NAME (`rule_names`), not by id: ids are local to an
    installation, names travel. `None` = every rule, as in monitoring-service."""

    name: str
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    weekdays: list[int] | None = None
    daily_start: str | None = None
    daily_end: str | None = None
    rule_names: list[str] | None = None
    enabled: bool = True


class FolderTemplateNodeExport(BaseModel):
    """A template node with its folder class by NAME - ids differ between
    installations (P91-S2b)."""

    name: str
    object_type: str | None = None
    children: list["FolderTemplateNodeExport"] = []


class FolderTemplateExport(BaseModel):
    """Structure template (ADR 0056), a configuration definition since
    P91-S2b (ADR 0255, Decision 5). Matched by name on import."""

    name: str
    description: str | None = None
    structure: FolderTemplateNodeExport


class StructureConfigExport(BaseModel):
    """Filing-structure singleton (P91-S2a, ADR 0255): the root's lists and
    the enforcement mode. Applied after `object_types`, whose names it uses."""

    root_allowed_folder_types: list[str] | None = None
    root_allowed_document_types: list[str] | None = None
    enforcement: Literal["off", "report", "enforce"] = "off"


class ExportConfigExport(BaseModel):
    """PDF export settings (Phase 28, ADR 0107) with output stamping (ADR
    0117) - document-service's `ExportConfigIn`, a singleton like
    `branding_config`. Since P89-S3, so a package can ship stamping defaults
    (the gap P80-S2 deferred). document-service validates the template's
    placeholders and the type/position combination on write."""

    history_position: Literal["before", "after"] = "after"
    stamp_enabled: bool = False
    stamp_type: Literal["text", "qr", "barcode"] = "qr"
    stamp_value_template: str = "{kennzeichen}"
    stamp_position: Literal[
        "diagonal-center", "top-left", "top-right", "bottom-left", "bottom-right"
    ] = "bottom-right"


class FederationConfigExport(BaseModel):
    """Version compatibility range for federated workflows (7.4, P13-S3) -
    7.4 verbatim: "This compatibility range is part of the already
    versioned configuration schema (7.3)". Before P13-S3 it only lived in
    `workflow-service`'s `Settings` (only changeable via container restart) -
    now a regular 7.3 category like any other."""

    version: str
    min_compatible_peer_version: str


class AdGroupRoleMappingExport(BaseModel):
    ad_group_name: str
    role_name: str


class AdGroupCompositeRuleExport(BaseModel):
    role_name: str
    ad_group_names: list[str]


class BrandingConfigExport(BaseModel):
    """Installation-level branding (7.3/8, P69-S2, ADR 0201) - all fields
    optional/nullable, mirroring `registry-service`'s own
    `BrandingConfigOut`. `None` means "use this build's static default,"
    a valid, common export value, not an omission."""

    product_name: str | None = None
    accent_color: str | None = None
    logo_url: str | None = None


class AccessibilityConfigExport(BaseModel):
    """The operator's part of the accessibility statement (P105-S25,
    ADR 0286), mirroring registry-service's `AccessibilityConfigOut`."""

    publisher: str | None = None
    contact_email: str | None = None
    contact_url: str | None = None
    conciliation_body: str | None = None
    conciliation_url: str | None = None
    reviewed_on: str | None = None


class IntegrationClientExport(BaseModel):
    """A Fachverfahren's machine client (P105-S28, ADR 0287): its metadata
    from auth-service, never a secret. Matched by `client_id` on import."""

    client_id: str
    name: str
    description: str = ""
    enabled: bool = True
    rate_limit: int = 1200
    auth_method: str = "client_secret"
    certificate: str | None = None


class WebhookSubscriptionExport(BaseModel):
    """A webhook subscription (P105-S33, ADR 0287 Decision 4), never its
    signing secret. Its owner travels as the connection's client id; on
    import it resolves to that installation's service account, so
    `integration_clients` comes first. Scope ids (folder, case) are an
    installation's own ids and only fit where those objects exist."""

    owner_client_id: str
    description: str = ""
    url: str
    event_types: list[str]
    scope_folder_id: str | None = None
    scope_object_type_id: int | None = None
    scope_case_id: str | None = None
    active: bool = True


class ValueListEntryExport(BaseModel):
    key: str
    label: str
    description: str = ""
    sort_order: int = 0
    active: bool = True


class ValueListExport(BaseModel):
    """A value list (P108-S3, ADR 0292) with all its entries, deactivated ones
    included. On import, matched by name and entries by key; nothing is
    deleted. Applied before `object_types`, whose `choice` attributes name
    it."""

    name: str
    description: str = ""
    entries: list[ValueListEntryExport] = []


class AuditRetentionExport(BaseModel):
    """Audit retention singleton (P107-S2, ADR 0291): the period in days per
    class (`None` = kept for good; a class left out keeps its default) and
    the event-type prefix rules. Floors and pinned event types are
    audit-service's own and don't travel."""

    periods: dict[str, int | None] = {}
    rules: list[dict] = []


class HandoverTargetExport(BaseModel):
    """A hand-over target (P107-S2), never its signing secret: a new HTTP
    target gets a fresh one the admin rotates to see. Object type and folder
    ids are an installation's own ids, as with `webhook_subscriptions`."""

    name: str
    description: str = ""
    transport: str
    url: str | None = None
    exchange_path: str | None = None
    allowed_object_type_ids: list[int] = []
    allowed_folder_ids: list[str] = []
    allowed_roles: list[str] = []
    active: bool = True


class AdGroupMappingsExport(BaseModel):
    """AD/Keycloak group -> role mapping config (4.4/7.3, Post-Roadmap
    Phase 39 Session 3, ADR 0153) - the other named scope cut from ADR
    0093 ("not part of config-service's export bundle"), closed this
    session. Mirrors `auth_service.schemas.AdGroupMappingConfigBundle`
    exactly (own copies here since `config-service` never imports another
    service's Pydantic models, same convention as every other category)."""

    mappings: list[AdGroupRoleMappingExport] = []
    composite_rules: list[AdGroupCompositeRuleExport] = []
    default_role_name: str | None = None


class DeletionReasonCatalogExport(BaseModel):
    """Deletion-reason catalog (5.6, ADR 0112) - admin-curated UX
    suggestions, not an enum constraint. A single, installation-wide
    singleton category (P80-S2) even though the underlying data is
    duplicated per-service today (`document-service` AND `folder-service`
    each hold their own `RetentionConfig.deletion_reason_catalog`, see
    `imports.apply_deletion_reason_catalogs`) - one category, fanned out to
    both owners, additively (a repeated import extends, never replaces,
    an installation's own existing entries)."""

    catalog: list[str] = []


class OrgUnitExport(BaseModel):
    """Org-unit group (ADR 0143's `Group.is_org_unit`) - upsert by `name`,
    like `roles`."""

    name: str
    description: str = ""


class OrgUnitRoleLinkExport(BaseModel):
    """Grants a role to every member of an org-unit group (P80-S2) - reuses
    the existing group-based RBAC resolution
    (`permission_service.repository._collect_effective_roles` already
    unions role assignments for `principal_type="group"`), no new
    resolution mechanism needed server-side. `resource_id` defaults to the
    installation root, like every other role assignment this package
    creates."""

    org_unit_name: str
    role_name: str
    resource_id: str = "root"


class PackageManifest(BaseModel):
    """Turns a raw `ConfigDocument` into a named, versioned
    **configuration package** (14.1, P17-S1) - e.g. the eGov configuration package
    (14.2). Purely descriptive (name/version/compatibility range/description/
    origin/license), no application logic of its own - `compatibility_range` is
    deliberately a free-form string (e.g. `">=1.0,<2.0"`), analogous to
    `FederationConfigExport.min_compatible_peer_version`: this service does not
    check it itself, it is pure information for the person applying a package
    (see the ADR for P17-S1 for the rationale why no automatic
    enforcement was built in). Optional on `ConfigDocument` - a
    document without `manifest` remains an ordinary 7.3 export/import as before
    P17-S1."""

    name: str
    version: str
    compatibility_range: str
    description: str = ""
    origin: str = ""
    license: str = ""


class ConfigDocument(BaseModel):
    schema_version: str = SCHEMA_VERSION
    exported_at: datetime
    manifest: PackageManifest | None = None
    object_types: list[ObjectTypeExport] | None = None
    workflows: list[WorkflowExport] | None = None
    dmn_definitions: list[DmnDefinitionExport] | None = None
    business_calendars: list[BusinessCalendarExport] | None = None
    roles: list[RoleExport] | None = None
    approval_config: list[ApprovalConfigExport] | None = None
    sensor_config: SensorConfigExport | None = None
    federation_config: FederationConfigExport | None = None
    # Keycloak realm roles (14.1, P17-S0 finding: `roles` above only covers
    # permission-service's DB-based roles, not Keycloak's separate
    # realm role system - e.g. `dms-poststelle`, 2.5). Plain name list,
    # not a `RoleExport`-like object: a Keycloak realm role has no
    # description/permission list in this project so far (see
    # `bootstrap._ensure_dms_admin_role`).
    realm_roles: list[str] | None = None
    ad_group_mappings: AdGroupMappingsExport | None = None
    branding_config: BrandingConfigExport | None = None
    accessibility_config: AccessibilityConfigExport | None = None
    integration_clients: list[IntegrationClientExport] | None = None
    webhook_subscriptions: list[WebhookSubscriptionExport] | None = None
    # P80-S2: two new exportable categories closing 14.2's remaining
    # structural gaps (deletion-reason defaults, org-unit->role linking).
    deletion_reason_catalogs: DeletionReasonCatalogExport | None = None
    org_units: list[OrgUnitExport] | None = None
    org_unit_role_links: list[OrgUnitRoleLinkExport] | None = None
    # P88-S7 (ADR 0252): alerting travels in packages, e.g. the shipped
    # `packages/monitoring-defaults`.
    alert_rules: list[AlertRuleExport] | None = None
    alert_downtime_windows: list[AlertDowntimeWindowExport] | None = None
    export_config: ExportConfigExport | None = None
    structure_config: StructureConfigExport | None = None
    folder_templates: list[FolderTemplateExport] | None = None
    audit_retention: AuditRetentionExport | None = None
    handover_targets: list[HandoverTargetExport] | None = None
    value_lists: list[ValueListExport] | None = None
    route_presets: list[RoutePresetExport] | None = None
    signing_authority_rules: list[SigningAuthorityRuleExport] | None = None
    aktenplan: list[AktenplanUnitExport] | None = None


class CategoryResult(BaseModel):
    created: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list[str] = []


class ImportResult(BaseModel):
    schema_version: str
    results: dict[str, CategoryResult]


class ImportActionResult(BaseModel):
    """Like `ForceReleaseResult` (document-service)/`RoleAssignmentActionResult`
    (permission-service) - `POST /config/import` can, since P17-S3, optionally be
    gated via the generic four-eyes mechanism (`config.import`, 14.2
    "Configuration Import"). `POST /config/fleet-import` remains
    deliberately ungated (see its docstring in `main.py`) and continues to
    return the plain `ImportResult`."""

    status: Literal["applied", "pending_approval"]
    result: ImportResult | None = None
    approval_request_id: str | None = None


class CategoryDelta(BaseModel):
    """Result of comparing a single category (7.5, P14-S1) - the
    four classifications 7.5 explicitly requires: only in the base instance,
    only in the compare instance, present in both but differing in content (with
    a detail view per differing attribute), identical. `differing` is keyed
    by display name (base instance raw value, see `compare.py`),
    with `{"base": ..., "compare": ...}` under each differing field."""

    only_in_base: list[str] = []
    only_in_compare: list[str] = []
    differing: dict[str, dict[str, dict[str, Any]]] = {}
    identical: list[str] = []


class CompareRequest(BaseModel):
    """`base` missing -> its own current live export is used as the base instance
    (use case "what would change if I import this document",
    7.5). `ignore_regex` is one pattern per category name, `"*"`
    sets the global default pattern (7.5: "configurable both globally and per
    category")."""

    base: ConfigDocument | None = None
    compare: ConfigDocument
    categories: list[str] | None = None
    ignore_regex: dict[str, str] | None = None


class CompareResult(BaseModel):
    schema_version: str
    base_exported_at: datetime
    compare_exported_at: datetime
    categories: dict[str, CategoryDelta]
