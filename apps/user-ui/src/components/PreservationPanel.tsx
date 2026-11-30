"use client";

import { useCallback, useEffect, useState } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  checkPreservationNow,
  downloadPreservationEvidence,
  listDocumentPreservation,
  submitForPreservation,
  type DocumentSummary,
  type PreservationRecord,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// Evidence-preserving storage (P104-S3, ADR 0279): what of the document went
// to the TR-ESOR middleware - per version since when, the archive object,
// the last check of its evidence record - with the evidence record to
// download. With `preservation.submit` the current version can be handed
// over and a check run now. Shown only when there is something to show or
// to do, like the other leaf panels.

const SUBMIT_PERMISSION = "preservation.submit";

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = window.document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

export function PreservationPanel({ document: activeDocument }: { document: DocumentSummary }) {
  const { accessToken, permissions } = useAuth();
  const { t, locale } = useI18n();
  const [records, setRecords] = useState<PreservationRecord[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const canSubmit = permissions.includes(SUBMIT_PERMISSION);

  const load = useCallback(async () => {
    if (!accessToken) return;
    try {
      setRecords(await listDocumentPreservation(accessToken, activeDocument.id));
    } catch {
      // No archival-service or no read access: the panel stays away.
      setRecords(null);
    }
  }, [accessToken, activeDocument.id]);

  useEffect(() => {
    setError(null);
    setRecords(null);
    load();
  }, [load, activeDocument.current_version_number]);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("preservation.actionError"));
    } finally {
      setBusy(false);
    }
  }

  async function download(record: PreservationRecord) {
    if (!accessToken) return;
    try {
      const blob = await downloadPreservationEvidence(accessToken, record.id);
      const extension = blob.type.includes("xml") ? "xml" : "ers";
      saveBlob(blob, `beweisnachweis-${record.document_id}-v${record.version_number}.${extension}`);
    } catch {
      setError(t("preservation.downloadError"));
    }
  }

  if (records === null) return null;
  const current = activeDocument.current_version_number;
  const currentSent = records.some((r) => r.version_number === current && r.state !== "failed");
  if (records.length === 0 && !canSubmit) return null;

  const date = (value: string | null) => (value ? new Date(value).toLocaleString(locale) : "—");
  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";

  return (
    <section className="mt-6" aria-label={t("preservation.heading")}>
      <h3>{t("preservation.heading")}</h3>
      {records.length === 0 && <p className="italic opacity-70">{t("preservation.none")}</p>}
      <ul className="m-0 flex list-none flex-col gap-3 p-0">
        {[...records]
          .sort((a, b) => b.version_number - a.version_number)
          .map((record) => (
            <li key={record.id} className="min-w-0 rounded-md border border-border p-3 text-sm">
              <p className="m-0 font-semibold">
                {t("preservation.version", { number: record.version_number })}:{" "}
                {record.state === "submitted" || record.state === "preserved"
                  ? t("preservation.since", { date: date(record.submitted_at) })
                  : t(`preservation.states.${record.state}`)}
              </p>
              {record.aoid && (
                <p className="m-0 break-all opacity-80">
                  {t("preservation.aoid")}: <span className="font-mono text-xs">{record.aoid}</span>
                </p>
              )}
              {record.last_verified_at ? (
                <p className={`m-0 ${record.last_verify_ok ? "text-success" : "text-danger"}`}>
                  {t(record.last_verify_ok ? "preservation.checkOk" : "preservation.checkFailed", {
                    date: date(record.last_verified_at),
                  })}
                  {!record.last_verify_ok &&
                    record.evidence_message &&
                    `: ${record.evidence_message}`}
                </p>
              ) : (
                record.evidence_message && (
                  <p className="m-0 opacity-80">{record.evidence_message}</p>
                )
              )}
              {record.state === "failed" && record.error_message && (
                <p className="m-0 text-danger">{record.error_message}</p>
              )}
              <div className="mt-2 flex flex-wrap gap-2">
                {record.last_evidence_at && (
                  <button type="button" className={secondaryBtn} onClick={() => download(record)}>
                    {t("preservation.download")}
                  </button>
                )}
                {canSubmit && (record.state === "submitted" || record.state === "preserved") && (
                  <button
                    type="button"
                    className={secondaryBtn}
                    disabled={busy}
                    onClick={() => run(() => checkPreservationNow(accessToken!, record.id))}
                  >
                    {t("preservation.checkNow")}
                  </button>
                )}
              </div>
            </li>
          ))}
      </ul>
      {canSubmit && !currentSent && (
        <button
          type="button"
          className={`${secondaryBtn} mt-3`}
          disabled={busy}
          onClick={() => run(() => submitForPreservation(accessToken!, activeDocument.id))}
        >
          {t("preservation.submit", { number: current })}
        </button>
      )}
      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
