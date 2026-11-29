"""Form letters (P102-S5, ADR 0277): a DOCX template with `{{ Feld }}`
placeholders filled with one record's values.

- **Placeholders:** `{{ Aktenzeichen }}`, `{{ Name | upper }}`, inline
  `{% if Betrag %}…{% endif %}`; `{%p if … %}` / `{%p endif %}` alone in a
  paragraph control whole paragraphs, `{%tr for p in Positionen %}` /
  `{%tr endfor %}` alone in a table row repeat rows.
- **Safe:** Jinja's sandbox, so a template can't reach Python objects;
  values are XML-escaped, a line break in a value becomes a Word line break.
- **Word splits text:** a placeholder typed in Word often ends up in several
  runs (spell checking, edits); the runs of each placeholder are merged first.
- **Dates:** an ISO date value (`2026-12-20`) prints as `20.12.2026`; the
  filters `datum` and `betrag` format explicitly.
- **ODT** templates are converted to DOCX by LibreOffice first (the caller
  does that), so there is one code path.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from xml.sax.saxutils import escape

from jinja2 import TemplateSyntaxError, Undefined, meta
from jinja2.sandbox import SandboxedEnvironment
from lxml import etree
from markupsafe import Markup

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

# The parts of a DOCX that carry text: body, headers, footers, footnotes.
_PART_RE = re.compile(r"^word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$")
_MARKER_RE = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", re.DOTALL)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_BREAK = '</w:t><w:br/><w:t xml:space="preserve">'
MAX_TEMPLATE_BYTES = 20 * 1024 * 1024


class FormLetterError(ValueError):
    """A template that can't be used, worded for the person who wrote it."""


# --- Values ----------------------------------------------------------------------------


def format_date(value) -> str:
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    text = "" if value is None else str(value)
    if _ISO_DATE_RE.match(text[:10]) and (len(text) == 10 or text[10] in "T "):
        try:
            return date.fromisoformat(text[:10]).strftime("%d.%m.%Y")
        except ValueError:
            return text
    return text


def format_amount(value, places: int = 2) -> str:
    """German amount: 1234.5 -> 1.234,50."""
    try:
        number = Decimal(str(value).replace(",", ".")) if value not in (None, "") else None
    except InvalidOperation:
        return "" if value is None else str(value)
    if number is None:
        return ""
    quantized = number.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    text = f"{quantized:,.{places}f}"
    return text.replace(",", "\u0000").replace(".", ",").replace("\u0000", ".")


@dataclass
class _Missing:
    names: set[str] = field(default_factory=set)


def _make_undefined(missing: _Missing):
    class RecordingUndefined(Undefined):
        """A field without a value prints empty and is noted, so the preview
        can say which fields had no value."""

        def __str__(self) -> str:
            if self._undefined_name:
                missing.names.add(self._undefined_name)
            return ""

        def __iter__(self):
            return iter(())

        def __bool__(self) -> bool:
            return False

        def __getattr__(self, name):
            if name.startswith("__"):
                raise AttributeError(name)
            return self

    return RecordingUndefined


def _finalize(value):
    if isinstance(value, Undefined):
        return str(value)
    if value is None:
        return ""
    if isinstance(value, bool):
        text = "ja" if value else "nein"
    elif isinstance(value, (date, datetime)) or isinstance(value, str):
        text = format_date(value)
    elif isinstance(value, float) and value.is_integer():
        text = str(int(value))
    else:
        text = str(value)
    return Markup(escape(text).replace("\n", _BREAK))


def _environment(missing: _Missing | None = None) -> SandboxedEnvironment:
    env = SandboxedEnvironment(
        undefined=_make_undefined(missing or _Missing()),
        finalize=_finalize,
        autoescape=False,
        keep_trailing_newline=True,
    )
    env.filters["datum"] = format_date
    env.filters["betrag"] = format_amount
    return env


# --- Preparing the XML -------------------------------------------------------------------


def _run_texts(paragraph) -> list[tuple[etree._Element, list[etree._Element]]]:
    runs = []
    for run in paragraph.iter(f"{{{W}}}r"):
        texts = run.findall("w:t", NS)
        if texts:
            runs.append((run, texts))
    return runs


def _merge_split_markers(paragraph) -> None:
    """Moves each placeholder that Word spread over several runs into the
    first of them, so the XML text holds it in one piece."""
    while True:
        runs = _run_texts(paragraph)
        texts = ["".join(t.text or "" for t in ts) for _, ts in runs]
        full = "".join(texts)
        bounds, position = [], 0
        for text in texts:
            bounds.append((position, position + len(text)))
            position += len(text)
        changed = False
        for match in _MARKER_RE.finditer(full):
            first = next(i for i, (a, b) in enumerate(bounds) if a <= match.start() < b)
            last = next(i for i, (a, b) in enumerate(bounds) if a < match.end() <= b)
            if first == last:
                continue
            # Run `first` takes everything up to the marker's end.
            texts[first] = (
                texts[first]
                + "".join(texts[first + 1 : last])
                + texts[last][: match.end() - bounds[last][0]]
            )
            for index in range(first + 1, last):
                texts[index] = ""
            texts[last] = texts[last][match.end() - bounds[last][0] :]
            for index in range(first, last + 1):
                run_texts = runs[index][1]
                run_texts[0].text = texts[index]
                run_texts[0].set(XML_SPACE, "preserve")
                for extra in run_texts[1:]:
                    extra.getparent().remove(extra)
            changed = True
            break  # positions changed: scan again
        if not changed:
            return


