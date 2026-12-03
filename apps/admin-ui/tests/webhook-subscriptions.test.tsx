import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { WebhookSubscriptions } from "@/components/WebhookSubscriptions";
import { I18nProvider } from "@/i18n";

// P105-S33 (ADR 0287 Decision 4): webhook subscriptions below the
// Fachverfahren connections.

const mocks = vi.hoisted(() => ({
  subs: vi.fn(),
  clients: vi.fn(),
  types: vi.fn(),
  create: vi.fn(),
  update: vi.fn(),
  remove: vi.fn(),
  rotate: vi.fn(),
  test: vi.fn(),
  deliveries: vi.fn(),
  redeliver: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  listWebhookSubscriptions: (...args: unknown[]) => mocks.subs(...args),
  listIntegrationClients: (...args: unknown[]) => mocks.clients(...args),
  listWebhookEventTypes: (...args: unknown[]) => mocks.types(...args),
  createWebhookSubscription: (...args: unknown[]) => mocks.create(...args),
  updateWebhookSubscription: (...args: unknown[]) => mocks.update(...args),
  deleteWebhookSubscription: (...args: unknown[]) => mocks.remove(...args),
  rotateWebhookSecret: (...args: unknown[]) => mocks.rotate(...args),
  testWebhookSubscription: (...args: unknown[]) => mocks.test(...args),
  listWebhookDeliveries: (...args: unknown[]) => mocks.deliveries(...args),
  redeliverWebhook: (...args: unknown[]) => mocks.redeliver(...args),
  ApiError: class ApiError extends Error {},
}));

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return {
    ...actual,
    useAuth: () => ({ accessToken: "token-123", permissions: ["admin.user_management"] }),
  };
});

const SUB = {
  id: "whsub_1",
  owner_principal: "sa-1",
  description: "Bauakten",
  url: "https://bauamt.example/hook",
  event_types: ["document.created"],
  scope_folder_id: "akte-1",
  scope_object_type_id: null,
  scope_case_id: null,
  active: false,
  paused_reason: "3 Zustellungen nacheinander fehlgeschlagen",
  paused_at: "2026-12-03T07:00:00Z",
  consecutive_failures: 3,
  previous_secret_expires_at: null,
  created_by: "2",
  created_at: "2026-12-01T07:00:00Z",
  updated_at: "2026-12-03T07:00:00Z",
  pending_deliveries: 0,
  last_delivery_status: "failed",
  last_delivery_at: "2026-12-03T07:00:00Z",
};

const FAILED = {
  id: "msg_1",
  subscription_id: "whsub_1",
  event_id: "e-1",
  event_type: "document.created",
  status: "failed",
  attempts: 8,
  is_test: false,
  next_attempt_at: null,
  last_status_code: 503,
  last_error: null,
  created_at: "2026-12-02T07:00:00Z",
  finished_at: "2026-12-03T07:00:00Z",
};

function renderSection() {
  return render(
    <I18nProvider>
      <WebhookSubscriptions />
    </I18nProvider>
  );
}

beforeEach(() => {
  Object.values(mocks).forEach((m) => m.mockReset());
  mocks.subs.mockResolvedValue([SUB]);
  mocks.clients.mockResolvedValue([
    { client_id: "fv-bauamt", name: "Bauamt-Software", principal_id: "sa-1" },
  ]);
  mocks.types.mockResolvedValue([
    { name: "document.created", label: "Dokument angelegt", object_type: "document" },
    { name: "case.closed", label: "Vorgang abgeschlossen", object_type: "case" },
  ]);
  mocks.deliveries.mockResolvedValue({ items: [FAILED], total: 1 });
});

