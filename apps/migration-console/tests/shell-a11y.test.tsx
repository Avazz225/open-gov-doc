import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Shell } from "@/components/Shell";
import { I18nProvider } from "@/i18n";

// P105-S22 (ADR 0286): skip link, landmarks, the active tab and the page title.

vi.mock("next/navigation", () => ({ usePathname: () => "/import-runs/" }));
vi.mock("@/components/AccountMenu", () => ({ AccountMenu: () => <div>Konto</div> }));
vi.mock("@/components/MaintenanceBanner", () => ({ MaintenanceBanner: () => null }));

describe("Shell", () => {
  it("has a skip link, a named navigation with the active tab marked, and a page title", () => {
    render(
      <I18nProvider>
        <Shell>
          <p>Inhalt</p>
        </Shell>
      </I18nProvider>
    );
    const skip = screen.getByRole("link", { name: "Zum Inhalt springen" });
    expect(document.body.querySelector("a, button")).toBe(skip);
    expect(screen.getByRole("main")).toHaveAttribute("id", "main");
    const nav = screen.getByRole("navigation", { name: "Hauptnavigation" });
    expect(screen.getByRole("banner")).toContainElement(nav);
    const active = screen.getByRole("link", { name: "Importläufe" });
    expect(active).toHaveAttribute("aria-current", "page");
    expect(nav.querySelectorAll('[aria-current="page"]')).toHaveLength(1);
    expect(document.title).toBe("Importläufe – OG Doc Migrations-Konsole");
  });
});
