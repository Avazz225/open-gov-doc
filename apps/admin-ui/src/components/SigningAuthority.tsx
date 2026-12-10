"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  createSigningRule,
  deleteSigningRule,
  listGroups,
  listObjectTypes,
  listRoles,
  listSigningRules,
  type Group,
  type ObjectType,
  type Role,
  type SigningKind,
  type SigningRule,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// Signing authority (P109-S3, ADR 0293 Decision 2): who may give the
// Schlusszeichnung and the Billigung on circulation routes - per document
// type (or every type), by role or org unit. A reserved rule is a
// Zeichnungsvorbehalt: where a type has one, only reserved rules count. A
// type no rule names stays unrestricted. Signing i.A. by a rule, i.V. as an
// authorised person's deputy.

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const fieldInput =
  "box-border w-full min-w-0 rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none focus:border-accent focus:ring-2 focus:ring-accent-bg";

const KINDS: SigningKind[] = ["schlusszeichnen", "billigen"];

export function SigningAuthority() {
  const { t } = useI18n();
  const { accessToken } = useAuth();
  const [rules, setRules] = useState<SigningRule[]>([]);
  const [types, setTypes] = useState<ObjectType[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [groups, setGroups] = useState<Group[]>([]);
  const [objectTypeId, setObjectTypeId] = useState("");
  const [kinds, setKinds] = useState<SigningKind[]>(["schlusszeichnen"]);
  const [principalType, setPrincipalType] = useState<"role" | "group">("role");
  const [principalName, setPrincipalName] = useState("");
  const [reserved, setReserved] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!accessToken) return;
    try {
      const [loadedRules, loadedTypes, loadedRoles, loadedGroups] = await Promise.all([
        listSigningRules(accessToken),
        listObjectTypes(accessToken),
        listRoles(accessToken),
        listGroups(accessToken),
      ]);
      setRules(loadedRules);
      setTypes(loadedTypes.filter((type) => type.applies_to === "document"));
      setRoles(loadedRoles);
      setGroups(loadedGroups);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("signingAuthority.loadError"));
    }
  }, [accessToken, t]);

  useEffect(() => {
    void load();
  }, [load]);

  const typeName = (id: number | null) =>
    id === null
      ? t("signingAuthority.everyType")
      : (types.find((type) => type.id === id)?.name ?? `#${id}`);

  async function add(event: FormEvent) {
    event.preventDefault();
    if (!accessToken || !principalName || kinds.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      await createSigningRule(accessToken, {
        object_type_id: objectTypeId ? Number(objectTypeId) : null,
        kinds,
        principal_type: principalType,
        principal_name: principalName,
        reserved,
        note,
      });
      setPrincipalName("");
      setReserved(false);
      setNote("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("signingAuthority.saveError"));
    } finally {
      setBusy(false);
    }
  }

  async function remove(rule: SigningRule) {
    if (!accessToken) return;
    setError(null);
    try {
      await deleteSigningRule(accessToken, rule.id);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("signingAuthority.saveError"));
    }
  }

  const names =
    principalType === "role" ? roles.map((role) => role.name) : groups.map((group) => group.name);

  return (
    <div className="flex flex-col gap-4">
      <p className="m-0 text-sm opacity-80">{t("signingAuthority.hint")}</p>
      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}
      {rules.length === 0 ? (
        <p className="italic opacity-70">{t("signingAuthority.none")}</p>
      ) : (
        <table className="data-table">
          <thead>
            <tr>
              <th>{t("signingAuthority.type")}</th>
              <th>{t("signingAuthority.kinds")}</th>
              <th>{t("signingAuthority.who")}</th>
              <th>{t("signingAuthority.reserved")}</th>
              <th>{t("signingAuthority.note")}</th>
              <th>
                <span className="sr-only">{t("signingAuthority.actions")}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {rules.map((rule) => (
              <tr key={rule.id}>
                <td>{typeName(rule.object_type_id)}</td>
                <td>{rule.kinds.map((kind) => t(`signingAuthority.kind.${kind}`)).join(", ")}</td>
                <td>
                  {t(`signingAuthority.principal.${rule.principal_type}`)}: {rule.principal_name}
                </td>
                <td>{rule.reserved ? t("signingAuthority.yes") : ""}</td>
                <td>{rule.note}</td>
                <td>
                  <button
                    type="button"
                    className={secondaryBtn}
                    aria-label={t("signingAuthority.remove", { who: rule.principal_name })}
                    onClick={() => remove(rule)}
                  >
                    ×
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <form
        className="grid gap-3 rounded-md border border-border p-3 sm:grid-cols-2"
        aria-label={t("signingAuthority.addHeading")}
        onSubmit={add}
      >
        <h3 className="m-0 text-base sm:col-span-2">{t("signingAuthority.addHeading")}</h3>
        <label className="flex flex-col gap-1 text-sm">
          {t("signingAuthority.type")}
          <select
            className={fieldInput}
            value={objectTypeId}
            onChange={(e) => setObjectTypeId(e.target.value)}
          >
            <option value="">{t("signingAuthority.everyType")}</option>
            {types.map((type) => (
              <option key={type.id} value={type.id}>
                {type.name}
              </option>
            ))}
          </select>
        </label>
        <fieldset className="flex flex-col gap-1 text-sm">
          <legend>{t("signingAuthority.kinds")}</legend>
          {KINDS.map((kind) => (
            <label key={kind} className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={kinds.includes(kind)}
                onChange={(e) =>
                  setKinds((prev) =>
                    e.target.checked ? [...prev, kind] : prev.filter((k) => k !== kind)
                  )
                }
              />
              {t(`signingAuthority.kind.${kind}`)}
            </label>
          ))}
        </fieldset>
        <label className="flex flex-col gap-1 text-sm">
          {t("signingAuthority.principalType")}
          <select
            className={fieldInput}
            value={principalType}
            onChange={(e) => {
              setPrincipalType(e.target.value as "role" | "group");
              setPrincipalName("");
            }}
          >
            <option value="role">{t("signingAuthority.principal.role")}</option>
            <option value="group">{t("signingAuthority.principal.group")}</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          {t("signingAuthority.who")}
          <select
            className={fieldInput}
            value={principalName}
            required
            onChange={(e) => setPrincipalName(e.target.value)}
          >
            <option value="">{t("signingAuthority.choose")}</option>
            {names.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm sm:col-span-2">
          <input
            type="checkbox"
            checked={reserved}
            onChange={(e) => setReserved(e.target.checked)}
          />
          {t("signingAuthority.reservedLabel")}
        </label>
        <label className="flex flex-col gap-1 text-sm sm:col-span-2">
          {t("signingAuthority.note")}
          <input
            className={fieldInput}
            value={note}
            maxLength={1024}
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
        <div className="sm:col-span-2">
          <button
            type="submit"
            className={primaryBtn}
            disabled={busy || !principalName || kinds.length === 0}
          >
            {t("signingAuthority.add")}
          </button>
        </div>
      </form>
    </div>
  );
}
