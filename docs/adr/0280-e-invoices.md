# 0280 — E-invoices: XRechnung and ZUGFeRD recognized on upload, mapped, shown readably

**Status:** accepted (P103-S2, built in the same session)
**Context:** the plan for P103-S2 assumed ADR 0207's ZUGFeRD recognition and ADR 0209's blank-page
separation were built, and asked to extend them. Neither was; both were scoping only. Further gaps:
- no invoice object type existed;
- nothing turned a file's structured content into attributes, except ADR 0258's file properties
  (PDF info, Office core properties, through `metadata_mappings` on the object type);
- a pure XML invoice had no readable view: the preview showed raw XML.

User decisions this session:
- **Split:** e-invoices now; batch scanning (blank pages and barcode separator sheets) in P103-S2b.
- **Pure XML:** the XML stays the document (it is the legal original), and a readable PDF is its view.
- **Fields:** the mapping to attributes is configurable, not hard-wired. The shipped configuration
  package brings a default with fixed names and an object type, adjustable like any other setting.

## Decision 1 — One library, used where the file passes

`libs/dms-einvoice` (only `defusedxml` and `pypdf`):
- **Recognition** by the root element: UBL `Invoice`/`CreditNote` or CII `CrossIndustryInvoice`.
  A PDF counts when it embeds such an XML: ZUGFeRD 2.x/Factur-X (`factur-x.xml`,
  `zugferd-invoice.xml`, `xrechnung.xml` first, then any embedded `.xml`).
- **One model for both syntaxes:** parties, references (BT-10 Leitweg-ID, order, contract, project),
  lines, VAT breakdown, allowances and charges, totals, payment, notes, supporting documents (BG-24).
  - Amounts are decimal strings with two places; dates are ISO dates.
  - UBL's order placeholder (`NA`, KoSIT's `Dummywert`) isn't taken as an order number.
- **Format names:** XRechnung with its version; ZUGFeRD/Factur-X with its profile (MINIMUM, BASIC WL,
  BASIC, EN 16931, EXTENDED); Peppol BIS. The kind comes from the type code (Rechnung, Gutschrift,
  Korrekturrechnung …).
- **Safe:** XML through defusedxml (no DTDs, entities or external references); sizes capped; any
  failure means "not an invoice". Reading never raises.
- **No schema or Schematron validation** (unlike ADR 0207's recommendation): recognition and reading
  need the structure, not legal conformance. Checking EN 16931/XRechnung conformance is the KoSIT
  validator's job, outside OG Doc.
- **Checked against KoSIT's XRechnung test suite:** its 66 standard cases (33 pairs, the same case in
  UBL and CII) all read, and both syntaxes give the same values. The one difference is in the test
  data itself (case 01.21a has two seller VAT ids). The samples were used for checking only, not
  committed.

## Decision 2 — Mapping through the existing `metadata_mappings`

- **Sources:** the invoice fields become further sources beside the file properties of ADR 0258,
  `einvoice.number`, `einvoice.issue_date`, `einvoice.due_date`, `einvoice.kind`, `einvoice.format`,
  `einvoice.currency`, `einvoice.seller_name`, `einvoice.seller_vat_id`, `einvoice.buyer_name`,
  `einvoice.buyer_reference`, `einvoice.order_reference`, `einvoice.net_amount`, `einvoice.tax_amount`,
  `einvoice.gross_amount`, `einvoice.payable_amount`, `einvoice.iban` and `einvoice.payment_reference`.
  The same mapping list, overwrite policy (`if_empty`/`always`) and admin form apply.
- **Kinds decide the targets:** text fills string attributes, a date fills date or string, an amount
  fills decimal or string. object-type-service checks this against the library's catalog.
- **The e-invoice type:** `einvoice_default` on a document type, at most one; setting it takes it from
  another type. A recognized invoice uploaded without a type gets this type, but only where the filing
  structure has no objection at all (in any enforcement mode), so a default never creates a violation.
  Like a folder's default type, its required attributes may come later.
- **A changed rule of ADR 0258:** mapped values used to be dropped when the merged attributes failed
  validation in any way. Now they are dropped only when they add an error. A required attribute that
  no mapping fills no longer throws away what was mapped; a value that breaks a pattern still is.
- **Only on upload:** a new version that is an invoice is recorded (Decision 3), but its attributes
  stay as they are, as with file properties.

## Decision 3 — Recorded per version, shown in the metadata

- **Stored:** document-service stores what was read per version in `document_einvoice` (format, kind,
  number, the invoice as JSON). `GET /documents/{id}/versions/{n}/einvoice` returns it; 404 means
  "not an e-invoice".
- **user-ui:** a section „E-Rechnung" in the metadata pane: kind and format, number, dates, parties,
  Leitweg-ID, order number, amounts, IBAN, payment reference, lines and supporting documents. For pure
  XML, a note that the structured data counts legally.
- **Every way in:** mail-room intake creates documents through the same `POST /documents`, so an
  XRechnung attached to a mail is recognized when the mail room assigns it.

## Decision 4 — A readable view and search text from rendering-service

- **The view:** `pdf_archive` (PdfArchiveRenderer) takes XML: an XRechnung becomes an A4 page.
  - The library builds HTML; LibreOffice turns it into PDF/A (import filter "HTML (StarWriter)").
  - The HTML uses table attributes instead of CSS classes, because LibreOffice's HTML import ignores
    most CSS.
  - Preview, page images, annotations and export work on it as on any Office document.
- **Search text:** `substitute_text` (EinvoiceTextRenderer) makes the invoice's text searchable
  (parties, references, line names, amounts). search-service already falls back to it where no OCR
  result exists, so ocr-service needed no change. A ZUGFeRD PDF has its own text layer.
- **Other XML:** XML that isn't an invoice gets neither rendition. The new `NotApplicable` signal lets
  a renderer decline a file it can't render, without recording a failed rendition.
- **user-ui preview:** for an XML version it asks whether it is an e-invoice. If so, it waits for the
  PDF view as for Office files; otherwise the raw-text preview stays.

## Decision 5 — The default in the eGov package

- **Package 1.5.0, part 7:** the document type „Eingangsrechnung" is the e-invoice type
  (`einvoice_default`).
  - It has 16 attributes with fixed German names, each mapped `if_empty`.
  - The default retention is 8 years: invoices as booking documents, § 147 AO / § 257 HGB as of 2025.
    An installation under public budget law adjusts it.
  - It is allowed wherever the package's structure doesn't restrict document types (Handakte,
    Arbeitsvorrat, the root), but not in an Aktenplan, which admits only Akte types.
- **Transport:** config-service exports and imports `einvoice_default`. An entry without it (an older
  export) leaves the target's setting alone, and `compare` doesn't count that as a difference.

## Consequences

- **Not covered:**
  - legal validation (KoSIT validator, Schematron);
  - ZUGFeRD 1.0 (`CrossIndustryDocument`) and Order-X;
  - extracting the supporting documents embedded in an XRechnung as documents of their own (they are
    listed, not unpacked);
  - posting invoices to a finance system (P103-S3 scopes an ERP connector);
  - a PDF/A-3 view that carries the XML.
- **Cost:** reading is milliseconds per upload; the view is one LibreOffice conversion per XML invoice,
  as for an Office file.
- **Dependencies:** `dms-einvoice` in document-service, object-type-service and rendering-service.
- **Supersedes:** ADR 0207's scoping. Its insertion point (ocr-service) and XSD validation were not
  taken, for the reasons above; its well-known attribute names became the configurable mapping.
