# dms-db-base

Async SQLAlchemy base that enforces the schema-per-service convention (Concept 3.1).

- `build_engine(dsn)` — async engine (`postgresql+asyncpg://`), pool sized by `pool_settings()`.
- `pool_settings()` — connection budget (P89-S4, [ADR 0254](../../docs/adr/0254-permission-cache-on-registration-and-db-connection-budget.md)):
  - `DMS_DB_POOL_SIZE` (default 2), `DMS_DB_MAX_OVERFLOW` (default 3) and
    `DMS_DB_POOL_TIMEOUT_SECONDS` (default 30).
  - A pool never closes idle connections, so each process can hold `pool_size + max_overflow`.
  - The defaults keep about 30 services inside Postgres' `max_connections`. The hot services get more
    through compose and the Helm values.
- `make_declarative_base(schema)` — declarative base whose metadata is fixed to a Postgres schema. Every service calls this **once** with its own schema name.
- `make_session_factory(engine)` / `session_scope(factory)` — session creation including a commit-or-rollback block.
- `MigrationRunner` / `Step` (P105-S54, [ADR 0260](../../docs/adr/0260-database-schema-migrations-scoping.md)
  option B): a service's schema migrations, applied once.
  - **Steps:** an ordered list of named steps (SQL, a list of SQL, or an async callable); kinds
    `expand`, `contract`, `seed`, `backfill`.
  - **Journal:** `<schema>.schema_migrations` records applied steps; an applied step is skipped
    entirely (no statement, no lock).
  - **Concurrency:** an advisory lock per schema around the whole run (journal, `create_all`, steps),
    so replicas starting together run one after the other.
  - **Locks:** each step runs in its own transaction with `lock_timeout` (default 3 s) and retries
    (default 5); then `MigrationLockTimeout`, so a start fails visibly instead of stalling the table.
  - **Contract gate:** a `contract` step runs only up to `contract_up_to` (`DMS_SCHEMA_CONTRACT_UP_TO`);
    until then it is reported as pending.
  - **Status:** `status()` reads applied and pending without changing anything (for `/healthz`).
- `migrate_cli.main(build_runner)` — a service's one-off command (`python -m <service>.migrate
  [--status] [--require-complete]`): prints a JSON report; exit 0 done, 1 step failed, 2 lock not
  available, 3 contract steps pending with `--require-complete`.

### Migrations

```python
from dms_db_base import MigrationRunner, Step

STEPS = [
    Step("document-0001", "ALTER TABLE document.document ADD COLUMN IF NOT EXISTS note text"),
    Step("document-0002", backfill_notes, kind="backfill"),
    Step("document-0003", "ALTER TABLE document.document DROP COLUMN legacy", kind="contract"),
]

runner = MigrationRunner(
    engine,
    schema="document",
    steps=STEPS,
    metadata=Base.metadata,
    service_version=component_version("document-service"),
    contract_up_to=settings.schema_contract_up_to,
)
report = await runner.run()  # at start-up, or in `python -m document_service.migrate`
```

A step id is never reused and a released step never changed (a changed checksum is logged, not re-run).

## Usage

```python
from dms_db_base import build_engine, make_declarative_base, make_session_factory, session_scope

Base = make_declarative_base("registry")


class ServiceInstance(Base):
    __tablename__ = "service_instance"
    ...


engine = build_engine(settings.postgres_dsn)
factory = make_session_factory(engine)

async with session_scope(factory) as session:
    session.add(ServiceInstance(...))
```

## Tests

Integration test against real Postgres (uses `infra/docker-compose.yml`):

```bash
cd infra && docker compose up -d postgres && cd ..
uv run pytest libs/dms-db-base/tests
```

`TEST_POSTGRES_DSN` overrides the DSN if needed (default matches `infra/.env.example`).
`tests/test_pool_settings.py` needs no database.
