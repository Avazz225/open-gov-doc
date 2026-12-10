"""Thin HTTP clients against the services whose configuration is exported/
imported (7.3) - config-service has no Postgres schema of its own,
each category reads/writes directly at its respective owner service
(domain owner principle, no duplicating another service's data)."""

from urllib.parse import quote

import httpx


class RefusedError(RuntimeError):
    """The target service refused an entry; the message is its reason."""


def _raise_with_detail(response: httpx.Response) -> None:
    """A refused entry names the service's reason (P102-S4: a broken
    computed-attribute expression in a package says which attribute and
    why), not just the HTTP status."""
    if response.status_code < 400:
        return
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if response.status_code < 500 and isinstance(detail, str):
        raise RefusedError(detail)
    response.raise_for_status()


class ObjectTypeServiceClient:
    # Post-Roadmap Phase 38 Session 3: `POST`/`PUT /object-types` and `PUT
    # .../layouts/{purpose}` now require `admin.object_config` - same fixed
    # service identity `WorkflowServiceClient` below already asserts for
    # the identical capability on workflow-service (already granted to
    # this exact principal, no new role grant needed).
    _CONFIG_ADMIN_PRINCIPAL_ID = "config-service"

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=30.0,
            headers={"X-DMS-Principal": self._CONFIG_ADMIN_PRINCIPAL_ID},
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def list_object_types(self) -> list[dict]:
        response = await self._client.get("/object-types")
        response.raise_for_status()
        return response.json()

    async def get_layout(self, object_type_id: int, purpose: str) -> dict:
        response = await self._client.get(f"/object-types/{object_type_id}/layouts/{purpose}")
        response.raise_for_status()
        return response.json()

    # `aktenplan` (P109-S5, ADR 0293).
    async def released_aktenplan_units(self) -> list[dict]:
        response = await self._client.get("/aktenplan/released/units")
        response.raise_for_status()
        return response.json()

    async def import_aktenplan_units(self, units: list[dict]) -> dict:
        response = await self._client.post("/aktenplan/draft/package-import", json={"units": units})
        _raise_with_detail(response)
        return response.json()

    async def create_object_type(self, payload: dict) -> dict:
        response = await self._client.post("/object-types", json=payload)
        _raise_with_detail(response)
        return response.json()

    async def update_object_type(self, object_type_id: int, payload: dict) -> dict:
        response = await self._client.put(f"/object-types/{object_type_id}", json=payload)
        _raise_with_detail(response)
        return response.json()

    async def put_layout(self, object_type_id: int, purpose: str, payload: dict) -> dict:
        response = await self._client.put(
            f"/object-types/{object_type_id}/layouts/{purpose}", json=payload
        )
        response.raise_for_status()
        return response.json()

    # `structure_config` (P91-S2a, ADR 0255) - the filing-structure singleton.
    async def get_structure_config(self) -> dict:
        response = await self._client.get("/structure-config")
        response.raise_for_status()
        return response.json()

    async def put_structure_config(self, payload: dict) -> dict:
        response = await self._client.put("/structure-config", json=payload)
        response.raise_for_status()
        return response.json()

    # `value_lists` (P108-S3, ADR 0292) - catalogues for `choice` attributes.
    async def list_value_lists(self) -> list[dict]:
        response = await self._client.get("/value-lists")
        response.raise_for_status()
        return response.json()

    async def get_value_list(self, name: str) -> dict:
        response = await self._client.get(f"/value-lists/{quote(name, safe='')}")
        response.raise_for_status()
        return response.json()

    async def create_value_list(self, payload: dict) -> dict:
        response = await self._client.post("/value-lists", json=payload)
        _raise_with_detail(response)
        return response.json()

    async def update_value_list(self, name: str, description: str) -> dict:
        response = await self._client.put(
            f"/value-lists/{quote(name, safe='')}", json={"description": description}
        )
        _raise_with_detail(response)
        return response.json()

    async def put_value_list_entry(self, name: str, key: str, payload: dict) -> dict:
        response = await self._client.put(
            f"/value-lists/{quote(name, safe='')}/entries/{quote(key, safe='')}", json=payload
        )
        _raise_with_detail(response)
        return response.json()


