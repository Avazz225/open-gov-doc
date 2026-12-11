"""The Aktenplan (P109-S5, ADR 0293 Decisions 4 and 6): versions with a
draft and a release, units in a tree with stable ids, the comparison before
release, and the CSV/XLSX import with a column mapping and a preview."""

import io
import json
import os
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient
from object_type_service.main import app

PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
ADMIN = "object-type-service-aktenplan-admin"


@pytest.fixture(scope="module", autouse=True)
def _grant_aktenplan_role():
    roles = httpx.get(f"{PERMISSION_SERVICE_URL}/roles", timeout=30).json()
    role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-aktenplan")
    existing = httpx.get(
        f"{PERMISSION_SERVICE_URL}/role-assignments", params={"principal_id": ADMIN}, timeout=30
    ).json()
    if not any(a["role_id"] == role_id for a in existing):
        httpx.post(
            f"{PERMISSION_SERVICE_URL}/role-assignments",
            json={"principal_type": "user", "principal_id": ADMIN, "role_id": role_id,
                  "resource_id": "root"},
            timeout=30,
        ).raise_for_status()  # fmt: skip


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": ADMIN}) as c:
        yield c


def _unit(client, kennzeichen, title, parent=None, **extra):
    response = client.post(
        "/aktenplan/draft/units",
        json={"kennzeichen": kennzeichen, "title": title, "parent_unit_id": parent, **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _units(client, version_id):
    return client.get(f"/aktenplan/versions/{version_id}/units").json()


def test_draft_release_and_a_new_draft_keep_unit_ids(client):
    other = {"X-DMS-Principal": "alice"}
    assert client.post("/aktenplan/draft", json={}, headers=other).status_code == 403
    first = client.post("/aktenplan/draft", json={"note": "Erstfassung"}).json()
    assert client.post("/aktenplan/draft", json={}).status_code == 409
    root = _unit(client, "01", "Organisation")
    leaf = _unit(client, "01.2", "Personal", root["unit_id"], aussonderungsart="A",
                 retention_years=10)  # fmt: skip
    units = _units(client, first["id"])
    assert [(u["kennzeichen"], u["leaf"]) for u in units] == [("01", False), ("01.2", True)]
    assert client.post("/aktenplan/draft/release", headers=other).status_code == 403
    released = client.post("/aktenplan/draft/release").json()
    assert released["status"] == "released" and released["units"] == 2
    state = client.get("/aktenplan", headers=other).json()
    assert state["released"]["id"] == first["id"] and state["draft"] is None
    assert len(client.get("/aktenplan/released/units").json()) == 2

    # A new draft is a copy with the same unit ids; a released unit can only
    # be stillgelegt, a new one deleted again.
    second = client.post("/aktenplan/draft", json={}).json()
    copied = {u["kennzeichen"]: u["unit_id"] for u in _units(client, second["id"])}
    assert copied == {"01": root["unit_id"], "01.2": leaf["unit_id"]}
    assert client.delete(f"/aktenplan/draft/units/{leaf['unit_id']}").status_code == 409
    client.put(f"/aktenplan/draft/units/{leaf['unit_id']}", json={"stillgelegt": True,
               "title": "Personalwesen"})  # fmt: skip
    added = _unit(client, "01.3", "Haushalt", root["unit_id"])
    probe = _unit(client, "01.9", "Probe", root["unit_id"])
    assert client.delete(f"/aktenplan/draft/units/{probe['unit_id']}").status_code == 204

    diff = client.get("/aktenplan/draft/diff").json()
    assert [u["kennzeichen"] for u in diff["new"]] == ["01.3"]
    assert [(c["unit"]["kennzeichen"], c["fields"]) for c in diff["changed"]] == [
        ("01.2", ["title"])
    ]
    assert [u["kennzeichen"] for u in diff["stillgelegt"]] == ["01.2"]
    client.post("/aktenplan/draft/release")
    versions = client.get("/aktenplan").json()["versions"]
    assert [(v["number"], v["status"]) for v in versions] == [(1, "superseded"), (2, "released")]
    assert {u["unit_id"] for u in client.get("/aktenplan/released/units").json()} == {
        root["unit_id"], leaf["unit_id"], added["unit_id"],
    }  # fmt: skip


def test_the_tree_is_checked(client):
    client.post("/aktenplan/draft", json={})
    root = _unit(client, "1", "Allgemeines")
    child = _unit(client, "1.1", "Grundsatz", root["unit_id"])
    duplicate = client.post("/aktenplan/draft/units", json={"kennzeichen": "1", "title": "X"})
    assert duplicate.status_code == 422 and "zweimal" in duplicate.json()["detail"]
    cycle = client.put(f"/aktenplan/draft/units/{root['unit_id']}",
                       json={"parent_unit_id": child["unit_id"]})  # fmt: skip
    assert cycle.status_code == 422
    assert client.delete(f"/aktenplan/draft/units/{root['unit_id']}").status_code == 409
    bad_type = client.post(
        "/aktenplan/draft/units",
        json={"kennzeichen": "2", "title": "Y", "default_folder_type_id": 999999},
    )
    assert bad_type.status_code == 422
    client.delete("/aktenplan/draft")
    assert client.post("/aktenplan/draft/release").status_code == 404


CSV = (
    "Aktenplankennzeichen;Bezeichnung;Aussonderung;Aufbewahrung\n"
    "01;Organisation;;\n"
    "01.2;Personal;archivieren;10 Jahre\n"
    "01.23;Personalakten;V;30\n"
    "02.1;Ohne Oberbegriff;A;5\n"
    ";Ohne Kennzeichen;A;5\n"
).encode("cp1252")


def test_csv_import_guesses_columns_previews_and_applies(client):
    client.post("/aktenplan/draft", json={})
    columns = client.post(
        "/aktenplan/draft/import/preview", params={"filename": "plan.csv"}, content=CSV
    ).json()
    assert columns["columns"] == ["Aktenplankennzeichen", "Bezeichnung", "Aussonderung",
                                  "Aufbewahrung"]  # fmt: skip
    mapping = columns["mapping"]
    assert mapping["kennzeichen"] == "Aktenplankennzeichen" and mapping["title"] == "Bezeichnung"
    assert mapping["retention_years"] == "Aufbewahrung"
    preview = client.post(
        "/aktenplan/draft/import/preview",
        params={"filename": "plan.csv", "mapping": json.dumps(mapping)},
        content=CSV,
    ).json()
    rows = {r["kennzeichen"]: r for r in preview["rows"]}
    assert rows["01.23"]["parent_kennzeichen"] == "01.2"  # from the Kennzeichen's structure
    assert rows["02.1"]["status"] == "new" and rows["02.1"]["parent_kennzeichen"] is None
    assert rows[""]["status"] == "invalid"
    assert preview["counts"] == {"new": 4, "invalid": 1}
    assert client.get("/aktenplan").json()["draft"]["units"] == 0  # nothing written

    applied = client.post(
        "/aktenplan/draft/import",
        params={"filename": "plan.csv", "mapping": json.dumps(mapping)},
        content=CSV,
    ).json()
    assert applied["counts"] == {"created": 4, "updated": 0, "unchanged": 0, "invalid": 1}
    draft_id = client.get("/aktenplan").json()["draft"]["id"]
    units = {u["kennzeichen"]: u for u in _units(client, draft_id)}
    assert (units["01.2"]["aussonderungsart"], units["01.2"]["retention_years"]) == ("A", 10)
    assert units["01.23"]["parent_unit_id"] == units["01.2"]["unit_id"]

    # Again with a changed title: one changed row, the rest unchanged.
    again = client.post(
        "/aktenplan/draft/import/preview",
        params={"filename": "plan.csv", "mapping": json.dumps(mapping)},
        content=CSV.replace(b"Personalakten", b"Personalakten (Beamte)"),
    ).json()
    assert again["counts"] == {"unchanged": 3, "changed": 1, "invalid": 1}


def _xlsx(rows: list[list[str]]) -> bytes:
    """A minimal XLSX: inline strings, the first sheet only."""

    def cell(ref, value):
        return f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>'

    sheet_rows = "".join(
        f'<row r="{i}">' + "".join(cell(f"{chr(65 + j)}{i}", v) for j, v in enumerate(r) if v)
        + "</row>"
        for i, r in enumerate(rows, start=1)
    )  # fmt: skip
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
            '<sheet name="Plan" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml" '
            'Type="x"/></Relationships>',
        )
        z.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{main}"><sheetData>{sheet_rows}</sheetData></worksheet>',
        )
    return buffer.getvalue()  # fmt: skip


