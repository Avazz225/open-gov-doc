"use client";

import { useCallback, useEffect, useState, type ChangeEvent, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  createValueList,
  getValueList,
  importValueList,
  listValueLists,
  putValueListEntry,
  type ValueList,
  type ValueListSummary,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// Value lists (P108-S2, ADR 0292 Decision 1): central, flat catalogues that
// `choice` attributes name. The key is what records store; an entry is
// deactivated, never deleted, so stored values stay valid. A CSV import
// updates entries by key and adds new ones.

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const fieldInput =
  "box-border w-full min-w-0 rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none focus:border-accent focus:ring-2 focus:ring-accent-bg";

// The raw bytes: the server decodes UTF-8 or, failing that, Windows-1252
// (a CSV saved by Excel), which the browser would get wrong.
function readBytes(file: File): Promise<ArrayBuffer> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as ArrayBuffer);
    reader.onerror = () => reject(reader.error);
    reader.readAsArrayBuffer(file);
  });
}

export function ValueLists() {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [lists, setLists] = useState<ValueListSummary[] | null>(null);
  const [selected, setSelected] = useState<ValueList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [newName, setNewName] = useState("");
  const [newDescription, setNewDescription] = useState("");
  const [entryKey, setEntryKey] = useState("");
  const [entryLabel, setEntryLabel] = useState("");
  const [labels, setLabels] = useState<Record<string, string>>({});

  const reload = useCallback(async () => {
    if (!accessToken) return;
    try {
      setLists(await listValueLists(accessToken));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("valueLists.loadError"));
    }
  }, [accessToken, t]);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function open(name: string) {
    if (!accessToken) return;
    setError(null);
    setMessage(null);
    try {
      const list = await getValueList(accessToken, name);
      setSelected(list);
      setLabels(Object.fromEntries(list.entries.map((e) => [e.key, e.label])));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("valueLists.loadError"));
    }
  }

  async function act(work: () => Promise<string | void>) {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const done = await work();
      if (done) setMessage(done);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("valueLists.saveError"));
    } finally {
      setBusy(false);
    }
  }

  function create(event: FormEvent) {
    event.preventDefault();
    if (!accessToken || !newName.trim()) return;
    void act(async () => {
      const list = await createValueList(accessToken, {
        name: newName.trim(),
        description: newDescription,
      });
      setNewName("");
      setNewDescription("");
      await reload();
      await open(list.name);
      return t("valueLists.created", { name: list.name });
    });
  }

  function addEntry(event: FormEvent) {
    event.preventDefault();
    if (!accessToken || !selected || !entryKey.trim()) return;
    void act(async () => {
      await putValueListEntry(accessToken, selected.name, entryKey.trim(), {
        label: entryLabel.trim() || entryKey.trim(),
      });
      setEntryKey("");
      setEntryLabel("");
      await open(selected.name);
      await reload();
    });
  }

  function saveLabel(key: string) {
    if (!accessToken || !selected) return;
    void act(async () => {
      await putValueListEntry(accessToken, selected.name, key, { label: labels[key] ?? "" });
      await open(selected.name);
      return t("valueLists.entrySaved", { key });
    });
  }

  function toggle(key: string, active: boolean) {
    if (!accessToken || !selected) return;
    void act(async () => {
      await putValueListEntry(accessToken, selected.name, key, { active });
      await open(selected.name);
      await reload();
    });
  }

  function importCsv(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!accessToken || !selected || !file) return;
    void act(async () => {
      const result = await importValueList(accessToken, selected.name, await readBytes(file));
      await open(selected.name);
      await reload();
      if (result.errors.length) {
        setError(result.errors.join("\n"));
      }
      return t("valueLists.imported", {
        created: result.created,
        updated: result.updated,
        unchanged: result.unchanged,
      });
    });
  }

  return (
    <div className="value-lists grid gap-6 md:grid-cols-[minmax(14rem,1fr)_2fr]">
      <section aria-labelledby="value-lists-heading">
        <h2 id="value-lists-heading" className="text-base font-semibold">
          {t("valueLists.listsHeading")}
        </h2>
        <p className="text-sm opacity-80">{t("valueLists.intro")}</p>
        {lists === null && !error && <p className="italic opacity-70">{t("common.loading")}</p>}
        {lists?.length === 0 && <p className="italic opacity-70">{t("valueLists.none")}</p>}
        <ul className="my-2 list-none p-0">
          {lists?.map((list) => (
            <li key={list.name}>
              <button
                type="button"
                className="w-full rounded-md px-2 py-1 text-left hover:bg-hover-bg"
                aria-current={selected?.name === list.name ? "true" : undefined}
                onClick={() => void open(list.name)}
              >
                <strong>{list.name}</strong>{" "}
                <span className="text-sm opacity-70">
                  {t("valueLists.counts", {
                    active: list.active_entries,
                    total: list.entries,
                  })}
                </span>
              </button>
            </li>
          ))}
        </ul>
        <form onSubmit={create} className="grid gap-2" aria-label={t("valueLists.createHeading")}>
          <label>
            {t("valueLists.name")}
            <input
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              className={fieldInput}
              maxLength={128}
            />
          </label>
          <label>
            {t("valueLists.description")}
            <input
              value={newDescription}
              onChange={(e) => setNewDescription(e.target.value)}
              className={fieldInput}
            />
          </label>
          <button type="submit" className={primaryBtn} disabled={busy || !newName.trim()}>
            {t("valueLists.create")}
          </button>
        </form>
      </section>

      <section aria-live="polite">
        {message && (
          <p className="text-sm" role="status">
            {message}
          </p>
        )}
        {error && (
          <p className="whitespace-pre-line text-danger" role="alert">
            {error}
          </p>
        )}
        {!selected && <p className="italic opacity-70">{t("valueLists.choose")}</p>}
        {selected && (
          <>
            <h2 className="text-base font-semibold">{selected.name}</h2>
            {selected.description && <p className="text-sm">{selected.description}</p>}
            <p className="text-sm opacity-80">
              {t("valueLists.usedBy", {
                types: selected.used_by.join(", ") || t("valueLists.unused"),
              })}
            </p>
            <table className="data-table">
              <thead>
                <tr>
                  <th>{t("valueLists.key")}</th>
                  <th>{t("valueLists.label")}</th>
                  <th>{t("valueLists.state")}</th>
                  <th>
                    <span className="sr-only">{t("valueLists.actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {selected.entries.map((entry) => (
                  <tr key={entry.key} className={entry.active ? undefined : "opacity-60"}>
                    <td>
                      <code>{entry.key}</code>
                    </td>
                    <td>
                      <input
                        value={labels[entry.key] ?? entry.label}
                        onChange={(e) => setLabels({ ...labels, [entry.key]: e.target.value })}
                        className={fieldInput}
                        aria-label={t("valueLists.labelFor", { key: entry.key })}
                      />
                    </td>
                    <td>{entry.active ? t("valueLists.active") : t("valueLists.inactive")}</td>
                    <td className="whitespace-nowrap">
                      <button
                        type="button"
                        className={secondaryBtn}
                        disabled={busy || (labels[entry.key] ?? entry.label) === entry.label}
                        onClick={() => saveLabel(entry.key)}
                      >
                        {t("common.save")}
                      </button>{" "}
                      <button
                        type="button"
                        className={secondaryBtn}
                        disabled={busy}
                        onClick={() => toggle(entry.key, !entry.active)}
                      >
                        {entry.active ? t("valueLists.deactivate") : t("valueLists.activate")}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <form
              onSubmit={addEntry}
              className="mt-3 flex flex-wrap items-end gap-2"
              aria-label={t("valueLists.addHeading")}
            >
              <label>
                {t("valueLists.key")}
                <input
                  value={entryKey}
                  onChange={(e) => setEntryKey(e.target.value)}
                  className={fieldInput}
                  maxLength={128}
                />
              </label>
              <label>
                {t("valueLists.label")}
                <input
                  value={entryLabel}
                  onChange={(e) => setEntryLabel(e.target.value)}
                  className={fieldInput}
                />
              </label>
              <button type="submit" className={primaryBtn} disabled={busy || !entryKey.trim()}>
                {t("valueLists.addEntry")}
              </button>
            </form>
            <label className="mt-3 block text-sm">
              {t("valueLists.importLabel")}
              <input
                type="file"
                accept=".csv,text/csv"
                onChange={importCsv}
                disabled={busy}
                className="block"
              />
            </label>
            <p className="text-sm opacity-70">{t("valueLists.importHint")}</p>
          </>
        )}
      </section>
    </div>
  );
}
