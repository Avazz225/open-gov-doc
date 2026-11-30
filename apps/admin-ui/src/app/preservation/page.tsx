"use client";

import { AdminShell } from "@/components/AdminShell";
import { PreservationSettings } from "@/components/PreservationSettings";
import { RequireAuth } from "@/components/RequireAuth";
import { RequireCapability } from "@/components/RequireCapability";
import { useI18n } from "@/i18n";

// Evidence-preserving storage through a TR-ESOR middleware (P104-S2, ADR 0279).
export default function PreservationPage() {
  const { t } = useI18n();
  return (
    <RequireAuth>
      <RequireCapability capability="admin.preservation">
        <AdminShell title={t("preservation.pageTitle")}>
          <PreservationSettings />
        </AdminShell>
      </RequireCapability>
    </RequireAuth>
  );
}
