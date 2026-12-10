"use client";

import { useI18n } from "@/i18n";
import type { OfficeProperty, OfficeSystemField } from "@/lib/api";

// Office properties (P108-S7, ADR 0292 Decision 4): which DMS fields a
// downloaded or checked-out Office file of this type carries as custom
// properties (Word: `DOCPROPERTY` fields). The checks mirror
// object-type-service's `_validate_office_properties`.

export const OFFICE_SYSTEM_FIELDS: [OfficeSystemField, string][] = [
  ["title", "Titel"],
  ["kennzeichen", "Kennzeichen"],
  ["aktenzeichen", "Aktenzeichen"],
  ["vorgangsnummer", "Vorgangsnummer"],
  ["version", "Version"],
  ["author", "Autor"],
  ["status", "Status"],
];
const DEFAULTS = new Map<string, string>(OFFICE_SYSTEM_FIELDS);

export function defaultPropertyName(field: string): string {
  if (field.startsWith("attr:")) return `OGDoc.${field.slice("attr:".length)}`;
  return `OGDoc.${DEFAULTS.get(field) ?? field}`;
}

export function officePropertiesError(
  entries: OfficeProperty[],
  attributeNames: string[]
): { key: string; vars?: Record<string, string | number> } | null {
  const known = new Set(attributeNames);
  const seen = new Set<string>();
  for (const [index, entry] of entries.entries()) {
    const vars = { index: index + 1, name: entry.field };
    if (!entry.field) return { key: "objectTypes.office.incomplete", vars };
    if (entry.field.startsWith("attr:") && !known.has(entry.field.slice(5))) {
      return { key: "objectTypes.office.unknownAttribute", vars };
    }
    const name = entry.property?.trim() || defaultPropertyName(entry.field);
    if (seen.has(name)) return { key: "objectTypes.office.duplicate", vars: { ...vars, name } };
    seen.add(name);
  }
  return null;
}

export function ObjectTypeOfficeProperties({
  entries,
  onChange,
  attributeNames,
  fieldInput,
  secondaryBtn,
}: {
  entries: OfficeProperty[];
  onChange: (next: OfficeProperty[]) => void;
  attributeNames: string[];
  fieldInput: string;
  secondaryBtn: string;
}) {
  const { t } = useI18n();

  function update(index: number, patch: Partial<OfficeProperty>) {
    onChange(entries.map((e, i) => (i === index ? { ...e, ...patch } : e)));
  }

  return (
    <fieldset className="mt-4 rounded-md border border-border p-3">
      <legend className="px-1 font-semibold">{t("objectTypes.office.heading")}</legend>
      <p className="mt-0 text-sm opacity-80">{t("objectTypes.office.hint")}</p>
      {entries.length === 0 && (
        <p className="text-sm italic opacity-70">{t("objectTypes.office.none")}</p>
      )}
      <ol className="m-0 flex list-none flex-col gap-2 p-0">
        {entries.map((entry, index) => {
          const missing =
            entry.field.startsWith("attr:") && !attributeNames.includes(entry.field.slice(5));
          return (
            <li
              key={index}
              className="flex flex-wrap items-end gap-2 rounded-md bg-hover-bg p-2"
              aria-label={t("objectTypes.office.rowLabel", { index: index + 1 })}
            >
              <label className="flex min-w-0 flex-col gap-1 text-sm">
                {t("objectTypes.office.field")}
                <select
                  value={entry.field}
                  onChange={(e) => update(index, { field: e.target.value })}
                  className={`${fieldInput} max-w-[16rem]`}
                >
                  <optgroup label={t("objectTypes.office.systemFields")}>
                    {OFFICE_SYSTEM_FIELDS.map(([field]) => (
                      <option key={field} value={field}>
                        {t(`objectTypes.office.fields.${field}`)}
                      </option>
                    ))}
                  </optgroup>
                  <optgroup label={t("objectTypes.office.attributes")}>
                    {attributeNames.map((name) => (
                      <option key={name} value={`attr:${name}`}>
                        {name}
                      </option>
                    ))}
                    {missing && (
                      <option value={entry.field}>
                        {t("objectTypes.rules.undeclared", { name: entry.field.slice(5) })}
                      </option>
                    )}
                  </optgroup>
                </select>
              </label>
              <span className="hidden pb-2 sm:inline" aria-hidden="true">
                →
              </span>
              <label className="flex min-w-0 flex-col gap-1 text-sm">
                {t("objectTypes.office.property")}
                <input
                  type="text"
                  value={entry.property ?? ""}
                  maxLength={255}
                  placeholder={defaultPropertyName(entry.field)}
                  onChange={(e) => update(index, { property: e.target.value })}
                  className={`${fieldInput} max-w-[16rem]`}
                />
              </label>
              <button
                type="button"
                className={secondaryBtn}
                aria-label={t("objectTypes.office.remove", { index: index + 1 })}
                onClick={() => onChange(entries.filter((_, i) => i !== index))}
              >
                ×
              </button>
            </li>
          );
        })}
      </ol>
      <button
        type="button"
        className={`${secondaryBtn} mt-2`}
        onClick={() => onChange([...entries, { field: "kennzeichen" }])}
      >
        {t("objectTypes.office.add")}
      </button>
    </fieldset>
  );
}
