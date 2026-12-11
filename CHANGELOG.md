# Changelog

All notable changes to OG Doc per product release. Component versions per release are in
`releases/<version>.json`; the scheme is described in
[ADR 0282](docs/adr/0282-versioning-and-closing-cves.md). Format: [Keep a Changelog](https://keepachangelog.com/),
versions per [SemVer](https://semver.org/).

## [Unreleased]

### Added

- **Exchanging the Aktenplan via xdomea** (P109-S6b, [ADR 0293](docs/adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md);
  dms-xdomea, object-type-service, admin-ui, CLI):
  - a file plan received from another authority (xdomea 0301, versions 3.1.0 and 4.0.0) goes into the
    draft, and the receipt (0302) is ready to send back;
  - the released file plan can be sent as a 0301.

- **Files at Aktenplan units** (P109-S6, [ADR 0293](docs/adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md);
  object-type-, folder-, archival-service, dms-xdomea, admin-ui, user-ui):
  - a new file can be filed at a subject unit of the released Aktenplan, and a file type can require
    this;
  - the file gets an Aktenzeichen like „012.34-2026/007", numbered per unit and year, and takes over the
    unit's retention and Aussonderungsart;
  - the archive offer names the unit and its Aussonderungsart. A and V are the evaluation proposal, B
    leaves the evaluation to the archive.

- **Aktenplan** (P109-S5, [ADR 0293](docs/adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md);
  object-type-, permission-, config-service, admin-ui, CLI):
  - the installation's file plan as a tree of units with Kennzeichen, title, Aussonderungsart A/B/V,
    retention and a default file type;
  - changes go into a draft and are released as a whole after a comparison. Released units are
    stillgelegt, never deleted;
  - a CSV or Excel table can be imported, with the columns assigned and a preview before anything is
    written;
  - the plan travels in configuration packages, and an import fills the draft.

- **Signatures in PDFs, route presets, signing rules in packages** (P109-S4b, [ADR 0293](docs/adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md);
  workflow-, rendering-, document-, archival-, config-service, user-ui, eGov package 1.6.0):
  - a document's PDF export lists who co-signed, approved or signed it in its circulations, with Votum
    and the version they saw. Its archive copy gets the same list as its last page;
  - circulations can start from route presets, and the eGov package brings three of them;
  - route presets and signing authority rules travel in configuration packages.

- **Working circulation routes in the user interface** (P109-S4, [ADR 0293](docs/adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md);
  workflow-, notification-service, user-ui):
  - the route editor shows parallel steps as one position. Steps can be added beside the current or
    next step, and positions moved as a whole;
  - your own open step is closed with its outcome and Votum, also as a deputy. A returned folder is
    laid before again or ended;
  - the Zeichnungsleiste lists every signature with „i.A."/„i.V.", outcome, Votum, date and the version
    seen, per document with a warning when the document changed since;
  - whoever has the folder next is notified, as is the initiator on a return and at completion.

- **Signing authority on circulation routes** (P109-S3, [ADR 0293](docs/adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md);
  permission-, workflow-service, admin-ui, CLI):
  - a rule table says who may give the Schlusszeichnung and the Billigung per document type, by role
    or org unit, optionally reserved;
  - a signature is recorded „i.A." or „i.V." with the person stood in for;
  - a supervisor can reserve the Schlusszeichnung of a running route;
  - deputies see the tasks of whoever they stand in for.

- **Geschäftsgang on circulation routes** (P109-S2, [ADR 0293](docs/adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md);
  workflow-service):
  - several co-signers can work in parallel, and the route goes on when all are done;
  - each step records its outcome - mitgezeichnet, mit Anmerkung, verweigert, gebilligt, gezeichnet,
    zurückgegeben - with a Votum and the document versions the person saw;
  - new kinds Votum, Billigung and Schlusszeichnung;
  - a refusal hands the route back to whoever started it, who lays it before again or ends it.

- **Master data from the command line and the admin assistant** (P108-S8, [ADR 0292](docs/adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md)):
  - `dms contact` (search, merge duplicates, anonymise on request, privacy review, vCard import and
    export);
  - `dms paper` (what is lent or overdue, lend, return, move);
  - `dms object-type office-properties`;
  - four new recipes for the admin assistant;
  - an operator guide for master data.

- **Values from Office files, on confirmation** (P108-S7b, [ADR 0292](docs/adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md);
  document-service, user-ui, Office add-in):
  - when a checked-in file's properties say something else than the metadata, OG Doc proposes the
    changed attributes;
  - the metadata panel and the Office add-in show the proposal; only what the person selects is taken,
    checked like any edit;
  - system fields such as title and Kennzeichen are never taken from a file.

- **Office properties in downloaded files** (P108-S7, [ADR 0292](docs/adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md);
  document-, object-type-, config-service, admin-ui):
  - a document type names which fields a downloaded Word, Excel, PowerPoint or OpenDocument file
    carries as custom properties - title, Kennzeichen, Aktenzeichen, version, status and attributes;
  - in Word they work as `DOCPROPERTY` fields, so a template shows the current Kennzeichen;
  - the stored file never changes; signed, archived and quarantined files, services and WebDAV/CMIS get
    it as stored.

- **Paper items in the user interface and in xdomea** (P108-S6b, [ADR 0292](docs/adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md);
  user-ui, archival-, integration-, import-service, dms-xdomea):
  - the upload dialog registers a paper item without a file, with its location;
  - the metadata panel moves, lends and takes back the paper, and marks an overdue lending;
  - documents and the open file show „Papier" or „Hybrid";
  - Aussonderung and hand-over say the medium of every record and the file's location; an import turns
    a paper document into a paper item.

- **Paper items** (P108-S6, [ADR 0292](docs/adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md);
  document-, folder-, notification-, permission-service and the content services):
  - a document can be registered without a file: it lies at a location from the value list „Standorte";
  - it is lent to a person until a date and returned; past the date the borrower and the registry
    („Registratur") are reminded, again every week;
  - a scan added later makes it hybrid;
  - a file shows whether it is electronic, paper or hybrid;
  - previews, downloads, signing, WebDAV, CMIS and the hand-over say plainly that there is no file.

- **Address book in the user interface; contacts in xdomea** (P108-S5b, [ADR 0292](docs/adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md);
  user-ui, contact-, archival-, integration-, import-service, dms-xdomea):
  - „Kontakte" opens on the address book: search, details, create and edit, vCard import and export;
  - a document's „Beteiligte" are shown and linked in its metadata panel;
  - attributes of type „Kontakt" are chosen by searching the address book;
  - xdomea 4.0.0 Aussonderungen and hand-overs carry the linked contacts; an import links them,
    matched with the address book or newly created.

- **Contacts on documents, files and cases** (P108-S5, [ADR 0292](docs/adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md);
  contact-, object-type-, search-service, dms-constraint-engine):
  - a contact is linked as sender, recipient or participant, by whoever may change the object;
  - a new attribute type „Kontakt" names a contact of the address book;
  - a document is found by its contacts' names, also after a rename;
  - a linked contact is anonymised rather than deleted.

- **A shared address book** (P108-S4, [ADR 0292](docs/adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md);
  new contact-service, permission-, audit-service):
  - persons and organisations with addresses and communication;
  - vCard import (with a duplicate check) and export; merging duplicates; anonymising on a deletion
    request; a privacy review list;
  - everyone reads it; the roles „Kontakte pflegen" and „Kontaktverwaltung" change it;
  - every change goes to the audit trail.
  A running installation creates the new database role once (see `docs/services/contact-service.md`).

- **Value lists in forms, search, imports and packages** (P108-S3, [ADR 0292](docs/adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md);
  user-ui, search-, import-, config-service):
  - upload, metadata, bulk-edit and search forms offer a choice as a selection;
  - a document is found by the chosen entry's label, and the search filters by any of several entries;
  - imports map a source value by key or label;
  - configuration packages carry value lists (`value_lists`).

- **Value lists** (P108-S2, [ADR 0292](docs/adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md);
  object-type-service, dms-constraint-engine, document-, folder-service, admin-ui, CLI): central selection
  lists for a new attribute type „Auswahl" (single or multiple):
  - maintained in admin-ui „Wertelisten" or with `dms value-list`, imported from CSV;
  - entries are deactivated rather than deleted, so values stored before stay valid.

- **Probe cases can be deleted** (P107-S5, [ADR 0291](docs/adr/0291-leftover-gaps-search-configuration-audit-keys.md);
  case-service): records disposal administration deletes a case without documents, never archived and
  without a running process (e.g. left by a load test), with a reason, a deletion-register entry and the
  audit ledger.

- **`versions.py changed`** (P107-S5): lists components changed since the last release - their files or
  a workspace library they use - that weren't raised yet; `check` shows it as a note, and `release`
  records the commit.

- **Archive and integration keys can be rotated** (P107-S4, [ADR 0291](docs/adr/0291-leftover-gaps-search-configuration-audit-keys.md);
  dms-common, archival-, integration-service): add a key, name it current, and move the stored values
  onto it in batches (`POST /encryption/rewrap`, `POST /secrets/rewrap`). Encrypted archive copies,
  the TR-ESOR client key and the webhook and hand-over secrets are covered. Values from before stay
  readable, and without a new key nothing changes.

- **Storage and configuration changes in the audit trail** (P107-S3, [ADR 0291](docs/adr/0291-leftover-gaps-search-configuration-audit-keys.md);
  storage-, object-type-, config-, audit-, workflow-, notification-service):
  - storage settings, targets and admin encryption batches, object types with their layouts and
    settings, and applied configuration imports are recorded with the acting admin;
  - an SLA escalation e-mails the members of the lane and of a role the process names
    (`escalation_role`), at the addresses in the user directory.

- **Configuration, hand-over and placement** (P107-S2, [ADR 0291](docs/adr/0291-leftover-gaps-search-configuration-audit-keys.md);
  config-, audit-, permission-, integration-, folder-, document-, archival-service, CLI, admin-ui):
  - the configuration export carries the audit retention (`audit_retention`) and the hand-over targets
    (`handover_targets`, without their signing secrets);
  - `dms handover` manages hand-over targets and transfers from the command line;
  - moving a folder into another filing area checks the target's storage quota, like an upload, and
    counts the move at once;
  - changes to the Aussonderung configuration can require a second person's approval (action type
    `archival.aussonderung.config_update`).

- **Plain text is searchable, and the search index can be rebuilt** (P107-S1, [ADR 0291](docs/adr/0291-leftover-gaps-search-configuration-audit-keys.md);
  rendering-, search-, folder-service, admin-ui, CLI):
  - `.txt`, `.csv`, `.md` and `.log` documents are found by their content;
  - a resumable full reindex reads every document again, catches up older plain-text documents and
    backfills old hand-folder references (admin-ui „Registry" → „Suchindex", `dms search-index
    rebuild`). Use it after a restore.

- **Phase 106 closed — fault tolerance on several nodes** (P106-S6, [ADR 0290](docs/adr/0290-fault-tolerance-and-kubernetes-hardening.md)):
  on a three-node kind cluster, every request was answered while a worker was drained (1787/1787) and
  while one was stopped hard (959/959). The operator guide adds rebalancing after maintenance.

- **NATS without a single point of failure** (P106-S5c, [ADR 0290](docs/adr/0290-fault-tolerance-and-kubernetes-hardening.md);
  dms-eventbus-client, chart): services start and answer without NATS. They connect in the background,
  and publishing meanwhile answers 503. `nats.cluster.enabled` runs three NATS servers as one JetStream
  cluster, and the services keep each stream on three of them.

- **Hot-path services run twice on Kubernetes** (P106-S5b, [ADR 0290](docs/adr/0290-fault-tolerance-and-kubernetes-hardening.md);
  chart, dms-db-base, folder-, auth-, registry-service): permission-, folder-, auth- and
  registry-service default to two replicas with a PodDisruptionBudget. Their background loops run one
  replica per tick (`dms_db_base.exclusive`), and auth-service's first-start work runs one at a time.
  On kind, deleting one pod of each kept every request answered.

- **Several nodes** (P106-S5, chart, kind): `topologySpread` for every Deployment, CloudNativePG
  anti-affinity, a kind cluster with two workers (`DMS_K8S_MULTI_NODE=1`, Linkerd in HA mode), and
  `scripts/k8s/rehearsal.py --multi-node` (spread, drain, lost node).

- **Rollouts wait for the schema** (P106-S4, [ADR 0290](docs/adr/0290-fault-tolerance-and-kubernetes-hardening.md);
  registry-service, fleet-management-service): `GET /schema/summary` reports whether every service
  type has converged on its last migration step. A fleet rollout's `verify` step holds at
  `retry_later` until it has. fleet-management exposes rollout progress at `GET /metrics`.

- **Rehearsal of the hardened operation on kind and operator guide** (P105-S64,
  [ADR 0289](docs/adr/0289-operations-hardening-scoping.md); candidate 7 closed):
  - `scripts/k8s/rehearsal.py`: smoke check before and after; an upgrade to the component versions with
    the pre-upgrade migration Jobs while the API is polled, then every Deployment replaced once more;
    NRW's reorganisation with the database primary killed midway; the encryption status;
  - operator guide `docs/operations/betrieb-kubernetes.md`; admin skill recipe 25 (reorganisation),
    fix deadlines in recipe d6, scenarios T23/T24.

- **Fix deadlines for vulnerabilities** (P105-S63, [ADR 0289](docs/adr/0289-operations-hardening-scoping.md))
  — monitoring-service, admin-ui, CLI, `monitoring-defaults` 1.6.0:
  - policy `docs/security/schwachstellen-fristen.md`: critical 48 h, high 7 days, medium 30 days, low
    90 days, from when a fix is available upstream or the finding is confirmed;
  - every finding is tracked across scans; its deadline runs from the first scan that named a fixed
    version; `GET /vulnerabilities/findings`, deadlines in the scan report, sensor
    `vulnerabilities_overdue` and the default rule „Überfällige Schwachstellen";
  - admin-ui: column „Behebungsfrist", overdue count, filter „Nur überfällige"; CLI
    `dms vulnerabilities report --overdue` and `findings` (exit 1 when one is overdue).

- **NRW's mass re-assignment measured** (P105-S62,
  [ADR 0289](docs/adr/0289-operations-hardening-scoping.md)): `loadtest/reorg_volume.py` seeds 3,000
  files, 10,000 documents and 9,000 cases on kind and runs the reorganisation — 22,030 objects in
  about 8 minutes (the tender asks for 4 hours); results in `docs/services/reorg-service.md`.

- **Reorganisation: re-assigning files after an organisational change** (P105-S61,
  [ADR 0289](docs/adr/0289-operations-hardening-scoping.md)) — new reorg-service 1.0.0, folder-,
  document- and case-service, admin-ui, CLI:
  - a run from a mapping (folder → new parent, new responsible unit) with a dry run listing every
    folder, document and case that would change; then batched, resumable, pausable, with progress,
    four-eyes on start (`reorg.run.start`) and a report;
  - the files move (rights follow the new place), folders, documents and linked cases get the new
    „Federführung"; a reference number is re-issued only on a conflict (old one in
    `Kennzeichen_vorher`); an audit event per object (`folder|document|case.reassigned`);
  - role `domain-admin-reorganisation` (`admin.reorganisation`), admin-ui „Reorganisation",
    `dms reorg`.

