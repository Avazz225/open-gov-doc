"""CMIS QL parser and evaluator (P105-S32) - no services needed."""

import pytest
from cmis_connector import query as q
from cmis_connector.errors import CmisError


def test_parse_select_where_order():
    parsed = q.parse(
        "SELECT cmis:name, ogdoc:Betrag FROM ogdoc:12 WHERE ogdoc:Betrag >= 100 "
        "AND (cmis:name LIKE 'Antrag%' OR cmis:name IN ('a', 'b')) AND IN_TREE('f1') "
        "AND CONTAINS('Wintergarten') ORDER BY ogdoc:Betrag DESC, cmis:name"
    )
    assert parsed.columns == ["cmis:name", "ogdoc:Betrag"] and parsed.type_id == "ogdoc:12"
    assert parsed.order_by == [("ogdoc:Betrag", True), ("cmis:name", False)]
    parts = q.top_level(parsed.where)
    assert any(isinstance(p, q.Contains) and p.text == "Wintergarten" for p in parts)
    assert q.properties_used(parsed.where) == {"ogdoc:Betrag", "cmis:name"}


def test_evaluate():
    parsed = q.parse(
        "SELECT * FROM cmis:document WHERE cmis:name LIKE 'Bau\\_%' AND NOT cmis:createdBy = 'x' "
        "AND cmis:creationDate > TIMESTAMP '2026-01-01T00:00:00Z' AND ogdoc:Frist IS NULL"
    )
    row = {"cmis:name": "Bau_antrag", "cmis:createdBy": "anna", "cmis:creationDate": 1798761600000}
    assert q.evaluate(parsed.where, row, lambda f, t: True)
    assert not q.evaluate(parsed.where, {**row, "cmis:name": "Bauantrag"}, lambda f, t: True)
    in_folder = q.parse("SELECT * FROM cmis:document WHERE IN_FOLDER('a') OR cmis:name = 'x'")
    assert q.evaluate(in_folder.where, {"cmis:name": "y"}, lambda f, t: f == "a" and not t)


def test_sort_rows_missing_last():
    rows = [{"n": 2}, {"n": None}, {"n": 1}]
    assert [r["n"] for r in q.sort_rows(rows, [("n", False)])] == [1, 2, None]
    assert [r["n"] for r in q.sort_rows(rows, [("n", True)])] == [2, 1, None]


@pytest.mark.parametrize(
    "statement,exception",
    [
        ("SELECT * FROM a JOIN b", "notSupported"),
        ("SELECT SCORE() FROM cmis:document", "notSupported"),
        ("SELECT * FROM cmis:document d", "notSupported"),
        ("SELECT * FROM cmis:document WHERE CONTAINS('a') OR cmis:name = 'b'", "invalidArgument"),
        ("SELECT * FROM cmis:document WHERE CONTAINS('a') AND CONTAINS('b')", "invalidArgument"),
        ("SELECT * FROM cmis:document WHERE NOT CONTAINS('a')", "invalidArgument"),
        ("SELECT * FROM cmis:document WHERE cmis:name ==", "invalidArgument"),
        ("SELECT * FROM cmis:document WHERE 'x' = ANY ogdoc:Tags", "invalidArgument"),
        ("SELEC * FROM x", "invalidArgument"),
        ("SELECT * FROM cmis:document WHERE cmis:name = 'unterminated", "invalidArgument"),
    ],
)
def test_rejected(statement, exception):
    with pytest.raises(CmisError) as raised:
        q.parse(statement)
    assert raised.value.exception == exception
