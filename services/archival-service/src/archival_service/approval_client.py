"""Four-eyes principle for archival-service (P107-S2, ADR 0291): the generic
approval mechanism of permission-service (4.3), the same pattern as
folder-service's `ApprovalClient`, for the action type
`archival.aussonderung.config_update`."""

import httpx
from dms_common import SERVICE_PRINCIPALS, acting_headers

_SERVICE_PRINCIPAL = "archival-service"


def _on_behalf_headers(initiated_by: str) -> dict[str, str]:
    if not initiated_by or initiated_by in SERVICE_PRINCIPALS or initiated_by.startswith("system:"):
        return acting_headers(_SERVICE_PRINCIPAL)
    return acting_headers(_SERVICE_PRINCIPAL, on_behalf_of=initiated_by)


class ApprovalClient:
    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=10.0)

    async def requires_approval(self, action_type: str) -> bool:
        response = await self._client.get(f"/approval-config/{action_type}")
        response.raise_for_status()
        return response.json()["requires_approval"]

    async def create_request(self, *, action_type: str, initiated_by: str, payload: dict) -> dict:
        response = await self._client.post(
            "/approval-requests",
            json={"action_type": action_type, "payload": payload},
            headers=_on_behalf_headers(initiated_by),
        )
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()
