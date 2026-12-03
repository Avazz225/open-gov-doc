# 0287 — Integration surface for Fachverfahren: CMIS, a published API contract, machine clients, webhooks, OData, hand-over and xdomea FVDaten — scoping

**Status:** accepted (P105-S27, scoping only; the build is P105-S28 to P105-S39)

## Context

This is Phase 105, candidate 6. P103-S5's tender research ranks integration first among municipal
demands:
- **Municipal:** connecting the existing Fachverfahren is the most frequent requirement, named in about
  16 TED notices. One city budgets 100 person-days just for „Nachprogrammierungen … von Schnittstellen
  zu Fachverfahren“. A district scores „number of integrated Fachverfahren“ with 400 points.
- **State:** CMIS appears in 3 of 4 detailed system tenders, twice as the point where an external
  workflow or Fachverfahren attaches. Two state tenders ask for REST/OData besides.
- **Europe:** buyers want a documented API whose changes don't break existing integrations (ES, NL,
  CH).
- **xdomea:** the specification has its own message group for exchanging data between Fachverfahren and
  DMS (FVDaten, 0601–0613). Tenders don't name it explicitly; it is the standardised way of the same
  thing.

Buyers treat the E-Akte as a back-end repository that other systems file into, read from and get
notified by. OG Doc has the parts for people and for its own apps, but not a stable, documented surface
for other systems.

**User decisions this session:**
- **CMIS: the Browser Binding, complete.** This covers:
  - full navigation and the version series;
  - object types and their attributes as CMIS types and properties;
  - CMIS query, a subset mapped onto search;
  - reading ACLs;
  - the change log.

  It is one binding, checked against real clients. No AtomPub.
- **Machine clients: OAuth 2.0 client credentials.** Each Fachverfahren gets a Keycloak client, created
  in admin-ui as a „Fachverfahren-Anbindung“. It holds roles like an account and appears in the audit
  trail under its own name. It is the standard for REST, CMIS, OData and webhooks.
- **Also in scope:** webhook subscriptions, an OData read endpoint, the user action „An Fachverfahren
  übergeben“, and connector templates.
- **xdomea FVDaten: complete**, all messages 0601–0613.

## What exists

- **CMIS** (`cmis-connector`, ADR 0036): a hand-implemented Browser Binding subset of about 14
  endpoints. It covers repositoryInfo, children, object by id or path, content, create, update (name
  only), move, delete, deleteTree, setContent, checkOut/cancelCheckOut/checkIn, and HTTP Basic against
  `POST /login`. It is missing:
  - descendants, folderTree, parents and the checked-out list;
  - getAllVersions, the type system, custom properties, query, ACL, change log, renditions and
    allowableActions.
- **REST:** every service is FastAPI with its own OpenAPI document. Each is reachable through the
  gateway at `/api/<service>/openapi.json` with a token and titled `version 0.1.0`. There is no merged
  contract, no marking of what is public, no stability or deprecation rule, and no breaking-change
  check.
- **Identity:**
  - people come from Keycloak, technical accounts from the local issuer (ADR 0063/0065);
  - the gateway validates Keycloak tokens with audience `dms-api`, and permission checks use the
    token's `sub`;
  - permission-service already knows the principal type `service`;
  - there is no client-credentials path and no admin page for machine clients.
- **Events:** NATS carries domain events for documents, folders, cases and workflows, among them
  `document.created`, `document.version.created`, `document.metadata.updated`,
  `document.resource.moved`, `document.deleted`, `folder.*`, `case.created`, `case.closed`,
  `case.document.added` and `workflow.*`. audit-service records them with a hash chain and serves
  `GET /events`.
- **Webhooks:** notification-service delivers a `webhook` channel (`POST` with subject/body, SSRF guard
  from ADR 0186, retries from ADR 0079). It is a notification channel; there is no subscription to
  events.
- **Search:** search-service has full text with its own query language, facets, and filters by folder,
  type, creator, dates and `attr.<name>` with ranges, sort and paging. It is permission-filtered.
- **Links:** direct links into user-ui by id (ADR 0109); Fachverfahren can open a document or folder
  in OG Doc.
- **xdomea** (`libs/dms-xdomea`):
  - vendored schemas 3.0.0, 3.1.0 and 4.0.0 for Abgabe and Aussonderung only;
  - reader, package and conformity matrix;
  - archival-service exchanges through a folder or by download/upload.
  - **FVDaten:** neither its schemas nor any message is there.

## Decision 1 — Machine clients („Fachverfahren-Anbindungen“)

- **Shape:** a Fachverfahren is a Keycloak **confidential client with a service account** in realm
  `dms`. It carries an audience mapper to `dms-api` and uses the client-credentials grant. The token's
  `sub` is the service account's id, so the existing RBAC works unchanged.
- **Roles:** assigned to that principal with the existing role assignments, scoped to the folders or
  object types the Fachverfahren serves. Least privilege is the default; four-eyes applies as for any
  assignment.
- **auth-service** gets `/integration-clients`:
  - create returns client id and secret **once**; rotate secret, disable, enable, delete, list;
  - optional `private_key_jwt` with an uploaded certificate instead of a secret;
  - events `auth.integration_client.*`.
- **Gateway:**
  - accepts these tokens like any Keycloak token;
  - a rate limit of its own per client, configurable;
  - the actor in the audit trail is the client's display name, `on_behalf_of` stays empty.
- **CMIS and OData clients** that only speak HTTP Basic send client id and secret as Basic credentials.
  The connector exchanges them for a token, as it does today for passwords.
- **UIs and tools:**
  - admin-ui page „Fachverfahren-Anbindungen“ (Compliance or Integration group) shows clients, last use
    and roles, with a link to the role assignment;
  - CLI `dms integration-client …`;
  - config export carries the client metadata but **never** secrets.

## Decision 2 — A published API contract with a stability rule

