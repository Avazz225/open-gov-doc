"""The services a reorganisation reads and writes through (P105-S61, ADR 0289
Decision 7): folder-service (the tree and the moves), document-service and
case-service (the responsible unit, the reference numbers), and
permission-service (four-eyes). Always as reorg-service on behalf of the
run's starter (ADR 0240): each owning service checks the starter's rights
and records them as the actor."""

from __future__ import annotations

import json

import httpx
from dms_common import acting_headers

SERVICE = "reorg-service"


class UpstreamError(Exception):
    """A call was refused or failed; `message` is what the item shows."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def _detail(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if isinstance(detail, dict):
        detail = (
            detail.get("error") or detail.get("reason") or json.dumps(detail, ensure_ascii=False)
        )
    if isinstance(detail, list):
        detail = "; ".join(str(d.get("msg", d)) if isinstance(d, dict) else str(d) for d in detail)
    return f"{response.status_code}: {detail or response.text[:300]}"


class Upstream:
    def __init__(
        self,
        *,
        folder_url: str,
        document_url: str,
        case_url: str,
        permission_url: str,
        timeout: float = 60.0,
        max_connections: int = 32,
    ) -> None:
        limits = httpx.Limits(
            max_connections=max_connections, max_keepalive_connections=max_connections
        )
        self._folders = httpx.AsyncClient(base_url=folder_url, timeout=timeout, limits=limits)
        self._documents = httpx.AsyncClient(base_url=document_url, timeout=timeout, limits=limits)
        self._cases = httpx.AsyncClient(base_url=case_url, timeout=timeout, limits=limits)
        self._permissions = httpx.AsyncClient(base_url=permission_url, timeout=30.0)

    async def close(self) -> None:
        for client in (self._folders, self._documents, self._cases, self._permissions):
            await client.aclose()

    async def _call(self, client: httpx.AsyncClient, method: str, url: str, **kwargs) -> object:
        try:
            response = await client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise UpstreamError(f"{url}: nicht erreichbar ({type(exc).__name__})") from exc
        if response.status_code >= 400:
            raise UpstreamError(_detail(response), response.status_code)
        return response.json() if response.content else None

    # --- the tree --------------------------------------------------------------

    async def subtree_ids(self, folder_id: str, actor: str) -> list[str]:
        result = await self._call(
            self._folders, "GET", f"/folders/{folder_id}/subtree-ids",
            headers=acting_headers(SERVICE, actor),
        )  # fmt: skip
        return result["ids"]

    async def folder_details(self, folder_ids: list[str], attribute: str, actor: str) -> list[dict]:
        result = await self._call(
            self._folders, "POST", "/reorg/folders/details",
            json={"folder_ids": folder_ids, "attribute": attribute},
            headers=acting_headers(SERVICE, actor),
        )  # fmt: skip
        return result["folders"]

    async def check_move(self, folder_id: str, new_parent_id: str, actor: str) -> dict:
        return await self._call(
            self._folders, "POST", f"/reorg/folders/{folder_id}/check-move",
            json={"new_parent_id": new_parent_id}, headers=acting_headers(SERVICE, actor),
        )  # fmt: skip

    async def reassign_folder(
        self, folder_id: str, *, new_parent_id: str | None, attribute: str, value: str | None,
        run_id: str, actor: str,
    ) -> dict:  # fmt: skip
        return await self._call(
            self._folders, "POST", f"/reorg/folders/{folder_id}/reassign",
            json={"new_parent_id": new_parent_id, "attribute": attribute, "value": value,
                  "run_id": run_id},
            headers=acting_headers(SERVICE, actor),
        )  # fmt: skip

    # --- documents and cases ------------------------------------------------------

    async def documents_by_folders(
        self, folder_ids: list[str], attribute: str, actor: str
    ) -> list[dict]:
        result = await self._call(
            self._documents, "POST", "/reorg/documents/by-folders",
            json={"folder_ids": folder_ids, "attribute": attribute},
            headers=acting_headers(SERVICE, actor),
        )  # fmt: skip
        return result["documents"]

    async def reassign_document(
        self, document_id: str, *, attribute: str, value: str, renumber_on_conflict: bool,
        run_id: str, actor: str,
    ) -> dict:  # fmt: skip
        return await self._call(
            self._documents, "POST", f"/reorg/documents/{document_id}/reassign",
            json={"attribute": attribute, "value": value,
                  "renumber_on_conflict": renumber_on_conflict, "run_id": run_id},
            headers=acting_headers(SERVICE, actor),
        )  # fmt: skip

    async def cases_by_documents(
        self, document_ids: list[str], attribute: str, actor: str
    ) -> list[dict]:
        result = await self._call(
            self._cases, "POST", "/reorg/cases/by-documents",
            json={"document_ids": document_ids, "attribute": attribute},
            headers=acting_headers(SERVICE, actor),
        )  # fmt: skip
        return result["cases"]

    async def reassign_case(
        self, case_id: str, *, attribute: str, value: str, run_id: str, actor: str
    ) -> dict:
        return await self._call(
            self._cases, "POST", f"/reorg/cases/{case_id}/reassign",
            json={"attribute": attribute, "value": value, "run_id": run_id},
            headers=acting_headers(SERVICE, actor),
        )  # fmt: skip

    # --- four-eyes (ADR 0153) ---------------------------------------------------------

    async def requires_approval(self, action_type: str) -> bool:
        result = await self._call(
            self._permissions, "GET", f"/approval-config/{action_type}",
            headers=acting_headers(SERVICE),
        )  # fmt: skip
        return bool(result.get("requires_approval"))

    async def request_approval(self, *, action_type: str, payload: dict, actor: str) -> dict:
        return await self._call(
            self._permissions, "POST", "/approval-requests",
            json={"action_type": action_type, "payload": payload},
            headers=acting_headers(SERVICE, actor),
        )  # fmt: skip

    async def approval_request(self, request_id: str) -> dict:
        return await self._call(
            self._permissions, "GET", f"/approval-requests/{request_id}",
            headers=acting_headers(SERVICE),
        )  # fmt: skip
