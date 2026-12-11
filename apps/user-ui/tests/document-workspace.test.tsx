import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DocumentWorkspace } from "@/components/DocumentWorkspace";
import { I18nProvider } from "@/i18n";
import { ApiError, type Folder } from "@/lib/api";

function renderWorkspace() {
  return render(
    <I18nProvider>
      <DocumentWorkspace />
    </I18nProvider>
  );
}

// Since P16-S1 (dockable workspace, `dockview-react`) EVERY
// dockview group itself carries a `role="region"` element with the same
// `aria-label` as its active panel (e.g. "Metadaten") - in addition to the
// actual `<section aria-label="Metadaten">` from `MetadataPanel`/
// `ExplorerPane` itself. As a result, `getByLabelText` always finds two
// matches for fixed panel titles (those not made unique per document like
// `PreviewPane`) - this helper filters specifically for the panel's
// own `<section>` element.
function getPaneSectionByLabel(name: string): HTMLElement {
  const matches = screen.getAllByLabelText(name);
  const section = matches.find((el) => el.tagName === "SECTION");
  if (!section) throw new Error(`Kein <section>-Element mit Label "${name}" gefunden`);
  return section;
}

const listChildFoldersMock = vi.fn();
const listDocumentsInFolderMock = vi.fn();
const downloadDocumentMock = vi.fn();
const exportFolderMock = vi.fn();
const getFolderExportMock = vi.fn();
const downloadFolderExportContentMock = vi.fn();
const uploadDocumentMock = vi.fn();
const createFolderMock = vi.fn();
const renameFolderMock = vi.fn();
const moveFolderMock = vi.fn();
const deleteFolderMock = vi.fn();
const getObjectTypeMock = vi.fn();
const updateDocumentMetadataMock = vi.fn();
const registerDocumentMock = vi.fn();
const promoteDocumentMock = vi.fn();
const getExportAccessibilityCheckMock = vi.fn();
const listAnnotationsMock = vi.fn();
const setDocumentClassificationLevelMock = vi.fn();
const getRedactionPreviewPageCountMock = vi.fn();
const getRedactionPreviewPageImageMock = vi.fn();
const redactDocumentMock = vi.fn();
const listDerivedDocumentsMock = vi.fn();
const listRenditionsMock = vi.fn();
const downloadRenditionContentMock = vi.fn();
const listOcrResultsMock = vi.fn();
const downloadOcrPageImageMock = vi.fn();
const listDocumentVersionsMock = vi.fn();
const downloadDocumentVersionMock = vi.fn();
const getSearchFacetsMock = vi.fn();
const searchDocumentsMock = vi.fn();
const listObjectTypesMock = vi.fn();
const getObjectTypeLayoutMock = vi.fn();
const getKennzeichenConfigMock = vi.fn();
const listSignaturesMock = vi.fn();
const createSignatureMock = vi.fn();
const verifySignatureMock = vi.fn();
const putDocumentRetentionMock = vi.fn();
const getRetentionConfigMock = vi.fn();
const getFolderRetentionConfigMock = vi.fn();
const restoreDocumentMock = vi.fn();
const listDeletedDocumentsMock = vi.fn();
const listLegalHoldsMock = vi.fn();
const createLegalHoldMock = vi.fn();
const releaseLegalHoldMock = vi.fn();
const trashFolderMock = vi.fn();
const restoreFolderMock = vi.fn();
const listDeletedFoldersMock = vi.fn();
const putFolderRetentionMock = vi.fn();
const listFolderLegalHoldsMock = vi.fn();
const createFolderLegalHoldMock = vi.fn();
const releaseFolderLegalHoldMock = vi.fn();
const trashDocumentMock = vi.fn();
const getApprovalConfigMock = vi.fn();
const listApprovalRequestsMock = vi.fn();
const approveApprovalRequestMock = vi.fn();
const rejectApprovalRequestMock = vi.fn();
const listFavoritesMock = vi.fn();
const addFavoriteMock = vi.fn();
const removeFavoriteMock = vi.fn();
const getDocumentMock = vi.fn();
const getFolderMock = vi.fn();
const getShareLinkConfigMock = vi.fn();
const updateFolderAttributesMock = vi.fn();
const listDeletedDocumentsGlobalMock = vi.fn();
const listDeletedFoldersGlobalMock = vi.fn();
const purgeDocumentMock = vi.fn();
const purgeFolderMock = vi.fn();

type ApiFn = (...args: unknown[]) => Promise<unknown>;
// Watch subscriptions (P90-S4): the explorer loads them for its context menu.
const watchApi = vi.hoisted(() => ({
  listWatches: vi.fn<(...args: unknown[]) => Promise<unknown>>(() => Promise.resolve([])),
  addWatch: vi.fn<(...args: unknown[]) => Promise<unknown>>(() => Promise.resolve({})),
  removeWatch: vi.fn<(...args: unknown[]) => Promise<unknown>>(() => Promise.resolve(undefined)),
}));

const caseApi = vi.hoisted(() => ({
  listCases: vi.fn<ApiFn>(() => Promise.resolve([])),
  // Never settles: the test only checks that the case is requested.
  getCase: vi.fn<ApiFn>(() => new Promise(() => undefined)),
  listCaseDocuments: vi.fn<ApiFn>(() => Promise.resolve([])),
  listProcessDefinitions: vi.fn<ApiFn>(() => Promise.resolve([])),
}));

// eslint-disable-next-line @typescript-eslint/no-unused-vars -- typed for the call assertion
const getIncomingSignatureSummariesMock = vi.fn((..._args: unknown[]) => Promise.resolve({}));

const listReleasedAktenplanUnitsMock = vi.fn();

vi.mock("@/lib/api", () => ({
  // The released Aktenplan (P109-S6).
  listReleasedAktenplanUnits: (...args: unknown[]) => listReleasedAktenplanUnitsMock(...args),
  // Shares across tenants (P105-S49): a standalone installation, no guest.
  getTenantMode: vi.fn().mockResolvedValue({ tenant: null }),
  isGuest: () => false,
  getObjectPermissions: vi.fn().mockResolvedValue([]),
  // Beteiligte in the metadata panel (P108-S5b): none linked.
  listContactLinks: vi.fn().mockResolvedValue([]),
  // The open file's medium (P108-S6b): electronic.
  getFolderMedium: vi.fn().mockResolvedValue({ counts: {}, medium: "electronic" }),
  // Office properties file → DMS (P108-S7b): no open proposal.
  getOfficeProposal: vi.fn().mockResolvedValue(null),
  // Incoming-signature badges and section (P92-S3): no results by default.
  getIncomingSignatureSummaries: (...args: unknown[]) => getIncomingSignatureSummariesMock(...args),
  getIncomingSignatures: (_token: string, documentId: string) =>
    Promise.resolve({ document_id: documentId, summaries: [], validations: [] }),
  listChildFolders: (...args: unknown[]) => listChildFoldersMock(...args),
  listDocumentsInFolder: (...args: unknown[]) => listDocumentsInFolderMock(...args),
  downloadDocument: (...args: unknown[]) => downloadDocumentMock(...args),
  exportFolder: (...args: unknown[]) => exportFolderMock(...args),
  getFolderExport: (...args: unknown[]) => getFolderExportMock(...args),
  downloadFolderExportContent: (...args: unknown[]) => downloadFolderExportContentMock(...args),
  uploadDocument: (...args: unknown[]) => uploadDocumentMock(...args),
  getStorageQuotaForFolder: vi.fn().mockResolvedValue(null),
  createFolder: (...args: unknown[]) => createFolderMock(...args),
  renameFolder: (...args: unknown[]) => renameFolderMock(...args),
  moveFolder: (...args: unknown[]) => moveFolderMock(...args),
  deleteFolder: (...args: unknown[]) => deleteFolderMock(...args),
  trashFolder: (...args: unknown[]) => trashFolderMock(...args),
  restoreFolder: (...args: unknown[]) => restoreFolderMock(...args),
  listDeletedFolders: (...args: unknown[]) => listDeletedFoldersMock(...args),
  putFolderRetention: (...args: unknown[]) => putFolderRetentionMock(...args),
  listFolderLegalHolds: (...args: unknown[]) => listFolderLegalHoldsMock(...args),
  createFolderLegalHold: (...args: unknown[]) => createFolderLegalHoldMock(...args),
  releaseFolderLegalHold: (...args: unknown[]) => releaseFolderLegalHoldMock(...args),
  trashDocument: (...args: unknown[]) => trashDocumentMock(...args),
  getApprovalConfig: (...args: unknown[]) => getApprovalConfigMock(...args),
  listApprovalRequests: (...args: unknown[]) => listApprovalRequestsMock(...args),
  approveApprovalRequest: (...args: unknown[]) => approveApprovalRequestMock(...args),
  rejectApprovalRequest: (...args: unknown[]) => rejectApprovalRequestMock(...args),
  listFavorites: (...args: unknown[]) => listFavoritesMock(...args),
  listWatches: (...args: unknown[]) => watchApi.listWatches(...args),
  addWatch: (...args: unknown[]) => watchApi.addWatch(...args),
  removeWatch: (...args: unknown[]) => watchApi.removeWatch(...args),
  // Follow-up reminders (P90-S2): the icon rail's due badge.
  countDueReminders: () => Promise.resolve(0),
  // The case view, for the `?case=` deep link test (P90-S2).
  listCases: (...args: unknown[]) => caseApi.listCases(...args),
  getCase: (...args: unknown[]) => caseApi.getCase(...args),
  listCaseDocuments: (...args: unknown[]) => caseApi.listCaseDocuments(...args),
  listProcessDefinitions: (...args: unknown[]) => caseApi.listProcessDefinitions(...args),
  addFavorite: (...args: unknown[]) => addFavoriteMock(...args),
  removeFavorite: (...args: unknown[]) => removeFavoriteMock(...args),
  getDocument: (...args: unknown[]) => getDocumentMock(...args),
  getFolder: (...args: unknown[]) => getFolderMock(...args),
  getShareLinkConfig: (...args: unknown[]) => getShareLinkConfigMock(...args),
  updateFolderAttributes: (...args: unknown[]) => updateFolderAttributesMock(...args),
  listDeletedDocumentsGlobal: (...args: unknown[]) => listDeletedDocumentsGlobalMock(...args),
  listDeletedFoldersGlobal: (...args: unknown[]) => listDeletedFoldersGlobalMock(...args),
  purgeDocument: (...args: unknown[]) => purgeDocumentMock(...args),
  purgeFolder: (...args: unknown[]) => purgeFolderMock(...args),
  getObjectType: (...args: unknown[]) => getObjectTypeMock(...args),
  listObjectTypes: (...args: unknown[]) => listObjectTypesMock(...args),
  getObjectTypeLayout: (...args: unknown[]) => getObjectTypeLayoutMock(...args),
  getKennzeichenConfig: (...args: unknown[]) => getKennzeichenConfigMock(...args),
  updateDocumentMetadata: (...args: unknown[]) => updateDocumentMetadataMock(...args),
  registerDocument: (...args: unknown[]) => registerDocumentMock(...args),
  promoteDocument: (...args: unknown[]) => promoteDocumentMock(...args),
  getExportAccessibilityCheck: (...args: unknown[]) => getExportAccessibilityCheckMock(...args),
  listAnnotations: (...args: unknown[]) => listAnnotationsMock(...args),
  setDocumentClassificationLevel: (...args: unknown[]) =>
    setDocumentClassificationLevelMock(...args),
  getRedactionPreviewPageCount: (...args: unknown[]) => getRedactionPreviewPageCountMock(...args),
  getRedactionPreviewPageImage: (...args: unknown[]) => getRedactionPreviewPageImageMock(...args),
  redactDocument: (...args: unknown[]) => redactDocumentMock(...args),
  listDerivedDocuments: (...args: unknown[]) => listDerivedDocumentsMock(...args),
  // E-invoices (P103-S2): no version here is one.
  getVersionEinvoice: vi.fn().mockResolvedValue(null),
  listRenditions: (...args: unknown[]) => listRenditionsMock(...args),
  downloadRenditionContent: (...args: unknown[]) => downloadRenditionContentMock(...args),
  listOcrResults: (...args: unknown[]) => listOcrResultsMock(...args),
  downloadOcrPageImage: (...args: unknown[]) => downloadOcrPageImageMock(...args),
  listDocumentVersions: (...args: unknown[]) => listDocumentVersionsMock(...args),
  downloadDocumentVersion: (...args: unknown[]) => downloadDocumentVersionMock(...args),
  officeLaunchInfo: vi.fn().mockReturnValue(null),
  createWebdavEditToken: vi.fn(),
  officeLaunchUrl: vi.fn(),
  getSearchFacets: (...args: unknown[]) => getSearchFacetsMock(...args),
  searchDocuments: (...args: unknown[]) => searchDocumentsMock(...args),
  listSignatures: (...args: unknown[]) => listSignaturesMock(...args),
  createSignature: (...args: unknown[]) => createSignatureMock(...args),
  verifySignature: (...args: unknown[]) => verifySignatureMock(...args),
  putDocumentRetention: (...args: unknown[]) => putDocumentRetentionMock(...args),
  getRetentionConfig: (...args: unknown[]) => getRetentionConfigMock(...args),
  getFolderRetentionConfig: (...args: unknown[]) => getFolderRetentionConfigMock(...args),
  restoreDocument: (...args: unknown[]) => restoreDocumentMock(...args),
  listDeletedDocuments: (...args: unknown[]) => listDeletedDocumentsMock(...args),
  listLegalHolds: (...args: unknown[]) => listLegalHoldsMock(...args),
  createLegalHold: (...args: unknown[]) => createLegalHoldMock(...args),
  releaseLegalHold: (...args: unknown[]) => releaseLegalHoldMock(...args),
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
    }
  },
}));