def _paragraph_text(paragraph) -> str:
    return "".join(t.text or "" for t in paragraph.iter(f"{{{W}}}t"))


def _lift_block_tags(root) -> None:
    """`{%p …%}` alone in a paragraph and `{%tr …%}` alone in a table row
    replace that paragraph/row by the plain tag, so a condition or loop
    covers whole paragraphs or rows."""
    for kind, tag in (("tr", f"{{{W}}}tr"), ("tc", f"{{{W}}}tc"), ("p", f"{{{W}}}p")):
        for element in list(root.iter(tag)):
            text = _paragraph_text(element).strip()
            match = re.fullmatch(r"\{%" + kind + r"\s+(.*?)\s*%\}", text, re.DOTALL)
            if match and element.getparent() is not None:
                marker = etree.Element("dmsblock")
                marker.text = match.group(1)
                element.getparent().replace(element, marker)


def _clean_marker(match: re.Match) -> str:
    """Inside a marker: XML entities and Word's typographic quotes back to
    what Jinja reads."""
    text = match.group(0)
    for entity, char in (
        ("&quot;", '"'),
        ("&apos;", "'"),
        ("&lt;", "<"),
        ("&gt;", ">"),
        ("&amp;", "&"),
    ):
        text = text.replace(entity, char)
    for curly, straight in (("„", '"'), ("“", '"'), ("”", '"'), ("‚", "'"), ("‘", "'"), ("’", "'")):
        text = text.replace(curly, straight)
    return text


def _prepare(xml: bytes) -> str:
    root = etree.fromstring(xml)
    for paragraph in root.iter(f"{{{W}}}p"):
        if "{" in _paragraph_text(paragraph):
            _merge_split_markers(paragraph)
    _lift_block_tags(root)
    text = etree.tostring(root, encoding="unicode")
    text = re.sub(
        r"<dmsblock>(.*?)</dmsblock>", lambda m: "{% " + m.group(1) + " %}", text, flags=re.DOTALL
    )
    return _MARKER_RE.sub(_clean_marker, text)


def _parts(template: bytes) -> dict[str, bytes]:
    if len(template) > MAX_TEMPLATE_BYTES:
        raise FormLetterError("Die Vorlage ist zu groß (höchstens 20 MB)")
    try:
        with zipfile.ZipFile(io.BytesIO(template)) as archive:
            return {name: archive.read(name) for name in archive.namelist()}
    except zipfile.BadZipFile as exc:
        raise FormLetterError("Die Vorlage ist keine DOCX-Datei") from exc


def _syntax_message(content: bytes, exc: TemplateSyntaxError) -> str:
    """Jinja reports the XML around a broken placeholder ("unexpected '/'");
    name the placeholder as the author typed it instead."""
    try:
        root = etree.fromstring(content)
    except etree.XMLSyntaxError:
        root = None
    if root is not None:
        for paragraph in root.iter(f"{{{W}}}p"):
            text = _paragraph_text(paragraph)
            for opener, closer in (("{{", "}}"), ("{%", "%}")):
                start = text.find(opener)
                while start != -1:
                    end = text.find(closer, start + 2)
                    if end == -1:
                        snippet = text[start : start + 40].strip()
                        return f"Ein Platzhalter ist nicht geschlossen: „{snippet}“"
                    start = text.find(opener, end + 2)
    return f"Platzhalterfehler in der Vorlage: {exc.message}"


# --- Public --------------------------------------------------------------------------------


def template_fields(template: bytes) -> list[str]:
    """The field names a template reads (top-level variables), sorted.
    Raises `FormLetterError` naming a syntax error."""
    env = _environment()
    names: set[str] = set()
    for name, content in _parts(template).items():
        if not _PART_RE.match(name):
            continue
        try:
            names |= meta.find_undeclared_variables(env.parse(_prepare(content)))
        except TemplateSyntaxError as exc:
            raise FormLetterError(_syntax_message(content, exc)) from exc
        except etree.XMLSyntaxError as exc:
            raise FormLetterError("Die Vorlage ist keine gültige DOCX-Datei") from exc
    return sorted(names)


@dataclass
class Rendered:
    docx: bytes
    missing: list[str]


def render(template: bytes, values: dict) -> Rendered:
    """The template filled with `values` (DOCX), and the fields that had no
    value."""
    missing = _Missing()
    env = _environment(missing)
    parts = _parts(template)
    output = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(template)) as source,
        zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for info in source.infolist():
            content = parts[info.filename]
            if _PART_RE.match(info.filename):
                try:
                    content = env.from_string(_prepare(content)).render(**values).encode("utf-8")
                except TemplateSyntaxError as exc:
                    raise FormLetterError(_syntax_message(parts[info.filename], exc)) from exc
                except Exception as exc:  # noqa: BLE001 - a template mistake, not a crash
                    raise FormLetterError(f"Die Vorlage ließ sich nicht füllen: {exc}") from exc
                try:
                    etree.fromstring(content)
                except etree.XMLSyntaxError as exc:
                    raise FormLetterError(
                        "Ein Block-Platzhalter ({%p …%} oder {%tr …%}) ist nicht geschlossen "
                        "oder steht nicht allein in seinem Absatz bzw. seiner Tabellenzeile"
                    ) from exc
            target.writestr(info, content)
    return Rendered(docx=output.getvalue(), missing=sorted(missing.names))
