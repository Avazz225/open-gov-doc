"""Schema migrations of permission-service (P105-S55, ADR 0260 option B).

`permission-0001` is the baseline: every statement the service ran in its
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

from permission_service.models import Base

SCHEMA = "permission"


async def _baseline(conn: AsyncConnection) -> None:
    # Ad-hoc schema extension (no Alembic, see CONTRIBUTING.md):
    # `required_permission` was only added in P6-S5, `create_all` only
    # creates missing tables, not missing columns on existing ones.
    await conn.execute(
        text(
            "ALTER TABLE permission.approval_action_config "
            "ADD COLUMN IF NOT EXISTS required_permission VARCHAR(128)"
        )
    )
    # P90-S3 (ADR 0247), same pattern.
    await conn.execute(
        text(
            "ALTER TABLE permission.approval_action_config "
            "ADD COLUMN IF NOT EXISTS recipient_role VARCHAR(128)"
        )
    )
    # P84-S1 (ADR 0239) - cache generation, same ad-hoc pattern. Existing
    # rows get generation 0; the first invalidation moves the counter to 1,
    # so they stop counting as hits from then on.
    await conn.execute(
        text(
            "ALTER TABLE permission.effective_permission_cache "
            "ADD COLUMN IF NOT EXISTS generation BIGINT NOT NULL DEFAULT 0"
        )
    )
    # P95-S1d (ADR 0263) - the principal's generation per cache entry,
    # same ad-hoc pattern. Existing rows get 0, which matches a principal
    # without a counter row, so they stay valid.
    await conn.execute(
        text(
            "ALTER TABLE permission.effective_permission_cache "
            "ADD COLUMN IF NOT EXISTS principal_generation BIGINT NOT NULL DEFAULT 0"
        )
    )
    # Post-Roadmap Phase 35 Session 1 (ADR 0143) - same ad-hoc pattern.
    await conn.execute(
        text(
            "ALTER TABLE permission.group "
            "ADD COLUMN IF NOT EXISTS is_org_unit BOOLEAN NOT NULL DEFAULT false"
        )
    )
    # P105-S9 (ADR 0284): directory groups - same ad-hoc pattern.
    for column in (
        "source VARCHAR(16) NOT NULL DEFAULT 'local'",
        "external_id VARCHAR(128)",
        "in_directory BOOLEAN NOT NULL DEFAULT true",
    ):
        await conn.execute(text(f"ALTER TABLE permission.group ADD COLUMN IF NOT EXISTS {column}"))
    await conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_permission_group_external_id "
            "ON permission.group (external_id)"
        )
    )
    await conn.execute(
        text("ALTER TABLE permission.delegation ADD COLUMN IF NOT EXISTS grant_kind VARCHAR(32)")
    )
    # Post-Roadmap Phase 39 Session 4 (ADR 0154) - same ad-hoc pattern.
    await conn.execute(
        text(
            "ALTER TABLE permission.delegation "
            "ADD COLUMN IF NOT EXISTS scope_case_resource_ids JSON"
        )
    )
    # Phase 51 Session 1: `resource_node.parent_id` never had
    # `ON DELETE CASCADE` - a resource whose children still reference it
    # (e.g. a folder with a still-trashed document's own per-document
    # `ResourceNode`, ADR 0154) made `structure_consumer.py`'s
    # `session.delete(node)` fail with an unhandled
    # `ForeignKeyViolationError` on every delivery attempt, leaving the
    # parent's node dangling forever (see `models.py`'s `ResourceNode`
    # docstring). Postgres has no `ALTER CONSTRAINT ... ON DELETE
    # CASCADE` - drop and recreate is the only way; safe to run on every
    # startup (a few milliseconds of DDL, not a hot path), same
    # philosophy as the `ADD COLUMN IF NOT EXISTS` migrations above.
    await conn.execute(
        text(
            "ALTER TABLE permission.resource_node "
            "DROP CONSTRAINT IF EXISTS resource_node_parent_id_fkey"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE permission.resource_node "
            "ADD CONSTRAINT resource_node_parent_id_fkey "
            "FOREIGN KEY (parent_id) REFERENCES permission.resource_node (resource_id) "
            "ON DELETE CASCADE"
        )
    )


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("permission-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
