"""The preservation lifecycle (P104-S2, ADR 0279): the queue, DXAIP versions,
retries with backoff, triggers from events, deletion in the middleware and
the credentials section - against the mock middleware, which validates
every request against the BSI schemas."""

import base64
import datetime as dt
import os
from unittest.mock import AsyncMock

import httpx
import pytest
from archival_service.keystore import EnvKeyStore
from archival_service.main import app
from archival_service.models import PreservationRecord
from archival_service.preservation import mock_s4, schema, service, xaip
from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy import select

PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
ADMIN = {"X-DMS-Principal": "archival-test-preservation-admin"}
NOBODY = {"X-DMS-Principal": "archival-test-preservation-nobody"}
KEY = base64.b64encode(b"k" * 32).decode()
NOW = dt.datetime(2026, 11, 30, 10, 0, tzinfo=dt.UTC)
NS = {"xaip": schema.XAIP_NS, "og": xaip.OGDOC_NS, "dss": schema.DSS_NS}
DOC = "7d1e-lifecycle-doc"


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


def _document(**overrides) -> dict:
    return {
        "id": DOC,
        "title": "Bauantrag Lindenallee",
        "object_type_id": 11,
        "attributes": {},
        "current_version_number": 3,
        "created_by": "sachbearbeitung",
        "created_at": NOW.isoformat(),
        "retention_until": None,
        "deleted_at": None,
        **overrides,
    }


def _clients(mode: str = "on_registration", **document):
    documents = AsyncMock()
    documents.get_document.return_value = _document(**document)
    documents.get_document_as.return_value = _document(**document)
    documents.get_version.side_effect = lambda doc, n: {
        "version_number": n,
        "filename": f"antrag-v{n}.txt",
        "content_type": "text/plain",
        "size_bytes": 20,
        "created_at": NOW.isoformat(),
    }
    documents.download_version_content.side_effect = lambda doc, n: f"Inhalt {doc} v{n}".encode()
    documents.list_derived.return_value = []
    renderings = AsyncMock()
    renderings.get_pdf_archive_rendition.return_value = None
    object_types = AsyncMock()
    object_types.get_object_type.return_value = {"name": "Bauantrag", "preservation": mode}
    signatures = AsyncMock()
    signatures.incoming_validations.return_value = []
    signatures.list_signatures.return_value = []
    return documents, renderings, object_types, signatures


@pytest.fixture
async def setup(session_factory):
    """A runtime against the mock middleware, preservation switched on."""
    mock_app = mock_s4.create_app()
    documents, renderings, object_types, signatures = _clients()
    cases = AsyncMock()
    published = []

    async def publish(event_type, subject, payload):
        published.append((event_type, subject, payload))

    runtime = service.Runtime(
        session_factory=session_factory,
        keystore=EnvKeyStore(KEY),
        document_client=documents,
        rendering_client=renderings,
        object_type_client=object_types,
        signature_client=signatures,
        case_client=cases,
        publish=publish,
        transport_factory=lambda: httpx.ASGITransport(app=mock_app),
        max_attempts=3,
    )
    async with session_factory() as session:
        config = await service.get_config(session)
        config.enabled = True
        config.endpoint_url = "http://middleware.test/s4"
        await session.commit()
    runtime.mock = mock_app.state.mock
    runtime.published = published
    return runtime


async def _records(session_factory) -> list[PreservationRecord]:
    async with session_factory() as session:
        return list(
            (
                await session.execute(
                    select(PreservationRecord).order_by(PreservationRecord.version_number)
                )
            ).scalars()
        )


async def _enqueue(session_factory, *versions, trigger="on_registration"):
    async with session_factory() as session:
        for version in versions:
            await service.enqueue(session, DOC, version, trigger=trigger, principal="tester")
        await session.commit()


# --- packages -----------------------------------------------------------------------------


