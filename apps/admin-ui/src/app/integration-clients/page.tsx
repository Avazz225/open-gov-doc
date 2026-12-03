"use client";

import { AdminShell } from "@/components/AdminShell";
import { IntegrationClients } from "@/components/IntegrationClients";
import { RequireAuth } from "@/components/RequireAuth";
import { RequireCapability } from "@/components/RequireCapability";
import { WebhookSubscriptions } from "@/components/WebhookSubscriptions";
import { useI18n } from "@/i18n";

// Fachverfahren-Anbindungen (P105-S28, ADR 0287); webhook subscriptions
// below the connections (P105-S33).
export default function IntegrationClientsPage() {
  const { t } = useI18n();
  return (
    <RequireAuth>
      <RequireCapability capability="admin.user_management">
        <AdminShell title={t("integrationClients.pageTitle")}>
          <div className="flex flex-col gap-8">
            <IntegrationClients />
            <WebhookSubscriptions />
          </div>
        </AdminShell>
      </RequireCapability>
    </RequireAuth>
  );
}
