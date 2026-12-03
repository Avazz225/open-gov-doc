"""API of the xdomea FVDaten exchange (P105-S36, ADR 0287 Decision 7).

- `POST /xdomea/fvdaten` (beta): a Fachverfahren's machine client sends a
  message - XML, or a ZIP with the message and its files - and gets the
  answer back: `0630` when it asked for an import confirmation (or sent
  0611), else `0629` when it asked for a receipt, else `202` without a body.
  `400` for a message that isn't valid 4.0.0 FVDaten, `409` for one already
  taken; the body is still the `0630` naming the reason.
- Exchange-folder connections and the message log, with user management
  (`admin.user_management`), like the Fachverfahren-Anbindungen."""

from __future__ import annotations

from datetime import datetime

from dms_common.api_contract import BETA
from dms_xdomea import fvdaten as fv
from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from integration_service import handover
from integration_service.fvdaten_intake import now
from integration_service.handover import HandoverError
from integration_service.models import FvConnection, FvMessage
from integration_service.settings import Settings

router = APIRouter()
settings = Settings()


class ConnectionIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    principal: str = Field(min_length=1, max_length=128)
    exchange_path: str = Field(min_length=1, max_length=500)
    active: bool = True


class ConnectionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    active: bool | None = None


class ConnectionOut(BaseModel):
    id: str
    name: str
    principal: str
    exchange_path: str
    active: bool
    created_by: str
    created_at: datetime
    updated_at: datetime
    last_polled_at: datetime | None


class MessageOut(BaseModel):
    id: str
    connection_id: str | None
    principal: str
    transport: str
    file_name: str | None
    message_uuid: str | None
    code: str | None
    message_name: str | None
    process_id: str | None
    status: str
    general_code: str | None
    items_total: int
    items_ok: int
    results: list | None
    error: str | None
    answers: list
    received_at: datetime
    finished_at: datetime | None


class MessagePage(BaseModel):
    items: list[MessageOut]
    total: int


def _principal(value: str) -> str:
    if not value:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    return value


async def _require_admin(request: Request, principal: str) -> None:
    if not await request.app.state.is_admin(principal):
        raise HTTPException(status_code=403, detail="Fehlende Rolle 'Nutzer-/Rechteverwaltung'")


def _message_out(row: FvMessage) -> MessageOut:
    return MessageOut(
        **{k: getattr(row, k) for k in MessageOut.model_fields if k != "message_name"},
        message_name=fv.MESSAGES.get(row.code or ""),
    )


@router.post("/xdomea/fvdaten", openapi_extra=BETA)
async def receive(
    request: Request,
    x_dms_principal: str = Header(default=""),
    content_type: str = Header(default="application/xml"),
):
    """Takes an FVDaten message from a Fachverfahren's machine client and
    answers it (see the module docstring)."""
    principal = _principal(x_dms_principal)
    if not await request.app.state.is_machine_principal(principal):
        raise HTTPException(status_code=403, detail="Nur Fachverfahren-Anbindungen senden FVDaten")
    body = await request.body()
    if len(body) > settings.fvdaten_max_message_bytes:
        raise HTTPException(status_code=413, detail="Nachricht zu groß")
    result = await request.app.state.fvdaten.take_http(body, content_type, principal)
    answers = {a.code: a.xml for a in result.answers}
    status = {fv.INVALID_XML: 400, fv.DUPLICATE: 409}.get(result.message.general_code or "", 200)
    xml = answers.get("0630") or answers.get("0629")
    headers = {"X-OG-Doc-FVDaten-Message": result.message.id}
    if xml is None:
        return Response(status_code=202, headers=headers)
    return Response(xml, status_code=status, media_type="application/xml", headers=headers)


@router.get("/fvdaten/connections", response_model=list[ConnectionOut])
async def list_connections(request: Request, x_dms_principal: str = Header(default="")):
    await _require_admin(request, _principal(x_dms_principal))
    async with request.app.state.session_factory() as session:
        rows = (await session.execute(select(FvConnection).order_by(FvConnection.name))).scalars()
        return [ConnectionOut.model_validate(r, from_attributes=True) for r in rows]


