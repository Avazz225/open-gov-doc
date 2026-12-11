"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type DragEvent as ReactDragEvent,
  type FormEvent,
  type MouseEvent as ReactMouseEvent,
} from "react";
import { useI18n } from "@/i18n";
import { focusOnMount } from "@/lib/focus";
import {
  addFavorite,
  addWatch,
  ApiError,
  getFolderMedium,
  type DocumentMedium,
  downloadFolderExportContent,
  exportFolder,
  getApprovalConfig,
  getFolderExport,
  getKennzeichenConfig,
  getObjectPermissions,
  getShareLinkConfig,
  getTenantMode,
  isGuest,
  listDeletedDocuments,
  listDeletedFolders,
  listFavorites,
  listObjectTypes,
  listWatches,
  removeFavorite,
  removeWatch,
  restoreDocument,
  restoreFolder,
  type DocumentSummary,
  type Folder,
  type FolderExportJob,
  type ObjectType,
  listReleasedAktenplanUnits,
  type AktenplanUnit,
} from "@/lib/api";
import { Clock, Paperclip, Pencil } from "lucide-react";
import { DocumentIcon, FavoriteMarker, FolderClassIcon, UiIcon } from "@/lib/ui-icons";
import type { DocumentAction } from "@/lib/document-actions";
import { formatDocumentTitle } from "@/lib/kennzeichen";
import { summaryForVersion, useIncomingSignatureSummaries } from "@/lib/incoming-signatures";
import { SignatureBadge } from "./SignatureBadge";
import { BulkEditModal, type BulkEditItem } from "./BulkEditModal";
import { ContextMenu, menuPosition, type ContextMenuItem } from "./ContextMenu";
import { MoveFolderModal } from "./MoveFolderModal";
import { FolderRetentionModal } from "./FolderRetentionModal";
import { useAuth } from "@/lib/auth-context";
import { FormLetterModal } from "./FormLetterModal";
import { HandoverModal } from "./HandoverModal";
import { FolderTree } from "./FolderTree";
import { HandFolderReferencesModal } from "./HandFolderReferencesModal";
import { ReminderModal } from "./ReminderModal";
import { ShareLinkModal } from "./ShareLinkModal";
import { CrossTenantShareModal } from "./CrossTenantShareModal";
import { TemplateApplyModal } from "./TemplateApplyModal";
import { UploadForm } from "./UploadForm";
import { allowedSubset, useAllowedChildren } from "@/lib/structure";
import { MediumBadge } from "./PaperSection";

export interface BreadcrumbEntry {
  id: string;
  name: string;
}

const VIEW_MODE_KEY = "dms.explorer.viewMode";
type ExplorerViewMode = "list" | "tree";

// Combined folder export (post-roadmap phase 28, ADR 0107) - polled until
// terminal, same interval order of magnitude as the folder-export-job
// backoff base (document-service `folder_export_poll_interval_seconds`).
const FOLDER_EXPORT_POLL_MS = 3000;

function triggerBrowserDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

function loadViewMode(): ExplorerViewMode {
  if (typeof window === "undefined") return "list";
  return window.localStorage.getItem(VIEW_MODE_KEY) === "tree" ? "tree" : "list";
}

