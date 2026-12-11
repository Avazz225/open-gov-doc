# tools/cli — DMS CLI

**Responsibility:** Full command-line tool (6.2) — a client against the API gateway
(3.5), conceptually modeled on `oc` (OpenShift). Every call goes through the same
`/api/{service_type}/{path}` route with a bearer token as the web UIs (`apps/admin-ui`,
`apps/user-ui`), so the CLI respects the same permissions/protection levels (RBAC,
scope locks, four-eyes, emergency shutdown) with no bypass path of its own.

**Concept reference:** 6.2
**Not a service** — no own Postgres schema, no `main.py`/FastAPI, no entry in
`infra/docker-compose.yml` (see "Docker" below). Lives under `tools/cli/` instead of
`services/<name>/`, the same rationale as `apps/*` in `docs/service-template.md`: no
backend service, different tooling conventions.

## Scope decision (P8-S3)

Concept 6.2 lists a broad feature set (configuration import/export, query & trace
console, migration/transfer operations, object types/constraints/workflows,
registry/plugin orchestration status, license status, user/role management,
backup/restore, delta/comparison runs). At the time of this session (after phase 8), only
part of it has a real backend — the rest belongs, per `IMPLEMENTATION_PLAN.md`, to later
phases. Instead of building stubs or silently shrinking the scope, this document
honestly records what is covered and which future phase each remaining item is waiting on:

| Concept bullet | Status | CLI coverage |
|---|---|---|
| Query & trace console (6.1) | ✅ `query-service` | `dms query ...` |
| Object types/constraints (2.2) | ✅ `object-type-service` | `dms object-type ...` |
| Workflows (7.1) | ✅ `workflow-service` | `dms workflow ...` |
| User/role management (4.4/4.1/4.6) | ✅ `auth-service`/`permission-service` | `dms user ...`, `dms role ...` |
| Registry status (3.2) | ✅ `registry-service` | `dms registry status` |
| Plugin orchestration status (3.8) | ✅ `plugin-orchestration-service` (retrofitted into the CLI since **P67-S2**) | `dms plugin-orchestration status`, `dms plugin-orchestration placements list [--plugin-type]` |
| Migration/transfer operations (7.2) | ✅ `migration-service` (retrofitted into the CLI since **P67-S2** — the service itself has existed since P12-S2, `dms archival ...` below remained the only CLI-reachable transfer mechanism until this session) | `dms migration installations list\|pair\|unpair`, `dms migration transfers list\|get\|create` |
| Configuration import/export (7.3) | ✅ `config-service` (retrofitted into the CLI since P14-S1) | `dms config export [--category]... [--file]` |
| License status (9.3) | ✅ `license-service` (retrofitted into the CLI since **P67-S2**) | `dms license status`, `dms license upload --token` |
| Backup/restore (10.4) | ❌ **genuinely has no HTTP surface to wire up** — `scripts/backup.sh`/`restore.sh`/`test-restore.sh` (`docs/operations/backup-restore.md`) are pure host-level shell scripts: no status endpoint, no database table, no log the CLI (which only ever talks to `{gateway_url}/api/{service_type}/{path}`) could realistically read. Confirmed during **P67-S2**'s review rather than assumed — this is a real architecture mismatch, not an unwired gap. Deletion-reconciliation monitoring, 10.4's other half, is NOT in this situation (see below) | — |
| Deletion-reconciliation monitoring (10.4, other half) | ✅ `document-service`/`folder-service` (retrofitted into the CLI since **P67-S2**) — unlike backup/restore itself, this DOES have a real HTTP surface (`GET /deletion-register`, `POST .../reconcile-restore-deletion`, identical on both services) | `dms deletion-register list [--kind document\|folder] [--id]`, `dms deletion-register reconcile <id> --original-entry-id <id> [--kind document\|folder] [--reason]`; `list` needs deletion or retention administration since P106-S3 |
| Delta/comparison runs (7.5) | ✅ `config-service` (P14-S1) | `dms config compare <compare.json> [--base] [--category]... [--ignore-regex]` |

