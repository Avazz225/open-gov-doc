# Running tenants on a shared platform („Mandanten")

For operators who run several OG Doc installations as tenants of one platform. Background:
[ADR 0288](../adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md); how the
tenants are kept apart, and its limits: [`docs/security/mandantentrennung.md`](../security/mandantentrennung.md).

**The model:**

- A tenant is a complete OG Doc installation: its own containers, configuration and keys.
- Four infrastructure components can be shared or the tenant's own, chosen per component: PostgreSQL,
  S3, NATS and Keycloak. A shared Keycloak means one realm, `mandanten`, with the tenant as a person's
  attribute.
- fleet-management, the federation hub and observability run once per platform.

| Task | Where |
|---|---|
| Create, suspend, resume, delete tenants; quotas | admin-ui „Flottenverwaltung → Mandanten der Plattform", or `dms platform tenant …` |
| Apply a tenant's directory/SAML settings (shared realm) | `dms platform tenant identity-apply <id>` |
| Apply its configuration template | `dms platform tenant template-apply <id>` |
| Connect a tenant's own Keycloak (brokering) | `dms platform tenant broker-apply <id>` |
| Relay share notices now (otherwise every 60 s) | `dms platform share-relay` |
| Check the separation | `scripts/platform/isolation-check.py` |
| Rehearse the whole platform | `scripts/platform/rehearsal.py` |

The `dms platform` commands talk to fleet-management, not to an installation. They need
`DMS_FLEET_URL` (default `http://localhost:8031`) and an operator's token in `DMS_FLEET_OPERATOR_TOKEN`.

## 1. Creating a tenant

```bash
dms platform tenant create kreis-nord --name "Kreis Nord" \
  --gateway https://kreis-nord.example/ [--user-ui-url …] [--admin-ui-url …] \
  [--component keycloak=dedicated] [--users 500] [--storage-gb 200] \
  [--template vorlage.json] [--bundle-dir ./kreis-nord]
```

- fleet-management registers the tenant. With a shared Keycloak it also sets up the tenant's client
  and service account in the realm and its entry for the tenant switcher.
- It hands out the **bundle once**:
  - Kubernetes: Helm values (with the NetworkPolicies switched on) and the secrets they reference;
  - the development platform (`--compose-port-offset`): a Compose env file.

  Keep the bundle like a secret: fleet-management doesn't store the passwords.
- **Run the printed steps in order:**
  1. database and roles, NATS account, bucket (each safe to run again);
  2. install (`helm install …` or `scripts/platform/tenant-up.sh …`);
  3. `template-apply` with a template, `broker-apply` with a dedicated Keycloak.
- A **dedicated Keycloak on the development platform:** `--component keycloak=dedicated` with a port
  offset; the env file then says `KEYCLOAK_DEDICATED=true`. Postgres, NATS and S3 stay shared there.
- **Kubernetes NetworkPolicies:** the release reaches nothing of the platform but the shared components,
  in the platform's namespace (`DMS_PLATFORM_NAMESPACE` of fleet-management, default `platform`) and on
  their ports. They need a CNI that enforces NetworkPolicies.

## 2. Day to day

- **Quotas:** the tenant card shows people against the quota („über dem Kontingent") and storage.
- **Suspending:** `dms platform tenant suspend <id>`.
  - Nobody of the tenant gets a token any more. With a shared Keycloak, its clients are switched off.
  - The other tenants admit none of its people as guests.
  - People it shares with another tenant as members keep their access there.
  - The installation keeps running. `resume` undoes it.
- **Directory and SAML on a shared realm:** the tenant's admins configure them in their admin-ui; they
  wait for the platform („Wartet auf die Plattform"). Apply with `identity-apply` (only what's pending,
  or `--all`).
- **People in several tenants:** a tenant's admin admits a person of another tenant in user management
  (username and email must both match). The person keeps one password and switches tenants in the
  account menu.
- **Shares with other tenants:** whoever has full access to a folder or case shares it (folder menu,
  case header) with a person or group of another tenant.
  - The people become guests: only what is shared, at most „Bearbeiten", every view logged.
  - The platform relays a notice to their tenant („Geteilt aus …"). A notice to a tenant that is down
    waits for the next run.
  - A share with someone who hasn't signed in through the platform yet waits for that first sign-in.
- **A tenant with its own Keycloak:**
  - after `broker-apply`, its people sign in at the shared-realm tenants („Anmelden über <Mandant>"),
    and the platform's people at it („Plattform-Konto"), always as guests;
  - re-run `broker-apply` after changing its address, and to rotate the clients' secrets.

## 3. Deleting a tenant

1. `dms platform tenant delete <id>` requests it; a **second operator** approves with
   `delete-approve <id>` (`delete-cancel` withdraws the request).
2. On approval fleet-management removes the tenant's side in the shared realm:
   - its clients, identity providers (also the brokering of a dedicated Keycloak), groups and
     directory component;
   - the people who belong only to it. People also in another tenant just lose this one.
3. Run the printed removal steps:
   - uninstall (`helm uninstall` / `tenant-up.sh … down -v`);
   - drop its database (asks for the name), its NATS account and its bucket (asks for the name).

## 4. Checking and rehearsing

- **Separation:** `scripts/platform/isolation-check.py a.env b.env --report out.json` checks two
  running tenants across every channel. Run it after changes to the platform; the expected result is
  0 failed, with notes for the shared realm's known limit (see the separation concept).
- **Rehearsal:** `DMS_FLEET_OPERATOR_TOKEN=… scripts/platform/rehearsal.py --report out.json` builds
  three tenants (two shared, one with its own Keycloak, one from a template). It then exercises
  admission, shares, suspension and resuming, measures the footprint, and deletes everything again.

## 5. Footprint

Measured by the rehearsal on the development platform (P105-S52; Compose, without the UIs, a few
minutes after the scenarios, with almost no data):

| Tenant | Containers | Memory | CPU (all cores, idle) | Database |
|---|---|---|---|---|
| Kreis Nord (shared, from a template) | 39 | 5.1 GiB | 14 % | 28 MiB |
| Amt Süd (shared) | 37 | 4.9 GiB | 3 % | 28 MiB |
| Zweckverband (own Keycloak) | 39 | 6.0 GiB | 15 % | 20 MiB |

- A tenant runs every OG Doc service: about **5 GiB** of memory before any load.
- A Keycloak of its own adds about 1 GiB.
- Sharing Postgres, NATS, S3 and Keycloak saves their resources per tenant, not the services'. Plan
  the platform's shared components for the sum of the tenants.
- Building a tenant from scratch took 13 to 18 minutes on the development machine, most of it the
  image builds; with images already built (`--no-build`) a few minutes.

## 6. Troubleshooting

- **„Kein aktiver Dienst … registriert" right after starting a tenant:** its services are still
  registering; wait a minute.
- **A fresh tenant's first folder has no rights for a moment:** its event streams appear on first use,
  and the permission node follows within about half a minute.
- **Relay errors** (`dms platform share-relay` lists them): an unreachable tenant keeps its notices
  for the next run; `401` means the installation's platform key doesn't match fleet-management's.
- **Brokering fails at the identity provider:** both Keycloaks must reach each other on the platform
  network (`<tenant>-keycloak`, `platform-keycloak`). Re-run `broker-apply`.
