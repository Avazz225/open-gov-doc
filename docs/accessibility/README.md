# Accessibility of OG Doc

Target: EN 301 549 V3.2.1 / WCAG 2.1 AA in all six web apps, plus the A/AA criteria new in WCAG 2.2.
Generated PDFs follow EN 301 549 chapter 10. See
[ADR 0286](../adr/0286-accessibility-en-301-549-wcag-21-aa-scoping.md).

| File | What it holds |
|---|---|
| [`patterns.md`](patterns.md) | How the apps meet the criteria: dialogs, focus, landmarks, status messages, forms, keyboard, contrast, size, motion |
| [`criteria.json`](criteria.json) | Every criterion and EN clause with its status, check and evidence per app and for the PDFs; source of the statement (P105-S25) |
| [`selbstbewertung.md`](selbstbewertung.md) | The self-assessment: every criterion per app and for the PDFs, with evidence or reason; generated from the catalogue (P105-S26) |
| [`pruefanleitung.md`](pruefanleitung.md) | The German test guide for test bodies and buyers: the `a11y-demo` environment, accounts, assistive technology, tasks per app (P105-S26) |
| [`erklaerung.md`](erklaerung.md) | The statement as a template for operators, generated from the catalogue (P105-S25) |
| [`../help/`](../help/) | The in-app help per app, source of `/hilfe/` and the tagged `/hilfe.pdf` (P105-S25) |
| [`known-findings.json`](known-findings.json) | Failures of the browser check that are known and assigned to the session that fixes them |

**The check:**
- `scripts/a11y-check.sh [--app <app>] [--quick]` runs against the running stack;
- the report goes to `.test-results/a11y/`;
- the catalogue test is `cd tools/a11y-check && npm test`;
- `npm run generate` there rebuilds the statement and help, `scripts/build-help-pdf.sh` the help PDFs.

**Operators:** [`../operations/accessibility.md`](../operations/accessibility.md).

**Not a certification.** Conformance is a self-assessment until an independent test confirms it. The
statement will say „teilweise vereinbar" until then.
