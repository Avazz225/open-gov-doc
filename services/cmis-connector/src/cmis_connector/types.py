"""CMIS types from OG Doc's object types (P105-S31, ADR 0287 Decision 3).

Each object type becomes a CMIS type below `cmis:document` or `cmis:folder`
(by its `applies_to`), with id `ogdoc:<object type id>`. Its attributes become
property definitions with id and query name `ogdoc:<slug>`: the attribute
name with umlauts transliterated and everything else outside [A-Za-z0-9_]
as `_`, so the names are valid identifiers for CMIS QL (S32). The display
name stays the attribute's own. The Kennzeichen, which OG Doc keeps among
the attributes, is the read-only property `ogdoc:Kennzeichen` on every type.

Attribute types map as: string and reference -> string, integer ->
integer, decimal -> decimal, date -> datetime (a date at 00:00 UTC),
boolean -> boolean. Computed attributes are read-only.

The object types come from object-type-service and are cached briefly."""

from __future__ import annotations

import re
import threading
import time
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation

import httpx

from cmis_connector.errors import CmisError

PREFIX = "ogdoc:"
KENNZEICHEN = "Kennzeichen"
_ATTRIBUTE_TYPES = {
    "string": "string",
    "reference": "string",
    "integer": "integer",
    "decimal": "decimal",
    "date": "datetime",
    "boolean": "boolean",
}


def property_id(attribute_name: str) -> str:
    text = attribute_name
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
    return PREFIX + (re.sub(r"[^A-Za-z0-9_]", "_", text) or "_")


def type_id(object_type_id: int) -> str:
    return f"{PREFIX}{object_type_id}"


def object_type_of(cmis_type_id: str) -> int | None:
    """`ogdoc:12` -> 12; a base type -> None; anything else is invalid."""
    if cmis_type_id in ("cmis:document", "cmis:folder"):
        return None
    if cmis_type_id.startswith(PREFIX) and cmis_type_id[len(PREFIX) :].isdigit():
        return int(cmis_type_id[len(PREFIX) :])
    # cmis:relationship, cmis:policy, cmis:item, cmis:secondary and anything
    # else: no such type here (P105-S32, found by the TCK).
    raise CmisError("objectNotFound", f"Unbekannter Typ {cmis_type_id!r}")


# --- Property definitions -----------------------------------------------------


def _definition(
    pid: str,
    display: str,
    property_type: str,
    *,
    updatability: str = "readonly",
    required: bool = False,
    inherited: bool = False,
    queryable: bool = True,
    orderable: bool = True,
) -> dict:
    return {
        "id": pid,
        "localName": pid.split(":", 1)[-1],
        "localNamespace": "http://og-doc/cmis",
        "displayName": display,
        "queryName": pid,
        "description": display,
        "propertyType": property_type,
        "cardinality": "single",
        "updatability": updatability,
        "inherited": inherited,
        "required": required,
        "queryable": queryable,
        "orderable": orderable,
        "openChoice": False,
    }


_COMMON = [
    ("cmis:objectId", "Objekt-ID", "id", "readonly"),
    ("cmis:baseTypeId", "Basistyp", "id", "readonly"),
    ("cmis:objectTypeId", "Typ", "id", "oncreate"),
    ("cmis:name", "Name", "string", "readwrite"),
    ("cmis:createdBy", "Erstellt von", "string", "readonly"),
    ("cmis:creationDate", "Erstellt am", "datetime", "readonly"),
    ("cmis:lastModifiedBy", "Geändert von", "string", "readonly"),
    ("cmis:lastModificationDate", "Geändert am", "datetime", "readonly"),
    ("cmis:changeToken", "Änderungsmarke", "string", "readonly"),
    ("cmis:description", "Beschreibung", "string", "readonly"),
    ("cmis:secondaryObjectTypeIds", "Sekundärtypen", "id", "readonly"),
]
_DOCUMENT = [
    ("cmis:isImmutable", "Unveränderlich", "boolean", "readonly"),
    ("cmis:isLatestVersion", "Aktuelle Version", "boolean", "readonly"),
    ("cmis:isMajorVersion", "Hauptversion", "boolean", "readonly"),
    ("cmis:isLatestMajorVersion", "Aktuelle Hauptversion", "boolean", "readonly"),
    ("cmis:isPrivateWorkingCopy", "Arbeitskopie", "boolean", "readonly"),
    ("cmis:versionLabel", "Versionsbezeichnung", "string", "readonly"),
    ("cmis:versionSeriesId", "Versionsreihe", "id", "readonly"),
    ("cmis:isVersionSeriesCheckedOut", "Ausgecheckt", "boolean", "readonly"),
    ("cmis:versionSeriesCheckedOutBy", "Ausgecheckt von", "string", "readonly"),
    ("cmis:versionSeriesCheckedOutId", "Arbeitskopie-ID", "id", "readonly"),
    ("cmis:checkinComment", "Kommentar zum Einchecken", "string", "readonly"),
    ("cmis:contentStreamLength", "Größe", "integer", "readonly"),
    ("cmis:contentStreamMimeType", "Medientyp", "string", "readonly"),
    ("cmis:contentStreamFileName", "Dateiname", "string", "readonly"),
    ("cmis:contentStreamId", "Inhalts-ID", "id", "readonly"),
]
_FOLDER = [
    ("cmis:parentId", "Übergeordneter Ordner", "id", "readonly"),
    ("cmis:path", "Pfad", "string", "readonly"),
    ("cmis:allowedChildObjectTypeIds", "Erlaubte Kindtypen", "id", "readonly"),
]


