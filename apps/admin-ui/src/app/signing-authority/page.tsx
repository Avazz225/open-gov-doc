"use client";

import { AdminShell } from "@/components/AdminShell";
import { RequireAuth } from "@/components/RequireAuth";
import { RequireCapability } from "@/components/RequireCapability";
import { SigningAuthority } from "@/components/SigningAuthority";
import { useI18n } from "@/i18n";

// Signing authority (P109-S3, ADR 0293 Decision 2).
export default function SigningAuthorityPage() {
  const { t } = useI18n();
  return (
    <RequireAuth>
      <RequireCapability capability="admin.signing_authority">
        <AdminShell title={t("signingAuthority.pageTitle")}>
          <SigningAuthority />
        </AdminShell>
      </RequireCapability>
    </RequireAuth>
  );
}
