"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";

// Placing an area or a point on a page without a pointer (P105-S20, ADR 0286
// Decision 3, WCAG 2.1.1 and 2.5.7): the same result as drawing with the
// mouse, entered as percentages of the page. While the values are valid the
// caller shows the area as a preview on the page.
export interface PercentRect {
  x: number;
  y: number;
  w: number;
  h: number;
}

function parse(value: string): number | null {
  if (value.trim() === "") return null;
  const n = Number(value.replace(",", "."));
  return Number.isFinite(n) ? n : null;
}

export function AreaForm({
  mode,
  submitLabel,
  onPreview,
  onSubmit,
}: {
  // "area": position and size; "point": position only (a note).
  mode: "area" | "point";
  submitLabel: string;
  onPreview?: (rect: PercentRect | null) => void;
  onSubmit: (rect: PercentRect) => void;
}) {
  const { t } = useI18n();
  const [values, setValues] = useState({ x: "", y: "", w: "", h: "" });
  const [error, setError] = useState<string | null>(null);

  const x = parse(values.x);
  const y = parse(values.y);
  const w = mode === "area" ? parse(values.w) : 2;
  const h = mode === "area" ? parse(values.h) : 2;
  const complete = x !== null && y !== null && w !== null && h !== null;
  const inRange = complete && x >= 0 && y >= 0 && w > 0 && h > 0 && x + w <= 100 && y + h <= 100;

  useEffect(() => {
    onPreview?.(inRange ? { x: x!, y: y!, w: w!, h: h! } : null);
    // Only the values matter; onPreview is a setter from the caller.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [inRange, x, y, w, h]);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!inRange) {
      setError(mode === "area" ? t("areaForm.errorArea") : t("areaForm.errorPoint"));
      return;
    }
    setError(null);
    onSubmit({ x: x!, y: y!, w: w!, h: h! });
    setValues({ x: "", y: "", w: "", h: "" });
  }

  const field = "box-border w-20 rounded-md border border-border bg-bg px-2 py-1 text-sm text-fg";
  const fields: { key: keyof typeof values; label: string }[] =
    mode === "area"
      ? [
          { key: "x", label: t("areaForm.left") },
          { key: "y", label: t("areaForm.top") },
          { key: "w", label: t("areaForm.width") },
          { key: "h", label: t("areaForm.height") },
        ]
      : [
          { key: "x", label: t("areaForm.left") },
          { key: "y", label: t("areaForm.top") },
        ];
  const errorId = `area-form-error-${mode}`;

  return (
    <form className="flex flex-wrap items-end gap-2" onSubmit={submit} noValidate>
      {fields.map(({ key, label }) => (
        <label key={key} className="flex flex-col gap-1 text-sm">
          {label}
          <input
            className={field}
            inputMode="decimal"
            value={values[key]}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? errorId : undefined}
            onChange={(event) => setValues((v) => ({ ...v, [key]: event.target.value }))}
          />
        </label>
      ))}
      <button
        type="submit"
        className="rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg hover:bg-accent-bg"
      >
        {submitLabel}
      </button>
      {error && (
        <p id={errorId} className="m-0 w-full text-sm text-danger" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}
