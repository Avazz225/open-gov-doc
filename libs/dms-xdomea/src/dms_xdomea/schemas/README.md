# Vendored xdomea schemas

Unmodified copies of the official files, one directory per version:

| Version | Source |
|---|---|
| 4.0.0 | `https://schema.kdo.de/schema/urn/xoev-de/xdomea/schema/4.0.0/` (details in `4.0.0/README.md`) |
| 3.1.0 | KoSIT XRepository, `urn:xoev-de:xdomea:kosit:standard:xdomea_3.1.0`, `xdomea_3-1-0_XML-Schemata.zip` |
| 3.0.0 | KoSIT XRepository, `urn:xoev-de:xdomea:kosit:standard:xdomea_3.0.0`, `xdomea_3-0-0_XML-Schemata.zip` |

From the 3.x ZIPs only the Abgabe and Aussonderung families and their dependencies are kept
(`Baukasten`, `Datentypen`, `Nachrichten-`/`Typen-AbgabeDurchfuehren`, `Nachrichten-`/
`Typen-AussonderungDurchfuehren`), plus `xoev-code.xsd`, the one external import (identical to 4.0.0's
copy). `schema.py` resolves the external imports to these files.
