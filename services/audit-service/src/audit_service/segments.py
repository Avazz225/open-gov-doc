"""Archived audit segments (P101-S3a, ADR 0274 Decision 2) - pure functions.

A segment is a run of consecutive chain entries (one month, split into parts
of at most `max_rows`), stored as gzip-compressed JSON lines, exactly as in
the table: every field that enters the hash, plus `prev_hash`/`hash`. Its
manifest names the id range, the chain anchors (the first entry's
`prev_hash`, the last entry's `hash`), the field cutovers needed to recompute
hashes, the file's SHA-256 and the previous manifest's SHA-256 - so the
manifests form their own chain and a missing segment is noticed. The
manifest's SHA-256 is what gets timestamped (RFC 3161).
"""

from __future__ import annotations

import gzip
import hashlib
import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime

from audit_service.hashchain import GENESIS_HASH, compute_hash

FORMAT = "og-doc-audit-segment/1"


def row_to_record(row) -> dict:
    """One table row as stored in a segment. Datetimes use the same
    `isoformat()` the hash was computed with."""
    return {
        "id": row.id,
        "event_id": row.event_id,
        "event_type": row.event_type,
        "occurred_at": row.occurred_at.isoformat(),
        "service_name": row.service_name,
        "subject": row.subject,
        "payload": row.payload,
        "actor": row.actor,
        "on_behalf_of": row.on_behalf_of,
        "recorded_at": row.recorded_at.isoformat(),
        "prev_hash": row.prev_hash,
        "hash": row.hash,
    }


def record_hash(record: dict, prev_hash: str, actor_cutover: int, obo_cutover: int) -> str:
    """Recomputes an entry's hash from its stored form (the same fields and
    cutover rules as `repository._hashable_fields`)."""
    fields = {
        "event_id": record["event_id"],
        "event_type": record["event_type"],
        "occurred_at": record["occurred_at"],
        "service_name": record["service_name"],
        "subject": record["subject"],
        "payload": record["payload"],
        "recorded_at": record["recorded_at"],
    }
    if record["id"] > actor_cutover:
        fields["actor"] = record["actor"]
    if record["id"] > obo_cutover:
        fields["on_behalf_of"] = record["on_behalf_of"]
    return compute_hash(prev_hash, fields)


STUB_FIELDS = ("id", "event_id", "event_type", "occurred_at", "recorded_at", "prev_hash", "hash")


def stub(record: dict, retention_class: str, reason: str) -> dict:
    """An expired entry (ADR 0274 Decision 3): payload, actor and subject are
    gone; the hash links stay, so the chain is still verifiable and the
    removal is visible."""
    kept = {key: record[key] for key in STUB_FIELDS}
    kept["redacted"] = {"class": retention_class, "reason": reason}
    return kept


def is_stub(record: dict) -> bool:
    return "redacted" in record


KEY_KINDS = ("actor", "on_behalf_of", "subject", "event_type")


def index_keys(records: Iterable[dict]) -> set[tuple[str, str]]:
    """The distinct values readers filter by (ADR 0274 Decision 5): which
    segments may hold events of an actor or a subject."""
    found: set[tuple[str, str]] = set()
    for record in records:
        if is_stub(record):
            continue
        for kind in KEY_KINDS:
            value = record.get(kind)
            if value:
                found.add((kind, str(value)[:255]))
    return found


def encode(records: Iterable[dict]) -> bytes:
    """JSON lines, gzip without a timestamp in the header: the same records
    always give the same bytes (and the same SHA-256)."""
    lines = "".join(
        json.dumps(r, sort_keys=True, ensure_ascii=False, default=str) + "\n" for r in records
    )
    return gzip.compress(lines.encode("utf-8"), mtime=0)


def decode(data: bytes) -> Iterator[dict]:
    for line in gzip.decompress(data).decode("utf-8").splitlines():
        if line.strip():
            yield json.loads(line)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest_bytes(manifest: dict) -> bytes:
    return json.dumps(manifest, sort_keys=True, ensure_ascii=False, indent=1).encode("utf-8")


def keys(number: int, month: str, version: int = 1) -> dict[str, str]:
    base = f"audit/segments/{number:06d}-{month}" + (f".v{version}" if version > 1 else "")
    return {
        "file": f"{base}.jsonl.gz",
        "manifest": f"{base}.manifest.json",
        "timestamp": f"{base}.manifest.tsr",
    }


def build_manifest(
    *,
    number: int,
    month: str,
    records: list[dict],
    file_bytes: bytes,
    file_key: str,
    previous_manifest_sha256: str | None,
    actor_cutover: int,
    obo_cutover: int,
    pinned: int,
    classes: dict[str, int],
    created_at: datetime,
    installation_id: str | None = None,
) -> dict:
    return {
        "format": FORMAT,
        "installation_id": installation_id,
        "number": number,
        "month": month,
        "first_id": records[0]["id"],
        "last_id": records[-1]["id"],
        "count": len(records),
        "pinned_count": pinned,
        "classes": classes,
        "first_prev_hash": records[0]["prev_hash"],
        "last_hash": records[-1]["hash"],
        "actor_field_cutover_id": actor_cutover,
        "on_behalf_of_field_cutover_id": obo_cutover,
        "file": {
            "key": file_key,
            "sha256": sha256(file_bytes),
            "size": len(file_bytes),
            "encoding": "gzip",
            "format": "jsonl",
        },
        "previous_manifest_sha256": previous_manifest_sha256,
        "created_at": created_at.isoformat(),
    }


@dataclass
class SegmentCheck:
    ok: bool
    checked: int
    broken_at_id: int | None = None
    error: str | None = None


def verify_records(
    records: Iterable[dict], manifest: dict, expected_prev_hash: str | None = None
) -> SegmentCheck:
    """The inner chain of a segment against its manifest: every hash
    recomputed, ids increasing (a sequence may skip values after a rollback;
    completeness is what the hash links prove), anchors as stated. `expected_prev_hash` (the
    previous segment's last hash, or genesis for the first) ties segments
    together."""
    actor_cutover = manifest["actor_field_cutover_id"]
    obo_cutover = manifest["on_behalf_of_field_cutover_id"]
    prev = manifest["first_prev_hash"]
    if expected_prev_hash is not None and prev != expected_prev_hash:
        return SegmentCheck(False, 0, manifest["first_id"], "Anschluss an das Vorsegment fehlt")
    last_id = manifest["first_id"] - 1
    checked = 0
    last_hash = None
    for record in records:
        if record["id"] <= last_id:
            return SegmentCheck(False, checked, record["id"], "Reihenfolge der Einträge verletzt")
        if record["prev_hash"] != prev:
            return SegmentCheck(False, checked, record["id"], "Hash stimmt nicht")
        # A stub (expired entry) has no content to recompute; its links must
        # still fit, which the next entry's `prev_hash` checks.
        if not is_stub(record) and record["hash"] != record_hash(
            record, prev, actor_cutover, obo_cutover
        ):
            return SegmentCheck(False, checked, record["id"], "Hash stimmt nicht")
        prev = last_hash = record["hash"]
        last_id = record["id"]
        checked += 1
    if (
        checked != manifest["count"]
        or last_hash != manifest["last_hash"]
        or last_id != manifest["last_id"]
    ):
        return SegmentCheck(False, checked, None, "Anzahl oder Endhash weicht vom Manifest ab")
    return SegmentCheck(True, checked)


def first_prev(previous_last_hash: str | None) -> str:
    return previous_last_hash or GENESIS_HASH
