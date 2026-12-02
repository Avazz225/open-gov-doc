"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  getAccessibilityConfig,
  putAccessibilityConfig,
  type AccessibilityConfig,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// The operator's part of the accessibility statement (P105-S25, ADR 0286
// Decision 5): publishing body, feedback contact, conciliation body, review
// date. Shown by every app's „Barrierefreiheit" page.

const EMPTY: AccessibilityConfig = {
  publisher: null,
  contact_email: null,
  contact_url: null,
  conciliation_body: null,
  conciliation_url: null,
  reviewed_on: null,
};

const fieldInput =
  "box-border w-full min-w-0 rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg";
const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg hover:opacity-90 disabled:opacity-50";

export function AccessibilitySettings() {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [config, setConfig] = useState<AccessibilityConfig | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!accessToken) return;
    getAccessibilityConfig(accessToken)
      .then((loaded) => setConfig({ ...EMPTY, ...loaded }))
      .catch((err) => {
        setError(err instanceof ApiError ? err.message : t("common.loadError"));
        setConfig(EMPTY);
      });
  }, [accessToken, t]);

  if (!config) return <p>{t("common.loading")}</p>;

  const set = (key: keyof AccessibilityConfig, value: string) =>
    setConfig((c) => (c ? { ...c, [key]: value || null } : c));

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!accessToken || !config) return;
    setNotice(null);
    if (!config.contact_email && !config.contact_url) {
      setError(t("accessibilitySettings.missingContact"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setConfig({ ...EMPTY, ...(await putAccessibilityConfig(accessToken, config)) });
      setNotice(t("accessibilitySettings.saved"));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.loadError"));
    } finally {
      setBusy(false);
    }
  }

  const field = (key: keyof AccessibilityConfig, label: string, type = "text", hint?: string) => (
    <label key={key}>
      {label}
      <input
        className={fieldInput}
        type={type}
        value={config[key] ?? ""}
        aria-describedby={hint ? `${key}-hint` : undefined}
        aria-invalid={error && hint ? true : undefined}
        onChange={(e) => set(key, e.target.value)}
      />
      {hint && (
        <span id={`${key}-hint`} className="text-sm opacity-70">
          {hint}
        </span>
      )}
    </label>
  );

  return (
    <div className="flex flex-col gap-4">
      <p className="m-0 text-sm opacity-80">{t("accessibilitySettings.intro")}</p>
      <form
        className="flex flex-col gap-4 rounded-lg border border-border p-4"
        onSubmit={save}
        noValidate
      >
        <div className="form-grid">
          {field("publisher", t("accessibilitySettings.publisher"))}
          {field(
            "contact_email",
            t("accessibilitySettings.contactEmail"),
            "email",
            t("accessibilitySettings.contactHint")
          )}
          {field("contact_url", t("accessibilitySettings.contactUrl"), "url")}
          {field("conciliation_body", t("accessibilitySettings.conciliationBody"))}
          {field("conciliation_url", t("accessibilitySettings.conciliationUrl"), "url")}
          {field("reviewed_on", t("accessibilitySettings.reviewedOn"), "date")}
        </div>
        {error && (
          <p className="m-0 text-danger" role="alert">
            {error}
          </p>
        )}
        <p className="m-0 text-sm" role="status">
          {notice}
        </p>
        <div className="flex flex-wrap gap-3">
          <button type="submit" className={primaryBtn} disabled={busy}>
            {t("common.save")}
          </button>
          <Link href="/barrierefreiheit/" className="self-center text-sm">
            {t("accessibilitySettings.preview")}
          </Link>
        </div>
      </form>
    </div>
  );
}