def test_a_delta_package_with_credentials_is_valid():
    version = xaip.DocumentVersion(
        document_id=DOC,
        version_number=3,
        title="Bauantrag",
        filename="antrag.pdf",
        content_type="application/pdf",
        content=b"%PDF-1.7",
        created_by="u",
        created_at=NOW,
        version_created_at=NOW,
        retention_until=dt.date(2040, 1, 1),
        credentials=[
            xaip.Credential("signature", b"\x30\x80cms"),
            xaip.Credential("report", b"<ValidationReport/>", {"runId": "r1"}),
            xaip.Credential("signature_info", attributes={"level": "QES", "signer": "Max"}),
        ],
    )
    submitter = xaip.Submitter("og-doc", "u", NOW)
    delta = xaip.build_dxaip(version, submitter, aoid="AOID-1", previous_version_id="V2")
    schema.validate(delta)
    assert delta.findtext("xaip:packageHeader/xaip:AOID", namespaces=NS) == "AOID-1"
    assert delta.findtext("xaip:updateSection/xaip:prevVersion", namespaces=NS) == "V2"
    credentials = delta.findall("xaip:credentialsSection/xaip:credential", NS)
    assert [c.get("relatedObjects") for c in credentials] == ["V3-file"] * 3
    assert delta.find(".//dss:Base64Signature", NS).get("Type") == "urn:ietf:rfc:5652"
    assert delta.find(".//og:validationReport", NS).get("runId") == "r1"
    pointers = [p.text for p in delta.iterfind(".//xaip:protectedObjectPointer", NS)]
    assert "V3-unit-cred-3" in pointers


async def test_credentials_are_collected_and_a_missing_service_is_skipped():
    documents, _, _, signatures = _clients()
    documents.list_derived.return_value = [
        {
            "id": "sig-doc",
            "derivation_type": "signature",
            "derived_from_version_number": 2,
            "current_version_number": 1,
            "deleted_at": None,
        },
        {"id": "other", "derivation_type": "redaction", "current_version_number": 1},
        {
            "id": "sig-old",
            "derivation_type": "signature",
            "derived_from_version_number": 1,
            "current_version_number": 1,
        },
    ]
    signatures.incoming_validations.return_value = [
        {"run_id": "run-1", "report_available": True, "indication": "TOTAL_PASSED"},
        {"run_id": "run-2", "report_available": False},
    ]
    signatures.validation_report.return_value = b"<ValidationReport/>"
    signatures.list_signatures.return_value = [
        {"version_number": 2, "level": "AES", "signer_display_name": "Erika"},
        {"version_number": 5, "level": "QES"},
    ]
    found = await service.collect_credentials(
        DOC, 2, document_client=documents, signature_client=signatures
    )
    assert [c.kind for c in found] == ["signature", "report", "signature_info"]

    signatures.incoming_validations.side_effect = httpx.ConnectError("down")
    signatures.list_signatures.side_effect = httpx.ConnectError("down")
    found = await service.collect_credentials(
        DOC, 2, document_client=documents, signature_client=signatures
    )
    assert [c.kind for c in found] == ["signature"]


# --- the queue ----------------------------------------------------------------------------


async def test_versions_go_in_order_the_first_as_xaip_the_next_as_dxaip(setup, session_factory):
    await _enqueue(session_factory, 1, 2)
    assert await service.run_tick(setup) == 1

    first, second = await _records(session_factory)
    # The same tick checked their evidence too (P104-S3).
    assert (first.state, second.state) == ("preserved", "preserved")
    assert first.aoid == second.aoid
    assert (first.middleware_version_id, second.middleware_version_id) == ("V1", "V2")
    sent = [r for r in setup.mock.requests if r in ("ArchiveSubmission", "ArchiveUpdate")]
    assert sent == ["ArchiveSubmission", "ArchiveUpdate"]
    stored = setup.mock.objects[first.aoid].versions
    delta = etree.fromstring(stored["V2"])
    assert etree.QName(delta).localname == "DXAIP"
    assert delta.findtext(".//xaip:prevVersion", namespaces=NS) == "V1"
    submitted = [e for e in setup.published if e[0] == "archival.preservation.submitted"]
    assert len(submitted) == 2


async def test_an_older_version_after_a_newer_one_is_cancelled(setup, session_factory):
    await _enqueue(session_factory, 3)
    await service.run_tick(setup)
    await _enqueue(session_factory, 2)
    await service.run_tick(setup)
    older = (await _records(session_factory))[0]
    assert older.version_number == 2 and older.state == "cancelled"
    assert "bereits archiviert" in older.error_message


async def test_a_transient_failure_backs_off_and_gives_up_after_the_limit(setup, session_factory):
    setup.transport_factory = lambda: httpx.MockTransport(
        lambda r: httpx.Response(503, text="<html>busy</html>")
    )
    await _enqueue(session_factory, 1)
    await service.run_tick(setup)
    (record,) = await _records(session_factory)
    assert record.state == "failed" and record.retryable is True
    assert record.next_retry_at is not None and record.attempts == 1

    # Not due yet: the tick leaves it alone.
    assert await service.run_tick(setup) == 0
    for _ in range(2):
        async with session_factory() as session:
            row = await session.get(PreservationRecord, record.id)
            row.next_retry_at = None
            await session.commit()
        await service.run_tick(setup)
    (record,) = await _records(session_factory)
    assert record.attempts == 3 and record.retryable is False
    assert "aufgegeben" in record.error_message


