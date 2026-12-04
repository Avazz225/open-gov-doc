# 0288 — Multi-tenancy: tenant installations on a shared platform — scoping

**Status:** accepted and built (P105-S40 scoping, P105-S41 to P105-S52 build; candidate 5 closed in P105-S52)

## Context

This is Phase 105, candidate 5. In P105-S26 it was set aside for candidate 6, and now it is taken up.
P103-S5's tender research:
- **State:** 3 of 4 detailed system tenders ask for multi-tenancy. NRW writes it into the
  Leistungsbeschreibung: „BSI-konforme Mandantentrennung" for at least 25 tenants and at least 25,000
  users per system. The multi-Land BAföG E-Akte needs rights across Länder and a delegated central
  administration.
- **Shared frameworks:** one framework covers all 79 chambers of a kind, a municipal joint procurement
  covers its members, and a framework is already rolled out at 25 members of a municipal IT association.
  Each wants one supplier serving many organisations.
- **Single municipalities:** not needed.
- The research calls it a **blocker** for state and framework tenders. Konzept §3a declined
  multi-tenancy by design: one installation per customer, plus fleet management.
- OK-EVA's glossary defines Mandantenfähigkeit as serving several organisations with separate data,
  configuration and administration.

**User decisions this session:**
1. **Model: hybrid, one installation per tenant on a shared platform.** §3a stays: a tenant is a complete
   OG Doc installation with its own services and data. What changes is that many tenant installations
   can run on one platform, provisioned and administered centrally. A single standalone installation
   stays the default.
2. **Every infrastructure component is shareable or dedicated, as the customer chooses:**
   - Keycloak;
   - PostgreSQL (and with it full-text search, which lives in Postgres);
   - the S3 object store;
   - NATS.

   „Shared" means one component for the platform with per-tenant separation inside it. „Dedicated"
   means one per tenant installation, as today.
3. **Identity:** with a shared Keycloak, one realm with the tenant as a token claim. Each installation
   admits only tokens of its own tenant, plus guests of other tenants on explicit shares. With a
   Keycloak per installation, the realm per installation stays as today.
4. **Across tenants, all four:**
   - a central operator administration with delegated tenant administrators;
   - people in several tenants;
   - shares across tenants;
   - new tenants from a configuration template.

The question „tenant column plus row-level security" was asked for the in-installation model. With the
hybrid model it doesn't apply: separation is by installation, and inside shared components by database,
realm claim, bucket and account.

## What exists

- **Konzept §3a:** isolated installations, each with its own database (or set of schemas), event bus,
  registry and storage targets. An optional fleet/licence layer has no access to document content.
  Configuration export and import (7.3) is the way to clone an installation's configuration.
- **fleet-management-service** (ADR 0037, 0038, 0212, 0234, 0242):
  - managed installations reached only through their gateway with an agent key;
  - health and licence overview, licence assignment;
  - „provision": a 7.3 configuration document pushed into an existing installation;
  - groups, versioned update plans and waves;
  - per-operator bearer tokens and four-eyes on rollout steps;
  - an admin-ui fleet view.
  - Principle from ADR 0038: it doesn't remote-control installations. Actions outside it are gates that
    an operator confirms.
  - Nothing creates the infrastructure of a new installation.
- **federation-hub-service** (7.4, ADR 0028, 0039, 0085): document hand-overs and federated workflow
  steps between installations, encrypted end-to-end, audited on both sides.
- **admin-ui** keeps sessions for several installations at once (ADR 0008); user-ui knows one.
- **Helm chart** (`infra/k8s/dms`, ADR 0099–0103):
  - Postgres, Keycloak and MinIO each have `enabled` or `external` (host, realm, endpoint and bucket,
    `existingSecret`);
  - NATS and Redis are bundled only, and NATS runs without authentication;
  - per-service database roles are named `svc_<schema>`. These names are cluster-wide, so they would
    collide between two tenants on one Postgres;
  - the storage targets' S3 credentials are plaintext defaults, not yet wired to a secret (open since
    P26-S3);
  - NetworkPolicies are optional.
- **Keycloak:** one realm `dms`. auth-service manages it through the admin API:
  - users, password reset, sessions;
  - realm roles (role management, AD group → role mapping);
  - LDAP federation, the SAML IdP, Kerberos;
  - Fachverfahren clients `fv-…`.

  All of this is realm-wide. On a shared realm, one tenant's administrators would see and change
  another's users, roles and clients.
- **Rights:** the domain admin roles (4.6) are installation-wide. Inside a tenant installation they
  already are the delegated tenant administration.
- **Footprint, measured on the dev stack:** about 55 containers and 7.5 GiB RAM at idle, of which
  Keycloak is about 1 GiB. 25 dedicated installations would need about 150 GiB.
  - Sharing Keycloak, Postgres, MinIO and NATS, and running platform services (fleet-management,
    federation-hub, observability) once, lowers this. S52 measures it.
- **Kubernetes:** the chart has never run on a real cluster. That is candidate 7.

## Decision

### 1. A tenant is an installation; the platform is new

- A **platform** is a set of tenant installations with its shared components, its platform services and
  a tenant registry.
- A **tenant installation** is an unchanged OG Doc installation: own services, own databases or
  schemas, own registry, own audit trail.
- **Konzept §3a is amended, not reversed:** isolation stays at the installation boundary, and shared
  infrastructure separates per tenant inside itself.
- **Platform services run once per platform:** fleet-management, federation-hub, the observability
  stack, and Keycloak, Postgres, S3 and NATS when shared.

### 2. Shared or dedicated per component

