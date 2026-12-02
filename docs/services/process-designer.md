# process-designer

**Responsibility:** Standalone frontend application for graphical BPMN 2.0 modeling against the Workflow Engine (`workflow-service`, P6-S1) — create/open/edit process definitions, import/export BPMN XML, configure the Signature Task (3.10) via its own properties panel, process versioning (7.1/8, P6-S8), since **P6-S9** configure federated process steps (7.4) via its own properties panel, since **P14-S4** create/edit DMN 1.3 decision tables (`dmn-js`) and the Business Rule Task `decisionRef` (existing properties panel module).
**Concept Reference:** 7.1, 8, 3.10, 7.4
**No own Postgres schema** — purely client-side rendered SPA (static export, same pattern as `apps/user-ui`, see [ADR 0006](../adr/0006-user-ui-static-export-spa.md)), no dedicated backend process.

## Location in the Repo

`apps/process-designer/` — deliberately **not** under `services/` (Node/React toolchain instead of the Python service template, ADR 0006) and deliberately **not** part of the Admin UI (literal concept requirement 7.1/8: "standalone frontend application").

## Single Installation (deliberately not multi-installation like Admin UI)

Unlike `apps/admin-ui` (`InstallationProvider`, multi-installation, ADR 0008), Process Designer follows the simpler `apps/user-ui` pattern: a single gateway address baked in at build time (`NEXT_PUBLIC_GATEWAY_BASE_URL`), global `dms.tokens` storage key. **Explicit user decision at plan approval time**: Process Designer remains non-multi-installation even after cross-installation functionality was requested (external swimlanes/handover, see below) — anyone who wants to use the UI runs the container in their own installation; switching between multiple installations (as in the Admin UI) is not supported.

## Login illustration (Phase 83 Session 3, [ADR 0237](../adr/0237-stageshow-adoption-illustrations-and-craft-lens.md))

At viewport widths of 1200px and above, `/login/` shows a 720×400 faux-UI illustration to the left of
the login card, with its pane's top edge level with the card's. It shows a still of an invoice process: start, *Rechnung prüfen*, *Freigabe zeichnen* (selected), end. The properties panel straddles the pane's edge with *Signatur erforderlich* on and *Mindestniveau* *AES*, as `SignatureTaskPropertiesProvider` sets it.

Built with the vendored Stageshow kit in
[`libs/dms-showcase/process-designer-login`](../../libs/dms-showcase/README.md); rehearsal notes are in its `REHEARSAL.md`.

The host, `src/components/LoginIllustration.tsx`, is a copy of user-ui's (ADR 0006), with the same rules:
- Below 1200px and in the high-contrast theme it renders nothing, and the module is never loaded.
- It follows `<html data-theme>` at runtime.
- Under reduced motion it shows the final frame.
- It has one DE/EN text alternative (`login.illustration.alt`), with its content `aria-hidden`.

Labels the real UI already has come from the app's own i18n keys (`nav.processesTab`, `designer.exportButton`, `signatureTask.groupLabel`/`requiredLabel`/`levelLabel`; the group label had its own key until P83-S5 stripped the "(3.10)" from `signatureTask.groupLabel`). Only the sample data and the
text alternative live under `login.illustration.*`.

The build wiring is the same four additions as user-ui: `lucide-react` `0.468.0`, `resolve.modules`,
tsconfig `paths` and the Dockerfile `COPY`. `tests/login-illustration.test.tsx` covers the gating.

## Shared header (Phase 83 Session 7)

The authenticated header now has the same cluster as reviewer-ui/migration-console: language, theme,
the signed-in user and log out, right-aligned over a rule. It wraps as a group on narrow screens. Before,
only the two selects showed, stacked label-over-select, with no user or log out. The switchers' labels
now sit inline like in the other apps.

## Narrow widths (Phase 83 Session 10, [ADR 0238](../adr/0238-narrow-width-patterns-for-all-apps.md))

