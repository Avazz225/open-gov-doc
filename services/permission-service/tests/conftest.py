import os

import pytest
from dms_db_base import build_engine, make_session_factory
from dms_eventbus_client import NatsEventBusClient
from permission_service import repository
from permission_service.models import Base
from sqlalchemy import text

DSN = os.environ.get(
    "TEST_POSTGRES_DSN",
    "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms",
)
# Erzwingt dieselbe DB für die App-Settings (liest DMS_POSTGRES_DSN) wie für die
# Test-Fixtures oben - sonst testet TestClient(app) unbemerkt gegen die Live-DB,
# siehe PROGRESS.md "Tooling & Testing" (P5-S2-Datenverlust, P5b-S6-Leck).
os.environ["DMS_POSTGRES_DSN"] = DSN
NATS_URL = os.environ.get("TEST_NATS_URL", "nats://localhost:4222")


@pytest.fixture(scope="session", autouse=True)
async def _ensure_folder_stream_exists():
    """Simuliert, dass der (noch nicht existierende) Folder Service schon
    einmal gelaufen ist und seinen Stream angelegt hat - ohne das würde
    `permission-service`s Subscribe beim App-Start mit SubjectNotFoundError
    fehlschlagen (siehe structure_consumer.start_consuming)."""
    producer = NatsEventBusClient(NATS_URL, stream="folder")
    await producer.connect()
    await producer.close()


@pytest.fixture(autouse=True)
async def _clean_tables():
    """Räumt VOR jedem Test auf, unabhängig von der genutzten Fixture-Kombination
    (analog zum audit-service-Muster) - nötig, da Tests teils über die App
    (eigene Engine-Verbindung) und teils über `session` direkt schreiben."""
    eng = build_engine(DSN)
    async with eng.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS permission"))
        await conn.run_sync(Base.metadata.create_all)
        # Same ad-hoc column migration as main.py's lifespan (P84-S1): the test
        # database may predate the column, and create_all never adds columns.
        await conn.execute(
            text(
                "ALTER TABLE permission.effective_permission_cache "
                "ADD COLUMN IF NOT EXISTS generation BIGINT NOT NULL DEFAULT 0"
            )
        )
        # P95-S1d (ADR 0263), the same way.
        await conn.execute(
            text(
                "ALTER TABLE permission.effective_permission_cache "
                "ADD COLUMN IF NOT EXISTS principal_generation BIGINT NOT NULL DEFAULT 0"
            )
        )
        # P105-S9 (ADR 0284): directory groups, the same way.
        for column in (
            "is_org_unit BOOLEAN NOT NULL DEFAULT false",
            "source VARCHAR(16) NOT NULL DEFAULT 'local'",
            "external_id VARCHAR(128)",
            "in_directory BOOLEAN NOT NULL DEFAULT true",
        ):
            await conn.execute(
                text(f"ALTER TABLE permission.group ADD COLUMN IF NOT EXISTS {column}")
            )
        await conn.execute(
            text(
                "TRUNCATE permission.role_assignment, permission.effective_permission_cache, "
                "permission.permission_cache_generation, permission.principal_cache_generation, "
                "permission.role, permission.scope_lock, permission.resource_node, "
                "permission.approval_request, permission.approval_action_config, "
                "permission.system_maintenance_mode, permission.delegation, "
                "permission.group_membership, permission.group, permission.seed_step, "
                "permission.machine_principal, permission.signing_authority_rule CASCADE"
            )
        )
    await eng.dispose()
    yield


@pytest.fixture
async def engine():
    eng = build_engine(DSN)
    async with eng.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS permission"))
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest.fixture
async def session(engine):
    factory = make_session_factory(engine)
    async with factory() as s:
        await repository.ensure_root_resource(s)
        await s.commit()
        yield s
