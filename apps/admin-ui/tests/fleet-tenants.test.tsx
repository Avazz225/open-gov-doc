import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { FleetTenants } from "@/components/FleetTenants";
import { I18nProvider } from "@/i18n";

// P105-S46 (ADR 0288): the platform's tenants in the fleet view.

const mocks = vi.hoisted(() => ({
  list: vi.fn(),
  get: vi.fn(),
  create: vi.fn(),
  suspend: vi.fn(),
  resume: vi.fn(),
  identity: vi.fn(),
  template: vi.fn(),
  request: vi.fn(),
  cancel: vi.fn(),
  approve: vi.fn(),
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    listTenants: (...a: unknown[]) => mocks.list(...a),
    getTenant: (...a: unknown[]) => mocks.get(...a),
    createTenant: (...a: unknown[]) => mocks.create(...a),
    suspendTenant: (...a: unknown[]) => mocks.suspend(...a),
    resumeTenant: (...a: unknown[]) => mocks.resume(...a),
    applyTenantIdentity: (...a: unknown[]) => mocks.identity(...a),
    applyTenantTemplate: (...a: unknown[]) => mocks.template(...a),
    requestTenantDeletion: (...a: unknown[]) => mocks.request(...a),
    cancelTenantDeletion: (...a: unknown[]) => mocks.cancel(...a),
    approveTenantDeletion: (...a: unknown[]) => mocks.approve(...a),
  };
});

const SHARED = { postgres: "shared", nats: "shared", s3: "shared", keycloak: "shared" };
function tenant(overrides: Record<string, unknown> = {}) {
  return {
    id: "kreis-nord",
    display_name: "Kreis Nord",
    status: "active",
    components: SHARED,
    quotas: { users: 3, storage_gb: null },
    installation_id: "i-1",
    has_template: true,
    template_applied_at: null,
    identity_applied_at: null,
    identity_result: null,
    suspended_at: null,
    suspended_by: null,
    deletion_requested_by: null,
    deletion_requested_at: null,
    deleted_by: null,
    deleted_at: null,
    created_by: "olga",
    created_at: "2026-12-04T08:00:00Z",
    updated_at: "2026-12-04T08:00:00Z",
    ...overrides,
  };
}
const OLGA = { id: "o1", name: "olga", is_admin: true, created_at: "", revoked_at: null };

function show(operator = OLGA) {
  return render(
    <I18nProvider>
      <FleetTenants operatorKey="op-key" operator={operator} />
    </I18nProvider>
  );
}

beforeEach(() => {
  Object.values(mocks).forEach((m) => m.mockReset());
  vi.spyOn(window, "confirm").mockReturnValue(true);
});

describe("FleetTenants", () => {
  it("lists tenants with components and people against the quota", async () => {
    mocks.list.mockResolvedValue([tenant()]);
    mocks.get.mockResolvedValue(tenant({ usage: { users: 4, users_over_quota: true } }));
    const { container } = show();
    const card = await screen.findByRole("listitem", { name: "Kreis Nord" });
    await waitFor(() => expect(within(card).getByText("über dem Kontingent")).toBeInTheDocument());
    expect(within(card).getByText(/4\s*\/ 3/)).toBeInTheDocument();
    expect(within(card).getByText("Anmeldung: gemeinsam")).toBeInTheDocument();
    expect(mocks.get).toHaveBeenCalledWith("kreis-nord", "op-key");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("suspends and applies identity and template", async () => {
    mocks.list.mockResolvedValue([tenant()]);
    mocks.get.mockResolvedValue(tenant());
    mocks.suspend.mockResolvedValue(tenant({ status: "suspended" }));
    mocks.identity.mockResolvedValue(tenant());
    mocks.template.mockResolvedValue(tenant());
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Sperren" }));
    await waitFor(() => expect(mocks.suspend).toHaveBeenCalledWith("kreis-nord", "op-key"));
    expect(await screen.findByRole("status")).toHaveTextContent("Mandant gesperrt");
    fireEvent.click(screen.getByRole("button", { name: "AD und SAML anwenden" }));
    await waitFor(() => expect(mocks.identity).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: "Vorlage einspielen" }));
    await waitFor(() => expect(mocks.template).toHaveBeenCalled());
  });

  it("lets only a second person approve a deletion", async () => {
    const requested = tenant({
      status: "deletion_requested",
      deletion_requested_by: "olga",
      deletion_requested_at: "2026-12-04T09:00:00Z",
    });
    mocks.list.mockResolvedValue([requested]);
    mocks.get.mockResolvedValue(requested);
    const own = show();
    const approve = await screen.findByRole("button", { name: "Löschen freigeben" });
    expect(approve).toBeDisabled();
    expect(screen.getByText(/zweite Person/)).toBeInTheDocument();
    own.unmount();

    mocks.approve.mockResolvedValue({
      tenant: tenant({ status: "deleted" }),
      keycloak: { clients: 2, identity_providers: 0, people_deleted: 4, people_kept: 1 },
      removal_steps: ["scripts/platform/tenant-postgres.sh kreis-nord.env --drop"],
    });
    show({ ...OLGA, id: "o2", name: "paul" });
    fireEvent.click(await screen.findByRole("button", { name: "Löschen freigeben" }));
    await waitFor(() => expect(mocks.approve).toHaveBeenCalledWith("kreis-nord", "op-key"));
    expect(await screen.findByText(/4 Personen, 2 Clients/)).toBeInTheDocument();
    expect(
      screen.getByText("scripts/platform/tenant-postgres.sh kreis-nord.env --drop")
    ).toBeInTheDocument();
  });

  it("creates a tenant and shows its bundle once", async () => {
    mocks.list.mockResolvedValue([]);
    mocks.create.mockResolvedValue({
      tenant: tenant(),
      bundle: {
        compose_env: "DMS_TENANT_ID=kreis-nord\n",
        helm_values: { keycloak: { tenant: "kreis-nord" } },
        kubernetes_secrets: [{ name: "kreis-nord-nats", stringData: { url: "nats://x" } }],
        steps: ["scripts/platform/tenant-up.sh kreis-nord.env"],
      },
    });
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    const { container } = show();
    fireEvent.click(await screen.findByRole("button", { name: "Neuer Mandant" }));
    fireEvent.change(screen.getByLabelText(/^Kennung/), { target: { value: "kreis-nord" } });
    fireEvent.change(screen.getByLabelText("Anzeigename"), { target: { value: "Kreis Nord" } });
    fireEvent.change(screen.getByLabelText(/Adresse des Gateways/), {
      target: { value: "https://kreis-nord.example" },
    });
    fireEvent.click(
      within(screen.getByRole("group", { name: "Anmeldung" })).getByLabelText("eigen")
    );
    expect(screen.getByLabelText(/Port-Versatz/)).toBeDisabled();
    expect(await axe(container)).toHaveNoViolations();
    fireEvent.click(screen.getByRole("button", { name: "Mandant anlegen" }));
    await waitFor(() => expect(mocks.create).toHaveBeenCalled());
    const [payload] = mocks.create.mock.calls[0];
    expect(payload.components.keycloak).toBe("dedicated");
    expect(payload.compose_port_offset).toBeNull();
    expect(await screen.findByText(/nur jetzt angezeigt/)).toBeInTheDocument();
    const links = screen.getAllByRole("link");
    expect(links.map((l) => l.getAttribute("download"))).toEqual([
      "kreis-nord.env",
      "kreis-nord-values.json",
      "kreis-nord-secrets.json",
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Ich habe das Bündel gesichert" }));
    expect(screen.queryByText(/nur jetzt angezeigt/)).not.toBeInTheDocument();
  });
});
