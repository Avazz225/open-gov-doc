import {
  FEDERATION_HUB_BASE_URL,
  FLEET_MANAGEMENT_SERVICE_BASE_URL,
  GATEWAY_BASE_URL as DEFAULT_GATEWAY_BASE_URL,
} from "./config";

// Mutable instead of a fixed import (P4-S5, multi-installation, Concept 8):
// the admin UI can manage multiple installations, each with its own gateway
// endpoint - `InstallationProvider` calls `setGatewayBaseUrl()` on every
// installation switch. All existing callers of this module remain
// unchanged (they don't know the URL, only the `service_type`/path).
let gatewayBaseUrl = DEFAULT_GATEWAY_BASE_URL;

export function setGatewayBaseUrl(url: string): void {
  gatewayBaseUrl = url;
}

// The OData endpoint of the active installation (P105-S34), for Excel and
// Power BI: they sign in with a Fachverfahren client's id and secret.
export function odataUrl(): string {
  return `${gatewayBaseUrl}/api/integration-service/odata/`;
}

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
    // `{"errors": ["…", "…"]}` (constraint and filing-structure checks): the
    // reasons are plain German sentences, so show them as text.
    if (Array.isArray(body?.detail?.errors)) return body.detail.errors.join(" ");
    return JSON.stringify(body?.detail ?? body);
  } catch {
    return response.statusText || `HTTP ${response.status}`;
  }
}

// Every call goes through the gateway (3.5): /api/{service_type}/{path}
// instead of direct backend addresses - registry resolution and auth
// checks happen there, not here.
async function request(
  serviceType: string,
  path: string,
  init: RequestInit = {},
  token?: string
): Promise<Response> {
  return requestAt(gatewayBaseUrl, serviceType, path, init, token);
}

// Cross-installation config compare (7.5, Phase 52 Session 2) - the one
// caller that needs to target an installation OTHER than the currently
// active one (every other function in this module implicitly targets
// `gatewayBaseUrl`, which only ever holds the active installation's own
// gateway). Takes the base URL explicitly instead of relying on the
// module-level mutable, so it never disturbs the active installation's own
// `gatewayBaseUrl`/session while a comparison is in progress.
async function requestAt(
  baseUrl: string,
  serviceType: string,
  path: string,
  init: RequestInit = {},
  token?: string
): Promise<Response> {
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(`${baseUrl}/api/${serviceType}/${path}`, {
    ...init,
    headers,
  });

  if (!response.ok) {
    throw new ApiError(response.status, await extractErrorMessage(response));
  }
  return response;
}

// Federation Hub (Phase 40 Session 3) - the ONE exception to "every call
// goes through the gateway" above: federation-hub-service is shared,
// cross-installation infrastructure, not an internal service of any one
// installation (it deliberately doesn't register with registry-service,
// so the gateway can't proxy to it at all, see lib/config.ts). Calls it
// directly at a fixed base URL instead - unlike `gatewayBaseUrl`, this is
// NOT mutable per installation switch, since it's the same shared hub
// regardless of which installation the admin is currently viewing. No
// `Authorization` header carrying this module's own JWT either - the hub
// has no admin-token model. Its gated endpoints (installation
// rotate-key/revoke, and since Phase 44 Session 1/ADR 0162 also
// handovers/{id}/retry) use a different mechanism entirely, a shared
// operator secret the caller supplies explicitly per call (see
// `retryHandover` below), not a token this module carries around.
async function federationHubRequest(path: string, init: RequestInit = {}): Promise<Response> {
  const response = await fetch(`${FEDERATION_HUB_BASE_URL}/${path}`, init);
  if (!response.ok) {
    throw new ApiError(response.status, await extractErrorMessage(response));
  }
  return response;
}

// Fleet Management (P67-S1) - same shape as `federationHubRequest` above,
// EXCEPT fleet-management-service gates EVERY endpoint but `/healthz` with
// its operator secret (`_require_operator_key`, ADR 0172) - unlike the hub,
// which leaves plain reads (e.g. `GET handovers`) ungated. Every caller
// below therefore always supplies `operatorKey`, including the plain list.
function fleetOperatorHeaders(operatorKey: string): HeadersInit {
  return { Authorization: `Bearer ${operatorKey}` };
}

async function fleetManagementRequest(
  path: string,
  init: RequestInit = {}
): Promise<Response> {
  const response = await fetch(`${FLEET_MANAGEMENT_SERVICE_BASE_URL}/${path}`, init);
  if (!response.ok) {
    throw new ApiError(response.status, await extractErrorMessage(response));
  }
  return response;
}

function jsonInit(body: unknown): RequestInit {
  return { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  expires_in: number;
  token_type: string;
}

export async function login(username: string, password: string): Promise<TokenResponse> {
  const response = await request("auth-service", "login", jsonInit({ username, password }));
  return response.json();
}

export async function refreshToken(refresh_token: string): Promise<TokenResponse> {
  const response = await request("auth-service", "refresh", jsonInit({ refresh_token }));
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

// Domain-separated admin roles (4.6, P6-S5): native to the Permission
// Service, NOT a Keycloak realm role (unlike `realm_roles` above) - the
// same source also used by backend gating (e.g. Auth Service `/users`),
// see ADR 0023.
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

// UI display language (8, Phase 47 Session 4) - same `/me/preferences`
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

export interface KeycloakUser {
  id: string;
  username: string;
  email: string | null;
  enabled: boolean;
  first_name: string | null;
  last_name: string | null;
}

export async function listUsers(token: string): Promise<KeycloakUser[]> {
  const response = await request("auth-service", "users", {}, token);
  return response.json();
}

// Keycloak realm roles (P88-S4b): the roles that gate whole applications
// or app areas (e.g. `dms-poststelle` for the mail room, `dms-admin`) -
// unlike permission-service roles, which grant capabilities on resources.
// Assigning needs `admin.user_management`; the endpoints exist since P78.
export async function listRealmRoles(token: string): Promise<string[]> {
  const response = await request("auth-service", "realm-roles", {}, token);
  const roles: { name: string }[] = await response.json();
  return roles.map((r) => r.name);
}

export async function listRealmRoleMembers(
  token: string,
  roleName: string
): Promise<{ id: string; username: string }[]> {
  const response = await request(
    "auth-service",
    `realm-roles/${encodeURIComponent(roleName)}/assignments`,
    {},
    token
  );
  return response.json();
}

export async function assignRealmRole(token: string, roleName: string, username: string): Promise<void> {
  await request(
    "auth-service",
    `realm-roles/${encodeURIComponent(roleName)}/assignments`,
    jsonInit({ username }),
    token
  );
}

export async function unassignRealmRole(token: string, roleName: string, username: string): Promise<void> {
  await request(
    "auth-service",
    `realm-roles/${encodeURIComponent(roleName)}/assignments/${encodeURIComponent(username)}`,
    { method: "DELETE" },
    token
  );
}

// mail-connector mailboxes (P88-S4a/S4b, ADR 0244). The password is
// write-only: the server never returns it (`has_password`), and an empty or
// omitted password on a write keeps the stored one.
export interface MailboxConfig {
  id: string;
  name: string;
  kind: "central" | "departmental";
  owning_group_id: string | null;
  // "graph" = Microsoft 365 (P103-S1): no host/port/user, the graph_* fields
  // instead, and the stored secret is the app's client secret.
  inbound_protocol: "pop3" | "imap" | "graph";
  host: string | null;
  port: number | null;
  username: string | null;
  graph_tenant_id?: string | null;
  graph_client_id?: string | null;
  graph_mailbox?: string | null;
  // Mail received from then on is fetched.
  graph_since?: string | null;
  graph_synced?: boolean;
  has_password: boolean;
  use_tls: boolean;
  imap_mailbox: string;
  enabled: boolean;
  message_count: number;
  updated_at: string;
  updated_by: string | null;
  last_poll_at: string | null;
  last_poll_ok: boolean | null;
  last_poll_error: string | null;
}

export interface MailboxConfigInput {
  id: string;
  name: string;
  kind: "central" | "departmental";
  owning_group_id: string | null;
  inbound_protocol: "pop3" | "imap" | "graph";
  host: string | null;
  port: number | null;
  username: string | null;
  graph_tenant_id?: string | null;
  graph_client_id?: string | null;
  graph_mailbox?: string | null;
  password: string | null;
  use_tls: boolean;
  imap_mailbox: string;
  enabled: boolean;
}

export async function listMailboxConfig(token: string): Promise<MailboxConfig[]> {
  const response = await request("mail-connector", "mailbox-config", {}, token);
  return response.json();
}

export async function createMailboxConfig(token: string, input: MailboxConfigInput): Promise<MailboxConfig> {
  const response = await request("mail-connector", "mailbox-config", jsonInit(input), token);
  return response.json();
}

export async function updateMailboxConfig(token: string, input: MailboxConfigInput): Promise<MailboxConfig> {
  const response = await request(
    "mail-connector",
    `mailbox-config/${encodeURIComponent(input.id)}`,
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(input) },
    token
  );
  return response.json();
}

export async function deleteMailboxConfig(token: string, id: string): Promise<void> {
  await request("mail-connector", `mailbox-config/${encodeURIComponent(id)}`, { method: "DELETE" }, token);
}

export async function testMailboxConfig(
  token: string,
  input: MailboxConfigInput
): Promise<{ ok: boolean; error: string | null }> {
  const response = await request("mail-connector", "mailbox-config/test", jsonInit(input), token);
  return response.json();
}

// --- Evidence-preserving storage, TR-ESOR (P104-S2, ADR 0279) -------------
// archival-service: the middleware connection (`admin.preservation`), the
// connection test, the submissions and their retry.

export type PreservationMode = "off" | "on_registration" | "on_close" | "manual";

export interface PreservationConfig {
  enabled: boolean;
  endpoint_url: string | null;
  profile: string | null;
  client_id: string;
  timeout_seconds: number;
  verify_tls: boolean;
  ca_cert_pem: string | null;
  client_cert_pem: string | null;
  // The client key is write-only; this says whether one is stored.
  has_client_key: boolean;
  max_inline_bytes: number;
  default_retention_years: number;
  include_pdfa: boolean;
  // How often evidence records are fetched and checked (P104-S3).
  evidence_check_days: number;
  last_test_at: string | null;
  last_test_ok: boolean | null;
  last_test_message: string | null;
  updated_at: string | null;
  updated_by: string | null;
}

// Fields left out stay as they are; `client_key_pem` replaces the key,
// `clear_client_key` removes it.
export type PreservationConfigInput = Partial<
  Omit<PreservationConfig, "has_client_key" | "last_test_at" | "last_test_ok" | "last_test_message" | "updated_at" | "updated_by">
> & { client_key_pem?: string; clear_client_key?: boolean };

export interface PreservationProfile {
  identifier: string;
  operations: string[];
  preservation_goals: string[];
  evidence_formats: string[];
}

export interface PreservationTestResult {
  ok: boolean;
  message: string;
  profiles: PreservationProfile[];
}

export type PreservationState = "pending" | "submitted" | "preserved" | "failed" | "deleted" | "cancelled";

export interface PreservationRecord {
  id: string;
  document_id: string;
  version_number: number;
  state: PreservationState;
  aoid: string | null;
  middleware_version_id: string | null;
  package_sha256: string | null;
  package_bytes: number | null;
  file_sha256: string | null;
  with_pdfa: boolean;
  trigger: string;
  submitted_by: string;
  error_message: string | null;
  retryable: boolean | null;
  attempts: number;
  submitted_at: string | null;
  next_retry_at: string | null;
  credentials_summary: string | null;
  // P104-S3: the evidence check.
  last_evidence_at: string | null;
  last_verified_at: string | null;
  last_verify_ok: boolean | null;
  evidence_message: string | null;
  delete_requested_at: string | null;
  delete_reason: string | null;
  deleted_at: string | null;
  deletion_result: string | null;
  created_at: string;
  updated_at: string;
}

export async function getPreservationConfig(token: string): Promise<PreservationConfig> {
  const response = await request("archival-service", "preservation/config", {}, token);
  return response.json();
}

export async function updatePreservationConfig(
  token: string,
  input: PreservationConfigInput
): Promise<PreservationConfig> {
  const response = await request(
    "archival-service",
    "preservation/config",
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(input) },
    token
  );
  return response.json();
}

export async function testPreservationConfig(token: string): Promise<PreservationTestResult> {
  const response = await request("archival-service", "preservation/config/test", { method: "POST" }, token);
  return response.json();
}

export async function listPreservationRecords(
  token: string,
  filter: { state?: string; documentId?: string } = {}
): Promise<PreservationRecord[]> {
  const params = new URLSearchParams();
  if (filter.state) params.set("state", filter.state);
  if (filter.documentId) params.set("document_id", filter.documentId);
  const query = params.toString();
  const response = await request("archival-service", `preservation/records${query ? `?${query}` : ""}`, {}, token);
  return response.json();
}

export async function retryPreservationRecord(token: string, recordId: string): Promise<PreservationRecord> {
  const response = await request(
    "archival-service",
    `preservation/records/${encodeURIComponent(recordId)}/retry`,
    { method: "POST" },
    token
  );
  return response.json();
}

export async function createUser(
  token: string,
  params: { username: string; email: string; password: string; firstName: string; lastName: string }
): Promise<KeycloakUser> {
  const response = await request(
    "auth-service",
    "users",
    jsonInit({
      username: params.username,
      email: params.email,
      password: params.password,
      first_name: params.firstName,
      last_name: params.lastName,
    }),
    token
  );
  return response.json();
}

// Password reset by an admin (P98-S3). Temporary by default: the user must
// choose their own at the next login. auth-service refuses (403) an account
// that holds rights the acting admin lacks, and one's own account (409).
export async function resetUserPassword(
  token: string,
  userId: string,
  password: string,
  temporary: boolean
): Promise<void> {
  await request(
    "auth-service",
    `users/${encodeURIComponent(userId)}/password`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password, temporary }),
    },
    token
  );
}

export async function deleteUser(token: string, userId: string): Promise<void> {
  await request("auth-service", `users/${encodeURIComponent(userId)}`, { method: "DELETE" }, token);
}

// AD group -> role mapping (4.4, since P24-S2/ADR 0093; composite AND-rules
// and the default-role setting since Post-Roadmap Phase 39 Session 3/ADR
// 0153) - admin UI added in Phase 50 Session 5, backend already existed and
// was API-only. All four mutating calls can optionally be gated by the
// four-eyes principle (same wrapper shape as `RoleActionResult`/
// `RoleAssignmentActionResult` above) - `mapping`/`rule` is only set when
// `status === "created"`.
export interface AdGroupRoleMapping {
  id: number;
  ad_group_name: string;
  role_name: string;
  created_at: string;
  created_by: string | null;
}

export interface AdGroupRoleMappingActionResult {
  status: "created" | "pending_approval";
  mapping: AdGroupRoleMapping | null;
  approval_request_id: string | null;
}

export interface AdGroupMappingApprovalStatus {
  status: "deleted" | "pending_approval";
  approval_request_id: string | null;
}

export async function listAdGroupMappings(token: string): Promise<AdGroupRoleMapping[]> {
  const response = await request("auth-service", "ad-group-mappings", {}, token);
  return response.json();
}

export async function createAdGroupMapping(
  token: string,
  params: { adGroupName: string; roleName: string }
): Promise<AdGroupRoleMappingActionResult> {
  const response = await request(
    "auth-service",
    "ad-group-mappings",
    jsonInit({ ad_group_name: params.adGroupName, role_name: params.roleName }),
    token
  );
  return response.json();
}

export async function deleteAdGroupMapping(
  token: string,
  mappingId: number
): Promise<AdGroupMappingApprovalStatus> {
  const response = await request(
    "auth-service",
    `ad-group-mappings/${mappingId}`,
    { method: "DELETE" },
    token
  );
  return response.json();
}

// Composite AND-rules (Post-Roadmap Phase 39 Session 3): several AD groups
// must ALL be present on the principal for the role to apply - a separate
// mechanism from the 1:1 mappings above, unioned together when resolving a
// principal's effective roles (see `docs/services/auth-service.md`).
export interface AdGroupCompositeRule {
  id: number;
  role_name: string;
  ad_group_names: string[];
  created_at: string;
  created_by: string | null;
}

export interface AdGroupCompositeRuleActionResult {
  status: "created" | "pending_approval";
  rule: AdGroupCompositeRule | null;
  approval_request_id: string | null;
}

export async function listAdGroupCompositeRules(token: string): Promise<AdGroupCompositeRule[]> {
  const response = await request("auth-service", "ad-group-composite-rules", {}, token);
  return response.json();
}

export async function createAdGroupCompositeRule(
  token: string,
  params: { roleName: string; adGroupNames: string[] }
): Promise<AdGroupCompositeRuleActionResult> {
  const response = await request(
    "auth-service",
    "ad-group-composite-rules",
    jsonInit({ role_name: params.roleName, ad_group_names: params.adGroupNames }),
    token
  );
  return response.json();
}

export async function deleteAdGroupCompositeRule(
  token: string,
  ruleId: number
): Promise<AdGroupMappingApprovalStatus> {
  const response = await request(
    "auth-service",
    `ad-group-composite-rules/${ruleId}`,
    { method: "DELETE" },
    token
  );
  return response.json();
}

// Default role for a principal with AD groups but no matching mapping/rule
// (Post-Roadmap Phase 39 Session 3). `PUT` gained optional four-eyes since
// Phase 53 Session 1 (ADR 0171), reversing ADR 0153's own deliberate scope
// cut - see `docs/services/auth-service.md`.
export interface AdGroupMappingDefaultRole {
  default_role_name: string | null;
  updated_at: string;
  updated_by: string | null;
}

export interface AdGroupMappingDefaultRoleActionResult {
  status: "set" | "pending_approval";
  config: AdGroupMappingDefaultRole | null;
  approval_request_id: string | null;
}

export async function getAdGroupMappingDefaultRole(
  token: string
): Promise<AdGroupMappingDefaultRole> {
  const response = await request("auth-service", "ad-group-mappings/default-role", {}, token);
  return response.json();
}

export async function setAdGroupMappingDefaultRole(
  token: string,
  defaultRoleName: string | null
): Promise<AdGroupMappingDefaultRoleActionResult> {
  const response = await request(
    "auth-service",
    "ad-group-mappings/default-role",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ default_role_name: defaultRoleName }),
    },
    token
  );
  return response.json();
}

// Fine-grained user tracking (5.5, ADR 0157, Phase 52 Session 1) - has
// always been API-only until this session. Two independent backend
// capabilities: `admin.user_tracking` gates config read/write, `admin.
// user_tracking_view` gates session read - unlike every other admin page,
// no single capability covers this whole page (see RequireCapability's
// array form). Since Post-Roadmap Phase 74 Session 2, `PUT
// /user-tracking-config/{id}` gained the same optional four-eyes gate the
// AD-group-mapping endpoints already have (ADR 0157's own named gap) -
// its response is now a `{status, ...}` envelope like AD-group-mapping's,
// not the plain resource anymore.
export interface UserTrackingConfig {
  principal_id: string;
  enabled: boolean;
  updated_by: string;
  updated_at: string;
}

export interface UserTrackingConfigActionResult {
  status: "applied" | "pending_approval";
  config: UserTrackingConfig | null;
  approval_request_id: string | null;
}

export async function getUserTrackingConfig(
  token: string,
  principalId: string
): Promise<UserTrackingConfig> {
  const response = await request(
    "auth-service",
    `user-tracking-config/${encodeURIComponent(principalId)}`,
    {},
    token
  );
  return response.json();
}

export async function setUserTrackingConfig(
  token: string,
  principalId: string,
  params: { enabled: boolean }
): Promise<UserTrackingConfigActionResult> {
  const response = await request(
    "auth-service",
    `user-tracking-config/${encodeURIComponent(principalId)}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: params.enabled }),
    },
    token
  );
  return response.json();
}

export interface UserTrackingSession {
  id: string;
  principal_id: string;
  username: string;
  event_type: string;
  auth_method: string;
  client_ip: string | null;
  user_agent: string | null;
  occurred_at: string;
}

export async function listUserTrackingSessions(
  token: string,
  principalId?: string
): Promise<UserTrackingSession[]> {
  const path = principalId
    ? `user-tracking-sessions?principal_id=${encodeURIComponent(principalId)}`
    : "user-tracking-sessions";
  const response = await request("auth-service", path, {}, token);
  return response.json();
}

export interface UserTrackingRetentionConfig {
  retention_days: number;
  updated_at: string;
}

export async function getUserTrackingRetentionConfig(
  token: string
): Promise<UserTrackingRetentionConfig> {
  const response = await request("auth-service", "user-tracking-retention-config", {}, token);
  return response.json();
}

export async function setUserTrackingRetentionConfig(
  token: string,
  retentionDays: number
): Promise<UserTrackingRetentionConfig> {
  const response = await request(
    "auth-service",
    "user-tracking-retention-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ retention_days: retentionDays }),
    },
    token
  );
  return response.json();
}

export interface Role {
  id: number;
  name: string;
  description: string;
  permissions: string[];
}

export async function listRoles(token: string): Promise<Role[]> {
  const response = await request("permission-service", "roles", {}, token);
  return response.json();
}

// Since P32-S1 (ADR 0130): `POST /roles` can optionally be gated by the
// four-eyes principle, same wrapper pattern as `RoleAssignmentActionResult`
// below - `role` is only set when `status === "created"`.
export interface RoleActionResult {
  status: "created" | "pending_approval";
  role: Role | null;
  approval_request_id: string | null;
}

export async function createRole(
  token: string,
  params: { name: string; description: string; permissions: string[] }
): Promise<RoleActionResult> {
  const response = await request("permission-service", "roles", jsonInit(params), token);
  return response.json();
}

export interface RoleAssignment {
  id: number;
  principal_type: string;
  principal_id: string;
  role_id: number;
  resource_id: string;
}

// Since P17-S3 (14.2 "permission change"): `POST /role-assignments` can
// optionally be gated by the four-eyes principle - `role_assignment` is
// only set when `status === "created"`.
export interface RoleAssignmentActionResult {
  status: "created" | "pending_approval";
  role_assignment: RoleAssignment | null;
  approval_request_id: string | null;
}

export async function listRoleAssignments(token: string): Promise<RoleAssignment[]> {
  const response = await request("permission-service", "role-assignments", {}, token);
  return response.json();
}

export async function createRoleAssignment(
  token: string,
  params: { principalType: string; principalId: string; roleId: number; resourceId: string }
): Promise<RoleAssignmentActionResult> {
  const response = await request(
    "permission-service",
    "role-assignments",
    jsonInit({
      principal_type: params.principalType,
      principal_id: params.principalId,
      role_id: params.roleId,
      resource_id: params.resourceId,
    }),
    token
  );
  return response.json();
}

export async function deleteRoleAssignment(token: string, assignmentId: number): Promise<void> {
  await request(
    "permission-service",
    `role-assignments/${assignmentId}`,
    { method: "DELETE" },
    token
  );
}

// Admin-creatable groups (Post-Roadmap Phase 22 Session 2) - complement the
// hardcoded "everyone" group that has existed since Phase 19 Session 2.
// Same `admin.user_management` self-gating as `POST`/`PUT /roles` (the
// gateway already injects `X-DMS-Principal` from the access token, no
// manual header setting needed here - same pattern as `createRole`).
export interface Group {
  id: string;
  name: string;
  description: string;
  created_at: string;
  // Post-Roadmap Phase 35 Session 1 (ADR 0143) - replaces the previous
  // pragmatic "every group the principal belongs to counts as their org
  // unit" stand-in (ADR 0120/0121) with a real, admin-settable marker.
  is_org_unit: boolean;
  // P105-S9 (ADR 0284): "directory" groups are mirrored from AD/LDAP and
  // read-only (members follow the directory; no delete). `in_directory`
  // false: gone from the directory, kept for its role assignments.
  source?: "local" | "directory";
  external_id?: string | null;
  in_directory?: boolean;
}

export interface GroupMember {
  id: number;
  group_id: string;
  principal_id: string;
}

export async function listGroups(token: string): Promise<Group[]> {
  const response = await request("permission-service", "groups", {}, token);
  return response.json();
}

export async function createGroup(
  token: string,
  params: { name: string; description: string; is_org_unit?: boolean }
): Promise<Group> {
  const response = await request("permission-service", "groups", jsonInit(params), token);
  return response.json();
}

export async function deleteGroup(token: string, groupId: string): Promise<void> {
  await request(
    "permission-service",
    `groups/${encodeURIComponent(groupId)}`,
    { method: "DELETE" },
    token
  );
}

// Post-Roadmap Phase 35 Session 1 (ADR 0143) - the first update endpoint
// `Group` has ever had (previously create/list/delete/members only).
export async function setGroupOrgUnit(
  token: string,
  groupId: string,
  isOrgUnit: boolean
): Promise<Group> {
  const response = await request(
    "permission-service",
    `groups/${encodeURIComponent(groupId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ is_org_unit: isOrgUnit }),
    },
    token
  );
  return response.json();
}

