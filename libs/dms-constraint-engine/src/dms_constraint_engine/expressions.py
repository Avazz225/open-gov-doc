"""Computed attributes (P102-S4, ADR 0276): a small expression language for
attribute values that follow from others - a deadline from a date, a reference
composed of fields, a gross amount from a net one.

The language is parsed and evaluated here, never handed to Python's `eval`:
an expression can only read the object's own attribute values and call the
functions listed in `FUNCTIONS`. It has no loops, no assignments and no access
to anything outside the values it is given.

Syntax:
- field names as they are (`Eingangsdatum`) or in braces for any other name
  (`{Datum des Eingangs}`);
- numbers (`14`, `1.19`), texts in double or single quotes, `true`, `false`;
- `+ - * /`, comparisons `== != < <= > >=`, `and`, `or`, `not`, brackets;
- function calls, e.g. `add_days(Eingangsdatum, 14)`.

Values are numbers, texts, dates, booleans or empty (`None`):
- `+` adds numbers, adds days to a date (`Datum + 14`) and joins texts (as
  soon as one side is a text);
- `-` subtracts numbers, days from a date, or two dates (days between);
- an empty input makes an arithmetic result empty, so a deadline stays empty
  until its date is entered; `coalesce`, `if`, `empty` and `concat` treat
  empty values on purpose.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

MAX_LENGTH = 500
MAX_DEPTH = 32

# Types used by the definition-time check; "any" where it can't be known.
NUMBER, TEXT, DATE, BOOLEAN, ANY = "number", "text", "date", "boolean", "any"

# Attribute type -> expression type of its value.
ATTRIBUTE_TYPES = {
    "string": TEXT,
    "integer": NUMBER,
    "decimal": NUMBER,
    "date": DATE,
    "boolean": BOOLEAN,
    "reference": TEXT,
    # P108-S2: the stored key; a multiple choice is a list (ANY, below).
    "choice": TEXT,
    # P108-S5: a contact id.
    "contact": TEXT,
}


class ExpressionError(ValueError):
    """A syntax or type error, worded for the admin who wrote the expression."""


# --- Tokens ----------------------------------------------------------------------

_TOKEN_RE = re.compile(
    r"""
    (?P<space>\s+)
  | (?P<number>\d+(?:\.\d+)?)
  | (?P<string>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
  | (?P<braced>\{[^{}]+\})
  | (?P<name>[A-Za-zÄÖÜäöüß_][\wÄÖÜäöüß]*)
  | (?P<op>==|!=|<=|>=|[-+*/(),<>])
    """,
    re.VERBOSE,
)


@dataclass
class Token:
    kind: str
    value: Any
    position: int


def tokenize(source: str) -> list[Token]:
    if len(source) > MAX_LENGTH:
        raise ExpressionError(f"Ein Ausdruck hat höchstens {MAX_LENGTH} Zeichen")
    tokens: list[Token] = []
    position = 0
    while position < len(source):
        match = _TOKEN_RE.match(source, position)
        if match is None:
            raise ExpressionError(
                f"Unerwartetes Zeichen {source[position]!r} an Stelle {position + 1}"
            )
        kind = match.lastgroup
        text = match.group()
        if kind == "number":
            tokens.append(Token("number", float(text) if "." in text else int(text), position))
        elif kind == "string":
            body = text[1:-1]
            tokens.append(Token("string", re.sub(r"\\(.)", r"\1", body), position))
        elif kind == "braced":
            tokens.append(Token("field", text[1:-1].strip(), position))
        elif kind == "name":
            lowered = text.lower()
            if lowered in ("true", "false"):
                tokens.append(Token("bool", lowered == "true", position))
            elif lowered in ("and", "or", "not"):
                tokens.append(Token("op", lowered, position))
            else:
                tokens.append(Token("name", text, position))
        elif kind == "op":
            tokens.append(Token("op", text, position))
        position = match.end()
    tokens.append(Token("end", None, len(source)))
    return tokens


# --- Syntax tree -------------------------------------------------------------------


@dataclass
class Literal:
    value: Any


@dataclass
class Field:
    name: str


@dataclass
class Unary:
    op: str
    operand: Any


@dataclass
class Binary:
    op: str
    left: Any
    right: Any


@dataclass
class Call:
    name: str
    args: list


class _Parser:
    """Recursive descent, lowest precedence first: or, and, not, comparison,
    + -, * /, unary minus, primary."""

    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.index = 0
        self.depth = 0

    def peek(self) -> Token:
        return self.tokens[self.index]

    def take(self) -> Token:
        token = self.tokens[self.index]
        self.index += 1
        return token

    def expect(self, value: str) -> None:
        token = self.take()
        if token.kind != "op" or token.value != value:
            raise ExpressionError(f"{value!r} erwartet an Stelle {token.position + 1}")

    def at(self, *values: str) -> bool:
        token = self.peek()
        return token.kind == "op" and token.value in values

    def nested(self, parse):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise ExpressionError("Der Ausdruck ist zu tief verschachtelt")
        try:
            return parse()
        finally:
            self.depth -= 1

    def parse(self):
        node = self.or_()
        token = self.peek()
        if token.kind != "end":
            raise ExpressionError(
                f"Unerwartet {self._describe(token)} an Stelle {token.position + 1}"
            )
        return node

    def or_(self):
        node = self.and_()
        while self.at("or"):
            self.take()
            node = Binary("or", node, self.and_())
        return node

    def and_(self):
        node = self.not_()
        while self.at("and"):
            self.take()
            node = Binary("and", node, self.not_())
        return node

    def not_(self):
        if self.at("not"):
            self.take()
            return Unary("not", self.nested(self.not_))
        return self.comparison()

    def comparison(self):
        node = self.additive()
        if self.at("==", "!=", "<", "<=", ">", ">="):
            op = self.take().value
            node = Binary(op, node, self.additive())
        return node

    def additive(self):
        node = self.multiplicative()
        while self.at("+", "-"):
            op = self.take().value
            node = Binary(op, node, self.multiplicative())
        return node

    def multiplicative(self):
        node = self.unary()
        while self.at("*", "/"):
            op = self.take().value
            node = Binary(op, node, self.unary())
        return node

    def unary(self):
        if self.at("-"):
            self.take()
            return Unary("-", self.nested(self.unary))
        return self.primary()

    def primary(self):
        token = self.take()
        if token.kind in ("number", "string", "bool"):
            return Literal(token.value)
        if token.kind == "field":
            return Field(token.value)
        if token.kind == "name":
            if self.at("("):
                self.take()
                args = []
                if not self.at(")"):
                    args.append(self.nested(self.or_))
                    while self.at(","):
                        self.take()
                        args.append(self.nested(self.or_))
                self.expect(")")
                return Call(token.value.lower(), args)
            return Field(token.value)
        if token.kind == "op" and token.value == "(":
            node = self.nested(self.or_)
            self.expect(")")
            return node
        raise ExpressionError(f"Unerwartet {self._describe(token)} an Stelle {token.position + 1}")

    @staticmethod
    def _describe(token: Token) -> str:
        return "das Ende" if token.kind == "end" else repr(token.value)


def parse(source: str):
    if not source or not source.strip():
        raise ExpressionError("Der Ausdruck ist leer")
    return _Parser(tokenize(source)).parse()


def fields_of(node) -> set[str]:
    """The attribute names an expression reads."""
    if isinstance(node, Field):
        return {node.name}
    if isinstance(node, Unary):
        return fields_of(node.operand)
    if isinstance(node, Binary):
        return fields_of(node.left) | fields_of(node.right)
    if isinstance(node, Call):
        return set().union(*(fields_of(a) for a in node.args)) if node.args else set()
    return set()


# --- Values ------------------------------------------------------------------------


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _as_number(value: Any) -> float | int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            number = float(value)
        except ValueError:
            return None
        return int(number) if number.is_integer() and "." not in value else number
    return None


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "ja" if value else "nein"
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(round(value, 10))
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _add_months(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _format_date(day: date, pattern: str) -> str:
    return (
        pattern.replace("YYYY", f"{day.year:04d}")
        .replace("YY", f"{day.year % 100:02d}")
        .replace("MM", f"{day.month:02d}")
        .replace("DD", f"{day.day:02d}")
    )


def _number_arg(value):
    number = _as_number(value)
    if number is None:
        raise _Empty
    return number


def _date_arg(value):
    day = _as_date(value)
    if day is None:
        raise _Empty
    return day


class _Empty(Exception):
    """An empty or unusable input: the result is empty."""


def _present(value):
    if value is None or value == "":
        raise _Empty
    return value


def _round(value, digits=0):
    """Commercial rounding (half up), as for amounts: `round(10.5 * 1.19, 2)`
    is 12.50. The float noise (12.494999...) is smoothed first."""
    number = _number_arg(value)
    places = int(_number_arg(digits))
    exact = Decimal(repr(round(float(number), 10)))
    result = exact.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    return int(result) if places <= 0 else float(result)


# name -> (min args, max args or None, result type, implementation). Arguments
# arrive evaluated; an implementation raises `_Empty` for an empty input.
FUNCTIONS: dict[str, tuple[int, int | None, str, Any]] = {
    "add_days": (
        2,
        2,
        DATE,
        lambda d, n: date.fromordinal(_date_arg(d).toordinal() + int(_number_arg(n))),
    ),
    "add_months": (2, 2, DATE, lambda d, n: _add_months(_date_arg(d), int(_number_arg(n)))),
    "add_years": (2, 2, DATE, lambda d, n: _add_months(_date_arg(d), 12 * int(_number_arg(n)))),
    "days_between": (2, 2, NUMBER, lambda a, b: (_date_arg(b) - _date_arg(a)).days),
    "year": (1, 1, NUMBER, lambda d: _date_arg(d).year),
    "month": (1, 1, NUMBER, lambda d: _date_arg(d).month),
    "day": (1, 1, NUMBER, lambda d: _date_arg(d).day),
    "format_date": (2, 2, TEXT, lambda d, p: _format_date(_date_arg(d), _text(p))),
    "upper": (1, 1, TEXT, lambda s: _text(s).upper()),
    "lower": (1, 1, TEXT, lambda s: _text(s).lower()),
    "trim": (1, 1, TEXT, lambda s: _text(s).strip()),
    "left": (2, 2, TEXT, lambda s, n: _text(s)[: max(int(_number_arg(n)), 0)]),
    "right": (
        2,
        2,
        TEXT,
        lambda s, n: _text(s)[-int(_number_arg(n)) :] if int(_number_arg(n)) > 0 else "",
    ),
    "pad": (2, 2, TEXT, lambda x, n: _text(_present(x)).rjust(int(_number_arg(n)), "0")),
    "text": (1, 1, TEXT, _text),
    "concat": (1, None, TEXT, lambda *parts: "".join(_text(p) for p in parts)),
    "round": (1, 2, NUMBER, _round),
    "abs": (1, 1, NUMBER, lambda x: abs(_number_arg(x))),
    "min": (1, None, NUMBER, lambda *xs: min(_number_arg(x) for x in xs)),
    "max": (1, None, NUMBER, lambda *xs: max(_number_arg(x) for x in xs)),
    "empty": (1, 1, BOOLEAN, lambda x: x is None or x == ""),
    # `if` and `coalesce` evaluate lazily, see `_evaluate`.
    "if": (3, 3, ANY, None),
    "coalesce": (1, None, ANY, None),
}


def _field_value(name: str, values: dict[str, Any], types: dict[str, str]):
    """An attribute value typed by its attribute: a date attribute's ISO text
    becomes a date, a number attribute's text a number."""
    value = values.get(name)
    if value is None or value == "":
        return None
    kind = types.get(name, ANY)
    if kind == DATE:
        return _as_date(value)
    if kind == NUMBER:
        return _as_number(value)
    if kind == TEXT:
        return _text(value)
    return value


def _evaluate(node, values: dict[str, Any], types: dict[str, str]):
    if isinstance(node, Literal):
        return node.value
    if isinstance(node, Field):
        return _field_value(node.name, values, types)
    if isinstance(node, Unary):
        operand = _evaluate(node.operand, values, types)
        if node.op == "not":
            return None if operand is None else not bool(operand)
        number = _as_number(operand)
        return None if number is None else -number
    if isinstance(node, Call):
        if node.name == "if":
            condition = _evaluate(node.args[0], values, types)
            return _evaluate(node.args[1] if condition else node.args[2], values, types)
        if node.name == "coalesce":
            for arg in node.args:
                value = _evaluate(arg, values, types)
                if value is not None and value != "":
                    return value
            return None
        implementation = FUNCTIONS[node.name][3]
        args = [_evaluate(a, values, types) for a in node.args]
        try:
            return implementation(*args)
        except (_Empty, ValueError, OverflowError, TypeError):
            return None
    left = _evaluate(node.left, values, types)
    if node.op == "and":
        return bool(left) and bool(_evaluate(node.right, values, types))
    if node.op == "or":
        return bool(left) or bool(_evaluate(node.right, values, types))
    return _binary(node.op, left, _evaluate(node.right, values, types))


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _binary(op: str, left, right):
    """Typed values in, so a date is a `date`, never ISO text."""
    if op in ("==", "!="):
        equal = left == right
        return equal if op == "==" else not equal
    if op == "+" and (isinstance(left, str) or isinstance(right, str)):
        if left is None and right is None:
            return None
        return _text(left) + _text(right)
    if left is None or right is None:
        return None
    if op in ("<", "<=", ">", ">="):
        if _is_number(left) and _is_number(right):
            a, b = left, right
        elif isinstance(left, date) and isinstance(right, date):
            a, b = left, right
        else:
            a, b = _text(left), _text(right)
        return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]
    if op == "+":
        if isinstance(left, date) and _is_number(right):
            return date.fromordinal(left.toordinal() + int(right))
        if _is_number(left) and isinstance(right, date):
            return date.fromordinal(right.toordinal() + int(left))
    if op == "-":
        if isinstance(left, date) and isinstance(right, date):
            return (left - right).days
        if isinstance(left, date) and _is_number(right):
            return date.fromordinal(left.toordinal() - int(right))
    if not (_is_number(left) and _is_number(right)):
        return None
    if op == "+":
        return left + right
    if op == "-":
        return left - right
    if op == "*":
        return left * right
    if right == 0:
        return None
    result = left / right
    return int(result) if isinstance(result, float) and result.is_integer() else result


