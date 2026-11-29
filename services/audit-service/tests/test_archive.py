"""Archived segments (P101-S3a, ADR 0274): offloading closed months, pinned
events, the anchor, streamed and full verification, and tampering."""

import base64
import hashlib
from datetime import UTC, datetime

import pytest
from audit_service import archive, repository, retention, segments
from audit_service.models import AuditEvent, AuditSegment
from dms_db_base import make_session_factory
from dms_eventbus_client import Event
from sqlalchemy import func, select, text, update


class FakeStorage:
    def __init__(self):
        self.objects: dict[str, bytes] = {}

    async def put(self, key, data, content_type):
        self.objects[key] = data
        return {"object_key": key}

    async def get(self, key):
        return self.objects[key]

    async def delete(self, key):
        self.objects.pop(key, None)


class FakeTimestamps:
    """Token = the digest itself; valid only for exactly that digest."""

    async def issue(self, sha256_hex):
        token = base64.b64encode(bytes.fromhex(sha256_hex)).decode()
        return {"token": token, "gen_time": "2026-11-28T12:00:00+00:00"}

    async def verify(self, sha256_hex, token):
        ok = base64.b64decode(token) == bytes.fromhex(sha256_hex)
        return {"valid": ok, "errors": [] if ok else ["Zeitstempel gehört zu einem anderen Inhalt"]}


@pytest.fixture
def factory(engine):
    return make_session_factory(engine)


async def _append_at(factory, monkeypatch, when: datetime, event_type: str, **kw):
    """Appends with `recorded_at` = `when` (the archive cuts by month)."""

    class _Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return when

    monkeypatch.setattr(repository, "datetime", _Frozen)
    async with factory() as session:
        await repository.append_event(
            session,
            Event(event_type=event_type, service_name="test", subject=kw.get("subject", "s1")),
        )
        await session.commit()
    monkeypatch.setattr(repository, "datetime", datetime)


JAN = datetime(2026, 1, 10, tzinfo=UTC)
FEB = datetime(2026, 2, 3, tzinfo=UTC)
MAR = datetime(2026, 3, 2, tzinfo=UTC)
NOW = datetime(2026, 3, 15, tzinfo=UTC)
CONFIG = archive.ArchiveConfig(live_window_days=0)


@pytest.fixture
async def history(factory, monkeypatch):
    for event_type in ("document.viewed", "document.exported", "permission.role.updated"):
        await _append_at(factory, monkeypatch, JAN, event_type)
    for event_type in ("virus_scan.clean", "document.updated"):
        await _append_at(factory, monkeypatch, FEB, event_type)
    await _append_at(factory, monkeypatch, MAR, "document.created")


def test_retention_classes_and_pins():
    assert retention.class_of("document.force_deleted") == retention.PERMANENT
    assert retention.class_of("document.legal_hold.set") == retention.PERMANENT
    assert retention.class_of("document.viewed") == retention.STANDARD
    assert retention.class_of("virus_scan.clean") == retention.OPERATIONAL
    assert retention.class_of("monitoring.vulnerability.checked") == retention.STANDARD
    assert retention.class_of("something.new") == retention.STANDARD
    assert retention.is_pinned("document.exported")
    assert retention.is_pinned("permission.role.updated")
    assert not retention.is_pinned("document.viewed")


def test_boundary_is_whole_months_before_the_live_window():
    now = datetime(2026, 11, 28, 15, tzinfo=UTC)
    assert archive.boundary(now, archive.ArchiveConfig()) == datetime(2026, 5, 1, tzinfo=UTC)
    assert archive.boundary(now, archive.ArchiveConfig(live_window_days=0)) == datetime(
        2026, 11, 1, tzinfo=UTC
    )


