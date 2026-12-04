import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { TenantJoinForm } from "@/components/TenantJoinForm";
import { I18nProvider } from "@/i18n";
import { ApiError } from "@/lib/api";

// P105-S47 (ADR 0288): admitting a person of another tenant.

const mocks = vi.hoisted(() => ({ mode: vi.fn(), join: vi.fn() }));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    getTenantMode: (...args: unknown[]) => mocks.mode(...args),
    joinUser: (...args: unknown[]) => mocks.join(...args),
  };
});

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return { ...actual, useAuth: () => ({ accessToken: "token-123" }) };
});

function show(onJoined = vi.fn()) {
  return render(
    <I18nProvider>
      <TenantJoinForm onJoined={onJoined} fieldInput="" primaryBtn="" />
    </I18nProvider>
  );
}

beforeEach(() => {
  mocks.mode.mockReset();
  mocks.join.mockReset();
});

describe("TenantJoinForm", () => {
  it("is absent outside a tenant", async () => {
    mocks.mode.mockResolvedValue({ tenant: null });
    const { container } = show();
    await waitFor(() => expect(mocks.mode).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("is absent in a tenant with a Keycloak of its own (P105-S50)", async () => {
    mocks.mode.mockResolvedValue({ tenant: "t4", shared_realm: false });
    const { container } = show();
    await waitFor(() => expect(mocks.mode).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("admits by username and email and reloads", async () => {
    mocks.mode.mockResolvedValue({ tenant: "t2" });
    mocks.join.mockResolvedValue({ id: "u3", username: "bert" });
    const onJoined = vi.fn();
    const { container } = show(onJoined);
    fireEvent.change(await screen.findByLabelText("Benutzername"), { target: { value: "bert" } });
    fireEvent.change(screen.getByLabelText("E-Mail"), { target: { value: "bert@example.test" } });
    expect(await axe(container)).toHaveNoViolations();
    fireEvent.click(screen.getByRole("button", { name: "Aufnehmen" }));
    await waitFor(() =>
      expect(mocks.join).toHaveBeenCalledWith("token-123", {
        username: "bert",
        email: "bert@example.test",
      })
    );
    expect(await screen.findByRole("status")).toHaveTextContent("bert gehört jetzt auch");
    expect(onJoined).toHaveBeenCalled();
  });

  it("shows the server's answer when nothing matches", async () => {
    mocks.mode.mockResolvedValue({ tenant: "t2" });
    mocks.join.mockRejectedValue(new ApiError(404, "Keine Person mit diesem Benutzernamen"));
    show();
    fireEvent.change(await screen.findByLabelText("Benutzername"), { target: { value: "x" } });
    fireEvent.change(screen.getByLabelText("E-Mail"), { target: { value: "x@example.test" } });
    fireEvent.click(screen.getByRole("button", { name: "Aufnehmen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Keine Person");
  });
});
