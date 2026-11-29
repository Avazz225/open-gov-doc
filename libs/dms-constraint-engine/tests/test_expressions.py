"""Computed attributes (P102-S4, ADR 0276): the expression language - parsed
and evaluated here, never by `eval` - the definition check and computing on
save."""

from datetime import date

import pytest
from dms_constraint_engine import (
    ExpressionError,
    check_definitions,
    compute,
    computed_names,
    evaluate,
)
from dms_constraint_engine.expressions import DATE, NUMBER, TEXT, parse

TYPES = {"Eingang": DATE, "Netto": NUMBER, "Abteilung": TEXT, "Nummer": NUMBER, "Ende": DATE}


def ev(source, **values):
    return evaluate(source, values, TYPES)


def test_dates_numbers_and_texts():
    assert ev("Eingang + 14", Eingang="2026-12-20") == date(2027, 1, 3)
    assert ev("add_days(Eingang, -1)", Eingang="2026-03-01") == date(2026, 2, 28)
    assert ev("add_months(Eingang, 1)", Eingang="2026-01-31") == date(2026, 2, 28)
    assert ev("Ende - Eingang", Eingang="2026-01-01", Ende="2026-03-01") == 59
    assert ev("Netto * 1.19", Netto="100") == pytest.approx(119.0)
    assert ev("round(Netto * 1.19, 2)", Netto=10.5) == 12.5  # half up, not 12.49
    assert ev("round(2.5)") == 3 and ev("round(-0.4)") == 0
    assert ev("Netto / 0", Netto=3) is None
    assert (
        ev(
            'Abteilung + "-" + year(Eingang) + "/" + pad(Nummer, 4)',
            Abteilung="IT",
            Eingang="2026-05-02",
            Nummer=7,
        )
        == "IT-2026/0007"
    )
    assert ev('format_date(Eingang, "DD.MM.YYYY")', Eingang="2026-05-02") == "02.05.2026"
    assert ev("{Abteilung}") == None  # noqa: E711 - empty field
    assert ev("upper(left(Abteilung, 2))", Abteilung="recht") == "RE"


def test_empty_inputs_stay_empty_unless_handled():
    assert ev("Eingang + 14") is None
    assert ev("Netto * 2", Netto="") is None
    assert ev('coalesce(Abteilung, "ohne")') == "ohne"
    assert ev('if(empty(Eingang), "offen", "da")') == "offen"
    assert ev('concat(Abteilung, "/", Nummer)', Nummer=3) == "/3"


def test_conditions():
    assert ev('if(Netto > 10000, "groß", "klein")', Netto=12000) == "groß"
    assert ev("Netto >= 5 and not (Netto == 7)", Netto=6) is True
    assert ev('Abteilung == "IT" or Netto < 0', Abteilung="IT") is True
    assert ev("Ende > Eingang", Eingang="2026-01-01", Ende="2026-01-02") is True


def test_nothing_but_the_language():
    for source in (
        "__import__('os')",
        "Netto.__class__",
        "open('x')",
        "[1, 2]",
        "Netto ; 1",
        "lambda: 1",
    ):
        with pytest.raises(ExpressionError):
            check_definitions(
                [
                    {"name": "x", "type": "string", "computed": source},
                    {"name": "Netto", "type": "decimal"},
                ]
            )
    with pytest.raises(ExpressionError, match="höchstens"):
        parse("1 + " * 200 + "1")
    with pytest.raises(ExpressionError, match="verschachtelt"):
        parse("(" * 40 + "1" + ")" * 40)


def _defs(*extra):
    return [
        {"name": "Eingang", "type": "date"},
        {"name": "Netto", "type": "decimal"},
        {"name": "Abteilung", "type": "string"},
        *extra,
    ]


def test_the_definition_check_names_the_problem():
    check_definitions(_defs({"name": "Frist", "type": "date", "computed": "Eingang + 14"}))
    cases = [
        (
            {"name": "Frist", "type": "date", "computed": "Eingangsdatum + 14"},
            "Unbekanntes Attribut",
        ),
        ({"name": "Frist", "type": "date", "computed": "Eingang + "}, "Unerwartet"),
        ({"name": "Frist", "type": "date", "computed": "foo(1)"}, "Unbekannte Funktion"),
        ({"name": "Frist", "type": "date", "computed": "add_days(Eingang)"}, "2 Argument"),
        ({"name": "Frist", "type": "date", "computed": "add_days(Abteilung, 1)"}, "Datum"),
        ({"name": "Frist", "type": "integer", "computed": "Eingang + 14"}, "ergibt aber ein Datum"),
        (
            {"name": "Frist", "type": "date", "computed": "Eingang + 1", "required": True},
            "Pflichtfeld",
        ),
        ({"name": "Summe", "type": "decimal", "computed": "Netto * Abteilung"}, "Zahlen"),
    ]
    for definition, message in cases:
        with pytest.raises(ExpressionError, match=message) as error:
            check_definitions(_defs(definition))
        assert repr(definition["name"]) in str(error.value)


def test_cycles_are_refused_and_chains_computed_in_order():
    with pytest.raises(ExpressionError, match="Kreis"):
        check_definitions(
            _defs(
                {"name": "A", "type": "decimal", "computed": "B + 1"},
                {"name": "B", "type": "decimal", "computed": "A + 1"},
            )
        )
    defs = _defs(
        {"name": "Brutto", "type": "decimal", "computed": "Netto + Steuer"},
        {"name": "Steuer", "type": "decimal", "computed": "round(Netto * 0.19, 2)"},
        {"name": "Frist", "type": "date", "computed": "Eingang + 14"},
        {"name": "Zeichen", "type": "string", "computed": 'Abteilung + "-" + Brutto'},
        {"name": "Tage", "type": "integer", "computed": "Netto / 3"},
    )
    check_definitions(defs)
    assert computed_names(defs) == ["Brutto", "Steuer", "Frist", "Zeichen", "Tage"]
    result = compute(
        defs, {"Netto": 100, "Abteilung": "IT", "Eingang": "2026-12-20", "Brutto": 1}
    )  # a value sent for a computed field is replaced
    assert result["Steuer"] == 19.0 and result["Brutto"] == 119.0
    assert result["Frist"] == "2027-01-03"  # stored as ISO text
    assert result["Zeichen"] == "IT-119"
    assert result["Tage"] == 33  # integer attribute: rounded
    emptied = compute(defs, {"Abteilung": "IT", "Frist": "2020-01-01"})
    assert "Frist" not in emptied and "Brutto" not in emptied
    assert compute([{"name": "x"}], {"x": 1}) == {"x": 1}
