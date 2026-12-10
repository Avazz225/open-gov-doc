"""API of „An Fachverfahren übergeben“ (P105-S35, ADR 0287 Decision 6).

Targets are managed with user management (`admin.user_management`, like the
Fachverfahren-Anbindungen). Users list the targets they may use, request a
hand-over and see the hand-overs of a document or case they can read; the
requester (or an admin) retries a failed one."""

from __future__ import annotations

import asyncio
from datetime import datetime

from dms_common import outbound
from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select

from integration_service import handover, repository, signing
from integration_service.handover import HandoverError
from integration_service.models import HandoverTarget, HandoverTransfer, HandoverTransferDocument
from integration_service.settings import Settings

router = APIRouter()
settings = Settings()

STATUSES = ("pending", "sent", "acknowledged", "failed")


class TargetIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=1000)
    transport: str
    url: str | None = Field(default=None, max_length=2000)
    exchange_path: str | None = Field(default=None, max_length=500)
    allowed_object_type_ids: list[int] = Field(default_factory=list, max_length=200)
    allowed_folder_ids: list[str] = Field(default_factory=list, max_length=200)
    allowed_roles: list[str] = Field(default_factory=list, max_length=50)
    active: bool = True


class TargetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    url: str | None = Field(default=None, max_length=2000)
    exchange_path: str | None = Field(default=None, max_length=500)
    allowed_object_type_ids: list[int] | None = None
    allowed_folder_ids: list[str] | None = None
    allowed_roles: list[str] | None = None
    active: bool | None = None


class TargetOut(BaseModel):
    id: str
    name: str
    description: str
    transport: str
    url: str | None
    exchange_path: str | None
    allowed_object_type_ids: list[int]
    allowed_folder_ids: list[str]
    allowed_roles: list[str]
    active: bool
    signed: bool
    created_by: str
    created_at: datetime
    updated_at: datetime


class TargetCreated(TargetOut):
    secret: str | None = None


class AvailableTarget(BaseModel):
    id: str
    name: str
    description: str
    transport: str


class TransferIn(BaseModel):
    target_id: str
    kind: str = Field(pattern=r"^(document|folder|case)$")
    id: str = Field(min_length=1, max_length=128)
    include_original: bool = True
    include_pdf: bool = False
    include_metadata: bool = True
    responsibility_note: str | None = Field(default=None, max_length=2000)


class TransferDocument(BaseModel):
    document_id: str
    title: str


class TransferOut(BaseModel):
    id: str
    target_id: str | None
    target_name: str
    transport: str
    requested_by: str
    context_kind: str
    context_id: str
    context_name: str
    include_original: bool
    include_pdf: bool
    include_metadata: bool
    responsibility_note: str | None
    status: str
    attempts: int
    skipped_count: int
    manifest: dict | None
    error: str | None
    response_status: int | None
    acknowledgement: str | None
    created_at: datetime
    finished_at: datetime | None
    documents: list[TransferDocument] = []


class TransferPage(BaseModel):
    items: list[TransferOut]
    total: int


def _principal(value: str) -> str:
    if not value:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    return value


async def _require_admin(request: Request, principal: str) -> None:
    if not await request.app.state.is_admin(principal):
        raise HTTPException(status_code=403, detail="Fehlende Rolle 'Nutzer-/Rechteverwaltung'")


def _target_out(target: HandoverTarget, secret: str | None = None):
    data = {
        **{k: getattr(target, k) for k in TargetOut.model_fields if k != "signed"},
        "signed": target.secret_encrypted is not None,
    }
    return TargetCreated(**data, secret=secret) if secret else TargetOut(**data)


async def _validate(transport: str, url: str | None, exchange_path: str | None) -> tuple:
    if transport not in handover.TRANSPORT_NAMES:
        raise HTTPException(status_code=422, detail="Transport: http, folder oder xdomea")
    if transport == "http":
        if not url or not url.lower().startswith(("http://", "https://")):
            raise HTTPException(status_code=422, detail="HTTP-Ziel braucht eine http(s)-URL")
        try:
            await asyncio.to_thread(
                outbound.check,
                url,
                settings.integration_allowed_networks,
                setting="DMS_INTEGRATION_ALLOWED_NETWORKS",
            )
        except outbound.OutboundRefused as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return url, None
    try:
        return None, handover.safe_relative(exchange_path or "")
    except HandoverError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _publish(request: Request):
    return request.app.state.publish_event


