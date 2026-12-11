"""The Aktenplan (P109-S5, ADR 0293 Decision 4): one plan per installation,
in versions - one `released`, at most one `draft`, older ones `superseded`.

- A version holds units in a tree. A unit without children is a leaf unit
  (Betreffseinheit); files are created only there (P109-S6).
- `unit_id` is stable across versions: a draft starts as a copy of the
  released version, so a unit keeps its id when the plan is released anew.
- A unit of the released version is never deleted from a draft - it is
  stillgelegt instead. Units added in the draft can be deleted again.
- Release checks the tree and replaces the released version as a whole.
- The table import (CSV/XLSX, Decision 6) writes into the draft, after a
  preview of new, changed and unreadable rows.
"""

from __future__ import annotations

import csv
import io
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from xml.etree import ElementTree

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from object_type_service.models import AktenplanUnit, AktenplanVersion, ObjectType

_KENNZEICHEN = re.compile(r"^[^\x00-\x1f]{1,64}$")
AUSSONDERUNGSARTEN = ("A", "B", "V")
UNIT_FIELDS = (
    "kennzeichen",
    "title",
    "description",
    "aussonderungsart",
    "retention_years",
    "default_folder_type_id",
    "stillgelegt",
)
MAX_IMPORT_ROWS = 20_000


class AktenplanError(ValueError):
    """An invalid unit, tree or import, worded for the admin."""


class NotFoundError(LookupError):
    pass


