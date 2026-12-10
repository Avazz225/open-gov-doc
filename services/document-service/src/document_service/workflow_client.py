"""workflow-service, for the Zeichnungsleiste on a document's export sheet
(P109-S4b, ADR 0293 Decision 3): every closed circulation step that saw the
document. A service call - the caller's right to the document was checked
before the export started."""

import httpx


class WorkflowServiceClient:
    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url, timeout=15.0, headers={"X-DMS-Principal": "document-service"}
        )

    async def route_signatures(self, document_id: str) -> list[dict]:
        response = await self._client.get("/route-signatures", params={"document_id": document_id})
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()
