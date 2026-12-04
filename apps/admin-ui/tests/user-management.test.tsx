import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { UserManagement } from "@/components/UserManagement";
import { I18nProvider } from "@/i18n";

function renderUserManagement() {
  return render(
    <I18nProvider>
      <UserManagement />
    </I18nProvider>
  );
}

const listUsersMock = vi.fn();
const listRolesMock = vi.fn();
const listRoleAssignmentsMock = vi.fn();
const createUserMock = vi.fn();
const deleteUserMock = vi.fn();
const resetUserPasswordMock = vi.fn();
const createRoleMock = vi.fn();
const createRoleAssignmentMock = vi.fn();
const deleteRoleAssignmentMock = vi.fn();
const listGroupsMock = vi.fn();
const createGroupMock = vi.fn();
const deleteGroupMock = vi.fn();
const setGroupOrgUnitMock = vi.fn();
const listGroupMembersMock = vi.fn();
const addGroupMemberMock = vi.fn();
const removeGroupMemberMock = vi.fn();
const listSupervisorAssignmentsMock = vi.fn();
const createSupervisorAssignmentMock = vi.fn();
const deleteSupervisorAssignmentMock = vi.fn();
const getSupervisorChainMock = vi.fn();

vi.mock("@/lib/api", () => ({
  // P105-S47: admitting a person of another tenant has its own test file.
  getTenantMode: async () => ({ tenant: null }),
  joinUser: async () => undefined,
  // P88-S4b: the realm-role section has its own test file.
  listRealmRoles: async () => [],
  listRealmRoleMembers: async () => [],
  assignRealmRole: async () => undefined,
  unassignRealmRole: async () => undefined,
  listUsers: (...args: unknown[]) => listUsersMock(...args),
  listRoles: (...args: unknown[]) => listRolesMock(...args),
  listRoleAssignments: (...args: unknown[]) => listRoleAssignmentsMock(...args),
  createUser: (...args: unknown[]) => createUserMock(...args),
  deleteUser: (...args: unknown[]) => deleteUserMock(...args),
  resetUserPassword: (...args: unknown[]) => resetUserPasswordMock(...args),
  createRole: (...args: unknown[]) => createRoleMock(...args),
  createRoleAssignment: (...args: unknown[]) => createRoleAssignmentMock(...args),
  deleteRoleAssignment: (...args: unknown[]) => deleteRoleAssignmentMock(...args),
  listGroups: (...args: unknown[]) => listGroupsMock(...args),
  createGroup: (...args: unknown[]) => createGroupMock(...args),
  deleteGroup: (...args: unknown[]) => deleteGroupMock(...args),
  setGroupOrgUnit: (...args: unknown[]) => setGroupOrgUnitMock(...args),
  listGroupMembers: (...args: unknown[]) => listGroupMembersMock(...args),
  addGroupMember: (...args: unknown[]) => addGroupMemberMock(...args),
  removeGroupMember: (...args: unknown[]) => removeGroupMemberMock(...args),
  listSupervisorAssignments: (...args: unknown[]) => listSupervisorAssignmentsMock(...args),
  createSupervisorAssignment: (...args: unknown[]) => createSupervisorAssignmentMock(...args),
  deleteSupervisorAssignment: (...args: unknown[]) => deleteSupervisorAssignmentMock(...args),
  getSupervisorChain: (...args: unknown[]) => getSupervisorChainMock(...args),
  lookupUserById: async (_token: string, id: string) => ({ id, username: `name-of-${id}` }),
  lookupUserByUsername: async () => {
    throw new Error("not found");
  },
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

describe("UserManagement", () => {
  beforeEach(() => {
    listUsersMock.mockReset();
    listRolesMock.mockReset();
    listRoleAssignmentsMock.mockReset();
    createUserMock.mockReset();
    deleteUserMock.mockReset();
    resetUserPasswordMock.mockReset();
    createRoleMock.mockReset();
    createRoleAssignmentMock.mockReset();
    deleteRoleAssignmentMock.mockReset();
    listGroupsMock.mockReset();
    createGroupMock.mockReset();
    deleteGroupMock.mockReset();
    setGroupOrgUnitMock.mockReset();
    listGroupMembersMock.mockReset();
    addGroupMemberMock.mockReset();
    removeGroupMemberMock.mockReset();
    listSupervisorAssignmentsMock.mockReset();
    createSupervisorAssignmentMock.mockReset();
    deleteSupervisorAssignmentMock.mockReset();
    getSupervisorChainMock.mockReset();

    listUsersMock.mockResolvedValue([
      { id: "u1", username: "alice", email: "alice@example.com", enabled: true, first_name: "Alice", last_name: "A" },
    ]);
    listRolesMock.mockResolvedValue([
      { id: 1, name: "Viewer", description: "", permissions: ["read"] },
    ]);
    listRoleAssignmentsMock.mockResolvedValue([
      { id: 10, principal_type: "user", principal_id: "carol", role_id: 1, resource_id: "root" },
    ]);
    listGroupsMock.mockResolvedValue([]);
    listSupervisorAssignmentsMock.mockResolvedValue([]);
  });

  it("lists users, roles and assignments", async () => {
    renderUserManagement();

    expect(await screen.findByText("alice")).toBeInTheDocument();
    expect(screen.getAllByText("Viewer").length).toBeGreaterThan(0);
    expect(screen.getAllByText("root").length).toBeGreaterThan(0);
  });

  it("resolves a group principal's name in the assignments table (Phase 78 Session 3)", async () => {
    listGroupsMock.mockResolvedValue([
      { id: "g1", name: "Poststelle", description: "", created_at: "", is_org_unit: false },
    ]);
    listRoleAssignmentsMock.mockResolvedValue([
      { id: 20, principal_type: "group", principal_id: "g1", role_id: 1, resource_id: "root" },
    ]);
    renderUserManagement();

    // "Poststelle" legitimately appears twice - once in the Groups section's
    // own list, once resolved into the assignments table - so scope the
    // lookup to the row that also carries the "Gruppe" type cell.
    const matches = await screen.findAllByText("Poststelle");
    const row = matches.map((el) => el.closest("tr")).find((tr) => tr && within(tr).queryByText("Gruppe"));
    expect(row).toBeTruthy();
  });

  it("shows a directory group read-only (P105-S9)", async () => {
    listGroupsMock.mockResolvedValue([
      {
        id: "g-dir",
        name: "Bauamt",
        description: "Aus dem Verzeichnis",
        created_at: "",
        is_org_unit: false,
        source: "directory",
        external_id: "J/x1",
        in_directory: false,
      },
    ]);
    listGroupMembersMock.mockResolvedValue([]);
    renderUserManagement();

    const name = await screen.findByText("Bauamt");
    const row = name.closest("tr")!;
    expect(within(row).getByText("Verzeichnis")).toBeInTheDocument();
    expect(within(row).getByText("nicht mehr im Verzeichnis")).toBeInTheDocument();
    expect(within(row).queryByText("Löschen")).toBeNull();
    fireEvent.click(within(row).getByText("Mitglieder anzeigen"));
    expect(await screen.findByText(/pflegt das Verzeichnis/)).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Mitglied hinzufügen" })).toBeNull();
  });

  it("creates a user and reloads the list", async () => {
    createUserMock.mockResolvedValue({});
    renderUserManagement();
    await waitFor(() => expect(listUsersMock).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText("Benutzername"), { target: { value: "bob" } });
    fireEvent.change(screen.getByLabelText("E-Mail"), { target: { value: "bob@example.com" } });
    fireEvent.change(screen.getByLabelText("Passwort"), { target: { value: "secret123" } });
    fireEvent.change(screen.getByLabelText("Vorname"), { target: { value: "Bob" } });
    fireEvent.change(screen.getByLabelText("Nachname"), { target: { value: "B" } });
    fireEvent.submit(screen.getByRole("form", { name: "Konto anlegen" }));

    await waitFor(() => expect(createUserMock).toHaveBeenCalledWith("token-123", {
      username: "bob",
      email: "bob@example.com",
      password: "secret123",
      firstName: "Bob",
      lastName: "B",
    }));
    await waitFor(() => expect(listUsersMock).toHaveBeenCalledTimes(2));
  });

  it("deletes a user", async () => {
    deleteUserMock.mockResolvedValue(undefined);
    renderUserManagement();

    await screen.findByText("alice");
    fireEvent.click(screen.getByText("Löschen"));

    await waitFor(() => expect(deleteUserMock).toHaveBeenCalledWith("token-123", "u1"));
  });

  it("resets a user's password, temporary by default (P98-S3)", async () => {
    resetUserPasswordMock.mockResolvedValue(undefined);
    renderUserManagement();
    await screen.findByText("alice");

    fireEvent.click(screen.getByRole("button", { name: "Passwort von alice zurücksetzen" }));
    fireEvent.change(screen.getByLabelText("Neues Passwort (mind. 8 Zeichen)"), {
      target: { value: "Neu-2026-pw" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Setzen" }));

    await waitFor(() =>
      expect(resetUserPasswordMock).toHaveBeenCalledWith("token-123", "u1", "Neu-2026-pw", true)
    );
    expect(await screen.findByRole("status")).toHaveTextContent("Temporäres Passwort gesetzt");
    expect(screen.queryByLabelText("Neues Passwort (mind. 8 Zeichen)")).not.toBeInTheDocument();
  });

  it("shows the server's refusal at the account (P98-S3)", async () => {
    const { ApiError } = await import("@/lib/api");
    resetUserPasswordMock.mockRejectedValue(
      new ApiError(403, "Das Zielkonto hat Rechte, die Sie nicht haben (admin.monitoring)")
    );
    renderUserManagement();
    await screen.findByText("alice");

    fireEvent.click(screen.getByRole("button", { name: "Passwort von alice zurücksetzen" }));
    fireEvent.change(screen.getByLabelText("Neues Passwort (mind. 8 Zeichen)"), {
      target: { value: "Neu-2026-pw" },
    });
    fireEvent.click(screen.getByLabelText("Dauerhaft (muss beim nächsten Login nicht geändert werden)"));
    fireEvent.click(screen.getByRole("button", { name: "Setzen" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("admin.monitoring");
    expect(resetUserPasswordMock).toHaveBeenCalledWith("token-123", "u1", "Neu-2026-pw", false);
  });

  it("removes a role assignment", async () => {
    deleteRoleAssignmentMock.mockResolvedValue(undefined);
    renderUserManagement();

    await screen.findByText("Entfernen");
    fireEvent.click(screen.getByText("Entfernen"));

    await waitFor(() => expect(deleteRoleAssignmentMock).toHaveBeenCalledWith("token-123", 10));
  });

  it("creates a role and reloads the list", async () => {
    createRoleMock.mockResolvedValue({
      status: "created",
      role: { id: 2, name: "Editor", description: "", permissions: ["write"] },
      approval_request_id: null,
    });
    renderUserManagement();
    await waitFor(() => expect(listRolesMock).toHaveBeenCalledTimes(1));

    const form = screen.getByRole("form", { name: "Rolle anlegen" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "Editor" } });
    fireEvent.change(within(form).getByLabelText("Rechte (kommagetrennt)"), {
      target: { value: "write" },
    });
    fireEvent.submit(form);

    await waitFor(() =>
      expect(createRoleMock).toHaveBeenCalledWith("token-123", {
        name: "Editor",
        description: "",
        permissions: ["write"],
      })
    );
    await waitFor(() => expect(listRolesMock).toHaveBeenCalledTimes(2));
    expect(
      screen.queryByText(
        "Vier-Augen-Prinzip aktiv - die neue Rolle wartet auf Genehmigung durch eine zweite Person, bevor sie angelegt wird."
      )
    ).not.toBeInTheDocument();
  });

  it("shows a pending-approval hint without reloading when four-eyes is active for role creation", async () => {
    createRoleMock.mockResolvedValue({
      status: "pending_approval",
      role: null,
      approval_request_id: "req-2",
    });
    renderUserManagement();
    await waitFor(() => expect(listRolesMock).toHaveBeenCalledTimes(1));

    const form = screen.getByRole("form", { name: "Rolle anlegen" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "Editor" } });
    fireEvent.submit(form);

    expect(
      await screen.findByText(
        "Vier-Augen-Prinzip aktiv - die neue Rolle wartet auf Genehmigung durch eine zweite Person, bevor sie angelegt wird."
      )
    ).toBeInTheDocument();
    expect(listRolesMock).toHaveBeenCalledTimes(1);
  });

  it("creates a role assignment and reloads the list", async () => {
    createRoleAssignmentMock.mockResolvedValue({
      status: "created",
      role_assignment: { id: 11, principal_type: "user", principal_id: "bob", role_id: 1, resource_id: "root" },
      approval_request_id: null,
    });
    renderUserManagement();
    await waitFor(() => expect(listRoleAssignmentsMock).toHaveBeenCalledTimes(1));

    const form = screen.getByRole("form", { name: "Rolle zuweisen" });
    fireEvent.change(within(form).getByLabelText("Nutzername"), { target: { value: "bob" } });
    fireEvent.change(within(form).getByLabelText("Rolle"), { target: { value: "1" } });
    fireEvent.submit(form);

    await waitFor(() =>
      expect(createRoleAssignmentMock).toHaveBeenCalledWith("token-123", {
        principalType: "user",
        principalId: "bob",
        roleId: 1,
        resourceId: "root",
      })
    );
    await waitFor(() => expect(listRoleAssignmentsMock).toHaveBeenCalledTimes(2));
    expect(
      screen.queryByText(
        "Vier-Augen-Prinzip aktiv - die Zuweisung wartet auf Genehmigung durch eine zweite Person, bevor sie wirksam wird."
      )
    ).not.toBeInTheDocument();
  });

  it("creates a group-principal role assignment (Phase 78 Session 3)", async () => {
    listGroupsMock.mockResolvedValue([
      { id: "g1", name: "Poststelle", description: "", created_at: "", is_org_unit: false },
    ]);
    createRoleAssignmentMock.mockResolvedValue({
      status: "created",
      role_assignment: { id: 12, principal_type: "group", principal_id: "g1", role_id: 1, resource_id: "root" },
      approval_request_id: null,
    });
    renderUserManagement();
    await waitFor(() => expect(listRoleAssignmentsMock).toHaveBeenCalledTimes(1));

    const form = screen.getByRole("form", { name: "Rolle zuweisen" });
    fireEvent.change(within(form).getByLabelText("Zuweisen an"), { target: { value: "group" } });
    // Switching to "group" swaps the username input for a group <select> -
    // the old "Nutzername" field must no longer be present.
    expect(within(form).queryByLabelText("Nutzername")).not.toBeInTheDocument();
    fireEvent.change(within(form).getByLabelText("Gruppe"), { target: { value: "g1" } });
    fireEvent.change(within(form).getByLabelText("Rolle"), { target: { value: "1" } });
    fireEvent.submit(form);

    await waitFor(() =>
      expect(createRoleAssignmentMock).toHaveBeenCalledWith("token-123", {
        principalType: "group",
        principalId: "g1",
        roleId: 1,
        resourceId: "root",
      })
    );
    await waitFor(() => expect(listRoleAssignmentsMock).toHaveBeenCalledTimes(2));
  });

  it("shows a pending-approval hint without reloading when four-eyes is active", async () => {
    createRoleAssignmentMock.mockResolvedValue({
      status: "pending_approval",
      role_assignment: null,
      approval_request_id: "req-1",
    });
    renderUserManagement();
    await waitFor(() => expect(listRoleAssignmentsMock).toHaveBeenCalledTimes(1));

    const form = screen.getByRole("form", { name: "Rolle zuweisen" });
    fireEvent.change(within(form).getByLabelText("Nutzername"), { target: { value: "bob" } });
    fireEvent.change(within(form).getByLabelText("Rolle"), { target: { value: "1" } });
    fireEvent.submit(form);

    expect(
      await screen.findByText(
        "Vier-Augen-Prinzip aktiv - die Zuweisung wartet auf Genehmigung durch eine zweite Person, bevor sie wirksam wird."
      )
    ).toBeInTheDocument();
    expect(listRoleAssignmentsMock).toHaveBeenCalledTimes(1);
  });

  it("shows an empty state without any groups", async () => {
    renderUserManagement();

    expect(await screen.findByText("Keine Gruppen.")).toBeInTheDocument();
  });

  it("creates a group and reloads the list", async () => {
    createGroupMock.mockResolvedValue({
      id: "g1",
      name: "Reviewers",
      description: "Vier-Augen-Prüfer",
      created_at: "2026-01-01T00:00:00Z",
      is_org_unit: false,
    });
    renderUserManagement();
    await waitFor(() => expect(listGroupsMock).toHaveBeenCalledTimes(1));

    const form = screen.getByRole("form", { name: "Gruppe anlegen" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "Reviewers" } });
    fireEvent.change(within(form).getByLabelText("Beschreibung"), {
      target: { value: "Vier-Augen-Prüfer" },
    });
    fireEvent.submit(form);

    await waitFor(() =>
      expect(createGroupMock).toHaveBeenCalledWith("token-123", {
        name: "Reviewers",
        description: "Vier-Augen-Prüfer",
        is_org_unit: false,
      })
    );
    await waitFor(() => expect(listGroupsMock).toHaveBeenCalledTimes(2));
  });

  it("creates a group flagged as an organizational unit", async () => {
    createGroupMock.mockResolvedValue({
      id: "g2",
      name: "OrgUnitA",
      description: "",
      created_at: "2026-01-01T00:00:00Z",
      is_org_unit: true,
    });
    renderUserManagement();
    await waitFor(() => expect(listGroupsMock).toHaveBeenCalledTimes(1));

    const form = screen.getByRole("form", { name: "Gruppe anlegen" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "OrgUnitA" } });
    fireEvent.click(within(form).getByLabelText("Organisationseinheit"));
    fireEvent.submit(form);

    await waitFor(() =>
      expect(createGroupMock).toHaveBeenCalledWith("token-123", {
        name: "OrgUnitA",
        description: "",
        is_org_unit: true,
      })
    );
  });

  it("toggles a group's is_org_unit flag", async () => {
    listGroupsMock.mockResolvedValue([
      {
        id: "g3",
        name: "Reviewers",
        description: "",
        created_at: "2026-01-01T00:00:00Z",
        is_org_unit: false,
      },
    ]);
    setGroupOrgUnitMock.mockResolvedValue({
      id: "g3",
      name: "Reviewers",
      description: "",
      created_at: "2026-01-01T00:00:00Z",
      is_org_unit: true,
    });
    renderUserManagement();
    await waitFor(() => expect(listGroupsMock).toHaveBeenCalledTimes(1));

    fireEvent.click(await screen.findByText("Nein"));

    await waitFor(() =>
      expect(setGroupOrgUnitMock).toHaveBeenCalledWith("token-123", "g3", true)
    );
    await waitFor(() => expect(listGroupsMock).toHaveBeenCalledTimes(2));
  });

  it("lists groups and deletes one", async () => {
    listGroupsMock.mockResolvedValue([
      { id: "g1", name: "Reviewers", description: "", created_at: "2026-01-01T00:00:00Z" },
    ]);
    deleteGroupMock.mockResolvedValue(undefined);
    renderUserManagement();

    await screen.findByText("Reviewers");
    const groupRow = screen.getByText("Reviewers").closest("tr")!;
    fireEvent.click(within(groupRow).getByRole("button", { name: "Löschen" }));

    await waitFor(() => expect(deleteGroupMock).toHaveBeenCalledWith("token-123", "g1"));
  });

  it("expands a group, lists its members, adds a new one and removes it", async () => {
    listGroupsMock.mockResolvedValue([
      { id: "g1", name: "Reviewers", description: "", created_at: "2026-01-01T00:00:00Z" },
    ]);
    listGroupMembersMock
      .mockResolvedValueOnce([{ id: 1, group_id: "g1", principal_id: "dave" }])
      .mockResolvedValueOnce([
        { id: 1, group_id: "g1", principal_id: "dave" },
        { id: 2, group_id: "g1", principal_id: "erin" },
      ])
      .mockResolvedValueOnce([{ id: 2, group_id: "g1", principal_id: "erin" }]);
    addGroupMemberMock.mockResolvedValue({ id: 2, group_id: "g1", principal_id: "erin" });
    removeGroupMemberMock.mockResolvedValue(undefined);

    renderUserManagement();
    await screen.findByText("Reviewers");

    fireEvent.click(screen.getByRole("button", { name: "Mitglieder anzeigen" }));
    expect(await screen.findByText("dave")).toBeInTheDocument();

    const addForm = screen.getByRole("form", { name: "Mitglied hinzufügen" });
    fireEvent.change(within(addForm).getByLabelText("Nutzername/Principal-ID"), {
      target: { value: "erin" },
    });
    fireEvent.submit(addForm);

    await waitFor(() => expect(addGroupMemberMock).toHaveBeenCalledWith("token-123", "g1", "erin"));
    expect(await screen.findByText("erin")).toBeInTheDocument();

    const daveRow = screen.getByText("dave").closest("li")!;
    fireEvent.click(within(daveRow).getByRole("button", { name: "Entfernen" }));

    await waitFor(() =>
      expect(removeGroupMemberMock).toHaveBeenCalledWith("token-123", "g1", "dave")
    );
    await waitFor(() => expect(screen.queryByText("dave")).not.toBeInTheDocument());
  });

  it("shows an empty state without any supervisor assignments", async () => {
    renderUserManagement();

    expect(await screen.findByText("Keine Vorgesetzten-Zuordnungen.")).toBeInTheDocument();
  });

  it("creates a supervisor assignment and reloads the list", async () => {
    createSupervisorAssignmentMock.mockResolvedValue({
      id: 1,
      principal_id: "alice",
      supervisor_principal_id: "bob",
      created_at: "2026-01-01T00:00:00Z",
    });
    renderUserManagement();
    await waitFor(() => expect(listSupervisorAssignmentsMock).toHaveBeenCalledTimes(1));

    const form = screen.getByRole("form", { name: "Vorgesetzten-Zuordnung anlegen" });
    fireEvent.change(within(form).getByLabelText("Nutzername/Principal-ID"), {
      target: { value: "alice" },
    });
    fireEvent.change(within(form).getByLabelText("Vorgesetzte/r (Nutzername/Principal-ID)"), {
      target: { value: "bob" },
    });
    fireEvent.submit(form);

    await waitFor(() =>
      expect(createSupervisorAssignmentMock).toHaveBeenCalledWith("token-123", {
        principalId: "alice",
        supervisorPrincipalId: "bob",
      })
    );
    await waitFor(() => expect(listSupervisorAssignmentsMock).toHaveBeenCalledTimes(2));
  });

  it("lists supervisor assignments and deletes one", async () => {
    listSupervisorAssignmentsMock.mockResolvedValue([
      {
        id: 1,
        principal_id: "quentin",
        supervisor_principal_id: "bob",
        created_at: "2026-01-01T00:00:00Z",
      },
    ]);
    deleteSupervisorAssignmentMock.mockResolvedValue(undefined);
    renderUserManagement();

    await screen.findByText("quentin");
    const row = screen.getByText("quentin").closest("tr")!;
    fireEvent.click(within(row).getByRole("button", { name: "Löschen" }));

    await waitFor(() => expect(deleteSupervisorAssignmentMock).toHaveBeenCalledWith("token-123", 1));
  });

  it("looks up a supervisor chain, unioning multiple upward paths", async () => {
    getSupervisorChainMock.mockResolvedValue({
      principal_id: "heidi",
      supervisor_ids: ["ivan", "judy", "karl"],
    });
    renderUserManagement();

    const form = screen.getByRole("form", { name: "Vorgesetztenkette nachschlagen" });
    fireEvent.change(within(form).getByLabelText("Nutzername/Principal-ID"), {
      target: { value: "heidi" },
    });
    fireEvent.submit(form);

    await waitFor(() => expect(getSupervisorChainMock).toHaveBeenCalledWith("token-123", "heidi"));
    expect(
      await screen.findByText("Vorgesetztenkette von heidi: ivan, judy, karl")
    ).toBeInTheDocument();
  });
});
