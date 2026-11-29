"use client";

import { AdminShell } from "@/components/AdminShell";
import { AuditArchive } from "@/components/AuditArchive";
import { RequireAuth } from "@/components/RequireAuth";
import { RequireCapability } from "@/components/RequireCapability";
import { useI18n } from "@/i18n";

// The audit trail's archive, verification, restore and retention (P101-S3b,
// ADR 0274).
export default function AuditArchivePage() {
  const { t } = useI18n();
  return (
    <RequireAuth>
      <RequireCapability capability="audit.read">
        <AdminShell title={t("auditArchive.pageTitle")}>
          <AuditArchive />
        </AdminShell>
      </RequireCapability>
    </RequireAuth>
  );
}
