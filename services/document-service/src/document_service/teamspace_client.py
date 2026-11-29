"""teamspace-service, for form letters (P102-S5, ADR 0277): a teamspace's
contacts as the records of a series, read with the user's principal (only
members see them)."""

import httpx


class TeamspaceServiceClient:
    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=15.0)

    async def contacts(self, teamspace_id: str, *, x_dms_principal: str) -> list[dict]:
        response = await self._client.get(
            f"/teamspaces/{teamspace_id}/contacts", headers={"X-DMS-Principal": x_dms_principal}
        )
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()