def field_types_of(attribute_defs: list[dict]) -> dict[str, str]:
    return {
        d["name"]: ANY if d.get("multiple") else ATTRIBUTE_TYPES.get(d.get("type", "string"), ANY)
        for d in attribute_defs or []
        if d.get("name")
    }


def evaluate(source_or_node, values: dict[str, Any], types: dict[str, str] | None = None):
    """The value of an expression for these attribute values (typed by
    `types`, attribute name -> expression type), or None."""
    node = parse(source_or_node) if isinstance(source_or_node, str) else source_or_node
    try:
        return _evaluate(node, values, types or {})
    except (_Empty, TypeError, ValueError, OverflowError, RecursionError):
        return None


# --- Definition-time check -----------------------------------------------------------


def infer(node, field_types: dict[str, str]) -> str:
    """The result type, raising `ExpressionError` for an unknown field or
    function, a wrong argument count, or an obviously wrong type."""
    if isinstance(node, Literal):
        return (
            BOOLEAN
            if isinstance(node.value, bool)
            else TEXT
            if isinstance(node.value, str)
            else NUMBER
        )
    if isinstance(node, Field):
        if node.name not in field_types:
            raise ExpressionError(f"Unbekanntes Attribut {node.name!r}")
        return field_types[node.name]
    if isinstance(node, Unary):
        operand = infer(node.operand, field_types)
        if node.op == "-":
            _expect(operand, (NUMBER,), "Ein Minus vor einem Wert braucht eine Zahl")
            return NUMBER
        return BOOLEAN
    if isinstance(node, Call):
        if node.name not in FUNCTIONS:
            raise ExpressionError(
                f"Unbekannte Funktion {node.name!r} (erlaubt: {', '.join(sorted(FUNCTIONS))})"
            )
        low, high, result, _ = FUNCTIONS[node.name]
        if len(node.args) < low or (high is not None and len(node.args) > high):
            expected = str(low) if low == high else f"{low}–{high if high else '…'}"
            raise ExpressionError(
                f"{node.name}() braucht {expected} Argument(e), nicht {len(node.args)}"
            )
        types = [infer(a, field_types) for a in node.args]
        if node.name in (
            "add_days",
            "add_months",
            "add_years",
            "year",
            "month",
            "day",
            "format_date",
        ):
            _expect(types[0], (DATE,), f"{node.name}() braucht als erstes Argument ein Datum")
        if node.name in ("add_days", "add_months", "add_years", "left", "right", "pad"):
            _expect(types[1], (NUMBER,), f"{node.name}() braucht als zweites Argument eine Zahl")
        if node.name == "days_between":
            for t in types:
                _expect(t, (DATE,), "days_between() braucht zwei Daten")
        if node.name in ("round", "abs", "min", "max"):
            for t in types:
                _expect(t, (NUMBER,), f"{node.name}() braucht Zahlen")
        if node.name == "if":
            return types[1] if types[1] == types[2] else ANY
        if node.name == "coalesce":
            known = {t for t in types if t != ANY}
            return known.pop() if len(known) == 1 else ANY
        return result
    left = infer(node.left, field_types)
    right = infer(node.right, field_types)
    if node.op in ("and", "or", "==", "!=", "<", "<=", ">", ">="):
        return BOOLEAN
    if node.op == "+":
        if TEXT in (left, right):
            return TEXT
        if DATE in (left, right):
            if DATE in (left, right) and {left, right} <= {DATE, NUMBER, ANY} and left != right:
                return DATE
            if left == right == DATE:
                raise ExpressionError("Zwei Daten lassen sich nicht addieren")
            return ANY
        _expect(left, (NUMBER,), "+ braucht Zahlen, Texte oder ein Datum und eine Zahl")
        _expect(right, (NUMBER,), "+ braucht Zahlen, Texte oder ein Datum und eine Zahl")
        return NUMBER if ANY not in (left, right) else ANY
    if node.op == "-":
        if left == DATE and right == DATE:
            return NUMBER
        if left == DATE:
            _expect(
                right, (NUMBER,), "Von einem Datum lassen sich Tage (Zahl) oder ein Datum abziehen"
            )
            return DATE
        _expect(left, (NUMBER,), "- braucht Zahlen oder ein Datum")
        _expect(right, (NUMBER,), "- braucht Zahlen oder ein Datum")
        return NUMBER if ANY not in (left, right) else ANY
    _expect(left, (NUMBER,), f"{node.op} braucht Zahlen")
    _expect(right, (NUMBER,), f"{node.op} braucht Zahlen")
    return NUMBER


