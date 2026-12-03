"""xdomea FVDaten - Fachverfahrensdaten austauschen (P105-S36, ADR 0287
Decision 7), xdomea 4.0.0.

A Fachverfahren sends requests to the DMS (OG Doc); the DMS answers with
`FVDaten.EmpfangBestaetigen.0629` (receipt, when asked for) and
`FVDaten.ImportBestaetigen.0630` (the outcome per object, with the DMS ids
and return parameters, when asked for). The group has 32 messages,
0601-0632 (codelist nachrichtentyp 3.0); `SUPPORTED` lists those OG Doc
carries out.

- `read_request` validates an incoming message and reads its header flags
  and items (`FvSgo` for 0604/0605, `FvDocumentUpdate` for 0601,
  `FvMetadata` for 0609-0612);
- `build_receipt` / `build_import_confirmation` build the answers;
- `build_request` builds requests (tests, the simulated Fachverfahren).

Codes of the answers come from the codelists `allgemeinerueckmeldung` and
`spezifischefehlermeldung06xx` (KoSIT XRepository, versions in `_LISTS`)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from lxml import etree

from dms_xdomea.reader import Record, Version, _child, _local, _records, _text, read_header
from dms_xdomea.schema import (
    UnsupportedMessageError,
    parse_untrusted,
    validate,
    version_of,
)

VERSION = "4.0.0"
NS = f"urn:xoev-de:xdomea:schema:{VERSION}"
_MESSAGE_TYPE_LIST = ("urn:xoev-de:xdomea:codeliste:nachrichtentyp", "3.0")

MESSAGES: dict[str, str] = {
    "0601": "DokumentAktualisieren",
    "0602": "SGOAnsehen",
    "0603": "SGOBearbeiten",
    "0604": "SGOErstellen",
    "0605": "SGOAblegen",
    "0606": "SGODrucken",
    "0607": "ProtokolleintragErstellen",
    "0608": "SGOSuchen",
    "0609": "MetadatenAnlegen",
    "0610": "MetadatenAktualisieren",
    "0611": "MetadatenAnsehen",
    "0612": "MetadatenLoeschen",
    "0613": "SGOLoeschenMarkieren",
    "0614": "SGOLoeschmarkierungAufheben",
    "0615": "SGOEndgueltigLoeschen",
    "0616": "SGOLoeschstatusAbfragen",
    "0617": "SGOUngueltigKennzeichnen",
    "0618": "DatensatzLoeschen",
    "0619": "BenachrichtigungAbrufen",
    "0620": "VertretungAktivierenOderDeaktivieren",
    "0621": "VertretungsstatusAbfragen",
    "0622": "ZustaendigkeitAendern",
    "0623": "GesamtprotokollAblegen",
    "0624": "SGOZDAVerfuegen",
    "0625": "SystemstatusAbfragen",
    "0626": "KonfigurationsparameterErstellen",
    "0627": "KonfigurationsparameterAktualisieren",
    "0628": "KonfigurationsparameterAbrufen",
    "0629": "EmpfangBestaetigen",
    "0630": "ImportBestaetigen",
    "0631": "PrimaerdokumentExportieren",
    "0632": "SGOZDAAufheben",
}
# What OG Doc carries out (0601/0604/0605/0609-0612 since P105-S36, the
# rest since P105-S37); everything else is answered as unsupported.
SUPPORTED = (
    "0601",
    "0602",
    "0603",
    "0604",
    "0605",
    "0606",
    "0607",
    "0608",
    "0609",
    "0610",
    "0611",
    "0612",
    "0613",
)
# The item element of each supported request.
_ITEMS = {
    "0601": "DokumentZumAktualisieren",
    "0602": "SchriftgutobjektZumAnsehen",
    "0603": "SchriftgutobjektZumBearbeiten",
    "0606": "SchriftgutobjektZumDrucken",
    "0607": "ProtokolleintragZumErstellen",
    "0608": "SchriftgutobjektZumSuchen",
    "0613": "SchriftgutobjektZumLoeschenMarkieren",
    "0604": "SchriftgutobjektZumErstellen",
    "0605": "SchriftgutobjektZumAblegen",
    "0609": "MetadatenZumAnlegen",
    "0610": "MetadatenZumAktualisieren",
    "0611": "MetadatenZumAnsehen",
    "0612": "MetadatenZumLoeschen",
}
# Codelist versions (XRepository, current when vendored).
_LISTS = {
    "allgemeinerueckmeldung": "1.1",
    "spezifischefehlermeldung0601": "1.0",
    "spezifischefehlermeldung0602": "1.0",
    "spezifischefehlermeldung0603": "1.0",
    "spezifischefehlermeldung0606": "1.0",
    "spezifischefehlermeldung0607": "1.0",
    "spezifischefehlermeldung0608": "1.0",
    "spezifischefehlermeldung0613": "1.0",
    "spezifischefehlermeldung0604": "1.0",
    "spezifischefehlermeldung0605": "1.0",
    "spezifischefehlermeldung0609": "1.0",
    "spezifischefehlermeldung0610": "1.0",
    "spezifischefehlermeldung0611": "1.1",
    "spezifischefehlermeldung0612": "1.0",
}

# allgemeinerueckmeldung 1.1 (Fachverfahren → DMS) - the ones OG Doc uses.
OK = "0000000"  # Ausführung wurde erfolgreich beendet.
NO_RIGHTS = "0000004"  # Dem Benutzer bzw. der Rolle fehlen die erforderlichen Rechte.
INVALID_XML = "0000008"  # Die übergebene XML-Struktur entspricht nicht dem Schema.
DUPLICATE = "0000009"  # Die Nachricht ist bereits verarbeitet worden.
BATCH_SHORTER = "0000010"  # Die Stapellänge ist kleiner als die Anzahl der Elemente.
BATCH_LONGER = "0000011"  # Die Stapellänge ist größer als die Anzahl der Elemente.
DIRECTORY_INVALID = "0000016"
URL_INVALID = "0000017"
FILE_NOT_FOUND = "0000018"
UNKNOWN_ERROR = "0000499"  # Unbekannter Fehler.

# The texts, for logs and the admin page (codelist values, shortened).
GENERAL_TEXTS = {
    OK: "Ausführung wurde erfolgreich beendet.",
    NO_RIGHTS: "Dem Benutzer bzw. der Rolle fehlen die erforderlichen Rechte.",
    INVALID_XML: "Die übergebene XML-Struktur entspricht nicht dem Schema.",
    DUPLICATE: "Die Nachricht ist bereits verarbeitet worden.",
    BATCH_SHORTER: "Die Stapellänge ist kleiner als die Anzahl der Elemente.",
    BATCH_LONGER: "Die Stapellänge ist größer als die Anzahl der Elemente.",
    DIRECTORY_INVALID: "Das Verzeichnis ist ungültig.",
    URL_INVALID: "Die URL ist ungültig.",
    FILE_NOT_FOUND: "Die Datei kann nicht gefunden werden.",
    UNKNOWN_ERROR: "Unbekannter Fehler.",
}


# The specific codes OG Doc answers with, per message, and when (the error
# matrix of P105-S37; texts shortened from spezifischefehlermeldung06xx).
ERROR_MATRIX: dict[str, dict[str, str]] = {
    "0601": {
        "0601001": "Das Dokument gibt es nicht (oder es ist ein Ordner).",
        "0601002": "Der Ablageort ist kein gültiges Verzeichnis.",
        "0601003": "Die URL des Ablageorts ist ungültig oder gesperrt.",
        "0601004": "Die Datei liegt nicht am Ablageort.",
        "0601005": "Die neue Version wurde abgelehnt (gesperrt, Viren, Speicher).",
        "0601007": "Der neue Titel wurde abgelehnt.",
    },
    "0602": {
        "0602001": "Das Dokument gibt es nicht.",
        "0602003": "Die Versionsnummer gibt es nicht.",
    },
    "0603": {
        "0603001": "Das Dokument gibt es nicht.",
        "0603003": "Die Versionsnummer gibt es nicht.",
    },
    "0604": {
        "0604001": "Das übergeordnete Objekt gibt es nicht.",
        "0604003": "Objekt abgelehnt, oder ein Dokument hat kein lesbares Primärdokument.",
    },
    "0605": {
        "0605001": "Den Ordner, in den abgelegt wird, gibt es nicht.",
        "0605002": "Der Ablageort ist kein gültiges Verzeichnis.",
        "0605003": "Die URL des Ablageorts ist ungültig oder gesperrt.",
        "0605004": "Die Datei liegt nicht am Ablageort (oder es gibt kein Primärdokument).",
        "0605005": "Das Dokument wurde abgelehnt (z. B. Virenfund, Pflichtattribute).",
    },
    "0606": {
        "0606001": "Das Objekt gibt es nicht.",
        "0606006": "Die Versionsnummer gibt es nicht.",
    },
    "0607": {
        "0607001": "Das Objekt gibt es nicht.",
        "0607002": "Bearbeiter oder Notiz fehlen oder sind zu lang.",
    },
    "0608": {},
    "0609": {
        "0609001": "Das Objekt gibt es nicht.",
        "0609002": "Der Name ist leer oder „Kennzeichen“.",
        "0609005": "Der Wert passt nicht zum Attributtyp.",
        "0609006": "Das Metadatum gibt es schon.",
        "0609008": "Der Wert fehlt.",
    },
    "0610": {
        "0610001": "Das Objekt gibt es nicht.",
        "0610002": "Das Metadatum gibt es nicht (oder der Name ist „Kennzeichen“).",
        "0610004": "Der Wert passt nicht zum Attributtyp.",
        "0610007": "Der Wert fehlt.",
    },
    "0611": {"0611001": "Das Objekt gibt es nicht.", "0611002": "Das Metadatum gibt es nicht."},
    "0612": {
        "0612001": "Das Objekt gibt es nicht.",
        "0612002": "Das Metadatum gibt es nicht.",
        "0612003": "Das Löschen wurde abgelehnt.",
    },
    "0613": {
        "0613001": "Das Objekt gibt es nicht.",
        "0613002": "Das Objekt kann nicht markiert werden (gesperrt, Aufbewahrung, Legal Hold).",
    },
}


# Codelist datentyp 1.1 (enumerated in the schema): the W3C types OG Doc's
# attribute types map to, and back.
DATATYPES = {
    "boolean": "003",
    "date": "005",
    "dateTime": "006",
    "decimal": "007",
    "integer": "023",
    "string": "038",
}
DATATYPE_NAMES = {
    "001": "anyURI",
    "003": "boolean",
    "005": "date",
    "006": "dateTime",
    "007": "decimal",
    "008": "double",
    "012": "float",
    "022": "int",
    "023": "integer",
    "025": "long",
    "033": "normalizedString",
    "038": "string",
    "040": "token",
}


class FvError(Exception):
    """An incoming message OG Doc can't take; `code` is the general
    answer code (allgemeinerueckmeldung)."""

    def __init__(self, message: str, code: str = UNKNOWN_ERROR) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class FvField:
    """A `FeldType`: a metadatum or return parameter."""

    name: str
    wert: str | None = None
    beschreibung: str | None = None
    # The codelist datentyp code (`038` string, `005` date, ...).
    datentyp: str | None = None

    @property
    def datentyp_name(self) -> str | None:
        return DATATYPE_NAMES.get(self.datentyp or "", None)


@dataclass
class FvSgo:
    """An object to create (0604) or file (0605)."""

    nummer: int | None
    fv_object_id: str
    parent_dms_id: str | None
    record: Record  # kind akte | vorgang | dokument
    ablageort: str | None = None
    open_after: bool = False


@dataclass
class FvDocumentUpdate:
    """A document to update (0601)."""

    nummer: int | None
    dms_id: str
    ablageort: str | None
    new_version: bool
    record: Record


@dataclass
class FvMetadata:
    """Metadata of one object to create, update, read or delete (0609-0612)."""

    nummer: int | None
    dms_id: str
    fields: list[FvField]


@dataclass
class FvOpen:
    """An object to view (0602) or edit (0603)."""

    nummer: int | None
    dms_id: str
    version: str | None = None
    client: str | None = None


@dataclass
class FvPrint:
    """An object to print (0606)."""

    nummer: int | None
    dms_id: str
    printer: str | None
    metadata: bool
    primary: bool
    children: bool
    child_types: list[str] = field(default_factory=list)
    version: str | None = None


@dataclass
class FvProtocol:
    """A protocol entry for an object (0607)."""

    nummer: int | None
    dms_id: str
    bearbeiter: str
    datum: str
    uhrzeit: str | None
    notiz: str


@dataclass
class FvSearch:
    """A search (0608); the terms are ANDed."""

    terms: str
    fulltext: bool
    metadata: bool


@dataclass
class FvDelete:
    """An object to mark for deletion (0613)."""

    nummer: int | None
    dms_id: str


@dataclass
class FvRequest:
    code: str
    message_type: str
    message_id: str
    process_id: str
    created: str | None
    author: str | None
    reader: str | None
    receipt: bool
    import_confirmation: bool
    creator_id: str
    creator_role: str | None
    batch: bool
    batch_length: int | None
    session_id: str | None
    items: list = field(default_factory=list)


@dataclass
class FvResult:
    """One item's outcome in 0630."""

    nummer: int | None
    ok: bool
    dms_id: str | None = None
    # Specific codes (`0604003`) or general ones (`0000004`), and a free
    # text for anything else.
    codes: list[str] = field(default_factory=list)
    message: str | None = None
    parameters: list[FvField] = field(default_factory=list)
    # 0613: the `ZumLoeschenMarkiert` return parameter instead of a field.
    deletion_marked: bool | None = None


