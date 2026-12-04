"""Schema migrations of signature-service (P105-S55, ADR 0260 option B).

`signature-0001` is the baseline: every statement the service ran in its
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

from signature_service.models import Base

SCHEMA = "signature"


async def _baseline(conn: AsyncConnection) -> None:
    # PAdES-B-LTA (3.10, Post-Roadmap Phase 41 Session 1) - ad-hoc
    # migration like everywhere in this system (no Alembic).
    await conn.execute(
        text(
            "ALTER TABLE signature.signature "
            "ADD COLUMN IF NOT EXISTS last_timestamped_at TIMESTAMPTZ"
        )
    )
    # P92-S2 additions to the tables from P92-S1.
    for statement in (
        "ALTER TABLE signature.incoming_validation_config "
        "ADD COLUMN IF NOT EXISTS eu_trusted_lists BOOLEAN NOT NULL DEFAULT TRUE",
        "ALTER TABLE signature.incoming_signature_validation "
        "ADD COLUMN IF NOT EXISTS qc_type VARCHAR(8)",
        "ALTER TABLE signature.incoming_signature_validation "
        "ADD COLUMN IF NOT EXISTS report_key VARCHAR(512)",
    ):
        await conn.execute(text(statement))


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("signature-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
