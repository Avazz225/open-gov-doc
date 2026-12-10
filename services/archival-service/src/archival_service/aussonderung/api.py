"""HTTP API of the Aussonderung to the competent archive (P105-S14, ADR 0285).

All of it needs `admin.deletion` (role `domain-admin-deletion`): offering
records to the archive decides when they are deleted.

- `GET/PUT /aussonderung/config`: the archive, version, procedure, transport,
  schedule. Saving tells folder- and document-service at once whether to hand
  due objects over.
- `GET /aussonderung/due`: what would be offered now.
- `POST /aussonderung/runs` (`{"selection": [{kind, object_id}]}` or none for
  everything due), `GET /aussonderung/runs`, `GET /aussonderung/runs/{id}`.
- `GET /aussonderung/messages/{id}`: a message file (download).
- `POST /aussonderung/inbox`: an answer of the archive (XML or ZIP upload).
- `POST /aussonderung/runs/{id}/cancel`, `.../items/{item}/release`,
  `.../advance` (the next step now).
- `POST /aussonderung/exchange/poll`: read the exchange folder now."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from typing import Literal

import httpx
from dms_common import SERVICE_PRINCIPALS
from fastapi import APIRouter, Depends, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from archival_service.aussonderung import service
from archival_service.models import Aussonderung, AussonderungItem, AussonderungMessage

PERMISSION = "admin.deletion"
MAX_UPLOAD = 200 * 1024 * 1024

router = APIRouter(prefix="/aussonderung", tags=["aussonderung"])


class ConfigIn(BaseModel):
    enabled: bool = False
    archive_name: str = Field(default="", max_length=256)
    archive_short_name: str | None = Field(default=None, max_length=64)
    sender_name: str = Field(default="", max_length=256)
    sender_short_name: str | None = Field(default=None, max_length=64)
    version: Literal["4.0.0", "3.1.0"] = "4.0.0"
    procedure: Literal["full", "simplified"] = "full"
    transport: Literal["manual", "exchange"] = "manual"
    schedule_days: int | None = Field(default=None, ge=1, le=3650)


class ConfigOut(ConfigIn):
    exchange_dir: str | None = None
    last_collected_at: datetime | None = None
    updated_at: datetime | None = None
    updated_by: str | None = None
    # P107-S2: set (with status 202) when the change waits for a second
    # person; the configuration shown is still the current one.
    pending_approval_request_id: str | None = None


class Selected(BaseModel):
    kind: Literal["folder", "document", "case"]
    object_id: str


class RunIn(BaseModel):
    selection: list[Selected] | None = None


class ItemOut(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    kind: str
    object_id: str
    xdomea_uuid: str
    title: str
    kennzeichen: str | None
    state: str
    evaluation: str | None
    archivkennung: str | None
    error: str | None
    deleted_at: datetime | None


class MessageOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    code: str
    direction: str
    version: str
    message_uuid: str | None
    filename: str
    status: str
    detail: str | None
    created_at: datetime


class RunOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    state: str
    procedure: str
    version: str
    archive_name: str
    created_by: str
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None
    error: str | None
    counts: dict[str, int] = {}


class RunDetailOut(RunOut):
    items: list[ItemOut]
    messages: list[MessageOut]


async def _session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.session_factory() as session:
        yield session


async def _require(request: Request, principal: str) -> None:
    if not principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await request.app.state.permission_client.has_permission(principal, PERMISSION):
        raise HTTPException(
            status_code=403, detail="Fehlende Domain-Admin-Rolle 'Löschadministration'"
        )


def _is_service(principal: str) -> bool:
    return principal in SERVICE_PRINCIPALS or principal.startswith("system:")


def _rt(request: Request) -> service.Runtime:
    return service.runtime_from_state(request.app.state)


def _http(exc: service.AussonderungError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


def _upstream(exc: httpx.HTTPError) -> HTTPException:
    if isinstance(exc, httpx.HTTPStatusError):
        return HTTPException(
            status_code=502,
            detail=f"Nachbardienst antwortet {exc.response.status_code}: {exc.response.text[:300]}",
        )
    return HTTPException(status_code=502, detail=f"Nachbardienst nicht erreichbar: {exc}")


def _config_out(config, request: Request) -> ConfigOut:
    return ConfigOut(
        enabled=config.enabled,
        archive_name=config.archive_name or "",
        archive_short_name=config.archive_short_name,
        sender_name=config.sender_name or "",
        sender_short_name=config.sender_short_name,
        version=config.version,
        procedure=config.procedure,
        transport=config.transport,
        schedule_days=config.schedule_days,
        exchange_dir=getattr(request.app.state, "xdomea_exchange_dir", None),
        last_collected_at=config.last_collected_at,
        updated_at=config.updated_at,
        updated_by=config.updated_by,
    )


@router.get("/config", response_model=ConfigOut)
async def get_config(
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> ConfigOut:
    await _require(request, x_dms_principal)
    config = await service.get_config(session)
    await session.commit()
    return _config_out(config, request)


@router.put("/config", response_model=ConfigOut)
async def put_config(
    payload: ConfigIn,
    request: Request,
    response: Response,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> ConfigOut:
    await _require(request, x_dms_principal)
    if payload.enabled and (not payload.archive_name.strip() or not payload.sender_name.strip()):
        raise HTTPException(status_code=422, detail="Archiv und eigene Behörde müssen benannt sein")
    if payload.transport == "exchange" and not getattr(
        request.app.state, "xdomea_exchange_dir", None
    ):
        raise HTTPException(
            status_code=422,
            detail="Kein Austauschordner eingerichtet (DMS_XDOMEA_EXCHANGE_DIR)",
        )
    # Four-eyes option (P107-S2, ADR 0291): which archive receives the
    # records and whether they go at all is worth a second person's look.
    # An unreachable permission-service refuses rather than skipping it.
    approvals = request.app.state.approval_client
    try:
        needs_approval = not _is_service(x_dms_principal) and await approvals.requires_approval(
            service.CONFIG_APPROVAL_ACTION
        )
        if needs_approval:
            created = await approvals.create_request(
                action_type=service.CONFIG_APPROVAL_ACTION,
                initiated_by=x_dms_principal,
                payload={"config": payload.model_dump()},
            )
    except httpx.HTTPError as exc:
        raise _upstream(exc) from exc
    if needs_approval:
        config = await service.get_config(session)
        await session.commit()
        response.status_code = 202
        out = _config_out(config, request)
        out.pending_approval_request_id = created["id"]
        return out
    try:
        config = await service.apply_config(
            _rt(request), session, payload.model_dump(), x_dms_principal
        )
    except httpx.HTTPError as exc:
        raise _upstream(exc) from exc
    return _config_out(config, request)


@router.get("/due")
async def due(
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> list[dict]:
    await _require(request, x_dms_principal)
    try:
        return await service.due_candidates(_rt(request), session)
    except httpx.HTTPError as exc:
        raise _upstream(exc) from exc


async def _counts(session: AsyncSession, run_id: str) -> dict[str, int]:
    rows = await session.execute(
        select(AussonderungItem.state).where(AussonderungItem.run_id == run_id)
    )
    counts: dict[str, int] = {}
    for (state,) in rows.all():
        counts[state] = counts.get(state, 0) + 1
    return counts


async def _detail(session: AsyncSession, run: Aussonderung) -> RunDetailOut:
    items = (
        (
            await session.execute(
                select(AussonderungItem)
                .where(AussonderungItem.run_id == run.id)
                .order_by(AussonderungItem.id)
            )
        )
        .scalars()
        .all()
    )
    messages = (
        (
            await session.execute(
                select(AussonderungMessage)
                .where(AussonderungMessage.run_id == run.id)
                .order_by(AussonderungMessage.created_at)
            )
        )
        .scalars()
        .all()
    )
    return RunDetailOut(
        **RunOut.model_validate(run).model_dump(exclude={"counts"}),
        counts=await _counts(session, run.id),
        items=[ItemOut.model_validate(i) for i in items],
        messages=[MessageOut.model_validate(m) for m in messages],
    )


@router.post("/runs", response_model=RunDetailOut, status_code=201)
async def create_run(
    payload: RunIn,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> RunDetailOut:
    await _require(request, x_dms_principal)
    selection = (
        [(s.kind, s.object_id) for s in payload.selection]
        if payload.selection is not None
        else None
    )
    try:
        run = await service.create_run(
            _rt(request), session, selection=selection, created_by=x_dms_principal
        )
    except service.AussonderungError as exc:
        await session.rollback()
        raise _http(exc) from exc
    except httpx.HTTPError as exc:
        await session.rollback()
        raise _upstream(exc) from exc
    await session.commit()
    return await _detail(session, run)


@router.get("/runs", response_model=list[RunOut])
async def list_runs(
    request: Request,
    state: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> list[RunOut]:
    await _require(request, x_dms_principal)
    query = select(Aussonderung).order_by(Aussonderung.created_at.desc()).limit(200)
    if state:
        query = query.where(Aussonderung.state == state)
    runs = (await session.execute(query)).scalars().all()
    result = []
    for run in runs:
        out = RunOut.model_validate(run)
        out.counts = await _counts(session, run.id)
        result.append(out)
    return result


async def _run(session: AsyncSession, run_id: str) -> Aussonderung:
    run = await session.get(Aussonderung, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Aussonderungslauf {run_id!r} unbekannt")
    return run


@router.get("/runs/{run_id}", response_model=RunDetailOut)
async def get_run(
    run_id: str,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> RunDetailOut:
    await _require(request, x_dms_principal)
    return await _detail(session, await _run(session, run_id))


@router.post("/runs/{run_id}/cancel", response_model=RunDetailOut)
async def cancel_run(
    run_id: str,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> RunDetailOut:
    await _require(request, x_dms_principal)
    run = await _run(session, run_id)
    try:
        await service.cancel(_rt(request), session, run, x_dms_principal)
    except service.AussonderungError as exc:
        raise _http(exc) from exc
    except httpx.HTTPError as exc:
        await session.rollback()
        raise _upstream(exc) from exc
    await session.commit()
    return await _detail(session, run)


@router.post("/runs/{run_id}/items/{item_id}/release", response_model=RunDetailOut)
async def release_item(
    run_id: str,
    item_id: int,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> RunDetailOut:
    await _require(request, x_dms_principal)
    run = await _run(session, run_id)
    item = await session.get(AussonderungItem, item_id)
    if item is None or item.run_id != run.id:
        raise HTTPException(status_code=404, detail="Objekt gehört nicht zu diesem Lauf")
    try:
        await service.release_item(_rt(request), session, run, item, x_dms_principal)
    except service.AussonderungError as exc:
        raise _http(exc) from exc
    except httpx.HTTPError as exc:
        await session.rollback()
        raise _upstream(exc) from exc
    await session.commit()
    return await _detail(session, run)


@router.post("/runs/{run_id}/advance", response_model=RunDetailOut)
async def advance_run(
    run_id: str,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> RunDetailOut:
    """Runs the next step now instead of at the next tick (deletions after an
    evaluation or import confirmation, the transfer)."""
    await _require(request, x_dms_principal)
    run = await _run(session, run_id)
    try:
        await service.advance(_rt(request), session, run)
    except service.AussonderungError as exc:
        raise _http(exc) from exc
    except httpx.HTTPError as exc:
        await session.rollback()
        raise _upstream(exc) from exc
    await session.commit()
    return await _detail(session, run)


@router.get("/messages")
async def list_messages(
    request: Request,
    status: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> list[MessageOut]:
    """Messages, e.g. `?status=unmatched` for answers no run fitted."""
    await _require(request, x_dms_principal)
    query = select(AussonderungMessage).order_by(AussonderungMessage.created_at.desc()).limit(500)
    if status:
        query = query.where(AussonderungMessage.status == status)
    return [MessageOut.model_validate(m) for m in (await session.execute(query)).scalars().all()]


def _read_file(path: str) -> bytes | None:
    file = Path(path)
    return file.read_bytes() if file.is_file() else None


@router.get("/messages/{message_id}")
async def download_message(
    message_id: str,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> Response:
    await _require(request, x_dms_principal)
    message = await session.get(AussonderungMessage, message_id)
    if message is None:
        raise HTTPException(status_code=404, detail="Nachricht unbekannt")
    content = await asyncio.to_thread(_read_file, message.path)
    if content is None:
        raise HTTPException(status_code=410, detail="Die Datei der Nachricht fehlt")
    media = "application/zip" if message.filename.endswith(".zip") else "application/xml"
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{message.filename}"'},
    )


@router.post("/inbox")
async def inbox(
    request: Request,
    file: UploadFile = File(...),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> dict:
    """An answer of the archive (0504, 0502, 0507, 0506), as XML or ZIP."""
    await _require(request, x_dms_principal)
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="Datei zu groß")
    try:
        result = await service.receive(_rt(request), session, data, file.filename or "upload")
    except service.AussonderungError as exc:
        raise _http(exc) from exc
    await session.commit()
    return result


@router.post("/exchange/poll")
async def poll_exchange(request: Request, x_dms_principal: str = Header(default="")) -> dict:
    """Reads the exchange folder's `eingang/` now instead of at the next
    tick."""
    await _require(request, x_dms_principal)
    rt = _rt(request)
    if rt.exchange_dir is None:
        raise HTTPException(status_code=409, detail="Kein Austauschordner eingerichtet")
    return {"handled": await service.poll_exchange(rt)}
