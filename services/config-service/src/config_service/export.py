"""Builds a `ConfigDocument` (7.3) by aggregating reads from the respective
owner services - config-service has no copy of this data of its own."""

from datetime import UTC, datetime

from config_service.clients import (
    AuditServiceClient,
    AuthServiceClient,
    IntegrationServiceClient,
    MonitoringServiceClient,
    ObjectTypeServiceClient,
    PermissionServiceClient,
    RegistryServiceClient,
    RetentionConfigClient,
    WorkflowServiceClient,
)
from config_service.schemas import (
    AccessibilityConfigExport,
    AdGroupMappingsExport,
    AktenplanUnitExport,
    AlertDowntimeWindowExport,
    AlertRuleExport,
    ApprovalConfigExport,
    AuditRetentionExport,
    BrandingConfigExport,
    BusinessCalendarExport,
    ConfigDocument,
    DeletionReasonCatalogExport,
    DmnDefinitionExport,
    ExportConfigExport,
    FederationConfigExport,
    FolderTemplateExport,
    FolderTemplateNodeExport,
    HandoverTargetExport,
    IntegrationClientExport,
    ObjectTypeExport,
    ObjectTypeLayoutExport,
    OrgUnitExport,
    OrgUnitRoleLinkExport,
    RoleExport,
    RoutePresetExport,
    SensorConfigExport,
    SigningAuthorityRuleExport,
    StructureConfigExport,
    ValueListEntryExport,
    ValueListExport,
    WebhookSubscriptionExport,
    WorkflowExport,
)

_LAYOUT_PURPOSES = ("display", "search", "upload")


async def export_value_lists(client: ObjectTypeServiceClient) -> list[ValueListExport]:
    result = []
    for summary in await client.list_value_lists():
        value_list = await client.get_value_list(summary["name"])
        result.append(
            ValueListExport(
                name=value_list["name"],
                description=value_list["description"],
                entries=[ValueListEntryExport(**e) for e in value_list["entries"]],
            )
        )
    return result


async def export_object_types(client: ObjectTypeServiceClient) -> list[ObjectTypeExport]:
    types = await client.list_object_types()
    result = []
    for object_type in types:
        layouts = []
        for purpose in _LAYOUT_PURPOSES:
            layout = await client.get_layout(object_type["id"], purpose)
            # Only export explicitly saved layouts, not "Smart Layouts" (2.2b)
            # derived generatively from the current attributes
            # - otherwise a reimport would permanently freeze a layout that was
            # deliberately being derived automatically until now.
            if layout.get("is_custom"):
                layouts.append(
                    ObjectTypeLayoutExport(
                        purpose=purpose,
                        rows=layout["rows"],
                        responsive_breakpoint_px=layout["responsive_breakpoint_px"],
                    )
                )
        result.append(
            ObjectTypeExport(
                name=object_type["name"],
                applies_to=object_type["applies_to"],
                attributes=object_type["attributes"],
                naming_constraints=object_type["naming_constraints"],
                conditions=object_type["conditions"],
                allowed_parent_types=object_type["allowed_parent_types"],
                status_transitions=object_type.get("status_transitions", []),
                icon=object_type["icon"],
                kennzeichen_format=object_type["kennzeichen_format"],
                kennzeichen_display_override=object_type["kennzeichen_display_override"],
                required_signature_level=object_type["required_signature_level"],
                default_retention_days=object_type["default_retention_days"],
                deletion_reason_required_override=object_type["deletion_reason_required_override"],
                default_archive_after_days=object_type["default_archive_after_days"],
                archive_encryption_enabled=object_type["archive_encryption_enabled"],
                classification_level=object_type["classification_level"],
                metadata_mappings=object_type.get("metadata_mappings", []),
                office_properties=object_type.get("office_properties", []),
                einvoice_default=object_type.get("einvoice_default", False),
                preservation=object_type.get("preservation", "off"),
                aussonderung_exempt=object_type.get("aussonderung_exempt", False),
                aussonderung_proposal=object_type.get("aussonderung_proposal"),
                requires_aktenplan_unit=object_type.get("requires_aktenplan_unit", False),
                allowed_child_folder_types=object_type.get("allowed_child_folder_types"),
                allowed_document_types=object_type.get("allowed_document_types"),
                default_child_folder_type=object_type.get("default_child_folder_type"),
                default_document_type=object_type.get("default_document_type"),
                children_from_template_only=object_type.get("children_from_template_only", False),
                layouts=layouts,
            )
        )
    return result


