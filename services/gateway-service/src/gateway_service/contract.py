"""The published API contract at the gateway (P105-S29, ADR 0287 Decision 2).

The contract is the file `scripts/api-contract.py build` writes from the
services' marked operations (`docs/api/og-doc-api.json`), copied into the
gateway image. Serving that file, rather than merging the services' live
documents, keeps it complete while a service is down and exactly the one the
release was checked against.

- `GET /api/openapi.json`: the contract, public.
- `GET /api/docs`: the reference as plain, accessible HTML rendered here - no
  script, nothing from a CDN.
- Deprecation (RFC 9745) and Sunset (RFC 8594) headers on responses of
  operations the contract marks deprecated."""

from __future__ import annotations

import html
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from email.utils import format_datetime
from pathlib import Path
from re import Pattern

from dms_common.api_contract import (
    DEPRECATED_SINCE_KEY,
    METHODS,
    STABILITY_KEY,
    SUNSET_KEY,
    path_matcher,
)

_REF = "#/components/schemas/"


@dataclass(frozen=True)
class Deprecation:
    method: str
    pattern: Pattern[str]
    anchor: str
    since: str | None
    sunset: str | None

    def headers(self) -> dict[str, str]:
        headers = {"Link": f'</api/docs#{self.anchor}>; rel="deprecation"'}
        if self.since:
            when = datetime.combine(date.fromisoformat(self.since), datetime.min.time(), UTC)
            headers["Deprecation"] = f"@{int(when.timestamp())}"
        else:
            headers["Deprecation"] = "true"
        if self.sunset:
            when = datetime.combine(date.fromisoformat(self.sunset), datetime.min.time(), UTC)
            headers["Sunset"] = format_datetime(when, usegmt=True)
        return headers


def load(path: str | Path) -> dict | None:
    p = Path(path)
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def _anchor(method: str, path: str) -> str:
    return f"{method}-{path}".replace("/", "-").replace("{", "").replace("}", "").strip("-")


def deprecations(contract: dict | None) -> list[Deprecation]:
    found = []
    for path, item in (contract or {}).get("paths", {}).items():
        for method in METHODS:
            op = item.get(method)
            if op and op.get("deprecated"):
                found.append(
                    Deprecation(
                        method=method.upper(),
                        pattern=path_matcher(path),
                        anchor=_anchor(method, path),
                        since=op.get(DEPRECATED_SINCE_KEY),
                        sunset=op.get(SUNSET_KEY),
                    )
                )
    return found


def deprecation_headers(found: list[Deprecation], method: str, path: str) -> dict[str, str]:
    for entry in found:
        if entry.method == method and entry.pattern.match(path):
            return entry.headers()
    return {}


# --- The HTML reference ---------------------------------------------------------


def _type(schema: dict | None) -> str:
    if not schema:
        return "beliebig"
    ref = schema.get("$ref")
    if ref and ref.startswith(_REF):
        name = ref[len(_REF) :]
        return f'<a href="#schema-{html.escape(name)}">{html.escape(name)}</a>'
    for key in ("anyOf", "oneOf"):
        if key in schema:
            return " oder ".join(_type(s) for s in schema[key])
    t = schema.get("type")
    if t == "array":
        return f"Liste von {_type(schema.get('items'))}"
    if t == "null":
        return "null"
    label = html.escape(str(t or "objekt"))
    if schema.get("format"):
        label += f" ({html.escape(schema['format'])})"
    if schema.get("enum"):
        label += ": " + ", ".join(html.escape(str(v)) for v in schema["enum"])
    return label


def _body_schema(body: dict | None) -> tuple[str, dict | None]:
    for media, content in ((body or {}).get("content") or {}).items():
        return media, content.get("schema")
    return "", None


def _param_row(param: dict) -> str:
    required = "ja" if param.get("required") else "nein"
    return (
        f"<tr><td><code>{html.escape(param['name'])}</code></td>"
        f"<td>{html.escape(param['in'])}</td><td>{_type(param.get('schema'))}</td>"
        f"<td>{required}</td></tr>"
    )


def _answer_item(status: object, response: dict) -> str:
    media, schema = _body_schema(response)
    text = f"<li><code>{html.escape(str(status))}</code> "
    text += html.escape(response.get("description", ""))
    if media:
        text += f": {_type(schema)}"
    return text + "</li>"