@router.post("/fvdaten/connections", response_model=ConnectionOut, status_code=201)
async def create_connection(
    payload: ConnectionIn, request: Request, x_dms_principal: str = Header(default="")
):
    principal = _principal(x_dms_principal)
    await _require_admin(request, principal)
    if not await request.app.state.is_machine_principal(payload.principal):
        raise HTTPException(status_code=422, detail="Keine Fachverfahren-Anbindung")
    try:
        path = handover.safe_relative(payload.exchange_path)
    except HandoverError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    stamp = now()
    row = FvConnection(
        name=payload.name,
        principal=payload.principal,
        exchange_path=path,
        active=payload.active,
        created_by=principal,
        created_at=stamp,
        updated_at=stamp,
    )
    async with request.app.state.session_factory() as session:
        clash = await session.execute(
            select(FvConnection.id).where(FvConnection.exchange_path == path)
        )
        if clash.first() is not None:
            raise HTTPException(status_code=409, detail="Austauschpfad schon vergeben")
        session.add(row)
        await session.commit()
        await session.refresh(row)
    try:
        request.app.state.fvdaten.ensure_dirs(row)
    except OSError:
        pass  # the poll loop tries again and logs it
    await request.app.state.publish_event(
        "integration.fvdaten.connection_created",
        row.id,
        {"name": row.name, "principal": row.principal, "exchange_path": row.exchange_path},
        principal,
    )
    return ConnectionOut.model_validate(row, from_attributes=True)


@router.patch("/fvdaten/connections/{connection_id}", response_model=ConnectionOut)
async def update_connection(
    connection_id: str,
    payload: ConnectionUpdate,
    request: Request,
    x_dms_principal: str = Header(default=""),
):
    principal = _principal(x_dms_principal)
    await _require_admin(request, principal)
    async with request.app.state.session_factory() as session:
        row = await session.get(FvConnection, connection_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Anbindung nicht gefunden")
        changes = payload.model_dump(exclude_unset=True)
        for key, value in changes.items():
            setattr(row, key, value)
        row.updated_at = now()
        await session.commit()
        await session.refresh(row)
    await request.app.state.publish_event(
        "integration.fvdaten.connection_updated",
        connection_id,
        {"changed_fields": sorted(changes)},
        principal,
    )
    return ConnectionOut.model_validate(row, from_attributes=True)


@router.delete("/fvdaten/connections/{connection_id}", status_code=204)
async def delete_connection(
    connection_id: str, request: Request, x_dms_principal: str = Header(default="")
):
    """Stops taking messages from the folder; the folder and the log stay."""
    principal = _principal(x_dms_principal)
    await _require_admin(request, principal)
    async with request.app.state.session_factory() as session:
        row = await session.get(FvConnection, connection_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Anbindung nicht gefunden")
        await session.delete(row)
        await session.commit()
    await request.app.state.publish_event(
        "integration.fvdaten.connection_deleted", connection_id, {}, principal
    )
    return Response(status_code=204)


@router.get("/fvdaten/messages", response_model=MessagePage)
async def list_messages(
    request: Request,
    status: str | None = Query(default=None, pattern=r"^(processed|partial|rejected|failed)$"),
    connection_id: str | None = None,
    principal_filter: str | None = Query(default=None, alias="principal"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    x_dms_principal: str = Header(default=""),
):
    await _require_admin(request, _principal(x_dms_principal))
    statement = select(FvMessage)
    if status:
        statement = statement.where(FvMessage.status == status)
    if connection_id:
        statement = statement.where(FvMessage.connection_id == connection_id)
    if principal_filter:
        statement = statement.where(FvMessage.principal == principal_filter)
    async with request.app.state.session_factory() as session:
        total = (
            await session.execute(select(func.count()).select_from(statement.subquery()))
        ).scalar_one()
        rows = (
            await session.execute(
                statement.order_by(FvMessage.received_at.desc()).limit(limit).offset(offset)
            )
        ).scalars()
        return MessagePage(items=[_message_out(r) for r in rows], total=total)
