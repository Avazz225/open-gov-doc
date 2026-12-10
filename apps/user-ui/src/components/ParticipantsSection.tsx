"use client";

import { useEffect, useState } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  createContactLink,
  deleteContactLink,
  listContactLinks,
  type ContactLink,
  type ContactLinkRole,
  type ContactRef,
  type ContactTargetKind,
} from "@/lib/api";
import { ContactPicker } from "./ContactPicker";

// The Beteiligte of a document, file or case (P108-S5b, ADR 0292 Decision
// 2): contacts of the shared address book linked in a role - sender,
// recipient or participant with an optional free label. Reading needs the
// right to read the object, linking and unlinking the right to change it;
// contact-service checks both, the section shows its refusal.

const ROLES: ContactLinkRole[] = ["sender", "recipient", "participant"];

const fieldInput =
  "box-border rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";
const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50";

export function ParticipantsSection({
  token,
  targetKind,
  targetId,
}: {
  token: string | null;
  targetKind: ContactTargetKind;
  targetId: string;
}) {
  const { t } = useI18n();
  const [links, setLinks] = useState<ContactLink[] | null>(null);
  const [picked, setPicked] = useState<ContactRef | null>(null);
  const [role, setRole] = useState<ContactLinkRole>("sender");
  const [roleLabel, setRoleLabel] = useState("");
  const [isBusy, setIsBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    setLinks(null);
    setError(null);
    listContactLinks(token, targetKind, targetId)
      .then((rows) => {
        if (!cancelled) setLinks(rows);
      })
      .catch((err) => {
        if (cancelled) return;
        setLinks([]);
        setError(err instanceof ApiError ? err.message : t("participants.loadError"));
      });
    return () => {
      cancelled = true;
    };
  }, [token, targetKind, targetId, t]);

  const roleText = (link: Pick<ContactLink, "role" | "role_label">) =>
    link.role_label
      ? `${t(`participants.role.${link.role}`)}: ${link.role_label}`
      : t(`participants.role.${link.role}`);

  async function add() {
    if (!token || !picked) return;
    setIsBusy(true);
    setError(null);
    try {
      const link = await createContactLink(token, {
        contact_id: picked.id,
        target_kind: targetKind,
        target_id: targetId,
        role,
        role_label: role === "participant" ? roleLabel.trim() : "",
      });
      setLinks((prev) => [...(prev ?? []), link]);
      setPicked(null);
      setRoleLabel("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("participants.saveError"));
    } finally {
      setIsBusy(false);
    }
  }

  async function remove(link: ContactLink) {
    if (!token) return;
    setError(null);
    try {
      await deleteContactLink(token, link.id);
      setLinks((prev) => (prev ?? []).filter((other) => other.id !== link.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("participants.saveError"));
    }
  }

  return (
    <section className="participants-section mt-4" aria-label={t("participants.heading")}>
      <h3 className="m-0 mb-2 text-sm font-semibold">{t("participants.heading")}</h3>
      {links === null ? (
        <p className="text-sm opacity-70">{t("common.loading")}</p>
      ) : links.length === 0 ? (
        <p className="text-sm italic opacity-70">{t("participants.empty")}</p>
      ) : (
        <ul className="m-0 mb-2 list-none p-0">
          {links.map((link) => (
            <li key={link.id} className="flex items-center justify-between gap-2 py-0.5 text-sm">
              <span>
                <span className="opacity-70">{roleText(link)}</span> · {link.contact.display_name}
              </span>
              <button
                type="button"
                className="border-0 bg-transparent px-1 text-fg"
                aria-label={t("participants.remove", { name: link.contact.display_name })}
                onClick={() => remove(link)}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}

      {picked ? (
        <div className="flex flex-col gap-2">
          <p className="m-0 text-sm">
            {t("participants.picked")}: <strong>{picked.display_name}</strong>{" "}
            <button
              type="button"
              className="border-0 bg-transparent p-0 text-sm text-accent underline"
              onClick={() => setPicked(null)}
            >
              {t("participants.change")}
            </button>
          </p>
          <label>
            {t("participants.roleLabel")}
            <select
              className={fieldInput}
              value={role}
              onChange={(event) => setRole(event.target.value as ContactLinkRole)}
            >
              {ROLES.map((value) => (
                <option key={value} value={value}>
                  {t(`participants.role.${value}`)}
                </option>
              ))}
            </select>
          </label>
          {role === "participant" && (
            <label>
              {t("participants.freeLabel")}
              <input
                type="text"
                className={fieldInput}
                value={roleLabel}
                maxLength={128}
                placeholder={t("participants.freeLabelPlaceholder")}
                onChange={(event) => setRoleLabel(event.target.value)}
              />
            </label>
          )}
          <button type="button" className={primaryBtn} disabled={isBusy} onClick={add}>
            {t("participants.add")}
          </button>
        </div>
      ) : (
        <ContactPicker
          token={token}
          label={t("participants.pick")}
          fieldInput={fieldInput}
          onPick={setPicked}
        />
      )}

      {error && (
        <p className="text-sm text-danger" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
