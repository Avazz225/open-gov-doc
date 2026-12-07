import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from storage_service import replication, repository
from storage_service.backends.interface import ObjectNotFoundError, StorageBackend
from storage_service.backends.local_backend import LocalFilesystemBackend


class _AlwaysFailingBackend(StorageBackend):
    """Reale, aber absichtlich immer scheiternde Implementierung des
    Backend-Interfaces (3.6, "Dazustellen"-Prinzip) - dient hier dazu, echte
    Fehlerpfade (Quorum nicht erreicht, Primärziel down, Retry-Queue) ohne
    Mocking der Infrastruktur zu erzeugen."""

    async def write(self, key: str, data: bytes, *, lock_until=None) -> None:
        raise ConnectionError("Ziel nicht erreichbar")

    async def read(self, key: str) -> bytes:
        raise ObjectNotFoundError(key)

    async def delete(self, key: str, *, bypass_governance: bool = False) -> None:
        return None

    async def exists(self, key: str) -> bool:
        return False

    async def checksum(self, key: str) -> str:
        raise ObjectNotFoundError(key)


class _LockRecordingBackend(LocalFilesystemBackend):
    """Real filesystem backend that additionally records the `lock_until`
    it was called with (Phase 50 Session 1) - `LocalFilesystemBackend`
    itself deliberately ignores the value (no technical equivalent), so a
    plain local backend can't be used to observe what was passed."""

    def __init__(self, base_path: str) -> None:
        super().__init__(base_path)
        self.received_lock_until: list[datetime | None] = []

    async def write(self, key: str, data: bytes, *, lock_until=None) -> None:
        self.received_lock_until.append(lock_until)
        await super().write(key, data, lock_until=lock_until)


def _key() -> str:
    return f"test-{uuid.uuid4().hex[:8]}.txt"


async def _make_metadata(session, key: str, checksum: str) -> None:
    await repository.upsert_metadata(
        session,
        object_key=key,
        backend="local",
        checksum_sha256=checksum,
        size_bytes=1,
        content_type=None,
    )


@pytest.fixture
def backend_a(tmp_path):
    return LocalFilesystemBackend(str(tmp_path / "a"))


@pytest.fixture
def backend_b(tmp_path):
    return LocalFilesystemBackend(str(tmp_path / "b"))


async def test_quorum_write_success_both_targets(session, backend_a, backend_b):
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    await _make_metadata(session, key, checksum)
    backends = {"a": backend_a, "b": backend_b}

    statuses = await replication.write_with_redundancy(
        session,
        backends=backends,
        targets=["a", "b"],
        strategy="quorum",
        quorum_count=2,
        key=key,
        data=data,
        checksum=checksum,
    )

    assert statuses == {"a": "ok", "b": "ok"}
    assert await backend_a.read(key) == data
    assert await backend_b.read(key) == data
    copies = await repository.list_copies(session, key)
    assert {c.backend_id: c.status for c in copies} == {"a": "ok", "b": "ok"}


async def test_quorum_not_reached_rolls_back_partial_write(session, backend_a):
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    await _make_metadata(session, key, checksum)
    backends = {"a": backend_a, "b": _AlwaysFailingBackend()}

    with pytest.raises(replication.QuorumNotReachedError):
        await replication.write_with_redundancy(
            session,
            backends=backends,
            targets=["a", "b"],
            strategy="quorum",
            quorum_count=2,
            key=key,
            data=data,
            checksum=checksum,
        )

    assert await backend_a.exists(key) is False
    # Erfolgreiche Teilkopie ("a") wird zurückgerollt (Datei gelöscht, Zeile
    # entfernt) - die fehlgeschlagene Kopie ("b") bleibt als Diagnose-Eintrag
    # bestehen.
    assert await repository.get_copy(session, key, "a") is None
    failed_copy = await repository.get_copy(session, key, "b")
    assert failed_copy.status == "failed"