# --- Reading -------------------------------------------------------------------


def _bool(el) -> bool:
    return (_text(el) or "0") in ("1", "true")


def _int(el) -> int | None:
    value = _text(el)
    return int(value) if value and value.isdigit() else None


def _first_record(el: etree._Element) -> Record:
    found = _records(el)
    if not found:
        raise FvError("Kein Schriftgutobjekt angegeben", INVALID_XML)
    return found[0]


def _fields(el: etree._Element) -> list[FvField]:
    result = []
    for child in el:
        if _local(child) == "Metadatum":
            datentyp_el = _child(child, "Datentyp")
            result.append(
                FvField(
                    name=_text(_child(child, "Name")) or "",
                    wert=_text(_child(child, "Wert")),
                    beschreibung=_text(_child(child, "Beschreibung")),
                    datentyp=_text(_child(datentyp_el, "code"))
                    if datentyp_el is not None
                    else None,
                )
            )
    return result


def _item(code: str, el: etree._Element):
    nummer = _int(_child(el, "NummerImStapel"))
    if code in ("0604", "0605"):
        sgo = _child(el, "Schriftgutobjekt")
        return FvSgo(
            nummer=nummer,
            fv_object_id=_text(_child(el, "FachverfahrenObjektID")) or "",
            parent_dms_id=_text(_child(el, "IDUebergeordnetesSchriftgutobjektDMS")),
            record=_first_record(sgo if sgo is not None else el),
            ablageort=_text(_child(el, "Ablageort")),
            open_after=_bool(_child(el, "SGOOeffnen")),
        )
    if code == "0601":
        return FvDocumentUpdate(
            nummer=nummer,
            dms_id=_text(_child(el, "IDDokumentDMS")) or "",
            ablageort=_text(_child(el, "Ablageort")),
            new_version=_bool(_child(el, "NeueVersionErstellen")),
            record=_first_record(el),
        )
    dms_id = _text(_child(el, "IDSchriftgutobjektDMS")) or ""
    if code in ("0602", "0603"):
        return FvOpen(
            nummer, dms_id, _text(_child(el, "Versionsnummer")), _text(_child(el, "Client"))
        )
    if code == "0606":
        return FvPrint(
            nummer=nummer,
            dms_id=dms_id,
            printer=_text(_child(el, "Drucker")),
            metadata=_bool(_child(el, "MetadatenDrucken")),
            primary=_bool(_child(el, "PrimaerdokumentDrucken")),
            children=_bool(_child(el, "UnterSGODrucken")),
            child_types=[_text(c) or "" for c in el if _local(c) == "UnterSGOTyp"],
            version=_text(_child(el, "Versionsnummer")),
        )
    if code == "0607":
        entry = _child(el, "Protokolleintrag")
        return FvProtocol(
            nummer=nummer,
            dms_id=dms_id,
            bearbeiter=_text(_child(entry, "Bearbeiter")) or "",
            datum=_text(_child(entry, "Datum")) or "",
            uhrzeit=_text(_child(entry, "Uhrzeit")),
            notiz=_text(_child(entry, "Notiz")) or "",
        )
    if code == "0608":
        return FvSearch(
            terms=_text(_child(el, "Suchbegriffe")) or "",
            fulltext=_bool(_child(el, "Volltext")),
            metadata=_bool(_child(el, "Metadaten")),
        )
    if code == "0613":
        return FvDelete(nummer, dms_id)
    return FvMetadata(nummer=nummer, dms_id=dms_id, fields=_fields(el))


