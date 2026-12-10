"""Running an import (ADR 0283 Decisions 4 and 5).

1. **Scan** (once per run): the source becomes neutral items, one ledger
   row each, folders by depth first, then documents. Source checksums are
   taken here. A **delta run** (P105-S3) compares each document with the
   records an earlier production run loaded: unchanged ones are marked
   `unchanged`, changed ones get only the versions they lack.
2. **Validate**: the run's mapping sets object types and converts
   attributes; problems found while reading, unknown types and attributes
   the type refuses make an item `invalid`. The legacy rights are planned
   as role assignments; an unmapped principal is noted, not an error.
   Nothing is written. A validate run ends `validated`.
3. **Load** (test or production): folders (an existing subfolder of the
   same name is reused), then each document with its versions, oldest
   first, each step committed to the ledger before the next. A test run
   loads into a test folder of its own and marks its records as test
   records. After each item its role assignments are made. Finally the
   versions' checksums in OG Doc are compared with the source.

A run that stops (crash, restart, maintenance mode) continues where it
stopped: loaded items are skipped, a document with some versions loaded
gets the rest, failed and skipped items are tried again, role assignments
already made aren't made twice."""

from __future__ import annotations

import logging
import re
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from import_service import cmis_source, crypto, outbound, sources, xdomea_source
from import_service import mapping as mapping_rules
from import_service.clients import Upstream, UpstreamError
from import_service.cmis_client import make_client
from import_service.items import Item
from import_service.models import ImportConnection, ImportItem, ImportRun
from import_service.settings import Settings

logger = logging.getLogger(__name__)

Publish = Callable[[str, str, dict, str | None], Awaitable[None]]
MaintenanceCheck = Callable[[], Awaitable[bool]]

_TRUE = {"true", "ja", "yes", "1", "wahr", "x"}
_FALSE = {"false", "nein", "no", "0", "falsch", ""}
# How often (in items) a running load looks at maintenance mode.
_MAINTENANCE_EVERY = 25
# The four-eyes action type of a production start (P105-S3).
APPROVAL_ACTION = "import.run.production"
_NOTES_LIMIT = 1000


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class Runtime:
    session_factory: async_sessionmaker[AsyncSession]
    upstream: Upstream
    settings: Settings
    publish: Publish
    maintenance_active: MaintenanceCheck
    # P105-S5: a CMIS client for a saved connection (tests pass a fake).
    cmis_factory: Callable = None

    def __post_init__(self) -> None:
        if self.cmis_factory is None:
            self.cmis_factory = lambda connection: connect(connection, self.settings)


def connect(connection: ImportConnection, settings: Settings):
    """A CMIS client for a saved connection, its password decrypted. The
    address is checked again right before (DNS rebinding)."""
    try:
        outbound.check(connection.url, settings.cmis_allowed_networks)
    except outbound.OutboundRefused as exc:
        raise sources.SourceError(str(exc)) from exc
    password = None
    if connection.password_encrypted is not None:
        password = crypto.decrypt(connection.password_encrypted, settings.import_credentials_key)
    return make_client(
        connection.binding,
        connection.url,
        username=connection.username,
        password=password,
        repository_id=connection.repository_id,
        verify_tls=connection.verify_tls,
        timeout=settings.cmis_timeout_seconds,
    )


class RunInterrupted(Exception):
    """Maintenance mode began: the run goes back to the queue."""


# --- the source root ------------------------------------------------------


def xdomea_root_of(settings: Settings, run_id: str) -> Path:
    """Where a run's xdomea ZIP packages are unpacked (P105-S4): beside the
    upload workspace, never inside it, so a rescan doesn't see them."""
    return Path(settings.workspace_dir) / f"{run_id}.xdomea"


def cmis_root_of(settings: Settings, run_id: str) -> Path:
    """Where a CMIS run keeps the content it downloaded (P105-S5): the load
    reads from here, so a run resumes without the repository."""
    return Path(settings.workspace_dir) / f"{run_id}.cmis"


def remove_workspace(settings: Settings, run_id: str) -> None:
    shutil.rmtree(workspace_of(settings, run_id), ignore_errors=True)
    shutil.rmtree(xdomea_root_of(settings, run_id), ignore_errors=True)
    shutil.rmtree(cmis_root_of(settings, run_id), ignore_errors=True)


def resolve_file(settings: Settings, run: ImportRun, root: Path, reference: str) -> Path:
    """A version's file: CMIS content, an unpacked xdomea package, or the
    source itself."""
    if reference.startswith(cmis_source.PREFIX):
        return sources.inside(cmis_root_of(settings, run.id), reference[len(cmis_source.PREFIX) :])
    return xdomea_source.locate(root, xdomea_root_of(settings, run.id), reference)


