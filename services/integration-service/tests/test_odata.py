"""OData endpoint (P105-S34, ADR 0287 Decision 5): paging over readable rows,
query options, key access, navigation, `$expand`, `$metadata`, errors. The
owner services' scans and the permission check are faked (their own suites
test the SQL); the filter tree they receive is checked here."""

from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient
from integration_service.main import app
from integration_service.odata_model import build_sets
from integration_service.odata_service import ODataBackend

OBJECT_TYPES = [
    {
        "id": 7,
        "name": "Bauantrag",
        "applies_to": "document",
        "attributes": [
            {"name": "Eingangsdatum", "type": "date"},
            {"name": "Gebühr", "type": "decimal"},
            {"name": "Titel", "type": "string"},
            {"name": "Eilig", "type": "boolean"},
        ],
    },
    {"id": 8, "name": "Akte", "applies_to": "folder", "attributes": []},
    {"id": 9, "name": "Bauantrag", "applies_to": "folder", "attributes": []},
]


def _doc(i, folder="akte-1", **attributes):
    return {
        "id": f"d-{i:03d}",
        "title": f"Dokument {i}",
        "folder_id": folder,
        "object_type_id": 7,
        "current_version_number": 1,
        "classification_level": None,
        "created_by": "alice",
        "created_at": "2026-12-01T08:00:00+00:00",
        "updated_at": "2026-12-01T09:00:00Z",
        "registered_at": None,
        "attributes": attributes,
    }


class FakeBackend(ODataBackend):
    def __init__(self):
        self.rows = {
            "document": [_doc(i, folder="akte-1" if i < 20 else "akte-2") for i in range(1, 31)],
            "folder": [
                {
                    "id": "akte-1",
                    "name": "Akte 1",
                    "parent_id": "root",
                    "object_type_id": 8,
                    "created_by": "alice",
                    "created_at": "2026-12-01T08:00:00Z",
                    "updated_at": "2026-12-01T08:00:00Z",
                    "attributes": {"Kennzeichen": "AZ-1"},
                },
                {
                    "id": "akte-geheim",
                    "name": "Geheim",
                    "parent_id": "root",
                    "object_type_id": None,
                    "created_by": "x",
                    "created_at": "2026-12-01T08:00:00Z",
                    "updated_at": "2026-12-01T08:00:00Z",
                    "attributes": {},
                },
            ],
            "case": [],
        }
        self.rows["document"][0]["attributes"] = {
            "Eingangsdatum": "2026-11-20",
            "Gebühr": "150,50",
            "Titel": "Antrag",
            "Eilig": "true",
            "Kennzeichen": "2026-1",
        }
        self.rows["document"][1]["attributes"] = {"Eingangsdatum": "kaputt", "Gebühr": 238.0}
        # Every third document and the secret folder are unreadable.
        self.unreadable = {d["id"] for d in self.rows["document"][2::3]} | {"akte-geheim"}
        self.scans = []
        self.scan_budget = 20000
        self.count_max_rows = 100000
        self.expand_max_per_entity = 1000

    async def close(self):
        pass

    async def sets(self):
        return build_sets(OBJECT_TYPES)

    async def scan(self, entity_set, *, tree, orderby, offset, limit):
        self.scans.append(
            {"set": entity_set.name, "tree": tree, "orderby": orderby, "offset": offset}
        )
        rows = [r for r in self.rows[entity_set.owner] if _matches(r, tree)]
        return rows[offset : offset + limit], offset + limit < len(rows)

    async def readable(self, principal, owner, ids):
        return {i: i not in self.unreadable for i in ids}


def _matches(row, tree):
    """Enough of the owners' semantics for these tests: id/folder eq and in."""
    if tree is None:
        return True
    op = tree.get("op")
    if op == "and":
        return all(_matches(row, t) for t in tree["args"])
    if op == "eq" and tree["args"][0].get("ref") in ("id", "folder_id"):
        return row.get(tree["args"][0]["ref"]) == tree["args"][1]["lit"]
    if op == "in":
        return row.get(tree["args"][0]["ref"]) in {v["lit"] for v in tree["args"][1]}
    return True


