"""dms-einvoice (ADR 0280): recognizing and reading XRechnung (UBL, CII) and
ZUGFeRD/Factur-X, the mapping values, the search text and the readable page."""

import importlib.util
import sys
from pathlib import Path

import pytest
from dms_einvoice import (
    SOURCES,
    TARGET_TYPES,
    format_name,
    kind,
    read,
    summary,
    to_html,
    to_text,
    values,
)

# `--import-mode=importlib`: the samples beside this file are loaded by path.
_spec = importlib.util.spec_from_file_location(
    "einvoice_samples", Path(__file__).with_name("samples.py")
)
samples = importlib.util.module_from_spec(_spec)
sys.modules["einvoice_samples"] = samples
_spec.loader.exec_module(samples)

EXPECTED = {
    "einvoice.number": "RE-2026-0815",
    "einvoice.issue_date": "2026-11-20",
    "einvoice.due_date": "2026-12-20",
    "einvoice.kind": "Rechnung",
    "einvoice.currency": "EUR",
    "einvoice.seller_name": "Grünwerk Garten- und Landschaftsbau GmbH",
    "einvoice.seller_vat_id": "DE811223344",
    "einvoice.buyer_name": "Stadt Musterstadt, Grünflächenamt",
    "einvoice.buyer_reference": "05315000-BAU-42",
    "einvoice.order_reference": "BEST-7781",
    "einvoice.net_amount": "1205.00",
    "einvoice.tax_amount": "228.95",
    "einvoice.gross_amount": "1433.95",
    "einvoice.payable_amount": "1433.95",
    "einvoice.iban": "DE02120300000000202051",
    "einvoice.payment_reference": "RE-2026-0815",
}


@pytest.mark.parametrize(
    ("data", "content_type", "syntax", "format_label"),
    [
        (samples.UBL_INVOICE.encode(), "text/xml", "UBL", "XRechnung 3.0 (UBL)"),
        (samples.cii(), "application/xml", "CII", "XRechnung 3.0 (CII)"),
    ],
)
def test_both_syntaxes_give_the_same_values(data, content_type, syntax, format_label):
    invoice = read(data, content_type)
    assert invoice is not None and invoice.syntax == syntax and invoice.carrier == "xml"
    got = values(invoice)
    assert got.pop("einvoice.format") == format_label
    assert got == EXPECTED

    # The details beyond the mapping values agree too.
    assert [(line.name, line.quantity, line.unit, line.line_total) for line in invoice.lines] == [
        ("Heckenschnitt", "12.5", "HUR", "812.50"),
        ("Abfuhr Grünschnitt", "3", "C62", "442.50"),
    ]
    assert [(t.category, t.rate, t.taxable, t.amount) for t in invoice.taxes] == [
        ("S", "19", "1205.00", "228.95")
    ]
    assert [(a.is_charge, a.amount, a.reason) for a in invoice.allowances] == [
        (False, "50.00", "Treuerabatt")
    ]
    assert invoice.totals.allowance_total == "50.00"
    assert invoice.notes == ["Vielen Dank für Ihren Auftrag."]  # the UBL subject code is gone
    assert invoice.seller.trading_name == "Grünwerk"
    assert invoice.seller.contact_name == "Mia Feld"
    assert invoice.payment_terms == "Zahlbar innerhalb von 30 Tagen ohne Abzug."


def test_a_credit_note_is_read_with_its_kind():
    invoice = read(samples.UBL_CREDIT_NOTE.encode(), "text/xml")
    assert kind(invoice) == "Gutschrift"
    assert invoice.number == "GS-2026-0007" and invoice.totals.payable == "59.50"
    assert [(line.name, line.quantity) for line in invoice.lines] == [("Gutschrift Anfahrt", "1")]
    assert "Gutschrift GS-2026-0007" in to_text(invoice)


def test_zugferd_pdf_is_read_from_its_embedded_xml():
    invoice = read(samples.zugferd_pdf(), "application/pdf")
    assert invoice is not None and invoice.carrier == "pdf" and invoice.syntax == "CII"
    assert format_name(invoice) == "ZUGFeRD/Factur-X EN 16931 (CII, in PDF)"
    assert values(invoice)["einvoice.gross_amount"] == "1433.95"

    # Another embedded name works too; an embedded non-invoice XML doesn't count.
    assert read(samples.zugferd_pdf(name="xrechnung.xml"), "application/pdf") is not None
    assert read(samples.zugferd_pdf(xml=b"<liste><eintrag/></liste>"), "application/pdf") is None
    assert read(samples.plain_pdf(), "application/pdf") is None


@pytest.mark.parametrize(
    ("guideline", "label"),
    [
        (
            "urn:cen.eu:en16931:2017#conformant#urn:factur-x.eu:1p0:extended",
            "ZUGFeRD/Factur-X EXTENDED",
        ),
        ("urn:cen.eu:en16931:2017#compliant#urn:factur-x.eu:1p0:basic", "ZUGFeRD/Factur-X BASIC"),
        ("urn:factur-x.eu:1p0:basicwl", "ZUGFeRD/Factur-X BASIC WL"),
        ("urn:factur-x.eu:1p0:minimum", "ZUGFeRD/Factur-X MINIMUM"),
        ("urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_2.3", "XRechnung 2.3"),
    ],
)
def test_profiles_are_named(guideline, label):
    invoice = read(samples.zugferd_pdf(samples.cii(guideline)), "application/pdf")
    assert format_name(invoice).startswith(label)


@pytest.mark.parametrize(
    "data",
    [
        b"<liste><eintrag>kein Rechnungsformat</eintrag></liste>",
        b"kein XML",
        b"",
        # An entity bomb is refused, not expanded.
        b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
        b'<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2">&b;</Invoice>',
        # An external entity is refused before anything is read.
        b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        b'<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2">&x;</Invoice>',
    ],
)
def test_anything_else_is_not_an_invoice_and_nothing_raises(data):
    assert read(data, "text/xml") is None


def test_the_order_placeholder_is_not_an_order_number():
    xml = samples.UBL_INVOICE.replace("<cbc:ID>BEST-7781</cbc:ID>", "<cbc:ID>NA</cbc:ID>")
    assert "einvoice.order_reference" not in values(read(xml.encode(), "text/xml"))


def test_catalog_kinds_and_values_fit_together():
    invoice = read(samples.UBL_INVOICE.encode(), "text/xml")
    assert set(values(invoice)) <= set(SOURCES)
    assert {kind_ for _label, kind_ in SOURCES.values()} <= set(TARGET_TYPES)
    shown = summary(invoice)
    assert shown["format_name"] == "XRechnung 3.0 (UBL)" and shown["values"] == values(invoice)
    assert shown["seller"]["vat_id"] == "DE811223344"


def test_text_and_page_show_the_invoice_and_escape_it():
    xml = samples.UBL_INVOICE.replace(
        "Heckenschnitt", "Heckenschnitt &lt;script&gt;alert(1)&lt;/script&gt;"
    )
    invoice = read(xml.encode(), "text/xml")
    text = to_text(invoice)
    assert "Rechnung RE-2026-0815 vom 20.11.2026" in text
    assert "Grünwerk Garten- und Landschaftsbau GmbH" in text and "1.433,95 €" in text

    html = to_html(invoice)
    assert "<script>" not in html and "&lt;script&gt;" in html
    for shown in (
        "Rechnung RE-2026-0815",
        "XRechnung 3.0 (UBL)",
        "05315000-BAU-42",
        "Std.",
        "1.433,95 €",
        "-50,00 €",
        "SEPA-Überweisung",
        "DE02120300000000202051",
    ):
        assert shown in html, shown
