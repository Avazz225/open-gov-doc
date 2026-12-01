"""Mapping a legacy system (P105-S3, ADR 0283 Decision 5): rights from
`rights.csv` and manifests, type and attribute rules with conversions, and
the resolver that turns legacy rights into role assignments."""

import json

import pytest
from import_service import sources
from import_service.items import Item
from import_service.mapping import MappingBody, Resolver, apply, normalize_right
from pydantic import ValidationError

ROLES = [
    {"id": 1, "name": "Lesen"},
    {"id": 2, "name": "Bearbeiten"},
    {"id": 3, "name": "Vollzugriff"},
]
GROUPS = [{"id": "g-1", "name": "Bauamt"}]


def _document(**values) -> Item:
    return Item(kind="document", source_id="x", name="x.pdf", folder="Akten", **values)


# --- rights in the source ---------------------------------------------------


def test_rights_csv_reaches_folders_and_documents(tmp_path):
    (tmp_path / "Akten").mkdir()
    (tmp_path / "Akten" / "a.txt").write_bytes(b"A")
    (tmp_path / "rights.csv").write_text(
        "path;principal;right\n"
        "Akten;Bauamt;schreiben\n"
        "Akten/a.txt;mueller;lesen\n"
        "Fehlt;bob;lesen\n",
        encoding="utf-8",
    )
    items, unlisted = sources.scan(tmp_path, max_file_bytes=10_000)
    by_id = {i.source_id: i for i in items}
    # rights.csv itself is no document.
    assert set(by_id) == {"folder:Akten", "Akten/a.txt"}
    assert by_id["folder:Akten"].rights == [{"principal": "Bauamt", "right": "schreiben"}]
    assert by_id["Akten/a.txt"].rights == [{"principal": "mueller", "right": "lesen"}]
    assert unlisted == ["rights.csv Zeile 4: kein Ordner/Dokument 'Fehlt'"]


def test_rights_csv_needs_its_columns(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"A")
    (tmp_path / "rights.csv").write_text("pfad;wer\nx;y\n", encoding="utf-8")
    with pytest.raises(sources.SourceError, match="rights.csv"):
        sources.scan(tmp_path, max_file_bytes=10_000)


def test_manifest_rights_csv_column_and_json_folders(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"A")
    (tmp_path / "manifest.csv").write_text(
        "file;folder;rights\na.txt;Bau;mueller:lesen|Bauamt:vollzugriff\n", encoding="utf-8"
    )
    items, _ = sources.scan(tmp_path, max_file_bytes=10_000)
    document = next(i for i in items if i.kind == "document")
    assert document.rights == [
        {"principal": "mueller", "right": "lesen"},
        {"principal": "Bauamt", "right": "vollzugriff"},
    ]

    (tmp_path / "manifest.csv").unlink()
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "folders": [{"path": "Bau", "rights": [{"principal": "Bauamt", "right": "read"}]}],
                "documents": [{"file": "a.txt", "folder": "Bau/2020"}],
            }
        ),
        encoding="utf-8",
    )
    items, _ = sources.scan(tmp_path, max_file_bytes=10_000)
    folder = next(i for i in items if i.source_id == "folder:Bau")
    assert folder.rights == [{"principal": "Bauamt", "right": "read"}]


def test_bad_rights_text_is_a_problem(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"A")
    (tmp_path / "manifest.csv").write_text("file;rights\na.txt;nurname\n", encoding="utf-8")
    items, _ = sources.scan(tmp_path, max_file_bytes=10_000)
    assert "Principal:Recht" in items[0].problems[0]


# --- rules ------------------------------------------------------------------


def test_type_rules_by_legacy_value_and_by_path():
    body = MappingBody(
        types=[
            {"source": "BA", "object_type": "Bauantrag"},
            {"path": "Rechnungen/**", "object_type": "Rechnung"},
        ]
    )
    item = _document(object_type="ba")
    apply(item, body)
    assert item.object_type == "Bauantrag"

    invoice = Item(kind="document", source_id="r", name="r.pdf", folder="Rechnungen/2020")
    apply(invoice, body)
    assert invoice.object_type == "Rechnung"

    other = Item(kind="document", source_id="o", name="o.pdf", folder="Sonstiges")
    apply(other, body)
    assert other.object_type is None


