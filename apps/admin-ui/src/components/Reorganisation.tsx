"use client";

import { useCallback, useEffect, useState } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  createReorgRun,
  deleteReorgRun,
  getReorgReport,
  getReorgRun,
  listReorgItems,
  listReorgRuns,
  pauseReorgRun,
  planReorgRun,
  startReorgRun,
  updateReorgRun,
  type ReorgItemKind,
  type ReorgItemPage,
  type ReorgItemState,
  type ReorgReport,
  type ReorgRun,
  type ReorgRunInput,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// Reorganisation runs (P105-S61, ADR 0289 Decision 7): after an
// organisational change, reorg-service re-assigns files - every mapped source
// folder moves (with its subtree) below a new parent folder, and the moved
// folders, their documents and the linked cases get the new responsible unit
// (attribute "Federführung" by default). A dry run ("plan") lists every
// change and every problem first; the actual run is batched, resumable,
// four-eyes (`reorg.run.start`) and ends with a report.

const POLL_MS = 3000;
const PAGE_SIZE = 50;
const ACTIVE_STATES = ["planning", "queued", "running"];
const EDITABLE_STATES = ["draft", "planned", "plan_failed"];
const STARTABLE_STATES = ["planned", "paused", "completed_with_errors"];
const UNDELETABLE_STATES = ["planning", "queued", "running", "awaiting_approval"];
const PROGRESS_STATES = [
  "queued",
  "running",
  "paused",
  "completed",
  "completed_with_errors",
  "failed",
];
const REPORT_STATES = ["completed", "completed_with_errors", "failed"];
const KINDS: ReorgItemKind[] = ["folder", "document", "case"];
const ITEM_STATES: ReorgItemState[] = ["planned", "done", "failed", "skipped"];

interface MappingDraft {
  source: string;
  target: string;
  value: string;
}

interface RunDraft {
  name: string;
  attribute: string;
  renumber: boolean;
  rows: MappingDraft[];
}

const emptyRow = (): MappingDraft => ({ source: "", target: "", value: "" });
const emptyDraft = (): RunDraft => ({
  name: "",
  attribute: "Federführung",
  renumber: true,
  rows: [emptyRow()],
});

function draftFromRun(run: ReorgRun): RunDraft {
  return {
    name: run.name,
    attribute: run.attribute,
    renumber: run.renumber_on_conflict,
    rows: run.mapping.length
      ? run.mapping.map((m) => ({
          source: m.source_folder_id,
          target: m.target_parent_id ?? "",
          value: m.value ?? "",
        }))
      : [emptyRow()],
  };
}

