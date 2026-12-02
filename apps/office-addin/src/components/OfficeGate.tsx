"use client";

import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { useI18n } from "@/i18n";
import { resolveLocaleFromDisplayLanguage, useLocale } from "@/lib/locale-context";
import { getHostDisplayLanguage, waitForOfficeReady } from "@/lib/office";

// Every interaction with `Office.context`/`Word.run` assumes that
// `Office.onReady()` has already resolved (office.js loads itself
// asynchronously, see layout.tsx <head> script tag) - this gate only
// renders the actual task pane content afterwards, identical principle
// to every official Office Add-in example.
//
// Since Phase 47 Session 2 (ADR 0167) this is also the one place that
// detects and applies Word's own display language
// (`Office.context.displayLanguage` is not valid before `Office.onReady()`
// resolves, same constraint as every other `Office.context` access) -
// `LocaleProvider` itself starts at `defaultLocale` and is switched here,
// exactly once, instead of exposing an in-app switcher.
// The help and the accessibility statement (P105-S25, ADR 0286) need no
// Office host and must open in a plain browser tab too: they pass the gate.
const HOSTLESS_PAGES = ["/hilfe", "/barrierefreiheit"];

export function OfficeGate({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? "";
  if (HOSTLESS_PAGES.some((page) => pathname.startsWith(page))) return <>{children}</>;
  return <HostGate>{children}</HostGate>;
}

function HostGate({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const { setLocale } = useLocale();
  const [ready, setReady] = useState(false);
  const [notInHost, setNotInHost] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    waitForOfficeReady()
      .then(({ inHost }) => {
        // Outside Word (a plain browser tab) office.js resolves without a
        // host: show a hint instead of a task pane that would fail on its
        // first Office.context call (P83-S5).
        if (!inHost) {
          setNotInHost(true);
          return;
        }
        setLocale(resolveLocaleFromDisplayLanguage(getHostDisplayLanguage()));
        setReady(true);
      })
      .catch(() => setError(t("officeGate.error")));
  }, [t, setLocale]);

  if (error) {
    return (
      <p className="p-3 text-sm text-danger" role="alert">
        {error}
      </p>
    );
  }
  if (notInHost) {
    return (
      <p className="p-3 text-sm" role="status">
        {t("officeGate.notInHost")}
      </p>
    );
  }
  if (!ready) {
    return <p className="p-3">{t("officeGate.loading")}</p>;
  }
  return <>{children}</>;
}
