import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { PreviewPane } from "@/components/PreviewPane";
import { I18nProvider } from "@/i18n";
import type { DocumentSummary, DocumentVersion, RenditionSummary } from "@/lib/api";

// The preview's secondary actions sit under "Weitere Aktionen" (P92-S4).
async function chooseAction(
  user: { click: (element: Element) => Promise<void> },
  pane: HTMLElement,
  label: string
) {
  await user.click(within(pane).getByRole("button", { name: /Weitere Aktionen/ }));
  await user.click(
    within(pane).getByRole("menuitem", {
      // The whole label, optionally followed by " …" (a dialog opens) -
      // "Exportieren" must not match "Exportieren mit Anmerkungen".
      name: new RegExp(`^${label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}( …)?$`),
    })
  );
}
import { ApiError } from "@/lib/api";

const listDocumentVersionsMock = vi.fn();
const listRenditionsMock = vi.fn();
const downloadRenditionContentMock = vi.fn();
const downloadDocumentVersionMock = vi.fn();
const listOcrResultsMock = vi.fn();
const downloadOcrPageImageMock = vi.fn();
const exportDocumentMock = vi.fn();
const exportDocumentXdomeaMock = vi.fn();
const exportDocumentXjustizMock = vi.fn();
const getExportAccessibilityCheckMock = vi.fn();
const listAnnotationsMock = vi.fn();
const getVersionEinvoiceMock = vi.fn();
// Test-only, spied fresh onto the real `navigator.clipboard.writeText`
// each test (see beforeEach) - typed loosely since the exact spy generic
// isn't worth spelling out here.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
let clipboardWriteTextMock: any;