def workspace_of(settings: Settings, run_id: str) -> Path:
    return Path(settings.workspace_dir) / run_id


def source_root(settings: Settings, run: ImportRun) -> Path:
    if run.source_kind == "cmis":
        root = cmis_root_of(settings, run.id)
        root.mkdir(parents=True, exist_ok=True)
        return root
    if run.source_kind == "path":
        return sources.resolve_mounted(run.source_path or "", settings.import_allowed_roots)
    root = workspace_of(settings, run.id)
    if not root.is_dir():
        raise sources.SourceError("Die Quelle des Laufs ist leer (nichts hochgeladen)")
    return root


def target_of(run: ImportRun) -> str:
    """Where the run's items go: a test run's own folder, else the target."""
    return run.test_folder_id if run.mode == "test" and run.test_folder_id else run.target_folder_id


# --- claiming ---------------------------------------------------------------


async def claim_next(session: AsyncSession, settings: Settings) -> str | None:
    """Takes the oldest queued run, a running one whose worker stopped
    reporting, or a test run to discard, for this worker. `SKIP LOCKED`
    keeps replicas apart."""
    stale = utcnow() - timedelta(seconds=settings.run_stale_after_seconds)
    run = (
        await session.execute(
            select(ImportRun)
            .where(
                (ImportRun.state == "queued")
                | ((ImportRun.state == "running") & (ImportRun.heartbeat_at < stale))
                | (
                    (ImportRun.state == "discarding")
                    & (ImportRun.heartbeat_at.is_(None) | (ImportRun.heartbeat_at < stale))
                )
            )
            .order_by(ImportRun.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
    ).scalar_one_or_none()
    if run is None:
        return None
    now = utcnow()
    if run.state == "discarding":
        run.heartbeat_at = now
        await session.commit()
        return run.id
    run.state = "running"
    run.heartbeat_at = now
    run.started_at = run.started_at or now
    run.error = None
    await session.commit()
    return run.id


# --- four-eyes ----------------------------------------------------------------


async def check_approvals(rt: Runtime) -> None:
    """Runs waiting for their four-eyes approval: approved ones are queued,
    rejected ones go back to where they were, with the reason."""
    async with rt.session_factory() as session:
        waiting = (
            (
                await session.execute(
                    select(ImportRun)
                    .where(ImportRun.state == "awaiting_approval")
                    .with_for_update(skip_locked=True)
                )
            )
            .scalars()
            .all()
        )
        for run in waiting:
            try:
                request = await rt.upstream.approval_request(run.approval_request_id or "")
            except UpstreamError as exc:
                logger.warning(
                    "import_approval_lookup_failed", extra={"run_id": run.id, "error": exc.message}
                )
                continue
            notes = dict(run.notes or {})
            if request.get("status") == "approved":
                notes["approved_by"] = request.get("approved_by")
                run.state = "queued"
                run.error = None
            elif request.get("status") == "rejected":
                run.state = notes.pop("state_before_approval", "validated")
                run.error = f"Freigabe abgelehnt: {request.get('reason') or 'ohne Begründung'}"
                notes["rejected_by"] = request.get("rejected_by")
            else:
                continue
            run.notes = notes
            await session.commit()
            await rt.publish(
                "import.run.approval_decided",
                run.id,
                {"name": run.name, "status": request.get("status")},
                run.created_by,
            )
        await session.commit()


# --- scanning ---------------------------------------------------------------


@dataclass
class BaseRecord:
    target_id: str
    source_checksums: list[str]


async def delta_base(session: AsyncSession, run: ImportRun) -> dict[str, BaseRecord]:
    """The documents the run's delta chain loaded, by source id; the newest
    run that touched a document wins."""
    chain: list[str] = []
    current = run.delta_of
    while current and current not in chain:
        chain.append(current)
        base = await session.get(ImportRun, current)
        current = base.delta_of if base is not None else None
    result: dict[str, BaseRecord] = {}
    for run_id in reversed(chain):
        rows = await session.execute(
            select(ImportItem.source_id, ImportItem.target_id, ImportItem.source_checksums).where(
                ImportItem.run_id == run_id,
                ImportItem.kind == "document",
                ImportItem.target_id.is_not(None),
                ImportItem.state.in_(("loaded", "unchanged")),
            )
        )
        for source_id, target_id, checksums in rows:
            result[source_id] = BaseRecord(target_id, list(checksums or []))
    return result


def _common_prefix(first: list[str], second: list[str]) -> int:
    count = 0
    for a, b in zip(first, second, strict=False):
        if a != b:
            break
        count += 1
    return count


async def scan(session: AsyncSession, run: ImportRun, root: Path, settings: Settings) -> None:
    notes: dict = {}
    shutil.rmtree(xdomea_root_of(settings, run.id), ignore_errors=True)
    found, unlisted = sources.scan(
        root,
        max_file_bytes=settings.max_file_bytes,
        xdomea_root=xdomea_root_of(settings, run.id),
        max_unpacked=settings.max_unpacked_bytes,
        max_entries=settings.max_zip_entries,
        notes=notes,
    )
    await write_ledger(session, run, found, unlisted, notes)


async def scan_cmis(rt: Runtime, session: AsyncSession, run: ImportRun) -> None:
    """A CMIS source (P105-S5): walks the repository (or reads its change
    log for a delta), downloading every version's content into the run's
    staging directory."""
    connection = await session.get(ImportConnection, run.connection_id)
    if connection is None:
        raise sources.SourceError("Die CMIS-Verbindung des Laufs gibt es nicht mehr")
    base_notes = None
    if run.delta_of and (run.notes or {}).get("cmis_delta") != "compare":
        base = await session.get(ImportRun, run.delta_of)
        if base is not None and base.connection_id == run.connection_id:
            base_notes = (base.notes or {}).get("cmis")
    staging = cmis_root_of(rt.settings, run.id)
    shutil.rmtree(staging, ignore_errors=True)
    client = rt.cmis_factory(connection)
    notes: dict = {}
    try:
        found = await cmis_source.scan(
            client,
            staging,
            root_path=run.source_path or "/",
            max_file_bytes=rt.settings.max_file_bytes,
            heartbeat=lambda: _heartbeat(session, run),
            base_notes=base_notes,
            notes=notes,
        )
    finally:
        await client.close()
    await write_ledger(session, run, found, [], notes)


async def write_ledger(
    session: AsyncSession, run: ImportRun, found: list[Item], unlisted: list[str], notes: dict
) -> None:
    if notes:
        run.notes = {**(run.notes or {}), **notes}
    base = await delta_base(session, run) if run.delta_of else {}
    now = utcnow()
    seen: set[str] = set()
    for position, item in enumerate(found):
        row = ImportItem(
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
            versions_loaded=0,
            size_bytes=sum(v.size for v in item.versions),
            source_checksums=[v.sha256 for v in item.versions],
            details={},
            updated_at=now,
        )
        if run.delta_of and item.kind == "document":
            seen.add(item.source_id)
            _delta_row(row, base.get(item.source_id))
        session.add(row)
    run.unlisted_files = unlisted
    deleted_ids = ((notes or {}).get("cmis") or {}).get("deleted_object_ids")
    if run.delta_of and deleted_ids is not None:
        # A change-log delta saw only what changed: removed is what the log
        # says was deleted, matched to the earlier runs' documents.
        removed = sorted(await _series_of(session, run, set(deleted_ids)))
        run.notes = {
            **(run.notes or {}),
            "removed_in_source": removed[:_NOTES_LIMIT],
            "removed_in_source_count": len(removed),
        }
    elif run.delta_of:
        removed = sorted(set(base) - seen)
        run.notes = {
            **(run.notes or {}),
            "removed_in_source": removed[:_NOTES_LIMIT],
            "removed_in_source_count": len(removed),
        }
    run.scanned = True
    await session.commit()


async def _series_of(session: AsyncSession, run: ImportRun, object_ids: set[str]) -> set[str]:
    """The source ids of the delta chain's documents one of whose CMIS
    versions has one of these object ids."""
    if not object_ids:
        return set()
    chain: list[str] = []
    current = run.delta_of
    while current and current not in chain:
        chain.append(current)
        earlier = await session.get(ImportRun, current)
        current = earlier.delta_of if earlier is not None else None
    found: set[str] = set()
    rows = await session.execute(
        select(ImportItem.source_id, ImportItem.item).where(
            ImportItem.run_id.in_(chain), ImportItem.kind == "document"
        )
    )
    for source_id, item in rows:
        ids = (((item or {}).get("extra") or {}).get("cmis") or {}).get("object_ids") or []
        if object_ids & set(ids) or source_id in object_ids:
            found.add(source_id)
    return found


def _delta_row(row: ImportItem, base: BaseRecord | None) -> None:
    """A delta run's document: new, unchanged, or the versions it lacks."""
    if base is None:
        row.details = {"delta": "new"}
        return
    source = row.source_checksums
    prefix = _common_prefix(source, base.source_checksums)
    row.target_id = base.target_id
    if source == base.source_checksums or prefix == len(source):
        row.state = "unchanged"
        row.versions_loaded = len(source)
        row.details = {"delta": "unchanged"}
        if prefix == len(source) and len(source) < len(base.source_checksums):
            row.details["note"] = "Die Quelle hat weniger Versionen als geladen"
        return
    # The versions after the common start are added on top of what OG Doc
    # has: a file changed in a share becomes a new version.
    row.versions_loaded = prefix
    row.details = {"delta": "updated", "delta_from": prefix}


# --- mapping and validation -------------------------------------------------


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


class ChoiceMap:
    """A value list for the import (P108-S3, ADR 0292): a source value is a
    key or a label (case-insensitive); deactivated entries count too, the
    type's check decides about them."""

    def __init__(self, value_list: dict) -> None:
        self.keys = {e["key"] for e in value_list.get("entries", [])}
        self.labels = {str(e["label"]).casefold(): e["key"] for e in value_list.get("entries", [])}

    def key(self, value: str) -> str | None:
        value = value.strip()
        if value in self.keys:
            return value
        return self.labels.get(value.casefold())


def _convert_choice(
    name: str, value, definition_attr: dict, maps: dict[str, ChoiceMap], problems: list[str]
):
    choice_map = maps.get(definition_attr.get("value_list") or "")
    if isinstance(value, list):
        raw = [str(v) for v in value]
    elif definition_attr.get("multiple"):
        # Several values in one text: `;` or `|` separated.
        raw = [part for part in re.split(r"[;|]", str(value)) if part.strip()]
    else:
        raw = [str(value)]
    if choice_map is None:
        problems.append(
            f"Attribut {name!r}: Werteliste {definition_attr.get('value_list')!r} nicht lesbar"
        )
        return None
    keys = []
    for part in raw:
        key = choice_map.key(part)
        if key is None:
            problems.append(
                f"Attribut {name!r}: {part.strip()!r} ist kein Eintrag der Werteliste "
                f"{definition_attr.get('value_list')!r}"
            )
            return None
        keys.append(key)
    return keys if definition_attr.get("multiple") else keys[0]


def convert_attributes(
    definition: dict, values: dict, value_lists: dict[str, ChoiceMap] | None = None
) -> tuple[dict, list[str]]:
    """Manifest values are text; booleans and German dates are turned into
    what the type expects. Numbers stay text (the type's check reads
    them). Since P108-S3 a choice's key or label becomes its key."""
    definitions = {a.get("name"): a for a in definition.get("attributes") or []}
    kinds = {a.get("name"): a.get("type", "string") for a in definition.get("attributes") or []}
    problems: list[str] = []
    converted: dict = {}
    for name, value in values.items():
        if name not in kinds:
            problems.append(f"Attribut {name!r} gibt es im Typ {definition['name']!r} nicht")
            continue
        kind = kinds[name]
        if kind == "choice" and value not in (None, ""):
            value = _convert_choice(name, value, definitions[name], value_lists or {}, problems)
            if value is None:
                continue
        elif kind == "boolean" and isinstance(value, str):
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


@dataclass
class Context:
    """What a run maps against, read once per execution."""

    mapping: mapping_rules.MappingBody
    catalog: TypeCatalog
    resolver: mapping_rules.Resolver
    test: bool = False
    # P108-S3: value lists of the types' choice attributes, by name.
    value_lists: dict[str, ChoiceMap] = field(default_factory=dict)
    # P108-S6b: the paper items' locations (None: the list doesn't exist).
    locations: ChoiceMap | None = None

    @classmethod
    async def build(
        cls, upstream: Upstream, run: ImportRun, *, location_list: str = "Standorte"
    ) -> Context:
        body = mapping_rules.MappingBody(**(run.mapping or {}))
        roles, groups, users = await upstream.roles(), await upstream.groups(), None
        if body.principals or body.pass_through_users:
            users = await upstream.user_directory()
        types = await upstream.object_types()
        names = {
            a.get("value_list")
            for t in types
            for a in t.get("attributes") or []
            if a.get("type") == "choice" and a.get("value_list")
        }
        value_lists: dict[str, ChoiceMap] = {}
        for name in sorted(names):
            found = await upstream.value_list(name)
            if found is not None:
                value_lists[name] = ChoiceMap(found)
        found_locations = await upstream.value_list(location_list)
        return cls(
            mapping=body,
            catalog=TypeCatalog(types),
            resolver=mapping_rules.Resolver(body, roles=roles, groups=groups, users=users),
            test=run.mode == "test",
            value_lists=value_lists,
            locations=ChoiceMap(found_locations) if found_locations else None,
        )


@dataclass
class Prepared:
    item: Item
    problems: list[str]
    type_id: int | None = None
    attributes: dict = field(default_factory=dict)
    details: dict = field(default_factory=dict)


def _original(item: Item) -> datetime | None:
    for value in (item.created_at, item.modified_at):
        if value:
            try:
                parsed = datetime.fromisoformat(value)
            except ValueError:
                continue
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


async def prepare(
    row: ImportItem, ctx: Context, upstream: Upstream, *, ask_type: bool = True
) -> Prepared:
    """The mapped item with its problems, object type id, converted
    attributes and report details. With `ask_type`, object-type-service
    checks the attributes too (validation); the load leaves that to
    document-service, which checks on upload."""
    item = Item.from_json(row.item)
    result = Prepared(item=item, problems=list(item.problems))
    if row.kind == "folder":
        if not item.name.strip():
            result.problems.append("Ordner ohne Namen")
        return result
    optional: set[str] = set()
    result.problems += mapping_rules.apply(item, ctx.mapping, optional)
    result.attributes = dict(item.attributes)
    if not item.object_type:
        # Legacy fields (xdomea metadata) are attributes only of a typed
        # document; untyped, they stay in the provenance.
        for name in optional:
            result.attributes.pop(name, None)
    if item.object_type:
        definition = ctx.catalog.find(item.object_type)
        if definition is None:
            result.problems.append(f"Objekttyp {item.object_type!r} unbekannt")
            result.details["unknown_type"] = item.object_type
        else:
            result.type_id = int(definition["id"])
            known = {a.get("name") for a in definition.get("attributes") or []}
            unknown = sorted(n for n in result.attributes if n not in known)
            if unknown:
                result.details["unknown_attributes"] = unknown
            # An optional one the type doesn't have is left out, not a problem.
            for name in optional - known:
                result.attributes.pop(name, None)
            result.attributes, conversion = convert_attributes(
                definition, result.attributes, ctx.value_lists
            )
            result.problems += conversion
            if not conversion and ask_type:
                try:
                    result.problems += await upstream.validate(
                        result.type_id,
                        name=item.name,
                        attributes=result.attributes,
                        parent_object_type_id=None,
                    )
                except UpstreamError as exc:
                    result.problems.append(f"Prüfung des Typs fehlgeschlagen: {exc.message}")
            days = definition.get("default_retention_days")
            original = _original(item)
            if days is not None and original is not None and not ctx.test:
                if original + timedelta(days=int(days)) <= utcnow():
                    result.details["retention_expired"] = True
    elif result.attributes:
        result.problems.append("Attribute ohne Objekttyp")
        result.details["unknown_attributes"] = sorted(result.attributes)
    return result


def _plan_rights(row: ImportItem, item: Item, ctx: Context) -> None:
    """Plans the item's role assignments, keeping those already made."""
    done = [
        r for r in row.rights_result or [] if r.get("status") in ("created", "pending_approval")
    ]
    if done:
        return
    row.rights_result = ctx.resolver.plan(item.rights) if item.rights else []


async def validate(rt: Runtime, session: AsyncSession, run: ImportRun, ctx: Context) -> None:
    rows = (
        await session.execute(
            select(ImportItem)
            .where(
                ImportItem.run_id == run.id,
                ImportItem.state.in_(("pending", "invalid", "valid")),
            )
            .order_by(ImportItem.position)
        )
    ).scalars()
    for row in rows:
        prepared = await prepare(row, ctx, rt.upstream)
        _plan_rights(row, prepared.item, ctx)
        row.details = {**_delta_details(row), **prepared.details}
        row.state = "invalid" if prepared.problems else "valid"
        row.error = "; ".join(prepared.problems) or None
        row.updated_at = utcnow()
    await session.commit()


def _delta_details(row: ImportItem) -> dict:
    return {k: v for k, v in (row.details or {}).items() if k.startswith("delta")}


# --- loading ----------------------------------------------------------------


async def _heartbeat(session: AsyncSession, run: ImportRun) -> None:
    run.heartbeat_at = utcnow()
    await session.commit()


async def _load_folder(rt: Runtime, run: ImportRun, row: ImportItem, parent_id: str) -> str:
    folder_id = None
    for child in await rt.upstream.folder_children(parent_id, run.created_by):
        if child.get("name") == row.name:
            folder_id = child["id"]
            break
    if folder_id is None:
        folder_id = (await rt.upstream.create_folder(row.name, parent_id, run.created_by))["id"]
    await _import_contacts(rt, run, row, "folder", folder_id)
    return folder_id


async def _import_contacts(
    rt: Runtime, run: ImportRun, row: ImportItem, target_kind: str, target_id: str
) -> None:
    """The xdomea contacts of the record (P108-S5b, ADR 0292): matched or
    created in the address book and linked, as the run's starter. Not in a
    test run - a discarded test would leave the contacts behind. Idempotent,
    so a resumed run may ask again."""
    entries = (((row.item or {}).get("extra") or {}).get("xdomea") or {}).get("kontakte")
    if not entries or run.mode == "test":
        return
    try:
        result = await rt.upstream.import_contacts(target_kind, target_id, entries, run.created_by)
    except UpstreamError as exc:
        # The record is in; its contacts are noted on the row, not lost.
        row.details = {**(row.details or {}), "contact_errors": [exc.message]}
        return
    if result.get("errors"):
        row.details = {**(row.details or {}), "contact_errors": result["errors"][:10]}


async def _load_document(
    rt: Runtime,
    session: AsyncSession,
    run: ImportRun,
    row: ImportItem,
    folder_id: str,
    root: Path,
    ctx: Context,
) -> None:
    prepared = await prepare(row, ctx, rt.upstream, ask_type=False)
    item = prepared.item
    row.details = {**_delta_details(row), **prepared.details}
    if row.target_id is None:
        if prepared.problems:
            row.state = "invalid"
            row.error = "; ".join(prepared.problems)
            return
        if item.medium in ("paper", "hybrid"):
            # P108-S6b: a paper item; a hybrid one gets its versions below,
            # which makes it hybrid in OG Doc too.
            location_key = None
            if item.location:
                location_key = ctx.locations.key(item.location) if ctx.locations else None
                if location_key is None:
                    row.details = {**(row.details or {}), "location_unmatched": item.location}
            created = await rt.upstream.create_paper_document(
                title=item.name,
                folder_id=folder_id,
                object_type_id=prepared.type_id,
                attributes=prepared.attributes,
                location_key=location_key,
                provenance=item.document_provenance(run.source_system, run.id, test=ctx.test),
                actor=run.created_by,
            )
            row.target_id = created["id"]
            row.versions_loaded = 0
            await session.commit()
            await _import_contacts(rt, run, row, "document", created["id"])
            await session.commit()
    if row.target_id is None:
        first = item.versions[0]
        created = await rt.upstream.create_document(
            file=resolve_file(rt.settings, run, root, first.file),
            filename=first.filename or first.file.rpartition("/")[2],
            title=item.name,
            folder_id=folder_id,
            object_type_id=prepared.type_id,
            attributes=prepared.attributes,
            provenance=item.document_provenance(run.source_system, run.id, test=ctx.test),
            version_provenance=first.provenance(),
            actor=run.created_by,
        )
        row.target_id = created["id"]
        row.versions_loaded = 1
        await session.commit()
        await _import_contacts(rt, run, row, "document", created["id"])
        await session.commit()
    if row.versions_loaded < len(item.versions):
        # The version OG Doc has now: someone may have added one since an
        # earlier run (a delta), or a crash may have left one half done.
        current = max(
            (
                v["version_number"]
                for v in await rt.upstream.versions(row.target_id, run.created_by)
            ),
            default=0,
        )
        while row.versions_loaded < len(item.versions):
            version = item.versions[row.versions_loaded]
            await rt.upstream.add_version(
                document_id=row.target_id,
                file=resolve_file(rt.settings, run, root, version.file),
                filename=version.filename or version.file.rpartition("/")[2],
                base_version=current,
                comment=version.comment,
                provenance=version.provenance(),
                actor=run.created_by,
            )
            current += 1
            row.versions_loaded += 1
            await session.commit()
    await _reconcile(rt, run, row)


async def _reconcile(rt: Runtime, run: ImportRun, row: ImportItem) -> None:
    """OG Doc's checksums per version against the source's. A delta row
    compares the versions it added (the end of OG Doc's list)."""
    loaded = sorted(
        (
            v
            for v in await rt.upstream.versions(row.target_id, run.created_by)
            if not v.get("is_conflict")
        ),
        key=lambda v: v["version_number"],
    )
    row.target_checksums = [v["checksum_sha256"] for v in loaded]
    source = row.source_checksums
    details = row.details or {}
    if "delta_from" in details:
        offset = int(details["delta_from"])
        added = source[offset:]
        target = row.target_checksums[-len(added) :] if added else []
    else:
        offset, added, target = 0, source, row.target_checksums
    mismatched = [
        str(offset + index + 1)
        for index, expected in enumerate(added)
        if index >= len(target) or target[index] != expected
    ]
    row.details = {**(row.details or {}), "checksums_match": not mismatched}
    if mismatched:
        row.state = "failed"
        row.error = f"Prüfsumme weicht ab: Version {', '.join(mismatched)}"
    else:
        row.state = "loaded"
        row.error = None


async def _grant(
    rt: Runtime, run: ImportRun, row: ImportItem, ctx: Context, parent_id: str | None
) -> None:
    """Makes the item's planned role assignments on its record. The record
    is registered in the permission tree first (a folder just created isn't
    yet), and an assignment the record has already (a reused folder, a delta
    run) isn't made twice. A failed assignment doesn't fail the item; the
    report counts it."""
    if row.rights_result is None:
        _plan_rights(row, Item.from_json(row.item), ctx)
    updated = list(row.rights_result or [])
    todo = [
        i
        for i, e in enumerate(updated)
        if e.get("status") in ("planned", "failed") and "role_id" in e
    ]
    if not todo:
        return
    try:
        if parent_id is not None:
            await rt.upstream.ensure_resource(row.target_id, parent_id, row.kind)
        existing = {
            (a["principal_type"], a["principal_id"], a["role_id"])
            for a in await rt.upstream.assignments(row.target_id)
        }
    except UpstreamError as exc:
        if exc.status == 503 and await rt.maintenance_active():
            raise RunInterrupted() from exc
        for index in todo:
            updated[index] = {**updated[index], "status": "failed", "reason": exc.message}
        row.rights_result = updated
        return
    for index in todo:
        entry = updated[index]
        key = (entry["principal_type"], entry["principal_id"], entry["role_id"])
        if key in existing:
            updated[index] = {**entry, "status": "existing"}
            updated[index].pop("reason", None)
            continue
        try:
            answer = await rt.upstream.assign_role(
                principal_type=entry["principal_type"],
                principal_id=entry["principal_id"],
                role_id=entry["role_id"],
                resource_id=row.target_id,
                actor=run.created_by,
            )
        except UpstreamError as exc:
            if exc.status == 503 and await rt.maintenance_active():
                row.rights_result = list(updated)
                raise RunInterrupted() from exc
            updated[index] = {**entry, "status": "failed", "reason": exc.message}
            continue
        existing.add(key)
        granted = {**entry, "status": answer.get("status", "created")}
        granted.pop("reason", None)
        if answer.get("role_assignment"):
            granted["assignment_id"] = answer["role_assignment"].get("id")
        if answer.get("approval_request_id"):
            granted["approval_request_id"] = answer["approval_request_id"]
        updated[index] = granted
    row.rights_result = updated


async def ensure_test_folder(rt: Runtime, session: AsyncSession, run: ImportRun) -> None:
    """A test run's own folder below the target, created once."""
    if run.mode != "test" or run.test_folder_id:
        return
    name = f"Testlauf {run.name} {utcnow():%Y-%m-%d %H.%M}"
    created = await rt.upstream.create_folder(name, run.target_folder_id, run.created_by)
    run.test_folder_id = created["id"]
    await session.commit()


async def load(
    rt: Runtime, session: AsyncSession, run: ImportRun, root: Path, ctx: Context
) -> None:
    await ensure_test_folder(rt, session, run)
    # Loaded folders from an earlier attempt map their source path already.
    targets: dict[str | None, str] = {None: target_of(run)}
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
                    ImportItem.state.in_(("pending", "valid", "failed", "skipped", "loaded")),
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
        if row.state == "loaded":
            # Loaded before; only role assignments may be left to make.
            if any(r.get("status") in ("planned", "failed") for r in row.rights_result or []):
                await _grant(rt, run, row, ctx, targets.get(row.parent_source_id))
                row.updated_at = utcnow()
                await session.commit()
            continue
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
                    await _load_document(rt, session, run, row, parent, root, ctx)
                if row.state == "loaded":
                    await _grant(rt, run, row, ctx, parent)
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
    rights: dict[str, int] = {}
    retention_expired = 0
    for rights_result, details in await session.execute(
        select(ImportItem.rights_result, ImportItem.details).where(ImportItem.run_id == run_id)
    ):
        for entry in rights_result or []:
            rights[entry.get("status", "?")] = rights.get(entry.get("status", "?"), 0) + 1
        if (details or {}).get("retention_expired"):
            retention_expired += 1
    counts["rights"] = rights
    counts["retention_expired"] = retention_expired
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
            if not run.scanned and run.source_kind == "cmis":
                await scan_cmis(rt, session, run)
            elif not run.scanned:
                await scan(session, run, root, rt.settings)
            ctx = await Context.build(
                rt.upstream, run, location_list=rt.settings.paper_location_value_list
            )
            await validate(rt, session, run, ctx)
            if run.mode in ("test", "production"):
                await load(rt, session, run, root, ctx)
        except RunInterrupted:
            run.state = "queued"
            run.counts = await summarize(session, run.id)
            await session.commit()
            logger.info("import_run_paused_for_maintenance", extra={"run_id": run.id})
            return
        except (
            sources.SourceError,
            UpstreamError,
            cmis_source.CmisError,
            crypto.CredentialsKeyError,
            OSError,
            ValueError,
        ) as exc:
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


# --- discarding a test run ----------------------------------------------------

# Documents per discard call: each call stays well inside a request timeout.
DISCARD_BATCH = 500


async def discard(rt: Runtime, run_id: str) -> None:
    """Removes everything a test run loaded (ADR 0283 Decision 4): one check
    of all its records first, so it is refused as a whole, then the
    documents in batches and the folders deepest first. Refused, the run
    goes back to where it was, with the blockers in its notes. A discard
    that stops halfway is taken over again (records already gone count as
    `missing`)."""
    async with rt.session_factory() as session:
        run = await session.get(ImportRun, run_id)
        rows = (
            await session.execute(
                select(ImportItem.kind, ImportItem.target_id, ImportItem.versions_loaded).where(
                    ImportItem.run_id == run_id, ImportItem.target_id.is_not(None)
                )
            )
        ).all()
        documents = {t: v for kind, t, v in rows if kind == "document"}
        folders = [t for kind, t, _ in rows if kind == "folder"]
        if run.test_folder_id:
            folders.append(run.test_folder_id)
        common = {"run_id": run.id, "actor": run.created_by}
        notes = dict(run.notes or {})

        async def give_back(error: str, blockers: list | None = None) -> None:
            run.state = notes.pop("state_before_discard", "completed")
            run.error = error
            if blockers is not None:
                notes["discard_blockers"] = blockers[:_NOTES_LIMIT]
            run.notes = notes
            run.heartbeat_at = None
            await session.commit()
            await rt.publish(
                "import.run.discard_refused",
                run.id,
                {"name": run.name, "error": error, "blockers": len(blockers or [])},
                run.created_by,
            )

        try:
            checked = await rt.upstream.discard_documents(
                documents=documents, folder_ids=folders, dry_run=True, **common
            )
            blockers = list(checked["blockers"])
            if run.test_folder_id:
                blockers += (
                    await rt.upstream.discard_folders(
                        root_folder_id=run.test_folder_id,
                        folder_ids=folders,
                        dry_run=True,
                        **common,
                    )
                )["blockers"]
            if blockers:
                await give_back(f"Verwerfen abgelehnt: {len(blockers)} Einträge", blockers)
                return
            removed, missing = 0, 0
            ids = list(documents)
            for start in range(0, len(ids), DISCARD_BATCH):
                if await rt.maintenance_active():
                    run.heartbeat_at = None
                    await session.commit()
                    return
                batch = {i: documents[i] for i in ids[start : start + DISCARD_BATCH]}
                # The foreign-document check needs the whole set; it ran above.
                result = await rt.upstream.discard_documents(
                    documents=batch, folder_ids=[], dry_run=False, **common
                )
                removed += len(result["discarded"])
                missing += len(result["missing"])
                run.heartbeat_at = utcnow()
                await session.commit()
            folders_removed = 0
            if run.test_folder_id:
                folders_removed = len(
                    (
                        await rt.upstream.discard_folders(
                            root_folder_id=run.test_folder_id,
                            folder_ids=folders,
                            dry_run=False,
                            **common,
                        )
                    )["discarded"]
                )
        except UpstreamError as exc:
            await session.rollback()
            run = await session.get(ImportRun, run_id)
            notes = dict(run.notes or {})
            blockers = None
            if exc.status == 409:
                blockers = [{"reason": exc.message}]
            await give_back(f"Verwerfen fehlgeschlagen: {exc.message}", blockers)
            return
        result = {"documents": removed, "folders": folders_removed, "missing": missing}
        notes.pop("state_before_discard", None)
        notes.pop("discard_blockers", None)
        notes["discarded"] = result
        run.notes = notes
        run.state = "discarded"
        run.error = None
        run.discarded_at = utcnow()
        await session.commit()
    await rt.publish("import.run.discarded", run_id, {"name": run.name, **result}, run.created_by)


async def tick(rt: Runtime) -> str | None:
    """One pass of the run loop: decided approvals, then claim a run and
    execute it (or discard it)."""
    await check_approvals(rt)
    async with rt.session_factory() as session:
        run_id = await claim_next(session, rt.settings)
        state = (await session.get(ImportRun, run_id)).state if run_id else None
    if run_id is not None:
        if state == "discarding":
            await discard(rt, run_id)
            remove_workspace(rt.settings, run_id)
        else:
            await execute(rt, run_id)
    return run_id
