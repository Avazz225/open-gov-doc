"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  createIntegrationClient,
  deleteIntegrationClient,
  listIntegrationClients,
  odataUrl,
  rotateIntegrationClientSecret,
  updateIntegrationClient,
  type IntegrationClient,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// Fachverfahren-Anbindungen (P105-S28, ADR 0287 Decision 1): machine clients
// for Fachverfahren. Created as Keycloak clients with a service account; the
// secret is shown once, in a panel that stays until the admin confirms they
// took it. Rights are role assignments on the client's principal, made on the
// user management page.

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg hover:opacity-90 disabled:opacity-50 whitespace-nowrap";
const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg hover:bg-accent-bg disabled:opacity-50 whitespace-nowrap";
const fieldInput =
  "box-border w-full min-w-0 rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg";

interface Shown {
  name: string;
  clientId: string;
  secret: string;
  tokenEndpoint: string;
}

export function IntegrationClients() {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [clients, setClients] = useState<IntegrationClient[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [rateLimit, setRateLimit] = useState("1200");
  const [certificate, setCertificate] = useState("");
  const [shown, setShown] = useState<Shown | null>(null);
  const [copied, setCopied] = useState(false);
  const secretPanel = useRef<HTMLElement>(null);

  const fail = useCallback(
    (err: unknown) => setError(err instanceof ApiError ? err.message : t("common.loadError")),
    [t]
  );

  const load = useCallback(async () => {
    if (!accessToken) return;
    try {
      setClients(await listIntegrationClients(accessToken));
    } catch (err) {
      fail(err);
      setClients([]);
    }
  }, [accessToken, fail]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (shown) secretPanel.current?.focus();
  }, [shown]);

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

  function create(event: FormEvent) {
    event.preventDefault();
    if (!accessToken) return;
    if (!name.trim()) {
      setError(t("integrationClients.nameRequired"));
      return;
    }
    void run(async () => {
      const result = await createIntegrationClient(accessToken, {
        name: name.trim(),
        description: description.trim(),
        rate_limit: Number(rateLimit) || 1200,
        certificate: certificate.trim() || null,
      });
      setNotice(t("integrationClients.created", { name: result.client.name }));
      if (result.client_secret) {
        setCopied(false);
        setShown({
          name: result.client.name,
          clientId: result.client.client_id,
          secret: result.client_secret,
          tokenEndpoint: result.token_endpoint,
        });
      }
      setName("");
      setDescription("");
      setCertificate("");
    });
  }

  function rotate(client: IntegrationClient) {
    if (!accessToken) return;
    if (!window.confirm(t("integrationClients.confirmRotate", { name: client.name }))) return;
    void run(async () => {
      const result = await rotateIntegrationClientSecret(accessToken, client.client_id);
      setCopied(false);
      setShown({
        name: client.name,
        clientId: client.client_id,
        secret: result.client_secret,
        tokenEndpoint: result.token_endpoint,
      });
    });
  }

  function toggle(client: IntegrationClient) {
    if (!accessToken) return;
    void run(async () => {
      await updateIntegrationClient(accessToken, client.client_id, { enabled: !client.enabled });
      setNotice(t("integrationClients.updated", { name: client.name }));
    });
  }

  function remove(client: IntegrationClient) {
    if (!accessToken) return;
    if (!window.confirm(t("integrationClients.confirmDelete", { name: client.name }))) return;
    void run(async () => {
      await deleteIntegrationClient(accessToken, client.client_id);
      setNotice(t("integrationClients.deleted", { name: client.name }));
    });
  }

  async function copySecret() {
    if (!shown) return;
    try {
      await navigator.clipboard.writeText(shown.secret);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  const when = (value: string | null) =>
    value ? new Date(value).toLocaleString() : t("integrationClients.never");

  return (
    <div className="flex flex-col gap-4">
      <p className="m-0 text-sm opacity-80">{t("integrationClients.intro")}</p>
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
          aria-labelledby="integration-secret-heading"
          className="flex flex-col gap-2 rounded-lg border-2 border-accent p-4"
        >
          <h2 id="integration-secret-heading" className="m-0 text-base">
            {t("integrationClients.secretHeading", { name: shown.name })}
          </h2>
          <p className="m-0 text-sm">{t("integrationClients.secretWarning")}</p>
          <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
            <dt>{t("integrationClients.clientId")}</dt>
            <dd className="m-0 break-all font-mono">{shown.clientId}</dd>
            <dt>{t("integrationClients.secretLabel")}</dt>
            <dd className="m-0 break-all font-mono">{shown.secret}</dd>
          </dl>
          <p className="m-0 break-words text-sm opacity-80">
            {t("integrationClients.tokenHint", { endpoint: shown.tokenEndpoint })}
          </p>
          <p className="m-0 break-words text-sm opacity-80">
            {t("integrationClients.odataHint", { url: odataUrl() })}
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" className={secondaryBtn} onClick={() => void copySecret()}>
              {t("integrationClients.copy")}
            </button>
            <span className="text-sm" role="status">
              {copied ? t("integrationClients.copied") : ""}
            </span>
            <button type="button" className={primaryBtn} onClick={() => setShown(null)}>
              {t("integrationClients.secretDone")}
            </button>
          </div>
        </section>
      )}

      <section aria-labelledby="integration-list-heading" className="flex flex-col gap-2">
        <h2 id="integration-list-heading" className="m-0 text-base">
          {t("integrationClients.listHeading")}
        </h2>
        {clients === null ? (
          <p>{t("common.loading")}</p>
        ) : clients.length === 0 ? (
          <p className="m-0 text-sm opacity-80">{t("integrationClients.empty")}</p>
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
                  <th>{t("integrationClients.name")}</th>
                  <th>{t("integrationClients.clientId")}</th>
                  <th>{t("integrationClients.status")}</th>
                  <th>{t("integrationClients.authMethod")}</th>
                  <th>{t("integrationClients.rateLimit")}</th>
                  <th>{t("integrationClients.lastUsed")}</th>
                  <th>{t("integrationClients.actions")}</th>
                </tr>
              </thead>
              <tbody>
                {clients.map((client) => (
                  <tr key={client.client_id}>
                    <td>
                      <strong>{client.name}</strong>
                      {client.description && (
                        <div className="text-sm opacity-80">{client.description}</div>
                      )}
                      {client.principal_id && (
                        <div className="text-sm opacity-80">
                          {t("integrationClients.rolesHint", { principal: client.principal_id })}{" "}
                          <Link href="/users/">{t("integrationClients.rolesLink")}</Link>
                        </div>
                      )}
                    </td>
                    <td className="font-mono">{client.client_id}</td>
                    <td>
                      {client.enabled
                        ? t("integrationClients.enabled")
                        : t("integrationClients.disabled")}
                    </td>
                    <td>
                      {client.auth_method === "private_key_jwt"
                        ? t("integrationClients.authCertificate")
                        : t("integrationClients.authSecret")}
                    </td>
                    <td>{client.rate_limit}</td>
                    <td className="whitespace-nowrap">{when(client.last_used_at)}</td>
                    <td>
                      <div className="flex flex-wrap gap-2">
                        {client.auth_method === "client_secret" && (
                          <button
                            type="button"
                            className={secondaryBtn}
                            disabled={busy}
                            onClick={() => rotate(client)}
                          >
                            {t("integrationClients.rotate")}
                          </button>
                        )}
                        <button
                          type="button"
                          className={secondaryBtn}
                          disabled={busy}
                          onClick={() => toggle(client)}
                        >
                          {client.enabled
                            ? t("integrationClients.disable")
                            : t("integrationClients.enable")}
                        </button>
                        <button
                          type="button"
                          className={secondaryBtn}
                          disabled={busy}
                          onClick={() => remove(client)}
                        >
                          {t("integrationClients.delete")}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <form
        className="flex flex-col gap-3 rounded-lg border border-border p-4"
        onSubmit={create}
        noValidate
        aria-labelledby="integration-create-heading"
      >
        <h2 id="integration-create-heading" className="m-0 text-base">
          {t("integrationClients.createHeading")}
        </h2>
        <div className="form-grid">
          <label>
            {t("integrationClients.name")}
            <input
              className={fieldInput}
              value={name}
              required
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label>
            {t("integrationClients.description")}
            <input
              className={fieldInput}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
          <label>
            {t("integrationClients.rateLimit")}
            <input
              className={fieldInput}
              type="number"
              min={10}
              max={100000}
              value={rateLimit}
              onChange={(e) => setRateLimit(e.target.value)}
            />
          </label>
        </div>
        <label className="flex flex-col gap-1 text-sm">
          {t("integrationClients.certificateLabel")}
          <textarea
            className={`${fieldInput} font-mono`}
            rows={4}
            value={certificate}
            aria-describedby="integration-certificate-hint"
            onChange={(e) => setCertificate(e.target.value)}
          />
          <span id="integration-certificate-hint" className="opacity-70">
            {t("integrationClients.certificateHint")}
          </span>
        </label>
        <div>
          <button type="submit" className={primaryBtn} disabled={busy}>
            {t("integrationClients.create")}
          </button>
        </div>
      </form>
    </div>
  );
}
