import os

import pytest
from archival_service.models import Base
from archival_service.preservation import migrations as preservation_migrations
from dms_db_base import build_engine, make_session_factory
from sqlalchemy import text

DSN = os.environ.get(
    "TEST_POSTGRES_DSN",
    "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms",
)
# Erzwingt dieselbe DB für die App-Settings (liest DMS_POSTGRES_DSN) wie für die
# Test-Fixtures oben - sonst testet TestClient(app) unbemerkt gegen die Live-DB.
os.environ["DMS_POSTGRES_DSN"] = DSN
# P104-S2: no NATS producer/consumer in the in-process tests - events are
# captured on `app.state.publish_event`, and the handlers are called directly,
# so nothing reaches the live audit trail.
os.environ["DMS_PRESERVATION_EVENTS_ENABLED"] = "false"


@pytest.fixture(autouse=True)
async def _clean_tables():
    eng = build_engine(DSN)
    async with eng.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS archival"))
        await conn.run_sync(Base.metadata.create_all)
        await preservation_migrations.apply(conn)
        await conn.execute(
            text(
                "ALTER TABLE archival.aussonderung_message "
                "ADD COLUMN IF NOT EXISTS abgabe_id VARCHAR(36)"
            )
        )
        await conn.execute(text("TRUNCATE archival.archival_transfer"))
        await conn.execute(text("TRUNCATE archival.case_archival_transfer"))
        await conn.execute(text("TRUNCATE archival.case_destruction"))
        await conn.execute(text("TRUNCATE archival.preservation_record"))
        await conn.execute(text("TRUNCATE archival.preservation_config"))
        await conn.execute(text("TRUNCATE archival.preservation_evidence"))
        # P105-S14 (ADR 0285): the Aussonderung to the competent archive.
        await conn.execute(
            text(
                "TRUNCATE archival.aussonderung, archival.aussonderung_item, "
                "archival.aussonderung_message, archival.aussonderung_config, archival.abgabe"
            )
        )
    await eng.dispose()
    yield


@pytest.fixture
async def engine():
    eng = build_engine(DSN)
    async with eng.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS archival"))
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest.fixture
async def session(engine):
    factory = make_session_factory(engine)
    async with factory() as s:
        yield s


@pytest.fixture
def session_factory(engine):
    return make_session_factory(engine)
