"""The installation's schema state for fleet-management (P106-S4, ADR 0290):
each active instance's health endpoint asked, summed up per service type."""

from datetime import UTC, datetime

import httpx
from registry_service import schema_status
from registry_service.schemas import InstanceOut

NOW = datetime.now(UTC)


def _instance(service_type: str, address: str, *, healthy=True, status="active") -> InstanceOut:
    return InstanceOut(
        instance_id=f"{service_type}-{address}",
        service_type=service_type,
        version="1",
        capabilities=[],
        health_endpoint="/healthz",
        address=f"http://{address}:8000",
        registered_at=NOW,
        last_heartbeat_at=NOW,
        healthy=healthy,
        status=status,
    )


ANSWERS = {
    "doc-old": {"schema": {"last_step": "document-0001", "pending": []}},
    "doc-new": {"schema": {"last_step": "document-0002", "pending": []}},
    "folder-a": {"schema": {"last_step": "folder-0003", "pending": [], "pending_contract": ["x"]}},
    "folder-b": {"schema": {"last_step": "folder-0003", "pending": []}},
    "case-a": {"schema": {"last_step": "case-0001", "pending": ["case-0002"]}},
    "gateway": {"status": "ok"},  # no schema of its own
}


def _client() -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host == "storage-gone":
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200, json=ANSWERS[host])

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_converged_mixed_pending_and_unreachable_types():
    instances = [
        _instance("document-service", "doc-old"),
        _instance("document-service", "doc-new"),
        _instance("folder-service", "folder-a"),
        _instance("folder-service", "folder-b"),
        _instance("case-service", "case-a"),
        _instance("gateway-service", "gateway"),
        _instance("storage-service", "storage-gone"),
        # Neither an unhealthy nor a draining instance is asked.
        _instance("folder-service", "nowhere", healthy=False),
        _instance("folder-service", "draining", status="draining"),
    ]
    async with _client() as client:
        summary = await schema_status.collect(instances, client)
    by_type = {s["service_type"]: s for s in summary["services"]}
    assert summary["converged"] is False
    assert summary["not_converged"] == ["case-service", "document-service", "storage-service"]
    assert by_type["document-service"]["last_steps"] == ["document-0001", "document-0002"]
    assert by_type["case-service"]["pending"] == ["case-0002"]
    assert by_type["storage-service"]["unreachable"] == 1
    assert by_type["folder-service"]["converged"] and by_type["folder-service"]["instances"] == 2
    assert by_type["gateway-service"]["converged"] and not by_type["gateway-service"]["has_schema"]
    # Waiting contract steps are reported but don't hold a rollout.
    assert summary["pending_contract"] == ["folder-service"]


async def test_all_converged():
    instances = [_instance("folder-service", "folder-a"), _instance("folder-service", "folder-b")]
    async with _client() as client:
        summary = await schema_status.collect(instances, client)
    assert summary["converged"] is True and summary["not_converged"] == []
