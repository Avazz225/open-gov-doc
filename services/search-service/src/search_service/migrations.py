"""Schema migrations of search-service (P105-S55, ADR 0260 option B).

`search-0001` is the baseline: every statement the service ran in its
lifespan up to P105-S54, unchanged and idempotent, so an installation of any
age converges once and is then recorded. A new schema change is a new step
appended to `STEPS` (never an edit of a released one); a drop, `NOT NULL` or
type change is a `contract` step, allowed by `DMS_SCHEMA_CONTRACT_UP_TO`.
"""

import os

from dms_common.version import component_version
from dms_db_base import MigrationRunner, Step
from search_service.models import Base
from sqlalchemy import text  # noqa: F401 - used by the steps
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

SCHEMA = "search"


async def _baseline(conn: AsyncConnection) -> None:
    # Work-tray browsing (Post-Roadmap Phase 35 Session 4, ADR 0146) -
    # same ad-hoc migration pattern as every other service in this
    # project (`create_all` only creates brand-new tables/columns for a
    # fresh database, not columns added to an already-existing table).
    await conn.execute(
        text(
            "ALTER TABLE search.search_document ADD COLUMN IF NOT EXISTS registered_at TIMESTAMPTZ"
        )
    )
    # Records quarantine (Post-Roadmap Phase 36 Session 2, ADR 0116) -
    # same ad-hoc migration pattern.
    await conn.execute(
        text(
            "ALTER TABLE search.search_document "
            "ADD COLUMN IF NOT EXISTS records_quarantine_active BOOLEAN "
            "DEFAULT FALSE NOT NULL"
        )
    )
    # Provenance filters (P105-S6, ADR 0283) - same ad-hoc migration.
    for column in ("source_system VARCHAR(128)", "original_date TIMESTAMPTZ"):
        await conn.execute(
            text(f"ALTER TABLE search.search_document ADD COLUMN IF NOT EXISTS {column}")
        )
    # Fuzzy search (concept 3.7a, P14-S7, see ADR 0044) - pg_trgm is a
    # standard contrib module, available in the postgres:16-alpine image
    # without any further build step (already verified in ADR 0012).
    # Dedicated trigram indexes in addition to the existing GIN index on
    # `search_vector` - `word_similarity()` would not use them otherwise.
    await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
    await conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_search_document_title_trgm "
            "ON search.search_document USING gin (title gin_trgm_ops)"
        )
    )
    await conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_search_document_full_text_trgm "
            "ON search.search_document USING gin (full_text gin_trgm_ops)"
        )
    )


STEPS = [Step(f"{SCHEMA}-0001", _baseline, description="baseline up to P105-S54")]


def build_runner(engine: AsyncEngine) -> MigrationRunner:
    return MigrationRunner(
        engine,
        schema=SCHEMA,
        steps=STEPS,
        metadata=Base.metadata,
        service_version=component_version("search-service"),
        contract_up_to=os.environ.get("DMS_SCHEMA_CONTRACT_UP_TO") or None,
    )
