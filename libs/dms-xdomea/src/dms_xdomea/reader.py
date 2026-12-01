"""Reading xdomea messages into a tree of records (P105-S4, ADR 0283).

`read_message` turns an `Abgabe.Abgabe.0401` or `Aussonderung.Aussonderung.
0503` message of xdomea 3.0.0, 3.1.0 or 4.0.0 into records:

- `akte` and `teilakte`, `vorgang` and `teilvorgang`: containers, with their
  metadata and their children in document order;
- `dokument` (and `schriftstueck`, the pages of a `DokumentMitSchriftstueck`,
  and `anlage`, a document's attachment): with every version and, per
  version, the files of its formats.

What differs between the versions is hidden here: 3.x names a record's id
`Identifikation/ID` and nests `Dokument` directly, 4.0.0 says
`Identifikation/xdomeaUUID` and wraps documents in
`DokumentOderDokumentMitSchriftstueck`. An `Akte`'s content may sit in
`Akteninhalt`. Elements the reader doesn't know are skipped.

It does not validate; call `schema.validate` first."""

from __future__ import annotations

import mimetypes
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from lxml import etree

from dms_xdomea.schema import family_of, parse_untrusted, version_of

CONTAINERS = {
    "Akte": "akte",
    "Teilakte": "teilakte",
    "Vorgang": "vorgang",
    "Teilvorgang": "teilvorgang",
}
DOCUMENTS = {"Dokument": "dokument", "Schriftstueck": "schriftstueck", "Anlage": "anlage"}
# Elements that only wrap records.
_TRANSPARENT = {"Akteninhalt", "DokumentOderDokumentMitSchriftstueck"}
# Child elements whose own simple children are metadata too.
_NESTED_METADATA = {"AllgemeineMetadaten", "Laufzeit"}


@dataclass
class FileRef:
    """One format of a version: the file in the package and what is known
    about it."""

    dateiname: str
    original_name: str
    # `SonstigerName` when it is a media type, else guessed from the name.
    content_type: str | None = None
    # `SonstigerName` as written.
    declared_type: str | None = None
    format_code: str | None = None
    created_by: str | None = None
    created_at: str | None = None


@dataclass
class Version:
    nummer: str
    files: list[FileRef] = field(default_factory=list)

    @property
    def primary(self) -> FileRef | None:
        """The version's file: its first format (a later one is usually a
        rendition, a PDF beside the original)."""
        return self.files[0] if self.files else None


@dataclass
class Record:
    kind: str  # akte | teilakte | vorgang | teilvorgang | dokument | schriftstueck | anlage
    uuid: str | None = None
    betreff: str | None = None
    kennzeichen: str | None = None
    # Simple metadata by element name (`Bemerkung`, `Posteingangsdatum`,
    # `Laufzeit.Beginn`, `Typ`, ...).
    metadata: dict[str, str] = field(default_factory=dict)
    versions: list[Version] = field(default_factory=list)
    children: list[Record] = field(default_factory=list)
    # Pages of a `DokumentMitSchriftstueck`: the record is then a container
    # of `schriftstueck` children and has no versions of its own.
    with_pages: bool = False

    @property
    def is_container(self) -> bool:
        return self.kind in CONTAINERS.values()

    @property
    def title(self) -> str:
        return self.betreff or self.kennzeichen or self.uuid or self.kind

    def history(self) -> list[Version]:
        """The versions with a file, oldest first: by `Nummer` where it is a
        number (or dotted numbers), else in document order."""
        with_files = [v for v in self.versions if v.primary is not None]

        def key(entry: tuple[int, Version]) -> tuple:
            index, version = entry
            numbers = tuple(int(n) for n in re.findall(r"\d+", version.nummer or ""))
            return (0, numbers, index) if numbers else (1, (), index)

        return [v for _, v in sorted(enumerate(with_files), key=key)]

    def walk(self) -> Iterator[Record]:
        yield self
        for child in self.children:
            yield from child.walk()


