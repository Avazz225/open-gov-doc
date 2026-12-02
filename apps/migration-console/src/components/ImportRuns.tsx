"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  createImportRun,
  deleteImportRun,
  discardImportRun,
  getImportReport,
  getImportReportCsv,
  listImportConnections,
  listImportItems,
  listImportMappings,
  listImportRuns,
  startImportRun,
  uploadImportZip,
  type ImportConnection,
  type ImportItem,
  type ImportMapping,
  type ImportMode,
  type ImportReport,
  type ImportRun,
  type ImportSourceKind,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import {
  card,
  dangerBtn,
  fieldInput,
  fieldLabel,
  formatBytes,
  itemBadgeClass,
  primaryBtn,
  secondaryBtn,
  stateBadgeClass,
  sum,
  td,
  th,
} from "./importStyles";

// Import runs (P105-S6, ADR 0283): the list with live progress, a form for a
// new run (mounted share, ZIP, CMIS), and a run's detail - counts, what it
// found, the actions its state allows, the reconciliation report.
const BUSY = new Set(["queued", "running", "awaiting_approval", "discarding"]);
const POLL_MS = 3_000;
const PROBLEM_PAGE = 50;

function useLabel(prefix: string) {
  const { t } = useI18n();
  return (value: string) => {
    const key = `${prefix}.${value}`;
    const label = t(key);
    return label === key ? value : label;
  };
}

function progress(run: ImportRun): { done: number; total: number } {
  const documents = run.counts?.documents ?? {};
  const total = sum(documents);
  const done = (documents.loaded ?? 0) + (documents.unchanged ?? 0) + (documents.valid ?? 0);
  return { done, total };
}

function ProgressBar({ done, total, label }: { done: number; total: number; label: string }) {
  const percent = total ? Math.round((done / total) * 100) : 0;
  return (
    <div className="min-w-[8rem]">
      <div
        className="h-2 w-full overflow-hidden rounded-full bg-hover-bg"
        role="progressbar"
        aria-valuenow={percent}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={label}
      >
        <div className="h-full bg-accent transition-all" style={{ width: `${percent}%` }} />
      </div>
      <span className="text-xs opacity-80">
        {done} / {total}
      </span>
    </div>
  );
}

