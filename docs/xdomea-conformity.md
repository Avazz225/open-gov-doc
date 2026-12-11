# xdomea-Konformität von OG Doc

> **Stand P105-S36** (Kandidat 3 abgeschlossen,
> [ADR 0285](adr/0285-xdomea-completion-aussonderung-abgabe-conformity-scoping.md); FVDaten seit P105-S36,
> [ADR 0287](adr/0287-integration-surface-for-fachverfahren-scoping.md)). Die Daten dieser Seite
> stehen maschinenlesbar in `libs/dms-xdomea/src/dms_xdomea/conformity.py`. archival-service liefert sie als
> JSON unter `GET /xdomea/conformity` (CLI: `dms xdomea conformity`), mit Produkt und Version.

**Selbsterklärung von OG Doc.** xdomea kennt kein amtliches Zertifizierungsverfahren; OG Doc beansprucht
keine Zertifizierung.

## Versionen

- **Erzeugt:** xdomea **4.0.0** (Standard) und **3.1.0**, pro Archiv bzw. Empfänger wählbar.
- **Gelesen:** 3.0.0, 3.1.0 und 4.0.0. 3.0.0 ist bei der KoSIT abgelaufen und wird nicht mehr erzeugt.
- **Schemaprüfung:** Jede erzeugte Nachricht wird vor dem Versand gegen das amtliche Schema ihrer Version
  geprüft. Jede empfangene Nachricht wird vor der Verarbeitung gegen das Schema ihrer eigenen Version
  geprüft. Die Schemas liegen unverändert bei; es gibt keinen Netzzugriff.

## Nachrichten

Stand der Spalte „Umsetzung":
- **Produkt:** in den Abläufen von OG Doc verwendet;
- **Bibliothek:** erzeugt und gelesen, gegen beide Schemas getestet, noch nicht in einem Ablauf (zurzeit
  keine);
- **nicht unterstützt.**

