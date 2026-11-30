"""Evidence records and restoring (P104-S3, ADR 0279): fetched, kept,
checked against the middleware's copy, renewed, carried in the export
packages, deleted with the archive object; a version written back from the
middleware when OG Doc's own copy is gone."""

import base64
import datetime as dt
import hashlib
import io
import json
import os
import zipfile
from unittest.mock import AsyncMock

import httpx
import pytest
from archival_service import general_export, repository
from archival_service.keystore import EnvKeyStore
from archival_service.main import app
from archival_service.models import PreservationEvidence, PreservationRecord
from archival_service.preservation import evidence, mock_s4, service
from archival_service.preservation.backend import EvidenceRecord, Result, VerifyResult
from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy import select

PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
ADMIN = {"X-DMS-Principal": "archival-test-preservation-admin"}
NOBODY = {"X-DMS-Principal": "archival-test-preservation-nobody"}
KEY = base64.b64encode(b"k" * 32).decode()
NOW = dt.datetime(2026, 11, 30, 10, 0, tzinfo=dt.UTC)
DOC = "5c2b-evidence-doc"


def _content(version: int) -> bytes:
    return f"Inhalt {DOC} v{version}".encode()


@pytest.fixture(scope="session", autouse=True)
def _grant_preservation_admin():
    with httpx.Client(base_url=PERMISSION_SERVICE_URL, timeout=10.0) as pc:
        role_id = next(
            r["id"] for r in pc.get("/roles").json() if r["name"] == "domain-admin-preservation"
        )
        existing = pc.get("/role-assignments", params={"principal_id": ADMIN["X-DMS-Principal"]})
        if not any(a["role_id"] == role_id for a in existing.json()):
            pc.post(
                "/role-assignments",
                json={
                    "principal_type": "user",
                    "principal_id": ADMIN["X-DMS-Principal"],
                    "role_id": role_id,
                    "resource_id": "root",
                },
            ).raise_for_status()


def _clients():
    documents = AsyncMock()
    document = {
        "id": DOC,
        "title": "Genehmigung",
        "object_type_id": None,
        "attributes": {},
        "current_version_number": 2,
        "created_by": "u",
        "created_at": NOW.isoformat(),
        "retention_until": None,
        "deleted_at": None,
        "dehydrated_at": None,
    }
    documents.get_document.return_value = document
    documents.get_document_as.return_value = document
    documents.get_version.side_effect = lambda doc, n: {
        "version_number": n,
        "filename": f"genehmigung-v{n}.txt",
        "content_type": "text/plain",
        "size_bytes": 30,
        "created_at": NOW.isoformat(),
        "storage_object_key": f"documents/{doc}/v{n}",
    }
    documents.download_version_content.side_effect = lambda doc, n: _content(n)
    documents.list_derived.return_value = []
    renderings = AsyncMock()
    renderings.get_pdf_archive_rendition.return_value = None
    object_types = AsyncMock()
    return documents, renderings, object_types


@pytest.fixture
async def runtime(session_factory):
    mock_app = mock_s4.create_app()
    documents, renderings, object_types = _clients()
    published = []

    async def publish(event_type, subject, payload):
        published.append((event_type, subject, payload))

    rt = service.Runtime(
        session_factory=session_factory,
        keystore=EnvKeyStore(KEY),
        document_client=documents,
        rendering_client=renderings,
        object_type_client=object_types,
        storage_client=AsyncMock(),
        publish=publish,
        transport_factory=lambda: httpx.ASGITransport(app=mock_app),
    )
    async with session_factory() as session:
        config = await service.get_config(session)
        config.enabled = True
        config.endpoint_url = "http://middleware.test/s4"
        config.evidence_check_days = 30
        await session.commit()
    rt.mock = mock_app.state.mock
    rt.published = published
    return rt


