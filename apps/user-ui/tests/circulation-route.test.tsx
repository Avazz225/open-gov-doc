import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CirculationRouteSection, NewCirculationSection } from "@/components/CirculationRoute";
import { I18nProvider } from "@/i18n";
import type { CirculationRoute, RouteStep } from "@/lib/api";

const api = vi.hoisted(() => ({
  getCirculationRoute: vi.fn(),
  addRouteStep: vi.fn(),
  removeRouteStep: vi.fn(),
  reorderRoute: vi.fn(),
  recallRouteStep: vi.fn(),
  closeRouteStep: vi.fn(),
  createCase: vi.fn(),
  listProcessDefinitions: vi.fn(),
  lookupUserByUsername: vi.fn(),
  listRoutePresets: vi.fn(),
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    ...Object.fromEntries(
      Object.keys(api).map((name) => [
        name,
        (...args: unknown[]) =>
          (api as Record<string, (...a: unknown[]) => unknown>)[name](...args),
      ])
    ),
  };
});

// Principal ids are shown by name; here the "name" is the id itself.
vi.mock("@/lib/usePrincipalNames", () => ({
  usePrincipalNames: () => ({ "id-alice": "Alice", "id-bob": "Bob", "id-carol": "Carol" }),
  principalName: (names: Record<string, string>, value: string | null) =>
    value ? (names[value] ?? value) : "",
}));

function step(id: string, assignee: string, status: RouteStep["status"], extra = {}): RouteStep {
  return {
    id,
    position: 0,
    kind: "mitzeichnen",
    assignee_type: "principal",
    assignee,
    note: null,
    status,
    added_by: "id-alice",
    added_at: "2026-11-24T08:00:00Z",
    closed_by: null,
    closed_at: null,
    close_reason: null,
    outcome: null,
    votum: null,
    versions_seen: null,
    refers_to: null,
    signing_basis: null,
    acting_for: null,
    ...extra,
  };
}

const route: CirculationRoute = {
  instance_id: "inst-1",
  instance_status: "running",
  workflow_version: 7,
  created_by: "id-alice",
  can_edit: true,
  steps: [
    step("s1", "id-bob", "current"),
    step("s2", "id-carol", "pending", { position: 1 }),
    step("s3", "Kasse", "pending", { position: 2, assignee_type: "group", kind: "zeichnen" }),
  ],
  closable: [],
};

function renderSection(documents?: { id: string; title: string; currentVersion: number }[]) {
  return render(
    <I18nProvider>
      <CirculationRouteSection token="t" instanceId="inst-1" documents={documents} />
    </I18nProvider>
  );
}

async function fillReason(text = "Haushalt betroffen") {
  fireEvent.change(await screen.findByLabelText("Begründung der Änderung"), {
    target: { value: text },
  });
}

