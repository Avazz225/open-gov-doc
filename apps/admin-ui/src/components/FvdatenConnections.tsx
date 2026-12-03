"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  createFvConnection,
  deleteFvConnection,
  listFvConnections,
  listFvMessages,
  listIntegrationClients,
  updateFvConnection,
  type FvConnection,
  type FvMessage,
  type IntegrationClient,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// xdomea FVDaten (P105-S36, ADR 0287 Decision 7), below the hand-over targets:
// exchange-folder connections - each belongs to a Fachverfahren connection,
// whose rights its messages are carried out with - and the log of every
// message taken, from a folder or over HTTP, with its answers.

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg hover:opacity-90 disabled:opacity-50 whitespace-nowrap";
const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg hover:bg-accent-bg disabled:opacity-50 whitespace-nowrap";
const fieldInput =
  "box-border w-full min-w-0 rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg";

export function FvdatenConnections() {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [connections, setConnections] = useState<FvConnection[] | null>(null);
  const [clients, setClients] = useState<IntegrationClient[]>([]);
  const [messages, setMessages] = useState<FvMessage[]>([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [principal, setPrincipal] = useState("");
  const [path, setPath] = useState("");

  const fail = useCallback(
    (err: unknown) => setError(err instanceof ApiError ? err.message : t("common.loadError")),
    [t]
  );

  const load = useCallback(async () => {
    if (!accessToken) return;
    try {
      const [loaded, loadedClients, loadedMessages] = await Promise.all([
        listFvConnections(accessToken),
        listIntegrationClients(accessToken),
        listFvMessages(accessToken, statusFilter || undefined),
      ]);
      setConnections(loaded);
      setClients(loadedClients.filter((c) => c.principal_id));
      setMessages(loadedMessages.items);
    } catch (err) {
      fail(err);
      setConnections([]);
    }
  }, [accessToken, statusFilter, fail]);

  useEffect(() => {
    void load();
  }, [load]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    setNotice("");
    try {
      await action();
      await load();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  const clientName = (id: string) => clients.find((c) => c.principal_id === id)?.name ?? id;
  const when = (value: string | null) => (value ? new Date(value).toLocaleString() : "–");

  function create(event: FormEvent) {
    event.preventDefault();
    if (!accessToken) return;
    if (name.trim().length < 2) return setError(t("fvdaten.nameRequired"));
    if (!principal) return setError(t("fvdaten.clientRequired"));
    if (!path.trim()) return setError(t("fvdaten.pathRequired"));
    void run(async () => {
      const created = await createFvConnection(accessToken, {
        name: name.trim(),
        principal,
        exchange_path: path.trim(),
      });
      setNotice(t("fvdaten.created", { name: created.name, path: created.exchange_path }));
      setName("");
      setPath("");
    });
  }

  return (
    <section aria-labelledby="fvdaten-heading" className="flex flex-col gap-4">
      <h2 id="fvdaten-heading" className="m-0 text-lg">
        {t("fvdaten.heading")}
      </h2>
      <p className="m-0 text-sm opacity-80">{t("fvdaten.intro")}</p>
      {error && (
        <p className="m-0 text-danger" role="alert">
          {error}
        </p>
      )}
      <p className="m-0 text-sm" role="status">
        {notice}
      </p>

      {connections === null ? (
        <p>{t("common.loading")}</p>
      ) : connections.length === 0 ? (
        <p className="m-0 text-sm opacity-80">{t("fvdaten.empty")}</p>
      ) : (
        <div
          className="dms-scroll-x"
          role="group"
          aria-label={t("common.scrollRegion")}
          tabIndex={0}
        >
          <table className="data-table">
            <thead>
              <tr>
                <th>{t("fvdaten.name")}</th>
                <th>{t("fvdaten.client")}</th>
                <th>{t("fvdaten.path")}</th>
                <th>{t("fvdaten.state")}</th>
                <th>{t("fvdaten.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {connections.map((connection) => (
                <tr key={connection.id}>
                  <td>
                    <strong>{connection.name}</strong>
                  </td>
                  <td>{clientName(connection.principal)}</td>
                  <td className="min-w-[10rem] text-sm">
                    <span className="font-mono">{connection.exchange_path}/eingang</span>
                    <div className="opacity-80">
                      {t("fvdaten.lastPolled", { when: when(connection.last_polled_at) })}
                    </div>
                  </td>
                  <td>{connection.active ? t("fvdaten.active") : t("fvdaten.inactive")}</td>
                  <td>
                    <div className="flex min-w-[10rem] flex-wrap gap-2">
                      <button
                        type="button"
                        className={secondaryBtn}
                        disabled={busy}
                        onClick={() =>
                          void run(async () => {
                            await updateFvConnection(accessToken!, connection.id, {
                              active: !connection.active,
                            });
                          })
                        }
                      >
                        {connection.active ? t("fvdaten.deactivate") : t("fvdaten.activate")}
                      </button>
                      <button
                        type="button"
                        className={secondaryBtn}
                        disabled={busy}
                        onClick={() => {
                          if (
                            !window.confirm(t("fvdaten.confirmDelete", { name: connection.name }))
                          )
                            return;
                          void run(async () => {
                            await deleteFvConnection(accessToken!, connection.id);
                            setNotice(t("fvdaten.deleted", { name: connection.name }));
                          });
                        }}
                      >
                        {t("fvdaten.delete")}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <form
        className="flex flex-col gap-3 rounded-lg border border-border p-4"
        onSubmit={create}
        noValidate
        aria-labelledby="fvdaten-create-heading"
      >
        <h3 id="fvdaten-create-heading" className="m-0 text-base">
          {t("fvdaten.createHeading")}
        </h3>
        <div className="form-grid">
          <label>
            {t("fvdaten.name")}
            <input className={fieldInput} value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label>
            {t("fvdaten.client")}
            <select
              className={fieldInput}
              value={principal}
              onChange={(e) => setPrincipal(e.target.value)}
            >
              <option value="">{t("fvdaten.clientChoose")}</option>
              {clients.map((c) => (
                <option key={c.client_id} value={c.principal_id ?? ""}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("fvdaten.path")}
            <input
              className={fieldInput}
              value={path}
              placeholder="bauamt"
              onChange={(e) => setPath(e.target.value)}
            />
          </label>
        </div>
        <p className="m-0 text-sm opacity-70">{t("fvdaten.pathHint")}</p>
        <div>
          <button type="submit" className={primaryBtn} disabled={busy}>
            {t("fvdaten.create")}
          </button>
        </div>
      </form>

      <section aria-labelledby="fvdaten-log-heading" className="flex flex-col gap-2">
        <h3 id="fvdaten-log-heading" className="m-0 text-base">
          {t("fvdaten.logHeading")}
        </h3>
        <label className="flex flex-wrap items-center gap-2 text-sm">
          {t("fvdaten.filter")}
          <select
            className="box-border rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="">{t("fvdaten.all")}</option>
            {(["processed", "partial", "rejected", "failed"] as const).map((s) => (
              <option key={s} value={s}>
                {t(`fvdaten.status_${s}`)}
              </option>
            ))}
          </select>
        </label>
        {messages.length === 0 ? (
          <p className="m-0 text-sm opacity-80">{t("fvdaten.noMessages")}</p>
        ) : (
          <div
            className="dms-scroll-x"
            role="group"
            aria-label={t("common.scrollRegion")}
            tabIndex={0}
          >
            <table className="data-table">
              <thead>
                <tr>
                  <th>{t("fvdaten.when")}</th>
                  <th>{t("fvdaten.message")}</th>
                  <th>{t("fvdaten.client")}</th>
                  <th>{t("fvdaten.state")}</th>
                  <th>{t("fvdaten.answers")}</th>
                </tr>
              </thead>
              <tbody>
                {messages.map((message) => (
                  <tr key={message.id}>
                    <td className="whitespace-nowrap text-sm">{when(message.received_at)}</td>
                    <td className="min-w-[10rem] text-sm">
                      {message.code ?? "–"} {message.message_name ?? ""}
                      <div className="opacity-80">
                        {t(`fvdaten.transport_${message.transport}`)}
                        {message.file_name ? ` · ${message.file_name}` : ""}
                      </div>
                    </td>
                    <td className="text-sm">{clientName(message.principal)}</td>
                    <td className="min-w-[10rem] text-sm">
                      {t(`fvdaten.status_${message.status}`)}
                      {message.items_total > 0 && (
                        <div>
                          {t("fvdaten.items", {
                            ok: String(message.items_ok),
                            total: String(message.items_total),
                          })}
                        </div>
                      )}
                      {message.error && <div className="text-danger">{message.error}</div>}
                    </td>
                    <td className="text-sm">{message.answers.join(", ") || "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </section>
  );
}