async def export_workflows(client: WorkflowServiceClient) -> list[WorkflowExport]:
    # Only the respective LATEST version per process family (`GET /process-definitions`
    # without a `name` filter already delivers exactly that) - a reimport is meant to
    # transfer the current state, not reconstruct the
    # complete version history (workflow-service already versions
    # automatically on re-upload anyway, see docs/services/workflow-service.md
    # "Versioning").
    definitions = await client.list_latest_process_definitions()
    result = []
    for definition in definitions:
        detail = await client.get_process_definition(definition["id"])
        result.append(WorkflowExport(name=definition["name"], bpmn_xml=detail["bpmn_xml"]))
    return result


async def export_dmn_definitions(client: WorkflowServiceClient) -> list[DmnDefinitionExport]:
    """Like `export_workflows`: only the respective latest version per DMN family
    (`GET /dmn-definitions` without a `name` filter already delivers exactly that)."""
    definitions = await client.list_latest_dmn_definitions()
    result = []
    for definition in definitions:
        detail = await client.get_dmn_definition(definition["id"])
        result.append(DmnDefinitionExport(name=definition["name"], dmn_xml=detail["dmn_xml"]))
    return result


async def export_business_calendars(client: WorkflowServiceClient) -> list[BusinessCalendarExport]:
    calendars = await client.list_business_calendars()
    return [
        BusinessCalendarExport(
            name=c["name"], non_working_dates=c["non_working_dates"], is_default=c["is_default"]
        )
        for c in calendars
    ]


async def export_roles(client: PermissionServiceClient) -> list[RoleExport]:
    roles = await client.list_roles()
    return [
        RoleExport(name=r["name"], description=r["description"], permissions=r["permissions"])
        for r in roles
    ]


async def export_approval_config(client: PermissionServiceClient) -> list[ApprovalConfigExport]:
    configs = await client.list_approval_configs()
    return [
        ApprovalConfigExport(
            action_type=c["action_type"],
            requires_approval=c["requires_approval"],
            required_permission=c.get("required_permission"),
            recipient_role=c.get("recipient_role"),
        )
        for c in configs
    ]


async def export_sensor_config(client: MonitoringServiceClient) -> SensorConfigExport:
    config = await client.get_sensor_config()
    return SensorConfigExport(
        global_default=config["global_default"], overrides=config["overrides"]
    )


async def export_alert_rules(client: MonitoringServiceClient) -> list[AlertRuleExport]:
    fields = AlertRuleExport.model_fields
    return [
        AlertRuleExport(**{k: v for k, v in rule.items() if k in fields})
        for rule in await client.list_alert_rules()
    ]


async def export_alert_downtime_windows(
    client: MonitoringServiceClient,
) -> list[AlertDowntimeWindowExport]:
    """Rule ids are translated to rule names (see `AlertDowntimeWindowExport`);
    an id with no rule left behind is dropped, it would match nothing."""
    names_by_id = {rule["id"]: rule["name"] for rule in await client.list_alert_rules()}
    result = []
    for window in await client.list_downtime_windows():
        rule_ids = window.get("rule_ids")
        result.append(
            AlertDowntimeWindowExport(
                name=window["name"],
                starts_at=window.get("starts_at"),
                ends_at=window.get("ends_at"),
                weekdays=window.get("weekdays"),
                daily_start=window.get("daily_start"),
                daily_end=window.get("daily_end"),
                rule_names=None
                if rule_ids is None
                else [names_by_id[i] for i in rule_ids if i in names_by_id],
                enabled=window.get("enabled", True),
            )
        )
    return result


