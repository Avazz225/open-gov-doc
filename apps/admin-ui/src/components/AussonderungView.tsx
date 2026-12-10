"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  aussonderungRunAction,
  createAussonderungRun,
  downloadAbgabeMessage,
  downloadAussonderungMessage,
  getAussonderungConfig,
  getAussonderungRun,
  listAbgaben,
  listAussonderungDue,
  listAussonderungMessages,
  listAussonderungRuns,
  pollAussonderungExchange,
  putAussonderungConfig,
  releaseAussonderungItem,
  uploadAussonderungAnswer,
  type Abgabe,
  type AussonderungConfig,
  type AussonderungDue,
  type AussonderungMessage,
  type AussonderungRun,
  type AussonderungRunDetail,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { BoundedList } from "@/components/BoundedList";
import { PrincipalName } from "./PrincipalName";

// Aussonderung to the competent archive (P105-S15, ADR 0285): the archive
// and procedure, what is due, the runs with their objects and xdomea
// messages, answers the archive sent by other means, and the Abgaben with
// their confirmations. Runs move on by themselves (scheduler, exchange
// folder); "Nächster Schritt" only does the next step now.

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const fieldInput =
  "box-border w-full min-w-0 rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none focus:border-accent focus:ring-2 focus:ring-accent-bg";
const checkLabel = "!flex-row items-center gap-1";

const OPEN_RUN_STATES = [
  "offered",
  "offer_received",
  "evaluated",
  "transferred",
  "transfer_received",
];
const RELEASABLE_ITEM_STATES = ["offered", "undecided", "to_transfer", "import_failed"];
const BAD_STATES = ["import_failed", "undecided", "failed", "cancelled", "unmatched"];

function triggerBrowserDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

function when(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString() : "–";
}

function dueKey(entry: { kind: string; object_id: string }): string {
  return `${entry.kind}:${entry.object_id}`;
}

