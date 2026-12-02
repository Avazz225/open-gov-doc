"""A real CMIS client against OG Doc's Browser Binding (P105-S32, ADR 0287).

Runs a Fachverfahren's typical steps with Apache Chemistry cmislib, the
standard Python CMIS client, not our own HTTP calls: repository info and
capabilities, navigation, create folder and document, check-out/check-in,
version history, query, type definitions, ACL, the change log, delete.

    scripts/cmis-client-check.sh [URL] [USER] [PASSWORD]

Prints one line per step and exits 1 on the first failure. Test data it
creates is deleted at the end."""

from __future__ import annotations

import io
import sys
import time
import uuid

from cmislib.browser.binding import BrowserBinding
from cmislib.model import CmisClient

URL, USER, PASSWORD = sys.argv[1:4]
steps = 0


def step(label: str, condition: bool, detail: object = "") -> None:
    global steps
    steps += 1
    print(f"{'ok  ' if condition else 'FEHL'} {label}{f': {detail}' if detail != '' else ''}")
    if not condition:
        sys.exit(1)


client = CmisClient(URL, USER, PASSWORD, binding=BrowserBinding())
repo = client.getDefaultRepository()
info = repo.getRepositoryInfo()
step("Repository", info["repositoryId"] == "default", info["productName"])
caps = repo.getCapabilities()
step(
    "Fähigkeiten",
    caps.get("Query") == "bothcombined" and caps.get("Changes") == "objectidsonly",
    caps,
)

root = repo.getRootFolder()
step("Wurzel", root.getObjectId() == "root")
marker = f"cmislib-{uuid.uuid4().hex[:6]}"
folder = root.createFolder(marker)
step("Ordner angelegt", folder.getName() == marker, folder.getObjectId())
doc = folder.createDocument(
    f"{marker}.txt", contentFile=io.BytesIO(b"erste Fassung"), contentType="text/plain"
)
step("Dokument angelegt", doc.getName() == f"{marker}.txt", doc.getObjectId())
children = [c.getName() for c in folder.getChildren()]
step("Kinder", children == [f"{marker}.txt"], children)
parents = [p.getObjectId() for p in doc.getObjectParents()]
step("Eltern", parents == [folder.getObjectId()], parents)

pwc = doc.checkout()
step("Ausgecheckt", doc.reload() or doc.isCheckedOut())
pwc.checkin(
    checkinComment="zweite Fassung",
    contentFile=io.BytesIO(b"zweite Fassung"),
    contentType="text/plain",
)
doc.reload()
versions = [v.getProperties()["cmis:versionLabel"] for v in doc.getAllVersions()]
step("Versionen", versions == ["2", "1"], versions)
step("Inhalt", doc.getContentStream().read() == b"zweite Fassung")

for _ in range(40):
    results = list(
        repo.query(f"SELECT cmis:name FROM cmis:document WHERE cmis:name LIKE '{marker}%'")
    )
    if results:
        break
    time.sleep(0.5)
step("Abfrage", [r.getProperties()["cmis:name"] for r in results] == [f"{marker}.txt"])

doc_type = repo.getTypeDefinition("cmis:document")
step("Typdefinition", "cmis:name" in doc_type.getProperties(), doc_type.getTypeId())
step("Typ-Kinder", len(list(repo.getTypeChildren())) == 2)

acl = folder.getACL()
step(
    "ACL",
    any(principal == "anyone" for principal in acl.getEntries()),
    sorted(acl.getEntries())[:3],
)

token = info.get("latestChangeLogToken")
changes = list(repo.getContentChanges(changeLogToken=str(int(token) - 50), maxItems=50))
step("Änderungsprotokoll", len(changes) > 0, len(changes))

folder.deleteTree()
step("Gelöscht", True)
print(f"{steps} Schritte bestanden")
