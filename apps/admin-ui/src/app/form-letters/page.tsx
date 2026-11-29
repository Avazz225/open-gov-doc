"use client";

import { AdminShell } from "@/components/AdminShell";
import { FormLetterTemplates } from "@/components/FormLetterTemplates";
import { RequireAuth } from "@/components/RequireAuth";
import { RequireCapability } from "@/components/RequireCapability";
import { useI18n } from "@/i18n";

// Form-letter templates (P102-S6, ADR 0277).
export default function FormLettersPage() {
  const { t } = useI18n();
  return (
    <RequireAuth>
      <RequireCapability capability="form_letter.manage">
        <AdminShell title={t("formLetters.pageTitle")}>
          <FormLetterTemplates />
        </AdminShell>
      </RequireCapability>
    </RequireAuth>
  );
}
