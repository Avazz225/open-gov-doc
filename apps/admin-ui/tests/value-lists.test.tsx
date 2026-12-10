import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ValueLists } from "@/components/ValueLists";
import { I18nProvider } from "@/i18n";

const mocks = vi.hoisted(() => ({
  listValueLists: vi.fn(),
  getValueList: vi.fn(),
  createValueList: vi.fn(),
  putValueListEntry: vi.fn(),
  importValueList: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  ...mocks,
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
    }
  },
}));

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return {
    ...actual,
    useAuth: () => ({
      user: { sub: "u1", username: "admin", email: null, realm_roles: [] },
      permissions: ["admin.object_config"],
      accessToken: "token-1",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

const LIST = {
  name: "Gemarkungen",
  description: "Gemarkungen der Stadt",
  updated_at: "2026-12-10T08:00:00Z",
  updated_by: "admin",
  used_by: ["Bauantrag"],
  entries: [
    { key: "001", label: "Altstadt", description: "", sort_order: 0, active: true },
    { key: "002", label: "Neustadt", description: "", sort_order: 1, active: false },
  ],
};

function renderView() {
  return render(
    <I18nProvider>
      <ValueLists />
    </I18nProvider>
  );
}

beforeEach(() => {
  Object.values(mocks).forEach((mock) => mock.mockReset());
  mocks.listValueLists.mockResolvedValue([
    {
      name: "Gemarkungen",
      description: "",
      entries: 2,
      active_entries: 1,
      updated_at: LIST.updated_at,
      updated_by: "admin",
    },
  ]);
  mocks.getValueList.mockResolvedValue(LIST);
});

describe("ValueLists", () => {
  it("shows a list's entries, deactivates one and saves a label", async () => {
    const { container } = renderView();
    fireEvent.click(await screen.findByRole("button", { name: /Gemarkungen/ }));
    expect(await screen.findByText("Genutzt von: Bauantrag")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();

    mocks.putValueListEntry.mockResolvedValue(LIST.entries[0]);
    fireEvent.click(screen.getByRole("button", { name: "Deaktivieren" }));
    await waitFor(() =>
      expect(mocks.putValueListEntry).toHaveBeenCalledWith("token-1", "Gemarkungen", "001", {
        active: false,
      })
    );
    fireEvent.change(screen.getByLabelText("Bezeichnung von 001"), {
      target: { value: "Altstadt (Kern)" },
    });
    fireEvent.click(screen.getAllByRole("button", { name: "Speichern" })[0]);
    await waitFor(() =>
      expect(mocks.putValueListEntry).toHaveBeenCalledWith("token-1", "Gemarkungen", "001", {
        label: "Altstadt (Kern)",
      })
    );
  });

  it("creates a list and imports a CSV with its errors shown", async () => {
    mocks.createValueList.mockResolvedValue({ ...LIST, name: "Standorte", entries: [] });
    renderView();
    fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "Standorte" } });
    fireEvent.click(screen.getByRole("button", { name: "Anlegen" }));
    await screen.findByText("Werteliste „Standorte“ angelegt.");
    expect(mocks.createValueList).toHaveBeenCalledWith("token-1", {
      name: "Standorte",
      description: "",
    });

    mocks.importValueList.mockResolvedValue({
      created: 2,
      updated: 0,
      unchanged: 1,
      errors: ["Zeile 4: Ungültiger Schlüssel 'a/b'"],
    });
    const file = new File(["key;label\nR1;Raum 1\n"], "standorte.csv", { type: "text/csv" });
    fireEvent.change(screen.getByLabelText("Einträge aus CSV importieren"), {
      target: { files: [file] },
    });
    await screen.findByText("Import: 2 neu, 0 geändert, 1 unverändert.");
    expect(screen.getByRole("alert")).toHaveTextContent("Zeile 4");
    const sent = mocks.importValueList.mock.calls[0][2] as ArrayBuffer;
    expect(new TextDecoder().decode(sent)).toContain("R1;Raum 1");
  });
});
