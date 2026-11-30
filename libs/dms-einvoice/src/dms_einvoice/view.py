"""People's view of an e-invoice (ADR 0280).

- `to_text`: plain text for full-text search (ocr-service files it like an
  OCR result for an XML invoice).
- `to_html`: a readable A4 page, which rendering-service turns into the
  invoice's PDF view (`pdf_archive` rendition) with LibreOffice.

The HTML stays simple on purpose: LibreOffice's HTML import ignores much of
CSS (classes on cells and rows, floats), so alignment, widths and emphasis
are HTML attributes and tags (`align`, `valign`, `width`, `<b>`). Every value
is escaped; an invoice is an untrusted upload."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from html import escape

from dms_einvoice.fields import format_name, kind
from dms_einvoice.model import Invoice, Party

# UN/ECE Recommendation 20 units seen on German invoices; others show as their code.
_UNITS = {
    "C62": "Stk.",
    "H87": "Stk.",
    "XPP": "Stk.",
    "EA": "Stk.",
    "HUR": "Std.",
    "MIN": "Min.",
    "DAY": "Tag(e)",
    "WEE": "Woche(n)",
    "MON": "Monat(e)",
    "ANN": "Jahr(e)",
    "KGM": "kg",
    "GRM": "g",
    "TNE": "t",
    "LTR": "l",
    "MTR": "m",
    "KMT": "km",
    "MTK": "m²",
    "MTQ": "m³",
    "KWH": "kWh",
    "LS": "pauschal",
    "SET": "Satz",
    "PR": "Paar",
    "XBX": "Karton",
}

# UNTDID 4461 payment means seen on German invoices.
_PAYMENT_MEANS = {
    "10": "Bargeld",
    "20": "Scheck",
    "30": "Überweisung",
    "31": "Überweisung",
    "42": "Zahlung auf Bankkonto",
    "48": "Kartenzahlung",
    "49": "Lastschrift",
    "57": "Dauerauftrag",
    "58": "SEPA-Überweisung",
    "59": "SEPA-Lastschrift",
    "97": "Verrechnung",
}

# UNTDID 5305 VAT categories.
_VAT_CATEGORIES = {
    "S": "Normalsatz",
    "Z": "Nullsatz",
    "E": "steuerbefreit",
    "AE": "Steuerschuldnerschaft des Leistungsempfängers",
    "K": "innergemeinschaftliche Lieferung",
    "G": "Ausfuhr",
    "O": "nicht steuerbar",
    "L": "Kanarische Inseln (IGIC)",
    "M": "Ceuta/Melilla (IPSI)",
}


def _date(value: str | None) -> str:
    if not value or len(value) < 10:
        return value or ""
    return f"{value[8:10]}.{value[5:7]}.{value[:4]}"


def _money(value: str | None, currency: str | None) -> str:
    if value is None:
        return ""
    try:
        number = Decimal(value)
    except (InvalidOperation, ValueError):
        return value
    text = f"{number:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    symbol = "€" if (currency or "EUR") == "EUR" else currency
    return f"{text} {symbol}"


def _quantity(value: str | None) -> str:
    return (value or "").replace(".", ",")


def _rate(value: str | None) -> str:
    return f"{_quantity(value)} %" if value is not None else ""


def _signed(item) -> str:
    """An allowance as a negative amount, a charge as positive."""
    return item.amount if item.is_charge else "-" + (item.amount or "0")


def _unit(code: str | None) -> str:
    return _UNITS.get(code or "", code or "")


def _period(start: str | None, end: str | None) -> str:
    if start and end:
        return f"{_date(start)} – {_date(end)}"
    return _date(start or end)


def _address_lines(party: Party) -> list[str]:
    city = " ".join(x for x in (party.postcode, party.city) if x)
    country = party.country if party.country and party.country != "DE" else None
    return [x for x in (party.street, party.additional_street, city, country) if x]


# --- text --------------------------------------------------------------------------


def to_text(invoice: Invoice) -> str:
    """The invoice as plain text, for full-text search."""
    currency = invoice.currency
    lines = [
        f"{kind(invoice)} {invoice.number or ''} vom {_date(invoice.issue_date)}".strip(),
        format_name(invoice),
    ]
    for label, party in (("Lieferant", invoice.seller), ("Rechnungsempfänger", invoice.buyer)):
        lines.append(f"{label}: {party.name or ''}")
        if party.trading_name:
            lines.append(party.trading_name)
        lines.extend(_address_lines(party))
        for extra in (party.vat_id, party.tax_number, party.contact_name, party.email, party.phone):
            if extra:
                lines.append(extra)
    for label, value in (
        ("Käuferreferenz", invoice.buyer_reference),
        ("Bestellnummer", invoice.order_reference),
        ("Vertragsnummer", invoice.contract_reference),
        ("Projekt", invoice.project_reference),
        ("Fällig am", _date(invoice.due_date)),
        ("Leistungszeitraum", _period(invoice.period_start, invoice.period_end)),
    ):
        if value:
            lines.append(f"{label}: {value}")
    for line in invoice.lines:
        parts = [line.id, line.name, line.description, line.note]
        lines.append(" ".join(p for p in parts if p))
    for label, value in (
        ("Nettobetrag", invoice.totals.net),
        ("Steuerbetrag", invoice.totals.tax),
        ("Bruttobetrag", invoice.totals.gross),
        ("Zahlbetrag", invoice.totals.payable),
    ):
        if value:
            lines.append(f"{label}: {_money(value, currency)}")
    for label, value in (
        ("IBAN", invoice.iban),
        ("BIC", invoice.bic),
        ("Verwendungszweck", invoice.payment_reference),
        ("Zahlungsbedingungen", invoice.payment_terms),
    ):
        if value:
            lines.append(f"{label}: {value}")
    lines.extend(invoice.notes)
    lines.extend(a.description or a.filename or a.id or "" for a in invoice.attachments)
    return "\n".join(line for line in lines if line)


# --- HTML --------------------------------------------------------------------------

_FONT = "'Liberation Sans', Arial, sans-serif"
_CSS = f"""
body {{ font-family: {_FONT}; font-size: 9.5pt; color: #111; }}
h1 {{ font-family: {_FONT}; font-size: 17pt; margin: 0 0 2pt 0; }}
h2 {{ font-family: {_FONT}; font-size: 10.5pt; margin: 12pt 0 3pt 0; }}
p {{ font-family: {_FONT}; }}
td, th {{ font-family: {_FONT}; font-size: 9pt; }}
th {{ background: #e8e8e8; }}
"""


def _cell(value: str | None, align: str | None = None, *, bold: bool = False) -> str:
    """A table cell; `align="right"` for numbers (an attribute, not CSS)."""
    attr = f' align="{align}"' if align else ""
    text = escape(value or "")
    if bold:
        text = f"<b>{text}</b>"
    return f'<td valign="top"{attr}>{text}</td>'


def _party_html(label: str, party: Party) -> str:
    rows = [f"<b>{escape(label)}</b>", f"<b>{escape(party.name or '—')}</b>"]
    if party.trading_name:
        rows.append(escape(party.trading_name))
    rows.extend(escape(x) for x in _address_lines(party))
    for prefix, value in (
        ("USt-IdNr.: ", party.vat_id),
        ("Steuernummer: ", party.tax_number),
        ("Kennung: ", party.identifier),
        ("Kontakt: ", party.contact_name),
        ("Telefon: ", party.phone),
        ("E-Mail: ", party.email),
    ):
        if value:
            rows.append(escape(prefix + value))
    return "<br>".join(rows)


def _key_values(pairs: list[tuple[str, str | None]]) -> str:
    rows = "".join(
        f'<tr><td valign="top" width="35%"><font color="#444444">{escape(label)}</font></td>'
        f"{_cell(value)}</tr>"
        for label, value in pairs
        if value
    )
    return f'<table width="100%" cellpadding="2" cellspacing="0">{rows}</table>' if rows else ""


def to_html(invoice: Invoice) -> str:
    """A readable A4 page of the invoice."""
    currency = invoice.currency
    title = kind(invoice)
    parts: list[str] = [
        f"<h1>{escape(title)} {escape(invoice.number or '')}</h1>",
        f'<p><font size="2" color="#444444">Lesbare Ansicht einer elektronischen Rechnung · '
        f"{escape(format_name(invoice))}. Rechtlich maßgeblich sind die strukturierten "
        f"Daten der E-Rechnung.</font></p>",
        '<table width="100%" cellpadding="4" cellspacing="0"><tr>'
        f'<td valign="top" width="50%">{_party_html("Lieferant", invoice.seller)}</td>'
        f'<td valign="top" width="50%">{_party_html("Rechnungsempfänger", invoice.buyer)}</td>'
        "</tr></table>",
        "<h2>Angaben zur Rechnung</h2>",
        _key_values(
            [
                ("Rechnungsnummer", invoice.number),
                ("Rechnungsdatum", _date(invoice.issue_date)),
                ("Fälligkeitsdatum", _date(invoice.due_date)),
                ("Leistungs-/Lieferdatum", _date(invoice.delivery_date)),
                ("Abrechnungszeitraum", _period(invoice.period_start, invoice.period_end)),
                ("Käuferreferenz (Leitweg-ID)", invoice.buyer_reference),
                ("Bestellnummer", invoice.order_reference),
                ("Vertragsnummer", invoice.contract_reference),
                ("Projekt", invoice.project_reference),
                ("Währung", currency if currency and currency != "EUR" else None),
            ]
        ),
    ]

    if invoice.lines:
        header = (
            '<tr><th>Pos.</th><th>Bezeichnung</th><th align="right">Menge</th><th>Einheit</th>'
            '<th align="right">Einzelpreis</th><th align="right">USt.</th>'
            '<th align="right">Betrag (netto)</th></tr>'
        )
        rows = []
        for number, line in enumerate(invoice.lines, start=1):
            text = escape(line.name or line.id or "")
            details = [x for x in (line.description, line.note) if x and x != line.name]
            if line.period_start or line.period_end:
                details.append("Zeitraum " + _period(line.period_start, line.period_end))
            if details:
                text += (
                    '<br><font size="1" color="#444444">'
                    + "<br>".join(escape(d) for d in details)
                    + "</font>"
                )
            rows.append(
                "<tr>"
                f'{_cell(str(number))}<td valign="top">{text}</td>'
                f"{_cell(_quantity(line.quantity), 'right')}"
                f"{_cell(_unit(line.unit))}{_cell(_money(line.net_price, currency), 'right')}"
                f"{_cell(_rate(line.vat_rate), 'right')}"
                f"{_cell(_money(line.line_total, currency), 'right')}"
                "</tr>"
            )
        parts.append("<h2>Positionen</h2>")
        parts.append(
            '<table width="100%" border="1" cellpadding="3" cellspacing="0">'
            + header
            + "".join(rows)
            + "</table>"
        )

    if invoice.allowances:
        rows = "".join(
            "<tr>"
            f"{_cell('Zuschlag' if item.is_charge else 'Nachlass')}{_cell(item.reason)}"
            f"{_cell(_rate(item.vat_rate), 'right')}"
            f"{_cell(_money(_signed(item), currency), 'right')}"
            "</tr>"
            for item in invoice.allowances
        )
        parts.append("<h2>Nachlässe und Zuschläge</h2>")
        parts.append(
            '<table width="100%" border="1" cellpadding="3" cellspacing="0">'
            '<tr><th>Art</th><th>Grund</th><th align="right">USt.</th>'
            '<th align="right">Betrag</th></tr>' + rows + "</table>"
        )

    if invoice.taxes:
        rows = "".join(
            "<tr>"
            f"{_cell(_VAT_CATEGORIES.get(tax.category or '', tax.category))}"
            f"{_cell(_rate(tax.rate), 'right')}{_cell(_money(tax.taxable, currency), 'right')}"
            f"{_cell(_money(tax.amount, currency), 'right')}{_cell(tax.exemption_reason)}"
            "</tr>"
            for tax in invoice.taxes
        )
        parts.append("<h2>Umsatzsteuer</h2>")
        parts.append(
            '<table width="100%" border="1" cellpadding="3" cellspacing="0">'
            '<tr><th>Kategorie</th><th align="right">Satz</th>'
            '<th align="right">Bemessungsgrundlage</th>'
            '<th align="right">Steuer</th><th>Befreiungsgrund</th></tr>' + rows + "</table>"
        )

    totals = invoice.totals
    total_rows = [
        ("Summe der Positionen", totals.line_total, False),
        ("Summe der Nachlässe", totals.allowance_total, False),
        ("Summe der Zuschläge", totals.charge_total, False),
        ("Gesamtbetrag netto", totals.net, False),
        ("Umsatzsteuer", totals.tax, False),
        ("Gesamtbetrag brutto", totals.gross, True),
        ("Bereits gezahlt", totals.prepaid, False),
        ("Rundung", totals.rounding, False),
        ("Zahlbetrag", totals.payable, True),
    ]
    # No floating table (LibreOffice lets the next section flow beside it):
    # an empty first column pushes the sums to the right.
    rows = "".join(
        '<tr><td width="45%"></td>'
        f"{_cell(label, bold=strong)}{_cell(_money(value, currency), 'right', bold=strong)}</tr>"
        for label, value, strong in total_rows
        if value is not None
    )
    if rows:
        parts.append("<h2>Summen</h2>")
        parts.append('<table width="100%" cellpadding="2" cellspacing="0">' + rows + "</table>")

    payment = _key_values(
        [
            (
                "Zahlungsart",
                _PAYMENT_MEANS.get(invoice.payment_means_code or "", invoice.payment_means_code),
            ),
            ("IBAN", invoice.iban),
            ("BIC", invoice.bic),
            ("Kontoinhaber", invoice.account_name),
            ("Verwendungszweck", invoice.payment_reference),
            ("Zahlungsbedingungen", invoice.payment_terms),
        ]
    )
    if payment:
        parts.append("<h2>Zahlung</h2>")
        parts.append(payment)

    if invoice.notes:
        parts.append("<h2>Bemerkungen</h2>")
        parts.extend(f"<p>{escape(note)}</p>" for note in invoice.notes)

    if invoice.attachments:
        items = []
        for attachment in invoice.attachments:
            label = attachment.description or attachment.filename or attachment.id or "Anlage"
            extra = [
                x
                for x in (
                    attachment.filename if attachment.filename != label else None,
                    attachment.uri,
                )
                if x
            ]
            if attachment.embedded:
                extra.append("in der E-Rechnung enthalten")
            items.append(
                f"<li>{escape(label)}"
                + (f" ({escape(', '.join(extra))})" if extra else "")
                + "</li>"
            )
        parts.append("<h2>Rechnungsbegründende Unterlagen</h2>")
        parts.append("<ul>" + "".join(items) + "</ul>")

    body = "\n".join(p for p in parts if p)
    return (
        '<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">'
        f"<title>{escape(title)} {escape(invoice.number or '')}</title>"
        f"<style>{_CSS}</style></head><body>{body}</body></html>"
    )
