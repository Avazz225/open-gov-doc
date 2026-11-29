"""Offloading closed months into signed segments, and verifying across them
(P101-S3a, ADR 0274 Decisions 2 and 4).

One run (`run_archive_tick`), under an advisory lock so one replica works:
1. finish a segment whose rows weren't deleted yet (a run that stopped);
2. take the entries after the anchor, in id order, while they belong to the
   same month and that month lies before the live window (at most
   `max_rows` per segment);
3. check their chain, write the segment and its manifest to the archive
   targets, read both back and compare, timestamp the manifest's SHA-256,
   record the segment and append `audit.segment.archived` to the chain;
4. delete the rows in batches - except pinned ones (ADR 0274: permanent
   events and `document.exported` stay live as copies).
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from dms_eventbus_client import Event
from sqlalchemy import and_, delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audit_service import repository, retention, segments
from audit_service.clients import ArchiveStorageClient, TimestampClient
from audit_service.hashchain import GENESIS_HASH
from audit_service.models import (
    AuditEvent,
    AuditEventRestored,
    AuditRestore,
    AuditRetentionConfig,
    AuditSegment,
    AuditSegmentKey,
)

logger = logging.getLogger(__name__)

ARCHIVE_LOCK_KEY = 0x0A0D_A7C1
DELETE_BATCH = 5000
# Postgres takes at most 32,767 parameters per statement: 2,000 restored rows
# of 13 columns stay well below (found live with a 51,000-row month).
INSERT_BATCH = 2000


class ArchiveError(Exception):
    """The run stopped; nothing was deleted."""


def short_error(exc: Exception) -> str:
    """One readable line for an admin: a database error's own message, not
    the whole statement with its parameters (found live)."""
    original = getattr(exc, "orig", None) or exc
    first_line = str(original).strip().splitlines()[0] if str(original).strip() else ""
    return f"{type(original).__name__}: {first_line}"[:300]


@dataclass(frozen=True)
class ArchiveConfig:
    live_months: int = 6
    # Tests and live checks only: offload every month that ended at least this
    # many days ago instead of the month-based window.
    live_window_days: int | None = None
    # Rows per segment: one month may become several parts; this bounds the
    # memory of one run (rows, JSON and gzip are held at once).
    max_rows: int = 100_000
    installation_id: str | None = None


def _month_start(moment: datetime) -> datetime:
    return moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _add_months(moment: datetime, months: int) -> datetime:
    index = moment.year * 12 + (moment.month - 1) + months
    return moment.replace(year=index // 12, month=index % 12 + 1)


def boundary(now: datetime, config: ArchiveConfig) -> datetime:
    """Entries recorded before this instant may leave the live table: whole
    months only, older than the live window."""
    if config.live_window_days is not None:
        return _month_start(now - timedelta(days=config.live_window_days))
    return _add_months(_month_start(now), -config.live_months)


def _month(moment: datetime) -> str:
    return moment.strftime("%Y-%m")


async def _append_own_event(session: AsyncSession, event_type: str, subject: str, payload: dict):
    """audit-service's own actions go straight into the chain (no NATS)."""
    await repository.append_event(
        session,
        Event(
            event_type=event_type,
            service_name="audit-service",
            subject=subject,
            payload=payload,
            actor="system:audit-archive",
        ),
    )


async def _store_keys(session: AsyncSession, number: int, keys: set[tuple[str, str]]) -> None:
    await session.execute(delete(AuditSegmentKey).where(AuditSegmentKey.segment_number == number))
    rows = [{"segment_number": number, "kind": k, "value": v} for k, v in sorted(keys)]
    for start in range(0, len(rows), INSERT_BATCH):
        await session.execute(insert(AuditSegmentKey), rows[start : start + INSERT_BATCH])


