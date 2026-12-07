import asyncio
import contextlib
import hashlib
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from dms_retry import compute_backoff_seconds
from sqlalchemy.ext.asyncio import AsyncSession

from storage_service import repository
from storage_service.backends.interface import ObjectNotFoundError, StorageBackend
from storage_service.encryption import EncryptionError

logger = logging.getLogger(__name__)


def _key_id(backend: StorageBackend) -> str | None:
    """The master key a write through `backend` used (P105-S58): None for a
    plaintext write (encryption off, or a bare backend in tests)."""
    return getattr(backend, "current_key_id", None)


class PrimaryWriteError(Exception):
    """The primary target itself rejected the write attempt - a hard
    failure regardless of the write strategy (no fallback)."""


class QuorumNotReachedError(Exception):
    """With write strategy 'quorum', the configured minimum number of
    targets did not confirm successfully (3.6)."""

    def __init__(self, successes: int, required: int) -> None:
        self.successes = successes
        self.required = required
        super().__init__(f"Quorum nicht erreicht: {successes} von {required} Zielen erfolgreich")


async def write_with_redundancy(
    session: AsyncSession,
    *,
    backends: dict[str, StorageBackend],
    targets: list[str],
    strategy: str,
    quorum_count: int,
    key: str,
    data: bytes,
    checksum: str,
    retention_until: datetime | None = None,
    lock_target_ids: set[str] | None = None,
) -> dict[str, str]:
    """Writes ``data`` to the configured targets according to the write
    strategy and maintains an ``object_copy`` row per target. Returns
    ``{backend_id: status}`` or raises ``PrimaryWriteError``/
    ``QuorumNotReachedError``.

    ``retention_until`` (5.1/5.2a, since P7-S1) is recorded on EVERY
    ``object_copy`` row (basis for `retention_guard.py`, backend-
    independent) - however, real S3 Object Lock on the write itself is
    only applied to a target from ``lock_target_ids`` (the configured
    `object_lock_mode` targets)."""
    lock_target_ids = lock_target_ids or set()
    if strategy == "quorum":
        results = await asyncio.gather(
            *(
                backends[target].write(
                    key, data, lock_until=retention_until if target in lock_target_ids else None
                )
                for target in targets
            ),
            return_exceptions=True,
        )
        statuses: dict[str, str] = {}
        for target, result in zip(targets, results, strict=True):
            if isinstance(result, Exception):
                statuses[target] = "failed"
                await repository.record_copy(
                    session, key, target, status="failed", last_error=str(result)
                )
            else:
                statuses[target] = "ok"
                await repository.record_copy(
                    session,
                    key,
                    target,
                    status="ok",
                    checksum=checksum,
                    retention_until=retention_until,
                    encryption_key_id=_key_id(backends[target]),
                )

        successes = sum(1 for status in statuses.values() if status == "ok")
        if successes < quorum_count:
            for target, status in statuses.items():
                if status == "ok":
                    with contextlib.suppress(ObjectNotFoundError, Exception):
                        await backends[target].delete(key)
                    await repository.delete_copy(session, key, target)
            raise QuorumNotReachedError(successes, quorum_count)
        return statuses

    # "primary_async": primary target synchronous, secondary targets stay
    # "pending" and are only caught up via process_pending() (no in-
    # process background task - see ADR 0004).
    primary = targets[0]
    try:
        await backends[primary].write(
            key, data, lock_until=retention_until if primary in lock_target_ids else None
        )
    except Exception as exc:
        raise PrimaryWriteError(str(exc)) from exc

    statuses = {primary: "ok"}
    await repository.record_copy(
        session,
        key,
        primary,
        status="ok",
        checksum=checksum,
        retention_until=retention_until,
        encryption_key_id=_key_id(backends[primary]),
    )
    for secondary in targets[1:]:
        statuses[secondary] = "pending"
        await repository.record_copy(
            session, key, secondary, status="pending", retention_until=retention_until
        )
    return statuses


async def read_with_fallback(
    session: AsyncSession, *, backends: dict[str, StorageBackend], targets: list[str], key: str
) -> bytes:
    """Reads from the first copy with status 'ok' in target priority order
    (primary target first) - automatic fallback on unavailability (3.6)."""
    last_error: Exception | None = None
    for target in targets:
        copy = await repository.get_copy(session, key, target)
        if copy is None or copy.status != "ok":
            continue
        try:
            return await backends[target].read(key)
        except ObjectNotFoundError as exc:
            last_error = exc
            continue
        except EncryptionError as exc:
            # A copy that doesn't decrypt (damaged, or its master key is
            # missing) falls back to the next one, like a missing copy
            # (P105-S58).
            logger.error(
                "storage_copy_not_decryptable",
                extra={"object_key": key, "backend_id": target, "error": str(exc)},
            )
            last_error = exc
            continue
    if isinstance(last_error, EncryptionError):
        raise last_error
    raise ObjectNotFoundError(key) from last_error


