"""Building xdomea messages (P105-S13, ADR 0285) - the Abgabe (0401-0403)
and the Aussonderung (0501-0507), in xdomea 4.0.0 and 3.1.0.

One data model for both versions: an `Envelope` (version, process id,
sender and recipient) and `Sgo` records (Akte, Teilakte, Vorgang,
Teilvorgang, Dokument) with metadata, Aussonderung metadata and versions.
What differs between the versions stays in here:

- 4.0.0 has a `nachrichtenkopf` (`leser`/`autor`) and product attributes on
  the root; 3.1.0 a `Kopf` (`Absender`/`Empfaenger`, `SendendesSystem`) that
  also carries the confirmation flags;
- 4.0.0 names an id `xdomeaUUID`, wraps documents in
  `DokumentOderDokumentMitSchriftstueck`, needs `Kontextobjekt` on an
  Aussonderung's Akte/Vorgang and calls the archive metadata
  `Aussonderungsmetadaten`; 3.1.0 says `ID`, nests `Dokument` directly and
  calls them `ArchivspezifischeMetadaten`;
- 3.1.0 allows a `Dokument` as a top-level `Schriftgutobjekt` of 0501/0503,
  4.0.0 doesn't: there a document goes into a context `Vorgang`
  (`context_vorgang`);
- a 4.0.0 answer names the message it answers (`UUIDUrsprungsnachricht`);
  a 3.1.0 answer only shares the `ProzessID`.

Every builder validates its output against the schema of its version and
raises `ValidationError` if it doesn't fit. 3.0.0 is read, never built (it
has expired at KoSIT)."""

from __future__ import annotations

import mimetypes
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from lxml import etree

from dms_xdomea.schema import validate as validate_message

BUILD_VERSIONS = ("3.1.0", "4.0.0")
CODES = {
    "0401": "Abgabe.Abgabe.0401",
    "0402": "Abgabe.ImportBestaetigen.0402",
    "0403": "Abgabe.EmpfangBestaetigen.0403",
    "0501": "Aussonderung.Anbieteverzeichnis.0501",
    "0502": "Aussonderung.Bewertungsverzeichnis.0502",
    "0503": "Aussonderung.Aussonderung.0503",
    "0504": "Aussonderung.AnbietungEmpfangBestaetigen.0504",
    "0505": "Aussonderung.BewertungEmpfangBestaetigen.0505",
    "0506": "Aussonderung.AussonderungImportBestaetigen.0506",
    "0507": "Aussonderung.AussonderungEmpfangBestaetigen.0507",
    # P109-S6b: the Aktenplan family (built in `aktenplan.py`).
    "0301": "Aktenplan.Aktenplan.0301",
    "0302": "Aktenplan.EmpfangBestaetigen.0302",
}
RECEIPTS = ("0403", "0504", "0505", "0507")
# The codelist aussonderungsart 1.0 (enumerated in both schemas):
# A archivwürdig, B (noch) zu bewerten, V vernichten.
AUSSONDERUNGSARTEN = ("A", "B", "V")
_MESSAGE_TYPE_LIST = "urn:xoev-de:xdomea:codeliste:nachrichtentyp"
_MESSAGE_TYPE_LIST_VERSION = {"3.1.0": "2.0", "4.0.0": "3.0"}
_AUSSONDERUNGSART_LIST = "urn:xoev-de:xdomea:codeliste:aussonderungsart"
_BEWERTUNGSVORSCHLAG_LIST = "urn:xoev-de:xdomea:codeliste:bewertungsvorschlag"
# 3.1.0 fixes the codelist bewertungsvorschlag at 1.0 (A, V); 4.0.0 refers
# to it externally and wants the version stated - 1.0, with the same values.
_BEWERTUNGSVORSCHLAG_LIST_VERSION = "1.0"
BEWERTUNGSVORSCHLAEGE = ("A", "V")
_FORMAT_LIST_VERSION = "1.0"

