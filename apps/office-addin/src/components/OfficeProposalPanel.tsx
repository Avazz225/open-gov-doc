"use client";

import { useState } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  applyOfficeProposal,
  rejectOfficeProposal,
  type DocumentSummary,
  type OfficeProposal,
} from "@/lib/api";

// Office properties file → DMS (P108-S7b, ADR 0292 Decision 4): after "Save
// to OG Doc", the values the document's properties carry differently from
// the metadata. Nothing is taken on its own - only what the person selects.

function shown(text: string, value: unknown): string {
  if (text) return text;
  if (value === null || value === undefined || value === "") return "–";
  return Array.isArray(value) ? value.join("; ") : String(value);
}

export function OfficeProposalPanel({
  token,
  proposal,
  onApplied,
  onDone,
}: {
  token: string;
  proposal: OfficeProposal;
  onApplied: (updated: DocumentSummary) => void;
  onDone: () => void;
}) {
  const { t } = useI18n();
  const [chosen, setChosen] = useState<string[]>(proposal.changes.map((c) => c.attribute));
  const [isBusy, setIsBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(action: () => Promise<void>) {
    setIsBusy(true);
    setError(null);
    try {
      await action();
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("officeProposal.error"));
    } finally {
      setIsBusy(false);
    }
  }

  return (
    <section
      className="mt-3 rounded-md border border-accent p-2"
      aria-label={t("officeProposal.heading")}
    >
      <h3 className="m-0 mb-1 text-sm font-semibold">{t("officeProposal.heading")}</h3>
      <p className="m-0 mb-2 text-xs">
        {t("officeProposal.hint", { version: proposal.version_number })}
      </p>
      <ul className="m-0 mb-2 list-none p-0">
        {proposal.changes.map((change) => (
          <li key={change.attribute}>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={chosen.includes(change.attribute)}
                onChange={(e) =>
                  setChosen((prev) =>
                    e.target.checked
                      ? [...prev, change.attribute]
                      : prev.filter((a) => a !== change.attribute)
                  )
                }
              />
              <span>
                <strong>{change.attribute}</strong>:{" "}
                {t("officeProposal.change", {
                  from: shown(change.current_text, change.current),
                  to: shown(change.proposed_text, change.proposed),
                })}
              </span>
            </label>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          disabled={isBusy || chosen.length === 0}
          onClick={() =>
            run(async () =>
              onApplied(await applyOfficeProposal(token, proposal.document_id, proposal.id, chosen))
            )
          }
          className="rounded-md border-0 bg-accent px-3 py-1 text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {t("officeProposal.apply")}
        </button>
        <button
          type="button"
          disabled={isBusy}
          onClick={() => run(() => rejectOfficeProposal(token, proposal.document_id, proposal.id))}
          className="rounded-md border border-border bg-hover-bg px-3 py-1 text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50"
        >
          {t("officeProposal.reject")}
        </button>
      </div>
      {error && (
        <p className="mb-0 mt-2 text-sm text-danger" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