@router.get("/handover/targets", response_model=list[TargetOut])
async def list_targets(request: Request, x_dms_principal: str = Header(default="")):
    principal = _principal(x_dms_principal)
    await _require_admin(request, principal)
    async with request.app.state.session_factory() as session:
        targets = (
            await session.execute(select(HandoverTarget).order_by(HandoverTarget.name))
        ).scalars()
        return [_target_out(t) for t in targets]


@router.post("/handover/targets", response_model=TargetCreated, status_code=201)
async def create_target(
    payload: TargetIn, request: Request, x_dms_principal: str = Header(default="")
):
    principal = _principal(x_dms_principal)
    await _require_admin(request, principal)
    url, exchange_path = await _validate(payload.transport, payload.url, payload.exchange_path)
    secret = signing.new_secret() if payload.transport == "http" else None
    now = handover.now()
    target = HandoverTarget(
        **payload.model_dump(exclude={"url", "exchange_path"}),
        url=url,
        exchange_path=exchange_path,
        secret_encrypted=repository.encrypt(secret, settings.integration_secrets_key)
        if secret
        else None,
        created_by=principal,
        created_at=now,
        updated_at=now,
    )
    async with request.app.state.session_factory() as session:
        session.add(target)
        await session.commit()
        await session.refresh(target)
    await _publish(request)(
        "integration.handover.target_created",
        target.id,
        {"name": target.name, "transport": target.transport},
        principal,
    )
    return _target_out(target, secret)


