"""The reorganisation job (P105-S61, ADR 0289 Decision 7).

- **Dry run** (`plan`): for every mapping row (a folder, its new parent, the
  new responsible unit) the folder's subtree is read, the move checked by
  folder-service (structure rules, the starter's rights), and every folder,
  document and case that would change is written to the ledger - nothing
  changes yet. Overlapping rows and refused moves are blocking problems.
- **Run** (`execute`): the ledger is worked through in batches, `concurrency`
  objects at a time, each one call to its owning service on the starter's
  behalf. Each item's outcome is committed with its batch, so a stopped or
  paused run goes on where it stopped; a re-run retries the failed items.
  The owning services record every object's change as an event
  (folder/document/case.reassigned with the run id) - the audit record per
  object; the run itself publishes reorg.run.* events.
- **Four-eyes** (ADR 0153): starting can need an approval
  (`reorg.run.start`); the loop queues the run once it is approved.

Like import-service, a worker loop in the service claims runs with
`SKIP LOCKED` and a heartbeat, so replicas share the work and a run whose
worker died is taken over.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from reorg_service.clients import Upstream, UpstreamError
from reorg_service.models import ReorgItem, ReorgRun
from reorg_service.settings import Settings

logger = logging.getLogger(__name__)

APPROVAL_ACTION = "reorg.run.start"
_CHUNK_FOLDERS = 200
_CHUNK_DOCUMENTS = 500


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class Runtime:
    session_factory: async_sessionmaker[AsyncSession]
    upstream: Upstream
    settings: Settings
    publish: Callable[[str, str, dict, str | None], Awaitable[None]]


def _chunks(items: list, size: int):
    for start in range(0, len(items), size):
        yield items[start : start + size]


# --- claiming ---------------------------------------------------------------------


async def claim_next(session: AsyncSession, settings: Settings) -> str | None:
    """The oldest run to plan or to run, or one whose worker stopped
    reporting. `SKIP LOCKED` keeps replicas apart."""
    stale = utcnow() - timedelta(seconds=settings.run_stale_after_seconds)
    run = (
        await session.execute(
            select(ReorgRun)
            .where(
                (ReorgRun.state == "queued")
                | (
                    ReorgRun.state.in_(("planning", "running"))
                    & (ReorgRun.heartbeat_at.is_(None) | (ReorgRun.heartbeat_at < stale))
                )
            )
            .order_by(ReorgRun.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
    ).scalar_one_or_none()
    if run is None:
        return None
    now = utcnow()
    if run.state == "queued":
        run.state = "running"
        run.started_at = run.started_at or now
        notes = dict(run.notes or {})
        notes["resumed_at"] = now.isoformat()
        notes["done_at_resume"] = _processed(run.counts or {})
        run.notes = notes
    run.heartbeat_at = now
    run.error = None
    await session.commit()
    return run.id


def _processed(counts: dict) -> int:
    return int(counts.get("done", 0)) + int(counts.get("failed", 0)) + int(counts.get("skipped", 0))


# --- four-eyes --------------------------------------------------------------------


async def check_approvals(rt: Runtime) -> None:
    """Runs waiting for their approval: approved ones are queued, rejected
    ones go back to planned, with the reason."""
    async with rt.session_factory() as session:
        waiting = (
            (
                await session.execute(
                    select(ReorgRun)
                    .where(ReorgRun.state == "awaiting_approval")
                    .with_for_update(skip_locked=True)
                )
            )
            .scalars()
            .all()
        )
        for run in waiting:
            try:
                request = await rt.upstream.approval_request(run.approval_request_id or "")
            except UpstreamError as exc:
                logger.warning(
                    "reorg_approval_lookup_failed", extra={"run_id": run.id, "error": exc.message}
                )
                continue
            notes = dict(run.notes or {})
            if request.get("status") == "approved":
                notes["approved_by"] = request.get("approved_by")
                run.state = "queued"
                run.error = None
            elif request.get("status") == "rejected":
                run.state = notes.pop("state_before_approval", "planned")
                run.error = f"Freigabe abgelehnt: {request.get('reason') or 'ohne Begründung'}"
                notes["rejected_by"] = request.get("rejected_by")
            else:
                continue
            run.notes = notes
            await session.commit()
            await rt.publish(
                "reorg.run.approval_decided",
                run.id,
                {"name": run.name, "status": request.get("status")},
                run.created_by,
            )
        await session.commit()


# --- the dry run ------------------------------------------------------------------


async def plan(rt: Runtime, run_id: str) -> None:
    async with rt.session_factory() as session:
        run = await session.get(ReorgRun, run_id)
        mapping, attribute, actor = list(run.mapping or []), run.attribute, run.created_by
        await session.execute(delete(ReorgItem).where(ReorgItem.run_id == run_id))
        await session.commit()
    up = rt.upstream
    problems: list[dict] = []
    owner: dict[str, int] = {}  # folder id -> mapping row
    rows: list[dict] = []  # ledger rows, in order of work
    moves: list[dict] = []
    folder_values: list[dict] = []
    documents: list[dict] = []
    cases: dict[str, dict] = {}

    def problem(row: dict, reason: str, blocking: bool = True) -> None:
        problems.append(
            {
                "source_folder_id": row.get("source_folder_id"),
                "reason": reason,
                "blocking": blocking,
            }
        )

    try:
        for index, row in enumerate(mapping):
            await _beat(rt, run_id)  # a long dry run isn't taken for a dead one
            source, target, value = (
                row["source_folder_id"],
                row.get("target_parent_id"),
                row.get("value"),
            )
            if not target and value is None:
                problem(row, "Weder neuer Ort noch neue Federführung angegeben")
                continue
            try:
                ids = await up.subtree_ids(source, actor)
            except UpstreamError as exc:
                problem(row, f"Quellordner nicht lesbar ({exc.message})")
                continue
            overlap = sorted({owner[i] for i in ids if i in owner})
            if overlap:
                problem(row, f"überschneidet sich mit Zeile {overlap[0] + 1} der Zuordnung")
                continue
            details: list[dict] = []
            for chunk in _chunks(ids, _CHUNK_FOLDERS):
                details.extend(await up.folder_details(chunk, attribute, actor))
            root = next((f for f in details if f["id"] == source), None)
            if root is None:
                problem(row, "Quellordner ist gelöscht")
                continue
            for folder in details:
                owner[folder["id"]] = index
            if target and target != root["parent_id"]:
                checked = await up.check_move(source, target, actor)
                if not checked.get("ok"):
                    problem(row, f"Verschieben nicht möglich: {checked.get('reason')}")
                    continue
            else:
                target = None
            changes_value = value is not None
            for folder in details:
                is_root = folder["id"] == source
                new_value = (
                    value
                    if changes_value
                    and folder.get("attribute_defined")
                    and folder.get("value") != value
                    else None
                )
                if is_root and (target or new_value is not None):
                    (moves if target else folder_values).append(
                        {"kind": "folder", "object_id": folder["id"], "label": folder["name"],
                         "source_folder_id": source, "new_parent_id": target, "value": new_value,
                         "old_value": folder.get("value")}
                    )  # fmt: skip
                elif not is_root and new_value is not None:
                    folder_values.append(
                        {"kind": "folder", "object_id": folder["id"], "label": folder["name"],
                         "source_folder_id": source, "new_parent_id": None, "value": new_value,
                         "old_value": folder.get("value")}
                    )  # fmt: skip
            if not changes_value:
                continue
            folder_ids = [f["id"] for f in details]
            row_documents: list[dict] = []
            for chunk in _chunks(folder_ids, _CHUNK_FOLDERS):
                row_documents.extend(await up.documents_by_folders(chunk, attribute, actor))
            for document in row_documents:
                if document.get("value") == value:
                    continue
                documents.append(
                    {"kind": "document", "object_id": document["id"],
                     "label": document.get("kennzeichen") or document["id"],
                     "source_folder_id": source, "new_parent_id": None, "value": value,
                     "old_value": document.get("value")}
                )  # fmt: skip
            document_ids = [d["id"] for d in row_documents]
            for chunk in _chunks(document_ids, _CHUNK_DOCUMENTS):
                for case in await up.cases_by_documents(chunk, attribute, actor):
                    known = cases.get(case["id"])
                    if known is not None:
                        if known["value"] != value:
                            problem(
                                row,
                                f"Vorgang {case.get('name') or case['id']} gehört auch zu "
                                f"einer anderen Zuordnung - dort bleibt {known['value']!r}",
                                blocking=False,
                            )
                        continue
                    if case.get("value") == value:
                        continue
                    cases[case["id"]] = {
                        "kind": "case", "object_id": case["id"],
                        "label": case.get("name") or case["id"], "source_folder_id": source,
                        "new_parent_id": None, "value": value, "old_value": case.get("value"),
                    }  # fmt: skip
    except UpstreamError as exc:
        async with rt.session_factory() as session:
            run = await session.get(ReorgRun, run_id)
            run.state, run.error, run.heartbeat_at = "plan_failed", exc.message, None
            await session.commit()
        return

    rows = [*moves, *folder_values, *documents, *cases.values()]
    now = utcnow()
    async with rt.session_factory() as session:
        for chunk_start, chunk in enumerate(_chunks(rows, 1000)):
            await session.execute(
                insert(ReorgItem),
                [
                    {**r, "run_id": run_id, "position": chunk_start * 1000 + i,
                     "state": "planned", "result": {}, "updated_at": now}
                    for i, r in enumerate(chunk)
                ],
            )  # fmt: skip
        run = await session.get(ReorgRun, run_id)
        run.problems = problems
        run.counts = await _counts(session, run_id)
        blocking = any(p["blocking"] for p in problems)
        run.state = "plan_failed" if blocking else "planned"
        run.error = "Die Zuordnung hat Probleme - siehe Liste" if blocking else None
        run.planned_at, run.heartbeat_at = now, None
        await session.commit()
    await rt.publish(
        "reorg.run.planned",
        run_id,
        {"counts": run.counts, "problems": len(problems), "blocking": blocking},
        actor,
    )


async def _beat(rt: Runtime, run_id: str) -> None:
    async with rt.session_factory() as session:
        await session.execute(
            update(ReorgRun).where(ReorgRun.id == run_id).values(heartbeat_at=utcnow())
        )
        await session.commit()


async def _counts(session: AsyncSession, run_id: str) -> dict:
    rows = (
        await session.execute(
            select(ReorgItem.kind, ReorgItem.state, func.count())
            .where(ReorgItem.run_id == run_id)
            .group_by(ReorgItem.kind, ReorgItem.state)
        )
    ).all()
    counts = {"folders": 0, "documents": 0, "cases": 0, "total": 0,
              "planned": 0, "done": 0, "failed": 0, "skipped": 0}  # fmt: skip
    for kind, state, n in rows:
        counts[f"{kind}s"] += n
        counts["total"] += n
        counts[state] += n
    return counts


# --- the run ----------------------------------------------------------------------


async def _apply(rt: Runtime, run: ReorgRun, item: ReorgItem) -> tuple[str, dict, str | None]:
    up = rt.upstream
    try:
        if item.kind == "folder":
            result = await up.reassign_folder(
                item.object_id, new_parent_id=item.new_parent_id, attribute=run.attribute,
                value=item.value, run_id=run.id, actor=run.created_by,
            )  # fmt: skip
            nothing = not result.get("moved") and not result.get("changed")
        elif item.kind == "document":
            result = await up.reassign_document(
                item.object_id, attribute=run.attribute, value=item.value or "",
                renumber_on_conflict=run.renumber_on_conflict, run_id=run.id,
                actor=run.created_by,
            )  # fmt: skip
            nothing = not result.get("changed") and not result.get("renumbered")
        else:
            result = await up.reassign_case(
                item.object_id, attribute=run.attribute, value=item.value or "", run_id=run.id,
                actor=run.created_by,
            )  # fmt: skip
            nothing = not result.get("changed")
    except UpstreamError as exc:
        return "failed", {}, exc.message
    if result.get("skipped") and nothing:
        return "skipped", result, None
    return "done", result, None


async def execute(rt: Runtime, run_id: str) -> None:
    gate = asyncio.Semaphore(max(1, rt.settings.concurrency))
    while True:
        async with rt.session_factory() as session:
            run = await session.get(ReorgRun, run_id)
            if run.pause_requested:
                run.state, run.pause_requested, run.heartbeat_at = "paused", False, None
                run.counts = await _counts(session, run_id)
                await session.commit()
                await rt.publish("reorg.run.paused", run_id, {"counts": run.counts}, run.created_by)
                return
            batch = (
                (
                    await session.execute(
                        select(ReorgItem)
                        .where(ReorgItem.run_id == run_id, ReorgItem.state == "planned")
                        .order_by(ReorgItem.position)
                        .limit(rt.settings.batch_size)
                    )
                )
                .scalars()
                .all()
            )
            session.expunge_all()
        if not batch:
            break

        async def one(item: ReorgItem, run: ReorgRun = run) -> tuple[int, tuple]:
            async with gate:
                return item.id, await _apply(rt, run, item)

        outcomes = await asyncio.gather(*(one(item) for item in batch))
        now = utcnow()
        async with rt.session_factory() as session:
            for item_id, (state, result, error) in outcomes:
                await session.execute(
                    update(ReorgItem)
                    .where(ReorgItem.id == item_id)
                    .values(state=state, result=result, error=error, updated_at=now)
                )
            run = await session.get(ReorgRun, run_id)
            run.counts = await _counts(session, run_id)
            run.heartbeat_at = now
            await session.commit()
    async with rt.session_factory() as session:
        run = await session.get(ReorgRun, run_id)
        run.counts = await _counts(session, run_id)
        run.state = "completed_with_errors" if run.counts["failed"] else "completed"
        run.finished_at, run.heartbeat_at = utcnow(), None
        await session.commit()
        state, counts, actor = run.state, run.counts, run.created_by
    await rt.publish("reorg.run.completed", run_id, {"state": state, "counts": counts}, actor)


async def tick(rt: Runtime) -> str | None:
    """One pass of the loop: decided approvals, then claim a run and plan or
    execute it."""
    await check_approvals(rt)
    async with rt.session_factory() as session:
        run_id = await claim_next(session, rt.settings)
        state = (await session.get(ReorgRun, run_id)).state if run_id else None
    if run_id is None:
        return None
    try:
        if state == "planning":
            await plan(rt, run_id)
        else:
            await execute(rt, run_id)
    except Exception as exc:
        logger.exception("reorg_run_failed", extra={"run_id": run_id})
        async with rt.session_factory() as session:
            run = await session.get(ReorgRun, run_id)
            run.state = "plan_failed" if state == "planning" else "failed"
            run.error, run.heartbeat_at = f"{type(exc).__name__}: {exc}"[:2000], None
            await session.commit()
    return run_id
