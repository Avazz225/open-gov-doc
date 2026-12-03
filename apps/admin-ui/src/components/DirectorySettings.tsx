"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import { PlatformStateNote } from "./PlatformStateNote";
import {
  ApiError,
  getDirectoryConfig,
  getDirectoryStatus,
  putDirectoryConfig,
  syncDirectory,
  testDirectoryConfig,
  type DirectoryConfig,
  type DirectoryConfigInput,
  type DirectoryStatus,
  type DirectorySyncCounts,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// The AD/LDAP directory (P105-S8, ADR 0284): one form for Keycloak's LDAP
// federation, the actions „test" and „sync now", and what the last sync and
// the locking reconciliation did. The bind password is write-only: the
// field stays empty and an empty field keeps the stored one.

type Draft = {
  enabled: boolean;
  connectionUrl: string;
  vendor: "ad" | "other";
  startTls: boolean;
  allowInsecure: boolean;
  bindDn: string;
  bindPassword: string;
  usersDn: string;
  userFilter: string;
  usernameAttribute: string;
  groupsEnabled: boolean;
  groupsDn: string;
  groupFilter: string;
  groupsMirror: boolean;
  groupsAllow: string;
  kerberosEnabled: boolean;
  kerberosRealm: string;
  kerberosPrincipal: string;
  kerberosKeytab: string;
  fullSyncHours: string;
  changedSyncMinutes: string;
};

function toDraft(config: DirectoryConfig): Draft {
  return {
    enabled: config.enabled,
    connectionUrl: config.connection_url ?? "",
    vendor: config.vendor,
    startTls: config.start_tls,
    allowInsecure: config.allow_insecure,
    bindDn: config.bind_dn ?? "",
    bindPassword: "",
    usersDn: config.users_dn ?? "",
    userFilter: config.user_filter ?? "",
    usernameAttribute: config.username_attribute,
    groupsEnabled: config.groups_enabled,
    groupsDn: config.groups_dn ?? "",
    groupFilter: config.group_filter ?? "",
    groupsMirror: config.groups_mirror,
    groupsAllow: (config.groups_allow ?? []).join("\n"),
    kerberosEnabled: config.kerberos_enabled,
    kerberosRealm: config.kerberos_realm ?? "",
    kerberosPrincipal: config.kerberos_server_principal ?? "",
    kerberosKeytab: config.kerberos_keytab ?? "",
    fullSyncHours: String(config.full_sync_seconds / 3600),
    changedSyncMinutes: String(config.changed_sync_seconds / 60),
  };
}

function toInput(draft: Draft): DirectoryConfigInput {
  const text = (value: string) => (value.trim() === "" ? null : value.trim());
  return {
    enabled: draft.enabled,
    connection_url: text(draft.connectionUrl),
    vendor: draft.vendor,
    start_tls: draft.startTls,
    allow_insecure: draft.allowInsecure,
    bind_dn: text(draft.bindDn),
    bind_password: draft.bindPassword ? draft.bindPassword : null,
    users_dn: text(draft.usersDn),
    user_filter: text(draft.userFilter),
    username_attribute: draft.usernameAttribute.trim() || "sAMAccountName",
    groups_enabled: draft.groupsEnabled,
    groups_dn: text(draft.groupsDn),
    group_filter: text(draft.groupFilter),
    groups_mirror: draft.groupsMirror,
    groups_allow: draft.groupsAllow
      .split("\n")
      .map((line) => line.trim())
      .filter((line) => line.length > 0),
    kerberos_enabled: draft.kerberosEnabled,
    kerberos_realm: text(draft.kerberosRealm),
    kerberos_server_principal: text(draft.kerberosPrincipal),
    kerberos_keytab: text(draft.kerberosKeytab),
    full_sync_seconds: Math.round(Number(draft.fullSyncHours || 0) * 3600),
    changed_sync_seconds: Math.round(Number(draft.changedSyncMinutes || 0) * 60),
  };
}

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const fieldInput =
  "box-border w-full min-w-0 rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none focus:border-accent focus:ring-2 focus:ring-accent-bg";
const wide = "col-span-full";

export function DirectorySettings() {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [config, setConfig] = useState<DirectoryConfig | null>(null);
  const [status, setStatus] = useState<DirectoryStatus | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!accessToken) return;
    try {
      const [loaded, current] = await Promise.all([
        getDirectoryConfig(accessToken),
        getDirectoryStatus(accessToken),
      ]);
      setConfig(loaded);
      setDraft(toDraft(loaded));
      setStatus(current);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.loadError"));
    } finally {
      setIsLoading(false);
    }
  }, [accessToken, t]);

  useEffect(() => {
    reload();
  }, [reload]);

  const patch = (changes: Partial<Draft>) => setDraft((d) => (d ? { ...d, ...changes } : d));

  async function run(action: () => Promise<string | null>) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      setNotice(await action());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.loadError"));
    } finally {
      setBusy(false);
    }
  }

  function save(event: FormEvent) {
    event.preventDefault();
    if (!accessToken || !draft) return;
    run(async () => {
      const result = await putDirectoryConfig(accessToken, toInput(draft));
      if (result.status === "pending_approval") return t("directory.pending");
      await reload();
      if (result.status === "pending_platform") return t("platformApply.pendingPlatform");
      return t("directory.saved");
    });
  }

  function test() {
    if (!accessToken || !draft) return;
    run(async () => {
      await testDirectoryConfig(accessToken, toInput(draft));
      return t("directory.testOk");
    });
  }

  function sync(mode: "full" | "changed") {
    if (!accessToken) return;
    run(async () => {
      await syncDirectory(accessToken, mode);
      setStatus(await getDirectoryStatus(accessToken));
      return t("directory.synced");
    });
  }

  if (isLoading) return <p>{t("common.loading")}</p>;
  if (!draft || !config) {
    return (
      <p className="text-danger" role="alert">
        {error ?? t("common.loadError")}
      </p>
    );
  }

  const counts = (c?: DirectorySyncCounts) =>
    c
      ? t("directory.counts", {
          added: c.added ?? 0,
          updated: c.updated ?? 0,
          failed: c.failed ?? 0,
        })
      : "–";

  return (
    <div className="flex flex-col gap-6">
      <section className="rounded-lg border border-border p-4" aria-labelledby="directory-status">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="directory-status" className="m-0">
            {t("directory.statusHeading")}
          </h2>
          <span className={`badge ${status?.enabled && status.configured ? "ok" : "down"}`}>
            {status?.enabled && status.configured ? t("directory.on") : t("directory.off")}
          </span>
        </div>
        {status?.platform_state && (
          <PlatformStateNote state={status.platform_state} error={status.platform_error} />
        )}
        <dl className="mt-3 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-sm">
          <dt className="opacity-70">{t("directory.users")}</dt>
          <dd className="m-0">
            {t("directory.userCounts", { users: status?.users ?? 0, locked: status?.locked ?? 0 })}
          </dd>
          <dt className="opacity-70">{t("directory.lastSync")}</dt>
          <dd className="m-0 break-words">
            {status?.last_sync
              ? `${new Date(status.last_sync.at).toLocaleString()} · ${t(`directory.mode.${status.last_sync.mode}`)} · ${counts(status.last_sync.users)}`
              : t("directory.never")}
          </dd>
          {status?.last_sync?.groups && (
            <>
              <dt className="opacity-70">{t("directory.groups")}</dt>
              <dd className="m-0">{counts(status.last_sync.groups)}</dd>
            </>
          )}
          <dt className="opacity-70">{t("directory.lastMirror")}</dt>
          <dd className="m-0">
            {status?.last_mirror?.active
              ? `${new Date(status.last_mirror.at).toLocaleString()} · ${t(
                  "directory.mirrorSummary",
                  {
                    groups: status.last_mirror.groups,
                    members: status.last_mirror.members,
                    added: status.last_mirror.members_added ?? 0,
                    removed: status.last_mirror.members_removed ?? 0,
                  }
                )}`
              : t("directory.mirrorOff")}
          </dd>
          <dt className="opacity-70">{t("directory.lastReconcile")}</dt>
          <dd className="m-0">
            {status?.last_reconcile
              ? new Date(status.last_reconcile.at).toLocaleString()
              : t("directory.never")}
          </dd>
        </dl>
        {status?.last_error && (
          <p className="text-danger mt-2 text-sm" role="alert">
            {status.last_error}
          </p>
        )}
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            className={secondaryBtn}
            disabled={busy || !status?.configured || !status.enabled}
            onClick={() => sync("changed")}
          >
            {t("directory.syncChanged")}
          </button>
          <button
            type="button"
            className={secondaryBtn}
            disabled={busy || !status?.configured || !status.enabled}
            onClick={() => sync("full")}
          >
            {t("directory.syncFull")}
          </button>
        </div>
        {status && status.locked_users.length > 0 && (
          <div className="mt-4">
            <h3 className="m-0 mb-2 text-sm font-semibold">{t("directory.lockedHeading")}</h3>
            <ul className="m-0 flex list-none flex-col gap-1 p-0 text-sm">
              {status.locked_users.map((u) => (
                <li
                  key={u.id}
                  className="flex flex-wrap justify-between gap-2 rounded-md border border-border px-2 py-1"
                >
                  <span className="font-mono">{u.username}</span>
                  <span className="opacity-70">
                    {t(`directory.reason.${u.reason ?? "disabled"}`)} ·{" "}
                    {new Date(u.since).toLocaleString()}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      <form className="flex flex-col gap-4 rounded-lg border border-border p-4" onSubmit={save}>
        <p className="m-0 text-sm opacity-80">{t("directory.intro")}</p>

        <fieldset className="rounded-md border border-border p-3">
          <legend className="px-1 text-sm font-semibold">{t("directory.connection")}</legend>
          <div className="form-grid">
            <label className={wide}>
              {t("directory.url")}
              <input
                value={draft.connectionUrl}
                onChange={(e) => patch({ connectionUrl: e.target.value })}
                placeholder="ldaps://dc1.example.org"
                autoComplete="off"
                className={`${fieldInput} font-mono`}
              />
            </label>
            <label>
              {t("directory.vendor")}
              <select
                value={draft.vendor}
                onChange={(e) => patch({ vendor: e.target.value as Draft["vendor"] })}
                className={fieldInput}
              >
                <option value="ad">{t("directory.vendorAd")}</option>
                <option value="other">{t("directory.vendorOther")}</option>
              </select>
            </label>
            <div className="col-span-full flex flex-wrap gap-x-6 gap-y-2 text-sm">
              <label className="!flex-row items-center gap-1">
                <input
                  type="checkbox"
                  checked={draft.startTls}
                  onChange={(e) => patch({ startTls: e.target.checked })}
                />
                {t("directory.startTls")}
              </label>
              <label className="!flex-row items-center gap-1">
                <input
                  type="checkbox"
                  checked={draft.allowInsecure}
                  onChange={(e) => patch({ allowInsecure: e.target.checked })}
                />
                {t("directory.allowInsecure")}
              </label>
            </div>
            <label className={wide}>
              {t("directory.bindDn")}
              <input
                value={draft.bindDn}
                onChange={(e) => patch({ bindDn: e.target.value })}
                placeholder="svc-ogdoc@example.org"
                autoComplete="off"
                className={`${fieldInput} font-mono`}
              />
            </label>
            <label className={wide}>
              {t("directory.bindPassword")}
              <input
                type="password"
                value={draft.bindPassword}
                onChange={(e) => patch({ bindPassword: e.target.value })}
                placeholder={config.has_bind_password ? t("directory.passwordStored") : ""}
                autoComplete="new-password"
                className={fieldInput}
              />
            </label>
          </div>
        </fieldset>

        <fieldset className="rounded-md border border-border p-3">
          <legend className="px-1 text-sm font-semibold">{t("directory.usersHeading")}</legend>
          <div className="form-grid">
            <label className={wide}>
              {t("directory.usersDn")}
              <input
                value={draft.usersDn}
                onChange={(e) => patch({ usersDn: e.target.value })}
                placeholder="OU=Benutzer,DC=example,DC=org"
                className={`${fieldInput} font-mono`}
              />
            </label>
            <label>
              {t("directory.userFilter")}
              <input
                value={draft.userFilter}
                onChange={(e) => patch({ userFilter: e.target.value })}
                placeholder="(memberOf=…)"
                className={`${fieldInput} font-mono`}
              />
            </label>
            <label>
              {t("directory.usernameAttribute")}
              <input
                value={draft.usernameAttribute}
                onChange={(e) => patch({ usernameAttribute: e.target.value })}
                className={`${fieldInput} font-mono`}
              />
            </label>
          </div>
        </fieldset>

        <fieldset className="rounded-md border border-border p-3">
          <legend className="px-1 text-sm font-semibold">{t("directory.groupsHeading")}</legend>
          <div className="form-grid">
            <label className="!flex-row items-center gap-1 col-span-full">
              <input
                type="checkbox"
                checked={draft.groupsEnabled}
                onChange={(e) => patch({ groupsEnabled: e.target.checked })}
              />
              {t("directory.groupsEnabled")}
            </label>
            <label className={wide}>
              {t("directory.groupsDn")}
              <input
                value={draft.groupsDn}
                onChange={(e) => patch({ groupsDn: e.target.value })}
                disabled={!draft.groupsEnabled}
                placeholder="OU=Gruppen,DC=example,DC=org"
                className={`${fieldInput} font-mono`}
              />
            </label>
            <label className={wide}>
              {t("directory.groupFilter")}
              <input
                value={draft.groupFilter}
                onChange={(e) => patch({ groupFilter: e.target.value })}
                disabled={!draft.groupsEnabled}
                className={`${fieldInput} font-mono`}
              />
            </label>
          </div>
          <p className="mb-0 mt-2 text-sm opacity-80">{t("directory.groupsHint")}</p>
          <div className="form-grid mt-4">
            <label className="!flex-row items-center gap-1 col-span-full">
              <input
                type="checkbox"
                checked={draft.groupsMirror}
                disabled={!draft.groupsEnabled}
                onChange={(e) => patch({ groupsMirror: e.target.checked })}
              />
              {t("directory.groupsMirror")}
            </label>
            <label className={wide}>
              {t("directory.groupsAllow")}
              <textarea
                rows={3}
                value={draft.groupsAllow}
                onChange={(e) => patch({ groupsAllow: e.target.value })}
                disabled={!draft.groupsEnabled || !draft.groupsMirror}
                placeholder={"Bauamt\nAmt-*"}
                className={`${fieldInput} font-mono`}
              />
            </label>
          </div>
          <p className="mb-0 mt-2 text-sm opacity-80">{t("directory.mirrorHint")}</p>
        </fieldset>

        <fieldset className="rounded-md border border-border p-3">
          <legend className="px-1 text-sm font-semibold">{t("directory.kerberosHeading")}</legend>
          <div className="form-grid">
            <label className="!flex-row items-center gap-1 col-span-full">
              <input
                type="checkbox"
                checked={draft.kerberosEnabled}
                onChange={(e) => patch({ kerberosEnabled: e.target.checked })}
              />
              {t("directory.kerberosEnabled")}
            </label>
            <label>
              {t("directory.kerberosRealm")}
              <input
                value={draft.kerberosRealm}
                onChange={(e) => patch({ kerberosRealm: e.target.value })}
                disabled={!draft.kerberosEnabled}
                placeholder="EXAMPLE.ORG"
                className={`${fieldInput} font-mono`}
              />
            </label>
            <label className={wide}>
              {t("directory.kerberosPrincipal")}
              <input
                value={draft.kerberosPrincipal}
                onChange={(e) => patch({ kerberosPrincipal: e.target.value })}
                disabled={!draft.kerberosEnabled}
                placeholder="HTTP/sso.example.org@EXAMPLE.ORG"
                className={`${fieldInput} font-mono`}
              />
            </label>
            <label className={wide}>
              {t("directory.kerberosKeytab")}
              <input
                value={draft.kerberosKeytab}
                onChange={(e) => patch({ kerberosKeytab: e.target.value })}
                disabled={!draft.kerberosEnabled}
                placeholder="/opt/keycloak/kerberos/keycloak.keytab"
                className={`${fieldInput} font-mono`}
              />
            </label>
          </div>
          <p className="mb-0 mt-2 text-sm opacity-80">{t("directory.kerberosHint")}</p>
        </fieldset>

        <fieldset className="rounded-md border border-border p-3">
          <legend className="px-1 text-sm font-semibold">{t("directory.syncHeading")}</legend>
          <div className="form-grid">
            <label>
              {t("directory.changedSync")}
              <input
                type="number"
                min={0}
                step="any"
                value={draft.changedSyncMinutes}
                onChange={(e) => patch({ changedSyncMinutes: e.target.value })}
                className={fieldInput}
              />
            </label>
            <label>
              {t("directory.fullSync")}
              <input
                type="number"
                min={0}
                step="any"
                value={draft.fullSyncHours}
                onChange={(e) => patch({ fullSyncHours: e.target.value })}
                className={fieldInput}
              />
            </label>
          </div>
          <p className="mb-0 mt-2 text-sm opacity-80">{t("directory.lockingHint")}</p>
        </fieldset>

        <label className="flex items-center gap-1 text-sm">
          <input
            type="checkbox"
            checked={draft.enabled}
            onChange={(e) => patch({ enabled: e.target.checked })}
          />
          {t("directory.enabled")}
        </label>

        <div className="flex flex-wrap items-center gap-2">
          <button type="submit" className={primaryBtn} disabled={busy}>
            {t("common.save")}
          </button>
          <button type="button" className={secondaryBtn} disabled={busy} onClick={test}>
            {t("directory.test")}
          </button>
        </div>
        {error && (
          <p className="text-danger m-0" role="alert">
            {error}
          </p>
        )}
        {notice && !error && (
          <p className="m-0 text-sm" role="status">
            {notice}
          </p>
        )}
        {config.updated_at && (
          <p className="m-0 text-sm opacity-70">
            {t("directory.updated", {
              at: new Date(config.updated_at).toLocaleString(),
              by: config.updated_by ?? "–",
            })}
          </p>
        )}
      </form>
    </div>
  );
}
