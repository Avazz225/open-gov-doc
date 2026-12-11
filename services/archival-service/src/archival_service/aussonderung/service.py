"""The Aussonderung to the competent archive (P105-S14, ADR 0285).

A run offers due objects - Akten (folders past their retention, with their
subfolders and documents), single due documents and circulation folders
(cases) at their destruction date - and follows the archive's answers:

    full:       0501 offer ─▶ 0504 receipt ─▶ 0502 evaluation (OG Doc: 0505)
                ─▶ V items deleted, A items in 0503 ─▶ 0507 ─▶ 0506 import
                ─▶ imported items deleted ─▶ closed
    simplified: 0503 with everything due ─▶ 0507 ─▶ 0506 ─▶ deleted ─▶ closed

Nothing is deleted before the archive has answered: V after 0502, A only
after a successful 0506. B or a missing evaluation, and a failed import,
keep the object on hold and are shown. While a run has an object, a system
hold (folder-/document-service legal holds set by `archival-service`) keeps
every deletion path away; cases are this service's own to destroy, so it
simply doesn't while they are in a run.

Messages go out as files (download, and the watched exchange folder when
configured) and come in as uploads or files in the exchange folder. An
answer is matched by its `ProzessID` (= the run's id) and, in 4.0.0, by
`UUIDUrsprungsnachricht`; objects by their deterministic xdomea UUIDs."""

from __future__ import annotations

import asyncio
import io
import logging
import os
import zipfile
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import dms_xdomea
import httpx
from dms_xdomea import messages as xm
from dms_xdomea.contacts import to_kontakt
from dms_xdomea.paper import apply_media
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from archival_service.models import (
    Aussonderung,
    AussonderungConfig,
    AussonderungItem,
    AussonderungMessage,
)

logger = logging.getLogger(__name__)

OPEN_RUN_STATES = (
    "created",
    "offered",
    "offer_received",
    "evaluated",
    "transferred",
    "transfer_received",
    "imported",
)
# Items still in a run's hands (held).
HELD_ITEM_STATES = (
    "offered",
    "to_transfer",
    "to_destroy",
    "undecided",
    "transferred",
    "imported",
    "import_failed",
)
# Items that keep a run open without needing an admin.
WORKING_ITEM_STATES = ("offered", "to_transfer", "to_destroy", "transferred", "imported")
# Which of the run's messages a 4.0.0 answer must name.
EXPECTED_ORIGIN = {
    "0504": "offer_message_id",
    "0502": "offer_message_id",
    "0507": "transfer_message_id",
    "0506": "transfer_message_id",
}
SYSTEM_ACTOR = "system:aussonderung"


class AussonderungError(Exception):
    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass
class Runtime:
    session_factory: object
    folder_client: object
    document_client: object
    case_client: object
    object_type_client: object
    publish: object
    work_dir: Path
    exchange_dir: Path | None
    product_version: str | None = None
    # P108-S5b: contacts for the 0503 (None: none travel).
    contact_client: object | None = None
    # P108-S6b: the value list naming paper items' locations.
    paper_location_value_list: str = "Standorte"


def runtime_from_state(state) -> Runtime:
    exchange = getattr(state, "xdomea_exchange_dir", None)
    return Runtime(
        session_factory=state.session_factory,
        folder_client=state.folder_client,
        document_client=state.document_client,
        case_client=state.case_client,
        object_type_client=state.object_type_client,
        publish=getattr(state, "publish_aussonderung", None),
        work_dir=Path(state.aussonderung_work_dir),
        exchange_dir=Path(exchange) if exchange else None,
        product_version=getattr(state, "product_version", None),
        contact_client=getattr(state, "contact_client", None),
        paper_location_value_list=getattr(state, "paper_location_value_list", "Standorte"),
    )


def utcnow() -> datetime:
    return datetime.now(UTC)


async def get_config(session: AsyncSession) -> AussonderungConfig:
    config = await session.get(AussonderungConfig, 1)
    if config is None:
        config = AussonderungConfig(id=1, enabled=False)
        session.add(config)
        await session.flush()
    return config


async def _publish(rt: Runtime, event_type: str, payload: dict, actor: str = SYSTEM_ACTOR):
    if rt.publish is not None:
        try:
            await rt.publish(event_type, payload, actor=actor)
        except Exception:  # noqa: BLE001 - an event must not break the run
            logger.warning("Ereignis %s nicht veröffentlicht", event_type, exc_info=True)


# --- What is due --------------------------------------------------------------


