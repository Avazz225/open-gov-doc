"""The reorganisation job (P105-S61, ADR 0289 Decision 7) against a fake of
the owning services: the dry run, the batched run, resume, pause, four-eyes."""

import asyncio
import uuid

from reorg_service import jobs
from reorg_service.clients import UpstreamError
from reorg_service.models import ReorgItem, ReorgRun
from reorg_service.settings import Settings
from sqlalchemy import select

ACTOR = "u-reorg"


class FakeUpstream:
    """A small filing structure: A (with A1, A2) and B below root, a target T.
    Documents in A1/A2/B, cases referencing them."""

    def __init__(self):
        self.parents = {"A": "root", "A1": "A", "A2": "A", "B": "root", "T": "root", "X": "root"}
        self.values = {f: "Amt 1" for f in self.parents}
        self.defined = {f: True for f in self.parents} | {"A2": False}
        self.documents = {"d1": "A1", "d2": "A1", "d3": "A2", "d4": "B"}
        self.doc_values = dict.fromkeys(self.documents, "Amt 1")
        self.cases = {"c1": ["d1", "d3"], "c2": ["d4"]}
        self.case_values = dict.fromkeys(self.cases, "Amt 1")
        self.calls: list[tuple] = []
        self.fail_documents: set[str] = set()
        self.refuse_moves: dict[str, str] = {}
        self.approval = {"status": "pending"}
        self.needs_approval = False
        self.in_flight = 0
        self.max_in_flight = 0

    def _subtree(self, root):
        ids = [root]
        for f, p in self.parents.items():
            if p == root:
                ids += self._subtree(f)
        return ids

    async def subtree_ids(self, folder_id, actor):
        assert actor == ACTOR
        if folder_id not in self.parents:
            raise UpstreamError("404: Ordner nicht gefunden", 404)
        return self._subtree(folder_id)

    async def folder_details(self, folder_ids, attribute, actor):
        return [
            {"id": f, "name": f"Ordner {f}", "parent_id": self.parents[f], "object_type_id": 1,
             "value": self.values[f], "attribute_defined": self.defined[f]}
            for f in folder_ids
        ]  # fmt: skip

    async def check_move(self, folder_id, new_parent_id, actor):
        reason = self.refuse_moves.get(folder_id)
        return {"ok": reason is None, "reason": reason}

    async def _slow(self):
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        await asyncio.sleep(0.01)
        self.in_flight -= 1

    async def reassign_folder(self, folder_id, *, new_parent_id, attribute, value, run_id, actor):
        await self._slow()
        self.calls.append(("folder", folder_id, new_parent_id, value))
        moved = bool(new_parent_id) and self.parents[folder_id] != new_parent_id
        if moved:
            self.parents[folder_id] = new_parent_id
        changed = value is not None and self.values[folder_id] != value
        if changed:
            self.values[folder_id] = value
        return {"id": folder_id, "moved": moved, "changed": changed, "skipped": None}

    async def documents_by_folders(self, folder_ids, attribute, actor):
        return [
            {"id": d, "folder_id": f, "object_type_id": 2, "value": self.doc_values[d],
             "kennzeichen": f"K-{d}"}
            for d, f in self.documents.items() if f in folder_ids
        ]  # fmt: skip

    async def reassign_document(self, document_id, *, attribute, value, renumber_on_conflict,
                                run_id, actor):  # fmt: skip
        await self._slow()
        self.calls.append(("document", document_id, value))
        if document_id in self.fail_documents:
            raise UpstreamError("403: Fehlende Berechtigung", 403)
        changed = self.doc_values[document_id] != value
        self.doc_values[document_id] = value
        renumbered = document_id == "d2"
        return {
            "id": document_id, "changed": changed, "renumbered": renumbered,
            "kennzeichen_before": "K-d2", "kennzeichen_after": "K-d2-neu", "skipped": None,
        }  # fmt: skip

    async def cases_by_documents(self, document_ids, attribute, actor):
        return [
            {"id": c, "name": f"Vorgang {c}", "object_type_id": 3, "value": self.case_values[c],
             "document_ids": [d for d in docs if d in document_ids]}
            for c, docs in self.cases.items() if set(docs) & set(document_ids)
        ]  # fmt: skip

    async def reassign_case(self, case_id, *, attribute, value, run_id, actor):
        await self._slow()
        self.calls.append(("case", case_id, value))
        changed = self.case_values[case_id] != value
        self.case_values[case_id] = value
        return {"id": case_id, "changed": changed, "skipped": None}

    async def requires_approval(self, action_type):
        return self.needs_approval

    async def approval_request(self, request_id):
        return self.approval


