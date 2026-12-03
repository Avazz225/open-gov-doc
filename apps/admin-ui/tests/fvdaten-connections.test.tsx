import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { FvdatenConnections } from "@/components/FvdatenConnections";
import { I18nProvider } from "@/i18n";

// P105-S36 (ADR 0287 Decision 7): xdomea FVDaten exchange folders and log.

const mocks = vi.hoisted(() => ({
  connections: vi.fn(),
  clients: vi.fn(),
  messages: vi.fn(),
  create: vi.fn(),
  update: vi.fn(),
  remove: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  listFvConnections: (...a: unknown[]) => mocks.connections(...a),
  listIntegrationClients: (...a: unknown[]) => mocks.clients(...a),
  listFvMessages: (...a: unknown[]) => mocks.messages(...a),
  createFvConnection: (...a: unknown[]) => mocks.create(...a),
  updateFvConnection: (...a: unknown[]) => mocks.update(...a),
  deleteFvConnection: (...a: unknown[]) => mocks.remove(...a),
  ApiError: class ApiError extends Error {},
}));

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return { ...actual, useAuth: () => ({ accessToken: "token-123", permissions: [] }) };
});

const CONNECTION = {
  id: "fvc_1",
  name: "Bauamt Austausch",
  principal: "sa-1",
  exchange_path: "bauamt",
  active: true,
  created_by: "2",
  created_at: "2026-12-01T08:00:00Z",
  updated_at: "2026-12-01T08:00:00Z",
  last_polled_at: "2026-12-03T09:00:00Z",
};

const MESSAGE = {
  id: "fvm_1",
  connection_id: "fvc_1",
  principal: "sa-1",
  transport: "folder",
  file_name: "ablegen.xml",
  message_uuid: "u-1",
  code: "0605",
  message_name: "SGOAblegen",
  process_id: "p-1",
  status: "partial",
  general_code: "0000000",
  items_total: 2,
  items_ok: 1,
  results: [],
  error: null,
  answers: ["0629", "0630"],
  received_at: "2026-12-03T09:00:00Z",
  finished_at: "2026-12-03T09:00:01Z",
};

function renderSection() {
  return render(
    <I18nProvider>
      <FvdatenConnections />
    </I18nProvider>
  );
}

beforeEach(() => {
  Object.values(mocks).forEach((m) => m.mockReset());
  mocks.connections.mockResolvedValue([CONNECTION]);
  mocks.clients.mockResolvedValue([
    { client_id: "fv-bauamt", name: "Bauamt-Software", principal_id: "sa-1" },
  ]);
  mocks.messages.mockResolvedValue({ items: [MESSAGE], total: 1 });
});

describe("FvdatenConnections", () => {
  it("lists folders with their client and the message log, without axe findings", async () => {
    const { container } = renderSection();
    const row = (await screen.findByText("Bauamt Austausch")).closest("tr")!;
    expect(within(row).getByText("Bauamt-Software")).toBeInTheDocument();
    expect(within(row).getByText("bauamt/eingang")).toBeInTheDocument();
    expect(screen.getByText("0605 SGOAblegen")).toBeInTheDocument();
    expect(screen.getByText("1 von 2 Objekten")).toBeInTheDocument();
    expect(screen.getByText("0629, 0630")).toBeInTheDocument();
    expect(
      await axe(container, { rules: { "color-contrast": { enabled: false } } })
    ).toHaveNoViolations();
  });

  it("validates and creates a folder, stops and deletes one", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    mocks.create.mockResolvedValue({
      ...CONNECTION,
      id: "fvc_2",
      name: "Neu",
      exchange_path: "neu",
    });
    mocks.update.mockResolvedValue({ ...CONNECTION, active: false });
    mocks.remove.mockResolvedValue(undefined);
    renderSection();
    await screen.findByText("Bauamt Austausch");
    fireEvent.click(screen.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Namen");
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Neu" } });
    fireEvent.change(screen.getByLabelText("Anbindung"), { target: { value: "sa-1" } });
    fireEvent.change(screen.getByLabelText("Austauschordner (relativ)"), {
      target: { value: "neu" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Anlegen" }));
    await waitFor(() =>
      expect(mocks.create).toHaveBeenCalledWith("token-123", {
        name: "Neu",
        principal: "sa-1",
        exchange_path: "neu",
      })
    );
    fireEvent.click(screen.getByRole("button", { name: "Anhalten" }));
    await waitFor(() =>
      expect(mocks.update).toHaveBeenCalledWith("token-123", "fvc_1", { active: false })
    );
    fireEvent.click(screen.getByRole("button", { name: "Löschen" }));
    await waitFor(() => expect(mocks.remove).toHaveBeenCalledWith("token-123", "fvc_1"));
  });
});