async def test_quorum_reached_with_one_failure_when_count_is_one(session, backend_a):
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    await _make_metadata(session, key, checksum)
    backends = {"a": backend_a, "b": _AlwaysFailingBackend()}

    statuses = await replication.write_with_redundancy(
        session,
        backends=backends,
        targets=["a", "b"],
        strategy="quorum",
        quorum_count=1,
        key=key,
        data=data,
        checksum=checksum,
    )

    assert statuses == {"a": "ok", "b": "failed"}
    assert await backend_a.read(key) == data


async def test_primary_async_marks_secondary_pending(session, backend_a, backend_b):
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    await _make_metadata(session, key, checksum)
    backends = {"a": backend_a, "b": backend_b}

    statuses = await replication.write_with_redundancy(
        session,
        backends=backends,
        targets=["a", "b"],
        strategy="primary_async",
        quorum_count=1,
        key=key,
        data=data,
        checksum=checksum,
    )

    assert statuses == {"a": "ok", "b": "pending"}
    assert await backend_a.read(key) == data
    assert await backend_b.exists(key) is False


async def test_primary_write_failure_raises_without_copy_records(session, backend_a):
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    await _make_metadata(session, key, checksum)
    backends = {"a": _AlwaysFailingBackend(), "b": backend_a}

    with pytest.raises(replication.PrimaryWriteError):
        await replication.write_with_redundancy(
            session,
            backends=backends,
            targets=["a", "b"],
            strategy="primary_async",
            quorum_count=1,
            key=key,
            data=data,
            checksum=checksum,
        )

    assert await repository.list_copies(session, key) == []


async def test_read_with_fallback_skips_non_ok_copies(session, backend_a, backend_b):
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    await _make_metadata(session, key, checksum)
    await backend_b.write(key, data)
    await repository.record_copy(session, key, "a", status="failed")
    await repository.record_copy(session, key, "b", status="ok", checksum=checksum)

    result = await replication.read_with_fallback(
        session, backends={"a": backend_a, "b": backend_b}, targets=["a", "b"], key=key
    )

    assert result == data


async def test_read_with_fallback_raises_when_no_ok_copy(session, backend_a):
    key = _key()
    await _make_metadata(session, key, "x")
    await repository.record_copy(session, key, "a", status="pending")

    with pytest.raises(ObjectNotFoundError):
        await replication.read_with_fallback(
            session, backends={"a": backend_a}, targets=["a"], key=key
        )


async def test_delete_from_all_removes_files_and_copies(session, backend_a, backend_b):
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    await _make_metadata(session, key, checksum)
    backends = {"a": backend_a, "b": backend_b}
    await replication.write_with_redundancy(
        session,
        backends=backends,
        targets=["a", "b"],
        strategy="quorum",
        quorum_count=2,
        key=key,
        data=data,
        checksum=checksum,
    )

    await replication.delete_from_all(session, backends=backends, targets=["a", "b"], key=key)

    assert await backend_a.exists(key) is False
    assert await backend_b.exists(key) is False
    assert await repository.list_copies(session, key) == []


async def test_verify_all_copies_detects_mismatch(session, backend_a, backend_b):
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    await _make_metadata(session, key, checksum)
    backends = {"a": backend_a, "b": backend_b}
    await replication.write_with_redundancy(
        session,
        backends=backends,
        targets=["a", "b"],
        strategy="quorum",
        quorum_count=2,
        key=key,
        data=data,
        checksum=checksum,
    )
    await backend_b.write(key, b"corrupted")  # Bit-Rot/Manipulation simulieren

    results = await replication.verify_all_copies(
        session, backends=backends, key=key, expected_checksum=checksum
    )

    by_backend = {r["backend_id"]: r for r in results}
    assert by_backend["a"]["ok"] is True
    assert by_backend["b"]["ok"] is False
    copy_b = await repository.get_copy(session, key, "b")
    assert copy_b.status == "failed"