@pytest.fixture
def client():
    with TestClient(app) as c:
        fake = FakeBackend()
        app.state.odata_backend = fake
        c.fake = fake
        yield c


AS = {"X-DMS-Principal": "fv-1"}


def test_service_document_and_metadata(client):
    assert client.get("/odata/").status_code == 401
    doc = client.get("/odata/", headers=AS)
    assert doc.headers["OData-Version"] == "4.0"
    names = [v["name"] for v in doc.json()["value"]]
    assert names[:3] == ["Akten", "Dokumente", "Vorgaenge"]
    # Object types as sets; a clash of names gets the id; "Titel" collides.
    assert "Bauantrag" in names and "Bauantrag_9" in names and "Akte_8" in names

    xml = client.get("/odata/$metadata", headers=AS)
    assert xml.headers["content-type"].startswith("application/xml")
    root = ElementTree.fromstring(xml.text)
    ns = {"e": "http://docs.oasis-open.org/odata/ns/edm"}
    bauantrag = root.find(".//e:EntityType[@Name='Bauantrag_Typ']", ns)
    props = {p.get("Name"): p.get("Type") for p in bauantrag.findall("e:Property", ns)}
    assert props["Eingangsdatum"] == "Edm.Date" and props["Gebuehr"] == "Edm.Decimal"
    assert props["Attr_Titel"] == "Edm.String" and props["Eilig"] == "Edm.Boolean"
    assert props["Titel"] == "Edm.String" and props["ErstelltAm"] == "Edm.DateTimeOffset"
    akte = root.find(".//e:EntityType[@Name='Akte']", ns)
    assert akte.find("e:NavigationProperty", ns).get("Name") == "Dokumente"


def test_paging_over_readable_rows_only(client):
    first = client.get("/odata/Dokumente", headers={**AS, "Prefer": "odata.maxpagesize=7"})
    assert first.status_code == 200, first.text
    assert first.headers["Preference-Applied"] == "odata.maxpagesize=7"
    body = first.json()
    assert body["@odata.context"].endswith("/$metadata#Dokumente")
    seen = [v["Id"] for v in body["value"]]
    assert len(seen) == 7
    link = body["@odata.nextLink"]
    while link:
        path = link.split("/odata/", 1)[1]
        page = client.get(f"/odata/{path}", headers={**AS, "Prefer": "odata.maxpagesize=7"}).json()
        seen += [v["Id"] for v in page["value"]]
        link = page.get("@odata.nextLink")
    readable = [
        d["id"] for d in client.fake.rows["document"] if d["id"] not in client.fake.unreadable
    ]
    assert seen == readable  # no row lost, repeated or unreadable


def test_top_skip_count_select_and_values(client):
    body = client.get(
        "/odata/Bauantrag",
        params={
            "$top": "3",
            "$skip": "1",
            "$count": "true",
            "$select": "Titel,Gebuehr,Eingangsdatum,Eilig",
        },
        headers=AS,
    ).json()
    assert body["@odata.count"] == 20
    assert body["@odata.context"].endswith("#Bauantrag(Titel,Gebuehr,Eingangsdatum,Eilig)")
    assert [v["Id"] for v in body["value"]] == ["d-002", "d-004", "d-005"]
    assert "@odata.nextLink" not in body
    assert set(body["value"][0]) == {"Id", "Titel", "Gebuehr", "Eingangsdatum", "Eilig"}
    # Loosely stored values: "kaputt" is no date, 238.0 is a decimal.
    assert body["value"][0]["Eingangsdatum"] is None and body["value"][0]["Gebuehr"] == 238.0

    first = client.get("/odata/Bauantrag", params={"$top": "1"}, headers=AS).json()["value"][0]
    assert first["Gebuehr"] == 150.5 and first["Eilig"] is True and first["Kennzeichen"] == "2026-1"
    assert first["ErstelltAm"] == "2026-12-01T08:00:00Z"
    assert first["Link"] == "http://localhost:3000/?document=d-001"
    # The object type set narrows the owner's scan to its type.
    assert client.fake.scans[-1]["set"] == "Bauantrag"

    assert client.get("/odata/Dokumente/$count", headers=AS).text == "20"


