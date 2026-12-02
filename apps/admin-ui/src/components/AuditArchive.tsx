"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  type AuditArchiveStatus,
  type AuditRestore,
  type AuditRetention,
  type AuditVerifyRun,
  endAuditRestore,
  getAuditArchive,
  getAuditRetention,
  getAuditVerifyRun,
  listAuditRestores,
  putAuditRetention,
  requestAuditRestore,
  runAuditArchive,
  startAuditVerifyRun,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// The audit trail's archive (P101-S3a/S3b, ADR 0274): closed months older than
// the live window are signed segments on archive storage. Here an admin sees
// the chain's state, checks everything (manifests, segments, timestamps, live
// table), restores a month for forensic trace and query console, and sets the
// retention periods (never below their floor).

const card = "rounded-lg border border-border p-4 mb-6";
const fieldInput =
  "box-border rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none focus:border-accent focus:ring-2 focus:ring-accent-bg";
const plainButton =
  "rounded-md border border-border bg-transparent px-2 py-1 text-sm text-fg hover:bg-hover-bg disabled:opacity-50 whitespace-nowrap";
const primaryButton =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const POLL_MS = 2000;

function when(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString() : "–";
}

function day(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleDateString() : "–";
}

export function AuditArchive() {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [status, setStatus] = useState<AuditArchiveStatus | null>(null);
  const [restores, setRestores] = useState<AuditRestore[]>([]);
  const [retention, setRetention] = useState<AuditRetention | null>(null);
  const [run, setRun] = useState<AuditVerifyRun | null>(null);
  const [month, setMonth] = useState("");
  const [days, setDays] = useState("30");
  const [periods, setPeriods] = useState<Record<string, string>>({});
  const [rules, setRules] = useState<{ prefix: string; class: string }[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const fail = useCallback(
    (err: unknown) => setError(err instanceof ApiError ? err.message : t("common.loadError")),
    [t]
  );

  const load = useCallback(async () => {
    if (!accessToken) return;
    try {
      const [archive, restoreList, retentionConfig] = await Promise.all([
        getAuditArchive(accessToken),
        listAuditRestores(accessToken),
        getAuditRetention(accessToken),
      ]);
      setStatus(archive);
      setRestores(restoreList);
      setRetention(retentionConfig);
    } catch (err) {
      fail(err);
    }
  }, [accessToken, fail]);

  useEffect(() => {
    void load();
  }, [load]);

  // A link from the forensic trace names the month to restore.
  useEffect(() => {
    const wanted = new URLSearchParams(window.location.search).get("restore");
    if (wanted) setMonth(wanted);
  }, []);

  useEffect(() => {
    if (!retention) return;
    setPeriods(
      Object.fromEntries(
        retention.classes.filter((c) => c.days !== null).map((c) => [c.name, String(c.days)])
      )
    );
    setRules(retention.rules);
  }, [retention]);

  const running = run?.status === "running" || restores.some((r) => r.status === "running");
  useEffect(() => {
    if (!running || !accessToken) return;
    const timer = setInterval(async () => {
      try {
        if (run?.status === "running") setRun(await getAuditVerifyRun(accessToken, run.id));
        setRestores(await listAuditRestores(accessToken));
      } catch (err) {
        fail(err);
      }
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [running, run, accessToken, fail]);

  async function verifyAll() {
    if (!accessToken) return;
    setError(null);
    try {
      setRun(await startAuditVerifyRun(accessToken, "all"));
    } catch (err) {
      fail(err);
    }
  }

  async function archiveNow() {
    if (!accessToken) return;
    setError(null);
    try {
      await runAuditArchive(accessToken);
      setMessage(t("auditArchive.archiveStarted"));
    } catch (err) {
      fail(err);
    }
  }

  async function restore(event: FormEvent) {
    event.preventDefault();
    if (!accessToken || !month) return;
    setError(null);
    try {
      await requestAuditRestore(accessToken, month, Number(days) || undefined);
      setRestores(await listAuditRestores(accessToken));
    } catch (err) {
      fail(err);
    }
  }

  async function endRestore(id: string) {
    if (!accessToken) return;
    try {
      await endAuditRestore(accessToken, id);
      setRestores(await listAuditRestores(accessToken));
    } catch (err) {
      fail(err);
    }
  }

  async function saveRetention(event: FormEvent) {
    event.preventDefault();
    if (!accessToken) return;
    setError(null);
    try {
      const numeric = Object.fromEntries(
        Object.entries(periods).map(([name, value]) => [name, Number(value)])
      );
      setRetention(
        await putAuditRetention(
          accessToken,
          numeric,
          rules.filter((r) => r.prefix.trim())
        )
      );
      setMessage(t("auditArchive.retentionSaved"));
    } catch (err) {
      fail(err);
    }
  }

  const months = [...new Set((status?.segments ?? []).map((s) => s.month))];
  const verification = status?.verification;
  const chainText =
    verification?.ok === true
      ? t("auditArchive.chainOk")
      : verification?.ok === false
        ? t("auditArchive.chainBroken", {
            id: verification.broken_at_id ?? "?",
            error: verification.error ?? "",
          })
        : t("auditArchive.chainUnknown");

  return (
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

      <section className={card} aria-labelledby="audit-archive-status">
        <h2 id="audit-archive-status">{t("auditArchive.statusTitle")}</h2>
        {status && (
          <>
            <p className="text-sm">
              {status.live_window_days !== null
                ? t("auditArchive.windowDays", { days: status.live_window_days })
                : t("auditArchive.windowMonths", { months: status.live_months })}{" "}
              {t("auditArchive.boundary", { date: day(status.boundary) })}{" "}
              {t("auditArchive.liveRows", {
                count: status.live_rows.toLocaleString(),
                date: day(status.oldest_live),
              })}
            </p>
            <p
              className={`text-sm font-semibold ${verification?.ok === false ? "text-danger" : ""}`}
              role="status"
            >
              {chainText} · {t("auditArchive.lastCheck", { when: when(verification?.last_run_at) })}
            </p>
          </>
        )}
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            className={primaryButton}
            disabled={run?.status === "running"}
            onClick={() => void verifyAll()}
          >
            {run?.status === "running" ? t("auditArchive.verifying") : t("auditArchive.verifyAll")}
          </button>
          <button type="button" className={plainButton} onClick={() => void archiveNow()}>
            {t("auditArchive.archiveNow")}
          </button>
        </div>
        {run && run.status !== "running" && run.result && (
          <div className="mt-2 text-sm" role="status">
            {run.result.ok ? (
              <p className="font-semibold text-success">
                {t("auditArchive.verifyOk", {
                  segments: run.result.segments ?? 0,
                  archived: run.result.archived_events ?? 0,
                  live: run.result.live_events ?? 0,
                })}
              </p>
            ) : (
              <>
                <p className="font-semibold text-danger">{t("auditArchive.verifyFailed")}</p>
                <ul>
                  {(run.result.problems ?? [{ segment: null, error: run.result.error ?? "" }]).map(
                    (problem, index) => (
                      <li key={index}>
                        {problem.segment
                          ? t("auditArchive.segmentLabel", { number: problem.segment })
                          : t("auditArchive.liveLabel")}
                        : {problem.error}
                      </li>
                    )
                  )}
                </ul>
              </>
            )}
          </div>
        )}
      </section>

      <section className={card} aria-labelledby="audit-archive-segments">
        <h2 id="audit-archive-segments">{t("auditArchive.segmentsTitle")}</h2>
        {status && status.segments.length === 0 ? (
          <p className="text-sm">{t("auditArchive.noSegments")}</p>
        ) : (
          <div
            className="overflow-x-auto"
            // P105-S21 (WCAG 2.1.1): a scrolling box is reachable and named.
            role="group"
            aria-label={t("common.scrollRegion")}
            tabIndex={0}
          >
            <table className="w-full border-collapse text-sm" id="audit-segments">
              <thead>
                <tr className="text-left">
                  <th className="py-1 pr-3">{t("auditArchive.month")}</th>
                  <th className="py-1 pr-3">{t("auditArchive.events")}</th>
                  <th className="py-1 pr-3">{t("auditArchive.pinned")}</th>
                  <th className="py-1 pr-3">{t("auditArchive.redacted")}</th>
                  <th className="py-1 pr-3">{t("auditArchive.version")}</th>
                  <th className="py-1">{t("auditArchive.timestamp")}</th>
                </tr>
              </thead>
              <tbody>
                {(status?.segments ?? []).map((segment) => (
                  <tr key={segment.number} className="border-t border-border">
                    <td className="py-1 pr-3 whitespace-nowrap">
                      {segment.month} (#{segment.number})
                    </td>
                    <td className="py-1 pr-3">{segment.count.toLocaleString()}</td>
                    <td className="py-1 pr-3">{segment.pinned.toLocaleString()}</td>
                    <td className="py-1 pr-3">{segment.redacted.toLocaleString()}</td>
                    <td className="py-1 pr-3">{segment.version}</td>
                    <td className="py-1 whitespace-nowrap">{when(segment.timestamp)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className={card} aria-labelledby="audit-archive-restores">
        <h2 id="audit-archive-restores">{t("auditArchive.restoresTitle")}</h2>
        <p className="text-sm opacity-80">{t("auditArchive.restoresHint")}</p>
        <form className="mb-3 flex flex-wrap items-end gap-2" onSubmit={restore}>
          <label className="flex flex-col gap-1 text-sm">
            {t("auditArchive.month")}
            <select className={fieldInput} value={month} onChange={(e) => setMonth(e.target.value)}>
              <option value="">–</option>
              {months.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-sm">
            {t("auditArchive.days")}
            <input
              className={`${fieldInput} w-24`}
              type="number"
              min={1}
              value={days}
              onChange={(e) => setDays(e.target.value)}
            />
          </label>
          <button type="submit" className={primaryButton} disabled={!month}>
            {t("auditArchive.restore")}
          </button>
        </form>
        {restores.length > 0 && (
          <div
            className="overflow-x-auto"
            // P105-S21 (WCAG 2.1.1): a scrolling box is reachable and named.
            role="group"
            aria-label={t("common.scrollRegion")}
            tabIndex={0}
          >
            <table className="w-full border-collapse text-sm" id="audit-restores">
              <thead>
                <tr className="text-left">
                  <th className="py-1 pr-3">{t("auditArchive.month")}</th>
                  <th className="py-1 pr-3">{t("auditArchive.restoreStatus")}</th>
                  <th className="py-1 pr-3">{t("auditArchive.events")}</th>
                  <th className="py-1 pr-3">{t("auditArchive.until")}</th>
                  <th className="py-1" />
                </tr>
              </thead>
              <tbody>
                {restores.map((r) => (
                  <tr key={r.id} className="border-t border-border">
                    <td className="py-1 pr-3 whitespace-nowrap">{r.month}</td>
                    <td
                      className={`py-1 pr-3 ${r.status === "failed" ? "text-danger" : ""}`}
                      title={r.error ?? undefined}
                    >
                      <span className="line-clamp-2 break-words">
                        {t(`auditArchive.restoreState.${r.status}`)}
                        {r.error ? `: ${r.error}` : ""}
                      </span>
                    </td>
                    <td className="py-1 pr-3">{r.rows.toLocaleString()}</td>
                    <td className="py-1 pr-3">{day(r.expires_at)}</td>
                    <td className="py-1 text-right">
                      {r.status === "active" && (
                        <button
                          type="button"
                          className={plainButton}
                          onClick={() => void endRestore(r.id)}
                        >
                          {t("auditArchive.endRestore")}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className={card} aria-labelledby="audit-archive-retention">
        <h2 id="audit-archive-retention">{t("auditArchive.retentionTitle")}</h2>
        <p className="text-sm opacity-80">{t("auditArchive.retentionHint")}</p>
        {retention && (
          <form onSubmit={saveRetention}>
            <div className="mb-3 flex flex-wrap gap-4">
              {retention.classes.map((c) => (
                <label key={c.name} className="flex flex-col gap-1 text-sm">
                  {t(`auditArchive.class.${c.name}`)}
                  {c.days === null ? (
                    <span className="py-1.5">{t("auditArchive.forever")}</span>
                  ) : (
                    <input
                      className={`${fieldInput} w-28`}
                      type="number"
                      min={c.floor_days ?? 1}
                      value={periods[c.name] ?? ""}
                      onChange={(e) => setPeriods({ ...periods, [c.name]: e.target.value })}
                    />
                  )}
                  {c.floor_days !== null && (
                    <span className="text-xs opacity-70">
                      {t("auditArchive.floor", { days: c.floor_days })}
                    </span>
                  )}
                </label>
              ))}
            </div>
            <p className="text-sm">{t("auditArchive.ownRules")}</p>
            {rules.map((rule, index) => (
              <div key={index} className="mb-1 flex flex-wrap gap-2">
                <input
                  className={`${fieldInput} w-64 max-w-full`}
                  aria-label={t("auditArchive.prefix")}
                  value={rule.prefix}
                  onChange={(e) =>
                    setRules(
                      rules.map((r, i) => (i === index ? { ...r, prefix: e.target.value } : r))
                    )
                  }
                />
                <select
                  className={fieldInput}
                  aria-label={t("auditArchive.retentionClass")}
                  value={rule.class}
                  onChange={(e) =>
                    setRules(
                      rules.map((r, i) => (i === index ? { ...r, class: e.target.value } : r))
                    )
                  }
                >
                  {retention.classes.map((c) => (
                    <option key={c.name} value={c.name}>
                      {t(`auditArchive.class.${c.name}`)}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  className={plainButton}
                  onClick={() => setRules(rules.filter((_, i) => i !== index))}
                >
                  {t("auditArchive.removeRule")}
                </button>
              </div>
            ))}
            <div className="mt-2 flex flex-wrap gap-2">
              <button
                type="button"
                className={plainButton}
                onClick={() => setRules([...rules, { prefix: "", class: "standard" }])}
              >
                {t("auditArchive.addRule")}
              </button>
              <button type="submit" className={primaryButton}>
                {t("auditArchive.saveRetention")}
              </button>
            </div>
            <p className="mt-2 text-xs opacity-70">
              {t("auditArchive.pinnedHint", { types: retention.pinned_types.join(", ") })}
            </p>
          </form>
        )}
      </section>
    </>
  );
}