Same pattern as P7-S3's handling of the then-also-missing 7.2 template: scope
honestly limited to real endpoints, the rest named here and in `PROGRESS.md` as an open point.
**P14-S1 addendum**: `config-service` itself has already existed since P12-S3 (7.3), but was
not yet connected to the CLI until now — this gap was closed directly in the same session, since without
`dms config export` there would be no input file for the new `dms config compare` command (7.5).

## Architecture decisions

- **Python + Typer instead of a new ecosystem** — fits the existing `uv` monorepo stack.
  The root `pyproject.toml` had `tools/*` added to `[tool.uv.workspace].members` for this
  (previously only `libs/*`/`services/*`).
- **Gateway client 1:1 like `apps/*-ui/src/lib/api.ts`** — `{gateway_url}/api/{service_type}/{path}`,
  `Authorization: Bearer <token>`, no direct backend addresses (`tools/cli/src/dms_cli/client.py`).
- **Credential storage in `~/.dms/credentials.json`** (chmod 600) instead of a
  system keyring — works identically on every platform without extra dependencies.
  `dms login` (password grant via `POST /api/auth-service/login`, like the web UIs) writes
  the access/refresh token; `dms logout` deletes the file.
- **Transparent 401 refresh + retry** (`GatewayClient._refresh_once`) — the web UIs currently
  call their own `refreshToken()` function nowhere (verified: 0 call sites in
  `apps/admin-ui`/`apps/user-ui`), irrelevant so far for a short-lived browser tab. For a
  CLI, whose access token expires across many short process invocations, an automatic
  refresh is however necessary, otherwise `dms login` would need to be rerun before
  practically every other call.
- **`DMS_GATEWAY_URL`/`DMS_TOKEN` env vars override the file** — the CI/CD path: a
  pipeline injects a token obtained elsewhere, without the CLI writing anything to a
  file. See "Open Points" for why there is (still) no `client_credentials` grant.
- **Domain organization into separate `commands/<domain>.py` modules** (`query`, `object_type`,
  `user`, `role`, `registry`, `workflow`, `archival`, plus `auth`/`config`), each with its own
  Typer sub-app. Fulfills Concept 6.2's "structured modularly... organized into
  domain-specific subcommands" structurally — a literal split into separately shippable
  single binaries is a later packaging decision, not a blocker for this session.
- **Output format**: default a dependency-free table (`output.py`), global `--output json`/`-o
  json` for scripts — fulfills "scriptable output formats such as JSON" directly, without
  introducing a rendering package (`rich` or similar).
- **Four-eyes/manipulation identical to the admin UI** — `dms query manipulate dry-run`/`execute`
  + `dms query approvals list`/`approve` talk to the same `query-service`/`permission-service`
  endpoints as `QueryConsoleView`'s `ManipulationSection` (P8-S2b), including the same
  hardcoded list of the three curated action types (duplicated rather than imported
  cross-service — service isolation, see `CONTRIBUTING.md`). Concept 6.1 literally requires
  that "the same query language and the same protection levels" apply in the UI and CLI.
- **Docker without a compose entry** — its own `Dockerfile` (uv image, `ENTRYPOINT ["uv", "run",
  "dms"]`) for the CI/CD use case (`docker run dms-cli ...` without a local Python
  environment), but **no** entry in `infra/docker-compose.yml`: no health endpoint, no long-running
  "up" state, the compose restart pattern does not fit a one-shot command.

## Command overview

