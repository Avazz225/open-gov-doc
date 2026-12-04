"""Bringing every stored copy to the current master key (ADR 0289
Decision 3): the rotation of P105-S58 and the encryption of existing
objects of P105-S59 are one job.

- A copy under an **older master key** gets its data key wrapped by the
  current one (`rewrap`): the content isn't re-encrypted, only the header
  changes - but on object storage the object is written again.
- A **plaintext copy** (stored before encryption was on) is checked against
  its reference checksum and encrypted in place.

Every target counts on its own - regular, replica and archive copies alike
(one `object_copy` row each). The job is resumable by construction: each
copy's state is in the database (`encryption_key_id`), each copy is
committed on its own, and a cursor (`after`) lets a run move past copies
that keep failing. Each object is rewritten under its metadata row lock, so
an upload or a delete of the same object never interleaves.

`process` runs batches until nothing is left or a time budget is spent
(`POST /encryption/process-pending`, called by the chart's CronJob and from
admin-ui; `python -m storage_service.encryption_cli process`). `status`
reports the progress per target.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from storage_service import encryption, repository
from storage_service.backends.interface import ObjectNotFoundError, StorageBackend

logger = logging.getLogger(__name__)


async def _bring_to_current(
    session: AsyncSession,
    *,
    key: str,
    target: str,
    backend: StorageBackend | None,
    provider: encryption.KeyProvider,
    current: str,
    lock_target_ids: set[str],
) -> str | None:
    """One copy; returns what was done ("encrypted", "rewrapped",
    "recorded") or None when nothing was left to do."""
    if not isinstance(backend, encryption.EncryptingBackend):
        raise encryption.EncryptionError(f"target {target!r} isn't configured any more")
    metadata = await repository.lock_metadata(session, key)
    fresh = await repository.get_copy(session, key, target)
    if fresh is None or fresh.status != "ok" or fresh.encryption_key_id == current:
        return None  # changed meanwhile
    stored = await backend.read_raw(key)
    stored_key = encryption.stored_key_id(stored)
    if stored_key == current:
        action, new = "recorded", None  # written before, the row lagged behind
    elif stored_key is not None:
        action, new = "rewrapped", encryption.rewrap(stored, provider, current)
    else:
        # Plaintext: only what still matches its reference gets encrypted -
        # a damaged copy is left for the fixity check and replication.
        expected = fresh.checksum_sha256 or metadata.checksum_sha256
        if hashlib.sha256(stored).hexdigest() != expected:
            raise encryption.EncryptionError(
                "plaintext copy doesn't match its checksum - left as it is for the fixity check"
            )
        action, new = "encrypted", encryption.encrypt(stored, provider, current)
    if new is not None:
        retention = fresh.retention_until
        lock_until = (
            retention
            if target in lock_target_ids and retention and retention > datetime.now(UTC)
            else None
        )
        await backend.write_raw(key, new, lock_until=lock_until)
    fresh.encryption_key_id = current
    fresh.updated_at = datetime.now(UTC)
    return action


async def process_pending(
    session: AsyncSession,
    *,
    backends: dict[str, StorageBackend],
    provider: encryption.KeyProvider,
    lock_target_ids: set[str],
    limit: int,
    after: tuple[str, str] | None = None,
    target: str | None = None,
    include_plaintext: bool = True,
    session_factory: Callable[[], AsyncSession] | None = None,
    concurrency: int = 1,
) -> dict:
    """One batch of up to `limit` copies behind `after`. With a
    `session_factory`, up to `concurrency` copies run at the same time, each
    in a session and transaction of its own (the work is I/O: reading and
    writing the object, the row lock, the commit)."""
    current = provider.current_key_id
    if not current:
        raise encryption.EncryptionError("no current master key configured")
    counts = {"encrypted": 0, "rewrapped": 0, "recorded": 0}
    failed, errors = 0, []
    batch = await repository.copies_to_process(
        session, current, limit, after, target=target, include_plaintext=include_plaintext
    )
    positions = [(c.object_key, c.backend_id) for c in batch]
    await session.commit()

    async def one(own: AsyncSession, key: str, copy_target: str) -> None:
        nonlocal failed
        try:
            action = await _bring_to_current(
                own,
                key=key,
                target=copy_target,
                backend=backends.get(copy_target),
                provider=provider,
                current=current,
                lock_target_ids=lock_target_ids,
            )
            await own.commit()
            if action:
                counts[action] += 1
        except (encryption.EncryptionError, ObjectNotFoundError, repository.NotFoundError) as exc:
            await own.rollback()
            failed += 1
            errors.append({"object_key": key, "backend_id": copy_target, "error": str(exc)})
            logger.warning(
                "encryption_copy_failed",
                extra={"object_key": key, "backend_id": copy_target, "error": str(exc)},
            )

    if session_factory is None or concurrency <= 1:
        for key, copy_target in positions:
            await one(session, key, copy_target)
    else:
        gate = asyncio.Semaphore(concurrency)

        async def worker(key: str, copy_target: str) -> None:
            async with gate, session_factory() as own:
                await one(own, key, copy_target)

        # Copies of the same object (several targets) wait for each other
        # on its metadata row lock; different objects run side by side.
        await asyncio.gather(*(worker(k, t) for k, t in positions))
    last = positions[-1] if positions else after
    more = bool(
        await repository.copies_to_process(
            session, current, 1, last, target=target, include_plaintext=include_plaintext
        )
    )
    await session.commit()
    return {
        "current_key": current,
        **counts,
        "failed": failed,
        "errors": errors,
        "more": more,
        "last": list(last) if last else None,
    }


async def process(
    session: AsyncSession,
    *,
    backends: dict[str, StorageBackend],
    provider: encryption.KeyProvider,
    lock_target_ids: set[str],
    batch: int = 100,
    max_seconds: float = 240.0,
    after: tuple[str, str] | None = None,
    target: str | None = None,
    include_plaintext: bool = True,
    session_factory: Callable[[], AsyncSession] | None = None,
    concurrency: int = 1,
) -> dict:
    """Batches until nothing is left behind the cursor or `max_seconds` are
    spent; `more` and `last` say where to go on."""
    started = time.monotonic()
    totals = {"encrypted": 0, "rewrapped": 0, "recorded": 0, "failed": 0}
    errors: list[dict] = []
    result: dict = {"more": False, "last": list(after) if after else None}
    while True:
        result = await process_pending(
            session,
            backends=backends,
            provider=provider,
            lock_target_ids=lock_target_ids,
            limit=batch,
            after=after,
            target=target,
            include_plaintext=include_plaintext,
            session_factory=session_factory,
            concurrency=concurrency,
        )
        for name in totals:
            totals[name] += result[name]
        errors.extend(result["errors"])
        if not result["more"] or time.monotonic() - started >= max_seconds:
            break
        after = tuple(result["last"])
    seconds = time.monotonic() - started
    done = totals["encrypted"] + totals["rewrapped"] + totals["recorded"]
    return {
        "current_key": provider.current_key_id,
        **totals,
        "errors": errors[:20],
        "more": result["more"],
        "last": result["last"],
        "seconds": round(seconds, 3),
        "copies_per_second": round(done / seconds, 1) if seconds > 0 else None,
    }


async def rewrap_pending(
    session: AsyncSession,
    *,
    backends: dict[str, StorageBackend],
    provider: encryption.KeyProvider,
    lock_target_ids: set[str],
    limit: int,
    after: tuple[str, str] | None = None,
) -> dict:
    """The rotation alone (P105-S58's `POST /encryption/rewrap`): only copies
    under an older master key, no plaintext."""
    result = await process_pending(
        session,
        backends=backends,
        provider=provider,
        lock_target_ids=lock_target_ids,
        limit=limit,
        after=after,
        include_plaintext=False,
    )
    result["rewrapped"] += result.pop("recorded") + result.pop("encrypted")
    result["errors"] = result["errors"][:20]
    return result


async def status(
    session: AsyncSession,
    *,
    provider: encryption.KeyProvider,
    roles: dict[str, str] | None = None,
) -> dict:
    """Copies per master key, overall and per target with its progress
    towards the current key; `roles` names a target's role ("regular" or
    "archive")."""
    current = provider.current_key_id
    configured = set(provider.key_ids())
    per_key: dict[str, int] = {}
    per_target: dict[str, dict[str, int]] = {}
    for backend_id, key_id, copy_status, count in await repository.encryption_counts(session):
        if copy_status != "ok":
            continue
        label = key_id or "plaintext"
        per_key[label] = per_key.get(label, 0) + count
        per_target.setdefault(backend_id, {})[label] = (
            per_target.get(backend_id, {}).get(label, 0) + count
        )
    await session.commit()
    referenced = {k for k in per_key if k != "plaintext"}
    targets = []
    for backend_id in sorted(per_target):
        counts = per_target[backend_id]
        total = sum(counts.values())
        at_current = counts.get(current, 0) if current else 0
        targets.append(
            {
                "target": backend_id,
                "role": (roles or {}).get(backend_id, "regular"),
                "total": total,
                "current": at_current,
                "older": total - at_current - counts.get("plaintext", 0),
                "plaintext": counts.get("plaintext", 0),
                "percent": round(100 * at_current / total, 1) if total else 100.0,
            }
        )
    total = sum(per_key.values())
    at_current = per_key.get(current, 0) if current else 0
    return {
        "enabled": bool(current),
        "current_key": current,
        "configured_keys": sorted(configured),
        "copies_per_key": per_key,
        "copies_per_target": per_target,
        "targets": targets,
        "to_rewrap": sum(n for k, n in per_key.items() if k not in ("plaintext", current)),
        "plaintext": per_key.get("plaintext", 0),
        "percent": round(100 * at_current / total, 1) if total else 100.0,
        # Copies whose master key is no longer configured can't be read.
        "missing_keys": sorted(referenced - configured),
        # Keys no copy needs any more: safe to remove from the configuration.
        "unused_keys": sorted(configured - referenced - ({current} if current else set())),
    }