export async function listGroupMembers(token: string, groupId: string): Promise<GroupMember[]> {
  const response = await request(
    "permission-service",
    `groups/${encodeURIComponent(groupId)}/members`,
    {},
    token
  );
  return response.json();
}

export async function addGroupMember(
  token: string,
  groupId: string,
  principalId: string
): Promise<GroupMember> {
  const response = await request(
    "permission-service",
    `groups/${encodeURIComponent(groupId)}/members`,
    jsonInit({ principal_id: principalId }),
    token
  );
  return response.json();
}

export async function removeGroupMember(
  token: string,
  groupId: string,
  principalId: string
): Promise<void> {
  await request(
    "permission-service",
    `groups/${encodeURIComponent(groupId)}/members/${encodeURIComponent(principalId)}`,
    { method: "DELETE" },
    token
  );
}

export interface SupervisorAssignment {
  id: number;
  principal_id: string;
  supervisor_principal_id: string;
  created_at: string;
}

export interface SupervisorChain {
  principal_id: string;
  supervisor_ids: string[];
}

export async function listSupervisorAssignments(token: string): Promise<SupervisorAssignment[]> {
  const response = await request("permission-service", "supervisor-assignments", {}, token);
  return response.json();
}

export async function createSupervisorAssignment(
  token: string,
  params: { principalId: string; supervisorPrincipalId: string }
): Promise<SupervisorAssignment> {
  const response = await request(
    "permission-service",
    "supervisor-assignments",
    jsonInit({
      principal_id: params.principalId,
      supervisor_principal_id: params.supervisorPrincipalId,
    }),
    token
  );
  return response.json();
}

export async function deleteSupervisorAssignment(
  token: string,
  assignmentId: number
): Promise<void> {
  await request(
    "permission-service",
    `supervisor-assignments/${assignmentId}`,
    { method: "DELETE" },
    token
  );
}

export async function getSupervisorChain(
  token: string,
  principalId: string
): Promise<SupervisorChain> {
  const response = await request(
    "permission-service",
    `supervisor-chain/${encodeURIComponent(principalId)}`,
    {},
    token
  );
  return response.json();
}

// Generic four-eyes principle settings page (Post-Roadmap Phase 22 Session
// 3) - `GET /approval-config` returns ONLY already-configured action types
// (if a row is missing, `requires_approval=false` applies implicitly, see
// `docs/services/permission-service.md`) - there is no fixed, hardcoded
// catalog of all action types existing in the system, hence the form below
// for adding a new, not-yet-configured action type.
export interface ApprovalActionConfig {
  action_type: string;
  requires_approval: boolean;
  required_permission: string | null;
  // P90-S3 (ADR 0247): whose holders are told about a new request.
  recipient_role?: string | null;
  updated_at: string;
}

// Who a new request of this type would notify (P90-S3, ADR 0247).
export interface ApprovalRecipients {
  action_type: string;
  source: "recipient_role" | "required_permission" | "approval_notify";
  recipients: string[];
  truncated: boolean;
}

export async function getApprovalRecipients(
  token: string,
  actionType: string
): Promise<ApprovalRecipients> {
  const response = await request(
    "permission-service",
    `approval-config/${encodeURIComponent(actionType)}/recipients`,
    {},
    token
  );
  return response.json();
}

export async function listApprovalConfig(token: string): Promise<ApprovalActionConfig[]> {
  const response = await request("permission-service", "approval-config", {}, token);
  return response.json();
}

// Since P90-S3 the backend changes only the fields that are sent, so
// `requiredPermission`/`recipientRole` are omitted when undefined (before,
// an omitted `required_permission` was cleared).
export async function putApprovalConfig(
  token: string,
  actionType: string,
  params: {
    requiresApproval: boolean;
    requiredPermission?: string | null;
    recipientRole?: string | null;
  }
): Promise<ApprovalActionConfig> {
  const body: Record<string, unknown> = { requires_approval: params.requiresApproval };
  if (params.requiredPermission !== undefined) body.required_permission = params.requiredPermission;
  if (params.recipientRole !== undefined) body.recipient_role = params.recipientRole;
  const response = await request(
    "permission-service",
    `approval-config/${encodeURIComponent(actionType)}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
    token
  );
  return response.json();
}

// Available attribute types of the Constraint Engine (4.5) - see
// libs/dms-constraint-engine.
export type AttributeType =
  | "string"
  | "decimal"
  | "integer"
  | "boolean"
  | "date"
  | "reference"
  | "choice";

export interface ObjectTypeAttribute {
  name: string;
  type: AttributeType;
  required?: boolean;
  pattern?: string;
  min?: number;
  max?: number;
  // Attribute-level pseudonymization eligibility (5.2, Post-Roadmap Phase
  // 41 Session 2, ADR 0156) - a free-form key inside the already schema-
  // free attribute definition (no backend schema change), marks this
  // attribute as eligible for document-service's pseudonymize/reveal
  // endpoints.
  personal_data?: boolean;
  // Cross-service reference validation (ADR 0193, P71-S3 admin-ui follow-
  // up) - only for `type: "reference"`. Which instance-holding service a
  // reference value is checked against, NOT another object type (there is
  // no per-object-type reference target, only these two fixed services -
  // see `object_type_service.repository._REFERENCE_TARGETS`).
  reference_target?: "document" | "folder";
  // Computed attribute (P102-S4, ADR 0276): the value follows from this
  // expression on every save; never required, read-only in forms.
  computed?: string;
  // Value lists (P108-S2, ADR 0292): only for `type: "choice"` - the list's
  // name and whether several entries may be chosen.
  value_list?: string;
  multiple?: boolean;
}

// --- Value lists (P108-S2, ADR 0292 Decision 1) ---------------------------------------

export interface ValueListSummary {
  name: string;
  description: string;
  entries: number;
  active_entries: number;
  updated_at: string;
  updated_by: string | null;
}

export interface ValueListEntry {
  key: string;
  label: string;
  description: string;
  sort_order: number;
  active: boolean;
}

export interface ValueList {
  name: string;
  description: string;
  updated_at: string;
  updated_by: string | null;
  used_by: string[];
  entries: ValueListEntry[];
}

export interface ValueListImportResult {
  created: number;
  updated: number;
  unchanged: number;
  errors: string[];
}

function valueListPath(name: string, ...rest: string[]): string {
  return ["value-lists", encodeURIComponent(name), ...rest.map(encodeURIComponent)].join("/");
}

export async function listValueLists(token: string): Promise<ValueListSummary[]> {
  const response = await request("object-type-service", "value-lists", {}, token);
  return response.json();
}

export async function getValueList(token: string, name: string): Promise<ValueList> {
  const response = await request("object-type-service", valueListPath(name), {}, token);
  return response.json();
}

export async function createValueList(
  token: string,
  body: { name: string; description: string }
): Promise<ValueList> {
  const response = await request(
    "object-type-service",
    "value-lists",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) },
    token
  );
  return response.json();
}

export async function putValueListEntry(
  token: string,
  name: string,
  key: string,
  body: Partial<Omit<ValueListEntry, "key">>
): Promise<ValueListEntry> {
  const response = await request(
    "object-type-service",
    valueListPath(name, "entries", key),
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) },
    token
  );
  return response.json();
}

export async function importValueList(
  token: string,
  name: string,
  csv: string | ArrayBuffer
): Promise<ValueListImportResult> {
  const response = await request(
    "object-type-service",
    valueListPath(name, "import"),
    { method: "POST", headers: { "Content-Type": "text/csv" }, body: csv },
    token
  );
  return response.json();
}

export async function deleteValueList(token: string, name: string): Promise<void> {
  await request("object-type-service", valueListPath(name), { method: "DELETE" }, token);
}

export interface ExpressionCheck {
  ok: boolean;
  error: string | null;
  value: unknown;
  // What it was evaluated with: the sample values when none were given.
  values: Record<string, unknown>;
}

// The type editor's „Prüfen" for one computed attribute (P102-S4): checked
// against the attribute list as edited, evaluated with sample values.
export async function checkAttributeExpression(
  token: string,
  payload: {
    attributes: ObjectTypeAttribute[];
    name?: string;
    type: AttributeType;
    expression: string;
  }
): Promise<ExpressionCheck> {
  const response = await request(
    "object-type-service",
    "expressions/check",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    token
  );
  return response.json();
}

// Sentinel for "can be placed directly under the root" (2.2a, ADR 0013) -
// must match the backend constant `ROOT_PARENT_TYPE` exactly.
export const ROOT_PARENT_TYPE = "$ROOT";

export interface ObjectType {
  id: number;
  name: string;
  applies_to: string;
  attributes: ObjectTypeAttribute[];
  naming_constraints: Record<string, unknown> | null;
  conditions: Array<Record<string, unknown>>;
  allowed_parent_types: string[] | null;
  // Status-transition rules (4.5/7.1, ADR 0166), edited since P88-S3.
  status_transitions: StatusTransitionRule[];
  icon: string | null;
  // Reference number generator (2.2, since P5e-S1/S3) - both are only set
  // for applies_to="document". kennzeichen_display_override is a tri-state:
  // null = the global default (KennzeichenConfig) applies.
  kennzeichen_format: string | null;
  kennzeichen_display_override: boolean | null;
  // Minimum signature level (3.10, since P6-S7) - only set for
  // applies_to="document", null = no requirement. Enforced by the Signature
  // Service on every signing operation, only configured here.
  required_signature_level: "ses" | "aes" | "qes" | null;
  // Retention (5.2, since P7-S1) - unlike reference number/signature, this
  // applies equally to applies_to="document" AND "folder". deletion_reason_
  // required_override is a tri-state like kennzeichen_display_override:
  // null = the installation-wide default (RetentionConfig) applies.
  default_retention_days: number | null;
  deletion_reason_required_override: boolean | null;
  // Archival & long-term retention (5.6, since P7-S3) - applies to both
  // appliesTo values like default_retention_days. null = no type default
  // (no automatic archival due date).
  default_archive_after_days: number | null;
  archive_encryption_enabled: boolean;
  // Classified information level (2.5, since P15-S1, multi-level since
  // P17-S2, 14.2) - only permitted for applies_to="document". null = not
  // classified.
  classification_level: ClassificationLevel | null;
  // Embedded-metadata mappings (P90-S5, ADR 0258) - document types only.
  metadata_mappings: MetadataMapping[];
  // Office properties written into a downloaded file (P108-S7, ADR 0292) -
  // document types only.
  office_properties?: OfficeProperty[];
  // The type recognized e-invoices without a type get (P103-S2, ADR 0280);
  // at most one document type has it.
  einvoice_default?: boolean;
  // When documents of the type go to the TR-ESOR middleware (P104-S2,
  // ADR 0279) - document types only.
  preservation?: PreservationMode;
  // P109-S6 (ADR 0293), folder types only: a new file names an Aktenplan unit.
  requires_aktenplan_unit?: boolean;
  // Enforced filing structure, parent side (P91-S2a, ADR 0255) - folder
  // classes only. `null` lists are open; a list admits only these typed
  // children.
  allowed_child_folder_types?: string[] | null;
  allowed_document_types?: string[] | null;
  default_child_folder_type?: string | null;
  default_document_type?: string | null;
  children_from_template_only?: boolean;
}

export interface StructureFields {
  allowedChildFolderTypes: string[] | null;
  allowedDocumentTypes: string[] | null;
  defaultChildFolderType: string | null;
  defaultDocumentType: string | null;
  childrenFromTemplateOnly: boolean;
}

function structurePayload(fields: StructureFields | undefined): Record<string, unknown> {
  if (!fields) return {};
  return {
    allowed_child_folder_types: fields.allowedChildFolderTypes,
    allowed_document_types: fields.allowedDocumentTypes,
    default_child_folder_type: fields.defaultChildFolderType,
    default_document_type: fields.defaultDocumentType,
    children_from_template_only: fields.childrenFromTemplateOnly,
  };
}

export type MetadataSource =
  | "title"
  | "subject"
  | "author"
  | "keywords"
  | "description"
  | "category"
  | "language"
  | "created"
  | "modified"
  | "last_modified_by"
  | "application"
  // E-invoices (P103-S2, ADR 0280): fields of a recognized XRechnung or
  // ZUGFeRD/Factur-X invoice.
  | EinvoiceSource;
export type EinvoiceSource =
  | "einvoice.number"
  | "einvoice.issue_date"
  | "einvoice.due_date"
  | "einvoice.kind"
  | "einvoice.format"
  | "einvoice.currency"
  | "einvoice.seller_name"
  | "einvoice.seller_vat_id"
  | "einvoice.buyer_name"
  | "einvoice.buyer_reference"
  | "einvoice.order_reference"
  | "einvoice.net_amount"
  | "einvoice.tax_amount"
  | "einvoice.gross_amount"
  | "einvoice.payable_amount"
  | "einvoice.iban"
  | "einvoice.payment_reference";
export type MetadataOverwritePolicy = "if_empty" | "always";

// A system field or `attr:<attribute>`, and the property name in the file
// (empty: `OGDoc.<label>`), P108-S7.
export type OfficeSystemField =
  | "title"
  | "kennzeichen"
  | "aktenzeichen"
  | "vorgangsnummer"
  | "version"
  | "author"
  | "status";

export interface OfficeProperty {
  field: string;
  property?: string;
}

export interface MetadataMapping {
  source: MetadataSource;
  attribute: string;
  overwrite: MetadataOverwritePolicy;
}

export interface StatusTransitionRule {
  from: string;
  to: string;
  requiredAttributes?: string[];
}

// The four common German classified-information levels (14.2, P17-S2) -
// taken verbatim from the concept text, see
// object-type-service.schemas.ClassificationLevel.
export type ClassificationLevel = "VS-NfD" | "VS-VERTRAULICH" | "GEHEIM" | "STRENG GEHEIM";

export async function listObjectTypes(token: string): Promise<ObjectType[]> {
  const response = await request("object-type-service", "object-types", {}, token);
  return response.json();
}

export async function createObjectType(
  token: string,
  params: {
    name: string;
    appliesTo: "document" | "folder";
    attributes: ObjectTypeAttribute[];
    namingConstraints: Record<string, unknown> | null;
    conditions: Array<Record<string, unknown>>;
    statusTransitions: StatusTransitionRule[];
    allowedParentTypes: string[] | null;
    icon: string | null;
    kennzeichenFormat: string | null;
    kennzeichenDisplayOverride: boolean | null;
    requiredSignatureLevel: "ses" | "aes" | "qes" | null;
    defaultRetentionDays: number | null;
    deletionReasonRequiredOverride: boolean | null;
    defaultArchiveAfterDays: number | null;
    archiveEncryptionEnabled: boolean;
    classificationLevel: ClassificationLevel | null;
    metadataMappings?: MetadataMapping[];
    officeProperties?: OfficeProperty[];
    einvoiceDefault?: boolean;
    preservation?: PreservationMode;
    requiresAktenplanUnit?: boolean;
    structure?: StructureFields;
  }
): Promise<ObjectType> {
  const response = await request(
    "object-type-service",
    "object-types",
    jsonInit({
      ...structurePayload(params.structure),
      requires_aktenplan_unit: params.requiresAktenplanUnit ?? false,
      metadata_mappings: params.metadataMappings ?? [],
      office_properties: params.officeProperties ?? [],
      einvoice_default: params.einvoiceDefault ?? false,
      preservation: params.preservation ?? "off",
      name: params.name,
      applies_to: params.appliesTo,
      attributes: params.attributes,
      naming_constraints: params.namingConstraints,
      conditions: params.conditions,
      status_transitions: params.statusTransitions,
      allowed_parent_types: params.allowedParentTypes,
      icon: params.icon,
      kennzeichen_format: params.kennzeichenFormat,
      kennzeichen_display_override: params.kennzeichenDisplayOverride,
      required_signature_level: params.requiredSignatureLevel,
      default_retention_days: params.defaultRetentionDays,
      deletion_reason_required_override: params.deletionReasonRequiredOverride,
      default_archive_after_days: params.defaultArchiveAfterDays,
      archive_encryption_enabled: params.archiveEncryptionEnabled,
      classification_level: params.classificationLevel,
    }),
    token
  );
  return response.json();
}

// Deliberately no `name`/`appliesTo` in the payload - both are immutable
// server-side after creation (see object-type-service). The update is a
// full replacement: every rule field must be sent, or the server resets it
// to its default. Since P88-S3 the rules are edited in the guided UI
// (`ObjectTypeRules`); `statusTransitions` was missing here before, so
// every save from this editor silently wiped them.
export async function updateObjectType(
  token: string,
  objectTypeId: number,
  params: {
    attributes: ObjectTypeAttribute[];
    namingConstraints: Record<string, unknown> | null;
    conditions: Array<Record<string, unknown>>;
    statusTransitions: StatusTransitionRule[];
    allowedParentTypes: string[] | null;
    icon: string | null;
    kennzeichenFormat: string | null;
    kennzeichenDisplayOverride: boolean | null;
    requiredSignatureLevel: "ses" | "aes" | "qes" | null;
    defaultRetentionDays: number | null;
    deletionReasonRequiredOverride: boolean | null;
    defaultArchiveAfterDays: number | null;
    archiveEncryptionEnabled: boolean;
    classificationLevel: ClassificationLevel | null;
    // Unlike the fields above, omitting this keeps the stored mappings
    // (the server treats a missing `metadata_mappings` as "unchanged").
    metadataMappings?: MetadataMapping[];
    officeProperties?: OfficeProperty[];
    einvoiceDefault?: boolean;
    // Left out = unchanged on the server, like `einvoiceDefault` (P104-S2).
    preservation?: PreservationMode;
    // P109-S6: left out = unchanged on the server.
    requiresAktenplanUnit?: boolean;
    // Like the mappings, left out = unchanged on the server (P91-S2a).
    structure?: StructureFields;
  }
): Promise<ObjectType> {
  const response = await request(
    "object-type-service",
    `object-types/${objectTypeId}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...structurePayload(params.structure),
        ...(params.metadataMappings !== undefined ? { metadata_mappings: params.metadataMappings } : {}),
        ...(params.officeProperties !== undefined ? { office_properties: params.officeProperties } : {}),
        ...(params.einvoiceDefault !== undefined ? { einvoice_default: params.einvoiceDefault } : {}),
        ...(params.preservation !== undefined ? { preservation: params.preservation } : {}),
        ...(params.requiresAktenplanUnit !== undefined
          ? { requires_aktenplan_unit: params.requiresAktenplanUnit }
          : {}),
        attributes: params.attributes,
        naming_constraints: params.namingConstraints,
        conditions: params.conditions,
        status_transitions: params.statusTransitions,
        allowed_parent_types: params.allowedParentTypes,
        icon: params.icon,
        kennzeichen_format: params.kennzeichenFormat,
        kennzeichen_display_override: params.kennzeichenDisplayOverride,
        required_signature_level: params.requiredSignatureLevel,
        default_retention_days: params.defaultRetentionDays,
        deletion_reason_required_override: params.deletionReasonRequiredOverride,
        default_archive_after_days: params.defaultArchiveAfterDays,
        archive_encryption_enabled: params.archiveEncryptionEnabled,
        classification_level: params.classificationLevel,
      }),
    },
    token
  );
  return response.json();
}

export async function deleteObjectType(token: string, objectTypeId: number): Promise<void> {
  await request(
    "object-type-service",
    `object-types/${objectTypeId}`,
    { method: "DELETE" },
    token
  );
}

// Form layouts (2.2b, since P5b-S2, ADR 0014) - `is_custom: false` means
// "generated smart layout, not saved", `true` means "explicit override
// saved via PUT".
export type LayoutPurpose = "display" | "search" | "upload";

export interface LayoutField {
  attribute: string;
  label: string;
  required: boolean;
}

export interface LayoutRow {
  columns: LayoutField[];
}

export interface LayoutData {
  rows: LayoutRow[];
  responsive_breakpoint_px: number;
  is_custom: boolean;
}

export async function getObjectTypeLayout(
  token: string,
  objectTypeId: number,
  purpose: LayoutPurpose
): Promise<LayoutData> {
  const response = await request(
    "object-type-service",
    `object-types/${objectTypeId}/layouts/${purpose}`,
    {},
    token
  );
  return response.json();
}

