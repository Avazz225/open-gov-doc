"""ocr-service, for re-anchoring annotations by their quote (P102-S2,
ADR 0275): the OCR pages and word boxes of a document version."""

import httpx


class OcrClient:
    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=20.0)

    async def pages(
        self, *, document_id: str, version_number: int, x_dms_principal: str
    ) -> list[dict] | None:
        """The pages (with words, in pixels of the OCR page) of the newest
        usable OCR result of that version, or None."""
        response = await self._client.get(
            "/ocr-results",
            params={"document_id": document_id, "version_number": version_number},
            headers={"X-DMS-Principal": x_dms_principal},
        )
        response.raise_for_status()
        usable = [r for r in response.json() if r.get("status") in ("ready", "needs_review")]
        if not usable:
            return None
        usable.sort(key=lambda r: r.get("updated_at") or "", reverse=True)
        return usable[0].get("pages") or []

    async def close(self) -> None:
        await self._client.aclose()
