"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import { ApiError, useAuth } from "@/lib/auth-context";
import { getSamlIdps, getSsoConfig, oidcAuthorize, type SamlIdpPublic } from "@/lib/api";
import { useBranding } from "@/lib/branding-context";
import { LoginIllustration } from "@/components/LoginIllustration";
import { usePageTitle } from "../../../../../libs/dms-a11y/usePageTitle";

// SSO/automatic login (post-roadmap feature): the storage key for
// the `state` value that `login/callback/page.tsx` checks against the
// `state` returned by Keycloak (CSRF/replay protection) - `sessionStorage`
// instead of `localStorage`, since the value is only needed for the
// duration of the redirect round trip, not across tabs/restarts.
const SSO_STATE_KEY = "dms.sso.state";
// Direct links (post-roadmap feature, Phase 27, ADR 0106): the SSO round
// trip through Keycloak can't carry `returnTo` as a query param (the
// `redirect_uri` is checked against a fixed origin allow-list, ADR 0062) -
// stashed in `sessionStorage` alongside SSO_STATE_KEY instead, read back by
// login/callback/page.tsx once the round trip completes.
const SSO_RETURN_TO_KEY = "dms.sso.returnTo";

// Direct links (post-roadmap feature, Phase 27, ADR 0106): only same-origin
// relative paths starting with exactly one "/" are honored - "//" or "/\"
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
  const { productName } = useBranding();
  const router = useRouter();
  const { t } = useI18n();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [ssoRedirecting, setSsoRedirecting] = useState(false);
  // SAML identity providers offered as „Anmelden über …" (P105-S10).
  const [idps, setIdps] = useState<SamlIdpPublic[]>([]);

  // P105-S19 (WCAG 2.4.2): the page title names the page, not only the app.
  usePageTitle(`${t("login.pageTitle")} – ${productName ?? t("meta.title")}`);

  useEffect(() => {
    if (!isLoading && user) {
      router.replace(sanitizeReturnTo(new URLSearchParams(window.location.search).get("returnTo")));
    }
  }, [isLoading, user, router]);

  // SSO/automatic login (post-roadmap feature): before the form, a
  // silent attempt to check whether an installation-wide SSO configuration is
  // active - if the machine holds a valid Kerberos ticket, Keycloak's
  // SPNEGO mechanism logs in automatically without this form ever becoming
  // visible; otherwise Keycloak shows its own form (no breakage). No
  // retry after an already-failed attempt
  // (`?ssoError=1`, set by `login/callback/page.tsx`) - otherwise
  // an infinite loop of redirects would result.
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("ssoError")) {
      setError(t("login.ssoError"));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (isLoading || user) return;
    const params = new URLSearchParams(window.location.search);
    if (params.get("ssoError")) return;

    let cancelled = false;
    Promise.all([getSsoConfig(), getSamlIdps().catch(() => [] as SamlIdpPublic[])])
      .then(async ([config, offered]) => {
        if (cancelled) return;
        setIdps(offered);
        if (!config.enabled) return;
        // With SSO on and exactly one identity provider, straight to it;
        // otherwise Keycloak's own page offers the choice (P105-S10).
        await startSso(offered.length === 1 ? offered[0].alias : undefined);
      })
      .catch(() => {
        // SSO configuration not retrievable - stays on the password form,
        // no error visible at this point (same principle as
        // handleDownload/handleOfficeLaunch in PreviewPane.tsx).
      });
    return () => {
      cancelled = true;
    };
    // `startSso` only reads `t` and the URL at call time; re-running this
    // effect for a new function identity would restart the SSO check.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isLoading, user]);

  async function startSso(idp?: string) {
    setSsoRedirecting(true);
    try {
      const state = crypto.randomUUID();
      window.sessionStorage.setItem(SSO_STATE_KEY, state);
      window.sessionStorage.setItem(
        SSO_RETURN_TO_KEY,
        sanitizeReturnTo(new URLSearchParams(window.location.search).get("returnTo"))
      );
      const redirectUri = `${window.location.origin}/login/callback/`;
      window.location.href = await oidcAuthorize(redirectUri, state, idp);
    } catch {
      setSsoRedirecting(false);
      setError(t("login.ssoError"));
    }
  }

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

  if (ssoRedirecting) {
    return (
      <main className="flex min-h-screen flex-col items-center justify-center p-6">
        <p className="text-sm text-fg">{t("login.ssoRedirecting")}</p>
      </main>
    );
  }

  return (
    <main className="flex min-h-screen flex-col items-center justify-center p-6">
      {/* The illustration renders nothing below 1200px or in high contrast
          (ADR 0237) - the card then stands alone, centered, exactly as before.
          Beside it, the card's top edge lines up exactly with the stage's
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
          {idps.length > 0 && (
            <div className="mt-6 flex flex-col gap-3">
              <div
                className="flex items-center gap-3 text-xs text-surface-fg opacity-70"
                aria-hidden="true"
              >
                <span className="h-px flex-1 bg-border" />
                {t("login.or")}
                <span className="h-px flex-1 bg-border" />
              </div>
              {idps.map((idp) => (
                <button
                  key={idp.alias}
                  type="button"
                  onClick={() => startSso(idp.alias)}
                  className="box-border w-full rounded-md border border-border bg-bg px-4 py-2.5 font-medium text-fg transition-colors hover:bg-hover-bg"
                >
                  {t("login.viaIdp", { name: idp.display_name })}
                </button>
              ))}
            </div>
          )}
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