def _template_node_to_export(node: dict, type_names: dict[int, str]) -> FolderTemplateNodeExport:
    type_id = node.get("object_type_id")
    return FolderTemplateNodeExport(
        name=node["name"],
        # A type deleted since the template was saved exports as untyped.
        object_type=type_names.get(type_id) if type_id is not None else None,
        children=[_template_node_to_export(c, type_names) for c in node.get("children") or []],
    )


async def export_folder_templates(
    folder_client: RetentionConfigClient, object_type_client: ObjectTypeServiceClient
) -> list[FolderTemplateExport]:
    type_names = {t["id"]: t["name"] for t in await object_type_client.list_object_types()}
    result = []
    for summary in await folder_client.list_folder_templates():
        template = await folder_client.get_folder_template(summary["id"])
        result.append(
            FolderTemplateExport(
                name=template["name"],
                description=template.get("description"),
                structure=_template_node_to_export(template["structure"], type_names),
            )
        )
    return result


async def export_structure_config(client: ObjectTypeServiceClient) -> StructureConfigExport:
    config = await client.get_structure_config()
    return StructureConfigExport(**{k: config[k] for k in StructureConfigExport.model_fields})


async def export_export_config(client: RetentionConfigClient) -> ExportConfigExport:
    config = await client.get_export_config()
    return ExportConfigExport(**{k: config[k] for k in ExportConfigExport.model_fields})


async def export_federation_config(client: WorkflowServiceClient) -> FederationConfigExport:
    config = await client.get_federation_config()
    return FederationConfigExport(
        version=config["version"],
        min_compatible_peer_version=config["min_compatible_peer_version"],
    )


async def export_accessibility_config(
    client: RegistryServiceClient,
) -> AccessibilityConfigExport:
    config = await client.get_accessibility_config()
    return AccessibilityConfigExport(
        **{k: config.get(k) for k in AccessibilityConfigExport.model_fields}
    )


async def export_branding_config(client: RegistryServiceClient) -> BrandingConfigExport:
    config = await client.get_branding_config()
    return BrandingConfigExport(
        product_name=config["product_name"],
        accent_color=config["accent_color"],
        logo_url=config["logo_url"],
    )


async def export_realm_roles(client: AuthServiceClient) -> list[str]:
    return await client.list_realm_roles()


async def export_integration_clients(client: AuthServiceClient) -> list[IntegrationClientExport]:
    return [IntegrationClientExport(**c) for c in await client.export_integration_clients()]


async def export_webhook_subscriptions(
    client: IntegrationServiceClient, auth_client: AuthServiceClient
) -> list[WebhookSubscriptionExport]:
    """By client id; a subscription whose connection is gone has no owner to
    travel with and stays behind."""
    client_of = {v: k for k, v in (await auth_client.integration_client_principals()).items()}
    result = []
    for entry in await client.export_subscriptions():
        owner = client_of.get(entry.pop("owner_principal"))
        if owner is not None:
            result.append(WebhookSubscriptionExport(owner_client_id=owner, **entry))
    return result


async def export_audit_retention(client: AuditServiceClient) -> AuditRetentionExport:
    """Every class's current period (the permanent class has none) and the
    installation's own rules - a full picture, so the import is a replace."""
    config = await client.get_retention()
    return AuditRetentionExport(
        # audit-service ignores the permanent class's entry on the way back.
        periods={c["name"]: c["days"] for c in config["classes"]},
        rules=config["rules"],
    )


async def export_handover_targets(client: IntegrationServiceClient) -> list[HandoverTargetExport]:
    return [HandoverTargetExport(**t) for t in await client.export_targets()]


