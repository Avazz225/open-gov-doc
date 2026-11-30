"""E-invoices in OG Doc (ADR 0280): recognize and read XRechnung (UBL and CII)
and ZUGFeRD/Factur-X, offer their values to attribute mappings, and show
them to people (search text, a readable page)."""

from dms_einvoice.fields import PREFIX, SOURCES, TARGET_TYPES, format_name, kind, summary, values
from dms_einvoice.model import Invoice
from dms_einvoice.reader import is_xml, read, read_pdf, read_xml
from dms_einvoice.view import to_html, to_text

__all__ = [
    "PREFIX",
    "SOURCES",
    "TARGET_TYPES",
    "Invoice",
    "format_name",
    "is_xml",
    "kind",
    "read",
    "read_pdf",
    "read_xml",
    "summary",
    "to_html",
    "to_text",
    "values",
]
