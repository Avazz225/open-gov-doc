"use client";

import { useEffect } from "react";

// The page title (WCAG 2.4.2, P105-S25, ADR 0286). Setting `document.title`
// once in an effect is not enough with the App Router: the root layout's
// metadata `<title>` is reconciled after hydration (and the branding context
// sets the product name), which put the bare app name back over every page
// title set since P105-S19 — found live in P105-S25. The title is applied and
// re-applied whenever something in `<head>` changes it.
export function usePageTitle(title: string | null | undefined): void {
  useEffect(() => {
    if (!title) return;
    const apply = () => {
      if (document.title !== title) document.title = title;
    };
    apply();
    const observer = new MutationObserver(apply);
    observer.observe(document.head, { subtree: true, childList: true, characterData: true });
    return () => observer.disconnect();
  }, [title]);
}
