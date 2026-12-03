"""Taking FVDaten messages in (P105-S36, ADR 0287 Decision 7): over HTTP
(`POST /xdomea/fvdaten`) and from the exchange folders.

Every message is logged (`fvdaten_message`) and answered as it asks:
`0629` when it wants a receipt, `0630` when it wants an import confirmation
(always for 0611, whose values travel only there). The checks before any
item is carried out, each answered with a general code of
allgemeinerueckmeldung: valid 4.0.0 FVDaten (`0000008`), not seen before
from this client (`0000009`, by `nachrichtenUUID`), a batch whose stated
length fits (`0000010`/`0000011`). A message OG Doc doesn't carry out yet is
answered with a free text naming it.

Exchange folder of a connection, below `fvdaten_exchange_root`:
`<path>/eingang/` (messages: `*.xml`, or `*.zip` with the files),
`<path>/ausgang/` (answers, `<nachrichtenUUID>_<code>.xml`), and
`<path>/verarbeitet/` / `<path>/fehler/` where a taken message is moved.
Files named by `Ablageort` are looked up below `<path>/`."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
import uuid
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx
from dms_xdomea import fvdaten as fv
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from integration_service.fvdaten_service import (
    FileSource,
    FolderFiles,
    FvProcessor,
    UrlFiles,
    ZipFiles,
    open_zip,
)
from integration_service.models import FvConnection, FvMessage, FvObject

logger = logging.getLogger(__name__)

Publish = Callable[[str, str, dict, str | None], Awaitable[None]]
FOLDERS = ("eingang", "ausgang", "verarbeitet", "fehler")


def now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Answer:
    code: str  # 0629 | 0630
    xml: bytes


@dataclass
class IntakeResult:
    message: FvMessage
    answers: list[Answer]


class Mapping:
    """`fvdaten_object`: the Fachverfahren's ids → DMS ids."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.session_factory = session_factory

    async def get(self, principal: str, fv_object_id: str) -> str | None:
        async with self.session_factory() as session:
            row = await session.get(FvObject, (principal, fv_object_id))
            return row.dms_id if row else None

    async def put(self, principal: str, fv_object_id: str, dms_id: str, kind: str) -> None:
        async with self.session_factory() as session:
            row = await session.get(FvObject, (principal, fv_object_id))
            if row is None:
                session.add(
                    FvObject(
                        principal=principal,
                        fv_object_id=fv_object_id,
                        dms_id=dms_id,
                        kind=kind,
                        created_at=now(),
                    )
                )
            else:
                row.dms_id, row.kind = dms_id, kind
            await session.commit()


def _stub_request(raw: bytes) -> fv.FvRequest:
    """For answering a message that couldn't be read: whatever its header
    gives, a fresh process id otherwise."""
    from dms_xdomea.reader import read_header
    from dms_xdomea.schema import parse_untrusted

    header = None
    try:
        header = read_header(parse_untrusted(raw))
    except Exception:  # noqa: BLE001 - not even XML
        header = None
    return fv.FvRequest(
        code=(header.code if header else None) or "",
        message_type="",
        message_id=(header.message_id if header else None) or "",
        process_id=(header.process_id if header else None) or str(uuid.uuid4()),
        created=None,
        author=header.sender if header else None,
        reader=None,
        receipt=False,
        import_confirmation=True,
        creator_id="",
        creator_role=None,
        batch=False,
        batch_length=None,
        session_id=None,
    )


