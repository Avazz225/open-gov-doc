"""Schema migrations of case-service (P105-S55, ADR 0260 option B).

`case-0001` is the baseline: every statement the service ran in its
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

from case_service.models import Base

SCHEMA = "case"


async def _baseline(conn: AsyncConnection) -> None:
    # Records disposal (5.6, since P7-S3b) - ad-hoc migration like
    # everywhere in this system (no Alembic), "case" must continue to
    # be quoted.
    await conn.execute(
        text('ALTER TABLE "case".cases ADD COLUMN IF NOT EXISTS archive_after TIMESTAMPTZ')
    )
    await conn.execute(
        text('ALTER TABLE "case".cases ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ')
    )
    # Destruction (P89-S1, ADR 0235) - same ad-hoc migration pattern.
    for column, ddl in (
        ("cases", "retention_until TIMESTAMPTZ"),
        ("cases", "full_deletion BOOLEAN NOT NULL DEFAULT FALSE"),
        ("cases", "destroyed_at TIMESTAMPTZ"),
        ("case_archival_config", "default_retention_days_after_archived INTEGER"),
        ("case_archival_config", "default_full_deletion BOOLEAN NOT NULL DEFAULT FALSE"),
    ):
        await conn.execute(text(f'ALTER TABLE "case".{column} ADD COLUMN IF NOT EXISTS {ddl}'))
    # Case number (2.3/2.5, P15-S3) - same ad-hoc migration pattern.
    await conn.execute(
        text('ALTER TABLE "case".cases ADD COLUMN IF NOT EXISTS vorgangsnummer VARCHAR(64)')
    )
    # Draft / pre-registration lifecycle (post-roadmap phase 31 session
    # 2, ADR 0113): backfill only runs the very first time the column is
    # added - unlike `vorgangsnummer` above (deliberately never
    # backfilled), every already-existing case IS considered already
    # registered (it already has a real Vorgangsnummer or predates the
    # numbering scheme entirely, either way it's not a genuine new-style
    # draft) - but only at that one first-add moment, never again, or a
    # real still-unregistered draft's `NULL` would be overwritten on
    # every later restart.
    registered_at_exists = await conn.execute(
        text(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = 'case' AND table_name = 'cases' "
            "AND column_name = 'registered_at'"
        )
    )
    if registered_at_exists.scalar() is None:
        await conn.execute(text('ALTER TABLE "case".cases ADD COLUMN registered_at TIMESTAMPTZ'))
        await conn.execute(text('UPDATE "case".cases SET registered_at = created_at'))


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("case-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