async def _held_objects(session: AsyncSession) -> set[tuple[str, str]]:
    rows = await session.execute(
        select(AussonderungItem.kind, AussonderungItem.object_id)
        .join(Aussonderung, Aussonderung.id == AussonderungItem.run_id)
        .where(
            Aussonderung.state.in_(OPEN_RUN_STATES),
            AussonderungItem.state.in_(HELD_ITEM_STATES),
        )
    )
    return {(kind, object_id) for kind, object_id in rows.all()}


def _tree_ids(tree: dict) -> list[str]:
    ids = [tree["id"]]
    for child in tree.get("children") or []:
        ids += _tree_ids(child)
    return ids


async def due_candidates(rt: Runtime, session: AsyncSession) -> list[dict]:
    """Everything due that no open run holds yet: topmost due folders, due
    documents outside them, and circulation folders at their destruction
    date."""
    held = await _held_objects(session)
    result: list[dict] = []
    covered: set[str] = set()
    for folder in await rt.folder_client.aussonderung("GET", "due"):
        tree = await rt.folder_client.aussonderung("GET", f"tree/{folder['id']}")
        covered.update(_tree_ids(tree))
        if ("folder", folder["id"]) in held:
            continue
        result.append(
            {
                "kind": "folder",
                "object_id": folder["id"],
                "title": folder["name"],
                "kennzeichen": (folder.get("attributes") or {}).get("Kennzeichen"),
                "due_since": folder.get("retention_until"),
            }
        )
    for document in await rt.document_client.aussonderung("GET", "due"):
        if document.get("folder_id") in covered or ("document", document["id"]) in held:
            continue
        result.append(
            {
                "kind": "document",
                "object_id": document["id"],
                "title": document["title"],
                "kennzeichen": (document.get("attributes") or {}).get("Kennzeichen"),
                "due_since": document.get("retention_until"),
            }
        )
    for case in await rt.case_client.list_due_for_destruction():
        if ("case", case["id"]) in held:
            continue
        result.append(
            {
                "kind": "case",
                "object_id": case["id"],
                "title": case.get("name") or case["id"],
                "kennzeichen": case.get("vorgangsnummer"),
                "due_since": case.get("retention_until"),
            }
        )
    return result


# --- Records for the messages ---------------------------------------------------


def _date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return None