describe("CirculationRouteSection", () => {
  beforeEach(() => {
    Object.values(api).forEach((fn) => fn.mockReset());
    api.getCirculationRoute.mockResolvedValue(route);
  });

  it("renders nothing for a case that isn't a circulation", async () => {
    api.getCirculationRoute.mockRejectedValue(new Error("404"));
    const { container } = renderSection();
    await waitFor(() => expect(api.getCirculationRoute).toHaveBeenCalled());
    expect(container.querySelector("section")).toBeNull();
  });

  it("shows the route with names and statuses", async () => {
    renderSection();
    const list = await screen.findByRole("list");
    const items = within(list).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("1. Mitzeichnen: Bob");
    expect(items[0]).toHaveTextContent("Liegt gerade hier");
    expect(items[2]).toHaveTextContent("3. Zeichnen: Gruppe Kasse");
  });

  it("adds a co-signer as the next step with the reason and version", async () => {
    api.lookupUserByUsername.mockResolvedValue({ id: "id-dora", username: "dora" });
    api.addRouteStep.mockResolvedValue(route);
    renderSection();
    await fillReason();
    const form = screen.getByRole("form", { name: "Schritt hinzufügen" });
    fireEvent.change(within(form).getByLabelText("Benutzername"), { target: { value: "dora" } });
    fireEvent.click(within(form).getByRole("button", { name: "Hinzufügen" }));

    await screen.findByText("Schritt hinzugefügt.");
    expect(api.addRouteStep).toHaveBeenCalledWith("t", "inst-1", {
      step: { kind: "mitzeichnen", assignee_type: "principal", assignee: "id-dora", note: null },
      index: 0,
      reason: "Haushalt betroffen",
      expectedVersion: 7,
      parallel: false,
      withCurrent: false,
    });
  });

  it("strikes and reorders only future steps, and needs a reason first", async () => {
    api.removeRouteStep.mockResolvedValue(route);
    api.reorderRoute.mockResolvedValue(route);
    renderSection();
    const strike = await screen.findByRole("button", { name: "Carol streichen" });
    expect(strike).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Bob streichen" })).toBeNull();

    await fillReason("im Urlaub");
    fireEvent.click(strike);
    await screen.findByText("Schritt gestrichen.");
    expect(api.removeRouteStep).toHaveBeenCalledWith("t", "inst-1", "s2", {
      reason: "im Urlaub",
      expectedVersion: 7,
    });

    await fillReason("Zeichnung vorziehen");
    fireEvent.click(screen.getByRole("button", { name: "Gruppe Kasse nach vorn" }));
    await screen.findByText("Reihenfolge geändert.");
    expect(api.reorderRoute).toHaveBeenCalledWith("t", "inst-1", {
      groups: [["s3"], ["s2"]],
      reason: "Zeichnung vorziehen",
      expectedVersion: 7,
    });
  });

  it("recalls the current step back to the author", async () => {
    api.recallRouteStep.mockResolvedValue(route);
    renderSection();
    await fillReason("Anlage fehlt");
    fireEvent.click(screen.getByRole("button", { name: "Zurückholen …" }));
    const form = screen.getByRole("form", { name: "Aktuellen Schritt zurückholen und umleiten" });
    expect(within(form).getByLabelText("Umleiten an")).toHaveDisplayValue("Verfasser/in (Alice)");
    fireEvent.click(within(form).getByRole("button", { name: "Zurückholen und umleiten" }));

    await screen.findByText("Schritt zurückgeholt und umgeleitet.");
    expect(api.recallRouteStep).toHaveBeenCalledWith("t", "inst-1", {
      redirect: {
        kind: "bearbeiten",
        assignee_type: "principal",
        assignee: "id-alice",
        note: null,
      },
      reason: "Anlage fehlt",
      expectedVersion: 7,
      stepId: null,
    });
  });

  it("groups parallel steps into one position and adds beside the current one", async () => {
    api.lookupUserByUsername.mockResolvedValue({ id: "id-dora", username: "dora" });
    api.addRouteStep.mockResolvedValue(route);
    api.getCirculationRoute.mockResolvedValue({
      ...route,
      steps: [step("s1", "id-bob", "current"), step("s2", "id-carol", "current")],
    });
    renderSection();
    const list = await screen.findByRole("list", { name: "Laufweg" });
    const [position] = within(list).getAllByRole("listitem");
    expect(position).toHaveTextContent("1. Parallel (2 Schritte)");
    expect(position).toHaveTextContent("Bob");
    expect(position).toHaveTextContent("Carol");
    // Two open steps: each is recalled on its own.
    expect(screen.getByRole("button", { name: "Carol zurückholen …" })).toBeInTheDocument();

    await fillReason();
    const form = screen.getByRole("form", { name: "Schritt hinzufügen" });
    fireEvent.change(within(form).getByLabelText("Benutzername"), { target: { value: "dora" } });
    fireEvent.change(within(form).getByLabelText("Position"), {
      target: { value: "withCurrent" },
    });
    fireEvent.click(within(form).getByRole("button", { name: "Hinzufügen" }));
    await screen.findByText("Schritt hinzugefügt.");
    expect(api.addRouteStep).toHaveBeenCalledWith(
      "t",
      "inst-1",
      expect.objectContaining({ index: null, parallel: false, withCurrent: true })
    );
  });

  it("closes the caller's own step; a refusal needs a Votum", async () => {
    api.getCirculationRoute.mockResolvedValue({
      ...route,
      can_edit: false,
      closable: [{ step_id: "s1", on_behalf_of: null }],
    });
    api.closeRouteStep.mockResolvedValue(route);
    const { container } = renderSection();
    fireEvent.click(await screen.findByRole("button", { name: "Abschließen …" }));
    const form = screen.getByRole("form", { name: "Schritt abschließen" });
    expect(within(form).getByLabelText("Ergebnis")).toHaveDisplayValue("Mitgezeichnet");
    fireEvent.change(within(form).getByLabelText("Ergebnis"), {
      target: { value: "verweigert" },
    });
    const submit = within(form).getByRole("button", { name: "Abschließen" });
    expect(submit).toBeDisabled();
    expect(within(form).getByRole("note")).toHaveTextContent("als Rücklauf an Alice");
    fireEvent.change(within(form).getByLabelText("Votum (Pflichtfeld)"), {
      target: { value: "Haushaltsmittel fehlen" },
    });
    expect(await axe(container)).toHaveNoViolations();
    fireEvent.click(submit);
    await screen.findByText("Schritt abgeschlossen – die Mappe geht an den Verfasser zurück.");
    expect(api.closeRouteStep).toHaveBeenCalledWith("t", "inst-1", "s1", {
      outcome: "verweigert",
      votum: "Haushaltsmittel fehlen",
      expectedVersion: 7,
      onBehalfOf: null,
    });
  });

  it("closes as deputy and decides a Rücklauf", async () => {
    api.getCirculationRoute.mockResolvedValue({
      ...route,
      can_edit: false,
      steps: [
        step("s0", "id-bob", "done", { outcome: "verweigert", votum: "Zu teuer" }),
        step("s1", "id-alice", "current", { position: 1, kind: "ruecklauf", refers_to: ["s0"] }),
      ],
      closable: [{ step_id: "s1", on_behalf_of: "id-alice" }],
    });
    api.closeRouteStep.mockResolvedValue(route);
    renderSection();
    fireEvent.click(await screen.findByRole("button", { name: "Rücklauf entscheiden …" }));
    const form = screen.getByRole("form", { name: "Schritt abschließen" });
    expect(form).toHaveTextContent("Sie handeln in Vertretung für Alice (i.V.).");
    expect(within(form).getByLabelText("Ergebnis")).toHaveDisplayValue("Erneut vorlegen");
    fireEvent.click(within(form).getByRole("button", { name: "Abschließen" }));
    await screen.findByText("Schritt abgeschlossen.");
    expect(api.closeRouteStep).toHaveBeenCalledWith("t", "inst-1", "s1", {
      outcome: "erneut_vorlegen",
      votum: null,
      expectedVersion: 7,
      onBehalfOf: "id-alice",
    });
  });

  it("shows the Zeichnungsleiste, per document with a changed version", async () => {
    api.getCirculationRoute.mockResolvedValue({
      ...route,
      instance_status: "completed",
      steps: [
        step("s1", "id-bob", "done", {
          outcome: "mitgezeichnet_mit_anmerkung",
          votum: "Frist prüfen",
          closed_by: "id-bob",
          closed_at: "2026-12-01T09:00:00Z",
          versions_seen: [{ document_id: "d1", version_number: 2 }],
        }),
        step("s2", "id-carol", "done", {
          position: 1,
          kind: "schlusszeichnen",
          outcome: "gezeichnet",
          closed_by: "id-carol",
          closed_at: "2026-12-02T09:00:00Z",
          signing_basis: "i.V.",
          acting_for: "id-alice",
          versions_seen: [{ document_id: "d1", version_number: 3 }],
        }),
      ],
    });
    const { container } = renderSection([{ id: "d1", title: "Vermerk", currentVersion: 3 }]);
    const strip = await screen.findByRole("region", { name: "Zeichnungsleiste" });
    const rows = within(strip).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("Mitgezeichnet mit Anmerkung");
    expect(rows[1]).toHaveTextContent("Frist prüfen");
    expect(rows[1]).toHaveTextContent("Vermerk v2");
    expect(rows[2]).toHaveTextContent("Carol i.V. für Alice");
    fireEvent.change(within(strip).getByLabelText("Dokument"), { target: { value: "d1" } });
    expect(rows[1]).toHaveTextContent("Version 2 – seitdem geändert (jetzt Version 3)");
    expect(within(strip).getAllByRole("row")[2]).toHaveTextContent(/Version 3$/);
    expect(await axe(container)).toHaveNoViolations();
  });

  it("is read-only without edit rights", async () => {
    api.getCirculationRoute.mockResolvedValue({ ...route, can_edit: false });
    renderSection();
    await screen.findByRole("list");
    expect(screen.queryByLabelText("Begründung der Änderung")).toBeNull();
    expect(screen.queryByRole("button", { name: "Abschließen …" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Zurückholen …" })).toBeNull();
  });
});

describe("NewCirculationSection", () => {
  beforeEach(() => {
    Object.values(api).forEach((fn) => fn.mockReset());
    api.listRoutePresets.mockResolvedValue([]);
    api.listProcessDefinitions.mockResolvedValue([
      { id: 4, name: "Freigabe", version: 2, is_circulation: false },
      { id: 9, name: "Umlauf", version: 1, is_circulation: true },
    ]);
  });

  it("starts a circulation with the planned route", async () => {
    api.lookupUserByUsername.mockResolvedValue({ id: "id-bob", username: "bob" });
    api.createCase.mockResolvedValue({ id: "case-1" });
    const onCaseCreated = vi.fn();
    render(
      <I18nProvider>
        <NewCirculationSection token="t" onCaseCreated={onCaseCreated} />
      </I18nProvider>
    );
    fireEvent.click(screen.getByRole("button", { name: "Neue Umlaufmappe" }));
    const form = await screen.findByRole("form", { name: "Neue Umlaufmappe" });
    await waitFor(() => expect(within(form).getByLabelText("Ablauf")).toHaveValue("9"));
    fireEvent.change(within(form).getByLabelText("Bezeichnung"), {
      target: { value: "Beschaffung Drucker" },
    });
    const start = within(form).getByRole("button", { name: "Umlaufmappe starten" });
    expect(start).toBeDisabled(); // no step yet

    fireEvent.change(within(form).getByLabelText("Benutzername"), { target: { value: "bob" } });
    fireEvent.click(within(form).getByRole("button", { name: "Zum Laufweg hinzufügen" }));
    expect(await within(form).findByText("bob")).toBeInTheDocument();
    fireEvent.click(start);

    await waitFor(() => expect(onCaseCreated).toHaveBeenCalledWith("case-1"));
    expect(api.createCase).toHaveBeenCalledWith("t", {
      name: "Beschaffung Drucker",
      processDefinitionId: 9,
      route: [{ kind: "mitzeichnen", assignee_type: "principal", assignee: "id-bob", note: null }],
    });
  });

  it("starts from a preset and asks for the open assignees", async () => {
    api.listRoutePresets.mockResolvedValue([
      {
        id: "p1",
        name: "Mitzeichnung und Schlusszeichnung",
        description: "Zwei Mitzeichnungen parallel, dann die Schlusszeichnung",
        steps: [
          {
            kind: "mitzeichnen",
            assignee_type: "principal",
            assignee: null,
            note: null,
            parallel: false,
          },
          {
            kind: "mitzeichnen",
            assignee_type: "principal",
            assignee: null,
            note: null,
            parallel: true,
          },
          {
            kind: "schlusszeichnen",
            assignee_type: "group",
            assignee: "Amtsleitung",
            note: null,
            parallel: false,
          },
        ],
      },
    ]);
    api.lookupUserByUsername.mockImplementation(async (_t: string, name: string) => ({
      id: `id-${name}`,
      username: name,
    }));
    api.createCase.mockResolvedValue({ id: "case-2" });
    const { container } = render(
      <I18nProvider>
        <NewCirculationSection token="t" onCaseCreated={vi.fn()} />
      </I18nProvider>
    );
    fireEvent.click(screen.getByRole("button", { name: "Neue Umlaufmappe" }));
    const form = await screen.findByRole("form", { name: "Neue Umlaufmappe" });
    await waitFor(() => expect(within(form).getByLabelText("Ablauf")).toHaveValue("9"));
    fireEvent.change(within(form).getByLabelText("Bezeichnung"), { target: { value: "Bescheid" } });
    fireEvent.change(await within(form).findByLabelText("Vorlage"), { target: { value: "p1" } });
    expect(form).toHaveTextContent("Zwei Mitzeichnungen parallel, dann die Schlusszeichnung");
    expect(within(form).getAllByText("noch offen")).toHaveLength(2);
    const start = within(form).getByRole("button", { name: "Umlaufmappe starten" });
    expect(start).toBeDisabled();
    expect(await axe(container)).toHaveNoViolations();

    for (const [number, who] of [
      [1, "bea"],
      [2, "ben"],
    ] as const) {
      fireEvent.change(within(form).getByLabelText(`Benutzername für Schritt ${number}`), {
        target: { value: who },
      });
      const row = within(form).getByLabelText(`Benutzername für Schritt ${number}`).closest("li")!;
      fireEvent.click(within(row).getByRole("button", { name: "Übernehmen" }));
      await within(form).findByText(who);
    }
    expect(start).toBeEnabled();
    fireEvent.click(start);
    await waitFor(() => expect(api.createCase).toHaveBeenCalled());
    expect(api.createCase.mock.calls[0][1].route).toEqual([
      {
        kind: "mitzeichnen",
        assignee_type: "principal",
        assignee: "id-bea",
        note: null,
        parallel: false,
      },
      {
        kind: "mitzeichnen",
        assignee_type: "principal",
        assignee: "id-ben",
        note: null,
        parallel: true,
      },
      {
        kind: "schlusszeichnen",
        assignee_type: "group",
        assignee: "Amtsleitung",
        note: null,
        parallel: false,
      },
    ]);
  });
});
