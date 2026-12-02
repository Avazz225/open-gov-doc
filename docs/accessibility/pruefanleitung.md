# Prüfanleitung Barrierefreiheit – OG Doc

Für Prüfstellen und Beschaffende, die OG Doc nach BITV 2.0 bzw. EN 301 549 (WCAG 2.1 AA, dazu die
A/AA-Kriterien neu in WCAG 2.2) prüfen. Die Testumgebung bringt Konten und Inhalte mit, damit jede
Ansicht mit realistischen Daten geprüft werden kann. Die Bewertung des Herstellers steht in der
[Selbstbewertung](selbstbewertung.md), die veröffentlichte Erklärung in jeder App unter
`/barrierefreiheit/`.

## 1. Testumgebung einrichten

1. Den Stack starten (`infra/`): `docker compose up -d`.
2. Die Testdaten einspielen, einmalig; ein zweiter Lauf ändert nichts:

   ```
   docker compose --profile a11y-demo run --rm a11y-demo-seed
   ```

   Das Kennwort der Demo-Konten setzt `A11Y_DEMO_PASSWORD` (Standard `Demo-1234!`). Angelegt werden die
   Konten, Rollen und Inhalte unten, außerdem der Kontakt der Erklärung, falls noch keiner eingetragen
   ist.
3. Die Apps im Browser **über `localhost`** öffnen, nicht über `127.0.0.1`: die Anmeldung ist nur für
   diese Herkunft freigegeben.

| App | Adresse | Wofür |
|---|---|---|
| Arbeitsoberfläche | http://localhost:3000 | Ordner, Dokumente, Vorgänge, Suche |
| Administration | http://localhost:3001 | Nutzende, Rollen, Einstellungen |
| Prozess-Designer | http://localhost:3002 | Prozesse und Entscheidungstabellen |
| Migrationskonsole | http://localhost:3004 | Transfers, Importläufe |
| Prüf- und Freigabeoberfläche | http://localhost:3005 | Aufgaben, Freigaben |
| Office-Add-in | http://localhost:3006 | Aufgabenbereich in Word; im Browser nur Hilfe und Erklärung |
| Anmeldung über SSO (Keycloak) | http://localhost:8080/realms/dms/account | Die Anmeldeseite des Identitätsdienstes |

### Konten

| Konto | Rolle in der Testumgebung | Für |
|---|---|---|
| `demo.sachbearbeitung` | bearbeitet Dokumente und Vorgänge im Demo-Ordner | Arbeitsoberfläche |
| `demo.lesen` | liest nur | Arbeitsoberfläche: was beim reinen Lesen fehlt bzw. gesperrt ist |
| `demo.pruefung` | bearbeitet, übernimmt Prüfaufgaben | Prüf- und Freigabeoberfläche |
| `demo.verwaltung` | alle Verwaltungsrollen | Administration, Migrationskonsole, Prozess-Designer |

### Inhalte

- Ordner **Barrierefreiheit-Demo** mit den Unterordnern „Bauantrag Musterstraße 12“, „Haushalt 2027“ und
  „Ablage“.
- Im Bauantrag:
  - die PDF „Bauantrag Musterstraße 12“ in zwei Versionen mit einer Anmerkung;
  - die Textdatei „Stellungnahme Tiefbauamt“.
- Im Haushalt: die PDF „Haushaltsplan-Entwurf 2027“.
- Der Prozess **Demo: Prüfung und Freigabe** mit den Schritten „Antrag prüfen“ und „Bescheid freigeben“.
- Der Vorgang „Bauantrag Musterstraße 12“, der bei „Antrag prüfen“ wartet.

## 2. Hilfsmittel und Einstellungen

- **Screenreader:**
  - Windows: NVDA (aktuell) mit Firefox oder Chrome, JAWS mit Chrome oder Edge;
  - Linux: Orca mit Firefox;
  - das Office-Add-in in Word für Windows (Aufgabenbereich) mit NVDA oder JAWS.
- **Vergrößerung:** Browser-Zoom 200 % und 400 % (entspricht 320 px Breite); Windows-Lupe oder ZoomText.
- **Darstellung:** im Kontomenü „hell“, „dunkel“ und „kontrastreich“. Ohne Auswahl folgt OG Doc dem
  Farbschema des Systems. Windows-Kontrastdesigns werden vom Browser angewandt.
- **Bewegung:** „Animationen reduzieren“ im System. OG Doc schaltet seine Übergänge dann ab.
- **Textabstand:** ein Lesezeichen-Skript für WCAG 1.4.12; die automatisierte Probe setzt dieselben
  Werte.
- **Nur Tastatur:** die Maus beiseitelegen. Jede Funktion muss erreichbar sein, auch Ziehen und Zeichnen
  (siehe unten).

