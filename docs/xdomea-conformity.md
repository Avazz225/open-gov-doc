# xdomea-Konformität von OG Doc

> **Entwurf, Stand P105-S14.** Die endgültige Fassung erscheint mit P105-S16, wenn alle Nachrichten
> in den Abläufen von OG Doc verwendet werden
> ([ADR 0285](adr/0285-xdomea-completion-aussonderung-abgabe-conformity-scoping.md)). Die Daten dieser
> Seite stehen maschinenlesbar in `libs/dms-xdomea/src/dms_xdomea/conformity.py`; ab P105-S16 liefert
> archival-service sie als JSON unter `GET /xdomea/conformity`.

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
- **Bibliothek:** erzeugt und gelesen, gegen beide Schemas getestet, Einbindung in der genannten Session;
- **nicht unterstützt.**

| Code | Nachricht | Zweck | OG Doc | Erzeugt | Gelesen | Umsetzung |
|---|---|---|---|---|---|---|
| 0401 | Abgabe.Abgabe.0401 | Abgabe von Schriftgut an eine andere Behörde | sendet, empfängt | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (Export bisher 4.0.0; 3.1.0 ab P105-S15) |
| 0402 | Abgabe.ImportBestaetigen.0402 | Importbestätigung einer Abgabe, je Objekt | sendet, empfängt | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Bibliothek (P105-S15) |
| 0403 | Abgabe.EmpfangBestaetigen.0403 | Empfangsbestätigung einer Abgabe | sendet, empfängt | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Bibliothek (P105-S15) |
| 0501 | Aussonderung.Anbieteverzeichnis.0501 | Anbieten fälliger Akten, Vorgänge und Dokumente | sendet | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (seit P105-S14) |
| 0502 | Aussonderung.Bewertungsverzeichnis.0502 | Bewertung des Archivs je Objekt | empfängt | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (seit P105-S14) |
| 0503 | Aussonderung.Aussonderung.0503 | Übergabe der archivwürdigen Objekte mit Inhalt | sendet | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt: Übergabe an das zuständige Archiv, voll und vereinfacht (seit P105-S14); Umlaufmappen auch in den eigenen Archivspeicher |
| 0504 | Aussonderung.AnbietungEmpfangBestaetigen.0504 | Empfangsbestätigung zum Anbieteverzeichnis | empfängt | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (seit P105-S14) |
| 0505 | Aussonderung.BewertungEmpfangBestaetigen.0505 | Empfangsbestätigung zum Bewertungsverzeichnis | sendet | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (seit P105-S14) |
| 0506 | Aussonderung.AussonderungImportBestaetigen.0506 | Importbestätigung des Archivs je Objekt, mit Archivkennung | empfängt | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (seit P105-S14) |
| 0507 | Aussonderung.AussonderungEmpfangBestaetigen.0507 | Empfangsbestätigung zur Aussonderung | empfängt | 3.1.0, 4.0.0 | 3.0.0, 3.1.0, 4.0.0 | Produkt (seit P105-S14) |
| 0511-0515 | Aktenplan zur Bewertung, Bewertungskatalog | Austausch von Aktenplan und Bewertungskatalog | – | – | – | nicht unterstützt (folgt mit Kandidat 9) |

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
  - 3.1.0: über die Prozess-ID;
  - Objekte über ihre gleichbleibende xdomea-UUID.
- **Importbestätigung:** 0401 und 0503 fordern sie immer an; beide Schemas schreiben das fest vor.
- **Codelisten:**
  - Nachrichtentyp 2.0 (3.1.0) bzw. 3.0 (4.0.0);
  - Aussonderungsart 1.0 (A, B, V);
  - Bewertungsvorschlag 1.0 (A, V);
  - Dateiformat 1.0, für die von OG Doc erzeugten Formate; sonst Code 100 mit dem Medientyp als
    `SonstigerName`.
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
- **Ab P105-S15** spielt ein Archiv-Simulator die Gegenstelle. **Ab P105-S16** gehören vollständige
  Durchläufe gegen ihn in beiden Versionen zur Prüfung.
