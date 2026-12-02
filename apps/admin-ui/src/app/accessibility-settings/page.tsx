"use client";

import { AccessibilitySettings } from "@/components/AccessibilitySettings";
import { AdminShell } from "@/components/AdminShell";
import { RequireAuth } from "@/components/RequireAuth";
import { RequireCapability } from "@/components/RequireCapability";
import { useI18n } from "@/i18n";

export default function AccessibilitySettingsPage() {
  const { t } = useI18n();
  return (
    <RequireAuth>
      <RequireCapability capability="admin.object_config">
        <AdminShell title={t("accessibilitySettings.pageTitle")}>
          <AccessibilitySettings />
        </AdminShell>
      </RequireCapability>
    </RequireAuth>
  );
}
