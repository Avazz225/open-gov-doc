"""Office properties DMS → file (P108-S7, ADR 0292 Decision 4).

A downloaded or checked-out Office file gets the document's metadata as
custom properties, so Word can show them as `DOCPROPERTY` fields and a
template shows the current Kennzeichen after „Felder aktualisieren":

- **Office Open XML** (docx/xlsx/pptx): `docProps/custom.xml`; the part's
  content type and the package relationship are added when missing.
- **OpenDocument** (odt/ods/odp): `meta:user-defined` in `meta.xml`.

Only a copy is changed - the stored version stays as it is, so checksums,
signatures and archive copies don't move. A signed package is delivered
unchanged (any change would break its signature), and so is anything this
module can't read safely: the input is a user's file, so XML goes through
defusedxml, members are size-limited, and every failure means "deliver the
original" rather than an error.

`read` returns a file's custom properties (for the direction file → DMS,
P108-S7b).
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

from defusedxml import ElementTree as SafeET

# Limits for rewriting a package in memory.
MAX_PACKAGE_UNCOMPRESSED = 200 * 1024 * 1024
MAX_XML_MEMBER = 4 * 1024 * 1024
MAX_VALUE_LENGTH = 255
DEFAULT_PREFIX = "OGDoc."

OOXML_TYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
ODF_TYPES = {
    "application/vnd.oasis.opendocument.text",
    "application/vnd.oasis.opendocument.spreadsheet",
    "application/vnd.oasis.opendocument.presentation",
}

# The system fields a type can write, with their default property name.
SYSTEM_FIELDS = {
    "title": "Titel",
    "kennzeichen": "Kennzeichen",
    "aktenzeichen": "Aktenzeichen",
    "vorgangsnummer": "Vorgangsnummer",
    "version": "Version",
    "author": "Autor",
    "status": "Status",
}
ATTRIBUTE_PREFIX = "attr:"

_CUSTOM_PART = "docProps/custom.xml"
_CUSTOM_CT = "application/vnd.openxmlformats-officedocument.custom-properties+xml"
_CUSTOM_REL = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties"
)
_CP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
_VT_NS = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
_FMTID = "{D5CDD505-2E9C-101B-9397-08002B2CF9AE}"
_RELS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

_ODF_NS = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "meta": "urn:oasis:names:tc:opendocument:xmlns:meta:1.0",
    "dc": "http://purl.org/dc/elements/1.1/",
    "xlink": "http://www.w3.org/1999/xlink",
    "ooo": "http://openoffice.org/2004/office",
    "grddl": "http://www.w3.org/2003/g/data-view#",
    "manifest": "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0",
}
for _prefix, _uri in {**_ODF_NS, "vt": _VT_NS}.items():
    ET.register_namespace(_prefix, _uri)

# XML 1.0 forbids most control characters.
_INVALID_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


class Unchanged(Exception):  # noqa: N818 - a reason, not an error
    """The file is delivered as stored; the message says why."""


@dataclass(frozen=True)
class Entry:
    field: str
    name: str


def entries(config: list[dict]) -> list[Entry]:
    """The type's `office_properties` with their property names: the
    configured `property`, else `OGDoc.<label>` (`OGDoc.<attribute>`)."""
    result = []
    for item in config or []:
        field = item.get("field") or ""
        name = (item.get("property") or "").strip()
        if not name:
            if field.startswith(ATTRIBUTE_PREFIX):
                name = DEFAULT_PREFIX + field[len(ATTRIBUTE_PREFIX) :]
            else:
                name = DEFAULT_PREFIX + SYSTEM_FIELDS.get(field, field)
        result.append(Entry(field=field, name=name))
    return result


def clean(value: object) -> str:
    text = _INVALID_XML.sub("", "" if value is None else str(value))
    return text[:MAX_VALUE_LENGTH]


def kind_of(content_type: str | None) -> str | None:
    base = (content_type or "").split(";", 1)[0].strip().lower()
    if base in OOXML_TYPES:
        return "ooxml"
    if base in ODF_TYPES:
        return "odf"
    return None


_GENERIC_TYPES = {"", "application/zip", "application/x-zip-compressed", "application/octet-stream"}
_OOXML_MAIN = ("word/", "xl/", "ppt/")


def detect(data: bytes, content_type: str | None) -> str | None:
    """`ooxml`, `odf` or None: by the content type, and for a generic zip
    type (libmagic doesn't recognise every Office package) by its layout."""
    kind = kind_of(content_type)
    if kind is not None:
        return kind
    if (content_type or "").split(";", 1)[0].strip().lower() not in _GENERIC_TYPES:
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            if "[Content_Types].xml" in names and any(n.startswith(_OOXML_MAIN) for n in names):
                return "ooxml"
            if "mimetype" in names and archive.getinfo("mimetype").file_size < 100:
                mimetype = archive.read("mimetype").decode("ascii", "replace").strip()
                return "odf" if mimetype in ODF_TYPES else None
    except (zipfile.BadZipFile, ValueError, KeyError):
        return None
    return None


def _open(data: bytes) -> zipfile.ZipFile:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError) as exc:
        raise Unchanged("kein lesbares Paket") from exc
    total = sum(info.file_size for info in archive.infolist())
    if total > MAX_PACKAGE_UNCOMPRESSED:
        raise Unchanged("Paket zu groß")
    return archive


