"use client";

import { AdminShell } from "@/components/AdminShell";
import { Reorganisation } from "@/components/Reorganisation";
import { RequireAuth } from "@/components/RequireAuth";
import { RequireCapability } from "@/components/RequireCapability";
import { useI18n } from "@/i18n";

// Reorganisation runs (P105-S61, ADR 0289 Decision 7).
export default function ReorganisationPage() {
  const { t } = useI18n();
  return (
    <RequireAuth>
      <RequireCapability capability="admin.reorganisation">
        <AdminShell title={t("reorganisation.pageTitle")}>
          <Reorganisation />
        </AdminShell>
      </RequireCapability>
    </RequireAuth>
  );
}
