"""Schema migrations of audit-service (P105-S55, ADR 0260 option B).

`audit-0001` is the baseline: every statement the service ran in its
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

from audit_service.models import Base

SCHEMA = "audit"


async def _baseline(conn: AsyncConnection) -> None:
    # Ad-hoc-Schema-Erweiterung (kein Alembic, siehe CONTRIBUTING.md) -
    # first-class Actor-Feld seit P7-S2.
    await conn.execute(
        text("ALTER TABLE audit.audit_event ADD COLUMN IF NOT EXISTS actor VARCHAR(255)")
    )
    # Stellvertretung bei Abwesenheit (4.4a, seit P14-S11) - beide Spalten
    # bewusst OHNE NOT NULL/DEFAULT-Klausel: `on_behalf_of_field_cutover_id`
    # bleibt auf einer bereits bestehenden Zeile NULL, bis
    # `get_on_behalf_of_field_cutover_id` sie einmalig auf den korrekten
    # MAX(id)-Wert setzt (siehe repository.py).
    await conn.execute(
        text("ALTER TABLE audit.audit_event ADD COLUMN IF NOT EXISTS on_behalf_of VARCHAR(255)")
    )
    await conn.execute(
        text(
            "ALTER TABLE audit.audit_meta "
            "ADD COLUMN IF NOT EXISTS on_behalf_of_field_cutover_id INTEGER"
        )
    )
    # Readers filter by subject and actor, newest first, and by time
    # (P101-S3a, ADR 0274): until now every forensic trace scanned the
    # whole table.
    # P101-S3b: segment versions and the key index.
    for column in (
        "version INTEGER NOT NULL DEFAULT 1",
        "original_manifest_sha256 VARCHAR(64)",
        "redacted_count INTEGER NOT NULL DEFAULT 0",
        "keys_indexed BOOLEAN NOT NULL DEFAULT FALSE",
    ):
        await conn.execute(
            text(f"ALTER TABLE audit.audit_segment ADD COLUMN IF NOT EXISTS {column}")
        )
    for name, columns in (
        ("ix_audit_event_subject_id", "subject, id"),
        ("ix_audit_event_actor_id", "actor, id"),
        ("ix_audit_event_occurred_at", "occurred_at"),
    ):
        await conn.execute(
            text(f"CREATE INDEX IF NOT EXISTS {name} ON audit.audit_event ({columns})")
        )


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("audit-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
