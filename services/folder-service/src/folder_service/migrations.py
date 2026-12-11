"""Schema migrations of folder-service (P105-S55, ADR 0260 option B).

`folder-0001` is the baseline: every statement the service ran in its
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

from folder_service.models import Base

SCHEMA = "folder"


async def _baseline(conn: AsyncConnection) -> None:
    # Ad-hoc schema extension (no Alembic in this early phase, see
    # CONTRIBUTING.md) - retention/legal hold/forced deletion (5.2/5.2a,
    # since P7-S1b), same pattern as document-service (P7-S1).
    await conn.execute(
        text("ALTER TABLE folder.folder ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ")
    )
    await conn.execute(
        text(
            "ALTER TABLE folder.folder ADD COLUMN IF NOT EXISTS deleted_via_folder_id VARCHAR(128)"
        )
    )
    await conn.execute(
        text("ALTER TABLE folder.folder ADD COLUMN IF NOT EXISTS retention_until TIMESTAMPTZ")
    )
    await conn.execute(
        text(
            "ALTER TABLE folder.folder "
            "ADD COLUMN IF NOT EXISTS full_deletion BOOLEAN DEFAULT FALSE NOT NULL"
        )
    )
    # Automatic retention-expiry pseudonymization (5.2, Phase 58 Session 1).
    await conn.execute(
        text(
            "ALTER TABLE folder.folder "
            "ADD COLUMN IF NOT EXISTS retention_pseudonymize BOOLEAN DEFAULT FALSE NOT NULL"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE folder.folder "
            "ADD COLUMN IF NOT EXISTS pending_deletion_reason VARCHAR(1024)"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE folder.folder "
            "ADD COLUMN IF NOT EXISTS deletion_reminder_sent_at TIMESTAMPTZ"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE folder.folder ADD COLUMN IF NOT EXISTS reminder_notify_email VARCHAR(255)"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE folder.folder "
            "ADD COLUMN IF NOT EXISTS force_delete_approval_requested_at TIMESTAMPTZ"
        )
    )
    # Filing structure (P91-S2b, ADR 0255): area roots outside it.
    await conn.execute(
        text(
            "ALTER TABLE folder.folder "
            "ADD COLUMN IF NOT EXISTS structure_exempt BOOLEAN NOT NULL DEFAULT false"
        )
    )
    # Personal trash (2.5, P15-S1) - same ad-hoc migration pattern.
    await conn.execute(
        text("ALTER TABLE folder.folder ADD COLUMN IF NOT EXISTS deleted_by VARCHAR(128)")
    )
    # Deletion-reason catalog (post-roadmap phase 31 session 1, ADR
    # 0112) - same ad-hoc migration pattern.
    await conn.execute(
        text(
            "ALTER TABLE folder.retention_config "
            "ADD COLUMN IF NOT EXISTS deletion_reason_catalog JSON DEFAULT '[]'::json NOT NULL"
        )
    )
    # Aussonderung (P105-S14, ADR 0285) - same ad-hoc pattern.
    await conn.execute(
        text(
            "ALTER TABLE folder.retention_config "
            "ADD COLUMN IF NOT EXISTS aussonderung_active BOOLEAN DEFAULT false NOT NULL"
        )
    )


async def _aktenplan(conn: AsyncConnection) -> None:
    """Files at Aktenplan units (P109-S6, ADR 0293 Decision 5)."""
    for column in (
        "aktenplan_unit_id VARCHAR(36)",
        "kennzeichen VARCHAR(256)",
        "aussonderungsart VARCHAR(1)",
    ):
        await conn.execute(text(f"ALTER TABLE folder.folder ADD COLUMN IF NOT EXISTS {column}"))
    await conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_folder_folder_aktenplan_unit_id "
            "ON folder.folder (aktenplan_unit_id)"
        )
    )


STEPS = [
    Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54"),
    Step(f"{SCHEMA}-0002", _aktenplan, description="files at Aktenplan units"),
]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("folder-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
