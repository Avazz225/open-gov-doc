"""Annotations in a PDF export (P102-S3, ADR 0275 Decision 6).

document-service hands over the annotations the exporting user may see; they
are written as native PDF annotations - highlight, rectangle, text note, each
with author, date and text, replies as a reply chain (`/IRT`). Every PDF reader
shows them and can remove them; the page content stays unchanged.

Geometry: percent of the page image (`get_pixmap` of the page as displayed,
rotation included), the reference system of redaction and the OCR overlay.
PyMuPDF wants annotation rectangles in unrotated page space, hence the
derotation matrix.
"""

from datetime import datetime

import fitz  # PyMuPDF

COLORS = {
    "yellow": (1.0, 0.86, 0.2),
    "green": (0.45, 0.85, 0.45),
    "blue": (0.45, 0.7, 1.0),
    "pink": (1.0, 0.55, 0.75),
    "orange": (1.0, 0.65, 0.3),
}
DEFAULT_COLOR = "yellow"


def _pdf_date(iso: str | None) -> str:
    try:
        moment = datetime.fromisoformat(iso) if iso else None
    except ValueError:
        moment = None
    return fitz.get_pdf_str(moment.strftime("D:%Y%m%d%H%M%SZ")) if moment else ""


def _rect(page: fitz.Page, rect: dict) -> fitz.Rect:
    width, height = page.rect.width, page.rect.height
    shown = fitz.Rect(
        rect["x"] / 100 * width,
        rect["y"] / 100 * height,
        (rect["x"] + rect["w"]) / 100 * width,
        (rect["y"] + rect["h"]) / 100 * height,
    )
    return (shown * page.derotation_matrix).normalize()


def _margin_point(page: fitz.Page, rect: dict) -> fitz.Point:
    """The right page margin at the annotation's height (as displayed): where
    a reply's icon goes, so it doesn't cover the marked text."""
    shown = fitz.Point(page.rect.width - 22, rect["y"] / 100 * page.rect.height)
    return shown * page.derotation_matrix


def _set_info(annot: fitz.Annot, author: str, body: str, created_at: str | None) -> None:
    date = _pdf_date(created_at)
    info = {"title": author or "", "content": body or ""}
    if date:
        info["creationDate"] = date
        info["modDate"] = date
    annot.set_info(info)


def add_annotations(pdf: bytes, annotations: list[dict]) -> bytes:
    """`annotations`: `page` (1-based), `kind` (`highlight` | `area` | `note`),
    `rects`, `body`, `color`, `author`, `created_at`, `resolved`, `replies`
    (`author`, `body`, `created_at`). Pages beyond the document are skipped."""
    if not annotations:
        return pdf
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        for entry in annotations:
            number = int(entry.get("page") or 1)
            rects = entry.get("rects") or []
            if not 1 <= number <= doc.page_count or not rects:
                continue
            page = doc[number - 1]
            color = COLORS.get(entry.get("color") or DEFAULT_COLOR, COLORS[DEFAULT_COLOR])
            body = entry.get("body") or ""
            if entry.get("resolved"):
                body = f"{body}\n(erledigt)" if body else "(erledigt)"
            kind = entry.get("kind")
            boxes = [_rect(page, r) for r in rects]
            if kind == "highlight":
                annot = page.add_highlight_annot(quads=[b.quad for b in boxes])
                annot.set_colors(stroke=color)
            elif kind == "area":
                annot = page.add_rect_annot(boxes[0])
                annot.set_colors(stroke=color)
                annot.set_border(width=1.5)
            else:
                annot = page.add_text_annot(boxes[0].tl, body or " ", icon="Note")
                annot.set_colors(stroke=color)
            _set_info(annot, entry.get("author") or "", body, entry.get("created_at"))
            annot.update()
            # Replies: text notes in the margin beside it, pointing at the
            # annotation they answer (`/IRT`) - readers show them as a thread.
            for reply in entry.get("replies") or []:
                text = reply.get("body") or ""
                answer = page.add_text_annot(
                    _margin_point(page, rects[0]), text or " ", icon="Comment"
                )
                _set_info(answer, reply.get("author") or "", text, reply.get("created_at"))
                answer.set_irt_xref(annot.xref)
                answer.update()
        return doc.tobytes(garbage=0, deflate=True)
