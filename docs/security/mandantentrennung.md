# Mandantentrennung in OG Doc

Dieses Dokument beschreibt, wie OG Doc die Daten mehrerer Mandanten auf einer gemeinsamen Plattform
voneinander trennt, welche Grenzen diese Trennung hat und wie sie nachgewiesen wird. Es richtet sich
an Auftraggeber, Informationssicherheitsbeauftragte und Betreiber.

Grundlage ist [ADR 0288](../adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md).
Der Bezug zum IT-Grundschutz des BSI (Abschnitt 7) zeigt, wo die Maßnahmen Anforderungen der
genannten Bausteine aufgreifen. **OG Doc ist nicht zertifiziert**; dieses Dokument ersetzt weder eine
Zertifizierung noch die Sicherheitskonzeption des Betreibers.

## 1. Das Modell: ein Mandant ist eine eigene Installation

Ein Mandant ist eine **vollständige OG-Doc-Installation**: eigene Container für jeden Dienst, eigene
Konfiguration, eigene Schlüssel. Mandanten teilen sich keine Anwendungsprozesse. Gemeinsam nutzen
können sie nur die vier Infrastrukturbestandteile der Plattform:

| Bestandteil | gemeinsam: Trennung innerhalb des Bestandteils | eigen |
|---|---|---|
| PostgreSQL | eigene Datenbank je Mandant, eigene Rollen mit Mandanten-Präfix, Verbindungsrecht nur zur eigenen Datenbank | eigener Datenbankserver |
| Objektspeicher (S3) | eigener Bucket, eigener Zugangsschlüssel mit einer Richtlinie nur für diesen Bucket | eigener Objektspeicher |
| NATS (Ereignisse) | eigenes NATS-Konto je Mandant mit eigenen Streams | eigener NATS-Server |
| Keycloak (Anmeldung) | ein gemeinsamer Realm; der Mandant ist ein Merkmal der Person (`og_tenant`) | eigenes Keycloak mit eigenem Realm |
| Redis | – | immer je Installation |

Je Bestandteil entscheidet der Kunde, ob er ihn teilt oder eigen betreibt. Ein eigener Bestandteil
ist immer möglich, etwa für einen Mandanten mit höherem Schutzbedarf. Angelegt, gesperrt und gelöscht
werden Mandanten zentral über die Flottenverwaltung (fleet-management); das Löschen braucht die
Freigabe durch einen zweiten Betreiber (Vier-Augen-Prinzip).

## 2. Trennung je Bestandteil

### 2.1 Anwendungsdienste

- Jeder Mandant hat eigene Prozesse für alle Dienste. In Docker Compose ist das ein eigenes Projekt,
  in Kubernetes ein eigenes Helm-Release.
- Jeder Mandant hat eigene Signaturschlüssel für seine eigenen Token (technische Konten, Gäste) und
  einen eigenen Plattform-Schlüssel, mit dem die Plattform ihn anspricht. Ein Token oder Schlüssel
  eines Mandanten wird bei keinem anderen angenommen.
- Das Gateway eines Mandanten nimmt nur Token an, die diesen Mandanten nennen: bei Personen das
  Merkmal `og_tenant`, bei Fachverfahren-Clients das Mandanten-Merkmal des Clients. Token aus einem
  anderen Keycloak-Realm oder mit fremder Signatur scheitern an der Prüfung.

### 2.2 PostgreSQL

- Je Mandant gibt es eine Datenbank (`dms_<mandant>`), je Dienst eine Rolle (`<mandant>_svc_<schema>`)
  und eine Eigentümer-Rolle.
- Die Rollen eines Mandanten dürfen sich nur mit dessen Datenbank verbinden (`CONNECT` entzogen,
  Regeln in `pg_hba`). Innerhalb der Datenbank hat jeder Dienst nur sein eigenes Schema.
- Das Verbindungsbudget je Mandant begrenzt, wie viele Verbindungen ein Mandant belegen kann.

### 2.3 NATS (Ereignisse)

- Jeder Mandant hat ein eigenes NATS-Konto. Konten sind in NATS getrennte Namensräume: Ein Mandant
  sieht und erzeugt nur Ereignisse in seinem Konto, auch wenn die Themen gleich heißen.
- Die Dienste melden sich mit den Zugangsdaten ihres Mandanten an.
- Webhooks und die Schnittstellen für Fachverfahren werten nur die Ereignisse des eigenen Kontos aus.

