"use client";

import { AdminShell } from "@/components/AdminShell";
import { Aktenplan } from "@/components/Aktenplan";
import { RequireAuth } from "@/components/RequireAuth";
import { RequireCapability } from "@/components/RequireCapability";
import { useI18n } from "@/i18n";

// The Aktenplan (P109-S5, ADR 0293 Decisions 4 and 6).
export default function AktenplanPage() {
  const { t } = useI18n();
  return (
    <RequireAuth>
      <RequireCapability capability="admin.aktenplan">
        <AdminShell title={t("aktenplan.pageTitle")}>
          <Aktenplan />
        </AdminShell>
      </RequireCapability>
    </RequireAuth>
  );
}