async def test_verify_all_copies_skips_pending(session, backend_a):
    key = _key()
    checksum = "x"
    await _make_metadata(session, key, checksum)
    await repository.record_copy(session, key, "b", status="pending")

    results = await replication.verify_all_copies(
        session, backends={"a": backend_a, "b": backend_a}, key=key, expected_checksum=checksum
    )

    assert results == [{"backend_id": "b", "status": "pending", "ok": None}]


async def test_process_pending_replicates_secondary(session, backend_a, backend_b):
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    await _make_metadata(session, key, checksum)
    backends = {"a": backend_a, "b": backend_b}
    await replication.write_with_redundancy(
        session,
        backends=backends,
        targets=["a", "b"],
        strategy="primary_async",
        quorum_count=1,
        key=key,
        data=data,
        checksum=checksum,
    )

    result = await replication.process_pending(
        session, backends=backends, max_attempts=5, limit=100
    )

    assert result["succeeded"] == 1
    assert await backend_b.read(key) == data
    copy_b = await repository.get_copy(session, key, "b")
    assert copy_b.status == "ok"
    assert copy_b.checksum_sha256 == checksum


async def test_process_pending_propagates_lock_until_for_a_lock_target(
    session, backend_a, tmp_path
):
    """Phase 50 Session 1: catch-up replication onto a configured
    `object_lock_mode` target must apply a real backend-level lock, not
    just the application-layer `retention_until` guard - previously
    `lock_until` was unconditionally omitted on this path (open point,
    see docs/services/storage-service.md)."""
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    retention_until = datetime.now(UTC) + timedelta(days=30)
    await _make_metadata(session, key, checksum)
    backend_b = _LockRecordingBackend(str(tmp_path / "b"))
    backends = {"a": backend_a, "b": backend_b}
    await replication.write_with_redundancy(
        session,
        backends=backends,
        targets=["a", "b"],
        strategy="primary_async",
        quorum_count=1,
        key=key,
        data=data,
        checksum=checksum,
        retention_until=retention_until,
    )

    result = await replication.process_pending(
        session, backends=backends, max_attempts=5, limit=100, lock_target_ids={"b"}
    )

    assert result["succeeded"] == 1
    assert backend_b.received_lock_until == [retention_until]


async def test_process_pending_omits_lock_until_for_a_non_lock_target(session, backend_a, tmp_path):
    """Same as above, but `b` is NOT in `lock_target_ids` - must stay
    `None` (only `retention_until` on the `object_copy` row applies,
    unchanged behavior for non-governance targets)."""
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    retention_until = datetime.now(UTC) + timedelta(days=30)
    await _make_metadata(session, key, checksum)
    backend_b = _LockRecordingBackend(str(tmp_path / "b"))
    backends = {"a": backend_a, "b": backend_b}
    await replication.write_with_redundancy(
        session,
        backends=backends,
        targets=["a", "b"],
        strategy="primary_async",
        quorum_count=1,
        key=key,
        data=data,
        checksum=checksum,
        retention_until=retention_until,
    )

    result = await replication.process_pending(
        session, backends=backends, max_attempts=5, limit=100, lock_target_ids=set()
    )

    assert result["succeeded"] == 1
    assert backend_b.received_lock_until == [None]


async def test_process_pending_marks_permanently_failed_after_max_attempts(session, backend_a):
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    await _make_metadata(session, key, checksum)
    backends = {"a": backend_a, "b": _AlwaysFailingBackend()}
    await replication.write_with_redundancy(
        session,
        backends=backends,
        targets=["a", "b"],
        strategy="primary_async",
        quorum_count=1,
        key=key,
        data=data,
        checksum=checksum,
    )

    for _ in range(2):
        await replication.process_pending(session, backends=backends, max_attempts=2, limit=100)
        # Post-Roadmap Phase 20 Session 6 (ADR 0082): ein Fehlschlag setzt
        # jetzt ein per Full-Jitter-Backoff in die nahe Zukunft gesetztes
        # `next_retry_at` - fuer einen deterministischen Test ohne echte
        # Wartezeit direkt in die Vergangenheit zurueckgesetzt, damit der
        # naechste `process_pending`-Lauf die Zeile sofort wieder aufgreift.
        copy_b = await repository.get_copy(session, key, "b")
        if copy_b.next_retry_at is not None:
            copy_b.next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
            await session.flush()

    copy_b = await repository.get_copy(session, key, "b")
    assert copy_b.status == "failed_permanent"
    assert copy_b.attempts == 2
    assert copy_b.next_retry_at is None

    # ein weiterer Lauf darf die dauerhaft fehlgeschlagene Kopie nicht mehr aufgreifen
    result = await replication.process_pending(
        session, backends=backends, max_attempts=2, limit=100
    )
    assert result["processed"] == 0


