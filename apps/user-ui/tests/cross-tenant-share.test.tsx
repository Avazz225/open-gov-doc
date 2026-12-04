import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CrossTenantPane } from "@/components/CrossTenantPane";
import { CrossTenantShareModal } from "@/components/CrossTenantShareModal";
import { I18nProvider } from "@/i18n";

// P105-S49 (ADR 0288): sharing with another tenant, and both directions of
// the „Geteilt" pane (a guest here; a person whose tenant receives shares).

const mocks = vi.hoisted(() => ({
  tenants: vi.fn(),
  list: vi.fn(),
  create: vi.fn(),
  revoke: vi.fn(),
  guestShares: vi.fn(),
  received: vi.fn(),
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    getShareTenants: (...args: unknown[]) => mocks.tenants(...args),
    listObjectShares: (...args: unknown[]) => mocks.list(...args),
    createCrossTenantShare: (...args: unknown[]) => mocks.create(...args),
    revokeCrossTenantShare: (...args: unknown[]) => mocks.revoke(...args),
    getMyGuestShares: (...args: unknown[]) => mocks.guestShares(...args),
    getMyReceivedShares: (...args: unknown[]) => mocks.received(...args),
  };
});

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return { ...actual, useAuth: () => ({ accessToken: "token-123" }) };
});

const TENANTS = [
  { id: "t3", display_name: "Amt Süd", user_ui_url: null, admin_ui_url: null, current: false },
  { id: "t4", display_name: "Zweckverband", user_ui_url: null, admin_ui_url: null, current: false },
];
const SHARE = {
  id: 9,
  guest_username: "bert",
  guest_email: "bert@example.test",
  guest_group: null,
  home_tenants: "t3",
  resource_id: "akte-1",
  resource_type: "folder" as const,
  label: "Bauantrag 12",
  role: "Bearbeiten" as const,
  state: "active",
  created_at: "2026-12-04T09:00:00Z",
  notice_created_at: null,
};

function renderModal() {
  return render(
    <I18nProvider>
      <CrossTenantShareModal
        resourceId="akte-1"
        resourceType="folder"
        name="Bauantrag 12"
        onClose={vi.fn()}
      />
    </I18nProvider>
  );
}

beforeEach(() => {
  Object.values(mocks).forEach((mock) => mock.mockReset());
  mocks.tenants.mockResolvedValue(TENANTS);
});

