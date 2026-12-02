"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  getPreservationConfig,
  listPreservationRecords,
  retryPreservationRecord,
  testPreservationConfig,
  updatePreservationConfig,
  type PreservationConfig,
  type PreservationConfigInput,
  type PreservationRecord,
  type PreservationTestResult,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// Evidence-preserving storage through a TR-ESOR middleware (P104-S2,
// ADR 0279). archival-service holds the connection and the submissions:
// - The client key is write-only: the field stays empty, empty keeps the
//   stored key, "Schlüssel entfernen" removes it.
// - "Verbindung testen" sends RetrieveInfo with the saved settings, also
//   while submission is off, so the connection can be checked first.
// - The overview lists the submissions; a failed one (or a refused
//   deletion) can be started again.
// - The page needs `admin.preservation`; the route guard and the server
//   both check it.

type Draft = {
  enabled: boolean;
  endpointUrl: string;
  profile: string;
  clientId: string;
  timeoutSeconds: string;
  verifyTls: boolean;
  caCertPem: string;
  clientCertPem: string;
  clientKeyPem: string;
  clearClientKey: boolean;
  maxInlineMb: string;
  defaultRetentionYears: string;
  includePdfa: boolean;
  evidenceCheckDays: string;
};

const MB = 1024 * 1024;
const STATES = ["pending", "submitted", "preserved", "failed", "deleted", "cancelled"] as const;

export function draftFrom(config: PreservationConfig): Draft {
  return {
    enabled: config.enabled,
    endpointUrl: config.endpoint_url ?? "",
    profile: config.profile ?? "",
    clientId: config.client_id,
    timeoutSeconds: String(config.timeout_seconds),
    verifyTls: config.verify_tls,
    caCertPem: config.ca_cert_pem ?? "",
    clientCertPem: config.client_cert_pem ?? "",
    clientKeyPem: "",
    clearClientKey: false,
    maxInlineMb: String(Math.round(config.max_inline_bytes / MB)),
    defaultRetentionYears: String(config.default_retention_years),
    includePdfa: config.include_pdfa,
    evidenceCheckDays: String(config.evidence_check_days),
  };
}

export function toInput(draft: Draft): PreservationConfigInput {
  return {
    enabled: draft.enabled,
    endpoint_url: draft.endpointUrl.trim(),
    profile: draft.profile.trim(),
    client_id: draft.clientId.trim(),
    timeout_seconds: Number(draft.timeoutSeconds),
    verify_tls: draft.verifyTls,
    ca_cert_pem: draft.caCertPem.trim(),
    client_cert_pem: draft.clientCertPem.trim(),
    // Empty = keep the stored key (write-only on the server).
    ...(draft.clientKeyPem.trim() ? { client_key_pem: draft.clientKeyPem } : {}),
    ...(draft.clearClientKey ? { clear_client_key: true } : {}),
    max_inline_bytes: Math.round(Number(draft.maxInlineMb) * MB),
    default_retention_years: Number(draft.defaultRetentionYears),
    include_pdfa: draft.includePdfa,
    evidence_check_days: Number(draft.evidenceCheckDays),
  };
}

/** A record has something to retry: a failed submission, or a deletion
 * that is still open. */
export function canRetry(record: PreservationRecord): boolean {
  return (
    record.state === "failed" || (record.delete_requested_at !== null && record.deleted_at === null)
  );
}

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const fieldInput =
  "box-border rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none focus:border-accent focus:ring-2 focus:ring-accent-bg";

