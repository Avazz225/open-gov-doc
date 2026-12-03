# Vorlagen für die Anbindung von Fachverfahren

Lauffähige, getestete Beispiele für Hersteller und Betreiber von Fachverfahren, die OG Doc anbinden.
Hintergrund: [ADR 0287](../../docs/adr/0287-integration-surface-for-fachverfahren-scoping.md).

Die Vorlagen nutzen keinen Code von OG Doc, nur die Python-Standardbibliothek und je nach Vorlage
`httpx` oder `cmislib`. Sie dürfen kopiert und angepasst werden.

| Vorlage | Was sie zeigt | Schnittstelle |
|---|---|---|
| [01-fachverfahren-client](01-fachverfahren-client/) | Anmelden, Akte über das eigene Aktenzeichen finden oder anlegen, Dokument ablegen und versionieren, Webhooks abonnieren und deren Signatur prüfen | REST, OData, Webhooks |
| [02-cmis-client](02-cmis-client/) | Akte öffnen und auflisten, Dokument anlegen, neue Version einchecken, mit CMIS QL suchen | CMIS Browser Binding |
| [03-odata](03-odata/) | Abfragen mit curl, Export einer Entitätsmenge als CSV, Hinweise für Excel und Power BI | OData 4.0 |
| [04-fvdaten-sender](04-fvdaten-sender/) | xdomea-FVDaten senden (Akte anlegen, Dokument ablegen) und die Importbestätigung auswerten | xdomea 4.0.0 FVDaten, Austauschordner oder HTTP |

## Voraussetzungen

1. **Fachverfahren-Anbindung:** in der admin-ui unter „Fachverfahren-Anbindungen“ anlegen. Client-ID und
   Secret erscheinen nur einmal.
2. **Rechte:** unter „Nutzende & Rollen“ der Anbindung eine Rolle auf den Ordner geben, in dem das
   Fachverfahren arbeitet (z. B. `folder.read`, `folder.write`, `document.read`, `document.write`).
   Die Gruppe „everyone“ gilt für Anbindungen nicht.
3. **Adressen:** das Gateway (z. B. `https://dms.example/`), für CMIS die Browser Binding
   (`…/browser`).
4. **Für FVDaten über einen Austauschordner:** unter „xdomea FVDaten“ einen Ordner für die Anbindung
   einrichten.

Gemeinsame Umgebungsvariablen: `OGDOC_URL` (Gateway), `OGDOC_CLIENT_ID`, `OGDOC_CLIENT_SECRET`.

## Ausprobieren mit dem simulierten Fachverfahren

Das Compose-Profil `fachverfahren-sim` startet ein simuliertes Fachverfahren
(`infra/fachverfahren-sim/`):

- es empfängt Webhooks (`http://fachverfahren-sim:8080/webhooks`) und Übergaben aus „An Fachverfahren
  übergeben“ (`…/uebergabe`), prüft ihre Signatur und bestätigt Übergaben;
- es enthält diese Vorlagen und teilt sich den FVDaten-Austauschordner mit OG Doc.

```bash
docker compose -f infra/docker-compose.yml --profile fachverfahren-sim up -d fachverfahren-sim
.venv/bin/python scripts/connector-templates-check.py   # alle Vorlagen gegen die laufende Installation
.venv/bin/python -m pytest connectors/templates/tests   # ohne Installation
.venv/bin/python scripts/fachverfahren-rehearsal.py   # ein ganzer Bauantrag über alle Kanäle
```

Der Simulator zeigt unter `http://localhost:8037/eingang`, was angekommen ist. Er ist eine Testhilfe und
nie Teil einer Installation.

## Weiterführend

- Einrichtung und Betrieb einer Anbindung: [docs/operations/fachverfahren.md](../../docs/operations/fachverfahren.md)
- REST-API: `GET /api/docs` am Gateway; Stabilitätsregel: [docs/api/stability.md](../../docs/api/stability.md)
- OData: [docs/api/odata.md](../../docs/api/odata.md)
- CMIS: [docs/cmis-conformity.md](../../docs/cmis-conformity.md)
- xdomea: [docs/xdomea-conformity.md](../../docs/xdomea-conformity.md)
