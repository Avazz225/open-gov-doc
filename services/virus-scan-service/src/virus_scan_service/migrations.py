"""Schema migrations of virus-scan-service (P105-S55, ADR 0260 option B).

`virus_scan-0001` is the baseline: every statement the service ran in its
lifespan up to P105-S54, unchanged and idempotent, so an installation of any
age converges once and is then recorded. A new schema change is a new step
appended to `STEPS` (never an edit of a released one); a drop, `NOT NULL` or
type change is a `contract` step, allowed by `DMS_SCHEMA_CONTRACT_UP_TO`.
"""

import os

from dms_common.version import component_version
from dms_db_base import MigrationRunner, Step
from sqlalchemy import text  # noqa: F401 - used by the steps
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from virus_scan_service.models import Base

SCHEMA = "virus_scan"


async def _baseline(conn: AsyncConnection) -> None:
    # Quarantine area (2.5, P15-S2): `create_all` does not retroactively
    # add new columns to an already existing table (no Alembic in this
    # project, see document-service main.py for the same idiom) -
    # idempotent ADD COLUMN IF NOT EXISTS migration.
    await conn.execute(
        text("ALTER TABLE virus_scan.scan_result ADD COLUMN IF NOT EXISTS resolved_by VARCHAR(128)")
    )
    await conn.execute(
        text("ALTER TABLE virus_scan.scan_result ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMPTZ")
    )


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("virus-scan-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