def test_single_star_stays_inside_a_folder():
    body = MappingBody(types=[{"path": "Akten/*", "object_type": "Akte"}])
    deep = Item(kind="document", source_id="d", name="d.pdf", folder="Akten/2020")
    apply(deep, body)
    assert deep.object_type is None
    flat = Item(kind="document", source_id="f", name="f.pdf", folder="Akten")
    apply(flat, body)
    assert flat.object_type == "Akte"


def test_attribute_conversions():
    body = MappingBody(
        attributes={
            "Eingang": {"attribute": "Eingangsdatum", "convert": "date"},
            "US": {"attribute": "Datum", "convert": "date", "format": "%m/%d/%Y"},
            "Eilt": {"attribute": "Eilig", "convert": "bool"},
            "Tags": {"attribute": "Schlagworte", "convert": "list", "separator": ","},
            "Betrag": {"attribute": "Summe", "convert": "number"},
            "Anzahl": {"attribute": "Stück", "convert": "number"},
            "St": {"attribute": "Status", "convert": "code", "codes": {"1": "offen"}},
            "Intern": {"attribute": None},
        }
    )
    item = _document(
        attributes={
            "Eingang": "03.02.2019",
            "US": "12/24/2020",
            "Eilt": "Ja",
            "Tags": "Bau, Lärm ,",
            "Betrag": "1.234,50",
            "Anzahl": "12",
            "St": "1",
            "Intern": "geheim",
            "Az": "B-1",
        }
    )
    assert apply(item, body) == []
    assert item.attributes == {
        "Eingangsdatum": "2019-02-03",
        "Datum": "2020-12-24",
        "Eilig": True,
        "Schlagworte": ["Bau", "Lärm"],
        "Summe": 1234.5,
        "Stück": 12,
        "Status": "offen",
        "Az": "B-1",
    }


def test_failed_conversions_are_problems():
    body = MappingBody(
        attributes={
            "D": {"attribute": "D", "convert": "date"},
            "B": {"attribute": "B", "convert": "bool"},
            "N": {"attribute": "N", "convert": "number"},
            "C": {"attribute": "C", "convert": "code", "codes": {"1": "a"}},
        }
    )
    item = _document(attributes={"D": "gestern", "B": "vielleicht", "N": "viel", "C": "9"})
    problems = apply(item, body)
    assert len(problems) == 4
    assert item.attributes == {}


def test_mapping_rejects_unknown_rights_and_ambiguous_type_rules():
    with pytest.raises(ValidationError):
        MappingBody(rights={"own": "Vollzugriff"})
    with pytest.raises(ValidationError):
        MappingBody(types=[{"source": "A", "path": "x/*", "object_type": "T"}])
    # Defaults stay for rights not named.
    assert MappingBody(rights={"read": "Bearbeiten"}).rights["full"] == "Vollzugriff"


# --- rights → role assignments ------------------------------------------------


@pytest.mark.parametrize(
    ("word", "right"),
    [("Lesen", "read"), ("W", "write"), ("Löschen", "delete"), ("Full Control", "full")],
)
def test_right_words(word, right):
    assert normalize_right(word) == right


def test_resolver_plans_and_explains():
    body = MappingBody(
        principals={
            "mueller": {"type": "user", "id": "alice"},
            "BA": {"type": "group", "name": "Bauamt"},
            "Alt": {"type": "group", "name": "Gibtsnicht"},
            "geist": {"type": "user", "id": "zoe"},
        }
    )
    resolver = Resolver(body, roles=ROLES, groups=GROUPS, users={"alice": "u-1", "bob": "u-2"})
    plan = resolver.plan(
        [
            {"principal": "mueller", "right": "lesen"},
            {"principal": "mueller", "right": "read"},  # the same assignment again
            {"principal": "BA", "right": "schreiben"},
            {"principal": "Alt", "right": "lesen"},
            {"principal": "geist", "right": "lesen"},
            {"principal": "fremd", "right": "lesen"},
            {"principal": "mueller", "right": "besitzen"},
        ]
    )
    planned = [p for p in plan if p["status"] == "planned"]
    assert [(p["principal_type"], p["principal_id"], p["role"]) for p in planned] == [
        ("user", "u-1", "Lesen"),
        ("group", "g-1", "Bearbeiten"),
    ]
    reasons = [p["reason"] for p in plan if p["status"] == "unmapped"]
    assert reasons == [
        "Gruppe 'Gibtsnicht' gibt es nicht",
        "Nutzer 'zoe' gibt es nicht",
        "nicht zugeordnet",
        "Recht unbekannt",
    ]


