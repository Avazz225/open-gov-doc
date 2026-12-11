import { GATEWAY_BASE_URL, WEBDAV_CONNECTOR_BASE_URL } from "./config";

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
    // `{"errors": ["…"]}` (constraint and filing-structure checks): plain
    // German sentences, shown as text instead of JSON.
    if (Array.isArray(body?.detail?.errors)) return body.detail.errors.join(" ");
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

// SSO/automatic login (post-roadmap feature)

export interface SsoConfig {
  enabled: boolean;
}

export async function getSsoConfig(): Promise<SsoConfig> {
  const response = await request("auth-service", "sso-config");
  return response.json();
}

// SAML identity providers the login page offers (P105-S10, ADR 0284) -
// public, like `getSsoConfig`.
export interface SamlIdpPublic {
  alias: string;
  display_name: string;
}

export async function getSamlIdps(): Promise<SamlIdpPublic[]> {
  const response = await request("auth-service", "saml-idps/public");
  return response.json();
}

// `idp` (P105-S10): straight to that SAML identity provider.
export async function oidcAuthorize(
  redirectUri: string,
  state: string,
  idp?: string
): Promise<string> {
  const hint = idp ? `&idp=${encodeURIComponent(idp)}` : "";
  const response = await request(
    "auth-service",
    `oidc/authorize?redirect_uri=${encodeURIComponent(redirectUri)}&state=${encodeURIComponent(state)}${hint}`
  );
  const body = (await response.json()) as { authorization_url: string };
  return body.authorization_url;
}

export async function oidcCallback(code: string, redirectUri: string): Promise<TokenResponse> {
  const response = await request("auth-service", "oidc/callback", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code, redirect_uri: redirectUri }),
  });
  return response.json();
}

export async function logoutSession(refresh_token: string): Promise<void> {
  await request("auth-service", "logout", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token }),
  });
}

export interface CurrentUser {
  sub: string;
  username: string;
  email: string | null;
  realm_roles: string[];
  // A guest of another tenant (P105-S49, role `og-guest`): their home tenants.
  guest_home_tenants?: { id: string; display_name: string }[];
}

// The role of a guest token (auth-service, P105-S48/S49).
export const GUEST_ROLE = "og-guest";

export function isGuest(user: CurrentUser | null): boolean {
  return Boolean(user?.realm_roles.includes(GUEST_ROLE));
}

export async function getCurrentUser(token: string): Promise<CurrentUser> {
  const response = await request("auth-service", "me", {}, token);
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

// UI display language (8, Phase 47 Session 3) - same `/me/preferences`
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

export interface Folder {
  id: string;
  name: string;
  parent_id: string | null;
  object_type_id: number | null;
  attributes: Record<string, unknown>;
  deleted_at: string | null;
  // Personal trash (2.5, P15-S1).
  deleted_by: string | null;
  // Retention/forced deletion for folders (5.2/5.2a, since P7-S1b).
  retention_until: string | null;
  full_deletion: boolean;
  pending_deletion_reason: string | null;
  // P109-S6 (ADR 0293): the file's Aktenplan unit, Aktenzeichen and
  // Aussonderungsart.
  aktenplan_unit_id?: string | null;
  kennzeichen?: string | null;
  aussonderungsart?: string | null;
}

export async function listChildFolders(token: string, folderId: string): Promise<Folder[]> {
  const response = await request(
    "folder-service",
    `folders/${encodeURIComponent(folderId)}/children`,
    {},
    token
  );
  return response.json();
}

export async function createFolder(
  token: string,
  params: { name: string; parentId: string; objectTypeId?: number; aktenplanUnitId?: string }
): Promise<Folder> {
  const response = await request(
    "folder-service",
    "folders",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: params.name,
        parent_id: params.parentId,
        object_type_id: params.objectTypeId ?? null,
        // P109-S6: only when a file stands at an Aktenplan unit.
        ...(params.aktenplanUnitId ? { aktenplan_unit_id: params.aktenplanUnitId } : {}),
      }),
    },
    token
  );
  return response.json();
}

export async function renameFolder(token: string, folderId: string, name: string): Promise<Folder> {
  const response = await request(
    "folder-service",
    `folders/${encodeURIComponent(folderId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    },
    token
  );
  return response.json();
}

// Moving folders via drag & drop (8, P23-S4) - separate function instead of
// reusing `renameFolder`, since this is semantically a different operation
// (parent folder instead of name) - the endpoint itself already existed
// unchanged before (`FolderUpdate.parent_id`), just without a frontend
// integration.
export async function moveFolder(
  token: string,
  folderId: string,
  newParentId: string
): Promise<Folder> {
  const response = await request(
    "folder-service",
    `folders/${encodeURIComponent(folderId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ parent_id: newParentId }),
    },
    token
  );
  return response.json();
}

// Bulk metadata editing (8, P14-S12) - folder counterpart to
// `updateDocumentMetadata`; previously there was no dedicated function for
// this (only `renameFolder`, which sets exclusively `name`). Same
// full-replace semantics as the document counterpart - `attributes` replaces
// the entire existing value, no server-side merge.
export async function updateFolderAttributes(
  token: string,
  folderId: string,
  attributes: Record<string, unknown>
): Promise<Folder> {
  const response = await request(
    "folder-service",
    `folders/${encodeURIComponent(folderId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ attributes }),
    },
    token
  );
  return response.json();
}

export async function deleteFolder(token: string, folderId: string): Promise<void> {
  await request(
    "folder-service",
    `folders/${encodeURIComponent(folderId)}`,
    { method: "DELETE" },
    token
  );
}

// Deletion request workflow for regular users (5.2, since P7-S1c) - two
// possible outcomes, same wrapper pattern for folders and documents:
// executed immediately, or deferred via the four-eyes principle (action type
// `folder.delete`/`document.delete`, independent of the already-existing
// retention-triggered forced deletion).
export interface FolderTrashResult {
  status: "trashed" | "pending_approval";
  folder: Folder | null;
  approval_request_id: string | null;
}

export async function trashFolder(
  token: string,
  folderId: string): Promise<FolderTrashResult> {
  const response = await request(
    "folder-service",
    `folders/${encodeURIComponent(folderId)}/trash`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    },
    token
  );
  return response.json();
}

export interface DocumentTrashResult {
  status: "trashed" | "pending_approval";
  document: DocumentSummary | null;
  approval_request_id: string | null;
}

export async function trashDocument(
  token: string,
  documentId: string): Promise<DocumentTrashResult> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/trash`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    },
    token
  );
  return response.json();
}

export async function restoreFolder(token: string, folderId: string): Promise<Folder> {
  const response = await request(
    "folder-service",
    `folders/${encodeURIComponent(folderId)}/restore`,
    { method: "POST" },
    token
  );
  return response.json();
}

export async function listDeletedFolders(token: string, parentId: string): Promise<Folder[]> {
  const response = await request(
    "folder-service",
    `folders/deleted?parent_id=${encodeURIComponent(parentId)}`,
    {},
    token
  );
  return response.json();
}

// Trash family (2.5, P15-S1) - installation-wide views instead of the
// folder-scoped listing above. "personal" needs no role (only the user's own
// deletion markers), "admin" requires the deletion-administration role
// server-side (403 otherwise).
export type TrashScope = "personal" | "admin";

export async function listDeletedFoldersGlobal(
  token: string,
  scope: TrashScope
): Promise<Folder[]> {
  const response = await request(
    "folder-service",
    `folders/deleted?scope=${encodeURIComponent(scope)}`,
    {},
    token
  );
  return response.json();
}

export async function purgeFolder(token: string, folderId: string): Promise<void> {
  await request(
    "folder-service",
    `folders/${encodeURIComponent(folderId)}/purge`,
    { method: "POST" },
    token
  );
}

export async function putFolderRetention(
  token: string,
  folderId: string,
  params: {
    retentionUntil: string | null;
    fullDeletion: boolean;
    reason?: string | null;
    notifyEmail?: string | null;
  }
): Promise<Folder> {
  const response = await request(
    "folder-service",
    `folders/${encodeURIComponent(folderId)}/retention`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        retention_until: params.retentionUntil,
        full_deletion: params.fullDeletion,
        reason: params.reason ?? null,
        notify_email: params.notifyEmail ?? null,
      }),
    },
    token
  );
  return response.json();
}

// Deletion-reason catalog (post-roadmap phase 31 session 1, ADR 0112) -
// folder-service's own independently configurable copy, same shape as
// document-service's `RetentionConfig`/`getRetentionConfig`.
export async function getFolderRetentionConfig(token: string): Promise<RetentionConfig> {
  const response = await request("folder-service", "retention-config", {}, token);
  return response.json();
}

export interface FolderLegalHold {
  id: string;
  folder_id: string;
  reason: string | null;
  set_by: string;
  set_at: string;
  released_by: string | null;
  released_at: string | null;
}

export async function listFolderLegalHolds(
  token: string,
  folderId: string,
  activeOnly = false
): Promise<FolderLegalHold[]> {
  const response = await request(
    "folder-service",
    `legal-holds?folder_id=${encodeURIComponent(folderId)}&active_only=${activeOnly}`,
    {},
    token
  );
  return response.json();
}

export async function createFolderLegalHold(
  token: string,
  params: { folderId: string; reason?: string | null }
): Promise<FolderLegalHold> {
  const response = await request(
    "folder-service",
    "legal-holds",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        folder_id: params.folderId,
        reason: params.reason ?? null,
      }),
    },
    token
  );
  return response.json();
}

export async function releaseFolderLegalHold(
  token: string,
  holdId: string): Promise<FolderLegalHold> {
  const response = await request(
    "folder-service",
    `legal-holds/${encodeURIComponent(holdId)}/release`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    },
    token
  );
  return response.json();
}

// Hand folders (14.2, post-roadmap phase 31 session 7, ADR 0118) - a
// folder's reference (not copy) to a document living elsewhere in the
// hierarchy. `add`/`remove` require `folder.write` on the folder, `list`
// requires `folder.read` (folder-service, resource-scoped).
export interface FolderDocumentReference {
  document_id: string;
  added_by: string;
  added_at: string;
  removed_by: string | null;
  removed_at: string | null;
  current_version_number: number | null;
  document_deleted_at: string | null;
}

export async function listFolderDocumentReferences(
  token: string,
  folderId: string
): Promise<FolderDocumentReference[]> {
  const response = await request(
    "folder-service",
    `folders/${encodeURIComponent(folderId)}/document-references`,
    {},
    token
  );
  return response.json();
}

export async function addFolderDocumentReference(
  token: string,
  folderId: string,
  params: { documentId: string }
): Promise<FolderDocumentReference> {
  const response = await request(
    "folder-service",
    `folders/${encodeURIComponent(folderId)}/document-references`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document_id: params.documentId }),
    },
    token
  );
  return response.json();
}

export async function removeFolderDocumentReference(
  token: string,
  folderId: string,
  documentId: string): Promise<FolderDocumentReference> {
  const response = await request(
    "folder-service",
    `folders/${encodeURIComponent(folderId)}/document-references/${encodeURIComponent(documentId)}`,
    {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    },
    token
  );
  return response.json();
}

export interface ObjectTypeAttribute {
  name: string;
  type?: string;
  required?: boolean;
  min?: number;
  max?: number;
  pattern?: string;
  // Computed attribute (P102-S4, ADR 0276): the server sets the value from
  // this expression on every save - read-only in forms.
  computed?: string;
  // Value list (P108-S3, ADR 0292) - only for `type: "choice"`: the stored
  // value is the entry's key, a list of keys with `multiple`.
  value_list?: string;
  multiple?: boolean;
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
  entries: ValueListEntry[];
}

// All entries, deactivated ones included: a stored value must show its label
// even after its entry was deactivated.
export async function getValueList(token: string, name: string): Promise<ValueList> {
  const response = await request(
    "object-type-service",
    `value-lists/${encodeURIComponent(name)}`,
    {},
    token
  );
  return response.json();
}

// Live preview of a type's computed attributes for the values entered so
// far (P102-S4). Stores nothing; saving computes again on the server.
export async function computeAttributes(
  token: string,
  objectTypeId: number,
  attributes: Record<string, unknown>
): Promise<{ attributes: Record<string, unknown>; computed: string[] }> {
  const response = await request(
    "object-type-service",
    `object-types/${objectTypeId}/compute`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ attributes }),
    },
    token
  );
  return response.json();
}

export interface ObjectType {
  id: number;
  name: string;
  applies_to: string;
  attributes: ObjectTypeAttribute[];
  icon: string | null;
  // Reference-number generator (2.2, since P5e-S1/S3) - only set for
  // applies_to="document". kennzeichen_display_override is a tri-state:
  // null/undefined = the global default (KennzeichenConfig) applies, see
  // lib/kennzeichen.ts.
  kennzeichen_format?: string | null;
  kennzeichen_display_override?: boolean | null;
  // Classified-document classification level (2.5, P15-S1, multi-level since
  // P17-S2, 14.2) - only for applies_to="document".
  classification_level?: string | null;
  // P109-S6 (ADR 0293), folder types: a new file names an Aktenplan unit.
  requires_aktenplan_unit?: boolean;
}

// The released Aktenplan's units (P109-S6, ADR 0293): files are created at a
// leaf unit that isn't stillgelegt.
export interface AktenplanUnit {
  unit_id: string;
  parent_unit_id: string | null;
  kennzeichen: string;
  title: string;
  aussonderungsart: string | null;
  retention_years: number | null;
  stillgelegt: boolean;
  leaf: boolean;
}

export async function listReleasedAktenplanUnits(token: string): Promise<AktenplanUnit[]> {
  const response = await request("object-type-service", "aktenplan/released/units", {}, token);
  return response.json();
}

export interface KennzeichenConfig {
  show_before_filename: boolean;
  updated_at: string;
}

export async function getKennzeichenConfig(token: string): Promise<KennzeichenConfig> {
  const response = await request("object-type-service", "kennzeichen-config", {}, token);
  return response.json();
}

export async function getObjectType(token: string, objectTypeId: number): Promise<ObjectType> {
  const response = await request(
    "object-type-service",
    `object-types/${objectTypeId}`,
    {},
    token
  );
  return response.json();
}

export async function listObjectTypes(
  token: string,
  appliesTo?: "document" | "folder"
): Promise<ObjectType[]> {
  const query = appliesTo ? `?applies_to=${appliesTo}` : "";
  const response = await request("object-type-service", `object-types${query}`, {}, token);
  return response.json();
}

// Form layouts (2.2b, since P5b-S2/ADR 0014) - since P5b-S4 they control the
// arrangement of attribute fields in the metadata panel, search form, and
// upload dialog. `is_custom: false` means "generated smart layout, not
// saved", `true` means "override saved via the admin-UI layout designer" -
// not meaningful for plain display here, included only for completeness.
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

