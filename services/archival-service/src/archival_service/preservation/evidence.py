"""Evidence records: fetch, keep, check (P104-S3, ADR 0279, decision 3).

For a document's sent versions, a check does three things:
1. `ArchiveEvidenceRequest` for the archive object - one evidence record
   per version, kept in `preservation_evidence` (a renewed record, i.e. new
   bytes, is a new row);
2. `ArchiveRetrievalRequest` for the version and a comparison of the file's
   SHA-256 in the returned package with the hash OG Doc recorded at
   submission - the middleware still holds what OG Doc gave it;
3. the middleware's `Verify` of the evidence record against that package.

All three passing makes the record `preserved`. A middleware usually
produces the evidence record some time after the submission (timestamps are
collected in batches), so "no record yet" is not an error: the check comes
back in an hour. After a check the next one is due in
`evidence_check_days`.

The same retrieval serves restoring a version's content from the
middleware (`content_from_middleware`), used when OG Doc's own copy is
gone."""

from __future__ import annotations

import base64
import hashlib
import logging
from datetime import UTC, datetime, timedelta

from lxml import etree
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from archival_service.models import PreservationEvidence, PreservationRecord
from archival_service.preservation import xaip
from archival_service.preservation.backend import (
    EvidenceRecord,
    PreservationBackend,
    PreservationError,
)
from archival_service.preservation.schema import XAIP_NS

logger = logging.getLogger(__name__)

NOT_YET_RETRY = timedelta(hours=1)
CHECKABLE_STATES = ("submitted", "preserved")
_NS = {"xaip": XAIP_NS}


class ContentMismatchError(Exception):
    """The middleware's copy doesn't match the hash OG Doc recorded."""


def file_from_package(package: etree._Element, version_number: int) -> bytes:
    """The version's file (`V<n>-file`) from a retrieved XAIP/DXAIP, checked
    against the checksum written in the package."""
    object_id = f"{xaip.version_id(version_number)}-file"
    data_object = package.find(f".//xaip:dataObject[@dataObjectID='{object_id}']", _NS)
    if data_object is None:
        raise ContentMismatchError(f"Das Paket enthält kein {object_id}")
    data = base64.b64decode(data_object.findtext("xaip:binaryData", namespaces=_NS) or "")
    written = (data_object.findtext("xaip:checkSum/xaip:checkSum", namespaces=_NS) or "").lower()
    if written and hashlib.sha256(data).hexdigest() != written:
        raise ContentMismatchError(f"{object_id} passt nicht zur Prüfsumme im Paket")
    return data


async def content_from_middleware(
    record: PreservationRecord, backend: PreservationBackend
) -> bytes:
    """A version's file as the middleware keeps it, checked against the hash
    OG Doc recorded at submission."""
    if not record.aoid or not record.middleware_version_id:
        raise ContentMismatchError("Version wurde nie an die Middleware übergeben")
    package = await backend.retrieve(record.aoid, [record.middleware_version_id])
    data = file_from_package(package, record.version_number)
    if record.file_sha256 and hashlib.sha256(data).hexdigest() != record.file_sha256:
        raise ContentMismatchError(
            "Die Fassung in der Middleware weicht von der übergebenen ab (SHA-256)"
        )
    return data


def due(record: PreservationRecord, now: datetime) -> bool:
    return (
        record.state in CHECKABLE_STATES
        and record.aoid is not None
        and record.delete_requested_at is None
        and (record.evidence_due_at is None or record.evidence_due_at <= now)
    )


