"""Schema migrations of workflow-service (P105-S55, ADR 0260 option B).

`workflow-0001` is the baseline: every statement the service ran in its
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

from workflow_service.models import Base

SCHEMA = "workflow"


async def _baseline(conn: AsyncConnection) -> None:
    # Process versioning (P6-S8): `name` was previously globally unique,
    # is now the process family key - uniqueness has since applied to
    # (name, version). `create_all` only creates missing TABLES/
    # constraints for new deployments but doesn't alter existing ones -
    # hence ad hoc for already-existing databases (no Alembic in this
    # early phase, see CONTRIBUTING.md). Postgres has no
    # `ADD CONSTRAINT IF NOT EXISTS`, but it does have
    # `DROP CONSTRAINT IF EXISTS` and `CREATE UNIQUE INDEX IF NOT EXISTS`
    # - a unique index is equivalent to the former unique constraint
    # enforcement.
    await conn.execute(
        text(
            "ALTER TABLE workflow.process_definition "
            "ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1"
        )
    )
    # Circulation templates (P93-S3, ADR 0249).
    await conn.execute(
        text(
            "ALTER TABLE workflow.process_definition "
            "ADD COLUMN IF NOT EXISTS is_circulation BOOLEAN NOT NULL DEFAULT false"
        )
    )
    # Lane bindings (P93-S1, ADR 0249).
    await conn.execute(
        text(
            "ALTER TABLE workflow.process_definition "
            "ADD COLUMN IF NOT EXISTS lane_bindings JSON NOT NULL DEFAULT '{}'"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE workflow.process_definition "
            "DROP CONSTRAINT IF EXISTS process_definition_name_key"
        )
    )
    await conn.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_process_definition_name_version "
            "ON workflow.process_definition (name, version)"
        )
    )
    # Federation Hub (P6-S9): `federation_task.handover_id` was initially
    # unique on its own - but in the self-loopback smoke test (an
    # installation hands over to itself), both the outbound and the
    # inbound row carry the same `handover_id` in the same database, see
    # `models.FederationTask`. Uniqueness has since applied to
    # `(handover_id, direction)` - the same idempotent migration pattern
    # as for the process definition versioning above.
    await conn.execute(
        text("DROP INDEX IF EXISTS workflow.ix_workflow_federation_task_handover_id")
    )
    await conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_workflow_federation_task_handover_id "
            "ON workflow.federation_task (handover_id)"
        )
    )
    await conn.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_federation_task_handover_direction "
            "ON workflow.federation_task (handover_id, direction)"
        )
    )
    # Signature-based Hub authentication instead of API key (P13-S4,
    # ADR 0039) - `api_key` is removed in the same step instead of being
    # deliberately deferred: the old model is fully replaced here, no
    # rolling-update scenario between old/new to consider, see the same
    # reasoning in `federation_hub_service.main`.
    await conn.execute(
        text("ALTER TABLE workflow.federation_identity DROP COLUMN IF EXISTS api_key")
    )
    # Claim-abandonment notification (Post-Roadmap Phase 35 Session 3,
    # ADR 0145) - same ad-hoc migration pattern.
    await conn.execute(
        text(
            "ALTER TABLE workflow.task_claim "
            "ADD COLUMN IF NOT EXISTS expiry_notified_at TIMESTAMPTZ"
        )
    )
    # DMS-to-DMS XDOMEA handoff (Post-Roadmap Phase 43 Session 1, ADR
    # 0147/ADR 0159): an inbound `FederationTask` row for the reserved
    # `xdomea.case_handoff` process type never starts a local
    # `ProcessInstance` (see `models.FederationTask`), so the
    # previously-required FK must become nullable - same idempotent
    # migration pattern as above (`DROP NOT NULL` is a no-op if the
    # column is already nullable).
    await conn.execute(
        text("ALTER TABLE workflow.federation_task ALTER COLUMN process_instance_id DROP NOT NULL")
    )
    # Optimistic concurrency for `ProcessInstance.workflow_state`
    # (Phase 60 Session 3, ADR 0185) - named `workflow_version`, NOT
    # `version`, to avoid any confusion with `process_definition.
    # version` above (an unrelated, pre-existing field: BPMN process
    # FAMILY versioning, not per-row optimistic concurrency). Same
    # idempotent migration pattern as above.
    await conn.execute(
        text(
            "ALTER TABLE workflow.process_instance "
            "ADD COLUMN IF NOT EXISTS workflow_version INTEGER NOT NULL DEFAULT 0"
        )
    )
    # Ready-task index (P95-S1b): NULL marks an instance not indexed yet,
    # filled in by `backfill_ready_task_index` below.
    await conn.execute(
        text(
            "ALTER TABLE workflow.process_instance ADD COLUMN IF NOT EXISTS waits_on_timer BOOLEAN"
        )
    )
    # Who is responsible for an unclaimed task (P95-S1f).
    for column in ("responsible_type VARCHAR(16)", "responsible VARCHAR(256)"):
        await conn.execute(
            text(f"ALTER TABLE workflow.ready_task ADD COLUMN IF NOT EXISTS {column}")
        )
    await conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_ready_task_responsible "
            "ON workflow.ready_task (responsible_type, responsible)"
        )
    )
    # `GET /tasks`' order, so a page is an index scan with a stop.
    await conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_ready_task_page "
            "ON workflow.ready_task (instance_created_at DESC, instance_id, position)"
        )
    )


async def _route_outcomes(conn: AsyncConnection) -> None:
    """Geschäftsgang verbs (P109-S2, ADR 0293): outcome, Votum, the versions
    seen and the refused steps a Rücklauf hands back."""
    for statement in (
        "ALTER TABLE workflow.circulation_step ADD COLUMN IF NOT EXISTS outcome VARCHAR(32)",
        "ALTER TABLE workflow.circulation_step ADD COLUMN IF NOT EXISTS votum TEXT",
        "ALTER TABLE workflow.circulation_step ADD COLUMN IF NOT EXISTS versions_seen JSON",
        "ALTER TABLE workflow.circulation_step ADD COLUMN IF NOT EXISTS refers_to JSON",
    ):
        await conn.execute(text(statement))


async def _signing_basis(conn: AsyncConnection) -> None:
    """Signing authority (P109-S3, ADR 0293): i.A./i.V. and for whom."""
    for statement in (
        "ALTER TABLE workflow.circulation_step ADD COLUMN IF NOT EXISTS signing_basis VARCHAR(8)",
        "ALTER TABLE workflow.circulation_step ADD COLUMN IF NOT EXISTS acting_for VARCHAR(256)",
    ):
        await conn.execute(text(statement))


STEPS = [
    Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54"),
    Step(f"{SCHEMA}-0002", _route_outcomes, description="route outcomes and parallel steps"),
    Step(f"{SCHEMA}-0003", _signing_basis, description="signing basis of a step"),
]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("workflow-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
