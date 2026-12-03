"""Template: a Fachverfahren using CMIS (P105-S38).

With Apache Chemistry cmislib, the standard Python CMIS client, against OG
Doc's CMIS Browser Binding: open an Akte by its id, list it, find documents
with CMIS QL, put a document in and check in a new version.

Sign-in with HTTP Basic: the Fachverfahren-Anbindung's client id and secret.

    python cmis_client.py URL CLIENT_ID CLIENT_SECRET AKTE_ID [SUCHBEGRIFF]

URL is the Browser Binding, e.g. http://localhost:8030/browser. The client
needs read and write in the Akte. Prints one line per step."""

from __future__ import annotations

import io
import sys
import time

from cmislib.browser.binding import BrowserBinding
from cmislib.model import CmisClient


def main(argv: list[str]) -> int:
    url, user, password, folder_id = argv[:4]
    term = argv[4] if len(argv) > 4 else None
    repo = CmisClient(url, user, password, binding=BrowserBinding()).getDefaultRepository()
    print("Repository:", repo.getRepositoryInfo()["productName"])

    akte = repo.getObject(folder_id)
    print("Akte:", akte.getName())
    for child in akte.getChildren():
        print("  -", child.getProperties()["cmis:baseTypeId"], child.getName())

    name = f"Vermerk-{int(time.time())}.txt"
    document = akte.createDocument(
        name, contentFile=io.BytesIO(b"Vermerk, erste Fassung\n"), contentType="text/plain"
    )
    print("Dokument angelegt:", document.getObjectId())

    # A new version: check out, check in with the new content.
    pwc = document.checkout()
    document = pwc.checkin(
        checkinComment="aus dem Fachverfahren",
        contentFile=io.BytesIO(b"Vermerk, zweite Fassung\n"),
        contentType="text/plain",
    )
    versions = [v.getProperties()["cmis:versionLabel"] for v in document.getAllVersions()]
    print("Versionen:", ", ".join(versions))

    # CMIS QL: OG Doc supports the subset in docs/cmis-conformity.md.
    where = f"CONTAINS('{term}')" if term else f"cmis:name = '{name}'"
    query = f"SELECT cmis:objectId, cmis:name FROM cmis:document WHERE {where}"
    hits = [h.getProperties()["cmis:name"] for h in repo.query(query)]
    print(f"Suche ({where}):", len(hits), "Treffer", hits[:5])
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 5:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1:]))