def _base_definitions(base: str, *, inherited: bool) -> dict:
    rows = _COMMON + (_DOCUMENT if base == "cmis:document" else _FOLDER)
    definitions = {
        pid: _definition(pid, display, kind, updatability=upd, inherited=inherited)
        for pid, display, kind, upd in rows
    }
    # Required as CMIS 1.1 defines it (2.1.4.3.3, 2.1.5.3.3), checked by the TCK.
    definitions["cmis:objectTypeId"]["required"] = True
    definitions["cmis:name"]["required"] = True
    multi = ["cmis:secondaryObjectTypeIds"]
    if base == "cmis:folder":
        multi.append("cmis:allowedChildObjectTypeIds")
    for pid in multi:
        definitions[pid]["cardinality"] = "multi"
        definitions[pid]["orderable"] = False
    return definitions


def _type_shell(type_id_: str, display: str, base: str, parent: str | None) -> dict:
    shell = {
        "id": type_id_,
        "localName": type_id_.split(":", 1)[-1],
        "localNamespace": "http://og-doc/cmis",
        "displayName": display,
        "queryName": type_id_,
        "description": display,
        "baseId": base,
        "creatable": True,
        "fileable": True,
        "queryable": True,
        "fulltextIndexed": base == "cmis:document",
        "includedInSupertypeQuery": True,
        "controllablePolicy": False,
        "controllableACL": False,
        "typeMutability": {"create": False, "update": False, "delete": False},
    }
    if parent:
        shell["parentId"] = parent
    if base == "cmis:document":
        shell["versionable"] = True
        # Every OG Doc document has content (P105-S32): clients send it.
        shell["contentStreamAllowed"] = "required"
    return shell


def base_type(base: str, *, with_properties: bool = True) -> dict:
    display = "Dokument" if base == "cmis:document" else "Ordner"
    definition = _type_shell(base, display, base, None)
    if with_properties:
        definition["propertyDefinitions"] = _base_definitions(base, inherited=False)
    return definition


def attribute_definitions(object_type: dict) -> dict[str, dict]:
    """`ogdoc:*` property id -> definition, for one object type."""
    definitions = {
        property_id(KENNZEICHEN): _definition(property_id(KENNZEICHEN), KENNZEICHEN, "string")
    }
    for attribute in object_type.get("attributes") or []:
        name = attribute.get("name")
        if not name or name == KENNZEICHEN:
            continue
        computed = attribute.get("computed") is not None
        definitions[property_id(name)] = _definition(
            property_id(name),
            name,
            _ATTRIBUTE_TYPES.get(attribute.get("type", "string"), "string"),
            updatability="readonly" if computed else "readwrite",
            required=bool(attribute.get("required")) and not computed,
        )
    return definitions


def derived_type(object_type: dict, *, with_properties: bool = True) -> dict:
    base = "cmis:folder" if object_type.get("applies_to") == "folder" else "cmis:document"
    definition = _type_shell(type_id(object_type["id"]), object_type["name"], base, base)
    if with_properties:
        definitions = _base_definitions(base, inherited=True)
        definitions.update(attribute_definitions(object_type))
        definition["propertyDefinitions"] = definitions
    return definition


# --- Values -------------------------------------------------------------------


def to_cmis_value(property_type: str, value):
    """An attribute value as CMIS JSON (5.2.4)."""
    if value is None or value == "":
        return None
    try:
        if property_type == "integer":
            return int(value)
        if property_type == "decimal":
            return float(Decimal(str(value)))
        if property_type == "boolean":
            return value if isinstance(value, bool) else str(value).lower() == "true"
        if property_type == "datetime":
            text = str(value)
            when = (
                datetime.combine(date.fromisoformat(text), datetime.min.time(), UTC)
                if len(text) == 10
                else datetime.fromisoformat(text)
            )
            if when.tzinfo is None:
                when = when.replace(tzinfo=UTC)
            return int(when.timestamp() * 1000)
    except (ValueError, InvalidOperation):
        return str(value)
    return str(value)


