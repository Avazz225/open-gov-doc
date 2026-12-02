# Erklärung zur Barrierefreiheit – Vorlage für OG Doc

> Erzeugt aus `docs/accessibility/criteria.json` (`tools/a11y-check/generate.mjs`). Die mit
> **[Betreiber]** markierten Angaben trägt die veröffentlichende Stelle ein; in den Apps erscheinen sie aus
> der Einstellung „Barrierefreiheit“ (admin-ui).

[Betreiber: veröffentlichende Stelle] ist bemüht, ihre Anwendung OG Doc im Einklang mit der
Barrierefreie-Informationstechnik-Verordnung (BITV 2.0) barrierefrei zugänglich zu machen.

## Stand der Vereinbarkeit mit den Anforderungen

Diese Anwendung ist wegen der folgenden Unvereinbarkeiten **teilweise vereinbar** mit EN 301 549 V3.2.1 (2021-03); WCAG 2.1 Stufe AA, dazu die A/AA-Kriterien neu in WCAG 2.2.

## Nicht barrierefreie Inhalte

### Arbeitsoberfläche

- **2.2.1 Zeiteinteilung anpassbar:** Die Anmeldung wird im Hintergrund verlängert, solange die Seite offen ist; nach der Höchstdauer der Sitzung (Keycloak „SSO Session Max“, Standard 10 Stunden) ist eine neue Anmeldung nötig, ohne Vorwarnung. Betreiber können die Höchstdauer auf mindestens 20 Stunden setzen (docs/operations/accessibility.md).

### Administration

- **2.2.1 Zeiteinteilung anpassbar:** Die Anmeldung wird im Hintergrund verlängert, solange die Seite offen ist; nach der Höchstdauer der Sitzung (Keycloak „SSO Session Max“, Standard 10 Stunden) ist eine neue Anmeldung nötig, ohne Vorwarnung. Betreiber können die Höchstdauer auf mindestens 20 Stunden setzen (docs/operations/accessibility.md).

### Prüf- und Freigabeoberfläche

- **2.2.1 Zeiteinteilung anpassbar:** Die Anmeldung wird im Hintergrund verlängert, solange die Seite offen ist; nach der Höchstdauer der Sitzung (Keycloak „SSO Session Max“, Standard 10 Stunden) ist eine neue Anmeldung nötig, ohne Vorwarnung. Betreiber können die Höchstdauer auf mindestens 20 Stunden setzen (docs/operations/accessibility.md).
- **2.4.5 Verschiedene Methoden:** Die wenigen Ansichten (drei bis vier) sind über die Hauptnavigation auf jeder Seite erreichbar; ein zweiter Weg (Suche, Übersicht) fehlt.

### Migrationskonsole

- **2.2.1 Zeiteinteilung anpassbar:** Die Anmeldung wird im Hintergrund verlängert, solange die Seite offen ist; nach der Höchstdauer der Sitzung (Keycloak „SSO Session Max“, Standard 10 Stunden) ist eine neue Anmeldung nötig, ohne Vorwarnung. Betreiber können die Höchstdauer auf mindestens 20 Stunden setzen (docs/operations/accessibility.md).
- **2.4.5 Verschiedene Methoden:** Die wenigen Ansichten (drei bis vier) sind über die Hauptnavigation auf jeder Seite erreichbar; ein zweiter Weg (Suche, Übersicht) fehlt.

### Prozess-Designer

- **2.2.1 Zeiteinteilung anpassbar:** Die Anmeldung wird im Hintergrund verlängert, solange die Seite offen ist; nach der Höchstdauer der Sitzung (Keycloak „SSO Session Max“, Standard 10 Stunden) ist eine neue Anmeldung nötig, ohne Vorwarnung. Betreiber können die Höchstdauer auf mindestens 20 Stunden setzen (docs/operations/accessibility.md).
- **2.4.5 Verschiedene Methoden:** Die wenigen Ansichten (drei bis vier) sind über die Hauptnavigation auf jeder Seite erreichbar; ein zweiter Weg (Suche, Übersicht) fehlt.
- **3.1.2 Sprache von Teilen:** bpmn-js, Eigenschaftenbereich und dmn-js sprechen über ein Übersetzungsmodul Deutsch (Palette, Kontext-Pad, Auswahlmenüs, Gruppen, häufige Felder, DMN-Tabelle); seltene Felder und Titel bleiben englisch (z. B. „Move Input“).
- **4.1.2 Name, Rolle, Wert:** Zeichenfläche mit role=application, Namen „BPMN-Zeichenfläche“ und Tastaturhinweis; Ansichtsumschalter und Reiter mit aria-pressed; verschachtelte Knöpfe in Links entfernt. Die Elemente im SVG selbst haben keine eigenen Namen: dafür steht die Listenansicht (P105-S23).

### Office-Add-in

- **2.2.1 Zeiteinteilung anpassbar:** Die Anmeldung wird im Hintergrund verlängert, solange die Seite offen ist; nach der Höchstdauer der Sitzung (Keycloak „SSO Session Max“, Standard 10 Stunden) ist eine neue Anmeldung nötig, ohne Vorwarnung. Betreiber können die Höchstdauer auf mindestens 20 Stunden setzen (docs/operations/accessibility.md).
- **2.4.5 Verschiedene Methoden:** Die wenigen Ansichten (drei bis vier) sind über die Hauptnavigation auf jeder Seite erreichbar; ein zweiter Weg (Suche, Übersicht) fehlt.

### Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)

- **1.4.10 Umfließen:** Die PDFs sind getaggt; Betrachter mit Umfließen-Ansicht (z. B. „Umfließen“/Lesemodus) stellen sie einspaltig dar. Nicht mit allen Betrachtern geprüft.

## Erstellung dieser Erklärung

Die Erklärung beruht auf einer Selbstbewertung des Herstellers (automatisierte Prüfung im Browser,
Tastaturprüfung, Durchsicht nach Prüfschritten). Eine unabhängige Prüfung nach BITV/EN 301 549 liegt
noch nicht vor. [Betreiber: Datum der Erstellung bzw. letzten Überprüfung]

## Barrieren melden: Kontakt zu den Feedback-Kontaktpersonen

[Betreiber: E-Mail-Adresse und/oder Kontaktformular]

## Schlichtungsverfahren

[Betreiber: zuständige Schlichtungsstelle, z. B. die Schlichtungsstelle nach § 16 BGG
(www.schlichtungsstelle-bgg.de) oder die Stelle des Landes]