## 3. Prüfaufgaben je App

Jede App hat dieselben Grundelemente, an denselben Stellen:
- „Zum Inhalt springen“ als erstes Element;
- Kopfzeile mit Seitentitel und Kontomenü;
- Hauptnavigation;
- **Hilfe** und **Barrierefreiheit** unter der Anmeldung und im Kontomenü.

### Arbeitsoberfläche (`demo.sachbearbeitung`, dann `demo.lesen`)

1. **Anmelden.** Fehlermeldung bei falschem Kennwort; Kennwortmanager und Einfügen funktionieren.
2. **Navigieren.** Mit der Icon-Leiste die Bereiche wechseln; der Seitentitel nennt den Bereich, der
   Wechsel wird angesagt.
3. **Ordner.** „Barrierefreiheit-Demo“ → „Bauantrag Musterstraße 12“ öffnen. In der Ansicht „Baum“
   klappen Knöpfe die Ordner auf und zu, ihr Zustand wird angesagt; die Pfadleiste führt zurück.
4. **Dokument.**
   - Die PDF öffnen: Vorschau, Metadaten, Versionen (Version 1 und 2).
   - Die Anmerkung lesen und eine neue anlegen, ohne Maus: Formular „Bereich“ bzw. Text markieren über
     die Suche im Text.
5. **Dokument-Reiter.** Mehrere Dokumente öffnen, zwischen den Reitern mit den Pfeiltasten wechseln,
   einen mit `Entf` schließen.
6. **Bereiche anpassen.** Einen Trenner mit `Tab` erreichen und die Bereiche mit den Pfeiltasten breiter
   oder schmaler machen; „Standardanordnung“ stellt sie zurück.
7. **Kontextmenü.** Auf einem Dokument `Menütaste` oder `Umschalt+F10`; „Verschieben nach …“ verschiebt
   ohne Ziehen.
8. **Hochladen.** Dialog mit Dateiauswahl. Der Fokus bleibt im Dialog, `Escape` schließt ihn, der Fokus
   kehrt zurück.
9. **Suche.** „Musterstraße“ suchen; die Anzahl der Treffer wird angesagt.
10. **Löschen.** Ein Dokument in den Papierkorb legen und wiederherstellen.
11. **Vorgang.** Unter „Umlaufmappen“ den Bauantrag öffnen.
12. **Nur Lesen.** Als `demo.lesen` dasselbe ansehen. Bearbeitende Bedienelemente fehlen oder sind als
    nicht verfügbar gekennzeichnet.
13. **Darstellung.** Alles in „dunkel“ und „kontrastreich“ wiederholen, bei 200 % und 400 % Zoom.

### Prüf- und Freigabeoberfläche (`demo.pruefung`)

1. In der Aufgabenliste „Antrag prüfen“ des Vorgangs finden (Tabelle mit Spaltenköpfen).
2. Die Aufgabe beanspruchen, den Vorgang öffnen, die Aufgabe abschließen; danach erscheint „Bescheid
   freigeben“.
3. Die Reiter Aufgaben, Freigaben, Team und Vorgänge durchgehen. Der aktive Reiter ist als aktuell
   angesagt.

### Administration (`demo.verwaltung`)

1. **Seitenleiste.** Gruppen auf- und zuklappen. Mit „Seite suchen“ eine Seite finden; die Anzahl der
   Treffer wird angesagt.
2. **Nutzende & Rollen.** Ein Konto ansehen. Formularfehler provozieren, etwa ein zu kurzes Kennwort beim
   Zurücksetzen: Die Meldung steht am Formular.
3. **Barrierefreiheit** (Compliance). Kontakt und Schlichtungsstelle eintragen und speichern; die
   Erklärung in einer anderen App zeigt sie.
4. **Breite Tabellen.** Etwa unter Überwachung oder Berichte: Der Tabellenbereich ist mit `Tab`
   erreichbar und scrollt mit den Pfeiltasten.
5. **Schmale Ansicht.** Unter 768 px wird die Seitenleiste zur Schublade: öffnen, mit `Escape`
   schließen.

### Prozess-Designer (`demo.verwaltung`)

1. „Demo: Prüfung und Freigabe“ öffnen.
2. „Ablauf als Liste“ wählen, die **konforme Alternative zur Zeichenfläche**:
   - einen Schritt nach „Antrag prüfen“ einfügen und benennen;
   - verbinden, trennen, löschen;
   - die Eigenschaften öffnen.
3. Zur Zeichenfläche zurück: Die Änderung ist dort sichtbar. Auf der Zeichenfläche selbst gelten
   `Strg+F`, `E`, `R`, `Entf`, Pfeile und `Strg+Z`. Sie ist als Anwendung beschriftet; ihre Elemente
   haben keine eigenen Namen, dafür steht die Listenansicht.