| Code | Nachricht | Zweck | OG Doc | Erzeugt | Gelesen | Umsetzung |
|---|---|---|---|---|---|---|
| 0301 | Aktenplan.Aktenplan.0301 | Austausch eines Aktenplans mit seinen Einheiten | sendet, empfängt | 3.1.0, 4.0.0 | 3.1.0, 4.0.0 | Produkt (seit P109-S6b: Empfang füllt den Entwurf, Freigabe durch die Verwaltung; die freigegebene Fassung wird als 0301 erzeugt) |
| 0302 | Aktenplan.EmpfangBestaetigen.0302 | Empfangsbestätigung eines Aktenplans | sendet, empfängt | 3.1.0, 4.0.0 | 3.1.0, 4.0.0 | Produkt (seit P109-S6b, wenn die 0301 sie verlangt) |
| 0401 | Abgabe.Abgabe.0401 | Abgabe von Schriftgut an eine andere Behörde | sendet, empfängt | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (Export in 4.0.0 oder 3.1.0 seit P105-S15; jede Abgabe wird für die Bestätigungen vermerkt) |
| 0402 | Abgabe.ImportBestaetigen.0402 | Importbestätigung einer Abgabe, je Objekt | sendet, empfängt | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (seit P105-S15): nach jedem Import gesendet; die Bestätigung des Empfängers wird der Abgabe zugeordnet, gelöscht wird nichts |
| 0403 | Abgabe.EmpfangBestaetigen.0403 | Empfangsbestätigung einer Abgabe | sendet, empfängt | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (seit P105-S15), wie 0402 |
| 0501 | Aussonderung.Anbieteverzeichnis.0501 | Anbieten fälliger Akten, Vorgänge und Dokumente | sendet | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (seit P105-S14) |
| 0502 | Aussonderung.Bewertungsverzeichnis.0502 | Bewertung des Archivs je Objekt | empfängt | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (seit P105-S14) |
| 0503 | Aussonderung.Aussonderung.0503 | Übergabe der archivwürdigen Objekte mit Inhalt | sendet | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt: Übergabe an das zuständige Archiv, voll und vereinfacht (seit P105-S14); Umlaufmappen auch in den eigenen Archivspeicher |
| 0504 | Aussonderung.AnbietungEmpfangBestaetigen.0504 | Empfangsbestätigung zum Anbieteverzeichnis | empfängt | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (seit P105-S14) |
| 0505 | Aussonderung.BewertungEmpfangBestaetigen.0505 | Empfangsbestätigung zum Bewertungsverzeichnis | sendet | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (seit P105-S14) |
| 0506 | Aussonderung.AussonderungImportBestaetigen.0506 | Importbestätigung des Archivs je Objekt, mit Archivkennung | empfängt | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (seit P105-S14) |
| 0507 | Aussonderung.AussonderungEmpfangBestaetigen.0507 | Empfangsbestätigung zur Aussonderung | empfängt | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (seit P105-S14) |
| 0511-0515 | Aktenplan zur Bewertung, Bewertungskatalog | Bewertung eines ganzen Aktenplans durch das Archiv | – | – | – | nicht unterstützt (zurückgestellt, ADR 0293) |
| 0601 | FVDaten.DokumentAktualisieren.0601 | Neue Version und Betreff eines Dokuments | empfängt | – | 4.0.0 | Produkt (seit P105-S36): eine Datei wird immer eine neue Version, OG Doc überschreibt keine |
| 0602 | FVDaten.SGOAnsehen.0602 | Dokument ansehen | empfängt | – | 4.0.0 | Produkt (seit P105-S37): Antwort mit dem Direktlink und der Versionsnummer |
| 0603 | FVDaten.SGOBearbeiten.0603 | Dokument bearbeiten | empfängt | – | 4.0.0 | Produkt (seit P105-S37): Direktlink, nur mit Schreibrecht der Anbindung |
| 0604 | FVDaten.SGOErstellen.0604 | Akte, Vorgang oder Dokument anlegen | empfängt | – | 4.0.0 | Produkt (seit P105-S36): Akte/Vorgang als Ordner, Dokument mit Primärdokument; eine wiederholte `FachverfahrenObjektID` liefert das schon angelegte Objekt |
| 0605 | FVDaten.SGOAblegen.0605 | Dokument mit Primärdokument ablegen | empfängt | – | 4.0.0 | Produkt (seit P105-S36): immer ein neues Dokument, wie der Standard verlangt |
| 0606 | FVDaten.SGODrucken.0606 | Schriftgutobjekt drucken | empfängt | – | 4.0.0 | Produkt (seit P105-S37): kein Serverdruck; Antwort mit dem Direktlink, aus dem gedruckt wird; der genannte Drucker wird zurückgemeldet, nicht angesteuert |
| 0607 | FVDaten.ProtokolleintragErstellen.0607 | Protokolleintrag zu einem Objekt | empfängt | – | 4.0.0 | Produkt (seit P105-S37): Eintrag im Audit-Protokoll des Objekts mit Bearbeiter, Datum, Uhrzeit und Notiz |
| 0608 | FVDaten.SGOSuchen.0608 | Schriftgutobjekte suchen | empfängt | – | 4.0.0 | Produkt (seit P105-S37): Dokumente, die die Anbindung lesen darf; Titel, Metadaten und Volltext, höchstens 100 Treffer |
| 0609 | FVDaten.MetadatenAnlegen.0609 | Metadaten eines Objekts anlegen | empfängt | – | 4.0.0 | Produkt (seit P105-S36): Attribute eines Dokuments oder Ordners, in die Typen des Objekttyps umgewandelt; ein vorhandenes wird nicht überschrieben |
| 0610 | FVDaten.MetadatenAktualisieren.0610 | Metadaten eines Objekts ändern | empfängt | – | 4.0.0 | Produkt (seit P105-S36): Attribute eines Dokuments oder Ordners, nur vorhandene |
| 0611 | FVDaten.MetadatenAnsehen.0611 | Metadaten eines Objekts lesen | empfängt | – | 4.0.0 | Produkt (seit P105-S36): Attribute eines Dokuments oder Ordners; die Werte stehen in der Importbestätigung |
| 0612 | FVDaten.MetadatenLoeschen.0612 | Metadaten eines Objekts löschen | empfängt | – | 4.0.0 | Produkt (seit P105-S36): Attribute eines Dokuments oder Ordners |
| 0613 | FVDaten.SGOLoeschenMarkieren.0613 | Zum Löschen markieren | empfängt | – | 4.0.0 | Produkt (seit P105-S37): in den Papierkorb (wiederherstellbar, regulärer Löschweg), mit Vier-Augen-Freigabe, wenn konfiguriert; Rückgabe `ZumLoeschenMarkiert` |
| 0614-0628, 0631, 0632 | FVDaten (Löschstatus, Vertretung, Zuständigkeit, Konfiguration u. a.) | Weitere Nachrichten der Gruppe | – | – | – | nicht unterstützt (nicht im Umfang von ADR 0287); mit einer Ablehnung beantwortet |
| 0629 | FVDaten.EmpfangBestaetigen.0629 | Empfangsbestätigung an das Fachverfahren | sendet | 4.0.0 | – | Produkt (seit P105-S36), wenn angefordert |
| 0630 | FVDaten.ImportBestaetigen.0630 | Importbestätigung je Objekt mit DMS-ID und Rückgabeparametern | sendet | 4.0.0 | – | Produkt (seit P105-S36), wenn angefordert, bei 0611 immer; auch für Ablehnungen |