async def test_closed_months_leave_as_segments_pinned_events_stay(factory, history):
    storage, stamps = FakeStorage(), FakeTimestamps()
    done = await archive.run_archive_tick(factory, storage, stamps, CONFIG, now=NOW)
    assert done == [1, 2]

    async with factory() as session:
        segs = (
            (await session.execute(select(AuditSegment).order_by(AuditSegment.number)))
            .scalars()
            .all()
        )
        assert [(s.month, s.count, s.pinned_count, s.status) for s in segs] == [
            ("2026-01", 3, 2, "offloaded"),
            ("2026-02", 2, 0, "offloaded"),
        ]
        live = (
            (await session.execute(select(AuditEvent.event_type).order_by(AuditEvent.id)))
            .scalars()
            .all()
        )
    # The two pinned January events, March, and the archive's own two events.
    assert live == [
        "document.exported",
        "permission.role.updated",
        "document.created",
        "audit.segment.archived",
        "audit.segment.archived",
    ]
    # The second manifest names the first: the manifests form a chain.
    first = segments.sha256(storage.objects[segs[0].manifest_key])
    assert segs[1].previous_manifest_sha256 == first
    import json

    manifest = json.loads(storage.objects[segs[1].manifest_key])
    assert manifest["previous_manifest_sha256"] == first
    assert manifest["first_prev_hash"] == segs[0].last_hash

    async with factory() as session:
        live_check = await repository.verify_chain(session)
    assert live_check.ok and live_check.from_id == segs[1].last_id and live_check.checked == 3

    full = await archive.verify_all(factory, storage, stamps)
    assert full["ok"], full["problems"]
    assert (full["segments"], full["archived_events"], full["live_events"]) == (2, 5, 3)

    # A second run finds nothing: March is the current month.
    assert await archive.run_archive_tick(factory, storage, stamps, CONFIG, now=NOW) == []


async def test_tampering_is_found_in_segments_and_live(factory, history, engine):
    storage, stamps = FakeStorage(), FakeTimestamps()
    await archive.run_archive_tick(factory, storage, stamps, CONFIG, now=NOW)
    async with factory() as session:
        seg = await session.get(AuditSegment, 1)

    # One byte in an archived segment.
    records = list(segments.decode(storage.objects[seg.file_key]))
    records[0]["subject"] = "manipuliert"
    storage.objects[seg.file_key] = segments.encode(records)
    result = await archive.verify_all(factory, storage, stamps)
    assert not result["ok"]
    errors = {p["error"] for p in result["problems"] if p["segment"] == 1}
    assert "Segmentdatei verändert" in errors and "Hash stimmt nicht" in errors

    # A forged manifest (recomputed file hash) fails its timestamp.
    import json

    manifest = json.loads(storage.objects[seg.manifest_key])
    manifest["file"]["sha256"] = segments.sha256(storage.objects[seg.file_key])
    storage.objects[seg.manifest_key] = segments.manifest_bytes(manifest)
    result = await archive.verify_all(factory, storage, stamps)
    errors = {p["error"] for p in result["problems"] if p["segment"] == 1}
    assert "Manifest verändert" in errors
    assert any(e.startswith("Zeitstempel") for e in errors)

    # A changed live row.
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE audit.audit_event SET subject = 'x' WHERE event_type = 'document.created'")
        )
    async with factory() as session:
        live = await repository.verify_live(session, incremental=False)
        await session.commit()
    assert not live.ok and live.error == "Eintrag verändert"


async def test_large_months_are_split_and_a_broken_chain_stops_the_run(factory, history, engine):
    storage, stamps = FakeStorage(), FakeTimestamps()
    split = archive.ArchiveConfig(live_window_days=0, max_rows=2)
    assert await archive.run_archive_tick(factory, storage, stamps, split, now=NOW) == [1, 2, 3]
    async with factory() as session:
        months = (
            (await session.execute(select(AuditSegment.month).order_by(AuditSegment.number)))
            .scalars()
            .all()
        )
    assert months == ["2026-01", "2026-01", "2026-02"]


async def test_nothing_is_archived_from_a_broken_chain(factory, history, engine):
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE audit.audit_event SET subject = 'x' WHERE event_type = 'document.viewed'")
        )
    storage = FakeStorage()
    with pytest.raises(archive.ArchiveError, match="gebrochen"):
        await archive.run_archive_tick(factory, storage, FakeTimestamps(), CONFIG, now=NOW)
    assert storage.objects == {}
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(AuditEvent)) == 6


async def test_another_replica_holding_the_lock_does_nothing(factory, history):
    async with factory() as holder:
        await holder.execute(select(func.pg_advisory_xact_lock(archive.ARCHIVE_LOCK_KEY)))
        done = await archive.run_archive_tick(
            factory, FakeStorage(), FakeTimestamps(), CONFIG, now=NOW
        )
        await holder.rollback()
    assert done == []


async def test_an_interrupted_run_finishes_deleting(factory, history):
    storage, stamps = FakeStorage(), FakeTimestamps()
    await archive.run_archive_tick(factory, storage, stamps, CONFIG, now=NOW)
    async with factory() as session:
        # As if the run had stopped after storing segment 2: its rows are back.
        await session.execute(
            update(AuditSegment).where(AuditSegment.number == 2).values(status="stored")
        )
        await session.commit()
    assert await archive.run_archive_tick(factory, storage, stamps, CONFIG, now=NOW) == []
    async with factory() as session:
        assert (await session.get(AuditSegment, 2)).status == "offloaded"


