"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  AKTENPLAN_IMPORT_FIELDS,
  addAktenplanUnit,
  ApiError,
  createAktenplanDraft,
  deleteAktenplanUnit,
  discardAktenplanDraft,
  exportAktenplanXdomea,
  importAktenplanXdomea,
  getAktenplan,
  getAktenplanDiff,
  importAktenplanTable,
  listAktenplanUnits,
  listObjectTypes,
  releaseAktenplan,
  updateAktenplanUnit,
  type AktenplanDiff,
  type AktenplanImportField,
  type AktenplanImportResult,
  type AktenplanState,
  type AktenplanUnit,
  type AktenplanUnitInput,
  type AktenplanXdomeaImportResult,
  type ObjectType,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// The Aktenplan (P109-S5, ADR 0293 Decisions 4 and 6): the released plan as a
// tree, a draft an admin edits unit by unit or fills from a CSV/XLSX table
// (columns assigned, a preview before anything is written), and the release
// after comparing the draft with the released version. A released unit is
// stillgelegt, never deleted; unit ids stay across versions.

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const fieldInput =
  "box-border w-full min-w-0 rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none focus:border-accent focus:ring-2 focus:ring-accent-bg";

type View = "released" | "draft";
type Editing =
  { mode: "add"; parent: AktenplanUnit | null } | { mode: "edit"; unit: AktenplanUnit };

const emptyUnit = (): AktenplanUnitInput => ({
  parent_unit_id: null,
  kennzeichen: "",
  title: "",
  description: "",
  aussonderungsart: null,
  retention_years: null,
  default_folder_type_id: null,
  stillgelegt: false,
});

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

