"""The service calls CMIS needs beyond `DmsTreeClient` (P105-S30, ADR 0287
Decision 3): version history and a version's content (document-service),
the caller's checked-out documents (document-service), effective permissions
for allowable actions (permission-service) and renditions
(rendering-service). Synchronous like `DmsTreeClient`, always with the
caller's principal, so every service applies its own rights."""

from __future__ import annotations

import logging

import httpx

from cmis_connector.errors import CmisError

logger = logging.getLogger(__name__)


def _headers(principal: str) -> dict[str, str]:
    return {"X-DMS-Principal": principal}


class Backend:
    def __init__(
        self,
        *,
        document_service_base_url: str,
        permission_service_base_url: str,
        rendering_service_base_url: str,
        search_service_base_url: str = "http://localhost:8011",
        folder_service_base_url: str = "http://localhost:8008",
        audit_service_base_url: str = "http://localhost:8002",
    ) -> None:
        self._documents = httpx.Client(base_url=document_service_base_url, timeout=30.0)
        self._permissions = httpx.Client(base_url=permission_service_base_url, timeout=10.0)
        self._renditions = httpx.Client(base_url=rendering_service_base_url, timeout=30.0)
        self._search = httpx.Client(base_url=search_service_base_url, timeout=30.0)
        self._folders = httpx.Client(base_url=folder_service_base_url, timeout=30.0)
        self._audit = httpx.Client(base_url=audit_service_base_url, timeout=30.0)
        self._roles: dict[int, dict] | None = None

    def close(self) -> None:
        for client in (
            self._documents,
            self._permissions,
            self._renditions,
            self._search,
            self._folders,
            self._audit,
        ):
            client.close()

    @staticmethod
    def _raise(response: httpx.Response, what: str) -> None:
        if response.status_code == 404:
            raise CmisError("objectNotFound", f"{what} nicht gefunden")
        if response.status_code == 403:
            raise CmisError("permissionDenied", f"Kein Recht: {what}")
        if response.status_code >= 400:
            raise CmisError("runtime", f"{what}: {response.status_code}")

    def versions(self, document_id: str, principal: str) -> list[dict]:
        """All versions, newest first."""
        response = self._documents.get(
            f"/documents/{document_id}/versions", headers=_headers(principal)
        )
        self._raise(response, "Versionen")
        return sorted(response.json(), key=lambda v: v["version_number"], reverse=True)

    def version_content(
        self, document_id: str, version_number: int, principal: str
    ) -> tuple[bytes, str]:
        response = self._documents.get(
            f"/documents/{document_id}/versions/{version_number}/content",
            headers=_headers(principal),
        )
        self._raise(response, "Inhalt der Version")
        return response.content, response.headers.get("content-type", "application/octet-stream")

    def checked_out(self, principal: str) -> list[dict]:
        response = self._documents.get("/documents/checked-out", headers=_headers(principal))
        self._raise(response, "Ausgecheckte Dokumente")
        return response.json()

    def effective_permissions(self, principal: str, resource_id: str) -> set[str]:
        """Fail-soft: without an answer, no actions are offered."""
        try:
            response = self._permissions.get(
                f"/effective-permissions/{principal}/{resource_id}", headers=_headers(principal)
            )
        except httpx.HTTPError:
            logger.warning("cmis_effective_permissions_unreachable")
            return set()
        if response.status_code != 200:
            return set()
        return set(response.json().get("permissions", []))

    def renditions(self, document_id: str, version_number: int, principal: str) -> list[dict]:
        try:
            response = self._renditions.get(
                "/renditions",
                params={"document_id": document_id, "version_number": version_number},
                headers=_headers(principal),
            )
        except httpx.HTTPError:
            logger.warning("cmis_renditions_unreachable")
            return []
        if response.status_code != 200:
            return []
        return [r for r in response.json() if r.get("status") == "ready"]

    def rendition_content(self, rendition_id: str, principal: str) -> tuple[bytes, str]:
        response = self._renditions.get(
            f"/renditions/{rendition_id}/content", headers=_headers(principal)
        )
        self._raise(response, "Rendition")
        return response.content, response.headers.get("content-type", "application/pdf")

    # --- Query (P105-S32) ----------------------------------------------------

    def search(self, params: dict, principal: str, *, cap: int) -> list[dict]:
        """search-service's permission-filtered results, page by page, up to
        `cap` rows (search-service itself stops at its hard limit)."""
        rows: list[dict] = []
        offset = 0
        while len(rows) < cap:
            response = self._search.get(
                "/search",
                params={**params, "limit": 100, "offset": offset},
                headers=_headers(principal),
            )
            if response.status_code == 400:
                raise CmisError("invalidArgument", f"Suche: {response.text[:200]}")
            self._raise(response, "Suche")
            page = response.json().get("results", [])
            rows.extend(page)
            if len(page) < 100:
                break
            offset += 100
        return rows[:cap]

    def subtree_ids(self, folder_id: str) -> set[str]:
        """The folder and every folder below it (folder-service, as the
        connector itself: a service-only endpoint)."""
        response = self._folders.get(
            f"/folders/{folder_id}/subtree-ids", headers=_headers("cmis-connector")
        )
        self._raise(response, "Ordnerbaum")
        return set(response.json().get("ids", []))

    # --- ACL (P105-S32) --------------------------------------------------------

    def roles(self) -> dict[int, dict]:
        if self._roles is None:
            response = self._permissions.get("/roles")
            self._raise(response, "Rollen")
            self._roles = {r["id"]: r for r in response.json()}
        return self._roles

    def resource(self, resource_id: str) -> dict | None:
        response = self._permissions.get(f"/resources/{resource_id}")
        if response.status_code == 404:
            return None
        self._raise(response, "Ressource")
        return response.json()

    def assignments_on(self, resource_id: str) -> list[dict]:
        response = self._permissions.get("/role-assignments", params={"resource_id": resource_id})
        self._raise(response, "Rollenzuweisungen")
        return response.json()

    # --- Change log (P105-S32) ---------------------------------------------------

    def ensure_change_log_role(self) -> bool:
        """Assigns the seeded role `service-change-log` (audit.read) to the
        connector's own principal, once. False when permission-service
        isn't ready or the role is missing (then the change log is off)."""
        try:
            roles = self._permissions.get("/roles").json()
            role = next((r for r in roles if r["name"] == "service-change-log"), None)
            if role is None:
                return False
            existing = self._permissions.get(
                "/role-assignments", params={"principal_id": "cmis-connector"}
            ).json()
            if any(a["role_id"] == role["id"] for a in existing):
                return True
            response = self._permissions.post(
                "/role-assignments",
                json={
                    "principal_type": "service",
                    "principal_id": "cmis-connector",
                    "role_id": role["id"],
                    "resource_id": "root",
                },
                headers=_headers("cmis-connector"),
            )
            return response.status_code in (200, 201)
        except (httpx.HTTPError, ValueError, KeyError):
            logger.warning("cmis_change_log_role_not_ensured", exc_info=True)
            return False

    def events_after(self, after_id: int, limit: int) -> list[dict]:
        response = self._audit.get(
            "/events",
            params={"after_id": after_id, "limit": limit},
            headers=_headers("cmis-connector"),
        )
        if response.status_code == 403:
            raise CmisError("notSupported", "Änderungsprotokoll nicht freigegeben")
        self._raise(response, "Änderungsprotokoll")
        return response.json()

    def latest_event_id(self) -> int | None:
        try:
            response = self._audit.get(
                "/events", params={"limit": 1}, headers=_headers("cmis-connector")
            )
        except httpx.HTTPError:
            return None
        if response.status_code != 200 or not response.json():
            return None
        return response.json()[0]["id"]
