"use client";

import { AdminShell } from "@/components/AdminShell";
import { DirectorySettings } from "@/components/DirectorySettings";
import { RequireAuth } from "@/components/RequireAuth";
import { RequireCapability } from "@/components/RequireCapability";
import { useI18n } from "@/i18n";

export default function DirectoryPage() {
  const { t } = useI18n();
  return (
    <RequireAuth>
      <RequireCapability capability="admin.user_management">
        <AdminShell title={t("directory.pageTitle")}>
          <DirectorySettings />
        </AdminShell>
      </RequireCapability>
    </RequireAuth>
  );
}
