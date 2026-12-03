import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { HandoverTargets } from "@/components/HandoverTargets";
import { I18nProvider } from "@/i18n";

// P105-S35 (ADR 0287 Decision 6): hand-over targets and transfers.

const mocks = vi.hoisted(() => ({
  targets: vi.fn(),
  transfers: vi.fn(),
  create: vi.fn(),
  update: vi.fn(),
  remove: vi.fn(),
  rotate: vi.fn(),
  retry: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  listHandoverTargets: (...a: unknown[]) => mocks.targets(...a),
  listAllHandovers: (...a: unknown[]) => mocks.transfers(...a),
  createHandoverTarget: (...a: unknown[]) => mocks.create(...a),
  updateHandoverTarget: (...a: unknown[]) => mocks.update(...a),
  deleteHandoverTarget: (...a: unknown[]) => mocks.remove(...a),
  rotateHandoverTargetSecret: (...a: unknown[]) => mocks.rotate(...a),
  retryHandoverTransfer: (...a: unknown[]) => mocks.retry(...a),
  ApiError: class ApiError extends Error {},
}));

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return {
    ...actual,
    useAuth: () => ({ accessToken: "token-123", permissions: ["admin.user_management"] }),
  };
});

const TARGET = {
  id: "hot_1",
  name: "Bauamt-Software",
  description: "Eingang",
  transport: "http",
  url: "https://bauamt.example/uebergabe",
  exchange_path: null,
  allowed_object_type_ids: [7],
  allowed_folder_ids: [],
  allowed_roles: ["sachbearbeitung"],
  active: true,
  signed: true,
  created_by: "2",
  created_at: "2026-12-01T08:00:00Z",
  updated_at: "2026-12-01T08:00:00Z",
};

const TRANSFER = {
  id: "hov_1",
  target_name: "Bauamt-Software",
  transport: "http",
  requested_by: "anna",
  context_kind: "case",
  context_name: "Baugenehmigung",
  status: "failed",
  attempts: 1,
  skipped_count: 0,
  error: "HTTP 503",
  acknowledgement: null,
  created_at: "2026-12-03T08:00:00Z",
  finished_at: "2026-12-03T08:00:01Z",
  documents: [{ document_id: "d-1", title: "Antrag" }],
};

function renderSection() {
  return render(
    <I18nProvider>
      <HandoverTargets />
    </I18nProvider>
  );
}

beforeEach(() => {
  Object.values(mocks).forEach((m) => m.mockReset());
  mocks.targets.mockResolvedValue([TARGET]);
  mocks.transfers.mockResolvedValue({ items: [TRANSFER], total: 1 });
});

describe("HandoverTargets", () => {
  it("lists targets with their limits and transfers, without axe findings", async () => {
    const { container } = renderSection();
    const row = (await screen.findByText("Bauamt-Software", { selector: "strong" })).closest("tr")!;
    expect(within(row).getByText(/Objekttypen 7 · Rollen sachbearbeitung/)).toBeInTheDocument();
    expect(screen.getByText("Vorgang: Baugenehmigung")).toBeInTheDocument();
    expect(screen.getByText("HTTP 503")).toBeInTheDocument();
    expect(
      await axe(container, { rules: { "color-contrast": { enabled: false } } })
    ).toHaveNoViolations();
  });

  it("creates an exchange-folder target and an HTTP one with a one-time secret", async () => {
    mocks.create.mockResolvedValueOnce({
      ...TARGET,
      name: "Austausch",
      transport: "folder",
      secret: null,
    });
    mocks.create.mockResolvedValueOnce({ ...TARGET, name: "Neu", secret: "whsec_x" });
    renderSection();
    await screen.findAllByText("Bauamt-Software");
    fireEvent.click(screen.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Namen");

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Austausch" } });
    fireEvent.change(screen.getByLabelText("Transport"), { target: { value: "folder" } });
    fireEvent.change(screen.getByLabelText("Austauschpfad (relativ)"), {
      target: { value: "bauamt/eingang" },
    });
    fireEvent.change(screen.getByLabelText("Ordner-IDs"), { target: { value: "akte-1, akte-2" } });
    fireEvent.click(screen.getByRole("button", { name: "Anlegen" }));
    await waitFor(() =>
      expect(mocks.create).toHaveBeenCalledWith("token-123", {
        name: "Austausch",
        description: "",
        transport: "folder",
        url: null,
        exchange_path: "bauamt/eingang",
        allowed_object_type_ids: [],
        allowed_folder_ids: ["akte-1", "akte-2"],
        allowed_roles: [],
      })
    );
    expect(screen.queryByRole("region", { name: /Signatur-Secret/ })).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Neu" } });
    fireEvent.change(screen.getByLabelText("Transport"), { target: { value: "http" } });
    fireEvent.change(screen.getByLabelText("Ziel-URL"), { target: { value: "https://x.example" } });
    fireEvent.click(screen.getByRole("button", { name: "Anlegen" }));
    const panel = await screen.findByRole("region", { name: "Signatur-Secret für Neu" });
    expect(within(panel).getByText("whsec_x")).toBeInTheDocument();
  });

  it("deactivates, rotates, deletes and retries", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    mocks.update.mockResolvedValue({ ...TARGET, active: false });
    mocks.rotate.mockResolvedValue({ secret: "whsec_neu" });
    mocks.remove.mockResolvedValue(undefined);
    mocks.retry.mockResolvedValue({ ...TRANSFER, status: "pending" });
    renderSection();
    await screen.findAllByText("Bauamt-Software");
    fireEvent.click(screen.getByRole("button", { name: "Deaktivieren" }));
    await waitFor(() =>
      expect(mocks.update).toHaveBeenCalledWith("token-123", "hot_1", { active: false })
    );
    fireEvent.click(screen.getByRole("button", { name: "Secret erneuern" }));
    expect(await screen.findByText("whsec_neu")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Erneut übergeben" }));
    await waitFor(() => expect(mocks.retry).toHaveBeenCalledWith("token-123", "hov_1"));
    fireEvent.click(screen.getByRole("button", { name: "Löschen" }));
    await waitFor(() => expect(mocks.remove).toHaveBeenCalledWith("token-123", "hot_1"));
  });
});

describe("HandoverTargets – xdomea", () => {
  it("creates an xdomea target with an exchange path", async () => {
    mocks.create.mockResolvedValue({
      ...TARGET,
      name: "Abgabe",
      transport: "xdomea",
      secret: null,
    });
    renderSection();
    await screen.findAllByText("Bauamt-Software");
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Abgabe" } });
    fireEvent.change(screen.getByLabelText("Transport"), { target: { value: "xdomea" } });
    fireEvent.change(screen.getByLabelText("Austauschpfad (relativ)"), {
      target: { value: "bauamt/xdomea" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Anlegen" }));
    await waitFor(() =>
      expect(mocks.create).toHaveBeenCalledWith(
        "token-123",
        expect.objectContaining({ transport: "xdomea", url: null, exchange_path: "bauamt/xdomea" })
      )
    );
  });
});