def render_docs(contract: dict | None) -> str:
    if contract is None:
        body = "<p>Der API-Vertrag ist in diesem Image nicht enthalten.</p>"
        return _page("OG Doc API", body)
    info = contract["info"]
    groups: dict[str, list[tuple[str, str, dict]]] = {}
    for path, item in contract["paths"].items():
        for method in METHODS:
            if method in item:
                op = item[method]
                groups.setdefault((op.get("tags") or ["allgemein"])[0], []).append(
                    (method, path, op)
                )
    toc = "".join(
        f'<li><a href="#tag-{html.escape(tag)}">{html.escape(tag)}</a> ({len(ops)})</li>'
        for tag, ops in sorted(groups.items())
    )
    parts = [
        f"<h1>{html.escape(info['title'])} {html.escape(info['version'])}</h1>",
        f"<p>{html.escape(info.get('description', ''))}</p>",
        '<p>Maschinenlesbar: <a href="/api/openapi.json">/api/openapi.json</a> (OpenAPI 3.1).</p>',
        f'<nav aria-label="Bereiche"><ul>{toc}<li><a href="#schemas">Schemas</a></li></ul></nav>',
    ]
    for tag, ops in sorted(groups.items()):
        parts.append(f'<section aria-labelledby="tag-{html.escape(tag)}">')
        parts.append(f'<h2 id="tag-{html.escape(tag)}">{html.escape(tag)}</h2>')
        for method, path, op in ops:
            anchor = _anchor(method, path)
            stability = op.get(STABILITY_KEY, "")
            parts.append(
                f'<h3 id="{anchor}"><code>{method.upper()} {html.escape(path)}</code></h3>'
            )
            meta = [f"Stabilität: <strong>{html.escape(stability)}</strong>"]
            if op.get("deprecated"):
                note = "abgekündigt"
                if op.get(DEPRECATED_SINCE_KEY):
                    note += f" seit {html.escape(op[DEPRECATED_SINCE_KEY])}"
                if op.get(SUNSET_KEY):
                    note += f", entfällt am {html.escape(op[SUNSET_KEY])}"
                meta.append(f"<strong>{note}</strong>")
            parts.append(f"<p>{' · '.join(meta)}</p>")
            if op.get("summary"):
                parts.append(f"<p>{html.escape(op['summary'])}</p>")
            if op.get("description"):
                parts.append(f"<p>{html.escape(op['description'])}</p>")
            params = op.get("parameters") or []
            if params:
                rows = "".join(_param_row(p) for p in params)
                parts.append(
                    _SCROLL_OPEN
                    + '<table><caption>Parameter</caption><thead><tr><th scope="col">Name</th>'
                    '<th scope="col">Ort</th><th scope="col">Typ</th><th scope="col">Pflicht</th>'
                    f"</tr></thead><tbody>{rows}</tbody></table></div>"
                )
            media, schema = _body_schema(op.get("requestBody"))
            if media:
                parts.append(f"<p>Anfrage ({html.escape(media)}): {_type(schema)}</p>")
            answers = "".join(
                _answer_item(status, r) for status, r in op.get("responses", {}).items()
            )
            parts.append(f"<p>Antworten:</p><ul>{answers}</ul>")
        parts.append("</section>")
    parts.append('<section aria-labelledby="schemas"><h2 id="schemas">Schemas</h2>')
    for name, schema in contract.get("components", {}).get("schemas", {}).items():
        parts.append(f'<h3 id="schema-{html.escape(name)}"><code>{html.escape(name)}</code></h3>')
        props = schema.get("properties") or {}
        required = set(schema.get("required") or [])
        if props:
            rows = "".join(
                f"<tr><td><code>{html.escape(prop)}</code></td><td>{_type(sub)}</td>"
                f"<td>{'ja' if prop in required else 'nein'}</td></tr>"
                for prop, sub in props.items()
            )
            parts.append(
                _SCROLL_OPEN
                + f"<table><caption>Felder von {html.escape(name)}</caption><thead><tr>"
                '<th scope="col">Feld</th><th scope="col">Typ</th><th scope="col">Pflicht</th>'
                f"</tr></thead><tbody>{rows}</tbody></table></div>"
            )
        else:
            parts.append(f"<p>{_type(schema)}</p>")
    parts.append("</section>")
    return _page(f"{info['title']} {info['version']}", "".join(parts))


# A wide table scrolls in its own box, reachable and named (WCAG 2.1.1, 1.4.10).
_SCROLL_OPEN = (
    '<div class="scroll" role="group" aria-label="Tabelle, waagerecht scrollbar" tabindex="0">'
)

_CSS = """
:root { color-scheme: light dark; }
body { font-family: system-ui, sans-serif; line-height: 1.5; margin: 0 auto; max-width: 70rem;
       padding: 1rem; color: CanvasText; background: Canvas; }
code, a, p, li, h1, h2, h3 { overflow-wrap: anywhere; }
.scroll { overflow-x: auto; margin: 0.5rem 0; }
.scroll:focus-visible { outline: 3px solid Highlight; outline-offset: 2px; }
table { border-collapse: collapse; }
th, td { border: 1px solid GrayText; padding: 0.25rem 0.5rem; text-align: left; }
a:focus-visible { outline: 3px solid Highlight; outline-offset: 2px; }
h3 { margin-top: 2rem; }
"""


def _page(title: str, body: str) -> str:
    return (
        f'<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{html.escape(title)}</title><style>{_CSS}</style></head>"
        f'<body><a href="#main">Zum Inhalt springen</a><main id="main">{body}</main></body></html>'
    )