export function AussonderungView() {
  const { accessToken, permissions } = useAuth();
  const { t } = useI18n();
  const canSeeAbgaben = permissions.includes("archival.read");
  const [config, setConfig] = useState<AussonderungConfig | null>(null);
  const [due, setDue] = useState<AussonderungDue[] | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [runs, setRuns] = useState<AussonderungRun[]>([]);
  const [detail, setDetail] = useState<AussonderungRunDetail | null>(null);
  const [unmatched, setUnmatched] = useState<AussonderungMessage[]>([]);
  const [abgaben, setAbgaben] = useState<Abgabe[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Unknown states (a newer backend) show their raw name.
  const label = (group: string, value: string) => {
    const key = `aussonderung.${group}.${value}`;
    const text = t(key);
    return text === key ? value : text;
  };
  const state = (value: string) => label("state", value);

  const reload = useCallback(async () => {
    if (!accessToken) return;
    try {
      const [loadedConfig, loadedRuns, loadedUnmatched] = await Promise.all([
        getAussonderungConfig(accessToken),
        listAussonderungRuns(accessToken),
        listAussonderungMessages(accessToken, "unmatched"),
      ]);
      setConfig(loadedConfig);
      setRuns(loadedRuns);
      setUnmatched(loadedUnmatched);
      if (canSeeAbgaben) setAbgaben(await listAbgaben(accessToken));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.loadError"));
    }
    try {
      setDue(await listAussonderungDue(accessToken));
    } catch (err) {
      setDue([]);
      setError(err instanceof ApiError ? err.message : t("common.loadError"));
    }
  }, [accessToken, canSeeAbgaben, t]);

  useEffect(() => {
    reload();
  }, [reload]);

  async function act(action: () => Promise<string | null>) {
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

  const patch = (changes: Partial<AussonderungConfig>) =>
    setConfig((c) => (c ? { ...c, ...changes } : c));

  function saveConfig(event: FormEvent) {
    event.preventDefault();
    if (!accessToken || !config) return;
    act(async () => {
      const saved = await putAussonderungConfig(accessToken, config);
      if (saved.pending_approval_request_id) {
        // Four-eyes (P107-S2): the form keeps the requested values.
        return t("aussonderung.configPendingApproval");
      }
      setConfig(saved);
      return t("aussonderung.configSaved");
    });
  }

  function toggle(entry: AussonderungDue) {
    setSelected((current) => {
      const next = new Set(current);
      const key = dueKey(entry);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  function createRun() {
    if (!accessToken || !due) return;
    const selection = selected.size
      ? due
          .filter((entry) => selected.has(dueKey(entry)))
          .map((entry) => ({ kind: entry.kind, object_id: entry.object_id }))
      : null;
    act(async () => {
      const run = await createAussonderungRun(accessToken, selection);
      setSelected(new Set());
      setDetail(run);
      await reload();
      return t("aussonderung.runCreated", { count: run.items.length });
    });
  }

  function openRun(runId: string) {
    if (!accessToken) return;
    act(async () => {
      setDetail(await getAussonderungRun(accessToken, runId));
      return null;
    });
  }

  function runAction(action: "cancel" | "advance") {
    if (!accessToken || !detail) return;
    if (action === "cancel" && !window.confirm(t("aussonderung.confirmCancel"))) return;
    act(async () => {
      setDetail(await aussonderungRunAction(accessToken, detail.id, action));
      await reload();
      return action === "cancel" ? t("aussonderung.cancelled") : t("aussonderung.advanced");
    });
  }

  function release(itemId: number) {
    if (!accessToken || !detail) return;
    act(async () => {
      setDetail(await releaseAussonderungItem(accessToken, detail.id, itemId));
      await reload();
      return t("aussonderung.released");
    });
  }

  function download(id: string, filename: string, abgabe = false) {
    if (!accessToken) return;
    act(async () => {
      const blob = abgabe
        ? await downloadAbgabeMessage(accessToken, id)
        : await downloadAussonderungMessage(accessToken, id);
      triggerBrowserDownload(blob, filename);
      return null;
    });
  }

  function upload(file: File | undefined) {
    if (!accessToken || !file) return;
    act(async () => {
      const result = await uploadAussonderungAnswer(accessToken, file);
      if (detail) setDetail(await getAussonderungRun(accessToken, detail.id));
      await reload();
      return t("aussonderung.answerReceived", { code: String(result.code ?? "") });
    });
  }

  function poll() {
    if (!accessToken) return;
    act(async () => {
      const result = await pollAussonderungExchange(accessToken);
      if (detail) setDetail(await getAussonderungRun(accessToken, detail.id));
      await reload();
      return t("aussonderung.polled", { count: result.handled });
    });
  }

  if (config === null && error === null) return <p>{t("common.loading")}</p>;

  return (
    <div className="flex flex-col gap-6">
      <p className="m-0 text-sm opacity-80">{t("aussonderung.intro")}</p>

      {error && (
        <p className="m-0 text-danger" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="m-0 text-sm" role="status">
          {notice}
        </p>
      )}

      {config && (
        <section className="flex flex-col gap-3">
          <h2 id="aussonderung-config" className="m-0">
            {t("aussonderung.configHeading")}
          </h2>
          <form
            className="flex flex-col gap-4 rounded-lg border border-border p-4"
            onSubmit={saveConfig}
          >
            <label className={checkLabel}>
              <input
                type="checkbox"
                checked={config.enabled}
                onChange={(e) => patch({ enabled: e.target.checked })}
              />
              {t("aussonderung.enabled")}
            </label>
            <div className="form-grid">
              <label>
                {t("aussonderung.archiveName")}
                <input
                  className={fieldInput}
                  value={config.archive_name}
                  onChange={(e) => patch({ archive_name: e.target.value })}
                />
              </label>
              <label>
                {t("aussonderung.shortName")}
                <input
                  className={fieldInput}
                  value={config.archive_short_name ?? ""}
                  onChange={(e) => patch({ archive_short_name: e.target.value || null })}
                />
              </label>
              <label>
                {t("aussonderung.senderName")}
                <input
                  className={fieldInput}
                  value={config.sender_name}
                  onChange={(e) => patch({ sender_name: e.target.value })}
                />
              </label>
              <label>
                {t("aussonderung.shortName")}
                <input
                  className={fieldInput}
                  value={config.sender_short_name ?? ""}
                  onChange={(e) => patch({ sender_short_name: e.target.value || null })}
                />
              </label>
              <label>
                {t("aussonderung.version")}
                <select
                  className={fieldInput}
                  value={config.version}
                  onChange={(e) =>
                    patch({ version: e.target.value as AussonderungConfig["version"] })
                  }
                >
                  <option value="4.0.0">xdomea 4.0.0</option>
                  <option value="3.1.0">xdomea 3.1.0</option>
                </select>
              </label>
              <label>
                {t("aussonderung.procedure")}
                <select
                  className={fieldInput}
                  value={config.procedure}
                  onChange={(e) =>
                    patch({ procedure: e.target.value as AussonderungConfig["procedure"] })
                  }
                >
                  <option value="full">{t("aussonderung.procedureFull")}</option>
                  <option value="simplified">{t("aussonderung.procedureSimplified")}</option>
                </select>
              </label>
              <label>
                {t("aussonderung.transport")}
                <select
                  className={fieldInput}
                  value={config.transport}
                  onChange={(e) =>
                    patch({ transport: e.target.value as AussonderungConfig["transport"] })
                  }
                >
                  <option value="manual">{t("aussonderung.transportManual")}</option>
                  <option value="exchange" disabled={!config.exchange_dir}>
                    {t("aussonderung.transportExchange")}
                  </option>
                </select>
              </label>
              <label>
                {t("aussonderung.scheduleDays")}
                <input
                  className={fieldInput}
                  type="number"
                  min={1}
                  max={3650}
                  value={config.schedule_days ?? ""}
                  onChange={(e) =>
                    patch({ schedule_days: e.target.value ? Number(e.target.value) : null })
                  }
                />
              </label>
            </div>
            <p className="m-0 text-sm opacity-70">
              {config.exchange_dir
                ? t("aussonderung.exchangeDir", { dir: config.exchange_dir })
                : t("aussonderung.noExchangeDir")}
              {config.last_collected_at &&
                ` · ${t("aussonderung.lastCollected", { at: when(config.last_collected_at) })}`}
            </p>
            <div>
              <button type="submit" className={primaryBtn} disabled={busy}>
                {t("common.save")}
              </button>
            </div>
          </form>
        </section>
      )}

      <section className="flex flex-col gap-3">
        <h2 id="aussonderung-due" className="m-0">
          {t("aussonderung.dueHeading")}
        </h2>
        <p className="m-0 text-sm opacity-80">{t("aussonderung.dueHint")}</p>
        {due === null ? (
          <p className="m-0">{t("common.loading")}</p>
        ) : due.length === 0 ? (
          <p className="m-0 italic opacity-70">{t("aussonderung.dueEmpty")}</p>
        ) : (
          <BoundedList label={t("aussonderung.dueHeading")} total={due.length}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>
                    <span className="sr-only">{t("aussonderung.select")}</span>
                  </th>
                  <th>{t("aussonderung.object")}</th>
                  <th>{t("aussonderung.kind")}</th>
                  <th>{t("aussonderung.dueSince")}</th>
                </tr>
              </thead>
              <tbody>
                {due.map((entry) => (
                  <tr key={dueKey(entry)}>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={t("aussonderung.selectObject", { title: entry.title })}
                        checked={selected.has(dueKey(entry))}
                        onChange={() => toggle(entry)}
                      />
                    </td>
                    <td className="break-words">
                      {entry.title}
                      {entry.kennzeichen && (
                        <span className="block text-sm opacity-70">{entry.kennzeichen}</span>
                      )}
                    </td>
                    <td>{t(`aussonderung.kinds.${entry.kind}`)}</td>
                    <td className="whitespace-nowrap">{when(entry.due_since)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </BoundedList>
        )}
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            className={primaryBtn}
            disabled={busy || !due || due.length === 0 || !config?.enabled}
            onClick={createRun}
          >
            {selected.size
              ? t("aussonderung.createSelected", { count: selected.size })
              : t("aussonderung.createAll")}
          </button>
          {!config?.enabled && (
            <span className="self-center text-sm opacity-70">{t("aussonderung.disabledHint")}</span>
          )}
        </div>
      </section>

      <section className="flex flex-col gap-3">
        <h2 id="aussonderung-runs" className="m-0">
          {t("aussonderung.runsHeading")}
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          <label className={`${secondaryBtn} cursor-pointer`}>
            {t("aussonderung.uploadAnswer")}
            <input
              type="file"
              accept=".xml,.zip"
              className="sr-only"
              disabled={busy}
              onChange={(e) => {
                upload(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
          </label>
          {config?.transport === "exchange" && (
            <button type="button" className={secondaryBtn} disabled={busy} onClick={poll}>
              {t("aussonderung.poll")}
            </button>
          )}
        </div>
        {runs.length === 0 ? (
          <p className="m-0 italic opacity-70">{t("aussonderung.runsEmpty")}</p>
        ) : (
          <BoundedList label={t("aussonderung.runsHeading")} total={runs.length}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>{t("aussonderung.created")}</th>
                  <th>{t("aussonderung.status")}</th>
                  <th>{t("aussonderung.objects")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <tr key={run.id} className={detail?.id === run.id ? "bg-accent-bg" : undefined}>
                    <td className="whitespace-nowrap">
                      {when(run.created_at)}
                      <span className="block text-sm opacity-70">
                        {run.archive_name} · {run.version} ·{" "}
                        {run.procedure === "full"
                          ? t("aussonderung.procedureFull")
                          : t("aussonderung.procedureSimplified")}
                      </span>
                    </td>
                    <td>
                      <span className={`badge ${BAD_STATES.includes(run.state) ? "down" : "ok"}`}>
                        {state(run.state)}
                      </span>
                    </td>
                    <td className="text-sm">
                      {Object.entries(run.counts)
                        .map(([key, count]) => `${count} ${state(key)}`)
                        .join(", ") || "–"}
                    </td>
                    <td>
                      <button
                        type="button"
                        className={secondaryBtn}
                        disabled={busy}
                        onClick={() => openRun(run.id)}
                      >
                        {t("aussonderung.open")}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </BoundedList>
        )}

        {detail && (
          <article className="flex flex-col gap-3 rounded-lg border border-border p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3 className="m-0 break-words">
                {t("aussonderung.runOf", { at: when(detail.created_at) })}{" "}
                <span className={`badge ${BAD_STATES.includes(detail.state) ? "down" : "ok"}`}>
                  {state(detail.state)}
                </span>
              </h3>
              {OPEN_RUN_STATES.includes(detail.state) && (
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    className={secondaryBtn}
                    disabled={busy}
                    onClick={() => runAction("advance")}
                  >
                    {t("aussonderung.advance")}
                  </button>
                  <button
                    type="button"
                    className={secondaryBtn}
                    disabled={busy}
                    onClick={() => runAction("cancel")}
                  >
                    {t("aussonderung.cancel")}
                  </button>
                </div>
              )}
            </div>
            <p className="m-0 text-sm opacity-70">
              {detail.archive_name} · xdomea {detail.version} ·{" "}
              <PrincipalName value={detail.created_by} />
              {detail.error && <span className="block text-danger">{detail.error}</span>}
            </p>
            <BoundedList label={t("aussonderung.objects")} total={detail.items.length}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>{t("aussonderung.object")}</th>
                    <th>{t("aussonderung.status")}</th>
                    <th>{t("aussonderung.result")}</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {detail.items.map((item) => (
                    <tr key={item.id}>
                      <td className="break-words">
                        {item.title}
                        <span className="block text-sm opacity-70">
                          {t(`aussonderung.kinds.${item.kind}`)}
                          {item.kennzeichen && ` · ${item.kennzeichen}`}
                        </span>
                      </td>
                      <td>
                        <span
                          className={`badge ${BAD_STATES.includes(item.state) ? "down" : "ok"}`}
                        >
                          {state(item.state)}
                        </span>
                      </td>
                      <td className="text-sm">
                        {item.evaluation && (
                          <span className="block">
                            {t("aussonderung.evaluation", {
                              code: item.evaluation,
                              label: label("evaluations", item.evaluation),
                            })}
                          </span>
                        )}
                        {item.archivkennung && (
                          <span className="block font-mono">{item.archivkennung}</span>
                        )}
                        {item.error && <span className="block text-danger">{item.error}</span>}
                        {item.deleted_at && (
                          <span className="block opacity-70">
                            {t("aussonderung.deletedAt", { at: when(item.deleted_at) })}
                          </span>
                        )}
                      </td>
                      <td>
                        {OPEN_RUN_STATES.includes(detail.state) &&
                          RELEASABLE_ITEM_STATES.includes(item.state) && (
                            <button
                              type="button"
                              className={secondaryBtn}
                              disabled={busy}
                              onClick={() => release(item.id)}
                            >
                              {t("aussonderung.release")}
                            </button>
                          )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </BoundedList>
            <h4 className="m-0 text-sm font-semibold">{t("aussonderung.messages")}</h4>
            <ul className="m-0 flex list-none flex-col gap-1 p-0 text-sm">
              {detail.messages.map((message) => (
                <li key={message.id} className="flex flex-wrap items-center gap-x-2">
                  <button
                    type="button"
                    className="border-0 bg-transparent p-0 font-mono text-sm text-accent underline"
                    title={`${t("aussonderung.download")}: ${message.filename}`}
                    onClick={() => download(message.id, message.filename)}
                  >
                    {message.code}
                  </button>
                  <span>
                    {message.direction === "out"
                      ? t("aussonderung.sent")
                      : t("aussonderung.received")}
                  </span>
                  <span className="opacity-70">{when(message.created_at)}</span>
                </li>
              ))}
            </ul>
          </article>
        )}
      </section>

      {unmatched.length > 0 && (
        <section className="flex flex-col gap-3">
          <h2 id="aussonderung-unmatched" className="m-0">
            {t("aussonderung.unmatchedHeading")}
          </h2>
          <p className="m-0 text-sm opacity-80">{t("aussonderung.unmatchedHint")}</p>
          <ul className="m-0 flex list-none flex-col gap-1 p-0 text-sm">
            {unmatched.map((message) => (
              <li key={message.id} className="flex flex-wrap items-center gap-2">
                <span className="font-mono">{message.code}</span>
                <span className="opacity-70">{when(message.created_at)}</span>
                <span className="break-words">{message.detail}</span>
                <button
                  type="button"
                  className="border-0 bg-transparent p-0 text-sm text-accent underline"
                  onClick={() => download(message.id, message.filename)}
                >
                  {t("aussonderung.download")}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      {canSeeAbgaben && (
        <section className="flex flex-col gap-3">
          <h2 id="aussonderung-abgaben" className="m-0">
            {t("aussonderung.abgabenHeading")}
          </h2>
          <p className="m-0 text-sm opacity-80">{t("aussonderung.abgabenHint")}</p>
          {abgaben.length === 0 ? (
            <p className="m-0 italic opacity-70">{t("aussonderung.abgabenEmpty")}</p>
          ) : (
            <BoundedList label={t("aussonderung.abgabenHeading")} total={abgaben.length}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>{t("aussonderung.created")}</th>
                    <th>{t("aussonderung.partner")}</th>
                    <th>{t("aussonderung.status")}</th>
                  </tr>
                </thead>
                <tbody>
                  {abgaben.map((abgabe) => (
                    <tr key={abgabe.id}>
                      <td>
                        {when(abgabe.created_at)}
                        <span className="block text-sm opacity-70">
                          {abgabe.direction === "out"
                            ? t("aussonderung.abgabeOut")
                            : t("aussonderung.abgabeIn")}{" "}
                          · {abgabe.version}
                        </span>
                      </td>
                      <td className="break-words">{abgabe.partner || "–"}</td>
                      <td>
                        <span
                          className={`badge ${BAD_STATES.includes(abgabe.state) ? "down" : "ok"}`}
                        >
                          {state(abgabe.state)}
                        </span>
                        <span className="mt-1 flex flex-wrap gap-x-2 text-sm">
                          {abgabe.messages.map((message) => (
                            <button
                              key={message.id}
                              type="button"
                              className="border-0 bg-transparent p-0 font-mono text-sm text-accent underline"
                              title={`${t("aussonderung.download")}: ${message.filename}`}
                              onClick={() => download(message.id, message.filename, true)}
                            >
                              {message.code}
                            </button>
                          ))}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </BoundedList>
          )}
        </section>
      )}
    </div>
  );
}
