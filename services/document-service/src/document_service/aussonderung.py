"""Aussonderung hooks of document-service (P105-S14, ADR 0285): archival-service
offers documents past their retention to the competent archive (inside their
Akte, or alone) instead of document-service deleting them.

- `PUT /aussonderung/mode`: archival-service switches the hand-over on or
  off. While on, the retention loop leaves an offerable due document alone.
- `GET /aussonderung/due`: offerable documents past their retention.
- `GET /aussonderung/documents?folder_id=…&document_id=…`: documents with
  their versions, for the offer and the transfer.
- `POST /aussonderung/hold` / `release`: the system hold while a run has the
  documents (legal-hold rows set by `archival-service`, the run as reason).
- `POST /aussonderung/delete`: after the archive's answer, the documents go
  for good (content and rows), each with a deletion-register entry naming the
  archive's decision.

For archival-service only: capability `document.disposal_callback`."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from document_service import repository, retention_actions
from document_service.models import Document, DocumentVersion, LegalHold

CAPABILITY = "document.disposal_callback"
HOLD_SET_BY = "archival-service"
TRIGGERS = ("aussonderung_archived", "aussonderung_destroyed")

router = APIRouter(prefix="/aussonderung", tags=["aussonderung"])


class ModeIn(BaseModel):
    active: bool


class HoldIn(BaseModel):
    document_ids: list[str] = Field(min_length=1, max_length=50000)
    run_id: str = Field(min_length=1, max_length=64)


class DeleteIn(BaseModel):
    document_ids: list[str] = Field(min_length=1, max_length=50000)
    trigger: str
    reason: str = Field(min_length=1, max_length=1024)


async def _session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.session_factory() as session:
        yield session


async def _require_archival(request: Request, principal: str) -> None:
    if not principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await request.app.state.permission_client.has_permission(principal, CAPABILITY):
        raise HTTPException(status_code=403, detail="Nur archival-service")


def hold_reason(run_id: str) -> str:
    return f"Aussonderung {run_id}"


async def offerable(document: Document, object_type_client, cache: dict[int, bool]) -> bool:
    """A due document goes to the archive unless it is pseudonymised instead
    of deleted at expiry, or its type is „nicht anbietungspflichtig"."""
    if document.retention_pseudonymize:
        return False
    if document.object_type_id is None:
        return True
    if document.object_type_id not in cache:
        object_type = await object_type_client.get(document.object_type_id)
        cache[document.object_type_id] = bool(
            object_type and object_type.get("aussonderung_exempt")
        )
    return not cache[document.object_type_id]


def _stamp(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


async def _document_out(session: AsyncSession, document: Document) -> dict:
    versions = await session.execute(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document.id)
        .order_by(DocumentVersion.version_number)
    )
    return {
        "id": document.id,
        "title": document.title,
        "folder_id": document.folder_id,
        "object_type_id": document.object_type_id,
        "attributes": document.attributes or {},
        "created_at": _stamp(document.created_at),
        "created_by": document.created_by,
        "retention_until": _stamp(document.retention_until),
        # Paper items (P108-S6b): xdomea `Medium` and the file's `Standort`.
        "medium": document.medium,
        "location_key": document.location_key,
        "versions": [
            {
                "version_number": v.version_number,
                "filename": v.filename,
                "content_type": v.content_type,
                "created_by": v.created_by,
                "created_at": _stamp(v.created_at),
            }
            for v in versions.scalars().all()
        ],
    }


@router.get("/mode")
async def get_mode(session: AsyncSession = Depends(_session)) -> dict:
    config = await repository.get_retention_config(session)
    await session.commit()
    return {"active": bool(config.aussonderung_active)}


