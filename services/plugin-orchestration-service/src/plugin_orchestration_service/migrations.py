"""Schema migrations of plugin-orchestration-service (P105-S55, ADR 0260 option B).

`orchestration-0001` is the baseline: every statement the service ran in its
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

from plugin_orchestration_service.models import Base

SCHEMA = "orchestration"


async def _baseline(conn: AsyncConnection) -> None:
    # `create_all` legt fehlende TABELLEN an, aendert aber keine
    # bestehenden - `placement_method` (Plattform-Scheduler-Erkennung,
    # 3.8, P10-S2) kam erst nachtraeglich dazu, gleiches additive
    # Ad-hoc-Migrationsmuster wie z. B. document-service. Idempotent
    # dank IF NOT EXISTS.
    await conn.execute(
        text(
            "ALTER TABLE orchestration.placement_decision "
            "ADD COLUMN IF NOT EXISTS placement_method VARCHAR(32) DEFAULT 'ffd' NOT NULL"
        )
    )


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("plugin-orchestration-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