def code_of(xml_bytes: bytes) -> str | None:
    """The message code (`0604`) without validating, for logs and answers
    to messages that couldn't be read."""
    try:
        root = parse_untrusted(xml_bytes)
        return read_header(root).code
    except UnsupportedMessageError:
        return None


def read_request(xml_bytes: bytes) -> FvRequest:
    """Validates and reads an FVDaten request. `FvError` with
    `INVALID_XML` if it isn't a valid 4.0.0 FVDaten message."""
    try:
        root = parse_untrusted(xml_bytes)
        if version_of(root) != VERSION:
            raise FvError("FVDaten werden nur in xdomea 4.0.0 angenommen", INVALID_XML)
        validate(root)
    except FvError:
        raise
    except Exception as exc:  # noqa: BLE001 - unsupported or invalid: the same answer
        raise FvError(f"Ungültige Nachricht: {exc}"[:2000], INVALID_XML) from exc
    header = read_header(root)
    name = _local(root)
    code = header.code or name.rsplit(".", 1)[-1]
    request = FvRequest(
        code=code,
        message_type=name,
        message_id=header.message_id or "",
        process_id=header.process_id or "",
        created=header.created,
        author=header.sender,
        reader=header.recipient,
        receipt=_bool(_child(root, "Empfangsbestaetigung")),
        import_confirmation=_bool(_child(root, "Importbestaetigung")),
        creator_id=_text(_child(root, "Erstellerkennung")) or "",
        creator_role=_text(_child(root, "ErstellerRolle")),
        batch=_bool(_child(root, "Stapel")),
        batch_length=_int(_child(root, "Stapellaenge")),
        session_id=_text(_child(root, "DMSSessionID")),
    )
    item_name = _ITEMS.get(code)
    if item_name:
        request.items = [_item(code, el) for el in root if _local(el) == item_name]
    return request