export async function putObjectTypeLayout(
  token: string,
  objectTypeId: number,
  purpose: LayoutPurpose,
  payload: { rows: LayoutRow[]; responsiveBreakpointPx: number }
): Promise<LayoutData> {
  const response = await request(
    "object-type-service",
    `object-types/${objectTypeId}/layouts/${purpose}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        rows: payload.rows,
        responsive_breakpoint_px: payload.responsiveBreakpointPx,
      }),
    },
    token
  );
  return response.json();
}

export async function resetObjectTypeLayout(
  token: string,
  objectTypeId: number,
  purpose: LayoutPurpose
): Promise<void> {
  await request(
    "object-type-service",
    `object-types/${objectTypeId}/layouts/${purpose}`,
    { method: "DELETE" },
    token
  );
}

export interface OcrConfig {
  max_word_count: number | null;
  batch_size: number;
  allowed_content_types: string[];
  updated_at: string;
}

// ocrEnabled itself is deliberately not a field here - it is a Docker
// Compose profile opt-out (ADR 0016, P5b-S5), not a runtime setting of the
// service. If ocr-service isn't deployed, this call fails with a connection
// error - `OcrSettings.tsx` then displays that as "unreachable" instead of
// a value.
export async function getOcrConfig(token: string): Promise<OcrConfig> {
  const response = await request("ocr-service", "config", {}, token);
  return response.json();
}

export async function updateOcrConfig(
  token: string,
  payload: { maxWordCount: number | null; batchSize: number; allowedContentTypes: string[] }
): Promise<OcrConfig> {
  const response = await request(
    "ocr-service",
    "config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        max_word_count: payload.maxWordCount,
        batch_size: payload.batchSize,
        allowed_content_types: payload.allowedContentTypes,
      }),
    },
    token
  );
  return response.json();
}

export interface UploadConfig {
  allowed_content_types: string[];
  updated_at: string;
}

// Analogous to getOcrConfig/updateOcrConfig - Document Service, not OCR
// Service (P5d-S1, format whitelist instead of OCR filter list).
export async function getUploadConfig(token: string): Promise<UploadConfig> {
  const response = await request("document-service", "upload-config", {}, token);
  return response.json();
}

export async function updateUploadConfig(
  token: string,
  payload: { allowedContentTypes: string[] }
): Promise<UploadConfig> {
  const response = await request(
    "document-service",
    "upload-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ allowed_content_types: payload.allowedContentTypes }),
    },
    token
  );
  return response.json();
}

// Retention/legal hold/forced deletion (5.2/5.2a, since P7-S1) - same
// get/update pattern as UploadConfig above, also document-service.
export interface RetentionConfig {
  deletion_reason_required: boolean;
  reminder_lead_days: number | null;
  // Admin-curated suggestions for the free-text `reason` field on
  // `PUT .../retention` (post-roadmap phase 31 session 1, ADR 0112) - a UX
  // convenience only, the backend still accepts any non-empty string.
  deletion_reason_catalog: string[];
  updated_at: string;
}

export async function getRetentionConfig(token: string): Promise<RetentionConfig> {
  const response = await request("document-service", "retention-config", {}, token);
  return response.json();
}

export async function updateRetentionConfig(
  token: string,
  payload: {
    deletionReasonRequired: boolean;
    reminderLeadDays: number | null;
    deletionReasonCatalog: string[];
  }
): Promise<RetentionConfig> {
  const response = await request(
    "document-service",
    "retention-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        deletion_reason_required: payload.deletionReasonRequired,
        reminder_lead_days: payload.reminderLeadDays,
        deletion_reason_catalog: payload.deletionReasonCatalog,
      }),
    },
    token
  );
  return response.json();
}

// PDF export configuration (Post-Roadmap Phase 28, ADR 0107) plus output
// stamping (Post-Roadmap Phase 31 Session 6, ADR 0117) - same singleton
// get/update pattern as OcrConfig/UploadConfig, also document-service.
// Deliberately ungated (no `requiresCapability`) - matches the backend,
// which checks no `X-DMS-Principal` header on either endpoint, the same
// posture as retention-config/upload-config.
export type ExportHistoryPosition = "before" | "after";
export type ExportStampType = "text" | "qr" | "barcode";
export type ExportStampPosition =
  | "diagonal-center"
  | "top-left"
  | "top-right"
  | "bottom-left"
  | "bottom-right";

export interface ExportConfig {
  history_position: ExportHistoryPosition;
  stamp_enabled: boolean;
  stamp_type: ExportStampType;
  stamp_value_template: string;
  stamp_position: ExportStampPosition;
  updated_at: string;
}

export async function getExportConfig(token: string): Promise<ExportConfig> {
  const response = await request("document-service", "export-config", {}, token);
  return response.json();
}

export async function updateExportConfig(
  token: string,
  payload: {
    historyPosition: ExportHistoryPosition;
    stampEnabled: boolean;
    stampType: ExportStampType;
    stampValueTemplate: string;
    stampPosition: ExportStampPosition;
  }
): Promise<ExportConfig> {
  const response = await request(
    "document-service",
    "export-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        history_position: payload.historyPosition,
        stamp_enabled: payload.stampEnabled,
        stamp_type: payload.stampType,
        stamp_value_template: payload.stampValueTemplate,
        stamp_position: payload.stampPosition,
      }),
    },
    token
  );
  return response.json();
}

export interface TrashConfig {
  restore_period_days: number;
  updated_at: string;
}

export async function getTrashConfig(token: string): Promise<TrashConfig> {
  const response = await request("document-service", "trash-config", {}, token);
  return response.json();
}

export async function updateTrashConfig(
  token: string,
  payload: { restorePeriodDays: number }
): Promise<TrashConfig> {
  const response = await request(
    "document-service",
    "trash-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ restore_period_days: payload.restorePeriodDays }),
    },
    token
  );
  return response.json();
}

export interface DeletionRegisterEntry {
  id: string;
  document_id: string;
  // "manual_purge" since P15-S1 (missing from this type until P89-S2).
  trigger: "forced_deletion" | "trash_expiry" | "manual_purge";
  reason: string | null;
  triggered_by: string | null;
  occurred_at: string;
}

export async function listDeletionRegister(token: string): Promise<DeletionRegisterEntry[]> {
  const response = await request("document-service", "deletion-register", {}, token);
  return response.json();
}

// Retention/legal hold/forced deletion for folders (5.2/5.2a, since
// P7-S1b) - separate, independently configurable configs (not the same
// rows as document-service, see docs/services/folder-service.md).
export async function getFolderRetentionConfig(token: string): Promise<RetentionConfig> {
  const response = await request("folder-service", "retention-config", {}, token);
  return response.json();
}

export async function updateFolderRetentionConfig(
  token: string,
  payload: {
    deletionReasonRequired: boolean;
    reminderLeadDays: number | null;
    deletionReasonCatalog: string[];
  }
): Promise<RetentionConfig> {
  const response = await request(
    "folder-service",
    "retention-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        deletion_reason_required: payload.deletionReasonRequired,
        reminder_lead_days: payload.reminderLeadDays,
        deletion_reason_catalog: payload.deletionReasonCatalog,
      }),
    },
    token
  );
  return response.json();
}

export async function getFolderTrashConfig(token: string): Promise<TrashConfig> {
  const response = await request("folder-service", "trash-config", {}, token);
  return response.json();
}

export async function updateFolderTrashConfig(
  token: string,
  payload: { restorePeriodDays: number }
): Promise<TrashConfig> {
  const response = await request(
    "folder-service",
    "trash-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ restore_period_days: payload.restorePeriodDays }),
    },
    token
  );
  return response.json();
}

export interface FolderDeletionRegisterEntry {
  id: string;
  folder_id: string;
  trigger: "forced_deletion" | "trash_expiry";
  reason: string | null;
  triggered_by: string | null;
  occurred_at: string;
}

export async function listFolderDeletionRegister(
  token: string
): Promise<FolderDeletionRegisterEntry[]> {
  const response = await request("folder-service", "deletion-register", {}, token);
  return response.json();
}

// Deletion register for cases (P89-S2): case-service's own register.
export interface CaseDeletionRegisterEntry {
  id: string;
  case_id: string;
  vorgangsnummer: string | null;
  trigger: "retention_expiry" | "restore_reconciliation";
  mode: "tombstone" | "deleted";
  document_reference_count: number;
  reason: string | null;
  triggered_by: string | null;
  occurred_at: string;
}

export async function listCaseDeletionRegister(
  token: string
): Promise<CaseDeletionRegisterEntry[]> {
  const response = await request("case-service", "deletion-register", {}, token);
  return response.json();
}

export interface KennzeichenConfig {
  show_before_filename: boolean;
  updated_at: string;
}

// Global display default of the reference number generator (2.2, since
// P5e-S3) - lives in the Object Type Service, not the Document Service,
// since the per-object-type override
// (`ObjectType.kennzeichen_display_override`) already lives there too.
export async function getKennzeichenConfig(token: string): Promise<KennzeichenConfig> {
  const response = await request("object-type-service", "kennzeichen-config", {}, token);
  return response.json();
}

export async function updateKennzeichenConfig(
  token: string,
  payload: { showBeforeFilename: boolean }
): Promise<KennzeichenConfig> {
  const response = await request(
    "object-type-service",
    "kennzeichen-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ show_before_filename: payload.showBeforeFilename }),
    },
    token
  );
  return response.json();
}

export interface GuardConfig {
  allow_degraded_start: boolean;
  updated_at: string;
}

export async function getGuardConfig(token: string): Promise<GuardConfig> {
  const response = await request("storage-service", "guard-config", {}, token);
  return response.json();
}

export async function updateGuardConfig(
  token: string,
  allowDegradedStart: boolean
): Promise<GuardConfig> {
  const response = await request(
    "storage-service",
    "guard-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ allow_degraded_start: allowDegradedStart }),
    },
    token
  );
  return response.json();
}

export interface GuardStatusEntry {
  target_id: string;
  device_id: string | null;
  verified_at: string | null;
  pending_copies: number;
  // Retention/WORM (5.1/5.2a, since P7-S1). Live-editable via
  // `updateTargetConfig()` since Post-Roadmap Phase 22 Session 7 (ADR 0092).
  object_lock_mode: "governance" | null;
  role: "archive" | null;
  // Decommissioning (Phase 40 Session 1) - excludes the target from
  // replication, then cleans up its object_copy rows.
  decommissioned: boolean;
}

export async function getGuardStatus(token: string): Promise<GuardStatusEntry[]> {
  const response = await request("storage-service", "guard-status", {}, token);
  return response.json();
}

// Envelope encryption of the stored documents (P105-S58/S59, ADR 0289
// Decision 3): progress per target, and a time-boxed run that encrypts
// existing objects and rotates copies under an older master key.
export interface EncryptionTargetStatus {
  target: string;
  role: "regular" | "archive";
  total: number;
  current: number;
  older: number;
  plaintext: number;
  percent: number;
}

export interface EncryptionStatus {
  enabled: boolean;
  current_key: string | null;
  configured_keys: string[];
  targets: EncryptionTargetStatus[];
  plaintext: number;
  to_rewrap: number;
  percent: number;
  missing_keys: string[];
  unused_keys: string[];
}

export interface EncryptionRunResult {
  encrypted: number;
  rewrapped: number;
  recorded: number;
  failed: number;
  errors: { object_key: string; backend_id: string; error: string }[];
  more: boolean;
  seconds: number;
}

export async function getEncryptionStatus(token: string): Promise<EncryptionStatus> {
  const response = await request("storage-service", "encryption/status", {}, token);
  return response.json();
}

export async function runEncryption(
  token: string,
  params: { target?: string; maxSeconds?: number } = {}
): Promise<EncryptionRunResult> {
  const query = new URLSearchParams({ limit: "200", max_seconds: String(params.maxSeconds ?? 60) });
  if (params.target) query.set("target", params.target);
  const response = await request(
    "storage-service",
    `encryption/process-pending?${query.toString()}`,
    { method: "POST" },
    token
  );
  return response.json();
}

// The search index's full reindex (P107-S1, ADR 0291), `admin.monitoring`.
export interface ReindexRun {
  id: string;
  state: "queued" | "running" | "completed" | "failed";
  phase: "documents" | "references";
  started_by: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  documents_done: number;
  documents_failed: number;
  renditions_requested: number;
  references_done: number;
  error: string | null;
}

export async function listReindexRuns(token: string): Promise<ReindexRun[]> {
  const response = await request("search-service", "reindex", {}, token);
  return response.json();
}

export async function startReindex(token: string): Promise<ReindexRun> {
  const response = await request("search-service", "reindex", { method: "POST" }, token);
  return response.json();
}

export async function reidentifyTarget(token: string, targetId: string): Promise<GuardStatusEntry> {
  const response = await request(
    "storage-service",
    `guard-status/${encodeURIComponent(targetId)}/reidentify`,
    { method: "POST" },
    token
  );
  return response.json();
}

// Target metadata (Post-Roadmap Phase 22 Session 7, ADR 0092) - ONLY
// `object_lock_mode`/`role` per already-configured target, takes effect
// without restarting the Storage Service. The target set itself
// (credentials/structure) remains env-var-only, see ADR 0091/0092
// "Rationale".
export async function updateTargetConfig(
  token: string,
  targetId: string,
  params: {
    objectLockMode: "governance" | null;
    role: "archive" | null;
    decommissioned?: boolean;
  }
): Promise<GuardStatusEntry> {
  const response = await request(
    "storage-service",
    `guard-status/${encodeURIComponent(targetId)}/config`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        object_lock_mode: params.objectLockMode,
        role: params.role,
        decommissioned: params.decommissioned ?? false,
      }),
    },
    token
  );
  return response.json();
}

// Operational parameters (Post-Roadmap Phase 22 Session 6, ADR 0091) -
// unlike the target set itself (credentials, deliberately remains
// env-var-only), these contain no secrets, so they're live-editable, taking
// effect without restarting the Storage Service.
export interface OperationalConfig {
  write_strategy: "quorum" | "primary_async";
  quorum_count: number;
  max_replication_attempts: number;
  updated_at: string;
}

export async function getOperationalConfig(token: string): Promise<OperationalConfig> {
  const response = await request("storage-service", "operational-config", {}, token);
  return response.json();
}

export async function updateOperationalConfig(
  token: string,
  params: { writeStrategy: "quorum" | "primary_async"; quorumCount: number; maxReplicationAttempts: number }
): Promise<OperationalConfig> {
  const response = await request(
    "storage-service",
    "operational-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        write_strategy: params.writeStrategy,
        quorum_count: params.quorumCount,
        max_replication_attempts: params.maxReplicationAttempts,
      }),
    },
    token
  );
  return response.json();
}

// Signature connector levels (Post-Roadmap Phase 22 Session 6, ADR 0091) -
// `id`/`type` are structurally fixed (`Settings.signature_providers`), only
// `levels` is admin-editable, taking effect without restarting the
// Signature Service.
export interface SignatureProviderStatus {
  id: string;
  type: "internal" | "qtsp";
  levels: ("ses" | "aes" | "qes")[];
}

export async function getSignatureConfig(token: string): Promise<SignatureProviderStatus[]> {
  const response = await request("signature-service", "signature-config", {}, token);
  return response.json();
}

export async function updateSignatureConfig(
  token: string,
  entries: { id: string; levels: string[] }[]
): Promise<SignatureProviderStatus[]> {
  const response = await request(
    "signature-service",
    "signature-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(entries),
    },
    token
  );
  return response.json();
}

// PAdES-B-LTA archive-timestamp-chain re-timestamping poll loop (3.10,
// ADR 0155) - admin visibility only (P71-S4). No manual-trigger endpoint:
// ADR 0155 already explicitly decided against one, citing document-
// service's own retention poll loop as the established "no manual
// trigger" precedent - this session found no new justification to
// reopen that decision.
export interface SignatureDueForRetimestamp {
  id: number;
  document_id: string;
  version_number: number;
  level: "ses" | "aes" | "qes";
  connector_id: string;
  signer_display_name: string;
  signed_at: string;
  last_timestamped_at: string | null;
}

export async function listSignaturesDueForRetimestamp(
  token: string
): Promise<SignatureDueForRetimestamp[]> {
  const response = await request(
    "signature-service",
    "signatures/due-for-retimestamp",
    {},
    token
  );
  return response.json();
}

export interface ServiceInstance {
  instance_id: string;
  service_type: string;
  version: string;
  address: string;
  healthy: boolean;
  registered_at: string;
  last_heartbeat_at: string;
  status?: "active" | "draining";
}

export async function listServiceInstances(token: string): Promise<ServiceInstance[]> {
  const response = await request("registry-service", "instances", {}, token);
  return response.json();
}

// Expected replicas per service type (P87-S3, ADR 0241). Reading is open
// like `GET /instances`; setting, resetting and forgetting need
// `admin.monitoring`.
export type ReplicaState = "ok" | "under" | "vanished" | "over" | "unmonitored";

export interface ReplicaType {
  service_type: string;
  expected_min: number | null;
  expected_max: number | null;
  source: "admin" | "default" | "none";
  reachable: number;
  draining: number;
  unreachable: number;
  state: ReplicaState;
  since: string | null;
  pending_state: ReplicaState | null;
}

export async function listReplicas(token: string): Promise<ReplicaType[]> {
  const response = await request("registry-service", "replicas", {}, token);
  return response.json();
}

export async function setExpectedReplicas(
  token: string,
  serviceType: string,
  expectation: { min_replicas: number; max_replicas: number | null }
): Promise<ReplicaType> {
  const response = await request(
    "registry-service",
    `replicas/${encodeURIComponent(serviceType)}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(expectation),
    },
    token
  );
  return response.json();
}

export async function resetExpectedReplicas(token: string, serviceType: string): Promise<void> {
  await request(
    "registry-service",
    `replicas/${encodeURIComponent(serviceType)}`,
    { method: "DELETE" },
    token
  );
}

// Monitoring sensors (P88-S2/S2c, ADR 0243): the catalog every running
// service declares, and the activation config. An override key is a sensor
// name, `group:<group>` or `cost:<1-5>`; the most specific one wins, then
// the global default (or "off" for a sensor declared off by default).
// Writes need `admin.monitoring`.
// A level from 1 (very cheap) to 5 (very expensive), P88-S2c.
export type SensorCost = 1 | 2 | 3 | 4 | 5;
export type SensorSource = "sensor" | "group" | "cost" | "global" | "default";

export interface Sensor {
  name: string;
  group: string;
  cost: SensorCost;
  description: string;
  service_types: string[];
  active: boolean;
  // Off unless an override switches it on (expensive breakdowns, probes).
  default_enabled: boolean;
  source: SensorSource;
}

export interface SensorConfig {
  global_default: boolean;
  overrides: Record<string, boolean>;
  // P94-S1 (ADR 0250): share of new traces that are recorded.
  tracing_sampling_ratio?: number | null;
}

// Distributed tracing (P94-S1, ADR 0250): the sampling ratio every service
// picks up with its sensor-configuration poll. Writes need `admin.monitoring`.
export interface TracingConfig {
  sampling_ratio: number;
  updated_by: string | null;
  updated_at: string | null;
  tracing_enabled: boolean;
}

export async function getTracingConfig(token: string): Promise<TracingConfig> {
  const response = await request("monitoring-service", "tracing-config", {}, token);
  return response.json();
}

export async function setTracingSamplingRatio(token: string, ratio: number): Promise<TracingConfig> {
  const response = await request(
    "monitoring-service",
    "tracing-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sampling_ratio: ratio }),
    },
    token
  );
  return response.json();
}

// Software components (P100-S1, ADR 0271): which libraries run where, from
// the running instances and the frontends' files. `admin.monitoring`.
export interface ComponentSummary {
  service: string;
  kind: "service" | "frontend";
  instances: number;
  component_count: number;
  ecosystems: Record<string, number>;
  replicas_consistent: boolean;
  matches_image: boolean | null;
  image_created: string | null;
  error: string | null;
}

export interface ComponentRow {
  service?: string;
  name: string;
  version: string;
  ecosystem: string;
  purl: string | null;
  own?: boolean;
}

export interface ServiceComponents extends ComponentSummary {
  components: ComponentRow[];
}

export async function listComponentSummaries(token: string, refresh = false): Promise<ComponentSummary[]> {
  const response = await request("monitoring-service", `components${refresh ? "?refresh=true" : ""}`, {}, token);
  return response.json();
}

export async function getServiceComponents(token: string, service: string): Promise<ServiceComponents> {
  const response = await request("monitoring-service", `components/${encodeURIComponent(service)}`, {}, token);
  return response.json();
}

export async function searchComponents(token: string, query: string): Promise<ComponentRow[]> {
  const response = await request("monitoring-service", `components/search?q=${encodeURIComponent(query)}`, {}, token);
  return response.json();
}

export async function exportComponents(token: string, service?: string): Promise<Blob> {
  const query = service ? `?service=${encodeURIComponent(service)}` : "";
  const response = await request("monitoring-service", `components/export${query}`, {}, token);
  return response.blob();
}

// Vulnerability checks (P100-S2, ADR 0272): one CVE/GHSA id looked up live
// (only if the installation allows online lookups), an OSV record file, or a
// hand-entered package with its affected range - matched against the inventory.
export interface VulnerabilityDatabase {
  ecosystem: string;
  source_name: string;
  record_count: number;
  covered_count: number;
  imported_at: string;
  imported_by: string;
  data_as_of: string | null;
}

export interface VulnerabilityImport {
  id: string;
  status: "running" | "done" | "failed";
  source_name: string;
  started_at: string;
  finished_at: string | null;
  ecosystems: Record<string, number>;
  error: string | null;
}

export interface VulnerabilityConfig {
  online: boolean;
  source: string | null;
  // P100-S3: scanning the whole inventory and the offline database.
  scan_online?: boolean;
  scan_interval_hours?: number;
  databases?: VulnerabilityDatabase[];
  imports?: VulnerabilityImport[];
}

export interface ManualVulnerability {
  ecosystem: "PyPI" | "npm" | "Debian" | "Alpine";
  package: string;
  introduced?: string | null;
  fixed?: string | null;
  last_affected?: string | null;
  label?: string | null;
}

export type VulnerabilityCheckInput =
  | { id: string }
  | { record: Record<string, unknown> | Record<string, unknown>[] }
  | { manual: ManualVulnerability };

export interface VulnerabilityRecordSummary {
  id: string;
  aliases: string[];
  summary: string;
  severity: string | null;
  cvss: string[];
  published: string | null;
  packages: string[];
}

export interface VulnerabilityFinding {
  service: string;
  kind: string;
  component: string;
  version: string;
  ecosystem: string;
  record_id: string;
  affected: boolean;
  fixed_in: string | null;
  note: string | null;
}

export interface VulnerabilityCheckResult {
  query: string;
  source: string;
  records: VulnerabilityRecordSummary[];
  affected: VulnerabilityFinding[];
  not_affected: VulnerabilityFinding[];
  checked_services: number;
  checked_at: string;
  note?: string | null;
}

// Scanning the whole inventory (P100-S3, ADR 0272): online via an OSV batch
// query (its own switch), offline against an imported OSV database.
export type VulnerabilitySeverity = "critical" | "high" | "medium" | "low" | "unknown";

export interface VulnerabilityInstallation {
  service: string;
  kind: string;
  component: string;
  version: string;
  ecosystem: string;
  fixed_in: string | null;
}

export interface VulnerabilityEntry {
  id: string;
  aliases: string[];
  summary: string;
  severity: VulnerabilitySeverity;
  score: number | null;
  published: string | null;
  fixable: boolean;
  installations: VulnerabilityInstallation[];
  // P105-S63 (ADR 0289 Decision 6): the finding's fix deadline; null for a
  // finding the deadline history doesn't know (an old scan).
  deadline?: VulnerabilityDeadline | null;
}

export interface VulnerabilityDeadline {
  finding_id: string;
  severity: VulnerabilitySeverity;
  deadline_hours: number;
  status: "open" | "overdue" | "no_fix" | "resolved";
  first_seen_at: string;
  fix_seen_at: string | null;
  resolved_at: string | null;
  due_at: string | null;
  remaining_hours: number | null;
  age_hours: number;
  met?: boolean;
}

export interface VulnerabilityUncovered {
  ecosystem: string;
  name: string;
  reason: string;
  services: string[];
}

export interface VulnerabilityScanSummary {
  vulnerabilities: number;
  installations: number;
  fixable: number;
  by_severity: Record<VulnerabilitySeverity, { fixable: number; unfixed: number }>;
}

export interface VulnerabilityScan {
  id: string;
  status: "running" | "done" | "failed";
  source: "online" | "offline";
  trigger: "manual" | "schedule";
  actor: string;
  started_at: string;
  finished_at: string | null;
  error: string | null;
  summary: VulnerabilityScanSummary | null;
  checked_services: number;
  vulnerabilities?: VulnerabilityEntry[];
  uncovered?: VulnerabilityUncovered[];
  // P105-S63: the deadlines per severity (hours) and how many are overdue.
  deadline_hours?: Record<string, number>;
  overdue?: number;
}