async def test_incremental_verification_continues_from_its_checkpoint(
    factory, history, monkeypatch
):
    async with factory() as session:
        first = await repository.verify_live(session)
        await session.commit()
    assert first.ok and first.checked == 6
    await _append_at(factory, monkeypatch, NOW, "document.updated")
    async with factory() as session:
        second = await repository.verify_live(session)
        await session.commit()
    assert second.ok and second.checked == 1 and second.from_id == first.last_id


async def test_segment_bytes_are_reproducible():
    record = {
        "id": 1,
        "event_id": "e",
        "event_type": "t",
        "occurred_at": "2026-01-01T00:00:00+00:00",
        "service_name": "s",
        "subject": None,
        "payload": {"ä": 1},
        "actor": None,
        "on_behalf_of": None,
        "recorded_at": "2026-01-01T00:00:00+00:00",
        "prev_hash": "0" * 64,
        "hash": "h",
    }
    assert segments.encode([record]) == segments.encode([record])
    assert list(segments.decode(segments.encode([record]))) == [record]
    assert hashlib.sha256(segments.encode([record])).hexdigest() == segments.sha256(
        segments.encode([record])
    )


# --- P101-S3b: key index, coverage, restore, expiry, retention ------------------


def test_retention_configuration_is_checked():
    assert retention.validate({"standard": 3650, "operational": 730}, []) == []
    errors = retention.validate({"standard": 365, "operational": 30}, [])
    assert (
        "standard: mindestens 2190 Tage" in errors and "operational: mindestens 183 Tage" in errors
    )
    # Nothing permanent can move to a shorter class, neither a type nor a family.
    assert retention.validate({}, [("document.force_deleted", "operational")])
    assert retention.validate({}, [("audit.", "standard")])
    # Anything else can be assigned, also longer.
    assert retention.validate({}, [("document.viewed", "operational")]) == []
    rules = retention.effective_rules([("document.viewed", "operational")])
    assert retention.class_of("document.viewed", rules) == retention.OPERATIONAL
    assert retention.class_of("document.updated", rules) == retention.STANDARD


async def test_coverage_and_restore(factory, history):
    storage, stamps = FakeStorage(), FakeTimestamps()
    await archive.run_archive_tick(factory, storage, stamps, CONFIG, now=NOW)
    async with factory() as session:
        everything = await archive.coverage(session)
        by_subject = await archive.coverage(session, subject="s1")
        elsewhere = await archive.coverage(session, subject="nowhere")
        window = await archive.coverage(session, since=datetime(2026, 2, 1, tzinfo=UTC))
    assert [m["month"] for m in everything["archived_months"]] == ["2026-01", "2026-02"]
    assert by_subject["missing"] == ["2026-01", "2026-02"]
    assert elsewhere["missing"] == []
    assert [m["month"] for m in window["archived_months"]] == ["2026-02"]

    from audit_service.models import AuditRestore

    async with factory() as session:
        session.add(
            AuditRestore(
                id="r1",
                month="2026-01",
                status="running",
                requested_by="tester",
                created_at=NOW,
                expires_at=datetime(2026, 4, 1, tzinfo=UTC),
            )
        )
        await session.commit()
    await archive.run_restore(factory, storage, stamps, "r1")
    async with factory() as session:
        restore = await session.get(AuditRestore, "r1")
        events = await repository.list_events(session, subject="s1", limit=50)
        cov = await archive.coverage(session, subject="s1")
    # Only the January event that isn't pinned (the pinned ones are live).
    assert (restore.status, restore.rows) == ("active", 1)
    archived = [e.event_type for e in events if e.archived]
    assert archived == ["document.viewed"]
    assert cov["missing"] == ["2026-02"]
    assert cov["archived_months"][0]["restored_until"].startswith("2026-04-01")

    ended = await archive.end_restores(factory, now=datetime(2026, 5, 1, tzinfo=UTC))
    assert ended == ["r1"]
    async with factory() as session:
        events = await repository.list_events(session, subject="s1", limit=50)
    assert not any(e.archived for e in events)


