"""Builds schema-valid `Abgabe.Abgabe.0401` messages of xdomea 3.0.0, 3.1.0
and 4.0.0 - for tests (this library's, archival-service's, import-service's)
and for live checks. Not used by production code. A record is a dict:

    {"kind": "Akte"|"Vorgang"|"Teilvorgang"|"Teilakte"|"Dokument",
     "id": uuid, "betreff": ..., "kennzeichen": ..., "children": [...],
     "versions": [{"nummer": "1", "file": "a.pdf", "original": "A.pdf",
                   "type": "application/pdf", "by": "m.muster",
                   "at": "2019-03-04T09:15:00"}],
     "pages": [document records]}   # a DokumentMitSchriftstueck (4.0.0)
"""

from __future__ import annotations

import uuid

from lxml import etree


def _ns(version: str) -> str:
    return f"urn:xoev-de:xdomea:schema:{version}"


class _Builder:
    def __init__(self, version: str) -> None:
        self.version = version
        self.ns = _ns(version)
        self.v4 = version.startswith("4")

    def q(self, name: str) -> str:
        return f"{{{self.ns}}}{name}"

    def sub(self, parent, name, text=None, *, qualified=True):
        el = etree.SubElement(parent, self.q(name) if qualified else name)
        if text is not None:
            el.text = text
        return el

    def identification(self, parent, record_id):
        ident = self.sub(parent, "Identifikation")
        self.sub(ident, "xdomeaUUID" if self.v4 else "ID", record_id)

    def metadata(self, parent, record):
        if record.get("betreff") or record.get("kennzeichen"):
            meta = self.sub(parent, "AllgemeineMetadaten")
            if record.get("betreff"):
                self.sub(meta, "Betreff", record["betreff"])
            if record.get("kennzeichen"):
                self.sub(meta, "Kennzeichen", record["kennzeichen"])

    def versions(self, parent, record):
        for version in record.get("versions") or []:
            v = self.sub(parent, "Version")
            self.sub(v, "Nummer", str(version["nummer"]))
            fmt = self.sub(v, "Format")
            name = self.sub(fmt, "Name")
            name.set("listVersionID", "1.0")
            self.sub(name, "code", "100", qualified=False)
            if version.get("type"):
                self.sub(fmt, "SonstigerName", version["type"])
            self.sub(fmt, "Version", "1")
            primary = self.sub(fmt, "Primaerdokument")
            self.sub(primary, "Dateiname", version["file"])
            if version.get("original"):
                self.sub(primary, "DateinameOriginal", version["original"])
            if version.get("by"):
                self.sub(primary, "Ersteller", version["by"])
            if version.get("at"):
                self.sub(primary, "DatumUhrzeit", version["at"])

    def document(self, parent, record, *, element="Dokument"):
        if record.get("pages"):
            el = self.sub(parent, "DokumentMitSchriftstueck")
            self.identification(el, record["id"])
            self.metadata(el, record)
            for page in record["pages"]:
                self.document(el, page, element="Schriftstueck")
            return
        el = self.sub(parent, element)
        self.identification(el, record["id"])
        self.metadata(el, record)
        if record.get("typ"):
            self.sub(el, "Typ", record["typ"])
        self.versions(el, record)

    def documents(self, parent, records):
        for record in records:
            if record["kind"] != "Dokument":
                continue
            if self.v4:
                self.document(self.sub(parent, "DokumentOderDokumentMitSchriftstueck"), record)
            else:
                self.document(parent, record)

    def container(self, parent, record):
        el = self.sub(parent, record["kind"])
        self.identification(el, record["id"])
        self.metadata(el, record)
        children = record.get("children") or []
        if record["kind"] in ("Akte", "Teilakte"):
            body = self.sub(el, "Akteninhalt") if children else None
            if body is not None:
                self.documents(body, children)
                for child in children:
                    if child["kind"] == "Vorgang":
                        self.container(body, child)
                for child in children:
                    if child["kind"] == "Teilakte":
                        self.container(body, child)
        else:
            self.documents(el, children)
            for child in children:
                if child["kind"] == "Teilvorgang":
                    self.container(el, child)

    def header(self, root):
        if self.v4:
            kopf = self.sub(root, "nachrichtenkopf")
            ident = self.sub(kopf, "identifikation.nachricht")
            self.sub(ident, "nachrichtenUUID", str(uuid.uuid4()), qualified=False)
            kind = self.sub(ident, "nachrichtentyp", qualified=False)
            self.sub(kind, "code", "0401", qualified=False)
            self.sub(ident, "erstellungszeitpunkt", "2024-05-06T10:00:00.000Z", qualified=False)
            for role, name in (("leser", "Bauamt neu"), ("autor", "Bauamt alt")):
                inst = self.sub(
                    self.sub(root.find(self.q("nachrichtenkopf")), role), "NameInstitution"
                )
                self.sub(inst, "Name", name)
            self.sub(kopf, "ProzessID", str(uuid.uuid4()))
            self.sub(root, "Importbestaetigung", "1")
            self.sub(root, "Empfangsbestaetigung", "0")
            self.sub(root, "LfdNrNachrichtProTyp", "1")
            self.sub(root, "GesamtanzahlNachrichtenProTyp", "1")
        else:
            kopf = self.sub(root, "Kopf")
            self.sub(kopf, "ProzessID", str(uuid.uuid4()))
            kind = self.sub(kopf, "Nachrichtentyp")
            kind.set("listURI", "urn:xoev-de:xdomea:codeliste:nachrichtentyp")
            kind.set("listVersionID", "2.0")
            self.sub(kind, "code", "0401", qualified=False)
            self.sub(kopf, "Erstellungszeitpunkt", "2024-05-06T10:00:00")
            for role, name in (("Absender", "Bauamt alt"), ("Empfaenger", "Bauamt neu")):
                contact = self.sub(kopf, role)
                inst = self.sub(contact, "Institution")
                self.sub(inst, "Name", name)
            self.sub(kopf, "Importbestaetigung", "1")
            self.sub(kopf, "Empfangsbestaetigung", "0")


