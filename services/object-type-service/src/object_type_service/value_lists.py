"""Value lists (P108-S2, ADR 0292 Decision 1): central, flat catalogues for
`choice` attributes.

- A list has a unique `name`; an entry a unique `key` per list, a `label`, an
  optional description, a sort order and `active`.
- Entries are deactivated, never deleted: a key stored before stays readable,
  and an update of that record may keep it (see `resolve_for_validation`).
- The CSV import updates by key and never deletes.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from object_type_service.models import ObjectType, ValueList, ValueListEntry

_NAME = re.compile(r"^[^\x00-\x1f/]{1,128}$")
_KEY = re.compile(r"^[^\x00-\x1f/]{1,128}$")
MAX_IMPORT_ROWS = 20_000


class ValueListError(ValueError):
    """An invalid name, key or import line, worded for the admin."""


class NotFoundError(LookupError):
    pass


class InUseError(RuntimeError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def check_name(name: str) -> str:
    name = (name or "").strip()
    if not _NAME.match(name):
        raise ValueListError("Der Name einer Werteliste hat 1 bis 128 Zeichen, ohne /")
    return name


def check_key(key: str) -> str:
    key = (key or "").strip()
    if not _KEY.match(key):
        raise ValueListError(f"Ungültiger Schlüssel {key!r} (1 bis 128 Zeichen, ohne /)")
    return key


async def get(session: AsyncSession, name: str) -> ValueList:
    found = await session.scalar(select(ValueList).where(ValueList.name == name))
    if found is None:
        raise NotFoundError(f"Werteliste {name!r} nicht gefunden")
    return found


async def entries(
    session: AsyncSession, value_list: ValueList, *, include_inactive: bool = True
) -> list[ValueListEntry]:
    statement = select(ValueListEntry).where(ValueListEntry.value_list_id == value_list.id)
    if not include_inactive:
        statement = statement.where(ValueListEntry.active.is_(True))
    statement = statement.order_by(ValueListEntry.sort_order, ValueListEntry.label)
    return list((await session.scalars(statement)).all())


async def list_all(session: AsyncSession) -> list[tuple[ValueList, int, int]]:
    """Every list with its count of entries and of active entries."""
    counts = (
        select(
            ValueListEntry.value_list_id,
            func.count().label("total"),
            func.count().filter(ValueListEntry.active.is_(True)).label("active"),
        )
        .group_by(ValueListEntry.value_list_id)
        .subquery()
    )
    rows = await session.execute(
        select(ValueList, counts.c.total, counts.c.active)
        .outerjoin(counts, counts.c.value_list_id == ValueList.id)
        .order_by(ValueList.name)
    )
    return [(row[0], row[1] or 0, row[2] or 0) for row in rows]


async def create(
    session: AsyncSession,
    *,
    name: str,
    description: str,
    entries_in: list[dict],
    actor: str,
) -> ValueList:
    name = check_name(name)
    if await session.scalar(select(ValueList.id).where(ValueList.name == name)):
        raise ValueListError(f"Werteliste {name!r} gibt es schon")
    now = _now()
    value_list = ValueList(
        name=name, description=description or "", created_at=now, updated_at=now, updated_by=actor
    )
    session.add(value_list)
    await session.flush()
    seen: set[str] = set()
    for index, entry in enumerate(entries_in):
        key = check_key(entry.get("key", ""))
        if key in seen:
            raise ValueListError(f"Schlüssel {key!r} kommt doppelt vor")
        seen.add(key)
        session.add(_entry(value_list.id, key, entry, default_order=index))
    await session.flush()
    return value_list


def _entry(list_id: int, key: str, values: dict, *, default_order: int) -> ValueListEntry:
    label = (values.get("label") or "").strip() or key
    return ValueListEntry(
        value_list_id=list_id,
        key=key,
        label=label[:512],
        description=(values.get("description") or "")[:1024],
        sort_order=int(values.get("sort_order", default_order) or 0),
        active=bool(values.get("active", True)),
    )


async def update(
    session: AsyncSession, value_list: ValueList, *, description: str | None, actor: str
) -> ValueList:
    if description is not None:
        value_list.description = description
    value_list.updated_at = _now()
    value_list.updated_by = actor
    await session.flush()
    return value_list


async def upsert_entry(
    session: AsyncSession, value_list: ValueList, key: str, values: dict, actor: str
) -> tuple[ValueListEntry, bool]:
    """Creates or changes one entry; `True` when it was created."""
    key = check_key(key)
    entry = await session.scalar(
        select(ValueListEntry).where(
            ValueListEntry.value_list_id == value_list.id, ValueListEntry.key == key
        )
    )
    created = entry is None
    if created:
        count = await session.scalar(
            select(func.count()).where(ValueListEntry.value_list_id == value_list.id)
        )
        entry = _entry(value_list.id, key, values, default_order=count or 0)
        session.add(entry)
    else:
        if "label" in values and values["label"] is not None:
            entry.label = (values["label"].strip() or key)[:512]
        if values.get("description") is not None:
            entry.description = values["description"][:1024]
        if values.get("sort_order") is not None:
            entry.sort_order = int(values["sort_order"])
        if values.get("active") is not None:
            entry.active = bool(values["active"])
    value_list.updated_at = _now()
    value_list.updated_by = actor
    await session.flush()
    return entry, created


def parse_csv(text: str) -> list[dict]:
    """`key,label[,description[,active]]` with a header line; `;` or `,`
    as separator (whichever the header uses). `active` accepts ja/nein,
    true/false, 1/0."""
    text = text.lstrip("﻿")
    if not text.strip():
        raise ValueListError("Die Datei ist leer")
    first = text.splitlines()[0]
    delimiter = ";" if first.count(";") > first.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    fields = [f.strip().lower() for f in reader.fieldnames or []]
    aliases = {"schlüssel": "key", "schluessel": "key", "bezeichnung": "label",
               "beschreibung": "description", "aktiv": "active"}  # fmt: skip
    fields = [aliases.get(f, f) for f in fields]
    if "key" not in fields:
        raise ValueListError("Die Kopfzeile braucht eine Spalte key (oder Schlüssel)")
    rows: list[dict] = []
    for raw in reader:
        cells = list(raw.values())[: len(fields)]
        values = {fields[i]: (v or "").strip() for i, v in enumerate(cells)}
        if not any(values.values()):
            continue
        if "active" in values and values["active"] != "":
            values["active"] = values["active"].lower() in ("ja", "true", "1", "yes", "x")
        else:
            values.pop("active", None)
        rows.append(values)
        if len(rows) > MAX_IMPORT_ROWS:
            raise ValueListError(f"Mehr als {MAX_IMPORT_ROWS} Zeilen")
    return rows


async def import_rows(
    session: AsyncSession, value_list: ValueList, rows: list[dict], actor: str
) -> dict:
    """Updates by key, never deletes. A bad line is reported and skipped."""
    existing = {e.key: e for e in await entries(session, value_list)}
    created = updated = unchanged = 0
    errors: list[str] = []
    order = len(existing)
    for line, values in enumerate(rows, start=2):
        try:
            key = check_key(values.get("key", ""))
        except ValueListError as exc:
            errors.append(f"Zeile {line}: {exc}")
            continue
        entry = existing.get(key)
        if entry is None:
            entry = _entry(value_list.id, key, values, default_order=order)
            order += 1
            session.add(entry)
            existing[key] = entry
            created += 1
            continue
        changed = False
        label = (values.get("label") or "").strip()
        if label and label != entry.label:
            entry.label, changed = label[:512], True
        if values.get("description") and values["description"] != entry.description:
            entry.description, changed = values["description"][:1024], True
        if "active" in values and values["active"] != entry.active:
            entry.active, changed = values["active"], True
        updated += changed
        unchanged += not changed
    value_list.updated_at = _now()
    value_list.updated_by = actor
    await session.flush()
    return {"created": created, "updated": updated, "unchanged": unchanged, "errors": errors[:50]}


async def referencing_types(session: AsyncSession, name: str) -> list[str]:
    """Names of the object types with a `choice` attribute on this list."""
    types = (await session.scalars(select(ObjectType))).all()
    return sorted(
        t.name
        for t in types
        if any(
            a.get("type") == "choice" and a.get("value_list") == name for a in t.attributes or []
        )
    )


async def delete(session: AsyncSession, value_list: ValueList) -> None:
    users = await referencing_types(session, value_list.name)
    if users:
        raise InUseError(
            f"Werteliste {value_list.name!r} wird noch genutzt von: {', '.join(users)}"
        )
    await session.delete(value_list)
    await session.flush()


# --- Attribute definitions and validation ------------------------------------------------


async def check_choice_attributes(session: AsyncSession, attributes: list[dict]) -> None:
    """At save time of an object type: every `choice` attribute names an
    existing list; `multiple` is a boolean; a choice isn't computed."""
    names = {a.get("value_list") for a in attributes if a.get("type") == "choice"}
    if not names:
        return
    known = set(
        (await session.scalars(select(ValueList.name).where(ValueList.name.in_(names)))).all()
    )
    for attribute in attributes:
        if attribute.get("type") != "choice":
            continue
        label = attribute.get("name")
        if not attribute.get("value_list"):
            raise ValueListError(f"Attribut {label!r} vom Typ choice braucht value_list")
        if attribute["value_list"] not in known:
            raise ValueListError(
                f"Attribut {label!r}: Werteliste {attribute['value_list']!r} gibt es nicht"
            )
        if not isinstance(attribute.get("multiple", False), bool):
            raise ValueListError(f"Attribut {label!r}: multiple ist true oder false")
        if attribute.get("computed"):
            raise ValueListError(f"Attribut {label!r}: eine Auswahl kann nicht berechnet werden")