async def test_a_tampered_segment_is_not_restored(factory, history):
    storage, stamps = FakeStorage(), FakeTimestamps()
    await archive.run_archive_tick(factory, storage, stamps, CONFIG, now=NOW)
    async with factory() as session:
        seg = await session.get(AuditSegment, 1)
    storage.objects[seg.file_key] = storage.objects[seg.file_key][:-3] + b"xyz"
    from audit_service.models import AuditRestore

    async with factory() as session:
        session.add(
            AuditRestore(
                id="r2",
                month="2026-01",
                status="running",
                requested_by="tester",
                created_at=NOW,
                expires_at=datetime(2026, 4, 1, tzinfo=UTC),
            )
        )
        await session.commit()
    await archive.run_restore(factory, storage, stamps, "r2")
    async with factory() as session:
        restore = await session.get(AuditRestore, "r2")
    assert restore.status == "failed" and "verändert" in restore.error


async def test_expiry_writes_a_redacted_version_and_the_chain_holds(factory, monkeypatch):
    await _append_at(factory, monkeypatch, JAN, "document.viewed")
    await _append_at(factory, monkeypatch, FEB, "virus_scan.clean")
    # A held subject: its operational event must survive.
    await _append_at(factory, monkeypatch, FEB, "document.legal_hold.set", subject="held")
    await _append_at(factory, monkeypatch, FEB, "virus_scan.clean", subject="held")
    await _append_at(factory, monkeypatch, FEB, "document.updated")
    await _append_at(factory, monkeypatch, MAR, "document.created")
    storage, stamps = FakeStorage(), FakeTimestamps()
    await archive.run_archive_tick(factory, storage, stamps, CONFIG, now=NOW)
    async with factory() as session:
        before = await session.get(AuditSegment, 2)
    old_keys = {before.file_key, before.manifest_key}

    later = datetime(2029, 1, 1, tzinfo=UTC)  # past 2 years, before 10
    done = await archive.run_expiry(factory, storage, stamps, now=later)
    assert done == [{"segment": 2, "version": 2, "expired": 1}]
    async with factory() as session:
        seg = await session.get(AuditSegment, 2)
    assert (seg.version, seg.redacted_count) == (2, 1)
    assert seg.original_manifest_sha256 == before.manifest_sha256
    assert old_keys.isdisjoint(storage.objects)  # old version removed

    records = list(segments.decode(storage.objects[seg.file_key]))
    stubs = [r for r in records if segments.is_stub(r)]
    assert [(s["event_type"], s["redacted"]["class"]) for s in stubs] == [
        ("virus_scan.clean", "operational")
    ]
    assert "subject" not in stubs[0] and "payload" not in stubs[0]
    held = [
        r for r in records if r.get("subject") == "held" and r["event_type"] == "virus_scan.clean"
    ]
    assert len(held) == 1  # kept: under legal hold

    full = await archive.verify_all(factory, storage, stamps)
    assert full["ok"], full["problems"]
    # Nothing more to expire at the same date.
    assert await archive.run_expiry(factory, storage, stamps, now=later) == []
    async with factory() as session:
        own = await repository.list_events(session, event_type="audit.segment.redacted")
    assert len(own) == 1


async def test_keys_are_indexed_for_segments_from_before(factory, history, engine):
    storage, stamps = FakeStorage(), FakeTimestamps()
    await archive.run_archive_tick(factory, storage, stamps, CONFIG, now=NOW)
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM audit.audit_segment_key"))
        await conn.execute(text("UPDATE audit.audit_segment SET keys_indexed = false"))
    assert await archive.index_missing_keys(factory, storage, stamps) == [1, 2]
    async with factory() as session:
        cov = await archive.coverage(session, event_type="virus_scan.>")
    assert cov["missing"] == ["2026-02"]


def test_batches_stay_within_the_postgres_parameter_limit():
    """Found live (P101-S3b): restoring a 51,000-row month sent one statement
    with 51,000 parameters; Postgres allows 32,767."""
    from audit_service.models import AuditEventRestored, AuditSegmentKey

    restored_columns = len(AuditEventRestored.__table__.columns)
    assert archive.INSERT_BATCH * restored_columns < 32767
    assert archive.INSERT_BATCH * len(AuditSegmentKey.__table__.columns) < 32767
    assert archive.DELETE_BATCH < 32767


def test_errors_are_one_short_line():
    class Orig(Exception):
        pass

    class Wrapped(Exception):
        orig = Orig("the number of query arguments cannot exceed 32767\n[SQL: DELETE ...]")

    assert archive.short_error(Wrapped("long")) == (
        "Orig: the number of query arguments cannot exceed 32767"
    )
    assert archive.short_error(ValueError("x" * 500)).startswith("ValueError: xxx")
    assert len(archive.short_error(ValueError("x" * 500))) == 300