async def test_a_refused_version_holds_back_the_later_ones(setup, session_factory):
    setup.mock.reject_next = (mock_s4.RESULT_ERROR, None, "Format nicht zulässig")
    await _enqueue(session_factory, 1, 2)
    await service.run_tick(setup)
    first, second = await _records(session_factory)
    assert first.state == "failed" and first.retryable is False
    assert second.state == "pending"
    assert setup.published[-1][0] == "archival.preservation.failed"


async def test_the_tick_does_nothing_while_preservation_is_off(setup, session_factory):
    async with session_factory() as session:
        (await service.get_config(session)).enabled = False
        await session.commit()
    await _enqueue(session_factory, 1)
    assert await service.run_tick(setup) == 0
    assert setup.mock.requests == []


# --- triggers -----------------------------------------------------------------------------


async def test_registration_queues_the_current_version_only_for_on_registration_types(
    setup, session_factory
):
    await service.handle_event(setup, "document.registered", DOC, {}, "sachbearbeitung")
    (record,) = await _records(session_factory)
    assert (record.version_number, record.trigger, record.state) == (
        3,
        "on_registration",
        "pending",
    )

    setup.object_type_client.get_object_type.return_value = {"preservation": "on_close"}
    setup.document_client.get_document.return_value = _document(id="another")
    await service.handle_event(setup, "document.registered", "another", {}, None)
    assert len(await _records(session_factory)) == 1


async def test_a_registered_paper_item_without_a_scan_is_not_queued(setup, session_factory):
    """P108-S6 (ADR 0292): a paper item has no version to preserve."""
    setup.document_client.get_document.return_value = _document(
        id="paper", current_version_number=0
    )
    await service.handle_event(setup, "document.registered", "paper", {}, None)
    assert await _records(session_factory) == []


async def test_events_are_not_caught_up_while_off(setup, session_factory):
    async with session_factory() as session:
        (await service.get_config(session)).enabled = False
        await session.commit()
    await service.handle_event(setup, "document.registered", DOC, {}, None)
    assert await _records(session_factory) == []


async def test_a_closed_case_queues_the_snapshot_versions_of_on_close_types(setup, session_factory):
    setup.object_type_client.get_object_type.return_value = {"preservation": "on_close"}
    setup.case_client.list_document_references.return_value = [
        {"document_id": DOC, "snapshot_version_number": 2, "removed_at": None},
        {"document_id": "removed", "snapshot_version_number": 1, "removed_at": NOW.isoformat()},
        {"document_id": "no-snapshot", "snapshot_version_number": None, "removed_at": None},
    ]
    await service.handle_event(setup, "case.closed", "case-1", {}, None)
    (record,) = await _records(session_factory)
    assert (record.document_id, record.version_number, record.trigger) == (DOC, 2, "on_close")


async def test_a_new_version_follows_only_for_a_document_in_preservation(setup, session_factory):
    await service.handle_event(setup, "document.version.created", DOC, {"version_number": 4}, None)
    assert await _records(session_factory) == []
    await _enqueue(session_factory, 3, trigger="manual")
    await service.handle_event(setup, "document.version.created", DOC, {"version_number": 4}, None)
    assert [(r.version_number, r.trigger) for r in await _records(session_factory)] == [
        (3, "manual"),
        (4, "new_version"),
    ]


# --- deletion -----------------------------------------------------------------------------


async def test_a_final_deletion_in_og_doc_deletes_the_archive_object(setup, session_factory):
    await _enqueue(session_factory, 1, 2)
    await service.run_tick(setup)
    aoid = (await _records(session_factory))[0].aoid

    await service.handle_event(
        setup,
        "document.force_deleted",
        DOC,
        {"reason": "Aufbewahrungsfrist abgelaufen", "triggered_by": "system:retention-poll"},
        "system:retention-poll",
    )
    await service.run_tick(setup)

    records = await _records(session_factory)
    assert {r.state for r in records} == {"deleted"}
    assert aoid not in setup.mock.objects
    deletion = setup.mock.deletions[0]
    assert deletion["requestor"] == "system:retention-poll"
    assert "Aufbewahrungsfrist abgelaufen" in deletion["reason"]
    setup.document_client.note_deletion.assert_awaited_once()
    assert aoid in setup.document_client.note_deletion.await_args.args[1]
    assert setup.published[-1][0] == "archival.preservation.deleted"