def test_filter_and_orderby_reach_the_owner_resolved(client):
    response = client.get(
        "/odata/Bauantrag",
        params={
            "$filter": "Eingangsdatum ge 2026-11-01 and contains(Titel,'Bau')",
            "$orderby": "Gebuehr desc",
        },
        headers=AS,
    )
    assert response.status_code == 200, response.text
    scan = client.fake.scans[-1]
    assert scan["tree"]["args"][0]["args"][0] == {"ref": "attr:Eingangsdatum", "type": "date"}
    assert scan["tree"]["args"][1]["args"][0] == {"ref": "title", "type": "string"}
    assert scan["orderby"] == [{"ref": "attr:Gebühr", "type": "decimal", "desc": True}]


@pytest.mark.parametrize(
    "params,status,text",
    [
        ({"$filter": "Gibts eq 1"}, 400, "Unbekannte Eigenschaft"),
        ({"$filter": "Titel eq 1"}, 400, "nicht vergleichbar"),
        ({"$filter": "Link eq 'x'"}, 400, "Unbekannte Eigenschaft"),
        ({"$orderby": "Link"}, 400, "sortiert"),
        ({"$select": "Gibts"}, 400, "$select"),
        ({"$top": "-1"}, 400, "$top"),
        ({"$search": "x"}, 501, "$search"),
        ({"$format": "atom"}, 406, "JSON"),
        ({"$skiptoken": "kaputt"}, 400, "skiptoken"),
        ({"$expand": "Akten"}, 400, "Navigation"),
    ],
)
def test_errors_in_odata_format(client, params, status, text):
    response = client.get("/odata/Dokumente", params=params, headers=AS)
    assert response.status_code == status
    assert text in response.json()["error"]["message"]


def test_key_navigation_and_expand(client):
    one = client.get("/odata/Dokumente('d-001')", headers=AS).json()
    assert one["Id"] == "d-001" and one["@odata.context"].endswith("#Dokumente/$entity")
    # Unreadable and unknown look the same.
    assert client.get("/odata/Dokumente('d-003')", headers=AS).status_code == 404
    assert client.get("/odata/Dokumente('gibts')", headers=AS).status_code == 404
    assert client.get("/odata/Akten('akte-geheim')/Dokumente", headers=AS).status_code == 404

    docs = client.get("/odata/Akten('akte-1')/Dokumente", headers=AS).json()
    assert {v["AkteId"] for v in docs["value"]} == {"akte-1"}
    assert len(docs["value"]) == 13  # 19 in akte-1, every third unreadable
    assert client.get("/odata/Akten('akte-1')/Dokumente/$count", headers=AS).text == "13"

    expanded = client.get("/odata/Akten", params={"$expand": "Dokumente"}, headers=AS).json()
    assert [v["Id"] for v in expanded["value"]] == ["akte-1"]
    assert expanded["value"][0]["Kennzeichen"] == "AZ-1"
    assert len(expanded["value"][0]["Dokumente"]) == 13

    single = client.get(
        "/odata/Akten('akte-1')", params={"$expand": "Dokumente"}, headers=AS
    ).json()
    assert len(single["Dokumente"]) == 13
    assert client.get("/odata/Unbekannt", headers=AS).status_code == 404


def test_scan_budget_gives_a_short_page_with_a_next_link(client):
    client.fake.scan_budget = 10
    client.fake.unreadable = {d["id"] for d in client.fake.rows["document"]}
    body = client.get("/odata/Dokumente", headers=AS).json()
    # Ten rows scanned, none readable: an empty page that goes on.
    assert body["value"] == [] and "@odata.nextLink" in body
    assert client.fake.scans[-1]["offset"] == 0
    path = body["@odata.nextLink"].split("/odata/", 1)[1]
    client.fake.scan_budget = 1000
    rest = client.get(f"/odata/{path}", headers=AS).json()
    assert rest["value"] == [] and "@odata.nextLink" not in rest
    assert client.fake.scans[-1]["offset"] == 10
