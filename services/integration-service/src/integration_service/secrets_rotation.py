"""Rotation of the stored secrets' key (P107-S4, ADR 0291): webhook signing
secrets (current and previous) and hand-over targets' signing secrets, each
sealed by integration-service's key ring (`dms_common.keyring`)."""

from __future__ import annotations

from collections import Counter

from dms_common import keyring
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from integration_service.models import HandoverTarget, WebhookSubscription

# (model, column) of every sealed value.
_COLUMNS = (
    (WebhookSubscription, "secret_encrypted"),
    (WebhookSubscription, "previous_secret_encrypted"),
    (HandoverTarget, "secret_encrypted"),
)


async def _rows(session: AsyncSession):
    for model, column in _COLUMNS:
        rows = (await session.execute(select(model).order_by(model.id))).scalars()
        for row in rows:
            value = getattr(row, column)
            if value is not None:
                yield row, column, value


async def status(session: AsyncSession, ring: keyring.KeyRing) -> dict:
    per_key: Counter[str] = Counter()
    async for _, _, value in _rows(session):
        per_key[keyring.key_id_of(value)] += 1
    current = ring.current_key_id
    return {
        "current_key": current,
        "writing_key": ring.writing_key_id,
        "configured_keys": ring.key_ids(),
        "values_per_key": dict(sorted(per_key.items())),
        "to_rewrap": sum(n for k, n in per_key.items() if current and k != current),
    }


async def rewrap(session: AsyncSession, ring: keyring.KeyRing, *, limit: int) -> dict:
    """Up to `limit` values onto the current key, committed together. A
    value that can't be read is counted and left as it is; `more` says
    whether further values wait. Without a current key there is nothing to
    do."""
    rewrapped = failed = remaining = 0
    errors: list[str] = []
    async for row, column, value in _rows(session):
        if not keyring.needs_rewrap(value, ring):
            continue
        if rewrapped + failed >= limit:
            remaining += 1
            continue
        try:
            setattr(row, column, keyring.rewrap(value, ring))
            rewrapped += 1
        except keyring.KeyRingError as exc:
            failed += 1
            errors.append(f"{type(row).__name__} {row.id} {column}: {exc}")
    await session.commit()
    return {
        "current_key": ring.current_key_id,
        "rewrapped": rewrapped,
        "failed": failed,
        "errors": errors[:20],
        "more": remaining > 0,
    }