# The codelist dateiformat 1.0 (KoSIT xrepository) for the content types OG
# Doc produces; everything else is „100 Sonstiges" with the media type as
# `SonstigerName` (moved from archival-service, P71-S4).
FORMAT_CODES: dict[str, tuple[str, str]] = {
    "application/pdf": ("018", "pdf - Portable Document Format"),
    "application/msword": ("003", "doc - Microsoft Word for Windows Document"),
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": (
        "035",
        "docx - Office Open XML Text",
    ),
    "application/vnd.ms-excel": ("028", "xls - Binary Interchange File Format (BIFF) Worksheet"),
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": (
        "036",
        "xlsx - Office Open XML Spreadsheet",
    ),
    "application/vnd.ms-powerpoint": ("020", "ppt - Microsoft PowerPoint"),
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": (
        "037",
        "pptx - Office Open XML Presentation",
    ),
    "application/vnd.oasis.opendocument.text": ("015", "odt - OpenDocument Text Format"),
    "application/vnd.oasis.opendocument.spreadsheet": (
        "014",
        "ods - OpenDocument Spreadsheet Format",
    ),
    "application/vnd.oasis.opendocument.presentation": (
        "013",
        "odp - OpenDocument Presentation Format",
    ),
    "text/plain": ("045", "txt - Unicode Text File"),
    "text/csv": ("002", "csv - Comma Separated Values"),
    "text/html": ("008", "html - Hypertext Markup Language"),
    "application/xml": ("030", "xml - eXtensible Markup Language"),
    "text/xml": ("030", "xml - eXtensible Markup Language"),
    "image/jpeg": ("010", "jpeg - JPEG File Interchange Format"),
    "image/png": ("019", "png - Portable Network Graphics"),
    "image/tiff": ("024", "tiff - Tagged Image File Format"),
    "image/bmp": ("001", "bmp - Windows Bitmap"),
    "application/rtf": ("022", "rtf - Rich Text Format"),
    "text/rtf": ("022", "rtf - Rich Text Format"),
}
FORMAT_FALLBACK = ("100", "Sonstiges")

_UUID_NAMESPACE = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")  # uuid.NAMESPACE_DNS


def format_code(content_type: str | None) -> tuple[str, str]:
    """`(code, name)` of the codelist dateiformat for a media type."""
    if content_type is None:
        return FORMAT_FALLBACK
    return FORMAT_CODES.get(content_type, FORMAT_FALLBACK)


def deterministic_uuid(*parts: str) -> str:
    """A UUID that stays the same for the same object (`uuid5`), so a
    rebuilt message names an object as before and the archive's answer can
    be matched to it."""
    return str(uuid.uuid5(_UUID_NAMESPACE, ":".join(("dms", *parts))))


def package_filename(object_id: str, version_number: str | int, content_type: str | None) -> str:
    """A `Dateiname` as the schema wants it: a UUID first, then the
    extension (deterministic per document version)."""
    file_uuid = deterministic_uuid(object_id, str(version_number), "primaerdokument")
    return f"{file_uuid}{mimetypes.guess_extension(content_type or '') or ''}"


@dataclass
class Party:
    """An authority or archive in the header: `Name` and an optional short
    name (`Kurzbezeichnung`)."""

    name: str
    short_name: str | None = None


@dataclass
class Envelope:
    """What every message carries: the version, the process (shared by all
    messages of one Abgabe or Aussonderung), sender and recipient."""

    version: str
    process_id: str
    sender: Party
    recipient: Party
    message_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    created: datetime = field(default_factory=lambda: datetime.now(UTC))
    product: str = "OG Doc"
    vendor: str = "OG Doc"
    product_version: str | None = None


@dataclass
class FileVersion:
    """One version of a document and its file in the package."""

    nummer: str
    dateiname: str
    original_name: str | None = None
    content_type: str | None = None
    created_by: str | None = None
    created_at: datetime | str | None = None