@dataclass
class Message:
    version: str
    message_type: str  # Abgabe.Abgabe.0401, Aussonderung.Aussonderung.0503
    family: str  # abgabe | aussonderung
    records: list[Record] = field(default_factory=list)

    def walk(self) -> Iterator[Record]:
        for record in self.records:
            yield from record.walk()


def _local(el: etree._Element) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def _text(el: etree._Element | None) -> str | None:
    if el is None or el.text is None:
        return None
    text = el.text.strip()
    return text or None


def _child(el: etree._Element, name: str) -> etree._Element | None:
    for child in el:
        if _local(child) == name:
            return child
    return None


def _guess_type(name: str, declared: str | None) -> str | None:
    if declared and "/" in declared:
        return declared
    return mimetypes.guess_type(name)[0]


def _file(format_el: etree._Element) -> FileRef | None:
    primary = _child(format_el, "Primaerdokument")
    dateiname = _text(_child(primary, "Dateiname")) if primary is not None else None
    if not dateiname:
        return None
    original = _text(_child(primary, "DateinameOriginal")) or dateiname
    name_el = _child(format_el, "Name")
    code = None
    if name_el is not None:
        code_el = next((c for c in name_el if _local(c) == "code"), None)
        code = _text(code_el)
    declared = _text(_child(format_el, "SonstigerName"))
    return FileRef(
        dateiname=dateiname,
        original_name=original,
        content_type=_guess_type(original, declared),
        declared_type=declared,
        format_code=code,
        created_by=_text(_child(primary, "Ersteller")),
        created_at=_text(_child(primary, "DatumUhrzeit")),
    )


def _metadata(el: etree._Element, record: Record) -> None:
    for child in el:
        name = _local(child)
        if name == "Identifikation":
            record.uuid = _text(_child(child, "xdomeaUUID")) or _text(_child(child, "ID"))
            number = _text(_child(child, "NummerImUebergeordnetenContainer"))
            if number:
                record.metadata["NummerImUebergeordnetenContainer"] = number
        elif name in _NESTED_METADATA:
            prefix = "" if name == "AllgemeineMetadaten" else f"{name}."
            for item in child:
                if len(item) == 0 and _text(item):
                    record.metadata[f"{prefix}{_local(item)}"] = _text(item)
        elif len(child) == 0 and _text(child) and name not in ("Nummer",):
            record.metadata[name] = _text(child)
    record.betreff = record.metadata.pop("Betreff", None)
    record.kennzeichen = record.metadata.pop("Kennzeichen", None)


def _record(el: etree._Element, kind: str) -> Record:
    record = Record(kind=kind)
    _metadata(el, record)
    for child in el:
        name = _local(child)
        if name == "Version":
            version = Version(nummer=_text(_child(child, "Nummer")) or "")
            for format_el in child:
                if _local(format_el) == "Format":
                    found = _file(format_el)
                    if found is not None:
                        version.files.append(found)
            record.versions.append(version)
    record.children = _records(el, inside_document=kind in DOCUMENTS.values())
    return record


def _records(el: etree._Element, *, inside_document: bool = False) -> list[Record]:
    result: list[Record] = []
    for child in el:
        name = _local(child)
        if name in _TRANSPARENT:
            result += _records(child)
        elif name in CONTAINERS and not inside_document:
            result.append(_record(child, CONTAINERS[name]))
        elif name == "DokumentMitSchriftstueck":
            record = _record(child, "dokument")
            record.with_pages = True
            result.append(record)
        elif name in DOCUMENTS:
            if name == "Schriftstueck" and not inside_document:
                continue
            if name == "Anlage" and not inside_document:
                continue
            result.append(_record(child, DOCUMENTS[name]))
    return result


def read_message(xml_bytes: bytes | etree._Element) -> Message:
    root = parse_untrusted(xml_bytes) if isinstance(xml_bytes, bytes) else xml_bytes
    version = version_of(root)
    message = Message(version=version, message_type=_local(root), family=family_of(root))
    for el in root.iter():
        if _local(el) == "Schriftgutobjekt":
            message.records += _records(el)
    return message
