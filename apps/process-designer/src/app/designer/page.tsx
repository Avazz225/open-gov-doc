"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  createProcessDefinition,
  getProcessDefinition,
  isPendingApproval,
  listDmnDefinitions,
  listFederationInstallations,
  listLaneBindingOptions,
} from "@/lib/api";
import type { FederationInstallationSummary } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { RequireAuth } from "@/components/RequireAuth";
import type { BpmnDesignerHandle } from "@/components/BpmnDesigner";
import { usePageTitle } from "../../../../../libs/dms-a11y/usePageTitle";

const CAN_MANAGE_CAPABILITY = "admin.object_config";

// Minimal start-event diagram as a template for "Create new" - `bpmn-js`
// always needs a valid, importable starting diagram.
const STARTER_BPMN_XML = `<?xml version="1.0" encoding="UTF-8"?>
<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL"
  xmlns:bpmndi="http://www.omg.org/spec/BPMN/20100524/DI"
  xmlns:dc="http://www.omg.org/spec/DD/20100524/DC"
  id="Definitions_1" targetNamespace="http://bpmn.io/schema/bpmn">
  <bpmn:process id="Process_1" isExecutable="true">
    <bpmn:startEvent id="StartEvent_1" />
  </bpmn:process>
  <bpmndi:BPMNDiagram id="BPMNDiagram_1">
    <bpmndi:BPMNPlane id="BPMNPlane_1" bpmnElement="Process_1">
      <bpmndi:BPMNShape id="StartEvent_1_di" bpmnElement="StartEvent_1">
        <dc:Bounds x="173" y="102" width="36" height="36" />
      </bpmndi:BPMNShape>
    </bpmndi:BPMNPlane>
  </bpmndi:BPMNDiagram>
</bpmn:definitions>`;

// `next/dynamic`/`{ssr:false}`, because bpmn-js touches the DOM directly
// on module import (its own SVG canvas) - incompatible with Next.js'
// build-time render pass under `output:"export"`.
const BpmnDesigner = dynamic(
  () => import("@/components/BpmnDesigner").then((m) => m.BpmnDesigner),
  { ssr: false }
);