async def _records(session_factory) -> list[PreservationRecord]:
    async with session_factory() as session:
        rows = await session.execute(
            select(PreservationRecord).order_by(PreservationRecord.version_number)
        )
        return list(rows.scalars())


async def _evidence_rows(session_factory) -> list[PreservationEvidence]:
    async with session_factory() as session:
        rows = await session.execute(
            select(PreservationEvidence).order_by(PreservationEvidence.fetched_at)
        )
        return list(rows.scalars())


async def _submitted(runtime, session_factory, *versions) -> list[PreservationRecord]:
    """Versions handed over, without the evidence check."""
    async with session_factory() as session:
        for version in versions:
            await service.enqueue(session, DOC, version, trigger="manual", principal="tester")
        config = await service.get_config(session)
        backend = service.build_backend(
            config, keystore=runtime.keystore, transport=runtime.transport_factory()
        )
        await service.process_document(session, DOC, runtime, config, backend, check_evidence=False)
        await backend.close()
        await session.commit()
    return await _records(session_factory)


# --- the check ------------------------------------------------------------------------


async def test_the_next_tick_fetches_and_verifies_the_evidence(runtime, session_factory):
    records = await _submitted(runtime, session_factory, 1, 2)
    assert {r.state for r in records} == {"submitted"}
    assert await service.run_tick(runtime) == 1

    records = await _records(session_factory)
    assert {r.state for r in records} == {"preserved"}
    assert all(r.last_verify_ok and r.last_evidence_at for r in records)
    assert records[0].evidence_due_at > dt.datetime.now(dt.UTC) + dt.timedelta(days=29)
    rows = await _evidence_rows(session_factory)
    assert sorted(r.version_id for r in rows) == ["V1", "V2"]
    assert rows[0].data.startswith(mock_s4.FIXTURE_PREFIX) and rows[0].verify_ok
    verified = [p for p in runtime.published if p[0] == "archival.preservation.verified"]
    assert len(verified) == 2 and verified[0][2]["ok"] is True
    assert runtime.mock.requests.count("ArchiveEvidence") == 1
    # Not due again for 30 days: the next tick leaves it alone.
    assert await service.run_tick(runtime) == 0


async def test_no_evidence_yet_is_not_an_error(runtime, session_factory):
    await _submitted(runtime, session_factory, 1)
    runtime.mock.evidence_pending = True
    await service.run_tick(runtime)
    (record,) = await _records(session_factory)
    assert record.state == "submitted" and record.last_verify_ok is None
    assert "Noch kein Beweisnachweis" in record.evidence_message
    assert record.evidence_due_at < dt.datetime.now(dt.UTC) + dt.timedelta(hours=2)


async def test_a_changed_copy_in_the_middleware_fails_the_check(runtime, session_factory):
    (record,) = await _submitted(runtime, session_factory, 1)
    stored = runtime.mock.objects[record.aoid].versions
    package = etree.fromstring(stored["V1"])
    binary = package.find(".//{http://www.bsi.bund.de/tr-esor/xaip}binaryData")
    binary.text = base64.b64encode(b"manipuliert").decode()
    stored["V1"] = etree.tostring(package)

    await service.run_tick(runtime)
    (record,) = await _records(session_factory)
    assert record.state == "submitted" and record.last_verify_ok is False
    assert "Prüfsumme" in record.evidence_message
    # Looked at again tomorrow, not hammered.
    assert record.evidence_due_at < dt.datetime.now(dt.UTC) + dt.timedelta(days=2)
    assert runtime.published[-1][2]["ok"] is False


