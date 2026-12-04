"""Schema migrations of registry-service (P105-S55, ADR 0260 option B).

`registry-0001` is the baseline: every statement the service ran in its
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

from registry_service.models import Base

SCHEMA = "registry"


async def _baseline(conn: AsyncConnection) -> None:
    # `create_all` creates missing TABLES but does not alter existing
    # ones - `status` (drain mechanism, 10.5/3.8, P10-S2) was only added
    # afterward, same additive ad-hoc migration pattern as e.g.
    # document-service. Idempotent thanks to IF NOT EXISTS.
    await conn.execute(
        text(
            "ALTER TABLE registry.service_instance "
            "ADD COLUMN IF NOT EXISTS status VARCHAR(16) DEFAULT 'active' NOT NULL"
        )
    )
    # Sensor catalog (10.1, P11-S1) - same additive pattern.
    await conn.execute(
        text(
            "ALTER TABLE registry.service_instance "
            "ADD COLUMN IF NOT EXISTS sensors JSON DEFAULT '[]'::json NOT NULL"
        )
    )
    # Logger catalog (P97-S1, ADR 0267) - same additive pattern.
    await conn.execute(
        text(
            "ALTER TABLE registry.service_instance "
            "ADD COLUMN IF NOT EXISTS loggers JSON DEFAULT '[]'::json NOT NULL"
        )
    )
    # Applied log levels per instance (P101-S4), from the heartbeat.
    await conn.execute(
        text("ALTER TABLE registry.service_instance ADD COLUMN IF NOT EXISTS log_levels JSON")
    )


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("registry-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