4. Eine Entscheidungstabelle (DMN) öffnen und Zellen bearbeiten.

### Migrationskonsole (`demo.verwaltung`)

Die Reiter Transfers, Gepaarte Installationen und Importläufe; Tabellen und Formulare wie in der
Administration.

### Office-Add-in

In Word den Aufgabenbereich laden (Manifest siehe `docs/services/office-addin.md`), anmelden, ein
Dokument aus dem Demo-Ordner öffnen und eine neue Version speichern. Die Sprache folgt der Anzeigesprache
von Word. Hilfe und Erklärung öffnen auch im normalen Browser.

### Erzeugte PDF-Dokumente

1. Folgende PDFs erzeugen:
   - in der Arbeitsoberfläche den Bauantrag über das Kontextmenü „als PDF exportieren“ (mit
     Verlaufsblatt);
   - einen Ordner exportieren (mit Inhaltsverzeichnis);
   - ein Trennblatt für Stapelscans;
   - einen Bericht (Administration → Berichte → PDF).
2. Die Hilfe-PDF jeder App unter `/hilfe.pdf` prüfen.
3. Prüfen mit PAC oder veraPDF (PDF/UA-1): getaggt, Sprache, Titel, Überschriften, Tabellen mit
   Kopfzellen, Figuren mit Alternativtext, Seitenzahlen und Stempel als Artefakte.
4. Von Nutzenden hochgeladene PDFs sind deren Inhalte. OG Doc weist beim Export auf nicht getaggte
   Dateien hin.

### Anmeldung über SSO

Die Anmeldeseite des Identitätsdienstes (Keycloak) ist deutsch (`lang="de"`) und heißt „Anmeldung bei
OG Doc“. Ein eigenes Design hat OG Doc dafür nicht; die Seite ist Keycloaks Standarddesign.

## 4. Tastenkürzel

| Taste | Wirkung |
|---|---|
| `Tab` / `Umschalt+Tab` | nächstes bzw. vorheriges Bedienelement |
| `Tab` direkt nach dem Laden | „Zum Inhalt springen“ |
| `Eingabe` / `Leertaste` | Knopf, Link oder Eintrag auslösen |
| `Pfeiltasten` | in Reitern, Menüs und Listen, auf Trennern |
| `Entf` | auf einem Dokument-Reiter: Dokument schließen |
| `Menütaste` / `Umschalt+F10` | Kontextmenü auf Ordner oder Dokument |
| `Escape` | Menü, Dialog oder Schublade schließen; der Fokus kehrt zurück |

Es gibt keine Kürzel aus einzelnen Buchstaben, außer auf der BPMN-Zeichenfläche (nur mit Fokus dort).

## 5. Bekannte Einschränkungen

Laut [Selbstbewertung](selbstbewertung.md), Status „teilweise“:
- **2.2.1:** Die Sitzung endet nach ihrer Höchstdauer (Standard 10 Stunden) ohne Vorwarnung. Betreiber
  können sie auf 20 Stunden oder mehr setzen.
- **2.4.5:** Prüf- und Freigabeoberfläche, Migrationskonsole, Prozess-Designer und Office-Add-in haben
  nur einen Weg zu ihren drei bis vier Ansichten, die Hauptnavigation.
- **Prozess-Designer:** seltene Felder der BPMN-/DMN-Werkzeuge bleiben englisch (3.1.2); die Elemente
  der Zeichenfläche haben keine eigenen Namen (4.1.2). Die Alternative ist „Ablauf als Liste“.
- **Erzeugte PDFs:** Umfließen nur in Betrachtern, die getaggte PDFs umfließen lassen (1.4.10).

## 6. Automatisierte Prüfung

```
A11Y_USER=demo.verwaltung A11Y_PASSWORD='Demo-1234!' scripts/a11y-check.sh
```

Der Lauf prüft jede Ansicht aller Apps:
- axe-core in drei Darstellungen bei 1400 px und hell bei 320 px;
- Tastaturgang mit Fokusfolge, Fokusring und Tastaturfallen;
- Umfließen bei 320 px, Zoom 200 %, Textabstand, verdeckter Fokus.

Der Bericht liegt in `.test-results/a11y/`. Er ersetzt die Prüfung mit Hilfsmitteln nicht.

## 7. Befunde melden

An den Kontakt auf der Seite „Barrierefreiheit“ der geprüften Installation. Für den Hersteller bitte
angeben: App, Ansicht und Adresse, Hilfsmittel mit Version, Schritte, erwartetes und tatsächliches
Verhalten, WCAG-Kriterium.
