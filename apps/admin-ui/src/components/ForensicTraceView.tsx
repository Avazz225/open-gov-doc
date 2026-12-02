"use client";

import { useCallback, useState, type FormEvent } from "react";
import { AuditCoverageNotice } from "@/components/AuditCoverageNotice";
import { useI18n } from "@/i18n";
import {
  type AuditCoverage,
  ApiError,
  exportForensicTrace,
  getForensicTrace,
  type ForensicTraceCategory,
  type ForensicTraceEntry,
  type ForensicTraceFilters,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { PrincipalName, resolveActorFilter } from "./PrincipalName";
import { BoundedList } from "@/components/BoundedList";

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

// Forensik-Trace (5.4b, seit P7-S2c) - objektbezogene Nachverfolgung
// ("alle Aktionen von Nutzer X"/"alle Nutzer auf Dokument Y"), zentraler
// Anwendungsfall: kompromittierter Account. Jede Abfrage wird selbst wieder
// auditiert (reporting.forensic_trace.queried, seit dieser Session); the
// querying principal comes from the verified token (ADR 0240), so the
// client no longer sends `queried_by` (P86-S2).
export function ForensicTraceView() {
  const { accessToken } = useAuth();
  const { t } = useI18n();

  const [actor, setActor] = useState("");
  const [subject, setSubject] = useState("");
  const [category, setCategory] = useState<ForensicTraceCategory | "">("");
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");

  const [entries, setEntries] = useState<ForensicTraceEntry[]>([]);
  const [anomalies, setAnomalies] = useState<string[]>([]);
  const [totalBeforeFilter, setTotalBeforeFilter] = useState(0);
  const [isSuperuser, setIsSuperuser] = useState(false);
  const [coverage, setCoverage] = useState<AuditCoverage | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [hasQueried, setHasQueried] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  // The actor filter accepts a username (P86-S2, see resolveActorFilter).
  const currentFilters = useCallback(async (): Promise<ForensicTraceFilters> => {
    const filters: ForensicTraceFilters = {};
    if (actor.trim()) filters.actor = await resolveActorFilter(accessToken ?? "", actor.trim());
    if (subject.trim()) filters.subject = subject.trim();
    if (category) filters.category = category;
    if (since) filters.since = new Date(since).toISOString();
    if (until) filters.until = new Date(until).toISOString();
    return filters;
  }, [accessToken, actor, subject, category, since, until]);

  async function handleQuery(event: FormEvent) {
    event.preventDefault();
    if (!accessToken) return;
    setIsLoading(true);
    setError(null);
    try {
      const result = await getForensicTrace(accessToken, await currentFilters());
      setEntries(result.entries);
      setAnomalies(result.anomalies);
      setTotalBeforeFilter(result.total_before_filter);
      setIsSuperuser(result.superuser);
      setCoverage(result.coverage ?? null);
      setHasQueried(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("forensicTrace.loadError"));
    } finally {
      setIsLoading(false);
    }
  }

  async function handleExport(format: "csv" | "pdf") {
    if (!accessToken) return;
    setExportError(null);
    try {
      const blob = await exportForensicTrace(accessToken, format, await currentFilters());
      triggerBrowserDownload(blob, `forensic-trace.${format}`);
    } catch (err) {
      setExportError(err instanceof ApiError ? err.message : t("forensicTrace.exportError"));
    }
  }

  if (!accessToken) return null;

  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const fieldInput =
    "box-border rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";

  return (
    <div>
      <p className="text-sm opacity-80">{t("forensicTrace.hint")}</p>

      <section className="rounded-lg border border-border p-4 mb-6">
        <form onSubmit={handleQuery}>
          {/* Post-Roadmap Phase 81 Session 2 (P81-S1's own live-screenshotted
              finding): filter fields and action buttons used to be flex
              siblings in one wrapping row, so at narrow widths the primary
              submit button could land wrapped onto the same row as an
              unrelated date field with almost no visual separation. Two
              separate wrapping rows - filters, then actions - instead give
              the action buttons their own row at every width, not just when
              there happens to be enough space left over. */}
          <div className="flex flex-wrap items-end gap-3">
            <label>
              {t("forensicTrace.filterActor")}
              <input
                placeholder={t("forensicTrace.filterActor")}
                value={actor}
                onChange={(e) => setActor(e.target.value)}
                className={fieldInput}
              />
            </label>
            <label>
              {t("forensicTrace.filterSubject")}
              <input
                placeholder={t("forensicTrace.filterSubject")}
                value={subject}
                onChange={(e) => setSubject(e.target.value)}
                className={fieldInput}
              />
            </label>
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value as ForensicTraceCategory | "")}
              aria-label={t("forensicTrace.filterCategory")}
              className={fieldInput}
            >
              <option value="">{t("forensicTrace.categoryAll")}</option>
              <option value="view">{t("forensicTrace.categoryView")}</option>
              <option value="download">{t("forensicTrace.categoryDownload")}</option>
              <option value="change">{t("forensicTrace.categoryChange")}</option>
              <option value="delete">{t("forensicTrace.categoryDelete")}</option>
            </select>
            <label>
              {t("forensicTrace.since")}
              <input
                type="datetime-local"
                value={since}
                onChange={(e) => setSince(e.target.value)}
                className={fieldInput}
              />
            </label>
            <label>
              {t("forensicTrace.until")}
              <input
                type="datetime-local"
                value={until}
                onChange={(e) => setUntil(e.target.value)}
                className={fieldInput}
              />
            </label>
          </div>
          <div className="flex flex-wrap items-center gap-3 mt-3">
            <button type="submit" disabled={isLoading} className={primaryBtn}>
              {t("forensicTrace.query")}
            </button>
            <span className="flex gap-3">
              <button type="button" onClick={() => handleExport("csv")} className={secondaryBtn}>
                {t("forensicTrace.exportCsv")}
              </button>
              <button type="button" onClick={() => handleExport("pdf")} className={secondaryBtn}>
                {t("forensicTrace.exportPdf")}
              </button>
            </span>
          </div>
        </form>

        {error && (
          <p className="text-danger" role="alert">
            {error}
          </p>
        )}
        {exportError && (
          <p className="text-danger" role="alert">
            {exportError}
          </p>
        )}

        {hasQueried && !error && <AuditCoverageNotice coverage={coverage} />}
        {hasQueried && !error && (
          <p className="text-sm opacity-80">
            {isSuperuser
              ? t("forensicTrace.superuserHint")
              : t("forensicTrace.filteredHint", {
                  visible: entries.length,
                  total: totalBeforeFilter,
                })}
          </p>
        )}

        {anomalies.length > 0 && (
          <div className="text-danger" role="alert">
            <strong>{t("forensicTrace.anomaliesHeading")}</strong>
            <ul>
              {anomalies.map((anomaly, index) => (
                <li key={index}>{anomaly}</li>
              ))}
            </ul>
          </div>
        )}

        {isLoading ? (
          <p>{t("common.loading")}</p>
        ) : !hasQueried ? (
          <p className="italic opacity-70">{t("forensicTrace.notYetQueried")}</p>
        ) : entries.length === 0 ? (
          <p className="italic opacity-70">{t("forensicTrace.empty")}</p>
        ) : (
          <BoundedList label={t("nav.forensicTrace")} total={entries.length}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>{t("forensicTrace.occurredAt")}</th>
                  <th>{t("forensicTrace.eventType")}</th>
                  <th>{t("forensicTrace.category")}</th>
                  <th>{t("forensicTrace.actor")}</th>
                  <th>{t("forensicTrace.subject")}</th>
                  <th>{t("forensicTrace.serviceName")}</th>
                </tr>
              </thead>
              <tbody>
                {entries.map((entry) => (
                  <tr key={entry.id}>
                    <td className="whitespace-nowrap">{new Date(entry.occurred_at).toLocaleString()}</td>
                    <td>{entry.event_type}</td>
                    <td>{t(`forensicTrace.category${capitalize(entry.category)}`)}</td>
                    <td>
                      <PrincipalName value={entry.actor} />
                    </td>
                    <td>{entry.subject ?? "—"}</td>
                    <td>{entry.service_name}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </BoundedList>
        )}
      </section>
    </div>
  );
}

function capitalize(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1);
}
