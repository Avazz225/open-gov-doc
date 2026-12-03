"""$filter/$orderby parsing, type checking and SQL compiling (P105-S34)."""

import pytest
from dms_odata import FilterError, parse_filter, parse_orderby, resolve
from dms_odata.query import refs
from dms_odata.sql import compile_filter, compile_orderby
from sqlalchemy import JSON, Column, DateTime, Integer, MetaData, String, Table, select
from sqlalchemy.dialects import postgresql

PROPS = {
    "Titel": ("title", "string"),
    "Version": ("version", "int"),
    "ErstelltAm": ("created_at", "datetime"),
    "Eingang": ("attr:Eingangsdatum", "date"),
    "Gebuehr": ("attr:Gebühr", "decimal"),
    "Erledigt": ("attr:Erledigt", "bool"),
}


def _resolve(text):
    return resolve(parse_filter(text), lambda name: PROPS.get(name))


def test_parses_precedence_functions_and_literals():
    tree = parse_filter("Titel eq 'O''Brien' and not (Version gt 2 or contains(Titel,'x'))")
    assert tree == {
        "op": "and",
        "args": [
            {"op": "eq", "args": [{"prop": "Titel"}, {"lit": "O'Brien", "type": "string"}]},
            {
                "op": "not",
                "args": [
                    {
                        "op": "or",
                        "args": [
                            {"op": "gt", "args": [{"prop": "Version"}, {"lit": 2, "type": "int"}]},
                            {
                                "fn": "contains",
                                "args": [{"prop": "Titel"}, {"lit": "x", "type": "string"}],
                            },
                        ],
                    }
                ],
            },
        ],
    }
    assert parse_filter("ErstelltAm ge 2026-01-01T10:00:00Z")["args"][1] == {
        "lit": "2026-01-01T10:00:00+00:00",
        "type": "datetime",
    }
    assert parse_filter("Eingang lt 2026-03-01")["args"][1]["type"] == "date"
    assert parse_filter("Gebuehr le 12.50")["args"][1] == {"lit": "12.50", "type": "decimal"}
    assert parse_filter("Version in (1, 2,3)")["args"][1][2] == {"lit": 3, "type": "int"}
    assert parse_filter("Titel eq null")["args"][1] == {"lit": None, "type": "null"}


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Titel eq",
        "Titel eq 'offen",
        "(Titel eq 'a'",
        "Titel eq 'a')",
        "Titel ~ 'a'",
        "gibtsnicht(Titel)",
        "Titel eq 'a' Titel",
        "Eingang eq 2026-02-30",
        "not " * 50 + "Erledigt",
    ],
)
def test_parse_errors(text):
    with pytest.raises(FilterError):
        parse_filter(text)


def test_resolve_types():
    tree, kind = _resolve("year(ErstelltAm) eq 2026 and Eingang ge 2026-01-01")
    assert kind == "bool"
    assert refs(tree) == {"created_at", "attr:Eingangsdatum"}
    # A date against a timestamp is allowed (its start), numbers mix.
    _resolve("ErstelltAm lt 2026-02-01 and Gebuehr gt 3")
    _resolve("Erledigt and not Erledigt eq false")


@pytest.mark.parametrize(
    "text,message",
    [
        ("Unbekannt eq 1", "Unbekannte Eigenschaft"),
        ("Titel eq 1", "nicht vergleichbar"),
        ("Version gt null", "null"),
        ("Erledigt gt true", "Wahrheitswerte"),
        ("contains(Version,'1')", "contains"),
        ("Titel and Erledigt", "Wahrheitswerte"),
        ("year(Titel) eq 1", "year"),
        ("Version in ('a')", "in:"),
    ],
)
def test_resolve_errors(text, message):
    with pytest.raises(FilterError, match=message):
        _resolve(text)


def test_orderby():
    assert parse_orderby("Titel desc, Version") == [
        {"prop": "Titel", "desc": True},
        {"prop": "Version", "desc": False},
    ]
    for wrong in ("Titel down", "", "Titel,", "1x"):
        with pytest.raises(FilterError):
            parse_orderby(wrong)


TABLE = Table(
    "doc",
    MetaData(),
    Column("id", String),
    Column("title", String),
    Column("version", Integer),
    Column("created_at", DateTime(timezone=True)),
    Column("attributes", JSON),
)
COLUMNS = {
    "title": TABLE.c.title,
    "version": TABLE.c.version,
    "created_at": TABLE.c.created_at,
}


def _sql(text):
    tree, _ = _resolve(text)
    clause = compile_filter(tree, COLUMNS, TABLE.c.attributes)
    return str(
        select(TABLE.c.id)
        .where(clause)
        .compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    )


def test_compile_two_valued_logic_and_nulls():
    sql = _sql("not (Titel ne 'a') and Titel eq null")
    assert "IS DISTINCT FROM 'a'" in sql and "IS NOT true" in sql
    assert "doc.title IS NULL" in sql


def test_compile_attributes_cast_safely():
    sql = _sql("Eingang ge 2026-01-01 and Gebuehr gt 10.5 and Erledigt")
    assert "doc.attributes ->> 'Eingangsdatum'" in sql
    assert "pg_input_is_valid(doc.attributes ->> 'Eingangsdatum', 'date')" in sql
    assert "AS NUMERIC" in sql and "'boolean'" in sql


def test_compile_functions_and_date_against_timestamp():
    sql = _sql(
        "contains(tolower(Titel),'bau') and startswith(Titel,'A') and endswith(Titel,'z')"
        " and year(ErstelltAm) eq 2026 and ErstelltAm lt 2026-02-01 and Version in (1,2)"
    )
    assert "strpos(lower(doc.title), 'bau') > 0" in sql
    assert "starts_with(doc.title, 'A')" in sql
    assert "right(doc.title, char_length('z')) = 'z'" in sql
    assert "EXTRACT(year FROM timezone('UTC', doc.created_at))" in sql
    assert "doc.created_at < '2026-02-01 00:00:00+00:00'" in sql
    assert "doc.version IN (1, 2)" in sql


def test_owner_whitelist():
    tree, _ = resolve(parse_filter("Titel eq 'a'"), lambda name: ("deleted_by", "string"))
    with pytest.raises(FilterError, match="nicht abfragbar"):
        compile_filter(tree, COLUMNS, TABLE.c.attributes)
    order = compile_orderby(
        [{"ref": "title", "type": "string", "desc": True}], COLUMNS, TABLE.c.attributes
    )
    assert str(order[0]) == "doc.title DESC"