export interface DocumentSummary {
  id: string;
  title: string;
  folder_id: string | null;
  object_type_id: number | null;
  attributes: Record<string, unknown>;
  current_version_number: number;
  deleted_at: string | null;
  // Personal trash (2.5, P15-S1).
  deleted_by: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
  // Retention/forced deletion (5.2/5.2a, since P7-S1).
  retention_until: string | null;
  full_deletion: boolean;
  pending_deletion_reason: string | null;
  // Draft / pre-registration lifecycle (post-roadmap phase 31 session 2,
  // ADR 0113) - `null` while a draft, set once at creation (non-draft) or
  // via `registerDocument()` below.
  registered_at: string | null;
  // Classification level (14.2, post-roadmap phase 31 session 3, ADR 0114)
  // - `null` = unclassified. See `setDocumentClassificationLevel()` below.
  classification_level: string | null;
  // Typed cross-reference (14.2, post-roadmap phase 31 session 4, ADR 0115)
  // - `"redaction"` for a redacted copy, `null` otherwise. See
  // `redactDocument()`/`listDerivedDocuments()` below.
  derivation_type: string | null;
  // Provenance of an imported record (P105-S2/S6, ADR 0283): the legacy
  // system's values beside OG Doc's own `created_at`/`created_by`.
  provenance?: Provenance | null;
  // Paper items (P108-S6, ADR 0292): `paper` has no file, `hybrid` a scan of
  // its paper; where the paper lies and who has it lent.
  medium?: DocumentMedium;
  location_key?: string | null;
  lent_to?: string | null;
  lent_at?: string | null;
  lent_due?: string | null;
}

export type DocumentMedium = "electronic" | "paper" | "hybrid";

// What import-service records about where a document came from (ADR 0283).
// Only import-service may write it; read-only everywhere else.
export interface Provenance {
  system?: string;
  source_id?: string;
  path?: string;
  run_id?: string;
  created_at?: string;
  created_by?: string;
  modified_at?: string;
  comment?: string;
  test?: boolean;
  extra?: {
    xdomea?: { package?: string; version?: string; message?: string; uuid?: string; kennzeichen?: string };
    cmis?: { series_id?: string; type?: string; version_labels?: (string | null)[] };
    [key: string]: unknown;
  };
}

export async function listDocumentsInFolder(
  token: string,
  folderId: string,
  // `registered` (post-roadmap phase 31 session 7, ADR 0118) - omitted
  // (default) is unfiltered, unchanged behavior for every existing caller.
  // `false` = only still-unregistered drafts, the basis for a work-tray
  // view.
  registered?: boolean
): Promise<DocumentSummary[]> {
  const query =
    registered === undefined
      ? `documents?folder_id=${encodeURIComponent(folderId)}`
      : `documents?folder_id=${encodeURIComponent(folderId)}&registered=${registered}`;
  const response = await request("document-service", query, {}, token);
  return response.json();
}

export async function uploadDocument(
  token: string,
  params: {
    file: File;
    title: string;
    folderId: string;
    objectTypeId?: number;
    // A multiple choice (P108-S3) is a list of keys.
    attributes?: Record<string, string | string[]>;
    // Draft / pre-registration lifecycle (post-roadmap phase 31 session 2,
    // ADR 0113) - defaults to false, matching the server-side default.
    draft?: boolean;
    // A detached signature of another document (P92-S4, ADR 0248): stored
    // as derived from that document's version so signature-service checks
    // the pair.
    signs?: { documentId: string; versionNumber: number };
    // Batch scanning (P103-S2b, ADR 0281): ocr-service splits the scan into
    // its documents; the mode says how blank pages act.
    batchSplit?: BatchSplitMode;
  }
): Promise<DocumentSummary> {
  const formData = new FormData();
  if (params.signs) {
    formData.append("derived_from_document_id", params.signs.documentId);
    formData.append("derived_from_version_number", String(params.signs.versionNumber));
    formData.append("derivation_type", "signature");
  }
  formData.append("file", params.file);
  formData.append("title", params.title);
  formData.append("folder_id", params.folderId);
  if (params.objectTypeId !== undefined) {
    formData.append("object_type_id", String(params.objectTypeId));
    formData.append("attributes", JSON.stringify(params.attributes ?? {}));
  }
  if (params.draft) {
    formData.append("draft", "true");
  }
  if (params.batchSplit) {
    formData.append("batch_split", params.batchSplit);
  }

  const response = await request(
    "document-service",
    "documents",
    { method: "POST", body: formData },
    token
  );
  return response.json();
}

export async function updateDocumentMetadata(
  token: string,
  documentId: string,
  params: { title?: string; attributes?: Record<string, unknown> }
): Promise<DocumentSummary> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
    },
    token
  );
  return response.json();
}

// Draft / pre-registration lifecycle (post-roadmap phase 31 session 2, ADR
// 0113) - assigns the reference number for a document created with
// `draft: true` (see uploadDocument above).
export async function registerDocument(
  token: string,
  documentId: string): Promise<DocumentSummary> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/register`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    },
    token
  );
  return response.json();
}

// Work tray promotion (14.2, post-roadmap phase 31 session 7, ADR 0118) -
// register plus an optional move to a real destination folder, as one
// atomic action. `targetFolderId` omitted is identical to `registerDocument`
// above.
export async function promoteDocument(
  token: string,
  documentId: string,
  params: { targetFolderId?: string | null }
): Promise<DocumentSummary> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/promote`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        target_folder_id: params.targetFolderId ?? null,
      }),
    },
    token
  );
  return response.json();
}

// Classification level (14.2, post-roadmap phase 31 session 3, ADR 0114) -
// set/raise only, gated server-side by `admin.classification`.
export async function setDocumentClassificationLevel(
  token: string,
  documentId: string,
  classificationLevel: string): Promise<DocumentSummary> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/classification-level`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        classification_level: classificationLevel,
      }),
    },
    token
  );
  return response.json();
}

// Document redaction (14.2, post-roadmap phase 31 session 4, ADR 0115).
export interface RedactionRegion {
  page_number: number;
  x: number;
  y: number;
  width: number;
  height: number;
}

export async function getRedactionPreviewPageCount(
  token: string,
  documentId: string
): Promise<number> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/redaction-preview/page-count`,
    {},
    token
  );
  const body = await response.json();
  return body.page_count;
}

export async function getRedactionPreviewPageImage(
  token: string,
  documentId: string,
  pageNumber: number
): Promise<Blob> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/redaction-preview/page-image` +
      `?page_number=${pageNumber}`,
    {},
    token
  );
  return response.blob();
}

export async function redactDocument(
  token: string,
  documentId: string,
  regions: RedactionRegion[]): Promise<DocumentSummary> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/redact`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ regions }),
    },
    token
  );
  return response.json();
}

// Batch scanning (P103-S2b, ADR 0281).
export type BatchSplitMode = "simplex" | "duplex" | "separator";

export interface BatchSplit {
  document_id: string;
  mode: BatchSplitMode;
  status: "running" | "done" | "unchanged" | "failed";
  page_count: number;
  parts: { document_id: string; title: string; pages: number[] }[];
  separators: number[];
  blank_pages: number[];
  disposition: "trashed" | "pending_approval" | "kept" | null;
  error: string | null;
}

// null while ocr-service hasn't recorded the split yet (404).
export async function getBatchSplit(token: string, documentId: string): Promise<BatchSplit | null> {
  try {
    const response = await request(
      "ocr-service",
      `batch-splits/${encodeURIComponent(documentId)}`,
      {},
      token
    );
    return response.json();
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

// The separator sheet to print (a PDF from rendering-service).
export async function downloadSeparatorSheet(token: string): Promise<Blob> {
  const response = await request("rendering-service", "render/separator-sheet", {}, token);
  return response.blob();
}

// E-invoices (P103-S2, ADR 0280): what document-service read from a version
// that is an XRechnung (UBL/CII) or a ZUGFeRD/Factur-X PDF. Amounts are
// decimal strings ("1433.95"), dates ISO dates.
export interface EinvoiceParty {
  name: string | null;
  trading_name: string | null;
  vat_id: string | null;
  street: string | null;
  postcode: string | null;
  city: string | null;
  country: string | null;
  email: string | null;
}

export interface EinvoiceData {
  syntax: string;
  carrier: "xml" | "pdf";
  number: string | null;
  issue_date: string | null;
  due_date: string | null;
  currency: string | null;
  buyer_reference: string | null;
  order_reference: string | null;
  payment_reference: string | null;
  iban: string | null;
  bic: string | null;
  seller: EinvoiceParty;
  buyer: EinvoiceParty;
  lines: { name: string | null; quantity: string | null; line_total: string | null }[];
  totals: {
    net: string | null;
    tax: string | null;
    gross: string | null;
    payable: string | null;
  };
  attachments: { description: string | null; filename: string | null }[];
}

export interface EinvoiceInfo {
  document_id: string;
  version_number: number;
  format_name: string;
  kind: string;
  number: string | null;
  invoice: EinvoiceData;
}

// null when the version isn't an e-invoice (404).
export async function getVersionEinvoice(
  token: string,
  documentId: string,
  versionNumber: number
): Promise<EinvoiceInfo | null> {
  try {
    const response = await request(
      "document-service",
      `documents/${encodeURIComponent(documentId)}/versions/${versionNumber}/einvoice`,
      {},
      token
    );
    return response.json();
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

export async function listDerivedDocuments(
  token: string,
  documentId: string
): Promise<DocumentSummary[]> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/derived`,
    {},
    token
  );
  return response.json();
}

// Retention/legal hold/forced deletion (5.2/5.2a, since P7-S1).
export async function putDocumentRetention(
  token: string,
  documentId: string,
  params: {
    retentionUntil: string | null;
    fullDeletion: boolean;
    reason?: string | null;
    notifyEmail?: string | null;
  }
): Promise<DocumentSummary> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/retention`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        retention_until: params.retentionUntil,
        full_deletion: params.fullDeletion,
        reason: params.reason ?? null,
        notify_email: params.notifyEmail ?? null,
      }),
    },
    token
  );
  return response.json();
}

// Deletion-reason catalog (post-roadmap phase 31 session 1, ADR 0112) - the
// catalog is a UX convenience only (curated `<select>` options plus an
// always-available "other" free-text fallback), never an enum enforced by
// the backend, which still just requires a non-empty string.
export interface RetentionConfig {
  deletion_reason_required: boolean;
  reminder_lead_days: number | null;
  deletion_reason_catalog: string[];
  updated_at: string;
}

export async function getRetentionConfig(token: string): Promise<RetentionConfig> {
  const response = await request("document-service", "retention-config", {}, token);
  return response.json();
}

export async function restoreDocument(token: string, documentId: string): Promise<DocumentSummary> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/restore`,
    { method: "POST" },
    token
  );
  return response.json();
}

export async function listDeletedDocuments(
  token: string,
  folderId: string
): Promise<DocumentSummary[]> {
  const response = await request(
    "document-service",
    `documents/deleted?folder_id=${encodeURIComponent(folderId)}`,
    {},
    token
  );
  return response.json();
}

// Trash family (2.5, P15-S1) - installation-wide views. "admin" shows the
// regular, non-classified trash, "admin_classified" the structurally
// separate classified-documents trash (each with its own server-side
// checked role, 403 without it).
export type DocumentTrashScope = "personal" | "admin" | "admin_classified";

export async function listDeletedDocumentsGlobal(
  token: string,
  scope: DocumentTrashScope
): Promise<DocumentSummary[]> {
  const response = await request(
    "document-service",
    `documents/deleted?scope=${encodeURIComponent(scope)}`,
    {},
    token
  );
  return response.json();
}

export async function purgeDocument(token: string, documentId: string): Promise<void> {
  await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/purge`,
    { method: "POST" },
    token
  );
}

// Quarantine area (2.5/10.3, P15-S2) - infected (or classified as such)
// uploads that never became a document (see virus-scan-service main.py).
// "released"/"purged" are terminal states, no further transition.
export interface ScanResult {
  id: string;
  document_id: string | null;
  filename: string;
  content_type: string | null;
  size_bytes: number;
  checksum_sha256: string;
  status: "clean" | "infected" | "released" | "purged";
  threat_name: string | null;
  engine: string;
  quarantine_object_key: string | null;
  created_by: string | null;
  scanned_at: string;
  resolved_by: string | null;
  resolved_at: string | null;
}

export async function listQuarantinedScans(token: string): Promise<ScanResult[]> {
  const response = await request("virus-scan-service", "scans?status=infected", {}, token);
  return response.json();
}

export async function releaseQuarantinedScan(
  token: string,
  scanId: string,
  params: {
    title: string;
    folderId?: string;
    objectTypeId?: number;
    attributes?: Record<string, unknown>;
  }
): Promise<ScanResult> {
  const response = await request(
    "virus-scan-service",
    `scans/${encodeURIComponent(scanId)}/release`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: params.title,
        folder_id: params.folderId ?? null,
        object_type_id: params.objectTypeId ?? null,
        attributes: params.attributes ?? {},
      }),
    },
    token
  );
  return response.json();
}

export async function purgeQuarantinedScan(token: string, scanId: string): Promise<void> {
  await request(
    "virus-scan-service",
    `scans/${encodeURIComponent(scanId)}/purge`,
    { method: "POST" },
    token
  );
}

// Inbox/outbox (2.5/3.3, P15-S3) - technical receipt/dispatch of external
// correspondence, review/assignment by the mailroom role (see mail-connector
// main.py).
export interface InboundAttachment {
  id: number;
  filename: string;
  content_type: string | null;
  size_bytes: number;
  scan_status: "clean" | "infected";
  scan_id: string;
  resulting_document_id: string | null;
}

// Multi-inbox model & routing between mailboxes (14.2, post-roadmap phase 31
// sessions 12a/12b) - `MailboxInfo` deliberately excludes credential fields
// (mail-connector's `GET /mailboxes` never returns them, see ADR 0123).
export interface MailboxInfo {
  id: string;
  name: string;
  kind: "central" | "departmental";
  owning_group_id: string | null;
  enabled?: boolean;
  // P103-S1: a Microsoft 365 mailbox can send outbound mail as itself.
  inbound_protocol?: "pop3" | "imap" | "graph";
  sender_address?: string | null;
}

export interface RoutingLogEntry {
  id: number;
  from_mailbox_id: string;
  to_mailbox_id: string;
  routed_by: string;
  routed_at: string;
  reason: string | null;
}

// Searchable, standalone cross-message "Postbuch" register (14.2,
// post-roadmap phase 31 session 12c) - one row per routing hop across every
// message, unlike `RoutingLogEntry` which is embedded per-message.
export interface RoutingLogEntryWithMessage {
  id: number;
  message_id: string;
  from_mailbox_id: string;
  to_mailbox_id: string;
  routed_by: string;
  routed_at: string;
  reason: string | null;
  message_subject: string;
  message_from_address: string;
  message_current_mailbox_id: string;
  message_status: "unassigned" | "proposed_match" | "confirmed" | "rejected";
}

export interface InboundMessage {
  id: string;
  mailbox_id: string;
  from_address: string;
  subject: string;
  body_text: string;
  received_at: string;
  status: "unassigned" | "proposed_match" | "confirmed" | "rejected";
  match_type: "kennzeichen" | "vorgangsnummer" | null;
  match_value: string | null;
  proposed_target_type: "document" | "case" | null;
  proposed_target_id: string | null;
  match_candidates: string[];
  confirmed_by: string | null;
  confirmed_at: string | null;
  rejected_reason: string | null;
  attachments: InboundAttachment[];
  routing_log: RoutingLogEntry[];
}

