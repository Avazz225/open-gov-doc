"use client";

import { AdminShell } from "@/components/AdminShell";
import { RegistryOverview } from "@/components/RegistryOverview";
import { SearchIndexRebuild } from "@/components/SearchIndexRebuild";
import { RequireAuth } from "@/components/RequireAuth";
import { RequireCapability } from "@/components/RequireCapability";
import { useI18n } from "@/i18n";

export default function RegistryPage() {
  const { t } = useI18n();
  return (
    <RequireAuth>
      <AdminShell title={t("registry.pageTitle")}>
        <RequireCapability capability="admin.monitoring">
          <RegistryOverview />
          <SearchIndexRebuild />
        </RequireCapability>
      </AdminShell>
    </RequireAuth>
  );
}
