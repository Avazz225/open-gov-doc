"""Provenance of imported records (P105-S2, ADR 0283).

An import from a legacy system keeps where a record came from beside the
record, never over it: `created_at`/`created_by` stay the time and actor of
the import, and the legacy system's own values go into `provenance` on the
document and on each version.

Only import-service may write it. Anyone else sending the field gets `403`,
so provenance can't be forged through an ordinary upload."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi import HTTPException

# The principals whose uploads may carry provenance.
PROVENANCE_PRINCIPALS = frozenset({"import-service"})

# Keys the record keeps; anything else belongs into `extra`.
_TEXT_KEYS = ("system", "source_id", "path", "created_by", "comment", "run_id")
_DATE_KEYS = ("created_at", "modified_at")
# Flags: `test` marks a record of an import test run (P105-S3), which keeps
# no retention and may be discarded by that run without a trace.
_FLAG_KEYS = ("test",)
_MAX_BYTES = 8192


def parse(raw: str | None, principal: str, *, field: str = "provenance") -> dict | None:
    """The validated provenance object, or `None` when none was sent.

    `403` for a principal other than import-service, `422` for anything
    that isn't a JSON object of the known keys, dates that aren't ISO 8601,
    or more than 8 KB."""
    if raw is None or raw == "":
        return None
    if principal not in PROVENANCE_PRINCIPALS:
        raise HTTPException(status_code=403, detail=f"{field} darf nur der Import setzen")
    if len(raw.encode("utf-8")) > _MAX_BYTES:
        raise HTTPException(status_code=422, detail=f"{field} ist größer als 8 KB")
    try:
        value = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"{field} ist kein JSON") from exc
    if not isinstance(value, dict):
        raise HTTPException(status_code=422, detail=f"{field} muss ein JSON-Objekt sein")
    unknown = set(value) - {*_TEXT_KEYS, *_DATE_KEYS, *_FLAG_KEYS, "extra"}
    if unknown:
        raise HTTPException(status_code=422, detail=f"{field}: unbekannte Felder {sorted(unknown)}")
    result: dict = {}
    for key in _TEXT_KEYS:
        if value.get(key) is not None:
            if not isinstance(value[key], str):
                raise HTTPException(status_code=422, detail=f"{field}.{key} muss Text sein")
            result[key] = value[key][:1024]
    for key in _DATE_KEYS:
        if value.get(key) is not None:
            try:
                result[key] = datetime.fromisoformat(str(value[key])).isoformat()
            except ValueError as exc:
                raise HTTPException(
                    status_code=422, detail=f"{field}.{key} ist kein ISO-Datum"
                ) from exc
    for key in _FLAG_KEYS:
        if value.get(key) is not None:
            if not isinstance(value[key], bool):
                raise HTTPException(status_code=422, detail=f"{field}.{key} muss true/false sein")
            if value[key]:
                result[key] = True
    if value.get("extra") is not None:
        if not isinstance(value["extra"], dict):
            raise HTTPException(status_code=422, detail=f"{field}.extra muss ein Objekt sein")
        result["extra"] = value["extra"]
    return result or None


def original_date(value: dict | None) -> datetime | None:
    """The date retention counts from for an imported record (P105-S3): the
    legacy system's creation date, else its modification date (a file
    share knows only that). Naive dates are taken as UTC."""
    if not value:
        return None
    for key in ("created_at", "modified_at"):
        if value.get(key):
            try:
                parsed = datetime.fromisoformat(str(value[key]))
            except ValueError:
                continue
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


def is_test(value: dict | None) -> bool:
    return bool(value and value.get("test"))
