"use client";

import { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Folder as FolderIcon, TriangleAlert } from "lucide-react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  type Folder,
  type FormLetterContextKind,
  type FormLetterJob,
  type FormLetterRequest,
  type FormLetterSource,
  type FormLetterTemplate,
  type Teamspace,
  createFormLetters,
  getFolder,
  getFormLetterJob,
  listChildFolders,
  listFormLetterTemplates,
  listTeamspaces,
  previewFormLetter,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { UiIcon } from "@/lib/ui-icons";

// „Brief erstellen" (P102-S6, ADR 0277): a letter from a registered template,
// filled from the document, folder or case it is opened on - or a series, one
// letter per document or subfolder of a folder, per row of a CSV list or per
// contact of a teamspace. The preview shows the PDF before anything is filed;
// a series runs in the background and its progress shows here.

type SourceKind = "single" | "documents" | "folders" | "csv" | "contacts";

const POLL_MS = 1500;

// `File.text()` where there is one, a FileReader otherwise (older engines).
function readText(file: File): Promise<string> {
  if (typeof file.text === "function") return file.text();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ""));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(file);
  });
}

export interface FormLetterContext {
  kind: FormLetterContextKind;
  id: string;
  name: string;
  // Where letters go by default: the folder itself, or the document's
  // folder. A case has none - the user picks one.
  folderId: string | null;
}

function FolderChooser({
  token,
  value,
  onChange,
  secondaryBtn,
}: {
  token: string;
  value: string | null;
  onChange: (folder: { id: string; name: string }) => void;
  secondaryBtn: string;
}) {
  const { t } = useI18n();
  const [open, setOpen] = useState(value === null);
  const [path, setPath] = useState<{ id: string; name: string }[]>([
    { id: "root", name: t("formLetter.rootFolder") },
  ]);
  const [children, setChildren] = useState<Folder[] | null>(null);
  const current = path[path.length - 1];

  useEffect(() => {
    if (!open) return;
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
  }, [token, current.id, open]);

  if (!open) {
    return (
      <button type="button" className={secondaryBtn} onClick={() => setOpen(true)}>
        {t("formLetter.changeFolder")}
      </button>
    );
  }
  return (
    <div className="form-letter-chooser" role="group" aria-label={t("formLetter.chooseFolder")}>
      <nav className="form-letter-crumbs" aria-label={t("formLetter.folderPath")}>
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
      {children === null && <p className="text-sm italic opacity-70">{t("preview.loading")}</p>}
      {children?.length === 0 && (
        <p className="text-sm italic opacity-70">{t("formLetter.noSubfolders")}</p>
      )}
      <ul className="form-letter-folder-list">
        {children?.map((folder) => (
          <li key={folder.id}>
            <button
              type="button"
              className="form-letter-folder"
              onClick={() => setPath([...path, { id: folder.id, name: folder.name }])}
            >
              <UiIcon icon={FolderIcon} /> {folder.name}
            </button>
          </li>
        ))}
      </ul>
      {current.id !== "root" && (
        <button
          type="button"
          className={secondaryBtn}
          onClick={() => {
            onChange(current);
            setOpen(false);
          }}
        >
          {t("formLetter.useFolder", { name: current.name })}
        </button>
      )}
    </div>
  );
}

