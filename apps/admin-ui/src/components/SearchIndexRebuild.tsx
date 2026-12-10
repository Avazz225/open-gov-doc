"use client";

import { useCallback, useEffect, useState } from "react";
import { useI18n } from "@/i18n";
import { ApiError, listReindexRuns, startReindex, type ReindexRun } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// The search index's full reindex (P107-S1, ADR 0291): every document read
// again from its owner, plain-text versions without search text rendered,
// hand-folder references backfilled. The run goes on in the background
// (resumable, across restarts); this section starts it and shows the
// latest runs, refreshing while one is active.
export function SearchIndexRebuild() {
  const { accessToken } = useAuth();
  const { t, locale } = useI18n();
  const [runs, setRuns] = useState<ReindexRun[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isStarting, setIsStarting] = useState(false);
  const number = (value: number) => value.toLocaleString(locale === "en" ? "en-GB" : "de-DE");

  const reload = useCallback(async () => {
    if (!accessToken) return;
    try {
      setRuns(await listReindexRuns(accessToken));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("searchIndex.loadError"));
    }
  }, [accessToken, t]);

  useEffect(() => {
    reload();
  }, [reload]);

  const active = runs?.find((run) => run.state === "queued" || run.state === "running");
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(reload, 5000);
    return () => window.clearInterval(timer);
  }, [active, reload]);

  async function handleStart() {
    if (!accessToken) return;
    setIsStarting(true);
    setError(null);
    try {
      await startReindex(accessToken);
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("searchIndex.loadError"));
    } finally {
      setIsStarting(false);
    }
  }

  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";

  return (
    <section
      className="rounded-lg border border-border p-4 mb-6"
      aria-labelledby="search-index-title"
    >
      <h2 id="search-index-title" className="text-lg font-semibold mb-2">
        {t("searchIndex.title")}
      </h2>
      <p className="text-sm opacity-80">{t("searchIndex.hint")}</p>
      <p>
        <button
          type="button"
          className={primaryBtn}
          onClick={handleStart}
          disabled={isStarting || !!active}
        >
          {active ? t("searchIndex.running") : t("searchIndex.start")}
        </button>
      </p>
      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}
      {runs === null && !error && <p>{t("common.loading")}</p>}
      {runs && runs.length === 0 && <p className="italic opacity-70">{t("searchIndex.none")}</p>}
      {runs && runs.length > 0 && (
        <div
          className="dms-scroll-x"
          role="group"
          aria-label={t("common.scrollRegion")}
          tabIndex={0}
        >
          <table className="data-table">
            <thead>
              <tr>
                <th>{t("searchIndex.run")}</th>
                <th>{t("searchIndex.progress")}</th>
              </tr>
            </thead>
            <tbody>
              {runs.slice(0, 5).map((run) => (
                <tr key={run.id}>
                  {/* Two columns, so it fits a phone (390 px). */}
                  <td>
                    <strong>{t(`searchIndex.state_${run.state}`)}</strong>
                    <br />
                    <span className="text-sm opacity-80">
                      {new Date(run.created_at).toLocaleString(locale === "en" ? "en-GB" : "de-DE")}
                      {" · "}
                      {run.started_by}
                    </span>
                  </td>
                  <td>
                    {t("searchIndex.counts", {
                      documents: number(run.documents_done),
                      references: number(run.references_done),
                    })}
                    {run.documents_failed > 0 && (
                      <>
                        <br />
                        <span className="text-danger text-sm">
                          {t("searchIndex.failed", { count: number(run.documents_failed) })}
                        </span>
                      </>
                    )}
                    {run.renditions_requested > 0 && (
                      <>
                        <br />
                        <span className="text-sm opacity-80">
                          {t("searchIndex.renditions", { count: number(run.renditions_requested) })}
                        </span>
                      </>
                    )}
                    {run.error && (
                      <>
                        <br />
                        <span className="text-danger text-sm">{run.error}</span>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
