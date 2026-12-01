"""Mapping a legacy system onto OG Doc (P105-S3, ADR 0283 Decision 5).

A mapping is configuration of a run, saved for reuse so a test run and the
production run use the same one:

- **principals:** a legacy user or group → an OG Doc user (by user name or
  user id) or group (by name or id). With `pass_through_users`, a principal
  without an entry is taken as the OG Doc user of the same name: the usual
  case when both systems read the same directory. User names are turned
  into user ids through the user directory; without access to it
  (`service-user-lookup`), a user entry must give the user id.
- **rights:** a legacy right → an OG Doc role, assigned on the folder or
  document. Defaults: read → „Lesen", write → „Bearbeiten", delete and
  full → „Vollzugriff" (roles permission-service seeds).
- **types:** rules that set the object type, by the legacy type's value or
  by a path pattern, first match wins.
- **attributes:** a legacy field → an attribute, with a conversion (date
  formats, Ja/Nein, lists, numbers, code tables). `attribute: null` drops a
  field.

An unmapped principal doesn't stop the run: its rights are not granted and
the report lists it. Values that fail a conversion make the item invalid
before anything is written."""

from __future__ import annotations

import re
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from import_service.items import Item

DEFAULT_RIGHTS = {
    "read": "Lesen",
    "write": "Bearbeiten",
    "delete": "Vollzugriff",
    "full": "Vollzugriff",
}
# Words legacy systems and spreadsheets use for the four rights.
_RIGHT_WORDS = {
    "read": {"read", "r", "lesen", "leserecht", "view", "reader", "anzeigen", "cmis:read"},
    "write": {
        "write",
        "w",
        "schreiben",
        "ändern",
        "aendern",
        "bearbeiten",
        "edit",
        "modify",
        "cmis:write",
    },
    "delete": {"delete", "d", "löschen", "loeschen", "remove"},
    "full": {
        "full",
        "f",
        "vollzugriff",
        "voll",
        "all",
        "admin",
        "owner",
        "fullcontrol",
        "cmis:all",
    },
}
_TRUE = {"true", "ja", "yes", "1", "wahr", "x", "j", "y"}
_FALSE = {"false", "nein", "no", "0", "falsch", "n", ""}
_GERMAN_NUMBER = re.compile(r"-?\d{1,3}(\.\d{3})+(,\d+)?|-?\d+,\d+")


class PrincipalTarget(BaseModel):
    type: str = Field(pattern="^(user|group)$")
    # A user's user name or id, or a group's id; a group may be named instead.
    id: str | None = Field(default=None, max_length=256)
    name: str | None = Field(default=None, max_length=256)


class TypeRule(BaseModel):
    # The legacy type's value (case-insensitive) or a path pattern (`*`, `**`
    # and `?` as in a shell; matched against the document's path).
    source: str | None = Field(default=None, max_length=256)
    path: str | None = Field(default=None, max_length=1024)
    object_type: str = Field(min_length=1, max_length=256)


class AttributeRule(BaseModel):
    # The OG Doc attribute; `None` drops the legacy field.
    attribute: str | None = Field(default=None, max_length=256)
    convert: str | None = Field(default=None, pattern="^(date|bool|list|number|code|text)$")
    # `date`: a strptime format (`%d.%m.%Y`); default German or ISO.
    format: str | None = Field(default=None, max_length=64)
    # `list`: the separator; default `;`.
    separator: str = Field(default=";", min_length=1, max_length=8)
    # `code`: legacy code → value; an unknown code is a problem.
    codes: dict[str, str] = Field(default_factory=dict)


class MappingBody(BaseModel):
    principals: dict[str, PrincipalTarget] = Field(default_factory=dict)
    pass_through_users: bool = False
    rights: dict[str, str] = Field(default_factory=lambda: dict(DEFAULT_RIGHTS))
    types: list[TypeRule] = Field(default_factory=list)
    attributes: dict[str, AttributeRule] = Field(default_factory=dict)

    @field_validator("rights")
    @classmethod
    def _known_rights(cls, value: dict[str, str]) -> dict[str, str]:
        unknown = set(value) - set(DEFAULT_RIGHTS)
        if unknown:
            raise ValueError(
                f"Unbekannte Rechte {sorted(unknown)}; erlaubt: read/write/delete/full"
            )
        return {**DEFAULT_RIGHTS, **value}

    @field_validator("types")
    @classmethod
    def _one_matcher(cls, value: list[TypeRule]) -> list[TypeRule]:
        for rule in value:
            if bool(rule.source) == bool(rule.path):
                raise ValueError("Eine Typregel braucht genau eins von 'source' und 'path'")
        return value


def normalize_right(word: str) -> str | None:
    lowered = word.strip().casefold().replace(" ", "")
    for right, words in _RIGHT_WORDS.items():
        if lowered in words:
            return right
    return None


def _path_matches(pattern: str, path: str) -> bool:
    # `**` spans folders, `*` stays inside one.
    regex = re.escape(pattern.strip("/")).replace(r"\*\*", "\x00").replace(r"\*", "[^/]*")
    regex = regex.replace("\x00", ".*").replace(r"\?", "[^/]")
    return re.fullmatch(regex, path) is not None


def object_type_for(item: Item, mapping: MappingBody) -> str | None:
    """The object type after the type rules, first match wins. A rule by
    value matches the item's object type or the legacy system's own type
    (xdomea `Typ`). Without a match the item keeps its object type; a legacy
    type alone never becomes one."""
    legacy = {(item.object_type or "").casefold(), (item.source_type or "").casefold()} - {""}
    for rule in mapping.types:
        if rule.source and rule.source.casefold() in legacy:
            return rule.object_type
        if rule.path and _path_matches(rule.path, item.path):
            return rule.object_type
    return item.object_type


