import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { StorageEncryption } from "@/components/StorageEncryption";
import { I18nProvider } from "@/i18n";

// P105-S59 (ADR 0289 Decision 3): progress per storage target and an
// immediate run of the encryption job.
const statusMock = vi.fn();
const runMock = vi.fn();

vi.mock("@/lib/api", () => ({
  getEncryptionStatus: (...a: unknown[]) => statusMock(...a),
  runEncryption: (...a: unknown[]) => runMock(...a),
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

const STATUS = {
  enabled: true,
  current_key: "2026-12",
  configured_keys: ["2026-06", "2026-12"],
  targets: [
    {
      target: "primary-s3",
      role: "regular",
      total: 10,
      current: 7,
      older: 1,
      plaintext: 2,
      percent: 70,
    },
    {
      target: "archive",
      role: "archive",
      total: 4,
      current: 4,
      older: 0,
      plaintext: 0,
      percent: 100,
    },
  ],
  plaintext: 2,
  to_rewrap: 1,
  percent: 78.6,
  missing_keys: [],
  unused_keys: ["2025-01"],
};

function renderIt() {
  return render(
    <I18nProvider>
      <StorageEncryption />
    </I18nProvider>
  );
}

describe("StorageEncryption", () => {
  beforeEach(() => {
    statusMock.mockReset().mockResolvedValue(STATUS);
    runMock.mockReset();
  });

  it("shows the master key and the progress per target", async () => {
    const { container } = renderIt();
    expect(await screen.findByText("Hauptschlüssel: 2026-12")).toBeInTheDocument();
    expect(screen.getByText(/78,6 % aller Kopien/)).toBeInTheDocument();
    const meter = screen.getByRole("meter", { name: "Verschlüsselungsfortschritt primary-s3" });
    expect(meter).toHaveAttribute("aria-valuenow", "70");
    expect(screen.getByText("Archiv")).toBeInTheDocument();
    expect(screen.getByText(/2 unverschlüsselt · 1 älterer Schlüssel/)).toBeInTheDocument();
    expect(screen.getByText(/entfernbar: 2025-01/)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("starts a run and reloads the progress", async () => {
    runMock.mockResolvedValue({
      encrypted: 2,
      rewrapped: 1,
      recorded: 0,
      failed: 0,
      errors: [],
      more: false,
      seconds: 0.4,
    });
    renderIt();
    fireEvent.click(await screen.findByRole("button", { name: "Jetzt umstellen" }));
    expect(
      await screen.findByText("2 verschlüsselt, 1 umgeschlüsselt, 0 fehlgeschlagen.")
    ).toBeInTheDocument();
    expect(runMock).toHaveBeenCalledWith("token-1");
    await waitFor(() => expect(statusMock).toHaveBeenCalledTimes(2));
  });

  it("warns about missing master keys and says when encryption is off", async () => {
    statusMock.mockResolvedValue({ ...STATUS, missing_keys: ["2024-01"] });
    const { unmount } = renderIt();
    expect(await screen.findByRole("alert")).toHaveTextContent("2024-01");
    unmount();
    statusMock.mockResolvedValue({ ...STATUS, enabled: false, current_key: null });
    renderIt();
    expect(await screen.findByText(/Verschlüsselung aus/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Jetzt umstellen" })).not.toBeInTheDocument();
  });
});
