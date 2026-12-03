# Vorlage 01: Fachverfahren legt Akte an und legt ab

`fachverfahren_client.py` macht, was ein Fachverfahren typischerweise tut:

1. **Anmelden** mit Client-ID und Secret der Fachverfahren-Anbindung. Das Gateway tauscht sie unter
   `POST /api/auth-service/login` gegen ein Token (OAuth Client Credentials). Das Token gilt fünf Minuten;
   bei `401` meldet sich ein Fachverfahren neu an.
2. **Akte finden oder anlegen:** Die Akte heißt „<Aktenzeichen> <Titel>“. Gefunden wird sie über OData
   (`Akten?$filter=ElternId eq '…' and startswith(Name,'<Aktenzeichen> ')`), angelegt mit
   `POST /api/folder-service/folders` unter `OGDOC_PARENT_FOLDER`.
3. **Dokument ablegen:** `POST /api/document-service/documents` (Datei, Titel, Akte, optional Attribute).
4. **Neue Version:** `POST /api/document-service/documents/{id}/versions` mit der Version, auf der sie
   aufbaut (`expected_base_version_number`).
5. **Webhooks abonnieren** (optional): `POST /api/integration-service/webhooks/subscriptions`, begrenzt auf
   die Akte. Das Signatur-Secret steht nur in dieser Antwort.

```bash
pip install -r requirements.txt
export OGDOC_URL=https://dms.example OGDOC_CLIENT_ID=fv-bauamt OGDOC_CLIENT_SECRET=… OGDOC_PARENT_FOLDER=<Ordner-ID>
python fachverfahren_client.py --referenz BA-2026-0815 --titel "Bauantrag Musterweg 1" \
    --datei antrag.pdf --neue-version antrag-v2.pdf --webhook-url https://fachverfahren.example/webhooks
```

Die Ausgabe (JSON) nennt Akte, Dokument, Version und, beim Abonnieren, das Secret.

## Webhooks empfangen

`webhook_receiver.py` nimmt Webhooks entgegen und prüft die Signatur nach „Standard Webhooks“
(`webhook-id`, `webhook-timestamp`, `webhook-signature`, HMAC-SHA256 über `<id>.<timestamp>.<body>`). Bei
einem Secret-Wechsel kommen zwei Signaturen; eine passende genügt. Älter als fünf Minuten wird abgelehnt.

```bash
WEBHOOK_SECRET=whsec_… python webhook_receiver.py 8080
```

Hinweise für den Betrieb:

- `webhook-id` bleibt bei Wiederholungen gleich; darüber Doppelte erkennen.
- Der Inhalt nennt nur IDs (Objekt, Akte, Typ, Version); Details holt das Fachverfahren mit seinen eigenen
  Rechten über die API.
- Mit `2xx` antworten, sonst wiederholt OG Doc etwa 24 Stunden lang. Nach wiederholtem Scheitern
  pausiert das Abonnement; mit `410 Gone` beendet das Fachverfahren es selbst.
