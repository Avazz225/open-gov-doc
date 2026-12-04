"use client";

import { AdminShell } from "@/components/AdminShell";
import { RequireAuth } from "@/components/RequireAuth";
import { RequireCapability } from "@/components/RequireCapability";
import { StorageEncryption } from "@/components/StorageEncryption";
import { StorageGuard } from "@/components/StorageGuard";
import { useI18n } from "@/i18n";

export default function StorageGuardPage() {
  const { t } = useI18n();
  return (
    <RequireAuth>
      <RequireCapability capability="admin.storage">
        <AdminShell title={t("storageGuard.pageTitle")}>
          <StorageGuard />
          {/* P105-S59: encryption of the stored documents. */}
          <StorageEncryption />
        </AdminShell>
      </RequireCapability>
    </RequireAuth>
  );
}
