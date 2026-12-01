import { GATEWAY_BASE_URL } from "./config";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function extractErrorMessage(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body?.detail === "string") return body.detail;
    return JSON.stringify(body?.detail ?? body);
  } catch {
    return response.statusText || `HTTP ${response.status}`;
  }
}

// Every call goes through the gateway (3.5): /api/{service_type}/{path}
// instead of direct backend addresses - registry resolution and auth checks
// happen there, not here.
async function request(
  serviceType: string,
  path: string,
  init: RequestInit = {},
  token?: string
): Promise<Response> {
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(`${GATEWAY_BASE_URL}/api/${serviceType}/${path}`, {
    ...init,
    headers,
  });

  if (!response.ok) {
    throw new ApiError(response.status, await extractErrorMessage(response));
  }
  return response;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  expires_in: number;
  token_type: string;
}

export async function login(username: string, password: string): Promise<TokenResponse> {
  const response = await request("auth-service", "login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  return response.json();
}

export async function refreshToken(refresh_token: string): Promise<TokenResponse> {
  const response = await request("auth-service", "refresh", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token }),
  });
  return response.json();
}

export interface CurrentUser {
  sub: string;
  username: string;
  email: string | null;
  realm_roles: string[];
}

export async function getCurrentUser(token: string): Promise<CurrentUser> {
  const response = await request("auth-service", "me", {}, token);
  return response.json();
}

// migration-service gates its write endpoints only via its own license check
// (`license_gate`), with no domain-separated admin role (see
// docs/services/migration-console.md "Authorization") - fetched anyway,
// identical pattern to reviewer-ui/process-designer/admin-ui/user-ui, in
// case a later session wants to restrict this specifically.
export async function getEffectivePermissions(
  token: string,
  principalId: string
): Promise<string[]> {
  const response = await request(
    "permission-service",
    `effective-permissions/${principalId}/root`,
    {},
    token
  );
  const body = (await response.json()) as { permissions: string[] };
  return body.permissions;
}

// Installation-level branding (7.3/8, P69-S2, ADR 0201) - `GET` is
// deliberately called WITHOUT a token (registry-service's own endpoint is
// ungated, and the gateway allows this exact path through unauthenticated
// too, see `gateway_service.settings.public_routes`'s `"GET "`-prefixed
// entry) - must render on the login screen, before any token exists.
export interface BrandingConfig {
  product_name: string | null;
  accent_color: string | null;
  logo_url: string | null;
  updated_at: string;
}

export async function getBrandingConfig(): Promise<BrandingConfig> {
  const response = await request("registry-service", "installation/branding");
  return response.json();
}

export type ThemeName = "light" | "dark" | "high-contrast" | "auto";

export async function getThemePreference(token: string): Promise<ThemeName> {
  const response = await request("auth-service", "me/preferences", {}, token);
  const body = (await response.json()) as { theme: ThemeName };
  return body.theme;
}

export async function updateThemePreference(token: string, theme: ThemeName): Promise<void> {
  await request(
    "auth-service",
    "me/preferences",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ theme }),
    },
    token
  );
}

// UI display language (8, Phase 47 Session 2) - same `/me/preferences`
// round trip as the theme above, own independent field: the backend's
// `PreferencesUpdate` only writes a field actually present in the PUT
// body, so this and `updateThemePreference` never clobber each other.
export type LocaleName = "de" | "en";

export async function getLocalePreference(token: string): Promise<LocaleName> {
  const response = await request("auth-service", "me/preferences", {}, token);
  const body = (await response.json()) as { locale: LocaleName };
  return body.locale;
}

export async function updateLocalePreference(token: string, locale: LocaleName): Promise<void> {
  await request(
    "auth-service",
    "me/preferences",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ locale }),
    },
    token
  );
}

export interface MaintenanceMode {
  active: boolean;
}

export async function getMaintenanceStatus(token: string): Promise<MaintenanceMode> {
  const response = await request("permission-service", "maintenance-mode", {}, token);
  return response.json();
}

// --- Migration/Transfer (7.2) - migration-service ---------------------------

export interface PairedInstallation {
  id: string;
  display_name: string;
  base_url: string;
  created_at: string;
}

export interface PairedInstallationCreated extends PairedInstallation {
  // Only included in the creation response, never in GET/List (see
  // docs/services/migration-service.md "Pairing") - this app may therefore
  // only display it once, immediately after creation.
  api_key: string;
}

