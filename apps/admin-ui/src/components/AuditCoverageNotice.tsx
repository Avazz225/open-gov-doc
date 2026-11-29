"use client";

import Link from "next/link";
import { useI18n } from "@/i18n";
import type { AuditCoverage } from "@/lib/api";

// What a trace or query over the audit trail couldn't see (P101-S3b,
// ADR 0274 Decision 5): months older than the live window are archived. The
// notice names those that may hold matches and links to their restore.

function day(value: string | null): string {
  return value ? new Date(value).toLocaleDateString() : "–";
}

export function AuditCoverageNotice({ coverage }: { coverage?: AuditCoverage | null }) {
  const { t } = useI18n();
  if (!coverage || coverage.archived_months.length === 0) return null;
  const restored = coverage.archived_months.filter((m) => m.restored_until);
  return (
    <div className="my-2 rounded-md border border-border p-2 text-sm" role="note">
      <p className="m-0">
        {t("auditCoverage.liveSince", { date: day(coverage.complete_since) })}{" "}
        {coverage.missing.length > 0
          ? t("auditCoverage.missing", { months: coverage.missing.join(", ") })
          : restored.some((m) => m.possible_hits)
            ? t("auditCoverage.allRestored")
            : t("auditCoverage.noneMissing")}
      </p>
      {restored.length > 0 && (
        <p className="m-0 opacity-80">
          {t("auditCoverage.restored", {
            months: restored.map((m) => `${m.month} (${day(m.restored_until)})`).join(", "),
          })}
        </p>
      )}
      {coverage.missing.length > 0 && (
        <Link
          href={`/audit-archive/?restore=${encodeURIComponent(coverage.missing[0])}`}
          className="text-accent underline"
        >
          {t("auditCoverage.restoreLink")}
        </Link>
      )}
    </div>
  );
}