async def _load_target(request: Request, session, target_id: str) -> HandoverTarget:
    target = await session.get(HandoverTarget, target_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Übergabeziel nicht gefunden")
    return target


_EXPORT_FIELDS = (
    "name", "description", "transport", "url", "exchange_path", "allowed_object_type_ids",
    "allowed_folder_ids", "allowed_roles", "active",
)  # fmt: skip


@router.get("/handover/targets/export")
async def export_targets(request: Request, x_dms_principal: str = Header(default="")) -> list:
    """For config-service's export (P107-S2, ADR 0291): every target without
    its signing secret. Object type and folder ids are this installation's
    own, as with the webhook subscriptions."""
    await _require_admin(request, _principal(x_dms_principal))
    async with request.app.state.session_factory() as session:
        targets = (
            await session.execute(select(HandoverTarget).order_by(HandoverTarget.name))
        ).scalars()
        return [{f: getattr(t, f) for f in _EXPORT_FIELDS} for t in targets]


@router.post("/handover/targets/import")
async def import_targets(
    entries: list[dict], request: Request, x_dms_principal: str = Header(default="")
) -> dict:
    """For config-service's import (P107-S2): by name - an existing target
    is updated (its transport stays: a changed transport is an error), a new
    one is created, an HTTP target with a fresh secret the admin rotates to
    see. Every entry is validated like an admin's own."""
    principal = _principal(x_dms_principal)
    await _require_admin(request, principal)
    created = updated = 0
    errors: list[str] = []
    async with request.app.state.session_factory() as session:
        existing = {t.name: t for t in (await session.execute(select(HandoverTarget))).scalars()}
        for raw in entries:
            # One broken entry is that entry's error, not the whole import's.
            try:
                entry = TargetIn.model_validate(raw)
            except ValidationError as exc:
                errors.append(f"{raw.get('name') or '?'}: {exc.errors()[0]['msg']}")
                continue
            try:
                url, exchange_path = await _validate(
                    entry.transport, entry.url, entry.exchange_path
                )
            except HTTPException as exc:
                errors.append(f"{entry.name}: {exc.detail}")
                continue
            now = handover.now()
            values = entry.model_dump(exclude={"url", "exchange_path"})
            target = existing.get(entry.name)
            if target is not None:
                if target.transport != entry.transport:
                    errors.append(f"{entry.name}: Transport {target.transport} bleibt")
                    continue
                for key, value in values.items():
                    setattr(target, key, value)
                target.url, target.exchange_path, target.updated_at = url, exchange_path, now
                updated += 1
            else:
                secret = signing.new_secret() if entry.transport == "http" else None
                session.add(HandoverTarget(
                    **values, url=url, exchange_path=exchange_path,
                    secret_encrypted=repository.encrypt(secret, settings.integration_secrets_key)
                    if secret else None,
                    created_by=principal, created_at=now, updated_at=now,
                ))  # fmt: skip
                created += 1
        await session.commit()
    if created or updated:
        await _publish(request)(
            "integration.handover.targets_imported",
            "handover-targets",
            {"created": created, "updated": updated},
            principal,
        )
    return {"created": created, "updated": updated, "errors": errors}


@router.get("/handover/targets/available", response_model=list[AvailableTarget])
async def available_targets(
    request: Request,
    kind: str = Query(pattern=r"^(document|folder|case)$"),
    id: str = Query(min_length=1),
    x_dms_principal: str = Header(default=""),
):
    """The targets the caller may use for this object. For a document its
    object type and folder must suit the target; for a folder or case that is
    checked per document when sending."""
    principal = _principal(x_dms_principal)
    service = request.app.state.handover
    async with request.app.state.session_factory() as session:
        targets = list(
            (await session.execute(select(HandoverTarget).order_by(HandoverTarget.name))).scalars()
        )
    usable = await service.usable_targets(principal, targets)
    if usable and kind == "document":
        documents = await service.sources.documents_by_ids([id])
        if not documents:
            return []
        usable = [t for t in usable if await service.allowed_by_target(t, documents[0])]
    return [
        AvailableTarget(id=t.id, name=t.name, description=t.description, transport=t.transport)
        for t in usable
    ]


@router.get("/handover/targets/{target_id}", response_model=TargetOut)
async def get_target(target_id: str, request: Request, x_dms_principal: str = Header(default="")):
    principal = _principal(x_dms_principal)
    await _require_admin(request, principal)
    async with request.app.state.session_factory() as session:
        return _target_out(await _load_target(request, session, target_id))


@router.patch("/handover/targets/{target_id}", response_model=TargetOut)
async def update_target(
    target_id: str,
    payload: TargetUpdate,
    request: Request,
    x_dms_principal: str = Header(default=""),
):
    principal = _principal(x_dms_principal)
    await _require_admin(request, principal)
    changes = payload.model_dump(exclude_unset=True)
    async with request.app.state.session_factory() as session:
        target = await _load_target(request, session, target_id)
        if "url" in changes or "exchange_path" in changes:
            url, exchange_path = await _validate(
                target.transport,
                changes.get("url", target.url),
                changes.get("exchange_path", target.exchange_path),
            )
            changes["url"], changes["exchange_path"] = url, exchange_path
        for key, value in changes.items():
            setattr(target, key, value)
        target.updated_at = handover.now()
        await session.commit()
        await session.refresh(target)
    await _publish(request)(
        "integration.handover.target_updated",
        target_id,
        {"name": target.name, "changed_fields": sorted(changes)},
        principal,
    )
    return _target_out(target)


@router.delete("/handover/targets/{target_id}", status_code=204)
async def delete_target(
    target_id: str, request: Request, x_dms_principal: str = Header(default="")
):
    principal = _principal(x_dms_principal)
    await _require_admin(request, principal)
    async with request.app.state.session_factory() as session:
        target = await _load_target(request, session, target_id)
        name = target.name
        await session.delete(target)
        await session.commit()
    await _publish(request)(
        "integration.handover.target_deleted", target_id, {"name": name}, principal
    )
    return Response(status_code=204)


@router.post("/handover/targets/{target_id}/secret")
async def rotate_target_secret(
    target_id: str, request: Request, x_dms_principal: str = Header(default="")
):
    """A new signing secret for an HTTP target, shown once; the old one is
    void at once (a hand-over is one request, nothing is retried by itself)."""
    principal = _principal(x_dms_principal)
    await _require_admin(request, principal)
    async with request.app.state.session_factory() as session:
        target = await _load_target(request, session, target_id)
        if target.transport != "http":
            raise HTTPException(status_code=409, detail="Nur HTTP-Ziele werden signiert")
        secret = signing.new_secret()
        target.secret_encrypted = repository.encrypt(secret, settings.integration_secrets_key)
        target.updated_at = handover.now()
        await session.commit()
    await _publish(request)("integration.handover.target_secret_rotated", target_id, {}, principal)
    return {"secret": secret}


# --- Transfers ----------------------------------------------------------------


async def _transfer_out(session, transfer: HandoverTransfer) -> TransferOut:
    documents = (
        await session.execute(
            select(HandoverTransferDocument).where(
                HandoverTransferDocument.transfer_id == transfer.id
            )
        )
    ).scalars()
    return TransferOut(
        **{k: getattr(transfer, k) for k in TransferOut.model_fields if k != "documents"},
        documents=[TransferDocument(document_id=d.document_id, title=d.title) for d in documents],
    )


@router.post("/handover/transfers", response_model=TransferOut, status_code=202)
async def request_transfer(
    payload: TransferIn, request: Request, x_dms_principal: str = Header(default="")
):
    principal = _principal(x_dms_principal)
    service = request.app.state.handover
    try:
        transfer = await service.prepare(
            principal=principal,
            target_id=payload.target_id,
            kind=payload.kind,
            object_id=payload.id,
            include_original=payload.include_original,
            include_pdf=payload.include_pdf,
            include_metadata=payload.include_metadata,
            responsibility_note=(payload.responsibility_note or "").strip() or None,
        )
    except HandoverError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    service.start(transfer.id)
    async with request.app.state.session_factory() as session:
        return await _transfer_out(session, transfer)


@router.get("/handover/transfers", response_model=TransferPage)
async def list_transfers(
    request: Request,
    document_id: str | None = None,
    case_id: str | None = None,
    mine: bool = False,
    status: str | None = Query(default=None, pattern=r"^(pending|sent|acknowledged|failed)$"),
    target_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    x_dms_principal: str = Header(default=""),
):
    """A document's or case's hand-overs (for whoever may read it), one's
    own (`mine`), or all of them (admin)."""
    principal = _principal(x_dms_principal)
    service = request.app.state.handover
    statement = select(HandoverTransfer)
    if document_id:
        if not (await service.readable(principal, "document", [document_id])).get(document_id):
            raise HTTPException(status_code=404, detail="Dokument nicht gefunden")
        statement = statement.join(
            HandoverTransferDocument, HandoverTransferDocument.transfer_id == HandoverTransfer.id
        ).where(HandoverTransferDocument.document_id == document_id)
    elif case_id:
        if not (await service.readable(principal, "case", [case_id])).get(case_id):
            raise HTTPException(status_code=404, detail="Vorgang nicht gefunden")
        statement = statement.where(
            HandoverTransfer.context_kind == "case", HandoverTransfer.context_id == case_id
        )
    elif mine:
        statement = statement.where(HandoverTransfer.requested_by == principal)
    else:
        await _require_admin(request, principal)
    if status:
        statement = statement.where(HandoverTransfer.status == status)
    if target_id:
        statement = statement.where(HandoverTransfer.target_id == target_id)
    async with request.app.state.session_factory() as session:
        total = (
            await session.execute(select(func.count()).select_from(statement.subquery()))
        ).scalar_one()
        rows = (
            await session.execute(
                statement.order_by(HandoverTransfer.created_at.desc()).limit(limit).offset(offset)
            )
        ).scalars()
        items = [await _transfer_out(session, t) for t in list(rows)]
    return TransferPage(items=items, total=total)


async def _own_or_admin(
    request: Request, session, transfer_id: str, principal: str
) -> HandoverTransfer:
    transfer = await session.get(HandoverTransfer, transfer_id)
    if transfer is None or (
        transfer.requested_by != principal and not await request.app.state.is_admin(principal)
    ):
        raise HTTPException(status_code=404, detail="Übergabe nicht gefunden")
    return transfer


@router.get("/handover/transfers/{transfer_id}", response_model=TransferOut)
async def get_transfer(
    transfer_id: str, request: Request, x_dms_principal: str = Header(default="")
):
    principal = _principal(x_dms_principal)
    async with request.app.state.session_factory() as session:
        return await _transfer_out(
            session, await _own_or_admin(request, session, transfer_id, principal)
        )


@router.post("/handover/transfers/{transfer_id}/retry", response_model=TransferOut, status_code=202)
async def retry_transfer(
    transfer_id: str, request: Request, x_dms_principal: str = Header(default="")
):
    principal = _principal(x_dms_principal)
    async with request.app.state.session_factory() as session:
        await _own_or_admin(request, session, transfer_id, principal)
    service = request.app.state.handover
    try:
        transfer = await service.retry(transfer_id, principal)
    except HandoverError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    service.start(transfer_id)
    async with request.app.state.session_factory() as session:
        return await _transfer_out(session, transfer)
