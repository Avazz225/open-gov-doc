"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  createWebhookSubscription,
  deleteWebhookSubscription,
  listIntegrationClients,
  listWebhookDeliveries,
  listWebhookEventTypes,
  listWebhookSubscriptions,
  redeliverWebhook,
  rotateWebhookSecret,
  testWebhookSubscription,
  updateWebhookSubscription,
  type IntegrationClient,
  type WebhookDelivery,
  type WebhookEventType,
  type WebhookSubscription,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// Webhook subscriptions (P105-S33, ADR 0287 Decision 4), below the
// Fachverfahren connections: each belongs to one connection and is delivered
// only for objects that connection may read. The signing secret is shown
// once; the delivery log shows every attempt and allows a redelivery.

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg hover:opacity-90 disabled:opacity-50 whitespace-nowrap";
const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg hover:bg-accent-bg disabled:opacity-50 whitespace-nowrap";
const fieldInput =
  "box-border w-full min-w-0 rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg";

const OBJECT_TYPES = ["document", "folder", "case"] as const;

interface ShownSecret {
  description: string;
  secret: string;
  previousValidUntil: string | null;
}

export function WebhookSubscriptions() {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [subs, setSubs] = useState<WebhookSubscription[] | null>(null);
  const [clients, setClients] = useState<IntegrationClient[]>([]);
  const [eventTypes, setEventTypes] = useState<WebhookEventType[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [shown, setShown] = useState<ShownSecret | null>(null);
  const [logFor, setLogFor] = useState<string | null>(null);
  const [logStatus, setLogStatus] = useState("");
  const [deliveries, setDeliveries] = useState<WebhookDelivery[] | null>(null);
  // Create form
  const [owner, setOwner] = useState("");
  const [url, setUrl] = useState("");
  const [description, setDescription] = useState("");
  const [events, setEvents] = useState<string[]>([]);
  const [scopeFolder, setScopeFolder] = useState("");
  const [scopeObjectType, setScopeObjectType] = useState("");
  const [scopeCase, setScopeCase] = useState("");
  const secretPanel = useRef<HTMLElement>(null);

  const fail = useCallback(
    (err: unknown) => setError(err instanceof ApiError ? err.message : t("common.loadError")),
    [t]
  );

  const load = useCallback(async () => {
    if (!accessToken) return;
    try {
      const [loadedSubs, loadedClients, loadedTypes] = await Promise.all([
        listWebhookSubscriptions(accessToken),
        listIntegrationClients(accessToken),
        listWebhookEventTypes(accessToken),
      ]);
      setSubs(loadedSubs);
      setClients(loadedClients.filter((c) => c.principal_id));
      setEventTypes(loadedTypes);
    } catch (err) {
      fail(err);
      setSubs([]);
    }
  }, [accessToken, fail]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (shown) secretPanel.current?.focus();
  }, [shown]);

  const loadLog = useCallback(
    async (id: string, status: string) => {
      if (!accessToken) return;
      setDeliveries(null);
      try {
        setDeliveries((await listWebhookDeliveries(accessToken, id, status || undefined)).items);
      } catch (err) {
        fail(err);
        setDeliveries([]);
      }
    },
    [accessToken, fail]
  );

  useEffect(() => {
    if (logFor) void loadLog(logFor, logStatus);
  }, [logFor, logStatus, loadLog]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    setNotice("");
    try {
      await action();
      await load();
      if (logFor) await loadLog(logFor, logStatus);
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  const clientName = (principal: string) =>
    clients.find((c) => c.principal_id === principal)?.name ?? principal;
  const label = (sub: WebhookSubscription) => sub.description || sub.url;
  const when = (value: string | null) => (value ? new Date(value).toLocaleString() : "–");

  function toggleEvent(name: string) {
    setEvents((current) =>
      current.includes(name) ? current.filter((e) => e !== name) : [...current, name]
    );
  }

  function create(event: FormEvent) {
    event.preventDefault();
    if (!accessToken) return;
    if (!owner) return setError(t("webhooks.ownerRequired"));
    if (!url.trim()) return setError(t("webhooks.urlRequired"));
    if (events.length === 0) return setError(t("webhooks.eventsRequired"));
    void run(async () => {
      const created = await createWebhookSubscription(accessToken, {
        owner_principal: owner,
        url: url.trim(),
        description: description.trim(),
        event_types: events,
        scope_folder_id: scopeFolder.trim() || null,
        scope_object_type_id: scopeObjectType ? Number(scopeObjectType) : null,
        scope_case_id: scopeCase.trim() || null,
      });
      setNotice(t("webhooks.created", { name: label(created) }));
      setShown({ description: label(created), secret: created.secret, previousValidUntil: null });
      setUrl("");
      setDescription("");
      setEvents([]);
      setScopeFolder("");
      setScopeObjectType("");
      setScopeCase("");
    });
  }

  function setActive(sub: WebhookSubscription, active: boolean) {
    if (!accessToken) return;
    void run(async () => {
      await updateWebhookSubscription(accessToken, sub.id, { active });
      setNotice(t(active ? "webhooks.resumed" : "webhooks.paused", { name: label(sub) }));
    });
  }

  function test(sub: WebhookSubscription) {
    if (!accessToken) return;
    void run(async () => {
      const result = await testWebhookSubscription(accessToken, sub.id);
      setNotice(
        result.status === "succeeded"
          ? t("webhooks.testOk", { code: String(result.last_status_code ?? "") })
          : t("webhooks.testFailed", {
              reason: result.last_error ?? `HTTP ${result.last_status_code ?? "?"}`,
            })
      );
    });
  }

  function rotate(sub: WebhookSubscription) {
    if (!accessToken) return;
    if (!window.confirm(t("webhooks.confirmRotate", { name: label(sub) }))) return;
    void run(async () => {
      const result = await rotateWebhookSecret(accessToken, sub.id);
      setShown({
        description: label(sub),
        secret: result.secret,
        previousValidUntil: result.previous_secret_valid_until,
      });
    });
  }

  function remove(sub: WebhookSubscription) {
    if (!accessToken) return;
    if (!window.confirm(t("webhooks.confirmDelete", { name: label(sub) }))) return;
    void run(async () => {
      await deleteWebhookSubscription(accessToken, sub.id);
      if (logFor === sub.id) setLogFor(null);
      setNotice(t("webhooks.deleted", { name: label(sub) }));
    });
  }

  function redeliver(delivery: WebhookDelivery) {
    if (!accessToken) return;
    void run(async () => {
      await redeliverWebhook(accessToken, delivery.id);
      setNotice(t("webhooks.redelivered"));
    });
  }

  function statusText(sub: WebhookSubscription) {
    if (sub.active) return t("webhooks.active");
    return sub.paused_reason ? t("webhooks.pausedByErrors") : t("webhooks.inactive");
  }

  const logSub = subs?.find((s) => s.id === logFor) ?? null;

  return (
    <section aria-labelledby="webhooks-heading" className="flex flex-col gap-4">
      <h2 id="webhooks-heading" className="m-0 text-lg">
        {t("webhooks.heading")}
      </h2>
      <p className="m-0 text-sm opacity-80">{t("webhooks.intro")}</p>
      {error && (
        <p className="m-0 text-danger" role="alert">
          {error}
        </p>
      )}
      <p className="m-0 text-sm" role="status">
        {notice}
      </p>

      {shown && (
        <section
          ref={secretPanel}
          tabIndex={-1}
          aria-labelledby="webhook-secret-heading"
          className="flex flex-col gap-2 rounded-lg border-2 border-accent p-4"
        >
          <h3 id="webhook-secret-heading" className="m-0 text-base">
            {t("webhooks.secretHeading", { name: shown.description })}
          </h3>
          <p className="m-0 text-sm">{t("webhooks.secretWarning")}</p>
          <p className="m-0 break-all font-mono text-sm">{shown.secret}</p>
          {shown.previousValidUntil && (
            <p className="m-0 text-sm">
              {t("webhooks.previousValid", { until: when(shown.previousValidUntil) })}
            </p>
          )}
          <div>
            <button type="button" className={primaryBtn} onClick={() => setShown(null)}>
              {t("webhooks.secretDone")}
            </button>
          </div>
        </section>
      )}

      {subs === null ? (
        <p>{t("common.loading")}</p>
      ) : subs.length === 0 ? (
        <p className="m-0 text-sm opacity-80">{t("webhooks.empty")}</p>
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
                <th>{t("webhooks.target")}</th>
                <th>{t("webhooks.owner")}</th>
                <th>{t("webhooks.events")}</th>
                <th>{t("webhooks.status")}</th>
                <th>{t("webhooks.lastDelivery")}</th>
                <th>{t("webhooks.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {subs.map((sub) => (
                <tr key={sub.id}>
                  <td>
                    {sub.description && <strong>{sub.description}</strong>}
                    <div className="min-w-[11rem] font-mono text-sm [overflow-wrap:anywhere]">
                      {sub.url}
                    </div>
                    {(sub.scope_folder_id || sub.scope_object_type_id || sub.scope_case_id) && (
                      <div className="text-sm opacity-80">
                        {[
                          sub.scope_folder_id &&
                            t("webhooks.scopeFolderShort", { id: sub.scope_folder_id }),
                          sub.scope_object_type_id &&
                            t("webhooks.scopeObjectTypeShort", {
                              id: String(sub.scope_object_type_id),
                            }),
                          sub.scope_case_id &&
                            t("webhooks.scopeCaseShort", { id: sub.scope_case_id }),
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </div>
                    )}
                  </td>
                  <td>{clientName(sub.owner_principal)}</td>
                  <td className="text-sm">{sub.event_types.join(", ")}</td>
                  <td>
                    {statusText(sub)}
                    {sub.paused_reason && (
                      <div className="text-sm text-danger">{sub.paused_reason}</div>
                    )}
                    {sub.pending_deliveries > 0 && (
                      <div className="text-sm opacity-80">
                        {t("webhooks.pending", { count: String(sub.pending_deliveries) })}
                      </div>
                    )}
                  </td>
                  <td className="min-w-[8rem] text-sm">
                    {sub.last_delivery_status
                      ? `${t(`webhooks.delivery.${sub.last_delivery_status}`)} · ${when(sub.last_delivery_at)}`
                      : "–"}
                  </td>
                  <td>
                    <div className="flex min-w-[12rem] flex-wrap gap-2">
                      <button
                        type="button"
                        className={secondaryBtn}
                        disabled={busy}
                        onClick={() => test(sub)}
                      >
                        {t("webhooks.test")}
                      </button>
                      <button
                        type="button"
                        className={secondaryBtn}
                        aria-expanded={logFor === sub.id}
                        aria-controls="webhook-log"
                        onClick={() => setLogFor(logFor === sub.id ? null : sub.id)}
                      >
                        {t("webhooks.log")}
                      </button>
                      <button
                        type="button"
                        className={secondaryBtn}
                        disabled={busy}
                        onClick={() => setActive(sub, !sub.active)}
                      >
                        {sub.active ? t("webhooks.pause") : t("webhooks.resume")}
                      </button>
                      <button
                        type="button"
                        className={secondaryBtn}
                        disabled={busy}
                        onClick={() => rotate(sub)}
                      >
                        {t("webhooks.rotate")}
                      </button>
                      <button
                        type="button"
                        className={secondaryBtn}
                        disabled={busy}
                        onClick={() => remove(sub)}
                      >
                        {t("webhooks.delete")}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {logSub && (
        <section
          id="webhook-log"
          aria-labelledby="webhook-log-heading"
          className="flex flex-col gap-2 rounded-lg border border-border p-4"
        >
          <h3 id="webhook-log-heading" className="m-0 text-base">
            {t("webhooks.logHeading", { name: label(logSub) })}
          </h3>
          <label className="flex flex-wrap items-center gap-2 text-sm">
            {t("webhooks.logFilter")}
            <select
              className="box-border rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg"
              value={logStatus}
              onChange={(e) => setLogStatus(e.target.value)}
            >
              <option value="">{t("webhooks.logAll")}</option>
              <option value="pending">{t("webhooks.delivery.pending")}</option>
              <option value="succeeded">{t("webhooks.delivery.succeeded")}</option>
              <option value="failed">{t("webhooks.delivery.failed")}</option>
            </select>
          </label>
          {deliveries === null ? (
            <p>{t("common.loading")}</p>
          ) : deliveries.length === 0 ? (
            <p className="m-0 text-sm opacity-80">{t("webhooks.logEmpty")}</p>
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
                    <th>{t("webhooks.logCreated")}</th>
                    <th>{t("webhooks.logEvent")}</th>
                    <th>{t("webhooks.status")}</th>
                    <th>{t("webhooks.logAttempts")}</th>
                    <th>{t("webhooks.logResult")}</th>
                    <th>{t("webhooks.actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {deliveries.map((d) => (
                    <tr key={d.id}>
                      <td className="whitespace-nowrap text-sm">{when(d.created_at)}</td>
                      <td className="text-sm">
                        {d.event_type}
                        <div className="font-mono text-xs opacity-70">{d.id}</div>
                      </td>
                      <td>
                        {t(`webhooks.delivery.${d.status}`)}
                        {d.status === "pending" && d.next_attempt_at && (
                          <div className="text-sm opacity-80">
                            {t("webhooks.nextAttempt", { at: when(d.next_attempt_at) })}
                          </div>
                        )}
                      </td>
                      <td>{d.attempts}</td>
                      <td className="text-sm">
                        {d.last_status_code ? `HTTP ${d.last_status_code}` : (d.last_error ?? "–")}
                      </td>
                      <td>
                        {d.status !== "pending" && !d.is_test && (
                          <button
                            type="button"
                            className={secondaryBtn}
                            disabled={busy}
                            onClick={() => redeliver(d)}
                          >
                            {t("webhooks.redeliver")}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      <form
        className="flex flex-col gap-3 rounded-lg border border-border p-4"
        onSubmit={create}
        noValidate
        aria-labelledby="webhook-create-heading"
      >
        <h3 id="webhook-create-heading" className="m-0 text-base">
          {t("webhooks.createHeading")}
        </h3>
        <div className="form-grid">
          <label>
            {t("webhooks.owner")}
            <select
              className={fieldInput}
              value={owner}
              required
              onChange={(e) => setOwner(e.target.value)}
            >
              <option value="">{t("webhooks.ownerChoose")}</option>
              {clients.map((c) => (
                <option key={c.client_id} value={c.principal_id ?? ""}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("webhooks.url")}
            <input
              className={fieldInput}
              type="url"
              value={url}
              required
              placeholder="https://"
              onChange={(e) => setUrl(e.target.value)}
            />
          </label>
          <label>
            {t("webhooks.description")}
            <input
              className={fieldInput}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
        </div>
        <fieldset className="m-0 flex flex-col gap-2 border-0 p-0">
          <legend className="mb-1 p-0 text-sm font-semibold">{t("webhooks.events")}</legend>
          {OBJECT_TYPES.map((kind) => (
            <div key={kind} className="flex flex-wrap gap-x-4 gap-y-1">
              <span className="w-full text-sm opacity-80">{t(`webhooks.kind.${kind}`)}</span>
              {eventTypes
                .filter((e) => e.object_type === kind)
                .map((e) => (
                  <label key={e.name} className="flex items-center gap-1 text-sm">
                    <input
                      type="checkbox"
                      checked={events.includes(e.name)}
                      onChange={() => toggleEvent(e.name)}
                    />
                    {e.label}
                  </label>
                ))}
            </div>
          ))}
        </fieldset>
        <fieldset className="m-0 flex flex-col gap-1 border-0 p-0">
          <legend className="mb-1 p-0 text-sm font-semibold">{t("webhooks.scope")}</legend>
          <span className="text-sm opacity-70">{t("webhooks.scopeHint")}</span>
          <div className="form-grid">
            <label>
              {t("webhooks.scopeFolder")}
              <input
                className={fieldInput}
                value={scopeFolder}
                onChange={(e) => setScopeFolder(e.target.value)}
              />
            </label>
            <label>
              {t("webhooks.scopeObjectType")}
              <input
                className={fieldInput}
                type="number"
                min={1}
                value={scopeObjectType}
                onChange={(e) => setScopeObjectType(e.target.value)}
              />
            </label>
            <label>
              {t("webhooks.scopeCase")}
              <input
                className={fieldInput}
                value={scopeCase}
                onChange={(e) => setScopeCase(e.target.value)}
              />
            </label>
          </div>
        </fieldset>
        <div>
          <button type="submit" className={primaryBtn} disabled={busy}>
            {t("webhooks.create")}
          </button>
        </div>
      </form>
    </section>
  );
}
