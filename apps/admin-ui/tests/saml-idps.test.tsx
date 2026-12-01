import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SamlIdps } from "@/components/SamlIdps";
import { I18nProvider } from "@/i18n";

const listSamlIdpsMock = vi.fn();
const putSamlIdpMock = vi.fn();
const deleteSamlIdpMock = vi.fn();

vi.mock("@/lib/api", () => ({
  listSamlIdps: (...args: unknown[]) => listSamlIdpsMock(...args),
  putSamlIdp: (...args: unknown[]) => putSamlIdpMock(...args),
  deleteSamlIdp: (...args: unknown[]) => deleteSamlIdpMock(...args),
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
      permissions: ["admin.user_management"],
      accessToken: "token-123",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

const IDP = {
  alias: "test-idp",
  display_name: "Test-IdP",
  enabled: true,
  hide_on_login: false,
  metadata_url: "http://localhost:8080/realms/ogdoc-idp/protocol/saml/descriptor",
  has_metadata_xml: false,
  name_id_format: "unspecified",
  principal_attribute: null,
  email_attribute: "email",
  first_name_attribute: "givenName",
  last_name_attribute: "surname",
  groups_attribute: "groups",
  groups: ["Extern"],
  want_assertions_signed: true,
  link_existing: true,
  idp_entity_id: "http://localhost:8080/realms/ogdoc-idp",
  sso_url: "http://localhost:8080/realms/ogdoc-idp/protocol/saml",
  imported_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
  updated_by: "users-admin",
  sp: {
    entity_id: "http://localhost:8080/realms/dms",
    acs_url: "http://localhost:8080/realms/dms/broker/test-idp/endpoint",
    metadata_url: "http://localhost:8080/realms/dms/broker/test-idp/endpoint/descriptor",
  },
};

function renderIt() {
  return render(
    <I18nProvider>
      <SamlIdps />
    </I18nProvider>
  );
}

describe("SamlIdps", () => {
  beforeEach(() => {
    listSamlIdpsMock.mockReset();
    putSamlIdpMock.mockReset();
    deleteSamlIdpMock.mockReset();
    listSamlIdpsMock.mockResolvedValue([IDP]);
  });

  it("shows an IdP with what its operator needs from OG Doc", async () => {
    renderIt();
    const card = await screen.findByRole("region", { name: "Test-IdP" });
    expect(within(card).getByText(IDP.sp.acs_url)).toBeInTheDocument();
    expect(within(card).getByText(IDP.sso_url)).toBeInTheDocument();
    expect(within(card).getByText("Extern")).toBeInTheDocument();
    expect(within(card).getByText(/vorhandenes Konto verknüpfen/)).toBeInTheDocument();
  });

  it("adds an IdP from pasted XML with groups", async () => {
    listSamlIdpsMock.mockResolvedValue([]);
    putSamlIdpMock.mockResolvedValue({ status: "applied", idp: IDP, approval_request_id: null });
    renderIt();
    fireEvent.click(await screen.findByRole("button", { name: "Anmeldedienst hinzufügen" }));
    fireEvent.change(screen.getByLabelText("Kürzel (in Adressen)"), { target: { value: "ADFS" } });
    fireEvent.change(screen.getByLabelText(/Anzeigename/), { target: { value: "ADFS Stadt" } });
    fireEvent.click(screen.getByLabelText("als XML einfügen"));
    fireEvent.change(screen.getByLabelText("Metadaten (XML)"), {
      target: { value: "<EntityDescriptor/>" },
    });
    fireEvent.change(screen.getByLabelText(/Diese Gruppen übernehmen/), {
      target: { value: "Extern\n\n Projekt " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(putSamlIdpMock).toHaveBeenCalled());
    const [, alias, sent] = putSamlIdpMock.mock.calls[0];
    expect(alias).toBe("adfs");
    expect(sent.metadata_url).toBeNull();
    expect(sent.metadata_xml).toBe("<EntityDescriptor/>");
    expect(sent.groups).toEqual(["Extern", "Projekt"]);
    expect(await screen.findByText("Gespeichert und an Keycloak übergeben.")).toBeInTheDocument();
  });

  it("shows a refusal and a pending approval", async () => {
    const { ApiError } = await import("@/lib/api");
    putSamlIdpMock.mockRejectedValueOnce(
      new ApiError(422, "Diese Gruppen kommen aus dem Verzeichnis und werden dort gepflegt: Bauamt")
    );
    putSamlIdpMock.mockResolvedValueOnce({
      status: "pending_approval",
      idp: null,
      approval_request_id: "r",
    });
    renderIt();
    fireEvent.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Bauamt");
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText(/wartet auf die Freigabe/)).toBeInTheDocument();
    expect(putSamlIdpMock.mock.calls[0][1]).toBe("test-idp");
  });

  it("deletes after confirmation", async () => {
    deleteSamlIdpMock.mockResolvedValue(undefined);
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderIt();
    fireEvent.click(await screen.findByRole("button", { name: "Löschen" }));
    await waitFor(() => expect(deleteSamlIdpMock).toHaveBeenCalledWith("token-123", "test-idp"));
  });
});
