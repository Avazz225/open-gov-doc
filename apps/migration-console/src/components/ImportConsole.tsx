"use client";

import { useState } from "react";
import { useI18n } from "@/i18n";
import { useAuth } from "@/lib/auth-context";
import { ImportRuns } from "./ImportRuns";
import { ImportConnections, ImportMappings } from "./ImportSettings";

// „Importläufe" (P105-S6, ADR 0283): migration from legacy systems through
// import-service - runs, saved mappings, CMIS connections. Needs
// `admin.import_management` (role domain-admin-import); without it the area
// says so instead of failing on every call.
const VIEWS = ["runs", "mappings", "connections"] as const;
type View = (typeof VIEWS)[number];

export function ImportConsole() {
  const { t } = useI18n();
  const { permissions } = useAuth();
  const [view, setView] = useState<View>("runs");

  if (!permissions.includes("admin.import_management")) {
    return (
      <section>
        <h1>{t("imports.heading")}</h1>
        <p role="alert" className="rounded-md bg-hover-bg p-3">
          {t("imports.forbidden")}
        </p>
      </section>
    );
  }

  return (
    <section>
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3 border-b border-border pb-2">
        <h1 className="m-0">{t("imports.heading")}</h1>
        <div role="tablist" aria-label={t("imports.heading")} className="dms-scroll-x dms-tab-strip gap-1">
          {VIEWS.map((value) => (
            <button
              key={value}
              type="button"
              role="tab"
              aria-selected={view === value}
              onClick={() => setView(value)}
              className={
                view === value
                  ? "rounded-md border-0 bg-accent-bg px-3 py-1 font-semibold text-fg"
                  : "rounded-md border-0 bg-transparent px-3 py-1 text-fg opacity-75 hover:bg-hover-bg"
              }
            >
              {t(`imports.view.${value}`)}
            </button>
          ))}
        </div>
      </div>
      {view === "runs" && <ImportRuns />}
      {view === "mappings" && <ImportMappings />}
      {view === "connections" && <ImportConnections />}
    </section>
  );
}