def _member(archive: zipfile.ZipFile, name: str) -> bytes | None:
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XML_MEMBER:
        raise Unchanged(f"{name} zu groß")
    return archive.read(info)


def signed(archive: zipfile.ZipFile, kind: str) -> bool:
    names = archive.namelist()
    if kind == "ooxml":
        return any(n.startswith("_xmlsignatures/") for n in names)
    return any(
        n in ("META-INF/documentsignatures.xml", "META-INF/macrosignatures.xml") for n in names
    )


def _rewrite(archive: zipfile.ZipFile, replaced: dict[str, bytes]) -> bytes:
    """The package with some members replaced or added, every other member
    kept with its order and compression (ODF's `mimetype` stays first and
    stored)."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        seen = set()
        for info in archive.infolist():
            data = replaced.get(info.filename)
            if data is None:
                data = archive.read(info)
            seen.add(info.filename)
            target.writestr(info, data, compress_type=info.compress_type)
        for name, data in replaced.items():
            if name not in seen:
                target.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()


# --- Office Open XML -----------------------------------------------------------------


def _custom_target(rels: bytes | None) -> str | None:
    """The custom-properties part the package relationships point at."""
    if rels is None:
        return None
    root = SafeET.fromstring(rels)
    for rel in root.iter(f"{{{_RELS_NS}}}Relationship"):
        if rel.get("Type") == _CUSTOM_REL:
            return (rel.get("Target") or "").lstrip("/")
    return None


def _ooxml_custom(xml: bytes | None) -> list[tuple[str, ET.Element]]:
    """The existing custom properties: (name, value element)."""
    if xml is None:
        return []
    root = SafeET.fromstring(xml)
    result = []
    for prop in root.findall(f"{{{_CP_NS}}}property"):
        children = list(prop)
        if prop.get("name") and children:
            result.append((prop.get("name"), children[0]))
    return result


def _write_ooxml(archive: zipfile.ZipFile, values: dict[str, str]) -> bytes:
    rels = _member(archive, "_rels/.rels")
    if rels is None:
        raise Unchanged("keine Paketbeziehungen")
    part = _custom_target(rels)
    replaced: dict[str, bytes] = {}
    if part is None:
        part = _CUSTOM_PART
        text = rels.decode("utf-8")
        ids = set(re.findall(r'Id="([^"]+)"', text))
        rel_id = next(f"rIdOGDoc{n}" for n in range(1, 1000) if f"rIdOGDoc{n}" not in ids)
        relation = f'<Relationship Id="{rel_id}" Type="{_CUSTOM_REL}" Target="{_CUSTOM_PART}"/>'
        if "</Relationships>" not in text:
            raise Unchanged("Paketbeziehungen unlesbar")
        replaced["_rels/.rels"] = text.replace(
            "</Relationships>", relation + "</Relationships>", 1
        ).encode()
    types = _member(archive, "[Content_Types].xml")
    if types is None:
        raise Unchanged("keine Inhaltstypen")
    SafeET.fromstring(types)  # must be well-formed
    types_text = types.decode("utf-8")
    if f'PartName="/{part}"' not in types_text:
        override = f'<Override PartName="/{part}" ContentType="{_CUSTOM_CT}"/>'
        if "</Types>" not in types_text:
            raise Unchanged("Inhaltstypen unlesbar")
        replaced["[Content_Types].xml"] = types_text.replace(
            "</Types>", override + "</Types>", 1
        ).encode()

    kept = [
        (name, value) for name, value in _ooxml_custom(_member(archive, part)) if name not in values
    ]
    items = []
    pid = 2
    for name, value in kept:
        items.append(
            f'<property fmtid="{_FMTID}" pid="{pid}" name={quoteattr(name)}>'
            f"{ET.tostring(value, encoding='unicode')}</property>"
        )
        pid += 1
    for name, value in values.items():
        items.append(
            f'<property fmtid="{_FMTID}" pid="{pid}" name={quoteattr(name)}>'
            f"<vt:lpwstr>{escape(value)}</vt:lpwstr></property>"
        )
        pid += 1
    replaced[part] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<Properties xmlns="{_CP_NS}" xmlns:vt="{_VT_NS}">{"".join(items)}</Properties>'
    ).encode()
    return _rewrite(archive, replaced)


def _read_ooxml(archive: zipfile.ZipFile) -> dict[str, str]:
    part = _custom_target(_member(archive, "_rels/.rels")) or _CUSTOM_PART
    return {
        name: (value.text or "")
        for name, value in _ooxml_custom(_member(archive, part))
        if len(value) == 0
    }


# --- OpenDocument --------------------------------------------------------------------


def _q(prefix: str, local: str) -> str:
    return f"{{{_ODF_NS[prefix]}}}{local}"


def _write_odf(archive: zipfile.ZipFile, values: dict[str, str]) -> bytes:
    meta = _member(archive, "meta.xml")
    replaced: dict[str, bytes] = {}
    if meta is None:
        root = ET.Element(_q("office", "document-meta"), {_q("office", "version"): "1.2"})
        manifest = _member(archive, "META-INF/manifest.xml")
        if manifest is None:
            raise Unchanged("kein Manifest")
        text = manifest.decode("utf-8")
        if "meta.xml" not in text:
            prefix = "manifest:" if "manifest:file-entry" in text else ""
            entry = (
                f'<{prefix}file-entry {prefix}full-path="meta.xml" {prefix}media-type="text/xml"/>'
            )
            closing = f"</{prefix}manifest>"
            if closing not in text:
                raise Unchanged("Manifest unlesbar")
            replaced["META-INF/manifest.xml"] = text.replace(closing, entry + closing, 1).encode()
    else:
        root = SafeET.fromstring(meta)
    office_meta = root.find(_q("office", "meta"))
    if office_meta is None:
        office_meta = ET.SubElement(root, _q("office", "meta"))
    for element in list(office_meta.findall(_q("meta", "user-defined"))):
        if element.get(_q("meta", "name")) in values:
            office_meta.remove(element)
    for name, value in values.items():
        element = ET.SubElement(
            office_meta,
            _q("meta", "user-defined"),
            {_q("meta", "name"): name, _q("meta", "value-type"): "string"},
        )
        element.text = value
    replaced["meta.xml"] = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(
        root, encoding="utf-8", xml_declaration=False
    )
    return _rewrite(archive, replaced)


def _read_odf(archive: zipfile.ZipFile) -> dict[str, str]:
    meta = _member(archive, "meta.xml")
    if meta is None:
        return {}
    root = SafeET.fromstring(meta)
    return {
        element.get(_q("meta", "name")): element.text or ""
        for element in root.iter(_q("meta", "user-defined"))
        if element.get(_q("meta", "name"))
    }


# --- entry points --------------------------------------------------------------------


def write(data: bytes, content_type: str | None, values: dict[str, str]) -> bytes:
    """The file with these custom properties set (others kept). Raises
    `Unchanged` with the reason when the original must be delivered."""
    kind = detect(data, content_type)
    if kind is None:
        raise Unchanged("kein Office-Format")
    if not values:
        raise Unchanged("keine Eigenschaften konfiguriert")
    values = {clean(name): clean(value) for name, value in values.items()}
    with _open(data) as archive:
        if signed(archive, kind):
            raise Unchanged("signiert")
        try:
            return _write_ooxml(archive, values) if kind == "ooxml" else _write_odf(archive, values)
        except Unchanged:
            raise
        except Exception as exc:  # noqa: BLE001 - a broken file goes out as it is
            raise Unchanged("nicht lesbar") from exc


def read(data: bytes, content_type: str | None) -> dict[str, str]:
    """A file's custom properties (string values); empty when it has none or
    can't be read."""
    kind = detect(data, content_type)
    if kind is None:
        return {}
    try:
        with _open(data) as archive:
            return _read_ooxml(archive) if kind == "ooxml" else _read_odf(archive)
    except Exception:  # noqa: BLE001 - nothing to read
        return {}


