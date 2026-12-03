# Vorlage 02: CMIS-Client

`cmis_client.py` nutzt Apache Chemistry cmislib, den verbreiteten Python-CMIS-Client, gegen die CMIS
Browser Binding von OG Doc:

- Akte über ihre ID öffnen und ihren Inhalt auflisten;
- ein Dokument anlegen, auschecken und mit neuem Inhalt als neue Version einchecken;
- die Versionen anzeigen (OG Doc nummeriert sie 1, 2, …);
- mit CMIS QL suchen, nach Name oder mit `CONTAINS('…')` im Volltext.

```bash
pip install -r requirements.txt
python cmis_client.py https://dms.example/cmis/browser fv-bauamt <Secret> <Akten-ID> [Suchbegriff]
```

Angemeldet wird mit HTTP Basic: Client-ID und Secret der Fachverfahren-Anbindung. Welche Teile von CMIS
1.1 OG Doc unterstützt, steht in [docs/cmis-conformity.md](../../../docs/cmis-conformity.md). Unter
anderem gibt es keine Nebenversionen, und die Arbeitskopie ist das Original.