function DesignerPageInner() {
  const { accessToken, permissions } = useAuth();
  const { t } = useI18n();
  const router = useRouter();
  const searchParams = useSearchParams();
  const id = searchParams.get("id");
  const canManage = permissions.includes(CAN_MANAGE_CAPABILITY);

  const [name, setName] = useState("");
  const [initialXml, setInitialXml] = useState<string | null>(null);
  // `null` = not yet loaded - rendering of BpmnDesigner waits for this so that
  // the federation properties panel group (7.4, P6-S9) already gets the
  // correct installation list injected during the very first
  // construction of the modeler (see components/BpmnDesigner.tsx).
  const [laneBindingOptions, setLaneBindingOptions] = useState<{
    groups: string[];
    roles: string[];
  } | null>(null);
  const [federationInstallations, setFederationInstallations] = useState<
    FederationInstallationSummary[] | null
  >(null);
  // `null` = not yet loaded, same gating reasoning as `federationInstallations`
  // above (P71-S3, 7.1) - every currently loaded DMN family's `decision_id`,
  // for `DmnValidationPropertiesProvider`'s design-time `decisionRef` check.
  const [knownDecisionIds, setKnownDecisionIds] = useState<string[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const handleRef = useRef<BpmnDesignerHandle | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  // `undefined` as sentinel, NOT `null` - `searchParams.get("id")` also
  // returns `null` when `?id=` is missing (new creation); a `useRef<string |
  // null>(null)` would then incorrectly treat the initial render as "already
  // loaded" (`null !== null` is `false`) and never run the branch
  // below - `initialXml` would stay `null` forever, and the designer would never
  // be rendered (actually found during P14-S4 browser verification, affected
  // every new creation without `?id=`).
  const loadedForId = useRef<string | null | undefined>(undefined);

  if (loadedForId.current !== id) {
    loadedForId.current = id;
    if (id && accessToken) {
      getProcessDefinition(accessToken, Number(id))
        .then((definition) => {
          setName(definition.name);
          setInitialXml(definition.bpmn_xml);
        })
        .catch(() => setLoadError(t("designer.loadError")));
    } else {
      setName("");
      setInitialXml(STARTER_BPMN_XML);
    }
  }

  useEffect(() => {
    if (!accessToken) return;
    // Lane bindings (P93-S1): fail-open with empty lists - the panel then
    // offers only "nicht gebunden" and shows an existing binding as unknown.
    listLaneBindingOptions(accessToken)
      .then(setLaneBindingOptions)
      .catch(() => setLaneBindingOptions({ groups: [], roles: [] }));
  }, [accessToken]);

  useEffect(() => {
    if (!accessToken) return;
    listFederationInstallations(accessToken)
      .then(setFederationInstallations)
      // Fail-open instead of blocking the whole designer - without a reachable
      // hub, the federation group simply stays hidden.
      .catch(() => setFederationInstallations([]));
  }, [accessToken]);

  useEffect(() => {
    if (!accessToken) return;
    listDmnDefinitions(accessToken)
      .then((definitions) => setKnownDecisionIds(definitions.map((d) => d.decision_id)))
      // Fail-open, same reasoning as federation installations above - a
      // temporarily unreachable list must not block the whole designer,
      // it only means the validation warning can't fire this session.
      .catch(() => setKnownDecisionIds([]));
  }, [accessToken]);

  const handleReady = useCallback((handle: BpmnDesignerHandle) => {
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
      setLoadError(err instanceof Error ? err.message : t("designer.importError"));
    }
  }

  async function handleExport() {
    if (!handleRef.current) return;
    const xml = await handleRef.current.exportXml();
    const blob = new Blob([xml], { type: "application/xml" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${name || "process"}.bpmn`;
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
      const saved = await createProcessDefinition(accessToken, {
        name: name.trim(),
        bpmnXml: xml,
      });
      if (isPendingApproval(saved)) {
        // Post-roadmap Phase 21 Session 4 (ADR 0087): with approval requirement
        // enabled, there is not yet a process definition to
        // navigate to - a second admin must first confirm the
        // approval request.
        setSaveSuccess(t("designer.savePendingApproval"));
      } else {
        setSaveSuccess(t("designer.saveSuccess", { version: saved.version }));
        router.replace(`/designer/?id=${saved.id}`);
      }
    } catch (err) {
      setSaveError(err instanceof ApiError ? err.message : t("designer.saveError"));
    } finally {
      setIsSaving(false);
    }
  }

  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1 text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1 text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";

  // P105-S23 (ADR 0286, WCAG 2.4.2): the page title names the definition.
  const heading = id ? t("designer.editHeading") : t("designer.newHeading");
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
            id="process-name"
            type="text"
            value={name}
            onChange={(event) => setName(event.target.value)}
            disabled={!canManage}
            className="box-border rounded-md border border-border bg-bg px-2 py-1 text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg"
          />
        </label>
        <span className="text-sm opacity-80">{t("designer.nameHint")}</span>
        <input
          ref={fileInputRef}
          type="file"
          accept=".bpmn,.xml"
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
        {initialXml !== null &&
          federationInstallations !== null &&
          knownDecisionIds !== null &&
          laneBindingOptions !== null && (
            <BpmnDesigner
              initialXml={initialXml}
              federationInstallations={federationInstallations}
              knownDecisionIds={knownDecisionIds}
              laneBindingOptions={laneBindingOptions}
              onReady={handleReady}
              onImportError={(message) => setLoadError(message)}
            />
          )}
      </main>
    </div>
  );
}

// According to Next.js, `useSearchParams()` needs an enclosing Suspense
// boundary under `output:"export"`, otherwise the static build fails.
export default function DesignerPage() {
  return (
    <RequireAuth>
      <Suspense fallback={null}>
        <DesignerPageInner />
      </Suspense>
    </RequireAuth>
  );
}
