# OG Doc API – Vertrag und Stabilitätsregel

Für Hersteller und Betreiber von Fachverfahren, die OG Doc anbinden. Hintergrund:
[ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md).

## Wo der Vertrag steht

| Was | Wo |
|---|---|
| Maschinenlesbar (OpenAPI 3.1) | `GET /api/openapi.json` am Gateway jeder Installation, ohne Anmeldung |
| Lesbare Referenz | `GET /api/docs` am Gateway |
| Im Quelltext | [`og-doc-api.json`](og-doc-api.json); je Release eingefroren unter `releases/og-doc-api-<version>.json` |

Der Vertrag enthält nur Operationen, die ein Dienst ausdrücklich freigibt. Alles andere, was das Gateway
erreichbar macht, ist **intern**: Es kann sich ohne Ankündigung ändern und ist nicht für Fachverfahren
gedacht.

## Zwei Stufen

| Stufe | Kennzeichen | Zusage |
|---|---|---|
| **public** | `x-stability: public` | Innerhalb einer Hauptversion von OG Doc (1.x) keine inkompatible Änderung. Entfernen nur nach Abkündigung (unten). |
| **beta** | `x-stability: beta` | Nutzbar, kann sich aber ändern. Änderungen stehen im Änderungsprotokoll (`CHANGELOG.md`). |

Die Stufe steht an jeder Operation im Vertrag und in der Referenz.

## Was als inkompatibel gilt

Bei einer **public**-Operation ist innerhalb der Hauptversion ausgeschlossen:
- die Operation oder einen Parameter entfernen;
- einen Parameter oder ein Anfragefeld neu verpflichtend machen;
- den Typ eines Parameters oder Anfragefelds einschränken;
- ein Antwortfeld entfernen, es nur noch manchmal liefern oder seinen Typ erweitern;
- eine erfolgreiche Antwort (2xx) entfernen;
- die Stufe von public herabsetzen.

Erlaubt sind dagegen:
- neue Operationen;
- neue optionale Parameter und Felder;
- neue Antwortfelder;
- neue Werte in Aufzählungen;
- neue Fehlercodes für neue Fälle.

**Fachverfahren müssen unbekannte Felder und Aufzählungswerte tolerieren.**

`scripts/api-contract.py check` prüft das bei jeder Regression gegen den Vertrag des letzten Releases. Ein
Verstoß lässt die Regression fehlschlagen.

## Abkündigung

Eine public-Operation, die entfallen soll, wird zuerst abgekündigt:
1. Im Vertrag steht `deprecated: true` mit `x-deprecated-since` (Datum) und `x-sunset` (frühestes
   Entfallen). Zwischen Abkündigung und Entfallen liegen **mindestens zwei Minor-Releases**.
2. Jede Antwort der Operation trägt die Kopfzeilen:
   - `Deprecation` (RFC 9745);
   - `Sunset` (RFC 8594);
   - `Link: </api/docs#…>; rel="deprecation"`.
3. Das Änderungsprotokoll nennt die Abkündigung, den Ersatz und das Datum.
4. Entfernt wird erst mit dem nächsten Hauptrelease nach dem Sunset-Datum.

## Anmeldung

- **Fachverfahren:** als eigene Anbindung mit OAuth 2.0 Client Credentials. Die Anbindung legt der Betreiber
  in der Administration unter „Fachverfahren-Anbindungen“ an. Das Token kommt vom Token-Endpunkt, der beim
  Anlegen angezeigt wird, und geht als `Authorization: Bearer …` mit.
- **Rechte:** Eine Anbindung hat nur die Rollen, die ihr zugewiesen sind. Die Gruppe „everyone“ gilt für sie
  nicht.
- **Ohne OAuth:** Werkzeuge, die nur HTTP Basic können (CMIS, WebDAV), melden sich mit Client-ID und Secret
  an.
- **Rate-Limit:** Jede Anbindung hat ihr eigenes Limit in Anfragen pro Minute. Wird es überschritten, folgt
  `429`.

## Fehler

Fehler kommen als JSON `{"detail": …}` mit einem passenden Statuscode:

| Code | Bedeutung |
|---|---|
| `400`/`422` | ungültige Eingabe |
| `401` | keine oder ungültige Anmeldung |
| `403` | kein Recht |
| `404` | unbekannt |
| `409` | Konflikt, etwa eine Sperre oder eine veraltete Version |
| `429` | Rate-Limit |
| `503` | Wartung oder Überlast |

Der Text von `detail` ist für Menschen gedacht und kann sich ändern; Programme werten den Statuscode aus.

## Direktlinks

Ein Fachverfahren kann ein Dokument oder einen Ordner in der Arbeitsoberfläche öffnen. Die URL-Form steht
in [ADR 0109](../adr/0109-direct-link-url-scheme.md) und ist Teil dieser Zusage.

## Für Entwickler von OG Doc

- **Freigeben:** eine Operation mit `openapi_extra=PUBLIC` oder `BETA` aus `dms_common.api_contract`
  markieren.
- **Abkündigen:** `deprecated=True, openapi_extra=deprecated("JJJJ-MM-TT", "JJJJ-MM-TT")`.
- **Danach:** `uv run python scripts/api-contract.py build` und die geänderte `og-doc-api.json`
  einchecken.
- **Release:** `scripts/versions.py release` friert den Vertrag ein.
