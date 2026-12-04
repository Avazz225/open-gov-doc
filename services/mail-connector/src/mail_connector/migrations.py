"""Schema migrations of mail-connector (P105-S55, ADR 0260 option B).

`mail_connector-0001` is the baseline: every statement the service ran in its
lifespan up to P105-S54, unchanged and idempotent, so an installation of any
age converges once and is then recorded. A new schema change is a new step
appended to `STEPS` (never an edit of a released one); a drop, `NOT NULL` or
type change is a `contract` step, allowed by `DMS_SCHEMA_CONTRACT_UP_TO`.
"""

import os

from dms_common.version import component_version
from dms_db_base import MigrationRunner, Step
from mail_connector.models import Base
from sqlalchemy import text  # noqa: F401 - used by the steps
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

SCHEMA = "mail_connector"


async def _baseline(conn: AsyncConnection) -> None:
    # Multi-inbox model (14.2, Post-Roadmap Phase 31 Session 12a) - ad
    # hoc migration (no Alembic, see CONTRIBUTING.md): `mailbox_id` is
    # new, backfilled to `"central"` (the fixed id of the single default
    # mailbox this session's `Settings.mailboxes` default reproduces),
    # then the old single-column unique constraint on `source_uid`
    # alone is replaced with the new composite one (see
    # `models.InboundMessage`) - guarded so a fresh install (where
    # `create_all` above already created the composite constraint
    # directly) does no-ops on every check.
    await conn.execute(
        text(
            "ALTER TABLE mail_connector.inbound_message "
            "ADD COLUMN IF NOT EXISTS mailbox_id VARCHAR(128)"
        )
    )
    await conn.execute(
        text(
            "UPDATE mail_connector.inbound_message SET mailbox_id = 'central' "
            "WHERE mailbox_id IS NULL"
        )
    )
    mailbox_id_nullable = await conn.execute(
        text(
            "SELECT is_nullable FROM information_schema.columns "
            "WHERE table_schema = 'mail_connector' AND table_name = 'inbound_message' "
            "AND column_name = 'mailbox_id'"
        )
    )
    if mailbox_id_nullable.scalar() == "YES":
        await conn.execute(
            text("ALTER TABLE mail_connector.inbound_message ALTER COLUMN mailbox_id SET NOT NULL")
        )
    legacy_constraint = await conn.execute(
        text(
            "SELECT 1 FROM information_schema.table_constraints "
            "WHERE table_schema = 'mail_connector' AND table_name = 'inbound_message' "
            "AND constraint_name = 'inbound_message_source_uid_key'"
        )
    )
    if legacy_constraint.scalar() is not None:
        await conn.execute(
            text(
                "ALTER TABLE mail_connector.inbound_message "
                "DROP CONSTRAINT inbound_message_source_uid_key"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE mail_connector.inbound_message "
                "ADD CONSTRAINT uq_inbound_message_mailbox_source "
                "UNIQUE (mailbox_id, source_uid)"
            )
        )
    # Microsoft 365 mailboxes (P103-S1, ADR 0161): no server/user, Graph
    # settings and sync state instead; the sender of an outbound mail.
    for statement in (
        "ALTER TABLE mail_connector.mailbox ALTER COLUMN host DROP NOT NULL",
        "ALTER TABLE mail_connector.mailbox ALTER COLUMN port DROP NOT NULL",
        "ALTER TABLE mail_connector.mailbox ALTER COLUMN username DROP NOT NULL",
        "ALTER TABLE mail_connector.mailbox ADD COLUMN IF NOT EXISTS graph_tenant_id VARCHAR(64)",
        "ALTER TABLE mail_connector.mailbox ADD COLUMN IF NOT EXISTS graph_client_id VARCHAR(64)",
        "ALTER TABLE mail_connector.mailbox ADD COLUMN IF NOT EXISTS graph_mailbox VARCHAR(320)",
        "ALTER TABLE mail_connector.mailbox ADD COLUMN IF NOT EXISTS graph_delta_link TEXT",
        "ALTER TABLE mail_connector.mailbox ADD COLUMN IF NOT EXISTS graph_since TIMESTAMPTZ",
        "ALTER TABLE mail_connector.outbound_message "
        "ADD COLUMN IF NOT EXISTS from_mailbox_id VARCHAR(128)",
        "ALTER TABLE mail_connector.outbound_message "
        "ADD COLUMN IF NOT EXISTS from_address VARCHAR(320)",
    ):
        await conn.execute(text(statement))


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("mail-connector"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