Below 768px:
- **Account menu.** One account button (`components/AccountMenu.tsx`, the same component as
  migration-console's) opens a popover with user, language, theme and log out stacked, each at least
  40px tall. Since P86-S1 at every width; there is no inline cluster any more.
- **Tabs** (Prozessdefinitionen / DMN) sit in a strip that scrolls instead of wrapping.
- **Both definition tables** sit in a `dms-scroll-x` container (`libs/dms-ui/layout.css`). Before, the
  page was 948px wide at both 390 and 768px.
- **Designer properties panel.** The 300px panel left the canvas about 70px. It is now hidden behind a
  toggle button (top right of the canvas, "Eigenschaften anzeigen/ausblenden") and opens as a sheet
  over the canvas's right edge. The panel element stays mounted, because bpmn-js-properties-panel
  renders into it; only CSS classes change. From 768px it is the fixed column it always was. BPMN
  authoring on a phone is not a goal (ADR 0238 Decision 6).

`e2e/narrow.spec.ts` covers no page overflow on both lists and the designer, the account menu, and the
properties toggle. A unit test covers the toggle's state and classes.

## Pages

| Route | Purpose |
|---|---|
| `/login/` | Login (identical to user-ui/admin-ui) |
| `/` | Tab switcher between `ProcessDefinitionList` and `DmnDefinitionList` (since P14-S4) — reachable only with a valid session |
| `/designer/` | BPMN canvas + properties panel, optional `?id=` query parameter (no dynamic Next.js route parameter, same SPA state pattern as the existing apps) |
| `/dmn-designer/` | **Since P14-S4**: `dmn-js` decision table/DRD editor, same `?id=` pattern as `/designer/` |

`RequireAuth` renders a `MaintenanceBanner` (emergency shutdown, 4.8) first, as in user-ui/admin-ui.

## Authorization (button-level, not route-level)

**Reading/opening/canvas display remains open to every authenticated principal** (`GET /process-definitions*` is ungated on `workflow-service`). Only **saving/deleting** are tied to the `admin.object_config` capability that has existed since P6-S6 — checked via `permissions.includes("admin.object_config")` directly in `ProcessDefinitionList`/`designer/page.tsx` (button hidden/disabled, no route-wide `RequireCapability` redirect as in the Admin UI, since reading should remain permitted). The backend endpoint itself enforces the same rule regardless (`403`) — the UI gating is purely a UX anticipation.

## Process Versioning (since P6-S8, [ADR 0027](../adr/0027-workflow-process-definition-versioning.md))

`name` is the process family key on the backend, no longer globally unique. `ProcessDefinitionList` shows only the **newest version per family** by default (`GET /process-definitions`); an expandable version history per row lazily loads `GET /process-definitions?name=X` (full history, newest first). "Save" in the designer has no separate "version vs. new family" toggle: the name field decides — leaving it unchanged saves a new version of the same family, a changed name creates a new family (version 1). After saving, the page navigates to the newly created `id` (`router.replace`); the success message states the assigned version number.

**Since Post-Roadmap Phase 21 Session 4** ([ADR 0087](../adr/0087-bpmn-import-review-gate.md)): `workflow-service` can optionally gate `workflow.process_definition.import` behind the four-eyes principle. In that case `createProcessDefinition()` returns `{status: "pending_approval", approval_request_id}` instead of the usual `ProcessDefinitionSummary` (`lib/api.ts`'s `isPendingApproval()` type guard distinguishes the two shapes). `handleSave()` in `designer/page.tsx` then does **not** navigate to the new `id` (it doesn't exist yet) and instead shows the notice text `designer.savePendingApproval` — the process definition is only created asynchronously after approval by a second admin. No dedicated test for this branch (see "Tests" below).

## BPMN Canvas (`components/BpmnDesigner.tsx`)

`bpmn-js` (**without** `bpmn-js-spiffworkflow`, see [ADR 0026](../adr/0026-process-designer-bpmn-js-without-spiffworkflow-addon.md)) + `bpmn-js-properties-panel` + `@bpmn-io/properties-panel` + `camunda-bpmn-moddle` (for the `camunda:` extension elements read by `workflow-service`'s `CamundaParser`, P6-S7). Manual `useRef`/`useEffect` mounting instead of a React wrapper (no actively maintained React wrapper for bpmn-js is available), loaded via `next/dynamic`/`{ssr:false}` in `designer/page.tsx` (bpmn-js manipulates the DOM directly — incompatible with Next.js' build-time render pass under `output:"export"`). The modeler exposes `exportXml`/`importXml` via an `onReady(handle)` callback prop instead of `forwardRef`/`useImperativeHandle` — avoids any uncertainty about ref forwarding through `next/dynamic`.

Standard task types (Manual/Script Task) use bpmn-js' built-in default palette/context pad behavior, no custom palette entry.

## Signature Task Properties Panel (3.10, `components/SignatureTaskPropertiesProvider.tsx`)

The Signature Task is **not its own BPMN element**, but a `bpmn:ManualTask` with an additional, dedicated properties panel group (visible only for Manual Tasks): a "Signature required" checkbox + level selector (SES/AES/QES), reading/writing `bpmn:extensionElements/camunda:properties` (`taskType=signature`, `requiredLevel=...`) — exactly the format that `workflow-service`'s `CamundaParser` has recognized as a Signature Task since P6-S7. The provider/group/entry registration pattern (`propertiesPanel.registerProvider`, `bpmnFactory.create`, `commandStack.execute('element.updateModdleProperties', ...)`) was verified against the actually installed, bundled source of `bpmn-js-properties-panel`, not assumed (see ADR 0026). `useService` is re-exported by `bpmn-js-properties-panel`, not by `@bpmn-io/properties-panel` — noticed and fixed as an import error during the first production build.

## Federated Step Properties Panel (7.4, `components/FederatedStepPropertiesProvider.tsx`, since P6-S9)

Same basic pattern as the Signature Task: **not its own BPMN element**, but an additional properties panel group "Federation (7.4)" on `bpmn:ManualTask` elements — a "Federated step" checkbox, a "Target installation" dropdown, a "Target process type" text field, reading/writing `camunda:properties` (`taskType=federated`, `targetInstallationId`, `targetProcessType`) — exactly the format that `workflow-service`'s `_dispatch_pending_federation_tasks` has recognized as a federated step since P6-S9 (see `docs/services/workflow-service.md` "Federation"). Deliberately duplicated rather than shared helper module with `SignatureTaskPropertiesProvider.tsx` — two independent, small providers are easier to follow than a prematurely shared abstraction for two use cases.

The installation list for the dropdown is loaded **once, before the modeler is created** (`designer/page.tsx`, `listFederationInstallations()`) and injected as a static didi value into `additionalModules` (`{ federationInstallations: ["value", ...] }`) — no live reloading during an editing session. **The entire group stays hidden if the list is empty** (no hub configured or no installations known in the address book) — a literal fulfillment of concept 7.1: "the Process Designer does not even offer federated process steps as an option in the first place." Deliberately **no real swimlane editing** in bpmn-js (no established provider pattern for it, significantly higher risk) — the roadmap phrase "external swimlanes" is meant purely as UX framing here; technically the goal remains a property of the individual process step, not of the lane.

**`targetProcessType` design-time warning (P64-S1, [ADR 0193](../adr/0193-cross-service-reference-validation.md))**: `FederationInstallationSummary`/`FederationInstallation` now carry `supported_process_types` (already flowing unfiltered through the existing `workflow-service` → hub proxy since P63-S2, only the TS types narrowed it away) — `TargetProcessTypeField` gained a `validate` function (`validateTargetProcessType`, a standalone, independently unit-tested pure function) checked via `@bpmn-io/properties-panel`'s own `TextFieldEntry` `validate` prop: a non-blocking inline warning when the typed value isn't in the SELECTED target installation's own declared, non-empty catalog (silent if the catalog is empty — "no restriction declared", the same convention the hub itself uses when actually enforcing this field). Real enforcement stays at the hub (`POST /handovers`, ADR 0191) — this is strictly an earlier, convenience surfacing of the same check, never a second source of truth, and cannot block saving the diagram.

**A real, pre-existing bug found live during this session's own browser verification of the above, unrelated to the actual feature added**: `TargetProcessTypeField`'s `TextFieldEntry({...})` call never passed a `debounce` prop. `@bpmn-io/properties-panel`'s underlying `Textfield` unconditionally calls `useDebounce(onInput, debounce)`, which calls `debounce` itself as a function — with `debounce` undefined, this throws immediately on first mount. Every real caller of `TextFieldEntry` (e.g. `bpmn-js-properties-panel`'s own built-in `CalledElement` binding) resolves this via the `debounceInput` service `BpmnPropertiesPanelModule` already registers internally (`__depends__: [Commands, DebounceInputModule, FeelPopupModule]`) — this field simply never injected it. Result: the ENTIRE "Target process type" field has silently crashed on first render since this feature shipped (P6-S9) — invisible until now because no prior session had ever opened this specific properties-panel group in a real browser (`designer.spec.ts` only exercises generic task creation/save; this app's own unit tests mock `@bpmn-io/properties-panel` out entirely). Fixed with one line: `const debounce = useService("debounceInput")`, threaded through to `TextFieldEntry`.

## DMN 1.3 Decision Tables (7.1, since P14-S4)

**Business Rule Task `decisionRef`: no new properties panel code needed.** Empirically verified before implementation via a real Playwright browser test (not merely taken from `bpmn-js-properties-panel` documentation): the already-registered `CamundaPlatformPropertiesProviderModule` (in use since P6-S7/P6-S9 for Signature/Federation tasks, `BpmnDesigner.tsx`) already renders a complete "Implementation" group (`Type: DMN`, `Decision reference`, `Binding`, `Tenant ID`, `Result variable`) for a selected `bpmn:businessRuleTask` — an imported Business Rule Task with `camunda:decisionRef="approval-level"` showed the correctly pre-populated field without any additional provider registration.

**`components/DmnDesigner.tsx`** — a standalone editor for the decision tables themselves (not the BPMN reference to them): `dmn-js` (bpmn.io toolkit, [ADR 0021](../adr/0021-bpmn-io-license-watermark.md) addendum), identical manual `useRef`/`useEffect` mounting + `next/dynamic`/`{ssr:false}` loading + `onReady(handle)` callback pattern as `BpmnDesigner.tsx`. Compatibility with the pinned `bpmn-js` 18.22.1 stack was empirically confirmed via a spike: `dmn-js` 17.10.1 uses the same `diagram-js` major version (`^15.23.2`); both a real `next build`/static export run and a live browser test (decision table view including hit policy dropdown, rule rows, import/export) completed without errors — no fallback to a raw XML editor was needed. Like `bpmn-js-properties-panel`, `dmn-js/lib/Modeler` ships no own TypeScript declarations (`src/types/untyped-modules.d.ts`).

**`components/DmnDefinitionList.tsx`/`app/dmn-designer/page.tsx`** — an exact analog of `ProcessDefinitionList.tsx`/`designer/page.tsx` (same versioning pattern: `name` is the family key, plus a `decision_id` column alongside the version history). Since P14-S4, `app/page.tsx` switches between `ProcessDefinitionList` and `DmnDefinitionList` via a simple tab switcher (`.tab-bar`) instead of maintaining two separate home page routes.

**Real bug found and fixed (P14-S4)**: in `designer/page.tsx`, `loadedForId = useRef<string | null>(null)` was compared against `id = searchParams.get("id")` (also `null` without `?id=`) — `null !== null` is `false`, so the create-new branch (`setInitialXml(STARTER_BPMN_XML)`) never ran on the very first call to `/designer/` WITHOUT `?id=`, leaving the designer permanently blank ("no diagram to display"). Discovered via a real browser test (not visible via Vitest/jsdom, since no real navigation without a query parameter occurs there) — fixed by using an `undefined` sentinel instead of `null` (`useRef<string | null | undefined>(undefined)`), the same fix was applied to `dmn-designer/page.tsx` from the start. Affected creating any new process without a prior `id`, not specific to DMN.

### DMN decisionRef design-time validation and cross-reference view (7.1, P71-S3)

Two closed gaps, bundled since both are read-only additions to the same underlying data (`decisionRef` ↔ DMN `decision_id`), no backend schema change for either.

**Design-time validation** (`components/DmnValidationPropertiesProvider.tsx`): a new, separate properties-panel group "DMN-Validierung" on `bpmn:BusinessRuleTask` elements, shown ONLY when the element's `camunda:decisionRef` doesn't match any currently loaded DMN family's `decision_id` (empty when unset, silent when it matches) — a passive, read-only warning alongside the existing, already-working `decisionRef` FIELD itself (`CamundaPlatformPropertiesProviderModule`, unchanged), not a second editable control for the same attribute. `knownDecisionIds` (every loaded DMN family's `decision_id`, from `GET /dmn-definitions`) is injected into the modeler statically at creation time, the same pattern `federationInstallations` (P6-S9) already established. The group opens by default (`shouldOpen: true`) — a warning group that stays collapsed like an ordinary field group would defeat its own purpose.

