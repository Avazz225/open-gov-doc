"""Recognizing and reading an e-invoice (ADR 0280).

`read(data, content_type)` returns an `Invoice` or None:
- **XML:** the root element decides. A UBL `Invoice`/`CreditNote` or a CII
  `CrossIndustryInvoice` is an invoice; anything else is not.
- **PDF:** a ZUGFeRD/Factur-X invoice carries its CII XML as an embedded file
  (`factur-x.xml`, `zugferd-invoice.xml`, `xrechnung.xml`). Known names are
  tried first, then any embedded `.xml` with an invoice root.

The input is an untrusted upload:
- XML goes through defusedxml (no DTDs, no entities, no external
  references);
- sizes are capped;
- any failure means "not an invoice". Reading never raises, so an upload
  never fails because of it.

There is no schema or Schematron validation: recognition and reading need
the structure, not legal conformance. Checking EN 16931/XRechnung
conformance is the KoSIT validator's job and stays outside OG Doc."""

from __future__ import annotations

import io
import logging
from decimal import Decimal, InvalidOperation

from defusedxml import ElementTree

from dms_einvoice.model import (
    AllowanceCharge,
    Attachment,
    Invoice,
    Line,
    Party,
    Tax,
    Totals,
)

logger = logging.getLogger(__name__)

MAX_XML_BYTES = 20 * 1024 * 1024
MAX_PDF_BYTES = 100 * 1024 * 1024
MAX_TEXT = 2000

UBL_INVOICE = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
UBL_CREDIT_NOTE = "urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2"
CII = "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"

_NS = {
    "inv": UBL_INVOICE,
    "cn": UBL_CREDIT_NOTE,
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
    "rsm": CII,
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
}

# Embedded file names of ZUGFeRD 2.x / Factur-X / XRechnung-in-PDF, tried first.
_EMBEDDED_NAMES = ("factur-x.xml", "zugferd-invoice.xml", "xrechnung.xml", "zugferd_invoice.xml")

_XML_TYPES = {"application/xml", "text/xml"}


# --- small helpers -----------------------------------------------------------------


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    text = " ".join(value.split())
    return text[:MAX_TEXT] if text else None


def _text(node, path: str) -> str | None:
    if node is None:
        return None
    found = node.find(path, _NS)
    return _clean(found.text) if found is not None else None


def _attr(node, path: str, name: str) -> str | None:
    if node is None:
        return None
    found = node.find(path, _NS)
    return _clean(found.get(name)) if found is not None else None


def _amount(value: str | None) -> str | None:
    """A monetary amount as a decimal string with two places."""
    if value is None:
        return None
    try:
        return str(Decimal(value.replace(",", ".")).quantize(Decimal("0.01")))
    except (InvalidOperation, ValueError):
        return None


def _number(value: str | None) -> str | None:
    """A quantity or rate as given, without trailing zeros ("1.000" → "1")."""
    if value is None:
        return None
    try:
        number = Decimal(value.replace(",", "."))
    except (InvalidOperation, ValueError):
        return None
    text = format(number.normalize(), "f")
    return text


def _cii_date(value: str | None) -> str | None:
    """CII dates are format 102 (`20160404`); UBL's are ISO already."""
    if not value:
        return None
    digits = value.strip()
    if len(digits) == 8 and digits.isdigit():
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:]}"
    return digits[:10] if len(digits) >= 10 and digits[4] == "-" else None


def _note(text: str | None) -> str | None:
    """UBL notes may start with a subject code (`#ADU#…`); it isn't text."""
    if text and text.startswith("#") and text.count("#") >= 2:
        parts = text.split("#", 2)
        if len(parts[1]) == 3:
            return _clean(parts[2])
    return text


# --- UBL -------------------------------------------------------------------------

# UBL requires an order reference id when only the seller's order number
# (BT-14) is given; EN 16931 says "NA", KoSIT's samples write "Dummywert".
_ORDER_PLACEHOLDERS = {"NA", "Dummywert"}


def _order_reference(value: str | None) -> str | None:
    return None if value in _ORDER_PLACEHOLDERS else value


