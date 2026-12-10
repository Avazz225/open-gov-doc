from io import BytesIO
from pathlib import Path

import pytest
from docx import Document
from odf.opendocument import OpenDocumentSpreadsheet
from odf.table import Table, TableCell, TableRow
from odf.text import P
from PIL import Image
from pptx import Presentation
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject
from rendering_service.export_pdf import is_tagged_pdf
from rendering_service.renderers import _libreoffice, select_renderers
from rendering_service.renderers._libreoffice import ConversionError
from rendering_service.renderers.docx_text import DocxTextExtractionRenderer
from rendering_service.renderers.ods_text import OdsTextExtractionRenderer
from rendering_service.renderers.pdf_archive import PdfArchiveRenderer
from rendering_service.renderers.pptx_text import PptxTextExtractionRenderer
from rendering_service.renderers.thumbnail import ThumbnailRenderer
from reportlab.pdfgen import canvas


def _real_png(size=(800, 600)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, color=(120, 20, 200)).save(buf, format="PNG")
    return buf.getvalue()


def _real_docx(text: str) -> bytes:
    doc = Document()
    doc.add_paragraph(text)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _real_pptx(title: str) -> bytes:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    slide.shapes.title.text = title
    buf = BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _real_ods(sheet_name: str, cell_text: str) -> bytes:
    doc = OpenDocumentSpreadsheet()
    table = Table(name=sheet_name)
    row = TableRow()
    cell = TableCell()
    cell.addElement(P(text=cell_text))
    row.addElement(cell)
    table.addElement(row)
    doc.spreadsheet.addElement(table)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _real_pdf(pages: int = 2) -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(200, 200))
    for i in range(pages):
        c.drawString(10, 100, f"Seite {i + 1}")
        c.showPage()
    c.save()
    return buf.getvalue()


@pytest.mark.asyncio
async def test_thumbnail_renderer_downsizes_and_supports_image():
    renderer = ThumbnailRenderer()
    assert renderer.supports(content_type="image/png", filename="foo.png")
    assert renderer.supports(content_type=None, filename="foo.PNG")
    assert not renderer.supports(content_type="application/pdf", filename="foo.pdf")

    output = await renderer.render(_real_png(), filename="foto.png", content_type="image/png")
    assert output.target_content_type == "image/png"
    assert output.target_filename == "foto_thumbnail.png"
    thumb = Image.open(BytesIO(output.data))
    assert thumb.width <= 256
    assert thumb.height <= 256


@pytest.mark.asyncio
async def test_docx_text_extraction_renderer():
    renderer = DocxTextExtractionRenderer()
    assert renderer.supports(content_type=None, filename="brief.docx")
    assert not renderer.supports(content_type=None, filename="brief.txt")

    data = _real_docx("Hallo Welt, dies ist ein Test.")
    output = await renderer.render(data, filename="brief.docx", content_type=None)
    assert output.target_filename == "brief.txt"
    assert output.target_content_type == "text/plain; charset=utf-8"
    assert b"Hallo Welt, dies ist ein Test." in output.data


@pytest.mark.asyncio
async def test_pptx_text_extraction_renderer():
    renderer = PptxTextExtractionRenderer()
    assert renderer.supports(content_type=None, filename="folien.pptx")

    data = _real_pptx("Quartalsbericht")
    output = await renderer.render(data, filename="folien.pptx", content_type=None)
    assert output.target_filename == "folien.txt"
    assert b"Quartalsbericht" in output.data
    assert b"Folie 1" in output.data


@pytest.mark.asyncio
async def test_ods_text_extraction_renderer():
    renderer = OdsTextExtractionRenderer()
    assert renderer.supports(content_type=None, filename="tabelle.ods")
    assert renderer.supports(
        content_type="application/vnd.oasis.opendocument.spreadsheet", filename="a"
    )
    assert not renderer.supports(content_type=None, filename="tabelle.xlsx")

    data = _real_ods("Kosten", "Gesamtsumme")
    output = await renderer.render(data, filename="tabelle.ods", content_type=None)
    assert output.target_filename == "tabelle.txt"
    assert output.target_content_type == "text/plain; charset=utf-8"
    assert b"Kosten" in output.data
    assert b"Gesamtsumme" in output.data


@pytest.mark.asyncio
async def test_pdf_archive_renderer_preserves_pages():
    renderer = PdfArchiveRenderer()
    assert renderer.supports(content_type="application/pdf", filename="akte.pdf")

    data = _real_pdf(pages=3)
    output = await renderer.render(data, filename="akte.pdf", content_type="application/pdf")
    assert output.target_filename == "akte_archiv.pdf"
    assert output.target_content_type == "application/pdf"
    reader = PdfReader(BytesIO(output.data))
    assert len(reader.pages) == 3


