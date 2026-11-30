"""The invoice as OG Doc reads it (ADR 0280): one model for both syntaxes of
EN 16931 (UBL and UN/CEFACT CII), whether the XML came on its own
(XRechnung) or embedded in a PDF (ZUGFeRD/Factur-X).

Values stay text: amounts as decimal strings with two places ("336.90"),
quantities as given, dates as ISO dates ("2016-04-04"). Nothing here is a
float, so nothing is rounded on the way."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Party:
    name: str | None = None
    trading_name: str | None = None
    identifier: str | None = None
    vat_id: str | None = None
    tax_number: str | None = None
    street: str | None = None
    additional_street: str | None = None
    postcode: str | None = None
    city: str | None = None
    country: str | None = None
    contact_name: str | None = None
    phone: str | None = None
    email: str | None = None


@dataclass
class Line:
    id: str | None = None
    name: str | None = None
    description: str | None = None
    note: str | None = None
    quantity: str | None = None
    unit: str | None = None
    net_price: str | None = None
    line_total: str | None = None
    vat_category: str | None = None
    vat_rate: str | None = None
    period_start: str | None = None
    period_end: str | None = None


@dataclass
class Tax:
    category: str | None = None
    rate: str | None = None
    taxable: str | None = None
    amount: str | None = None
    exemption_reason: str | None = None


@dataclass
class AllowanceCharge:
    is_charge: bool = False
    amount: str | None = None
    reason: str | None = None
    vat_rate: str | None = None


@dataclass
class Attachment:
    id: str | None = None
    description: str | None = None
    filename: str | None = None
    mime_type: str | None = None
    uri: str | None = None
    embedded: bool = False


@dataclass
class Totals:
    line_total: str | None = None
    allowance_total: str | None = None
    charge_total: str | None = None
    net: str | None = None
    tax: str | None = None
    gross: str | None = None
    prepaid: str | None = None
    rounding: str | None = None
    payable: str | None = None


@dataclass
class Invoice:
    syntax: str  # "UBL" | "CII"
    carrier: str = "xml"  # "xml" (on its own) | "pdf" (ZUGFeRD/Factur-X)
    specification: str | None = None  # BT-24
    type_code: str | None = None  # BT-3
    number: str | None = None  # BT-1
    issue_date: str | None = None  # BT-2
    due_date: str | None = None  # BT-9
    currency: str | None = None  # BT-5
    buyer_reference: str | None = None  # BT-10, the Leitweg-ID in Germany
    order_reference: str | None = None  # BT-13
    contract_reference: str | None = None  # BT-12
    project_reference: str | None = None  # BT-11
    delivery_date: str | None = None  # BT-72
    period_start: str | None = None  # BT-73
    period_end: str | None = None  # BT-74
    notes: list[str] = field(default_factory=list)
    payment_terms: str | None = None  # BT-20
    payment_means_code: str | None = None  # BT-81
    payment_reference: str | None = None  # BT-83
    iban: str | None = None  # BT-84
    account_name: str | None = None  # BT-85
    bic: str | None = None  # BT-86
    seller: Party = field(default_factory=Party)
    buyer: Party = field(default_factory=Party)
    lines: list[Line] = field(default_factory=list)
    taxes: list[Tax] = field(default_factory=list)
    allowances: list[AllowanceCharge] = field(default_factory=list)
    totals: Totals = field(default_factory=Totals)
    attachments: list[Attachment] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)
