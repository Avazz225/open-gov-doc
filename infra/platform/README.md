# Tenant platform (development)

Tenant installations on a shared platform ([ADR 0288](../../docs/adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md)).
A tenant is a complete OG Doc installation. What tenants can share is the infrastructure:
- the PostgreSQL cluster (since P105-S41);
- NATS and the S3 object store (since P105-S42);
- Keycloak (since P105-S43; directory and SAML per tenant follow in S44).

In development the main Compose project (`dms`) is the platform. Its Postgres, NATS, MinIO and
Keycloak join the network `dms-platform` as `platform-postgres`, `platform-nats`, `platform-minio`
and `platform-keycloak`.

Each further tenant is its own Compose project (`dms-<tenant>`) with its own network, services and
Redis.
- The tenant's services stay on the tenant's network only.
- Its `postgres`, `nats`, `minio` and `keycloak` are TCP relays (socat) to the platform's components, and only
  these relays join `dms-platform`.
- So no tenant service name appears on the shared network, where two tenants' `registry-service`
  would collide and could reach each other. Every container also keeps a single IP.
- The relays carry no credentials. The separation lies inside the shared components, as described
  below.

## Shared Postgres: how tenants are separated

- **A database per tenant** (`dms_t2`). `PUBLIC` has no `CONNECT` on it, so other tenants' roles
  can't connect.
- **Roles with a tenant prefix** (`t2_svc_document`, …), because role names are cluster-wide. Each role
  may connect only to its tenant's database and owns only its own schema there.
- **`<prefix>owner`** owns the tenant's database. **`<prefix>keycloak`** owns schema `keycloak`, for the
  tenant's Keycloak.
- The platform's admin login stays with the platform. A tenant's settings never contain it.
- The cluster's names are cluster-wide: tenants can see the names of other databases and roles in
  the catalog, but no data.
- **Connection budget:** `max_connections` must cover every tenant on the cluster. A tenant at idle
  holds about 40 connections, and its full budget is in the chart's `postgresql.maxConnections`
  comment.

## Shared NATS: how tenants are separated

- **An account per tenant** (`T_T2`): its own subjects, JetStream streams and consumers. Nothing of
  another account is visible or reachable.
- The tenant connects as user `t2` with a password. The server stores only its bcrypt hash, in the
  volume `nats-accounts`.
- **The platform's own installation** is account `DMS`. It also connects with a user and password,
  `NATS_URL` in `infra/.env`.
  - There is no anonymous access, so a tenant reaching the server can never land in `DMS`.
  - Without the password file the server doesn't start.
  - `scripts/run-tests.sh` takes the user from `infra/.env`. For library tests run directly, set
    `TEST_NATS_URL=nats://dms:<password>@localhost:4222`.
- **Switching to this mode** is a one-time step per platform: `scripts/platform/tenant-nats.py init`.
  - It moves the JetStream data from the global account to `DMS`, generates the `DMS` user and sets
    `NATS_CONFIG` and `NATS_URL` in `infra/.env`.
  - Then `docker compose -f infra/docker-compose.yml up -d --no-build` restarts NATS and the services.
  - Never switch back to `standalone` afterwards.
- **Adding or removing a tenant** reloads the server (SIGHUP) without a restart. The script checks
  the server log and fails if the server rejected the new configuration.

## Shared S3: how tenants are separated

