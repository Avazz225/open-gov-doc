import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AccessibilitySettings } from "@/components/AccessibilitySettings";
import { I18nProvider } from "@/i18n";

// P105-S25 (ADR 0286): the operator's part of the accessibility statement.

const mocks = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));

vi.mock("@/lib/api", () => ({
  getAccessibilityConfig: (...args: unknown[]) => mocks.get(...args),
  putAccessibilityConfig: (...args: unknown[]) => mocks.put(...args),
  ApiError: class ApiError extends Error {},
}));

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return {
    ...actual,
    useAuth: () => ({ accessToken: "token-123", permissions: ["admin.object_config"] }),
  };
});

beforeEach(() => {
  mocks.get.mockReset();
  mocks.put.mockReset();
  mocks.get.mockResolvedValue({
    publisher: "Stadt Musterstadt",
    contact_email: null,
    contact_url: null,
    conciliation_body: null,
    conciliation_url: null,
    reviewed_on: null,
  });
});

describe("AccessibilitySettings", () => {
  it("needs a contact, then saves the operator's part", async () => {
    const { container } = render(
      <I18nProvider>
        <AccessibilitySettings />
      </I18nProvider>
    );
    expect(await screen.findByLabelText("Veröffentlichende Stelle")).toHaveValue(
      "Stadt Musterstadt"
    );
    expect(
      await axe(container, { rules: { "color-contrast": { enabled: false } } })
    ).toHaveNoViolations();

    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("E-Mail oder Kontaktformular");
    expect(mocks.put).not.toHaveBeenCalled();

    mocks.put.mockImplementation((_token: string, config: unknown) => Promise.resolve(config));
    fireEvent.change(screen.getByLabelText(/E-Mail für Rückmeldungen/), {
      target: { value: "barrierefreiheit@musterstadt.example" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() =>
      expect(mocks.put).toHaveBeenCalledWith(
        "token-123",
        expect.objectContaining({ contact_email: "barrierefreiheit@musterstadt.example" })
      )
    );
    expect(await screen.findByText("Gespeichert.")).toHaveAttribute("role", "status");
    expect(screen.getByRole("link", { name: "Erklärung ansehen" }).getAttribute("href")).toMatch(
      /^\/barrierefreiheit\/?$/
    );
  });
});
