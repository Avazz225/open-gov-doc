"""contact-service, for the display names of `contact` attributes written as
Office properties (P108-S7, ADR 0292). Asks as document-service through the
internal lookup; an unreachable contact-service leaves the names out."""

import httpx


class ContactClient:
    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=10.0)

    async def names(self, ids: list[str]) -> dict[str, str]:
        if not ids:
            return {}
        response = await self._client.post(
            "/internal/contacts/lookup",
            json={"ids": sorted(set(ids))},
            headers={"X-DMS-Principal": "document-service"},
        )
        response.raise_for_status()
        return {key: entry["display_name"] for key, entry in response.json().items()}

    async def close(self) -> None:
        await self._client.aclose()
