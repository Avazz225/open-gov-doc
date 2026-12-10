"""vCard 3.0 and 4.0 (RFC 2426, RFC 6350) for contacts (P108-S4, ADR 0292).

Reading: one or many cards per file, folded lines, escaped text, `TYPE`
parameters in both spellings (`TYPE=work,voice` and `TYPE=WORK;TYPE=VOICE`).
The properties used are FN, N, ORG, TITLE, ROLE, EMAIL, TEL, ADR, URL, NOTE,
UID and KIND; others are ignored. Writing: vCard 4.0.

Standard library only; a card that can't be read is reported by its number.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_PHONE_KINDS = {"cell": "mobile", "fax": "fax"}


class VCardError(ValueError):
    pass


@dataclass
class ParsedCard:
    number: int
    values: dict = field(default_factory=dict)
    error: str | None = None


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw.strip():
            lines.append(raw)
    return lines


def _unescape(value: str) -> str:
    return re.sub(r"\\([\\,;nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), value)


def _split(value: str, separator: str) -> list[str]:
    """Split on an unescaped separator, then unescape each part."""
    parts, current, escaped = [], "", False
    for char in value:
        if escaped:
            current += "\\" + char
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == separator:
            parts.append(_unescape(current))
            current = ""
        else:
            current += char
    parts.append(_unescape(current))
    return parts


def _parse_line(line: str) -> tuple[str, dict[str, list[str]], str]:
    head, sep, value = line.partition(":")
    if not sep:
        raise VCardError(f"Zeile ohne Doppelpunkt: {line[:60]!r}")
    pieces = head.split(";")
    name = pieces[0].split(".")[-1].upper()  # drop a group prefix (item1.EMAIL)
    params: dict[str, list[str]] = {}
    for piece in pieces[1:]:
        key, eq, raw = piece.partition("=")
        if not eq:  # vCard 2.1 style bare type (`TEL;WORK`)
            key, raw = "TYPE", key
        values = [v.strip('"').lower() for v in raw.split(",") if v]
        params.setdefault(key.upper(), []).extend(values)
    return name, params, value


def _kind_of(params: dict[str, list[str]], default: str) -> str:
    types = set(params.get("TYPE", []))
    for wanted in ("work", "home"):
        if wanted in types:
            return wanted
    return default


def _card_values(lines: list[str]) -> dict:
    values: dict = {"addresses": [], "channels": []}
    organisation_kind = False
    for line in lines:
        name, params, raw = _parse_line(line)
        if name == "FN":
            values["display_name"] = _unescape(raw).strip()
        elif name == "N":
            parts = _split(raw, ";") + [""] * 5
            values["family_name"], values["given_name"] = parts[0].strip(), parts[1].strip()
            values["title"] = parts[3].strip()
        elif name == "ORG":
            values["organisation_name"] = _split(raw, ";")[0].strip()
            department = [p.strip() for p in _split(raw, ";")[1:] if p.strip()]
            if department:
                values["department"] = ", ".join(department)
        elif name == "TITLE":
            values["function"] = _unescape(raw).strip()
        elif name == "ROLE" and not values.get("function"):
            values["function"] = _unescape(raw).strip()
        elif name == "EMAIL":
            values["channels"].append(
                {"kind": "email", "value": _unescape(raw).strip(), "label": _kind_of(params, "")}
            )
        elif name == "TEL":
            types = set(params.get("TYPE", []))
            kind = next((_PHONE_KINDS[t] for t in types if t in _PHONE_KINDS), "phone")
            number = _unescape(raw).strip().removeprefix("tel:")
            values["channels"].append(
                {"kind": kind, "value": number, "label": _kind_of(params, "")}
            )
        elif name == "URL":
            values["channels"].append({"kind": "web", "value": _unescape(raw).strip(), "label": ""})
        elif name == "ADR":
            parts = [p.strip() for p in _split(raw, ";")] + [""] * 7
            post_box, extended, street, city, region, postal_code, country = parts[:7]
            values["addresses"].append(
                {
                    "kind": _kind_of(params, "postal"),
                    "post_box": post_box,
                    "addition": extended,
                    "street": street,
                    "house_number": "",
                    "city": city,
                    "district": region,
                    "postal_code": postal_code,
                    "country": country,
                }
            )
        elif name == "NOTE":
            values["note"] = _unescape(raw).strip()
        elif name == "UID":
            values["external_id"] = raw.strip()
        elif name in ("KIND", "X-ADDRESSBOOKSERVER-KIND"):
            organisation_kind = raw.strip().lower() in ("org", "organization", "group")
    has_person = bool(values.get("family_name") or values.get("given_name"))
    values["kind"] = "organisation" if organisation_kind or not has_person else "person"
    if values["kind"] == "organisation" and not values.get("organisation_name"):
        values["organisation_name"] = values.get("display_name", "")
    if not (values.get("display_name") or has_person or values.get("organisation_name")):
        raise VCardError("Karte ohne Namen (FN, N oder ORG)")
    return values


def parse(text: str, *, max_cards: int) -> list[ParsedCard]:
    """Every card of the text; a broken card carries its error."""
    cards: list[ParsedCard] = []
    current: list[str] | None = None
    for line in _unfold(text):
        upper = line.strip().upper()
        if upper == "BEGIN:VCARD":
            current = []
        elif upper == "END:VCARD":
            if current is not None:
                number = len(cards) + 1
                try:
                    cards.append(ParsedCard(number, _card_values(current)))
                except VCardError as exc:
                    cards.append(ParsedCard(number, error=str(exc)))
                if len(cards) > max_cards:
                    raise VCardError(f"Mehr als {max_cards} Karten")
            current = None
        elif current is not None:
            current.append(line)
    if not cards:
        raise VCardError("Keine vCard gefunden (BEGIN:VCARD … END:VCARD)")
    return cards


# --- writing ---------------------------------------------------------------------------


def _escape(value: str) -> str:
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace(",", "\\,")
        .replace(";", "\\;")
        .replace("\n", "\\n")
    )


def _fold(line: str) -> str:
    """Lines of at most 75 octets, continued with a space (RFC 6350 3.2)."""
    data = line.encode("utf-8")
    if len(data) <= 75:
        return line
    parts, start = [], 0
    while start < len(data):
        end = min(start + (75 if not parts else 74), len(data))
        while end < len(data) and (data[end] & 0xC0) == 0x80:
            end -= 1  # never split a UTF-8 sequence
        parts.append(data[start:end].decode("utf-8"))
        start = end
    return "\r\n ".join(parts)


def render(contact) -> str:
    lines = ["BEGIN:VCARD", "VERSION:4.0"]
    lines.append(f"UID:urn:uuid:{contact.id}")
    if contact.kind == "organisation":
        lines.append("KIND:org")
    lines.append("FN:" + _escape(contact.display_name))
    if contact.kind == "person":
        lines.append(
            "N:"
            + ";".join(
                _escape(v) for v in (contact.family_name, contact.given_name, "", contact.title, "")
            )
        )
    if contact.organisation_name or contact.department:
        org = [_escape(contact.organisation_name)]
        if contact.department:
            org.append(_escape(contact.department))
        lines.append("ORG:" + ";".join(org))
    if contact.function:
        lines.append("TITLE:" + _escape(contact.function))
    for channel in contact.channels or []:
        kind, value = channel.get("kind"), channel.get("value", "")
        label = channel.get("label") or ""
        type_param = f";TYPE={label}" if label in ("work", "home") else ""
        if kind == "email":
            lines.append(f"EMAIL{type_param}:{_escape(value)}")
        elif kind in ("phone", "mobile", "fax"):
            place = label if label in ("work", "home") else ""
            types = [t for t in (place, {"mobile": "cell", "fax": "fax"}.get(kind, "voice")) if t]
            lines.append(f"TEL;VALUE=uri;TYPE={','.join(types)}:tel:{value}")
        elif kind == "web":
            lines.append(f"URL:{value}")
    for address in contact.addresses or []:
        kind = address.get("kind")
        type_param = f";TYPE={kind}" if kind in ("work", "home") else ""
        street = " ".join(p for p in (address.get("street"), address.get("house_number")) if p)
        parts = [
            address.get("post_box", ""),
            address.get("addition", ""),
            street,
            address.get("city", ""),
            address.get("district", ""),
            address.get("postal_code", ""),
            address.get("country", ""),
        ]
        lines.append(f"ADR{type_param}:" + ";".join(_escape(p or "") for p in parts))
    if contact.note:
        lines.append("NOTE:" + _escape(contact.note))
    lines.append("END:VCARD")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"
