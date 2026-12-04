"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import { ApiError, getTenantMode, joinUser } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// Admitting a person of another tenant (P105-S47, ADR 0288). On the
// platform's shared Keycloak realm a person may belong to several tenants;
// creating them again fails (the username is taken). Here they are taken in
// by username and email - both must match, so nobody is admitted by a
// guessed name - and keep their own password. Shown only on a tenant
// installation.
export function TenantJoinForm({
  onJoined,
  fieldInput,
  primaryBtn,
}: {
  onJoined: () => void | Promise<void>;
  fieldInput: string;
  primaryBtn: string;
}) {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [tenant, setTenant] = useState<string | null>(null);
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!accessToken) return;
    getTenantMode(accessToken)
      // Admitting needs the shared realm; a tenant with a Keycloak of its own
      // (P105-S50, `shared_realm: false`) has no one to admit from there.
      .then((mode) => setTenant(mode.shared_realm === false ? null : mode.tenant))
      .catch(() => setTenant(null));
  }, [accessToken]);

  if (!tenant) return null;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!accessToken) return;
    setBusy(true);
    setMessage(null);
    try {
      const joined = await joinUser(accessToken, { username, email });
      setMessage({ ok: true, text: t("users.join.done", { name: joined.username }) });
      setUsername("");
      setEmail("");
      await onJoined();
    } catch (err) {
      setMessage({
        ok: false,
        text: err instanceof ApiError ? err.message : t("common.actionError"),
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      aria-labelledby="tenant-join-heading"
      className="form-grid mt-4 border-t border-border pt-4"
      onSubmit={submit}
    >
      <h3 id="tenant-join-heading" className="col-span-full m-0">
        {t("users.join.heading")}
      </h3>
      <p className="col-span-full m-0 text-sm opacity-80">{t("users.join.hint")}</p>
      <label>
        {t("users.username")}
        <input
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          required
          className={fieldInput}
        />
      </label>
      <label>
        {t("users.email")}
        <input
          type="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          required
          className={fieldInput}
        />
      </label>
      <button type="submit" className={primaryBtn} disabled={busy}>
        {busy ? t("common.loading") : t("users.join.submit")}
      </button>
      {message && (
        <p
          className={`col-span-full m-0 text-sm ${message.ok ? "" : "text-danger"}`}
          role={message.ok ? "status" : "alert"}
        >
          {message.text}
        </p>
      )}
    </form>
  );
}
