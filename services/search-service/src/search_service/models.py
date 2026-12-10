from datetime import datetime

from dms_db_base import make_declarative_base
from sqlalchemy import Boolean, DateTime, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("search")


class SearchDocument(Base):
    """An index entry per document (not per version, unlike `Rendition`/
    `OcrResult`) - search reflects the current state, not the history.
    `attributes` deliberately uses `postgresql.JSONB` instead of the generic
    `JSON` that document-service/ocr-service use: this is its own, new
    model without migration ties, JSONB cleanly supports the `->>`
    operations needed for attribute filters."""

    __tablename__ = "search_document"

    document_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    title: Mapped[str] = mapped_column(String(1024))
    folder_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    folder_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    object_type_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict)
    current_version_number: Mapped[int] = mapped_column(Integer)
    # Full text from OCR (preferred) or substitute_text rendition (fallback)
    # - empty as long as neither is available (see consumer.py).
    full_text: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(128), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Draft/pre-registration lifecycle (ADR 0113), denormalized here since
    # Post-Roadmap Phase 35 Session 4 (ADR 0146) so a "work tray" (any
    # folder's still-unregistered documents) is browsable installation-wide
    # via `/search?registered=false`, not just per-folder as before.
    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Records quarantine (ADR 0116), denormalized here since Post-Roadmap
    # Phase 36 Session 2 - a quarantined document is unconditionally
    # excluded from `/search` results/facets (repository._apply_common_
    # filters), closing the gap ADR 0116 itself named ("a quarantined
    # document remains fully findable via search"). No opt-in to see them
    # through this endpoint - the installation-wide browsing view added in
    # the same session reads `GET /records-quarantine` directly instead
    # (already gated by `admin.records_quarantine`, already installation-
    # wide with no `document_id` filter - no new endpoint needed for it).
    records_quarantine_active: Mapped[bool] = mapped_column(Boolean, default=False)
    # Provenance of an imported record (P105-S6, ADR 0283 Decision 3): the
    # legacy system and the original date, searchable as filters.
    source_system: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    original_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Maintained in Python/SQL (repository.upsert_document), not a generated
    # column - keeps the weighting logic (title > full text) visible/testable
    # instead of hidden in the DDL.
    search_vector: Mapped[str] = mapped_column(TSVECTOR)

    __table_args__ = (
        Index("ix_search_document_search_vector", "search_vector", postgresql_using="gin"),
    )


class FolderReference(Base):
    """Cross-folder index of `folder-service`'s `FolderDocumentReference`
    ("hand folders", ADR 0118) - Post-Roadmap Phase 35 Session 4 (ADR 0146)
    closes the gap ADR 0118 itself named ("no cross-case index... search-
    service is not made aware of these references"). Composite natural key
    `(folder_id, document_id)`, deliberately NOT mirroring the source
    table's own surrogate `id`/soft-remove columns - the source allows the
    same document to be referenced into the same folder twice (no
    uniqueness constraint, ADR 0118), but this index is a browse aid, not a
    system of record, and collapsing duplicate (folder, document) pairs
    into one row is an accepted simplification (see ADR 0146)."""

    __tablename__ = "search_folder_reference"

    folder_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    document_id: Mapped[str] = mapped_column(String(128), primary_key=True, index=True)
    folder_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    added_by: Mapped[str] = mapped_column(String(128))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ReindexRun(Base):
    """A full reindex (P107-S1, ADR 0291): every document read again from
    its owner, plain-text versions without search text rendered, and the
    hand-folder references backfilled. Resumable: each batch commits its
    cursor, so a replica that takes over (or a restart) goes on where the
    last batch ended. States: `queued`, `running`, `completed`, `failed`;
    phases: `documents`, then `references`."""

    __tablename__ = "reindex_run"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    state: Mapped[str] = mapped_column(String(16), index=True)
    phase: Mapped[str] = mapped_column(String(16), default="documents")
    started_by: Mapped[str] = mapped_column(String(256))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version_cursor: Mapped[int] = mapped_column(Integer, default=0)
    reference_cursor: Mapped[int] = mapped_column(Integer, default=0)
    documents_done: Mapped[int] = mapped_column(Integer, default=0)
    documents_failed: Mapped[int] = mapped_column(Integer, default=0)
    renditions_requested: Mapped[int] = mapped_column(Integer, default=0)
    references_done: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
