# OData – Metadaten lesen mit Excel, Power BI und eigenen Werkzeugen

Für Betreiber und Hersteller von Fachverfahren, die Akten-, Dokument- und Vorgangsmetadaten aus OG Doc
auswerten. Hintergrund: [ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md),
Entscheidung 5. Stufe: **beta** (siehe [stability.md](stability.md)).

## Adresse und Anmeldung

```
https://<gateway>/api/integration-service/odata/
```

- **Fachverfahren-Anbindung (empfohlen):** Client-ID und Secret aus „Fachverfahren-Anbindungen“ als
  HTTP-Basic-Benutzername und -Kennwort. Das Gateway tauscht sie gegen ein Token; die Anbindung sieht
  nur, worauf ihre Rollen Leserechte geben.
- **Werkzeuge mit OAuth:** ein Token der Anbindung (Client Credentials) als `Authorization: Bearer …`.
- **Personen:** mit einem eigenen Token. Mit Benutzername und Kennwort per HTTP Basic nur, wenn der
  Betrieb das freigibt (`DMS_BASIC_AUTH_ALLOW_PERSONS=true` am Gateway).

Ohne Anmeldung antwortet das Gateway mit `401` und `WWW-Authenticate: Basic`, damit Excel und Power BI
nach den Zugangsdaten fragen.

## Was es gibt

| Entitätsmenge | Inhalt |
|---|---|
| `Akten` | Ordner: `Id`, `Name`, `ElternId`, `ObjekttypId`, `Kennzeichen`, `ErstelltVon`, `ErstelltAm`, `GeaendertAm`, `Link`; Navigation `Dokumente` |
| `Dokumente` | `Id`, `Titel`, `AkteId`, `ObjekttypId`, `Version`, `Klassifizierung`, `Kennzeichen`, `ErstelltVon`, `ErstelltAm`, `GeaendertAm`, `RegistriertAm`, `Link` |
| `Vorgaenge` | `Id`, `Name`, `Vorgangsnummer`, `Status`, `ObjekttypId`, `ErstelltVon`, `ErstelltAm`, `AbgeschlossenAm`, `ArchiviertAm`, `RegistriertAm`, `Link` |
| je Objekttyp | die Grundeigenschaften von Akte oder Dokument und die Attribute des Typs als typisierte Eigenschaften |

- **Namen:** Objekttypen und Attribute erscheinen mit ihrem Namen, Umlaute umschrieben (`Gebühr` →
  `Gebuehr`), andere Sonderzeichen als `_`. Gleichnamige Objekttypen bekommen ihre ID angehängt; ein
  Attribut mit dem Namen einer Grundeigenschaft heißt `Attr_<Name>`.
- **Typen:** Text und Verweis → `Edm.String`, Ganzzahl → `Edm.Int64`, Dezimalzahl → `Edm.Decimal`,
  Datum → `Edm.Date`, Ja/Nein → `Edm.Boolean`, Zeitpunkte → `Edm.DateTimeOffset` (UTC). Ein gespeicherter
  Wert, der nicht zum Typ passt, wird als `null` geliefert und gefiltert.
- **`Link`:** die Adresse des Objekts in der Benutzeroberfläche.
- **Inhalte** werden nicht ausgeliefert, nur Metadaten. Dateien holt ein Fachverfahren über die REST-API
  oder CMIS.
- `$metadata` beschreibt alles als CSDL-XML (OData 4.0).

## Abfrageoptionen

| Option | Unterstützt |
|---|---|
| `$filter` | `eq ne gt ge lt le`, `and or not`, `in (…)`, Klammern; `contains startswith endswith tolower toupper length`; `year month day date` |
| `$orderby` | bis zu 8 Eigenschaften, `asc`/`desc` |
| `$select` | Eigenschaftsliste |
| `$top`, `$skip` | ja |
| `$count=true`, `/<Menge>/$count` | ja, bis 100.000 passende Einträge |
| `$expand` | nur `Dokumente` an `Akten` (je Akte bis 1.000) |
| Schlüssel, Navigation | `Dokumente('<id>')`, `Akten('<id>')`, `Akten('<id>')/Dokumente` |
| Seiten | `@odata.nextLink`; Seitengröße über `Prefer: odata.maxpagesize=<n>` (Standard 500, höchstens 2.000) |

Nicht unterstützt: Schreiben, `$search`, `$apply`, verschachtelte `$expand`-Optionen, `$format` außer JSON.

Jede Zeile wird gegen die Leserechte des Aufrufers geprüft. Eine Seite kann deshalb kürzer sein als die
Seitengröße; maßgeblich ist allein, ob ein `@odata.nextLink` folgt. Ein nicht lesbares Objekt wird wie ein
nicht vorhandenes behandelt (`404`).

## Beispiele

```bash
# Alle Bauanträge mit Eingang ab November, nach Gebühr absteigend
curl -u "fv-bauamt:<secret>" -G "https://<gateway>/api/integration-service/odata/Bauantrag" \
  --data-urlencode "\$filter=Eingangsdatum ge 2026-11-01 and Eilig eq true" \
  --data-urlencode "\$orderby=Gebuehr desc" \
  --data-urlencode "\$select=Titel,Eingangsdatum,Gebuehr"

# Anzahl der Dokumente einer Akte
curl -u "fv-bauamt:<secret>" "https://<gateway>/api/integration-service/odata/Akten('<id>')/Dokumente/\$count"
```

```python
import requests

BASE = "https://<gateway>/api/integration-service/odata/"
session = requests.Session()
session.auth = ("fv-bauamt", "<secret>")
session.headers["Prefer"] = "odata.maxpagesize=1000"

url = BASE + "Dokumente?$select=Id,Titel,ErstelltAm&$filter=year(ErstelltAm) eq 2026"
rows = []
while url:
    page = session.get(url, timeout=60)
    page.raise_for_status()
    body = page.json()
    rows += body["value"]
    url = body.get("@odata.nextLink")
print(len(rows))
```

Lauffähige Fassungen dieser Beispiele (curl, CSV-Export) liegen in
[`connectors/templates/03-odata`](../../connectors/templates/03-odata/).

## Excel und Power BI

**Excel (Microsoft 365):** Daten → Daten abrufen → Aus anderen Quellen → Aus OData-Feed → die Adresse
oben eintragen → Anmeldung „Standard“ bzw. „Basic“ mit Client-ID als Benutzername und Secret als
Kennwort → im Navigator die Entitätsmenge wählen → Laden oder Daten transformieren.

**Power BI Desktop:** Daten abrufen → OData-Feed → Adresse → Anmeldung „Standard“ bzw. „Basic“ wie oben
→ Entitätsmengen wählen. Für die geplante Aktualisierung im Power-BI-Dienst muss das Gateway der
Installation vom Dienst bzw. vom lokalen Datengateway aus erreichbar sein.

Tipp: Eine Objekttyp-Menge (z. B. `Bauantrag`) liefert die Attribute als Spalten und ist für Auswertungen
meist die bessere Wahl als `Dokumente`.

Diese Schritte folgen den üblichen Dialogen der beiden Programme; in der Entwicklung von OG Doc wurden sie
nicht mit Excel oder Power BI selbst durchgespielt. Geprüft sind die Protokollseite (Anmeldung per Basic,
`$metadata` gegen die OASIS-CSDL-Schemas, Seiten, Filter).
