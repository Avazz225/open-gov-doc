import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AdminSidebar } from "@/components/AdminSidebar";
import { I18nProvider } from "@/i18n";

vi.mock("next/navigation", () => ({
  usePathname: () => "/users/",
}));

let mockPermissions: string[] = [];

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return {
    ...actual,
    useAuth: () => ({
      user: { sub: "u1", username: "admin", email: null, realm_roles: [] },
      permissions: mockPermissions,
      accessToken: "token-123",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

function renderSidebar() {
  return render(
    <I18nProvider>
      <AdminSidebar />
    </I18nProvider>
  );
}

describe("AdminSidebar", () => {
  beforeEach(() => {
    window.localStorage.clear();
    // Post-Roadmap Phase 38 Session 3: `admin.object_config` gates
    // "Objekttypen" now too (previously ungated). Phase 45 Session 5:
    // `breakglass.approve` now gates "Superuser Break-Glass" too
    // (previously ungated).
    mockPermissions = [
      "admin.user_management",
      "admin.object_config",
      "breakglass.approve",
      // P106-S3: "Registry" needs admin.monitoring.
      "admin.monitoring",
    ];
  });

  it("shows both groups expanded by default with their nav items", () => {
    renderSidebar();

    expect(screen.getByText("Nutzende & Rollen")).toBeInTheDocument();
    expect(screen.getByText("Objekttypen")).toBeInTheDocument();
    expect(screen.getByText("Registry")).toBeInTheDocument();
    expect(screen.getByText("Installationsverwaltung")).toBeInTheDocument();
    expect(screen.getByText("Superuser Break-Glass")).toBeInTheDocument();
  });

  it("collapses a group and persists the state across remounts", () => {
    const { unmount } = renderSidebar();

    fireEvent.click(screen.getByText("Verwaltung"));

    expect(screen.queryByText("Nutzende & Rollen")).not.toBeInTheDocument();
    unmount();

    renderSidebar();
    expect(screen.queryByText("Nutzende & Rollen")).not.toBeInTheDocument();
    expect(screen.getByText("Installationsverwaltung")).toBeInTheDocument();
  });

  it("hides the users entry without the domain-admin-users capability (4.6)", () => {
    mockPermissions = [];

    renderSidebar();

    expect(screen.queryByText("Nutzende & Rollen")).not.toBeInTheDocument();
    // Since P106-S3 "Registry" needs admin.monitoring too.
    expect(screen.queryByText("Registry")).not.toBeInTheDocument();
    // "Installationsverwaltung" carries no `requiresCapability` - stays visible.
    expect(screen.getByText("Installationsverwaltung")).toBeInTheDocument();
  });

  it("hides the object types entry without the admin.object_config capability (Post-Roadmap Phase 38 Session 3)", () => {
    mockPermissions = [];

    renderSidebar();

    expect(screen.queryByText("Objekttypen")).not.toBeInTheDocument();
    expect(screen.queryByText("Kennzeichen-Einstellungen")).not.toBeInTheDocument();
  });

  it("hides the query console entry without the admin.query_console capability (6.1, P8-S1)", () => {
    mockPermissions = [];

    renderSidebar();

    expect(screen.queryByText("Query-Konsole")).not.toBeInTheDocument();
  });

  it("hides superuser/archival-transfers/forensic-trace/reports entries without their respective capabilities (Phase 45 Session 5)", () => {
    mockPermissions = [];

    renderSidebar();

    expect(screen.queryByText("Superuser Break-Glass")).not.toBeInTheDocument();
    expect(screen.queryByText("Aussonderung & Archivierung")).not.toBeInTheDocument();
    expect(screen.queryByText("Forensik-Trace")).not.toBeInTheDocument();
    expect(screen.queryByText("Standardberichte")).not.toBeInTheDocument();
    // Since P106-S3 "Löschregister" needs deletion or retention administration.
    expect(screen.queryByText("Löschregister")).not.toBeInTheDocument();
  });

  it("shows the deletion register with retention administration alone (P106-S3)", () => {
    mockPermissions = ["admin.retention"];

    renderSidebar();

    expect(screen.getByText("Löschregister")).toBeInTheDocument();
  });

  it("shows the query console entry with the admin.query_console capability", () => {
    mockPermissions = ["admin.query_console"];

    renderSidebar();

    expect(screen.getByText("Query-Konsole")).toBeInTheDocument();
  });

  it("hides the teamspaces entry without the admin.teamspace_management capability (Post-Roadmap Phase 22 Session 5)", () => {
    mockPermissions = [];

    renderSidebar();

    expect(screen.queryByText("Team-Arbeitsbereiche")).not.toBeInTheDocument();
  });

  it("shows the teamspaces entry with the admin.teamspace_management capability", () => {
    mockPermissions = ["admin.teamspace_management"];

    renderSidebar();

    expect(screen.getByText("Team-Arbeitsbereiche")).toBeInTheDocument();
  });

  // P105-S26 (ADR 0286, WCAG 2.4.5): a second way to every page.
  it("finds pages by name across groups, even collapsed ones, and announces the count", () => {
    renderSidebar();
    fireEvent.click(screen.getByText("Verwaltung"));
    expect(screen.queryByText("Objekttypen")).not.toBeInTheDocument();

    fireEvent.change(screen.getByRole("searchbox", { name: "Seite suchen" }), {
      target: { value: "objekt" },
    });

    expect(screen.getByRole("link", { name: "Objekttypen" }).getAttribute("href")).toMatch(
      /^\/object-types\/?$/
    );
    expect(screen.getByRole("status")).toHaveTextContent("1 Seite(n) gefunden");
    expect(screen.queryByText("Registry")).not.toBeInTheDocument();

    fireEvent.change(screen.getByRole("searchbox", { name: "Seite suchen" }), {
      target: { value: "gibt es nicht" },
    });
    expect(screen.getByRole("status")).toHaveTextContent("Keine Seite gefunden.");
  });
});
