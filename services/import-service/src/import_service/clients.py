"""The services a run writes through (ADR 0283 Decision 2): folder-service,
document-service and object-type-service, always as import-service on
behalf of the run's starter (ADR 0240). Uploads go the ordinary way, virus
scan and quota included."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
from dms_common import acting_headers

SERVICE = "import-service"


class UpstreamError(Exception):
    """A call to another service was refused or failed; `message` is what
    the item's ledger row shows."""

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
        detail = detail.get("error") or json.dumps(detail, ensure_ascii=False)
    if isinstance(detail, list):
        detail = "; ".join(str(d.get("msg", d)) if isinstance(d, dict) else str(d) for d in detail)
    return f"{response.status_code}: {detail or response.text[:300]}"


class Upstream:
    def __init__(
        self,
        *,
        folder_url: str,
        document_url: str,
        object_type_url: str,
        timeout: float = 120.0,
    ) -> None:
        self._folders = httpx.AsyncClient(base_url=folder_url, timeout=timeout)
        self._documents = httpx.AsyncClient(base_url=document_url, timeout=timeout)
        self._types = httpx.AsyncClient(base_url=object_type_url, timeout=timeout)

    async def close(self) -> None:
        for client in (self._folders, self._documents, self._types):
            await client.aclose()

    async def _call(self, client: httpx.AsyncClient, method: str, url: str, **kwargs) -> object:
        try:
            response = await client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise UpstreamError(f"{url}: nicht erreichbar ({type(exc).__name__})") from exc
        if response.status_code >= 400:
            raise UpstreamError(_detail(response), response.status_code)
        return response.json() if response.content else None

    # --- folders -----------------------------------------------------------

    async def get_folder(self, folder_id: str, actor: str) -> dict:
        return await self._call(
            self._folders, "GET", f"/folders/{folder_id}", headers=acting_headers(SERVICE, actor)
        )

    async def folder_children(self, folder_id: str, actor: str) -> list[dict]:
        return await self._call(
            self._folders,
            "GET",
            f"/folders/{folder_id}/children",
            headers=acting_headers(SERVICE, actor),
        )

    async def create_folder(self, name: str, parent_id: str, actor: str) -> dict:
        return await self._call(
            self._folders,
            "POST",
            "/folders",
            json={"name": name, "parent_id": parent_id},
            headers=acting_headers(SERVICE, actor),
        )

    # --- documents ---------------------------------------------------------

    async def create_document(
        self,
        *,
        file: Path,
        filename: str,
        title: str,
        folder_id: str,
        object_type_id: int | None,
        attributes: dict,
        provenance: dict,
        version_provenance: dict | None,
        actor: str,
    ) -> dict:
        data = {
            "title": title,
            "folder_id": folder_id,
            "provenance": json.dumps(provenance, ensure_ascii=False),
        }
        if object_type_id is not None:
            data["object_type_id"] = str(object_type_id)
        if attributes:
            data["attributes"] = json.dumps(attributes, ensure_ascii=False)
        if version_provenance:
            data["version_provenance"] = json.dumps(version_provenance, ensure_ascii=False)
        content = await asyncio.to_thread(file.read_bytes)
        return await self._call(
            self._documents,
            "POST",
            "/documents",
            data=data,
            files={"file": (filename, content)},
            headers=acting_headers(SERVICE, actor),
        )

    async def add_version(
        self,
        *,
        document_id: str,
        file: Path,
        filename: str,
        base_version: int,
        comment: str | None,
        provenance: dict | None,
        actor: str,
    ) -> dict:
        data = {"expected_base_version_number": str(base_version)}
        if comment:
            data["comment"] = comment
        if provenance:
            data["provenance"] = json.dumps(provenance, ensure_ascii=False)
        content = await asyncio.to_thread(file.read_bytes)
        return await self._call(
            self._documents,
            "POST",
            f"/documents/{document_id}/versions",
            data=data,
            files={"file": (filename, content)},
            headers=acting_headers(SERVICE, actor),
        )

    async def versions(self, document_id: str, actor: str) -> list[dict]:
        return await self._call(
            self._documents,
            "GET",
            f"/documents/{document_id}/versions",
            headers=acting_headers(SERVICE, actor),
        )

    # --- object types ------------------------------------------------------

    async def object_types(self) -> list[dict]:
        return await self._call(
            self._types, "GET", "/object-types", headers=acting_headers(SERVICE)
        )

    async def validate(
        self, object_type_id: int, *, name: str, attributes: dict, parent_object_type_id: int | None
    ) -> list[str]:
        result = await self._call(
            self._types,
            "POST",
            f"/object-types/{object_type_id}/validate",
            json={
                "name": name,
                "attributes": attributes,
                "parent_object_type_id": parent_object_type_id,
                "parent_is_root": False,
            },
            headers=acting_headers(SERVICE),
        )
        return list(result.get("errors") or [])
