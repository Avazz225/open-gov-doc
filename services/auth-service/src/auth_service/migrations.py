"""Schema migrations of auth-service (P105-S55, ADR 0260 option B).

`auth-0001` is the baseline: every statement the service ran in its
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

from auth_service.models import Base

SCHEMA = "auth"


async def _baseline(conn: AsyncConnection) -> None:
    # P105-S9 (ADR 0284): columns added to an existing `directory_config`
    # (ad-hoc migration, like the other services).
    for column in (
        "groups_mirror BOOLEAN NOT NULL DEFAULT false",
        "groups_allow JSON",
        "last_mirror JSON",
        # P105-S11: Kerberos through the directory.
        "kerberos_enabled BOOLEAN NOT NULL DEFAULT false",
        "kerberos_realm VARCHAR(256)",
        "kerberos_server_principal VARCHAR(512)",
        "kerberos_keytab VARCHAR(1024)",
    ):
        await conn.execute(
            text(f"ALTER TABLE auth.directory_config ADD COLUMN IF NOT EXISTS {column}")
        )
    # P105-S44: the platform's apply step on a shared realm.
    for table in ("directory_config", "saml_idp"):
        for column in (
            "platform_state VARCHAR(16)",
            "platform_error TEXT",
            "platform_applied_at TIMESTAMPTZ",
        ):
            await conn.execute(text(f"ALTER TABLE auth.{table} ADD COLUMN IF NOT EXISTS {column}"))
    # P105-S49: group shares and the home tenant's notice (S48's table).
    for statement in (
        "ALTER TABLE auth.tenant_share ALTER COLUMN guest_sub DROP NOT NULL",
        "ALTER TABLE auth.tenant_share ALTER COLUMN guest_username DROP NOT NULL",
        "ALTER TABLE auth.tenant_share ALTER COLUMN guest_email DROP NOT NULL",
        "ALTER TABLE auth.tenant_share ADD COLUMN IF NOT EXISTS guest_group VARCHAR(256)",
        "ALTER TABLE auth.tenant_share ADD COLUMN IF NOT EXISTS guest_group_id VARCHAR(128)",
        "ALTER TABLE auth.tenant_share ADD COLUMN IF NOT EXISTS notice_created_at TIMESTAMPTZ",
        "ALTER TABLE auth.tenant_share ADD COLUMN IF NOT EXISTS notice_revoked_at TIMESTAMPTZ",
        # P105-S52: suspended tenants in a dedicated tenant's directory.
        "ALTER TABLE auth.platform_tenant "
        "ADD COLUMN IF NOT EXISTS suspended BOOLEAN NOT NULL DEFAULT false",
    ):
        await conn.execute(text(statement))


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("auth-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
