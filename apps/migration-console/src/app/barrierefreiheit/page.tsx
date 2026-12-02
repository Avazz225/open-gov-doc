"use client";

import Link from "next/link";
import { AccessibilityStatement } from "../../../../../libs/dms-a11y/AccessibilityStatement";
import { GATEWAY_BASE_URL } from "@/lib/config";
import { usePageTitle } from "../../../../../libs/dms-a11y/usePageTitle";

// The accessibility statement (P105-S25, ADR 0286 Decision 5). Reachable without signing in: it is
// linked from the login page.
export default function AccessibilityPage() {
  usePageTitle("Erklärung zur Barrierefreiheit – OG Doc");
  return (
    <main id="main" className="a11y-page mx-auto max-w-[900px] p-4 md:p-6">
      <p className="m-0 mb-4">
        <Link href="/">Zurück zu OG Doc</Link>
      </p>
      <AccessibilityStatement app="migration-console" gatewayBaseUrl={GATEWAY_BASE_URL} />
    </main>
  );
}
