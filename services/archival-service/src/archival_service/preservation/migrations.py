"""Additive columns of the preservation tables (ADR 0279), the same
`ADD COLUMN IF NOT EXISTS` pattern as `main.py`'s other migrations
(CONTRIBUTING). `create_all` makes new tables; these reach tables that an
earlier session already created. Used by the lifespan and the tests."""

from sqlalchemy import text

_RECORD_COLUMNS = (
    # P104-S2: deletion and credentials
    "delete_requested_at TIMESTAMPTZ",
    "delete_reason VARCHAR(1024)",
    "delete_requestor VARCHAR(256)",
    "deleted_at TIMESTAMPTZ",
    "deletion_result VARCHAR(1024)",
    "credentials_summary VARCHAR(256)",
    # P104-S3: evidence
    "evidence_due_at TIMESTAMPTZ",
    "evidence_message VARCHAR(1024)",
)
_CONFIG_COLUMNS = ("evidence_check_days INTEGER DEFAULT 90 NOT NULL",)


async def apply(conn) -> None:
    for column in _RECORD_COLUMNS:
        await conn.execute(
            text(f"ALTER TABLE archival.preservation_record ADD COLUMN IF NOT EXISTS {column}")
        )
    for column in _CONFIG_COLUMNS:
        await conn.execute(
            text(f"ALTER TABLE archival.preservation_config ADD COLUMN IF NOT EXISTS {column}")
        )
