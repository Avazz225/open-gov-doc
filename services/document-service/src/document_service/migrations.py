"""Schema migrations of document-service (P105-S55, ADR 0260 option B).

`document-0001` is the baseline: every statement the service ran in its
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

from document_service.models import Base

SCHEMA = "document"


async def _baseline(conn: AsyncConnection) -> None:
    # Ad-hoc schema extension (no Alembic in this early phase, see
    # CONTRIBUTING.md): `create_all` creates missing TABLES but doesn't
    # alter existing ones - `attributes` was only added in P3-S3. Idempotent
    # thanks to IF NOT EXISTS, only affects additive columns with defaults.
    await conn.execute(
        text(
            "ALTER TABLE document.document "
            "ADD COLUMN IF NOT EXISTS attributes JSON DEFAULT '{}'::json NOT NULL"
        )
    )
    # Working copies (2.3, P6-S3) - additive, nullable provenance fields,
    # same ad-hoc migration pattern as above.
    await conn.execute(
        text(
            "ALTER TABLE document.document "
            "ADD COLUMN IF NOT EXISTS derived_from_document_id VARCHAR(128) "
            "REFERENCES document.document(id)"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE document.document "
            "ADD COLUMN IF NOT EXISTS derived_from_version_number INTEGER"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE document.document "
            "ADD COLUMN IF NOT EXISTS originating_case_id VARCHAR(128)"
        )
    )
    # Retention/legal hold/forced deletion (5.2/5.2a, P7-S1) - same
    # ad-hoc migration pattern as above. `legal_hold`/`deletion_register_entry`/
    # `retention_config`/`trash_config` are new tables and are already
    # created by `create_all`.
    await conn.execute(
        text("ALTER TABLE document.document ADD COLUMN IF NOT EXISTS retention_until TIMESTAMPTZ")
    )
    await conn.execute(
        text(
            "ALTER TABLE document.document "
            "ADD COLUMN IF NOT EXISTS full_deletion BOOLEAN DEFAULT FALSE NOT NULL"
        )
    )
    # TR-ESOR deletion answer on the register entry (P104-S2, ADR 0279).
    await conn.execute(
        text(
            "ALTER TABLE document.deletion_register_entry "
            "ADD COLUMN IF NOT EXISTS preservation_note VARCHAR(1024)"
        )
    )
    # Automatic retention-expiry pseudonymization (5.2, Phase 58 Session 1).
    await conn.execute(
        text(
            "ALTER TABLE document.document "
            "ADD COLUMN IF NOT EXISTS retention_pseudonymize BOOLEAN DEFAULT FALSE NOT NULL"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE document.document "
            "ADD COLUMN IF NOT EXISTS pending_deletion_reason VARCHAR(1024)"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE document.document "
            "ADD COLUMN IF NOT EXISTS deletion_reminder_sent_at TIMESTAMPTZ"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE document.document "
            "ADD COLUMN IF NOT EXISTS reminder_notify_email VARCHAR(255)"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE document.document "
            "ADD COLUMN IF NOT EXISTS force_delete_approval_requested_at TIMESTAMPTZ"
        )
    )
    # Cascade provenance for folder trash (5.2, since P7-S1b).
    await conn.execute(
        text(
            "ALTER TABLE document.document "
            "ADD COLUMN IF NOT EXISTS deleted_via_folder_id VARCHAR(128)"
        )
    )
    # Records disposal (5.6, since P7-S3) - same ad-hoc migration pattern.
    await conn.execute(
        text("ALTER TABLE document.document ADD COLUMN IF NOT EXISTS archive_after TIMESTAMPTZ")
    )
    await conn.execute(
        text("ALTER TABLE document.document ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ")
    )
    await conn.execute(
        text("ALTER TABLE document.document ADD COLUMN IF NOT EXISTS archive_format VARCHAR(16)")
    )
    await conn.execute(
        text("ALTER TABLE document.document ADD COLUMN IF NOT EXISTS dehydrated_at TIMESTAMPTZ")
    )
    # Personal trash (2.5, P15-S1) - same ad-hoc migration pattern.
    await conn.execute(
        text("ALTER TABLE document.document ADD COLUMN IF NOT EXISTS deleted_by VARCHAR(128)")
    )
    # Locked-document reminder (post-roadmap phase 30 session 4, ADR
    # 0111) - same ad-hoc migration pattern.
    await conn.execute(
        text(
            "ALTER TABLE document.document_lock "
            "ADD COLUMN IF NOT EXISTS reminder_sent_at TIMESTAMPTZ"
        )
    )
    # Deletion-reason catalog (post-roadmap phase 31 session 1, ADR
    # 0112) - same ad-hoc migration pattern.
    await conn.execute(
        text(
            "ALTER TABLE document.retention_config "
            "ADD COLUMN IF NOT EXISTS deletion_reason_catalog JSON DEFAULT '[]'::json NOT NULL"
        )
    )
    # Aussonderung (P105-S14, ADR 0285) - same pattern.
    await conn.execute(
        text(
            "ALTER TABLE document.retention_config "
            "ADD COLUMN IF NOT EXISTS aussonderung_active BOOLEAN DEFAULT false NOT NULL"
        )
    )
    # Draft / pre-registration lifecycle (post-roadmap phase 31 session
    # 2, ADR 0113): backfill only runs the very first time the column is
    # added - on every later startup `registered_at IS NULL` for a real
    # (still unregistered) draft must be left untouched, so this can't
    # be a plain unconditional "backfill nulls" statement like the
    # simpler ad-hoc migrations above.
    registered_at_exists = await conn.execute(
        text(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = 'document' AND table_name = 'document' "
            "AND column_name = 'registered_at'"
        )
    )
    if registered_at_exists.scalar() is None:
        await conn.execute(
            text("ALTER TABLE document.document ADD COLUMN registered_at TIMESTAMPTZ")
        )
        await conn.execute(text("UPDATE document.document SET registered_at = created_at"))
    # Classification level (14.2, post-roadmap phase 31 session 3, ADR
    # 0114) - purely additive, nullable columns on both tables, no
    # backfill needed (`NULL` correctly means "unclassified" for every
    # pre-existing row, unlike `registered_at` above).
    await conn.execute(
        text(
            "ALTER TABLE document.document "
            "ADD COLUMN IF NOT EXISTS classification_level VARCHAR(32)"
        )
    )
    await conn.execute(
        text(
            "ALTER TABLE document.document_version "
            "ADD COLUMN IF NOT EXISTS classification_level VARCHAR(32)"
        )
    )
    # Typed cross-reference (14.2, post-roadmap phase 31 session 4, ADR
    # 0115) - same ad-hoc migration pattern.
    await conn.execute(
        text("ALTER TABLE document.document ADD COLUMN IF NOT EXISTS derivation_type VARCHAR(32)")
    )
    # Schema drift correction (P15-S1, found live): in long-running
    # installations (including this dev environment), `object_type_id`
    # from a very early project phase still carries the VARCHAR type from
    # back then, even though the model has long since declared `Integer`
    # - `create_all` never changes the type of already-existing columns.
    # Unnoticeable with simple equality comparisons (implicit cast by
    # asyncpg), but `object_type_id NOT IN (...)` (new for the classified
    # documents trash filter) then fails with "operator does not exist:
    # character varying <> integer". Only executed when the column type
    # actually still differs (no lock/rewrite on every startup on
    # installations that are already corrected).
    drift = await conn.execute(
        text(
            "SELECT data_type FROM information_schema.columns "
            "WHERE table_schema = 'document' AND table_name = 'document' "
            "AND column_name = 'object_type_id'"
        )
    )
    if drift.scalar() == "character varying":
        await conn.execute(
            text(
                "ALTER TABLE document.document ALTER COLUMN object_type_id "
                "TYPE INTEGER USING object_type_id::integer"
            )
        )
    # Output stamping (post-roadmap phase 31 session 6, ADR 0117) - same
    # ad-hoc migration pattern. `export_config` is a pre-existing
    # singleton row (phase 28), so `NOT NULL DEFAULT ...` is needed here
    # (unlike a fresh table) to satisfy it retroactively.
    for statement in (
        "ALTER TABLE document.export_config "
        "ADD COLUMN IF NOT EXISTS stamp_enabled BOOLEAN DEFAULT FALSE NOT NULL",
        "ALTER TABLE document.export_config "
        "ADD COLUMN IF NOT EXISTS stamp_type VARCHAR(16) DEFAULT 'qr' NOT NULL",
        "ALTER TABLE document.export_config "
        "ADD COLUMN IF NOT EXISTS stamp_value_template VARCHAR(256) "
        "DEFAULT '{kennzeichen}' NOT NULL",
        "ALTER TABLE document.export_config "
        "ADD COLUMN IF NOT EXISTS stamp_position VARCHAR(16) DEFAULT 'bottom-right' NOT NULL",
        "ALTER TABLE document.folder_export_job "
        "ADD COLUMN IF NOT EXISTS stamp_enabled BOOLEAN DEFAULT FALSE NOT NULL",
        "ALTER TABLE document.folder_export_job "
        "ADD COLUMN IF NOT EXISTS stamp_type VARCHAR(16) DEFAULT 'qr' NOT NULL",
        "ALTER TABLE document.folder_export_job "
        "ADD COLUMN IF NOT EXISTS stamp_value_template VARCHAR(256) "
        "DEFAULT '{kennzeichen}' NOT NULL",
        "ALTER TABLE document.folder_export_job "
        "ADD COLUMN IF NOT EXISTS stamp_position VARCHAR(16) DEFAULT 'bottom-right' NOT NULL",
        # Annotations (P102-S3, ADR 0275).
        "ALTER TABLE document.folder_export_job "
        "ADD COLUMN IF NOT EXISTS annotations VARCHAR(16) DEFAULT 'none' NOT NULL",
        "ALTER TABLE document.document_annotation "
        "ADD COLUMN IF NOT EXISTS author_name VARCHAR(256)",
        # Provenance of imported records (P105-S2, ADR 0283).
        "ALTER TABLE document.document ADD COLUMN IF NOT EXISTS provenance JSON",
        "ALTER TABLE document.document_version ADD COLUMN IF NOT EXISTS provenance JSON",
    ):
        await conn.execute(text(statement))


async def _paper_items(conn: AsyncConnection) -> None:
    """Paper items (P108-S6, ADR 0292 Decision 3): medium, location and
    lending on a document. Additive, with a default."""
    for statement in (
        "ALTER TABLE document.document "
        "ADD COLUMN IF NOT EXISTS medium VARCHAR(16) DEFAULT 'electronic' NOT NULL",
        "ALTER TABLE document.document ADD COLUMN IF NOT EXISTS location_key VARCHAR(128)",
        "ALTER TABLE document.document ADD COLUMN IF NOT EXISTS lent_to VARCHAR(255)",
        "ALTER TABLE document.document ADD COLUMN IF NOT EXISTS lent_by VARCHAR(128)",
        "ALTER TABLE document.document ADD COLUMN IF NOT EXISTS lent_at TIMESTAMPTZ",
        "ALTER TABLE document.document ADD COLUMN IF NOT EXISTS lent_due DATE",
        "ALTER TABLE document.document ADD COLUMN IF NOT EXISTS lending_reminded_at TIMESTAMPTZ",
        "CREATE INDEX IF NOT EXISTS ix_document_lent_due ON document.document (lent_due) "
        "WHERE lent_due IS NOT NULL",
    ):
        await conn.execute(text(statement))


STEPS = [
    Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54"),
    Step(f"{SCHEMA}-0002", _paper_items, description="paper items: medium, location, lending"),
]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("document-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
