"""The batch-scanning separator sheet (P103-S2b, ADR 0281): one A4 page to
print and put between the documents of a scan batch. ocr-service recognizes
it by its codes and removes it.

- **Codes:** a large QR code and a Code 128, both encoding `SEPARATOR_TEXT`
  (two codes, so one damaged or badly fed sheet still separates).
- **Text:** a clear „TRENNBLATT" for people, and where it goes.
- **One sheet for everything:** it only separates (user decision); the same
  sheet can be copied and reused."""

from __future__ import annotations

import io

import qrcode
from reportlab.graphics.barcode import code128
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

SEPARATOR_TEXT = "OGDOC:TRENNBLATT"
# Code 128 can't carry ":" in its most compact set as cleanly; ocr-service
# accepts both spellings.
SEPARATOR_TEXT_LINEAR = "OGDOC-TRENNBLATT"


def separator_sheet_pdf() -> bytes:
    width, height = A4
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setTitle("OG Doc – Trennblatt für Stapelscans")
    pdf.setAuthor("OG Doc")

    pdf.setFont("Helvetica-Bold", 44)
    pdf.drawCentredString(width / 2, height - 45 * mm, "TRENNBLATT")
    pdf.setFont("Helvetica", 13)
    pdf.drawCentredString(width / 2, height - 57 * mm, "OG Doc – Stapelscan")

    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=2)
    qr.add_data(SEPARATOR_TEXT)
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white").get_image()
    image_buffer = io.BytesIO()
    image.save(image_buffer, format="PNG")
    image_buffer.seek(0)
    size = 95 * mm
    pdf.drawImage(
        ImageReader(image_buffer), (width - size) / 2, height / 2 - size / 2 + 10 * mm, size, size
    )

    barcode = code128.Code128(SEPARATOR_TEXT_LINEAR, barHeight=18 * mm, barWidth=0.5 * mm)
    barcode.drawOn(pdf, (width - barcode.width) / 2, 62 * mm)

    pdf.setFont("Helvetica", 11)
    lines = [
        "Zwischen die Dokumente eines Stapels legen. Beim Hochladen mit",
        "„Stapelscan in einzelne Dokumente trennen“ beginnt nach diesem Blatt ein neues Dokument.",
        "Das Blatt selbst wird entfernt und kann wiederverwendet oder kopiert werden.",
    ]
    for index, line in enumerate(lines):
        pdf.drawCentredString(width / 2, 45 * mm - index * 6 * mm, line)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()