async def _delete_offloaded_rows(
    session_factory: async_sessionmaker[AsyncSession], segment: AuditSegment
) -> int:
    """Deletes the segment's rows from the live table, keeping pinned ones."""
    deleted = 0
    cursor = segment.first_id - 1
    while cursor < segment.last_id:
        async with session_factory() as session:
            rows = (
                await session.execute(
                    select(AuditEvent.id, AuditEvent.event_type)
                    .where(and_(AuditEvent.id > cursor, AuditEvent.id <= segment.last_id))
                    .order_by(AuditEvent.id)
                    .limit(DELETE_BATCH)
                )
            ).all()
            if not rows:
                break
            doomed = [row.id for row in rows if not retention.is_pinned(row.event_type)]
            if doomed:
                result = await session.execute(delete(AuditEvent).where(AuditEvent.id.in_(doomed)))
                deleted += result.rowcount or 0
            cursor = rows[-1].id
            await session.commit()
    async with session_factory() as session:
        await session.execute(
            update(AuditSegment)
            .where(AuditSegment.number == segment.number)
            .values(status="offloaded", offloaded_at=datetime.now(UTC))
        )
        await session.commit()
    return deleted


async def _next_segment(
    session: AsyncSession,
    storage: ArchiveStorageClient,
    timestamps: TimestampClient,
    config: ArchiveConfig,
    limit: datetime,
) -> AuditSegment | None:
    previous = await session.scalar(
        select(AuditSegment).order_by(AuditSegment.number.desc()).limit(1)
    )
    after_id = previous.last_id if previous else 0
    expected_prev = previous.last_hash if previous else GENESIS_HASH
    rows = (
        (
            await session.execute(
                select(AuditEvent)
                .where(AuditEvent.id > after_id)
                .order_by(AuditEvent.id)
                .limit(config.max_rows)
            )
        )
        .scalars()
        .all()
    )
    if not rows or rows[0].recorded_at >= limit:
        return None
    month_start = _month_start(rows[0].recorded_at)
    upper = min(_add_months(month_start, 1), limit)
    # Stop at the first entry past the month: ids, not timestamps, define the
    # chain, so the segment must be a run of consecutive entries.
    part = []
    for row in rows:
        if row.recorded_at >= upper:
            break
        part.append(row)

    actor_cutover = await repository.get_actor_field_cutover_id(session)
    obo_cutover = await repository.get_on_behalf_of_field_cutover_id(session)
    records = [segments.row_to_record(row) for row in part]
    session.expunge_all()
    pinned = sum(1 for r in records if retention.is_pinned(r["event_type"]))
    classes: dict[str, int] = {}
    for r in records:
        cls = retention.class_of(r["event_type"])
        classes[cls] = classes.get(cls, 0) + 1

    number = (previous.number if previous else 0) + 1
    month = _month(month_start)
    keys = segments.keys(number, month)
    probe = {
        "first_id": records[0]["id"],
        "last_id": records[-1]["id"],
        "count": len(records),
        "first_prev_hash": records[0]["prev_hash"],
        "last_hash": records[-1]["hash"],
        "actor_field_cutover_id": actor_cutover,
        "on_behalf_of_field_cutover_id": obo_cutover,
    }
    check = await asyncio.to_thread(segments.verify_records, records, probe, expected_prev)
    if not check.ok:
        raise ArchiveError(
            f"Kette vor der Auslagerung gebrochen bei id {check.broken_at_id}: {check.error}"
        )

    file_bytes = await asyncio.to_thread(segments.encode, records)
    manifest = segments.build_manifest(
        number=number,
        month=month,
        records=records,
        file_bytes=file_bytes,
        file_key=keys["file"],
        previous_manifest_sha256=previous.manifest_sha256 if previous else None,
        actor_cutover=actor_cutover,
        obo_cutover=obo_cutover,
        pinned=pinned,
        classes=classes,
        created_at=datetime.now(UTC),
        installation_id=config.installation_id,
    )
    manifest_raw = segments.manifest_bytes(manifest)
    manifest_sha = segments.sha256(manifest_raw)

    await storage.put(keys["file"], file_bytes, "application/gzip")
    await storage.put(keys["manifest"], manifest_raw, "application/json")
    # Read back before anything is deleted: the archive must hold exactly this.
    if segments.sha256(await storage.get(keys["file"])) != manifest["file"]["sha256"]:
        raise ArchiveError(f"Segment {number}: Rücklesen weicht ab")
    if segments.sha256(await storage.get(keys["manifest"])) != manifest_sha:
        raise ArchiveError(f"Segment {number}: Manifest weicht beim Rücklesen ab")
    stamp = await timestamps.issue(manifest_sha)
    await storage.put(
        keys["timestamp"], base64.b64decode(stamp["token"]), "application/timestamp-reply"
    )

    segment = AuditSegment(
        number=number,
        month=month,
        first_id=records[0]["id"],
        last_id=records[-1]["id"],
        count=len(records),
        pinned_count=pinned,
        first_prev_hash=records[0]["prev_hash"],
        last_hash=records[-1]["hash"],
        file_key=keys["file"],
        file_sha256=manifest["file"]["sha256"],
        file_size=len(file_bytes),
        manifest_key=keys["manifest"],
        manifest_sha256=manifest_sha,
        previous_manifest_sha256=manifest["previous_manifest_sha256"],
        timestamp_token=stamp["token"],
        timestamp_gen_time=datetime.fromisoformat(stamp["gen_time"]),
        status="stored",
        created_at=datetime.now(UTC),
        version=1,
        original_manifest_sha256=manifest_sha,
        redacted_count=0,
        keys_indexed=True,
    )
    session.add(segment)
    await session.flush()
    await _store_keys(session, number, segments.index_keys(records))
    await _append_own_event(
        session,
        "audit.segment.archived",
        f"segment-{number}",
        {
            "number": number,
            "month": month,
            "first_id": segment.first_id,
            "last_id": segment.last_id,
            "count": segment.count,
            "pinned": pinned,
            "manifest_sha256": manifest_sha,
            "file_key": keys["file"],
        },
    )
    return segment


