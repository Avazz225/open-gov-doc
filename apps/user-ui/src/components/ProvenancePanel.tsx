"use client";

import { useEffect, useState } from "react";
import { History } from "lucide-react";
import { useI18n } from "@/i18n";
import { listDocumentVersions, type DocumentSummary, type DocumentVersion } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { UiIcon } from "@/lib/ui-icons";

// „Herkunft" (P105-S6, ADR 0283 Decision 3): where an imported document came
// from - the legacy system, its id and path, the original date and author,
// the import run, and per version the legacy author and date. Read-only:
// only import-service writes provenance. Shown only for imported documents,
// beside OG Doc's own „angelegt am/von", which stay the import's.
export function ProvenancePanel({ document: activeDocument }: { document: DocumentSummary }) {
  const { accessToken } = useAuth();
  const { t, locale } = useI18n();
  const provenance = activeDocument.provenance;
  const [versions, setVersions] = useState<DocumentVersion[]>([]);

  useEffect(() => {
    setVersions([]);
    if (!accessToken || !provenance) return;
    listDocumentVersions(accessToken, activeDocument.id)
      .then((found) => setVersions(found.filter((v) => v.provenance)))
      .catch(() => setVersions([]));
  }, [accessToken, activeDocument.id, activeDocument.current_version_number, provenance]);

  if (!provenance) return null;

  // A legacy date often has no time of day (a manifest's `TT.MM.JJJJ`):
  // shown as a date then, not as „00:00:00".
  const date = (value?: string) => {
    if (!value) return null;
    const parsed = new Date(value);
    if (Number.isNaN(parsed.getTime())) return value;
    const midnight = /T00:00(:00(\.0+)?)?(Z|[+-]00:00)?$/.test(value) || !value.includes("T");
    return midnight ? parsed.toLocaleDateString(locale) : parsed.toLocaleString(locale);
  };
  const xdomea = provenance.extra?.xdomea;
  const cmis = provenance.extra?.cmis;
  const rows: [string, string | null | undefined][] = [
    [t("provenance.system"), provenance.system],
    [t("provenance.sourceId"), provenance.source_id],
    [t("provenance.path"), provenance.path],
    [t("provenance.createdAt"), date(provenance.created_at)],
    [t("provenance.createdBy"), provenance.created_by],
    [t("provenance.modifiedAt"), date(provenance.modified_at)],
    [
      t("provenance.xdomea"),
      xdomea ? t("provenance.xdomeaValue", { version: xdomea.version ?? "?", package: xdomea.package ?? "" }) : null,
    ],
    [t("provenance.kennzeichen"), xdomea?.kennzeichen],
    [t("provenance.cmisType"), cmis?.type],
    [t("provenance.run"), provenance.run_id],
  ];

  return (
    <section
      className="provenance-panel mt-4 border-t border-border pt-3"
      aria-label={t("provenance.paneLabel")}
    >
      <h2 className="m-0 mb-1 flex items-center gap-1 text-base">
        <UiIcon icon={History} /> {t("provenance.heading")}
        {provenance.test && (
          <span className="badge-hc-border ml-2 inline-block rounded-full bg-accent-bg px-2 py-[0.1rem] text-xs font-normal text-accent">
            {t("provenance.testBadge")}
          </span>
        )}
      </h2>
      <p className="m-0 mb-2 text-xs opacity-75">{t("provenance.hint")}</p>
      <dl className="m-0 grid grid-cols-[minmax(7rem,auto)_1fr] gap-x-3 gap-y-1 text-sm">
        {rows
          .filter(([, value]) => value)
          .map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="opacity-75">{label}</dt>
              <dd className="m-0 break-words">{value}</dd>
            </div>
          ))}
      </dl>
      {versions.length > 0 && (
        <details className="mt-2">
          <summary className="cursor-pointer text-sm font-medium">
            {t("provenance.versionsHeading", { count: versions.length })}
          </summary>
          <ol className="m-0 mt-1 pl-5 text-sm">
            {[...versions]
              .sort((a, b) => a.version_number - b.version_number)
              .map((version) => (
                <li key={version.version_number}>
                  {t("provenance.versionLine", {
                    number: version.version_number,
                    date: date(version.provenance?.created_at) ?? "–",
                    author: version.provenance?.created_by ?? "–",
                  })}
                  {version.provenance?.comment && (
                    <span className="opacity-75"> · {version.provenance.comment}</span>
                  )}
                </li>
              ))}
          </ol>
        </details>
      )}
    </section>
  );
}
