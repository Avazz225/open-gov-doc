"use client";

import { useCallback, useEffect, useState } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  type StorageArea,
  deleteStorageQuota,
  listStorageAreas,
  refreshStorageQuotas,
  setStorageQuota,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// Storage quotas (P102-S7, ADR 0278): one row per filing area (the root's
// folders, teamspace roots included) with its usage against its quota. A
// full area refuses users' uploads; services' versions still count. The
// warning threshold drives the monitoring alert „Speicherkontingent".

const GB = 1024 ** 3;

function formatSize(bytes: number, locale: string): string {
  const units: [string, number][] = [
    ["TB", 1024 ** 4],
    ["GB", GB],
    ["MB", 1024 ** 2],
    ["KB", 1024],
  ];
  for (const [unit, size] of units) {
    if (bytes >= size) {
      return `${(bytes / size).toLocaleString(locale === "en" ? "en-GB" : "de-DE", {
        maximumFractionDigits: 1,
      })} ${unit}`;
    }
  }
  return `${bytes} B`;
}

interface Draft {
  limitGb: string;
  warn: string;
}

export function StorageQuotas() {
  const { accessToken } = useAuth();
  const { t, locale } = useI18n();
  const [areas, setAreas] = useState<StorageArea[] | null>(null);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!accessToken) return;
    try {
      const loaded = await listStorageAreas(accessToken);
      setAreas(loaded);
      setDrafts(
        Object.fromEntries(
          loaded.map((a) => [
            a.folder_id,
            {
              limitGb: a.quota ? String(Math.round((a.quota.limit_bytes / GB) * 100) / 100) : "",
              warn: String(a.quota?.warn_percent ?? 80),
            },
          ])
        )
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("storageQuotas.loadError"));
    }
  }, [accessToken, t]);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function save(area: StorageArea) {
    if (!accessToken) return;
    const draft = drafts[area.folder_id];
    const limit = Number(draft.limitGb.replace(",", "."));
    const warn = Number(draft.warn);
    if (!(limit > 0)) {
      setError(t("storageQuotas.limitInvalid"));
      return;
    }
    if (!(warn >= 50 && warn <= 99)) {
      setError(t("storageQuotas.warnInvalid"));
      return;
    }
    setBusy(area.folder_id);
    setError(null);
    setMessage(null);
    try {
      await setStorageQuota(accessToken, area.folder_id, Math.round(limit * GB), warn);
      setMessage(t("storageQuotas.saved", { name: area.name }));
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("storageQuotas.saveError"));
    } finally {
      setBusy(null);
    }
  }

  async function remove(area: StorageArea) {
    if (!accessToken || !window.confirm(t("storageQuotas.removeConfirm", { name: area.name }))) {
      return;
    }
    setBusy(area.folder_id);
    try {
      await deleteStorageQuota(accessToken, area.folder_id);
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("storageQuotas.saveError"));
    } finally {
      setBusy(null);
    }
  }

  async function refresh() {
    if (!accessToken) return;
    setBusy("refresh");
    try {
      await refreshStorageQuotas(accessToken);
      await reload();
      setMessage(t("storageQuotas.refreshed"));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("storageQuotas.saveError"));
    } finally {
      setBusy(null);
    }
  }

  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const fieldInput =
    "box-border w-24 rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";

  const levelBadge = (level: number) =>
    level === 2 ? (
      <span className="badge down">{t("storageQuotas.levelFull")}</span>
    ) : level === 1 ? (
      <span className="badge warn">{t("storageQuotas.levelWarn")}</span>
    ) : (
      <span className="badge ok">{t("storageQuotas.levelOk")}</span>
    );

  return (
    <div className="storage-quotas">
      <p className="text-sm opacity-80">{t("storageQuotas.intro")}</p>
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" className={secondaryBtn} onClick={refresh} disabled={busy !== null}>
          {t("storageQuotas.refresh")}
        </button>
        {message && (
          <span className="text-sm" role="status">
            {message}
          </span>
        )}
      </div>
      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}
      {areas === null && !error && <p className="italic opacity-70">{t("common.loading")}</p>}
      {areas?.length === 0 && <p className="italic opacity-70">{t("storageQuotas.noAreas")}</p>}
      {areas && areas.length > 0 && (
        <div className="storage-quota-table">
          <table className="data-table">
            <thead>
              <tr>
                <th>{t("storageQuotas.area")}</th>
                <th>{t("storageQuotas.usage")}</th>
                <th>{t("storageQuotas.limit")}</th>
                <th>{t("storageQuotas.warn")}</th>
                <th>
                  <span className="sr-only">{t("storageQuotas.actions")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {areas.map((area) => {
                const quota = area.quota;
                const draft = drafts[area.folder_id] ?? { limitGb: "", warn: "80" };
                return (
                  <tr key={area.folder_id}>
                    <td>
                      <strong>{area.name}</strong>
                    </td>
                    <td className="storage-quota-usage">
                      {quota ? (
                        <>
                          <div
                            className={`storage-quota-bar level-${quota.level}`}
                            role="meter"
                            aria-valuemin={0}
                            aria-valuemax={100}
                            aria-valuenow={Math.min(quota.percent, 100)}
                            aria-label={t("storageQuotas.meterLabel", { name: area.name })}
                          >
                            <span style={{ width: `${Math.min(quota.percent, 100)}%` }} />
                          </div>
                          <span className="text-sm">
                            {t("storageQuotas.usedOf", {
                              used: formatSize(quota.used_bytes, locale),
                              limit: formatSize(quota.limit_bytes, locale),
                              percent: quota.percent.toLocaleString(
                                locale === "en" ? "en-GB" : "de-DE"
                              ),
                            })}
                          </span>{" "}
                          {levelBadge(quota.level)}
                        </>
                      ) : (
                        <span className="text-sm opacity-70">{t("storageQuotas.none")}</span>
                      )}
                    </td>
                    <td>
                      <span className="storage-quota-field">
                        <input
                          aria-label={t("storageQuotas.limitFor", { name: area.name })}
                          className={fieldInput}
                          inputMode="decimal"
                          value={draft.limitGb}
                          placeholder="–"
                          onChange={(e) =>
                            setDrafts((prev) => ({
                              ...prev,
                              [area.folder_id]: { ...draft, limitGb: e.target.value },
                            }))
                          }
                        />{" "}
                        GB
                      </span>
                    </td>
                    <td>
                      <span className="storage-quota-field">
                        <input
                          aria-label={t("storageQuotas.warnFor", { name: area.name })}
                          className={fieldInput}
                          type="number"
                          min={50}
                          max={99}
                          value={draft.warn}
                          onChange={(e) =>
                            setDrafts((prev) => ({
                              ...prev,
                              [area.folder_id]: { ...draft, warn: e.target.value },
                            }))
                          }
                        />{" "}
                        %
                      </span>
                    </td>
                    <td className="whitespace-nowrap">
                      <button
                        type="button"
                        className={primaryBtn}
                        disabled={busy !== null || !draft.limitGb.trim()}
                        onClick={() => save(area)}
                      >
                        {quota ? t("storageQuotas.save") : t("storageQuotas.set")}
                      </button>{" "}
                      {quota && (
                        <button
                          type="button"
                          className={secondaryBtn}
                          disabled={busy !== null}
                          onClick={() => remove(area)}
                        >
                          {t("storageQuotas.remove")}
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
