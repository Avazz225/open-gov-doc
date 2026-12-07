"""HTTP client against the gateway of a managed installation (3a) - always
via ``{gateway_base_url}/api/{service}/...``, never an internal container
address, so that an incoming delivery respects the same maintenance-mode/
rate-limit logic as any other request (same principle as `workflow_service`'s
``callback_base_url`` to the Federation Hub, ADR 0028).

Touches only `registry-service` (identity, replica summary since P87-S3), `license-service` (license
status/installation) and `config-service` (configuration import) - never
`document-service`/`folder-service`. This is a literal concept requirement
(3a: "However, this service has no access to document contents of individual
installations, only to their license/status reports")."""

import httpx


class AgentError(Exception):
    """Network error or non-2xx response from a managed installation."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class FleetAgentClient:
    def __init__(
        self,
        *,
        gateway_base_url: str,
        fleet_agent_api_key: str,
        timeout: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=gateway_base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {fleet_agent_api_key}"},
            timeout=timeout,
            transport=transport,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def get_installation_identity(self) -> dict:
        """``GET /api/registry-service/installation`` - not gated on the
        target side (P13-S1); the fleet-agent key is sent along here, but is
        not evaluated by `registry-service`."""
        response = await self._client.get("/api/registry-service/installation")
        response.raise_for_status()
        return response.json()

    async def get_license_status(self) -> dict:
        """``GET /api/license-service/license/status`` - likewise not gated
        on the target side (P9-S2/P13-S1)."""
        response = await self._client.get("/api/license-service/license/status")
        response.raise_for_status()
        return response.json()

    async def get_replica_summary(self) -> dict:
        """``GET /api/registry-service/replicas/summary`` (P87-S3, ADR 0241
        Decision 5) - per-state counts of the installation's service types
        plus the types in an alarm state. Gated on the target side by the
        same `DMS_FLEET_AGENT_API_KEY` as the license upload; carries no
        instance ids or addresses."""
        response = await self._client.get("/api/registry-service/replicas/summary")
        response.raise_for_status()
        return response.json()

    async def get_schema_summary(self) -> dict:
        """``GET /api/registry-service/schema/summary`` (P106-S4, ADR 0290):
        whether every service type has converged on its last migration step.
        Gated like the replica summary; carries types and step ids only."""
        response = await self._client.get("/api/registry-service/schema/summary")
        response.raise_for_status()
        return response.json()

    async def upload_license(self, license_token: str) -> dict:
        """``POST /api/license-service/license`` - gated behind the
        installation-side `DMS_FLEET_AGENT_API_KEY` (P13-S2)."""
        response = await self._client.post(
            "/api/license-service/license", json={"license_token": license_token}
        )
        if response.is_error:
            raise AgentError(
                f"Lizenz-Upload fehlgeschlagen: {response.text}",
                status_code=response.status_code,
            )
        return response.json()

    async def provision_config(
        self, config_document: dict, *, categories: list[str] | None
    ) -> dict:
        """``POST /api/config-service/config/fleet-import`` - gated behind
        the same `DMS_FLEET_AGENT_API_KEY` (P13-S2), a pure pass-through of
        the configuration document supplied by the operator (7.3). Its own,
        dedicated path since P17-S1 (previously `config/import`, shared with
        the RBAC access path - see `gateway_service.settings.public_routes`
        and `config_service.main.fleet_import_config` for the reasoning
        behind the separation)."""
        params = {"categories": categories} if categories else None
        response = await self._client.post(
            "/api/config-service/config/fleet-import", json=config_document, params=params
        )
        if response.is_error:
            raise AgentError(
                f"Provisionierung fehlgeschlagen: {response.text}",
                status_code=response.status_code,
            )
        return response.json()

    async def get_identity(self) -> dict:
        """``GET /api/auth-service/platform/identity`` (P105-S44/S45): a
        tenant's directory and SAML settings for the platform to apply."""
        response = await self._client.get("/api/auth-service/platform/identity")
        if response.is_error:
            raise AgentError(
                f"Identitätseinstellungen nicht lesbar: {response.text}",
                status_code=response.status_code,
            )
        return response.json()

    async def report_identity(self, report: dict) -> None:
        """``POST /api/auth-service/platform/identity/result``."""
        response = await self._client.post(
            "/api/auth-service/platform/identity/result", json=report
        )
        if response.is_error:
            raise AgentError(
                f"Ergebnis nicht übermittelt: {response.text}", status_code=response.status_code
            )

    # --- share notices between tenants (P105-S49, ADR 0288 Decision 5) -----
    # Metadata of a share (who, which object id and label, which role) - no
    # document content, as 3a requires of this service.

    async def get_share_notices(self) -> dict:
        """``GET /api/auth-service/platform/share-notices``: what the tenant's
        shares owe their home tenants."""
        response = await self._client.get("/api/auth-service/platform/share-notices")
        if response.is_error:
            raise AgentError(
                f"Freigabe-Hinweise nicht lesbar: {response.text}",
                status_code=response.status_code,
            )
        return response.json()

    async def deliver_share_notices(self, from_tenant: str, notices: list[dict]) -> dict:
        """``POST /api/auth-service/platform/share-notices/inbox`` at a home
        tenant."""
        response = await self._client.post(
            "/api/auth-service/platform/share-notices/inbox",
            json={"from_tenant": from_tenant, "notices": notices},
        )
        if response.is_error:
            raise AgentError(
                f"Freigabe-Hinweise nicht zugestellt: {response.text}",
                status_code=response.status_code,
            )
        return response.json()

    async def acknowledge_share_notices(self, items: list[dict]) -> None:
        """``POST /api/auth-service/platform/share-notices/ack`` at the
        sharing tenant, once every home tenant has its notice."""
        response = await self._client.post(
            "/api/auth-service/platform/share-notices/ack", json={"items": items}
        )
        if response.is_error:
            raise AgentError(
                f"Zustellung nicht bestätigt: {response.text}", status_code=response.status_code
            )

    # --- brokering with a dedicated Keycloak (P105-S50) ----------------------

    async def get_broker_identity(self) -> dict:
        """``GET /api/auth-service/platform/broker``: the tenant's id, realm
        and its Keycloak's public address."""
        response = await self._client.get("/api/auth-service/platform/broker")
        if response.is_error:
            raise AgentError(
                f"Keycloak des Mandanten nicht lesbar: {response.text}",
                status_code=response.status_code,
            )
        return response.json()

    async def apply_broker(self, payload: dict) -> dict:
        """``POST /api/auth-service/platform/broker``: the tenant sets up its
        side and answers with its client for the platform."""
        response = await self._client.post("/api/auth-service/platform/broker", json=payload)
        if response.is_error:
            raise AgentError(
                f"Brokering beim Mandanten fehlgeschlagen: {response.text}",
                status_code=response.status_code,
            )
        return response.json()

    async def push_tenant_directory(self, tenants: list[dict]) -> None:
        """``POST /api/auth-service/platform/tenant-directory``: the
        platform's tenants, for a tenant that can't read them from the
        shared realm (a dedicated Keycloak)."""
        response = await self._client.post(
            "/api/auth-service/platform/tenant-directory", json={"tenants": tenants}
        )
        if response.is_error:
            raise AgentError(
                f"Mandantenverzeichnis nicht zugestellt: {response.text}",
                status_code=response.status_code,
            )