def _keys(value) -> set[str]:
    if isinstance(value, list):
        return {str(v) for v in value}
    return set() if value in (None, "") else {str(value)}


async def resolve_for_validation(
    session: AsyncSession, attributes: list[dict], previous: dict | None
) -> list[dict]:
    """The attribute definitions with, for each `choice`, its active keys
    (`choices`), its deactivated ones (`retired_choices`) and those of them
    the record already holds (`kept_choices`, from `previous`), for the
    constraint engine."""
    names = {a.get("value_list") for a in attributes if a.get("type") == "choice"}
    if not names:
        return attributes
    rows = await session.execute(
        select(ValueList.name, ValueListEntry.key, ValueListEntry.active)
        .join(ValueListEntry, ValueListEntry.value_list_id == ValueList.id)
        .where(ValueList.name.in_(names))
    )
    active: dict[str, set[str]] = {n: set() for n in names}
    retired: dict[str, set[str]] = {n: set() for n in names}
    for name, key, is_active in rows:
        (active if is_active else retired)[name].add(key)
    resolved = []
    for attribute in attributes:
        if attribute.get("type") != "choice":
            resolved.append(attribute)
            continue
        name = attribute.get("value_list")
        held = _keys((previous or {}).get(attribute.get("name")))
        resolved.append(
            {
                **attribute,
                "choices": sorted(active.get(name, set())),
                "retired_choices": sorted(retired.get(name, set())),
                "kept_choices": sorted(held & retired.get(name, set())),
            }
        )
    return resolved