- **Public subset:** the services mark their endpoints with an OpenAPI tag `public` (stable) or `beta`.
  Everything unmarked is internal. The first public set covers what a Fachverfahren needs:
  - folders (Akten), cases (Vorgänge) and documents: create, read, update metadata, move, versions,
    content and renditions, trash;
  - search, object types and the reference number;
  - direct links, webhooks, the hand-over and OData.
- **One contract:**
  - the gateway serves the merged document at `GET /api/openapi.json`, public and beta only, with the
    product version;
  - a rendered reference at `/api/docs` uses a bundled static viewer, no CDN;
  - the same file is committed per release as `docs/api/og-doc-api-<version>.json`;
  - each service's own `info.version` becomes its component version (ADR 0282) instead of `0.1.0`.
- **Stability rule** (`docs/api/stability.md`):
  - public endpoints don't break within a major version;
  - additions are allowed;
  - removals and incompatible changes need a deprecation of at least two minor releases;
  - deprecations are announced with `Deprecation`/`Sunset` headers (RFC 9745/8594) and in the
    changelog;
  - beta can change with notice.
- **Check:** `scripts/api-contract.py check` compares the current merged contract with the last
  release's and fails on a breaking change to a public operation (removed path or method, removed or
  newly required field, narrowed type). It runs in the regression and the release process. Standard
  library plus the existing tooling; no new runtime dependency.

## Decision 3 — CMIS Browser Binding, complete

The work goes into `cmis-connector`, still hand-implemented (ADR 0036).
- **Navigation:** descendants, folderTree, parent(s) (`getObjectParents`, `getFolderParent`), the
  checked-out list, and paging (`maxItems`/`skipCount`).
- **Versioning:**
  - `getAllVersions`, the object of the latest version, version series properties;
  - check-in without new content and with properties;
  - the PWC stays the locked original (ADR 0036), documented as such.
- **Types and properties:**
  - `cmis:document`/`cmis:folder` plus one CMIS type per OG Doc object type, as
    `typeChildren`/`typeDescendants`/`typeDefinition`;
  - attributes are mapped to CMIS property definitions: string, integer, decimal, boolean, datetime,
    choice lists from enums;
  - properties are read and written on create, update and check-in;
  - `bulkUpdateProperties` is included.
- **Query:** a CMIS QL parser for the subset Fachverfahren use, mapped onto search-service and
  permission-filtered like any search:
  - `SELECT` of properties, `FROM` a type;
  - `WHERE` with `=`, `<>`, `<`, `<=`, `>`, `>=`, `LIKE`, `IN`, `IS [NOT] NULL`, `IN_FOLDER`,
    `IN_TREE`, `CONTAINS` and `AND`/`OR`/`NOT`;
  - `ORDER BY`, paging.
  - **Not supported:** joins and `SCORE()` other than default ordering. They answer with
    `notSupported`.
- **ACL:** `getACL` from permission-service. The effective permissions per principal map to
  `cmis:read`/`cmis:write`/`cmis:all` plus OG Doc's own permission names. `applyACL` is not supported;
  rights stay managed in OG Doc.
- **Change log** (`getContentChanges`): from audit-service's events for documents and folders
  (created, updated, deleted, security). The change token is the audit event id. Only objects the
  caller can read are listed; deleted ones show id and type only.
- **Also:**
  - `allowableActions` from the caller's effective permissions;
  - renditions: the PDF rendition from rendering-service and a thumbnail;
  - `repositoryInfo` declares the capabilities honestly.
- **Checks:**
  - tests with `cmislib` as a client;
  - a run of the OpenCMIS TCK (Java) in a throwaway container for evidence only. The JVM stays out of
    the product (ADR 0236).
  - A CMIS conformity statement `docs/cmis-conformity.md` lists every service and binding feature as
    supported or not.

## Decision 4 — Webhook subscriptions

- **New service `integration-service`** (own schema). It holds what OG Doc offers to other systems and
  isn't a person's work: subscriptions, deliveries, hand-over targets and transfers, OData, and the
  FVDaten exchange.
- **Subscription:** owner (an integration client, or an admin for it), target URL, event types, an
  optional scope (folder subtree, object type, case), active flag, secret.
  - The URL passes the SSRF guard (ADR 0186). Private addresses are allowed only when listed
    (`DMS_INTEGRATION_ALLOWED_NETWORKS`), as for LDAP (ADR 0284).
- **Delivery:**
  - integration-service consumes the domain events from NATS. Per subscription it checks that the
    owner may read the object (permission-service batch check) before sending, so no event leaks
    beyond a subscriber's rights.
  - The payload is minimal: event id, type, time, object id and type, folder or case id, version.
    The subscriber fetches details through the API with its own rights.
  - Signed per „Standard Webhooks“: `webhook-id`, `webhook-timestamp`, and `webhook-signature` as
    HMAC-SHA256 over id.timestamp.body.
  - Retries with exponential backoff for 24 hours, then `failed`. The subscription is paused after
    repeated failure, with an alert through monitoring.
  - A delivery log per subscription and a manual redelivery.
- **Management:**
  - API `/webhooks/subscriptions`, the client manages its own;
  - admin-ui page inside „Fachverfahren-Anbindungen“;
  - CLI `dms webhook …`;
  - config export without secrets.

## Decision 5 — OData read endpoint

- **What:** OData v4, read-only, in integration-service at `/odata/` through the gateway.
- **Entity sets:** `Akten` (folders), `Vorgaenge` (cases) and `Dokumente` (documents with current
  version metadata), plus one entity set per object type with its attributes as typed properties.
  `$metadata` describes them.
- **Query options:** `$filter` (eq, ne, gt, ge, lt, le, and, or, not, `contains`, `startswith`,
  date functions), `$select`, `$orderby`, `$top`/`$skip`, `$count`, server-driven paging with
  `@odata.nextLink`. No `$expand` in the first version, except `Dokumente` of an `Akte`.
- **Rights:** results are permission-filtered for the caller through the same path as search; no
  content is served, only metadata and links.
- **Clients:** Excel and Power BI use HTTP Basic with an integration client's id and secret, or a
  person's account where the operator allows it, exchanged for a token. Tools with OAuth use the
  token.

