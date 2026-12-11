# user-ui

**Responsibility:** Authenticated web interface for end users — login, folder navigation incl. CRUD, document upload/download (version-aware since P5-S3), document metadata editing, native preview (image/PDF/HTML plus a Word-like view for Office documents, user feedback) with OCR text overlay, full-text/facet search (since P5-S4), electronic signature (since P6-S7), retention/legal hold/trash restore (since P7-S1) (Concept 8).
**Concept reference:** 8, 3.10, 5.2 (since P7-S1)
**No own Postgres schema** — purely client-side rendered SPA (static export, see [ADR 0006](../adr/0006-user-ui-static-export-spa.md)), no own backend process.

## Location in the repo

`apps/user-ui/` — deliberately **not** under `services/` (the Python service template does not fit a Node/React toolchain), see ADR 0006.

## Pages

| Route | Purpose |
|---|---|
| `/login/` | Login (username/password against the Auth Service via the gateway) |
| `/` | `DocumentWorkspace` (since P4-S4) — only reachable with a valid session (client-side redirect to `/login/` when not logged in) |
| `/share/` | Public share link view (`SharePage`, 4.2a, since P14-S10) — **the only page of this app without `RequireAuth`**, see its own section below |

Since **P6-S6**, `RequireAuth` (the auth guard behind every protected route) additionally renders a `MaintenanceBanner` (emergency shutdown, 4.8) as its first child — a pure status banner with no controls (the control itself, triggering/lifting, lives in the Admin UI, `/superuser/`), polls `GET /api/permission-service/maintenance-mode` every 30s, shows a notice text when maintenance mode is active, otherwise `null`, stays silent if the Permission Service is unreachable (fail-open). Implementation of the 4.8 requirement "clearly signaled from every regular UI access" also in the User UI, not just the Admin UI.

## Layout (P4-S4, user feedback after the first real browser test of the MVP; dockable workspace since P16-S1)

Originally (P4-S4) replaced the earlier flat `FolderBrowser` view (P4-S2) with a fixed, resizable three-column layout. **Since P16-S1**, `DockableDocumentArea` (`dockview-react`, see [ADR 0057](../adr/0057-dockbarer-arbeitsbereich-dockview-context-not-params.md)) takes over the entire explorer/document tabs/preview/metadata area as real, VS-Code-like docking (Concept 8) — the earlier fixed `Splitter` layout was dropped for this.

