"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  applyTenantIdentity,
  applyTenantTemplate,
  approveTenantDeletion,
  cancelTenantDeletion,
  createTenant,
  getTenant,
  listTenants,
  requestTenantDeletion,
  resumeTenant,
  suspendTenant,
  tenantSecretsManifest,
  type FleetOperator,
  type Tenant,
  type TenantBundle,
  type TenantComponents,
  type TenantDeleted,
} from "@/lib/api";

// The platform's tenants (P105-S46, ADR 0288 Decision 4) in the fleet view:
// each tenant is a complete OG Doc installation whose infrastructure is shared
// with the other tenants or its own. Creating one hands out its bundle with
// the generated passwords once; deleting one needs a second operator. The
// server decides everything - the view only greys out what it would refuse.

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const dangerBtn =
  "rounded-md border border-danger bg-transparent px-3 py-1.5 text-sm text-danger transition-colors hover:bg-hover-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const fieldInput =
  "box-border w-full rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";
const card = "rounded-lg border border-border p-4 mb-6";

const COMPONENTS = ["postgres", "nats", "s3", "keycloak"] as const;
const STATUS_BADGE: Record<Tenant["status"], string> = {
  active: "ok",
  suspended: "warn",
  deletion_requested: "warn",
  deleted: "neutral",
};

const ALL_SHARED: TenantComponents = {
  postgres: "shared",
  nats: "shared",
  s3: "shared",
  keycloak: "shared",
};

function when(value: string | null, locale: string): string {
  return value ? new Date(value).toLocaleString(locale) : "–";
}

function downloadUrl(text: string, type: string): string {
  return URL.createObjectURL(new Blob([text], { type }));
}

