import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MediumBadge, PaperSection } from "@/components/PaperSection";
import { UploadForm } from "@/components/UploadForm";
import { I18nProvider } from "@/i18n";
import type { DocumentSummary } from "@/lib/api";
import { clearValueListCache } from "@/lib/valueLists";

// Paper items in the user UI (P108-S6b, ADR 0292 Decision 3).

const api = vi.hoisted(() => ({
  getValueList: vi.fn(),
  setDocumentLocation: vi.fn(),
  lendDocument: vi.fn(),
  returnDocument: vi.fn(),
  createPaperDocument: vi.fn(),
  uploadDocument: vi.fn(),
  listObjectTypes: vi.fn(),
  getObjectTypeLayout: vi.fn(),
  getAllowedChildren: vi.fn(),
  getStorageQuotaForFolder: vi.fn(),
  getFolder: vi.fn(),
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, ...api };
});

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return { ...actual, useAuth: () => ({ accessToken: "token-1", permissions: [] }) };
});

const LOCATIONS = {
  name: "Standorte",
  description: "",
  entries: [
    { key: "R1", label: "Raum 1, Schrank 3", description: "", sort_order: 0, active: true },
    { key: "R2", label: "Raum 2", description: "", sort_order: 1, active: true },
    { key: "ALT", label: "Altes Archiv", description: "", sort_order: 2, active: false },
  ],
};

function paperDoc(overrides: Partial<DocumentSummary> = {}): DocumentSummary {
  return {
    id: "doc-paper",
    title: "Bauakte Hauptstraße 1",
    folder_id: "f1",
    object_type_id: null,
    attributes: {},
    current_version_number: 0,
    deleted_at: null,
    deleted_by: null,
    created_by: "alice",
    created_at: "2026-12-01T08:00:00Z",
    updated_at: "2026-12-01T08:00:00Z",
    retention_until: null,
    full_deletion: false,
    pending_deletion_reason: null,
    registered_at: "2026-12-01T08:00:00Z",
    classification_level: null,
    derivation_type: null,
    medium: "paper",
    location_key: "R1",
    lent_to: null,
    lent_at: null,
    lent_due: null,
    ...overrides,
  };
}

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  clearValueListCache();
  api.getValueList.mockResolvedValue(LOCATIONS);
  api.getStorageQuotaForFolder.mockResolvedValue(null);
  api.getObjectTypeLayout.mockResolvedValue({ rows: [] });
  api.getFolder.mockResolvedValue({ id: "f1", name: "Akte", object_type_id: null });
  api.listObjectTypes.mockResolvedValue([]);
  api.getAllowedChildren.mockResolvedValue({
    enforcement: "off",
    folder_types: [],
    document_types: [],
    untyped_folders: true,
    untyped_documents: true,
    children_from_template_only: false,
    default_child_folder_type: null,
    default_document_type: null,
  });
});

function renderSection(document: DocumentSummary, onChanged = vi.fn()) {
  return render(
    <I18nProvider>
      <PaperSection token="token-1" document={document} onChanged={onChanged} />
    </I18nProvider>
  );
}