class _Builder:
    """Turns OG Doc objects into `Sgo` records and remembers which files a
    transfer must carry."""

    def __init__(self, rt: Runtime, version: str, *, with_files: bool) -> None:
        self.rt = rt
        self.version = version
        self.with_files = with_files
        self.files: dict[str, tuple[str, int]] = {}  # package name → (document, version)
        self._types: dict[int, dict] = {}
        # P108-S5b: (target kind, OG Doc id) → its record, for the contacts.
        self.targets: list[tuple[str, str, xm.Sgo]] = []
        # P108-S6b: document record uuid → location key of a paper item.
        self.locations: dict[str, str] = {}

    async def attach_contacts(self) -> None:
        """The linked contacts of every record built (xdomea 4.0.0 `Kontakt`
        and `WeitererKontakt`). A contact-service that can't answer fails the
        step, which is retried: the archive must not get a record without
        its Beteiligte."""
        if self.rt.contact_client is None or self.version != "4.0.0":
            return
        for kind in ("folder", "document", "case"):
            ids = [object_id for k, object_id, _ in self.targets if k == kind]
            linked = await self.rt.contact_client.linked(kind, ids)
            for k, object_id, record in self.targets:
                if k == kind and linked.get(object_id):
                    record.kontakte = [to_kontakt(link) for link in linked[object_id]]

    async def _type(self, type_id: int | None) -> dict:
        if type_id is None:
            return {}
        if type_id not in self._types:
            try:
                self._types[type_id] = await self.rt.object_type_client.get_object_type(type_id)
            except httpx.HTTPError:
                self._types[type_id] = {}
        return self._types[type_id]

    async def document(self, doc: dict, *, only_version: int | None = None) -> xm.Sgo:
        object_type = await self._type(doc.get("object_type_id"))
        versions = []
        if self.with_files:
            for v in doc.get("versions") or []:
                if only_version is not None and v["version_number"] != only_version:
                    continue
                name = xm.package_filename(doc["id"], v["version_number"], v.get("content_type"))
                self.files[name] = (doc["id"], v["version_number"])
                versions.append(
                    xm.FileVersion(
                        nummer=str(v["version_number"]),
                        dateiname=name,
                        original_name=v.get("filename"),
                        content_type=v.get("content_type"),
                        created_by=v.get("created_by"),
                        created_at=(v.get("created_at") or "")[:19] or None,
                    )
                )
        record = xm.Sgo(
            kind="Dokument",
            uuid=xm.deterministic_uuid("document", doc["id"]),
            betreff=doc.get("title"),
            kennzeichen=(doc.get("attributes") or {}).get("Kennzeichen"),
            typ=object_type.get("name"),
            versions=versions,
            medium=doc.get("medium") or "electronic",
        )
        if doc.get("location_key"):
            self.locations[record.uuid] = doc["location_key"]
        self.targets.append(("document", doc["id"], record))
        return record

    async def _aktenplan(self, record: xm.Sgo, tree: dict) -> None:
        """A file at an Aktenplan unit (P109-S6, ADR 0293 Decision 5): the offer
        names the unit and its Aussonderungsart, read from the unit currently
        released (the file's own copy when the plan no longer holds it). A and
        V go out as the evaluation proposal; B means the archive evaluates, so
        no proposal."""
        unit_id = tree.get("aktenplan_unit_id")
        if not unit_id:
            return
        unit = await _released_unit(self.rt, unit_id)
        art = (unit or {}).get("aussonderungsart") or tree.get("aussonderungsart")
        if unit:
            record.aktenplaneinheit = (unit["kennzeichen"], unit["title"])
            if unit.get("retention_years") is not None:
                record.aufbewahrung_jahre = unit["retention_years"]
        if art:
            record.aussonderungsart = art
            record.bewertungsvorschlag = art if art in ("A", "V") else None

    async def attach_media(self, records: list[xm.Sgo]) -> None:
        """xdomea `Medium` on every container from its documents, and the
        Akte's `Standort` from its paper items' locations, by label
        (P108-S6b). An unreachable object-type-service leaves the keys."""
        labels: dict[str, str] = {}
        if self.locations:
            try:
                labels = await self.rt.object_type_client.value_list_labels(
                    self.rt.paper_location_value_list
                )
            except httpx.HTTPError:
                labels = {}
        named = {uuid: labels.get(key, key) for uuid, key in self.locations.items()}
        for record in records:
            apply_media(record, named)

    async def folder(self, tree: dict, docs_by_folder: dict[str, list], depth: int = 0) -> xm.Sgo:
        object_type = await self._type(tree.get("object_type_id"))
        kind = "Akte" if depth == 0 else ("Vorgang" if depth == 1 else "Teilvorgang")
        children = [await self.document(d) for d in docs_by_folder.get(tree["id"], [])]
        for child in tree.get("children") or []:
            children.append(await self.folder(child, docs_by_folder, depth + 1))
        record = xm.Sgo(
            kind=kind,
            uuid=xm.deterministic_uuid("folder", tree["id"]),
            betreff=tree.get("name"),
            # P109-S6: the generated Aktenzeichen before an attribute.
            kennzeichen=tree.get("kennzeichen")
            or (tree.get("attributes") or {}).get("Kennzeichen"),
            typ=object_type.get("name"),
            beginn=_date(tree.get("created_at")),
            children=children,
        )
        if depth == 0:
            record.aufbewahrungsende = _date(tree.get("retention_until"))
            record.bewertungsvorschlag = object_type.get("aussonderung_proposal")
            await self._aktenplan(record, tree)
        self.targets.append(("folder", tree["id"], record))
        return record


async def _released_unit(rt: Runtime, unit_id: str) -> dict | None:
    try:
        return await rt.object_type_client.released_aktenplan_unit(unit_id)
    except (httpx.HTTPError, AttributeError):
        return None