def _ubl_party(party) -> Party:
    if party is None:
        return Party()
    result = Party(
        name=_text(party, "cac:PartyLegalEntity/cbc:RegistrationName")
        or _text(party, "cac:PartyName/cbc:Name"),
        trading_name=_text(party, "cac:PartyName/cbc:Name"),
        identifier=_text(party, "cac:PartyIdentification/cbc:ID"),
        street=_text(party, "cac:PostalAddress/cbc:StreetName"),
        additional_street=_text(party, "cac:PostalAddress/cbc:AdditionalStreetName"),
        postcode=_text(party, "cac:PostalAddress/cbc:PostalZone"),
        city=_text(party, "cac:PostalAddress/cbc:CityName"),
        country=_text(party, "cac:PostalAddress/cac:Country/cbc:IdentificationCode"),
        contact_name=_text(party, "cac:Contact/cbc:Name"),
        phone=_text(party, "cac:Contact/cbc:Telephone"),
        email=_text(party, "cac:Contact/cbc:ElectronicMail") or _text(party, "cbc:EndpointID"),
    )
    for scheme in party.findall("cac:PartyTaxScheme", _NS):
        company_id = _text(scheme, "cbc:CompanyID")
        if _text(scheme, "cac:TaxScheme/cbc:ID") == "VAT":
            result.vat_id = result.vat_id or company_id
        else:
            result.tax_number = result.tax_number or company_id
    if result.trading_name == result.name:
        result.trading_name = None
    return result