async def test_a_refused_deletion_is_noted_and_kept_for_a_manual_retry(setup, session_factory):
    await _enqueue(session_factory, 1)
    await service.run_tick(setup)
    await service.handle_event(
        setup, "document.trash_purged", DOC, {"trigger": "manual_purge"}, "u"
    )
    setup.mock.reject_next = (mock_s4.RESULT_ERROR, None, "Aufbewahrungsfrist läuft noch")
    await service.run_tick(setup)

    (record,) = await _records(session_factory)
    assert record.state in ("submitted", "preserved") and record.deleted_at is None
    assert record.retryable is False and "abgelehnt" in record.deletion_result
    assert "läuft noch" in setup.document_client.note_deletion.await_args.args[1]
    assert await service.run_tick(setup) == 0, "not retried by itself"


async def test_deleting_a_document_that_never_reached_the_middleware_sends_nothing(
    setup, session_factory
):
    async with session_factory() as session:
        (await service.get_config(session)).enabled = False
        await session.commit()
    await _enqueue(session_factory, 1)
    await service.handle_event(setup, "document.records_quarantine.auto_deleted", DOC, {}, None)
    async with session_factory() as session:
        (await service.get_config(session)).enabled = True
        await session.commit()
    await service.run_tick(setup)
    (record,) = await _records(session_factory)
    assert record.state == "cancelled"
    assert setup.mock.requests == []


# --- the API ------------------------------------------------------------------------------


@pytest.fixture
def client():
    mock_app = mock_s4.create_app()
    with TestClient(app) as c:
        documents, renderings, object_types, signatures = _clients()
        app.state.document_client = documents
        app.state.rendering_client = renderings
        app.state.object_type_client = object_types
        app.state.signature_client = signatures
        app.state.keystore = EnvKeyStore(KEY)
        app.state.preservation_transport = httpx.ASGITransport(app=mock_app)
        app.state.publish_event = AsyncMock()
        c.mock = mock_app.state.mock
        yield c
        del app.state.preservation_transport
        del app.state.publish_event


def _enable(client):
    response = client.put(
        "/preservation/config",
        json={"enabled": True, "endpoint_url": "http://middleware.test/s4"},
        headers=ADMIN,
    )
    assert response.status_code == 200, response.text


def test_a_manual_submission_of_a_later_version_is_a_delta(client):
    _enable(client)
    first = client.post(
        f"/preservation/documents/{DOC}/submit", json={"version_number": 2}, headers=ADMIN
    ).json()
    second = client.post(f"/preservation/documents/{DOC}/submit", headers=ADMIN).json()
    assert first["aoid"] == second["aoid"]
    assert second["middleware_version_id"] == "V3"
    assert client.mock.requests == ["ArchiveSubmission", "ArchiveUpdate"]


def test_retry_restarts_a_failed_record_and_needs_the_admin_permission(client):
    _enable(client)
    client.mock.reject_next = (mock_s4.RESULT_ERROR, None, "kurz nicht")
    failed = client.post(f"/preservation/documents/{DOC}/submit", headers=ADMIN).json()
    assert failed["state"] == "failed"

    path = f"/preservation/records/{failed['id']}/retry"
    assert client.post(path, headers=NOBODY).status_code == 403
    retried = client.post(path, headers=ADMIN).json()
    assert retried["state"] == "submitted"
    assert client.post(path, headers=ADMIN).status_code == 409


def test_settings_changes_are_audited_without_secrets(client):
    client.put(
        "/preservation/config",
        json={"client_cert_pem": "", "profile": "urn:x", "clear_client_key": True},
        headers=ADMIN,
    )
    event_type, subject, payload = app.state.publish_event.await_args.args
    assert event_type == "archival.preservation.config_changed"
    assert payload["fields"] == ["clear_client_key", "client_cert_pem", "profile"]
    assert "BEGIN" not in str(payload)


async def test_the_sensors_count_states_and_overdue_work(session_factory):
    from types import SimpleNamespace

    from archival_service import metrics
    from dms_metrics_client import SensorRegistry

    async with session_factory() as session:
        old = NOW - dt.timedelta(days=3)
        for version, state, retryable in ((1, "failed", False), (2, "pending", None)):
            session.add(
                PreservationRecord(
                    document_id=DOC,
                    version_number=version,
                    state=state,
                    retryable=retryable,
                    submitted_by="t",
                    attempts=1,
                    created_at=old,
                    updated_at=old,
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
    states = await samplers["archival.preservation.records"]()
    assert states[("failed_final",)] == 1 and states[("pending",)] == 1
    assert await samplers["archival.preservation.overdue"]() == 2
