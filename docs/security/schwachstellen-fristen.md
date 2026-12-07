# Behebungsfristen für Schwachstellen in OG Doc

Dieses Dokument legt fest, in welcher Zeit OG Doc bekannte Schwachstellen in seinen Komponenten
behebt, wie diese Fristen gemessen werden und wie Betreiber den Stand ihrer Installation sehen. Es
richtet sich an Auftraggeber, Informationssicherheitsbeauftragte und Betreiber.

Grundlage sind [ADR 0289](../adr/0289-operations-hardening-scoping.md) (Entscheidung 6) und die
Schwachstellenprüfung nach [ADR 0272](../adr/0272-vulnerability-checks.md).
**OG Doc ist nicht zertifiziert**; die Fristen sind eine Zusage des Herstellers, keine Bestätigung
durch Dritte.

## 1. Die Fristen

| Schweregrad | CVSS-Basiswert | Frist |
|---|---|---|
| kritisch | 9,0 – 10,0 | **48 Stunden** |
| hoch | 7,0 – 8,9 | **7 Tage** |
| mittel | 4,0 – 6,9 | **30 Tage** |
| niedrig | 0,1 – 3,9 | **90 Tage** |
| unbewertet | – | wie mittel (30 Tage), bis eine Bewertung vorliegt |

- **Was die Fristen umfassen:** Schwachstellen in OG Doc selbst und in den mitgelieferten
  Abhängigkeiten: Python-Pakete, JavaScript-Pakete der Oberflächen sowie die Betriebssystem-Pakete
  der Images.
- **Woher der Schweregrad kommt:** aus der Schwachstellenprüfung. Grundlage ist die Bewertung der
  GitHub-Advisory-Datenbank oder, wo sie fehlt, der aus dem CVSS-3.x-Vektor berechnete Basiswert
  (ADR 0272, Entscheidung 6).
- **Wann eine Frist erfüllt ist:** wenn ein OG-Doc-Release vorliegt, das den Befund schließt. Das
  Release enthält dann die korrigierte Version der Abhängigkeit oder die Korrektur in OG Doc.
- **Kein Langzeit-Support:** Es gibt keine LTS-Linien. Jedes Release ersetzt das vorige, Korrekturen
  werden nicht in ältere Versionen zurückportiert. Der Weg zur Behebung ist das Update auf das
  aktuelle Release. Dank der Schema-Migrationen läuft es ohne Ausfallzeit (ADR 0260, ADR 0289
  Entscheidung 1).

## 2. Ab wann eine Frist läuft

Die Frist läuft ab dem Zeitpunkt, **zu dem upstream eine Korrektur verfügbar ist oder der Befund
bestätigt ist**. In einer Installation zeigt die Schwachstellenprüfung beides:

- **Bestätigt** ist ein Befund, sobald eine Prüfung ihn im Inventar der Installation findet.
- **Eine Korrektur ist verfügbar**, sobald eine Prüfung eine korrigierte Version der betroffenen
  Komponente nennt.

OG Doc führt dafür für jede Schwachstelle über alle Prüfungen hinweg Buch. Erfasst werden:

- wann sie zuerst gefunden wurde;
- seit wann eine Korrektur bekannt ist;
- wann sie zuletzt gefunden wurde;
- wann sie nicht mehr auftrat.

Die Frist läuft ab der **ersten Prüfung, die eine Korrektur kannte**.

- **Ohne Korrektur läuft die Frist noch nicht.** Angezeigt wird der Befund mit seinem Alter seit
  dem ersten Fund. Bis eine Korrektur verfügbar ist, schützen Gegenmaßnahmen, etwa Konfiguration,
  Netzregeln oder das Abschalten einer Funktion. Sie werden im Sicherheitshinweis des Herstellers
  genannt.
- **Dieselbe Schwachstelle unter anderer Kennung** (CVE, GHSA, PYSEC, DEBIAN-CVE …) ist derselbe
  Befund mit derselben Frist.
- **Behoben** ist ein Befund, sobald eine Prüfung ihn nicht mehr findet. Er gilt als fristgerecht
  behoben, wenn das vor Fristablauf geschah. Taucht er wieder auf, etwa weil ein Update
  zurückgenommen wurde, zählt die ursprüngliche Frist weiter.