def _read_ubl(root, *, credit_note: bool) -> Invoice:
    line_tag, quantity_tag = (
        ("cac:CreditNoteLine", "cbc:CreditedQuantity")
        if credit_note
        else ("cac:InvoiceLine", "cbc:InvoicedQuantity")
    )
    invoice = Invoice(
        syntax="UBL",
        specification=_text(root, "cbc:CustomizationID"),
        type_code=_text(root, "cbc:CreditNoteTypeCode" if credit_note else "cbc:InvoiceTypeCode"),
        number=_text(root, "cbc:ID"),
        issue_date=_text(root, "cbc:IssueDate"),
        due_date=_text(root, "cbc:DueDate") or _text(root, "cac:PaymentMeans/cbc:PaymentDueDate"),
        currency=_text(root, "cbc:DocumentCurrencyCode"),
        buyer_reference=_text(root, "cbc:BuyerReference"),
        order_reference=_order_reference(_text(root, "cac:OrderReference/cbc:ID")),
        contract_reference=_text(root, "cac:ContractDocumentReference/cbc:ID"),
        project_reference=_text(root, "cac:ProjectReference/cbc:ID"),
        delivery_date=_text(root, "cac:Delivery/cbc:ActualDeliveryDate"),
        period_start=_text(root, "cac:InvoicePeriod/cbc:StartDate"),
        period_end=_text(root, "cac:InvoicePeriod/cbc:EndDate"),
        notes=[n for n in (_note(_clean(x.text)) for x in root.findall("cbc:Note", _NS)) if n],
        payment_terms=_text(root, "cac:PaymentTerms/cbc:Note"),
        seller=_ubl_party(root.find("cac:AccountingSupplierParty/cac:Party", _NS)),
        buyer=_ubl_party(root.find("cac:AccountingCustomerParty/cac:Party", _NS)),
    )
    means = root.find("cac:PaymentMeans", _NS)
    if means is not None:
        invoice.payment_means_code = _text(means, "cbc:PaymentMeansCode")
        invoice.payment_reference = _text(means, "cbc:PaymentID")
        invoice.iban = _text(means, "cac:PayeeFinancialAccount/cbc:ID")
        invoice.account_name = _text(means, "cac:PayeeFinancialAccount/cbc:Name")
        invoice.bic = _text(
            means, "cac:PayeeFinancialAccount/cac:FinancialInstitutionBranch/cbc:ID"
        )

    # The tax total in the invoice currency (a second one may be in the tax currency).
    tax_total = None
    for total in root.findall("cac:TaxTotal", _NS):
        if tax_total is None or _attr(total, "cbc:TaxAmount", "currencyID") == invoice.currency:
            tax_total = total
        for subtotal in total.findall("cac:TaxSubtotal", _NS):
            invoice.taxes.append(
                Tax(
                    category=_text(subtotal, "cac:TaxCategory/cbc:ID"),
                    rate=_number(_text(subtotal, "cac:TaxCategory/cbc:Percent")),
                    taxable=_amount(_text(subtotal, "cbc:TaxableAmount")),
                    amount=_amount(_text(subtotal, "cbc:TaxAmount")),
                    exemption_reason=_text(subtotal, "cac:TaxCategory/cbc:TaxExemptionReason"),
                )
            )
    monetary = root.find("cac:LegalMonetaryTotal", _NS)
    invoice.totals = Totals(
        line_total=_amount(_text(monetary, "cbc:LineExtensionAmount")),
        allowance_total=_amount(_text(monetary, "cbc:AllowanceTotalAmount")),
        charge_total=_amount(_text(monetary, "cbc:ChargeTotalAmount")),
        net=_amount(_text(monetary, "cbc:TaxExclusiveAmount")),
        tax=_amount(_text(tax_total, "cbc:TaxAmount")),
        gross=_amount(_text(monetary, "cbc:TaxInclusiveAmount")),
        prepaid=_amount(_text(monetary, "cbc:PrepaidAmount")),
        rounding=_amount(_text(monetary, "cbc:PayableRoundingAmount")),
        payable=_amount(_text(monetary, "cbc:PayableAmount")),
    )
    for item in root.findall("cac:AllowanceCharge", _NS):
        invoice.allowances.append(
            AllowanceCharge(
                is_charge=(_text(item, "cbc:ChargeIndicator") or "").lower() == "true",
                amount=_amount(_text(item, "cbc:Amount")),
                reason=_text(item, "cbc:AllowanceChargeReason"),
                vat_rate=_number(_text(item, "cac:TaxCategory/cbc:Percent")),
            )
        )
    for node in root.findall(line_tag, _NS):
        invoice.lines.append(
            Line(
                id=_text(node, "cbc:ID"),
                name=_text(node, "cac:Item/cbc:Name"),
                description=_text(node, "cac:Item/cbc:Description"),
                note=_text(node, "cbc:Note"),
                quantity=_number(_text(node, quantity_tag)),
                unit=_attr(node, quantity_tag, "unitCode"),
                net_price=_text(node, "cac:Price/cbc:PriceAmount"),
                line_total=_amount(_text(node, "cbc:LineExtensionAmount")),
                vat_category=_text(node, "cac:Item/cac:ClassifiedTaxCategory/cbc:ID"),
                vat_rate=_number(_text(node, "cac:Item/cac:ClassifiedTaxCategory/cbc:Percent")),
                period_start=_text(node, "cac:InvoicePeriod/cbc:StartDate"),
                period_end=_text(node, "cac:InvoicePeriod/cbc:EndDate"),
            )
        )
    for ref in root.findall("cac:AdditionalDocumentReference", _NS):
        if _text(ref, "cbc:DocumentTypeCode") == "130":
            continue  # the invoiced object identifier (BT-18), not a document
        binary = ref.find("cac:Attachment/cbc:EmbeddedDocumentBinaryObject", _NS)
        invoice.attachments.append(
            Attachment(
                id=_text(ref, "cbc:ID"),
                description=_text(ref, "cbc:DocumentDescription"),
                filename=_clean(binary.get("filename")) if binary is not None else None,
                mime_type=_clean(binary.get("mimeCode")) if binary is not None else None,
                uri=_text(ref, "cac:Attachment/cac:ExternalReference/cbc:URI"),
                embedded=binary is not None,
            )
        )
    return invoice


# --- CII -------------------------------------------------------------------------


