# CMIS-Konformität von OG Doc

> **Stand P105-S32**
> ([ADR 0287](adr/0287-integration-surface-for-fachverfahren-scoping.md)). Umgesetzt im Dienst
> `cmis-connector`, beschrieben in [`docs/services/cmis-connector.md`](services/cmis-connector.md).

**Selbsterklärung von OG Doc.** CMIS 1.1 (OASIS) kennt kein Zertifizierungsverfahren; OG Doc beansprucht
keine Zertifizierung. Geprüft wird gegen echte Clients (Apache Chemistry cmislib) und den OpenCMIS-TCK.

## Bindung und Zugang

| Punkt | Stand |
|---|---|
| Bindung | **Browser Binding** (JSON, CMIS 1.1 Kapitel 5). AtomPub und Web Services werden nicht angeboten. |
| Adresse | `http(s)://<Installation>/browser` (Dienst `cmis-connector`); ein Repository `default` |
| Anmeldung | HTTP Basic: Personen mit Benutzername und Kennwort, Fachverfahren mit Client-ID und Secret ihrer Fachverfahren-Anbindung. Geprüft werden immer die Rechte des angemeldeten Kontos (seine Konto-ID). |
| Eigenschaften | ausführlich (`properties`, mit Typ) und kompakt (`succinctProperties`). Ohne `succinct=true` kommen beide, mit `succinct=true` nur die kompakte Form. |
| Fehler | CMIS-Ausnahmen mit HTTP-Status: `invalidArgument` 400, `permissionDenied` 403, `objectNotFound` 404, `notSupported` 405, `constraint`/`updateConflict`/`versioning` 409 |

## Dienste

| CMIS-Dienst | Unterstützt | Anmerkung |
|---|---|---|
| getRepositories, getRepositoryInfo | ja | Fähigkeiten, ACL-Fähigkeiten, `latestChangeLogToken`, `changesOnType` |
| getTypeChildren, getTypeDescendants, getTypeDefinition | ja | jeder OG-Doc-Objekttyp als `ogdoc:<id>` unter `cmis:document`/`cmis:folder` |
| createType, updateType, deleteType | nein | Objekttypen werden in der Administration gepflegt |
| getChildren, getDescendants, getFolderTree, getFolderParent, getObjectParents | ja | Paging mit `maxItems`/`skipCount`; Bäume höchstens 10 Ebenen bzw. 5000 Objekte |
| getCheckedOutDocs | ja | die eigenen ausgecheckten Dokumente |
| createDocument, createFolder | ja | mit `cmis:objectTypeId` und `ogdoc:*`-Eigenschaften |
| createDocumentFromSource, createRelationship, createPolicy, createItem | nein | |
| getObject, getObjectByPath, getProperties, getAllowableActions | ja | `includeAllowableActions`, `includeACL` |
| getContentStream, getRenditions | ja | Inhalt jeder Version; PDF und Vorschaubild aus der Umwandlung |
| updateProperties, bulkUpdateProperties | ja | `cmis:name` und die Attribute; der Typ ist nach dem Anlegen fest |
| moveObject, deleteObject, deleteTree, setContentStream | ja | |
| appendContentStream, deleteContentStream | nein | ein Dokument hat immer Inhalt |
| addObjectToFolder, removeObjectFromFolder | nein | jedes Objekt liegt in genau einem Ordner |
| checkOut, cancelCheckOut, checkIn | ja | die Arbeitskopie ist das gesperrte Original (gleiche ID); Einchecken auch ohne neuen Inhalt und mit Eigenschaften |
| getObjectOfLatestVersion, getPropertiesOfLatestVersion, getAllVersions | ja | ältere Versionen als `<id>;<n>`, unveränderlich |
| query | ja, Teilmenge | siehe „Abfragen“ |
| getContentChanges | ja | siehe „Änderungsprotokoll“ |
| getACL | ja (lesend) | für Konten, die das Objekt ändern dürfen |
| applyACL | nein | Rechte werden in OG Doc vergeben |
| applyPolicy, removePolicy, getAppliedPolicies, getObjectRelationships | nein | |

## Abfragen (CMIS QL)

