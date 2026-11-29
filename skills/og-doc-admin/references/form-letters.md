# Form letters (ADR 0277)

**Template:** a DOCX or ODT document; registering it needs `form_letter.manage`. A letter always uses the
template's current version and records it as its origin; a registration removed leaves the document and
the letters.

**Placeholders** (in the text, headers and footers):
- `{{ Aktenzeichen }}`: an attribute of the context (document, folder or case); in a series a field of the
  entry first (CSV column, contact, folder object);
- `{{ kontext.name }}`, `kontext.id`, `kontext.kennzeichen`, for a case `kontext.vorgangsnummer`;
  `{{ heute }}`, `{{ ersteller }}`; `{{ eintrag.<Feld> }}` for the entry of a series;
- filters: `{{ Betrag | betrag }}` → 1.234,50, `{{ Datum | datum }}` → 20.12.2026 (ISO dates print like
  that anyway), `{{ Name | upper }}`;
- `{% if Dringend %}…{% endif %}` within a paragraph; `{%p if … %}` / `{%p endif %}` alone in a paragraph
  for whole paragraphs; `{%tr for p in Positionen %}` / `{%tr endfor %}` alone in a table row for one row
  per entry.

**Series sources:** documents or subfolders of a folder (`Titel`, `Name`, `Id` and their attributes), a CSV
list (first row = field names; `;`, `,` or tab), contacts of a teamspace (`Name`, `Email`, `Telefon`,
`Notiz`). At most 1,000 letters per run.

**Filing:** beside the context (a case needs a target folder; the letter is linked to the case), as PDF or
DOCX, through the usual upload checks (filing structure, object type of the template, reference number).

**CLI:** `dms form-letters templates [--scope …] [--all]` · `register` · `fields <id>` · `preview <id>
--context kind:id [--csv f | --each documents|folders | --contacts <teamspace>] [--index n] -o f.pdf` ·
`create <id> --context kind:id [source] [--target <folder>] [--docx]` · `job <id>`.