def _cii_party(party) -> Party:
    if party is None:
        return Party()
    result = Party(
        name=_text(party, "ram:Name"),
        trading_name=_text(party, "ram:SpecifiedLegalOrganization/ram:TradingBusinessName"),
        identifier=_text(party, "ram:ID") or _text(party, "ram:GlobalID"),
        street=_text(party, "ram:PostalTradeAddress/ram:LineOne"),
        additional_street=_text(party, "ram:PostalTradeAddress/ram:LineTwo"),
        postcode=_text(party, "ram:PostalTradeAddress/ram:PostcodeCode"),
        city=_text(party, "ram:PostalTradeAddress/ram:CityName"),
        country=_text(party, "ram:PostalTradeAddress/ram:CountryID"),
        contact_name=_text(party, "ram:DefinedTradeContact/ram:PersonName"),
        phone=_text(
            party, "ram:DefinedTradeContact/ram:TelephoneUniversalCommunication/ram:CompleteNumber"
        ),
        email=_text(party, "ram:DefinedTradeContact/ram:EmailURIUniversalCommunication/ram:URIID")
        or _text(party, "ram:URIUniversalCommunication/ram:URIID"),
    )
    for registration in party.findall("ram:SpecifiedTaxRegistration/ram:ID", _NS):
        if registration.get("schemeID") == "VA":
            result.vat_id = result.vat_id or _clean(registration.text)
        else:
            result.tax_number = result.tax_number or _clean(registration.text)
    if result.trading_name == result.name:
        result.trading_name = None
    return result


