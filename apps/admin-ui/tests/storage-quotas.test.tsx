import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { StorageQuotas } from "@/components/StorageQuotas";
import { I18nProvider } from "@/i18n";

const listMock = vi.fn();
const setMock = vi.fn();
const deleteMock = vi.fn();
const refreshMock = vi.fn();

vi.mock("@/lib/api", () => ({
  listStorageAreas: (...a: unknown[]) => listMock(...a),
  setStorageQuota: (...a: unknown[]) => setMock(...a),
  deleteStorageQuota: (...a: unknown[]) => deleteMock(...a),
  refreshStorageQuotas: (...a: unknown[]) => refreshMock(...a),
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
      permissions: ["admin.storage"],
      accessToken: "token-1",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

const GB = 1024 ** 3;
const AREAS = [
  {
    folder_id: "a1",
    name: "Bauamt",
    quota: {
      folder_id: "a1",
      label: "Bauamt",
      limit_bytes: 10 * GB,
      warn_percent: 80,
      used_bytes: 8.5 * GB,
      percent: 85,
      level: 1,
      computed_at: null,
      updated_at: "2026-11-29T10:00:00Z",
    },
  },
  { folder_id: "a2", name: "Teamspace Recht", quota: null },
];

function renderPage() {
  return render(
    <I18nProvider>
      <StorageQuotas />
    </I18nProvider>
  );
}

describe("StorageQuotas (P102-S7, ADR 0278)", () => {
  beforeEach(() => {
    for (const m of [listMock, setMock, deleteMock, refreshMock]) m.mockReset();
    listMock.mockResolvedValue(AREAS);
    setMock.mockResolvedValue(AREAS[0].quota);
    refreshMock.mockResolvedValue([]);
  });

  it("shows each area's usage against its quota", async () => {
    const { container } = renderPage();
    const row = (await screen.findByText("Bauamt")).closest("tr")!;
    expect(within(row).getByText("8,5 GB von 10 GB (85 %)")).toBeInTheDocument();
    expect(within(row).getByText("Warnschwelle")).toBeInTheDocument();
    expect(within(row).getByRole("meter", { name: "Belegung von Bauamt" })).toHaveAttribute(
      "aria-valuenow",
      "85"
    );
    const other = screen.getByText("Teamspace Recht").closest("tr")!;
    expect(within(other).getByText("kein Kontingent")).toBeInTheDocument();
    expect(within(other).getByRole("button", { name: "Festlegen" })).toBeDisabled();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("sets a quota in GB with its warning threshold and refuses a bad one", async () => {
    renderPage();
    const row = (await screen.findByText("Teamspace Recht")).closest("tr")!;
    fireEvent.change(within(row).getByLabelText("Kontingent für Teamspace Recht in GB"), {
      target: { value: "2,5" },
    });
    fireEvent.change(within(row).getByLabelText("Warnschwelle für Teamspace Recht in Prozent"), {
      target: { value: "30" },
    });
    fireEvent.click(within(row).getByRole("button", { name: "Festlegen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("zwischen 50 und 99");
    fireEvent.change(within(row).getByLabelText("Warnschwelle für Teamspace Recht in Prozent"), {
      target: { value: "90" },
    });
    fireEvent.click(within(row).getByRole("button", { name: "Festlegen" }));
    await waitFor(() => expect(setMock).toHaveBeenCalledWith("token-1", "a2", 2.5 * GB, 90));
    expect(
      await screen.findByText("Kontingent für „Teamspace Recht“ gespeichert.")
    ).toBeInTheDocument();
  });

  it("removes a quota after asking and recounts on request", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderPage();
    const row = (await screen.findByText("Bauamt")).closest("tr")!;
    fireEvent.click(within(row).getByRole("button", { name: "Entfernen" }));
    await waitFor(() => expect(deleteMock).toHaveBeenCalledWith("token-1", "a1"));
    fireEvent.click(screen.getByRole("button", { name: "Belegung neu berechnen" }));
    expect(await screen.findByText("Belegung neu berechnet.")).toBeInTheDocument();
  });
});
