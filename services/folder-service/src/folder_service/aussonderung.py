"""Aussonderung hooks of folder-service (P105-S14, ADR 0285): archival-service
offers folders past their retention to the competent archive (as xdomea
`Akte`s) instead of folder-service deleting them.

- `PUT /aussonderung/mode`: archival-service switches the hand-over on or
  off (an archive is configured or not). While on, the retention loop
  leaves an offerable due folder alone instead of trashing or
  force-deleting it (`offerable`).
- `GET /aussonderung/due`: the topmost offerable due folders.
- `GET /aussonderung/tree/{id}`: a folder with its active subfolders, for
  the offer and the transfer.
- `POST /aussonderung/hold` / `release`: the system hold while a run has the
  folders - legal-hold rows set by `archival-service` with the run as the
  reason, so every deletion path refuses them.
- `POST /aussonderung/delete`: after the archive's answer, the folders and
  their subfolders go for good, each with a deletion-register entry naming
  the archive's decision. The documents must be gone first (document-service
  deletes them the same way).

All of it is for archival-service only: the capability
`document.disposal_callback` (role `archival-service-callback`)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from folder_service import repository
from folder_service.models import Folder, LegalHold

CAPABILITY = "document.disposal_callback"
HOLD_SET_BY = "archival-service"
TRIGGERS = ("aussonderung_archived", "aussonderung_destroyed")

router = APIRouter(prefix="/aussonderung", tags=["aussonderung"])


class ModeIn(BaseModel):
    active: bool


class HoldIn(BaseModel):
    folder_ids: list[str] = Field(min_length=1, max_length=10000)
    run_id: str = Field(min_length=1, max_length=64)


class DeleteIn(BaseModel):
    folder_ids: list[str] = Field(min_length=1, max_length=10000)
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


async def offerable(folder: Folder, object_type_client, cache: dict[int, bool]) -> bool:
    """A due folder goes to the archive unless it is a teamspace root, is
    pseudonymised instead of deleted at expiry, or its type is „nicht
    anbietungspflichtig"."""
    if folder.structure_exempt or folder.retention_pseudonymize:
        return False
    if folder.object_type_id is None:
        return True
    if folder.object_type_id not in cache:
        object_type = await object_type_client.get(folder.object_type_id)
        cache[folder.object_type_id] = bool(object_type and object_type.get("aussonderung_exempt"))
    return not cache[folder.object_type_id]


async def _is_due(session: AsyncSession, folder_id: str | None, now: datetime) -> bool:
    if folder_id is None:
        return False
    folder = await session.get(Folder, folder_id)
    return bool(
        folder
        and folder.deleted_at is None
        and folder.retention_until is not None
        and folder.retention_until <= now
    )


async def _has_due_ancestor(session: AsyncSession, folder: Folder, now: datetime) -> bool:
    seen = {folder.id}
    parent_id = folder.parent_id
    while parent_id and parent_id not in seen:
        if await _is_due(session, parent_id, now):
            return True
        seen.add(parent_id)
        parent = await session.get(Folder, parent_id)
        parent_id = parent.parent_id if parent else None
    return False


def _folder_out(folder: Folder) -> dict:
    return {
        "id": folder.id,
        "name": folder.name,
        "parent_id": folder.parent_id,
        "object_type_id": folder.object_type_id,
        "attributes": folder.attributes or {},
        "created_at": folder.created_at.isoformat() if folder.created_at else None,
        "retention_until": folder.retention_until.isoformat() if folder.retention_until else None,
        # P109-S6 (ADR 0293): the file's unit, Aktenzeichen, Aussonderungsart.
        "aktenplan_unit_id": folder.aktenplan_unit_id,
        "kennzeichen": folder.kennzeichen,
        "aussonderungsart": folder.aussonderungsart,
    }


