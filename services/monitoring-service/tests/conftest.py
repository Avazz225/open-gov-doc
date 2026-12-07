import os

import pytest
from dms_db_base import build_engine, make_session_factory
from monitoring_service.models import Base
from sqlalchemy import text

DSN = os.environ.get(
    "TEST_POSTGRES_DSN",
    "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms",
)
os.environ["DMS_POSTGRES_DSN"] = DSN


@pytest.fixture(autouse=True)
async def _clean_tables():
    eng = build_engine(DSN)
    async with eng.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS monitoring"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("TRUNCATE monitoring.sensor_config, monitoring.tracing_config"))
        # P97-S1: central log levels.
        await conn.execute(text("TRUNCATE monitoring.log_level_setting"))
        # P88-S5: alerting tables.
        await conn.execute(
            text(
                "TRUNCATE monitoring.alert_rule, monitoring.alert_state, monitoring.downtime_window"
            )
        )
        # P100-S3: vulnerability scans and the offline database.
        await conn.execute(
            text(
                "TRUNCATE monitoring.vulnerability_database, monitoring.vulnerability_record, "
                "monitoring.vulnerability_package, monitoring.vulnerability_alias, "
                "monitoring.vulnerability_import, monitoring.vulnerability_scan, "
                # P105-S63: the findings with their fix deadlines.
                "monitoring.vulnerability_finding"
            )
        )
    await eng.dispose()
    yield


@pytest.fixture
async def engine():
    eng = build_engine(DSN)
    async with eng.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS monitoring"))
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest.fixture
async def session(engine):
    factory = make_session_factory(engine)
    async with factory() as s:
        yield s