class ConflictError(RuntimeError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def natural_key(kennzeichen: str) -> list:
    """„01.2" before „01.10": digit runs compare as numbers."""
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", kennzeichen)]


# --- Versions ------------------------------------------------------------------


async def versions(session: AsyncSession) -> list[AktenplanVersion]:
    result = await session.scalars(select(AktenplanVersion).order_by(AktenplanVersion.number))
    return list(result.all())


async def version_by_status(session: AsyncSession, status: str) -> AktenplanVersion | None:
    return await session.scalar(select(AktenplanVersion).where(AktenplanVersion.status == status))


async def get_version(session: AsyncSession, version_id: int) -> AktenplanVersion:
    found = await session.get(AktenplanVersion, version_id)
    if found is None:
        raise NotFoundError(f"Aktenplan-Version {version_id} gibt es nicht")
    return found


async def draft(session: AsyncSession) -> AktenplanVersion:
    found = await version_by_status(session, "draft")
    if found is None:
        raise NotFoundError("Es gibt keinen Entwurf des Aktenplans - zuerst einen anlegen")
    return found


async def units(session: AsyncSession, version: AktenplanVersion) -> list[AktenplanUnit]:
    result = await session.scalars(
        select(AktenplanUnit).where(AktenplanUnit.version_id == version.id)
    )
    return sorted(result.all(), key=lambda u: natural_key(u.kennzeichen))


async def released_unit(session: AsyncSession, unit_id: str) -> AktenplanUnit:
    """A unit of the released plan, with `leaf` set (P109-S6: files)."""
    released = await version_by_status(session, "released")
    if released is None:
        raise NotFoundError("Es gibt noch keinen freigegebenen Aktenplan")
    unit = await session.scalar(
        select(AktenplanUnit).where(
            AktenplanUnit.version_id == released.id, AktenplanUnit.unit_id == unit_id
        )
    )
    if unit is None:
        raise NotFoundError(f"Einheit {unit_id} gibt es im freigegebenen Aktenplan nicht")
    child = await session.scalar(
        select(AktenplanUnit.id)
        .where(AktenplanUnit.version_id == released.id, AktenplanUnit.parent_unit_id == unit_id)
        .limit(1)
    )
    unit.leaf = child is None
    return unit


def check_file_unit(unit: AktenplanUnit) -> None:
    """Files are created only at a leaf unit that isn't stillgelegt."""
    if not getattr(unit, "leaf", False):
        raise AktenplanError(
            f"Einheit {unit.kennzeichen} ist keine Betreffseinheit - Akten nur an Betreffseinheiten"
        )
    if unit.stillgelegt:
        raise AktenplanError(f"Einheit {unit.kennzeichen} ist stillgelegt - keine neuen Akten")


async def unit_counts(session: AsyncSession) -> dict[int, int]:
    rows = await session.execute(
        select(AktenplanUnit.version_id, func.count()).group_by(AktenplanUnit.version_id)
    )
    return dict(rows.all())


def leaf_ids(all_units: list[AktenplanUnit]) -> set[str]:
    parents = {u.parent_unit_id for u in all_units if u.parent_unit_id}
    return {u.unit_id for u in all_units if u.unit_id not in parents}


async def create_draft(session: AsyncSession, *, actor: str, note: str = "") -> AktenplanVersion:
    """A new draft: a copy of the released version (same unit ids), or empty."""
    if await version_by_status(session, "draft") is not None:
        raise ConflictError("Es gibt schon einen Entwurf des Aktenplans")
    number = (await session.scalar(select(func.max(AktenplanVersion.number)))) or 0
    version = AktenplanVersion(
        number=number + 1, status="draft", note=(note or "").strip()[:1024],
        created_by=actor, created_at=_now(),
    )  # fmt: skip
    session.add(version)
    await session.flush()
    released = await version_by_status(session, "released")
    if released is not None:
        for unit in await units(session, released):
            session.add(_copy(unit, version.id))
        await session.flush()
    return version


def _copy(unit: AktenplanUnit, version_id: int) -> AktenplanUnit:
    return AktenplanUnit(
        version_id=version_id,
        unit_id=unit.unit_id,
        parent_unit_id=unit.parent_unit_id,
        **{name: getattr(unit, name) for name in UNIT_FIELDS},
    )


async def discard_draft(session: AsyncSession) -> None:
    await session.delete(await draft(session))
    await session.flush()


# --- Units of the draft ----------------------------------------------------------


async def _folder_type_ids(session: AsyncSession) -> set[int]:
    result = await session.scalars(select(ObjectType.id).where(ObjectType.applies_to == "folder"))
    return set(result.all())


def clean_fields(values: dict, *, partial: bool = False) -> dict:
    """Checks and normalises the given unit fields."""
    out: dict = {}
    if "kennzeichen" in values or not partial:
        kennzeichen = str(values.get("kennzeichen") or "").strip()
        if not _KENNZEICHEN.match(kennzeichen):
            raise AktenplanError("Das Aktenplankennzeichen hat 1 bis 64 Zeichen")
        out["kennzeichen"] = kennzeichen
    if "title" in values or not partial:
        title = str(values.get("title") or "").strip()
        if not title or len(title) > 512:
            raise AktenplanError(f"Einheit {out.get('kennzeichen', '')}: Titel fehlt oder zu lang")
        out["title"] = title
    if "description" in values:
        out["description"] = str(values.get("description") or "").strip()[:2048]
    if "aussonderungsart" in values:
        art = values.get("aussonderungsart")
        art = str(art).strip().upper() if art not in (None, "") else None
        if art is not None and art not in AUSSONDERUNGSARTEN:
            raise AktenplanError("Die Aussonderungsart ist A, B oder V")
        out["aussonderungsart"] = art
    if "retention_years" in values:
        years = values.get("retention_years")
        if years in (None, ""):
            out["retention_years"] = None
        else:
            try:
                years = int(years)
            except (TypeError, ValueError) as exc:
                raise AktenplanError("Die Aufbewahrungsfrist ist eine Zahl von Jahren") from exc
            if not 0 <= years <= 200:
                raise AktenplanError("Die Aufbewahrungsfrist liegt zwischen 0 und 200 Jahren")
            out["retention_years"] = years
    if "default_folder_type_id" in values:
        out["default_folder_type_id"] = values.get("default_folder_type_id")
    if "stillgelegt" in values:
        out["stillgelegt"] = bool(values.get("stillgelegt"))
    return out


async def _check_folder_type(session: AsyncSession, type_id: int | None) -> None:
    if type_id is not None and type_id not in await _folder_type_ids(session):
        raise AktenplanError(f"Objekttyp {type_id} ist kein Akten-/Ordnertyp")


def _check_tree(all_units: list[AktenplanUnit]) -> None:
    """Unique Kennzeichen, every parent present, no cycle."""
    by_id = {u.unit_id: u for u in all_units}
    seen: dict[str, str] = {}
    for unit in all_units:
        if unit.kennzeichen in seen:
            raise AktenplanError(f"Das Kennzeichen {unit.kennzeichen!r} gibt es zweimal")
        seen[unit.kennzeichen] = unit.unit_id
        if unit.parent_unit_id and unit.parent_unit_id not in by_id:
            raise AktenplanError(f"Einheit {unit.kennzeichen}: die übergeordnete Einheit fehlt")
    for unit in all_units:
        hops, current = 0, unit
        while current.parent_unit_id:
            current = by_id[current.parent_unit_id]
            hops += 1
            if current is unit or hops > len(all_units):
                raise AktenplanError(f"Einheit {unit.kennzeichen} liegt unter sich selbst")


async def add_unit(
    session: AsyncSession, version: AktenplanVersion, values: dict, *, parent_unit_id: str | None
) -> AktenplanUnit:
    fields = clean_fields(values)
    await _check_folder_type(session, fields.get("default_folder_type_id"))
    existing = await units(session, version)
    if parent_unit_id and parent_unit_id not in {u.unit_id for u in existing}:
        raise AktenplanError("Die übergeordnete Einheit gibt es im Entwurf nicht")
    unit = AktenplanUnit(
        version_id=version.id, unit_id=str(uuid.uuid4()), parent_unit_id=parent_unit_id, **fields
    )
    _check_tree([*existing, unit])
    session.add(unit)
    await session.flush()
    return unit


async def _unit(session: AsyncSession, version: AktenplanVersion, unit_id: str) -> AktenplanUnit:
    found = await session.scalar(
        select(AktenplanUnit).where(
            AktenplanUnit.version_id == version.id, AktenplanUnit.unit_id == unit_id
        )
    )
    if found is None:
        raise NotFoundError(f"Einheit {unit_id} gibt es im Entwurf nicht")
    return found


async def update_unit(
    session: AsyncSession, version: AktenplanVersion, unit_id: str, values: dict
) -> AktenplanUnit:
    """Changes fields and, with `parent_unit_id` in `values`, moves the unit."""
    unit = await _unit(session, version, unit_id)
    fields = clean_fields(values, partial=True)
    if "default_folder_type_id" in fields:
        await _check_folder_type(session, fields["default_folder_type_id"])
    for name, value in fields.items():
        setattr(unit, name, value)
    if "parent_unit_id" in values:
        unit.parent_unit_id = values["parent_unit_id"] or None
    _check_tree(await units(session, version))
    await session.flush()
    return unit


async def delete_unit(session: AsyncSession, version: AktenplanVersion, unit_id: str) -> None:
    """Only a unit added in this draft and without children; a released one
    is stillgelegt instead."""
    unit = await _unit(session, version, unit_id)
    released = await version_by_status(session, "released")
    if released is not None and unit_id in {u.unit_id for u in await units(session, released)}:
        raise ConflictError(
            f"Einheit {unit.kennzeichen} ist freigegeben - stilllegen statt löschen"
        )
    if any(u.parent_unit_id == unit_id for u in await units(session, version)):
        raise ConflictError(f"Einheit {unit.kennzeichen} hat untergeordnete Einheiten")
    await session.delete(unit)
    await session.flush()


# --- Comparison and release ------------------------------------------------------------


def _fields_of(unit: AktenplanUnit) -> dict:
    return {"parent_unit_id": unit.parent_unit_id,
            **{name: getattr(unit, name) for name in UNIT_FIELDS}}  # fmt: skip


@dataclass
class Diff:
    new: list[AktenplanUnit] = field(default_factory=list)
    changed: list[tuple[AktenplanUnit, list[str]]] = field(default_factory=list)
    stillgelegt: list[AktenplanUnit] = field(default_factory=list)
    removed: list[AktenplanUnit] = field(default_factory=list)


async def diff(session: AsyncSession, version: AktenplanVersion) -> Diff:
    """What `version` (the draft) changes against the released version."""
    released = await version_by_status(session, "released")
    before = {u.unit_id: u for u in await units(session, released)} if released else {}
    result = Diff()
    after = await units(session, version)
    for unit in after:
        old = before.get(unit.unit_id)
        if old is None:
            result.new.append(unit)
            continue
        if unit.stillgelegt and not old.stillgelegt:
            result.stillgelegt.append(unit)
        changed = [
            name for name, value in _fields_of(unit).items()
            if name != "stillgelegt" and getattr(old, name) != value
        ]  # fmt: skip
        if changed:
            result.changed.append((unit, changed))
    kept = {u.unit_id for u in after}
    result.removed = [u for u in before.values() if u.unit_id not in kept]
    return result


async def release(session: AsyncSession, *, actor: str) -> AktenplanVersion:
    version = await draft(session)
    all_units = await units(session, version)
    if not all_units:
        raise AktenplanError("Ein leerer Entwurf kann nicht freigegeben werden")
    _check_tree(all_units)
    released = await version_by_status(session, "released")
    if released is not None:
        missing = {u.unit_id for u in await units(session, released)} - {
            u.unit_id for u in all_units
        }
        if missing:
            raise AktenplanError(
                "Freigegebene Einheiten fehlen im Entwurf - stilllegen statt löschen"
            )
        released.status = "superseded"
        await session.flush()
    version.status = "released"
    version.released_by = actor
    version.released_at = _now()
    await session.flush()
    return version


# --- Table import (Decision 6) ------------------------------------------------------------


def read_table(data: bytes, filename: str) -> tuple[list[str], list[list[str]]]:
    """Header and rows of a CSV (`;`, `,` or tab; UTF-8 or Windows-1252) or of
    the first sheet of an XLSX."""
    if filename.lower().endswith(".xlsx") or data[:2] == b"PK":
        rows = _read_xlsx(data)
    else:
        rows = _read_csv(data)
    rows = [r for r in rows if any(cell.strip() for cell in r)]
    if not rows:
        raise AktenplanError("Die Datei enthält keine Zeilen")
    if len(rows) - 1 > MAX_IMPORT_ROWS:
        raise AktenplanError(f"Höchstens {MAX_IMPORT_ROWS} Zeilen je Import")
    header = [cell.strip() for cell in rows[0]]
    width = len(header)
    body = [(r + [""] * width)[:width] for r in rows[1:]]
    return header, body


def _read_csv(data: bytes) -> list[list[str]]:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    first = text.splitlines()[0] if text else ""
    delimiter = max((";", ",", "\t"), key=first.count)
    return [list(row) for row in csv.reader(io.StringIO(text), delimiter=delimiter)]


_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def _read_xlsx(data: bytes) -> list[list[str]]:
    """The first sheet's cell values - shared strings, inline strings and
    numbers; enough for a plan table, no formulas evaluated."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        first = workbook.find("m:sheets/m:sheet", _NS)
        rels = ElementTree.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        target = next(
            r.get("Target") for r in rels if first is not None and r.get("Id") == first.get(_REL)
        )
        path = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
        shared: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            for item in ElementTree.fromstring(archive.read("xl/sharedStrings.xml")):
                shared.append("".join(t.text or "" for t in item.iter(f"{{{_NS['m']}}}t")))
        sheet = ElementTree.fromstring(archive.read(path))
    except (zipfile.BadZipFile, KeyError, StopIteration, ElementTree.ParseError) as exc:
        raise AktenplanError("Die XLSX-Datei ist nicht lesbar") from exc
    rows: list[list[str]] = []
    for row in sheet.iter(f"{{{_NS['m']}}}row"):
        cells: dict[int, str] = {}
        for cell in row.findall("m:c", _NS):
            column = _column_index(cell.get("r", ""))
            kind = cell.get("t")
            if kind == "inlineStr":
                value = "".join(t.text or "" for t in cell.iter(f"{{{_NS['m']}}}t"))
            else:
                raw = cell.findtext("m:v", default="", namespaces=_NS)
                value = shared[int(raw)] if kind == "s" and raw.isdigit() else raw
                if kind not in ("s", "str") and re.fullmatch(r"-?\d+\.0", value):
                    value = value[:-2]
            cells[column if column >= 0 else len(cells)] = value
        width = max(cells) + 1 if cells else 0
        rows.append([cells.get(i, "") for i in range(width)])
    return rows


def _column_index(reference: str) -> int:
    letters = re.match(r"[A-Z]+", reference)
    if not letters:
        return -1
    index = 0
    for char in letters.group():
        index = index * 26 + (ord(char) - 64)
    return index - 1


_ART_WORDS = {"archiv": "A", "bewert": "B", "vernicht": "V", "kassat": "V"}


def _art(value: str) -> str | None:
    value = value.strip()
    if not value:
        return None
    lowered = value.lower()
    for word, art in _ART_WORDS.items():
        if lowered.startswith(word):
            return art
    return value[0].upper()


def _years(value: str) -> str:
    digits = re.search(r"\d+", value or "")
    return digits.group() if digits else value


MAPPABLE = ("kennzeichen", "title", "parent", "level", "aussonderungsart", "retention_years",
            "description")  # fmt: skip
PACKAGE_COLUMNS = ("kennzeichen", "title", "parent", "aussonderungsart", "retention_years",
                   "description", "stillgelegt", "default_folder_type_id")  # fmt: skip


def rows_from_entries(entries: list[dict]) -> tuple[list[str], list[list[str]], dict[str, str]]:
    """A configuration package's units as an import table (P109-S5)."""
    body = []
    for entry in entries:
        body.append(
            [
                str(entry.get("kennzeichen") or ""),
                str(entry.get("title") or ""),
                str(entry.get("parent_kennzeichen") or ""),
                str(entry.get("aussonderungsart") or ""),
                "" if entry.get("retention_years") is None else str(entry["retention_years"]),
                str(entry.get("description") or ""),
                "true" if entry.get("stillgelegt") else "false",
                "" if entry.get("default_folder_type_id") is None
                else str(entry["default_folder_type_id"]),
            ]
        )  # fmt: skip
    return list(PACKAGE_COLUMNS), body, {c: c for c in PACKAGE_COLUMNS}


_GUESSES = {
    "kennzeichen": ("aktenplankennzeichen", "kennzeichen", "nummer", "nr", "schlüssel", "code"),
    "title": ("titel", "bezeichnung", "betreff", "name", "inhalt"),
    "parent": ("übergeordnet", "parent", "eltern", "oberbegriff"),
    "level": ("ebene", "stufe", "level", "gliederung"),
    "aussonderungsart": ("aussonderungsart", "aussonderung", "bewertung", "archiv"),
    "retention_years": ("aufbewahrung", "frist", "jahre", "retention"),
    "description": ("beschreibung", "bemerkung", "hinweis", "description"),
}


def guess_mapping(header: list[str]) -> dict[str, str]:
    """A first column assignment by the header's words; the admin corrects it."""
    mapping: dict[str, str] = {}
    for target, words in _GUESSES.items():
        for column in header:
            if column in mapping.values():
                continue
            if any(word in column.lower() for word in words):
                mapping[target] = column
                break
    return mapping


@dataclass
class PlannedRow:
    row: int  # line in the file, header = 1
    kennzeichen: str
    title: str
    status: str  # new | changed | unchanged | invalid
    parent_kennzeichen: str | None = None
    changes: list[str] = field(default_factory=list)
    error: str | None = None
    values: dict = field(default_factory=dict)


def plan_rows(
    header: list[str], body: list[list[str]], mapping: dict[str, str], existing: list[AktenplanUnit]
) -> list[PlannedRow]:
    """What importing these rows into the draft would do. The hierarchy comes
    from a parent column, a level column, or the Kennzeichen's structure (the
    longest other Kennzeichen that is a prefix: „01" → „01.2" → „01.23")."""
    for target in ("kennzeichen", "title"):
        if not mapping.get(target):
            raise AktenplanError(f"Die Spalte für {target!r} ist nicht zugeordnet")
    unknown = [c for c in mapping.values() if c and c not in header]
    if unknown:
        raise AktenplanError(f"Spalten gibt es nicht: {', '.join(unknown)}")
    index = {name: header.index(column) for name, column in mapping.items() if column}
    by_kennzeichen = {u.kennzeichen: u for u in existing}
    planned: list[PlannedRow] = []
    levels: dict[int, str] = {}
    for number, cells in enumerate(body, start=2):

        def cell(name: str, cells: list[str] = cells) -> str:
            return cells[index[name]].strip() if name in index else ""

        values: dict = {"kennzeichen": cell("kennzeichen"), "title": cell("title")}
        if "description" in index:
            values["description"] = cell("description")
        if "aussonderungsart" in index:
            values["aussonderungsart"] = _art(cell("aussonderungsart"))
        if "retention_years" in index:
            values["retention_years"] = _years(cell("retention_years"))
        # Only from a configuration package (P109-S5): ids already resolved.
        if "stillgelegt" in index:
            values["stillgelegt"] = cell("stillgelegt").lower() in ("1", "true", "ja", "x")
        if "default_folder_type_id" in index:
            raw = cell("default_folder_type_id")
            values["default_folder_type_id"] = int(raw) if raw.isdigit() else None
        item = PlannedRow(row=number, kennzeichen=values["kennzeichen"],
                          title=values["title"], status="new")  # fmt: skip
        try:
            item.values = clean_fields(values, partial=True)
            clean_fields({"kennzeichen": values["kennzeichen"], "title": values["title"]})
        except AktenplanError as exc:
            item.status, item.error = "invalid", str(exc)
            planned.append(item)
            continue
        if "parent" in index:
            item.parent_kennzeichen = cell("parent") or None
        elif "level" in index:
            try:
                level = int(_years(cell("level")) or 0)
            except ValueError:
                level = 0
            levels[level] = item.kennzeichen
            item.parent_kennzeichen = levels.get(level - 1) if level > 1 else None
            for deeper in [k for k in levels if k > level]:
                del levels[deeper]
        planned.append(item)
    known = set(by_kennzeichen) | {p.kennzeichen for p in planned if p.status != "invalid"}
    seen: set[str] = set()
    for item in planned:
        if item.status == "invalid":
            continue
        if item.kennzeichen in seen:
            item.status, item.error = "invalid", "Kennzeichen doppelt in der Datei"
            continue
        seen.add(item.kennzeichen)
        if "parent" not in index and "level" not in index:
            prefixes = [
                k for k in known if k != item.kennzeichen and item.kennzeichen.startswith(k)
            ]
            item.parent_kennzeichen = max(prefixes, key=len) if prefixes else None
        if item.parent_kennzeichen and item.parent_kennzeichen not in known:
            item.status = "invalid"
            item.error = f"Übergeordnetes Kennzeichen {item.parent_kennzeichen!r} fehlt"
            continue
        current = by_kennzeichen.get(item.kennzeichen)
        if current is None:
            continue
        parent_now = next(
            (u.kennzeichen for u in existing if u.unit_id == current.parent_unit_id), None
        )
        item.changes = [
            name for name, value in item.values.items()
            if name != "kennzeichen" and getattr(current, name) != value
        ]  # fmt: skip
        if parent_now != item.parent_kennzeichen:
            item.changes.append("parent")
        item.status = "changed" if item.changes else "unchanged"
    return planned


async def apply_rows(
    session: AsyncSession, version: AktenplanVersion, planned: list[PlannedRow]
) -> dict[str, int]:
    """Writes the valid planned rows into the draft (new units first, then the
    parents, so a row may name a parent from further down the file)."""
    existing = {u.kennzeichen: u for u in await units(session, version)}
    counts = {"created": 0, "updated": 0, "unchanged": 0, "invalid": 0}
    for item in planned:
        if item.status == "invalid":
            counts["invalid"] += 1
            continue
        unit = existing.get(item.kennzeichen)
        if unit is None:
            unit = AktenplanUnit(version_id=version.id, unit_id=str(uuid.uuid4()),
                                 parent_unit_id=None, **item.values)  # fmt: skip
            session.add(unit)
            existing[item.kennzeichen] = unit
            counts["created"] += 1
        elif item.status == "changed":
            for name, value in item.values.items():
                setattr(unit, name, value)
            counts["updated"] += 1
        else:
            counts["unchanged"] += 1
    for item in planned:
        if item.status in ("invalid", "unchanged"):
            continue
        parent = existing.get(item.parent_kennzeichen) if item.parent_kennzeichen else None
        existing[item.kennzeichen].parent_unit_id = parent.unit_id if parent else None
    _check_tree(list(existing.values()))
    await session.flush()
    return counts