export interface OutboundMessage {
  id: string;
  to_address: string;
  subject: string;
  body: string;
  related_document_id: string | null;
  related_case_id: string | null;
  sent_by: string;
  sent_at: string;
  status: "sent" | "failed";
  error_message: string | null;
}

// Mail lists are paged since P95-S1c (newest first, 100 per page by default).
export const MAIL_PAGE_SIZE = 100;

interface MailPage {
  limit?: number;
  offset?: number;
}

function setPage(query: URLSearchParams, page?: MailPage) {
  query.set("limit", String(page?.limit ?? MAIL_PAGE_SIZE));
  if (page?.offset) query.set("offset", String(page.offset));
}

export async function listInboundMessages(
  token: string,
  params?: { statusFilter?: string; mailboxId?: string } & MailPage
): Promise<InboundMessage[]> {
  const query = new URLSearchParams();
  if (params?.statusFilter) query.set("status_filter", params.statusFilter);
  if (params?.mailboxId) query.set("mailbox_id", params.mailboxId);
  setPage(query, params);
  const queryString = query.toString();
  const response = await request(
    "mail-connector",
    queryString ? `inbound?${queryString}` : "inbound",
    {},
    token
  );
  return response.json();
}

export async function listMailboxes(token: string): Promise<MailboxInfo[]> {
  const response = await request("mail-connector", "mailboxes", {}, token);
  return response.json();
}

export async function routeInboundMessage(
  token: string,
  messageId: string,
  params: { targetMailboxId: string; reason?: string }
): Promise<InboundMessage> {
  const response = await request(
    "mail-connector",
    `inbound/${encodeURIComponent(messageId)}/route`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        target_mailbox_id: params.targetMailboxId,
        reason: params.reason ?? null,
      }),
    },
    token
  );
  return response.json();
}

export async function searchRoutingLog(
  token: string,
  params?: { mailboxId?: string; routedBy?: string; q?: string } & MailPage
): Promise<RoutingLogEntryWithMessage[]> {
  const query = new URLSearchParams();
  if (params?.mailboxId) query.set("mailbox_id", params.mailboxId);
  if (params?.routedBy) query.set("routed_by", params.routedBy);
  if (params?.q) query.set("q", params.q);
  setPage(query, params);
  const queryString = query.toString();
  const response = await request(
    "mail-connector",
    queryString ? `routing-log?${queryString}` : "routing-log",
    {},
    token
  );
  return response.json();
}

export async function confirmInboundMatch(
  token: string,
  messageId: string,
  params: { title: string; folderId?: string }
): Promise<InboundMessage> {
  const response = await request(
    "mail-connector",
    `inbound/${encodeURIComponent(messageId)}/confirm-match`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: params.title, folder_id: params.folderId ?? null }),
    },
    token
  );
  return response.json();
}

export async function assignInboundMessage(
  token: string,
  messageId: string,
  params: { title: string; folderId: string; caseId?: string }
): Promise<InboundMessage> {
  const response = await request(
    "mail-connector",
    `inbound/${encodeURIComponent(messageId)}/assign`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: params.title,
        folder_id: params.folderId,
        case_id: params.caseId ?? null,
      }),
    },
    token
  );
  return response.json();
}

export async function rejectInboundMessage(
  token: string,
  messageId: string,
  reason?: string
): Promise<InboundMessage> {
  const response = await request(
    "mail-connector",
    `inbound/${encodeURIComponent(messageId)}/reject`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reason: reason ?? null }),
    },
    token
  );
  return response.json();
}

export async function sendOutboundMessage(
  token: string,
  params: {
    toAddress: string;
    subject: string;
    body: string;
    relatedDocumentId?: string;
    relatedCaseId?: string;
    // P103-S1: send through this Microsoft 365 mailbox, from its address.
    fromMailboxId?: string;
  }
): Promise<OutboundMessage> {
  const response = await request(
    "mail-connector",
    "outbound",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        to_address: params.toAddress,
        subject: params.subject,
        body: params.body,
        related_document_id: params.relatedDocumentId ?? null,
        related_case_id: params.relatedCaseId ?? null,
        from_mailbox_id: params.fromMailboxId ?? null,
      }),
    },
    token
  );
  return response.json();
}

export async function listOutboundMessages(
  token: string,
  page?: MailPage
): Promise<OutboundMessage[]> {
  const query = new URLSearchParams();
  setPage(query, page);
  const response = await request("mail-connector", `outbound?${query.toString()}`, {}, token);
  return response.json();
}

// Contacts (2.5/4.4/7.4, P15-S4) - directory for finding other employees,
// always available locally, optionally across installations via the
// Federation Hub (see auth-service main.py).
export interface DirectoryEntry {
  id: string;
  username: string;
  email: string | null;
  first_name: string | null;
  last_name: string | null;
}

export interface FederatedDirectoryEntry extends DirectoryEntry {
  installation_id: string;
  installation_display_name: string;
}

export interface DirectoryFederationStatus {
  enabled: boolean;
  peer_installation_count: number;
}

export async function searchDirectory(token: string, q: string): Promise<DirectoryEntry[]> {
  const response = await request(
    "auth-service",
    `users/directory?q=${encodeURIComponent(q)}`,
    {},
    token
  );
  return response.json();
}

export async function getDirectoryFederationStatus(
  token: string
): Promise<DirectoryFederationStatus> {
  const response = await request("auth-service", "users/directory/federation-status", {}, token);
  return response.json();
}

export async function searchFederatedDirectory(
  token: string,
  q: string
): Promise<FederatedDirectoryEntry[]> {
  const response = await request(
    "auth-service",
    `users/directory/federated?q=${encodeURIComponent(q)}`,
    {},
    token
  );
  return response.json();
}

export interface LegalHold {
  id: string;
  document_id: string;
  reason: string | null;
  set_by: string;
  set_at: string;
  released_by: string | null;
  released_at: string | null;
}

export async function listLegalHolds(
  token: string,
  documentId: string,
  activeOnly = false
): Promise<LegalHold[]> {
  const response = await request(
    "document-service",
    `legal-holds?document_id=${encodeURIComponent(documentId)}&active_only=${activeOnly}`,
    {},
    token
  );
  return response.json();
}

export async function createLegalHold(
  token: string,
  params: { documentId: string; reason?: string | null }
): Promise<LegalHold> {
  const response = await request(
    "document-service",
    "legal-holds",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        document_id: params.documentId,
        reason: params.reason ?? null,
      }),
    },
    token
  );
  return response.json();
}

export async function releaseLegalHold(
  token: string,
  holdId: string): Promise<LegalHold> {
  const response = await request(
    "document-service",
    `legal-holds/${encodeURIComponent(holdId)}/release`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    },
    token
  );
  return response.json();
}

// Records quarantine (14.2, post-roadmap phase 31 session 5, ADR 0116) - a
// fourth, independent lifecycle axis alongside legal hold: restricted
// visibility (quarantined documents disappear from folder listings, see
// document-service.md) plus an optional auto-delete schedule. `list`/
// `create`/`release` are all gated server-side by `admin.records_quarantine`.
export interface RecordsQuarantine {
  id: string;
  document_id: string;
  reason: string | null;
  auto_delete_at: string | null;
  set_by: string;
  set_at: string;
  released_by: string | null;
  released_at: string | null;
}

export async function listRecordsQuarantine(
  token: string,
  documentId?: string,
  activeOnly = false
): Promise<RecordsQuarantine[]> {
  // `documentId` optional (Post-Roadmap Phase 36 Session 2) - the backend's
  // own `document_id` query param has always been optional (`str | None`),
  // powering the installation-wide cross-folder browsing view
  // (`RecordsQuarantineOverviewPane.tsx`) with no new endpoint needed.
  const query = new URLSearchParams();
  if (documentId) query.set("document_id", documentId);
  query.set("active_only", String(activeOnly));
  const response = await request(
    "document-service",
    `records-quarantine?${query.toString()}`,
    {},
    token
  );
  return response.json();
}

export async function createRecordsQuarantine(
  token: string,
  params: { documentId: string; reason?: string | null; autoDeleteAt?: string | null }
): Promise<RecordsQuarantine> {
  const response = await request(
    "document-service",
    "records-quarantine",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        document_id: params.documentId,
        reason: params.reason ?? null,
        auto_delete_at: params.autoDeleteAt ?? null,
      }),
    },
    token
  );
  return response.json();
}

export async function releaseRecordsQuarantine(
  token: string,
  quarantineId: string): Promise<RecordsQuarantine> {
  const response = await request(
    "document-service",
    `records-quarantine/${encodeURIComponent(quarantineId)}/release`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    },
    token
  );
  return response.json();
}

export async function downloadDocument(token: string, documentId: string): Promise<Blob> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/content`,
    {},
    token
  );
  return response.blob();
}

export interface DocumentVersion {
  version_number: number;
  filename: string;
  content_type: string | null;
  size_bytes: number;
  checksum_sha256: string;
  is_conflict: boolean;
  based_on_version_number: number | null;
  comment: string | null;
  created_by: string;
  created_at: string;
  // Classification-level snapshot at check-in time (post-roadmap phase 31
  // session 3, ADR 0114) - never retroactively updated by a later raise on
  // the owning document, see `Document.classification_level` below.
  classification_level: string | null;
  // The legacy system's author, date and comment of an imported version
  // (P105-S2/S6).
  provenance?: Provenance | null;
}

// Version history (P5-S3, user request) - the backend has existed since
// document-service's check-in function, it just wasn't visible in the
// user UI until now.
export async function listDocumentVersions(
  token: string,
  documentId: string
): Promise<DocumentVersion[]> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/versions`,
    {},
    token
  );
  return response.json();
}

export async function downloadDocumentVersion(
  token: string,
  documentId: string,
  versionNumber: number
): Promise<Blob> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/versions/${versionNumber}/content`,
    {},
    token
  );
  return response.blob();
}

// PDF export with export history (post-roadmap phase 28, ADR 0107) - the
// document's current version plus its export history, merged server-side
// by rendering-service. The history position is a server-side setting
// (document-service `GET/PUT /export-config`), not a per-request choice.
// `annotations: "visible"` (P102-S3, ADR 0275): the annotations the caller
// may see are written into the PDF as native PDF annotations.
export async function exportDocument(
  token: string,
  documentId: string,
  options: { annotations?: "none" | "visible" } = {}
): Promise<Blob> {
  const query = options.annotations === "visible" ? "?annotations=visible" : "";
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/export${query}`,
    { method: "POST" },
    token
  );
  return response.blob();
}

// Accessibility pass (14.2, post-roadmap phase 31 session 8) - "explicit
// warning in the Phase 28 export flow when the source document isn't
// tagged/accessible-PDF". `is_pdf=false` implies `is_tagged=false` (an
// Office document/image is never tagged after the export pipeline's
// LibreOffice/Pillow conversion, regardless of source).
export interface AccessibilityCheck {
  is_pdf: boolean;
  is_tagged: boolean;
  // P89-S3 (ADR 0236): PDF/UA rules a tagged PDF still breaks. Optional:
  // an older document-service doesn't send it.
  issues?: ("not_marked" | "no_lang" | "figure_without_alt" | string)[];
}