- **Highly available database on Kubernetes** (P105-S60,
  [ADR 0289](docs/adr/0289-operations-hardening-scoping.md)) — chart `postgresql.mode`
  bundled/cloudnativepg/external:
  - a CloudNativePG cluster (primary and replicas, automatic failover, optional synchronous
    replication, TLS) with the services' roles and schemas, and continuous backup with point-in-time
    recovery to S3 (Barman Cloud plugin);
  - `scripts/k8s/cnpg-up.sh`, `DMS_K8S_HA_DB=1 scripts/k8s/kind-up.sh`, `scripts/k8s/ha-db-check.py`
    (failover and PITR measured on kind: ~24-25 s write pause, no acknowledged commit lost);
  - requirements for an external managed database and the geo-redundant setup in
    `docs/operations/backup-restore.md`.

- **Encryption of existing documents and progress** (P105-S59,
  [ADR 0289](docs/adr/0289-operations-hardening-scoping.md)) — storage-service, admin-ui, CLI, chart:
  - `POST /encryption/process-pending`: encrypts objects stored before encryption was on and rotates
    older master keys, on every target (replicas and archive copies), resumable and time-boxed; the
    chart's CronJob `storage-encryption`; `python -m storage_service.encryption_cli process`;
  - `GET /encryption/status` with progress per target; admin-ui section on the storage-guard page;
    `dms storage-encryption status|run`;
  - `loadtest/storage_encryption.py` (crypto, MinIO latency, job throughput).

- **Encryption at rest in storage-service** (P105-S58,
  [ADR 0289](docs/adr/0289-operations-hardening-scoping.md)):
  - every new object is encrypted with a data key of its own (AES-256-GCM), wrapped by a master key
    from `DMS_ENCRYPTION_KEYS`/`DMS_ENCRYPTION_KEYS_FILE` and `DMS_ENCRYPTION_CURRENT_KEY`, on every
    target; objects stored before stay readable;
  - `GET /encryption/status`, `POST /encryption/rewrap` (master-key rotation, `admin.storage`) and
    `python -m storage_service.encryption_cli status|rewrap`;
  - chart `storageService.encryption`; Compose on with a development key.

- **Service mesh and TLS to the shared components on Kubernetes** (P105-S57,
  [ADR 0289](docs/adr/0289-operations-hardening-scoping.md)):
  - chart `mesh.*`: Linkerd (or Istio, untested) injection for the services, Keycloak and Redis; one
    ServiceAccount per component as its mTLS identity; the mesh's ports in the NetworkPolicies;
  - chart `tls.*`: PostgreSQL (`verify-full`, server only over TLS), NATS, MinIO and Keycloak over TLS,
    each switchable; certificates generated by the chart or brought by the operator;
  - `scripts/k8s/mesh-up.sh`, `DMS_K8S_HARDENED=1 scripts/k8s/kind-up.sh` and
    `smoke-check.py --hardened`.

- **First real Kubernetes install, on kind** (P105-S56,
  [ADR 0289](docs/adr/0289-operations-hardening-scoping.md)):
  - `scripts/k8s/kind-up.sh`/`kind-down.sh` with `infra/k8s/kind/` (Calico, locally built images, a
    release of the chart with NetworkPolicies on);
  - `scripts/k8s/smoke-check.py`: workloads and migration state, sign-in/upload/download/search
    through the gateway, NetworkPolicies enforced (probe pods inside and outside the release);
  - chart: `keycloak.javaHeapOptions`, `storageService.localVolume.existingClaim` for `local` storage
    targets, startup probes; a chart test comparing every service URL of Compose with the chart.

- **AD/LDAP directory through Keycloak's LDAP federation** (P105-S8,
  [ADR 0284](docs/adr/0284-identity-completion-directory-saml-kerberos-scoping.md)) — auth-service 1.1.0:
  - `/directory-config` with a connection test, „sync now" (full or changed users) and a status; the
    bind password is encrypted (`DMS_DIRECTORY_CREDENTIALS_KEY`) and never shown again; four-eyes
    optional;
  - users sign in with their directory password; AD groups reach the token and the AD group → role
    mapping;
  - an account disabled or deleted in the directory is locked at the next sync (sessions ended,
    `auth.directory.user_locked`) and unlocked when enabled again; nothing is deleted in OG Doc;
  - LDAP addresses: `ldaps://` or StartTLS, internal hosts only when listed
    (`DMS_DIRECTORY_ALLOWED_NETWORKS`);
  - admin-ui page „Verzeichnis (AD/LDAP)"; CLI `dms directory show|set|test|sync|status`;
  - a Samba AD domain controller with seed data in the compose profile `directory`, for testing.