def batch_problem(request: FvRequest) -> str | None:
    """The general code when a batch's stated length doesn't fit."""
    if request.batch and request.batch_length is not None:
        if request.batch_length < len(request.items):
            return BATCH_SHORTER
        if request.batch_length > len(request.items):
            return BATCH_LONGER
    return None


# --- Writing -------------------------------------------------------------------


@dataclass
class FvParty:
    name: str


class _Writer:
    def __init__(self, code: str) -> None:
        self.code = code

    def q(self, name: str) -> str:
        return f"{{{NS}}}{name}"

    def sub(self, parent, name, text=None, *, qualified=True):
        el = etree.SubElement(parent, self.q(name) if qualified else name)
        if text is not None:
            el.text = text
        return el

    def root(self, product: str, vendor: str, product_version: str | None):
        root = etree.Element(
            self.q(f"FVDaten.{MESSAGES[self.code]}.{self.code}"), nsmap={"xdomea": NS}
        )
        root.set("produkt", product)
        root.set("produkthersteller", vendor)
        if product_version:
            root.set("produktversion", product_version)
        root.set("standard", "xdomea")
        root.set("version", VERSION)
        return root

    def _party(self, parent, name, party: FvParty):
        contact = self.sub(parent, name)
        inst = self.sub(contact, "NameInstitution")
        self.sub(inst, "Name", party.name)

    def header(self, root, *, message_id, process_id, sender, recipient, created=None):
        kopf = self.sub(root, "nachrichtenkopf")
        ident = self.sub(kopf, "identifikation.nachricht")
        self.sub(ident, "nachrichtenUUID", message_id, qualified=False)
        kind = self.sub(ident, "nachrichtentyp", qualified=False)
        kind.set("listURI", _MESSAGE_TYPE_LIST[0])
        kind.set("listVersionID", _MESSAGE_TYPE_LIST[1])
        self.sub(kind, "code", self.code, qualified=False)
        moment = (created or datetime.now(UTC)).astimezone(UTC)
        stamp = moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"
        self.sub(ident, "erstellungszeitpunkt", stamp, qualified=False)
        self._party(kopf, "leser", recipient)
        self._party(kopf, "autor", sender)
        self.sub(kopf, "ProzessID", process_id)

    def system(self, parent, name, product, vendor, product_version):
        system = self.sub(parent, name)
        self.sub(system, "Produktname", product)
        if product_version:
            self.sub(system, "Produktversion", product_version)
        self.sub(system, "Produkthersteller", vendor)

    def code_el(self, parent, name, list_name, code):
        el = self.sub(parent, name)
        el.set("listURI", f"urn:xoev-de:xdomea:codeliste:{list_name}")
        el.set("listVersionID", _LISTS[list_name])
        self.sub(el, "code", code, qualified=False)

    def feld(self, parent, name, value: FvField):
        el = self.sub(parent, name)
        self.sub(el, "Name", value.name)
        if value.beschreibung:
            self.sub(el, "Beschreibung", value.beschreibung)
        if value.datentyp:
            dt = self.sub(el, "Datentyp")
            dt.set("listURI", "urn:xoev-de:xdomea:codeliste:datentyp")
            dt.set("listVersionID", "1.1")
            self.sub(dt, "code", value.datentyp, qualified=False)
        if value.wert is not None:
            self.sub(el, "Wert", value.wert)
        return el

    def rueckmeldung(self, parent, *, general: str | None, specific: str | None, text: str | None):
        el = self.sub(parent, "Rueckmeldung")
        if specific:
            self.code_el(
                el,
                f"SpezifischeFehlermeldung{specific[:4]}",
                f"spezifischefehlermeldung{specific[:4]}",
                specific,
            )
        elif general:
            self.code_el(el, "AllgemeineRueckmeldung", "allgemeinerueckmeldung", general)
        else:
            self.sub(el, "SonstigeFehlermeldung", text or "Unbekannter Fehler")