class FvIntake:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        processor: FvProcessor,
        publish: Publish,
        settings,
    ) -> None:
        self.session_factory = session_factory
        self.processor = processor
        self.publish = publish
        self.settings = settings
        self.mapping = Mapping(session_factory)
        self.http = httpx.AsyncClient(follow_redirects=False)
        self.sender = fv.FvParty(settings.fvdaten_sender_name)

    async def close(self) -> None:
        await self.http.aclose()

    def urls(self) -> UrlFiles:
        return UrlFiles(
            self.http,
            self.settings.integration_allowed_networks,
            self.settings.fvdaten_max_file_bytes,
        )

    # --- One message --------------------------------------------------------------

    async def take(
        self,
        raw: bytes,
        *,
        principal: str,
        transport: str,
        files: FileSource,
        connection_id: str | None = None,
        file_name: str | None = None,
    ) -> IntakeResult:
        row = FvMessage(
            connection_id=connection_id,
            principal=principal,
            transport=transport,
            file_name=file_name,
            code=fv.code_of(raw),
            status="failed",
            received_at=now(),
            answers=[],
        )
        request: fv.FvRequest | None = None
        results: list[fv.FvResult] = []
        general, general_text = fv.OK, None
        try:
            request = fv.read_request(raw)
            row.message_uuid = request.message_id or None
            row.process_id = request.process_id or None
            row.code = request.code
        except fv.FvError as exc:
            general, row.error = exc.code, str(exc)
            row.status = "rejected"
        if request is not None and await self._seen(principal, request.message_id):
            general, row.status = fv.DUPLICATE, "rejected"
            row.message_uuid = None  # the first one keeps the unique id
            row.error = fv.GENERAL_TEXTS[fv.DUPLICATE]
        elif request is not None and request.code not in fv.SUPPORTED:
            if request.code in ("0629", "0630"):
                row.status = "processed"  # an answer to OG Doc: noted, not answered
            else:
                general_text = (
                    f"Die Nachricht {request.code} ({fv.MESSAGES.get(request.code, '?')}) "
                    "wird von OG Doc nicht ausgeführt."
                )
                row.status, row.error = "rejected", general_text
        elif request is not None and (problem := fv.batch_problem(request)):
            general, row.status, row.error = problem, "rejected", fv.GENERAL_TEXTS[problem]
        elif request is not None:
            results = await self.processor.carry_out(request, principal, files, self.mapping)
            ok = sum(1 for r in results if r.ok)
            row.items_total, row.items_ok = len(results), ok
            row.status = "processed" if ok == len(results) else ("partial" if ok else "failed")
        row.general_code = general if general_text is None else None
        row.results = [
            {
                "nummer": r.nummer,
                "ok": r.ok,
                "dms_id": r.dms_id,
                "codes": r.codes,
                "message": r.message,
                "parameters": [{"name": p.name, "wert": p.wert} for p in r.parameters],
            }
            for r in results
        ]
        answers = self._answers(raw, request, results, general, general_text)
        row.answers = [a.code for a in answers]
        row.finished_at = now()
        await self._store(row)
        await self.publish(
            "integration.fvdaten.message_processed",
            row.id,
            {
                "code": row.code,
                "transport": transport,
                "status": row.status,
                "general_code": row.general_code,
                "items_total": row.items_total,
                "items_ok": row.items_ok,
                "dms_ids": [r.dms_id for r in results if r.ok and r.dms_id],
            },
            principal,
        )
        return IntakeResult(row, answers)

    async def _seen(self, principal: str, message_id: str) -> bool:
        if not message_id:
            return False
        async with self.session_factory() as session:
            found = await session.execute(
                select(FvMessage.id).where(
                    FvMessage.principal == principal, FvMessage.message_uuid == message_id
                )
            )
            return found.first() is not None

    async def _store(self, row: FvMessage) -> None:
        async with self.session_factory() as session:
            session.add(row)
            try:
                await session.commit()
            except IntegrityError:
                # Two copies of one message at the same time: the second is
                # a duplicate after all.
                await session.rollback()
                row.message_uuid = None
                row.status, row.general_code = "rejected", fv.DUPLICATE
                session.add(row)
                await session.commit()
            await session.refresh(row)

    def _answers(self, raw, request, results, general, general_text) -> list[Answer]:
        if request is not None and request.code in ("0629", "0630"):
            return []
        target = request or _stub_request(raw)
        answers = []
        if request is not None and request.receipt:
            answers.append(Answer("0629", fv.build_receipt(target, sender=self.sender)))
        if request is None or request.import_confirmation or request.code == "0611":
            answers.append(
                Answer(
                    "0630",
                    fv.build_import_confirmation(
                        target,
                        results,
                        sender=self.sender,
                        general=general,
                        general_text=general_text,
                    ),
                )
            )
        return answers

    # --- HTTP -----------------------------------------------------------------------

    async def take_http(self, body: bytes, content_type: str, principal: str) -> IntakeResult:
        """An XML message, or a ZIP with the message and its files."""
        archive: zipfile.ZipFile | None = None
        raw = body
        if "zip" in content_type or body[:2] == b"PK":
            try:
                raw, archive = open_zip(body)
            except fv.FvError:
                # Answered like any unreadable message (0000008).
                raw = b"<ungueltig/>"
        files: FileSource = (
            ZipFiles(archive, self.settings.fvdaten_max_file_bytes, self.urls())
            if archive
            else self.urls()
        )
        return await self.take(raw, principal=principal, transport="http", files=files)

    # --- Exchange folders ------------------------------------------------------------

    def connection_dir(self, connection: FvConnection) -> Path:
        return Path(self.settings.fvdaten_exchange_root) / connection.exchange_path

    def ensure_dirs(self, connection: FvConnection) -> None:
        for name in FOLDERS:
            (self.connection_dir(connection) / name).mkdir(parents=True, exist_ok=True)

    async def poll_connection(self, connection: FvConnection) -> int:
        """Takes every settled message in `eingang/`; returns how many."""
        base = self.connection_dir(connection)
        await asyncio.to_thread(self.ensure_dirs, connection)
        inbox = base / "eingang"
        taken = 0
        settle = self.settings.fvdaten_settle_seconds
        for path in sorted(inbox.iterdir()):
            if path.name.startswith(".") or not path.is_file():
                continue
            if path.suffix.lower() not in (".xml", ".zip"):
                continue
            if time.time() - path.stat().st_mtime < settle:
                continue
            if path.stat().st_size > self.settings.fvdaten_max_message_bytes:
                await self._move(path, base / "fehler")
                continue
            data = await asyncio.to_thread(path.read_bytes)
            archive = None
            raw = data
            if path.suffix.lower() == ".zip":
                try:
                    raw, archive = open_zip(data)
                except fv.FvError:
                    raw = b"<ungueltig/>"
            files: FileSource = (
                ZipFiles(archive, self.settings.fvdaten_max_file_bytes, self.urls())
                if archive
                else FolderFiles(base, self.settings.fvdaten_max_file_bytes, self.urls())
            )
            result = await self.take(
                raw,
                principal=connection.principal,
                transport="folder",
                files=files,
                connection_id=connection.id,
                file_name=path.name,
            )
            for answer in result.answers:
                name = f"{result.message.message_uuid or result.message.id}_{answer.code}.xml"
                await asyncio.to_thread(_write_atomic, base / "ausgang" / name, answer.xml)
            done = "verarbeitet" if result.message.status in ("processed", "partial") else "fehler"
            await self._move(path, base / done)
            taken += 1
        return taken

    async def _move(self, path: Path, folder: Path) -> None:
        def move():
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / path.name
            if target.exists():
                target = folder / f"{path.stem}-{int(time.time())}{path.suffix}"
            shutil.move(str(path), str(target))

        await asyncio.to_thread(move)

    async def poll_all(self) -> int:
        async with self.session_factory() as session:
            connections = list(
                (
                    await session.execute(select(FvConnection).where(FvConnection.active.is_(True)))
                ).scalars()
            )
            session.expunge_all()
        total = 0
        for connection in connections:
            try:
                total += await self.poll_connection(connection)
            except OSError:
                logger.warning(
                    "fvdaten_poll_failed", extra={"connection": connection.id}, exc_info=True
                )
            async with self.session_factory() as session:
                stored = await session.get(FvConnection, connection.id)
                if stored is not None:
                    stored.last_polled_at = now()
                    await session.commit()
        return total


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.part")
    temporary.write_bytes(data)
    os.replace(temporary, path)