## Decision 6 — „An Fachverfahren übergeben“

- **Targets:** an admin configures hand-over targets in integration-service (admin-ui inside
  „Fachverfahren-Anbindungen“): name, which object types or folders may use it, and the transport.
  - **HTTP(S) POST:** multipart with the files and a JSON metadata part, signed like webhooks.
  - **Exchange folder:** a mounted directory, files plus a JSON or xdomea manifest.
  - **xdomea:** FVDaten `SGOErstellen`/`DokumentAktualisieren` to the target's exchange path
    (Decision 7).
- **The action in user-ui:**
  - select documents (or a folder or case), choose a target, choose original and/or PDF rendition and
    whether metadata goes along;
  - optionally record a change of responsibility (Zuständigkeitswechsel) as a note on the case.
- **Record:** each hand-over is a transfer record with status (sent, failed, acknowledged where the
  transport answers). It is shown in the document's history and audited
  (`integration.handover.*`). Retry is manual.
- **Rights:** the user needs read on the objects and the right to use the target (a capability
  `integration.handover` per target role).

## Decision 7 — xdomea FVDaten, complete

- **Schemas:** the FVDaten XSDs of 4.0.0 (and 3.x where they exist) are vendored unmodified into
  `libs/dms-xdomea`, with the lib's models, reader and writer.
- **All messages 0601–0613** (exact names and numbers verified against the specification in the
  session):
  - SGOErstellen, SGOAblegen, DokumentAktualisieren;
  - SGOAnsehen, SGOBearbeiten, SGODrucken, SGOSuchen;
  - MetadatenAnlegen, MetadatenAktualisieren, MetadatenAnsehen, MetadatenLoeschen;
  - ProtokolleintragErstellen, SGOLoeschenMarkieren.
- **Roles:** OG Doc is the DMS side.
  - Incoming requests from a Fachverfahren are carried out with the Fachverfahren's integration
    client and its rights.
  - Answers follow the specification's message pairs.
  - „Ansehen“/„Bearbeiten“/„Drucken“ answer with a direct link (ADR 0109) and the content where the
    message carries it.
  - „LoeschenMarkieren“ sets a deletion mark that the normal retention and deletion path honours;
    there is no direct deletion.
- **Transport:**
  - the exchange folder per Fachverfahren, as for the Aussonderung;
  - an HTTP endpoint `POST /xdomea/fvdaten` on integration-service for direct delivery;
  - XTA 2 stays out (candidate 12).
- **Validation:** against the XSD on the way in and out. Invalid messages are rejected with the
  specification's error answer and logged.
- **Conformity:** `docs/xdomea-conformity.md` and `GET /xdomea/conformity` list the FVDaten group as
  supported, per message.

## Decision 8 — Connector templates

Runnable, tested examples in `connectors/templates/`, each with a German README:
1. **„Fachverfahren legt Akte an und legt ab“:** a small Python client (httpx).
   - It gets a token by client credentials, finds or creates the Akte by the Fachverfahren's own
     reference, files a document with metadata, and versions it.
   - It receives webhooks and verifies their signature.
2. **CMIS client:** `cmislib`, navigating, querying and checking in a version.
3. **OData:** a curl and Python example, and a step-by-step guide for Excel and Power BI.
4. **xdomea FVDaten:** a sample sender that drops SGOErstellen into the exchange folder and reads the
   answer.

The templates run in the candidate's closing session against a compose profile `fachverfahren-sim`.
That profile is a small simulated Fachverfahren that receives webhooks and hand-overs and sends FVDaten
messages.

## Sessions

- **P105-S28 — Machine clients.**
  - auth-service `/integration-clients`: Keycloak confidential clients with a service account, audience
    mapper, secret once, rotation, `private_key_jwt`;
  - gateway rate limit per client; audit actor;
  - admin-ui „Fachverfahren-Anbindungen“; CLI; config export without secrets;
  - Basic-to-token exchange shared by CMIS and OData.
- **P105-S29 — API contract.**
  - `public`/`beta` tags in the services; component versions in `info.version`;
  - the merged contract and `/api/docs` at the gateway;
  - `docs/api/stability.md`, Deprecation/Sunset headers;
  - `scripts/api-contract.py` in the regression; the first committed contract.
- **P105-S30 — CMIS I: navigation and versions.** descendants, folderTree, parents, the checked-out
  list, paging, getAllVersions, latest version, check-in with properties, allowableActions,
  renditions.
- **P105-S31 — CMIS II: types and properties.** Object types as CMIS types; attributes as property
  definitions; properties on create, update and check-in; bulkUpdateProperties.
- **P105-S32 — CMIS III: query, ACL, change log.** The CMIS QL subset on search; getACL; getContentChanges
  from the audit trail; repositoryInfo capabilities; `cmislib` tests; TCK run; `docs/cmis-conformity.md`.
- **P105-S33 — integration-service and webhooks.** The new service (schema, registry, Helm, compose);
  subscriptions, permission-checked delivery, Standard Webhooks signatures, retries, delivery log;
  admin-ui and CLI.
- **P105-S34 — OData.** `$metadata` with object-type entity sets, the query options, paging,
  permission filtering; Basic exchange for Excel and Power BI.
- **P105-S35 — „An Fachverfahren übergeben“.** Targets (HTTP, exchange folder, xdomea hook); the user-ui
  action; transfer records in history and audit; admin-ui.
- **P105-S36 — FVDaten I.** Vendored schemas, the lib's models, the exchange folder and HTTP intake; the
  creating and filing messages (SGOErstellen, SGOAblegen, DokumentAktualisieren) and Metadaten*.
- **P105-S37 — FVDaten II.** Viewing, editing, printing, searching, protocol entry and deletion mark;
  error answers; conformity matrix; the xdomea hand-over transport of S35.
- **P105-S38 — Connector templates.** The four templates with READMEs; the `fachverfahren-sim`
  profile; tests that run the templates against the stack.
