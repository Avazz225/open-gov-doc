import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { BpmnDesigner, type BpmnDesignerHandle } from "@/components/BpmnDesigner";
import { I18nProvider } from "@/i18n";

// The designer reads translations since P83-S10 (properties toggle label).
const wrapper = I18nProvider;

// jsdom has no real canvas/SVG layout engine (see plan, "No browser
// in this development environment") - `bpmn-js` itself is therefore mocked;
// only that `BpmnDesigner` instantiates/calls it with the expected arguments
// is verified, not the visual rendering.
const importXMLMock = vi.fn().mockResolvedValue({ warnings: [] });
const saveXMLMock = vi.fn().mockResolvedValue({ xml: "<exported/>" });
const destroyMock = vi.fn();
const modelerConstructorMock = vi.fn();

vi.mock("bpmn-js/lib/Modeler", () => ({
  default: class MockModeler {
    constructor(options: unknown) {
      modelerConstructorMock(options);
    }
    importXML = importXMLMock;
    saveXML = saveXMLMock;
    destroy = destroyMock;
    // P105-S23: the canvas service (measured again after the list view) and
    // the event bus the list view listens on.
    get = () => ({ resized: vi.fn(), zoom: vi.fn() });
    on = vi.fn();
    off = vi.fn();
  },
}));

vi.mock("bpmn-js-properties-panel", () => ({
  BpmnPropertiesPanelModule: { __mock: "BpmnPropertiesPanelModule" },
  BpmnPropertiesProviderModule: { __mock: "BpmnPropertiesProviderModule" },
  CamundaPlatformPropertiesProviderModule: { __mock: "CamundaPlatformPropertiesProviderModule" },
  useService: vi.fn(),
}));

vi.mock("@bpmn-io/properties-panel", () => ({
  CheckboxEntry: vi.fn(),
  Group: vi.fn(),
  SelectEntry: vi.fn(),
  TextFieldEntry: vi.fn(),
  isCheckboxEntryEdited: vi.fn(),
  isSelectEntryEdited: vi.fn(),
  isTextFieldEntryEdited: vi.fn(),
}));

const STARTER_XML = "<bpmn:definitions />";

describe("BpmnDesigner", () => {
  beforeEach(() => {
    modelerConstructorMock.mockClear();
    importXMLMock.mockClear();
    importXMLMock.mockResolvedValue({ warnings: [] });
    saveXMLMock.mockClear();
    destroyMock.mockClear();
  });

  it("instantiates the modeler with the properties panel modules and imports the initial XML", async () => {
    render(
      <BpmnDesigner initialXml={STARTER_XML} federationInstallations={[]} knownDecisionIds={[]}
        laneBindingOptions={{ groups: [], roles: [] }} />,
      { wrapper }
    );

    expect(modelerConstructorMock).toHaveBeenCalledTimes(1);
    const options = modelerConstructorMock.mock.calls[0][0] as {
      additionalModules: unknown[];
    };
    // 4 previous modules + FederatedStepPropertiesProviderModule + its didi
    // inline binding (P6-S9) + DmnValidationPropertiesProviderModule + its
    // own didi inline binding (P71-S3) + LaneBindingPropertiesProviderModule
    // and its options binding (P93-S1) + the German translate service
    // (P105-S23).
    expect(options.additionalModules).toHaveLength(11);
    expect((options.additionalModules[10] as { translate: [string, (t: string) => string] }).translate[1]("Append task")).toBe("Aufgabe anhängen");

    await waitFor(() => expect(importXMLMock).toHaveBeenCalledWith(STARTER_XML));
  });

  it("reports an import error via onImportError when importXML rejects", async () => {
    importXMLMock.mockRejectedValueOnce(new Error("kaputte Datei"));
    const onImportError = vi.fn();

    render(
      <BpmnDesigner
        initialXml={STARTER_XML}
        federationInstallations={[]}
        knownDecisionIds={[]}
        laneBindingOptions={{ groups: [], roles: [] }}
        onImportError={onImportError}
      />,
      { wrapper }
    );

    await waitFor(() => expect(onImportError).toHaveBeenCalledWith("kaputte Datei"));
  });

  it("exposes exportXml/importXml via onReady", async () => {
    let handle: BpmnDesignerHandle | null = null;
    render(
      <BpmnDesigner
        initialXml={STARTER_XML}
        federationInstallations={[]}
        knownDecisionIds={[]}
        laneBindingOptions={{ groups: [], roles: [] }}
        onReady={(h) => {
          handle = h;
        }}
      />,
      { wrapper }
    );

    await waitFor(() => expect(handle).not.toBeNull());

    await act(async () => {
      const xml = await handle!.exportXml();
      expect(xml).toBe("<exported/>");
    });
    expect(saveXMLMock).toHaveBeenCalledWith({ format: true });

    await act(async () => {
      await handle!.importXml("<new/>");
    });
    expect(importXMLMock).toHaveBeenCalledWith("<new/>");
  });

  it("destroys the modeler on unmount", async () => {
    const { unmount } = render(
      <BpmnDesigner initialXml={STARTER_XML} federationInstallations={[]} knownDecisionIds={[]}
        laneBindingOptions={{ groups: [], roles: [] }} />,
      { wrapper }
    );
    await waitFor(() => expect(modelerConstructorMock).toHaveBeenCalledTimes(1));

    unmount();

    expect(destroyMock).toHaveBeenCalledTimes(1);
  });

  it("hides the properties panel behind a toggle below 768px (P83-S10, ADR 0238 Decision 6)", () => {
    const { container } = render(
      <BpmnDesigner initialXml={STARTER_XML} federationInstallations={[]} knownDecisionIds={[]}
        laneBindingOptions={{ groups: [], roles: [] }} />,
      { wrapper }
    );
    const toggle = screen.getByRole("button", { name: "Eigenschaften anzeigen" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    // The panel stays mounted (bpmn-js renders into it); only its narrow-width class changes.
    const panel = container.querySelector(".overflow-y-auto") as HTMLElement;
    expect(panel.className).toContain("max-md:hidden");

    fireEvent.click(toggle);
    expect(screen.getByRole("button", { name: "Eigenschaften ausblenden" })).toHaveAttribute(
      "aria-expanded",
      "true"
    );
    expect(panel.className).not.toContain("max-md:hidden");
  });
});