def _expect(actual: str, allowed: tuple[str, ...], message: str) -> None:
    if actual != ANY and actual not in allowed:
        raise ExpressionError(message)


# Which expression results an attribute type accepts.
_ACCEPTS = {
    TEXT: {TEXT, NUMBER, DATE, BOOLEAN, ANY},  # anything can be written as text
    NUMBER: {NUMBER, ANY},
    DATE: {DATE, ANY},
    BOOLEAN: {BOOLEAN, ANY},
}


def check_definitions(attribute_defs: list[dict]) -> None:
    """All computed attributes of an object type: syntax, known fields, types
    that fit the attribute, no cycles, never required. Raises
    `ExpressionError` naming the attribute."""
    field_types = field_types_of(attribute_defs)
    graph: dict[str, set[str]] = {}
    for definition in attribute_defs:
        source = definition.get("computed")
        if source is None:
            continue
        name = definition.get("name")
        if not isinstance(source, str):
            raise ExpressionError(f"Attribut {name!r}: der Ausdruck muss ein Text sein")
        if definition.get("required"):
            raise ExpressionError(
                f"Attribut {name!r}: ein berechnetes Attribut kann kein Pflichtfeld sein"
            )
        try:
            node = parse(source)
            result = infer(node, field_types)
        except ExpressionError as exc:
            raise ExpressionError(f"Attribut {name!r}: {exc}") from exc
        target = field_types.get(name, ANY)
        if target != ANY and result not in _ACCEPTS[target]:
            raise ExpressionError(
                f"Attribut {name!r} ist vom Typ {definition.get('type')!r}, "
                f"der Ausdruck ergibt aber {_TYPE_LABELS[result]}"
            )
        graph[name] = fields_of(node)
    order_computed(attribute_defs, graph)