vi.mock("@/lib/api", () => ({
  listDocumentVersions: (...args: unknown[]) => listDocumentVersionsMock(...args),
  listRenditions: (...args: unknown[]) => listRenditionsMock(...args),
  downloadRenditionContent: (...args: unknown[]) => downloadRenditionContentMock(...args),
  downloadDocumentVersion: (...args: unknown[]) => downloadDocumentVersionMock(...args),
  exportDocument: (...args: unknown[]) => exportDocumentMock(...args),
  exportDocumentXdomea: (...args: unknown[]) => exportDocumentXdomeaMock(...args),
  exportDocumentXjustiz: (...args: unknown[]) => exportDocumentXjustizMock(...args),
  getExportAccessibilityCheck: (...args: unknown[]) => getExportAccessibilityCheckMock(...args),
  listAnnotations: (...args: unknown[]) => listAnnotationsMock(...args),
  getVersionEinvoice: (...args: unknown[]) => getVersionEinvoiceMock(...args),
  listOcrResults: (...args: unknown[]) => listOcrResultsMock(...args),
  downloadOcrPageImage: (...args: unknown[]) => downloadOcrPageImageMock(...args),
  officeLaunchInfo: vi.fn().mockReturnValue(null),
  createWebdavEditToken: vi.fn(),
  officeLaunchUrl: vi.fn(),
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
      user: { sub: "u1", username: "alice", email: null, realm_roles: [] },
      accessToken: "token-123",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

function renderPreview(document: DocumentSummary) {
  return render(
    <I18nProvider>
      <PreviewPane document={document} />
    </I18nProvider>
  );
}

// Automated a11y regression net (post-roadmap phase 33 session 3, ADR 0137) -
// `color-contrast` is disabled: jsdom has no real rendering/layout engine, so
// axe-core cannot reliably compute rendered colors/contrast ratios there
// (a well-documented jsdom limitation, not something specific to this
// project) - every OTHER rule (labels, ARIA usage, structure) still runs.
const AXE_OPTIONS = { rules: { "color-contrast": { enabled: false } } };

function makeDocument(overrides: Partial<DocumentSummary> = {}): DocumentSummary {
  return {
    id: "d1",
    title: "dokument",
    folder_id: "root",
    object_type_id: null,
    attributes: {},
    current_version_number: 1,
    deleted_at: null,
    deleted_by: null,
    created_by: "alice",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    retention_until: null,
    full_deletion: false,
    pending_deletion_reason: null,
    registered_at: "2026-01-01T00:00:00Z",
    classification_level: null,
    derivation_type: null,
    ...overrides,
  };
}

function makeVersion(overrides: Partial<DocumentVersion> = {}): DocumentVersion {
  return {
    version_number: 1,
    filename: "dokument",
    content_type: "application/pdf",
    size_bytes: 1,
    checksum_sha256: "x",
    is_conflict: false,
    based_on_version_number: null,
    comment: null,
    created_by: "alice",
    created_at: "2026-01-01T00:00:00Z",
    classification_level: null,
    ...overrides,
  };
}

function makeRendition(overrides: Partial<RenditionSummary> = {}): RenditionSummary {
  return {
    id: "rendition-1",
    document_id: "d1",
    version_number: 1,
    rendition_type: "pdf_archive",
    source_filename: "dokument",
    source_content_type: null,
    target_filename: "dokument_archiv.pdf",
    target_content_type: "application/pdf",
    size_bytes: 1,
    status: "ready",
    error_message: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

describe("PreviewPane - native Vorschau statt Ersatzdarstellung", () => {
  beforeEach(() => {
    listDocumentVersionsMock.mockReset();
    listRenditionsMock.mockReset();
    listRenditionsMock.mockResolvedValue([]);
    downloadRenditionContentMock.mockReset();
    downloadDocumentVersionMock.mockReset();
    exportDocumentMock.mockReset();
    exportDocumentXdomeaMock.mockReset();
    exportDocumentXjustizMock.mockReset();
    getExportAccessibilityCheckMock.mockReset();
    getExportAccessibilityCheckMock.mockResolvedValue({ is_pdf: true, is_tagged: true });
    listAnnotationsMock.mockReset();
    listAnnotationsMock.mockResolvedValue({ items: [], can_share: true, page_groups: {} });
    listOcrResultsMock.mockReset();
    listOcrResultsMock.mockResolvedValue([]);
    downloadOcrPageImageMock.mockReset();
    URL.createObjectURL = vi.fn(() => "blob:mock-url");
    URL.revokeObjectURL = vi.fn();
    // Authenticated direct links (post-roadmap phase 29, ADR 0109) - whether
    // jsdom already provides a real `navigator.clipboard` (a getter-only
    // accessor, so it must be spied on in place rather than replaced) or
    // not (`undefined`, needs a fresh own property) varies with test
    // isolation/run order, so both cases are handled explicitly.
    if (navigator.clipboard) {
      clipboardWriteTextMock = vi
        .spyOn(navigator.clipboard, "writeText")
        .mockResolvedValue(undefined);
    } else {
      clipboardWriteTextMock = vi.fn().mockResolvedValue(undefined);
      Object.defineProperty(navigator, "clipboard", {
        value: { writeText: clipboardWriteTextMock },
        configurable: true,
      });
    }
  });

  it("rendert text/html gesandboxt statt im Plain-Text-Zweig", async () => {
    const doc = makeDocument({ title: "seite.html" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "text/html" })]);
    downloadDocumentVersionMock.mockResolvedValue(
      new Blob(["<script>alert(1)</script><p>Hallo</p>"], { type: "text/html" })
    );

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: seite.html");
    const iframe = await within(previewPane).findByTitle("seite.html");
    expect(iframe.tagName).toBe("IFRAME");
    expect(iframe).toHaveAttribute("sandbox", "");
    expect(iframe).toHaveAttribute("srcdoc", "<script>alert(1)</script><p>Hallo</p>");
    expect(previewPane.querySelector("pre.preview-text")).not.toBeInTheDocument();
    expect(listRenditionsMock).not.toHaveBeenCalled();
  });

  it("zeigt ein natives PDF-Embed über die Rohbytes, wenn kein OCR-Ergebnis existiert (bisher: keine Vorschau)", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    const embed = await within(previewPane).findByTitle("vertrag.pdf");
    expect(embed.tagName).toBe("EMBED");
    expect(embed).toHaveAttribute("type", "application/pdf");
    expect(embed).toHaveAttribute("src", "blob:mock-url");
    expect(downloadDocumentVersionMock).toHaveBeenCalledWith("token-123", "d1", 1);
  });

  it("warnt vor dem Export bei einem PDF ohne Dokumentstruktur (14.2, P31-S8)", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
    getExportAccessibilityCheckMock.mockResolvedValue({ is_pdf: true, is_tagged: false });

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    await within(previewPane).findByTitle("vertrag.pdf");

    expect(
      await within(previewPane).findByText(/enthält keine Dokumentstruktur/)
    ).toBeInTheDocument();
  });

  it("warnt vor dem Export mit anderem Text, wenn die Quelle gar kein PDF ist (14.2, P31-S8)", async () => {
    const doc = makeDocument({ title: "notiz.txt" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "text/plain" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["Hallo"], { type: "text/plain" }));
    getExportAccessibilityCheckMock.mockResolvedValue({ is_pdf: false, is_tagged: false });

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: notiz.txt");
    await screen.findByText("Hallo");

    expect(
      await within(previewPane).findByText(/Kein PDF als Ursprungsformat/)
    ).toBeInTheDocument();
  });

  it("zeigt keine Barrierefreiheits-Warnung für ein bereits getaggtes PDF (14.2, P31-S8)", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
    getExportAccessibilityCheckMock.mockResolvedValue({ is_pdf: true, is_tagged: true });

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    await within(previewPane).findByTitle("vertrag.pdf");

    expect(within(previewPane).queryByText(/nicht barrierefrei/)).not.toBeInTheDocument();
  });

  it("nennt fehlende PDF/UA-Merkmale eines getaggten PDFs (P89-S3, ADR 0236)", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
    getExportAccessibilityCheckMock.mockResolvedValue({
      is_pdf: true,
      is_tagged: true,
      issues: ["no_lang", "figure_without_alt", "future_rule"],
    });

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    const hint = await within(previewPane).findByText(/ist getaggt, ihm fehlt aber/);
    const status = hint.closest("[role=status]") as HTMLElement;
    expect(within(status).getByText("keine Dokumentsprache angegeben")).toBeInTheDocument();
    expect(within(status).getByText("Abbildungen ohne Alternativtext")).toBeInTheDocument();
    expect(within(status).getByText("future_rule")).toBeInTheDocument();
    expect(within(previewPane).queryByText(/enthält keine Dokumentstruktur/)).not.toBeInTheDocument();
  });

  it("zeigt bei einem später erneut geöffneten PDF weiterhin das native Embed, selbst wenn inzwischen eine substitute_text-Rendition existiert", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
    // rendering-service erzeugt als Nebeneffekt der OCR-Textextraktion
    // (rendering_service/pipeline.py, process_ocr_text) eine substitute_text-
    // Rendition auch für PDFs mit echtem Textlayer - beim zweiten Öffnen ist
    // sie typischerweise schon fertig, beim ersten Öffnen direkt nach dem
    // Upload meist noch nicht (siehe Bugreport).
    listRenditionsMock.mockResolvedValue([
      makeRendition({ id: "substitute-1", rendition_type: "substitute_text" }),
    ]);

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    const embed = await within(previewPane).findByTitle("vertrag.pdf");
    expect(embed.tagName).toBe("EMBED");
    expect(previewPane.querySelector("pre.preview-text")).not.toBeInTheDocument();
  });

  it("zeigt das OCR-Seitenbild mit Wort-Overlay nur noch als Fallback für echte Scans (engine tesseract)", async () => {
    const doc = makeDocument({ title: "scan.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    listOcrResultsMock.mockResolvedValue([
      {
        id: "ocr-1",
        document_id: "d1",
        version_number: 1,
        status: "ready",
        engine: "tesseract",
        average_confidence: 92.0,
        full_text: "Hallo",
        pages: [{ page_number: 1, width: 200, height: 100, words: [] }],
        error_message: null,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      },
    ]);
    downloadOcrPageImageMock.mockResolvedValue(new Blob(["fake-png"], { type: "image/png" }));

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: scan.pdf");
    await within(previewPane).findByRole("img");
    expect(previewPane.querySelector("embed")).not.toBeInTheDocument();
    expect(downloadDocumentVersionMock).not.toHaveBeenCalled();
  });

  it("zeigt für ein PDF mit bereits eingebettetem Textlayer (engine native_text_layer) die native Ansicht statt des Overlays", async () => {
    const doc = makeDocument({ title: "textlayer.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    listOcrResultsMock.mockResolvedValue([
      {
        id: "ocr-2",
        document_id: "d1",
        version_number: 1,
        status: "ready",
        engine: "native_text_layer",
        average_confidence: 100.0,
        full_text: "Hallo",
        pages: [{ page_number: 1, width: 200, height: 100, words: [] }],
        error_message: null,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      },
    ]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: textlayer.pdf");
    const embed = await within(previewPane).findByTitle("textlayer.pdf");
    expect(embed.tagName).toBe("EMBED");
    expect(downloadOcrPageImageMock).not.toHaveBeenCalled();
  });

  it("zeigt für ein Bilddokument mit OCR-Ergebnis zusätzlich einen separaten Textextrakt, ohne das Overlay zu verändern", async () => {
    const doc = makeDocument({ title: "foto.jpg" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "image/jpeg" })]);
    listOcrResultsMock.mockResolvedValue([
      {
        id: "ocr-3",
        document_id: "d1",
        version_number: 1,
        status: "ready",
        engine: "tesseract",
        average_confidence: 91.0,
        full_text: "Erkannter Bildtext",
        pages: [{ page_number: 1, width: 300, height: 200, words: [] }],
        error_message: null,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      },
    ]);
    downloadOcrPageImageMock.mockResolvedValue(new Blob(["fake-png"], { type: "image/png" }));

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: foto.jpg");
    await within(previewPane).findByRole("img");
    expect(within(previewPane).getByText("Erkannter Text (OCR)")).toBeInTheDocument();
    expect(within(previewPane).getByText("Erkannter Bildtext")).toBeInTheDocument();
    expect(downloadDocumentVersionMock).not.toHaveBeenCalled();
  });

  it("zeigt ein Bilddokument in voller Auflösung über die Rohbytes, nicht über eine Thumbnail-Rendition", async () => {
    const doc = makeDocument({ title: "foto.jpg" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "image/jpeg" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["fake-jpeg"], { type: "image/jpeg" }));

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: foto.jpg");
    const image = await within(previewPane).findByRole("img");
    expect(image).toHaveAttribute("src", "blob:mock-url");
    expect(downloadDocumentVersionMock).toHaveBeenCalledWith("token-123", "d1", 1);
    expect(downloadRenditionContentMock).not.toHaveBeenCalled();
  });

  it("zeigt für ein DOCX mit fertiger pdf_archive-Rendition die formatierte PDF-Ansicht statt der Text-Extraktion", async () => {
    const doc = makeDocument({ title: "vertrag.docx" });
    listDocumentVersionsMock.mockResolvedValue([
      makeVersion({
        content_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      }),
    ]);
    listRenditionsMock.mockResolvedValue([
      makeRendition({ id: "pdf-archive-1", rendition_type: "pdf_archive" }),
      makeRendition({
        id: "substitute-1",
        rendition_type: "substitute_text",
        target_content_type: "text/plain; charset=utf-8",
      }),
    ]);
    downloadRenditionContentMock.mockResolvedValue(
      new Blob(["%PDF-1.4"], { type: "application/pdf" })
    );

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.docx");
    const embed = await within(previewPane).findByTitle("vertrag.docx");
    expect(embed.tagName).toBe("EMBED");
    expect(downloadRenditionContentMock).toHaveBeenCalledWith("token-123", "pdf-archive-1");
    expect(previewPane.querySelector("pre.preview-text")).not.toBeInTheDocument();
  });

  it("zeigt eine XRechnung (XML) als lesbare PDF-Ansicht statt als Roh-XML (P103-S2)", async () => {
    const doc = makeDocument({ title: "rechnung.xml" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "text/xml" })]);
    getVersionEinvoiceMock.mockResolvedValue({ format_name: "XRechnung 3.0 (UBL)" });
    listRenditionsMock.mockResolvedValue([
      makeRendition({ id: "pdf-archive-1", rendition_type: "pdf_archive" }),
    ]);
    downloadRenditionContentMock.mockResolvedValue(
      new Blob(["%PDF-1.4"], { type: "application/pdf" })
    );

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: rechnung.xml");
    const embed = await within(previewPane).findByTitle("rechnung.xml");
    expect(embed.tagName).toBe("EMBED");
    expect(getVersionEinvoiceMock).toHaveBeenCalledWith("token-123", "d1", 1);
    expect(downloadRenditionContentMock).toHaveBeenCalledWith("token-123", "pdf-archive-1");
    expect(downloadDocumentVersionMock).not.toHaveBeenCalled();
  });

  it("zeigt anderes XML weiterhin als Text (P103-S2)", async () => {
    const doc = makeDocument({ title: "liste.xml" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "text/xml" })]);
    getVersionEinvoiceMock.mockResolvedValue(null);
    downloadDocumentVersionMock.mockResolvedValue(
      new Blob(["<liste><eintrag/></liste>"], { type: "text/xml" })
    );

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: liste.xml");
    await waitFor(() =>
      expect(previewPane.querySelector("pre.preview-text")).toHaveTextContent("<liste>")
    );
    expect(listRenditionsMock).not.toHaveBeenCalled();
  });

  it("fällt für ein DOCX ohne fertige pdf_archive-Rendition weiterhin auf substitute_text zurück", async () => {
    const doc = makeDocument({ title: "vertrag.docx" });
    listDocumentVersionsMock.mockResolvedValue([
      makeVersion({
        content_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      }),
    ]);
    listRenditionsMock.mockResolvedValue([
      makeRendition({ id: "pdf-archive-1", rendition_type: "pdf_archive", status: "failed" }),
      makeRendition({
        id: "substitute-1",
        rendition_type: "substitute_text",
        target_content_type: "text/plain; charset=utf-8",
      }),
    ]);
    downloadRenditionContentMock.mockResolvedValue(
      new Blob(["Vertragsinhalt als Text"], { type: "text/plain" })
    );

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.docx");
    expect(await within(previewPane).findByText("Vertragsinhalt als Text")).toBeInTheDocument();
    expect(downloadRenditionContentMock).toHaveBeenCalledWith("token-123", "substitute-1");
  });

  it("zeigt bei einem fehlgeschlagenen Download (409, ausgesondert) eine Fehlermeldung mit Rückholungs-Hinweis statt stillschweigend nichts zu tun", async () => {
    const doc = makeDocument({ title: "archiviert.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock
      .mockResolvedValueOnce(new Blob(["%PDF-1.4"], { type: "application/pdf" }))
      .mockRejectedValueOnce(new ApiError(409, "Dokumentinhalt wurde ausgesondert"));

    const user = userEvent.setup();
    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: archiviert.pdf");
    await within(previewPane).findByTitle("archiviert.pdf");
    expect(within(previewPane).queryByRole("alert")).not.toBeInTheDocument();

    await user.click(within(previewPane).getByText("Herunterladen"));

    expect(
      await within(previewPane).findByText(
        "Dieser Inhalt wurde archiviert und ausgesondert. Bitte zuerst über die Rückholung (Archiv) anfordern."
      )
    ).toBeInTheDocument();
  });

  it("zeigt bei einem generischen Download-Fehler die generische Fallback-Meldung", async () => {
    const doc = makeDocument({ title: "kaputt.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock
      .mockResolvedValueOnce(new Blob(["%PDF-1.4"], { type: "application/pdf" }))
      .mockRejectedValueOnce(new Error("Netzwerkfehler"));

    const user = userEvent.setup();
    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: kaputt.pdf");
    await within(previewPane).findByTitle("kaputt.pdf");

    await user.click(within(previewPane).getByText("Herunterladen"));

    expect(
      await within(previewPane).findByText("Download fehlgeschlagen. Bitte später erneut versuchen.")
    ).toBeInTheDocument();
  });

  it("exportiert die aktuelle Version - die Reihenfolge ist eine Server-Einstellung, keine UI-Wahl (Phase 28)", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
    exportDocumentMock.mockResolvedValue(new Blob(["%PDF-1.4 export"], { type: "application/pdf" }));

    const user = userEvent.setup();
    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    await within(previewPane).findByTitle("vertrag.pdf");

    expect(within(previewPane).queryByLabelText("Exporthistorie")).not.toBeInTheDocument();

    await chooseAction(user, previewPane, "Exportieren");

    expect(exportDocumentMock).toHaveBeenCalledWith("token-123", "d1", {});

    // P102-S3 (ADR 0275): the export with the annotations the user may see.
    await chooseAction(user, previewPane, "Exportieren mit Anmerkungen");
    expect(exportDocumentMock).toHaveBeenLastCalledWith("token-123", "d1", {
      annotations: "visible",
    });
  });

  it("zeigt die offenen Anmerkungen am Umschalter (P102-S3)", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
    listAnnotationsMock.mockResolvedValue({ items: [{ id: "a" }, { id: "b" }], can_share: true });

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    expect(
      await within(previewPane).findByRole("button", { name: "Anmerkungen (2)" })
    ).toHaveAttribute("aria-pressed", "false");
    expect(listAnnotationsMock).toHaveBeenCalledWith("token-123", "d1", {
      version: 1,
      state: "open",
    });
  });

  it("zeigt bei einem fehlgeschlagenen Export eine Fehlermeldung (Phase 28)", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
    exportDocumentMock.mockRejectedValue(new Error("Serverfehler"));

    const user = userEvent.setup();
    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    await within(previewPane).findByTitle("vertrag.pdf");

    await chooseAction(user, previewPane, "Exportieren");

    expect(
      await within(previewPane).findByText("Export fehlgeschlagen. Bitte später erneut versuchen.")
    ).toBeInTheDocument();
  });

  it("exportiert ein XDOMEA-Abgabe-Paket fuer eine benannte Behoerde (Post-Roadmap Phase 31 Session 13a, ADR 0126)", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
    exportDocumentXdomeaMock.mockResolvedValue(new Blob(["PK-zip"], { type: "application/zip" }));

    const user = userEvent.setup();
    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    await within(previewPane).findByTitle("vertrag.pdf");

    expect(
      within(previewPane).queryByLabelText("Empfangende Behörde")
    ).not.toBeInTheDocument();

    await chooseAction(user, previewPane, "Export für Behördenübergabe");
    await user.type(
      within(previewPane).getByLabelText("Empfangende Behörde"),
      "Landesarchiv Test"
    );
    await user.click(within(previewPane).getByText("Paket exportieren"));

    expect(exportDocumentXdomeaMock).toHaveBeenCalledWith("token-123", "d1", "Landesarchiv Test");
  });

  it("laesst das Paket-Export-Formular nicht ohne eine Behoerde absenden", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));

    const user = userEvent.setup();
    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    await within(previewPane).findByTitle("vertrag.pdf");

    await chooseAction(user, previewPane, "Export für Behördenübergabe");
    expect(within(previewPane).getByText("Paket exportieren")).toBeDisabled();
    expect(exportDocumentXdomeaMock).not.toHaveBeenCalled();
  });

  it("zeigt bei einem fehlgeschlagenen XDOMEA-Export eine Fehlermeldung", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
    exportDocumentXdomeaMock.mockRejectedValue(new Error("Serverfehler"));

    const user = userEvent.setup();
    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    await within(previewPane).findByTitle("vertrag.pdf");

    await chooseAction(user, previewPane, "Export für Behördenübergabe");
    await user.type(
      within(previewPane).getByLabelText("Empfangende Behörde"),
      "Andere Behoerde"
    );
    await user.click(within(previewPane).getByText("Paket exportieren"));

    expect(
      await within(previewPane).findByText(
        "XDOMEA-Export fehlgeschlagen. Bitte später erneut versuchen."
      )
    ).toBeInTheDocument();
  });

  it("exportiert ein XJustiz-Uebermittlung-Paket fuer eine benannte Justizbehoerde (Post-Roadmap Phase 34 Session 2, ADR 0140)", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
    exportDocumentXjustizMock.mockResolvedValue(new Blob(["PK-zip"], { type: "application/zip" }));

    const user = userEvent.setup();
    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    await within(previewPane).findByTitle("vertrag.pdf");

    expect(
      within(previewPane).queryByLabelText("Empfangende Justizbehörde")
    ).not.toBeInTheDocument();

    await chooseAction(user, previewPane, "Export für Justizübergabe");
    await user.type(
      within(previewPane).getByLabelText("Empfangende Justizbehörde"),
      "Testgericht"
    );
    await user.click(within(previewPane).getByText("Justiz-Paket exportieren"));

    expect(exportDocumentXjustizMock).toHaveBeenCalledWith("token-123", "d1", "Testgericht");
  });

  it("laesst das Justiz-Paket-Export-Formular nicht ohne eine Justizbehoerde absenden", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));

    const user = userEvent.setup();
    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    await within(previewPane).findByTitle("vertrag.pdf");

    await chooseAction(user, previewPane, "Export für Justizübergabe");
    expect(within(previewPane).getByText("Justiz-Paket exportieren")).toBeDisabled();
    expect(exportDocumentXjustizMock).not.toHaveBeenCalled();
  });

  it("zeigt bei einem fehlgeschlagenen XJustiz-Export eine Fehlermeldung", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
    exportDocumentXjustizMock.mockRejectedValue(new Error("Serverfehler"));

    const user = userEvent.setup();
    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    await within(previewPane).findByTitle("vertrag.pdf");

    await chooseAction(user, previewPane, "Export für Justizübergabe");
    await user.type(
      within(previewPane).getByLabelText("Empfangende Justizbehörde"),
      "Anderes Gericht"
    );
    await user.click(within(previewPane).getByText("Justiz-Paket exportieren"));

    expect(
      await within(previewPane).findByText(
        "XJustiz-Export fehlgeschlagen. Bitte später erneut versuchen."
      )
    ).toBeInTheDocument();
  });

  it("kopiert einen Direktlink auf das Dokument in die Zwischenablage (Phase 29, ADR 0109)", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));

    const user = userEvent.setup();
    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    await within(previewPane).findByTitle("vertrag.pdf");

    await chooseAction(user, previewPane, "Link kopieren");

    expect(
      await within(previewPane).findByText("Link in die Zwischenablage kopiert.")
    ).toBeInTheDocument();
    expect(clipboardWriteTextMock).toHaveBeenCalledWith(`${window.location.origin}/?document=d1`);
  });

  it("zeigt für eine Konfliktversion ein Badge und für einen Kommentar Text mit Tooltip (P23-S1)", async () => {
    const doc = makeDocument({ title: "vertrag.pdf", current_version_number: 2 });
    listDocumentVersionsMock.mockResolvedValue([
      makeVersion({ version_number: 1, comment: "Erste Fassung" }),
      makeVersion({ version_number: 2, is_conflict: true, comment: "Konflikt beim Check-in" }),
    ]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));

    const user = userEvent.setup();
    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    await within(previewPane).findByTitle("vertrag.pdf");

    expect(within(previewPane).getByText("Konflikt")).toBeInTheDocument();
    expect(within(previewPane).getByText("Kommentar: Konflikt beim Check-in")).toBeInTheDocument();
    // Accessibility pass (post-roadmap phase 31 session 8): the conflict
    // badge's meaning must not depend on its color alone (identical red
    // tone as the unrelated classification badge below) - an aria-label
    // restates it for anyone not perceiving color/the emoji glyph.
    expect(
      within(previewPane).getByLabelText(/Konflikt: Diese Version ist als Konfliktversion markiert/)
    ).toBeInTheDocument();
    expect(await axe(previewPane, AXE_OPTIONS)).toHaveNoViolations();

    const select = within(previewPane).getByLabelText("Version auswählen");
    const conflictOption = within(select).getByText(/Version 2/) as HTMLOptionElement;
    expect(conflictOption).toHaveAttribute("title", "Konflikt beim Check-in");

    await user.selectOptions(select, "1");

    expect(within(previewPane).queryByText("Konflikt")).not.toBeInTheDocument();
    expect(within(previewPane).getByText("Kommentar: Erste Fassung")).toBeInTheDocument();
  });

  it("zeigt für eine eingestufte Version ein Badge mit Schloss-Symbol und Aria-Label (14.2, P31-S8)", async () => {
    const doc = makeDocument({ title: "vertrag.pdf" });
    listDocumentVersionsMock.mockResolvedValue([
      makeVersion({ version_number: 1, classification_level: "GEHEIM" }),
    ]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: vertrag.pdf");
    await within(previewPane).findByTitle("vertrag.pdf");

    expect(within(previewPane).getByText("GEHEIM")).toBeInTheDocument();
    // Not color alone: a real accessible name ties the badge's meaning to
    // "Einstufung" (the same field's own panel heading) for anyone not
    // perceiving the red tone/lock glyph.
    expect(
      within(previewPane).getByLabelText(/Einstufung: GEHEIM\..*Check-ins/)
    ).toBeInTheDocument();
    expect(await axe(previewPane, AXE_OPTIONS)).toHaveNoViolations();
  });

  it("pollt eine noch nicht fertige pdf_archive-Rendition und zeigt die formatierte Ansicht, sobald sie bereit ist (P23-S3)", async () => {
    vi.useFakeTimers();
    try {
      const doc = makeDocument({ title: "vertrag.docx" });
      listDocumentVersionsMock.mockResolvedValue([
        makeVersion({
          content_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }),
      ]);
      // First poll cycle: rendering-service has not yet created a rendition row
      // (processing still in progress) - only the second one delivers it ready.
      listRenditionsMock
        .mockResolvedValueOnce([])
        .mockResolvedValue([
          makeRendition({ id: "pdf-archive-1", rendition_type: "pdf_archive" }),
        ]);
      downloadRenditionContentMock.mockResolvedValue(
        new Blob(["%PDF-1.4"], { type: "application/pdf" })
      );

      renderPreview(doc);
      for (let i = 0; i < 10; i++) await vi.advanceTimersByTimeAsync(0);

      const previewPane = screen.getByLabelText("Vorschau: vertrag.docx");
      expect(listRenditionsMock).toHaveBeenCalledTimes(1);

      await vi.advanceTimersByTimeAsync(7_000);
      for (let i = 0; i < 10; i++) await vi.advanceTimersByTimeAsync(0);

      expect(listRenditionsMock).toHaveBeenCalledTimes(2);
      const embed = previewPane.querySelector("embed");
      expect(embed).toHaveAttribute("title", "vertrag.docx");
      expect(downloadRenditionContentMock).toHaveBeenCalledWith("token-123", "pdf-archive-1");
    } finally {
      vi.useRealTimers();
    }
  });

  it("pollt im Hintergrund auf ein noch nicht fertiges OCR-Ergebnis, ohne die bereits sichtbare native PDF-Ansicht zu unterbrechen (P23-S3)", async () => {
    vi.useFakeTimers();
    try {
      const doc = makeDocument({ title: "scan.pdf" });
      listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "application/pdf" })]);
      downloadDocumentVersionMock.mockResolvedValue(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
      listOcrResultsMock.mockResolvedValueOnce([]).mockResolvedValue([
        {
          id: "ocr-1",
          document_id: "d1",
          version_number: 1,
          status: "ready",
          engine: "tesseract",
          average_confidence: 92.0,
          full_text: "Hallo",
          pages: [{ page_number: 1, width: 200, height: 100, words: [] }],
          error_message: null,
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        },
      ]);
      downloadOcrPageImageMock.mockResolvedValue(new Blob(["fake-png"], { type: "image/png" }));

      renderPreview(doc);
      for (let i = 0; i < 10; i++) await vi.advanceTimersByTimeAsync(0);

      const previewPane = screen.getByLabelText("Vorschau: scan.pdf");
      // Native PDF embed appears immediately, without waiting for OCR.
      const embed = previewPane.querySelector("embed");
      expect(embed).toHaveAttribute("title", "scan.pdf");
      expect(downloadOcrPageImageMock).not.toHaveBeenCalled();

      await vi.advanceTimersByTimeAsync(7_000);
      for (let i = 0; i < 10; i++) await vi.advanceTimersByTimeAsync(0);

      // OCR has since completed (engine "tesseract") - the preview now
      // correctly switches from the native PDF embed to the
      // page-image-with-word-overlay (same behavior as on initial
      // load with an already-completed OCR result).
      expect(downloadOcrPageImageMock).toHaveBeenCalled();
      expect(within(previewPane).getByRole("img")).toBeInTheDocument();
      expect(previewPane.querySelector("embed")).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("zeigt text/plain unverändert als Plain-Text-Vorschau", async () => {
    const doc = makeDocument({ title: "notiz.txt" });
    listDocumentVersionsMock.mockResolvedValue([makeVersion({ content_type: "text/plain" })]);
    downloadDocumentVersionMock.mockResolvedValue(new Blob(["Hallo Welt"], { type: "text/plain" }));

    renderPreview(doc);

    const previewPane = screen.getByLabelText("Vorschau: notiz.txt");
    expect(await within(previewPane).findByText("Hallo Welt")).toBeInTheDocument();
    expect(previewPane.querySelector("pre.preview-text")).toBeInTheDocument();
    expect(listRenditionsMock).not.toHaveBeenCalled();
  });
});