The platform's configuration says, per component, shared or dedicated. Each tenant can override this:
dedicated is always allowed, for example for a tenant with stricter protection needs.

| Component | Shared: separation inside | Dedicated |
|---|---|---|
| PostgreSQL | a database per tenant; roles prefixed per tenant (`<tenant>_svc_<schema>`), `CONNECT` only to their own database; `pg_hba` per database; connection budget per tenant | as today |
| S3 object store | a bucket per tenant (and per storage target); access key and policy per tenant; storage targets from a secret | as today |
| NATS | an account per tenant; JetStream streams per account; services authenticate with credentials | as today, now optionally with credentials |
| Keycloak | one realm; a group `/mandanten/<tenant>` and claim `og_tenant`; realm roles and clients prefixed per tenant; auth-service limited to its tenant | as today (realm per installation) |
| Redis | always per installation (transient rate-limit store, about 64 MiB) | — |

### 3. Identity on a shared Keycloak

- **Gateway:** only admits tokens whose `og_tenant` contains its tenant. Tokens of other tenants are
  admitted only for principals holding a cross-tenant share (Decision 5). Machine clients carry their
  tenant like people.
- **auth-service:** works only inside its tenant:
  - user lists, creation, deletion, password reset and sessions are limited to members of
    `/mandanten/<tenant>`;
  - realm roles and AD/SAML mappings use the tenant prefix;
  - `fv-…` clients get a tenant prefix;
  - a tenant's AD/LDAP federation and SAML IdP tag their users with the tenant.
- **Platform operators** create tenants and their first administrators. They are not users of any
  tenant.
- With a **dedicated Keycloak,** nothing changes. People in several tenants then come through identity
  brokering (Decision 5).

### 4. Central and delegated administration; templates

- fleet-management gets **tenants**: id, name, status (active, suspended, deleted), the choice per
  component, quotas (users, storage), and the managed installation behind them.
- **„Mandant anlegen"** produces a **tenant bundle** and doesn't remote-control the cluster (ADR 0038):
  - a Helm values file for the tenant's release;
  - the list of secrets to create;
  - a bootstrap for the shared components: database and roles, bucket and policy, NATS account,
    Keycloak group, prefixes and first administrator.

  The operator applies it (helm or GitOps). The installation registers with fleet-management, which
  then applies the chosen **configuration template** through the existing „provision" path: object
  types, Aktenplan, roles, retention.
- **Suspend:** maintenance mode on the tenant installation (4.8) and its sign-in blocked; **resume**
  lifts both. Deleting a tenant needs four-eyes. It produces a removal bundle and keeps the existing
  data-retention rules: no silent data loss.
- **Delegated tenant administrators** are the existing domain admin roles inside the tenant
  installation. The platform operator holds none of them by default and has no access to content
  (§3a).
- **admin-ui:** a platform view with tenants, status, quotas, the creation wizard (bundle download),
  suspend and resume.

### 5. People in several tenants; shares across tenants

- **People in several tenants:**
  - on a shared Keycloak, a person belongs to several tenant groups. The UIs show a tenant switcher
    fed by the platform's tenant list for that person. Each tenant installation has its own principal
    for that person, with its own rights;
  - with dedicated Keycloaks, a tenant's realm brokers to another tenant's realm.
