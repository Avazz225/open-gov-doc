# Tenant platform (development)

Tenant installations on a shared platform ([ADR 0288](../../docs/adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md)).
A tenant is a complete OG Doc installation. What tenants can share is the infrastructure: since
P105-S41 the PostgreSQL cluster. S3, NATS and Keycloak follow in P105-S42 to S44.

In development the main Compose project (`dms`) is the platform: its Postgres joins the network
`dms-platform` as `platform-postgres`. Each further tenant is its own Compose project (`dms-<tenant>`)
with its own network, services, Keycloak, NATS, MinIO and Redis. Only its services with a database
role, and its Keycloak, also join `dms-platform`.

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
3. Start the tenant:
   ```bash
   scripts/platform/tenant-up.sh infra/platform/tenants/t2.env
   ```
   It builds and starts every service except the ones that run once per platform (fleet-management,
   observability) and the UIs.
4. Other compose commands go through the same script:
   `scripts/platform/tenant-up.sh infra/platform/tenants/t2.env ps|logs|down -v`.
5. Removing the tenant's database and roles asks for the database name:
   `scripts/platform/tenant-postgres.sh infra/platform/tenants/t2.env --drop`.

## Kubernetes

The Helm chart takes the same model:
- `postgresql.enabled=false` with the cluster's address and the tenant's database in
  `postgresql.external`;
- `postgresql.external.serviceRoles=true` and `postgresql.rolePrefix=t2_` for the per-service roles,
  their passwords in `postgresql.servicePasswords` or `serviceExistingSecrets`;
- `postgresql.external.keycloakUsername` and `keycloakExistingSecret` for Keycloak's role.

`infra/postgres-init/002-service-roles.sh` (as run by `tenant-postgres.sh`) creates the database and
roles on the cluster beforehand.

Never part of a real installation as is: the env file here holds dev-only passwords.
