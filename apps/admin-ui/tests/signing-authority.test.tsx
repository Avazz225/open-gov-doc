import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SigningAuthority } from "@/components/SigningAuthority";
import { I18nProvider } from "@/i18n";

// Signing authority (P109-S3, ADR 0293 Decision 2).

const mocks = vi.hoisted(() => ({
  listSigningRules: vi.fn(),
  createSigningRule: vi.fn(),
  deleteSigningRule: vi.fn(),
  listObjectTypes: vi.fn(),
  listRoles: vi.fn(),
  listGroups: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  ...mocks,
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
      permissions: ["admin.signing_authority"],
      accessToken: "token-1",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

const RULE = {
  id: "r1",
  object_type_id: 9,
  kinds: ["schlusszeichnen"],
  principal_type: "role",
  principal_name: "Amtsleitung",
  reserved: true,
  note: "Grundsatzfragen",
  created_by: "admin",
  created_at: "2026-12-10T10:00:00Z",
};

function renderPage() {
  return render(
    <I18nProvider>
      <SigningAuthority />
    </I18nProvider>
  );
}

describe("SigningAuthority", () => {
  beforeEach(() => {
    Object.values(mocks).forEach((fn) => fn.mockReset());
    mocks.listSigningRules.mockResolvedValue([RULE]);
    mocks.listObjectTypes.mockResolvedValue([
      { id: 9, name: "Bescheid", applies_to: "document", attributes: [] },
      { id: 3, name: "Akte", applies_to: "folder", attributes: [] },
    ]);
    mocks.listRoles.mockResolvedValue([{ id: 1, name: "Amtsleitung" }]);
    mocks.listGroups.mockResolvedValue([{ id: "g1", name: "Bauamt" }]);
  });

  it("lists the rules with type, authority and reservation", async () => {
    const { container } = renderPage();
    expect(await screen.findByRole("cell", { name: "Bescheid" })).toBeInTheDocument();
    expect(screen.getByText("Rolle: Amtsleitung")).toBeInTheDocument();
    expect(screen.getByText("Grundsatzfragen")).toBeInTheDocument();
    // Folder types aren't offered: rules are about documents.
    expect(screen.queryByRole("option", { name: "Akte" })).not.toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("adds a rule for an org unit and every type", async () => {
    mocks.createSigningRule.mockResolvedValue({ ...RULE, id: "r2" });
    renderPage();
    await screen.findByRole("cell", { name: "Bescheid" });
    fireEvent.change(screen.getByLabelText("Art"), { target: { value: "group" } });
    fireEvent.change(screen.getByLabelText("Wer"), { target: { value: "Bauamt" } });
    fireEvent.click(screen.getByLabelText("Billigung"));
    fireEvent.click(screen.getByRole("button", { name: "Hinzufügen" }));
    await waitFor(() =>
      expect(mocks.createSigningRule).toHaveBeenCalledWith("token-1", {
        object_type_id: null,
        kinds: ["schlusszeichnen", "billigen"],
        principal_type: "group",
        principal_name: "Bauamt",
        reserved: false,
        note: "",
      })
    );
    expect(mocks.listSigningRules).toHaveBeenCalledTimes(2);
  });

  it("removes a rule and shows a refusal", async () => {
    mocks.deleteSigningRule.mockRejectedValueOnce(
      new (await import("@/lib/api")).ApiError(403, "Fehlende Berechtigung")
    );
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Regel für Amtsleitung entfernen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Fehlende Berechtigung");
  });
});