### 2.4 Objektspeicher (S3)

- Jeder Mandant hat einen eigenen Bucket und einen eigenen Zugangsschlüssel. Dessen Richtlinie erlaubt
  alles in diesem einen Bucket und nichts sonst, auch kein Auflisten der übrigen Buckets.
- Speicherziele werden aus einem Secret gelesen; Zugangsdaten stehen nicht in der Konfiguration der
  Dienste.

### 2.5 Keycloak

**Gemeinsamer Realm:**

- Eine Person gehört über das Merkmal `og_tenant` zu einem oder mehreren Mandanten. Nur Verwalter
  können dieses Merkmal ändern; die Person selbst kann es nicht.
- Die Rollen eines Mandanten sind Client-Rollen seines eigenen Clients (`<mandant>-dms-api`).
- Gruppen liegen unter `/<mandant>`, Verzeichnisanbindungen und Identitätsanbieter tragen den
  Mandanten im Namen.
- Der auth-service eines Mandanten verwaltet nur dessen Personen, Rollen, Gruppen und Clients. Andere
  Personen gibt es für ihn nicht (Antwort „nicht gefunden“). Eine Person, die auch zu einem anderen
  Mandanten gehört, kann er nicht löschen (nur aus seinem Mandanten entfernen) und ihr Kennwort nicht
  zurücksetzen.
- Verzeichnisanbindungen (AD/LDAP) und SAML-Anbieter eines Mandanten wendet die Plattform an, nicht
  der Mandant selbst.

**Eigenes Keycloak:** Der Mandant hat einen eigenen Realm auf einem eigenen Server; es gibt keine
gemeinsamen Konten.

### 2.6 Netz

- **Kubernetes:** Die NetworkPolicies eines Mandanten-Release verweigern standardmäßig alles. Erlaubt
  sind:
  - Verkehr zwischen den Pods desselben Release. Die Auswahl erfolgt über das Release-Merkmal, sodass
    zwei Mandanten auch im selben Namespace getrennt bleiben;
  - DNS;
  - die gemeinsamen Bestandteile der Plattform, nur aus deren Namespace und nur auf ihren Ports
    (PostgreSQL 5432, NATS 4222, S3 9000/443, Keycloak 8080);
  - für die wenigen Dienste, die das brauchen (E-Mail, Signaturprüfung, Webhooks), das Internet
    außerhalb der privaten Adressbereiche;
  - der Zugang vom Ingress-Controller zu den veröffentlichten Diensten.

  Die Flottenverwaltung schaltet diese Regeln im Paket jedes neuen Mandanten ein.
- **Docker Compose (Entwicklungsplattform):** Jeder Mandant hat ein eigenes Netz. Zur Plattform
  führen nur Weiterleitungen zu den gemeinsamen Bestandteilen; die Dienste eines Mandanten sind aus
  dem Plattformnetz nicht erreichbar.

### 2.6a Transportverschlüsselung (Kubernetes, seit P105-S57)

- **Zwischen den Diensten:** Mit `mesh.enabled` läuft jeder Dienst-Pod mit dem Proxy eines Service
  Mesh (erprobt: Linkerd). Jede Verbindung zwischen zwei Diensten ist dann gegenseitig authentisiertes
  TLS. Jeder Dienst hat ein eigenes Dienstkonto und damit eine eigene Identität im Mesh. Redis, das
  kein eigenes TLS hat, ist ebenfalls im Mesh.
- **Zu den gemeinsamen Bestandteilen:** einzeln schaltbar (`tls.*`):
  - PostgreSQL mit `verify-full`. Ein mitgeliefertes PostgreSQL nimmt Netzverbindungen dann nur noch
    über TLS an;
  - NATS über TLS mit geprüftem Serverzertifikat;
  - S3 über HTTPS;
  - die interne Adresse von Keycloak über HTTPS.
- **Zertifikate:** für die Entwicklung erzeugt das Chart eine eigene CA. Im Betrieb kommen CA und
  Serverzertifikate vom Betreiber.
- **Nachweis auf kind:** `scripts/k8s/smoke-check.py --hardened` prüft:
  - alle Kanten zwischen Diensten sind gegenseitiges TLS mit den Identitäten beider Seiten;
  - alle Verbindungen zu PostgreSQL und NATS sind TLS;
  - MinIO und Keycloak antworten nur über HTTPS;
  - eine PostgreSQL-Verbindung ohne TLS wird abgewiesen.