async def export_ad_group_mappings(client: AuthServiceClient) -> AdGroupMappingsExport:
    bundle = await client.get_ad_group_mapping_config()
    return AdGroupMappingsExport(
        mappings=bundle["mappings"],
        composite_rules=bundle["composite_rules"],
        default_role_name=bundle["default_role_name"],
    )


async def export_deletion_reason_catalogs(
    document_client: RetentionConfigClient, folder_client: RetentionConfigClient
) -> DeletionReasonCatalogExport:
    """Union of both owner services' catalogs (P80-S2) - an export is meant
    to capture "what reasons does this installation offer today," and the
    two services' catalogs are expected to be kept in lockstep by this very
    category's own apply logic (`imports.apply_deletion_reason_catalogs`),
    so a union rather than picking one arbitrary owner is the more honest
    round-trip."""
    document_reasons = (await document_client.get_retention_config())["deletion_reason_catalog"]
    folder_reasons = (await folder_client.get_retention_config())["deletion_reason_catalog"]
    merged: list[str] = []
    for reason in document_reasons + folder_reasons:
        if reason not in merged:
            merged.append(reason)
    return DeletionReasonCatalogExport(catalog=merged)


async def export_org_units(client: PermissionServiceClient) -> list[OrgUnitExport]:
    groups = await client.list_groups()
    return [
        OrgUnitExport(name=g["name"], description=g["description"])
        for g in groups
        if g["is_org_unit"]
    ]


async def export_org_unit_role_links(
    client: PermissionServiceClient,
) -> list[OrgUnitRoleLinkExport]:
    groups_by_id = {g["id"]: g for g in await client.list_groups() if g["is_org_unit"]}
    roles_by_id = {r["id"]: r for r in await client.list_roles()}
    assignments = await client.list_role_assignments()
    result = []
    for assignment in assignments:
        if assignment["principal_type"] != "group":
            continue
        group = groups_by_id.get(assignment["principal_id"])
        role = roles_by_id.get(assignment["role_id"])
        if group is None or role is None:
            continue
        result.append(
            OrgUnitRoleLinkExport(
                org_unit_name=group["name"],
                role_name=role["name"],
                resource_id=assignment["resource_id"],
            )
        )
    return result


async def export_route_presets(client: WorkflowServiceClient) -> list[RoutePresetExport]:
    """P109-S4b (ADR 0293): the route presets, by name."""
    return [
        RoutePresetExport(name=p["name"], description=p.get("description"), steps=p["steps"])
        for p in await client.list_route_presets()
    ]


async def export_signing_rules(
    client: PermissionServiceClient, object_type_client: ObjectTypeServiceClient
) -> list[SigningAuthorityRuleExport]:
    """P109-S4b (ADR 0293): the signing authority rules, with the document
    type by name - ids are local to an installation."""
    names = {t["id"]: t["name"] for t in await object_type_client.list_object_types()}
    return [
        SigningAuthorityRuleExport(
            object_type=names.get(rule["object_type_id"], str(rule["object_type_id"]))
            if rule["object_type_id"] is not None
            else None,
            kinds=sorted(rule["kinds"]),
            principal_type=rule["principal_type"],
            principal_name=rule["principal_name"],
            reserved=rule["reserved"],
            note=rule.get("note") or "",
        )
        for rule in await client.list_signing_rules()
    ]


async def export_aktenplan(client: ObjectTypeServiceClient) -> list[AktenplanUnitExport]:
    """P109-S5: the released plan, parents by Kennzeichen, folder types by name."""
    units = await client.released_aktenplan_units()
    if not units:
        return []
    kennzeichen = {u["unit_id"]: u["kennzeichen"] for u in units}
    type_names = {t["id"]: t["name"] for t in await client.list_object_types()}
    return [
        AktenplanUnitExport(
            kennzeichen=u["kennzeichen"],
            title=u["title"],
            parent_kennzeichen=kennzeichen.get(u["parent_unit_id"]),
            description=u.get("description") or "",
            aussonderungsart=u.get("aussonderungsart"),
            retention_years=u.get("retention_years"),
            default_folder_type=type_names.get(u.get("default_folder_type_id")),
            stillgelegt=u.get("stillgelegt", False),
        )
        for u in units
    ]


