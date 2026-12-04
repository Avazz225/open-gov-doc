"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import { ModalDialog } from "./ModalDialog";
import {
  ApiError,
  createCrossTenantShare,
  getShareTenants,
  listObjectShares,
  revokeCrossTenantShare,
  type CrossTenantShare,
  type TenantEntry,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// Sharing a folder or case with another tenant of the platform (P105-S49,
// ADR 0288 Decision 5). Offered to whoever has full access to the object
// (`folder.share`, in „Vollzugriff") or manages users. The people of the
// other tenant become guests here: they see only what is shared, at most
// with „Bearbeiten", and every view is in the audit trail. Their tenant is
// told through the platform („Geteilt aus Mandant …" there).
export function CrossTenantShareModal({
  resourceId,
  resourceType,
  name,
  onClose,
}: {
  resourceId: string;
  resourceType: "folder" | "case";
  name: string;
  onClose: () => void;
}) {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [tenants, setTenants] = useState<TenantEntry[]>([]);
  const [shares, setShares] = useState<CrossTenantShare[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [tenant, setTenant] = useState("");
  const [kind, setKind] = useState<"person" | "group">("person");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [group, setGroup] = useState("");
  const [role, setRole] = useState<"Lesen" | "Bearbeiten">("Lesen");
  const [isSaving, setIsSaving] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);

  const reload = useCallback(async () => {
    if (!accessToken) return;
    setIsLoading(true);
    setError(null);
    try {
      const [tenantList, shareList] = await Promise.all([
        getShareTenants(accessToken),
        listObjectShares(accessToken, resourceId),
      ]);
      setTenants(tenantList);
      setShares(shareList);
      setTenant((current) => current || tenantList[0]?.id || "");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("crossTenant.loadError"));
    } finally {
      setIsLoading(false);
    }
  }, [accessToken, resourceId, t]);

  useEffect(() => {
    void reload();
  }, [reload]);

  const tenantName = (id: string) => tenants.find((x) => x.id === id)?.display_name ?? id;

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!accessToken || !tenant) return;
    setIsSaving(true);
    setError(null);
    setNotice(null);
    try {
      const created = await createCrossTenantShare(accessToken, {
        tenant,
        resource_id: resourceId,
        resource_type: resourceType,
        role,
        label: name,
        ...(kind === "person"
          ? { username: username.trim(), email: email.trim() }
          : { group: group.trim() }),
      });
      const who = kind === "person" ? username.trim() : group.trim();
      // P105-S50: a person of a tenant with its own Keycloak who hasn't signed
      // in through the platform yet - the share waits for them.
      setNotice(
        created.state === "pending_person"
          ? t("crossTenant.createdPending", { who, tenant: tenantName(tenant) })
          : t("crossTenant.created", { who, tenant: tenantName(tenant) })
      );
      setUsername("");
      setEmail("");
      setGroup("");
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("crossTenant.createError"));
    } finally {
      setIsSaving(false);
    }
  }

  async function handleRevoke(share: CrossTenantShare) {
    if (!accessToken) return;
    setBusyId(share.id);
    setError(null);
    setNotice(null);
    try {
      await revokeCrossTenantShare(accessToken, share.id);
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("crossTenant.revokeError"));
    } finally {
      setBusyId(null);
    }
  }

  const heading = t("crossTenant.heading", { name });
  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const fieldInput =
    "box-border w-full min-w-0 rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";
  const canSubmit =
    !!tenant && (kind === "person" ? !!username.trim() && !!email.trim() : !!group.trim());

  return (
    <ModalDialog label={heading} className="modal-content" onClose={onClose}>
      <div className="modal-header">
        <h2 className="m-0 text-base">{heading}</h2>
        <button
          type="button"
          className="modal-close"
          aria-label={t("common.close")}
          onClick={onClose}
        >
          ×
        </button>
      </div>
      <p className="mt-0 text-sm opacity-80">{t("crossTenant.intro")}</p>

      {isLoading ? (
        <p>{t("common.loading")}</p>
      ) : tenants.length === 0 && !error ? (
        <p className="italic opacity-70">{t("crossTenant.noTenants")}</p>
      ) : (
        <form className="flex flex-col gap-3" onSubmit={handleSubmit}>
          <label className="flex flex-col gap-1 text-sm">
            {t("crossTenant.tenant")}
            <select
              className={fieldInput}
              value={tenant}
              onChange={(e) => setTenant(e.target.value)}
              data-autofocus
            >
              {tenants.map((entry) => (
                <option key={entry.id} value={entry.id}>
                  {entry.display_name}
                </option>
              ))}
            </select>
          </label>
          <fieldset className="m-0 flex flex-wrap gap-x-4 gap-y-1 border-0 p-0 text-sm">
            <legend className="mb-1 p-0">{t("crossTenant.withWhom")}</legend>
            <label className="flex min-h-10 items-center gap-1.5">
              <input
                type="radio"
                name="cross-tenant-kind"
                checked={kind === "person"}
                onChange={() => setKind("person")}
              />
              {t("crossTenant.person")}
            </label>
            <label className="flex min-h-10 items-center gap-1.5">
              <input
                type="radio"
                name="cross-tenant-kind"
                checked={kind === "group"}
                onChange={() => setKind("group")}
              />
              {t("crossTenant.group")}
            </label>
          </fieldset>
          {kind === "person" ? (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="flex flex-col gap-1 text-sm">
                {t("crossTenant.username")}
                <input
                  className={fieldInput}
                  value={username}
                  autoComplete="off"
                  onChange={(e) => setUsername(e.target.value)}
                />
              </label>
              <label className="flex flex-col gap-1 text-sm">
                {t("crossTenant.email")}
                <input
                  type="email"
                  className={fieldInput}
                  value={email}
                  autoComplete="off"
                  onChange={(e) => setEmail(e.target.value)}
                />
              </label>
              <p className="m-0 text-xs opacity-70 sm:col-span-2">{t("crossTenant.personHint")}</p>
            </div>
          ) : (
            <label className="flex flex-col gap-1 text-sm">
              {t("crossTenant.groupName")}
              <input
                className={fieldInput}
                value={group}
                autoComplete="off"
                onChange={(e) => setGroup(e.target.value)}
              />
            </label>
          )}
          <label className="flex flex-col gap-1 text-sm">
            {t("crossTenant.role")}
            <select
              className={fieldInput}
              value={role}
              onChange={(e) => setRole(e.target.value as "Lesen" | "Bearbeiten")}
            >
              <option value="Lesen">{t("crossTenant.roleRead")}</option>
              <option value="Bearbeiten">{t("crossTenant.roleEdit")}</option>
            </select>
          </label>
          <div>
            <button type="submit" className={primaryBtn} disabled={!canSubmit || isSaving}>
              {isSaving ? t("crossTenant.sharing") : t("crossTenant.share")}
            </button>
          </div>
        </form>
      )}

      <div aria-live="polite">
        {error && (
          <p role="alert" className="text-danger">
            {error}
          </p>
        )}
        {notice && <p className="text-sm">{notice}</p>}
      </div>

      <h3 className="mb-1 mt-4 text-sm">{t("crossTenant.current")}</h3>
      {!isLoading && shares.length === 0 ? (
        <p className="m-0 italic opacity-70">{t("crossTenant.none")}</p>
      ) : (
        <ul className="entry-list">
          {shares.map((share) => (
            <li className="entry-row flex-wrap" key={share.id}>
              <span className="min-w-0 flex-1">
                <span className="block break-words font-medium">
                  {share.guest_group
                    ? t("crossTenant.groupEntry", {
                        group: share.guest_group.split("/").pop() ?? share.guest_group,
                      })
                    : share.guest_username}
                </span>
                <span className="block text-xs opacity-75">
                  {t("crossTenant.entryMeta", {
                    tenant: tenantName(share.home_tenants.split(",")[0] ?? ""),
                    role:
                      share.role === "Bearbeiten"
                        ? t("crossTenant.roleEdit")
                        : t("crossTenant.roleRead"),
                  })}
                  {share.state === "pending_approval" ? ` · ${t("crossTenant.pending")}` : ""}
                  {share.state === "pending_person" ? ` · ${t("crossTenant.pendingPerson")}` : ""}
                </span>
              </span>
              <button
                type="button"
                className={secondaryBtn}
                disabled={busyId === share.id}
                onClick={() => handleRevoke(share)}
                aria-label={t("crossTenant.revokeLabel", {
                  who: share.guest_group ?? share.guest_username ?? "",
                })}
              >
                {t("crossTenant.revoke")}
              </button>
            </li>
          ))}
        </ul>
      )}
    </ModalDialog>
  );
}