def test_xlsx_import_with_a_level_column(client):
    client.post("/aktenplan/draft", json={})
    table = _xlsx([
        ["Ebene", "Nummer", "Titel"],
        ["1", "A", "Allgemeine Verwaltung"],
        ["2", "A-10", "Organisation"],
        ["3", "A-10-1", "Geschäftsverteilung"],
        ["2", "A-20", "Personal"],
    ])  # fmt: skip
    mapping = {"kennzeichen": "Nummer", "title": "Titel", "level": "Ebene"}
    applied = client.post(
        "/aktenplan/draft/import",
        params={"filename": "plan.xlsx", "mapping": json.dumps(mapping)},
        content=table,
    ).json()
    assert applied["counts"]["created"] == 4, applied
    parents = {r["kennzeichen"]: r["parent_kennzeichen"] for r in applied["rows"]}
    assert parents == {"A": None, "A-10": "A", "A-10-1": "A-10", "A-20": "A"}


def test_package_import_starts_a_draft_and_goes_by_kennzeichen(client):
    units = [
        {"kennzeichen": "10", "title": "Recht"},
        {"kennzeichen": "10.1", "title": "Satzungen", "parent_kennzeichen": "10",
         "aussonderungsart": "A", "retention_years": 30},
        {"kennzeichen": "10.2", "title": "Ohne Eltern", "parent_kennzeichen": "99"},
    ]  # fmt: skip
    first = client.post("/aktenplan/draft/package-import", json={"units": units}).json()
    assert first["counts"] == {"created": 2, "updated": 0, "unchanged": 0, "invalid": 1}
    assert first["rows"][0]["kennzeichen"] == "10.2"
    again = client.post("/aktenplan/draft/package-import", json={"units": units[:2]}).json()
    assert again["counts"]["unchanged"] == 2