export async function getExportAccessibilityCheck(
  token: string,
  documentId: string
): Promise<AccessibilityCheck> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/export/accessibility-check`,
    {},
    token
  );
  return response.json();
}

// Combined folder export (post-roadmap phase 28, ADR 0107) - runs as a
// background job (document-service), polled via getFolderExport until
// status is "completed"/"failed_permanent".
export interface FolderExportJob {
  id: string;
  folder_id: string;
  history_position: "before" | "after";
  status: "pending" | "processing" | "completed" | "failed_permanent";
  error_message: string | null;
  attempts: number;
  next_retry_at: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export async function exportFolder(
  token: string,
  folderId: string,
  historyPosition?: "before" | "after",
  annotations: "none" | "visible" = "none"
): Promise<FolderExportJob> {
  const params = new URLSearchParams();
  if (historyPosition) params.set("history_position", historyPosition);
  if (annotations === "visible") params.set("annotations", "visible");
  const query = params.toString() ? `?${params.toString()}` : "";
  const response = await request(
    "document-service",
    `folders/${encodeURIComponent(folderId)}/export${query}`,
    { method: "POST" },
    token
  );
  return response.json();
}

export async function getFolderExport(token: string, jobId: string): Promise<FolderExportJob> {
  const response = await request(
    "document-service",
    `folder-exports/${encodeURIComponent(jobId)}`,
    {},
    token
  );
  return response.json();
}

export async function downloadFolderExportContent(token: string, jobId: string): Promise<Blob> {
  const response = await request(
    "document-service",
    `folder-exports/${encodeURIComponent(jobId)}/content`,
    {},
    token
  );
  return response.blob();
}

export interface RenditionSummary {
  id: string;
  document_id: string;
  version_number: number;
  rendition_type: string;
  source_filename: string;
  source_content_type: string | null;
  target_filename: string;
  target_content_type: string;
  size_bytes: number;
  status: "ready" | "failed";
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

// Rendering Service (3.7/2.4, P5-S2) - generates surrogate representations/
// previews asynchronously after upload, so the list for a freshly uploaded
// document can initially be empty. `versionNumber` optionally filterable
// since P5-S3 (version selection in the preview).
export async function listRenditions(
  token: string,
  documentId: string,
  versionNumber?: number
): Promise<RenditionSummary[]> {
  const query = new URLSearchParams({ document_id: documentId });
  if (versionNumber !== undefined) query.set("version_number", String(versionNumber));
  const response = await request("rendering-service", `renditions?${query.toString()}`, {}, token);
  return response.json();
}

export async function downloadRenditionContent(token: string, renditionId: string): Promise<Blob> {
  const response = await request(
    "rendering-service",
    `renditions/${encodeURIComponent(renditionId)}/content`,
    {},
    token
  );
  return response.blob();
}

export interface OcrWord {
  text: string;
  left: number;
  top: number;
  width: number;
  height: number;
  confidence: number;
}

export interface OcrPage {
  page_number: number;
  width: number;
  height: number;
  words: OcrWord[];
}

export interface OcrResultSummary {
  id: string;
  document_id: string;
  version_number: number;
  status: "ready" | "needs_review" | "failed";
  engine: string;
  average_confidence: number;
  full_text: string;
  pages: OcrPage[];
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

// OCR Service (3.9, P5-S3) - supplies word bounding boxes for
// position-accurate text overlay highlighting in the preview (user request).
export async function listOcrResults(
  token: string,
  documentId: string,
  versionNumber?: number
): Promise<OcrResultSummary[]> {
  const query = new URLSearchParams({ document_id: documentId });
  if (versionNumber !== undefined) query.set("version_number", String(versionNumber));
  const response = await request("ocr-service", `ocr-results?${query.toString()}`, {}, token);
  return response.json();
}

export async function downloadOcrPageImage(
  token: string,
  ocrResultId: string,
  pageNumber = 1
): Promise<Blob> {
  const response = await request(
    "ocr-service",
    `ocr-results/${encodeURIComponent(ocrResultId)}/page-image?page_number=${pageNumber}`,
    {},
    token
  );
  return response.blob();
}

// Signature Service (3.10, P6-S7) - electronic signature (SES/AES/QES),
// binds to the specific document version. Signing creates a new document
// version server-side (the PAdES signature changes the PDF bytes) - this
// session does not automatically update the version display elsewhere
// (e.g. PreviewPane), see docs/services/user-ui.md.
export type SignatureLevel = "ses" | "aes" | "qes";

export interface SignatureSummary {
  id: number;
  document_id: string;
  source_version_number: number;
  version_number: number;
  level: SignatureLevel;
  connector_id: string;
  signer_principal_id: string;
  signer_display_name: string;
  certificate_subject: string;
  certificate_serial: string;
  certificate_not_before: string;
  certificate_not_after: string;
  reason: string | null;
  signed_at: string;
}

export interface SignatureVerification {
  valid: boolean;
  integrity_intact: boolean;
  certificate_expired: boolean;
  errors: string[];
}

export async function listSignatures(
  token: string,
  documentId: string
): Promise<SignatureSummary[]> {
  const query = new URLSearchParams({ document_id: documentId });
  const response = await request("signature-service", `signatures?${query.toString()}`, {}, token);
  return response.json();
}

export async function createSignature(
  token: string,
  params: { documentId: string; level: SignatureLevel; signerPrincipalId: string }
): Promise<SignatureSummary> {
  const response = await request(
    "signature-service",
    "signatures",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        document_id: params.documentId,
        level: params.level,
        signer_principal_id: params.signerPrincipalId,
      }),
    },
    token
  );
  return response.json();
}

export async function verifySignature(
  token: string,
  signatureId: number
): Promise<SignatureVerification> {
  const response = await request(
    "signature-service",
    `signatures/${signatureId}/verify`,
    {},
    token
  );
  return response.json();
}

// Search Service (3.7, P5-S4, ADR 0012: Postgres full-text search instead of
// a dedicated search index) - facets follow the object-type schema.
export interface SearchResult extends DocumentSummary {
  folder_name: string | null;
  rank: number;
  snippet: string;
}

export interface FacetObjectType {
  id: number;
  name: string;
  attributes: ObjectTypeAttribute[];
}

export interface SearchFacets {
  object_types: FacetObjectType[];
}

export interface SearchFacetCounts {
  folder: Array<{ folder_id: string | null; folder_name: string | null; count: number }>;
  object_type: Array<{ object_type_id: number | null; count: number }>;
}

export interface SearchResponse {
  results: SearchResult[];
  total_returned: number;
  facet_counts: SearchFacetCounts;
}

export async function getSearchFacets(token: string): Promise<SearchFacets> {
  const response = await request("search-service", "search/facets", {}, token);
  return response.json();
}

export interface SearchParams {
  q?: string;
  folderId?: string;
  objectTypeId?: number;
  createdBy?: string;
  createdAfter?: string;
  createdBefore?: string;
  // Work-tray browsing (14.2, Post-Roadmap Phase 35 Session 4, ADR 0146) -
  // `false` lists still-unregistered documents across every folder in the
  // installation (ADR 0113's draft/pre-registration lifecycle), `true` the
  // opposite, `undefined` no filter.
  registered?: boolean;
  // Keys already in the backend convention, e.g. "attr.kunde" or
  // "attr.betrag.gte" - see docs/services/search-service.md.
  // A list (P108-S3, a choice) is sent as repeated parameters: any of them.
  attrFilters?: Record<string, string | string[]>;
  limit?: number;
  offset?: number;
}

export async function searchDocuments(token: string, params: SearchParams): Promise<SearchResponse> {
  const query = new URLSearchParams();
  if (params.q) query.set("q", params.q);
  if (params.folderId) query.set("folder_id", params.folderId);
  if (params.objectTypeId !== undefined) query.set("object_type_id", String(params.objectTypeId));
  if (params.createdBy) query.set("created_by", params.createdBy);
  if (params.createdAfter) query.set("created_after", params.createdAfter);
  if (params.createdBefore) query.set("created_before", params.createdBefore);
  if (params.registered !== undefined) query.set("registered", String(params.registered));
  for (const [key, value] of Object.entries(params.attrFilters ?? {})) {
    if (Array.isArray(value)) {
      for (const item of value) query.append(key, item);
    } else {
      query.set(key, value);
    }
  }
  if (params.limit !== undefined) query.set("limit", String(params.limit));
  if (params.offset !== undefined) query.set("offset", String(params.offset));
  const response = await request("search-service", `search?${query.toString()}`, {}, token);
  return response.json();
}

// Hand-folder cross-index (14.2, Post-Roadmap Phase 35 Session 4,
// [ADR 0146](../../../docs/adr/0146-hand-folder-cross-index-and-work-tray-browsing.md)).
export interface FolderReference {
  folder_id: string;
  folder_name: string | null;
  document_id: string;
  document_title: string | null;
  added_by: string;
  added_at: string;
}

export interface FolderReferencesResponse {
  results: FolderReference[];
  total_returned: number;
}

export async function listFolderReferences(
  token: string,
  params: { folderId?: string; documentId?: string; limit?: number; offset?: number } = {}
): Promise<FolderReferencesResponse> {
  const query = new URLSearchParams();
  if (params.folderId) query.set("folder_id", params.folderId);
  if (params.documentId) query.set("document_id", params.documentId);
  if (params.limit !== undefined) query.set("limit", String(params.limit));
  if (params.offset !== undefined) query.set("offset", String(params.offset));
  const response = await request(
    "search-service",
    `folder-references?${query.toString()}`,
    {},
    token
  );
  return response.json();
}

// Emergency shutdown (4.8, P6-S6) - pure status banner, no controls (only
// the activated superuser can act during the lockdown, 4.8).
export interface MaintenanceMode {
  active: boolean;
}

export async function getMaintenanceStatus(token: string): Promise<MaintenanceMode> {
  const response = await request("permission-service", "maintenance-mode", {}, token);
  return response.json();
}

// Deletion request workflow for regular users (5.2, since P7-S1c) - generic
// four-eyes mechanism of the Permission Service (4.3, since P6-S4), used
// here for the first time by the user UI itself (previously only
// `document.force_unlock`/`document.force_delete`/`folder.force_delete`,
// without any UI).
export interface ApprovalConfig {
  action_type: string;
  requires_approval: boolean;
  required_permission: string | null;
  updated_at: string;
}

export async function getApprovalConfig(token: string, actionType: string): Promise<ApprovalConfig> {
  const response = await request(
    "permission-service",
    `approval-config/${encodeURIComponent(actionType)}`,
    {},
    token
  );
  return response.json();
}

// Domain-separated admin roles (4.6) - system-native capabilities from the
// Permission Service, NOT from `user.realm_roles` (separate source, same
// pattern as `apps/admin-ui/src/lib/api.ts`'s function of the same name).
// First consumer in user-ui: RetentionPanel/FolderRetentionModal
// (post-roadmap Phase 19 Session 10, ADR 0075) show the legal-hold action
// button only for principals with `admin.legal_hold`.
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

export interface ApprovalRequest {
  id: string;
  action_type: string;
  initiated_by: string;
  payload: Record<string, unknown>;
  status: "pending" | "approved" | "rejected";
  approved_by: string | null;
  rejected_by: string | null;
  reason: string | null;
  created_at: string;
  decided_at: string | null;
}

export async function listApprovalRequests(
  token: string,
  params: { actionType: string; status?: string }
): Promise<ApprovalRequest[]> {
  const query = new URLSearchParams({ action_type: params.actionType });
  if (params.status) query.set("status", params.status);
  const response = await request(
    "permission-service",
    `approval-requests?${query.toString()}`,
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
    `approval-requests/${encodeURIComponent(requestId)}/approve`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    },
    token
  );
  return response.json();
}

export async function rejectApprovalRequest(
  token: string,
  requestId: string,
  reason?: string | null
): Promise<ApprovalRequest> {
  const response = await request(
    "permission-service",
    `approval-requests/${encodeURIComponent(requestId)}/reject`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reason: reason ?? null }),
    },
    token
  );
  return response.json();
}

// Single-item retrieval (since P7-S1d) - both endpoints have existed for a
// long time, just no frontend function for them until now. Needed by
// `FavoritesPane`/the favorite-open path to resolve display names, or (for
// folders) the parent chain up to the root.
export async function getDocument(token: string, documentId: string): Promise<DocumentSummary> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}`,
    {},
    token
  );
  return response.json();
}

export async function getFolder(token: string, folderId: string): Promise<Folder> {
  const response = await request("folder-service", `folders/${encodeURIComponent(folderId)}`, {}, token);
  return response.json();
}

// Favorites/watch list (quick retrieval, since P7-S1d) - new, deliberately
// decoupled `favorite-service` without referential checks against
// document-/folder-service (see docs/services/favorite-service.md).
// "case" added in Phase 45 Session 2 - deliberately deferred at plan
// approval until case-service had a browsing UI to add a favorite toggle
// to ("Umlaufmappen", ADR 0141, Phase 34).
export type FavoriteObjectType = "document" | "folder" | "case";

export interface Favorite {
  id: string;
  user_id: string;
  object_type: FavoriteObjectType;
  object_id: string;
  created_at: string;
}

export async function listFavorites(
  token: string,
  userId: string,
  objectType?: FavoriteObjectType
): Promise<Favorite[]> {
  const query = new URLSearchParams({ user_id: userId });
  if (objectType) query.set("object_type", objectType);
  const response = await request("favorite-service", `favorites?${query.toString()}`, {}, token);
  return response.json();
}

export async function addFavorite(
  token: string,
  params: { user_id: string; object_type: FavoriteObjectType; object_id: string }
): Promise<Favorite> {
  const response = await request(
    "favorite-service",
    "favorites",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
    },
    token
  );
  return response.json();
}

export async function removeFavorite(
  token: string,
  params: { user_id: string; object_type: FavoriteObjectType; object_id: string }
): Promise<void> {
  const query = new URLSearchParams(params);
  await request("favorite-service", `favorites?${query.toString()}`, { method: "DELETE" }, token);
}

// Watch subscriptions (P90-S4, ADR 0256) - told when a watched document or
// folder changes. favorite-service checks read access when subscribing (403
// otherwise) and again before every notification.
export type WatchObjectType = "document" | "folder";

export interface Watch {
  id: string;
  user_id: string;
  object_type: WatchObjectType;
  object_id: string;
  created_at: string;
}

export async function listWatches(token: string, userId: string): Promise<Watch[]> {
  const query = new URLSearchParams({ user_id: userId });
  const response = await request("favorite-service", `watches?${query.toString()}`, {}, token);
  return response.json();
}

export async function addWatch(
  token: string,
  params: { user_id: string; object_type: WatchObjectType; object_id: string }
): Promise<Watch> {
  const response = await request(
    "favorite-service",
    "watches",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(params) },
    token
  );
  return response.json();
}

export async function removeWatch(
  token: string,
  params: { user_id: string; object_type: WatchObjectType; object_id: string }
): Promise<void> {
  const query = new URLSearchParams(params);
  await request("favorite-service", `watches?${query.toString()}`, { method: "DELETE" }, token);
}

// Follow-up reminders (Wiedervorlagen, P90-S1/S2, ADR 0246) - personal, in
// favorite-service, owner-checked by user name like favorites. `due_at` is
// always sent with a time zone (ISO with "Z").
export type ReminderStatus = "open" | "done";

export interface Reminder {
  id: string;
  user_id: string;
  object_type: FavoriteObjectType;
  object_id: string;
  due_at: string;
  note: string;
  status: ReminderStatus;
  notified_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
  is_due: boolean;
}

export async function listReminders(
  token: string,
  userId: string,
  filters: {
    status?: ReminderStatus;
    due?: boolean;
    objectType?: FavoriteObjectType;
    objectId?: string;
  } = {}
): Promise<Reminder[]> {
  const query = new URLSearchParams({ user_id: userId });
  if (filters.status) query.set("status", filters.status);
  if (filters.due) query.set("due", "true");
  if (filters.objectType) query.set("object_type", filters.objectType);
  if (filters.objectId) query.set("object_id", filters.objectId);
  const response = await request("favorite-service", `reminders?${query.toString()}`, {}, token);
  return response.json();
}

export async function countDueReminders(token: string, userId: string): Promise<number> {
  const query = new URLSearchParams({ user_id: userId });
  const response = await request("favorite-service", `reminders/due-count?${query.toString()}`, {}, token);
  return (await response.json()).due;
}

export async function createReminder(
  token: string,
  params: {
    user_id: string;
    object_type: FavoriteObjectType;
    object_id: string;
    due_at: string;
    note: string;
  }
): Promise<Reminder> {
  const response = await request(
    "favorite-service",
    "reminders",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(params) },
    token
  );
  return response.json();
}

export async function snoozeReminder(token: string, reminderId: string, until: string): Promise<Reminder> {
  const response = await request(
    "favorite-service",
    `reminders/${encodeURIComponent(reminderId)}/snooze`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ until }) },
    token
  );
  return response.json();
}

export async function completeReminder(token: string, reminderId: string): Promise<Reminder> {
  const response = await request(
    "favorite-service",
    `reminders/${encodeURIComponent(reminderId)}/done`,
    { method: "POST" },
    token
  );
  return response.json();
}

export async function reopenReminder(token: string, reminderId: string): Promise<Reminder> {
  const response = await request(
    "favorite-service",
    `reminders/${encodeURIComponent(reminderId)}/reopen`,
    { method: "POST" },
    token
  );
  return response.json();
}

export async function deleteReminder(token: string, reminderId: string): Promise<void> {
  await request(
    "favorite-service",
    `reminders/${encodeURIComponent(reminderId)}`,
    { method: "DELETE" },
    token
  );
}

// User resolution by exact username (2.5, P14-S6) - deliberately NOT gated
// behind `admin.user_management` (unlike a full user list): every
// authenticated user may resolve a single account, e.g. to invite them to a
// teamspace. `X-DMS-Principal` is the Keycloak `sub` UUID, which no user
// knows by heart - this call translates the typed username into exactly
// that UUID.
export interface UserLookup {
  id: string;
  username: string;
}

export async function lookupUserByUsername(
  token: string,
  username: string
): Promise<UserLookup> {
  const response = await request(
    "auth-service",
    `users/lookup?username=${encodeURIComponent(username)}`,
    {},
    token
  );
  return response.json();
}

// Reverse identity resolution (post-roadmap Phase 19 Session 4, ADR 0069) -
// counterpart to lookupUserByUsername: delegations/teamspace member lists
// only know the raw principal_id UUID; this call translates it back into a
// username for display. Same gate as the forward resolution (`users.lookup`
// via the "everyone" group in permission-service).
export async function lookupUserById(token: string, userId: string): Promise<UserLookup> {
  const response = await request(
    "auth-service",
    `users/${encodeURIComponent(userId)}`,
    {},
    token
  );
  return response.json();
}