export async function listPairedInstallations(token: string): Promise<PairedInstallation[]> {
  const response = await request("migration-service", "paired-installations", {}, token);
  return response.json();
}

export async function createPairedInstallation(
  token: string,
  params: { displayName: string; baseUrl: string; apiKey?: string }
): Promise<PairedInstallationCreated> {
  const response = await request(
    "migration-service",
    "paired-installations",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        display_name: params.displayName,
        base_url: params.baseUrl,
        api_key: params.apiKey || null,
      }),
    },
    token
  );
  return response.json();
}

export async function deletePairedInstallation(token: string, id: string): Promise<void> {
  await request("migration-service", `paired-installations/${id}`, { method: "DELETE" }, token);
}

export interface Transfer {
  id: string;
  source_folder_id: string;
  target_installation_id: string;
  dry_run: boolean;
  retention_days: number;
  status: string;
  workflow_instance_id: string | null;
  documents_total: number;
  documents_copied: number;
  documents_verified: number;
  error_message: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
  locked_at: string | null;
  copied_at: string | null;
  verified_at: string | null;
  released_at: string | null;
  deletion_scheduled_at: string | null;
  deleted_at: string | null;
}

export interface TransferStartResult {
  status: string;
  transfer: Transfer | null;
  approval_request_id: string | null;
}

export async function listTransfers(token: string, status?: string): Promise<Transfer[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  const response = await request("migration-service", `transfers${query}`, {}, token);
  return response.json();
}

export async function getTransfer(token: string, id: string): Promise<Transfer> {
  const response = await request("migration-service", `transfers/${id}`, {}, token);
  return response.json();
}

export async function createTransfer(
  token: string,
  params: {
    sourceFolderId: string;
    targetInstallationId: string;
    dryRun: boolean;
    retentionDays?: number;
  }
): Promise<TransferStartResult> {
  const response = await request(
    "migration-service",
    "transfers",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source_folder_id: params.sourceFolderId,
        target_installation_id: params.targetInstallationId,
        dry_run: params.dryRun,
        retention_days: params.retentionDays ?? null,
      }),
    },
    token
  );
  return response.json();
}

// --- Import from legacy systems (P105-S6, ADR 0283) ---------------------------
// import-service: runs (validate, test, production, delta), their ledger and
// reconciliation report, saved mappings and CMIS connections. Every call
// needs `admin.import_management` (role domain-admin-import).

export type ImportMode = "validate" | "test" | "production";
export type ImportSourceKind = "path" | "upload" | "cmis";

export interface ImportCounts {
  folders?: Record<string, number>;
  documents?: Record<string, number>;
  versions?: number;
  versions_loaded?: number;
  bytes?: number;
  rights?: Record<string, number>;
  retention_expired?: number;
}

export interface ImportRun {
  id: string;
  name: string;
  source_kind: ImportSourceKind;
  source_path: string | null;
  source_system: string;
  target_folder_id: string;
  mode: ImportMode;
  state: string;
  counts: ImportCounts;
  unlisted_files: string[];
  error: string | null;
  created_by: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  mapping_id: string | null;
  test_folder_id: string | null;
  delta_of: string | null;
  approval_request_id: string | null;
  connection_id: string | null;
  notes: Record<string, unknown> | null;
  discarded_at: string | null;
}

export interface ImportRunCreate {
  name: string;
  source_kind: ImportSourceKind;
  source_path?: string | null;
  source_system?: string;
  target_folder_id?: string | null;
  mode: ImportMode;
  mapping_id?: string | null;
  delta_of?: string | null;
  connection_id?: string | null;
  cmis_delta?: "changes" | "compare";
}

export interface ImportItem {
  id: number;
  position: number;
  kind: "folder" | "document";
  source_id: string;
  path: string;
  name: string;
  state: string;
  target_id: string | null;
  versions_total: number;
  versions_loaded: number;
  size_bytes: number;
  error: string | null;
  rights_result: Record<string, unknown>[] | null;
  details: Record<string, unknown> | null;
}

export interface ImportReport {
  summary: Record<string, unknown>;
  unmapped: {
    principals: Record<string, number>;
    rights: Record<string, number>;
    types: Record<string, number>;
    attributes: Record<string, number>;
  };
  packages: { package: string; version: string | null; valid: boolean; error: string | null }[];
  removed_in_source: string[];
  unlisted_files: string[];
}