export async function startVulnerabilityScan(
  token: string,
  source: "auto" | "online" | "offline" = "auto"
): Promise<{ id: string; source: string; status: string }> {
  const init: RequestInit = {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ source }),
  };
  return (await request("monitoring-service", "vulnerabilities/scan", init, token)).json();
}

export async function listVulnerabilityScans(token: string, limit = 10): Promise<VulnerabilityScan[]> {
  return (await request("monitoring-service", `vulnerabilities/scans?limit=${limit}`, {}, token)).json();
}

// The latest finished scan with its findings; null before the first one.
export async function getLatestVulnerabilityScan(token: string): Promise<VulnerabilityScan | null> {
  try {
    return (await request("monitoring-service", "vulnerabilities/scans/latest", {}, token)).json();
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

export async function getVulnerabilityScan(token: string, id: string): Promise<VulnerabilityScan> {
  return (await request("monitoring-service", `vulnerabilities/scans/${encodeURIComponent(id)}`, {}, token)).json();
}

// An OSV dump (all.zip) or a JSON record list; the import runs in the background.
export async function importVulnerabilityDatabase(
  token: string,
  file: Blob,
  sourceName: string
): Promise<{ id: string; status: string }> {
  const init: RequestInit = {
    method: "POST",
    headers: { "Content-Type": "application/octet-stream" },
    body: file,
  };
  const path = `vulnerabilities/database?source_name=${encodeURIComponent(sourceName)}`;
  return (await request("monitoring-service", path, init, token)).json();
}

export async function deleteVulnerabilityDatabase(token: string, ecosystem: string): Promise<void> {
  await request("monitoring-service", `vulnerabilities/database/${encodeURIComponent(ecosystem)}`, { method: "DELETE" }, token);
}

export async function getVulnerabilityConfig(token: string): Promise<VulnerabilityConfig> {
  return (await request("monitoring-service", "vulnerabilities/config", {}, token)).json();
}

export async function checkVulnerability(
  token: string,
  input: VulnerabilityCheckInput
): Promise<VulnerabilityCheckResult> {
  const init: RequestInit = {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  };
  return (await request("monitoring-service", "vulnerabilities/check", init, token)).json();
}

// Dead letters (P99-S2, ADR 0270): events a consumer gave up on after every
// delivery attempt. Everything needs `admin.monitoring` (payloads can hold
// personal data); replay and discard are audited, discard needs a reason.
export interface DeadLetter {
  seq: number;
  stream: string;
  consumer: string;
  subject: string;
  stream_seq: string;
  deliveries: number;
  error: string;
  failed_at: string;
  replayed_from: string | null;
  size: number;
}

export interface DeadLetterDetail extends DeadLetter {
  payload: string;
  payload_truncated: boolean;
}

export async function listDeadLetters(token: string): Promise<DeadLetter[]> {
  const response = await request("monitoring-service", "dead-letters", {}, token);
  return response.json();
}

export async function getDeadLetter(token: string, seq: number): Promise<DeadLetterDetail> {
  const response = await request("monitoring-service", `dead-letters/${seq}`, {}, token);
  return response.json();
}

export async function replayDeadLetter(token: string, seq: number, reason: string): Promise<DeadLetter> {
  const response = await request(
    "monitoring-service",
    `dead-letters/${seq}/replay`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reason }),
    },
    token
  );
  return response.json();
}

export async function discardDeadLetter(token: string, seq: number, reason: string): Promise<DeadLetter> {
  const response = await request(
    "monitoring-service",
    `dead-letters/${seq}?reason=${encodeURIComponent(reason)}`,
    { method: "DELETE" },
    token
  );
  return response.json();
}

// Central log levels (P97-S2, ADR 0267): global, per service, per logger.
// Every replica applies a change with its next poll (15 s); DEBUG always
// expires. Writes need `admin.monitoring`.
export interface LogLevelSetting {
  scope: string;
  service: string | null;
  logger: string | null;
  level: string;
  expires_at: string | null;
  updated_by: string;
  updated_at: string;
}

export interface EffectiveLogLevels {
  root_level: string | null;
  // `env` = the service's own DMS_LOG_LEVEL
  root_source: "service" | "global" | "env";
  loggers: Record<string, { level: string; source: "service" | "all" }>;
}

export interface LogLevelInstance {
  service: string;
  instance_id: string;
  root: string | null;
  loggers: Record<string, string>;
  // null: the instance doesn't report (older image) or the service is unknown.
  matches: boolean | null;
}

export interface LogLevels {
  settings: LogLevelSetting[];
  effective: Record<string, EffectiveLogLevels>;
  catalog: Record<string, string[]>;
  debug_default_minutes: number;
  debug_max_minutes: number;
  // P101-S4: what every instance runs with (heartbeat), and area names.
  instances?: LogLevelInstance[];
  labels?: Record<string, string>;
}

export interface LogLevelInput {
  service?: string | null;
  logger?: string | null;
  level: string;
  expires_in_minutes?: number | null;
}

export async function getLogLevels(token: string): Promise<LogLevels> {
  const response = await request("monitoring-service", "log-levels", {}, token);
  return response.json();
}

export async function setLogLevel(token: string, input: LogLevelInput): Promise<LogLevels> {
  const response = await request(
    "monitoring-service",
    "log-levels",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    },
    token
  );
  return response.json();
}

export async function resetLogLevel(
  token: string,
  service: string | null,
  logger: string | null
): Promise<LogLevels> {
  const params = new URLSearchParams();
  if (service) params.set("service", service);
  if (logger) params.set("logger", logger);
  const query = params.toString();
  const response = await request(
    "monitoring-service",
    query ? `log-levels?${query}` : "log-levels",
    { method: "DELETE" },
    token
  );
  return response.json();
}

export async function listSensors(token: string): Promise<Sensor[]> {
  const response = await request("monitoring-service", "sensors", {}, token);
  return response.json();
}

// Sensor alerting (P88-S5/S6, ADR 0245): rules with four thresholds and
// repeat counts, evaluated every minute by monitoring-service; downtime
// windows suppress the mail, not the evaluation. Writes need
// `admin.monitoring`, reads are open.
export type AlertLevel = "ok" | "warning" | "error" | "unknown";
export type AlertAggregation = "max" | "min" | "sum" | "avg" | "rate_per_minute";

export interface AlertRuleInput {
  name: string;
  sensor: string;
  label_filter: Record<string, string>;
  aggregation: AlertAggregation;
  min_error: number | null;
  min_warning: number | null;
  max_warning: number | null;
  max_error: number | null;
  warning_repeat: number;
  error_repeat: number;
  enabled: boolean;
  description: string | null;
}

export interface AlertRule extends AlertRuleInput {
  id: string;
  updated_at: string;
  updated_by: string | null;
  level: AlertLevel;
  value: number | null;
  since: string | null;
  evaluated_at: string | null;
  notified_level: AlertLevel | null;
  suppressed: boolean;
}

export interface AlertPreview {
  value: number | null;
  level: AlertLevel;
  series: { labels: Record<string, string>; value: number }[];
  reason: "no_samples" | "rate_needs_history" | null;
}

export interface DowntimeWindowInput {
  name: string;
  starts_at: string | null;
  ends_at: string | null;
  weekdays: number[] | null;
  daily_start: string | null;
  daily_end: string | null;
  rule_ids: string[] | null;
  enabled: boolean;
}

export interface DowntimeWindow extends DowntimeWindowInput {
  id: string;
  active: boolean;
  updated_at: string;
  updated_by: string | null;
}

const jsonBody = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export async function listAlertRules(token: string): Promise<AlertRule[]> {
  return (await request("monitoring-service", "alert-rules", {}, token)).json();
}

export async function createAlertRule(token: string, input: AlertRuleInput): Promise<AlertRule> {
  return (await request("monitoring-service", "alert-rules", jsonBody("POST", input), token)).json();
}

export async function updateAlertRule(token: string, id: string, input: AlertRuleInput): Promise<AlertRule> {
  return (
    await request("monitoring-service", `alert-rules/${encodeURIComponent(id)}`, jsonBody("PUT", input), token)
  ).json();
}

export async function deleteAlertRule(token: string, id: string): Promise<void> {
  await request("monitoring-service", `alert-rules/${encodeURIComponent(id)}`, { method: "DELETE" }, token);
}

export async function previewAlertRule(token: string, input: AlertRuleInput): Promise<AlertPreview> {
  return (await request("monitoring-service", "alert-rules/preview", jsonBody("POST", input), token)).json();
}

export async function listDowntimeWindows(token: string): Promise<DowntimeWindow[]> {
  return (await request("monitoring-service", "downtime-windows", {}, token)).json();
}

export async function saveDowntimeWindow(
  token: string,
  input: DowntimeWindowInput,
  id?: string
): Promise<DowntimeWindow> {
  const path = id ? `downtime-windows/${encodeURIComponent(id)}` : "downtime-windows";
  return (await request("monitoring-service", path, jsonBody(id ? "PUT" : "POST", input), token)).json();
}

export async function deleteDowntimeWindow(token: string, id: string): Promise<void> {
  await request("monitoring-service", `downtime-windows/${encodeURIComponent(id)}`, { method: "DELETE" }, token);
}

export async function getSensorConfig(token: string): Promise<SensorConfig> {
  const response = await request("monitoring-service", "sensor-config", {}, token);
  return response.json();
}

export async function setSensorGlobalDefault(token: string, enabled: boolean): Promise<SensorConfig> {
  const response = await request(
    "monitoring-service",
    "sensor-config/global",
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled }) },
    token
  );
  return response.json();
}

// `enabled: null` removes the override, so the next less specific setting applies.
export async function setSensorOverride(
  token: string,
  key: string,
  enabled: boolean | null
): Promise<SensorConfig> {
  const response = await request(
    "monitoring-service",
    `sensor-config/${encodeURIComponent(key)}`,
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled }) },
    token
  );
  return response.json();
}

export async function forgetServiceInstance(token: string, instanceId: string): Promise<void> {
  await request(
    "registry-service",
    `instances/${encodeURIComponent(instanceId)}/forget`,
    { method: "POST" },
    token
  );
}

// Superuser break-glass (4.6, P6-S5) - activation itself runs through the
// already-existing generic four-eyes principle mechanism of the Permission
// Service (P6-S4, ADR 0022), no separate approval system here.
export interface SuperuserStatus {
  active: boolean;
  expires_at: string | null;
  principal_id: string | null;
}

export async function getSuperuserStatus(token: string): Promise<SuperuserStatus> {
  const response = await request("auth-service", "superuser/status", {}, token);
  return response.json();
}

export interface ApprovalRequest {
  id: string;
  action_type: string;
  initiated_by: string;
  payload: Record<string, unknown>;
  status: string;
  approved_by: string | null;
  created_at: string;
}

export async function requestSuperuserActivation(
  token: string): Promise<ApprovalRequest> {
  const response = await request(
    "permission-service",
    "approval-requests",
    jsonInit({ action_type: "auth.superuser.activate", payload: {} }),
    token
  );
  return response.json();
}

export async function listPendingSuperuserActivations(token: string): Promise<ApprovalRequest[]> {
  const response = await request(
    "permission-service",
    "approval-requests?status=pending&action_type=auth.superuser.activate",
    {},
    token
  );
  return response.json();
}

export async function approveApprovalRequest(
  token: string,
  requestId: string): Promise<ApprovalRequest> {
  const response = await request(
    "permission-service",
    `approval-requests/${requestId}/approve`,
    jsonInit({}),
    token
  );
  return response.json();
}

// Reject counterpart (5.4/6.1, Post-Roadmap Phase 36 Session 3) - the Query
// Console's manipulation approvals were approve-only in the UI even though
// permission-service has always exposed a generic reject endpoint
// (docs/services/permission-service.md:46), same parity gap reviewer-ui's
// ApprovalList.tsx already closed for its own approval flow.
export async function rejectApprovalRequest(
  token: string,
  requestId: string,
  reason?: string
): Promise<ApprovalRequest> {
  const response = await request(
    "permission-service",
    `approval-requests/${requestId}/reject`,
    jsonInit({ reason: reason ?? null }),
    token
  );
  return response.json();
}

// Emergency shutdown (4.8, P6-S6) - triggering uses the same generic
// four-eyes principle mechanism as break-glass, but here with a direct
// execution path (see permission-service `POST /maintenance-mode/trigger`)
// if no four-eyes principle intermediate step is configured.
export interface MaintenanceMode {
  active: boolean;
  reason: string | null;
  triggered_by: string | null;
  activated_at: string | null;
  lifted_by: string | null;
  lifted_at: string | null;
}

export async function getMaintenanceStatus(token: string): Promise<MaintenanceMode> {
  const response = await request("permission-service", "maintenance-mode", {}, token);
  return response.json();
}

export interface MaintenanceModeActionResult {
  status: "activated" | "pending_approval";
  maintenance_mode: MaintenanceMode | null;
  approval_request_id: string | null;
}

export async function triggerMaintenanceMode(
  token: string,
  reason: string
): Promise<MaintenanceModeActionResult> {
  const response = await request(
    "permission-service",
    "maintenance-mode/trigger",
    jsonInit({ reason: reason || null }),
    token
  );
  return response.json();
}

export async function liftMaintenanceMode(
  token: string): Promise<MaintenanceMode> {
  const response = await request(
    "permission-service",
    "maintenance-mode/lift",
    jsonInit({}),
    token
  );
  return response.json();
}

// Standard reports (5.4a, since P7-S2b) - four report types, each with a
// JSON view + an export endpoint (CSV/PDF), plus schedulable delivery.
export interface DocumentVolumeEntry {
  period: string;
  folder_id: string | null;
  count: number;
}

export interface OpenWorkflowTaskEntry {
  instance_id: string;
  process_definition_id: string;
  business_key: string | null;
  task_id: string;
  task_name: string;
  lane: string | null;
}

export interface StorageUsageReportEntry {
  backend: string;
  object_count: number;
  total_size_bytes: number;
}

export interface UserActivityEntry {
  actor: string;
  event_type: string;
  count: number;
}

export type ReportFormat = "csv" | "pdf";
export type ReportFrequency = "daily" | "weekly" | "monthly";
export type ReportType =
  | "document_volume"
  | "open_workflow_tasks"
  | "storage_usage"
  | "user_activity";

export async function getDocumentVolumeReport(
  token: string,
  params: { since?: string; until?: string; folderId?: string; groupBy?: "day" | "week" | "month" }
): Promise<DocumentVolumeEntry[]> {
  const query = new URLSearchParams();
  if (params.since) query.set("since", params.since);
  if (params.until) query.set("until", params.until);
  if (params.folderId) query.set("folder_id", params.folderId);
  if (params.groupBy) query.set("group_by", params.groupBy);
  const response = await request(
    "reporting-service",
    `reports/document-volume?${query.toString()}`,
    {},
    token
  );
  return response.json();
}

export async function getOpenWorkflowTasksReport(token: string): Promise<OpenWorkflowTaskEntry[]> {
  const response = await request("reporting-service", "reports/open-workflow-tasks", {}, token);
  return response.json();
}

export async function getStorageUsageReport(token: string): Promise<StorageUsageReportEntry[]> {
  const response = await request("reporting-service", "reports/storage-usage", {}, token);
  return response.json();
}

export async function getUserActivityReport(
  token: string,
  params: { actor?: string; since?: string; until?: string }
): Promise<UserActivityEntry[]> {
  const query = new URLSearchParams();
  if (params.actor) query.set("actor", params.actor);
  if (params.since) query.set("since", params.since);
  if (params.until) query.set("until", params.until);
  const response = await request(
    "reporting-service",
    `reports/user-activity?${query.toString()}`,
    {},
    token
  );
  return response.json();
}

export async function exportReport(
  token: string,
  reportType: ReportType,
  format: ReportFormat,
  extraParams: Record<string, string | undefined> = {}
): Promise<Blob> {
  const path = reportType.replace(/_/g, "-");
  const query = new URLSearchParams({ format });
  for (const [key, value] of Object.entries(extraParams)) {
    if (value) query.set(key, value);
  }
  const response = await request(
    "reporting-service",
    `reports/${path}/export?${query.toString()}`,
    {},
    token
  );
  return response.blob();
}

export interface ReportSchedule {
  id: string;
  report_type: ReportType;
  format: ReportFormat;
  frequency: ReportFrequency;
  recipient_email: string;
  filters: Record<string, unknown>;
  next_run_at: string;
  last_run_at: string | null;
  // Visible failure status (Phase 53 Session 3) - `null` until the
  // schedule has ever actually run once, then "sent"/"failed".
  last_status: "sent" | "failed" | null;
  last_error: string | null;
  created_at: string;
}

export async function listReportSchedules(token: string): Promise<ReportSchedule[]> {
  const response = await request("reporting-service", "report-schedules", {}, token);
  return response.json();
}

export async function createReportSchedule(
  token: string,
  payload: {
    reportType: ReportType;
    format: ReportFormat;
    frequency: ReportFrequency;
    recipientEmail: string;
    filters?: Record<string, unknown>;
  }
): Promise<ReportSchedule> {
  const response = await request(
    "reporting-service",
    "report-schedules",
    jsonInit({
      report_type: payload.reportType,
      format: payload.format,
      frequency: payload.frequency,
      recipient_email: payload.recipientEmail,
      filters: payload.filters ?? {},
    }),
    token
  );
  return response.json();
}

export async function deleteReportSchedule(token: string, scheduleId: string): Promise<void> {
  await request(
    "reporting-service",
    `report-schedules/${encodeURIComponent(scheduleId)}`,
    { method: "DELETE" },
    token
  );
}

// Forensic trace (5.4b, since P7-S2c) - object-related tracking ("all
// actions by user X"/"all users on document Y") built on the P7-S2 audit
// filter API, second function of the reporting-service (5.4).
export type ForensicTraceCategory = "view" | "download" | "change" | "delete";

export interface ForensicTraceEntry {
  id: number;
  event_type: string;
  category: ForensicTraceCategory;
  occurred_at: string;
  service_name: string;
  subject: string | null;
  actor: string | null;
  payload: Record<string, unknown>;
}

export interface ForensicTraceResult {
  entries: ForensicTraceEntry[];
  anomalies: string[];
  // Row-level RBAC filtering transparency fields (5.4b, Post-Roadmap Phase 36
  // Session 3) - same "N of M visible" hint pattern already established for
  // QueryConsoleView's own QueryResult.
  total_before_filter: number;
  total_after_filter: number;
  superuser: boolean;
  // P101-S3b (ADR 0274): archived months the trace couldn't see.
  coverage?: AuditCoverage | null;
}

export interface ForensicTraceFilters {
  actor?: string;
  subject?: string;
  eventType?: string;
  category?: ForensicTraceCategory;
  since?: string;
  until?: string;
}

// The querying principal comes from the verified token (ADR 0240); the
// former `queried_by` parameter was ignored by the server and is gone (P86-S2).
function forensicTraceQuery(filters: ForensicTraceFilters): URLSearchParams {
  const query = new URLSearchParams();
  if (filters.actor) query.set("actor", filters.actor);
  if (filters.subject) query.set("subject", filters.subject);
  if (filters.eventType) query.set("event_type", filters.eventType);
  if (filters.category) query.set("category", filters.category);
  if (filters.since) query.set("since", filters.since);
  if (filters.until) query.set("until", filters.until);
  return query;
}

export async function getForensicTrace(
  token: string,
  filters: ForensicTraceFilters = {}
): Promise<ForensicTraceResult> {
  const query = forensicTraceQuery(filters);
  const response = await request(
    "reporting-service",
    `forensic-trace?${query.toString()}`,
    {},
    token
  );
  return response.json();
}

export async function exportForensicTrace(
  token: string,
  format: ReportFormat,
  filters: ForensicTraceFilters = {}
): Promise<Blob> {
  const query = forensicTraceQuery(filters);
  query.set("format", format);
  const response = await request(
    "reporting-service",
    `forensic-trace/export?${query.toString()}`,
    {},
    token
  );
  return response.blob();
}

// Audit depth for the forensic trace (5.4b, since P7-S2c) - base
// configuration + role overrides in document-service, controls whether
// document.viewed/document.downloaded are published at all.
export interface AuditTraceConfig {
  log_viewed: boolean;
  log_downloaded: boolean;
  updated_at: string;
}

export interface AuditTraceRoleOverride {
  role: string;
  log_viewed: boolean | null;
  log_downloaded: boolean | null;
  updated_at: string;
}

export async function getAuditTraceConfig(token: string): Promise<AuditTraceConfig> {
  const response = await request("document-service", "audit-trace-config", {}, token);
  return response.json();
}

export async function updateAuditTraceConfig(
  token: string,
  logViewed: boolean,
  logDownloaded: boolean
): Promise<AuditTraceConfig> {
  const response = await request(
    "document-service",
    "audit-trace-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ log_viewed: logViewed, log_downloaded: logDownloaded }),
    },
    token
  );
  return response.json();
}

export async function listAuditTraceRoleOverrides(
  token: string
): Promise<AuditTraceRoleOverride[]> {
  const response = await request("document-service", "audit-trace-role-overrides", {}, token);
  return response.json();
}

export async function putAuditTraceRoleOverride(
  token: string,
  role: string,
  logViewed: boolean | null,
  logDownloaded: boolean | null
): Promise<AuditTraceRoleOverride> {
  const response = await request(
    "document-service",
    `audit-trace-role-overrides/${encodeURIComponent(role)}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ log_viewed: logViewed, log_downloaded: logDownloaded }),
    },
    token
  );
  return response.json();
}

export async function deleteAuditTraceRoleOverride(token: string, role: string): Promise<void> {
  await request(
    "document-service",
    `audit-trace-role-overrides/${encodeURIComponent(role)}`,
    { method: "DELETE" },
    token
  );
}

// Archival & long-term retention (5.6, since P7-S3) - a pure
// status/retrieval view onto the transfer state machine maintained by
// archival-service (pending -> locked -> copied -> verified -> released ->
// dehydrated, + failed -> failed_permanent since Post-Roadmap Phase 20
// Session 2/7, ADR 0078).
export interface ArchivalTransfer {
  id: string;
  document_id: string;
  status: string;
  archive_format: string | null;
  encrypted: boolean;
  storage_object_key: string | null;
  checksum_sha256: string | null;
  error_message: string | null;
  attempts: number;
  next_retry_at: string | null;
  locked_at: string | null;
  copied_at: string | null;
  verified_at: string | null;
  released_at: string | null;
  dehydrated_at: string | null;
  rehydrated_at: string | null;
  created_at: string;
  updated_at: string;
}

export async function listArchivalTransfers(
  token: string,
  status?: string
): Promise<ArchivalTransfer[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  const response = await request("archival-service", `archival-transfers${query}`, {}, token);
  return response.json();
}

// Manual archival trigger (5.6, since Post-Roadmap Phase 22 Session 1) -
// sets `archive_after` to now on `document-service`, making the document
// due immediately instead of only after the object type deadline expires.
// This itself does NOT yet create an `ArchivalTransfer` row - that only
// happens on `archival-service`'s next poll tick (default hourly, see
// `docs/services/archival-service.md`), hence no immediate reload of the
// transfer table after the call.
export async function requestDocumentArchive(token: string, documentId: string): Promise<void> {
  await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/archive-request`,
    { method: "POST" },
    token
  );
}

