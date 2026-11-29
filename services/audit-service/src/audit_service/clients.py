"""Clients for archiving segments (P101-S3a, ADR 0274): storage-service's
archive targets and signature-service's timestamps over a hash. Both
recognize audit-service by its service principal."""

from __future__ import annotations

import base64

import httpx

_HEADERS = {"X-DMS-Principal": "audit-service"}


class ArchiveStorageClient:
    """`PUT/GET /objects/{key}/archive-copy`: written only to the targets
    with `role=archive` (WORM where the target supports Object Lock)."""

    def __init__(self, base_url: str, timeout: float = 120.0) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=timeout, headers=_HEADERS)

    async def put(self, key: str, data: bytes, content_type: str) -> dict:
        response = await self._client.put(
            f"/objects/{key}/archive-copy", content=data, headers={"Content-Type": content_type}
        )
        response.raise_for_status()
        return response.json()

    async def get(self, key: str) -> bytes:
        response = await self._client.get(f"/objects/{key}/archive-copy")
        response.raise_for_status()
        return response.content

    async def delete(self, key: str) -> None:
        """Only for an old segment version replaced by a redacted one (P101-S3b)."""
        response = await self._client.delete(f"/objects/{key}/archive-copy")
        if response.status_code != 404:
            response.raise_for_status()

    async def close(self) -> None:
        await self._client.aclose()


class TimestampClient:
    """RFC 3161 over a SHA-256 from the installation's TSA; only the hash
    leaves audit-service."""

    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=timeout, headers=_HEADERS)

    async def issue(self, sha256_hex: str) -> dict:
        response = await self._client.post("/timestamps", json={"sha256": sha256_hex})
        response.raise_for_status()
        return response.json()

    async def verify(self, sha256_hex: str, token: bytes | str) -> dict:
        if isinstance(token, bytes):
            token = base64.b64encode(token).decode("ascii")
        response = await self._client.post(
            "/timestamps/verify", json={"sha256": sha256_hex, "token": token}
        )
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()
