"""Master-key rotation (P105-S58, ADR 0289 Decision 3): every encrypted copy
whose data key an older master key wraps gets it wrapped by the current one.
The content isn't re-encrypted - only the header changes - but on object
storage the object is written again (no partial updates).

Run in batches (`POST /encryption/rewrap?limit=N`) until nothing is left;
`GET /encryption/status` shows the copies per master key, so an old key is
removed from the configuration only once no copy needs it. Each object is
rewritten under its metadata row lock and committed on its own, so an
upload or a delete of the same object never interleaves, and an interrupted
run loses nothing.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from storage_service import encryption, repository
from storage_service.backends.interface import ObjectNotFoundError, StorageBackend

logger = logging.getLogger(__name__)


async def rewrap_pending(
    session: AsyncSession,
    *,
    backends: dict[str, StorageBackend],
    provider: encryption.KeyProvider,
    lock_target_ids: set[str],
    limit: int,
    after: tuple[str, str] | None = None,
) -> dict:
    current = provider.current_key_id
    if not current:
        raise encryption.EncryptionError("no current master key configured - nothing to rotate to")
    done, failed, errors = 0, 0, []
    batch = await repository.copies_to_rewrap(session, current, limit, after)
    positions = [(c.object_key, c.backend_id) for c in batch]
    for key, target in positions:
        backend = backends.get(target)
        try:
            if not isinstance(backend, encryption.EncryptingBackend):
                raise encryption.EncryptionError(f"target {target!r} isn't configured any more")
            await repository.lock_metadata(session, key)
            fresh = await repository.get_copy(session, key, target)
            if fresh is None or fresh.encryption_key_id in (None, current):
                await session.commit()  # changed meanwhile: nothing to do
                continue
            stored = await backend.read_raw(key)
            if encryption.stored_key_id(stored) != current:
                retention = fresh.retention_until
                lock_until = (
                    retention
                    if target in lock_target_ids and retention and retention > datetime.now(UTC)
                    else None
                )
                await backend.write_raw(
                    key, encryption.rewrap(stored, provider, current), lock_until=lock_until
                )
            fresh.encryption_key_id = current
            fresh.updated_at = datetime.now(UTC)
            await session.commit()
            done += 1
        except (encryption.EncryptionError, ObjectNotFoundError, repository.NotFoundError) as exc:
            await session.rollback()
            failed += 1
            errors.append({"object_key": key, "backend_id": target, "error": str(exc)})
            logger.warning(
                "encryption_rewrap_failed",
                extra={"object_key": key, "backend_id": target, "error": str(exc)},
            )
    last = positions[-1] if positions else after
    remaining = len(await repository.copies_to_rewrap(session, current, 1, last))
    await session.commit()
    return {
        "current_key": current,
        "rewrapped": done,
        "failed": failed,
        "errors": errors[:20],
        # More behind this batch; `last` is where the next one starts.
        "more": bool(remaining),
        "last": list(last) if last else None,
    }


async def status(session: AsyncSession, *, provider: encryption.KeyProvider) -> dict:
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
    return {
        "enabled": bool(current),
        "current_key": current,
        "configured_keys": sorted(configured),
        "copies_per_key": per_key,
        "copies_per_target": per_target,
        "to_rewrap": sum(n for k, n in per_key.items() if k not in ("plaintext", current)),
        "plaintext": per_key.get("plaintext", 0),
        # Copies whose master key is no longer configured can't be read.
        "missing_keys": sorted(referenced - configured),
        # Keys no copy needs any more: safe to remove from the configuration.
        "unused_keys": sorted(configured - referenced - ({current} if current else set())),
    }
