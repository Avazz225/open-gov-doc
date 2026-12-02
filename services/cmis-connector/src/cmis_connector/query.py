"""CMIS QL, the subset Fachverfahren use (P105-S32, ADR 0287 Decision 3).

    SELECT * | prop [, prop ...] FROM type
    [WHERE condition] [ORDER BY prop [ASC|DESC] [, ...]]

Conditions: `=`, `<>`, `<`, `<=`, `>`, `>=`, `[NOT] LIKE` (`%`, `_`, `\\`
escapes), `[NOT] IN (...)`, `IS [NOT] NULL`, `IN_FOLDER('id')`,
`IN_TREE('id')`, `CONTAINS('text')`, `AND`, `OR`, `NOT`, parentheses.
Literals: 'strings' ('' escapes a quote), numbers, TRUE/FALSE,
TIMESTAMP 'ISO 8601'. Not supported (`notSupported`): JOIN, SCORE(),
multi-valued `ANY`, aliases.

CONTAINS appears at most once and only ANDed with the rest (2.1.14.2.4.4);
it goes to search-service as its full-text query. Everything else is
evaluated here on the candidate rows, so the result is exact; the candidates
come from search-service (documents) or the folder tree (folders)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

from cmis_connector.errors import CmisError

_KEYWORDS = {
    "SELECT", "FROM", "WHERE", "ORDER", "BY", "ASC", "DESC", "AND", "OR", "NOT", "LIKE", "IN",
    "IS", "NULL", "TRUE", "FALSE", "TIMESTAMP", "IN_FOLDER", "IN_TREE", "CONTAINS", "JOIN",
    "SCORE", "ANY", "AS",
}  # fmt: skip
_TOKEN = re.compile(
    r"\s*(?:(?P<string>'(?:[^']|'')*')|(?P<number>-?\d+(?:\.\d+)?)"
    r"|(?P<op><>|<=|>=|=|<|>|\(|\)|,|\*)|(?P<word>[A-Za-z_][A-Za-z0-9_:.]*))"
)


@dataclass
class Token:
    kind: str  # string, number, op, word, keyword
    value: str


def tokenize(statement: str) -> list[Token]:
    tokens: list[Token] = []
    position = 0
    text = statement.strip()
    while position < len(text):
        match = _TOKEN.match(text, position)
        if not match or match.end() == position:
            raise CmisError("invalidArgument", f"Unerwartetes Zeichen an Stelle {position + 1}")
        position = match.end()
        if match.group("string") is not None:
            tokens.append(Token("string", match.group("string")[1:-1].replace("''", "'")))
        elif match.group("number") is not None:
            tokens.append(Token("number", match.group("number")))
        elif match.group("op") is not None:
            tokens.append(Token("op", match.group("op")))
        else:
            word = match.group("word")
            if word.upper() in _KEYWORDS:
                tokens.append(Token("keyword", word.upper()))
            else:
                tokens.append(Token("word", word))
    return tokens


# --- AST ----------------------------------------------------------------------


@dataclass
class Compare:
    prop: str
    op: str
    value: object


@dataclass
class Like:
    prop: str
    pattern: str
    negated: bool = False


@dataclass
class InList:
    prop: str
    values: list
    negated: bool = False


@dataclass
class IsNull:
    prop: str
    negated: bool = False


@dataclass
class InFolder:
    folder_id: str
    tree: bool = False


@dataclass
class Contains:
    text: str


@dataclass
class Logical:
    op: str  # AND, OR
    parts: list


@dataclass
class Not:
    part: object


@dataclass
class Query:
    columns: list[str] | None  # None = *
    type_id: str
    where: object | None = None
    order_by: list[tuple[str, bool]] = field(default_factory=list)  # (prop, descending)


class _Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.i = 0

    def peek(self, offset: int = 0) -> Token | None:
        index = self.i + offset
        return self.tokens[index] if index < len(self.tokens) else None

    def take(self) -> Token:
        token = self.peek()
        if token is None:
            raise CmisError("invalidArgument", "Abfrage endet unerwartet")
        self.i += 1
        return token

    def expect_keyword(self, word: str) -> None:
        token = self.take()
        if token.kind != "keyword" or token.value != word:
            raise CmisError("invalidArgument", f"{word} erwartet, gefunden {token.value!r}")

    def expect_op(self, op: str) -> None:
        token = self.take()
        if token.kind != "op" or token.value != op:
            raise CmisError("invalidArgument", f"{op!r} erwartet, gefunden {token.value!r}")

    def at_keyword(self, *words: str) -> bool:
        token = self.peek()
        return token is not None and token.kind == "keyword" and token.value in words

    def identifier(self) -> str:
        token = self.take()
        if token.kind == "keyword" and token.value == "SCORE":
            raise CmisError("notSupported", "SCORE() wird nicht unterstützt")
        if token.kind != "word":
            raise CmisError("invalidArgument", f"Name erwartet, gefunden {token.value!r}")
        return token.value

    def parse(self) -> Query:
        self.expect_keyword("SELECT")
        columns: list[str] | None
        if self.peek() and self.peek().kind == "op" and self.peek().value == "*":
            self.take()
            columns = None
        else:
            columns = [self.identifier()]
            while self.peek() and self.peek().value == ",":
                self.take()
                columns.append(self.identifier())
        if self.at_keyword("AS"):
            raise CmisError("notSupported", "Aliasse werden nicht unterstützt")
        self.expect_keyword("FROM")
        type_name = self.identifier()
        if self.at_keyword("JOIN"):
            raise CmisError("notSupported", "JOIN wird nicht unterstützt")
        if self.at_keyword("AS") or (self.peek() and self.peek().kind == "word"):
            raise CmisError("notSupported", "Aliasse werden nicht unterstützt")
        where = None
        if self.at_keyword("WHERE"):
            self.take()
            where = self.condition()
        order_by: list[tuple[str, bool]] = []
        if self.at_keyword("ORDER"):
            self.take()
            self.expect_keyword("BY")
            while True:
                prop = self.identifier()
                descending = False
                if self.at_keyword("ASC", "DESC"):
                    descending = self.take().value == "DESC"
                order_by.append((prop, descending))
                if self.peek() and self.peek().value == ",":
                    self.take()
                    continue
                break
        if self.peek() is not None:
            raise CmisError("invalidArgument", f"Unerwartet am Ende: {self.peek().value!r}")
        return Query(columns, type_name, where, order_by)

    def condition(self):
        parts = [self.conjunction()]
        while self.at_keyword("OR"):
            self.take()
            parts.append(self.conjunction())
        return parts[0] if len(parts) == 1 else Logical("OR", parts)

    def conjunction(self):
        parts = [self.negation()]
        while self.at_keyword("AND"):
            self.take()
            parts.append(self.negation())
        return parts[0] if len(parts) == 1 else Logical("AND", parts)

    def negation(self):
        if self.at_keyword("NOT"):
            self.take()
            return Not(self.negation())
        return self.primary()

    def literal(self):
        token = self.take()
        if token.kind == "string":
            return token.value
        if token.kind == "number":
            return float(token.value) if "." in token.value else int(token.value)
        if token.kind == "keyword" and token.value in ("TRUE", "FALSE"):
            return token.value == "TRUE"
        if token.kind == "keyword" and token.value == "TIMESTAMP":
            raw = self.take()
            if raw.kind != "string":
                raise CmisError("invalidArgument", "TIMESTAMP braucht einen Text")
            try:
                when = datetime.fromisoformat(raw.value.replace("Z", "+00:00"))
            except ValueError as exc:
                raise CmisError("invalidArgument", f"Ungültiger Zeitpunkt {raw.value!r}") from exc
            if when.tzinfo is None:
                when = when.replace(tzinfo=UTC)
            return int(when.timestamp() * 1000)
        raise CmisError("invalidArgument", f"Wert erwartet, gefunden {token.value!r}")

    def string_argument(self) -> str:
        self.expect_op("(")
        token = self.take()
        if token.kind != "string":
            raise CmisError("invalidArgument", "Text in Anführungszeichen erwartet")
        self.expect_op(")")
        return token.value

    def primary(self):
        token = self.peek()
        if token is None:
            raise CmisError("invalidArgument", "Bedingung erwartet")
        if token.kind == "op" and token.value == "(":
            self.take()
            inner = self.condition()
            self.expect_op(")")
            return inner
        if token.kind == "keyword" and token.value in ("IN_FOLDER", "IN_TREE"):
            self.take()
            return InFolder(self.string_argument(), tree=token.value == "IN_TREE")
        if token.kind == "keyword" and token.value == "CONTAINS":
            self.take()
            return Contains(self.string_argument())
        if token.kind == "keyword" and token.value == "ANY":
            raise CmisError(
                "notSupported", "ANY (mehrwertige Eigenschaften) wird nicht unterstützt"
            )
        prop = self.identifier()
        if self.at_keyword("IS"):
            self.take()
            negated = False
            if self.at_keyword("NOT"):
                self.take()
                negated = True
            self.expect_keyword("NULL")
            return IsNull(prop, negated)
        negated = False
        if self.at_keyword("NOT"):
            self.take()
            negated = True
        if self.at_keyword("LIKE"):
            self.take()
            pattern = self.literal()
            if not isinstance(pattern, str):
                raise CmisError("invalidArgument", "LIKE braucht einen Text")
            return Like(prop, pattern, negated)
        if self.at_keyword("IN"):
            self.take()
            self.expect_op("(")
            values = [self.literal()]
            while self.peek() and self.peek().value == ",":
                self.take()
                values.append(self.literal())
            self.expect_op(")")
            return InList(prop, values, negated)
        if negated:
            raise CmisError("invalidArgument", "NOT nur vor LIKE oder IN")
        op = self.take()
        if op.kind != "op" or op.value not in ("=", "<>", "<", "<=", ">", ">="):
            raise CmisError("invalidArgument", f"Vergleich erwartet, gefunden {op.value!r}")
        return Compare(prop, op.value, self.literal())


def parse(statement: str) -> Query:
    query = _Parser(tokenize(statement)).parse()
    _check_contains(query.where, top=True)
    return query


def _check_contains(node, *, top: bool) -> int:
    """At most one CONTAINS, and only ANDed with the rest."""
    if isinstance(node, Contains):
        if not top:
            raise CmisError("invalidArgument", "CONTAINS darf nur mit AND verknüpft sein")
        return 1
    if isinstance(node, Logical):
        count = sum(_check_contains(p, top=top and node.op == "AND") for p in node.parts)
        if count > 1:
            raise CmisError("invalidArgument", "Nur ein CONTAINS je Abfrage")
        return count
    if isinstance(node, Not):
        return _check_contains(node.part, top=False)
    return 0


def top_level(node) -> list:
    """The ANDed parts of the condition (the whole thing if it isn't an AND)."""
    if node is None:
        return []
    if isinstance(node, Logical) and node.op == "AND":
        return node.parts
    return [node]


def properties_used(node) -> set[str]:
    if isinstance(node, Compare | Like | InList | IsNull):
        return {node.prop}
    if isinstance(node, Logical):
        return set().union(*(properties_used(p) for p in node.parts))
    if isinstance(node, Not):
        return properties_used(node.part)
    return set()


# --- Evaluation ---------------------------------------------------------------


def _like_regex(pattern: str) -> re.Pattern[str]:
    out = []
    escaped = False
    for char in pattern:
        if escaped:
            out.append(re.escape(char))
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "%":
            out.append(".*")
        elif char == "_":
            out.append(".")
        else:
            out.append(re.escape(char))
    return re.compile("^" + "".join(out) + "$", re.DOTALL)


def _compare(left, op: str, right) -> bool:
    if left is None:
        return False
    try:
        if op == "=":
            return left == right
        if op == "<>":
            return left != right
        if op == "<":
            return left < right
        if op == "<=":
            return left <= right
        if op == ">":
            return left > right
        return left >= right
    except TypeError:
        return False


def evaluate(node, row: dict, folder_test) -> bool:
    """`row` maps query names to CMIS values; `folder_test(folder_id, tree)`
    says whether the row lies in that folder (or its tree). CONTAINS was
    applied by search-service, so it is true here."""
    if node is None or isinstance(node, Contains):
        return True
    if isinstance(node, Logical):
        if node.op == "AND":
            return all(evaluate(p, row, folder_test) for p in node.parts)
        return any(evaluate(p, row, folder_test) for p in node.parts)
    if isinstance(node, Not):
        return not evaluate(node.part, row, folder_test)
    if isinstance(node, InFolder):
        return folder_test(node.folder_id, node.tree)
    if isinstance(node, IsNull):
        missing = row.get(node.prop) in (None, "")
        return not missing if node.negated else missing
    if isinstance(node, Compare):
        return _compare(row.get(node.prop), node.op, node.value)
    if isinstance(node, Like):
        value = row.get(node.prop)
        if value is None:
            return False
        matched = bool(_like_regex(node.pattern).match(str(value)))
        return not matched if node.negated else matched
    if isinstance(node, InList):
        value = row.get(node.prop)
        if value is None:
            return False
        found = value in node.values
        return not found if node.negated else found
    raise CmisError("runtime", f"Unbekannte Bedingung {node!r}")


def sort_rows(rows: list[dict], order_by: list[tuple[str, bool]]) -> list[dict]:
    """Stable multi-key sort; missing values sort last."""
    for prop, descending in reversed(order_by):
        present = [r for r in rows if r.get(prop) is not None]
        missing = [r for r in rows if r.get(prop) is None]
        present.sort(key=lambda r, p=prop: r[p], reverse=descending)
        rows = present + missing
    return rows