def _add_struct_tree_root(data: bytes) -> bytes:
    """Test-only helper (no `reportlab`/`pypdf` writer feature produces a
    real tagged PDF short of a full structure tree, same helper as
    `test_export_pdf.py`) - adds a minimal, otherwise-empty `/StructTreeRoot`
    dictionary directly onto the writer's document catalog."""
    writer = PdfWriter(clone_from=PdfReader(BytesIO(data)))
    struct_tree_root = writer._add_object(DictionaryObject())
    writer._root_object[NameObject("/StructTreeRoot")] = struct_tree_root
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.mark.asyncio
async def test_pdf_archive_renderer_preserves_struct_tree_of_tagged_source():
    """PDF/UA tag preservation (post-roadmap phase 33 session 2, ADR 0136) -
    found live during this session's own end-to-end verification: this
    renderer's `_tag_pdf` (an already-PDF passthrough that only marks
    `/Producer`/`/Title` metadata, unrelated to accessibility tagging
    despite the method's name) previously rebuilt the PDF via `PdfWriter()`
    + per-page `add_page()`, which unconditionally dropped an existing
    `/StructTreeRoot` - the actual root cause of what `export_pdf.py`'s own
    ADR 0119 comment had attributed to "pypdf's writer has no structure-
    tree-copying capability at all" in general. Fixed via `clone_from`,
    same technique as `export_pdf.build_document_export`'s own fix."""
    renderer = PdfArchiveRenderer()
    tagged = _add_struct_tree_root(_real_pdf(pages=2))
    assert is_tagged_pdf(tagged) is True

    output = await renderer.render(tagged, filename="akte.pdf", content_type="application/pdf")

    assert is_tagged_pdf(output.data) is True
    reader = PdfReader(BytesIO(output.data))
    assert len(reader.pages) == 2


@pytest.mark.asyncio
async def test_pdf_archive_renderer_converts_raster_image_via_pillow():
    """5.6 (seit P7-S3): Rasterbilder werden direkt ueber Pillow zu PDF
    gerendert, ohne den LibreOffice-Subprozess zu benoetigen."""
    renderer = PdfArchiveRenderer()
    assert renderer.supports(content_type="image/png", filename="foto.png")
    assert renderer.supports(content_type=None, filename="foto.jpg")

    output = await renderer.render(_real_png(), filename="foto.png", content_type="image/png")
    assert output.target_filename == "foto_archiv.pdf"
    assert output.target_content_type == "application/pdf"
    assert output.data.startswith(b"%PDF")
    reader = PdfReader(BytesIO(output.data))
    assert len(reader.pages) == 1


@pytest.mark.asyncio
async def test_pdf_archive_renderer_converts_docx_via_libreoffice():
    """5.6 (seit P7-S3): alle gaengigen Office-/Textformate muessen
    aussonderungsfaehig sein (Nutzervorgabe), nicht nur bereits-PDF-
    Dokumente - Konvertierung ueber LibreOffice headless."""
    renderer = PdfArchiveRenderer()
    assert renderer.supports(content_type=None, filename="brief.docx")

    data = _real_docx("Hallo Aussonderung, dies ist ein Test.")
    output = await renderer.render(data, filename="brief.docx", content_type=None)
    assert output.target_filename == "brief_archiv.pdf"
    assert output.target_content_type == "application/pdf"
    assert output.data.startswith(b"%PDF")


@pytest.mark.asyncio
async def test_pdf_archive_renderer_converts_plain_text_via_libreoffice():
    renderer = PdfArchiveRenderer()
    assert renderer.supports(content_type=None, filename="notiz.txt")

    output = await renderer.render(
        b"Einfacher Text zur Aussonderung.", filename="notiz.txt", content_type="text/plain"
    )
    assert output.data.startswith(b"%PDF")


@pytest.mark.asyncio
async def test_pdf_archive_renderer_raises_when_libreoffice_binary_missing(monkeypatch):
    """LibreOffice ist bemerkenswert nachsichtig beim Parsen (auch nicht
    valide .docx-Bytes werden meist noch als Text importiert) - der
    realistische Fehlerfall ist ein fehlendes Binary, nicht ein
    "unparsbares" Dokument."""
    monkeypatch.setattr(_libreoffice, "_BINARY_CANDIDATES", ("does-not-exist-binary",))
    renderer = PdfArchiveRenderer()
    with pytest.raises(ConversionError):
        await renderer.render(b"beliebiger Inhalt", filename="brief.docx", content_type=None)


# --- E-invoices (P103-S2, ADR 0280) -------------------------------------------------

_EINVOICE_DATA = Path(__file__).resolve().parents[3] / "libs" / "dms-einvoice" / "tests" / "data"


@pytest.mark.asyncio
async def test_pdf_archive_renderer_shows_an_xrechnung_as_a_readable_pdf():
    renderer = PdfArchiveRenderer()
    assert renderer.supports(content_type="text/xml", filename="rechnung.xml")
    xml = (_EINVOICE_DATA / "xrechnung-ubl.xml").read_bytes()
    output = await renderer.render(xml, filename="rechnung.xml", content_type="text/xml")
    assert (
        output.rendition_type == "pdf_archive" and output.target_filename == "rechnung_archiv.pdf"
    )
    reader = PdfReader(BytesIO(output.data))
    text = " ".join(page.extract_text() for page in reader.pages)
    for shown in ("Rechnung RE-2026-0815", "XRechnung 3.0 (UBL)", "Heckenschnitt", "1.433,95"):
        assert shown in text, shown