async def latest(session: AsyncSession, record_id: str) -> PreservationEvidence | None:
    return (
        await session.execute(
            select(PreservationEvidence)
            .where(PreservationEvidence.record_id == record_id)
            .order_by(PreservationEvidence.fetched_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def remove_for_document(session: AsyncSession, document_id: str) -> None:
    """The archive object is deleted, so its evidence goes too."""
    await session.execute(
        delete(PreservationEvidence).where(PreservationEvidence.document_id == document_id)
    )


async def _keep(
    session: AsyncSession, record: PreservationRecord, found: EvidenceRecord, now: datetime
) -> PreservationEvidence:
    digest = hashlib.sha256(found.data).hexdigest()
    previous = await latest(session, record.id)
    if previous is not None and previous.sha256 == digest:
        return previous
    row = PreservationEvidence(
        record_id=record.id,
        document_id=record.document_id,
        version_number=record.version_number,
        aoid=record.aoid,
        version_id=found.version_id or record.middleware_version_id,
        format=found.format,
        data=found.data,
        sha256=digest,
        fetched_at=now,
    )
    session.add(row)
    await session.flush()
    return row


async def check_records(
    session: AsyncSession,
    records: list[PreservationRecord],
    backend: PreservationBackend,
    *,
    check_days: int,
    emit=None,
) -> None:
    """Fetches and checks the evidence of these records (one document, one
    archive object). Failures are noted on the records and retried with
    backoff; they never change a record's state back."""
    if not records:
        return
    now = datetime.now(UTC)
    aoid = records[0].aoid
    version_ids = [r.middleware_version_id for r in records if r.middleware_version_id]
    try:
        found = await backend.evidence(aoid, version_ids)
    except PreservationError as exc:
        for record in records:
            _later(record, f"Beweisnachweis nicht abrufbar: {exc}", now)
        await session.flush()
        return

    by_version = {f.version_id: f for f in found}
    for record in records:
        match = by_version.get(record.middleware_version_id) or (
            found[0] if len(found) == 1 and len(records) == 1 else None
        )
        if match is None:
            record.evidence_message = "Noch kein Beweisnachweis von der Middleware"
            record.evidence_due_at = now + NOT_YET_RETRY
            continue
        row = await _keep(session, record, match, now)
        record.last_evidence_at = now
        ok, message, report = await _verify(record, match, backend)
        row.verified_at = now
        row.verify_ok = ok
        row.verify_message = message[:1024]
        row.verify_report = report
        record.last_verified_at = now
        record.last_verify_ok = ok
        record.evidence_message = message[:1024]
        if ok:
            record.state = "preserved"
            record.evidence_due_at = now + timedelta(days=check_days)
        else:
            # A failed check is a finding, not a transport problem: it is
            # shown and checked again the next day, not hammered.
            record.evidence_due_at = now + timedelta(days=1)
        record.updated_at = now
        if emit is not None:
            await emit(
                "archival.preservation.verified",
                record.document_id,
                {
                    "version_number": record.version_number,
                    "aoid": record.aoid,
                    "ok": ok,
                    "message": message[:300],
                    "evidence_sha256": row.sha256,
                },
            )
    await session.flush()


async def _verify(
    record: PreservationRecord, found: EvidenceRecord, backend: PreservationBackend
) -> tuple[bool, str, bytes | None]:
    try:
        package = await backend.retrieve(record.aoid, [record.middleware_version_id])
        data = file_from_package(package, record.version_number)
    except PreservationError as exc:
        return False, f"Version nicht abrufbar: {exc}", None
    except ContentMismatchError as exc:
        return False, str(exc), None
    if record.file_sha256 and hashlib.sha256(data).hexdigest() != record.file_sha256:
        return False, "Die Fassung in der Middleware weicht von der übergebenen ab (SHA-256)", None
    try:
        result = await backend.verify(found, package)
    except PreservationError as exc:
        return False, f"Prüfung nicht möglich: {exc}", None
    if result.result.ok:
        return True, "Beweisnachweis gültig, Fassung unverändert", result.report
    detail = result.result.message or result.result.minor or result.result.major
    return False, f"Beweisnachweis ungültig: {detail}", result.report


def _later(record: PreservationRecord, message: str, now: datetime) -> None:
    """The middleware couldn't answer: try again in an hour (the check is
    periodic anyway; no need for a steep backoff)."""
    record.evidence_message = message[:1024]
    record.evidence_due_at = now + NOT_YET_RETRY
    record.updated_at = now
