"use client";

import { useEffect, useState } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  applyOfficeProposal,
  getOfficeProposal,
  rejectOfficeProposal,
  type DocumentSummary,
  type OfficeProposal,
} from "@/lib/api";

// Office properties file → DMS (P108-S7b, ADR 0292 Decision 4): when a
// checked-in version's properties say something else than the metadata,
// document-service keeps it as a proposal. Nothing is taken on its own: the
// person picks what to take, or discards it; a discarded proposal doesn't
// come back for this version. Taking it is checked like any edit.

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50";
const secondaryBtn =
  "rounded-md border border-border bg-transparent px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50";

function shown(text: string, value: unknown): string {
  if (text) return text;
  if (value === null || value === undefined || value === "") return "–";
  return Array.isArray(value) ? value.join("; ") : String(value);
}

export function OfficeProposalPanel({
  token,
  document,
  onApplied,
}: {
  token: string | null;
  document: DocumentSummary;
  onApplied: (updated: DocumentSummary) => void;
}) {
  const { t } = useI18n();
  const [proposal, setProposal] = useState<OfficeProposal | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [isBusy, setIsBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token || document.current_version_number < 1) {
      setProposal(null);
      return;
    }
    let cancelled = false;
    getOfficeProposal(token, document.id)
      .then((found) => {
        if (cancelled) return;
        setProposal(found);
        setChosen(found ? found.changes.map((c) => c.attribute) : []);
        setError(null);
      })
      .catch(() => {
        if (!cancelled) setProposal(null);
      });
    return () => {
      cancelled = true;
    };
  }, [token, document.id, document.current_version_number]);

  if (!proposal || proposal.changes.length === 0) return null;
  const current = proposal;

  async function apply() {
    if (!token) return;
    setIsBusy(true);
    setError(null);
    try {
      const updated = await applyOfficeProposal(token, document.id, current.id, chosen);
      setProposal(null);
      onApplied(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("officeProposal.error"));
    } finally {
      setIsBusy(false);
    }
  }

  async function reject() {
    if (!token) return;
    setIsBusy(true);
    setError(null);
    try {
      await rejectOfficeProposal(token, document.id, current.id);
      setProposal(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("officeProposal.error"));
    } finally {
      setIsBusy(false);
    }
  }

  return (
    <section
      className="office-proposal mb-3 rounded-md border border-accent p-3"
      aria-label={t("officeProposal.heading")}
    >
      <h3 className="m-0 mb-1 text-sm font-semibold">{t("officeProposal.heading")}</h3>
      <p className="m-0 mb-2 text-sm">
        {t("officeProposal.hint", { version: current.version_number })}
      </p>
      <ul className="m-0 mb-2 list-none p-0">
        {current.changes.map((change) => (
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
      <div className="flex gap-2">
        <button
          type="button"
          className={primaryBtn}
          disabled={isBusy || chosen.length === 0}
          onClick={apply}
        >
          {t("officeProposal.apply")}
        </button>
        <button type="button" className={secondaryBtn} disabled={isBusy} onClick={reject}>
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