- **Docker Compose** bleibt innerhalb des Projektnetzes unverschlüsselt (Entwicklungsplattform, siehe
  Abschnitt 5).

### 2.7 Plattformdienste

- Die Flottenverwaltung läuft einmal je Plattform. Sie spricht jeden Mandanten über dessen Gateway
  und mit dessen eigenem Plattform-Schlüssel an.
- Sie liest nur Lizenz-, Status- und Identitätseinstellungen und überträgt Freigabe-Hinweise mit
  deren Metadaten. Dokumentinhalte liest sie nicht.
- Mandanten rufen einander nie direkt auf.
- Der Föderations-Hub für Dokumentübergaben zwischen Installationen läuft ebenfalls einmal je
  Plattform und arbeitet mit eigenen Schlüsseln je Installation. Er ist nicht Teil eines Mandanten.

## 3. Gewollte Zugriffe über Mandantengrenzen

Drei Funktionen überschreiten Mandantengrenzen. Für jede gilt: Der Zugriff ist ausdrücklich
eingerichtet, beschränkt und protokolliert.

- **Personen in mehreren Mandanten:**
  - Ein Verwalter nimmt eine Person eines anderen Mandanten auf. Dafür müssen Benutzername **und**
    E-Mail passen; ein erratener Name genügt nicht.
  - Die Person hat dann in jedem Mandanten eigene, getrennt vergebene Rechte.
- **Freigaben an Gäste:** Wer Vollzugriff auf eine Akte oder einen Vorgang hat, kann sie mit einer
  Person oder Gruppe eines anderen Mandanten teilen.
  - Die Gäste sehen nur das Geteilte, höchstens mit „Bearbeiten“, nie mit Verwaltungsrechten und
    nicht mit den Rechten, die im teilenden Mandanten für „alle“ gelten.
  - Gäste sind sichtbar gekennzeichnet.
  - Der teilende Mandant protokolliert die Freigabe und jede Ansicht und jedes Herunterladen eines
    Gastes; der Heimatmandant protokolliert Erhalt und Ende.
  - Ein Widerruf beendet den Zugriff sofort.
- **Brokering mit eigenem Keycloak:**
  - Personen eines Mandanten mit eigenem Keycloak melden sich bei anderen Mandanten über ihr eigenes
    Keycloak an und umgekehrt. Vermittelt wird das über den gemeinsamen Realm; die Plattform richtet es
    ein.
  - Die Personen kommen dabei nur als Gäste mit einer Freigabe hinein. Ihr Keycloak-Token wird vom
    Gateway abgelehnt; gültig ist nur das Gast-Token des Mandanten.

## 4. Was die Plattformbetreiber sehen können

Die Betreiber der Plattform verwalten die gemeinsamen Bestandteile mit deren höchsten Rechten:

- den Superuser von PostgreSQL;
- den Betreiber der NATS-Konten;
- den Root-Zugang des Objektspeichers;
- den Master-Verwalter von Keycloak.

Technisch können sie damit auf die Daten aller Mandanten zugreifen, die diese Bestandteile teilen. Die
Mandantentrennung schützt Mandanten **voneinander**, nicht vor dem Betreiber der gemeinsamen
Bestandteile. Wer den Betreiber nicht einbeziehen will oder darf, wählt den betreffenden Bestandteil
als eigenen.

## 5. Grenzen und Restrisiken

1. **Gemeinsamer Keycloak-Realm:**
   - Keycloak selbst trennt die Mandanten eines Realms nicht. Das Dienstkonto, mit dem der
     auth-service eines Mandanten Personen verwaltet (`<mandant>-auth-admin`), hat in Keycloak
     realmweite Rechte.
   - Die Trennung leistet der auth-service des Mandanten, der nur mit dessen Personen arbeitet. Wer
     die Zugangsdaten dieses Dienstkontos erlangt, kann die Personen anderer Mandanten im Realm sehen
     und ändern.
   - Die Isolationssuite weist diesen Punkt ausdrücklich als Hinweis aus.
   - Für Mandanten mit höherem Schutzbedarf ist ein eigenes Keycloak vorgesehen.
2. **Benutzernamen** sind im gemeinsamen Realm realmweit eindeutig. Dass ein Name vergeben ist, lässt
   sich deshalb erkennen.
