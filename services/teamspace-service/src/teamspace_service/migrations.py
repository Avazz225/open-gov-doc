"""Schema migrations of teamspace-service (P105-S55, ADR 0260 option B).

`teamspace-0001` is the baseline: every statement the service ran in its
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

from teamspace_service.models import Base

SCHEMA = "teamspace"


async def _baseline(conn: AsyncConnection) -> None:
    # Ad-hoc schema extension (no Alembic in this early phase, see
    # CONTRIBUTING.md): `create_all` creates missing TABLES (like the
    # new `teamspace_ad_group_binding` above) but doesn't alter an
    # already-existing one - `source_ad_group_name` is new in
    # Post-Roadmap Phase 74 Session 3 (ADR 0160/ADR 0217). Idempotent
    # thanks to IF NOT EXISTS.
    await conn.execute(
        text(
            "ALTER TABLE teamspace.teamspace_member "
            "ADD COLUMN IF NOT EXISTS source_ad_group_name VARCHAR(256)"
        )
    )


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("teamspace-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
