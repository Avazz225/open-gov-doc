"use client";

import { useEffect, useState } from "react";
import { Folder as FolderIcon } from "lucide-react";
import { useI18n } from "@/i18n";
import { listChildFolders, type Folder } from "@/lib/api";
import { UiIcon } from "@/lib/ui-icons";
import { ModalDialog } from "./ModalDialog";

// „Verschieben nach …" (P105-S20, ADR 0286 Decision 3, WCAG 2.5.7): moving a
// folder without dragging it. The target is chosen by walking the folder
// tree with buttons; the folder itself and everything below it can't be
// chosen. The same move as a drop in the explorer or the folder tree.
export function MoveFolderModal({
  token,
  folder,
  onMove,
  onClose,
}: {
  token: string;
  folder: { id: string; name: string; parent_id?: string | null };
  onMove: (folderId: string, newParentId: string) => Promise<boolean>;
  onClose: () => void;
}) {
  const { t } = useI18n();
  const [path, setPath] = useState<{ id: string; name: string }[]>([
    { id: "root", name: t("moveFolder.root") },
  ]);
  const [children, setChildren] = useState<Folder[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const current = path[path.length - 1];

  useEffect(() => {
    let cancelled = false;
    setChildren(null);
    listChildFolders(token, current.id)
      .then((folders) => {
        if (!cancelled) setChildren(folders.filter((f) => !f.deleted_at));
      })
      .catch(() => {
        if (!cancelled) setChildren([]);
      });
    return () => {
      cancelled = true;
    };
  }, [token, current.id]);

  const isCurrentParent = current.id === (folder.parent_id ?? "root");
  const heading = t("moveFolder.heading", { name: folder.name });

  async function move() {
    setBusy(true);
    setError(null);
    const ok = await onMove(folder.id, current.id);
    setBusy(false);
    if (ok) onClose();
    else setError(t("explorer.moveFolderError"));
  }

  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";

  return (
    <ModalDialog label={heading} onClose={onClose}>
      <div className="modal-header">
        <h2 className="m-0 text-base">{heading}</h2>
        <button
          type="button"
          className="modal-close"
          aria-label={t("common.close")}
          onClick={onClose}
        >
          ×
        </button>
      </div>
      <p className="text-sm opacity-80">{t("moveFolder.hint")}</p>
      <nav className="form-letter-crumbs" aria-label={t("moveFolder.path")}>
        {path.map((step, index) => (
          <button
            key={step.id}
            type="button"
            className="anno-link"
            onClick={() => setPath(path.slice(0, index + 1))}
            aria-current={index === path.length - 1 ? "location" : undefined}
          >
            {step.name}
          </button>
        ))}
      </nav>
      {children === null && <p className="text-sm italic opacity-70">{t("common.loading")}</p>}
      {children?.length === 0 && (
        <p className="text-sm italic opacity-70">{t("moveFolder.noSubfolders")}</p>
      )}
      <ul className="form-letter-folder-list" aria-label={t("moveFolder.subfolders")}>
        {children
          ?.filter((child) => child.id !== folder.id)
          .map((child) => (
            <li key={child.id}>
              <button
                type="button"
                className="form-letter-folder"
                onClick={() => setPath([...path, { id: child.id, name: child.name }])}
              >
                <UiIcon icon={FolderIcon} /> {child.name}
              </button>
            </li>
          ))}
      </ul>
      {error && (
        <p className="text-sm text-danger" role="alert">
          {error}
        </p>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <button
          type="button"
          className={primaryBtn}
          disabled={busy || isCurrentParent}
          onClick={move}
        >
          {t("moveFolder.moveHere", { name: current.name })}
        </button>
        <button type="button" className={secondaryBtn} onClick={onClose}>
          {t("common.cancel")}
        </button>
      </div>
      {isCurrentParent && (
        <p className="text-sm opacity-70" role="status">
          {t("moveFolder.alreadyHere")}
        </p>
      )}
    </ModalDialog>
  );
}