export function FormLetterModal({
  context,
  onClose,
  onDone,
}: {
  context: FormLetterContext;
  onClose: () => void;
  // After letters were filed, so the caller can refresh its list.
  onDone?: (job: FormLetterJob) => void;
}) {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const token = accessToken ?? "";
  const [templates, setTemplates] = useState<FormLetterTemplate[] | null>(null);
  const [templateId, setTemplateId] = useState("");
  const [sourceKind, setSourceKind] = useState<SourceKind>("single");
  const [csvText, setCsvText] = useState<string | null>(null);
  const [csvName, setCsvName] = useState("");
  const [teamspaces, setTeamspaces] = useState<Teamspace[]>([]);
  const [teamspaceId, setTeamspaceId] = useState("");
  const [target, setTarget] = useState<{ id: string; name: string } | null>(null);
  const [output, setOutput] = useState<"pdf" | "docx">("pdf");
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [previewIndex, setPreviewIndex] = useState(0);
  const [previewPage, setPreviewPage] = useState(1);
  const [pageCount, setPageCount] = useState(1);
  const [count, setCount] = useState<number | null>(null);
  const [missing, setMissing] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<FormLetterJob | null>(null);

  useEffect(() => {
    if (!token) return;
    listFormLetterTemplates(token, context.kind)
      .then((loaded) => {
        setTemplates(loaded);
        if (loaded.length === 1) {
          setTemplateId(loaded[0].id);
          setOutput(loaded[0].output_default);
        }
      })
      .catch((err) => {
        setTemplates([]);
        setError(err instanceof ApiError ? err.message : t("formLetter.loadError"));
      });
    listTeamspaces(token)
      .then(setTeamspaces)
      .catch(() => setTeamspaces([]));
  }, [token, context.kind, t]);

  useEffect(() => {
    if (!token || !context.folderId) return;
    getFolder(token, context.folderId)
      .then((folder) => setTarget({ id: folder.id, name: folder.name }))
      .catch(() => setTarget({ id: context.folderId!, name: context.folderId! }));
  }, [token, context.folderId]);

  useEffect(
    () => () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    },
    [previewUrl]
  );

  // A series runs in the background: poll its progress.
  useEffect(() => {
    if (!job || job.status === "completed" || job.status === "failed") return;
    const timer = setTimeout(async () => {
      try {
        const fresh = await getFormLetterJob(token, job.id);
        setJob(fresh);
        if (fresh.status === "completed" || fresh.status === "failed") onDone?.(fresh);
      } catch {
        // keep the last state; the next tick tries again
        setJob({ ...job });
      }
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [job, token, onDone]);

  const template = templates?.find((tpl) => tpl.id === templateId) ?? null;
  const folderOptions = context.folderId !== null;

  const source: FormLetterSource | null = useMemo(() => {
    if (sourceKind === "single") return { kind: "single" };
    if (sourceKind === "documents" || sourceKind === "folders") {
      return {
        kind: "folder",
        folder_id: context.folderId ?? undefined,
        items: sourceKind === "documents" ? "documents" : "folders",
      };
    }
    if (sourceKind === "csv") return csvText ? { kind: "csv", csv: csvText } : null;
    return teamspaceId ? { kind: "contacts", teamspace_id: teamspaceId } : null;
  }, [sourceKind, csvText, teamspaceId, context.folderId]);

  const request: FormLetterRequest | null =
    template && source
      ? {
          template_id: template.id,
          context: { kind: context.kind, id: context.id },
          source,
          target_folder_id: target?.id ?? null,
          output,
        }
      : null;

  function resetPreview() {
    setPreviewUrl(null);
    setCount(null);
    setMissing([]);
    setPreviewIndex(0);
    setPreviewPage(1);
    setPageCount(1);
  }

  // The preview is a page image: an embedded PDF doesn't show in every
  // browser. „Als PDF öffnen" gets the real PDF.
  async function showPreview(index: number, page = 1) {
    if (!request) return;
    setBusy(true);
    setError(null);
    try {
      const result = await previewFormLetter(token, request, index, page);
      setPreviewUrl(URL.createObjectURL(result.blob));
      setCount(result.count);
      setMissing(result.missing);
      setPreviewIndex(index);
      setPreviewPage(page);
      setPageCount(result.pages ?? 1);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("formLetter.previewError"));
    } finally {
      setBusy(false);
    }
  }

  async function openPdf() {
    if (!request) return;
    try {
      const result = await previewFormLetter(token, request, previewIndex);
      window.open(URL.createObjectURL(result.blob), "_blank", "noopener");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("formLetter.previewError"));
    }
  }

  async function create() {
    if (!request) return;
    setBusy(true);
    setError(null);
    try {
      const started = await createFormLetters(token, request);
      setJob(started);
      if (started.status === "completed" || started.status === "failed") onDone?.(started);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("formLetter.createError"));
    } finally {
      setBusy(false);
    }
  }

  async function readCsv(file: File | undefined) {
    resetPreview();
    if (!file) {
      setCsvText(null);
      setCsvName("");
      return;
    }
    setCsvName(file.name);
    setCsvText(await readText(file));
  }

  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const fieldInput =
    "box-border w-full rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";

  const needsTarget = !target;
  const finished = job && (job.status === "completed" || job.status === "failed");
  const sources: [SourceKind, string][] = [
    ["single", t("formLetter.sourceSingle")],
    ...(folderOptions
      ? ([
          ["documents", t("formLetter.sourceDocuments")],
          ["folders", t("formLetter.sourceFolders")],
        ] as [SourceKind, string][])
      : []),
    ["csv", t("formLetter.sourceCsv")],
    ["contacts", t("formLetter.sourceContacts")],
  ];

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-content modal-content-wide form-letter-modal"
        role="dialog"
        aria-modal="true"
        aria-label={t("formLetter.title", { name: context.name })}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <h2 className="m-0 text-base">{t("formLetter.title", { name: context.name })}</h2>
          <button
            type="button"
            className="modal-close"
            aria-label={t("upload.close")}
            onClick={onClose}
          >
            ×
          </button>
        </div>

        {templates?.length === 0 && !error && (
          <p className="italic opacity-70">{t("formLetter.noTemplates")}</p>
        )}

        {job ? (
          <div className="form-letter-result" role="status">
            {!finished && (
              <>
                <p className="m-0">
                  {t("formLetter.progress", { done: job.done, total: job.total })}
                </p>
                <progress max={job.total} value={job.done} className="form-letter-progress" />
              </>
            )}
            {finished && (
              <p className="m-0">
                {job.document_ids.length === 1
                  ? t("formLetter.doneOne", { folder: target?.name ?? "" })
                  : t("formLetter.doneMany", {
                      count: job.document_ids.length,
                      folder: target?.name ?? "",
                    })}
              </p>
            )}
            {job.errors.length > 0 && (
              <div className="text-danger">
                <p className="m-0">
                  <UiIcon icon={TriangleAlert} />{" "}
                  {t("formLetter.failedCount", { count: job.errors.length })}
                </p>
                <ul className="m-0 pl-5 text-sm">
                  {job.errors.slice(0, 10).map((e, i) => (
                    <li key={i}>
                      {e.title ? `${e.title}: ` : ""}
                      {e.error}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <button type="button" className={primaryBtn} onClick={onClose}>
              {t("formLetter.close")}
            </button>
          </div>
        ) : (
          templates &&
          templates.length > 0 && (
            <div className="form-letter-layout">
              <div className="form-letter-form">
                <label>
                  {t("formLetter.template")}
                  <select
                    className={fieldInput}
                    value={templateId}
                    onChange={(e) => {
                      setTemplateId(e.target.value);
                      const chosen = templates.find((tpl) => tpl.id === e.target.value);
                      if (chosen) setOutput(chosen.output_default);
                      resetPreview();
                    }}
                  >
                    <option value="">{t("formLetter.templateChoose")}</option>
                    {templates.map((tpl) => (
                      <option key={tpl.id} value={tpl.id}>
                        {tpl.name}
                      </option>
                    ))}
                  </select>
                </label>
                {template?.description && (
                  <p className="m-0 text-sm opacity-80">{template.description}</p>
                )}

                <fieldset className="form-letter-sources">
                  <legend>{t("formLetter.letters")}</legend>
                  {sources.map(([value, label]) => (
                    <label key={value} className="checkbox-label">
                      <input
                        type="radio"
                        name="form-letter-source"
                        checked={sourceKind === value}
                        onChange={() => {
                          setSourceKind(value);
                          resetPreview();
                        }}
                      />
                      {label}
                    </label>
                  ))}
                </fieldset>

                {sourceKind === "csv" && (
                  <label>
                    {t("formLetter.csvFile")}
                    <input
                      type="file"
                      accept=".csv,text/csv,text/plain"
                      onChange={(e) => void readCsv(e.target.files?.[0])}
                    />
                    <span className="block text-xs opacity-70">
                      {csvName || t("formLetter.csvHint")}
                    </span>
                  </label>
                )}
                {sourceKind === "contacts" && (
                  <label>
                    {t("formLetter.teamspace")}
                    <select
                      className={fieldInput}
                      value={teamspaceId}
                      onChange={(e) => {
                        setTeamspaceId(e.target.value);
                        resetPreview();
                      }}
                    >
                      <option value="">{t("formLetter.teamspaceChoose")}</option>
                      {teamspaces.map((ts) => (
                        <option key={ts.id} value={ts.id}>
                          {ts.name}
                        </option>
                      ))}
                    </select>
                  </label>
                )}

                <div>
                  <span className="block">{t("formLetter.target")}</span>
                  <span className="form-letter-target">
                    <UiIcon icon={FolderIcon} /> {target ? target.name : t("formLetter.targetNone")}
                  </span>
                  <FolderChooser
                    token={token}
                    value={target?.id ?? null}
                    onChange={setTarget}
                    secondaryBtn={secondaryBtn}
                  />
                </div>

                <fieldset className="form-letter-sources">
                  <legend>{t("formLetter.format")}</legend>
                  {(["pdf", "docx"] as const).map((value) => (
                    <label key={value} className="checkbox-label">
                      <input
                        type="radio"
                        name="form-letter-output"
                        checked={output === value}
                        onChange={() => setOutput(value)}
                      />
                      {value === "pdf" ? t("formLetter.formatPdf") : t("formLetter.formatDocx")}
                    </label>
                  ))}
                </fieldset>

                {error && (
                  <p className="text-danger" role="alert">
                    {error}
                  </p>
                )}
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    className={secondaryBtn}
                    disabled={!request || busy}
                    onClick={() => showPreview(0)}
                  >
                    {t("formLetter.preview")}
                  </button>
                  <button
                    type="button"
                    className={primaryBtn}
                    disabled={!request || busy || needsTarget}
                    onClick={create}
                    title={needsTarget ? t("formLetter.targetNone") : undefined}
                  >
                    {count && count > 1
                      ? t("formLetter.createMany", { count })
                      : t("formLetter.createOne")}
                  </button>
                </div>
              </div>

              <div className="form-letter-preview">
                {previewUrl ? (
                  <>
                    {count !== null && count > 1 && (
                      <div className="form-letter-pager">
                        <button
                          type="button"
                          className={secondaryBtn}
                          aria-label={t("formLetter.previousLetter")}
                          disabled={busy || previewIndex === 0}
                          onClick={() => showPreview(previewIndex - 1)}
                        >
                          <UiIcon icon={ChevronLeft} />
                        </button>
                        <span className="text-sm">
                          {t("formLetter.letterOf", { current: previewIndex + 1, total: count })}
                        </span>
                        <button
                          type="button"
                          className={secondaryBtn}
                          aria-label={t("formLetter.nextLetter")}
                          disabled={busy || previewIndex >= count - 1}
                          onClick={() => showPreview(previewIndex + 1)}
                        >
                          <UiIcon icon={ChevronRight} />
                        </button>
                      </div>
                    )}
                    {missing.length > 0 && (
                      <p className="form-letter-missing" role="status">
                        <UiIcon icon={TriangleAlert} />{" "}
                        {t("formLetter.missing", { fields: missing.join(", ") })}
                      </p>
                    )}
                    {/* eslint-disable-next-line @next/next/no-img-element -- a blob URL */}
                    <img
                      src={previewUrl}
                      alt={t("formLetter.previewTitle")}
                      className="form-letter-page"
                    />
                    <div className="form-letter-pager">
                      {pageCount > 1 && (
                        <>
                          <button
                            type="button"
                            className={secondaryBtn}
                            aria-label={t("formLetter.previousPage")}
                            disabled={busy || previewPage <= 1}
                            onClick={() => showPreview(previewIndex, previewPage - 1)}
                          >
                            <UiIcon icon={ChevronLeft} />
                          </button>
                          <span className="text-sm">
                            {t("formLetter.pageOf", { current: previewPage, total: pageCount })}
                          </span>
                          <button
                            type="button"
                            className={secondaryBtn}
                            aria-label={t("formLetter.nextPage")}
                            disabled={busy || previewPage >= pageCount}
                            onClick={() => showPreview(previewIndex, previewPage + 1)}
                          >
                            <UiIcon icon={ChevronRight} />
                          </button>
                        </>
                      )}
                      <button type="button" className="anno-link" onClick={openPdf}>
                        {t("formLetter.openPdf")}
                      </button>
                    </div>
                  </>
                ) : (
                  <p className="text-sm italic opacity-70">{t("formLetter.previewHint")}</p>
                )}
              </div>
            </div>
          )
        )}
      </div>
    </div>
  );
}