# --- file → DMS (P108-S7b) -----------------------------------------------------------

_TRUE = {"ja", "true", "wahr", "1", "yes"}
_FALSE = {"nein", "false", "falsch", "0", "no"}
_GERMAN_DATE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LIST_SEPARATOR = "; "


def _parse(definition: dict, raw: str, labels: dict[str, str]):
    """A file value as the attribute's value, or None when it can't be one
    (then it is left out of the proposal - the check-in never fails)."""
    text = raw.strip()
    kind = definition.get("type") or "string"
    if kind == "boolean":
        lowered = text.casefold()
        return True if lowered in _TRUE else False if lowered in _FALSE else None
    if kind == "choice":
        by_label = {label.casefold(): key for key, label in labels.items()}

        def key_of(part: str) -> str | None:
            part = part.strip()
            return part if part in labels else by_label.get(part.casefold())

        if definition.get("multiple"):
            keys = [key_of(p) for p in text.split(LIST_SEPARATOR.strip()) if p.strip()]
            return None if any(k is None for k in keys) else keys
        return key_of(text) if text else ""
    if kind in ("integer", "decimal"):
        if not text:
            return ""
        try:
            number = float(text.replace(",", "."))
        except ValueError:
            return None
        if kind == "integer":
            return str(int(number)) if number == int(number) else None
        return text.replace(",", ".")
    if kind == "date":
        if not text or _ISO_DATE.match(text):
            return text
        match = _GERMAN_DATE.match(text)
        if match:
            day, month, year = match.groups()
            return f"{year}-{int(month):02d}-{int(day):02d}"
        return None
    if kind in ("string", "text", "reference"):
        return text
    return None  # contact and other kinds aren't taken from a file