async def test_process_pending_publishes_event_on_permanent_failure(session, backend_a):
    """P71-S1: permanently-failed replication was "logged instead of
    alerted" before this - `publish_event` is optional (defaults to
    `None`), so this test explicitly passes a tracking stub to prove the
    event actually fires with the right payload."""
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    await _make_metadata(session, key, checksum)
    backends = {"a": backend_a, "b": _AlwaysFailingBackend()}
    await replication.write_with_redundancy(
        session,
        backends=backends,
        targets=["a", "b"],
        strategy="primary_async",
        quorum_count=1,
        key=key,
        data=data,
        checksum=checksum,
    )

    published = []

    async def fake_publish(event_type, subject, payload):
        published.append((event_type, subject, payload))

    for _ in range(2):
        await replication.process_pending(
            session, backends=backends, max_attempts=2, limit=100, publish_event=fake_publish
        )
        copy_b = await repository.get_copy(session, key, "b")
        if copy_b.next_retry_at is not None:
            copy_b.next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
            await session.flush()

    assert len(published) == 1
    event_type, subject, payload = published[0]
    assert event_type == "storage.replication.failed_permanent"
    assert subject == key
    assert payload["object_key"] == key
    assert payload["backend_id"] == "b"
    assert payload["attempts"] == 2


async def test_process_pending_sets_next_retry_at_and_skips_not_yet_due_copy(session):
    """Post-Roadmap Phase 20 Session 6 (ADR 0082): ein Fehlschlag setzt jetzt
    ein per Full-Jitter-Backoff in die Zukunft gesetztes `next_retry_at` -
    ein sofort folgender zweiter `process_pending`-Lauf darf die Zeile noch
    NICHT wieder aufgreifen (anders als vor dieser Session, wo jeder Aufruf
    jede `failed`-Zeile unbedingt erneut versuchte)."""
    key = _key()
    await _make_metadata(session, key, "x")
    await repository.record_copy(session, key, "b", status="pending")

    first = await replication.process_pending(
        session, backends={"b": _AlwaysFailingBackend()}, max_attempts=5, limit=100
    )
    assert first["processed"] == 1
    copy_b = await repository.get_copy(session, key, "b")
    assert copy_b.status == "failed"
    assert copy_b.attempts == 1
    assert copy_b.next_retry_at is not None
    assert copy_b.next_retry_at > datetime.now(UTC)

    second = await replication.process_pending(
        session, backends={"b": _AlwaysFailingBackend()}, max_attempts=5, limit=100
    )
    assert second["processed"] == 0
    copy_b = await repository.get_copy(session, key, "b")
    assert copy_b.attempts == 1


async def test_process_pending_retries_once_backoff_has_elapsed(session):
    key = _key()
    await _make_metadata(session, key, "x")
    await repository.record_copy(session, key, "b", status="pending")

    await replication.process_pending(
        session, backends={"b": _AlwaysFailingBackend()}, max_attempts=5, limit=100
    )
    copy_b = await repository.get_copy(session, key, "b")
    copy_b.next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
    await session.flush()

    result = await replication.process_pending(
        session, backends={"b": _AlwaysFailingBackend()}, max_attempts=5, limit=100
    )
    assert result["processed"] == 1
    copy_b = await repository.get_copy(session, key, "b")
    assert copy_b.attempts == 2


