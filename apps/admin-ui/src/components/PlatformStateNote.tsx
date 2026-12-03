"use client";

import { useI18n } from "@/i18n";
import type { PlatformState } from "@/lib/api";

/**
 * Where a directory or SAML setting stands on a shared Keycloak (P105-S44,
 * ADR 0288): the platform applies it, so the tenant's admin sees whether it
 * is still waiting, applied, being removed or refused (with the reason).
 */
export function PlatformStateNote({
  state,
  error,
}: {
  state: NonNullable<PlatformState>;
  error?: string | null;
}) {
  const { t } = useI18n();
  const tone = state === "failed" ? "down" : state === "applied" ? "ok" : "warn";
  return (
    <p className="mt-2 mb-0 text-sm" role="status">
      <span className={`badge ${tone}`}>
        {t(`platformApply.state.${state}`, { error: error ?? "" })}
      </span>
    </p>
  );
}