export function Reorganisation() {
  const { accessToken } = useAuth();
  const { t, locale } = useI18n();
  const [runs, setRuns] = useState<ReorgRun[] | null>(null);
  // "list" = the overview; "new" = the editor for a new run; else the open run.
  const [view, setView] = useState<"list" | "new" | ReorgRun>("list");
  const [draft, setDraft] = useState<RunDraft>(emptyDraft);
  const [items, setItems] = useState<ReorgItemPage | null>(null);
  const [kind, setKind] = useState<ReorgItemKind | "">("");
  const [itemState, setItemState] = useState<ReorgItemState | "">("");
  const [offset, setOffset] = useState(0);
  const [report, setReport] = useState<ReorgReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const number = (value: number) => value.toLocaleString(locale === "en" ? "en-GB" : "de-DE");
  const run = typeof view === "object" ? view : null;
  const runId = run?.id ?? null;
  const runState = run?.state ?? null;

  const fail = useCallback(
    (err: unknown) =>
      setError(err instanceof ApiError ? err.message : t("reorganisation.saveError")),
    [t]
  );

  const reloadRuns = useCallback(async () => {
    if (!accessToken) return;
    try {
      setRuns(await listReorgRuns(accessToken));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("reorganisation.loadError"));
    }
  }, [accessToken, t]);

  useEffect(() => {
    reloadRuns();
  }, [reloadRuns]);

  // Polls the open run while reorg-service works on it (dry run or run).
  useEffect(() => {
    if (!accessToken || !runId || !runState || !ACTIVE_STATES.includes(runState)) return;
    const timer = window.setInterval(async () => {
      try {
        const fresh = await getReorgRun(accessToken, runId);
        setView((current) =>
          typeof current === "object" && current.id === fresh.id ? fresh : current
        );
      } catch (err) {
        fail(err);
      }
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [accessToken, runId, runState, fail]);

  // The planned (or processed) items, once a dry run has listed them.
  useEffect(() => {
    if (!accessToken || !runId || !runState || ["draft", "planning"].includes(runState)) {
      setItems(null);
      return;
    }
    let cancelled = false;
    listReorgItems(accessToken, runId, {
      kind: kind || undefined,
      state: itemState || undefined,
      limit: PAGE_SIZE,
      offset,
    })
      .then((page) => !cancelled && setItems(page))
      .catch((err) => !cancelled && fail(err));
    return () => {
      cancelled = true;
    };
  }, [accessToken, runId, runState, kind, itemState, offset, fail]);

  // The report once the run has finished.
  useEffect(() => {
    if (!accessToken || !runId || !runState || !REPORT_STATES.includes(runState)) {
      setReport(null);
      return;
    }
    let cancelled = false;
    getReorgReport(accessToken, runId)
      .then((r) => !cancelled && setReport(r))
      .catch((err) => !cancelled && fail(err));
    return () => {
      cancelled = true;
    };
  }, [accessToken, runId, runState, fail]);

  function resetDetail() {
    setKind("");
    setItemState("");
    setOffset(0);
    setMessage(null);
    setError(null);
  }

  function openNew() {
    resetDetail();
    setDraft(emptyDraft());
    setView("new");
  }

  async function openRun(target: ReorgRun) {
    if (!accessToken) return;
    resetDetail();
    setDraft(draftFromRun(target));
    setView(target);
    try {
      const fresh = await getReorgRun(accessToken, target.id);
      setView(fresh);
      setDraft(draftFromRun(fresh));
    } catch (err) {
      fail(err);
    }
  }

  function backToList() {
    resetDetail();
    setView("list");
    reloadRuns();
  }

  function validate(): ReorgRunInput | null {
    if (!draft.name.trim()) {
      setError(t("reorganisation.nameRequired"));
      return null;
    }
    const rows = draft.rows.filter((r) => r.source.trim());
    if (rows.length === 0) {
      setError(t("reorganisation.mappingRequired"));
      return null;
    }
    const incomplete = draft.rows.findIndex(
      (r) => r.source.trim() && !r.target.trim() && !r.value.trim()
    );
    if (incomplete >= 0) {
      setError(t("reorganisation.rowIncomplete", { row: incomplete + 1 }));
      return null;
    }
    return {
      name: draft.name.trim(),
      attribute: draft.attribute.trim() || "Federführung",
      renumber_on_conflict: draft.renumber,
      mapping: rows.map((r) => ({
        source_folder_id: r.source.trim(),
        target_parent_id: r.target.trim() || null,
        value: r.value.trim() || null,
      })),
    };
  }

  async function act(action: () => Promise<ReorgRun | void>, done: string) {
    if (!accessToken) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const result = await action();
      if (result) {
        setView(result);
        setDraft(draftFromRun(result));
      }
      setMessage(done);
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  function save() {
    const body = validate();
    if (!body || !accessToken) return;
    act(
      () => (run ? updateReorgRun(accessToken, run.id, body) : createReorgRun(accessToken, body)),
      t("reorganisation.saved")
    );
  }

  async function remove() {
    if (!accessToken || !run) return;
    if (!window.confirm(t("reorganisation.deleteConfirm", { name: run.name }))) return;
    setBusy(true);
    try {
      await deleteReorgRun(accessToken, run.id);
      backToList();
      setMessage(t("reorganisation.deleted"));
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  function updateRow(index: number, patch: Partial<MappingDraft>) {
    setDraft((prev) => ({
      ...prev,
      rows: prev.rows.map((row, i) => (i === index ? { ...row, ...patch } : row)),
    }));
  }

  const stateLabel = (state: string) => t(`reorganisation.state.${state}`);
  const kindLabel = (k: string) => t(`reorganisation.kind.${k}`);

  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const linkBtn = "border-0 bg-transparent p-0 text-left text-accent underline cursor-pointer";
  const fieldInput =
    "box-border w-full max-w-md rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";
  const cellInput =
    "box-border w-36 rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";

  const meter = (r: ReorgRun) => (
    <>
      <div
        className={`storage-quota-bar storage-encryption-bar ${
          r.state === "completed_with_errors" || r.state === "failed" ? "level-2" : ""
        }`}
        role="meter"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.min(r.progress_percent, 100)}
        aria-label={t("reorganisation.progressLabel", { name: r.name })}
      >
        <span style={{ width: `${Math.min(r.progress_percent, 100)}%` }} />
      </div>
      <span className="text-sm">
        {t("reorganisation.progressText", {
          percent: number(r.progress_percent),
          done: number(r.counts.done),
          failed: number(r.counts.failed),
          skipped: number(r.counts.skipped),
          total: number(r.counts.total),
        })}
      </span>
    </>
  );

  const feedback = (
    <>
      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}
      {message && (
        <p className="text-sm" role="status">
          {message}
        </p>
      )}
    </>
  );

  // --- The list of runs ---------------------------------------------------
  if (view === "list") {
    return (
      <div className="reorganisation">
        <p className="text-sm opacity-80">{t("reorganisation.intro")}</p>
        <button type="button" className={primaryBtn} onClick={openNew}>
          {t("reorganisation.newRun")}
        </button>
        {feedback}
        {runs === null && !error && <p className="italic opacity-70">{t("common.loading")}</p>}
        {runs?.length === 0 && <p className="italic opacity-70">{t("reorganisation.noRuns")}</p>}
        {runs && runs.length > 0 && (
          <div
            className="dms-scroll-x"
            role="group"
            aria-label={t("common.scrollRegion")}
            tabIndex={0}
          >
            <table className="data-table">
              <caption className="sr-only">{t("reorganisation.runs")}</caption>
              <thead>
                <tr>
                  <th>{t("reorganisation.name")}</th>
                  <th>{t("reorganisation.stateProgress")}</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <button
                        type="button"
                        className={linkBtn}
                        aria-label={t("reorganisation.open", { name: r.name })}
                        onClick={() => openRun(r)}
                      >
                        {r.name}
                      </button>
                      <br />
                      <span className="text-sm opacity-80">{stateLabel(r.state)}</span>
                    </td>
                    <td>
                      {PROGRESS_STATES.includes(r.state) ? (
                        meter(r)
                      ) : (
                        <span className="text-sm">
                          {t("reorganisation.countFolders")} {number(r.counts.folders)} ·{" "}
                          {t("reorganisation.countDocuments")} {number(r.counts.documents)} ·{" "}
                          {t("reorganisation.countCases")} {number(r.counts.cases)}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    );
  }

  // --- One run: editor, dry-run result, progress, items, report ------------
  const editable = !run || EDITABLE_STATES.includes(run.state);
  const pageEnd = items ? Math.min(offset + PAGE_SIZE, items.total) : 0;

  return (
    <div className="reorganisation">
      <button type="button" className={secondaryBtn} onClick={backToList}>
        {t("reorganisation.back")}
      </button>

      <section aria-labelledby="reorg-editor-title" className="mt-4">
        <h2 id="reorg-editor-title" className="text-lg font-semibold mb-2">
          {run ? run.name : t("reorganisation.newTitle")}
        </h2>
        {run && (
          <p>
            <strong>{stateLabel(run.state)}</strong>
          </p>
        )}

        <fieldset disabled={!editable || busy} className="border-0 p-0 m-0">
          <legend className="sr-only">{t("reorganisation.editorTitle")}</legend>
          <div className="mb-3">
            <label htmlFor="reorg-name" className="block text-sm font-medium">
              {t("reorganisation.name")}
            </label>
            <input
              id="reorg-name"
              className={fieldInput}
              value={draft.name}
              onChange={(e) => setDraft({ ...draft, name: e.target.value })}
            />
          </div>
          <div className="mb-3">
            <label htmlFor="reorg-attribute" className="block text-sm font-medium">
              {t("reorganisation.attribute")}
            </label>
            <input
              id="reorg-attribute"
              className={fieldInput}
              value={draft.attribute}
              onChange={(e) => setDraft({ ...draft, attribute: e.target.value })}
            />
          </div>
          <div className="mb-3">
            <label className="inline-flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={draft.renumber}
                onChange={(e) => setDraft({ ...draft, renumber: e.target.checked })}
              />
              {t("reorganisation.renumber")}
            </label>
          </div>

          <h3 className="font-semibold">{t("reorganisation.mapping")}</h3>
          <p className="text-sm opacity-80">{t("reorganisation.mappingHint")}</p>
          <div
            className="dms-scroll-x"
            role="group"
            aria-label={t("common.scrollRegion")}
            tabIndex={0}
          >
            {/* Stacked row by row below 640 px (globals.css, .reorg-mapping). */}
            <table className="data-table reorg-mapping">
              <caption className="sr-only">{t("reorganisation.mapping")}</caption>
              <thead>
                <tr>
                  <th>{t("reorganisation.source")}</th>
                  <th>{t("reorganisation.target")}</th>
                  <th>{t("reorganisation.value")}</th>
                  <th>
                    <span className="sr-only">{t("reorganisation.remove")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {draft.rows.map((row, index) => (
                  <tr key={index}>
                    <td data-label={t("reorganisation.source")}>
                      <input
                        className={cellInput}
                        aria-label={t("reorganisation.sourceRow", { row: index + 1 })}
                        value={row.source}
                        onChange={(e) => updateRow(index, { source: e.target.value })}
                      />
                    </td>
                    <td data-label={t("reorganisation.target")}>
                      <input
                        className={cellInput}
                        aria-label={t("reorganisation.targetRow", { row: index + 1 })}
                        value={row.target}
                        onChange={(e) => updateRow(index, { target: e.target.value })}
                      />
                    </td>
                    <td data-label={t("reorganisation.value")}>
                      <input
                        className={cellInput}
                        aria-label={t("reorganisation.valueRow", { row: index + 1 })}
                        value={row.value}
                        onChange={(e) => updateRow(index, { value: e.target.value })}
                      />
                    </td>
                    <td>
                      <button
                        type="button"
                        className={secondaryBtn}
                        aria-label={t("reorganisation.removeRow", { row: index + 1 })}
                        disabled={draft.rows.length === 1}
                        onClick={() =>
                          setDraft((prev) => ({
                            ...prev,
                            rows: prev.rows.filter((_, i) => i !== index),
                          }))
                        }
                      >
                        {t("reorganisation.remove")}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex flex-wrap gap-2 mt-2">
            <button
              type="button"
              className={secondaryBtn}
              onClick={() => setDraft((prev) => ({ ...prev, rows: [...prev.rows, emptyRow()] }))}
            >
              {t("reorganisation.addRow")}
            </button>
            <button type="button" className={primaryBtn} onClick={save}>
              {t("reorganisation.save")}
            </button>
          </div>
        </fieldset>
      </section>

      {run && (
        <div className="flex flex-wrap gap-2 mt-4">
          {EDITABLE_STATES.includes(run.state) && (
            <button
              type="button"
              className={secondaryBtn}
              disabled={busy}
              onClick={() =>
                act(() => planReorgRun(accessToken!, run.id), t("reorganisation.planStarted"))
              }
            >
              {t("reorganisation.plan")}
            </button>
          )}
          {STARTABLE_STATES.includes(run.state) && (
            <button
              type="button"
              className={primaryBtn}
              disabled={busy}
              onClick={() =>
                act(() => startReorgRun(accessToken!, run.id), t("reorganisation.started"))
              }
            >
              {t("reorganisation.start")}
            </button>
          )}
          {(run.state === "running" || run.state === "queued") && (
            <button
              type="button"
              className={secondaryBtn}
              disabled={busy}
              onClick={() =>
                act(() => pauseReorgRun(accessToken!, run.id), t("reorganisation.paused"))
              }
            >
              {t("reorganisation.pause")}
            </button>
          )}
          {!UNDELETABLE_STATES.includes(run.state) && (
            <button type="button" className={secondaryBtn} disabled={busy} onClick={remove}>
              {t("reorganisation.delete")}
            </button>
          )}
        </div>
      )}

      {feedback}

      {run?.state === "awaiting_approval" && (
        <p role="status">
          <strong>{t("reorganisation.awaitingApproval")}</strong>
        </p>
      )}
      {run?.error && (
        <p className="text-danger" role="alert">
          {t("reorganisation.runError", { error: run.error })}
        </p>
      )}

      {run && PROGRESS_STATES.includes(run.state) && (
        <section aria-labelledby="reorg-progress-title" className="mt-4">
          <h3 id="reorg-progress-title" className="font-semibold">
            {t("reorganisation.progress")}
          </h3>
          {meter(run)}
          {run.copies_per_minute !== null && (
            <p className="text-sm">
              {t("reorganisation.perMinute", { rate: number(run.copies_per_minute) })}
            </p>
          )}
        </section>
      )}

      {run && !["draft", "planning"].includes(run.state) && (
        <section aria-labelledby="reorg-plan-title" className="mt-4">
          <h3 id="reorg-plan-title" className="font-semibold">
            {t("reorganisation.planResult")}
          </h3>
          <div role="status">
            <ul className="text-sm">
              <li>
                {t("reorganisation.countFolders")}: {number(run.counts.folders)}
              </li>
              <li>
                {t("reorganisation.countDocuments")}: {number(run.counts.documents)}
              </li>
              <li>
                {t("reorganisation.countCases")}: {number(run.counts.cases)}
              </li>
              <li>
                {t("reorganisation.countTotal")}: {number(run.counts.total)}
              </li>
            </ul>
          </div>
          <h4 className="font-semibold text-sm">{t("reorganisation.problems")}</h4>
          {run.problems.length === 0 ? (
            <p className="text-sm">{t("reorganisation.noProblems")}</p>
          ) : (
            <ul className="text-sm text-danger">
              {run.problems.map((p, i) => (
                <li key={`${p.source_folder_id}-${i}`}>
                  {t("reorganisation.problem", { source: p.source_folder_id, reason: p.reason })}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {report && (
        <section aria-labelledby="reorg-report-title" className="mt-4">
          <h3 id="reorg-report-title" className="font-semibold">
            {t("reorganisation.report")}
          </h3>
          <ul className="text-sm">
            {KINDS.filter((k) => report.by_kind[k]).map((k) => (
              <li key={k}>
                {t("reorganisation.reportKind", {
                  kind: kindLabel(k),
                  done: number(report.by_kind[k].done),
                  failed: number(report.by_kind[k].failed),
                  skipped: number(report.by_kind[k].skipped),
                  planned: number(report.by_kind[k].planned),
                })}
              </li>
            ))}
          </ul>
          <h4 className="font-semibold text-sm">{t("reorganisation.renumbered")}</h4>
          {report.renumbered.length === 0 ? (
            <p className="text-sm">{t("reorganisation.noRenumbered")}</p>
          ) : (
            <ul className="text-sm">
              {report.renumbered.map((r) => (
                <li key={r.document_id}>
                  {t("reorganisation.renumberedRow", {
                    before: r.before ?? "–",
                    after: r.after ?? "–",
                  })}
                </li>
              ))}
            </ul>
          )}
          {report.errors.length > 0 && (
            <>
              <h4 className="font-semibold text-sm">{t("reorganisation.errors")}</h4>
              <ul className="text-sm text-danger">
                {report.errors.map((e) => (
                  <li key={`${e.kind}-${e.object_id}`}>
                    {kindLabel(e.kind)} {e.object_id}: {e.error}
                  </li>
                ))}
              </ul>
              <button
                type="button"
                className={secondaryBtn}
                onClick={() => {
                  setItemState("failed");
                  setOffset(0);
                }}
              >
                {t("reorganisation.showFailed")}
              </button>
            </>
          )}
        </section>
      )}

      {run && items && (
        <section aria-labelledby="reorg-items-title" className="mt-4">
          <h3 id="reorg-items-title" className="font-semibold">
            {t("reorganisation.items")}
          </h3>
          <div className="flex flex-wrap gap-3 mb-2">
            <label className="text-sm">
              {t("reorganisation.kindFilter")}{" "}
              <select
                className={cellInput}
                value={kind}
                onChange={(e) => {
                  setKind(e.target.value as ReorgItemKind | "");
                  setOffset(0);
                }}
              >
                <option value="">{t("reorganisation.all")}</option>
                {KINDS.map((k) => (
                  <option key={k} value={k}>
                    {kindLabel(k)}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm">
              {t("reorganisation.stateFilter")}{" "}
              <select
                className={cellInput}
                value={itemState}
                onChange={(e) => {
                  setItemState(e.target.value as ReorgItemState | "");
                  setOffset(0);
                }}
              >
                <option value="">{t("reorganisation.all")}</option>
                {ITEM_STATES.map((s) => (
                  <option key={s} value={s}>
                    {t(`reorganisation.itemState.${s}`)}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {items.items.length === 0 ? (
            <p className="italic opacity-70">{t("reorganisation.noItems")}</p>
          ) : (
            <div
              className="dms-scroll-x"
              role="group"
              aria-label={t("common.scrollRegion")}
              tabIndex={0}
            >
              <table className="data-table">
                <caption className="sr-only">{t("reorganisation.items")}</caption>
                <thead>
                  <tr>
                    <th>{t("reorganisation.object")}</th>
                    <th>{t("reorganisation.change")}</th>
                  </tr>
                </thead>
                <tbody>
                  {items.items.map((item) => (
                    <tr key={item.id}>
                      {/* Kind and state below the name: two columns fit 390 px. */}
                      <td>
                        <strong>{item.label || item.object_id}</strong>
                        <br />
                        <span className="text-sm opacity-80">
                          {kindLabel(item.kind)} · {t(`reorganisation.itemState.${item.state}`)}
                        </span>
                      </td>
                      <td className="text-sm">
                        {item.new_parent_id && (
                          <>
                            {t("reorganisation.newParent", { id: item.new_parent_id })}
                            <br />
                          </>
                        )}
                        {item.value && t("reorganisation.newValue", { value: item.value })}
                        {item.error && <span className="text-danger"> {item.error}</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {items.total > 0 && (
            <nav aria-label={t("reorganisation.pagination")} className="flex items-center gap-2">
              <button
                type="button"
                className={secondaryBtn}
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
              >
                {t("reorganisation.prev")}
              </button>
              <span className="text-sm">
                {t("reorganisation.itemsRange", {
                  from: number(offset + 1),
                  to: number(pageEnd),
                  total: number(items.total),
                })}
              </span>
              <button
                type="button"
                className={secondaryBtn}
                disabled={pageEnd >= items.total}
                onClick={() => setOffset(offset + PAGE_SIZE)}
              >
                {t("reorganisation.next")}
              </button>
            </nav>
          )}
        </section>
      )}
    </div>
  );
}