- **A bucket per tenant** (`t2-dms-storage`), created with object lock (storage-service's governance
  mode needs it, and it can't be enabled later).
- **An S3 user per tenant** whose policy allows that one bucket and its objects, nothing else.
- storage-service gets the bucket and the user through `STORAGE_SERVICE_TARGETS` in the tenant's env
  file (Helm: `storageService.targetsExistingSecret`).

## Shared Keycloak: how tenants are separated

- **One realm for the platform's tenants** (`mandanten`). The platform's own installation keeps its
  realm `dms`: it doesn't check tenants, so tenant people must never be in its realm.
- **A person belongs to a tenant** through the user attribute `og_tenant`, which only admins can
  edit; a person in several tenants has several values. The tenant's client puts it into the token.
  - The tenant's gateway and auth-service accept only tokens carrying their tenant.
  - Anyone else trying to sign in gets the same answer as for a wrong password.
- **A client per tenant** (`t2-dms-api`), with its own redirect URIs and sessions.
- **Roles are client roles of that client**, not realm roles: they are separate per tenant by
  nature, and `dms-admin` and the rest keep their names.
- **Fachverfahren clients** are `fv-<tenant>-<name>`, with the tenant as a fixed claim.
- **No master admin for a tenant.** Its auth-service works with the service account
  `<tenant>-auth-admin`, which may manage users and clients in the realm but nothing realm-wide.
  The platform's `infra/.env` (with the master password) is never read for a tenant.
- **What Keycloak itself doesn't separate:** that service account could technically reach every
  user and client of the realm. Separation inside the realm is enforced by auth-service, which shows
  and changes only its tenant's people, roles and clients. A tenant that needs separation at the
  Keycloak level gets its own Keycloak.
- **AD/LDAP and SAML per tenant** (P105-S44): the tenant's admins configure them in admin-ui as in a
  standalone installation, and the platform applies them, because Keycloak needs realm-wide rights
  for both. Until then they show „wartet auf die Plattform".
  - `tenant-keycloak.py apply …` fetches the settings through the tenant's gateway with the platform
    key and applies them: component `og-doc-directory-<tenant>`, identity providers
    `<tenant>-<alias>`, groups below `/<tenant>`, and every person they bring tagged with the tenant.
    It then syncs the directory and reports the result back.
  - From P105-S45 fleet-management does this.
  - Usernames are realm-wide: two tenants' directories must not bring the same username.
- **Kerberos** is the realm's browser flow and therefore switched for all tenants at once by the
  platform (`tenant-keycloak.py kerberos on|off`). Each tenant's directory carries its own keytab.
- **People in several tenants** (P105-S47): a tenant admits a person of another tenant by username
  and email (admin-ui „Person aus einem anderen Mandanten aufnehmen", `dms user join`). The UIs'
  account menu then offers „Zu <Mandant> wechseln". The addresses come from fleet-management (or
  `tenant-keycloak.py add`, from the env file's `USER_UI_PUBLIC_BASE_URL`/`ADMIN_UI_PUBLIC_BASE_URL`).
  `tenant-up.sh --with-ui` also starts the tenant's user-ui and admin-ui.
- **A person's password belongs to the realm.** A tenant can't reset the password of a person who
  also belongs to another tenant (409). Removing such a person from a tenant removes only that
  tenant.

## Tenants in fleet-management (P105-S45)

fleet-management keeps the platform's tenants and does the Keycloak side with the master admin, which
only it holds. Its settings are `DMS_PLATFORM_KEYCLOAK_*`, set in Compose from the platform's
`infra/.env`.

```bash
export DMS_FLEET_OPERATOR_TOKEN=<operator token>
dms platform tenant create t3 --name "Mandant t3" --gateway http://host.docker.internal:28009 \
  --users 50 --template vorlage.json --compose-port-offset 20000 --bundle-dir ./t3
```

- **`create`** sets up the tenant's Keycloak client and service account and writes the **bundle**
  once: `t3.env` for this platform, `t3-values.json` and `t3-secrets.json` for Kubernetes, all with the
  tenant's generated passwords and mode 0600. It also prints the steps below (database, NATS
  account, bucket, start).
- **`template-apply`** loads the tenant's template once it answers.
- **`identity-apply`** applies its directory and SAML settings, instead of `tenant-keycloak.py apply`.
- **`suspend` / `resume`** switch its Keycloak clients off or on.
- **`delete`, then `delete-approve` by a second operator**, removes its Keycloak side and prints the
  removal steps.

The scripts below stay for a platform without fleet-management, and for the parts fleet-management
doesn't do (ADR 0038).

## Adding a tenant

1. Write the tenant's env file, like [`tenants/t2.env`](tenants/t2.env):
   - `DMS_TENANT_ID`;
   - database and role prefix;
   - its own passwords;
   - host ports that don't collide.
2. Create database and roles on the shared cluster (safe to run again):
   ```bash
   PLATFORM_POSTGRES_PASSWORD=<platform admin password> \
     scripts/platform/tenant-postgres.sh infra/platform/tenants/t2.env
   ```
   Then its Keycloak client and service account, NATS account and bucket (each safe to run again):
   ```bash
   PLATFORM_KEYCLOAK_ADMIN_PASSWORD=<platform Keycloak master password> \
     .venv/bin/python scripts/platform/tenant-keycloak.py add infra/platform/tenants/t2.env
   .venv/bin/python scripts/platform/tenant-nats.py add infra/platform/tenants/t2.env
   PLATFORM_S3_ROOT_PASSWORD=<platform MinIO root password> \
     scripts/platform/tenant-s3.sh infra/platform/tenants/t2.env
   ```
3. Start the tenant:
   ```bash
   scripts/platform/tenant-up.sh infra/platform/tenants/t2.env
   ```
   It builds and starts every service except the ones that run once per platform (fleet-management,
   the federation hub, observability) and the UIs. With `--no-build` it uses the images already
   built.
4. Other compose commands go through the same script:
   `scripts/platform/tenant-up.sh infra/platform/tenants/t2.env ps|logs|down -v`.
5. Removing the tenant: `scripts/platform/tenant-postgres.sh … --drop` (asks for the database
   name), `tenant-keycloak.py remove …` (its clients; its people, except those still in another tenant),
   `tenant-nats.py remove …` (deletes its streams), `tenant-s3.sh … --drop` (asks for the bucket
   name).

## A tenant with a Keycloak of its own (P105-S50)

- **Compose:** a tenant whose env file says `KEYCLOAK_DEDICATED=true` gets a Keycloak of its own
  instead of the relay ([`docker-compose.tenant-keycloak.yml`](docker-compose.tenant-keycloak.yml),
  layered by `tenant-up.sh`).
  - Its database is the tenant's own on the shared Postgres (schema `keycloak`, role
    `<prefix>keycloak`).
  - Its port is 8080 plus the tenant's offset; on the platform network it is `<tenant>-keycloak`,
    for brokering only.
  - fleet-management writes such an env file with `components.keycloak=dedicated` and a port offset
    (realm `dms`, its own master admin, `DMS_PLATFORM_TENANT`). Postgres, NATS and S3 stay shared on
    Compose.
