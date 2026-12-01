import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DirectorySettings } from "@/components/DirectorySettings";
import { I18nProvider } from "@/i18n";

const getDirectoryConfigMock = vi.fn();
const getDirectoryStatusMock = vi.fn();
const putDirectoryConfigMock = vi.fn();
const testDirectoryConfigMock = vi.fn();
const syncDirectoryMock = vi.fn();

vi.mock("@/lib/api", () => ({
  getDirectoryConfig: (...args: unknown[]) => getDirectoryConfigMock(...args),
  getDirectoryStatus: (...args: unknown[]) => getDirectoryStatusMock(...args),
  putDirectoryConfig: (...args: unknown[]) => putDirectoryConfigMock(...args),
  testDirectoryConfig: (...args: unknown[]) => testDirectoryConfigMock(...args),
  syncDirectory: (...args: unknown[]) => syncDirectoryMock(...args),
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

const CONFIG = {
  enabled: true,
  connection_url: "ldaps://dc1.ogdoc.test",
  vendor: "ad",
  start_tls: false,
  allow_insecure: false,
  bind_dn: "svc-ogdoc@ogdoc.test",
  has_bind_password: true,
  users_dn: "OU=Users,OU=OGDoc,DC=ogdoc,DC=test",
  user_filter: null,
  username_attribute: "sAMAccountName",
  groups_enabled: true,
  groups_dn: "OU=Groups,OU=OGDoc,DC=ogdoc,DC=test",
  group_filter: null,
  groups_mirror: false,
  groups_allow: [],
  kerberos_enabled: false,
  kerberos_realm: null,
  kerberos_server_principal: null,
  kerberos_keytab: null,
  full_sync_seconds: 86400,
  changed_sync_seconds: 300,
  configured: true,
  updated_at: "2026-12-01T10:00:00Z",
  updated_by: "users-admin",
};

const STATUS = {
  enabled: true,
  configured: true,
  last_sync: {
    mode: "full",
    at: "2026-12-01T10:05:00Z",
    users: { added: 5, updated: 0, failed: 0 },
    groups: { added: 0, updated: 3, failed: 0 },
  },
  last_reconcile: { at: "2026-12-01T10:05:01Z", seen: 5, locked: [], unlocked: [] },
  last_error: null,
  users: 5,
  locked: 1,
  locked_users: [
    { id: "u-emil", username: "emil.ehemalig", reason: "disabled", since: "2026-12-01T10:05:01Z" },
  ],
};

function renderIt() {
  return render(
    <I18nProvider>
      <DirectorySettings />
    </I18nProvider>
  );
}

describe("DirectorySettings", () => {
  beforeEach(() => {
    for (const mock of [
      getDirectoryConfigMock,
      getDirectoryStatusMock,
      putDirectoryConfigMock,
      testDirectoryConfigMock,
      syncDirectoryMock,
    ]) {
      mock.mockReset();
    }
    getDirectoryConfigMock.mockResolvedValue(CONFIG);
    getDirectoryStatusMock.mockResolvedValue(STATUS);
  });

  it("shows the configuration, the sync state and the locked accounts", async () => {
    renderIt();
    expect(await screen.findByDisplayValue("ldaps://dc1.ogdoc.test")).toBeInTheDocument();
    expect(screen.getByDisplayValue("5")).toBeInTheDocument(); // minutes
    expect(screen.getByDisplayValue("24")).toBeInTheDocument(); // hours
    expect(screen.getByText("5 aus dem Verzeichnis, davon 1 gesperrt")).toBeInTheDocument();
    expect(screen.getByText("emil.ehemalig")).toBeInTheDocument();
    expect(screen.getByText(/im Verzeichnis deaktiviert ·/)).toBeInTheDocument();
    // The password stays write-only.
    const password = screen.getByLabelText("Passwort des Dienstkontos") as HTMLInputElement;
    expect(password.value).toBe("");
    expect(password.placeholder).toContain("gespeichert");
  });

  it("saves with the stored password kept and converts the intervals to seconds", async () => {
    putDirectoryConfigMock.mockResolvedValue({
      status: "applied",
      config: CONFIG,
      approval_request_id: null,
    });
    renderIt();
    const minutes = await screen.findByDisplayValue("5");
    fireEvent.change(minutes, { target: { value: "10" } });
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(putDirectoryConfigMock).toHaveBeenCalled());
    const sent = putDirectoryConfigMock.mock.calls[0][1];
    expect(sent.bind_password).toBeNull();
    expect(sent.changed_sync_seconds).toBe(600);
    expect(sent.full_sync_seconds).toBe(86400);
    expect(await screen.findByText("Gespeichert und an Keycloak übergeben.")).toBeInTheDocument();
  });

  it("reports a pending four-eyes approval", async () => {
    putDirectoryConfigMock.mockResolvedValue({
      status: "pending_approval",
      config: null,
      approval_request_id: "r1",
    });
    renderIt();
    await screen.findByDisplayValue("ldaps://dc1.ogdoc.test");
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText(/wartet auf die Freigabe/)).toBeInTheDocument();
  });

  it("tests the form's values and shows a refusal", async () => {
    const { ApiError } = await import("@/lib/api");
    testDirectoryConfigMock.mockRejectedValue(
      new ApiError(502, "Verbindung oder Anmeldung abgelehnt: AuthenticationFailure")
    );
    renderIt();
    const password = await screen.findByLabelText("Passwort des Dienstkontos");
    fireEvent.change(password, { target: { value: "falsch" } });
    fireEvent.click(screen.getByRole("button", { name: "Verbindung testen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("AuthenticationFailure");
    expect(testDirectoryConfigMock.mock.calls[0][1].bind_password).toBe("falsch");
  });

  it("syncs now and reloads the status", async () => {
    syncDirectoryMock.mockResolvedValue(undefined);
    renderIt();
    fireEvent.click(await screen.findByRole("button", { name: "Vollständig abgleichen" }));
    await waitFor(() => expect(syncDirectoryMock).toHaveBeenCalledWith("token-123", "full"));
    expect(await screen.findByText("Abgleich ausgeführt.")).toBeInTheDocument();
    expect(getDirectoryStatusMock).toHaveBeenCalledTimes(2);
  });

  it("switches the group mirror on with an allow-list", async () => {
    putDirectoryConfigMock.mockResolvedValue({
      status: "applied",
      config: CONFIG,
      approval_request_id: null,
    });
    renderIt();
    fireEvent.click(await screen.findByLabelText(/Verzeichnisgruppen als OG-Doc-Gruppen/));
    fireEvent.change(screen.getByLabelText(/Nur diese Gruppen/), {
      target: { value: "Bauamt\n Amt-* \n\n" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(putDirectoryConfigMock).toHaveBeenCalled());
    const sent = putDirectoryConfigMock.mock.calls[0][1];
    expect(sent.groups_mirror).toBe(true);
    expect(sent.groups_allow).toEqual(["Bauamt", "Amt-*"]);
  });

  it("switches Kerberos on with realm, principal and keytab (P105-S11)", async () => {
    putDirectoryConfigMock.mockResolvedValue({
      status: "applied",
      config: CONFIG,
      approval_request_id: null,
    });
    renderIt();
    fireEvent.click(await screen.findByLabelText(/ohne Passwort anmelden/));
    fireEvent.change(screen.getByLabelText("Kerberos-Realm"), { target: { value: "OGDOC.TEST" } });
    fireEvent.change(screen.getByLabelText("Dienst-Principal von Keycloak"), {
      target: { value: "HTTP/localhost@OGDOC.TEST" },
    });
    fireEvent.change(screen.getByLabelText(/Keytab-Datei/), {
      target: { value: "/opt/keycloak/kerberos/keycloak.keytab" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(putDirectoryConfigMock).toHaveBeenCalled());
    const sent = putDirectoryConfigMock.mock.calls[0][1];
    expect(sent.kerberos_enabled).toBe(true);
    expect(sent.kerberos_server_principal).toBe("HTTP/localhost@OGDOC.TEST");
    expect(sent.kerberos_keytab).toBe("/opt/keycloak/kerberos/keycloak.keytab");
  });
});