// Team workspace "Teamspace" (2.5, P14-S6) - self-managed, persistent group
// area (folders/documents/appointments/contacts), new `teamspace-service`.
// Its own access regime, independent of the rest of RBAC (see
// docs/services/teamspace-service.md) - every call here implicitly carries
// `X-DMS-Principal` via the bearer token forwarded by the gateway;
// `teamspace-service` checks membership itself.
export interface Teamspace {
  id: string;
  name: string;
  description: string;
  root_folder_id: string;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface TeamspaceMember {
  id: number;
  teamspace_id: string;
  principal_id: string;
  can_manage_members: boolean;
  invited_by: string;
  invited_at: string;
  // `null` for a manually-invited member (Post-Roadmap Phase 74 Session
  // 3, ADR 0160/ADR 0217) - set when the reconciliation poll loop (or a
  // binding's own initial sync) added this row instead of a manager.
  source_ad_group_name: string | null;
}

// AD-group invitation (2.5, Post-Roadmap Phase 74 Session 3, ADR
// 0160/ADR 0217): binds a teamspace to a Keycloak/AD group, whose
// current membership is then kept in sync on an ongoing basis (live
// poll reconciliation, never a one-time snapshot copy).
export interface TeamspaceAdGroupBinding {
  id: number;
  teamspace_id: string;
  ad_group_name: string;
  invited_by: string;
  invited_at: string;
}

export interface AdGroupMemberPreview {
  id: string;
  username: string;
}

export interface TeamspaceAppointment {
  id: number;
  teamspace_id: string;
  title: string;
  description: string;
  start_at: string;
  end_at: string;
  created_by: string;
  created_at: string;
}

export interface TeamspaceContact {
  id: number;
  teamspace_id: string;
  name: string;
  email: string | null;
  phone: string | null;
  note: string;
  created_by: string;
  created_at: string;
}

export async function createTeamspace(
  token: string,
  params: { name: string; description?: string }
): Promise<Teamspace> {
  const response = await request(
    "teamspace-service",
    "teamspaces",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: params.name, description: params.description ?? "" }),
    },
    token
  );
  return response.json();
}

export async function listTeamspaces(token: string): Promise<Teamspace[]> {
  const response = await request("teamspace-service", "teamspaces", {}, token);
  return response.json();
}

export async function deleteTeamspace(token: string, teamspaceId: string): Promise<void> {
  await request(
    "teamspace-service",
    `teamspaces/${encodeURIComponent(teamspaceId)}`,
    { method: "DELETE" },
    token
  );
}

export async function listTeamspaceMembers(
  token: string,
  teamspaceId: string
): Promise<TeamspaceMember[]> {
  const response = await request(
    "teamspace-service",
    `teamspaces/${encodeURIComponent(teamspaceId)}/members`,
    {},
    token
  );
  return response.json();
}

export async function inviteTeamspaceMember(
  token: string,
  teamspaceId: string,
  params: { principalId: string; canManageMembers?: boolean }
): Promise<TeamspaceMember> {
  const response = await request(
    "teamspace-service",
    `teamspaces/${encodeURIComponent(teamspaceId)}/members`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        principal_id: params.principalId,
        can_manage_members: params.canManageMembers ?? false,
      }),
    },
    token
  );
  return response.json();
}

export async function removeTeamspaceMember(
  token: string,
  teamspaceId: string,
  principalId: string
): Promise<void> {
  await request(
    "teamspace-service",
    `teamspaces/${encodeURIComponent(teamspaceId)}/members/${encodeURIComponent(principalId)}`,
    { method: "DELETE" },
    token
  );
}

export async function previewAdGroupMembers(
  token: string,
  teamspaceId: string,
  adGroupName: string
): Promise<AdGroupMemberPreview[]> {
  const response = await request(
    "teamspace-service",
    `teamspaces/${encodeURIComponent(teamspaceId)}/ad-group-preview?ad_group_name=${encodeURIComponent(adGroupName)}`,
    {},
    token
  );
  return response.json();
}

export async function bindAdGroupToTeamspace(
  token: string,
  teamspaceId: string,
  adGroupName: string
): Promise<TeamspaceAdGroupBinding> {
  const response = await request(
    "teamspace-service",
    `teamspaces/${encodeURIComponent(teamspaceId)}/ad-group-bindings`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ad_group_name: adGroupName }),
    },
    token
  );
  return response.json();
}

export async function listAdGroupBindings(
  token: string,
  teamspaceId: string
): Promise<TeamspaceAdGroupBinding[]> {
  const response = await request(
    "teamspace-service",
    `teamspaces/${encodeURIComponent(teamspaceId)}/ad-group-bindings`,
    {},
    token
  );
  return response.json();
}

export async function unbindAdGroupFromTeamspace(
  token: string,
  teamspaceId: string,
  adGroupName: string
): Promise<void> {
  await request(
    "teamspace-service",
    `teamspaces/${encodeURIComponent(teamspaceId)}/ad-group-bindings/${encodeURIComponent(adGroupName)}`,
    { method: "DELETE" },
    token
  );
}

export async function listTeamspaceAppointments(
  token: string,
  teamspaceId: string
): Promise<TeamspaceAppointment[]> {
  const response = await request(
    "teamspace-service",
    `teamspaces/${encodeURIComponent(teamspaceId)}/appointments`,
    {},
    token
  );
  return response.json();
}

export async function createTeamspaceAppointment(
  token: string,
  teamspaceId: string,
  params: { title: string; description?: string; startAt: string; endAt: string }
): Promise<TeamspaceAppointment> {
  const response = await request(
    "teamspace-service",
    `teamspaces/${encodeURIComponent(teamspaceId)}/appointments`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: params.title,
        description: params.description ?? "",
        start_at: params.startAt,
        end_at: params.endAt,
      }),
    },
    token
  );
  return response.json();
}

export async function deleteTeamspaceAppointment(
  token: string,
  teamspaceId: string,
  appointmentId: number
): Promise<void> {
  await request(
    "teamspace-service",
    `teamspaces/${encodeURIComponent(teamspaceId)}/appointments/${appointmentId}`,
    { method: "DELETE" },
    token
  );
}

export async function listTeamspaceContacts(
  token: string,
  teamspaceId: string
): Promise<TeamspaceContact[]> {
  const response = await request(
    "teamspace-service",
    `teamspaces/${encodeURIComponent(teamspaceId)}/contacts`,
    {},
    token
  );
  return response.json();
}

export async function createTeamspaceContact(
  token: string,
  teamspaceId: string,
  params: { name: string; email?: string; phone?: string; note?: string }
): Promise<TeamspaceContact> {
  const response = await request(
    "teamspace-service",
    `teamspaces/${encodeURIComponent(teamspaceId)}/contacts`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: params.name,
        email: params.email || null,
        phone: params.phone || null,
        note: params.note ?? "",
      }),
    },
    token
  );
  return response.json();
}

export async function deleteTeamspaceContact(
  token: string,
  teamspaceId: string,
  contactId: number
): Promise<void> {
  await request(
    "teamspace-service",
    `teamspaces/${encodeURIComponent(teamspaceId)}/contacts/${contactId}`,
    { method: "DELETE" },
    token
  );
}

// Public share link (4.2a, P14-S10) - time-limited, unauthenticated read
// access to exactly one document. The two `public/...` calls below
// deliberately pass NO token (the last parameter of `request()` is omitted) -
// they go through the gateway's own `public_routes` exception list, the
// share-link token itself travels along as a query parameter, see
// docs/services/gateway-service.md.

export interface ShareLinkConfig {
  enabled: boolean;
  max_validity_days: number;
  updated_at: string;
}

export async function getShareLinkConfig(token: string): Promise<ShareLinkConfig> {
  const response = await request("document-service", "share-link-config", {}, token);
  return response.json();
}

export interface ShareLink {
  token: string;
  document_id: string;
  created_by: string;
  created_at: string;
  expires_at: string;
  revoked_at: string | null;
  revoked_by: string | null;
}

export async function listShareLinks(token: string, documentId: string): Promise<ShareLink[]> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/share-links`,
    {},
    token
  );
  return response.json();
}

export async function createShareLink(
  token: string,
  documentId: string,
  expiresAt: string
): Promise<ShareLink> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/share-links`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expires_at: expiresAt }),
    },
    token
  );
  return response.json();
}

export async function revokeShareLink(token: string, shareToken: string): Promise<void> {
  await request(
    "document-service",
    `share-links/${encodeURIComponent(shareToken)}`,
    { method: "DELETE" },
    token
  );
}

export interface PublicShareLink {
  title: string;
  content_type: string | null;
  size_bytes: number;
  expires_at: string;
}

export async function getPublicShareLink(shareToken: string): Promise<PublicShareLink> {
  const response = await request(
    "document-service",
    `public/share-links?token=${encodeURIComponent(shareToken)}`
  );
  return response.json();
}

export function publicShareLinkContentUrl(shareToken: string): string {
  return `${GATEWAY_BASE_URL}/api/document-service/public/share-links/content?token=${encodeURIComponent(
    shareToken
  )}`;
}

// Direct Office editing (post-roadmap feature): launch Word/Excel/PowerPoint
// directly from the browser via the Office URI scheme
// (`ms-word:ofe|u|<url>` etc.) against webdav-connector. The content-type →
// scheme/extension mapping doesn't exist anywhere else in the project yet,
// it's only needed here.
const OFFICE_LAUNCH_MAP: Record<string, { scheme: string; ext: string; label: string }> = {
  "application/msword": { scheme: "ms-word", ext: "doc", label: "Word" },
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
    scheme: "ms-word",
    ext: "docx",
    label: "Word",
  },
  "application/vnd.ms-excel": { scheme: "ms-excel", ext: "xls", label: "Excel" },
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {
    scheme: "ms-excel",
    ext: "xlsx",
    label: "Excel",
  },
  "application/vnd.ms-powerpoint": { scheme: "ms-powerpoint", ext: "ppt", label: "PowerPoint" },
  "application/vnd.openxmlformats-officedocument.presentationml.presentation": {
    scheme: "ms-powerpoint",
    ext: "pptx",
    label: "PowerPoint",
  },
};

export function officeLaunchInfo(
  contentType: string | null | undefined
): { scheme: string; ext: string; label: string } | null {
  if (!contentType) return null;
  return OFFICE_LAUNCH_MAP[contentType] ?? null;
}

export interface WebdavEditToken {
  token: string;
  expires_at: string;
}

export async function createWebdavEditToken(
  token: string,
  documentId: string
): Promise<WebdavEditToken> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/webdav-edit-tokens`,
    { method: "POST" },
    token
  );
  return response.json();
}

// Embeds the edit token as the basic-auth "username" with an empty password
// in the URL - `DmsAuthDomainController` uses this to distinguish an edit
// token from a real WebDAV mount (which always sends a real password),
// without needing to know the token format itself.
export function officeLaunchUrl(webdavToken: string, documentId: string, ext: string): string {
  const host = new URL(WEBDAV_CONNECTOR_BASE_URL).host;
  const protocol = new URL(WEBDAV_CONNECTOR_BASE_URL).protocol;
  return `${protocol}//${encodeURIComponent(webdavToken)}:@${host}/webdav/by-id/${encodeURIComponent(
    documentId
  )}.${ext}`;
}

// Deputy delegation for absences (4.4a, P14-S11) - self-managed,
// time-limited transfer of task responsibility, new `permission-service`
// record (not a dedicated service, see docs/services/permission-service.md).
// `delegator_principal_id` is always the requesting person themselves
// (derived server-side from `X-DMS-Principal`) - no field for it in the
// request body.
export interface Delegation {
  id: string;
  delegator_principal_id: string;
  deputy_principal_id: string;
  starts_at: string;
  ends_at: string;
  scope_object_type_ids: number[] | null;
  scope_process_definition_ids: number[] | null;
  scope_folder_resource_ids: string[] | null;
  // Fourth scope dimension (Post-Roadmap Phase 39 Session 4, ADR 0154) -
  // exposed on self-service `POST /delegations` from the start, but never
  // surfaced in this UI until Phase 53 Session 2 (ADR 0154's own
  // documented gap).
  scope_case_resource_ids: string[] | null;
  created_at: string;
  revoked_at: string | null;
  revoked_by: string | null;
}

export async function createDelegation(
  token: string,
  params: {
    deputyPrincipalId: string;
    startsAt: string;
    endsAt: string;
    // Scope restriction (4.4a, since P32-S2/ADR 0130) - unrestricted on a
    // dimension when omitted/empty, same "null means unrestricted"
    // semantics as the backend's own `scope_*` fields.
    objectTypeIds?: number[];
    folderResourceIds?: string[];
    // Since Phase 53 Session 2 (ADR 0154's own documented UI gap, closed
    // here) - same "free-text, comma-separated" idiom as
    // `folderResourceIds` above, no case picker exists anywhere in this
    // app yet.
    caseResourceIds?: string[];
    // Since Phase 79 Session 1 (ADR 0131/0154's own documented UI gap,
    // closed here) - the sibling `objectTypeIds` dimension already has a
    // `<select multiple>`; process definitions are a comparably small,
    // bounded list (`listProcessDefinitions`), so the same picker shape
    // applies here instead of the free-text idiom the two resource-id
    // dimensions use.
    processDefinitionIds?: number[];
  }
): Promise<Delegation> {
  const response = await request(
    "permission-service",
    "delegations",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        deputy_principal_id: params.deputyPrincipalId,
        starts_at: params.startsAt,
        ends_at: params.endsAt,
        ...(params.objectTypeIds?.length ? { scope_object_type_ids: params.objectTypeIds } : {}),
        ...(params.folderResourceIds?.length
          ? { scope_folder_resource_ids: params.folderResourceIds }
          : {}),
        ...(params.caseResourceIds?.length
          ? { scope_case_resource_ids: params.caseResourceIds }
          : {}),
        ...(params.processDefinitionIds?.length
          ? { scope_process_definition_ids: params.processDefinitionIds }
          : {}),
      }),
    },
    token
  );
  return response.json();
}

export async function listMyDelegations(
  token: string,
  delegatorPrincipalId: string
): Promise<Delegation[]> {
  const response = await request(
    "permission-service",
    `delegations?delegator_principal_id=${encodeURIComponent(delegatorPrincipalId)}`,
    {},
    token
  );
  return response.json();
}

export async function listActiveDelegationsForDeputy(
  token: string,
  principalId: string
): Promise<Delegation[]> {
  const response = await request(
    "permission-service",
    `delegations/active-for-deputy/${encodeURIComponent(principalId)}`,
    {},
    token
  );
  return response.json();
}

export async function revokeDelegation(token: string, delegationId: string): Promise<void> {
  await request(
    "permission-service",
    `delegations/${encodeURIComponent(delegationId)}`,
    { method: "DELETE" },
    token
  );
}

// Records-disposal access area (2.5/5.6, P15-S5) - documents/case folders
// that have already been disposed of but are still within the transition
// period.
export interface ReleasedItem {
  transfer_id: string;
  kind: "document" | "case";
  subject_id: string;
  title: string;
  identifier: string | null;
  released_at: string | null;
  purge_at: string | null;
}

export async function listReleasedItems(token: string, q?: string): Promise<ReleasedItem[]> {
  const path = q ? `released-items?q=${encodeURIComponent(q)}` : "released-items";
  const response = await request("archival-service", path, {}, token);
  return response.json();
}

export async function retrieveArchivalTransfer(token: string, transferId: string): Promise<void> {
  await request(
    "archival-service",
    `archival-transfers/${encodeURIComponent(transferId)}/retrieve`,
    { method: "POST" },
    token
  );
}

export async function downloadCaseArchivalPackage(
  token: string,
  transferId: string
): Promise<Blob> {
  const response = await request(
    "archival-service",
    `case-archival-transfers/${encodeURIComponent(transferId)}/package`,
    {},
    token
  );
  return response.blob();
}

// General XDOMEA export for inter-agency handoff (14.2, post-roadmap phase
// 31 session 13a, ADR 0126) - unlike the disposal pipeline above, this is a
// synchronous, on-demand download (same shape as `exportDocument`), not a
// polled multi-phase transfer.
export async function exportDocumentXdomea(
  token: string,
  documentId: string,
  leserName: string
): Promise<Blob> {
  const response = await request(
    "archival-service",
    `xdomea/export/documents/${encodeURIComponent(documentId)}?leser_name=${encodeURIComponent(
      leserName
    )}`,
    { method: "POST" },
    token
  );
  return response.blob();
}

// General XJustiz export for inter-agency handoff (14.2, post-roadmap phase
// 31 session 13c, ADR 0129) - the XJustiz counterpart to `exportDocumentXdomea`
// above, same synchronous, on-demand download shape, different message format
// (`nachricht.gds.uebermittlungSchriftgutobjekte.0005005`) and query parameter
// name (`empfaenger_name`, the receiving court/authority, not `leser_name`).
export async function exportDocumentXjustiz(
  token: string,
  documentId: string,
  empfaengerName: string
): Promise<Blob> {
  const response = await request(
    "archival-service",
    `xjustiz/export/documents/${encodeURIComponent(
      documentId
    )}?empfaenger_name=${encodeURIComponent(empfaengerName)}`,
    { method: "POST" },
    token
  );
  return response.blob();
}

// Minimal case-browsing UI (14.2, post-roadmap phase 34 session 3, ADR
// 0141) - the first `case-service` consumer in `user-ui` (previously only
// `admin-ui`, for `case-archival-config`). `Case`/`CaseDocumentReference`
// mirror `case-service`'s own `CaseOut`/`CaseDocumentReferenceOut` shapes
// verbatim (field-for-field, see `services/case-service/src/case_service/
// schemas.py`) - no client-side renaming/reshaping.
export interface Case {
  id: string;
  name: string;
  object_type_id: number | null;
  attributes: Record<string, string>;
  status: string;
  process_definition_id: number;
  process_instance_id: string | null;
  created_by: string;
  created_at: string;
  closed_at: string | null;
  archive_after: string | null;
  archived_at: string | null;
  vorgangsnummer: string | null;
  registered_at: string | null;
}

