import os

import pytest
from dms_db_base import build_engine, make_session_factory
from reporting_service.models import Base
from sqlalchemy import text

DSN = os.environ.get(
    "TEST_POSTGRES_DSN",
    "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms",
)
# Erzwingt dieselbe DB für die App-Settings (liest DMS_POSTGRES_DSN) wie für die
# Test-Fixtures oben - sonst testet TestClient(app) unbemerkt gegen die Live-DB,
# siehe PROGRESS.md "Tooling & Testing" (P5-S2-Datenverlust, P5b-S6-Leck).
os.environ["DMS_POSTGRES_DSN"] = DSN


@pytest.fixture(autouse=True)
async def _clean_tables():
    eng = build_engine(DSN)
    async with eng.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS reporting"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("TRUNCATE reporting.document_created_event"))
        await conn.execute(text("TRUNCATE reporting.report_schedule CASCADE"))
        await conn.execute(text("TRUNCATE reporting.report_run"))
    await eng.dispose()
    yield


@pytest.fixture
async def engine():
    eng = build_engine(DSN)
    async with eng.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS reporting"))
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest.fixture
async def session(engine):
    factory = make_session_factory(engine)
    async with factory() as s:
        yield s


@pytest.fixture(autouse=True)
def _no_rendering_service(monkeypatch):
    """P105-S24: PDF reports go to rendering-service for a tagged PDF; tests
    don't reach out to a live one (test_reports.py checks the call itself)."""
    from reporting_service import main

    monkeypatch.setattr(main.settings, "rendering_service_base_url", None)
