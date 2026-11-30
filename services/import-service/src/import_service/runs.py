"""Running an import (ADR 0283 Decision 4).

1. **Scan** (once per run): the source becomes neutral items, one ledger
   row each, folders by depth first, then documents. Source checksums are
   taken here.
2. **Validate**: problems found while reading, unknown object types and
   attributes the type refuses make an item `invalid`; nothing is written.
   A validate run ends `validated` and can then be started for real.
3. **Load** (production): folders (an existing subfolder of the same name
   is reused), then each document with its versions, oldest first, each
   step committed to the ledger before the next. Finally the versions'
   checksums in OG Doc are compared with the source.

A run that stops (crash, restart, maintenance mode) continues where it
stopped: loaded items are skipped, a document with some versions loaded
gets the rest, failed and skipped items are tried again."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from import_service import sources
from import_service.clients import Upstream, UpstreamError
from import_service.items import Item
from import_service.models import ImportItem, ImportRun
from import_service.settings import Settings

logger = logging.getLogger(__name__)

Publish = Callable[[str, str, dict, str | None], Awaitable[None]]
MaintenanceCheck = Callable[[], Awaitable[bool]]

_TRUE = {"true", "ja", "yes", "1", "wahr", "x"}
_FALSE = {"false", "nein", "no", "0", "falsch", ""}
# How often (in items) a running load looks at maintenance mode.
_MAINTENANCE_EVERY = 25


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class Runtime:
    session_factory: async_sessionmaker[AsyncSession]
    upstream: Upstream
    settings: Settings
    publish: Publish
    maintenance_active: MaintenanceCheck


class RunInterrupted(Exception):
    """Maintenance mode began: the run goes back to the queue."""


# --- the source root ------------------------------------------------------


def workspace_of(settings: Settings, run_id: str) -> Path:
    return Path(settings.workspace_dir) / run_id


def source_root(settings: Settings, run: ImportRun) -> Path:
    if run.source_kind == "path":
        return sources.resolve_mounted(run.source_path or "", settings.import_allowed_roots)
    root = workspace_of(settings, run.id)
    if not root.is_dir():
        raise sources.SourceError("Die Quelle des Laufs ist leer (nichts hochgeladen)")
    return root


# --- claiming ---------------------------------------------------------------


async def claim_next(session: AsyncSession, settings: Settings) -> str | None:
    """Takes the oldest queued run, or a running one whose worker stopped
    reporting, for this worker. `SKIP LOCKED` keeps replicas apart."""
    stale = utcnow() - timedelta(seconds=settings.run_stale_after_seconds)
    run = (
        await session.execute(
            select(ImportRun)
            .where(
                (ImportRun.state == "queued")
                | ((ImportRun.state == "running") & (ImportRun.heartbeat_at < stale))
            )
            .order_by(ImportRun.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
    ).scalar_one_or_none()
    if run is None:
        return None
    now = utcnow()
    run.state = "running"
    run.heartbeat_at = now
    run.started_at = run.started_at or now
    run.error = None
    await session.commit()
    return run.id


# --- scanning ---------------------------------------------------------------


async def scan(session: AsyncSession, run: ImportRun, root: Path, settings: Settings) -> None:
    found, unlisted = sources.scan(root, max_file_bytes=settings.max_file_bytes)
    now = utcnow()
    for position, item in enumerate(found):
        session.add(
            ImportItem(
                run_id=run.id,
                position=position,
                kind=item.kind,
                source_id=item.source_id,
                parent_source_id=item.parent_source_id,
                path=item.path,
                name=item.name,
                item=item.to_json(),
                state="pending",
                versions_total=len(item.versions),
                size_bytes=sum(v.size for v in item.versions),
                source_checksums=[v.sha256 for v in item.versions],
                updated_at=now,
            )
        )
    run.unlisted_files = unlisted
    run.scanned = True
    await session.commit()


# --- validation -------------------------------------------------------------


class TypeCatalog:
    """Object types for documents, by id and by name (case-insensitive)."""

    def __init__(self, types: list[dict]) -> None:
        self._by_key: dict[str, dict] = {}
        for entry in types:
            if entry.get("applies_to") not in ("document", "both", None):
                continue
            self._by_key[str(entry["id"])] = entry
            self._by_key[str(entry["name"]).casefold()] = entry

    def find(self, key: str) -> dict | None:
        return self._by_key.get(key) or self._by_key.get(key.casefold())


def convert_attributes(definition: dict, values: dict) -> tuple[dict, list[str]]:
    """Manifest values are text; booleans and German dates are turned into
    what the type expects. Numbers stay text (the type's check reads
    them)."""
    kinds = {a.get("name"): a.get("type", "string") for a in definition.get("attributes") or []}
    problems: list[str] = []
    converted: dict = {}
    for name, value in values.items():
        if name not in kinds:
            problems.append(f"Attribut {name!r} gibt es im Typ {definition['name']!r} nicht")
            continue
        kind = kinds[name]
        if kind == "boolean" and isinstance(value, str):
            lowered = value.strip().casefold()
            if lowered in _TRUE:
                value = True
            elif lowered in _FALSE:
                value = False
            else:
                problems.append(f"Attribut {name!r}: {value!r} ist kein Ja/Nein")
                continue
        elif kind == "date" and isinstance(value, str):
            iso = sources._iso(value, problems, f"Attribut {name!r}")
            value = iso[:10] if iso else value
        converted[name] = value
    return converted, problems


async def _validate_document(
    item: Item, catalog: TypeCatalog, upstream: Upstream, *, ask_type: bool = True
) -> tuple[list[str], int | None, dict]:
    """Problems, the object type id and the converted attributes. With
    `ask_type`, object-type-service checks the attributes too (validation);
    the load leaves that to document-service, which checks on upload."""
    problems = list(item.problems)
    type_id = None
    attributes = dict(item.attributes)
    if item.object_type:
        definition = catalog.find(item.object_type)
        if definition is None:
            problems.append(f"Objekttyp {item.object_type!r} unbekannt")
        else:
            type_id = int(definition["id"])
            attributes, conversion = convert_attributes(definition, attributes)
            problems += conversion
            if not conversion and ask_type:
                try:
                    problems += await upstream.validate(
                        type_id, name=item.name, attributes=attributes, parent_object_type_id=None
                    )
                except UpstreamError as exc:
                    problems.append(f"Prüfung des Typs fehlgeschlagen: {exc.message}")
    elif attributes:
        problems.append("Attribute ohne Objekttyp")
    return problems, type_id, attributes


async def validate(rt: Runtime, session: AsyncSession, run: ImportRun) -> None:
    catalog = TypeCatalog(await rt.upstream.object_types())
    rows = (
        await session.execute(
            select(ImportItem)
            .where(ImportItem.run_id == run.id, ImportItem.state.in_(("pending", "invalid")))
            .order_by(ImportItem.position)
        )
    ).scalars()
    for row in rows:
        item = Item.from_json(row.item)
        if row.kind == "folder":
            problems = [] if item.name.strip() else ["Ordner ohne Namen"]
        else:
            problems, _, _ = await _validate_document(item, catalog, rt.upstream)
        row.state = "invalid" if problems else "valid"
        row.error = "; ".join(problems) or None
        row.updated_at = utcnow()
    await session.commit()


# --- loading ----------------------------------------------------------------


async def _heartbeat(session: AsyncSession, run: ImportRun) -> None:
    run.heartbeat_at = utcnow()
    await session.commit()


async def _load_folder(rt: Runtime, run: ImportRun, row: ImportItem, parent_id: str) -> str:
    for child in await rt.upstream.folder_children(parent_id, run.created_by):
        if child.get("name") == row.name:
            return child["id"]
    created = await rt.upstream.create_folder(row.name, parent_id, run.created_by)
    return created["id"]


async def _load_document(
    rt: Runtime,
    session: AsyncSession,
    run: ImportRun,
    row: ImportItem,
    folder_id: str,
    root: Path,
    catalog: TypeCatalog,
) -> None:
    item = Item.from_json(row.item)
    if row.target_id is None:
        problems, type_id, attributes = await _validate_document(
            item, catalog, rt.upstream, ask_type=False
        )
        if problems:
            row.state = "invalid"
            row.error = "; ".join(problems)
            return
        first = item.versions[0]
        created = await rt.upstream.create_document(
            file=sources.inside(root, first.file),
            filename=first.file.rpartition("/")[2],
            title=item.name,
            folder_id=folder_id,
            object_type_id=type_id,
            attributes=attributes,
            provenance=item.document_provenance(run.source_system, run.id),
            version_provenance=first.provenance(),
            actor=run.created_by,
        )
        row.target_id = created["id"]
        row.versions_loaded = 1
        await session.commit()
    while row.versions_loaded < len(item.versions):
        version = item.versions[row.versions_loaded]
        await rt.upstream.add_version(
            document_id=row.target_id,
            file=sources.inside(root, version.file),
            filename=version.file.rpartition("/")[2],
            base_version=row.versions_loaded,
            comment=version.comment,
            provenance=version.provenance(),
            actor=run.created_by,
        )
        row.versions_loaded += 1
        await session.commit()
    # Reconciliation: OG Doc's checksums per version against the source's.
    loaded = sorted(
        (
            v
            for v in await rt.upstream.versions(row.target_id, run.created_by)
            if not v.get("is_conflict")
        ),
        key=lambda v: v["version_number"],
    )
    row.target_checksums = [v["checksum_sha256"] for v in loaded]
    mismatched = [
        str(index + 1)
        for index, expected in enumerate(row.source_checksums)
        if index >= len(row.target_checksums) or row.target_checksums[index] != expected
    ]
    if mismatched:
        row.state = "failed"
        row.error = f"Prüfsumme weicht ab: Version {', '.join(mismatched)}"
    else:
        row.state = "loaded"
        row.error = None


async def load(rt: Runtime, session: AsyncSession, run: ImportRun, root: Path) -> None:
    catalog = TypeCatalog(await rt.upstream.object_types())
    # Loaded folders from an earlier attempt map their source path already.
    targets: dict[str | None, str] = {None: run.target_folder_id}
    for source_id, target_id in await session.execute(
        select(ImportItem.source_id, ImportItem.target_id).where(
            ImportItem.run_id == run.id,
            ImportItem.kind == "folder",
            ImportItem.state == "loaded",
        )
    ):
        targets[source_id] = target_id
    ids = (
        (
            await session.execute(
                select(ImportItem.id)
                .where(
                    ImportItem.run_id == run.id,
                    ImportItem.state.in_(("pending", "valid", "failed", "skipped")),
                )
                .order_by(ImportItem.position)
            )
        )
        .scalars()
        .all()
    )
    for count, item_id in enumerate(ids):
        if count % _MAINTENANCE_EVERY == 0:
            if await rt.maintenance_active():
                raise RunInterrupted()
            await _heartbeat(session, run)
        row = await session.get(ImportItem, item_id)
        parent = targets.get(row.parent_source_id)
        if parent is None:
            row.state = "skipped"
            row.error = "Übergeordneter Ordner wurde nicht angelegt"
        else:
            try:
                if row.kind == "folder":
                    row.target_id = await _load_folder(rt, run, row, parent)
                    row.state = "loaded"
                    row.error = None
                    targets[row.source_id] = row.target_id
                else:
                    await _load_document(rt, session, run, row, parent, root, catalog)
            except UpstreamError as exc:
                if exc.status == 503 and await rt.maintenance_active():
                    raise RunInterrupted() from exc
                row.state = "failed"
                row.error = exc.message
            except (OSError, sources.SourceError) as exc:
                row.state = "failed"
                row.error = f"Quelle nicht lesbar: {exc}"
        row.updated_at = utcnow()
        await session.commit()


# --- summary and the run as a whole ----------------------------------------


async def summarize(session: AsyncSession, run_id: str) -> dict:
    counts: dict = {"folders": {}, "documents": {}, "versions": 0, "versions_loaded": 0}
    for kind, state, number in await session.execute(
        select(ImportItem.kind, ImportItem.state, func.count())
        .where(ImportItem.run_id == run_id)
        .group_by(ImportItem.kind, ImportItem.state)
    ):
        counts["folders" if kind == "folder" else "documents"][state] = number
    totals = (
        await session.execute(
            select(
                func.coalesce(func.sum(ImportItem.versions_total), 0),
                func.coalesce(func.sum(ImportItem.versions_loaded), 0),
                func.coalesce(func.sum(ImportItem.size_bytes), 0),
            ).where(ImportItem.run_id == run_id)
        )
    ).one()
    counts["versions"], counts["versions_loaded"], counts["bytes"] = (int(t) for t in totals)
    return counts


async def execute(rt: Runtime, run_id: str) -> None:
    """Runs a claimed run to its end (or back to the queue)."""
    async with rt.session_factory() as session:
        run = await session.get(ImportRun, run_id)
        await rt.publish(
            "import.run.started",
            run.id,
            {"name": run.name, "mode": run.mode, "target_folder_id": run.target_folder_id},
            run.created_by,
        )
        try:
            root = source_root(rt.settings, run)
            if not run.scanned:
                await scan(session, run, root, rt.settings)
            await validate(rt, session, run)
            if run.mode == "production":
                await load(rt, session, run, root)
        except RunInterrupted:
            run.state = "queued"
            run.counts = await summarize(session, run.id)
            await session.commit()
            logger.info("import_run_paused_for_maintenance", extra={"run_id": run.id})
            return
        except (sources.SourceError, UpstreamError, OSError) as exc:
            await session.rollback()
            run = await session.get(ImportRun, run_id)
            run.state = "failed"
            run.error = getattr(exc, "message", None) or str(exc)
        else:
            if run.mode == "validate":
                run.state = "validated"
            else:
                counts = await summarize(session, run.id)
                problems = sum(
                    n
                    for group in ("folders", "documents")
                    for state, n in counts[group].items()
                    if state in ("failed", "invalid", "skipped")
                )
                run.state = "completed_with_errors" if problems else "completed"
        run.counts = await summarize(session, run.id)
        run.finished_at = utcnow()
        await session.commit()
        await rt.publish(
            "import.run.finished",
            run.id,
            {"name": run.name, "mode": run.mode, "state": run.state, "counts": run.counts},
            run.created_by,
        )


async def tick(rt: Runtime) -> str | None:
    """One pass of the run loop: claim a run and execute it."""
    async with rt.session_factory() as session:
        run_id = await claim_next(session, rt.settings)
    if run_id is not None:
        await execute(rt, run_id)
    return run_id
