import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AdminShell } from "@/components/AdminShell";
import { I18nProvider } from "@/i18n";

// P105-S21 (ADR 0286): the admin shell's skip link, landmarks and page title.

vi.mock("next/navigation", () => ({ usePathname: () => "/users/" }));
vi.mock("@/components/AccountMenu", () => ({ AccountMenu: () => <div>Konto</div> }));
vi.mock("@/components/AdminSidebar", () => ({
  AdminSidebar: () => <nav aria-label="Administration">Navigation</nav>,
}));
vi.mock("@/components/MaintenanceBanner", () => ({ MaintenanceBanner: () => null }));
vi.mock("@/components/LicenseStatusBanner", () => ({ LicenseStatusBanner: () => null }));
vi.mock("@/components/InstallationSwitcher", () => ({ InstallationSwitcher: () => null }));

describe("AdminShell", () => {
  it("has a skip link to main, a banner with the h1 and a title naming the page", () => {
    render(
      <I18nProvider>
        <AdminShell title="Nutzende & Rollen">
          <p>Inhalt</p>
        </AdminShell>
      </I18nProvider>
    );
    const skip = screen.getByRole("link", { name: "Zum Inhalt springen" });
    expect(skip).toHaveAttribute("href", "#main");
    expect(document.body.querySelector("a, button")).toBe(skip);
    expect(screen.getByRole("main")).toHaveAttribute("id", "main");
    expect(screen.getByRole("main")).toContainElement(screen.getByText("Inhalt"));
    expect(screen.getByRole("banner")).toContainElement(
      screen.getByRole("heading", { level: 1, name: "Nutzende & Rollen" })
    );
    expect(document.title).toBe("Nutzende & Rollen – OG Doc Administration");
  });
});