- **P105-S39 — Rehearsal and close.**
  - an end-to-end rehearsal with the simulated Fachverfahren (client, webhooks, hand-over, OData,
    CMIS, FVDaten);
  - operator guide `docs/operations/fachverfahren.md`;
  - skill recipe; full regression. Candidate 6 closed.

## Consequences

- **A public contract binds OG Doc.** Changes to public endpoints follow the stability rule, checked
  in the regression. The marking of public endpoints becomes part of review.
- **A new service:** integration-service is the 34th service, with its own schema, Helm chart entry and
  registry entry.
- **Security:**
  - machine clients get rights like people, so least privilege is the operator's task. The admin page
    shows each client's roles and last use.
  - Webhooks carry minimal payloads and are rights-checked per event. Secrets are shown once and never
    exported.
- **CMIS stays a binding, not a second rights model.** ACLs are read-only; rights are managed in OG Doc.
- **Not decided here:**
  - AtomPub and Web Services bindings (not chosen);
  - GraphQL;
  - XTA 2 (candidate 12);
  - an SAP ArchiveLink connector (candidate 14);
  - writing ACLs through CMIS.

## Built in P105-S28 — machine clients

- **auth-service `/integration-clients`** as Decision 1 describes:
  - **Keycloak shape:** a confidential client `fv-<slug>` with a service account; the audience mapper
    to `dms-api`; hard-coded claims `dms_integration_client` and `dms_rate_limit`; 5-minute tokens
    without a refresh token.
  - **Authentication:** a secret shown once (create and rotation), or `private_key_jwt` against an
    uploaded certificate.
  - **Operations:** disable/enable, delete with revoked role assignments; events
    `auth.integration_client.*`.
- **Basic exchange:** `POST /login` recognises a `fv-…` username and runs the client-credentials grant.
  CMIS (checked live), WebDAV and the coming OData need no change of their own.
- **Gateway:** a bucket `integration-client:<id>` with the client's limit from its token. Live: at
  120/min, 22 of 140 requests got 429 while a person in parallel was unaffected.
- **Config export:** category `integration_clients` by client id, never a secret. Import creates or
  updates clients; a created secret client's secret is unseen until rotated.
- **admin-ui** „Fachverfahren-Anbindungen" (Verwaltung) and **CLI** `dms integration-client`.
- **Deviations and findings:**
  - **Machine clients are not in „everyone" (new, found live).**
    - **Found live:** the implicit group grants every authenticated principal read, write and delete
      at the root (ADR 0067). A fresh client with only „Demo: Lesen" could create a folder; least
      privilege as Decision 1 means it wasn't possible.
    - **Fix:** permission-service has a register `machine_principal`. Its members are left out of
      „everyone" in the three permission queries and the lane memberships, through a correlated
      `NOT EXISTS`. auth-service registers each client on creation and import, on the admin's behalf.
      If that fails, the client is deleted again; on deletion the mark is removed.
    - **Live afterwards:** without a role 403; with „Demo: Lesen" reading, no creating.
  - **Last use comes from Keycloak** (`CLIENT_LOGIN` events, switched on by the bootstrap by adding
    only that type), not from the gateway. auth-service needs no Redis, and compose and Helm stay
    unchanged. It is the last token issued, which tokens of 5 minutes make close to the last use.
  - **The audit actor is the service account** (`service-account-fv-…`), resolved like any account.
    Keycloak doesn't allow renaming it, so the display name lives on the admin page, not in the
    trail.
  - **The root:** a machine client sees the root only with a right there. It addresses its folders by
    id; CMIS lists the root children it may read.
- **The skill's package preview** (`preview-package.sh`) knows `accessibility_config` (missing since
  S25) and `integration_clients`; the CLI test that checks this had not run since S25.
- **Checks:**
  - **Suites:** auth-service 219 (+7, against the real Keycloak), permission-service 249 (+2),
    gateway-service 40 (+1), config-service 77, CLI 415 (+1), admin-ui vitest 485 (+3).
  - **Live, end to end:**
    - create in admin-ui as `demo.verwaltung`; the secret panel is focused; no horizontal scroll at
      390 px;
    - a role on the demo folder; a token from Keycloak's public endpoint;
    - reading through the gateway; creating refused;
    - CMIS with HTTP Basic (client id and secret) lists only the readable folder;
    - rotation, the rate limit, the audit events;
    - service accounts absent from the user list.
  - **Cleaned up:** probe clients deleted, the register empty.

## Built in P105-S29 — API contract

- **Marking:**
  - `dms_common.api_contract.PUBLIC`/`BETA` go into the route's `openapi_extra` as `x-stability`;
    `deprecated(since, sunset)` adds `x-deprecated-since`/`x-sunset`.
  - **Deviation:** an extension field, not an OpenAPI tag (Decision 2). Tags group the reference by
    service; the stability is a property of its own.
- **First public set: 38 operations.**
  - **folder-service (7):** create, read, children, breadcrumb, change, trash, restore.
  - **document-service (16):** create, list, by Kennzeichen, read, change, trash, restore, versions,
    one version, content of current and of one version, check-in, lock read/set/release; export as
    beta.
  - **case-service (6):** create, list, by Vorgangsnummer, read, its documents; removing a document
    beta.
  - **search-service (2):** search, facets.
  - **object-type-service (4):** list, read; validate and next Kennzeichen beta.
  - **auth-service (3):** account lookup by id and name; `/login` beta.
- **`info.version`:** every service's app now carries its component version (33 services; it was
  FastAPI's default 0.1.0).
- **The contract:**
  - **`scripts/api-contract.py build`** imports the services that mark something and merges their
    marked operations:
    - paths as the gateway serves them;
    - the service as tag;
    - schema names prefixed with the service and only the reached schemas kept;
    - the gateway's `X-DMS-*` and transport headers left out;
    - **operation and model docstrings left out:** found while checking `/api/docs`, they are
      developers' notes in English with session references.
  - The result is `docs/api/og-doc-api.json`. `info.version` is the product version (`VERSION`).
  - **`check`** fails when the file is stale or a public operation broke against the last release
    (`docs/api/releases/og-doc-api-<version>.json`). It runs in `scripts/run-tests.sh` next to ruff as
    „API-Vertrag“.
  - **`scripts/versions.py release`** freezes the contract under the release's version and sets the
    working copy's version.
  - **Breaking:**
    - an operation or parameter removed;
    - a new required parameter or request field;
    - a narrowed request type;
    - a response field removed, made optional or with a widened type;
    - a 2xx response removed;
    - public downgraded.

    Beta and additions are free.
