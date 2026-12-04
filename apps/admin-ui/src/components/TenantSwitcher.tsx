"use client";

import { useEffect, useState } from "react";
import { Building2 } from "lucide-react";
import { useI18n } from "@/i18n";
import { getMyTenants, type TenantEntry } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// Switching between tenants (P105-S47, ADR 0288): a person who belongs to
// several tenants of the platform's shared realm sees here which one this is
// and reaches the others' administration (signing in there with the same
// account). Shown only for two tenants or more. Duplicated per app on purpose
// (ADR 0006); the same file exists in user-ui and admin-ui.
export function TenantSwitcher() {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [tenants, setTenants] = useState<TenantEntry[]>([]);

  useEffect(() => {
    if (!accessToken) return;
    let cancelled = false;
    getMyTenants(accessToken)
      .then((list) => {
        if (!cancelled) setTenants(list);
      })
      .catch(() => {
        // A standalone installation or an older auth-service: no switcher.
      });
    return () => {
      cancelled = true;
    };
  }, [accessToken]);

  if (tenants.length < 2) return null;
  const current = tenants.find((tenant) => tenant.current);
  const others = tenants.filter((tenant) => !tenant.current);
  return (
    <nav
      aria-label={t("tenants.navLabel")}
      className="flex flex-col gap-1 border-b border-border pb-2 text-sm"
    >
      <p className="m-0 flex items-center gap-1.5">
        <Building2 size={16} strokeWidth={1.75} aria-hidden="true" className="flex-none" />
        <span className="truncate">
          {t("tenants.current", { name: current?.display_name ?? "" })}
        </span>
      </p>
      <ul className="m-0 flex list-none flex-col gap-1 p-0">
        {others.map((tenant) => (
          <li key={tenant.id}>
            {tenant.admin_ui_url ? (
              <a
                href={tenant.admin_ui_url}
                className="flex min-h-10 items-center rounded-md px-2 hover:bg-hover-bg"
              >
                {t("tenants.switchTo", { name: tenant.display_name })}
              </a>
            ) : (
              <span className="flex min-h-10 items-center px-2 opacity-70">
                {t("tenants.noAddress", { name: tenant.display_name })}
              </span>
            )}
          </li>
        ))}
      </ul>
    </nav>
  );
}