# Kommunikationskanal (XÖV codelist urn:de:xoev:codeliste:erreichbarkeit,
# version 3): 01 E-Mail, 02 Telefon Festnetz, 03 Telefon mobil, 04 Fax,
# 05 Instant Messenger, 06 Pager, 07 Sonstiges, 08 De-Mail, 09 Web.
# P108-S6b (ADR 0292): `Medium` in `AllgemeineMetadaten` (3.1.0 and 4.0.0,
# codelist version 1.0); OG Doc's media by their codes.
MEDIUM_LIST = "urn:xoev-de:xdomea:codeliste:medium"
MEDIUM_LIST_VERSION = "1.0"
MEDIUM_CODES = {"electronic": "001", "hybrid": "002", "paper": "003"}
MEDIUM_BY_CODE = {code: medium for medium, code in MEDIUM_CODES.items()}

ERREICHBARKEIT_LIST = "urn:de:xoev:codeliste:erreichbarkeit"
ERREICHBARKEIT_LIST_VERSION = "3"


@dataclass
class Anschrift:
    strasse: str = ""
    hausnummer: str = ""
    postfach: str = ""
    postleitzahl: str = ""
    ort: str = ""
    zusatz: str = ""


@dataclass
class Kontakt:
    """A Geschäftsprozessbeteiligter (`KontaktType`, P108-S5b, ADR 0292): a
    person (Ansprechpartner) and/or an institution, with addresses,
    `erreichbarkeiten` as `(kanal code, kennung)` and a free `rolle`
    („Absender", „Empfänger", „Beteiligter: Antragsteller"). Written for
    xdomea 4.0.0 on Akte, Vorgang (`Kontakt`) and Dokument
    (`WeitererKontakt`)."""

    rolle: str = ""
    institution: str = ""
    organisationseinheit: str = ""
    anrede: str = ""
    titel: str = ""
    familienname: str = ""
    vorname: str = ""
    taetigkeit: str = ""
    anschriften: list[Anschrift] = field(default_factory=list)
    erreichbarkeiten: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Sgo:
    """A Schriftgutobjekt: `kind` is Akte, Teilakte, Vorgang, Teilvorgang
    or Dokument. Retention and Aussonderung metadata matter for the
    Aussonderung (and travel with an Abgabe, 4.0.0's Akte)."""

    kind: str
    uuid: str
    betreff: str | None = None
    kennzeichen: str | None = None
    typ: str | None = None
    beginn: date | None = None
    ende: date | None = None
    # 4.0.0: an object sent only for context (not itself offered or handed
    # over), e.g. the folder around a single due document.
    kontext: bool = False
    aufbewahrung_jahre: int | None = None
    unbefristet: bool = False
    aufbewahrungsende: date | None = None
    aussonderungsart: str | None = None
    bewertungsvorschlag: str | None = None
    versions: list[FileVersion] = field(default_factory=list)
    children: list[Sgo] = field(default_factory=list)
    # P108-S5b: the record's contacts (xdomea 4.0.0 only).
    kontakte: list[Kontakt] = field(default_factory=list)
    # P108-S6b: `electronic`, `hybrid` or `paper` (`Medium`), and where a
    # file's paper lies (`Standort`, on an Akte only).
    medium: str | None = None
    standort: str | None = None
    # P109-S6 (ADR 0293): the Aktenplan unit the record stands at, as
    # (Kennzeichen, Inhaltsangabe) - `Aktenplaneinheit` in `AllgemeineMetadaten`.
    aktenplaneinheit: tuple[str, str] | None = None

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()


@dataclass
class ItemResult:
    """One object's result in an import confirmation (0402, 0506)."""

    uuid: str
    ok: bool
    errors: list[str] = field(default_factory=list)
    # 0506: the archive's reference for an object it kept.
    archivkennung: str | None = None


def context_vorgang(container_uuid: str, betreff: str | None, documents: list[Sgo]) -> Sgo:
    """4.0.0 has no top-level `Dokument` in 0501/0503: single documents go
    into a `Vorgang` that stands for their folder, marked as context."""
    return Sgo(
        kind="Vorgang", uuid=container_uuid, betreff=betreff, kontext=True, children=documents
    )