- **Shares across tenants:** a tenant shares a folder or case with people or groups of another tenant.
  The guests act inside the sharing installation as **guest principals:**
  - only on the shared objects;
  - with a role of at most „Bearbeiten";
  - never with admin roles;
  - visibly marked as guests.

  The sharing installation audits the share and every access. The guest's home installation receives
  a notice („geteilt aus Mandant X") and audits the share's receipt and end. Revoking a share ends the
  access immediately.
  - With dedicated Keycloaks, guests come through brokering.
  - Document hand-overs between tenants stay with the federation hub (7.4).

### 6. Evidence of separation

- A **tenant separation concept** (`docs/security/mandantentrennung.md`) states per component how
  tenants are separated, mapped to the BSI IT-Grundschutz requirements a buyer asks about. It doesn't
  claim a certification.
- An **isolation test suite** on a test platform proves that tenant A reaches none of B's data through
  any channel: REST, CMIS, OData, WebDAV, search, events, storage, webhooks, the federation hub, and
  admin endpoints. It runs with shared and with dedicated components.
- The Helm chart's **NetworkPolicies per tenant release** allow only the tenant's own pods and the
  shared components on their ports.

### 7. Test environment

- A **test platform in Compose:** the dev stack as tenant „A" plus a second tenant installation as its
  own Compose project, sharing Postgres, Keycloak, MinIO and NATS. A third tenant with dedicated
  components arrives in S52.
- Helm is checked with `helm template` and the chart tests. A real Kubernetes run stays with candidate
  7.

## Plan

| Session | Content |
|---|---|
| P105-S41 | Shared Postgres: database per tenant and role prefix in services, init scripts, Compose and Helm; bootstrap for a shared cluster; second tenant installation as a Compose project on the shared Postgres |
| P105-S42 | Shared S3 and NATS: bucket and credentials per tenant, storage targets from a secret; NATS credentials in the event-bus client, accounts per tenant, Helm `enabled`/`external` for NATS |
| P105-S43 | Shared Keycloak I: claim `og_tenant`, gateway admission, auth-service limited to its tenant (users, sessions, realm roles, clients), prefixes |
| P105-S44 | Shared Keycloak II: AD/LDAP federation and SAML IdP per tenant, Kerberos limits; mode „Keycloak per installation" checked unchanged |
| P105-S45 | Tenants in fleet-management: registry, choice per component, quotas, tenant bundle, template application, suspend/resume, deletion with four-eyes; CLI `dms platform` |
| P105-S46 | admin-ui platform view: tenants, creation wizard, status, quotas, suspend/resume |
| P105-S47 | People in several tenants: tenant list, switcher in user-ui and admin-ui; brokering for dedicated Keycloaks |
| P105-S48 | Shares across tenants I: guest principals, shares of folders and cases, gateway admission, audit on both sides, revocation |
| P105-S49 | Shares across tenants II: share dialog with tenant choice, „Geteilt aus Mandant X" in user-ui, notices to and audit in the home tenant (relayed by the platform), shares with groups |
| P105-S50 | Shares across tenants III: guest sign-in through SSO; identity brokering for tenants with a dedicated Keycloak (people in several tenants, guests) |
| P105-S51 | Separation evidence: `docs/security/mandantentrennung.md`, isolation test suite over every channel, NetworkPolicies per tenant release, chart tests |
| P105-S52 | Rehearsal and close: test platform with three tenants (two shared, one dedicated), a tenant from a template, a person in two tenants, a share, suspension; footprint measured; operator guide, skill recipe, full regression |

## Consequences

- OG Doc can answer „Mandantenfähigkeit" for state and framework tenders with a platform of tenant
  installations. Separation is strong by construction, because tenants share no OG Doc service and no
  table. Where infrastructure is shared, separation rests on that component's own mechanisms.
- **Cost per tenant stays higher** than a single installation with a tenant column. S51 measures it.
  A tender that literally demands one application instance for all tenants needs an explanation in the
  bid.
- **Rolling updates across many tenants** use the existing fleet orchestration (waves).
- **The same principal is a different principal in each tenant.** Rights never carry over between
  tenants, except through explicit shares.
- **Not in scope:**
  - several tenants inside one installation (tenant column, row-level security);
  - a real Kubernetes run and geo-redundancy (candidate 7);
  - billing;
  - a platform self-service portal for tenants.

## Built in P105-S41 — shared Postgres

- **`infra/postgres-init/002-service-roles.sh`** (rewritten, chart copy in sync): a loop over the 30
  schemas instead of hand-written statements, idempotent (`\gexec` with `format(%I, %L)`).
  - Role prefix `POSTGRES_ROLE_PREFIX`.
  - `PUBLIC` loses `CONNECT` on the database.
  - Standalone switches for a shared cluster: `POSTGRES_CREATE_DATABASE`, `POSTGRES_TENANT_ROLES`
    (`<prefix>owner` owns the database, `<prefix>keycloak` owns schema `keycloak`) and
    `POSTGRES_SECURE_OTHER_DATABASES`.
  - It still works as an init script, executed or sourced.
- **`scripts/platform/tenant-postgres.sh`:** bootstraps a tenant on the shared cluster from its env
  file, with the platform's admin login from the environment only. `--drop` asks for the database name
  and matches roles by exact prefix.
- **Compose:**
  - DSNs with `${POSTGRES_ROLE_PREFIX}` and `${POSTGRES_HOST}`;
  - `required: ${POSTGRES_BUNDLED}` on every dependency on Postgres, and
    `${FEDERATION_HUB_BUNDLED}` on workflow-service's dependency on the hub;
  - Keycloak's own database login (`KC_DB_USERNAME`/`KC_DB_PASSWORD`);
  - Postgres joins the network `dms-platform` as `platform-postgres`.

  The rendered configuration of the standalone stack is unchanged apart from that network.
- **Tenant project:**
  - `infra/platform/docker-compose.tenant.yml`: no own Postgres; platform services under a profile;
    only the services with a database role and Keycloak join `dms-platform`;
  - `infra/platform/tenants/t2.env`: dev tenant with its own passwords and ports +10000;
  - `scripts/platform/tenant-up.sh`: starts it without fleet-management, the federation hub,
    observability and UIs;
  - `infra/platform/README.md`.
- **Helm:**
  - `postgresql.rolePrefix` (checked: a-z, 0-9, _);
  - `postgresql.external.serviceRoles`: per-service roles and secrets also with an external Postgres;
  - `postgresql.external.keycloakUsername` and `keycloakExistingSecret`.
  - The default render is unchanged apart from the empty `POSTGRES_ROLE_PREFIX` of the bundled Postgres.
- **Found and fixed live:** the platform's existing database `dms` predates the change, so `PUBLIC`
  still had `CONNECT` there. The new tenant's roles could connect to it, though not read its schemas.
  `POSTGRES_SECURE_OTHER_DATABASES` grants `CONNECT` explicitly to every role that already holds a right
  on such a database (the platform's service roles on `dms` and `dms_test`), then revokes it from
  `PUBLIC`.
- **Found, scheduled for S42:** about a dozen consumers look up their NATS stream once at startup, and
  without it they don't consume until restarted („Wird bis zum nächsten Neustart nicht konsumiert").
  On a fresh event bus, which every new tenant has, the first start therefore loses events: permission-
  service didn't learn of a new folder until it was restarted.
- **Residual, documented:** database and role names are visible cluster-wide in the catalog; data is
  not.
- **Not done:** per-tenant backup and restore on a shared cluster (`scripts/backup.sh` covers a dedicated
  Postgres), and moving a tenant between clusters.

## Built in P105-S42 — shared NATS and S3, streams that appear later

- **Consumers wait for their stream** (dms-eventbus-client 1.1.0):
  - `subscribe()` no longer gives up when no stream covers the subject. It keeps looking in the
    background (2 s, doubling up to 60 s) and then subscribes from the stream's start, because the
    stream is newer than the service and nothing may be skipped;
  - `DMS_EVENTBUS_WAIT_FOR_STREAM=false` or `wait_for_stream=False` restores the error;
  - `close()` stops waiting.

  This fixes the loss S41 found: on a fresh event bus, which every new tenant has, permission-service
  learnt of no folder until restarted. Now it found its streams after 6 s and 30 s.
- **NATS** (`infra/nats/`):
  - `standalone.conf` is the former command line;
  - `platform.conf` has an account per tenant (`T_<ID>`, from the volume `nats-accounts`, reloaded
    with SIGHUP) and account `DMS` for the platform's own installation;
  - no anonymous access at all. A first version kept the platform installation anonymous
    (`no_auth_user`), so a tenant reaching the server without credentials would have landed in `DMS`.
    Now `DMS` has a user whose bcrypt hash is in `platform-user.conf`, and the server doesn't start
    without it;
  - `scripts/platform/tenant-nats.py`: `init` moves the JetStream data from the global account to
    `DMS` and sets `NATS_CONFIG` and `NATS_URL` in `infra/.env`. `add` and `remove` manage a tenant's
    account (bcrypt) and check the reload in the server log;
  - Compose: `${NATS_URL}` for every service, `required: ${NATS_BUNDLED}`;
  - `scripts/run-tests.sh` takes the user from `infra/.env` for `TEST_NATS_URL` and `DMS_NATS_URL`.
- **S3:** `scripts/platform/tenant-s3.sh` creates a bucket per tenant (with object lock) and an S3 user
  whose policy covers only that bucket; `--drop` asks for the bucket name. storage-service gets them
  through `STORAGE_SERVICE_TARGETS` in the tenant's env file.
- **Tenant project redesigned:** in S41 every tenant service with a database role joined the shared
  network. Two tenants' services would have shared names (`registry-service`) there and could reach
  each other, and two IPs per container made permission-service register an address the gateway
  couldn't reach. Now:
  - the tenant's `postgres`, `nats` and `minio` are socat relays to the platform's components, and
    only these join `dms-platform`;
  - the services connect as in a standalone installation.

  This is the shape of an ExternalName service on Kubernetes.
- **dms-registry-client 1.1.0:** `{ip}` in `DMS_SELF_ADDRESS` is the address on the route to the
  registry, not whichever IP the hostname resolves to.
- **Helm:**
  - `nats.enabled`/`nats.external.existingSecret`: a secret with key `url` carrying the account's
    credentials. NATS was bundled-only by ADR 0099;
  - `storageService.targetsExistingSecret`. `DMS_TARGETS` now always comes from a secret (generated
    from `storageService.targets` by default), which closes P26-S3's open point of credentials in the
    pod spec.
- **Not done:** the platform NATS on Kubernetes stays its operator's configuration (the same
  `accounts` block). JetStream limits per account (storage, streams) aren't set yet; they belong with
  quotas in S45.

## Built in P105-S43 — shared Keycloak I

- **Decision refined: roles are client roles.** Decision 2 planned realm roles with a tenant prefix.
  A tenant's roles are now client roles of its own client (`t2-dms-api`) instead: they are separate per
  tenant by nature, keep their names (`dms-admin`), and creating them needs only client management.
  Prefixed realm roles would have needed `manage-realm`, which is realm-wide.
- **A realm for the platform's tenants** (`mandanten` in development). The platform installation keeps
  its realm `dms`: it checks no tenant, so a tenant's person in its realm could sign in there.
- **dms-auth-client:**
  - `TokenValidator(tenant=…)` and `keycloak_validators(…, tenant=…)` accept only tokens whose
    `og_tenant` contains the tenant;
  - `token_roles(claims, tenant_client)` reads realm roles or the tenant client's roles.
- **Gateway:** `DMS_KEYCLOAK_TENANT` → tenant check and `X-DMS-Roles` from the tenant's client. Local
  tokens are unchanged.
- **auth-service:**
  - `tenancy.TenantKeycloakAdmin` in front of python-keycloak: people, roles, clients and sessions of
    the tenant only (details in the service doc);
  - sign-in with the tenant check, refused with Keycloak's own wording;
  - `/me` roles from the tenant client;
  - Fachverfahren clients `fv-<tenant>-…` with a fixed `og_tenant`;
  - its own service account `<tenant>-auth-admin` (user and client management, events) instead of
    the master admin;
  - at startup only its own client (`ensure_tenant_client`).
- **Platform:**
  - `scripts/platform/tenant-keycloak.py add|remove`, with the master admin and auth-service's
    bootstrap functions: realm, admin-only attribute `og_tenant`, the tenant's client with the user
    attribute mapper, the service account. `remove` deletes its clients and its people, except those
    still in another tenant;
  - Keycloak on `dms-platform` (`platform-keycloak`), and a `keycloak` relay in the tenant project;
  - Compose `KEYCLOAK_REALM`, `KEYCLOAK_CLIENT_ID`, `KEYCLOAK_TENANT`, `KEYCLOAK_ADMIN_CLIENT_*`.
- **Helm:** `keycloak.clientId`, `keycloak.clientSecretExistingSecret`, `keycloak.tenant`,
  `keycloak.tenantAdminExistingSecret`. `keycloak.external.realm` is now actually used. A tenant with
  the bundled Keycloak, a tenant without the admin secret or an invalid tenant id fails rendering.
- **Found and fixed:**
  - `tenant-up.sh` read the platform's `infra/.env` before the tenant's file, and with it the
    platform's passwords (Keycloak master, MinIO root, Postgres superuser). The tenant's file is now
    self-contained, and `KEYCLOAK_ADMIN*` use `-` instead of `:-`, so an empty value stays empty;
  - a first version of the facade gave every client it created a fixed `og_tenant` claim, including
    the tenant's own API client, which would have made every person of the realm a tenant member. Now
    only Fachverfahren clients get it;
  - the refusal for another tenant's person read differently from a wrong password, which revealed
    that the account exists.
- **Residual, documented:** within one realm the separation is auth-service's, because the tenant's
  service account could reach the realm's other users and clients through Keycloak's API. A dedicated
  Keycloak separates at Keycloak level (Decision 2).
- **Left for S44 and S47:** LDAP, SAML and Kerberos per tenant, the `groups` claim; joining an
  existing person to a second tenant (until then `409` on a taken username).

## Built in P105-S44 — shared Keycloak II

**User decisions this session:**
- **The platform applies a tenant's AD/LDAP and SAML.** Keycloak needs realm-wide rights for both
  (`manage-realm` for directory components, `manage-identity-providers` for identity providers). The
  tenant keeps none: its admins configure as before, and the platform applies it with the master admin
  (now `tenant-keycloak.py apply`, from S45 fleet-management).
- **Kerberos can be switched on platform-wide.** It is the realm's browser flow, so it is switched for
  every tenant of the realm. Each tenant's directory carries its own keytab.

**Built:**
- **auth-service:**
  - on a shared realm, the directory and SAML providers are stored and checked but not applied
    (`status: "pending_platform"`, `platform_state`/`platform_error`/`platform_applied_at`);
  - deleting a provider switches it off and marks it `delete`;
  - the connection test and „sync now" answer `409`;
  - `GET /platform/identity` and `POST /platform/identity/result`, with the platform key, only on a
    tenant installation, public at the gateway;
  - the login page offers only applied providers; the IdP hint becomes `<tenant>-<alias>`.
- **Names in the realm:**
  - component `og-doc-directory-<tenant>` with a hard-coded attribute mapper `og_tenant`;
  - group mapper path `/<tenant>`;
  - identity providers `<tenant>-<alias>` with `hardcoded-attribute-idp-mapper` `og_tenant` (IMPORT,
    so a person's other tenants stay);
  - SP entity id `…/realms/<realm>/tenants/<tenant>`.
- **Groups:** the tenant client's `groups` mapper switches to full paths. `/me` keeps only the tenant's
  groups, by their own name, and the facade lists, reads and resolves only groups below `/<tenant>`
  (created when missing).
- **Platform:** `tenant-keycloak.py apply [--all]` (fetch, apply, sync, report), `kerberos on|off`,
  and `remove` now also deletes the directory component, identity providers and groups.
- **Helm:** `DMS_FLEET_AGENT_API_KEY` for a tenant's auth-service from `tenantAdminExistingSecret`, key
  `platform-key`.
- **admin-ui:** the directory and SAML pages say the setting waits for the platform and show the
  state per item: waiting, applied, being removed, or refused with the platform's error.
- **Mode „Keycloak per installation":** checked unchanged. The auth-service suite runs in standalone
  mode (236 green), and every new path depends on `DMS_KEYCLOAK_TENANT`.
- **Limit, documented:** usernames are realm-wide, so two tenants' directories must not bring the
  same username.

## Built in P105-S45 — tenants in fleet-management

- **`libs/dms-tenant-identity`** (new): the Keycloak building blocks moved out of auth-service, so
  fleet-management applies exactly what auth-service and the platform script apply:
  - `directory`, `saml` and `flows`;
  - `naming`, the tenant names and mappers;
  - `tenant`: client and service account, `apply_identity`, `set_clients_enabled`, `tenant_people`,
    `remove_tenant`.

  auth-service imports them back under the old names, so its tests and four-eyes paths are unchanged.
- **fleet-management 1.1.0:**
  - table `tenant`: components, quotas, template, state, managed installation;
  - `POST /tenants`: the shared Keycloak's client and service account, plus the bundle shown once.
    The bundle holds a Compose env file, Helm values and Kubernetes secrets with generated passwords,
    and the steps for database, NATS account and bucket. No passwords are kept, only the platform
    key as the installation's agent key;
  - `GET /tenants[/{id}]` with the number of people against the quota;
  - `suspend`/`resume` switch the tenant's clients in the shared realm;
  - `identity/apply` replaces `tenant-keycloak.py apply`; `template/apply` goes through provisioning;
  - `deletion`, `approve` (second operator) and `cancel`.
- **CLI:** `dms platform tenant list|show|create|suspend|resume|identity-apply|template-apply|delete|
  delete-approve|delete-cancel`, against fleet-management with an operator token. `create` writes the
  bundle files with mode 0600.
- **Compose:** fleet-management gets the platform Keycloak and `host.docker.internal` for tenant
  gateways.
- **Decisions in this session, within the ADR:**
  - suspension switches the tenant's Keycloak clients off. Maintenance mode on its installation stays
    an operator gate (ADR 0038), and with a dedicated Keycloak only the state changes;
  - fleet-management sets up the shared Keycloak itself, because it is the platform's own component.
    Database, NATS and bucket stay operator steps, because fleet holds no credentials for them;
  - the Compose bundle exists only with four shared components (development platform). Helm covers
    mixed choices.
- **Not done:**
  - quotas are recorded and the number of people is compared, but nothing is enforced;
  - storage use isn't measured;
  - the bundle can't be fetched again (rotating a tenant's passwords would be a later step).

## Built in P105-S46 — the platform view in admin-ui

- **„Mandanten der Plattform"** on „Flottenverwaltung" (after the operator token):
  - cards with state, components, people against the quota, template and identity state, and the
    actions that fit the state;
  - a creation form in four groups;
  - the bundle panel with three downloads created in the browser, the commands and their explanation;
  - deletion with four-eyes: the requester's „freigeben" is greyed out with the reason; after the
    approval, what was removed and what remains to run.
- **fleet-management:** the bundle's steps are commands only. The clients explain them in their own
  language; before, English prose and comments appeared in the German UI. The template step only
  appears with a template.
- **Checked in the browser** at 1400 and 390 px, without horizontal scrolling: list, form, bundle
  panel, three real downloads (env file with the tenant, Helm values, Kubernetes `List`), approval
  greyed out for the requester, approval by a second operator on the phone width, removal panel.

## Built in P105-S47 — people in several tenants

- **Plan adjusted:** identity brokering for tenants with a dedicated Keycloak is done once, in S49,
  together with shares across tenants. Brokering there needs the same rule about who gets in from
  outside. S47 covers people in several tenants of the shared realm.
- **Admitting:** `POST /users/join` (auth-service, tenant mode).
  - Username and email must both match an account of the realm. Otherwise, and when the person is
    already here, the answer is `404` without saying which.
  - The person keeps their password; the tenant is added to `og_tenant`. The tenant's existing rules
    apply: a password reset by one tenant is refused for a shared person, and removal takes away only
    this tenant.
  - The `409` on a taken username now points to admitting.
- **The tenant list:**
  - `GET /me/tenants` names the tenants of the person's token, with display name and UI addresses
    from each tenant's root group. They are read past the tenant's own view, as the platform's public
    facts about a tenant;
  - fleet-management (`POST /tenants` with `user_ui_url`/`admin_ui_url`, derived on the development
    platform) and `tenant-keycloak.py add` write them (`dms_tenant_identity.tenant.set_directory_entry`).
- **UIs:**
  - `TenantSwitcher` in the account menu of user-ui and admin-ui: „Mandant: …" and „Zu … wechseln";
  - `TenantJoinForm` in admin-ui's user management (only with `GET /tenant-mode`).
- **CLI:** `dms user join`, `dms user tenants`; `dms platform tenant create --user-ui-url
  --admin-ui-url`.
- **Development:** `tenant-up.sh --with-ui` also builds and starts the tenant's user-ui and admin-ui
  with its addresses.


## Built in P105-S48 — shares across tenants I

- **Scope of S48:** shares with *people* of another tenant of the shared realm, at the API and the
  CLI. Moved to S49: the share dialog, „Geteilt aus Mandant X", the home tenant's notice and its audit
  of receipt and end, shares with groups, and guests from tenants with a dedicated Keycloak (brokering).
  Sign-in of guests through SSO also comes in S49; S48 covers the password login.
- **Guest principals (permission-service):** table `guest_principal`.
  - Like machine principals, guests are outside „everyone".
  - Role assignments only „Lesen" or „Bearbeiten", only on `folder`/`case` resources, never at the
    root; no group membership (`409` each).
  - `GET`/`PUT`/`DELETE /guest-principals/{id}` for auth-service or user management; events
    `permission.guest_principal.set|removed`.
- **Shares (auth-service):** `POST /shares` (`admin.user_management`, tenant mode).
  - The person is identified like for admitting: username and email, otherwise `404`. A person of
    this tenant gets `409`.
  - The share marks the guest and assigns the role on the object; with four-eyes on role assignments
    it is recorded as `pending_approval`.
  - Table `tenant_share` is the record; `GET /shares`; `DELETE /shares/{id}`; events
    `auth.share.created|revoked`.
- **Admission:** Keycloak signs the guest in (one realm), and the tenant check refuses the token.
  - With an active share, auth-service issues a token of its own: local issuer, role `og-guest` only,
    claims `og_guest` and `og_home_tenant`, no `og_tenant`.
  - The gateway passes local tokens with their roles, so it needed no change: every service sees
    `X-DMS-Roles: og-guest` and the guest's own `sub` as principal.
  - Refreshing needs an active share and an enabled account.
- **Audit in the sharing installation:**
  - the share, its revocation and the guest mark are events;
  - document-service traces every view and download by `og-guest`, whatever the trace configuration
    says;
  - writes carry the guest as actor, like any person's.
- **Revocation:** the role assignment goes, so access ends at once, even with a token still valid.
  - The guest mark stays. The live check found that removing it after the last share put the person
    back into „everyone", and their still-valid guest token then carried everyone's rights.
  - The mark goes only when the person is admitted to the tenant as a member (`POST /users/join`).
- **Found along the way:** document-service answered a folder that folder-service refuses with `500`;
  it now answers `403`.
- **CLI:** `dms share create|list|revoke`.

## Built in P105-S49 — shares across tenants II

- **Plan split (user decision on 2026-12-04):** guest sign-in through SSO and identity brokering for
  tenants with a dedicated Keycloak move to a new S50. Separation evidence becomes S51, rehearsal and
  close S52.
- **Who shares (user decision):** whoever has full access to the object. The new permission
  `folder.share` is in the seeded role „Vollzugriff" (running installations get it once through a
  seed step that now names its role); user management may share everywhere; „everyone" doesn't get it;
  a guest never shares on. `GET /shares?resource_id=` lists one object's shares for whoever may share
  it.