def _read_cii(root) -> Invoice:
    document = root.find("rsm:ExchangedDocument", _NS)
    transaction = root.find("rsm:SupplyChainTradeTransaction", _NS)
    agreement = (
        transaction.find("ram:ApplicableHeaderTradeAgreement", _NS)
        if transaction is not None
        else None
    )
    delivery = (
        transaction.find("ram:ApplicableHeaderTradeDelivery", _NS)
        if transaction is not None
        else None
    )
    settlement = (
        transaction.find("ram:ApplicableHeaderTradeSettlement", _NS)
        if transaction is not None
        else None
    )

    invoice = Invoice(
        syntax="CII",
        specification=_text(
            root,
            "rsm:ExchangedDocumentContext/ram:GuidelineSpecifiedDocumentContextParameter/ram:ID",
        ),
        type_code=_text(document, "ram:TypeCode"),
        number=_text(document, "ram:ID"),
        issue_date=_cii_date(_text(document, "ram:IssueDateTime/udt:DateTimeString")),
        notes=[
            n
            for n in (
                _text(note, "ram:Content")
                for note in (
                    document.findall("ram:IncludedNote", _NS) if document is not None else []
                )
            )
            if n
        ],
        buyer_reference=_text(agreement, "ram:BuyerReference"),
        order_reference=_text(agreement, "ram:BuyerOrderReferencedDocument/ram:IssuerAssignedID"),
        contract_reference=_text(agreement, "ram:ContractReferencedDocument/ram:IssuerAssignedID"),
        project_reference=_text(agreement, "ram:SpecifiedProcuringProject/ram:ID"),
        seller=_cii_party(
            agreement.find("ram:SellerTradeParty", _NS) if agreement is not None else None
        ),
        buyer=_cii_party(
            agreement.find("ram:BuyerTradeParty", _NS) if agreement is not None else None
        ),
        delivery_date=_cii_date(
            _text(
                delivery,
                "ram:ActualDeliverySupplyChainEvent/ram:OccurrenceDateTime/udt:DateTimeString",
            )
        ),
    )
    if settlement is not None:
        invoice.currency = _text(settlement, "ram:InvoiceCurrencyCode")
        invoice.payment_reference = _text(settlement, "ram:PaymentReference")
        invoice.period_start = _cii_date(
            _text(settlement, "ram:BillingSpecifiedPeriod/ram:StartDateTime/udt:DateTimeString")
        )
        invoice.period_end = _cii_date(
            _text(settlement, "ram:BillingSpecifiedPeriod/ram:EndDateTime/udt:DateTimeString")
        )
        means = settlement.find("ram:SpecifiedTradeSettlementPaymentMeans", _NS)
        if means is not None:
            invoice.payment_means_code = _text(means, "ram:TypeCode")
            invoice.iban = _text(means, "ram:PayeePartyCreditorFinancialAccount/ram:IBANID")
            invoice.account_name = _text(
                means, "ram:PayeePartyCreditorFinancialAccount/ram:AccountName"
            )
            invoice.bic = _text(means, "ram:PayeeSpecifiedCreditorFinancialInstitution/ram:BICID")
        terms = settlement.find("ram:SpecifiedTradePaymentTerms", _NS)
        if terms is not None:
            invoice.payment_terms = _text(terms, "ram:Description")
            invoice.due_date = _cii_date(_text(terms, "ram:DueDateDateTime/udt:DateTimeString"))
        for tax in settlement.findall("ram:ApplicableTradeTax", _NS):
            invoice.taxes.append(
                Tax(
                    category=_text(tax, "ram:CategoryCode"),
                    rate=_number(_text(tax, "ram:RateApplicablePercent")),
                    taxable=_amount(_text(tax, "ram:BasisAmount")),
                    amount=_amount(_text(tax, "ram:CalculatedAmount")),
                    exemption_reason=_text(tax, "ram:ExemptionReason"),
                )
            )
        for item in settlement.findall("ram:SpecifiedTradeAllowanceCharge", _NS):
            invoice.allowances.append(
                AllowanceCharge(
                    is_charge=(_text(item, "ram:ChargeIndicator/udt:Indicator") or "").lower()
                    == "true",
                    amount=_amount(_text(item, "ram:ActualAmount")),
                    reason=_text(item, "ram:Reason"),
                    vat_rate=_number(_text(item, "ram:CategoryTradeTax/ram:RateApplicablePercent")),
                )
            )
        summation = settlement.find("ram:SpecifiedTradeSettlementHeaderMonetarySummation", _NS)
        tax_total = None
        if summation is not None:
            for node in summation.findall("ram:TaxTotalAmount", _NS):
                if tax_total is None or node.get("currencyID") == invoice.currency:
                    tax_total = _clean(node.text)
        invoice.totals = Totals(
            line_total=_amount(_text(summation, "ram:LineTotalAmount")),
            allowance_total=_amount(_text(summation, "ram:AllowanceTotalAmount")),
            charge_total=_amount(_text(summation, "ram:ChargeTotalAmount")),
            net=_amount(_text(summation, "ram:TaxBasisTotalAmount")),
            tax=_amount(tax_total),
            gross=_amount(_text(summation, "ram:GrandTotalAmount")),
            prepaid=_amount(_text(summation, "ram:TotalPrepaidAmount")),
            rounding=_amount(_text(summation, "ram:RoundingAmount")),
            payable=_amount(_text(summation, "ram:DuePayableAmount")),
        )
    if transaction is not None:
        for node in transaction.findall("ram:IncludedSupplyChainTradeLineItem", _NS):
            line_settlement = node.find("ram:SpecifiedLineTradeSettlement", _NS)
            invoice.lines.append(
                Line(
                    id=_text(node, "ram:AssociatedDocumentLineDocument/ram:LineID"),
                    name=_text(node, "ram:SpecifiedTradeProduct/ram:Name"),
                    description=_text(node, "ram:SpecifiedTradeProduct/ram:Description"),
                    note=_text(
                        node, "ram:AssociatedDocumentLineDocument/ram:IncludedNote/ram:Content"
                    ),
                    quantity=_number(
                        _text(node, "ram:SpecifiedLineTradeDelivery/ram:BilledQuantity")
                    ),
                    unit=_attr(
                        node, "ram:SpecifiedLineTradeDelivery/ram:BilledQuantity", "unitCode"
                    ),
                    net_price=_text(
                        node,
                        "ram:SpecifiedLineTradeAgreement/ram:NetPriceProductTradePrice/ram:ChargeAmount",
                    ),
                    line_total=_amount(
                        _text(
                            line_settlement,
                            "ram:SpecifiedTradeSettlementLineMonetarySummation/ram:LineTotalAmount",
                        )
                    ),
                    vat_category=_text(line_settlement, "ram:ApplicableTradeTax/ram:CategoryCode"),
                    vat_rate=_number(
                        _text(line_settlement, "ram:ApplicableTradeTax/ram:RateApplicablePercent")
                    ),
                    period_start=_cii_date(
                        _text(
                            line_settlement,
                            "ram:BillingSpecifiedPeriod/ram:StartDateTime/udt:DateTimeString",
                        )
                    ),
                    period_end=_cii_date(
                        _text(
                            line_settlement,
                            "ram:BillingSpecifiedPeriod/ram:EndDateTime/udt:DateTimeString",
                        )
                    ),
                )
            )
    if agreement is not None:
        for ref in agreement.findall("ram:AdditionalReferencedDocument", _NS):
            if _text(ref, "ram:TypeCode") != "916":  # 916 = supporting document (BG-24)
                continue
            binary = ref.find("ram:AttachmentBinaryObject", _NS)
            invoice.attachments.append(
                Attachment(
                    id=_text(ref, "ram:IssuerAssignedID"),
                    description=_text(ref, "ram:Name"),
                    filename=_clean(binary.get("filename")) if binary is not None else None,
                    mime_type=_clean(binary.get("mimeCode")) if binary is not None else None,
                    uri=_text(ref, "ram:URIID"),
                    embedded=binary is not None,
                )
            )
    return invoice


