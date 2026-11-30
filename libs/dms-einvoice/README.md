# dms-einvoice

E-invoices in OG Doc ([ADR 0280](../../docs/adr/0280-e-invoices.md)). Pure Python: `defusedxml` and `pypdf`.

- **`read(data, content_type, filename)`** returns an `Invoice` or `None`:
  - XML whose root is a UBL `Invoice`/`CreditNote` or a CII `CrossIndustryInvoice`;
  - a PDF embedding such an XML (ZUGFeRD 2.x/Factur-X).

  It never raises; XML goes through defusedxml and sizes are capped.
- **`values(invoice)`**: the fields for attribute mappings (`einvoice.*`). The catalog is `SOURCES` (key → label,
  kind), and `TARGET_TYPES` gives the attribute types each kind may fill.
- **`format_name` / `kind`**: e.g. „XRechnung 3.0 (UBL)", „ZUGFeRD/Factur-X EN 16931 (CII, in PDF)"; „Rechnung",
  „Gutschrift".
- **`summary(invoice)`**: what the user interface shows.
- **`to_text(invoice)`**: search text.
- **`to_html(invoice)`**: a readable A4 page for LibreOffice. Alignment and emphasis are HTML attributes, because
  LibreOffice's HTML import ignores most CSS.

Not here: schema or Schematron validation (the KoSIT validator's job).

**Tests:** `uv run pytest libs/dms-einvoice`. The made-up sample invoices are in `tests/data/` (the same invoice in
UBL and CII, a credit note); the service tests use them too.
