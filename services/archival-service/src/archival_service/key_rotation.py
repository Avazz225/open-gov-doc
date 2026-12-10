"""Rotation of the archive encryption key (P107-S4, ADR 0291).

What archival-service seals itself: archive copies of documents and case
packages (`encrypted=true`), written to storage-service's archive targets, and
the TR-ESOR client key in the database. Each names its key
(`dms_common.keyring`); values from before name none and belong to the former
single key, `legacy`.

`rewrap` moves them onto the current key in batches: an archive copy is read,
sealed again and written back under the same object key (storage-service
keeps the object's previous version where the target versions it; on an
Object Lock target a write is a new version, the locked one stays). The
transfer's checksum and key id follow. A copy that can't be read or written
is counted and skipped; the cursor (`last`) carries on behind it.
"""

from __future__ import annotations

import hashlib
from collections import Counter

from dms_common import keyring
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from archival_service.models import ArchivalTransfer, CaseArchivalTransfer, PreservationConfig

_TABLES = (("document", ArchivalTransfer), ("case", CaseArchivalTransfer))


def _key_of(row) -> str:
    return row.encryption_key_id or keyring.LEGACY


async def status(session: AsyncSession, keystore) -> dict:
    per_key: Counter[str] = Counter()
    for _, model in _TABLES:
        rows = await session.execute(
            select(model.encryption_key_id, func.count())
            .where(model.encrypted.is_(True), model.storage_object_key.is_not(None))
            .group_by(model.encryption_key_id)
        )
        for key_id, count in rows:
            per_key[key_id or keyring.LEGACY] += count
    config = await session.get(PreservationConfig, 1)
    client_key = None
    if config is not None and config.client_key_encrypted is not None:
        client_key = keyring.key_id_of(config.client_key_encrypted)
    current = keystore.current_key_id
    return {
        "current_key": current,
        "configured_keys": keystore.key_ids(),
        "copies_per_key": dict(sorted(per_key.items())),
        "client_key": client_key,
        "to_rewrap": sum(n for k, n in per_key.items() if current and k != current)
        + (1 if current and client_key and client_key != current else 0),
    }


def _cursor(after: str | None) -> tuple[int, str]:
    if not after:
        return 0, ""
    kind, _, row_id = after.partition(":")
    index = next((i for i, (k, _) in enumerate(_TABLES) if k == kind), 0)
    return index, row_id


async def rewrap(
    session: AsyncSession, keystore, storage_client, *, limit: int, after: str | None
) -> dict:
    current = keystore.current_key_id
    result = {
        "current_key": current,
        "rewrapped": 0,
        "failed": 0,
        "errors": [],
        "client_key": None,
    }
    if not current:
        return {**result, "more": False, "last": None}
    # The TR-ESOR client key first: one value in the database.
    config = await session.get(PreservationConfig, 1)
    if (
        not after
        and config is not None
        and config.client_key_encrypted is not None
        and keyring.needs_rewrap(config.client_key_encrypted, keystore)
    ):
        try:
            config.client_key_encrypted = keyring.rewrap(config.client_key_encrypted, keystore)
            await session.commit()
            result["client_key"] = "rewrapped"
        except Exception as exc:  # noqa: BLE001 - reported, the copies go on
            await session.rollback()
            result["client_key"] = f"failed: {exc}"

    start_table, start_id = _cursor(after)
    handled = 0
    last: str | None = None
    for index, (kind, model) in enumerate(_TABLES):
        if index < start_table:
            continue
        statement = (
            select(model.id, model.storage_object_key)
            .where(
                model.encrypted.is_(True),
                model.storage_object_key.is_not(None),
                func.coalesce(model.encryption_key_id, keyring.LEGACY) != current,
            )
            .order_by(model.id)
        )
        if index == start_table and start_id:
            statement = statement.where(model.id > start_id)
        rows = (await session.execute(statement.limit(limit - handled + 1))).all()
        for row_id, object_key in rows:
            if handled >= limit:
                return {**result, "more": True, "last": last}
            handled += 1
            last = f"{kind}:{row_id}"
            try:
                blob, content_type = await storage_client.download_archive_copy_typed(object_key)
                sealed = keyring.rewrap(blob, keystore)
                if sealed is not blob:
                    await storage_client.upload_archive_copy(object_key, sealed, content_type)
                await session.execute(
                    update(model)
                    .where(model.id == row_id)
                    .values(
                        checksum_sha256=hashlib.sha256(sealed).hexdigest(),
                        encryption_key_id=keyring.key_id_of(sealed),
                    )
                )
                await session.commit()
                result["rewrapped"] += 1
            except Exception as exc:  # noqa: BLE001 - one copy must not stop the rest
                await session.rollback()
                result["failed"] += 1
                if len(result["errors"]) < 20:
                    result["errors"].append(f"{last}: {exc}")
    return {**result, "more": False, "last": last}
