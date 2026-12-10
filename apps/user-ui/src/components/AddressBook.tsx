"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  createContact,
  exportContactsVCard,
  importVCard,
  previewVCard,
  searchContacts,
  updateContact,
  type Contact,
  type ContactAddress,
  type ContactChannel,
  type ContactChannelKind,
  type ContactInput,
  type VCardImportResult,
  type VCardPreviewCard,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// The shared address book (P108-S5b, ADR 0292 Decision 2): persons and
// organisations of contact-service. Everyone may search and read
// (`contacts.read`); creating, changing and the vCard import need
// `contacts.write` (role „Kontakte pflegen"). Merging, anonymising and
// deleting stay in the admin-ui.

const CHANNEL_KINDS: ContactChannelKind[] = [
  "email",
  "phone",
  "mobile",
  "fax",
  "web",
  "demail",
  "bebpo",
];

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const secondaryBtn =
  "rounded-md border border-border bg-transparent px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const fieldInput =
  "box-border rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";

function emptyAddress(): ContactAddress {
  return {
    kind: "work",
    street: "",
    house_number: "",
    postal_code: "",
    city: "",
    district: "",
    post_box: "",
    country: "",
    addition: "",
  };
}

function emptyContact(): ContactInput {
  return {
    kind: "person",
    salutation: "",
    title: "",
    given_name: "",
    family_name: "",
    organisation_name: "",
    department: "",
    function: "",
    addresses: [],
    channels: [],
    note: "",
  };
}

function toInput(contact: Contact): ContactInput {
  return {
    kind: contact.kind,
    salutation: contact.salutation,
    title: contact.title,
    given_name: contact.given_name,
    family_name: contact.family_name,
    organisation_name: contact.organisation_name,
    department: contact.department,
    function: contact.function,
    addresses: contact.addresses.map((a) => ({ ...a })),
    channels: contact.channels.map((c) => ({ ...c })),
    note: contact.note,
  };
}

function addressLine(address: ContactAddress): string {
  const street = [address.street, address.house_number].filter(Boolean).join(" ");
  const city = [address.postal_code, address.city].filter(Boolean).join(" ");
  return [street || address.post_box, city, address.country].filter(Boolean).join(", ");
}

function triggerDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