- **Share dialog in user-ui:**
  - opened from the folder menu and the case header, on a tenant installation only;
  - tenant choice (`GET /share-tenants`: the realm's other top-level groups, named by their directory
    entry), person (username and email) or group, „Lesen"/„Bearbeiten";
  - the object's current shares, with revoking.
- **Group shares:** a share with `/<tenant>/<group>` puts the right on a guest group in
  permission-service (`source="guest"`, the home path as `external_id`; no manual members; guest rules
  for its assignments).
  - At each guest login and refresh auth-service reads the person's home groups from the realm, marks
    them as a guest and sets their guest groups.
  - Leaving the group at home ends access at the next refresh.
  - The guest group goes with its last share.
- **Guests in user-ui:**
  - they start on „Für Sie freigegeben" (`GET /me/guest-shares`), with a note „Sie sind Gast aus
    <Mandant> …" (`/me` → `guest_home_tenants`);
  - the icon rail shows only that list and the document view; the root folder isn't loaded.
- **The home tenant's notice, relayed by the platform (user decision):** tenants never call each other.
  - The sharing tenant keeps each share's notice pending (`notice_created_at`, `notice_revoked_at`).
  - fleet-management collects them (`GET /platform/share-notices`), delivers them per home tenant
    (`POST /platform/share-notices/inbox`) and confirms (`…/ack`). It runs every
    `share_relay_interval_seconds` (60) and on `POST /share-notices/relay` / `dms platform
    share-relay`, with the platform key already used for identity; the gateway passes these three
    routes like `platform/identity`.
  - An unreachable home tenant keeps the notice pending; a tenant the platform doesn't know is skipped.
    Only share metadata travels.
  - The home tenant records each share in `received_share` and audits `auth.share.received` and
    `auth.share.ended`. Delivering twice changes nothing.
  - „Geteilt aus Mandant X": user-ui's „Geteilt" pane (`GET /me/received-shares`) lists what other
    tenants share with the person or their groups, linking into the sharing tenant's user-ui.