## FVDaten-Rückmeldungen

Jede FVDaten-Antwort (0630) trägt eine allgemeine Rückmeldung (Codeliste Allgemeine Rückmeldung 1.1) und je Objekt
`Erfolgreich`, die DMS-ID, Rückgabeparameter und bei einem Fehler einen spezifischen Code. Allgemein: `0000000`
ausgeführt, `0000008` kein gültiges FVDaten 4.0.0, `0000009` bereits verarbeitet (`nachrichtenUUID`), `0000010`/`0000011`
Stapellänge falsch. Fehlen der Anbindung Rechte an einem Objekt, steht das je Objekt als Freitext „0000004: …“ (ein
Objekt darf laut Schema nur spezifische Codes tragen). Nicht ausgeführte Nachrichten der Gruppe werden mit einem Freitext
beantwortet, der sie nennt.

| Nachricht | Code | Wann |
|---|---|---|
| 0601 DokumentAktualisieren | 0601001 | Das Dokument gibt es nicht (oder es ist ein Ordner). |
| 0601 DokumentAktualisieren | 0601002 | Der Ablageort ist kein gültiges Verzeichnis. |
| 0601 DokumentAktualisieren | 0601003 | Die URL des Ablageorts ist ungültig oder gesperrt. |
| 0601 DokumentAktualisieren | 0601004 | Die Datei liegt nicht am Ablageort. |
| 0601 DokumentAktualisieren | 0601005 | Die neue Version wurde abgelehnt (gesperrt, Viren, Speicher). |
| 0601 DokumentAktualisieren | 0601007 | Der neue Titel wurde abgelehnt. |
| 0602 SGOAnsehen | 0602001 | Das Dokument gibt es nicht. |
| 0602 SGOAnsehen | 0602003 | Die Versionsnummer gibt es nicht. |
| 0603 SGOBearbeiten | 0603001 | Das Dokument gibt es nicht. |
| 0603 SGOBearbeiten | 0603003 | Die Versionsnummer gibt es nicht. |
| 0604 SGOErstellen | 0604001 | Das übergeordnete Objekt gibt es nicht. |
| 0604 SGOErstellen | 0604003 | Objekt abgelehnt, oder ein Dokument hat kein lesbares Primärdokument. |
| 0605 SGOAblegen | 0605001 | Den Ordner, in den abgelegt wird, gibt es nicht. |
| 0605 SGOAblegen | 0605002 | Der Ablageort ist kein gültiges Verzeichnis. |
| 0605 SGOAblegen | 0605003 | Die URL des Ablageorts ist ungültig oder gesperrt. |
| 0605 SGOAblegen | 0605004 | Die Datei liegt nicht am Ablageort (oder es gibt kein Primärdokument). |
| 0605 SGOAblegen | 0605005 | Das Dokument wurde abgelehnt (z. B. Virenfund, Pflichtattribute). |
| 0606 SGODrucken | 0606001 | Das Objekt gibt es nicht. |
| 0606 SGODrucken | 0606006 | Die Versionsnummer gibt es nicht. |
| 0607 ProtokolleintragErstellen | 0607001 | Das Objekt gibt es nicht. |
| 0607 ProtokolleintragErstellen | 0607002 | Bearbeiter oder Notiz fehlen oder sind zu lang. |
| 0608 SGOSuchen | – | kein spezifischer Fehler; ohne Treffer der Parameter `Treffer` = 0 |
| 0609 MetadatenAnlegen | 0609001 | Das Objekt gibt es nicht. |
| 0609 MetadatenAnlegen | 0609002 | Der Name ist leer oder „Kennzeichen“. |
| 0609 MetadatenAnlegen | 0609005 | Der Wert passt nicht zum Attributtyp. |
| 0609 MetadatenAnlegen | 0609006 | Das Metadatum gibt es schon. |
| 0609 MetadatenAnlegen | 0609008 | Der Wert fehlt. |
| 0610 MetadatenAktualisieren | 0610001 | Das Objekt gibt es nicht. |
| 0610 MetadatenAktualisieren | 0610002 | Das Metadatum gibt es nicht (oder der Name ist „Kennzeichen“). |
| 0610 MetadatenAktualisieren | 0610004 | Der Wert passt nicht zum Attributtyp. |
| 0610 MetadatenAktualisieren | 0610007 | Der Wert fehlt. |
| 0611 MetadatenAnsehen | 0611001 | Das Objekt gibt es nicht. |
| 0611 MetadatenAnsehen | 0611002 | Das Metadatum gibt es nicht. |
| 0612 MetadatenLoeschen | 0612001 | Das Objekt gibt es nicht. |
| 0612 MetadatenLoeschen | 0612002 | Das Metadatum gibt es nicht. |
| 0612 MetadatenLoeschen | 0612003 | Das Löschen wurde abgelehnt. |
| 0613 SGOLoeschenMarkieren | 0613001 | Das Objekt gibt es nicht. |
| 0613 SGOLoeschenMarkieren | 0613002 | Das Objekt kann nicht markiert werden (gesperrt, Aufbewahrung, Legal Hold). |

