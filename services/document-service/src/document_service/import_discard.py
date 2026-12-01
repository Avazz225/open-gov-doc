"""Discarding the records of an import test run (P105-S3, ADR 0283 Decision 4).

A test run loads into a test folder of its own, and every record it creates
carries `provenance.test` and the run's id. Discarding the run removes those
records completely: storage objects and rows, without the trash and without
a deletion-register entry (user decision in P105-S1). They were never part
of the records, only a rehearsal of the migration.

It is refused as a whole, naming the records, when any of them is no longer
the import's alone:
- it isn't from this run, or isn't a test record;
- it is under legal hold, or was handed to the archive;
- someone added a version after the import;
- another document was derived from it (a signature, an extract);
- a document the run didn't create sits in one of the run's folders."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from document_service import provenance as provenance_fields
from document_service import repository
from document_service.models import Document
from document_service.storage_client import StorageClient


@dataclass
class Blocker:
    document_id: str
    title: str
    reason: str

    def to_json(self) -> dict:
        return {"document_id": self.document_id, "title": self.title, "reason": self.reason}


@dataclass
class DiscardCheck:
    found: list[Document] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    blockers: list[Blocker] = field(default_factory=list)


async def check(
    session: AsyncSession,
    *,
    run_id: str,
    documents: dict[str, int],
    folder_ids: list[str],
) -> DiscardCheck:
    """`documents` maps each document id to the number of versions the run
    loaded. Documents already gone are only listed as `missing`."""
    result = DiscardCheck()
    ids = set(documents)
    for document_id, versions in documents.items():
        document = await session.get(Document, document_id)
        if document is None:
            result.missing.append(document_id)
            continue
        result.found.append(document)
        prov = document.provenance or {}

        def block(reason: str, doc: Document = document) -> None:
            result.blockers.append(Blocker(doc.id, doc.title, reason))

        if prov.get("run_id") != run_id or not provenance_fields.is_test(prov):
            block("nicht aus diesem Testlauf")
            continue
        if await repository.has_active_hold(session, document.id):
            block("Aufbewahrungssperre (Legal Hold)")
        if document.archived_at is not None:
            block("an das Archiv übergeben")
        if document.current_version_number > versions:
            added = document.current_version_number - versions
            block(f"nach dem Import geändert ({added} neue Version(en))")
    if ids:
        derived = (
            await session.execute(
                select(Document).where(
                    Document.derived_from_document_id.in_(ids), Document.id.not_in(ids)
                )
            )
        ).scalars()
        for document in derived:
            result.blockers.append(
                Blocker(
                    document.derived_from_document_id or "",
                    document.title,
                    f"Dokument {document.id} ist davon abgeleitet",
                )
            )
    if folder_ids:
        foreign = (
            await session.execute(
                select(Document).where(
                    Document.folder_id.in_(folder_ids),
                    Document.id.not_in(ids) if ids else Document.id.is_not(None),
                )
            )
        ).scalars()
        for document in foreign:
            result.blockers.append(
                Blocker(
                    document.id, document.title, "liegt im Testordner, stammt nicht aus dem Lauf"
                )
            )
    return result


async def discard(
    session: AsyncSession, storage: StorageClient, documents: list[Document], *, bypass_role: str
) -> list[str]:
    """Removes the documents completely: storage first (with the governance
    bypass, like a forced deletion: a test record keeps no retention, but a
    target's default object lock may still apply), then the rows. No
    deletion-register entry."""
    removed = []
    for document in documents:
        for version in await repository.list_versions(session, document.id):
            await storage.delete(
                version.storage_object_key, bypass_governance=True, x_dms_roles=bypass_role
            )
        await repository.hard_delete_document(session, document.id)
        removed.append(document.id)
    return removed