export interface ImportMapping {
  id: string;
  name: string;
  description: string | null;
  body: Record<string, unknown>;
  updated_by: string;
  updated_at: string;
}

export interface ImportConnection {
  id: string;
  name: string;
  url: string;
  binding: "browser" | "atompub";
  repository_id: string | null;
  username: string | null;
  has_password: boolean;
  verify_tls: boolean;
  updated_at: string;
}

export interface ImportConnectionIn {
  name: string;
  url: string;
  binding: "browser" | "atompub";
  repository_id?: string | null;
  username?: string | null;
  password?: string | null;
  clear_password?: boolean;
  verify_tls?: boolean;
}

const IMPORT = "import-service";

function jsonInit(method: string, body?: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  };
}

export async function listImportRuns(token: string): Promise<ImportRun[]> {
  return (await request(IMPORT, "runs", {}, token)).json();
}

export async function getImportRun(token: string, id: string): Promise<ImportRun> {
  return (await request(IMPORT, `runs/${id}`, {}, token)).json();
}

export async function createImportRun(token: string, body: ImportRunCreate): Promise<ImportRun> {
  return (await request(IMPORT, "runs", jsonInit("POST", body), token)).json();
}

export async function uploadImportZip(token: string, id: string, file: File): Promise<number> {
  const form = new FormData();
  form.append("file", file);
  const response = await request(IMPORT, `runs/${id}/zip`, { method: "POST", body: form }, token);
  return ((await response.json()) as { files: number }).files;
}

export async function startImportRun(
  token: string,
  id: string,
  mode?: ImportMode
): Promise<ImportRun> {
  return (await request(IMPORT, `runs/${id}/start`, jsonInit("POST", mode ? { mode } : {}), token)).json();
}

export async function discardImportRun(token: string, id: string): Promise<ImportRun> {
  return (await request(IMPORT, `runs/${id}/discard`, { method: "POST" }, token)).json();
}

export async function deleteImportRun(token: string, id: string): Promise<void> {
  await request(IMPORT, `runs/${id}`, { method: "DELETE" }, token);
}

export async function listImportItems(
  token: string,
  id: string,
  params: { state?: string; kind?: string; limit?: number; offset?: number } = {}
): Promise<ImportItem[]> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") query.set(key, String(value));
  }
  return (await request(IMPORT, `runs/${id}/items?${query}`, {}, token)).json();
}

export async function getImportReport(token: string, id: string): Promise<ImportReport> {
  return (await request(IMPORT, `runs/${id}/report`, {}, token)).json();
}

export async function getImportReportCsv(token: string, id: string): Promise<Blob> {
  return (await request(IMPORT, `runs/${id}/report?format=csv`, {}, token)).blob();
}

export async function listImportMappings(token: string): Promise<ImportMapping[]> {
  return (await request(IMPORT, "mappings", {}, token)).json();
}

export async function saveImportMapping(
  token: string,
  body: { name: string; description?: string | null; body: Record<string, unknown> },
  id?: string
): Promise<ImportMapping> {
  const init = jsonInit(id ? "PUT" : "POST", body);
  return (await request(IMPORT, id ? `mappings/${id}` : "mappings", init, token)).json();
}

export async function deleteImportMapping(token: string, id: string): Promise<void> {
  await request(IMPORT, `mappings/${id}`, { method: "DELETE" }, token);
}

export async function listImportConnections(token: string): Promise<ImportConnection[]> {
  return (await request(IMPORT, "connections", {}, token)).json();
}

export async function saveImportConnection(
  token: string,
  body: ImportConnectionIn,
  id?: string
): Promise<ImportConnection> {
  const init = jsonInit(id ? "PUT" : "POST", body);
  return (await request(IMPORT, id ? `connections/${id}` : "connections", init, token)).json();
}

export async function deleteImportConnection(token: string, id: string): Promise<void> {
  await request(IMPORT, `connections/${id}`, { method: "DELETE" }, token);
}

export async function testImportConnection(
  token: string,
  id: string
): Promise<Record<string, string | null>> {
  return (await request(IMPORT, `connections/${id}/test`, { method: "POST" }, token)).json();
}