**Real bug found and fixed during this session's own live browser verification, not by review**: the properties panel this app registers providers into (`bpmn-js-properties-panel`/`@bpmn-io/properties-panel`) renders via **Preact**, not this app's own React. `FederatedStepPropertiesProvider.tsx`/`SignatureTaskPropertiesProvider.tsx` already avoided this trap by construction — every one of their fields returns the library's own exported entry-factory function calls (`CheckboxEntry(...)`, `SelectEntry(...)`, `TextFieldEntry(...)`), never hand-authored JSX. This session's first attempt at the warning DID write plain JSX (`<div>...</div>`), which compiles through the app's own React `jsx-runtime` — the resulting React element silently fails to render anywhere inside Preact's tree (no console error, no thrown exception — the group header appeared, correctly labeled, but its body stayed permanently empty, confirmed via `element.innerHTML` inspection in a real Playwright run). Fixed by calling the library's own exported `DescriptionEntry` function instead of authoring JSX — the same "call the library's factory function, never hand-author JSX" rule the two pre-existing providers already followed, now made explicit here for the next provider written in this app.

**Cross-reference view** (`components/DmnDefinitionList.tsx`): a "Verwendung anzeigen"/"Verwendung ausblenden" toggle per DMN family (keyed by its latest version's id, a separate expand state from the existing version-history toggle so both can be open independently) showing which process definitions currently reference it, via a new backend endpoint (see "Backend Integration" below).

## Backend Integration

Exclusively via the API Gateway (3.5), no direct calls:

| Action | Gateway Call |
|---|---|
| Login | `POST /api/auth-service/login` |
| Identity after login | `GET /api/auth-service/me` |
| Effective capabilities (4.6) | `GET /api/permission-service/effective-permissions/{sub}/root` |
| Newest version per process family | `GET /api/workflow-service/process-definitions` |
| Full version history of a family | `GET /api/workflow-service/process-definitions?name=X` |
| Single process definition incl. BPMN XML | `GET /api/workflow-service/process-definitions/{id}` |
| Save (new version or new family) | `POST /api/workflow-service/process-definitions` (multipart, `admin.object_config`) |
| Delete a version | `DELETE /api/workflow-service/process-definitions/{id}` (`admin.object_config`, `409` on active instances) |
| Read/write theme and locale preference | `GET/PUT /api/auth-service/me/preferences` (`locale` since Phase 47 Session 1) |
| Emergency shutdown / maintenance mode status | `GET /api/permission-service/maintenance-mode` |
| Federation hub address book (since P6-S9) | `GET /api/workflow-service/federation/installations` (proxy, ungated, empty without a configured hub) |
| Newest version per DMN family (since P14-S4) | `GET /api/workflow-service/dmn-definitions` |
| Full version history of a DMN family (since P14-S4) | `GET /api/workflow-service/dmn-definitions?name=X` |
| Single DMN definition incl. `dmn_xml` (since P14-S4) | `GET /api/workflow-service/dmn-definitions/{id}` |
| Save DMN (since P14-S4) | `POST /api/workflow-service/dmn-definitions` (multipart, `admin.object_config`) |
| Delete DMN version (since P14-S4) | `DELETE /api/workflow-service/dmn-definitions/{id}` (`admin.object_config`) |
| Restore a historical process-definition version as the new current one (since P25-S2, UI wiring since **P71-S3**) | `POST /api/workflow-service/process-definitions/{id}/restore` (`admin.object_config`) |
| Which process definitions reference a DMN version (since **P71-S3**) | `GET /api/workflow-service/dmn-definitions/{id}/references` |

## Theming/i18n/Auth State

Identical copy of the providers from user-ui/admin-ui (`ThemeProvider`, `I18nProvider`, `auth-context.tsx`), own `src/i18n/de.json`. `auth-context.tsx` is a hybrid variant: global `dms.tokens` key like user-ui, but additionally a `permissions: string[]` field (`getEffectivePermissions`) like admin-ui, for the capability gating described above.

**Since Phase 47 Session 1** ([ADR 0167](../adr/0167-locale-switcher-pattern-and-office-addin-host-locale.md)): first app in the project with a runtime language switcher. `own src/i18n/en.json` (English translation of every key). `I18nProvider`'s previously-static `locale` prop was replaced by a new `LocaleProvider`/`useLocale()` (`lib/locale-context.tsx`) — same cross-device persistence pattern as `ThemeProvider` (cached `localStorage` value, synced from `/me/preferences` once authenticated, write-through with fire-and-forget server persistence), rendered inside `AuthProvider` and itself rendering `I18nProvider` internally. A new `LocaleSwitcher.tsx` mirrors `ThemeSwitcher.tsx`; both are now wired into `RequireAuth.tsx`'s top bar across all three authenticated pages — `ThemeSwitcher` was previously dead, unwired code in this app and is now actually reachable.

**Hydration-safety subtlety** (found live, see ADR 0167): unlike `theme`, which only drives an imperative `dataset.theme` attribute, `locale` selects which JSON dictionary `t()` renders text from — i.e. it changes the actual server-rendered text tree of this static export. `LocaleProvider` therefore initializes its React state to `defaultLocale` ("de", matching what the static export always pre-renders) and only applies a cached non-default locale in a `useEffect` after mount, never as the initial `useState` value — seeding the initial state from `localStorage` directly (safe for `theme`) caused a real React hydration mismatch (error #418) for `locale`.

**Since Phase 49 Session 1** ([ADR 0168](../adr/0168-shared-design-tokens-and-scales.md)): `globals.css`'s own `--dms-*` color-token declarations (the `:root`/`@media`/`[data-theme]` blocks) were removed and replaced by `@import "../../../../libs/dms-ui/tokens.css";` at the top of the file — the shared, de-drifted token source built in Phase 48 Session 1. This app was one of the three (with `user-ui`/`admin-ui`) still carrying the unfixed high-contrast `--dms-accent-bg: #ffff00` bug (ADR 0135 never reached it) — adopting the shared file fixes it, confirmed live via Playwright (the `.badge`-style high-contrast rendering no longer yellow-on-yellow). Component-level hardcoded spacing/radius/font-size values throughout the rest of `globals.css` were also switched to the new `--dms-space-*`/`--dms-radius-*`/`--dms-font-size-*` scale tokens where they matched a scale step (a few off-grid values, e.g. the `.badge`'s `0.1rem` vertical padding, were deliberately left as literals — too far from any step to round without a visible size change).

**Since Post-Roadmap Phase 75 Session 1** ([ADR 0218](../adr/0218-tailwind-css-v4-tooling-foundation.md)): `tailwindcss`/`@tailwindcss/postcss`/`postcss` added as devDependencies, a new `postcss.config.mjs`, and `libs/dms-ui/tailwind-preset.css` imported into `globals.css` (mapping Tailwind utility classes onto the `--dms-*` tokens above) — tooling only, this app's own UI is unchanged (preflight deliberately omitted for now, see the ADR); the actual redesign starts at P75-S2.

**Since Post-Roadmap Phase 75 Session 2** ([ADR 0219](../adr/0219-login-page-tailwind-redesign-accent-fg-token-cascade-fix.md)): `/login` rebuilt as a centered card (`rounded-lg border bg-surface shadow-lg`) with labeled inputs, visible focus rings, and an error alert, replacing the old bare `<main>`/`<form>` layout. Uses the new `--dms-accent-fg`/`--color-accent-fg` token (added this session, see the ADR) on the primary button instead of a hardcoded `text-white`, after a WCAG contrast failure was found live in the dark and high-contrast themes. Live-verified in all three themes plus the error/focus states, and against the real running Docker container.

**Correction (Post-Roadmap Phase 75 Session 3, [ADR 0220](../adr/0220-office-addin-tailwind-rollout-primary-button-border-fix.md))**: the login submit button was silently relying on the browser's default unstyled `<button>` border (invisible in a screenshot, found via `getComputedStyle()` while verifying `office-addin`'s rollout) — fixed with an explicit `border-0`.

