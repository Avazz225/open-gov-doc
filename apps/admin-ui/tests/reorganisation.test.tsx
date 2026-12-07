import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { axe } from "jest-axe";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Reorganisation } from "@/components/Reorganisation";
import { I18nProvider } from "@/i18n";

const listRunsMock = vi.fn();
const getRunMock = vi.fn();
const createMock = vi.fn();
const updateMock = vi.fn();
const planMock = vi.fn();
const startMock = vi.fn();
const pauseMock = vi.fn();
const deleteMock = vi.fn();
const itemsMock = vi.fn();
const reportMock = vi.fn();

vi.mock("@/lib/api", () => ({
  listReorgRuns: (...a: unknown[]) => listRunsMock(...a),
  getReorgRun: (...a: unknown[]) => getRunMock(...a),
  createReorgRun: (...a: unknown[]) => createMock(...a),
  updateReorgRun: (...a: unknown[]) => updateMock(...a),
  planReorgRun: (...a: unknown[]) => planMock(...a),
  startReorgRun: (...a: unknown[]) => startMock(...a),
  pauseReorgRun: (...a: unknown[]) => pauseMock(...a),
  deleteReorgRun: (...a: unknown[]) => deleteMock(...a),
  listReorgItems: (...a: unknown[]) => itemsMock(...a),
  getReorgReport: (...a: unknown[]) => reportMock(...a),
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
    }
  },
}));

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return {
    ...actual,
    useAuth: () => ({
      user: { sub: "u1", username: "admin", email: null, realm_roles: [] },
      permissions: ["admin.reorganisation"],
      accessToken: "token-1",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

const COUNTS = {
  folders: 0,
  documents: 0,
  cases: 0,
  total: 0,
  done: 0,
  failed: 0,
  skipped: 0,
  planned: 0,
};

function makeRun(overrides: Record<string, unknown> = {}) {
  return {
    id: "r1",
    name: "Amt 61 an Amt 62",
    state: "draft",
    attribute: "Federführung",
    renumber_on_conflict: true,
    mapping: [{ source_folder_id: "f-61", target_parent_id: "f-62", value: "Amt 62" }],
    problems: [],
    counts: COUNTS,
    progress_percent: 0,
    copies_per_minute: null,
    created_by: "admin",
    created_at: "2026-12-07T09:00:00Z",
    planned_at: null,
    started_at: null,
    finished_at: null,
    approval_request_id: null,
    error: null,
    ...overrides,
  };
}

const PLANNED = makeRun({
  state: "planned",
  counts: { ...COUNTS, folders: 3, documents: 12, cases: 2, total: 17, planned: 17 },
  problems: [{ source_folder_id: "f-99", reason: "Ordner nicht gefunden" }],
});

const ITEMS = {
  total: 2,
  items: [
    {
      id: "i1",
      kind: "folder",
      object_id: "f-61",
      label: "Bauakten",
      source_folder_id: "f-61",
      new_parent_id: "f-62",
      value: "Amt 62",
      state: "planned",
      result: null,
      error: null,
      updated_at: null,
    },
    {
      id: "i2",
      kind: "document",
      object_id: "d-1",
      label: "Bescheid.pdf",
      source_folder_id: "f-61",
      new_parent_id: null,
      value: "Amt 62",
      state: "planned",
      result: null,
      error: null,
      updated_at: null,
    },
  ],
};

function renderPage() {
  return render(
    <I18nProvider>
      <Reorganisation />
    </I18nProvider>
  );
}

async function openRun(run: ReturnType<typeof makeRun>) {
  listRunsMock.mockResolvedValue([run]);
  getRunMock.mockResolvedValue(run);
  const view = renderPage();
  fireEvent.click(await screen.findByRole("button", { name: `Lauf „${run.name}“ öffnen` }));
  await screen.findByRole("heading", { name: run.name });
  return view;
}

describe("Reorganisation (P105-S61, ADR 0289 Decision 7)", () => {
  beforeEach(() => {
    for (const m of [
      listRunsMock,
      getRunMock,
      createMock,
      updateMock,
      planMock,
      startMock,
      pauseMock,
      deleteMock,
      itemsMock,
      reportMock,
    ]) {
      m.mockReset();
    }
    itemsMock.mockResolvedValue(ITEMS);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("lists the runs with a readable state and their progress", async () => {
    listRunsMock.mockResolvedValue([
      PLANNED,
      makeRun({
        id: "r2",
        name: "Schulamt",
        state: "running",
        progress_percent: 40,
        counts: { ...COUNTS, total: 10, done: 4 },
      }),
    ]);
    const { container } = renderPage();
    const planned = (
      await screen.findByRole("button", { name: "Lauf „Amt 61 an Amt 62“ öffnen" })
    ).closest("tr")!;
    expect(within(planned).getByText("Probelauf abgeschlossen")).toBeInTheDocument();
    const running = screen.getByRole("button", { name: "Lauf „Schulamt“ öffnen" }).closest("tr")!;
    expect(within(running).getByText("läuft")).toBeInTheDocument();
    expect(within(running).getByRole("meter")).toHaveAttribute("aria-valuenow", "40");
    expect(screen.getByRole("button", { name: "Neuer Lauf" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("creates a run with its mapping and refuses an incomplete row", async () => {
    listRunsMock.mockResolvedValue([]);
    createMock.mockResolvedValue(makeRun({ name: "Neuordnung" }));
    const { container } = renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Neuer Lauf" }));
    expect(screen.getByLabelText("Attribut")).toHaveValue("Federführung");
    expect(screen.getByLabelText("Aktenzeichen nur bei Konflikt neu vergeben")).toBeChecked();
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Neuordnung" } });
    fireEvent.change(screen.getByLabelText("Quellordner-ID, Zeile 1"), {
      target: { value: "f-61" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Zeile 1");
    fireEvent.change(screen.getByLabelText("Neue Federführung, Zeile 1"), {
      target: { value: "Amt 62" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Zeile hinzufügen" }));
    fireEvent.change(screen.getByLabelText("Quellordner-ID, Zeile 2"), {
      target: { value: "f-70" },
    });
    fireEvent.change(screen.getByLabelText("Neuer übergeordneter Ordner-ID, Zeile 2"), {
      target: { value: "f-80" },
    });
    fireEvent.click(screen.getByLabelText("Aktenzeichen nur bei Konflikt neu vergeben"));
    expect(await axe(container)).toHaveNoViolations();
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith("token-1", {
        name: "Neuordnung",
        attribute: "Federführung",
        renumber_on_conflict: false,
        mapping: [
          { source_folder_id: "f-61", target_parent_id: null, value: "Amt 62" },
          { source_folder_id: "f-70", target_parent_id: "f-80", value: null },
        ],
      })
    );
    expect(await screen.findByText("Lauf gespeichert.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Probelauf" })).toBeInTheDocument();
  });

  it("runs the dry run and shows counts, problems and the planned items", async () => {
    planMock.mockResolvedValue(PLANNED);
    const { container } = await openRun(makeRun());
    fireEvent.click(screen.getByRole("button", { name: "Probelauf" }));
    await waitFor(() => expect(planMock).toHaveBeenCalledWith("token-1", "r1"));
    expect(await screen.findByText("Akten/Ordner: 3")).toBeInTheDocument();
    expect(screen.getByText("Dokumente: 12")).toBeInTheDocument();
    expect(screen.getByText("Vorgänge: 2")).toBeInTheDocument();
    expect(screen.getByText("Quellordner f-99: Ordner nicht gefunden")).toBeInTheDocument();
    expect(await screen.findByText("Bauakten")).toBeInTheDocument();
    expect(screen.getByText("1–2 von 2")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Art"), { target: { value: "document" } });
    await waitFor(() =>
      expect(itemsMock).toHaveBeenLastCalledWith("token-1", "r1", {
        kind: "document",
        state: undefined,
        limit: 50,
        offset: 0,
      })
    );
    expect(await axe(container)).toHaveNoViolations();
  });

  it("starting a run that needs four-eyes shows that it awaits approval", async () => {
    startMock.mockResolvedValue({ ...PLANNED, state: "awaiting_approval" });
    await openRun(PLANNED);
    fireEvent.click(screen.getByRole("button", { name: "Starten" }));
    await waitFor(() => expect(startMock).toHaveBeenCalledWith("token-1", "r1"));
    expect(
      await screen.findByText(
        "Der Lauf wartet auf Freigabe durch eine zweite Person (Vier-Augen-Prinzip)."
      )
    ).toBeInTheDocument();
    expect(screen.getByText("wartet auf Freigabe (Vier-Augen-Prinzip)")).toBeInTheDocument();
    // The backend refuses to delete a run that awaits approval.
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
  });

  it("shows a running run's progress, polls it and offers to pause", async () => {
    const running = makeRun({
      state: "running",
      progress_percent: 25,
      copies_per_minute: 120,
      counts: { ...COUNTS, total: 20, done: 4, failed: 1, planned: 15 },
    });
    pauseMock.mockResolvedValue({ ...running, state: "paused" });
    // Fake timers before the render, so the poll interval runs on them.
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await openRun(running);
    const meter = screen.getByRole("meter", { name: "Fortschritt von „Amt 61 an Amt 62“" });
    expect(meter).toHaveAttribute("aria-valuenow", "25");
    expect(meter).toHaveAttribute("aria-valuemax", "100");
    expect(screen.getByText(/4 erledigt, 1 fehlgeschlagen, 0 übersprungen von 20/)).toBeTruthy();
    expect(screen.getByText("120 Objekte pro Minute")).toBeInTheDocument();
    const before = getRunMock.mock.calls.length;
    await act(async () => {
      vi.advanceTimersByTime(3100);
    });
    expect(getRunMock.mock.calls.length).toBeGreaterThan(before);
    fireEvent.click(screen.getByRole("button", { name: "Pausieren" }));
    await waitFor(() => expect(pauseMock).toHaveBeenCalledWith("token-1", "r1"));
    expect(await screen.findByText("pausiert")).toBeInTheDocument();
  });

  it("shows the report of a finished run and filters the failed items", async () => {
    const finished = makeRun({
      state: "completed_with_errors",
      progress_percent: 100,
      counts: { ...COUNTS, folders: 1, documents: 2, total: 3, done: 2, failed: 1 },
    });
    reportMock.mockResolvedValue({
      run: finished,
      by_kind: {
        folder: { done: 1, failed: 0, skipped: 0, planned: 0 },
        document: { done: 1, failed: 1, skipped: 0, planned: 0 },
        case: { done: 0, failed: 0, skipped: 0, planned: 0 },
      },
      renumbered: [{ document_id: "d-1", before: "61-2026-001", after: "62-2026-014" }],
      errors: [{ kind: "document", object_id: "d-2", error: "keine Schreibberechtigung" }],
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const { container } = await openRun(finished);
    expect(await screen.findByText("61-2026-001 → 62-2026-014")).toBeInTheDocument();
    expect(
      screen.getByText("Dokument: 1 erledigt, 1 fehlgeschlagen, 0 übersprungen, 0 offen")
    ).toBeInTheDocument();
    expect(screen.getByText("Dokument d-2: keine Schreibberechtigung")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    fireEvent.click(screen.getByRole("button", { name: "Fehlgeschlagene anzeigen" }));
    await waitFor(() =>
      expect(itemsMock).toHaveBeenLastCalledWith("token-1", "r1", {
        kind: undefined,
        state: "failed",
        limit: 50,
        offset: 0,
      })
    );
    expect(screen.getByRole("button", { name: "Starten" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Löschen" }));
    await waitFor(() => expect(deleteMock).toHaveBeenCalledWith("token-1", "r1"));
  });
});
