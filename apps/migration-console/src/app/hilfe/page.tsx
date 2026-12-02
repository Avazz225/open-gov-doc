"use client";

import Link from "next/link";
import { HelpContent, helpTitle } from "../../../../../libs/dms-a11y/HelpContent";
import { usePageTitle } from "../../../../../libs/dms-a11y/usePageTitle";

// The help (P105-S25, ADR 0286 Decision 5). Reachable without signing in: it is
// linked from the login page.
export default function HelpPage() {
  usePageTitle(`${helpTitle("migration-console")} – OG Doc`);
  return (
    <main id="main" className="a11y-page mx-auto max-w-[900px] p-4 md:p-6">
      <p className="m-0 mb-4">
        <Link href="/">Zurück zu OG Doc</Link>
      </p>
      <HelpContent app="migration-console" />
    </main>
  );
}