- **Found along the way:** fleet's Compose bundle lacked the UIs' gateway addresses and the gateway's
  CORS origins, so a fleet-created tenant started with `--with-ui` called the platform's gateway.
  Added.
- **CLI:** `dms share create --tenant (--username --email | --group)`, `dms share list --resource`,
  `dms share tenants`, `dms share received`, `dms platform share-relay`.

## Built in P105-S50 — shares across tenants III: brokering and SSO guests

- **User decisions (2026-12-04):**
  - brokering in both directions, through the shared realm as the hub, applied by the platform;
  - a share with a person the sharing side can't see yet waits for their first sign-in.
- **A tenant with a Keycloak of its own on the development platform:**
  - `infra/platform/docker-compose.tenant-keycloak.yml` (new) puts a real Keycloak back in place of
    the relay when the env file says `KEYCLOAK_DEDICATED=true`;
  - its database is the tenant's own on the shared Postgres; it joins the platform network as
    `<tenant>-keycloak`, for the brokering back channel only;
  - fleet's Compose bundle supports it (`KEYCLOAK_DEDICATED`, realm `dms`, its own master admin, port
    8080 plus the offset, `DMS_PLATFORM_TENANT`). Postgres, NATS and S3 stay shared on Compose.
  - This pulls the dedicated tenant of the rehearsal (S52) forward to S50.