async def _item_tree(rt: Runtime, builder: _Builder, item: AussonderungItem) -> xm.Sgo:
    """The record of one item, and (on first build) what it holds."""
    if item.kind == "folder":
        tree = await rt.folder_client.aussonderung("GET", f"tree/{item.object_id}")
        folder_ids = _tree_ids(tree)
        docs = await rt.document_client.aussonderung(
            "GET", "documents", params=[("folder_id", f) for f in folder_ids]
        )
        by_folder: dict[str, list] = {}
        for doc in docs:
            by_folder.setdefault(doc["folder_id"], []).append(doc)
        if item.folder_ids is None:
            item.folder_ids = folder_ids
            item.document_ids = [d["id"] for d in docs]
        return await builder.folder(tree, by_folder)
    if item.kind == "document":
        docs = await rt.document_client.aussonderung(
            "GET", "documents", params=[("document_id", item.object_id)]
        )
        if not docs:
            raise AussonderungError(f"Dokument {item.object_id!r} gibt es nicht mehr")
        doc = docs[0]
        if item.document_ids is None:
            item.folder_ids, item.document_ids = [], [doc["id"]]
        record = await builder.document(doc)
        if builder.version == "4.0.0":
            # 4.0.0 has no top-level Dokument: its folder, as context.
            folder_name = None
            if doc.get("folder_id"):
                try:
                    folder = await rt.folder_client.aussonderung("GET", f"tree/{doc['folder_id']}")
                    folder_name = folder.get("name")
                except httpx.HTTPError:
                    folder_name = None
            return xm.context_vorgang(
                xm.deterministic_uuid("context", doc.get("folder_id") or doc["id"]),
                folder_name or "Ablage",
                [record],
            )
        return record
    # A circulation folder: its referenced documents in their closing version.
    case = await rt.case_client.get_case(item.object_id)
    refs = [
        r
        for r in await rt.case_client.list_document_references(item.object_id)
        if not r.get("removed_at")
    ]
    if item.document_ids is None:
        item.folder_ids, item.document_ids = [], []
    docs = (
        await rt.document_client.aussonderung(
            "GET", "documents", params=[("document_id", r["document_id"]) for r in refs]
        )
        if refs
        else []
    )
    by_id = {d["id"]: d for d in docs}
    children = []
    for ref in refs:
        doc = by_id.get(ref["document_id"])
        if doc is not None:
            children.append(
                await builder.document(doc, only_version=ref.get("snapshot_version_number"))
            )
    record = xm.Sgo(
        kind="Vorgang",
        uuid=xm.deterministic_uuid("case", item.object_id),
        betreff=case.get("name"),
        kennzeichen=case.get("vorgangsnummer"),
        beginn=_date(case.get("created_at")),
        aufbewahrungsende=_date(case.get("retention_until")),
        children=children,
    )
    builder.targets.append(("case", item.object_id, record))
    return record


# --- Messages -----------------------------------------------------------------


def _envelope(run: Aussonderung, config: AussonderungConfig, rt: Runtime) -> xm.Envelope:
    return xm.Envelope(
        version=run.version,
        process_id=run.id,
        sender=xm.Party(config.sender_name or "OG Doc", config.sender_short_name),
        recipient=xm.Party(config.archive_name or "Archiv", config.archive_short_name),
        product_version=rt.product_version,
    )


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


async def _store(
    rt: Runtime,
    session: AsyncSession,
    run_id: str | None,
    *,
    code: str,
    direction: str,
    version: str,
    message_uuid: str | None,
    filename: str,
    data: bytes,
    status: str = "ok",
    detail: str | None = None,
    abgabe_id: str | None = None,
) -> AussonderungMessage:
    folder = run_id or "_nicht_zuordenbar"
    path = rt.work_dir / folder / filename
    await asyncio.to_thread(_write_atomic, path, data)
    row = AussonderungMessage(
        run_id=run_id,
        code=code,
        direction=direction,
        version=version,
        message_uuid=message_uuid,
        filename=filename,
        path=str(path),
        status=status,
        detail=detail,
        created_at=utcnow(),
        abgabe_id=abgabe_id,
    )
    session.add(row)
    await session.flush()
    # Into the exchange folder only when the configuration says so.
    if direction == "out" and rt.exchange_dir is not None:
        if (await get_config(session)).transport == "exchange":
            await asyncio.to_thread(_write_atomic, rt.exchange_dir / "ausgang" / filename, data)
    return row


async def _send(
    rt: Runtime,
    session: AsyncSession,
    run: Aussonderung,
    code: str,
    envelope: xm.Envelope,
    xml: bytes,
    files: dict[str, bytes] | None = None,
) -> AussonderungMessage:
    """Stores an outgoing message: the XML, or a ZIP of the XML and its files
    (`<uuid>_<message>.xml` beside the files, as the specification names
    them)."""
    name = f"{envelope.message_id}_{xm.CODES[code]}"
    if files:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr(f"{name}.xml", xml)
            for file_name, content in files.items():
                bundle.writestr(file_name, content)
        return await _store(
            rt,
            session,
            run.id,
            code=code,
            direction="out",
            version=run.version,
            message_uuid=envelope.message_id,
            filename=f"{name}.zip",
            data=buffer.getvalue(),
        )
    return await _store(
        rt,
        session,
        run.id,
        code=code,
        direction="out",
        version=run.version,
        message_uuid=envelope.message_id,
        filename=f"{name}.xml",
        data=xml,
    )


async def _hold(rt: Runtime, run_id: str, items: list[AussonderungItem], *, release: bool) -> None:
    folder_ids = sorted({f for i in items for f in (i.folder_ids or [])})
    document_ids = sorted({d for i in items for d in (i.document_ids or [])})
    action = "release" if release else "hold"
    if folder_ids:
        await rt.folder_client.aussonderung(
            "POST", action, json={"folder_ids": folder_ids, "run_id": run_id}
        )
    if document_ids:
        await rt.document_client.aussonderung(
            "POST", action, json={"document_ids": document_ids, "run_id": run_id}
        )