def _serialize(root) -> bytes:
    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)
    validate(data)
    return data


def build_receipt(
    request: FvRequest,
    *,
    sender: FvParty,
    product: str = "OG Doc",
    vendor: str = "OG Doc",
    product_version: str | None = None,
) -> bytes:
    """`FVDaten.EmpfangBestaetigen.0629`: the request was received."""
    w = _Writer("0629")
    root = w.root(product, vendor, product_version)
    w.header(
        root,
        message_id=str(uuid.uuid4()),
        process_id=request.process_id,
        sender=sender,
        recipient=FvParty(request.author or "Fachverfahren"),
    )
    return _serialize(root)


def build_import_confirmation(
    request: FvRequest,
    results: list[FvResult],
    *,
    sender: FvParty,
    general: str = OK,
    general_text: str | None = None,
    session_id: str | None = None,
    product: str = "OG Doc",
    vendor: str = "OG Doc",
    product_version: str | None = None,
) -> bytes:
    """`FVDaten.ImportBestaetigen.0630`: the general outcome (a code of
    allgemeinerueckmeldung, or a free text) and one return parameter per
    item: its number in the batch, its DMS id, success and specific codes,
    and its parameters (e.g. a metadatum's value for 0611)."""
    w = _Writer("0630")
    root = w.root(product, vendor, product_version)
    w.header(
        root,
        message_id=str(uuid.uuid4()),
        process_id=request.process_id,
        sender=sender,
        recipient=FvParty(request.author or "Fachverfahren"),
    )
    # FVSessionID is required; OG Doc has no session with the Fachverfahren
    # and names the request's process instead.
    w.sub(root, "FVSessionID", session_id or request.session_id or request.process_id)
    outcome = w.sub(root, "ErfolgOderMisserfolg")
    w.rueckmeldung(
        outcome,
        general=general if general_text is None else None,
        specific=None,
        text=general_text,
    )
    for result in results:
        param_el = w.sub(outcome, "Rueckgabeparameter")
        if result.nummer is not None:
            w.sub(param_el, "NummerImStapel", str(result.nummer))
        if result.dms_id:
            w.sub(param_el, "IDSchriftgutobjektDMS", result.dms_id)
        parameters = result.parameters or [
            FvField("Ergebnis", "erfolgreich" if result.ok else "fehlgeschlagen")
        ]
        # One `Parameter` per return parameter element; the schema allows one,
        # so further ones go into further `Rueckgabeparameter` of the item.
        if result.deletion_marked is not None:
            parameter_el = w.sub(param_el, "Parameter")
            w.sub(parameter_el, "ZumLoeschenMarkiert", "1" if result.deletion_marked else "0")
        else:
            w.feld(w.sub(param_el, "Parameter"), "AllgemeinerRueckgabeparameter", parameters[0])
        w.sub(param_el, "Erfolgreich", "1" if result.ok else "0")
        for item_code in result.codes:
            # `0000…` are general answers (e.g. no rights for this object). An
            # item may only carry specific codes, so they go as a free text
            # naming the general code.
            if item_code.startswith("0000"):
                text = f"{item_code}: {GENERAL_TEXTS.get(item_code, 'Fehler')}"
                w.rueckmeldung(param_el, general=None, specific=None, text=text)
            else:
                w.rueckmeldung(param_el, general=None, specific=item_code, text=None)
        if result.message and not result.codes:
            w.rueckmeldung(param_el, general=None, specific=None, text=result.message)
        marked = result.deletion_marked is not None and result.parameters
        for extra in parameters if marked else parameters[1:]:
            more = w.sub(outcome, "Rueckgabeparameter")
            if result.nummer is not None:
                w.sub(more, "NummerImStapel", str(result.nummer))
            if result.dms_id:
                w.sub(more, "IDSchriftgutobjektDMS", result.dms_id)
            w.feld(w.sub(more, "Parameter"), "AllgemeinerRueckgabeparameter", extra)
            w.sub(more, "Erfolgreich", "1" if result.ok else "0")
    return _serialize(root)


