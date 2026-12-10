import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ContactField, clearContactNameCache, type ContactValue } from "@/components/ContactField";
import { ParticipantsSection } from "@/components/ParticipantsSection";
import { I18nProvider } from "@/i18n";

const getContactMock = vi.fn();
const searchContactsMock = vi.fn();
const listContactLinksMock = vi.fn();
const createContactLinkMock = vi.fn();
const deleteContactLinkMock = vi.fn();

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    getContact: (...args: unknown[]) => getContactMock(...args),
    searchContacts: (...args: unknown[]) => searchContactsMock(...args),
    listContactLinks: (...args: unknown[]) => listContactLinksMock(...args),
    createContactLink: (...args: unknown[]) => createContactLinkMock(...args),
    deleteContactLink: (...args: unknown[]) => deleteContactLinkMock(...args),
  };
});

const BERND = { id: "c2", display_name: "Bernd Beispiel", kind: "person", organisation_name: "" };

function Harness({ multiple, initial }: { multiple?: boolean; initial?: ContactValue }) {
  const [value, setValue] = useState<ContactValue | undefined>(initial);
  return (
    <I18nProvider>
      <ContactField
        token="token-1"
        attribute={{ name: "Antragsteller", type: "contact", multiple }}
        label="Antragsteller"
        value={value}
        onChange={setValue}
        fieldInput=""
      />
      <output data-testid="value">{JSON.stringify(value ?? null)}</output>
    </I18nProvider>
  );
}

describe("ContactField", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    clearContactNameCache();
    searchContactsMock.mockResolvedValue({ items: [BERND], total: 1 });
  });

  it("shows the held contact by name, marked when inactive, and removes it", async () => {
    getContactMock.mockResolvedValue({ id: "c1", display_name: "Anna Mustermann", active: false });
    const user = userEvent.setup();
    const { container } = render(<Harness initial="c1" />);
    expect(await screen.findByText("Anna Mustermann (deaktiviert)")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    await user.click(screen.getByRole("button", { name: "Anna Mustermann entfernen" }));
    expect(screen.getByTestId("value")).toHaveTextContent('""');
  });

  it("picks a contact by search for a single value", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.type(screen.getByLabelText("Kontakt wählen"), "Bernd");
    await user.click(await screen.findByRole("button", { name: "Bernd Beispiel" }));
    expect(screen.getByTestId("value")).toHaveTextContent('"c2"');
    expect(screen.getByText("Bernd Beispiel")).toBeInTheDocument();
    // A single value hides the picker once chosen.
    expect(screen.queryByLabelText("Kontakt wählen")).not.toBeInTheDocument();
    expect(getContactMock).not.toHaveBeenCalled();
  });

  it("adds to a list with multiple and leaves out contacts already held", async () => {
    getContactMock.mockResolvedValue({ id: "c1", display_name: "Anna Mustermann", active: true });
    searchContactsMock.mockResolvedValue({
      items: [{ ...BERND, id: "c1", display_name: "Anna Mustermann" }, BERND],
      total: 2,
    });
    const user = userEvent.setup();
    render(<Harness multiple initial={["c1"]} />);
    await user.type(screen.getByLabelText("Kontakt hinzufügen"), "Be");
    const results = await screen.findByRole("list", { name: "Gefundene Kontakte" });
    expect(results).not.toHaveTextContent("Anna Mustermann");
    await user.click(screen.getByRole("button", { name: "Bernd Beispiel" }));
    expect(screen.getByTestId("value")).toHaveTextContent('["c1","c2"]');
  });
});

describe("ParticipantsSection", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    searchContactsMock.mockResolvedValue({ items: [BERND], total: 1 });
    listContactLinksMock.mockResolvedValue([
      {
        id: "l1",
        contact: { id: "c1", display_name: "Anna Mustermann", kind: "person" },
        target_kind: "document",
        target_id: "d1",
        role: "sender",
        role_label: "",
        created_at: "",
        created_by: "alice",
      },
    ]);
  });

  function renderSection() {
    return render(
      <I18nProvider>
        <ParticipantsSection token="token-1" targetKind="document" targetId="d1" />
      </I18nProvider>
    );
  }

  it("lists the links and adds a participant with a free label", async () => {
    createContactLinkMock.mockImplementation((_token, link) =>
      Promise.resolve({
        id: "l2",
        contact: { id: "c2", display_name: "Bernd Beispiel", kind: "person" },
        target_kind: "document",
        target_id: "d1",
        role: link.role,
        role_label: link.role_label,
        created_at: "",
        created_by: "alice",
      })
    );
    const user = userEvent.setup();
    const { container } = renderSection();
    expect(await screen.findByText("Anna Mustermann", { exact: false })).toHaveTextContent(
      "Absender · Anna Mustermann"
    );
    expect(listContactLinksMock).toHaveBeenCalledWith("token-1", "document", "d1");
    await user.type(screen.getByLabelText("Kontakt hinzufügen"), "Bernd");
    await user.click(await screen.findByRole("button", { name: "Bernd Beispiel" }));
    await user.selectOptions(screen.getByLabelText("Rolle"), "participant");
    await user.type(screen.getByLabelText("Bezeichnung (optional)"), "Gutachter");
    expect(await axe(container)).toHaveNoViolations();
    await user.click(screen.getByRole("button", { name: "Verknüpfen" }));
    await waitFor(() =>
      expect(createContactLinkMock).toHaveBeenCalledWith("token-1", {
        contact_id: "c2",
        target_kind: "document",
        target_id: "d1",
        role: "participant",
        role_label: "Gutachter",
      })
    );
    expect(await screen.findByText(/Beteiligter: Gutachter/)).toBeInTheDocument();
  });

  it("removes a link and shows a refusal", async () => {
    deleteContactLinkMock.mockRejectedValueOnce(
      new (await import("@/lib/api")).ApiError(403, "Keine Berechtigung")
    );
    const user = userEvent.setup();
    renderSection();
    const remove = await screen.findByRole("button", {
      name: "Anna Mustermann als Beteiligte entfernen",
    });
    await user.click(remove);
    expect(await screen.findByRole("alert")).toHaveTextContent("Keine Berechtigung");
    deleteContactLinkMock.mockResolvedValueOnce(undefined);
    await user.click(remove);
    await waitFor(() => expect(screen.queryByText(/Anna Mustermann/)).not.toBeInTheDocument());
  });
});
