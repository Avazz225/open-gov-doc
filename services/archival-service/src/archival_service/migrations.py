"""Schema migrations of archival-service (P105-S55, ADR 0260 option B).

`archival-0001` is the baseline: every statement the service ran in its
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

from archival_service.models import Base
from archival_service.preservation import migrations as preservation_migrations

SCHEMA = "archival"


async def _baseline(conn: AsyncConnection) -> None:
    # Ad-hoc migration for already-running installations (Post-Roadmap
    # Phase 20 Session 2, ADR 0078) - `create_all` creates new tables but
    # does not alter existing ones. `IF NOT EXISTS` makes this idempotent;
    # affects only additive columns with defaults (same pattern as
    # document-service's `main.py` lifespan).
    await conn.execute(
        text(
            "ALTER TABLE archival.archival_transfer "
            "ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 0"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE archival.archival_transfer "
            "ADD COLUMN IF NOT EXISTS next_retry_at TIMESTAMPTZ"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE archival.case_archival_transfer "
            "ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 0"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE archival.case_archival_transfer "
            "ADD COLUMN IF NOT EXISTS next_retry_at TIMESTAMPTZ"
        )
    )
    # P104-S2/S3 (ADR 0279): columns added to the preservation tables
    # after they first shipped.
    await preservation_migrations.apply(conn)
    # P105-S15 (ADR 0285): an Aussonderung message may belong to an Abgabe.
    await conn.execute(
        text(
            "ALTER TABLE archival.aussonderung_message "
            "ADD COLUMN IF NOT EXISTS abgabe_id VARCHAR(36)"
        )
    )


async def _encryption_key_ids(conn) -> None:
    for table in ("archival_transfer", "case_archival_transfer"):
        await conn.execute(
            text(
                f"ALTER TABLE archival.{table} "
                "ADD COLUMN IF NOT EXISTS encryption_key_id VARCHAR(64)"
            )
        )


STEPS = [
    Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54"),
    # P107-S4 (ADR 0291): which key an archive copy names. Expand: the
    # previous release ignores the column.
    Step(
        f"{SCHEMA}-0002",
        _encryption_key_ids,
        description="archive copies' encryption_key_id (key rotation)",
    ),
]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("archival-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