class _Writer:
    def __init__(self, envelope: Envelope, code: str) -> None:
        if envelope.version not in BUILD_VERSIONS:
            raise ValueError(f"xdomea {envelope.version} wird nicht erzeugt (nur {BUILD_VERSIONS})")
        self.env = envelope
        self.code = code
        self.v4 = envelope.version == "4.0.0"
        self.ns = f"urn:xoev-de:xdomea:schema:{envelope.version}"
        self.aussonderung = code.startswith("05")

    def q(self, name: str) -> str:
        return f"{{{self.ns}}}{name}"

    def sub(self, parent, name, text=None, *, qualified=True):
        el = etree.SubElement(parent, self.q(name) if qualified else name)
        if text is not None:
            el.text = text
        return el

    # --- header ------------------------------------------------------------

    def root(self) -> etree._Element:
        root = etree.Element(self.q(CODES[self.code]), nsmap={"xdomea": self.ns})
        if self.v4:
            root.set("produkt", self.env.product)
            root.set("produkthersteller", self.env.vendor)
            if self.env.product_version:
                root.set("produktversion", self.env.product_version)
            root.set("standard", "xdomea")
            root.set("version", self.env.version)
        return root

    def _party(self, parent, name, party: Party):
        contact = self.sub(parent, name)
        inst = self.sub(contact, "NameInstitution" if self.v4 else "Institution")
        self.sub(inst, "Name", party.name)
        if party.short_name:
            self.sub(inst, "Kurzbezeichnung", party.short_name)

    def _created(self) -> str:
        moment = self.env.created.astimezone(UTC)
        if self.v4:
            return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"
        return moment.strftime("%Y-%m-%dT%H:%M:%S")

    def header(self, root, flags: dict[str, bool]):
        """The header plus the confirmation flags the message type wants
        (`Importbestaetigung`, `RueckmeldungArchivkennung`,
        `Empfangsbestaetigung`), in schema order."""
        if self.v4:
            kopf = self.sub(root, "nachrichtenkopf")
            ident = self.sub(kopf, "identifikation.nachricht")
            self.sub(ident, "nachrichtenUUID", self.env.message_id, qualified=False)
            kind = self.sub(ident, "nachrichtentyp", qualified=False)
            kind.set("listURI", _MESSAGE_TYPE_LIST)
            kind.set("listVersionID", _MESSAGE_TYPE_LIST_VERSION["4.0.0"])
            self.sub(kind, "code", self.code, qualified=False)
            self.sub(ident, "erstellungszeitpunkt", self._created(), qualified=False)
            self._party(kopf, "leser", self.env.recipient)
            self._party(kopf, "autor", self.env.sender)
            self.sub(kopf, "ProzessID", self.env.process_id)
            for name, value in flags.items():
                self.sub(root, name, "1" if value else "0")
        else:
            kopf = self.sub(root, "Kopf")
            self.sub(kopf, "ProzessID", self.env.process_id)
            kind = self.sub(kopf, "Nachrichtentyp")
            kind.set("listURI", _MESSAGE_TYPE_LIST)
            kind.set("listVersionID", _MESSAGE_TYPE_LIST_VERSION["3.1.0"])
            self.sub(kind, "code", self.code, qualified=False)
            self.sub(kopf, "Erstellungszeitpunkt", self._created())
            self._party(kopf, "Absender", self.env.sender)
            self._party(kopf, "Empfaenger", self.env.recipient)
            system = self.sub(kopf, "SendendesSystem")
            self.sub(system, "Produktname", self.env.product)
            if self.env.product_version:
                self.sub(system, "Version", self.env.product_version)
            for name, value in flags.items():
                self.sub(kopf, name, "1" if value else "0")

    def origin(self, root, origin_id: str | None):
        """4.0.0 answers name the message they answer."""
        if self.v4:
            if not origin_id:
                raise ValueError("xdomea 4.0.0: die beantwortete Nachricht (UUID) fehlt")
            self.sub(root, "UUIDUrsprungsnachricht", origin_id)

    def counters(self, root):
        if self.v4:
            self.sub(root, "LfdNrNachrichtProTyp", "1")
            self.sub(root, "GesamtanzahlNachrichtenProTyp", "1")

    # --- records -------------------------------------------------------------

    def identification(self, parent, record: Sgo):
        ident = self.sub(parent, "Identifikation")
        self.sub(ident, "xdomeaUUID" if self.v4 else "ID", record.uuid)

    def general(self, parent, record: Sgo):
        if record.betreff or record.kennzeichen or record.medium or record.aktenplaneinheit:
            meta = self.sub(parent, "AllgemeineMetadaten")
            if record.betreff:
                self.sub(meta, "Betreff", record.betreff)
            if record.kennzeichen:
                self.sub(meta, "Kennzeichen", record.kennzeichen)
            if record.medium:
                if record.medium not in MEDIUM_CODES:
                    raise ValueError(
                        f"Medium {record.medium!r}: erlaubt sind {sorted(MEDIUM_CODES)}"
                    )
                self._code(
                    meta,
                    "Medium",
                    MEDIUM_CODES[record.medium],
                    MEDIUM_LIST,
                    MEDIUM_LIST_VERSION,
                )
            if record.aktenplaneinheit:
                kennzeichen, inhalt = record.aktenplaneinheit
                unit = self.sub(meta, "Aktenplaneinheit")
                self.sub(unit, "Kennzeichen", kennzeichen)
                if inhalt:
                    self.sub(unit, "Inhaltsangabe", inhalt)

    def _code(self, parent, name, code, list_uri, list_version=None):
        el = self.sub(parent, name)
        el.set("listURI", list_uri)
        if list_version:
            el.set("listVersionID", list_version)
        self.sub(el, "code", code, qualified=False)

    def archive_metadata(self, parent, record: Sgo):
        """`Aussonderungsmetadaten` (4.0.0) / `ArchivspezifischeMetadaten`
        (3.1.0): retention, the Aussonderungsart, the evaluation proposal."""
        has_any = (
            record.aufbewahrung_jahre is not None
            or record.unbefristet
            or record.aussonderungsart
            or record.bewertungsvorschlag
            or record.aufbewahrungsende
        )
        if not has_any:
            return
        meta = self.sub(
            parent, "Aussonderungsmetadaten" if self.v4 else "ArchivspezifischeMetadaten"
        )
        if record.unbefristet or record.aufbewahrung_jahre is not None:
            duration = self.sub(meta, "Aufbewahrungsdauer")
            if record.unbefristet:
                self.sub(duration, "Unbefristet", "1")
            else:
                self.sub(duration, "AnzahlJahre", str(record.aufbewahrung_jahre))
        if record.aussonderungsart:
            self._aussonderungsart(meta, record.aussonderungsart)
        if record.bewertungsvorschlag:
            if record.bewertungsvorschlag not in BEWERTUNGSVORSCHLAEGE:
                raise ValueError(
                    f"Bewertungsvorschlag {record.bewertungsvorschlag!r}: erlaubt sind "
                    f"{BEWERTUNGSVORSCHLAEGE}"
                )
            self._code(
                meta,
                "Bewertungsvorschlag",
                record.bewertungsvorschlag,
                _BEWERTUNGSVORSCHLAG_LIST,
                _BEWERTUNGSVORSCHLAG_LIST_VERSION,
            )
        if record.aufbewahrungsende:
            self.sub(meta, "Aufbewahrungsende", record.aufbewahrungsende.isoformat())

    def _aussonderungsart(self, parent, code: str):
        if code not in AUSSONDERUNGSARTEN:
            raise ValueError(f"Aussonderungsart {code!r}: erlaubt sind {AUSSONDERUNGSARTEN}")
        outer = self.sub(parent, "Aussonderungsart")
        self._code(outer, "Aussonderungsart", code, _AUSSONDERUNGSART_LIST, "1.0")

    def runtime(self, parent, record: Sgo):
        if record.beginn or record.ende:
            span = self.sub(parent, "Laufzeit")
            if record.beginn:
                self.sub(span, "Beginn", record.beginn.isoformat())
            if record.ende:
                self.sub(span, "Ende", record.ende.isoformat())

    def versions(self, parent, record: Sgo):
        for version in record.versions:
            v = self.sub(parent, "Version")
            self.sub(v, "Nummer", str(version.nummer))
            fmt = self.sub(v, "Format")
            code, name = format_code(version.content_type)
            name_el = self.sub(fmt, "Name")
            name_el.set("listVersionID", _FORMAT_LIST_VERSION)
            self.sub(name_el, "code", code, qualified=False)
            if self.v4:  # 3.1.0's DateiformatCodeType has no `name`
                self.sub(name_el, "name", name, qualified=False)
            if version.content_type:
                self.sub(fmt, "SonstigerName", version.content_type)
            self.sub(fmt, "Version", "unbekannt")
            primary = self.sub(fmt, "Primaerdokument")
            self.sub(primary, "Dateiname", version.dateiname)
            if version.original_name:
                self.sub(primary, "DateinameOriginal", version.original_name)
            if version.created_by:
                self.sub(primary, "Ersteller", version.created_by)
            if version.created_at:
                stamp = version.created_at
                if isinstance(stamp, datetime):
                    stamp = stamp.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")
                self.sub(primary, "DatumUhrzeit", stamp)

    def contacts(self, parent, record: Sgo, element: str):
        """`KontaktType` in its sequence: institution, unit, person, activity,
        addresses, erreichbarkeiten, role. 3.1.0 has no place for them here."""
        if not self.v4:
            return
        for contact in record.kontakte:
            el = self.sub(parent, element)
            if contact.institution:
                self.sub(self.sub(el, "NameInstitution"), "Name", contact.institution)
            if contact.organisationseinheit:
                self.sub(
                    self.sub(el, "NameOrganisationseinheit"), "Name", contact.organisationseinheit
                )
            if contact.familienname or contact.vorname:
                person = self.sub(el, "NameAnsprechpartner")
                if contact.anrede:
                    self.sub(person, "Anrede", contact.anrede)
                if contact.titel:
                    self.sub(person, "Titel", contact.titel)
                if contact.familienname:
                    self.sub(self.sub(person, "Familienname"), "Name", contact.familienname)
                if contact.vorname:
                    self.sub(self.sub(person, "Vorname"), "Name", contact.vorname)
            if contact.taetigkeit:
                self.sub(el, "Taetigkeit", contact.taetigkeit)
            for address in contact.anschriften:
                a = self.sub(el, "Anschrift")
                for name, value in (
                    ("Strasse", address.strasse),
                    ("Hausnummer", address.hausnummer),
                    ("Postfach", address.postfach),
                    ("Postleitzahl", address.postleitzahl),
                    ("Ort", address.ort),
                    ("Zusatz", address.zusatz),
                ):
                    if value:
                        self.sub(a, name, value)
            for code, kennung in contact.erreichbarkeiten:
                reach = self.sub(el, "erreichbarkeit")
                kanal = self.sub(reach, "kanal", qualified=False)
                kanal.set("listURI", ERREICHBARKEIT_LIST)
                kanal.set("listVersionID", ERREICHBARKEIT_LIST_VERSION)
                self.sub(kanal, "code", code, qualified=False)
                self.sub(reach, "kennung", kennung, qualified=False)
            if contact.rolle:
                self.sub(el, "Rolle", contact.rolle)

    def document(self, parent, record: Sgo, *, with_files: bool):
        holder = self.sub(parent, "DokumentOderDokumentMitSchriftstueck") if self.v4 else parent
        el = self.sub(holder, "Dokument")
        self.identification(el, record)
        self.general(el, record)
        if record.typ:
            self.sub(el, "Typ", record.typ)
        self.contacts(el, record, "WeitererKontakt")
        if with_files:
            self.versions(el, record)

    def container(self, parent, record: Sgo, *, with_files: bool):
        if record.kind not in ("Akte", "Teilakte", "Vorgang", "Teilvorgang"):
            raise ValueError(f"Kein Container: {record.kind}")
        el = self.sub(parent, record.kind)
        self.identification(el, record)
        if self.v4 and self.aussonderung:
            self.sub(el, "Kontextobjekt", "1" if record.kontext else "0")
        self.general(el, record)
        if self.aussonderung or (self.v4 and record.kind in ("Akte", "Teilakte")):
            self.archive_metadata(el, record)
        documents = [c for c in record.children if c.kind == "Dokument"]
        if record.kind in ("Akte", "Teilakte"):
            if record.kind == "Akte" and record.standort:
                self.sub(el, "Standort", record.standort)
            if record.typ:
                self.sub(el, "Typ", record.typ)
            self.runtime(el, record)
            vorgaenge = [c for c in record.children if c.kind == "Vorgang"]
            teilakten = [c for c in record.children if c.kind == "Teilakte"]
            if documents or vorgaenge or teilakten:
                body = self.sub(el, "Akteninhalt")
                for doc in documents:
                    self.document(body, doc, with_files=with_files)
                for child in vorgaenge:
                    self.container(body, child, with_files=with_files)
                for child in teilakten:
                    self.container(body, child, with_files=with_files)
            self.contacts(el, record, "Kontakt")
        else:
            if record.typ:
                self.sub(el, "Typ", record.typ)
            self.runtime(el, record)
            for doc in documents:
                self.document(el, doc, with_files=with_files)
            self.contacts(el, record, "Kontakt")
            for child in record.children:
                if child.kind == "Teilvorgang":
                    self.container(el, child, with_files=with_files)

    def objects(self, root, objects: list[Sgo], *, with_files: bool, documents_on_top: bool):
        if not objects:
            raise ValueError("Mindestens ein Schriftgutobjekt ist nötig")
        for record in objects:
            holder = self.sub(root, "Schriftgutobjekt")
            if record.kind == "Dokument":
                if not documents_on_top:
                    raise ValueError(
                        f"xdomea {self.env.version} {self.code}: ein Dokument steht in einem "
                        "Vorgang (context_vorgang), nicht allein"
                    )
                self.document(holder, record, with_files=with_files)
            else:
                self.container(holder, record, with_files=with_files)

    def done(self, root, validate: bool) -> bytes:
        data = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
        if validate:
            validate_message(data, version=self.env.version)
        return data


