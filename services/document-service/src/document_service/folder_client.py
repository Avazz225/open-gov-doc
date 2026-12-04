import httpx


class FolderAccessDeniedError(Exception):
    """folder-service refused the acting user the folder (401/403) - the
    caller answers 403, not 500 (found with a revoked guest, P105-S48)."""


class FolderClient:
    """HTTP client for the Folder Service (2.1) - Document Service uses
    this to check the existence of a given ``folder_id`` and read its
    ``object_type_id`` (2.2a, placement constraint), but does not keep its
    own copy of the folder structure."""

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=10.0)

    async def get(self, folder_id: str, *, x_dms_principal: str = "") -> dict | None:
        """`x_dms_principal` (Post-Roadmap Phase 38 Session 4, ADR 0149):
        `GET /folders/{id}` now requires a valid principal - forwarding the
        acting user's own header (rather than a fixed service identity) is
        deliberate, since this call is also the parent-folder existence/
        placement check for document creation and moves: a fixed service
        identity would not be a teamspace member and would incorrectly
        401/403 legitimate moves into a teamspace folder, whereas the real
        caller's principal resolves exactly like every other permission
        check in this session."""
        response = await self._client.get(
            f"/folders/{folder_id}", headers={"X-DMS-Principal": x_dms_principal}
        )
        if response.status_code == 404:
            return None
        if response.status_code in (401, 403):
            raise FolderAccessDeniedError(folder_id)
        response.raise_for_status()
        return response.json()

    async def children(self, folder_id: str, *, x_dms_principal: str) -> list[dict]:
        """The subfolders the user may read (form-letter series, P102-S5)."""
        response = await self._client.get(
            f"/folders/{folder_id}/children", headers={"X-DMS-Principal": x_dms_principal}
        )
        response.raise_for_status()
        return response.json()

    async def area(self, folder_id: str) -> dict | None:
        """The filing area of a folder (P102-S7): `{area_id, area_name}`, read
        as document-service itself. None for an unknown folder."""
        response = await self._client.get(
            f"/folders/{folder_id}/area", headers={"X-DMS-Principal": "document-service"}
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    async def subtree_ids(self, folder_id: str) -> list[str] | None:
        """A folder and all below it, trashed ones included (P102-S7)."""
        response = await self._client.get(
            f"/folders/{folder_id}/subtree-ids", headers={"X-DMS-Principal": "document-service"}
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()["ids"]

    async def folder_types(self, folder_ids: list[str]) -> dict[str, int | None]:
        """`{id: object_type_id}` for many folders at once (P91-S2b, the
        conformity report and bulk retype)."""
        if not folder_ids:
            return {}
        response = await self._client.post(
            "/folders/types",
            json={"ids": folder_ids},
            headers={"X-DMS-Principal": "document-service"},
        )
        response.raise_for_status()
        return response.json()["types"]

    async def close(self) -> None:
        await self._client.aclose()