// Retrieval (5.6) - requires `archive_retrieval_role` (default "dms-admin")
// in the X-DMS-Roles header, which the gateway sets from the access token,
// not this function itself.
export async function retrieveArchivalTransfer(
  token: string,
  transferId: string
): Promise<ArchivalTransfer> {
  const response = await request(
    "archival-service",
    `archival-transfers/${transferId}/retrieve`,
    { method: "POST" },
    token
  );
  return response.json();
}

// Manual restart of a permanently failed transfer (Post-Roadmap Phase 20
// Session 2/7, ADR 0078) - only meaningful for `failed_permanent` (`409`
// otherwise).
export async function retryArchivalTransfer(
  token: string,
  transferId: string
): Promise<ArchivalTransfer> {
  const response = await request(
    "archival-service",
    `archival-transfers/${transferId}/retry`,
    { method: "POST" },
    token
  );
  return response.json();
}

// XDOMEA archival for case files (5.6, since P7-S3b) - generates an
// archival message (XDOMEA 4.0.0) + packs the referenced document contents
// into a ZIP, no "dehydrated" status (the case holds no live content of
// its own) and no write-back retrieval, download only.
export interface CaseArchivalTransfer {
  id: string;
  case_id: string;
  status: string;
  encrypted: boolean;
  storage_object_key: string | null;
  checksum_sha256: string | null;
  error_message: string | null;
  attempts: number;
  next_retry_at: string | null;
  locked_at: string | null;
  packaged_at: string | null;
  verified_at: string | null;
  released_at: string | null;
  created_at: string;
  updated_at: string;
}

export async function listCaseArchivalTransfers(
  token: string,
  status?: string
): Promise<CaseArchivalTransfer[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  const response = await request(
    "archival-service",
    `case-archival-transfers${query}`,
    {},
    token
  );
  return response.json();
}

export async function downloadCaseArchivalPackage(
  token: string,
  transferId: string
): Promise<Blob> {
  const response = await request(
    "archival-service",
    `case-archival-transfers/${transferId}/package`,
    {},
    token
  );
  return response.blob();
}

export async function retryCaseArchivalTransfer(
  token: string,
  transferId: string
): Promise<CaseArchivalTransfer> {
  const response = await request(
    "archival-service",
    `case-archival-transfers/${transferId}/retry`,
    { method: "POST" },
    token
  );
  return response.json();
}

export interface CaseArchivalConfig {
  default_archive_after_days_closed: number | null;
  archive_encryption_enabled: boolean;
  // Destruction schedule (P89-S1/S2, ADR 0235): resolved per case when it is
  // archived. null = cases are kept indefinitely.
  default_retention_days_after_archived: number | null;
  default_full_deletion: boolean;
  updated_at: string;
}

export async function getCaseArchivalConfig(token: string): Promise<CaseArchivalConfig> {
  const response = await request("case-service", "case-archival-config", {}, token);
  return response.json();
}

export async function updateCaseArchivalConfig(
  token: string,
  defaultArchiveAfterDaysClosed: number | null,
  archiveEncryptionEnabled: boolean,
  destruction?: {
    defaultRetentionDaysAfterArchived: number | null;
    defaultFullDeletion: boolean;
  }
): Promise<CaseArchivalConfig> {
  // case-service writes the destruction fields only when they are sent.
  const body: Record<string, unknown> = {
    default_archive_after_days_closed: defaultArchiveAfterDaysClosed,
    archive_encryption_enabled: archiveEncryptionEnabled,
  };
  if (destruction) {
    body.default_retention_days_after_archived = destruction.defaultRetentionDaysAfterArchived;
    body.default_full_deletion = destruction.defaultFullDeletion;
  }
  const response = await request(
    "case-service",
    "case-archival-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
    token
  );
  return response.json();
}

// Case destruction pipeline (P89-S2, ADR 0235): archival-service's runs.
export type CaseDestructionStatus =
  | "pending"
  | "blocked"
  | "cancelled"
  | "destroyed"
  | "failed_permanent";

export interface CaseDestruction {
  id: string;
  case_id: string;
  status: CaseDestructionStatus;
  vorgangsnummer: string | null;
  mode: "tombstone" | "deleted" | null;
  document_reference_count: number | null;
  error_message: string | null;
  attempts: number;
  next_retry_at: string | null;
  destroyed_at: string | null;
  created_at: string;
  updated_at: string;
}

export async function listCaseDestructions(
  token: string,
  status?: string
): Promise<CaseDestruction[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  const response = await request("archival-service", `case-destructions${query}`, {}, token);
  return response.json();
}

export async function retryCaseDestruction(
  token: string,
  destructionId: string
): Promise<CaseDestruction> {
  const response = await request(
    "archival-service",
    `case-destructions/${destructionId}/retry`,
    { method: "POST" },
    token
  );
  return response.json();
}

// Processing failure visibility (Post-Roadmap Phase 20 Session 7) - a pure
// status/restart view onto `failed_permanent` records in three independent
// services (notification-/rendering-/ocr-service), analogous to
// `ArchivalTransfersView` above, but here as one shared new page instead of
// a page per service (same "small section instead of its own page"
// principle, applied here at the page level).
export interface Notification {
  id: string;
  channel: string;
  recipient: string;
  subject: string;
  body: string;
  status: string;
  error: string | null;
  attempts: number;
  next_retry_at: string | null;
  created_at: string;
  sent_at: string | null;
}

export async function listNotifications(
  token: string,
  status?: string
): Promise<Notification[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  const response = await request("notification-service", `notifications${query}`, {}, token);
  return response.json();
}

// Unlike the other three resilience services of this phase,
// notification-service has NO permission-service integration (ADR
// 0079/0081) - the retry endpoint is therefore without an RBAC gate, this
// function needs no additional capability handling.
export async function retryNotification(token: string, id: string): Promise<Notification> {
  const response = await request(
    "notification-service",
    `notifications/${id}/retry`,
    { method: "POST" },
    token
  );
  return response.json();
}

// Configurable email templates (post-roadmap phase 30, ADR 0111) - same
// "fixed catalog, no row = fallback to hardcoded default" shape as
// `ApprovalActionConfig` above, except the set of `use_case`s IS a fixed,
// known catalog here (`listEmailTemplateUseCases`), since `consumer.py`'s
// handlers are a closed set of branches, not an open-ended list of callers.
export interface EmailTemplate {
  id: number;
  use_case: string;
  recipient_domain_pattern: string | null;
  subject_template: string;
  body_template: string;
  updated_at: string;
}

export interface EmailTemplateUseCase {
  use_case: string;
  description: string;
  placeholders: string[];
}

export async function listEmailTemplateUseCases(token: string): Promise<EmailTemplateUseCase[]> {
  const response = await request("notification-service", "email-template-use-cases", {}, token);
  return response.json();
}

export async function listEmailTemplates(
  token: string,
  useCase?: string
): Promise<EmailTemplate[]> {
  const query = useCase ? `?use_case=${encodeURIComponent(useCase)}` : "";
  const response = await request("notification-service", `email-templates${query}`, {}, token);
  return response.json();
}

export async function putEmailTemplate(
  token: string,
  useCase: string,
  params: { recipientDomain: string | null; subjectTemplate: string; bodyTemplate: string }
): Promise<EmailTemplate> {
  const path = params.recipientDomain
    ? `email-templates/${encodeURIComponent(useCase)}/by-domain/${encodeURIComponent(params.recipientDomain)}`
    : `email-templates/${encodeURIComponent(useCase)}`;
  const response = await request(
    "notification-service",
    path,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        subject_template: params.subjectTemplate,
        body_template: params.bodyTemplate,
      }),
    },
    token
  );
  return response.json();
}

export async function deleteEmailTemplate(token: string, id: number): Promise<void> {
  await request("notification-service", `email-templates/${id}`, { method: "DELETE" }, token);
}

export interface Rendition {
  id: string;
  document_id: string;
  version_number: number;
  rendition_type: string;
  status: string;
  error_message: string | null;
  attempts: number;
  next_retry_at: string | null;
  created_at: string;
  updated_at: string;
}

export async function listRenditions(token: string, status?: string): Promise<Rendition[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  const response = await request("rendering-service", `renditions${query}`, {}, token);
  return response.json();
}

export async function retryRendition(token: string, id: string): Promise<Rendition> {
  const response = await request(
    "rendering-service",
    `renditions/${id}/retry`,
    { method: "POST" },
    token
  );
  return response.json();
}

// Federation Hub handovers (Phase 40 Session 3) - visibility into failed
// handovers on BOTH independent legs (`delivery_failed` = forward
// delivery to the target installation, `result_delivery_failed` = the
// hub's return-path delivery back to the origin installation, ADR 0081 +
// this session). A single `retryHandover()` call covers both - the
// endpoint itself dispatches on the handover's current status.
export interface Handover {
  id: string;
  from_installation_id: string;
  to_installation_id: string;
  process_type: string;
  status: string;
  attempts: number;
  next_retry_at: string | null;
  result_attempts: number;
  result_next_retry_at: string | null;
  created_at: string;
  delivered_at: string | null;
  completed_at: string | null;
}

export async function listHandovers(status?: string): Promise<Handover[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  const response = await federationHubRequest(`handovers${query}`);
  return response.json();
}

export async function retryHandover(id: string, operatorKey: string): Promise<Handover> {
  const response = await federationHubRequest(`handovers/${id}/retry`, {
    method: "POST",
    headers: { Authorization: `Bearer ${operatorKey}` },
  });
  return response.json();
}

// Fleet Management (P67-S1) - `fleet-management-service` has fully existed
// since Phase 54 Session 1 with real installation-provisioning CRUD, but no
// admin-ui ever called it (confirmed by three independent research agents
// during the Phase 65+ gap-analysis round) - `docs/services/
// fleet-management-service.md` itself said so explicitly. Deliberately a
// SEPARATE concept from `lib/installations.ts`'s `Installation` (which
// installation THIS browser logs into, Concept 8) - `ManagedInstallation`
// here is an entirely different thing: an installation the fleet OPERATOR
// remotely administers, with no login/RBAC of its own, gated only by the
// shared operator secret above.
export interface ManagedInstallation {
  id: string;
  display_name: string;
  gateway_base_url: string;
  created_at: string;
  updated_at: string;
}

export interface ManagedInstallationCreateOut extends ManagedInstallation {
  // Plaintext, returned exactly once at creation time - never re-exposed
  // by any later `GET`, same "shown once" convention as every other
  // generated-secret flow in this project.
  fleet_agent_api_key: string;
}

export interface InstallationStatus {
  id: string;
  display_name: string;
  reachable: boolean;
  installation_id?: string | null;
  installation_display_name?: string | null;
  license_status?: Record<string, unknown> | null;
  // P87-S3 (ADR 0241 Decision 5): per-state counts of the installation's
  // service types plus the types in an alarm state; null when the
  // installation's registry couldn't be read.
  replica_summary?: {
    counts: Record<string, number>;
    alarms: { service_type: string; state: string; reachable: number }[];
  } | null;
  error?: string | null;
}

// P84-S4 (ADR 0234): each operator has their own token; the env's
// `DMS_FLEET_OPERATOR_KEY` is the "bootstrap" admin. `/operators/me` says who
// a token belongs to.
export interface FleetOperator {
  id: string;
  name: string;
  is_admin: boolean;
  created_at: string;
  revoked_at: string | null;
}

export async function getCurrentFleetOperator(operatorKey: string): Promise<FleetOperator> {
  const response = await fleetManagementRequest("operators/me", {
    headers: fleetOperatorHeaders(operatorKey),
  });
  return response.json();
}

export async function listManagedInstallations(
  operatorKey: string
): Promise<ManagedInstallation[]> {
  const response = await fleetManagementRequest("installations", {
    headers: fleetOperatorHeaders(operatorKey),
  });
  return response.json();
}

