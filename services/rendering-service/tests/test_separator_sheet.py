"""The batch-scanning separator sheet (P103-S2b, ADR 0281)."""

from io import BytesIO

from pypdf import PdfReader
from rendering_service.separator_sheet import SEPARATOR_TEXT, separator_sheet_pdf


def test_one_a4_page_with_its_codes_and_a_clear_label():
    reader = PdfReader(BytesIO(separator_sheet_pdf()))
    assert len(reader.pages) == 1
    page = reader.pages[0]
    assert round(float(page.mediabox.width)) == 595 and round(float(page.mediabox.height)) == 842
    text = page.extract_text()
    assert "TRENNBLATT" in text and "Stapelscan" in text
    assert list(page.images)  # the QR code (the Code 128 is drawn as bars)
    assert SEPARATOR_TEXT == "OGDOC:TRENNBLATT"  # what ocr-service looks for