- **Schema migrations applied once** (P105-S54, ADR 0260/0289) — dms-db-base, Helm chart: a migration
  runner with a journal per schema, an advisory lock against replicas starting together, a lock timeout
  instead of a stalled table, and a gate for contract steps; an optional Helm pre-upgrade Job runs the
  migrations before a rollout. Since P105-S55 every service with a database schema uses it: a
  restart no longer waits behind long transactions on its tables, `/healthz` reports the schema state,
  and `python -m <service>.migrate` runs or shows the migrations.
- **Platform rehearsal and operator guide** (P105-S52, ADR 0288) — `scripts/platform/rehearsal.py`
  builds three tenants through the operator's tools and exercises them;
  `docs/operations/mandanten.md` is the guide for running tenants; the admin skill has a recipe for
  tenants and shares across tenants.
- **Evidence of tenant separation** (P105-S51, ADR 0288) — docs, platform scripts, Helm chart,
  fleet-management-service:
  - `docs/security/mandantentrennung.md`: how OG Doc separates tenants per component, its limits, and
    the related IT-Grundschutz modules (no certification claimed);
  - `scripts/platform/isolation-check.py` checks two running tenants across every channel; the results
    for this release are in `docs/security/`;
  - NetworkPolicies of a tenant release allow only the platform's shared components on their ports;
    fleet's tenant bundle switches them on.
- **Tenants with a Keycloak of their own: brokering, guests through SSO** (P105-S50, ADR 0288) —
  auth-service, gateway, fleet-management-service, dms-tenant-identity, user-ui, admin-ui, CLI:
  - people of a tenant with its own Keycloak sign in at the platform's other tenants („Anmelden über
    <Mandant>“), and the platform's people sign in there („Plattform-Konto“), as guests with a share;
    `dms platform tenant broker-apply` sets it up;
  - a share with someone who hasn't signed in through the platform yet waits for that first sign-in;
  - guests can sign in through SSO;
  - on the development platform a tenant can have a Keycloak of its own (fleet's bundle,
    `KEYCLOAK_DEDICATED=true`);
  - a guest sees „Neuer Ordner“ and „Hochladen“ only where they may write, and no trash.
- **Sharing with other tenants in user-ui, „Geteilt aus“, group shares** (P105-S49, ADR 0288) —
  user-ui, auth-service, permission-service, fleet-management-service, CLI:
  - whoever has full access to a folder or case shares it from the folder's menu or the case header,
    choosing the tenant and a person or a group, with „Lesen“ or „Bearbeiten“; the dialog lists and
    revokes the object's shares;
  - guests start on „Für Sie freigegeben“ and see a note that they are guests;
  - the people of the other tenant see „Geteilt aus <Mandant>“ in their own user-ui („Geteilt“), with
    a link; their tenant records each share's receipt and end in its audit trail. The platform
    carries the notices between tenants (`dms platform share-relay` sends them at once);
  - the role „Vollzugriff“ now includes the right to share (`folder.share`), also on running
    installations.
- **Shares with people of other tenants** (P105-S48, ADR 0288) — auth-service, permission-service,
  document-service, CLI:
  - a tenant shares a folder or case with a person of another tenant, by username and email, with
    „Lesen" or „Bearbeiten" (`dms share create|list|revoke`);
  - the guest signs in with their own password and sees only what was shared, not what „everyone"
    may see here; every view and download by a guest is in the audit trail;
  - revoking ends access at once.
