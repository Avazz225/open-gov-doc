# Selbstbewertung der Barrierefreiheit – OG Doc

> Erzeugt aus `docs/accessibility/criteria.json` (`tools/a11y-check/generate.mjs`). Nicht von Hand
> ändern.

**Maßstab:** EN 301 549 V3.2.1 (2021-03); WCAG 2.1 Stufe AA, dazu die A/AA-Kriterien neu in WCAG 2.2.

**Art der Bewertung:** Selbstbewertung des Herstellers. Grundlage sind die automatisierte Prüfung im
Browser (`scripts/a11y-check.sh`: axe-core in drei Darstellungen und zwei Breiten, Tastaturgang,
Umfließen, Zoom, Textabstand, verdeckter Fokus), Komponententests und die Durchsicht nach
Prüfschritten. Sie ersetzt keine unabhängige Prüfung nach BITV bzw. EN 301 549; eine Prüfung mit
Screenreadern (NVDA, JAWS, Orca) gehört zu dieser unabhängigen Prüfung
(`docs/accessibility/pruefanleitung.md`).

## Übersicht

| Bereich | erfüllt | teilweise | nicht anwendbar | offen |
|---|---|---|---|---|
| Arbeitsoberfläche | 48 | 1 | 7 | 0 |
| Administration | 48 | 1 | 7 | 0 |
| Prüf- und Freigabeoberfläche | 47 | 2 | 7 | 0 |
| Migrationskonsole | 47 | 2 | 7 | 0 |
| Prozess-Designer | 45 | 4 | 7 | 0 |
| Office-Add-in | 47 | 2 | 7 | 0 |
| Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10) | 16 | 1 | 39 | 0 |

## Kriterien je Bereich

| Kriterium | Stufe | Arbeitsoberfläche | Administration | Prüf- und Freigabeoberfläche | Migrationskonsole | Prozess-Designer | Office-Add-in | Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10) |
|---|---|---|---|---|---|---|---|---|
| 1.1.1 Nicht-Text-Inhalt | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt |
| 1.2.1 Reine Audio- und reine Videoinhalte (aufgezeichnet) | A | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. |
| 1.2.2 Untertitel (aufgezeichnet) | A | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. |
| 1.2.3 Audiodeskription oder Medienalternative (aufgezeichnet) | A | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. |
| 1.2.4 Untertitel (live) | AA | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. |
| 1.2.5 Audiodeskription (aufgezeichnet) | AA | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. |
| 1.3.1 Info und Beziehungen | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt |
| 1.3.2 Bedeutungstragende Reihenfolge | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt |
| 1.3.3 Sensorische Eigenschaften | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt |
| 1.3.4 Ausrichtung | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt |
| 1.3.5 Bestimmung des Zwecks einer Eingabe | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 1.4.1 Benutzung von Farbe | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt |
| 1.4.2 Audio-Steuerelement | A | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. |
| 1.4.3 Kontrast (Minimum) | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt |
| 1.4.4 Textgröße ändern | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt |
| 1.4.5 Bilder eines Textes | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt |
| 1.4.10 Umfließen | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ◐ teilweise |
| 1.4.11 Nicht-Text-Kontrast | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 1.4.12 Textabstand | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 1.4.13 Eingeblendeter Inhalt bei Hover oder Fokus | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 2.1.1 Tastatur | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 2.1.2 Keine Tastaturfalle | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 2.1.4 Tastaturkurzbefehle (Zeichentasten) | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 2.2.1 Zeiteinteilung anpassbar | A | ◐ teilweise | ◐ teilweise | ◐ teilweise | ◐ teilweise | ◐ teilweise | ◐ teilweise | – n. a. |
| 2.2.2 Pausieren, beenden, ausblenden | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 2.3.1 Grenzwert von dreimaligem Blitzen oder weniger | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt |
| 2.4.1 Blöcke umgehen | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 2.4.2 Seite mit Titel | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt |
| 2.4.3 Fokus-Reihenfolge | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 2.4.4 Linkzweck (im Kontext) | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 2.4.5 Verschiedene Methoden | AA | ✓ erfüllt | ✓ erfüllt | ◐ teilweise | ◐ teilweise | ◐ teilweise | ◐ teilweise | – n. a. |
| 2.4.6 Überschriften und Beschriftungen | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt |
| 2.4.7 Fokus sichtbar | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 2.5.1 Zeigergesten | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 2.5.2 Zeigerabbruch | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 2.5.3 Beschriftung im Namen | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 2.5.4 Bewegungsaktivierung | A | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. | – n. a. |
| 3.1.1 Sprache der Seite | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt |
| 3.1.2 Sprache von Teilen | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ◐ teilweise | ✓ erfüllt | ✓ erfüllt |
| 3.2.1 Bei Fokus | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 3.2.2 Bei Eingabe | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 3.2.3 Konsistente Navigation | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 3.2.4 Konsistente Erkennung | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 3.3.1 Fehlerkennzeichnung | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 3.3.2 Beschriftungen oder Anweisungen | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 3.3.3 Fehlerempfehlung | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 3.3.4 Fehlervermeidung (rechtlich, finanziell, Daten) | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 4.1.1 Syntaxanalyse | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt |
| 4.1.2 Name, Rolle, Wert | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ◐ teilweise | ✓ erfüllt | – n. a. |
| 4.1.3 Statusmeldungen | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 2.4.11 Fokus nicht verdeckt (Minimum) | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 2.5.7 Ziehbewegungen | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 2.5.8 Zielgröße (Minimum) | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 3.2.6 Konsistente Hilfe | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt |
| 3.3.7 Redundante Eingabe | A | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |
| 3.3.8 Barrierefreie Authentifizierung (Minimum) | AA | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | ✓ erfüllt | – n. a. |

## Nachweise und Begründungen

### 1.1.1 Nicht-Text-Inhalt (Stufe A, EN 301 549 9.1.1.1 / 10.1.1.1)

- **Arbeitsoberfläche** – ✓ erfüllt: Bilder mit Alternativtext, Symbole neben Text aria-hidden, Symbolknöpfe benannt, Illustrationen als ein Bild mit Beschreibung (patterns.md); axe-Regeln image-alt, svg-img-alt, role-img-alt: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Administration** – ✓ erfüllt: Bilder mit Alternativtext, Symbole neben Text aria-hidden, Symbolknöpfe benannt, Illustrationen als ein Bild mit Beschreibung (patterns.md); axe-Regeln image-alt, svg-img-alt, role-img-alt: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Bilder mit Alternativtext, Symbole neben Text aria-hidden, Symbolknöpfe benannt, Illustrationen als ein Bild mit Beschreibung (patterns.md); axe-Regeln image-alt, svg-img-alt, role-img-alt: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Migrationskonsole** – ✓ erfüllt: Bilder mit Alternativtext, Symbole neben Text aria-hidden, Symbolknöpfe benannt, Illustrationen als ein Bild mit Beschreibung (patterns.md); axe-Regeln image-alt, svg-img-alt, role-img-alt: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Prozess-Designer** – ✓ erfüllt: Bilder mit Alternativtext, Symbole neben Text aria-hidden, Symbolknöpfe benannt, Illustrationen als ein Bild mit Beschreibung (patterns.md); axe-Regeln image-alt, svg-img-alt, role-img-alt: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Office-Add-in** – ✓ erfüllt: Bilder mit Alternativtext, Symbole neben Text aria-hidden, Symbolknöpfe benannt, Illustrationen als ein Bild mit Beschreibung (patterns.md); axe-Regeln image-alt, svg-img-alt, role-img-alt: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: Bilder in erzeugten PDFs (die Codes des Trennblatts) sind Figure mit Alternativtext; pdf_accessibility_issues ohne Befund (P105-S24).

### 1.2.1 Reine Audio- und reine Videoinhalte (aufgezeichnet) (Stufe A, EN 301 549 9.1.2.1 / 10.1.2.1)

- **Arbeitsoberfläche** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Administration** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Prüf- und Freigabeoberfläche** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Migrationskonsole** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Prozess-Designer** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Office-Add-in** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.

### 1.2.2 Untertitel (aufgezeichnet) (Stufe A, EN 301 549 9.1.2.2 / 10.1.2.2)

- **Arbeitsoberfläche** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Administration** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Prüf- und Freigabeoberfläche** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Migrationskonsole** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Prozess-Designer** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Office-Add-in** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.

### 1.2.3 Audiodeskription oder Medienalternative (aufgezeichnet) (Stufe A, EN 301 549 9.1.2.3 / 10.1.2.3)

- **Arbeitsoberfläche** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Administration** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Prüf- und Freigabeoberfläche** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Migrationskonsole** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Prozess-Designer** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Office-Add-in** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.

### 1.2.4 Untertitel (live) (Stufe AA, EN 301 549 9.1.2.4 / 10.1.2.4)

- **Arbeitsoberfläche** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Administration** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Prüf- und Freigabeoberfläche** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Migrationskonsole** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Prozess-Designer** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Office-Add-in** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.

### 1.2.5 Audiodeskription (aufgezeichnet) (Stufe AA, EN 301 549 9.1.2.5 / 10.1.2.5)

- **Arbeitsoberfläche** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Administration** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Prüf- und Freigabeoberfläche** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Migrationskonsole** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Prozess-Designer** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Office-Add-in** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: OG Doc bringt keine eigenen Audio- oder Videoinhalte mit. Von Nutzenden hochgeladene Medien sind Inhalte der Nutzenden und nicht Teil der Erklärung.

### 1.3.1 Info und Beziehungen (Stufe A, EN 301 549 9.1.3.1 / 10.1.3.1)

- **Arbeitsoberfläche** – ✓ erfüllt: Landmarken, Überschriftenhierarchie, Tabellen mit Kopfzellen, Listen und Feldbeschriftungen im Code (P105-S19–S23); axe: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Administration** – ✓ erfüllt: Landmarken, Überschriftenhierarchie, Tabellen mit Kopfzellen, Listen und Feldbeschriftungen im Code (P105-S19–S23); axe: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Landmarken, Überschriftenhierarchie, Tabellen mit Kopfzellen, Listen und Feldbeschriftungen im Code (P105-S19–S23); axe: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Migrationskonsole** – ✓ erfüllt: Landmarken, Überschriftenhierarchie, Tabellen mit Kopfzellen, Listen und Feldbeschriftungen im Code (P105-S19–S23); axe: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Prozess-Designer** – ✓ erfüllt: Landmarken, Überschriftenhierarchie, Tabellen mit Kopfzellen, Listen und Feldbeschriftungen im Code (P105-S19–S23); axe: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Office-Add-in** – ✓ erfüllt: Landmarken, Überschriftenhierarchie, Tabellen mit Kopfzellen, Listen und Feldbeschriftungen im Code (P105-S19–S23); axe: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: Erzeugte PDFs (Verlaufsblatt, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, aus Office/Text umgewandelte Dokumente) sind getaggt: Überschrift, Absatz, Tabelle mit TH/TD, Abbildung; beim Export werden die Strukturbäume zusammengeführt (P105-S24; test_tagged_pdf.py, Live-Prüfung).

### 1.3.2 Bedeutungstragende Reihenfolge (Stufe A, EN 301 549 9.1.3.2 / 10.1.3.2)

