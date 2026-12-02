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
    ) -> None:
        self._documents = httpx.Client(base_url=document_service_base_url, timeout=30.0)
        self._permissions = httpx.Client(base_url=permission_service_base_url, timeout=10.0)
        self._renditions = httpx.Client(base_url=rendering_service_base_url, timeout=30.0)

    def close(self) -> None:
        for client in (self._documents, self._permissions, self._renditions):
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
