"""Schema migrations of import-service (P105-S55, ADR 0260 option B).

`import-0001` is the baseline: every statement the service ran in its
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

from import_service.models import Base

SCHEMA = "import"


# The columns added before the runner existed (P105-S2 to S54), frozen here
# with the released baseline step (P106-S3, ADR 0290): they used to sit in
# models.py as `MIGRATIONS`, where adding a statement would have silently
# changed `import-0001`. A new column is a new step below.
_BASELINE_STATEMENTS = (
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS mapping_id VARCHAR(36)',
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS mapping JSON',
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS test_folder_id VARCHAR(128)',
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS delta_of VARCHAR(36)',
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS approval_request_id VARCHAR(64)',
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS notes JSON',
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS discarded_at TIMESTAMPTZ',
    'ALTER TABLE "import".import_item ADD COLUMN IF NOT EXISTS rights_result JSON',
    'ALTER TABLE "import".import_item ADD COLUMN IF NOT EXISTS details JSON',
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS connection_id VARCHAR(36)',
)


async def _baseline(conn: AsyncConnection) -> None:
    for statement in _BASELINE_STATEMENTS:
        await conn.execute(text(statement))


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("import-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