def _released_plan(client):
    """01 Organisation > 01.2 Personal (A, 10 years), 01.9 stillgelegt."""
    client.post("/aktenplan/draft", json={})
    root = _unit(client, "01", "Organisation")
    leaf = _unit(client, "01.2", "Personal", root["unit_id"], aussonderungsart="A",
                 retention_years=10)  # fmt: skip
    closed = _unit(client, "01.9", "Alt", root["unit_id"], stillgelegt=True)
    client.post("/aktenplan/draft/release")
    return root, leaf, closed


def test_folder_kennzeichen_counts_per_unit_and_year(client):
    """P109-S6 (ADR 0293 Decision 5): `{Aktenplankennzeichen}` in a folder
    type's format, the number counted per unit; only at a leaf unit that
    isn't stillgelegt."""
    root, leaf, closed = _released_plan(client)
    config = {"X-DMS-Principal": "object-type-service-tests"}
    bad = client.post(
        "/object-types",
        json={"name": "Vermerk", "applies_to": "document",
              "kennzeichen_format": "{Aktenplankennzeichen}-{Laufende_Nummer}"},
        headers=config,
    )  # fmt: skip
    assert bad.status_code == 422
    akte = client.post(
        "/object-types",
        json={"name": "Sachakte", "applies_to": "folder", "requires_aktenplan_unit": True,
              "kennzeichen_format": "{Aktenplankennzeichen}-{YYYY}/{Laufende_Nummer}"},
        headers=config,
    ).json()  # fmt: skip
    assert akte["requires_aktenplan_unit"] is True

    def nxt(unit_id):
        return client.post(f"/object-types/{akte['id']}/next-kennzeichen",
                           json={"aktenplan_unit_id": unit_id})  # fmt: skip

    from datetime import UTC, datetime

    year = datetime.now(UTC).year
    assert nxt(leaf["unit_id"]).json()["kennzeichen"] == f"01.2-{year}/001"
    assert nxt(leaf["unit_id"]).json()["kennzeichen"] == f"01.2-{year}/002"
    assert nxt(None).status_code == 422
    assert "Betreffseinheit" in nxt(root["unit_id"]).json()["detail"]
    assert "stillgelegt" in nxt(closed["unit_id"]).json()["detail"]
    assert nxt("no-such-unit").status_code == 422

    one = client.get(f"/aktenplan/released/units/{leaf['unit_id']}").json()
    assert (one["leaf"], one["retention_years"]) == (True, 10)
    assert client.get(f"/aktenplan/released/units/{root['unit_id']}").json()["leaf"] is False
    assert client.get("/aktenplan/released/units/nope").status_code == 404
    document_type = client.post(
        "/object-types",
        json={"name": "Brief", "applies_to": "document", "requires_aktenplan_unit": True},
        headers=config,
    )
    assert document_type.status_code == 422