**Correction (Post-Roadmap Phase 75 Session 3 continuation, [ADR 0221](../adr/0221-migration-console-tailwind-rollout-form-font-inherit-fix.md))**: login inputs were rendering in `Arial` instead of this app's own font stack (no global `input,select,button,textarea{font:inherit}` reset existed) — fixed with a small `@layer base` addition to `globals.css`. This is a surgical fix only; this app's own full Tailwind rollout beyond the login page is still queued as part of the small-apps group, not attempted here.

**Since Post-Roadmap Phase 75 Session 5** ([ADR 0222](../adr/0222-process-designer-tailwind-rollout-tab-button-default-styling-fix.md)): the rest of this app's UI (`ThemeSwitcher`, `LocaleSwitcher`, `MaintenanceBanner`, `RequireAuth`, `ProcessDefinitionList`, `DmnDefinitionList`, the home tab bar, `designer`/`dmn-designer` toolbars, `BpmnDesigner`/`DmnDesigner`'s layout wrappers) converted from hand-written CSS classes to Tailwind utilities — `globals.css` now holds only a minimal reset. Deliberately NOT touched: `FederatedStepPropertiesProvider.tsx`/`SignatureTaskPropertiesProvider.tsx`/`DmnValidationPropertiesProvider.tsx`, which render through `bpmn-js-properties-panel`'s own Preact tree and never used any of this app's CSS classes. Found and fixed a third instance of the "unstyled `<button>` carries browser defaults" mistake this rollout has now hit three times: the new tab bar's active-tab underline (`border-b-2` alone) left a full default border box AND a default gray background on the buttons — fixed with Tailwind's own `border-0 border-b-2` one-sided-border pattern plus an explicit `bg-transparent`, caught by the same computed-style probe technique before it shipped.

