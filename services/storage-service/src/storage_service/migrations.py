"""Schema migrations of storage-service (P105-S55, ADR 0260 option B).

`storage-0001` is the baseline: every statement the service ran in its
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

from storage_service.models import Base

SCHEMA = "storage"


async def _baseline(conn: AsyncConnection) -> None:
    # Retention/WORM (5.1/5.2a, P7-S1) - ad-hoc migration pattern as
    # in every other service in this phase (no Alembic).
    await conn.execute(
        text("ALTER TABLE storage.object_copy ADD COLUMN IF NOT EXISTS retention_until TIMESTAMPTZ")
    )
    # Full-jitter backoff for the retry queue (Post-Roadmap Phase 20
    # Session 6, ADR 0082) - same ad-hoc migration pattern.
    await conn.execute(
        text("ALTER TABLE storage.object_copy ADD COLUMN IF NOT EXISTS next_retry_at TIMESTAMPTZ")
    )
    # Decommissioning (Phase 40 Session 1) - same ad-hoc migration
    # pattern.
    await conn.execute(
        text(
            "ALTER TABLE storage.target_override "
            "ADD COLUMN IF NOT EXISTS decommissioned BOOLEAN NOT NULL DEFAULT FALSE"
        )
    )
    # Bulk fixity sweep (3.6 "regular fixity check", Phase 40 Session 1,
    # the shape ADR 0101's Consequences already recommended).
    await conn.execute(
        text(
            "ALTER TABLE storage.object_metadata "
            "ADD COLUMN IF NOT EXISTS next_verify_at TIMESTAMPTZ"
        )
    )


STEPS = [
    Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54"),
    # P105-S58 (ADR 0289 Decision 3): which master key wraps a copy's data
    # key. Expand: the previous release ignores the column.
    Step(
        f"{SCHEMA}-0002",
        "ALTER TABLE storage.object_copy ADD COLUMN IF NOT EXISTS encryption_key_id VARCHAR(64)",
        description="object_copy.encryption_key_id (envelope encryption)",
    ),
]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("storage-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
