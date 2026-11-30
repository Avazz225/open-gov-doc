"""Small, made-up e-invoices for the tests (ADR 0280): the same invoice in
UBL and in CII (`data/`), a UBL credit note, and a ZUGFeRD/Factur-X PDF built
from the CII one. Names and numbers are invented. The CII file holds a
`{guideline}` placeholder for the profile."""

import io
from pathlib import Path

DATA = Path(__file__).with_name("data")
UBL_INVOICE = (DATA / "xrechnung-ubl.xml").read_text(encoding="utf-8")
CII_INVOICE = (DATA / "xrechnung-cii.xml").read_text(encoding="utf-8")
UBL_CREDIT_NOTE = (DATA / "gutschrift-ubl.xml").read_text(encoding="utf-8")

XRECHNUNG_GUIDELINE = "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"
EN16931_GUIDELINE = "urn:cen.eu:en16931:2017"


def cii(guideline: str = XRECHNUNG_GUIDELINE) -> bytes:
    return CII_INVOICE.replace("{guideline}", guideline).encode()


def zugferd_pdf(xml: bytes | None = None, name: str = "factur-x.xml") -> bytes:
    """A one-page PDF carrying a CII invoice as an embedded file, the way
    ZUGFeRD 2.x/Factur-X does."""
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.add_attachment(name, xml if xml is not None else cii(EN16931_GUIDELINE))
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def plain_pdf() -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()
