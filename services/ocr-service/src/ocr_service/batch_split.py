"""Batch scanning: one uploaded scan split into its documents (P103-S2b,
ADR 0281, building on ADR 0209's scoping).

Only when the uploader asked for it (`batch_split` on `POST /documents`, in
the `document.created` event); an ordinary multi-page document is never
split. What separates:

- **A separator sheet:** a page carrying OG Doc's separator code (QR or Code
  128, `SEPARATOR_TEXTS`), printed from rendering-service. Always a boundary,
  and always removed.
- **Blank pages,** by the mode chosen for the batch:
  - `simplex`: a blank page is a boundary;
  - `duplex`: a blank *sheet* (both sides of a page pair) is a boundary, a
    blank back side is only removed;
  - `separator`: blank pages never separate, they are only removed.

  Blank pages never end up in a part.

A page counts as blank when it has no text layer and no writing: the page
is rendered at `ANALYSIS_DPI`, its margins cropped (`_MARGIN`, so punch holes
and a page number in the footer don't count), and the rest cut into small
blocks. A block is written on when at least `_BLOCK_INK` of its pixels are
dark; isolated scanner specks never get there, a single word fills several
blocks. At most `_MAX_INKED_BLOCKS` written blocks (a hair, a speck of dust)
still count as blank. A median filter was tried first and dropped: it erased
thin print along with the specks, so a page saying only "Seite 2" counted as
blank and would have been lost.

Each part becomes a new PDF document in the same folder, created on behalf
of the uploader, derived from the scan (`derivation_type="batch_split"`);
the scan then goes to the trash. A scan with nothing to split stays as it
is. Its own OCR is skipped; the parts get theirs from their own
`document.created`."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import fitz  # PyMuPDF
import httpx
import zxingcpp
from PIL import Image

logger = logging.getLogger(__name__)

MODES = frozenset({"simplex", "duplex", "separator"})
# What the separator sheet encodes (rendering-service prints both codes).
SEPARATOR_TEXTS = frozenset({"OGDOC:TRENNBLATT", "OGDOC-TRENNBLATT"})
ANALYSIS_DPI = 100
_MARGIN = 0.08
_DARK = 140
_BLOCK = 16  # pixels at ANALYSIS_DPI, about 4 mm
_BLOCK_INK = 0.04
_MAX_INKED_BLOCKS = 1
MAX_PAGES = 2000


@dataclass
class PageInfo:
    number: int  # 1-based
    blank: bool = False
    separator: bool = False


@dataclass
class Plan:
    """What a scan splits into: page numbers per part, and what was removed."""

    parts: list[list[int]] = field(default_factory=list)
    separators: list[int] = field(default_factory=list)
    blank_pages: list[int] = field(default_factory=list)


def inked_blocks(image: Image.Image) -> int:
    """How many blocks of the page's inner area carry writing."""
    width, height = image.size
    box = (
        int(width * _MARGIN),
        int(height * _MARGIN),
        int(width * (1 - _MARGIN)),
        int(height * (1 - _MARGIN)),
    )
    inner = image.crop(box)
    # Dark pixels become 255, the rest 0; reducing by the block size then
    # leaves each block's share of dark pixels (0-255).
    mask = inner.point(lambda value: 255 if value < _DARK else 0)
    blocks_wide = max(1, mask.size[0] // _BLOCK)
    blocks_high = max(1, mask.size[1] // _BLOCK)
    mask = mask.crop((0, 0, blocks_wide * _BLOCK, blocks_high * _BLOCK)).reduce(_BLOCK)
    threshold = int(255 * _BLOCK_INK)
    return sum(count for level, count in enumerate(mask.histogram()) if level >= threshold)


def analyze_page(page: fitz.Page) -> PageInfo:
    pixmap = page.get_pixmap(dpi=ANALYSIS_DPI, colorspace=fitz.csGRAY)
    image = Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples)
    info = PageInfo(number=page.number + 1)
    try:
        info.separator = any(r.text in SEPARATOR_TEXTS for r in zxingcpp.read_barcodes(image))
    except Exception:  # noqa: BLE001 - an unreadable code is no separator
        logger.warning("barcode reading failed on page %s", info.number, exc_info=True)
    if not info.separator:
        has_text = bool(page.get_text("text").strip())
        info.blank = not has_text and inked_blocks(image) <= _MAX_INKED_BLOCKS
    return info


def open_scan(data: bytes) -> fitz.Document:
    """The scan as a PDF document: a PDF as it is, a (multi-page) TIFF or
    other image converted."""
    doc = fitz.open(stream=data)
    if not doc.is_pdf:
        doc = fitz.open("pdf", doc.convert_to_pdf())
    return doc


def plan(pages: list[PageInfo], mode: str) -> Plan:
    """Groups pages into parts (pure; see the module docstring)."""
    if mode not in MODES:
        raise ValueError(f"unbekannter Trennmodus {mode!r}")
    result = Plan()
    current: list[int] = []

    def close() -> None:
        nonlocal current
        if current:
            result.parts.append(current)
        current = []

    by_number = {p.number: p for p in pages}
    for page in pages:
        if page.separator:
            result.separators.append(page.number)
            close()
            continue
        if not page.blank:
            current.append(page.number)
            continue
        result.blank_pages.append(page.number)
        if mode == "simplex":
            close()
        elif mode == "duplex":
            # A sheet is pages (1,2), (3,4), …: its back side decides with it.
            # (A separator sheet's front has closed the part already.)
            if page.number % 2 == 0:
                front = by_number.get(page.number - 1)
                if front is not None and front.blank:
                    close()
    close()
    return result


def _transient(exc: Exception) -> bool:
    """A connection problem or a 5xx from document-service: worth another try."""
    if isinstance(exc, httpx.TransportError):
        return True
    return isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code >= 500


def build_part(source: fitz.Document, pages: list[int]) -> bytes:
    part = fitz.open()
    for number in pages:
        part.insert_pdf(source, from_page=number - 1, to_page=number - 1)
    return part.tobytes(garbage=3, deflate=True)


def ranges(pages: list[int]) -> str:
    """Page numbers as text: [1, 2, 3, 5] -> "1–3, 5"."""
    spans: list[str] = []
    start = previous = None
    for number in pages:
        if start is None:
            start = previous = number
        elif number == previous + 1:
            previous = number
        else:
            spans.append(f"{start}–{previous}" if start != previous else str(start))
            start = previous = number
    if start is not None:
        spans.append(f"{start}–{previous}" if start != previous else str(start))
    return ", ".join(spans)


# --- the run ---------------------------------------------------------------------


async def process(
    document_id: str,
    *,
    mode: str,
    actor: str,
    session_factory,
    document_client,
    publish_event,
) -> None:
    """Splits one scan; records the outcome in `batch_split`. Runs at most
    once per document (a redelivered event finds the record)."""
    import asyncio

    from ocr_service import repository
    from ocr_service.document_client import DocumentNotFoundError

    async with session_factory() as session:
        if await repository.get_batch_split(session, document_id) is not None:
            return
        await repository.start_batch_split(session, document_id, mode=mode, created_by=actor)
        await session.commit()

    async def finish(**values) -> None:
        async with session_factory() as session:
            record = await repository.finish_batch_split(session, document_id, **values)
            await session.commit()
        await publish_event(
            "ocr.batch_split.completed",
            document_id,
            {
                "status": record.status,
                "parts": [p["document_id"] for p in record.parts],
                "created_by": actor,
            },
        )

    try:
        metadata = await document_client.get_version(document_id, 1)
        document = await document_client.get_document(document_id)
        data = await document_client.download_content(document_id, 1)
        source = await asyncio.to_thread(open_scan, data)
        if source.page_count > MAX_PAGES:
            raise ValueError(f"Mehr als {MAX_PAGES} Seiten - bitte in kleineren Stapeln scannen")
        pages = await asyncio.to_thread(lambda: [analyze_page(p) for p in source])
        result = plan(pages, mode)
    except DocumentNotFoundError:
        await finish(status="failed", error="Dokument nicht mehr vorhanden")
        return
    except Exception as exc:
        if _transient(exc):
            # document-service unreachable or failing for now: forget the
            # attempt and let the event come again (NATS redelivers with a
            # growing delay), instead of recording a lasting failure.
            async with session_factory() as session:
                await repository.delete_batch_split(session, document_id)
                await session.commit()
            raise
        # Anything else (an unreadable file, too many pages) is recorded; the
        # scan stays as it is.
        logger.exception("batch split of %s failed", document_id)
        await finish(status="failed", error=str(exc)[:1000])
        return

    common = {
        "page_count": len(pages),
        "separators": result.separators,
        "blank_pages": result.blank_pages,
    }
    if len(result.parts) <= 1:
        # One document (or nothing readable): the scan stays as uploaded.
        await finish(status="unchanged", parts=[], disposition="kept", **common)
        return

    title = document["title"]
    stem = (metadata.filename.rsplit(".", 1)[0] or "scan")[:200]
    parts: list[dict] = []
    try:
        for index, numbers in enumerate(result.parts, start=1):
            content = await asyncio.to_thread(build_part, source, numbers)
            created = await document_client.create_document(
                data=content,
                filename=f"{stem}-teil-{index}.pdf",
                title=f"{title} – Teil {index}",
                folder_id=document.get("folder_id"),
                derived_from_document_id=document_id,
                derived_from_version_number=1,
                derivation_type="batch_split",
                on_behalf_of=actor,
            )
            parts.append(
                {"document_id": created["id"], "title": created["title"], "pages": numbers}
            )
    except Exception as exc:  # noqa: BLE001 - the parts made so far stay; the scan too
        logger.exception("creating the parts of %s failed", document_id)
        await finish(
            status="failed", parts=parts, disposition="kept", error=str(exc)[:1000], **common
        )
        return

    try:
        trashed = await document_client.trash_document(document_id, on_behalf_of=actor)
        disposition = trashed.get("status", "trashed")  # or "pending_approval" (four-eyes)
    except Exception:  # noqa: BLE001 - the split stands; the scan just stays visible
        logger.exception("trashing batch scan %s failed", document_id)
        disposition = "kept"
    await finish(status="done", parts=parts, disposition=disposition, **common)