- **Arbeitsoberfläche** – ✓ erfüllt: Die DOM-Reihenfolge entspricht der sichtbaren; der Tastaturgang des a11y-check zeichnet die Fokusfolge je Ansicht auf (P105-S26) und folgt dem Lesefluss.
- **Administration** – ✓ erfüllt: Die DOM-Reihenfolge entspricht der sichtbaren; der Tastaturgang des a11y-check zeichnet die Fokusfolge je Ansicht auf (P105-S26) und folgt dem Lesefluss.
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Die DOM-Reihenfolge entspricht der sichtbaren; der Tastaturgang des a11y-check zeichnet die Fokusfolge je Ansicht auf (P105-S26) und folgt dem Lesefluss.
- **Migrationskonsole** – ✓ erfüllt: Die DOM-Reihenfolge entspricht der sichtbaren; der Tastaturgang des a11y-check zeichnet die Fokusfolge je Ansicht auf (P105-S26) und folgt dem Lesefluss.
- **Prozess-Designer** – ✓ erfüllt: Die DOM-Reihenfolge entspricht der sichtbaren; der Tastaturgang des a11y-check zeichnet die Fokusfolge je Ansicht auf (P105-S26) und folgt dem Lesefluss.
- **Office-Add-in** – ✓ erfüllt: Die DOM-Reihenfolge entspricht der sichtbaren; der Tastaturgang des a11y-check zeichnet die Fokusfolge je Ansicht auf (P105-S26) und folgt dem Lesefluss.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: Lesereihenfolge = Strukturbaum in Seitenreihenfolge; Seitenzahlen und Stempel sind Artefakte (/Artifact BMC … EMC) (P105-S24).

### 1.3.3 Sensorische Eigenschaften (Stufe A, EN 301 549 9.1.3.3 / 10.1.3.3)

