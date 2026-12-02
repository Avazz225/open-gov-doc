# 0286 — Accessibility to EN 301 549 / WCAG 2.1 AA in all web apps, with help, tagged PDFs and a statement — scoping

**Status:** accepted (P105-S17, scoping only; the build is P105-S18 to P105-S26)

## Context

Phase 105, candidate 4. P103-S5's tender research found accessibility to be a knock-out at federal and
state level:
- BITV 2.0 § 3 covers „elektronische Aktenführung";
- BFIT-Bund's procurement modules make EN 301 549 conformance an A-criterion and weight accessibility at
  20–40 % of the quality score;
- self-assessments „ersetzen keinen Nachweis": an independent test report is required;
- NRW wants BITV evidence per release.

OG Doc has accessibility passes but no conformance target, no statement, and no way to show either.

**User decisions this session:**
- **Scope: all six web apps, fully.** user-ui, admin-ui, reviewer-ui, migration-console,
  process-designer and office-addin are each audited and brought to the target. This includes the BPMN
  canvas of the process designer.
- **Target: claim WCAG 2.1 AA (EN 301 549 v3.2.1), and meet 2.2 too.** The statement claims WCAG 2.1 AA,
  which tenders reference today. The new A/AA criteria of WCAG 2.2 are met as well and named in the
  statement as additionally met, so v4 of EN 301 549 needs no second pass. Those criteria are 2.4.11 focus
  not obscured, 2.5.7 dragging, 2.5.8 target size, 3.2.6 consistent help, 3.3.7 redundant entry and 3.3.8
  accessible authentication.
- **Help: HTML help inside the apps.** A short accessible user manual for user-ui and admin-ui, with a
  chapter on keyboard use, plus a tagged PDF built from the same source. The other apps get a short help
  page.
- **Generated PDFs are made accessible.** PDFs OG Doc itself produces are tagged, with language, title and
  reading order. This covers the export history sheet, separator sheets, reports and form letters.
  Uploaded documents stay as they are (the existing warning, ADR 0119/0136).

## What exists

- **Earlier passes:**
  - ADR 0119: badges never rely on colour alone, gender-neutral wording, a tagged-PDF warning on export.
  - ADR 0135: audit of the other apps; high-contrast fixes.
  - ADR 0137: `jest-axe` in user-ui (10 test files) and admin-ui (5), in jsdom with `color-contrast` off.
  - ADR 0136: PDF/UA tags kept on export.
  - ADR 0236: no veraPDF/JVM; a heuristic `pdf_accessibility_issues` (MarkInfo, Lang, Figure alt) exists
    in rendering-service.
  - ADR 0238: narrow-width patterns, every page checked at 390 px.
- **Themes:** light, dark and high-contrast in every app except office-addin, which follows Office.
- **Language:** `<html lang>` follows the chosen locale in every app.
- **Not there:**
  - `eslint-plugin-jsx-a11y`;
  - `prefers-reduced-motion` handling (one place in admin-ui);
  - a consistent focus style (`focus-visible` in one file per app);
  - skip links in office-addin.
  - **Apps without any axe test:** reviewer-ui, migration-console, process-designer, office-addin.
  - **Not done anywhere:** a keyboard concept, a manual audit, a statement, a feedback mechanism, help
    pages.
- **Generated PDFs:**
  - reportlab output (history sheet, separator sheet, watermark/redaction pages, reports) is untagged;
  - form letters come from LibreOffice.
- **Not web:** the LibreOffice extension (`apps/libreoffice-addin`) is a Python UNO extension in
  LibreOffice's own dialogs. It is out of this candidate's web scope and covered by LibreOffice's toolkit;
  the statement names it.

### Baseline: axe-core in Chromium

The run used WCAG 2.0/2.1 A/AA rules, colour contrast included, against the running apps at 1400 px in
the light theme. It covered:
- login and start page of every app;
- 13 user-ui panes;
- 12 admin-ui pages;
- office-addin.