export function Aktenplan() {
  const { t, locale } = useI18n();
  const { accessToken } = useAuth();
  const [state, setState] = useState<AktenplanState | null>(null);
  const [view, setView] = useState<View>("released");
  const [units, setUnits] = useState<AktenplanUnit[]>([]);
  const [folderTypes, setFolderTypes] = useState<ObjectType[]>([]);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [form, setForm] = useState<AktenplanUnitInput>(emptyUnit());
  const [diff, setDiff] = useState<AktenplanDiff | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!accessToken) return;
    try {
      const [loaded, types] = await Promise.all([
        getAktenplan(accessToken),
        listObjectTypes(accessToken),
      ]);
      setState(loaded);
      setFolderTypes(types.filter((type) => type.applies_to === "folder"));
      const shown = view === "draft" ? loaded.draft : loaded.released;
      setUnits(shown ? await listAktenplanUnits(accessToken, shown.id) : []);
    } catch (err) {
      setError(errorText(err, t("aktenplan.loadError")));
    }
  }, [accessToken, view, t]);

  useEffect(() => {
    void load();
  }, [load]);

  async function run(action: () => Promise<unknown>, done: string) {
    if (!accessToken) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await action();
      setNotice(done);
      await load();
    } catch (err) {
      setError(errorText(err, t("aktenplan.saveError")));
    } finally {
      setBusy(false);
    }
  }

  const children = useMemo(() => {
    const map = new Map<string | null, AktenplanUnit[]>();
    for (const unit of units) {
      const key = units.some((u) => u.unit_id === unit.parent_unit_id) ? unit.parent_unit_id : null;
      map.set(key, [...(map.get(key) ?? []), unit]);
    }
    return map;
  }, [units]);

  const editable = view === "draft" && state?.draft != null;
  const when = (value: string | null) => (value ? new Date(value).toLocaleString(locale) : "");

  function startAdd(parent: AktenplanUnit | null) {
    setEditing({ mode: "add", parent });
    setForm({ ...emptyUnit(), parent_unit_id: parent?.unit_id ?? null });
  }

  function startEdit(unit: AktenplanUnit) {
    setEditing({ mode: "edit", unit });
    setForm({
      parent_unit_id: unit.parent_unit_id,
      kennzeichen: unit.kennzeichen,
      title: unit.title,
      description: unit.description,
      aussonderungsart: unit.aussonderungsart,
      retention_years: unit.retention_years,
      default_folder_type_id: unit.default_folder_type_id,
      stillgelegt: unit.stillgelegt,
    });
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!accessToken || !editing) return;
    await run(
      () =>
        editing.mode === "add"
          ? addAktenplanUnit(accessToken, form)
          : updateAktenplanUnit(accessToken, editing.unit.unit_id, form),
      t("aktenplan.saved")
    );
    setEditing(null);
  }

  function renderUnits(parent: string | null, depth: number) {
    const list = children.get(parent) ?? [];
    if (list.length === 0) return null;
    return (
      <ul className={`m-0 flex list-none flex-col gap-1 ${depth ? "pl-5" : "p-0"}`}>
        {list.map((unit) => (
          <li key={unit.unit_id} className="flex flex-col gap-1">
            <div
              className={`flex flex-wrap items-center justify-between gap-2 rounded-md border border-border px-3 py-1.5 ${
                unit.stillgelegt ? "opacity-60" : ""
              }`}
            >
              <span className="min-w-0">
                <strong>{unit.kennzeichen}</strong> {unit.title}
                <span className="ml-2 text-xs opacity-80">
                  {[
                    unit.leaf ? t("aktenplan.leaf") : null,
                    unit.aussonderungsart ? t(`aktenplan.art.${unit.aussonderungsart}`) : null,
                    unit.retention_years !== null
                      ? t("aktenplan.years", { years: unit.retention_years })
                      : null,
                    unit.stillgelegt ? t("aktenplan.stillgelegt") : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </span>
              {editable && (
                <span className="flex flex-wrap gap-1">
                  <button
                    type="button"
                    className={secondaryBtn}
                    aria-label={t("aktenplan.editUnit", { kennzeichen: unit.kennzeichen })}
                    onClick={() => startEdit(unit)}
                  >
                    {t("aktenplan.edit")}
                  </button>
                  <button
                    type="button"
                    className={secondaryBtn}
                    aria-label={t("aktenplan.addChildOf", { kennzeichen: unit.kennzeichen })}
                    onClick={() => startAdd(unit)}
                  >
                    {t("aktenplan.addChild")}
                  </button>
                  <button
                    type="button"
                    className={secondaryBtn}
                    aria-label={t("aktenplan.deleteUnit", { kennzeichen: unit.kennzeichen })}
                    disabled={busy}
                    onClick={() =>
                      run(
                        () => deleteAktenplanUnit(accessToken!, unit.unit_id),
                        t("aktenplan.deleted")
                      )
                    }
                  >
                    {t("aktenplan.delete")}
                  </button>
                </span>
              )}
            </div>
            {renderUnits(unit.unit_id, depth + 1)}
          </li>
        ))}
      </ul>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <p className="m-0 text-sm">{t("aktenplan.intro")}</p>
      <section aria-label={t("aktenplan.versions")} className="flex flex-col gap-2">
        <p className="m-0 text-sm" data-testid="aktenplan-status">
          {state?.released
            ? t("aktenplan.releasedStatus", {
                number: state.released.number,
                units: state.released.units,
                when: when(state.released.released_at),
              })
            : t("aktenplan.noReleased")}{" "}
          {state?.draft
            ? t("aktenplan.draftStatus", { number: state.draft.number, units: state.draft.units })
            : t("aktenplan.noDraft")}
        </p>
        <div className="flex flex-wrap gap-2">
          <div role="group" aria-label={t("aktenplan.show")} className="flex gap-1">
            {(["released", "draft"] as View[]).map((option) => (
              <button
                key={option}
                type="button"
                className={view === option ? primaryBtn : secondaryBtn}
                aria-pressed={view === option}
                onClick={() => {
                  setView(option);
                  setEditing(null);
                  setDiff(null);
                }}
              >
                {t(`aktenplan.view.${option}`)}
              </button>
            ))}
          </div>
          {state && !state.draft && (
            <button
              type="button"
              className={secondaryBtn}
              disabled={busy}
              onClick={() =>
                run(async () => {
                  await createAktenplanDraft(accessToken!);
                  setView("draft");
                }, t("aktenplan.draftCreated"))
              }
            >
              {t("aktenplan.createDraft")}
            </button>
          )}
          {state?.draft && (
            <>
              <button
                type="button"
                className={secondaryBtn}
                disabled={busy}
                onClick={async () => {
                  setError(null);
                  try {
                    setDiff(await getAktenplanDiff(accessToken!));
                  } catch (err) {
                    setError(errorText(err, t("aktenplan.loadError")));
                  }
                }}
              >
                {t("aktenplan.compare")}
              </button>
              <button
                type="button"
                className={secondaryBtn}
                disabled={busy}
                onClick={() => {
                  if (!window.confirm(t("aktenplan.discardConfirm"))) return;
                  void run(async () => {
                    await discardAktenplanDraft(accessToken!);
                    setView("released");
                    setDiff(null);
                  }, t("aktenplan.discarded"));
                }}
              >
                {t("aktenplan.discard")}
              </button>
            </>
          )}
        </div>
      </section>

      {error && (
        <p className="m-0 text-sm text-danger" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="m-0 rounded-md bg-accent-bg px-3 py-2 text-sm" role="status">
          {notice}
        </p>
      )}

      {diff && state?.draft && (
        <section
          aria-label={t("aktenplan.diffHeading")}
          className="flex flex-col gap-2 rounded-md border border-accent p-3"
        >
          <h2 className="m-0 text-base">{t("aktenplan.diffHeading")}</h2>
          {(["new", "changed", "stillgelegt", "removed"] as const).map((kind) => {
            const entries =
              kind === "changed"
                ? diff.changed.map((c) => ({
                    unit: c.unit,
                    extra: c.fields.map((f) => t(`aktenplan.field.${f}`)).join(", "),
                  }))
                : diff[kind].map((unit) => ({ unit, extra: "" }));
            return (
              <div key={kind} className="text-sm">
                <strong>
                  {t(`aktenplan.diff.${kind}`)} ({entries.length})
                </strong>
                {entries.length > 0 && (
                  <ul className="m-0 pl-5">
                    {entries.map(({ unit, extra }) => (
                      <li key={unit.unit_id}>
                        {unit.kennzeichen} {unit.title}
                        {extra ? ` – ${extra}` : ""}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            );
          })}
          <div>
            <button
              type="button"
              className={primaryBtn}
              disabled={busy || state.draft.units === 0}
              onClick={() => {
                if (!window.confirm(t("aktenplan.releaseConfirm"))) return;
                void run(async () => {
                  await releaseAktenplan(accessToken!);
                  setDiff(null);
                  setView("released");
                }, t("aktenplan.released"));
              }}
            >
              {t("aktenplan.release")}
            </button>
          </div>
        </section>
      )}

      <section aria-label={t(`aktenplan.view.${view}`)} className="flex flex-col gap-2">
        {units.length === 0 ? (
          <p className="m-0 text-sm italic opacity-70">{t("aktenplan.empty")}</p>
        ) : (
          renderUnits(null, 0)
        )}
        {editable && !editing && (
          <div>
            <button type="button" className={secondaryBtn} onClick={() => startAdd(null)}>
              {t("aktenplan.addTop")}
            </button>
          </div>
        )}
      </section>

      {editable && editing && (
        <form
          aria-label={
            editing.mode === "add" ? t("aktenplan.addHeading") : t("aktenplan.editHeading")
          }
          className="grid gap-2 rounded-md border border-border p-3 sm:grid-cols-2"
          onSubmit={save}
        >
          <h2 className="m-0 text-base sm:col-span-2">
            {editing.mode === "add"
              ? editing.parent
                ? t("aktenplan.addUnder", { kennzeichen: editing.parent.kennzeichen })
                : t("aktenplan.addHeading")
              : t("aktenplan.editHeading")}
          </h2>
          <label className="flex flex-col gap-1 text-sm" htmlFor="aktenplan-kennzeichen">
            {t("aktenplan.field.kennzeichen")}
            <input
              id="aktenplan-kennzeichen"
              className={fieldInput}
              required
              value={form.kennzeichen}
              onChange={(e) => setForm({ ...form, kennzeichen: e.target.value })}
            />
          </label>
          <label className="flex flex-col gap-1 text-sm" htmlFor="aktenplan-title">
            {t("aktenplan.field.title")}
            <input
              id="aktenplan-title"
              className={fieldInput}
              required
              value={form.title}
              onChange={(e) => setForm({ ...form, title: e.target.value })}
            />
          </label>
          <label className="flex flex-col gap-1 text-sm" htmlFor="aktenplan-art">
            {t("aktenplan.field.aussonderungsart")}
            <select
              id="aktenplan-art"
              className={fieldInput}
              value={form.aussonderungsart ?? ""}
              onChange={(e) =>
                setForm({
                  ...form,
                  aussonderungsart: (e.target.value || null) as AktenplanUnit["aussonderungsart"],
                })
              }
            >
              <option value="">{t("aktenplan.none")}</option>
              {(["A", "B", "V"] as const).map((art) => (
                <option key={art} value={art}>
                  {t(`aktenplan.art.${art}`)}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-sm" htmlFor="aktenplan-years">
            {t("aktenplan.field.retention_years")}
            <input
              id="aktenplan-years"
              type="number"
              min={0}
              max={200}
              className={fieldInput}
              value={form.retention_years ?? ""}
              onChange={(e) =>
                setForm({
                  ...form,
                  retention_years: e.target.value === "" ? null : Number(e.target.value),
                })
              }
            />
          </label>
          <label className="flex flex-col gap-1 text-sm" htmlFor="aktenplan-folder-type">
            {t("aktenplan.field.default_folder_type_id")}
            <select
              id="aktenplan-folder-type"
              className={fieldInput}
              value={form.default_folder_type_id ?? ""}
              onChange={(e) =>
                setForm({
                  ...form,
                  default_folder_type_id: e.target.value ? Number(e.target.value) : null,
                })
              }
            >
              <option value="">{t("aktenplan.none")}</option>
              {folderTypes.map((type) => (
                <option key={type.id} value={type.id}>
                  {type.name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-2 text-sm" htmlFor="aktenplan-stillgelegt">
            <input
              id="aktenplan-stillgelegt"
              type="checkbox"
              checked={form.stillgelegt}
              onChange={(e) => setForm({ ...form, stillgelegt: e.target.checked })}
            />
            {t("aktenplan.field.stillgelegt")}
          </label>
          <label
            className="flex flex-col gap-1 text-sm sm:col-span-2"
            htmlFor="aktenplan-description"
          >
            {t("aktenplan.field.description")}
            <textarea
              id="aktenplan-description"
              className={fieldInput}
              rows={2}
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
            />
          </label>
          <div className="flex flex-wrap gap-2 sm:col-span-2">
            <button type="submit" className={primaryBtn} disabled={busy}>
              {t("aktenplan.save")}
            </button>
            <button type="button" className={secondaryBtn} onClick={() => setEditing(null)}>
              {t("aktenplan.cancel")}
            </button>
          </div>
        </form>
      )}

      {editable && <AktenplanImport onImported={load} />}
      {state && (
        <AktenplanXdomea
          hasReleased={state.released != null}
          onImported={async () => {
            setView("draft");
            await load();
          }}
        />
      )}
    </div>
  );
}

function AktenplanImport({ onImported }: { onImported: () => Promise<void> }) {
  const { t } = useI18n();
  const { accessToken } = useAuth();
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<AktenplanImportResult | null>(null);
  const [mapping, setMapping] = useState<Partial<Record<AktenplanImportField, string>>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function call(chosen: File, withMapping: boolean, apply: boolean) {
    if (!accessToken) return;
    setBusy(true);
    setError(null);
    try {
      const outcome = await importAktenplanTable(
        accessToken,
        chosen,
        withMapping ? mapping : null,
        apply
      );
      setResult(outcome);
      if (!withMapping) setMapping(outcome.mapping);
      if (apply) await onImported();
    } catch (err) {
      setError(errorText(err, t("aktenplan.importError")));
    } finally {
      setBusy(false);
    }
  }

  const ready = Boolean(mapping.kennzeichen && mapping.title);

  return (
    <section
      aria-label={t("aktenplan.importHeading")}
      className="flex flex-col gap-2 rounded-md border border-border p-3"
    >
      <h2 className="m-0 text-base">{t("aktenplan.importHeading")}</h2>
      <p className="m-0 text-sm">{t("aktenplan.importIntro")}</p>
      <label className="flex flex-col gap-1 text-sm" htmlFor="aktenplan-import-file">
        {t("aktenplan.importFile")}
        <input
          id="aktenplan-import-file"
          type="file"
          accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          onChange={(e) => {
            const chosen = e.target.files?.[0] ?? null;
            setFile(chosen);
            setResult(null);
            setMapping({});
            if (chosen) void call(chosen, false, false);
          }}
        />
      </label>
      {result && file && result.columns.length > 0 && (
        <div className="grid gap-2 sm:grid-cols-3">
          {AKTENPLAN_IMPORT_FIELDS.map((target) => (
            <label
              key={target}
              className="flex flex-col gap-1 text-sm"
              htmlFor={`aktenplan-map-${target}`}
            >
              {t(`aktenplan.field.${target}`)}
              <select
                id={`aktenplan-map-${target}`}
                className={fieldInput}
                value={mapping[target] ?? ""}
                onChange={(e) => setMapping({ ...mapping, [target]: e.target.value || undefined })}
              >
                <option value="">{t("aktenplan.notAssigned")}</option>
                {result.columns.map((column) => (
                  <option key={column} value={column}>
                    {column}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
      )}
      {file && result && (
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            className={secondaryBtn}
            disabled={busy || !ready}
            onClick={() => call(file, true, false)}
          >
            {t("aktenplan.preview")}
          </button>
          <button
            type="button"
            className={primaryBtn}
            disabled={busy || !ready || result.rows.length === 0 || result.applied}
            onClick={() => call(file, true, true)}
          >
            {t("aktenplan.apply")}
          </button>
        </div>
      )}
      {error && (
        <p className="m-0 text-sm text-danger" role="alert">
          {error}
        </p>
      )}
      {result && result.rows.length > 0 && (
        <>
          <p className="m-0 text-sm" role="status">
            {result.applied ? t("aktenplan.imported") : t("aktenplan.previewed")}{" "}
            {Object.entries(result.counts)
              .map(([status, count]) => `${t(`aktenplan.status.${status}`)}: ${count}`)
              .join(" · ")}
          </p>
          <div className="max-h-80 overflow-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="text-left">
                  <th className="border-b border-border px-2 py-1">{t("aktenplan.row")}</th>
                  <th className="border-b border-border px-2 py-1">
                    {t("aktenplan.field.kennzeichen")}
                  </th>
                  <th className="border-b border-border px-2 py-1">{t("aktenplan.field.title")}</th>
                  <th className="border-b border-border px-2 py-1">
                    {t("aktenplan.field.parent")}
                  </th>
                  <th className="border-b border-border px-2 py-1">{t("aktenplan.result")}</th>
                </tr>
              </thead>
              <tbody>
                {result.rows.map((row) => (
                  <tr key={row.row}>
                    <td className="border-b border-border px-2 py-1">{row.row}</td>
                    <td className="border-b border-border px-2 py-1">{row.kennzeichen}</td>
                    <td className="border-b border-border px-2 py-1">{row.title}</td>
                    <td className="border-b border-border px-2 py-1">
                      {row.parent_kennzeichen ?? "–"}
                    </td>
                    <td className="border-b border-border px-2 py-1">
                      {t(`aktenplan.status.${row.status}`)}
                      {row.error ? ` – ${row.error}` : ""}
                      {row.changes.length > 0
                        ? ` (${row.changes.map((f) => t(`aktenplan.field.${f}`)).join(", ")})`
                        : ""}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

function download(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

// xdomea 0301/0302 (P109-S6b, ADR 0293 Decision 6): a plan received from
// another authority fills the draft (with the receipt to send back); the
// released plan goes out as a 0301.
function AktenplanXdomea({
  hasReleased,
  onImported,
}: {
  hasReleased: boolean;
  onImported: () => Promise<void>;
}) {
  const { t } = useI18n();
  const { accessToken } = useAuth();
  const [ownName, setOwnName] = useState("");
  const [recipient, setRecipient] = useState("");
  const [version, setVersion] = useState<"3.1.0" | "4.0.0">("4.0.0");
  const [bezeichnung, setBezeichnung] = useState("Aktenplan");
  const [result, setResult] = useState<AktenplanXdomeaImportResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function receive(file: File) {
    if (!accessToken) return;
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await importAktenplanXdomea(accessToken, file, ownName.trim() || "OG Doc"));
      await onImported();
    } catch (err) {
      setError(errorText(err, t("aktenplan.xdomea.importError")));
    } finally {
      setBusy(false);
    }
  }

  async function send() {
    if (!accessToken) return;
    setBusy(true);
    setError(null);
    try {
      const blob = await exportAktenplanXdomea(accessToken, {
        version,
        sender: ownName.trim() || "OG Doc",
        recipient: recipient.trim() || "Empfänger",
        bezeichnung: bezeichnung.trim() || "Aktenplan",
      });
      download(blob, `aktenplan-0301-${version}.xml`);
    } catch (err) {
      setError(errorText(err, t("aktenplan.xdomea.exportError")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      aria-label={t("aktenplan.xdomea.heading")}
      className="flex flex-col gap-2 rounded-md border border-border p-3"
    >
      <h2 className="m-0 text-base">{t("aktenplan.xdomea.heading")}</h2>
      <p className="m-0 text-sm">{t("aktenplan.xdomea.intro")}</p>
      <label className="flex flex-col gap-1 text-sm" htmlFor="aktenplan-xdomea-own">
        {t("aktenplan.xdomea.ownName")}
        <input
          id="aktenplan-xdomea-own"
          className={fieldInput}
          value={ownName}
          placeholder="OG Doc"
          onChange={(e) => setOwnName(e.target.value)}
        />
      </label>
      <label className="flex flex-col gap-1 text-sm" htmlFor="aktenplan-xdomea-file">
        {t("aktenplan.xdomea.receive")}
        <input
          id="aktenplan-xdomea-file"
          type="file"
          accept=".xml,application/xml,text/xml"
          disabled={busy}
          onChange={(e) => {
            const chosen = e.target.files?.[0];
            if (chosen) void receive(chosen);
          }}
        />
      </label>
      {result && (
        <div className="flex flex-col gap-1 text-sm" role="status">
          <span>
            {t("aktenplan.xdomea.received", {
              name: result.bezeichnung,
              sender: result.sender ?? "–",
              version: result.version,
            })}{" "}
            {Object.entries(result.counts)
              .map(([status, count]) => `${t(`aktenplan.status.${status}`)}: ${count}`)
              .join(" · ")}
          </span>
          {result.rows.map((row) => (
            <span key={row.row} className="text-danger">
              {row.kennzeichen}: {row.error}
            </span>
          ))}
          {result.receipt && (
            <div>
              <button
                type="button"
                className={secondaryBtn}
                onClick={() =>
                  download(
                    new Blob([result.receipt!], { type: "application/xml" }),
                    `aktenplan-0302-${result.version}.xml`
                  )
                }
              >
                {t("aktenplan.xdomea.receipt")}
              </button>
            </div>
          )}
        </div>
      )}
      <div className="grid gap-2 sm:grid-cols-3">
        <label className="flex flex-col gap-1 text-sm" htmlFor="aktenplan-xdomea-recipient">
          {t("aktenplan.xdomea.recipient")}
          <input
            id="aktenplan-xdomea-recipient"
            className={fieldInput}
            value={recipient}
            onChange={(e) => setRecipient(e.target.value)}
          />
        </label>
        <label className="flex flex-col gap-1 text-sm" htmlFor="aktenplan-xdomea-name">
          {t("aktenplan.xdomea.bezeichnung")}
          <input
            id="aktenplan-xdomea-name"
            className={fieldInput}
            value={bezeichnung}
            onChange={(e) => setBezeichnung(e.target.value)}
          />
        </label>
        <label className="flex flex-col gap-1 text-sm" htmlFor="aktenplan-xdomea-version">
          {t("aktenplan.xdomea.version")}
          <select
            id="aktenplan-xdomea-version"
            className={fieldInput}
            value={version}
            onChange={(e) => setVersion(e.target.value as "3.1.0" | "4.0.0")}
          >
            <option value="4.0.0">4.0.0</option>
            <option value="3.1.0">3.1.0</option>
          </select>
        </label>
      </div>
      <div>
        <button
          type="button"
          className={secondaryBtn}
          disabled={busy || !hasReleased}
          onClick={() => void send()}
        >
          {t("aktenplan.xdomea.send")}
        </button>
      </div>
      {error && (
        <p className="m-0 text-sm text-danger" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
