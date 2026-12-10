"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { useI18n } from "@/i18n";
import { useAuth } from "@/lib/auth-context";
import { notFullyLicensed, useLicenseHints, type LicenseHints } from "@/lib/license-hints";
import { componentName } from "./LicenseUpgradeHints";

export interface NavItem {
  href: string;
  labelKey: string;
  // Domain-separated admin roles (4.6, P6-S5): if the capability is
  // missing, the entry is hidden - defense in depth is additionally
  // provided by `RequireCapability` on the target page itself, in case the
  // URL is accessed directly. An array (Phase 52 Session 1) means "ANY of
  // these", matching `RequireCapability`'s own array form.
  requiresCapability?: string | string[];
}

export interface NavGroup {
  id: string;
  labelKey: string;
  items: NavItem[];
}

// Exported (P69-S2, ADR 0201) so `DashboardWidgets.tsx` can reuse the exact
// same group/item/capability data for the home page's role-dependent
// widget grid, instead of maintaining a second, parallel list that could
// drift out of sync with the sidebar.
export const GROUPS: NavGroup[] = [
  {
    id: "management",
    labelKey: "nav.groupManagement",
    items: [
      { href: "/users/", labelKey: "nav.users", requiresCapability: "admin.user_management" },
      // P105-S28 (ADR 0287): machine clients for Fachverfahren.
      {
        href: "/integration-clients/",
        labelKey: "nav.integrationClients",
        requiresCapability: "admin.user_management",
      },
      {
        href: "/object-types/",
        labelKey: "nav.objectTypes",
        requiresCapability: "admin.object_config",
      },
      // P108-S2 (ADR 0292): catalogues for `choice` attributes.
      {
        href: "/value-lists/",
        labelKey: "nav.valueLists",
        requiresCapability: "admin.object_config",
      },
      // P109-S5 (ADR 0293): the installation's Aktenplan.
      {
        href: "/aktenplan/",
        labelKey: "nav.aktenplan",
        requiresCapability: "admin.aktenplan",
      },
      // P91-S3 (ADR 0255): structure mode, root lists, report, templates.
      {
        href: "/structure/",
        labelKey: "nav.structure",
        requiresCapability: "admin.object_config",
      },
      // P105-S61 (ADR 0289 Decision 7): mass re-assignment after an organisational change.
      {
        href: "/reorganisation/",
        labelKey: "nav.reorganisation",
        requiresCapability: "admin.reorganisation",
      },
      // P102-S6 (ADR 0277): form-letter templates.
      {
        href: "/form-letters/",
        labelKey: "nav.formLetters",
        requiresCapability: "form_letter.manage",
      },
      {
        href: "/kennzeichen-settings/",
        labelKey: "nav.kennzeichenSettings",
        requiresCapability: "admin.object_config",
      },
      {
        href: "/config-packages/",
        labelKey: "nav.configPackages",
        requiresCapability: "admin.object_config",
      },
      {
        href: "/config-compare/",
        labelKey: "nav.configCompare",
        requiresCapability: "admin.object_config",
      },
      {
        href: "/registry/",
        labelKey: "nav.registry",
        // P106-S3 (ADR 0290): instance addresses and replicas are operations data.
        requiresCapability: "admin.monitoring",
      },
      // P88-S2: readable for every admin, editable with admin.monitoring.
      { href: "/sensors/", labelKey: "nav.sensors" },
      {
        href: "/teamspaces/",
        labelKey: "nav.teamspacesAdmin",
        requiresCapability: "admin.teamspace_management",
      },
    ],
  },
  {
    id: "installations",
    labelKey: "nav.groupInstallations",
    items: [
      { href: "/installations/", labelKey: "nav.installations" },
      { href: "/fleet-management/", labelKey: "nav.fleetManagement" },
    ],
  },
  {
    id: "processing",
    labelKey: "nav.groupProcessing",
    items: [
      { href: "/ocr-settings/", labelKey: "nav.ocrSettings" },
      {
        href: "/upload-settings/",
        labelKey: "nav.uploadSettings",
        requiresCapability: "admin.document_config",
      },
      {
        href: "/export-settings/",
        labelKey: "nav.exportSettings",
        requiresCapability: "admin.document_config",
      },
      { href: "/processing-failures/", labelKey: "nav.processingFailures" },
      // P93-S2 (ADR 0249): skip / send back / migrate running instances.
      {
        href: "/workflow-instances/",
        labelKey: "nav.workflowInstances",
        requiresCapability: "workflow.instance_modify",
      },
      // P88-S4b (ADR 0244): mail-connector's mailboxes, formerly an env list.
      { href: "/mailboxes/", labelKey: "nav.mailboxes", requiresCapability: "admin.mail_config" },
      // P104-S2 (ADR 0279): the TR-ESOR middleware connection and submissions.
      {
        href: "/preservation/",
        labelKey: "nav.preservation",
        requiresCapability: "admin.preservation",
      },
      {
        href: "/signature-config/",
        labelKey: "nav.signatureConfig",
        requiresCapability: "admin.signature_config",
      },
    ],
  },
  {
    id: "storage",
    labelKey: "nav.groupStorage",
    items: [
      {
        href: "/storage-guard/",
        labelKey: "nav.storageGuard",
        requiresCapability: "admin.storage",
      },
      // P102-S7 (ADR 0278): quotas per filing area.
      {
        href: "/storage-quotas/",
        labelKey: "nav.storageQuotas",
        requiresCapability: "admin.storage",
      },
      {
        href: "/storage-operational-config/",
        labelKey: "nav.storageOperationalConfig",
        requiresCapability: "admin.storage",
      },
    ],
  },
  {
    id: "compliance",
    labelKey: "nav.groupCompliance",
    items: [
      {
        href: "/retention-settings/",
        labelKey: "nav.retentionSettings",
        requiresCapability: "admin.retention",
      },
      // P105-S25 (ADR 0286): the operator's part of the accessibility statement.
      {
        href: "/accessibility-settings/",
        labelKey: "nav.accessibilitySettings",
        requiresCapability: "admin.object_config",
      },
      {
        href: "/deletion-register/",
        labelKey: "nav.deletionRegister",
        // P106-S3 (ADR 0290): the registers need deletion or retention admin.
        requiresCapability: ["admin.deletion", "admin.retention"],
      },
      {
        href: "/archival-transfers/",
        labelKey: "nav.archivalTransfers",
        requiresCapability: "archival.read",
      },
      // P105-S15 (ADR 0285): xdomea Aussonderung to the competent archive.
      {
        href: "/aussonderung/",
        labelKey: "nav.aussonderung",
        requiresCapability: "admin.deletion",
      },
    ],
  },
  {
    id: "security",
    labelKey: "nav.groupSecurity",
    items: [
      { href: "/superuser/", labelKey: "nav.superuser", requiresCapability: "breakglass.approve" },
      // P100-S1 (ADR 0271): software components per service, CycloneDX export.
      { href: "/components/", labelKey: "nav.components", requiresCapability: "admin.monitoring" },
      // P101-S3b (ADR 0274): the audit trail's archive, verification, restore, retention.
      { href: "/audit-archive/", labelKey: "nav.auditArchive", requiresCapability: "audit.read" },
      // P100-S2/S3 (ADR 0272): known vulnerabilities - scan, offline database, single id.
      {
        href: "/vulnerabilities/",
        labelKey: "nav.vulnerabilities",
        requiresCapability: "admin.monitoring",
      },
      {
        href: "/forensic-trace/",
        labelKey: "nav.forensicTrace",
        requiresCapability: "reporting.forensic_trace",
      },
      {
        href: "/audit-trace-settings/",
        labelKey: "nav.auditTraceSettings",
        requiresCapability: "admin.document_config",
      },
      {
        href: "/share-link-settings/",
        labelKey: "nav.shareLinkSettings",
        requiresCapability: "admin.document_config",
      },
      {
        href: "/delegations/",
        labelKey: "nav.delegations",
        requiresCapability: "admin.user_management",
      },
      // P109-S3 (ADR 0293): who may give the Schlusszeichnung and the Billigung.
      {
        href: "/signing-authority/",
        labelKey: "nav.signingAuthority",
        requiresCapability: "admin.signing_authority",
      },
      {
        href: "/approval-settings/",
        labelKey: "nav.approvalSettings",
        requiresCapability: "admin.user_management",
      },
      {
        href: "/directory/",
        labelKey: "nav.directory",
        requiresCapability: "admin.user_management",
      },
      {
        href: "/saml-idps/",
        labelKey: "nav.saml",
        requiresCapability: "admin.user_management",
      },
      {
        href: "/ad-group-mappings/",
        labelKey: "nav.adGroupMappings",
        requiresCapability: "admin.user_management",
      },
      {
        href: "/user-tracking/",
        labelKey: "nav.userTracking",
        requiresCapability: ["admin.user_tracking", "admin.user_tracking_view"],
      },
      {
        href: "/email-templates/",
        labelKey: "nav.emailTemplates",
        requiresCapability: "admin.notification_config",
      },
    ],
  },
  {
    id: "reports",
    labelKey: "nav.groupReports",
    items: [{ href: "/reports/", labelKey: "nav.reports", requiresCapability: "reporting.read" }],
  },
  {
    id: "diagnostics",
    labelKey: "nav.groupDiagnostics",
    items: [
      {
        href: "/query-console/",
        labelKey: "nav.queryConsole",
        requiresCapability: "admin.query_console",
      },
    ],
  },
  {
    id: "license",
    labelKey: "nav.groupLicense",
    items: [{ href: "/license/", labelKey: "nav.license", requiresCapability: "admin.license" }],
  },
];

