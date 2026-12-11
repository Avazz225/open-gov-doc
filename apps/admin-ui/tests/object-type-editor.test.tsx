import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ObjectTypeEditor } from "@/components/ObjectTypeEditor";
import { I18nProvider } from "@/i18n";

function renderObjectTypeEditor() {
  return render(
    <I18nProvider>
      <ObjectTypeEditor />
    </I18nProvider>
  );
}

const listObjectTypesMock = vi.fn();
const createObjectTypeMock = vi.fn();
const updateObjectTypeMock = vi.fn();
const deleteObjectTypeMock = vi.fn();
const putObjectTypeLayoutMock = vi.fn();
const checkAttributeExpressionMock = vi.fn();
const listValueListsMock = vi.fn();

vi.mock("@/lib/api", () => ({
  ROOT_PARENT_TYPE: "$ROOT",
  listObjectTypes: (...args: unknown[]) => listObjectTypesMock(...args),
  createObjectType: (...args: unknown[]) => createObjectTypeMock(...args),
  updateObjectType: (...args: unknown[]) => updateObjectTypeMock(...args),
  deleteObjectType: (...args: unknown[]) => deleteObjectTypeMock(...args),
  putObjectTypeLayout: (...args: unknown[]) => putObjectTypeLayoutMock(...args),
  checkAttributeExpression: (...args: unknown[]) => checkAttributeExpressionMock(...args),
  listValueLists: (...args: unknown[]) => listValueListsMock(...args),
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
      permissions: [],
      accessToken: "token-123",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

const RECHNUNG = {
  id: 1,
  name: "Rechnung",
  applies_to: "document",
  attributes: [{ name: "Betrag", type: "decimal", required: true }],
  naming_constraints: { pattern: "{Betrag}" },
  conditions: [{ if: "Betrag > 10000", then: "require:Kostenstelle" }],
  allowed_parent_types: null,
  status_transitions: [{ from: "open", to: "closed", requiredAttributes: ["Betrag"] }],
  icon: null,
  kennzeichen_format: null,
  kennzeichen_display_override: null,
  default_retention_days: null,
  deletion_reason_required_override: null,
  default_archive_after_days: null,
  archive_encryption_enabled: false,
  classification_level: null,
  metadata_mappings: [],
};

const PROJEKTORDNER = {
  id: 2,
  name: "Projektordner",
  applies_to: "folder",
  attributes: [],
  naming_constraints: null,
  conditions: [],
  allowed_parent_types: ["$ROOT"],
  icon: "folder-star",
  kennzeichen_format: null,
  kennzeichen_display_override: null,
  default_retention_days: null,
  deletion_reason_required_override: null,
  default_archive_after_days: null,
  archive_encryption_enabled: false,
  classification_level: null,
};

describe("ObjectTypeEditor", () => {
  beforeEach(() => {
    listObjectTypesMock.mockReset();
    createObjectTypeMock.mockReset();
    updateObjectTypeMock.mockReset();
    deleteObjectTypeMock.mockReset();
    putObjectTypeLayoutMock.mockReset();
    listObjectTypesMock.mockResolvedValue([RECHNUNG, PROJEKTORDNER]);
    listValueListsMock.mockReset();
    listValueListsMock.mockResolvedValue([]);
  });

  it("lists existing object types", async () => {
    renderObjectTypeEditor();
    expect(await screen.findByText("Rechnung")).toBeInTheDocument();
    expect(screen.getAllByText("Projektordner").length).toBeGreaterThan(0);
  });

  it("creates an object type with a structured attribute and no custom label", async () => {
    createObjectTypeMock.mockResolvedValue({ ...RECHNUNG, id: 99 });
    renderObjectTypeEditor();
    await waitFor(() => expect(listObjectTypesMock).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Vertrag" } });
    fireEvent.click(screen.getByText("Attribut hinzufügen"));
    fireEvent.change(screen.getByLabelText("Technischer Name"), { target: { value: "Partner" } });
    fireEvent.click(screen.getByLabelText("Pflichtfeld"));

    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));

    await waitFor(() =>
      expect(createObjectTypeMock).toHaveBeenCalledWith("token-123", {
        name: "Vertrag",
        appliesTo: "document",
        attributes: [{ name: "Partner", type: "string", required: true }],
        namingConstraints: null,
        conditions: [],
        statusTransitions: [],
        allowedParentTypes: null,
        icon: null,
        kennzeichenFormat: null,
        kennzeichenDisplayOverride: null,
        requiredSignatureLevel: null,
        defaultRetentionDays: null,
        deletionReasonRequiredOverride: null,
        defaultArchiveAfterDays: null,
        archiveEncryptionEnabled: false,
        classificationLevel: null,
        metadataMappings: [],
        officeProperties: [],
        einvoiceDefault: false,
        preservation: "off",
        structure: {
          allowedChildFolderTypes: null,
          allowedDocumentTypes: null,
          defaultChildFolderType: null,
          defaultDocumentType: null,
          childrenFromTemplateOnly: false,
        },
      })
    );
    // No differing display label provided -> no layout override needed.
    expect(putObjectTypeLayoutMock).not.toHaveBeenCalled();
  });

  it("creates an object type with a personal-data attribute (5.2, ADR 0156)", async () => {
    createObjectTypeMock.mockResolvedValue({ ...RECHNUNG, id: 99 });
    renderObjectTypeEditor();
    await waitFor(() => expect(listObjectTypesMock).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Vertrag" } });
    fireEvent.click(screen.getByText("Attribut hinzufügen"));
    fireEvent.change(screen.getByLabelText("Technischer Name"), { target: { value: "SVNR" } });
    fireEvent.click(screen.getByLabelText("Personenbezogen (pseudonymisierbar)"));

    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));

    await waitFor(() =>
      expect(createObjectTypeMock).toHaveBeenCalledWith(
        "token-123",
        expect.objectContaining({
          attributes: [{ name: "SVNR", type: "string", required: false, personal_data: true }],
        })
      )
    );
  });

  it("loads an existing personal-data attribute flag into the form for editing", async () => {
    const withPersonalData = {
      ...RECHNUNG,
      attributes: [
        { name: "Betrag", type: "decimal", required: true },
        { name: "SVNR", type: "string", required: false, personal_data: true },
      ],
    };
    listObjectTypesMock.mockResolvedValue([withPersonalData, PROJEKTORDNER]);
    updateObjectTypeMock.mockResolvedValue(withPersonalData);
    renderObjectTypeEditor();
    await waitFor(() => expect(listObjectTypesMock).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getAllByText("Bearbeiten")[0]);

    const checkboxes = screen.getAllByLabelText("Personenbezogen (pseudonymisierbar)");
    expect((checkboxes[0] as HTMLInputElement).checked).toBe(false);
    expect((checkboxes[1] as HTMLInputElement).checked).toBe(true);
  });

  it("creates an object type with a multiple choice from a value list (P108-S2)", async () => {
    listValueListsMock.mockResolvedValue([
      {
        name: "Gemarkungen",
        description: "",
        entries: 3,
        active_entries: 2,
        updated_at: "2026-12-10T08:00:00Z",
        updated_by: "admin",
      },
    ]);
    createObjectTypeMock.mockResolvedValue({ ...RECHNUNG, id: 99 });
    renderObjectTypeEditor();
    await waitFor(() => expect(listValueListsMock).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Bauantrag" } });
    fireEvent.click(screen.getByText("Attribut hinzufügen"));
    fireEvent.change(screen.getByLabelText("Technischer Name"), {
      target: { value: "Gemarkung" },
    });
    fireEvent.change(screen.getByLabelText("Typ"), { target: { value: "choice" } });
    fireEvent.change(screen.getByLabelText("Werteliste"), { target: { value: "Gemarkungen" } });
    fireEvent.click(screen.getByLabelText("Mehrfachauswahl"));
    expect(screen.getByRole("option", { name: "Gemarkungen (2)" })).toBeInTheDocument();

    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));

    await waitFor(() =>
      expect(createObjectTypeMock).toHaveBeenCalledWith(
        "token-123",
        expect.objectContaining({
          attributes: [
            {
              name: "Gemarkung",
              type: "choice",
              required: false,
              value_list: "Gemarkungen",
              multiple: true,
            },
          ],
        })
      )
    );
  });

  it("creates an object type with a reference attribute's target (ADR 0193, P71-S3)", async () => {
    createObjectTypeMock.mockResolvedValue({ ...RECHNUNG, id: 99 });
    renderObjectTypeEditor();
    await waitFor(() => expect(listObjectTypesMock).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Vertrag" } });
    fireEvent.click(screen.getByText("Attribut hinzufügen"));
    fireEvent.change(screen.getByLabelText("Technischer Name"), {
      target: { value: "Hauptvertrag" },
    });
    fireEvent.change(screen.getByLabelText("Typ"), { target: { value: "reference" } });
    fireEvent.change(screen.getByLabelText("Referenzziel"), { target: { value: "document" } });

    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));

    await waitFor(() =>
      expect(createObjectTypeMock).toHaveBeenCalledWith(
        "token-123",
        expect.objectContaining({
          attributes: [
            {
              name: "Hauptvertrag",
              type: "reference",
              required: false,
              reference_target: "document",
            },
          ],
        })
      )
    );
  });

  it("omits reference_target when left unset - a reference attribute may stay format-only", async () => {
    createObjectTypeMock.mockResolvedValue({ ...RECHNUNG, id: 99 });
    renderObjectTypeEditor();
    await waitFor(() => expect(listObjectTypesMock).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Vertrag" } });
    fireEvent.click(screen.getByText("Attribut hinzufügen"));
    fireEvent.change(screen.getByLabelText("Technischer Name"), {
      target: { value: "Hauptvertrag" },
    });
    fireEvent.change(screen.getByLabelText("Typ"), { target: { value: "reference" } });

    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));

    await waitFor(() =>
      expect(createObjectTypeMock).toHaveBeenCalledWith(
        "token-123",
        expect.objectContaining({
          attributes: [{ name: "Hauptvertrag", type: "reference", required: false }],
        })
      )
    );
  });

  it("loads an existing reference_target into the form for editing", async () => {
    const withReference = {
      ...RECHNUNG,
      attributes: [
        { name: "Betrag", type: "decimal", required: true },
        { name: "Hauptvertrag", type: "reference", required: false, reference_target: "folder" },
      ],
    };
    listObjectTypesMock.mockResolvedValue([withReference, PROJEKTORDNER]);
    updateObjectTypeMock.mockResolvedValue(withReference);
    renderObjectTypeEditor();
    await waitFor(() => expect(listObjectTypesMock).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getAllByText("Bearbeiten")[0]);

    expect((screen.getByLabelText("Referenzziel") as HTMLSelectElement).value).toBe("folder");
  });

  it("defines a computed attribute, checks its expression and saves it never required (P102-S4)", async () => {
    createObjectTypeMock.mockResolvedValue({ ...RECHNUNG, id: 99 });
    checkAttributeExpressionMock.mockResolvedValue({
      ok: true,
      error: null,
      value: "2026-12-13",
      values: { Eingangsdatum: "2026-11-29" },
    });
    renderObjectTypeEditor();
    await waitFor(() => expect(listObjectTypesMock).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Antrag" } });
    fireEvent.click(screen.getByText("Attribut hinzufügen"));
    fireEvent.click(screen.getByText("Attribut hinzufügen"));
    const [first, second] = screen.getAllByLabelText("Technischer Name");
    fireEvent.change(first, { target: { value: "Eingangsdatum" } });
    fireEvent.change(second, { target: { value: "Frist" } });
    const types = screen.getAllByLabelText("Typ");
    fireEvent.change(types[0], { target: { value: "date" } });
    fireEvent.change(types[1], { target: { value: "date" } });
    fireEvent.click(screen.getAllByLabelText("Pflichtfeld")[1]);
    fireEvent.click(screen.getAllByLabelText("Berechnet")[1]);
    expect(screen.getAllByLabelText("Pflichtfeld")[1]).toBeDisabled();

    // Saving without an expression is refused with the attribute named.
    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));
    expect(await screen.findByText(/„Frist“ braucht einen Ausdruck/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Ausdruck"), {
      target: { value: "Eingangsdatum + 14" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Prüfen" }));
    expect(await screen.findByText("Ergibt: 2026-12-13")).toBeInTheDocument();
    expect(screen.getByText("Mit Beispielwerten: Eingangsdatum = 2026-11-29")).toBeInTheDocument();
    expect(checkAttributeExpressionMock).toHaveBeenCalledWith("token-123", {
      attributes: [
        { name: "Eingangsdatum", type: "date", required: false },
        { name: "Frist", type: "date", required: false, computed: "Eingangsdatum + 14" },
      ],
      name: "Frist",
      type: "date",
      expression: "Eingangsdatum + 14",
    });

    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));
    await waitFor(() => expect(createObjectTypeMock).toHaveBeenCalled());
    expect(createObjectTypeMock.mock.calls[0][1].attributes).toEqual([
      { name: "Eingangsdatum", type: "date", required: false },
      { name: "Frist", type: "date", required: false, computed: "Eingangsdatum + 14" },
    ]);
  });

  it("loads a computed attribute's expression for editing and keeps it on save (P102-S4)", async () => {
    const withComputed = {
      ...RECHNUNG,
      attributes: [
        { name: "Betrag", type: "decimal", required: true },
        { name: "Brutto", type: "decimal", required: false, computed: "round(Betrag * 1.19, 2)" },
      ],
    };
    listObjectTypesMock.mockResolvedValue([withComputed, PROJEKTORDNER]);
    updateObjectTypeMock.mockResolvedValue(withComputed);
    checkAttributeExpressionMock.mockResolvedValue({
      ok: false,
      error: "Unbekanntes Attribut 'Betrg'",
      value: null,
      values: {},
    });
    renderObjectTypeEditor();
    await waitFor(() => expect(listObjectTypesMock).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getAllByText("Bearbeiten")[0]);

    expect((screen.getByLabelText("Ausdruck") as HTMLTextAreaElement).value).toBe(
      "round(Betrag * 1.19, 2)"
    );
    fireEvent.click(screen.getByRole("button", { name: "Prüfen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Unbekanntes Attribut 'Betrg'");
    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp speichern" }));
    await waitFor(() => expect(updateObjectTypeMock).toHaveBeenCalled());
    expect(updateObjectTypeMock.mock.calls[0][2].attributes[1]).toEqual({
      name: "Brutto",
      type: "decimal",
      required: false,
      computed: "round(Betrag * 1.19, 2)",
    });
  });

  it("persists an initial smart layout for all three purposes when a display label differs", async () => {
    createObjectTypeMock.mockResolvedValue({ id: 42 });
    putObjectTypeLayoutMock.mockResolvedValue({});
    renderObjectTypeEditor();
    await waitFor(() => expect(listObjectTypesMock).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Vertrag" } });
    fireEvent.click(screen.getByText("Attribut hinzufügen"));
    fireEvent.change(screen.getByLabelText("Technischer Name"), { target: { value: "Partner" } });
    fireEvent.change(screen.getByLabelText("Anzeigename"), {
      target: { value: "Vertragspartner" },
    });

    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));

    await waitFor(() => expect(putObjectTypeLayoutMock).toHaveBeenCalledTimes(3));
    expect(putObjectTypeLayoutMock).toHaveBeenCalledWith("token-123", 42, "display", {
      rows: [{ columns: [{ attribute: "Partner", label: "Vertragspartner", required: false }] }],
      responsiveBreakpointPx: 600,
    });
    expect(putObjectTypeLayoutMock).toHaveBeenCalledWith(
      "token-123",
      42,
      "search",
      expect.anything()
    );
    expect(putObjectTypeLayoutMock).toHaveBeenCalledWith(
      "token-123",
      42,
      "upload",
      expect.anything()
    );
  });

  it("shows an error and does not submit when an attribute has no technical name", async () => {
    renderObjectTypeEditor();
    await waitFor(() => expect(listObjectTypesMock).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Kaputt" } });
    fireEvent.click(screen.getByText("Attribut hinzufügen"));
    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/technischen Namen/);
    expect(createObjectTypeMock).not.toHaveBeenCalled();
  });

  // P88-S3: status transitions used to be missing from the update payload,
  // so every save from this editor wiped them on the server.
  it("loads an existing object type into the form for editing and preserves all rules on save", async () => {
    updateObjectTypeMock.mockResolvedValue({});
    renderObjectTypeEditor();
    await screen.findByText("Rechnung");

    const row = screen.getByText("Rechnung").closest("tr")!;
    fireEvent.click(within(row).getByText("Bearbeiten"));

    expect(await screen.findByRole("form", { name: "Objekttyp speichern" })).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveValue("Rechnung");
    expect(screen.getByLabelText("Name")).toBeDisabled();
    // Display label is not editable in edit mode (only relevant when creating, ADR 0014).
    expect(screen.queryByLabelText("Anzeigename")).not.toBeInTheDocument();

    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp speichern" }));

    await waitFor(() =>
      expect(updateObjectTypeMock).toHaveBeenCalledWith("token-123", 1, {
        attributes: [{ name: "Betrag", type: "decimal", required: true }],
        namingConstraints: { pattern: "{Betrag}" },
        conditions: [{ if: "Betrag > 10000", then: "require:Kostenstelle" }],
        statusTransitions: [{ from: "open", to: "closed", requiredAttributes: ["Betrag"] }],
        allowedParentTypes: null,
        icon: null,
        kennzeichenFormat: null,
        kennzeichenDisplayOverride: null,
        requiredSignatureLevel: null,
        defaultRetentionDays: null,
        deletionReasonRequiredOverride: null,
        defaultArchiveAfterDays: null,
        archiveEncryptionEnabled: false,
        classificationLevel: null,
        metadataMappings: [],
        officeProperties: [],
        einvoiceDefault: false,
        preservation: "off",
        structure: {
          allowedChildFolderTypes: null,
          allowedDocumentTypes: null,
          defaultChildFolderType: null,
          defaultDocumentType: null,
          childrenFromTemplateOnly: false,
        },
      })
    );
  });

  it("shows the icon field only for folder-applying types and lists allowed-parent-type options", async () => {
    const { container } = renderObjectTypeEditor();
    await screen.findByText("Rechnung");
    expect(screen.queryByLabelText("Icon")).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Gilt für"), { target: { value: "folder" } });
    expect(screen.getByLabelText("Icon")).toBeInTheDocument();

    const parentTypeGroup = container.querySelector(".checkbox-group") as HTMLElement;
    expect(
      within(parentTypeGroup).getByText("Direkt unter der Wurzel ($ROOT)")
    ).toBeInTheDocument();
    expect(within(parentTypeGroup).getByText("Projektordner")).toBeInTheDocument();
  });

  it("shows the kennzeichen fields only for document-applying types", async () => {
    renderObjectTypeEditor();
    await screen.findByText("Rechnung");
    expect(screen.getByLabelText("Kennzeichen-Format")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Gilt für"), { target: { value: "folder" } });
    expect(screen.queryByLabelText("Kennzeichen-Format")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Kennzeichen-Anzeige")).not.toBeInTheDocument();
  });

  it("submits a kennzeichen format and display override when creating a document type", async () => {
    createObjectTypeMock.mockResolvedValue({ ...RECHNUNG, id: 99 });
    renderObjectTypeEditor();
    await waitFor(() => expect(listObjectTypesMock).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Vertrag" } });
    fireEvent.change(screen.getByLabelText("Kennzeichen-Format"), {
      target: { value: "{YYYY}-{Laufende_Nummer}" },
    });
    fireEvent.change(screen.getByLabelText("Kennzeichen-Anzeige"), { target: { value: "true" } });

    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));

    await waitFor(() =>
      expect(createObjectTypeMock).toHaveBeenCalledWith(
        "token-123",
        expect.objectContaining({
          kennzeichenFormat: "{YYYY}-{Laufende_Nummer}",
          kennzeichenDisplayOverride: true,
        })
      )
    );
  });

  it("gives a folder type an Aktenzeichen format and requires an Aktenplan unit (P109-S6)", async () => {
    createObjectTypeMock.mockResolvedValue({ ...RECHNUNG, id: 98, applies_to: "folder" });
    renderObjectTypeEditor();
    await waitFor(() => expect(listObjectTypesMock).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByLabelText("Gilt für"), { target: { value: "folder" } });
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Sachakte" } });
    fireEvent.change(screen.getByLabelText("Aktenzeichen-Format"), {
      target: { value: "{Aktenplankennzeichen}-{YYYY}/{Laufende_Nummer}" },
    });
    fireEvent.click(screen.getByLabelText("Neue Akten verlangen eine Aktenplaneinheit"));
    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));
    await waitFor(() =>
      expect(createObjectTypeMock).toHaveBeenCalledWith(
        "token-123",
        expect.objectContaining({
          kennzeichenFormat: "{Aktenplankennzeichen}-{YYYY}/{Laufende_Nummer}",
          requiresAktenplanUnit: true,
        })
      )
    );
  });

  it("loads an existing kennzeichen format/override into the form for editing", async () => {
    listObjectTypesMock.mockResolvedValue([
      {
        ...RECHNUNG,
        kennzeichen_format: "{YYYY}-{Laufende_Nummer}",
        kennzeichen_display_override: false,
      },
      PROJEKTORDNER,
    ]);
    renderObjectTypeEditor();
    await screen.findByText("Rechnung");

    const row = screen.getByText("Rechnung").closest("tr")!;
    fireEvent.click(within(row).getByText("Bearbeiten"));

    expect(await screen.findByLabelText("Kennzeichen-Format")).toHaveValue(
      "{YYYY}-{Laufende_Nummer}"
    );
    expect(screen.getByLabelText("Kennzeichen-Anzeige")).toHaveValue("false");
  });

  it("deletes an object type", async () => {
    deleteObjectTypeMock.mockResolvedValue(undefined);
    renderObjectTypeEditor();

    await screen.findByText("Rechnung");
    const row = screen.getByText("Rechnung").closest("tr")!;
    fireEvent.click(within(row).getByText("Löschen"));

    await waitFor(() => expect(deleteObjectTypeMock).toHaveBeenCalledWith("token-123", 1));
  });

  it("shows retention fields for both document and folder types (5.2, P7-S1)", async () => {
    renderObjectTypeEditor();
    await screen.findByText("Rechnung");
    expect(screen.getByLabelText("Standard-Aufbewahrungsfrist (Tage)")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Gilt für"), { target: { value: "folder" } });
    // Unlike reference number/signature, the retention fields remain
    // visible for folder classes too.
    expect(screen.getByLabelText("Standard-Aufbewahrungsfrist (Tage)")).toBeInTheDocument();
    expect(screen.getByLabelText("Löschgrund-Pflicht")).toBeInTheDocument();
  });

  it("submits default_retention_days and deletion_reason_required_override when creating a type", async () => {
    createObjectTypeMock.mockResolvedValue({ ...RECHNUNG, id: 99 });
    renderObjectTypeEditor();
    await waitFor(() => expect(listObjectTypesMock).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Vertrag" } });
    fireEvent.change(screen.getByLabelText("Standard-Aufbewahrungsfrist (Tage)"), {
      target: { value: "90" },
    });
    fireEvent.change(screen.getByLabelText("Löschgrund-Pflicht"), { target: { value: "true" } });

    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));

    await waitFor(() =>
      expect(createObjectTypeMock).toHaveBeenCalledWith(
        "token-123",
        expect.objectContaining({
          defaultRetentionDays: 90,
          deletionReasonRequiredOverride: true,
        })
      )
    );
  });

  it("loads an existing retention default/override into the form for editing", async () => {
    listObjectTypesMock.mockResolvedValue([
      { ...RECHNUNG, default_retention_days: 30, deletion_reason_required_override: true },
      PROJEKTORDNER,
    ]);
    renderObjectTypeEditor();
    await screen.findByText("Rechnung");

    const row = screen.getByText("Rechnung").closest("tr")!;
    fireEvent.click(within(row).getByText("Bearbeiten"));

    expect(await screen.findByLabelText("Standard-Aufbewahrungsfrist (Tage)")).toHaveValue(30);
    expect(screen.getByLabelText("Löschgrund-Pflicht")).toHaveValue("true");
  });

  it("shows archival fields for both document and folder types (5.6, P7-S3)", async () => {
    renderObjectTypeEditor();
    await screen.findByText("Rechnung");
    expect(screen.getByLabelText("Aussonderung nach (Tage)")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Gilt für"), { target: { value: "folder" } });
    // Like the retention fields, the archival fields also apply to
    // folder classes.
    expect(screen.getByLabelText("Aussonderung nach (Tage)")).toBeInTheDocument();
    expect(screen.getByLabelText("Archiv-Kopie verschlüsseln")).toBeInTheDocument();
  });

  it("submits default_archive_after_days and archive_encryption_enabled when creating a type", async () => {
    createObjectTypeMock.mockResolvedValue({ ...RECHNUNG, id: 99 });
    renderObjectTypeEditor();
    await waitFor(() => expect(listObjectTypesMock).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Vertrag" } });
    fireEvent.change(screen.getByLabelText("Aussonderung nach (Tage)"), {
      target: { value: "365" },
    });
    fireEvent.click(screen.getByLabelText("Archiv-Kopie verschlüsseln"));

    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));

    await waitFor(() =>
      expect(createObjectTypeMock).toHaveBeenCalledWith(
        "token-123",
        expect.objectContaining({
          defaultArchiveAfterDays: 365,
          archiveEncryptionEnabled: true,
        })
      )
    );
  });

  it("loads an existing archival default/encryption flag into the form for editing", async () => {
    listObjectTypesMock.mockResolvedValue([
      { ...RECHNUNG, default_archive_after_days: 400, archive_encryption_enabled: true },
      PROJEKTORDNER,
    ]);
    renderObjectTypeEditor();
    await screen.findByText("Rechnung");

    const row = screen.getByText("Rechnung").closest("tr")!;
    fireEvent.click(within(row).getByText("Bearbeiten"));

    expect(await screen.findByLabelText("Aussonderung nach (Tage)")).toHaveValue(400);
    expect(screen.getByLabelText("Archiv-Kopie verschlüsseln")).toBeChecked();
  });

  it("shows the Verschlusssachen-Einstufung select only for document-applying types and submits it", async () => {
    createObjectTypeMock.mockResolvedValue({ ...RECHNUNG, id: 99 });
    renderObjectTypeEditor();
    await screen.findByText("Rechnung");
    expect(screen.getByLabelText("Verschlusssachen-Einstufung")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Gilt für"), { target: { value: "folder" } });
    expect(screen.queryByLabelText("Verschlusssachen-Einstufung")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Gilt für"), { target: { value: "document" } });

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Vertrag" } });
    fireEvent.change(screen.getByLabelText("Verschlusssachen-Einstufung"), {
      target: { value: "VS-VERTRAULICH" },
    });
    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));

    await waitFor(() =>
      expect(createObjectTypeMock).toHaveBeenCalledWith(
        "token-123",
        expect.objectContaining({ classificationLevel: "VS-VERTRAULICH" })
      )
    );
  });

  it("loads an existing Verschlusssachen-Einstufung into the form for editing", async () => {
    listObjectTypesMock.mockResolvedValue([
      { ...RECHNUNG, classification_level: "GEHEIM" },
      PROJEKTORDNER,
    ]);
    renderObjectTypeEditor();
    await screen.findByText("Rechnung");

    const row = screen.getByText("Rechnung").closest("tr")!;
    fireEvent.click(within(row).getByText("Bearbeiten"));

    expect(await screen.findByLabelText("Verschlusssachen-Einstufung")).toHaveValue("GEHEIM");
  });
  it("maps e-invoice fields by kind and marks the e-invoice type (P103-S2, ADR 0280)", async () => {
    updateObjectTypeMock.mockResolvedValue({});
    listObjectTypesMock.mockResolvedValue([
      {
        ...RECHNUNG,
        attributes: [
          { name: "Betrag", type: "decimal" },
          { name: "Betreff", type: "string" },
          { name: "Belegdatum", type: "date" },
        ],
        metadata_mappings: [],
      },
      PROJEKTORDNER,
    ]);
    renderObjectTypeEditor();
    await screen.findByText("Rechnung");
    fireEvent.click(within(screen.getByText("Rechnung").closest("tr")!).getByText("Bearbeiten"));

    const checkboxEl = await screen.findByLabelText("Typ für erkannte E-Rechnungen");
    expect(checkboxEl).not.toBeChecked();
    fireEvent.click(checkboxEl);

    fireEvent.click(screen.getByRole("button", { name: "Zuordnung hinzufügen" }));
    const row = screen.getByRole("listitem", { name: "Zuordnung 1" });
    const source = within(row).getByLabelText("Quelle");
    expect(within(source).getByRole("option", { name: "Bruttobetrag" })).toBeInTheDocument();
    fireEvent.change(source, { target: { value: "einvoice.gross_amount" } });
    // An amount fills a decimal or a text attribute, never a date.
    const targets = within(within(row).getByLabelText("Attribut"))
      .getAllByRole("option")
      .map((o) => o.textContent);
    expect(targets).toEqual(["Bitte wählen", "Betrag", "Betreff"]);
    fireEvent.change(within(row).getByLabelText("Attribut"), { target: { value: "Betrag" } });

    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp speichern" }));
    await waitFor(() =>
      expect(updateObjectTypeMock).toHaveBeenCalledWith(
        "token-123",
        1,
        expect.objectContaining({
          einvoiceDefault: true,
          metadataMappings: [
            { source: "einvoice.gross_amount", attribute: "Betrag", overwrite: "if_empty" },
          ],
        })
      )
    );
  });

  it("loads and saves the TR-ESOR preservation mode (P104-S2, ADR 0279)", async () => {
    updateObjectTypeMock.mockResolvedValue({});
    listObjectTypesMock.mockResolvedValue([
      { ...RECHNUNG, preservation: "on_registration" },
      PROJEKTORDNER,
    ]);
    renderObjectTypeEditor();
    await screen.findByText("Rechnung");
    fireEvent.click(within(screen.getByText("Rechnung").closest("tr")!).getByText("Bearbeiten"));

    const select = await screen.findByLabelText("Beweiswerterhaltende Archivierung (TR-ESOR)");
    expect(select).toHaveValue("on_registration");
    fireEvent.change(select, { target: { value: "on_close" } });
    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp speichern" }));
    await waitFor(() =>
      expect(updateObjectTypeMock).toHaveBeenCalledWith(
        "token-123",
        1,
        expect.objectContaining({ preservation: "on_close" })
      )
    );
  });

  it("edits embedded-metadata mappings and keeps them on save (P90-S5, ADR 0258)", async () => {
    updateObjectTypeMock.mockResolvedValue({});
    listObjectTypesMock.mockResolvedValue([
      {
        ...RECHNUNG,
        attributes: [
          { name: "Betrag", type: "decimal", required: true },
          { name: "Betreff", type: "string" },
          { name: "Belegdatum", type: "date" },
        ],
        metadata_mappings: [{ source: "title", attribute: "Betreff", overwrite: "if_empty" }],
      },
      PROJEKTORDNER,
    ]);
    renderObjectTypeEditor();
    await screen.findByText("Rechnung");
    fireEvent.click(within(screen.getByText("Rechnung").closest("tr")!).getByText("Bearbeiten"));

    const first = await screen.findByRole("listitem", { name: "Zuordnung 1" });
    expect(within(first).getByLabelText("Quelle")).toHaveValue("title");
    expect(within(first).getByLabelText("Attribut")).toHaveValue("Betreff");

    fireEvent.click(screen.getByRole("button", { name: "Zuordnung hinzufügen" }));
    const second = screen.getByRole("listitem", { name: "Zuordnung 2" });
    fireEvent.change(within(second).getByLabelText("Quelle"), { target: { value: "created" } });
    // A date property offers text and date attributes, never a number.
    const targets = within(within(second).getByLabelText("Attribut"))
      .getAllByRole("option")
      .map((o) => o.textContent);
    expect(targets).toEqual(["Bitte wählen", "Betreff", "Belegdatum"]);
    fireEvent.change(within(second).getByLabelText("Attribut"), {
      target: { value: "Belegdatum" },
    });
    fireEvent.change(within(second).getByLabelText("Übernahme"), { target: { value: "always" } });

    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp speichern" }));
    await waitFor(() =>
      expect(updateObjectTypeMock).toHaveBeenCalledWith(
        "token-123",
        1,
        expect.objectContaining({
          metadataMappings: [
            { source: "title", attribute: "Betreff", overwrite: "if_empty" },
            { source: "created", attribute: "Belegdatum", overwrite: "always" },
          ],
        })
      )
    );
  });

  it("names a duplicate or incomplete mapping instead of submitting", async () => {
    renderObjectTypeEditor();
    await waitFor(() => expect(listObjectTypesMock).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Bescheid" } });
    fireEvent.click(screen.getByText("Attribut hinzufügen"));
    fireEvent.change(screen.getByLabelText("Technischer Name"), { target: { value: "Betreff" } });
    fireEvent.click(screen.getByRole("button", { name: "Zuordnung hinzufügen" }));

    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Zuordnung 1: bitte ein Attribut wählen."
    );

    const rowOne = screen.getByRole("listitem", { name: "Zuordnung 1" });
    fireEvent.change(within(rowOne).getByLabelText("Attribut"), { target: { value: "Betreff" } });
    fireEvent.click(screen.getByRole("button", { name: "Zuordnung hinzufügen" }));
    const rowTwo = screen.getByRole("listitem", { name: "Zuordnung 2" });
    fireEvent.change(within(rowTwo).getByLabelText("Quelle"), { target: { value: "subject" } });
    fireEvent.change(within(rowTwo).getByLabelText("Attribut"), { target: { value: "Betreff" } });

    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp anlegen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Zuordnung 2: „Betreff“ ist schon einer anderen Eigenschaft zugeordnet."
    );
    expect(createObjectTypeMock).not.toHaveBeenCalled();
  });

  it("edits Office properties and names a duplicate name (P108-S7, ADR 0292)", async () => {
    updateObjectTypeMock.mockResolvedValue({});
    listObjectTypesMock.mockResolvedValue([
      {
        ...RECHNUNG,
        attributes: [...RECHNUNG.attributes, { name: "Betreff", type: "string" }],
        office_properties: [{ field: "kennzeichen" }],
      },
      PROJEKTORDNER,
    ]);
    renderObjectTypeEditor();
    await screen.findByText("Rechnung");
    fireEvent.click(within(screen.getByText("Rechnung").closest("tr")!).getByText("Bearbeiten"));

    const first = await screen.findByRole("listitem", { name: "Office-Eigenschaft 1" });
    expect(within(first).getByLabelText("Feld")).toHaveValue("kennzeichen");
    expect(within(first).getByLabelText("Name in der Datei")).toHaveAttribute(
      "placeholder",
      "OGDoc.Kennzeichen"
    );
    fireEvent.click(screen.getByRole("button", { name: "Eigenschaft hinzufügen" }));
    const second = screen.getByRole("listitem", { name: "Office-Eigenschaft 2" });
    fireEvent.change(within(second).getByLabelText("Feld"), { target: { value: "attr:Betreff" } });
    fireEvent.change(within(second).getByLabelText("Name in der Datei"), {
      target: { value: "OGDoc.Kennzeichen" },
    });
    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp speichern" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Office-Eigenschaft 2: Name OGDoc.Kennzeichen ist mehrfach vergeben"
    );
    expect(updateObjectTypeMock).not.toHaveBeenCalled();

    fireEvent.change(within(second).getByLabelText("Name in der Datei"), {
      target: { value: " Betreff " },
    });
    fireEvent.submit(screen.getByRole("form", { name: "Objekttyp speichern" }));
    await waitFor(() =>
      expect(updateObjectTypeMock).toHaveBeenCalledWith(
        "token-123",
        1,
        expect.objectContaining({
          officeProperties: [
            { field: "kennzeichen" },
            { field: "attr:Betreff", property: "Betreff" },
          ],
        })
      )
    );
  });

  it("hides the Office properties for folder types", async () => {
    renderObjectTypeEditor();
    await screen.findByText("Rechnung");
    expect(screen.getByText("Office-Eigenschaften")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Gilt für"), { target: { value: "folder" } });
    expect(screen.queryByText("Office-Eigenschaften")).not.toBeInTheDocument();
  });

  it("hides the mapping editor for folder types", async () => {
    renderObjectTypeEditor();
    await screen.findByText("Rechnung");
    expect(screen.getByText("Metadaten aus Dateien übernehmen")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Gilt für"), { target: { value: "folder" } });
    expect(screen.queryByText("Metadaten aus Dateien übernehmen")).not.toBeInTheDocument();
  });
});