describe("PaperSection", () => {
  it("shows nothing for an electronic document and loads no location list", () => {
    const { container } = renderSection(paperDoc({ medium: "electronic" }));
    expect(container).toBeEmptyDOMElement();
    expect(api.getValueList).not.toHaveBeenCalled();
  });

  it("moves the paper to another active location", async () => {
    const onChanged = vi.fn();
    api.setDocumentLocation.mockResolvedValue(paperDoc({ location_key: "R2" }));
    const { container } = renderSection(paperDoc(), onChanged);
    expect(await screen.findByText("Liegt in: Raum 1, Schrank 3")).toBeInTheDocument();
    const select = screen.getByLabelText("Standort");
    // The deactivated location isn't offered.
    expect(screen.queryByRole("option", { name: /Altes Archiv/ })).not.toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    fireEvent.change(select, { target: { value: "R2" } });
    fireEvent.click(screen.getByRole("button", { name: "Standort ändern" }));
    await waitFor(() =>
      expect(api.setDocumentLocation).toHaveBeenCalledWith("token-1", "doc-paper", "R2")
    );
    expect(onChanged).toHaveBeenCalledWith(expect.objectContaining({ location_key: "R2" }));
  });

  it("lends the paper until a date", async () => {
    const user = userEvent.setup();
    const onChanged = vi.fn();
    api.lendDocument.mockResolvedValue(paperDoc({ lent_to: "lena" }));
    renderSection(paperDoc(), onChanged);
    await user.type(screen.getByLabelText("Ausgeliehen an"), "lena");
    fireEvent.change(screen.getByLabelText("Rückgabe bis"), { target: { value: "2099-01-31" } });
    await user.click(screen.getByRole("button", { name: "Ausleihen" }));
    await waitFor(() =>
      expect(api.lendDocument).toHaveBeenCalledWith("token-1", "doc-paper", "lena", "2099-01-31")
    );
    expect(onChanged).toHaveBeenCalled();
  });

  it("marks an overdue lending and records the return", async () => {
    api.returnDocument.mockResolvedValue(paperDoc());
    const { container } = renderSection(
      paperDoc({
        medium: "hybrid",
        lent_to: "lena",
        lent_at: "2026-11-01T10:00:00Z",
        lent_due: "2026-11-15",
      })
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(/Überfällig: ausgeliehen an lena/);
    expect(screen.getByText(/das Papier liegt zusätzlich zum Scan vor/)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    fireEvent.click(screen.getByRole("button", { name: "Rückgabe erfassen" }));
    await waitFor(() => expect(api.returnDocument).toHaveBeenCalledWith("token-1", "doc-paper"));
  });

  it("shows the refusal of document-service", async () => {
    const { ApiError } = await import("@/lib/api");
    api.setDocumentLocation.mockRejectedValue(new ApiError(403, "Fehlende Berechtigung"));
    renderSection(paperDoc());
    await screen.findByText("Liegt in: Raum 1, Schrank 3");
    fireEvent.change(screen.getByLabelText("Standort"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Standort ändern" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Fehlende Berechtigung");
  });
});

describe("MediumBadge", () => {
  it("marks paper and hybrid, not electronic", () => {
    const { rerender, container } = render(
      <I18nProvider>
        <MediumBadge medium="paper" />
      </I18nProvider>
    );
    expect(screen.getByText("Papier")).toBeInTheDocument();
    rerender(
      <I18nProvider>
        <MediumBadge medium="electronic" />
      </I18nProvider>
    );
    expect(container).toBeEmptyDOMElement();
  });
});

describe("UploadForm - a paper item", () => {
  it("registers a paper item without a file, with its location", async () => {
    const user = userEvent.setup();
    const onUploaded = vi.fn();
    api.createPaperDocument.mockResolvedValue(paperDoc());
    render(
      <I18nProvider>
        <UploadForm token="token-1" folderId="f1" onUploaded={onUploaded} onClose={() => {}} />
      </I18nProvider>
    );
    await user.click(screen.getByLabelText("Papierstück ohne Datei erfassen"));
    expect(screen.queryByLabelText("Datei")).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Titel des Papierstücks"), "Bauakte (Papier)");
    await screen.findByRole("option", { name: "Raum 2" });
    fireEvent.change(screen.getByLabelText("Standort"), { target: { value: "R2" } });
    fireEvent.submit(screen.getByRole("form", { name: /hochladen|Upload/i }));
    await waitFor(() =>
      expect(api.createPaperDocument).toHaveBeenCalledWith(
        "token-1",
        expect.objectContaining({ title: "Bauakte (Papier)", folderId: "f1", locationKey: "R2" })
      )
    );
    expect(api.uploadDocument).not.toHaveBeenCalled();
    expect(onUploaded).toHaveBeenCalled();
  });
});