// Shared filter (P69-S2, ADR 0201) - same "ANY of these" capability check
// used by both `AdminSidebar` below and `DashboardWidgets.tsx`.
export function visibleItems(items: NavItem[], permissions: string[]): NavItem[] {
  return items.filter((item) => {
    if (!item.requiresCapability) return true;
    const required = Array.isArray(item.requiresCapability)
      ? item.requiresCapability
      : [item.requiresCapability];
    return required.some((c) => permissions.includes(c));
  });
}

const COLLAPSED_GROUPS_KEY = "dms.admin.collapsedGroups";

function loadCollapsedGroups(): Record<string, boolean> {
  if (typeof window === "undefined") return {};
  try {
    return JSON.parse(window.localStorage.getItem(COLLAPSED_GROUPS_KEY) ?? "{}");
  } catch {
    return {};
  }
}

// Dashboard layout guiding principle (P4-S5, user feedback after P4-S3,
// concept 8): a left-hand, groupable/collapsible navigation sidebar instead
// of the previous flat top-nav links. Only two groups so far ("Management",
// "Installations"), but already built generically, since more groups will
// be added as functionality grows (later phases).
// `variant="drawer"` (P83-S12): the same navigation inside NavDrawer below
// 768px - no column width or rule, and rows at least 40px tall for touch.
export function AdminSidebar({ variant = "column" }: { variant?: "column" | "drawer" }) {
  const { t } = useI18n();
  const pathname = usePathname();
  const { permissions, accessToken } = useAuth();
  const hints = useLicenseHints(accessToken);
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  // P105-S26 (ADR 0286, WCAG 2.4.5): a second way to every page besides the
  // grouped navigation - a search over the page names, across all groups.
  const [query, setQuery] = useState("");

  useEffect(() => {
    setCollapsed(loadCollapsedGroups());
  }, []);

  function toggleGroup(id: string) {
    setCollapsed((prev) => {
      const next = { ...prev, [id]: !prev[id] };
      window.localStorage.setItem(COLLAPSED_GROUPS_KEY, JSON.stringify(next));
      return next;
    });
  }

  const isDrawer = variant === "drawer";
  const rowSize = isDrawer ? "flex min-h-10 items-center px-2 py-2" : "block px-2 py-1";
  const linkClass = (active: boolean) =>
    active
      ? `${rowSize} rounded-sm bg-accent-bg font-semibold text-inherit no-underline`
      : `${rowSize} rounded-sm text-inherit no-underline hover:bg-hover-bg`;

  return (
    <nav
      className={
        isDrawer ? "px-3 pb-4" : "w-[220px] flex-shrink-0 border-r border-border px-3 py-4"
      }
      aria-label={t("nav.ariaLabel")}
    >
      <div className="mb-3" role="search">
        <label className="flex flex-col gap-1 text-sm">
          {t("nav.searchLabel")}
          <input
            type="search"
            className="box-border w-full min-w-0 rounded-md border border-border bg-bg px-2 py-1 text-sm text-fg"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
      </div>
      {query.trim() ? (
        <SearchResults
          items={GROUPS.flatMap((group) => visibleItems(group.items, permissions))}
          query={query}
          linkClass={linkClass}
          pathname={pathname}
        />
      ) : (
        GROUPS.map((group) => {
          const groupItems = visibleItems(group.items, permissions);
          if (groupItems.length === 0) return null;
          const isCollapsed = Boolean(collapsed[group.id]);
          return (
            <div className="mb-2" key={group.id}>
              <button
                type="button"
                className={`block w-full cursor-pointer border-0 bg-transparent px-1 py-2 text-left font-semibold text-fg opacity-85${
                  isDrawer ? " min-h-10" : ""
                }`}
                aria-expanded={!isCollapsed}
                onClick={() => toggleGroup(group.id)}
              >
                <span aria-hidden="true">{isCollapsed ? "▸" : "▾"}</span> {t(group.labelKey)}
              </button>
              {!isCollapsed && (
                <ul className="m-0 list-none py-0 pr-0 pl-4">
                  {groupItems.map((item) => (
                    <li className="my-[0.15rem]" key={item.href}>
                      <Link href={item.href} className={linkClass(pathname === item.href)}>
                        {t(item.labelKey)}
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          );
        })
      )}
      <UpgradeHintsGroup
        hints={hints}
        canOpenLicense={permissions.includes("admin.license")}
        rowSize={rowSize}
      />
    </nav>
  );
}

// The page search's results (P105-S26): every page the account may open whose
// name contains the query, as one flat list; the count is announced.
function SearchResults({
  items,
  query,
  linkClass,
  pathname,
}: {
  items: NavItem[];
  query: string;
  linkClass: (active: boolean) => string;
  pathname: string | null;
}) {
  const { t } = useI18n();
  const needle = query.trim().toLocaleLowerCase("de");
  const seen = new Set<string>();
  const matches = items.filter((item) => {
    if (seen.has(item.href)) return false;
    seen.add(item.href);
    return t(item.labelKey).toLocaleLowerCase("de").includes(needle);
  });
  return (
    <div className="mb-2">
      <p className="m-0 px-1 py-1 text-sm" role="status">
        {matches.length === 0
          ? t("nav.searchNone")
          : t("nav.searchCount", { count: String(matches.length) })}
      </p>
      <ul className="m-0 list-none p-0">
        {matches.map((item) => (
          <li className="my-[0.15rem]" key={item.href}>
            <Link href={item.href} className={linkClass(pathname === item.href)}>
              {t(item.labelKey)}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

// Muted "available with a licence extension" group (P91-S6): components the
// licence doesn't cover, by name only. It links to the licence page's
// extension section for licence admins and is plain text for everyone else.
// The installation can switch it off (license-service display config).
function UpgradeHintsGroup({
  hints,
  canOpenLicense,
  rowSize,
}: {
  hints: LicenseHints | null;
  canOpenLicense: boolean;
  rowSize: string;
}) {
  const { t } = useI18n();
  if (!hints || !hints.showHints) return null;
  const missing = notFullyLicensed(hints.components);
  if (missing.length === 0) return null;
  return (
    <div
      className="mt-4 border-t border-border pt-2 text-sm opacity-70"
      data-testid="license-upgrade-hints"
    >
      <p className="m-0 px-1 py-2 font-semibold">{t("nav.groupUpgrade")}</p>
      <ul className="m-0 list-none py-0 pr-0 pl-4">
        {missing.map((c) => (
          <li className="my-[0.15rem]" key={c.service_type}>
            {canOpenLicense ? (
              <Link
                href="/license/#erweiterung"
                className={`${rowSize} rounded-sm text-inherit no-underline hover:bg-hover-bg`}
              >
                {componentName(t, c.service_type)}
              </Link>
            ) : (
              <span className={rowSize}>{componentName(t, c.service_type)}</span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