export async function createManagedInstallation(
  payload: { display_name: string; gateway_base_url: string },
  operatorKey: string
): Promise<ManagedInstallationCreateOut> {
  const response = await fleetManagementRequest("installations", {
    method: "POST",
    headers: { ...fleetOperatorHeaders(operatorKey), "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return response.json();
}

export async function deleteManagedInstallation(id: string, operatorKey: string): Promise<void> {
  await fleetManagementRequest(`installations/${id}`, {
    method: "DELETE",
    headers: fleetOperatorHeaders(operatorKey),
  });
}

export async function getManagedInstallationsStatus(
  operatorKey: string
): Promise<InstallationStatus[]> {
  const response = await fleetManagementRequest("installations/status", {
    headers: fleetOperatorHeaders(operatorKey),
  });
  return response.json();
}

export async function pushInstallationLicense(
  id: string,
  licenseToken: string,
  operatorKey: string
): Promise<Record<string, unknown>> {
  const response = await fleetManagementRequest(`installations/${id}/license`, {
    method: "POST",
    headers: { ...fleetOperatorHeaders(operatorKey), "Content-Type": "application/json" },
    body: JSON.stringify({ license_token: licenseToken }),
  });
  return response.json();
}

// --- Fleet orchestration (P88-S1): groups, update plans, rollouts, and
// operator management. Every call carries the operator token; the server
// takes the acting identity (proposer, approver, starter) from it, never
// from the body (P84-S4, ADR 0234).

export interface FleetGroup {
  id: string;
  name: string;
  created_at: string;
  installation_ids: string[];
}

export type FleetStepType = "gate" | "verify";

export interface FleetPlanStep {
  name: string;
  step_type: FleetStepType;
  requires_approval: boolean;
}

export interface FleetPlan {
  id: string;
  name: string;
  version: string;
  steps: FleetPlanStep[];
  created_at: string;
}

export type FleetRunStatus =
  | "pending"
  | "wait_external"
  | "retry_later"
  | "manual_required"
  | "recoverable_failed"
  | "fatal_contract"
  | "completed";

export interface FleetRun {
  id: string;
  installation_id: string;
  installation_display_name: string;
  current_step_index: number;
  current_step_name: string | null;
  status: FleetRunStatus;
  last_outcome: string | null;
  error_message: string | null;
  proposed_by: string | null;
  started_at: string | null;
  updated_at: string;
  completed_at: string | null;
}

export interface FleetRollout {
  id: string;
  plan_id: string;
  name: string;
  group_id: string | null;
  status: "draft" | "running" | "completed" | "cancelled";
  created_at: string;
  started_at: string | null;
  started_by: string | null;
  runs: FleetRun[];
}

export type FleetGateOutcome = "success" | "retry_later" | "recoverable_failed" | "fatal_contract";

async function fleetJson<T>(
  path: string,
  operatorKey: string,
  method = "GET",
  body?: unknown
): Promise<T> {
  const response = await fleetManagementRequest(path, {
    method,
    headers:
      body === undefined
        ? fleetOperatorHeaders(operatorKey)
        : { ...fleetOperatorHeaders(operatorKey), "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export const listFleetGroups = (key: string) => fleetJson<FleetGroup[]>("groups", key);
export const createFleetGroup = (name: string, key: string) =>
  fleetJson<FleetGroup>("groups", key, "POST", { name });
export const deleteFleetGroup = (id: string, key: string) =>
  fleetJson<void>(`groups/${id}`, key, "DELETE");
export const addFleetGroupMember = (groupId: string, installationId: string, key: string) =>
  fleetJson<FleetGroup>(`groups/${groupId}/members`, key, "POST", {
    installation_id: installationId,
  });
export const removeFleetGroupMember = (groupId: string, installationId: string, key: string) =>
  fleetJson<FleetGroup>(`groups/${groupId}/members/${installationId}`, key, "DELETE");

export const listFleetPlans = (key: string) => fleetJson<FleetPlan[]>("plans", key);
export const createFleetPlan = (
  payload: { name: string; version: string; steps: FleetPlanStep[] },
  key: string
) => fleetJson<FleetPlan>("plans", key, "POST", payload);
export const deleteFleetPlan = (id: string, key: string) =>
  fleetJson<void>(`plans/${id}`, key, "DELETE");

export const listFleetRollouts = (key: string) => fleetJson<FleetRollout[]>("rollouts", key);
export const createFleetRollout = (
  payload: { plan_id: string; name: string; group_id: string | null; include: string[]; exclude: string[] },
  key: string
) => fleetJson<FleetRollout>("rollouts", key, "POST", payload);
export const deleteFleetRollout = (id: string, key: string) =>
  fleetJson<void>(`rollouts/${id}`, key, "DELETE");
// A running rollout that can't finish is cancelled; its runs keep their
// state, and it can then be deleted.
export const cancelFleetRollout = (id: string, key: string) =>
  fleetJson<FleetRollout>(`rollouts/${id}/cancel`, key, "POST");
export const startFleetRollout = (id: string, key: string) =>
  fleetJson<FleetRollout>(`rollouts/${id}/start`, key, "POST", {});

// One installation's run inside a rollout. `advance` checks a verify step;
// `mark-done` reports a gate step; `approve`/`reject` decide a proposal;
// `retry` and `acknowledge-fatal` re-open a failed step.
export type FleetRunAction = "advance" | "mark-done" | "approve" | "reject" | "retry" | "acknowledge-fatal";

export const fleetRunAction = (
  rolloutId: string,
  installationId: string,
  action: FleetRunAction,
  key: string,
  body: Record<string, unknown> = {}
) =>
  fleetJson<FleetRun>(
    `rollouts/${rolloutId}/installations/${installationId}/${action}`,
    key,
    "POST",
    body
  );

export interface FleetOperatorCreateOut extends FleetOperator {
  token: string;
}

export const listFleetOperators = (key: string) => fleetJson<FleetOperator[]>("operators", key);
export const createFleetOperator = (name: string, isAdmin: boolean, key: string) =>
  fleetJson<FleetOperatorCreateOut>("operators", key, "POST", { name, is_admin: isAdmin });
export const revokeFleetOperator = (id: string, key: string) =>
  fleetJson<void>(`operators/${id}`, key, "DELETE");

export interface OcrResult {
  id: string;
  document_id: string;
  version_number: number;
  status: string;
  error_message: string | null;
  attempts: number;
  next_retry_at: string | null;
  created_at: string;
  updated_at: string;
}

export async function listOcrResults(token: string, status?: string): Promise<OcrResult[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  const response = await request("ocr-service", `ocr-results${query}`, {}, token);
  return response.json();
}

export async function retryOcrResult(token: string, id: string): Promise<OcrResult> {
  const response = await request(
    "ocr-service",
    `ocr-results/${id}/retry`,
    { method: "POST" },
    token
  );
  return response.json();
}

// Query & trace console (6.1, since P8-S1) - `X-DMS-Principal` is injected
// by the gateway from the bearer token, not set here (see `request()`
// above). Only the structured filter API is wired to the UI - the free-form
// SQL path (`POST /query`) remains unused anyway without an installed
// parser plugin (ADR 0031), see docs/services/admin-ui.md.
export interface QueryEvent {
  id: number;
  event_type: string;
  occurred_at: string;
  service_name: string;
  subject: string | null;
  actor: string | null;
  payload: Record<string, unknown>;
}

export interface QueryResult {
  events: QueryEvent[];
  total_before_filter: number;
  total_after_filter: number;
  superuser: boolean;
  // P101-S3b (ADR 0274): archived months this query couldn't see.
  coverage?: AuditCoverage | null;
}

export interface QueryEventFilters {
  actor?: string;
  subject?: string;
  eventType?: string;
  since?: string;
  until?: string;
}

export async function listQueryEvents(
  token: string,
  filters: QueryEventFilters = {}
): Promise<QueryResult> {
  const query = new URLSearchParams();
  if (filters.actor) query.set("actor", filters.actor);
  if (filters.subject) query.set("subject", filters.subject);
  if (filters.eventType) query.set("event_type", filters.eventType);
  if (filters.since) query.set("since", filters.since);
  if (filters.until) query.set("until", filters.until);
  const response = await request("query-service", `query/events?${query.toString()}`, {}, token);
  return response.json();
}

// Manipulation mode (6.1, since P8-S2/P8-S2b) - the three known action
// types are a hardcoded mirror of query_service/manipulation.py's catalog
// (no generic backend schema for this, see
// docs/services/query-service.md).
export const MANIPULATION_ACTION_TYPES = [
  "document.attribute_reset",
  "permission.role_assignment.delete",
  "object_type.update",
] as const;

export type ManipulationActionType = (typeof MANIPULATION_ACTION_TYPES)[number];

export interface ManipulationModeStatus {
  active: boolean;
  activated_by: string | null;
  expires_at: string | null;
}

export async function getManipulationModeStatus(token: string): Promise<ManipulationModeStatus> {
  const response = await request("query-service", "manipulation-mode/status", {}, token);
  return response.json();
}

export async function activateManipulationMode(
  token: string,
  durationMinutes: number
): Promise<ManipulationModeStatus> {
  const response = await request(
    "query-service",
    "manipulation-mode/activate",
    jsonInit({ duration_minutes: durationMinutes }),
    token
  );
  return response.json();
}

export async function deactivateManipulationMode(token: string): Promise<ManipulationModeStatus> {
  const response = await request(
    "query-service",
    "manipulation-mode/deactivate",
    { method: "POST" },
    token
  );
  return response.json();
}

export interface DryRunResult {
  action_type: string;
  preview: string;
  is_critical: boolean;
  dry_run_token: string;
}

export async function dryRunManipulation(
  token: string,
  actionType: ManipulationActionType,
  params: Record<string, unknown>
): Promise<DryRunResult> {
  const response = await request(
    "query-service",
    "manipulate/dry-run",
    jsonInit({ action_type: actionType, params }),
    token
  );
  return response.json();
}

export interface ManipulateExecuteResult {
  status: "executed" | "pending_approval";
  result: Record<string, unknown> | null;
  approval_request_id: string | null;
}

export async function executeManipulation(
  token: string,
  dryRunToken: string
): Promise<ManipulateExecuteResult> {
  const response = await request(
    "query-service",
    "manipulate/execute",
    jsonInit({ dry_run_token: dryRunToken }),
    token
  );
  return response.json();
}

export async function listPendingManipulationApprovals(token: string): Promise<ApprovalRequest[]> {
  const response = await request(
    "permission-service",
    "approval-requests?status=pending",
    {},
    token
  );
  const all: ApprovalRequest[] = await response.json();
  return all.filter((approvalRequest) =>
    (MANIPULATION_ACTION_TYPES as readonly string[]).includes(approvalRequest.action_type)
  );
}

// License system (Concept 9, P9-S1/S2) - `license-service` itself gates the
// upload (`admin.license`), the status endpoint remains ungated (also
// queried by registry-service/admin UI without a principal header).
export interface LicenseDimensionUsage {
  limit: number | null;
  current: number | null;
  exceeded: boolean;
}

export interface LicenseStatus {
  installed: boolean;
  valid: boolean;
  invalid_reason: string | null;
  issued_at: string | null;
  expires_at: string | null;
  days_remaining: number | null;
  user_model: string | null;
  users: LicenseDimensionUsage | null;
  storage_gb: LicenseDimensionUsage | null;
  documents: LicenseDimensionUsage | null;
  licensed_components: string[] | null;
  limits_exceeded: string[];
}

export async function getLicenseStatus(token: string): Promise<LicenseStatus> {
  const response = await request("license-service", "license/status", {}, token);
  return response.json();
}

export async function uploadLicense(token: string, licenseToken: string): Promise<LicenseStatus> {
  const response = await request(
    "license-service",
    "license",
    jsonInit({ license_token: licenseToken }),
    token
  );
  return response.json();
}

// Public share link (4.2a, P14-S10) - installation-wide toggle, same
// get/update pattern as RetentionConfig/TrashConfig (document-service).
export interface ShareLinkConfig {
  enabled: boolean;
  max_validity_days: number;
  updated_at: string;
}

export async function getShareLinkConfig(token: string): Promise<ShareLinkConfig> {
  const response = await request("document-service", "share-link-config", {}, token);
  return response.json();
}

export async function updateShareLinkConfig(
  token: string,
  payload: { enabled: boolean; maxValidityDays: number }
): Promise<ShareLinkConfig> {
  const response = await request(
    "document-service",
    "share-link-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        enabled: payload.enabled,
        max_validity_days: payload.maxValidityDays,
      }),
    },
    token
  );
  return response.json();
}

// Absence delegation (4.4a, P14-S11) - a pure admin overview + revocation
// capability (concept wording: "can be ended early at any time by the
// delegating person or an authorized admin role"). Creation itself is
// deliberately not an admin UI feature (self-service, see user-ui's
// `DelegationsPane`).
export interface Delegation {
  id: string;
  delegator_principal_id: string;
  deputy_principal_id: string;
  starts_at: string;
  ends_at: string;
  scope_object_type_ids: number[] | null;
  scope_process_definition_ids: number[] | null;
  scope_folder_resource_ids: string[] | null;
  created_at: string;
  revoked_at: string | null;
  revoked_by: string | null;
  // `null` for a self-service delegation; "supervisor"/"supervisor_chain"/
  // "org_unit" for a row auto-created by `POST /org-hierarchy-grants`
  // (Post-Roadmap Phase 35 Session 1, ADR 0143) - previously
  // indistinguishable from a self-service delegation.
  grant_kind: "supervisor" | "supervisor_chain" | "org_unit" | null;
}

export async function listAllDelegations(token: string): Promise<Delegation[]> {
  const response = await request("permission-service", "delegations", {}, token);
  return response.json();
}

export async function revokeDelegationAsAdmin(token: string, delegationId: string): Promise<void> {
  await request(
    "permission-service",
    `delegations/${encodeURIComponent(delegationId)}`,
    { method: "DELETE" },
    token
  );
}

// Preconfigured configuration packages (14.1, P17-S1) - a "package" is
// ultimately just a `ConfigDocument` (7.3 format, already existing since
// P12-S3) with an optional, purely descriptive `manifest`. The document
// content itself remains deliberately loosely typed here
// (`Record<string, unknown>` per category) rather than modeling each of the
// ten categories 1:1 - this page reads in a JSON document uploaded by the
// user and passes it through unchanged to config-service (preview/apply),
// it does not interpret its field contents itself. `ad_group_mappings`
// added Post-Roadmap Phase 39 Session 3 (ADR 0153).
export const CONFIG_CATEGORIES = [
  "object_types",
  "workflows",
  "dmn_definitions",
  "business_calendars",
  "roles",
  "approval_config",
  "sensor_config",
  "federation_config",
  "realm_roles",
  "ad_group_mappings",
] as const;
export type ConfigCategory = (typeof CONFIG_CATEGORIES)[number];

export interface PackageManifest {
  name: string;
  version: string;
  compatibility_range: string;
  description?: string;
  origin?: string;
  license?: string;
}

export type ConfigDocument = {
  schema_version: string;
  exported_at: string;
  manifest?: PackageManifest | null;
} & Partial<Record<ConfigCategory, unknown>>;

function categoryQuery(categories?: ConfigCategory[]): string {
  if (!categories || categories.length === 0) return "";
  const query = new URLSearchParams();
  categories.forEach((c) => query.append("categories", c));
  return `?${query.toString()}`;
}

export async function exportConfig(
  token: string,
  categories?: ConfigCategory[]
): Promise<ConfigDocument> {
  const response = await request(
    "config-service",
    `config/export${categoryQuery(categories)}`,
    {},
    token
  );
  return response.json();
}

export interface CategoryDelta {
  only_in_base: string[];
  only_in_compare: string[];
  differing: Record<string, Record<string, { base: unknown; compare: unknown }>>;
  identical: string[];
}

export interface CompareResult {
  schema_version: string;
  base_exported_at: string;
  compare_exported_at: string;
  categories: Record<string, CategoryDelta>;
}

// Omitting `base` makes config-service automatically pull its own current
// live export (7.5 use case "what would change if I import this package") -
// this is the preview used by this page before actually applying it.
export async function compareConfig(
  token: string,
  compareDoc: ConfigDocument,
  categories?: ConfigCategory[],
  ignoreRegex?: string
): Promise<CompareResult> {
  const response = await request(
    "config-service",
    "config/compare",
    jsonInit({
      compare: compareDoc,
      categories: categories && categories.length ? categories : undefined,
      // "*" is config-service's own global-default key (P14-S1, ADR 0040) -
      // this UI only offers one global pattern, not a per-category map, the
      // smallest increment closing the "still-open follow-up" (Phase 58
      // Session 2) without inventing a per-category input UI nothing asked for.
      ignore_regex: ignoreRegex ? { "*": ignoreRegex } : undefined,
    }),
    token
  );
  return response.json();
}

// Cross-installation compare (7.5, Phase 52 Session 2, ADR 0040's own
// deferred "later UI session"): ADR 0040 deliberately built no automated
// cross-installation fetch - "both exports must already be available to
// the calling side, each produced via that installation's own, regularly
// authenticated access". These two mirror `login`/`exportConfig` exactly,
// but against an explicit `gatewayBaseUrl` (one of the OTHER installations
// already known to `InstallationManager.tsx`, not the active one) instead
// of this module's own mutable `gatewayBaseUrl` - a one-off login/export
// scoped to fetching a single comparison document, its token never stored
// alongside the active installation's own (`dms.tokens.<id>` in
// `auth-context.tsx`) and never surfacing in `useAuth()`.
export async function loginAt(
  gatewayBaseUrl: string,
  username: string,
  password: string
): Promise<TokenResponse> {
  const response = await requestAt(
    gatewayBaseUrl,
    "auth-service",
    "login",
    jsonInit({ username, password })
  );
  return response.json();
}

export async function exportConfigAt(
  gatewayBaseUrl: string,
  token: string,
  categories?: ConfigCategory[]
): Promise<ConfigDocument> {
  const response = await requestAt(
    gatewayBaseUrl,
    "config-service",
    `config/export${categoryQuery(categories)}`,
    {},
    token
  );
  return response.json();
}

export interface ConfigCategoryResult {
  created: number;
  updated: number;
  skipped: number;
  errors: string[];
}

export interface ConfigImportResult {
  schema_version: string;
  results: Record<string, ConfigCategoryResult>;
}

// Since P17-S3 (14.2 "configuration import"): `POST /config/import` can
// optionally be gated by the four-eyes principle - `result` is only set
// when `status === "applied"`.
export interface ConfigImportActionResult {
  status: "applied" | "pending_approval";
  result: ConfigImportResult | null;
  approval_request_id: string | null;
}

export async function importConfig(
  token: string,
  document: ConfigDocument,
  categories?: ConfigCategory[]
): Promise<ConfigImportActionResult> {
  const response = await request(
    "config-service",
    `config/import${categoryQuery(categories)}`,
    jsonInit(document),
    token
  );
  return response.json();
}

// Teamspaces admin overview (Post-Roadmap Phase 22 Session 5) - the first
// admin UI integration of `teamspace-service` at all. `GET /admin/teamspaces`
// is gated (`admin.teamspace_management`, new domain "domain-admin-
// teamspaces") - unlike `GET /teamspaces` (filtered by membership there,
// installation-wide here for all).
export interface TeamspaceAdmin {
  id: string;
  name: string;
  description: string;
  root_folder_id: string;
  created_by: string;
  created_at: string;
  updated_at: string;
  member_count: number;
}

export async function listAllTeamspaces(token: string): Promise<TeamspaceAdmin[]> {
  const response = await request("teamspace-service", "admin/teamspaces", {}, token);
  return response.json();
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

export async function updateBrandingConfig(
  token: string,
  payload: { product_name: string | null; accent_color: string | null; logo_url: string | null }
): Promise<BrandingConfig> {
  const response = await request(
    "registry-service",
    "installation/branding",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    token
  );
  return response.json();
}

// Reverse identity lookup for display (P86-S2, same endpoint as user-ui's,
// ADR 0069): since P85 (ADR 0240) recorded actors are principals - a user's
// Keycloak `sub` - and `usePrincipalNames` turns them into usernames.
export interface UserLookup {
  id: string;
  username: string;
}

export async function lookupUserById(token: string, userId: string): Promise<UserLookup> {
  const response = await request("auth-service", `users/${encodeURIComponent(userId)}`, {}, token);
  return response.json();
}

// Forward lookup (P86-S2): the audit views' actor filters accept a username
// and query by the principal it names, because events record principals
// since P85 (ADR 0240).
export async function lookupUserByUsername(token: string, username: string): Promise<UserLookup> {
  const response = await request(
    "auth-service",
    `users/lookup?username=${encodeURIComponent(username)}`,
    {},
    token
  );
  return response.json();
}


// --- Enforced filing structure (P91-S3, ADR 0255) ---

export type StructureEnforcement = "off" | "report" | "enforce";

export interface StructureConfig {
  root_allowed_folder_types: string[] | null;
  root_allowed_document_types: string[] | null;
  enforcement: StructureEnforcement;
  updated_at: string;
}

export async function getStructureConfig(token: string): Promise<StructureConfig> {
  const response = await request("object-type-service", "structure-config", {}, token);
  return response.json();
}

export async function putStructureConfig(
  token: string,
  params: Partial<Omit<StructureConfig, "updated_at">>
): Promise<StructureConfig> {
  const response = await request(
    "object-type-service",
    "structure-config",
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(params) },
    token
  );
  return response.json();
}

export type ConformityProblemKind = "placement" | "missing_required" | "unknown_type";

export interface ConformityItem {
  id: string;
  // Folders carry a path, documents a title and their folder id.
  name?: string;
  path?: string;
  title?: string;
  folder_id?: string | null;
  object_type: string | null;
  problems: { kind: ConformityProblemKind; messages: string[] }[];
}

export interface ConformityReport {
  enforcement: StructureEnforcement;
  checked: number;
  nonconforming: number;
  counts: Record<ConformityProblemKind, number>;
  items: ConformityItem[];
  truncated: boolean;
}

export async function getConformityReport(
  token: string,
  kind: "folders" | "documents",
  limit = 500
): Promise<ConformityReport> {
  const service = kind === "folders" ? "folder-service" : "document-service";
  const response = await request(service, `structure/conformity?limit=${limit}`, {}, token);
  return response.json();
}

export interface RetypeResult {
  updated: string[];
  failed: { id: string; errors: string[] }[];
}

export async function retypeObjects(
  token: string,
  kind: "folders" | "documents",
  ids: string[],
  objectTypeId: number | null
): Promise<RetypeResult> {
  const service = kind === "folders" ? "folder-service" : "document-service";
  const body =
    kind === "folders"
      ? { folder_ids: ids, object_type_id: objectTypeId }
      : { document_ids: ids, object_type_id: objectTypeId };
  const response = await request(
    service,
    `${kind}/retype`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) },
    token
  );
  return response.json();
}

export interface FolderTemplateNode {
  name: string;
  object_type_id: number | null;
  children: FolderTemplateNode[];
}

export interface FolderTemplateSummary {
  id: string;
  name: string;
  description: string | null;
  created_by: string;
  created_at: string;
}

export interface FolderTemplate extends FolderTemplateSummary {
  structure: FolderTemplateNode;
}

export async function listFolderTemplates(token: string): Promise<FolderTemplateSummary[]> {
  const response = await request("folder-service", "folder-templates", {}, token);
  return response.json();
}

export async function getFolderTemplate(token: string, id: string): Promise<FolderTemplate> {
  const response = await request(
    "folder-service",
    `folder-templates/${encodeURIComponent(id)}`,
    {},
    token
  );
  return response.json();
}

export async function createFolderTemplate(
  token: string,
  params: {
    name: string;
    description?: string | null;
    structure?: FolderTemplateNode;
    sourceFolderId?: string;
  }
): Promise<FolderTemplateSummary> {
  const response = await request(
    "folder-service",
    "folder-templates",
    jsonInit({
      name: params.name,
      description: params.description ?? null,
      ...(params.structure ? { structure: params.structure } : {}),
      ...(params.sourceFolderId ? { source_folder_id: params.sourceFolderId } : {}),
    }),
    token
  );
  return response.json();
}

export async function updateFolderTemplate(
  token: string,
  id: string,
  params: { name?: string; description?: string | null; structure?: FolderTemplateNode }
): Promise<FolderTemplate> {
  const response = await request(
    "folder-service",
    `folder-templates/${encodeURIComponent(id)}`,
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(params) },
    token
  );
  return response.json();
}

export async function deleteFolderTemplate(token: string, id: string): Promise<void> {
  await request(
    "folder-service",
    `folder-templates/${encodeURIComponent(id)}`,
    { method: "DELETE" },
    token
  );
}

export interface FolderEntry {
  id: string;
  name: string;
  parent_id: string | null;
  object_type_id: number | null;
}

// For the template source picker: one level at a time, like user-ui's tree.
export async function listChildFolders(token: string, folderId: string): Promise<FolderEntry[]> {
  const response = await request(
    "folder-service",
    `folders/${encodeURIComponent(folderId)}/children`,
    {},
    token
  );
  return response.json();
}


// --- Licence extensions (P91-S6) ---

export type LicensableComponentStatus = "licensed" | "demo" | "unlicensed";

export interface LicensableComponent {
  service_type: string;
  // What happens without a licence for it: "demo" (read-only) or "lock".
  policy: string;
  status: LicensableComponentStatus;
}

export async function getLicenseComponents(token: string): Promise<LicensableComponent[]> {
  const response = await request("registry-service", "license-components", {}, token);
  return response.json();
}

export interface LicenseDisplayConfig {
  show_upgrade_hints: boolean;
  updated_at: string;
}

export async function getLicenseDisplayConfig(token: string): Promise<LicenseDisplayConfig> {
  const response = await request("license-service", "license/display-config", {}, token);
  return response.json();
}

export async function putLicenseDisplayConfig(
  token: string,
  showUpgradeHints: boolean
): Promise<LicenseDisplayConfig> {
  const response = await request(
    "license-service",
    "license/display-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ show_upgrade_hints: showUpgradeHints }),
    },
    token
  );
  return response.json();
}

// Incoming-signature validation settings (P92-S3, ADR 0248): the switches,
// installation trust anchors, EU trusted lists and the backfill - all gated
// by `admin.signature_config` in signature-service.
export interface IncomingValidationConfig {
  enabled: boolean;
  revocation_mode: "soft-fail" | "hard-fail";
  outbound_fetching: boolean;
  eu_trusted_lists: boolean;
  updated_at: string;
  updated_by: string | null;
}

export async function getIncomingValidationConfig(token: string): Promise<IncomingValidationConfig> {
  const response = await request("signature-service", "incoming-signatures/config", {}, token);
  return response.json();
}

export async function putIncomingValidationConfig(
  token: string,
  config: Omit<IncomingValidationConfig, "updated_at" | "updated_by">
): Promise<IncomingValidationConfig> {
  const response = await request(
    "signature-service",
    "incoming-signatures/config",
    { ...jsonInit(config), method: "PUT" },
    token
  );
  return response.json();
}

export interface IncomingTrustAnchor {
  id: number | null;
  source: "internal" | "installation";
  label: string;
  subject: string;
  fingerprint_sha256: string;
  not_after: string;
  created_at: string | null;
  created_by: string | null;
}

export async function listIncomingTrustAnchors(token: string): Promise<IncomingTrustAnchor[]> {
  const response = await request("signature-service", "incoming-signatures/trust-anchors", {}, token);
  return response.json();
}

export async function addIncomingTrustAnchor(
  token: string,
  label: string,
  certificatePem: string
): Promise<IncomingTrustAnchor> {
  const response = await request(
    "signature-service",
    "incoming-signatures/trust-anchors",
    jsonInit({ label, certificate_pem: certificatePem }),
    token
  );
  return response.json();
}

export async function deleteIncomingTrustAnchor(token: string, id: number): Promise<void> {
  await request(
    "signature-service",
    `incoming-signatures/trust-anchors/${id}`,
    { method: "DELETE" },
    token
  );
}

export interface TrustedListEntry {
  kind: "lotl" | "tl";
  territory: string;
  location_uri: string | null;
  sequence_number: number | null;
  issued_at: string | null;
  next_update: string | null;
  fetched_at: string;
  source: "fetch" | "import";
}

export interface TrustedListsStatus {
  lists: TrustedListEntry[];
  last_fetch: {
    started_at: string;
    finished_at: string | null;
    source: string;
    lists_stored: number;
    errors: string[];
    triggered_by: string;
  } | null;
  poll_interval_seconds: number;
  territories: string[];
}

export async function getTrustedLists(token: string): Promise<TrustedListsStatus> {
  const response = await request("signature-service", "incoming-signatures/trusted-lists", {}, token);
  return response.json();
}

export async function refreshTrustedLists(token: string): Promise<void> {
  await request(
    "signature-service",
    "incoming-signatures/trusted-lists/refresh",
    { method: "POST" },
    token
  );
}

export async function importTrustedList(token: string, file: File): Promise<TrustedListEntry> {
  const form = new FormData();
  form.append("file", file);
  const response = await request(
    "signature-service",
    "incoming-signatures/trusted-lists/import",
    { method: "POST", body: form },
    token
  );
  return response.json();
}

export interface BackfillStatus {
  state: "idle" | "running" | "done" | "failed";
  started_at: string | null;
  finished_at: string | null;
  started_by: string | null;
  criteria: Record<string, unknown>;
  scanned: number;
  queued: number;
  skipped_validated: number;
  limit_reached: boolean;
  error: string | null;
  queue_pending: number | null;
}

export async function getBackfillStatus(token: string): Promise<BackfillStatus> {
  const response = await request("signature-service", "incoming-signatures/backfill", {}, token);
  return response.json();
}

export async function startBackfill(
  token: string,
  params: {
    folderId?: string;
    createdFrom?: string;
    createdTo?: string;
    onlyUnvalidated: boolean;
  }
): Promise<BackfillStatus> {
  const response = await request(
    "signature-service",
    "incoming-signatures/backfill",
    jsonInit({
      folder_id: params.folderId || null,
      created_from: params.createdFrom || null,
      created_to: params.createdTo || null,
      only_unvalidated: params.onlyUnvalidated,
    }),
    token
  );
  return response.json();
}

// Administrative instance operations (P93-S2, ADR 0249 Part A c): skip a
// ready task, send an instance back to a completed task, migrate it to a
// newer version of its process. All need `workflow.instance_modify`.

export interface WorkflowInstance {
  id: string;
  process_definition_id: number;
  business_key: string | null;
  status: string;
  created_by: string;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  workflow_version: number | null;
}

export interface WorkflowProcessDefinition {
  id: number;
  name: string;
  version: number;
}

export interface WorkflowReadyTask {
  id: string;
  name: string;
  lane: string | null;
  extensions: Record<string, string>;
  claimed_by: string | null;
}

export interface WorkflowCompletedTask {
  id: string;
  name: string;
  lane: string | null;
  completed_at: string | null;
}

export interface MigrationReport {
  possible: boolean;
  reasons: string[];
  removed: string[];
  added: string[];
  changed: string[];
  active_tasks: { name: string; state: string; aligned_to: string | null }[];
}

export interface InstanceModification {
  instance: WorkflowInstance;
  operation: "skip" | "send_back" | "migrate";
  target: string;
  tasks_before: string[];
  tasks_after: string[];
  released_claims: string[];
}

const jsonPost = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export async function listWorkflowInstances(
  token: string,
  params: { status?: string; businessKey?: string; limit?: number } = {}
): Promise<WorkflowInstance[]> {
  const query = new URLSearchParams();
  if (params.status) query.set("status", params.status);
  if (params.businessKey) query.set("business_key", params.businessKey);
  query.set("limit", String(params.limit ?? 100));
  const response = await request("workflow-service", `instances?${query}`, {}, token);
  return response.json();
}

export async function getWorkflowInstance(token: string, id: string): Promise<WorkflowInstance> {
  const response = await request("workflow-service", `instances/${id}`, {}, token);
  return response.json();
}

// Without `name`: only the newest version per process family. With `name`:
// that family's whole history, newest first.
export async function listWorkflowProcessDefinitions(
  token: string,
  name?: string
): Promise<WorkflowProcessDefinition[]> {
  const path = name
    ? `process-definitions?name=${encodeURIComponent(name)}`
    : "process-definitions";
  const response = await request("workflow-service", path, {}, token);
  return response.json();
}

export async function getWorkflowProcessDefinition(
  token: string,
  id: number
): Promise<WorkflowProcessDefinition> {
  const response = await request("workflow-service", `process-definitions/${id}`, {}, token);
  const { id: defId, name, version } = await response.json();
  return { id: defId, name, version };
}

export async function listWorkflowInstanceTasks(
  token: string,
  instanceId: string
): Promise<WorkflowReadyTask[]> {
  const response = await request("workflow-service", `instances/${instanceId}/tasks`, {}, token);
  return response.json();
}

export async function listWorkflowCompletedTasks(
  token: string,
  instanceId: string
): Promise<WorkflowCompletedTask[]> {
  const response = await request(
    "workflow-service",
    `instances/${instanceId}/completed-tasks`,
    {},
    token
  );
  return response.json();
}

export async function skipWorkflowTask(
  token: string,
  instanceId: string,
  taskId: string,
  reason: string,
  expectedVersion: number | null
): Promise<InstanceModification> {
  const response = await request(
    "workflow-service",
    `instances/${instanceId}/tasks/${taskId}/skip`,
    jsonPost({ reason, expected_version: expectedVersion }),
    token
  );
  return response.json();
}

export async function sendBackWorkflowInstance(
  token: string,
  instanceId: string,
  targetTaskId: string,
  reason: string,
  expectedVersion: number | null
): Promise<InstanceModification> {
  const response = await request(
    "workflow-service",
    `instances/${instanceId}/send-back`,
    jsonPost({ target_task_id: targetTaskId, reason, expected_version: expectedVersion }),
    token
  );
  return response.json();
}

// Ends a running instance administratively (P95-S1c): status `terminated`,
// every claim released.
export async function terminateWorkflowInstance(
  token: string,
  instanceId: string,
  reason: string,
  expectedVersion: number | null
): Promise<InstanceModification> {
  const response = await request(
    "workflow-service",
    `instances/${instanceId}/terminate`,
    jsonPost({ reason, expected_version: expectedVersion }),
    token
  );
  return response.json();
}

export async function previewWorkflowMigration(
  token: string,
  instanceId: string,
  targetDefinitionId: number
): Promise<MigrationReport> {
  const response = await request(
    "workflow-service",
    `instances/${instanceId}/migration-preview`,
    jsonPost({ target_definition_id: targetDefinitionId }),
    token
  );
  return response.json();
}