## Build & Deployment

Two-stage Docker image (`apps/process-designer/Dockerfile`, `node:22-alpine` build stage → `nginx:alpine` runtime), `NEXT_PUBLIC_GATEWAY_BASE_URL` as a build arg, overridable via `PROCESS_DESIGNER_GATEWAY_BASE_URL` in `infra/.env`. `infra/docker-compose.yml`: port `${PROCESS_DESIGNER_PORT:-3002}:80`.

**Since Phase 49 Session 1**: the build stage's `WORKDIR`/`COPY` layout changed from flattening this app directly into `/app` to mirroring the actual repo shape (`/repo/apps/process-designer/`, plus `/repo/libs/dms-ui/`) — needed so `globals.css`'s new relative `@import` of `libs/dms-ui/tokens.css` resolves identically inside the Docker build stage and in a local `npm run build` (the flattened layout put the app's own files one directory shallower than local dev, breaking the same relative path). `npm install`/`npm run build` now run via `--prefix apps/process-designer` instead of relying on `WORKDIR` alone.

## Lane Binding Panel (P93-S1, [ADR 0249](../adr/0249-changing-running-processes-and-lane-semantics.md))

`LaneBindingPropertiesProvider` adds "Zuständigkeit (Lane)" to every `bpmn:Lane`: one select with "Alle
(nicht gebunden)", "Gruppe: …" and "Rolle: …" (groups and roles from permission-service, loaded once by
`designer/page.tsx` and injected as `laneBindingOptions`; fail-open with empty lists). It writes
`camunda:property` `dmsGroup` or `dmsRole` on the lane, keeping other properties; a binding whose name no
longer exists stays visible as "(unbekannt)" - workflow-service refuses the upload then. Tests: pure
helpers in `lane-binding-properties-provider.test.ts`; e2e `lane-binding.spec.ts` (bind a lane, save,
the stored version carries the binding).

