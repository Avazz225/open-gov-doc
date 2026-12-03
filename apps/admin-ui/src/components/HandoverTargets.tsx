"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  createHandoverTarget,
  deleteHandoverTarget,
  listAllHandovers,
  listHandoverTargets,
  retryHandoverTransfer,
  rotateHandoverTargetSecret,
  updateHandoverTarget,
  type HandoverTarget,
  type HandoverTransfer,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// „An Fachverfahren übergeben“ (P105-S35, ADR 0287 Decision 6), below the
// webhooks: the targets users may hand documents over to - an HTTP(S)
// endpoint (signed like webhooks, secret shown once) or an exchange folder -
// optionally limited to object types, folders and roles; and the transfers
// made, with a retry for failed ones.

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg hover:opacity-90 disabled:opacity-50 whitespace-nowrap";
const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg hover:bg-accent-bg disabled:opacity-50 whitespace-nowrap";
const fieldInput =
  "box-border w-full min-w-0 rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg";

const list = (text: string) =>
  text
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean);

export function HandoverTargets() {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [targets, setTargets] = useState<HandoverTarget[] | null>(null);
  const [transfers, setTransfers] = useState<HandoverTransfer[]>([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [secret, setSecret] = useState<{ name: string; secret: string } | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [transport, setTransport] = useState<"http" | "folder" | "xdomea">("http");
  const [address, setAddress] = useState("");
  const [objectTypes, setObjectTypes] = useState("");
  const [folders, setFolders] = useState("");
  const [roles, setRoles] = useState("");
  const secretPanel = useRef<HTMLElement>(null);

  const fail = useCallback(
    (err: unknown) => setError(err instanceof ApiError ? err.message : t("common.loadError")),
    [t]
  );

  const load = useCallback(async () => {
    if (!accessToken) return;
    try {
      const [loadedTargets, loadedTransfers] = await Promise.all([
        listHandoverTargets(accessToken),
        listAllHandovers(accessToken, statusFilter || undefined),
      ]);
      setTargets(loadedTargets);
      setTransfers(loadedTransfers.items);
    } catch (err) {
      fail(err);
      setTargets([]);
    }
  }, [accessToken, statusFilter, fail]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (secret) secretPanel.current?.focus();
  }, [secret]);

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
    if (name.trim().length < 2) return setError(t("handover.nameRequired"));
    if (!address.trim()) {
      return setError(t(transport === "http" ? "handover.urlRequired" : "handover.pathRequired"));
    }
    const typeIds = list(objectTypes).map(Number);
    if (typeIds.some((id) => !Number.isInteger(id))) return setError(t("handover.typeIdsInvalid"));
    void run(async () => {
      const created = await createHandoverTarget(accessToken, {
        name: name.trim(),
        description: description.trim(),
        transport,
        url: transport === "http" ? address.trim() : null,
        exchange_path: transport !== "http" ? address.trim() : null,
        allowed_object_type_ids: typeIds,
        allowed_folder_ids: list(folders),
        allowed_roles: list(roles),
      });
      setNotice(t("handover.created", { name: created.name }));
      if (created.secret) setSecret({ name: created.name, secret: created.secret });
      setName("");
      setDescription("");
      setAddress("");
      setObjectTypes("");
      setFolders("");
      setRoles("");
    });
  }

  const restriction = (target: HandoverTarget) =>
    [
      target.allowed_object_type_ids.length > 0 &&
        t("handover.limitTypes", { list: target.allowed_object_type_ids.join(", ") }),
      target.allowed_folder_ids.length > 0 &&
        t("handover.limitFolders", { list: target.allowed_folder_ids.join(", ") }),
      target.allowed_roles.length > 0 &&
        t("handover.limitRoles", { list: target.allowed_roles.join(", ") }),
    ]
      .filter(Boolean)
      .join(" · ") || t("handover.noLimit");

  return (
    <section aria-labelledby="handover-heading" className="flex flex-col gap-4">
      <h2 id="handover-heading" className="m-0 text-lg">
        {t("handover.heading")}
      </h2>
      <p className="m-0 text-sm opacity-80">{t("handover.intro")}</p>
      {error && (
        <p className="m-0 text-danger" role="alert">
          {error}
        </p>
      )}
      <p className="m-0 text-sm" role="status">
        {notice}
      </p>

      {secret && (
        <section
          ref={secretPanel}
          tabIndex={-1}
          aria-labelledby="handover-secret-heading"
          className="flex flex-col gap-2 rounded-lg border-2 border-accent p-4"
        >
          <h3 id="handover-secret-heading" className="m-0 text-base">
            {t("handover.secretHeading", { name: secret.name })}
          </h3>
          <p className="m-0 text-sm">{t("handover.secretWarning")}</p>
          <p className="m-0 break-all font-mono text-sm">{secret.secret}</p>
          <div>
            <button type="button" className={primaryBtn} onClick={() => setSecret(null)}>
              {t("handover.secretDone")}
            </button>
          </div>
        </section>
      )}

      {targets === null ? (
        <p>{t("common.loading")}</p>
      ) : targets.length === 0 ? (
        <p className="m-0 text-sm opacity-80">{t("handover.empty")}</p>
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
                <th>{t("handover.name")}</th>
                <th>{t("handover.transport")}</th>
                <th>{t("handover.limits")}</th>
                <th>{t("handover.state")}</th>
                <th>{t("handover.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {targets.map((target) => (
                <tr key={target.id}>
                  <td>
                    <strong>{target.name}</strong>
                    {target.description && (
                      <div className="text-sm opacity-80">{target.description}</div>
                    )}
                  </td>
                  <td className="min-w-[10rem] text-sm">
                    {t(`handover.transport_${target.transport}`)}
                    <div className="font-mono [overflow-wrap:anywhere]">
                      {target.url ?? target.exchange_path}
                    </div>
                  </td>
                  <td className="min-w-[8rem] text-sm">{restriction(target)}</td>
                  <td>{target.active ? t("handover.active") : t("handover.inactive")}</td>
                  <td>
                    <div className="flex min-w-[12rem] flex-wrap gap-2">
                      <button
                        type="button"
                        className={secondaryBtn}
                        disabled={busy}
                        onClick={() =>
                          void run(async () => {
                            await updateHandoverTarget(accessToken!, target.id, {
                              active: !target.active,
                            });
                          })
                        }
                      >
                        {target.active ? t("handover.deactivate") : t("handover.activate")}
                      </button>
                      {target.transport === "http" && (
                        <button
                          type="button"
                          className={secondaryBtn}
                          disabled={busy}
                          onClick={() => {
                            if (!window.confirm(t("handover.confirmRotate", { name: target.name })))
                              return;
                            void run(async () => {
                              const rotated = await rotateHandoverTargetSecret(
                                accessToken!,
                                target.id
                              );
                              setSecret({ name: target.name, secret: rotated.secret });
                            });
                          }}
                        >
                          {t("handover.rotate")}
                        </button>
                      )}
                      <button
                        type="button"
                        className={secondaryBtn}
                        disabled={busy}
                        onClick={() => {
                          if (!window.confirm(t("handover.confirmDelete", { name: target.name })))
                            return;
                          void run(async () => {
                            await deleteHandoverTarget(accessToken!, target.id);
                            setNotice(t("handover.deleted", { name: target.name }));
                          });
                        }}
                      >
                        {t("handover.delete")}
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
        aria-labelledby="handover-create-heading"
      >
        <h3 id="handover-create-heading" className="m-0 text-base">
          {t("handover.createHeading")}
        </h3>
        <div className="form-grid">
          <label>
            {t("handover.name")}
            <input className={fieldInput} value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label>
            {t("handover.description")}
            <input
              className={fieldInput}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
          <label>
            {t("handover.transport")}
            <select
              className={fieldInput}
              value={transport}
              onChange={(e) => setTransport(e.target.value as "http" | "folder" | "xdomea")}
            >
              <option value="http">{t("handover.transport_http")}</option>
              <option value="folder">{t("handover.transport_folder")}</option>
              <option value="xdomea">{t("handover.transport_xdomea")}</option>
            </select>
          </label>
          <label>
            {transport === "http" ? t("handover.url") : t("handover.path")}
            <input
              className={fieldInput}
              value={address}
              placeholder={transport === "http" ? "https://" : "bauamt/eingang"}
              onChange={(e) => setAddress(e.target.value)}
            />
          </label>
        </div>
        <fieldset className="m-0 flex flex-col gap-1 border-0 p-0">
          <legend className="mb-1 p-0 text-sm font-semibold">{t("handover.limits")}</legend>
          <span className="text-sm opacity-70">{t("handover.limitsHint")}</span>
          <div className="form-grid">
            <label>
              {t("handover.typeIds")}
              <input
                className={fieldInput}
                value={objectTypes}
                onChange={(e) => setObjectTypes(e.target.value)}
              />
            </label>
            <label>
              {t("handover.folderIds")}
              <input
                className={fieldInput}
                value={folders}
                onChange={(e) => setFolders(e.target.value)}
              />
            </label>
            <label>
              {t("handover.roles")}
              <input
                className={fieldInput}
                value={roles}
                onChange={(e) => setRoles(e.target.value)}
              />
            </label>
          </div>
        </fieldset>
        <div>
          <button type="submit" className={primaryBtn} disabled={busy}>
            {t("handover.create")}
          </button>
        </div>
      </form>

      <section aria-labelledby="handover-transfers-heading" className="flex flex-col gap-2">
        <h3 id="handover-transfers-heading" className="m-0 text-base">
          {t("handover.transfersHeading")}
        </h3>
        <label className="flex flex-wrap items-center gap-2 text-sm">
          {t("handover.filter")}
          <select
            className="box-border rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="">{t("handover.all")}</option>
            {(["pending", "sent", "acknowledged", "failed"] as const).map((s) => (
              <option key={s} value={s}>
                {t(`handover.status_${s}`)}
              </option>
            ))}
          </select>
        </label>
        {transfers.length === 0 ? (
          <p className="m-0 text-sm opacity-80">{t("handover.noTransfers")}</p>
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
                  <th>{t("handover.when")}</th>
                  <th>{t("handover.target")}</th>
                  <th>{t("handover.what")}</th>
                  <th>{t("handover.by")}</th>
                  <th>{t("handover.state")}</th>
                  <th>{t("handover.actions")}</th>
                </tr>
              </thead>
              <tbody>
                {transfers.map((transfer) => (
                  <tr key={transfer.id}>
                    <td className="whitespace-nowrap text-sm">
                      {new Date(transfer.created_at).toLocaleString()}
                    </td>
                    <td>{transfer.target_name}</td>
                    <td className="min-w-[10rem] text-sm">
                      {t(`handover.kind_${transfer.context_kind}`)}: {transfer.context_name}
                      <div className="opacity-80">
                        {t("handover.documentCount", { count: String(transfer.documents.length) })}
                      </div>
                    </td>
                    <td className="font-mono text-xs [overflow-wrap:anywhere]">
                      {transfer.requested_by}
                    </td>
                    <td className="min-w-[8rem] text-sm">
                      {t(`handover.status_${transfer.status}`)}
                      {transfer.acknowledgement && <div>{transfer.acknowledgement}</div>}
                      {transfer.error && <div className="text-danger">{transfer.error}</div>}
                    </td>
                    <td>
                      {transfer.status === "failed" && (
                        <button
                          type="button"
                          className={secondaryBtn}
                          disabled={busy}
                          onClick={() =>
                            void run(async () => {
                              await retryHandoverTransfer(accessToken!, transfer.id);
                              setNotice(t("handover.retried"));
                            })
                          }
                        >
                          {t("handover.retry")}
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
    </section>
  );
}