- **Brokering:** `dms platform tenant broker-apply <id>` (fleet-management) connects the tenant's
  realm and the shared realm `mandanten` both ways:
  - the tenant's people sign in at the shared-realm tenants („Anmelden über <Mandant>");
  - the platform's people sign in at the tenant („Plattform-Konto"), always as guests.
  - Run it after the tenant is up, and again after changing its address or secrets.
- **Shares across tenants:** they work in both directions. A share with a person who hasn't signed in
  through the platform yet waits for that first sign-in.

## Checking the separation (P105-S51)

`scripts/platform/isolation-check.py <a.env> <b.env> [--report out.json]` checks two running tenants
in both directions:

- REST (gateway), search, CMIS, WebDAV and OData;
- events (NATS), storage (S3), database;
- identity (people, Keycloak) and the platform endpoints.

Each check has a positive control where one makes sense. It uses only the tenants' own credentials
from their env files, and removes its probe people and clients at the end. The results for the
current release, and what they mean, are in
[`docs/security/mandantentrennung.md`](../../docs/security/mandantentrennung.md).



The Helm chart takes the same model:
- `postgresql.enabled=false` with the cluster's address and the tenant's database in
  `postgresql.external`;
- `postgresql.external.serviceRoles=true` and `postgresql.rolePrefix=t2_` for the per-service roles,
  their passwords in `postgresql.servicePasswords` or `serviceExistingSecrets`;
- `postgresql.external.keycloakUsername` and `keycloakExistingSecret` for Keycloak's role.

- `nats.enabled=false` and `nats.external.existingSecret`, a secret whose key `url` holds the
  tenant's account URL;
- `minio.enabled=false` and `storageService.targetsExistingSecret`, a secret whose key `targets`
  holds the JSON target list with the tenant's bucket and S3 user.

The scripts above create the database and roles, the NATS account and the bucket beforehand. On
Kubernetes, the platform NATS's tenant accounts are its operator's configuration (the same
`accounts` block as `infra/nats/platform.conf`).

Never part of a real installation as is: the env file here holds dev-only passwords.
