"""Schema migrations of contact-service (ADR 0260): a new step appended to
`STEPS` for every schema change, never an edit of a released one."""

import os

from dms_common.version import component_version
from dms_db_base import MigrationRunner, Step
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from contact_service.models import Base

SCHEMA = "contact"


async def _baseline(conn: AsyncConnection) -> None:
    pass  # the tables come from the models (create_all)


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="contacts (P108-S4)")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("contact-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
