import os

import pytest
from dms_db_base import build_engine, make_session_factory
from sqlalchemy import text

DSN = os.environ.get(
    "TEST_POSTGRES_DSN",
    "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms",
)
# Same DB for the app settings as for the fixtures (see PROGRESS.md "Tooling
# & Testing": the P5-S2 data loss).
os.environ["DMS_POSTGRES_DSN"] = DSN
# Tests drive runs themselves; the loop of the app stays off.
os.environ["DMS_RUN_LOOP_ENABLED"] = "false"

from reorg_service import migrations  # noqa: E402


@pytest.fixture(autouse=True)
async def _clean_tables():
    eng = build_engine(DSN)
    await migrations.build_runner(eng).run()
    async with eng.begin() as conn:
        await conn.execute(text("TRUNCATE reorg.reorg_item, reorg.reorg_run CASCADE"))
    await eng.dispose()
    yield


@pytest.fixture
async def session_factory():
    eng = build_engine(DSN)
    yield make_session_factory(eng)
    await eng.dispose()
