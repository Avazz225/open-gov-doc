import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { FormLetterModal } from "@/components/FormLetterModal";
import { I18nProvider } from "@/i18n";

const listTemplatesMock = vi.fn();
const previewMock = vi.fn();
const createMock = vi.fn();
const jobMock = vi.fn();
const getFolderMock = vi.fn();
const childFoldersMock = vi.fn();
const teamspacesMock = vi.fn();

vi.mock("@/lib/api", () => ({
  listFormLetterTemplates: (...a: unknown[]) => listTemplatesMock(...a),
  previewFormLetter: (...a: unknown[]) => previewMock(...a),
  createFormLetters: (...a: unknown[]) => createMock(...a),
  getFormLetterJob: (...a: unknown[]) => jobMock(...a),
  getFolder: (...a: unknown[]) => getFolderMock(...a),
  listChildFolders: (...a: unknown[]) => childFoldersMock(...a),
  listTeamspaces: (...a: unknown[]) => teamspacesMock(...a),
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
      user: { sub: "u1", username: "anna", email: null, realm_roles: [] },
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
  description: "Bestätigt einen Antrag",
  template_title: "Vorlage",
  scopes: ["document", "folder", "case"],
  title_pattern: "",
  output_default: "pdf",
};

const job = (overrides = {}) => ({
  id: "j1",
  status: "completed",
  total: 1,
  done: 1,
  document_ids: ["new-1"],
  errors: [],
  target_folder_id: "f1",
  output: "pdf",
  ...overrides,
});

function renderModal(context: Record<string, unknown>, onDone = vi.fn()) {
  render(
    <I18nProvider>
      <FormLetterModal
        context={{ kind: "document", id: "d1", name: "Antrag Müller", folderId: "f1", ...context }}
        onClose={vi.fn()}
        onDone={onDone}
      />
    </I18nProvider>
  );
  return onDone;
}

describe("FormLetterModal (P102-S6, ADR 0277)", () => {
  beforeEach(() => {
    for (const m of [
      listTemplatesMock,
      previewMock,
      createMock,
      jobMock,
      getFolderMock,
      childFoldersMock,
      teamspacesMock,
    ]) {
      m.mockReset();
    }
    listTemplatesMock.mockResolvedValue([TEMPLATE]);
    getFolderMock.mockResolvedValue({ id: "f1", name: "Bauanträge" });
    teamspacesMock.mockResolvedValue([{ id: "ts1", name: "Bauamt" }]);
    childFoldersMock.mockResolvedValue([{ id: "f2", name: "Ausgang", deleted_at: null }]);
    previewMock.mockResolvedValue({ blob: new Blob(["png"]), count: 1, missing: [], pages: 1 });
    URL.createObjectURL = vi.fn(() => "blob:preview");
    URL.revokeObjectURL = vi.fn();
  });

  it("previews and creates a single letter beside its document", async () => {
    previewMock.mockResolvedValue({
      blob: new Blob(["png"]),
      count: 1,
      missing: ["Frist"],
      pages: 2,
    });
    createMock.mockResolvedValue(job());
    const onDone = renderModal({});
    const dialog = await screen.findByRole("dialog", { name: "Brief erstellen – Antrag Müller" });
    // The only template is chosen, the folder is the document's.
    expect(await within(dialog).findByText("Bestätigt einen Antrag")).toBeInTheDocument();
    expect(await within(dialog).findByText("Bauanträge")).toBeInTheDocument();
    expect(listTemplatesMock).toHaveBeenCalledWith("token-1", "document");

    fireEvent.click(within(dialog).getByRole("button", { name: "Vorschau" }));
    expect(await within(dialog).findByAltText("Vorschau des Briefs")).toHaveAttribute(
      "src",
      "blob:preview"
    );
    // A two-page letter: page through it.
    expect(within(dialog).getByText("Seite 1 von 2")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Nächste Seite" }));
    expect(await within(dialog).findByText("Seite 2 von 2")).toBeInTheDocument();
    expect(previewMock).toHaveBeenLastCalledWith("token-1", expect.anything(), 0, 2);
    expect(within(dialog).getByText("Ohne Wert: Frist")).toBeInTheDocument();
    expect(previewMock).toHaveBeenCalledWith(
      "token-1",
      {
        template_id: "t1",
        context: { kind: "document", id: "d1" },
        source: { kind: "single" },
        target_folder_id: "f1",
        output: "pdf",
      },
      0,
      1
    );

    fireEvent.click(within(dialog).getByRole("radio", { name: "DOCX (bearbeitbar)" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Brief erstellen" }));
    expect(await within(dialog).findByText("Der Brief liegt in „Bauanträge“.")).toBeInTheDocument();
    expect(createMock.mock.calls[0][1].output).toBe("docx");
    expect(onDone).toHaveBeenCalled();
  });

  it("pages through a CSV series and follows its progress", async () => {
    previewMock.mockImplementation(async (_t, _p, index) => ({
      blob: new Blob(["png"]),
      count: 3,
      pages: 1,
      missing: index === 1 ? ["Betrag"] : [],
    }));
    createMock.mockResolvedValue(job({ status: "pending", total: 3, done: 0, document_ids: [] }));
    jobMock.mockResolvedValue(
      job({
        total: 3,
        done: 3,
        document_ids: ["a", "b"],
        errors: [{ index: 2, title: "Klein", error: "Pflichtfeld 'Az' fehlt" }],
      })
    );
    renderModal({ kind: "folder", id: "f1", name: "Bauanträge" });
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText("Bestätigt einen Antrag");
    fireEvent.click(within(dialog).getByRole("radio", { name: "Je Zeile einer Liste (CSV)" }));
    const file = new File(["Name;Betrag\nMüller;10\nSchmidt;\nKlein;3"], "liste.csv", {
      type: "text/csv",
    });
    fireEvent.change(within(dialog).getByLabelText(/^Liste \(CSV, erste Zeile/), {
      target: { files: [file] },
    });
    await within(dialog).findByText("liste.csv");

    // The file is read asynchronously; the preview is ready once it is.
    const previewButton = within(dialog).getByRole("button", { name: "Vorschau" });
    await waitFor(() => expect(previewButton).toBeEnabled());
    fireEvent.click(previewButton);
    expect(await within(dialog).findByText("Brief 1 von 3")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Nächster Brief" }));
    expect(await within(dialog).findByText("Brief 2 von 3")).toBeInTheDocument();
    expect(within(dialog).getByText("Ohne Wert: Betrag")).toBeInTheDocument();
    expect(previewMock.mock.calls[1][1].source).toEqual({
      kind: "csv",
      csv: "Name;Betrag\nMüller;10\nSchmidt;\nKlein;3",
    });

    fireEvent.click(within(dialog).getByRole("button", { name: "3 Briefe erstellen" }));
    expect(await within(dialog).findByText("0 von 3 Briefen erstellt …")).toBeInTheDocument();
    expect(
      await within(dialog).findByText("2 Briefe liegen in „Bauanträge“.", {}, { timeout: 3000 })
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Klein: Pflichtfeld 'Az' fehlt")).toBeInTheDocument();
  });

  it("asks for a folder for a case, and offers no folder series there", async () => {
    createMock.mockResolvedValue(job({ target_folder_id: "f2" }));
    const { container } = render(
      <I18nProvider>
        <FormLetterModal
          context={{ kind: "case", id: "c1", name: "Bauantrag 12", folderId: null }}
          onClose={vi.fn()}
        />
      </I18nProvider>
    );
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText("Bestätigt einen Antrag");
    expect(within(dialog).queryByRole("radio", { name: "Je Dokument im Ordner" })).toBeNull();
    const create = within(dialog).getByRole("button", { name: "Brief erstellen" });
    expect(create).toBeDisabled();
    expect(within(dialog).getAllByText("Bitte einen Ablageordner wählen").length).toBeGreaterThan(
      0
    );

    fireEvent.click(await within(dialog).findByRole("button", { name: /Ausgang/ }));
    fireEvent.click(await within(dialog).findByRole("button", { name: "„Ausgang“ wählen" }));
    await waitFor(() => expect(create).toBeEnabled());
    fireEvent.click(create);
    await waitFor(() => expect(createMock).toHaveBeenCalled());
    expect(createMock.mock.calls[0][1]).toMatchObject({
      context: { kind: "case", id: "c1" },
      target_folder_id: "f2",
    });
    expect(await axe(container)).toHaveNoViolations();
  });
});
