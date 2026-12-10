"""Tagged PDFs for what OG Doc itself generates (P105-S24, ADR 0286 Decision 6,
EN 301 549 chapter 10).

reportlab, which drew these pages before, can't write a structure tree. The
pages are now written as plain, semantic HTML (headings, paragraphs, tables
with header cells, images with alternative text) and converted by the
LibreOffice that rendering-service already runs, with tagged PDF on. No JVM
(ADR 0236).

`finalize` then sets what LibreOffice leaves to its profile: the document
language (`/Lang`), the title shown in the window, `/MarkInfo`. The result is
checked with `export_pdf.pdf_accessibility_issues`.

Callers fall back to the old reportlab pages when LibreOffice fails, so an
export never breaks over its history sheet; such a page is untagged, as
before."""

from __future__ import annotations

import base64
import html
from datetime import datetime
from io import BytesIO

from pypdf import PdfReader, PdfWriter
from pypdf.generic import BooleanObject, DictionaryObject, NameObject, TextStringObject

from rendering_service.renderers._libreoffice import convert_via_libreoffice

LANG = "de-DE"

_CSS = """
body { font-family: "DejaVu Sans", "Liberation Sans", sans-serif; font-size: 10pt; }
h1 { font-size: 16pt; }
table { border-collapse: collapse; }
th, td { border: 1px solid #808080; padding: 3pt 6pt; text-align: left; }
th { background: #333333; color: #ffffff; }
"""


def html_page(title: str, body: str, *, lang: str = LANG) -> str:
    """A complete HTML document; `body` is already-escaped HTML."""
    return (
        f'<!DOCTYPE html><html lang="{html.escape(lang)}"><head><meta charset="utf-8">'
        f"<title>{html.escape(title)}</title><style>{_CSS}</style></head>"
        f"<body>{body}</body></html>"
    )


def table(caption: str | None, headers: list[str], rows: list[list[str]]) -> str:
    """An HTML table with header cells, escaped."""
    head = "".join(f'<th scope="col">{html.escape(h)}</th>' for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(cell)}</td>" for cell in row) + "</tr>" for row in rows
    )
    cap = f"<caption>{html.escape(caption)}</caption>" if caption else ""
    return f"<table>{cap}<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def finalize(pdf: bytes, *, title: str, lang: str | None = LANG) -> bytes:
    """Language, title and its display, and `/MarkInfo` for a tagged PDF.
    `lang=None` keeps a language the PDF already has (a letter written in
    another language) and sets German only where there is none."""
    reader = PdfReader(BytesIO(pdf))
    writer = PdfWriter(clone_from=reader)
    root = writer._root_object
    if lang is not None or "/Lang" not in root:
        root[NameObject("/Lang")] = TextStringObject(lang or LANG)
    prefs = root.get("/ViewerPreferences")
    prefs = prefs.get_object() if prefs is not None else DictionaryObject()
    prefs[NameObject("/DisplayDocTitle")] = BooleanObject(True)
    root[NameObject("/ViewerPreferences")] = prefs
    if "/StructTreeRoot" in root:
        root[NameObject("/MarkInfo")] = DictionaryObject(
            {NameObject("/Marked"): BooleanObject(True)}
        )
    writer.add_metadata({"/Title": title})
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


async def html_to_tagged_pdf(page_html: str, *, title: str, lang: str = LANG) -> bytes:
    pdf = await convert_via_libreoffice(
        page_html.encode("utf-8"),
        filename="dokument.html",
        infilter="HTML (StarWriter)",
        tagged=True,
        bookmarks=False,
    )
    return finalize(pdf, title=title, lang=lang)


def _when(value: datetime) -> str:
    return value.strftime("%d.%m.%Y %H:%M UTC")