// Standalone panel within the dockable workspace (concept 8, since P16-S1) -
// Windows-Explorer-style folder navigation with folder CRUD (previously
// there was only navigation, no create/rename/delete in the UI - the
// backend endpoints already existed since P3-S3). Until P16-S1 it also
// carried the tab bar for open documents - since P16-S1 that moves together
// with the preview into its own dockview group (`DockableDocumentArea`,
// "document tabs going forward above the preview instead of above the
// explorer", concept 8) and is now rendered by dockview's own tab strip
// instead of a hand-built tab bar here.
export function ExplorerPane({
  trail,
  folders,
  documents,
  isLoading,
  error,
  onOpenFolder,
  onNavigateToFolder,
  onBreadcrumbClick,
  onOpenDocument,
  onCreateFolder,
  onRenameFolder,
  onMoveFolder,
  onDeleteFolder,
  onDeleteDocument,
  token,
  favoritesUser,
  currentFolderId,
  onUploaded,
  onRequestDocumentAction,
}: {
  trail: BreadcrumbEntry[];
  folders: Folder[];
  documents: DocumentSummary[];
  isLoading: boolean;
  error: string | null;
  onOpenFolder: (folder: Folder) => void;
  onNavigateToFolder: (path: Folder[]) => void;
  onBreadcrumbClick: (index: number) => void;
  onOpenDocument: (doc: DocumentSummary) => void;
  onCreateFolder: (
    name: string,
    objectTypeId?: number,
    aktenplanUnitId?: string
  ) => Promise<boolean>;
  onRenameFolder: (folderId: string, name: string) => Promise<boolean>;
  onMoveFolder: (folderId: string, newParentId: string) => Promise<boolean>;
  onDeleteFolder: (folderId: string) => Promise<"trashed" | "pending_approval" | false>;
  onDeleteDocument: (documentId: string) => Promise<"trashed" | "pending_approval" | false>;
  token: string;
  favoritesUser: string;
  currentFolderId: string;
  onUploaded: () => void;
  // Document actions from the context menu that run in the preview
  // (download, exports, redaction): opens the document and runs it there.
  onRequestDocumentAction?: (doc: DocumentSummary, action: DocumentAction) => void;
}) {
  const { t } = useI18n();
  const [isCreatingFolder, setIsCreatingFolder] = useState(false);
  const [newFolderName, setNewFolderName] = useState("");
  const [renamingFolderId, setRenamingFolderId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState("");
  // „An Fachverfahren übergeben“ (P105-S35): the folder whose documents go.
  const { permissions, user } = useAuth();
  const [handoverFolder, setHandoverFolder] = useState<Folder | null>(null);
  // Sharing with another tenant (P105-S49, ADR 0288): only on a tenant
  // installation of the shared realm, and only for whoever may share the
  // folder (`folder.share` with „Vollzugriff", or user management).
  const [tenantMode, setTenantMode] = useState(false);
  const [crossTenantFolder, setCrossTenantFolder] = useState<Folder | null>(null);
  const contextMenuFolderRef = useRef<string | null>(null);
  // A guest of another tenant (P105-S50) sees only what writing allows in the
  // shared folder - no new folder or upload with „Lesen", never the trash.
  const guest = isGuest(user);
  const [guestCanWrite, setGuestCanWrite] = useState(false);
  useEffect(() => {
    if (!guest || !user || !token || currentFolderId === "root") {
      setGuestCanWrite(false);
      return;
    }
    let cancelled = false;
    getObjectPermissions(token, user.sub, currentFolderId)
      .then((granted) => !cancelled && setGuestCanWrite(granted.includes("folder.write")))
      .catch(() => !cancelled && setGuestCanWrite(false));
    return () => {
      cancelled = true;
    };
  }, [guest, user, token, currentFolderId]);

  // The open file's medium (P108-S6b, ADR 0292): Papier or Hybrid as a badge
  // beside the breadcrumb; refreshed when its documents change.
  const [folderMedium, setFolderMedium] = useState<DocumentMedium | null>(null);
  useEffect(() => {
    if (!token || currentFolderId === "root") {
      setFolderMedium(null);
      return;
    }
    let cancelled = false;
    getFolderMedium(token, currentFolderId)
      .then((result) => {
        if (!cancelled) setFolderMedium(result.medium);
      })
      .catch(() => {
        if (!cancelled) setFolderMedium(null);
      });
    return () => {
      cancelled = true;
    };
  }, [token, currentFolderId, documents]);
  const mayWrite = !guest || guestCanWrite;
  const [showUpload, setShowUpload] = useState(false);
  const [moveTarget, setMoveTarget] = useState<Folder | null>(null);
  // Upload by right-click (P91-S4): into the folder the menu was opened on,
  // which need not be the one being shown.
  const [uploadTarget, setUploadTarget] = useState<{ id: string; name: string } | null>(null);
  const [viewMode, setViewMode] = useState<ExplorerViewMode>(loadViewMode);
  const [folderIconById, setFolderIconById] = useState<Record<number, string | null>>({});
  const [folderObjectTypes, setFolderObjectTypes] = useState<ObjectType[]>([]);
  const [newFolderObjectTypeId, setNewFolderObjectTypeId] = useState("");
  // P109-S6 (ADR 0293): the file's Aktenplan unit - leaf units of the
  // released plan that aren't stillgelegt.
  const [aktenplanUnits, setAktenplanUnits] = useState<AktenplanUnit[]>([]);
  const [newFolderUnitId, setNewFolderUnitId] = useState("");
  // "Struktur aus Vorlage anlegen" (P91-S3, ADR 0255) - the folder it
  // applies below.
  const [templateTarget, setTemplateTarget] = useState<{ id: string; name: string } | null>(null);
  const [templateMessage, setTemplateMessage] = useState<string | null>(null);
  const [documentTypeById, setDocumentTypeById] = useState<Record<number, ObjectType>>({});
  const [kennzeichenShowByDefault, setKennzeichenShowByDefault] = useState(true);
  // Signature badges for the listed documents (P92-S3): one batched request
  // per listing; refreshed when the listing changes.
  const signatureSummaries = useIncomingSignatureSummaries(
    token,
    documents.map((doc) => doc.id)
  );
  const [showTrash, setShowTrash] = useState(false);
  const [trashDocuments, setTrashDocuments] = useState<DocumentSummary[]>([]);
  const [trashFolders, setTrashFolders] = useState<Folder[]>([]);
  const [isTrashLoading, setIsTrashLoading] = useState(false);
  const [trashError, setTrashError] = useState<string | null>(null);
  const [retentionModalFolder, setRetentionModalFolder] = useState<Folder | null>(null);
  const [handFolderModalFolder, setHandFolderModalFolder] = useState<Folder | null>(null);
  const [folderDeleteRequiresApproval, setFolderDeleteRequiresApproval] = useState(false);
  const [documentDeleteRequiresApproval, setDocumentDeleteRequiresApproval] = useState(false);
  const [deleteMessage, setDeleteMessage] = useState<string | null>(null);
  const [contextMenu, setContextMenu] = useState<{
    x: number;
    y: number;
    items: ContextMenuItem[];
  } | null>(null);
  const [favoriteKeys, setFavoriteKeys] = useState<Set<string>>(new Set());
  // Watch subscriptions (P90-S4, ADR 0256), same "kind:id" keys.
  const [watchKeys, setWatchKeys] = useState<Set<string>>(new Set());
  const [favoriteError, setFavoriteError] = useState<string | null>(null);
  const [shareLinkEnabled, setShareLinkEnabled] = useState(false);
  const [shareLinkModalDocument, setShareLinkModalDocument] = useState<DocumentSummary | null>(
    null
  );
  // Follow-up reminder dialog (P90-S2, ADR 0246), from both context menus.
  const [reminderTarget, setReminderTarget] = useState<{
    objectType: "document" | "folder";
    objectId: string;
    name: string;
  } | null>(null);
  // Bulk metadata editing (8, P14-S12) - a "kind:id" set, same key format as
  // `favoriteKeys` above. Only meaningful in the list view outside the trash
  // (see checkbox rendering below) - cleared on folder change/trash toggle,
  // so it never references objects that are no longer visible.
  const [selectedKeys, setSelectedKeys] = useState<Set<string>>(new Set());
  const [showBulkEdit, setShowBulkEdit] = useState(false);
  // Folder move via drag & drop (8, P23-S4). `draggedFolderId` remembers
  // the dragged folder (also needed for the drop handler itself -
  // `dataTransfer` is not readable in the `dragover` event for security
  // reasons, only in the `drop` event); `dragOverFolderId` only controls the
  // visual feedback for which row currently counts as the target.
  const [draggedFolderId, setDraggedFolderId] = useState<string | null>(null);
  const [dragOverFolderId, setDragOverFolderId] = useState<string | null>(null);
  // Combined folder export (post-roadmap phase 28, ADR 0107) - `folderName`
  // kept alongside the job purely for the status text/downloaded filename
  // (the job itself only carries `folder_id`).
  const [folderExportJob, setFolderExportJob] = useState<FolderExportJob | null>(null);
  const [folderExportName, setFolderExportName] = useState<string | null>(null);
  // „Brief erstellen" on a folder (P102-S6, ADR 0277).
  const [formLetterFolder, setFormLetterFolder] = useState<Folder | null>(null);
  const [linkCopyMessage, setLinkCopyMessage] = useState<string | null>(null);

  useEffect(() => {
    setSelectedKeys(new Set());
  }, [currentFolderId, showTrash]);

  useEffect(() => {
    if (!folderExportJob || folderExportJob.status === "completed") return;
    if (folderExportJob.status === "failed_permanent") return;
    let cancelled = false;
    const interval = setInterval(async () => {
      try {
        const fresh = await getFolderExport(token, folderExportJob.id);
        if (cancelled) return;
        setFolderExportJob(fresh);
        if (fresh.status === "completed") {
          const blob = await downloadFolderExportContent(token, fresh.id);
          if (!cancelled)
            triggerBrowserDownload(blob, `${folderExportName ?? "Ordner"}-export.pdf`);
        }
      } catch {
        // A single missed poll shouldn't abort the whole flow - the next
        // interval tick simply tries again.
      }
    }, FOLDER_EXPORT_POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [folderExportJob, folderExportName, token]);

  function handleFolderDragStart(folderId: string) {
    setDraggedFolderId(folderId);
  }

  function handleFolderDragEnd() {
    setDraggedFolderId(null);
    setDragOverFolderId(null);
  }

  function handleFolderDragOver(event: ReactDragEvent, targetFolderId: string) {
    if (!draggedFolderId || draggedFolderId === targetFolderId) return;
    event.preventDefault();
    setDragOverFolderId(targetFolderId);
  }

  async function handleFolderDrop(event: ReactDragEvent, targetFolderId: string) {
    event.preventDefault();
    setDragOverFolderId(null);
    const folderId = draggedFolderId;
    setDraggedFolderId(null);
    if (!folderId || folderId === targetFolderId) return;
    await onMoveFolder(folderId, targetFolderId);
  }

  function toggleSelected(kind: "folder" | "document", id: string) {
    const key = `${kind}:${id}`;
    setSelectedKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  const selectedItems: BulkEditItem[] = [
    ...folders
      .filter((folder) => selectedKeys.has(`folder:${folder.id}`))
      .map((folder) => ({
        kind: "folder" as const,
        id: folder.id,
        name: folder.name,
        object_type_id: folder.object_type_id,
        attributes: folder.attributes,
      })),
    ...documents
      .filter((doc) => selectedKeys.has(`document:${doc.id}`))
      .map((doc) => ({
        kind: "document" as const,
        id: doc.id,
        name: formatDocumentTitle(doc, documentTypeById, kennzeichenShowByDefault),
        object_type_id: doc.object_type_id,
        attributes: doc.attributes,
      })),
  ];

  // Class icons before each folder name (2.2a/2.2b) as well as the list
  // itself for the folder class selection when creating (user feedback: until
  // now the folder class wasn't selectable at all when creating, even though
  // the backend has supported it since P3-S3) - loaded once, not a blocker
  // for the rest of the display if this fails (falls back to the generic
  // folder icon/no class selection, see `FolderClassIcon`'s fallback in lib/ui-icons.tsx).
  useEffect(() => {
    if (!token) return;
    listObjectTypes(token, "folder")
      .then((types) => {
        setFolderIconById(Object.fromEntries(types.map((ot) => [ot.id, ot.icon])));
        setFolderObjectTypes(types);
      })
      .catch(() => {});
  }, [token]);

  // Reference-number display before the file name (2.2/8, P5e-S3) - object
  // type override per document kind plus a global default, see
  // lib/kennzeichen.ts. Same "load once, fall back on failure" pattern as
  // above.
  useEffect(() => {
    if (!token) return;
    listObjectTypes(token, "document")
      .then((types) => setDocumentTypeById(Object.fromEntries(types.map((ot) => [ot.id, ot]))))
      .catch(() => {});
    getKennzeichenConfig(token)
      .then((config) => setKennzeichenShowByDefault(config.show_before_filename))
      .catch(() => {});
  }, [token]);

  // Delete-request workflow (5.2, since P7-S1c): loaded once, whether the
  // regular trash action is configured to require approval via the
  // four-eyes principle - determines only the label ("delete" vs. "request
  // deletion"), the actual enforcement happens server-side in
  // document-service/folder-service independently of this. On failure (e.g.
  // permission-service unreachable) the safe default "false" remains - the
  // identical fallback principle as with the class icons above.
  useEffect(() => {
    if (!token) return;
    getApprovalConfig(token, "folder.delete")
      .then((config) => setFolderDeleteRequiresApproval(config.requires_approval))
      .catch(() => {});
    getApprovalConfig(token, "document.delete")
      .then((config) => setDocumentDeleteRequiresApproval(config.requires_approval))
      .catch(() => {});
  }, [token]);

  // Public share link (4.2a, P14-S10): the context menu entry is only
  // offered if the feature is active installation-wide ("no menu item" per
  // the concept wording when disabled) - on failure the safe default "false"
  // remains, the same fallback principle as for the other configurations
  // loaded once above.
  useEffect(() => {
    if (!token) return;
    getShareLinkConfig(token)
      .then((config) => setShareLinkEnabled(config.enabled))
      .catch(() => {});
  }, [token]);

  useEffect(() => {
    if (!token) return;
    getTenantMode(token)
      .then((mode) => setTenantMode(Boolean(mode.tenant)))
      .catch(() => {});
  }, [token]);

  // Adds „Mit anderem Mandanten teilen …" to an open folder menu once the
  // right to share it is known (one lookup per menu, only in tenant mode).
  async function offerCrossTenantShare(folder: Folder) {
    if (!tenantMode || isGuest(user) || !user) return;
    let allowed = permissions?.includes("admin.user_management") ?? false;
    if (!allowed) {
      try {
        allowed = (await getObjectPermissions(token, user.sub, folder.id)).includes("folder.share");
      } catch {
        allowed = false;
      }
    }
    if (!allowed || contextMenuFolderRef.current !== folder.id) return;
    const item = {
      label: t("crossTenant.menu", { name: folder.name }),
      onSelect: () => setCrossTenantFolder(folder),
    };
    setContextMenu((current) => (current ? { ...current, items: [...current.items, item] } : null));
  }

  // Favorites/bookmark list (quickly finding things again, since P7-S1d):
  // load all favorites of the current user once (both object types in a
  // single call, `favorite-service` doesn't filter by type by default), as a
  // "type:id" set for O(1) membership checks in the context menu/⭐ prefix.
  // Reloaded after every change instead of optimistically updated, the same
  // "server remains the source of truth" principle as with the trash.
  const reloadFavorites = useCallback(() => {
    if (!token || !favoritesUser) return;
    listFavorites(token, favoritesUser)
      .then((favorites) =>
        setFavoriteKeys(new Set(favorites.map((f) => `${f.object_type}:${f.object_id}`)))
      )
      .catch(() => {});
  }, [token, favoritesUser]);

  useEffect(() => {
    reloadFavorites();
  }, [reloadFavorites]);

  const reloadWatches = useCallback(() => {
    if (!token || !favoritesUser) return;
    listWatches(token, favoritesUser)
      .then((list) => setWatchKeys(new Set(list.map((w) => `${w.object_type}:${w.object_id}`))))
      .catch(() => {});
  }, [token, favoritesUser]);

  useEffect(() => {
    reloadWatches();
  }, [reloadWatches]);

  async function toggleWatch(objectType: "document" | "folder", objectId: string) {
    if (!token || !favoritesUser) return;
    setFavoriteError(null);
    const params = { user_id: favoritesUser, object_type: objectType, object_id: objectId };
    try {
      if (watchKeys.has(`${objectType}:${objectId}`)) {
        await removeWatch(token, params);
      } else {
        await addWatch(token, params);
      }
      reloadWatches();
    } catch (err) {
      setFavoriteError(err instanceof ApiError ? err.message : t("explorer.watchError"));
    }
  }

  async function toggleFavorite(objectType: "document" | "folder", objectId: string) {
    if (!token || !favoritesUser) return;
    setFavoriteError(null);
    const key = `${objectType}:${objectId}`;
    try {
      if (favoriteKeys.has(key)) {
        await removeFavorite(token, {
          user_id: favoritesUser,
          object_type: objectType,
          object_id: objectId,
        });
      } else {
        await addFavorite(token, {
          user_id: favoritesUser,
          object_type: objectType,
          object_id: objectId,
        });
      }
      reloadFavorites();
    } catch {
      setFavoriteError(t("explorer.favoriteError"));
    }
  }

  // Trash toggle (5.2, since P7-S1, extended to folders since
  // P7-S1b) - deliberately minimal: only the current folder, no separate
  // special-area navigation (see phase 15).
  function reloadTrash() {
    if (!token) return;
    setIsTrashLoading(true);
    setTrashError(null);
    Promise.all([
      listDeletedDocuments(token, currentFolderId),
      listDeletedFolders(token, currentFolderId),
    ])
      .then(([documents, folders]) => {
        setTrashDocuments(documents);
        setTrashFolders(folders);
      })
      .catch(() => setTrashError(t("explorer.trashLoadError")))
      .finally(() => setIsTrashLoading(false));
  }

  useEffect(() => {
    if (!showTrash) return;
    reloadTrash();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showTrash, token, currentFolderId]);

  async function handleRestore(doc: DocumentSummary) {
    if (!token) return;
    try {
      await restoreDocument(token, doc.id);
      reloadTrash();
      onUploaded();
    } catch {
      setTrashError(t("explorer.trashRestoreError"));
    }
  }

  async function handleRestoreFolder(folder: Folder) {
    if (!token) return;
    try {
      await restoreFolder(token, folder.id);
      reloadTrash();
      onUploaded();
    } catch {
      setTrashError(t("explorer.trashRestoreFolderError"));
    }
  }

  function changeViewMode(mode: ExplorerViewMode) {
    setViewMode(mode);
    window.localStorage.setItem(VIEW_MODE_KEY, mode);
  }

  // Filing structure (P91-S3, ADR 0255): "Neuer Ordner" offers only the
  // classes this folder admits, preselects its default, and offers "ohne
  // Objekttyp" only where untyped folders are allowed. Under a class with
  // "nur aus Vorlagen" the form points to the templates instead.
  const allowedHere = useAllowedChildren(token, currentFolderId);
  const offeredFolderTypes = allowedSubset(folderObjectTypes, allowedHere?.folder_types);
  const untypedFoldersAllowed = allowedHere?.untyped_folders ?? true;
  const templateOnlyHere = allowedHere?.children_from_template_only ?? false;
  const defaultFolderTypeName = allowedHere?.default_child_folder_type ?? null;
  useEffect(() => {
    if (!isCreatingFolder || !defaultFolderTypeName) return;
    const match = folderObjectTypes.find((ot) => ot.name === defaultFolderTypeName);
    if (match) setNewFolderObjectTypeId((current) => current || String(match.id));
  }, [isCreatingFolder, defaultFolderTypeName, folderObjectTypes]);
  const currentFolderName = trail[trail.length - 1]?.name ?? "";
  useEffect(() => {
    if (!isCreatingFolder || !token) return;
    listReleasedAktenplanUnits(token)
      .then((units) => setAktenplanUnits(units.filter((u) => u.leaf && !u.stillgelegt)))
      .catch(() => setAktenplanUnits([]));
  }, [isCreatingFolder, token]);
  const unitRequired = Boolean(
    folderObjectTypes.find((ot) => String(ot.id) === newFolderObjectTypeId)?.requires_aktenplan_unit
  );

  async function handleCreateSubmit(event: FormEvent) {
    event.preventDefault();
    if (!newFolderName.trim()) return;
    if (unitRequired && !newFolderUnitId) return;
    const objectTypeId = newFolderObjectTypeId ? Number(newFolderObjectTypeId) : undefined;
    const ok = await onCreateFolder(
      newFolderName.trim(),
      objectTypeId,
      newFolderUnitId || undefined
    );
    if (ok) {
      setNewFolderName("");
      setNewFolderObjectTypeId("");
      setNewFolderUnitId("");
      setIsCreatingFolder(false);
    }
  }

  function startRename(folder: Folder) {
    setRenamingFolderId(folder.id);
    setRenameValue(folder.name);
  }

  async function handleRenameSubmit(event: FormEvent, folderId: string) {
    event.preventDefault();
    if (!renameValue.trim()) return;
    const ok = await onRenameFolder(folderId, renameValue.trim());
    if (ok) setRenamingFolderId(null);
  }

  async function handleDelete(folder: Folder) {
    const confirmText = folderDeleteRequiresApproval
      ? t("explorer.confirmRequestDeleteFolder", { name: folder.name })
      : t("explorer.confirmDeleteFolder", { name: folder.name });
    if (!window.confirm(confirmText)) return;
    setDeleteMessage(null);
    const result = await onDeleteFolder(folder.id);
    if (result === "pending_approval") setDeleteMessage(t("explorer.deleteRequestPending"));
  }

  async function handleDeleteDocument(doc: DocumentSummary) {
    const confirmText = documentDeleteRequiresApproval
      ? t("explorer.confirmRequestDeleteDocument", {
          name: formatDocumentTitle(doc, documentTypeById, kennzeichenShowByDefault),
        })
      : t("explorer.confirmDeleteDocument", {
          name: formatDocumentTitle(doc, documentTypeById, kennzeichenShowByDefault),
        });
    if (!window.confirm(confirmText)) return;
    setDeleteMessage(null);
    const result = await onDeleteDocument(doc.id);
    if (result === "pending_approval") setDeleteMessage(t("explorer.deleteRequestPending"));
  }

  async function handleExportFolder(folder: Folder, withAnnotations = false) {
    setFolderExportName(folder.name);
    const job = await exportFolder(
      token,
      folder.id,
      undefined,
      withAnnotations ? "visible" : "none"
    );
    setFolderExportJob(job);
  }

  // Authenticated direct links (post-roadmap phase 29, ADR 0109) - a stable
  // resource ID in the URL plus the normal session/permission-check path
  // (unlike the anonymous, single-document share link, ADR 0047), resolved
  // client-side by DocumentWorkspace.tsx on mount.
  async function handleCopyLink(kind: "document" | "folder", id: string) {
    const url = `${window.location.origin}/?${kind}=${encodeURIComponent(id)}`;
    try {
      await navigator.clipboard.writeText(url);
      setLinkCopyMessage(t("explorer.linkCopied"));
    } catch {
      setLinkCopyMessage(t("explorer.linkCopyError"));
    }
  }

  function openFolderContextMenu(event: ReactMouseEvent, folder: Folder) {
    event.preventDefault();
    contextMenuFolderRef.current = folder.id;
    const isFavorite = favoriteKeys.has(`folder:${folder.id}`);
    setContextMenu({
      ...menuPosition(event),
      items: [
        {
          label: t("explorer.uploadInto", { name: folder.name }),
          onSelect: () => setUploadTarget({ id: folder.id, name: folder.name }),
        },
        // P105-S20 (WCAG 2.5.7): moving without dragging.
        {
          label: t("moveFolder.menu", { name: folder.name }),
          onSelect: () => setMoveTarget(folder),
        },
        {
          label: folderDeleteRequiresApproval
            ? t("explorer.requestDeleteFolder", { name: folder.name })
            : t("explorer.deleteFolder", { name: folder.name }),
          onSelect: () => handleDelete(folder),
        },
        {
          label: isFavorite
            ? t("explorer.removeFavorite", { name: folder.name })
            : t("explorer.addFavorite", { name: folder.name }),
          onSelect: () => toggleFavorite("folder", folder.id),
        },
        {
          label: watchKeys.has(`folder:${folder.id}`)
            ? t("explorer.unwatch", { name: folder.name })
            : t("explorer.watch", { name: folder.name }),
          onSelect: () => toggleWatch("folder", folder.id),
        },
        {
          label: t("explorer.setReminder", { name: folder.name }),
          onSelect: () =>
            setReminderTarget({ objectType: "folder", objectId: folder.id, name: folder.name }),
        },
        {
          label: t("explorer.applyTemplate", { name: folder.name }),
          onSelect: () => setTemplateTarget({ id: folder.id, name: folder.name }),
        },
        {
          label: t("explorer.exportFolder", { name: folder.name }),
          onSelect: () => handleExportFolder(folder),
        },
        {
          label: t("explorer.exportFolderWithAnnotations", { name: folder.name }),
          onSelect: () => handleExportFolder(folder, true),
        },
        {
          label: t("explorer.formLetterFolder", { name: folder.name }),
          onSelect: () => setFormLetterFolder(folder),
        },
        {
          label: t("explorer.copyLink", { name: folder.name }),
          onSelect: () => handleCopyLink("folder", folder.id),
        },
        ...(permissions?.includes("integration.handover")
          ? [{ label: `${t("handover.action")} …`, onSelect: () => setHandoverFolder(folder) }]
          : []),
      ],
    });
    // After the menu is set: the entry is added to this menu, not the last.
    void offerCrossTenantShare(folder);
  }

  function openDocumentContextMenu(event: ReactMouseEvent, doc: DocumentSummary) {
    event.preventDefault();
    const name = formatDocumentTitle(doc, documentTypeById, kennzeichenShowByDefault);
    const isFavorite = favoriteKeys.has(`document:${doc.id}`);
    setContextMenu({
      ...menuPosition(event),
      items: [
        // The preview's actions first (they open the document), then the
        // marking and sharing ones, deleting last.
        { label: t("explorer.openDocument", { name }), onSelect: () => onOpenDocument(doc) },
        ...(onRequestDocumentAction
          ? (
              [
                ["download", "explorer.downloadDocument"],
                ["export", "explorer.exportDocument"],
                ["exportWithAnnotations", "explorer.exportDocumentWithAnnotations"],
                ["formLetter", "explorer.formLetterDocument"],
                ["xdomea", "explorer.xdomeaExportDocument"],
                ["xjustiz", "explorer.xjustizExportDocument"],
              ] as const
            ).map(([action, key]) => ({
              label: t(key, { name }),
              onSelect: () => onRequestDocumentAction(doc, action),
            }))
          : []),
        {
          label: isFavorite
            ? t("explorer.removeFavorite", { name })
            : t("explorer.addFavorite", { name }),
          onSelect: () => toggleFavorite("document", doc.id),
        },
        {
          label: watchKeys.has(`document:${doc.id}`)
            ? t("explorer.unwatch", { name })
            : t("explorer.watch", { name }),
          onSelect: () => toggleWatch("document", doc.id),
        },
        {
          label: t("explorer.setReminder", { name }),
          onSelect: () => setReminderTarget({ objectType: "document", objectId: doc.id, name }),
        },
        {
          label: t("explorer.copyLink", { name }),
          onSelect: () => handleCopyLink("document", doc.id),
        },
        ...(shareLinkEnabled
          ? [
              {
                label: t("explorer.shareLink", { name }),
                onSelect: () => setShareLinkModalDocument(doc),
              },
            ]
          : []),
        {
          label: documentDeleteRequiresApproval
            ? t("explorer.requestDeleteDocument", { name })
            : t("explorer.deleteDocument", { name }),
          onSelect: () => handleDeleteDocument(doc),
        },
      ],
    });
  }

  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const iconBtn =
    "flex h-7 w-7 items-center justify-center rounded-md border border-border bg-hover-bg text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-40";
  const fieldInput =
    "box-border rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";
  const checkbox = "h-4 w-4 rounded border-border accent-accent";

  return (
    <section className="explorer-pane" aria-label={t("explorer.paneLabel")}>
      {viewMode === "list" && (
        <nav className="breadcrumbs" aria-label={t("folderBrowser.breadcrumbLabel")}>
          {trail.map((entry, index) => (
            <span key={entry.id}>
              {index > 0 && <span className="separator"> / </span>}
              <button type="button" onClick={() => onBreadcrumbClick(index)}>
                {entry.name}
              </button>
            </span>
          ))}
          {folderMedium && (
            <span className="ml-2">
              <MediumBadge medium={folderMedium} />
            </span>
          )}
        </nav>
      )}

      <div className="explorer-toolbar">
        {mayWrite && (
          <button
            type="button"
            className={primaryBtn}
            onClick={() => setIsCreatingFolder((v) => !v)}
          >
            {t("explorer.newFolder")}
          </button>
        )}
        {mayWrite && (
          <button type="button" className={primaryBtn} onClick={() => setShowUpload((v) => !v)}>
            {t("explorer.toggleUpload")}
          </button>
        )}
        {!guest && (
          <button
            type="button"
            aria-pressed={showTrash}
            className={`toggle-btn${showTrash ? " view-mode-active" : ""}`}
            onClick={() => setShowTrash((v) => !v)}
          >
            {t("explorer.toggleTrash")}
          </button>
        )}
        <span className="view-mode-toggle" role="group" aria-label={t("explorer.viewModeLabel")}>
          <button
            type="button"
            className={viewMode === "list" ? "view-mode-active" : undefined}
            aria-pressed={viewMode === "list"}
            onClick={() => changeViewMode("list")}
          >
            {t("explorer.viewModeList")}
          </button>
          <button
            type="button"
            className={viewMode === "tree" ? "view-mode-active" : undefined}
            aria-pressed={viewMode === "tree"}
            onClick={() => changeViewMode("tree")}
          >
            {t("explorer.viewModeTree")}
          </button>
        </span>
      </div>

      {isCreatingFolder && templateOnlyHere && (
        <div className="inline-form" role="note">
          <span className="text-sm">{t("explorer.templateOnlyHint")}</span>
          <button
            type="button"
            className={primaryBtn}
            onClick={() => setTemplateTarget({ id: currentFolderId, name: currentFolderName })}
          >
            {t("explorer.applyTemplateHere")}
          </button>
          <button type="button" className={secondaryBtn} onClick={() => setIsCreatingFolder(false)}>
            {t("common.cancel")}
          </button>
        </div>
      )}
      {isCreatingFolder &&
        !templateOnlyHere &&
        !untypedFoldersAllowed &&
        offeredFolderTypes.length === 0 && (
          <p className="text-sm" role="note">
            {t("explorer.noSubfoldersAllowed")}
          </p>
        )}
      {isCreatingFolder &&
        !templateOnlyHere &&
        (untypedFoldersAllowed || offeredFolderTypes.length > 0) && (
          <form
            className="inline-form"
            aria-label={t("explorer.newFolderFormLabel")}
            onSubmit={handleCreateSubmit}
          >
            <input
              className={fieldInput}
              value={newFolderName}
              onChange={(e) => setNewFolderName(e.target.value)}
              placeholder={t("explorer.newFolderPlaceholder")}
              aria-label={t("explorer.newFolderPlaceholder")}
              ref={focusOnMount}
            />
            {offeredFolderTypes.length > 0 && (
              <select
                className={fieldInput}
                aria-label={t("explorer.newFolderObjectTypeLabel")}
                value={newFolderObjectTypeId}
                onChange={(e) => setNewFolderObjectTypeId(e.target.value)}
                required={!untypedFoldersAllowed}
              >
                <option value="" disabled={!untypedFoldersAllowed}>
                  {untypedFoldersAllowed
                    ? t("explorer.newFolderNoObjectType")
                    : t("explorer.newFolderChooseObjectType")}
                </option>
                {offeredFolderTypes.map((ot) => (
                  <option key={ot.id} value={ot.id}>
                    {ot.name}
                  </option>
                ))}
              </select>
            )}
            {(unitRequired || aktenplanUnits.length > 0) && (
              <select
                className={fieldInput}
                aria-label={t("explorer.newFolderUnitLabel")}
                value={newFolderUnitId}
                onChange={(e) => setNewFolderUnitId(e.target.value)}
                required={unitRequired}
              >
                <option value="">
                  {unitRequired ? t("explorer.newFolderChooseUnit") : t("explorer.newFolderNoUnit")}
                </option>
                {aktenplanUnits.map((unit) => (
                  <option key={unit.unit_id} value={unit.unit_id}>
                    {unit.kennzeichen} {unit.title}
                  </option>
                ))}
              </select>
            )}
            <button type="submit" className={primaryBtn}>
              {t("common.create")}
            </button>
            <button
              type="button"
              className={secondaryBtn}
              onClick={() => setIsCreatingFolder(false)}
            >
              {t("common.cancel")}
            </button>
          </form>
        )}

      {showUpload && (
        <UploadForm
          token={token}
          folderId={currentFolderId}
          onUploaded={onUploaded}
          onClose={() => setShowUpload(false)}
        />
      )}

      {uploadTarget && (
        <UploadForm
          token={token}
          folderId={uploadTarget.id}
          targetName={uploadTarget.name}
          onUploaded={onUploaded}
          onClose={() => setUploadTarget(null)}
        />
      )}

      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}

      {deleteMessage && <p className="text-sm opacity-80">{deleteMessage}</p>}

      {templateMessage && (
        <p className="text-sm opacity-80" role="status">
          {templateMessage}
        </p>
      )}

      {linkCopyMessage && <p className="text-sm opacity-80">{linkCopyMessage}</p>}

      {folderExportJob && folderExportJob.status !== "completed" && (
        <p className="text-sm opacity-80" role="status">
          {folderExportJob.status === "failed_permanent"
            ? t("explorer.exportFolderFailed", {
                name: folderExportName ?? "",
                error: folderExportJob.error_message ?? "",
              })
            : t("explorer.exportFolderInProgress", { name: folderExportName ?? "" })}
        </p>
      )}

      {selectedKeys.size > 0 && (
        <div className="explorer-toolbar">
          <span className="text-sm opacity-80">
            {t("bulkEdit.selectedCount", { count: selectedKeys.size })}
          </span>
          <button type="button" className={primaryBtn} onClick={() => setShowBulkEdit(true)}>
            {t("bulkEdit.openButton")}
          </button>
          <button type="button" className={secondaryBtn} onClick={() => setSelectedKeys(new Set())}>
            {t("bulkEdit.clearSelection")}
          </button>
        </div>
      )}

      {favoriteError && (
        <p className="text-danger" role="alert">
          {favoriteError}
        </p>
      )}

      {showTrash ? (
        <>
          {trashError && (
            <p className="text-danger" role="alert">
              {trashError}
            </p>
          )}
          {isTrashLoading ? (
            <p>{t("common.loading")}</p>
          ) : trashDocuments.length === 0 && trashFolders.length === 0 ? (
            <p className="italic opacity-70">{t("explorer.trashEmpty")}</p>
          ) : (
            <ul className="entry-list">
              {trashFolders.map((folder) => (
                <li className="entry-row" key={folder.id}>
                  <span className="entry-name">
                    <FolderClassIcon
                      icon={
                        folder.object_type_id !== null
                          ? folderIconById[folder.object_type_id]
                          : null
                      }
                    />
                    <span>{folder.name}</span>
                  </span>
                  <span className="flex gap-2">
                    <button
                      type="button"
                      className={secondaryBtn}
                      onClick={() => handleRestoreFolder(folder)}
                    >
                      {t("explorer.restoreFolder")}
                    </button>
                  </span>
                </li>
              ))}
              {trashDocuments.map((doc) => (
                <li className="entry-row" key={doc.id}>
                  <span className="entry-name">
                    <DocumentIcon />
                    <span>
                      {formatDocumentTitle(doc, documentTypeById, kennzeichenShowByDefault)}
                    </span>
                  </span>
                  <span className="flex gap-2">
                    <button
                      type="button"
                      className={secondaryBtn}
                      onClick={() => handleRestore(doc)}
                    >
                      {t("explorer.restoreDocument")}
                    </button>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </>
      ) : viewMode === "tree" ? (
        <FolderTree
          token={token}
          rootLabel={trail[0]?.name ?? t("folderBrowser.rootLabel")}
          folderIcons={folderIconById}
          documentTypeById={documentTypeById}
          kennzeichenShowByDefault={kennzeichenShowByDefault}
          onOpenDocument={onOpenDocument}
          onNavigateToFolder={onNavigateToFolder}
          onMoveFolder={onMoveFolder}
          favoriteKeys={favoriteKeys}
          onFolderContextMenu={openFolderContextMenu}
          onDocumentContextMenu={openDocumentContextMenu}
        />
      ) : isLoading ? (
        <p>{t("common.loading")}</p>
      ) : (
        <>
          {folders.length === 0 && documents.length === 0 && (
            <p className="italic opacity-70">{t("folderBrowser.emptyFolder")}</p>
          )}
          <ul className="entry-list">
            {folders.map((folder) => (
              <li
                className={
                  "entry-row" + (dragOverFolderId === folder.id ? " entry-row-drag-over" : "")
                }
                key={folder.id}
                draggable
                onContextMenu={(e) => openFolderContextMenu(e, folder)}
                onDragStart={() => handleFolderDragStart(folder.id)}
                onDragEnd={handleFolderDragEnd}
                onDragOver={(e) => handleFolderDragOver(e, folder.id)}
                onDragLeave={() =>
                  setDragOverFolderId((prev) => (prev === folder.id ? null : prev))
                }
                onDrop={(e) => handleFolderDrop(e, folder.id)}
              >
                <input
                  type="checkbox"
                  className={checkbox}
                  aria-label={t("bulkEdit.selectItem", { name: folder.name })}
                  checked={selectedKeys.has(`folder:${folder.id}`)}
                  onChange={() => toggleSelected("folder", folder.id)}
                />
                {renamingFolderId === folder.id ? (
                  <form
                    className="inline-form"
                    aria-label={t("explorer.renameFolderFormLabel")}
                    onSubmit={(e) => handleRenameSubmit(e, folder.id)}
                  >
                    <input
                      className={fieldInput}
                      value={renameValue}
                      onChange={(e) => setRenameValue(e.target.value)}
                      aria-label={t("explorer.renameFolderFormLabel")}
                      ref={focusOnMount}
                    />
                    <button type="submit" className={primaryBtn}>
                      {t("common.save")}
                    </button>
                    <button
                      type="button"
                      className={secondaryBtn}
                      onClick={() => setRenamingFolderId(null)}
                    >
                      {t("common.cancel")}
                    </button>
                  </form>
                ) : (
                  <>
                    <button
                      type="button"
                      className="entry-name"
                      onClick={() => onOpenFolder(folder)}
                    >
                      {favoriteKeys.has(`folder:${folder.id}`) && (
                        <FavoriteMarker label={t("favorites.markerLabel")} />
                      )}
                      <FolderClassIcon
                        icon={
                          folder.object_type_id !== null
                            ? folderIconById[folder.object_type_id]
                            : null
                        }
                      />
                      <span>
                        {folder.kennzeichen && (
                          <span className="mr-1 opacity-70">{folder.kennzeichen}</span>
                        )}
                        {folder.name}
                      </span>
                    </button>
                    {/* P83-S6: the row's actions show on hover, keyboard focus or
                        touch (globals.css .row-actions) - not three buttons on
                        every row at rest */}
                    <span className="row-actions flex gap-3">
                      <button
                        type="button"
                        className={iconBtn}
                        aria-label={t("explorer.renameFolder", { name: folder.name })}
                        onClick={() => startRename(folder)}
                      >
                        <UiIcon icon={Pencil} />
                      </button>
                      <button
                        type="button"
                        className={iconBtn}
                        aria-label={t("explorer.folderRetention", { name: folder.name })}
                        onClick={() => setRetentionModalFolder(folder)}
                      >
                        <UiIcon icon={Clock} />
                      </button>
                      <button
                        type="button"
                        className={iconBtn}
                        aria-label={t("explorer.handFolderReferences", { name: folder.name })}
                        onClick={() => setHandFolderModalFolder(folder)}
                      >
                        <UiIcon icon={Paperclip} />
                      </button>
                    </span>
                  </>
                )}
              </li>
            ))}
            {documents.map((doc) => (
              <li
                className="entry-row"
                key={doc.id}
                // A hook for scripted checks (scripts/a11y-check.sh, P105-S18).
                data-entry-kind="document"
                onContextMenu={(e) => openDocumentContextMenu(e, doc)}
              >
                <input
                  type="checkbox"
                  className={checkbox}
                  aria-label={t("bulkEdit.selectItem", {
                    name: formatDocumentTitle(doc, documentTypeById, kennzeichenShowByDefault),
                  })}
                  checked={selectedKeys.has(`document:${doc.id}`)}
                  onChange={() => toggleSelected("document", doc.id)}
                />
                <button type="button" className="entry-name" onClick={() => onOpenDocument(doc)}>
                  {favoriteKeys.has(`document:${doc.id}`) && (
                    <FavoriteMarker label={t("favorites.markerLabel")} />
                  )}
                  <DocumentIcon />
                  <span>
                    {formatDocumentTitle(doc, documentTypeById, kennzeichenShowByDefault)}
                  </span>
                  {/* Paper items (P108-S6b): Papier / Hybrid beside the title. */}
                  <MediumBadge medium={doc.medium} />
                </button>
                {(() => {
                  const summary = summaryForVersion(
                    signatureSummaries[doc.id],
                    doc.current_version_number
                  );
                  return summary ? <SignatureBadge summary={summary} /> : null;
                })()}
              </li>
            ))}
          </ul>
        </>
      )}

      {handFolderModalFolder && (
        <HandFolderReferencesModal
          folder={handFolderModalFolder}
          onClose={() => setHandFolderModalFolder(null)}
        />
      )}

      {retentionModalFolder && (
        <FolderRetentionModal
          folder={retentionModalFolder}
          onClose={() => setRetentionModalFolder(null)}
        />
      )}

      {handoverFolder && (
        <HandoverModal
          context={{ kind: "folder", id: handoverFolder.id, name: handoverFolder.name }}
          onClose={() => setHandoverFolder(null)}
        />
      )}
      {formLetterFolder && (
        <FormLetterModal
          context={{
            kind: "folder",
            id: formLetterFolder.id,
            name: formLetterFolder.name,
            folderId: formLetterFolder.id,
          }}
          onClose={() => setFormLetterFolder(null)}
          onDone={() => onUploaded()}
        />
      )}
      {templateTarget && (
        <TemplateApplyModal
          target={templateTarget}
          onApplied={(count) => {
            setTemplateMessage(t("explorer.templateApplied", { count, name: templateTarget.name }));
            setIsCreatingFolder(false);
            onUploaded();
          }}
          onClose={() => setTemplateTarget(null)}
        />
      )}

      {reminderTarget && (
        <ReminderModal
          objectType={reminderTarget.objectType}
          objectId={reminderTarget.objectId}
          objectName={reminderTarget.name}
          onClose={() => setReminderTarget(null)}
        />
      )}

      {crossTenantFolder && (
        <CrossTenantShareModal
          resourceId={crossTenantFolder.id}
          resourceType="folder"
          name={crossTenantFolder.name}
          onClose={() => setCrossTenantFolder(null)}
        />
      )}
      {shareLinkModalDocument && (
        <ShareLinkModal
          documentId={shareLinkModalDocument.id}
          documentTitle={formatDocumentTitle(
            shareLinkModalDocument,
            documentTypeById,
            kennzeichenShowByDefault
          )}
          onClose={() => setShareLinkModalDocument(null)}
        />
      )}

      {showBulkEdit && (
        <BulkEditModal
          token={token}
          items={selectedItems}
          onClose={() => setShowBulkEdit(false)}
          onDone={() => {
            setSelectedKeys(new Set());
            onUploaded();
          }}
        />
      )}

      {contextMenu && (
        <ContextMenu
          x={contextMenu.x}
          y={contextMenu.y}
          items={contextMenu.items}
          onClose={() => setContextMenu(null)}
        />
      )}
      {moveTarget && (
        <MoveFolderModal
          token={token}
          folder={moveTarget}
          onMove={onMoveFolder}
          onClose={() => setMoveTarget(null)}
        />
      )}
    </section>
  );
}