- **Gateway:**
  - serves the file from its image at `GET /api/openapi.json` and renders `/api/docs`;
  - adds Deprecation/Sunset/Link to responses of deprecated operations.
  - **Deviation:** the file, not a live merge of the services' documents, so it is complete while a
    service is down and identical to the checked release.
- **`docs/api/stability.md`** (German, for Fachverfahren vendors): the tiers, what breaks and what
  doesn't (clients tolerate unknown fields and values), deprecation by at least two minor releases,
  sign-in, rate limit, error shape, direct links, and the developer side. CONTRIBUTING DoD item 9.
- **Checks:**
  - **Tests:** dms-common `test_api_contract` 3 (merge, breaking changes, matcher); gateway 42 (+2).
  - **All 33 apps** import and produce their OpenAPI with their version.
  - **The check** flags simulated breaks against a temporary release baseline (exit 1).
  - **Live:** `/api/openapi.json` (31 paths, 38 operations) and `/api/docs`. axe found no issue at
    1400/320 px, light and dark. The first 320 px run had a 637 px page and unfocusable scroll
    tables; both are fixed.
  - The document-service OpenAPI through the gateway reports 1.1.0.

## Built in P105-S30 — CMIS I: navigation, versions, actions, renditions

- **Security fix first: the connectors' actor is the principal id.**
  - **Before:** cmis- and webdav-connector passed the HTTP Basic **username** as `X-DMS-Principal`.
    Rights, teamspaces and the machine-principal register are keyed by the Keycloak `sub`. So through
    CMIS/WebDAV a person's own role assignments didn't apply, and a Fachverfahren client got
    „everyone"'s full rights, bypassing S28's least privilege.
  - **Found:** while planning this session; S28's live check had looked only at the first listed
    object.
  - **Fix:** `dms_connector_sdk.LoginVerifier` reads the `sub` of the token auth-service issues and
    caches successful sign-ins for 60 s.
  - **Errors:** a backend refusal is now a CMIS error (`permissionDenied`, `objectNotFound`,
    `constraint`) instead of a 500.
  - **Live:** a client without a role gets 403 on the root; with „Demo: Lesen" it lists the demo
    folder and its allowable actions show read only.
- **Navigation:**
  - `children` with `maxItems`/`skipCount`, `pathSegment` and `includeAllowableActions`;
  - `descendants`/`folderTree` with `depth` (-1 = all, capped at 10 levels / 5000 objects);
  - `parents`, `parent` (the root has none), `checkedout` on the repository URL (document-service
    `GET /documents/checked-out`, new).
- **Version series:**
  - `versions` (getAllVersions, newest first); older versions as objects `<id>;<n>` with their own
    label, author, date, size, comment and content; the latest keeps the plain id;
  - `cmis:versionSeriesId`, `returnVersion=latest`;
  - writes to an older version answer `versioning`.
  - **Check-in:** with properties (`cmis:name`) and without content (the current content becomes the
    next version).
- **Allowable actions:** mapped from permission-service's effective permissions per object.
- **Renditions:** rendering-service's ready renditions (`pdf`, `cmis:thumbnail`), streamed by
  `streamId`.
- **repositoryInfo:** `capabilityGetDescendants`/`GetFolderTree` true, `capabilityRenditions` read.
- **Checks:**
  - **Suites:** cmis-connector 25 (+8), webdav-connector 19, document-service 521,
    dms-connector-sdk 21 (+2).
  - **Live:** the machine client through CMIS, as above.

## Built in P105-S31 — CMIS II: types and properties

- **Types:** every object type is `ogdoc:<id>` below `cmis:document`/`cmis:folder`.
  - The repository offers `typeChildren` (paging, `includePropertyDefinitions`), `typeDescendants` and
    `typeDefinition`.
  - The standard `cmis:*` definitions live on the base types; derived types inherit them.
  - Object types are cached 60 s from object-type-service.
- **Properties:** an attribute is `ogdoc:<slug>`, an ASCII identifier also for CMIS QL (S32); the
  display name stays the attribute's.
  - **Kennzeichen:** `ogdoc:Kennzeichen`, read-only on every type.
  - **Computed attributes:** read-only; required ones are `required`.
  - **Data types:** string/reference/integer/decimal/date (as datetime)/boolean.
- **Reading:** typed objects show their type and values.
- **Writing:**
  - create with `cmis:objectTypeId` and attributes;
  - `update`, `checkIn` and `bulkUpdate` with `cmis:name` and attributes, merged with the current
    values, since the services replace the set.
  - The type is fixed after creation.
- **SDK:**
  - `TreeFolder`/`TreeDocument` carry type and attributes; new attribute setters.
  - **Fixed:** every 400 on creation was taken for an unknown folder. A required attribute missing now
    raises `AttributeValidationError` — `constraint` in CMIS, 403 in WebDAV, as structure rule errors.