class WorkflowServiceClient:
    _CONFIG_ADMIN_PRINCIPAL_ID = "config-service"

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=30.0,
            headers={"X-DMS-Principal": self._CONFIG_ADMIN_PRINCIPAL_ID},
        )

    async def close(self) -> None:
        await self._client.aclose()

    # `route_presets` (P109-S4b, ADR 0293).
    async def list_route_presets(self) -> list[dict]:
        response = await self._client.get("/route-presets")
        response.raise_for_status()
        return response.json()

    async def put_route_preset(self, name: str, payload: dict) -> dict:
        response = await self._client.put(f"/route-presets/{quote(name, safe='')}", json=payload)
        _raise_with_detail(response)
        return response.json()

    async def list_latest_process_definitions(self) -> list[dict]:
        response = await self._client.get("/process-definitions")
        response.raise_for_status()
        return response.json()

    async def get_process_definition(self, definition_id: int) -> dict:
        response = await self._client.get(f"/process-definitions/{definition_id}")
        response.raise_for_status()
        return response.json()

    async def create_process_definition(self, *, name: str, bpmn_xml: str) -> dict:
        response = await self._client.post(
            "/process-definitions",
            data={"name": name},
            files={"bpmn_xml": ("process.bpmn", bpmn_xml, "application/xml")},
        )
        response.raise_for_status()
        return response.json()

    async def list_latest_dmn_definitions(self) -> list[dict]:
        response = await self._client.get("/dmn-definitions")
        response.raise_for_status()
        return response.json()

    async def get_dmn_definition(self, dmn_definition_id: int) -> dict:
        response = await self._client.get(f"/dmn-definitions/{dmn_definition_id}")
        response.raise_for_status()
        return response.json()

    async def create_dmn_definition(self, *, name: str, dmn_xml: str) -> dict:
        response = await self._client.post(
            "/dmn-definitions",
            data={"name": name},
            files={"dmn_xml": ("decision.dmn", dmn_xml, "application/xml")},
        )
        response.raise_for_status()
        return response.json()

    async def list_business_calendars(self) -> list[dict]:
        response = await self._client.get("/business-calendars")
        response.raise_for_status()
        return response.json()

    async def create_business_calendar(
        self, *, name: str, non_working_dates: list[str], is_default: bool
    ) -> dict:
        response = await self._client.post(
            "/business-calendars",
            json={"name": name, "non_working_dates": non_working_dates, "is_default": is_default},
        )
        response.raise_for_status()
        return response.json()

    async def update_business_calendar(
        self,
        business_calendar_id: int,
        *,
        name: str,
        non_working_dates: list[str],
        is_default: bool,
    ) -> dict:
        response = await self._client.put(
            f"/business-calendars/{business_calendar_id}",
            json={"name": name, "non_working_dates": non_working_dates, "is_default": is_default},
        )
        response.raise_for_status()
        return response.json()

    async def get_federation_config(self) -> dict:
        """7.4/P13-S3: version compatibility range - ungated on the
        target side, see `docs/services/workflow-service.md` "Federation"."""
        response = await self._client.get("/federation/config")
        response.raise_for_status()
        return response.json()

    async def put_federation_config(
        self, *, version: str, min_compatible_peer_version: str
    ) -> dict:
        response = await self._client.put(
            "/federation/config",
            json={"version": version, "min_compatible_peer_version": min_compatible_peer_version},
        )
        response.raise_for_status()
        return response.json()


