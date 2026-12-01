import os
import sys
import tempfile
from pathlib import Path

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
# The test modules import their helpers from support.py next to this file.
sys.path.insert(0, str(Path(__file__).parent))
# Tests drive runs themselves; the loop of the app stays off.
os.environ["DMS_RUN_LOOP_ENABLED"] = "false"
os.environ.setdefault("DMS_WORKSPACE_DIR", tempfile.mkdtemp(prefix="import-work-"))

from import_service.models import MIGRATIONS, Base  # noqa: E402


@pytest.fixture(autouse=True)
async def _clean_tables():
    eng = build_engine(DSN)
    async with eng.begin() as conn:
        await conn.execute(text('CREATE SCHEMA IF NOT EXISTS "import"'))
        await conn.run_sync(Base.metadata.create_all)
        for statement in MIGRATIONS:
            await conn.execute(text(statement))
        await conn.execute(
            text(
                'TRUNCATE "import".import_item, "import".import_run, '
                '"import".import_mapping, "import".import_connection CASCADE'
            )
        )
    await eng.dispose()
    yield


@pytest.fixture
async def session_factory():
    eng = build_engine(DSN)
    yield make_session_factory(eng)
    await eng.dispose()