@pytest.mark.parametrize("version", ["3.1.0", "4.0.0"])
def test_xdomea_0301_fills_the_draft_answers_0302_and_the_plan_goes_out(client, version):
    """P109-S6b (ADR 0293 Decision 6): a received 0301 fills the draft (by
    Kennzeichen, nothing released) and gets a 0302; the released plan goes out
    as a 0301 that reads back the same."""
    from dms_xdomea import aktenplan as ap
    from dms_xdomea import validate
    from dms_xdomea.messages import Envelope, Party

    plan = ap.Plan("Aktenplan Nachbarort", "5", units=[
        ap.PlanUnit("1", "Recht", children=[
            ap.PlanUnit("1.1", "Satzungen", aussonderungsart="A", retention_years=30),
            ap.PlanUnit("1.2", "Alt", aussonderungsart="V", retention_years=5, stillgelegt=True),
        ]),
    ])  # fmt: skip
    message = ap.aktenplan(
        Envelope(version=version, process_id="11111111-2222-3333-4444-555555555555",
                 sender=Party(name="Gemeinde Nachbarort"), recipient=Party(name="Stadt")),
        plan,
    )  # fmt: skip
    assert client.post("/aktenplan/xdomea/import", content=message,
                       headers={"X-DMS-Principal": "alice"}).status_code == 403  # fmt: skip
    result = client.post("/aktenplan/xdomea/import", params={"own_name": "Stadt Musterhausen"},
                         content=message).json()  # fmt: skip
    assert (result["version"], result["sender"], result["bezeichnung"]) == (
        version, "Gemeinde Nachbarort", "Aktenplan Nachbarort",
    )  # fmt: skip
    assert result["counts"] == {"created": 3, "updated": 0, "unchanged": 0, "invalid": 0}
    receipt = result["receipt"].encode()
    assert validate(receipt) == version and b"EmpfangBestaetigen.0302" in receipt
    assert b"11111111-2222-3333-4444-555555555555" in receipt  # the same process
    state = client.get("/aktenplan").json()
    assert state["released"] is None and state["draft"]["units"] == 3
    units = {u["kennzeichen"]: u for u in _units(client, state["draft"]["id"])}
    assert units["1.1"]["parent_unit_id"] == units["1"]["unit_id"]
    assert (units["1.1"]["aussonderungsart"], units["1.1"]["retention_years"]) == ("A", 30)
    assert units["1.2"]["stillgelegt"]
    # The group came with B and 0 years (both mandatory in the message).
    assert (units["1"]["aussonderungsart"], units["1"]["retention_years"]) == ("B", None)

    assert client.get("/aktenplan/xdomea/export").status_code == 404  # nothing released yet
    client.post("/aktenplan/draft/release")
    out = client.get("/aktenplan/xdomea/export",
                     params={"version": version, "recipient": "Archiv"})  # fmt: skip
    assert out.status_code == 200 and "0301" in out.headers["content-disposition"]
    back = ap.read_aktenplan(out.content)
    assert back.wants_receipt and back.plan.version == "1"
    assert [(u.kennzeichen, p.kennzeichen if p else None) for u, p in back.plan.walk()] == [
        ("1", None), ("1.1", "1"), ("1.2", "1"),
    ]  # fmt: skip
    broken = client.post("/aktenplan/xdomea/import", content=b"<kein/>")
    assert broken.status_code == 422
