# Vorlage 03: OData

OG Doc stellt Akten, Dokumente, Vorgänge und je Objekttyp eine Tabelle mit den Attributen als OData 4.0
bereit: `<Gateway>/api/integration-service/odata/`. Gelesen wird mit den Rechten der Anmeldung; geschrieben
wird nicht.

- **`odata.sh`:** Abfragen mit curl. Angemeldet wird mit HTTP Basic (Client-ID und Secret).
- **`odata_export.py`:** exportiert eine Entitätsmenge als CSV und folgt dabei `@odata.nextLink` bis zum
  Ende. Wichtig: Den nächsten Link unverändert abrufen. Er trägt die Abfrage und das `$skiptoken`, und
  zusätzliche Parameter würden es überschreiben.

```bash
export OGDOC_URL=https://dms.example OGDOC_CLIENT_ID=fv-bauamt OGDOC_CLIENT_SECRET=…
./odata.sh
python odata_export.py Bauantrag "Eingangsdatum ge 2026-01-01" > bauantraege.csv
```

## Excel und Power BI

Die Schritte stehen in [docs/api/odata.md](../../../docs/api/odata.md). Kurz: „Aus OData-Feed“, die
Adresse oben, Anmeldung „Standard“/„Basic“ mit Client-ID und Secret, im Navigator die Tabelle wählen. Für
Auswertungen eignet sich eine Objekttyp-Tabelle (z. B. `Bauantrag`) meist besser als `Dokumente`, weil sie
die Attribute als Spalten hat.
