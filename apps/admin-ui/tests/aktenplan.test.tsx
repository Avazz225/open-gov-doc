import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Aktenplan } from "@/components/Aktenplan";
import { I18nProvider } from "@/i18n";

// The Aktenplan (P109-S5, ADR 0293 Decisions 4 and 6).

const mocks = vi.hoisted(() => ({
  getAktenplan: vi.fn(),
  listAktenplanUnits: vi.fn(),
  listObjectTypes: vi.fn(),
  createAktenplanDraft: vi.fn(),
  discardAktenplanDraft: vi.fn(),
  addAktenplanUnit: vi.fn(),
  updateAktenplanUnit: vi.fn(),
  deleteAktenplanUnit: vi.fn(),
  getAktenplanDiff: vi.fn(),
  releaseAktenplan: vi.fn(),
  importAktenplanTable: vi.fn(),
  importAktenplanXdomea: vi.fn(),
  exportAktenplanXdomea: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  ...mocks,
  AKTENPLAN_IMPORT_FIELDS: [
    "kennzeichen",
    "title",
    "parent",
    "level",
    "aussonderungsart",
    "retention_years",
    "description",
  ],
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
      permissions: ["admin.aktenplan"],
      accessToken: "token-1",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

const version = (id: number, status: string, units: number) => ({
  id,
  number: id,
  status,
  note: "",
  created_by: "admin",
  created_at: "2026-12-10T10:00:00Z",
  released_by: status === "released" ? "admin" : null,
  released_at: status === "released" ? "2026-12-10T11:00:00Z" : null,
  units,
});

const unit = (id: string, kennzeichen: string, title: string, extra = {}) => ({
  unit_id: id,
  parent_unit_id: null,
  kennzeichen,
  title,
  description: "",
  aussonderungsart: null,
  retention_years: null,
  default_folder_type_id: null,
  stillgelegt: false,
  leaf: false,
  ...extra,
});

const UNITS = [
  unit("u1", "01", "Organisation"),
  unit("u2", "01.2", "Personal", {
    parent_unit_id: "u1",
    leaf: true,
    aussonderungsart: "A",
    retention_years: 10,
  }),
];

function renderPage() {
  return render(
    <I18nProvider>
      <Aktenplan />
    </I18nProvider>
  );
}

describe("Aktenplan", () => {
  beforeEach(() => {
    Object.values(mocks).forEach((fn) => fn.mockReset());
    mocks.getAktenplan.mockResolvedValue({
      released: version(1, "released", 2),
      draft: version(2, "draft", 2),
      versions: [version(1, "released", 2), version(2, "draft", 2)],
    });
    mocks.listAktenplanUnits.mockResolvedValue(UNITS);
    mocks.listObjectTypes.mockResolvedValue([
      { id: 3, name: "Sachakte", applies_to: "folder", attributes: [] },
    ]);
  });

  it("shows the released tree with leaf units, Aussonderungsart and retention", async () => {
    const { container } = renderPage();
    expect(await screen.findByText("Personal")).toBeInTheDocument();
    expect(screen.getByText(/Betreffseinheit · A – archivwürdig · 10 Jahre/)).toBeInTheDocument();
    expect(screen.getByTestId("aktenplan-status")).toHaveTextContent(
      "Freigegeben: Version 1 mit 2 Einheiten"
    );
    // The released version isn't edited directly.
    expect(screen.queryByRole("button", { name: "01.2 bearbeiten" })).toBeNull();
    expect(mocks.listAktenplanUnits).toHaveBeenCalledWith("token-1", 1);
    expect(await axe(container)).toHaveNoViolations();
  });

  it("edits the draft, compares and releases", async () => {
    mocks.updateAktenplanUnit.mockResolvedValue(UNITS[1]);
    mocks.getAktenplanDiff.mockResolvedValue({
      new: [],
      changed: [{ unit: UNITS[1], fields: ["title"] }],
      stillgelegt: [UNITS[1]],
      removed: [],
    });
    mocks.releaseAktenplan.mockResolvedValue(version(2, "released", 2));
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Entwurf" }));
    await waitFor(() => expect(mocks.listAktenplanUnits).toHaveBeenCalledWith("token-1", 2));
    fireEvent.click(await screen.findByRole("button", { name: "01.2 bearbeiten" }));
    const form = screen.getByRole("form", { name: "Einheit bearbeiten" });
    fireEvent.change(within(form).getByLabelText("Titel"), { target: { value: "Personalwesen" } });
    fireEvent.click(within(form).getByLabelText("Stillgelegt (keine neuen Akten)"));
    fireEvent.click(within(form).getByRole("button", { name: "Speichern" }));
    await screen.findByText("Einheit gespeichert.");
    expect(mocks.updateAktenplanUnit).toHaveBeenCalledWith(
      "token-1",
      "u2",
      expect.objectContaining({ title: "Personalwesen", stillgelegt: true })
    );

    fireEvent.click(screen.getByRole("button", { name: "Änderungen prüfen" }));
    const diff = await screen.findByRole("region", {
      name: "Änderungen gegenüber der freigegebenen Fassung",
    });
    expect(diff).toHaveTextContent("Geändert (1)");
    expect(diff).toHaveTextContent("01.2 Personal – Titel");
    expect(diff).toHaveTextContent("Stillgelegt (1)");
    fireEvent.click(within(diff).getByRole("button", { name: "Entwurf freigeben" }));
    await screen.findByText("Aktenplan freigegeben.");
    expect(mocks.releaseAktenplan).toHaveBeenCalledWith("token-1");
  });

  it("imports a table: columns guessed, preview, then applied", async () => {
    mocks.importAktenplanTable
      .mockResolvedValueOnce({
        columns: ["Nr", "Bezeichnung", "Frist"],
        mapping: { kennzeichen: "Nr", title: "Bezeichnung" },
        rows: [],
        counts: {},
        applied: false,
      })
      .mockResolvedValueOnce({
        columns: ["Nr", "Bezeichnung", "Frist"],
        mapping: { kennzeichen: "Nr", title: "Bezeichnung", retention_years: "Frist" },
        rows: [
          {
            row: 2,
            kennzeichen: "03",
            title: "Finanzen",
            status: "new",
            parent_kennzeichen: null,
            changes: [],
            error: null,
          },
          {
            row: 3,
            kennzeichen: "",
            title: "Kaputt",
            status: "invalid",
            parent_kennzeichen: null,
            changes: [],
            error: "Kennzeichen fehlt",
          },
        ],
        counts: { new: 1, invalid: 1 },
        applied: false,
      });
    const { container } = renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Entwurf" }));
    const section = await screen.findByRole("region", { name: "Aus Tabelle importieren" });
    const file = new File(["Nr;Bezeichnung;Frist\n03;Finanzen;5\n"], "plan.csv", {
      type: "text/csv",
    });
    fireEvent.change(within(section).getByLabelText("Datei"), { target: { files: [file] } });
    await waitFor(() =>
      expect(within(section).getByLabelText("Aktenplankennzeichen")).toHaveValue("Nr")
    );
    fireEvent.change(within(section).getByLabelText("Aufbewahrung (Jahre)"), {
      target: { value: "Frist" },
    });
    fireEvent.click(within(section).getByRole("button", { name: "Vorschau" }));
    expect(
      await within(section).findByText(/nicht lesbar – Kennzeichen fehlt/)
    ).toBeInTheDocument();
    expect(mocks.importAktenplanTable).toHaveBeenLastCalledWith(
      "token-1",
      file,
      { kennzeichen: "Nr", title: "Bezeichnung", retention_years: "Frist" },
      false
    );
    expect(await axe(container)).toHaveNoViolations();
  });

  it("reads a received xdomea 0301 into the draft and offers the receipt (P109-S6b)", async () => {
    mocks.importAktenplanXdomea.mockResolvedValue({
      version: "4.0.0",
      sender: "Gemeinde Nachbarort",
      bezeichnung: "Aktenplan Nachbarort",
      plan_version: "5",
      counts: { created: 3, updated: 0, unchanged: 0, invalid: 0 },
      rows: [],
      receipt: "<xdomea/>",
    });
    const { container } = renderPage();
    const section = await screen.findByRole("region", {
      name: "Austausch über xdomea (0301/0302)",
    });
    fireEvent.change(within(section).getByLabelText("Eigene Behörde (Absender)"), {
      target: { value: "Stadt Musterhausen" },
    });
    const file = new File(["<x/>"], "0301.xml", { type: "application/xml" });
    fireEvent.change(within(section).getByLabelText("Empfangene 0301 einlesen"), {
      target: { files: [file] },
    });
    expect(
      await within(section).findByText(/„Aktenplan Nachbarort“ von Gemeinde Nachbarort/)
    ).toBeInTheDocument();
    expect(mocks.importAktenplanXdomea).toHaveBeenCalledWith("token-1", file, "Stadt Musterhausen");
    expect(
      within(section).getByRole("button", { name: "Empfangsbestätigung 0302 herunterladen" })
    ).toBeInTheDocument();
    expect(
      within(section).getByRole("button", { name: "Freigegebene Fassung als 0301 herunterladen" })
    ).toBeEnabled();
    expect(await axe(container)).toHaveNoViolations();
  });
});