async def run_archive_tick(
    session_factory: async_sessionmaker[AsyncSession],
    storage: ArchiveStorageClient,
    timestamps: TimestampClient,
    config: ArchiveConfig,
    now: datetime | None = None,
    max_segments: int = 1000,
) -> list[int]:
    """Offloads every eligible run of entries; returns the segment numbers.
    Another replica holding the lock means this one does nothing."""
    limit = boundary(now or datetime.now(UTC), config)
    done: list[int] = []
    for _ in range(max_segments):
        async with session_factory() as session:
            got = await session.scalar(select(func.pg_try_advisory_xact_lock(ARCHIVE_LOCK_KEY)))
            if not got:
                return done
            unfinished = await session.scalar(
                select(AuditSegment)
                .where(AuditSegment.status == "stored")
                .order_by(AuditSegment.number)
                .limit(1)
            )
            if unfinished is None:
                unfinished = await _next_segment(session, storage, timestamps, config, limit)
                if unfinished is None:
                    return done
                await session.commit()
                done.append(unfinished.number)
        await _delete_offloaded_rows(session_factory, unfinished)
        logger.info(
            "audit_segment_offloaded",
            extra={"segment": unfinished.number, "month": unfinished.month},
        )
    return done


# --- Full verification (Decision 4) ---------------------------------------------


