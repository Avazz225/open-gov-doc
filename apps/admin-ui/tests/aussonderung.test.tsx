import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AussonderungView } from "@/components/AussonderungView";
import { I18nProvider } from "@/i18n";

// P105-S15 (ADR 0285): the Aussonderung page - configuration, due list,
// runs with their objects and messages, the answer upload, the Abgaben.

const mocks = vi.hoisted(() => ({
  getAussonderungConfig: vi.fn(),
  putAussonderungConfig: vi.fn(),
  listAussonderungDue: vi.fn(),
  listAussonderungRuns: vi.fn(),
  getAussonderungRun: vi.fn(),
  createAussonderungRun: vi.fn(),
  aussonderungRunAction: vi.fn(),
  releaseAussonderungItem: vi.fn(),
  listAussonderungMessages: vi.fn(),
  downloadAussonderungMessage: vi.fn(),
  uploadAussonderungAnswer: vi.fn(),
  pollAussonderungExchange: vi.fn(),
  listAbgaben: vi.fn(),
  downloadAbgabeMessage: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  ...Object.fromEntries(
    Object.keys(mocks).map((name) => [
      name,
      (...args: unknown[]) => mocks[name as keyof typeof mocks](...args),
    ])
  ),
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
    }
  },
}));

let permissions = ["admin.deletion", "archival.read"];

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return {
    ...actual,
    useAuth: () => ({
      user: { sub: "u1", username: "admin", email: null, realm_roles: [] },
      permissions,
      accessToken: "token-123",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

vi.mock("@/components/PrincipalName", () => ({
  PrincipalName: ({ value }: { value: string }) => <span>{value}</span>,
}));

const CONFIG = {
  enabled: true,
  archive_name: "Stadtarchiv",
  archive_short_name: null,
  sender_name: "Bauamt",
  sender_short_name: null,
  version: "4.0.0",
  procedure: "full",
  transport: "exchange",
  schedule_days: null,
  exchange_dir: "/srv/xdomea-austausch",
};

const DUE = [
  {
    kind: "folder",
    object_id: "f1",
    title: "Bauakte Parkstraße",
    kennzeichen: "63-12",
    due_since: null,
  },
  { kind: "document", object_id: "d1", title: "Bescheid", kennzeichen: null, due_since: null },
];

const RUN = {
  id: "run-1",
  state: "evaluated",
  procedure: "full",
  version: "4.0.0",
  archive_name: "Stadtarchiv",
  created_by: "2",
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:05:00Z",
  closed_at: null,
  error: null,
  counts: { to_transfer: 1, undecided: 1 },
};

const DETAIL = {
  ...RUN,
  items: [
    {
      id: 1,
      kind: "folder",
      object_id: "f1",
      xdomea_uuid: "u-1",
      title: "Bauakte Parkstraße",
      kennzeichen: "63-12",
      state: "to_transfer",
      evaluation: "A",
      archivkennung: null,
      error: null,
      deleted_at: null,
    },
    {
      id: 2,
      kind: "document",
      object_id: "d1",
      xdomea_uuid: "u-2",
      title: "Bescheid",
      kennzeichen: null,
      state: "undecided",
      evaluation: "B",
      archivkennung: null,
      error: null,
      deleted_at: null,
    },
  ],
  messages: [
    {
      id: "m1",
      code: "0501",
      direction: "out",
      version: "4.0.0",
      message_uuid: "x",
      filename: "x_Aussonderung.Anbieteverzeichnis.0501.xml",
      status: "ok",
      detail: null,
      created_at: "2026-12-01T10:00:00Z",
    },
  ],
};

function renderView() {
  return render(
    <I18nProvider>
      <AussonderungView />
    </I18nProvider>
  );
}

beforeEach(() => {
  Object.values(mocks).forEach((mock) => mock.mockReset());
  permissions = ["admin.deletion", "archival.read"];
  mocks.getAussonderungConfig.mockResolvedValue(CONFIG);
  mocks.listAussonderungDue.mockResolvedValue(DUE);
  mocks.listAussonderungRuns.mockResolvedValue([RUN]);
  mocks.listAussonderungMessages.mockResolvedValue([]);
  mocks.listAbgaben.mockResolvedValue([]);
  mocks.getAussonderungRun.mockResolvedValue(DETAIL);
});

describe("AussonderungView", () => {
  it("shows the configuration and saves it", async () => {
    mocks.putAussonderungConfig.mockResolvedValue({ ...CONFIG, archive_name: "Landesarchiv" });
    renderView();
    const name = await screen.findByLabelText("Zuständiges Archiv");
    expect(name).toHaveValue("Stadtarchiv");
    fireEvent.change(name, { target: { value: "Landesarchiv" } });
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    await screen.findByText("Einstellungen gespeichert.");
    expect(mocks.putAussonderungConfig).toHaveBeenCalledWith(
      "token-123",
      expect.objectContaining({ archive_name: "Landesarchiv" })
    );
  });

  it("says when a change waits for a second person's approval", async () => {
    mocks.putAussonderungConfig.mockResolvedValue({
      ...CONFIG,
      pending_approval_request_id: "req-7",
    });
    renderView();
    const name = await screen.findByLabelText("Zuständiges Archiv");
    fireEvent.change(name, { target: { value: "Landesarchiv" } });
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    await screen.findByText(/zur Genehmigung vorgelegt/);
    // The form keeps the requested value instead of falling back.
    expect(screen.getByLabelText("Zuständiges Archiv")).toHaveValue("Landesarchiv");
  });

  it("creates a run for the selected objects or for everything", async () => {
    mocks.createAussonderungRun.mockResolvedValue({ ...DETAIL, items: [DETAIL.items[0]] });
    renderView();
    fireEvent.click(await screen.findByLabelText("Bauakte Parkstraße auswählen"));
    fireEvent.click(screen.getByRole("button", { name: "Lauf für 1 ausgewählte anlegen" }));
    await screen.findByText("Lauf mit 1 Objekten angelegt.");
    expect(mocks.createAussonderungRun).toHaveBeenCalledWith("token-123", [
      { kind: "folder", object_id: "f1" },
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Lauf für alles Fällige anlegen" }));
    await waitFor(() =>
      expect(mocks.createAussonderungRun).toHaveBeenLastCalledWith("token-123", null)
    );
  });

  it("opens a run with its objects, releases one and runs the next step", async () => {
    mocks.releaseAussonderungItem.mockResolvedValue(DETAIL);
    mocks.aussonderungRunAction.mockResolvedValue({ ...DETAIL, state: "transferred" });
    renderView();
    fireEvent.click(await screen.findByRole("button", { name: "Öffnen" }));
    const article = (await screen.findByText(/Lauf vom/)).closest("article")!;
    expect(within(article).getByText("Bewertung B (noch zu bewerten)")).toBeInTheDocument();
    expect(within(article).getByRole("button", { name: "0501" })).toBeInTheDocument();
    const releases = within(article).getAllByRole("button", { name: "Freigeben" });
    fireEvent.click(releases[1]);
    await waitFor(() =>
      expect(mocks.releaseAussonderungItem).toHaveBeenCalledWith("token-123", "run-1", 2)
    );
    fireEvent.click(within(article).getByRole("button", { name: "Nächster Schritt" }));
    await waitFor(() =>
      expect(mocks.aussonderungRunAction).toHaveBeenCalledWith("token-123", "run-1", "advance")
    );
    expect(await screen.findByText("Nächster Schritt ausgeführt.")).toBeInTheDocument();
  });

  it("uploads an answer and reads the exchange folder", async () => {
    mocks.uploadAussonderungAnswer.mockResolvedValue({ code: "0502" });
    mocks.pollAussonderungExchange.mockResolvedValue({ handled: 2 });
    renderView();
    const input = (await screen.findByText("Antwort hochladen (XML/ZIP)")).querySelector("input")!;
    const file = new File(["<x/>"], "antwort.xml", { type: "application/xml" });
    fireEvent.change(input, { target: { files: [file] } });
    await screen.findByText("Antwort 0502 verarbeitet.");
    expect(mocks.uploadAussonderungAnswer).toHaveBeenCalledWith("token-123", file);
    fireEvent.click(screen.getByRole("button", { name: "Austauschordner jetzt lesen" }));
    await screen.findByText("2 Antwort(en) aus dem Austauschordner verarbeitet.");
  });

  it("lists unmatched answers and the Abgaben", async () => {
    mocks.listAussonderungMessages.mockResolvedValue([
      {
        ...DETAIL.messages[0],
        id: "m9",
        code: "0502",
        direction: "in",
        status: "unmatched",
        detail: "Kein Lauf",
      },
    ]);
    mocks.listAbgaben.mockResolvedValue([
      {
        id: "a1",
        direction: "out",
        process_id: "p",
        version: "3.1.0",
        object_kind: "document",
        object_id: "d1",
        partner: "Landratsamt",
        state: "imported",
        outcomes: [],
        created_by: "2",
        created_at: "2026-12-01T09:00:00Z",
        updated_at: "2026-12-01T09:00:00Z",
        messages: [
          {
            id: "am1",
            code: "0402",
            direction: "in",
            filename: "a.xml",
            created_at: "2026-12-01T09:00:00Z",
          },
        ],
      },
    ]);
    renderView();
    expect(await screen.findByText("Kein Lauf")).toBeInTheDocument();
    expect(await screen.findByText("Landratsamt")).toBeInTheDocument();
    expect(screen.getByText("übernommen")).toBeInTheDocument();
    expect(mocks.listAussonderungMessages).toHaveBeenCalledWith("token-123", "unmatched");
  });

  it("hides the Abgaben without archival.read", async () => {
    permissions = ["admin.deletion"];
    renderView();
    await screen.findByText("Bauakte Parkstraße");
    expect(screen.queryByText("Abgaben")).not.toBeInTheDocument();
    expect(mocks.listAbgaben).not.toHaveBeenCalled();
  });
});
