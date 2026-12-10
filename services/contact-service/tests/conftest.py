import os

import httpx
import pytest
from dms_db_base import build_engine
from sqlalchemy import text

DSN = os.environ.get(
    "TEST_POSTGRES_DSN",
    "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms",
)
# Same DB for the app settings as for the fixtures (see PROGRESS.md "Tooling
# & Testing": the P5-S2 data loss).
os.environ["DMS_POSTGRES_DSN"] = DSN
PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")

EDITOR = "contact-service-tests-editor"
ADMIN = "contact-service-tests-admin"
READER = "contact-service-tests-reader"  # only "everyone"

from contact_service import migrations  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
async def _grant_roles():
    async with httpx.AsyncClient(base_url=PERMISSION_SERVICE_URL, timeout=30) as pc:
        roles = {r["name"]: r["id"] for r in (await pc.get("/roles")).json()}
        for principal, role in ((EDITOR, "contacts-editors"), (ADMIN, "domain-admin-contacts")):
            existing = (
                await pc.get("/role-assignments", params={"principal_id": principal})
            ).json()
            if any(a["role_id"] == roles[role] for a in existing):
                continue
            (
                await pc.post(
                    "/role-assignments",
                    json={
                        "principal_type": "user",
                        "principal_id": principal,
                        "role_id": roles[role],
                        "resource_id": "root",
                    },
                )
            ).raise_for_status()


@pytest.fixture(autouse=True)
async def _clean_tables():
    eng = build_engine(DSN)
    await migrations.build_runner(eng).run()
    async with eng.begin() as conn:
        await conn.execute(text("TRUNCATE contact.contact_link, contact.contact CASCADE"))
    await eng.dispose()
    yield
