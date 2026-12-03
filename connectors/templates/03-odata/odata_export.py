"""Template: export an OData entity set to CSV (P105-S38), following
`@odata.nextLink` until the end - what Excel and Power BI do too.

    OGDOC_URL=… OGDOC_CLIENT_ID=… OGDOC_CLIENT_SECRET=… \\
        python odata_export.py ENTITAETSMENGE [FILTER] > export.csv

ENTITAETSMENGE is `Akten`, `Dokumente`, `Vorgaenge` or an object type's set
(see `$metadata`). Uses only httpx and the standard library."""

from __future__ import annotations

import csv
import os
import sys

import httpx


def rows(base: str, auth: tuple[str, str], entity_set: str, odata_filter: str | None):
    params: dict | None = {"$filter": odata_filter} if odata_filter else None
    url: str | None = f"{base.rstrip('/')}/api/integration-service/odata/{entity_set}"
    with httpx.Client(
        auth=auth, timeout=120.0, headers={"Prefer": "odata.maxpagesize=1000"}
    ) as http:
        while url:
            response = http.get(url, params=params)
            response.raise_for_status()
            page = response.json()
            yield from page["value"]
            url = page.get("@odata.nextLink")
            # The next link carries the options; passing params (even empty
            # ones) would make httpx drop its query string and the skiptoken.
            params = None


def main(argv: list[str]) -> int:
    entity_set = argv[0]
    odata_filter = argv[1] if len(argv) > 1 else None
    env = os.environ
    auth = (env["OGDOC_CLIENT_ID"], env["OGDOC_CLIENT_SECRET"])
    writer = None
    count = 0
    for row in rows(env["OGDOC_URL"], auth, entity_set, odata_filter):
        if writer is None:
            writer = csv.DictWriter(sys.stdout, fieldnames=list(row), extrasaction="ignore")
            writer.writeheader()
        writer.writerow(row)
        count += 1
    print(f"{count} Zeilen", file=sys.stderr)
    return 0


if __name__ == "__main__":
    if not sys.argv[1:]:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1:]))