export function FleetTenants({
  operatorKey,
  operator,
}: {
  operatorKey: string;
  operator: FleetOperator;
}) {
  const { t, locale } = useI18n();
  const [tenants, setTenants] = useState<Tenant[] | null>(null);
  const [details, setDetails] = useState<Record<string, Tenant>>({});
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [bundle, setBundle] = useState<{ tenant: Tenant; bundle: TenantBundle } | null>(null);
  const [removed, setRemoved] = useState<TenantDeleted | null>(null);

  const reload = useCallback(async () => {
    try {
      const list = await listTenants(operatorKey);
      setTenants(list);
      // Usage (people against the quota) comes with the single tenant.
      const shown = await Promise.all(
        list
          .filter((tenant) => tenant.status !== "deleted")
          .map((tenant) => getTenant(tenant.id, operatorKey).catch(() => tenant))
      );
      setDetails(Object.fromEntries(shown.map((tenant) => [tenant.id, tenant])));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("fleetTenants.loadError"));
    }
  }, [operatorKey, t]);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function act(id: string, action: () => Promise<unknown>, done: string) {
    setBusy(id);
    setError(null);
    setNotice(null);
    try {
      const result = await action();
      if (result && typeof result === "object" && "removal_steps" in result) {
        setRemoved(result as TenantDeleted);
      }
      setNotice(done);
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("fleetTenants.actionError"));
    } finally {
      setBusy(null);
    }
  }

  const visible = (tenants ?? []).filter((tenant) => tenant.status !== "deleted");
  const deleted = (tenants ?? []).filter((tenant) => tenant.status === "deleted");

  return (
    <section className={card} aria-labelledby="fleet-tenants-heading">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="fleet-tenants-heading" className="m-0">
          {t("fleetTenants.heading")}
        </h2>
        {!creating && !bundle && (
          <button type="button" className={primaryBtn} onClick={() => setCreating(true)}>
            {t("fleetTenants.new")}
          </button>
        )}
      </div>
      <p className="text-sm opacity-80">{t("fleetTenants.hint")}</p>

      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="text-sm" role="status">
          {notice}
        </p>
      )}

      {creating && (
        <TenantForm
          operatorKey={operatorKey}
          onCancel={() => setCreating(false)}
          onCreated={async (created) => {
            setCreating(false);
            setBundle(created);
            await reload();
          }}
        />
      )}

      {bundle && <BundlePanel created={bundle} onDone={() => setBundle(null)} />}

      {removed && (
        <div className="mb-4 rounded-md border border-border bg-hover-bg p-3 text-sm" role="status">
          <p className="mt-0 font-semibold">
            {t("fleetTenants.removed", { name: removed.tenant.display_name })}
          </p>
          {removed.keycloak && (
            <p>
              {t("fleetTenants.removedKeycloak", {
                people: removed.keycloak.people_deleted,
                kept: removed.keycloak.people_kept,
                clients: removed.keycloak.clients,
              })}
            </p>
          )}
          <p>{t("fleetTenants.removalSteps")}</p>
          <Steps steps={removed.removal_steps} />
          <p className="opacity-80">
            {t("fleetTenants.removalKubernetes", { id: removed.tenant.id })}
          </p>
          <button type="button" className={secondaryBtn} onClick={() => setRemoved(null)}>
            {t("fleetTenants.dismiss")}
          </button>
        </div>
      )}

      {tenants === null ? (
        <p className="opacity-70">{t("common.loading")}</p>
      ) : visible.length === 0 ? (
        <p className="italic opacity-70">{t("fleetTenants.empty")}</p>
      ) : (
        <ul className="m-0 flex list-none flex-col gap-3 p-0">
          {visible.map((listed) => {
            const tenant = details[listed.id] ?? listed;
            return (
              <TenantCard
                key={tenant.id}
                tenant={tenant}
                operator={operator}
                busy={busy === tenant.id}
                disabled={busy !== null}
                locale={locale}
                onSuspend={() =>
                  act(
                    tenant.id,
                    () => suspendTenant(tenant.id, operatorKey),
                    t("fleetTenants.suspended")
                  )
                }
                onResume={() =>
                  act(
                    tenant.id,
                    () => resumeTenant(tenant.id, operatorKey),
                    t("fleetTenants.resumed")
                  )
                }
                onIdentity={() =>
                  act(
                    tenant.id,
                    () => applyTenantIdentity(tenant.id, operatorKey),
                    t("fleetTenants.identityApplied")
                  )
                }
                onTemplate={() =>
                  act(
                    tenant.id,
                    () => applyTenantTemplate(tenant.id, operatorKey),
                    t("fleetTenants.templateApplied")
                  )
                }
                onRequestDeletion={() => {
                  if (
                    window.confirm(t("fleetTenants.confirmDelete", { name: tenant.display_name }))
                  )
                    void act(
                      tenant.id,
                      () => requestTenantDeletion(tenant.id, operatorKey),
                      t("fleetTenants.deletionRequested")
                    );
                }}
                onApproveDeletion={() => {
                  if (
                    window.confirm(t("fleetTenants.confirmApprove", { name: tenant.display_name }))
                  )
                    void act(
                      tenant.id,
                      () => approveTenantDeletion(tenant.id, operatorKey),
                      t("fleetTenants.deleted")
                    );
                }}
                onCancelDeletion={() =>
                  act(
                    tenant.id,
                    () => cancelTenantDeletion(tenant.id, operatorKey),
                    t("fleetTenants.deletionCancelled")
                  )
                }
              />
            );
          })}
        </ul>
      )}

      {deleted.length > 0 && (
        <details className="mt-4 text-sm">
          <summary>{t("fleetTenants.deletedHeading", { count: deleted.length })}</summary>
          <ul className="mt-2">
            {deleted.map((tenant) => (
              <li key={tenant.id}>
                {tenant.display_name} ({tenant.id}) –{" "}
                {t("fleetTenants.deletedBy", {
                  by: tenant.deleted_by ?? "–",
                  at: when(tenant.deleted_at, locale),
                })}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

function TenantCard({
  tenant,
  operator,
  busy,
  disabled,
  locale,
  onSuspend,
  onResume,
  onIdentity,
  onTemplate,
  onRequestDeletion,
  onApproveDeletion,
  onCancelDeletion,
}: {
  tenant: Tenant;
  operator: FleetOperator;
  busy: boolean;
  disabled: boolean;
  locale: string;
  onSuspend: () => void;
  onResume: () => void;
  onIdentity: () => void;
  onTemplate: () => void;
  onRequestDeletion: () => void;
  onApproveDeletion: () => void;
  onCancelDeletion: () => void;
}) {
  const { t } = useI18n();
  const ownRequest = tenant.deletion_requested_by === operator.name;
  const usage = tenant.usage;
  const quota = tenant.quotas.users;
  const identityErrors = [
    tenant.identity_result?.directory?.error,
    ...Object.values(tenant.identity_result?.saml ?? {}).map((r) => r.error),
  ].filter(Boolean);
  return (
    <li className="rounded-md border border-border p-3" aria-label={tenant.display_name}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="m-0 break-words text-base">
          {tenant.display_name}{" "}
          <span className="text-sm font-normal opacity-70">({tenant.id})</span>
        </h3>
        <span className={`badge ${STATUS_BADGE[tenant.status]}`}>
          {t(`fleetTenants.status.${tenant.status}`)}
        </span>
      </div>
      <ul
        className="m-0 mt-2 flex list-none flex-wrap gap-1.5 p-0"
        aria-label={t("fleetTenants.components")}
      >
        {COMPONENTS.map((component) => (
          <li
            key={component}
            className="rounded-full border border-border px-2 py-[0.1rem] text-xs"
          >
            {t(`fleetTenants.component.${component}`)}:{" "}
            {t(`fleetTenants.mode.${tenant.components[component]}`)}
          </li>
        ))}
      </ul>
      <dl className="mt-3 grid grid-cols-1 gap-x-4 gap-y-1 text-sm sm:grid-cols-[auto_minmax(0,1fr)]">
        <dt className="opacity-70">{t("fleetTenants.people")}</dt>
        <dd className="m-0">
          {usage?.users == null
            ? // A dedicated Keycloak isn't the platform's to count.
              t(
                tenant.components.keycloak === "shared"
                  ? "fleetTenants.unknown"
                  : "fleetTenants.notMeasured"
              )
            : usage.users}
          {quota != null && ` / ${quota}`}
          {usage?.users_over_quota && (
            <span className="badge warn ml-2">{t("fleetTenants.overQuota")}</span>
          )}
        </dd>
        <dt className="opacity-70">{t("fleetTenants.template")}</dt>
        <dd className="m-0">
          {tenant.has_template
            ? tenant.template_applied_at
              ? t("fleetTenants.appliedAt", { at: when(tenant.template_applied_at, locale) })
              : t("fleetTenants.notApplied")
            : t("fleetTenants.noTemplate")}
        </dd>
        <dt className="opacity-70">{t("fleetTenants.identity")}</dt>
        <dd className="m-0 break-words">
          {tenant.identity_applied_at
            ? t("fleetTenants.appliedAt", { at: when(tenant.identity_applied_at, locale) })
            : t("fleetTenants.notApplied")}
          {identityErrors.length > 0 && (
            <span className="block text-danger">{identityErrors.join(" · ")}</span>
          )}
        </dd>
        {tenant.status === "suspended" && (
          <>
            <dt className="opacity-70">{t("fleetTenants.suspendedSince")}</dt>
            <dd className="m-0">
              {when(tenant.suspended_at, locale)} ({tenant.suspended_by})
            </dd>
          </>
        )}
        {tenant.status === "deletion_requested" && (
          <>
            <dt className="opacity-70">{t("fleetTenants.deletionRequestedBy")}</dt>
            <dd className="m-0">
              {tenant.deletion_requested_by} · {when(tenant.deletion_requested_at, locale)}
            </dd>
          </>
        )}
      </dl>
      <div className="mt-3 flex flex-wrap gap-2">
        {tenant.status === "deletion_requested" ? (
          <>
            <button
              type="button"
              className={dangerBtn}
              disabled={disabled || ownRequest}
              aria-describedby={ownRequest ? `own-request-${tenant.id}` : undefined}
              onClick={onApproveDeletion}
            >
              {t("fleetTenants.approveDeletion")}
            </button>
            <button
              type="button"
              className={secondaryBtn}
              disabled={disabled}
              onClick={onCancelDeletion}
            >
              {t("fleetTenants.cancelDeletion")}
            </button>
            {ownRequest && (
              <p id={`own-request-${tenant.id}`} className="m-0 w-full text-sm opacity-80">
                {t("fleetTenants.ownRequest")}
              </p>
            )}
          </>
        ) : (
          <>
            {tenant.status === "active" ? (
              <button
                type="button"
                className={secondaryBtn}
                disabled={disabled}
                onClick={onSuspend}
              >
                {t("fleetTenants.suspend")}
              </button>
            ) : (
              <button type="button" className={secondaryBtn} disabled={disabled} onClick={onResume}>
                {t("fleetTenants.resume")}
              </button>
            )}
            {tenant.components.keycloak === "shared" && (
              <button
                type="button"
                className={secondaryBtn}
                disabled={disabled}
                onClick={onIdentity}
              >
                {t("fleetTenants.applyIdentity")}
              </button>
            )}
            {tenant.has_template && (
              <button
                type="button"
                className={secondaryBtn}
                disabled={disabled}
                onClick={onTemplate}
              >
                {t("fleetTenants.applyTemplate")}
              </button>
            )}
            <button
              type="button"
              className={dangerBtn}
              disabled={disabled}
              onClick={onRequestDeletion}
            >
              {t("fleetTenants.requestDeletion")}
            </button>
          </>
        )}
        {busy && <span className="self-center text-sm opacity-70">{t("common.loading")}</span>}
      </div>
    </li>
  );
}

function TenantForm({
  operatorKey,
  onCancel,
  onCreated,
}: {
  operatorKey: string;
  onCancel: () => void;
  onCreated: (created: { tenant: Tenant; bundle: TenantBundle }) => void | Promise<void>;
}) {
  const { t } = useI18n();
  const [id, setId] = useState("");
  const [name, setName] = useState("");
  const [gateway, setGateway] = useState("");
  const [components, setComponents] = useState<TenantComponents>(ALL_SHARED);
  const [users, setUsers] = useState("");
  const [storage, setStorage] = useState("");
  const [template, setTemplate] = useState<Record<string, unknown> | null>(null);
  const [templateName, setTemplateName] = useState("");
  const [portOffset, setPortOffset] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const allShared = COMPONENTS.every((c) => components[c] === "shared");

  async function readTemplate(file: File | undefined) {
    setError(null);
    if (!file) {
      setTemplate(null);
      setTemplateName("");
      return;
    }
    try {
      setTemplate(JSON.parse(await file.text()));
      setTemplateName(file.name);
    } catch {
      setTemplate(null);
      setTemplateName("");
      setError(t("fleetTenants.form.templateInvalid"));
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const created = await createTenant(
        {
          id,
          display_name: name,
          gateway_base_url: gateway,
          components,
          quotas: {
            users: users ? Number(users) : null,
            storage_gb: storage ? Number(storage) : null,
          },
          template,
          compose_port_offset: portOffset && allShared ? Number(portOffset) : null,
        },
        operatorKey
      );
      await onCreated(created);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("fleetTenants.actionError"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="mb-4 rounded-md border border-border p-3" onSubmit={submit}>
      <h3 className="mt-0">{t("fleetTenants.form.heading")}</h3>
      <fieldset className="mb-3 grid gap-3 border-0 p-0 sm:grid-cols-2">
        <legend className="mb-2 font-semibold">{t("fleetTenants.form.basics")}</legend>
        <label className="flex flex-col gap-1 text-sm">
          {t("fleetTenants.form.id")}
          <input
            className={fieldInput}
            value={id}
            onChange={(e) => setId(e.target.value.toLowerCase())}
            pattern="[a-z][a-z0-9\-]{1,30}"
            required
            aria-describedby="tenant-id-hint"
          />
          <span id="tenant-id-hint" className="text-xs opacity-70">
            {t("fleetTenants.form.idHint")}
          </span>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          {t("fleetTenants.form.name")}
          <input
            className={fieldInput}
            value={name}
            onChange={(e) => setName(e.target.value)}
            required
          />
        </label>
        <label className="flex flex-col gap-1 text-sm sm:col-span-2">
          {t("fleetTenants.form.gateway")}
          <input
            className={fieldInput}
            type="url"
            value={gateway}
            onChange={(e) => setGateway(e.target.value)}
            required
            aria-describedby="tenant-gateway-hint"
          />
          <span id="tenant-gateway-hint" className="text-xs opacity-70">
            {t("fleetTenants.form.gatewayHint")}
          </span>
        </label>
      </fieldset>

      <fieldset className="mb-3 border-0 p-0">
        <legend className="mb-1 font-semibold">{t("fleetTenants.form.components")}</legend>
        <p className="mt-0 text-xs opacity-70">{t("fleetTenants.form.componentsHint")}</p>
        <div className="grid gap-2 sm:grid-cols-2">
          {COMPONENTS.map((component) => (
            <fieldset key={component} className="m-0 rounded-md border border-border px-3 py-2">
              <legend className="px-1 text-sm">{t(`fleetTenants.component.${component}`)}</legend>
              {(["shared", "dedicated"] as const).map((mode) => (
                <label key={mode} className="mr-4 inline-flex items-center gap-1 text-sm">
                  <input
                    type="radio"
                    name={`component-${component}`}
                    checked={components[component] === mode}
                    onChange={() => setComponents((prev) => ({ ...prev, [component]: mode }))}
                  />
                  {t(`fleetTenants.mode.${mode}`)}
                </label>
              ))}
            </fieldset>
          ))}
        </div>
      </fieldset>

      <fieldset className="mb-3 grid gap-3 border-0 p-0 sm:grid-cols-2">
        <legend className="mb-2 font-semibold">{t("fleetTenants.form.quotas")}</legend>
        <label className="flex flex-col gap-1 text-sm">
          {t("fleetTenants.form.users")}
          <input
            className={fieldInput}
            type="number"
            min={1}
            value={users}
            onChange={(e) => setUsers(e.target.value)}
          />
        </label>
        <label className="flex flex-col gap-1 text-sm">
          {t("fleetTenants.form.storage")}
          <input
            className={fieldInput}
            type="number"
            min={1}
            value={storage}
            onChange={(e) => setStorage(e.target.value)}
          />
        </label>
      </fieldset>

      <fieldset className="mb-3 grid gap-3 border-0 p-0 sm:grid-cols-2">
        <legend className="mb-2 font-semibold">{t("fleetTenants.form.more")}</legend>
        <label className="flex flex-col gap-1 text-sm">
          {t("fleetTenants.form.template")}
          <input
            className="text-sm"
            type="file"
            accept="application/json,.json"
            onChange={(e) => void readTemplate(e.target.files?.[0])}
          />
          <span className="text-xs opacity-70">
            {templateName
              ? t("fleetTenants.form.templateLoaded", { name: templateName })
              : t("fleetTenants.form.templateHint")}
          </span>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          {t("fleetTenants.form.portOffset")}
          <input
            className={fieldInput}
            type="number"
            min={100}
            max={50000}
            value={portOffset}
            disabled={!allShared}
            onChange={(e) => setPortOffset(e.target.value)}
          />
          <span className="text-xs opacity-70">
            {allShared
              ? t("fleetTenants.form.portOffsetHint")
              : t("fleetTenants.form.portOffsetShared")}
          </span>
        </label>
      </fieldset>

      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="submit" className={primaryBtn} disabled={saving}>
          {saving ? t("common.loading") : t("fleetTenants.form.create")}
        </button>
        <button type="button" className={secondaryBtn} onClick={onCancel}>
          {t("fleetTenants.form.cancel")}
        </button>
      </div>
    </form>
  );
}

function BundlePanel({
  created,
  onDone,
}: {
  created: { tenant: Tenant; bundle: TenantBundle };
  onDone: () => void;
}) {
  const { t } = useI18n();
  const { tenant, bundle } = created;
  const files = useMemo(() => {
    const result = [
      {
        name: `${tenant.id}-values.json`,
        href: downloadUrl(JSON.stringify(bundle.helm_values, null, 2) + "\n", "application/json"),
        label: t("fleetTenants.bundle.values"),
      },
      {
        name: `${tenant.id}-secrets.json`,
        href: downloadUrl(
          JSON.stringify(tenantSecretsManifest(bundle), null, 2) + "\n",
          "application/json"
        ),
        label: t("fleetTenants.bundle.secrets"),
      },
    ];
    if (bundle.compose_env) {
      result.unshift({
        name: `${tenant.id}.env`,
        href: downloadUrl(bundle.compose_env, "text/plain"),
        label: t("fleetTenants.bundle.env"),
      });
    }
    return result;
  }, [bundle, tenant.id, t]);

  useEffect(() => () => files.forEach((file) => URL.revokeObjectURL(file.href)), [files]);

  return (
    <div
      className="mb-4 rounded-md border-2 border-accent p-3"
      aria-labelledby="tenant-bundle-heading"
    >
      <h3 id="tenant-bundle-heading" className="mt-0">
        {t("fleetTenants.bundle.heading", { name: tenant.display_name })}
      </h3>
      <p className="text-sm font-semibold" role="alert">
        {t("fleetTenants.bundle.once")}
      </p>
      <ul className="m-0 mb-3 flex list-none flex-wrap gap-2 p-0">
        {files.map((file) => (
          <li key={file.name}>
            <a
              className={`${secondaryBtn} inline-block no-underline`}
              href={file.href}
              download={file.name}
            >
              {file.label} ({file.name})
            </a>
          </li>
        ))}
      </ul>
      <p className="mb-1 text-sm">{t("fleetTenants.bundle.steps")}</p>
      <Steps steps={bundle.steps} />
      <ul className="mb-3 pl-5 text-sm opacity-80">
        {tenant.components.keycloak === "shared" && (
          <li>{t("fleetTenants.bundle.keycloakDone")}</li>
        )}
        {tenant.has_template && <li>{t("fleetTenants.bundle.lastStep")}</li>}
      </ul>
      <button type="button" className={primaryBtn} onClick={onDone}>
        {t("fleetTenants.bundle.saved")}
      </button>
    </div>
  );
}

function Steps({ steps }: { steps: string[] }) {
  return (
    <ol className="mb-3 pl-5 text-sm">
      {steps.map((step) => (
        <li key={step} className="mb-1">
          <code className="break-all rounded bg-hover-bg px-1.5 py-0.5 text-xs">{step}</code>
        </li>
      ))}
    </ol>
  );
}