export async function migrateWorkflowInstance(
  token: string,
  instanceId: string,
  targetDefinitionId: number,
  reason: string,
  expectedVersion: number | null
): Promise<InstanceModification> {
  const response = await request(
    "workflow-service",
    `instances/${instanceId}/migrate`,
    jsonPost({
      target_definition_id: targetDefinitionId,
      reason,
      expected_version: expectedVersion,
    }),
    token
  );
  return response.json();
}

// Audit archive (P101-S3a/S3b, ADR 0274): closed months older than the live
// window are signed segments on archive storage; a month can be restored
// for the readers; expired events become stubs in a new segment version.
export interface AuditCoverage {
  complete_since: string | null;
  archived_months: { month: string; restored_until: string | null; possible_hits: boolean }[];
  missing: string[];
}

export interface AuditSegment {
  number: number;
  month: string;
  first_id: number;
  last_id: number;
  count: number;
  pinned: number;
  file_size: number;
  status: string;
  manifest_sha256: string;
  timestamp: string;
  offloaded_at: string | null;
  version: number;
  redacted: number;
}

export interface AuditArchiveStatus {
  enabled: boolean;
  live_months: number;
  live_window_days: number | null;
  boundary: string;
  live_rows: number;
  oldest_live: string | null;
  verification: {
    last_run_at: string | null;
    ok: boolean | null;
    checkpoint_id: number;
    broken_at_id: number | null;
    error: string | null;
  };
  segments: AuditSegment[];
}

export interface AuditVerifyRun {
  id: string;
  scope: "all" | "live";
  status: "running" | "done" | "failed";
  actor: string;
  started_at: string;
  finished_at: string | null;
  result: {
    ok: boolean;
    segments?: number | null;
    archived_events?: number | null;
    live_events?: number;
    problems?: { segment: number | null; error: string; broken_at_id?: number }[];
    error?: string;
  } | null;
}

export interface AuditRestore {
  id: string;
  month: string;
  status: "running" | "active" | "failed" | "ended";
  requested_by: string;
  created_at: string;
  expires_at: string;
  rows: number;
  error: string | null;
}

export interface AuditRetentionClass {
  name: "permanent" | "standard" | "operational";
  days: number | null;
  default_days: number | null;
  floor_days: number | null;
}

export interface AuditRetention {
  classes: AuditRetentionClass[];
  default_rules: { prefix: string; class: string }[];
  rules: { prefix: string; class: string }[];
  pinned_types: string[];
  updated_by: string | null;
  updated_at: string | null;
}

export async function getAuditArchive(token: string): Promise<AuditArchiveStatus> {
  return (await request("audit-service", "archive", {}, token)).json();
}

export async function runAuditArchive(token: string): Promise<void> {
  await request("audit-service", "archive/run", { method: "POST" }, token);
}

export async function startAuditVerifyRun(token: string, scope: "all" | "live" = "all"): Promise<AuditVerifyRun> {
  const init: RequestInit = { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ scope }) };
  return (await request("audit-service", "verify-runs", init, token)).json();
}

export async function getAuditVerifyRun(token: string, id: string): Promise<AuditVerifyRun> {
  return (await request("audit-service", `verify-runs/${encodeURIComponent(id)}`, {}, token)).json();
}

export async function listAuditRestores(token: string): Promise<AuditRestore[]> {
  return (await request("audit-service", "archive/restores", {}, token)).json();
}

export async function requestAuditRestore(token: string, month: string, days?: number): Promise<AuditRestore> {
  const init: RequestInit = { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(days ? { month, days } : { month }) };
  return (await request("audit-service", "archive/restores", init, token)).json();
}

export async function endAuditRestore(token: string, id: string): Promise<void> {
  await request("audit-service", `archive/restores/${encodeURIComponent(id)}`, { method: "DELETE" }, token);
}

export async function getAuditRetention(token: string): Promise<AuditRetention> {
  return (await request("audit-service", "retention", {}, token)).json();
}

export async function putAuditRetention(
  token: string,
  periods: Record<string, number>,
  rules: { prefix: string; class: string }[]
): Promise<AuditRetention> {
  const init: RequestInit = { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ periods, rules }) };
  return (await request("audit-service", "retention", init, token)).json();
}


// Form-letter templates (P102-S6, ADR 0277): the registration of a DOCX/ODT
// document as a template - where it may be used, the title of its letters,
// the default output. Needs `form_letter.manage`.
export type FormLetterScope = "case" | "folder" | "document";

export interface FormLetterTemplateInput {
  name: string;
  description: string;
  template_document_id: string;
  scopes: FormLetterScope[];
  title_pattern: string;
  output_default: "pdf" | "docx";
  result_object_type_id: number | null;
  active: boolean;
}

export interface FormLetterTemplate extends FormLetterTemplateInput {
  id: string;
  template_title: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface FormLetterCandidate {
  id: string;
  title: string;
  filename: string;
  folder_id: string | null;
  folder_name: string | null;
}

export async function listFormLetterTemplates(token: string): Promise<FormLetterTemplate[]> {
  const response = await request(
    "document-service",
    "form-letter-templates?include_inactive=true",
    {},
    token
  );
  return response.json();
}

export async function listFormLetterCandidates(
  token: string,
  documentId?: string
): Promise<FormLetterCandidate[]> {
  const query = documentId ? `?document_id=${encodeURIComponent(documentId)}` : "";
  const response = await request(
    "document-service",
    `form-letter-templates/candidates${query}`,
    {},
    token
  );
  return response.json();
}

export async function saveFormLetterTemplate(
  token: string,
  payload: FormLetterTemplateInput,
  templateId?: string
): Promise<FormLetterTemplate> {
  const response = await request(
    "document-service",
    templateId
      ? `form-letter-templates/${encodeURIComponent(templateId)}`
      : "form-letter-templates",
    {
      method: templateId ? "PUT" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    token
  );
  return response.json();
}

export async function deleteFormLetterTemplate(token: string, templateId: string): Promise<void> {
  await request(
    "document-service",
    `form-letter-templates/${encodeURIComponent(templateId)}`,
    { method: "DELETE" },
    token
  );
}

export async function getFormLetterTemplateFields(
  token: string,
  templateId: string
): Promise<{ fields: string[]; error: string | null }> {
  const response = await request(
    "document-service",
    `form-letter-templates/${encodeURIComponent(templateId)}/fields`,
    {},
    token
  );
  return response.json();
}

// Storage quotas (P102-S7, ADR 0278): limits per filing area (a folder
// directly below the root; a teamspace root is one too). Needs `admin.storage`.
export interface StorageQuota {
  folder_id: string;
  label: string;
  limit_bytes: number;
  warn_percent: number;
  used_bytes: number;
  percent: number;
  // 0 fine, 1 warning threshold reached, 2 full.
  level: number;
  computed_at: string | null;
  updated_at: string;
}

export interface StorageArea {
  folder_id: string;
  name: string;
  quota: StorageQuota | null;
}

export async function listStorageAreas(token: string): Promise<StorageArea[]> {
  const response = await request("document-service", "storage-quotas/areas", {}, token);
  return response.json();
}

export async function setStorageQuota(
  token: string,
  folderId: string,
  limitBytes: number,
  warnPercent: number
): Promise<StorageQuota> {
  const response = await request(
    "document-service",
    `storage-quotas/${encodeURIComponent(folderId)}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ limit_bytes: limitBytes, warn_percent: warnPercent }),
    },
    token
  );
  return response.json();
}

export async function deleteStorageQuota(token: string, folderId: string): Promise<void> {
  await request(
    "document-service",
    `storage-quotas/${encodeURIComponent(folderId)}`,
    { method: "DELETE" },
    token
  );
}

export async function refreshStorageQuotas(token: string): Promise<StorageQuota[]> {
  const response = await request(
    "document-service",
    "storage-quotas/refresh",
    { method: "POST" },
    token
  );
  return response.json();
}

// The AD/LDAP directory (P105-S8, ADR 0284): Keycloak's LDAP federation as
// auth-service configures it. The bind password is write-only (`null`
// keeps the stored one); a save may be four-eyes like the AD group mapping.
export interface DirectoryConfig {
  enabled: boolean;
  connection_url: string | null;
  vendor: "ad" | "other";
  start_tls: boolean;
  allow_insecure: boolean;
  bind_dn: string | null;
  has_bind_password: boolean;
  users_dn: string | null;
  user_filter: string | null;
  username_attribute: string;
  groups_enabled: boolean;
  groups_dn: string | null;
  group_filter: string | null;
  // P105-S9: mirror the directory groups into permission-service.
  groups_mirror: boolean;
  groups_allow: string[];
  // P105-S11: Kerberos/SPNEGO through the directory.
  kerberos_enabled: boolean;
  kerberos_realm: string | null;
  kerberos_server_principal: string | null;
  kerberos_keytab: string | null;
  full_sync_seconds: number;
  changed_sync_seconds: number;
  configured: boolean;
  updated_at: string | null;
  updated_by: string | null;
}

export type DirectoryConfigInput = Omit<
  DirectoryConfig,
  "has_bind_password" | "configured" | "updated_at" | "updated_by"
> & { bind_password: string | null };

export interface DirectoryConfigActionResult {
  // `pending_platform` (P105-S44): on a shared Keycloak the platform applies it.
  status: "applied" | "pending_approval" | "pending_platform";
  config: DirectoryConfig | null;
  approval_request_id: string | null;
}

export interface DirectorySyncCounts {
  added?: number;
  updated?: number;
  removed?: number;
  failed?: number;
  status?: string;
}

export interface DirectoryLockedUser {
  id: string;
  username: string;
  reason: "disabled" | "removed" | null;
  since: string;
}

// P105-S44: the platform's apply step on a shared Keycloak (null when standalone).
export type PlatformState = "pending" | "applied" | "failed" | "delete" | null;

export interface DirectoryStatus {
  enabled: boolean;
  configured: boolean;
  platform_state?: PlatformState;
  platform_error?: string | null;
  last_sync: { mode: string; at: string; users: DirectorySyncCounts; groups?: DirectorySyncCounts } | null;
  last_reconcile: { at: string; seen: number; locked: unknown[]; unlocked: unknown[] } | null;
  last_mirror?: {
    at: string;
    active: boolean;
    groups: number;
    members: number;
    members_added?: number;
    members_removed?: number;
  } | null;
  last_error: string | null;
  users: number;
  locked: number;
  locked_users: DirectoryLockedUser[];
}

export async function getDirectoryConfig(token: string): Promise<DirectoryConfig> {
  const response = await request("auth-service", "directory-config", {}, token);
  return response.json();
}

export async function putDirectoryConfig(
  token: string,
  config: DirectoryConfigInput
): Promise<DirectoryConfigActionResult> {
  const response = await request(
    "auth-service",
    "directory-config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(config),
    },
    token
  );
  return response.json();
}

export async function testDirectoryConfig(token: string, config: DirectoryConfigInput): Promise<void> {
  await request(
    "auth-service",
    "directory-config/test",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ config }),
    },
    token
  );
}

export async function syncDirectory(token: string, mode: "full" | "changed"): Promise<void> {
  await request("auth-service", `directory-config/sync?mode=${mode}`, { method: "POST" }, token);
}

export async function getDirectoryStatus(token: string): Promise<DirectoryStatus> {
  const response = await request("auth-service", "directory-config/status", {}, token);
  return response.json();
}

// SAML 2.0 identity providers (P105-S10, ADR 0284): Keycloak's identity
// brokering as auth-service configures it. A save may be four-eyes
// (`auth.saml_idp.update`).
export interface SamlIdpInput {
  display_name: string;
  enabled: boolean;
  hide_on_login: boolean;
  metadata_url: string | null;
  metadata_xml: string | null;
  name_id_format: "unspecified" | "email" | "persistent" | "transient";
  principal_attribute: string | null;
  email_attribute: string;
  first_name_attribute: string;
  last_name_attribute: string;
  groups_attribute: string;
  groups: string[];
  want_assertions_signed: boolean;
  link_existing: boolean;
}

export interface SamlIdp extends Omit<SamlIdpInput, "metadata_xml"> {
  alias: string;
  has_metadata_xml: boolean;
  idp_entity_id: string | null;
  sso_url: string | null;
  imported_at: string | null;
  updated_at: string | null;
  updated_by: string | null;
  sp: { entity_id: string; acs_url: string; metadata_url: string };
  platform_state?: PlatformState;
  platform_error?: string | null;
}

export interface SamlIdpActionResult {
  status: "applied" | "pending_approval" | "pending_platform";
  idp: SamlIdp | null;
  approval_request_id: string | null;
}

export async function listSamlIdps(token: string): Promise<SamlIdp[]> {
  const response = await request("auth-service", "saml-idps", {}, token);
  return response.json();
}

export async function putSamlIdp(
  token: string,
  alias: string,
  idp: SamlIdpInput
): Promise<SamlIdpActionResult> {
  const response = await request(
    "auth-service",
    `saml-idps/${encodeURIComponent(alias)}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(idp),
    },
    token
  );
  return response.json();
}

export async function deleteSamlIdp(token: string, alias: string): Promise<void> {
  await request("auth-service", `saml-idps/${encodeURIComponent(alias)}`, { method: "DELETE" }, token);
}

// Aussonderung to the competent archive (P105-S14/S15, ADR 0285) - xdomea
// 0501-0507 runs in archival-service, all behind `admin.deletion`
// (role `domain-admin-deletion`): offering records decides when they are
// deleted. The Abgaben (0401 with 0402/0403) need `archival.read`.
export interface AussonderungConfig {
  enabled: boolean;
  archive_name: string;
  archive_short_name: string | null;
  sender_name: string;
  sender_short_name: string | null;
  version: "4.0.0" | "3.1.0";
  procedure: "full" | "simplified";
  transport: "manual" | "exchange";
  schedule_days: number | null;
  exchange_dir?: string | null;
  last_collected_at?: string | null;
  updated_at?: string | null;
  updated_by?: string | null;
  // P107-S2 (ADR 0291): with four-eyes on, the save answers 202 with the
  // unchanged configuration and the approval request's id.
  pending_approval_request_id?: string | null;
}

export type AussonderungKind = "folder" | "document" | "case";

export interface AussonderungDue {
  kind: AussonderungKind;
  object_id: string;
  title: string;
  kennzeichen: string | null;
  due_since: string | null;
}

export interface AussonderungItem {
  id: number;
  kind: AussonderungKind;
  object_id: string;
  xdomea_uuid: string;
  title: string;
  kennzeichen: string | null;
  state: string;
  evaluation: string | null;
  archivkennung: string | null;
  error: string | null;
  deleted_at: string | null;
}

export interface AussonderungMessage {
  id: string;
  code: string;
  direction: "in" | "out";
  version: string;
  message_uuid: string | null;
  filename: string;
  status: string;
  detail: string | null;
  created_at: string;
}

export interface AussonderungRun {
  id: string;
  state: string;
  procedure: "full" | "simplified";
  version: string;
  archive_name: string;
  created_by: string;
  created_at: string;
  updated_at: string;
  closed_at: string | null;
  error: string | null;
  counts: Record<string, number>;
}

export interface AussonderungRunDetail extends AussonderungRun {
  items: AussonderungItem[];
  messages: AussonderungMessage[];
}

export async function getAussonderungConfig(token: string): Promise<AussonderungConfig> {
  const response = await request("archival-service", "aussonderung/config", {}, token);
  return response.json();
}

export async function putAussonderungConfig(token: string, config: AussonderungConfig): Promise<AussonderungConfig> {
  const response = await request(
    "archival-service",
    "aussonderung/config",
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(config) },
    token
  );
  return response.json();
}

export async function listAussonderungDue(token: string): Promise<AussonderungDue[]> {
  const response = await request("archival-service", "aussonderung/due", {}, token);
  return response.json();
}

export async function listAussonderungRuns(token: string): Promise<AussonderungRun[]> {
  const response = await request("archival-service", "aussonderung/runs", {}, token);
  return response.json();
}

export async function getAussonderungRun(token: string, runId: string): Promise<AussonderungRunDetail> {
  const response = await request("archival-service", `aussonderung/runs/${encodeURIComponent(runId)}`, {}, token);
  return response.json();
}

// `selection` null offers everything due.
export async function createAussonderungRun(
  token: string,
  selection: { kind: AussonderungKind; object_id: string }[] | null
): Promise<AussonderungRunDetail> {
  const response = await request("archival-service", "aussonderung/runs", jsonInit({ selection }), token);
  return response.json();
}

export async function aussonderungRunAction(
  token: string,
  runId: string,
  action: "cancel" | "advance"
): Promise<AussonderungRunDetail> {
  const response = await request(
    "archival-service",
    `aussonderung/runs/${encodeURIComponent(runId)}/${action}`,
    { method: "POST" },
    token
  );
  return response.json();
}

export async function releaseAussonderungItem(
  token: string,
  runId: string,
  itemId: number
): Promise<AussonderungRunDetail> {
  const response = await request(
    "archival-service",
    `aussonderung/runs/${encodeURIComponent(runId)}/items/${itemId}/release`,
    { method: "POST" },
    token
  );
  return response.json();
}

export async function listAussonderungMessages(token: string, status?: string): Promise<AussonderungMessage[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  const response = await request("archival-service", `aussonderung/messages${query}`, {}, token);
  return response.json();
}

export async function downloadAussonderungMessage(token: string, messageId: string): Promise<Blob> {
  const response = await request("archival-service", `aussonderung/messages/${encodeURIComponent(messageId)}`, {}, token);
  return response.blob();
}

// An answer of the archive (0504, 0502, 0507, 0506) or of an Abgabe's
// recipient (0403, 0402), as XML or ZIP.
export async function uploadAussonderungAnswer(token: string, file: File): Promise<Record<string, unknown>> {
  const form = new FormData();
  form.append("file", file);
  const response = await request("archival-service", "aussonderung/inbox", { method: "POST", body: form }, token);
  return response.json();
}

export async function pollAussonderungExchange(token: string): Promise<{ handled: number }> {
  const response = await request("archival-service", "aussonderung/exchange/poll", { method: "POST" }, token);
  return response.json();
}

export interface Abgabe {
  id: string;
  direction: "in" | "out";
  process_id: string;
  version: string;
  object_kind: "document" | "case" | "package";
  object_id: string | null;
  partner: string;
  state: string;
  outcomes: { uuid: string; ok: boolean; errors: string[] }[];
  created_by: string;
  created_at: string;
  updated_at: string;
  messages: { id: string; code: string; direction: "in" | "out"; filename: string; created_at: string }[];
}

export async function listAbgaben(token: string): Promise<Abgabe[]> {
  const response = await request("archival-service", "xdomea/abgaben", {}, token);
  return response.json();
}

export async function downloadAbgabeMessage(token: string, messageId: string): Promise<Blob> {
  const response = await request("archival-service", `xdomea/abgaben/messages/${encodeURIComponent(messageId)}`, {}, token);
  return response.blob();
}

// The operator's part of the accessibility statement (P105-S25, ADR 0286) -
// registry-service, readable without login, written with admin.object_config.
export interface AccessibilityConfig {
  publisher: string | null;
  contact_email: string | null;
  contact_url: string | null;
  conciliation_body: string | null;
  conciliation_url: string | null;
  reviewed_on: string | null;
  updated_at?: string;
}

export async function getAccessibilityConfig(token: string): Promise<AccessibilityConfig> {
  const response = await request("registry-service", "installation/accessibility", {}, token);
  return response.json();
}

export async function putAccessibilityConfig(token: string, config: AccessibilityConfig): Promise<AccessibilityConfig> {
  const response = await request(
    "registry-service",
    "installation/accessibility",
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(config) },
    token
  );
  return response.json();
}

// Fachverfahren-Anbindungen (P105-S28, ADR 0287 Decision 1): machine clients
// for Fachverfahren as Keycloak clients with a service account. The secret
// is only in the create/rotate response.
export interface IntegrationClient {
  client_id: string;
  name: string;
  description: string;
  enabled: boolean;
  auth_method: "client_secret" | "private_key_jwt";
  rate_limit: number;
  principal_id: string | null;
  certificate: string | null;
  created_at: string | null;
  last_used_at: string | null;
}

export interface IntegrationClientCreated {
  client: IntegrationClient;
  client_secret: string | null;
  token_endpoint: string;
}

export async function listIntegrationClients(token: string): Promise<IntegrationClient[]> {
  const response = await request("auth-service", "integration-clients", {}, token);
  return response.json();
}

export async function createIntegrationClient(
  token: string,
  params: { name: string; description: string; rate_limit: number; certificate?: string | null }
): Promise<IntegrationClientCreated> {
  const response = await request("auth-service", "integration-clients", jsonInit(params), token);
  return response.json();
}

export async function updateIntegrationClient(
  token: string,
  clientId: string,
  changes: Partial<Pick<IntegrationClient, "name" | "description" | "enabled" | "rate_limit">>
): Promise<IntegrationClient> {
  const response = await request(
    "auth-service",
    `integration-clients/${encodeURIComponent(clientId)}`,
    { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes) },
    token
  );
  return response.json();
}

export async function rotateIntegrationClientSecret(
  token: string,
  clientId: string
): Promise<{ client_id: string; client_secret: string; token_endpoint: string }> {
  const response = await request(
    "auth-service",
    `integration-clients/${encodeURIComponent(clientId)}/secret`,
    { method: "POST" },
    token
  );
  return response.json();
}

export async function deleteIntegrationClient(token: string, clientId: string): Promise<void> {
  await request(
    "auth-service",
    `integration-clients/${encodeURIComponent(clientId)}`,
    { method: "DELETE" },
    token
  );
}

// Webhook subscriptions (P105-S33, ADR 0287 Decision 4): signed HTTP callbacks
// to a Fachverfahren, delivered only for objects its client may read. The
// signing secret is only in the create/rotate response.
export interface WebhookEventType {
  name: string;
  label: string;
  object_type: "document" | "folder" | "case";
}

export interface WebhookSubscription {
  id: string;
  owner_principal: string;
  description: string;
  url: string;
  event_types: string[];
  scope_folder_id: string | null;
  scope_object_type_id: number | null;
  scope_case_id: string | null;
  active: boolean;
  paused_reason: string | null;
  paused_at: string | null;
  consecutive_failures: number;
  previous_secret_expires_at: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
  pending_deliveries: number;
  last_delivery_status: "pending" | "succeeded" | "failed" | null;
  last_delivery_at: string | null;
}

export interface WebhookSubscriptionInput {
  owner_principal?: string;
  url: string;
  description: string;
  event_types: string[];
  scope_folder_id?: string | null;
  scope_object_type_id?: number | null;
  scope_case_id?: string | null;
}

export interface WebhookDelivery {
  id: string;
  subscription_id: string;
  event_id: string;
  event_type: string;
  status: "pending" | "succeeded" | "failed";
  attempts: number;
  is_test: boolean;
  next_attempt_at: string | null;
  last_status_code: number | null;
  last_error: string | null;
  created_at: string;
  finished_at: string | null;
}

export async function listWebhookEventTypes(token: string): Promise<WebhookEventType[]> {
  const response = await request("integration-service", "webhooks/event-types", {}, token);
  return response.json();
}

export async function listWebhookSubscriptions(token: string): Promise<WebhookSubscription[]> {
  const response = await request("integration-service", "webhooks/subscriptions", {}, token);
  return response.json();
}