async def verify_all(
    session_factory: async_sessionmaker[AsyncSession],
    storage: ArchiveStorageClient,
    timestamps: TimestampClient,
) -> dict:
    """Manifest chain, each segment (file hash, timestamp, inner chain), the
    junction to the live table, and the live table itself."""
    async with session_factory() as session:
        stored = (
            (await session.execute(select(AuditSegment).order_by(AuditSegment.number)))
            .scalars()
            .all()
        )
        session.expunge_all()
    problems: list[dict] = []
    expected_prev = GENESIS_HASH
    previous_manifest: str | None = None
    events = 0
    for seg in stored:
        try:
            manifest_raw = await storage.get(seg.manifest_key)
            manifest_sha = segments.sha256(manifest_raw)
            manifest = json.loads(manifest_raw)
            if manifest_sha != seg.manifest_sha256:
                problems.append({"segment": seg.number, "error": "Manifest verändert"})
            if manifest.get("previous_manifest_sha256") != previous_manifest:
                problems.append({"segment": seg.number, "error": "Manifest-Kette unterbrochen"})
            if manifest.get("version", 1) > 1 and manifest.get("original_manifest_sha256") != (
                seg.original_manifest_sha256 or seg.manifest_sha256
            ):
                problems.append({"segment": seg.number, "error": "Versionskette unterbrochen"})
            stamp = await timestamps.verify(manifest_sha, seg.timestamp_token)
            if not stamp.get("valid"):
                problems.append(
                    {"segment": seg.number, "error": "Zeitstempel: " + "; ".join(stamp["errors"])}
                )
            data = await storage.get(manifest["file"]["key"])
            if segments.sha256(data) != manifest["file"]["sha256"]:
                problems.append({"segment": seg.number, "error": "Segmentdatei verändert"})
            check = await asyncio.to_thread(
                lambda d=data, m=manifest, p=expected_prev: segments.verify_records(
                    list(segments.decode(d)), m, p
                )
            )
            events += check.checked
            if not check.ok:
                problems.append(
                    {
                        "segment": seg.number,
                        "error": check.error,
                        "broken_at_id": check.broken_at_id,
                    }
                )
            stubs = sum(1 for r in segments.decode(data) if segments.is_stub(r))
            if stubs != (manifest.get("redacted") or {}).get("total", 0):
                problems.append({"segment": seg.number, "error": "Unerklärte Platzhalter"})
            expected_prev = manifest["last_hash"]
            # The next segment names version 1 of this one.
            previous_manifest = seg.original_manifest_sha256 or manifest_sha
        except Exception as exc:  # noqa: BLE001 - report and go on with the next
            problems.append({"segment": seg.number, "error": f"{type(exc).__name__}: {exc}"})
    async with session_factory() as session:
        anchor_id, anchor_hash = await repository.anchor(session)
        if stored and anchor_hash != expected_prev:
            problems.append({"segment": None, "error": "Anker der Live-Tabelle passt nicht"})
        live = await repository.verify_live(session, incremental=False, record=False)
        await session.rollback()
    if not live.ok:
        problems.append(
            {
                "segment": None,
                "error": f"Live-Tabelle: {live.error}",
                "broken_at_id": live.broken_at_id,
            }
        )
    return {
        "ok": not problems,
        "segments": len(stored),
        "archived_events": events,
        "live_events": live.checked,
        "anchor_id": anchor_id,
        "problems": problems,
    }


# --- P101-S3b: loading a segment, key index, expiry, restore, coverage ----------


async def _previous_last_hash(session: AsyncSession, number: int) -> str:
    previous = await session.get(AuditSegment, number - 1)
    return previous.last_hash if previous else GENESIS_HASH


async def _load_checked(
    session: AsyncSession,
    storage: ArchiveStorageClient,
    timestamps: TimestampClient,
    seg: AuditSegment,
) -> tuple[list[dict], dict]:
    """The segment's records, after checking manifest, timestamp, file hash
    and inner chain - nothing is used from an archive that doesn't verify."""
    manifest_raw = await storage.get(seg.manifest_key)
    manifest_sha = segments.sha256(manifest_raw)
    if manifest_sha != seg.manifest_sha256:
        raise ArchiveError(f"Segment {seg.number}: Manifest verändert")
    stamp = await timestamps.verify(manifest_sha, seg.timestamp_token)
    if not stamp.get("valid"):
        raise ArchiveError(f"Segment {seg.number}: Zeitstempel ungültig")
    manifest = json.loads(manifest_raw)
    data = await storage.get(manifest["file"]["key"])
    if segments.sha256(data) != manifest["file"]["sha256"]:
        raise ArchiveError(f"Segment {seg.number}: Segmentdatei verändert")
    records = await asyncio.to_thread(lambda: list(segments.decode(data)))
    expected_prev = await _previous_last_hash(session, seg.number)
    check = segments.verify_records(records, manifest, expected_prev)
    if not check.ok:
        raise ArchiveError(f"Segment {seg.number}: {check.error} (id {check.broken_at_id})")
    return records, manifest


async def index_missing_keys(
    session_factory: async_sessionmaker[AsyncSession],
    storage: ArchiveStorageClient,
    timestamps: TimestampClient,
) -> list[int]:
    """Segments written before the key index existed (P101-S3a) get it."""
    async with session_factory() as session:
        numbers = (
            await session.scalars(
                select(AuditSegment.number)
                .where(AuditSegment.keys_indexed.is_not(True))
                .order_by(AuditSegment.number)
            )
        ).all()
    for number in numbers:
        async with session_factory() as session:
            seg = await session.get(AuditSegment, number)
            records, _ = await _load_checked(session, storage, timestamps, seg)
            await _store_keys(session, number, segments.index_keys(records))
            seg.keys_indexed = True
            await session.commit()
    return list(numbers)


