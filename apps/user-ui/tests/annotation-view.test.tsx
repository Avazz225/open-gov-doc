import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AnnotationView, lineRects } from "@/components/AnnotationView";
import { I18nProvider } from "@/i18n";
import type { Annotation, DocumentSummary, OcrPage } from "@/lib/api";

const listAnnotationsMock = vi.fn();
const listMyGroupsMock = vi.fn();
const getVersionPageCountMock = vi.fn();
const downloadVersionPageImageMock = vi.fn();
const listOcrResultsMock = vi.fn();
const createAnnotationMock = vi.fn();
const replyToAnnotationMock = vi.fn();
const setAnnotationResolvedMock = vi.fn();
const takeOverAnnotationMock = vi.fn();
const updateAnnotationMock = vi.fn();
const deleteAnnotationMock = vi.fn();

vi.mock("@/lib/api", () => ({
  ANNOTATION_COLORS: ["yellow", "green", "blue", "pink", "orange"],
  listAnnotations: (...args: unknown[]) => listAnnotationsMock(...args),
  listMyGroups: (...args: unknown[]) => listMyGroupsMock(...args),
  getVersionPageCount: (...args: unknown[]) => getVersionPageCountMock(...args),
  downloadVersionPageImage: (...args: unknown[]) => downloadVersionPageImageMock(...args),
  listOcrResults: (...args: unknown[]) => listOcrResultsMock(...args),
  createAnnotation: (...args: unknown[]) => createAnnotationMock(...args),
  replyToAnnotation: (...args: unknown[]) => replyToAnnotationMock(...args),
  setAnnotationResolved: (...args: unknown[]) => setAnnotationResolvedMock(...args),
  takeOverAnnotation: (...args: unknown[]) => takeOverAnnotationMock(...args),
  updateAnnotation: (...args: unknown[]) => updateAnnotationMock(...args),
  deleteAnnotation: (...args: unknown[]) => deleteAnnotationMock(...args),
  lookupUserById: vi.fn().mockResolvedValue({ username: "ben" }),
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
      user: { sub: "u-anna", username: "anna", email: null, realm_roles: [] },
      accessToken: "token-123",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

const DOC = { id: "d1", title: "Vertrag.pdf", current_version_number: 2 } as DocumentSummary;

function annotation(overrides: Partial<Annotation>): Annotation {
  return {
    id: "a1",
    document_id: "d1",
    version_number: 1,
    page: 1,
    kind: "note",
    rects: [{ x: 10, y: 10, w: 2, h: 2 }],
    quote: null,
    body: "Bitte prüfen",
    color: "yellow",
    visibility: "all",
    group_id: null,
    author: "u-anna",
    author_name: "anna",
    parent_id: null,
    copied_from_id: null,
    anchor_status: null,
    resolved_at: null,
    resolved_by: null,
    created_at: "2026-11-29T10:00:00Z",
    updated_at: "2026-11-29T10:00:00Z",
    can_edit: true,
    can_delete: true,
    can_reply: true,
    replies: [],
    ...overrides,
  };
}

const OCR_PAGE: OcrPage = {
  page_number: 1,
  width: 1000,
  height: 2000,
  words: [
    { text: "Die", left: 100, top: 200, width: 80, height: 40, confidence: 99 },
    { text: "Frist", left: 200, top: 200, width: 120, height: 40, confidence: 99 },
    { text: "endet", left: 100, top: 300, width: 140, height: 40, confidence: 99 },
  ],
} as OcrPage;

function renderView(versionNumber = 2) {
  return render(
    <I18nProvider>
      <AnnotationView document={DOC} versionNumber={versionNumber} />
    </I18nProvider>
  );
}

describe("AnnotationView (P102-S3, ADR 0275)", () => {
  beforeEach(() => {
    for (const mock of [
      listAnnotationsMock,
      listMyGroupsMock,
      getVersionPageCountMock,
      downloadVersionPageImageMock,
      listOcrResultsMock,
      createAnnotationMock,
      replyToAnnotationMock,
      setAnnotationResolvedMock,
      takeOverAnnotationMock,
      updateAnnotationMock,
      deleteAnnotationMock,
    ]) {
      mock.mockReset();
    }
    listAnnotationsMock.mockResolvedValue({ items: [], can_share: true, page_groups: {} });
    listMyGroupsMock.mockResolvedValue([{ id: "g1", name: "Redaktion" }]);
    getVersionPageCountMock.mockResolvedValue({ page_count: 2, source: "original" });
    downloadVersionPageImageMock.mockResolvedValue(new Blob(["png"], { type: "image/png" }));
    listOcrResultsMock.mockResolvedValue([]);
    createAnnotationMock.mockResolvedValue(annotation({ id: "new" }));
    URL.createObjectURL = vi.fn(() => "blob:page");
    URL.revokeObjectURL = vi.fn();
    // jsdom lays nothing out: a 200 x 400 page.
    HTMLElement.prototype.getBoundingClientRect = () =>
      ({ left: 0, top: 0, width: 200, height: 400, right: 200, bottom: 400 }) as DOMRect;
  });

  it("merges selected OCR words into one rectangle per line", () => {
    expect(lineRects(OCR_PAGE, 0, 2)).toEqual([
      { x: 10, y: 10, w: 22, h: 2 },
      { x: 10, y: 15, w: 14, h: 2 },
    ]);
  });

  it("lists annotations with their version, place and visibility; marks only the page view's own", async () => {
    listAnnotationsMock.mockResolvedValue({
      items: [
        annotation({ id: "same", body: "auf Version 1, gleiche Seiten" }),
        annotation({
          id: "old",
          version_number: 1,
          body: "ältere Fassung",
          author: "u-ben",
          author_name: "ben",
          visibility: "group",
          group_id: "g1",
          can_edit: false,
          can_delete: false,
        }),
        annotation({
          id: "lost",
          version_number: 3,
          body: "verschoben",
          anchor_status: "not_found",
        }),
      ],
      can_share: true,
      // version 2 is the OCR text layer of version 1: same pages
      page_groups: { "1": 1, "2": 1, "3": 3 },
    });
    const { container } = renderView(2);

    const list = await screen.findByRole("complementary", { name: "Anmerkungen" });
    const own = (await within(list).findByText("auf Version 1, gleiche Seiten")).closest(
      "article"
    ) as HTMLElement;
    expect(within(own).queryByText(/zu Version/)).not.toBeInTheDocument();
    const bens = within(list).getByRole("article", { name: "Anmerkung von ben" });
    expect(within(bens).getByText("Redaktion")).toBeInTheDocument();
    expect(within(bens).queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
    const lost = within(list).getByText("verschoben").closest("article")!;
    expect(within(lost as HTMLElement).getByText("zu Version 3")).toBeInTheDocument();
    expect(within(lost as HTMLElement).getByText("Stelle nicht gefunden")).toBeInTheDocument();

    // On the page: the two of version 1 (same pages), not the one of version 3.
    await screen.findByAltText("Seite 1 von Vertrag.pdf");
    expect(container.querySelectorAll(".anno-pin")).toHaveLength(2);
    expect(await axe(container)).toHaveNoViolations();
  });

  it("pins a note where the page is clicked, private by default", async () => {
    listAnnotationsMock.mockResolvedValue({ items: [], can_share: false, page_groups: {} });
    const user = userEvent.setup();
    renderView(2);
    const page = await screen.findByAltText("Seite 1 von Vertrag.pdf");

    await user.click(screen.getByRole("button", { name: "Notiz" }));
    fireEvent.mouseUp(page.parentElement!, { clientX: 50, clientY: 100 });

    const composer = await screen.findByRole("form", { name: "Neue Notiz" });
    const visibility = within(composer).getByLabelText("Sichtbar für") as HTMLSelectElement;
    expect(within(visibility).getByRole("option", { name: "Alle mit Leserecht" })).toBeDisabled();
    expect(within(composer).getByText(/fehlt das Recht/)).toBeInTheDocument();
    const save = within(composer).getByRole("button", { name: "Speichern" });
    expect(save).toBeDisabled(); // a note needs text
    await user.type(within(composer).getByLabelText("Text"), "Unterschrift fehlt");
    await user.click(within(composer).getByRole("radio", { name: "Grün" }));
    await user.click(save);

    await waitFor(() => expect(createAnnotationMock).toHaveBeenCalled());
    expect(createAnnotationMock).toHaveBeenCalledWith("token-123", "d1", {
      version_number: 2,
      page: 1,
      kind: "note",
      rects: [{ x: 25, y: 25, w: 2, h: 2 }],
      quote: null,
      body: "Unterschrift fehlt",
      color: "green",
      visibility: "private",
      group_id: null,
    });
  });

  it("marks text by its OCR words and keeps the quote", async () => {
    listOcrResultsMock.mockResolvedValue([{ status: "ready", pages: [OCR_PAGE] }]);
    const user = userEvent.setup();
    const { container } = renderView(2);
    const page = await screen.findByAltText("Seite 1 von Vertrag.pdf");
    const tool = screen.getByRole("button", { name: "Text markieren" });
    await waitFor(() => expect(tool).toBeEnabled());
    await user.click(tool);

    const words = container.querySelectorAll(".anno-word");
    fireEvent.mouseDown(words[0]);
    fireEvent.mouseEnter(words[1]);
    fireEvent.mouseUp(page.parentElement!);

    const composer = await screen.findByRole("form", { name: "Neue Markierung" });
    expect(within(composer).getByText("Die Frist")).toBeInTheDocument();
    await user.selectOptions(within(composer).getByLabelText("Sichtbar für"), "group");
    await user.selectOptions(within(composer).getByLabelText("Gruppe"), "g1");
    await user.click(within(composer).getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(createAnnotationMock).toHaveBeenCalled());
    const payload = createAnnotationMock.mock.calls[0][2];
    expect(payload).toMatchObject({
      kind: "highlight",
      quote: "Die Frist",
      rects: [{ x: 10, y: 10, w: 22, h: 2 }],
      visibility: "group",
      group_id: "g1",
    });
  });

  it("marks text and draws an area without a pointer (P105-S20)", async () => {
    listOcrResultsMock.mockResolvedValue([{ status: "ready", pages: [OCR_PAGE] }]);
    const user = userEvent.setup();
    renderView(2);
    await screen.findByAltText("Seite 1 von Vertrag.pdf");
    const tool = screen.getByRole("button", { name: "Text markieren" });
    await waitFor(() => expect(tool).toBeEnabled());
    await user.click(tool);

    await user.type(screen.getByLabelText(/Text zum Hervorheben/), "die FRIST");
    await user.click(screen.getByRole("button", { name: "Hervorheben" }));
    const composer = await screen.findByRole("form", { name: "Neue Markierung" });
    expect(within(composer).getByText("Die Frist")).toBeInTheDocument();
    await user.click(within(composer).getByRole("button", { name: "Abbrechen" }));

    await user.type(screen.getByLabelText(/Text zum Hervorheben/), "nicht da");
    await user.click(screen.getByRole("button", { name: "Hervorheben" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("nicht gefunden");

    await user.click(screen.getByRole("button", { name: "Bereich" }));
    await user.click(screen.getByText("Ohne Maus platzieren"));
    await user.type(screen.getByLabelText("Links (%)"), "10");
    await user.type(screen.getByLabelText("Oben (%)"), "20");
    await user.type(screen.getByLabelText("Breite (%)"), "30");
    await user.type(screen.getByLabelText("Höhe (%)"), "5");
    await user.click(screen.getByRole("button", { name: "Bereich anlegen" }));
    const areaComposer = await screen.findByRole("form", { name: "Neuer Bereich" });
    expect(areaComposer).toBeInTheDocument();
  });

  it("takes an older version's annotation over, replies and resolves", async () => {
    listAnnotationsMock.mockResolvedValue({
      items: [annotation({ id: "old", version_number: 1, body: "alt" })],
      can_share: true,
      page_groups: { "1": 1, "2": 2 },
    });
    takeOverAnnotationMock.mockResolvedValue(annotation({ id: "copy", version_number: 2 }));
    replyToAnnotationMock.mockResolvedValue(annotation({ id: "r", kind: "reply" }));
    setAnnotationResolvedMock.mockResolvedValue(annotation({}));
    const user = userEvent.setup();
    renderView(2);

    const card = await screen.findByRole("article", { name: "Anmerkung von Sie" });
    expect(within(card).getByText("zu Version 1")).toBeInTheDocument();
    await user.click(within(card).getByRole("button", { name: /In Version 2 übernehmen/ }));
    expect(takeOverAnnotationMock).toHaveBeenCalledWith("token-123", "d1", "old", 2);

    await user.click(within(card).getByRole("button", { name: "Antworten" }));
    await user.type(within(card).getByLabelText("Antwort"), "Erledige ich");
    await user.click(within(card).getByRole("button", { name: "Senden" }));
    expect(replyToAnnotationMock).toHaveBeenCalledWith("token-123", "d1", "old", "Erledige ich");

    await user.click(within(card).getByRole("button", { name: "Erledigt" }));
    expect(setAnnotationResolvedMock).toHaveBeenCalledWith("token-123", "d1", "old", true);
  });

  it("says when a version can't be annotated", async () => {
    const { ApiError } = await import("@/lib/api");
    getVersionPageCountMock.mockRejectedValue(new ApiError(422, "keine PDF-Fassung"));
    renderView(2);
    expect(await screen.findByText(/kann nicht angemerkt werden/)).toBeInTheDocument();
  });
});
