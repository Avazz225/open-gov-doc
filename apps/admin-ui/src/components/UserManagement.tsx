"use client";

import { Fragment, useCallback, useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import { TenantJoinForm } from "./TenantJoinForm";
import { PrincipalName } from "@/components/PrincipalName";
import {
  ApiError,
  type Group,
  type GroupMember,
  type KeycloakUser,
  type Role,
  type RoleAssignment,
  type SupervisorAssignment,
  type SupervisorChain,
  addGroupMember,
  createGroup,
  createRole,
  createRoleAssignment,
  createSupervisorAssignment,
  createUser,
  deleteGroup,
  deleteRoleAssignment,
  deleteSupervisorAssignment,
  deleteUser,
  resetUserPassword,
  getSupervisorChain,
  listGroupMembers,
  listGroups,
  listRoleAssignments,
  listRoles,
  listSupervisorAssignments,
  listUsers,
  removeGroupMember,
  setGroupOrgUnit,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { RealmRoleAssignments } from "@/components/RealmRoleAssignments";
import { BoundedList, useListFilter } from "@/components/BoundedList";

const ROOT_RESOURCE_ID = "root";

const userText = (u: KeycloakUser) => [u.username, u.email, u.first_name, u.last_name].filter(Boolean).join(" ");
const roleText = (r: Role) => `${r.name} ${r.description} ${r.permissions.join(" ")}`;
const groupText = (g: Group) => `${g.name} ${g.description}`;
const assignmentText = (a: RoleAssignment) => `${a.principal_id} ${a.role_id} ${a.resource_id}`;

export function UserManagement() {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [users, setUsers] = useState<KeycloakUser[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [assignments, setAssignments] = useState<RoleAssignment[]>([]);
  const [groups, setGroups] = useState<Group[]>([]);
  // Long lists (P91-S5): each table filters by its natural key; the
  // dev stack carries ~1,500 roles alone.
  const userFilter = useListFilter(users, userText);
  const roleFilter = useListFilter(roles, roleText);
  const groupFilter = useListFilter(groups, groupText);
  const assignmentFilter = useListFilter(assignments, assignmentText);
  const [error, setError] = useState<string | null>(null);
  const [assignmentPending, setAssignmentPending] = useState(false);
  const [rolePending, setRolePending] = useState(false);

  const [newGroup, setNewGroup] = useState({ name: "", description: "", isOrgUnit: false });
  const [orgUnitTogglingId, setOrgUnitTogglingId] = useState<string | null>(null);
  const [expandedGroupId, setExpandedGroupId] = useState<string | null>(null);
  const [membersByGroup, setMembersByGroup] = useState<Record<string, GroupMember[]>>({});
  const [newMemberPrincipalId, setNewMemberPrincipalId] = useState("");

  const [supervisorAssignments, setSupervisorAssignments] = useState<SupervisorAssignment[]>([]);
  const [newSupervisorAssignment, setNewSupervisorAssignment] = useState({
    principalId: "",
    supervisorPrincipalId: "",
  });
  const [chainLookupPrincipalId, setChainLookupPrincipalId] = useState("");
  const [chainLookupResult, setChainLookupResult] = useState<SupervisorChain | null>(null);

  const [newUser, setNewUser] = useState({
    username: "",
    email: "",
    password: "",
    firstName: "",
    lastName: "",
  });
  const [newRole, setNewRole] = useState({ name: "", description: "", permissions: "" });
  // Password reset (P98-S3): which account's form is open, its fields, the outcome.
  const [resetFor, setResetFor] = useState<string | null>(null);
  const [resetPassword, setResetPassword] = useState("");
  const [resetPermanent, setResetPermanent] = useState(false);
  const [resetError, setResetError] = useState<string | null>(null);
  const [resetDone, setResetDone] = useState<string | null>(null);
  const [newAssignment, setNewAssignment] = useState({
    principalType: "user" as "user" | "group",
    principalId: "",
    roleId: "",
    resourceId: ROOT_RESOURCE_ID,
  });

  const reload = useCallback(async () => {
    if (!accessToken) return;
    try {
      const [u, r, a, g, s] = await Promise.all([
        listUsers(accessToken),
        listRoles(accessToken),
        listRoleAssignments(accessToken),
        listGroups(accessToken),
        listSupervisorAssignments(accessToken),
      ]);
      setUsers(u);
      setRoles(r);
      setAssignments(a);
      setGroups(g);
      setSupervisorAssignments(s);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.loadError"));
    }
  }, [accessToken, t]);

  useEffect(() => {
    reload();
  }, [reload]);

  function roleName(roleId: number): string {
    return roles.find((r) => r.id === roleId)?.name ?? `#${roleId}`;
  }

  async function handleCreateUser(event: FormEvent) {
    event.preventDefault();
    if (!accessToken) return;
    try {
      await createUser(accessToken, newUser);
      setNewUser({ username: "", email: "", password: "", firstName: "", lastName: "" });
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("users.createError"));
    }
  }

  async function handleResetPassword(event: FormEvent, userId: string) {
    event.preventDefault();
    if (!accessToken) return;
    setResetError(null);
    try {
      await resetUserPassword(accessToken, userId, resetPassword, !resetPermanent);
      setResetDone(resetPermanent ? t("users.resetDonePermanent") : t("users.resetDoneTemporary"));
      setResetFor(null);
      setResetPassword("");
      setResetPermanent(false);
    } catch (err) {
      setResetError(err instanceof ApiError ? err.message : t("common.actionError"));
    }
  }

  async function handleDeleteUser(userId: string) {
    if (!accessToken) return;
    try {
      await deleteUser(accessToken, userId);
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.deleteError"));
    }
  }

  async function handleCreateRole(event: FormEvent) {
    event.preventDefault();
    if (!accessToken) return;
    setRolePending(false);
    try {
      const result = await createRole(accessToken, {
        name: newRole.name,
        description: newRole.description,
        permissions: newRole.permissions
          .split(",")
          .map((p) => p.trim())
          .filter(Boolean),
      });
      setNewRole({ name: "", description: "", permissions: "" });
      if (result.status === "pending_approval") {
        // Four-eyes principle active (P32-S1/ADR 0130) - not yet created,
        // so no reload() (the list would remain unchanged anyway).
        setRolePending(true);
      } else {
        await reload();
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("roles.createError"));
    }
  }

  async function handleCreateAssignment(event: FormEvent) {
    event.preventDefault();
    if (!accessToken || !newAssignment.roleId) return;
    setAssignmentPending(false);
    try {
      const result = await createRoleAssignment(accessToken, {
        principalType: newAssignment.principalType,
        principalId: newAssignment.principalId,
        roleId: Number(newAssignment.roleId),
        resourceId: newAssignment.resourceId,
      });
      setNewAssignment({
        principalType: "user",
        principalId: "",
        roleId: "",
        resourceId: ROOT_RESOURCE_ID,
      });
      if (result.status === "pending_approval") {
        // Four-eyes principle active (4.3/14.2) - not yet created, so no
        // reload() (the list would remain unchanged anyway).
        setAssignmentPending(true);
      } else {
        await reload();
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("roleAssignments.createError"));
    }
  }

  async function handleDeleteAssignment(id: number) {
    if (!accessToken) return;
    try {
      await deleteRoleAssignment(accessToken, id);
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.deleteError"));
    }
  }

  async function handleCreateGroup(event: FormEvent) {
    event.preventDefault();
    if (!accessToken || !newGroup.name.trim()) return;
    try {
      await createGroup(accessToken, {
        name: newGroup.name.trim(),
        description: newGroup.description,
        is_org_unit: newGroup.isOrgUnit,
      });
      setNewGroup({ name: "", description: "", isOrgUnit: false });
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("groups.createError"));
    }
  }

  // Post-Roadmap Phase 35 Session 1 (ADR 0143) - the first editable field
  // an existing Group has ever had.
  async function handleToggleOrgUnit(group: Group) {
    if (!accessToken) return;
    setOrgUnitTogglingId(group.id);
    try {
      await setGroupOrgUnit(accessToken, group.id, !group.is_org_unit);
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("groups.orgUnitToggleError"));
    } finally {
      setOrgUnitTogglingId(null);
    }
  }

  async function handleDeleteGroup(groupId: string) {
    if (!accessToken) return;
    try {
      await deleteGroup(accessToken, groupId);
      if (expandedGroupId === groupId) setExpandedGroupId(null);
      setMembersByGroup((prev) => {
        const next = { ...prev };
        delete next[groupId];
        return next;
      });
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("groups.deleteError"));
    }
  }

  async function toggleGroupExpand(groupId: string) {
    if (expandedGroupId === groupId) {
      setExpandedGroupId(null);
      return;
    }
    setExpandedGroupId(groupId);
    setNewMemberPrincipalId("");
    if (!accessToken || membersByGroup[groupId]) return;
    try {
      const members = await listGroupMembers(accessToken, groupId);
      setMembersByGroup((prev) => ({ ...prev, [groupId]: members }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.loadError"));
    }
  }

  async function handleAddMember(event: FormEvent, groupId: string) {
    event.preventDefault();
    if (!accessToken || !newMemberPrincipalId.trim()) return;
    try {
      await addGroupMember(accessToken, groupId, newMemberPrincipalId.trim());
      const members = await listGroupMembers(accessToken, groupId);
      setMembersByGroup((prev) => ({ ...prev, [groupId]: members }));
      setNewMemberPrincipalId("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("groups.addMemberError"));
    }
  }

  async function handleRemoveMember(groupId: string, principalId: string) {
    if (!accessToken) return;
    try {
      await removeGroupMember(accessToken, groupId, principalId);
      const members = await listGroupMembers(accessToken, groupId);
      setMembersByGroup((prev) => ({ ...prev, [groupId]: members }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("groups.removeMemberError"));
    }
  }

  async function handleCreateSupervisorAssignment(event: FormEvent) {
    event.preventDefault();
    if (
      !accessToken ||
      !newSupervisorAssignment.principalId.trim() ||
      !newSupervisorAssignment.supervisorPrincipalId.trim()
    )
      return;
    try {
      await createSupervisorAssignment(accessToken, {
        principalId: newSupervisorAssignment.principalId.trim(),
        supervisorPrincipalId: newSupervisorAssignment.supervisorPrincipalId.trim(),
      });
      setNewSupervisorAssignment({ principalId: "", supervisorPrincipalId: "" });
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("orgHierarchy.createError"));
    }
  }

  async function handleDeleteSupervisorAssignment(assignmentId: number) {
    if (!accessToken) return;
    try {
      await deleteSupervisorAssignment(accessToken, assignmentId);
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("orgHierarchy.deleteError"));
    }
  }

  async function handleChainLookup(event: FormEvent) {
    event.preventDefault();
    if (!accessToken || !chainLookupPrincipalId.trim()) return;
    try {
      const chain = await getSupervisorChain(accessToken, chainLookupPrincipalId.trim());
      setChainLookupResult(chain);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("orgHierarchy.chainLookupError"));
    }
  }

  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const fieldInput =
    "box-border rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";
  const checkbox = "h-4 w-4 rounded border-border accent-accent";

  return (
    <>
      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}

      <section className="rounded-lg border border-border p-4 mb-6">
        <h2>{t("users.sectionTitle")}</h2>
        <form aria-label={t("users.formLabel")} className="form-grid" onSubmit={handleCreateUser}>
          <label>
            {t("users.username")}
            <input
              value={newUser.username}
              onChange={(e) => setNewUser({ ...newUser, username: e.target.value })}
              required
              className={fieldInput}
            />
          </label>
          <label>
            {t("users.email")}
            <input
              type="email"
              value={newUser.email}
              onChange={(e) => setNewUser({ ...newUser, email: e.target.value })}
              required
              className={fieldInput}
            />
          </label>
          <label>
            {t("users.password")}
            <input
              type="password"
              value={newUser.password}
              onChange={(e) => setNewUser({ ...newUser, password: e.target.value })}
              required
              className={fieldInput}
            />
          </label>
          <label>
            {t("users.firstName")}
            <input
              value={newUser.firstName}
              onChange={(e) => setNewUser({ ...newUser, firstName: e.target.value })}
              required
              className={fieldInput}
            />
          </label>
          <label>
            {t("users.lastName")}
            <input
              value={newUser.lastName}
              onChange={(e) => setNewUser({ ...newUser, lastName: e.target.value })}
              required
              className={fieldInput}
            />
          </label>
          <button type="submit" className={primaryBtn}>
            {t("common.create")}
          </button>
        </form>
        {/* P105-S47: a person of another tenant of the platform. */}
        <TenantJoinForm onJoined={reload} fieldInput={fieldInput} primaryBtn={primaryBtn} />

        <BoundedList label={t("users.sectionTitle")} total={users.length} shown={userFilter.filtered.length} query={userFilter.query} onQueryChange={userFilter.setQuery}>
          <table className="data-table">
            <thead>
              <tr>
                <th>{t("users.username")}</th>
                <th>{t("users.email")}</th>
                <th>{t("users.enabledColumn")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {userFilter.filtered.map((u) => (
                <Fragment key={u.id}>
                  <tr>
                    <td>{u.username}</td>
                    <td>{u.email}</td>
                    <td>{u.enabled ? t("users.enabledYes") : t("users.enabledNo")}</td>
                    <td className="whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => {
                          setResetFor(resetFor === u.id ? null : u.id);
                          setResetPassword("");
                          setResetPermanent(false);
                          setResetError(null);
                          setResetDone(null);
                        }}
                        className={`${secondaryBtn} mr-2`}
                        aria-expanded={resetFor === u.id}
                        aria-label={t("users.resetLabel", { username: u.username })}
                      >
                        {t("users.reset")}
                      </button>
                      <button type="button" onClick={() => handleDeleteUser(u.id)} className={secondaryBtn}>
                        {t("common.delete")}
                      </button>
                    </td>
                  </tr>
                  {resetFor === u.id && (
                    <tr>
                      <td colSpan={4}>
                        <form
                          className="flex flex-wrap items-end gap-3 py-2"
                          onSubmit={(event) => handleResetPassword(event, u.id)}
                        >
                          <label className="flex flex-col gap-1 text-sm">
                            {t("users.newPassword")}
                            <input
                              type="password"
                              autoComplete="new-password"
                              minLength={8}
                              required
                              value={resetPassword}
                              onChange={(e) => setResetPassword(e.target.value)}
                              className={fieldInput}
                            />
                          </label>
                          <label className="flex items-center gap-2 text-sm">
                            <input
                              type="checkbox"
                              className={checkbox}
                              checked={resetPermanent}
                              onChange={(e) => setResetPermanent(e.target.checked)}
                            />
                            {t("users.resetPermanent")}
                          </label>
                          <button type="submit" className={primaryBtn}>
                            {t("users.resetSubmit")}
                          </button>
                          <button type="button" className={secondaryBtn} onClick={() => setResetFor(null)}>
                            {t("users.resetCancel")}
                          </button>
                        </form>
                        <p className="m-0 text-xs opacity-70">{t("users.resetHint")}</p>
                        {resetError && (
                          <p className="text-danger" role="alert">
                            {resetError}
                          </p>
                        )}
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </BoundedList>
        {users.length === 0 && <p className="italic opacity-70">{t("users.empty")}</p>}
        {resetDone && (
          <p role="status" className="text-sm">
            {resetDone}
          </p>
        )}
      </section>

      {/* P88-S4b: Keycloak realm roles (app-level access), next to the
          users they are assigned to. */}
      <RealmRoleAssignments users={users} />

      <section className="rounded-lg border border-border p-4 mb-6">
        <h2>{t("roles.sectionTitle")}</h2>
        <form aria-label={t("roles.formLabel")} className="form-grid" onSubmit={handleCreateRole}>
          <label>
            {t("roles.name")}
            <input
              value={newRole.name}
              onChange={(e) => setNewRole({ ...newRole, name: e.target.value })}
              required
              className={fieldInput}
            />
          </label>
          <label>
            {t("roles.description")}
            <input
              value={newRole.description}
              onChange={(e) => setNewRole({ ...newRole, description: e.target.value })}
              className={fieldInput}
            />
          </label>
          <label>
            {t("roles.permissions")}
            <input
              value={newRole.permissions}
              onChange={(e) => setNewRole({ ...newRole, permissions: e.target.value })}
              placeholder={t("roles.permissionsPlaceholder")}
              className={fieldInput}
            />
          </label>
          <button type="submit" className={primaryBtn}>
            {t("common.create")}
          </button>
        </form>
        {rolePending && <p className="text-sm opacity-80">{t("roles.pendingApproval")}</p>}

        <BoundedList label={t("roles.sectionTitle")} total={roles.length} shown={roleFilter.filtered.length} query={roleFilter.query} onQueryChange={roleFilter.setQuery}>
          <table className="data-table">
            <thead>
              <tr>
                <th>{t("roles.name")}</th>
                <th>{t("roleAssignments.role")}</th>
              </tr>
            </thead>
            <tbody>
              {roleFilter.filtered.map((r) => (
                <tr key={r.id}>
                  <td>{r.name}</td>
                  <td>{r.permissions.join(", ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </BoundedList>
        {roles.length === 0 && <p className="italic opacity-70">{t("roles.empty")}</p>}
      </section>

      <section className="rounded-lg border border-border p-4 mb-6">
        <h2>{t("groups.sectionTitle")}</h2>
        <p className="text-sm opacity-80">{t("groups.hint")}</p>
        <form aria-label={t("groups.formLabel")} className="form-grid" onSubmit={handleCreateGroup}>
          <label>
            {t("groups.name")}
            <input
              value={newGroup.name}
              onChange={(e) => setNewGroup({ ...newGroup, name: e.target.value })}
              required
              className={fieldInput}
            />
          </label>
          <label>
            {t("groups.description")}
            <input
              value={newGroup.description}
              onChange={(e) => setNewGroup({ ...newGroup, description: e.target.value })}
              className={fieldInput}
            />
          </label>
          <label className="checkbox-label">
            <input
              type="checkbox"
              checked={newGroup.isOrgUnit}
              onChange={(e) => setNewGroup({ ...newGroup, isOrgUnit: e.target.checked })}
              className={checkbox}
            />{" "}
            {t("groups.isOrgUnit")}
          </label>
          <p className="col-span-full text-sm opacity-80">{t("groups.isOrgUnitHint")}</p>
          <button type="submit" className={primaryBtn}>
            {t("common.create")}
          </button>
        </form>

        <BoundedList label={t("groups.sectionTitle")} total={groups.length} shown={groupFilter.filtered.length} query={groupFilter.query} onQueryChange={groupFilter.setQuery}>
          <table className="data-table">
            <thead>
              <tr>
                <th>{t("groups.name")}</th>
                <th>{t("groups.description")}</th>
                <th>{t("groups.isOrgUnit")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {groupFilter.filtered.map((g) => (
                <Fragment key={g.id}>
                  <tr>
                    <td>
                      {g.name}
                      {g.source === "directory" && (
                        <>
                          {" "}
                          <span className="badge" title={t("groups.directoryHint")}>
                            {t("groups.directory")}
                          </span>
                          {g.in_directory === false && (
                            <>
                              {" "}
                              <span className="badge down">{t("groups.notInDirectory")}</span>
                            </>
                          )}
                        </>
                      )}
                    </td>
                    <td>{g.description || "—"}</td>
                    <td>
                      <button
                        type="button"
                        onClick={() => handleToggleOrgUnit(g)}
                        disabled={orgUnitTogglingId !== null}
                        aria-pressed={g.is_org_unit}
                        className={secondaryBtn}
                      >
                        {orgUnitTogglingId === g.id ? (
                          t("common.loading")
                        ) : (
                          <span className={`badge ${g.is_org_unit ? "ok" : "down"}`}>
                            {g.is_org_unit ? t("common.yes") : t("common.no")}
                          </span>
                        )}
                      </button>
                    </td>
                    <td>
                      <button type="button" onClick={() => toggleGroupExpand(g.id)} className={secondaryBtn}>
                        {expandedGroupId === g.id
                          ? t("groups.membersToggleHide")
                          : t("groups.membersToggleShow")}
                      </button>
                      {g.source !== "directory" && (
                        <>
                          {" "}
                          <button type="button" onClick={() => handleDeleteGroup(g.id)} className={secondaryBtn}>
                            {t("common.delete")}
                          </button>
                        </>
                      )}
                    </td>
                  </tr>
                  {expandedGroupId === g.id && (
                    <tr>
                      <td colSpan={4}>
                        {g.source === "directory" ? (
                          <p className="text-sm opacity-80">{t("groups.directoryMembersHint")}</p>
                        ) : (
                        <form
                          aria-label={t("groups.addMemberFormLabel")}
                          className="form-grid"
                          onSubmit={(e) => handleAddMember(e, g.id)}
                        >
                          <label>
                            {t("groups.memberPrincipalId")}
                            <input
                              value={newMemberPrincipalId}
                              onChange={(e) => setNewMemberPrincipalId(e.target.value)}
                              required
                              className={fieldInput}
                            />
                          </label>
                          <button type="submit" className={primaryBtn}>
                            {t("groups.addMember")}
                          </button>
                        </form>
                        )}
                        {(membersByGroup[g.id]?.length ?? 0) === 0 ? (
                          <p className="italic opacity-70">{t("groups.membersEmpty")}</p>
                        ) : (
                          <ul>
                            {membersByGroup[g.id]!.map((m) => (
                              <li key={m.id}>
                                <PrincipalName value={m.principal_id} />
                                {g.source !== "directory" && (
                                  <>
                                    {" "}
                                    <button
                                      type="button"
                                      onClick={() => handleRemoveMember(g.id, m.principal_id)}
                                      className={secondaryBtn}
                                    >
                                      {t("groups.removeMember")}
                                    </button>
                                  </>
                                )}
                              </li>
                            ))}
                          </ul>
                        )}
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </BoundedList>
        {groups.length === 0 && <p className="italic opacity-70">{t("groups.empty")}</p>}
      </section>

      <section className="rounded-lg border border-border p-4 mb-6">
        <h2>{t("orgHierarchy.sectionTitle")}</h2>
        <p className="text-sm opacity-80">{t("orgHierarchy.hint")}</p>
        <form
          aria-label={t("orgHierarchy.formLabel")}
          className="form-grid"
          onSubmit={handleCreateSupervisorAssignment}
        >
          <label>
            {t("orgHierarchy.principalId")}
            <input
              value={newSupervisorAssignment.principalId}
              onChange={(e) =>
                setNewSupervisorAssignment({
                  ...newSupervisorAssignment,
                  principalId: e.target.value,
                })
              }
              required
              className={fieldInput}
            />
          </label>
          <label>
            {t("orgHierarchy.supervisorPrincipalId")}
            <input
              value={newSupervisorAssignment.supervisorPrincipalId}
              onChange={(e) =>
                setNewSupervisorAssignment({
                  ...newSupervisorAssignment,
                  supervisorPrincipalId: e.target.value,
                })
              }
              required
              className={fieldInput}
            />
          </label>
          <button type="submit" className={primaryBtn}>
            {t("common.create")}
          </button>
        </form>

        <BoundedList label={t("orgHierarchy.sectionTitle")} total={supervisorAssignments.length}>
          <table className="data-table">
            <thead>
              <tr>
                <th>{t("orgHierarchy.principalId")}</th>
                <th>{t("orgHierarchy.supervisorPrincipalId")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {supervisorAssignments.map((a) => (
                <tr key={a.id}>
                  <td>{a.principal_id}</td>
                  <td>{a.supervisor_principal_id}</td>
                  <td>
                    <button
                      type="button"
                      onClick={() => handleDeleteSupervisorAssignment(a.id)}
                      className={secondaryBtn}
                    >
                      {t("common.delete")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </BoundedList>
        {supervisorAssignments.length === 0 && (
          <p className="italic opacity-70">{t("orgHierarchy.empty")}</p>
        )}

        <form
          aria-label={t("orgHierarchy.chainLookupFormLabel")}
          className="form-grid"
          onSubmit={handleChainLookup}
        >
          <label>
            {t("orgHierarchy.chainLookupPrincipalId")}
            <input
              value={chainLookupPrincipalId}
              onChange={(e) => setChainLookupPrincipalId(e.target.value)}
              required
              className={fieldInput}
            />
          </label>
          <button type="submit" className={secondaryBtn}>
            {t("orgHierarchy.chainLookupSubmit")}
          </button>
        </form>
        {chainLookupResult && (
          <p role="status">
            {chainLookupResult.supervisor_ids.length === 0
              ? t("orgHierarchy.chainLookupEmpty", { principalId: chainLookupResult.principal_id })
              : t("orgHierarchy.chainLookupResult", {
                  principalId: chainLookupResult.principal_id,
                  chain: chainLookupResult.supervisor_ids.join(", "),
                })}
          </p>
        )}
      </section>

      <section className="rounded-lg border border-border p-4 mb-6">
        <h2>{t("roleAssignments.sectionTitle")}</h2>
        <form
          aria-label={t("roleAssignments.formLabel")}
          className="form-grid"
          onSubmit={handleCreateAssignment}
        >
          <label>
            {t("roleAssignments.principalType")}
            <select
              value={newAssignment.principalType}
              onChange={(e) =>
                setNewAssignment({
                  ...newAssignment,
                  principalType: e.target.value as "user" | "group",
                  principalId: "",
                })
              }
              className={fieldInput}
            >
              <option value="user">{t("roleAssignments.principalTypeUser")}</option>
              <option value="group">{t("roleAssignments.principalTypeGroup")}</option>
            </select>
          </label>
          {newAssignment.principalType === "group" ? (
            <label>
              {t("roleAssignments.group")}
              <select
                value={newAssignment.principalId}
                onChange={(e) =>
                  setNewAssignment({ ...newAssignment, principalId: e.target.value })
                }
                required
                className={fieldInput}
              >
                <option value="" disabled>
                  {t("roleAssignments.groupPlaceholder")}
                </option>
                {groups.map((g) => (
                  <option key={g.id} value={g.id}>
                    {g.name}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <label>
              {t("roleAssignments.username")}
              <input
                value={newAssignment.principalId}
                onChange={(e) =>
                  setNewAssignment({ ...newAssignment, principalId: e.target.value })
                }
                required
                className={fieldInput}
              />
            </label>
          )}
          <label>
            {t("roleAssignments.role")}
            <select
              value={newAssignment.roleId}
              onChange={(e) => setNewAssignment({ ...newAssignment, roleId: e.target.value })}
              required
              className={fieldInput}
            >
              <option value="" disabled>
                {t("roleAssignments.rolePlaceholder")}
              </option>
              {roles.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("roleAssignments.resource")}
            <input
              value={newAssignment.resourceId}
              onChange={(e) =>
                setNewAssignment({ ...newAssignment, resourceId: e.target.value })
              }
              required
              className={fieldInput}
            />
          </label>
          <button type="submit" className={primaryBtn}>
            {t("roleAssignments.submit")}
          </button>
        </form>
        {assignmentPending && <p className="text-sm opacity-80">{t("roleAssignments.pendingApproval")}</p>}

        <BoundedList label={t("roleAssignments.sectionTitle")} total={assignments.length} shown={assignmentFilter.filtered.length} query={assignmentFilter.query} onQueryChange={assignmentFilter.setQuery}>
          <table className="data-table">
            <thead>
              <tr>
                <th>{t("roleAssignments.typeColumn")}</th>
                <th>{t("roleAssignments.userColumn")}</th>
                <th>{t("roleAssignments.roleColumn")}</th>
                <th>{t("roleAssignments.resourceColumn")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {assignmentFilter.filtered.map((a) => (
                <tr key={a.id}>
                  <td>
                    {a.principal_type === "group"
                      ? t("roleAssignments.principalTypeGroup")
                      : t("roleAssignments.principalTypeUser")}
                  </td>
                  <td>
                    {a.principal_type === "group"
                      ? (groups.find((g) => g.id === a.principal_id)?.name ?? a.principal_id)
                      : a.principal_id}
                  </td>
                  <td>{roleName(a.role_id)}</td>
                  <td>{a.resource_id}</td>
                  <td>
                    <button type="button" onClick={() => handleDeleteAssignment(a.id)} className={secondaryBtn}>
                      {t("roleAssignments.remove")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </BoundedList>
        {assignments.length === 0 && <p className="italic opacity-70">{t("roleAssignments.empty")}</p>}
      </section>
    </>
  );
}