async def load_retention(session: AsyncSession) -> tuple[dict, list[tuple[str, str]]]:
    config = await session.get(AuditRetentionConfig, 1)
    periods = dict(retention.DEFAULT_PERIODS)
    overrides: list[tuple[str, str]] = []
    if config is not None:
        periods.update(config.periods or {})
        overrides = [(r["prefix"], r["class"]) for r in config.rules or []]
    return periods, retention.effective_rules(overrides)


_HOLD_TYPES = (
    "document.legal_hold.set",
    "document.legal_hold.released",
    "folder.legal_hold.set",
    "folder.legal_hold.released",
)


async def active_holds(session: AsyncSession) -> set[str]:
    """Subjects whose latest hold event is a `set` (ADR 0274: the hold events
    are permanent and pinned, so the live table has all of them). A hold on
    a folder protects the folder's own events, not those of documents in it:
    the trail doesn't know the folder tree."""
    rows = (
        await session.execute(
            select(AuditEvent.subject, AuditEvent.event_type)
            .where(AuditEvent.event_type.in_(_HOLD_TYPES))
            .order_by(AuditEvent.id)
        )
    ).all()
    latest: dict[str, str] = {}
    for subject, event_type in rows:
        if subject:
            latest[subject] = event_type
    return {subject for subject, kind in latest.items() if kind.endswith(".set")}


def expired_records(
    records: list[dict],
    periods: dict,
    rules: list[tuple[str, str]],
    holds: set[str],
    now: datetime,
) -> dict[int, str]:
    """id -> class of every entry whose period ended (never a stub, never a
    held subject, never a permanent class)."""
    expired: dict[int, str] = {}
    for record in records:
        if segments.is_stub(record):
            continue
        cls = retention.class_of(record["event_type"], rules)
        days = retention.period_days(cls, periods)
        if days is None or record.get("subject") in holds:
            continue
        if datetime.fromisoformat(record["recorded_at"]) + timedelta(days=days) <= now:
            expired[record["id"]] = cls
    return expired


