"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  type Case,
  type DocumentSummary,
  type Folder,
  createFolder as apiCreateFolder,
  getDocument as apiGetDocument,
  getFolder as apiGetFolder,
  getTenantMode,
  isGuest,
  listChildFolders,
  listDocumentsInFolder,
  moveFolder as apiMoveFolder,
  renameFolder as apiRenameFolder,
  trashDocument as apiTrashDocument,
  trashFolder as apiTrashFolder,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { useBranding } from "@/lib/branding-context";
import { AccountMenu } from "./AccountMenu";
import { ApprovalsPane } from "./ApprovalsPane";
import { DockableDocumentArea, type DockableDocumentAreaHandle } from "./DockableDocumentArea";
import { FavoritesPane } from "./FavoritesPane";
import { RemindersPane } from "./RemindersPane";
import { IconRail, type WorkspaceView } from "./IconRail";
import { SearchPane } from "./SearchPane";
import { DelegationsPane } from "./DelegationsPane";
import { TeamspacesPane } from "./TeamspacesPane";
import { AussonderungPane } from "./AussonderungPane";
import { CasesPane } from "./CasesPane";
import { CrossTenantPane } from "./CrossTenantPane";
import { HandFolderOverviewPane } from "./HandFolderOverviewPane";
import { KontaktePane } from "./KontaktePane";
import { RecordsQuarantineOverviewPane } from "./RecordsQuarantineOverviewPane";
import { PoststellePane } from "./PoststellePane";
import { QuarantinePane } from "./QuarantinePane";
import { TrashPane } from "./TrashPane";
import { VorlagenPane } from "./VorlagenPane";
import { usePageTitle } from "../../../../libs/dms-a11y/usePageTitle";