async def _transfer(
    rt: Runtime,
    session: AsyncSession,
    run: Aussonderung,
    config: AussonderungConfig,
    items: list[AussonderungItem],
) -> None:
    """Builds and sends the 0503 for these items, with every file."""
    builder = _Builder(rt, run.version, with_files=True)
    records = [await _item_tree(rt, builder, item) for item in items]
    await builder.attach_contacts()
    await builder.attach_media(records)
    files: dict[str, bytes] = {}
    for name, (document_id, version_number) in builder.files.items():
        files[name] = await rt.document_client.download_version_content(document_id, version_number)
    envelope = _envelope(run, config, rt)
    xml = xm.aussonderung(envelope, records)
    await _send(rt, session, run, "0503", envelope, xml, files)
    run.transfer_message_id = envelope.message_id
    run.state = "transferred"
    for item in items:
        item.state = "transferred"


async def create_run(
    rt: Runtime, session: AsyncSession, *, selection: list[tuple[str, str]] | None, created_by: str
) -> Aussonderung:
    """Offers the selected due objects (all of them without a selection) in
    one run: holds them, then builds the 0501 (full procedure) or the 0503
    (simplified)."""
    config = await get_config(session)
    if not config.enabled:
        raise AussonderungError("Kein Archiv eingerichtet: die Aussonderung ist aus")
    candidates = await due_candidates(rt, session)
    if selection is not None:
        wanted = set(selection)
        candidates = [c for c in candidates if (c["kind"], c["object_id"]) in wanted]
    if not candidates:
        raise AussonderungError("Nichts fällig, oder alles schon in einem Lauf")
    now = utcnow()
    run = Aussonderung(
        state="created",
        procedure=config.procedure,
        version=config.version,
        archive_name=config.archive_name,
        created_by=created_by,
        created_at=now,
        updated_at=now,
    )
    session.add(run)
    await session.flush()
    items = []
    for candidate in candidates:
        item = AussonderungItem(
            run_id=run.id,
            kind=candidate["kind"],
            object_id=candidate["object_id"],
            xdomea_uuid=xm.deterministic_uuid(candidate["kind"], candidate["object_id"]),
            title=(candidate.get("title") or "")[:512],
            kennzeichen=candidate.get("kennzeichen"),
            state="offered",
        )
        session.add(item)
        items.append(item)
    await session.flush()

    builder = _Builder(rt, run.version, with_files=False)
    records = [await _item_tree(rt, builder, item) for item in items]
    # The archive evaluates from the offer: it says what lies on paper.
    await builder.attach_media(records)
    await _hold(rt, run.id, items, release=False)
    try:
        if run.procedure == "simplified":
            for item in items:
                item.evaluation = "A"
            await _transfer(rt, session, run, config, items)
        else:
            envelope = _envelope(run, config, rt)
            xml = xm.anbieteverzeichnis(envelope, records)
            await _send(rt, session, run, "0501", envelope, xml)
            run.offer_message_id = envelope.message_id
            run.state = "offered"
    except Exception:
        await _hold(rt, run.id, items, release=True)
        raise
    run.updated_at = utcnow()
    await session.flush()
    await _publish(
        rt,
        "archival.aussonderung.offered"
        if run.procedure == "full"
        else "archival.aussonderung.transferred",
        {"run_id": run.id, "procedure": run.procedure, "version": run.version, "items": len(items)},
        actor=created_by,
    )
    return run


# --- Answers ------------------------------------------------------------------


def _unpack(data: bytes, filename: str) -> bytes:
    """The message XML of an upload: the XML itself, or the message in a ZIP."""
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as bundle:
                names = bundle.namelist()
                name = dms_xdomea.find_message(names, bundle.read)
                if name is None:
                    raise AussonderungError("Keine xdomea-Nachricht im ZIP", 422)
                return bundle.read(name)
        except zipfile.BadZipFile as exc:
            raise AussonderungError(f"{filename}: kein lesbares ZIP", 422) from exc
    return data


