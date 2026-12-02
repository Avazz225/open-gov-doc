"use client";

import { AdminShell } from "@/components/AdminShell";
import { IntegrationClients } from "@/components/IntegrationClients";
import { RequireAuth } from "@/components/RequireAuth";
import { RequireCapability } from "@/components/RequireCapability";
import { useI18n } from "@/i18n";

// Fachverfahren-Anbindungen (P105-S28, ADR 0287).
export default function IntegrationClientsPage() {
  const { t } = useI18n();
  return (
    <RequireAuth>
      <RequireCapability capability="admin.user_management">
        <AdminShell title={t("integrationClients.pageTitle")}>
          <IntegrationClients />
        </AdminShell>
      </RequireCapability>
    </RequireAuth>
  );
}