@pytest.mark.asyncio
async def test_pdf_archive_renderer_leaves_other_xml_alone():
    from rendering_service.renderers import NotApplicable

    renderer = PdfArchiveRenderer()
    with pytest.raises(NotApplicable):
        await renderer.render(
            b"<liste><eintrag/></liste>", filename="liste.xml", content_type="text/xml"
        )


@pytest.mark.asyncio
async def test_einvoice_text_renderer_gives_search_text():
    from rendering_service.renderers import NotApplicable
    from rendering_service.renderers.einvoice_text import EinvoiceTextRenderer

    renderer = EinvoiceTextRenderer()
    xml = (_EINVOICE_DATA / "xrechnung-ubl.xml").read_bytes()
    output = await renderer.render(xml, filename="rechnung.xml", content_type="text/xml")
    assert output.rendition_type == "substitute_text" and output.target_filename == "rechnung.txt"
    text = output.data.decode()
    assert "Grünwerk Garten- und Landschaftsbau GmbH" in text and "05315000-BAU-42" in text
    with pytest.raises(NotApplicable):
        await renderer.render(b"<a/>", filename="a.xml", content_type="text/xml")


def test_xml_files_select_the_pdf_view():
    types = {
        r.rendition_type for r in select_renderers(content_type="application/xml", filename="r.xml")
    }
    assert types == {"pdf_archive", "substitute_text"}


def test_select_renderers_matches_expected_rules():
    # Seit P7-S3 (5.6) deckt PdfArchiveRenderer zusaetzlich Rasterbilder und
    # LibreOffice-konvertierbare Office-/Textformate ab (nicht mehr nur
    # bereits-PDF-Dokumente) - jede dieser Regeln liefert daher zusaetzlich
    # "pdf_archive" neben der jeweiligen formatspezifischen Regel.
    image_renderers = select_renderers(content_type="image/jpeg", filename="a.jpg")
    assert {r.rendition_type for r in image_renderers} == {"thumbnail", "pdf_archive"}

    docx_renderers = select_renderers(content_type=None, filename="a.docx")
    assert {r.rendition_type for r in docx_renderers} == {"substitute_text", "pdf_archive"}

    ods_renderers = select_renderers(content_type=None, filename="a.ods")
    assert {r.rendition_type for r in ods_renderers} == {"substitute_text", "pdf_archive"}

    csv_renderers = select_renderers(content_type="text/csv", filename="a.csv")
    # Since P107-S1 a CSV file's content is its search text too.
    assert {r.rendition_type for r in csv_renderers} == {"substitute_text", "pdf_archive"}


async def test_plain_text_is_its_own_search_text():
    """P107-S1 (ADR 0291): a plain-text upload's content becomes its
    substitute text - UTF-8 with a BOM, Windows-1252, NUL bytes removed."""
    from rendering_service.renderers import select_renderers
    from rendering_service.renderers.plain_text import PlainTextRenderer

    renderer = PlainTextRenderer()
    for content_type, filename in (
        ("text/plain; charset=utf-8", "notiz"),
        ("text/csv", "liste.csv"),
        (None, "protokoll.LOG"),
        ("application/octet-stream", "readme.md"),
        ("text/markdown", "LIESMICH"),
    ):
        assert renderer.supports(content_type=content_type, filename=filename), filename
    assert not renderer.supports(content_type="application/xml", filename="rechnung.xml")
    assert not renderer.supports(content_type="text/html", filename="seite.html")
    # A sniffed text/plain doesn't make a broken PDF a text document.
    assert not renderer.supports(content_type="text/plain", filename="kaputt.pdf")
    assert any(isinstance(r, PlainTextRenderer) for r in select_renderers(
        content_type="text/plain", filename="a.txt"))  # fmt: skip

    utf8 = await renderer.render(
        "﻿Bescheid über Gebühren\x00".encode(), filename="b.txt", content_type="text/plain"
    )
    assert utf8.data.decode("utf-8") == "Bescheid über Gebühren"
    assert utf8.rendition_type == "substitute_text" and utf8.target_filename == "b.txt"
    legacy = await renderer.render(
        "Straße 1".encode("cp1252"), filename="alt.txt", content_type="text/plain"
    )
    assert legacy.data.decode("utf-8") == "Straße 1"


def test_a_retry_picks_the_renderer_for_the_source_format():
    """P107-S1: several renderers share `substitute_text`; a retry with the
    source format known gets the matching one, not the first."""
    from rendering_service.renderers import get_renderer_by_type
    from rendering_service.renderers.docx_text import DocxTextExtractionRenderer
    from rendering_service.renderers.plain_text import PlainTextRenderer

    assert isinstance(
        get_renderer_by_type("substitute_text", content_type="text/plain", filename="a.txt"),
        PlainTextRenderer,
    )
    assert isinstance(get_renderer_by_type("substitute_text"), DocxTextExtractionRenderer)
