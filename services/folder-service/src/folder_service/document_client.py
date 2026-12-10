import httpx
from dms_common import SERVICE_PRINCIPALS, acting_headers


def _on_behalf_headers(actor: str) -> dict[str, str]:
    """folder-service as principal, acting for the user who trashed/restored
    the folder (P85-S2, ADR 0240) - or as itself for service/`system:*`
    actors (retention poll, approval execution)."""
    if not actor or actor in SERVICE_PRINCIPALS or actor.startswith("system:"):
        return acting_headers("folder-service")
    return acting_headers("folder-service", on_behalf_of=actor)


class DocumentClient:
    """HTTP client against the Document Service (5.2, since P7-S1b) -
    counterpart to `document_service.FolderClient` (P3-S3), just in the
    reverse direction. Cascades trash/restore of a folder subtree
    synchronously onto the documents contained within it, and checks before
    a forced folder deletion whether its subtree still contains active
    documents."""

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=10.0)

    async def cascade_trash(
        self, folder_ids: list[str], *, via_folder_id: str, deleted_by: str
    ) -> list[str]:
        response = await self._client.post(
            "/documents/cascade-trash",
            json={"folder_ids": folder_ids, "via_folder_id": via_folder_id},
            headers=_on_behalf_headers(deleted_by),
        )
        response.raise_for_status()
        return response.json()["document_ids"]

    async def cascade_restore(self, via_folder_id: str, *, restored_by: str) -> list[str]:
        response = await self._client.post(
            "/documents/cascade-restore",
            json={"via_folder_id": via_folder_id},
            headers=_on_behalf_headers(restored_by),
        )
        response.raise_for_status()
        return response.json()["document_ids"]

    async def count_active(self, folder_ids: list[str]) -> int:
        response = await self._client.post(
            "/documents/count-active", json={"folder_ids": folder_ids}
        )
        response.raise_for_status()
        return response.json()["count"]

    async def folders_in_use(self, folder_ids: list[str]) -> set[str]:
        """Folders any document still points at, deleted or held ones too
        (P101-S4)."""
        if not folder_ids:
            return set()
        response = await self._client.post(
            "/documents/folders-in-use",
            json={"folder_ids": folder_ids},
            headers={"X-DMS-Principal": "folder-service"},
        )
        response.raise_for_status()
        return set(response.json()["folder_ids"])

    async def media(self, folder_ids: list[str]) -> dict:
        """Documents per medium in these folders and the file's medium
        (paper items, P108-S6)."""
        response = await self._client.post(
            "/documents/media-by-folders",
            json={"folder_ids": folder_ids},
            headers={"X-DMS-Principal": "folder-service"},
        )
        response.raise_for_status()
        return response.json()

    async def folder_move_quota(
        self,
        folder_ids: list[str],
        *,
        source_area_id: str | None,
        target_area_id: str | None,
        actor: str,
        apply: bool,
    ) -> httpx.Response:
        """Storage quota of a folder changing filing area (P107-S2, ADR
        0291): the check before the move (507 with the reason) and the count
        after it. The caller reads the response."""
        return await self._client.post(
            "/storage-quotas/folder-move",
            json={
                "folder_ids": folder_ids,
                "source_area_id": source_area_id,
                "target_area_id": target_area_id,
                "actor": actor,
                "apply": apply,
            },
            headers={"X-DMS-Principal": "folder-service"},
        )

    async def get(self, document_id: str, *, x_dms_principal: str = "") -> dict | None:
        """Hand folder reference resolution (14.2, post-roadmap phase 31
        session 7, ADR 0118) - exact mirror of case-service's own
        `DocumentClient.get()`. A soft-deleted document remains retrievable
        via `GET /documents/{id}` (no 404), which already covers "a
        reference survives the deletion of its original, traceably" without
        any extra logic here. `x_dms_principal` (Post-Roadmap Phase 38
        Session 4, ADR 0149): `GET /documents/{id}` now requires a valid
        principal - forwards the caller already authenticated by this
        endpoint's own `_require_folder_document_reference_permission`
        check, rather than a fixed service identity, since this is a
        read used to resolve a REAL document on behalf of that specific
        caller (not a background/system operation)."""
        response = await self._client.get(
            f"/documents/{document_id}", headers={"X-DMS-Principal": x_dms_principal}
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()
