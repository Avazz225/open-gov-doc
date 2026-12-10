"use client";

import { useI18n } from "@/i18n";
import type { ObjectTypeAttribute } from "@/lib/api";
import { useValueList } from "@/lib/valueLists";

// A `choice` attribute (P108-S3, ADR 0292 Decision 1): a selection from the
// attribute's value list. Single choices are a select, multiple ones a group
// of checkboxes. Only active entries can be chosen; a deactivated entry the
// record already holds stays shown (marked) and selected, so saving keeps it.
// `anyOf` (search) always offers checkboxes: a search matches any of them.

export type ChoiceValue = string | string[];

interface ChoiceFieldProps {
  token: string | null;
  attribute: ObjectTypeAttribute;
  label: string;
  required?: boolean;
  value: ChoiceValue | undefined;
  onChange: (value: ChoiceValue) => void;
  fieldInput: string;
  anyOf?: boolean;
}

function asKeys(value: ChoiceValue | undefined): string[] {
  if (Array.isArray(value)) return value;
  return value ? [value] : [];
}

export function ChoiceField({
  token,
  attribute,
  label,
  required = false,
  value,
  onChange,
  fieldInput,
  anyOf = false,
}: ChoiceFieldProps) {
  const { t } = useI18n();
  const list = useValueList(token, attribute.value_list);
  const selected = asKeys(value);
  const entries = (list?.entries ?? []).filter(
    (entry) => entry.active || selected.includes(entry.key)
  );
  // A held key the list doesn't know (yet) is still shown as itself.
  const unknown = selected.filter((key) => !entries.some((entry) => entry.key === key));
  const optionLabel = (entryLabel: string, active: boolean) =>
    active ? entryLabel : `${entryLabel} (${t("choice.inactive")})`;

  if (attribute.multiple || anyOf) {
    const toggle = (key: string, checked: boolean) =>
      onChange(checked ? [...selected, key] : selected.filter((k) => k !== key));
    return (
      <fieldset className="choice-field">
        <legend>
          {label}
          {required ? " *" : ""}
        </legend>
        {list === null && <span className="text-sm opacity-70">{t("choice.loading")}</span>}
        {entries.map((entry) => (
          <label key={entry.key} className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={selected.includes(entry.key)}
              onChange={(event) => toggle(entry.key, event.target.checked)}
            />
            {optionLabel(entry.label, entry.active)}
          </label>
        ))}
        {unknown.map((key) => (
          <label key={key} className="flex items-center gap-2">
            <input type="checkbox" checked onChange={() => toggle(key, false)} />
            {key}
          </label>
        ))}
      </fieldset>
    );
  }

  return (
    <label>
      {label}
      {required ? " *" : ""}
      <select
        className={fieldInput}
        value={selected[0] ?? ""}
        required={required}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">{t("choice.none")}</option>
        {entries.map((entry) => (
          <option key={entry.key} value={entry.key}>
            {optionLabel(entry.label, entry.active)}
          </option>
        ))}
        {unknown.map((key) => (
          <option key={key} value={key}>
            {key}
          </option>
        ))}
      </select>
    </label>
  );
}
