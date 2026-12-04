"""Schema migrations of federation-hub-service (P105-S55, ADR 0260 option B).

`federation-0001` is the baseline: every statement the service ran in its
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

from federation_hub_service.models import Base

SCHEMA = "federation"


async def _baseline(conn: AsyncConnection) -> None:
    # Ad-hoc schema extension (no Alembic in this early phase, see
    # CONTRIBUTING.md): `create_all` creates missing tables but does not
    # alter existing ones - `revoked_at`/`revoked_reason` were only added
    # in P13-S4 (ADR 0039). `api_key_hash` is removed in the same step
    # instead of being deliberately deferred (unlike the usual approach)
    # - the old API-key model is fully replaced here by
    # signature-based authentication, not phased out gradually across
    # multiple versions (no rolling-update scenario between old/new to
    # account for), and a remaining NOT-NULL column without a server
    # default would break every new insert that (rightly) no longer
    # populates it.
    await conn.execute(
        text("ALTER TABLE federation.installation ADD COLUMN IF NOT EXISTS revoked_at TIMESTAMPTZ")
    )
    await conn.execute(
        text("ALTER TABLE federation.installation ADD COLUMN IF NOT EXISTS revoked_reason TEXT")
    )
    await conn.execute(
        text("ALTER TABLE federation.installation DROP COLUMN IF EXISTS api_key_hash")
    )
    # Post-Roadmap Phase 20 Session 5 (ADR 0081): retry/backoff for the
    # initial handover delivery, analogous to the four other resilience
    # spots of this phase.
    await conn.execute(
        text(
            "ALTER TABLE federation.handover "
            "ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 0"
        )
    )
    await conn.execute(
        text("ALTER TABLE federation.handover ADD COLUMN IF NOT EXISTS next_retry_at TIMESTAMPTZ")
    )
    # Post-Roadmap Phase 21 Session 2 (ADR 0085): certificate layer on top
    # of the existing signature check, see models.py docstrings.
    await conn.execute(
        text(
            "ALTER TABLE federation.hub_identity ADD COLUMN IF NOT EXISTS ca_certificate_pem BYTEA"
        )
    )
    await conn.execute(
        text("ALTER TABLE federation.installation ADD COLUMN IF NOT EXISTS certificate_pem TEXT")
    )
    await conn.execute(
        text(
            "ALTER TABLE federation.installation "
            "ADD COLUMN IF NOT EXISTS certificate_not_after TIMESTAMPTZ"
        )
    )
    # Return-path retry (Phase 40 Session 3) - same ad-hoc migration
    # pattern as the forward-delivery `attempts`/`next_retry_at` above.
    await conn.execute(
        text(
            "ALTER TABLE federation.handover "
            "ADD COLUMN IF NOT EXISTS result_attempts INTEGER NOT NULL DEFAULT 0"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE federation.handover "
            "ADD COLUMN IF NOT EXISTS result_next_retry_at TIMESTAMPTZ"
        )
    )


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("federation-hub-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