## Festlegungen

- **Bewertung (0502):**
  - A (archivwürdig): das Objekt wird übergeben (0503) und erst nach der Importbestätigung (0506)
    gelöscht;
  - V (vernichten): das Objekt wird nach der Bewertung gelöscht;
  - B (noch zu bewerten): gilt als nicht entschieden. Das Objekt bleibt gesperrt und wird angezeigt.
- **Einzeln fällige Dokumente:**
  - 3.1.0: eigenes Schriftgutobjekt;
  - 4.0.0: kennt kein Dokument auf oberster Ebene. Das Dokument steht dort in einem Vorgang, der seinen
    Ordner vertritt und als Kontextobjekt gekennzeichnet ist.
- **Zuordnung der Antworten:**
  - 4.0.0: über `UUIDUrsprungsnachricht` und die Prozess-ID;
  - 3.1.0: über die Prozess-ID; bei Abgaben zusätzlich über die Version, und wiederholte Abgaben
    desselben Objekts nach der noch offenen;
  - Objekte über ihre gleichbleibende xdomea-UUID.
- **Importbestätigung:** 0401 und 0503 fordern sie immer an; beide Schemas schreiben das fest vor.
- **Codelisten:**
  - Nachrichtentyp 2.0 (3.1.0) bzw. 3.0 (4.0.0);
  - Aussonderungsart 1.0 (A, B, V);
  - Bewertungsvorschlag 1.0 (A, V);
  - Dateiformat 1.0, für die von OG Doc erzeugten Formate; sonst Code 100 mit dem Medientyp als
    `SonstigerName`.
- **Kontakte (4.0.0, P108-S5b):** `Kontakt` an Akte und Vorgang, `WeitererKontakt` am Dokument, aus den
  Verknüpfungen des Adressbuchs; `Rolle` „Absender", „Empfänger" oder „Beteiligter: <Bezeichnung>";
  Erreichbarkeit nach Codeliste Version 3 (01 E-Mail, 02 Telefon, 03 Mobil, 04 Fax, 07 Sonstiges für
  beBPo, 08 De-Mail, 09 Web). Gesendet in 0503 und 0401 (mit Metadaten), nicht in der 0501; 3.1.0 ohne
  Kontakte. Beim Import werden sie mit dem Adressbuch abgeglichen oder angelegt und verknüpft.
