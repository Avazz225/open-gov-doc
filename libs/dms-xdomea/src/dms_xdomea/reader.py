"""Reading xdomea messages into a tree of records (P105-S4, ADR 0283).

`read_message` turns an `Abgabe.Abgabe.0401`, `Aussonderung.Aussonderung.
0503` or (since P105-S13) `Aussonderung.Anbieteverzeichnis.0501` message of
xdomea 3.0.0, 3.1.0 or 4.0.0 into records, with the header (`Header`):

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

from dms_xdomea.schema import UnsupportedMessageError, family_of, parse_untrusted, version_of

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
# The archive metadata (4.0.0 / 3.x), read as `Aussonderung.<name>`
# (P105-S13): `Aussonderung.Aussonderungsart`, `.AnzahlJahre`, ...
_ARCHIVE_METADATA = {"Aussonderungsmetadaten", "ArchivspezifischeMetadaten"}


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
    # P108-S5b: `Kontakt` (Akte, Vorgang) and `WeitererKontakt` (Dokument).
    kontakte: list = field(default_factory=list)
    # P108-S6b: `electronic`, `hybrid` or `paper` from `Medium` (None when
    # absent or an unknown code), and an Akte's `Standort`.
    medium: str | None = None
    standort: str | None = None
    # P109-S6: `Aktenplaneinheit` as (Kennzeichen, Inhaltsangabe).
    aktenplaneinheit: tuple[str, str] | None = None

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
class Header:
    """The header of any message, 3.x or 4.0.0 (P105-S13)."""

    code: str | None = None  # 0401, 0502, ...
    process_id: str | None = None
    # 4.0.0 only: the message's own id and, in an answer, the id of the
    # message it answers. A 3.x answer is matched by `process_id` alone.
    message_id: str | None = None
    origin_id: str | None = None
    created: str | None = None
    sender: str | None = None
    recipient: str | None = None


@dataclass
class Message:
    version: str
    message_type: str  # Abgabe.Abgabe.0401, Aussonderung.Aussonderung.0503
    family: str  # abgabe | aussonderung
    records: list[Record] = field(default_factory=list)
    header: Header = field(default_factory=Header)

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
        elif name in _ARCHIVE_METADATA:
            for item in child.iter():
                if item is not child and len(item) == 0 and _text(item):
                    key = _local(item)
                    if key == "code":
                        key = _local(item.getparent())
                    record.metadata[f"Aussonderung.{key}"] = _text(item)
        elif name in _NESTED_METADATA:
            prefix = "" if name == "AllgemeineMetadaten" else f"{name}."
            for item in child:
                if len(item) == 0 and _text(item):
                    record.metadata[f"{prefix}{_local(item)}"] = _text(item)
                elif _local(item) == "Medium":
                    from dms_xdomea.messages import MEDIUM_BY_CODE

                    record.medium = MEDIUM_BY_CODE.get(_text(_child(item, "code")) or "")
                elif _local(item) == "Aktenplaneinheit":
                    kennzeichen = _text(_child(item, "Kennzeichen"))
                    if kennzeichen:
                        record.aktenplaneinheit = (
                            kennzeichen,
                            _text(_child(item, "Inhaltsangabe")) or "",
                        )
        elif len(child) == 0 and _text(child) and name not in ("Nummer",):
            record.metadata[name] = _text(child)
    record.betreff = record.metadata.pop("Betreff", None)
    record.kennzeichen = record.metadata.pop("Kennzeichen", None)
    # Kept as a field too, so an import's attribute rule can still map it.
    record.standort = record.metadata.get("Standort")


def _kontakt(el: etree._Element):
    from dms_xdomea.messages import Anschrift, Kontakt

    def name_of(parent_name: str, *path: str) -> str:
        node = _child(el, parent_name)
        for step in path:
            node = _child(node, step) if node is not None else None
        return _text(node) or ""

    contact = Kontakt(
        rolle=_text(_child(el, "Rolle")) or "",
        institution=name_of("NameInstitution", "Name"),
        organisationseinheit=name_of("NameOrganisationseinheit", "Name"),
        anrede=name_of("NameAnsprechpartner", "Anrede"),
        titel=name_of("NameAnsprechpartner", "Titel"),
        familienname=name_of("NameAnsprechpartner", "Familienname", "Name"),
        vorname=name_of("NameAnsprechpartner", "Vorname", "Name"),
        taetigkeit=_text(_child(el, "Taetigkeit")) or "",
    )
    for child in el:
        name = _local(child)
        if name == "Anschrift":
            contact.anschriften.append(
                Anschrift(
                    strasse=_text(_child(child, "Strasse")) or "",
                    hausnummer=_text(_child(child, "Hausnummer")) or "",
                    postfach=_text(_child(child, "Postfach")) or "",
                    postleitzahl=_text(_child(child, "Postleitzahl")) or "",
                    ort=_text(_child(child, "Ort")) or "",
                    zusatz=_text(_child(child, "Zusatz")) or "",
                )
            )
        elif name == "erreichbarkeit":
            kanal = _child(child, "kanal")
            code = _text(_child(kanal, "code")) if kanal is not None else None
            kennung = _text(_child(child, "kennung"))
            if code and kennung:
                contact.erreichbarkeiten.append((code, kennung))
    return contact


def _record(el: etree._Element, kind: str) -> Record:
    record = Record(kind=kind)
    _metadata(el, record)
    for child in el:
        name = _local(child)
        if name in ("Kontakt", "WeitererKontakt"):
            record.kontakte.append(_kontakt(child))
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


def _party_name(el: etree._Element | None) -> str | None:
    if el is None:
        return None
    for name in ("NameInstitution", "Institution"):
        inst = _child(el, name)
        if inst is not None:
            return _text(_child(inst, "Name")) or _text(_child(inst, "Kurzbezeichnung"))
    return None


def read_header(root: etree._Element) -> Header:
    kopf4 = _child(root, "nachrichtenkopf")
    if kopf4 is not None:
        ident = _child(kopf4, "identifikation.nachricht")
        kind = _child(ident, "nachrichtentyp") if ident is not None else None
        return Header(
            code=_text(_child(kind, "code")) if kind is not None else None,
            process_id=_text(_child(kopf4, "ProzessID")),
            message_id=_text(_child(ident, "nachrichtenUUID")) if ident is not None else None,
            origin_id=_text(_child(root, "UUIDUrsprungsnachricht")),
            created=_text(_child(ident, "erstellungszeitpunkt")) if ident is not None else None,
            sender=_party_name(_child(kopf4, "autor")),
            recipient=_party_name(_child(kopf4, "leser")),
        )
    kopf = _child(root, "Kopf")
    if kopf is None:
        return Header()
    kind = _child(kopf, "Nachrichtentyp")
    return Header(
        code=_text(_child(kind, "code")) if kind is not None else None,
        process_id=_text(_child(kopf, "ProzessID")),
        created=_text(_child(kopf, "Erstellungszeitpunkt")),
        sender=_party_name(_child(kopf, "Absender")),
        recipient=_party_name(_child(kopf, "Empfaenger")),
    )


def read_message(xml_bytes: bytes | etree._Element) -> Message:
    root = parse_untrusted(xml_bytes) if isinstance(xml_bytes, bytes) else xml_bytes
    version = version_of(root)
    message = Message(
        version=version,
        message_type=_local(root),
        family=family_of(root),
        header=read_header(root),
    )
    for el in root.iter():
        if _local(el) == "Schriftgutobjekt":
            message.records += _records(el)
    return message


# --- Answers (P105-S13, ADR 0285) -------------------------------------------


@dataclass
class ItemOutcome:
    uuid: str
    ok: bool
    errors: list[str] = field(default_factory=list)
    archivkennung: str | None = None


@dataclass
class Reply:
    """An answer: a receipt (0403, 0504, 0505, 0507), an evaluation (0502:
    `evaluations`, object id → A/B/V) or an import confirmation (0402,
    0506: `outcomes`, and in 4.0.0 `overall_ok`)."""

    version: str
    message_type: str
    header: Header
    evaluations: dict[str, str] = field(default_factory=dict)
    outcomes: list[ItemOutcome] = field(default_factory=list)
    overall_ok: bool | None = None

    @property
    def code(self) -> str:
        return self.message_type.rsplit(".", 1)[-1]


ANSWER_CODES = ("0402", "0403", "0502", "0504", "0505", "0506", "0507")


def _bool(el: etree._Element | None) -> bool | None:
    text = _text(el)
    return None if text is None else text.casefold() in ("true", "1")


def _outcome(item: etree._Element) -> ItemOutcome:
    object_id = _text(_child(item, "xdomeaUUID")) or _text(_child(item, "IDSGO")) or ""
    detail = _child(item, "ErfolgOderMisserfolg")
    source = detail if detail is not None else item
    errors = [_text(e) for e in source if _local(e) == "Fehlermeldung" and _text(e)]
    return ItemOutcome(
        uuid=object_id,
        ok=bool(_bool(_child(source, "Erfolgreich"))),
        errors=errors,
        archivkennung=_text(_child(item, "Archivkennung")),
    )


def read_reply(xml_bytes: bytes | etree._Element) -> Reply:
    """Reads an answer of 3.x or 4.0.0. Doesn't validate; call
    `schema.validate` first."""
    root = parse_untrusted(xml_bytes) if isinstance(xml_bytes, bytes) else xml_bytes
    version = version_of(root)
    family_of(root)
    message_type = _local(root)
    code = message_type.rsplit(".", 1)[-1]
    if code not in ANSWER_CODES:
        raise UnsupportedMessageError(f"{message_type} ist keine Antwortnachricht")
    reply = Reply(version=version, message_type=message_type, header=read_header(root))
    for child in root:
        name = _local(child)
        if name in ("BewertetesSGO", "BewertetesObjekt"):
            object_id = _text(_child(child, "xdomeaUUID")) or _text(_child(child, "ID"))
            art = _child(child, "Aussonderungsart")
            inner = _child(art, "Aussonderungsart") if art is not None else None
            value = _text(_child(inner, "code")) if inner is not None else None
            if value is None and art is not None:
                value = _text(_child(art, "AussonderungsartKonfigurierbar"))
            if object_id and value:
                reply.evaluations[object_id] = value
        elif name in ("AusgesondertesSGO", "AbgegebenesObjekt"):
            reply.outcomes.append(_outcome(child))
        elif name == "ErfolgOderMisserfolg":
            reply.overall_ok = _bool(_child(child, "Erfolgreich"))
    return reply