export async function createWebhookSubscription(
  token: string,
  params: WebhookSubscriptionInput
): Promise<WebhookSubscription & { secret: string }> {
  const response = await request(
    "integration-service",
    "webhooks/subscriptions",
    jsonInit(params),
    token
  );
  return response.json();
}

export async function updateWebhookSubscription(
  token: string,
  id: string,
  changes: Partial<WebhookSubscriptionInput> & { active?: boolean }
): Promise<WebhookSubscription> {
  const response = await request(
    "integration-service",
    `webhooks/subscriptions/${encodeURIComponent(id)}`,
    { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes) },
    token
  );
  return response.json();
}

export async function deleteWebhookSubscription(token: string, id: string): Promise<void> {
  await request(
    "integration-service",
    `webhooks/subscriptions/${encodeURIComponent(id)}`,
    { method: "DELETE" },
    token
  );
}

export async function rotateWebhookSecret(
  token: string,
  id: string
): Promise<{ secret: string; previous_secret_valid_until: string | null }> {
  const response = await request(
    "integration-service",
    `webhooks/subscriptions/${encodeURIComponent(id)}/secret`,
    { method: "POST" },
    token
  );
  return response.json();
}

export async function testWebhookSubscription(token: string, id: string): Promise<WebhookDelivery> {
  const response = await request(
    "integration-service",
    `webhooks/subscriptions/${encodeURIComponent(id)}/test`,
    { method: "POST" },
    token
  );
  return response.json();
}

export async function listWebhookDeliveries(
  token: string,
  id: string,
  status?: string
): Promise<{ items: WebhookDelivery[]; total: number }> {
  const query = new URLSearchParams({ limit: "20" });
  if (status) query.set("status", status);
  const response = await request(
    "integration-service",
    `webhooks/subscriptions/${encodeURIComponent(id)}/deliveries?${query}`,
    {},
    token
  );
  return response.json();
}

export async function redeliverWebhook(token: string, deliveryId: string): Promise<WebhookDelivery> {
  const response = await request(
    "integration-service",
    `webhooks/deliveries/${encodeURIComponent(deliveryId)}/redeliver`,
    { method: "POST" },
    token
  );
  return response.json();
}

// „An Fachverfahren übergeben“ (P105-S35, ADR 0287 Decision 6): hand-over
// targets (HTTP endpoint or exchange folder) and the transfers users made.
export interface HandoverTarget {
  id: string;
  name: string;
  description: string;
  transport: "http" | "folder" | "xdomea";
  url: string | null;
  exchange_path: string | null;
  allowed_object_type_ids: number[];
  allowed_folder_ids: string[];
  allowed_roles: string[];
  active: boolean;
  signed: boolean;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface HandoverTargetInput {
  name: string;
  description: string;
  transport: "http" | "folder" | "xdomea";
  url?: string | null;
  exchange_path?: string | null;
  allowed_object_type_ids: number[];
  allowed_folder_ids: string[];
  allowed_roles: string[];
  active?: boolean;
}

export interface HandoverTransfer {
  id: string;
  target_name: string;
  transport: string;
  requested_by: string;
  context_kind: "document" | "folder" | "case";
  context_name: string;
  status: "pending" | "sent" | "acknowledged" | "failed";
  attempts: number;
  skipped_count: number;
  error: string | null;
  acknowledgement: string | null;
  created_at: string;
  finished_at: string | null;
  documents: { document_id: string; title: string }[];
}

export async function listHandoverTargets(token: string): Promise<HandoverTarget[]> {
  const response = await request("integration-service", "handover/targets", {}, token);
  return response.json();
}

export async function createHandoverTarget(
  token: string,
  params: HandoverTargetInput
): Promise<HandoverTarget & { secret: string | null }> {
  const response = await request("integration-service", "handover/targets", jsonInit(params), token);
  return response.json();
}

export async function updateHandoverTarget(
  token: string,
  id: string,
  changes: Partial<HandoverTargetInput>
): Promise<HandoverTarget> {
  const response = await request(
    "integration-service",
    `handover/targets/${encodeURIComponent(id)}`,
    { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes) },
    token
  );
  return response.json();
}

export async function deleteHandoverTarget(token: string, id: string): Promise<void> {
  await request("integration-service", `handover/targets/${encodeURIComponent(id)}`, { method: "DELETE" }, token);
}

export async function rotateHandoverTargetSecret(token: string, id: string): Promise<{ secret: string }> {
  const response = await request(
    "integration-service",
    `handover/targets/${encodeURIComponent(id)}/secret`,
    { method: "POST" },
    token
  );
  return response.json();
}

export async function listAllHandovers(
  token: string,
  status?: string
): Promise<{ items: HandoverTransfer[]; total: number }> {
  const query = new URLSearchParams({ limit: "50" });
  if (status) query.set("status", status);
  const response = await request("integration-service", `handover/transfers?${query}`, {}, token);
  return response.json();
}

export async function retryHandoverTransfer(token: string, id: string): Promise<HandoverTransfer> {
  const response = await request(
    "integration-service",
    `handover/transfers/${encodeURIComponent(id)}/retry`,
    { method: "POST" },
    token
  );
  return response.json();
}

// xdomea FVDaten (P105-S36, ADR 0287 Decision 7): exchange-folder connections
// of the Fachverfahren and the log of the messages taken (folder or HTTP).
export interface FvConnection {
  id: string;
  name: string;
  principal: string;
  exchange_path: string;
  active: boolean;
  created_by: string;
  created_at: string;
  updated_at: string;
  last_polled_at: string | null;
}

export interface FvMessage {
  id: string;
  connection_id: string | null;
  principal: string;
  transport: "http" | "folder";
  file_name: string | null;
  message_uuid: string | null;
  code: string | null;
  message_name: string | null;
  process_id: string | null;
  status: "processed" | "partial" | "rejected" | "failed";
  general_code: string | null;
  items_total: number;
  items_ok: number;
  results: { nummer: number | null; ok: boolean; dms_id: string | null; codes: string[]; message: string | null }[] | null;
  error: string | null;
  answers: string[];
  received_at: string;
  finished_at: string | null;
}

export async function listFvConnections(token: string): Promise<FvConnection[]> {
  const response = await request("integration-service", "fvdaten/connections", {}, token);
  return response.json();
}

export async function createFvConnection(
  token: string,
  params: { name: string; principal: string; exchange_path: string }
): Promise<FvConnection> {
  const response = await request("integration-service", "fvdaten/connections", jsonInit(params), token);
  return response.json();
}

export async function updateFvConnection(
  token: string,
  id: string,
  changes: { name?: string; active?: boolean }
): Promise<FvConnection> {
  const response = await request(
    "integration-service",
    `fvdaten/connections/${encodeURIComponent(id)}`,
    { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes) },
    token
  );
  return response.json();
}

export async function deleteFvConnection(token: string, id: string): Promise<void> {
  await request("integration-service", `fvdaten/connections/${encodeURIComponent(id)}`, { method: "DELETE" }, token);
}

export async function listFvMessages(
  token: string,
  status?: string
): Promise<{ items: FvMessage[]; total: number }> {
  const query = new URLSearchParams({ limit: "50" });
  if (status) query.set("status", status);
  const response = await request("integration-service", `fvdaten/messages?${query}`, {}, token);
  return response.json();
}

// --- Tenants of the platform (P105-S45/S46, ADR 0288) ---------------------
// fleet-management's `/tenants`: a tenant is a managed installation whose
// infrastructure is shared with the platform's other tenants or its own.

export type TenantComponentMode = "shared" | "dedicated";
export type TenantComponents = Record<"postgres" | "nats" | "s3" | "keycloak", TenantComponentMode>;
export type TenantStatus = "active" | "suspended" | "deletion_requested" | "deleted";

export interface Tenant {
  id: string;
  display_name: string;
  status: TenantStatus;
  components: TenantComponents;
  quotas: { users: number | null; storage_gb: number | null };
  installation_id: string | null;
  has_template: boolean;
  template_applied_at: string | null;
  identity_applied_at: string | null;
  identity_result: {
    directory?: { error?: string | null; component_id?: string | null };
    saml?: Record<string, { error?: string | null; removed?: boolean }>;
  } | null;
  suspended_at: string | null;
  suspended_by: string | null;
  deletion_requested_by: string | null;
  deletion_requested_at: string | null;
  deleted_by: string | null;
  deleted_at: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
  usage?: { users: number | null; users_over_quota: boolean } | null;
}

export interface TenantCreateInput {
  id: string;
  display_name: string;
  gateway_base_url: string;
  components: TenantComponents;
  quotas: { users: number | null; storage_gb: number | null };
  template: Record<string, unknown> | null;
  compose_port_offset: number | null;
}

export interface TenantBundle {
  compose_env: string | null;
  helm_values: Record<string, unknown>;
  kubernetes_secrets: { name: string; stringData: Record<string, string> }[];
  steps: string[];
}

export interface TenantDeleted {
  tenant: Tenant;
  keycloak: { clients: number; identity_providers: number; people_deleted: number; people_kept: number } | null;
  removal_steps: string[];
}

export const listTenants = (key: string) => fleetJson<Tenant[]>("tenants", key);
export const getTenant = (id: string, key: string) => fleetJson<Tenant>(`tenants/${id}`, key);
export const createTenant = (payload: TenantCreateInput, key: string) =>
  fleetJson<{ tenant: Tenant; bundle: TenantBundle }>("tenants", key, "POST", payload);
export const suspendTenant = (id: string, key: string) =>
  fleetJson<Tenant>(`tenants/${id}/suspend`, key, "POST");
export const resumeTenant = (id: string, key: string) =>
  fleetJson<Tenant>(`tenants/${id}/resume`, key, "POST");
export const applyTenantIdentity = (id: string, key: string, all = false) =>
  fleetJson<Tenant>(`tenants/${id}/identity/apply${all ? "?all=true" : ""}`, key, "POST");
export const applyTenantTemplate = (id: string, key: string) =>
  fleetJson<Tenant>(`tenants/${id}/template/apply`, key, "POST");
export const requestTenantDeletion = (id: string, key: string) =>
  fleetJson<Tenant>(`tenants/${id}/deletion`, key, "POST");
export const cancelTenantDeletion = (id: string, key: string) =>
  fleetJson<Tenant>(`tenants/${id}/deletion/cancel`, key, "POST");
export const approveTenantDeletion = (id: string, key: string) =>
  fleetJson<TenantDeleted>(`tenants/${id}/deletion/approve`, key, "POST");

/** The bundle's secrets as one Kubernetes List, for `kubectl apply -f`. */
export function tenantSecretsManifest(bundle: TenantBundle): Record<string, unknown> {
  return {
    apiVersion: "v1",
    kind: "List",
    items: bundle.kubernetes_secrets.map((s) => ({
      apiVersion: "v1",
      kind: "Secret",
      type: "Opaque",
      metadata: { name: s.name },
      stringData: s.stringData,
    })),
  };
}

// --- People in several tenants (P105-S47, ADR 0288) ------------------------
// On a Keycloak realm shared by the platform's tenants a person may belong to
// several; the switcher links to the other tenants' addresses.

export interface TenantEntry {
  id: string;
  display_name: string;
  user_ui_url: string | null;
  admin_ui_url: string | null;
  current: boolean;
}

export async function getMyTenants(token: string): Promise<TenantEntry[]> {
  const response = await request("auth-service", "me/tenants", {}, token);
  return (await response.json()) as TenantEntry[];
}

/** Whether this installation is a tenant on the platform's shared realm (P105-S47). */
export async function getTenantMode(
  token: string
): Promise<{ tenant: string | null; shared_realm?: boolean }> {
  const response = await request("auth-service", "tenant-mode", {}, token);
  return (await response.json()) as { tenant: string | null; shared_realm?: boolean };
}

/** Admits a person of another tenant: username and email must both match. */
export async function joinUser(
  token: string,
  params: { username: string; email: string }
): Promise<KeycloakUser> {
  const response = await request("auth-service", "users/join", jsonInit(params), token);
  return (await response.json()) as KeycloakUser;
}

// --- Reorganisation (P105-S61, ADR 0289 Decision 7) -------------------------
// reorg-service re-assigns files after an organisational change: a mapping
// old folder -> new parent folder + new responsible unit, a dry run ("plan"),
// a batched, resumable run (four-eyes `reorg.run.start`) and a report.
// Needs `admin.reorganisation`.

export type ReorgRunState =
  | "draft"
  | "planning"
  | "planned"
  | "plan_failed"
  | "awaiting_approval"
  | "queued"
  | "running"
  | "paused"
  | "completed"
  | "completed_with_errors"
  | "failed";

export type ReorgItemKind = "folder" | "document" | "case";
export type ReorgItemState = "planned" | "done" | "failed" | "skipped";

export interface ReorgMappingRow {
  source_folder_id: string;
  target_parent_id: string | null;
  value: string | null;
}

export interface ReorgCounts {
  folders: number;
  documents: number;
  cases: number;
  total: number;
  done: number;
  failed: number;
  skipped: number;
  planned: number;
}

export interface ReorgRun {
  id: string;
  name: string;
  state: ReorgRunState;
  attribute: string;
  renumber_on_conflict: boolean;
  mapping: ReorgMappingRow[];
  problems: { source_folder_id: string; reason: string }[];
  counts: ReorgCounts;
  progress_percent: number;
  // Items per minute while running, null otherwise.
  copies_per_minute: number | null;
  created_by: string | null;
  created_at: string;
  planned_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  approval_request_id: string | null;
  error: string | null;
}

export interface ReorgRunInput {
  name: string;
  attribute?: string;
  renumber_on_conflict?: boolean;
  mapping: ReorgMappingRow[];
}

export interface ReorgItem {
  id: string;
  kind: ReorgItemKind;
  object_id: string;
  label: string | null;
  source_folder_id: string | null;
  new_parent_id: string | null;
  value: string | null;
  state: ReorgItemState;
  result: Record<string, unknown> | null;
  error: string | null;
  updated_at: string | null;
}

export interface ReorgItemPage {
  total: number;
  items: ReorgItem[];
}

export interface ReorgKindCounts {
  done: number;
  failed: number;
  skipped: number;
  planned: number;
}

export interface ReorgReport {
  run: ReorgRun;
  by_kind: Record<ReorgItemKind, ReorgKindCounts>;
  renumbered: { document_id: string; before: string | null; after: string | null }[];
  errors: { kind: ReorgItemKind; object_id: string; error: string }[];
}

export async function listReorgRuns(token: string): Promise<ReorgRun[]> {
  const response = await request("reorg-service", "runs", {}, token);
  return response.json();
}

export async function getReorgRun(token: string, id: string): Promise<ReorgRun> {
  const response = await request("reorg-service", `runs/${encodeURIComponent(id)}`, {}, token);
  return response.json();
}

export async function createReorgRun(token: string, body: ReorgRunInput): Promise<ReorgRun> {
  const response = await request("reorg-service", "runs", jsonInit(body), token);
  return response.json();
}

export async function updateReorgRun(
  token: string,
  id: string,
  body: ReorgRunInput
): Promise<ReorgRun> {
  const response = await request(
    "reorg-service",
    `runs/${encodeURIComponent(id)}`,
    { ...jsonInit(body), method: "PUT" },
    token
  );
  return response.json();
}

async function reorgRunAction(token: string, id: string, action: string): Promise<ReorgRun> {
  const response = await request(
    "reorg-service",
    `runs/${encodeURIComponent(id)}/${action}`,
    { method: "POST" },
    token
  );
  return response.json();
}

export const planReorgRun = (token: string, id: string) => reorgRunAction(token, id, "plan");
export const startReorgRun = (token: string, id: string) => reorgRunAction(token, id, "start");
export const pauseReorgRun = (token: string, id: string) => reorgRunAction(token, id, "pause");

export async function deleteReorgRun(token: string, id: string): Promise<void> {
  await request("reorg-service", `runs/${encodeURIComponent(id)}`, { method: "DELETE" }, token);
}

export async function listReorgItems(
  token: string,
  id: string,
  params: { kind?: ReorgItemKind; state?: ReorgItemState; limit?: number; offset?: number } = {}
): Promise<ReorgItemPage> {
  const query = new URLSearchParams();
  if (params.kind) query.set("kind", params.kind);
  if (params.state) query.set("state", params.state);
  query.set("limit", String(params.limit ?? 100));
  query.set("offset", String(params.offset ?? 0));
  const response = await request(
    "reorg-service",
    `runs/${encodeURIComponent(id)}/items?${query.toString()}`,
    {},
    token
  );
  return response.json();
}

export async function getReorgReport(token: string, id: string): Promise<ReorgReport> {
  const response = await request(
    "reorg-service",
    `runs/${encodeURIComponent(id)}/report`,
    {},
    token
  );
  return response.json();
}

// --- Signing authority (P109-S3, ADR 0293 Decision 2): permission-service ---------------

export type SigningKind = "schlusszeichnen" | "billigen";

export interface SigningRule {
  id: string;
  object_type_id: number | null;
  kinds: SigningKind[];
  principal_type: "role" | "group";
  principal_name: string;
  reserved: boolean;
  note: string;
  created_by: string;
  created_at: string;
}

export type SigningRuleInput = Omit<SigningRule, "id" | "created_by" | "created_at">;

export async function listSigningRules(token: string): Promise<SigningRule[]> {
  const response = await request("permission-service", "signing-authority/rules", {}, token);
  return response.json();
}

export async function createSigningRule(
  token: string,
  rule: SigningRuleInput
): Promise<SigningRule> {
  const response = await request(
    "permission-service",
    "signing-authority/rules",
    jsonInit(rule),
    token
  );
  return response.json();
}

export async function deleteSigningRule(token: string, ruleId: string): Promise<void> {
  await request(
    "permission-service",
    `signing-authority/rules/${encodeURIComponent(ruleId)}`,
    { method: "DELETE" },
    token
  );
}

// --- Aktenplan (P109-S5, ADR 0293 Decisions 4 and 6): object-type-service ---------------

export interface AktenplanVersion {
  id: number;
  number: number;
  status: "draft" | "released" | "superseded";
  note: string;
  created_by: string;
  created_at: string;
  released_by: string | null;
  released_at: string | null;
  units: number;
}

export interface AktenplanState {
  released: AktenplanVersion | null;
  draft: AktenplanVersion | null;
  versions: AktenplanVersion[];
}

export type Aussonderungsart = "A" | "B" | "V";

export interface AktenplanUnit {
  unit_id: string;
  parent_unit_id: string | null;
  kennzeichen: string;
  title: string;
  description: string;
  aussonderungsart: Aussonderungsart | null;
  retention_years: number | null;
  default_folder_type_id: number | null;
  stillgelegt: boolean;
  leaf: boolean;
}

export type AktenplanUnitInput = Omit<AktenplanUnit, "unit_id" | "leaf">;

export interface AktenplanDiff {
  new: AktenplanUnit[];
  changed: { unit: AktenplanUnit; fields: string[] }[];
  stillgelegt: AktenplanUnit[];
  removed: AktenplanUnit[];
}

export const AKTENPLAN_IMPORT_FIELDS = [
  "kennzeichen",
  "title",
  "parent",
  "level",
  "aussonderungsart",
  "retention_years",
  "description",
] as const;
export type AktenplanImportField = (typeof AKTENPLAN_IMPORT_FIELDS)[number];

export interface AktenplanImportRow {
  row: number;
  kennzeichen: string;
  title: string;
  status: "new" | "changed" | "unchanged" | "invalid";
  parent_kennzeichen: string | null;
  changes: string[];
  error: string | null;
}

export interface AktenplanImportResult {
  columns: string[];
  mapping: Partial<Record<AktenplanImportField, string>>;
  rows: AktenplanImportRow[];
  counts: Record<string, number>;
  applied: boolean;
}

export async function getAktenplan(token: string): Promise<AktenplanState> {
  const response = await request("object-type-service", "aktenplan", {}, token);
  return response.json();
}

export async function listAktenplanUnits(
  token: string,
  versionId: number
): Promise<AktenplanUnit[]> {
  const response = await request(
    "object-type-service",
    `aktenplan/versions/${versionId}/units`,
    {},
    token
  );
  return response.json();
}

export async function createAktenplanDraft(token: string, note = ""): Promise<AktenplanVersion> {
  const response = await request("object-type-service", "aktenplan/draft", jsonInit({ note }), token);
  return response.json();
}

export async function discardAktenplanDraft(token: string): Promise<void> {
  await request("object-type-service", "aktenplan/draft", { method: "DELETE" }, token);
}

export async function addAktenplanUnit(
  token: string,
  unit: AktenplanUnitInput
): Promise<AktenplanUnit> {
  const response = await request(
    "object-type-service",
    "aktenplan/draft/units",
    jsonInit(unit),
    token
  );
  return response.json();
}

export async function updateAktenplanUnit(
  token: string,
  unitId: string,
  changes: Partial<AktenplanUnitInput>
): Promise<AktenplanUnit> {
  const response = await request(
    "object-type-service",
    `aktenplan/draft/units/${encodeURIComponent(unitId)}`,
    { ...jsonInit(changes), method: "PUT" },
    token
  );
  return response.json();
}

export async function deleteAktenplanUnit(token: string, unitId: string): Promise<void> {
  await request(
    "object-type-service",
    `aktenplan/draft/units/${encodeURIComponent(unitId)}`,
    { method: "DELETE" },
    token
  );
}

export async function getAktenplanDiff(token: string): Promise<AktenplanDiff> {
  const response = await request("object-type-service", "aktenplan/draft/diff", {}, token);
  return response.json();
}

export async function releaseAktenplan(token: string): Promise<AktenplanVersion> {
  const response = await request(
    "object-type-service",
    "aktenplan/draft/release",
    { method: "POST" },
    token
  );
  return response.json();
}

// The table import: without `mapping` the columns and a guessed assignment;
// `apply` writes the valid rows into the draft.
export async function importAktenplanTable(
  token: string,
  file: File,
  mapping: Partial<Record<AktenplanImportField, string>> | null,
  apply: boolean
): Promise<AktenplanImportResult> {
  const params = new URLSearchParams({ filename: file.name });
  if (mapping) params.set("mapping", JSON.stringify(mapping));
  const response = await request(
    "object-type-service",
    `aktenplan/draft/import${apply ? "" : "/preview"}?${params}`,
    { method: "POST", body: file },
    token
  );
  return response.json();
}

// xdomea 0301/0302 (P109-S6b, ADR 0293 Decision 6): a received plan into the
// draft (with the receipt to send back), and the released plan as a 0301.
export interface AktenplanXdomeaImportResult {
  version: string;
  sender: string | null;
  bezeichnung: string;
  plan_version: string;
  counts: Record<string, number>;
  rows: AktenplanImportRow[];
  receipt: string | null;
}

export async function importAktenplanXdomea(
  token: string,
  file: File,
  ownName: string
): Promise<AktenplanXdomeaImportResult> {
  const params = new URLSearchParams({ own_name: ownName });
  const response = await request(
    "object-type-service",
    `aktenplan/xdomea/import?${params}`,
    { method: "POST", headers: { "Content-Type": "application/xml" }, body: file },
    token
  );
  return response.json();
}

export async function exportAktenplanXdomea(
  token: string,
  params: { version: "3.1.0" | "4.0.0"; sender: string; recipient: string; bezeichnung: string }
): Promise<Blob> {
  const query = new URLSearchParams(params);
  const response = await request(
    "object-type-service",
    `aktenplan/xdomea/export?${query}`,
    {},
    token
  );
  return response.blob();
}