| Domain | Commands |
|---|---|
| Login | `dms login [--username] [--password] [--gateway-url]`, `dms logout`, `dms whoami` (also `domain_roles` at the root and `superuser_active`, P96-S3) |
| Configuration | `dms config show`, `dms config set-gateway-url <url>` |
| Configuration import/export & comparison (7.3/7.5) | `dms config export [--category]... [--file out.json]`, `dms config compare <compare.json> [--base base.json] [--category]... [--ignore-regex '{"*": "..."}']` |
| Query & trace (6.1) | `dms query events list [--actor] [--subject] [--event-type] [--since] [--until] [--limit]`, `dms query text "<...>"`, `dms query manipulation-mode status\|activate [--minutes]\|deactivate`, `dms query manipulate dry-run --action <type> --param k=v...`, `dms query manipulate execute --dry-run-token <token>`, `dms query approvals list\|approve <id> [--approved-by]` |
| Object types (2.2) | `dms object-type list\|get <id>\|create -f <file>\|update <id> -f <file>\|delete <id>` |
| Users (4.4) | `dms user list\|create --username --email --first-name --last-name [--password]\|delete <id>`; `dms user reset-password <id> [--password] [--permanent]` (P98-S3; temporary by default, prompts twice without `--password`) |
| Roles (4.1/4.6) | `dms role list`, `dms role assignment list [--principal] [--resource]\|create ...\|delete <id>` |
| Registry (3.2) | `dms registry status [service_type]` |
| Workflow (7.1) | `dms workflow definitions list\|get <id>`, `dms workflow instances list [--status]\|get <id>\|tasks <id>\|complete-task <instance> <task> --completed-by [-f data.json] [--signature-id]` |
| Transfer to the archive (5.6, see table above) | `dms archival transfers list [--status]\|get <id>\|retrieve <id>`, `dms archival case-transfers list\|get <id>\|package <id> --out <path>` |
| Migration/transfer operations (7.2, since **P67-S2**) | `dms migration installations list\|pair --display-name --base-url [--api-key]\|unpair <id>`, `dms migration transfers list [--status]\|get <id>\|create --source-folder-id --target-installation-id [--dry-run] [--retention-days]` |
| License status (9.3, since **P67-S2**) | `dms license status`, `dms license upload --token <token>` |
| Plugin orchestration (3.8, since **P67-S2**) | `dms plugin-orchestration status`, `dms plugin-orchestration placements list [--plugin-type]` |
| Configuration import (7.3, since **P96-S2**) | `dms config import <package.json> [--category]...`: `applied` with counts per category, or `pending_approval` with the request id under four-eyes; exit code 1 on entry errors |
| Permission explanation (since **P96-S2**, [ADR 0253](../adr/0253-admin-skill-scoping.md)) | `dms permission explain <principal> <resource> [--permission] [--access-type]`: the walk with assignments and their source, locks, the verdict |
| Groups (since **P96-S2**) | `dms group list\|create <name> [--org-unit]\|members <group>\|add <group> <principal>\|remove <group> <principal>\|delete <group>`, group by name or id |
| Software components (since **P100-S1**, [ADR 0271](../adr/0271-software-components-inventory.md)) | `dms components list [--refresh]`, `show <service> [--filter]`, `search <name>`, `export [--service S] -o file` (CycloneDX); `domain-admin-monitoring` |
| Vulnerability check (since **P100-S2**, [ADR 0272](../adr/0272-vulnerability-checks.md)) | `dms vulnerabilities check <CVE/GHSA>` (online, if the installation allows it) \| `--file record.json` (OSV) \| `--package X --ecosystem PyPI\|npm\|Debian\|Alpine [--introduced] [--fixed] [--last-affected]`; prints affected installations with the fix version, then those outside the range. Offline, an id is looked up in the imported database; `domain-admin-monitoring` |
| Audit archive (since **P101-S3a**, [ADR 0274](../adr/0274-audit-trail-retention-and-offloading.md)) | `dms audit status` (live window, segments, chain state), `verify` (incremental, fast) \| `--live` (whole live table) \| `--full` (manifests, segments, timestamps, live; in the background), `archive-run`; since **P101-S3b** `restore <JJJJ-MM> [--days N]` (each segment checked, 30 days by default), `restores`, `end-restore <id>`, `retention [--period klasse=tage] [--rule präfix=klasse]` (never below a floor); `domain-admin-audit` |
| Vulnerability scan (since **P100-S3**, ADR 0272) | `dms vulnerabilities scan [--source auto\|online\|offline] [--no-wait]` (waits and prints the report), `report [--scan ID] [--severity critical,high] [--fixable] [--overdue]` (with each flaw's fix deadline since **P105-S63**), `findings [--status open|overdue|no_fix|resolved|all]` (all findings across scans with their deadline; exit 1 when one is overdue), `scans`; `dms vulnerabilities database import FILE…` (OSV `all.zip` per ecosystem, filtered locally to the installed packages before upload), `database status`, `database delete <ecosystem>`; `domain-admin-monitoring` |
| Dead letters (since **P99-S2**, [ADR 0270](../adr/0270-eventbus-dead-letters.md)) | `dms events dead-letters list [--consumer C] [--limit N]`, `show <seq>`, `replay <seq> --reason …` (to exactly the consumer that failed), `discard <seq> --reason …`; `domain-admin-monitoring` |
| Log levels (since **P97-S2**, [ADR 0267](../adr/0267-central-log-levels.md)) | `dms logging show [--service S]`, `dms logging set <LEVEL> [--service S] [--logger L] [--for 30m\|2h\|1h30m] [--until ISO]`, `dms logging reset [--service S] [--logger L]`, `dms logging loggers --service S [--filter T]`. Needs `domain-admin-monitoring` for set/reset; DEBUG expires after 60 min by default, at most 24 h Since **P101-S4** `show` also lists per instance what it runs with (from its heartbeat) and marks a replica that hasn't picked up a change yet. |
| Monitoring (since **P96-S2**) | `dms monitoring sensors`, `dms monitoring alerts [--all]`, `dms monitoring alert-rule list\|preview <file>\|create <file>\|update <rule> <file>\|delete <rule>`, `dms monitoring downtime list\|create <file>\|delete <id>` |
| Four-eyes requests (since **P96-S2**) | `dms approvals list [--status] [--action-type]\|show <id>\|approve <id>\|reject <id> --reason`, every action type (`dms query approvals` stays the query console's view) |
| Mailboxes (since **P96-S2**) | `dms mailbox list\|test <file>\|create <file>\|update <id> <file>\|delete <id>`; passwords are write-only |
| Retention (since **P96-S2**) | `dms retention show`, `dms retention set [--trash-days] [--reason-required/--no-reason-required] [--reminder-lead-days] [--add-reason]... [--remove-reason]... [--align-reasons]`, on document- and folder-service; `show` lists a difference between the two deletion-reason catalogues (P98-S3) |
| Failed processing (since **P96-S2**) | `dms failures list [--kind rendition\|ocr\|notification] [--status failed\|failed_permanent] [--since 24h\|7d\|<date>] [--limit N] [--group]` — newest first with `when` (last attempt; notifications: creation time), `--group` counts by kind/status/message (P98-S1); `dms failures retry <kind> <id>`; a source the session can't read is named, not fatal |
| Workflow operations (since **P96-S2**) | `dms workflow definitions upload <file> --name`, `dms workflow instances skip\|send-back\|migration-preview\|migrate\|terminate ... --reason [--expected-version]` |
| Evidence preservation, TR-ESOR (since **P104-S2**, [ADR 0279](../adr/0279-tr-esor-preservation-scoping.md)) | `dms preservation config`, `dms preservation set [--enabled/--disabled] [--endpoint] [--profile] [--client-id] [--timeout] [--verify-tls/--no-verify-tls] [--ca-cert FILE] [--client-cert FILE] [--client-key FILE] [--clear-client-key] [--max-inline-mb] [--retention-years] [--pdfa/--no-pdfa]` (only the given fields; the key is write-only), `dms preservation test` (exit 1 on failure), `dms preservation submit <doc> [--version N]` (exit 1 if the record is `failed`), `dms preservation records [--state] [--document]`, `dms preservation retry <record>`; since **P104-S3** `set --evidence-check-days N`, `dms preservation check <record>` (exit 1 if the check failed), `dms preservation evidence <record> --out FILE`, `dms preservation restore <record>`. The type's mode goes through `dms object-type update --file` (`preservation`) |
| Import from legacy systems (since **P105-S2**, [ADR 0283](../adr/0283-third-party-migration-import-service-scoping.md); P105-S3) | `dms import start <dir\|file.zip\|server-path> [--target <folder>] [--name] [--system] [--server-path] [--mode validate\|test\|production] [--production] [--mapping <saved id/name\|file.json>] [--delta-of <run>] [--wait]` (a local directory is sent file by file, hidden files left out; a ZIP is uploaded whole; default mode validate; `--target` may be left out for a delta), `dms import load <run> [--test] [--wait]` (a validated run for real or as a test run, or continue a failed one in its mode; a production start may end `awaiting_approval`), `discard <run>` (a test run's records removed completely, asynchronously), `runs [--state]`, `show` (also rights, expired retention, a pending approval), `items [--state] [--kind]`, `report [--csv FILE]` (summary plus the items with findings, or the full CSV), `delete`, `mapping list\|show\|save NAME FILE\|delete` (saved mappings; `save` replaces one of the same name); since P105-S5 `connection list\|save NAME URL [--binding browser\|atompub] [--repository] [--username] [--password-stdin\|--no-password] [--insecure]\|test\|delete` (CMIS connections, the password prompted or from stdin and never shown) and `start <repository path> --cmis <connection> [--cmis-compare]`; exit code 1 when a waited run ends `failed`/`completed_with_errors`; `domain-admin-import` |
| AD/LDAP directory (since **P105-S8**, [ADR 0284](../adr/0284-identity-completion-directory-saml-kerberos-scoping.md); P105-S9) | `dms directory show\|set <file> [--password]\|test [<file>] [--password]\|sync [--full]\|status` — `set` merges the file into the current configuration (only changed fields needed; the bind password write-only, prompted with `--password`); since P105-S9 the file may carry `groups_mirror`/`groups_allow`, since P105-S11 `kerberos_enabled`/`kerberos_realm`/`kerberos_server_principal`/`kerberos_keytab`; `dms group list` shows `source`/`in_directory`; `admin.user_management` |
| SAML sign-in (since **P105-S10**, ADR 0284) | `dms saml list`, `dms saml set <alias> <file.json> [--metadata-file <xml>]` (creates or updates an identity provider; `metadata_url` or the XML; may end „Wartet auf Freigabe"), `dms saml delete <alias>`; `admin.user_management` |
| Aussonderung to the archive (since **P105-S15**, ADR 0285) | `dms aussonderung config show`, `config set <file.json>`, `due`, `runs [--state]`, `show <run>`, `create [--select kind:id …]` (without: everything due), `advance <run>`, `cancel <run>`, `release <run> <item>`, `messages [--status unmatched]`, `download <message> --out`, `upload <file>` (an answer, XML/ZIP), `poll`; `admin.deletion` |
| Abgaben (since **P105-S15**) | `dms abgabe export document|case <id> --to <authority> --out <zip> [--version 3.1.0]` (prints the Abgabe id), `dms abgabe list`, `dms abgabe download <message> --out`; archival rights |
| xdomea conformity (since **P105-S16**) | `dms xdomea conformity` (the self-declaration: versions, per message role and status; `-o json` for the raw matrix); any signed-in user |
| Fachverfahren-Anbindungen (since **P105-S28**, [ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md)) | `dms integration-client list\|show <id>`, `create --name [--description] [--rate-limit N] [--certificate PEM]` (prints the secret once), `set <id> [--name] [--description] [--rate-limit] [--enable/--disable] [--certificate]`, `rotate-secret <id>` (prints the new secret once), `delete <id> [--yes]` (revokes its roles); rights through `dms role assignment create` with the printed `principal_id`; `admin.user_management` |
| People in several tenants (since **P105-S47**, ADR 0288) | `dms user join --username --email` (admits a person of another tenant; both must match), `dms user tenants` (the signed-in person's tenants); a tenant installation on the shared realm |
| Shares with other tenants (since **P105-S48**, groups and „Geteilt aus“ since **P105-S49**, ADR 0288) | `dms share create <resource-id> (--username --email \| --group) [--tenant] [--type folder\|case] [--role Lesen\|Bearbeiten] [--label]`, `dms share list [--all] [--resource <id>]`, `dms share revoke <id>`, `dms share tenants`, `dms share received`; with full access on the object (`folder.share`) or `admin.user_management`; a tenant installation on the shared realm. `dms platform share-relay` relays the notices now (fleet-management) |
| Tenants of the platform (since **P105-S45**, [ADR 0288](../adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md)) | `dms platform tenant list\|show <id>`, `create <id> --name --gateway [--component keycloak=dedicated …] [--users N] [--storage-gb N] [--template <config.json>] [--compose-port-offset N] [--bundle-dir DIR]` (writes the bundle once: `<id>.env`, `<id>-values.json`, `<id>-secrets.json`, mode 0600, and prints the steps), `suspend\|resume <id>`, `identity-apply <id> [--all]`, `template-apply <id>`, `broker-apply <id>` (since P105-S50: brokering with the tenant's own Keycloak; `create` also takes `--keycloak-public-url`/`--keycloak-internal-url`), `delete <id>` → `delete-approve <id>` (a second operator) or `delete-cancel <id>`. Talks to fleet-management, not to an installation: `DMS_FLEET_URL` (default `http://localhost:8031`) and an operator token in `DMS_FLEET_OPERATOR_TOKEN` |
| Reorganisation (since **P105-S61**, ADR 0289 Decision 7) | `dms reorg list`, `show <run>`, `create NAME --mapping FILE.csv\|.json [--attribute Federführung] [--no-renumber]` (CSV columns `source_folder_id,target_parent_id,value`; JSON the same list; a row needs a new parent or a new value), `plan <run> [--wait]` (the dry run: counts and problems per mapping row, changes nothing), `start <run> [--wait]` (may end „wartet auf Freigabe“ under four-eyes `reorg.run.start`; `--wait` prints the progress; from `completed_with_errors` it re-runs the failed items), `pause <run>`, `items <run> [--kind folder\|document\|case] [--state planned\|done\|failed\|skipped] [--limit] [--offset]`, `report <run>` (per kind, re-issued Kennzeichen before → after, errors), `delete <run>`; exit code 1 when a run ends `completed_with_errors`/`failed`/`plan_failed`; `admin.reorganisation` |
| Search index (since **P107-S1**, ADR 0291) | `dms search-index rebuild [--wait] [--interval]` (a full reindex in the background: every document read again, plain-text search text caught up, hand-folder references backfilled; exit 1 when it failed), `dms search-index status` (the latest runs); `admin.monitoring` |
| Value lists (since **P108-S2**, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md)) | `dms value-list list\|show <name> [--active-only]\|create <name> [--description] [--csv FILE]\|set-entry <name> <key> [--label] [--description] [--sort-order]\|deactivate <name> <key>\|activate <name> <key>\|import <name> FILE\|delete <name> [--yes]`; changes `admin.object_config` |
| Address book (since **P108-S8**, ADR 0292) | `dms contact search [words] [--kind person\|organisation] [--inactive] [--limit]`, `show <id>`, `links <id>`, `review [--older-than-days N]`, `merge <stays> <goes>…`, `anonymize <id> --reason`, `delete <id> --reason`, `vcard-import FILE [--dry-run] [--with-duplicates]`, `vcard-export <id>… -o FILE`; contact-service rights (`contacts.write`, `admin.contacts`) |
| Paper items (since **P108-S8**, ADR 0292) | `dms paper lent [--overdue]` (the lent items the caller may read, longest overdue first), `lend <doc> --to <user> --due YYYY-MM-DD`, `return <doc>`, `move <doc> [--location <key>]`; the document's right |
| Office properties of a type (since **P108-S8**, ADR 0292) | `dms object-type office-properties <id>` (show), `… <id> kennzeichen attr:Gemarkung=Gemarkung title=Titel` (sets the whole list, every other field of the type kept), `… <id> --clear`; `admin.object_config` |
| Aktenplan (since **P109-S5**, [ADR 0293](../adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md)) | `dms aktenplan show [--draft]` (tree, Kennzeichen indented), `draft [--note]`, `discard`, `import <csv\|xlsx> [--column feld=Spalte]… [--apply]` (without `--apply` a preview; without `--column` the guessed assignment), `diff`, `release`; since **P109-S6b** `xdomea-import <0301.xml> [--own-name] [--receipt 0302.xml]` and `xdomea-export -o <file> [--version 4.0.0\|3.1.0] [--recipient] [--sender] [--name]`; changes `admin.aktenplan` |
| Signing authority (since **P109-S3**, [ADR 0293](../adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md)) | `dms signing-authority list`, `add (--role R \| --group G) [--type <id>] [--kind schlusszeichnen\|billigen]… [--reserved] [--note]`, `remove <id>`, `check <principal> [--type <id>]… [--kind]` (exit 1 when not authorised); changes `admin.signing_authority` |
| Deletion-register (10.4, since **P67-S2**) | `dms deletion-register list [--kind document\|folder] [--id]`, `dms deletion-register reconcile <id> --original-entry-id <id> [--kind document\|folder] [--reason]` |

Every command accepts the global `--output table\|json` (`-o`), which must be given
**before** the subcommand (`dms -o json query events list`).

## Open Points

- **No `client_credentials` grant for real service accounts** — `auth-service`'s Keycloak
  client has `serviceAccountsEnabled: False` (`bootstrap.py`). A clean service account per
  CI/CD pipeline would need its own confidential Keycloak clients (client management API) — an
  independent, multi-session feature, not an extension of this session. As a stopgap:
  the `DMS_TOKEN` env var (see above).
- ~~The 7.2/9.3/10.4 bullets from Concept 6.2 still have no backend — see the table above, each
  with a reference to the intended phase. No CLI code exists for them.~~ — **closed in P67-S2**
  ([ADR 0198](../adr/0198-cli-migration-license-plugin-orchestration-deletion-register-commands.md)):
  the premise was stale — all three backends (`migration-service`, `license-service`,
  `plugin-orchestration-service`) had existed for many phases, simply never wired into the CLI.
  `dms migration ...`, `dms license ...`, `dms plugin-orchestration ...` now cover them. 10.4's
  backup/restore half remains genuinely unwireable (see the table above — confirmed, not merely
  unwired); its deletion-reconciliation half is now covered via `dms deletion-register ...`.
  7.3/7.5 have been covered since P14-S1 (`dms config export`/`dms config compare`).
- **`dms config compare` reads both exports from local files**, no automated
  cross-installation fetch — a deliberate boundary, see `docs/services/config-service.md`
  "Delta/comparison function" and [ADR 0040](../adr/0040-config-compare-field-level-diff-no-cross-installation-fetch.md).
- No reject command for four-eyes requests (`dms query approvals`) — the same deliberate
  gap as in the admin UI (P8-S2b): rejection is already possible generically via
  `permission-service`, no console-specific added value in this session.

## Tests

`tools/cli/tests/` — **90 tests** (previously 77 since P14-S1, +16 since **P67-S2**: one file
per new command module, `dms migration`/`dms license`/`dms plugin-orchestration`/
`dms deletion-register`, each mocking the gateway transport — see
[ADR 0198](../adr/0198-cli-migration-license-plugin-orchestration-deletion-register-commands.md)):
`GatewayClient` (401 refresh retry, error paths), credential
storage (env override, file permissions), output formatting, plus representative
happy-path/error-path tests per domain module via `typer.testing.CliRunner` + `httpx.MockTransport` (no real
network). `uv run pytest tools/cli/tests`, `uv run ruff check tools/cli`.
