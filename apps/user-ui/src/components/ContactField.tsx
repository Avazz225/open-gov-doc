"use client";

import { useEffect, useState } from "react";
import { useI18n } from "@/i18n";
import { getContact, type ObjectTypeAttribute } from "@/lib/api";
import { ContactPicker } from "./ContactPicker";

// A `contact` attribute (P108-S5b, ADR 0292 Decision 2): the stored value is
// a contact id of the shared address book, a list of ids with `multiple`.
// The field shows the contacts' names (read once per id and kept for the
// session); a contact that is no longer active stays shown, marked, so
// saving keeps it - the server accepts ids the record already holds.

export type ContactValue = string | string[];

interface Resolved {
  name: string;
  active: boolean;
}

const names = new Map<string, Promise<Resolved>>();

export function clearContactNameCache(): void {
  names.clear();
}

function resolve(token: string, id: string): Promise<Resolved> {
  let entry = names.get(id);
  if (!entry) {
    entry = getContact(token, id)
      .then((contact) => ({ name: contact.display_name, active: contact.active }))
      .catch(() => {
        names.delete(id);
        return { name: id, active: false };
      });
    names.set(id, entry);
  }
  return entry;
}

function asIds(value: ContactValue | undefined): string[] {
  if (Array.isArray(value)) return value;
  return value ? [value] : [];
}

interface ContactFieldProps {
  token: string | null;
  attribute: ObjectTypeAttribute;
  label: string;
  required?: boolean;
  value: ContactValue | undefined;
  onChange: (value: ContactValue) => void;
  fieldInput: string;
}

export function ContactField({
  token,
  attribute,
  label,
  required = false,
  value,
  onChange,
  fieldInput,
}: ContactFieldProps) {
  const { t } = useI18n();
  const ids = asIds(value);
  const [resolved, setResolved] = useState<Record<string, Resolved>>({});
  const idKey = ids.join("|");

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    for (const id of idKey ? idKey.split("|") : []) {
      resolve(token, id).then((entry) => {
        if (!cancelled) setResolved((prev) => (prev[id] ? prev : { ...prev, [id]: entry }));
      });
    }
    return () => {
      cancelled = true;
    };
  }, [token, idKey]);

  const remove = (id: string) => {
    const rest = ids.filter((other) => other !== id);
    onChange(attribute.multiple ? rest : "");
  };

  return (
    <fieldset className="contact-field">
      <legend>
        {label}
        {required ? " *" : ""}
      </legend>
      {ids.length > 0 && (
        <ul className="m-0 flex list-none flex-wrap gap-1 p-0">
          {ids.map((id) => {
            const entry = resolved[id];
            const name = entry ? entry.name : t("contacts.loadingName");
            return (
              <li
                key={id}
                className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-0.5 text-sm"
              >
                <span>
                  {name}
                  {entry && !entry.active ? ` (${t("choice.inactive")})` : ""}
                </span>
                <button
                  type="button"
                  className="border-0 bg-transparent px-1 text-fg"
                  aria-label={t("contacts.removeValue", { name })}
                  onClick={() => remove(id)}
                >
                  ×
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {(attribute.multiple || ids.length === 0) && (
        <ContactPicker
          token={token}
          label={attribute.multiple ? t("contacts.addValue") : t("contacts.chooseValue")}
          fieldInput={fieldInput}
          exclude={ids}
          onPick={(contact) => {
            names.set(contact.id, Promise.resolve({ name: contact.display_name, active: true }));
            setResolved((prev) => ({
              ...prev,
              [contact.id]: { name: contact.display_name, active: true },
            }));
            onChange(attribute.multiple ? [...ids, contact.id] : contact.id);
          }}
        />
      )}
      {required && ids.length === 0 && (
        <span className="text-sm opacity-70">{t("contacts.requiredHint")}</span>
      )}
    </fieldset>
  );
}
