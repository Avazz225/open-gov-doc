"""reorg-service's tables (P105-S61, ADR 0289 Decision 7): a run with its
mapping, and one ledger row per object the run changes - the dry run fills
the ledger, the run works through it, so a run that stops goes on where it
stopped."""

from datetime import datetime

from dms_db_base import make_declarative_base
from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("reorg")


class ReorgRun(Base):
    __tablename__ = "reorg_run"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(256))
    # draft, planning, planned, plan_failed, awaiting_approval, queued,
    # running, paused, completed, completed_with_errors, failed.
    state: Mapped[str] = mapped_column(String(32), index=True)
    # The attribute that carries the responsible unit ("Federführung").
    attribute: Mapped[str] = mapped_column(String(128))
    renumber_on_conflict: Mapped[bool] = mapped_column(Boolean, default=True)
    # [{source_folder_id, target_parent_id, value}]
    mapping: Mapped[list] = mapped_column(JSON, default=list)
    # [{source_folder_id, reason}] from the dry run.
    problems: Mapped[list] = mapped_column(JSON, default=list)
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    pause_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    approval_request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    planned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ReorgItem(Base):
    """One object the run changes: a folder (moved, and/or its responsible
    unit), a document or a case (its responsible unit)."""

    __tablename__ = "reorg_item"
    __table_args__ = (Index("ix_reorg_item_run_state_position", "run_id", "state", "position"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("reorg.reorg_run.id", ondelete="CASCADE")
    )
    # Order of work: the moves first, then the folders' attribute, then
    # documents, then cases.
    position: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))  # folder | document | case
    object_id: Mapped[str] = mapped_column(String(128))
    label: Mapped[str] = mapped_column(String(512), default="")
    # The mapping row the object belongs to.
    source_folder_id: Mapped[str] = mapped_column(String(128))
    # Set for the mapped folder itself when it moves.
    new_parent_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    value: Mapped[str | None] = mapped_column(String(512), nullable=True)
    old_value: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # planned, done, failed, skipped
    state: Mapped[str] = mapped_column(String(16))
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
