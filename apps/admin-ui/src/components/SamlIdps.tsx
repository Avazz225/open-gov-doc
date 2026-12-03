"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import { PlatformStateNote } from "./PlatformStateNote";
import {
  ApiError,
  deleteSamlIdp,
  listSamlIdps,
  putSamlIdp,
  type SamlIdp,
  type SamlIdpInput,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// SAML 2.0 identity providers (P105-S10, ADR 0284): one card per IdP with
// what its administrator needs from OG Doc (entity id, ACS URL, metadata),
// and one form to add or edit. The metadata come as a URL Keycloak reads,
// or as pasted XML.

type Draft = {
  alias: string;
  displayName: string;
  enabled: boolean;
  hideOnLogin: boolean;
  metadataSource: "url" | "xml";
  metadataUrl: string;
  metadataXml: string;
  nameIdFormat: SamlIdpInput["name_id_format"];
  principalAttribute: string;
  emailAttribute: string;
  firstNameAttribute: string;
  lastNameAttribute: string;
  groupsAttribute: string;
  groups: string;
  wantAssertionsSigned: boolean;
  linkExisting: boolean;
};

const EMPTY: Draft = {
  alias: "",
  displayName: "",
  enabled: true,
  hideOnLogin: false,
  metadataSource: "url",
  metadataUrl: "",
  metadataXml: "",
  nameIdFormat: "unspecified",
  principalAttribute: "",
  emailAttribute: "email",
  firstNameAttribute: "givenName",
  lastNameAttribute: "surname",
  groupsAttribute: "groups",
  groups: "",
  wantAssertionsSigned: true,
  linkExisting: true,
};

function toDraft(idp: SamlIdp): Draft {
  return {
    alias: idp.alias,
    displayName: idp.display_name,
    enabled: idp.enabled,
    hideOnLogin: idp.hide_on_login,
    metadataSource: idp.metadata_url ? "url" : "xml",
    metadataUrl: idp.metadata_url ?? "",
    metadataXml: "",
    nameIdFormat: idp.name_id_format,
    principalAttribute: idp.principal_attribute ?? "",
    emailAttribute: idp.email_attribute,
    firstNameAttribute: idp.first_name_attribute,
    lastNameAttribute: idp.last_name_attribute,
    groupsAttribute: idp.groups_attribute,
    groups: idp.groups.join("\n"),
    wantAssertionsSigned: idp.want_assertions_signed,
    linkExisting: idp.link_existing,
  };
}

function toInput(draft: Draft): SamlIdpInput {
  return {
    display_name: draft.displayName.trim(),
    enabled: draft.enabled,
    hide_on_login: draft.hideOnLogin,
    metadata_url: draft.metadataSource === "url" ? draft.metadataUrl.trim() || null : null,
    metadata_xml: draft.metadataSource === "xml" ? draft.metadataXml.trim() || null : null,
    name_id_format: draft.nameIdFormat,
    principal_attribute: draft.principalAttribute.trim() || null,
    email_attribute: draft.emailAttribute.trim(),
    first_name_attribute: draft.firstNameAttribute.trim(),
    last_name_attribute: draft.lastNameAttribute.trim(),
    groups_attribute: draft.groupsAttribute.trim() || "groups",
    groups: draft.groups
      .split("\n")
      .map((line) => line.trim())
      .filter((line) => line.length > 0),
    want_assertions_signed: draft.wantAssertionsSigned,
    link_existing: draft.linkExisting,
  };
}

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const fieldInput =
  "box-border w-full min-w-0 rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none focus:border-accent focus:ring-2 focus:ring-accent-bg";
const wide = "col-span-full";
const checkLabel = "!flex-row items-center gap-1";

export function SamlIdps() {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [idps, setIdps] = useState<SamlIdp[] | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!accessToken) return;
    try {
      setIdps(await listSamlIdps(accessToken));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.loadError"));
      setIdps([]);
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
    const alias = draft.alias.trim();
    run(async () => {
      const result = await putSamlIdp(accessToken, alias, toInput(draft));
      if (result.status === "pending_approval") return t("saml.pending");
      setDraft(null);
      setEditing(null);
      await reload();
      if (result.status === "pending_platform") return t("platformApply.pendingPlatform");
      return t("saml.saved");
    });
  }

  function remove(idp: SamlIdp) {
    if (!accessToken || !window.confirm(t("saml.confirmDelete", { name: idp.display_name })))
      return;
    run(async () => {
      await deleteSamlIdp(accessToken, idp.alias);
      await reload();
      return t("saml.deleted");
    });
  }

  if (idps === null) return <p>{t("common.loading")}</p>;

  return (
    <div className="flex flex-col gap-6">
      <p className="m-0 text-sm opacity-80">{t("saml.intro")}</p>

      {idps.length === 0 && !draft && <p className="m-0 italic opacity-70">{t("saml.empty")}</p>}

      {idps.map((idp) => (
        <section
          key={idp.alias}
          className="rounded-lg border border-border p-4"
          aria-label={idp.display_name}
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="m-0 break-words">
              {idp.display_name}{" "}
              <span className="text-sm font-normal opacity-70">({idp.alias})</span>
            </h2>
            <span className={`badge ${idp.enabled ? "ok" : "down"}`}>
              {idp.enabled ? t("saml.on") : t("saml.off")}
            </span>
          </div>
          {idp.platform_state && (
            <PlatformStateNote state={idp.platform_state} error={idp.platform_error} />
          )}
          <dl className="mt-3 grid grid-cols-1 gap-x-4 gap-y-1 text-sm sm:grid-cols-[auto_minmax(0,1fr)]">
            <dt className="opacity-70">{t("saml.idpEntityId")}</dt>
            <dd className="m-0 break-all font-mono">{idp.idp_entity_id ?? "–"}</dd>
            <dt className="opacity-70">{t("saml.ssoUrl")}</dt>
            <dd className="m-0 break-all font-mono">{idp.sso_url ?? "–"}</dd>
            <dt className="opacity-70">{t("saml.groups")}</dt>
            <dd className="m-0">
              {idp.groups.length ? idp.groups.join(", ") : t("saml.noGroups")}
            </dd>
            <dt className="opacity-70">{t("saml.firstLogin")}</dt>
            <dd className="m-0">
              {idp.link_existing ? t("saml.linkExistingShort") : t("saml.createOnlyShort")}
            </dd>
          </dl>
          <h3 className="mb-1 mt-4 text-sm font-semibold">{t("saml.spHeading")}</h3>
          <dl className="m-0 grid grid-cols-1 gap-x-4 gap-y-1 text-sm sm:grid-cols-[auto_minmax(0,1fr)]">
            <dt className="opacity-70">{t("saml.spEntityId")}</dt>
            <dd className="m-0 break-all font-mono">{idp.sp.entity_id}</dd>
            <dt className="opacity-70">{t("saml.spAcsUrl")}</dt>
            <dd className="m-0 break-all font-mono">{idp.sp.acs_url}</dd>
            <dt className="opacity-70">{t("saml.spMetadata")}</dt>
            <dd className="m-0 break-all font-mono">{idp.sp.metadata_url}</dd>
          </dl>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              className={secondaryBtn}
              disabled={busy}
              onClick={() => {
                setDraft(toDraft(idp));
                setEditing(idp.alias);
              }}
            >
              {t("saml.edit")}
            </button>
            <button
              type="button"
              className={secondaryBtn}
              disabled={busy}
              onClick={() => remove(idp)}
            >
              {t("common.delete")}
            </button>
          </div>
        </section>
      ))}

      {!draft && (
        <div>
          <button
            type="button"
            className={primaryBtn}
            onClick={() => {
              setDraft({ ...EMPTY });
              setEditing(null);
            }}
          >
            {t("saml.add")}
          </button>
        </div>
      )}

      {draft && (
        <form className="flex flex-col gap-4 rounded-lg border border-border p-4" onSubmit={save}>
          <h2 className="m-0">
            {editing ? t("saml.editHeading", { name: draft.displayName }) : t("saml.newHeading")}
          </h2>
          <div className="form-grid">
            <label>
              {t("saml.alias")}
              <input
                value={draft.alias}
                onChange={(e) => patch({ alias: e.target.value.toLowerCase() })}
                disabled={editing !== null}
                required
                pattern="[a-z0-9][a-z0-9-]{1,62}"
                placeholder="adfs"
                className={`${fieldInput} font-mono`}
              />
            </label>
            <label>
              {t("saml.displayName")}
              <input
                value={draft.displayName}
                onChange={(e) => patch({ displayName: e.target.value })}
                required
                placeholder="ADFS Stadtverwaltung"
                className={fieldInput}
              />
            </label>
            <div className="col-span-full flex flex-wrap gap-x-6 gap-y-2 text-sm">
              <label className={checkLabel}>
                <input
                  type="checkbox"
                  checked={draft.enabled}
                  onChange={(e) => patch({ enabled: e.target.checked })}
                />
                {t("saml.enabled")}
              </label>
              <label className={checkLabel}>
                <input
                  type="checkbox"
                  checked={draft.hideOnLogin}
                  onChange={(e) => patch({ hideOnLogin: e.target.checked })}
                />
                {t("saml.hideOnLogin")}
              </label>
            </div>
          </div>

          <fieldset className="rounded-md border border-border p-3">
            <legend className="px-1 text-sm font-semibold">{t("saml.metadataHeading")}</legend>
            <div className="form-grid">
              <div
                className="col-span-full flex flex-wrap gap-x-6 gap-y-2 text-sm"
                role="radiogroup"
              >
                <label className={checkLabel}>
                  <input
                    type="radio"
                    name="metadata-source"
                    checked={draft.metadataSource === "url"}
                    onChange={() => patch({ metadataSource: "url" })}
                  />
                  {t("saml.metadataUrlOption")}
                </label>
                <label className={checkLabel}>
                  <input
                    type="radio"
                    name="metadata-source"
                    checked={draft.metadataSource === "xml"}
                    onChange={() => patch({ metadataSource: "xml" })}
                  />
                  {t("saml.metadataXmlOption")}
                </label>
              </div>
              {draft.metadataSource === "url" ? (
                <label className={wide}>
                  {t("saml.metadataUrl")}
                  <input
                    value={draft.metadataUrl}
                    onChange={(e) => patch({ metadataUrl: e.target.value })}
                    required
                    placeholder="https://adfs.example.org/FederationMetadata/2007-06/FederationMetadata.xml"
                    className={`${fieldInput} font-mono`}
                  />
                </label>
              ) : (
                <label className={wide}>
                  {t("saml.metadataXml")}
                  <textarea
                    rows={5}
                    value={draft.metadataXml}
                    onChange={(e) => patch({ metadataXml: e.target.value })}
                    required={editing === null}
                    placeholder={editing ? t("saml.metadataXmlKeep") : "<EntityDescriptor …>"}
                    className={`${fieldInput} font-mono`}
                  />
                </label>
              )}
              <label className={`${checkLabel} col-span-full text-sm`}>
                <input
                  type="checkbox"
                  checked={draft.wantAssertionsSigned}
                  onChange={(e) => patch({ wantAssertionsSigned: e.target.checked })}
                />
                {t("saml.wantAssertionsSigned")}
              </label>
            </div>
          </fieldset>

          <fieldset className="rounded-md border border-border p-3">
            <legend className="px-1 text-sm font-semibold">{t("saml.identityHeading")}</legend>
            <div className="form-grid">
              <label>
                {t("saml.nameIdFormat")}
                <select
                  value={draft.nameIdFormat}
                  onChange={(e) => patch({ nameIdFormat: e.target.value as Draft["nameIdFormat"] })}
                  className={fieldInput}
                >
                  {(["unspecified", "email", "persistent", "transient"] as const).map((f) => (
                    <option key={f} value={f}>
                      {t(`saml.nameId.${f}`)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t("saml.principalAttribute")}
                <input
                  value={draft.principalAttribute}
                  onChange={(e) => patch({ principalAttribute: e.target.value })}
                  placeholder="upn"
                  className={`${fieldInput} font-mono`}
                />
              </label>
              <label>
                {t("saml.emailAttribute")}
                <input
                  value={draft.emailAttribute}
                  onChange={(e) => patch({ emailAttribute: e.target.value })}
                  className={`${fieldInput} font-mono`}
                />
              </label>
              <label>
                {t("saml.firstNameAttribute")}
                <input
                  value={draft.firstNameAttribute}
                  onChange={(e) => patch({ firstNameAttribute: e.target.value })}
                  className={`${fieldInput} font-mono`}
                />
              </label>
              <label>
                {t("saml.lastNameAttribute")}
                <input
                  value={draft.lastNameAttribute}
                  onChange={(e) => patch({ lastNameAttribute: e.target.value })}
                  className={`${fieldInput} font-mono`}
                />
              </label>
              <label className={`${checkLabel} col-span-full text-sm`}>
                <input
                  type="checkbox"
                  checked={draft.linkExisting}
                  onChange={(e) => patch({ linkExisting: e.target.checked })}
                />
                {t("saml.linkExisting")}
              </label>
            </div>
            <p className="mb-0 mt-2 text-sm opacity-80">{t("saml.linkExistingHint")}</p>
          </fieldset>

          <fieldset className="rounded-md border border-border p-3">
            <legend className="px-1 text-sm font-semibold">{t("saml.groupsHeading")}</legend>
            <div className="form-grid">
              <label>
                {t("saml.groupsAttribute")}
                <input
                  value={draft.groupsAttribute}
                  onChange={(e) => patch({ groupsAttribute: e.target.value })}
                  className={`${fieldInput} font-mono`}
                />
              </label>
              <label className={wide}>
                {t("saml.groupsList")}
                <textarea
                  rows={3}
                  value={draft.groups}
                  onChange={(e) => patch({ groups: e.target.value })}
                  placeholder={"Extern\nProjekt-Neubau"}
                  className={`${fieldInput} font-mono`}
                />
              </label>
            </div>
            <p className="mb-0 mt-2 text-sm opacity-80">{t("saml.groupsHint")}</p>
          </fieldset>

          <div className="flex flex-wrap items-center gap-2">
            <button type="submit" className={primaryBtn} disabled={busy}>
              {t("common.save")}
            </button>
            <button
              type="button"
              className={secondaryBtn}
              disabled={busy}
              onClick={() => {
                setDraft(null);
                setEditing(null);
              }}
            >
              {t("common.cancel")}
            </button>
          </div>
        </form>
      )}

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
    </div>
  );
}
