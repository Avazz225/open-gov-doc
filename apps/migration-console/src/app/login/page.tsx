"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import { ApiError, useAuth } from "@/lib/auth-context";
import { useBranding } from "@/lib/branding-context";
import { LoginIllustration } from "@/components/LoginIllustration";

// Direct links (post-roadmap feature, Phase 27, ADR 0106): only same-origin
// relative paths starting with exactly one "/" are honored - "//" or "/\\"
// are browser-recognized protocol-relative URLs, the classic open-redirect
// vector for a "returnTo" parameter.
function sanitizeReturnTo(value: string | null): string {
  if (value && /^\/(?!\/|\\)/.test(value)) {
    return value;
  }
  return "/";
}

export default function LoginPage() {
  const { login, user, isLoading } = useAuth();
  const router = useRouter();
  const { t } = useI18n();
  const { productName } = useBranding();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!isLoading && user) {
      router.replace(sanitizeReturnTo(new URLSearchParams(window.location.search).get("returnTo")));
    }
  }, [isLoading, user, router]);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(username, password);
      router.replace(sanitizeReturnTo(new URLSearchParams(window.location.search).get("returnTo")));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("login.error"));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="flex min-h-screen flex-col items-center justify-center p-6">
      {/* The illustration renders nothing below 1200px or in high contrast
          (ADR 0237) - the card then stands alone, centered, exactly as before.
          Beside it, the card's top edge lines up exactly with the pane's
          (items-start): centered, their edges would sit a near-miss apart. */}
      <div className="flex w-full items-start justify-center gap-12">
        <LoginIllustration />
        <div className="box-border w-full max-w-sm rounded-lg border border-border bg-surface p-8 shadow-lg">
          <h1 className="text-xl font-bold text-surface-fg">{productName ?? t("login.heading")}</h1>
          <form className="mt-6 flex flex-col gap-4" onSubmit={handleSubmit}>
            <div className="flex flex-col gap-1.5">
              <label htmlFor="username" className="text-sm font-medium text-surface-fg">
                {t("login.username")}
              </label>
              <input
                id="username"
                name="username"
                autoComplete="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
                className="box-border w-full rounded-md border border-border bg-bg px-3 py-2 text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg"
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <label htmlFor="password" className="text-sm font-medium text-surface-fg">
                {t("login.password")}
              </label>
              <input
                id="password"
                name="password"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                className="box-border w-full rounded-md border border-border bg-bg px-3 py-2 text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg"
              />
            </div>
            {error && (
              <p className="rounded-md bg-danger-bg px-3 py-2 text-sm text-danger" role="alert">
                {error}
              </p>
            )}
            <button
              type="submit"
              disabled={submitting}
              className="mt-2 box-border w-full rounded-md border-0 bg-accent px-4 py-2.5 font-medium text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? t("login.submitting") : t("login.submit")}
            </button>
          </form>
        </div>
      </div>
      {/* P105-S25 (ADR 0286): help and the accessibility statement, also before signing in. */}
      <nav aria-label={t("a11y.infoNav")} className="mt-4 flex justify-center gap-4 text-sm">
        <Link href="/hilfe/">{t("a11y.help")}</Link>
        <Link href="/barrierefreiheit/">{t("a11y.statement")}</Link>
      </nav>
    </main>
  );
}
