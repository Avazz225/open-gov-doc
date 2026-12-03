# Vorlage 04: xdomea FVDaten senden

`fvdaten_sender.py` baut eine xdomea-4.0.0-Nachricht der Gruppe „Fachverfahrensdaten austauschen“ und
sendet sie an OG Doc:

- **SGOErstellen (0604)** legt eine Akte unter einem Ordner an;
- **SGOAblegen (0605)**, mit `--datei`, legt ein Dokument samt Datei ab.

Danach wertet es die Importbestätigung (0630) aus: die neue DMS-ID, den Erfolg, Fehlercodes und
Rückgabeparameter.

Die Nachricht wird mit der Standardbibliothek gebaut und ist gegen das amtliche Schema gültig (die Tests
prüfen das). Dateien heißen im Paket `<UUID>_<Name>`, wie xdomea es verlangt.

## Zwei Wege

**Austauschordner** (in der admin-ui unter „xdomea FVDaten“ für die Anbindung eingerichtet):

```bash
python fvdaten_sender.py --austauschordner /srv/fvdaten/bauamt --eltern <Ordner-ID> \
    --fv-id BA-2026-0815 --betreff "Bauantrag Musterweg 1"
```

Die Nachricht wird unter einem temporären Namen in `eingang/` geschrieben und dann umbenannt, damit OG Doc
nur vollständige Dateien liest. Eine Datei kommt in ein eigenes Unterverzeichnis, das die Nachricht als
`Ablageort` nennt. Die Antwort erscheint als `ausgang/<nachrichtenUUID>_0630.xml`.

**HTTP:**

```bash
export OGDOC_URL=https://dms.example OGDOC_CLIENT_ID=fv-bauamt OGDOC_CLIENT_SECRET=…
python fvdaten_sender.py --http --eltern <Akten-ID> --fv-id D-0815-1 --betreff Lageplan --datei lageplan.pdf
```

Mit Datei wird ein ZIP gesendet (Nachricht und Datei unter `<Ablageort>/`). Die Antwort ist die HTTP-Antwort.

## Was OG Doc außerdem annimmt

0601 DokumentAktualisieren, 0602/0603 Ansehen/Bearbeiten, 0606 Drucken, 0607 Protokolleintrag, 0608
Suchen, 0609–0612 Metadaten und 0613 Löschmarkierung. Ausgeführt wird jeweils mit den Rechten der
Anbindung. Eine Nachricht mit bekannter `nachrichtenUUID` lehnt OG Doc als bereits verarbeitet ab
(`0000009`). Alle Codes und Abweichungen stehen in
[docs/xdomea-conformity.md](../../../docs/xdomea-conformity.md).