def _signing_strip(signatures: list) -> str:
    """The Zeichnungsleiste section (P109-S4b, ADR 0293 Decision 3)."""
    from rendering_service.export_pdf import (
        SIGNATURE_HEADERS,
        SIGNING_STRIP_HEADING,
        signature_rows,
    )

    return f"<h2>{SIGNING_STRIP_HEADING}</h2>" + table(
        None, SIGNATURE_HEADERS, signature_rows(signatures)
    )


async def history_pdf(document_title: str, entries: list, signatures: list | None = None) -> bytes:
    """The export history sheet (ADR 0107), German and tagged; since P109-S4b
    with the document's Zeichnungsleiste when circulations saw it."""
    title = f"Exportverlauf: {document_title}"
    if entries:
        content = table(
            None,
            ["Zeitpunkt", "Person", "Aktion"],
            [[_when(e.happened_at), e.actor or "–", e.action] for e in entries],
        )
    else:
        content = "<p>Noch kein Export verzeichnet.</p>"
    body = f"<h1>{html.escape(title)}</h1>{content}"
    if signatures:
        body += _signing_strip(signatures)
    return await html_to_tagged_pdf(html_page(title, body), title=title)


async def signing_strip_pdf(document_title: str, signatures: list) -> bytes:
    """The Zeichnungsleiste as a page of its own (P109-S4b) - appended to a
    document's archive copy; PDF/A-1b and tagged like the other sheets."""
    title = f"Zeichnungsleiste: {document_title}"
    from rendering_service.export_pdf import SIGNATURE_HEADERS, signature_rows

    body = f"<h1>{html.escape(title)}</h1>" + table(
        None, SIGNATURE_HEADERS, signature_rows(signatures)
    )
    return await html_to_tagged_pdf(html_page(title, body), title=title)


async def toc_pdf(entries_with_offsets: list[tuple[str, int]]) -> bytes:
    """The folder export's table of contents, German and tagged."""
    title = "Inhaltsverzeichnis"
    rows = [[name, str(page)] for name, page in entries_with_offsets]
    body = f"<h1>{title}</h1>" + table(None, ["Dokument", "Seite"], rows)
    return await html_to_tagged_pdf(html_page(title, body), title=title)


async def report_pdf(title: str, headers: list[str], rows: list[list[str]]) -> bytes:
    """A report as a tagged table (P105-S24; reporting-service's PDF
    reports, ADR 0286)."""
    body = f"<h1>{html.escape(title)}</h1>" + table(None, headers, rows)
    if not rows:
        body += "<p>Keine Einträge.</p>"
    return await html_to_tagged_pdf(html_page(title, body), title=title)


def _png_data_uri(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


async def separator_sheet(qr_png: bytes, barcode_png: bytes) -> bytes:
    """The batch-scan separator sheet (ADR 0281), tagged: the codes are
    figures with alternative text, the label a heading."""
    title = "OG Doc – Trennblatt für Stapelscans"
    body = (
        '<h1 style="text-align:center;font-size:40pt">TRENNBLATT</h1>'
        '<p style="text-align:center;font-size:13pt">OG Doc – Stapelscan</p>'
        f'<p style="text-align:center"><img src="{_png_data_uri(qr_png)}" '
        'alt="QR-Code: Trennblatt" style="width:95mm;height:95mm"></p>'
        f'<p style="text-align:center"><img src="{_png_data_uri(barcode_png)}" '
        'alt="Strichcode: Trennblatt" style="width:120mm;height:22mm"></p>'
        '<p style="text-align:center">Zwischen die Dokumente eines Stapels legen. OG Doc '
        "erkennt das Blatt, trennt dort und entfernt es.</p>"
    )
    return await html_to_tagged_pdf(html_page(title, body), title=title)


def mark_artifact(stamp_canvas) -> None:
    """Marks everything drawn on a reportlab overlay canvas as an artifact
    (page numbers, stamps), so a tagged page stays fully tagged-or-artifact
    (PDF/UA 7.1). Call after drawing, before `save()`."""
    stamp_canvas._code.insert(0, "/Artifact BMC")
    stamp_canvas._code.append("EMC")
