"""Runs and their item ledger (P105-S2, ADR 0283 Decision 4).

A run reads one source, maps it into neutral items (`items.py`) and loads
them below a target folder. Every item has one ledger row: what it is, where
it went, the checksums of source and target, and its state. The ledger is
what makes a run resumable and what the reconciliation report is built
from."""

from __future__ import annotations

from datetime import datetime

from dms_db_base import make_declarative_base
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("import")

# Run states:
# - created: set up, the source may still be filled (ZIP, CLI files);
# - queued: waiting for the run loop;
# - running: a worker is on it (`heartbeat_at` shows it is alive);
# - validated: a validate run finished - it can be started for real;
# - awaiting_approval: a production start waits for the four-eyes approval
#   (P105-S3); approved it is queued, rejected it goes back;
# - completed / completed_with_errors: a test or production run finished;
# - failed: the run itself broke (unreadable source, ...), not one item;
# - discarding: a test run's records are being removed by the run loop;
# - discarded: a test run whose records were removed (P105-S3).
RUN_STATES = (
    "created",
    "queued",
    "running",
    "validated",
    "awaiting_approval",
    "completed",
    "completed_with_errors",
    "failed",
    "discarding",
    "discarded",
)
# - validate: read and map only, write nothing;
# - test: load into a test folder below the target, discardable (P105-S3);
# - production: load into the target, four-eyes when configured.
MODES = ("validate", "test", "production")

# Item states:
# - pending: scanned, not handled yet;
# - valid / invalid: the outcome of validation (nothing written);
# - loaded: in OG Doc, checksums compared;
# - failed: the load of this item failed (error says why);
# - skipped: deliberately not loaded (its parent folder failed);
# - unchanged: a delta run found it as loaded before (P105-S3).
ITEM_STATES = ("pending", "valid", "invalid", "loaded", "failed", "skipped", "unchanged")


class ImportRun(Base):
    __tablename__ = "import_run"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(256))
    # "path" (a mounted share), "upload" (ZIP or CLI files in the workspace).
    source_kind: Mapped[str] = mapped_column(String(16))
    # The mounted path for "path"; empty for "upload" (the workspace is used).
    source_path: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    # The legacy system's name, written into every record's provenance.
    source_system: Mapped[str] = mapped_column(String(128))
    target_folder_id: Mapped[str] = mapped_column(String(128))
    mode: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(32), index=True)
    # Summary counts, refreshed while running (see `runs.summarize`).
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    # Files in the source that no manifest row names (left out).
    unlisted_files: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Who set the run up; the loader acts on their behalf.
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Whether the source was scanned into the ledger already.
    scanned: Mapped[bool] = mapped_column(default=False)
    # P105-S3: the saved mapping it was set up with, and the mapping itself,
    # copied when the run is queued (so later edits reach the next start).
    mapping_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    mapping: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # A test run's own folder below the target.
    test_folder_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # A delta run continues the records of this earlier production run.
    delta_of: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # The four-eyes request of a production start.
    approval_request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # What the run noticed beyond its items: removed in the source (delta),
    # rights the starter's mapping couldn't resolve, ...
    notes: Mapped[dict] = mapped_column(JSON, default=dict)
    discarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # P105-S5: a CMIS run's saved connection; `source_path` is then the
    # repository path read from.
    connection_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class ImportItem(Base):
    __tablename__ = "import_item"
    __table_args__ = (
        Index("ix_import_item_run_position", "run_id", "position"),
        Index("ix_import_item_run_source", "run_id", "source_id", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("import.import_run.id", ondelete="CASCADE")
    )
    # Load order: folders by depth first, then documents.
    position: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))  # folder | document
    source_id: Mapped[str] = mapped_column(String(1024))
    parent_source_id: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    path: Mapped[str] = mapped_column(String(2048))
    name: Mapped[str] = mapped_column(String(512))
    # The neutral item (`items.Item.to_json`).
    item: Mapped[dict] = mapped_column(JSON)
    state: Mapped[str] = mapped_column(String(16), index=True)
    target_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    versions_total: Mapped[int] = mapped_column(Integer, default=0)
    versions_loaded: Mapped[int] = mapped_column(Integer, default=0)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    source_checksums: Mapped[list] = mapped_column(JSON, default=list)
    target_checksums: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # P105-S3: the item's rights as planned and as granted (one entry per
    # legacy right), and details the report collects (unknown type and
    # attributes, retention already expired, delta outcome).
    rights_result: Mapped[list | None] = mapped_column(JSON, nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ImportMapping(Base):
    """A saved mapping (P105-S3, ADR 0283 Decision 5), reused across runs so
    a test run and the production run map alike."""

    __tablename__ = "import_mapping"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(256), unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    body: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str] = mapped_column(String(128))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ImportConnection(Base):
    """A saved connection to a CMIS repository (P105-S5, ADR 0283 Decision 6).
    The password is stored encrypted (AES-256-GCM, `DMS_IMPORT_CREDENTIALS_KEY`)
    and never returned."""

    __tablename__ = "import_connection"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(256), unique=True)
    url: Mapped[str] = mapped_column(String(2048))
    binding: Mapped[str] = mapped_column(String(16))  # browser | atompub
    repository_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    username: Mapped[str | None] = mapped_column(String(256), nullable=True)
    password_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    verify_tls: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str] = mapped_column(String(128))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# Columns added after the first release (create_all adds tables, not
# columns).
MIGRATIONS = (
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS mapping_id VARCHAR(36)',
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS mapping JSON',
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS test_folder_id VARCHAR(128)',
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS delta_of VARCHAR(36)',
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS approval_request_id VARCHAR(64)',
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS notes JSON',
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS discarded_at TIMESTAMPTZ',
    'ALTER TABLE "import".import_item ADD COLUMN IF NOT EXISTS rights_result JSON',
    'ALTER TABLE "import".import_item ADD COLUMN IF NOT EXISTS details JSON',
    'ALTER TABLE "import".import_run ADD COLUMN IF NOT EXISTS connection_id VARCHAR(36)',
)
