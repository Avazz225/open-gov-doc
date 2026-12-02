import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { orderedSteps, ProcessListView } from "@/components/ProcessListView";
import { I18nProvider } from "@/i18n";

// P105-S23 (ADR 0286 Decision 4): „Ablauf als Liste" edits the same model
// through bpmn-js's services. A stand-in modeler records the calls; axe runs
// on the real page in scripts/a11y-check.sh (this app has no jest-axe).

function node(id: string, type: string, name: string, x: number) {
  return {
    id,
    type,
    x,
    y: 100,
    outgoing: [] as unknown[],
    businessObject: { name, $instanceOf: (t: string) => t === "bpmn:FlowNode" },
  };
}

function model() {
  const start = node("Start", "bpmn:StartEvent", "Eingang", 100);
  const check = node("Check", "bpmn:UserTask", "Prüfen", 300);
  const end = node("End", "bpmn:EndEvent", "", 500);
  const loose = node("Loose", "bpmn:Task", "Ablage", 50);
  const flow = { id: "Flow_1", waypoints: [], source: start, target: check, businessObject: {} };
  const flow2 = {
    id: "Flow_2",
    waypoints: [],
    source: check,
    target: end,
    businessObject: { name: "ok" },
  };
  start.outgoing = [flow];
  check.outgoing = [flow2];
  const label = { id: "Start_label", type: "label", businessObject: {} };
  return { all: [end, loose, check, start, flow, flow2, label], start, check, end, loose, flow2 };
}

function fakeModeler(elements: unknown[]) {
  const services = {
    elementRegistry: { getAll: () => elements },
    modeling: {
      updateLabel: vi.fn(),
      removeElements: vi.fn(),
      removeConnection: vi.fn(),
      connect: vi.fn(),
    },
    elementFactory: {
      createShape: vi.fn((attrs: unknown) => ({ ...(attrs as object), id: "New" })),
    },
    autoPlace: { append: vi.fn((_source: unknown, shape: unknown) => shape) },
    selection: { select: vi.fn() },
    bpmnRules: { canConnect: vi.fn(() => true) },
  };
  return {
    services,
    on: vi.fn(),
    off: vi.fn(),
    get: (name: keyof typeof services) => services[name],
  };
}

function renderList(modeler: ReturnType<typeof fakeModeler>, onShowProperties = vi.fn()) {
  return render(
    <I18nProvider>
      <ProcessListView modeler={modeler} onShowProperties={onShowProperties} />
    </I18nProvider>
  );
}

describe("orderedSteps", () => {
  it("lists flow nodes in flow order from the start, unreachable ones after", () => {
    const m = model();
    expect(orderedSteps(m.all).map((s: { id: string }) => s.id)).toEqual([
      "Start",
      "Check",
      "End",
      "Loose",
    ]);
  });
});

describe("ProcessListView", () => {
  it("shows steps with their connections and edits them through the modeler", async () => {
    const m = model();
    const modeler = fakeModeler(m.all);
    const onShowProperties = vi.fn();
    renderList(modeler, onShowProperties);

    const steps = screen.getByRole("list", { name: "Schritte" });
    // The steps themselves; their connections are nested lists.
    const items = Array.from(steps.children) as HTMLElement[];
    expect(items).toHaveLength(4);
    expect(items[0]).toHaveTextContent("1. Startereignis");
    expect(
      within(items[2]).getByText("Endereignis (End)", { selector: "strong" })
    ).toBeInTheDocument();
    const outgoing = screen.getByRole("list", { name: "Verbindungen von Prüfen" });
    expect(outgoing).toHaveTextContent("→ Endereignis (End) („ok“)");

    const checkItem = items[1];
    fireEvent.change(within(checkItem).getByLabelText("Name"), {
      target: { value: "Fachlich prüfen" },
    });
    fireEvent.click(within(checkItem).getByRole("button", { name: "Umbenennen" }));
    expect(modeler.services.modeling.updateLabel).toHaveBeenCalledWith(m.check, "Fachlich prüfen");
    expect(screen.getByRole("status")).toHaveTextContent("Umbenannt in „Fachlich prüfen“.");

    fireEvent.click(within(checkItem).getByRole("button", { name: "Eigenschaften" }));
    expect(modeler.services.selection.select).toHaveBeenCalledWith(m.check);
    expect(onShowProperties).toHaveBeenCalled();

    fireEvent.click(within(outgoing).getByRole("button", { name: "Verbindung entfernen" }));
    expect(modeler.services.modeling.removeConnection).toHaveBeenCalledWith(m.flow2);
  });

  it("adds a step after another one and connects two steps", async () => {
    const m = model();
    const modeler = fakeModeler(m.all);
    renderList(modeler);

    const add = screen.getByRole("heading", { name: "Schritt hinzufügen" }).closest("form")!;
    fireEvent.click(within(add).getByRole("button", { name: "Hinzufügen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("nach welchem Schritt");
    fireEvent.change(within(add).getByLabelText("Art"), {
      target: { value: "bpmn:ExclusiveGateway" },
    });
    fireEvent.change(within(add).getByLabelText("Name"), { target: { value: "Betrag?" } });
    fireEvent.change(within(add).getByLabelText("Nach"), { target: { value: "Check" } });
    fireEvent.click(within(add).getByRole("button", { name: "Hinzufügen" }));
    expect(modeler.services.elementFactory.createShape).toHaveBeenCalledWith({
      type: "bpmn:ExclusiveGateway",
    });
    expect(modeler.services.autoPlace.append).toHaveBeenCalledWith(m.check, expect.anything());
    expect(modeler.services.modeling.updateLabel).toHaveBeenCalledWith(
      expect.objectContaining({ id: "New" }),
      "Betrag?"
    );

    const connect = screen.getByRole("heading", { name: "Schritte verbinden" }).closest("form")!;
    fireEvent.change(within(connect).getByLabelText("Von"), { target: { value: "Loose" } });
    fireEvent.change(within(connect).getByLabelText("Nach"), { target: { value: "End" } });
    fireEvent.click(within(connect).getByRole("button", { name: "Verbinden" }));
    expect(modeler.services.modeling.connect).toHaveBeenCalledWith(m.loose, m.end, {
      type: "bpmn:SequenceFlow",
    });

    modeler.services.bpmnRules.canConnect.mockReturnValue(false);
    fireEvent.click(within(connect).getByRole("button", { name: "Verbinden" }));
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("lassen sich nicht verbinden")
    );
  });
});
