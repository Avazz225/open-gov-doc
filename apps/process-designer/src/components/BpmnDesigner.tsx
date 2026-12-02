"use client";

import BpmnModeler from "bpmn-js/lib/Modeler";
import {
  BpmnPropertiesPanelModule,
  BpmnPropertiesProviderModule,
  CamundaPlatformPropertiesProviderModule,
} from "bpmn-js-properties-panel";
import camundaModdleDescriptor from "camunda-bpmn-moddle/resources/camunda.json";
import { useEffect, useRef, useState } from "react";
import { SlidersHorizontal, X } from "lucide-react";
import { useI18n } from "@/i18n";
import type { FederationInstallation } from "./FederatedStepPropertiesProvider";
import { FederatedStepPropertiesProviderModule } from "./FederatedStepPropertiesProvider";
import { SignatureTaskPropertiesProviderModule } from "./SignatureTaskPropertiesProvider";
import { DmnValidationPropertiesProviderModule } from "./DmnValidationPropertiesProvider";
import type { LaneBindingOptions } from "./LaneBindingPropertiesProvider";
import { LaneBindingPropertiesProviderModule } from "./LaneBindingPropertiesProvider";
import { ProcessListView } from "./ProcessListView";
import { translateModule } from "@/lib/bpmn-translate";

import "bpmn-js/dist/assets/diagram-js.css";
import "bpmn-js/dist/assets/bpmn-js.css";
// The palette and context pad draw their icons with this font (missing
// before P105-S23, so the palette showed empty buttons).
import "bpmn-js/dist/assets/bpmn-font/css/bpmn-embedded.css";
import "@bpmn-io/properties-panel/assets/properties-panel.css";

export interface BpmnDesignerHandle {
  exportXml: () => Promise<string>;
  importXml: (xml: string) => Promise<void>;
}

interface BpmnDesignerProps {
  initialXml: string;
  // Injected statically when the modeler is created (7.4, P6-S9) - loaded
  // once by the calling `designer/page.tsx` before mounting (see
  // `lib/api.ts#listFederationInstallations`). Empty if no federation hub
  // is configured - `FederatedStepPropertiesProvider` then hides the
  // entire group.
  federationInstallations: FederationInstallation[];
  // Injected statically the same way (7.1, P71-S3) - every currently
  // loaded DMN family's `decision_id` (see
  // `lib/api.ts#listDmnDefinitions`), used by
  // `DmnValidationPropertiesProvider` to warn when a `businessRuleTask`'s
  // `camunda:decisionRef` doesn't match any of them.
  knownDecisionIds: string[];
  // Groups and roles a lane can be bound to (P93-S1), injected the same way.
  laneBindingOptions: LaneBindingOptions;
  onImportError?: (message: string) => void;
  // Callback prop instead of `forwardRef`/`useImperativeHandle` - avoids any
  // uncertainty about ref forwarding through `next/dynamic` (which this
  // component is loaded with, `{ssr:false}`, see designer/page.tsx) and
  // is just as expressive for the case needed here (the parent
  // component only needs `exportXml`/`importXml` after the modeler's
  // initialization).
  onReady?: (handle: BpmnDesignerHandle) => void;
}

