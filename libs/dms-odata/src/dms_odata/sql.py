"""Compiles a resolved `$filter`/`$orderby` tree (see `query`) into
SQLAlchemy for the service that owns the rows (P105-S34).

The owner passes its whitelist: `columns` maps the keys it accepts to
columns, and `attributes` is its JSON attribute column, addressed with keys
`attr:<name>`. Attribute values are stored loosely (`"200"` beside `238.0`),
so a typed attribute is read as text and cast only where the text is valid
for the type (`pg_input_is_valid`, PostgreSQL 16); other values count as
null. Names and values are bound parameters, never SQL text.

OData has two-valued logic: a comparison with a null value is false, and
`not` of a false comparison is true. So `ne` compiles to `IS DISTINCT FROM`
and `not` to `IS NOT TRUE`; in a WHERE clause SQL's unknown already counts
as false."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Numeric,
    String,
    and_,
    case,
    cast,
    false,
    func,
    literal,
    null,
    or_,
    true,
)
from sqlalchemy.sql.elements import ColumnElement

from dms_odata.query import FilterError

ATTRIBUTE_PREFIX = "attr:"
_PG_TYPES = {
    "int": ("bigint", BigInteger),
    "decimal": ("numeric", Numeric),
    "bool": ("boolean", Boolean),
    "date": ("date", Date),
    "datetime": ("timestamptz", DateTime(timezone=True)),
}


def _value(node: dict, against: str | None = None):
    kind, raw = node["type"], node["lit"]
    if kind == "null" or raw is None:
        return None
    if kind == "decimal":
        return Decimal(raw)
    if kind == "date":
        value = date.fromisoformat(raw)
        if against == "datetime":
            return datetime.combine(value, time(0, 0), tzinfo=UTC)
        return value
    if kind == "datetime":
        value = datetime.fromisoformat(raw)
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.date() if against == "date" else value
    return raw


class Compiler:
    def __init__(
        self, columns: dict[str, ColumnElement], attributes: ColumnElement | None = None
    ) -> None:
        self.columns = columns
        self.attributes = attributes

    def ref(self, node: dict) -> ColumnElement:
        key = node["ref"]
        if key in self.columns:
            return self.columns[key]
        if self.attributes is not None and key.startswith(ATTRIBUTE_PREFIX):
            name = key[len(ATTRIBUTE_PREFIX) :]
            if not name or len(name) > 256:
                raise FilterError("Ungültiger Attributname")
            text = self.attributes.op("->>")(literal(name, String))
            kind = node["type"]
            if kind == "string":
                return text
            if kind not in _PG_TYPES:
                raise FilterError(f"Typ {kind} für Attribute nicht unterstützt")
            pg_name, sa_type = _PG_TYPES[kind]
            return case((func.pg_input_is_valid(text, pg_name), cast(text, sa_type)), else_=null())
        raise FilterError(f"Feld {key} ist hier nicht abfragbar")

    def operand(self, node: dict, against: str | None = None):
        if "lit" in node:
            value = _value(node, against)
            return null() if value is None else literal(value)
        if "ref" in node:
            return self.ref(node)
        if "fn" in node:
            return self.function(node)
        return self.predicate(node)

    def function(self, node: dict) -> ColumnElement:
        name, args = node["fn"], node["args"]
        if name in ("year", "month", "day", "date"):
            value = self.operand(args[0])
            if args[0].get("type") == "datetime":
                value = func.timezone("UTC", value)
            if name == "date":
                return cast(value, Date)
            return cast(func.extract(name, value), BigInteger)
        values = [self.operand(arg) for arg in args]
        if name == "contains":
            return func.strpos(values[0], values[1]) > 0
        if name == "startswith":
            return func.starts_with(values[0], values[1])
        if name == "endswith":
            return func.right(values[0], func.char_length(values[1])) == values[1]
        if name == "tolower":
            return func.lower(values[0])
        if name == "toupper":
            return func.upper(values[0])
        if name == "length":
            return func.char_length(values[0])
        raise FilterError(f"Unbekannte Funktion {name}")

    def _type_of(self, node: dict) -> str | None:
        return node.get("type") if ("ref" in node or "lit" in node) else None

    def predicate(self, node: dict) -> ColumnElement:
        if "ref" in node:
            return self.ref(node)
        if "lit" in node:
            return true() if node["lit"] else false()
        if "fn" in node:
            return self.function(node)
        op, args = node["op"], node["args"]
        if op == "and":
            return and_(*(self.predicate(arg) for arg in args))
        if op == "or":
            return or_(*(self.predicate(arg) for arg in args))
        if op == "not":
            return self.predicate(args[0]).is_not(true())
        if op == "in":
            left = self.operand(args[0])
            against = self._type_of(args[0])
            return left.in_([_value(value, against) for value in args[1]])
        left_node, right_node = args
        left = self.operand(left_node, self._type_of(right_node))
        right = self.operand(right_node, self._type_of(left_node))
        left_null = left_node.get("type") == "null"
        right_null = right_node.get("type") == "null"
        if op == "eq":
            if left_null or right_null:
                return (right if left_null else left).is_(None)
            return left == right
        if op == "ne":
            if left_null or right_null:
                return (right if left_null else left).is_not(None)
            return left.is_distinct_from(right)
        comparisons = {
            "gt": left.__gt__,
            "ge": left.__ge__,
            "lt": left.__lt__,
            "le": left.__le__,
        }
        if op not in comparisons:
            raise FilterError(f"Unbekannter Operator {op}")
        return comparisons[op](right)


def compile_filter(
    tree: dict, columns: dict[str, ColumnElement], attributes: ColumnElement | None = None
) -> ColumnElement:
    return Compiler(columns, attributes).predicate(tree)


def compile_orderby(
    items: list[dict], columns: dict[str, ColumnElement], attributes: ColumnElement | None = None
) -> list:
    compiler = Compiler(columns, attributes)
    order = []
    for item in items:
        expression = compiler.ref(item)
        order.append(expression.desc() if item.get("desc") else expression.asc())
    return order


MAX_SCAN_ROWS = 2000


def scan(
    statement,
    *,
    tree: dict | None,
    orderby: list[dict],
    columns: dict[str, ColumnElement],
    attributes: ColumnElement | None,
    tiebreak: ColumnElement,
    offset: int,
    limit: int,
):
    """An owner's scan: its base `statement` (what may be shown at all, e.g.
    not deleted) narrowed by the filter, sorted with the id as the last key
    so pages are stable, from `offset`, one row more than `limit` so the
    caller knows whether more follow."""
    if limit < 1 or limit > MAX_SCAN_ROWS or offset < 0:
        raise FilterError(f"limit 1..{MAX_SCAN_ROWS}, offset >= 0")
    if tree is not None:
        statement = statement.where(compile_filter(tree, columns, attributes))
    order = compile_orderby(orderby, columns, attributes)
    return statement.order_by(*order, tiebreak.asc()).offset(offset).limit(limit + 1)