def runtime(session_factory, upstream, **settings) -> jobs.Runtime:
    events = []

    async def publish(event_type, subject, payload, actor=None):
        events.append((event_type, payload))

    rt = jobs.Runtime(
        session_factory=session_factory,
        upstream=upstream,
        settings=Settings(run_loop_enabled=False, **settings),
        publish=publish,
    )
    rt.events = events  # type: ignore[attr-defined]
    return rt


async def new_run(session_factory, mapping, state="planning") -> str:
    run_id = str(uuid.uuid4())
    async with session_factory() as session:
        session.add(ReorgRun(
            id=run_id, name="Reorg", state=state, attribute="Federführung",
            renumber_on_conflict=True, mapping=mapping, problems=[], counts={}, notes={},
            created_by=ACTOR, created_at=jobs.utcnow(),
        ))  # fmt: skip
        await session.commit()
    return run_id


async def items(session_factory, run_id):
    async with session_factory() as session:
        return (
            (
                await session.execute(
                    select(ReorgItem).where(ReorgItem.run_id == run_id).order_by(ReorgItem.position)
                )
            )
            .scalars()
            .all()
        )


async def run_of(session_factory, run_id) -> ReorgRun:
    async with session_factory() as session:
        return await session.get(ReorgRun, run_id)


async def test_the_dry_run_lists_everything_that_would_change(session_factory):
    up = FakeUpstream()
    rt = runtime(session_factory, up)
    run_id = await new_run(session_factory, [
        {"source_folder_id": "A", "target_parent_id": "T", "value": "Amt 2"},
        {"source_folder_id": "B", "target_parent_id": None, "value": "Amt 3"},
    ])  # fmt: skip
    await jobs.plan(rt, run_id)
    run = await run_of(session_factory, run_id)
    assert run.state == "planned" and run.problems == []
    rows = await items(session_factory, run_id)
    assert [(r.kind, r.object_id, r.new_parent_id) for r in rows[:1]] == [("folder", "A", "T")]
    by_kind = {
        k: sorted(r.object_id for r in rows if r.kind == k) for k in ("folder", "document", "case")
    }
    # A2 doesn't define the attribute: no folder item for it (nothing to change).
    assert by_kind == {"folder": ["A", "A1", "B"], "document": ["d1", "d2", "d3", "d4"],
                       "case": ["c1", "c2"]}  # fmt: skip
    assert run.counts == {"folders": 3, "documents": 4, "cases": 2, "total": 9,
                          "planned": 9, "done": 0, "failed": 0, "skipped": 0}  # fmt: skip
    assert up.calls == []  # nothing changed
    assert up.parents["A"] == "root"


async def test_blocking_problems_fail_the_plan(session_factory):
    up = FakeUpstream()
    up.refuse_moves["B"] = "Strukturregel: Akte nicht unter Abteilung erlaubt"
    rt = runtime(session_factory, up)
    run_id = await new_run(session_factory, [
        {"source_folder_id": "A", "target_parent_id": "T", "value": None},
        {"source_folder_id": "A1", "target_parent_id": None, "value": "Amt 2"},  # inside A
        {"source_folder_id": "B", "target_parent_id": "X", "value": None},
        {"source_folder_id": "nope", "target_parent_id": "T", "value": None},
        {"source_folder_id": "X", "target_parent_id": None, "value": None},
    ])  # fmt: skip
    await jobs.plan(rt, run_id)
    run = await run_of(session_factory, run_id)
    assert run.state == "plan_failed"
    reasons = {p["source_folder_id"]: p["reason"] for p in run.problems}
    assert "überschneidet sich mit Zeile 1" in reasons["A1"]
    assert "Strukturregel" in reasons["B"]
    assert "nicht lesbar" in reasons["nope"]
    assert "Weder neuer Ort" in reasons["X"]