3. **Gemeinsame Bestandteile, gemeinsame Verfügbarkeit:** Fällt ein gemeinsamer Bestandteil aus, sind
   alle Mandanten betroffen, die ihn teilen. Die Verbindungsbudgets begrenzen, dass ein Mandant die
   Datenbank für die anderen auslastet; eine vollständige Leistungsisolation leisten sie nicht.
4. **Entwicklungsplattform:** Docker Compose dient der Entwicklung und Erprobung. Die Netzregeln aus
   Abschnitt 2.6 und die Transportverschlüsselung aus Abschnitt 2.6a (Kubernetes) gelten dort nicht;
   der Verkehr im Projektnetz ist unverschlüsselt.
5. **Betreiber:** siehe Abschnitt 4.

## 6. Nachweis

### 6.1 Isolationssuite

`scripts/platform/isolation-check.py` prüft zwei laufende Mandanten in beide Richtungen: Mandant A
erreicht über keinen Kanal Daten von Mandant B. Für jede Richtung legt sie in B eine Person, einen
Fachverfahren-Client, eine Akte und ein Dokument an und versucht dann mit den Zugangsdaten von A:

| Kanal | Prüfungen |
|---|---|
| REST (Gateway) | Token des technischen Kontos, einer Person und eines Fachverfahren-Clients von A bei B; Anmeldung der Person von A bei B; Dokument- und Akten-Kennungen von B bei A |
| Suche | A findet das Dokument von B nicht (Gegenprobe: B findet es) |
| CMIS, WebDAV, OData | Zugangsdaten von A bei B (Gegenprobe: B mit den eigenen) |
| Ereignisse (NATS) | ein Abonnement mit den Zugangsdaten von A sieht kein Ereignis von B (Gegenprobe: das von B sieht es) |
| Objektspeicher | der Schlüssel von A kann den Bucket von B weder auflisten noch daraus lesen |
| Datenbank | die Rolle von A kann sich nicht mit der Datenbank von B verbinden (Gegenprobe: mit der eigenen) |
| Identität | die Personenliste von A enthält niemanden von B; die Person von B ist bei A „nicht gefunden“; A kann ihr Kennwort nicht setzen; das Keycloak-Dienstkonto von A im gemeinsamen Realm (Hinweis, siehe 5.1) bzw. die Person von A am eigenen Keycloak von B |
| Plattform | der Plattform-Schlüssel von A bei den Plattform-Endpunkten von B; Token von A bei der Flottenverwaltung |
| Webhooks, Föderations-Hub | als Hinweis: Webhooks beruhen auf den Ereignissen und der Schnittstelle des eigenen Mandanten (oben geprüft); der Hub ist ein Plattformdienst |

Sie läuft mit gemeinsamen und mit eigenen Bestandteilen. Das Ergebnis schreibt sie als JSON
(`--report`). Die Läufe für diesen Stand stehen in Abschnitt 6.4.

### 6.2 Chart-Tests

`infra/k8s/tests/test_tenant_networkpolicy.py` rendert die Releases zweier Mandanten im selben
Namespace mit den Werten, die die Flottenverwaltung erzeugt, und prüft:

- jede Regel bleibt im eigenen Release;
- zur Plattform geht es nur auf die genannten Ports;
- Internetzugang schließt die privaten Bereiche aus;
- ein eigenes Keycloak braucht keinen Weg zur Plattform;
- `kubeconform -strict` validiert die gerenderten Ressourcen.

### 6.3 Automatische Tests der Dienste

Die Tests der Dienste prüfen unter anderem:

- auth-service: die Sicht des Mandanten auf den gemeinsamen Realm;
- Gateway: Annahme nur von Token des eigenen Mandanten, Ablehnung gebrokerter Keycloak-Token;
- permission-service: Gäste außerhalb von „alle“, nur „Lesen“/„Bearbeiten“, nur an Akten und
  Vorgängen;
- fleet-management: Paket mit Netzregeln, Weiterleitung der Hinweise nur über die Plattform.

### 6.4 Ergebnisse dieses Standes (P105-S51, 4. Dezember 2026)

Drei Mandanten auf der Entwicklungsplattform, angelegt über die Flottenverwaltung. Postgres, NATS und
S3 werden geteilt; Keycloak teilen sich zwei Mandanten, der dritte hat ein eigenes.

