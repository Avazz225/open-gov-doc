"use client";

import { useEffect, useState } from "react";
import { ExternalLink, FolderOpen, Briefcase } from "lucide-react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  getMyGuestShares,
  getMyReceivedShares,
  type GuestShare,
  type ReceivedShare,
} from "@/lib/api";

// Shares across tenants in user-ui (P105-S49, ADR 0288 Decision 5), one pane
// for both directions:
// - a guest of another tenant sees here what this tenant shares with them -
//   their way in, since they see no root folder here;
// - a person of this tenant sees what other tenants share with them or one
//   of their groups („Geteilt aus Mandant …"), linking into the sharing
//   tenant's user interface, where they sign in with the same account.
export function CrossTenantPane({
  token,
  guest,
  onOpenFolder,
  onOpenCase,
}: {
  token: string;
  guest: boolean;
  onOpenFolder: (folderId: string) => void;
  onOpenCase: (caseId: string) => void;
}) {
  const { t, locale } = useI18n();
  const [guestShares, setGuestShares] = useState<GuestShare[]>([]);
  const [received, setReceived] = useState<ReceivedShare[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    setIsLoading(true);
    const load = guest
      ? getMyGuestShares(token).then((list) => !cancelled && setGuestShares(list))
      : getMyReceivedShares(token).then((list) => !cancelled && setReceived(list));
    load
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.message : t("crossTenant.paneLoadError"));
        }
      })
      .finally(() => !cancelled && setIsLoading(false));
    return () => {
      cancelled = true;
    };
  }, [token, guest, t]);

  const roleLabel = (role: string) =>
    role === "Bearbeiten" ? t("crossTenant.roleEdit") : t("crossTenant.roleRead");
  const date = (iso: string) => new Date(iso).toLocaleDateString(locale);
  const fallbackName = (type: string) =>
    type === "case" ? t("crossTenant.unnamedCase") : t("crossTenant.unnamedFolder");

  return (
    <section className="flex flex-col gap-3 p-4" aria-labelledby="cross-tenant-heading">
      <h2 id="cross-tenant-heading" className="m-0 text-lg">
        {guest ? t("crossTenant.guestHeading") : t("crossTenant.receivedHeading")}
      </h2>
      <p className="m-0 max-w-prose text-sm opacity-80">
        {guest ? t("crossTenant.guestIntro") : t("crossTenant.receivedIntro")}
      </p>
      {error && (
        <p role="alert" className="text-danger">
          {error}
        </p>
      )}
      {isLoading ? (
        <p>{t("common.loading")}</p>
      ) : guest ? (
        guestShares.length === 0 ? (
          <p className="italic opacity-70">{t("crossTenant.guestEmpty")}</p>
        ) : (
          <ul className="entry-list">
            {guestShares.map((share) => {
              const Icon = share.resource_type === "case" ? Briefcase : FolderOpen;
              return (
                <li className="entry-row flex-wrap" key={share.id}>
                  <button
                    type="button"
                    className="flex min-h-10 min-w-0 flex-1 items-center gap-2 border-0 bg-transparent p-0 text-left text-fg cursor-pointer"
                    onClick={() =>
                      share.resource_type === "case"
                        ? onOpenCase(share.resource_id)
                        : onOpenFolder(share.resource_id)
                    }
                  >
                    <Icon size={18} strokeWidth={1.75} aria-hidden="true" className="flex-none" />
                    <span className="min-w-0">
                      <span className="block break-words font-medium">
                        {share.label || fallbackName(share.resource_type)}
                      </span>
                      <span className="block text-xs opacity-75">
                        {roleLabel(share.role)}
                        {share.guest_group
                          ? ` · ${t("crossTenant.viaGroup", { group: share.guest_group.split("/").pop() ?? "" })}`
                          : ""}
                        {` · ${t("crossTenant.since", { date: date(share.created_at) })}`}
                      </span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )
      ) : received.length === 0 ? (
        <p className="italic opacity-70">{t("crossTenant.receivedEmpty")}</p>
      ) : (
        <ul className="entry-list">
          {received.map((share) => (
            <li className="entry-row flex-wrap" key={share.id}>
              <span className="min-w-0 flex-1">
                <span className="block break-words font-medium">
                  {share.label || fallbackName(share.resource_type)}
                </span>
                <span className="block text-xs opacity-75">
                  {t("crossTenant.sharedFrom", { tenant: share.from_tenant_name })}
                  {` · ${roleLabel(share.role)}`}
                  {share.via_group
                    ? ` · ${t("crossTenant.viaGroup", { group: share.via_group.split("/").pop() ?? "" })}`
                    : ""}
                  {` · ${t("crossTenant.since", { date: date(share.shared_at) })}`}
                </span>
              </span>
              {share.url ? (
                <a
                  href={share.url}
                  className="flex min-h-10 items-center gap-1.5 rounded-md px-2 text-sm hover:bg-hover-bg"
                >
                  <ExternalLink size={16} strokeWidth={1.75} aria-hidden="true" />
                  {t("crossTenant.openIn", { tenant: share.from_tenant_name })}
                </a>
              ) : (
                <span className="text-sm opacity-70">{t("crossTenant.noAddress")}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
