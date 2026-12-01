"""The reconciliation report (ADR 0283 Decision 4): what was found, what was
loaded, skipped or failed, per run and per folder, with source and target
checksums per version. Since P105-S3 also what the mapping left open
(principals, types, attributes), the rights granted, retention that ran out
in the legacy system, a delta run's outcome and the throughput. JSON for
tools, CSV (semicolon, UTF-8 with BOM) for a spreadsheet."""

from __future__ import annotations

import csv
import io

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from import_service.models import ImportItem, ImportRun

CSV_COLUMNS = [
    "kind",
    "source_id",
    "path",
    "state",
    "target_id",
    "versions_source",
    "versions_target",
    "bytes",
    "checksums_match",
    "source_sha256",
    "target_sha256",
    "rights",
    "notes",
    "error",
]


def _matches(row: ImportItem) -> bool | None:
    if row.kind != "document" or not row.target_checksums:
        return None
    recorded = (row.details or {}).get("checksums_match")
    if recorded is not None:
        return bool(recorded)
    return row.target_checksums == row.source_checksums


def _count(bucket: dict, key: str) -> None:
    bucket[key] = bucket.get(key, 0) + 1


def _rights_text(entries: list[dict]) -> str:
    """`alice → Lesen`, `Bauamt → Bearbeiten (Freigabe offen)`, `bob: nicht
    zugeordnet` - one per legacy right."""
    parts = []
    for entry in entries:
        who = f"{entry.get('principal')} ({entry.get('right')})"
        status = entry.get("status")
        if status == "created":
            parts.append(f"{who} → {entry.get('role')}")
        elif status == "existing":
            parts.append(f"{who} → {entry.get('role')} (bestand schon)")
        elif status == "pending_approval":
            parts.append(f"{who} → {entry.get('role')} (Freigabe offen)")
        elif status == "planned":
            parts.append(f"{who} → {entry.get('role')} (geplant)")
        else:
            parts.append(f"{who}: {entry.get('reason') or status}")
    return "; ".join(parts)


def _notes_text(details: dict) -> str:
    notes = []
    if details.get("delta"):
        notes.append(
            {"new": "neu", "unchanged": "unverändert", "updated": "neue Versionen"}.get(
                details["delta"], details["delta"]
            )
        )
    if details.get("retention_expired"):
        notes.append("Aufbewahrung im Altsystem abgelaufen")
    if details.get("unknown_type"):
        notes.append(f"Typ {details['unknown_type']!r} unbekannt")
    if details.get("unknown_attributes"):
        notes.append(f"Felder ohne Attribut: {', '.join(details['unknown_attributes'])}")
    if details.get("note"):
        notes.append(details["note"])
    return "; ".join(notes)


async def build(session: AsyncSession, run: ImportRun) -> dict:
    rows = (
        (
            await session.execute(
                select(ImportItem).where(ImportItem.run_id == run.id).order_by(ImportItem.position)
            )
        )
        .scalars()
        .all()
    )
    folders: dict[str, dict] = {}
    items = []
    unmapped_principals: dict[str, int] = {}
    unknown_rights: dict[str, int] = {}
    unknown_types: dict[str, int] = {}
    unknown_attributes: dict[str, int] = {}
    delta: dict[str, int] = {}
    for row in rows:
        details = row.details or {}
        for entry in row.rights_result or []:
            if entry.get("status") == "unmapped":
                reason = entry.get("reason") or ""
                if reason == "Recht unbekannt":
                    _count(unknown_rights, entry.get("right") or "")
                else:
                    _count(unmapped_principals, f"{entry.get('principal')}: {reason}")
        if details.get("unknown_type"):
            _count(unknown_types, details["unknown_type"])
        for name in details.get("unknown_attributes") or []:
            _count(unknown_attributes, name)
        if details.get("delta"):
            _count(delta, details["delta"])
        folder = row.path if row.kind == "folder" else row.path.rpartition("/")[0]
        bucket = folders.setdefault(
            folder or "/", {"folder": folder or "/", "documents": 0, "states": {}, "bytes": 0}
        )
        if row.kind == "document":
            bucket["documents"] += 1
            bucket["bytes"] += row.size_bytes
            bucket["states"][row.state] = bucket["states"].get(row.state, 0) + 1
        items.append(
            {
                "kind": row.kind,
                "source_id": row.source_id,
                "path": row.path,
                "state": row.state,
                "target_id": row.target_id,
                "versions_source": row.versions_total,
                "versions_target": row.versions_loaded,
                "bytes": row.size_bytes,
                "checksums_match": _matches(row),
                "source_sha256": row.source_checksums,
                "target_sha256": row.target_checksums,
                "rights": row.rights_result or [],
                "details": details,
                "error": row.error,
            }
        )
    duration = None
    if run.started_at and run.finished_at:
        duration = (run.finished_at - run.started_at).total_seconds()
    loaded = (run.counts or {}).get("documents", {}).get("loaded", 0)
    return {
        "run": {
            "id": run.id,
            "name": run.name,
            "mode": run.mode,
            "state": run.state,
            "source_system": run.source_system,
            "target_folder_id": run.target_folder_id,
            "test_folder_id": run.test_folder_id,
            "delta_of": run.delta_of,
            "mapping_id": run.mapping_id,
            "approved_by": (run.notes or {}).get("approved_by"),
            "created_by": run.created_by,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        },
        "summary": {
            **(run.counts or {}),
            "checksum_mismatches": sum(1 for i in items if i["checksums_match"] is False),
            "unlisted_files": len(run.unlisted_files or []),
            "duration_seconds": round(duration, 1) if duration is not None else None,
            "documents_per_minute": (
                round(loaded / duration * 60, 1) if duration and loaded else None
            ),
            "delta": delta,
            "removed_in_source": (run.notes or {}).get("removed_in_source_count", 0),
        },
        "unmapped": {
            "principals": unmapped_principals,
            "rights": unknown_rights,
            "types": unknown_types,
            "attributes": unknown_attributes,
        },
        "removed_in_source": (run.notes or {}).get("removed_in_source", []),
        # P105-S4: one entry per xdomea package (version, message, valid).
        "packages": (run.notes or {}).get("xdomea", []),
        "folders": [b for b in folders.values() if b["documents"]],
        "unlisted_files": run.unlisted_files or [],
        "items": items,
    }


def to_csv(report: dict) -> str:
    buffer = io.StringIO()
    buffer.write("﻿")
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for item in report["items"]:
        match = item["checksums_match"]
        writer.writerow(
            [
                item["kind"],
                item["source_id"],
                item["path"],
                item["state"],
                item["target_id"] or "",
                item["versions_source"],
                item["versions_target"],
                item["bytes"],
                "" if match is None else ("ja" if match else "nein"),
                " ".join(item["source_sha256"]),
                " ".join(item["target_sha256"]),
                _rights_text(item["rights"]),
                _notes_text(item["details"]),
                item["error"] or "",
            ]
        )
    return buffer.getvalue()