export function ImportRuns() {
  const { accessToken } = useAuth();
  const { t, locale } = useI18n();
  const stateLabel = useLabel("imports.state");
  const modeLabel = useLabel("imports.mode");
  const kindLabel = useLabel("imports.kind");
  const [runs, setRuns] = useState<ImportRun[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);

  const reload = useCallback(() => {
    if (!accessToken) return;
    listImportRuns(accessToken)
      .then((found) => {
        setRuns(found);
        setError(null);
      })
      .catch((err) =>
        setError(err instanceof ApiError && err.status === 403 ? t("imports.forbidden") : t("common.loadError"))
      );
  }, [accessToken, t]);

  useEffect(reload, [reload]);
  const anyBusy = runs.some((run) => BUSY.has(run.state));
  useEffect(() => {
    if (!anyBusy) return;
    const interval = setInterval(reload, POLL_MS);
    return () => clearInterval(interval);
  }, [anyBusy, reload]);

  const selected = runs.find((run) => run.id === selectedId) ?? null;

  return (
    <section>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <p className="m-0 max-w-[70ch] text-sm opacity-80">{t("imports.hint")}</p>
        <button type="button" onClick={() => setShowForm((v) => !v)} className={primaryBtn}>
          {t("imports.newButton")}
        </button>
      </div>
      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}
      {showForm && (
        <ImportRunForm
          runs={runs}
          onCancel={() => setShowForm(false)}
          onCreated={(run) => {
            setShowForm(false);
            setSelectedId(run.id);
            reload();
          }}
        />
      )}

      {runs.length === 0 ? (
        <p className="italic opacity-70">{t("imports.empty")}</p>
      ) : (
        <div
          className="dms-scroll-x mb-6"
          // P105-S22 (WCAG 2.1.1): a scrolling box is reachable and named.
          role="group"
          aria-label={t("common.scrollRegion")}
          tabIndex={0}
        >
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <th className={th}>{t("imports.nameColumn")}</th>
                <th className={th}>{t("imports.sourceColumn")}</th>
                <th className={th}>{t("imports.modeColumn")}</th>
                <th className={th}>{t("imports.stateColumn")}</th>
                <th className={th}>{t("imports.progressColumn")}</th>
                <th className={th}>{t("imports.createdColumn")}</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => {
                const { done, total } = progress(run);
                const active = run.id === selectedId;
                return (
                  <tr
                    key={run.id}
                    className={active ? "bg-accent-bg" : "cursor-pointer hover:bg-hover-bg"}
                    onClick={() => setSelectedId(active ? null : run.id)}
                  >
                    <td className={td}>
                      <button
                        type="button"
                        className="border-0 bg-transparent p-0 text-left font-semibold text-fg underline-offset-2 hover:underline"
                        aria-expanded={active}
                        onClick={(event) => {
                          event.stopPropagation();
                          setSelectedId(active ? null : run.id);
                        }}
                      >
                        {run.name}
                      </button>
                      {run.delta_of && (
                        <span className="ml-1 text-xs opacity-70">{t("imports.deltaBadge")}</span>
                      )}
                    </td>
                    <td className={td}>
                      <span className="text-sm">{kindLabel(run.source_kind)}</span>
                      {run.source_path && (
                        <code className="block max-w-[18rem] truncate font-mono text-xs opacity-70" title={run.source_path}>
                          {run.source_path}
                        </code>
                      )}
                    </td>
                    <td className={td}>{modeLabel(run.mode)}</td>
                    <td className={td}>
                      <span className={stateBadgeClass(run.state)}>{stateLabel(run.state)}</span>
                    </td>
                    <td className={td}>
                      <ProgressBar done={done} total={total} label={t("imports.progressColumn")} />
                    </td>
                    <td className={`${td} whitespace-nowrap text-sm`}>
                      {new Date(run.created_at).toLocaleString(locale)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {selected && <ImportRunDetail run={selected} onChanged={reload} onDeleted={() => { setSelectedId(null); reload(); }} />}
    </section>
  );
}

function ImportRunForm({
  runs,
  onCreated,
  onCancel,
}: {
  runs: ImportRun[];
  onCreated: (run: ImportRun) => void;
  onCancel: () => void;
}) {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<ImportSourceKind>("path");
  const [sourcePath, setSourcePath] = useState("");
  const [zip, setZip] = useState<File | null>(null);
  const [connectionId, setConnectionId] = useState("");
  const [cmisCompare, setCmisCompare] = useState(false);
  const [system, setSystem] = useState("Dateiablage");
  const [target, setTarget] = useState("");
  const [mode, setMode] = useState<ImportMode>("validate");
  const [mappingId, setMappingId] = useState("");
  const [deltaOf, setDeltaOf] = useState("");
  const [mappings, setMappings] = useState<ImportMapping[]>([]);
  const [connections, setConnections] = useState<ImportConnection[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!accessToken) return;
    listImportMappings(accessToken).then(setMappings).catch(() => setMappings([]));
    listImportConnections(accessToken).then(setConnections).catch(() => setConnections([]));
  }, [accessToken]);

  const deltaBases = runs.filter(
    (run) => run.mode === "production" && ["completed", "completed_with_errors"].includes(run.state)
  );

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!accessToken) return;
    setBusy(true);
    setError(null);
    try {
      const run = await createImportRun(accessToken, {
        name,
        source_kind: kind,
        source_path: kind === "upload" ? null : sourcePath || null,
        source_system: system || "Dateiablage",
        target_folder_id: deltaOf ? null : target,
        mode: deltaOf && mode === "test" ? "validate" : mode,
        mapping_id: mappingId || null,
        delta_of: deltaOf || null,
        connection_id: kind === "cmis" ? connectionId || null : null,
        ...(kind === "cmis" ? { cmis_delta: cmisCompare ? "compare" : "changes" } : {}),
      });
      if (kind === "upload" && zip) await uploadImportZip(accessToken, run.id, zip);
      onCreated(await startImportRun(accessToken, run.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.actionError"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className={`${card} mb-6 grid gap-3 md:grid-cols-2`} aria-label={t("imports.formHeading")}>
      <h2 className="m-0 text-base md:col-span-2">{t("imports.formHeading")}</h2>
      <label className="flex flex-col gap-1">
        <span className={fieldLabel}>{t("imports.nameLabel")}</span>
        <input value={name} onChange={(e) => setName(e.target.value)} required className={fieldInput} />
      </label>
      <label className="flex flex-col gap-1">
        <span className={fieldLabel}>{t("imports.systemLabel")}</span>
        <input value={system} onChange={(e) => setSystem(e.target.value)} className={fieldInput} />
      </label>
      <fieldset className="m-0 flex flex-wrap gap-4 border-0 p-0 md:col-span-2">
        <legend className={`${fieldLabel} mb-1`}>{t("imports.kindLabel")}</legend>
        {(["path", "upload", "cmis"] as ImportSourceKind[]).map((value) => (
          <label key={value} className="flex items-center gap-1 text-sm">
            <input type="radio" name="kind" checked={kind === value} onChange={() => setKind(value)} />
            {t(`imports.kind.${value}`)}
          </label>
        ))}
      </fieldset>
      {kind === "path" && (
        <label className="flex flex-col gap-1 md:col-span-2">
          <span className={fieldLabel}>{t("imports.pathLabel")}</span>
          <input
            value={sourcePath}
            onChange={(e) => setSourcePath(e.target.value)}
            placeholder="/srv/import/bauamt"
            required
            className={`${fieldInput} font-mono`}
          />
        </label>
      )}
      {kind === "upload" && (
        <label className="flex flex-col gap-1 md:col-span-2">
          <span className={fieldLabel}>{t("imports.zipLabel")}</span>
          <input type="file" accept=".zip,application/zip" required onChange={(e) => setZip(e.target.files?.[0] ?? null)} />
        </label>
      )}
      {kind === "cmis" && (
        <>
          <label className="flex flex-col gap-1">
            <span className={fieldLabel}>{t("imports.connectionLabel")}</span>
            <select value={connectionId} onChange={(e) => setConnectionId(e.target.value)} required className={fieldInput}>
              <option value="" disabled>
                {connections.length ? t("imports.connectionChoose") : t("imports.connectionNone")}
              </option>
              {connections.map((connection) => (
                <option key={connection.id} value={connection.id}>
                  {connection.name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className={fieldLabel}>{t("imports.repositoryPathLabel")}</span>
            <input value={sourcePath} onChange={(e) => setSourcePath(e.target.value)} placeholder="/" className={`${fieldInput} font-mono`} />
          </label>
        </>
      )}
      <label className="flex flex-col gap-1">
        <span className={fieldLabel}>{t("imports.deltaLabel")}</span>
        <select value={deltaOf} onChange={(e) => setDeltaOf(e.target.value)} className={fieldInput}>
          <option value="">{t("imports.deltaNone")}</option>
          {deltaBases.map((run) => (
            <option key={run.id} value={run.id}>
              {run.name}
            </option>
          ))}
        </select>
      </label>
      {!deltaOf && (
        <label className="flex flex-col gap-1">
          <span className={fieldLabel}>{t("imports.targetLabel")}</span>
          <input value={target} onChange={(e) => setTarget(e.target.value)} required className={`${fieldInput} font-mono`} />
        </label>
      )}
      {deltaOf && kind === "cmis" && (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={cmisCompare} onChange={(e) => setCmisCompare(e.target.checked)} />
          {t("imports.cmisCompareLabel")}
        </label>
      )}
      <label className="flex flex-col gap-1">
        <span className={fieldLabel}>{t("imports.mappingLabel")}</span>
        <select value={mappingId} onChange={(e) => setMappingId(e.target.value)} className={fieldInput}>
          <option value="">{t("imports.mappingNone")}</option>
          {mappings.map((mapping) => (
            <option key={mapping.id} value={mapping.id}>
              {mapping.name}
            </option>
          ))}
        </select>
      </label>
      <fieldset className="m-0 flex flex-col gap-1 border-0 p-0 md:col-span-2">
        <legend className={`${fieldLabel} mb-1`}>{t("imports.modeLabel")}</legend>
        {(["validate", "test", "production"] as ImportMode[])
          .filter((value) => !(deltaOf && value === "test"))
          .map((value) => (
            <label key={value} className="flex items-start gap-2 text-sm">
              <input type="radio" name="mode" checked={mode === value} onChange={() => setMode(value)} className="mt-1" />
              <span>
                <strong>{t(`imports.mode.${value}`)}</strong> – {t(`imports.modeHint.${value}`)}
              </span>
            </label>
          ))}
      </fieldset>
      {error && (
        <p className="m-0 text-danger md:col-span-2" role="alert">
          {error}
        </p>
      )}
      <div className="flex gap-3 md:col-span-2">
        <button type="submit" disabled={busy} className={primaryBtn}>
          {busy ? t("imports.submitting") : t("imports.submit")}
        </button>
        <button type="button" onClick={onCancel} className={secondaryBtn}>
          {t("common.cancel")}
        </button>
      </div>
    </form>
  );
}

function Stat({ label, value, sub }: { label: string; value: string | number; sub?: string }) {
  return (
    <div className={`${card} box-border min-w-0`}>
      <div className="text-xs uppercase tracking-wide opacity-70">{label}</div>
      <div className="text-xl font-semibold">{value}</div>
      {sub && <div className="text-xs opacity-80">{sub}</div>}
    </div>
  );
}

function breakdown(record: Record<string, number> | undefined, label: (state: string) => string): string {
  return Object.entries(record ?? {})
    .map(([state, count]) => `${label(state)} ${count}`)
    .join(" · ");
}

function ImportRunDetail({
  run,
  onChanged,
  onDeleted,
}: {
  run: ImportRun;
  onChanged: () => void;
  onDeleted: () => void;
}) {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const itemLabel = useLabel("imports.itemState");
  const rightLabel = useLabel("imports.rightState");
  const [report, setReport] = useState<ImportReport | null>(null);
  const [problems, setProblems] = useState<ImportItem[]>([]);
  const [offset, setOffset] = useState(0);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const busyRun = BUSY.has(run.state);

  useEffect(() => {
    if (!accessToken || busyRun) return;
    getImportReport(accessToken, run.id).then(setReport).catch(() => setReport(null));
  }, [accessToken, run.id, run.state, busyRun]);

  useEffect(() => {
    if (!accessToken) return;
    Promise.all(
      ["invalid", "failed", "skipped"].map((state) =>
        listImportItems(accessToken, run.id, { state, limit: 500 }).catch(() => [] as ImportItem[])
      )
    ).then((lists) => setProblems(lists.flat()));
  }, [accessToken, run.id, run.state, run.counts]);

  async function act(action: () => Promise<unknown>, confirmText?: string) {
    if (confirmText && !window.confirm(confirmText)) return;
    setBusy(true);
    setActionError(null);
    try {
      await action();
      onChanged();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : t("common.actionError"));
    } finally {
      setBusy(false);
    }
  }

  async function downloadCsv() {
    if (!accessToken) return;
    const blob = await getImportReportCsv(accessToken, run.id);
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `abgleich-${run.id}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  }

  const counts = run.counts ?? {};
  const notes = (run.notes ?? {}) as Record<string, unknown>;
  const blockers = (notes.discard_blockers as { reason: string; title?: string; name?: string }[]) ?? [];
  const discarded = notes.discarded as { documents: number; folders: number } | undefined;
  const cmis = notes.cmis as Record<string, string> | undefined;
  const summary = (report?.summary ?? {}) as Record<string, unknown>;
  const delta = summary.delta as Record<string, number> | undefined;
  const canStart = ["created", "validated", "failed", "completed_with_errors"].includes(run.state);
  const canDiscard = run.mode === "test" && !busyRun && run.state !== "discarded" && run.state !== "created";
  const loadedAnything = sum(counts.documents) > 0 && (counts.documents?.loaded ?? 0) > 0;
  const page = problems.slice(offset, offset + PROBLEM_PAGE);
  const unmapped = report?.unmapped;

  return (
    <article className={`${card} mb-6`} aria-label={t("imports.detailHeading", { name: run.name })}>
      <header className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="m-0 text-lg">{run.name}</h2>
          <p className="m-0 text-sm opacity-80">
            {t("imports.detailSub", {
              system: run.source_system,
              target: (run.test_folder_id ?? run.target_folder_id).slice(0, 8),
            })}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {canStart && run.state === "validated" && (
            <>
              <button type="button" disabled={busy} className={secondaryBtn} onClick={() => act(() => startImportRun(accessToken!, run.id, "test"))}>
                {t("imports.startTest")}
              </button>
              <button type="button" disabled={busy} className={primaryBtn} onClick={() => act(() => startImportRun(accessToken!, run.id, "production"), t("imports.confirmProduction"))}>
                {t("imports.startProduction")}
              </button>
            </>
          )}
          {canStart && run.state !== "validated" && (
            <button type="button" disabled={busy} className={primaryBtn} onClick={() => act(() => startImportRun(accessToken!, run.id))}>
              {run.state === "created" ? t("imports.start") : t("imports.resume")}
            </button>
          )}
          {canDiscard && (
            <button type="button" disabled={busy} className={dangerBtn} onClick={() => act(() => discardImportRun(accessToken!, run.id), t("imports.confirmDiscard"))}>
              {t("imports.discard")}
            </button>
          )}
          {!busyRun && (!loadedAnything || run.state === "discarded") && (
            <button
              type="button"
              disabled={busy}
              className={secondaryBtn}
              onClick={async () => {
                if (!window.confirm(t("imports.confirmDelete"))) return;
                try {
                  await deleteImportRun(accessToken!, run.id);
                  onDeleted();
                } catch (err) {
                  setActionError(err instanceof ApiError ? err.message : t("common.actionError"));
                }
              }}
            >
              {t("common.delete")}
            </button>
          )}
          {!busyRun && run.state !== "created" && (
            <button type="button" className={secondaryBtn} onClick={downloadCsv}>
              {t("imports.reportCsv")}
            </button>
          )}
        </div>
      </header>

      {actionError && (
        <p className="text-danger" role="alert">
          {actionError}
        </p>
      )}
      {run.error && (
        <p className="text-danger" role="alert">
          <strong>{t("imports.errorLabel")}:</strong> {run.error}
        </p>
      )}
      {run.state === "awaiting_approval" && (
        <p className="rounded-md bg-accent-bg-strong p-2 text-sm text-fg">
          {t("imports.awaitingApproval", { id: run.approval_request_id ?? "" })}
        </p>
      )}
      {discarded && <p className="text-sm text-success">{t("imports.discardedNote", discarded)}</p>}
      {blockers.length > 0 && (
        <div className="mb-3 rounded-md bg-danger-bg p-2 text-sm text-danger">
          <strong>{t("imports.blockersHeading")}</strong>
          <ul className="m-0 mt-1 pl-5">
            {blockers.slice(0, 20).map((blocker, index) => (
              <li key={index}>
                {blocker.title ?? blocker.name ?? ""} – {blocker.reason}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="mb-3 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label={t("imports.statDocuments")} value={sum(counts.documents)} sub={breakdown(counts.documents, itemLabel)} />
        <Stat label={t("imports.statFolders")} value={sum(counts.folders)} sub={breakdown(counts.folders, itemLabel)} />
        <Stat label={t("imports.statVersions")} value={`${counts.versions_loaded ?? 0} / ${counts.versions ?? 0}`} sub={formatBytes(counts.bytes)} />
        <Stat label={t("imports.statRights")} value={sum(counts.rights)} sub={breakdown(counts.rights, rightLabel)} />
        {(counts.retention_expired ?? 0) > 0 && (
          <Stat label={t("imports.statRetention")} value={counts.retention_expired ?? 0} sub={t("imports.statRetentionSub")} />
        )}
      </div>

      {(summary.duration_seconds as number | undefined) !== undefined && summary.duration_seconds !== null && (
        <p className="text-sm opacity-80">
          {t("imports.throughput", {
            seconds: String(summary.duration_seconds),
            perMinute: String(summary.documents_per_minute ?? "–"),
            mismatches: String(summary.checksum_mismatches ?? 0),
          })}
        </p>
      )}
      {delta && Object.keys(delta).length > 0 && (
        <p className="text-sm">
          {t("imports.deltaSummary", {
            new: delta.new ?? 0,
            updated: delta.updated ?? 0,
            unchanged: delta.unchanged ?? 0,
            removed: String(summary.removed_in_source ?? 0),
          })}
        </p>
      )}
      {cmis && (
        <p className="text-sm opacity-80">
          {t("imports.cmisNote", {
            repository: cmis.repository_name ?? cmis.repository ?? "",
            binding: cmis.binding ?? "",
            mode: cmis.mode === "changes" ? t("imports.cmisChanges") : t("imports.cmisFull"),
          })}
        </p>
      )}

      {report && report.packages.length > 0 && (
        <details className="mb-3">
          <summary className="cursor-pointer text-sm font-semibold">
            {t("imports.packagesHeading", { count: report.packages.length })}
          </summary>
          <ul className="m-0 mt-1 pl-5 text-sm">
            {report.packages.map((pkg) => (
              <li key={pkg.package} className={pkg.valid ? "" : "text-danger"}>
                {pkg.package} · xdomea {pkg.version ?? "?"}
                {!pkg.valid && ` – ${pkg.error}`}
              </li>
            ))}
          </ul>
        </details>
      )}

      {unmapped && Object.values(unmapped).some((group) => Object.keys(group).length > 0) && (
        <details className="mb-3" open>
          <summary className="cursor-pointer text-sm font-semibold">{t("imports.unmappedHeading")}</summary>
          <div className="mt-1 grid gap-2 text-sm md:grid-cols-2">
            {(["principals", "rights", "types", "attributes"] as const).map((group) =>
              Object.keys(unmapped[group]).length === 0 ? null : (
                <div key={group}>
                  <div className="font-medium">{t(`imports.unmapped.${group}`)}</div>
                  <ul className="m-0 pl-5">
                    {Object.entries(unmapped[group]).map(([name, count]) => (
                      <li key={name}>
                        {name} <span className="opacity-70">({count})</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )
            )}
          </div>
        </details>
      )}

      {report && report.removed_in_source.length > 0 && (
        <details className="mb-3">
          <summary className="cursor-pointer text-sm font-semibold">
            {t("imports.removedHeading", { count: report.removed_in_source.length })}
          </summary>
          <ul className="m-0 mt-1 pl-5 font-mono text-xs">
            {report.removed_in_source.slice(0, 100).map((id) => (
              <li key={id}>{id}</li>
            ))}
          </ul>
        </details>
      )}
      {run.unlisted_files.length > 0 && (
        <details className="mb-3">
          <summary className="cursor-pointer text-sm font-semibold">
            {t("imports.unlistedHeading", { count: run.unlisted_files.length })}
          </summary>
          <ul className="m-0 mt-1 pl-5 font-mono text-xs">
            {run.unlisted_files.slice(0, 100).map((name) => (
              <li key={name}>{name}</li>
            ))}
          </ul>
        </details>
      )}

      <h3 className="mb-1 mt-4 text-base">{t("imports.problemsHeading", { count: problems.length })}</h3>
      {problems.length === 0 ? (
        <p className="m-0 text-sm italic opacity-70">{t("imports.problemsNone")}</p>
      ) : (
        <>
          <div
            className="dms-scroll-x"
            // P105-S22 (WCAG 2.1.1): a scrolling box is reachable and named.
            role="group"
            aria-label={t("common.scrollRegion")}
            tabIndex={0}
          >
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr>
                  <th className={th}>{t("imports.itemPath")}</th>
                  <th className={th}>{t("imports.stateColumn")}</th>
                  <th className={th}>{t("imports.itemReason")}</th>
                </tr>
              </thead>
              <tbody>
                {page.map((item) => (
                  <tr key={item.id}>
                    <td className={`${td} max-w-[22rem] break-words`}>{item.path}</td>
                    <td className={td}>
                      <span className={itemBadgeClass(item.state)}>{itemLabel(item.state)}</span>
                    </td>
                    <td className={`${td} break-words`}>{item.error}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {problems.length > PROBLEM_PAGE && (
            <div className="mt-2 flex items-center gap-2 text-sm">
              <button type="button" className={secondaryBtn} disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PROBLEM_PAGE))}>
                ‹
              </button>
              <span>
                {offset + 1}–{Math.min(offset + PROBLEM_PAGE, problems.length)} / {problems.length}
              </span>
              <button type="button" className={secondaryBtn} disabled={offset + PROBLEM_PAGE >= problems.length} onClick={() => setOffset(offset + PROBLEM_PAGE)}>
                ›
              </button>
            </div>
          )}
        </>
      )}
    </article>
  );
}