- **Arbeitsoberfläche** – ✓ erfüllt: Anweisungen und Hilfe nennen Bedienelemente beim Namen, nicht nur nach Form, Farbe oder Lage (Durchsicht der Hilfetexte und Hinweise, P105-S26).
- **Administration** – ✓ erfüllt: Anweisungen und Hilfe nennen Bedienelemente beim Namen, nicht nur nach Form, Farbe oder Lage (Durchsicht der Hilfetexte und Hinweise, P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Anweisungen und Hilfe nennen Bedienelemente beim Namen, nicht nur nach Form, Farbe oder Lage (Durchsicht der Hilfetexte und Hinweise, P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Anweisungen und Hilfe nennen Bedienelemente beim Namen, nicht nur nach Form, Farbe oder Lage (Durchsicht der Hilfetexte und Hinweise, P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Anweisungen und Hilfe nennen Bedienelemente beim Namen, nicht nur nach Form, Farbe oder Lage (Durchsicht der Hilfetexte und Hinweise, P105-S26).
- **Office-Add-in** – ✓ erfüllt: Anweisungen und Hilfe nennen Bedienelemente beim Namen, nicht nur nach Form, Farbe oder Lage (Durchsicht der Hilfetexte und Hinweise, P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: Die erzeugten PDFs enthalten keine Anweisungen, die nur auf Form, Lage oder Farbe verweisen (P105-S26).

### 1.3.4 Ausrichtung (Stufe AA, EN 301 549 9.1.3.4 / 10.1.3.4)

- **Arbeitsoberfläche** – ✓ erfüllt: Keine Festlegung der Bildschirmausrichtung; geprüft hochkant (320×720, 390 px) und quer (700×450, 1400×900) im a11y-check (P105-S26).
- **Administration** – ✓ erfüllt: Keine Festlegung der Bildschirmausrichtung; geprüft hochkant (320×720, 390 px) und quer (700×450, 1400×900) im a11y-check (P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Keine Festlegung der Bildschirmausrichtung; geprüft hochkant (320×720, 390 px) und quer (700×450, 1400×900) im a11y-check (P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Keine Festlegung der Bildschirmausrichtung; geprüft hochkant (320×720, 390 px) und quer (700×450, 1400×900) im a11y-check (P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Keine Festlegung der Bildschirmausrichtung; geprüft hochkant (320×720, 390 px) und quer (700×450, 1400×900) im a11y-check (P105-S26).
- **Office-Add-in** – ✓ erfüllt: Keine Festlegung der Bildschirmausrichtung; geprüft hochkant (320×720, 390 px) und quer (700×450, 1400×900) im a11y-check (P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: Die PDFs legen keine Ausrichtung fest; Seiten im Hochformat, der Betrachter dreht frei (P105-S26).

### 1.3.5 Bestimmung des Zwecks einer Eingabe (Stufe AA, EN 301 549 9.1.3.5 / 10.1.3.5)

- **Arbeitsoberfläche** – ✓ erfüllt: Felder zu den eigenen Daten der angemeldeten Person tragen autocomplete: Anmeldung username/current-password, Kennwortwechsel new-password (Durchsicht P105-S26). Andere Formulare erfassen Daten Dritter oder fachliche Werte.
- **Administration** – ✓ erfüllt: Felder zu den eigenen Daten der angemeldeten Person tragen autocomplete: Anmeldung username/current-password, Kennwortwechsel new-password (Durchsicht P105-S26). Andere Formulare erfassen Daten Dritter oder fachliche Werte.
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Felder zu den eigenen Daten der angemeldeten Person tragen autocomplete: Anmeldung username/current-password, Kennwortwechsel new-password (Durchsicht P105-S26). Andere Formulare erfassen Daten Dritter oder fachliche Werte.
- **Migrationskonsole** – ✓ erfüllt: Felder zu den eigenen Daten der angemeldeten Person tragen autocomplete: Anmeldung username/current-password, Kennwortwechsel new-password (Durchsicht P105-S26). Andere Formulare erfassen Daten Dritter oder fachliche Werte.
- **Prozess-Designer** – ✓ erfüllt: Felder zu den eigenen Daten der angemeldeten Person tragen autocomplete: Anmeldung username/current-password, Kennwortwechsel new-password (Durchsicht P105-S26). Andere Formulare erfassen Daten Dritter oder fachliche Werte.
- **Office-Add-in** – ✓ erfüllt: Felder zu den eigenen Daten der angemeldeten Person tragen autocomplete: Anmeldung username/current-password, Kennwortwechsel new-password (Durchsicht P105-S26). Andere Formulare erfassen Daten Dritter oder fachliche Werte.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 1.4.1 Benutzung von Farbe (Stufe A, EN 301 549 9.1.4.1 / 10.1.4.1)

- **Arbeitsoberfläche** – ✓ erfüllt: Zustände stehen als Text (Statusbadges, „wartet auf Freigabe“, Fehlermeldungen), Pflichtangaben und Fehler nicht nur farbig; Links im Fließtext unterscheidbar (axe link-in-text-block: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund).
- **Administration** – ✓ erfüllt: Zustände stehen als Text (Statusbadges, „wartet auf Freigabe“, Fehlermeldungen), Pflichtangaben und Fehler nicht nur farbig; Links im Fließtext unterscheidbar (axe link-in-text-block: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Zustände stehen als Text (Statusbadges, „wartet auf Freigabe“, Fehlermeldungen), Pflichtangaben und Fehler nicht nur farbig; Links im Fließtext unterscheidbar (axe link-in-text-block: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund).
- **Migrationskonsole** – ✓ erfüllt: Zustände stehen als Text (Statusbadges, „wartet auf Freigabe“, Fehlermeldungen), Pflichtangaben und Fehler nicht nur farbig; Links im Fließtext unterscheidbar (axe link-in-text-block: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund).
- **Prozess-Designer** – ✓ erfüllt: Zustände stehen als Text (Statusbadges, „wartet auf Freigabe“, Fehlermeldungen), Pflichtangaben und Fehler nicht nur farbig; Links im Fließtext unterscheidbar (axe link-in-text-block: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund).
- **Office-Add-in** – ✓ erfüllt: Zustände stehen als Text (Statusbadges, „wartet auf Freigabe“, Fehlermeldungen), Pflichtangaben und Fehler nicht nur farbig; Links im Fließtext unterscheidbar (axe link-in-text-block: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: Die PDFs vermitteln nichts nur über Farbe: Tabellenköpfe sind Kopfzellen, Hinweise Text (P105-S24).

### 1.4.2 Audio-Steuerelement (Stufe A, EN 301 549 9.1.4.2 / 10.1.4.2)

- **Arbeitsoberfläche** – – n. a.: OG Doc spielt keine Audioinhalte automatisch ab.
- **Administration** – – n. a.: OG Doc spielt keine Audioinhalte automatisch ab.
- **Prüf- und Freigabeoberfläche** – – n. a.: OG Doc spielt keine Audioinhalte automatisch ab.
- **Migrationskonsole** – – n. a.: OG Doc spielt keine Audioinhalte automatisch ab.
- **Prozess-Designer** – – n. a.: OG Doc spielt keine Audioinhalte automatisch ab.
- **Office-Add-in** – – n. a.: OG Doc spielt keine Audioinhalte automatisch ab.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: OG Doc spielt keine Audioinhalte automatisch ab.

### 1.4.3 Kontrast (Minimum) (Stufe AA, EN 301 549 9.1.4.3 / 10.1.4.3)

- **Arbeitsoberfläche** – ✓ erfüllt: Kontraste über die gemeinsamen Farbtokens (dunkleres Akzentblau, Status-, Warn- und Fehlerfarben, P105-S18/S21); axe color-contrast in hell, dunkel und kontrastreich: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Administration** – ✓ erfüllt: axe color-contrast in hellem, dunklem und kontrastreichem Theme auf 45 Seiten ohne Befund; dunklere Tokens für Akzent, Erfolg, Gefahr, Warnung (P105-S18/S21).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: axe color-contrast in allen drei Themes auf allen Reitern ohne Befund (P105-S22).
- **Migrationskonsole** – ✓ erfüllt: axe color-contrast in allen drei Themes auf allen Reitern ohne Befund (P105-S22).
- **Prozess-Designer** – ✓ erfüllt: axe color-contrast in allen drei Themes auf Listen, Designer (beide Ansichten) und DMN-Designer ohne Befund (P105-S23).
- **Office-Add-in** – ✓ erfüllt: Kontraste über die gemeinsamen Farbtokens; axe color-contrast: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: Erzeugte PDFs: schwarzer/dunkelgrauer Text auf Weiß, Tabellenkopf Weiß auf #333333 (12,6:1) (P105-S24).

### 1.4.4 Textgröße ändern (Stufe AA, EN 301 549 9.1.4.4 / 10.1.4.4)

- **Arbeitsoberfläche** – ✓ erfüllt: Text lässt sich mit dem Browser-Zoom auf 200 % vergrößern ohne Verlust von Inhalt oder Funktion: Zoom-Probe (700×450 entspricht 200 % von 1400×900) im a11y-check ohne waagerechtes Scrollen (P105-S26).
- **Administration** – ✓ erfüllt: Text lässt sich mit dem Browser-Zoom auf 200 % vergrößern ohne Verlust von Inhalt oder Funktion: Zoom-Probe (700×450 entspricht 200 % von 1400×900) im a11y-check ohne waagerechtes Scrollen (P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Text lässt sich mit dem Browser-Zoom auf 200 % vergrößern ohne Verlust von Inhalt oder Funktion: Zoom-Probe (700×450 entspricht 200 % von 1400×900) im a11y-check ohne waagerechtes Scrollen (P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Text lässt sich mit dem Browser-Zoom auf 200 % vergrößern ohne Verlust von Inhalt oder Funktion: Zoom-Probe (700×450 entspricht 200 % von 1400×900) im a11y-check ohne waagerechtes Scrollen (P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Text lässt sich mit dem Browser-Zoom auf 200 % vergrößern ohne Verlust von Inhalt oder Funktion: Zoom-Probe (700×450 entspricht 200 % von 1400×900) im a11y-check ohne waagerechtes Scrollen (P105-S26).
- **Office-Add-in** – ✓ erfüllt: Text lässt sich mit dem Browser-Zoom auf 200 % vergrößern ohne Verlust von Inhalt oder Funktion: Zoom-Probe (700×450 entspricht 200 % von 1400×900) im a11y-check ohne waagerechtes Scrollen (P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: Text ist echter Text (keine Bilder), der PDF-Betrachter vergrößert verlustfrei (P105-S24).

### 1.4.5 Bilder eines Textes (Stufe AA, EN 301 549 9.1.4.5 / 10.1.4.5)

- **Arbeitsoberfläche** – ✓ erfüllt: Text ist Text; Bilder von Text kommen nur im Logo der Installation vor (Ausnahme Logo) (Durchsicht P105-S26).
- **Administration** – ✓ erfüllt: Text ist Text; Bilder von Text kommen nur im Logo der Installation vor (Ausnahme Logo) (Durchsicht P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Text ist Text; Bilder von Text kommen nur im Logo der Installation vor (Ausnahme Logo) (Durchsicht P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Text ist Text; Bilder von Text kommen nur im Logo der Installation vor (Ausnahme Logo) (Durchsicht P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Text ist Text; Bilder von Text kommen nur im Logo der Installation vor (Ausnahme Logo) (Durchsicht P105-S26).
- **Office-Add-in** – ✓ erfüllt: Text ist Text; Bilder von Text kommen nur im Logo der Installation vor (Ausnahme Logo) (Durchsicht P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: Alle Texte sind Text; das Trennblatt enthält QR- und Strichcode als Figuren mit Alternativtext, keine Textbilder (P105-S24).

### 1.4.10 Umfließen (Stufe AA, EN 301 549 9.1.4.10 / 10.1.4.10)

- **Arbeitsoberfläche** – ✓ erfüllt: Kein waagerechtes Scrollen der Seite bei 320 px in allen geprüften Ansichten (a11y-check, P105-S19/S20).
- **Administration** – ✓ erfüllt: Kein waagerechtes Scrollen der Seite bei 320 px auf allen 45 Seiten (a11y-check, P105-S21): umbrechende Zeilen, Überschriften mit Silbentrennung, breite Tabellen in eigenen Scroll-Behältern.
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Kein waagerechtes Scrollen der Seite bei 320 px auf allen Reitern (a11y-check, P105-S22).
- **Migrationskonsole** – ✓ erfüllt: Kein waagerechtes Scrollen der Seite bei 320 px auf allen Reitern (a11y-check, P105-S22).
- **Prozess-Designer** – ✓ erfüllt: Seiten und Listenansicht ohne waagerechtes Scrollen bei 320 px (a11y-check P105-S23/S26); die BPMN-Zeichenfläche ist zweidimensionaler Inhalt (Ausnahme), ihre Alternative „Ablauf als Liste“ fließt um.
- **Office-Add-in** – ✓ erfüllt: Aufgabenbereich bei 320 px ohne waagerechtes Scrollen (a11y-check, P105-S22).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ◐ teilweise: Die PDFs sind getaggt; Betrachter mit Umfließen-Ansicht (z. B. „Umfließen“/Lesemodus) stellen sie einspaltig dar. Nicht mit allen Betrachtern geprüft.

### 1.4.11 Nicht-Text-Kontrast (Stufe AA, EN 301 549 9.1.4.11 / 10.1.4.11)

- **Arbeitsoberfläche** – ✓ erfüllt: Rahmen von Textfeldern, Auswahllisten und Textbereichen mit 3:1 über --dms-control-border (#767676 hell, #8b8f96 dunkel, weiß im kontrastreichen Modus; neu in P105-S26, vorher etwa 1,3:1); Fokusring im Akzentblau ≥ 3:1; Kontrollkästchen und Optionsfelder in Systemdarstellung (Durchsicht P105-S26).
- **Administration** – ✓ erfüllt: Rahmen von Textfeldern, Auswahllisten und Textbereichen mit 3:1 über --dms-control-border (#767676 hell, #8b8f96 dunkel, weiß im kontrastreichen Modus; neu in P105-S26, vorher etwa 1,3:1); Fokusring im Akzentblau ≥ 3:1; Kontrollkästchen und Optionsfelder in Systemdarstellung (Durchsicht P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Rahmen von Textfeldern, Auswahllisten und Textbereichen mit 3:1 über --dms-control-border (#767676 hell, #8b8f96 dunkel, weiß im kontrastreichen Modus; neu in P105-S26, vorher etwa 1,3:1); Fokusring im Akzentblau ≥ 3:1; Kontrollkästchen und Optionsfelder in Systemdarstellung (Durchsicht P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Rahmen von Textfeldern, Auswahllisten und Textbereichen mit 3:1 über --dms-control-border (#767676 hell, #8b8f96 dunkel, weiß im kontrastreichen Modus; neu in P105-S26, vorher etwa 1,3:1); Fokusring im Akzentblau ≥ 3:1; Kontrollkästchen und Optionsfelder in Systemdarstellung (Durchsicht P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Rahmen von Textfeldern, Auswahllisten und Textbereichen mit 3:1 über --dms-control-border (#767676 hell, #8b8f96 dunkel, weiß im kontrastreichen Modus; neu in P105-S26, vorher etwa 1,3:1); Fokusring im Akzentblau ≥ 3:1; Kontrollkästchen und Optionsfelder in Systemdarstellung (Durchsicht P105-S26).
- **Office-Add-in** – ✓ erfüllt: Rahmen von Textfeldern, Auswahllisten und Textbereichen mit 3:1 über --dms-control-border (#767676 hell, #8b8f96 dunkel, weiß im kontrastreichen Modus; neu in P105-S26, vorher etwa 1,3:1); Fokusring im Akzentblau ≥ 3:1; Kontrollkästchen und Optionsfelder in Systemdarstellung (Durchsicht P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Keine Bedienelemente; die Codes des Trennblatts sind maschinenlesbar und haben Alternativtext (P105-S24).

### 1.4.12 Textabstand (Stufe AA, EN 301 549 9.1.4.12 / 10.1.4.12)

- **Arbeitsoberfläche** – ✓ erfüllt: Textabstand-Probe des a11y-check (Zeilenhöhe 1,5, Buchstaben 0,12, Wörter 0,16, Absätze 2) in allen Ansichten; ihr einziger Hinweis, die dockview-Teilansicht des Explorers, ist per Screenshot geprüft: die Liste scrollt in ihrem Bereich, nichts wird abgeschnitten (P105-S20, erneut P105-S26). Überschriften brechen um (P105-S21).
- **Administration** – ✓ erfüllt: Textabstand-Probe des a11y-check (Zeilenhöhe 1,5, Buchstaben 0,12, Wörter 0,16, Absätze 2) ohne abgeschnittenen Text in allen Ansichten (P105-S26); Überschriften brechen um (P105-S21).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Textabstand-Probe des a11y-check (Zeilenhöhe 1,5, Buchstaben 0,12, Wörter 0,16, Absätze 2) ohne abgeschnittenen Text in allen Ansichten (P105-S26); Überschriften brechen um (P105-S21).
- **Migrationskonsole** – ✓ erfüllt: Textabstand-Probe des a11y-check (Zeilenhöhe 1,5, Buchstaben 0,12, Wörter 0,16, Absätze 2) ohne abgeschnittenen Text in allen Ansichten (P105-S26); Überschriften brechen um (P105-S21).
- **Prozess-Designer** – ✓ erfüllt: Textabstand-Probe des a11y-check in allen Ansichten; ihr einziger Hinweis betrifft die BPMN-Zeichenfläche (SVG, ein Bild des Prozesses), deren Textalternative die Listenansicht ist, die die Probe ohne Hinweis besteht (P105-S23/S26).
- **Office-Add-in** – ✓ erfüllt: Textabstand-Probe des a11y-check (Zeilenhöhe 1,5, Buchstaben 0,12, Wörter 0,16, Absätze 2) ohne abgeschnittenen Text in allen Ansichten (P105-S26); Überschriften brechen um (P105-S21).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: PDF erlaubt keine Änderung der Textabstände durch Nutzende (EN 301 549 10.1.4.12, Anmerkung).

### 1.4.13 Eingeblendeter Inhalt bei Hover oder Fokus (Stufe AA, EN 301 549 9.1.4.13 / 10.1.4.13)

- **Arbeitsoberfläche** – ✓ erfüllt: Keine eigenen Tooltips oder Hover-Einblendungen: Hinweise über das title-Attribut (vom Browser gesteuert), Menüs öffnen per Klick oder Taste und schließen mit Escape (P105-S19).
- **Administration** – ✓ erfüllt: Keine eigenen Tooltips oder Hover-Einblendungen: Hinweise über das title-Attribut (vom Browser gesteuert), Menüs öffnen per Klick oder Taste und schließen mit Escape (P105-S19).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Keine eigenen Tooltips oder Hover-Einblendungen: Hinweise über das title-Attribut (vom Browser gesteuert), Menüs öffnen per Klick oder Taste und schließen mit Escape (P105-S19).
- **Migrationskonsole** – ✓ erfüllt: Keine eigenen Tooltips oder Hover-Einblendungen: Hinweise über das title-Attribut (vom Browser gesteuert), Menüs öffnen per Klick oder Taste und schließen mit Escape (P105-S19).
- **Prozess-Designer** – ✓ erfüllt: Keine eigenen Tooltips oder Hover-Einblendungen: Hinweise über das title-Attribut (vom Browser gesteuert), Menüs öffnen per Klick oder Taste und schließen mit Escape (P105-S19).
- **Office-Add-in** – ✓ erfüllt: Keine eigenen Tooltips oder Hover-Einblendungen: Hinweise über das title-Attribut (vom Browser gesteuert), Menüs öffnen per Klick oder Taste und schließen mit Escape (P105-S19).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 2.1.1 Tastatur (Stufe A, EN 301 549 9.2.1.1 / 10.2.1.1)

- **Arbeitsoberfläche** – ✓ erfüllt: Alle Funktionen per Tastatur: Dialoge (ModalDialog), Menüs inkl. Kontextmenü über Menütaste/Umschalt+F10, Dokument-Reiter (Pfeile, Entf), Splitter (Pfeile), Ordner verschieben über „Verschieben nach …“, Anmerkungen und Schwärzungsbereiche über Werteformulare bzw. Texteingabe (P105-S18–S20; keyboard-alternatives.test.tsx, annotation-view.test.tsx).
- **Administration** – ✓ erfüllt: Alle Funktionen per Tastatur; der Tastaturgang erreicht jedes Bedienelement aller Ansichten (a11y-check P105-S21/S22/S26); keine Funktion verlangt Ziehen ohne Alternative.
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Alle Funktionen per Tastatur; der Tastaturgang erreicht jedes Bedienelement aller Ansichten (a11y-check P105-S21/S22/S26); keine Funktion verlangt Ziehen ohne Alternative.
- **Migrationskonsole** – ✓ erfüllt: Alle Funktionen per Tastatur; der Tastaturgang erreicht jedes Bedienelement aller Ansichten (a11y-check P105-S21/S22/S26); keine Funktion verlangt Ziehen ohne Alternative.
- **Prozess-Designer** – ✓ erfüllt: Konforme Alternative zur BPMN-Zeichenfläche: Ansicht „Ablauf als Liste“ legt Schritte an, benennt, verbindet, trennt und löscht sie und öffnet den Eigenschaftenbereich, auf demselben Modell (WCAG-Konformitätsanforderung 1). Die Zeichenfläche selbst: Strg+F, E, R, Entf, Pfeile, Strg+Z (P105-S23; process-list-view.test.tsx, Live-Durchlauf).
- **Office-Add-in** – ✓ erfüllt: Alle Funktionen per Tastatur; der Tastaturgang erreicht jedes Bedienelement aller Ansichten (a11y-check P105-S21/S22/S26); keine Funktion verlangt Ziehen ohne Alternative.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 2.1.2 Keine Tastaturfalle (Stufe A, EN 301 549 9.2.1.2 / 10.2.1.2)

- **Arbeitsoberfläche** – ✓ erfüllt: Dialoge schließen mit Escape (ModalDialog), Menüs mit Escape/Tab, Datumsfelder lassen Tab weiter; Tastaturgang ohne Falle (P105-S18/S19).
- **Administration** – ✓ erfüllt: Schublade (NavDrawer) mit Escape und Fokus-Rückgabe; native Bestätigungsdialoge; Tastaturgang über 45 Seiten ohne Falle (P105-S21).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Keine Tastaturfalle: der Tastaturgang erkennt Fallen und findet keine (a11y-check P105-S26); Dialoge halten den Fokus nur, solange sie offen sind, und geben ihn mit Escape zurück.
- **Migrationskonsole** – ✓ erfüllt: Keine Tastaturfalle: der Tastaturgang erkennt Fallen und findet keine (a11y-check P105-S26); Dialoge halten den Fokus nur, solange sie offen sind, und geben ihn mit Escape zurück.
- **Prozess-Designer** – ✓ erfüllt: Keine Tastaturfalle: der Tastaturgang erkennt Fallen und findet keine (a11y-check P105-S26); Dialoge halten den Fokus nur, solange sie offen sind, und geben ihn mit Escape zurück.
- **Office-Add-in** – ✓ erfüllt: Keine Tastaturfalle: der Tastaturgang erkennt Fallen und findet keine (a11y-check P105-S26); Dialoge halten den Fokus nur, solange sie offen sind, und geben ihn mit Escape zurück.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 2.1.4 Tastaturkurzbefehle (Zeichentasten) (Stufe A, EN 301 549 9.2.1.4 / 10.2.1.4)

- **Arbeitsoberfläche** – ✓ erfüllt: Keine Tastenkürzel aus einzelnen Zeichentasten (Durchsicht aller keydown-Behandlungen, P105-S26); Kürzel nutzen Strg/Alt, Entf, Escape, Pfeile.
- **Administration** – ✓ erfüllt: Keine Tastenkürzel aus einzelnen Zeichentasten (Durchsicht aller keydown-Behandlungen, P105-S26); Kürzel nutzen Strg/Alt, Entf, Escape, Pfeile.
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Keine Tastenkürzel aus einzelnen Zeichentasten (Durchsicht aller keydown-Behandlungen, P105-S26); Kürzel nutzen Strg/Alt, Entf, Escape, Pfeile.
- **Migrationskonsole** – ✓ erfüllt: Keine Tastenkürzel aus einzelnen Zeichentasten (Durchsicht aller keydown-Behandlungen, P105-S26); Kürzel nutzen Strg/Alt, Entf, Escape, Pfeile.
- **Prozess-Designer** – ✓ erfüllt: Die Einzeltasten der Zeichenfläche (S, L, H, C, E, R) wirken nur, solange die Zeichenfläche den Fokus hat (diagram-js bindet die Tastatur an den fokussierten Canvas) (P105-S23).
- **Office-Add-in** – ✓ erfüllt: Keine Tastenkürzel aus einzelnen Zeichentasten (Durchsicht aller keydown-Behandlungen, P105-S26); Kürzel nutzen Strg/Alt, Entf, Escape, Pfeile.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 2.2.1 Zeiteinteilung anpassbar (Stufe A, EN 301 549 9.2.2.1 / 10.2.2.1)

- **Arbeitsoberfläche** – ◐ teilweise: Die Anmeldung wird im Hintergrund verlängert, solange die Seite offen ist; nach der Höchstdauer der Sitzung (Keycloak „SSO Session Max“, Standard 10 Stunden) ist eine neue Anmeldung nötig, ohne Vorwarnung. Betreiber können die Höchstdauer auf mindestens 20 Stunden setzen (docs/operations/accessibility.md).
- **Administration** – ◐ teilweise: Die Anmeldung wird im Hintergrund verlängert, solange die Seite offen ist; nach der Höchstdauer der Sitzung (Keycloak „SSO Session Max“, Standard 10 Stunden) ist eine neue Anmeldung nötig, ohne Vorwarnung. Betreiber können die Höchstdauer auf mindestens 20 Stunden setzen (docs/operations/accessibility.md).
- **Prüf- und Freigabeoberfläche** – ◐ teilweise: Die Anmeldung wird im Hintergrund verlängert, solange die Seite offen ist; nach der Höchstdauer der Sitzung (Keycloak „SSO Session Max“, Standard 10 Stunden) ist eine neue Anmeldung nötig, ohne Vorwarnung. Betreiber können die Höchstdauer auf mindestens 20 Stunden setzen (docs/operations/accessibility.md).
- **Migrationskonsole** – ◐ teilweise: Die Anmeldung wird im Hintergrund verlängert, solange die Seite offen ist; nach der Höchstdauer der Sitzung (Keycloak „SSO Session Max“, Standard 10 Stunden) ist eine neue Anmeldung nötig, ohne Vorwarnung. Betreiber können die Höchstdauer auf mindestens 20 Stunden setzen (docs/operations/accessibility.md).
- **Prozess-Designer** – ◐ teilweise: Die Anmeldung wird im Hintergrund verlängert, solange die Seite offen ist; nach der Höchstdauer der Sitzung (Keycloak „SSO Session Max“, Standard 10 Stunden) ist eine neue Anmeldung nötig, ohne Vorwarnung. Betreiber können die Höchstdauer auf mindestens 20 Stunden setzen (docs/operations/accessibility.md).
- **Office-Add-in** – ◐ teilweise: Die Anmeldung wird im Hintergrund verlängert, solange die Seite offen ist; nach der Höchstdauer der Sitzung (Keycloak „SSO Session Max“, Standard 10 Stunden) ist eine neue Anmeldung nötig, ohne Vorwarnung. Betreiber können die Höchstdauer auf mindestens 20 Stunden setzen (docs/operations/accessibility.md).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 2.2.2 Pausieren, beenden, ausblenden (Stufe A, EN 301 549 9.2.2.2 / 10.2.2.2)

- **Arbeitsoberfläche** – ✓ erfüllt: Keine Laufbänder oder Animationen; selbst aktualisiert werden nur Fortschritt und Zustand laufender Aufträge (Importläufe, Transfers, Archivierung), die dafür wesentlich sind; reduzierte Bewegung wird beachtet (Durchsicht P105-S26).
- **Administration** – ✓ erfüllt: Keine Laufbänder oder Animationen; selbst aktualisiert werden nur Fortschritt und Zustand laufender Aufträge (Importläufe, Transfers, Archivierung), die dafür wesentlich sind; reduzierte Bewegung wird beachtet (Durchsicht P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Keine Laufbänder oder Animationen; selbst aktualisiert werden nur Fortschritt und Zustand laufender Aufträge (Importläufe, Transfers, Archivierung), die dafür wesentlich sind; reduzierte Bewegung wird beachtet (Durchsicht P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Keine Laufbänder oder Animationen; selbst aktualisiert werden nur Fortschritt und Zustand laufender Aufträge (Importläufe, Transfers, Archivierung), die dafür wesentlich sind; reduzierte Bewegung wird beachtet (Durchsicht P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Keine Laufbänder oder Animationen; selbst aktualisiert werden nur Fortschritt und Zustand laufender Aufträge (Importläufe, Transfers, Archivierung), die dafür wesentlich sind; reduzierte Bewegung wird beachtet (Durchsicht P105-S26).
- **Office-Add-in** – ✓ erfüllt: Keine Laufbänder oder Animationen; selbst aktualisiert werden nur Fortschritt und Zustand laufender Aufträge (Importläufe, Transfers, Archivierung), die dafür wesentlich sind; reduzierte Bewegung wird beachtet (Durchsicht P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 2.3.1 Grenzwert von dreimaligem Blitzen oder weniger (Stufe A, EN 301 549 9.2.3.1 / 10.2.3.1)

- **Arbeitsoberfläche** – ✓ erfüllt: Keine blinkenden oder blitzenden Inhalte (Durchsicht P105-S26).
- **Administration** – ✓ erfüllt: Keine blinkenden oder blitzenden Inhalte (Durchsicht P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Keine blinkenden oder blitzenden Inhalte (Durchsicht P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Keine blinkenden oder blitzenden Inhalte (Durchsicht P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Keine blinkenden oder blitzenden Inhalte (Durchsicht P105-S26).
- **Office-Add-in** – ✓ erfüllt: Keine blinkenden oder blitzenden Inhalte (Durchsicht P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: Statische Seiten ohne Blitzen (P105-S24).

### 2.4.1 Blöcke umgehen (Stufe A, EN 301 549 9.2.4.1 / 10.2.4.1)

- **Arbeitsoberfläche** – ✓ erfüllt: Sprunglink „Zum Inhalt springen“ als erstes fokussierbares Element zu <main id="main">; Landmarks header (banner), nav (Icon-Leiste, Brotkrumen), main, aside (Anmerkungen) (P105-S19; document-workspace.test.tsx).
- **Administration** – ✓ erfüllt: Sprunglink „Zum Inhalt springen“ zu <main id="main">; Landmarks header, nav (Seitenleiste/Schublade), main, aside (Seitengliederung) (P105-S21; admin-shell.test.tsx).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Sprunglink zu <main id="main">, Landmarks header, nav „Hauptnavigation“, main (P105-S22; shell-a11y.test.tsx).
- **Migrationskonsole** – ✓ erfüllt: Sprunglink zu <main id="main">, Landmarks header, nav „Hauptnavigation“, main (P105-S22; shell-a11y.test.tsx).
- **Prozess-Designer** – ✓ erfüllt: Sprunglink in RequireAuth zu <main id="main"> auf jeder Seite; Landmarks header/main (P105-S23).
- **Office-Add-in** – ✓ erfüllt: Kopf- und Hauptbereich als Landmarken (header, main, P105-S22); der Aufgabenbereich hat keine wiederholten Navigationsblöcke vor dem Inhalt.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Einzelne Dokumente ohne wiederholte Blöcke (EN 301 549 10.2.4.1: nicht anwendbar).

### 2.4.2 Seite mit Titel (Stufe A, EN 301 549 9.2.4.2 / 10.2.4.2)

- **Arbeitsoberfläche** – ✓ erfüllt: Seitentitel „<Ansicht> – <Produktname>“ je Ansicht und „Anmeldung – <Produktname>“ auf der Anmeldeseite (P105-S19; document-workspace.test.tsx); seit P105-S25 hält usePageTitle (libs/dms-a11y) den Titel gegen das Zurücksetzen durch die Layout-Metadaten nach der Hydration, live geprüft.
- **Administration** – ✓ erfüllt: Seitentitel „<Seite> – <Produkt> Administration“ auf jeder Seite (AdminShell), von Nexts Routen-Ansage vorgelesen (P105-S21; admin-shell.test.tsx); seit P105-S25 hält usePageTitle (libs/dms-a11y) den Titel gegen das Zurücksetzen durch die Layout-Metadaten nach der Hydration, live geprüft.
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Seitentitel aus dem aktiven Reiter (Aufgaben, Freigaben, Team, Vorgänge) und dem App-Namen (P105-S22; shell-a11y.test.tsx); seit P105-S25 hält usePageTitle (libs/dms-a11y) den Titel gegen das Zurücksetzen durch die Layout-Metadaten nach der Hydration, live geprüft.
- **Migrationskonsole** – ✓ erfüllt: Seitentitel aus dem aktiven Reiter (Transfers, Gepaarte Installationen, Importläufe) und dem App-Namen (P105-S22; shell-a11y.test.tsx); seit P105-S25 hält usePageTitle (libs/dms-a11y) den Titel gegen das Zurücksetzen durch die Layout-Metadaten nach der Hydration, live geprüft.
- **Prozess-Designer** – ✓ erfüllt: Seitentitel „<Name> – Prozessdefinition bearbeiten – OG Doc Process Designer“ bzw. für DMN (P105-S23); seit P105-S25 hält usePageTitle (libs/dms-a11y) den Titel gegen das Zurücksetzen durch die Layout-Metadaten nach der Hydration, live geprüft.
- **Office-Add-in** – ✓ erfüllt: Hilfe und Erklärung tragen eigene Seitentitel (usePageTitle, P105-S25); der Aufgabenbereich selbst hat den Titel des Add-ins.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: Jedes erzeugte PDF hat einen Titel, der im Fenster statt des Dateinamens angezeigt wird (DisplayDocTitle) (P105-S24).

### 2.4.3 Fokus-Reihenfolge (Stufe A, EN 301 549 9.2.4.3 / 10.2.4.3)

- **Arbeitsoberfläche** – ✓ erfüllt: Fokusfolge folgt Lese- und Bedienreihenfolge (Tastaturgang je Ansicht, a11y-check P105-S26); Dialoge setzen den Fokus hinein und geben ihn zurück (ModalDialog, P105-S18/S19).
- **Administration** – ✓ erfüllt: Fokusfolge folgt Lese- und Bedienreihenfolge (Tastaturgang je Ansicht, a11y-check P105-S26); Dialoge setzen den Fokus hinein und geben ihn zurück (ModalDialog, P105-S18/S19).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Fokusfolge folgt Lese- und Bedienreihenfolge (Tastaturgang je Ansicht, a11y-check P105-S26); Dialoge setzen den Fokus hinein und geben ihn zurück (ModalDialog, P105-S18/S19).
- **Migrationskonsole** – ✓ erfüllt: Fokusfolge folgt Lese- und Bedienreihenfolge (Tastaturgang je Ansicht, a11y-check P105-S26); Dialoge setzen den Fokus hinein und geben ihn zurück (ModalDialog, P105-S18/S19).
- **Prozess-Designer** – ✓ erfüllt: Fokusfolge folgt Lese- und Bedienreihenfolge (Tastaturgang je Ansicht, a11y-check P105-S26); Dialoge setzen den Fokus hinein und geben ihn zurück (ModalDialog, P105-S18/S19).
- **Office-Add-in** – ✓ erfüllt: Fokusfolge folgt Lese- und Bedienreihenfolge (Tastaturgang je Ansicht, a11y-check P105-S26); Dialoge setzen den Fokus hinein und geben ihn zurück (ModalDialog, P105-S18/S19).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 2.4.4 Linkzweck (im Kontext) (Stufe A, EN 301 549 9.2.4.4 / 10.2.4.4)

- **Arbeitsoberfläche** – ✓ erfüllt: Links tragen ihr Ziel im Text oder im Namen; axe link-name: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Administration** – ✓ erfüllt: Links tragen ihr Ziel im Text oder im Namen; axe link-name: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Links tragen ihr Ziel im Text oder im Namen; axe link-name: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Migrationskonsole** – ✓ erfüllt: Links tragen ihr Ziel im Text oder im Namen; axe link-name: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Prozess-Designer** – ✓ erfüllt: Links tragen ihr Ziel im Text oder im Namen; axe link-name: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Office-Add-in** – ✓ erfüllt: Links tragen ihr Ziel im Text oder im Namen; axe link-name: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 2.4.5 Verschiedene Methoden (Stufe AA, EN 301 549 9.2.4.5 / 10.2.4.5)

- **Arbeitsoberfläche** – ✓ erfüllt: Mehrere Wege zu Ordnern und Dokumenten: Ordnerbaum und Pfadleiste, Suche, Favoriten, Wiedervorlagen, Seitenleiste der Bereiche.
- **Administration** – ✓ erfüllt: Zwei Wege zu jeder Seite: die gruppierte Seitenleiste und „Seite suchen“ darüber (neu in P105-S26, admin-sidebar.test.tsx).
- **Prüf- und Freigabeoberfläche** – ◐ teilweise: Die wenigen Ansichten (drei bis vier) sind über die Hauptnavigation auf jeder Seite erreichbar; ein zweiter Weg (Suche, Übersicht) fehlt.
- **Migrationskonsole** – ◐ teilweise: Die wenigen Ansichten (drei bis vier) sind über die Hauptnavigation auf jeder Seite erreichbar; ein zweiter Weg (Suche, Übersicht) fehlt.
- **Prozess-Designer** – ◐ teilweise: Die wenigen Ansichten (drei bis vier) sind über die Hauptnavigation auf jeder Seite erreichbar; ein zweiter Weg (Suche, Übersicht) fehlt.
- **Office-Add-in** – ◐ teilweise: Die wenigen Ansichten (drei bis vier) sind über die Hauptnavigation auf jeder Seite erreichbar; ein zweiter Weg (Suche, Übersicht) fehlt.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Einzelne Dokumente, keine Menge von Seiten.

### 2.4.6 Überschriften und Beschriftungen (Stufe AA, EN 301 549 9.2.4.6 / 10.2.4.6)

- **Arbeitsoberfläche** – ✓ erfüllt: Überschriften benennen ihren Abschnitt, Beschriftungen ihr Feld; Seitentitel je Ansicht (Durchsicht P105-S19–S23, P105-S25).
- **Administration** – ✓ erfüllt: Überschriften benennen ihren Abschnitt, Beschriftungen ihr Feld; Seitentitel je Ansicht (Durchsicht P105-S19–S23, P105-S25).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Überschriften benennen ihren Abschnitt, Beschriftungen ihr Feld; Seitentitel je Ansicht (Durchsicht P105-S19–S23, P105-S25).
- **Migrationskonsole** – ✓ erfüllt: Überschriften benennen ihren Abschnitt, Beschriftungen ihr Feld; Seitentitel je Ansicht (Durchsicht P105-S19–S23, P105-S25).
- **Prozess-Designer** – ✓ erfüllt: Überschriften benennen ihren Abschnitt, Beschriftungen ihr Feld; Seitentitel je Ansicht (Durchsicht P105-S19–S23, P105-S25).
- **Office-Add-in** – ✓ erfüllt: Überschriften benennen ihren Abschnitt, Beschriftungen ihr Feld; Seitentitel je Ansicht (Durchsicht P105-S19–S23, P105-S25).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: Überschriften benennen Seite und Tabelle („Exportverlauf: …“, „Inhaltsverzeichnis“), Spaltenköpfe ihre Spalte (P105-S24).

### 2.4.7 Fokus sichtbar (Stufe AA, EN 301 549 9.2.4.7 / 10.2.4.7)

- **Arbeitsoberfläche** – ✓ erfüllt: Globale :focus-visible-Regel (2 px Akzentfarbe) für alle fokussierbaren Elemente, Dokument-Reiter mit eigener 2-px-Linie; Tastaturgang in a11y-check ohne Befund in allen geprüften Ansichten (P105-S18/S19).
- **Administration** – ✓ erfüllt: Globale :focus-visible-Regel (2 px Akzentfarbe); Tastaturgang in a11y-check über 45 Seiten ohne Befund (P105-S21).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Globale :focus-visible-Regel (2 px Akzentfarbe); Tastaturgang über alle Reiter ohne Befund (P105-S22).
- **Migrationskonsole** – ✓ erfüllt: Globale :focus-visible-Regel (2 px Akzentfarbe); Tastaturgang über alle Reiter ohne Befund (P105-S22).
- **Prozess-Designer** – ✓ erfüllt: Globale :focus-visible-Regel inkl. bearbeitbarer Felder (contenteditable, role=textbox) und der Zeichenfläche; Tastaturgang ohne Befund (P105-S23).
- **Office-Add-in** – ✓ erfüllt: Globale :focus-visible-Regel; Tastaturgang ohne Befund (P105-S22).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 2.5.1 Zeigergesten (Stufe A, EN 301 549 9.2.5.1 / 10.2.5.1)

- **Arbeitsoberfläche** – ✓ erfüllt: Keine Mehrfinger- oder Pfadgesten; Bereiche zeichnen hat eine Formular-Alternative (P105-S20).
- **Administration** – ✓ erfüllt: Keine Mehrfinger- oder Pfadgesten; Bereiche zeichnen hat eine Formular-Alternative (P105-S20).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Keine Mehrfinger- oder Pfadgesten; Bereiche zeichnen hat eine Formular-Alternative (P105-S20).
- **Migrationskonsole** – ✓ erfüllt: Keine Mehrfinger- oder Pfadgesten; Bereiche zeichnen hat eine Formular-Alternative (P105-S20).
- **Prozess-Designer** – ✓ erfüllt: Keine Mehrfinger- oder Pfadgesten; Bereiche zeichnen hat eine Formular-Alternative (P105-S20).
- **Office-Add-in** – ✓ erfüllt: Keine Mehrfinger- oder Pfadgesten; Bereiche zeichnen hat eine Formular-Alternative (P105-S20).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 2.5.2 Zeigerabbruch (Stufe A, EN 301 549 9.2.5.2 / 10.2.5.2)

- **Arbeitsoberfläche** – ✓ erfüllt: Aktionen lösen beim Loslassen aus (click); Mausdruck startet nur Ziehen oder Zeichnen, das beim Loslassen endet und mit Escape abbricht (Durchsicht P105-S26).
- **Administration** – ✓ erfüllt: Aktionen lösen beim Loslassen aus (click); Mausdruck startet nur Ziehen oder Zeichnen, das beim Loslassen endet und mit Escape abbricht (Durchsicht P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Aktionen lösen beim Loslassen aus (click); Mausdruck startet nur Ziehen oder Zeichnen, das beim Loslassen endet und mit Escape abbricht (Durchsicht P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Aktionen lösen beim Loslassen aus (click); Mausdruck startet nur Ziehen oder Zeichnen, das beim Loslassen endet und mit Escape abbricht (Durchsicht P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Aktionen lösen beim Loslassen aus (click); Mausdruck startet nur Ziehen oder Zeichnen, das beim Loslassen endet und mit Escape abbricht (Durchsicht P105-S26).
- **Office-Add-in** – ✓ erfüllt: Aktionen lösen beim Loslassen aus (click); Mausdruck startet nur Ziehen oder Zeichnen, das beim Loslassen endet und mit Escape abbricht (Durchsicht P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 2.5.3 Beschriftung im Namen (Stufe A, EN 301 549 9.2.5.3 / 10.2.5.3)

- **Arbeitsoberfläche** – ✓ erfüllt: Bedienelemente mit sichtbarem Text tragen diesen Text als Namen; aria-label nur bei Symbolknöpfen ohne sichtbaren Text (Durchsicht P105-S19–S23).
- **Administration** – ✓ erfüllt: Bedienelemente mit sichtbarem Text tragen diesen Text als Namen; aria-label nur bei Symbolknöpfen ohne sichtbaren Text (Durchsicht P105-S19–S23).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Bedienelemente mit sichtbarem Text tragen diesen Text als Namen; aria-label nur bei Symbolknöpfen ohne sichtbaren Text (Durchsicht P105-S19–S23).
- **Migrationskonsole** – ✓ erfüllt: Bedienelemente mit sichtbarem Text tragen diesen Text als Namen; aria-label nur bei Symbolknöpfen ohne sichtbaren Text (Durchsicht P105-S19–S23).
- **Prozess-Designer** – ✓ erfüllt: Bedienelemente mit sichtbarem Text tragen diesen Text als Namen; aria-label nur bei Symbolknöpfen ohne sichtbaren Text (Durchsicht P105-S19–S23).
- **Office-Add-in** – ✓ erfüllt: Bedienelemente mit sichtbarem Text tragen diesen Text als Namen; aria-label nur bei Symbolknöpfen ohne sichtbaren Text (Durchsicht P105-S19–S23).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 2.5.4 Bewegungsaktivierung (Stufe A, EN 301 549 9.2.5.4 / 10.2.5.4)

- **Arbeitsoberfläche** – – n. a.: Keine Funktion wird durch Bewegen oder Schütteln des Geräts ausgelöst.
- **Administration** – – n. a.: Keine Funktion wird durch Bewegen oder Schütteln des Geräts ausgelöst.
- **Prüf- und Freigabeoberfläche** – – n. a.: Keine Funktion wird durch Bewegen oder Schütteln des Geräts ausgelöst.
- **Migrationskonsole** – – n. a.: Keine Funktion wird durch Bewegen oder Schütteln des Geräts ausgelöst.
- **Prozess-Designer** – – n. a.: Keine Funktion wird durch Bewegen oder Schütteln des Geräts ausgelöst.
- **Office-Add-in** – – n. a.: Keine Funktion wird durch Bewegen oder Schütteln des Geräts ausgelöst.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Keine Funktion wird durch Bewegen oder Schütteln des Geräts ausgelöst.

### 3.1.1 Sprache der Seite (Stufe A, EN 301 549 9.3.1.1 / 10.3.1.1)

- **Arbeitsoberfläche** – ✓ erfüllt: <html lang> folgt der gewählten Sprache (locale-context.tsx setzt document.documentElement.lang); axe html-has-lang/html-lang-valid ohne Befund (a11y-check P105-S18); die SSO-Anmeldeseite von Keycloak ist seit P105-S25 deutsch mit lang="de" und Titel „Anmeldung bei OG Doc“ (auth-service-Bootstrap, axe ohne Befund).
- **Administration** – ✓ erfüllt: <html lang> folgt der gewählten Sprache (locale-context.tsx setzt document.documentElement.lang); axe html-has-lang/html-lang-valid ohne Befund (a11y-check P105-S18).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: <html lang> folgt der gewählten Sprache (locale-context.tsx setzt document.documentElement.lang); axe html-has-lang/html-lang-valid ohne Befund (a11y-check P105-S18).
- **Migrationskonsole** – ✓ erfüllt: <html lang> folgt der gewählten Sprache (locale-context.tsx setzt document.documentElement.lang); axe html-has-lang/html-lang-valid ohne Befund (a11y-check P105-S18).
- **Prozess-Designer** – ✓ erfüllt: <html lang> folgt der gewählten Sprache (locale-context.tsx setzt document.documentElement.lang); axe html-has-lang/html-lang-valid ohne Befund (a11y-check P105-S18).
- **Office-Add-in** – ✓ erfüllt: <html lang> folgt der gewählten Sprache (locale-context.tsx setzt document.documentElement.lang); axe html-has-lang/html-lang-valid ohne Befund (a11y-check P105-S18).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: /Lang de-DE in jedem erzeugten PDF; LibreOffice läuft mit DMS_LIBREOFFICE_LOCALE (Standard de_DE.UTF-8), Dokumente mit eigener Sprache behalten sie (P105-S24).

### 3.1.2 Sprache von Teilen (Stufe AA, EN 301 549 9.3.1.2 / 10.3.1.2)

- **Arbeitsoberfläche** – ✓ erfüllt: dockviews eigene Ansagen (Live-Region, Tastatur-Andocken) über die i18n-Dateien in der Oberflächensprache (P105-S20; document-workspace.test.tsx, keyboard-alternatives.test.tsx).
- **Administration** – ✓ erfüllt: Die Oberfläche ist durchgehend deutsch; Fachbegriffe, Eigennamen und technische Bezeichner sind ausgenommen. Erklärung und Hilfe tragen lang="de" (P105-S25).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Die Oberfläche ist durchgehend deutsch; Fachbegriffe, Eigennamen und technische Bezeichner sind ausgenommen. Erklärung und Hilfe tragen lang="de" (P105-S25).
- **Migrationskonsole** – ✓ erfüllt: Die Oberfläche ist durchgehend deutsch; Fachbegriffe, Eigennamen und technische Bezeichner sind ausgenommen. Erklärung und Hilfe tragen lang="de" (P105-S25).
- **Prozess-Designer** – ◐ teilweise: bpmn-js, Eigenschaftenbereich und dmn-js sprechen über ein Übersetzungsmodul Deutsch (Palette, Kontext-Pad, Auswahlmenüs, Gruppen, häufige Felder, DMN-Tabelle); seltene Felder und Titel bleiben englisch (z. B. „Move Input“).
- **Office-Add-in** – ✓ erfüllt: Die Oberfläche ist durchgehend deutsch; Fachbegriffe, Eigennamen und technische Bezeichner sind ausgenommen. Erklärung und Hilfe tragen lang="de" (P105-S25).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: Dokumentsprache /Lang de-DE; Serienbriefe behalten die Sprache ihrer Vorlage (P105-S24).

### 3.2.1 Bei Fokus (Stufe A, EN 301 549 9.3.2.1 / 10.3.2.1)

- **Arbeitsoberfläche** – ✓ erfüllt: Fokus allein ändert keinen Kontext: der Tastaturgang bleibt auf derselben Seite, kein Fenster öffnet sich (a11y-check P105-S26).
- **Administration** – ✓ erfüllt: Fokus allein ändert keinen Kontext: der Tastaturgang bleibt auf derselben Seite, kein Fenster öffnet sich (a11y-check P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Fokus allein ändert keinen Kontext: der Tastaturgang bleibt auf derselben Seite, kein Fenster öffnet sich (a11y-check P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Fokus allein ändert keinen Kontext: der Tastaturgang bleibt auf derselben Seite, kein Fenster öffnet sich (a11y-check P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Fokus allein ändert keinen Kontext: der Tastaturgang bleibt auf derselben Seite, kein Fenster öffnet sich (a11y-check P105-S26).
- **Office-Add-in** – ✓ erfüllt: Fokus allein ändert keinen Kontext: der Tastaturgang bleibt auf derselben Seite, kein Fenster öffnet sich (a11y-check P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 3.2.2 Bei Eingabe (Stufe A, EN 301 549 9.3.2.2 / 10.3.2.2)

- **Arbeitsoberfläche** – ✓ erfüllt: Eingaben ändern keinen Kontext ohne Ankündigung: Formulare senden erst mit ihrem Knopf; Sprache und Darstellung im Kontomenü wechseln die Darstellung derselben Seite (Durchsicht P105-S26).
- **Administration** – ✓ erfüllt: Eingaben ändern keinen Kontext ohne Ankündigung: Formulare senden erst mit ihrem Knopf; Sprache und Darstellung im Kontomenü wechseln die Darstellung derselben Seite (Durchsicht P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Eingaben ändern keinen Kontext ohne Ankündigung: Formulare senden erst mit ihrem Knopf; Sprache und Darstellung im Kontomenü wechseln die Darstellung derselben Seite (Durchsicht P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Eingaben ändern keinen Kontext ohne Ankündigung: Formulare senden erst mit ihrem Knopf; Sprache und Darstellung im Kontomenü wechseln die Darstellung derselben Seite (Durchsicht P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Eingaben ändern keinen Kontext ohne Ankündigung: Formulare senden erst mit ihrem Knopf; Sprache und Darstellung im Kontomenü wechseln die Darstellung derselben Seite (Durchsicht P105-S26).
- **Office-Add-in** – ✓ erfüllt: Eingaben ändern keinen Kontext ohne Ankündigung: Formulare senden erst mit ihrem Knopf; Sprache und Darstellung im Kontomenü wechseln die Darstellung derselben Seite (Durchsicht P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 3.2.3 Konsistente Navigation (Stufe AA, EN 301 549 9.3.2.3 / 10.3.2.3)

- **Arbeitsoberfläche** – ✓ erfüllt: Kopfzeile, Navigation und Kontomenü stehen in jeder Ansicht an derselben Stelle und in derselben Reihenfolge (Shell je App, P105-S19–S22).
- **Administration** – ✓ erfüllt: Kopfzeile, Navigation und Kontomenü stehen in jeder Ansicht an derselben Stelle und in derselben Reihenfolge (Shell je App, P105-S19–S22).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Kopfzeile, Navigation und Kontomenü stehen in jeder Ansicht an derselben Stelle und in derselben Reihenfolge (Shell je App, P105-S19–S22).
- **Migrationskonsole** – ✓ erfüllt: Kopfzeile, Navigation und Kontomenü stehen in jeder Ansicht an derselben Stelle und in derselben Reihenfolge (Shell je App, P105-S19–S22).
- **Prozess-Designer** – ✓ erfüllt: Kopfzeile, Navigation und Kontomenü stehen in jeder Ansicht an derselben Stelle und in derselben Reihenfolge (Shell je App, P105-S19–S22).
- **Office-Add-in** – ✓ erfüllt: Kopfzeile, Navigation und Kontomenü stehen in jeder Ansicht an derselben Stelle und in derselben Reihenfolge (Shell je App, P105-S19–S22).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Einzelne Dokumente ohne Navigation.

### 3.2.4 Konsistente Erkennung (Stufe AA, EN 301 549 9.3.2.4 / 10.3.2.4)

- **Arbeitsoberfläche** – ✓ erfüllt: Gleiche Funktionen heißen überall gleich (Hochladen, Speichern, Abbrechen, Schließen) und haben dieselben Symbole (Durchsicht P105-S26).
- **Administration** – ✓ erfüllt: Gleiche Funktionen heißen überall gleich (Hochladen, Speichern, Abbrechen, Schließen) und haben dieselben Symbole (Durchsicht P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Gleiche Funktionen heißen überall gleich (Hochladen, Speichern, Abbrechen, Schließen) und haben dieselben Symbole (Durchsicht P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Gleiche Funktionen heißen überall gleich (Hochladen, Speichern, Abbrechen, Schließen) und haben dieselben Symbole (Durchsicht P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Gleiche Funktionen heißen überall gleich (Hochladen, Speichern, Abbrechen, Schließen) und haben dieselben Symbole (Durchsicht P105-S26).
- **Office-Add-in** – ✓ erfüllt: Gleiche Funktionen heißen überall gleich (Hochladen, Speichern, Abbrechen, Schließen) und haben dieselben Symbole (Durchsicht P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Keine Bedienelemente.

### 3.3.1 Fehlerkennzeichnung (Stufe A, EN 301 549 9.3.3.1 / 10.3.3.1)

- **Arbeitsoberfläche** – ✓ erfüllt: Fehler werden als Text am Formular gemeldet (role=alert) und nennen das Feld; ungültige Felder bleiben ausgefüllt (P105-S20–S22).
- **Administration** – ✓ erfüllt: Fehler werden als Text am Formular gemeldet (role=alert) und nennen das Feld; ungültige Felder bleiben ausgefüllt (P105-S20–S22).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Fehler werden als Text am Formular gemeldet (role=alert) und nennen das Feld; ungültige Felder bleiben ausgefüllt (P105-S20–S22).
- **Migrationskonsole** – ✓ erfüllt: Fehler werden als Text am Formular gemeldet (role=alert) und nennen das Feld; ungültige Felder bleiben ausgefüllt (P105-S20–S22).
- **Prozess-Designer** – ✓ erfüllt: Fehler werden als Text am Formular gemeldet (role=alert) und nennen das Feld; ungültige Felder bleiben ausgefüllt (P105-S20–S22).
- **Office-Add-in** – ✓ erfüllt: Fehler werden als Text am Formular gemeldet (role=alert) und nennen das Feld; ungültige Felder bleiben ausgefüllt (P105-S20–S22).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 3.3.2 Beschriftungen oder Anweisungen (Stufe A, EN 301 549 9.3.3.2 / 10.3.3.2)

- **Arbeitsoberfläche** – ✓ erfüllt: Jedes Feld hat eine sichtbare Beschriftung (P105-S20–S22); axe label: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Administration** – ✓ erfüllt: Sichtbare Beschriftung für jedes Feld; die Felder mit Platzhalter als einziger Beschriftung (Audit-Override, Forensik- und Berichtsfilter) haben jetzt Labels (P105-S21).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Jedes Feld hat eine sichtbare Beschriftung (P105-S20–S22); axe label: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Migrationskonsole** – ✓ erfüllt: Jedes Feld hat eine sichtbare Beschriftung (P105-S20–S22); axe label: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Prozess-Designer** – ✓ erfüllt: Jedes Feld hat eine sichtbare Beschriftung (P105-S20–S22); axe label: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Office-Add-in** – ✓ erfüllt: Jedes Feld hat eine sichtbare Beschriftung (P105-S20–S22); axe label: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 3.3.3 Fehlerempfehlung (Stufe AA, EN 301 549 9.3.3.3 / 10.3.3.3)

- **Arbeitsoberfläche** – ✓ erfüllt: Fehlermeldungen sagen, was zu tun ist (z. B. „Bitte E-Mail oder Kontaktformular angeben.“, Formatbeispiele bei Datum und Kennzeichen), Meldungen des Servers werden im Wortlaut gezeigt (Durchsicht P105-S26).
- **Administration** – ✓ erfüllt: Fehlermeldungen sagen, was zu tun ist (z. B. „Bitte E-Mail oder Kontaktformular angeben.“, Formatbeispiele bei Datum und Kennzeichen), Meldungen des Servers werden im Wortlaut gezeigt (Durchsicht P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Fehlermeldungen sagen, was zu tun ist (z. B. „Bitte E-Mail oder Kontaktformular angeben.“, Formatbeispiele bei Datum und Kennzeichen), Meldungen des Servers werden im Wortlaut gezeigt (Durchsicht P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Fehlermeldungen sagen, was zu tun ist (z. B. „Bitte E-Mail oder Kontaktformular angeben.“, Formatbeispiele bei Datum und Kennzeichen), Meldungen des Servers werden im Wortlaut gezeigt (Durchsicht P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Fehlermeldungen sagen, was zu tun ist (z. B. „Bitte E-Mail oder Kontaktformular angeben.“, Formatbeispiele bei Datum und Kennzeichen), Meldungen des Servers werden im Wortlaut gezeigt (Durchsicht P105-S26).
- **Office-Add-in** – ✓ erfüllt: Fehlermeldungen sagen, was zu tun ist (z. B. „Bitte E-Mail oder Kontaktformular angeben.“, Formatbeispiele bei Datum und Kennzeichen), Meldungen des Servers werden im Wortlaut gezeigt (Durchsicht P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 3.3.4 Fehlervermeidung (rechtlich, finanziell, Daten) (Stufe AA, EN 301 549 9.3.3.4 / 10.3.3.4)

- **Arbeitsoberfläche** – ✓ erfüllt: Löschen geht in den Papierkorb und ist umkehrbar oder wird bestätigt; sensible Änderungen der Verwaltung laufen auf Wunsch über das Vier-Augen-Prinzip; endgültige Löschung nur nach Bestätigung (Durchsicht P105-S26).
- **Administration** – ✓ erfüllt: Löschen geht in den Papierkorb und ist umkehrbar oder wird bestätigt; sensible Änderungen der Verwaltung laufen auf Wunsch über das Vier-Augen-Prinzip; endgültige Löschung nur nach Bestätigung (Durchsicht P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Löschen geht in den Papierkorb und ist umkehrbar oder wird bestätigt; sensible Änderungen der Verwaltung laufen auf Wunsch über das Vier-Augen-Prinzip; endgültige Löschung nur nach Bestätigung (Durchsicht P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Löschen geht in den Papierkorb und ist umkehrbar oder wird bestätigt; sensible Änderungen der Verwaltung laufen auf Wunsch über das Vier-Augen-Prinzip; endgültige Löschung nur nach Bestätigung (Durchsicht P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Löschen geht in den Papierkorb und ist umkehrbar oder wird bestätigt; sensible Änderungen der Verwaltung laufen auf Wunsch über das Vier-Augen-Prinzip; endgültige Löschung nur nach Bestätigung (Durchsicht P105-S26).
- **Office-Add-in** – ✓ erfüllt: Löschen geht in den Papierkorb und ist umkehrbar oder wird bestätigt; sensible Änderungen der Verwaltung laufen auf Wunsch über das Vier-Augen-Prinzip; endgültige Löschung nur nach Bestätigung (Durchsicht P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 4.1.1 Syntaxanalyse (Stufe A, EN 301 549 9.4.1.1 / 10.4.1.1)

- **Arbeitsoberfläche** – ✓ erfüllt: Seit der Korrektur von WCAG 2.1 (2023) gilt 4.1.1 für HTML als erfüllt; in WCAG 2.2 entfallen. React erzeugt wohlgeformtes Markup; axe-Regeln zu doppelten IDs ohne Befund (a11y-check P105-S26).
- **Administration** – ✓ erfüllt: Seit der Korrektur von WCAG 2.1 (2023) gilt 4.1.1 für HTML als erfüllt; in WCAG 2.2 entfallen. React erzeugt wohlgeformtes Markup; axe-Regeln zu doppelten IDs ohne Befund (a11y-check P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Seit der Korrektur von WCAG 2.1 (2023) gilt 4.1.1 für HTML als erfüllt; in WCAG 2.2 entfallen. React erzeugt wohlgeformtes Markup; axe-Regeln zu doppelten IDs ohne Befund (a11y-check P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Seit der Korrektur von WCAG 2.1 (2023) gilt 4.1.1 für HTML als erfüllt; in WCAG 2.2 entfallen. React erzeugt wohlgeformtes Markup; axe-Regeln zu doppelten IDs ohne Befund (a11y-check P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Seit der Korrektur von WCAG 2.1 (2023) gilt 4.1.1 für HTML als erfüllt; in WCAG 2.2 entfallen. React erzeugt wohlgeformtes Markup; axe-Regeln zu doppelten IDs ohne Befund (a11y-check P105-S26).
- **Office-Add-in** – ✓ erfüllt: Seit der Korrektur von WCAG 2.1 (2023) gilt 4.1.1 für HTML als erfüllt; in WCAG 2.2 entfallen. React erzeugt wohlgeformtes Markup; axe-Regeln zu doppelten IDs ohne Befund (a11y-check P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: Gültige, getaggte PDF-Struktur aus LibreOffice; pypdf liest sie fehlerfrei (P105-S24).

### 4.1.2 Name, Rolle, Wert (Stufe A, EN 301 549 9.4.1.2 / 10.4.1.2)

- **Arbeitsoberfläche** – ✓ erfüllt: Namen, Rollen und Zustände über native Elemente oder ARIA (aria-expanded, aria-pressed, aria-current, aria-selected), in den Komponententests geprüft; axe ARIA- und Namensregeln: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Administration** – ✓ erfüllt: Namen, Rollen und Zustände über native Elemente oder ARIA (aria-expanded, aria-pressed, aria-current, aria-selected), in den Komponententests geprüft; axe ARIA- und Namensregeln: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Aktiver Reiter mit aria-current, Scroll-Behälter benannt (P105-S22); Namen, Rollen und Zustände über native Elemente oder ARIA; axe ARIA- und Namensregeln im a11y-check P105-S26 über alle Ansichten ohne Befund (Konto mit allen Rollen, Testumgebung a11y-demo).
- **Migrationskonsole** – ✓ erfüllt: Aktiver Reiter mit aria-current, Scroll-Behälter benannt (P105-S22); Namen, Rollen und Zustände über native Elemente oder ARIA; axe ARIA- und Namensregeln im a11y-check P105-S26 über alle Ansichten ohne Befund (Konto mit allen Rollen, Testumgebung a11y-demo).
- **Prozess-Designer** – ◐ teilweise: Zeichenfläche mit role=application, Namen „BPMN-Zeichenfläche“ und Tastaturhinweis; Ansichtsumschalter und Reiter mit aria-pressed; verschachtelte Knöpfe in Links entfernt. Die Elemente im SVG selbst haben keine eigenen Namen: dafür steht die Listenansicht (P105-S23).
- **Office-Add-in** – ✓ erfüllt: Namen, Rollen und Zustände über native Elemente oder ARIA (aria-expanded, aria-pressed, aria-current, aria-selected), in den Komponententests geprüft; axe ARIA- und Namensregeln: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 4.1.3 Statusmeldungen (Stufe AA, EN 301 549 9.4.1.3 / 10.4.1.3)

- **Arbeitsoberfläche** – ✓ erfüllt: Ansichtswechsel, Suchergebnis (Anzahl bzw. „Keine Treffer“) und Laden über role=status; alle Fehlermeldungen nach Aktionen mit role=alert (Durchsicht aller {…Error && …}-Stellen, P105-S20); Live-Regionen sind vor ihrem Text vorhanden.
- **Administration** – ✓ erfüllt: Erfolgs- und Fortschrittsmeldungen in role=status, Fehler in role=alert; die Live-Regionen bestehen vor ihrem Text (P105-S21/S22, Durchsicht P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Erfolgs- und Fortschrittsmeldungen in role=status, Fehler in role=alert; die Live-Regionen bestehen vor ihrem Text (P105-S21/S22, Durchsicht P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Erfolgs- und Fortschrittsmeldungen in role=status, Fehler in role=alert; die Live-Regionen bestehen vor ihrem Text (P105-S21/S22, Durchsicht P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Erfolgs- und Fortschrittsmeldungen in role=status, Fehler in role=alert; die Live-Regionen bestehen vor ihrem Text (P105-S21/S22, Durchsicht P105-S26).
- **Office-Add-in** – ✓ erfüllt: Erfolgs- und Fortschrittsmeldungen in role=status, Fehler in role=alert; die Live-Regionen bestehen vor ihrem Text (P105-S21/S22, Durchsicht P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 2.4.11 Fokus nicht verdeckt (Minimum) (Stufe AA, EN 301 549 9.2.4.11 / 10.2.4.11)

- **Arbeitsoberfläche** – ✓ erfüllt: Fokus-verdeckt-Probe des a11y-check: kein fokussiertes Element ganz von Kopfzeile, Bannern oder Schubladen verdeckt (P105-S26).
- **Administration** – ✓ erfüllt: Fokus-verdeckt-Probe des a11y-check: kein fokussiertes Element ganz von Kopfzeile, Bannern oder Schubladen verdeckt (P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Fokus-verdeckt-Probe des a11y-check: kein fokussiertes Element ganz von Kopfzeile, Bannern oder Schubladen verdeckt (P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Fokus-verdeckt-Probe des a11y-check: kein fokussiertes Element ganz von Kopfzeile, Bannern oder Schubladen verdeckt (P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Fokus-verdeckt-Probe des a11y-check: zwei Hinweise in der DMN-Tabelle („Eingabe/Ausgabe bearbeiten“) per Screenshot geprüft: der Knopf ist mit Fokusring vollständig sichtbar, die Probe trifft ein durchsichtiges Ziehsymbol von dmn-js darüber (P105-S26). Sonst kein Hinweis.
- **Office-Add-in** – ✓ erfüllt: Fokus-verdeckt-Probe des a11y-check: kein fokussiertes Element ganz von Kopfzeile, Bannern oder Schubladen verdeckt (P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 2.5.7 Ziehbewegungen (Stufe AA, EN 301 549 9.2.5.7 / 10.2.5.7)

- **Arbeitsoberfläche** – ✓ erfüllt: Jedes Ziehen hat einen Weg ohne Ziehen: Ordner → „Verschieben nach …“; Zeichnen von Bereichen/Notizen/Markierungen → Formular bzw. Texteingabe; Splitter → Pfeiltasten; Dateien in den Upload ziehen → Dateiauswahl; Arbeitsbereich-Anordnung → „Standardanordnung“ und dockview-Tastatur (P105-S20).
- **Administration** – ✓ erfüllt: Keine Funktion verlangt Ziehen (Durchsicht P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Keine Funktion verlangt Ziehen (Durchsicht P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Keine Funktion verlangt Ziehen (Durchsicht P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Anlegen und Verbinden ohne Ziehen in „Ablauf als Liste“; das Verschieben von Formen auf der Zeichenfläche ändert nur die Darstellung. DMN-Spalten lassen sich über das Kontextmenü ausschneiden und einfügen (P105-S23).
- **Office-Add-in** – ✓ erfüllt: Keine Funktion verlangt Ziehen (Durchsicht P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 2.5.8 Zielgröße (Minimum) (Stufe AA, EN 301 549 9.2.5.8 / 10.2.5.8)

- **Arbeitsoberfläche** – ✓ erfüllt: Zielgröße mindestens 24 px oder ausreichender Abstand: Symbolknöpfe 36 px, Kontrollkästchen 16 px mit 4 px Rand (P105-S21); axe target-size: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Administration** – ✓ erfüllt: Radios und Checkboxen 16 px mit 4 px Abstand; axe target-size über 45 Seiten ohne Befund (P105-S21).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Zielgröße mindestens 24 px oder ausreichender Abstand: Symbolknöpfe 36 px, Kontrollkästchen 16 px mit 4 px Rand (P105-S21); axe target-size: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Migrationskonsole** – ✓ erfüllt: Zielgröße mindestens 24 px oder ausreichender Abstand: Symbolknöpfe 36 px, Kontrollkästchen 16 px mit 4 px Rand (P105-S21); axe target-size: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Prozess-Designer** – ✓ erfüllt: Zielgröße mindestens 24 px oder ausreichender Abstand: Symbolknöpfe 36 px, Kontrollkästchen 16 px mit 4 px Rand (P105-S21); axe target-size: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Office-Add-in** – ✓ erfüllt: Zielgröße mindestens 24 px oder ausreichender Abstand: Symbolknöpfe 36 px, Kontrollkästchen 16 px mit 4 px Rand (P105-S21); axe target-size: a11y-check P105-S26 über alle Ansichten aller Apps ohne Befund.
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 3.2.6 Konsistente Hilfe (Stufe A, EN 301 549 9.3.2.6 / 10.3.2.6)

- **Arbeitsoberfläche** – ✓ erfüllt: „Hilfe“ und „Barrierefreiheit“ stehen in jeder Ansicht an derselben Stelle (unten auf der Anmeldeseite und im Kontomenü); Seiten /hilfe/ und /barrierefreiheit/ (P105-S25).
- **Administration** – ✓ erfüllt: „Hilfe“ und „Barrierefreiheit“ stehen in jeder Ansicht an derselben Stelle (unten auf der Anmeldeseite und im Kontomenü); Seiten /hilfe/ und /barrierefreiheit/ (P105-S25).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: „Hilfe“ und „Barrierefreiheit“ stehen in jeder Ansicht an derselben Stelle (unten auf der Anmeldeseite und im Kontomenü); Seiten /hilfe/ und /barrierefreiheit/ (P105-S25).
- **Migrationskonsole** – ✓ erfüllt: „Hilfe“ und „Barrierefreiheit“ stehen in jeder Ansicht an derselben Stelle (unten auf der Anmeldeseite und im Kontomenü); Seiten /hilfe/ und /barrierefreiheit/ (P105-S25).
- **Prozess-Designer** – ✓ erfüllt: „Hilfe“ und „Barrierefreiheit“ stehen in jeder Ansicht an derselben Stelle (unten auf der Anmeldeseite und im Kontomenü); Seiten /hilfe/ und /barrierefreiheit/ (P105-S25).
- **Office-Add-in** – ✓ erfüllt: „Hilfe“ und „Barrierefreiheit“ stehen in jeder Ansicht an derselben Stelle (unten im Aufgabenbereich; beide Seiten öffnen auch ohne Word); Seiten /hilfe/ und /barrierefreiheit/ (P105-S25).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – ✓ erfüllt: Die Hilfe-PDF verweist wie die Seite auf die Erklärung zur Barrierefreiheit; die übrigen PDFs enthalten keine Hilfe (P105-S25).

### 3.3.7 Redundante Eingabe (Stufe A, EN 301 549 9.3.3.7 / 10.3.3.7)

- **Arbeitsoberfläche** – ✓ erfüllt: Kein Ablauf fragt dieselbe Angabe zweimal ab; mehrschrittige Abläufe (Hochladen, Paketimport, Aussonderung) übernehmen Eingaben aus dem vorigen Schritt (Durchsicht P105-S26).
- **Administration** – ✓ erfüllt: Kein Ablauf fragt dieselbe Angabe zweimal ab; mehrschrittige Abläufe (Hochladen, Paketimport, Aussonderung) übernehmen Eingaben aus dem vorigen Schritt (Durchsicht P105-S26).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Kein Ablauf fragt dieselbe Angabe zweimal ab; mehrschrittige Abläufe (Hochladen, Paketimport, Aussonderung) übernehmen Eingaben aus dem vorigen Schritt (Durchsicht P105-S26).
- **Migrationskonsole** – ✓ erfüllt: Kein Ablauf fragt dieselbe Angabe zweimal ab; mehrschrittige Abläufe (Hochladen, Paketimport, Aussonderung) übernehmen Eingaben aus dem vorigen Schritt (Durchsicht P105-S26).
- **Prozess-Designer** – ✓ erfüllt: Kein Ablauf fragt dieselbe Angabe zweimal ab; mehrschrittige Abläufe (Hochladen, Paketimport, Aussonderung) übernehmen Eingaben aus dem vorigen Schritt (Durchsicht P105-S26).
- **Office-Add-in** – ✓ erfüllt: Kein Ablauf fragt dieselbe Angabe zweimal ab; mehrschrittige Abläufe (Hochladen, Paketimport, Aussonderung) übernehmen Eingaben aus dem vorigen Schritt (Durchsicht P105-S26).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

### 3.3.8 Barrierefreie Authentifizierung (Minimum) (Stufe AA, EN 301 549 9.3.3.8 / 10.3.3.8)

- **Arbeitsoberfläche** – ✓ erfüllt: Anmeldung mit Kennwort ohne kognitiven Test: Einfügen und Kennwortmanager möglich (autocomplete username/current-password); alternativ SSO bzw. Kerberos ohne Eingabe (P105-S8–S11).
- **Administration** – ✓ erfüllt: Anmeldung mit Kennwort ohne kognitiven Test: Einfügen und Kennwortmanager möglich (autocomplete username/current-password); alternativ SSO bzw. Kerberos ohne Eingabe (P105-S8–S11).
- **Prüf- und Freigabeoberfläche** – ✓ erfüllt: Anmeldung mit Kennwort ohne kognitiven Test: Einfügen und Kennwortmanager möglich (autocomplete username/current-password); alternativ SSO bzw. Kerberos ohne Eingabe (P105-S8–S11).
- **Migrationskonsole** – ✓ erfüllt: Anmeldung mit Kennwort ohne kognitiven Test: Einfügen und Kennwortmanager möglich (autocomplete username/current-password); alternativ SSO bzw. Kerberos ohne Eingabe (P105-S8–S11).
- **Prozess-Designer** – ✓ erfüllt: Anmeldung mit Kennwort ohne kognitiven Test: Einfügen und Kennwortmanager möglich (autocomplete username/current-password); alternativ SSO bzw. Kerberos ohne Eingabe (P105-S8–S11).
- **Office-Add-in** – ✓ erfüllt: Anmeldung mit Kennwort ohne kognitiven Test: Einfügen und Kennwortmanager möglich (autocomplete username/current-password); alternativ SSO bzw. Kerberos ohne Eingabe (P105-S8–S11).
- **Von OG Doc erzeugte PDF-Dokumente (EN 301 549 Kapitel 10)** – – n. a.: Die von OG Doc erzeugten PDFs (Exportverlauf, Inhaltsverzeichnis, Trennblatt, Berichte, Serienbriefe, Hilfe) sind nicht interaktiv: keine Bedienelemente, Formularfelder oder Verweise (P105-S24/S26).

## Weitere Anforderungen der EN 301 549

- **5.2 Aktivierung von Barrierefreiheitsfunktionen** – ✓ erfüllt: Die Barrierefreiheitsfunktionen sind ohne Hilfsmittel erreichbar: Darstellung hell, dunkel, kontrastreich und Sprache im Kontomenü; Zoom über den Browser; Hilfe und Erklärung ohne Anmeldung (P105-S19/S25).
- **5.3 Biometrie** – – n. a.: OG Doc nutzt keine biometrische Erkennung; die Anmeldung erfolgt über Kennwort, SSO oder Kerberos.
- **5.4 Erhalt von Barrierefreiheitsinformationen bei der Konvertierung** – ✓ erfüllt: Konvertierungen erhalten Barrierefreiheitsinformationen: Office- und Textdokumente werden getaggt in PDF umgewandelt, Exporte führen den Strukturbaum des Dokuments mit dem Verlaufsblatt zusammen (P105-S24).
- **5.9 Gleichzeitige Nutzeraktionen** – ✓ erfüllt: Keine Funktion verlangt gleichzeitige Aktionen (z. B. zwei Tasten oder Finger gleichzeitig); Tastenkürzel sind Folgen oder einfache Kombinationen mit Hilfstasten.
- **11.7 Nutzerpräferenzen** – ✓ erfüllt: OG Doc folgt den Einstellungen von System und Browser: Farbschema (prefers-color-scheme), reduzierte Bewegung, Schriftgröße und Zoom, Sprache des Office-Hosts (P105-S19, ADR 0167).
- **11.8.1 Inhaltstechnologie** – ✓ erfüllt: Was OG Doc selbst erzeugt, ist barrierefrei auszeichenbar: getaggte PDFs mit Sprache, Titel und Struktur (P105-S24).
- **11.8.2 Barrierefreie Inhaltserstellung** – ◐ teilweise: Serienbriefe und Umwandlungen werden getaggt; hochgeladene Dokumente bleiben Inhalte der Nutzenden. OG Doc weist beim Export auf nicht getaggte PDF-Dateien hin, prüft aber deren Inhalt nicht.
- **11.8.3 Erhalt von Barrierefreiheitsinformationen bei Transformationen** – ✓ erfüllt: Umwandlungen und Exporte erhalten die Auszeichnung: getaggte Umwandlung, zusammengeführter Strukturbaum, Seitenzahlen und Stempel als Artefakte (P105-S24).
- **11.8.4 Reparaturhilfe** – ◐ teilweise: Beim Export eines nicht getaggten PDF erscheint ein Hinweis (ADR 0119); eine Reparaturhilfe für Dokumentinhalte gibt es nicht.
- **11.8.5 Vorlagen** – ◐ teilweise: Serienbriefvorlagen stammen vom Betreiber; OG Doc taggt das Ergebnis, prüft die Vorlage selbst aber nicht auf Barrierefreiheit.
- **12.1.1 Barrierefreiheits- und Kompatibilitätsmerkmale (Produktdokumentation)** – ✓ erfüllt: Die Hilfe jeder App beschreibt Aufbau, Tastaturbedienung, Bildschirmleser, Darstellung und Vergrößerung sowie die Alternativen (z. B. „Ablauf als Liste“); Quelle docs/help/<app>.md, in der App unter /hilfe/ (P105-S25).
- **12.1.2 Barrierefreie Dokumentation** – ✓ erfüllt: Die Hilfe ist barrierefreies HTML in der App (vom a11y-check geprüft) und als getaggtes PDF mit Sprache und Titel abrufbar (/hilfe.pdf, scripts/build-help-pdf.sh, pdf_accessibility_issues ohne Befund; P105-S25).
- **12.2.2 Informationen zu Barrierefreiheits- und Kompatibilitätsmerkmalen (Support)** – ◐ teilweise: Für den Support liegen Hilfe, Erklärung und Betreiberdokumentation vor (docs/operations/accessibility.md); der Supportprozess selbst (Erreichbarkeit, barrierefreie Kommunikation) ist Sache des Betreibers.
- **12.2.3 Effektive Kommunikation (Support)** – ◐ teilweise: Für den Support liegen Hilfe, Erklärung und Betreiberdokumentation vor (docs/operations/accessibility.md); der Supportprozess selbst (Erreichbarkeit, barrierefreie Kommunikation) ist Sache des Betreibers.
- **12.2.4 Barrierefreie Dokumentation (Support)** – ◐ teilweise: Für den Support liegen Hilfe, Erklärung und Betreiberdokumentation vor (docs/operations/accessibility.md); der Supportprozess selbst (Erreichbarkeit, barrierefreie Kommunikation) ist Sache des Betreibers.
