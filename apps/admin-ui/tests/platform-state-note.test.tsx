import { render, screen } from "@testing-library/react";
import { axe } from "jest-axe";
import { describe, expect, it } from "vitest";
import { PlatformStateNote } from "@/components/PlatformStateNote";
import { I18nProvider } from "@/i18n";

// P105-S44 (ADR 0288): on a shared Keycloak the platform applies a tenant's
// directory and SAML settings; the tenant's admin sees where they stand.

describe("PlatformStateNote", () => {
  it("says it waits for the platform", async () => {
    const { container } = render(
      <I18nProvider>
        <PlatformStateNote state="pending" />
      </I18nProvider>
    );
    expect(screen.getByRole("status")).toHaveTextContent("Wartet auf die Plattform");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("names the platform's error", () => {
    render(
      <I18nProvider>
        <PlatformStateNote state="failed" error="Keycloak: LDAP nicht erreichbar" />
      </I18nProvider>
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "Die Plattform konnte es nicht anwenden: Keycloak: LDAP nicht erreichbar"
    );
  });

  it("speaks English too", () => {
    render(
      <I18nProvider locale="en">
        <PlatformStateNote state="delete" />
      </I18nProvider>
    );
    expect(screen.getByRole("status")).toHaveTextContent("Removed once the platform applies it");
  });
});