async def write_to_targets(
    session: AsyncSession,
    *,
    backends: dict[str, StorageBackend],
    targets: list[str],
    key: str,
    data: bytes,
    checksum: str,
) -> dict[str, str]:
    """Writes synchronously to ALL specified targets (5.6, since P7-S3) -
    unlike `write_with_redundancy`, there is no primary/secondary
    distinction and no write-strategy/quorum semantics, since archive
    writes are deliberately synchronous, individual operations (not part
    of the upload hot path). A failing target propagates the backend's
    exception unchanged - all specified targets must succeed."""
    statuses: dict[str, str] = {}
    for target in targets:
        await backends[target].write(key, data)
        statuses[target] = "ok"
        await repository.record_copy(
            session,
            key,
            target,
            status="ok",
            checksum=checksum,
            encryption_key_id=_key_id(backends[target]),
        )
    return statuses


async def delete_from_targets(
    session: AsyncSession,
    *,
    backends: dict[str, StorageBackend],
    targets: list[str],
    key: str,
    bypass_governance: bool = False,
) -> None:
    """Removes copies ONLY from the specified targets (5.6, since P7-S3,
    "dehydrating") - unlike `delete_from_all`, only the `object_copy`
    rows of the named targets are removed, copies on other targets (e.g.
    archive targets) remain untouched."""
    for target in targets:
        with contextlib.suppress(ObjectNotFoundError):
            await backends[target].delete(key, bypass_governance=bypass_governance)
        await repository.delete_copy(session, key, target)


async def delete_from_all(
    session: AsyncSession,
    *,
    backends: dict[str, StorageBackend],
    targets: list[str],
    key: str,
    bypass_governance: bool = False,
) -> None:
    """``bypass_governance`` (5.1/5.2a) is passed through to every backend -
    the actual authorization check (role, active lock) already happens
    before this call, in `retention_guard.py`/`main.py`."""
    for target in targets:
        with contextlib.suppress(ObjectNotFoundError):
            await backends[target].delete(key, bypass_governance=bypass_governance)
    await repository.delete_copies_for_key(session, key)


async def verify_all_copies(
    session: AsyncSession,
    *,
    backends: dict[str, StorageBackend],
    key: str,
    expected_checksum: str,
) -> list[dict]:
    """Fixity check across all known copies of an object (3.6): read the
    checksum fresh per backend, compare it against the reference value
    from the shared DB, write the result back to ``object_copy``."""
    results = []
    for copy in await repository.list_copies(session, key):
        if copy.status == "pending":
            results.append({"backend_id": copy.backend_id, "status": "pending", "ok": None})
            continue
        try:
            actual = await backends[copy.backend_id].checksum(key)
        except ObjectNotFoundError:
            await repository.record_copy(
                session, key, copy.backend_id, status="failed", last_error="Objekt im Backend fehlt"
            )
            results.append({"backend_id": copy.backend_id, "status": "missing", "ok": False})
            continue
        except EncryptionError as exc:
            # Damaged, or its master key is missing (P105-S58): a failed
            # copy like a mismatch - replication repairs it from another.
            await repository.record_copy(
                session,
                key,
                copy.backend_id,
                status="failed",
                last_error=f"nicht entschlüsselbar: {exc}"[:1024],
            )
            results.append({"backend_id": copy.backend_id, "status": "undecryptable", "ok": False})
            continue

        ok = actual == expected_checksum
        await repository.record_copy(
            session,
            key,
            copy.backend_id,
            status="ok" if ok else "failed",
            checksum=actual,
            last_error=None if ok else "Prüfsumme weicht vom Referenzwert ab",
        )
        results.append(
            {
                "backend_id": copy.backend_id,
                "status": "ok" if ok else "mismatch",
                "ok": ok,
                "expected": expected_checksum,
                "actual": actual,
            }
        )
    return results


async def verify_pending(
    session: AsyncSession,
    *,
    backends: dict[str, StorageBackend],
    limit: int = 100,
    interval_seconds: int,
    publish_event: Callable[[str, str, dict], Awaitable[None]] | None = None,
) -> dict:
    """Bulk fixity sweep (3.6 "regular fixity check", Phase 40 Session 1 -
    the shape ADR 0101's Consequences section already recommended once a
    real periodic mechanism existed). Picks the objects verified longest
    ago (never-verified counts as most overdue), runs `verify_all_copies`
    per object, and reschedules `next_verify_at` at a fixed interval.
    Unlike `process_pending`, there is no retry/backoff semantics here
    (ADR-0082 sense) - a mismatch is already recorded on `object_copy` by
    `verify_all_copies` itself and simply re-checked at the next scheduled
    sweep, not retried sooner. Since P71-S1, a mismatch also publishes
    `storage.object_verify.mismatch` (`publish_event` optional, same
    reasoning as `process_pending` above) - a checksum mismatch is a data-
    integrity event, not something that should wait to be noticed at the
    next admin visit to the storage-guard UI."""
    now = datetime.now(UTC)
    checked = ok = mismatches = 0
    for metadata in await repository.list_unverified_objects(session, limit=limit):
        checked += 1
        results = await verify_all_copies(
            session,
            backends=backends,
            key=metadata.object_key,
            expected_checksum=metadata.checksum_sha256,
        )
        failed_backends = [r["backend_id"] for r in results if r["ok"] is False]
        if failed_backends:
            mismatches += 1
            if publish_event is not None:
                await publish_event(
                    "storage.object_verify.mismatch",
                    metadata.object_key,
                    {"object_key": metadata.object_key, "backend_ids": failed_backends},
                )
        else:
            ok += 1
        await repository.set_next_verify_at(
            session, metadata.object_key, now + timedelta(seconds=interval_seconds)
        )
        # Per object (P106-S2, ADR 0290): a database failover mid-sweep keeps
        # what was verified so far instead of losing the whole batch.
        await session.commit()
    return {"checked": checked, "ok": ok, "mismatches": mismatches}