class PermissionServiceClient:
    ROOT_RESOURCE_ID = "root"
    # Self-gating (Post-Roadmap Phase 19 Session 6, ADR 0071) - `POST`/
    # `PUT /roles` have required `admin.user_management` since then. config-service
    # already assigns itself this capability during its own bootstrap
    # (`main.py._REQUIRED_ROLE_NAMES`, among others "domain-admin-users") - this
    # client, however, did not previously send an `X-DMS-Principal` header
    # (unlike its sibling clients in this file), and would therefore have
    # failed the new check despite holding the permission.
    _CONFIG_ADMIN_PRINCIPAL_ID = "config-service"

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=30.0,
            headers={"X-DMS-Principal": self._CONFIG_ADMIN_PRINCIPAL_ID},
        )

    async def close(self) -> None:
        await self._client.aclose()

    # `signing_authority_rules` (P109-S4b, ADR 0293): no update endpoint -
    # a changed rule is replaced.
    async def list_signing_rules(self) -> list[dict]:
        response = await self._client.get("/signing-authority/rules")
        response.raise_for_status()
        return response.json()

    async def create_signing_rule(self, payload: dict) -> dict:
        response = await self._client.post("/signing-authority/rules", json=payload)
        _raise_with_detail(response)
        return response.json()

    async def delete_signing_rule(self, rule_id: str) -> None:
        response = await self._client.delete(f"/signing-authority/rules/{rule_id}")
        _raise_with_detail(response)

    async def has_permission(self, principal_id: str, permission: str) -> bool:
        response = await self._client.get(
            f"/effective-permissions/{principal_id}/{self.ROOT_RESOURCE_ID}"
        )
        response.raise_for_status()
        return permission in response.json()["permissions"]

    async def list_roles(self) -> list[dict]:
        response = await self._client.get("/roles")
        response.raise_for_status()
        return response.json()

    async def create_role(self, *, name: str, description: str, permissions: list[str]) -> dict:
        response = await self._client.post(
            "/roles", json={"name": name, "description": description, "permissions": permissions}
        )
        response.raise_for_status()
        return response.json()

    async def update_role(self, role_id: int, *, description: str, permissions: list[str]) -> dict:
        response = await self._client.put(
            f"/roles/{role_id}", json={"description": description, "permissions": permissions}
        )
        response.raise_for_status()
        return response.json()

    async def list_approval_configs(self) -> list[dict]:
        response = await self._client.get("/approval-config")
        response.raise_for_status()
        return response.json()

    async def put_approval_config(
        self, action_type: str, *, requires_approval: bool, **optional: str | None
    ) -> dict:
        """`optional` may hold `required_permission`/`recipient_role` (P90-S3);
        permission-service changes only the fields that are sent."""
        response = await self._client.put(
            f"/approval-config/{action_type}",
            json={"requires_approval": requires_approval, **optional},
        )
        response.raise_for_status()
        return response.json()

    async def list_groups(self) -> list[dict]:
        response = await self._client.get("/groups")
        response.raise_for_status()
        return response.json()

    async def create_group(self, *, name: str, description: str, is_org_unit: bool) -> dict:
        response = await self._client.post(
            "/groups",
            json={"name": name, "description": description, "is_org_unit": is_org_unit},
        )
        response.raise_for_status()
        return response.json()

    async def set_group_org_unit(self, group_id: str, is_org_unit: bool) -> dict:
        response = await self._client.patch(
            f"/groups/{group_id}", json={"is_org_unit": is_org_unit}
        )
        response.raise_for_status()
        return response.json()

    async def list_role_assignments(self) -> list[dict]:
        response = await self._client.get("/role-assignments")
        response.raise_for_status()
        return response.json()

    async def create_role_assignment(
        self, *, principal_type: str, principal_id: str, role_id: int, resource_id: str
    ) -> dict:
        response = await self._client.post(
            "/role-assignments",
            json={
                "principal_type": principal_type,
                "principal_id": principal_id,
                "role_id": role_id,
                "resource_id": resource_id,
            },
        )
        response.raise_for_status()
        return response.json()