## Tests

- `npm run typecheck` / `npm run lint` / `npm run build` — TypeScript check, ESLint (including one deliberate, justified `no-explicit-any` exception in `SignatureTaskPropertiesProvider.tsx`: `bpmn-js` itself types `Moddle`/`ModdleElement` as `any`, and neither properties panel package ships type declarations at all), production-ready static export.
- `npm test` (Vitest + Testing Library, **55 tests since P71-S3** — the actual count immediately before
  this session was already 52, three more than this doc's own last-recorded 47, the same kind of
  running-count drift already noted for the P64-S1 entry below; +5 net new this session:
  `dmn-validation-properties-provider.test.ts` (new file, 2 tests: `getDecisionRef` reads the stored
  value / defaults to an empty string when unset), `process-definition-list.test.tsx` (+1: restore
  button offered only for non-latest versions, calls `restoreProcessDefinition` with the clicked
  version's id), `dmn-definition-list.test.tsx` (+2: references view shows the referencing process
  definitions and the empty-state hint when there are none). See "DMN decisionRef design-time
  validation and cross-reference view" above.

  **47 tests since P64-S1** — actual current count immediately
  before that session was 41, this doc's own running history had already drifted stale before P64-S1
  (last recorded as 42); +6 here in `federated-step-properties-provider.test.ts`:
  `validateTargetProcessType` — silent for an empty value, silent when the target declares no
  restriction (empty catalog), silent when no target installation is selected, silent when the value
  matches the declared catalog, warns when it doesn't. See "Federated Step Properties Panel" above and
  [ADR 0193](../adr/0193-cross-service-reference-validation.md)).

  Older history: 42 tests since Phase 47 Session 1, previously 39: adds `LocaleProvider` (default/cache-after-mount/persistence, plus the hydration-safety regression test described above). `AuthProvider` (login/logout/session restoration incl. `permissions`), `ThemeProvider` (default/cache/persistence, copy of the user-ui pattern), `ProcessDefinitionList` (shows only the newest version, expandable/collapsible version history, deletion only with `admin.object_config` incl. notice text without it, backend error message on `409`), `BpmnDesigner` (with mocked `bpmn-js`: since P6-S9 the modeler is instantiated with six instead of four expected modules, `initialXml` is imported, `onReady`/`onImportError` callbacks, destroyed on unmount), `SignatureTaskPropertiesProvider` (pure `getSignatureLevel`/`isSignatureRequired` read functions against a minimal moddle element double, without a real `bpmn-moddle` model or DOM), since **P6-S9** `FederatedStepPropertiesProvider` (analogous pure read functions), since **P14-S4**: `DmnDesigner` (with mocked `dmn-js`, same pattern as `BpmnDesigner`), `DmnDefinitionList` (same cases as `ProcessDefinitionList`, plus the `decision_id` column), `HomePage` (tab switcher shows/hides the other list respectively).