- `SELECT * | Eigenschaften FROM Typ [WHERE …] [ORDER BY … ASC|DESC]`
- **Bedingungen:**
  - `=`, `<>`, `<`, `<=`, `>`, `>=`, `[NOT] LIKE` (`%`, `_`), `[NOT] IN (…)`, `IS [NOT] NULL`;
  - `IN_FOLDER('id')`, `IN_TREE('id')`, `CONTAINS('…')`;
  - `AND`, `OR`, `NOT`, Klammern.
  - **Werte:** Texte, Zahlen, `TRUE`/`FALSE`, `TIMESTAMP '…'`.
- **CONTAINS:**
  - höchstens einmal und nur mit `AND` verknüpft;
  - wird an die Volltextsuche von OG Doc gegeben und versteht deren Syntax (Wörter, „Phrasen“, `-` für
    „nicht“, `OR`, `*` als Präfix);
  - Fähigkeit `bothcombined`.
- **Nicht unterstützt** (`notSupported`): `JOIN`, `SCORE()`, `ANY` (mehrwertige Eigenschaften), Aliasse,
  Suche über alle Versionen.
- **Grenzen:**
  - Dokumente kommen aus der rechtegefilterten Volltextsuche (höchstens etwa 300 Treffer je Abfrage),
    Ordner aus dem Ordnerbaum (höchstens 2000);
  - neu abgelegte Dokumente erscheinen nach der Indizierung, meist binnen Sekunden;
  - `cmis:path` ist nicht abfragbar, stattdessen `IN_TREE`.

## Änderungsprotokoll

- **Quelle:** der Audit-Trail von OG Doc. Das Änderungs-Token ist die Nummer des Audit-Ereignisses.
- **Fähigkeit:** `objectidsonly`. Jeder Eintrag nennt Objekt-ID, Basistyp, Art (`created`, `updated`,
  `deleted`, `security`) und Zeitpunkt.
- **Rechte:**
  - angelegte, geänderte und Rechte-Einträge nur für Objekte, die das anfragende Konto lesen darf;
  - gelöschte nur mit ID und Typ.
- **Unvollständig** (`changesIncomplete`): Ereignisse aus archivierten Audit-Monaten stehen nicht im
  Protokoll.

## ACL

- **Fähigkeit:** `discover`, lesend.
- **Inhalt:** wer welche Rechte am Objekt hat. Das sind Rollenzuweisungen am Objekt und, solange es erbt,
  an seinen Ordnern, nur Ordner- und Dokumentrechte.
- **Rechtenamen:** `cmis:read`, `cmis:write`, `cmis:all`; mit `onlyBasicPermissions=false` zusätzlich
  die OG-Doc-Rechte als `ogdoc:folder.read` usw.
- **Principals:** Konten mit ihrer ID, Gruppen als `group:<id>`, die Gruppe „everyone“ als `anyone`.
  Fachverfahren-Anbindungen gehören nicht zu `anyone`.
- **Sichtbarkeit:** nur für Konten, die das Objekt ändern dürfen.

## Prüfungen

- **Automatische Tests:** `services/cmis-connector/tests` gegen die laufenden Dienste: Navigation,
  Versionen, Typen, Eigenschaften, Abfragen, ACL, Änderungsprotokoll, Fehlerfälle.
- **cmislib** (`scripts/cmis-client-check.sh`): 16 Schritte eines Fachverfahrens mit dem
  Standard-Python-Client:
  - Repository, Fähigkeiten, Wurzel;
  - Ordner und Dokument anlegen, Kinder, Eltern;
  - aus- und einchecken, Versionen, Inhalt;
  - Abfrage, Typdefinition und Typ-Kinder, ACL, Änderungsprotokoll, Löschen.
- **OpenCMIS-TCK** (`scripts/cmis-tck.sh`, in einem Wegwerf-Container): Ergebnis siehe unten.

## Ergebnis OpenCMIS-TCK

Lauf mit dem OpenCMIS-TCK 1.1.0 (Browser Binding, `succinct=true`) gegen den Entwicklungs-Stack, Konto
`demo.sachbearbeitung`. Die Gruppen Types, CRUD, Versioning, Filing, Control und Query liefen
vollständig; die Gruppe Basics separat (siehe „Wurzelordner“).

