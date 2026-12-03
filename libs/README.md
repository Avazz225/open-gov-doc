# libs/

Shared Python packages used by multiple services — explicitly **not** shared business logic, only technical foundations (settings, DB setup, event-bus client, auth client). Each service remains functionally independent (Concept 3.1).

Created in P0-S2:

- `dms-common/` — settings, logging, OpenTelemetry base; since P85-S2 also `acting.py`: the acting identity (`require_acting_identity`, `acting_headers`, `SERVICE_PRINCIPALS`, `X-DMS-On-Behalf-Of`, [ADR 0240](../docs/adr/0240-acting-identity-from-verified-principal.md))
- `dms-db-base/` — SQLAlchemy async setup, schema-per-service convention
- `dms-eventbus-client/` — publish/consume interface over NATS JetStream (swappable, Concept 3.4)
- `dms-auth-client/` — OIDC/JWT validation against Keycloak (Concept 4.4)
- `dms-constraint-engine/` — stateless object-type validation (Concept 2.2/4.5, since P3-S3, see [ADR 0003](../docs/adr/0003-constraint-engine-as-library.md))
- `dms-registry-client/` — self-registration of a service with the registry including heartbeat (Concept 3.2a, since P4-S1)
- `dms-permission-client/` — HTTP client against `permission-service` (RBAC checks, role assignment), consolidates the `PermissionServiceClient` class previously duplicated per service (Post-Roadmap Phase 19 Session 1)
- `dms-einvoice/` — e-invoices (P103-S2, [ADR 0280](../docs/adr/0280-e-invoices.md)): recognizes and reads XRechnung (UBL, CII) and ZUGFeRD/Factur-X, offers their fields to attribute mappings, builds the search text and the readable page; used by document-service, object-type-service and rendering-service
- `dms-xdomea/` — xdomea (P105-S4, [ADR 0283](../docs/adr/0283-third-party-migration-import-service-scoping.md)): the official schemas of 3.0.0, 3.1.0 and 4.0.0, validation by the message's own version, an XXE-safe parser, a reader for the whole record tree (Akte, Vorgang, Teilvorgang, Dokument with every version) and package helpers; `dms_xdomea.testing` builds valid messages for tests. Since P105-S36 also FVDaten (4.0.0): `fvdaten` reads Fachverfahren requests, builds the answers 0629/0630 and requests for tests and simulators, with the codelist values it answers with. Used by archival-service, import-service and integration-service
- `dms-odata/` — OData v4 query subset (P105-S34, [ADR 0287](../docs/adr/0287-integration-surface-for-fachverfahren-scoping.md)): `$filter`/`$orderby` parsed into a JSON tree and type-checked (`query`), compiled to SQLAlchemy over an owner's column whitelist with safe casts of JSON attributes and two-valued logic (`sql`), and the owners' `POST /odata/scan` request model (`scan_api`). Used by integration-service (parsing) and document-, folder- and case-service (compiling)
- `dms-tenant-identity/` — Keycloak identity building blocks (P105-S45, [ADR 0288](../docs/adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md)): the AD/LDAP directory and SAML identity providers as Keycloak configuration (`directory`, `saml`), the SPNEGO browser flow (`flows`), the names and mappers of tenants on a shared realm (`naming`), and a tenant's client, service account, identity apply, suspension and removal (`tenant`). Used by auth-service, by fleet-management (which applies a tenant's settings to the platform's shared realm) and by `scripts/platform/tenant-keycloak.py`
- `dms-retry/` — shared backoff/jitter math (Full Jitter, AWS standard formula) for retry poll loops, **no** shared poll-loop framework (Post-Roadmap Phase 20 Session 1)
- `dms-ui/` — **not Python**: a plain shared CSS file (design tokens) consumed by all six frontend apps under `apps/` (Phase 48 Session 1, [ADR 0168](../docs/adr/0168-shared-design-tokens-and-scales.md)) — the one deliberate exception to ADR 0006's "no shared code between frontend apps" stance, everything else about each app stays independently duplicated. **Found and fixed in Phase 50 Session 1**: since this directory has no `pyproject.toml`, the root `pyproject.toml`'s `tool.uv.workspace.members = ["libs/*", ...]` glob matched it anyway and every `uv run`/unfrozen `uv sync` failed with "missing a pyproject.toml" — unnoticed for the whole of Phase 48-49 since no session between P48-S1 and P50-S1 needed to run a backend Python test. Fixed via an explicit `tool.uv.workspace.exclude = ["libs/dms-ui"]` in the root `pyproject.toml`.
- `dms-showcase/` is **not Python** either. It holds faux-UI illustrations (login pages, empty states,
  docs hero) built with the vendored Stageshow React kit (Phase 83 Session 2,
  [ADR 0237](../docs/adr/0237-stageshow-adoption-illustrations-and-craft-lens.md)). Apps import it by
  relative path like `dms-ui`; see its own [README](dms-showcase/README.md). It was added to the same
  `tool.uv.workspace.exclude` list in the same session it was created.