async def test_a_renewed_evidence_record_is_kept_as_a_new_row(session_factory):
    async with session_factory() as session:
        record = PreservationRecord(
            document_id=DOC,
            version_number=1,
            state="submitted",
            aoid="A-1",
            middleware_version_id="V1",
            file_sha256=hashlib.sha256(_content(1)).hexdigest(),
            submitted_by="t",
            attempts=1,
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(record)
        await session.flush()
        from archival_service.preservation import xaip

        version = xaip.DocumentVersion(
            document_id=DOC,
            version_number=1,
            title="T",
            filename="a.txt",
            content_type="text/plain",
            content=_content(1),
            created_by="u",
            created_at=NOW,
            version_created_at=NOW,
            retention_until=dt.date(2040, 1, 1),
        )
        package = xaip.build_xaip(version, xaip.Submitter("c", "u", NOW))
        backend = AsyncMock()
        backend.retrieve.return_value = package
        backend.verify.return_value = VerifyResult(Result(major="urn:x:Success"))
        for data in (b"first", b"first", b"renewed"):
            backend.evidence.return_value = [EvidenceRecord("A-1", "V1", "asn1", data)]
            record.evidence_due_at = None
            await evidence.check_records(session, [record], backend, check_days=30)
        await session.commit()
    rows = await _evidence_rows(session_factory)
    assert [r.data for r in rows] == [b"first", b"renewed"]


async def test_deleting_the_archive_object_removes_its_evidence(runtime, session_factory):
    await _submitted(runtime, session_factory, 1)
    await service.run_tick(runtime)
    assert len(await _evidence_rows(session_factory)) == 1
    await service.handle_event(runtime, "document.force_deleted", DOC, {"reason": "Frist"}, "sys")
    await service.run_tick(runtime)
    assert await _evidence_rows(session_factory) == []


# --- exports ----------------------------------------------------------------------------


async def test_the_export_packages_carry_the_evidence(runtime, session_factory):
    await _submitted(runtime, session_factory, 1, 2)
    await service.run_tick(runtime)

    async def lookup(document_id, version_number):
        async with session_factory() as session:
            return await service.evidence_files(session, document_id, version_number)

    package = await general_export.build_document_export_package(
        DOC, document_client=runtime.document_client, leser_name="Archiv", evidence=lookup
    )
    names = zipfile.ZipFile(io.BytesIO(package)).namelist()
    assert f"beweiswerterhaltung/{DOC}_V2.ers" in names
    note = json.loads(
        zipfile.ZipFile(io.BytesIO(package)).read(f"beweiswerterhaltung/{DOC}_V2.json")
    )
    assert note["evidence_record"]["verify_ok"] is True
    assert note["file_sha256"] == hashlib.sha256(_content(2)).hexdigest()

    xjustiz = await general_export.build_document_export_package_xjustiz(
        DOC, document_client=runtime.document_client, empfaenger_name="Gericht", evidence=lookup
    )
    assert f"beweiswerterhaltung/{DOC}_V2.ers" in zipfile.ZipFile(io.BytesIO(xjustiz)).namelist()

    async with session_factory() as session:
        assert await service.evidence_files(session, "not-preserved", 1) == []


# --- the API -----------------------------------------------------------------------------


@pytest.fixture
def client():
    mock_app = mock_s4.create_app()
    with TestClient(app) as c:
        documents, renderings, object_types = _clients()
        app.state.document_client = documents
        app.state.rendering_client = renderings
        app.state.object_type_client = object_types
        app.state.storage_client = AsyncMock()
        app.state.keystore = EnvKeyStore(KEY)
        app.state.preservation_transport = httpx.ASGITransport(app=mock_app)
        app.state.publish_event = AsyncMock()
        c.mock = mock_app.state.mock
        c.put(
            "/preservation/config",
            json={"enabled": True, "endpoint_url": "http://middleware.test/s4"},
            headers=ADMIN,
        ).raise_for_status()
        yield c
        del app.state.preservation_transport
        del app.state.publish_event


def _submit(client, version=None) -> dict:
    body = {"version_number": version} if version else {}
    record = client.post(f"/preservation/documents/{DOC}/submit", json=body, headers=ADMIN).json()
    assert record["state"] == "submitted", record
    return record


def test_check_now_download_and_history(client):
    record = _submit(client)
    path = f"/preservation/records/{record['id']}"
    assert client.get(f"{path}/evidence", headers=ADMIN).status_code == 404

    # A reader without preservation.submit may look, not trigger.
    assert client.post(f"{path}/check", headers=NOBODY).status_code == 403
    checked = client.post(f"{path}/check", headers=ADMIN).json()
    assert checked["state"] == "preserved" and checked["last_verify_ok"] is True

    download = client.get(f"{path}/evidence", headers=NOBODY)
    assert download.status_code == 200
    assert download.content.startswith(mock_s4.FIXTURE_PREFIX)
    assert "beweisnachweis-" in download.headers["content-disposition"]
    history = client.get(f"{path}/evidence-history", headers=NOBODY).json()
    assert len(history) == 1 and history[0]["verify_ok"] is True and "data" not in history[0]


def test_restore_writes_the_middleware_copy_back_only_when_needed(client):
    record = _submit(client)
    path = f"/preservation/records/{record['id']}/restore"
    roles = {**ADMIN, "X-DMS-Roles": "dms-admin"}
    assert client.post(path, headers=ADMIN).status_code == 403, "retrieval role missing"
    intact = client.post(path, headers=roles)
    assert intact.status_code == 409 and "intakt" in intact.json()["detail"]

    documents = app.state.document_client
    documents.download_version_content.side_effect = httpx.HTTPStatusError(
        "gone", request=httpx.Request("GET", "http://d"), response=httpx.Response(404)
    )
    documents.get_document.return_value = {
        **documents.get_document.return_value,
        "dehydrated_at": NOW.isoformat(),
    }
    restored = client.post(path, headers=roles).json()
    assert restored["restored_bytes"] == len(_content(2)) and restored["rehydrated"] is True
    app.state.storage_client.upload.assert_awaited_once_with(
        f"documents/{DOC}/v2", _content(2), "text/plain"
    )
    documents.mark_rehydrated.assert_awaited_once_with(DOC)
    event = app.state.publish_event.await_args.args
    assert event[0] == "archival.preservation.restored" and event[2]["own_copy"] == "missing"


async def test_retrieval_falls_back_to_the_middleware_when_the_archive_copy_is_gone(
    client, session
):
    _submit(client)
    transfer = await repository.create_transfer(session, DOC)
    await repository.update_status(
        session,
        transfer,
        status="dehydrated",
        released_at=NOW,
        dehydrated_at=NOW,
        storage_object_key="archive/doc/x",
        checksum_sha256="abc",
        archive_format="pdf_a",
        encrypted=True,
    )
    await session.commit()
    app.state.storage_client.download_archive_copy.side_effect = httpx.ConnectError("lost")

    response = client.post(
        f"/archival-transfers/{transfer.id}/retrieve",
        headers={**ADMIN, "X-DMS-Roles": "dms-admin"},
    )
    assert response.status_code == 200, response.text
    app.state.storage_client.upload.assert_awaited_once_with(
        f"documents/{DOC}/v2", _content(2), "text/plain"
    )


async def test_the_sensor_counts_failed_checks(session_factory):
    from types import SimpleNamespace

    from archival_service import metrics
    from dms_metrics_client import SensorRegistry

    async with session_factory() as session:
        session.add(
            PreservationRecord(
                document_id=DOC,
                version_number=1,
                state="submitted",
                aoid="A",
                last_verify_ok=False,
                submitted_by="t",
                attempts=1,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        await session.commit()
    registry = SensorRegistry("archival-service", is_active=lambda _name: True)
    metrics.build_sensors(
        registry,
        SimpleNamespace(
            state=SimpleNamespace(session_factory=session_factory, preservation_overdue_hours=24)
        ),
    )
    samplers = {g._name: s for g, s in registry._async_samplers}
    assert (await samplers["archival.preservation.records"]())[("verify_failed",)] == 1
