"""Abgabe confirmations 0402/0403 in both directions (P105-S15, ADR 0285
Decision 5).

- **OG Doc sends an Abgabe:** every 0401 export is recorded (`abgabe`, direction
  „out"). The recipient's 0403 (received) and 0402 (import result per object)
  arrive like the archive's answers - upload (`POST /aussonderung/inbox`) or
  the exchange folder - and are matched by `ProzessID` and, in 4.0.0, by
  `UUIDUrsprungsnachricht`. Nothing is deleted on a 0402: a handoff isn't a
  disposal.
- **OG Doc receives an Abgabe:** after `POST /xdomea/import` OG Doc builds the
  0403 and a 0402 (one result per top-level object) at once, in the incoming
  message's version (3.0.0 is answered in 3.1.0, which OG Doc builds), and
  offers them for download - into the exchange folder when that is the
  transport.

`GET /xdomea/abgaben` lists both directions with their messages
(`archival.read`)."""

from __future__ import annotations

import io
import zipfile

import dms_xdomea
from dms_xdomea import messages as xm
from fastapi import APIRouter, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from archival_service.aussonderung import service
from archival_service.models import Abgabe, AussonderungMessage

router = APIRouter(prefix="/xdomea/abgaben", tags=["xdomea"])


def _message_xml(package: bytes) -> bytes:
    if package[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(package)) as bundle:
            name = dms_xdomea.find_message(bundle.namelist(), bundle.read)
            if name is None:
                raise service.AussonderungError("Keine xdomea-Nachricht im Paket", 422)
            return bundle.read(name)
    return package