export interface CaseDocumentReference {
  document_id: string;
  added_by: string;
  added_at: string;
  removed_by: string | null;
  removed_at: string | null;
  snapshot_version_number: number | null;
  current_version_number: number | null;
  document_deleted_at: string | null;
  // Records quarantine (14.2, ADR 0116), since Post-Roadmap Phase 36
  // Session 2 - surfaces the document's own quarantine status; case-service
  // has no quarantine mechanism of its own.
  has_active_quarantine: boolean;
}

// Paged since P95-S1f (newest first, 100 per page).
export const CASE_PAGE_SIZE = 100;

export async function listCases(token: string, status?: string, offset = 0): Promise<Case[]> {
  const query = new URLSearchParams({ limit: String(CASE_PAGE_SIZE) });
  if (status) query.set("status", status);
  if (offset) query.set("offset", String(offset));
  const response = await request("case-service", `cases?${query.toString()}`, {}, token);
  return response.json();
}

export async function getCase(token: string, caseId: string): Promise<Case> {
  const response = await request(
    "case-service",
    `cases/${encodeURIComponent(caseId)}`,
    {},
    token
  );
  return response.json();
}

export async function listCaseDocuments(
  token: string,
  caseId: string
): Promise<CaseDocumentReference[]> {
  const response = await request(
    "case-service",
    `cases/${encodeURIComponent(caseId)}/documents`,
    {},
    token
  );
  return response.json();
}

// Case-level XDOMEA/XJustiz export - the case counterpart to
// `exportDocumentXdomea`/`exportDocumentXjustiz` above, same synchronous
// download shape, `archival-service`'s `.../cases/{id}` endpoints instead
// of `.../documents/{id}`.
export async function exportCaseXdomea(
  token: string,
  caseId: string,
  leserName: string
): Promise<Blob> {
  const response = await request(
    "archival-service",
    `xdomea/export/cases/${encodeURIComponent(caseId)}?leser_name=${encodeURIComponent(
      leserName
    )}`,
    { method: "POST" },
    token
  );
  return response.blob();
}

export async function exportCaseXjustiz(
  token: string,
  caseId: string,
  empfaengerName: string
): Promise<Blob> {
  const response = await request(
    "archival-service",
    `xjustiz/export/cases/${encodeURIComponent(caseId)}?empfaenger_name=${encodeURIComponent(
      empfaengerName
    )}`,
    { method: "POST" },
    token
  );
  return response.blob();
}

// Case-level XDOMEA/XJustiz import (ADR 0128/0139, `processDefinitionId`
// support since Post-Roadmap Phase 42 Session 1, ADR 0141's own flagged
// gap): either attaches to an existing case (`caseId`, the case-detail
// import form) OR creates a brand-new one named after the package's own
// Vorgang/Akte Betreff (`processDefinitionId`, the case-LIST import form,
// see `ProcessDefinitionPicker` in `CasesPane.tsx`) - exactly one of the
// two, mirrored by the backend's own `case_id`/`process_definition_id`
// mutual-exclusivity check (`422` otherwise).
export interface XdomeaImportResult {
  case_id: string | null;
  case_created: boolean;
  vorgang_betreff: string | null;
  document_ids: string[];
  skipped_document_count: number;
  skipped_schriftstueck_count: number;
}

export interface XJustizImportResult {
  case_id: string | null;
  case_created: boolean;
  akte_anzeigename: string | null;
  document_ids: string[];
}

export async function importXdomeaIntoCase(
  token: string,
  params: { file: File; folderId: string; caseId?: string; processDefinitionId?: number }
): Promise<XdomeaImportResult> {
  const formData = new FormData();
  formData.append("file", params.file);
  formData.append("folder_id", params.folderId);
  if (params.caseId !== undefined) formData.append("case_id", params.caseId);
  if (params.processDefinitionId !== undefined) {
    formData.append("process_definition_id", String(params.processDefinitionId));
  }
  const response = await request(
    "archival-service",
    "xdomea/import",
    { method: "POST", body: formData },
    token
  );
  return response.json();
}

export async function importXjustizIntoCase(
  token: string,
  params: { file: File; folderId: string; caseId?: string; processDefinitionId?: number }
): Promise<XJustizImportResult> {
  const formData = new FormData();
  formData.append("file", params.file);
  formData.append("folder_id", params.folderId);
  if (params.caseId !== undefined) formData.append("case_id", params.caseId);
  if (params.processDefinitionId !== undefined) {
    formData.append("process_definition_id", String(params.processDefinitionId));
  }
  const response = await request(
    "archival-service",
    "xjustiz/import",
    { method: "POST", body: formData },
    token
  );
  return response.json();
}

// Minimal process-definition picker (7.1) - same shape as
// `office-addin`'s `listProcessDefinitions`/`ProcessDefinition`
// (deliberately duplicated per-app rather than shared, same convention as
// every other cross-app type in this project, ADR 0006) - the smallest
// entry point for "create a new case via import" that three prior ADRs
// (0128/0141/0142) explicitly deferred pending exactly this.
export interface ProcessDefinition {
  id: number;
  name: string;
  version: number;
  // P93-S3: instances run along an editable route (the "Umlauf" template).
  is_circulation?: boolean;
}

export async function listProcessDefinitions(token: string): Promise<ProcessDefinition[]> {
  const response = await request("workflow-service", "process-definitions", {}, token);
  return response.json();
}

// Structure templates (2.5/7.3, P15-S6) - a folder subtree as a named,
// reusable template (e.g. a file-plan skeleton).
export interface FolderTemplate {
  id: string;
  name: string;
  description: string | null;
  created_by: string;
  created_at: string;
}

export interface FolderTemplateNode {
  name: string;
  object_type_id: number | null;
  children: FolderTemplateNode[];
}

export interface FolderTemplateDetail extends FolderTemplate {
  structure: FolderTemplateNode;
}

export interface FolderTemplateApplyResult {
  root_folder: Folder;
  created_count: number;
}

export async function listFolderTemplates(token: string): Promise<FolderTemplate[]> {
  const response = await request("folder-service", "folder-templates", {}, token);
  return response.json();
}

export async function getFolderTemplate(
  token: string,
  templateId: string
): Promise<FolderTemplateDetail> {
  const response = await request(
    "folder-service",
    `folder-templates/${encodeURIComponent(templateId)}`,
    {},
    token
  );
  return response.json();
}

export async function createFolderTemplate(
  token: string,
  params: { sourceFolderId: string; name: string; description?: string }
): Promise<FolderTemplate> {
  const response = await request(
    "folder-service",
    "folder-templates",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source_folder_id: params.sourceFolderId,
        name: params.name,
        description: params.description || null,
      }),
    },
    token
  );
  return response.json();
}

export async function deleteFolderTemplate(token: string, templateId: string): Promise<void> {
  await request(
    "folder-service",
    `folder-templates/${encodeURIComponent(templateId)}`,
    { method: "DELETE" },
    token
  );
}

export async function applyFolderTemplate(
  token: string,
  templateId: string,
  params: { targetParentId: string }
): Promise<FolderTemplateApplyResult> {
  const response = await request(
    "folder-service",
    `folder-templates/${encodeURIComponent(templateId)}/apply`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        target_parent_id: params.targetParentId,
      }),
    },
    token
  );
  return response.json();
}


// What may be created below a folder (P91-S3, ADR 0255): its class's
// lists intersected with each type's own allowed parents.
export interface AllowedChildren {
  enforcement: "off" | "report" | "enforce";
  folder_types: { id: number; name: string }[];
  document_types: { id: number; name: string }[];
  untyped_folders: boolean;
  untyped_documents: boolean;
  children_from_template_only: boolean;
  default_child_folder_type: string | null;
  default_document_type: string | null;
}

export async function getAllowedChildren(
  token: string,
  parent: { root: true } | { objectTypeId: number | null }
): Promise<AllowedChildren> {
  const query =
    "root" in parent
      ? "parent=root"
      : parent.objectTypeId !== null
        ? `parent_object_type_id=${parent.objectTypeId}`
        : "";
  const response = await request(
    "object-type-service",
    `structure/allowed-children${query ? `?${query}` : ""}`,
    {},
    token
  );
  return response.json();
}

// Incoming-signature validation (P92-S1..S3, ADR 0248): signature-service
// checks signatures in every new PDF version on its own; these read the
// results, ask for another run and fetch the ETSI report.
export type SignatureIndication = "TOTAL-PASSED" | "TOTAL-FAILED" | "INDETERMINATE";
export type SignatureQualification = "qes" | "adesqc" | "ades" | "unknown";

export interface IncomingSignatureSummary {
  version_number: number;
  run_id: string;
  signature_count: number;
  worst_indication: SignatureIndication;
  best_qualification: SignatureQualification;
  changed_after_signing: boolean;
  truncated: boolean;
  validated_at: string;
}

export interface IncomingSignatureValidation {
  run_id: string;
  version_number: number;
  trigger: string;
  format: string;
  position: string | null;
  kind: "signature" | "certification" | "document_timestamp" | "file";
  indication: SignatureIndication;
  sub_indication: string | null;
  qualification: SignatureQualification;
  trust_source: "internal" | "installation" | "eu_trusted_list" | null;
  signer_subject: string | null;
  signer_issuer: string | null;
  claimed_signing_time: string | null;
  best_signature_time: string | null;
  coverage: "entire_document" | "permitted_changes" | "changed_after_signing" | "unknown";
  qc_type: string | null;
  report_available: boolean;
  failure_reason: string | null;
  validated_at: string;
}

export interface IncomingSignatures {
  document_id: string;
  summaries: IncomingSignatureSummary[];
  validations: IncomingSignatureValidation[];
}

export async function getIncomingSignatures(
  token: string,
  documentId: string
): Promise<IncomingSignatures> {
  const query = new URLSearchParams({ document_id: documentId });
  const response = await request(
    "signature-service",
    `incoming-signatures?${query.toString()}`,
    {},
    token
  );
  return response.json();
}

export async function getIncomingSignatureSummaries(
  token: string,
  documentIds: string[]
): Promise<Record<string, IncomingSignatureSummary[]>> {
  const query = new URLSearchParams({ document_ids: documentIds.join(",") });
  const response = await request(
    "signature-service",
    `incoming-signatures/summaries?${query.toString()}`,
    {},
    token
  );
  return response.json();
}

export async function revalidateIncomingSignatures(
  token: string,
  documentId: string,
  versionNumber?: number
): Promise<{ document_id: string; version_number: number }> {
  const response = await request(
    "signature-service",
    "incoming-signatures/revalidate",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document_id: documentId, version_number: versionNumber ?? null }),
    },
    token
  );
  return response.json();
}

export async function downloadIncomingSignatureReport(token: string, runId: string): Promise<Blob> {
  const response = await request(
    "signature-service",
    `incoming-signatures/reports/${encodeURIComponent(runId)}`,
    {},
    token
  );
  return response.blob();
}

// Circulation folders with an editable route (P93-S3, ADR 0249 Part A b).
// The route lives in workflow-service; a case created from a circulation
// definition passes its first route as `initial_data.dms_route`.
// P109-S2 (ADR 0293): the Geschäftsgang verbs; `zeichnen` is from before
// and stored as `schlusszeichnen`, `ruecklauf` is the route's own step back
// to the initiator after a refusal.
export type RouteKind =
  | "mitzeichnen"
  | "votum"
  | "kenntnis"
  | "bearbeiten"
  | "billigen"
  | "schlusszeichnen"
  | "zeichnen"
  | "ruecklauf";
export type AssigneeType = "principal" | "group";