Wie aktuell diese Zeitpunkte sind, hängt davon ab, wie oft geprüft wird. Die Prüfung läuft
standardmäßig alle 24 Stunden (`DMS_VULNERABILITY_SCAN_INTERVAL_HOURS`). In einer Installation ohne
Internetzugang ist zusätzlich entscheidend, wie aktuell die eingespielte Schwachstellen-Datenbank
ist. Dafür gibt es die Regel „Schwachstellen-Datenbank veraltet“, siehe Abschnitt 3.

## 3. Wo der Stand zu sehen ist

- **admin-ui, Sicherheit → Schwachstellen:**
  - Jede Schwachstelle der letzten Prüfung zeigt ihre Behebungsfrist: noch so viele Tage oder Stunden
    (mit Datum), „überfällig seit …“ (rot hervorgehoben) oder „läuft noch nicht (kein Fix)“.
  - Die Übersicht nennt die Zahl der überfälligen Befunde.
  - Der Filter „Nur überfällige“ zeigt nur diese.
- **CLI:**
  - `dms vulnerabilities report` zeigt den Bericht mit einer Spalte für die Frist; `--overdue` zeigt nur
    überfällige.
  - `dms vulnerabilities findings [--status open|overdue|no_fix|resolved|all]` zeigt alle Befunde über
    die Prüfungen hinweg, überfällige zuerst. Sind welche überfällig, endet der Befehl mit Exit-Code 1;
    das eignet sich für Überwachungs-Skripte.
- **Monitoring:**
  - Der Sensor `vulnerabilities.overdue{severity}` zählt die überfälligen Befunde.
  - Die Standardregel „Überfällige Schwachstellen“ (Paket `monitoring-defaults` ab 1.6.0) meldet einen
    Fehler, sobald einer überfällig ist.
- **Schnittstelle:** `GET /api/monitoring-service/vulnerabilities/findings` und die Fristangaben je
  Eintrag in `GET /api/monitoring-service/vulnerabilities/scans/latest`.

Alle Ansichten brauchen das Recht der Domäne „Monitoring“ (`domain-admin-monitoring`).

## 4. Was der Hersteller zusagt, was der Betreiber tut

- **Hersteller:** stellt innerhalb der Frist ein Release bereit, das den Befund schließt. Er
  benennt die geschlossenen Kennungen im Änderungsprotokoll (`CHANGELOG.md`, Abschnitt „Security“)
  und, wo eine Korrektur fehlt, in einem Sicherheitshinweis die Gegenmaßnahmen.
- **Betreiber:**
  - führt regelmäßig die Schwachstellenprüfung durch (automatisch oder per `dms vulnerabilities scan`);
  - hält die Schwachstellen-Datenbank aktuell, wenn die Installation keinen Internetzugang hat;
  - spielt Releases mit Sicherheitskorrekturen zeitnah ein.

  Die Fristanzeige der Installation zeigt dabei, ob die Korrektur dort tatsächlich angekommen ist.
  Ein Release ist erst wirksam, wenn es installiert ist.

## 5. Grenzen

- **Kein Ersatz für weitere Prüfungen:** Die Prüfung erkennt Schwachstellen in Komponenten, die eine
  Advisory-Datenbank kennt. Schwachstellen im Code von OG Doc ohne Advisory meldet der Hersteller
  selbst, mit derselben Frist ab Bestätigung. Penetrationstests und Code-Reviews ersetzt sie nicht.
- **Was nicht im Inventar steht, wird nicht geprüft:** Komponenten außerhalb des Inventars, etwa die
  Datenbank oder der Objektspeicher des Betreibers, fallen nicht unter die Prüfung. Für sie gilt die
  Zusage ihres Herstellers.
- **Ausschreibungen:** Eine Forderung nach einer jährlichen LTS-Version mit mindestens 24 Monaten
  Unterstützung erfüllt OG Doc nicht. Das ist eine bewusste Entscheidung. Angeboten werden
  stattdessen diese Fristen und Updates ohne Ausfallzeit.