def from_cmis_value(property_type: str, raw: str | None, *, display: str):
    """A form value from a client as the attribute value OG Doc stores."""
    if raw is None or raw == "":
        return None
    try:
        if property_type == "integer":
            return int(raw)
        if property_type == "decimal":
            return str(Decimal(raw))
        if property_type == "boolean":
            lowered = raw.lower()
            if lowered not in ("true", "false"):
                raise ValueError(raw)
            return lowered == "true"
        if property_type == "datetime":
            if raw.lstrip("-").isdigit():
                when = datetime.fromtimestamp(int(raw) / 1000, tz=UTC)
            else:
                when = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return when.date().isoformat()
    except (ValueError, InvalidOperation) as exc:
        raise CmisError(
            "invalidArgument", f"Ungültiger Wert für {display}: {raw!r} ({property_type})"
        ) from exc
    return raw


def attribute_properties(object_type: dict, attributes: dict) -> dict:
    """The `ogdoc:*` property values of an object of this type."""
    values = {}
    for pid, definition in attribute_definitions(object_type).items():
        values[pid] = to_cmis_value(
            definition["propertyType"], attributes.get(definition["displayName"])
        )
    return values


def attribute_changes(object_type: dict | None, properties: dict[str, str]) -> dict:
    """Attribute name -> value from the `ogdoc:*` properties a client sent.
    Unknown properties are invalid; read-only ones are a constraint."""
    changes: dict = {}
    definitions = attribute_definitions(object_type) if object_type else {}
    for pid, raw in properties.items():
        if not pid.startswith(PREFIX):
            continue
        definition = definitions.get(pid)
        if definition is None:
            raise CmisError("invalidArgument", f"Unbekannte Eigenschaft {pid!r} für diesen Typ")
        if definition["updatability"] == "readonly":
            raise CmisError("constraint", f"Eigenschaft {pid!r} ist nur lesbar")
        changes[definition["displayName"]] = from_cmis_value(
            definition["propertyType"], raw, display=definition["displayName"]
        )
    return changes


# --- The registry ---------------------------------------------------------------


class TypeRegistry:
    """The object types, from object-type-service, cached for `ttl` seconds."""

    def __init__(self, object_type_service_base_url: str, *, ttl: float = 60.0) -> None:
        self._client = httpx.Client(base_url=object_type_service_base_url, timeout=30.0)
        self._ttl = ttl
        self._cached: tuple[float, dict[int, dict]] | None = None
        self._lock = threading.Lock()

    def close(self) -> None:
        self._client.close()

    def all(self, principal: str, *, refresh: bool = False) -> dict[int, dict]:
        with self._lock:
            if not refresh and self._cached and self._cached[0] > time.monotonic():
                return self._cached[1]
        response = self._client.get("/object-types", headers={"X-DMS-Principal": principal})
        if response.status_code >= 400:
            raise CmisError("runtime", f"Objekttypen nicht lesbar ({response.status_code})")
        types = {t["id"]: t for t in response.json()}
        with self._lock:
            self._cached = (time.monotonic() + self._ttl, types)
        return types

    def get(self, object_type_id: int, principal: str) -> dict:
        found = self.all(principal).get(object_type_id)
        if found is None:
            # A type created since the last read: load once more before 404.
            found = self.all(principal, refresh=True).get(object_type_id)
        if found is None:
            raise CmisError("objectNotFound", f"Unbekannter Typ {type_id(object_type_id)!r}")
        return found

    def definition(
        self, cmis_type_id: str, principal: str, *, with_properties: bool = True
    ) -> dict:
        object_type_id = object_type_of(cmis_type_id)
        if object_type_id is None:
            return base_type(cmis_type_id, with_properties=with_properties)
        return derived_type(self.get(object_type_id, principal), with_properties=with_properties)

    def children_of(self, cmis_type_id: str | None, principal: str) -> list[str]:
        """Type ids below `cmis_type_id`; the base types for None."""
        if cmis_type_id is None:
            return ["cmis:document", "cmis:folder"]
        if cmis_type_id not in ("cmis:document", "cmis:folder"):
            object_type_of(cmis_type_id)  # validates
            return []
        applies_to = "folder" if cmis_type_id == "cmis:folder" else "document"
        return [
            type_id(t["id"])
            for t in sorted(self.all(principal).values(), key=lambda t: t["name"].lower())
            if t.get("applies_to") == applies_to
        ]