| Ergebnis | Tests |
|---|---|
| **bestanden** | Security, Repository Info, Typen (nur Hinweise zu fehlenden Basistypen), Ordner anlegen/löschen, Dokument anlegen/löschen, großes Dokument, ungültiger Typ, Leerzeichen im Namen, Eigenschaftsfilter, Ändern, Massenänderung, Kopieren, Verschieben, Baum löschen, asynchrones Anlegen, ACL, Abfrage je Objekt, `LIKE`, `IN_FOLDER`/`IN_TREE`, Paging, ungültige Abfragen, Änderungsprotokoll |
| **übersprungen** (nicht angeboten) | Typen anlegen, Sekundärtypen, Beziehungen, Policies, Items, Dokumente ohne Inhalt, Multi-/Unfiling, Änderungs-Token, Latest-State-ID |
| **Hinweise** | Teilbereiche des Inhalts (Range) werden ignoriert, `appendContentStream` fehlt, Pfadsegmente werden auch ungefragt geliefert, HTTP statt HTTPS im Entwicklungs-Stack |
| **bekannte Abweichungen** | siehe unten |

### Bekannte Abweichungen

- **Arbeitskopie (PWC):** Die Arbeitskopie ist das gesperrte Original mit derselben ID, keine eigene
  Kopie. Der TCK erwartet ein eigenes Objekt (`cmis:isLatestVersion` falsch, eigene ID), daher
  schlagen „Checked out“, „Versioning State Create“ (`versioningState=checkedout`/`minor`) und die
  Versionsreihenfolge in „Versioning Smoke“/„Versioning Delete“ fehl. Ältere Versionen haben die ID
  `<id>;<n>`, die aktuelle die Dokument-ID.
- **Einzelne Versionen löschen** geht nicht (Versionen sind unveränderlich), daher bricht
  „Versioning Delete“ ab.
- **ID der Arbeitskopie** (`cmis:versionSeriesCheckedOutId`) sieht nur das Konto, das ausgecheckt hat;
  „Query Smoke“ warnt bei Dokumenten, die andere ausgecheckt haben.
- **Nebenversionen:** Jede Version in OG Doc ist eine Hauptversion; `versioningState=minor` wird wie
  `major` behandelt.
- **Name Charset:** Der Test legt Dokumente ohne Inhalt an. OG Doc verlangt Inhalt
  (`contentStreamAllowed=required`), daher die Fehlermeldung „content (Datei) ist erforderlich“.
- **Aliasse in Abfragen** (`SELECT cmis:name AS n`) werden nicht unterstützt (`notSupported`), daher
  schlägt „Query Root Folder“ fehl.
- **Wurzelordner:** In OG Doc müssen Namen unter einem Ordner nicht eindeutig sein. Liegen zwei
  gleichnamige Objekte im selben Ordner, ist ein Pfad mehrdeutig. „Root Folder“ meldet das für
  gleichnamige Testreste in der Wurzel des Entwicklungs-Stacks. Die Objekt-ID ist immer eindeutig;
  Fachverfahren sollten über IDs arbeiten.
- **Abfragen über alle Ordner** (`SELECT … FROM cmis:folder` ohne `IN_FOLDER`/`IN_TREE`) gehen den
  Ordnerbaum ab und dauern bei vielen Ordnern einige Sekunden.

### Im TCK gefunden und behoben

- Eigenschaftsdefinitionen nach CMIS 1.1 (`cmis:objectTypeId` Pflicht, `cmis:description`,
  `cmis:secondaryObjectTypeIds`), unbekannte Typen als `objectNotFound`;
- ACL nur mit `cmis:*`-Rechten, solange `onlyBasicPermissions` nicht `false` ist;
- erlaubte Aktionen an jedem Objekt der Antwort, wenn angefragt; Eigenschaftsfilter;
- Inhalt mit dem gespeicherten Medientyp (ohne angehängten Zeichensatz);
- gelöschte Dokumente als `objectNotFound`; neu angelegte Objekte sofort lesbar;
- Liste der ausgecheckten Dokumente in der Form einer Objektliste, auch je Ordner;
- Änderungsprotokoll: Token inklusiv, ohne Token die jüngsten 10.000 Ereignisse;
- Abfragen auf `cmis:objectId` direkt statt über alle Kandidaten (vorher 7 s je Abfrage).
