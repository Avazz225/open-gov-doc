"use client";

import { useCallback, useEffect, useState } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  getEncryptionStatus,
  runEncryption,
  type EncryptionRunResult,
  type EncryptionStatus,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// Envelope encryption of the stored documents (P105-S58/S59, ADR 0289
// Decision 3): the current master key, the progress towards it per storage
// target (regular, replica and archive copies), warnings for master keys
// that copies need but aren't configured, and a button for an immediate,
// time-boxed run of the same job the CronJob runs (resumable, so a run that
// doesn't finish just leaves the rest for the next).
export function StorageEncryption() {
  const { accessToken } = useAuth();
  const { t, locale } = useI18n();
  const [status, setStatus] = useState<EncryptionStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isRunning, setIsRunning] = useState(false);
  const [result, setResult] = useState<EncryptionRunResult | null>(null);
  const number = (value: number) => value.toLocaleString(locale === "en" ? "en-GB" : "de-DE");

  const reload = useCallback(async () => {
    if (!accessToken) return;
    try {
      setStatus(await getEncryptionStatus(accessToken));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("storageEncryption.loadError"));
    }
  }, [accessToken, t]);

  useEffect(() => {
    reload();
  }, [reload]);

  async function handleRun() {
    if (!accessToken) return;
    setIsRunning(true);
    setError(null);
    try {
      setResult(await runEncryption(accessToken));
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("storageEncryption.loadError"));
    } finally {
      setIsRunning(false);
    }
  }

  const pending = status ? status.plaintext + status.to_rewrap : 0;
  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";

  return (
    <section
      className="rounded-lg border border-border p-4 mb-6"
      aria-labelledby="storage-encryption-title"
    >
      <h2 id="storage-encryption-title" className="text-lg font-semibold mb-2">
        {t("storageEncryption.title")}
      </h2>
      <p className="text-sm opacity-80">{t("storageEncryption.hint")}</p>

      {status === null && !error && <p>{t("common.loading")}</p>}

      {status && (
        <>
          {status.enabled ? (
            <p>
              <strong>
                {t("storageEncryption.currentKey", { key: status.current_key ?? "" })}
              </strong>
              {" · "}
              {t("storageEncryption.overall", { percent: number(status.percent) })}
            </p>
          ) : (
            <p className="italic opacity-70">{t("storageEncryption.off")}</p>
          )}

          {status.missing_keys.length > 0 && (
            <p className="text-danger" role="alert">
              {t("storageEncryption.missingKeys", { keys: status.missing_keys.join(", ") })}
            </p>
          )}

          {status.targets.length === 0 ? (
            <p className="italic opacity-70">{t("storageEncryption.empty")}</p>
          ) : (
            <div
              className="dms-scroll-x"
              role="group"
              aria-label={t("common.scrollRegion")}
              tabIndex={0}
            >
              <table className="data-table" style={{ marginBottom: "1rem" }}>
                <thead>
                  <tr>
                    <th>{t("storageEncryption.target")}</th>
                    <th>{t("storageEncryption.progress")}</th>
                  </tr>
                </thead>
                <tbody>
                  {status.targets.map((target) => (
                    <tr key={target.target}>
                      {/* The kind under the name: two columns fit a phone (390 px). */}
                      <td>
                        <strong>{target.target}</strong>
                        <br />
                        <span className="text-sm opacity-80">
                          {target.role === "archive"
                            ? t("storageEncryption.roleArchive")
                            : t("storageEncryption.roleRegular")}
                        </span>
                      </td>
                      <td className="storage-encryption-usage">
                        <div
                          className={`storage-quota-bar storage-encryption-bar ${
                            target.percent < 100 ? "level-1" : ""
                          }`}
                          role="meter"
                          aria-valuemin={0}
                          aria-valuemax={100}
                          aria-valuenow={target.percent}
                          aria-label={t("storageEncryption.progressLabel", {
                            target: target.target,
                          })}
                        >
                          <span style={{ width: `${target.percent}%` }} />
                        </div>
                        <span className="text-sm">
                          {number(target.percent)} % ·{" "}
                          {t("storageEncryption.counts", {
                            current: number(target.current),
                            total: number(target.total),
                            plaintext: number(target.plaintext),
                            older: number(target.older),
                          })}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {status.unused_keys.length > 0 && (
            <p className="text-sm">
              {t("storageEncryption.unusedKeys", { keys: status.unused_keys.join(", ") })}
            </p>
          )}

          {status.enabled && (
            <button
              type="button"
              className={primaryBtn}
              disabled={isRunning || pending === 0}
              onClick={handleRun}
            >
              {isRunning ? t("storageEncryption.running") : t("storageEncryption.run")}
            </button>
          )}
          {result && (
            <p className="text-sm" role="status">
              {t("storageEncryption.runResult", {
                encrypted: number(result.encrypted),
                rewrapped: number(result.rewrapped + result.recorded),
                failed: number(result.failed),
              })}{" "}
              {result.more && t("storageEncryption.more")}
            </p>
          )}
        </>
      )}

      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