def abgabe(version: str, records: list[dict]) -> bytes:
    """An `Abgabe.Abgabe.0401` with one `Schriftgutobjekt` per top record."""
    builder = _Builder(version)
    root = etree.Element(builder.q("Abgabe.Abgabe.0401"), nsmap={"xdomea": builder.ns})
    if builder.v4:
        root.set("produkt", "Test")
        root.set("produkthersteller", "Test")
        root.set("standard", "xdomea")
        root.set("version", version)
    builder.header(root)
    for record in records:
        holder = builder.sub(root, "Schriftgutobjekt")
        if record["kind"] == "Dokument":
            builder.documents(holder, [record])
        else:
            builder.container(holder, record)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


def uid() -> str:
    return str(uuid.uuid4())


# The specification wants a `Dateiname` to start with a UUID.
PREFIX = "0f5e7d1c-2b3a-4c5d-8e9f-a1b2c3d4e5f6_"


def sample(version: str) -> tuple[bytes, dict[str, bytes]]:
    """An Akte with a Vorgang (a document with two versions, a Teilvorgang
    with one document) and a standalone document, and the files it names."""
    records = [
        {
            "kind": "Akte",
            "id": uid(),
            "betreff": "Bauvorhaben Parkstraße 12",
            "kennzeichen": "63-12/2019",
            "children": [
                {
                    "kind": "Vorgang",
                    "id": uid(),
                    "betreff": "Bauantrag",
                    "kennzeichen": "63-12/2019-1",
                    "children": [
                        {
                            "kind": "Dokument",
                            "id": uid(),
                            "betreff": "Antrag",
                            "versions": [
                                {
                                    "nummer": "1",
                                    "file": PREFIX + "antrag_v1.pdf",
                                    "original": "Antrag.pdf",
                                    "type": "application/pdf",
                                    "by": "m.muster",
                                    "at": "2019-03-04T09:15:00",
                                },
                                {
                                    "nummer": "2",
                                    "file": PREFIX + "antrag_v2.pdf",
                                    "original": "Antrag.pdf",
                                    "type": "application/pdf",
                                    "by": "k.koch",
                                    "at": "2019-05-10T11:00:00",
                                },
                            ],
                        },
                        {
                            "kind": "Teilvorgang",
                            "id": uid(),
                            "betreff": "Nachforderung",
                            "children": [
                                {
                                    "kind": "Dokument",
                                    "id": uid(),
                                    "betreff": "Schreiben",
                                    "versions": [{"nummer": "1", "file": PREFIX + "schreiben.txt"}],
                                },
                            ],
                        },
                    ],
                }
            ],
        },
        {
            "kind": "Dokument",
            "id": uid(),
            "betreff": "Einzelstück",
            "versions": [{"nummer": "1", "file": PREFIX + "einzel.txt", "original": "Einzel.txt"}],
        },
    ]
    files = {
        PREFIX + "antrag_v1.pdf": b"%PDF-1.4 Antrag Fassung 1",
        PREFIX + "antrag_v2.pdf": b"%PDF-1.4 Antrag Fassung 2",
        PREFIX + "schreiben.txt": b"Bitte reichen Sie nach.",
        PREFIX + "einzel.txt": b"Ein einzelnes Dokument.",
    }
    return abgabe(version, records), files


def package_zip(version: str, *, message_name: str | None = None) -> bytes:
    """`sample(version)` as a ZIP: the message as the specification names it,
    the files next to it."""
    import io
    import zipfile

    xml, files = sample(version)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr(message_name or f"{PREFIX}Abgabe.Abgabe.0401.xml", xml)
        for name, data in files.items():
            bundle.writestr(name, data)
    return buffer.getvalue()