async def run_expiry(
    session_factory: async_sessionmaker[AsyncSession],
    storage: ArchiveStorageClient,
    timestamps: TimestampClient,
    now: datetime | None = None,
) -> list[dict]:
    """Replaces expired entries by stubs in a new version of each affected
    segment (ADR 0274 Decision 3). The new version is written, read back
    and timestamped before the old one is removed."""
    now = now or datetime.now(UTC)
    done: list[dict] = []
    async with session_factory() as session:
        numbers = (
            await session.scalars(
                select(AuditSegment.number)
                .where(AuditSegment.status == "offloaded")
                .order_by(AuditSegment.number)
            )
        ).all()
    for number in numbers:
        async with session_factory() as session:
            got = await session.scalar(select(func.pg_try_advisory_xact_lock(ARCHIVE_LOCK_KEY)))
            if not got:
                return done
            seg = await session.get(AuditSegment, number)
            periods, rules = await load_retention(session)
            records, manifest = await _load_checked(session, storage, timestamps, seg)
            expired = expired_records(records, periods, rules, await active_holds(session), now)
            if not expired:
                await session.rollback()
                continue
            new_records = [
                segments.stub(r, expired[r["id"]], "Fristablauf") if r["id"] in expired else r
                for r in records
            ]
            version = seg.version + 1
            keys = segments.keys(seg.number, seg.month, version)
            file_bytes = await asyncio.to_thread(segments.encode, new_records)
            by_class: dict[str, int] = {}
            for cls in expired.values():
                by_class[cls] = by_class.get(cls, 0) + 1
            total = sum(1 for r in new_records if segments.is_stub(r))
            new_manifest = {
                **manifest,
                "version": version,
                "file": {
                    "key": keys["file"],
                    "sha256": segments.sha256(file_bytes),
                    "size": len(file_bytes),
                    "encoding": "gzip",
                    "format": "jsonl",
                },
                "original_manifest_sha256": seg.original_manifest_sha256 or seg.manifest_sha256,
                "previous_version_sha256": seg.manifest_sha256,
                "redacted": {"total": total, "this_version": by_class, "reason": "Fristablauf"},
                "created_at": now.isoformat(),
            }
            manifest_raw = segments.manifest_bytes(new_manifest)
            manifest_sha = segments.sha256(manifest_raw)
            await storage.put(keys["file"], file_bytes, "application/gzip")
            await storage.put(keys["manifest"], manifest_raw, "application/json")
            if segments.sha256(await storage.get(keys["file"])) != new_manifest["file"]["sha256"]:
                raise ArchiveError(f"Segment {number}: Rücklesen der neuen Version weicht ab")
            if segments.sha256(await storage.get(keys["manifest"])) != manifest_sha:
                raise ArchiveError(f"Segment {number}: Manifest der neuen Version weicht ab")
            stamp = await timestamps.issue(manifest_sha)
            await storage.put(
                keys["timestamp"], base64.b64decode(stamp["token"]), "application/timestamp-reply"
            )
            old = {
                "file": seg.file_key,
                "manifest": seg.manifest_key,
                "timestamp": seg.manifest_key.removesuffix(".manifest.json") + ".manifest.tsr",
            }
            seg.original_manifest_sha256 = seg.original_manifest_sha256 or seg.manifest_sha256
            seg.version = version
            seg.file_key = keys["file"]
            seg.file_sha256 = new_manifest["file"]["sha256"]
            seg.file_size = len(file_bytes)
            seg.manifest_key = keys["manifest"]
            seg.manifest_sha256 = manifest_sha
            seg.timestamp_token = stamp["token"]
            seg.timestamp_gen_time = datetime.fromisoformat(stamp["gen_time"])
            seg.redacted_count = total
            await _store_keys(session, number, segments.index_keys(new_records))
            # A pinned live copy (e.g. `document.exported`) expires with it.
            expired_ids = sorted(expired)
            for start in range(0, len(expired_ids), DELETE_BATCH):
                chunk = expired_ids[start : start + DELETE_BATCH]
                await session.execute(delete(AuditEvent).where(AuditEvent.id.in_(chunk)))
                await session.execute(
                    delete(AuditEventRestored).where(AuditEventRestored.id.in_(chunk))
                )
            await _append_own_event(
                session,
                "audit.segment.redacted",
                f"segment-{number}",
                {
                    "number": number,
                    "month": seg.month,
                    "version": version,
                    "expired": len(expired),
                    "by_class": by_class,
                    "manifest_sha256": manifest_sha,
                },
            )
            await session.commit()
        for key in old.values():
            try:
                await storage.delete(key)
            except Exception:  # noqa: BLE001 - a leftover old version is harmless
                logger.warning("audit_old_segment_version_not_deleted", extra={"key": key})
        done.append({"segment": number, "version": version, "expired": len(expired)})
    return done


async def run_restore(
    session_factory: async_sessionmaker[AsyncSession],
    storage: ArchiveStorageClient,
    timestamps: TimestampClient,
    restore_id: str,
) -> None:
    """Loads a month's segments, each checked, into `audit_event_restored`.
    Stubs and entries that are still live (pinned) are not loaded."""
    async with session_factory() as session:
        restore = await session.get(AuditRestore, restore_id)
        month = restore.month
        segs = (
            await session.scalars(
                select(AuditSegment)
                .where(AuditSegment.month == month)
                .order_by(AuditSegment.number)
            )
        ).all()
        session.expunge_all()
    try:
        if not segs:
            raise ArchiveError(f"Kein Segment für {month}")
        loaded = 0
        for seg in segs:
            async with session_factory() as session:
                records, _ = await _load_checked(session, storage, timestamps, seg)
                live_ids = set(
                    (
                        await session.scalars(
                            select(AuditEvent.id).where(
                                AuditEvent.id.between(seg.first_id, seg.last_id)
                            )
                        )
                    ).all()
                )
                rows = [
                    {
                        **{
                            k: r[k]
                            for k in segments.STUB_FIELDS
                            if k not in ("occurred_at", "recorded_at")
                        },
                        "occurred_at": datetime.fromisoformat(r["occurred_at"]),
                        "recorded_at": datetime.fromisoformat(r["recorded_at"]),
                        "service_name": r["service_name"],
                        "subject": r["subject"],
                        "payload": r["payload"],
                        "actor": r["actor"],
                        "on_behalf_of": r["on_behalf_of"],
                        "restore_id": restore_id,
                    }
                    for r in records
                    if not segments.is_stub(r) and r["id"] not in live_ids
                ]
                await session.execute(
                    delete(AuditEventRestored).where(
                        AuditEventRestored.id.between(seg.first_id, seg.last_id)
                    )
                )
                for start in range(0, len(rows), INSERT_BATCH):
                    await session.execute(
                        insert(AuditEventRestored), rows[start : start + INSERT_BATCH]
                    )
                loaded += len(rows)
                await session.commit()
        async with session_factory() as session:
            restore = await session.get(AuditRestore, restore_id)
            restore.status, restore.rows = "active", loaded
            await _append_own_event(
                session,
                "audit.archive.restored",
                month,
                {
                    "month": month,
                    "rows": loaded,
                    "until": restore.expires_at.isoformat(),
                    "requested_by": restore.requested_by,
                },
            )
            await session.commit()
    except Exception as exc:  # noqa: BLE001 - the restore row says what happened
        logger.warning("audit_restore_failed", exc_info=True)
        async with session_factory() as session:
            await session.execute(
                delete(AuditEventRestored).where(AuditEventRestored.restore_id == restore_id)
            )
            restore = await session.get(AuditRestore, restore_id)
            restore.status, restore.error = "failed", short_error(exc)
            await session.commit()


