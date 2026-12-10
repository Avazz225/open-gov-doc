"""The full reindex (P107-S1, ADR 0291).

The index follows events; what it missed stays missing until the next touch:
- a database restore, which brings documents back without events;
- hand-folder references made before the cross-index existed (P35-S4 subscribed
  with `deliver_new`);
- folder names changed after a document was indexed;
- plain-text documents uploaded before rendering-service gave them a search
  text (P107-S1).

A run walks every document version through document-service's service listing,
reindexes each document once with the same `reindex_document` the consumers use,
asks rendering-service for the renditions of a current plain-text version that
has no search text yet, and then backfills every active hand-folder reference.

Each tick handles one batch and commits its cursor, under `dms_db_base.exclusive`:
with two replicas one works a batch at a time, and a run interrupted by a
restart or a lost node goes on from its last cursor.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from search_service import repository
from search_service.models import ReindexRun
from search_service.pipeline import reindex_document
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger(__name__)

BATCH_SIZE = 200
CONCURRENCY = 4
PLAIN_TEXT_TYPES = ("text/plain", "text/csv", "text/markdown", "text/x-log")
ACTIVE_STATES = ("queued", "running")


def _is_plain_text(content_type: str | None) -> bool:
    return (content_type or "").split(";", 1)[0].strip().lower() in PLAIN_TEXT_TYPES


async def active_run(session: AsyncSession) -> ReindexRun | None:
    return (
        await session.execute(
            select(ReindexRun)
            .where(ReindexRun.state.in_(ACTIVE_STATES))
            .order_by(ReindexRun.created_at)
            .limit(1)
        )
    ).scalar_one_or_none()


async def run_one_batch(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    document_client,
    folder_client,
    ocr_client,
    rendering_client,
    batch_size: int = BATCH_SIZE,
) -> bool:
    """Works one batch of the oldest active run; True while work remains."""
    async with session_factory() as session:
        run = await active_run(session)
        if run is None:
            return False
        if run.state == "queued":
            run.state, run.started_at = "running", datetime.now(UTC)
            await session.commit()
        try:
            if run.phase == "documents":
                await _documents_batch(
                    session_factory, run, batch_size, document_client, folder_client,
                    ocr_client, rendering_client,
                )  # fmt: skip
            else:
                await _references_batch(session_factory, run, batch_size, folder_client)
        except Exception as exc:  # noqa: BLE001 - recorded, the run can be started again
            logger.exception("reindex_batch_failed", extra={"run_id": run.id})
            run.state, run.error = "failed", f"{type(exc).__name__}: {exc}"[:2000]
            run.finished_at = datetime.now(UTC)
        await session.commit()
        return run.state in ACTIVE_STATES


async def _documents_batch(
    session_factory, run: ReindexRun, batch_size, document_client, folder_client, ocr_client,
    rendering_client,
) -> None:  # fmt: skip
    versions = await document_client.list_versions(after_id=run.version_cursor, limit=batch_size)
    if not versions:
        run.phase = "references"
        return
    document_ids = list(dict.fromkeys(v["document_id"] for v in versions))
    gate = asyncio.Semaphore(CONCURRENCY)
    failed: list[str] = []

    async def one(document_id: str) -> None:
        async with gate:
            try:
                await reindex_document(
                    document_id,
                    session_factory=session_factory,
                    document_client=document_client,
                    folder_client=folder_client,
                    ocr_client=ocr_client,
                    rendering_client=rendering_client,
                )
            except Exception:  # noqa: BLE001 - counted; the next run tries again
                logger.warning("reindex_document_failed", extra={"document_id": document_id},
                               exc_info=True)  # fmt: skip
                failed.append(document_id)

    await asyncio.gather(*(one(d) for d in document_ids))

    # A current plain-text version without search text: its renditions
    # never ran (uploaded before the renderer existed).
    requested = 0
    async with session_factory() as session:
        for version in versions:
            if not _is_plain_text(version.get("content_type")):
                continue
            row = await repository.get_document(session, version["document_id"])
            if (
                row is not None
                and row.current_version_number == version["version_number"]
                and not row.full_text
            ):
                try:
                    await rendering_client.process_version(
                        version["document_id"], version["version_number"]
                    )
                    requested += 1
                except Exception:  # noqa: BLE001 - the next run asks again
                    logger.warning("reindex_rendering_request_failed",
                                   extra={"document_id": version["document_id"]},
                                   exc_info=True)  # fmt: skip
    run.version_cursor = versions[-1]["id"]
    run.documents_done += len(document_ids) - len(failed)
    run.documents_failed += len(failed)
    run.renditions_requested += requested


async def _references_batch(session_factory, run: ReindexRun, batch_size, folder_client) -> None:
    references = await folder_client.list_references(
        after_id=run.reference_cursor, limit=batch_size
    )
    if not references:
        run.state, run.finished_at = "completed", datetime.now(UTC)
        return
    names: dict[str, str | None] = {}
    async with session_factory() as session:
        for reference in references:
            folder_id = reference["folder_id"]
            if folder_id not in names:
                folder = await folder_client.get(folder_id)
                names[folder_id] = folder["name"] if folder else None
            await repository.upsert_folder_reference(
                session,
                folder_id=folder_id,
                document_id=reference["document_id"],
                folder_name=names[folder_id],
                added_by=reference.get("added_by") or "?",
                added_at=datetime.fromisoformat(reference["added_at"]),
            )
        await session.commit()
    run.reference_cursor = references[-1]["id"]
    run.references_done += len(references)
