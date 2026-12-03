"""OG Doc's xdomea conformity matrix (P105-S13, ADR 0285 Decision 7) - a
self-declaration, not a certification: per message, whether OG Doc sends or
receives it, in which versions, and how far the support goes.

`status`:
- `produkt`: used by OG Doc's own flows (the Aussonderung since P105-S14, the
  Abgabe confirmations since P105-S15);
- `bibliothek`: built and read by `dms_xdomea` and tested against the
  schemas, not yet used by a flow (none since P105-S15); `planned` names when;
- `nicht_unterstuetzt`: not supported, with the reason in `note`.

The data feed `docs/xdomea-conformity.md` and, since P105-S16, archival-service's
`GET /xdomea/conformity`. `tests/test_conformity.py` keeps it in step with
the builders."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from dms_xdomea.messages import BUILD_VERSIONS

READ_VERSIONS = ("3.0.0", "3.1.0", "4.0.0")


@dataclass(frozen=True)
class Entry:
    code: str
    message: str
    purpose: str
    # What OG Doc does with it: "sendet", "empfängt" or "sendet, empfängt".
    role: str
    built: tuple[str, ...]
    read: tuple[str, ...]
    status: str
    planned: str | None = None
    note: str | None = None


MATRIX: tuple[Entry, ...] = (
    Entry(
        "0401",
        "Abgabe.Abgabe.0401",
        "Abgabe von Schriftgut an eine andere Behörde",
        "sendet, empfängt",
        BUILD_VERSIONS,
        READ_VERSIONS,
        "produkt",
        note=(
            "Export und Import im Produkt seit Phase 31; der Export erzeugt 4.0.0 oder 3.1.0 "
            "(seit P105-S15), jede Abgabe wird für die Bestätigungen vermerkt."
        ),
    ),
    Entry(
        "0402",
        "Abgabe.ImportBestaetigen.0402",
        "Importbestätigung einer Abgabe, je Objekt",
        "sendet, empfängt",
        BUILD_VERSIONS,
        READ_VERSIONS,
        "produkt",
        note=(
            "Seit P105-S15: OG Doc bestätigt jeden Import einer Abgabe und ordnet die Bestätigung "
            "des Empfängers seiner Abgabe zu; gelöscht wird dabei nichts."
        ),
    ),
    Entry(
        "0403",
        "Abgabe.EmpfangBestaetigen.0403",
        "Empfangsbestätigung einer Abgabe",
        "sendet, empfängt",
        BUILD_VERSIONS,
        READ_VERSIONS,
        "produkt",
        note="Seit P105-S15, wie 0402.",
    ),
    Entry(
        "0501",
        "Aussonderung.Anbieteverzeichnis.0501",
        "Anbieten fälliger Akten, Vorgänge und Dokumente an das Archiv",
        "sendet",
        BUILD_VERSIONS,
        READ_VERSIONS,
        "produkt",
    ),
    Entry(
        "0502",
        "Aussonderung.Bewertungsverzeichnis.0502",
        "Bewertung des Archivs je Objekt (A archivwürdig, V vernichten, B offen)",
        "empfängt",
        BUILD_VERSIONS,
        READ_VERSIONS,
        "produkt",
        note="B gilt als nicht entschieden: das Objekt bleibt gesperrt und wird angezeigt.",
    ),
    Entry(
        "0503",
        "Aussonderung.Aussonderung.0503",
        "Übergabe der archivwürdigen Objekte mit Inhalt",
        "sendet",
        BUILD_VERSIONS,
        READ_VERSIONS,
        "produkt",
        note=(
            "Übergabe an das zuständige Archiv im vollen und im vereinfachten Verfahren "
            "(seit P105-S14); dazu wie bisher Umlaufmappen in den eigenen Archivspeicher."
        ),
    ),
    Entry(
        "0504",
        "Aussonderung.AnbietungEmpfangBestaetigen.0504",
        "Empfangsbestätigung des Archivs zum Anbieteverzeichnis",
        "empfängt",
        BUILD_VERSIONS,
        READ_VERSIONS,
        "produkt",
    ),
    Entry(
        "0505",
        "Aussonderung.BewertungEmpfangBestaetigen.0505",
        "Empfangsbestätigung von OG Doc zum Bewertungsverzeichnis",
        "sendet",
        BUILD_VERSIONS,
        READ_VERSIONS,
        "produkt",
    ),
    Entry(
        "0506",
        "Aussonderung.AussonderungImportBestaetigen.0506",
        "Importbestätigung des Archivs je Objekt, mit Archivkennung",
        "empfängt",
        BUILD_VERSIONS,
        READ_VERSIONS,
        "produkt",
        note="Erst danach löscht OG Doc die übernommenen Objekte.",
    ),
    Entry(
        "0507",
        "Aussonderung.AussonderungEmpfangBestaetigen.0507",
        "Empfangsbestätigung des Archivs zur Aussonderung",
        "empfängt",
        BUILD_VERSIONS,
        READ_VERSIONS,
        "produkt",
    ),
    Entry(
        "0511-0515",
        "Aussonderung.AktenplanZurBewertung.0511 … Bewertungskatalog*.0513-0515",
        "Austausch von Aktenplan und Bewertungskatalog",
        "–",
        (),
        (),
        "nicht_unterstuetzt",
        note="Folgt mit Aktenplan-Import und Bewertungsvermerken (Kandidat 9).",
    ),
)

# FVDaten (P105-S36, ADR 0287 Decision 7): OG Doc is the DMS side, 4.0.0 only.
_FV_RECEIVED = {
    "0601": ("FVDaten.DokumentAktualisieren.0601", "Neue Version und Betreff eines Dokuments"),
    "0604": ("FVDaten.SGOErstellen.0604", "Akte, Vorgang oder Dokument anlegen"),
    "0605": ("FVDaten.SGOAblegen.0605", "Dokument mit Primärdokument ablegen"),
    "0609": ("FVDaten.MetadatenAnlegen.0609", "Metadaten eines Objekts anlegen"),
    "0610": ("FVDaten.MetadatenAktualisieren.0610", "Metadaten eines Objekts ändern"),
    "0611": ("FVDaten.MetadatenAnsehen.0611", "Metadaten eines Objekts lesen"),
    "0612": ("FVDaten.MetadatenLoeschen.0612", "Metadaten eines Objekts löschen"),
}
_FV_PLANNED = {
    "0602": "FVDaten.SGOAnsehen.0602",
    "0603": "FVDaten.SGOBearbeiten.0603",
    "0606": "FVDaten.SGODrucken.0606",
    "0607": "FVDaten.ProtokolleintragErstellen.0607",
    "0608": "FVDaten.SGOSuchen.0608",
    "0613": "FVDaten.SGOLoeschenMarkieren.0613",
}
FVDATEN: tuple[Entry, ...] = (
    *(
        Entry(
            code,
            name,
            purpose,
            "empfängt",
            (),
            ("4.0.0",),
            "produkt",
            note=(
                "Produkt seit P105-S36: über HTTP oder Austauschordner, ausgeführt mit den Rechten "
                "der Fachverfahren-Anbindung; beantwortet mit 0629/0630."
            ),
        )
        for code, (name, purpose) in _FV_RECEIVED.items()
    ),
    Entry(
        "0629",
        "FVDaten.EmpfangBestaetigen.0629",
        "Empfangsbestätigung an das Fachverfahren",
        "sendet",
        ("4.0.0",),
        (),
        "produkt",
        note="Seit P105-S36, wenn die Nachricht sie anfordert.",
    ),
    Entry(
        "0630",
        "FVDaten.ImportBestaetigen.0630",
        "Importbestätigung je Objekt, mit DMS-ID und Rückgabeparametern",
        "sendet",
        ("4.0.0",),
        (),
        "produkt",
        note="Seit P105-S36, wenn angefordert (bei 0611 immer); auch für Ablehnungen.",
    ),
    *(
        Entry(
            code,
            name,
            "Fachverfahrensdaten austauschen",
            "empfängt",
            (),
            (),
            "nicht_unterstuetzt",
            note="Folgt mit P105-S37; bis dahin mit einer Ablehnung beantwortet.",
        )
        for code, name in _FV_PLANNED.items()
    ),
    Entry(
        "0614-0628, 0631, 0632",
        "FVDaten (Löschstatus, Vertretung, Zuständigkeit, Konfiguration u. a.)",
        "Weitere Nachrichten der Gruppe",
        "–",
        (),
        (),
        "nicht_unterstuetzt",
        note="Nicht im Umfang von ADR 0287; mit einer Ablehnung beantwortet, die sie nennt.",
    ),
)
MATRIX = MATRIX + FVDATEN

NOTES = (
    "Selbsterklärung von OG Doc; xdomea kennt kein amtliches Zertifizierungsverfahren.",
    "Erzeugt werden 4.0.0 (Standard) und 3.1.0; gelesen werden 3.0.0, 3.1.0 und 4.0.0. "
    "3.0.0 ist bei der KoSIT abgelaufen und wird nicht mehr erzeugt.",
    "Jede erzeugte Nachricht wird vor dem Versand gegen das amtliche Schema ihrer Version "
    "validiert (mitgelieferte Schemas, kein Netzzugriff).",
    "Codelisten: Nachrichtentyp 2.0 (3.1.0) / 3.0 (4.0.0), Aussonderungsart 1.0 (A, B, V), "
    "Bewertungsvorschlag 1.0 (A, V), Dateiformat 1.0; für FVDaten Allgemeine Rückmeldung 1.1, "
    "Spezifische Fehlermeldung 0601/0604/0605/0609/0610/0612 1.0 und 0611 1.1, Datentyp 1.1.",
    "FVDaten (P105-S36) nur in 4.0.0: über HTTP (POST /xdomea/fvdaten) oder einen "
    "Austauschordner je Fachverfahren.",
    "Transport: Herunter- und Hochladen sowie ein überwachter Austauschordner; XTA 2 wird "
    "nicht unterstützt (Kandidat 12).",
    "XJustiz (nachricht.gds.uebermittlungSchriftgutobjekte.0005005) wird gesendet und "
    "empfangen, ist aber nicht Teil dieser Matrix.",
)


def as_dict() -> dict:
    """The matrix as JSON for buyers' tooling."""
    return {
        "standard": "xdomea",
        "built_versions": list(BUILD_VERSIONS),
        "read_versions": list(READ_VERSIONS),
        "messages": [asdict(e) for e in MATRIX],
        "notes": list(NOTES),
    }
