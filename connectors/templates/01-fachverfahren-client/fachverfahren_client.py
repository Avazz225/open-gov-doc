"""Template: a Fachverfahren that files its records in OG Doc (P105-S38).

What a typical Fachverfahren does, with OG Doc's REST API through the gateway:

1. sign in as its Fachverfahren-Anbindung (client id and secret, OAuth client
   credentials; the gateway's `/api/auth-service/login` exchanges them);
2. find its Akte by its own reference (the Akte is named "<reference> <title>")
   through OData, or create it below a parent folder;
3. file a document with metadata into the Akte;
4. add a new version of that document;
5. optionally subscribe to webhooks for the Akte (see `webhook_receiver.py`).

Configuration by environment: OGDOC_URL (the gateway, e.g.
http://localhost:8009), OGDOC_CLIENT_ID, OGDOC_CLIENT_SECRET, OGDOC_PARENT_FOLDER
(the folder the Akten go into; the client needs read and write there).

    python fachverfahren_client.py --referenz BA-2026-0815 --titel "Bauantrag Musterweg 1" \\
        --datei antrag.pdf [--neue-version antrag-v2.pdf] [--webhook-url https://…]

Prints the result as JSON. Uses only httpx."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
from pathlib import Path
from urllib.parse import quote

import httpx


class OgDoc:
    """A thin client: one token, the calls a Fachverfahren needs."""

    def __init__(self, base_url: str, client_id: str, client_secret: str) -> None:
        self.base = base_url.rstrip("/")
        self.http = httpx.Client(timeout=60.0)
        response = self.http.post(
            f"{self.base}/api/auth-service/login",
            json={"username": client_id, "password": client_secret},
        )
        response.raise_for_status()
        # Tokens of a Fachverfahren-Anbindung live five minutes; a long-running
        # Fachverfahren signs in again when it gets a 401.
        self.http.headers["Authorization"] = f"Bearer {response.json()['access_token']}"

    def api(self, service: str, path: str) -> str:
        return f"{self.base}/api/{service}/{path}"

    def find_akte(self, parent_id: str, reference: str) -> dict | None:
        """The Akte whose name starts with the reference, below the parent."""
        literal = reference.replace("'", "''")
        parent = parent_id.replace("'", "''")
        query = f"ElternId eq '{parent}' and startswith(Name,'{literal} ')"
        response = self.http.get(
            self.api("integration-service", "odata/Akten"),
            params={"$filter": query, "$select": "Id,Name", "$top": "1"},
        )
        response.raise_for_status()
        found = response.json()["value"]
        return found[0] if found else None

    def create_akte(self, parent_id: str, reference: str, title: str) -> dict:
        response = self.http.post(
            self.api("folder-service", "folders"),
            json={"name": f"{reference} {title}", "parent_id": parent_id},
        )
        response.raise_for_status()
        return response.json()

    def file_document(self, folder_id: str, path: Path, title: str, attributes: dict) -> dict:
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        data = {"title": title, "folder_id": folder_id}
        if attributes:
            data["attributes"] = json.dumps(attributes)
        with path.open("rb") as handle:
            response = self.http.post(
                self.api("document-service", "documents"),
                data=data,
                files={"file": (path.name, handle, content_type)},
            )
        response.raise_for_status()
        return response.json()

    def new_version(self, document_id: str, path: Path, comment: str) -> dict:
        current = self.http.get(self.api("document-service", f"documents/{quote(document_id)}"))
        current.raise_for_status()
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        with path.open("rb") as handle:
            response = self.http.post(
                self.api("document-service", f"documents/{quote(document_id)}/versions"),
                data={
                    # Optimistic locking: the version this one builds on.
                    "expected_base_version_number": str(current.json()["current_version_number"]),
                    "comment": comment,
                },
                files={"file": (path.name, handle, content_type)},
            )
        response.raise_for_status()
        return response.json()["version"]

    def subscribe(self, url: str, folder_id: str, description: str) -> dict:
        """Webhooks for changes in the Akte. The answer's `secret` is shown
        only now: keep it for checking signatures."""
        response = self.http.post(
            self.api("integration-service", "webhooks/subscriptions"),
            json={
                "url": url,
                "description": description,
                "event_types": ["document.created", "document.version_created", "document.updated"],
                "scope_folder_id": folder_id,
            },
        )
        response.raise_for_status()
        return response.json()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--referenz", required=True, help="Aktenzeichen im Fachverfahren")
    parser.add_argument("--titel", required=True)
    parser.add_argument("--datei", required=True, type=Path)
    parser.add_argument("--dokumenttitel")
    parser.add_argument("--neue-version", type=Path)
    parser.add_argument("--webhook-url")
    args = parser.parse_args(argv)

    env = os.environ
    client = OgDoc(env["OGDOC_URL"], env["OGDOC_CLIENT_ID"], env["OGDOC_CLIENT_SECRET"])
    parent = env["OGDOC_PARENT_FOLDER"]

    akte = client.find_akte(parent, args.referenz)
    created = akte is None
    if akte is None:
        akte = client.create_akte(parent, args.referenz, args.titel)
    akte_id = akte.get("Id") or akte["id"]
    document = client.file_document(
        akte_id,
        args.datei,
        args.dokumenttitel or args.datei.name,
        {},
    )
    result = {
        "akte_id": akte_id,
        "akte_neu": created,
        "dokument_id": document["id"],
        "version": document["current_version_number"],
    }
    if args.neue_version:
        version = client.new_version(document["id"], args.neue_version, "aus dem Fachverfahren")
        result["version"] = version["version_number"]
    if args.webhook_url:
        subscription = client.subscribe(args.webhook_url, akte_id, f"Akte {args.referenz}")
        result["webhook_abo"] = subscription["id"]
        result["webhook_secret"] = subscription["secret"]
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