def anbieteverzeichnis(envelope: Envelope, objects: list[Sgo], *, validate: bool = True) -> bytes:
    """0501, the offer: the objects with their metadata, without files."""
    w = _Writer(envelope, "0501")
    root = w.root()
    w.header(root, {"Empfangsbestaetigung": True})
    w.counters(root)
    w.objects(root, objects, with_files=False, documents_on_top=not w.v4)
    return w.done(root, validate)


def bewertungsverzeichnis(
    envelope: Envelope, origin_id: str | None, evaluations: dict[str, str], *, validate: bool = True
) -> bytes:
    """0502, the archive's evaluation: an Aussonderungsart per offered
    object (A, B or V)."""
    if not evaluations:
        raise ValueError("Mindestens ein bewertetes Objekt ist nötig")
    w = _Writer(envelope, "0502")
    root = w.root()
    w.header(root, {"Empfangsbestaetigung": True})
    w.origin(root, origin_id)
    w.counters(root)
    for object_uuid, code in evaluations.items():
        item = w.sub(root, "BewertetesSGO" if w.v4 else "BewertetesObjekt")
        w.sub(item, "xdomeaUUID" if w.v4 else "ID", object_uuid)
        w._aussonderungsart(item, code)
    return w.done(root, validate)


def aussonderung(
    envelope: Envelope,
    objects: list[Sgo],
    *,
    archivkennung: bool = True,
    empfangsbestaetigung: bool = True,
    validate: bool = True,
) -> bytes:
    """0503, the transfer: the objects the archive keeps, with their files.
    The import confirmation (0506) is mandatory: both schemas fix
    `Importbestaetigung` at 1."""
    w = _Writer(envelope, "0503")
    root = w.root()
    w.header(
        root,
        {
            "Importbestaetigung": True,
            "RueckmeldungArchivkennung": archivkennung,
            "Empfangsbestaetigung": empfangsbestaetigung,
        },
    )
    w.counters(root)
    w.objects(root, objects, with_files=True, documents_on_top=not w.v4)
    return w.done(root, validate)