class RetentionConfigClient:
    """Shared client shape for `document-service`/`folder-service`'s
    identical `GET`/`PUT /retention-config` (P80-S2) - the deletion-reason
    catalog is duplicated per-service (ADR 0112), so this one class is
    instantiated twice with different base URLs rather than writing two
    near-identical client classes."""

    _CONFIG_ADMIN_PRINCIPAL_ID = "config-service"

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=30.0,
            headers={"X-DMS-Principal": self._CONFIG_ADMIN_PRINCIPAL_ID},
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def get_retention_config(self) -> dict:
        response = await self._client.get("/retention-config")
        response.raise_for_status()
        return response.json()

    async def put_retention_config(
        self,
        *,
        deletion_reason_required: bool,
        reminder_lead_days: int | None,
        deletion_reason_catalog: list[str],
    ) -> dict:
        response = await self._client.put(
            "/retention-config",
            json={
                "deletion_reason_required": deletion_reason_required,
                "reminder_lead_days": reminder_lead_days,
                "deletion_reason_catalog": deletion_reason_catalog,
            },
        )
        response.raise_for_status()
        return response.json()

    # `folder_templates` (P91-S2b, ADR 0255) - folder-service only. Writes
    # need `admin.object_config`.

    async def list_folder_templates(self) -> list[dict]:
        response = await self._client.get("/folder-templates")
        response.raise_for_status()
        return response.json()

    async def get_folder_template(self, template_id: str) -> dict:
        response = await self._client.get(f"/folder-templates/{template_id}")
        response.raise_for_status()
        return response.json()

    async def create_folder_template(self, payload: dict) -> dict:
        response = await self._client.post("/folder-templates", json=payload)
        response.raise_for_status()
        return response.json()

    async def update_folder_template(self, template_id: str, payload: dict) -> dict:
        response = await self._client.put(f"/folder-templates/{template_id}", json=payload)
        response.raise_for_status()
        return response.json()

    # `export_config` (P89-S3) - document-service only; folder-service has no
    # export config. `PUT` needs `admin.document_config`.

    async def get_export_config(self) -> dict:
        response = await self._client.get("/export-config")
        response.raise_for_status()
        return response.json()

    async def put_export_config(self, payload: dict) -> dict:
        response = await self._client.put("/export-config", json=payload)
        response.raise_for_status()
        return response.json()


class AuthServiceClient:
    """For the `realm_roles` category (14.1, P17-S1) - Keycloak realm roles
    live in `auth-service`, not in `permission-service` (see `roles`
    above)."""

    _CONFIG_ADMIN_PRINCIPAL_ID = "config-service"

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=30.0,
            headers={"X-DMS-Principal": self._CONFIG_ADMIN_PRINCIPAL_ID},
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def list_realm_roles(self) -> list[str]:
        response = await self._client.get("/realm-roles")
        response.raise_for_status()
        return [role["name"] for role in response.json()]

    async def create_realm_roles(self, names: list[str]) -> None:
        response = await self._client.post("/realm-roles", json={"names": names})
        response.raise_for_status()

    async def get_ad_group_mapping_config(self) -> dict:
        """For the `ad_group_mappings` category (4.4/7.3, Post-Roadmap
        Phase 39 Session 3, ADR 0153) - closes ADR 0093's other named
        scope cut."""
        response = await self._client.get("/ad-group-mapping-config")
        response.raise_for_status()
        return response.json()

    async def import_ad_group_mapping_config(self, bundle: dict) -> None:
        response = await self._client.post("/ad-group-mapping-config/import", json=bundle)
        response.raise_for_status()

    async def export_integration_clients(self) -> list[dict]:
        """For the `integration_clients` category (P105-S28): metadata only."""
        response = await self._client.get("/integration-clients/export")
        response.raise_for_status()
        return response.json()

    async def import_integration_clients(self, entries: list[dict]) -> dict:
        response = await self._client.post("/integration-clients/import", json=entries)
        response.raise_for_status()
        return response.json()

    async def integration_client_principals(self) -> dict[str, str]:
        """client id -> service account id (P105-S33): webhook subscriptions
        travel by client id, the service account's id is per installation."""
        response = await self._client.get("/integration-clients/principals")
        response.raise_for_status()
        return {c["client_id"]: c["principal_id"] for c in response.json() if c["principal_id"]}


class IntegrationServiceClient:
    """For the `webhook_subscriptions` category (P105-S33, ADR 0287): the
    subscriptions without their signing secrets."""

    _CONFIG_ADMIN_PRINCIPAL_ID = "config-service"

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=30.0,
            headers={"X-DMS-Principal": self._CONFIG_ADMIN_PRINCIPAL_ID},
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def export_subscriptions(self) -> list[dict]:
        response = await self._client.get("/webhooks/subscriptions/export")
        response.raise_for_status()
        return response.json()

    async def import_subscriptions(self, entries: list[dict]) -> dict:
        response = await self._client.post("/webhooks/subscriptions/import", json=entries)
        response.raise_for_status()
        return response.json()

    async def export_targets(self) -> list[dict]:
        response = await self._client.get("/handover/targets/export")
        response.raise_for_status()
        return response.json()

    async def import_targets(self, entries: list[dict]) -> dict:
        response = await self._client.post("/handover/targets/import", json=entries)
        response.raise_for_status()
        return response.json()


