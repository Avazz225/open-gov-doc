"""The full reindex (P107-S1, ADR 0291): a run walks every version, reindexes
each document once, asks rendering-service for a current plain-text version
without search text, backfills hand-folder references, and is resumable -
each batch commits its cursor. The owners are fakes here; the index is real."""

import uuid
from datetime import UTC, datetime

from dms_db_base import make_session_factory
from search_service import reindex_job, repository
from search_service.models import ReindexRun


def _doc(doc_id: str, version: int, folder: str = "f1") -> dict:
    now = datetime.now(UTC).isoformat()
    return {
        "id": doc_id,
        "title": f"Dokument {doc_id}",
        "folder_id": folder,
        "object_type_id": None,
        "attributes": {},
        "current_version_number": version,
        "created_by": "u",
        "created_at": now,
        "updated_at": now,
        "deleted_at": None,
        "registered_at": None,
        "provenance": None,
    }


class Documents:
    def __init__(self, versions, docs):
        self.versions, self.docs = versions, docs

    async def list_versions(self, *, after_id, limit):
        return [v for v in self.versions if v["id"] > after_id][:limit]

    async def get(self, document_id):
        return self.docs.get(document_id)

    async def has_active_quarantine(self, document_id):
        return False


class Folders:
    def __init__(self, references):
        self.references = references

    async def get(self, folder_id):
        return {"id": folder_id, "name": f"Ordner {folder_id} (neu)"}

    async def list_references(self, *, after_id, limit):
        return [r for r in self.references if r["id"] > after_id][:limit]


class NoText:
    async def get_full_text(self, document_id, version_number):
        return None


class Rendering:
    def __init__(self):
        self.requested = []

    async def get_substitute_text(self, document_id, version_number):
        return None

    async def process_version(self, document_id, version_number):
        self.requested.append((document_id, version_number))


def _version(vid, doc_id, number, content_type="application/pdf"):
    return {"id": vid, "document_id": doc_id, "version_number": number,
            "content_type": content_type, "filename": "x", "size_bytes": 1,
            "created_at": datetime.now(UTC).isoformat()}  # fmt: skip


async def _queue(factory) -> str:
    run_id = str(uuid.uuid4())
    async with factory() as session:
        session.add(ReindexRun(
            id=run_id, state="queued", phase="documents", started_by="ops",
            created_at=datetime.now(UTC), version_cursor=0, reference_cursor=0,
            documents_done=0, documents_failed=0, renditions_requested=0, references_done=0,
        ))  # fmt: skip
        await session.commit()
    return run_id


async def test_a_run_reindexes_renders_plain_text_and_backfills_references(engine):
    factory = make_session_factory(engine)
    versions = [
        _version(1, "d1", 1),
        _version(2, "d1", 2),  # a document is reindexed once per batch
        _version(3, "d2", 1, "text/plain; charset=utf-8"),  # current, no text yet
        _version(4, "d3", 1, "text/plain"),  # not current any more
        _version(5, "d3", 2),
    ]
    docs = {"d1": _doc("d1", 2), "d2": _doc("d2", 1), "d3": _doc("d3", 2)}
    references = [
        {"id": 7, "folder_id": "hand", "document_id": "d1", "added_by": "u",
         "added_at": datetime.now(UTC).isoformat()},
    ]  # fmt: skip
    rendering = Rendering()
    clients = dict(document_client=Documents(versions, docs), folder_client=Folders(references),
                   ocr_client=NoText(), rendering_client=rendering)  # fmt: skip
    run_id = await _queue(factory)

    # Small batches: the run takes several ticks and keeps its cursor between them.
    ticks = 0
    while await reindex_job.run_one_batch(factory, batch_size=2, **clients):
        ticks += 1
        assert ticks < 20
    async with factory() as session:
        run = await session.get(ReindexRun, run_id)
        assert run.state == "completed" and run.phase == "references"
        assert run.version_cursor == 5 and run.reference_cursor == 7
        assert run.documents_done == 4  # d1 twice (two batches), d2, d3
        assert run.references_done == 1 and run.documents_failed == 0
        indexed = await repository.get_document(session, "d1")
        assert indexed.folder_name == "Ordner f1 (neu)"  # the current folder name
        refs = await repository.list_folder_references(
            session, folder_id="hand", limit=10, offset=0
        )
        assert [ref.document_id for ref, _title in refs] == ["d1"]
    assert rendering.requested == [("d2", 1)]


async def test_a_failing_document_is_counted_and_the_run_goes_on(engine):
    factory = make_session_factory(engine)

    class Broken(Documents):
        async def get(self, document_id):
            if document_id == "bad":
                raise RuntimeError("owner says no")
            return await super().get(document_id)

    versions = [_version(1, "bad", 1), _version(2, "ok", 1)]
    clients = dict(document_client=Broken(versions, {"ok": _doc("ok", 1)}),
                   folder_client=Folders([]), ocr_client=NoText(),
                   rendering_client=Rendering())  # fmt: skip
    run_id = await _queue(factory)
    while await reindex_job.run_one_batch(factory, **clients):
        pass
    async with factory() as session:
        run = await session.get(ReindexRun, run_id)
        assert run.state == "completed"
        assert run.documents_done == 1 and run.documents_failed == 1


def test_the_reindex_endpoints_need_admin_monitoring():
    """P107-S1: starting and listing runs is operations (`admin.monitoring`);
    one run at a time."""
    from fastapi.testclient import TestClient
    from search_service.main import app

    class Grants:
        async def has_permission(self, principal, permission):
            return principal == "ops" and permission == "admin.monitoring"

        async def close(self):
            pass

    with TestClient(app) as client:
        original = app.state.permission_client
        app.state.permission_client = Grants()
        try:
            assert client.post("/reindex").status_code == 401
            assert client.post("/reindex", headers={"X-DMS-Principal": "nobody"}).status_code == 403
            first = client.post("/reindex", headers={"X-DMS-Principal": "ops"})
            assert first.status_code == 202 and first.json()["state"] == "queued"
            assert client.post("/reindex", headers={"X-DMS-Principal": "ops"}).status_code == 409
            runs = client.get("/reindex", headers={"X-DMS-Principal": "ops"}).json()
            assert runs[0]["id"] == first.json()["id"]
        finally:
            app.state.permission_client = original