@router.put("/mode")
async def put_mode(
    payload: ModeIn,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> dict:
    await _require_archival(request, x_dms_principal)
    config = await repository.get_retention_config(session)
    config.aussonderung_active = payload.active
    await session.commit()
    return {"active": payload.active}


@router.get("/due")
async def list_due(
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> list[dict]:
    await _require_archival(request, x_dms_principal)
    cache: dict[int, bool] = {}
    result = []
    for document in await repository.list_due_for_retention_action(session):
        if await offerable(document, request.app.state.object_type_client, cache):
            result.append(await _document_out(session, document))
    await session.commit()
    return result


@router.get("/documents")
async def list_documents(
    request: Request,
    folder_id: list[str] = Query(default=[]),
    document_id: list[str] = Query(default=[]),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> list[dict]:
    """Active documents in these folders, and these documents, with their
    versions."""
    await _require_archival(request, x_dms_principal)
    if not folder_id and not document_id:
        return []
    clauses = []
    if folder_id:
        clauses.append(Document.folder_id.in_(folder_id))
    if document_id:
        clauses.append(Document.id.in_(document_id))
    from sqlalchemy import or_

    rows = await session.execute(
        select(Document)
        .where(or_(*clauses), Document.deleted_at.is_(None))
        .order_by(Document.title)
    )
    return [await _document_out(session, d) for d in rows.scalars().all()]


@router.post("/hold")
async def hold(
    payload: HoldIn,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> dict:
    """One hold per document and run; idempotent."""
    await _require_archival(request, x_dms_principal)
    reason = hold_reason(payload.run_id)
    held = {
        row[0]
        for row in (
            await session.execute(
                select(LegalHold.document_id).where(
                    LegalHold.document_id.in_(payload.document_ids),
                    LegalHold.reason == reason,
                    LegalHold.released_at.is_(None),
                )
            )
        ).all()
    }
    created = 0
    for document_id in payload.document_ids:
        if document_id in held:
            continue
        try:
            await repository.create_legal_hold(
                session, document_id, set_by=HOLD_SET_BY, reason=reason
            )
        except repository.NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        created += 1
    await session.commit()
    return {"created": created}


@router.post("/release")
async def release(
    payload: HoldIn,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> dict:
    await _require_archival(request, x_dms_principal)
    rows = await session.execute(
        select(LegalHold).where(
            LegalHold.document_id.in_(payload.document_ids),
            LegalHold.reason == hold_reason(payload.run_id),
            LegalHold.released_at.is_(None),
        )
    )
    released = 0
    now = datetime.now(UTC)
    for row in rows.scalars().all():
        row.released_at = now
        row.released_by = HOLD_SET_BY
        released += 1
    await session.commit()
    return {"released": released}


@router.post("/delete")
async def delete(
    payload: DeleteIn,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> dict:
    """Deletes the documents for good (content in every storage target, the
    rows; the governance lock is bypassed as for a forced deletion), each
    with a deletion-register entry. A document already gone counts as
    deleted."""
    await _require_archival(request, x_dms_principal)
    if payload.trigger not in TRIGGERS:
        raise HTTPException(status_code=422, detail=f"trigger: erlaubt sind {TRIGGERS}")
    from document_service.main import publish_event, settings

    deleted: list[str] = []
    for document_id in payload.document_ids:
        if await session.get(Document, document_id) is None:
            continue
        await retention_actions.execute_forced_deletion(
            session,
            request.app.state.storage,
            document_id,
            reason=payload.reason,
            triggered_by=HOLD_SET_BY,
            governance_bypass_role=settings.governance_bypass_role,
            trigger=payload.trigger,
        )
        await session.commit()
        deleted.append(document_id)
    for document_id in deleted:
        # The forced-deletion events, so the search index, the permission
        # tree and the TR-ESOR middleware follow as for any final deletion;
        # `trigger` names the archive's decision.
        await publish_event(
            "document.force_deleted",
            document_id,
            {"reason": payload.reason, "triggered_by": HOLD_SET_BY, "trigger": payload.trigger},
            actor=HOLD_SET_BY,
        )
        await publish_event("document.resource.deleted", document_id, {"resource_id": document_id})
    return {"deleted": deleted}