async def test_process_pending_without_ok_source_is_reported_failed(session):
    key = _key()
    await _make_metadata(session, key, "x")
    await repository.record_copy(session, key, "b", status="pending")

    result = await replication.process_pending(
        session, backends={"b": _AlwaysFailingBackend()}, max_attempts=5, limit=100
    )

    assert result["processed"] == 1
    assert result["failed"] == 1
    copy_b = await repository.get_copy(session, key, "b")
    assert copy_b.status == "failed"
    assert copy_b.attempts == 1


# --- Bulk-Fixity-Sweep (3.6 "regelmäßige Fixity-Prüfung", Phase 40 Session 1,
# die von ADR 0101s "Consequences" bereits empfohlene Form) -----------------


async def test_verify_pending_verifies_and_reschedules(session, backend_a):
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    await _make_metadata(session, key, checksum)
    await backend_a.write(key, data)
    await repository.record_copy(session, key, "a", status="ok", checksum=checksum)

    before = datetime.now(UTC)
    result = await replication.verify_pending(
        session, backends={"a": backend_a}, limit=100, interval_seconds=3600
    )

    assert result["checked"] == 1
    assert result["ok"] == 1
    assert result["mismatches"] == 0
    metadata = await repository.get_metadata(session, key)
    assert metadata.next_verify_at is not None
    assert metadata.next_verify_at > before + timedelta(minutes=59)


async def test_verify_pending_counts_a_mismatch_and_still_reschedules(session, backend_a):
    """A detected mismatch must not leave the object stuck retrying every
    sweep forever (no retry/backoff semantics here, unlike
    `process_pending` - see the docstring) - it is rescheduled exactly
    like a clean verification, just counted separately."""
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    await _make_metadata(session, key, checksum)
    await backend_a.write(key, b"corrupted")
    await repository.record_copy(session, key, "a", status="ok", checksum=checksum)

    result = await replication.verify_pending(
        session, backends={"a": backend_a}, limit=100, interval_seconds=3600
    )

    assert result["checked"] == 1
    assert result["ok"] == 0
    assert result["mismatches"] == 1
    metadata = await repository.get_metadata(session, key)
    assert metadata.next_verify_at is not None


async def test_verify_pending_publishes_event_on_mismatch(session, backend_a):
    """P71-S1: a fixity mismatch is a data-integrity event, previously
    only visible by proactively checking the storage-guard UI."""
    key = _key()
    checksum = hashlib.sha256(b"hello").hexdigest()
    await _make_metadata(session, key, checksum)
    await backend_a.write(key, b"corrupted")
    await repository.record_copy(session, key, "a", status="ok", checksum=checksum)

    published = []

    async def fake_publish(event_type, subject, payload):
        published.append((event_type, subject, payload))

    await replication.verify_pending(
        session,
        backends={"a": backend_a},
        limit=100,
        interval_seconds=3600,
        publish_event=fake_publish,
    )

    assert len(published) == 1
    event_type, subject, payload = published[0]
    assert event_type == "storage.object_verify.mismatch"
    assert subject == key
    assert payload["object_key"] == key
    assert payload["backend_ids"] == ["a"]


async def test_verify_pending_never_checked_object_is_picked_up_before_a_recently_verified_one(
    session, backend_a
):
    key_never = _key()
    key_recent = _key()
    checksum = hashlib.sha256(b"hello").hexdigest()
    for key in (key_never, key_recent):
        await _make_metadata(session, key, checksum)
        await backend_a.write(key, b"hello")
        await repository.record_copy(session, key, "a", status="ok", checksum=checksum)
    await repository.set_next_verify_at(session, key_recent, datetime.now(UTC) + timedelta(hours=1))

    result = await replication.verify_pending(
        session, backends={"a": backend_a}, limit=1, interval_seconds=3600
    )

    assert result["checked"] == 1
    metadata_never = await repository.get_metadata(session, key_never)
    metadata_recent = await repository.get_metadata(session, key_recent)
    assert metadata_never.next_verify_at is not None
    assert metadata_recent.next_verify_at < metadata_never.next_verify_at