def _convert(name: str, value: object, rule: AttributeRule, problems: list[str]) -> object:
    if value is None or not isinstance(value, str):
        return value
    text = value.strip()
    if rule.convert == "date":
        formats = [rule.format] if rule.format else ["%d.%m.%Y", "%d.%m.%y"]
        for pattern in formats:
            try:
                return datetime.strptime(text, pattern).date().isoformat()
            except ValueError:
                continue
        try:
            return datetime.fromisoformat(text).date().isoformat()
        except ValueError:
            problems.append(f"Feld {name!r}: kein Datum {text!r}")
            return None
    if rule.convert == "bool":
        lowered = text.casefold()
        if lowered in _TRUE:
            return True
        if lowered in _FALSE:
            return False
        problems.append(f"Feld {name!r}: {text!r} ist kein Ja/Nein")
        return None
    if rule.convert == "list":
        return [part.strip() for part in text.split(rule.separator) if part.strip()]
    if rule.convert == "number":
        # German `1.234,5` and `12,5` as well as `1234.5`.
        if _GERMAN_NUMBER.fullmatch(text):
            text = text.replace(".", "").replace(",", ".")
        try:
            number = float(text)
        except ValueError:
            problems.append(f"Feld {name!r}: {text!r} ist keine Zahl")
            return None
        return int(number) if re.fullmatch(r"-?\d+", text) else number
    if rule.convert == "code":
        if text in rule.codes:
            return rule.codes[text]
        problems.append(f"Feld {name!r}: Code {text!r} nicht in der Codetabelle")
        return None
    return text


def apply(item: Item, mapping: MappingBody, optional: set[str] | None = None) -> list[str]:
    """Applies the type and attribute rules to a document item in place;
    returns the problems. The names of attributes taken from legacy `fields`
    go into `optional`: the caller leaves them out where the object type has
    no such attribute, or where there is no type at all."""
    problems: list[str] = []
    item.object_type = object_type_for(item, mapping)
    converted: dict = {}
    for name, value in item.attributes.items():
        rule = mapping.attributes.get(name)
        if rule is None:
            converted[name] = value
            continue
        if rule.attribute is None:
            continue
        result = _convert(name, value, rule, problems)
        if result is not None:
            converted[rule.attribute] = result
    # Legacy metadata becomes an attribute only through a rule (P105-S4); an
    # attribute the source gives directly wins.
    for name, value in item.fields.items():
        rule = mapping.attributes.get(name)
        if rule is None or rule.attribute is None or rule.attribute in converted:
            continue
        result = _convert(name, value, rule, problems)
        if result is not None:
            converted[rule.attribute] = result
            if optional is not None:
                optional.add(rule.attribute)
    item.attributes = converted
    return problems


class Resolver:
    """Turns legacy rights into planned role assignments, against what OG Doc
    has: roles by name, groups by name or id, and (when the directory may be
    read) users by user name or id."""

    def __init__(
        self,
        mapping: MappingBody,
        *,
        roles: list[dict],
        groups: list[dict],
        users: dict[str, str] | None,
    ) -> None:
        self.mapping = mapping
        self._roles = {r["name"]: r["id"] for r in roles}
        self._groups: dict[str, str] = {}
        for group in groups:
            self._groups[str(group["id"])] = str(group["id"])
            self._groups.setdefault(str(group["name"]), str(group["id"]))
        # User name and user id → user id; `None`: the directory couldn't be
        # read, and explicit entries are taken as user ids unchecked.
        self._users = users

    def principal(self, name: str) -> tuple[str, str] | str:
        """(type, id), or why not."""
        target = self.mapping.principals.get(name)
        passed_through = target is None
        if target is None:
            if not self.mapping.pass_through_users:
                return "nicht zugeordnet"
            target = PrincipalTarget(type="user", id=name)
        if target.type == "group":
            key = target.id or target.name or ""
            group_id = self._groups.get(key)
            return ("group", group_id) if group_id else f"Gruppe {key!r} gibt es nicht"
        user = target.id or target.name or ""
        if self._users is None:
            if passed_through:
                return "Nutzerverzeichnis nicht lesbar (service-user-lookup fehlt)"
            return ("user", user)
        user_id = self._users.get(user) or self._users.get(user.casefold())
        if user_id is None:
            return f"Nutzer {user!r} gibt es nicht"
        return ("user", user_id)

    def plan(self, rights: list[dict]) -> list[dict]:
        """One entry per legacy right: `planned` with principal and role, or
        `unmapped` with the reason."""
        planned = []
        seen: set[tuple] = set()
        for entry in rights:
            source = {"principal": entry["principal"], "right": entry["right"]}
            right = normalize_right(entry["right"])
            if right is None:
                planned.append({**source, "status": "unmapped", "reason": "Recht unbekannt"})
                continue
            role_name = self.mapping.rights.get(right, DEFAULT_RIGHTS[right])
            role_id = self._roles.get(role_name)
            if role_id is None:
                planned.append(
                    {**source, "status": "unmapped", "reason": f"Rolle {role_name!r} gibt es nicht"}
                )
                continue
            principal = self.principal(entry["principal"])
            if isinstance(principal, str):
                planned.append({**source, "status": "unmapped", "reason": principal})
                continue
            key = (*principal, role_id)
            if key in seen:
                continue
            seen.add(key)
            planned.append(
                {
                    **source,
                    "status": "planned",
                    "principal_type": principal[0],
                    "principal_id": principal[1],
                    "role": role_name,
                    "role_id": role_id,
                }
            )
        return planned
