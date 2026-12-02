# Accessibility patterns for OG Doc's web apps

How OG Doc's six web apps meet WCAG 2.1 AA and the A/AA criteria new in WCAG 2.2
([ADR 0286](../adr/0286-accessibility-en-301-549-wcag-21-aa-scoping.md)). Every app has its own
`globals.css` and components, so each pattern is specified here once and built per app. New UI follows
these patterns. This page is the specification. Where an app doesn't meet a pattern yet, the status per
criterion and app in [`criteria.json`](criteria.json) says so, and the session that fixes it.

## Checking

- **`scripts/a11y-check.sh`** (Playwright and axe-core, `tools/a11y-check/`) runs against the running
  stack. It checks every app's views:
  - axe in the light, dark and high-contrast themes at 1400 px and at 320 px;
  - reflow at 320 px and at the 200 % zoom width;
  - a keyboard walk with Tab (indicator, visibility, traps);
  - a text-spacing probe.
- **Failures and probes:** failures set the exit code. Probes („Hinweise") are for a person to judge.
- **When it runs:** in every session's live check and at the phase close. The report is in
  `.test-results/a11y/`.
- **Unit tests:** a new component gets a `jest-axe` test in the app's vitest suite (contrast is off in
  jsdom, so contrast is the browser check's job).
- **Lint:** `eslint-plugin-jsx-a11y`'s recommended set runs in every app.
  - **One option** is wider than the default: a focusable `group` (a scrollable box) and a focusable
    `separator` (a splitter) may have `tabIndex`.
  - **No disabling** without a reason and the session that removes it, e.g. the pointer drawing
    surfaces until P105-S20.

## Dialogs

- `role="dialog"`, `aria-modal="true"`, a name (`aria-label` or `aria-labelledby` on the heading).
- **Focus on open:**
  - the field marked `data-autofocus`;
  - else the first focusable element;
  - else the dialog itself (`tabIndex={-1}`).
- **On close,** focus returns to the element that opened the dialog.
- **Keyboard:** Tab and Shift+Tab cycle inside; Escape closes.
- **Backdrop:** a click on it closes the dialog. The backdrop is `role="presentation"`; the keyboard way
  is Escape.
- **Keyboard handling:** attached as a native listener on the dialog element. jsx-a11y's exceptions name
  the `<dialog>` element, not the role.
- **Where it is built:**
  - user-ui: `components/ModalDialog.tsx` (since P105-S18, all nine modals);
  - other apps: their own `ModalDialog` with the same behaviour as they are audited (S21–S23).

## Focus

- **Focus indicator (2.4.7):** every focusable element shows a visible indicator under `:focus-visible`:
  - a 2 px outline in `--dms-accent`, offset 2 px (fields: inside the border, offset −1 px);
  - in high contrast, the theme's focus colour.
  - **Never** `outline: none` without a replacement of at least the same strength.
  - user-ui since P105-S19: one rule
    `:is(a, button, input, select, textarea, summary, [tabindex], [contenteditable]):focus-visible`. It
    outranks a single utility class such as `outline-none`.
- **Not covered (2.4.11):** sticky headers and bars must not cover the focused element. Scroll containers
  use `scroll-padding` for their sticky parts.
- **Field revealed by an action:** a field revealed by the person's own action (rename, reply, reason)
  gets focus with `ref={focusOnMount}` (user-ui `lib/focus.ts`). Never on page load: no `autoFocus`.
- **After removing an item,** focus moves to its neighbour or its list, never to `<body>`.

## Skip link and landmarks

- **Skip link:** the first focusable element of every page is a skip link „Zum Inhalt springen" to
  `<main id="main">`. It is visually hidden until focused.
- **Landmarks:**
  - one `<header>` (`banner`), `<nav>` with a name per navigation, one `<main>`;
  - complementary panes are `<aside>` with a name;
  - no content outside landmarks except the skip link.
- **Several ways** (2.4.5): an app with many pages offers a second way besides its navigation
  (admin-ui: „Seite suchen" above the sidebar, P105-S26).
- **Page title** (2.4.2): `<title>` names the page and the app („Aussonderung – OG Doc Administration").
- **Built in admin-ui (P105-S21):**
  - skip link, `<header>` and `<main id="main">` in `AdminShell`;
  - title „<Seite> – <Produkt> Administration"; Next's route announcer reads it on navigation.
- **Built in user-ui (P105-S19):**
  - the skip link and `<main id="main" tabIndex={-1}>` in `DocumentWorkspace`;
  - `<header>` around the title and the account menu;
  - title „<Ansicht> – <Produkt>" and „Anmeldung – <Produkt>".
- **Setting the title (P105-S25):** always through `usePageTitle(title)` from `libs/dms-a11y`, never
  `document.title = …` in an effect. After hydration the App Router reconciles the root layout's
  metadata `<title>`, and the branding context sets the product name; both put the bare app name back.
  The hook re-applies the title whenever `<head>` changes.

## Status messages (4.1.3)

- **Success and progress** messages that appear without focus go into a polite live region
  (`role="status"`).
- **Errors** after an action go into `role="alert"`.
- **View changes:** where focus stays on the control that switched the view (the icon rail), a polite
  region says „Ansicht: <Name>" (user-ui since P105-S19).
- **Container first:** the live region exists before the message is written into it. A region rendered
  together with its text is often not announced.
- **No duplicates:** a field error stays next to its field and is tied to it with `aria-describedby`; the
  live region only says that the form has errors.

## Forms and errors (3.3.x)

- **Labels:** every field has a visible label (`<label>` around it or `htmlFor`). A placeholder is never
  the label.
- **Required fields** are marked in the label text and with `required`/`aria-required`.
- **Errors (3.3.1, 3.3.3):**
  - shown next to the field, `aria-invalid="true"`, linked with `aria-describedby`;
  - the message says what is wrong and how to fix it;
  - focus moves to the first faulty field on submit.
- **`autocomplete`** on personal data fields (1.3.5): `username`, `current-password`, `email`, `name`.
- **Redundant entry (3.3.7):** data entered before in the same process is prefilled or offered, not asked
  again.
- **Authentication (3.3.8):**
  - pasting into password fields is allowed and password managers work (`autocomplete`);
  - no cognitive test.

## Keyboard and dragging

- **Composite widgets** (lists, trees, tabs, menus, grids) follow the WAI-ARIA Authoring Practices:
  - Tab enters and leaves them, arrow keys move inside them (roving `tabIndex`);
  - Home/End go to the first and last item;
  - Enter/Space activate.
- **Document tabs** (dockview): arrows move, Enter/Space activate, Delete closes. The close mark is for
  the pointer and hidden from assistive technology, and the tab announces `aria-keyshortcuts="Delete"`.
- **Menus** (user-ui `ContextMenu`, since P105-S19):
  - `role="menu"`; the first enabled item takes focus;
  - arrows move and wrap, Home/End jump, Escape and Tab close;
  - focus returns to the opener;
  - the menu key and Shift+F10 open a row's context menu below the focused element (`menuPosition`);
  - a button that opens a menu has `aria-haspopup="menu"` and `aria-expanded`.
- **Disclosures** such as the account menu (a panel with settings, not a list of commands) have
  `aria-expanded`/`aria-controls`, not `aria-haspopup`.
- **Splitters:**
  - `role="separator"` with `aria-orientation`, focusable;
  - arrow keys move by 16 px, Shift+arrow by 64 px.
- **Every drag has another way** (2.5.7): a menu item „Verschieben nach …", „nach oben/unten" buttons,
  or a keyboard mode for drawing areas.
- **Built in user-ui (P105-S20):**
  - `MoveFolderModal` for folders;
  - `AreaForm` (percent of the page, with a preview) for redaction regions, annotation areas and notes;
  - a typed phrase for highlights.
  - Drawing surfaces with such a form beside them are `role="presentation"`.
- **Single-key shortcuts (2.1.4):** only active while their widget has focus, or they can be switched off
  in the settings.

## Colour and contrast

- **Tokens:** colours come from `libs/dms-ui/tokens.css` (and each app's `globals.css`).
- **Minimum contrast:**
  - text 4.5:1, large text 3:1;
  - UI parts and focus indicators 3:1 against their surroundings;
  - in all three themes, including text on its own tinted badge background inside a hovered button.
- **Changes in P105-S21:** `--dms-accent` #2563eb → #1d4ed8 in light. White text on a primary button
  was 4.3:1 at its 90 % hover opacity, now 5.5:1.
- **Changes in P105-S18:**
  - `--dms-danger` #b91c1c → #991b1b;
  - `--dms-warn` #a16207 → #854d0e;
  - the illustrations' `--ss-text` #7a7a7d → #6b6b70.
- **Colour never alone** (1.4.1, ADR 0119): a state always also has text or a symbol with a name.

## Control boundaries (1.4.11)

- Text fields, selects and text areas show their boundary in `--dms-control-border` (#767676 light,
  #8b8f96 dark, white in high contrast), at least 3:1 against the background. The rule is in every
  app's global CSS and wins over `border-border`. Don't give an input a lighter border.
- `--dms-border` (about 1.3:1) stays for dividers and cards, which identify nothing on their own.

## Size, motion, reflow

- **Target size (2.5.8):** controls are at least 24 × 24 px, or have that much space around them. Icon
  buttons in dense lists keep 24 px. Radios and checkboxes are 16 px with 4 px margin (global rule in
  user-ui and admin-ui since P105-S21).
- **Reduced motion:** under `@media (prefers-reduced-motion: reduce)`, transitions and animations are
  turned off or shortened to a fade. The login illustrations show a still frame. user-ui since
  P105-S19: one global rule collapsing animation and transition durations.
- **Reflow (1.4.10):** no horizontal page scroll at 320 px (ADR 0238's patterns). Wide data tables
  scroll inside their own focusable, named container (`BoundedList`), which is allowed.
  - **Scroll containers:** every horizontally scrolling box (`.dms-scroll-x`, `overflow-x-auto`) is
    `role="group"` with a name and `tabIndex={0}`, so it is reachable and scrollable by keyboard (axe
    `scrollable-region-focusable`; admin-ui since P105-S21).
  - **Rows of fields and buttons** wrap (`flex-wrap`).
  - **Headings** break long German compounds (`overflow-wrap: break-word; hyphens: auto`).
- **Text spacing (1.4.12):** no fixed heights on text containers; text may wrap.

## Images and icons

- **Decorative icons** next to text: `aria-hidden="true"`.
- **Icon-only buttons:** a name (`aria-label`), and a tooltip (`title`) is allowed in addition.
- **Illustrations:** one text alternative for the whole picture (`role="img"` + `aria-label`); their
  inner content is `aria-hidden`.

## Help and statement (12.1, 3.2.6)

- **Sources:** the help per app in `docs/help/<app>.md` (German, a small Markdown subset: headings,
  paragraphs, lists, tables, bold, `keys`, links); the statement's product part in `criteria.json`.
- **Generate:** `cd tools/a11y-check && npm run generate` after changing either; `--check` (and a test)
  fails on a stale file. Then `scripts/build-help-pdf.sh` for the tagged `/hilfe.pdf` (needs the
  running rendering-service).
- **Pages:** `/hilfe/` and `/barrierefreiheit/` in every app, without signing in, linked at the same
  place everywhere (under the login form, in the account menu; in the office-addin under the task pane).
- **Operator part:** admin-ui „Barrierefreiheit" (Compliance) → registry-service
  `/installation/accessibility`. Without a contact the page says whom to turn to instead.
- **A new app** imports `AccessibilityStatement`, `HelpContent` and `usePageTitle` relatively, copies
  `libs/dms-a11y/` in its Dockerfile, dedupes react in vitest and adds its id to `generate.mjs`'s
  `APPS` and the catalogue's targets.
