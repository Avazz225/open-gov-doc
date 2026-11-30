"""What an invoice offers to attribute mappings (ADR 0280), and how it is
named for people.

`SOURCES` is the catalog object-type-service validates mappings against and
admin-ui offers. Each source has a kind, which decides the attribute types
it may fill:
- `text` fills a string attribute;
- `date` fills a date or a string attribute;
- `amount` fills a decimal or a string attribute.

The keys start with `einvoice.` so they sit beside the embedded-metadata
sources (ADR 0258) in one `metadata_mappings` list."""

from __future__ import annotations

import re

from dms_einvoice.model import Invoice

PREFIX = "einvoice."

# key -> (German label, kind)
SOURCES: dict[str, tuple[str, str]] = {
    "einvoice.number": ("Rechnungsnummer", "text"),
    "einvoice.issue_date": ("Rechnungsdatum", "date"),
    "einvoice.due_date": ("Fälligkeitsdatum", "date"),
    "einvoice.kind": ("Rechnungsart", "text"),
    "einvoice.format": ("Format", "text"),
    "einvoice.currency": ("Währung", "text"),
    "einvoice.seller_name": ("Lieferant", "text"),
    "einvoice.seller_vat_id": ("USt-IdNr. des Lieferanten", "text"),
    "einvoice.buyer_name": ("Rechnungsempfänger", "text"),
    "einvoice.buyer_reference": ("Käuferreferenz (Leitweg-ID)", "text"),
    "einvoice.order_reference": ("Bestellnummer", "text"),
    "einvoice.net_amount": ("Nettobetrag", "amount"),
    "einvoice.tax_amount": ("Steuerbetrag", "amount"),
    "einvoice.gross_amount": ("Bruttobetrag", "amount"),
    "einvoice.payable_amount": ("Zahlbetrag", "amount"),
    "einvoice.iban": ("IBAN", "text"),
    "einvoice.payment_reference": ("Verwendungszweck", "text"),
}

# Attribute types each kind may fill.
TARGET_TYPES: dict[str, frozenset[str]] = {
    "text": frozenset({"string"}),
    "date": frozenset({"date", "string"}),
    "amount": frozenset({"decimal", "string"}),
}

# UNTDID 1001, the codes EN 16931 uses (BT-3).
_KINDS = {
    "380": "Rechnung",
    "381": "Gutschrift",
    "383": "Belastungsanzeige",
    "384": "Korrekturrechnung",
    "386": "Vorauszahlungsrechnung",
    "389": "Gutschriftsverfahren (Selbstfakturierung)",
    "326": "Teilrechnung",
    "875": "Teilschlussrechnung (Bau)",
    "876": "Teilschlussrechnung (Bau)",
    "877": "Schlussrechnung (Bau)",
    "751": "Rechnungsinformation",
    "261": "Selbstfakturierte Gutschrift",
    "262": "Gutschrift (Sammel)",
    "396": "Factoring-Gutschrift",
    "393": "Factoring-Rechnung",
    "395": "Konsignationsrechnung",
}


def kind(invoice: Invoice) -> str:
    """The document kind in German ("Rechnung", "Gutschrift", …)."""
    return _KINDS.get(invoice.type_code or "", "Rechnung")


def format_name(invoice: Invoice) -> str:
    """The format as people know it, e.g. "XRechnung 3.0 (UBL)" or
    "ZUGFeRD/Factur-X EN 16931 (CII, in PDF)"."""
    spec = (invoice.specification or "").lower()
    xrechnung = re.search(r"xrechnung_(\d+(?:\.\d+)*)", spec)
    if xrechnung:
        name = f"XRechnung {xrechnung.group(1)}"
    elif "factur-x.eu:1p0:minimum" in spec:
        name = "ZUGFeRD/Factur-X MINIMUM"
    elif "factur-x.eu:1p0:basicwl" in spec:
        name = "ZUGFeRD/Factur-X BASIC WL"
    elif "factur-x.eu:1p0:basic" in spec or "cii:basic" in spec:
        name = "ZUGFeRD/Factur-X BASIC"
    elif "factur-x.eu:1p0:extended" in spec or ("zugferd.de:2p" in spec and "extended" in spec):
        name = "ZUGFeRD/Factur-X EXTENDED"
    elif "peppol.eu:2017:poacc:billing:3.0" in spec:
        name = "Peppol BIS Billing 3.0"
    elif spec.startswith("urn:cen.eu:en16931:2017"):
        name = "ZUGFeRD/Factur-X EN 16931" if invoice.carrier == "pdf" else "EN 16931"
    else:
        name = "E-Rechnung"
    where = f"{invoice.syntax}, in PDF" if invoice.carrier == "pdf" else invoice.syntax
    return f"{name} ({where})"


def values(invoice: Invoice) -> dict[str, str]:
    """The invoice's values for attribute mappings, empty ones left out."""
    candidates = {
        "einvoice.number": invoice.number,
        "einvoice.issue_date": invoice.issue_date,
        "einvoice.due_date": invoice.due_date,
        "einvoice.kind": kind(invoice),
        "einvoice.format": format_name(invoice),
        "einvoice.currency": invoice.currency,
        "einvoice.seller_name": invoice.seller.name,
        "einvoice.seller_vat_id": invoice.seller.vat_id,
        "einvoice.buyer_name": invoice.buyer.name,
        "einvoice.buyer_reference": invoice.buyer_reference,
        "einvoice.order_reference": invoice.order_reference,
        "einvoice.net_amount": invoice.totals.net,
        "einvoice.tax_amount": invoice.totals.tax,
        "einvoice.gross_amount": invoice.totals.gross,
        "einvoice.payable_amount": invoice.totals.payable,
        "einvoice.iban": invoice.iban,
        "einvoice.payment_reference": invoice.payment_reference,
    }
    return {key: value for key, value in candidates.items() if value}


def summary(invoice: Invoice) -> dict:
    """What the user interface shows about a recognized invoice: the model,
    plus its format and kind in words and the mapping values."""
    return {
        **invoice.to_dict(),
        "format_name": format_name(invoice),
        "kind": kind(invoice),
        "values": values(invoice),
    }
