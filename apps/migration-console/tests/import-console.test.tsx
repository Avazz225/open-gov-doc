import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ImportConsole } from "@/components/ImportConsole";
import { I18nProvider } from "@/i18n";

// „Importläufe" (P105-S6): the role gate, the run list with progress, a run's
// detail with its findings and actions, a new run, mappings and connections.
const api = {
  listImportRuns: vi.fn(),
  getImportReport: vi.fn(),
  listImportItems: vi.fn(),
  listImportMappings: vi.fn(),
  listImportConnections: vi.fn(),
  createImportRun: vi.fn(),
  startImportRun: vi.fn(),
  uploadImportZip: vi.fn(),
  discardImportRun: vi.fn(),
  deleteImportRun: vi.fn(),
  getImportReportCsv: vi.fn(),
  saveImportMapping: vi.fn(),
  deleteImportMapping: vi.fn(),
  saveImportConnection: vi.fn(),
  deleteImportConnection: vi.fn(),
  testImportConnection: vi.fn(),
};

vi.mock("@/lib/api", () => ({
  ...Object.fromEntries(
    Object.keys({
      listImportRuns: 0, getImportReport: 0, listImportItems: 0, listImportMappings: 0,
      listImportConnections: 0, createImportRun: 0, startImportRun: 0, uploadImportZip: 0,
      discardImportRun: 0, deleteImportRun: 0, getImportReportCsv: 0, saveImportMapping: 0,
      deleteImportMapping: 0, saveImportConnection: 0, deleteImportConnection: 0,
      testImportConnection: 0,
    }).map((name) => [name, (...args: unknown[]) => (api as Record<string, (...a: unknown[]) => unknown>)[name](...args)])
  ),
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
    }
  },
}));

let permissions = ["admin.import_management"];
vi.mock("@/lib/auth-context", () => ({
  useAuth: () => ({
    user: { sub: "u1", username: "alice", email: null, realm_roles: [] },
    permissions,
    accessToken: "token-123",
    isLoading: false,
    login: vi.fn(),
    logout: vi.fn(),
  }),
}));

const RUN = {
  id: "run-1",
  name: "Bauamt Probe",
  source_kind: "path",
  source_path: "/srv/import/bauamt",
  source_system: "Bauamt-Laufwerk",
  target_folder_id: "folder-1",
  mode: "test",
  state: "completed",
  counts: {
    folders: { loaded: 4 },
    documents: { loaded: 3, invalid: 1 },
    versions: 5,
    versions_loaded: 4,
    bytes: 2048,
    rights: { created: 2, unmapped: 1 },
    retention_expired: 1,
  },
  unlisted_files: ["liesmich.txt"],
  error: null,
  created_by: "alice",
  created_at: "2026-12-01T10:00:00Z",
  started_at: "2026-12-01T10:00:01Z",
  finished_at: "2026-12-01T10:00:05Z",
  mapping_id: null,
  test_folder_id: "test-folder",
  delta_of: null,
  approval_request_id: null,
  connection_id: null,
  notes: { discard_blockers: [{ title: "Antrag", reason: "Aufbewahrungssperre (Legal Hold)" }] },
  discarded_at: null,
};

const REPORT = {
  summary: { duration_seconds: 4, documents_per_minute: 45, checksum_mismatches: 0, delta: {} },
  unmapped: { principals: { "fremd: nicht zugeordnet": 1 }, rights: {}, types: {}, attributes: {} },
  packages: [],
  removed_in_source: [],
  unlisted_files: ["liesmich.txt"],
};

function renderConsole() {
  return render(
    <I18nProvider>
      <ImportConsole />
    </I18nProvider>
  );
}

