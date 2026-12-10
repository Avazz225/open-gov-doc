"use client";

import { useState } from "react";
import { useI18n } from "@/i18n";
import type { CirculationRoute, RouteStep } from "@/lib/api";
import { principalName } from "@/lib/usePrincipalNames";

// Zeichnungsleiste (P109-S4, ADR 0293 Decision 4): every closed step of a
// circulation - kind, who (and „i.A."/„i.V." for whom), outcome, Votum, when
// and which version of each document they saw. With a document chosen it
// shows that document's line and flags a version changed since a signature.

export interface StripDocument {
  id: string;
  title: string;
  currentVersion: number | null;
}

const fieldInput =
  "box-border rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";

export function signedBy(
  step: RouteStep,
  names: Record<string, string>,
  t: (key: string, vars?: Record<string, string | number>) => string
): string {
  const who = principalName(names, step.closed_by);
  if (step.signing_basis === "i.V." && step.acting_for) {
    return t("signingStrip.iV", { who, for: principalName(names, step.acting_for) });
  }
  if (step.signing_basis === "i.A.") return t("signingStrip.iA", { who });
  return who;
}

export function SigningStrip({
  route,
  names,
  documents = [],
}: {
  route: CirculationRoute;
  names: Record<string, string>;
  documents?: StripDocument[];
}) {
  const { t, locale } = useI18n();
  const [documentId, setDocumentId] = useState("");
  const closed = route.steps.filter((s) => s.status === "done" && s.closed_at);
  if (closed.length === 0) return null;
  const chosen = documents.find((d) => d.id === documentId);

  function seen(step: RouteStep): string {
    const versions = step.versions_seen ?? [];
    if (chosen) {
      const entry = versions.find((v) => v.document_id === chosen.id);
      if (!entry) return t("signingStrip.notInFolder");
      const text =
        entry.version_number === 0
          ? t("signingStrip.paper")
          : t("signingStrip.version", { version: entry.version_number });
      return chosen.currentVersion !== null && chosen.currentVersion > entry.version_number
        ? `${text} – ${t("signingStrip.changedSince", { version: chosen.currentVersion })}`
        : text;
    }
    if (versions.length === 0) return "–";
    return versions
      .map((v) => {
        const title = documents.find((d) => d.id === v.document_id)?.title ?? v.document_id;
        return v.version_number === 0
          ? `${title} (${t("signingStrip.paper")})`
          : `${title} v${v.version_number}`;
      })
      .join(", ");
  }

  return (
    <section aria-label={t("signingStrip.heading")} className="flex flex-col gap-2">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <h4 className="m-0">{t("signingStrip.heading")}</h4>
        {documents.length > 0 && (
          <label className="flex flex-col gap-1 text-sm" htmlFor="signing-strip-document">
            {t("signingStrip.document")}
            <select
              id="signing-strip-document"
              className={fieldInput}
              value={documentId}
              onChange={(e) => setDocumentId(e.target.value)}
            >
              <option value="">{t("signingStrip.wholeFolder")}</option>
              {documents.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.title}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr className="text-left">
              <th className="border-b border-border px-2 py-1">{t("signingStrip.kind")}</th>
              <th className="border-b border-border px-2 py-1">{t("signingStrip.who")}</th>
              <th className="border-b border-border px-2 py-1">{t("signingStrip.outcome")}</th>
              <th className="border-b border-border px-2 py-1">{t("signingStrip.votum")}</th>
              <th className="border-b border-border px-2 py-1">{t("signingStrip.when")}</th>
              <th className="border-b border-border px-2 py-1">{t("signingStrip.seen")}</th>
            </tr>
          </thead>
          <tbody>
            {closed.map((step) => (
              <tr key={step.id} className="align-top">
                <td className="border-b border-border px-2 py-1">
                  {t(`circulation.kinds.${step.kind}`)}
                </td>
                <td className="border-b border-border px-2 py-1">{signedBy(step, names, t)}</td>
                <td className="border-b border-border px-2 py-1">
                  {step.outcome ? t(`circulation.outcomes.${step.outcome}`) : "–"}
                </td>
                <td className="border-b border-border px-2 py-1 whitespace-pre-line">
                  {step.votum ?? "–"}
                </td>
                <td className="border-b border-border px-2 py-1 whitespace-nowrap">
                  {new Date(step.closed_at!).toLocaleString(locale)}
                </td>
                <td className="border-b border-border px-2 py-1">{seen(step)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
