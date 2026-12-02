from datetime import UTC, datetime

from reporting_service import reports
from reporting_service.schemas import DocumentVolumeEntry


class FakeWorkflowClient:
    def __init__(self, instances, tasks_by_instance):
        self._instances = instances
        self._tasks_by_instance = tasks_by_instance

    async def list_active_instances(self):
        return self._instances

    async def list_tasks(self, instance_id):
        return self._tasks_by_instance.get(instance_id, [])


class FakeStorageClient:
    def __init__(self, usage):
        self._usage = usage

    async def get_usage(self):
        return self._usage


class FakeLicenseClient:
    def __init__(self, status):
        self._status = status

    async def get_status(self):
        return self._status


class FakeAuditClient:
    def __init__(self, events):
        self._events = events

    async def list_events(
        self, *, principal_id=None, actor=None, since=None, until=None, limit=5000
    ):
        return self._events


async def test_document_volume_delegates_to_repository(session):
    from reporting_service import repository

    await repository.record_document_created(
        session, document_id="doc-1", folder_id="f1", occurred_at=datetime(2026, 1, 1, tzinfo=UTC)
    )

    entries = await reports.document_volume(
        session, since=None, until=None, folder_id=None, group_by="day"
    )

    assert entries == [DocumentVolumeEntry(period="2026-01-01", folder_id="f1", count=1)]


async def test_open_workflow_tasks_flattens_instances_and_tasks():
    client = FakeWorkflowClient(
        instances=[{"id": "i1", "process_definition_id": 3, "business_key": "bk-1"}],
        tasks_by_instance={
            "i1": [{"id": "t1", "name": "Freigabe", "lane": "Manager"}],
        },
    )

    entries = await reports.open_workflow_tasks(client)

    assert len(entries) == 1
    assert entries[0].instance_id == "i1"
    assert entries[0].task_name == "Freigabe"
    assert entries[0].lane == "Manager"


async def test_open_workflow_tasks_empty_without_active_instances():
    client = FakeWorkflowClient(instances=[], tasks_by_instance={})

    entries = await reports.open_workflow_tasks(client)

    assert entries == []


async def test_storage_usage_maps_raw_entries():
    client = FakeStorageClient(
        usage=[{"backend": "local", "object_count": 3, "total_size_bytes": 900}]
    )

    entries = await reports.storage_usage(client)

    assert entries[0].backend == "local"
    assert entries[0].object_count == 3


async def test_license_utilization_flattens_dimensions():
    client = FakeLicenseClient(
        status={
            "installed": True,
            "valid": True,
            "documents": {"limit": 1000, "current": 842, "exceeded": False},
            "storage_gb": {"limit": 50, "current": 12.3, "exceeded": False},
            "users": {"limit": 25, "current": 30, "exceeded": True},
        }
    )

    entries = await reports.license_utilization(client)

    assert len(entries) == 3
    by_dimension = {e.dimension: e for e in entries}
    assert by_dimension["documents"].limit == 1000
    assert by_dimension["documents"].current == 842
    assert by_dimension["documents"].exceeded is False
    assert by_dimension["storage_gb"].current == 12.3
    assert by_dimension["users"].exceeded is True


async def test_license_utilization_without_an_installed_license_returns_one_row():
    client = FakeLicenseClient(status={"installed": False, "valid": False})

    entries = await reports.license_utilization(client)

    assert len(entries) == 1
    assert entries[0].dimension == "license"
    assert entries[0].limit is None
    assert entries[0].exceeded is False


async def test_user_activity_aggregates_by_actor_and_event_type():
    client = FakeAuditClient(
        events=[
            {"actor": "alice", "event_type": "document.created"},
            {"actor": "alice", "event_type": "document.created"},
            {"actor": "alice", "event_type": "document.deleted"},
            {"actor": "bob", "event_type": "document.created"},
            {"actor": None, "event_type": "registry.instance.registered"},
        ]
    )

    entries = await reports.user_activity(
        client, principal_id="alice", actor=None, since=None, until=None
    )

    by_key = {(e.actor, e.event_type): e.count for e in entries}
    assert by_key[("alice", "document.created")] == 2
    assert by_key[("alice", "document.deleted")] == 1
    assert by_key[("bob", "document.created")] == 1
    assert ("None", "registry.instance.registered") not in by_key
    assert len(entries) == 3


def test_to_csv_produces_header_and_rows():
    content = reports.to_csv(["a", "b"], [["1", "2"], ["3", "4"]])

    text = content.decode("utf-8")
    assert "a,b" in text
    assert "1,2" in text
    assert "3,4" in text


def test_to_pdf_produces_nonempty_pdf_bytes():
    content = reports.to_pdf("Test-Bericht", ["a", "b"], [["1", "2"]])

    assert content.startswith(b"%PDF")
    assert len(content) > 100


async def test_pdf_reports_are_tagged_by_rendering_service_with_german_labels(monkeypatch):
    """P105-S24 (ADR 0286): the report goes to rendering-service's
    /render/report-table with German title and column labels; on failure the
    untagged reportlab PDF is returned."""
    import httpx

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["principal"] = request.headers.get("x-dms-principal")
        seen["json"] = __import__("json").loads(request.content)
        return httpx.Response(200, content=b"%PDF-tagged")

    real_client = httpx.AsyncClient

    def client(**kwargs):
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(reports.httpx, "AsyncClient", client)
    pdf = await reports.to_tagged_pdf(
        "http://rendering",
        "reporting-service",
        "user_activity",
        ["actor", "count"],
        [["anna", "3"]],
    )
    assert pdf == b"%PDF-tagged"
    assert seen["path"] == "/render/report-table" and seen["principal"] == "reporting-service"
    assert seen["json"] == {
        "title": "Nutzeraktivität",
        "headers": ["Akteur", "Anzahl"],
        "rows": [["anna", "3"]],
    }

    def failing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502)

    monkeypatch.setattr(
        reports.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(failing), **kwargs),
    )
    fallback = await reports.to_tagged_pdf(
        "http://rendering", "x", "user_activity", ["actor"], [["anna"]]
    )
    assert fallback.startswith(b"%PDF") and fallback != b"%PDF-tagged"
    assert await reports.to_tagged_pdf(None, "x", "storage_usage", ["backend"], [])