export function AddressBook({ token }: { token: string }) {
  const { t } = useI18n();
  const { permissions } = useAuth();
  const canWrite = permissions.includes("contacts.write");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState<{ items: Contact[]; total: number } | null>(null);
  const [selected, setSelected] = useState<Contact | null>(null);
  const [editing, setEditing] = useState<{ id: string | null; draft: ContactInput } | null>(null);
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    (q: string) => {
      if (!token) return () => {};
      let cancelled = false;
      const timer = setTimeout(() => {
        searchContacts(token, q, { limit: 50 })
          .then((result) => {
            if (cancelled) return;
            setPage(result);
            setError(null);
          })
          .catch((err) => {
            if (!cancelled)
              setError(err instanceof ApiError ? err.message : t("contacts.searchError"));
          });
      }, 250);
      return () => {
        cancelled = true;
        clearTimeout(timer);
      };
    },
    [token, t]
  );

  useEffect(() => load(query), [load, query]);

  async function exportResults() {
    if (!page || page.items.length === 0) return;
    try {
      const blob = await exportContactsVCard(
        token,
        page.items.map((c) => c.id)
      );
      triggerDownload(blob, "kontakte.vcf");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("contacts.exportError"));
    }
  }

  async function exportOne(contact: Contact) {
    try {
      triggerDownload(await exportContactsVCard(token, [contact.id]), `${contact.id}.vcf`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("contacts.exportError"));
    }
  }

  function onSaved(contact: Contact) {
    setEditing(null);
    setSelected(contact);
    setPage((prev) => {
      if (!prev) return prev;
      const known = prev.items.some((c) => c.id === contact.id);
      return known
        ? { ...prev, items: prev.items.map((c) => (c.id === contact.id ? contact : c)) }
        : { items: [contact, ...prev.items], total: prev.total + 1 };
    });
  }

  if (editing) {
    return (
      <ContactForm
        token={token}
        contactId={editing.id}
        initial={editing.draft}
        onCancel={() => setEditing(null)}
        onSaved={onSaved}
      />
    );
  }

  if (importing) {
    return (
      <VCardImport
        token={token}
        onDone={() => {
          setImporting(false);
          load(query);
        }}
      />
    );
  }

  return (
    <div className="address-book flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex flex-1 flex-col">
          {t("contacts.searchLabel")}
          <input
            type="search"
            className={fieldInput}
            value={query}
            placeholder={t("contacts.searchPlaceholder")}
            onChange={(event) => setQuery(event.target.value)}
          />
        </label>
        {canWrite && (
          <>
            <button
              type="button"
              className={primaryBtn}
              onClick={() => setEditing({ id: null, draft: emptyContact() })}
            >
              {t("contacts.new")}
            </button>
            <button type="button" className={secondaryBtn} onClick={() => setImporting(true)}>
              {t("contacts.importVCard")}
            </button>
          </>
        )}
        <button
          type="button"
          className={secondaryBtn}
          disabled={!page || page.items.length === 0}
          onClick={exportResults}
        >
          {t("contacts.exportResults")}
        </button>
      </div>

      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}

      <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)]">
        <div>
          {page === null ? (
            <p>{t("common.loading")}</p>
          ) : page.items.length === 0 ? (
            <p className="italic opacity-70">{t("contacts.empty")}</p>
          ) : (
            <>
              <p className="m-0 mb-1 text-sm opacity-70">
                {t("contacts.count", { shown: page.items.length, total: page.total })}
              </p>
              <ul className="m-0 list-none p-0" aria-label={t("contacts.resultsLabel")}>
                {page.items.map((contact) => (
                  <li key={contact.id}>
                    <button
                      type="button"
                      aria-current={selected?.id === contact.id ? "true" : undefined}
                      className={`w-full rounded-md border-0 px-2 py-1.5 text-left text-sm text-fg ${
                        selected?.id === contact.id ? "bg-accent-bg" : "bg-transparent"
                      } hover:bg-accent-bg`}
                      onClick={() => setSelected(contact)}
                    >
                      <span className="block font-medium">{contact.display_name}</span>
                      <span className="block opacity-70">
                        {contact.kind === "person"
                          ? contact.organisation_name || t("contacts.kind.person")
                          : t("contacts.kind.organisation")}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
        {selected && (
          <ContactDetail
            contact={selected}
            canWrite={canWrite}
            onEdit={() => setEditing({ id: selected.id, draft: toInput(selected) })}
            onExport={() => exportOne(selected)}
          />
        )}
      </div>
    </div>
  );
}

function ContactDetail({
  contact,
  canWrite,
  onEdit,
  onExport,
}: {
  contact: Contact;
  canWrite: boolean;
  onEdit: () => void;
  onExport: () => void;
}) {
  const { t } = useI18n();
  const person = [contact.salutation, contact.title].filter(Boolean).join(" ");
  return (
    <article
      className="rounded-md border border-border p-3"
      aria-label={t("contacts.detailLabel", { name: contact.display_name })}
    >
      <h3 className="m-0 text-base">{contact.display_name}</h3>
      <p className="m-0 text-sm opacity-70">
        {t(`contacts.kind.${contact.kind}`)}
        {person ? ` · ${person}` : ""}
        {contact.active ? "" : ` · ${t("choice.inactive")}`}
      </p>
      {(contact.organisation_name || contact.department || contact.function) && (
        <p className="mb-0 mt-2 text-sm">
          {[
            contact.function,
            contact.department,
            contact.kind === "person" ? contact.organisation_name : "",
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
      )}
      {contact.addresses.length > 0 && (
        <>
          <h4 className="mb-1 mt-3 text-sm">{t("contacts.addresses")}</h4>
          <ul className="m-0 list-none p-0 text-sm">
            {contact.addresses.map((address, index) => (
              <li key={index}>
                <span className="opacity-70">{t(`contacts.addressKind.${address.kind}`)}:</span>{" "}
                {addressLine(address)}
              </li>
            ))}
          </ul>
        </>
      )}
      {contact.channels.length > 0 && (
        <>
          <h4 className="mb-1 mt-3 text-sm">{t("contacts.channels")}</h4>
          <ul className="m-0 list-none p-0 text-sm">
            {contact.channels.map((channel, index) => (
              <li key={index}>
                <span className="opacity-70">
                  {channel.label || t(`contacts.channelKind.${channel.kind}`)}:
                </span>{" "}
                {channel.kind === "email" ? (
                  <a href={`mailto:${channel.value}`}>{channel.value}</a>
                ) : (
                  channel.value
                )}
              </li>
            ))}
          </ul>
        </>
      )}
      {contact.note && <p className="mb-0 mt-3 whitespace-pre-wrap text-sm">{contact.note}</p>}
      <div className="mt-3 flex gap-2">
        {canWrite && !contact.anonymized_at && (
          <button type="button" className={primaryBtn} onClick={onEdit}>
            {t("contacts.edit")}
          </button>
        )}
        <button type="button" className={secondaryBtn} onClick={onExport}>
          {t("contacts.exportOne")}
        </button>
      </div>
    </article>
  );
}

function ContactForm({
  token,
  contactId,
  initial,
  onCancel,
  onSaved,
}: {
  token: string;
  contactId: string | null;
  initial: ContactInput;
  onCancel: () => void;
  onSaved: (contact: Contact) => void;
}) {
  const { t } = useI18n();
  const [draft, setDraft] = useState<ContactInput>(initial);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const set = <K extends keyof ContactInput>(key: K, value: ContactInput[K]) =>
    setDraft((prev) => ({ ...prev, [key]: value }));
  const setAddress = (index: number, patch: Partial<ContactAddress>) =>
    set(
      "addresses",
      draft.addresses.map((a, i) => (i === index ? { ...a, ...patch } : a))
    );
  const setChannel = (index: number, patch: Partial<ContactChannel>) =>
    set(
      "channels",
      draft.channels.map((c, i) => (i === index ? { ...c, ...patch } : c))
    );

  async function submit(event: FormEvent) {
    event.preventDefault();
    setIsSaving(true);
    setError(null);
    const payload: ContactInput = {
      ...draft,
      channels: draft.channels.filter((c) => c.value.trim()),
      addresses: draft.addresses.filter((a) => addressLine(a)),
    };
    try {
      const { kind, ...patch } = payload;
      const saved = contactId
        ? await updateContact(token, contactId, patch)
        : await createContact(token, { ...patch, kind });
      onSaved(saved);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("contacts.saveError"));
    } finally {
      setIsSaving(false);
    }
  }

  const text = (key: keyof ContactInput, label: string, maxLength = 256) => (
    <label className="flex flex-col">
      {label}
      <input
        type="text"
        className={fieldInput}
        value={String(draft[key] ?? "")}
        maxLength={maxLength}
        onChange={(event) => set(key, event.target.value as never)}
      />
    </label>
  );

  return (
    <form
      className="contact-form flex flex-col gap-3"
      onSubmit={submit}
      aria-label={contactId ? t("contacts.editHeading") : t("contacts.newHeading")}
    >
      <h3 className="m-0 text-base">
        {contactId ? t("contacts.editHeading") : t("contacts.newHeading")}
      </h3>
      {!contactId && (
        <fieldset className="flex gap-4">
          <legend>{t("contacts.kindLabel")}</legend>
          {(["person", "organisation"] as const).map((kind) => (
            <label key={kind} className="flex items-center gap-1">
              <input
                type="radio"
                name="contact-kind"
                checked={draft.kind === kind}
                onChange={() => set("kind", kind)}
              />
              {t(`contacts.kind.${kind}`)}
            </label>
          ))}
        </fieldset>
      )}
      <div className="grid gap-2 sm:grid-cols-2">
        {draft.kind === "person" && (
          <>
            {text("salutation", t("contacts.field.salutation"), 64)}
            {text("title", t("contacts.field.title"), 128)}
            {text("given_name", t("contacts.field.givenName"))}
            {text("family_name", t("contacts.field.familyName"))}
          </>
        )}
        {text("organisation_name", t("contacts.field.organisation"), 512)}
        {text("department", t("contacts.field.department"))}
        {draft.kind === "person" && text("function", t("contacts.field.function"))}
      </div>

      <fieldset className="flex flex-col gap-2">
        <legend>{t("contacts.addresses")}</legend>
        {draft.addresses.map((address, index) => (
          <div
            key={index}
            className="grid gap-2 sm:grid-cols-[8rem_minmax(0,1fr)_5rem_6rem_minmax(0,1fr)_auto]"
          >
            <select
              className={fieldInput}
              aria-label={t("contacts.field.addressKind")}
              value={address.kind}
              onChange={(event) =>
                setAddress(index, { kind: event.target.value as ContactAddress["kind"] })
              }
            >
              {(["work", "home", "postal", "other"] as const).map((kind) => (
                <option key={kind} value={kind}>
                  {t(`contacts.addressKind.${kind}`)}
                </option>
              ))}
            </select>
            <input
              className={fieldInput}
              aria-label={t("contacts.field.street")}
              placeholder={t("contacts.field.street")}
              value={address.street}
              onChange={(event) => setAddress(index, { street: event.target.value })}
            />
            <input
              className={fieldInput}
              aria-label={t("contacts.field.houseNumber")}
              placeholder={t("contacts.field.houseNumber")}
              value={address.house_number}
              onChange={(event) => setAddress(index, { house_number: event.target.value })}
            />
            <input
              className={fieldInput}
              aria-label={t("contacts.field.postalCode")}
              placeholder={t("contacts.field.postalCode")}
              value={address.postal_code}
              onChange={(event) => setAddress(index, { postal_code: event.target.value })}
            />
            <input
              className={fieldInput}
              aria-label={t("contacts.field.city")}
              placeholder={t("contacts.field.city")}
              value={address.city}
              onChange={(event) => setAddress(index, { city: event.target.value })}
            />
            <button
              type="button"
              className={secondaryBtn}
              aria-label={t("contacts.removeAddress")}
              onClick={() =>
                set(
                  "addresses",
                  draft.addresses.filter((_, i) => i !== index)
                )
              }
            >
              ×
            </button>
          </div>
        ))}
        <button
          type="button"
          className={`${secondaryBtn} self-start`}
          onClick={() => set("addresses", [...draft.addresses, emptyAddress()])}
        >
          {t("contacts.addAddress")}
        </button>
      </fieldset>

      <fieldset className="flex flex-col gap-2">
        <legend>{t("contacts.channels")}</legend>
        {draft.channels.map((channel, index) => (
          <div key={index} className="grid gap-2 sm:grid-cols-[10rem_minmax(0,1fr)_auto]">
            <select
              className={fieldInput}
              aria-label={t("contacts.field.channelKind")}
              value={channel.kind}
              onChange={(event) =>
                setChannel(index, { kind: event.target.value as ContactChannelKind })
              }
            >
              {CHANNEL_KINDS.map((kind) => (
                <option key={kind} value={kind}>
                  {t(`contacts.channelKind.${kind}`)}
                </option>
              ))}
            </select>
            <input
              className={fieldInput}
              aria-label={t("contacts.field.channelValue")}
              placeholder={t("contacts.field.channelValue")}
              value={channel.value}
              maxLength={512}
              onChange={(event) => setChannel(index, { value: event.target.value })}
            />
            <button
              type="button"
              className={secondaryBtn}
              aria-label={t("contacts.removeChannel")}
              onClick={() =>
                set(
                  "channels",
                  draft.channels.filter((_, i) => i !== index)
                )
              }
            >
              ×
            </button>
          </div>
        ))}
        <button
          type="button"
          className={`${secondaryBtn} self-start`}
          onClick={() =>
            set("channels", [...draft.channels, { kind: "email", value: "", label: "" }])
          }
        >
          {t("contacts.addChannel")}
        </button>
      </fieldset>

      <label className="flex flex-col">
        {t("contacts.field.note")}
        <textarea
          className={fieldInput}
          rows={3}
          maxLength={10000}
          value={draft.note}
          onChange={(event) => set("note", event.target.value)}
        />
      </label>

      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <button type="submit" className={primaryBtn} disabled={isSaving}>
          {isSaving ? t("metadata.saving") : t("common.save")}
        </button>
        <button type="button" className={secondaryBtn} onClick={onCancel}>
          {t("common.cancel")}
        </button>
      </div>
    </form>
  );
}

function VCardImport({ token, onDone }: { token: string; onDone: () => void }) {
  const { t } = useI18n();
  const [file, setFile] = useState<File | null>(null);
  const [cards, setCards] = useState<VCardPreviewCard[] | null>(null);
  const [withDuplicates, setWithDuplicates] = useState(false);
  const [result, setResult] = useState<VCardImportResult | null>(null);
  const [isBusy, setIsBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function choose(next: File | null) {
    setFile(next);
    setCards(null);
    setResult(null);
    setError(null);
    if (!next) return;
    setIsBusy(true);
    try {
      setCards(await previewVCard(token, next));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("contacts.importError"));
    } finally {
      setIsBusy(false);
    }
  }

  async function run() {
    if (!file) return;
    setIsBusy(true);
    setError(null);
    try {
      setResult(await importVCard(token, file, withDuplicates ? "create" : "skip"));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("contacts.importError"));
    } finally {
      setIsBusy(false);
    }
  }

  const importable = (cards ?? []).filter((card) => card.contact);
  return (
    <section className="vcard-import flex flex-col gap-3" aria-label={t("contacts.importVCard")}>
      <h3 className="m-0 text-base">{t("contacts.importVCard")}</h3>
      <label className="flex flex-col">
        {t("contacts.importFile")}
        <input
          type="file"
          accept=".vcf,text/vcard"
          onChange={(event) => choose(event.target.files?.[0] ?? null)}
        />
      </label>
      {cards && (
        <>
          <ul className="m-0 list-none p-0 text-sm" aria-label={t("contacts.importPreview")}>
            {cards.map((card) => (
              <li key={card.number}>
                {card.contact ? (
                  <>
                    {[card.contact.given_name, card.contact.family_name]
                      .filter(Boolean)
                      .join(" ") || card.contact.organisation_name}
                    {card.duplicates.length > 0 && (
                      <span className="opacity-70">
                        {" "}
                        · {t("contacts.duplicateOf", { name: card.duplicates[0].display_name })}
                      </span>
                    )}
                  </>
                ) : (
                  <span className="text-danger">
                    {t("contacts.cardError", { number: card.number })}: {card.error}
                  </span>
                )}
              </li>
            ))}
          </ul>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={withDuplicates}
              onChange={(event) => setWithDuplicates(event.target.checked)}
            />
            {t("contacts.importDuplicates")}
          </label>
        </>
      )}
      {result && (
        <p role="status">
          {t("contacts.importResult", { created: result.created, skipped: result.skipped })}
          {result.errors.length > 0 ? ` ${result.errors.join(" ")}` : ""}
        </p>
      )}
      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        {!result && (
          <button
            type="button"
            className={primaryBtn}
            disabled={isBusy || importable.length === 0}
            onClick={run}
          >
            {t("contacts.importRun", { count: importable.length })}
          </button>
        )}
        <button type="button" className={secondaryBtn} onClick={onDone}>
          {result ? t("common.close") : t("common.cancel")}
        </button>
      </div>
    </section>
  );
}
