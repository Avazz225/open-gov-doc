"""Paper items in xdomea (P108-S6b, ADR 0292 Decision 3).

A document carries its own medium (`electronic`, `paper`, `hybrid`). A file's
medium is derived from the documents below it - the same rule as
document-service's `file_medium`: `paper` when they are all paper items,
`electronic` when none has paper (an empty file too), otherwise `hybrid` (a
hybrid item carries content, so a file of hybrid items is hybrid).

xdomea knows `Standort` only on an Akte: OG Doc keeps a location per paper
item, so the Akte's `Standort` names the distinct locations of the paper
items below it, in the order they first appear.
"""

from __future__ import annotations

from collections.abc import Iterable

from dms_xdomea.messages import Sgo

STANDORT_SEPARATOR = "; "


def file_medium(media: Iterable[str | None]) -> str:
    seen = {m or "electronic" for m in media}
    if not seen & {"paper", "hybrid"}:
        return "electronic"
    if seen == {"paper"}:
        return "paper"
    return "hybrid"


def documents_below(record: Sgo) -> list[Sgo]:
    return [r for r in record.walk() if r.kind == "Dokument" and r is not record]


def apply_media(record: Sgo, locations: dict[str, str | None]) -> None:
    """Sets `medium` on every container below and including `record` from
    its documents, and the Akte's `Standort` from the paper items'
    locations (`locations`: document record uuid → location label)."""
    for container in [r for r in record.walk() if r.kind != "Dokument"]:
        container.medium = file_medium(d.medium for d in documents_below(container))
    if record.kind == "Akte":
        names = [
            locations[d.uuid]
            for d in documents_below(record)
            if d.medium in ("paper", "hybrid") and locations.get(d.uuid)
        ]
        record.standort = STANDORT_SEPARATOR.join(dict.fromkeys(names)) or None


def split_standort(text: str | None) -> list[str]:
    """The locations named in an Akte's `Standort` (import side)."""
    if not text:
        return []
    return [part.strip() for part in text.split(STANDORT_SEPARATOR.strip()) if part.strip()]
