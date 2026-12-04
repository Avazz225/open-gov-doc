import { render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { TenantSwitcher } from "@/components/TenantSwitcher";
import { I18nProvider } from "@/i18n";

// P105-S47 (ADR 0288): people in several tenants of the platform's shared realm.

const mocks = vi.hoisted(() => ({ tenants: vi.fn() }));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, getMyTenants: (...args: unknown[]) => mocks.tenants(...args) };
});

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return { ...actual, useAuth: () => ({ accessToken: "token-123" }) };
});

function entry(id: string, name: string, current: boolean, url: string | null) {
  const base = {
    id,
    display_name: name,
    current,
    user_ui_url: null as string | null,
    admin_ui_url: null as string | null,
  };
  return { ...base, admin_ui_url: url };
}

beforeEach(() => mocks.tenants.mockReset());

describe("TenantSwitcher", () => {
  it("names the current tenant and links to the others", async () => {
    mocks.tenants.mockResolvedValue([
      entry("t2", "Kreis Nord", true, "https://nord.example"),
      entry("t3", "Amt Süd", false, "https://sued.example"),
      entry("t4", "Zweckverband", false, null),
    ]);
    const { container } = render(
      <I18nProvider>
        <TenantSwitcher />
      </I18nProvider>
    );
    expect(await screen.findByText("Mandant: Kreis Nord")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Zu Amt Süd wechseln" })).toHaveAttribute(
      "href",
      "https://sued.example"
    );
    expect(screen.getByText("Zweckverband (keine Adresse hinterlegt)")).toBeInTheDocument();
    expect(mocks.tenants).toHaveBeenCalledWith("token-123");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("stays away for one tenant or a standalone installation", async () => {
    mocks.tenants.mockResolvedValue([entry("t2", "Kreis Nord", true, null)]);
    const { container } = render(
      <I18nProvider>
        <TenantSwitcher />
      </I18nProvider>
    );
    await waitFor(() => expect(mocks.tenants).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
