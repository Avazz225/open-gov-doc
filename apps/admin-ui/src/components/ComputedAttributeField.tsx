"use client";

import { useState } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  type AttributeType,
  type ExpressionCheck,
  type ObjectTypeAttribute,
  checkAttributeExpression,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// Computed attribute (P102-S4, ADR 0276): the expression of one attribute,
// a „Prüfen" that checks it as saving would (against the attributes as
// edited, not yet saved) and shows what it gives with sample values, and a
// short reference of the language.
export function ComputedAttributeField({
  name,
  type,
  expression,
  attributes,
  onChange,
  fieldInput,
  secondaryBtn,
}: {
  name: string;
  type: AttributeType;
  expression: string;
  attributes: ObjectTypeAttribute[];
  onChange: (expression: string) => void;
  fieldInput: string;
  secondaryBtn: string;
}) {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [result, setResult] = useState<ExpressionCheck | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function check() {
    if (!accessToken || !expression.trim()) return;
    setChecking(true);
    setError(null);
    try {
      setResult(
        await checkAttributeExpression(accessToken, {
          attributes,
          name: name.trim() || undefined,
          type,
          expression,
        })
      );
    } catch (err) {
      setResult(null);
      setError(err instanceof ApiError ? err.message : t("objectTypes.computed.checkFailed"));
    } finally {
      setChecking(false);
    }
  }

  const samples = result?.values ?? {};
  const sampleText = Object.entries(samples)
    .map(([field, value]) => `${field} = ${String(value)}`)
    .join(", ");

  return (
    <div className="computed-attribute">
      <label className="block">
        {t("objectTypes.computed.expressionLabel")}
        <textarea
          value={expression}
          onChange={(e) => {
            onChange(e.target.value);
            setResult(null);
          }}
          rows={2}
          maxLength={500}
          spellCheck={false}
          placeholder={t("objectTypes.computed.placeholder")}
          className={`${fieldInput} computed-attribute-input`}
        />
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          className={secondaryBtn}
          onClick={check}
          disabled={checking || !expression.trim()}
        >
          {checking ? t("objectTypes.computed.checking") : t("objectTypes.computed.check")}
        </button>
        {result?.ok && (
          <span className="text-sm" role="status">
            {t("objectTypes.computed.result", {
              value:
                result.value === null || result.value === undefined
                  ? t("objectTypes.computed.empty")
                  : String(result.value),
            })}
          </span>
        )}
        {result && !result.ok && (
          <span className="text-sm text-danger" role="alert">
            {result.error}
          </span>
        )}
        {error && (
          <span className="text-sm text-danger" role="alert">
            {error}
          </span>
        )}
      </div>
      {result?.ok && sampleText && (
        <p className="m-0 text-xs opacity-70">
          {t("objectTypes.computed.samples", { values: sampleText })}
        </p>
      )}
      <details className="text-sm">
        <summary>{t("objectTypes.computed.helpSummary")}</summary>
        <ul className="computed-attribute-help">
          <li>
            <code>Eingangsdatum + 14</code> – {t("objectTypes.computed.helpDays")}
          </li>
          <li>
            <code>round(Netto * 1.19, 2)</code> – {t("objectTypes.computed.helpNumbers")}
          </li>
          <li>
            <code>
              upper(Abteilung) + &quot;-&quot; + year(Eingangsdatum) + &quot;/&quot; + pad(Nummer,
              4)
            </code>{" "}
            – {t("objectTypes.computed.helpText")}
          </li>
          <li>
            <code>if(Betrag &gt; 10000, &quot;Großauftrag&quot;, &quot;Standard&quot;)</code> –{" "}
            {t("objectTypes.computed.helpIf")}
          </li>
          <li>
            <code>{"{Datum des Eingangs}"}</code> – {t("objectTypes.computed.helpBraces")}
          </li>
        </ul>
        <p className="m-0">
          {t("objectTypes.computed.helpFunctions")}{" "}
          <code>
            add_days, add_months, add_years, days_between, year, month, day, format_date, upper,
            lower, trim, left, right, pad, text, concat, round, abs, min, max, if, coalesce, empty
          </code>
        </p>
        <p className="m-0 opacity-80">{t("objectTypes.computed.helpEmpty")}</p>
      </details>
    </div>
  );
}