// Mutable instead of a fixed role, so tests for reference-number
// role checking (P5e-S3) can set `realm_roles` explicitly - `vi.hoisted`
// is needed since the `vi.mock` factory below runs earlier than normal
// `const`/`let` declarations in the module.
const { authState } = vi.hoisted(() => ({
  authState: { realmRoles: [] as string[], permissions: [] as string[] },
}));

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return {
    ...actual,
    useAuth: () => ({
      user: { sub: "u1", username: "alice", email: null, realm_roles: authState.realmRoles },
      permissions: authState.permissions,
      accessToken: "token-123",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

const document1 = {
  id: "d1",
  title: "Rechnung.pdf",
  folder_id: "root",
  object_type_id: null,
  attributes: {},
  current_version_number: 1,
  deleted_at: null,
  deleted_by: null,
  created_by: "alice",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  registered_at: "2026-01-01T00:00:00Z",
  classification_level: null,
  derivation_type: null,
};

describe("DocumentWorkspace", () => {
  beforeEach(() => {
    // Authenticated direct links (post-roadmap phase 29, ADR 0109) - reset
    // to a clean, query-string-free URL before every test, since a handful
    // of tests below deliberately set `?document=`/`?folder=` via
    // `window.history.pushState` and jsdom's `window.location` otherwise
    // persists across tests within this file.
    window.history.pushState({}, "", "/");
    listChildFoldersMock.mockReset();
    listDocumentsInFolderMock.mockReset();
    downloadDocumentMock.mockReset();
    exportFolderMock.mockReset();
    getFolderExportMock.mockReset();
    downloadFolderExportContentMock.mockReset();
    uploadDocumentMock.mockReset();
    createFolderMock.mockReset();
    renameFolderMock.mockReset();
    moveFolderMock.mockReset();
    deleteFolderMock.mockReset();
    getObjectTypeMock.mockReset();
    updateDocumentMetadataMock.mockReset();
    registerDocumentMock.mockReset();
    promoteDocumentMock.mockReset();
    getExportAccessibilityCheckMock.mockReset();
    getExportAccessibilityCheckMock.mockResolvedValue({ is_pdf: true, is_tagged: true });
    listAnnotationsMock.mockReset();
    listAnnotationsMock.mockResolvedValue({ items: [], can_share: true, page_groups: {} });
    setDocumentClassificationLevelMock.mockReset();
    getRedactionPreviewPageCountMock.mockReset();
    getRedactionPreviewPageImageMock.mockReset();
    redactDocumentMock.mockReset();
    listDerivedDocumentsMock.mockReset();
    listDerivedDocumentsMock.mockResolvedValue([]);
    listRenditionsMock.mockReset();
    listRenditionsMock.mockResolvedValue([]);
    downloadRenditionContentMock.mockReset();
    listOcrResultsMock.mockReset();
    listOcrResultsMock.mockResolvedValue([]);
    downloadOcrPageImageMock.mockReset();
    listSignaturesMock.mockReset();
    listSignaturesMock.mockResolvedValue([]);
    createSignatureMock.mockReset();
    verifySignatureMock.mockReset();
    putDocumentRetentionMock.mockReset();
    getRetentionConfigMock.mockReset();
    getRetentionConfigMock.mockResolvedValue({
      deletion_reason_required: false,
      reminder_lead_days: null,
      deletion_reason_catalog: [],
      updated_at: "2026-01-01T00:00:00Z",
    });
    getFolderRetentionConfigMock.mockReset();
    getFolderRetentionConfigMock.mockResolvedValue({
      deletion_reason_required: false,
      reminder_lead_days: null,
      deletion_reason_catalog: [],
      updated_at: "2026-01-01T00:00:00Z",
    });
    restoreDocumentMock.mockReset();
    listDeletedDocumentsMock.mockReset();
    listDeletedDocumentsMock.mockResolvedValue([]);
    listLegalHoldsMock.mockReset();
    listLegalHoldsMock.mockResolvedValue([]);
    createLegalHoldMock.mockReset();
    releaseLegalHoldMock.mockReset();
    trashFolderMock.mockReset();
    restoreFolderMock.mockReset();
    listDeletedFoldersMock.mockReset();
    listDeletedFoldersMock.mockResolvedValue([]);
    putFolderRetentionMock.mockReset();
    listFolderLegalHoldsMock.mockReset();
    listFolderLegalHoldsMock.mockResolvedValue([]);
    createFolderLegalHoldMock.mockReset();
    releaseFolderLegalHoldMock.mockReset();
    trashDocumentMock.mockReset();
    getApprovalConfigMock.mockReset();
    getApprovalConfigMock.mockResolvedValue({
      action_type: "folder.delete",
      requires_approval: false,
      required_permission: null,
      updated_at: "2026-01-01T00:00:00Z",
    });
    listApprovalRequestsMock.mockReset();
    listApprovalRequestsMock.mockResolvedValue([]);
    approveApprovalRequestMock.mockReset();
    rejectApprovalRequestMock.mockReset();
    listFavoritesMock.mockReset();
    listFavoritesMock.mockResolvedValue([]);
    addFavoriteMock.mockReset();
    removeFavoriteMock.mockReset();
    getDocumentMock.mockReset();
    getFolderMock.mockReset();
    updateFolderAttributesMock.mockReset();
    listDeletedDocumentsGlobalMock.mockReset();
    listDeletedDocumentsGlobalMock.mockResolvedValue([]);
    listDeletedFoldersGlobalMock.mockReset();
    listDeletedFoldersGlobalMock.mockResolvedValue([]);
    purgeDocumentMock.mockReset();
    purgeFolderMock.mockReset();
    listDocumentVersionsMock.mockReset();
    listDocumentVersionsMock.mockResolvedValue([
      {
        version_number: 1,
        filename: "Rechnung.pdf",
        content_type: "application/pdf",
        size_bytes: 1,
        checksum_sha256: "x",
        is_conflict: false,
        based_on_version_number: null,
        comment: null,
        created_by: "alice",
        created_at: "2026-01-01T00:00:00Z",
      },
    ]);
    downloadDocumentVersionMock.mockReset();
    getSearchFacetsMock.mockReset();
    getSearchFacetsMock.mockResolvedValue({ object_types: [] });
    searchDocumentsMock.mockReset();
    searchDocumentsMock.mockResolvedValue({
      results: [],
      total_returned: 0,
      facet_counts: { folder: [], object_type: [] },
    });
    listObjectTypesMock.mockReset();
    listObjectTypesMock.mockResolvedValue([]);
    listReleasedAktenplanUnitsMock.mockReset();
    listReleasedAktenplanUnitsMock.mockResolvedValue([]);
    getObjectTypeLayoutMock.mockReset();
    // No configured layout by default - MetadataPanel/SearchPane/
    // UploadForm then fall back to their respective fallback behavior
    // (see SearchPane.tsx `fallbackLayout`), so existing tests unrelated
    // to layout keep working unchanged.
    getObjectTypeLayoutMock.mockRejectedValue(new Error("no layout mocked for this test"));
    getKennzeichenConfigMock.mockReset();
    getKennzeichenConfigMock.mockResolvedValue({
      show_before_filename: true,
      updated_at: "2026-01-01T00:00:00Z",
    });
    getShareLinkConfigMock.mockReset();
    getShareLinkConfigMock.mockResolvedValue({
      enabled: false,
      max_validity_days: 30,
      updated_at: "2026-01-01T00:00:00Z",
    });
    authState.realmRoles = [];
    authState.permissions = [];
    window.localStorage.clear();
  });

  it("lists subfolders and documents of the current folder", async () => {
    listChildFoldersMock.mockResolvedValue([
      { id: "f1", name: "Verträge", parent_id: "root", object_type_id: null, attributes: {} },
    ]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);

    renderWorkspace();

    expect(await screen.findByText(/Verträge/)).toBeInTheDocument();
    expect(screen.getByText(/Rechnung.pdf/)).toBeInTheDocument();
    expect(listChildFoldersMock).toHaveBeenCalledWith("token-123", "root");
  });

  it("shows a signature badge for the current version of a listed document (P92-S3)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    getIncomingSignatureSummariesMock.mockResolvedValueOnce({
      [document1.id]: [
        {
          version_number: document1.current_version_number,
          run_id: "r1",
          signature_count: 1,
          worst_indication: "TOTAL-PASSED",
          best_qualification: "qes",
          changed_after_signing: false,
          truncated: false,
          validated_at: "2026-11-24T10:00:00Z",
        },
      ],
    } as never);

    renderWorkspace();

    expect(await screen.findByText("Qualifiziert signiert")).toBeInTheDocument();
    expect(getIncomingSignatureSummariesMock).toHaveBeenCalledWith("token-123", [document1.id]);
  });

  it("moves a folder via drag-and-drop onto another folder in the list view (P23-S4)", async () => {
    listChildFoldersMock.mockResolvedValue([
      { id: "f1", name: "Verträge", parent_id: "root", object_type_id: null, attributes: {} },
      { id: "f2", name: "Rechnungen", parent_id: "root", object_type_id: null, attributes: {} },
    ]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    moveFolderMock.mockResolvedValue({ id: "f1", name: "Verträge", parent_id: "f2" });

    renderWorkspace();

    const sourceRow = (await screen.findByText(/Verträge/)).closest("li");
    const targetRow = screen.getByText(/Rechnungen/).closest("li");
    expect(sourceRow).toBeTruthy();
    expect(targetRow).toBeTruthy();

    fireEvent.dragStart(sourceRow!);
    fireEvent.dragOver(targetRow!);
    fireEvent.drop(targetRow!);

    await waitFor(() => expect(moveFolderMock).toHaveBeenCalledWith("token-123", "f1", "f2"));
    // Moving reloads the current folder, just like renaming/deleting.
    await waitFor(() => expect(listChildFoldersMock.mock.calls.length).toBeGreaterThan(1));
  });

  it("ignores dropping a folder onto itself instead of calling moveFolder (P23-S4)", async () => {
    listChildFoldersMock.mockResolvedValue([
      { id: "f1", name: "Verträge", parent_id: "root", object_type_id: null, attributes: {} },
    ]);
    listDocumentsInFolderMock.mockResolvedValue([]);

    renderWorkspace();

    const row = (await screen.findByText(/Verträge/)).closest("li");
    fireEvent.dragStart(row!);
    fireEvent.dragOver(row!);
    fireEvent.drop(row!);

    expect(moveFolderMock).not.toHaveBeenCalled();
  });

  it("moves a folder via drag-and-drop in the tree view, but refuses to drop it onto its own descendant (P23-S4)", async () => {
    listChildFoldersMock.mockImplementation(async (_token: string, folderId: string) => {
      if (folderId === "root") {
        return [
          { id: "f1", name: "Verträge", parent_id: "root", object_type_id: null, attributes: {} },
        ];
      }
      if (folderId === "f1") {
        return [
          { id: "f1a", name: "Unterordner", parent_id: "f1", object_type_id: null, attributes: {} },
        ];
      }
      return [];
    });
    listDocumentsInFolderMock.mockResolvedValue([]);
    moveFolderMock.mockResolvedValue({ id: "f1a", name: "Unterordner", parent_id: "root" });

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText("Baum"));
    await user.click(await screen.findByLabelText("Verträge aufklappen"));
    // In FolderTree, the drag&drop handlers are attached to `<span class="tree-row">`
    // (not to the `<li>` - that would have no effect as a target element in the test,
    // since DOM events don't propagate into child elements), hence
    // `.closest("span.tree-row")` instead of "li" as in the list view above.
    const childRow = (await screen.findByText(/Unterordner/)).closest("span.tree-row");
    const parentRow = screen.getByText(/Verträge/).closest("span.tree-row");
    expect(childRow).toBeTruthy();
    expect(parentRow).toBeTruthy();

    // Invalid: the parent folder ("Verträge") cannot be moved into its own
    // descendant visible in the tree ("Unterordner").
    fireEvent.dragStart(parentRow!);
    fireEvent.dragOver(childRow!);
    fireEvent.drop(childRow!);
    expect(moveFolderMock).not.toHaveBeenCalled();

    // Valid: the descendant ("Unterordner") can be moved to the root.
    // `within(...)`, since "Start" appears both in the breadcrumb and as the root row
    // of the tree - the root row itself is not an <li> (only
    // child folders are), hence .closest("span.tree-row") instead of "li".
    const treeContainer = screen.getByLabelText("Ordner-Baumansicht");
    const rootRow = within(treeContainer).getByText(/Start/).closest("span.tree-row");
    expect(rootRow).toBeTruthy();
    fireEvent.dragStart(childRow!);
    fireEvent.dragOver(rootRow!);
    fireEvent.drop(rootRow!);

    await waitFor(() => expect(moveFolderMock).toHaveBeenCalledWith("token-123", "f1a", "root"));
  });

  it("shows the favorite marker for a folder and a document in the tree view (P23-S5)", async () => {
    listChildFoldersMock.mockResolvedValue([
      { id: "f1", name: "Verträge", parent_id: "root", object_type_id: null, attributes: {} },
    ]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    listFavoritesMock.mockResolvedValue([
      {
        id: "fav-1",
        user_id: "alice",
        object_type: "folder",
        object_id: "f1",
        created_at: "2026-01-01T00:00:00Z",
      },
      {
        id: "fav-2",
        user_id: "alice",
        object_type: "document",
        object_id: "d1",
        created_at: "2026-01-01T00:00:00Z",
      },
    ]);

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText("Baum"));

    const treeContainer = await screen.findByLabelText("Ordner-Baumansicht");
    await waitFor(() => {
      const folderButton = within(treeContainer)
        .getByText(/Verträge/)
        .closest("button");
      expect(
        within(folderButton as HTMLElement).getByRole("img", { name: "Favorit" })
      ).toBeInTheDocument();
    });
    const documentButton = within(treeContainer)
      .getByText(/Rechnung\.pdf/)
      .closest("button");
    expect(
      within(documentButton as HTMLElement).getByRole("img", { name: "Favorit" })
    ).toBeInTheDocument();
  });

  it("reloads PreviewPane's version list after a successful signature, without reopening the document (P23-S7)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    listRenditionsMock.mockResolvedValue([]);
    downloadDocumentVersionMock.mockResolvedValue(
      new Blob(["%PDF-1.4"], { type: "application/pdf" })
    );
    // First call per panel (PreviewPane, SignaturesPanel.isSignable) sees
    // only version 1 - everything after that (after the signature) also sees version 2, to
    // prove that PreviewPane actually reloads instead of just re-rendering
    // the row.
    const v1 = {
      version_number: 1,
      filename: "Rechnung.pdf",
      content_type: "application/pdf",
      size_bytes: 1,
      checksum_sha256: "x",
      is_conflict: false,
      based_on_version_number: null,
      comment: null,
      created_by: "alice",
      created_at: "2026-01-01T00:00:00Z",
    };
    const v2 = { ...v1, version_number: 2, comment: "PAdES-Signatur" };
    listDocumentVersionsMock
      .mockResolvedValueOnce([v1])
      .mockResolvedValueOnce([v1])
      .mockResolvedValue([v1, v2]);
    createSignatureMock.mockResolvedValue({
      id: 1,
      document_id: "d1",
      level: "ses",
      signer_display_name: "alice",
      signed_at: "2026-01-02T00:00:00Z",
    });

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/Rechnung.pdf/));
    const previewPane = await screen.findByLabelText("Vorschau: Rechnung.pdf");
    // Version selector is always visible, even with only one version so far.
    expect(within(previewPane).getByLabelText("Version auswählen")).toBeInTheDocument();
    expect(within(previewPane).queryByText("Version 2")).not.toBeInTheDocument();

    await user.click(await screen.findByText("Jetzt signieren"));

    await waitFor(() => expect(createSignatureMock).toHaveBeenCalled());
    // PreviewPane has reloaded (without the document being reopened)
    // and now shows both versions for selection.
    await waitFor(() => expect(within(previewPane).getByText("Version 2")).toBeInTheDocument());
  });

  it("opens the same right-click context menu (delete/favorite) for a folder in the tree view (P23-S8)", async () => {
    listChildFoldersMock.mockResolvedValue([
      { id: "f1", name: "Verträge", parent_id: "root", object_type_id: null, attributes: {} },
    ]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    trashFolderMock.mockResolvedValue({ status: "trashed" });
    vi.spyOn(window, "confirm").mockReturnValue(true);

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText("Baum"));
    const treeContainer = await screen.findByLabelText("Ordner-Baumansicht");
    const folderRow = within(treeContainer)
      .getByText(/Verträge/)
      .closest("span.tree-row");
    expect(folderRow).toBeTruthy();

    fireEvent.contextMenu(folderRow!);
    await user.click(await screen.findByText("Verträge löschen"));

    await waitFor(() => expect(trashFolderMock).toHaveBeenCalledWith("token-123", "f1"));
  });

  it("opens the right-click context menu for a document in the tree view and toggles a favorite (P23-S8)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    listFavoritesMock.mockResolvedValueOnce([]).mockResolvedValueOnce([
      {
        id: "fav-1",
        user_id: "alice",
        object_type: "document",
        object_id: "d1",
        created_at: "2026-01-01T00:00:00Z",
      },
    ]);
    addFavoriteMock.mockResolvedValue({});

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText("Baum"));
    const treeContainer = await screen.findByLabelText("Ordner-Baumansicht");
    const documentRow = within(treeContainer)
      .getByText(/Rechnung\.pdf/)
      .closest("span.tree-row");
    expect(documentRow).toBeTruthy();

    fireEvent.contextMenu(documentRow!);
    await user.click(await screen.findByText('"Rechnung.pdf" zu Favoriten hinzufügen'));

    await waitFor(() =>
      expect(addFavoriteMock).toHaveBeenCalledWith("token-123", {
        user_id: "alice",
        object_type: "document",
        object_id: "d1",
      })
    );
    await waitFor(() => {
      const button = within(treeContainer)
        .getByText(/Rechnung\.pdf/)
        .closest("button");
      expect(
        within(button as HTMLElement).getByRole("img", { name: "Favorit" })
      ).toBeInTheDocument();
    });
  });

  it("runs a preview action from the tree's context menu: opens the document and its form (P92-S4)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText("Baum"));
    const treeContainer = await screen.findByLabelText("Ordner-Baumansicht");
    const documentRow = within(treeContainer)
      .getByText(/Rechnung\.pdf/)
      .closest("span.tree-row");
    fireEvent.contextMenu(documentRow!);
    const menu = await screen.findByRole("menu");
    // Opening and the preview's actions come first, deleting last.
    const labels = within(menu)
      .getAllByRole("menuitem")
      .map((item) => item.textContent);
    expect(labels[0]).toBe('"Rechnung.pdf" öffnen');
    expect(labels).toContain('"Rechnung.pdf" herunterladen');
    expect(labels[labels.length - 1]).toBe('"Rechnung.pdf" löschen');

    await user.click(within(menu).getByText('"Rechnung.pdf" für Behördenübergabe exportieren …'));

    expect(await screen.findByLabelText(/Empfangende Behörde/)).toBeInTheDocument();
  });

  it("navigates into a subfolder and updates the breadcrumb", async () => {
    listChildFoldersMock.mockImplementation(async (_token: string, folderId: string) => {
      if (folderId === "root") {
        return [
          { id: "f1", name: "Verträge", parent_id: "root", object_type_id: null, attributes: {} },
        ];
      }
      return [];
    });
    listDocumentsInFolderMock.mockResolvedValue([]);

    const user = userEvent.setup();
    renderWorkspace();

    const folderButton = await screen.findByText(/Verträge/);
    await user.click(folderButton);

    await waitFor(() => expect(listChildFoldersMock).toHaveBeenCalledWith("token-123", "f1"));
    const breadcrumbs = screen.getByLabelText("Ordnerpfad");
    expect(within(breadcrumbs).getByText("Verträge")).toBeInTheDocument();
    expect(within(breadcrumbs).getByText("Start")).toBeInTheDocument();
  });

  it("opens a document as a tab and syncs the preview pane", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    listRenditionsMock.mockResolvedValue([]);

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/Rechnung.pdf/));

    // Since P16-S1, dockview renders its own tab list per panel group
    // (Explorer/preview/metadata each independent, see
    // `DockableDocumentArea`) - `getByRole("tablist")` would therefore no longer
    // be unique. The document tab itself, however, has a unique
    // accessible name (the document title).
    expect(screen.getByRole("tab", { name: "Rechnung.pdf" })).toBeInTheDocument();
    const previewPane = screen.getByLabelText("Vorschau: Rechnung.pdf");
    expect(within(previewPane).getByText("Rechnung.pdf")).toBeInTheDocument();
    expect(listRenditionsMock).toHaveBeenCalledWith("token-123", "d1", 1);
    expect(
      await screen.findByText(/Für dieses Dokument liegt noch keine Vorschau vor/)
    ).toBeInTheDocument();
  });

  // P83-S13 (ADR 0238 Decision 5): below 768px one pane at a time instead of
  // dockview's three. matchMedia is stubbed to report only the narrow query.
  describe("single-pane mode below 768px (P83-S13)", () => {
    const document2 = { ...document1, id: "d9", title: "Zweitdokument.pdf" };

    function stubNarrow() {
      const original = window.matchMedia;
      window.matchMedia = ((query: string) => ({
        ...original(query),
        matches: query === "(max-width: 767.98px)",
        addEventListener: () => {},
        removeEventListener: () => {},
      })) as typeof window.matchMedia;
      return () => {
        window.matchMedia = original;
      };
    }

    it("shows a pane switcher instead of dockview and hides the layout reset", async () => {
      const restore = stubNarrow();
      try {
        listChildFoldersMock.mockResolvedValue([]);
        listDocumentsInFolderMock.mockResolvedValue([document1]);
        renderWorkspace();

        const switcher = await screen.findByRole("group", { name: "Arbeitsbereich" });
        expect(within(switcher).getByRole("button", { name: "Explorer" })).toHaveAttribute(
          "aria-pressed",
          "true"
        );
        expect(screen.queryByRole("button", { name: "Standardanordnung" })).not.toBeInTheDocument();
        // The hidden dockview panels render nothing, so the explorer exists once.
        expect(await screen.findAllByText(/Rechnung.pdf/)).toHaveLength(1);
      } finally {
        restore();
      }
    });

    it("jumps to Vorschau when a document is opened, with chips for several documents", async () => {
      const restore = stubNarrow();
      try {
        listChildFoldersMock.mockResolvedValue([]);
        listDocumentsInFolderMock.mockResolvedValue([document1, document2]);
        listRenditionsMock.mockResolvedValue([]);
        const user = userEvent.setup();
        renderWorkspace();

        await user.click(await screen.findByText(/Rechnung.pdf/));
        const switcher = screen.getByRole("group", { name: "Arbeitsbereich" });
        expect(within(switcher).getByRole("button", { name: "Vorschau (1)" })).toHaveAttribute(
          "aria-pressed",
          "true"
        );
        expect(screen.getByLabelText("Vorschau: Rechnung.pdf")).toBeInTheDocument();

        await user.click(within(switcher).getByRole("button", { name: "Explorer" }));
        await user.click(await screen.findByText(/Zweitdokument.pdf/));
        expect(screen.getByLabelText("Vorschau: Zweitdokument.pdf")).toBeInTheDocument();
        const chips = screen.getByRole("group", { name: "Offene Dokumente" });
        expect(within(chips).getByRole("button", { name: "Zweitdokument.pdf" })).toHaveAttribute(
          "aria-pressed",
          "true"
        );

        // Closing the active document falls back to the remaining one.
        await user.click(
          within(chips).getByRole("button", { name: "Zweitdokument.pdf schließen" })
        );
        expect(screen.getByLabelText("Vorschau: Rechnung.pdf")).toBeInTheDocument();
        expect(within(switcher).getByRole("button", { name: "Vorschau (1)" })).toBeInTheDocument();
      } finally {
        restore();
      }
    });
  });

  describe("Dockbarer Arbeitsbereich (dockview, P16-S1)", () => {
    const document2 = { ...document1, id: "d9", title: "Zweitdokument.pdf" };

    it("opens a second document as another tab in the same preview group", async () => {
      listChildFoldersMock.mockResolvedValue([]);
      listDocumentsInFolderMock.mockResolvedValue([document1, document2]);
      listRenditionsMock.mockResolvedValue([]);

      const user = userEvent.setup();
      renderWorkspace();

      await user.click(await screen.findByText(/Rechnung.pdf/));
      await user.click(await screen.findByText(/Zweitdokument.pdf/));

      // Both documents exist as separate tabs of the same dockview group
      // and can be split off into their own group by dragging ("multiple
      // documents visible and arrangeable at the same time", concept 8 - dockview
      // itself handles the splitting/docking, see ADR 0057). Only the
      // currently active tab renders its content (dockview's own,
      // browser-tab-like default behavior per group) - only an
      // actual split into a second group shows both
      // at the same time, which cannot be meaningfully reproduced in jsdom
      // (no real drag&drop).
      expect(screen.getByRole("tab", { name: "Rechnung.pdf" })).toBeInTheDocument();
      expect(screen.getByRole("tab", { name: "Zweitdokument.pdf" })).toBeInTheDocument();
      expect(screen.getByLabelText("Vorschau: Zweitdokument.pdf")).toBeInTheDocument();
    });

    it("removes a document from state when its dockview tab is closed", async () => {
      listChildFoldersMock.mockResolvedValue([]);
      listDocumentsInFolderMock.mockResolvedValue([document1]);
      listRenditionsMock.mockResolvedValue([]);

      const user = userEvent.setup();
      renderWorkspace();

      await user.click(await screen.findByText(/Rechnung.pdf/));
      expect(screen.getByRole("tab", { name: "Rechnung.pdf" })).toBeInTheDocument();

      // P105-S18 (ADR 0286): the close mark is for the pointer only and hidden
      // from assistive technology (no nested button inside role="tab"); the
      // tab announces Delete as its shortcut.
      const tab = screen.getByRole("tab", { name: "Rechnung.pdf" });
      expect(tab).toHaveAttribute("aria-keyshortcuts", "Delete");
      expect(within(tab).queryByRole("button")).not.toBeInTheDocument();
      await user.click(tab.querySelector(".dv-default-tab-action") as HTMLElement);

      expect(screen.queryByRole("tab", { name: "Rechnung.pdf" })).not.toBeInTheDocument();
      expect(screen.queryByLabelText("Vorschau: Rechnung.pdf")).not.toBeInTheDocument();
    });

    it("announces opening a document in German (P105-S20)", async () => {
      listChildFoldersMock.mockResolvedValue([]);
      listDocumentsInFolderMock.mockResolvedValue([document1]);
      listRenditionsMock.mockResolvedValue([]);

      const user = userEvent.setup();
      const { container } = renderWorkspace();
      await user.click(await screen.findByText(/Rechnung.pdf/));
      await waitFor(() =>
        expect(
          Array.from(container.querySelectorAll(".dv-live-region"))
            .map((region) => region.textContent)
            .join(" ")
        ).toMatch(/geöffnet|geschlossen/)
      );
      expect(container.textContent).not.toMatch(/ (opened|closed)\b/);
    });

    it("closes a document tab with the Delete key (P105-S18)", async () => {
      listChildFoldersMock.mockResolvedValue([]);
      listDocumentsInFolderMock.mockResolvedValue([document1]);
      listRenditionsMock.mockResolvedValue([]);

      const user = userEvent.setup();
      renderWorkspace();

      await user.click(await screen.findByText(/Rechnung.pdf/));
      const tab = screen.getByRole("tab", { name: "Rechnung.pdf" });
      tab.focus();
      await user.keyboard("{Delete}");

      expect(screen.queryByRole("tab", { name: "Rechnung.pdf" })).not.toBeInTheDocument();
    });

    it("resets the layout via the toolbar button without losing open documents", async () => {
      listChildFoldersMock.mockResolvedValue([]);
      listDocumentsInFolderMock.mockResolvedValue([document1]);
      listRenditionsMock.mockResolvedValue([]);

      const user = userEvent.setup();
      renderWorkspace();

      await user.click(await screen.findByText(/Rechnung.pdf/));
      expect(screen.getByRole("tab", { name: "Rechnung.pdf" })).toBeInTheDocument();

      await user.click(screen.getByText("Standardanordnung"));

      // The arrangement was rebuilt, but the open document is
      // retained - "Reset" only resets the layout, not the
      // open documents. The tab (rendered by dockview itself from its internal
      // model) is the most reliable DOM signal; additionally,
      // the persisted layout is checked directly, since jsdom (lacking a real
      // requestAnimationFrame/portal reconciliation) does not reliably track
      // the re-rendering of the preview panel content for a panel ID reused
      // WITHIN THE SAME tick ("doc:d1" already existed once before
      // the reset), even though dockview's own
      // model is demonstrably correct (see ADR 0057 "Open Points") -
      // this does not occur in a real browser (live verification).
      expect(screen.getByRole("tab", { name: "Rechnung.pdf" })).toBeInTheDocument();
      await waitFor(() => {
        const stored = window.localStorage.getItem("dms.workspace.dockLayout");
        expect(stored).not.toBeNull();
        expect(JSON.parse(stored ?? "{}").panels).toHaveProperty("doc:d1");
      });
    });

    it("persists the dockview layout to localStorage after a change", async () => {
      listChildFoldersMock.mockResolvedValue([]);
      listDocumentsInFolderMock.mockResolvedValue([document1]);
      listRenditionsMock.mockResolvedValue([]);

      const user = userEvent.setup();
      renderWorkspace();

      await user.click(await screen.findByText(/Rechnung.pdf/));

      await waitFor(() => {
        const stored = window.localStorage.getItem("dms.workspace.dockLayout");
        expect(stored).not.toBeNull();
        expect(JSON.parse(stored ?? "{}")).toHaveProperty("grid");
      });
    });
  });

  it("shows an image document in full resolution via its raw bytes, not a thumbnail rendition (2.4, Nutzer-Feedback)", async () => {
    const imageDocument = { ...document1, id: "d5", title: "foto.jpg" };
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([imageDocument]);
    listDocumentVersionsMock.mockResolvedValue([
      {
        version_number: 1,
        filename: "foto.jpg",
        content_type: "image/jpeg",
        size_bytes: 123,
        checksum_sha256: "j",
        is_conflict: false,
        based_on_version_number: null,
        comment: null,
        created_by: "alice",
        created_at: "2026-01-01T00:00:00Z",
      },
    ]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["fake-jpeg"], { type: "image/jpeg" }));
    URL.createObjectURL = vi.fn(() => "blob:mock-url");
    URL.revokeObjectURL = vi.fn();

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/foto.jpg/));

    await waitFor(() =>
      expect(downloadDocumentVersionMock).toHaveBeenCalledWith("token-123", "d5", 1)
    );
    const previewPane = screen.getByLabelText("Vorschau: foto.jpg");
    const image = await within(previewPane).findByRole("img");
    expect(image).toHaveAttribute("src", "blob:mock-url");
    expect(downloadRenditionContentMock).not.toHaveBeenCalled();
  });

  it("renders OCR word spans with percentage-based positioning when a ready OCR result exists", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    listRenditionsMock.mockResolvedValue([
      {
        id: "d1:1:thumbnail",
        document_id: "d1",
        version_number: 1,
        rendition_type: "thumbnail",
        source_filename: "Rechnung.pdf",
        source_content_type: "application/pdf",
        target_filename: "Rechnung_thumbnail.png",
        target_content_type: "image/png",
        size_bytes: 123,
        status: "ready",
        error_message: null,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      },
    ]);
    downloadRenditionContentMock.mockResolvedValue(new Blob(["fake-png"], { type: "image/png" }));
    listOcrResultsMock.mockResolvedValue([
      {
        id: "d1:1",
        document_id: "d1",
        version_number: 1,
        status: "ready",
        engine: "tesseract",
        average_confidence: 100.0,
        full_text: "Hallo",
        pages: [
          {
            page_number: 1,
            width: 200,
            height: 100,
            words: [{ text: "Hallo", left: 20, top: 10, width: 40, height: 20, confidence: 95 }],
          },
        ],
        error_message: null,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      },
    ]);
    downloadOcrPageImageMock.mockRejectedValue(new Error("409"));
    URL.createObjectURL = vi.fn(() => "blob:mock-url");
    URL.revokeObjectURL = vi.fn();

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/Rechnung.pdf/));

    const previewPane = screen.getByLabelText("Vorschau: Rechnung.pdf");
    const word = await within(previewPane).findByText("Hallo");
    expect(word).toHaveClass("ocr-word");
    expect(word).toHaveStyle({ left: "10%", top: "10%", width: "20%", height: "20%" });
  });

  it("does not render an OCR overlay when no ready OCR result exists", async () => {
    const imageDocument = { ...document1, id: "d5", title: "foto.jpg" };
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([imageDocument]);
    listDocumentVersionsMock.mockResolvedValue([
      {
        version_number: 1,
        filename: "foto.jpg",
        content_type: "image/jpeg",
        size_bytes: 123,
        checksum_sha256: "j",
        is_conflict: false,
        based_on_version_number: null,
        comment: null,
        created_by: "alice",
        created_at: "2026-01-01T00:00:00Z",
      },
    ]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["fake-jpeg"], { type: "image/jpeg" }));
    URL.createObjectURL = vi.fn(() => "blob:mock-url");
    URL.revokeObjectURL = vi.fn();

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/foto.jpg/));

    const previewPane = screen.getByLabelText("Vorschau: foto.jpg");
    await within(previewPane).findByRole("img");
    expect(previewPane.querySelectorAll(".ocr-word")).toHaveLength(0);
  });

  it("shows a substitute_text rendition as a text preview (DOCX/PPTX/ODS)", async () => {
    const docxDocument = { ...document1, id: "d4", title: "vertrag.docx" };
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([docxDocument]);
    listDocumentVersionsMock.mockResolvedValue([
      {
        version_number: 1,
        filename: "vertrag.docx",
        content_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        size_bytes: 5,
        checksum_sha256: "d",
        is_conflict: false,
        based_on_version_number: null,
        comment: null,
        created_by: "alice",
        created_at: "2026-01-01T00:00:00Z",
      },
    ]);
    listRenditionsMock.mockResolvedValue([
      {
        id: "d4:1:substitute",
        document_id: "d4",
        version_number: 1,
        rendition_type: "substitute_text",
        source_filename: "vertrag.docx",
        source_content_type:
          "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        target_filename: "vertrag.txt",
        target_content_type: "text/plain; charset=utf-8",
        size_bytes: 20,
        status: "ready",
        error_message: null,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      },
    ]);
    downloadRenditionContentMock.mockResolvedValue(
      new Blob(["Vertragsinhalt als Text"], { type: "text/plain" })
    );

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/vertrag.docx/));

    const previewPane = screen.getByLabelText("Vorschau: vertrag.docx");
    expect(await within(previewPane).findByText("Vertragsinhalt als Text")).toBeInTheDocument();
    expect(downloadRenditionContentMock).toHaveBeenCalledWith("token-123", "d4:1:substitute");
    expect(listOcrResultsMock).not.toHaveBeenCalled();
  });

  it("lets a multi-page PDF's page be switched, reloading only the page image", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    listRenditionsMock.mockResolvedValue([]);
    listOcrResultsMock.mockResolvedValue([
      {
        id: "d1:1",
        document_id: "d1",
        version_number: 1,
        status: "ready",
        engine: "tesseract",
        average_confidence: 100.0,
        full_text: "Seite 1 Seite 2",
        pages: [
          { page_number: 1, width: 200, height: 100, words: [] },
          { page_number: 2, width: 200, height: 100, words: [] },
        ],
        error_message: null,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      },
    ]);
    downloadOcrPageImageMock.mockResolvedValue(new Blob(["fake-png"], { type: "image/png" }));
    URL.createObjectURL = vi.fn(() => "blob:mock-url");
    URL.revokeObjectURL = vi.fn();

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/Rechnung.pdf/));

    const previewPane = screen.getByLabelText("Vorschau: Rechnung.pdf");
    await within(previewPane).findByRole("img");
    await waitFor(() =>
      expect(downloadOcrPageImageMock).toHaveBeenCalledWith("token-123", "d1:1", 1)
    );

    await user.selectOptions(within(previewPane).getByLabelText("Seite auswählen"), "2");

    await waitFor(() =>
      expect(downloadOcrPageImageMock).toHaveBeenCalledWith("token-123", "d1:1", 2)
    );
    // A page change only reloads the page image, not renditions/OCR results again.
    expect(listRenditionsMock).toHaveBeenCalledTimes(1);
    expect(listOcrResultsMock).toHaveBeenCalledTimes(1);
  });

  it("lets the user pick an older version and reloads renditions/OCR for it", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    listDocumentVersionsMock.mockResolvedValue([
      {
        version_number: 1,
        filename: "Rechnung.pdf",
        content_type: "application/pdf",
        size_bytes: 1,
        checksum_sha256: "x",
        is_conflict: false,
        based_on_version_number: null,
        comment: null,
        created_by: "alice",
        created_at: "2026-01-01T00:00:00Z",
      },
      {
        version_number: 2,
        filename: "Rechnung-v2.pdf",
        content_type: "application/pdf",
        size_bytes: 2,
        checksum_sha256: "y",
        is_conflict: false,
        based_on_version_number: 1,
        comment: null,
        created_by: "alice",
        created_at: "2026-01-02T00:00:00Z",
      },
    ]);

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/Rechnung.pdf/));
    await waitFor(() => expect(listRenditionsMock).toHaveBeenCalledWith("token-123", "d1", 1));

    await user.selectOptions(screen.getByLabelText("Version auswählen"), "2");

    await waitFor(() => expect(listRenditionsMock).toHaveBeenCalledWith("token-123", "d1", 2));
    expect(listOcrResultsMock).toHaveBeenCalledWith("token-123", "d1", 2);
  });

  it("downloads the selected version's content, not just the current version", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    listDocumentVersionsMock.mockResolvedValue([
      {
        version_number: 1,
        filename: "Rechnung.pdf",
        content_type: "application/pdf",
        size_bytes: 1,
        checksum_sha256: "x",
        is_conflict: false,
        based_on_version_number: null,
        comment: null,
        created_by: "alice",
        created_at: "2026-01-01T00:00:00Z",
      },
      {
        version_number: 2,
        filename: "Rechnung-v2.pdf",
        content_type: "application/pdf",
        size_bytes: 2,
        checksum_sha256: "y",
        is_conflict: false,
        based_on_version_number: 1,
        comment: null,
        created_by: "alice",
        created_at: "2026-01-02T00:00:00Z",
      },
    ]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["content"]));

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/Rechnung.pdf/));
    await waitFor(() => expect(listRenditionsMock).toHaveBeenCalledWith("token-123", "d1", 1));
    await user.selectOptions(screen.getByLabelText("Version auswählen"), "2");
    await waitFor(() => expect(listRenditionsMock).toHaveBeenCalledWith("token-123", "d1", 2));

    const previewPane = screen.getByLabelText("Vorschau: Rechnung.pdf");
    await user.click(within(previewPane).getByText("Herunterladen"));

    await waitFor(() =>
      expect(downloadDocumentVersionMock).toHaveBeenCalledWith("token-123", "d1", 2)
    );
  });

  it("creates a new folder and reloads the listing", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    createFolderMock.mockResolvedValue({});

    const user = userEvent.setup();
    renderWorkspace();

    await waitFor(() => expect(listChildFoldersMock).toHaveBeenCalledTimes(1));

    await user.click(screen.getByText("Neuer Ordner"));
    await user.type(screen.getByPlaceholderText("Ordnername"), "Neuer Bereich");
    await user.click(screen.getByText("Anlegen"));

    await waitFor(() =>
      expect(createFolderMock).toHaveBeenCalledWith("token-123", {
        name: "Neuer Bereich",
        parentId: "root",
      })
    );
    await waitFor(() => expect(listChildFoldersMock).toHaveBeenCalledTimes(2));
  });

  it("lets a folder class be chosen when creating a folder", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    createFolderMock.mockResolvedValue({});
    listObjectTypesMock.mockImplementation(async (_token: string, appliesTo?: string) => {
      if (appliesTo === "folder") {
        return [{ id: 5, name: "Projektordner", applies_to: "folder", attributes: [], icon: null }];
      }
      return [];
    });

    const user = userEvent.setup();
    renderWorkspace();

    await waitFor(() => expect(listChildFoldersMock).toHaveBeenCalledTimes(1));

    await user.click(screen.getByText("Neuer Ordner"));
    await user.type(screen.getByPlaceholderText("Ordnername"), "Projekt A");
    await user.selectOptions(screen.getByLabelText("Ordnerklasse"), "5");
    await user.click(screen.getByText("Anlegen"));

    await waitFor(() =>
      expect(createFolderMock).toHaveBeenCalledWith("token-123", {
        name: "Projekt A",
        parentId: "root",
        objectTypeId: 5,
      })
    );
  });

  it("asks for the Aktenplan unit a folder class requires (P109-S6)", async () => {
    listChildFoldersMock.mockResolvedValue([
      { id: "f9", name: "Musterakte", parent_id: "root", object_type_id: 6, attributes: {},
        kennzeichen: "01.2-2026/001" },
    ]); // prettier-ignore
    listDocumentsInFolderMock.mockResolvedValue([]);
    createFolderMock.mockResolvedValue({});
    listObjectTypesMock.mockImplementation(async (_token: string, appliesTo?: string) =>
      appliesTo === "folder"
        ? [{ id: 6, name: "Sachakte", applies_to: "folder", attributes: [], icon: null,
             requires_aktenplan_unit: true }] // prettier-ignore
        : []
    );
    listReleasedAktenplanUnitsMock.mockResolvedValue([
      { unit_id: "g", parent_unit_id: null, kennzeichen: "01", title: "Organisation",
        aussonderungsart: null, retention_years: null, stillgelegt: false, leaf: false },
      { unit_id: "u", parent_unit_id: "g", kennzeichen: "01.2", title: "Personal",
        aussonderungsart: "A", retention_years: 10, stillgelegt: false, leaf: true },
      { unit_id: "x", parent_unit_id: "g", kennzeichen: "01.9", title: "Alt",
        aussonderungsart: null, retention_years: null, stillgelegt: true, leaf: true },
    ]); // prettier-ignore

    const user = userEvent.setup();
    renderWorkspace();
    expect(await screen.findByText("01.2-2026/001")).toBeInTheDocument();
    await user.click(screen.getByText("Neuer Ordner"));
    await user.type(screen.getByPlaceholderText("Ordnername"), "Personalakte Muster");
    await user.selectOptions(screen.getByLabelText("Ordnerklasse"), "6");
    const unit = await screen.findByLabelText("Aktenplaneinheit");
    expect(unit).toBeRequired();
    // Only leaf units that aren't stillgelegt.
    expect(
      within(unit)
        .getAllByRole("option")
        .map((o) => o.textContent)
    ).toEqual(["Aktenplaneinheit wählen …", "01.2 Personal"]);
    await user.selectOptions(unit, "u");
    await user.click(screen.getByText("Anlegen"));
    await waitFor(() =>
      expect(createFolderMock).toHaveBeenCalledWith("token-123", {
        name: "Personalakte Muster",
        parentId: "root",
        objectTypeId: 6,
        aktenplanUnitId: "u",
      })
    );
  });

  it("moves a folder to the trash after confirmation via the context menu (5.2, seit P7-S1c)", async () => {
    listChildFoldersMock.mockResolvedValue([
      { id: "f1", name: "Alt", parent_id: "root", object_type_id: null, attributes: {} },
    ]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    trashFolderMock.mockResolvedValue({
      status: "trashed",
      folder: { id: "f1", name: "Alt", parent_id: "root", object_type_id: null, attributes: {} },
      approval_request_id: null,
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);

    const user = userEvent.setup();
    renderWorkspace();

    const folderNameButton = await screen.findByText(/Alt/);
    fireEvent.contextMenu(folderNameButton.closest("li")!);
    await user.click(await screen.findByText("Alt löschen"));

    await waitFor(() => expect(trashFolderMock).toHaveBeenCalledWith("token-123", "f1"));
  });

  it("starts a folder export via the context menu and shows an in-progress message (Phase 28, ADR 0107)", async () => {
    listChildFoldersMock.mockResolvedValue([
      { id: "f1", name: "Alt", parent_id: "root", object_type_id: null, attributes: {} },
    ]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    exportFolderMock.mockResolvedValue({
      id: "job-1",
      folder_id: "f1",
      history_position: "after",
      status: "pending",
      error_message: null,
      attempts: 0,
      next_retry_at: null,
      created_by: "alice",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    });

    const user = userEvent.setup();
    renderWorkspace();

    const folderNameButton = await screen.findByText(/Alt/);
    fireEvent.contextMenu(folderNameButton.closest("li")!);
    await user.click(await screen.findByText('"Alt" exportieren'));

    await waitFor(() =>
      expect(exportFolderMock).toHaveBeenCalledWith("token-123", "f1", undefined, "none")
    );
    expect(await screen.findByText('Ordner "Alt" wird exportiert...')).toBeInTheDocument();
  });

  it("downloads the combined PDF once a folder-export job completes (Phase 28, ADR 0107)", async () => {
    listChildFoldersMock.mockResolvedValue([
      { id: "f1", name: "Alt", parent_id: "root", object_type_id: null, attributes: {} },
    ]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    const pendingJob = {
      id: "job-1",
      folder_id: "f1",
      history_position: "after",
      status: "pending",
      error_message: null,
      attempts: 0,
      next_retry_at: null,
      created_by: "alice",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    };
    exportFolderMock.mockResolvedValue(pendingJob);
    getFolderExportMock.mockResolvedValue({ ...pendingJob, status: "completed" });
    downloadFolderExportContentMock.mockResolvedValue(
      new Blob(["%PDF-1.4"], { type: "application/pdf" })
    );
    URL.createObjectURL = vi.fn(() => "blob:mock-url");
    URL.revokeObjectURL = vi.fn();

    const user = userEvent.setup();
    renderWorkspace();

    const folderNameButton = await screen.findByText(/Alt/);
    fireEvent.contextMenu(folderNameButton.closest("li")!);
    await user.click(await screen.findByText('"Alt" exportieren'));
    await waitFor(() => expect(exportFolderMock).toHaveBeenCalled());

    await waitFor(() => expect(getFolderExportMock).toHaveBeenCalledWith("token-123", "job-1"), {
      timeout: 5000,
      interval: 200,
    });
    await waitFor(() =>
      expect(downloadFolderExportContentMock).toHaveBeenCalledWith("token-123", "job-1")
    );
  });

  it("opens a document directly via a ?document= deep link (Phase 29, ADR 0109)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    getDocumentMock.mockResolvedValue({
      id: "d-linked",
      title: "Linked.pdf",
      folder_id: "root",
      object_type_id: null,
      attributes: {},
      current_version_number: 1,
      deleted_at: null,
      deleted_by: null,
      created_by: "alice",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    });
    listRenditionsMock.mockResolvedValue([]);
    listOcrResultsMock.mockResolvedValue([]);
    listDocumentVersionsMock.mockResolvedValue([
      {
        version_number: 1,
        content_type: "application/pdf",
        is_conflict: false,
        comment: null,
        created_by: "alice",
        created_at: "2026-01-01T00:00:00Z",
      },
    ]);
    downloadDocumentVersionMock.mockResolvedValue(
      new Blob(["%PDF-1.4"], { type: "application/pdf" })
    );
    window.history.pushState({}, "", "/?document=d-linked");

    renderWorkspace();

    await waitFor(() => expect(getDocumentMock).toHaveBeenCalledWith("token-123", "d-linked"));
    expect(await screen.findByLabelText("Vorschau: Linked.pdf")).toBeInTheDocument();
  });

  it("opens a case directly via a ?case= deep link (P90-S2, reminder mails)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    window.history.pushState({}, "", "/?case=c-linked");

    renderWorkspace();

    // The case view is active (its title) and the case detail is requested.
    expect(
      await screen.findByRole("heading", { level: 1, name: "Umlaufmappen" })
    ).toBeInTheDocument();
    await waitFor(() => expect(caseApi.getCase).toHaveBeenCalledWith("token-123", "c-linked"));
  });

  it("opens a folder directly via a ?folder= deep link and rebuilds the breadcrumb (Phase 29, ADR 0109)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    getFolderMock.mockImplementation(async (_token: string, folderId: string) => {
      if (folderId === "b") {
        return { id: "b", name: "B", parent_id: "a", object_type_id: null, attributes: {} };
      }
      if (folderId === "a") {
        return { id: "a", name: "A", parent_id: "root", object_type_id: null, attributes: {} };
      }
      throw new Error(`unexpected folder id ${folderId}`);
    });
    window.history.pushState({}, "", "/?folder=b");

    renderWorkspace();

    const breadcrumbs = await screen.findByLabelText("Ordnerpfad");
    await waitFor(() => expect(within(breadcrumbs).getByText("B")).toBeInTheDocument());
    expect(within(breadcrumbs).getByText("A")).toBeInTheDocument();
  });

  it("shows a visible error for a ?document= deep link without access (Phase 29, ADR 0109)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    getDocumentMock.mockRejectedValue(new ApiError(403, "Kein Leserecht auf dieses Dokument"));
    window.history.pushState({}, "", "/?document=d-forbidden");

    renderWorkspace();

    expect(await screen.findByText("Kein Leserecht auf dieses Dokument")).toBeInTheDocument();
  });

  it("shows a pending-approval message instead of deleting when folder.delete requires approval (5.2, seit P7-S1c)", async () => {
    listChildFoldersMock.mockResolvedValue([
      { id: "f1", name: "Alt", parent_id: "root", object_type_id: null, attributes: {} },
    ]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    getApprovalConfigMock.mockImplementation(async (_token: string, actionType: string) => ({
      action_type: actionType,
      requires_approval: actionType === "folder.delete",
      required_permission: null,
      updated_at: "2026-01-01T00:00:00Z",
    }));
    trashFolderMock.mockResolvedValue({
      status: "pending_approval",
      folder: null,
      approval_request_id: "req-1",
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);

    const user = userEvent.setup();
    renderWorkspace();

    const folderNameButton = await screen.findByText(/Alt/);
    fireEvent.contextMenu(folderNameButton.closest("li")!);
    await user.click(await screen.findByText('Löschung für "Alt" beantragen'));

    expect(
      await screen.findByText(
        "Löschantrag gestellt - wartet auf Genehmigung durch eine zweite Person."
      )
    ).toBeInTheDocument();
  });

  it("shows delete capability for documents via the context menu (5.2, seit P7-S1c)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    trashDocumentMock.mockResolvedValue({
      status: "trashed",
      document: { ...document1, deleted_at: "2026-01-05T00:00:00Z" },
      approval_request_id: null,
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);

    const user = userEvent.setup();
    renderWorkspace();

    const documentButton = await screen.findByText(/Rechnung.pdf/);
    fireEvent.contextMenu(documentButton.closest("li")!);
    await user.click(await screen.findByText('"Rechnung.pdf" löschen'));

    await waitFor(() => expect(trashDocumentMock).toHaveBeenCalledWith("token-123", "d1"));
  });

  it("adds a document to favorites via the context menu, showing the favorite marker (seit P7-S1d)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    listFavoritesMock.mockResolvedValueOnce([]).mockResolvedValueOnce([
      {
        id: "fav-1",
        user_id: "alice",
        object_type: "document",
        object_id: "d1",
        created_at: "2026-01-01T00:00:00Z",
      },
    ]);
    addFavoriteMock.mockResolvedValue({});

    const user = userEvent.setup();
    renderWorkspace();

    const documentButton = await screen.findByText(/Rechnung.pdf/);
    fireEvent.contextMenu(documentButton.closest("li")!);
    await user.click(await screen.findByText('"Rechnung.pdf" zu Favoriten hinzufügen'));

    await waitFor(() =>
      expect(addFavoriteMock).toHaveBeenCalledWith("token-123", {
        user_id: "alice",
        object_type: "document",
        object_id: "d1",
      })
    );
    await waitFor(() => {
      const button = screen.getByText(/Rechnung\.pdf/).closest("button");
      expect(
        within(button as HTMLElement).getByRole("img", { name: "Favorit" })
      ).toBeInTheDocument();
    });
  });

  it("watches and unwatches a document from the context menu (P90-S4)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    listFavoritesMock.mockResolvedValue([]);
    watchApi.listWatches.mockReset();
    watchApi.listWatches
      .mockResolvedValueOnce([])
      .mockResolvedValue([
        {
          id: "w-1",
          user_id: "alice",
          object_type: "document",
          object_id: "d1",
          created_at: "2026-01-01T00:00:00Z",
        },
      ]);
    watchApi.addWatch.mockClear();
    watchApi.removeWatch.mockClear();

    const user = userEvent.setup();
    renderWorkspace();
    const documentButton = await screen.findByText(/Rechnung.pdf/);
    fireEvent.contextMenu(documentButton.closest("li")!);
    await user.click(await screen.findByText('"Rechnung.pdf" beobachten'));
    await waitFor(() =>
      expect(watchApi.addWatch).toHaveBeenCalledWith("token-123", {
        user_id: "alice",
        object_type: "document",
        object_id: "d1",
      })
    );

    fireEvent.contextMenu(screen.getByText(/Rechnung.pdf/).closest("li")!);
    await user.click(await screen.findByText('"Rechnung.pdf" nicht mehr beobachten'));
    await waitFor(() => expect(watchApi.removeWatch).toHaveBeenCalled());
  });

  it("opens a favorited folder from the Favoriten view and rebuilds the breadcrumb (seit P7-S1d)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    listFavoritesMock.mockResolvedValue([
      {
        id: "fav-1",
        user_id: "alice",
        object_type: "folder",
        object_id: "b",
        created_at: "2026-01-01T00:00:00Z",
      },
    ]);
    getFolderMock.mockImplementation(async (_token: string, folderId: string) => {
      if (folderId === "b") {
        return { id: "b", name: "B", parent_id: "a", object_type_id: null, attributes: {} };
      }
      if (folderId === "a") {
        return { id: "a", name: "A", parent_id: "root", object_type_id: null, attributes: {} };
      }
      throw new Error(`unexpected folder id ${folderId}`);
    });

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(screen.getByTitle("Favoriten"));
    // Since P16-S1, the (hidden) Explorer including its
    // "Baum" toggle always stays mounted (see above) - an unscoped
    // `/B/` would match it as well. Scope to the favorites pane.
    const favoritesPane = screen.getByLabelText("Favoriten");
    // Exact entry text: since P90-S4 the pane also has a "Beobachtet" section.
    await user.click(await within(favoritesPane).findByText("Ordner B"));
    await user.click(screen.getByText("Öffnen"));

    const breadcrumbs = await screen.findByLabelText("Ordnerpfad");
    expect(within(breadcrumbs).getByText("Start")).toBeInTheDocument();
    expect(within(breadcrumbs).getByText("A")).toBeInTheDocument();
    expect(within(breadcrumbs).getByText("B")).toBeInTheDocument();
  });

  it("shows the trash toggle and restores a deleted document (5.2, seit P7-S1)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    const deletedDoc = {
      ...document1,
      id: "d-trash",
      title: "Altvertrag.pdf",
      deleted_at: "2026-01-05T00:00:00Z",
    };
    listDeletedDocumentsMock.mockResolvedValue([deletedDoc]);
    restoreDocumentMock.mockResolvedValue({ ...deletedDoc, deleted_at: null });

    const user = userEvent.setup();
    renderWorkspace();

    await waitFor(() => expect(listChildFoldersMock).toHaveBeenCalledTimes(1));
    expect(listDeletedDocumentsMock).not.toHaveBeenCalled();

    await user.click(screen.getByText("Papierkorb anzeigen"));

    await waitFor(() => expect(listDeletedDocumentsMock).toHaveBeenCalledWith("token-123", "root"));
    expect(await screen.findByText(/Altvertrag.pdf/)).toBeInTheDocument();

    await user.click(screen.getByText("Wiederherstellen"));

    await waitFor(() => expect(restoreDocumentMock).toHaveBeenCalledWith("token-123", "d-trash"));
  });

  it("shows deleted folders in the trash and restores them (5.2, seit P7-S1b)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    const deletedFolder: Folder = {
      id: "f-trash",
      name: "Alte Akte",
      parent_id: "root",
      object_type_id: null,
      attributes: {},
      deleted_at: "2026-01-05T00:00:00Z",
      deleted_by: "alice",
      retention_until: null,
      full_deletion: false,
      pending_deletion_reason: null,
    };
    listDeletedFoldersMock.mockResolvedValue([deletedFolder]);
    restoreFolderMock.mockResolvedValue({ ...deletedFolder, deleted_at: null });

    const user = userEvent.setup();
    renderWorkspace();
    await waitFor(() => expect(listChildFoldersMock).toHaveBeenCalledTimes(1));

    await user.click(screen.getByText("Papierkorb anzeigen"));

    await waitFor(() => expect(listDeletedFoldersMock).toHaveBeenCalledWith("token-123", "root"));
    expect(await screen.findByText(/Alte Akte/)).toBeInTheDocument();

    await user.click(screen.getByText("Wiederherstellen"));

    await waitFor(() => expect(restoreFolderMock).toHaveBeenCalledWith("token-123", "f-trash"));
  });

  it("opens the folder retention modal and saves a retention date (5.2, seit P7-S1b)", async () => {
    listChildFoldersMock.mockResolvedValue([
      {
        id: "f1",
        name: "Alt",
        parent_id: "root",
        object_type_id: null,
        attributes: {},
        deleted_at: null,
        retention_until: null,
        full_deletion: false,
        pending_deletion_reason: null,
      },
    ]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    putFolderRetentionMock.mockResolvedValue({});
    // RBAC (Post-Roadmap Phase 38 Session 3): the modal's "Save" button is
    // only active for principals with `admin.retention`.
    authState.permissions = ["admin.retention"];

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByLabelText("Aufbewahrung für Alt"));
    await waitFor(() =>
      expect(listFolderLegalHoldsMock).toHaveBeenCalledWith("token-123", "f1", true)
    );

    fireEvent.change(screen.getByLabelText("Aufbewahren bis"), {
      target: { value: "2026-12-31" },
    });
    fireEvent.click(screen.getByText("Speichern"));

    await waitFor(() =>
      expect(putFolderRetentionMock).toHaveBeenCalledWith("token-123", "f1", {
        retentionUntil: new Date("2026-12-31").toISOString(),
        fullDeletion: false,
        reason: null,
      })
    );
  });

  it("saves edited metadata and updates the open tab's title", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    updateDocumentMetadataMock.mockResolvedValue({ ...document1, title: "Rechnung-2026.pdf" });

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/Rechnung.pdf/));

    const metadataPanel = getPaneSectionByLabel("Metadaten");
    // dockview behaves like a real editor: a panel group must first be
    // focused/activated ("click into it") before elements within it
    // become interactively focusable - without this click, userEvent
    // rejects `.clear()`/`.type()` with "could not be focused".
    await user.click(metadataPanel);
    const titleInput = within(metadataPanel).getByLabelText("Titel");
    await user.clear(titleInput);
    await user.type(titleInput, "Rechnung-2026.pdf");
    fireEvent.submit(
      within(metadataPanel).getByRole("form", { name: "Dokumentmetadaten bearbeiten" })
    );

    await waitFor(() =>
      expect(updateDocumentMetadataMock).toHaveBeenCalledWith("token-123", "d1", {
        title: "Rechnung-2026.pdf",
        attributes: {},
      })
    );
    // Also confirms that `DockableDocumentArea.handleMetadataSaved`
    // updates the dockview tab title via `panel.api.setTitle()`, see
    // there.
    await waitFor(() =>
      expect(screen.getByRole("tab", { name: "Rechnung-2026.pdf" })).toBeInTheDocument()
    );
  });

  it("reloads the document list after a successful upload", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    uploadDocumentMock.mockResolvedValue({});

    const user = userEvent.setup();
    renderWorkspace();

    await waitFor(() => expect(listDocumentsInFolderMock).toHaveBeenCalledTimes(1));
    await user.click(screen.getByText("Hochladen"));

    const file = new File(["hello"], "hello.txt", { type: "text/plain" });
    const fileInput = screen.getByLabelText("Datei");
    await user.upload(fileInput, file);
    fireEvent.submit(screen.getByRole("form", { name: "Dokument hochladen" }));

    await waitFor(() => expect(uploadDocumentMock).toHaveBeenCalled());
    await waitFor(() => expect(listDocumentsInFolderMock).toHaveBeenCalledTimes(2));
  });

  it("uploads a detached signature file right after its document (P92-S4)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    uploadDocumentMock
      .mockResolvedValueOnce({ id: "doc-new", current_version_number: 1 })
      .mockResolvedValueOnce({ id: "sig-new", current_version_number: 1 });

    const user = userEvent.setup();
    renderWorkspace();

    await waitFor(() => expect(listDocumentsInFolderMock).toHaveBeenCalledTimes(1));
    await user.click(screen.getByText("Hochladen"));
    await user.upload(screen.getByLabelText("Datei"), new File(["x"], "bescheid.txt"));
    await user.click(screen.getByRole("button", { name: /Abgesetzte Signatur/ }));
    await user.upload(
      screen.getByLabelText("Abgesetzte Signatur (.p7s)"),
      new File(["sig"], "bescheid.txt.p7s")
    );
    fireEvent.submit(screen.getByRole("form", { name: "Dokument hochladen" }));

    await waitFor(() => expect(uploadDocumentMock).toHaveBeenCalledTimes(2));
    expect(uploadDocumentMock.mock.calls[1][1]).toMatchObject({
      title: "bescheid.txt.p7s",
      signs: { documentId: "doc-new", versionNumber: 1 },
    });
  });

  it("uploads as a draft when the draft checkbox is checked (post-roadmap phase 31 session 2)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    uploadDocumentMock.mockResolvedValue({});

    const user = userEvent.setup();
    renderWorkspace();

    await waitFor(() => expect(listDocumentsInFolderMock).toHaveBeenCalledTimes(1));
    await user.click(screen.getByText("Hochladen"));

    const file = new File(["hello"], "entwurf.txt", { type: "text/plain" });
    await user.upload(screen.getByLabelText("Datei"), file);
    await user.click(
      screen.getByText("Als Entwurf anlegen (Kennzeichen erst bei Registrierung vergeben)")
    );
    fireEvent.submit(screen.getByRole("form", { name: "Dokument hochladen" }));

    await waitFor(() =>
      expect(uploadDocumentMock).toHaveBeenCalledWith(
        "token-123",
        expect.objectContaining({ draft: true })
      )
    );
  });

  it("shows a draft badge and registers a still-unregistered document", async () => {
    const draftDocument = { ...document1, id: "d-draft", registered_at: null };
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([draftDocument]);
    registerDocumentMock.mockResolvedValue({
      ...draftDocument,
      registered_at: "2026-02-01T00:00:00Z",
    });

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/Rechnung.pdf/));

    const metadataPanel = getPaneSectionByLabel("Metadaten");
    expect(within(metadataPanel).getByText("Entwurf")).toBeInTheDocument();

    await user.click(metadataPanel);
    await user.click(within(metadataPanel).getByText("Registrieren"));

    await waitFor(() => expect(registerDocumentMock).toHaveBeenCalledWith("token-123", "d-draft"));
    await waitFor(() =>
      expect(within(metadataPanel).queryByText("Entwurf")).not.toBeInTheDocument()
    );
  });

  it("promotes a draft document to a target folder in one step (work tray, ADR 0118)", async () => {
    const draftDocument = { ...document1, id: "d-draft", registered_at: null };
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([draftDocument]);
    promoteDocumentMock.mockResolvedValue({
      ...draftDocument,
      registered_at: "2026-02-01T00:00:00Z",
      folder_id: "folder-target",
    });

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/Rechnung.pdf/));

    const metadataPanel = getPaneSectionByLabel("Metadaten");
    await user.click(metadataPanel);
    await user.type(
      within(metadataPanel).getByLabelText("Zielordner-ID (optional)"),
      "folder-target"
    );
    await user.click(within(metadataPanel).getByText("Aus Arbeitsvorrat übernehmen"));

    await waitFor(() =>
      expect(promoteDocumentMock).toHaveBeenCalledWith("token-123", "d-draft", {
        targetFolderId: "folder-target",
      })
    );
    await waitFor(() =>
      expect(within(metadataPanel).queryByText("Entwurf")).not.toBeInTheDocument()
    );
  });

  it("shows the classification level read-only without admin.classification", async () => {
    const classified = { ...document1, classification_level: "VS-NfD" };
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([classified]);

    const user = userEvent.setup();
    renderWorkspace();
    await user.click(await screen.findByText(/Rechnung.pdf/));

    const classificationPanel = getPaneSectionByLabel("Einstufung");
    expect(within(classificationPanel).getByText("VS-NfD")).toBeInTheDocument();
    expect(within(classificationPanel).queryByText("Anheben")).not.toBeInTheDocument();
    // Accessibility pass (post-roadmap phase 31 session 8): the value line
    // now has its own accessible name tying it back to "Einstufung",
    // instead of being bare, unlabeled text.
    expect(within(classificationPanel).getByLabelText("Einstufung: VS-NfD")).toBeInTheDocument();
  });

  it("raises the classification level for a principal with admin.classification", async () => {
    authState.permissions = ["admin.classification"];
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    setDocumentClassificationLevelMock.mockResolvedValue({
      ...document1,
      classification_level: "VS-NfD",
    });

    const user = userEvent.setup();
    renderWorkspace();
    await user.click(await screen.findByText(/Rechnung.pdf/));

    const classificationPanel = getPaneSectionByLabel("Einstufung");
    expect(within(classificationPanel).getByText("Nicht eingestuft")).toBeInTheDocument();

    await user.click(classificationPanel);
    await user.click(within(classificationPanel).getByText("Anheben"));

    await waitFor(() =>
      expect(setDocumentClassificationLevelMock).toHaveBeenCalledWith("token-123", "d1", "VS-NfD")
    );
    await waitFor(() =>
      expect(within(classificationPanel).getByText("VS-NfD", { selector: "p" })).toBeInTheDocument()
    );
  });

  it("disables the raise button once the selected level equals the current one", async () => {
    authState.permissions = ["admin.classification"];
    const classified = { ...document1, classification_level: "VS-NfD" };
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([classified]);

    const user = userEvent.setup();
    renderWorkspace();
    await user.click(await screen.findByText(/Rechnung.pdf/));

    const classificationPanel = getPaneSectionByLabel("Einstufung");
    // The select defaults to the lowest still-raisable level, which for an
    // already-VS-NfD document is VS-NfD itself - a no-op raise.
    expect(within(classificationPanel).getByText("Anheben")).toBeDisabled();
  });

  it("draws a redaction region and submits it (P31-S4, ADR 0115)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    getRedactionPreviewPageCountMock.mockResolvedValue(1);
    getRedactionPreviewPageImageMock.mockResolvedValue(
      new Blob(["fake-png"], { type: "image/png" })
    );
    redactDocumentMock.mockResolvedValue({
      ...document1,
      id: "d-redacted",
      derivation_type: "redaction",
    });

    const user = userEvent.setup();
    renderWorkspace();
    await waitFor(() => expect(listDocumentsInFolderMock).toHaveBeenCalledTimes(1));
    await user.click(await screen.findByText(/Rechnung.pdf/));

    await user.click(screen.getByRole("button", { name: /Weitere Aktionen/ }));
    await user.click(screen.getByRole("menuitem", { name: /^Schwärzen/ }));
    await screen.findByAltText("Seite 1");
    await waitFor(() =>
      expect(getRedactionPreviewPageCountMock).toHaveBeenCalledWith("token-123", "d1")
    );

    const canvas = document.querySelector(".redaction-page-canvas");
    expect(canvas).not.toBeNull();
    const rectSpy = vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({
      x: 0,
      y: 0,
      width: 200,
      height: 200,
      top: 0,
      left: 0,
      right: 200,
      bottom: 200,
      toJSON: () => {},
    } as DOMRect);
    try {
      fireEvent.mouseDown(canvas as Element, { clientX: 20, clientY: 20 });
      fireEvent.mouseMove(canvas as Element, { clientX: 100, clientY: 100 });
      fireEvent.mouseUp(canvas as Element);
    } finally {
      rectSpy.mockRestore();
    }

    await user.click(screen.getByText("Schwärzung anwenden"));

    await waitFor(() =>
      expect(redactDocumentMock).toHaveBeenCalledWith("token-123", "d1", [
        { page_number: 1, x: 0.1, y: 0.1, width: 0.4, height: 0.4 },
      ])
    );
    await waitFor(() => expect(listDocumentsInFolderMock).toHaveBeenCalledTimes(2));
  });

  it("shows derived documents (redacted copies) in the metadata panel", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);
    listDerivedDocumentsMock.mockResolvedValue([
      {
        ...document1,
        id: "d-redacted",
        title: "Rechnung.pdf (geschwärzt)",
        derivation_type: "redaction",
      },
    ]);

    const user = userEvent.setup();
    renderWorkspace();
    await user.click(await screen.findByText(/Rechnung.pdf/));

    const metadataPanel = getPaneSectionByLabel("Metadaten");
    expect(await within(metadataPanel).findByText("Rechnung.pdf (geschwärzt)")).toBeInTheDocument();
    expect(within(metadataPanel).getByText("Schwärzung")).toBeInTheDocument();
    // Accessibility pass (post-roadmap phase 31 session 8): its own badge
    // class/icon now, deliberately not a reuse of the classification
    // badge's red "sensitive content" tone (a redacted copy has content
    // REMOVED, not classified) - see globals.css `.badge.redacted`.
    expect(
      within(metadataPanel).getByLabelText("Schwärzung", { selector: "span.badge" })
    ).toBeInTheDocument();
  });

  it("accepts a dropped file via drag-and-drop in the upload modal", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    uploadDocumentMock.mockResolvedValue({});

    const user = userEvent.setup();
    renderWorkspace();

    await waitFor(() => expect(listDocumentsInFolderMock).toHaveBeenCalledTimes(1));
    await user.click(screen.getByText("Hochladen"));

    const dialog = screen.getByRole("dialog", { name: "Dokument hochladen" });
    const file = new File(["hello"], "gedroppt.txt", { type: "text/plain" });
    fireEvent.drop(dialog, { dataTransfer: { files: [file] } });

    expect(await screen.findByText("gedroppt.txt")).toBeInTheDocument();

    fireEvent.submit(screen.getByRole("form", { name: "Dokument hochladen" }));

    await waitFor(() => expect(uploadDocumentMock).toHaveBeenCalled());
  });

  it("closes the upload modal via the cancel button without uploading", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);

    const user = userEvent.setup();
    renderWorkspace();

    await waitFor(() => expect(listDocumentsInFolderMock).toHaveBeenCalledTimes(1));
    await user.click(screen.getByText("Hochladen"));
    expect(screen.getByRole("dialog", { name: "Dokument hochladen" })).toBeInTheDocument();

    await user.click(screen.getByText("Abbrechen"));

    expect(screen.queryByRole("dialog", { name: "Dokument hochladen" })).not.toBeInTheDocument();
    expect(uploadDocumentMock).not.toHaveBeenCalled();
  });

  it("renders a client-side text preview for text/plain documents instead of an image rendition", async () => {
    const textDocument = { ...document1, id: "d3", title: "notiz.txt" };
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([textDocument]);
    listDocumentVersionsMock.mockResolvedValue([
      {
        version_number: 1,
        filename: "notiz.txt",
        content_type: "text/plain",
        size_bytes: 11,
        checksum_sha256: "z",
        is_conflict: false,
        based_on_version_number: null,
        comment: null,
        created_by: "alice",
        created_at: "2026-01-01T00:00:00Z",
      },
    ]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["Hallo Welt"], { type: "text/plain" }));

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/notiz.txt/));

    const previewPane = screen.getByLabelText("Vorschau: notiz.txt");
    expect(await within(previewPane).findByText("Hallo Welt")).toBeInTheDocument();
    expect(listRenditionsMock).not.toHaveBeenCalled();
    expect(listOcrResultsMock).not.toHaveBeenCalled();
  });

  it("has a skip link, landmarks, a page title per view and announces view changes (P105-S19)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);

    const user = userEvent.setup();
    renderWorkspace();
    await screen.findByText(/Rechnung.pdf/);

    const skip = screen.getByRole("link", { name: "Zum Inhalt springen" });
    expect(skip).toHaveAttribute("href", "#main");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main");
    expect(screen.getByRole("banner")).toContainElement(screen.getByRole("heading", { level: 1 }));
    expect(document.title).toBe("Dokumente – OG Doc");

    await user.click(screen.getByTitle("Suche"));
    expect(document.title).toBe("Suche – OG Doc");
    expect(screen.getByText("Ansicht: Suche")).toHaveAttribute("role", "status");
  });

  it("switches to the search view via the icon rail and back to documents", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([document1]);

    const user = userEvent.setup();
    renderWorkspace();

    await screen.findByText(/Rechnung.pdf/);
    expect(screen.queryByLabelText("Suche")).not.toBeInTheDocument();

    await user.click(screen.getByTitle("Suche"));
    expect(screen.getByLabelText("Suche")).toBeInTheDocument();
    // Since P16-S1, `DockableDocumentArea` (including Explorer) stays
    // mounted when switching to an IconRail special area - only hidden
    // via CSS (the dockview layout/open documents should survive a
    // special-area excursion, see there). "Neuer Ordner" therefore
    // stays in the DOM but is no longer visible.
    expect(screen.getByText("Neuer Ordner")).not.toBeVisible();

    await user.click(screen.getByTitle("Dokumente"));
    expect(screen.queryByLabelText("Suche")).not.toBeInTheDocument();
    expect(await screen.findByText(/Rechnung.pdf/)).toBeInTheDocument();
  });

  it("runs a search and opens a result as a document tab", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    searchDocumentsMock.mockResolvedValue({
      results: [
        {
          id: "d2",
          title: "Suchtreffer.pdf",
          folder_id: "root",
          object_type_id: null,
          attributes: {},
          current_version_number: 1,
          deleted_at: null,
          created_by: "alice",
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
          folder_name: "Start",
          rank: 0.5,
          snippet: "...gefundener Text...",
        },
      ],
      total_returned: 1,
      facet_counts: { folder: [], object_type: [] },
    });

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(screen.getByTitle("Suche"));
    expect(screen.getByText(/Näherungssuche/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Suchbegriff"), "Vertrag");
    await user.click(screen.getByText("Suchen"));

    await waitFor(() => expect(searchDocumentsMock).toHaveBeenCalled());
    expect(searchDocumentsMock.mock.calls[0][1].q).toBe("Vertrag");

    await user.click(await screen.findByText("Suchtreffer.pdf"));

    // Since P16-S1, opening a document (from any
    // special area, not just search) automatically switches to the
    // document view - previously, a document opened from search
    // remained open unnoticed in the background, since the preview was only
    // visible within the document view (see `DocumentWorkspace.
    // openDocumentTab`).
    expect(screen.queryByLabelText("Suche")).not.toBeInTheDocument();
    const previewPane = screen.getByLabelText("Vorschau: Suchtreffer.pdf");
    expect(within(previewPane).getByText("Suchtreffer.pdf")).toBeInTheDocument();
  });

  it("shows attribute filter controls for the selected object type", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    getSearchFacetsMock.mockResolvedValue({
      object_types: [
        {
          id: 1,
          name: "Rechnung",
          attributes: [
            { name: "kunde", type: "string" },
            { name: "faelligkeit", type: "date" },
          ],
        },
      ],
    });

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(screen.getByTitle("Suche"));
    await user.selectOptions(await screen.findByLabelText("Objekttyp"), "1");

    expect(screen.getByText("kunde")).toBeInTheDocument();
    expect(screen.getByText("faelligkeit")).toBeInTheDocument();
    expect(screen.getByLabelText("faelligkeit von")).toBeInTheDocument();
    expect(screen.getByLabelText("faelligkeit bis")).toBeInTheDocument();
  });

  it("shows a no-results message when the search returns nothing", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(screen.getByTitle("Suche"));
    await user.click(screen.getByText("Suchen"));

    expect(await screen.findByText("Keine Treffer.")).toBeInTheDocument();
  });

  it("shows the folder's class icon and toggles between list and tree view", async () => {
    listChildFoldersMock.mockImplementation(async (_token: string, folderId: string) => {
      if (folderId === "root") {
        return [
          { id: "f1", name: "Projekte", parent_id: "root", object_type_id: 5, attributes: {} },
        ];
      }
      return [];
    });
    listDocumentsInFolderMock.mockResolvedValue([]);
    listObjectTypesMock.mockImplementation(async (_token: string, appliesTo?: string) => {
      if (appliesTo === "folder") {
        return [
          {
            id: 5,
            name: "Projektordner",
            applies_to: "folder",
            attributes: [],
            icon: "folder-star",
          },
        ];
      }
      return [];
    });

    const user = userEvent.setup();
    renderWorkspace();

    expect(
      (await screen.findByText("Projekte"))
        .closest("button")
        ?.querySelector('[data-folder-icon="folder-star"]')
    ).not.toBeNull();

    await user.click(screen.getByText("Baum"));
    expect(screen.getByLabelText("Ordner-Baumansicht")).toBeInTheDocument();
    expect(screen.queryByLabelText("Ordnerpfad")).not.toBeInTheDocument();
    expect(
      (await screen.findByText("Projekte"))
        .closest("button")
        ?.querySelector('[data-folder-icon="folder-star"]')
    ).not.toBeNull();
  });

  it("names the active view in the page heading (P83-S6)", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    const user = userEvent.setup();
    renderWorkspace();

    expect(await screen.findByRole("heading", { level: 1, name: "Dokumente" })).toBeInTheDocument();
    await user.click(screen.getByTitle("Papierkorb"));
    expect(
      await screen.findByRole("heading", { level: 1, name: "Papierkorb" })
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 1, name: "Dokumente" })).not.toBeInTheDocument();
  });

  it("navigates via the tree view to a nested folder and rebuilds the breadcrumb in list view", async () => {
    listChildFoldersMock.mockImplementation(async (_token: string, folderId: string) => {
      if (folderId === "root") {
        return [{ id: "a", name: "A", parent_id: "root", object_type_id: null, attributes: {} }];
      }
      if (folderId === "a") {
        return [{ id: "b", name: "B", parent_id: "a", object_type_id: null, attributes: {} }];
      }
      return [];
    });
    listDocumentsInFolderMock.mockResolvedValue([]);

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(screen.getByText("Baum"));
    await user.click(await screen.findByLabelText("A aufklappen"));
    await user.click(await screen.findByText("B"));

    await user.click(screen.getByText("Liste"));

    const breadcrumbs = await screen.findByLabelText("Ordnerpfad");
    expect(within(breadcrumbs).getByText("Start")).toBeInTheDocument();
    expect(within(breadcrumbs).getByText("A")).toBeInTheDocument();
    expect(within(breadcrumbs).getByText("B")).toBeInTheDocument();
    expect(listChildFoldersMock).toHaveBeenCalledWith("token-123", "b");
  });

  it("renders metadata fields via the display layout with its labels and required flags", async () => {
    const typedDocument = { ...document1, object_type_id: 7 };
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([typedDocument]);
    getObjectTypeMock.mockResolvedValue({
      id: 7,
      name: "Rechnung",
      applies_to: "document",
      attributes: [{ name: "Betrag", type: "decimal", required: true }],
      icon: null,
    });
    getObjectTypeLayoutMock.mockImplementation(
      async (_token: string, id: number, purpose: string) => {
        if (id === 7 && purpose === "display") {
          return {
            rows: [
              { columns: [{ attribute: "Betrag", label: "Rechnungsbetrag", required: true }] },
            ],
            responsive_breakpoint_px: 600,
            is_custom: true,
          };
        }
        throw new Error("unexpected layout request");
      }
    );

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/Rechnung.pdf/));

    const metadataPanel = getPaneSectionByLabel("Metadaten");
    expect(await within(metadataPanel).findByText(/Rechnungsbetrag/)).toBeInTheDocument();
    expect(within(metadataPanel).getByLabelText(/Rechnungsbetrag/)).toHaveAttribute(
      "type",
      "number"
    );
  });

  it("orders and labels search filters via the object type's search layout instead of raw attribute order", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    getSearchFacetsMock.mockResolvedValue({
      object_types: [
        {
          id: 3,
          name: "Rechnung",
          attributes: [
            { name: "kunde", type: "string" },
            { name: "faelligkeit", type: "date" },
          ],
        },
      ],
    });
    getObjectTypeLayoutMock.mockImplementation(
      async (_token: string, id: number, purpose: string) => {
        if (id === 3 && purpose === "search") {
          return {
            rows: [
              { columns: [{ attribute: "faelligkeit", label: "Fällig am", required: false }] },
            ],
            responsive_breakpoint_px: 600,
            is_custom: true,
          };
        }
        throw new Error("unexpected layout request");
      }
    );

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(screen.getByTitle("Suche"));
    await user.selectOptions(await screen.findByLabelText("Objekttyp"), "3");

    expect(await screen.findByText("Fällig am")).toBeInTheDocument();
    expect(screen.queryByText("kunde")).not.toBeInTheDocument();
  });

  it("uploads a document with a selected object type and its upload-layout attribute values", async () => {
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([]);
    uploadDocumentMock.mockResolvedValue({});
    listObjectTypesMock.mockImplementation(async (_token: string, appliesTo?: string) => {
      if (appliesTo === "document") {
        return [
          {
            id: 9,
            name: "Vertrag",
            applies_to: "document",
            attributes: [{ name: "Partner", type: "string", required: true }],
            icon: null,
          },
        ];
      }
      return [];
    });
    getObjectTypeLayoutMock.mockImplementation(
      async (_token: string, id: number, purpose: string) => {
        if (id === 9 && purpose === "upload") {
          return {
            rows: [
              { columns: [{ attribute: "Partner", label: "Vertragspartner", required: true }] },
            ],
            responsive_breakpoint_px: 600,
            is_custom: false,
          };
        }
        throw new Error("unexpected layout request");
      }
    );

    const user = userEvent.setup();
    renderWorkspace();

    await waitFor(() => expect(listDocumentsInFolderMock).toHaveBeenCalledTimes(1));
    await user.click(screen.getByText("Hochladen"));

    await user.selectOptions(await screen.findByLabelText("Objekttyp"), "9");

    const file = new File(["hello"], "vertrag.pdf", { type: "application/pdf" });
    await user.upload(screen.getByLabelText("Datei"), file);
    await user.type(await screen.findByLabelText(/Vertragspartner/), "Beispiel GmbH");

    fireEvent.submit(screen.getByRole("form", { name: "Dokument hochladen" }));

    await waitFor(() =>
      expect(uploadDocumentMock).toHaveBeenCalledWith(
        "token-123",
        expect.objectContaining({
          objectTypeId: 9,
          attributes: { Partner: "Beispiel GmbH" },
        })
      )
    );
  });

  it("prefixes a document's title with its Kennzeichen when the global default allows it", async () => {
    const kennzeichenDoc = {
      ...document1,
      id: "d2",
      title: "Vertrag.pdf",
      object_type_id: 7,
      attributes: { Kennzeichen: "2026-001" },
    };
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([kennzeichenDoc]);
    listObjectTypesMock.mockImplementation(async (_token: string, appliesTo?: string) => {
      if (appliesTo === "document") {
        return [
          {
            id: 7,
            name: "Vertrag",
            applies_to: "document",
            attributes: [],
            icon: null,
            kennzeichen_display_override: null,
          },
        ];
      }
      return [];
    });

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/2026-001 Vertrag\.pdf/));

    // Since P16-S1, each dockview panel group (Explorer/preview/
    // metadata) has its own tab list - `getByRole("tablist")` is therefore
    // no longer unique, see above. Since Post-Roadmap Phase 42 Session 3,
    // the dockview tab title is formatted exactly like the Explorer file
    // list/tree (`DockableDocumentArea` fetches its own copy of the same
    // object-type/global-default config) - the raw-title simplification
    // that used to apply here now only applies to `PreviewPane`'s heading.
    expect(screen.getByRole("tab", { name: "2026-001 Vertrag.pdf" })).toBeInTheDocument();
  });

  it("hides the Kennzeichen prefix when the object type overrides the global default off", async () => {
    const kennzeichenDoc = {
      ...document1,
      id: "d2",
      title: "Vertrag.pdf",
      object_type_id: 7,
      attributes: { Kennzeichen: "2026-001" },
    };
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([kennzeichenDoc]);
    listObjectTypesMock.mockImplementation(async (_token: string, appliesTo?: string) => {
      if (appliesTo === "document") {
        return [
          {
            id: 7,
            name: "Vertrag",
            applies_to: "document",
            attributes: [],
            icon: null,
            kennzeichen_display_override: false,
          },
        ];
      }
      return [];
    });

    renderWorkspace();

    expect(await screen.findByText(/Vertrag\.pdf/)).toBeInTheDocument();
    expect(screen.queryByText(/2026-001/)).not.toBeInTheDocument();
  });

  it("shows an assigned Kennzeichen read-only for users without the dms-admin role", async () => {
    const kennzeichenDoc = {
      ...document1,
      title: "Vertrag.pdf",
      attributes: { Kennzeichen: "2026-001" },
    };
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([kennzeichenDoc]);

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/Vertrag.pdf/));

    const metadataPanel = getPaneSectionByLabel("Metadaten");
    const kennzeichenInput = within(metadataPanel).getByLabelText("Kennzeichen");
    expect(kennzeichenInput).toHaveValue("2026-001");
    expect(kennzeichenInput).toBeDisabled();
    expect(
      within(metadataPanel).getByText(/Nur Personen mit der Rolle "dms-admin"/)
    ).toBeInTheDocument();
  });

  it("lets a dms-admin user change an assigned Kennzeichen", async () => {
    authState.realmRoles = ["dms-admin"];
    const kennzeichenDoc = {
      ...document1,
      title: "Vertrag.pdf",
      attributes: { Kennzeichen: "2026-001" },
    };
    listChildFoldersMock.mockResolvedValue([]);
    listDocumentsInFolderMock.mockResolvedValue([kennzeichenDoc]);
    updateDocumentMetadataMock.mockResolvedValue({
      ...kennzeichenDoc,
      attributes: { Kennzeichen: "2026-999" },
    });

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText(/Vertrag.pdf/));

    const metadataPanel = getPaneSectionByLabel("Metadaten");
    // dockview behaves like a real editor: a panel group must first be
    // focused/activated ("click into it") before elements
    // within it become interactively focusable.
    await user.click(metadataPanel);
    const kennzeichenInput = within(metadataPanel).getByLabelText("Kennzeichen");
    expect(kennzeichenInput).not.toBeDisabled();
    await user.clear(kennzeichenInput);
    await user.type(kennzeichenInput, "2026-999");
    fireEvent.submit(
      within(metadataPanel).getByRole("form", { name: "Dokumentmetadaten bearbeiten" })
    );

    await waitFor(() =>
      expect(updateDocumentMetadataMock).toHaveBeenCalledWith("token-123", "d1", {
        title: "Vertrag.pdf",
        attributes: { Kennzeichen: "2026-999" },
      })
    );
  });

  describe("Sammelbearbeitung (multi-select + bulk edit, P14-S12)", () => {
    const doc2 = { ...document1, id: "d2", title: "Angebot.pdf" };

    it("shows the bulk-edit toolbar only once at least one item is selected, and lets it be cleared again", async () => {
      listChildFoldersMock.mockResolvedValue([
        { id: "f1", name: "Verträge", parent_id: "root", object_type_id: null, attributes: {} },
      ]);
      listDocumentsInFolderMock.mockResolvedValue([document1]);

      const user = userEvent.setup();
      renderWorkspace();

      await screen.findByText(/Rechnung.pdf/);
      expect(screen.queryByText("Sammelbearbeitung")).not.toBeInTheDocument();

      await user.click(screen.getByLabelText("Rechnung.pdf auswählen"));
      expect(await screen.findByText("1 ausgewählt")).toBeInTheDocument();
      expect(screen.getByText("Sammelbearbeitung")).toBeInTheDocument();

      await user.click(screen.getByLabelText("Verträge auswählen"));
      expect(await screen.findByText("2 ausgewählt")).toBeInTheDocument();

      await user.click(screen.getByText("Auswahl aufheben"));
      expect(screen.queryByText("Sammelbearbeitung")).not.toBeInTheDocument();
    });

    it("opens the bulk-edit modal with the selected documents and applies a shared field to all of them", async () => {
      listChildFoldersMock.mockResolvedValue([]);
      listDocumentsInFolderMock.mockResolvedValue([
        { ...document1, object_type_id: 5, attributes: { Betrag: "100" } },
        { ...doc2, object_type_id: 5, attributes: { Betrag: "200" } },
      ]);
      getObjectTypeMock.mockResolvedValue({
        id: 5,
        name: "Vertrag",
        applies_to: "document",
        attributes: [{ name: "Betrag", type: "string" }],
        icon: null,
      });
      getObjectTypeLayoutMock.mockResolvedValue({
        rows: [{ columns: [{ attribute: "Betrag", label: "Betrag", required: false }] }],
        responsive_breakpoint_px: 600,
        is_custom: false,
      });
      updateDocumentMetadataMock.mockResolvedValue({});

      const user = userEvent.setup();
      renderWorkspace();

      await user.click(await screen.findByLabelText("Rechnung.pdf auswählen"));
      await user.click(screen.getByLabelText("Angebot.pdf auswählen"));
      await user.click(screen.getByText("Sammelbearbeitung"));

      const modal = await screen.findByRole("dialog", { name: "Sammelbearbeitung (2 Objekte)" });
      const betragInput = await within(modal).findByLabelText("Betrag");
      await user.type(betragInput, "999");
      await user.click(within(modal).getByText("Übernehmen"));

      await waitFor(() => expect(updateDocumentMetadataMock).toHaveBeenCalledTimes(2));
      expect(updateDocumentMetadataMock).toHaveBeenCalledWith("token-123", "d1", {
        attributes: { Betrag: "999" },
      });
      expect(updateDocumentMetadataMock).toHaveBeenCalledWith("token-123", "d2", {
        attributes: { Betrag: "999" },
      });
      expect(within(modal).getAllByText("Erfolgreich")).toHaveLength(2);

      await user.click(within(modal).getByText("Schließen"));
      expect(screen.queryByText("Sammelbearbeitung")).not.toBeInTheDocument();
    });

    it("shows a blocking message for a heterogeneous document+folder selection instead of loading a form", async () => {
      listChildFoldersMock.mockResolvedValue([
        { id: "f1", name: "Verträge", parent_id: "root", object_type_id: null, attributes: {} },
      ]);
      listDocumentsInFolderMock.mockResolvedValue([document1]);

      const user = userEvent.setup();
      renderWorkspace();

      await user.click(await screen.findByLabelText("Rechnung.pdf auswählen"));
      await user.click(screen.getByLabelText("Verträge auswählen"));
      await user.click(screen.getByText("Sammelbearbeitung"));

      expect(
        await screen.findByText(
          "Nur Dokumente ODER nur Ordner desselben Objekttyps können gemeinsam bearbeitet werden."
        )
      ).toBeInTheDocument();
      expect(getObjectTypeMock).not.toHaveBeenCalled();
    });

    it("clears the selection when navigating into a subfolder", async () => {
      listChildFoldersMock.mockImplementation(async (_token: string, folderId: string) => {
        if (folderId === "root") {
          return [
            { id: "f1", name: "Verträge", parent_id: "root", object_type_id: null, attributes: {} },
          ];
        }
        return [];
      });
      listDocumentsInFolderMock.mockResolvedValue([document1]);

      const user = userEvent.setup();
      renderWorkspace();

      await user.click(await screen.findByLabelText("Rechnung.pdf auswählen"));
      expect(await screen.findByText("1 ausgewählt")).toBeInTheDocument();

      await user.click(screen.getByText(/Verträge/));

      await waitFor(() => expect(listChildFoldersMock).toHaveBeenCalledWith("token-123", "f1"));
      expect(screen.queryByText("Sammelbearbeitung")).not.toBeInTheDocument();
    });

    it("clears the selection when toggling the trash view", async () => {
      listChildFoldersMock.mockResolvedValue([]);
      listDocumentsInFolderMock.mockResolvedValue([document1]);
      listDeletedDocumentsMock.mockResolvedValue([]);
      listDeletedFoldersMock.mockResolvedValue([]);

      const user = userEvent.setup();
      renderWorkspace();

      await user.click(await screen.findByLabelText("Rechnung.pdf auswählen"));
      expect(await screen.findByText("1 ausgewählt")).toBeInTheDocument();

      await user.click(screen.getByText("Papierkorb anzeigen"));

      expect(screen.queryByText("Sammelbearbeitung")).not.toBeInTheDocument();
    });
  });

  describe("Papierkorb-Familie (persönlicher/Verschlusssachen-Papierkorb, P15-S1)", () => {
    it("shows only the personal trash view for a regular user, without a purge button", async () => {
      listChildFoldersMock.mockResolvedValue([]);
      listDocumentsInFolderMock.mockResolvedValue([]);
      listDeletedDocumentsGlobalMock.mockResolvedValue([
        { ...document1, deleted_at: "2026-01-05T00:00:00Z" },
      ]);

      const user = userEvent.setup();
      renderWorkspace();

      await user.click(screen.getByTitle("Papierkorb"));

      expect(await screen.findByText(/Rechnung.pdf/)).toBeInTheDocument();
      expect(listDeletedDocumentsGlobalMock).toHaveBeenCalledWith("token-123", "personal");
      expect(screen.queryByText("Vollständiger Papierkorb")).not.toBeInTheDocument();
      expect(screen.queryByText("Endgültig löschen")).not.toBeInTheDocument();
    });

    it("offers the admin trash scope only for a principal with admin.deletion and purges a document", async () => {
      // Post-Roadmap Phase 39 Session 1 (ADR 0150): the regular admin trash
      // tab's visibility now follows `permissions.includes("admin.deletion")`
      // instead of a `dms-admin` realm-role check.
      authState.permissions = ["admin.deletion"];
      listChildFoldersMock.mockResolvedValue([]);
      listDocumentsInFolderMock.mockResolvedValue([]);
      listDeletedDocumentsGlobalMock.mockResolvedValue([
        { ...document1, deleted_at: "2026-01-05T00:00:00Z" },
      ]);
      vi.spyOn(window, "confirm").mockReturnValue(true);

      const user = userEvent.setup();
      renderWorkspace();

      await user.click(screen.getByTitle("Papierkorb"));
      await user.click(await screen.findByText("Vollständiger Papierkorb"));

      await waitFor(() =>
        expect(listDeletedDocumentsGlobalMock).toHaveBeenCalledWith("token-123", "admin")
      );
      await user.click(await screen.findByText("Endgültig löschen"));

      expect(purgeDocumentMock).toHaveBeenCalledWith("token-123", "d1");
    });

    it("restores a deleted folder from the trash pane", async () => {
      listChildFoldersMock.mockResolvedValue([]);
      listDocumentsInFolderMock.mockResolvedValue([]);
      const deletedFolder: Folder = {
        id: "f-trash",
        name: "Alte Akte",
        parent_id: "root",
        object_type_id: null,
        attributes: {},
        deleted_at: "2026-01-05T00:00:00Z",
        deleted_by: "alice",
        retention_until: null,
        full_deletion: false,
        pending_deletion_reason: null,
      };
      listDeletedFoldersGlobalMock.mockResolvedValue([deletedFolder]);
      restoreFolderMock.mockResolvedValue({ ...deletedFolder, deleted_at: null });

      const user = userEvent.setup();
      renderWorkspace();

      await user.click(screen.getByTitle("Papierkorb"));
      await user.click(await screen.findByText("Wiederherstellen"));

      expect(restoreFolderMock).toHaveBeenCalledWith("token-123", "f-trash");
    });
  });
});