# --- Requests (tests and the simulated Fachverfahren) --------------------------


def package_name(original: str) -> str:
    """A file name as xdomea wants it in a package: `<UUID>_<name>`."""
    return f"{uuid.uuid4()}_{original}"


@dataclass
class FvFile:
    """A version's file: `dateiname` as stored (`<UUID>_<name>`, see
    `package_name`), `original` the name to show."""

    nummer: str
    dateiname: str
    format_code: str = "100"
    format_name: str | None = "application/octet-stream"
    original: str | None = None


@dataclass
class FvObject:
    """An object in a request: `kind` Akte, Vorgang or Dokument."""

    kind: str
    betreff: str | None = None
    kennzeichen: str | None = None
    typ: str | None = None
    files: list[FvFile] = field(default_factory=list)


def _object(w: _Writer, parent, obj: FvObject):
    if obj.kind == "Dokument":
        holder = w.sub(parent, "DokumentOderDokumentMitSchriftstueck")
        el = w.sub(holder, "Dokument")
    else:
        el = w.sub(parent, obj.kind)
    ident = w.sub(el, "Identifikation")
    w.sub(ident, "xdomeaUUID", str(uuid.uuid4()))
    if obj.betreff or obj.kennzeichen:
        meta = w.sub(el, "AllgemeineMetadaten")
        if obj.betreff:
            w.sub(meta, "Betreff", obj.betreff)
        if obj.kennzeichen:
            w.sub(meta, "Kennzeichen", obj.kennzeichen)
    if obj.typ:
        w.sub(el, "Typ", obj.typ)
    for item in obj.files:
        version = w.sub(el, "Version")
        w.sub(version, "Nummer", item.nummer)
        fmt = w.sub(version, "Format")
        name = w.sub(fmt, "Name")
        name.set("listURI", "urn:xoev-de:xdomea:codeliste:dateiformat")
        name.set("listVersionID", "1.0")
        w.sub(name, "code", item.format_code, qualified=False)
        if item.format_name:
            w.sub(fmt, "SonstigerName", item.format_name)
        w.sub(fmt, "Version", "1")
        primary = w.sub(fmt, "Primaerdokument")
        w.sub(primary, "Dateiname", item.dateiname)
        if item.original:
            w.sub(primary, "DateinameOriginal", item.original)
    return el