// The outcomes of each kind; the first is the plain "done".
export const ROUTE_KIND_OUTCOMES: Record<RouteKind, string[]> = {
  mitzeichnen: ["mitgezeichnet", "mitgezeichnet_mit_anmerkung", "verweigert"],
  billigen: ["gebilligt", "nicht_gebilligt"],
  schlusszeichnen: ["gezeichnet", "zurueckgegeben"],
  zeichnen: ["gezeichnet", "zurueckgegeben"],
  votum: ["erledigt"],
  kenntnis: ["erledigt"],
  bearbeiten: ["erledigt"],
  ruecklauf: ["erneut_vorlegen", "beenden"],
};
// These need a Votum; so does every `votum` step.
export const ROUTE_VOTUM_REQUIRED = new Set([
  "verweigert",
  "nicht_gebilligt",
  "zurueckgegeben",
  "mitgezeichnet_mit_anmerkung",
]);
// These stop the route and hand it back to the initiator.
export const ROUTE_REFUSALS = new Set(["verweigert", "nicht_gebilligt", "zurueckgegeben"]);

export interface RouteEntry {
  kind: RouteKind;
  assignee_type: AssigneeType;
  assignee: string;
  note: string | null;
  // At the start: beside the entry before it (P109-S2).
  parallel?: boolean;
}

export interface RouteStep extends RouteEntry {
  id: string;
  position: number;
  status: "done" | "current" | "pending" | "removed" | "recalled";
  added_by: string;
  added_at: string;
  closed_by: string | null;
  closed_at: string | null;
  close_reason: string | null;
  // P109-S2/S3: outcome, Votum, document versions seen, the refused steps a
  // Rücklauf hands back, and „i.A."/„i.V." with the person stood in for.
  outcome: string | null;
  votum: string | null;
  versions_seen: { document_id: string; version_number: number }[] | null;
  refers_to: string[] | null;
  signing_basis: string | null;
  acting_for: string | null;
}

export interface CirculationRoute {
  instance_id: string;
  instance_status: string;
  workflow_version: number | null;
  created_by: string;
  can_edit: boolean;
  steps: RouteStep[];
  // P109-S4: the open steps the caller may close (`on_behalf_of`: as deputy).
  closable?: { step_id: string; on_behalf_of: string | null }[];
}

export async function createCase(
  token: string,
  params: { name: string; processDefinitionId: number; route?: RouteEntry[] }
): Promise<Case> {
  const response = await request(
    "case-service",
    "cases",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: params.name,
        process_definition_id: params.processDefinitionId,
        initial_data: params.route ? { dms_route: params.route } : {},
      }),
    },
    token
  );
  return response.json();
}

export async function getCirculationRoute(
  token: string,
  instanceId: string
): Promise<CirculationRoute> {
  const response = await request(
    "workflow-service",
    `instances/${encodeURIComponent(instanceId)}/route`,
    {},
    token
  );
  return response.json();
}

function routeChange(method: string, body: unknown): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export async function addRouteStep(
  token: string,
  instanceId: string,
  params: {
    step: RouteEntry;
    index: number | null;
    reason: string;
    expectedVersion: number | null;
    // Beside the future position at `index` / beside the open steps now.
    parallel?: boolean;
    withCurrent?: boolean;
  }
): Promise<CirculationRoute> {
  const response = await request(
    "workflow-service",
    `instances/${encodeURIComponent(instanceId)}/route/steps`,
    routeChange("POST", {
      step: params.step,
      index: params.index,
      parallel: params.parallel ?? false,
      with_current: params.withCurrent ?? false,
      reason: params.reason,
      expected_version: params.expectedVersion,
    }),
    token
  );
  return response.json();
}

export async function removeRouteStep(
  token: string,
  instanceId: string,
  stepId: string,
  params: { reason: string; expectedVersion: number | null }
): Promise<CirculationRoute> {
  const response = await request(
    "workflow-service",
    `instances/${encodeURIComponent(instanceId)}/route/steps/${encodeURIComponent(stepId)}/remove`,
    routeChange("POST", { reason: params.reason, expected_version: params.expectedVersion }),
    token
  );
  return response.json();
}

export async function reorderRoute(
  token: string,
  instanceId: string,
  params: {
    stepIds?: string[];
    // One list of step ids per position (parallel steps share one).
    groups?: string[][];
    reason: string;
    expectedVersion: number | null;
  }
): Promise<CirculationRoute> {
  const response = await request(
    "workflow-service",
    `instances/${encodeURIComponent(instanceId)}/route/order`,
    routeChange("PUT", {
      step_ids: params.stepIds ?? null,
      groups: params.groups ?? null,
      reason: params.reason,
      expected_version: params.expectedVersion,
    }),
    token
  );
  return response.json();
}

export async function recallRouteStep(
  token: string,
  instanceId: string,
  params: {
    redirect: RouteEntry;
    reason: string;
    expectedVersion: number | null;
    // Which open step, when several run in parallel.
    stepId?: string | null;
  }
): Promise<CirculationRoute> {
  const response = await request(
    "workflow-service",
    `instances/${encodeURIComponent(instanceId)}/route/recall`,
    routeChange("POST", {
      redirect: params.redirect,
      reason: params.reason,
      expected_version: params.expectedVersion,
      step_id: params.stepId ?? null,
    }),
    token
  );
  return response.json();
}

// Route presets (P109-S4b, ADR 0293): named routes an initiator starts a
// circulation from; a step's person or group may be left open.
export interface RoutePresetStep {
  kind: RouteKind;
  assignee_type: AssigneeType;
  assignee: string | null;
  note: string | null;
  parallel: boolean;
}

export interface RoutePreset {
  id: string;
  name: string;
  description: string | null;
  steps: RoutePresetStep[];
}

export async function listRoutePresets(token: string): Promise<RoutePreset[]> {
  const response = await request("workflow-service", "route-presets", {}, token);
  return response.json();
}

// Closing one open step with its outcome and Votum (P109-S2/S4).
export async function closeRouteStep(
  token: string,
  instanceId: string,
  stepId: string,
  params: {
    outcome: string;
    votum: string | null;
    expectedVersion: number | null;
    onBehalfOf?: string | null;
  }
): Promise<CirculationRoute> {
  const response = await request(
    "workflow-service",
    `instances/${encodeURIComponent(instanceId)}/route/steps/${encodeURIComponent(stepId)}/close`,
    routeChange("POST", {
      outcome: params.outcome,
      votum: params.votum,
      expected_version: params.expectedVersion,
      on_behalf_of_principal_id: params.onBehalfOf ?? null,
    }),
    token
  );
  return response.json();
}

// Annotations (P102-S3, ADR 0275) - notes and markings on the pages of a
// version, never in its content. Geometry in percent of the page image.
export type AnnotationKind = "highlight" | "area" | "note";
export type AnnotationVisibility = "private" | "group" | "all";
export const ANNOTATION_COLORS = ["yellow", "green", "blue", "pink", "orange"] as const;
export type AnnotationColor = (typeof ANNOTATION_COLORS)[number];

export interface AnnotationRect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface Annotation {
  id: string;
  document_id: string;
  version_number: number;
  page: number | null;
  kind: AnnotationKind | "reply";
  rects: AnnotationRect[];
  quote: string | null;
  body: string;
  color: AnnotationColor | null;
  visibility: AnnotationVisibility;
  group_id: string | null;
  author: string;
  author_name: string | null;
  parent_id: string | null;
  copied_from_id: string | null;
  anchor_status: "kept" | "found" | "not_found" | null;
  resolved_at: string | null;
  resolved_by: string | null;
  created_at: string;
  updated_at: string;
  can_edit: boolean;
  can_delete: boolean;
  can_reply: boolean;
  replies: Annotation[];
}

export interface AnnotationList {
  items: Annotation[];
  can_share: boolean;
  // Version -> the version whose pages it shows (an OCR text-layer version
  // shows the pages of the version it was made from). JSON keys are strings.
  page_groups: Record<string, number>;
}

export interface AnnotationCreate {
  version_number: number;
  page: number;
  kind: AnnotationKind;
  rects: AnnotationRect[];
  quote?: string | null;
  body: string;
  color?: AnnotationColor | null;
  visibility: AnnotationVisibility;
  group_id?: string | null;
}

function annotationPath(documentId: string, suffix = ""): string {
  return `documents/${encodeURIComponent(documentId)}/annotations${suffix}`;
}

async function annotationJson<T>(
  token: string,
  documentId: string,
  suffix: string,
  method: string,
  body?: unknown
): Promise<T> {
  const response = await request(
    "document-service",
    annotationPath(documentId, suffix),
    {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    },
    token
  );
  return response.status === 204 ? (undefined as T) : response.json();
}

export async function listAnnotations(
  token: string,
  documentId: string,
  filters: { version?: number; q?: string; state?: "open" | "resolved" } = {}
): Promise<AnnotationList> {
  const query = new URLSearchParams();
  if (filters.version !== undefined) query.set("version", String(filters.version));
  if (filters.q) query.set("q", filters.q);
  if (filters.state) query.set("state", filters.state);
  const suffix = query.toString() ? `?${query.toString()}` : "";
  return annotationJson(token, documentId, suffix, "GET");
}

export async function createAnnotation(
  token: string,
  documentId: string,
  payload: AnnotationCreate
): Promise<Annotation> {
  return annotationJson(token, documentId, "", "POST", payload);
}

export async function replyToAnnotation(
  token: string,
  documentId: string,
  annotationId: string,
  body: string
): Promise<Annotation> {
  return annotationJson(token, documentId, `/${annotationId}/replies`, "POST", { body });
}

export async function updateAnnotation(
  token: string,
  documentId: string,
  annotationId: string,
  changes: Partial<
    Pick<AnnotationCreate, "body" | "color" | "rects" | "quote" | "visibility" | "group_id">
  >
): Promise<Annotation> {
  return annotationJson(token, documentId, `/${annotationId}`, "PATCH", changes);
}

export async function deleteAnnotation(
  token: string,
  documentId: string,
  annotationId: string
): Promise<void> {
  return annotationJson(token, documentId, `/${annotationId}`, "DELETE");
}

export async function setAnnotationResolved(
  token: string,
  documentId: string,
  annotationId: string,
  resolved: boolean
): Promise<Annotation> {
  const action = resolved ? "resolve" : "reopen";
  return annotationJson(token, documentId, `/${annotationId}/${action}`, "POST");
}

export async function takeOverAnnotation(
  token: string,
  documentId: string,
  annotationId: string,
  versionNumber: number
): Promise<Annotation> {
  return annotationJson(token, documentId, `/${annotationId}/take-over`, "POST", {
    version_number: versionNumber,
  });
}

// Page images of any version for annotating: the PDF, an image as one page,
// or the PDF rendition (422 if a format has none yet).
export async function getVersionPageCount(
  token: string,
  documentId: string,
  versionNumber: number
): Promise<{ page_count: number; source: "original" | "image" | "rendition" }> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/versions/${versionNumber}/pages`,
    {},
    token
  );
  return response.json();
}

export async function downloadVersionPageImage(
  token: string,
  documentId: string,
  versionNumber: number,
  page: number
): Promise<Blob> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/versions/${versionNumber}/pages/${page}/image`,
    {},
    token
  );
  return response.blob();
}

// The caller's groups, for sharing an annotation with one of them.
export interface PrincipalGroup {
  id: string;
  name: string;
}

export async function listMyGroups(token: string, principalId: string): Promise<PrincipalGroup[]> {
  const response = await request(
    "permission-service",
    `principals/${encodeURIComponent(principalId)}/memberships`,
    {},
    token
  );
  const body = await response.json();
  return body.groups ?? [];
}

// Form letters (P102-S6, ADR 0277): letters from a registered DOCX/ODT
// template, filled from a document, folder or case - single, or a series per
// folder object, CSV row or teamspace contact. A single letter comes back
// right away; a series is a job to poll.
export type FormLetterContextKind = "case" | "folder" | "document";

export interface FormLetterTemplate {
  id: string;
  name: string;
  description: string;
  template_title: string | null;
  scopes: FormLetterContextKind[];
  title_pattern: string;
  output_default: "pdf" | "docx";
}

export interface FormLetterSource {
  kind: "single" | "folder" | "csv" | "contacts";
  folder_id?: string;
  items?: "documents" | "folders";
  csv?: string;
  teamspace_id?: string;
}

export interface FormLetterRequest {
  template_id: string;
  context: { kind: FormLetterContextKind; id: string };
  source: FormLetterSource;
  target_folder_id?: string | null;
  output?: "pdf" | "docx";
}

export interface FormLetterJob {
  id: string;
  status: "pending" | "processing" | "completed" | "failed";
  total: number;
  done: number;
  document_ids: string[];
  errors: { index: number | null; title?: string; error: string }[];
  target_folder_id: string | null;
  output: "pdf" | "docx";
}

export async function listFormLetterTemplates(
  token: string,
  scope: FormLetterContextKind
): Promise<FormLetterTemplate[]> {
  const response = await request(
    "document-service",
    `form-letter-templates?scope=${scope}`,
    {},
    token
  );
  return response.json();
}

export interface FormLetterPreview {
  // The PDF, or with `page` that page as PNG (an embedded PDF doesn't show
  // in every browser).
  blob: Blob;
  count: number;
  missing: string[];
  pages: number | null;
}

export async function previewFormLetter(
  token: string,
  payload: FormLetterRequest,
  index = 0,
  page?: number
): Promise<FormLetterPreview> {
  const response = await request(
    "document-service",
    "form-letters/preview",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...payload, index, ...(page ? { page } : {}) }),
    },
    token
  );
  const missing = (response.headers.get("X-Form-Letter-Missing") ?? "")
    .split(",")
    .filter(Boolean)
    .map((name) => decodeURIComponent(name));
  const pages = response.headers.get("X-Form-Letter-Pages");
  return {
    blob: await response.blob(),
    count: Number(response.headers.get("X-Form-Letter-Count") ?? "1"),
    missing,
    pages: pages ? Number(pages) : null,
  };
}

export async function createFormLetters(
  token: string,
  payload: FormLetterRequest
): Promise<FormLetterJob> {
  const response = await request(
    "document-service",
    "form-letters",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    token
  );
  return response.json();
}

export async function getFormLetterJob(token: string, jobId: string): Promise<FormLetterJob> {
  const response = await request(
    "document-service",
    `form-letter-jobs/${encodeURIComponent(jobId)}`,
    {},
    token
  );
  return response.json();
}

// Storage quota of a filing area (P102-S7, ADR 0278): the upload form's
// notice. `null` when the folder's area has none.
export interface StorageQuotaInfo {
  folder_id: string;
  label: string;
  limit_bytes: number;
  used_bytes: number;
  percent: number;
  warn_percent: number;
  // 0 fine, 1 warning threshold reached, 2 full.
  level: number;
}

export async function getStorageQuotaForFolder(
  token: string,
  folderId: string
): Promise<StorageQuotaInfo | null> {
  const response = await request(
    "document-service",
    `storage-quotas/for-folder/${encodeURIComponent(folderId)}`,
    {},
    token
  );
  return response.json();
}

// --- Evidence-preserving storage, TR-ESOR (P104-S3, ADR 0279) -------------
// archival-service: what of a document went to the TR-ESOR middleware, the
// evidence records, a check on demand and the submission.

export type PreservationState = "pending" | "submitted" | "preserved" | "failed" | "deleted" | "cancelled";