- **Not done:** the type-annotated `properties` form (still succinct only), types created through
  CMIS, multi-valued properties (OG Doc's attributes are single-valued).
- **Checks:** cmis-connector 28 (+3, with object types made for the test), webdav-connector 19,
  migration-service 21, dms-connector-sdk 21; ruff green.

## Built in P105-S32 — CMIS III: query, ACL, change log

- **Query:** a hand-written CMIS QL parser (`query.py`) for the subset in `docs/cmis-conformity.md`.
  - Document candidates come from search-service (permission-filtered; a top-level `CONTAINS` is its
    query, a top-level `IN_FOLDER` its folder filter); folder candidates come from the folder tree.
  - Every other condition is evaluated in the connector on the objects themselves, so results are exact
    within the candidate limits (search-service's hard limit, `cmis_max_query_rows`).
  - `JOIN`, `SCORE()`, `ANY`, aliases and `searchAllVersions` are `notSupported`/`invalidArgument`.
- **ACL (read-only, `discover`):** role assignments on the object and, while it inherits, on its
  folders; folder and document rights only; `cmis:read`/`write`/`all`, the OG Doc rights as `ogdoc:*`
  with `onlyBasicPermissions=false`; „everyone" as `anyone`; visible to principals who may change the
  object.
- **Change log (`objectidsonly`):** from the audit trail. The token is the audit event id; audit-service
  gained `GET /events?after_id=` (oldest first). The connector reads it under its own principal with
  the seeded role `service-change-log` (`audit.read`), assigned at start. Deleted entries carry id and
  type only, the others only for objects the caller may read; `changesIncomplete` because archived
  audit months are left out.
- **Interoperability:**
  - typed `properties` beside `succinctProperties`; repositoryInfo URLs from the request (proxy
    headers);
  - cmislib (16-step scenario) passes;
  - the OpenCMIS TCK runs in a throwaway container. Its findings were fixed: property definitions,
    unknown types, `contentStreamAllowed=required`, `onlyBasicPermissions`, allowable actions on every
    object, the raw media type, trashed documents gone by id. The remaining failures are documented
    limitations in `docs/cmis-conformity.md`.
- **Not done:** applyACL, relationships, policies, items, secondary types, type mutability, change
  tokens, a separate PWC object.

## Built in P105-S33 — integration-service and webhooks

- **Service:** `integration-service` (port 8036, schema `integration`, role `svc_integration`, Helm and
  compose). Secrets are encrypted at rest with `DMS_INTEGRATION_SECRETS_KEY`; targets pass the outbound
  guard on save and before every attempt, without redirects.
- **Events:** durable consumers on `document.>`, `folder.>` and `case.>` with `deliver_new`, so a new
  installation doesn't replay history. 21 subscribable events (`GET /webhooks/event-types`) map the
  internal ones, e.g. `document.metadata.updated` and `document.classification.changed` to
  `document.updated`.
- **Matching:**
  - the owner must be a machine client (permission-service `GET /machine-principals/{id}`, new);
  - a read check per owner and event (fail closed);
  - the scope from the object itself: document-service reads it for the trusted principal
    `integration-service` (without a `document.viewed` trace), folder-service's new service-only
    `/folders/{id}/meta` (trashed folders included) and `/subtree-ids` (cached, a miss re-checked at
    most once a second);
  - one delivery row per subscription and event (unique), so a redelivered NATS message changes
    nothing.
- **Delivery:**
  - payload `{"type", "timestamp", "data"}` with ids only (event, object, folder or case, object type,
    version; parent for folders, document for case events);
  - Standard Webhooks headers; `webhook-id` stays the same across retries; on rotation the old secret
    signs alongside for 24 h;
  - 8 attempts (immediately, then after 5 s, 5 min, 30 min, 2 h, 5 h, 10 h, 6.5 h), then `failed`;
  - after 3 failed deliveries in a row, or at once on `410 Gone`, the subscription pauses with a
    reason; resuming clears it. A test delivery (`webhook.test`) is tried once and never pauses;
  - a worker claims due deliveries with `FOR UPDATE SKIP LOCKED` and a lease, so replicas don't send
    twice.
- **Observability:** audit events `integration.webhook.*` (created, updated, deleted, secret rotated,
  paused, delivery failed, redelivered); sensors `integration.webhooks.subscriptions_paused`,
  `.deliveries_pending` and `.deliveries_failed_24h` for ordinary alert rules.
- **Management:**
  - API `/webhooks/…` (beta): a machine client manages its own subscriptions; an admin with user
    management manages all and creates them for a client; others get 404;
  - admin-ui section „Webhook-Abonnements“ below the connections, with the one-time secret panel,
    test, pause/resume, rotation and the delivery log with redelivery;
  - CLI `dms webhook`;
  - config category `webhook_subscriptions`: the owner travels as its `client_id` (auth-service
    `GET /integration-clients/principals`, new), because a service account's id differs per
    installation; never a secret.
- **Not done:** per-subscription retry schedules, payload templates, event filters on attributes,
  mTLS to the target.

## Built in P105-S34 — OData read endpoint

- **Where:** integration-service `/odata/` (gateway `/api/integration-service/odata/`), OData 4.0,
  read-only, JSON; guide `docs/api/odata.md`. Not part of the OpenAPI contract, `$metadata` describes it.
- **Entity sets:** `Akten`, `Dokumente`, `Vorgaenge` with German property names, plus one set per object
  type (documents or folders) with its attributes as typed properties, named like the CMIS ids of S31; a
  `Link` into user-ui on every entity. `$metadata` validates against the OASIS CSDL 4.01 schemas.
- **Query path (deviation from "the same path as search"):** search-service caps its candidate set, which
  would silently truncate exports and counts, and indexes neither folders nor cases. Instead:
  - a new lib `dms-odata` parses `$filter`/`$orderby` (comparisons, `and or not`, `in`, the string and
    date functions), type-checks them against the entity set and compiles a resolved JSON tree to
    SQLAlchemy;
  - document-, folder- and case-service each got a service-only `POST /odata/scan` that compiles the
    tree over its own column whitelist (attributes as `attr:<name>`, cast only where the stored value
    fits, PostgreSQL 16 `pg_input_is_valid`) and returns what their listings show;
  - integration-service batch-checks every row for the caller and pages over the readable ones with
    an opaque `$skiptoken` (scan offset, remaining `$skip`/`$top`), up to a scan budget per request.
  - OData's two-valued logic holds: `ne` is `IS DISTINCT FROM`, `not` is `IS NOT TRUE`.
- **Options:** `$filter $select $orderby $top $skip $count $expand(Dokumente on Akten) $skiptoken`,
  key access, `Akten('<id>')/Dokumente`, `/$count`, `Prefer: odata.maxpagesize`.
- **Basic exchange:** the gateway accepts HTTP Basic on the OData routes only, exchanges it through
  auth-service `POST /login`, caches the token for less than its lifetime, rate-limits new exchanges per
  address, and answers a missing `Authorization` with a Basic challenge. A person's password is
  accepted only when the operator allows it (`DMS_BASIC_AUTH_ALLOW_PERSONS`); a Bearer token works for
  everyone.
- **admin-ui:** the one-time secret panel names the OData address.
- **Not done:** `$search`, `$apply`, nested `$expand` options, writing, delta links; Excel and Power BI
  themselves weren't run (no such client in the build environment) — the protocol side was checked.

## Built in P105-S35 — „An Fachverfahren übergeben“

- **Targets** in integration-service, managed in admin-ui („Übergabeziele“ on the
  Fachverfahren-Anbindungen page, `admin.user_management`): HTTP(S) or an exchange folder, restricted by
  object types, folder subtrees and roles.
  - **HTTP:** one multipart POST (a `metadata` JSON part and a part per file), signed with Standard
    Webhooks headers over the whole body; a JSON answer with `"status": "acknowledged"` and a reference
    makes the transfer acknowledged.
  - **Exchange folder:** a directory per transfer with the files and `manifest.json`, written under a
    temporary name and renamed when complete.
  - **xdomea:** refused for now; the FVDaten transport is added with S37 (a third branch in the
    transport dispatch).
- **The action in user-ui** for a document (preview menu), a folder (context menu) and a case (detail
  view), shown with the capability only: target, original/PDF/metadata, and for a case an optional
  change of responsibility.
- **Rights (Decision 6 made concrete):** the capability `integration.handover` (seeded role
  `handover-users`, assigned to nobody) and, where a target names roles, one of them; read on the folder
  or case and on each document. Unreadable or not-allowed documents of a folder or case are left out and
  only counted. integration-service checks the user's rights itself and then reads the files as a
  trusted service; rendering-service got the same trusted-read rule as document-service for that.
- **Record:** a transfer with status (pending, sent, acknowledged, failed), the files sent and what was
  missing (e.g. no PDF version yet); shown in the document's preview and the case view, audited
  (`integration.handover.*`); retry is manual. A sensor counts failed transfers.
- **Deviation:** OG Doc has no case notes, so the change of responsibility is recorded on the transfer,
  audited with the case as subject (`integration.handover.responsibility_changed`) and shown in the case
  view's hand-over list.
- **Not done:** the xdomea transport (S37); acknowledgement from an exchange folder (only HTTP answers);
  hand-over targets in the configuration export; a CLI.

## Built in P105-S36 — FVDaten I

- **Verified against the specification (Decision 7 left this open):** xdomea 4.0.0's group
  „Fachverfahrensdaten austauschen“ has **32** messages, 0601–0632 (codelist nachrichtentyp 3.0), not
  13, and numbers them differently from the list above: 0601 DokumentAktualisieren, 0602 SGOAnsehen,
  0603 SGOBearbeiten, 0604 SGOErstellen, 0605 SGOAblegen, 0606 SGODrucken, 0607
  ProtokolleintragErstellen, 0608 SGOSuchen, 0609–0612 Metadaten*, 0613 SGOLoeschenMarkieren; then
  0614–0628 (Löschmarkierung, Löschstatus, Vertretung, Zuständigkeit, Gesamtprotokoll, ZdA, Systemstatus,
  Konfigurationsparameter), 0629 EmpfangBestaetigen, 0630 ImportBestaetigen, 0631
  PrimaerdokumentExportieren, 0632 SGOZDAAufheben. There are no per-message answers: the DMS answers
  with 0629 (receipt) and 0630 (outcome per item, with return parameters). The scope stays Decision 7's
  (0601–0613 plus the answers); 0614–0628, 0631 and 0632 are declared unsupported and answered with a
  rejection naming them. The schemas exist for 4.0.0; 3.x FVDaten aren't vendored.
- **Library:** the two FVDaten schemas vendored unmodified; `dms_xdomea.fvdaten` reads requests (header
  flags, batch, items with records and files), builds 0629/0630 with codes of allgemeinerueckmeldung 1.1
  and spezifischefehlermeldung06xx (XRepository), and builds requests for tests and the simulator.
  Everything is validated against the schema; a reply item may carry only specific codes (a general one
  goes as free text).
- **Carried out in integration-service:** 0604, 0605, 0601, 0609–0612 — with the Fachverfahren's machine
  client as principal towards folder- and document-service (the cmis-connector pattern), so its rights
  decide and the audit names it.
- **Transport:** `POST /xdomea/fvdaten` (beta, machine clients, XML or ZIP, the answer in the response) and
  exchange folders per connection (`eingang/`, `ausgang/`, `verarbeitet/`, `fehler/`), configured in
  admin-ui. Files through `Ablageort`: below the folder, in the ZIP, or an http(s) URL behind the outbound
  guard. Duplicate messages (`nachrichtenUUID`) and wrong batch lengths are refused with the general
  codes.
- **Deviations:** 0601 never overwrites a version (OG Doc keeps every version), so a file is always a new
  version; a repeated 0604 with the same Fachverfahren id returns the object made before. `FVSessionID`
  is required in 0630, and OG Doc has no session with the Fachverfahren: it carries the request's DMS
  session id or process id.
- **Conformity:** the FVDaten rows in `docs/xdomea-conformity.md` and `GET /xdomea/conformity`.
- **Not done (S37):** 0602, 0603, 0606, 0607, 0608, 0613, the per-message error matrix and the xdomea
  hand-over transport; only the newest version of a document in 0604/0605 is filed.

## Built in P105-S37 — FVDaten II and the xdomea hand-over transport

- **Messages (numbers as verified in S36):** 0602 SGOAnsehen, 0603 SGOBearbeiten, 0606 SGODrucken, 0607
  ProtokolleintragErstellen, 0608 SGOSuchen and 0613 SGOLoeschenMarkieren are carried out, with the
  Fachverfahren's machine client as principal; OG Doc now carries out 0601–0613.
  - **Ansehen/Bearbeiten/Drucken:** the answer carries the direct link (ADR 0109) and the version;
    editing needs the client's write right. OG Doc doesn't open anything on a client screen and doesn't
    print on a server printer: printing happens from the link, and the printer named is reported back
    as not used. These answers count as successful (the object is available); the conformity page says
    so.
  - **Protokolleintrag:** an audit event on the object (editor, date, time, note), attributed to the client.
  - **Suchen:** search-service as the client — permission-filtered, title, metadata and full text, at most
    100 hits, one return parameter per hit with title and link.
  - **LoeschenMarkieren:** the object goes to OG Doc's trash — restorable, purged by the normal deletion
    path, under the four-eyes principle when `document.delete`/`folder.delete` require approval; answered
    with the standard's `ZumLoeschenMarkiert` parameter. Nothing is deleted at once, as Decision 7 asks.
- **Error answers:** `dms_xdomea.fvdaten.ERROR_MATRIX` names every specific code OG Doc sends and when; the
  conformity page publishes it („FVDaten-Rückmeldungen“), a test keeps both in step.
- **xdomea hand-over transport (Decision 6, deviation):** Decision 6 named FVDaten
  SGOErstellen/DokumentAktualisieren for it. Verified in S36, those messages ask the DMS to act (0604:
  „zur Erstellung im DMS“); the group has no message from the DMS to a Fachverfahren. The transport
  therefore hands over as an xdomea 4.0.0 Abgabe (`Abgabe.Abgabe.0401`), the standard's hand-over message
  that archival-service already builds: `<transfer id>.zip` with `abgabe.xml` and `dokumente/` in the
  target's exchange folder, validated against the schema.
- **Not done:** 0614–0628, 0631, 0632 (outside this ADR), versions older than the newest in 0604/0605,
  folders and cases as SGOSuchen hits (search-service indexes documents), acknowledgements to xdomea
  hand-overs (0402 back from the Fachverfahren).

## Built in P105-S38 — connector templates and the simulated Fachverfahren

- **Templates** in `connectors/templates/`, each with a German README, using no OG Doc code (standard
  library plus `httpx` or `cmislib`), so a vendor can copy them:
  1. `01-fachverfahren-client`: sign-in by client credentials (gateway login), the Akte found by the
     Fachverfahren's reference through OData or created, a document filed and versioned, a webhook
     subscription for the Akte; `webhook_receiver.py` checks Standard Webhooks signatures (rotation,
     replay window) and deduplicates on `webhook-id`.
  2. `02-cmis-client`: cmislib — open and list an Akte, create, check out and check in, CMIS QL.
  3. `03-odata`: curl examples and a CSV export following `@odata.nextLink`.
  4. `04-fvdaten-sender`: SGOErstellen/SGOAblegen built with `xml.etree`, sent through the exchange
     folder or over HTTP, the 0630 read back.
- **Simulated Fachverfahren** (`infra/fachverfahren-sim/`, compose profile `fachverfahren-sim`): receives
  webhooks and HTTP hand-overs, checks their signatures, acknowledges hand-overs (`FV-SIM-<n>`), shows
  what arrived at `/eingang`, and carries the templates with the FVDaten exchange folder mounted.
- **Tests:** `connectors/templates/tests` (offline: the signature check against the Standard Webhooks
  reference vector and OG Doc's signer, the FVDaten messages against the xdomea schema and OG Doc's reader,
  OData paging, the simulator) and `scripts/connector-templates-check.py`, which runs all four templates,
  webhooks, the exchange folder and a hand-over against the running stack.
- **Found by the tests:** the CSV export passed empty query parameters with the next link, which made
  httpx drop its query string and loop on the first page.

## Built in P105-S39 — rehearsal and close of candidate 6

- **Rehearsal** (`scripts/fachverfahren-rehearsal.py`): one building-permit case for a simulated
  „Bauamt-Software" through every channel, 19 checks, all passed:
  - setup as an operator would do it: connection, a role on the Fachverfahren's area only, a webhook
    subscription to the simulator, an FVDaten exchange folder, an HTTP hand-over target restricted to the
    area;
  - the Akte created with SGOErstellen through the exchange folder (the 0630 read back from `ausgang/`);
  - the application found by the Fachverfahren's reference, filed and versioned over REST with the
    template's client; the webhooks arrive at the simulator with valid signatures;
  - FVDaten over HTTP: 0609 metadata, 0607 protocol entry, 0608 search, 0602 direct link;
  - a person hands the Akte over; the simulator acknowledges, the hand-over history shows it;
  - OData lists the Akte's documents;
  - boundaries: a folder outside the area is `404` over OData and rejected over FVDaten; the
    audit trail names the connection's service account; the integration sensors show no failure.
  - Everything it set up is removed again.
- **Operator guide** `docs/operations/fachverfahren.md` (channels, what the operator provides, set-up,
  checks, alert rules, troubleshooting, test environment); linked from the templates and the service doc.
- **Admin skill:** recipe 23 „Fachverfahren anbinden" (set-up and diagnosis with the CLI), scenario T21.
- **Found by the rehearsal, not fixed:** plain-text documents are not full-text searchable. search-service
  indexes the OCR and substitute text of a document, which exists for scans, office formats and
  e-invoices but not for `text/plain`; a 0608 or REST search finds such a document by its title only.
  Recorded for a later session.
- **Full regression:** 34 services, 3,904 tests green, ruff green, API contract (50 operations) unchanged; dms-xdomea 46, dms-odata 25, dms-common 51, CLI 431, connector templates 4; the debris cleanup removed the usual test leftovers.
- **Candidate 6 is closed:** the CMIS 1.1 Browser Binding, machine clients, the published API contract,
  webhooks, OData, „An Fachverfahren übergeben", xdomea FVDaten 0601–0613 and the connector templates.