async def _whole_subtree(session: AsyncSession, folder_id: str) -> list[str]:
    """The folder and every descendant, trashed ones included (they belong to
    the Akte, and a parent can't go before its children), breadth-first."""
    ids, frontier = [folder_id], [folder_id]
    while frontier:
        rows = await session.execute(select(Folder.id).where(Folder.parent_id.in_(frontier)))
        frontier = [row[0] for row in rows.all() if row[0] not in ids]
        ids.extend(frontier)
    return ids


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
    """The topmost folders past their retention that would be offered: no
    active hold, not deleted, offerable, and no due ancestor (which would be
    offered with them)."""
    await _require_archival(request, x_dms_principal)
    now = datetime.now(UTC)
    cache: dict[int, bool] = {}
    result = []
    for folder in await repository.list_due_for_retention_action(session):
        if not await offerable(folder, request.app.state.object_type_client, cache):
            continue
        if await _has_due_ancestor(session, folder, now):
            continue
        result.append(_folder_out(folder))
    await session.commit()
    return result


@router.get("/tree/{folder_id}")
async def tree(
    folder_id: str,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> dict:
    await _require_archival(request, x_dms_principal)
    root = await session.get(Folder, folder_id)
    if root is None or root.deleted_at is not None:
        raise HTTPException(status_code=404, detail=f"Ordner {folder_id!r} unbekannt")

    async def build(folder: Folder) -> dict:
        node = _folder_out(folder)
        rows = await session.execute(
            select(Folder)
            .where(Folder.parent_id == folder.id, Folder.deleted_at.is_(None))
            .order_by(Folder.name)
        )
        node["children"] = [await build(child) for child in rows.scalars().all()]
        return node

    return await build(root)


@router.post("/hold")
async def hold(
    payload: HoldIn,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> dict:
    """One hold per folder and run; idempotent."""
    await _require_archival(request, x_dms_principal)
    reason = hold_reason(payload.run_id)
    created = 0
    for folder_id in payload.folder_ids:
        existing = await session.execute(
            select(LegalHold.id).where(
                LegalHold.folder_id == folder_id,
                LegalHold.reason == reason,
                LegalHold.released_at.is_(None),
            )
        )
        if existing.first() is not None:
            continue
        try:
            await repository.create_legal_hold(
                session, folder_id, set_by=HOLD_SET_BY, reason=reason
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
            LegalHold.folder_id.in_(payload.folder_ids),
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
    """Deletes each folder with its subfolders, deepest first, each with a
    deletion-register entry. Refused (409) while documents remain in the
    subtree; a folder already gone counts as deleted."""
    await _require_archival(request, x_dms_principal)
    if payload.trigger not in TRIGGERS:
        raise HTTPException(status_code=422, detail=f"trigger: erlaubt sind {TRIGGERS}")
    from folder_service.main import publish_event

    deleted: list[str] = []
    for folder_id in payload.folder_ids:
        if await session.get(Folder, folder_id) is None:
            continue
        subtree = await _whole_subtree(session, folder_id)
        remaining = await request.app.state.document_client.count_active(subtree)
        if remaining:
            raise HTTPException(
                status_code=409,
                detail=f"Ordner {folder_id!r} enthält noch {remaining} Dokument(e)",
            )
        # `subtree` is breadth-first: reversed, children go before parents.
        for fid in reversed(subtree):
            await repository.create_deletion_register_entry(
                session,
                fid,
                trigger=payload.trigger,
                reason=payload.reason,
                triggered_by=HOLD_SET_BY,
            )
            await repository.hard_delete_folder(session, fid)
            deleted.append(fid)
    await session.commit()
    for fid in deleted:
        await publish_event(
            "folder.aussonderung.deleted",
            fid,
            {"trigger": payload.trigger, "reason": payload.reason},
            actor=HOLD_SET_BY,
        )
        await publish_event(
            "folder.resource.deleted", subject=fid, payload={"resource_id": fid}, actor=HOLD_SET_BY
        )
    return {"deleted": deleted}