def abgabe(
    envelope: Envelope,
    objects: list[Sgo],
    *,
    empfangsbestaetigung: bool = True,
    validate: bool = True,
) -> bytes:
    """0401, the Abgabe to another authority, with the files. The import
    confirmation (0402) is mandatory (`Importbestaetigung` fixed at 1)."""
    w = _Writer(envelope, "0401")
    root = w.root()
    w.header(
        root,
        {"Importbestaetigung": True, "Empfangsbestaetigung": empfangsbestaetigung},
    )
    w.counters(root)
    w.objects(root, objects, with_files=True, documents_on_top=True)
    return w.done(root, validate)


def empfangsbestaetigung(
    envelope: Envelope, code: str, origin_id: str | None, *, validate: bool = True
) -> bytes:
    """A receipt: 0403 (Abgabe), 0504 (offer), 0505 (evaluation), 0507
    (transfer)."""
    if code not in RECEIPTS:
        raise ValueError(f"{code} ist keine Empfangsbestätigung ({RECEIPTS})")
    w = _Writer(envelope, code)
    root = w.root()
    w.header(root, {})
    w.origin(root, origin_id)
    w.counters(root)
    return w.done(root, validate)


def importbestaetigung(
    envelope: Envelope,
    code: str,
    origin_id: str | None,
    results: list[ItemResult],
    *,
    validate: bool = True,
) -> bytes:
    """An import confirmation: 0402 (Abgabe) or 0506 (Aussonderung), one
    result per object. 4.0.0 adds an overall result (all objects
    imported)."""
    if code not in ("0402", "0506"):
        raise ValueError(f"{code} ist keine Importbestätigung (0402, 0506)")
    if not results and not envelope.version == "4.0.0":
        raise ValueError("xdomea 3.1.0: mindestens ein Objekt-Ergebnis ist nötig")
    w = _Writer(envelope, code)
    root = w.root()
    w.header(root, {})
    w.origin(root, origin_id)
    w.counters(root)
    item_name = "AusgesondertesSGO" if code == "0506" else "AbgegebenesObjekt"

    def outcome(parent, ok: bool, errors: list[str]):
        w.sub(parent, "Erfolgreich", "1" if ok else "0")
        for error in errors:
            w.sub(parent, "Fehlermeldung", error)

    if w.v4:
        overall = w.sub(root, "ErfolgOderMisserfolg")
        failed = [r for r in results if not r.ok]
        outcome(
            overall, not failed, [f"{len(failed)} Objekt(e) nicht übernommen"] if failed else []
        )
    for result in results:
        item = w.sub(root, item_name)
        if w.v4:
            w.sub(item, "xdomeaUUID", result.uuid)
            outcome(w.sub(item, "ErfolgOderMisserfolg"), result.ok, result.errors)
        else:
            w.sub(item, "IDSGO", result.uuid)
            outcome(item, result.ok, result.errors)
        if code == "0506" and result.archivkennung:
            w.sub(item, "Archivkennung", result.archivkennung)
    return w.done(root, validate)
