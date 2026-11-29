"""The export history's audit client (P101-S3a, ADR 0274): it sends its
service principal. Without one audit-service answered 401, the fail-open
client returned [], and every PDF export carried an empty export history."""

import os

import httpx
from document_service.audit_client import AuditServiceClient

AUDIT_SERVICE_URL = os.environ.get("TEST_AUDIT_SERVICE_URL", "http://localhost:8002")


async def test_audit_service_accepts_the_client():
    client = AuditServiceClient(AUDIT_SERVICE_URL)
    try:
        response = await client._client.get("/events", params={"limit": 1})
    finally:
        await client.close()
    assert response.status_code == 200, response.text


async def test_export_history_is_read_and_mapped():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json=[
                {
                    "occurred_at": "2026-11-28T10:00:00+00:00",
                    "actor": "alice",
                    "event_type": "document.exported",
                }
            ],
        )

    client = AuditServiceClient("http://audit.test")
    client._client = httpx.AsyncClient(
        base_url="http://audit.test",
        headers=client._client.headers,
        transport=httpx.MockTransport(handler),
    )
    try:
        history = await client.list_export_history("doc-1")
    finally:
        await client.close()
    assert seen[0].headers["X-DMS-Principal"] == "document-service"
    assert seen[0].url.params["subject"] == "doc-1"
    assert history == [
        {"happened_at": history[0]["happened_at"], "actor": "alice", "action": "exported"}
    ]
    assert history[0]["happened_at"].startswith("2026-11-28")
