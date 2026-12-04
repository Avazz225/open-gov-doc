"""Schema migrations of reporting-service (P105-S55, ADR 0260 option B).

`reporting-0001` is the baseline: every statement the service ran in its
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

from reporting_service.models import Base

SCHEMA = "reporting"


async def _baseline(conn: AsyncConnection) -> None:
    # Ad-hoc schema extension (no Alembic, see CONTRIBUTING.md):
    # `last_status`/`last_error` only added in Phase 53 Session 3,
    # `create_all` only creates missing tables, not missing columns on
    # existing ones - same established pattern as e.g. permission-
    # service's own `ADD COLUMN IF NOT EXISTS` migrations.
    await conn.execute(
        text(
            "ALTER TABLE reporting.report_schedule ADD COLUMN IF NOT EXISTS last_status VARCHAR(16)"
        )
    )
    await conn.execute(
        text("ALTER TABLE reporting.report_schedule ADD COLUMN IF NOT EXISTS last_error TEXT")
    )


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("reporting-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
