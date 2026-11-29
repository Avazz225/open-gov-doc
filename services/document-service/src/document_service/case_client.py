"""case-service, for form letters (P102-S5, ADR 0277): a case as the context
of a letter, and the letter linked to the case afterwards. Both calls carry
the user's principal, so case-service applies its own rights."""

import httpx


class CaseServiceClient:
    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=15.0)

    async def get(self, case_id: str, *, x_dms_principal: str) -> dict | None:
        response = await self._client.get(
            f"/cases/{case_id}", headers={"X-DMS-Principal": x_dms_principal}
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    async def add_document(self, case_id: str, document_id: str, *, x_dms_principal: str) -> None:
        response = await self._client.post(
            f"/cases/{case_id}/documents",
            json={"document_id": document_id},
            headers={"X-DMS-Principal": x_dms_principal},
        )
        response.raise_for_status()

    async def close(self) -> None:
        await self._client.aclose()