- **Real browser test this session** (ephemeral, non-project Docker Playwright instance `mcr.microsoft.com/playwright:v1.48.0-jammy`, no permanent entry in this repo — see `PROGRESS.md`): complete end-to-end run against the real stack, freshly rebuilt via `docker compose up --build` — login, tab switching, "create new" in the DMN designer, `dmn-js` canvas renders correctly (decision table incl. both rule rows), file import of a real DMN 1.3 fixture, save (success message incl. version number, redirect to the new `id`), returning to the list confirms the new entry incl. correct `decision_id` — no console errors at any step. The test entry was subsequently deleted again. This also uncovered and fixed the `loadedForId` bug described above, as well as a pure environment issue (not code-related) that was diagnosed and repaired: the Keycloak test account `config-admin` was missing `email`/`firstName`/`lastName` (which triggered Keycloak's "Account is not fully set up" on direct grant; `users-admin` was unaffected) — already present in the running dev stack before this session, not caused by P14-S4, fixed after the fact via the Keycloak admin API.
- **Since Post-Roadmap Phase 21 Session 4** ([ADR 0087](../adr/0087-bpmn-import-review-gate.md)): `isPendingApproval()`/the new `handleSave()` branch are confirmed type-correct via `typecheck`/`lint`/`build`, the existing 39 Vitest tests remain unchanged and green — **no** new dedicated test for the `pending_approval` branch itself (this save flow previously had no test coverage either), an accepted gap, see ADR 0087 "Consequences".
- **Phase 47 Session 1 real browser test**: logged in as `config-admin`, switched the new locale switcher to English, confirmed the rendered text actually changes (heading, buttons, tab labels), confirmed persistence across a page reload (both `document.documentElement.lang` and the rendered text), and confirmed no console/hydration errors after the fix described above (a first version of `LocaleProvider` did throw React error #418 on reload before that fix). `PUT /me/preferences` correctly preserved `theme`/`locale` independently across separate updates, matching `auth-service`'s new partial-update design.
- **P71-S3 real browser test** (`e2e/p71s3.spec.ts`, new file, 3 tests, all against the real running stack): restore flow (create v1 → save again as v2 → expand history → confirm exactly one restore button, on v1 only → confirm → v3 appears); DMN cross-reference view (upload a DMN via the API, confirm the list shows "no references", upload a BPMN whose `businessRuleTask` references it, confirm the reference view now shows it); design-time validation (import a BPMN with an unresolvable `decisionRef` via the existing file-import button, select the element, confirm the warning text renders with the correct decision id). Found and fixed along the way: **this dev stack's one-time e2e permission grant** (`e2e/README.md` "Prerequisites") had been lost at some point — `users-admin` (principal id `"2"`) no longer held `domain-admin-config`/`admin.object_config`, so `admin-ui`'s `object-types.spec.ts` and this app's own `designer.spec.ts` save flow were both silently redirecting home instead of reaching their target pages. Restored via the exact grant the README already documents — a live-state-only fix, nothing to commit. Also found: `admin-ui`'s `e2e/login.spec.ts` and several other of its specs had drifted behind real source changes made in earlier sessions (a stale "Nutzer & Rollen" label text, a strict-mode-violating unscoped locator now matching both the sidebar link and P69-S2's dashboard widget card) — the `login.spec.ts` instance was fixed in the same session (see `docs/services/admin-ui.md`); ~~`user-management.spec.ts`/`fleet-management.spec.ts`/`email-templates.spec.ts` remain stale and were left for a future, dedicated session, out of scope for this one.~~ — **closed in P79-S3**: the three stale `admin-ui` Playwright specs were fixed in the Phase 79 test-suite health cleanup (see `IMPLEMENTATION_PLAN.md` "P79-S3 — Test-suite health cleanup").

## Open Points

- **No validation of referenced object types/folder targets on import** — no currently existing task type in this system holds such references (see `docs/services/workflow-service.md` "Open Points"). Import validation is limited to client-side `importXML()` failure and the existing `workflow-service` server-side check (`422` on unparsable BPMN).
- **Federation Hub / federated process steps implemented since P6-S9** (see "Federated Step Properties Panel" above, `docs/services/federation-hub-service.md`) — deliberately **no real swimlane editing** (target installation is a property of the process step, not of a lane). ~~No validation of whether the entered `targetProcessType` actually exists on the target installation (the designer has no way to know this — only the hub address book, not the process catalogs of the target installations)~~ — **stale since P63-S2, closed in P64-S1**: the hub address book has carried each installation's `supported_process_types` since ADR 0191, so the designer DOES have a way to know this; a client-side design-time warning was added, see "Federated Step Properties Panel" above.
- ~~**No connection to configuration export/import** (7.3) — process definitions are currently not part of a cross-device configuration export, a possible later extension.~~ — **closed**: `config-service`'s `export.py`/`imports.py` already implement `workflows`/`dmn_definitions` as real export/import categories (DMN since P14-S4, workflows earlier still) — this bullet was flatly wrong, not just outdated. Found and struck during Phase 65+'s gap-analysis round.
- ~~**No rollback endpoint/no family deletion** (see ADR 0027 "Consequences") — an older version can be opened/exported but not directly "restored as newest"; deletion remains per version.~~ **Corrected during Phase 65+'s gap-analysis round**: a real rollback endpoint has existed since **P25-S2** (`POST /process-definitions/{id}/restore`, creates a brand-new, now-current version from any historical version) — only the "no family deletion" half is still accurate (`DELETE /process-definitions/{id}` remains per-version only). ~~The backend rollback endpoint is also never wired into this app's own UI (no restore button anywhere in `process-designer`) — still genuinely open as its own, separate frontend gap.~~ — **closed in P71-S3**: `ProcessDefinitionList.tsx`'s expandable version history gained a "Wiederherstellen" button per non-latest version (the current/latest row is deliberately excluded — restoring it onto itself would be a pointless, confusing no-op button), wired to the existing endpoint (client function `restoreProcessDefinition`, `lib/api.ts`). Live-verified in a real browser: v1 → v2 → restore v1 → v3 appears, version count updates.
- ~~No race-condition lock during version assignment (see ADR 0027) — accepted for a baseline without high-frequency concurrent saves.~~ — **closed at P25-S1** ([ADR 0096](../adr/0096-workflow-definition-version-race-advisory-lock.md)): `workflow-service`'s `create_process_definition`/`create_dmn_definition` now take a Postgres advisory lock on the family name before assigning `next_version`, see `docs/services/workflow-service.md` "Versioning". Backend-only fix, no `process-designer` change needed — this frontend already just calls `POST /process-definitions` and reflects whatever version comes back.
- ~~**No permanently set-up browser E2E in the repo** — no Chrome/Chromium permanently installed (Playwright installation explicitly declined by the user, see earlier sessions), verification instead runs on demand via an ephemeral, non-project Docker Playwright instance (no repo/environment entry), as practiced in P14-S2 and again in P14-S4.~~ — **closed**: `playwright.config.ts`, `e2e/{designer,login,p71s3}.spec.ts`, `e2e/fixtures.ts`, `e2e/README.md` are all real, checked-in files, with `package.json` scripts and `@playwright/test` as a real dependency — flatly false as written. Found and struck during Phase 65+'s gap-analysis round.
- ~~**DMN (P14-S4)**: no validation of whether a `camunda:decisionRef` entered in the BPMN designer actually corresponds to an existing DMN family — the designer has no way to know this (workflow-service only rejects it server-side at actual save/instance start time, see `docs/services/workflow-service.md`). No automatic "this BPMN file references these DMN families" cross-reference in the overview.~~ — **closed in P71-S3**: see "DMN decisionRef validation and cross-reference view" below.

## Accessibility (P105-S18, [ADR 0286](../adr/0286-accessibility-en-301-549-wcag-21-aa-scoping.md))

jsx-a11y's recommended lint set and the browser check `scripts/a11y-check.sh --app process-designer` (patterns:
[`docs/accessibility/patterns.md`](../accessibility/patterns.md)). The shared colour tokens were darkened
for contrast (`--dms-success`, `--dms-danger`). The full audit of this app follows in
P105-S23.
- **Help and statement (P105-S25):** `/hilfe/` (from `docs/help/process-designer.md`, with the tagged
  `/hilfe.pdf` from `scripts/build-help-pdf.sh`) and `/barrierefreiheit/` (the statement, product part
  generated from the catalogue, operator part from registry-service). Both open without signing in and
  are linked under the login form and in the account menu. Shared components in `libs/dms-a11y`.
- **Page titles (P105-S25):** `usePageTitle` (`libs/dms-a11y`) keeps the page title; the layout's
  metadata `<title>` had put the bare app name back after hydration since the titles were added.

## „Ablauf als Liste" and accessibility (P105-S23, [ADR 0286](../adr/0286-accessibility-en-301-549-wcag-21-aa-scoping.md))

- **„Ablauf als Liste"** (`ProcessListView.tsx`), beside the canvas:
  - steps in flow order with type, name and connections;
  - add a step after another one, rename, connect, disconnect, delete, open its properties;
  - it works on the same bpmn-js model (`modeling`, `autoPlace`, `selection`, `bpmnRules`), so every
    change is on the canvas too and can be undone there.
- **Canvas:** named „BPMN-Zeichenfläche" (`role="application"`) with a keyboard hint. Its single keys
  only act while it has focus. It is measured again when shown after the list.
- **German texts** for bpmn-js, bpmn-js-properties-panel and dmn-js (`lib/bpmn-translate.ts`, a
  replacement `translate` service; dmn-js gets it per view). Rare texts stay English.
- **Icons:** `bpmn-embedded.css` is loaded, so the palette shows its icons.
- **Pages:** skip link (`RequireAuth`), header/main, page titles, `aria-pressed` tabs, links styled as
  buttons instead of buttons inside links.