async def receive(rt: Runtime, session: AsyncSession, data: bytes, filename: str) -> dict:
    """An answer of the archive: validated, matched to its run, applied."""
    xml = _unpack(data, filename)
    try:
        version = dms_xdomea.validate(xml)
        reply = dms_xdomea.read_reply(xml)
    except (dms_xdomea.ValidationError, dms_xdomea.UnsupportedMessageError) as exc:
        raise AussonderungError(f"Ungültige Nachricht: {str(exc)[:400]}", 422) from exc
    code = reply.code
    store_name = (
        f"{reply.header.message_id or utcnow().strftime('%Y%m%d%H%M%S%f')}_{reply.message_type}.xml"
    )
    if code in ("0402", "0403"):
        # P105-S15: the recipient's confirmation of an Abgabe OG Doc sent.
        from archival_service.aussonderung import abgabe

        return await abgabe.receive_confirmation(rt, session, reply, xml, version, store_name)
    if code not in EXPECTED_ORIGIN:
        raise AussonderungError(f"{reply.message_type} gehört nicht zur Aussonderung", 422)
    run = await session.get(Aussonderung, reply.header.process_id or "")
    problem = None
    if run is None:
        problem = "Kein Aussonderungslauf mit dieser Prozess-ID"
    elif run.state not in OPEN_RUN_STATES:
        problem = f"Der Lauf ist {run.state}"
    elif version == "4.0.0" and reply.header.origin_id != getattr(run, EXPECTED_ORIGIN[code]):
        problem = "Die Antwort bezieht sich auf eine andere Nachricht dieses Laufs"
    if problem:
        await _store(
            rt,
            session,
            None,
            code=code,
            direction="in",
            version=version,
            message_uuid=reply.header.message_id,
            filename=store_name,
            data=xml,
            status="unmatched",
            detail=problem,
        )
        await session.commit()
        raise AussonderungError(f"Nicht zuordenbar: {problem}")
    await _store(
        rt,
        session,
        run.id,
        code=code,
        direction="in",
        version=version,
        message_uuid=reply.header.message_id,
        filename=store_name,
        data=xml,
    )
    items = (
        (await session.execute(select(AussonderungItem).where(AussonderungItem.run_id == run.id)))
        .scalars()
        .all()
    )
    by_uuid = {i.xdomea_uuid: i for i in items}
    result: dict = {"run_id": run.id, "code": code}

    if code == "0504":
        if run.state == "offered":
            run.state = "offer_received"
    elif code == "0502":
        if run.state not in ("offered", "offer_received"):
            raise AussonderungError(f"Bewertung passt nicht zum Stand {run.state}")
        counts = {"A": 0, "V": 0, "offen": 0}
        for item in items:
            if item.state != "offered":
                continue
            value = reply.evaluations.get(item.xdomea_uuid)
            item.evaluation = value
            if value == "A":
                item.state = "to_transfer"
                counts["A"] += 1
            elif value == "V":
                item.state = "to_destroy"
                counts["V"] += 1
            else:
                item.state = "undecided"
                counts["offen"] += 1
        run.evaluation_message_id = reply.header.message_id
        run.state = "evaluated"
        config = await get_config(session)
        envelope = _envelope(run, config, rt)
        receipt = xm.empfangsbestaetigung(envelope, "0505", reply.header.message_id)
        await _send(rt, session, run, "0505", envelope, receipt)
        result["evaluations"] = counts
    elif code == "0507":
        if run.state == "transferred":
            run.state = "transfer_received"
    elif code == "0506":
        if run.state not in ("transferred", "transfer_received"):
            raise AussonderungError(f"Importbestätigung passt nicht zum Stand {run.state}")
        ok = failed = 0
        for outcome in reply.outcomes:
            item = by_uuid.get(outcome.uuid)
            if item is None or item.state != "transferred":
                continue
            if outcome.ok:
                item.state = "imported"
                item.archivkennung = outcome.archivkennung
                ok += 1
            else:
                item.state = "import_failed"
                item.error = "; ".join(outcome.errors) or "Vom Archiv nicht übernommen"
                failed += 1
        run.import_message_id = reply.header.message_id
        run.state = "imported"
        result["imported"], result["failed"] = ok, failed
    run.updated_at = utcnow()
    await session.flush()
    await _publish(rt, f"archival.aussonderung.received_{code}", result)
    return result


# --- Deleting after the archive's answer ----------------------------------------


async def _delete_item(rt: Runtime, item: AussonderungItem, *, trigger: str, reason: str) -> None:
    if item.kind == "case":
        # case-service destroys and writes its deletion register; 404 = gone
        # already, 409 = refused (e.g. a referenced document in quarantine).
        response = await rt.case_client.destroy_case(item.object_id)
        if response.status_code in (200, 404):
            return
        if response.status_code == 409:
            raise AussonderungError(f"Vernichtung abgelehnt: {response.text[:300]}")
        response.raise_for_status()
        return
    # Release the run's holds first: they would refuse the deletion.
    await _hold(rt, item.run_id, [item], release=True)
    if item.document_ids:
        await rt.document_client.aussonderung(
            "POST",
            "delete",
            json={"document_ids": item.document_ids, "trigger": trigger, "reason": reason},
        )
    if item.kind == "folder":
        await rt.folder_client.aussonderung(
            "POST",
            "delete",
            json={"folder_ids": [item.object_id], "trigger": trigger, "reason": reason},
        )


