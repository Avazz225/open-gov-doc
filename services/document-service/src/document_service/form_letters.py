"""Form letters (P102-S5, ADR 0277): the fields a letter is filled with, the
series sources and the letter titles. rendering-service fills the template
itself; this module only puts the values together.

Fields of one letter, later ones win:
1. built-ins: `heute` (date), `ersteller` (who creates it);
2. the context's attributes flat (`{{ Aktenzeichen }}`), and the context as
   `kontext` (`kontext.name`, `kontext.id`, `kontext.attribute`, …);
3. for a series the record's fields flat, and the record as `eintrag`.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import UTC, datetime

SCOPES = ("case", "folder", "document")
SOURCES = ("single", "folder", "csv", "contacts")
OUTPUTS = ("pdf", "docx")
TEMPLATE_TYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.oasis.opendocument.text": "odt",
}
MAX_RECORDS = 1000
MAX_CSV_BYTES = 1024 * 1024
DERIVATION_TYPE = "form_letter"


class FormLetterError(ValueError):
    """A request that can't be served (422), worded for the user."""


def template_kind(content_type: str | None, filename: str | None) -> str | None:
    kind = TEMPLATE_TYPES.get(content_type or "")
    if kind:
        return kind
    lowered = (filename or "").lower()
    if lowered.endswith(".docx"):
        return "docx"
    if lowered.endswith(".odt"):
        return "odt"
    return None


# --- Context and records --------------------------------------------------------------


def context_from_document(document) -> dict:
    attributes = dict(document.attributes or {})
    return {
        "art": "Dokument",
        "id": document.id,
        "name": document.title,
        "titel": document.title,
        "kennzeichen": attributes.get("Kennzeichen") or "",
        "attribute": attributes,
    }


def context_from_folder(folder: dict) -> dict:
    attributes = dict(folder.get("attributes") or {})
    return {
        "art": "Ordner",
        "id": folder["id"],
        "name": folder.get("name") or "",
        "titel": folder.get("name") or "",
        "kennzeichen": attributes.get("Kennzeichen") or "",
        "attribute": attributes,
    }


def context_from_case(case: dict) -> dict:
    attributes = dict(case.get("attributes") or {})
    return {
        "art": "Vorgang",
        "id": case["id"],
        "name": case.get("name") or "",
        "titel": case.get("name") or "",
        "vorgangsnummer": case.get("vorgangsnummer") or "",
        "status": case.get("status") or "",
        "attribute": attributes,
    }


def base_values(context: dict, *, creator_name: str, now: datetime | None = None) -> dict:
    moment = now or datetime.now(UTC)
    return {
        "heute": moment.date().isoformat(),
        "ersteller": creator_name,
        **context.get("attribute", {}),
        "kontext": context,
    }


def letter_values(base: dict, record: dict | None) -> dict:
    """An empty value of a record (an empty CSV cell) counts as missing: the
    preview names it, and a context attribute of the same name applies."""
    if not record:
        return dict(base)
    filled = {key: value for key, value in record.items() if value not in (None, "")}
    return {**base, **filled, "eintrag": filled}


# Data fields are capitalized like attributes and CSV columns (`{{ Name }}`);
# the helpers are lower case (`heute`, `ersteller`, `kontext`, `eintrag`). An
# object's own attributes win over its title.


def record_from_document(document) -> dict:
    return {
        "Id": document.id,
        "Titel": document.title,
        "Name": document.title,
        **dict(document.attributes or {}),
    }


def record_from_folder(folder: dict) -> dict:
    return {
        "Id": folder["id"],
        "Titel": folder.get("name") or "",
        "Name": folder.get("name") or "",
        **dict(folder.get("attributes") or {}),
    }


def record_from_contact(contact: dict) -> dict:
    return {
        "Name": contact.get("name") or "",
        "Email": contact.get("email") or "",
        "Telefon": contact.get("phone") or "",
        "Notiz": contact.get("note") or "",
    }


def parse_csv(text: str) -> list[dict]:
    """One record per row; the first row names the fields. `;`, `,` or a tab
    as separator, whichever the header uses."""
    if len(text.encode("utf-8")) > MAX_CSV_BYTES:
        raise FormLetterError("Die Liste ist zu groß (höchstens 1 MB)")
    text = text.lstrip("﻿")
    lines = text.splitlines()
    if not lines or not lines[0].strip():
        raise FormLetterError("Die Liste ist leer - die erste Zeile nennt die Felder")
    header = lines[0]
    delimiter = max((";", ",", "\t"), key=header.count)
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    fields = [f.strip() for f in reader.fieldnames or [] if f and f.strip()]
    if not fields:
        raise FormLetterError("Die erste Zeile der Liste nennt keine Felder")
    if len(set(fields)) != len(fields):
        raise FormLetterError("Ein Feldname kommt in der ersten Zeile doppelt vor")
    records = []
    for row in reader:
        record = {
            (key or "").strip(): (value or "").strip()
            for key, value in row.items()
            if key and key.strip()
        }
        if any(record.values()):
            records.append(record)
    if not records:
        raise FormLetterError("Die Liste enthält keine Zeilen unter der Kopfzeile")
    check_count(len(records))
    return records


def check_count(count: int) -> None:
    if count > MAX_RECORDS:
        raise FormLetterError(f"Höchstens {MAX_RECORDS} Briefe auf einmal ({count} angefragt)")
    if count == 0:
        raise FormLetterError("Für diese Serie gibt es keine Einträge")


# --- Titles --------------------------------------------------------------------------------

_TITLE_RE = re.compile(r"\{\{\s*([^{}|]+?)\s*\}\}")


def render_title(pattern: str, values: dict, *, fallback: str) -> str:
    """`{{ Feld }}` and `{{ eintrag.Feld }}` in a title, nothing more; an
    empty result falls back to the template's name."""

    def lookup(match: re.Match) -> str:
        value: object = values
        for part in match.group(1).split("."):
            value = value.get(part) if isinstance(value, dict) else None
        if value is None:
            return ""
        text = str(value)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            year, month, day = text.split("-")
            return f"{day}.{month}.{year}"
        return text

    title = re.sub(r"\s+", " ", _TITLE_RE.sub(lookup, pattern or "")).strip(" -–,")
    return (title or fallback)[:512]