# --- entry points ------------------------------------------------------------------


def read_xml(data: bytes) -> Invoice | None:
    """An invoice from XML bytes, or None if they aren't one."""
    if len(data) > MAX_XML_BYTES:
        return None
    try:
        root = ElementTree.fromstring(data, forbid_dtd=True)
    except Exception:  # noqa: BLE001 - not well-formed (or hostile): not an invoice
        return None
    tag = root.tag
    try:
        if tag == f"{{{UBL_INVOICE}}}Invoice":
            return _read_ubl(root, credit_note=False)
        if tag == f"{{{UBL_CREDIT_NOTE}}}CreditNote":
            return _read_ubl(root, credit_note=True)
        if tag == f"{{{CII}}}CrossIndustryInvoice":
            return _read_cii(root)
    except Exception:  # noqa: BLE001 - a structure we didn't expect: not readable
        logger.warning("e-invoice root found, but the invoice couldn't be read", exc_info=True)
    return None


def embedded_xml(data: bytes) -> list[tuple[str, bytes]]:
    """The XML files embedded in a PDF, known invoice names first."""
    from pypdf import PdfReader  # local: only PDFs pay the import

    reader = PdfReader(io.BytesIO(data))
    files: list[tuple[str, bytes]] = []
    for name, contents in (reader.attachments or {}).items():
        if not name.lower().endswith(".xml"):
            continue
        for content in contents:
            if len(content) <= MAX_XML_BYTES:
                files.append((name, content))
    known = {n: i for i, n in enumerate(_EMBEDDED_NAMES)}
    files.sort(key=lambda item: known.get(item[0].lower(), len(known)))
    return files


def read_pdf(data: bytes) -> Invoice | None:
    """A ZUGFeRD/Factur-X invoice from its embedded XML, or None."""
    if len(data) > MAX_PDF_BYTES:
        return None
    try:
        files = embedded_xml(data)
    except Exception:  # noqa: BLE001 - an unreadable PDF has no invoice
        return None
    for _name, content in files:
        invoice = read_xml(content)
        if invoice is not None:
            invoice.carrier = "pdf"
            return invoice
    return None


def is_xml(content_type: str | None, filename: str | None = None) -> bool:
    base = (content_type or "").split(";")[0].strip().lower()
    return base in _XML_TYPES or base.endswith("+xml") or (filename or "").lower().endswith(".xml")


def read(data: bytes, content_type: str | None, filename: str | None = None) -> Invoice | None:
    """An e-invoice from an upload, whichever way it came; None otherwise.
    Never raises."""
    if not data:
        return None
    base = (content_type or "").split(";")[0].strip().lower()
    if base == "application/pdf" or data[:5] == b"%PDF-":
        return read_pdf(data)
    if is_xml(content_type, filename) or data.lstrip()[:1] == b"<":
        return read_xml(data)
    return None
