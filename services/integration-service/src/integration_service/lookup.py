"""What the matching needs to know about an object beyond the event (P105-S33):
its folder, object type and version, read as this service (a trusted reader
of document-service, folder-service's service-only `/meta`), plus the read
check for a subscription's owner and folder subtrees for scoped
subscriptions."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import httpx
from dms_permission_client import PermissionServiceClient

from integration_service.catalog import READ_PERMISSION

logger = logging.getLogger(__name__)

SELF = "integration-service"


@dataclass(frozen=True)
class ObjectInfo:
    folder_id: str | None = None
    object_type_id: int | None = None
    version: int | None = None


class Lookup:
    def __init__(
        self,
        *,
        document_service_base_url: str,
        folder_service_base_url: str,
        permission_client: PermissionServiceClient,
        subtree_cache_seconds: float = 30.0,
    ) -> None:
        self._documents = httpx.AsyncClient(base_url=document_service_base_url, timeout=10.0)
        self._folders = httpx.AsyncClient(base_url=folder_service_base_url, timeout=10.0)
        self._permissions = permission_client
        self._subtree_ttl = subtree_cache_seconds
        # scope -> (valid until, fetched at, folder ids)
        self._subtrees: dict[str, tuple[float, float, set[str]]] = {}

    async def close(self) -> None:
        await self._documents.aclose()
        await self._folders.aclose()

    async def object_info(self, object_type: str, object_id: str) -> ObjectInfo | None:
        """None when the object can't be read (gone, or the service down):
        then only unscoped subscriptions get the event."""
        headers = {"X-DMS-Principal": SELF}
        try:
            if object_type == "document":
                response = await self._documents.get(f"/documents/{object_id}", headers=headers)
                if response.status_code != 200:
                    return None
                body = response.json()
                return ObjectInfo(
                    folder_id=body.get("folder_id"),
                    object_type_id=body.get("object_type_id"),
                    version=body.get("current_version_number"),
                )
            if object_type == "folder":
                response = await self._folders.get(f"/folders/{object_id}/meta", headers=headers)
                if response.status_code != 200:
                    return None
                body = response.json()
                return ObjectInfo(folder_id=object_id, object_type_id=body.get("object_type_id"))
        except httpx.HTTPError:
            logger.warning("webhook_object_lookup_failed", extra={"object_id": object_id})
            return None
        return ObjectInfo()

    async def can_read(self, principal: str, object_type: str, object_id: str) -> bool:
        """Fail closed: an unanswered check is a no."""
        try:
            return await self._permissions.check(
                principal_id=principal,
                resource_id=object_id,
                permission=READ_PERMISSION[object_type],
                access_type="read",
            )
        except Exception:  # noqa: BLE001 - fail closed for this subscriber
            logger.warning("webhook_read_check_failed", exc_info=True)
            return False

    async def in_subtree(self, folder_id: str, scope_folder_id: str) -> bool:
        if folder_id == scope_folder_id:
            return True
        now = time.monotonic()
        cached = self._subtrees.get(scope_folder_id)
        if cached is not None and cached[0] >= now and folder_id in cached[2]:
            return True
        # A miss is checked again (a folder created a moment ago isn't in an
        # older copy), at most once a second per scope.
        if cached is not None and cached[0] >= now and now - cached[1] < 1.0:
            return False
        try:
            response = await self._folders.get(
                f"/folders/{scope_folder_id}/subtree-ids", headers={"X-DMS-Principal": SELF}
            )
        except httpx.HTTPError:
            return False
        ids = set(response.json().get("ids", [])) if response.status_code == 200 else set()
        self._subtrees[scope_folder_id] = (now + self._subtree_ttl, now, ids)
        return folder_id in ids
