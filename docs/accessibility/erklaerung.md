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

- 40 von 56 Kriterien sind noch nicht abschließend geprüft; eine unabhängige Prüfung steht aus.

### Administration

- 41 von 56 Kriterien sind noch nicht abschließend geprüft; eine unabhängige Prüfung steht aus.

### Prüf- und Freigabeoberfläche

- **4.1.2 Name, Rolle, Wert:** Aktiver Reiter mit aria-current, Scroll-Behälter benannt (P105-S22); vollständige Prüfung von Namen/Rollen im Accessibility-Baum folgt mit der Testumgebung (P105-S26).
- 43 von 56 Kriterien sind noch nicht abschließend geprüft; eine unabhängige Prüfung steht aus.

### Migrationskonsole

- **4.1.2 Name, Rolle, Wert:** Aktiver Reiter mit aria-current, Scroll-Behälter benannt (P105-S22); vollständige Prüfung von Namen/Rollen im Accessibility-Baum folgt mit der Testumgebung (P105-S26).
- 43 von 56 Kriterien sind noch nicht abschließend geprüft; eine unabhängige Prüfung steht aus.

### Prozess-Designer

- **3.1.2 Sprache von Teilen:** bpmn-js, Eigenschaftenbereich und dmn-js sprechen über ein Übersetzungsmodul Deutsch (Palette, Kontext-Pad, Auswahlmenüs, Gruppen, häufige Felder, DMN-Tabelle); seltene Felder und Titel bleiben englisch (z. B. „Move Input“).
- **4.1.2 Name, Rolle, Wert:** Zeichenfläche mit role=application, Namen „BPMN-Zeichenfläche“ und Tastaturhinweis; Ansichtsumschalter und Reiter mit aria-pressed; verschachtelte Knöpfe in Links entfernt. Die Elemente im SVG selbst haben keine eigenen Namen: dafür steht die Listenansicht (P105-S23).
- 40 von 56 Kriterien sind noch nicht abschließend geprüft; eine unabhängige Prüfung steht aus.

### Office-Add-in

- 46 von 56 Kriterien sind noch nicht abschließend geprüft; eine unabhängige Prüfung steht aus.

### Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)

- 45 von 56 Kriterien sind noch nicht abschließend geprüft; eine unabhängige Prüfung steht aus.

## Erstellung dieser Erklärung

Die Erklärung beruht auf einer Selbstbewertung des Herstellers (automatisierte Prüfung im Browser,
Tastaturprüfung, Durchsicht nach Prüfschritten). Eine unabhängige Prüfung nach BITV/EN 301 549 liegt
noch nicht vor. [Betreiber: Datum der Erstellung bzw. letzten Überprüfung]

## Barrieren melden: Kontakt zu den Feedback-Kontaktpersonen

[Betreiber: E-Mail-Adresse und/oder Kontaktformular]

## Schlichtungsverfahren

[Betreiber: zuständige Schlichtungsstelle, z. B. die Schlichtungsstelle nach § 16 BGG
(www.schlichtungsstelle-bgg.de) oder die Stelle des Landes]