async def end_restores(
    session_factory: async_sessionmaker[AsyncSession],
    now: datetime | None = None,
    restore_id: str | None = None,
) -> list[str]:
    """Removes restored rows whose time ran out (or one restore, on request)."""
    now = now or datetime.now(UTC)
    async with session_factory() as session:
        query = select(AuditRestore).where(AuditRestore.status == "active")
        query = (
            query.where(AuditRestore.id == restore_id)
            if restore_id
            else query.where(AuditRestore.expires_at <= now)
        )
        ended = (await session.scalars(query)).all()
        for restore in ended:
            await session.execute(
                delete(AuditEventRestored).where(AuditEventRestored.restore_id == restore.id)
            )
            restore.status = "ended"
        await session.commit()
        return [r.id for r in ended]


def _month_bounds(month: str) -> tuple[datetime, datetime]:
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=UTC)
    return start, _add_months(start, 1)


async def coverage(
    session: AsyncSession,
    *,
    actor: str | None = None,
    on_behalf_of: str | None = None,
    subject: str | None = None,
    event_type: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> dict:
    """What a query over the live table (plus restored months) can't see
    (ADR 0274 Decision 5): the archived months in the window, which of them
    are restored, and which may hold matches according to the key index."""
    anchor_id, _ = await repository.anchor(session)
    complete_since = await session.scalar(
        select(func.min(AuditEvent.recorded_at)).where(AuditEvent.id > anchor_id)
    )
    segs = (await session.execute(select(AuditSegment.number, AuditSegment.month))).all()
    months: dict[str, list[int]] = {}
    for number, month in segs:
        months.setdefault(month, []).append(number)
    restores = {
        r.month: r.expires_at
        for r in (
            await session.scalars(select(AuditRestore).where(AuditRestore.status == "active"))
        ).all()
    }
    candidates: set[int] | None = None
    for kind, value in (
        ("actor", actor),
        ("on_behalf_of", on_behalf_of),
        ("subject", subject),
        ("event_type", event_type),
    ):
        if value is None:
            continue
        condition = (
            AuditSegmentKey.value.like(f"{value[:-1]}%")
            if kind == "event_type" and value.endswith(".>")
            else AuditSegmentKey.value == value
        )
        hits = set(
            (
                await session.scalars(
                    select(AuditSegmentKey.segment_number).where(
                        AuditSegmentKey.kind == kind, condition
                    )
                )
            ).all()
        )
        candidates = hits if candidates is None else candidates & hits
    archived = []
    for month in sorted(months):
        start, end = _month_bounds(month)
        if (since and end <= since) or (until and start > until):
            continue
        archived.append(
            {
                "month": month,
                "restored_until": restores[month].isoformat() if month in restores else None,
                "possible_hits": candidates is None or bool(candidates & set(months[month])),
            }
        )
    return {
        "complete_since": complete_since.isoformat() if complete_since else None,
        "archived_months": archived,
        "missing": [m["month"] for m in archived if m["possible_hits"] and not m["restored_until"]],
    }