# --- Aussonderung (5.6, seit P7-S3) ----------------------------------------


async def test_write_to_targets_writes_all_and_records_copies(session, backend_a, backend_b):
    key = _key()
    data = b"archiv-inhalt"
    checksum = hashlib.sha256(data).hexdigest()
    await _make_metadata(session, key, checksum)
    backends = {"a": backend_a, "b": backend_b}

    statuses = await replication.write_to_targets(
        session, backends=backends, targets=["a", "b"], key=key, data=data, checksum=checksum
    )

    assert statuses == {"a": "ok", "b": "ok"}
    assert await backend_a.read(key) == data
    assert await backend_b.read(key) == data
    copies = {c.backend_id: c.status for c in await repository.list_copies(session, key)}
    assert copies == {"a": "ok", "b": "ok"}


async def test_write_to_targets_raises_on_failing_target(session, backend_a):
    key = _key()
    await _make_metadata(session, key, "x")
    backends = {"a": backend_a, "broken": _AlwaysFailingBackend()}

    with pytest.raises(ConnectionError):
        await replication.write_to_targets(
            session, backends=backends, targets=["a", "broken"], key=key, data=b"x", checksum="x"
        )


async def test_delete_from_targets_only_removes_specified_targets(session, backend_a, backend_b):
    """Dehydrieren (5.6): anders als delete_from_all bleibt die Kopie auf
    NICHT angegebenen Zielen (hier "b", stellvertretend für ein Archiv-Ziel)
    unberührt - sowohl im Backend als auch in der object_copy-Zeile."""
    key = _key()
    data = b"hello"
    checksum = hashlib.sha256(data).hexdigest()
    await _make_metadata(session, key, checksum)
    backends = {"a": backend_a, "b": backend_b}
    await replication.write_with_redundancy(
        session,
        backends=backends,
        targets=["a", "b"],
        strategy="quorum",
        quorum_count=2,
        key=key,
        data=data,
        checksum=checksum,
    )

    await replication.delete_from_targets(session, backends=backends, targets=["a"], key=key)

    assert await backend_a.exists(key) is False
    assert await backend_b.exists(key) is True
    remaining = {c.backend_id for c in await repository.list_copies(session, key)}
    assert remaining == {"b"}


class _FailsOnSecondChecksum(LocalFilesystemBackend):
    """Real filesystem backend whose second checksum call fails like a lost
    database connection does (a bare `TimeoutError`, P106-S1)."""

    calls = 0

    async def checksum(self, key: str) -> str:
        type(self).calls += 1
        if type(self).calls == 2:
            raise TimeoutError()
        return await super().checksum(key)


async def test_verify_pending_keeps_the_progress_of_an_interrupted_sweep(session, tmp_path):
    """P106-S2 (ADR 0290): the sweep commits per object, so a failure halfway
    (a database failover in the kind rehearsal) keeps what was verified."""
    backend = _FailsOnSecondChecksum(str(tmp_path / "f"))
    _FailsOnSecondChecksum.calls = 0
    keys = [_key(), _key()]
    for key in keys:
        data = key.encode()
        checksum = hashlib.sha256(data).hexdigest()
        await _make_metadata(session, key, checksum)
        await replication.write_with_redundancy(
            session,
            backends={"f": backend},
            targets=["f"],
            strategy="quorum",
            quorum_count=1,
            key=key,
            data=data,
            checksum=checksum,
        )
    await session.commit()

    with pytest.raises(TimeoutError):
        await replication.verify_pending(
            session, backends={"f": backend}, limit=100, interval_seconds=3600
        )
    await session.rollback()

    verified = [
        k for k in keys if (await repository.get_metadata(session, k)).next_verify_at is not None
    ]
    assert len(verified) == 1
