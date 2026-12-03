import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { IntegrationClients } from "@/components/IntegrationClients";
import { I18nProvider } from "@/i18n";

// P105-S28 (ADR 0287): Fachverfahren-Anbindungen.

const mocks = vi.hoisted(() => ({
  list: vi.fn(),
  create: vi.fn(),
  update: vi.fn(),
  rotate: vi.fn(),
  remove: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  listIntegrationClients: (...args: unknown[]) => mocks.list(...args),
  createIntegrationClient: (...args: unknown[]) => mocks.create(...args),
  updateIntegrationClient: (...args: unknown[]) => mocks.update(...args),
  rotateIntegrationClientSecret: (...args: unknown[]) => mocks.rotate(...args),
  deleteIntegrationClient: (...args: unknown[]) => mocks.remove(...args),
  odataUrl: () => "http://gw/api/integration-service/odata/",
  ApiError: class ApiError extends Error {},
}));

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return {
    ...actual,
    useAuth: () => ({ accessToken: "token-123", permissions: ["admin.user_management"] }),
  };
});

const CLIENT = {
  client_id: "fv-bauamt",
  name: "Bauamt-Software",
  description: "Bauaufsicht",
  enabled: true,
  auth_method: "client_secret",
  rate_limit: 1200,
  principal_id: "sa-1",
  certificate: null,
  created_at: null,
  last_used_at: null,
};

function renderPage() {
  return render(
    <I18nProvider>
      <IntegrationClients />
    </I18nProvider>
  );
}

beforeEach(() => {
  Object.values(mocks).forEach((m) => m.mockReset());
  mocks.list.mockResolvedValue([CLIENT]);
});

describe("IntegrationClients", () => {
  it("lists clients with principal and actions, without axe findings", async () => {
    const { container } = renderPage();
    const row = (await screen.findByText("Bauamt-Software")).closest("tr")!;
    expect(within(row).getByText("fv-bauamt")).toBeInTheDocument();
    expect(within(row).getByText(/sa-1/)).toBeInTheDocument();
    expect(within(row).getByText("noch nie")).toBeInTheDocument();
    expect(
      await axe(container, { rules: { "color-contrast": { enabled: false } } })
    ).toHaveNoViolations();
  });

  it("needs a name, then shows the secret once until confirmed", async () => {
    mocks.create.mockResolvedValue({
      client: { ...CLIENT, client_id: "fv-neu", name: "Neu" },
      client_secret: "geheim-123",
      token_endpoint: "http://kc/realms/dms/protocol/openid-connect/token",
    });
    renderPage();
    await screen.findByText("Bauamt-Software");
    fireEvent.click(screen.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Namen");
    expect(mocks.create).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Neu" } });
    fireEvent.change(screen.getByLabelText("Anfragen pro Minute"), { target: { value: "300" } });
    fireEvent.click(screen.getByRole("button", { name: "Anlegen" }));

    const panel = await screen.findByRole("region", { name: "Zugangsdaten für Neu" });
    expect(within(panel).getByText("geheim-123")).toBeInTheDocument();
    expect(within(panel).getByText(/openid-connect\/token/)).toBeInTheDocument();
    expect(within(panel).getByText(/integration-service\/odata/)).toBeInTheDocument();
    expect(mocks.create).toHaveBeenCalledWith("token-123", {
      name: "Neu",
      description: "",
      rate_limit: 300,
      certificate: null,
    });
    await waitFor(() => expect(panel).toHaveFocus());

    fireEvent.click(within(panel).getByRole("button", { name: "Ich habe das Secret übernommen" }));
    expect(screen.queryByText("geheim-123")).not.toBeInTheDocument();
  });

  it("rotates, disables and deletes after confirmation", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    mocks.rotate.mockResolvedValue({
      client_id: "fv-bauamt",
      client_secret: "neu-456",
      token_endpoint: "http://kc/token",
    });
    mocks.update.mockResolvedValue({ ...CLIENT, enabled: false });
    mocks.remove.mockResolvedValue(undefined);
    renderPage();
    await screen.findByText("Bauamt-Software");

    fireEvent.click(screen.getByRole("button", { name: "Secret erneuern" }));
    expect(await screen.findByText("neu-456")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Sperren" }));
    await waitFor(() =>
      expect(mocks.update).toHaveBeenCalledWith("token-123", "fv-bauamt", { enabled: false })
    );
    fireEvent.click(screen.getByRole("button", { name: "Löschen" }));
    await waitFor(() => expect(mocks.remove).toHaveBeenCalledWith("token-123", "fv-bauamt"));
    expect(await screen.findByText("Anbindung „Bauamt-Software“ gelöscht.")).toBeInTheDocument();
  });
});