- **People in several tenants** (P105-S47, ADR 0288) — auth-service, admin-ui, user-ui, CLI:
  - an admin admits a person of another tenant by username and email (admin-ui „Person aus einem
    anderen Mandanten aufnehmen", `dms user join`); the person keeps their own password;
  - the account menu of user-ui and admin-ui names the current tenant and links to the person's other
    tenants.
- **„Mandanten der Plattform" in admin-ui** (P105-S46, ADR 0288): on „Flottenverwaltung" an operator
  sees the platform's tenants with state, components and people against the quota, creates tenants
  (with the bundle as three downloads, shown once), suspends and resumes them, applies their template
  and sign-in services, and deletes them with a second operator's approval.
- **Tenants in fleet-management** (P105-S45, ADR 0288) — fleet-management-service 1.1.0, CLI, new
  library dms-tenant-identity:
  - `dms platform tenant create` registers a tenant, sets up its Keycloak client and service account
    and hands out its bundle once (Compose env file, Helm values, Kubernetes secrets, setup steps);
  - suspend and resume, its directory and SAML settings and its configuration template applied
    through fleet-management, deletion approved by a second operator;
  - the number of a tenant's people is shown against its quota (not enforced yet).
- **AD/LDAP, SAML and Kerberos for tenants on a shared Keycloak** (P105-S44, ADR 0288) — auth-service:
  - a tenant configures its directory and SAML providers as before, and the platform applies them to
    the shared realm (`scripts/platform/tenant-keycloak.py apply`); until then admin-ui shows „wartet
    auf die Plattform", and afterwards whether it was applied or refused;
  - the people they bring belong to the tenant, and their groups appear only in that tenant;
  - Kerberos is switched for the whole shared realm by the platform.
- **Tenants on a shared Keycloak realm** (P105-S43, ADR 0288) — auth-service, gateway-service,
  dms-auth-client:
  - a person belongs to tenants through `og_tenant`; each installation admits only its tenant's
    people and Fachverfahren clients, and refuses others exactly like a wrong password;
  - each tenant manages only its people, roles (client roles of its own client) and Fachverfahren
    clients, with its own service account instead of the master admin;
  - `scripts/platform/tenant-keycloak.py`; Helm `keycloak.tenant`, `keycloak.clientId` and secrets.
  - Without `KEYCLOAK_TENANT` nothing changes.
- **Tenants on a shared NATS and S3 store** (P105-S42, ADR 0288):
  - NATS with an account per tenant (`infra/nats/platform.conf`, `scripts/platform/tenant-nats.py`);
    in this mode there is no anonymous access, and the platform's own installation connects with a
    user too;
  - a bucket and an S3 user per tenant (`scripts/platform/tenant-s3.sh`);
  - Helm: external NATS (`nats.external.existingSecret`) and storage targets from a secret
    (`storageService.targetsExistingSecret`).
  - **Upgrade note (Helm):** storage-service's `DMS_TARGETS` now comes from a secret
    (`<release>-storage-targets`, generated from `storageService.targets`).
- **Events are no longer lost on a fresh event bus** (dms-eventbus-client 1.1.0): a service that
  starts before the producer of its events waits for the stream and then reads it from the start;
  before, it ignored those events until restarted.
- **Tenants on a shared PostgreSQL** (P105-S41,
  [ADR 0288](docs/adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md)):
  - several OG Doc installations (tenants) can share one PostgreSQL cluster, each with its own database
    and its own roles (`<prefix>svc_<schema>`); no tenant can connect to another's database;
  - `scripts/platform/tenant-postgres.sh` creates a tenant's database and roles on the cluster;
  - Helm: `postgresql.rolePrefix`, `postgresql.external.serviceRoles` and a separate database login for
    Keycloak;
  - development: a second tenant as its own Compose project (`scripts/platform/tenant-up.sh`,
    `infra/platform/`).
  - Existing installations need nothing: without the new settings everything stays as it was.
- **Operator guide for Fachverfahren connections and an end-to-end rehearsal** (P105-S39, ADR 0287):
  - `docs/operations/fachverfahren.md`: what the operator provides, setting up a connection step by step,
    checking it, alert rules on the integration sensors, troubleshooting;
  - `scripts/fachverfahren-rehearsal.py` plays a building-permit case through every channel (FVDaten
    exchange folder and HTTP, REST, webhooks, hand-over, OData) against the simulated Fachverfahren and
    checks the rights boundaries and the audit trail;
  - admin skill recipe 23 „Fachverfahren anbinden" with an evaluation scenario.
- **Connector templates and a simulated Fachverfahren** (P105-S38, ADR 0287):
  - `connectors/templates/` with four runnable examples and German READMEs — a Fachverfahren client
    (sign-in, find or create the Akte, file, version, webhooks with signature check), CMIS with cmislib,
    OData with curl and a CSV export, an xdomea FVDaten sender;
  - compose profile `fachverfahren-sim`: a test Fachverfahren that receives webhooks and hand-overs and
    acknowledges them; `scripts/connector-templates-check.py` runs all templates against an installation.
- **xdomea FVDaten complete for 0601–0613, xdomea hand-over** (P105-S37, ADR 0287) — integration-service,
  dms-xdomea, admin-ui:
  - Fachverfahren also view, edit and print documents (answered with the direct link), write protocol
    entries into the audit trail, search with their own rights and mark objects for deletion (trash,
    with four-eyes approval where configured);
  - every error code OG Doc answers with is explained on the conformity page;
  - hand-over targets of type „xdomea-Abgabe (0401)“ write an xdomea Abgabe package into an exchange
    folder.
- **xdomea FVDaten: Fachverfahren legen an, legen ab und pflegen Metadaten** (P105-S36, ADR 0287) —
  integration-service, dms-xdomea, admin-ui:
  - Fachverfahren send xdomea 4.0.0 FVDaten messages over HTTP or through an exchange folder; OG Doc
    creates Akten, Vorgänge and documents (SGOErstellen, SGOAblegen), adds versions
    (DokumentAktualisieren) and creates, changes, reads and deletes metadata — with the rights of the
    Fachverfahren's connection;
  - answers with receipt (0629) and import confirmation (0630) per object, refuses invalid, repeated and
    not yet supported messages with the standard's codes;
  - admin-ui section „xdomea FVDaten“ with exchange folders and a message log; the conformity page lists
    the FVDaten group.
- **„An Fachverfahren übergeben“** (P105-S35, ADR 0287) — integration-service, user-ui, admin-ui,
  permission-service, case-service, rendering-service:
  - hand a document, a folder's or a case's documents over to a Fachverfahren: as a signed HTTP call
    or into an exchange folder, with original, PDF version and metadata as chosen;
  - for a case, optionally record a change of responsibility;
  - every hand-over is recorded with its status (and the Fachverfahren's reference when it confirms),
    shown with the document and the case, audited, and can be retried;
  - admins set up the targets under „Fachverfahren-Anbindungen“, limited to object types, folders and
    roles; people need the new role „An Fachverfahren übergeben“ (`handover-users`).
- **OData for Excel, Power BI and Fachverfahren** (P105-S34, ADR 0287) — integration-service, new lib
  dms-odata, document-, folder- and case-service, gateway, admin-ui:
  - read folders (`Akten`), documents and cases as OData 4.0 at `/api/integration-service/odata/`, plus
    one table per object type with its attributes as typed columns;
  - filtering, sorting, column selection, counting, paging and the documents of a folder; only what the
    caller may read, row by row;
  - Excel and Power BI sign in with a Fachverfahren connection's id and secret (HTTP Basic); people with
    their own token, and with a password only where the operator allows it;
  - guide `docs/api/odata.md`; the connection's one-time panel in admin-ui names the address.
- **Webhooks for Fachverfahren** (P105-S33, ADR 0287) — new integration-service 1.0.0, plus
  permission-service, folder-service, document-service, auth-service, config-service, admin-ui, CLI:
  - a Fachverfahren connection subscribes to 21 events on documents, folders and cases, optionally
    limited to a folder subtree, an object type or a case; it is notified only about objects it may
    read;
  - signed per „Standard Webhooks“ (secret shown once, rotation with a 24-hour overlap); failed
    deliveries are retried for about 24 hours, the subscription pauses after repeated failure or on
    `410 Gone`, with audit events and monitoring sensors for an alert rule;
  - delivery log with every attempt and redelivery; a test event;
  - admin-ui section „Webhook-Abonnements“ on „Fachverfahren-Anbindungen“; CLI `dms webhook`;
    configuration category `webhook_subscriptions` (by client id, never a secret).
- **CMIS query, ACL and change log** (P105-S32, ADR 0287) — cmis-connector, audit-service,
  permission-service:
  - Fachverfahren search with CMIS QL (conditions, `IN_FOLDER`/`IN_TREE`, full text with `CONTAINS`,
    sorting, paging), read who holds which rights on an object, and follow changes since a token;
  - properties also in the typed form; tested with cmislib and the OpenCMIS TCK, the result is in
    `docs/cmis-conformity.md` (a self-declaration, no certification).
- **CMIS object types and properties** (P105-S31, ADR 0287) — cmis-connector: OG Doc's object types
  appear as CMIS types with their attributes as properties; Fachverfahren create typed folders and
  documents with metadata, change it, check in with it and change many objects at once.
- **CMIS navigation and versions** (P105-S30, ADR 0287) — cmis-connector 1.1.0: subtrees and folder
  trees, parents, paging, the list of checked-out documents, every version of a document with its
  content, check-in without new content, the actions a client may take on an object, and PDF
  renditions.
- **Published API contract** (P105-S29, ADR 0287) — gateway-service and the services:
  - `GET /api/openapi.json` (OpenAPI 3.1) and a readable reference at `/api/docs` list the operations
    Fachverfahren may rely on, marked public or beta;
  - a stability rule (`docs/api/stability.md`): no incompatible change to a public operation within a
    major version, deprecation announced by `Deprecation`/`Sunset` headers at least two minor releases
    ahead;
  - every service reports its own version in its API description.
- **Fachverfahren-Anbindungen** (P105-S28, [ADR 0287](docs/adr/0287-integration-surface-for-fachverfahren-scoping.md)) —
  auth-service, permission-service, gateway-service, config-service, admin-ui, CLI:
  - a Fachverfahren signs in as its own OAuth 2.0 client (client credentials) with a secret shown
    once or a certificate (`private_key_jwt`), created in admin-ui („Fachverfahren-Anbindungen") or with
    `dms integration-client`;
  - it holds only the roles assigned to it: machine clients are not in the „everyone" group;
  - its own rate limit at the gateway; the last sign-in shown; rotate, disable, delete;
  - tools that only speak HTTP Basic (CMIS, WebDAV) sign in with client id and secret;
  - the configuration export carries the clients, never their secrets.
- **Accessibility test environment and self-assessment** (P105-S26, ADR 0286):
  - compose profile `a11y-demo`: demo accounts per role and realistic content (folders, a document with
    versions and an annotation, a review process with a waiting case) for buyers and test bodies;
  - a German test guide (`docs/accessibility/pruefanleitung.md`) and the self-assessment of every WCAG
    criterion per app (`docs/accessibility/selbstbewertung.md`);
  - operator guide `docs/operations/accessibility.md`.
- **admin-ui „Seite suchen"** (P105-S26) — find any admin page by name above the sidebar.
- **Help and accessibility statement in every app** (P105-S25, ADR 0286) — registry-service 1.1.0,
  reviewer-ui, process-designer, office-addin 1.1.0:
  - „Hilfe" (`/hilfe/`) in each of the six apps: its layout, keyboard use, screen readers, display and
    zoom, also as an accessible PDF (`/hilfe.pdf`);
  - „Barrierefreiheit" (`/barrierefreiheit/`): the „Erklärung zur Barrierefreiheit" with the current
    state per app and the operator's contact for reporting barriers and the conciliation body;
  - both open without signing in and are linked under the login form and in the account menu; in the
    Office add-in they open in a plain browser tab too;
  - admin-ui „Barrierefreiheit" (Compliance) for the operator's details; included in the
    configuration export (`accessibility_config`);
  - the Keycloak sign-in page (SSO) is German and titled „Anmeldung bei OG Doc".
- **Accessible PDFs from OG Doc** (P105-S24, ADR 0286) — rendering-service 1.1.0, reporting-service 1.1.0:
  - the export history sheet, the folder export's table of contents, the batch-scan separator sheet,
    PDF reports and form letters are tagged PDFs with headings and table structure, a language and a
    title; documents converted from Office or text files are tagged too;
  - the history sheet, table of contents, page numbers and PDF reports are in German;
  - exports keep the structure of a tagged document together with the history sheet.
- **Process designer without a mouse** (P105-S23, ADR 0286):
  - a second view „Ablauf als Liste" builds and changes a process with the keyboard: add, rename,
    connect, remove steps, open their properties; it changes the same diagram;
  - the BPMN and DMN editors and their properties panel speak German;
  - the palette shows its icons again.
- **Accessibility of the reviewer, migration and Office add-in apps** (P105-S22, ADR 0286):
  - „Zum Inhalt springen" link, page landmarks, the current tab announced as such, a page title naming
    the tab;
  - a clear focus ring; pages fit 320 px; wide tables scroll by keyboard.
- **admin-ui accessibility** (P105-S21, ADR 0286):
  - „Zum Inhalt springen" link, page landmarks, a page title naming the page, a clear focus ring;
  - all pages fit a 320 px wide window without sideways scrolling;
  - wide tables scroll by keyboard;
  - every field has a visible label;
  - larger checkboxes and radio buttons;
  - stronger contrast of the accent colour in all apps.
- **user-ui without a mouse** (P105-S20, ADR 0286):
  - folders can be moved with „Verschieben nach …" in their context menu instead of dragging;
  - annotations (areas, notes, text highlights) and redaction areas can be placed by entering values or
    the text to highlight;
  - the workspace's screen-reader announcements are in the interface language; search results and
    errors are announced.
- **Keyboard and screen-reader basics in user-ui** (P105-S19, ADR 0286):
  - „Zum Inhalt springen" link, page landmarks, a page title naming the current view, and an
    announcement when the view changes;
  - a clear focus ring on every control; animations are turned off when the system asks for reduced
    motion;
  - context menus work with the arrow keys and open with the menu key or Shift+F10.
- **Accessibility groundwork** (P105-S18, [ADR 0286](docs/adr/0286-accessibility-en-301-549-wcag-21-aa-scoping.md))
  — all web apps:
  - `scripts/a11y-check.sh` checks every app in a real browser: WCAG A/AA rules in all three themes,
    reflow at 320 px, 200 % zoom, the keyboard focus order;
  - a criteria catalogue for EN 301 549 / WCAG 2.1 AA (and 2.2) and patterns for building accessible UI;
  - user-ui: every dialog closes on Escape, keeps the keyboard inside and returns focus to where it was
    opened; document tabs close with the Delete key; the panel splitter moves with the arrow keys;
  - stronger colour contrast for status badges in all apps; labelled fields in the report scheduling.
- **xdomea conformity statement, final** (P105-S16, ADR 0285) — archival-service, CLI, docs:
  `docs/xdomea-conformity.md` is no longer a draft, and `GET /xdomea/conformity` / `dms xdomea conformity`
  give it as JSON for buyers' tooling. It is a self-declaration with no certification claim. Also new:
  the operator guide `docs/operations/xdomea-aussonderung.md` and admin-skill recipe 21 „Aussonderung und
  Abgabe".
- **Abgabe confirmations, archive simulator, Aussonderung page and CLI** (P105-S15, ADR 0285) —
  archival-service, admin-ui, CLI:
  - an Abgabe to another authority is recorded, and the recipient's receipt and import confirmation
    (xdomea 0403/0402) are matched to it; an imported Abgabe is confirmed by OG Doc at once;
  - the Abgabe export can produce xdomea 3.1.0 besides 4.0.0;
  - admin-ui page „Aussonderung an das Archiv" and CLI `dms aussonderung …`, `dms abgabe …`;
  - a test archive in the compose profile `archive` answers offers, transfers and Abgaben through the
    exchange folder.
- **Aussonderung to the competent archive** (P105-S14, ADR 0285) — archival-service, folder-service,
  document-service, object-type-service, config-service:
  - with an archive configured, Akten, single documents and circulation folders past their retention are
    offered to the archive (xdomea 0501, or straight away 0503 in the simplified procedure) instead of
    being deleted;
  - they are held while the archive decides; „vernichten" is deleted after the evaluation (0502),
    „archivwürdig" only after the archive confirms the import (0506), each with the archive's decision
    and reference in the deletion register;
  - messages are downloaded and uploaded, or exchanged through a watched folder; xdomea 4.0.0 or 3.1.0;
  - object types can be marked „nicht anbietungspflichtig" and carry an evaluation proposal.
- **xdomea messages for the full Aussonderung and the Abgabe confirmations** (P105-S13,
  [ADR 0285](docs/adr/0285-xdomea-completion-aussonderung-abgabe-conformity-scoping.md)) — dms-xdomea 1.1.0:
  0501–0507 and 0402/0403 (beside 0401) built in xdomea 4.0.0 and 3.1.0, each checked against the official
  schema, and the archive's answers read. They are used by OG Doc's flows from P105-S14.
- **xdomea conformity statement, draft** (`docs/xdomea-conformity.md`) — which messages OG Doc sends and
  receives, in which versions; a self-declaration.
- **Windows sign-in without a password (Kerberos) for directory users** (P105-S11, ADR 0284) —
  auth-service, admin-ui:
  - realm, Keycloak's service principal and keytab on „Verzeichnis (AD/LDAP)";
  - a browser with a valid ticket is signed in without a form; without one, the form appears;
  - shown with a real ticket from the test domain controller.
- **Operator guide „Anbindung an AD/ADFS"** (`docs/operations/ad-adfs.md`); admin skill recipe
  „Verzeichnis, SAML und Windows-Anmeldung".
- **Sign-in through SAML 2.0 identity providers such as ADFS** (P105-S10, ADR 0284) — auth-service,
  user-ui, admin-ui, CLI:
  - identity providers configured from their metadata (URL or XML) on the admin page
    „Anmeldung über SAML" or with `dms saml`; four-eyes optional;
  - „Anmelden über <name>" on the login page; with SSO on and one provider, straight to it;
  - first sign-in links an existing account with the same username or email (switchable), else
    creates one;
  - groups named in the assertion can be taken over as groups and so receive roles through the AD group
    mapping; directory groups stay with the directory;
  - a test identity provider (second Keycloak realm) in the compose profile `saml`.
- **dms-auth-client 1.1.0:** `keycloak_validators` — a realm's internal and public issuer.
- **Directory groups with rights on records** (P105-S9, ADR 0284) — permission-service 1.1.0,
  auth-service:
  - AD/LDAP groups can be mirrored into OG Doc as groups (switch and allow-list on
    „Verzeichnis (AD/LDAP)"), to be granted rights on folders and documents;
  - their members follow the directory: a member who leaves the group in AD, or whose account is
    locked, loses the rights at the next sync; a renamed group keeps its assignments;
  - mirrored groups are read-only in OG Doc and marked in user management;
  - group membership changes are audited (`permission.group.member_added`/`_removed`);
  - CLI `dms group list` shows where a group comes from.
- **dms-common 1.2.0:** `dms_common.outbound` (the outbound address guard, from import-service) and
  `dms_common.secret_box` (AES-GCM for stored secrets).
- **Import from legacy systems** (P105-S2,
  [ADR 0283](docs/adr/0283-third-party-migration-import-service-scoping.md)) — new **import-service 1.0.0**:
  - sources: a mounted file share (allow-listed), a ZIP upload, or files of a local directory;
  - an optional `manifest.csv`/`manifest.json` naming versions, titles, folders, object types,
    attributes and original dates;
  - validate first, then load folders, documents and versions on the starter's behalf, through the
    ordinary virus scan and quotas;
  - an item ledger, so a broken run resumes without duplicates;
  - a reconciliation report (JSON/CSV) with source and target SHA-256 per version;
  - role `domain-admin-import` (permission-service);
  - CLI `dms import start|load|runs|show|items|report|delete`.
- **„Importläufe" in the migration console** (P105-S6, ADR 0283) — migration-console 1.1.0:
  - import runs with live progress, start (file share, ZIP, CMIS; validate, test, production, delta),
    the four-eyes wait, discarding a test run, findings, unmapped principals/types/fields, the
    reconciliation report as CSV;
  - saved mappings and CMIS connections (password write-only, connection test).
- **„Herkunft" in the metadata pane** — user-ui: the legacy system, id, path, original date and author,
  the import run, and the versions' legacy author and date, for imported documents.
- **Search by provenance** — search-service: `source_system`, `original_after`, `original_before`.
- **CMIS connections may reach internal addresses only when listed** (`DMS_CMIS_ALLOWED_NETWORKS`),
  never link-local; no redirects — import-service.
- **Admin skill:** recipe „Migration from a legacy system".

- **Import from CMIS repositories** (P105-S5, ADR 0283) — import-service:
  - Browser Binding (CMIS 1.1) and AtomPub (1.0/1.1), through saved connections whose password is
    stored encrypted and never shown again (`DMS_IMPORT_CREDENTIALS_KEY`), with a connection test;
  - every version of a document with its author, date and check-in comment; the repository's ACLs as
    rights for the mapping; its object types and properties for type and attribute rules;
  - the content is fetched once while scanning, so a run resumes without the repository;
  - delta runs read the repository's change log, or compare the whole tree (`cmis_delta: compare`);
  - CLI `dms import connection …` and `dms import start --cmis`.
- **Import of xdomea packages** (P105-S4, ADR 0283) — import-service:
  - many packages per run, of xdomea 3.0.0, 3.1.0 and 4.0.0, as ZIPs or unpacked;
  - Akte, Vorgang and Teilvorgang become folders, documents keep their whole version history with the
    original author and date per version;
  - the xdomea `Typ` and metadata (Kennzeichen, Betreff, dates) available to the mapping;
  - a package that isn't valid against its schema is refused in validation;
  - a later Abgabe of the same records works as a delta run.
- **`dms-xdomea` 1.0.0** (new library): the official schemas of xdomea 3.0.0, 3.1.0 and 4.0.0, validation,
  a reader for the whole record tree, package helpers; shared by archival-service and import-service.
- **The xdomea single-package import accepts 3.0.0 and 3.1.0** beside 4.0.0 — archival-service.
- **Import: mapping, rights, test runs, four-eyes, delta runs** (P105-S3, ADR 0283) — import-service:
  - saved mappings (`/mappings`): legacy users and groups → OG Doc users and groups, legacy rights →
    roles, type rules by value or path, attribute rules with date/Ja-Nein/list/number/code conversions;
  - rights from `rights.csv` or the manifest, granted as role assignments after each record is loaded;
    unmapped principals reported, not errors;
  - test runs into a folder of their own, discarded completely (no trash, no deletion register) unless
    a record is held, archived or changed since;
  - four-eyes for a production start (`import.run.production`);
  - delta runs that add only new documents and missing versions;
  - the report adds rights, what stayed unmapped, expired retention, delta counts and throughput;
  - CLI `dms import start --mode/--mapping/--delta-of`, `load --test`, `discard`, `mapping …`.
- **Access roles „Lesen", „Bearbeiten", „Vollzugriff"** for folders and documents — permission-service.
- **Retention of imported records counts from the original date** (an already expired period becomes the
  import plus 90 days); test records keep none; `POST /documents/import-discard` — document-service.
- **`POST /folders/import-discard`** for an import test run's folders — folder-service 1.1.0.
- **Discarded import records leave the search index** — search-service 1.0.2.
- **Provenance of imported records** — document-service 1.1.0:
  - `provenance` on documents and versions (legacy system, source id, original date and author);
  - kept beside `created_at`/`created_by`, never over them;
  - only import-service may set it.
- **Audit of import runs** (`import.>`) — audit-service 1.0.2.
- **`import-service` as a service principal** — dms-common 1.1.1.
- **Evidence-preserving storage through a TR-ESOR middleware, the connection** (P104-S1,
  [ADR 0279](docs/adr/0279-tr-esor-preservation-scoping.md)) — archival-service 1.1.0:
  - S.4 1.3 client over SOAP with mutual TLS;
  - XAIP builder: the version's file, its PDF/A view, XDOMEA/Dublin Core/OG Doc metadata;
  - the official BSI 1.3 schemas, vendored and used for validation offline;
  - admin settings with an encrypted client key and a connection test;
  - manual submission of a document version by API, kept as a preservation record;
  - a mock middleware for tests and live checks.
- **Role `domain-admin-preservation`** (`admin.preservation`, `preservation.submit`) — permission-service
  1.1.0.
- **Evidence-preserving storage, the lifecycle** (P104-S2, ADR 0279):
  - **object-type-service 1.1.0:** per document type, `preservation` (`off`, `on_registration`,
    `on_close`, `manual`).
  - **archival-service:**
    - a queue fed by `document.registered`, `case.closed` and `document.version.created`, and worked
      off every minute;
    - later versions go as DXAIP, with detached signatures, validation reports and OG Doc signatures
      in the credentials section;
    - retries with backoff, and a manual retry;
    - deletion in the middleware when OG Doc deletes for good;
    - sensors `archival.preservation.records`/`.overdue`;
    - events `archival.preservation.*` on its own stream `archival`.
  - **document-service 1.1.0:** the deletion register notes the middleware's answer
    (`preservation_note`).
  - **config-service 1.1.0:** carries the mode.
  - **audit-service 1.0.2:** subscribes `archival.>`.
  - **admin-ui 1.1.0:** page „Beweiswerterhaltung" and the mode in the object-type editor.
  - **CLI 1.1.0:** `dms preservation …`.
  - **monitoring-defaults package 1.5.0:** two rules.
- **Evidence-preserving storage, the evidence** (P104-S3, ADR 0279):
  - **archival-service:**
    - evidence records fetched after submission and every `evidence_check_days` (default 90), checked
      (the middleware's copy against the recorded hash, then `Verify`), kept with their renewals;
    - `preserved` once checked;
    - download, history and "check now" APIs;
    - restoring a version from the middleware when OG Doc's copy is missing or damaged, also as the
      fallback of the archive retrieval;
    - XDOMEA/XJustiz exports carry the evidence under `beweiswerterhaltung/`;
    - sensor label `verify_failed`.
  - **user-ui 1.1.0:** panel „Beweiswerterhaltung (TR-ESOR)" with download, check and submission.
  - **admin-ui:** check interval and check results.
  - **CLI:** `dms preservation check|evidence|restore`, `set --evidence-check-days`.
  - **monitoring-defaults:** rule „Beweisnachweis ungültig".
  - **Skill:** recipe 18 (TR-ESOR).

### Changed

- **Upgrade step for the new reorg-service** (P105-S61): an existing database needs the role
  `svc_reorg` and the schema `reorg` once (the init script only runs on a fresh cluster):
  `CREATE ROLE svc_reorg LOGIN PASSWORD '…'; GRANT CONNECT, CREATE ON DATABASE dms TO svc_reorg;
  CREATE SCHEMA IF NOT EXISTS reorg AUTHORIZATION svc_reorg;` (`POSTGRES_PASSWORD_REORG`).

- **Upgrade note for the storage encryption** (P105-S58): Compose now encrypts new objects with a
  fixed development key; a real installation sets `STORAGE_ENCRYPTION_KEYS` and
  `STORAGE_ENCRYPTION_CURRENT_KEY` (or the chart's `storageService.encryption`) and **backs the keys up
  separately** - without them the documents can't be read. Migration step `storage-0002` adds
  `object_copy.encryption_key_id`.

- **One ServiceAccount per component in the chart** (P105-S57): pods no longer run as the namespace's
  `default` account, and only plugin-orchestration-service (and Alloy) get an API token. An operator who
  granted Kubernetes rights to `default` for plugin-orchestration-service binds them to
  `<release>-dms-plugin-orchestration-service` instead.

- **Chart defaults from the first real install** (P105-S56): storage-service's default target is the
  bundled MinIO alone (`primary-s3`), since the former `local` target had no volume; a `local` target
  needs `storageService.localVolume.existingClaim`, and the chart refuses one without it. Service
  memory baseline 192 Mi request / 512 Mi limit (was 128/256), Keycloak 1 Gi / 2 Gi. An installation
  that sets its own `storageService.targets` is unaffected.

- **Upgrade step for the new integration-service** (P105-S33): an existing database needs the role
  `svc_integration` and the schema `integration` once (the init script only runs on a fresh cluster):
  `CREATE ROLE svc_integration LOGIN PASSWORD '…'; GRANT CONNECT, CREATE ON DATABASE dms TO
  svc_integration; CREATE SCHEMA IF NOT EXISTS integration AUTHORIZATION svc_integration;`
  Set `DMS_INTEGRATION_SECRETS_KEY` (base64 of 32 bytes) and, for targets in private networks,
  `DMS_INTEGRATION_ALLOWED_NETWORKS`.
- **Document reads by integration-service leave no view trace** (P105-S33) — document-service: its
  lookups for webhook scopes aren't views by a person.
- **Sender of xdomea and XJustiz exports** (P105-S16) — archival-service: an Abgabe names the own
  authority configured for the Aussonderung as sender, or „OG Doc", instead of a fixed „DMS"; the
  product attributes say „OG Doc".

### Fixed

- **Adding a document with an empty id to an Umlaufmappe** (P109-S7, case-service): refused with `422`
  instead of failing with `500`.

- **contact-service in Helm and tenant installations** (P108-S8): the chart's database role script,
  CloudNativePG's roles and the tenant bundles now include contact-service, and tenants get its port.

- **Debian packages are compared by their source version** (P107-S5, monitoring-service, dms-common):
  a binary versioned apart from its source package (a binNMU `+b1`, or a separate binary version) was
  compared by its own version against records that give source versions.

- **config-service's default audit-service address** (P107-S3): port 8012 instead of 8002. Compose and
  Helm set the right address; only a run outside the containers was affected.

- **A failed rendition was retried by the wrong renderer** (P107-S1, rendering-service): the retry took
  the first renderer of the type (Word), also for slides, spreadsheets and e-invoices.

- **The gateway answered 500 while Redis was unavailable** (P106-S5c, gateway-service): its rate
  limiter fails open now and logs it.

- **Services stayed down after a short database or NATS outage** (P106-S5, [ADR 0290](docs/adr/0290-fault-tolerance-and-kubernetes-hardening.md);
  dms-db-base, dms-eventbus-client, every service): a service that couldn't reach them at start-up
  exited, and Kubernetes' restart back-off kept it down for minutes. Now it waits up to 240 s
  (`DMS_DB_STARTUP_WAIT_SECONDS`, `DMS_NATS_STARTUP_WAIT_SECONDS`), and an established NATS
  connection reconnects without a limit (it gave up after about two minutes).

- **registry-service's fleet paths were always closed** (P106-S4): it never got
  `DMS_FLEET_AGENT_API_KEY` in Compose or Helm, so the fleet overview couldn't read replica health.

- **audit-service lost its deletion ledger on every pod restart on Kubernetes** (P106-S3, chart):
  services can carry volumes now (`persistence`, `extraVolumes`, `extraVolumeMounts`). audit-service's
  ledger, import-service's workspace and integration-service's exchange folders get claims, kept on
  uninstall.

- **The storage CronJobs failed in a database failover** (P106-S2, [ADR 0290](docs/adr/0290-fault-tolerance-and-kubernetes-hardening.md);
  storage-service, chart): the trigger calls retry refused connections, timeouts and 5xx during their
  first 90 s (`storageCronJob.retry`), and the fixity sweep and replication queue commit per object,
  so an interrupted batch keeps its progress.

- **Transient faults answered 500** (P106-S1, [ADR 0290](docs/adr/0290-fault-tolerance-and-kubernetes-hardening.md);
  dms-common, dms-db-base 1.1.0, dms-permission-client 1.0.1, every service):
  - a timed-out or refused upstream, an upstream's own 502/503/504, and a lost or unreachable database
    now answer `503` with `Retry-After`;
  - the database connect gives up after 10 s and a statement after 60 s
    (`DMS_DB_CONNECT_TIMEOUT_SECONDS`, `DMS_DB_COMMAND_TIMEOUT_SECONDS`), where before a killed
    primary left statements hanging for minutes;
  - permission checks wait 10 s, not 30 s.

- **A rolling update could fail single requests** (P105-S64, found in the kind rehearsal; gateway-service
  1.1.1, chart): 3 of 445 requests failed while the services were replaced, since the gateway's
  5-second instance cache still named pods that were shutting down. The gateway now forgets the cache
  and retries once on another instance after a refused connection, or after an error the mesh's proxy
  produced itself (idempotent methods only). The chart gives every container a 5-second `preStop` pause
  (`shutdown.preStopSeconds`), and Linkerd's proxy outlives it.

- **`scripts/k8s/kind-up.sh` left an existing release on old images** (P105-S62): rebuilt images keep
  their tag, so pods weren't replaced; the OG Doc deployments are now restarted after loading images.

- **Every S3 call of storage-service was slow** (P105-S59) — `S3Backend` created a new client per
  call (~7 ms CPU each); it now keeps one: a small write 9.4 → 2.5 ms, a read 6.9 → 0.9 ms, and
  concurrent calls overlap.

- **gateway-service after a Redis restart** (P105-S57): the first request through each pooled
  connection answered 500; the rate limiter now replaces a dead connection and retries.
- **Tenant bundle** (P105-S57) — fleet-management-service: the shared Keycloak is also reachable on its
  HTTPS port 8443.

- **Services and the chart on a real cluster** (P105-S56):
  - all service images start with `uv run --frozen --no-sync`; plain `uv run` re-synced at every start
    and fetched its build backend from PyPI;
  - Keycloak on Kubernetes was killed at its memory limit (heap at 70 % of the limit);
  - the chart lacked service URLs for 15 services (e.g. ocr-service → workflow-service) and the
    monitoring-service URL for all of them;
  - ocr-service 1.0.1 crashed in a loop on an installation without a licence (workflow-service
    read-only); it now starts without the review workflow and registers it once writes are allowed;
  - the pre-upgrade migration Job used the image's system Python.

- **A suspended tenant's people could still be guests elsewhere** (P105-S52) — auth-service,
  fleet-management-service: suspending a tenant now also stops its people's guest access at other
  tenants.
- **folder-service could exit at start-up on a freshly started installation** (P105-S52) — it now
  waits for permission-service instead of giving up at the first refused connection.
- **An invalid configuration document answered 500** (P105-S52) — config-service: now `422` with the
  validation errors.
- **Password reset for an unknown person answered 500** (P105-S51) — auth-service on a shared
  realm: now `404`, as for another tenant's person.
- **Long context menus ran off a phone's screen** (P105-S49) — user-ui: a menu stays inside the
  viewport and scrolls, so a folder's last entries can be reached at 390 px.
- **A tenant from fleet-management started its UIs against the platform's gateway** (P105-S49) —
  fleet-management-service: the Compose bundle now carries the UIs' gateway address and the gateway's
  allowed origins.
- **Filing into a folder without access answered 500** (P105-S48) — document-service: filing into or
  moving to a folder the caller may not read now answers `403` „Kein Zugriff auf den Zielordner".
- **Helm: config-service without document- and folder-service addresses** (P105-S33) — the chart
  didn't pass them, so the categories `deletion_reason_catalogs` and `export_config` failed on
  Kubernetes; the chart also lacked an `existingSecret` entry for import-service's database password.
- **CMIS details found by standard clients** (P105-S32) — cmis-connector: a document in the trash
  could still be read by its id; the list of checked-out documents had the wrong shape for standard
  clients; a newly created folder could be refused for a moment; the change log started at the
  very first audit event; text content came with an added character set; repository
  addresses pointed at internal hosts; some answers lacked the requested allowable actions; property
  and type definitions differed from CMIS 1.1 in a few flags.
- **Rights through CMIS and WebDAV** (P105-S30) — cmis-connector, webdav-connector: signed-in
  clients were checked under their username instead of their account id. A person's own role
  assignments and team areas didn't count there, and a Fachverfahren connection got the open default
  rights; now every right applies as in the apps. Refusals answer as CMIS errors instead of a server
  error.

- **Input field borders hard to see** (P105-S26) — all six apps: text fields, selects and text areas
  now show their border with enough contrast (WCAG 1.4.11).

- **Dead link in the help PDFs** (P105-S26) — the link to the „Barrierefreiheit" page pointed nowhere
  inside the PDF; the PDF keeps the text.

- **Page titles reset to the app name** (P105-S25) — user-ui, admin-ui, reviewer-ui,
  migration-console, process-designer: the titles naming the page or view (since P105-S19) were put
  back to the bare app name right after loading; they stay now.

- **Test runs broken by the accessibility tool's folder** (P105-S24) — the Node tool `tools/a11y-check`
  (P105-S18) matched the uv workspace's `tools/*` glob and made `uv sync` and `scripts/run-tests.sh`
  fail; it is excluded now.

- **Aussonderung messages in the exchange folder with manual transport** (P105-S15) — archival-service:
  outgoing messages were also written to the exchange folder's `ausgang/` when the transport was set to
  download/upload; now only with the exchange folder as transport.

- **SSO sign-in failed in the compose stack** — gateway-service, auth-service: tokens from the browser
  redirect carry Keycloak's public address as issuer and were refused („Unbekannter Issuer"); and the
  login page couldn't read `GET /sso-config` without a token, so it never started SSO. Both are
  accepted and public now.
- **A disabled account stayed in a teamspace bound to its Keycloak group** — auth-service:
  `GET /groups/{name}/members` leaves disabled accounts out.
- **The Kerberos user federation was attached to no realm** — auth-service: its component was parented by
  the realm's name instead of its id.
- **`POST /resources` answered 500** when a structure event registered the same node at the same
  moment; it now answers with the existing node — permission-service.

### Security

- **Development tooling of the frontends** (P107-S5): vitest 5 with vite 7 and the non-breaking fixes in
  all six apps close the `npm audit` findings of the build and test tools (none was in an image).
  Playwright stays at 1.48.0, matching the cached browser build; its finding concerns only browser
  downloads.

- **Deletion registers and the installation's topology were readable by every signed-in user**
  (P106-S3, [ADR 0290](docs/adr/0290-fault-tolerance-and-kubernetes-hardening.md)): `GET
  /deletion-register` of document-, folder- and case-service now needs deletion or retention
  administration. registry-service's `/instances` and `/replicas`, read through the gateway, need
  `admin.monitoring`. admin-ui hides both pages without the capability.

## [1.0.1] — 2026-11-30

Security release: every vulnerability OG Doc's own scan (ADR 0272, online via OSV) reported as fixable is
closed. 327 vulnerability ids closed, 0 fixable left. Before: 654 vulnerabilities, 340 fixable; after: 327,
all without a fix in their distribution.

### Security

- **Python:**
  - Pillow 13.0.0;
  - cryptography 50.0.2;
  - pypdf 6.21.4 (held below 7);
  - soupsieve 4.1.3;
  - oauthlib 4.0.1;
  - aiohttp 3.14.5, multidict 6.9.1, urllib3 2.8.0, certifi 2026.11.20;
  - the OpenTelemetry family 1.45.2/0.66b2.

  The floors of direct dependencies are raised to the fixed versions.
- **python-jose replaced by PyJWT 2.15.1** in dms-auth-client, auth-service, license-service and
  license-tool. This removes python-jose (CVE-2024-33663, no fix upstream) and with it ecdsa
  (CVE-2024-23342, won't be fixed), rsa and pyasn1. Neither was exploitable in OG Doc (algorithms are
  fixed server-side), but both packages are unmaintained.
- **Frontends:**
  - next 15.5.29;
  - via npm overrides: postcss ^8.5.28, sharp ^0.35.5 (unused by the static export), source-map-js
    ^1.2.2.
- **Images:**
  - frontends on `nginx:1.30-alpine` (nginx 1.30.8, Alpine 3.24; 1.27/1.28/1.29 carry 2026 nginx
    advisories);
  - every image upgrades its distribution packages at build time and is built with `--pull`.
- **Closed vulnerability ids by package:**
- **Python packages:**
  - `aiohttp`: CVE-2026-111063, CVE-2026-111064, CVE-2026-111065, CVE-2026-111066, CVE-2026-111748, CVE-2026-111749, CVE-2026-111750, CVE-2026-123817, CVE-2026-128124, CVE-2026-128125, CVE-2026-128126, CVE-2026-128127, CVE-2026-128128, CVE-2026-128129, CVE-2026-128130, CVE-2026-128131, CVE-2026-128132
  - `certifi`: GHSA-6q48-6c7w-9gw2
  - `cryptography`: CVE-2026-69247
  - `ecdsa`: CVE-2024-23342
  - `multidict`: CVE-2026-104874
  - `oauthlib`: CVE-2026-118669, CVE-2026-49264, CVE-2026-49265, CVE-2026-49272
  - `opentelemetry-api`: CVE-2026-114603, CVE-2026-126360
  - `pillow`: CVE-2026-112390, CVE-2026-112391, CVE-2026-112392, CVE-2026-112393, CVE-2026-112394, CVE-2026-112395, CVE-2026-112396, CVE-2026-112397, CVE-2026-112398, CVE-2026-112399, CVE-2026-112400, CVE-2026-112401, CVE-2026-112402, CVE-2026-112403, CVE-2026-112404, CVE-2026-112405, CVE-2026-112406, CVE-2026-112891, CVE-2026-112892, CVE-2026-112893, CVE-2026-112894, CVE-2026-112895, CVE-2026-112896, CVE-2026-112897, CVE-2026-112898, CVE-2026-112899, CVE-2026-112900, CVE-2026-112901, CVE-2026-112902, CVE-2026-114501, CVE-2026-128066, CVE-2026-128067, CVE-2026-96636, CVE-2026-96637, CVE-2026-96638, CVE-2026-96639, CVE-2026-96640, CVE-2026-96641, CVE-2026-96642, CVE-2026-96643, CVE-2026-96644, CVE-2026-96778, GHSA-78g4-xqwv-q3g8
  - `pyasn1`: CVE-2026-119194, CVE-2026-119195, CVE-2026-119196, CVE-2026-119197
  - `pypdf`: CVE-2026-102993, CVE-2026-102994, CVE-2026-102995, CVE-2026-102996, CVE-2026-102997, CVE-2026-102998, CVE-2026-102999, CVE-2026-103000, CVE-2026-113786, CVE-2026-113789, CVE-2026-113790, CVE-2026-113791, CVE-2026-113792, CVE-2026-113793, CVE-2026-113794, CVE-2026-113795, CVE-2026-115572, CVE-2026-115580, CVE-2026-115585, CVE-2026-119203, CVE-2026-119204, CVE-2026-119205, CVE-2026-119206, CVE-2026-119207, CVE-2026-119208, CVE-2026-119209, CVE-2026-71852, CVE-2026-71870, CVE-2026-82398, CVE-2026-84309, CVE-2026-84310, CVE-2026-84311
  - `python-jose`: CVE-2024-33663
  - `soupsieve`: CVE-2026-126190, CVE-2026-126191, CVE-2026-126192, CVE-2026-126193
  - `urllib3`: CVE-2026-97687, CVE-2026-97688, CVE-2026-97689
- **npm packages (frontends):**
  - `next`: CVE-2026-119346, CVE-2026-119347, CVE-2026-119348, CVE-2026-75604, CVE-2026-94482, CVE-2026-94484, CVE-2026-94543, GHSA-2464-fhr4-w9xw, GHSA-2xp9-vwfh-vxw4
  - `postcss`: CVE-2026-41305, CVE-2026-45623, CVE-2026-69153, CVE-2026-73646
  - `sharp`: CVE-2026-114111, CVE-2026-114112, CVE-2026-114113
  - `source-map-js`: CVE-2026-93749
- **Alpine packages (frontend images):**
  - `brotli-libs`: CVE-2026-111497
  - `busybox`: CVE-2024-58251, CVE-2025-46394
  - `busybox-binsh`: CVE-2024-58251, CVE-2025-46394
  - `c-ares`: CVE-2025-62408, CVE-2026-33630
  - `curl`: CVE-2025-10148, CVE-2025-13034, CVE-2025-14524, CVE-2025-14819, CVE-2025-4947, CVE-2025-5025, CVE-2026-1965, CVE-2026-3783, CVE-2026-3784, CVE-2026-4873, CVE-2026-5545, CVE-2026-5773, CVE-2026-6253, CVE-2026-6276, CVE-2026-6429, CVE-2026-7168, CVE-2026-8286
  - `libcrypto3`: CVE-2025-15467, CVE-2025-15468, CVE-2025-66199, CVE-2025-68160, CVE-2025-69418, CVE-2025-69419, CVE-2025-69420, CVE-2025-69421, CVE-2025-9230, CVE-2025-9231, CVE-2025-9232, CVE-2026-14456, CVE-2026-22795, CVE-2026-22796, CVE-2026-28387, CVE-2026-34180, CVE-2026-34183, CVE-2026-35189, CVE-2026-42768
  - `libcurl`: CVE-2025-10148, CVE-2025-13034, CVE-2025-14524, CVE-2025-14819, CVE-2025-4947, CVE-2025-5025, CVE-2026-1965, CVE-2026-3783, CVE-2026-3784, CVE-2026-4873, CVE-2026-5545, CVE-2026-5773, CVE-2026-6253, CVE-2026-6276, CVE-2026-6429, CVE-2026-7168, CVE-2026-8286
  - `libexpat`: CVE-2025-59375, CVE-2026-102633, CVE-2026-24515, CVE-2026-25210, CVE-2026-32776, CVE-2026-32777, CVE-2026-32778, CVE-2026-41080, CVE-2026-45186, CVE-2026-50219, CVE-2026-56131, CVE-2026-56132, CVE-2026-56403, CVE-2026-56404, CVE-2026-56405, CVE-2026-56406, CVE-2026-56407, CVE-2026-56408, CVE-2026-56409, CVE-2026-56410, CVE-2026-56411, CVE-2026-56412, CVE-2026-76641
  - `libpng`: CVE-2025-64505, CVE-2025-64506, CVE-2025-64720, CVE-2025-65018, CVE-2025-66293, CVE-2026-22801, CVE-2026-25646, CVE-2026-33416, CVE-2026-33636, CVE-2026-34757, CVE-2026-40930
  - `libssl3`: CVE-2025-15467, CVE-2025-15468, CVE-2025-66199, CVE-2025-68160, CVE-2025-69418, CVE-2025-69419, CVE-2025-69420, CVE-2025-69421, CVE-2025-9230, CVE-2025-9231, CVE-2025-9232, CVE-2026-14456, CVE-2026-22795, CVE-2026-22796, CVE-2026-28387, CVE-2026-34180, CVE-2026-34183, CVE-2026-35189, CVE-2026-42768
  - `libxml2`: CVE-2025-32414, CVE-2025-32415, CVE-2025-49794, CVE-2025-49795, CVE-2025-49796, CVE-2025-6021, CVE-2025-6170, CVE-2026-0989, CVE-2026-0990, CVE-2026-0992, CVE-2026-1757, CVE-2026-6732, CVE-2026-86137, CVE-2026-86139
  - `libxpm`: CVE-2026-4367
  - `libxslt`: CVE-2026-125350, CVE-2026-87636, CVE-2026-9947
  - `musl`: CVE-2026-107891, CVE-2026-40200, CVE-2026-6042
  - `musl-utils`: CVE-2026-107891, CVE-2026-40200, CVE-2026-6042
  - `nghttp2-libs`: CVE-2026-27135
  - `pcre2`: CVE-2026-103111, CVE-2026-86145, CVE-2026-89156, CVE-2026-89157, CVE-2026-89158, CVE-2026-89160, CVE-2026-89161
  - `ssl_client`: CVE-2024-58251, CVE-2025-46394
  - `tiff`: CVE-2025-8961, CVE-2025-9165, CVE-2026-4775
  - `xz-libs`: CVE-2026-34743
  - `zlib`: CVE-2026-22184, CVE-2026-27171, CVE-2026-4738
- **Debian packages (service images):**
  - `apt`: CVE-2026-109518
  - `ca-certificates`: DSA-6572-1
  - `gzip`: CVE-2026-41991, CVE-2026-41992
  - `libapt-pkg7.0`: CVE-2026-109518
  - `libblkid1`: CVE-2025-14104, CVE-2026-13595, CVE-2026-53615
  - `libbrotli1`: CVE-2026-111497
  - `libc-bin`: CVE-2026-18374, CVE-2026-19499, CVE-2026-19542, CVE-2026-4046, CVE-2026-4437, CVE-2026-4438, CVE-2026-5435, CVE-2026-5450, CVE-2026-5928, CVE-2026-6238, CVE-2026-6368, CVE-2026-6791, CVE-2026-77117, CVE-2026-80489, CVE-2026-8674, CVE-2026-86805, CVE-2026-89092, CVE-2026-95818, CVE-2026-97399
  - `libc6`: CVE-2026-18374, CVE-2026-19499, CVE-2026-19542, CVE-2026-4046, CVE-2026-4437, CVE-2026-4438, CVE-2026-5435, CVE-2026-5450, CVE-2026-5928, CVE-2026-6238, CVE-2026-6368, CVE-2026-6791, CVE-2026-77117, CVE-2026-80489, CVE-2026-8674, CVE-2026-86805, CVE-2026-89092, CVE-2026-95818, CVE-2026-97399
  - `libcap2`: CVE-2026-4878
  - `libcurl3t64-gnutls`: CVE-2026-8286
  - `libcurl4t64`: CVE-2026-8286
  - `libeot0`: CVE-2026-132998
  - `libexpat1`: CVE-2026-102633, CVE-2026-72522
  - `libfreetype6`: CVE-2026-95512
  - `libglib2.0-0t64`: CVE-2026-15588, CVE-2026-16118, CVE-2026-58010, CVE-2026-58011, CVE-2026-58012, CVE-2026-58013, CVE-2026-58014, CVE-2026-58015, CVE-2026-58016
  - `libgpgme11t64`: CVE-2026-129975
  - `libgpgmepp6t64`: CVE-2026-129975
  - `libgssapi-krb5-2`: CVE-2026-107364
  - `libgstreamer-plugins-base1.0-0`: CVE-2026-18297
  - `libk5crypto3`: CVE-2026-107364
  - `libkrb5-3`: CVE-2026-107364
  - `libkrb5support0`: CVE-2026-107364
  - `liblastlog2-2`: CVE-2025-14104, CVE-2026-13595, CVE-2026-53615
  - `liblzma5`: CVE-2026-34743, DSA-6549-1
  - `libmount1`: CVE-2025-14104, CVE-2026-13595, CVE-2026-53615
  - `libnghttp2-14`: CVE-2026-58055
  - `libnss3`: DSA-6599-1
  - `libpcre2-8-0`: CVE-2026-103111, CVE-2026-86145, CVE-2026-89156, CVE-2026-89157, CVE-2026-89158, CVE-2026-89160, CVE-2026-89161, CVE-2026-89162
  - `libpng16-16t64`: CVE-2026-46675
  - `libreoffice-base-core`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libreoffice-calc`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libreoffice-common`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libreoffice-core`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libreoffice-draw`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libreoffice-impress`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libreoffice-style-colibre`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libreoffice-uiconfig-calc`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libreoffice-uiconfig-common`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libreoffice-uiconfig-draw`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libreoffice-uiconfig-impress`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libreoffice-uiconfig-writer`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libreoffice-writer`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libsmartcols1`: CVE-2025-14104, CVE-2026-13595, CVE-2026-53615
  - `libsqlite3-0`: CVE-2026-11822, CVE-2026-11824
  - `libssh2-1t64`: CVE-2026-58050, CVE-2026-58051, CVE-2026-66032, CVE-2026-66033, CVE-2026-66034, CVE-2026-66035
  - `libssl3t64`: CVE-2026-14456, CVE-2026-2673, CVE-2026-28387, CVE-2026-34180, CVE-2026-34181, CVE-2026-34183, CVE-2026-35189, CVE-2026-42764, CVE-2026-42767, CVE-2026-42768, CVE-2026-42769
  - `libsystemd0`: CVE-2026-29111, CVE-2026-40225, CVE-2026-40226, CVE-2026-4105
  - `libudev1`: CVE-2026-29111, CVE-2026-40225, CVE-2026-40226, CVE-2026-4105
  - `libuno-cppu3t64`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libuno-cppuhelpergcc3-3t64`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libuno-purpenvhelpergcc3-3t64`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libuno-sal3t64`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libuno-salhelpergcc3-3t64`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `libuuid1`: CVE-2025-14104, CVE-2026-13595, CVE-2026-53615
  - `libvisio-0.1-1`: CVE-2026-106535
  - `libzstd1`: CVE-2026-124851
  - `login.defs`: CVE-2026-135901
  - `mount`: CVE-2025-14104, CVE-2026-13595, CVE-2026-53615
  - `openssl`: CVE-2026-14456, CVE-2026-2673, CVE-2026-28387, CVE-2026-34180, CVE-2026-34181, CVE-2026-34183, CVE-2026-35189, CVE-2026-42764, CVE-2026-42767, CVE-2026-42768, CVE-2026-42769
  - `openssl-provider-legacy`: CVE-2026-14456, CVE-2026-2673, CVE-2026-28387, CVE-2026-34180, CVE-2026-34181, CVE-2026-34183, CVE-2026-35189, CVE-2026-42764, CVE-2026-42767, CVE-2026-42768, CVE-2026-42769
  - `passwd`: CVE-2026-135901
  - `perl-base`: CVE-2025-15649, CVE-2026-12087, CVE-2026-13221, CVE-2026-19487, CVE-2026-42496, CVE-2026-42497, CVE-2026-48959, CVE-2026-48961, CVE-2026-48962, CVE-2026-57432, CVE-2026-57433, CVE-2026-7010, CVE-2026-7017, CVE-2026-8376
  - `sed`: CVE-2026-5958
  - `uno-libs-private`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `ure`: CVE-2024-12426, CVE-2026-101351, CVE-2026-76181
  - `util-linux`: CVE-2025-14104, CVE-2026-13595, CVE-2026-53615
  - `zlib1g`: CVE-2026-27171

### Changed

- **Versioning** (ADR 0282): SemVer per component plus a product version.
  - `scripts/versions.py` with `list`, `bump`, `release` and `check`.
  - Release manifests under `releases/`.
  - The Helm chart's version and image tags follow the release.
- **Version reporting:** services report their real version (from the package) to the registry, in
  CMIS `productVersion` and in each image's CycloneDX file (`metadata.component.version`).
- **dms-common 1.1.0:** `dms_common.version.component_version()`.

### Fixed

- **Frontend inventory:** the components file of the frontend images described a separate, older nginx
  image instead of the one that ships. Both now come from one runtime stage.

### Known, without a fix

- 327 vulnerabilities in Debian 13 packages of the service images, for which
  Debian has no fixed version yet: 12 critical, 106 high,
  132 medium, 24 low, 53 unrated. They
  are picked up by the next image build once Debian publishes fixes; the daily scan reports them.
- Development-only findings of `npm audit` (vite, vitest, playwright as next's optional peer) are not in
  any image; they are a follow-up. *(Closed in P107-S5 except Playwright.)*

## [1.0.0] — 2026-11-30

The state before P103-S4, written down as the first product version (baseline for the scheme of ADR 0282;
53 components, `releases/1.0.0.json`).
