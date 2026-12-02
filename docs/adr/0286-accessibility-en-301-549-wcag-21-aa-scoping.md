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

## Built in P105-S18 — harness, catalogue, lint, baseline fixes

- **`scripts/a11y-check.sh`** (`tools/a11y-check/`: Playwright 1.48 and axe-core 4.13, like the apps).
  - **Views per app:**
    - user-ui: login, start, upload dialog, an opened document, every rail pane;
    - admin-ui: login and every page of its navigation;
    - the other apps: login and start.
  - **Checks:**
    - axe with WCAG 2.0/2.1/2.2 A+AA in light, dark and high contrast at 1400 px, and light at 320 px;
    - reflow at 320 px and at the 200 % zoom width;
    - a Tab walk: indicator, including on `::before`/`::after`; visibility; traps, where date/time
      inputs may take several Tabs;
    - probes for focus covered by other content and for clipped text under WCAG text spacing.
  - **Output:** `.test-results/a11y/a11y-report.{json,md}`. Exit 1 on a failure.
  - **Known findings:** `docs/accessibility/known-findings.json` lists them, each with the session that
    fixes it. They are reported as „bekannt" and don't fail the run; entries no longer seen are named.
  - **Refinements found while building it:**
    - focus is recognised per element, not by its text (many „Details" buttons);
    - the blur-and-refocus comparison is skipped for date/time inputs, since it resets them to their
      first part;
    - decorative `aria-hidden` illustrations are left out of the text-spacing probe.
- **Catalogue** `docs/accessibility/criteria.json`:
  - the 50 WCAG 2.1 A/AA criteria and the 6 new in 2.2, each with title, level, EN clause (9.x and 10.x)
    and check type;
  - per target (six apps, generated PDFs) a status: offen, erfüllt with evidence, teilweise or
    nicht_anwendbar with a reason;
  - plus EN 301 549 clauses 5.2–5.9, 11.7, 11.8.x and 12.x;
  - `npm test` in `tools/a11y-check` keeps it complete.
  - **Set so far:**
    - 1.2.x not applicable (no own media);
    - 3.1.1 met in all apps;
    - 2.1.1 and 2.5.7 partly in user-ui (drawing, dragging; S20) and 2.5.7 partly in process-designer
      (S23);
    - 5.3 not applicable, 5.9 met.
- **Lint:** `eslint-plugin-jsx-a11y` (6.10.2) recommended in all six apps.
  - **One wider option:** `tabIndex` allowed on `group`/`separator`.
  - **Findings fixed:** user-ui 45, admin-ui 1. Three tracked exceptions remain on user-ui's pointer
    drawing surfaces until S20.
  - **Learned:** jsx-a11y's per-element exceptions name tags, not roles. So a dialog's and a splitter's
    key handling is attached as a native listener.
- **Patterns** `docs/accessibility/patterns.md`: dialogs, focus, skip link and landmarks, status messages,
  forms and errors, keyboard and dragging, colour and contrast, size, motion, reflow, images. It is the
  specification; criteria.json says where an app doesn't meet it yet.
- **Fixed, user-ui:**
  - **`ModalDialog`:** all nine modals; until now none closed on Escape or managed focus (2.1.2, 2.4.3).
  - **Document tabs:** own dockview tab without a nested button; Delete closes, announced by
    `aria-keyshortcuts`; a 2 px focus ring instead of dockview's faint 1 px one.
  - **Splitter:** usable by keyboard, before only focusable.
  - **Fields revealed by an action:** `focusOnMount` instead of `autoFocus`; unnamed new-folder and rename
    fields named.
  - **Smaller:** the upload checkbox has a 24 px target; the workspace switcher fits at 320 px.
- **Fixed, admin-ui:**
  - reports: labelled schedule fields, wrapping rows;
  - fleet management: wrapping row.
- **Shared colours** (all apps):
  - `--dms-success` #16a34a → #166534 (2.4:1 → 5.1:1 on its tint);
  - `--dms-danger` #b91c1c → #991b1b in light, #f87171 → #fca5a5 in dark;
  - `--dms-warn` #a16207 → #854d0e (user-ui, admin-ui);
  - illustration text #7a7a7d → #6b6b70.
- **Checks:** lint without errors in all six apps; tsc green; vitest user-ui 383 (+4: ModalDialog, splitter, tab
  close by Delete), admin-ui 479; catalogue test 4.
  - **Browser check, first full run:** 21 failures:
    - admin-ui: contrast of the success/danger badges;
    - user-ui and admin-ui: reflow at 320 px;
    - the faint focus ring of the document tabs;
    - a 16 px checkbox;
    - two tool artefacts on date inputs.
  - **After the fixes:** reviewer-ui, migration-console, process-designer and office-addin 0 failures;
    user-ui and admin-ui 0 failures (run of P105-S19), with the reports reflow known for S21.

## Built in P105-S19 — user-ui shell and patterns

- **Shell** (`DocumentWorkspace`):
  - skip link „Zum Inhalt springen" as the first focusable element, to `<main id="main" tabIndex={-1}>`;
  - `<header>` with the h1 and the account menu; the icon rail and breadcrumbs were already named
    `<nav>`s.
  - **Page title** per view („Suche – OG Doc") and on the login page („Anmeldung – OG Doc"). The branding's
    product name replaces „OG Doc".
  - **Live region:** a polite region announces a view change („Ansicht: Suche"), since focus stays on the
    rail button.
- **Global CSS:**
  - one `:focus-visible` ring (2 px `--dms-accent`, fields inside their border). It outranks the
    components' tinted `focus:ring` utilities, whose colour can fall below 3:1;
  - a `prefers-reduced-motion` rule collapsing animations and transitions.
- **Menus:**
  - `ContextMenu` follows the WAI-ARIA menu pattern: first item focused, arrows wrapping past disabled
    items, Home/End, Escape and Tab close, focus back to the opener;
  - the menu key and Shift+F10 already fire `contextmenu` on the focused row. `menuPosition` opens the
    menu below the focused element instead of at (0,0);
  - „Weitere Aktionen" gets `aria-haspopup="menu"`/`aria-expanded`;
  - the account menu, a panel of settings, is a disclosure and lost its `aria-haspopup`.
- **Not changed, deliberately:**
  - the icon rail keeps `title` as the buttons' name: an additional `aria-label` duplicated the
    names of the views and made them ambiguous;
  - headings: every pane starts with an h2 below the view's h1; Search and the explorer are named by the
    h1, and the explorer's panels come in S20.
- **Harness refinements:**
  - a 240 s limit per view; a slower view is a failure and the page is replaced;
  - in long lists axe checks the first 50 rows. A dev-stack user list with test leftovers had 35,000
    nodes and 62 s per axe run, 24 s without the repeated rows;
  - collapsed admin navigation groups are opened before collecting pages.
  - **Coverage depends on the account:** admin pages need the account's capabilities, so S21 runs with an
    account holding every admin role (`A11Y_USER`).
- **Catalogue (user-ui):**
  - met: 2.4.1, 2.4.2, 2.4.7 and 2.1.2;
  - partly: 4.1.3 (announcements and existing status roles; the content's messages in S20).
- **Checks:** user-ui vitest 386 (+3: menu by keyboard and its position, skip link/landmarks/title/
  announcement), lint without errors, tsc green. Browser check user-ui and admin-ui: 0 failures, 1 known
  (reports reflow, S21). Its text-spacing probes now skip visually hidden elements. Two real probes
  remain for S20: dockview's own live region speaks English, and the explorer split view may clip
  under text spacing.

## Built in P105-S20 — user-ui content

- **dockview in German (3.1.2):** its live region and the keyboard-docking narration took English
  defaults („Metadaten opened"). Its `messages` option now gets every string from the i18n files
  (`dockviewMessages`, positions included).
- **„Verschieben nach …" (2.5.7):**
  - before, folders moved only by dragging in the explorer or the folder tree; documents can't be moved
    in user-ui at all;
  - the folder's context menu opens `MoveFolderModal`: walk the tree with buttons and move with „Nach
    „X" verschieben";
  - the folder itself is not offered; its current parent is disabled.
- **Drawing without a pointer (2.1.1, 2.5.7)** — `AreaForm`, a form with left/top/width/height in percent
  of the page, previewed on the page while valid:
  - **redaction:** a disclosure „Bereich ohne Maus festlegen" adds a region;
  - **annotations:**
    - area and note place through the same form (a note by position only);
    - **highlighting:** a typed phrase is searched in the page's OCR words (`findPhrase`: case and
      punctuation ignored, first match) and marked with its quote.
  - **The drawing surfaces** are now `role="presentation"`, a pointer convenience over the form. The
    three tracked lint exceptions are gone.
- **Folder tree:** a named `<nav>` (aria-label isn't allowed on a plain `div`); the toggles carry
  `aria-expanded`.
- **Messages (4.1.3):**
  - all `{…Error && …}` spots checked; two lacked `role="alert"` (search, page loading);
  - the search announces its outcome („3 Treffer", „Keine Treffer.") through status regions that exist
    before their text.
- **Judged:** the explorer split view under WCAG text spacing doesn't clip. The list scrolls inside its
  pane, so the probe was a false alarm.
- **Catalogue (user-ui):** 2.1.1, 2.5.7, 3.1.2 and 4.1.3 met.
- **Checks:** user-ui vitest 393 (+7: AreaForm, findPhrase, MoveFolderModal, dockview texts, keyboard
  highlight and area, German announcement); lint without errors, tsc green.
  - **Browser check user-ui** (16 views, three themes, 320 px, Tab walk): 0 failures.
  - **Probes:** 4, all the dockview split view under text spacing, judged by a screenshot as a false
    alarm (the panes scroll inside, nothing is cut off).
  - The skip link shows at the top left on focus.

## Built in P105-S21 — admin-ui

- **Coverage:** the browser check ran with users-admin temporarily holding all 37 `domain-admin-*`
  roles. It covered 45 pages instead of 17; the run before found 11 failures the smaller account
  couldn't see.
- **Shell** (`AdminShell`):
  - skip link, `<header>`, `<main id="main" tabIndex={-1}>`;
  - page title „<Seite> – OG Doc Administration". Next's route announcer reads it on client
    navigation, so no own live region is needed.
  - The drawer (`NavDrawer`) already followed the dialog pattern.
- **Global CSS** (as user-ui since S19): `:focus-visible` ring, reduced motion, plus three rules for both
  apps:
  - radios and checkboxes 16 px with 4 px margin (2.5.8; the structure page's were 13 px);
  - headings break long German compounds (1.4.10; „Dokumentenaufkommen" was the reports page's 17 px);
  - scrolling boxes are the containing block of their absolute children.
- **The sr-only overflow:** a visually hidden „Aktionen" header text (`sr-only`, `position: absolute`)
  in a wide table took the page as its containing block. It escaped the table's scroll box and widened
  the page by up to 327 px (storage quotas, signatures). `.dms-scroll-x` (shared layout CSS),
  `.overflow-x-auto`/`.overflow-auto` and `.storage-quota-table` are now `position: relative`.
- **Scroll containers:** the 14 horizontally scrolling table boxes are focusable, named groups (axe
  `scrollable-region-focusable`).
- **Labels and messages:**
  - visible labels where a placeholder was the only one (audit-trace override, forensic-trace and report
    filters); the deletion-reason field named;
  - one error without `role="alert"`, three short results with `role="status"`.
- **Reflow:** the rows of the deletion-reason catalogue and the query console wrap.
- **Contrast:** `--dms-accent` #2563eb → #1d4ed8. White on a primary button at its 90 % hover opacity
  was 4.3:1.
- **Harness:** line-clamped text counts as deliberate truncation in the text-spacing probe.
- **Catalogue (admin-ui):** 1.4.3, 1.4.10, 2.1.2, 2.4.1, 2.4.2, 2.4.7, 2.5.8, 3.3.2 met; user-ui 1.4.10
  met.
- **Checks:** admin-ui vitest 480 (+1 shell), lint without errors, tsc green.
  - **Browser check with every admin role:** 11 failures at first, then 2 (the sr-only overflow), then
    0 failures and 0 probes on all 45 pages.
  - The temporary roles were removed; users-admin is back at [3, 722, 723].

## Built in P105-S22 — reviewer-ui, migration-console, office-addin

- **reviewer-ui and migration-console** share one shell pattern:
  - skip link „Zum Inhalt springen"; `<header>` with a named `<nav>` („Hauptnavigation");
    `<main id="main">`;
  - **`aria-current="page"` on the active tab.** Before, the active tab was marked only visually (bold
    and underline), so a screen reader didn't know where the user was (1.3.1, 4.1.2).
  - **Page title** from the active tab („Freigaben – OG Doc Reviewer", „Importläufe – OG Doc
    Migrations-Konsole").
- **office-addin:** its task-pane shell has `<header>` and `<main id="main">`. It has no skip link: the
  header holds one name and one button above the content. The add-in follows Office's colour scheme,
  as before (ADR 0135).
- **Global CSS** in all three, as in user-ui and admin-ui: focus ring, reduced motion, heading breaks,
  24 px radio/checkbox targets, scrolling boxes containing their absolute children.
- **Headings in flex rows:** in all five apps headings get `min-width: 0`. As a flex item a heading
  otherwise keeps its longest word's width, and the break never applies; „Gepaarte Installationen"
  beside a button pushed the page 33 px wide.
- **Scroll containers:** the eight horizontally scrolling table boxes (reviewer-ui 4, migration-console
  5) are focusable, named groups.
- **Messages:** one success message without a role (`InstanceDetail`) gets `role="status"`. No errors
  without a role, no placeholder-only fields, no dialogs of their own.
- **Harness:** for these apps (and process-designer) it now visits every page of the main navigation,
  not only login and start.
- **Checks:** reviewer-ui 73 (+1), migration-console 31 (+1), office-addin 23; lint without errors, tsc
  green.
  - **Browser check:** one failure at first („Gepaarte Installationen" heading, 33 px at 320 px), then 0
    in all three apps across every tab.
  - **A control run of user-ui and admin-ui** after the heading change: 0 failures over 62 views (4
    probes: the known dockview split view).

## Built in P105-S23 — process-designer

- **„Ablauf als Liste"** (`ProcessListView`), the conforming alternative to the canvas (Decision 4):
  - **What it shows:** the steps in flow order (breadth-first from the start events, unreachable steps
    after), each with its type, name and outgoing connections.
  - **What it edits:** rename, open the properties panel (selects the element), delete, remove a
    connection, add a step of a common type after another one (`autoPlace.append`), connect two steps
    (checked with `bpmnRules.canConnect`).
  - **One model:** it edits the same bpmn-js model through its services, so canvas and list never differ
    and every change is undoable on the canvas.
  - **Undo steps:** adding a step with a name takes two (place, name).
  - **Announcements:** outcomes in a status region, errors in an alert.
  - **The switch:** „Zeichenfläche | Ablauf als Liste" as `aria-pressed` buttons. The canvas stays
    mounted, and bpmn-js measures it again (`canvas.resized()`, fit to viewport) when it is shown.
- **Canvas:**
  - the focusable SVG gets `role="application"`, the name „BPMN-Zeichenfläche" and a visible keyboard
    hint (Strg+F, E, R, Entf, arrows, Strg+Z; creating and connecting in the list);
  - its single-key shortcuts only work while it has focus (2.1.4);
  - the palette's icon font (`bpmn-embedded.css`) was never loaded, so the palette showed empty buttons.
    It is loaded now.
- **German for the libraries (3.1.2):** bpmn-js, bpmn-js-properties-panel and dmn-js speak through one
  `translate` service; `lib/bpmn-translate.ts` replaces it. It covers:
  - palette, context pad and replace menus;
  - the panel's groups, its type header and the most-used fields;
  - the DMN table.
  - **Rarer texts stay English**, so 3.1.2 is partly met.
  - **dmn-js:** it takes the module per view (`drd`, `decisionTable`, `literalExpression`) and ignores
    `additionalModules` under `common`.
- **Pages:**
  - skip link in `RequireAuth` (all pages);
  - `<header>` with an h1 and `<main id="main">` on both designers, page titles from the definition's
    name;
  - list tabs with `aria-pressed`;
  - save messages in `role="status"`;
  - nine `<Link><button>` nestings replaced by links styled as buttons.
- **All six apps:** the focus rule also covers `[contenteditable]` and `role="textbox"` (the DMN name
  field had no visible focus).
- **Judged probes:**
  - text spacing on the canvas SVG: a picture of the process, whose text alternative is the list;
  - „focus obscured" on the DMN column edit buttons: a transparent drag handle overlaps them, while the
    button and its ring stay fully visible.
- **Catalogue (process-designer):**
  - met: 1.4.3, 2.1.1 (conforming alternative), 2.1.4, 2.4.1, 2.4.2, 2.4.7, 2.5.7;
  - partly: 3.1.2, 4.1.2.
- **Checks:** process-designer vitest 70 (+5: list view with a stand-in modeler, translation, designer
  modules); lint without errors, tsc green.
  - **Live with the real bpmn-js:** by keyboard, „Antrag prüfen" and „Erledigt" were added after the
    start and connected; the canvas showed them; Strg+Z on the canvas undid them.
  - **Browser check process-designer** (lists, designer in both views, DMN designer): 0 failures, 3
    judged probes.
  - **Control run after the focus-rule change:** user-ui, reviewer-ui, migration-console and office-addin
    0 failures (26 views); admin-ui quick run 0.

## Built in P105-S24 — generated PDFs

- **How to tag:** LibreOffice, not a new library (Decision 6, no JVM per ADR 0236).
  - **Source:** semantic HTML (heading, paragraphs, tables with `<th scope="col">`, images with `alt`) is
    converted with `UseTaggedPDF` and `DisplayPDFDocumentTitle`.
  - **Result:** in the container this gives Document/H1/P/Table/TR/TH/TD/Figure.
  - **`tagged_pdf.finalize`** then sets `/Lang`, the shown title and `/MarkInfo`.
  - **Not exposed:** generic HTML conversion isn't offered as an endpoint. LibreOffice's HTML import
    could load what markup points at, so rendering-service builds and escapes all HTML itself.
- **The pages, now tagged and German** (`tagged_pdf.py`):
  - the export history sheet (it was English: „Export history", „Timestamp");
  - the folder export's table of contents (was „Table of contents");
  - the separator sheet: heading, the QR code and the Code 128 as figures with alternative text. The
    Code 128 is drawn with PIL from reportlab's bar decomposition, since reportlab's raster renderer
    isn't installed. ocr-service still reads both codes;
  - reports through the new `POST /render/report-table` (title, columns, rows; cells escaped), with
    German titles and column labels. CSV keeps its technical column names.
- **Fallback:** each page falls back to its old reportlab version if LibreOffice fails, so an export,
  sheet or report never breaks over it. That page is then untagged, as before.
- **Office conversions** (renditions, form letters) are now tagged by default. A letter gets its
  template's title (core properties, else file name) and keeps its language.
- **Exports:**
  - **Merging:** a tagged history sheet is merged with the document's structure tree through
    `_merge_struct_trees` (as in the folder export, ADR 0158); an untagged one takes the old
    `clone_from` path;
  - **Language and title:** the document's `/Lang` is kept (German otherwise), and the export gets the
    document's title, the folder export „Ordnerexport";
  - **Footer and stamps:** page numbers read „Seite i von n" (was „Page i/n") and are artifacts, like
    stamps (`/Artifact BMC … EMC`, PDF/UA 7.1).
- **Two findings along the way:**
  - **Bookmarks:** LibreOffice turns headings into bookmarks. Generated pages export without them, so a
    folder export's bookmarks stay one per document; converted documents keep theirs.
  - **Language:** soffice ran in the container's „C" locale, so every document without its own
    language came out en-US. `DMS_LIBREOFFICE_LOCALE` (default `de_DE.UTF-8`) now sets the default.
- **uv workspace:** `tools/a11y-check` (Node, from S18) matched the `tools/*` member glob and broke
  `uv sync`, and with it `scripts/run-tests.sh`, until this first Python run since then. It is excluded
  now, like `libs/dms-ui`.
- **Compose/Helm:** reporting-service gets `DMS_RENDERING_SERVICE_BASE_URL` and rendering-service among
  its dependencies.
- **Catalogue (pdf):** 1.1.1, 1.3.1, 1.3.2, 1.4.3, 2.4.2, 3.1.1 met.
- **Checks:**
  - **New tests:** rendering-service (tagged sheets, merge, artifacts, report endpoint, letter tags);
    reporting-service (the call with German labels and the fallback).
  - **Suites:** rendering 140, reporting 83.
  - **Live, every generated PDF:** separator sheet, report (directly and through reporting-service),
    document export with history, folder export, letter path. All tagged, `pdf_accessibility_issues`
    without findings, `/Lang` de-DE, titled; ocr-service reads both separator codes.

## Built in P105-S25 — help, statement, feedback

- **One source, three outputs:** `tools/a11y-check/generate.mjs` (`npm run generate`; `--check` fails on
  a stale file, a test keeps it current) writes:
  - from `docs/accessibility/criteria.json`: `libs/dms-a11y/statement.generated.ts` (the product part)
    and `docs/accessibility/erklaerung.md` (the operator template);
  - from `docs/help/<app>.md` (one file per app, not a folder as Decision 5 said): `help.generated.ts`
    and `help-html/<app>.html`.
  - **Markdown:** only a small subset (headings, paragraphs, lists, tables, bold, `keys`, links). The
    text is escaped first, so the help can't carry markup of its own.
- **`libs/dms-a11y`:** `AccessibilityStatement`, `HelpContent` and `usePageTitle`, shared by the six
  apps like `libs/dms-showcase` (relative imports, `COPY` in every Dockerfile; excluded from the uv
  workspace).
- **Pages in every app:**
  - `/hilfe/` and `/barrierefreiheit/`, both open without signing in;
  - linked at the same place in each app: under the login form and in the account menu (in the
    office-addin, under the task pane). That meets 3.2.6;
  - in the office-addin, `OfficeGate` lets both pages through, so they open in a plain browser tab.
  - **Deviation:** no `?` shortcut. A one-character shortcut collides with typing (2.1.4); the link is
    enough.
- **Help PDF:**
  - `scripts/build-help-pdf.sh` converts each help page with the running rendering-service's
    `tagged_pdf.html_to_tagged_pdf` into `apps/<app>/public/hilfe.pdf` (served as `/hilfe.pdf`);
  - it fails on any `pdf_accessibility_issues` finding;
  - all six PDFs are tagged, `/Lang` de-DE, titled „Hilfe – <App>".
- **Statement:**
  - German whatever the interface language (BITV 2.0 § 7);
  - the product part comes from the catalogue per app, plus the PDF findings and a note on uploaded
    documents;
  - the operator part is filled in live.
- **The operator part:**
  - **Where it lives (deviation):** registry-service, table `accessibility_config`, beside branding,
    not config-service (Decision 5).
  - **Why:** like branding it is installation data read before login. config-service carries it in
    the configuration export as the new category `accessibility_config` (export, import, compare).
  - **API:** `GET /installation/accessibility` is ungated and public at the gateway, also during
    maintenance; barriers must be reportable then too. `PUT` needs `admin.object_config`, the e-mail
    and URLs are validated, and blank fields are stored as empty.
  - **admin-ui:** the page „Barrierefreiheit" under Compliance. It needs an e-mail address or a form
    URL and links to the published statement.
- **Keycloak login page** (the SSO flow; the apps' own login forms were already checked):
  - **Before:** the default theme, English, `<html>` without `lang` (axe: `html-has-lang`), title
    „Sign in to dms".
  - **Fix:** auth-service's bootstrap now turns on the realm's internationalization (de default, en
    selectable) and sets the display name „OG Doc", only where unset.
  - **Result:** German, `lang="de"`, „Anmeldung bei OG Doc". axe finds nothing at 1400/320 px, light
    and dark.
  - There is no OG Doc theme. The rest of the page is Keycloak's own, so its accessibility is the
    vendor's.
- **Found live: page titles reset.**
  - **Cause:** after hydration the App Router reconciles the root layout's metadata `<title>` (and the
    branding context sets the product name). That put the bare app name back over every page title set
    since S19, on the login page, the workspace views, the admin pages, the reviewer and migration
    tabs and the designers.
  - **Fix:** `usePageTitle` sets the title and puts it back whenever `<head>` changes it. All title
    setters use it now.
  - **Proof:** checked live per app.
- **Catalogue:** 3.2.6 met for all six apps. EN 12.1.1 and 12.1.2 met. 12.2.x stay open with a note:
  support is organisational, and the operator docs follow in S26. The 2.4.2 and 3.1.1 evidence is
  extended.
- **Checks:**
  - **Tests:** registry-service (endpoints, validation), config-service (export category),
    auth-service (realm language without overriding), gateway (GET public, PUT gated), admin-ui
    (settings page), user-ui (statement, help, `usePageTitle`), office-addin (host-less pages),
    generator tests.
  - **Live:** set in admin-ui, shown signed-out in all six apps. Probe values removed afterwards.
  - **Browser check:** `a11y-check` now covers both pages per app.
  - **Result:** 0 failures on both pages in all six apps.
  - **Fixed along the way:** the login pages' `<main>` was a flex row, so the link row sat beside the
    card. At 320 px that made migration-console's login 14 px too wide.

## Built in P105-S26 — test environment, self-assessment, close

- **Test environment** (Decision 6): compose profile `a11y-demo`, the one-shot `a11y-demo-seed`
  (`infra/a11y-demo/seed.py`, standard library only, through the gateway like any client; idempotent).
  - **Roles:** „Demo: Lesen", „Demo: Bearbeiten" (with annotate) and „Demo: Vorgänge", granted on the
    demo folder only.
  - **Accounts:** `demo.sachbearbeitung`, `demo.lesen`, `demo.pruefung`, and `demo.verwaltung` with
    every domain-admin role.
  - **Content:** the folder „Barrierefreiheit-Demo" with subfolders, a PDF in two versions with an
    annotation, text and PDF documents, the process „Demo: Prüfung und Freigabe" and a case waiting at
    „Antrag prüfen"; the statement's contact if none is set.
  - **Creating the folder:** `demo.verwaltung` creates it through a grant on the root that is
    withdrawn right after.
  - **Four-eyes:** with approval on for role assignments the seed stops and names what waits.
  - **Coverage:** `demo.verwaltung` replaces the temporary grants on users-admin for the full browser
    check; it covers every admin page.
- **Self-assessment:** `generate.mjs` also writes `docs/accessibility/selbstbewertung.md`, with an
  overview per target, the matrix of every criterion and target, every evidence or reason, and the EN
  clauses.
- **Test guide:** `docs/accessibility/pruefanleitung.md` (German) covers setup, accounts, assistive
  technology (NVDA, JAWS, Orca, Word), the tasks per app, keys, known limitations and how to report.
- **Operator guide:** `docs/operations/accessibility.md` covers the statement's operator part,
  publication, feedback, session length, the demo and its removal, the check, and regenerating.
- **Skill:** recipe 22 (statement contact through the `accessibility_config` category, and how to
  answer „ist OG Doc barrierefrei?" without claiming a certificate), scenario T20, and the packages
  reference.
- **Catalogue complete:** no criterion or clause is „offen" any more.
  - **Counts per app:** user-ui and admin-ui 48 met, 1 partly; reviewer-ui, migration-console and
    office-addin 47 met, 2 partly; process-designer 45 met, 4 partly; PDFs 16 met, 1 partly, 39 not
    applicable (not interactive).
  - **Partly:**
    - 2.2.1, everywhere: the session ends after Keycloak's „SSO Session Max" (10 h default) without a
      warning; operators can set 20 h or more;
    - 2.4.5 in the four small apps: one way to three or four views;
    - the process designer's 3.1.2 and 4.1.2 (rare English fields, unnamed SVG elements; the list
      view is the alternative);
    - reflow of PDFs depends on the viewer;
    - EN 11.8.2, 11.8.4 and 11.8.5 (uploaded content and templates aren't checked) and 12.2.x
      (support is the operator's).
  - The statement in every app follows from it. It still says „teilweise vereinbar".
- **Fixed for the assessment:**
  - **1.4.11:** text fields, selects and text areas had a boundary of about 1.3:1
    (`--dms-border`). The new `--dms-control-border` (#767676 light, 4.5:1; #8b8f96 dark, 5.5:1;
    white in high contrast) applies in all six apps.
  - **2.4.5 in admin-ui:** „Seite suchen" above the sidebar filters every page the account may open,
    across collapsed groups, and announces the count.
  - **Help PDFs:** a link relative to the app (`/barrierefreiheit/`) led nowhere in the PDF. The PDF
    keeps its text only, so the PDFs have no interactive content.
  - **Office-addin login and all login pages:** the help links sit under the card (S25).
- **Not software (unchanged, Consequences):** the independent test, publishing the statement, the
  feedback process, re-testing per release.
- **Checks:**
  - **Browser check:** the full `a11y-check` with `demo.verwaltung` covered 91 views of all six apps
    with 0 failures. Its 7 hints were judged by screenshot: the known dockview split view under text
    spacing, the BPMN canvas SVG, and a transparent dmn-js drag icon over two header buttons, whose
    focus stays visible.
  - **Live:** the seed ran four times. The first run created everything; the reruns created nothing,
    one of them after the debris cleanup; with the statement emptied it set the contact. The demo
    accounts see the folder, the case and, as `demo.pruefung`, the task „Antrag prüfen".
  - **Regression:** 33 services, 3,812 tests green, ruff green.
- **Candidate 4 closed.** What remains is organisational: the independent test, the operator's
  publication and feedback process.
