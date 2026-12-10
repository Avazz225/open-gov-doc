"use client";

import { AdminShell } from "@/components/AdminShell";
import { RequireAuth } from "@/components/RequireAuth";
import { RequireCapability } from "@/components/RequireCapability";
import { ValueLists } from "@/components/ValueLists";
import { useI18n } from "@/i18n";

// Value lists (P108-S2, ADR 0292).
export default function ValueListsPage() {
  const { t } = useI18n();
  return (
    <RequireAuth>
      <RequireCapability capability="admin.object_config">
        <AdminShell title={t("valueLists.pageTitle")}>
          <ValueLists />
        </AdminShell>
      </RequireCapability>
    </RequireAuth>
  );
}
