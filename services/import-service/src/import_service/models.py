"""Runs and their item ledger (P105-S2, ADR 0283 Decision 4).

A run reads one source, maps it into neutral items (`items.py`) and loads
them below a target folder. Every item has one ledger row: what it is, where
it went, the checksums of source and target, and its state. The ledger is
what makes a run resumable and what the reconciliation report is built
from."""

from __future__ import annotations

from datetime import datetime

from dms_db_base import make_declarative_base
from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("import")

# Run states:
# - created: set up, the source may still be filled (ZIP, CLI files);
# - queued: waiting for the run loop;
# - running: a worker is on it (`heartbeat_at` shows it is alive);
# - validated: a validate run finished - it can be started for real;
# - completed / completed_with_errors: a production run finished;
# - failed: the run itself broke (unreadable source, ...), not one item.
RUN_STATES = (
    "created",
    "queued",
    "running",
    "validated",
    "completed",
    "completed_with_errors",
    "failed",
)
MODES = ("validate", "production")

# Item states:
# - pending: scanned, not handled yet;
# - valid / invalid: the outcome of validation (nothing written);
# - loaded: in OG Doc, checksums compared;
# - failed: the load of this item failed (error says why);
# - skipped: deliberately not loaded (its parent folder failed).
ITEM_STATES = ("pending", "valid", "invalid", "loaded", "failed", "skipped")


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
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