describe("ImportConsole", () => {
  beforeEach(() => {
    permissions = ["admin.import_management"];
    Object.values(api).forEach((mock) => mock.mockReset());
    api.listImportRuns.mockResolvedValue([RUN]);
    api.getImportReport.mockResolvedValue(REPORT);
    api.listImportItems.mockImplementation((_t: string, _id: string, params: { state: string }) =>
      Promise.resolve(
        params.state === "invalid"
          ? [{ id: 9, position: 9, kind: "document", source_id: "x", path: "Bau/x.pdf", name: "x.pdf", state: "invalid", target_id: null, versions_total: 1, versions_loaded: 0, size_bytes: 1, error: "Objekttyp 'Vertrag' unbekannt", rights_result: null, details: null }]
          : []
      )
    );
    api.listImportMappings.mockResolvedValue([]);
    api.listImportConnections.mockResolvedValue([]);
  });

  it("says what is missing without the import role", () => {
    permissions = [];
    renderConsole();
    expect(screen.getByRole("alert").textContent).toContain("domain-admin-import");
    expect(api.listImportRuns).not.toHaveBeenCalled();
  });

  it("lists runs and shows a run's findings, blockers and actions", async () => {
    renderConsole();
    const row = await screen.findByRole("button", { name: "Bauamt Probe" });
    expect(screen.getByText("abgeschlossen")).toBeTruthy();
    expect(screen.getByText("3 / 4")).toBeTruthy();
    fireEvent.click(row);
    const detail = await screen.findByRole("article", { name: "Lauf Bauamt Probe" });
    await within(detail).findByText("Bau/x.pdf");
    expect(within(detail).getByText("Objekttyp 'Vertrag' unbekannt")).toBeTruthy();
    expect(within(detail).getByText(/Aufbewahrungssperre/)).toBeTruthy();
    expect(within(detail).getByText(/fremd: nicht zugeordnet/)).toBeTruthy();
    expect(within(detail).getByText("Frist abgelaufen")).toBeTruthy();
    expect(within(detail).getByText(/45 Dokumente\/min/)).toBeTruthy();

    api.discardImportRun.mockResolvedValue({ ...RUN, state: "discarding" });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    fireEvent.click(within(detail).getByRole("button", { name: "Testlauf verwerfen" }));
    await waitFor(() => expect(api.discardImportRun).toHaveBeenCalledWith("token-123", "run-1"));
  });

  it("a validated run can be loaded as a test run or for real", async () => {
    api.listImportRuns.mockResolvedValue([{ ...RUN, state: "validated", mode: "validate", notes: {} }]);
    api.startImportRun.mockResolvedValue({ ...RUN, state: "queued" });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderConsole();
    fireEvent.click(await screen.findByRole("button", { name: "Bauamt Probe" }));
    fireEvent.click(await screen.findByRole("button", { name: "Echt laden" }));
    await waitFor(() =>
      expect(api.startImportRun).toHaveBeenCalledWith("token-123", "run-1", "production")
    );
  });

  it("creates and starts a run from a server path", async () => {
    api.createImportRun.mockResolvedValue({ ...RUN, id: "run-2", state: "created" });
    api.startImportRun.mockResolvedValue({ ...RUN, id: "run-2", state: "queued" });
    renderConsole();
    fireEvent.click(await screen.findByRole("button", { name: "Neuer Lauf" }));
    const form = screen.getByRole("form", { name: "Neuer Importlauf" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "Ablage" } });
    fireEvent.change(within(form).getByLabelText(/Pfad auf dem Server/), {
      target: { value: "/srv/import/bauamt" },
    });
    fireEvent.change(within(form).getByLabelText("Zielordner (ID)"), { target: { value: "f-9" } });
    fireEvent.click(within(form).getByRole("button", { name: "Anlegen und starten" }));
    await waitFor(() => expect(api.startImportRun).toHaveBeenCalledWith("token-123", "run-2"));
    expect(api.createImportRun.mock.calls[0][1]).toMatchObject({
      name: "Ablage",
      source_kind: "path",
      source_path: "/srv/import/bauamt",
      target_folder_id: "f-9",
      mode: "validate",
    });
  });

  it("saves a mapping from JSON and tests a connection", async () => {
    api.saveImportMapping.mockResolvedValue({});
    renderConsole();
    fireEvent.click(screen.getByRole("tab", { name: "Zuordnungen" }));
    fireEvent.click(await screen.findByRole("button", { name: "Neue Zuordnung" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Bauamt" } });
    fireEvent.change(screen.getByLabelText("Zuordnung (JSON)"), { target: { value: "{kaputt" } });
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Die Zuordnung ist kein gültiges JSON.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Zuordnung (JSON)"), { target: { value: '{"pass_through_users": true}' } });
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() =>
      expect(api.saveImportMapping).toHaveBeenCalledWith(
        "token-123",
        { name: "Bauamt", description: null, body: { pass_through_users: true } },
        undefined
      )
    );

    api.listImportConnections.mockResolvedValue([
      { id: "c1", name: "Altes DMS", url: "https://cmis.example/browser", binding: "browser", repository_id: null, username: "m", has_password: true, verify_tls: true, updated_at: "2026-12-01T10:00:00Z" },
    ]);
    api.testImportConnection.mockResolvedValue({ repository_name: "Altes DMS", cmis_version: "1.1", capability_changes: "all", capability_acl: "manage" });
    fireEvent.click(screen.getByRole("tab", { name: "CMIS-Verbindungen" }));
    expect(await screen.findByText(/Passwort gespeichert/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Verbindung testen" }));
    expect(await screen.findByText(/CMIS 1.1 · Änderungsprotokoll all · ACL manage/)).toBeTruthy();
  });
});