describe("CrossTenantShareModal", () => {
  it("shares with a person of the chosen tenant and lists the shares", async () => {
    mocks.list.mockResolvedValueOnce([]).mockResolvedValue([SHARE]);
    mocks.create.mockResolvedValue(SHARE);
    const { container } = renderModal();
    expect(await screen.findByText("Mit keinem anderen Mandanten geteilt.")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();

    const share = screen.getByRole("button", { name: "Teilen" });
    expect(share).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Mandant"), { target: { value: "t3" } });
    fireEvent.change(screen.getByLabelText("Benutzername"), { target: { value: " bert " } });
    fireEvent.change(screen.getByLabelText("E-Mail"), { target: { value: "bert@example.test" } });
    fireEvent.change(screen.getByLabelText("Recht"), { target: { value: "Bearbeiten" } });
    fireEvent.click(share);

    await waitFor(() =>
      expect(mocks.create).toHaveBeenCalledWith("token-123", {
        tenant: "t3",
        resource_id: "akte-1",
        resource_type: "folder",
        role: "Bearbeiten",
        label: "Bauantrag 12",
        username: "bert",
        email: "bert@example.test",
      })
    );
    expect(await screen.findByText("Mit bert (Amt Süd) geteilt.")).toBeInTheDocument();
    expect(screen.getByText("Amt Süd · Bearbeiten")).toBeInTheDocument();
  });

  it("shares with a group and revokes", async () => {
    const groupShare = { ...SHARE, id: 10, guest_username: null, guest_group: "/t4/Bauamt" };
    mocks.list.mockResolvedValueOnce([groupShare]).mockResolvedValue([]);
    mocks.create.mockResolvedValue(groupShare);
    mocks.revoke.mockResolvedValue(undefined);
    renderModal();
    expect(await screen.findByText("Gruppe Bauamt")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Freigabe für /t4/Bauamt widerrufen" }));
    await waitFor(() => expect(mocks.revoke).toHaveBeenCalledWith("token-123", 10));
    expect(await screen.findByText("Mit keinem anderen Mandanten geteilt.")).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("Gruppe"));
    fireEvent.change(screen.getByLabelText("Mandant"), { target: { value: "t4" } });
    fireEvent.change(screen.getByLabelText("Name der Gruppe in diesem Mandanten"), {
      target: { value: "Bauamt" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Teilen" }));
    await waitFor(() =>
      expect(mocks.create).toHaveBeenCalledWith(
        "token-123",
        expect.objectContaining({ tenant: "t4", group: "Bauamt", role: "Lesen" })
      )
    );
  });

  it("says when a share waits for the person's first sign-in (P105-S50)", async () => {
    const pending = {
      ...SHARE,
      state: "pending_person",
      guest_username: "dora",
      home_tenants: "t4",
    };
    mocks.list.mockResolvedValueOnce([]).mockResolvedValue([pending]);
    mocks.create.mockResolvedValue(pending);
    renderModal();
    await screen.findByText("Mit keinem anderen Mandanten geteilt.");
    fireEvent.change(screen.getByLabelText("Mandant"), { target: { value: "t4" } });
    fireEvent.change(screen.getByLabelText("Benutzername"), { target: { value: "dora" } });
    fireEvent.change(screen.getByLabelText("E-Mail"), { target: { value: "dora@zv.test" } });
    fireEvent.click(screen.getByRole("button", { name: "Teilen" }));
    expect(
      await screen.findByText(/Mit dora \(Zweckverband\) geteilt – die Freigabe gilt, sobald/)
    ).toBeInTheDocument();
    expect(screen.getByText(/wartet auf die erste Anmeldung/)).toBeInTheDocument();
  });

  it("shows the server's refusal", async () => {
    const { ApiError } = await import("@/lib/api");
    mocks.list.mockResolvedValue([]);
    mocks.create.mockRejectedValue(
      new ApiError(404, "Keine Person eines anderen Mandanten mit diesem Benutzernamen")
    );
    renderModal();
    await screen.findByText("Mit keinem anderen Mandanten geteilt.");
    fireEvent.change(screen.getByLabelText("Benutzername"), { target: { value: "x" } });
    fireEvent.change(screen.getByLabelText("E-Mail"), { target: { value: "x@example.test" } });
    fireEvent.click(screen.getByRole("button", { name: "Teilen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Keine Person");
  });
});

describe("CrossTenantPane", () => {
  it("lists for a guest what is shared with them and opens it", async () => {
    mocks.guestShares.mockResolvedValue([
      {
        id: 1,
        resource_id: "akte-1",
        resource_type: "folder",
        label: "Bauantrag 12",
        role: "Lesen",
        guest_group: null,
        created_at: "2026-12-04T09:00:00Z",
      },
      {
        id: 2,
        resource_id: "vorgang-7",
        resource_type: "case",
        label: null,
        role: "Bearbeiten",
        guest_group: "/t3/Bauamt",
        created_at: "2026-12-04T09:00:00Z",
      },
    ]);
    const onOpenFolder = vi.fn();
    const onOpenCase = vi.fn();
    const { container } = render(
      <I18nProvider>
        <CrossTenantPane
          token="token-123"
          guest
          onOpenFolder={onOpenFolder}
          onOpenCase={onOpenCase}
        />
      </I18nProvider>
    );
    expect(await screen.findByText("Bauantrag 12")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Für Sie freigegeben" })).toBeInTheDocument();
    expect(screen.getByText(/über Gruppe Bauamt/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Bauantrag 12/ }));
    fireEvent.click(screen.getByRole("button", { name: /Vorgang ohne Namen/ }));
    expect(onOpenFolder).toHaveBeenCalledWith("akte-1");
    expect(onOpenCase).toHaveBeenCalledWith("vorgang-7");
    expect(mocks.received).not.toHaveBeenCalled();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("shows a person of this tenant what other tenants share („Geteilt aus …“)", async () => {
    mocks.received.mockResolvedValue([
      {
        id: 3,
        from_tenant: "t2",
        from_tenant_name: "Kreis Nord",
        resource_id: "akte-9",
        resource_type: "folder",
        label: "Gutachten",
        role: "Lesen",
        via_group: null,
        shared_at: "2026-12-04T09:00:00Z",
        url: "http://nord/?folder=akte-9",
      },
    ]);
    const { container } = render(
      <I18nProvider>
        <CrossTenantPane
          token="token-123"
          guest={false}
          onOpenFolder={vi.fn()}
          onOpenCase={vi.fn()}
        />
      </I18nProvider>
    );
    expect(await screen.findByText("Gutachten")).toBeInTheDocument();
    expect(screen.getByText(/Geteilt aus Kreis Nord/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "In Kreis Nord öffnen" })).toHaveAttribute(
      "href",
      "http://nord/?folder=akte-9"
    );
    expect(await axe(container)).toHaveNoViolations();
  });
});