// Since P4-S4, replaces the earlier flat `FolderBrowser` (P4-S2). Until
// P16-S1 a fixed, hand-built splitter three-column layout (concept 8,
// factory default) - since P16-S1 `DockableDocumentArea` (real VS-Code-style
// docking via `dockview-react`, see ADR 0057/P16-S0) takes over the entire
// explorer/document tabs/preview/metadata area. Stays mounted at all times
// (only hidden via CSS when an IconRail special area is active) - unmounting
// and remounting would unnecessarily discard both the dockview layout and
// open document panels. Which documents are open deliberately stays here in
// `DocumentWorkspace` (not in `DockableDocumentArea` itself), so that this
// state survives a switch to a special area and back. Furthest to the left,
// outside the main content, the icon-based navigation rail.
export function DocumentWorkspace() {
  const { user, accessToken } = useAuth();
  const { t } = useI18n();

  const [trail, setTrail] = useState<Array<Pick<Folder, "id" | "name">>>(() => [
    { id: "root", name: t("folderBrowser.rootLabel") },
  ]);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [openDocuments, setOpenDocuments] = useState<DocumentSummary[]>([]);
  const [view, setView] = useState<WorkspaceView>("documents");
  // "Open" from the favorites bookmark list (Phase 45 Session 2) - `CasesPane`
  // stays mounted (only CSS-hidden) like every other pane, so it needs an
  // explicit prop it can watch via `useEffect` rather than a one-time
  // navigation call, same reasoning as `openCaseId`'s own doc comment in
  // CasesPane.tsx.
  const [openCaseId, setOpenCaseId] = useState<string | null>(null);
  const dockableAreaRef = useRef<DockableDocumentAreaHandle>(null);
  // Shares across tenants (P105-S49, ADR 0288): a tenant installation on the
  // platform's shared realm; a guest of another tenant starts on what is
  // shared with them and never sees the root folder.
  const guest = isGuest(user);
  const [tenantMode, setTenantMode] = useState(false);
  useEffect(() => {
    if (!accessToken) return;
    let cancelled = false;
    getTenantMode(accessToken)
      .then((mode) => !cancelled && setTenantMode(Boolean(mode.tenant)))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [accessToken]);
  useEffect(() => {
    if (guest) setView("crossTenant");
  }, [guest]);
  // Version bump counter per document ID (P23-S7): `SignaturesPanel` and
  // `PreviewPane` are independently mounted dockview siblings
  // (`MetadataPanelContent`/`DocumentPreviewContent` in
  // `DockableDocumentArea.tsx`) - a successful signature creates a new
  // document version server-side (ADR 0025), which `PreviewPane`'s version
  // selection would otherwise only notice after reopening the document. A
  // simple counter instead of a boolean, so that signing the same document
  // multiple times triggers a reload each time (a boolean set from `false`
  // to `true` would no longer cause a state change on the second signing).
  const [versionBumps, setVersionBumps] = useState<Record<string, number>>({});
  const bumpDocumentVersion = useCallback((documentId: string) => {
    setVersionBumps((prev) => ({ ...prev, [documentId]: (prev[documentId] ?? 0) + 1 }));
  }, []);

  const currentFolder = trail[trail.length - 1];

  const load = useCallback(
    async (folderId: string) => {
      if (!accessToken) return;
      setIsLoading(true);
      setError(null);
      try {
        const [childFolders, docs] = await Promise.all([
          listChildFolders(accessToken, folderId),
          listDocumentsInFolder(accessToken, folderId),
        ]);
        setFolders(childFolders);
        setDocuments(docs);
      } catch (err) {
        setError(err instanceof ApiError ? err.message : t("folderBrowser.loadError"));
      } finally {
        setIsLoading(false);
      }
    },
    [accessToken, t]
  );

  useEffect(() => {
    if (guest && currentFolder.id === "root") {
      // A guest has no right at the root; their way in is the shared list.
      setFolders([]);
      setDocuments([]);
      setIsLoading(false);
      return;
    }
    load(currentFolder.id);
  }, [currentFolder.id, load, guest]);

  function openFolder(folder: Folder) {
    setTrail((prev) => [...prev, { id: folder.id, name: folder.name }]);
  }

  // Tree view navigation (2.2a/8, P5b-S4): `FolderTree` already knows the
  // full ancestor path of the clicked node (it had to be expanded to become
  // visible) and passes it directly - see ADR 0015 for why no new backend
  // endpoint for the full path was needed here. Replaces the entire
  // breadcrumb trail instead of merely extending it, since a tree click,
  // unlike `openFolder`, doesn't necessarily lead one level deeper than the
  // current trail.
  function navigateToFolder(path: Folder[]) {
    setTrail([
      { id: "root", name: t("folderBrowser.rootLabel") },
      ...path.map((folder) => ({ id: folder.id, name: folder.name })),
    ]);
  }

  function goToBreadcrumb(index: number) {
    setTrail((prev) => prev.slice(0, index + 1));
  }

  // Pure state updater (open-documents list) - passed through as
  // `onOpenDocument` to `DockableDocumentArea`, which assembles the complete
  // "open document" flow from it together with creating/activating the
  // corresponding dockview panel (see there). Kept separate from
  // `openDocumentTab` below, since `DockableDocumentArea`'s own ref handle
  // `openDocument` already calls this updater itself - calling
  // `openDocumentTab` at this point would create an infinite loop.
  const addOpenDocument = useCallback((doc: DocumentSummary) => {
    setOpenDocuments((prev) => (prev.some((d) => d.id === doc.id) ? prev : [...prev, doc]));
  }, []);

  const closeDocumentTab = useCallback((documentId: string) => {
    setOpenDocuments((prev) => prev.filter((d) => d.id !== documentId));
  }, []);

  // The single external entry point for opening a document (explorer,
  // search, favorites, teamspaces) - switches to the document view (so that
  // a document opened from a special area, e.g. search, actually becomes
  // visible - before P16-S1, a click in search left it open unnoticed in
  // the background, since the preview was only rendered within the document
  // view) and delegates to `DockableDocumentArea`'s ref handle, which
  // updates state + dockview panel together.
  const openDocumentTab = useCallback((doc: DocumentSummary) => {
    setView("documents");
    dockableAreaRef.current?.openDocument(doc);
  }, []);

  const handleMetadataSaved = useCallback((updated: DocumentSummary) => {
    setOpenDocuments((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));
    setDocuments((prev) => prev.map((doc) => (doc.id === updated.id ? updated : doc)));
  }, []);

  async function handleCreateFolder(
    name: string,
    objectTypeId?: number,
    aktenplanUnitId?: string
  ): Promise<boolean> {
    if (!accessToken || !user) return false;
    try {
      await apiCreateFolder(accessToken, {
        name,
        parentId: currentFolder.id,
        objectTypeId,
        aktenplanUnitId,
      });
      await load(currentFolder.id);
      return true;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("explorer.createFolderError"));
      return false;
    }
  }

  async function handleRenameFolder(folderId: string, name: string): Promise<boolean> {
    if (!accessToken) return false;
    try {
      await apiRenameFolder(accessToken, folderId, name);
      await load(currentFolder.id);
      return true;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("explorer.renameFolderError"));
      return false;
    }
  }

  // Folder move via drag & drop (8, P23-S4) - the endpoint already existed
  // (see `handleRenameFolder` above, same PATCH endpoint, just a different
  // field), here called from the UI for the first time.
  async function handleMoveFolder(folderId: string, newParentId: string): Promise<boolean> {
    if (!accessToken) return false;
    try {
      await apiMoveFolder(accessToken, folderId, newParentId);
      await load(currentFolder.id);
      return true;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("explorer.moveFolderError"));
      return false;
    }
  }

  async function handleDeleteFolder(
    folderId: string
  ): Promise<"trashed" | "pending_approval" | false> {
    if (!accessToken) return false;
    try {
      // Since P7-S1b: regular trash path instead of immediate hard delete
      // (cascades over subfolders + contained documents, see
      // docs/services/folder-service.md). Since P7-S1c optionally deferred
      // via the four-eyes principle (`document.delete`/`folder.
      // delete`, see ExplorerPane) - only reload on immediate execution, a
      // delete request doesn't change the list yet.
      const result = await apiTrashFolder(accessToken, folderId);
      if (result.status === "trashed") await load(currentFolder.id);
      return result.status;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("explorer.deleteFolderError"));
      return false;
    }
  }

  async function handleDeleteDocument(
    documentId: string
  ): Promise<"trashed" | "pending_approval" | false> {
    if (!accessToken) return false;
    try {
      const result = await apiTrashDocument(accessToken, documentId);
      if (result.status === "trashed") await load(currentFolder.id);
      return result.status;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("explorer.deleteDocumentError"));
      return false;
    }
  }

  // "Open" from the favorites bookmark list (quickly finding things again,
  // since P7-S1d). Document: `openDocumentTab` is already independent of the
  // currently displayed folder, no navigation needed. Folder: walks up the
  // `parent_id` chain client-side via the existing `GET /folders/{id}` up to
  // the root (`"root"`) in order to reconstruct the full breadcrumb path for
  // `navigateToFolder` (P5b-S4) - no new backend endpoint needed for this.
  function handleOpenFavoriteDocument(doc: DocumentSummary) {
    openDocumentTab(doc);
  }

  // Walks up the `parent_id` chain client-side via the existing `GET
  // /folders/{id}` up to the root (`"root"`) in order to reconstruct the
  // full breadcrumb path for `navigateToFolder` (P5b-S4) - no new backend
  // endpoint needed for this. Shared foundation for "open" from the
  // favorites bookmark list (P7-S1d) AND from a teamspace root folder
  // (P14-S6).
  async function openFolderPath(folder: Folder) {
    if (!accessToken) return;
    const path: Folder[] = [folder];
    let current = folder;
    while (current.parent_id && current.parent_id !== "root") {
      try {
        current = await apiGetFolder(accessToken, current.parent_id);
        path.unshift(current);
      } catch {
        break;
      }
    }
    navigateToFolder(path);
    setView("documents");
  }

  async function handleOpenFavoriteFolder(folder: Folder) {
    await openFolderPath(folder);
  }

  function handleOpenFavoriteCase(caseItem: Case) {
    setOpenCaseId(caseItem.id);
    setView("cases");
  }

  // Authenticated direct links (post-roadmap phase 29, ADR 0109) - reads
  // `?document=<id>`/`?folder=<id>` (and since P90-S2 `?case=<id>`) directly from `window.location.search`
  // once on mount (not `useSearchParams()`, same reasoning as
  // RequireAuth.tsx: avoids a `<Suspense>` boundary requirement under
  // `output: "export"`), resolves via the already-existing `GET
  // /documents/{id}`/`GET /folders/{id}` and reuses the already-existing
  // `openDocumentTab`/`openFolderPath` navigation functions - no new
  // backend endpoint needed. A 403/404 surfaces via the normal `error`
  // state instead of silently falling back to the root folder.
  useEffect(() => {
    if (!accessToken) return;
    const params = new URLSearchParams(window.location.search);
    const documentId = params.get("document");
    const folderId = params.get("folder");
    // `?case=` (P90-S2): follow-up reminder mails link cases this way since
    // P90-S1; the case view opens it like "Open" from the favorites.
    const caseId = params.get("case");
    if (caseId) {
      setOpenCaseId(caseId);
      setView("cases");
      return;
    }
    if (!documentId && !folderId) return;
    (async () => {
      try {
        if (documentId) {
          const doc = await apiGetDocument(accessToken, documentId);
          openDocumentTab(doc);
        } else if (folderId) {
          const folder = await apiGetFolder(accessToken, folderId);
          await openFolderPath(folder);
        }
      } catch (err) {
        setError(err instanceof ApiError ? err.message : t("folderBrowser.deepLinkError"));
      }
    })();
    // Deliberately only once per mount (accessToken identity is stable
    // after login) - re-running on every accessToken reference change would
    // re-trigger this on unrelated re-renders.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accessToken]);

  // "Open folder" from a teamspace (2.5, P14-S6) - the teamspace itself only
  // knows the `root_folder_id` (opaque reference), not the full `Folder`
  // object, so a `GET /folders/{id}` is loaded first here.
  async function handleOpenTeamspaceFolder(folderId: string) {
    if (!accessToken) return;
    try {
      const folder = await apiGetFolder(accessToken, folderId);
      await openFolderPath(folder);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("folderBrowser.loadError"));
    }
  }

  // "Open folder" from the hand-folder/work-tray overview (14.2, Post-
  // Roadmap Phase 35 Session 4, ADR 0146) - same resolve-then-navigate
  // pattern as `handleOpenTeamspaceFolder` above.
  async function handleOpenHandFolder(folderId: string) {
    if (!accessToken) return;
    try {
      const folder = await apiGetFolder(accessToken, folderId);
      await openFolderPath(folder);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("folderBrowser.loadError"));
    }
  }

  // P105-S18/S19 (ADR 0286, patterns.md): the page title names the view
  // (WCAG 2.4.2), and a polite live region announces a view change, since
  // focus stays on the rail button (4.1.3).
  const { productName } = useBranding();
  const viewName =
    view === "crossTenant" && guest ? t("iconRail.crossTenantGuest") : t(`iconRail.${view}`);
  const homeTenants = (user?.guest_home_tenants ?? []).map((x) => x.display_name).join(", ");
  const [announcement, setAnnouncement] = useState("");
  const firstView = useRef(true);
  usePageTitle(`${viewName} – ${productName ?? t("meta.title")}`);
  useEffect(() => {
    if (firstView.current) {
      firstView.current = false;
      return;
    }
    setAnnouncement(t("a11y.viewChanged", { view: viewName }));
  }, [viewName, t]);

  return (
    <div className="flex h-screen flex-col">
      {/* Skip link (2.4.1): the first focusable element, visible on focus. */}
      <a href="#main" className="skip-link">
        {t("a11y.skipToContent")}
      </a>
      <p className="sr-only" role="status" aria-live="polite">
        {announcement}
      </p>
      {/* Narrow (P83-S13, ADR 0238): smaller padding and title, the title
          truncates in one line. Language, theme and log out sit behind the
          user name in the account menu at every width (P86-S1; the icon
          rail's settings gear is gone). */}
      <header className="flex items-center justify-between gap-3 border-b border-border px-4 py-2 md:px-6 md:py-3">
        {/* P83-S6 (punch list item 3): the title names the active view, in the
            icon rail's own words - it said "Dokumente" on every view before */}
        <h1 className="min-w-0 truncate max-md:text-xl">{viewName}</h1>
        <AccountMenu />
      </header>
      {guest && (
        <p
          role="note"
          className="m-0 border-b border-border bg-accent-bg px-4 py-2 text-sm md:px-6"
        >
          {t("crossTenant.guestBanner", { tenant: homeTenants || t("crossTenant.otherTenant") })}
        </p>
      )}

      <div className="flex min-h-0 flex-1">
        <IconRail activeView={view} onSelectView={setView} tenantMode={tenantMode} />
        <main id="main" tabIndex={-1} className="flex min-h-0 min-w-0 flex-1 outline-none">
          <DockableDocumentArea
            ref={dockableAreaRef}
            hidden={view !== "documents"}
            trail={trail}
            folders={folders}
            documents={documents}
            isLoading={isLoading}
            error={error}
            onOpenFolder={openFolder}
            onNavigateToFolder={navigateToFolder}
            onBreadcrumbClick={goToBreadcrumb}
            onCreateFolder={handleCreateFolder}
            onRenameFolder={handleRenameFolder}
            onMoveFolder={handleMoveFolder}
            onDeleteFolder={handleDeleteFolder}
            onDeleteDocument={handleDeleteDocument}
            token={accessToken ?? ""}
            favoritesUser={user?.username ?? ""}
            currentFolderId={currentFolder.id}
            onUploaded={() => load(currentFolder.id)}
            openDocuments={openDocuments}
            onOpenDocument={addOpenDocument}
            onCloseDocument={closeDocumentTab}
            onMetadataSaved={handleMetadataSaved}
            versionBumps={versionBumps}
            onDocumentVersionBump={bumpDocumentVersion}
          />
          {view !== "documents" && (
            <div className="main-area-single">
              {view === "search" ? (
                <SearchPane token={accessToken ?? ""} onOpenDocument={openDocumentTab} />
              ) : view === "approvals" ? (
                <ApprovalsPane token={accessToken ?? ""} currentPrincipalId={user?.sub ?? ""} />
              ) : view === "favorites" ? (
                <FavoritesPane
                  token={accessToken ?? ""}
                  currentUsername={user?.username ?? ""}
                  onOpenDocument={handleOpenFavoriteDocument}
                  onOpenFolder={handleOpenFavoriteFolder}
                  onOpenCase={handleOpenFavoriteCase}
                />
              ) : view === "reminders" ? (
                <RemindersPane
                  token={accessToken ?? ""}
                  currentUsername={user?.username ?? ""}
                  onOpenDocument={handleOpenFavoriteDocument}
                  onOpenFolder={handleOpenFavoriteFolder}
                  onOpenCase={handleOpenFavoriteCase}
                />
              ) : view === "teamspaces" ? (
                <TeamspacesPane
                  token={accessToken ?? ""}
                  currentPrincipalId={user?.sub ?? ""}
                  onOpenFolder={handleOpenTeamspaceFolder}
                />
              ) : view === "delegations" ? (
                <DelegationsPane token={accessToken ?? ""} currentPrincipalId={user?.sub ?? ""} />
              ) : view === "trash" ? (
                <TrashPane token={accessToken ?? ""} />
              ) : view === "quarantine" ? (
                <QuarantinePane token={accessToken ?? ""} />
              ) : view === "poststelle" ? (
                <PoststellePane token={accessToken ?? ""} />
              ) : view === "aussonderung" ? (
                <AussonderungPane token={accessToken ?? ""} />
              ) : view === "vorlagen" ? (
                <VorlagenPane token={accessToken ?? ""} />
              ) : view === "cases" ? (
                <CasesPane
                  token={accessToken ?? ""}
                  onOpenDocument={openDocumentTab}
                  openCaseId={openCaseId}
                />
              ) : view === "handFolders" ? (
                <HandFolderOverviewPane
                  token={accessToken ?? ""}
                  onOpenDocument={openDocumentTab}
                  onOpenFolder={handleOpenHandFolder}
                />
              ) : view === "crossTenant" ? (
                <CrossTenantPane
                  token={accessToken ?? ""}
                  guest={guest}
                  onOpenFolder={handleOpenTeamspaceFolder}
                  onOpenCase={(caseId) => {
                    setOpenCaseId(caseId);
                    setView("cases");
                  }}
                />
              ) : view === "recordsQuarantine" ? (
                <RecordsQuarantineOverviewPane
                  token={accessToken ?? ""}
                  onOpenDocument={openDocumentTab}
                />
              ) : (
                <KontaktePane token={accessToken ?? ""} />
              )}
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