- **Medium und Standort (P108-S6b):** `Medium` (Codeliste Version 1.0: 001 Elektronisch, 002 Hybrid,
  003 Papier) an jedem Schriftgutobjekt in 0501, 0503 und 0401 (mit Metadaten); bei Containern aus den
  Dokumenten darunter abgeleitet. `Standort` an der Akte nennt die Standorte ihrer Papierstücke. Ein
  Papierstück ist ein `Dokument` ohne `Version`. Beim Import wird ein `Dokument` mit `Medium` Papier
  ohne Datei zum Papierstück; ein einzelner `Standort` der Akte wird über die Werteliste „Standorte"
  zugeordnet.
- **Aktenplaneinheit (P109-S6):** eine Akte an einer Einheit des Aktenplans trägt in 0501, 0503 und
  0401 (mit Metadaten) `Aktenplaneinheit` (Kennzeichen, Inhaltsangabe) und ihr erzeugtes Aktenzeichen
  als `Kennzeichen`. Die Aussonderungsart kommt aus der aktuell freigegebenen Einheit; A und V gehen als
  `Bewertungsvorschlag` mit, B (bewerten) ohne Vorschlag. Beim Import wird die Einheit gelesen, aber
  noch keiner Einheit zugeordnet.
- **Transport:** Herunter- und Hochladen in der Oberfläche bzw. der Kommandozeile sowie ein überwachter
  Austauschordner. XTA 2 wird nicht unterstützt (Kandidat 12).
- **XJustiz** (`nachricht.gds.uebermittlungSchriftgutobjekte.0005005`) wird gesendet und empfangen, ist
  aber nicht Teil dieser Matrix.

## Prüfung

- **Bibliothek** `libs/dms-xdomea`, `tests/test_messages.py`:
  - jede Nachricht der Tabelle in 3.1.0 und 4.0.0 erzeugt, gegen das Schema geprüft und zurückgelesen;
  - Antworten je Objekt (Bewertung, Erfolg/Misserfolg, Archivkennung);
  - die Regeln (kein Dokument auf oberster Ebene in 4.0.0, nur gültige Codes, Pflicht-Bezug in
    4.0.0-Antworten).
- **archival-service** `tests/test_aussonderung.py` (P105-S14): Läufe im vollen Verfahren (4.0.0) und im
  vereinfachten Verfahren (3.1.0) mit Antworten des Archivs. Geprüft werden auch das Löschen erst nach
  der Antwort, nicht zuordenbare Antworten, der Austauschordner und der Abbruch.
- **archival-service** (P105-S15): Bestätigungen von Abgaben in beiden Richtungen und in beiden
  Versionen, wiederholte Abgaben eines Objekts, der Export in 3.1.0.
- **Archiv-Simulator** (`infra/xdomea-archive-sim`, mit eigenen Tests): spielt die Gegenstelle über den
  Austauschordner und antwortet in der Version der eingehenden Nachricht.
- **Generalprobe** (P105-S16, über das Gateway mit der Kommandozeile, gegen den Simulator):
  - volles Verfahren in 4.0.0 und in 3.1.0, vereinfachtes Verfahren in 4.0.0 und in 3.1.0;
  - je eine Akte mit Vorgang und Dokumenten sowie ein einzeln fälliges Dokument (in 4.0.0 im
    Kontext-Vorgang);
  - dazu Bewertungen V (gelöscht nach 0502) und B (gesperrt, freigegeben), nicht übernommene Objekte
    (gesperrt, freigegeben) und übernommene Objekte (gelöscht nach 0506, Archivkennung im
    Löschregister);
  - Abgaben in beiden Versionen mit 0403/0402 der Gegenstelle;
  - ein Import mit eigener 0403/0402;
  - keine nicht zuordenbaren Antworten.
- **Absender:** in jeder Nachricht steht die eigene Behörde aus der Konfiguration, ohne Angabe „OG Doc".