async def _delete(
    rt: Runtime,
    session: AsyncSession,
    run: Aussonderung,
    item: AussonderungItem,
    *,
    trigger: str,
    reason: str,
) -> None:
    try:
        await _delete_item(rt, item, trigger=trigger, reason=reason)
    except (httpx.HTTPError, AussonderungError) as exc:
        detail = exc.message if isinstance(exc, AussonderungError) else str(exc)
        if isinstance(exc, httpx.HTTPStatusError):
            detail = f"{exc.response.status_code}: {exc.response.text[:300]}"
        item.error = f"Löschen fehlgeschlagen: {detail}"[:2000]
        # The hold must stay while the object isn't gone.
        if item.kind != "case":
            try:
                await _hold(rt, run.id, [item], release=False)
            except httpx.HTTPError:
                logger.warning("Sperre für %s nicht wieder gesetzt", item.object_id)
        return
    item.state = "deleted"
    item.error = None
    item.deleted_at = utcnow()
    await _publish(
        rt,
        "archival.aussonderung.item_deleted",
        {"run_id": run.id, "kind": item.kind, "object_id": item.object_id, "trigger": trigger},
    )


async def advance(rt: Runtime, session: AsyncSession, run: Aussonderung) -> None:
    """One step of a run, as far as the archive's answers allow."""
    config = await get_config(session)
    items = (
        (await session.execute(select(AussonderungItem).where(AussonderungItem.run_id == run.id)))
        .scalars()
        .all()
    )
    if run.state == "evaluated":
        for item in items:
            if item.state == "to_destroy":
                await _delete(
                    rt,
                    session,
                    run,
                    item,
                    trigger="aussonderung_destroyed",
                    reason=(
                        f"Vom Archiv {run.archive_name} als nicht archivwürdig bewertet "
                        f"(Bewertungsverzeichnis {run.evaluation_message_id or run.id})"
                    )[:1024],
                )
        keep = [i for i in items if i.state == "to_transfer"]
        if keep and run.transfer_message_id is None:
            await _transfer(rt, session, run, config, keep)
    if run.state == "imported":
        for item in items:
            if item.state == "imported":
                kennung = f", Archivkennung {item.archivkennung}" if item.archivkennung else ""
                await _delete(
                    rt,
                    session,
                    run,
                    item,
                    trigger="aussonderung_archived",
                    reason=(
                        f"An Archiv {run.archive_name} übergeben{kennung} "
                        f"(Importbestätigung {run.import_message_id or run.id})"
                    )[:1024],
                )
    if run.state in ("evaluated", "imported") and not any(
        i.state in WORKING_ITEM_STATES for i in items
    ):
        if not any(i.state in ("undecided", "import_failed") for i in items):
            run.state = "closed"
            run.closed_at = utcnow()
            await _publish(rt, "archival.aussonderung.closed", {"run_id": run.id})
    run.updated_at = utcnow()
    await session.flush()


async def cancel(rt: Runtime, session: AsyncSession, run: Aussonderung, by: str) -> None:
    """Stops a run before its transfer: the holds go, the objects return to
    the retention loop and into the next run."""
    if run.state not in ("created", "offered", "offer_received", "evaluated") or (
        run.transfer_message_id is not None
    ):
        raise AussonderungError("Nach der Übergabe (0503) kann der Lauf nicht abgebrochen werden")
    items = (
        (await session.execute(select(AussonderungItem).where(AussonderungItem.run_id == run.id)))
        .scalars()
        .all()
    )
    active = [i for i in items if i.state in HELD_ITEM_STATES]
    await _hold(rt, run.id, active, release=True)
    for item in active:
        item.state = "released"
    run.state = "cancelled"
    run.closed_at = run.updated_at = utcnow()
    await session.flush()
    await _publish(rt, "archival.aussonderung.cancelled", {"run_id": run.id}, actor=by)


