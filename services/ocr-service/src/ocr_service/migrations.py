"""Schema migrations of ocr-service (P105-S55, ADR 0260 option B).

`ocr-0001` is the baseline: every statement the service ran in its
lifespan up to P105-S54, unchanged and idempotent, so an installation of any
age converges once and is then recorded. A new schema change is a new step
appended to `STEPS` (never an edit of a released one); a drop, `NOT NULL` or
type change is a `contract` step, allowed by `DMS_SCHEMA_CONTRACT_UP_TO`.
"""

import os

from dms_common.version import component_version
from dms_db_base import MigrationRunner, Step
from ocr_service.models import Base
from sqlalchemy import text  # noqa: F401 - used by the steps
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

SCHEMA = "ocr"


async def _baseline(conn: AsyncConnection) -> None:
    # Ad-hoc schema extension (no Alembic at this early phase, see
    # CONTRIBUTING.md): `create_all` creates missing TABLES, but doesn't
    # alter existing ones - `allowed_content_types` was only added in
    # P5d-S1 (initially built as a denylist `excluded_content_types`,
    # corrected to an allowlist in the same session - the `DROP`
    # therefore does not affect any real admin settings).
    await conn.execute(
        text("ALTER TABLE ocr.ocr_config DROP COLUMN IF EXISTS excluded_content_types")
    )
    await conn.execute(
        text(
            "ALTER TABLE ocr.ocr_config "
            "ADD COLUMN IF NOT EXISTS allowed_content_types JSON DEFAULT '[]'::json NOT NULL"
        )
    )
    # Retry/backoff (Post-Roadmap Phase 20 Session 4, ADR 0080).
    await conn.execute(
        text(
            "ALTER TABLE ocr.ocr_result "
            "ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 0"
        )
    )
    await conn.execute(
        text("ALTER TABLE ocr.ocr_result ADD COLUMN IF NOT EXISTS next_retry_at TIMESTAMPTZ")
    )
    # OCR review workflow integration (Phase 45 Session 3).
    await conn.execute(
        text("ALTER TABLE ocr.ocr_result ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ")
    )
    await conn.execute(
        text("ALTER TABLE ocr.ocr_result ADD COLUMN IF NOT EXISTS reviewed_by VARCHAR(255)")
    )


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("ocr-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
