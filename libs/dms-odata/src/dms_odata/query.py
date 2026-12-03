"""`$filter` and `$orderby` of OData v4 (P105-S34), the subset ADR 0287
Decision 5 names: comparisons `eq ne gt ge lt le`, `and or not`, `in`,
parentheses, the string functions `contains startswith endswith tolower
toupper length` and the date functions `year month day date`.

The tree is plain JSON so it can travel to the service that owns the rows:

- literal: `{"lit": value, "type": t}` with t in string, int, decimal, bool,
  null, date, datetime (decimal as a string, dates in ISO form);
- property, as parsed: `{"prop": "Name"}`; after `resolve`:
  `{"ref": key, "type": t}`, where key is what the owner understands;
- operator: `{"op": "eq", "args": [...]}` (`and`/`or` take two or more,
  `not` one, `in` an operand and a list of literals);
- function: `{"fn": "contains", "args": [...]}`.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

COMPARISONS = ("eq", "ne", "gt", "ge", "lt", "le")
TYPES = ("string", "int", "decimal", "bool", "date", "datetime")
NUMERIC = ("int", "decimal")
# name -> (argument types, result type); "temporal" is date or datetime.
FUNCTIONS: dict[str, tuple[tuple[str, ...], str]] = {
    "contains": (("string", "string"), "bool"),
    "startswith": (("string", "string"), "bool"),
    "endswith": (("string", "string"), "bool"),
    "tolower": (("string",), "string"),
    "toupper": (("string",), "string"),
    "length": (("string",), "int"),
    "year": (("temporal",), "int"),
    "month": (("temporal",), "int"),
    "day": (("temporal",), "int"),
    "date": (("datetime",), "date"),
}
MAX_LENGTH = 4000
MAX_DEPTH = 40
MAX_IN = 200


class FilterError(ValueError):
    """A query option the caller wrote wrong; the message says what."""


_TOKEN = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<string>'(?:[^']|'')*')
  | (?P<datetime>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,7})?)?(?:Z|[+-]\d{2}:\d{2}))
  | (?P<date>\d{4}-\d{2}-\d{2})
  | (?P<number>-?\d+(?:\.\d+)?)
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<punct>[(),])
    """,
    re.VERBOSE,
)


def _tokens(text: str) -> list[tuple[str, str]]:
    if len(text) > MAX_LENGTH:
        raise FilterError(f"Ausdruck länger als {MAX_LENGTH} Zeichen")
    tokens: list[tuple[str, str]] = []
    position = 0
    while position < len(text):
        match = _TOKEN.match(text, position)
        if match is None:
            raise FilterError(
                f"Unerwartetes Zeichen an Position {position + 1}: {text[position]!r}"
            )
        position = match.end()
        kind = match.lastgroup or ""
        if kind != "ws":
            tokens.append((kind, match.group()))
    return tokens


def _literal(kind: str, raw: str) -> dict:
    if kind == "string":
        return {"lit": raw[1:-1].replace("''", "'"), "type": "string"}
    if kind == "number":
        if "." in raw:
            return {"lit": raw, "type": "decimal"}
        return {"lit": int(raw), "type": "int"}
    if kind == "date":
        try:
            return {"lit": date.fromisoformat(raw).isoformat(), "type": "date"}
        except ValueError as exc:
            raise FilterError(f"Ungültiges Datum {raw}") from exc
    if kind == "datetime":
        try:
            value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise FilterError(f"Ungültiger Zeitpunkt {raw}") from exc
        return {"lit": value.isoformat(), "type": "datetime"}
    raise FilterError(f"Kein Wert: {raw}")


_KEYWORD_LITERALS = {
    "true": {"lit": True, "type": "bool"},
    "false": {"lit": False, "type": "bool"},
    "null": {"lit": None, "type": "null"},
}


class _Parser:
    def __init__(self, text: str) -> None:
        self.tokens = _tokens(text)
        self.index = 0
        self.depth = 0

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def peek_word(self) -> str | None:
        token = self.peek()
        return token[1] if token and token[0] == "name" else None

    def take(self) -> tuple[str, str]:
        token = self.peek()
        if token is None:
            raise FilterError("Ausdruck endet unerwartet")
        self.index += 1
        return token

    def expect(self, value: str) -> None:
        token = self.take()
        if token[1] != value:
            raise FilterError(f"Erwartet {value!r}, gefunden {token[1]!r}")

    def nested(self) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise FilterError("Ausdruck zu tief verschachtelt")

    # expr := and ('or' and)*
    def expression(self) -> dict:
        self.nested()
        args = [self.conjunction()]
        while self.peek_word() == "or":
            self.take()
            args.append(self.conjunction())
        self.depth -= 1
        return args[0] if len(args) == 1 else {"op": "or", "args": args}

    def conjunction(self) -> dict:
        args = [self.unary()]
        while self.peek_word() == "and":
            self.take()
            args.append(self.unary())
        return args[0] if len(args) == 1 else {"op": "and", "args": args}

    def unary(self) -> dict:
        if self.peek_word() == "not":
            self.take()
            self.nested()
            inner = self.unary()
            self.depth -= 1
            return {"op": "not", "args": [inner]}
        return self.comparison()

    def comparison(self) -> dict:
        left = self.operand()
        word = self.peek_word()
        if word in COMPARISONS:
            self.take()
            return {"op": word, "args": [left, self.operand()]}
        if word == "in":
            self.take()
            self.expect("(")
            values = [self.literal_only()]
            while self.peek() == ("punct", ","):
                self.take()
                values.append(self.literal_only())
            self.expect(")")
            if len(values) > MAX_IN:
                raise FilterError(f"Höchstens {MAX_IN} Werte in 'in'")
            return {"op": "in", "args": [left, values]}
        return left

    def literal_only(self) -> dict:
        kind, raw = self.take()
        if kind == "name" and raw in _KEYWORD_LITERALS:
            return dict(_KEYWORD_LITERALS[raw])
        return _literal(kind, raw)

    def operand(self) -> dict:
        kind, raw = self.take()
        if kind == "punct" and raw == "(":
            inner = self.expression()
            self.expect(")")
            return inner
        if kind == "name":
            if raw in _KEYWORD_LITERALS:
                return dict(_KEYWORD_LITERALS[raw])
            if self.peek() == ("punct", "("):
                if raw not in FUNCTIONS:
                    raise FilterError(f"Unbekannte Funktion {raw}")
                self.take()
                args = [self.expression()]
                while self.peek() == ("punct", ","):
                    self.take()
                    args.append(self.expression())
                self.expect(")")
                return {"fn": raw, "args": args}
            if raw in COMPARISONS or raw in ("and", "or", "not", "in"):
                raise FilterError(f"Unerwartetes {raw!r}")
            return {"prop": raw}
        if kind == "punct":
            raise FilterError(f"Unerwartetes {raw!r}")
        return _literal(kind, raw)