describe("WebhookSubscriptions", () => {
  it("shows a paused subscription with its reason and client, without axe findings", async () => {
    const { container } = renderSection();
    const row = (await screen.findByText("Bauakten")).closest("tr")!;
    expect(within(row).getByText("Bauamt-Software")).toBeInTheDocument();
    expect(within(row).getByText("pausiert (Fehler)")).toBeInTheDocument();
    expect(within(row).getByText(/nacheinander fehlgeschlagen/)).toBeInTheDocument();
    expect(within(row).getByText("Ordner akte-1")).toBeInTheDocument();
    expect(
      await axe(container, { rules: { "color-contrast": { enabled: false } } })
    ).toHaveNoViolations();
  });

  it("validates, creates for a client and shows the secret once", async () => {
    mocks.create.mockResolvedValue({ ...SUB, id: "whsub_2", description: "", secret: "whsec_x" });
    renderSection();
    await screen.findByText("Bauakten");
    fireEvent.click(screen.getByRole("button", { name: "Abonnieren" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Anbindung");

    fireEvent.change(screen.getByLabelText("Anbindung"), { target: { value: "sa-1" } });
    fireEvent.change(screen.getByLabelText("Ziel-URL"), {
      target: { value: "https://bauamt.example/neu" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Abonnieren" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Ereignis");
    fireEvent.click(screen.getByLabelText("Vorgang abgeschlossen"));
    fireEvent.change(screen.getByLabelText("Vorgangs-ID"), { target: { value: "case-9" } });
    fireEvent.click(screen.getByRole("button", { name: "Abonnieren" }));

    const panel = await screen.findByRole("region", { name: /Signatur-Secret/ });
    expect(within(panel).getByText("whsec_x")).toBeInTheDocument();
    expect(mocks.create).toHaveBeenCalledWith("token-123", {
      owner_principal: "sa-1",
      url: "https://bauamt.example/neu",
      description: "",
      event_types: ["case.closed"],
      scope_folder_id: null,
      scope_object_type_id: null,
      scope_case_id: "case-9",
    });
    await waitFor(() => expect(panel).toHaveFocus());
    fireEvent.click(within(panel).getByRole("button", { name: "Ich habe das Secret übernommen" }));
    expect(screen.queryByText("whsec_x")).not.toBeInTheDocument();
  });

  it("resumes, tests, opens the log and redelivers", async () => {
    mocks.update.mockResolvedValue({ ...SUB, active: true, paused_reason: null });
    mocks.test.mockResolvedValue({ ...FAILED, status: "succeeded", last_status_code: 204 });
    mocks.redeliver.mockResolvedValue({ ...FAILED, status: "pending" });
    renderSection();
    await screen.findByText("Bauakten");

    fireEvent.click(screen.getByRole("button", { name: "Fortsetzen" }));
    await waitFor(() =>
      expect(mocks.update).toHaveBeenCalledWith("token-123", "whsub_1", { active: true })
    );
    fireEvent.click(screen.getByRole("button", { name: "Testen" }));
    expect(await screen.findByText("Test zugestellt (HTTP 204).")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Protokoll" }));
    const log = await screen.findByRole("region", { name: "Zustellprotokoll: Bauakten" });
    expect(await within(log).findByText("HTTP 503")).toBeInTheDocument();
    fireEvent.change(within(log).getByLabelText("Status"), { target: { value: "failed" } });
    await waitFor(() =>
      expect(mocks.deliveries).toHaveBeenLastCalledWith("token-123", "whsub_1", "failed")
    );
    fireEvent.click(await within(log).findByRole("button", { name: "Erneut zustellen" }));
    await waitFor(() => expect(mocks.redeliver).toHaveBeenCalledWith("token-123", "msg_1"));
  });

  it("rotates and deletes after confirmation", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    mocks.rotate.mockResolvedValue({
      secret: "whsec_neu",
      previous_secret_valid_until: "2026-12-04T07:00:00Z",
    });
    mocks.remove.mockResolvedValue(undefined);
    renderSection();
    await screen.findByText("Bauakten");
    fireEvent.click(screen.getByRole("button", { name: "Secret erneuern" }));
    expect(await screen.findByText("whsec_neu")).toBeInTheDocument();
    expect(screen.getByText(/signiert noch bis/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Löschen" }));
    await waitFor(() => expect(mocks.remove).toHaveBeenCalledWith("token-123", "whsub_1"));
  });
});
