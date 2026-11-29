"""Storage quotas on filing areas (P102-S7, ADR 0278): a folder directly
below the root (a teamspace root is one too) with everything beneath. The
usage is every stored version of its documents, trashed ones included -
renditions and archive copies not."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from document_service.models import Document, DocumentVersion

MIN_WARN, MAX_WARN = 50, 99


def level(used: int, limit: int, warn_percent: int) -> int:
    """0 fine, 1 at the warning threshold, 2 full."""
    if limit <= 0 or used >= limit:
        return 2
    return 1 if used * 100 >= limit * warn_percent else 0


def percent(used: int, limit: int) -> float:
    return round(used * 100 / limit, 1) if limit > 0 else 100.0


def format_bytes(value: int) -> str:
    """German, 1024-based: 9,8 GB / 512 MB / 3 KB."""
    for unit, size in (("TB", 1024**4), ("GB", 1024**3), ("MB", 1024**2), ("KB", 1024)):
        if value >= size:
            text = f"{value / size:.1f}".replace(".", ",")
            return f"{text.removesuffix(',0')} {unit}"
    return f"{value} B"


async def usage(session: AsyncSession, folder_ids: list[str]) -> int:
    if not folder_ids:
        return 0
    total = await session.scalar(
        select(func.coalesce(func.sum(DocumentVersion.size_bytes), 0))
        .select_from(DocumentVersion)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(Document.folder_id.in_(folder_ids))
    )
    return int(total or 0)


async def document_bytes(session: AsyncSession, document_id: str) -> int:
    total = await session.scalar(
        select(func.coalesce(func.sum(DocumentVersion.size_bytes), 0)).where(
            DocumentVersion.document_id == document_id
        )
    )
    return int(total or 0)


def full_message(label: str, used: int, limit: int, added: int) -> str:
    """Full, or only too little room left for what is being added."""
    ask = "Bitte Platz schaffen oder die Administration um mehr Speicher bitten."
    if used >= limit:
        return (
            f"Der Bereich „{label}“ ist voll ({format_bytes(used)} von {format_bytes(limit)} "
            f"belegt). {ask}"
        )
    return (
        f"Im Bereich „{label}“ ist nicht genug Platz: {format_bytes(used)} von "
        f"{format_bytes(limit)} belegt, frei sind {format_bytes(limit - used)}, gebraucht werden "
        f"{format_bytes(added)}. {ask}"
    )
