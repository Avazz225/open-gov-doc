"use client";

import { useCallback, useEffect, useState } from "react";
import { useI18n } from "@/i18n";
import { ApiError, listHandovers, retryHandover, type HandoverTransfer } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// The hand-overs of a document or case (P105-S35, ADR 0287 Decision 6):
// where it went, when, by whom, how it went; the requester retries a failed
// one. Shows nothing while there are none, so it doesn't crowd the pane.

const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-2 py-1 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";

export function HandoverHistory({
  documentId,
  caseId,
  refreshKey = 0,
}: {
  documentId?: string;
  caseId?: string;
  refreshKey?: number;
}) {
  const { accessToken, user } = useAuth();
  const { t } = useI18n();
  const [transfers, setTransfers] = useState<HandoverTransfer[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!accessToken) return;
    try {
      setTransfers(await listHandovers(accessToken, { document_id: documentId, case_id: caseId }));
    } catch {
      // No right to the list (or the service is away): show nothing.
      setTransfers([]);
    }
  }, [accessToken, documentId, caseId]);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  async function retry(transfer: HandoverTransfer) {
    if (!accessToken) return;
    setBusy(transfer.id);
    setError(null);
    try {
      await retryHandover(accessToken, transfer.id);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("handover.loadError"));
    } finally {
      setBusy(null);
    }
  }

  if (transfers.length === 0) return null;
  const headingId = `handover-history-${documentId ?? caseId}`;
  return (
    <section aria-labelledby={headingId} className="mt-3">
      <h3 id={headingId} className="m-0 mb-1 text-sm font-semibold">
        {t("handover.historyHeading")}
      </h3>
      {error && (
        <p className="text-danger text-sm" role="alert">
          {error}
        </p>
      )}
      <ul className="m-0 flex list-none flex-col gap-1 p-0 text-sm">
        {transfers.map((transfer) => (
          <li key={transfer.id} className="flex flex-wrap items-center gap-x-2">
            <span>{new Date(transfer.created_at).toLocaleString()}</span>
            <span>·</span>
            <span>{transfer.target_name}</span>
            <span>·</span>
            <span className={transfer.status === "failed" ? "text-danger" : undefined}>
              {t(`handover.state.${transfer.status}`)}
              {transfer.acknowledgement ? ` (${transfer.acknowledgement})` : ""}
            </span>
            {transfer.responsibility_note && (
              <span className="w-full opacity-80">
                {t("handover.responsibilityShown", { note: transfer.responsibility_note })}
              </span>
            )}
            {transfer.status === "failed" && transfer.requested_by === user?.sub && (
              <button
                type="button"
                className={secondaryBtn}
                disabled={busy === transfer.id}
                onClick={() => void retry(transfer)}
              >
                {t("handover.retry")}
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
