import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { IconRail } from "@/components/IconRail";
import { I18nProvider } from "@/i18n";

// P105-S49 (ADR 0288): the „Geteilt" entry in tenant mode, and the guest's
// reduced rail (only what is shared with them and the document view).

const auth = vi.hoisted(() => ({ roles: [] as string[] }));

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return {
    ...actual,
    useAuth: () => ({
      accessToken: "token-123",
      permissions: [],
      user: { sub: "u3", username: "bert", email: null, realm_roles: auth.roles },
    }),
  };
});

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, countDueReminders: vi.fn().mockResolvedValue(0) };
});

function renderRail(tenantMode: boolean) {
  return render(
    <I18nProvider>
      <IconRail activeView="documents" onSelectView={vi.fn()} tenantMode={tenantMode} />
    </I18nProvider>
  );
}

describe("IconRail and shares across tenants", () => {
  it("offers „Geteilt“ only in tenant mode", () => {
    auth.roles = [];
    const { unmount } = renderRail(false);
    expect(screen.queryByRole("button", { name: "Geteilt" })).not.toBeInTheDocument();
    unmount();
    renderRail(true);
    expect(screen.getByRole("button", { name: "Geteilt" })).toBeInTheDocument();
    expect(screen.getByTitle("Papierkorb")).toBeInTheDocument();
  });

  it("shows a guest only what is shared and the documents", () => {
    auth.roles = ["og-guest"];
    renderRail(true);
    expect(screen.getByRole("button", { name: "Für Sie freigegeben" })).toBeInTheDocument();
    expect(screen.getByTitle("Dokumente")).toBeInTheDocument();
    expect(screen.getAllByRole("button")).toHaveLength(2);
  });
});
