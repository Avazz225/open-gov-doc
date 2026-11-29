import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { FormLetterTemplates } from "@/components/FormLetterTemplates";
import { I18nProvider } from "@/i18n";

const listTemplatesMock = vi.fn();
const listCandidatesMock = vi.fn();
const listObjectTypesMock = vi.fn();
const saveMock = vi.fn();
const deleteMock = vi.fn();
const fieldsMock = vi.fn();

vi.mock("@/lib/api", () => ({
  listFormLetterTemplates: (...a: unknown[]) => listTemplatesMock(...a),
  listFormLetterCandidates: (...a: unknown[]) => listCandidatesMock(...a),
  listObjectTypes: (...a: unknown[]) => listObjectTypesMock(...a),
  saveFormLetterTemplate: (...a: unknown[]) => saveMock(...a),
  deleteFormLetterTemplate: (...a: unknown[]) => deleteMock(...a),
  getFormLetterTemplateFields: (...a: unknown[]) => fieldsMock(...a),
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
      permissions: ["form_letter.manage"],
      accessToken: "token-1",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

const TEMPLATE = {
  id: "t1",
  name: "Eingangsbestätigung",
  description: "für Bauanträge",
  template_document_id: "d1",
  template_title: "Vorlage Eingang",
  scopes: ["document", "case"],
  title_pattern: "Eingang {{ Name }}",
  output_default: "pdf",
  result_object_type_id: null,
  active: true,
  created_by: "u1",
  created_at: "2026-11-29T10:00:00Z",
  updated_at: "2026-11-29T10:00:00Z",
};

function renderPage() {
  return render(
    <I18nProvider>
      <FormLetterTemplates />
    </I18nProvider>
  );
}

describe("FormLetterTemplates (P102-S6, ADR 0277)", () => {
  beforeEach(() => {
    for (const m of [
      listTemplatesMock,
      listCandidatesMock,
      listObjectTypesMock,
      saveMock,
      deleteMock,
      fieldsMock,
    ]) {
      m.mockReset();
    }
    listTemplatesMock.mockResolvedValue([
      TEMPLATE,
      { ...TEMPLATE, id: "t2", name: "Kaputt", template_title: "Vorlage K", active: false },
    ]);
    listCandidatesMock.mockResolvedValue([
      {
        id: "d1",
        title: "Vorlage Eingang",
        filename: "eingang.docx",
        folder_id: "f",
        folder_name: "Vorlagen",
      },
      {
        id: "d9",
        title: "Vorlage Mahnung",
        filename: "mahnung.odt",
        folder_id: "f",
        folder_name: "Vorlagen",
      },
    ]);
    listObjectTypesMock.mockResolvedValue([
      { id: 5, name: "Ausgangsschreiben", applies_to: "document" },
      { id: 6, name: "Akte", applies_to: "folder" },
    ]);
    fieldsMock.mockImplementation(async (_t, id) =>
      id === "t1"
        ? { fields: ["Name", "heute"], error: null }
        : { fields: [], error: "Ein Platzhalter ist nicht geschlossen: „{{ Name“" }
    );
    saveMock.mockImplementation(async (_t, payload) => ({ ...TEMPLATE, ...payload, id: "t3" }));
  });

  it("lists templates with the fields they read and a broken one's reason", async () => {
    const { container } = renderPage();
    const row = (await screen.findByText("Eingangsbestätigung")).closest("tr")!;
    expect(within(row).getByText("Dokument, Vorgang")).toBeInTheDocument();
    expect(await within(row).findByText("Name")).toBeInTheDocument();
    const broken = screen.getByText("Kaputt").closest("tr")!;
    expect(await within(broken).findByRole("alert")).toHaveTextContent("nicht geschlossen");
    expect(within(broken).getByText("inaktiv")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("registers a template from the template folder with its uses", async () => {
    renderPage();
    await screen.findByText("Eingangsbestätigung");
    const form = screen.getByRole("form", { name: "Vorlage registrieren" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "Mahnung" } });
    fireEvent.change(within(form).getByLabelText("Vorlagendokument"), { target: { value: "d9" } });
    fireEvent.change(within(form).getByLabelText("Titel der Briefe"), {
      target: { value: "Mahnung {{ Name }}" },
    });
    fireEvent.change(within(form).getByLabelText("Objekttyp der Briefe"), {
      target: { value: "5" },
    });
    fireEvent.click(within(form).getByLabelText("Ordner")); // off
    fireEvent.click(within(form).getByLabelText("Vorgang")); // on
    expect(within(form).getByLabelText("Objekttyp der Briefe")).not.toHaveTextContent("Akte");
    fireEvent.click(within(form).getByRole("button", { name: "Registrieren" }));

    await waitFor(() => expect(saveMock).toHaveBeenCalled());
    expect(saveMock).toHaveBeenCalledWith(
      "token-1",
      {
        name: "Mahnung",
        description: "",
        template_document_id: "d9",
        scopes: ["document", "case"],
        title_pattern: "Mahnung {{ Name }}",
        output_default: "pdf",
        result_object_type_id: 5,
        active: true,
      },
      undefined
    );
    expect(await screen.findByText("Vorlage „Mahnung“ gespeichert.")).toBeInTheDocument();
  });

  it("edits a template and refuses one without a use", async () => {
    renderPage();
    const row = (await screen.findByText("Eingangsbestätigung")).closest("tr")!;
    fireEvent.click(within(row).getByRole("button", { name: "Bearbeiten" }));
    const form = screen.getByRole("form", { name: "Vorlage bearbeiten" });
    expect((within(form).getByLabelText("Name") as HTMLInputElement).value).toBe(
      "Eingangsbestätigung"
    );
    fireEvent.click(within(form).getByLabelText("Dokument"));
    fireEvent.click(within(form).getByLabelText("Vorgang"));
    fireEvent.click(within(form).getByRole("button", { name: "Speichern" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent("mindestens einen");
    expect(saveMock).not.toHaveBeenCalled();
    fireEvent.click(within(form).getByLabelText("Ordner"));
    fireEvent.click(within(form).getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(saveMock).toHaveBeenCalled());
    expect(saveMock.mock.calls[0][2]).toBe("t1");
    expect(saveMock.mock.calls[0][1].scopes).toEqual(["folder"]);
  });
});