async def test_the_run_works_in_batches_and_resumes_the_failed(session_factory):
    up = FakeUpstream()
    up.fail_documents = {"d3"}
    rt = runtime(session_factory, up, batch_size=3, concurrency=4)
    run_id = await new_run(session_factory, [
        {"source_folder_id": "A", "target_parent_id": "T", "value": "Amt 2"},
    ])  # fmt: skip
    await jobs.plan(rt, run_id)
    async with session_factory() as session:
        (await session.get(ReorgRun, run_id)).state = "queued"
        await session.commit()
    async with session_factory() as session:
        assert await jobs.claim_next(session, rt.settings) == run_id
    await jobs.execute(rt, run_id)
    run = await run_of(session_factory, run_id)
    assert run.state == "completed_with_errors"
    assert run.counts["done"] == 5 and run.counts["failed"] == 1
    assert up.parents["A"] == "T" and up.values["A1"] == "Amt 2"
    assert up.case_values["c1"] == "Amt 2" and up.case_values["c2"] == "Amt 1"
    assert up.calls[0] == ("folder", "A", "T", "Amt 2")  # the move first
    assert 1 < up.max_in_flight <= 3  # concurrent, within a batch of 3
    failed = [r for r in await items(session_factory, run_id) if r.state == "failed"]
    assert [(r.object_id, r.error) for r in failed] == [("d3", "403: Fehlende Berechtigung")]
    renumbered = [r for r in await items(session_factory, run_id) if r.result.get("renumbered")]
    assert [r.object_id for r in renumbered] == ["d2"]

    # The right is granted; a re-run tries only the failed item again.
    up.fail_documents = set()
    up.calls.clear()
    async with session_factory() as session:
        for row in (
            await session.execute(select(ReorgItem).where(ReorgItem.state == "failed"))
        ).scalars():
            row.state = "planned"
        await session.commit()
    await jobs.execute(rt, run_id)
    assert up.calls == [("document", "d3", "Amt 2")]
    assert (await run_of(session_factory, run_id)).state == "completed"


async def test_pause_stops_after_the_batch(session_factory):
    up = FakeUpstream()
    rt = runtime(session_factory, up, batch_size=2, concurrency=2)
    run_id = await new_run(session_factory, [
        {"source_folder_id": "A", "target_parent_id": "T", "value": "Amt 2"},
    ])  # fmt: skip
    await jobs.plan(rt, run_id)
    async with session_factory() as session:
        run = await session.get(ReorgRun, run_id)
        run.state, run.pause_requested = "running", True
        await session.commit()
    await jobs.execute(rt, run_id)
    run = await run_of(session_factory, run_id)
    assert run.state == "paused" and run.counts["planned"] == 6 and up.calls == []


async def test_four_eyes_approval_queues_the_run(session_factory):
    up = FakeUpstream()
    rt = runtime(session_factory, up)
    run_id = await new_run(session_factory, [{"source_folder_id": "B", "value": "Amt 3"}],
                           state="awaiting_approval")  # fmt: skip
    async with session_factory() as session:
        run = await session.get(ReorgRun, run_id)
        run.approval_request_id, run.notes = "req-1", {"state_before_approval": "planned"}
        await session.commit()
    await jobs.check_approvals(rt)
    assert (await run_of(session_factory, run_id)).state == "awaiting_approval"
    up.approval = {"status": "rejected", "reason": "falsche Zuordnung", "rejected_by": "u2"}
    await jobs.check_approvals(rt)
    run = await run_of(session_factory, run_id)
    assert run.state == "planned" and "falsche Zuordnung" in run.error
    async with session_factory() as session:
        (await session.get(ReorgRun, run_id)).state = "awaiting_approval"
        await session.commit()
    up.approval = {"status": "approved", "approved_by": "u2"}
    await jobs.check_approvals(rt)
    run = await run_of(session_factory, run_id)
    assert run.state == "queued" and run.notes["approved_by"] == "u2"