class AuditServiceClient:
    """For the `audit_retention` category (P107-S2, ADR 0291): reads and
    replaces the retention configuration as `config-service`, which holds
    `domain-admin-audit-retention` (`audit.retention`) for it."""

    _CONFIG_ADMIN_PRINCIPAL_ID = "config-service"

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=30.0,
            headers={"X-DMS-Principal": self._CONFIG_ADMIN_PRINCIPAL_ID},
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def get_retention(self) -> dict:
        response = await self._client.get("/retention")
        response.raise_for_status()
        return response.json()

    async def put_retention(self, payload: dict) -> dict:
        response = await self._client.put("/retention", json=payload)
        _raise_with_detail(response)
        return response.json()


class MonitoringServiceClient:
    _CONFIG_ADMIN_PRINCIPAL_ID = "config-service"

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=30.0,
            headers={"X-DMS-Principal": self._CONFIG_ADMIN_PRINCIPAL_ID},
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def get_sensor_config(self) -> dict:
        response = await self._client.get("/sensor-config")
        response.raise_for_status()
        return response.json()

    async def put_global(self, enabled: bool) -> dict:
        # `PUT /sensor-config/global`/`.../{sensor_name}` require
        # `admin.monitoring` (P11-S1) - `X-DMS-Principal` is already set in the
        # constructor, see `main.py`'s bootstrap of the
        # `domain-admin-monitoring` role for the same principal.
        response = await self._client.put("/sensor-config/global", json={"enabled": enabled})
        response.raise_for_status()
        return response.json()

    async def put_override(self, sensor_name: str, enabled: bool) -> dict:
        response = await self._client.put(
            f"/sensor-config/{sensor_name}", json={"enabled": enabled}
        )
        response.raise_for_status()
        return response.json()

    # Alerting (P88-S7, ADR 0252) - writes need `admin.monitoring`, which the
    # same principal already holds for the sensor configuration above.

    async def list_alert_rules(self) -> list[dict]:
        response = await self._client.get("/alert-rules")
        response.raise_for_status()
        return response.json()

    async def create_alert_rule(self, payload: dict) -> dict:
        response = await self._client.post("/alert-rules", json=payload)
        response.raise_for_status()
        return response.json()

    async def update_alert_rule(self, rule_id: str, payload: dict) -> dict:
        response = await self._client.put(f"/alert-rules/{rule_id}", json=payload)
        response.raise_for_status()
        return response.json()

    async def list_downtime_windows(self) -> list[dict]:
        response = await self._client.get("/downtime-windows")
        response.raise_for_status()
        return response.json()

    async def create_downtime_window(self, payload: dict) -> dict:
        response = await self._client.post("/downtime-windows", json=payload)
        response.raise_for_status()
        return response.json()

    async def update_downtime_window(self, window_id: str, payload: dict) -> dict:
        response = await self._client.put(f"/downtime-windows/{window_id}", json=payload)
        response.raise_for_status()
        return response.json()


class RegistryServiceClient:
    """P69-S2/ADR 0201: `branding_config` category, `registry-service`'s
    first ever RBAC-gated endpoint. `PUT /installation/branding` requires
    `admin.object_config` (registry-service reuses the same capability
    `WorkflowServiceClient` above already relies on) - the existing
    `domain-admin-config` bootstrap grant for `_CONFIG_ADMIN_PRINCIPAL_ID`
    already covers this, no new role needed."""

    _CONFIG_ADMIN_PRINCIPAL_ID = "config-service"

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=30.0,
            headers={"X-DMS-Principal": self._CONFIG_ADMIN_PRINCIPAL_ID},
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def get_branding_config(self) -> dict:
        response = await self._client.get("/installation/branding")
        response.raise_for_status()
        return response.json()

    async def get_accessibility_config(self) -> dict:
        response = await self._client.get("/installation/accessibility")
        response.raise_for_status()
        return response.json()

    async def put_accessibility_config(self, values: dict) -> dict:
        response = await self._client.put("/installation/accessibility", json=values)
        response.raise_for_status()
        return response.json()

    async def put_branding_config(
        self, *, product_name: str | None, accent_color: str | None, logo_url: str | None
    ) -> dict:
        response = await self._client.put(
            "/installation/branding",
            json={
                "product_name": product_name,
                "accent_color": accent_color,
                "logo_url": logo_url,
            },
        )
        response.raise_for_status()
        return response.json()
