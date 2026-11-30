"""The reconciliation report (ADR 0283 Decision 4): what was found, what was
loaded, skipped or failed, per run and per folder, with source and target
checksums per version. JSON for tools, CSV (semicolon, UTF-8 with BOM) for a
spreadsheet."""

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
    "error",
]


def _matches(row: ImportItem) -> bool | None:
    if row.kind != "document" or not row.target_checksums:
        return None
    return row.target_checksums == row.source_checksums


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
    for row in rows:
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
                "error": row.error,
            }
        )
    return {
        "run": {
            "id": run.id,
            "name": run.name,
            "mode": run.mode,
            "state": run.state,
            "source_system": run.source_system,
            "target_folder_id": run.target_folder_id,
            "created_by": run.created_by,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        },
        "summary": {
            **(run.counts or {}),
            "checksum_mismatches": sum(1 for i in items if i["checksums_match"] is False),
            "unlisted_files": len(run.unlisted_files or []),
        },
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
                item["error"] or "",
            ]
        )
    return buffer.getvalue()