export function PreservationSettings() {
  const { accessToken } = useAuth();
  const { t, locale } = useI18n();
  const [config, setConfig] = useState<PreservationConfig | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [records, setRecords] = useState<PreservationRecord[]>([]);
  const [stateFilter, setStateFilter] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [testResult, setTestResult] = useState<PreservationTestResult | null>(null);

  const loadRecords = useCallback(async () => {
    if (!accessToken) return;
    try {
      setRecords(await listPreservationRecords(accessToken, { state: stateFilter || undefined }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.loadError"));
    }
  }, [accessToken, stateFilter, t]);

  useEffect(() => {
    if (!accessToken) return;
    getPreservationConfig(accessToken)
      .then((loaded) => {
        setConfig(loaded);
        setDraft(draftFrom(loaded));
      })
      .catch((err) => setError(err instanceof ApiError ? err.message : t("common.loadError")));
  }, [accessToken, t]);

  useEffect(() => {
    loadRecords();
  }, [loadRecords]);

  function patch(next: Partial<Draft>) {
    setDraft((prev) => (prev ? { ...prev, ...next } : prev));
    setSaved(false);
  }

  async function run<T>(action: () => Promise<T>): Promise<T | undefined> {
    setBusy(true);
    setError(null);
    try {
      return await action();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.actionError"));
      return undefined;
    } finally {
      setBusy(false);
    }
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!draft || !accessToken) return;
    const updated = await run(() => updatePreservationConfig(accessToken, toInput(draft)));
    if (updated) {
      setConfig(updated);
      setDraft(draftFrom(updated));
      setSaved(true);
    }
  }

  async function test() {
    if (!accessToken) return;
    const result = await run(() => testPreservationConfig(accessToken));
    if (result) {
      setTestResult(result);
      const reloaded = await run(() => getPreservationConfig(accessToken));
      if (reloaded) setConfig(reloaded);
    }
  }

  async function retry(record: PreservationRecord) {
    if (!accessToken) return;
    const done = await run(() => retryPreservationRecord(accessToken, record.id));
    if (done) await loadRecords();
  }

  const formatDate = (value: string | null) =>
    value ? new Date(value).toLocaleString(locale) : "—";

  return (
    <>
      <p className="text-sm opacity-80">{t("preservation.hint")}</p>
      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}

      {draft && config && (
        <section className="mb-6 rounded-lg border border-border p-4">
          <h2 className="mt-0">{t("preservation.connection")}</h2>
          <form
            aria-label={t("preservation.formLabel")}
            className="flex flex-col gap-3"
            onSubmit={save}
          >
            <label className="checkbox-label">
              <input
                type="checkbox"
                checked={draft.enabled}
                onChange={(e) => patch({ enabled: e.target.checked })}
              />
              {t("preservation.enabled")}
            </label>
            <div className="flex flex-wrap items-end gap-3">
              <label className="flex min-w-0 flex-col gap-1 text-sm">
                {t("preservation.endpointUrl")}
                <input
                  type="url"
                  value={draft.endpointUrl}
                  onChange={(e) => patch({ endpointUrl: e.target.value })}
                  placeholder="https://tr-esor.example.de/s4"
                  className={`${fieldInput} w-80 max-w-full`}
                />
              </label>
              <label className="flex min-w-0 flex-col gap-1 text-sm">
                {t("preservation.profile")}
                <input
                  value={draft.profile}
                  onChange={(e) => patch({ profile: e.target.value })}
                  className={`${fieldInput} w-80 max-w-full`}
                />
              </label>
              <label className="flex flex-col gap-1 text-sm">
                {t("preservation.clientId")}
                <input
                  value={draft.clientId}
                  onChange={(e) => patch({ clientId: e.target.value })}
                  required
                  className={`${fieldInput} w-48`}
                />
              </label>
              <label className="flex flex-col gap-1 text-sm">
                {t("preservation.timeoutSeconds")}
                <input
                  type="number"
                  min={5}
                  max={3600}
                  value={draft.timeoutSeconds}
                  onChange={(e) => patch({ timeoutSeconds: e.target.value })}
                  className={`${fieldInput} w-24`}
                />
              </label>
            </div>

            <fieldset className="min-w-0 rounded-md border border-border p-3">
              <legend className="px-1 text-sm font-semibold">{t("preservation.tls")}</legend>
              <label className="checkbox-label mb-2">
                <input
                  type="checkbox"
                  checked={draft.verifyTls}
                  onChange={(e) => patch({ verifyTls: e.target.checked })}
                />
                {t("preservation.verifyTls")}
              </label>
              <div className="grid gap-3 md:grid-cols-3">
                <label className="flex min-w-0 flex-col gap-1 text-sm">
                  {t("preservation.caCert")}
                  <textarea
                    value={draft.caCertPem}
                    onChange={(e) => patch({ caCertPem: e.target.value })}
                    rows={4}
                    placeholder="-----BEGIN CERTIFICATE-----"
                    className={`${fieldInput} font-mono text-xs`}
                  />
                </label>
                <label className="flex min-w-0 flex-col gap-1 text-sm">
                  {t("preservation.clientCert")}
                  <textarea
                    value={draft.clientCertPem}
                    onChange={(e) => patch({ clientCertPem: e.target.value })}
                    rows={4}
                    placeholder="-----BEGIN CERTIFICATE-----"
                    className={`${fieldInput} font-mono text-xs`}
                  />
                </label>
                <label className="flex min-w-0 flex-col gap-1 text-sm">
                  {config.has_client_key
                    ? t("preservation.clientKeyStored")
                    : t("preservation.clientKey")}
                  <textarea
                    value={draft.clientKeyPem}
                    onChange={(e) => patch({ clientKeyPem: e.target.value, clearClientKey: false })}
                    rows={4}
                    placeholder={
                      config.has_client_key
                        ? t("preservation.clientKeyUnchanged")
                        : "-----BEGIN PRIVATE KEY-----"
                    }
                    autoComplete="off"
                    className={`${fieldInput} font-mono text-xs`}
                  />
                  {config.has_client_key && (
                    <span className="checkbox-label">
                      <input
                        type="checkbox"
                        checked={draft.clearClientKey}
                        onChange={(e) =>
                          patch({ clearClientKey: e.target.checked, clientKeyPem: "" })
                        }
                        aria-label={t("preservation.clearClientKey")}
                      />
                      {t("preservation.clearClientKey")}
                    </span>
                  )}
                </label>
              </div>
            </fieldset>

            <fieldset className="min-w-0 rounded-md border border-border p-3">
              <legend className="px-1 text-sm font-semibold">{t("preservation.package")}</legend>
              <div className="flex flex-wrap items-end gap-3">
                <label className="flex flex-col gap-1 text-sm">
                  {t("preservation.maxInlineMb")}
                  <input
                    type="number"
                    min={1}
                    value={draft.maxInlineMb}
                    onChange={(e) => patch({ maxInlineMb: e.target.value })}
                    className={`${fieldInput} w-24`}
                  />
                </label>
                <label className="flex flex-col gap-1 text-sm">
                  {t("preservation.defaultRetentionYears")}
                  <input
                    type="number"
                    min={1}
                    max={500}
                    value={draft.defaultRetentionYears}
                    onChange={(e) => patch({ defaultRetentionYears: e.target.value })}
                    className={`${fieldInput} w-24`}
                  />
                </label>
                <label className="checkbox-label">
                  <input
                    type="checkbox"
                    checked={draft.includePdfa}
                    onChange={(e) => patch({ includePdfa: e.target.checked })}
                  />
                  {t("preservation.includePdfa")}
                </label>
                <label className="flex flex-col gap-1 text-sm">
                  {t("preservation.evidenceCheckDays")}
                  <input
                    type="number"
                    min={1}
                    max={3650}
                    value={draft.evidenceCheckDays}
                    onChange={(e) => patch({ evidenceCheckDays: e.target.value })}
                    className={`${fieldInput} w-24`}
                  />
                </label>
              </div>
            </fieldset>

            <div className="flex flex-wrap items-center gap-3">
              <button type="submit" className={primaryBtn} disabled={busy}>
                {t("common.save")}
              </button>
              <button type="button" className={secondaryBtn} disabled={busy} onClick={test}>
                {t("preservation.test")}
              </button>
              {saved && (
                <span className="text-sm text-success" role="status">
                  {t("preservation.saved")}
                </span>
              )}
            </div>
            {(testResult || config.last_test_at) && (
              <p
                className={`m-0 text-sm ${(testResult?.ok ?? config.last_test_ok) ? "text-success" : "text-danger"}`}
                role="status"
              >
                {t("preservation.lastTest", { at: formatDate(config.last_test_at) })}:{" "}
                {testResult?.message ?? config.last_test_message}
                {testResult && testResult.profiles.length > 0 && (
                  <span className="block break-all font-mono text-xs opacity-80">
                    {testResult.profiles.map((p) => p.identifier).join(", ")}
                  </span>
                )}
              </p>
            )}
          </form>
        </section>
      )}

      <section className="rounded-lg border border-border p-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <h2 className="m-0">{t("preservation.records")}</h2>
          <label className="flex flex-col gap-1 text-sm">
            {t("preservation.stateFilter")}
            <select
              value={stateFilter}
              onChange={(e) => setStateFilter(e.target.value)}
              className={fieldInput}
            >
              <option value="">{t("preservation.allStates")}</option>
              {STATES.map((state) => (
                <option key={state} value={state}>
                  {t(`preservation.states.${state}`)}
                </option>
              ))}
            </select>
          </label>
        </div>
        {records.length === 0 ? (
          <p className="text-sm opacity-80">{t("preservation.noRecords")}</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="text-left">
                  <th className="p-2">{t("preservation.columns.document")}</th>
                  <th className="p-2">{t("preservation.columns.state")}</th>
                  <th className="p-2">{t("preservation.columns.trigger")}</th>
                  <th className="p-2">{t("preservation.columns.aoid")}</th>
                  <th className="p-2">{t("preservation.columns.detail")}</th>
                  <th className="p-2">{t("preservation.columns.updated")}</th>
                  <th className="p-2" />
                </tr>
              </thead>
              <tbody>
                {records.map((record) => (
                  <tr key={record.id} className="border-t border-border align-top">
                    <td className="p-2">
                      <span className="font-mono text-xs">{record.document_id}</span>
                      <span className="block opacity-80">
                        {t("preservation.version", { number: record.version_number })}
                      </span>
                    </td>
                    <td className="p-2">
                      {t(`preservation.states.${record.state}`)}
                      {record.delete_requested_at && !record.deleted_at && (
                        <span className="block text-xs opacity-80">
                          {t("preservation.deletionOpen")}
                        </span>
                      )}
                    </td>
                    <td className="p-2">{t(`preservation.triggers.${record.trigger}`)}</td>
                    <td className="break-all p-2 font-mono text-xs">{record.aoid ?? "—"}</td>
                    <td className="p-2">
                      {record.error_message && (
                        <span className="block text-danger">{record.error_message}</span>
                      )}
                      {record.deletion_result && (
                        <span className="block">{record.deletion_result}</span>
                      )}
                      {record.last_verified_at && (
                        <span
                          className={`block ${record.last_verify_ok ? "text-success" : "text-danger"}`}
                        >
                          {t(
                            record.last_verify_ok
                              ? "preservation.verifyOk"
                              : "preservation.verifyFailed",
                            {
                              at: formatDate(record.last_verified_at),
                            }
                          )}
                          {!record.last_verify_ok && record.evidence_message
                            ? `: ${record.evidence_message}`
                            : ""}
                        </span>
                      )}
                      {!record.last_verified_at && record.evidence_message && (
                        <span className="block text-xs opacity-80">{record.evidence_message}</span>
                      )}
                      {record.credentials_summary && (
                        <span className="block text-xs opacity-80">
                          {record.credentials_summary}
                        </span>
                      )}
                      {record.next_retry_at && (
                        <span className="block text-xs opacity-80">
                          {t("preservation.nextRetry", {
                            at: formatDate(record.next_retry_at),
                            attempts: record.attempts,
                          })}
                        </span>
                      )}
                    </td>
                    <td className="whitespace-nowrap p-2">{formatDate(record.updated_at)}</td>
                    <td className="p-2">
                      {canRetry(record) && (
                        <button
                          type="button"
                          className={secondaryBtn}
                          disabled={busy}
                          onClick={() => retry(record)}
                        >
                          {t("preservation.retry")}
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
    </>
  );
}
