"use client";

import { useEffect, useState, type DragEvent, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import { ModalDialog } from "./ModalDialog";
import { ChoiceField, type ChoiceValue } from "./ChoiceField";
import { ContactField } from "./ContactField";
import { LocationSelect } from "./PaperSection";
import {
  type BatchSplitMode,
  type LayoutData,
  type ObjectType,
  downloadSeparatorSheet,
  getObjectTypeLayout,
  getStorageQuotaForFolder,
  listObjectTypes,
  uploadDocument,
  createPaperDocument,
} from "@/lib/api";
import { ApiError } from "@/lib/auth-context";
import { allowedSubset, useAllowedChildren } from "@/lib/structure";
import type { StorageQuotaInfo } from "@/lib/api";
import { ComputedField } from "./ComputedField";
import { useComputedPreview } from "@/lib/computed";
import { LayoutFormFields } from "./LayoutFormFields";
import { BatchSplitProgress } from "./BatchSplitProgress";

// Batch scanning (P103-S2b, ADR 0281): formats ocr-service can page through.
function isScanFile(file: File | null): boolean {
  if (!file) return false;
  const name = file.name.toLowerCase();
  return (
    file.type === "application/pdf" ||
    file.type === "image/tiff" ||
    name.endsWith(".pdf") ||
    name.endsWith(".tif") ||
    name.endsWith(".tiff")
  );
}

function attributeInputType(attrType: string | undefined): string {
  if (attrType === "integer" || attrType === "decimal") return "number";
  if (attrType === "date") return "date";
  return "text";
}

// Since P5b-S4, a document class can be selected for the first time during
// upload - previously the upload dialog didn't know about object types at
// all, only file/title. The attribute fields of the selected class are
// arranged via that class's "upload" form layout (2.2b), analogous to
// MetadataPanel (display) and SearchPane (search) - the same object-type
// hierarchy check (2.2a) as before is still handled server-side by the
// Document Service; this UI does not duplicate it.
//
// Since P5d-S2, a real modal dialog (user feedback) instead of a form shown
// inline in `ExplorerPane` - it additionally accepts drag-and-drop of files
// onto the entire dialog area, not just onto the `<input type="file">`.
// Reuses the already-existing but previously unused `.modal-backdrop`/
// `.modal-content` classes.
export function UploadForm({
  token,
  folderId,
  targetName,
  onUploaded,
  onClose,
}: {
  token: string;
  folderId: string;
  // Set when uploading into another folder than the one shown (right-click,
  // P91-S4) - named in the heading so the target is never a surprise.
  targetName?: string;
  onUploaded: () => void;
  onClose: () => void;
}) {
  const { t } = useI18n();
  const [file, setFile] = useState<File | null>(null);
  // A paper item (P108-S6b, ADR 0292): registered without a file, with the
  // place its paper lies.
  const [paper, setPaper] = useState(false);
  const [locationKey, setLocationKey] = useState("");
  // Optional detached signature of the file (P92-S4): uploaded right after
  // it, as its signature document.
  const [signatureFile, setSignatureFile] = useState<File | null>(null);
  const [showSignatureField, setShowSignatureField] = useState(false);
  const [title, setTitle] = useState("");
  const [objectTypes, setObjectTypes] = useState<ObjectType[]>([]);
  const [objectTypeId, setObjectTypeId] = useState("");
  const [layout, setLayout] = useState<LayoutData | null>(null);
  const [values, setValues] = useState<Record<string, ChoiceValue>>({});
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [isDragOver, setIsDragOver] = useState(false);
  // Draft / pre-registration lifecycle (post-roadmap phase 31 session 2,
  // ADR 0113) - opt-in, defaults to off so the reference number is still
  // assigned immediately unless a user deliberately chooses otherwise.
  const [draft, setDraft] = useState(false);
  // Batch scanning (P103-S2b): split the scan into its documents.
  const [batchSplit, setBatchSplit] = useState(false);
  const [batchMode, setBatchMode] = useState<BatchSplitMode>("simplex");
  const [splittingId, setSplittingId] = useState<string | null>(null);
  // Storage quota of the target's area (P102-S7, ADR 0278): a notice from the
  // warning threshold on, the reason when it is full.
  const [quota, setQuota] = useState<StorageQuotaInfo | null>(null);

  useEffect(() => {
    if (!token || !folderId) return;
    let cancelled = false;
    getStorageQuotaForFolder(token, folderId)
      .then((info) => {
        if (!cancelled) setQuota(info);
      })
      .catch(() => {
        if (!cancelled) setQuota(null);
      });
    return () => {
      cancelled = true;
    };
  }, [token, folderId]);

  useEffect(() => {
    if (!token) return;
    listObjectTypes(token, "document")
      .then(setObjectTypes)
      .catch(() => setObjectTypes([]));
  }, [token]);

  // Filing structure (P91-S3, ADR 0255): only the document types this
  // folder admits, the folder class's default preselected, "ohne Objekttyp"
  // only where untyped documents are allowed. The server checks either way.
  const allowed = useAllowedChildren(token, folderId);
  const offeredTypes = allowedSubset(objectTypes, allowed?.document_types);
  const untypedAllowed = allowed?.untyped_documents ?? true;
  const defaultTypeName = allowed?.default_document_type ?? null;
  useEffect(() => {
    if (!defaultTypeName) return;
    const match = objectTypes.find((ot) => ot.name === defaultTypeName);
    if (match) setObjectTypeId((current) => current || String(match.id));
  }, [defaultTypeName, objectTypes]);

  const selectedObjectType = objectTypes.find((ot) => String(ot.id) === objectTypeId);
  // Computed attributes (P102-S4, ADR 0276): previewed while typing.
  const computedPreview = useComputedPreview(token, selectedObjectType, values);
  const heading = targetName
    ? t("upload.formLabelInto", { name: targetName })
    : t("upload.formLabel");

  useEffect(() => {
    if (!token || !selectedObjectType) {
      setLayout(null);
      return;
    }
    getObjectTypeLayout(token, selectedObjectType.id, "upload")
      .then(setLayout)
      .catch(() => setLayout(null));
  }, [token, selectedObjectType]);

  function handleObjectTypeChange(value: string) {
    setObjectTypeId(value);
    setValues({});
  }

  // Only where untyped documents may go: the parts come without a type.
  const canSplit = isScanFile(file) && untypedAllowed && !signatureFile;
  const splitting = batchSplit && canSplit && !paper;

  async function openSeparatorSheet() {
    try {
      const blob = await downloadSeparatorSheet(token);
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("upload.error"));
    }
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (paper) {
      if (!title.trim()) return;
      setError(null);
      setSubmitting(true);
      try {
        await createPaperDocument(token, {
          title: title.trim(),
          folderId,
          objectTypeId: selectedObjectType?.id,
          attributes: selectedObjectType ? values : undefined,
          locationKey: locationKey || null,
          draft,
        });
        onUploaded();
        onClose();
      } catch (err) {
        setError(err instanceof ApiError ? err.message : t("upload.error"));
      } finally {
        setSubmitting(false);
      }
      return;
    }
    if (!file) return;
    setError(null);
    setSubmitting(true);
    try {
      if (splitting) {
        // The parts become their own documents; the dialog stays open and
        // shows the split.
        const scan = await uploadDocument(token, {
          file,
          title: title || file.name.replace(/\.[^.]+$/, ""),
          folderId,
          batchSplit: batchMode,
        });
        onUploaded();
        setSplittingId(scan.id);
        return;
      }
      const created = await uploadDocument(token, {
        file,
        title: title || file.name,
        folderId,
        objectTypeId: selectedObjectType?.id,
        attributes: selectedObjectType ? values : undefined,
        draft,
      });
      if (signatureFile) {
        try {
          await uploadDocument(token, {
            file: signatureFile,
            title: signatureFile.name,
            folderId,
            signs: { documentId: created.id, versionNumber: created.current_version_number },
          });
        } catch (err) {
          // The document is filed; only its signature file failed - say so
          // instead of pretending the whole upload failed.
          onUploaded();
          setError(
            t("upload.signatureError", {
              reason: err instanceof ApiError ? err.message : t("upload.error"),
            })
          );
          return;
        }
      }
      setFile(null);
      setSignatureFile(null);
      setTitle("");
      setObjectTypeId("");
      setValues({});
      setDraft(false);
      onUploaded();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("upload.error"));
    } finally {
      setSubmitting(false);
    }
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setIsDragOver(true);
  }

  function handleDragLeave(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setIsDragOver(false);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setIsDragOver(false);
    const dropped = event.dataTransfer.files?.[0];
    if (dropped) setFile(dropped);
  }

  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const fieldInput =
    "box-border rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";
  const checkbox = "h-4 w-4 rounded border-border accent-accent";
  const fileInput =
    "text-sm file:mr-2 file:rounded-md file:border file:border-border file:bg-hover-bg file:px-3 file:py-1.5 file:text-sm file:text-fg file:transition-colors hover:file:bg-accent-bg";

  return (
    <ModalDialog
      label={heading}
      className={`modal-content modal-content-wide upload-dropzone ${
        isDragOver ? "upload-dropzone-active" : ""
      }`}
      onClose={onClose}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
    >
      <div className="modal-header">
        <h2 className="m-0 text-base">{heading}</h2>
        <button
          type="button"
          className="modal-close"
          aria-label={t("upload.close")}
          onClick={onClose}
        >
          ×
        </button>
      </div>
      <p className="italic opacity-70">{t("upload.dropHint")}</p>

      {quota && quota.level > 0 && (
        <p
          className={`upload-quota-notice${quota.level === 2 ? " upload-quota-full" : ""}`}
          role="status"
        >
          {quota.level === 2
            ? t("upload.quotaFull", { area: quota.label })
            : t("upload.quotaWarning", {
                area: quota.label,
                percent: Math.round(quota.percent),
              })}
        </p>
      )}
      <form onSubmit={handleSubmit} aria-label={t("upload.formLabel")}>
        <label className="upload-paper-toggle flex items-center gap-2">
          <input
            type="checkbox"
            className={checkbox}
            checked={paper}
            onChange={(e) => setPaper(e.target.checked)}
          />
          {t("paper.uploadToggle")}
        </label>
        {paper ? (
          <>
            <p className="m-0 text-sm opacity-70">{t("paper.uploadHint")}</p>
            <LocationSelect
              token={token}
              value={locationKey}
              onChange={setLocationKey}
              fieldInput={fieldInput}
            />
          </>
        ) : (
          <>
            <input
              type="file"
              className={fileInput}
              aria-label={t("upload.fileLabel")}
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              required
            />
            {file && <p className="upload-selected-file">{file.name}</p>}
          </>
        )}
        {splitting || paper ? null : showSignatureField ? (
          <div className="upload-signature flex flex-col gap-1">
            <label className="flex flex-col gap-1">
              {t("upload.signatureLabel")}
              <input
                type="file"
                className={fileInput}
                accept=".p7s,application/pkcs7-signature"
                onChange={(e) => setSignatureFile(e.target.files?.[0] ?? null)}
              />
            </label>
            <span className="text-xs opacity-70">{t("upload.signatureHint")}</span>
          </div>
        ) : (
          <button
            type="button"
            className="self-start border-0 bg-transparent p-0 text-left text-sm text-accent underline"
            onClick={() => setShowSignatureField(true)}
          >
            {t("upload.signatureAdd")}
          </button>
        )}
        <input
          type="text"
          className={fieldInput}
          placeholder={paper ? t("paper.titlePlaceholder") : t("upload.titlePlaceholder")}
          aria-label={paper ? t("paper.titlePlaceholder") : undefined}
          value={title}
          required={paper}
          onChange={(e) => setTitle(e.target.value)}
        />
        {canSplit && !paper && (
          // min-w-0: a fieldset is otherwise at least as wide as its content.
          <fieldset className="upload-batch-split flex min-w-0 flex-col gap-1 rounded-md border border-border p-2">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                className={checkbox}
                checked={batchSplit}
                onChange={(e) => setBatchSplit(e.target.checked)}
              />
              {t("batchSplit.label")}
            </label>
            {batchSplit && (
              <>
                <label className="flex flex-col gap-1">
                  {t("batchSplit.modeLabel")}
                  <select
                    className={`${fieldInput} w-full max-w-full`}
                    value={batchMode}
                    onChange={(e) => setBatchMode(e.target.value as BatchSplitMode)}
                  >
                    <option value="simplex">{t("batchSplit.modes.simplex")}</option>
                    <option value="duplex">{t("batchSplit.modes.duplex")}</option>
                    <option value="separator">{t("batchSplit.modes.separator")}</option>
                  </select>
                </label>
                <p className="m-0 text-xs opacity-70">{t("batchSplit.hint")}</p>
                <button
                  type="button"
                  className="self-start border-0 bg-transparent p-0 text-left text-sm text-accent underline"
                  onClick={openSeparatorSheet}
                >
                  {t("batchSplit.separatorSheet")}
                </button>
              </>
            )}
          </fieldset>
        )}
        {!splitting && (
          <label>
            {t("upload.objectTypeLabel")}
            <select
              className={fieldInput}
              value={objectTypeId}
              onChange={(e) => handleObjectTypeChange(e.target.value)}
            >
              {(untypedAllowed || !objectTypeId) && (
                <option value="" disabled={!untypedAllowed}>
                  {untypedAllowed ? t("upload.noObjectType") : t("upload.chooseObjectType")}
                </option>
              )}
              {offeredTypes.map((ot) => (
                <option key={ot.id} value={ot.id}>
                  {ot.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {allowed && !untypedAllowed && offeredTypes.length === 0 && (
          <p className="text-sm" role="note">
            {t("upload.noDocumentsAllowed")}
          </p>
        )}

        {!splitting && (
          <label className="upload-draft-toggle">
            <input
              type="checkbox"
              className={checkbox}
              checked={draft}
              onChange={(e) => setDraft(e.target.checked)}
            />
            {t("upload.draftLabel")}
          </label>
        )}
        {!splitting && draft && <p className="italic opacity-70">{t("upload.draftHint")}</p>}

        {!splitting && selectedObjectType && layout && (
          <LayoutFormFields
            layout={layout}
            renderField={(field) => {
              const attribute = selectedObjectType.attributes.find(
                (a) => a.name === field.attribute
              );
              if (typeof attribute?.computed === "string") {
                return (
                  <ComputedField
                    label={field.label}
                    value={computedPreview?.[field.attribute]}
                    expression={attribute.computed}
                    type={attribute.type}
                    fieldInput={fieldInput}
                  />
                );
              }
              if (attribute?.type === "contact") {
                return (
                  <ContactField
                    token={token}
                    attribute={attribute}
                    label={field.label}
                    required={field.required}
                    value={values[field.attribute]}
                    onChange={(value) =>
                      setValues((prev) => ({ ...prev, [field.attribute]: value }))
                    }
                    fieldInput={fieldInput}
                  />
                );
              }
              if (attribute?.type === "choice") {
                return (
                  <ChoiceField
                    token={token}
                    attribute={attribute}
                    label={field.label}
                    required={field.required}
                    value={values[field.attribute]}
                    onChange={(value) =>
                      setValues((prev) => ({ ...prev, [field.attribute]: value }))
                    }
                    fieldInput={fieldInput}
                  />
                );
              }
              return (
                <label>
                  {field.label}
                  {field.required ? " *" : ""}
                  <input
                    type={attributeInputType(attribute?.type)}
                    className={fieldInput}
                    value={String(values[field.attribute] ?? "")}
                    required={field.required}
                    onChange={(e) =>
                      setValues((prev) => ({ ...prev, [field.attribute]: e.target.value }))
                    }
                  />
                </label>
              );
            }}
          />
        )}

        {splittingId && (
          <BatchSplitProgress token={token} documentId={splittingId} onFinished={onUploaded} />
        )}
        <div className="flex gap-3">
          <button
            type="submit"
            className={primaryBtn}
            disabled={
              !file ||
              submitting ||
              splittingId !== null ||
              (!untypedAllowed && !objectTypeId && !splitting)
            }
          >
            {submitting ? t("upload.submitting") : t("upload.submit")}
          </button>
          <button type="button" className={secondaryBtn} onClick={onClose}>
            {splittingId ? t("batchSplit.close") : t("common.cancel")}
          </button>
        </div>
        {error && (
          <p className="text-danger" role="alert">
            {error}
          </p>
        )}
      </form>
    </ModalDialog>
  );
}
