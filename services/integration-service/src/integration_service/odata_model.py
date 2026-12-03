"""The OData model (P105-S34, ADR 0287 Decision 5): entity sets, their
properties, and `$metadata` as CSDL XML.

Three base sets - `Akten` (folders), `Dokumente`, `Vorgaenge` (cases) - and
one set per object type, named after it, with the base properties of what
it applies to plus its attributes as typed properties. Each property knows
the key its owner service filters on (`dms_odata` refs) and how to turn the
owner's row value into the OData value."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import quote
from xml.sax.saxutils import escape

NAMESPACE = "OGDoc"
CONTAINER = "Container"
KENNZEICHEN = "Kennzeichen"

# dms_odata type -> Edm type
EDM = {
    "string": "Edm.String",
    "int": "Edm.Int64",
    "decimal": "Edm.Decimal",
    "bool": "Edm.Boolean",
    "date": "Edm.Date",
    "datetime": "Edm.DateTimeOffset",
}
# object-type-service attribute type -> dms_odata type (as CMIS maps them)
ATTRIBUTE_TYPES = {
    "string": "string",
    "reference": "string",
    "integer": "int",
    "decimal": "decimal",
    "date": "date",
    "boolean": "bool",
}
OWNER_PERMISSION = {"document": "document.read", "folder": "folder.read", "case": "case.read"}
OWNER_LINK = {"document": "document", "folder": "folder", "case": "case"}


@dataclass(frozen=True)
class Prop:
    name: str
    kind: str  # dms_odata type
    key: str | None  # owner key; None for computed ones (Link), not filterable

    @property
    def edm(self) -> str:
        return EDM[self.kind]


@dataclass
class EntitySet:
    name: str
    type_name: str
    owner: str  # document | folder | case
    props: list[Prop]
    object_type_id: int | None = None
    # Navigation: folders have their documents.
    navigation: dict[str, str] = field(default_factory=dict)

    def prop(self, name: str) -> Prop | None:
        return next((p for p in self.props if p.name == name), None)

    def resolver(self):
        def resolve(name: str) -> tuple[str, str] | None:
            found = self.prop(name)
            if found is None or found.key is None:
                return None
            return found.key, found.kind

        return resolve


_DOCUMENT_PROPS = [
    Prop("Id", "string", "id"),
    Prop("Titel", "string", "title"),
    Prop("AkteId", "string", "folder_id"),
    Prop("ObjekttypId", "int", "object_type_id"),
    Prop("Version", "int", "current_version_number"),
    Prop("Klassifizierung", "string", "classification_level"),
    Prop(KENNZEICHEN, "string", f"attr:{KENNZEICHEN}"),
    Prop("ErstelltVon", "string", "created_by"),
    Prop("ErstelltAm", "datetime", "created_at"),
    Prop("GeaendertAm", "datetime", "updated_at"),
    Prop("RegistriertAm", "datetime", "registered_at"),
    Prop("Link", "string", None),
]
_FOLDER_PROPS = [
    Prop("Id", "string", "id"),
    Prop("Name", "string", "name"),
    Prop("ElternId", "string", "parent_id"),
    Prop("ObjekttypId", "int", "object_type_id"),
    Prop(KENNZEICHEN, "string", f"attr:{KENNZEICHEN}"),
    Prop("ErstelltVon", "string", "created_by"),
    Prop("ErstelltAm", "datetime", "created_at"),
    Prop("GeaendertAm", "datetime", "updated_at"),
    Prop("Link", "string", None),
]
_CASE_PROPS = [
    Prop("Id", "string", "id"),
    Prop("Name", "string", "name"),
    Prop("Vorgangsnummer", "string", "vorgangsnummer"),
    Prop("Status", "string", "status"),
    Prop("ObjekttypId", "int", "object_type_id"),
    Prop("ErstelltVon", "string", "created_by"),
    Prop("ErstelltAm", "datetime", "created_at"),
    Prop("AbgeschlossenAm", "datetime", "closed_at"),
    Prop("ArchiviertAm", "datetime", "archived_at"),
    Prop("RegistriertAm", "datetime", "registered_at"),
    Prop("Link", "string", None),
]
BASE_PROPS = {"document": _DOCUMENT_PROPS, "folder": _FOLDER_PROPS, "case": _CASE_PROPS}


def identifier(text: str) -> str:
    """An OData identifier from a display name: umlauts transliterated,
    anything else outside [A-Za-z0-9_] as `_`, never starting with a
    digit (the same rule as the CMIS property ids of S31)."""
    for umlaut, replacement in (
        ("ä", "ae"),
        ("ö", "oe"),
        ("ü", "ue"),
        ("Ä", "Ae"),
        ("Ö", "Oe"),
        ("Ü", "Ue"),
        ("ß", "ss"),
    ):
        text = text.replace(umlaut, replacement)
    text = re.sub(r"[^A-Za-z0-9_]", "_", text).strip("_") or "_"
    if text[0].isdigit():
        text = "_" + text
    return text[:120]


def base_sets() -> list[EntitySet]:
    return [
        EntitySet(
            "Akten", "Akte", "folder", list(_FOLDER_PROPS), navigation={"Dokumente": "Dokumente"}
        ),
        EntitySet("Dokumente", "Dokument", "document", list(_DOCUMENT_PROPS)),
        EntitySet("Vorgaenge", "Vorgang", "case", list(_CASE_PROPS)),
    ]


def object_type_set(object_type: dict, taken: set[str]) -> EntitySet | None:
    """One object type as an entity set, or None if it applies to nothing
    the endpoint serves. `taken` holds the names in use (set and type
    names share one namespace here); a clash gets the id appended."""
    owner = {"document": "document", "folder": "folder"}.get(object_type.get("applies_to", ""))
    if owner is None:
        return None
    name = identifier(object_type["name"])
    if name in taken:
        name = f"{name}_{object_type['id']}"
    taken.add(name)
    props = list(BASE_PROPS[owner])
    used = {p.name for p in props}
    for attribute in object_type.get("attributes") or []:
        attribute_name = attribute.get("name")
        kind = ATTRIBUTE_TYPES.get(attribute.get("type", "string"), "string")
        if not attribute_name or attribute_name == KENNZEICHEN:
            continue
        prop_name = identifier(attribute_name)
        if prop_name in used:
            prop_name = f"Attr_{prop_name}"
        if prop_name in used:
            continue
        used.add(prop_name)
        props.append(Prop(prop_name, kind, f"attr:{attribute_name}"))
    return EntitySet(
        name,
        f"{name}_Typ",
        owner,
        props,
        object_type_id=object_type["id"],
    )


def build_sets(object_types: list[dict]) -> dict[str, EntitySet]:
    sets = base_sets()
    taken = {s.name for s in sets} | {s.type_name for s in sets}
    for object_type in sorted(object_types, key=lambda t: t["id"]):
        entity_set = object_type_set(object_type, taken)
        if entity_set is not None:
            taken.add(entity_set.type_name)
            sets.append(entity_set)
    return {s.name: s for s in sets}


def metadata_xml(sets: dict[str, EntitySet]) -> str:
    """CSDL 4.0 in XML, which Excel and Power BI read."""
    out = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<edmx:Edmx xmlns:edmx="http://docs.oasis-open.org/odata/ns/edmx" Version="4.0">',
        "<edmx:DataServices>",
        f'<Schema xmlns="http://docs.oasis-open.org/odata/ns/edm" Namespace="{NAMESPACE}">',
    ]
    for entity_set in sets.values():
        out.append(f'<EntityType Name="{escape(entity_set.type_name)}">')
        out.append('<Key><PropertyRef Name="Id"/></Key>')
        for prop in entity_set.props:
            nullable = ' Nullable="false"' if prop.name == "Id" else ""
            out.append(f'<Property Name="{escape(prop.name)}" Type="{prop.edm}"{nullable}/>')
        for nav, target in entity_set.navigation.items():
            target_type = sets[target].type_name
            out.append(
                f'<NavigationProperty Name="{escape(nav)}" '
                f'Type="Collection({NAMESPACE}.{escape(target_type)})"/>'
            )
        out.append("</EntityType>")
    out.append(f'<EntityContainer Name="{CONTAINER}">')
    for entity_set in sets.values():
        out.append(
            f'<EntitySet Name="{escape(entity_set.name)}" '
            f'EntityType="{NAMESPACE}.{escape(entity_set.type_name)}">'
        )
        for nav, target in entity_set.navigation.items():
            out.append(f'<NavigationPropertyBinding Path="{nav}" Target="{target}"/>')
        out.append("</EntitySet>")
    out.append("</EntityContainer>")
    out.append("</Schema>")
    out.append("</edmx:DataServices>")
    out.append("</edmx:Edmx>")
    return "\n".join(out)


# --- Values -------------------------------------------------------------------


def _number(value, kind: str):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = (
            Decimal(str(value).strip().replace(",", "."))
            if isinstance(value, str)
            else Decimal(str(value))
        )
    except InvalidOperation:
        return None
    if kind == "int":
        return int(number) if number == number.to_integral_value() else None
    as_float = float(number)
    return as_float


def convert(value, kind: str):
    """An owner's (or an attribute's loosely stored) value as the OData value
    of `kind`; unusable values become null, as in the filter."""
    if value is None:
        return None
    if kind == "string":
        if isinstance(value, list):
            return ", ".join(str(v) for v in value)
        return str(value)
    if kind in ("int", "decimal"):
        return _number(value, kind)
    if kind == "bool":
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        return {"true": True, "false": False}.get(text)
    if kind == "date":
        try:
            return date.fromisoformat(str(value)[:10]).isoformat()
        except ValueError:
            return None
    if kind == "datetime":
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
        text = parsed.isoformat()
        return text.replace("+00:00", "Z")
    return value


def entity(entity_set: EntitySet, row: dict, *, link_base: str, select: list[str] | None) -> dict:
    attributes = row.get("attributes") or {}
    out: dict = {}
    for prop in entity_set.props:
        if select is not None and prop.name not in select and prop.name != "Id":
            continue
        if prop.key is None:
            target = quote(str(row["id"]), safe="")
            out[prop.name] = f"{link_base.rstrip('/')}/?{OWNER_LINK[entity_set.owner]}={target}"
        elif prop.key.startswith("attr:"):
            out[prop.name] = convert(attributes.get(prop.key[5:]), prop.kind)
        else:
            out[prop.name] = convert(row.get(prop.key), prop.kind)
    return out