async def build_export(
    *,
    categories: set[str],
    object_type_client: ObjectTypeServiceClient,
    workflow_client: WorkflowServiceClient,
    permission_client: PermissionServiceClient,
    monitoring_client: MonitoringServiceClient,
    auth_client: AuthServiceClient,
    registry_client: RegistryServiceClient,
    document_client: RetentionConfigClient,
    folder_client: RetentionConfigClient,
    integration_client: IntegrationServiceClient | None = None,
    audit_client: AuditServiceClient | None = None,
) -> ConfigDocument:
    doc = ConfigDocument(exported_at=datetime.now(UTC))
    if "value_lists" in categories:
        doc.value_lists = await export_value_lists(object_type_client)
    if "object_types" in categories:
        doc.object_types = await export_object_types(object_type_client)
    if "workflows" in categories:
        doc.workflows = await export_workflows(workflow_client)
    if "dmn_definitions" in categories:
        doc.dmn_definitions = await export_dmn_definitions(workflow_client)
    if "business_calendars" in categories:
        doc.business_calendars = await export_business_calendars(workflow_client)
    if "roles" in categories:
        doc.roles = await export_roles(permission_client)
    if "approval_config" in categories:
        doc.approval_config = await export_approval_config(permission_client)
    if "sensor_config" in categories:
        doc.sensor_config = await export_sensor_config(monitoring_client)
    if "federation_config" in categories:
        doc.federation_config = await export_federation_config(workflow_client)
    if "realm_roles" in categories:
        doc.realm_roles = await export_realm_roles(auth_client)
    if "ad_group_mappings" in categories:
        doc.ad_group_mappings = await export_ad_group_mappings(auth_client)
    if "integration_clients" in categories:
        doc.integration_clients = await export_integration_clients(auth_client)
    if "webhook_subscriptions" in categories and integration_client is not None:
        doc.webhook_subscriptions = await export_webhook_subscriptions(
            integration_client, auth_client
        )
    if "branding_config" in categories:
        doc.branding_config = await export_branding_config(registry_client)
    if "accessibility_config" in categories:
        doc.accessibility_config = await export_accessibility_config(registry_client)
    if "deletion_reason_catalogs" in categories:
        doc.deletion_reason_catalogs = await export_deletion_reason_catalogs(
            document_client, folder_client
        )
    if "org_units" in categories:
        doc.org_units = await export_org_units(permission_client)
    if "org_unit_role_links" in categories:
        doc.org_unit_role_links = await export_org_unit_role_links(permission_client)
    if "alert_rules" in categories:
        doc.alert_rules = await export_alert_rules(monitoring_client)
    if "alert_downtime_windows" in categories:
        doc.alert_downtime_windows = await export_alert_downtime_windows(monitoring_client)
    if "export_config" in categories:
        doc.export_config = await export_export_config(document_client)
    if "structure_config" in categories:
        doc.structure_config = await export_structure_config(object_type_client)
    if "folder_templates" in categories:
        doc.folder_templates = await export_folder_templates(folder_client, object_type_client)
    if "audit_retention" in categories and audit_client is not None:
        doc.audit_retention = await export_audit_retention(audit_client)
    if "handover_targets" in categories and integration_client is not None:
        doc.handover_targets = await export_handover_targets(integration_client)
    if "aktenplan" in categories:
        doc.aktenplan = await export_aktenplan(object_type_client)
    if "route_presets" in categories:
        doc.route_presets = await export_route_presets(workflow_client)
    if "signing_authority_rules" in categories:
        doc.signing_authority_rules = await export_signing_rules(
            permission_client, object_type_client
        )
    return doc