- **Brokering** (`dms_tenant_identity.broker`, fleet `POST /tenants/{id}/brokering/apply`,
  `dms platform tenant broker-apply`):
  - **D's people into the shared realm:** an OIDC identity provider `<D>-broker` signs them in through
    D's Keycloak. The account is `<username>@<D>`, belongs to D (`og_tenant`, set once at the first
    sign-in so that admitting them elsewhere sticks), and keeps `og_home_username`. D's realm has the
    client `platform-broker` for it.
  - **The platform's people into D:** an identity provider `platform` in D's realm signs them in
    through the shared realm, with client `<D>-broker` there (its tokens name the person's tenants and
    groups). The account in D is `<username>@platform`, marked `og_external`, and carries
    `og_home_username`, `og_home_tenant` and `og_home_groups`, refreshed at every sign-in.
  - **Who sets up what:** fleet writes the shared realm's side (D's root group with directory entry,
    `og_keycloak=dedicated` and the identity provider's name). D's auth-service writes its own side
    when the platform calls `POST /platform/broker` (platform key), and answers with its client.
  - **Addresses:** back-channel addresses are the Keycloaks' internal ones, the authorization address
    the public one; no issuer is pinned.
  - **Removal:** `remove_tenant` already removes the platform's side (prefix and tenant attribute);
    fleet's deletion now runs it for a dedicated tenant too once brokering was applied (found during
    the live cleanup).