async def release_item(
    rt: Runtime, session: AsyncSession, run: Aussonderung, item: AussonderungItem, by: str
) -> None:
    """Lifts the hold of an item the archive left undecided or didn't take."""
    if item.state not in ("undecided", "import_failed"):
        raise AussonderungError("Nur unbewertete oder nicht übernommene Objekte werden freigegeben")
    if item.kind != "case":
        await _hold(rt, run.id, [item], release=True)
    item.state = "released"
    await session.flush()
    await advance(rt, session, run)
    await _publish(
        rt,
        "archival.aussonderung.item_released",
        {"run_id": run.id, "kind": item.kind, "object_id": item.object_id},
        actor=by,
    )


# --- The loop -------------------------------------------------------------------


# P107-S2 (ADR 0291): with four-eyes on, a change waits for a second person.
CONFIG_APPROVAL_ACTION = "archival.aussonderung.config_update"


async def apply_config(rt: Runtime, session: AsyncSession, values: dict, actor: str):
    """Stores the configuration, tells folder- and document-service, and
    publishes the change - for `PUT /aussonderung/config` and for an approved
    request alike. A neighbour that can't be reached rolls everything back."""
    config = await get_config(session)
    for field, value in values.items():
        setattr(config, field, value)
    config.updated_at = utcnow()
    config.updated_by = actor
    try:
        await sync_mode(rt, bool(values.get("enabled", config.enabled)))
    except Exception:
        await session.rollback()
        raise
    await session.commit()
    if rt.publish is not None:
        await rt.publish("archival.aussonderung.config_changed", dict(values), actor=actor)
    return config


async def sync_mode(rt: Runtime, active: bool) -> None:
    """Tells folder- and document-service whether to hand due objects over."""
    for client in (rt.folder_client, rt.document_client):
        await client.aussonderung("PUT", "mode", json={"active": active})


async def poll_exchange(rt: Runtime) -> int:
    """Reads the archive's answers from `eingang/`: processed files move to
    `eingang/verarbeitet/`, refused ones to `eingang/fehler/` with a reason."""
    if rt.exchange_dir is None:
        return 0
    inbox = rt.exchange_dir / "eingang"
    handled = 0
    for path in await asyncio.to_thread(_inbox_files, inbox):
        target = "verarbeitet"
        reason = None
        async with rt.session_factory() as session:
            try:
                data = await asyncio.to_thread(path.read_bytes)
                await receive(rt, session, data, path.name)
                await session.commit()
            except AussonderungError as exc:
                await session.rollback()
                target, reason = "fehler", exc.message
        await asyncio.to_thread(_file_away, inbox, path, target, reason)
        handled += 1
    return handled


def _inbox_files(inbox: Path) -> list[Path]:
    if not inbox.is_dir():
        return []
    return sorted(
        p
        for p in inbox.iterdir()
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in (".xml", ".zip")
    )


def _file_away(inbox: Path, path: Path, target: str, reason: str | None) -> None:
    destination = inbox / target / path.name
    destination.parent.mkdir(parents=True, exist_ok=True)
    os.replace(path, destination)
    if reason:
        destination.with_name(destination.name + ".fehler.txt").write_text(reason, encoding="utf-8")


async def run_tick(rt: Runtime) -> None:
    async with rt.session_factory() as session:
        config = await get_config(session)
        enabled = bool(config.enabled)
        transport = config.transport
        due_collection = (
            enabled
            and config.schedule_days
            and (
                config.last_collected_at is None
                or config.last_collected_at + timedelta(days=config.schedule_days) <= utcnow()
            )
        )
        await session.commit()
    await sync_mode(rt, enabled)
    if not enabled:
        return
    if transport == "exchange":
        await poll_exchange(rt)
    if due_collection:
        async with rt.session_factory() as session:
            config = await get_config(session)
            config.last_collected_at = utcnow()
            try:
                await create_run(rt, session, selection=None, created_by=SYSTEM_ACTOR)
            except AussonderungError:
                pass  # nothing due
            await session.commit()
    async with rt.session_factory() as session:
        runs = (
            (
                await session.execute(
                    select(Aussonderung.id).where(Aussonderung.state.in_(("evaluated", "imported")))
                )
            )
            .scalars()
            .all()
        )
    for run_id in runs:
        async with rt.session_factory() as session:
            run = await session.get(Aussonderung, run_id)
            try:
                await advance(rt, session, run)
                await session.commit()
            except Exception as exc:  # noqa: BLE001 - one run must not stop the others
                logger.exception("Aussonderungslauf %s: Schritt fehlgeschlagen", run_id)
                await session.rollback()
                async with rt.session_factory() as failure:
                    failed = await failure.get(Aussonderung, run_id)
                    failed.error = str(exc)[:2000]
                    await failure.commit()


async def is_active(session: AsyncSession) -> bool:
    return bool((await get_config(session)).enabled)