async def record_outgoing(
    rt: service.Runtime,
    session: AsyncSession,
    package: bytes,
    *,
    kind: str,
    object_id: str,
    partner: str,
    created_by: str,
) -> Abgabe:
    """Records an exported 0401 and keeps the package as its message."""
    message = dms_xdomea.read_message(_message_xml(package))
    now = service.utcnow()
    row = Abgabe(
        direction="out",
        process_id=message.header.process_id or "",
        message_uuid=message.header.message_id,
        version=message.version,
        object_kind=kind,
        object_id=object_id,
        partner=partner,
        state="sent",
        created_by=created_by,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    await session.flush()
    stamp = message.header.message_id or row.id
    await service._store(
        rt,
        session,
        None,
        code="0401",
        direction="out",
        version=message.version,
        message_uuid=message.header.message_id,
        filename=f"{stamp}_Abgabe.Abgabe.0401.zip",
        data=package,
        abgabe_id=row.id,
    )
    return row


async def receive_confirmation(
    rt: service.Runtime, session: AsyncSession, reply, xml: bytes, version: str, filename: str
) -> dict:
    """A 0403 or 0402 for an Abgabe OG Doc sent."""
    candidates = (
        (
            await session.execute(
                select(Abgabe)
                .where(
                    Abgabe.direction == "out", Abgabe.process_id == (reply.header.process_id or "")
                )
                .order_by(Abgabe.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    # The recipient answers in the Abgabe's version. Repeated exports of one
    # object share the deterministic process id, so 4.0.0 also matches the
    # origin message, and 3.1.0 (no origin) prefers the Abgabe still waiting
    # for this answer, then the newest.
    candidates = [a for a in candidates if a.version == version]
    if version == "4.0.0":
        candidates = [a for a in candidates if a.message_uuid == reply.header.origin_id]
    else:
        waiting = ("sent",) if reply.code == "0403" else ("sent", "received")
        candidates.sort(key=lambda a: a.state not in waiting)
    if not candidates:
        await service._store(
            rt,
            session,
            None,
            code=reply.code,
            direction="in",
            version=version,
            message_uuid=reply.header.message_id,
            filename=filename,
            data=xml,
            status="unmatched",
            detail="Keine passende Abgabe (Prozess-ID, Version, Bezug)",
        )
        await session.commit()
        raise service.AussonderungError(
            "Nicht zuordenbar: keine Abgabe mit dieser Prozess-ID, Version und Bezug"
        )
    row = candidates[0]
    await service._store(
        rt,
        session,
        None,
        code=reply.code,
        direction="in",
        version=version,
        message_uuid=reply.header.message_id,
        filename=filename,
        data=xml,
        abgabe_id=row.id,
    )
    if reply.code == "0403":
        if row.state == "sent":
            row.state = "received"
    else:
        row.outcomes = [{"uuid": o.uuid, "ok": o.ok, "errors": o.errors} for o in reply.outcomes]
        failed = [o for o in reply.outcomes if not o.ok] or (
            [True] if reply.overall_ok is False else []
        )
        row.state = "import_failed" if failed else "imported"
    row.updated_at = service.utcnow()
    await session.flush()
    await service._publish(
        rt, f"archival.abgabe.received_{reply.code}", {"abgabe_id": row.id, "state": row.state}
    )
    return {"abgabe_id": row.id, "code": reply.code, "state": row.state}


async def confirm_incoming(
    rt: service.Runtime, session: AsyncSession, package: bytes, *, created_by: str
) -> Abgabe:
    """Builds the 0403 and the 0402 for an Abgabe OG Doc has just imported."""
    message = dms_xdomea.read_message(_message_xml(package))
    version = message.version if message.version in xm.BUILD_VERSIONS else "3.1.0"
    config = await service.get_config(session)
    now = service.utcnow()
    row = Abgabe(
        direction="in",
        process_id=message.header.process_id or "",
        message_uuid=message.header.message_id,
        version=version,
        object_kind="package",
        object_id=None,
        partner=message.header.sender or "",
        state="confirmed",
        outcomes=[{"uuid": r.uuid, "ok": True, "errors": []} for r in message.records if r.uuid],
        created_by=created_by,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    await session.flush()

    def envelope() -> xm.Envelope:
        return xm.Envelope(
            version=version,
            process_id=row.process_id or row.id,
            sender=xm.Party(config.sender_name or "OG Doc", config.sender_short_name),
            recipient=xm.Party(row.partner or "Absender"),
            product_version=rt.product_version,
        )

    origin = message.header.message_id
    receipt_env = envelope()
    receipt = xm.empfangsbestaetigung(receipt_env, "0403", origin)
    results = [xm.ItemResult(r.uuid, True) for r in message.records if r.uuid]
    import_env = envelope()
    confirmation = xm.importbestaetigung(import_env, "0402", origin, results)
    for code, env, xml in (("0403", receipt_env, receipt), ("0402", import_env, confirmation)):
        await service._store(
            rt,
            session,
            None,
            code=code,
            direction="out",
            version=version,
            message_uuid=env.message_id,
            filename=f"{env.message_id}_{xm.CODES[code]}.xml",
            data=xml,
            abgabe_id=row.id,
        )
    await service._publish(
        rt,
        "archival.abgabe.confirmed",
        {"abgabe_id": row.id, "objects": len(results)},
        actor=created_by,
    )
    return row


async def _require_read(request: Request, principal: str) -> None:
    if not principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    client = request.app.state.permission_client
    if not await client.check(
        principal_id=principal, resource_id="root", permission="archival.read", access_type="read"
    ):
        raise HTTPException(status_code=403, detail="Fehlende Berechtigung 'archival.read'")


@router.get("")
async def list_abgaben(request: Request, x_dms_principal: str = Header(default="")) -> list[dict]:
    """Both directions, newest first, with their messages."""
    await _require_read(request, x_dms_principal)
    async with request.app.state.session_factory() as session:
        rows = (
            (await session.execute(select(Abgabe).order_by(Abgabe.created_at.desc()).limit(200)))
            .scalars()
            .all()
        )
        messages = (
            (
                await session.execute(
                    select(AussonderungMessage)
                    .where(AussonderungMessage.abgabe_id.in_([r.id for r in rows] or [""]))
                    .order_by(AussonderungMessage.created_at)
                )
            )
            .scalars()
            .all()
        )
    by_abgabe: dict[str, list] = {}
    for m in messages:
        by_abgabe.setdefault(m.abgabe_id, []).append(
            {
                "id": m.id,
                "code": m.code,
                "direction": m.direction,
                "filename": m.filename,
                "created_at": m.created_at.isoformat(),
            }
        )
    return [
        {
            "id": r.id,
            "direction": r.direction,
            "process_id": r.process_id,
            "version": r.version,
            "object_kind": r.object_kind,
            "object_id": r.object_id,
            "partner": r.partner,
            "state": r.state,
            "outcomes": r.outcomes or [],
            "created_by": r.created_by,
            "created_at": r.created_at.isoformat(),
            "updated_at": r.updated_at.isoformat(),
            "messages": by_abgabe.get(r.id, []),
        }
        for r in rows
    ]


@router.get("/messages/{message_id}")
async def download_message(
    message_id: str, request: Request, x_dms_principal: str = Header(default="")
):
    """A message of an Abgabe (the exported 0401, a confirmation)."""
    import asyncio
    from pathlib import Path

    from fastapi.responses import Response

    await _require_read(request, x_dms_principal)
    async with request.app.state.session_factory() as session:
        message = await session.get(AussonderungMessage, message_id)
    if message is None or message.abgabe_id is None:
        raise HTTPException(status_code=404, detail="Nachricht unbekannt")

    def read() -> bytes | None:
        path = Path(message.path)
        return path.read_bytes() if path.is_file() else None

    content = await asyncio.to_thread(read)
    if content is None:
        raise HTTPException(status_code=410, detail="Die Datei der Nachricht fehlt")
    media = "application/zip" if message.filename.endswith(".zip") else "application/xml"
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{message.filename}"'},
    )
