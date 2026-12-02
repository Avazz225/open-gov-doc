"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useRef, useState } from "react";
import { useI18n } from "@/i18n";
import { ApiError, createDmnDefinition, getDmnDefinition } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { RequireAuth } from "@/components/RequireAuth";
import type { DmnDesignerHandle } from "@/components/DmnDesigner";
import { usePageTitle } from "../../../../../libs/dms-a11y/usePageTitle";

const CAN_MANAGE_CAPABILITY = "admin.object_config";

// Minimal starter decision table as a template for "Create new" -
// dmn-js, like bpmn-js, always needs a valid, importable
// starting diagram (7.1, P14-S4).
const STARTER_DMN_XML = `<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="https://www.omg.org/spec/DMN/20191111/MODEL/" id="Definitions_1" name="definitions" namespace="http://camunda.org/schema/1.0/dmn">
  <decision id="Decision_1" name="Neue Entscheidungstabelle">
    <decisionTable id="DecisionTable_1" hitPolicy="UNIQUE">
      <input id="Input_1">
        <inputExpression id="InputExpression_1" typeRef="string">
          <text></text>
        </inputExpression>
      </input>
      <output id="Output_1" typeRef="string" />
    </decisionTable>
  </decision>
</definitions>`;

// `next/dynamic`/`{ssr:false}` - see designer/page.tsx (dmn-js, like
// bpmn-js, manipulates the DOM directly on module import).
const DmnDesigner = dynamic(() => import("@/components/DmnDesigner").then((m) => m.DmnDesigner), {
  ssr: false,
});

function DmnDesignerPageInner() {
  const { accessToken, permissions } = useAuth();
  const { t } = useI18n();
  const router = useRouter();
  const searchParams = useSearchParams();
  const id = searchParams.get("id");
  const canManage = permissions.includes(CAN_MANAGE_CAPABILITY);

  const [name, setName] = useState("");
  const [initialXml, setInitialXml] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const handleRef = useRef<DmnDesignerHandle | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  // `undefined` sentinel instead of `null` - see designer/page.tsx (P14-S4 finding):
  // `searchParams.get("id")` also returns `null` when `?id=` is missing,
  // a ref initialized with `null` would otherwise incorrectly
  // skip the initial render.
  const loadedForId = useRef<string | null | undefined>(undefined);

  if (loadedForId.current !== id) {
    loadedForId.current = id;
    if (id && accessToken) {
      getDmnDefinition(accessToken, Number(id))
        .then((definition) => {
          setName(definition.name);
          setInitialXml(definition.dmn_xml);
        })
        .catch(() => setLoadError(t("dmnDesigner.loadError")));
    } else {
      setName("");
      setInitialXml(STARTER_DMN_XML);
    }
  }

  const handleReady = useCallback((handle: DmnDesignerHandle) => {
    handleRef.current = handle;
  }, []);

  async function handleImportFile(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || !handleRef.current) return;
    try {
      const text = await file.text();
      await handleRef.current.importXml(text);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : t("dmnDesigner.importError"));
    }
  }

  async function handleExport() {
    if (!handleRef.current) return;
    const xml = await handleRef.current.exportXml();
    const blob = new Blob([xml], { type: "application/xml" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${name || "decision"}.dmn`;
    link.click();
    URL.revokeObjectURL(url);
  }

  async function handleSave() {
    if (!accessToken || !handleRef.current || !name.trim()) return;
    setIsSaving(true);
    setSaveError(null);
    setSaveSuccess(null);
    try {
      const xml = await handleRef.current.exportXml();
      const saved = await createDmnDefinition(accessToken, { name: name.trim(), dmnXml: xml });
      setSaveSuccess(t("dmnDesigner.saveSuccess", { version: saved.version }));
      router.replace(`/dmn-designer/?id=${saved.id}`);
    } catch (err) {
      setSaveError(err instanceof ApiError ? err.message : t("dmnDesigner.saveError"));
    } finally {
      setIsSaving(false);
    }
  }

  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1 text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1 text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";

  // P105-S23 (ADR 0286, WCAG 2.4.2): the page title names the table.
  const heading = id ? t("dmnDesigner.editHeading") : t("dmnDesigner.newHeading");
  usePageTitle(`${name.trim() ? `${name.trim()} – ` : ""}${heading} – ${t("meta.title")}`);

  return (
    <div className="flex h-screen flex-col">
      <header className="flex flex-wrap items-center gap-3 border-b border-border px-4 py-2">
        <h1 className="m-0 text-base">{heading}</h1>
        <Link href="/" className={`${secondaryBtn} inline-block no-underline`}>
          {t("common.back")}
        </Link>
        <label className="flex items-center gap-2 text-sm">
          {t("designer.nameLabel")}
          <input
            type="text"
            value={name}
            onChange={(event) => setName(event.target.value)}
            disabled={!canManage}
            className="box-border rounded-md border border-border bg-bg px-2 py-1 text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg"
          />
        </label>
        <span className="text-sm opacity-80">{t("dmnDesigner.nameHint")}</span>
        <input
          ref={fileInputRef}
          type="file"
          accept=".dmn,.xml"
          hidden
          onChange={handleImportFile}
        />
        <button
          type="button"
          onClick={() => fileInputRef.current?.click()}
          className={secondaryBtn}
        >
          {t("designer.importButton")}
        </button>
        <button type="button" onClick={handleExport} className={secondaryBtn}>
          {t("designer.exportButton")}
        </button>
        {canManage && (
          <button
            type="button"
            onClick={handleSave}
            disabled={isSaving || !name.trim()}
            className={primaryBtn}
          >
            {isSaving ? t("designer.saving") : t("designer.saveButton")}
          </button>
        )}
        {saveSuccess && (
          <span className="text-success" role="status">
            {saveSuccess}
          </span>
        )}
        {saveError && (
          <span className="text-danger" role="alert">
            {saveError}
          </span>
        )}
        {loadError && (
          <span className="text-danger" role="alert">
            {loadError}
          </span>
        )}
      </header>
      <main id="main" tabIndex={-1} className="flex min-h-0 flex-1 flex-col outline-none">
        {initialXml !== null && (
          <DmnDesigner
            initialXml={initialXml}
            onReady={handleReady}
            onImportError={(message) => setLoadError(message)}
          />
        )}
      </main>
    </div>
  );
}

// According to Next.js, `useSearchParams()` needs an enclosing Suspense
// boundary under `output:"export"`, see designer/page.tsx.
export default function DmnDesignerPage() {
  return (
    <RequireAuth>
      <Suspense fallback={null}>
        <DmnDesignerPageInner />
      </Suspense>
    </RequireAuth>
  );
}
