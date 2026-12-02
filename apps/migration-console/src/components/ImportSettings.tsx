"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  deleteImportConnection,
  deleteImportMapping,
  listImportConnections,
  listImportMappings,
  saveImportConnection,
  saveImportMapping,
  testImportConnection,
  type ImportConnection,
  type ImportMapping,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { card, dangerBtn, fieldInput, fieldLabel, primaryBtn, secondaryBtn, td, th } from "./importStyles";

// Saved mappings and CMIS connections of the import area (P105-S6, ADR 0283
// Decisions 5 and 6). A mapping is edited as JSON with a template; a
// connection's password is write-only.
const TEMPLATE = {
  principals: { mueller: { type: "user", name: "m.mueller" }, Bauamt: { type: "group", name: "Bauamt" } },
  pass_through_users: false,
  rights: { read: "Lesen", write: "Bearbeiten", delete: "Vollzugriff", full: "Vollzugriff" },
  types: [{ path: "Rechnungen/**", object_type: "Eingangsrechnung" }],
  attributes: { Az: { attribute: "Aktenzeichen" } },
};

export function ImportMappings() {
  const { accessToken } = useAuth();
  const { t, locale } = useI18n();
  const [mappings, setMappings] = useState<ImportMapping[]>([]);
  const [editing, setEditing] = useState<ImportMapping | "new" | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(() => {
    if (!accessToken) return;
    listImportMappings(accessToken).then(setMappings).catch(() => setError(t("common.loadError")));
  }, [accessToken, t]);
  useEffect(reload, [reload]);

  function open(mapping: ImportMapping | "new") {
    setEditing(mapping);
    setError(null);
    setName(mapping === "new" ? "" : mapping.name);
    setDescription(mapping === "new" ? "" : mapping.description ?? "");
    setText(JSON.stringify(mapping === "new" ? TEMPLATE : mapping.body, null, 2));
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!accessToken || editing === null) return;
    let body: Record<string, unknown>;
    try {
      body = JSON.parse(text);
    } catch {
      setError(t("imports.mappingJsonError"));
      return;
    }
    try {
      await saveImportMapping(accessToken, { name, description: description || null, body }, editing === "new" ? undefined : editing.id);
      setEditing(null);
      reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.actionError"));
    }
  }

  return (
    <section>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <p className="m-0 max-w-[70ch] text-sm opacity-80">{t("imports.mappingsHint")}</p>
        <button type="button" className={primaryBtn} onClick={() => open("new")}>
          {t("imports.mappingNew")}
        </button>
      </div>
      {editing !== null && (
        <form onSubmit={save} className={`${card} mb-4 flex flex-col gap-2`}>
          <label className="flex flex-col gap-1">
            <span className={fieldLabel}>{t("imports.nameLabel")}</span>
            <input value={name} onChange={(e) => setName(e.target.value)} required className={fieldInput} />
          </label>
          <label className="flex flex-col gap-1">
            <span className={fieldLabel}>{t("imports.descriptionLabel")}</span>
            <input value={description} onChange={(e) => setDescription(e.target.value)} className={fieldInput} />
          </label>
          <label className="flex flex-col gap-1">
            <span className={fieldLabel}>{t("imports.mappingBodyLabel")}</span>
            <textarea
              value={text}
              onChange={(e) => setText(e.target.value)}
              rows={16}
              spellCheck={false}
              className={`${fieldInput} font-mono text-xs`}
            />
          </label>
          <p className="m-0 text-xs opacity-70">{t("imports.mappingBodyHint")}</p>
          {error && (
            <p className="m-0 text-danger" role="alert">
              {error}
            </p>
          )}
          <div className="flex gap-3">
            <button type="submit" className={primaryBtn}>
              {t("imports.save")}
            </button>
            <button type="button" className={secondaryBtn} onClick={() => setEditing(null)}>
              {t("common.cancel")}
            </button>
          </div>
        </form>
      )}
      {mappings.length === 0 ? (
        <p className="italic opacity-70">{t("imports.mappingsEmpty")}</p>
      ) : (
        <div
          className="dms-scroll-x"
          // P105-S22 (WCAG 2.1.1): a scrolling box is reachable and named.
          role="group"
          aria-label={t("common.scrollRegion")}
          tabIndex={0}
        >
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <th className={th}>{t("imports.nameColumn")}</th>
                <th className={th}>{t("imports.descriptionLabel")}</th>
                <th className={th}>{t("imports.updatedColumn")}</th>
                <th className={th} />
              </tr>
            </thead>
            <tbody>
              {mappings.map((mapping) => (
                <tr key={mapping.id}>
                  <td className={`${td} font-semibold`}>{mapping.name}</td>
                  <td className={`${td} text-sm`}>{mapping.description}</td>
                  <td className={`${td} whitespace-nowrap text-sm`}>{new Date(mapping.updated_at).toLocaleString(locale)}</td>
                  <td className={`${td} whitespace-nowrap`}>
                    <button type="button" className={secondaryBtn} onClick={() => open(mapping)}>
                      {t("imports.edit")}
                    </button>{" "}
                    <button
                      type="button"
                      className={dangerBtn}
                      onClick={async () => {
                        if (!window.confirm(t("imports.confirmDeleteMapping", { name: mapping.name }))) return;
                        await deleteImportMapping(accessToken!, mapping.id).catch(() => setError(t("common.actionError")));
                        reload();
                      }}
                    >
                      {t("common.delete")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const EMPTY = { name: "", url: "", binding: "browser" as const, repository_id: "", username: "", password: "", verify_tls: true };

export function ImportConnections() {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [connections, setConnections] = useState<ImportConnection[]>([]);
  const [editing, setEditing] = useState<ImportConnection | "new" | null>(null);
  const [form, setForm] = useState<{
    name: string;
    url: string;
    binding: "browser" | "atompub";
    repository_id: string;
    username: string;
    password: string;
    verify_tls: boolean;
  }>(EMPTY);
  const [clearPassword, setClearPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tests, setTests] = useState<Record<string, string>>({});

  const reload = useCallback(() => {
    if (!accessToken) return;
    listImportConnections(accessToken).then(setConnections).catch(() => setError(t("common.loadError")));
  }, [accessToken, t]);
  useEffect(reload, [reload]);

  function open(connection: ImportConnection | "new") {
    setEditing(connection);
    setError(null);
    setClearPassword(false);
    setForm(
      connection === "new"
        ? EMPTY
        : {
            name: connection.name,
            url: connection.url,
            binding: connection.binding,
            repository_id: connection.repository_id ?? "",
            username: connection.username ?? "",
            password: "",
            verify_tls: connection.verify_tls,
          }
    );
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!accessToken || editing === null) return;
    try {
      await saveImportConnection(
        accessToken,
        {
          ...form,
          repository_id: form.repository_id || null,
          username: form.username || null,
          password: form.password || null,
          clear_password: clearPassword,
        },
        editing === "new" ? undefined : editing.id
      );
      setEditing(null);
      reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.actionError"));
    }
  }

  async function test(connection: ImportConnection) {
    setTests((current) => ({ ...current, [connection.id]: t("imports.testing") }));
    try {
      const info = await testImportConnection(accessToken!, connection.id);
      setTests((current) => ({
        ...current,
        [connection.id]: t("imports.testOk", {
          name: info.repository_name ?? "",
          version: info.cmis_version ?? "?",
          changes: info.capability_changes ?? "none",
          acl: info.capability_acl ?? "none",
        }),
      }));
    } catch (err) {
      setTests((current) => ({
        ...current,
        [connection.id]: `✗ ${err instanceof ApiError ? err.message : t("common.actionError")}`,
      }));
    }
  }

  const set = (key: keyof typeof form) => (value: string | boolean) => setForm((current) => ({ ...current, [key]: value }));

  return (
    <section>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <p className="m-0 max-w-[70ch] text-sm opacity-80">{t("imports.connectionsHint")}</p>
        <button type="button" className={primaryBtn} onClick={() => open("new")}>
          {t("imports.connectionNew")}
        </button>
      </div>
      {editing !== null && (
        <form onSubmit={save} className={`${card} mb-4 grid gap-3 md:grid-cols-2`}>
          <label className="flex flex-col gap-1">
            <span className={fieldLabel}>{t("imports.nameLabel")}</span>
            <input value={form.name} onChange={(e) => set("name")(e.target.value)} required className={fieldInput} />
          </label>
          <label className="flex flex-col gap-1">
            <span className={fieldLabel}>{t("imports.bindingLabel")}</span>
            <select value={form.binding} onChange={(e) => set("binding")(e.target.value)} className={fieldInput}>
              <option value="browser">Browser Binding (CMIS 1.1)</option>
              <option value="atompub">AtomPub (CMIS 1.0/1.1)</option>
            </select>
          </label>
          <label className="flex flex-col gap-1 md:col-span-2">
            <span className={fieldLabel}>{t("imports.urlLabel")}</span>
            <input
              value={form.url}
              onChange={(e) => set("url")(e.target.value)}
              placeholder="https://altes-dms.intern/cmis/browser"
              required
              className={`${fieldInput} font-mono`}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className={fieldLabel}>{t("imports.repositoryLabel")}</span>
            <input value={form.repository_id} onChange={(e) => set("repository_id")(e.target.value)} className={fieldInput} />
          </label>
          <label className="flex flex-col gap-1">
            <span className={fieldLabel}>{t("imports.usernameLabel")}</span>
            <input value={form.username} onChange={(e) => set("username")(e.target.value)} autoComplete="off" className={fieldInput} />
          </label>
          <label className="flex flex-col gap-1">
            <span className={fieldLabel}>{t("imports.passwordLabel")}</span>
            <input
              type="password"
              value={form.password}
              onChange={(e) => set("password")(e.target.value)}
              autoComplete="new-password"
              placeholder={editing !== "new" && editing.has_password ? t("imports.passwordKept") : ""}
              className={fieldInput}
            />
          </label>
          <div className="flex flex-col justify-end gap-1 text-sm">
            {editing !== "new" && editing.has_password && (
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={clearPassword} onChange={(e) => setClearPassword(e.target.checked)} />
                {t("imports.passwordClear")}
              </label>
            )}
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={form.verify_tls} onChange={(e) => set("verify_tls")(e.target.checked)} />
              {t("imports.verifyTls")}
            </label>
          </div>
          {error && (
            <p className="m-0 text-danger md:col-span-2" role="alert">
              {error}
            </p>
          )}
          <div className="flex gap-3 md:col-span-2">
            <button type="submit" className={primaryBtn}>
              {t("imports.save")}
            </button>
            <button type="button" className={secondaryBtn} onClick={() => setEditing(null)}>
              {t("common.cancel")}
            </button>
          </div>
        </form>
      )}
      {connections.length === 0 ? (
        <p className="italic opacity-70">{t("imports.connectionsEmpty")}</p>
      ) : (
        <ul className="m-0 flex list-none flex-col gap-3 p-0">
          {connections.map((connection) => (
            <li key={connection.id} className={card}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="font-semibold">{connection.name}</div>
                  <code className="block break-all font-mono text-xs opacity-80">{connection.url}</code>
                  <div className="text-xs opacity-80">
                    {connection.binding === "browser" ? "Browser Binding" : "AtomPub"}
                    {connection.username && ` · ${connection.username}`} ·{" "}
                    {connection.has_password ? t("imports.passwordStored") : t("imports.passwordNone")}
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button type="button" className={secondaryBtn} onClick={() => test(connection)}>
                    {t("imports.test")}
                  </button>
                  <button type="button" className={secondaryBtn} onClick={() => open(connection)}>
                    {t("imports.edit")}
                  </button>
                  <button
                    type="button"
                    className={dangerBtn}
                    onClick={async () => {
                      if (!window.confirm(t("imports.confirmDeleteConnection", { name: connection.name }))) return;
                      await deleteImportConnection(accessToken!, connection.id).catch(() => setError(t("common.actionError")));
                      reload();
                    }}
                  >
                    {t("common.delete")}
                  </button>
                </div>
              </div>
              {tests[connection.id] && <p className="m-0 mt-2 text-sm">{tests[connection.id]}</p>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