def _same(definition: dict, current, proposed) -> bool:
    if current in (None, "", []) and proposed in (None, "", []):
        return True
    kind = definition.get("type") or "string"
    if kind in ("integer", "decimal"):
        try:
            return float(str(current).replace(",", ".")) == float(str(proposed))
        except (TypeError, ValueError):
            return False
    if isinstance(current, list) or isinstance(proposed, list):
        return list(current or []) == list(proposed or [])
    return str(current if current is not None else "") == str(proposed)


def proposal(
    config: list[dict],
    attributes: list[dict],
    current: dict,
    file_values: dict[str, str],
    labels: dict[str, dict[str, str]],
    texts: dict[str, str],
) -> list[dict]:
    """The attributes a checked-in file says differently: one change per
    configured `attr:` property found in the file whose value differs.
    System fields (title, Kennzeichen, …) are never taken from a file; nor
    are computed or contact attributes, or a value that doesn't fit.
    `labels`: per choice value list, key → label; `texts`: the current
    values as written (labels, names)."""
    definitions = {a.get("name"): a for a in attributes}
    changes = []
    for entry in entries(config):
        if not entry.field.startswith(ATTRIBUTE_PREFIX) or entry.name not in file_values:
            continue
        name = entry.field[len(ATTRIBUTE_PREFIX) :]
        definition = definitions.get(name)
        if definition is None or name == "Kennzeichen" or "computed" in definition:
            continue
        proposed = _parse(
            definition, file_values[entry.name], labels.get(definition.get("value_list") or "", {})
        )
        if proposed is None or _same(definition, current.get(name), proposed):
            continue
        changes.append(
            {
                "attribute": name,
                "current": current.get(name),
                "proposed": proposed,
                "current_text": texts.get(name, ""),
                "proposed_text": clean(file_values[entry.name]),
            }
        )
    return changes
