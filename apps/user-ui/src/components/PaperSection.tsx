"use client";

import { useState } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  lendDocument,
  returnDocument,
  setDocumentLocation,
  type DocumentMedium,
  type DocumentSummary,
} from "@/lib/api";
import { PAPER_LOCATION_LIST } from "@/lib/paper";
import { choiceLabel, useValueList } from "@/lib/valueLists";

// Paper items (P108-S6b, ADR 0292 Decision 3): where the paper lies (a key of
// the value list „Standorte") and who has it lent. Shown in the metadata
// panel for paper and hybrid documents; changing either needs the right to
// change the document - document-service checks it and the section shows
// its refusal.

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50";
const secondaryBtn =
  "rounded-md border border-border bg-transparent px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50";
const fieldInput =
  "box-border rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";

export function MediumBadge({ medium }: { medium: DocumentMedium | undefined }) {
  const { t } = useI18n();
  if (!medium || medium === "electronic") return null;
  return (
    <span
      className={`medium-badge medium-badge-${medium} inline-block rounded-md border border-border px-1.5 text-xs`}
    >
      {t(`paper.medium.${medium}`)}
    </span>
  );
}

// The active locations, plus the one held even if it was deactivated since.
export function LocationSelect({
  token,
  value,
  onChange,
  fieldInput: inputClass,
  label,
}: {
  token: string | null;
  value: string;
  onChange: (key: string) => void;
  fieldInput: string;
  label?: string;
}) {
  const { t } = useI18n();
  const list = useValueList(token, PAPER_LOCATION_LIST);
  const entries = (list?.entries ?? []).filter((e) => e.active || e.key === value);
  const known = entries.some((e) => e.key === value);
  return (
    <label className="flex flex-col">
      {label ?? t("paper.location")}
      <select className={inputClass} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{t("paper.noLocation")}</option>
        {entries.map((entry) => (
          <option key={entry.key} value={entry.key}>
            {entry.active ? entry.label : `${entry.label} (${t("choice.inactive")})`}
          </option>
        ))}
        {value && !known && <option value={value}>{value}</option>}
      </select>
    </label>
  );
}

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

function inTwoWeeks(): string {
  return new Date(Date.now() + 14 * 86400000).toISOString().slice(0, 10);
}

export function PaperSection({
  token,
  document,
  onChanged,
}: {
  token: string | null;
  document: DocumentSummary;
  onChanged: (updated: DocumentSummary) => void;
}) {
  const { t, locale } = useI18n();
  const isPaper = document.medium === "paper" || document.medium === "hybrid";
  // Only a paper item needs the location list.
  const list = useValueList(token, isPaper ? PAPER_LOCATION_LIST : undefined);
  const [locationKey, setLocationKey] = useState(document.location_key ?? "");
  const [lentTo, setLentTo] = useState("");
  const [due, setDue] = useState(inTwoWeeks());
  const [isBusy, setIsBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!isPaper) return null;

  async function run(action: () => Promise<DocumentSummary>) {
    if (!token) return;
    setIsBusy(true);
    setError(null);
    try {
      onChanged(await action());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("paper.saveError"));
    } finally {
      setIsBusy(false);
    }
  }

  const overdue = Boolean(document.lent_due && document.lent_due < today());
  const date = (value: string) => new Date(value).toLocaleDateString(locale);

  return (
    <section className="paper-section mt-4" aria-label={t("paper.heading")}>
      <h3 className="m-0 mb-2 flex items-center gap-2 text-sm font-semibold">
        {t("paper.heading")} <MediumBadge medium={document.medium} />
      </h3>
      <p className="m-0 mb-2 text-sm">
        {document.medium === "paper" ? t("paper.paperHint") : t("paper.hybridHint")}
      </p>

      <div className="flex flex-wrap items-end gap-2">
        <LocationSelect
          token={token}
          value={locationKey}
          onChange={setLocationKey}
          fieldInput={fieldInput}
        />
        <button
          type="button"
          className={secondaryBtn}
          disabled={isBusy || locationKey === (document.location_key ?? "")}
          onClick={() =>
            run(() => setDocumentLocation(token ?? "", document.id, locationKey || null))
          }
        >
          {t("paper.move")}
        </button>
      </div>

      {document.lent_to ? (
        <div className="mt-3">
          <p
            className={`m-0 text-sm ${overdue ? "text-danger" : ""}`}
            role={overdue ? "alert" : undefined}
          >
            {t(overdue ? "paper.lentOverdue" : "paper.lentInfo", {
              person: document.lent_to,
              since: document.lent_at ? date(document.lent_at) : "?",
              due: document.lent_due ? date(document.lent_due) : "?",
            })}
          </p>
          <button
            type="button"
            className={`${primaryBtn} mt-2`}
            disabled={isBusy}
            onClick={() => run(() => returnDocument(token ?? "", document.id))}
          >
            {t("paper.return")}
          </button>
        </div>
      ) : (
        <form
          className="mt-3 flex flex-wrap items-end gap-2"
          aria-label={t("paper.lendLabel")}
          onSubmit={(event) => {
            event.preventDefault();
            if (!lentTo.trim()) return;
            run(() => lendDocument(token ?? "", document.id, lentTo.trim(), due));
          }}
        >
          <label className="flex flex-col">
            {t("paper.lentTo")}
            <input
              type="text"
              className={fieldInput}
              value={lentTo}
              required
              maxLength={255}
              placeholder={t("paper.lentToPlaceholder")}
              onChange={(e) => setLentTo(e.target.value)}
            />
          </label>
          <label className="flex flex-col">
            {t("paper.due")}
            <input
              type="date"
              className={fieldInput}
              value={due}
              min={today()}
              required
              onChange={(e) => setDue(e.target.value)}
            />
          </label>
          <button type="submit" className={primaryBtn} disabled={isBusy || !lentTo.trim()}>
            {t("paper.lend")}
          </button>
        </form>
      )}

      {document.location_key && (
        <p className="mb-0 mt-2 text-xs opacity-70">
          {t("paper.currentLocation", { location: choiceLabel(list, document.location_key) })}
        </p>
      )}
      {error && (
        <p className="text-sm text-danger" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
