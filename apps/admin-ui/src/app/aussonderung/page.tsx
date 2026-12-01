"use client";

import { AdminShell } from "@/components/AdminShell";
import { AussonderungView } from "@/components/AussonderungView";
import { RequireAuth } from "@/components/RequireAuth";
import { RequireCapability } from "@/components/RequireCapability";
import { useI18n } from "@/i18n";

export default function AussonderungPage() {
  const { t } = useI18n();
  return (
    <RequireAuth>
      <RequireCapability capability="admin.deletion">
        <AdminShell title={t("aussonderung.pageTitle")}>
          <AussonderungView />
        </AdminShell>
      </RequireCapability>
    </RequireAuth>
  );
}
