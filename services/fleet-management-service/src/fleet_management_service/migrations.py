"""Schema migrations of fleet-management-service (P105-S55, ADR 0260 option B).

`fleet-0001` is the baseline: every statement the service ran in its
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

from fleet_management_service.models import Base

SCHEMA = "fleet"


async def _baseline(conn: AsyncConnection) -> None:
    # P105-S50: S45's table, the same ad-hoc way as other services.
    for column in ("directory_entry JSON", "keycloak_urls JSON"):
        await conn.execute(text(f"ALTER TABLE fleet.tenant ADD COLUMN IF NOT EXISTS {column}"))


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("fleet-management-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