export interface PreservationRecord {
  id: string;
  document_id: string;
  version_number: number;
  state: PreservationState;
  aoid: string | null;
  middleware_version_id: string | null;
  file_sha256: string | null;
  with_pdfa: boolean;
  trigger: string;
  error_message: string | null;
  submitted_at: string | null;
  last_evidence_at: string | null;
  last_verified_at: string | null;
  last_verify_ok: boolean | null;
  evidence_message: string | null;
  credentials_summary: string | null;
}

export async function listDocumentPreservation(token: string, documentId: string): Promise<PreservationRecord[]> {
  const response = await request(
    "archival-service",
    `preservation/records?document_id=${encodeURIComponent(documentId)}`,
    {},
    token
  );
  return response.json();
}

export async function downloadPreservationEvidence(token: string, recordId: string): Promise<Blob> {
  const response = await request(
    "archival-service",
    `preservation/records/${encodeURIComponent(recordId)}/evidence`,
    {},
    token
  );
  return response.blob();
}

export async function checkPreservationNow(token: string, recordId: string): Promise<PreservationRecord> {
  const response = await request(
    "archival-service",
    `preservation/records/${encodeURIComponent(recordId)}/check`,
    { method: "POST" },
    token
  );
  return response.json();
}

export async function submitForPreservation(token: string, documentId: string): Promise<PreservationRecord> {
  const response = await request(
    "archival-service",
    `preservation/documents/${encodeURIComponent(documentId)}/submit`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) },
    token
  );
  return response.json();
}

// „An Fachverfahren übergeben“ (P105-S35, ADR 0287 Decision 6): send
// documents - one, a folder's or a case's - to a Fachverfahren's hand-over
// target. integration-service checks the user's rights and runs the
// transfer in the background; its record shows in the document and case.
export type HandoverKind = "document" | "folder" | "case";

export interface HandoverTarget {
  id: string;
  name: string;
  description: string;
  transport: "http" | "folder" | "xdomea";
}

export interface HandoverTransfer {
  id: string;
  target_id: string | null;
  target_name: string;
  transport: string;
  requested_by: string;
  context_kind: HandoverKind;
  context_id: string;
  context_name: string;
  include_original: boolean;
  include_pdf: boolean;
  include_metadata: boolean;
  responsibility_note: string | null;
  status: "pending" | "sent" | "acknowledged" | "failed";
  attempts: number;
  skipped_count: number;
  manifest: { documents: { id: string; files: unknown[] }[]; missing: { document_id: string; kind: string; reason: string }[] } | null;
  error: string | null;
  response_status: number | null;
  acknowledgement: string | null;
  created_at: string;
  finished_at: string | null;
  documents: { document_id: string; title: string }[];
}

export async function listHandoverTargets(
  token: string,
  kind: HandoverKind,
  id: string
): Promise<HandoverTarget[]> {
  const query = new URLSearchParams({ kind, id });
  const response = await request("integration-service", `handover/targets/available?${query}`, {}, token);
  return response.json();
}

export async function requestHandover(
  token: string,
  params: {
    target_id: string;
    kind: HandoverKind;
    id: string;
    include_original: boolean;
    include_pdf: boolean;
    include_metadata: boolean;
    responsibility_note?: string | null;
  }
): Promise<HandoverTransfer> {
  const response = await request(
    "integration-service",
    "handover/transfers",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(params) },
    token
  );
  return response.json();
}

export async function getHandover(token: string, id: string): Promise<HandoverTransfer> {
  const response = await request("integration-service", `handover/transfers/${encodeURIComponent(id)}`, {}, token);
  return response.json();
}

export async function listHandovers(
  token: string,
  filter: { document_id?: string; case_id?: string }
): Promise<HandoverTransfer[]> {
  const query = new URLSearchParams({ limit: "20" });
  if (filter.document_id) query.set("document_id", filter.document_id);
  if (filter.case_id) query.set("case_id", filter.case_id);
  const response = await request("integration-service", `handover/transfers?${query}`, {}, token);
  return (await response.json()).items;
}

export async function retryHandover(token: string, id: string): Promise<HandoverTransfer> {
  const response = await request(
    "integration-service",
    `handover/transfers/${encodeURIComponent(id)}/retry`,
    { method: "POST" },
    token
  );
  return response.json();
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

// --- Shares across tenants (P105-S49, ADR 0288) ----------------------------
// A folder or case shared with a person or group of another tenant of the
// platform; the people become guests here. „Geteilt aus Mandant X" is the
// other direction: what other tenants share with the signed-in person.

export async function getTenantMode(token: string): Promise<{ tenant: string | null }> {
  const response = await request("auth-service", "tenant-mode", {}, token);
  return (await response.json()) as { tenant: string | null };
}

export async function getShareTenants(token: string): Promise<TenantEntry[]> {
  const response = await request("auth-service", "share-tenants", {}, token);
  return (await response.json()) as TenantEntry[];
}

export interface CrossTenantShare {
  id: number;
  guest_username: string | null;
  guest_email: string | null;
  guest_group: string | null;
  home_tenants: string;
  resource_id: string;
  resource_type: "folder" | "case";
  label: string | null;
  role: "Lesen" | "Bearbeiten";
  state: string;
  created_at: string;
  notice_created_at: string | null;
}

export interface CrossTenantShareInput {
  tenant: string;
  username?: string;
  email?: string;
  group?: string;
  resource_id: string;
  resource_type: "folder" | "case";
  role: "Lesen" | "Bearbeiten";
  label?: string;
}

export async function listObjectShares(
  token: string,
  resourceId: string
): Promise<CrossTenantShare[]> {
  const params = new URLSearchParams({ resource_id: resourceId });
  const response = await request("auth-service", `shares?${params}`, {}, token);
  return (await response.json()) as CrossTenantShare[];
}

export async function createCrossTenantShare(
  token: string,
  input: CrossTenantShareInput
): Promise<CrossTenantShare> {
  const response = await request(
    "auth-service",
    "shares",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    },
    token
  );
  return (await response.json()) as CrossTenantShare;
}

export async function revokeCrossTenantShare(token: string, shareId: number): Promise<void> {
  await request("auth-service", `shares/${shareId}`, { method: "DELETE" }, token);
}

// What may the signed-in person do on one object (the share dialog asks for
// `folder.share`, which comes with „Vollzugriff").
export async function getObjectPermissions(
  token: string,
  principalId: string,
  resourceId: string
): Promise<string[]> {
  const response = await request(
    "permission-service",
    `effective-permissions/${principalId}/${encodeURIComponent(resourceId)}`,
    {},
    token
  );
  const body = (await response.json()) as { permissions: string[] };
  return body.permissions;
}

export interface GuestShare {
  id: number;
  resource_id: string;
  resource_type: "folder" | "case";
  label: string | null;
  role: "Lesen" | "Bearbeiten";
  guest_group: string | null;
  created_at: string;
}

export async function getMyGuestShares(token: string): Promise<GuestShare[]> {
  const response = await request("auth-service", "me/guest-shares", {}, token);
  return (await response.json()) as GuestShare[];
}

export interface ReceivedShare {
  id: number;
  from_tenant: string;
  from_tenant_name: string;
  resource_id: string;
  resource_type: "folder" | "case";
  label: string | null;
  role: "Lesen" | "Bearbeiten";
  via_group: string | null;
  shared_at: string;
  url: string | null;
}

export async function getMyReceivedShares(token: string): Promise<ReceivedShare[]> {
  const response = await request("auth-service", "me/received-shares", {}, token);
  return (await response.json()) as ReceivedShare[];
}


// --- Address book (P108-S5b, ADR 0292 Decision 2): contact-service --------------------

export type ContactKind = "person" | "organisation";
export type ContactChannelKind = "email" | "phone" | "mobile" | "fax" | "web" | "demail" | "bebpo";
export type ContactLinkRole = "sender" | "recipient" | "participant";
export type ContactTargetKind = "document" | "folder" | "case";

export interface ContactAddress {
  kind: "work" | "home" | "postal" | "other";
  street: string;
  house_number: string;
  postal_code: string;
  city: string;
  district: string;
  post_box: string;
  country: string;
  addition: string;
}

export interface ContactChannel {
  kind: ContactChannelKind;
  value: string;
  label: string;
}

export interface ContactInput {
  kind: ContactKind;
  salutation: string;
  title: string;
  given_name: string;
  family_name: string;
  organisation_name: string;
  department: string;
  function: string;
  addresses: ContactAddress[];
  channels: ContactChannel[];
  note: string;
}

export interface Contact extends ContactInput {
  id: string;
  display_name: string;
  organisation_id: string | null;
  external_id: string | null;
  active: boolean;
  merged_into_id: string | null;
  anonymized_at: string | null;
  created_at: string;
  created_by: string;
  updated_at: string;
  updated_by: string;
}

export interface ContactRef {
  id: string;
  display_name: string;
  kind: ContactKind;
}

export interface ContactLink {
  id: string;
  contact: ContactRef;
  target_kind: ContactTargetKind;
  target_id: string;
  role: ContactLinkRole;
  role_label: string;
  created_at: string;
  created_by: string;
}

export interface VCardPreviewCard {
  number: number;
  contact: ContactInput | null;
  error: string | null;
  duplicates: ContactRef[];
}

export interface VCardImportResult {
  created: number;
  skipped: number;
  errors: string[];
  ids: string[];
}

export async function searchContacts(
  token: string,
  query: string,
  options: { kind?: ContactKind; limit?: number; offset?: number } = {}
): Promise<{ items: Contact[]; total: number }> {
  const params = new URLSearchParams();
  if (query.trim()) params.set("q", query.trim());
  if (options.kind) params.set("kind", options.kind);
  params.set("limit", String(options.limit ?? 50));
  if (options.offset) params.set("offset", String(options.offset));
  const response = await request("contact-service", `contacts?${params}`, {}, token);
  return response.json();
}

export async function getContact(token: string, contactId: string): Promise<Contact> {
  const response = await request(
    "contact-service",
    `contacts/${encodeURIComponent(contactId)}`,
    {},
    token
  );
  return response.json();
}

export async function createContact(token: string, contact: ContactInput): Promise<Contact> {
  const response = await request(
    "contact-service",
    "contacts",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(contact),
    },
    token
  );
  return response.json();
}

export async function updateContact(
  token: string,
  contactId: string,
  patch: Partial<ContactInput> & { active?: boolean }
): Promise<Contact> {
  const response = await request(
    "contact-service",
    `contacts/${encodeURIComponent(contactId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    },
    token
  );
  return response.json();
}

export async function previewVCard(token: string, file: Blob): Promise<VCardPreviewCard[]> {
  const response = await request(
    "contact-service",
    "contacts/vcard/preview",
    { method: "POST", headers: { "Content-Type": "text/vcard" }, body: file },
    token
  );
  return (await response.json()).cards;
}

export async function importVCard(
  token: string,
  file: Blob,
  duplicates: "skip" | "create" = "skip"
): Promise<VCardImportResult> {
  const response = await request(
    "contact-service",
    `contacts/vcard/import?duplicates=${duplicates}`,
    { method: "POST", headers: { "Content-Type": "text/vcard" }, body: file },
    token
  );
  return response.json();
}

export async function exportContactsVCard(token: string, ids: string[]): Promise<Blob> {
  const response = await request(
    "contact-service",
    "contacts/vcard/export",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(ids),
    },
    token
  );
  return response.blob();
}

export async function listContactLinks(
  token: string,
  targetKind: ContactTargetKind,
  targetId: string
): Promise<ContactLink[]> {
  const params = new URLSearchParams({ target_kind: targetKind, target_id: targetId });
  const response = await request("contact-service", `links?${params}`, {}, token);
  return response.json();
}

export async function createContactLink(
  token: string,
  link: {
    contact_id: string;
    target_kind: ContactTargetKind;
    target_id: string;
    role: ContactLinkRole;
    role_label?: string;
  }
): Promise<ContactLink> {
  const response = await request(
    "contact-service",
    "links",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(link),
    },
    token
  );
  return response.json();
}

export async function deleteContactLink(token: string, linkId: string): Promise<void> {
  await request(
    "contact-service",
    `links/${encodeURIComponent(linkId)}`,
    { method: "DELETE" },
    token
  );
}

// --- Paper items (P108-S6/S6b, ADR 0292 Decision 3): document-service -----------------

export async function createPaperDocument(
  token: string,
  params: {
    title: string;
    folderId: string;
    objectTypeId?: number;
    attributes?: Record<string, string | string[]>;
    locationKey?: string | null;
    draft?: boolean;
  }
): Promise<DocumentSummary> {
  const response = await request(
    "document-service",
    "documents/paper",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: params.title,
        folder_id: params.folderId,
        object_type_id: params.objectTypeId ?? null,
        attributes: params.attributes ?? {},
        location_key: params.locationKey || null,
        draft: params.draft ?? false,
      }),
    },
    token
  );
  return response.json();
}

export async function setDocumentLocation(
  token: string,
  documentId: string,
  locationKey: string | null
): Promise<DocumentSummary> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/location`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ location_key: locationKey }),
    },
    token
  );
  return response.json();
}

export async function lendDocument(
  token: string,
  documentId: string,
  lentTo: string,
  due: string
): Promise<DocumentSummary> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/lend`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ lent_to: lentTo, due }),
    },
    token
  );
  return response.json();
}

export async function returnDocument(token: string, documentId: string): Promise<DocumentSummary> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/return`,
    { method: "POST" },
    token
  );
  return response.json();
}

export interface FolderMedium {
  counts: Record<DocumentMedium, number>;
  medium: DocumentMedium;
}

export async function getFolderMedium(token: string, folderId: string): Promise<FolderMedium> {
  const response = await request(
    "folder-service",
    `folders/${encodeURIComponent(folderId)}/medium`,
    {},
    token
  );
  return response.json();
}

// --- Office properties file → DMS (P108-S7b, ADR 0292 Decision 4) ---------------------

export interface OfficeProposalChange {
  attribute: string;
  current: unknown;
  proposed: unknown;
  current_text: string;
  proposed_text: string;
}

export interface OfficeProposal {
  id: string;
  document_id: string;
  version_number: number;
  state: string;
  changes: OfficeProposalChange[];
  created_by: string;
  created_at: string;
}

// The open proposal of the document's current version, or null.
export async function getOfficeProposal(
  token: string,
  documentId: string
): Promise<OfficeProposal | null> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/office-proposal`,
    {},
    token
  );
  return response.json();
}

export async function applyOfficeProposal(
  token: string,
  documentId: string,
  proposalId: string,
  attributes: string[]
): Promise<DocumentSummary> {
  const response = await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/office-proposal/${encodeURIComponent(proposalId)}/apply`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ attributes }),
    },
    token
  );
  return response.json();
}

export async function rejectOfficeProposal(
  token: string,
  documentId: string,
  proposalId: string
): Promise<void> {
  await request(
    "document-service",
    `documents/${encodeURIComponent(documentId)}/office-proposal/${encodeURIComponent(proposalId)}/reject`,
    { method: "POST" },
    token
  );
}