_TYPE_LABELS = {NUMBER: "eine Zahl", TEXT: "einen Text", DATE: "ein Datum", BOOLEAN: "ja/nein"}


def order_computed(
    attribute_defs: list[dict], graph: dict[str, set[str]] | None = None
) -> list[str]:
    """Computed attribute names in an order where each comes after the
    computed attributes it reads. Raises `ExpressionError` on a cycle."""
    if graph is None:
        graph = {
            d["name"]: fields_of(parse(d["computed"]))
            for d in attribute_defs
            if d.get("computed") is not None
        }
    order: list[str] = []
    state: dict[str, str] = {}

    def visit(name: str, path: list[str]) -> None:
        if state.get(name) == "done":
            return
        if state.get(name) == "active":
            cycle = " → ".join([*path[path.index(name) :], name])
            raise ExpressionError(f"Berechnete Attribute hängen im Kreis voneinander ab: {cycle}")
        state[name] = "active"
        for dependency in sorted(graph[name]):
            if dependency in graph:
                visit(dependency, [*path, name])
        state[name] = "done"
        order.append(name)

    for name in graph:
        visit(name, [])
    return order


# --- Computing on save -----------------------------------------------------------------


def _coerce(value: Any, attribute_type: str):
    """The computed value in the attribute's stored form, or None."""
    if value is None:
        return None
    kind = ATTRIBUTE_TYPES.get(attribute_type, ANY)
    if kind == DATE:
        day = _as_date(value)
        return day.isoformat() if day else None
    if attribute_type == "integer":
        number = _as_number(value)
        return int(round(number)) if number is not None else None
    if kind == NUMBER:
        number = _as_number(value)
        return number if number is not None else None
    if kind == BOOLEAN:
        return value if isinstance(value, bool) else None
    return _text(value)


def compute(attribute_defs: list[dict], values: dict[str, Any]) -> dict[str, Any]:
    """`values` with every computed attribute set from its expression, in
    dependency order. A value sent for a computed attribute is replaced; an
    empty result removes the key. A broken definition (it was checked on
    save, so only data from before) leaves the attribute empty."""
    computed = [d for d in attribute_defs or [] if d.get("computed") is not None]
    if not computed:
        return dict(values)
    result = dict(values)
    types = field_types_of(attribute_defs)
    by_name = {d["name"]: d for d in computed}
    try:
        order = order_computed(computed)
    except ExpressionError:
        order = list(by_name)
    for name in order:
        definition = by_name[name]
        try:
            value = _coerce(
                evaluate(definition["computed"], result, types), definition.get("type", "string")
            )
        except ExpressionError:
            value = None
        if value is None or value == "":
            result.pop(name, None)
        else:
            result[name] = value
    return result


def computed_names(attribute_defs: list[dict]) -> list[str]:
    return [d["name"] for d in attribute_defs or [] if d.get("computed") is not None]