- **`IconRail`** (far left, outside the main content): icon-based cross-cutting navigation. "Documents", since P5-S4 "Search", since **P7-S1c** additionally "Approvals" (`✅`) and since **P7-S1d** additionally "Favorites" (`⭐`) (`WorkspaceView`) switch between the views of `DocumentWorkspace` (`activeView`/`onSelectView`) — previously "Search" was a deliberately visible, disabled placeholder. "Settings" opened a popover with the `ThemeSwitcher` from P4-S6 until P86-S1; language and theme now live in the header's account menu.
- **`DockableDocumentArea`** (new since P16-S1, active in the "Documents" view, but stays ALWAYS mounted - see below): hosts three dockview panel types -
  - **`explorer`** panel: renders `ExplorerPane` (see below) - Windows-Explorer-like folder navigation, but now WITHOUT its own tab bar (that carried the open documents until P16-S1, see next point).
  - **`documentPreview`** panel (one per open document): renders `PreviewPane` for exactly ONE document (`params.documentId`, fixed at panel-creation time). All open documents initially sit as tabs of the same dockview group ("document tabs now above the preview instead of above the explorer", the new default arrangement) - a tab can be dragged out into its own group to actually view two documents side by side/stacked simultaneously (Concept 8, provided by dockview itself, no custom code needed).
  - **`metadata`** panel (singular): renders `MetadataPanel` for the currently GLOBALLY active document panel (`onDidActivePanelChange`, filtered to `doc:` panels - a click within the explorer/metadata itself must not accidentally clear the display, see ADR 0057).
  - A **"Default arrangement"** button in the header rebuilds the factory arrangement without closing open documents (`resetLayout`, Concept 8: "resetting to the default arrangement is possible at any time").
  - Layout is stored **per device locally** in `localStorage` (`dms.workspace.dockLayout`, dockview's own `toJSON()`/`fromJSON()` serialization) - not cross-device like the color scheme, exactly as Concept 8 prescribes.
  - Stays **always mounted** when switching to an IconRail special area (contacts, templates, ...), only hidden via CSS - a switch would otherwise discard both the layout and all open documents (see ADR 0057).
- **`ExplorerPane`** (explorer panel): Windows-Explorer-like folder navigation with breadcrumb, folder CRUD (create/rename/delete — the backend endpoints already existed since P3-S3, only the UI for them was missing). The "New folder" form got a **folder class selector** (`applies_to="folder"` object types, same pattern as the document class selector in the upload form) via a bugfix after user feedback — `object_type_id` had already been accepted by the backend since P3-S3, but was never settable via the UI; the selector only appears if at least one folder class exists. Clicking a document opens it as a dockview panel (until P16-S1: as a tab in its own, hand-built tab bar here in the explorer - dropped since P16-S1, see above). Since P5b-S4 additionally: a user-toggleable **tree/list view** (`explorer.viewModeList`/`viewModeTree`, remembered in `localStorage` under `dms.explorer.viewMode`, no cross-device synchronization like the color scheme — see "Open Points") as well as the **class icon** (2.2a/2.2b) before each folder name in both views. Since **P7-S1** additionally a "show trash" toggle (`GET /api/document-service/documents/deleted?folder_id=...`), which shows documents deleted in the current folder with a "Restore" button per row — see its own section below.
- **`FolderTree`** (tree view, new since P5b-S4): builds the folder hierarchy structurally from the root, children are only loaded when a node is expanded (`listChildFolders`/`listDocumentsInFolder`). Clicking a folder name navigates directly there — the breadcrumb path is reconstructed client-side from the already-expanded ancestors, see [ADR 0015](../adr/0015-user-ui-folder-tree-client-side-breadcrumb.md) for the reasoning why no new backend endpoint was needed for this. Documents appear as non-expandable leaves under their folder, clicking opens them as in the list view. **Since P23-S8 also a right-click context menu** (delete/favorite/share link) — instead of duplicating the menu logic (delete-approval requirement, favorite status, share-link visibility all depend on `ExplorerPane`-local state), `ExplorerPane` passes its already-existing `openFolderContextMenu`/`openDocumentContextMenu` functions through as props to `FolderTree`; `FolderTree` only wires `onContextMenu={(e) => onFolderContextMenu(e, folder)}` (or the document equivalent) onto its rows. The same `ExplorerPane` `ContextMenu` instance/the same `contextMenu` state handles the display — the click coordinates are screen-relative (`event.clientX`/`clientY`), independent of which nested component the call came from, so no second menu is needed.

**Drag-and-drop folder move** (8, P23-S4, user request — pure frontend work, `PATCH /folders/{id}` with `parent_id` already existed unchanged): every folder row in both views (`ExplorerPane` list AND `FolderTree` tree) is draggable via native HTML5 `draggable`; a drop onto another folder row (or onto the tree root row) calls the new `moveFolder()` API function with the dragged folder and the target ID, followed by a reload of the affected view(s). Deliberately NO separate `dataTransfer` payload — the dragged folder is instead kept in local state (simpler, `dataTransfer` isn't readable during the `dragover` event anyway). Visual feedback via a new `.entry-row-drag-over`/`.tree-row-drag-over` class (same look as dockview's own drag-over indicator, `--dv-drag-over-*`). Two safeguards against a cycle: the backend endpoint only rejects "folder becomes its own direct parent folder" (`repository.update_folder`), `FolderTree` additionally checks client-side that the target is not a currently tree-visible descendant of the dragged folder (folder ID appears in the target's ancestor chain) — this only covers the part loaded in the tree, no substitute for a full server-side cycle check (see `docs/services/folder-service.md` "Open Points" for the remaining gap confirmed live in that session: a cycle forced via two separate `PATCH` calls makes both involved folders undeletable). `ExplorerPane`'s flat list view has no ancestor chain available and only checks "don't drop onto itself".
- **`MetadataPanel`** (metadata panel): metadata of the currently active document (see above). Since P5b-S4 the attribute form fields are no longer arranged in fixed attribute order (one field per row), but via the object type's **"display" form layout** (2.2b, `GET /api/object-type-service/object-types/{id}/layouts/display`) — `LayoutFormFields` renders the row/column grid, the object type schema (`GET .../object-types/{id}`) still supplies the attribute type (for the input field type) and value range. `required` now comes from the layout field, no longer from the raw attribute (an attribute can, per Concept 2.2b, be mandatory differently depending on the usage purpose). Without an assigned object type, only the title remains editable. Saves via the `PATCH /api/document-service/documents/{id}` present since P4-S4 - since P16-S1 a save additionally updates the title of the associated dockview tab (`panel.api.setTitle()`). Since **P5e-S3** additionally a dedicated `Kennzeichen` (file reference number) field, permanently displayed outside the layout grid, as soon as this reserved attribute key is set — see its own section below. Since **P6-S7** `MetadataPanel` additionally renders a `SignaturesPanel` section (3.10) below the form — see its own section below.
- **`SearchPane`** (own special area, "Search" view, new since P5-S4): search field + object type selector that shows matching attribute filters (range filter for `date`/`decimal`/`integer`, exact match otherwise). Since P5b-S4, the arrangement/labeling/selection of the filter fields follows the selected object type's **"search" form layout** (2.2b) instead of the raw attribute order — an admin can deliberately exclude individual attributes from the search mask or label them differently via the layout designer (Admin UI, P5b-S3). If the layout cannot be loaded, `SearchPane` falls back to a one-attribute-per-row layout (identical to the behavior before P5b-S4), so that search doesn't become unusable due to an Object Type Service outage. Clicking a result opens it via the same `openDocumentTab()` function as a document from the explorer and **since P16-S1** automatically switches to the documents view (previously a document opened from search remained unnoticed open in the background, since the preview was only visible within the documents view — see ADR 0057).
- **`UploadForm`** (upload dialog, triggered from `ExplorerPane`): before P5b-S4 knew nothing about object types at all (only file + title). Since P5b-S4, a **document class** can be selected on upload (`GET /api/object-type-service/object-types?applies_to=document`); its attribute fields are arranged via the **"upload" form layout** (2.2b), analogous to `MetadataPanel`/`SearchPane`. The object type hierarchy check (2.2a, `allowedParentTypes`) is still handled exclusively by the Document Service server-side on `POST /documents` — this UI does not duplicate that check, a violation simply shows the error message delivered by the server. **Since P5d-S2** a real modal dialog (`role="dialog"`, reuses the previously unused `.modal-backdrop`/`.modal-content` classes) instead of a form shown inline in `ExplorerPane` — additionally accepts drag-and-drop of files onto the entire open dialog surface (`onDragOver`/`onDrop`, not just onto the `<input type="file">`), closes after a successful upload as well as via an explicit close/cancel button.
- **`PreviewPane`** (one panel per open document, see above): since P5-S2 loads the thumbnail rendition generated by the Rendering Service and shows it as an image, provided one with status `ready` exists. Since P5-S3 additionally: version selector (`<select>`, only visible with more than one version) as well as a pixel-accurate text overlay from the OCR Service's word bounding boxes, letting recognized text be selected/copied directly over the image (user feedback after P5-S2). **Since P16-S1** the `aria-label` carries the document title (`"Preview: {title}"` instead of just `"Preview"`) - since multiple `PreviewPane` instances can now be in the DOM simultaneously (one panel per open document), a blanket label would no longer be unambiguous for screen reader users.

Until P16-S1 all three content columns were resizable via `Splitter` drag handles (`dms.explorer.leftWidth`/`dms.explorer.topHeight` in `localStorage`) - superseded by dockview's own resizing/persistence (see above). `Splitter.tsx` remains in the repo as an unused but functioning component (no compelling reason to delete it, see ADR 0057).

## Narrow widths: single-pane workspace (Phase 83 Session 13, [ADR 0238](../adr/0238-narrow-width-patterns-for-all-apps.md))

Below 768px, dockview's three panes squeezed into 390px left the explorer about 170px wide. Now the
documents view shows **one pane at a time** (`SinglePaneWorkspace` in `DockableDocumentArea.tsx`, with
`useNarrow()` from `src/lib/use-narrow.ts`):
- **Switcher.** A full-width segmented control switches Explorer · Vorschau (n) · Metadaten, with
  segments ≥ 40px tall. Opening a document jumps to Vorschau, and the switcher is the way back.
- **Several open documents** become a scrolling strip of chips above the preview, each with select and
  close. Closing the active one falls back to the last remaining one.
- **Dockview stays mounted but hidden** and is not touched in this mode.
  - Its panels render nothing (`dockSuppressed`), so explorer and preview don't load twice.
  - Opening and closing documents only changes the open-documents state.
  - Layout changes are not persisted, because a hidden dockview would save a collapsed layout.
- **Widening again** re-applies the saved layout and reconciles it with the open documents
  (`restoreLayout`, also used on first mount): documents closed meanwhile lose their panel, and documents
  opened meanwhile get one. Panels removed by the restore itself do not close their document
  (`suppressCloseRef`).
- **"Standardanordnung"** is hidden in this mode, because there is nothing to arrange.
- **Header.** Smaller padding, and the title truncates in one line. Since P86-S1 the right side is the account menu
  (`components/AccountMenu.tsx`, the same file as in the other apps): the user name (from 640px, an
  icon below) with a chevron opens language, theme and log out. The icon rail's settings gear is gone.
- **Approval rows** wrap: the title takes the full width, and approve/reject sit below it, full-width and
  40px tall.

The icon rail stays at every width (ADR 0238 Decision 3). `e2e/narrow.spec.ts` covers upload, open, the
jump to Vorschau, the metadata pane, no page overflow, and widening back to a dockview tab. Two unit
tests in `document-workspace.test.tsx` cover the switcher, the chips and closing.

## No Actor Fields in Requests (P85-S5, [ADR 0240](../adr/0240-acting-identity-from-verified-principal.md))

The client no longer sends who is acting (`created_by`, `deleted_by`, `approved_by`, `locked_by`, …):
the services take it from the verified token. The API helpers lost those parameters, and the
components no longer pass the user name into them. Recorded actors in responses (lock holder, creator, deleter, approver) are principals now (a user's `sub`); P86-S2 shows them as names (next section). The favorites calls keep sending the user name, which favorite-service checks against the verified `X-DMS-Username`.

## Names Instead of Principals (P86-S2)

`src/lib/usePrincipalNames.ts` (copied to reviewer-ui and admin-ui) resolves recorded actors to
usernames through `GET /auth-service/users/{id}`.
- **What is looked up:** only principal-shaped values, i.e. a Keycloak UUID or a technical account's
  integer id (`users-admin` is `2`). Older usernames, services and `peer:` actors show as recorded.
- **Cache:** one module-wide cache, so many rows by one person cost one request; failures stay cached
  as the raw id.
- **Hover:** `principalName`/`principalTitle` keep the raw id on hover.
- **Where:** the approval inbox's "beantragt von", "gesetzt von" for legal holds and records quarantine
  (document, folder and overview), the Postbuch/routing log's "von", the hand-folder overview's "added by"
  and "created by", plus the existing delegations and teamspace members.
- **Not shown anywhere:** lock holders, the trash's deleter and the document creator are not displayed
  in user-ui, so nothing changed there.

**Approval inbox:**
- "Cannot approve one's own request" compares `initiated_by` with `user.sub`. It had compared the
  username, which no longer matched after P85, so only the server's four-eyes check still stopped it.
- "Ablehnen" opens an inline form with an optional reason, sent to `POST /approval-requests/{id}/reject`.
- The `ExplorerPane` prop `createdBy` is now `favoritesUser`: it only ever fed the favorites calls,
  which stay bound to the username.

## Backend connection

Almost exclusively via the API gateway (3.5, `/api/{service_type}/{path}`) — **one exception since the ad-hoc post-roadmap Office feature**: the Office URI handler navigates directly to `webdav-connector` (own build-time address `NEXT_PUBLIC_WEBDAV_CONNECTOR_BASE_URL`, see "Direct Office editing" below), no WebDAV proxying via the gateway is planned:

| Action | Gateway call |
|---|---|
| Log in | `POST /api/auth-service/login` (public route, no token required) |
| Query SSO configuration | `GET /api/auth-service/sso-config` (public route) — see "SSO/automatic login" below |
| Obtain SSO redirect URL | `GET /api/auth-service/oidc/authorize?redirect_uri=&state=` (public route) |
| Exchange SSO code for tokens | `POST /api/auth-service/oidc/callback` (public route) |
| Log out (server-side session) | `POST /api/auth-service/logout` |
| Request edit token for direct Office editing | `POST /api/document-service/documents/{id}/webdav-edit-tokens` |
| Identity after login | `GET /api/auth-service/me` |
| Folder navigation | `GET /api/folder-service/folders/{id}/children` (start: `root`) |
| Create/rename/delete/move folder | `POST /api/folder-service/folders`, `PATCH /api/folder-service/folders/{id}` (rename since P4-S4, move since P23-S4, each via `name`/`parent_id`); delete calls **since P7-S1b** `POST /api/folder-service/folders/{id}/trash` instead of `DELETE .../folders/{id}` (regular trash path) |
| Documents of a folder | `GET /api/document-service/documents?folder_id={id}` |
| Upload | `POST /api/document-service/documents` (multipart) |
| Download | `GET /api/document-service/documents/{id}/content` |
| Change document metadata | `PATCH /api/document-service/documents/{id}` (since P4-S4, new endpoint) |
| Object type schema for the metadata panel | `GET /api/object-type-service/object-types/{id}` |
| Folder class icons (2.2a) | `GET /api/object-type-service/object-types?applies_to=folder` (since P5b-S4, `ExplorerPane`) |
| Document classes for the upload dialog (2.2) | `GET /api/object-type-service/object-types?applies_to=document` (since P5b-S4, `UploadForm`) |
| Form layouts (2.2b) | `GET /api/object-type-service/object-types/{id}/layouts/{purpose}` (since P5b-S4, `purpose` ∈ `display`/`search`/`upload`, read by `MetadataPanel`/`SearchPane`/`UploadForm`) |
| Read/write theme and locale preference | `GET/PUT /api/auth-service/me/preferences` (since P4-S6, `locale` since Phase 47 Session 3) |
| Renditions for the selected version | `GET /api/rendering-service/renditions?document_id={id}&version_number={n}` (since P5-S2, `version_number` since P5-S3) |
| Load preview image | `GET /api/rendering-service/renditions/{id}/content` (since P5-S2) |
| Version history of a document | `GET /api/document-service/documents/{id}/versions` (since P5-S3) |
| Download specific version | `GET /api/document-service/documents/{id}/versions/{n}/content` (since P5-S3) |
| OCR result for the selected version (word bounding boxes) | `GET /api/ocr-service/ocr-results?document_id={id}&version_number={n}` (since P5-S3) |
| OCR's own PDF page image | `GET /api/ocr-service/ocr-results/{id}/page-image` (since P5-S3) |
| Facet definitions for search | `GET /api/search-service/search/facets` (since P5-S4) |
| Search + facet filter | `GET /api/search-service/search?...` (since P5-S4) |
| Document classes incl. file-reference-number override (2.2) | `GET /api/object-type-service/object-types?applies_to=document` (since P5e-S3, `ExplorerPane`/`FolderTree` — same route as for the upload dialog, since P5b-S4) |
| Global file-reference-number display default | `GET /api/object-type-service/kennzeichen-config` (since P5e-S3, `ExplorerPane`) |
| Emergency shutdown / maintenance mode status | `GET /api/permission-service/maintenance-mode` (since P6-S6, `MaintenanceBanner`) |
| Signatures of a document | `GET /api/signature-service/signatures?document_id=...` (since P6-S7, `SignaturesPanel`) |
| Sign document | `POST /api/signature-service/signatures` (since P6-S7, `SignaturesPanel`) |
| Verify signature | `GET /api/signature-service/signatures/{id}/verify` (since P6-S7, `SignaturesPanel`) |
| Set retention/mandatory deletion | `PUT /api/document-service/documents/{id}/retention` (since P7-S1, `RetentionPanel`) — gated by `admin.retention` since **Post-Roadmap Phase 38 Session 3** (server-side AND client-side as "Save" button activation) |
| Set/release/read legal hold | `POST /api/document-service/legal-holds`, `POST /api/document-service/legal-holds/{id}/release`, `GET /api/document-service/legal-holds?document_id=...` (since P7-S1, `RetentionPanel`) — setting/releasing gated by `admin.legal_hold` since **P19-S10** (server-side AND client-side as button activation) |
| Read/restore trash | `GET /api/document-service/documents/deleted?folder_id=...`, `POST /api/document-service/documents/{id}/restore` (since P7-S1, `ExplorerPane`) |
| Set folder retention/mandatory deletion | `PUT /api/folder-service/folders/{id}/retention` (since P7-S1b, `FolderRetentionModal`) |
| Set/release/read folder legal hold | `POST /api/folder-service/legal-holds`, `POST /api/folder-service/legal-holds/{id}/release`, `GET /api/folder-service/legal-holds?folder_id=...` (since P7-S1b, `FolderRetentionModal`) — setting/releasing gated by `admin.legal_hold` since **P19-S10**, folder retention (`PUT .../retention`) gated by `admin.retention` since **Post-Roadmap Phase 38 Session 3** |
| Read/restore folder trash | `GET /api/folder-service/folders/deleted?parent_id=...`, `POST /api/folder-service/folders/{id}/restore` (since P7-S1b, `ExplorerPane`) |
| Read approval requirement | `GET /api/permission-service/approval-config/{action_type}` (since P7-S1c, `ExplorerPane`, first ever use by the User UI) |
| Read/decide deletion-request inbox | `GET /api/permission-service/approval-requests?action_type=...&status=pending`, `POST /api/permission-service/approval-requests/{id}/approve`, `POST /api/permission-service/approval-requests/{id}/reject` (since P7-S1c, `ApprovalsPane`) |
| Create/read/remove favorites | `POST /api/favorite-service/favorites`, `GET /api/favorite-service/favorites?user_id=...`, `DELETE /api/favorite-service/favorites?user_id=...&object_type=...&object_id=...` (since P7-S1d, `ExplorerPane`/`FavoritesPane`) |

## Auth state

`src/lib/auth-context.tsx`: access/refresh token in `localStorage` (`dms.tokens`), proactive refresh shortly before expiry (`setTimeout` based on `expires_in`). A known, deliberate simplification of this foundation: no httpOnly cookie, see ADR 0006 "Open Points"/consequences.

## SSO/automatic login (ad-hoc post-roadmap feature, see ADR 0062)

`app/login/page.tsx` queries `GET sso-config` before rendering the password form; if SSO is active installation-wide (and no `?ssoError=1` parameter is already set, to avoid a redirect infinite loop after an already-failed attempt), the browser is immediately redirected — without ever showing the form — to a Keycloak URL obtained via `GET oidc/authorize`. A `state` value (`dms.sso.state`) stored in `sessionStorage` before the redirect serves as CSRF/replay protection.

New `app/login/callback/page.tsx`: reads `code`/`state` from the URL, compares `state` against the stored value, calls `POST oidc/callback` and takes over the session via `auth-context.tsx`'s now publicly exposed `applySession()` (previously internal, used by the regular form login) — no duplicated token storage path. On any error, back to `/login?ssoError=1`. A standalone client page instead of middleware/SSR, since `user-ui` is statically exported (no server for a server-side redirect callback, see Concept 8).

`logout()` in `auth-context.tsx` additionally calls (best-effort, does not block the local logout on a network error) the new `POST /logout` endpoint — without this, an SPNEGO-capable browser would immediately auto-log-in again on the next visit, since Keycloak's own SSO session would otherwise persist.

**Not verifiable in this sandbox**: the actual automatic login via a real Kerberos ticket (no domain controller available here). The existing password form remains fully available as a fallback — no user is locked out by the configuration.

**Since P105-S10** ([ADR 0284](../adr/0284-identity-completion-directory-saml-kerberos-scoping.md)):
- **Buttons:** the login page also loads `GET saml-idps/public` and offers one button „Anmelden über
  <name>" per SAML identity provider under the form, after an „oder" divider. A button runs the same
  SSO round trip with `oidc/authorize?…&idp=<alias>` (Keycloak's `kc_idp_hint`), straight to that IdP.
- **SSO on with exactly one IdP:** the automatic redirect goes straight to it; with several, Keycloak's
  own page offers the choice.
- **The SSO redirect never started in the compose stack before this session:** `GET sso-config` needed
  a token at the gateway and the error was swallowed. It is a public `GET` route now, and the gateway
  accepts the tokens the round trip yields (issuer `http://localhost:8080/...`).

## Login illustration (Phase 83 Session 2, [ADR 0237](../adr/0237-stageshow-adoption-illustrations-and-craft-lens.md))

At viewport widths of 1200px and above, `/login/` shows a 720×400 faux-UI illustration to the left of
the login card, with their top edges aligned. The illustration plays once and then holds its final frame:

1. A PDF is carried into the folder "Eingangsrechnungen".
2. An upload row fills.
3. The row settles.
4. The server-assigned reference number ("Kennzeichen", see "File-reference-number display" below)
   grows in before the filename.

It shows only what the product really does. It is built with the vendored Stageshow kit in
[`libs/dms-showcase`](../../libs/dms-showcase/README.md), and its rehearsal notes are in
`libs/dms-showcase/user-ui-login/REHEARSAL.md`.

`src/components/LoginIllustration.tsx` is the only host:
- Below 1200px it renders nothing, and the module is never loaded (`next/dynamic`, `ssr: false`, behind a
  `matchMedia` gate). The card then stands alone, centered, exactly as before.
- In the high-contrast theme it renders nothing. It follows `<html data-theme>` via a `MutationObserver`,
  so a theme switch applies at runtime.
- Light and dark map onto the kit's themes. The OG Doc accent, font and radii come from `--dms-*`.
- Under `prefers-reduced-motion` it shows the final frame immediately, still (the kit's `poster`).
- The whole picture has one German/English text alternative (`login.illustration.alt`, `role="img"`),
  and its content is `aria-hidden`.

The illustration draws OG Doc's own Explorer pane, in the login card's material, fading out at its
foot. It is not an OS window. Its pane, breadcrumb-root and upload labels come from the same i18n keys
the real Explorer uses: `workspace.explorerPanelTitle`, `folderBrowser.rootLabel` and
`explorer.toggleUpload`. Only the folder name, the three file names and the text alternative live under
`login.illustration.*`. The reference numbers `2026-114`/`-113`/`-112` are deliberately
language-independent.

Build wiring for code outside the app dir (ADR 0237, Decision 2):
- `lucide-react` `0.468.0`.
- `webpack.resolve.modules` in `next.config.mjs`.
- `react`/`react-dom`/`lucide-react` tsconfig `paths`.
- `COPY libs/dms-showcase/` in the Dockerfile.

Tests: `tests/login-illustration.test.tsx` covers the gating rules (narrow, no `matchMedia`, wide light,
dark, a runtime switch to high contrast), with `next/dynamic` stubbed. The illustration's own motion
and framing are verified with Stageshow's `film.mjs --gate`, not Vitest.

## Icons, header title, list rows (Phase 83 Session 6, craft-lens punch list items 2–5 + 9)

- **One icon set: Lucide** (`lucide-react`, chosen deliberately). It has been a dependency since P83-S2,
  the illustrations use it, and it covers every meaning in one stroke style. It replaces 46 emoji that
  rendered differently per platform.
  - `src/lib/ui-icons.tsx` holds `UiIcon` (16px, stroke 1.75, `aria-hidden`), `FolderClassIcon` (the
    folder-class icon set, still keyed by the unchanged server-side `icon` values; this replaces
    `lib/icons.ts`), `DocumentIcon` and `FavoriteMarker`.
  - The favorite marker carries meaning on its own, so it is a filled star with `role="img"` and the
    name `favorites.markerLabel` ("Favorit"). Tests assert it by that accessible name, not by a
    character.
  - The icon rail, explorer and tree rows, the tree's expand chevrons, the case favorite toggles and
    the lock/warning/redaction marks all use the same set.
  - Kept as text on purpose: the `→` arrows in log lines, and the `⚠` in the version `<select>` (an
    `<option>` cannot hold an SVG).
- **The header title follows the active view** in the icon rail's own words (`iconRail.<view>`). Before,
  it said "Dokumente" on every view.
- **Explorer names read from the left edge.** `.entry-row` spread checkbox, name and actions with
  `space-between`, which centered the name. The name now takes the free space (`flex: 1`), with its icon
  on the same line.
- **Row actions** (rename, retention, hand folder) sit in `.row-actions`. They are hidden at rest, shown on
  hover and on keyboard focus within the row, and always shown on touch screens (`hover: none`).
  Verified live: rest 0, hover 1, focus 1, touch 1.
- **No columns of primary buttons:** the per-row "Genehmigen" (approvals) and the per-message Poststelle
  action are secondary now. Primary stays for form submits.
- **Native-looking controls in the established formula:** `.view-mode-toggle` is a real segmented
  control (Liste/Baum, and the trash pane's scope). `.toggle-btn` styles "Papierkorb anzeigen" (with a
  pressed state) and "Standardanordnung".

## Empty-state illustrations (Phase 83 Session 4, [ADR 0237](../adr/0237-stageshow-adoption-illustrations-and-craft-lens.md))

Two empty states show a small still above their unchanged sentence:
- **Empty preview pane** ("Kein Dokument ausgewählt."): a selected explorer row and the document page it
  opens (`libs/dms-showcase/user-ui-empty-preview`).
- **Empty "Vorlagen"** ("Noch keine Vorlagen."): a folder subtree and the structure template captured
  from it, drawn as dashed outlines because templates capture structure only
  (`libs/dms-showcase/user-ui-empty-vorlagen`).

Both are wordless gray art with one accent. Inside a functional pane, a real filename could read as if a
document were actually there; the sentence below carries the meaning. Both are `unframed`, meaning whole
objects, centered, with no crop: dockview panes are user-resizable, and a crop there would read as a
rendering fault.

The host is `src/components/EmptyStateIllustration.tsx` (`<EmptyState kind="preview" | "vorlagen">`
wrapping the pane's own sentence):
- It is gated by the width available **inside the pane** (`ResizeObserver` on the empty-state block),
  not the viewport. From 304px the 320px stage renders at 0.95 scale or more, so it stays crisp;
  narrower, only the sentence shows and the module is never loaded. The picture's box is reserved
  (aspect ratio) while the module loads, so the sentence never jumps.
- The metadata pane under the preview uses the same `<EmptyState>` without a picture, so the two stacked
  "Kein Dokument ausgewählt." read as one family (centered).
- It renders nothing in high contrast.
- The picture is `aria-hidden`. The sentence is the only text, unchanged.

The resolved-theme hook moved to `src/lib/illustration-theme.ts`, shared with `LoginIllustration`.
`tests/empty-state-illustration.test.tsx` covers the rules.

Deliberately **not** illustrated: the other empty states (metadata pane, Papierkorb, Favoriten, …).
They keep their sentence only, because illustrating every empty state is the "too much" failure mode at
page level.

## Preview (2.4/3.9, connected to the Rendering Service since P5-S2, additionally to the OCR Service since P5-S3, additionally client-side direct text display since P5d-S2, additionally `substitute_text` rendition display + multi-page navigation since a bugfixing pass after P7-S0, additionally native image/PDF/HTML preview + Word-like view for Office documents since a further user-feedback pass, additionally engine-dependent PDF branching + separate image text extract since an OCR user-feedback pass)

`components/PreviewPane.tsx` first loads the version list (`listDocumentVersions()`) when a document is opened (`useEffect`, dependency `activeDocument?.id`) and sets the selection to `current_version_number`; a second effect (dependency `[activeDocument?.id, selectedVersion, versions]`) decides based on the `content_type` of the selected version (from the same version list, a server-side-sniffed value since P5d-S1 instead of a client header):

**HTML rendered sandboxed (user feedback: `text/html` previously landed unintentionally in the text branch, since it satisfies its `text/*` prefix check, and was only shown as raw, escaped markup)**: if the content type is exactly `text/html`, the original content is loaded via `downloadDocumentVersion()` and rendered via an `<iframe sandbox="" referrerPolicy="no-referrer" srcDoc={...}>`. `content_type` comes from purely magic-byte-based sniffing with no allow/deny list (`document-service/content_type_sniffer.py`) — any uploaded file whose bytes look like HTML is trusted as `text/html`. The empty `sandbox=""` (no `allow-scripts`, no `allow-same-origin`, no `allow-forms`/`allow-popups`/`allow-top-navigation`) is therefore mandatory, not optional: it prevents an uploaded document from later executing scripts against the session of whoever is viewing it (stored XSS). This is the first untrusted-HTML rendering in this codebase (no prior iframe/`dangerouslySetInnerHTML` precedent in `apps/user-ui`/`apps/admin-ui`).

**Direct text display (P5d-S2, user feedback: `.txt`/`.json` had no working preview)**: if the content type is otherwise `text/*` or `application/json`, the original content is loaded directly via `downloadDocumentVersion()`, decoded as text (`Blob.text()`) and shown in a `<pre class="preview-text">` block (with a truncation notice from 200,000 characters onward) — no new rendering-service renderer, no rendition detour for already text-based content. Renditions/OCR are not even requested for this case.

Otherwise the effect first loads `listRenditions()`:

- **Word-like A4 view via the `pdf_archive` rendition** (user feedback: Office documents previously only had the flat `substitute_text` extraction, no formatted view) — rendering-service already automatically converts Office/text formats via LibreOffice into a real, paginated PDF (`pdf_archive`, originally intended only as an archive copy, 3.7/5.6). If a `ready` rendition of this type exists (excluding image and PDF sources, which have their own more direct raw-byte branch further below), it is loaded via `downloadRenditionContent()` and shown via the same `<embed type="application/pdf">` as native PDFs — no separate "Word viewer" needed, the LibreOffice conversion already delivers the page formatting. If the rendition is not yet finished/has failed, the preview falls back to the `substitute_text` rendition (bugfix after earlier user feedback: `.docx`/`.pptx`/`.ods` preview stayed empty despite an already-generated text extraction) — rough text is better than nothing.
- Otherwise the effect loads the OCR result (`listOcrResults()`). **For PDFs, since a further user-feedback pass, `ocrResult.engine` decides whether the word overlay or the native view takes precedence** (previously any existing OCR result unconditionally took precedence): `engine === "tesseract"` means the PDF is (still) a pure scan without a usable text layer (processing not yet run, failed, or a historical old version) — the overlay remains the correct, still-reachable **fallback** here. `engine === "native_text_layer"` (or no result at all) means the PDF already has a real text layer — whether from the start, or because the OCR Service has since embedded an invisible text layer (see `docs/services/ocr-service.md` "Searchable PDF") — and the native `<embed>` view below shows the real, searchable content directly, no overlay detour needed anymore. For images, the overlay behavior remains unchanged (any engine, as before) — if an OCR result exists, `ocrResult`/the rendition list is stored in state, the actual loading of the page image is handled by a **second, independent effect** (dependency `[ocrResult, selectedPage]`), so that a pure page change (see below) does not re-query renditions/OCR results.
- This second effect first tries `downloadOcrPageImage(token, ocrResultId, selectedPage)` (only for PDFs — the OCR Service rasterizes all pages itself, since rendering-service does not produce PDF thumbnails); if that fails (raster-image case, 409) or no overlay applies per the engine switch above, **in the first effect** one of two native fallback branches applies: an `application/pdf` document is loaded raw via `downloadDocumentVersion()` and shown via `<embed type="application/pdf">` (no rendition detour needed, the original is already a valid PDF); an `image/*` document is likewise shown via its raw bytes at **full resolution** as an `<img>` (user feedback: previously there was only a 256×256 thumbnail rendition, never the real image — this rendition is no longer consulted for any preview case, `ThumbnailRenderer` in rendering-service only supports image sources anyway).

Both image paths (OCR page image as well as native image) show the result as an `<img>` via a blob URL created with `URL.createObjectURL` — on change/unmount the previous blob URL is released again (`URL.revokeObjectURL`). If a `ready`/`needs_review` OCR result exists, a **text overlay** is additionally rendered from the word bounding boxes of the respectively selected page: a `<div>` per word, invisible (`color: transparent`) and positioned precisely as a percentage over the image (`left/top/width/height` as `%` of `page.width`/`page.height`, the same principle as pdf.js's text layer) — users can select and copy the recognized text directly over the document image. The font size of each word is adjusted to the actually rendered image height via a `ResizeObserver` on the `<img>`, so that selecting/double-click word selection stays accurate at any splitter width/zoom level. A `needs_review` result additionally shows a small warning notice, but does not hide the overlay (the text remains usable).

**Separate text extract for image documents** (user feedback, purely additive alongside the overlay): if an OCR result with non-empty `full_text` exists for an `image/*` document, an expandable `<details open className="ocr-text-extract">` below shows the complete recognized text in a `<pre class="preview-text">` — deliberately separate from the overlay ("no mixing"), a purely client-side display of an already-loaded field, no new backend call. This extract does not exist for PDFs — there, the native `<embed>` view (with a real, searchable text layer) makes a separate text block unnecessary.

**Page selection for multi-page PDFs** (bugfix after user feedback: previously only `ocrResult.pages[0]` was ever shown regardless of the actual page count, since the OCR Service itself only processed page 1, see `docs/services/ocr-service.md`): if `ocrResult.pages.length > 1`, a `<select>` appears analogous to the version selector ("select page"); the selection only sets `selectedPage`, the second effect above then specifically loads only the new page image.

Renditions/OCR results are deliberately an added benefit, not a blocker (2.4/3.9): if nothing suitable exists (wrong format, load error), the column falls back to a notice text — the download button (now version-aware, `downloadDocumentVersion()`) remains usable in every case.

**Polling for not-yet-finished renditions/OCR results** (P23-S3, user request): `rendering-service`/`ocr-service` each only create their rendition/OCR row AFTER processing completes (`status` only knows completed final states in both services — `ready`/`failed`/`failed_permanent` or additionally `needs_review`/`skipped` — there is no dedicated "pending" status in the API); a not-yet-finished result is thus recognizable by the row's **absence**, not by its status. Two separate, independently running polling mechanisms in `PreviewPane.tsx` (`RENDITION_POLL_INTERVAL_MS = 7000`, `RENDITION_POLL_MAX_ATTEMPTS = 8`, ~56s total window — deliberately limited, otherwise a format without a supported rendition or a document with OCR triggering disabled would keep polling forever):

- **Renditions** (Office/text formats without their own raw-byte path): the load loop waits BEFORE the preview decision — as long as neither `pdf_archive` nor `substitute_text` is ready, the display stays at "Loading preview…", a renewed `listRenditions()` call runs every 7s until one of the two renditions is ready or the upper limit is reached (then a notice text as before).
- **OCR overlay** (PDFs/images): the native PDF/image view appears immediately (unchanged, no waiting), a separate background poll runs in parallel and calls `setOcrResult(...)` as soon as a result is ready — the preview then switches afterward to the word-overlay view, without interrupting the already-visible native view.

Both polling loops run via the same `cancelled` flag pattern as the rest of the effect and stop cleanly on document/version change or unmount (no hanging timer after closing a tab).

**Version selector shows `is_conflict`/`comment`** (P23-S1, user request — these two fields already existed in `DocumentVersion` since P5-S3, but were invisible in the UI): every `<option>` of the version selector gets a `⚠` suffix in the visible label when `is_conflict === true`, as well as, when a `comment` is set, a native `title` attribute as a tooltip. Additionally (not only on hover) a `.badge.down` element with the text "Conflict" as well as a visible comment text below the `<select>` show the same fields of the currently selected version — the badge/comment `<span>`s are deliberately placed as siblings AFTER the `<label>`, not nested within it: nesting would have pulled their text into the accessible name of the `<select>` via the implicit label association (`getByLabelText("Select version")` would then no longer have matched). No diff viewer, no change to `document-service`/`api.ts` — purely visibility of already-loaded data.

**Download error display** (Post-Roadmap Phase 19 Session 11, [ADR 0076](../adr/0076-root-folder-mail-regex-dehydration-409.md)): `handleDownload()` in `PreviewPane` previously handled a failed click on the download button completely silently (empty `catch`) — particularly for a dehydrated (archived-out) document (`409` from `document-service`, see `docs/services/document-service.md`) this felt like clicking into a void. A new `downloadError` state (reset on document/version change) now shows a `<p className="error-text" role="alert">` below the preview — for `ApiError` with `status === 409` a targeted message with a retrieval hint (`preview.downloadErrorDehydrated`), for any other error a generic fallback message (`preview.downloadErrorGeneric`).

## Direct Office editing (ad-hoc post-roadmap feature, see ADR 0061)

Next to the download button, `PreviewPane` shows an "Open in {App}" button for Word/Excel/PowerPoint documents (`officeLaunchInfo(currentContentType)` in `src/lib/api.ts` — content-type→schema/extension/label mapping). Clicking it requests a short-lived `WebdavEditToken` from `document-service` (`createWebdavEditToken()`) and navigates the browser to the result of `officeLaunchUrl()` — an Office URI scheme address (`ms-word:ofe|u|...`/`ms-excel:ofe|u|...`/`ms-powerpoint:ofe|u|...`) with the token as basic-auth userinfo directly in the URL (`https://<token>:@<webdav-connector-host>/webdav/by-id/<document-id>.<ext>`), so that the locally installed Office program opens the file without an intermediate step/password dialog via WebDAV.

`webdav-connector` is the only service addressed via `api.ts` that does NOT run through the gateway (no WebDAV proxying planned) — therefore needs its own build-time address (`NEXT_PUBLIC_WEBDAV_CONNECTOR_BASE_URL`, analogous to `NEXT_PUBLIC_GATEWAY_BASE_URL`).

**Not verifiable in this sandbox**: the actual Office launch and whether the credentials dialog is thereby reliably suppressed (no Windows/Office available here) — the same sandbox boundary as with `apps/office-addin` (ADR 0045), deliberately documented here instead of silently assumed.

## Search (3.7, new since P5-S4)

`IconRail` gained a second activatable button ("Search" next to "Documents"), controlled via a new `view` state in `DocumentWorkspace` (`"documents" | "search"`). In search mode, the new `components/SearchPane.tsx` replaces `ExplorerPane`/`MetadataPanel` in the left column:

- Loads the facet definitions once on mount (`getSearchFacets()`) — available object types incl. attribute schema.
- Selecting an object type shows the matching attribute filter controls: `date`/`decimal`/`integer` get two range fields (from/to), `string`/`reference`/`boolean` a single text field for exact match — type mapping directly from the object type schema (`ObjectTypeAttribute.type`), the same convention as the metadata panel.
- Search (`searchDocuments()`) builds the backend query parameter convention (`attr.{name}`/`attr.{name}.gte`/`.lte`) from the filter values — the exact mapping from frontend state to query parameters stays encapsulated in `SearchPane.tsx`, `api.ts`'s `searchDocuments()` merely passes already-finished keys through.
- Clicking a result calls the same `openDocumentTab()` function as opening a document from `ExplorerPane` — a search result (`SearchResult`) is a structural extension of `DocumentSummary` (additionally `folder_name`, `rank`, `snippet`), so it needs no separate open code path. **Since P16-S1, `openDocumentTab()` also automatically switches to `view === "documents"`** (P23-S2 subsequently confirms/documents this already-existing behavior, see `DocumentWorkspace.tsx`'s `openDocumentTab` comment) — previously a document opened from search remained unnoticed open in the background, since `DockableDocumentArea` is only visible in documents mode (`hidden={view !== "documents"}`); this paragraph described the outdated pre-P16-S1 behavior until P23-S2.
- Snippet display is plain text with no highlighting markup — `ts_headline`'s HTML output would need sanitizing, which does not exist anywhere in this codebase; deliberately not introduced for this session.

## Form layouts & class icons (2.2a/2.2b, since P5b-S4)

- **`components/LayoutFormFields.tsx`**: shared renderer for the row/column grid of a form layout, used equally by `MetadataPanel`, `SearchPane` and `UploadForm` (no triple-duplicated grid/breakpoint markup). Takes a `LayoutData` (`rows`/`responsive_breakpoint_px`) as well as a `renderField(field)` callback that supplies the actual input element per layout field (components thereby remain responsible for the content-specific field logic, `LayoutFormFields` only for arrangement/responsive behavior).
- **Responsive breakpoint** (since **P23-S6** via a real CSS container query instead of window width): `.layout-grid-container` carries `container-type: inline-size`, so that `@container` rules measure the actual width of THIS panel — a narrowly resized (dockview) panel in a wide window now correctly stacks single-column, independent of the window width (fixes the previous coupling, which was literally described as "window width" in the concept but undesirable in practice — see "Open Points", now closed). The threshold (`layout.responsive_breakpoint_px`, admin-configurable per object type) cannot be inserted as a CSS variable into an `@container` width condition (only style queries could do that, but they don't cover width) — `LayoutFormFields` therefore generates the rule as an **inline `<style>` block with the concrete pixel value**, scoped via a `data-layout-container` identifier unique per component instance (`useId()`), so that multiple simultaneously open panels with different layouts (e.g. two document tabs of different object types) don't interfere with each other. The previous `window.innerWidth` `resize` listener (`useIsBelowBreakpoint`) has been dropped entirely — a pure CSS solution, no more JS resize handling needed.
- **Class icons** (`lib/icons.ts`): the same curated seven-icon set as in the Admin UI object type editor (P5b-S3), deliberately duplicated instead of shared (ADR 0006). Since `icon` is only allowed server-side for folder classes (2.2a), documents always show the fixed 📄 — only folders resolve their actual class icon (`folderIcon()`, fallback 📁 without/with an unknown icon value).
- **Tree view** (`components/FolderTree.tsx`): see its own section above and [ADR 0015](../adr/0015-user-ui-folder-tree-client-side-breadcrumb.md).

## File-reference-number display & privileged change (2.2/4.4, since P5e-S3)

Last session of Phase 5e — closes off the backend chain built in P5e-S1/S2 (Object Type Service supplies format/counter, Document Service assigns the file reference number and protects it via a role check) with the two missing frontend pieces.

- **`lib/kennzeichen.ts`**: pure helper functions `resolveKennzeichenDisplay()`/`formatDocumentTitle()` — resolve per document whether `attributes["Kennzeichen"]` should be displayed (tri-state override of the document class if set, otherwise the global default from `GET /api/object-type-service/kennzeichen-config`) and return the title string extended with the file reference number when display is active. Deliberately standalone, unbound functions instead of component-internal logic — the same resolution is needed in several places (see below) and is thereby isolated and testable via Vitest without rendering React.
- **`ExplorerPane`** loads once (analogous to the already-existing folder icon fetch, 2.2a) all document classes (`listObjectTypes(token, "document")`, indexed by `id`) as well as the global default, and applies `formatDocumentTitle()` to every document row of the list view. The "every tab title in the tab bar" part of this sentence described `ExplorerPane`'s own, hand-built tab bar, which existed **before** P16-S1 replaced it with the real dockview tabs of `DockableDocumentArea` — see below for where tab titles are formatted now. Both loads are, as with the icon fetch, non-blocking: if one fails, it stays at the plain filename with no prefix.
- **`FolderTree`** receives the same two values (`documentTypeById`/`kennzeichenShowByDefault`) as props passed through from `ExplorerPane` and applies the same helper to its document leaves — no own, second fetch in the tree view.
- **`MetadataPanel`**: a dedicated `Kennzeichen` field outside the layout-driven attribute grid (the key is not a regular object type attribute, so it never appears in a generated/saved layout), visible as soon as `attributes["Kennzeichen"]` is present in the loaded document. **First UI-side role check in the entire system**: the field is `readOnly`/`disabled` unless `user.realm_roles` (from `GET /api/auth-service/me`) contains `dms-admin` — a purely client-side UX anticipation of the already server-side enforced `403` rule in the Document Service (P5e-S2), no standalone protection. An unchanged, disabled value is submitted unchanged on save and therefore also passes the server-side old/new comparison without the role.
- **`DockableDocumentArea`'s dockview tab titles, since Post-Roadmap Phase 42 Session 3**: previously always the raw `doc.title`, a deliberate scaffold-era simplification noted since P16-S1 (its object-type/config data lived only inside `ExplorerPane`, never lifted up). Closed by having `DockableDocumentArea` fetch its own copy of `documentTypeById`/`kennzeichenShowByDefault` (same load-once pattern as `ExplorerPane`'s, not shared state — a second, independent fetch, since the two components don't otherwise share a parent that already holds this data) and applying `formatDocumentTitle()` in `docPanelOptions` (initial tab creation) and `handleMetadataSaved` (title after a rename). An additional `useEffect` refreshes already-created panels' titles via `panel.api.setTitle()` once the async config fetch resolves, since panels built by `onReady`/`buildDefaultLayout` before that point would otherwise be stuck with the not-yet-loaded (`{}`/`true`) defaults — `ExplorerPane`'s own titles don't have this problem (plain JSX, re-rendered every time), but dockview panel titles are imperative and need an explicit update call. `PreviewPane`'s own heading remains raw-title-only, a separate, still-open instance of the same simplification, out of scope for this fix. See "P42-S3" in `PROGRESS.md` for why this was the actual scope of that session instead of a new `object-type-service` endpoint (the plan's original framing — a "≥3 frontends duplicate this logic" inconsistency — did not match the code: only this one function, in this one app, existed).

## Draft / pre-registration lifecycle (Post-Roadmap Phase 31 Session 2, [ADR 0113](../adr/0113-draft-registration-lifecycle.md))

- **`UploadForm`**: a "create as draft" checkbox, unchecked by default — checked, `uploadDocument()` sends `draft: true`, which the backend translates into `registered_at: null` and no `Kennzeichen` assignment.
- **`MetadataPanel`**: whenever the open document's `registered_at` is `null`, a banner is shown above the metadata form — a `.badge.draft` ("Entwurf") plus a "Registrieren" button that calls the new `registerDocument()` API function and feeds its result through the existing `onSaved` callback (same tab/state refresh path as a metadata save). No dedicated list-row indicator was added — the plan calls for the object's state to be visibly distinct, which the detail-view badge already satisfies; a drafts filter in `ExplorerPane` was not built, see ADR 0113 "Consequences".

## Classification level (14.2, Post-Roadmap Phase 31 Session 3, [ADR 0114](../adr/0114-per-document-classification-level.md))

- **`lib/classification.ts`**: pure helper functions `classificationRank()`/`raisableClassificationLevels()` — mirror `document_service.repository.CLASSIFICATION_RANK`, computing which levels a principal may raise TO from the current one (same testable, standalone-function pattern as `lib/kennzeichen.ts`).
- **`ClassificationPanel`**: attached below the metadata form, same standalone-panel pattern as `RetentionPanel`/`SignaturesPanel`. Shows the current level (or "Nicht eingestuft") to every viewer; principals with `admin.classification` (`permissions.includes(...)`, same RBAC UX pattern as `RetentionPanel`'s legal-hold gating) additionally see a `<select>` restricted to same-or-higher levels plus a raise button, calling the new `setDocumentClassificationLevel()` API function and feeding the result through `MetadataPanel`'s existing `onSaved` callback.
- **`PreviewPane`**'s version selector shows each version's own classification-level snapshot as a small badge (`.badge.classified`) — the first genuinely new per-version-only display in this codebase (previously only intrinsic, immutable version metadata like `is_conflict`/`comment` was ever shown per version, P23-S1).

## Document redaction (14.2, Post-Roadmap Phase 31 Session 4, [ADR 0115](../adr/0115-document-redaction-genuine-content-removal.md))

- **`RedactionModal`**: opened via a "Schwärzen" button in `PreviewPane` (only shown for a PDF current version). One page at a time (Previous/Next), fetched as a rasterized image via `getRedactionPreviewPageCount()`/`getRedactionPreviewPageImage()` (proxied through document-service). Click-drag over the image draws a rectangle; released drags with a size above a small threshold are added to a per-page region list — same percentage-of-image positioning technique as `PreviewPane`'s existing OCR word overlay, with new `mousedown`/`mousemove`/`mouseup` handlers for the drawing interaction itself (nothing else in this codebase draws new overlays interactively). "Schwärzung anwenden" calls `redactDocument()`, then triggers the same `onUploaded` workspace-context refresh callback `DockableDocumentArea` already uses after a regular upload (threaded through as `PreviewPane`'s new `onDocumentCreated` prop) — a redacted copy is a genuinely new document, not a new version of the current one.
- **`DerivedDocumentsPanel`**: attached below `MetadataPanel`'s form (same standalone-panel pattern as `RetentionPanel`/`ClassificationPanel`), shown only when `listDerivedDocuments()` returns at least one entry — the first UI surface for the previously write-only P6-S3 provenance fields. Each entry is a plain `<a href="/?document=ID">` (not an in-app tab-open callback): a real navigation, resolved by `DocumentWorkspace`'s existing direct-link mount effect (Post-Roadmap Phase 29, ADR 0109) — the simplest correct way to open an arbitrary document from a leaf panel with no workspace context of its own. A redacted copy additionally shows a `.badge.classified`-styled "Schwärzung" label.
- **`EinvoicePanel` (P103-S2, [ADR 0280](../adr/0280-e-invoices.md))**: in `MetadataPanel` directly below the form, shown only when the current version is an e-invoice (`getVersionEinvoice`, `null` on 404). „E-Rechnung“ with kind and format, then a definition list of the facts present: number, dates, seller (with VAT id), buyer, Leitweg-ID, order number, net/VAT/gross/amount due (`Intl.NumberFormat`), IBAN, payment reference, number of lines, supporting documents. For a pure XML invoice a note that the structured data counts legally. **Preview:** for `text/xml`/`application/xml` `PreviewPane` first asks `getVersionEinvoice`; an invoice skips the raw-text branch and waits for the `pdf_archive` rendition like an Office file, any other XML stays a text preview (`isXmlType`). Tests: `einvoice-panel.test.tsx`, two cases in `PreviewPane.test.tsx`.
- **`PreservationPanel` (P104-S3, [ADR 0279](../adr/0279-tr-esor-preservation-scoping.md))**: in `MetadataPanel` below the signatures, „Beweiswerterhaltung (TR-ESOR)".
  - **Data:** `listDocumentPreservation`, which needs only read access to the document.
  - **Per version:** „beweiswerterhaltend archiviert seit …" (or the state), the archive object (AOID), and the last check (green „gültig, Fassung unverändert" or red with the reason).
  - **Buttons:**
    - „Beweisnachweis herunterladen" (the `.ers`/`.xml`);
    - with `preservation.submit`: „Jetzt prüfen", and „Version n beweiswerterhaltend archivieren" for a current version not yet handed over.
  - **When it shows:** never for a reader without records and without the permission, and not without archival-service.
  - **Tests:** `preservation-panel.test.tsx` (4, incl. axe).
- **Batch scanning in `UploadForm` (P103-S2b, [ADR 0281](../adr/0281-batch-scanning.md))**: for a PDF or TIFF, where untyped documents may go (`allowed.untyped_documents`) and no signature file is attached, a fieldset „Stapelscan in einzelne Dokumente trennen“ with the mode „Leere Seiten“ (Einfach-Scan / Duplex-Scan / Nur Trennblätter) and „Trennblatt zum Ausdrucken“ (`downloadSeparatorSheet`, opened as a blob). Checked, it hides object type, attribute fields and draft; the upload sends `batchSplit` and the dialog stays open: `BatchSplitProgress` polls `getBatchSplit` every 2 s (up to 3 minutes), then lists the parts with their pages, what was removed and where the scan went, and reloads the folder. „Abbrechen“ becomes „Schließen“. Tests in `structure.test.tsx`.

## Accessibility pass: badges, icons, tagged-PDF export warning (14.2, Post-Roadmap Phase 31 Session 8, [ADR 0119](../adr/0119-accessibility-pass-badges-gender-neutral-text-tagged-pdf-warning.md))

- **Badges pair color with an icon and a real `aria-label`, never color alone** (WCAG 1.4.1): the version
  conflict badge (`.badge.down`, `PreviewPane`) gets a ⚠️ icon; the classification badge (`.badge.classified`,
  `PreviewPane`/`ClassificationPanel`) gets a 🔒 icon; each `aria-label` restates the badge's meaning in
  words (e.g. `"Einstufung: GEHEIM."` plus the existing tooltip text), not just the raw level string.
- **`.badge.classified` is no longer reused for the redaction badge** (`DerivedDocumentsPanel`) — a
  semantically backwards reuse found this session (a redacted copy has content *removed*, making it *less*
  sensitive than the original, not more). It now uses a new, neutral `.badge.redacted` class (bordered, no
  red fill) plus a ✂️ icon and `aria-label`.
- **`ClassificationPanel`'s current-level text** is now wrapped with an `aria-label` tying the raw level
  value back to "Einstufung", so a screen reader landing on it out of surrounding context (e.g. via
  region/heading navigation) doesn't read just a bare level string with nothing to anchor it.
- **High-contrast theme bugfix**: `globals.css`'s `[data-theme="high-contrast"]` badge-border override
  previously applied only to `.badge.down` — generalized to the base `.badge` class so every badge variant
  keeps a visible border once the theme's `--dms-*-bg` tokens flatten to the page background. A second,
  unrelated bug fixed in the same pass: this app's `globals.css` never defined `--dms-success`/
  `--dms-success-bg` (present in every other app's theme tokens), leaving `.badge.ok` (`BulkEditModal`)
  completely unstyled in all five theme blocks.
- **Tagged-PDF export warning**: `PreviewPane` fetches `getExportAccessibilityCheck()` proactively per
  active document/version (`GET /documents/{id}/export/accessibility-check`, see
  `docs/services/document-service.md` "Accessibility: Export Warning for Untagged PDFs") and, when the
  source isn't (or can't become) a tagged PDF, shows a non-blocking `role="status"` warning next to the
  "Exportieren" button — informational only, the export button itself is never disabled or gated by it.
  Since **P89-S3** ([ADR 0236](../adr/0236-pdf-ua-conformance-validation-scoping.md)) a tagged source
  that still breaks a checked PDF/UA rule gets a second hint listing the findings (no document language,
  not marked as tagged, figures without alternative text), worded as a simplified check rather than a
  certification. An unknown finding code from a newer backend shows as is.
- **General XDOMEA export for inter-agency handoff (14.2, Post-Roadmap Phase 31 Session 13a,
  [ADR 0127](../adr/0127-general-xdomea-export-abgabe-0401-synchronous-not-disposal-pipeline.md))**: a
  separate "Export für Behördenübergabe" button next to "Exportieren" — unlike the plain-PDF export, this
  needs the receiving authority's name, so clicking it opens an inline form (`<label>` + text input +
  submit/cancel, `.inline-form`) instead of firing immediately. Submit is disabled while the name field is
  empty. `exportDocumentXdomea()` (`lib/api.ts`) calls `archival-service`'s new
  `POST /xdomea/export/documents/{id}?leser_name=...` and downloads the returned ZIP as
  `<title>-abgabe.zip` via the same `triggerBrowserDownload` helper the plain export already uses.
  Case-level export has no `user-ui` entry point yet — `case-service`'s "Case" has no dedicated browsing
  view anywhere in this app to attach a button to, see the ADR's "Consequences".
- **General XJustiz export for inter-agency handoff (14.2, Post-Roadmap Phase 34 Session 2,
  [ADR 0140](../adr/0140-xjustiz-frontend-export-entry-point.md))**: the XJustiz counterpart, right next
  to the XDOMEA button above — "Export für Justizübergabe" (deliberately worded distinctly from
  "Behördenübergabe" so the two adjacent buttons aren't ambiguous), same inline-form interaction shape,
  labeled "Empfangende Justizbehörde" (reusing the existing gender-neutral "Empfangende X" construction)
  and a distinctly-labeled submit button ("Justiz-Paket exportieren", since both inline forms can be open
  at once). `exportDocumentXjustiz()` (`lib/api.ts`) calls `archival-service`'s
  `POST /xjustiz/export/documents/{id}?empfaenger_name=...` and downloads the returned ZIP as
  `<title>-xjustiz.zip`. Live-verified in a real browser via a one-off Playwright script (not a committed
  E2E spec, same precedent as the XDOMEA button never getting one either) — both buttons render side by
  side with clearly distinct labels, form submission triggers a real file download. No case-level XJustiz
  export entry point either, same reasoning as XDOMEA's own case-export gap above (P34-S3's own, separate
  concern).

## Signatures (3.10, since P6-S7)

New `components/SignaturesPanel.tsx`, rendered below the form in `MetadataPanel` — an add-on pattern like the OCR/renditions display in `PreviewPane` (own `list*` call, own load effect, non-blocking fallback UI), but as a separate section rather than within the preview itself, since it is document-bound, non-editable supplementary information.

- Loads `GET /api/signature-service/signatures?document_id=...` when a document is opened and shows, per signature, level, display name of the signer, and timestamp.
- **"Sign now"**: level selector SES/AES (QES is visible as an option but disabled — no configured QTSP connector, see `docs/services/signature-service.md`), `signerPrincipalId` is always `user.username` of the logged-in principal (`POST /api/signature-service/signatures`). A failure (e.g. object type requires a higher level) shows the error message delivered by the backend.
- **Only offered for signable documents** (bugfix after user feedback: the form previously appeared for every document, even though the Signature Service only accepts `application/pdf` anyway) — a dedicated load effect checks the `content_type` of the current version via `listDocumentVersions()`; if it is not `application/pdf`, only a notice text is shown instead of the form.
- **"Verify"**: `GET /api/signature-service/signatures/{id}/verify`, shows a valid/invalid badge per signature, on-demand instead of automatically on load (avoids unnecessary pyHanko verification calls for every displayed row).
- **Signing creates a new document version server-side** (the PAdES signature changes the PDF bytes, see ADR 0025). **Since P23-S7**, `PreviewPane`'s version selector updates automatically without the document needing to be reopened: `SignaturesPanel` and `PreviewPane` are independently mounted dockview siblings (`MetadataPanelContent`/`DocumentPreviewContent` in `DockableDocumentArea.tsx`), connected via a new "version bump counter per document ID" at `DocumentWorkspace` level (`versionBumps: Record<string, number>`, `bumpDocumentVersion(documentId)`) — passed through to both panels via `WorkspaceContext`. `SignaturesPanel.handleSign()` calls `onSigned(documentId)` on success, `PreviewPane` receives the current counter as a `versionBump` prop and has it in the dependency list of its version-load effect — a bump triggers the same `listDocumentVersions()` call that also runs on initial opening. Deliberately a counter instead of a boolean, so that repeated signing of the same document triggers again each time.

## Retention, legal hold & trash (5.2/5.2a, since P7-S1, extended to folders since P7-S1b)

`components/RetentionPanel.tsx`, rendered below the `SignaturesPanel` section in `MetadataPanel` — identical add-on pattern (own `list*` call, own load effect, non-blocking fallback UI):

- **Set retention**: date field (`retention_until`), a "full deletion" checkbox (`full_deletion`) and a reason text field shown when the checkbox is enabled, saved via `PUT .../retention`. Mandatory/optional for the reason is enforced **exclusively server-side** (`422` on violation of `RetentionConfig.deletion_reason_required`/`ObjectType.deletion_reason_required_override`, see `docs/services/document-service.md`) — the form itself does not pre-validate, only shows the error message delivered by the server. **Authorization (Post-Roadmap Phase 38 Session 3)**: this "Save" button (and its input fields) previously had NO role restriction at all, a real, separate gap from legal hold below — now disabled without `permissions.includes("admin.retention")`, the same UX-only pattern as the legal-hold gating, backed by a real server-side `admin.retention` check.
- **Legal hold**: shows the active hold (`GET .../legal-holds?document_id=...&active_only=true`) incl. creator/reason and a "Release" button, or — without an active hold — a form for setting one (`set_by` is always `user.username`, analogous to `signerPrincipalId` in `SignaturesPanel`).
- ~~No role restriction on who may set/release a legal hold~~ — **fixed in Post-Roadmap Phase 19 Session 10** ([ADR 0075](../adr/0075-legal-hold-rbac.md)): the button is only active if `permissions.includes("admin.legal_hold")` (`AuthContextValue.permissions`, populated via the new `getEffectivePermissions` API function, `GET /api/permission-service/effective-permissions/{sub}/root`) — the status display itself remains visible to every viewer, the server-side `403` remains the actual enforcement. **First UI-side role check against a real permission-service capability instead of a raw Keycloak realm role name** (unlike `MetadataPanel`'s `Kennzeichen` field below, which checks `user.realm_roles`) — ported from `apps/admin-ui`'s already-established `permissions`/`getEffectivePermissions` pattern.

**Trash** (`ExplorerPane`): the "show trash" toggle replaces the regular folder/document list with the documents deleted in the current folder **and** (since P7-S1b) folders (`GET .../documents/deleted?folder_id=...` + `GET .../folders/deleted?parent_id=...`), each row with a "Restore" button (`POST .../restore`). Deliberately **no** full special-area UI at this point (the "trash family" is Phase 15 "Special areas" per `IMPLEMENTATION_PLAN.md`) — only the minimal, immediately usable function, restricted to the currently open folder. ~~No installation-wide trash overview~~ — **closed at P15-S1**: `components/TrashPane.tsx`, a dedicated installation-wide "Trash family" special area with "Own deletion markings"/"Full trash"/"Classified trash" scopes, see "Trash family: personal & classified trash" below.

**Folder retention (5.2/5.2a, since P7-S1b)**: new `components/FolderRetentionModal.tsx` — content-identical to `RetentionPanel.tsx` (date, full-deletion checkbox, reason, legal-hold status/actions), but as a modal (reuses the existing `.modal-backdrop`/`.modal-content` classes, see `UploadForm.tsx`) instead of an add-on below a persistent metadata panel — for folders there is (unlike the currently open document) no such panel. Reachable via a 🕒 icon per folder row in `ExplorerPane.tsx`, directly next to the rename icon.

## Deletion request workflow & approval inbox (5.2, since P7-S1c)

Regular users can now only **request** a deletion instead of executing it directly — including the requirement that even a privileged person may not delete alone (four-eyes principle, `permission-service` already generically prevents initiator == approver).

- **`components/ContextMenu.tsx`** (new): generic, reusable right-click context menu component (positioned at the click point, closes on outside click/Escape) — deliberately not "just another button", since P7-S1d (favorites/"marking") can directly reuse the same mechanism. Replaces the previous, always-visible 🗑 button on folders (right-click as the only deletion path) and gives documents in `ExplorerPane.tsx` a deletion option in the UI for the first time ever (previously: no deletion UI, no `deleteDocument` function in `lib/api.ts`).
- **Dynamic labeling**: `ExplorerPane` loads `document.delete`/`folder.delete` `requires_approval` once (`getApprovalConfig`) and labels the menu entry accordingly ("Delete" vs. "Request deletion") — purely UX anticipation, the actual enforcement happens server-side independent of this. A `pending_approval` result shows a notice line instead of removing the row from the list.
- **`components/ApprovalsPane.tsx`** (new) + new `IconRail` entry "Approvals" (`WorkspaceView` extended by `"approvals"`): minimal approval inbox, lists open `document.delete`/`folder.delete` requests (two `listApprovalRequests` calls merged), approve/reject button per row. Approving is disabled for self-submitted requests (client-side anticipation of the rule already enforced server-side anyway). Deliberately filtered to only these two action types, no generic all-types inbox — per user feedback a preliminary stage toward a later-planned "administrative trash" (presumably Phase 15 "Special areas"). Lives in the User UI instead of the Admin UI, since regular users approve each other here, not an administrative process.

## Favorites/bookmark list (quick refinding, since P7-S1d)

Second user idea deferred at the P7-S1b plan approval, independent of retention/deletion — a purely personal bookmark on documents/folders, see new `services/favorite-service` (`docs/services/favorite-service.md`). Originally deliberately limited to **documents + folders** (follow-up question at the plan approval, see `PROGRESS.md`) — "Akte" (case file) in the original roadmap line was meant colloquially, not a case-binder UI, since `case-service` had no own UI in `user-ui` at the time. That dependency closed with "Umlaufmappen" (Post-Roadmap Phase 34 Session 3, see below) — case-binder favorites shipped in Phase 45 Session 2, see below.

- **Context menu entry** (`ExplorerPane.tsx`): the `ContextMenu` deliberately built generically in P7-S1c gets a second entry per row ("Add to favorites"/"Remove from favorites", label depending on the loaded membership status) — no new menu mechanism needed, exactly as envisioned in the P7-S1c planning. `ExplorerPane` loads all favorites of the current user once (`listFavorites`, a single call with no type filter, both object types at once) into a `"type:id"` set, reloaded after every change (server remains the source of truth, no optimistic update). Favorited rows additionally get a ⭐ prefix before the name. **Since P23-S5 also in `FolderTree.tsx`** (tree view): the same already-loaded `favoriteKeys` set is passed through as a new prop (no second `listFavorites` call, exactly the same `documentTypeById`/`kennzeichenShowByDefault` pass-through pattern as with the file-reference-number prefix, see below) — purely display, **no** toggle in the tree view itself, since `FolderTree` doesn't yet have its own context menu (that only comes with P23-S8).
- **`components/FavoritesPane.tsx`** (new) + new `IconRail` entry "Favorites" (`WorkspaceView` extended by `"favorites"`): resolves, per favorite, the display name live via `GET /documents/{id}`/`GET /folders/{id}` (new slim `lib/api.ts` wrappers `getDocument`/`getFolder` — both endpoints already existed, just no frontend function for them). A 404 during resolution (e.g. after the original has been deleted) is tolerated — the entry remains visible with placeholder text and removable via "Remove", instead of failing the whole list (`favorite-service` deliberately does not check referentially when creating, see its docs).
- **"Open" navigation without a new backend endpoint**: for a document, `DocumentWorkspace.handleOpenFavoriteDocument` directly calls the existing `openDocumentTab` (independent of the currently displayed folder) and switches the view back to "Documents". For a folder, `handleOpenFavoriteFolder` walks the `parent_id` chain client-side via repeated `getFolder` calls up to the root (`"root"`), to reconstruct the full breadcrumb path for the already-existing `navigateToFolder` (P5b-S4).
- **Case-binder favorites** (Phase 45 Session 2) — `favorite-service`'s `ObjectType` extended with `"case"` (no schema change needed, see its docs), `CasesPane.tsx` gets a ☆/★ `favorite-toggle` button in both the case list row and the case-detail heading (mirroring `ExplorerPane.tsx`'s existing "server remains source of truth, reload after every toggle" idiom, just as a visible icon button rather than a context-menu entry — the first visible favorite-star button in the app). `FavoritesPane.tsx` gained a third resolution branch (`getCase`) and an `onOpenCase` prop; `DocumentWorkspace.handleOpenFavoriteCase` sets a new `openCaseId` state and switches the view to "cases", read by `CasesPane` via a `useEffect` on that prop.

## Team workspaces "Teamspaces" (2.5, since P14-S6)

New `IconRail` entry "Team workspaces" (👥, `WorkspaceView` extended by `"teamspaces"`), see new `services/teamspace-service` (`docs/services/teamspace-service.md`) and [ADR 0043](../adr/0043-teamspace-service-membership-and-permission-integration.md).

- **`components/TeamspacesPane.tsx`** (new): master-detail view — own teamspaces + creation form on the left, on selection a detail area on the right with members/appointments/contacts. Management actions (remove member, delete teamspace, invite) are shown/hidden client-side based on the own `TeamspaceMember.can_manage_members` flag — pure UX, the actual enforcement lies server-side in `teamspace-service`.
- **Inviting by username instead of UUID**: `handleInvite` first calls the new `lookupUserByUsername()` (`GET /api/auth-service/users/lookup?username=`), only then `inviteTeamspaceMember()` with the resolved `id` — an unknown username returns `404`, shown as a generic error message (no distinction between "unknown" and "already a member", to avoid leaking more information than necessary).
- **"Open folder" navigation without a new backend endpoint**: `handleOpenTeamspaceFolder` resolves `root_folder_id` once via the existing `getFolder` and then uses the same `openFolderPath` helper extracted from the favorites-folder navigation (walks the `parent_id` chain up to `"root"`, reconstructs the breadcrumb path) — identical principle as opening a favorited folder (P7-S1d).
- **AD-group invitation** (Post-Roadmap Phase 74 Session 3, [ADR 0160](../adr/0160-teamspace-group-invitation-scoping.md)/[ADR 0217](../adr/0217-teamspace-ad-group-invitation-build.md)): a new "AD-Gruppen-Einladung" section — a bound-groups list (unbind button, manager-only), a group-name input + "Vorschau" button (`previewAdGroupMembers()`) showing the real current roster before "Gruppe binden" (`bindAdGroupToTeamspace()`) commits it. Member rows show `(über AD-Gruppe <name>)` next to a group-invited member's resolved name (`TeamspaceMember.source_ad_group_name`). Live-verified in a real headed browser session (screenshots): empty state, preview, and bound state all render correctly.

## Public share link (4.2a, since P14-S10)

See `docs/services/document-service.md` and [ADR 0047](../adr/0047-public-share-link-query-param-token-and-disable-semantics.md) for the backend side. Two new building blocks:

- **`components/ShareLinkModal.tsx`** (new): context menu entry "Share link for ..." in `ExplorerPane.tsx` — unlike the other context menu entries, only visible when `GET /api/document-service/share-link-config` reports `enabled: true` (`ExplorerPane` loads this once, same "stay at the safe default false on failure" fallback as with the other one-time-loaded configs) — implementation of the concept wording "no menu item" when disabled installation-wide. The modal itself lists existing links (active/expired/revoked), offers a creation form (date field "valid until") and a "Revoke" button per active link — same master-detail/modal pattern as `FolderRetentionModal.tsx`. The share URL itself (`{origin}/share?token=...`) is assembled client-side and shown in a `readOnly` field for manual copying (no clipboard button at the time this feature was built — `navigator.clipboard` had no precedent yet in this project; it does now, see "Authenticated direct links" below, but `ShareLinkModal` itself was not retrofitted).
- **`/share/` (`src/app/share/page.tsx`, new)**: the **only page of this app without `RequireAuth`** — reads `?token=` from `window.location.search` (not `next/navigation`'s `useSearchParams()`, which would have needed a Suspense-boundary detour under `output: "export"`), calls the two public gateway routes without a bearer token (`getPublicShareLink`/`publicShareLinkContentUrl`, `lib/api.ts`). Shows title/expiry date + a download link (`<a download>`, no blob detour via `fetch`, since the browser can handle the download directly via the URL); on `404`/`410` the error message delivered by the server is shown directly (transparently distinguishes between unknown/expired/revoked token, see ADR reasoning, no information leak since the requesting person already legitimately possesses the token).

## Delegation during absence (4.4a, since P14-S11)

New `IconRail` entry "Delegation" (🧑‍🤝‍🧑, `WorkspaceView` extended by `"delegations"`), see `docs/services/permission-service.md` and [ADR 0048](../adr/0048-delegation-lives-in-permission-service-no-task-assignee-retrofit.md).

- **`components/DelegationsPane.tsx`** (new): two sections instead of a master-detail view (no nested object like with teamspaces) — on the left, the delegations set up by oneself (`GET /delegations?delegator_principal_id=`, I am the represented person) incl. a creation form (delegation by username, same `lookupUserByUsername()` resolution as with teamspace invitations) and a revoke button per active entry; on the right a pure read list (`GET /delegations/active-for-deputy/{principal_id}`), for whom the logged-in person is currently entered as an active delegate — the actual acting "on behalf of" does not happen here, but during task completion in the Reviewer UI. **Since Post-Roadmap Phase 32 Session 2** ([ADR 0131](../adr/0131-delegation-scope-resolution-case-then-document.md)): the creation form gained a scope picker for the two dimensions that session activated at the backend — a multi-select of object types (reusing `listObjectTypes()`, already used elsewhere in this app) and a comma-separated text field for folder resource IDs (no folder-picker component exists anywhere in this app yet, same "restriction list as plain text" idiom already used for `admin-ui`'s role-permissions field). **Since Phase 53 Session 2** ([ADR 0154](../adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md)): a fourth field, `scope_case_resource_ids`, added the same way — comma-separated free text, no case-picker component exists either (case counts are comparable in scale to documents, so a `<select>` wouldn't scale the way it does for the much smaller object-type list). ~~`scope_process_definition_ids` (live since P17-S3) still has no UI — remains out of scope, was not silently closed alongside the case dimension.~~ — **closed in Phase 79 Session 1**: a `<select multiple>` over `listProcessDefinitions()` (already used elsewhere in this app, e.g. case-import), the same picker shape as the object-type dimension above rather than the two resource-id dimensions' free-text idiom, since process definitions are a comparably small, bounded list. All four scope dimensions now have UI.
- ~~**No scope editor** (object types/processes/folder areas) in this first UI iteration — the backend already fully supports the three scope fields (`scope_object_type_ids`/`scope_process_definition_ids`/`scope_folder_resource_ids`), but a new delegation via this UI is always "full takeover" (all three `null`). A targeted restriction is currently only possible via a direct API call — a deliberate scope boundary of this session (see ADR 0048 "Open Points"), since only `scope_process_definition_ids` is evaluated anyway at today's single check point (workflow-service).~~ — **stale, left un-struck since Post-Roadmap Phase 32 Session 2** (ADR 0131) actually added a scope editor for two of the four dimensions; corrected during Phase 53 Session 2's own docs pass. See the `DelegationsPane.tsx` bullet above for the current, accurate state (three of four dimensions now have UI; only `scope_process_definition_ids` remains API-only).

## Bulk metadata editing (Concept §8, since P14-S12)

See [ADR 0050](../adr/0050-bulk-metadata-edit-frontend-loop-over-existing-patch-endpoints.md) for the full architectural reasoning. **Deliberately frontend-only** — no new backend endpoint, the new `components/BulkEditModal.tsx` calls the already-existing single-PATCH endpoint individually for each selected object (`updateDocumentMetadata`/new `updateFolderAttributes` in `lib/api.ts`), so that exactly the same constraint check applies as with a single edit.

- **Multi-selection in `ExplorerPane.tsx`**: new checkboxes per row in the list view (no counterpart in the tree view — explicitly outside the scope of this session), selection as a `Set<"kind:id">` key (same pattern as the existing favorites keys), automatically cleared on folder change or toggling the trash. As soon as at least one entry is selected, a second toolbar row appears ("N selected", "Bulk edit" button, "Clear selection" button).
- **`BulkEditModal.tsx`** (new): requires a **homogeneous selection** (only documents OR only folders, all with the same, set `object_type_id`) — otherwise a blocking notice text instead of a form, since a single form can only meaningfully render a single attribute schema. On a homogeneous selection, loads the shared object type + its layout (`getObjectType`/`getObjectTypeLayout`, reuses `LayoutFormFields.tsx`) and renders a form with one input field per attribute. **A field left empty means "leave unchanged for this object", not "clear"** — on submit, only actually filled fields are merged into a copy of each object's own existing `attributes` (server replaces `attributes` entirely, no server-side merge — identical pattern to `MetadataPanel.tsx`'s single editing). `title`/name is deliberately not part of the form (no meaningful shared adoption of an identical name). After submitting, the modal shows a **result list per object** (success/failure, on failure the error message extracted from the `400` body) — deliberately not atomic, each PATCH call succeeds/fails independently of the others.
- **`folder-service` prerequisite**: dedicated research before implementation found that `PATCH /folders/{id}` previously only ran the object type constraint check on an actual move — fixed (see `docs/services/folder-service.md`), otherwise bulk editing of folders would have effectively not enforced the required constraint check.

## Trash family: personal & classified trash (2.5, since P15-S1)

New `IconRail` entry "Trash" (🗑️, `WorkspaceView` extended by `"trash"`), see `docs/services/document-service.md`/`docs/services/folder-service.md` and [ADR 0051](../adr/0051-papierkorb-familie-classification-via-object-type-scoped-global-endpoints.md).

- **`components/TrashPane.tsx`** (new): deliberately its own, installation-wide special area instead of an extension of the already-existing, folder-scoped trash toggle in `ExplorerPane.tsx` (which continues to show unchanged only what is deleted IN THE CURRENTLY OPEN folder). Three views via a `scope` toggle: **"Own deletion markings"** (always available, default), **"Full trash"** (only with the `dms-admin` realm role, client-side gated via `useAuth().user.realm_roles`, same pattern as `MetadataPanel.tsx`'s file-reference-number admin check — corresponds to `trash_hard_delete_admin_role`) and **"Classified trash"** — the latter exclusively for documents, no folders (the concept only classifies documents as classified material). **Since Post-Roadmap Phase 32 Session 4** ([ADR 0133](../adr/0133-document-service-classified-deletion-capability.md)), the classified-trash tab's visibility follows `permissions.includes("admin.deletion_classified")` instead of a realm role — the same system-native `permissions` array (from `useAuth()`, backed by `GET /effective-permissions/{principal}/root`) `RecordsQuarantinePanel.tsx`'s `admin.records_quarantine` check already uses, keeping the frontend gate in sync with the backend's own capability check rather than an independent realm-role guess.
- **"Permanently delete" button** only visible in the two admin views (`window.confirm()` confirmation before the actual `purgeDocument`/`purgeFolder` call) — the personal view only offers "Restore", matching the concept wording "regular users can only mark, not permanently delete".
- **Deliberately no "Open" button**: `folder-service`'s regular `GET /folders/{id}` treats a folder already in the trash as non-existent — name/attributes in the list itself already satisfy the concept goal "searchable/viewable".
- **`lib/api.ts`**: new `listDeletedDocumentsGlobal`/`listDeletedFoldersGlobal` (use the new `scope` query parameter instead of `folder_id`/`parent_id`) as well as `purgeDocument`/`purgeFolder` — existing `listDeletedDocuments`/`listDeletedFolders`/`restoreDocument`/`restoreFolder` reused unchanged.

## Quarantine area (2.5/10.3, since P15-S2)

New `IconRail` entry "Quarantine" (☣️, `WorkspaceView` extended by `"quarantine"`), see `docs/services/virus-scan-service.md`/`docs/services/document-service.md` and [ADR 0052](../adr/0052-quarantaene-bereich-internal-creation-endpoint-bypasses-rescan.md).

- **`components/QuarantinePane.tsx`** (new): unlike the trash (at least the personal view always available), per the concept there is NO generally accessible view here — the icon rail entry itself is client-side role-gated in `IconRail.tsx` (`useAuth().user.realm_roles.includes("dms-admin")`, corresponds to `quarantine_admin_role`) and invisible to all other users, not just the actions within it.
- **"Release"** opens a small inline form (title pre-filled with the original filename, optional target folder as free text instead of a dedicated folder picker — outside the session scope) instead of a single button as with the trash, since no document was ever created for the originally failed upload and `title` must therefore necessarily be supplied afterward.
- **"Permanently delete"** identical `window.confirm()` pattern as `TrashPane.tsx`'s purge button.
- **`lib/api.ts`**: new `listQuarantinedScans`/`releaseQuarantinedScan`/`purgeQuarantinedScan` against `virus-scan-service` (new `ScanResult` type).

## Records Quarantine (14.2, Post-Roadmap Phase 31 Session 5, [ADR 0116](../adr/0116-records-quarantine-destruction-scheduling.md), overview view since Post-Roadmap Phase 36 Session 2)

Not to be confused with the virus-scan "Quarantine area" above (`QuarantinePane.tsx`) — a structurally distinct feature (ADR 0116): records quarantine restricts the visibility of an already-existing, otherwise valid document (and can schedule its destruction via an optional `auto_delete_at`), whereas virus-scan quarantine holds uploads that never became a document at all. This section was previously entirely undocumented here despite the feature existing since P31-S5 — a pure documentation gap, closed in the same session that added the second component below.

- **`components/RecordsQuarantinePanel.tsx`** (P31-S5): per-document — rendered inside `MetadataPanel.tsx` whenever a document tab is open (`GET`/`POST /records-quarantine`, `POST /records-quarantine/{id}/release` against `document-service`). Gated by `permissions.includes("admin.records_quarantine")`, returning `null` entirely for anyone without it — deliberately unlike legal hold's always-visible status (`RetentionPanel.tsx`), since listing what's quarantined is itself the restricted content this feature exists to protect (see ADR 0116). Shows the active entry (set-by/reason/auto-delete date) with a release button, or a set-quarantine form (reason + optional auto-delete date) when none is active.
- **`components/RecordsQuarantineOverviewPane.tsx`** (new, Post-Roadmap Phase 36 Session 2): installation-wide cross-folder browsing view, new ungated `IconRail` entry "Schriftgutquarantäne" (🔏, `WorkspaceView` extended by `"recordsQuarantine"`, client-side gated the same way as the per-document panel — `permissions.includes("admin.records_quarantine")`, not a realm role), closing the gap ADR 0116's own "Consequences" named as a reasonable follow-up ("analogous to `TrashPane`'s admin/admin_classified scopes"). **No new backend endpoint was needed** — `GET /records-quarantine?active_only=true` (without a `document_id`) already listed every active quarantine installation-wide; this app had simply never called it without the filter before. Read + release only (mirrors `TrashPane`'s "list already-existing entries, act on them" shape) — starting a NEW quarantine remains `RecordsQuarantinePanel.tsx`'s per-document concern, since curating a reason/auto-delete date is most naturally done while already looking at the specific document. Each row resolves its document's title via `getDocument()` (the backend response carries no title, only `document_id`) and opens it via the standard `onOpenDocument` callback; a document no longer resolvable (e.g. hard-deleted via quarantine auto-expiry) shows a placeholder instead of a broken link.
- **`components/CasesPane.tsx`** gained a small quarantine indicator per document reference (Post-Roadmap Phase 36 Session 2) — `case-service`'s `GET /cases/{id}/documents` now additionally resolves `has_active_quarantine` per reference (`docs/services/case-service.md`); this app just renders it as trailing meta text next to the existing "added at" date, no new component.
- **`lib/api.ts`**: `listRecordsQuarantine`'s `documentId` parameter became optional (Post-Roadmap Phase 36 Session 2) — the backend's own `document_id` query parameter had always been optional, this app simply never exercised that. `CaseDocumentReference` gained `has_active_quarantine: boolean`.

## Inbox/outbox (2.5/3.3, since P15-S3)

New `IconRail` entry "Inbox/outbox" (📬, `WorkspaceView` extended by `"poststelle"`), see `docs/services/mail-connector.md` and [ADR 0053](../adr/0053-posteingang-postausgang-pop3-loopback-connector-and-cross-service-matching.md).

- **`components/PoststellePane.tsx`** (new): two tabs (inbox/outbox) in a single component instead of two separate panes — both directions are the same special area per Concept §2.5. The icon rail entry itself is role-gated (`dms-poststelle`, `IconRail.tsx`), no "personal" view like with the trash.
- **Inbox**: an inline form per message — with `status="proposed_match"` a "Confirm" button (title pre-filled with the subject, optional target folder override), with `status="unassigned"` an "Assign" button (title + target folder mandatory, optional case-binder assignment). Both states additionally with "Discard" (`window.confirm()` confirmation, same pattern as `TrashPane`/`QuarantinePane`).
- **Outbox**: list of already-sent messages plus a "New message" form (recipient/subject/text) — `sent_by` is set server-side from the authenticated principal, no field in the frontend form (see ADR 0053).
- **`lib/api.ts`**: new `listInboundMessages`/`confirmInboundMatch`/`assignInboundMessage`/`rejectInboundMessage`/`sendOutboundMessage`/`listOutboundMessages` against `mail-connector`.
- **Multi-inbox model & routing (14.2, Post-Roadmap Phase 31 Sessions 12a/12b, [ADR 0123](../adr/0123-multi-inbox-model-env-var-config-no-department-rbac-yet.md)/[ADR 0124](../adr/0124-mail-routing-hop-log-orthogonal-to-matching.md))**: `PoststellePane.tsx` fetches `GET /mailboxes` (`listMailboxes()`) once on mount, independent of the inbox/outbox reload cycle. A mailbox filter dropdown (`listInboundMessages(token, {mailboxId})`) and a "Weiterleiten" (route) action per unassigned/proposed-match message (`routeInboundMessage()`, target mailbox + optional reason) only render once more than one mailbox is configured (`mailboxes.length > 1`) — hidden entirely for a single-mailbox installation, since a filter with one option or a route action with no valid target could never do anything useful. Mailbox IDs are resolved to display names client-side from the fetched list (`GET /mailboxes` is small and complete, no separate resolution call needed — the same already-documented raw-ID-display gap this project has elsewhere is thereby avoided here specifically). Each message's routing history (`InboundMessage.routing_log`) renders as a small list below its attachments when non-empty.
- **Postbuch register (14.2, Post-Roadmap Phase 31 Session 12c, [ADR 0125](../adr/0125-postbuch-register-in-service-filtering-no-search-service.md))**: `PoststellePane.tsx` gained a third tab, "Postbuch" (`searchRoutingLog()` against `GET /routing-log`), gated on `mailboxes.length > 1` like the mailbox filter/routing action above — with one mailbox, routing (and thus a routing register) can never have happened. A mailbox filter `<select>` reloads immediately on change; a subject search input uses an explicit `<form onSubmit>` submit (`reload(queryOverride?)`, the override parameter deliberately excluded from the memoized `reload` callback's own dependency array) rather than reloading per keystroke — same pattern as `AussonderungPane`'s `query`/`runSearch`. Each result row shows the message's subject, the hop (`from → to`, `routed_by`, optional `reason`), its current mailbox, and its status.
- **Sender (P103-S1, [ADR 0161](../adr/0161-mail-connector-graph-backend-scoping.md) addendum)**: when `GET /mailboxes` lists an enabled Microsoft 365 mailbox (`inbound_protocol: "graph"`, `sender_address`), the compose form in the outbox shows an „Absender" select: „Poststelle (Standardabsender)" (SMTP) or „Name (address)". `sendOutboundMessage(token, {…, fromMailboxId})` sends it as `from_mailbox_id`. Without such a mailbox the select doesn't render. i18n `poststelle.fromLabel`/`fromDefault`. The shared inline-form rule in `globals.css` (`.inline-form`, `.poststelle-action-form` and the others in that list) now wraps (`flex-wrap: wrap`), and its labels and selects are capped at the pane's width: on a narrow screen the compose form ran off the right edge before.

## Contacts (2.5/4.4/7.4, since P15-S4)

New `IconRail` entry "Contacts" (📇, `WorkspaceView` extended by `"kontakte"`), see `docs/services/auth-service.md` and [ADR 0054](../adr/0054-kontakte-directory-independent-second-federation-identity-per-installation.md).

- **`components/KontaktePane.tsx`** (new): unlike trash/quarantine/inbox-outbox, this special area is "local, always available" per the concept — **no** role gate, neither on the component nor on the icon rail entry (which is always rendered unconditionally, no `useAuth()` check like with the other special areas).
- Search input + button instead of live search on keystroke (deliberately simple, no debouncing/autocomplete effort for this session). A checkbox "Also search federated installations" appears only when `GET /users/directory/federation-status` returns `enabled=true` (queried once when the component loads) — federated matches are shown in a separate list labeled with the installation name.
- **`lib/api.ts`**: new `searchDirectory`/`getDirectoryFederationStatus`/`searchFederatedDirectory` against `auth-service`.

## Archival access area (2.5/5.6, since P15-S5)

New `IconRail` entry "Archival" (🗄️, `WorkspaceView` extended by `"aussonderung"`), see `docs/services/archival-service.md` and [ADR 0055](../adr/0055-aussonderungs-zugriffsbereich-hydrated-read-only-view.md).

- **`components/AussonderungPane.tsx`** (new): unlike contacts (P15-S4, ungated), role-gated like quarantine/inbox-outbox — icon rail entry only visible with the `dms-admin` realm role (`ARCHIVAL_ACCESS_ROLE`, same default as archival-service's `archive_retrieval_role`). Loads the full list on opening (`GET /released-items`), search input + button filters server-side against title/file reference number or name/case number. Every row shows type (document/case binder), title, file reference number/case number (if present), archival date and — only for documents — the calculated deletion date (`purge_at`).
- **Only already-existing actions, no new mutations**: "Retrieval" (documents, `POST /archival-transfers/{id}/retrieve`, reloads after success — the transfer remains `released` afterward, but `released_at` is reset) and "Download package" (case binders, `GET /case-archival-transfers/{id}/package`, blob download via `URL.createObjectURL` — same pattern as `PreviewPane`'s `triggerBrowserDownload`, rebuilt locally here in the pane instead of a shared utility, since it is this pane's only download action).
- **`lib/api.ts`**: new `listReleasedItems`/`retrieveArchivalTransfer`/`downloadCaseArchivalPackage` against `archival-service`.

## Structure templates (2.5/7.3, since P15-S6)

New `IconRail` entry "Templates" (📐, `WorkspaceView` extended by `"vorlagen"`, ungated like contacts), see `docs/services/folder-service.md` and [ADR 0056](../adr/0056-struktur-vorlagen-folder-service-json-tree-no-attribute-values.md). Last new special area of Phase 15.

- **`components/VorlagenPane.tsx`** (new): a form for capturing (source folder ID, name, optional description → `POST /folder-templates`), a list of existing templates with "Apply" (inline form for the target folder ID, analogous to `QuarantinePane`'s release form) and "Delete" (with confirmation dialog). Source/target folders are deliberately captured as raw text IDs, no folder tree picker — identical, already-established pattern as `QuarantinePane`/`PoststellePane` (P15-S2/S3).
- **`lib/api.ts`**: new `listFolderTemplates`/`getFolderTemplate`/`createFolderTemplate`/`deleteFolderTemplate`/`applyFolderTemplate` against `folder-service`.
- **Phase 15 thereby fully complete** — `graphify dms/ --update` run following this session.

## Case browsing: "Umlaufmappen" (14.2, Post-Roadmap Phase 34 Session 3, [ADR 0141](../adr/0141-case-browsing-ui-user-ui-list-detail.md))

New `IconRail` entry "Umlaufmappen" (🗃️, `WorkspaceView` extended by `"cases"`, ungated like contacts/templates — matches `case.read`'s "everyone" default, [ADR 0070](../adr/0070-case-service-rbac.md)). `case-service`'s "Case" concept has no other browsing UI anywhere in this project; this is its first, deliberately minimal one. "Umlaufmappe"/"Umlaufmappen" is this project's established German term for the concept (already used by `AussonderungPane.tsx`'s `kindCase` i18n key), not "Fall"/"Fälle".

- **`components/CasesPane.tsx`** (new): a flat list (`GET /cases`, optional status filter dropdown: Alle/Offen/Abgeschlossen) — clicking a row loads and shows a detail view (`GET /cases/{id}`) with the case's fields (name, vorgangsnummer, status, created date) and its document references (`GET /cases/{id}/documents`). ~~Each reference renders as a clickable button showing the raw `document_id` (no title resolution — would mean an extra `getDocument()` call per row on every render)~~ — **closed in Phase 45 Session 5**: `CaseDetail`'s `reload()` now batch-resolves every non-deleted reference's title via `Promise.all(getDocument(...))` right alongside `listCaseDocuments()`, same idiom as `RecordsQuarantineOverviewPane.tsx`'s own per-row title resolution above (the backend response carries no title, only `document_id`) — a failed resolution (rare, e.g. hard-deleted without `document_deleted_at` ever being set) shows a non-clickable "Dokumenttitel nicht verfügbar" placeholder instead of a broken link, mirroring that same precedent. The row still opens the document via the existing `getDocument()` + `onOpenDocument` flow on click (a second, separate call — not deduplicated with the batch resolve, same acceptable duplication `RecordsQuarantineOverviewPane.tsx`'s own `handleOpen` already has), unless `document_deleted_at` is set, in which case a non-clickable "Dokument gelöscht" placeholder renders instead. Gated on `permissions.includes("archival.write")` (not the pane itself, only these buttons): "Export für Behördenübergabe"/"Export für Justizübergabe" (calling the new `exportCaseXdomea`/`exportCaseXjustiz`, mirroring `PreviewPane.tsx`'s document-level buttons, ADR 0126/ADR 0140) and, in the case-detail view, "XDOMEA-Import"/"XJustiz-Import" (inline forms: file upload + target folder ID → `importXdomeaIntoCase`/`importXjustizIntoCase`, both always attaching resulting documents to the currently-open case — a deliberate scope choice for this detail-view form, not a limitation).
- **Since Post-Roadmap Phase 42 Session 1**: new `NewCaseImportSection` component, rendered in the case LIST view (above the list, gated the same way on `archival.write`) rather than the detail view, since it creates a case rather than attaching to one. Fetches `listProcessDefinitions()` on mount and renders nothing at all if the installation has none configured (avoids showing a dead-end form). Otherwise renders the same two collapsible XDOMEA/XJustiz import forms as the detail view, but with a `<select>` populated from the fetched process definitions instead of a case-ID field, and calls `importXdomeaIntoCase`/`importXjustizIntoCase` with `processDefinitionId` set (never `caseId`); on a successful import (`result.case_id` present) the pane reloads its list and navigates straight into the newly created case. This closes the process-definition-picker gap noted in `docs/services/archival-service.md`'s XDOMEA import Open Points — the picker is a plain `<select>` of definition names, not a full `process-designer`-style picker.
- **`lib/api.ts`**: new `Case`/`CaseDocumentReference` types, `listCases`/`getCase`/`listCaseDocuments` against `case-service`, `exportCaseXdomea`/`exportCaseXjustiz`/`importXdomeaIntoCase`/`importXjustizIntoCase` against `archival-service`. **Since Post-Roadmap Phase 42 Session 1**: new `ProcessDefinition` type and `listProcessDefinitions()`; `importXdomeaIntoCase`/`importXjustizIntoCase` signatures widened to accept either `caseId` or `processDefinitionId` (sending whichever is set); `XdomeaImportResult` gained `skipped_document_count`/`skipped_schriftstueck_count` (mirroring the backend response fields, see `docs/services/archival-service.md`).
- **Since Post-Roadmap Phase 36 Session 2**: each document reference row additionally shows a quarantine indicator when `has_active_quarantine` is set (ADR 0116) — see "Records Quarantine" below.

### Circulation folders with an editable route (P93-S3, [ADR 0249](../adr/0249-changing-running-processes-and-lane-semantics.md))

`components/CirculationRoute.tsx`:
- **"Neue Umlaufmappe"** on the case list (for everyone, `case.write` is checked server-side): title,
  procedure (the "Umlauf" template preselected, any other definition selectable) and, for a circulation
  definition, the first route - steps of kind Mitzeichnen / Zeichnen / Zur Kenntnis / Bearbeiten, for a
  person (typed as a username, resolved with `lookupUserByUsername`) or a group (by name), with a note.
  "Umlaufmappe starten" needs at least one step.
- **"Laufweg"** in a case's detail (only when the case's instance is a circulation): every step with
  its state - done by whom and when, "liegt gerade hier", pending, struck or recalled with the reason.
  With `can_edit`: one mandatory "Begründung der Änderung", then move a pending step earlier/later,
  strike it, add a step "als nächster Schritt" or "am Ende", and "Zurückholen …" the current step to the
  author, an earlier participant or anyone else. Each change sends `expected_version`; a `409` reloads.
- **Tests:** `circulation-route.test.tsx` (7); e2e `circulation.spec.ts` (start a folder, add a
  co-signer, strike a step, send back to the author; no overflow at 1400/768/390).

### Geschäftsgang in the route editor and the Zeichnungsleiste (P109-S4, [ADR 0293](../adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md))

- **Kinds:** Mitzeichnen, Votum, Zur Kenntnis, Bearbeiten, Billigen, Schlusszeichnen (older „Zeichnen"
  steps still show); „Neue Umlaufmappe" can put a step „parallel zum vorherigen Schritt".
- **Positions:** parallel steps share one numbered entry („1. Parallel (2 Schritte)"); moving acts on a
  whole position (`reorderRoute` with `groups`); adding offers next/end with „parallel" or „parallel zum
  aktuellen Schritt"; with several open steps each has its own „… zurückholen" (`stepId`).
- **Closing:** for each step in the route's `closable` list „Abschließen …" (or „Abschließen für X …" as
  deputy, „Rücklauf entscheiden …" for a Rücklauf) opens the outcome of its kind and the Votum - required
  for a refusal, an Anmerkung and a Votum step; a refusal says the folder goes back to the author
  (`closeRouteStep`). Needs no edit rights; the server checks again.
- **Zeichnungsleiste** (`components/SigningStrip.tsx`) below the route: kind, who (with „i.A." or „i.V.
  für"), outcome, Votum, when and the version of each document seen; choosing a document shows its
  version per signature and „seitdem geändert" when it has a newer one. The PDF page follows in S4b.
- **Tests:** `circulation-route.test.tsx` 11 (+4, two with axe).
- **Presets (P109-S4b):** „Neue Umlaufmappe" offers the route presets (`listRoutePresets`). Choosing one
  fills the route; a step without a person or group shows „noch offen" with a field to fill in, and
  „Umlaufmappe starten" waits until none is open. Test: +1 (with axe).

## Hand-folder/work-tray overview (14.2, Post-Roadmap Phase 35 Session 4, [ADR 0146](../adr/0146-hand-folder-cross-index-and-work-tray-browsing.md))

New `IconRail` entry "Hand-Ordner/Arbeitsvorrat" (🗂️, `WorkspaceView` extended by `"handFolders"`, ungated like "Umlaufmappen" — row-level permission filtering already happens server-side). Closes ADR 0118's own named gap: hand folders/work trays previously had NO installation-wide browsing surface, only per-folder (`HandFolderReferencesModal.tsx`).

- **`components/HandFolderOverviewPane.tsx`** (new): two independent lists, one pane. **Hand-folder references** — `search-service`'s new `GET /folder-references` (already permission-filtered per row server-side against each reference's own folder), rendered as a table (folder, document title, added by, added at); clicking the folder/document cell resolves it (`getFolder`/`getDocument`) and navigates via the same callbacks `TeamspacesPane.tsx`/favorites already use (`onOpenFolder`/`onOpenDocument`, `DocumentWorkspace.tsx`'s new `handleOpenHandFolder` mirrors its existing `handleOpenTeamspaceFolder` exactly). **Work tray** — reuses the existing document search (`searchDocuments(token, {registered: false})`, new parameter, ADR 0146) rather than a new index, since ADR 0118 deliberately never made work trays a new entity; lists every still-unregistered document across every folder in the installation.
- **`lib/api.ts`**: new `FolderReference`/`FolderReferencesResponse` types and `listFolderReferences()` against `search-service`; `SearchParams` gained `registered?: boolean` (`searchDocuments`) — `DocumentSummary`/`SearchResult` already carried `registered_at`, previously unused by this app.

## Follow-up reminders (Wiedervorlagen, P90-S2, [ADR 0246](../adr/0246-follow-up-reminders-in-favorite-service.md))

The UI for favorite-service's reminders (P90-S1).

**`ReminderModal`:** opened from four places:
- the document and folder context menus ("Wiedervorlage für „…“ …");
- the document preview ("Wiedervorlage …");
- the alarm-clock button next to a case's favorite star.

It offers:
- **Presets** "Morgen", "In einer Woche" (the default) and "In einem Monat", each at 09:00 local.
- **Date, time and note.** Local inputs are sent as an ISO instant with a zone.
- **The open reminders already on the object,** with done and delete, so a second one is a deliberate
  choice.

**`RemindersPane`** ("Wiedervorlagen", alarm clock on the icon rail):
- **Groups:** "Fällig", "Anstehend" and "Zuletzt erledigt" (the latest 20, collapsed).
- **Names** are resolved live like `FavoritesPane`. An unreadable or deleted object stays listed with a
  placeholder, so the reminder can still be completed.
- **Rows** stack when and what, the note, and the actions (open, done, "Morgen", "Nächste Woche",
  delete; reopen for done ones), so they wrap without collisions at 390 px.
- **Dates** are formatted in the app's language, not the browser's.

**Badge:**
- The rail button shows the due count (`GET /reminders/due-count`).
- It refreshes every minute (the server poll's cadence), on every view change, and on the
  `dms:reminders-changed` window event that every reminder action dispatches.
- It is the reminders' main signal, since no view lists a person's own in-app notifications.

**`?case=` direct links:** reminder mails carry them since P90-S1. They open the case view (see
"Authenticated direct links").

**Verification:**
- **Vitest:** `tests/reminders.test.tsx` (the date helpers, the pane's groups and actions, the dialog,
  the badge) and the `?case=` test in `document-workspace.test.tsx`.
- **e2e:** `e2e/reminders.spec.ts` sets a due reminder from a folder's context menu, sees the badge and
  the due row, then snoozes, completes and deletes it, with screenshots at 1400/768/390.

## Watch subscriptions (P90-S4, [ADR 0256](../adr/0256-watch-subscriptions-in-favorite-service.md))

- **Context menu:** documents and folders have ""…" beobachten"/"nicht mehr beobachten" (ExplorerPane
  loads the caller's watches like its favorites).
- **Favorites view:** a "Beobachtet" section with open and stop watching.
- **Layout fix:** the favorites view's rows now wrap name and buttons. The shared `.entry-row` let them
  overlap at 390 px, which was already the case for favorites before.
- **Quotes:** the new context-menu labels (and P90-S2's reminder entry) use the same straight quotes as
  the existing entries.

## Theming (Concept 8, since P4-S6)

`src/lib/theme-context.tsx` (`ThemeProvider`/`useTheme()`): light/dark/high-contrast/automatic, toggled via the `ThemeSwitcher` in the header's account menu (the `IconRail`'s settings popover until P86-S1). Stored cross-device on the user account (`GET/PUT /api/auth-service/me/preferences`), see [ADR 0009](../adr/0009-cross-ui-theming-profile-persistence.md) for the reasoning (Keycloak attribute instead of a new persistence building block) and the pitfall found in the process (declarative user profile silently discards undeclared attributes). `localStorage` (`dms.theme`) serves as an immediately available cache, among other things so that the login page also has a theme without a session. `data-theme` on `<html>` controls the entire stylesheet via CSS variables (`--dms-bg`, `--dms-fg`, `--dms-border`, `--dms-accent`, ...) (`globals.css`).

**Since Phase 49 Session 2** ([ADR 0168](../adr/0168-shared-design-tokens-and-scales.md)): `globals.css`'s own `--dms-*` color-token declarations (the `:root`/`@media`/`[data-theme]` blocks) removed and replaced by `@import "../../../../libs/dms-ui/tokens.css";` — the shared, de-drifted token source built in Phase 48 Session 1. This app was one of the three (with `admin-ui`/`process-designer`) still carrying the unfixed high-contrast `--dms-accent-bg: #ffff00` bug; adopting the shared file fixes it. App-specific pieces stayed in `globals.css`: the `dockview` library variable mappings (`--dv-*`, this is the only app using `dockview`), the `.badge`/`.icon-rail-active` high-contrast border/color overrides.

**Since Post-Roadmap Phase 75 Session 1** ([ADR 0218](../adr/0218-tailwind-css-v4-tooling-foundation.md)): `tailwindcss`/`@tailwindcss/postcss`/`postcss` added as devDependencies, a new `postcss.config.mjs`, and `libs/dms-ui/tailwind-preset.css` imported into `globals.css` (mapping Tailwind utility classes onto the `--dms-*` tokens above) — tooling only, this app's own UI is unchanged (preflight deliberately omitted for now, see the ADR); the actual redesign starts at P75-S2.

**Since Post-Roadmap Phase 75 Session 2** ([ADR 0219](../adr/0219-login-page-tailwind-redesign-accent-fg-token-cascade-fix.md)): `/login` rebuilt as a centered card (`rounded-lg border bg-surface shadow-lg`) with labeled inputs, visible focus rings, and an error alert, replacing the old bare `<main>`/`<form>` layout — the first real Tailwind visual redesign in this repo. Uses the new `--dms-accent-fg`/`--color-accent-fg` token (added this session, see the ADR) on the primary button instead of a hardcoded `text-white`, after a WCAG contrast failure was found live in the dark and high-contrast themes. Live-verified in all three themes plus the error/focus states, and against the real running Docker container.

**Correction (Post-Roadmap Phase 75 Session 3, [ADR 0220](../adr/0220-office-addin-tailwind-rollout-primary-button-border-fix.md))**: the login submit button was silently relying on the browser's default unstyled `<button>` border (invisible in a screenshot, found via `getComputedStyle()` while verifying `office-addin`'s rollout) — fixed with an explicit `border-0`.

**Correction (Post-Roadmap Phase 75 Session 3 continuation, [ADR 0221](../adr/0221-migration-console-tailwind-rollout-form-font-inherit-fix.md))**: login inputs were rendering in `Arial` instead of this app's own font stack (no global `input,select,button,textarea{font:inherit}` reset existed) — fixed with a small `@layer base` addition to `globals.css`. This is a surgical fix only; this app's own full Tailwind rollout beyond the login page is still its own future dedicated session, not attempted here.

**Since Post-Roadmap Phase 75 Session 10** ([ADR 0227](../adr/0227-user-ui-tailwind-shell-and-shared-class-conversion.md)): converted the shell/chrome layer (`DocumentWorkspace`'s workspace/top-bar wrapper, `IconRail`, `ContextMenu`, `ThemeSwitcher`, `LocaleSwitcher`, `RequireAuth`, `MaintenanceBanner`, login/callback/share pages) plus every single-element shared class (`.hint`/`.error-text`/`.empty-state`/`.actions`/`.pane-heading`, 18-29 files each) to Tailwind utilities. Found and fixed four pre-existing dead-CSS-class bugs (`.maintenance-banner` never defined — this app's maintenance banner rendered unstyled, same bug independently present here as in admin-ui; two hint modifier classes that added nothing; `.signature-actions` never defined). Found and fixed two real regressions before shipping: a margin-utility conflict in 6 modal headings (both `m-0` and `mb-3` present simultaneously after the bulk `.pane-heading` conversion, since `.modal-header .pane-heading` used to override the margin), and a background-utility conflict freshly introduced in `IconRail.tsx`'s own conversion (`bg-transparent` and `bg-accent-bg` both present on active buttons, silently breaking the active-view highlight) — both caught via computed-style probing before the Docker image shipped. The remaining shared classes (dockview theming, `.badge` + modifiers, redaction/OCR-specific classes, `.share-card`, etc.) stay as deliberately-kept permanent component classes for now — see the ADR for the full reasoning.

**A second, more subtle high-contrast bug found and fixed live, hiding behind the first one**: a pre-existing override, `:root[data-theme="high-contrast"] { --dv-activegroup-visiblepanel-tab-color: #000000; }`, forced the active `dockview` tab's text to black specifically to stay legible against this app's own then-yellow `--dms-accent-bg`. Once the shared file's corrected value (`#000000`, matching ADR 0135) is adopted, that same override would instead pair **black text on a now-black background** — a new illegible pairing occupying the exact spot the original bug used to. Removed rather than carried over; confirmed live via Playwright (opening the workspace and inspecting the `dockview` tab bar in high contrast shows normal white-on-black text, matching how light/dark already worked). Component-level hardcoded spacing/radius/shadow/font-size values throughout the rest of `globals.css` were also switched to the new scale tokens where they matched a step — including the `dockview` variable defaults themselves (`--dv-border-radius`, `--dv-floating-box-shadow`, etc.), which happened to exactly match `--dms-radius-sm`/`--dms-shadow-lg`.

## i18n: English Translation + Locale Switcher (Concept 8, Phase 47 Session 3, [ADR 0167](../adr/0167-locale-switcher-pattern-and-office-addin-host-locale.md))

Own `src/i18n/en.json` — a full English translation of all 574 keys in `de.json` (established German→English terminology reused throughout: "Umlaufmappe" → "case binder", "Aussonderung" → "records disposal", "Handakte"/"Hand-Ordner" → "hand folder", "Kennzeichen" → "file reference number", "Postbuch" kept as its literal name, matching `mail-connector`'s own English docs). `I18nProvider`'s previously-static `locale` prop replaced by a new `LocaleProvider`/`useLocale()` (`lib/locale-context.tsx`) — the exact hydration-safe pattern proven in `process-designer` (P47-S1) and already propagated to `reviewer-ui`/`migration-console` (P47-S2): starts at `defaultLocale` (matching this static export's server-rendered markup, avoiding the React error #418 hydration mismatch found in P47-S1), applies a cached `localStorage` value only in a post-mount `useEffect`, syncs from `/me/preferences` once authenticated, write-through `setLocale` with fire-and-forget server persistence. A new `LocaleSwitcher.tsx` mirrors `ThemeSwitcher.tsx` and is wired into the same `IconRail` settings popover, right next to it.

## Filing Structure (P91-S3, [ADR 0255](../adr/0255-enforced-filing-structure.md))

`lib/structure.ts` `useAllowedChildren(token, folderId)` asks object-type-service what may be created
in a folder (its class, or the root): `undefined` while loading, `null` if the rules can't be read
(the forms then offer everything, and the server decides).
- **"Neuer Ordner":**
  - offers only the admitted folder classes, with the class's default preselected;
  - "ohne Objekttyp" only where untyped folders are allowed;
  - "Hier dürfen keine Unterordner angelegt werden" when nothing is;
  - under a template-only class, a note with "Struktur aus Vorlage anlegen" instead of the form.
- **Upload:** only the admitted document types, the default preselected; "ohne Objekttyp" only where
  allowed; a note and a disabled button when the folder admits no documents.
- **"Struktur aus Vorlage in „…“ anlegen …"** in the folder context menu (`TemplateApplyModal`): only
  templates whose top folder fits. It waits for the rules, so it never briefly offers too much.
- **"Vorlagen" pane:** creating and deleting only with `admin.object_config` (templates are
  admin-managed since P91-S2b); applying stays open to everyone.
- **Errors:** `detail.errors` lists are shown as text (`extractErrorMessage`).

## Upload by Right-Click and Filtered Listings (P91-S4, [ADR 0259](../adr/0259-listings-show-only-what-the-caller-can-read.md))

- "Hochladen in "…" …" in the folder context menu (list and tree) opens the upload dialog for *that*
  folder. The dialog's heading names the target ("Dokument hochladen in „…“").
- Folders and documents the user can't read no longer appear, because the server filters the listings.
  Nothing changed in the UI for that.

## Incoming Signatures (P92-S3, [ADR 0248](../adr/0248-validating-externally-signed-incoming-documents.md))

- **Badge in the document list** (`SignatureBadge`, `lib/incoming-signatures.ts`): one batched
  `GET /incoming-signatures/summaries` per listing (chunks of 200); the summary of the document's current
  version decides: "Qualifiziert signiert" (QES), "Gültig signiert", "Signatur ungültig" (failed or
  changed after signing), "Signatur nicht prüfbar". Text carries the meaning; the badge tone supports it.
  A failed request leaves the badges out. Not yet in the tree view or the search results.
- **"Eingegangene Signaturen"** (`IncomingSignaturesSection`, in `SignaturesPanel` for PDFs): the current
  version's latest run - per signature the indication, the signer's common name (full subject as a
  tooltip), qualification, the proven time (from a timestamp) or else the claimed one, coverage, trust
  source and, for a failure, the reason in plain German; document timestamps as "Zeitstempel von …".
  "Prüfbericht herunterladen" (ETSI XML) and "Erneut prüfen" (queues a run, then polls until it appears).
- The existing text for own signatures now says "In OG Doc wurde dieses Dokument noch nicht signiert", so
  it doesn't contradict a signed incoming document; the sign row wraps on narrow screens (the button was
  cut off at 390 px).
- **Tests:** `incoming-signatures.test.tsx` (badge kinds, section rows, failure reason, nothing checked,
  report download, re-check polling); a badge case in `document-workspace.test.tsx`; e2e
  `incoming-signatures.spec.ts` (two signed fixture PDFs - valid against an installation anchor, changed
  after signing - badges, section, report download, re-check, no overflow at 768/390). Fixtures in
  `e2e/fixtures/` (a test CA valid until 2046).

## Detached Signature on Upload, CAdES Rows, Document Actions (P92-S4)

- **Upload form:** "+ Abgesetzte Signatur (.p7s) hinzufügen" reveals an optional field; the `.p7s` is
  uploaded right after the document, as its signature (`derivation_type="signature"`). If only the
  signature upload fails, the document stays filed and the message says so.
- **"Eingegangene Signaturen"** is shown for every format now (a `.p7m`, or a `.p7s` attached to any
  document); CAdES rows name their source ("Signaturdatei: …" or "eingebettete Signatur (.p7m)").
- **Document actions (user feedback in P92-S4):** the preview's eight equal buttons, packed without
  spacing, are one toolbar ("Aktionen für …"): "Herunterladen", "In … öffnen" where it applies, and
  "Weitere Aktionen ▾" (export, follow-up, agency and court handover, copy link, redact for PDFs).
  The tree's and list's document context menu offers the same: open, download, export as PDF, agency
  and court handover, then follow-up, link, sharing, favourite, watch, and deleting last. Actions that
  need the preview (download, exports, handover forms) open the document and run there once
  (`lib/document-actions.ts`, `pendingActions` in `DockableDocumentArea`'s context).
- **Tests:** a signature upload and a context-menu action (tree → handover form) in
  `document-workspace.test.tsx`; `PreviewPane.test.tsx` goes through "Weitere Aktionen"; e2e: CAdES
  upload with `.p7s` through the form plus `.p7m` extraction, and the preview toolbar.

## Pane height (after P96-S3, user report)

user-ui loads Tailwind without preflight, so boxes default to `content-box`. The dockview panes
(`.explorer-pane`, `.trash-pane`, … in `globals.css`) have `height: 100%` plus padding. That made each
pane 2 × space-4 taller than its container, and dockview clips the overflow (`overflow: hidden`), so
the last entry was cut off when scrolled to the end. The panes and `.preview-text`
(`max-height: 100%` plus padding and border) now use `box-sizing: border-box`.

## Storage quota notice (P102-S7, [ADR 0278](../adr/0278-storage-quotas.md))

- **Notice:** the upload form asks `storage-quotas/for-folder/{id}` for the target's area. From the warning
  threshold it says „Der Bereich „…" ist zu 85 % belegt."; when full, that nothing more can be uploaded
  there.
- **Refusal:** document-service's 507 message is shown as it is.
- **Tests:** in `structure.test.tsx` (3).

## „An Fachverfahren übergeben“ (P105-S35, [ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md))

- **Where:** the preview's „Weitere Aktionen“ menu (a document), the folder context menu (its documents)
  and the case detail view (its documents) — shown only with `integration.handover` among the effective
  permissions.
- **`HandoverModal`:** the targets available for the object (`/handover/targets/available`), original,
  PDF version and metadata to choose, for a case an optional change of responsibility with a note; it
  follows the transfer until it is sent, acknowledged (with the receiver's reference) or failed, and says
  how many documents were left out and how many files were missing.
- **`HandoverHistory`:** „Übergaben an Fachverfahren“ in the preview and the case view — time, target,
  state, the note; the requester can hand a failed one over again. Hidden while there are none.
- **Tests:** `handover.test.tsx` (4, axe).

## Form letters (P102-S6, [ADR 0277](../adr/0277-form-letters.md))

- **„Brief erstellen …" (`FormLetterModal`):** in the preview's menu and the tree/list context menu
  (`DocumentAction` `formLetter`), the folder context menu and the case detail view.
- **The dialog:**
  - the template for that kind of context;
  - the source (single, per document/subfolder, CSV upload, teamspace contacts);
  - the target folder (`FolderChooser`, preset with the context's folder, required for a case);
  - PDF or DOCX.
- **Preview:** a page image with paging through the series and the letter's pages, the missing fields and
  „Als PDF öffnen".
- **Creating:** a series shows its progress, the letters filed and the failed ones.
- **Tests:** `form-letter-modal.test.tsx` (3).

## Computed attributes in forms (P102-S4, [ADR 0276](../adr/0276-computed-attributes.md))

- **Display:** in the metadata panel and the upload form a computed attribute is a read-only
  `ComputedField`, marked „berechnet" with the expression on hover; a date shows like the date inputs.
- **Live preview:** `useComputedPreview` (`lib/computed.ts`) asks `POST /object-types/{id}/compute`
  400 ms after the last keystroke; the value shown is the one saving will store.
- **Bulk edit:** shows „wird je Dokument berechnet".
- **Tests:** `computed-attributes.test.tsx` (2).

## Annotations (P102-S3, [ADR 0275](../adr/0275-document-annotations.md))

- **Opening:** „Anmerkungen (n)" in the preview toolbar (n = open annotations of the version on screen)
  swaps the preview for `AnnotationView`.
- **The page:** the page image of that version (document-service `/versions/{n}/pages`), zoom 100–300 %,
  with the annotations of its page view laid over it in percent. An OCR text-layer version shows those of
  its original.
- **Tools:**
  - „Text markieren" picks OCR words, one rectangle per line, the words as the quote; it is disabled
    without an OCR result for the page;
  - „Bereich" (drag) and „Notiz" (click).
- **New annotations:** a draft opens in the list with text, colour (5) and visibility (only me / a group
  of mine / everyone who may read). Sharing is disabled without `document.annotate`.
- **Side list:** search, versions, state; cards with replies and the actions the server allows;
  „In Version n übernehmen" for older versions' annotations; „Neu setzen" after a takeover.
- **Export:** „Exportieren mit Anmerkungen" in the preview menu and in the tree/list context menu (documents
  and folders).
- **Tests:** `annotation-view.test.tsx` (6), `PreviewPane.test.tsx` (+1).

## „Herkunft" of imported documents (P105-S6, [ADR 0283](../adr/0283-third-party-migration-import-service-scoping.md))

`ProvenancePanel.tsx` sits in the metadata pane right below the form, only for a document with
`provenance` (written by import-service):
- **rows:** legacy system; id and path there; originally created on and by (a date without a time of day
  shows as a date); last changed there; xdomea version and package or CMIS type; Kennzeichen there; the
  import run;
- a badge „Testimport" for a test run's records;
- **collapsed:** „Versionen im Altsystem", with each version's legacy date, author and comment.

The hint says that in OG Doc the import counts as the creation. Read-only. Checked at 1400 and 390 px
(`provenance-panel.test.tsx`, 2 tests including axe).

## Authenticated direct links (Post-Roadmap Phase 29, [ADR 0109](../adr/0109-direct-link-url-scheme.md))

`DocumentWorkspace.tsx` reads `?document=<id>`/`?folder=<id>` (and since P90-S2 `?case=<id>`, which opens the case view as "Open" from the favorites does) from `window.location.search` once on mount (not `useSearchParams()`, same Suspense-avoidance reasoning as the share link's `/share/` page above) and resolves them via the already-existing `GET /documents/{id}`/`GET /folders/{id}` plus the already-existing `openDocumentTab`/`openFolderPath` navigation functions — no new backend endpoint. A `403`/`404` surfaces via the normal `error` state instead of a silent fallback to the root folder. Structurally opposite to the public share link (anonymous, single-document, token-bearing) — a direct link carries no secret, just a stable resource ID resolved through the normal session/permission-check path, see ADR 0109 for the full comparison.

**"Copy link"**: new context menu entries in `ExplorerPane.tsx` (folder/document) and a button in `PreviewPane.tsx`, all calling `navigator.clipboard.writeText()` — the first use of the Clipboard API in this project (see the note on `ShareLinkModal.tsx` above for why it wasn't used there).

## Internationalization (Concept 8, since P4-S3)

All visible texts live in `src/i18n/de.json`, resolved via `useI18n()`/`t("bereich.schlüssel")` (see [ADR 0007](../adr/0007-frontend-i18n-preparation.md)). Only German is active, but extensible without further component changes — a second language is just an additional JSON file plus registration in `src/i18n/index.tsx`. No language switching in the UI yet.

## Build & delivery

Two-stage Docker image (`apps/user-ui/Dockerfile`): Node only in the build stage (`next build` with `output: "export"`), the runtime image is `nginx:alpine` with no Node process. The gateway address (`NEXT_PUBLIC_GATEWAY_BASE_URL`) is baked in as a fixed build arg (no server that could reload it at runtime) — overridable via `USER_UI_GATEWAY_BASE_URL` in `infra/.env`.

**Since Phase 49 Session 2**: the build stage's `WORKDIR`/`COPY` layout changed to mirror the actual repo shape (`/repo/apps/user-ui/`, plus `/repo/libs/dms-ui/`) instead of flattening this app into `/app` — needed so `globals.css`'s new relative `@import` of `libs/dms-ui/tokens.css` resolves identically to a local `npm run build`, same fix as every other app in Phase 49.

## Accessibility (P105-S18, [ADR 0286](../adr/0286-accessibility-en-301-549-wcag-21-aa-scoping.md))

The patterns are in [`docs/accessibility/patterns.md`](../accessibility/patterns.md), the status per
criterion in [`criteria.json`](../accessibility/criteria.json). The browser check is
`scripts/a11y-check.sh --app user-ui`.
- **Dialogs:** all nine modals use `components/ModalDialog.tsx`:
  - focus moves in (`data-autofocus` or the first field) and back to the opener;
  - Tab stays inside, Escape closes;
  - the backdrop is presentational.
- **Document tabs:** dockview's tablist (arrows, Enter/Space, Delete closes) with an own tab component:
  - the close mark is for the pointer only (no button nested in `role="tab"`);
  - `aria-keyshortcuts="Delete"`;
  - a 2 px accent focus ring.
- **Splitter:** arrow keys move it, by 16 px or 64 px with Shift.
- **Fields revealed by an action** take focus via `ref={focusOnMount}` (`lib/focus.ts`) instead of
  `autoFocus`. The new-folder and rename fields have a name.
- **Smaller fixes:**
  - the upload's draft checkbox has a 24 px target;
  - the three workspace buttons fit at 320 px.
- **Shell (P105-S19):**
  - skip link „Zum Inhalt springen" to `<main id="main">`; `<header>` with the h1 and the account menu;
  - page title per view („Suche – OG Doc") and on the login page („Anmeldung – OG Doc");
  - a polite live region announces view changes („Ansicht: Suche");
  - one global `:focus-visible` ring (2 px accent) and reduced motion.
- **Menus (P105-S19):**
  - `ContextMenu` follows the menu pattern (focus in, arrows, Home/End, Escape/Tab, focus back);
  - the menu key and Shift+F10 open a row's menu below the row (`menuPosition`);
  - „Weitere Aktionen" announces its menu (`aria-haspopup`, `aria-expanded`);
  - the account menu is a disclosure (no `aria-haspopup`).
- **Content (P105-S20):**
  - dockview's announcements in the UI language (`dockviewMessages`);
  - „Verschieben nach …" for folders (`MoveFolderModal`);
  - annotations (area, note, highlight by typed text) and redaction regions without a pointer
    (`AreaForm`, `findPhrase`);
  - the folder tree as a named `<nav>` with `aria-expanded` toggles;
  - search results announced; every action error in `role="alert"`.
- **Help and statement (P105-S25):** `/hilfe/` (from `docs/help/user-ui.md`, with the tagged
  `/hilfe.pdf` from `scripts/build-help-pdf.sh`) and `/barrierefreiheit/` (the statement, product part
  generated from the catalogue, operator part from registry-service). Both open without signing in and
  are linked under the login form and in the account menu. Shared components in `libs/dms-a11y`.
- **Page titles (P105-S25):** `usePageTitle` (`libs/dms-a11y`) keeps the page title; the layout's
  metadata `<title>` had put the bare app name back after hydration since the titles were added.


## Shares across tenants (P105-S49, [ADR 0288](../adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md))

- **Share dialog** (`CrossTenantShareModal.tsx`): folder context menu „Mit anderem Mandanten teilen: …"
  and a share button in the case header. Offered only on a tenant installation (`GET /tenant-mode`)
  and only with `folder.share` on the object (asked with `effective-permissions/{me}/{id}`) or user
  management. It has the tenant choice, person (username and email) or group, the role („Lesen"/
  „Bearbeiten"), and the object's current shares with „Widerrufen".
- **„Geteilt" pane** (`CrossTenantPane.tsx`, icon rail entry in tenant mode):
  - for a person of this tenant: „Aus anderen Mandanten geteilt" with „Geteilt aus <Mandant>", the
    role, the group it came through, and a link „In <Mandant> öffnen";
  - for a guest: „Für Sie freigegeben", opening the folder or case here.
- **Guests** (`og-guest`): start on „Für Sie freigegeben"; a note under the header says „Sie sind Gast
  aus <Mandant> …"; the icon rail shows only the shared list and the document view; the root folder
  isn't loaded.
- **Context menus on small screens (fixed along the way):** a menu stays inside the viewport and
  scrolls when it is taller than the space below the click; before, a folder's long menu on a phone
  ran off the screen and its last entries couldn't be reached.

## Brokering and guests (P105-S50)

- The login page offers the platform's brokering through the same buttons as SAML: „Anmelden über
  <Mandant>" for a tenant with a Keycloak of its own, and „Plattform-Konto" in such a tenant.
- The share dialog says when a share waits for the person's first sign-in.
- A guest sees „Neuer Ordner" and „Hochladen" only with `folder.write` on the shared folder, and never
  the trash.

## Tenant switcher (P105-S47, [ADR 0288](../adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md))

For a person who belongs to several tenants of the platform's shared realm, the account menu shows
„Mandant: <name>" and a link „Zu <name> wechseln" per other tenant (`TenantSwitcher.tsx`, from
`GET /api/auth-service/me/tenants`). The link goes to that tenant's user-ui, where the person signs in
with the same account. With one tenant or a standalone installation nothing is shown.

## Value lists (P108-S3, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

- **`ChoiceField`:** a `choice` attribute in the upload form, the metadata panel, bulk editing and the
  search.
  - A single choice is a select; a multiple choice is a group of checkboxes, stored as a list of keys.
  - Only active entries can be chosen. A deactivated one the record holds stays shown, marked
    „deaktiviert", and selected.
  - In the search it is always checkboxes, and the keys go as repeated `attr.` parameters (any of them).
- **Loading:** `useValueList` (`lib/valueLists.ts`) reads a list once per page load with all entries
  (`GET /value-lists/{name}`), shared by every form.
- **Tests:** `choice-field.test.tsx` (3, with axe) and an `api.test.ts` case for the repeated search
  parameters.

## Address book, Beteiligte, contact field (P108-S5b, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

- **„Kontakte" area:** two tabs, „Adressbuch" (default) and „Mitarbeitende" (the staff directory of
  P15-S4, unchanged).
  - **Address book (`AddressBook.tsx`):** search as you type over contact-service (`GET /contacts?q=`),
    a detail card with addresses, reachability and note, vCard download of one contact or of the shown
    results.
  - With `contacts.write`: create and edit a person or organisation (addresses and channels as rows), and
    the vCard import with a preview of each card, its duplicates and errors; duplicates are skipped
    unless asked for. Merging, anonymising and deleting stay in the admin-ui.
- **Beteiligte (`ParticipantsSection.tsx`)** in the metadata panel: the document's linked contacts with
  their role; link one (search, role, a free label for a participant) and unlink. contact-service checks
  the document's own right and the panel shows its refusal.
- **`ContactField`:** a `contact` attribute in the upload form, the metadata panel and bulk editing. It
  shows the names (read once per id), a no longer active contact marked „deaktiviert"; one contact or,
  with `multiple`, a list. `ContactPicker` is the shared search-as-you-type list.
- **Tests:** `address-book.test.tsx` (6, with axe) and `contact-field.test.tsx` (5, with axe; field and
  Beteiligte); `kontakte-pane.test.tsx` now renders the staff tab.

## Tests

- `npm run typecheck` / `npm run lint` / `npm run build` — type checking, ESLint, production-ready static export.
- **Since Post-Roadmap Phase 74 Session 3: 292 tests** (AD-group invitation, see "Team workspaces" above) — 6 new `teamspaces-pane.test.tsx` cases (bound-groups list + unbind, previewing a group's members, binding after a preview reloads the detail view, the `(über AD-Gruppe ...)` annotation on a group-invited member's row, the AD-group form hidden for a non-manager member) — verified against the real, exact live count via a full test run (`npm test -- --run`, 292 total). Also `tsc --noEmit`/`eslint`/`next build` clean, and a real headed-browser Playwright session against the rebuilt running stack (screenshots, see "Team workspaces" above).
- **Since Phase 45 Session 5: 280 tests** (case document-title resolution, see "Case browsing" above) — 1 new `cases-pane.test.tsx` case (title resolution fails for a non-deleted reference → placeholder, no clickable button) plus 2 existing cases adjusted in place to assert the resolved title ("Rechnung") instead of the raw `document_id`, and a new assertion that `getDocument` is never called for an already-known-deleted reference — verified against the real, exact live count via a full test run (`npm test`, 280 total). **Live-verified** via a real Playwright browser session against the running stack: uploaded a real document, attached it to an existing case, confirmed the case-detail document list showed the real title instead of the raw ID.
- **Since Phase 45 Session 2: 279 tests** (case-binder favorites, see above) — 4 new `cases-pane.test.tsx` cases (adding/removing a case favorite via the list-view star toggle, toggling the favorite star from within the case detail view, opening the case detail view directly via the new `openCaseId` prop) and 1 new `favorites-pane.test.tsx` case (resolving and listing a favorited case, opening it via the new `onOpenCase` callback) — verified against the real, exact live count via a full test run (`npm test`, 279 total).
- **Since Post-Roadmap Phase 42 Session 3: 274 tests, unchanged** (`DockableDocumentArea` dockview tab titles now formatted like the explorer list/tree, see above) — no new test file/case; one existing `document-workspace.test.tsx` assertion updated in place (`"prefixes a document's title with its Kennzeichen when the global default allows it"` now expects the tab's accessible name to include the prefix, since that is now the actually-correct, fixed behavior it was written to describe) — verified against the real, exact live count via a full test run (`npm test -- --run`, 274 total).
- **Since Post-Roadmap Phase 42 Session 1: 274 tests** (XDOMEA/XJustiz import hardening + missing case-creation UI, `docs/services/archival-service.md`) — 4 new `cases-pane.test.tsx` cases for the new `NewCaseImportSection`: the section renders nothing when no process definitions exist, it is hidden without `archival.write`, creating a new case via XDOMEA import with a selected process definition navigates into the created case, and the equivalent XJustiz case — verified against the real, exact live count via a full test run (`npm test`, 274 total).
- **Since Post-Roadmap Phase 38 Session 3: 270 tests, unchanged** ([ADR 0148](../adr/0148-admin-ui-authorization-full-alignment.md)) — no new test files/cases; three existing files' `permissions` mocks extended in place to include the new `admin.retention` capability (`retention-panel.test.tsx`, `folder-retention-modal.test.tsx`, and one `document-workspace.test.tsx` case that opens `FolderRetentionModal` and saves), since the "Save" button they exercise is now gated — verified against the real, exact live count via a full test run (`npm test`, 270 total).
- **Since Post-Roadmap Phase 36 Session 2: 270 tests** ([ADR 0116](../adr/0116-records-quarantine-destruction-scheduling.md)) — new standalone `records-quarantine-overview-pane.test.tsx` (5 tests: requests the installation-wide listing with no `document_id` filter, lists an entry with its resolved document title/reason/set-by, shows a placeholder when the document can no longer be resolved, opens the referenced document via `onOpenDocument`, releases and reloads) for the new `RecordsQuarantineOverviewPane`, plus one new `cases-pane.test.tsx` case (a document reference under active quarantine shows the new indicator) — verified against the real, exact live count via a full test run (`npm test`, 270 total).
- **Since Post-Roadmap Phase 35 Session 4: 264 tests** ([ADR 0146](../adr/0146-hand-folder-cross-index-and-work-tray-browsing.md)) — new standalone `hand-folder-overview-pane.test.tsx` (4 tests: empty states for both lists, a hand-folder reference renders and opens its document, opens its folder via the resolve-then-navigate flow, a work-tray document renders and confirms `searchDocuments` was called with `registered: false`) — verified against the real, exact live count via a full test run (`npm test`, 264 total).
- **Since Post-Roadmap Phase 34 Session 3: 260 tests** ([ADR 0141](../adr/0141-case-browsing-ui-user-ui-list-detail.md)) — new standalone `cases-pane.test.tsx` (10 tests: empty state, list→detail navigation, the back button, a deleted-document reference renders a non-clickable placeholder instead of a button, opening a document from the case's document list via `onOpenDocument`, all four export/import buttons hidden without `archival.write`, XDOMEA export with a named recipient, XJustiz export with a named recipient, XDOMEA import attaching to the current case, XJustiz import attaching to the current case) — verified against the real, exact live count via a full test run (`npm test -- --run`, 260 total).
- **Since Post-Roadmap Phase 34 Session 2: 250 tests** ([ADR 0140](../adr/0140-xjustiz-frontend-export-entry-point.md)) — new `PreviewPane.test.tsx` cases (3 new: submits the XJustiz export form with a named receiving Justizbehörde and confirms `exportDocumentXjustiz` is called with the right arguments, the submit button stays disabled while the recipient field is empty, a failed export shows the generic XJustiz error message) — the exact same three-test shape already established for the XDOMEA button — verified against the real, exact live count via a full test run (`npm test`, 250 total).
- **Since Post-Roadmap Phase 33 Session 3: 247 tests** ([ADR 0137](../adr/0137-axe-core-a11y-test-harness.md)) — automated a11y regression net via `jest-axe`, registered against Vitest's own `expect` in `tests/setup.ts` (a small local `jest-axe-vitest.d.ts` type augmentation, since `jest-axe` has no Vitest-specific entry point). `color-contrast` deliberately disabled in every axe call (jsdom has no real rendering engine to compute it reliably). 2 existing `PreviewPane.test.tsx` cases extended in-place with an axe assertion (conflict badge, classification badge, ADR 0119); 2 new standalone files targeting the same session's fixes — `classification-panel.test.tsx` (2 tests) and `derived-documents-panel.test.tsx` (1 test), neither component having had a dedicated test file before (both `useAuth()`-dependent, otherwise only exercised via `document-workspace.test.tsx`'s integration harness) — verified against the real, exact live count via a full test run (`npm test`, 247 total).
- **Since Post-Roadmap Phase 32 Session 2: 241 tests** ([ADR 0131](../adr/0131-delegation-scope-resolution-case-then-document.md)) — one new `delegations-pane.test.tsx` case (creating a scoped delegation with selected object types and comma-separated folder IDs, confirming `createDelegation` is called with the right `objectTypeIds`/`folderResourceIds`) — verified against the real, exact live count via a full test run (`npm test`, 241 total).
- **Since Post-Roadmap Phase 31 Session 13a: 240 tests** ([ADR 0127](../adr/0127-general-xdomea-export-abgabe-0401-synchronous-not-disposal-pipeline.md)) — new `PreviewPane.test.tsx` cases (3 new: submits the XDOMEA export form with a named receiving authority and confirms `exportDocumentXdomea` is called with the right arguments, the submit button stays disabled while the authority field is empty, a failed export shows the generic error message) — verified against the real, exact live count via a full test run (`npm test`, 240 total).
- **Since Post-Roadmap Phase 31 Session 12c: 237 tests** ([ADR 0125](../adr/0125-postbuch-register-in-service-filtering-no-search-service.md)) — new `poststelle-pane.test.tsx` cases (3 new: the Postbuch tab is hidden with only one configured mailbox, the register shows a routing entry with its message context across the mailbox filter, the empty state renders and a subject search calls `searchRoutingLog` with the typed query on submit) — verified against the real, exact live count via a full test run (`npm test`, 237 total).
- **Since Post-Roadmap Phase 31 Session 12b: 234 tests** ([ADR 0124](../adr/0124-mail-routing-hop-log-orthogonal-to-matching.md)) — new `poststelle-pane.test.tsx` cases (4 new: mailbox filter/routing action hidden with only one configured mailbox, routing a message to a different mailbox, the target selector excludes the message's current mailbox, per-message routing history rendering) — verified against the real, exact live count via a full test run (`npm test -- --run`, 234 total), not carried forward from a possibly-stale prior figure.
- **Since Post-Roadmap Phase 31 Session 8: 230 tests** ([ADR 0119](../adr/0119-accessibility-pass-badges-gender-neutral-text-tagged-pdf-warning.md)) — new cases in `PreviewPane.test.tsx` (conflict/classification badge `aria-label` presence; the accessibility warning appears for an untagged PDF and a non-PDF source, and stays absent for a tagged PDF) and `document-workspace.test.tsx` (redaction badge's `aria-label` and new `.badge.redacted` class; classification panel `aria-label`) — the exact prior count was not tracked precisely across the several intervening sessions this doc's "Tests" log had fallen behind on documenting, so the delta above isn't stated as a precise `+N`.
- **Since P23-S8 (last session of Phase 23): 183 tests** (previously 181, +2) — two new `document-workspace.test.tsx` cases: right-click on a folder row in the tree view opens the same context menu as in the list view, "Delete" correctly calls `trashFolder()`; right-click on a document row in the tree view + "Add to favorites" calls `addFavorite()` and the ⭐ prefix appears afterward.
- **Since P23-S7: 181 tests** (previously 180, +1) — a new `document-workspace.test.tsx` case opens a document (version selector still invisible, only one version), signs it via `SignaturesPanel`, and confirms that `PreviewPane`'s version selector appears afterward without reopening and offers the new version for selection — with staged `listDocumentVersions` mock responses (first two calls only version 1, thereafter both versions), to prove that a real reload occurs rather than just a re-render.
- **Since P23-S6: 180 tests** (previously 178, +2) — new standalone `layout-form-fields.test.tsx`: confirms that `LayoutFormFields` renders a `data-layout-container` wrapper and a `<style>` block with an `@container (max-width: ...)` rule (no more `window.innerWidth` in the code), as well as that two simultaneously rendered layout instances get different scoping IDs (no mutual overwriting of thresholds).
- **Since P23-S5: 178 tests** (previously 177, +1) — a new `document-workspace.test.tsx` case confirms the ⭐ prefix for a favorited folder AND a favorited document in the tree view (`FolderTree`), with the same `listFavorites` mock as the existing list-view favorites tests.
- **Since P23-S4: 177 tests** (previously 174, +3) — three new `document-workspace.test.tsx` cases with `fireEvent.dragStart`/`.dragOver`/`.drop` (jsdom implements no native drag-and-drop, the tests therefore use the same synthetic React events as the component itself, without relying on `dataTransfer`): moving a folder onto another in the list view calls `moveFolder()` with the correct IDs and reloads the folder; a drop onto itself does NOT call `moveFolder()`; in the tree view, a drop of a parent folder onto its own (expanded) descendant is refused, a drop of the descendant onto the root row works. **Test infrastructure finding**: the first attempts with `.closest("li")` failed in the tree view because the drag handlers there hang off the inner `<span class="tree-row">`, not the `<li>` — DOM events do not propagate into child elements, so `fireEvent` on the `<li>` never reached the handlers (in the list view the same handlers hang directly off the `<li>`, where `.closest("li")` worked from the start).
- **Since P23-S3: 174 tests** (previously 172, +2) — two new `vi.useFakeTimers()` cases in `PreviewPane.test.tsx`: an initially empty `listRenditions()` response followed by a finished `pdf_archive` rendition after 7s shows the formatted view, without the test actually waiting; a PDF with no initial OCR result shows the native view immediately and switches to the word-overlay view after the next poll tick once OCR is finished (see "Polling for not-yet-finished renditions/OCR results" above).
- **Since P23-S1: 172 tests** (previously 171) — a new case in `PreviewPane.test.tsx`: a conflict version shows the badge + option `title` tooltip, comment becomes visible below the version selector and updates on version change (see "Version selector shows `is_conflict`/`comment`" above).
- **Since Post-Roadmap Phase 19 Session 11: 171 tests** (previously 169) — two new cases in `PreviewPane.test.tsx`: targeted `409` message with retrieval hint on a failed download, generic fallback message on any other download error (see "Download error display" above).
- **Since P15-S6: 163 tests** (previously 156) — new standalone `vorlagen-pane.test.tsx` (7 tests: empty state, list shows a template incl. description, capturing from a source folder ID, error display on failed capture, applying to a target folder ID, deletion after confirmation, no deletion on cancelled confirmation dialog).
- **Since P15-S5: 156 tests** (previously 150) — new standalone `aussonderung-pane.test.tsx` (6 tests: empty state, list shows a document and a case binder incl. file reference number/case number, search triggers a reload with the query, retrieval reloads afterward, error display on failed retrieval, package download for a case binder).
- **Since P15-S4: 150 tests** (previously 144) — new standalone `kontakte-pane.test.tsx` (6 tests: empty state before the first search, local matches, empty state with no matches, federation checkbox stays hidden when disabled, federated matches with federation enabled + checkbox checked, error display on failed search).
- **Since P15-S3: 144 tests** (previously 138) — new standalone `poststelle-pane.test.tsx` (6 tests: inbox empty state, list shows a proposed match, confirm with pre-filled title, manual assignment with target folder, discard after confirmation, tab switch to outbox incl. sending a new message) — like `QuarantinePane`, `PoststellePane` itself renders no role check (it sits in `IconRail.tsx`), an isolated component test suffices.
- **Since P15-S2: 138 tests** (previously 132) — new standalone `quarantine-pane.test.tsx` (6 tests: empty state, list shows filename+threat name, release incl. pre-filled title, error display on failed release, permanent deletion after confirmation, no deletion on cancelled confirmation) — unlike `TrashPane` (`useAuth()`-dependent, therefore tested via `document-workspace.test.tsx`), `QuarantinePane` itself renders no role check (that sits in `IconRail.tsx`), an isolated component test suffices.
- **Since P15-S1: 132 tests** (previously 129) — 3 new integration tests in `document-workspace.test.tsx` (personal view shows own deletion markings without a purge button; "full trash" toggle only visible for `dms-admin`, purge call against a document; restoring a deleted folder from `TrashPane`) — at the time, no standalone `trash-pane.test.tsx` (same precedent pattern as `MetadataPanel.tsx`: a `useAuth()`-dependent component tested via the full `document-workspace.test.tsx` integration harness, not in isolation). **Revisited in Post-Roadmap Phase 32 Session 4** ([ADR 0133](../adr/0133-document-service-classified-deletion-capability.md)): a standalone `trash-pane.test.tsx` (3 tests) was added specifically for the classified-trash tab's new `permissions`-based visibility — narrower and more direct than extending the large `document-workspace.test.tsx` harness for a single capability check, following the newer standalone-panel-test precedent `quarantine-pane.test.tsx`/`records-quarantine-panel.test.tsx` already established. The original personal/admin distinction remains covered via `document-workspace.test.tsx` as before.
- **Since P14-S12: 129 tests** (previously 117) — new standalone `bulk-edit-modal.test.tsx` (7 tests, renders `BulkEditModal` directly: notice text on mixed object types, notice text on mixed document/folder selection, notice text with no object type, loading object type/layout on a homogeneous selection, applying a filled field to all objects while keeping their respective remaining attributes, a left-empty field leaves attributes unchanged, result list shows success **and** failure side by side instead of all-or-nothing) as well as 5 new integration tests in `document-workspace.test.tsx` (toolbar appears only from a selection onward and can be cleared again via "Clear selection"; opening the modal with the correctly filtered selection incl. submitting against both documents; blocking notice on mixed document/folder selection instead of a form; selection is cleared when navigating into a subfolder; selection is cleared when toggling the trash).
- **Since P14-S11: 117 tests** (previously 111) — new `delegations-pane.test.tsx` (6 tests: empty state in both directions, active self-set-up delegation with revoke button, pure read list "I represent" without revoke button, creation incl. username resolution, error display on unknown username, revoking).
- **Since P14-S10: 111 tests** (previously 104) — new `share-link-modal.test.tsx` (4 tests: empty state, active link shows share URL + revoke button, creation with chosen expiry date, close button) and new `share-page.test.tsx` (3 tests: missing `?token=` shows notice text, successful fetch shows title/expiry date/download link with the correct token in the URL, server error message on an expired/revoked link is shown directly) — in the process, a real bug found during test development itself was fixed in `share/page.tsx`: the token state was initially initialized with `null`, exactly the value that `URLSearchParams.get()` also returns for a missing `?token=`, making "URL not yet evaluated" and "no token present" indistinguishable (the page stayed stuck in the loading state permanently) — fixed via a third state `undefined` as a "not yet evaluated" sentinel.
- **Since P14-S6: 104 tests** (previously 95) — new `teamspaces-pane.test.tsx` (9 tests: empty state, list of existing teamspaces, creation via the form, selection loads members/appointments/contacts, "open folder" callback, inviting first resolves the username, inviting shows an error message on an unknown username, deletion as a management member, management actions stay hidden for a non-management member).
- **User-feedback fix native preview: 93 tests** (previously 86) — new standalone `PreviewPane.test.tsx` (7 tests, renders `PreviewPane` directly instead of via `DocumentWorkspace`: `text/html` sandboxed instead of plain text, native PDF embed via raw bytes with no OCR result, OCR page image still takes precedence over the native PDF embed, image document at full resolution via raw bytes, `.docx` with a finished `pdf_archive` rendition shows the formatted PDF view instead of `substitute_text`, fallback to `substitute_text` on a failed/missing `pdf_archive` rendition, `text/plain` unchanged), plus two adjusted `document-workspace.test.tsx` fixtures (formerly an `application/pdf` document with a `thumbnail` rendition — a combination `rendering-service` never produces, since `ThumbnailRenderer` only supports image sources — now switched to a real `image/jpeg` document, which shows its full resolution via `downloadDocumentVersion()` instead of a rendition request).
- **OCR user-feedback pass: 95 tests** (previously 93) — `PreviewPane.test.tsx` extended to 9 tests (a PDF with an `engine: "tesseract"` OCR result still shows the word overlay as a fallback; a PDF with `engine: "native_text_layer"` now shows the native `<embed>` view instead of the overlay; an image document with an OCR result additionally shows the new text-extract block, without changing the overlay), plus two existing fixtures in `document-workspace.test.tsx` corrected from `engine: "native_text_layer"` to `engine: "tesseract"` (they otherwise represented an inconsistent state under the new engine switch — a PDF with an already-real text layer that nonetheless expected the overlay instead of the native view).
- **Since P7-S1d: 86 tests** (previously 78) — new `favorites-pane.test.tsx` (5 tests: empty state, resolving+displaying document/folder favorites, placeholder text + still-possible removal on a 404 during resolution, open callback for documents, removal reloads the list) and a new multi-entry test in `context-menu.test.tsx`, plus in `document-workspace.test.tsx`: a test for favoriting a document via the context menu (⭐ prefix appears after reload) and an integration test for opening a favorited folder from the favorites view (reconstructs the full breadcrumb path across multiple levels via repeated `getFolder`).
- **Since P7-S1c: 78 tests** (previously 69) — new `context-menu.test.tsx` (4 tests: clicking an entry calls `onSelect`+`onClose`, a disabled entry does not react, clicking outside closes, Escape closes) and `approvals-pane.test.tsx` (3 tests: empty state, list of document/folder requests with a disabled approve button for own requests, approving calls `approveApprovalRequest` and reloads), plus in `document-workspace.test.tsx`: the folder-deletion expectation switched from a 🗑 icon click to a right-click context menu, a new test for the "request deletion" label + notice line when approval requirement is active, a new test for the first-ever document deletion option via the context menu.
- **Since P7-S1b: 69 tests** (previously 64) — new `folder-retention-modal.test.tsx` (3 tests, identical pattern to `retention-panel.test.tsx`, against `folder-service` functions), plus in `document-workspace.test.tsx`: a test for the folder trash (deleted folders shown next to documents, restore calls `restoreFolder`), a test for opening `FolderRetentionModal` via the new 🕒 icon and saving a deadline, as well as the existing folder-deletion test expectation switched from `deleteFolder` to `trashFolder` (POST .../trash instead of DELETE, see above).
- `npm test` (Vitest + Testing Library, **283 tests since Phase 47 Session 3**, previously 280 — adds `locale-context.test.tsx`, 3 tests, same default/cache-after-mount/persistence pattern as `theme-context.test.tsx`, plus the same hydration-safety regression test already added in `process-designer`/`reviewer-ui`/`migration-console`; the count below this point predates many later sessions and was not kept fully in sync with every one of them — **64 tests** — since P7-S1 additionally an own `retention-panel.test.tsx` (3 tests: saving deadline/full-deletion flag/reason, setting and releasing a legal hold again, an already-active hold on first load) as well as a new `document-workspace.test.tsx` test for the trash toggle (loading the list, restore button calls `restoreDocument`), plus the additional API mocks needed for that (`listLegalHolds`/`restoreDocument`/etc.) in the existing `document-workspace.test.tsx` and `signatures-panel.test.tsx` fixtures, since `RetentionPanel` has been rendered along ever since as soon as a document tab is open, of which 7 are pure `lib/kennzeichen.ts` function tests with no rendering): `AuthProvider` (login/logout/session restoration/expiry), API client (gateway URL construction, bearer header, error handling, since P4-S4 also folder CRUD/metadata PATCH), `DocumentWorkspace` (navigation, folder CRUD, tab opening incl. preview synchronization, metadata saving incl. tab title update, upload reload, since P5-S2 additionally: no rendition present → notice text, `ready` thumbnail → `<img>` with blob URL; since P5-S3 additionally: OCR word spans with correct percentage positions, no overlay without a ready OCR result, version change triggers reload of renditions/OCR with the selected version number, download uses the selected instead of the current version; since P5-S4 additionally: view switch documents↔search via `IconRail`, search + result click opens a document tab, attribute filter controls per object type attribute type, empty state with no matches; since P5b-S4 additionally: class icon before folder name + toggling list↔tree, tree-view navigation to a nested folder with correctly reconstructed breadcrumb path, metadata panel renders fields with layout label/mandatory flag instead of raw attribute order, search mask respects a field selection/labeling deviating from the layout, upload with a chosen document class passes `object_type_id`/`attributes` per the upload layout; since P5d-S2 additionally: drag-and-drop of a file onto the open upload dialog surface sets the selection and the subsequent submit uploads, the cancel button closes the dialog without an upload call, a document with content type `text/plain` shows the original content directly in a `<pre>` block instead of querying renditions/OCR; since P5e-S3 additionally: a client-side-faked `Kennzeichen` attribute is ignored on creation as far as relevant for display, the global default determines the display with no object type override, a `true`/`false` override forces display/hiding independent of the global default, the `Kennzeichen` field in the metadata panel is disabled for users without the `dms-admin` role incl. notice text, a `dms-admin` user can change and save the value), `ThemeProvider` (since P4-S6: default `auto`, `data-theme` attribute, `localStorage` cache restoration, `setTheme` persistence) — network layer (`fetch`) mocked, since it is the boundary to external infrastructure. `matchMedia`, (since P5-S3) `ResizeObserver` and (since P5d-S2) `Blob.prototype.text` are polyfilled in `tests/setup.ts`, since jsdom does not implement them.
- **No browser available for visual/E2E tests in this development environment** (no installed Chrome/Chromium, Playwright therefore not usable) — instead, every gateway call used by the UI was individually traced via `curl` against the real running Compose stack (login → create/rename folder → upload into the new folder → metadata PATCH changes title/attributes → list shows the change → delete folder → object type schema retrievable via the gateway; since P4-S6 additionally: `GET/PUT /me/preferences` incl. 422 on an invalid theme value; since P5-S2 additionally: `GET /renditions`/`GET /renditions/{id}/content` deliver a real thumbnail generated by the Rendering Service; since P5-S3 additionally: a real PDF with a text layer uploaded → `GET /ocr-results` delivers correct word bounding boxes, `GET /ocr-results/{id}/page-image` delivers a matching PNG, `GET /documents/{id}/versions` delivers the version history; since P5-S4 additionally: `GET /search?q=...` finds a real indexed document with correct ranking/snippet, `401` with no `X-DMS-Principal` header, a principal without folder read permission does not see the document, after a real role assignment via the Permission Service it appears; since P5b-S4 additionally: `GET /object-types?applies_to=folder` delivers icons, `GET/PUT/DELETE /object-types/{id}/layouts/{purpose}` delivers generated/saved layouts, an upload with `object_type_id`+`attributes` replayed via the gateway path; since P5d-S1 additionally: text uploaded via curl with a deliberately wrong content-type header still has the correctly sniffed content type server-side; since P5e-S3 additionally a full end-to-end run via the gateway with a real login: create an object type with `kennzeichen_format` + `kennzeichen_display_override=true`, have a document created with a faked client-side `Kennzeichen` (server-generated value `2026-001` wins), `PATCH` of the file reference number by the logged-in user without the `dms-admin` role → `403`). The new resizable/tab/layout interaction, the theme switching, the thumbnail display, the OCR text overlay, the search/filter UI as well as since P5b-S4 the tree view/class icons/layout-driven forms themselves could therefore **not** be visually verified — only via the Vitest component tests plus the curl-confirmed correctness of the underlying API responses. **Since P5d-S2 the same limitation additionally applies to the upload modal dialog and its drag-and-drop interaction**: `fireEvent.drop()` only simulates the DOM event, not the native OS drag gesture of a real browser — functionally covered via Vitest (file selection, submit, cancel, direct text preview), but not verified against real page behavior (overlay display, focus management, Escape key). A human should click through the interface in a real browser before production use. **Likewise for the user-feedback fix on native preview**: `.txt`/`.html`/`.pdf`/`.jpg`/`.docx` test documents were actually uploaded against the running Compose stack — server-side sniffing delivered the expected `content_type` for all five; the `.docx` file automatically got a `ready` `pdf_archive` rendition (a real, LibreOffice-generated, paginated PDF with the correct text, verified via `pypdf`) and still a `ready` `substitute_text` rendition; `GET .../content` delivered the correct content-type header and byte-identical raw data for PDF/JPG/HTML respectively (for HTML explicitly including an untouched `<script>` tag — server-side storage sanitizes nothing, the sandbox in `PreviewPane` is the only, but per the test sufficient, protection). The actual DOM rendering (`<embed>`/`<iframe>`/`<img>`) is, for lack of a browser in this environment, only backed by the Vitest component tests (jsdom), not visually.

## Open Points

- Tokens in `localStorage` instead of an httpOnly cookie (XSS risk deliberately accepted, see ADR 0006).
- ~~Preview has, since the bugfixing pass after P7-S0, also shown `substitute_text` renditions (text), but still no own view for `pdf_archive` renditions — more a download than a preview candidate.~~ Closed (user feedback): `pdf_archive` is now the preferred preview path for Office documents (Word-like A4 view), native PDFs/images show their raw bytes directly, HTML is rendered sandboxed — see "Preview" section above.
- ~~Sandboxed HTML preview does not block loading of external subresources~~ — **fixed in Post-Roadmap Phase 21 Session 3** ([ADR 0086](../adr/0086-html-preview-external-subresource-blocking.md)): `document-service` neutralizes every external `src`/`href` reference server-side, BEFORE the HTML content ever reaches `user-ui` (`html_preview_guard.rewrite_external_references`, see `docs/services/document-service.md`) — solves the problem at the source instead of via a (only limitedly effective anyway for `srcDoc` content) CSP header. `referrerPolicy="no-referrer"` and `sandbox=""` remain unchanged as additional protection layers. Deliberately NOT covered: `srcset`/`poster`/`background` attributes as well as `url(...)` within `style` content (see ADR 0086 "Consequences").
- ~~Version history only shows the version number (no diff, no comment/conflict display UI despite existing backend fields such as `is_conflict`/`comment`)~~ — **fixed in P23-S1**: see "Version selector" paragraph above. Still no full diff viewer (deliberately outside the session scope).
- Search snippet with no highlighting markup (no sanitizing exists in this codebase, see the search section above).
- ~~No workflow interaction (approvals/tasks) — the workflow engine only exists from Phase 6 onward.~~ — **closed in P7-S1c**: `ApprovalsPane.tsx` lets users decide deletion requests here; later sessions added `CirculationRoute.tsx` for editing a running circulation route. Workflow task work itself lives in `apps/reviewer-ui` by design (ADR 0041).
- ~~No automated browser E2E possible in this environment (no Chrome/Chromium installed) — to be caught up on once an environment with a browser is available (e.g. CI).~~ — **closed**, `playwright.config.ts`/`e2e/` (real Chromium/Desktop Chrome project, `@playwright/test` dependency, `"e2e": "playwright test"` script) has existed for a long time; found stale during Phase 65+'s gap-analysis round.
- ~~Role-dependent views/branding (Concept 8, "customizability") not part of this foundation.~~ —
  **branding closed at P69-S2** ([ADR 0202](../adr/0202-p69s2-branding-config-and-role-dependent-dashboard.md)):
  `BrandingProvider` (`lib/branding-context.tsx`) fetches `registry-service`'s installation branding
  once at load and applies `product_name` (login heading, `document.title`) and `accent_color`
  (`--dms-accent`/`-bg`/`-bg-strong` override, skipped in high-contrast mode) on top of the static
  `libs/dms-ui` tokens. **Role-dependent views deliberately NOT built here** — this app's "home" is
  already the working document workspace (`DocumentWorkspace`), not an empty landing page needing
  capability-gated widgets; the role-dependent DASHBOARD half of Concept 8 was instead built in
  `admin-ui` (see `docs/services/admin-ui.md`), the structurally better fit since domain-admin roles
  already meaningfully gate its nav — this app's own roles are mostly document-permission-based, not
  dashboard-relevant.
- ~~i18n only structurally prepared (ADR 0007), no second language and no UI language switching.~~ — **closed in Phase 47 Session 3**: full English translation (`en.json`, 574 keys) plus `LocaleSwitcher` in `IconRail`'s settings popover, see "i18n: English Translation + Locale Switcher" above. Stale bullet, left un-struck when that session shipped — corrected during a later gap-analysis round.
- Theme preference has no conflict resolution mechanism between devices (last fetch wins) and no retry on a failed `PUT /me/preferences` (see ADR 0009 "Consequences").
- ~~Known backend gap, originally surfaced at P4-S4: `DELETE /folders/{id}` (raw hard-delete fallback) still only checks for subfolders, not contained documents. For the regular deletion path used in the UI since **P7-S1b** (`POST .../folders/{id}/trash`), this is fixed — the trash correctly cascades to contained documents (see `docs/services/folder-service.md`); only the less-frequently-used hard-delete fallback itself still has the original gap.~~ — **closed in Phase 51 Session 3**: the hard-delete fallback now also checks contained documents via `document_client.count_active`, same `409` contract as the pre-existing subfolder check, see `docs/services/folder-service.md` "Open Points".
- **Tree/list view preference only local in the browser** (`localStorage`, `dms.explorer.viewMode`), unlike the color scheme no cross-device synchronization on the user account (P5b-S4) — a deliberate simplification, since it is a pure display preference with no business consequence, but pragmatically less effort than another Keycloak-attribute round trip like the theme (ADR 0009).
- **Tree view can only navigate to folders already expanded in the tree** (see ADR 0015) — no deep link/no direct folder ID addressing, currently no restriction since there is no such input path in the UI.
- **Upload dialog does not duplicate the object type hierarchy check** (2.2a) — offers all document classes independent of the current folder; a violation of `allowedParentTypes` is only rejected server-side on `POST /documents` and shown as a generic error message, no pre-filtering of the selection list.
- **File-reference-number display resolution has no central server-side "resolved display" endpoint** (2.2, P5e-S3) — resolved purely client-side (see `docs/services/object-type-service.md` "file-reference-number generator"). ~~`ExplorerPane`/`FolderTree` resolve override-vs-global-default themselves~~ — corrected: both call the single shared `lib/kennzeichen.ts` (`resolveKennzeichenDisplay()`/`formatDocumentTitle()`), not independent per-component logic — already centralized *within* this app. **Investigated and declined at P42-S3**: across all six frontends, `user-ui` is the only actual implementation (see `docs/services/object-type-service.md`), so a server-side endpoint would solve a duplication problem that doesn't exist; stays as-is unless a genuine second frontend consumer appears.
- **`Kennzeichen` field in the metadata panel does not validate the format on privileged changes** — a `dms-admin` user can enter any arbitrary string, even one that does not match the configured `kennzeichen_format` (backend deliberately does not validate this, see `docs/services/document-service.md`).
- **`MaintenanceBanner` (4.8, since P6-S6) is a pure status display with no controls** — triggering/lifting the emergency lock is only possible via the Admin UI, consistent with the existing role split (end users see the state but do not manage it).
- **QES only visible as a disabled option in the level selector**, no indication of what minimum level the current object type actually requires — a user only learns this via the backend error message on a too-low chosen level.
- ~~**`RetentionPanel` (5.2/5.2a, since P7-S1) has no role restriction for setting/releasing a legal hold** — any logged-in user can do it, see its own section above.~~ — **closed at Post-Roadmap Phase 19 Session 10** ([ADR 0075](../adr/0075-legal-hold-rbac.md)): `canManageLegalHold` (`permissions.includes("admin.legal_hold")`) disables the set/release buttons for unauthorized principals, and Post-Roadmap Phase 38 Session 3 extended the same pattern to the retention "Save" button (`canManageRetention`/`admin.retention`). Stale bullet, left un-struck when those sessions shipped — corrected during Phase 58 Session 2 after the gap it named turned out to already be closed.
- ~~**Trash toggle only per currently open folder**, no installation-wide trash overview across all folders — deliberately minimal, the full "trash family" is Phase 15 "Special areas" per `IMPLEMENTATION_PLAN.md`.~~ — **closed at P15-S1**: `components/TrashPane.tsx` is exactly this, an installation-wide special area with "Own deletion markings"/"Full trash"/"Classified trash" scopes, see the "Trash family" section above. This bullet was a stale leftover duplicate, found and struck during Phase 65+'s gap-analysis round.
- ~~**`FolderRetentionModal` (5.2/5.2a, since P7-S1b) has no role restriction** — identical open question as with `RetentionPanel` (see above).~~ — **closed at the same sessions as `RetentionPanel` above** — `FolderRetentionModal` gates the identical `canManageLegalHold`/`canManageRetention` checks on all of its buttons.
- **Approval inbox (`ApprovalsPane`, since P7-S1c) filtered only for `document.delete`/`folder.delete`~~, no reject-reason input field~~** — ~~`rejectApprovalRequest` supports an optional reason, the UI currently calls it with no reason;~~ per user feedback a preliminary stage toward a later-planned "administrative trash". **Reject-reason half closed in P86-S2**: `ApprovalsPane.tsx` has a reject form with a reason field (`rejectReason`, passed to `rejectApprovalRequest`). The action-type filter is still open.
- ~~**No Admin UI toggle for `document.delete`/`folder.delete` approval requirement** (5.2, since P7-S1c) — identical, already-existing gap as with `document.force_delete`/`folder.force_delete`/`document.force_unlock`, only configurable via the raw `PUT /approval-config/{action_type}` API.~~ — **closed at Post-Roadmap Phase 22 Session 3** ([ADR 0089](../adr/0089-approval-settings-ui-config-endpoint-stays-ungated.md)): `apps/admin-ui/src/components/ApprovalSettings.tsx` (`/approval-settings/`) is exactly this generic four-eyes-principle settings page — lists every configured `action_type` with a toggle, covers `document.delete`/`folder.delete` and any other action type by free text. Stale bullet, found and struck during Phase 65+'s gap-analysis round.
- ~~**Right-click context menu only for folder/document rows in the list view** (since P7-S1c) — `FolderTree` (tree view) still has no delete/context-menu interaction, unchanged since P5b-S4.~~ — **closed at P23-S8**: `FolderTree.tsx` gained a right-click context menu (see the "Context menu entry" note above), `onContextMenu={(e) => onFolderContextMenu(e, folder)}`. Stale bullet, found and struck during Phase 65+'s gap-analysis round.
- ~~Favorites only for documents/folders, no case binders~~ — **closed in Phase 45 Session 2**, see above.
- **`FavoritesPane` resolves each favorite individually via HTTP** (since P7-S1d, `Promise.all` over `getDocument`/`getFolder`/`getCase`) — with very many favorites (practically unlikely for a personal bookmark feature) no batch endpoint, no paging.
- ~~**No favorites marker in the `FolderTree` tree view** (since P7-S1d) — the ⭐ prefix so far only appears in `ExplorerPane`'s list view.~~ — **closed at P23-S5**, see the "Context menu entry" note above (`FolderTree.tsx` gets the same `favoriteKeys` set, ⭐ prefix). Stale bullet, found and struck during Phase 65+'s gap-analysis round.
- ~~`TeamspacesPane` shows members as a raw `principal_id` UUID, no resolved username~~ — **fixed in Post-Roadmap Phase 19 Session 4** ([ADR 0069](../adr/0069-rueckwaerts-identitaetsaufloesung.md)): a new `GET /users/{id}` endpoint in `auth-service` plus a `usePrincipalNames` hook (`src/lib/usePrincipalNames.ts`), shared by `DelegationsPane` and `TeamspacesPane` to resolve raw IDs into usernames (falls back to the UUID on failure). No browser verification possible for this session (no browser tool in the sandbox), backed by `tsc`/`eslint`/`vitest`/`next build` as well as a live verification of the underlying backend endpoint via the gateway.

## Paper items (P108-S6b, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

- **Upload dialog:** „Papierstück ohne Datei erfassen" - no file field, a title and a location from the
  value list „Standorte" (`lib/paper.ts`, active entries); `POST /documents/paper`.
- **Metadata panel (`PaperSection.tsx`)** for paper and hybrid documents: change the location, lend to a
  person until a date, record the return; an overdue lending shows as an alert. document-service checks
  the right and the section shows its refusal.
- **Preview:** a paper item without a scan says so („Papierstück - kein elektronischer Inhalt") instead
  of loading a preview.
- **Badges (`MediumBadge`):** „Papier"/„Hybrid" beside a document's title in the explorer, and the open
  file's medium beside the breadcrumb (`GET /folders/{id}/medium`).
- **Tests:** `paper-items.test.tsx` (7, with axe).

## Office properties from a checked-in file (P108-S7b, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

`OfficeProposalPanel` above the metadata form: when the current version's Office properties say
something else than the metadata (however it was checked in - add-in, WebDAV), the changes with „alt →
neu" and a checkbox each; „Ausgewählte übernehmen" or „Verwerfen". Nothing is taken without it.
`office-proposal.test.tsx` (3, with axe).

## Files at Aktenplan units (P109-S6, [ADR 0293](../adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md) Decision 5)

- **„Neuer Ordner":** a select „Aktenplaneinheit" lists the released plan's leaf units that aren't
  stillgelegt (`listReleasedAktenplanUnits`). It is required when the chosen folder class requires a
  unit, and offered as an option otherwise. The unit goes with `createFolder` as `aktenplanUnitId`.
- **Explorer:** a file's Aktenzeichen stands before its name.
- Test: `document-workspace.test.tsx` (+1).
