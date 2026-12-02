"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { useI18n } from "@/i18n";
import { AccountMenu } from "./AccountMenu";
import { MaintenanceBanner } from "./MaintenanceBanner";
import { usePageTitle } from "../../../../libs/dms-a11y/usePageTitle";

// Lean shell (concept 8: "lean focus on approval tasks only") - originally
// two areas, a third ("Team") added in post-roadmap phase 31 session 11 for
// the supervisor/team task oversight view, a fourth ("Vorgänge"/"Cases")
// added in Post-Roadmap Phase 74 Session 1 (ADR 0141's own named gap: a
// reviewer working a case-bound task previously had no case-context view)
// - still a simple tab bar instead of full page navigation like AdminShell
// (admin-ui). Same header pattern (title/theme/logout) as the other apps.
// Narrow widths (P83-S11, ADR 0238 Decision 2): the four tabs scroll inside
// their own strip. Language, theme and log out sit behind the user name in
// AccountMenu at every width (P86-S1), so the tab row stays free.
export function Shell({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const pathname = usePathname();

  const tabClass = (active: boolean) =>
    active
      ? "border-b-2 border-accent pb-1 font-semibold text-fg no-underline"
      : "pb-1 text-fg no-underline opacity-70";

  // P105-S22 (ADR 0286, WCAG 2.4.2): the page title names the active tab.
  const [pageTitle, setPageTitle] = useState<string | null>(null);
  useEffect(() => {
    const active = document.querySelector<HTMLAnchorElement>(
      'nav[data-shell-nav] a[aria-current="page"]'
    );
    setPageTitle(active ? `${active.textContent} – ${t("meta.title")}` : t("meta.title"));
  }, [pathname, t]);
  usePageTitle(pageTitle);

  return (
    <div className="mx-auto max-w-[1100px] p-4 md:p-6">
      {/* Skip link (2.4.1): the first focusable element, visible on focus. */}
      <a href="#main" className="skip-link">
        {t("a11y.skipToContent")}
      </a>
      <MaintenanceBanner />
      <header className="mb-6 flex items-center justify-between gap-4 border-b border-border pb-3">
        <nav
          className="dms-scroll-x dms-tab-strip min-w-0 gap-6"
          aria-label={t("a11y.mainNav")}
          data-shell-nav=""
        >
          <Link
            href="/"
            className={tabClass(pathname === "/")}
            aria-current={pathname === "/" ? "page" : undefined}
          >
            {t("nav.tasks")}
          </Link>
          <Link
            href="/approvals/"
            className={tabClass(Boolean(pathname?.startsWith("/approvals")))}
            aria-current={Boolean(pathname?.startsWith("/approvals")) ? "page" : undefined}
          >
            {t("nav.approvals")}
          </Link>
          <Link
            href="/team/"
            className={tabClass(Boolean(pathname?.startsWith("/team")))}
            aria-current={Boolean(pathname?.startsWith("/team")) ? "page" : undefined}
          >
            {t("nav.team")}
          </Link>
          <Link
            href="/cases/"
            className={tabClass(Boolean(pathname?.startsWith("/cases")))}
            aria-current={Boolean(pathname?.startsWith("/cases")) ? "page" : undefined}
          >
            {t("nav.cases")}
          </Link>
        </nav>
        <AccountMenu />
      </header>
      <main id="main" tabIndex={-1} className="outline-none">
        {children}
      </main>
    </div>
  );
}