| App | Findings |
|---|---|
| user-ui | `color-contrast` (login illustration labels, the „fällig" warn badge); `nested-interactive` on the document tabs (`#dv-tab-*`, a close button inside the tab) |
| admin-ui | `color-contrast` on the `.badge.down` inside buttons (user list, 25 nodes); `select-name` on the reports filters (3 selects without a name) |
| reviewer-ui | `color-contrast` on the login illustration tabs |
| process-designer, migration-console, office-addin | none |

axe finds roughly a third of the WCAG criteria. The rest needs manual checks: keyboard operation and
order, focus visibility and management, names/roles/states as a screen reader hears them, status
messages, reflow at 320 px, text spacing, zoom, motion, and the non-text parts of the canvas. The low
count shows that the basics are sound; it is not evidence of conformance.

## Decision 1 — What is claimed, against what

**Standard:** EN 301 549 v3.2.1. The clauses that apply:
- **9 (web):** WCAG 2.1 A and AA, all six apps.
- **10 (non-web documents):** the PDFs OG Doc generates, and the PDF of the manual.
- **11.7 and 11.8 (user preferences, authoring tools):**
  - OG Doc respects system colour, contrast and motion settings;
  - where OG Doc creates content (form letters, exports, annotations), the output can be accessible:
    tagged PDFs, alternative texts where content is drawn.
- **12 (documentation and support):** the help is accessible and describes the accessibility features;
  the feedback contact is in the apps.

**Plus the six A/AA criteria new in WCAG 2.2**, met and named separately.

**Out of scope, stated as such:**
- documents users upload (their accessibility is the author's; OG Doc warns);
- the LibreOffice extension's native dialogs;
- Keycloak's own pages. They appear only for SAML first-login and Kerberos fall-back. They are checked,
  and fixed where the OG Doc theme controls them; what Keycloak renders itself is named.

**The statement says „teilweise vereinbar"** until an independent test has confirmed it. OG Doc never
calls itself certified. A self-assessment is input for the independent test, not a substitute
(BFIT-Bund).

## Decision 2 — How conformance is checked and kept

- **A criteria catalogue as data** (`docs/accessibility/`): every WCAG 2.1 A/AA criterion plus the 2.2
  additions, and the EN 301 549 clauses 10–12 that apply. For each one and per app:
  - status: met, not applicable, partly met with reason;
  - how it was checked: automated, keyboard walk, accessibility tree, visual;
  - the evidence.
  A test keeps it complete, like the xdomea matrix (ADR 0285). The statement and the self-assessment are
  generated from it.
- **Automated, in a real browser:** `scripts/a11y-check.sh` runs Playwright with axe-core against the
  compose stack.
  - **Coverage:** every app, its main pages and states (open dialogs, menus, panes), in light, dark and
    high-contrast, at 1400 and 320 px (the WCAG 1.4.10 reflow width). Colour contrast stays on, since
    that is the point of a real browser.
  - **Two extra probes:** a text-spacing probe (1.4.12, injected CSS) and a 200 % zoom probe.
  - **When it runs:** in every session's live check and at the phase close, beside the regression. It
    needs the running stack, so it is not part of the jsdom unit runs.
  - **Unit layer:** the jsdom `jest-axe` tests stay; new components get one.
- **Keyboard walk, scripted:** the same script tabs through each page and records:
  - the focus order;
  - that every focused element is visible and not hidden by sticky bars (2.4.7, 2.4.11);
  - that focus returns to its trigger after a dialog closes.
  This replaces guessing with a reproducible list per page.
- **Names, roles and states:** Playwright's accessibility snapshot (`ariaSnapshot`) of key views, kept as
  reviewed expectations. It is what a screen reader is given. A real NVDA/JAWS run belongs to the
  independent test; the test environment (Decision 6) prepares it.
- **Lint:** `eslint-plugin-jsx-a11y` in every React app, in its recommended set; existing findings are
  fixed, not silenced.
- **Shared patterns, not per-page patches:**
  - focus style token;
  - skip link;
  - dialog with focus trap and return;
  - live region for status messages (4.1.3);
  - reduced motion;
  - 24 px target size (2.5.8).
  Each app has its own `globals.css`, so the patterns are written once per app from one specification
  in `docs/accessibility/patterns.md`.

## Decision 3 — Keyboard concept and dragging

- **Everything by keyboard, nothing by keyboard trap.** Lists and trees follow the WAI-ARIA authoring
  practices: arrow keys inside a widget, Tab between widgets. Shortcuts are documented in the help, and
  single-key shortcuts can be switched off (2.1.4).
- **Every drag has a non-drag way** (2.5.7):
  - moving documents/folders in the explorer and folder tree gets „Verschieben nach …";
  - reordering in admin lists gets „nach oben/unten" buttons, as the layout designer already has;
  - drawing annotations and redaction areas get a keyboard mode (arrow keys move and resize a selected
    area, Enter places it) or a form with coordinates.

## Decision 4 — The process designer

- **bpmn-js canvas:**
  - its keyboard module is switched on (selection, move with arrows, copy/paste, delete, undo);
  - the canvas gets a name and an instruction;
  - the properties panel (HTML) is audited like any form.
- **A conforming alternative view: „Ablauf als Liste".** An HTML editor of the process: elements in
  order, their type, name and outgoing flows. It can add, rename, connect and delete elements and opens
  the same properties panel. It edits the same BPMN model, so either view can be used and both stay in
  sync.
- **Why both:** a canvas is not made fully screen-reader usable by labels alone. WCAG's conformance
  requirement allows a conforming alternate version reachable from the canvas.
- **dmn-js decision tables** are HTML tables. They are audited directly.

## Decision 5 — Help, statement and feedback

- **Help:**
  - one Markdown source per app in the repository (`docs/help/<app>/`), rendered into the app at build
    time as HTML pages („Hilfe" in the account menu, `?` shortcut);
  - user-ui and admin-ui get a short manual: the main tasks, keyboard use, themes and zoom, and the
    accessibility features. The other apps get one page each;
  - a tagged PDF of each manual is built from the same source through rendering-service's LibreOffice
    (tagged export), checked with `pdf_accessibility_issues`.
- **Statement („Erklärung zur Barrierefreiheit"):**
  - a German template following the EU model statement (Durchführungsbeschluss (EU) 2018/1523) and
    BITV 2.0 § 7;
  - the product part (conformance status, what is not yet accessible and why, alternatives) is
    generated from the catalogue;
  - the operator fills in the publishing body, contact and the conciliation body (Schlichtungsstelle).
- **In every app:**
  - a page „Barrierefreiheit" linked from the login page and the account menu;
  - it shows the statement and the **feedback mechanism**: a contact (e-mail and/or URL) the operator
    sets in admin-ui. It is stored in config-service and exported with the configuration.

## Decision 6 — Generated PDFs and the test environment

- **Generated PDFs:**
  - history sheet, separator sheet, reports and the help PDF become tagged, with `/Lang`, a title shown
    in the window, a logical structure and reading order, and alternative texts for drawn marks;
  - form letters are exported by LibreOffice with tagged PDF on;
  - stamps and watermarks on top of a tagged document keep its tags (ADR 0136) and are marked as
    artifacts.
  - **How to tag:** reportlab can't tag. The session chooses between rendering through LibreOffice
    (already in rendering-service) and a pure-Python tagging library, under ADR 0236's constraint of no
    JVM.
  - **Check:** `is_tagged_pdf` + `pdf_accessibility_issues`. The operator path to veraPDF stays as
    ADR 0236 describes.
- **Test environment for buyers and the independent test:**
  - a compose profile `a11y-demo` with seeded, realistic content (folders, documents with versions,
    annotations, a workflow task, a case) and demo accounts per role;
  - a German test guide: which pages, which tasks, with NVDA/JAWS on Windows and Orca on Linux, and the
    keyboard shortcuts;
  - the self-assessment generated from the catalogue.

## Sessions

- **P105-S18 — Harness and catalogue.**
  - `scripts/a11y-check.sh` (Playwright + axe in every app, themes, 1400/320, keyboard walk, text spacing,
    zoom);
  - the criteria catalogue with its test;
  - `eslint-plugin-jsx-a11y` everywhere;
  - `docs/accessibility/patterns.md`;
  - the baseline findings fixed: contrast, nested tab controls, unnamed selects.
- **P105-S19 — user-ui I: shell and patterns.**
  - landmarks, skip link, focus style, dialogs with focus trap and return, live regions, reduced motion,
    target size;
  - icon rail, panes, document tabs, menus.
- **P105-S20 — user-ui II: content.**
  - explorer and tree with keyboard and „Verschieben nach …";
  - document view and preview, annotations and redaction by keyboard;
  - upload, search, forms, tables, error messages (3.3.x);
  - reflow 320, text spacing, zoom 200 %; the share page.
- **P105-S21 — admin-ui.** Audit and fixes across the 75 components with the shared patterns: forms,
  tables, reordering, wizards, the Aussonderung and directory pages, the login.
- **P105-S22 — reviewer-ui, migration-console, office-addin.** Audit and fixes; axe and keyboard tests;
  office-addin inside the Office task pane (its own theme from Office, skip link, focus).
- **P105-S23 — process-designer.** bpmn-js keyboard, canvas labelling, properties panel, dmn-js tables, and
  the „Ablauf als Liste" alternative view in sync with the canvas.
- **P105-S24 — Generated PDFs.** Tagging for history sheet, separator sheet and reports; form letters
  tagged by LibreOffice; artifacts for stamps; checks.
- **P105-S25 — Help, statement, feedback.**
  - HTML help in all apps from Markdown, with keyboard chapters;
  - the tagged help PDF;
  - the „Barrierefreiheit" page with the feedback contact (admin setting, config export);
  - the statement template generated from the catalogue;
  - Keycloak theme check.
- **P105-S26 — Test environment and close.**
  - profile `a11y-demo` with seeded data and demo accounts;
  - the German test guide; the generated self-assessment;
  - a full `a11y-check` across every app with the catalogue complete;
  - operator docs, skill recipe, full regression. Candidate 4 closed.

## Consequences

- **Apps:**
  - every app gains a lint rule set and an end-to-end accessibility check that later sessions must keep
    green;
  - new UI work must follow `patterns.md`.
- **Process designer:** it gets a second, list-based editor. BPMN changes must work in both views.
- **Statement:** a statement becomes part of what an installation publishes. The operator owns its
  contact data and its publication.
- **Organisational, not software (recorded so it isn't lost):**
  - the independent BITV/EN 301 549 test report;
  - publishing the statement;
  - a support process for feedback;
  - re-testing per release where a buyer requires it (NRW).
- **Not decided here:**
  - WCAG 2.2 as the claimed standard (it follows EN 301 549 v4);
  - accessibility of uploaded documents beyond the warning;
  - the LibreOffice extension's dialogs;
  - a native mobile client.
