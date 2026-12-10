"""The services a run writes through (ADR 0283 Decision 2): folder-service,
document-service, object-type-service and permission-service (role
assignments, four-eyes), always as import-service on behalf of the run's
starter (ADR 0240). Uploads go the ordinary way, virus scan and quota
included. auth-service is read for the user directory, when import-service
was granted `service-user-lookup`."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from urllib.parse import quote

import httpx
from dms_common import acting_headers

SERVICE = "import-service"
# Checking a large test run in one call (10,000 documents: about 6 s) may
# take longer than an ordinary call.
DISCARD_TIMEOUT = 900.0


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
        permission_url: str = "http://localhost:8004",
        auth_url: str = "http://localhost:8010",
        contact_url: str = "http://localhost:8039",
        timeout: float = 120.0,
    ) -> None:
        self._folders = httpx.AsyncClient(base_url=folder_url, timeout=timeout)
        self._documents = httpx.AsyncClient(base_url=document_url, timeout=timeout)
        self._types = httpx.AsyncClient(base_url=object_type_url, timeout=timeout)
        self._permissions = httpx.AsyncClient(base_url=permission_url, timeout=30.0)
        self._auth = httpx.AsyncClient(base_url=auth_url, timeout=30.0)
        self._contacts = httpx.AsyncClient(base_url=contact_url, timeout=30.0)

    async def import_contacts(
        self, target_kind: str, target_id: str, entries: list[dict], actor: str
    ) -> dict:
        """xdomea contacts of an imported record (P108-S5b): matched or
        created in the address book, and linked."""
        return await self._call(
            self._contacts,
            "POST",
            "/internal/links/import",
            json={
                "target_kind": target_kind,
                "target_id": target_id,
                "actor": actor,
                "entries": entries,
            },
            headers={"X-DMS-Principal": SERVICE},
        )

    async def close(self) -> None:
        for client in (
            self._folders,
            self._documents,
            self._types,
            self._permissions,
            self._auth,
            self._contacts,
        ):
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

    async def discard_folders(
        self,
        *,
        run_id: str,
        root_folder_id: str,
        folder_ids: list[str],
        dry_run: bool,
        actor: str,
    ) -> dict:
        return await self._call(
            self._folders,
            "POST",
            "/folders/import-discard",
            timeout=DISCARD_TIMEOUT,
            json={
                "run_id": run_id,
                "root_folder_id": root_folder_id,
                "folder_ids": folder_ids,
                "dry_run": dry_run,
            },
            headers=acting_headers(SERVICE, actor),
        )

    # --- documents ---------------------------------------------------------

    async def discard_documents(
        self,
        *,
        run_id: str,
        documents: dict[str, int],
        folder_ids: list[str],
        dry_run: bool,
        actor: str,
    ) -> dict:
        return await self._call(
            self._documents,
            "POST",
            "/documents/import-discard",
            timeout=DISCARD_TIMEOUT,
            json={
                "run_id": run_id,
                "documents": documents,
                "folder_ids": folder_ids,
                "dry_run": dry_run,
            },
            headers=acting_headers(SERVICE, actor),
        )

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

    async def create_paper_document(
        self,
        *,
        title: str,
        folder_id: str,
        object_type_id: int | None,
        attributes: dict,
        location_key: str | None,
        provenance: dict,
        actor: str,
    ) -> dict:
        """A paper item (P108-S6b): a document without a file; a hybrid
        record gets its versions after this."""
        return await self._call(
            self._documents,
            "POST",
            "/documents/paper",
            json={
                "title": title,
                "folder_id": folder_id,
                "object_type_id": object_type_id,
                "attributes": attributes,
                "location_key": location_key,
                "provenance": provenance,
            },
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

    async def value_list(self, name: str) -> dict | None:
        """A value list with all its entries (P108-S3), `None` when unknown."""
        try:
            return await self._call(
                self._types,
                "GET",
                f"/value-lists/{quote(name, safe='')}",
                headers=acting_headers(SERVICE),
            )
        except UpstreamError as exc:
            if exc.status == 404:
                return None
            raise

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

    # --- permissions -------------------------------------------------------

    async def roles(self) -> list[dict]:
        return await self._call(self._permissions, "GET", "/roles", headers=acting_headers(SERVICE))

    async def groups(self) -> list[dict]:
        return await self._call(
            self._permissions, "GET", "/groups", headers=acting_headers(SERVICE)
        )

    async def ensure_resource(self, resource_id: str, parent_id: str, resource_type: str) -> None:
        """Registers a record just created in the permission tree, idempotent.
        The structure event would do it too, but later than the role
        assignment that follows right away."""
        await self._call(
            self._permissions,
            "POST",
            "/resources",
            json={
                "resource_id": resource_id,
                "parent_id": parent_id,
                "resource_type": resource_type,
            },
            headers=acting_headers(SERVICE),
        )

    async def assignments(self, resource_id: str) -> list[dict]:
        return await self._call(
            self._permissions,
            "GET",
            "/role-assignments",
            params={"resource_id": resource_id},
            headers=acting_headers(SERVICE),
        )

    async def assign_role(
        self, *, principal_type: str, principal_id: str, role_id: int, resource_id: str, actor: str
    ) -> dict:
        """`status` is `created`, or `pending_approval` when role assignments
        need four-eyes (`permission.role_assignment.create`)."""
        return await self._call(
            self._permissions,
            "POST",
            "/role-assignments",
            json={
                "principal_type": principal_type,
                "principal_id": principal_id,
                "role_id": role_id,
                "resource_id": resource_id,
            },
            headers=acting_headers(SERVICE, actor),
        )

    async def requires_approval(self, action_type: str) -> bool:
        result = await self._call(
            self._permissions,
            "GET",
            f"/approval-config/{action_type}",
            headers=acting_headers(SERVICE),
        )
        return bool(result.get("requires_approval"))

    async def request_approval(self, *, action_type: str, payload: dict, actor: str) -> dict:
        return await self._call(
            self._permissions,
            "POST",
            "/approval-requests",
            json={"action_type": action_type, "payload": payload},
            headers=acting_headers(SERVICE, actor),
        )

    async def approval_request(self, request_id: str) -> dict:
        return await self._call(
            self._permissions,
            "GET",
            f"/approval-requests/{request_id}",
            headers=acting_headers(SERVICE),
        )

    # --- users ---------------------------------------------------------------

    async def user_directory(self) -> dict[str, str] | None:
        """User name (also lower-cased) and user id → user id, or `None` when
        import-service may not read the directory (no `service-user-lookup`):
        users then stay unchecked."""
        try:
            entries = await self._call(
                self._auth, "GET", "/users/service-directory", headers=acting_headers(SERVICE)
            )
        except UpstreamError:
            return None
        directory: dict[str, str] = {}
        for entry in entries or []:
            user_id, username = str(entry.get("id") or ""), str(entry.get("username") or "")
            if not user_id:
                continue
            directory[user_id] = user_id
            if username:
                directory.setdefault(username, user_id)
                directory.setdefault(username.casefold(), user_id)
        return directory
