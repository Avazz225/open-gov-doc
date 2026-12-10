# Conventions

This project is built across many individual work sessions (see [`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md)). These conventions ensure the repo stays clean and traceable throughout — not just at the end.

## Definition of Done (every session that produces code)

1. The affected service/lib must have: `README.md`, tests (`pytest`), `Dockerfile`, an entry in `infra/docker-compose.yml`, structured logging.
2. `docs/services/<service>.md` must exist and be up to date (responsibility, endpoints, schema, events it publishes/consumes).
3. Non-trivial architecture decisions must be recorded as a short ADR in `docs/adr/` (see [`docs/adr/README.md`](docs/adr/README.md) for the template).
4. `PROGRESS.md` must be updated: completed session checked off, next session named, open questions noted.
5. `graphify dms/ --update`: run this **only at the end of a complete phase** (after the last `PX-Sy` session of that phase per `IMPLEMENTATION_PLAN.md`), not after every individual session — a generalized standing rule (originally introduced for Phase 13, confirmed as a general project convention since P14-S1).
6. Tests must pass (`pytest` per service, `docker compose up --build` must start without errors).
7. Versions ([ADR 0282](docs/adr/0282-versioning-and-closing-cves.md)), since P103-S4:
   - every component changed since the last product release gets its version raised **once per
     release** (`python3 scripts/versions.py bump patch|minor|major <names>`: patch for fixes and
     dependency updates, minor for compatible new functions, major for breaking changes);
   - the change is noted under `## [Unreleased]` in `CHANGELOG.md` (security fixes with their CVE ids);
   - `python3 scripts/versions.py changed` lists what changed since the last release (its files, or a
     workspace library it uses) but wasn't raised yet (since P107-S5; `check` shows it as a note);
   - a release session runs `scripts/versions.py release <version>` and `check`;
   - **security fixes have deadlines** (since P105-S63,
     [`docs/security/schwachstellen-fristen.md`](docs/security/schwachstellen-fristen.md)): a release
     closing a vulnerability is due within 48 h (critical), 7 days (high), 30 days (medium) or 90 days
     (low) from when a fix is available upstream or the finding is confirmed. Before each release,
     `dms vulnerabilities findings --status overdue` (exit 1) or admin-ui's filter „Nur überfällige"
     shows what is late; such a fix goes out on its own release rather than waiting for the next
     feature release, and its CVE ids are listed under „Security" in `CHANGELOG.md`;
   - a version is never written by hand anywhere else (services read it with
     `dms_common.version.component_version()`).
8. Accessibility ([ADR 0286](docs/adr/0286-accessibility-en-301-549-wcag-21-aa-scoping.md)), since
   P105-S18, for every session that changes a web app:
   - follow [`docs/accessibility/patterns.md`](docs/accessibility/patterns.md);
   - `npm run lint` stays clean (jsx-a11y's recommended set);
   - `scripts/a11y-check.sh --app <app>` against the rebuilt stack shows no failure; its probes are
     looked at;
   - [`docs/accessibility/criteria.json`](docs/accessibility/criteria.json) is updated where the session
     changes a criterion's status; it has no „offen" entry (since P105-S26). Then
     `npm run generate` in `tools/a11y-check` (statement and self-assessment), and
     `scripts/build-help-pdf.sh` when `docs/help/` changed.
9. The published API contract ([ADR 0287](docs/adr/0287-integration-surface-for-fachverfahren-scoping.md)),
   since P105-S29, for every session that touches an endpoint:
   - an operation other systems may rely on is marked `openapi_extra=PUBLIC` (or `BETA`), never by
     accident: marking is a promise;
   - a change to a public operation follows [`docs/api/stability.md`](docs/api/stability.md)
     (compatible, or deprecated first);
   - `uv run python scripts/api-contract.py build` and the updated `docs/api/og-doc-api.json`
     committed; the regression's `API-Vertrag` line is green.

**Pitfall in the Docker smoke test**: `docker compose up -d` does **not** automatically rebuild an already-existing image, even if the code has changed. After code changes to a service, always explicitly run `docker compose build <service>` (or `up -d --build`) before the smoke test, or you will inadvertently test the old state.

**Schema changes (since P105-S55, [ADR 0260](docs/adr/0260-database-schema-migrations-scoping.md)):** every service with its own schema declares its migrations in `<service>/migrations.py` (`STEPS`, run by `dms_db_base.MigrationRunner` at start-up and by `python -m <service>.migrate`). A change is a **new `Step` appended to `STEPS`** with the next id (`<schema>-0002`, …) — never an edit of a released step (the baseline `<schema>-0001` included). New tables still come from `create_all`; a new column on an existing table is an `expand` step (`ADD COLUMN IF NOT EXISTS`, nullable or with a constant default); a drop, `NOT NULL` or type change is a `contract` step in a **later** release than the one that stopped using the structure, applied only once `DMS_SCHEMA_CONTRACT_UP_TO` allows it; a backfill is its own `backfill` step. *The paragraph below describes the pattern before P105-S55.*

**Schema changes to an already-existing table** (no Alembic at this project stage, see above): `Base.metadata.create_all` only creates missing *tables*, it never alters existing ones — a new column on an already-existing table additionally requires an idempotent `ALTER TABLE ... ADD COLUMN IF NOT EXISTS ... DEFAULT ...` line in the respective `main.py` (expand step, Concept 10.5, established practice in `document-service` since P7-S1, formalized in [`docs/operations/rolling-updates.md`](docs/operations/rolling-updates.md)). If a column later genuinely becomes obsolete, its removal (contract step) must be its own, separate migration step in a later session, only after all instances have been updated — never in the same step as the addition.

**Tests run via `scripts/run-tests.sh`** (no longer manually service by service): it brings up the Docker stack, creates `dms_test` if needed, explicitly exports `TEST_POSTGRES_DSN` pointing to `dms_test` (the default in the `conftest.py` files otherwise points to the real `dms` database), specifically stops the container of any service with its own NATS consumer (`durable=<service-name>`) before that service's test run and restarts it afterward, and at the end summarizes all service results plus `ruff check`/`ruff format --check` in a table (logs under `.test-results/`). `scripts/run-tests.sh [service ...] [--build] [--no-ruff] [--down] [--no-cleanup]` — without arguments, all services with a `tests/` directory run. Since P94-S3 it ends by removing the test debris the run left in the live stack (`scripts/cleanup-test-debris.py --apply --since <run start>`: the root folders it created, pattern-matched test roles/groups/four-eyes configs/realm roles; shown as "Testreste" in the summary). The same script without `--apply` lists all debris in the dev stack. `ruff` is pinned in the root `pyproject.toml` (raise it deliberately). `scripts/sbom.sh` writes CycloneDX SBOMs per service and app into `sbom/` (also a CI artifact).

## Service structure

For the binding pattern (layout, `pyproject.toml`, `main.py`, Dockerfile) see
[`docs/service-template.md`](docs/service-template.md) — new services must be created
by copying this pattern.

Frontend applications (Concept 8) do not follow this Python pattern — they live
under `apps/<name>/` instead of `services/<name>/` (Next.js/static export instead of
`pyproject.toml`/`uv`), see [ADR 0006](docs/adr/0006-user-ui-static-export-spa.md).
The same Definition of Done still applies, just with Node-typical tooling
(`npm run lint`/`test`/`build` instead of `ruff`/`pytest`).

A service must read/write only its own Postgres schema (Concept 3.1) and must communicate with other services only via their API or the event bus — no importing another service's internals. Docker images must be self-contained: `libs/` is copied from the monorepo and installed locally at image build time (no internal package index), so that a rebuild at any later point reproduces the same state.

## Commits

- One commit per logical step, with a meaningful message (what + why, not just what).
- No `--no-verify`, and no forced pushes without explicit prior agreement.
- The `PROGRESS.md` update belongs in the same commit as, or the last commit of, a session — do not forget it.

## Branching

Trunk-based on `main`. Feature branches are optional and may be used per session as needed, but are not mandatory for this solo/learning project.
