"use client";

import { useState } from "react";
import { useI18n } from "@/i18n";
import { DmnDefinitionList } from "@/components/DmnDefinitionList";
import { ProcessDefinitionList } from "@/components/ProcessDefinitionList";
import { RequireAuth } from "@/components/RequireAuth";

type Tab = "processes" | "dmn";

// Two overview lists since P14-S4 (process definitions/DMN 1.3
// decision tables) - a simple tab switcher instead of two
// separate routes, since both play the same role ("configuration object of
// the workflow engine") and only one of the two lists is
// needed at a time.
function HomePageInner() {
  const { t } = useI18n();
  const [tab, setTab] = useState<Tab>("processes");

  const tabClass = (active: boolean) =>
    active
      ? "border-0 border-b-2 border-accent bg-transparent px-1 py-2 font-semibold text-fg"
      : "border-0 border-b-2 border-transparent bg-transparent px-1 py-2 text-fg opacity-70";

  return (
    <main id="main" tabIndex={-1} className="outline-none">
      {/* One row that scrolls on its own when narrow (P83-S10, ADR 0238 Decision 2) */}
      <div
        className="dms-scroll-x dms-tab-strip gap-2 px-4 pt-3 md:px-6"
        role="group"
        aria-label={t("a11y.views")}
      >
        <button
          type="button"
          className={tabClass(tab === "processes")}
          aria-pressed={tab === "processes"}
          onClick={() => setTab("processes")}
        >
          {t("nav.processesTab")}
        </button>
        <button
          type="button"
          className={tabClass(tab === "dmn")}
          aria-pressed={tab === "dmn"}
          onClick={() => setTab("dmn")}
        >
          {t("nav.dmnTab")}
        </button>
      </div>
      {tab === "processes" ? <ProcessDefinitionList /> : <DmnDefinitionList />}
    </main>
  );
}

export default function HomePage() {
  return (
    <RequireAuth>
      <HomePageInner />
    </RequireAuth>
  );
}