- **Sign-in:**
  - a shared tenant's login page offers „Anmelden über <D>" (alias `tenant:<D>` → `kc_idp_hint
    <D>-broker`); D's offers „Plattform-Konto" (`platform`);
  - SSO callbacks give guests a guest token too: on the shared realm after the tenant check, in D for
    a token with `og_external`, whose Keycloak session is ended;
  - D's gateway refuses a brokered person's Keycloak token outright, so they only get in as a guest.
- **Pending shares:** a share with a person of D who hasn't signed in through the platform yet (on the
  shared realm), or with a platform person not yet brokered into D (in D), is recorded as
  `pending_person` with tenant, home username and email.
  - At the person's first sign-in it is bound to the account and its right granted (event
    `auth.share.bound`); a different email stays unbound.
  - Shares name people by their home username throughout, and the home side matches notices by
    account or by that username.
- **D in the platform:**
  - `DMS_PLATFORM_TENANT` makes shares, notices and the platform endpoints work without a shared
    realm; `/tenant-mode` says `shared_realm: false`, and admin-ui's admission form stays away;
  - fleet delivers the platform's tenants (`POST /platform/tenant-directory`) at brokering and with
    every relay run, for the share dialog and „Geteilt aus";
  - the relay now covers dedicated tenants too.
  - D can't see the shared realm's groups: it takes a group name as given, and the share applies as its
    members sign in. Shares with D's own groups from the shared realm are refused.
- **Guests in user-ui:** „Neuer Ordner" and „Hochladen" only with `folder.write` on the shared
  folder, no trash.
- **Found live:**
  - the gateway needed the three new platform routes;
  - Keycloak 25 knows `hideOnLogin` only in the config;
  - the brokers' userinfo call over the internal address was refused (issuer mismatch), so they take
    the claims from the ID token (`disableUserInfo`);
  - a notice can reach the home tenant while the share still waits for the first sign-in; the home
    tenant shows it then already, matched by username, with the link to sign in.
- **Not built:** admitting a platform person to D as a member (D treats every brokered person as a
  guest). Two dedicated tenants with each other would go through the shared realm twice (chained
  brokering); not tried.

## Built in P105-S51 — separation evidence

- **Tenant separation concept:** [`docs/security/mandantentrennung.md`](../security/mandantentrennung.md),
  in German, for buyers and security officers. It covers:
  - the model and the separation per component;
  - the intended cross-tenant access (people in several tenants, shares, brokering) and its
    safeguards;
  - what the platform operators can see, and the limits and residual risks (above all the shared
    Keycloak realm, whose tenant service accounts have realm-wide rights);
  - the evidence;
  - a table of the IT-Grundschutz modules whose requirements the measures address. Module level only;
    it claims neither a certification nor the fulfilment of single requirements.
- **Isolation suite:** `scripts/platform/isolation-check.py`, live against two running tenants, both
  directions.
  - Channels: REST through the gateway (technical-account, person and machine-client tokens, the other
    tenant's ids), search, CMIS, WebDAV, OData, NATS events, S3, database, identity (people,
    password reset, Keycloak) and the platform endpoints (platform key, fleet-management).
  - Positive controls where one makes sense.
  - Webhooks and the federation hub are named as notes: webhooks ride on the tenant's own events and
    API; the hub runs once per platform.
  - Reports in `docs/security/isolation-*.json`: shared/shared 54 passed, 0 failed, 6 notes;
    shared/dedicated Keycloak 56 passed, 0 failed, 4 notes. The shared realm's note is the known
    service-account limit.
- **NetworkPolicies per tenant release:** the chart's `networkPolicy.sharedComponents` gives a release
  egress to the platform's shared components (namespace, ports) and nothing else of the platform.
  fleet's tenant bundle switches the policies on and fills it in (`platform_namespace`). The release
  selector already keeps two tenants in one namespace apart.
- **Chart tests:** `infra/k8s/tests/test_tenant_networkpolicy.py` renders two tenant releases (and one
  with a dedicated Keycloak) with the bundle's values, through helm and kubeconform from Docker, and
  checks:
  - every peer stays in the own release;
  - platform egress only on the named ports;
  - internet egress excludes the private ranges;
  - a dedicated Keycloak needs no platform route;
  - `kubeconform -strict` validates the output (122 resources).
- **Found by the suite:** a password reset for an id unknown to the shared realm answered `500`. The
  tenant facade passed Keycloak's not-found on in the wrong error type; it now answers `404`, like for
  another tenant's person. No data was exposed.

## Built in P105-S52 — rehearsal and close of candidate 5

- **Rehearsal:** `scripts/platform/rehearsal.py`, run through the operator's tools only.
  - Three tenants from scratch with `dms platform tenant create` and each bundle's printed steps: t2
    „Kreis Nord" (shared, from a template), t3 „Amt Süd" (shared), t4 „Zweckverband" (Keycloak of its
    own, brokered). Their env files stay in a temporary bundle directory.
  - Then: the template's object type in t2; a person of t3 admitted to t2 (both tenants in the token
    and the switcher); a share with a person of t3 (guest, relayed, „Geteilt aus" at home) and a pending
    share with a person of t4; suspending t3 (no sign-in at t3, no guest in t2, the person admitted to
    t2 unaffected) and resuming; t4 as a platform tenant with its login button.
  - Footprint per tenant, then deletion with a second operator and the printed removal steps.
  - Final run: 31 passed, 0 failed, 3 notes (footprint), 50 minutes, nothing left behind.
- **Found by the rehearsal and fixed:**
  - a suspended tenant's people were still admitted as guests elsewhere (their sign-in runs through
    the other tenant's client). fleet now marks the root group (`og_suspended`) and passes `suspended`
    in the tenant directory; auth-service refuses guest admission when every home tenant is suspended;
  - folder-service exited at start-up when permission-service didn't answer yet (three times on fresh
    tenants in S50/S51); it now retries for up to a minute;
  - config-service answered an invalid configuration document (a template without `exported_at`) with
    `500`; now `422` with the validation errors.
- **Footprint** (Compose, no UIs, idle, almost no data): about 5 GiB of memory and 37–39 containers per
  tenant; a Keycloak of its own adds about 1 GiB. Details in `docs/operations/mandanten.md`.
- **Operator guide:** `docs/operations/mandanten.md`. **Skill:** recipe 24 (tenants, shares across
  tenants), scenario T22, CLI reference.