def build_request(
    code: str,
    items: list[dict],
    *,
    sender: FvParty,
    recipient: FvParty,
    creator_id: str = "fv-benutzer",
    receipt: bool = False,
    import_confirmation: bool = True,
    batch: bool | None = None,
    batch_length: int | None = None,
    message_id: str | None = None,
    process_id: str | None = None,
    product: str = "Fachverfahren",
    vendor: str = "Fachverfahren",
) -> bytes:
    """A request of `code` (any of `SUPPORTED`). Items are dicts:

    - 0604/0605: `fv_object_id`, `parent`, `object` (`FvObject`), `ablageort`;
    - 0601: `dms_id`, `ablageort`, `new_version`, `object`;
    - 0609-0612: `dms_id`, `fields` (`FvField`);
    - 0602/0603: `dms_id`, `version`; 0606: `dms_id`, `printer`, `metadata`,
      `primary`, `children`, `version`; 0607: `dms_id`, `bearbeiter`, `datum`
      (ISO date), `uhrzeit`, `notiz`; 0608: `terms`, `fulltext`, `metadata`;
      0613: `dms_id`."""
    if code not in SUPPORTED:
        raise ValueError(f"Nachricht {code} wird nicht erzeugt")
    w = _Writer(code)
    root = w.root(product, vendor, None)
    w.header(
        root,
        message_id=message_id or str(uuid.uuid4()),
        process_id=process_id or str(uuid.uuid4()),
        sender=sender,
        recipient=recipient,
    )
    w.sub(root, "Empfangsbestaetigung", "1" if receipt else "0")
    w.sub(root, "Importbestaetigung", "1" if import_confirmation else "0")
    w.sub(root, "Erstellerkennung", creator_id)
    is_batch = len(items) > 1 if batch is None else batch
    w.sub(root, "Stapel", "1" if is_batch else "0")
    if batch_length is not None or is_batch:
        w.sub(root, "Stapellaenge", str(batch_length if batch_length is not None else len(items)))
    for index, item in enumerate(items, start=1):
        el = w.sub(root, _ITEMS[code])
        if is_batch and code not in ("0602", "0603", "0608"):
            w.sub(el, "NummerImStapel", str(index))
        if code in ("0604", "0605"):
            w.sub(el, "FachverfahrenObjektID", item["fv_object_id"])
            if item.get("parent"):
                w.sub(el, "IDUebergeordnetesSchriftgutobjektDMS", item["parent"])
            _object(w, w.sub(el, "Schriftgutobjekt"), item["object"])
            if code == "0605" and item.get("ablageort"):
                w.sub(el, "Ablageort", item["ablageort"])
        elif code == "0601":
            w.sub(el, "IDDokumentDMS", item["dms_id"])
            w.sub(el, "Ablageort", item.get("ablageort") or ".")
            if item.get("new_version") is not None:
                w.sub(el, "NeueVersionErstellen", "1" if item["new_version"] else "0")
            holder = w.sub(el, "DokumentOderDokumentMitSchriftstueck")
            obj: FvObject = item["object"]
            doc = w.sub(holder, "Dokument")
            ident = w.sub(doc, "Identifikation")
            w.sub(ident, "xdomeaUUID", str(uuid.uuid4()))
            if obj.betreff:
                meta = w.sub(doc, "AllgemeineMetadaten")
                w.sub(meta, "Betreff", obj.betreff)
            for file in obj.files:
                version = w.sub(doc, "Version")
                w.sub(version, "Nummer", file.nummer)
                fmt = w.sub(version, "Format")
                name = w.sub(fmt, "Name")
                name.set("listURI", "urn:xoev-de:xdomea:codeliste:dateiformat")
                name.set("listVersionID", "1.0")
                w.sub(name, "code", file.format_code, qualified=False)
                if file.format_name:
                    w.sub(fmt, "SonstigerName", file.format_name)
                w.sub(fmt, "Version", "1")
                primary = w.sub(fmt, "Primaerdokument")
                w.sub(primary, "Dateiname", file.dateiname)
                if file.original:
                    w.sub(primary, "DateinameOriginal", file.original)
        elif code in ("0602", "0603"):
            w.sub(el, "IDSchriftgutobjektDMS", item["dms_id"])
            if item.get("version"):
                w.sub(el, "Versionsnummer", item["version"])
        elif code == "0606":
            w.sub(el, "IDSchriftgutobjektDMS", item["dms_id"])
            w.sub(el, "Drucker", item.get("printer", ""))
            w.sub(el, "MetadatenDrucken", "1" if item.get("metadata") else "0")
            w.sub(el, "PrimaerdokumentDrucken", "1" if item.get("primary", True) else "0")
            w.sub(el, "UnterSGODrucken", "1" if item.get("children") else "0")
            if item.get("version"):
                w.sub(el, "Versionsnummer", item["version"])
        elif code == "0607":
            w.sub(el, "IDSchriftgutobjektDMS", item["dms_id"])
            entry = w.sub(el, "Protokolleintrag")
            w.sub(entry, "Bearbeiter", item["bearbeiter"])
            w.sub(entry, "Datum", item["datum"])
            if item.get("uhrzeit"):
                w.sub(entry, "Uhrzeit", item["uhrzeit"])
            w.sub(entry, "Notiz", item["notiz"])
        elif code == "0608":
            w.sub(el, "Suchbegriffe", item["terms"])
            w.sub(el, "Volltext", "1" if item.get("fulltext", True) else "0")
            w.sub(el, "Metadaten", "1" if item.get("metadata", True) else "0")
        elif code == "0613":
            w.sub(el, "IDSchriftgutobjektDMS", item["dms_id"])
        else:
            w.sub(el, "IDSchriftgutobjektDMS", item["dms_id"])
            for value in item["fields"]:
                w.feld(el, "Metadatum", value)
    return _serialize(root)


def primary_file(record: Record) -> tuple[Version, object] | None:
    """The newest version with a file and its primary file."""
    history = record.history()
    if not history:
        return None
    newest = history[-1]
    return newest, newest.primary
