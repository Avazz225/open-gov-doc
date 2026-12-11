"""Schema migrations of object-type-service (P105-S55, ADR 0260 option B).

`object_type-0001` is the baseline: every statement the service ran in its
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

from object_type_service.models import Base

SCHEMA = "object_type"


async def _baseline(conn: AsyncConnection) -> None:
    # Ad-hoc schema extension (no Alembic at this early phase, see
    # CONTRIBUTING.md): `create_all` creates missing TABLES, but doesn't
    # alter existing ones - both columns were only added in P5b-S1 (2.2a).
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type ADD COLUMN IF NOT EXISTS allowed_parent_types JSON"
        )
    )
    await conn.execute(
        text("ALTER TABLE object_type.object_type ADD COLUMN IF NOT EXISTS icon VARCHAR(64)")
    )
    # Reference number generator columns (P5e-S1) - `object_type_sequence`
    # is a new table and is already created by `create_all`.
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type "
            "ADD COLUMN IF NOT EXISTS kennzeichen_format VARCHAR(256)"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type "
            "ADD COLUMN IF NOT EXISTS kennzeichen_display_override BOOLEAN"
        )
    )
    # Minimum signature level (3.10, P6-S7) - same ad-hoc migration pattern.
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type "
            "ADD COLUMN IF NOT EXISTS required_signature_level VARCHAR(8)"
        )
    )
    # Retention (5.2, P7-S1) - same ad-hoc migration pattern.
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type "
            "ADD COLUMN IF NOT EXISTS default_retention_days INTEGER"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type "
            "ADD COLUMN IF NOT EXISTS deletion_reason_required_override BOOLEAN"
        )
    )
    # Records disposal (5.6, P7-S3) - same ad-hoc migration pattern.
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type "
            "ADD COLUMN IF NOT EXISTS default_archive_after_days INTEGER"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type "
            "ADD COLUMN IF NOT EXISTS archive_encryption_enabled BOOLEAN NOT NULL DEFAULT false"
        )
    )
    # Classified-documents classification (2.5, P15-S1, multi-level since
    # P17-S2) - same ad-hoc migration pattern. `is_classified` (the
    # purely binary predecessor field up to P17-S1) is deliberately no
    # longer created here - an already-running installation keeps the
    # old column unused in the DB (no data loss, no destructive
    # migration), and a fresh stack never creates it in the first place.
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type "
            "ADD COLUMN IF NOT EXISTS classification_level VARCHAR(32)"
        )
    )
    # Status-transition rules (4.5/7.1, Phase 45 Session 4) - same
    # ad-hoc migration pattern.
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type "
            "ADD COLUMN IF NOT EXISTS status_transitions JSON DEFAULT '[]'::json NOT NULL"
        )
    )
    # Embedded-metadata mapping (P90-S5, ADR 0258), same pattern.
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type "
            "ADD COLUMN IF NOT EXISTS metadata_mappings JSON DEFAULT '[]'::json NOT NULL"
        )
    )
    # E-invoices (P103-S2, ADR 0280), same pattern.
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type "
            "ADD COLUMN IF NOT EXISTS einvoice_default BOOLEAN DEFAULT false NOT NULL"
        )
    )
    # Evidence-preserving storage (P104-S2, ADR 0279), same pattern.
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type "
            "ADD COLUMN IF NOT EXISTS preservation VARCHAR(16) DEFAULT 'off' NOT NULL"
        )
    )
    # Aussonderung (P105-S14, ADR 0285), same pattern.
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type "
            "ADD COLUMN IF NOT EXISTS aussonderung_exempt BOOLEAN DEFAULT false NOT NULL"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type "
            "ADD COLUMN IF NOT EXISTS aussonderung_proposal VARCHAR(1)"
        )
    )
    # Enforced filing structure, parent side (P91-S2a, ADR 0255).
    for column in (
        "allowed_child_folder_types JSON",
        "allowed_document_types JSON",
        "default_child_folder_type VARCHAR(128)",
        "default_document_type VARCHAR(128)",
        "children_from_template_only BOOLEAN NOT NULL DEFAULT false",
    ):
        await conn.execute(
            text(f"ALTER TABLE object_type.object_type ADD COLUMN IF NOT EXISTS {column}")
        )


async def _office_properties(conn: AsyncConnection) -> None:
    """Office properties per document type (P108-S7, ADR 0292)."""
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type "
            "ADD COLUMN IF NOT EXISTS office_properties JSON DEFAULT '[]'::json NOT NULL"
        )
    )


async def _aktenplan_files(conn: AsyncConnection) -> None:
    """Files at Aktenplan units (P109-S6, ADR 0293 Decision 5)."""
    await conn.execute(
        text(
            "ALTER TABLE object_type.object_type ADD COLUMN IF NOT EXISTS "
            "requires_aktenplan_unit BOOLEAN NOT NULL DEFAULT false"
        )
    )


STEPS = [
    Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54"),
    Step(f"{SCHEMA}-0002", _office_properties, description="office properties per type"),
    Step(f"{SCHEMA}-0003", _aktenplan_files, description="folder types requiring a unit"),
]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("object-type-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