def _next_retry_at(attempts: int) -> datetime:
    """Full-jitter backoff (`libs/dms-retry`, since Post-Roadmap Phase 20
    Session 6, ADR 0082) - same formula as in the other four resilience
    spots in this phase. ``attempts`` is already the NEW, incremented
    count (1-indexed), `compute_backoff_seconds` expects a 0-indexed
    attempt counter."""
    delay = compute_backoff_seconds(attempts - 1)
    return datetime.now(UTC) + timedelta(seconds=delay)


async def process_pending(
    session: AsyncSession,
    *,
    backends: dict[str, StorageBackend],
    max_attempts: int,
    limit: int = 100,
    lock_target_ids: set[str] | None = None,
    publish_event: Callable[[str, str, dict], Awaitable[None]] | None = None,
) -> dict:
    """Retry queue for asynchronously caught-up copies (3.6). Reads the
    bytes from an already-confirmed copy of the same object and writes
    them to the pending target. After ``max_attempts`` unsuccessful
    attempts, a copy is considered permanently failed - since P71-S1 this
    also publishes `storage.replication.failed_permanent` (`publish_event`
    optional, defaults to `None` so existing tests that don't care about
    alerting don't all need updating) - previously "logged instead of
    alerted" (see Settings.max_replication_attempts), an already-real
    operational pain point (30,410 orphaned rows once needed manual SQL
    cleanup before this service's decommissioning mechanism existed, see
    docs/services/storage-service.md).

    ``lock_target_ids`` (Phase 50 Session 1, mirrors ``write_with_redundancy``'s
    same-named parameter): a target that only gets populated via catch-up
    replication used to receive no real S3 Object Lock at all, even when it
    is a configured `object_lock_mode` target - the application-layer guard
    (``retention_until`` on the `object_copy` row) still applied, but the
    backend-level lock did not, an open point until now."""
    lock_target_ids = lock_target_ids or set()
    processed = succeeded = failed = permanently_failed = 0
    for copy in await repository.list_pending_copies(session, limit=limit):
        processed += 1
        source = await repository.get_any_ok_copy(session, copy.object_key)
        if source is None:
            failed += 1
            new_attempts = copy.attempts + 1
            await repository.record_copy(
                session,
                copy.object_key,
                copy.backend_id,
                status="failed",
                last_error="keine bestätigte Quellkopie zum Replizieren gefunden",
                increment_attempt=True,
                next_retry_at=_next_retry_at(new_attempts),
            )
            await session.commit()
            continue

        try:
            data = await backends[source.backend_id].read(copy.object_key)
            await backends[copy.backend_id].write(
                copy.object_key,
                data,
                lock_until=source.retention_until if copy.backend_id in lock_target_ids else None,
            )
        except Exception as exc:
            new_attempts = copy.attempts + 1
            if new_attempts >= max_attempts:
                permanently_failed += 1
                status = "failed_permanent"
                next_retry_at = None
                logger.error(
                    "Replikation dauerhaft fehlgeschlagen: object_key=%s backend_id=%s "
                    "attempts=%s error=%s",
                    copy.object_key,
                    copy.backend_id,
                    new_attempts,
                    exc,
                )
                if publish_event is not None:
                    await publish_event(
                        "storage.replication.failed_permanent",
                        copy.object_key,
                        {
                            "object_key": copy.object_key,
                            "backend_id": copy.backend_id,
                            "attempts": new_attempts,
                            "error": str(exc),
                        },
                    )
            else:
                failed += 1
                status = "failed"
                next_retry_at = _next_retry_at(new_attempts)
            await repository.record_copy(
                session,
                copy.object_key,
                copy.backend_id,
                status=status,
                last_error=str(exc),
                increment_attempt=True,
                next_retry_at=next_retry_at,
            )
            await session.commit()
            continue

        succeeded += 1
        await repository.record_copy(
            session,
            copy.object_key,
            copy.backend_id,
            status="ok",
            checksum=hashlib.sha256(data).hexdigest(),
            increment_attempt=True,
            retention_until=source.retention_until,
            encryption_key_id=_key_id(backends[copy.backend_id]),
        )
        # Per copy (P106-S2, ADR 0290), as in `verify_pending`.
        await session.commit()

    return {
        "processed": processed,
        "succeeded": succeeded,
        "failed": failed,
        "permanently_failed": permanently_failed,
    }