def parse_filter(text: str) -> dict:
    parser = _Parser(text)
    if not parser.tokens:
        raise FilterError("Leerer Ausdruck")
    tree = parser.expression()
    if parser.peek() is not None:
        raise FilterError(f"Unerwartetes {parser.peek()[1]!r}")  # type: ignore[index]
    return tree


def parse_orderby(text: str) -> list[dict]:
    """`Name desc, ErstelltAm` -> `[{"prop": "Name", "desc": True}, ...]`."""
    items = []
    for part in text.split(","):
        words = part.split()
        if not words or len(words) > 2 or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", words[0]):
            raise FilterError(f"Ungültige Sortierung {part.strip()!r}")
        direction = words[1].lower() if len(words) == 2 else "asc"
        if direction not in ("asc", "desc"):
            raise FilterError(f"Ungültige Richtung {words[1]!r}")
        items.append({"prop": words[0], "desc": direction == "desc"})
    if len(items) > 8:
        raise FilterError("Höchstens 8 Sortierfelder")
    return items


# --- Type checking and resolution ---------------------------------------------

Resolver = Callable[[str], tuple[str, str] | None]


def _compatible(left: str, right: str) -> bool:
    if "null" in (left, right) or left == right:
        return True
    if left in NUMERIC and right in NUMERIC:
        return True
    # A date literal against a timestamp means its start (00:00 UTC).
    return {left, right} == {"date", "datetime"}


def _check_literal(node: dict) -> None:
    if node["type"] == "decimal":
        try:
            Decimal(node["lit"])
        except InvalidOperation as exc:
            raise FilterError(f"Ungültige Zahl {node['lit']}") from exc


def resolve(tree: dict, resolver: Resolver) -> tuple[dict, str]:
    """Replaces every `{"prop"}` with `{"ref", "type"}` from `resolver`
    (name -> (key, type), None if unknown) and checks the types. Returns the
    new tree and its type."""
    if "lit" in tree:
        _check_literal(tree)
        return dict(tree), tree["type"]
    if "prop" in tree:
        found = resolver(tree["prop"])
        if found is None:
            raise FilterError(f"Unbekannte Eigenschaft {tree['prop']}")
        key, kind = found
        return {"ref": key, "type": kind}, kind
    if "fn" in tree:
        name = tree["fn"]
        wanted, result = FUNCTIONS[name]
        if len(tree["args"]) != len(wanted):
            raise FilterError(f"{name} erwartet {len(wanted)} Argument(e)")
        args = []
        for arg, expected in zip(tree["args"], wanted, strict=True):
            resolved, kind = resolve(arg, resolver)
            ok = kind in ("date", "datetime") if expected == "temporal" else kind == expected
            if not ok:
                raise FilterError(f"{name}: Argument vom Typ {kind} passt nicht")
            args.append(resolved)
        return {"fn": name, "args": args}, result
    op = tree["op"]
    if op in ("and", "or", "not"):
        args = []
        for arg in tree["args"]:
            resolved, kind = resolve(arg, resolver)
            if kind != "bool":
                raise FilterError(f"{op} braucht Wahrheitswerte, nicht {kind}")
            args.append(resolved)
        return {"op": op, "args": args}, "bool"
    if op == "in":
        left, kind = resolve(tree["args"][0], resolver)
        values = []
        for value in tree["args"][1]:
            _check_literal(value)
            if not _compatible(kind, value["type"]) or value["type"] == "null":
                raise FilterError(f"in: Wert vom Typ {value['type']} passt nicht zu {kind}")
            values.append(dict(value))
        return {"op": "in", "args": [left, values]}, "bool"
    left, left_kind = resolve(tree["args"][0], resolver)
    right, right_kind = resolve(tree["args"][1], resolver)
    if not _compatible(left_kind, right_kind):
        raise FilterError(f"{op}: {left_kind} und {right_kind} sind nicht vergleichbar")
    if op not in ("eq", "ne") and "null" in (left_kind, right_kind):
        raise FilterError(f"{op} mit null ist nicht möglich")
    if op not in ("eq", "ne") and "bool" in (left_kind, right_kind):
        raise FilterError(f"{op} mit Wahrheitswerten ist nicht möglich")
    return {"op": op, "args": [left, right]}, "bool"


def refs(tree: dict) -> set[str]:
    """The keys a resolved tree refers to."""
    if "ref" in tree:
        return {tree["ref"]}
    found: set[str] = set()
    for arg in tree.get("args", []):
        if isinstance(arg, list):
            continue
        found |= refs(arg)
    return found