| Lauf | Bestandteile | bestanden | nicht bestanden | Hinweise | Bericht |
|---|---|---|---|---|---|
| Kreis Nord ↔ Amt Süd | alle gemeinsam | 54 | 0 | 6 | [`isolation-shared-shared.json`](isolation-shared-shared.json) |
| Kreis Nord ↔ Zweckverband | Keycloak eigen beim Zweckverband | 56 | 0 | 4 | [`isolation-shared-dedicated.json`](isolation-shared-dedicated.json) |

- **Hinweise im gemeinsamen Realm:** Das Keycloak-Dienstkonto eines Mandanten sieht die Personen des
  anderen direkt in Keycloak. Das ist die bekannte Grenze aus Abschnitt 5.1. Über OG Doc, also über
  den auth-service, sieht es niemanden des anderen Mandanten (in beiden Läufen geprüft).
- **Weitere Hinweise:** Webhooks und Föderations-Hub, siehe 6.1.
- **Eigenes Keycloak:** Das Dienstkonto des einen Mandanten hat beim anderen keinen Zugang. Die
  Personen des einen können sich beim Keycloak des anderen nicht anmelden.
- **Bei der Entwicklung der Suite gefunden und behoben:** Das Zurücksetzen des Kennworts für eine im
  gemeinsamen Realm unbekannte Kennung beantwortete der auth-service mit einem Serverfehler statt mit
  „nicht gefunden“. Daten wurden dabei nicht preisgegeben.

## 7. Bezug zum IT-Grundschutz

Die Tabelle nennt Bausteine des IT-Grundschutz-Kompendiums, deren Anforderungen die beschriebenen
Maßnahmen aufgreifen. Sie ist eine Orientierung für die Sicherheitskonzeption des Betreibers und
**keine Aussage über die Erfüllung einzelner Anforderungen**. Die Modellierung und der Nachweis im
Einzelfall bleiben Aufgabe des Betreibers.

| Baustein | Bezug in OG Doc |
|---|---|
| APP.4.3 Relationale Datenbanken | eigene Datenbank und Rollen je Mandant, Verbindungsrecht nur zur eigenen Datenbank, Rolle je Dienst mit eigenem Schema (2.2) |
| APP.4.4 Kubernetes | ein Release je Mandant, NetworkPolicies mit Standardverweigerung, Zugänge zur Plattform nur auf benannten Ports, Secrets statt Klartext in Werten (2.1, 2.6) |
| SYS.1.6 Containerisierung | eigene Container je Mandant und Dienst, keine geteilten Anwendungsprozesse (2.1) |
| NET.1.1 Netzarchitektur und -design | Trennung der Mandantennetze, Übergänge nur zu den gemeinsamen Bestandteilen (2.6) |
| ORP.4 Identitäts- und Berechtigungsmanagement | Mandant als Merkmal der Person, nur durch Verwalter änderbar; Rechte je Mandant getrennt; Gäste mit begrenzten Rollen; Vier-Augen-Prinzip beim Löschen von Mandanten (1, 2.5, 3) |
| APP.3.1 Webanwendungen und Webservices | Prüfung jedes Tokens am Gateway auf den Mandanten; Ablehnung fremder Token (2.1) |
| OPS.1.1.5 Protokollierung | Protokoll der Freigaben, jeder Ansicht und jedes Herunterladens durch Gäste, Empfang und Ende beim Heimatmandanten (3) |
| OPS.2.2 Cloud-Nutzung | Wahl gemeinsamer oder eigener Bestandteile je Mandant; Grenzen gegenüber dem Plattformbetreiber offen benannt (1, 4, 5) |

## 8. Hinweise für den Betrieb

- Für höheren Schutzbedarf eigene Bestandteile wählen, mindestens Keycloak (5.1).
- In Kubernetes die NetworkPolicies eingeschaltet lassen und `sharedComponents` auf den Namespace der
  Plattform beschränken. Sie wirken nur mit einem Netz-Plug-in, das NetworkPolicies durchsetzt.
- Die Plattform-Schlüssel und die Zugangsdaten der Mandanten wie Geheimnisse aufbewahren. Das Paket
  eines Mandanten wird nur einmal ausgegeben.
- Die Isolationssuite nach Änderungen an der Plattform erneut laufen lassen.
- Zugriffe der Betreiber auf die gemeinsamen Bestandteile selbst protokollieren und regeln
  (Abschnitt 4).