def test_pass_through_users_and_unchecked_directory():
    body = MappingBody(pass_through_users=True, principals={"x": {"type": "user", "id": "u-9"}})
    checked = Resolver(body, roles=ROLES, groups=GROUPS, users={"bob": "u-2", "u-2": "u-2"})
    planned = checked.plan([{"principal": "Bob", "right": "full"}])[0]
    assert (planned["role"], planned["principal_id"]) == ("Vollzugriff", "u-2")
    assert checked.plan([{"principal": "eve", "right": "full"}])[0]["status"] == "unmapped"
    # Without the directory (no service-user-lookup) an explicit entry is
    # taken as a user id; a passed-through name can't be resolved.
    unchecked = Resolver(body, roles=ROLES, groups=GROUPS, users=None)
    assert unchecked.plan([{"principal": "x", "right": "read"}])[0]["principal_id"] == "u-9"
    assert unchecked.plan([{"principal": "eve", "right": "read"}])[0]["reason"] == (
        "Nutzerverzeichnis nicht lesbar (service-user-lookup fehlt)"
    )


def test_a_missing_role_is_named():
    body = MappingBody(rights={"read": "Leser"}, pass_through_users=True)
    resolver = Resolver(body, roles=ROLES, groups=GROUPS, users=None)
    assert resolver.plan([{"principal": "bob", "right": "read"}])[0]["reason"] == (
        "Rolle 'Leser' gibt es nicht"
    )


def test_legacy_fields_become_attributes_only_through_a_rule():
    body = MappingBody(
        types=[{"source": "Bescheid", "object_type": "Bescheid"}],
        attributes={
            "Kennzeichen": {"attribute": "Aktenzeichen"},
            "Posteingangsdatum": {"attribute": "Eingang", "convert": "date"},
        },
    )
    item = _document(
        source_type="Bescheid",
        fields={"Kennzeichen": "63-1", "Posteingangsdatum": "2019-03-04", "Bemerkung": "x"},
        attributes={"Aktenzeichen": "direkt"},
    )
    optional: set[str] = set()
    assert apply(item, body, optional) == []
    # The legacy type matched the rule; a field without a rule is no attribute;
    # an attribute the source gives directly wins over a field.
    assert item.object_type == "Bescheid"
    assert item.attributes == {"Aktenzeichen": "direkt", "Eingang": "2019-03-04"}
    assert optional == {"Eingang"}
    # A legacy type alone never becomes an object type.
    untyped = _document(source_type="Vermerk")
    apply(untyped, body)
    assert untyped.object_type is None


def test_a_directory_group_is_a_mapping_target_like_any_group():
    """P105-S9 (ADR 0284 Decision 3): a group mirrored from the AD/LDAP
    directory comes from `GET /groups` like a local one."""
    directory_group = {
        "id": "g-dir",
        "name": "Bauamt",
        "source": "directory",
        "external_id": "J/x1zmHq8k27NRWpiG0lng==",
        "in_directory": True,
    }
    body = MappingBody(
        rights={"read": "Lesen"}, principals={"BA-alt": {"type": "group", "id": "Bauamt"}}
    )
    resolver = Resolver(body, roles=ROLES, groups=[directory_group], users=None)
    planned = resolver.plan([{"principal": "BA-alt", "right": "read"}])[0]
    assert (planned["principal_type"], planned["principal_id"]) == ("group", "g-dir")
