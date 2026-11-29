"use client";

import { Calculator } from "lucide-react";
import { useI18n } from "@/i18n";
import { UiIcon } from "@/lib/ui-icons";

// A computed attribute in a form (P102-S4, ADR 0276): read-only, its value
// from the live preview (or the stored one until the preview answers), marked
// „berechnet" with the expression on hover.
export function ComputedField({
  label,
  value,
  expression,
  fieldInput,
  type,
}: {
  label: string;
  value: unknown;
  expression: string;
  fieldInput: string;
  // A date shows like the date inputs beside it, not as ISO text.
  type?: string;
}) {
  const { t, locale } = useI18n();
  const shown = formatValue(value, type, locale);
  return (
    <label className="computed-field">
      <span className="computed-field-label">
        {label}{" "}
        <span className="badge computed-badge" title={expression}>
          <UiIcon icon={Calculator} /> {t("computed.badge")}
        </span>
      </span>
      <input
        value={shown}
        readOnly
        aria-readonly="true"
        placeholder={t("computed.emptyPlaceholder")}
        title={t("computed.hint", { expression })}
        className={`${fieldInput} computed-field-input`}
      />
    </label>
  );
}

function formatValue(value: unknown, type: string | undefined, locale: string): string {
  if (value === null || value === undefined) return "";
  if (type === "date" && typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)) {
    const [year, month, day] = value.split("-").map(Number);
    return new Date(year, month - 1, day).toLocaleDateString(locale === "en" ? "en-GB" : "de-DE", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
    });
  }
  return String(value);
}
