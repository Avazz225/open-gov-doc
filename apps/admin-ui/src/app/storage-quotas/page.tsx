"use client";

import { AdminShell } from "@/components/AdminShell";
import { RequireAuth } from "@/components/RequireAuth";
import { RequireCapability } from "@/components/RequireCapability";
import { StorageQuotas } from "@/components/StorageQuotas";
import { useI18n } from "@/i18n";

// Storage quotas (P102-S7, ADR 0278).
export default function StorageQuotasPage() {
  const { t } = useI18n();
  return (
    <RequireAuth>
      <RequireCapability capability="admin.storage">
        <AdminShell title={t("storageQuotas.pageTitle")}>
          <StorageQuotas />
        </AdminShell>
      </RequireCapability>
    </RequireAuth>
  );
}
