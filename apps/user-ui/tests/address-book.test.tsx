import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { KontaktePane } from "@/components/KontaktePane";
import { I18nProvider } from "@/i18n";

const searchContactsMock = vi.fn();
const createContactMock = vi.fn();
const updateContactMock = vi.fn();
const previewVCardMock = vi.fn();
const importVCardMock = vi.fn();
let permissionsForTest: string[] = [];

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    searchContacts: (...args: unknown[]) => searchContactsMock(...args),
    createContact: (...args: unknown[]) => createContactMock(...args),
    updateContact: (...args: unknown[]) => updateContactMock(...args),
    previewVCard: (...args: unknown[]) => previewVCardMock(...args),
    importVCard: (...args: unknown[]) => importVCardMock(...args),
    getDirectoryFederationStatus: () => Promise.resolve({ enabled: false }),
  };
});

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return { ...actual, useAuth: () => ({ permissions: permissionsForTest }) };
});

const ANNA = {
  id: "c1",
  kind: "person",
  display_name: "Anna Mustermann",
  salutation: "Frau",
  title: "Dr.",
  given_name: "Anna",
  family_name: "Mustermann",
  organisation_name: "Bauamt Musterstadt",
  organisation_id: null,
  department: "",
  function: "Sachbearbeiterin",
  addresses: [
    {
      kind: "work",
      street: "Hauptstraße",
      house_number: "1",
      postal_code: "12345",
      city: "Musterstadt",
      district: "",
      post_box: "",
      country: "",
      addition: "",
    },
  ],
  channels: [{ kind: "email", value: "anna@example.org", label: "" }],
  note: "",
  external_id: null,
  active: true,
  merged_into_id: null,
  anonymized_at: null,
  created_at: "2026-12-01T00:00:00Z",
  created_by: "alice",
  updated_at: "2026-12-01T00:00:00Z",
  updated_by: "alice",
};

function renderPane() {
  return render(
    <I18nProvider>
      <KontaktePane token="token-123" />
    </I18nProvider>
  );
}

describe("AddressBook", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    permissionsForTest = [];
    searchContactsMock.mockResolvedValue({ items: [ANNA], total: 1 });
  });

  it("opens on the address book tab, lists contacts and shows a detail", async () => {
    const user = userEvent.setup();
    const { container } = renderPane();
    expect(screen.getByRole("tab", { name: "Adressbuch" })).toHaveAttribute(
      "aria-selected",
      "true"
    );
    await user.click(await screen.findByRole("button", { name: /Anna Mustermann/ }));
    const detail = screen.getByRole("article", { name: "Kontakt Anna Mustermann" });
    expect(detail).toHaveTextContent("Hauptstraße 1, 12345 Musterstadt");
    expect(detail).toHaveTextContent("anna@example.org");
    // Without contacts.write: read and export only.
    expect(screen.queryByRole("button", { name: "Neuer Kontakt" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("searches as you type", async () => {
    const user = userEvent.setup();
    renderPane();
    await screen.findByRole("button", { name: /Anna Mustermann/ });
    await user.type(screen.getByLabelText("Adressbuch durchsuchen"), "Bauamt");
    await waitFor(() =>
      expect(searchContactsMock).toHaveBeenLastCalledWith("token-123", "Bauamt", { limit: 50 })
    );
  });

  it("creates a contact with contacts.write", async () => {
    permissionsForTest = ["contacts.write"];
    createContactMock.mockResolvedValue({ ...ANNA, id: "c2", display_name: "Bernd Beispiel" });
    const user = userEvent.setup();
    const { container } = renderPane();
    await user.click(await screen.findByRole("button", { name: "Neuer Kontakt" }));
    await user.type(screen.getByLabelText("Vorname"), "Bernd");
    await user.type(screen.getByLabelText("Nachname"), "Beispiel");
    await user.click(screen.getByRole("button", { name: "Erreichbarkeit hinzufügen" }));
    await user.type(screen.getByLabelText("Adresse oder Nummer"), "bernd@example.org");
    expect(await axe(container)).toHaveNoViolations();
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(createContactMock).toHaveBeenCalled());
    const [, payload] = createContactMock.mock.calls[0];
    expect(payload).toMatchObject({
      kind: "person",
      given_name: "Bernd",
      family_name: "Beispiel",
      channels: [{ kind: "email", value: "bernd@example.org", label: "" }],
      addresses: [],
    });
    expect(await screen.findByRole("article", { name: "Kontakt Bernd Beispiel" })).toBeVisible();
  });

  it("edits a contact without sending its kind", async () => {
    permissionsForTest = ["contacts.write"];
    updateContactMock.mockResolvedValue({ ...ANNA, function: "Leitung" });
    const user = userEvent.setup();
    renderPane();
    await user.click(await screen.findByRole("button", { name: /Anna Mustermann/ }));
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    const field = screen.getByLabelText("Funktion");
    await user.clear(field);
    await user.type(field, "Leitung");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(updateContactMock).toHaveBeenCalled());
    const [, id, patch] = updateContactMock.mock.calls[0];
    expect(id).toBe("c1");
    expect(patch).not.toHaveProperty("kind");
    expect(patch.function).toBe("Leitung");
  });

  it("previews and imports a vCard file", async () => {
    permissionsForTest = ["contacts.write"];
    previewVCardMock.mockResolvedValue([
      {
        number: 1,
        contact: { ...ANNA, given_name: "Anna", family_name: "Mustermann" },
        error: null,
        duplicates: [{ id: "c1", display_name: "Anna Mustermann", kind: "person" }],
      },
      { number: 2, contact: null, error: "FN fehlt", duplicates: [] },
    ]);
    importVCardMock.mockResolvedValue({ created: 0, skipped: 1, errors: [], ids: [] });
    const user = userEvent.setup();
    renderPane();
    await user.click(await screen.findByRole("button", { name: "vCard importieren" }));
    const file = new File(["BEGIN:VCARD\nEND:VCARD\n"], "k.vcf", { type: "text/vcard" });
    await user.upload(screen.getByLabelText("vCard-Datei (.vcf)"), file);
    const preview = await screen.findByRole("list", { name: "Vorschau des Imports" });
    expect(preview).toHaveTextContent("schon vorhanden als Anna Mustermann");
    expect(preview).toHaveTextContent("Karte 2: FN fehlt");
    await user.click(screen.getByRole("button", { name: "1 Karten importieren" }));
    expect(await screen.findByRole("status")).toHaveTextContent(
      "0 angelegt, 1 als Dublette übersprungen."
    );
    expect(importVCardMock).toHaveBeenCalledWith("token-123", file, "skip");
  });

  it("switches to the staff directory tab", async () => {
    const user = userEvent.setup();
    renderPane();
    await user.click(screen.getByRole("tab", { name: "Mitarbeitende" }));
    expect(screen.getByLabelText("Suche")).toBeInTheDocument();
  });
});
