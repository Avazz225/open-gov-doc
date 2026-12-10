"use client";

import { useEffect, useId, useState } from "react";
import { useI18n } from "@/i18n";
import { searchContacts, type Contact, type ContactRef } from "@/lib/api";

// Search-as-you-type over the shared address book (P108-S5b, ADR 0292
// Decision 2), used by the `contact` attribute field and the Beteiligte of a
// document. Only active contacts are offered; a pick hands back the
// contact's reference.

const DEBOUNCE_MS = 250;

interface ContactPickerProps {
  token: string | null;
  label: string;
  onPick: (contact: ContactRef) => void;
  fieldInput: string;
  exclude?: string[];
}

export function ContactPicker({
  token,
  label,
  onPick,
  fieldInput,
  exclude = [],
}: ContactPickerProps) {
  const { t } = useI18n();
  const listId = useId();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Contact[] | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    if (!token || query.trim().length < 2) {
      setResults(null);
      return;
    }
    let cancelled = false;
    const timer = setTimeout(() => {
      searchContacts(token, query, { limit: 10 })
        .then((page) => {
          if (cancelled) return;
          setResults(page.items);
          setError(false);
        })
        .catch(() => {
          if (!cancelled) setError(true);
        });
    }, DEBOUNCE_MS);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [token, query]);

  const shown = (results ?? []).filter((contact) => !exclude.includes(contact.id));

  return (
    <div className="contact-picker">
      <label>
        {label}
        <input
          type="search"
          className={fieldInput}
          value={query}
          placeholder={t("contacts.pickerPlaceholder")}
          aria-controls={listId}
          onChange={(event) => setQuery(event.target.value)}
        />
      </label>
      {error && (
        <p className="text-sm text-danger" role="alert">
          {t("contacts.searchError")}
        </p>
      )}
      {results !== null && (
        <ul id={listId} className="m-0 list-none p-0" aria-label={t("contacts.pickerResults")}>
          {shown.length === 0 ? (
            <li className="text-sm italic opacity-70">{t("contacts.empty")}</li>
          ) : (
            shown.map((contact) => (
              <li key={contact.id}>
                <button
                  type="button"
                  className="w-full rounded-md border-0 bg-transparent px-2 py-1 text-left text-sm text-fg hover:bg-accent-bg"
                  onClick={() => {
                    onPick({
                      id: contact.id,
                      display_name: contact.display_name,
                      kind: contact.kind,
                    });
                    setQuery("");
                    setResults(null);
                  }}
                >
                  {contact.display_name}
                  {contact.kind === "person" && contact.organisation_name
                    ? ` · ${contact.organisation_name}`
                    : ""}
                </button>
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}