// Manual `useRef`/`useEffect` mounting instead of a React wrapper - no
// actively maintained React wrapper for bpmn-js is available (`react-bpmn`
// stalled since 2020, see ADR 0026); bpmn-js manipulates the DOM directly
// anyway (its own SVG canvas), which isn't React-idiomatic. Loaded via
// `next/dynamic`/`{ssr:false}` by the calling code (direct
// DOM access on module import is incompatible with Next.js'
// build-time render pass under `output:"export"`).
export function BpmnDesigner({
  initialXml,
  federationInstallations,
  knownDecisionIds,
  laneBindingOptions,
  onImportError,
  onReady,
}: BpmnDesignerProps) {
  const canvasRef = useRef<HTMLDivElement>(null);
  const propertiesPanelRef = useRef<HTMLDivElement>(null);
  const { t, locale } = useI18n();
  // P105-S23 (ADR 0286 Decision 4): the modeler for the list view, and which
  // of the two views is shown. Both edit the same model; the canvas stays
  // mounted while the list is shown.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- bpmn-js has no types
  const [modeler, setModeler] = useState<any>(null);
  const [view, setView] = useState<"canvas" | "list">("canvas");

  useEffect(() => {
    if (!canvasRef.current || !propertiesPanelRef.current) return;

    const modeler = new BpmnModeler({
      container: canvasRef.current,
      propertiesPanel: { parent: propertiesPanelRef.current },
      additionalModules: [
        BpmnPropertiesPanelModule,
        BpmnPropertiesProviderModule,
        CamundaPlatformPropertiesProviderModule,
        SignatureTaskPropertiesProviderModule,
        FederatedStepPropertiesProviderModule,
        DmnValidationPropertiesProviderModule,
        LaneBindingPropertiesProviderModule,
        // Not a dedicated bpmn-js module, but a didi inline binding for the
        // static installation list (see FederatedStepPropertiesProvider.tsx).
        { federationInstallations: ["value", federationInstallations] },
        { knownDecisionIds: ["value", knownDecisionIds] },
        { laneBindingOptions: ["value", laneBindingOptions] },
        // German texts for the libraries' own UI (P105-S23, WCAG 3.1.2).
        translateModule(locale),
      ],
      moddleExtensions: { camunda: camundaModdleDescriptor },
    });
    setModeler(modeler);

    // The canvas (bpmn-js's focusable SVG) gets a name and the keyboard hint
    // (WCAG 4.1.2, 3.3.2); its single-key shortcuts only work while it has
    // focus (2.1.4).
    const svg = canvasRef.current.querySelector("svg");
    if (svg) {
      svg.setAttribute("role", "application");
      svg.setAttribute("aria-label", t("designer.canvasLabel"));
      svg.setAttribute("aria-describedby", "bpmn-canvas-hint");
    }

    onReady?.({
      exportXml: async () => {
        const { xml } = await modeler.saveXML({ format: true });
        return xml ?? "";
      },
      importXml: async (xml: string) => {
        await modeler.importXML(xml);
      },
    });

    modeler.importXML(initialXml).catch((err: unknown) => {
      onImportError?.(err instanceof Error ? err.message : String(err));
    });

    return () => {
      modeler.destroy();
    };
    // Only on the first mount - a later change to `initialXml` goes
    // through `importXml()` on the `onReady` handle (toolbar "Import file"),
    // no re-mounting of the entire canvas is needed/wanted.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Below 768px the 300px properties panel left the canvas ~70px (P83-S10,
  // ADR 0238 Decision 6). There it is hidden behind a toggle and opens as a
  // sheet over the canvas's right edge; from 768px it is the fixed column it
  // always was. The panel element stays mounted either way (only CSS
  // changes), because bpmn-js-properties-panel renders into it.
  const [propertiesOpen, setPropertiesOpen] = useState(false);

  // A hidden canvas has no size; after the list view bpmn-js measures again
  // and keeps the diagram in view.
  useEffect(() => {
    if (view === "canvas" && modeler) {
      modeler.get("canvas").resized();
      modeler.get("canvas").zoom("fit-viewport", "auto");
    }
  }, [view, modeler]);

  function showProperties() {
    setPropertiesOpen(true);
    propertiesPanelRef.current
      ?.querySelector<HTMLElement>("input, select, textarea, button")
      ?.focus();
  }

  const segment = (active: boolean) =>
    `rounded-md border px-3 py-1 text-sm ${active ? "border-accent bg-accent-bg font-semibold" : "border-border bg-bg"}`;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
        <div className="flex gap-1" role="group" aria-label={t("designer.viewSwitch")}>
          <button
            type="button"
            className={segment(view === "canvas")}
            aria-pressed={view === "canvas"}
            onClick={() => setView("canvas")}
          >
            {t("designer.viewCanvas")}
          </button>
          <button
            type="button"
            className={segment(view === "list")}
            aria-pressed={view === "list"}
            onClick={() => setView("list")}
          >
            {t("designer.viewList")}
          </button>
        </div>
        <p id="bpmn-canvas-hint" className="m-0 text-xs opacity-80">
          {t("designer.canvasHint")}
        </p>
      </div>
      <div className="relative flex min-h-0 flex-1">
        <div className={`min-w-0 flex-1 ${view === "list" ? "hidden" : ""}`} ref={canvasRef} />
        {view === "list" && modeler && (
          <ProcessListView modeler={modeler} onShowProperties={showProperties} />
        )}
        <button
          type="button"
          aria-expanded={propertiesOpen}
          aria-label={propertiesOpen ? t("designer.hideProperties") : t("designer.showProperties")}
          onClick={() => setPropertiesOpen((value) => !value)}
          className="absolute right-3 top-3 z-20 flex min-h-10 min-w-10 items-center justify-center rounded-md border border-border bg-bg text-fg shadow-sm transition-colors hover:bg-hover-bg md:hidden"
        >
          {propertiesOpen ? (
            <X size={18} strokeWidth={1.75} aria-hidden="true" />
          ) : (
            <SlidersHorizontal size={18} strokeWidth={1.75} aria-hidden="true" />
          )}
        </button>
        <div
          className={`overflow-y-auto border-l border-border bg-bg max-md:absolute max-md:inset-y-0 max-md:right-0 max-md:z-10 max-md:w-[min(300px,85%)] max-md:shadow-lg md:w-[300px] md:flex-shrink-0 ${
            propertiesOpen ? "" : "max-md:hidden"
          }`}
          ref={propertiesPanelRef}
        />
      </div>
    </div>
  );
}
