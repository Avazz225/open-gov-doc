"""OG Doc's published API contract (P105-S29, ADR 0287 Decision 2).

The services mark the operations other systems may rely on with
`openapi_extra=PUBLIC` (stable within a major version) or `BETA` (may change
with notice). Everything unmarked is internal. This module

- merges the marked operations of every service's OpenAPI document into one
  contract: paths as the gateway serves them (`/api/<service>/...`), the
  service as tag, schema names prefixed with the service so they can't
  collide, and only the schemas the kept operations reach;
- finds the breaking changes between two contracts (`breaking_changes`),
  for the release check in `scripts/api-contract.py`.

Standard library only; the gateway and the script share it."""

from __future__ import annotations

import copy
import re
from typing import Any

STABILITY_KEY = "x-stability"
PUBLIC: dict[str, Any] = {STABILITY_KEY: "public"}
BETA: dict[str, Any] = {STABILITY_KEY: "beta"}
TIERS = ("public", "beta")
METHODS = ("get", "put", "post", "delete", "patch", "head", "options")

# Deprecation (RFC 9745) and sunset (RFC 8594): an operation marked
# `deprecated: true` names when, and optionally when it goes away.
DEPRECATED_SINCE_KEY = "x-deprecated-since"
SUNSET_KEY = "x-sunset"

_REF = "#/components/schemas/"
# Headers a client sends anyway, not part of an operation's contract.
_TRANSPORT_HEADERS = {"user-agent", "accept", "accept-language"}


def deprecated(since: str, sunset: str | None = None, tier: str = "public") -> dict[str, Any]:
    """`openapi_extra` for a deprecated public operation: `since` and
    `sunset` as ISO dates. Use with `deprecated=True` on the route."""
    extra: dict[str, Any] = {STABILITY_KEY: tier, DEPRECATED_SINCE_KEY: since}
    if sunset:
        extra[SUNSET_KEY] = sunset
    return extra


def _schema_prefix(service: str) -> str:
    return "".join(part.capitalize() for part in re.split(r"[-_]", service)) + "."


def _rewrite_refs(node: Any, prefix: str, reached: set[str]) -> Any:
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            if key == "$ref" and isinstance(value, str) and value.startswith(_REF):
                name = value[len(_REF) :]
                reached.add(name)
                out[key] = f"{_REF}{prefix}{name}"
            else:
                out[key] = _rewrite_refs(value, prefix, reached)
        return out
    if isinstance(node, list):
        return [_rewrite_refs(item, prefix, reached) for item in node]
    return node


def merge(specs: dict[str, dict], *, version: str, title: str = "OG Doc API") -> dict:
    """One contract from the services' OpenAPI documents (`{service: spec}`),
    keeping only operations marked public or beta."""
    paths: dict[str, dict] = {}
    schemas: dict[str, dict] = {}
    for service in sorted(specs):
        spec = specs[service]
        prefix = _schema_prefix(service)
        service_schemas = spec.get("components", {}).get("schemas", {})
        reached: set[str] = set()
        for path, item in sorted(spec.get("paths", {}).items()):
            for method in METHODS:
                operation = item.get(method)
                if not operation or operation.get(STABILITY_KEY) not in TIERS:
                    continue
                op = _rewrite_refs(copy.deepcopy(operation), prefix, reached)
                # Docstrings are developers' notes, not part of the contract.
                op.pop("description", None)
                op["tags"] = [service]
                op["operationId"] = f"{service}.{operation.get('operationId', method + path)}"
                # Headers the gateway sets itself aren't the caller's to send, and
                # transport headers aren't part of the operation.
                op["parameters"] = [
                    p
                    for p in op.get("parameters", [])
                    if not (
                        p.get("in") == "header"
                        and (
                            p.get("name", "").lower().startswith("x-dms-")
                            or p.get("name", "").lower() in _TRANSPORT_HEADERS
                        )
                    )
                ]
                if not op["parameters"]:
                    del op["parameters"]
                paths.setdefault(f"/api/{service}{path}", {})[method] = op
        # Schemas the kept operations reach, transitively.
        pending = list(reached)
        seen: set[str] = set()
        while pending:
            name = pending.pop()
            if name in seen or name not in service_schemas:
                continue
            seen.add(name)
            more: set[str] = set()
            schema = _rewrite_refs(copy.deepcopy(service_schemas[name]), prefix, more)
            schema.pop("description", None)  # a model's docstring, see above
            schemas[prefix + name] = schema
            pending.extend(more - seen)
    return {
        "openapi": "3.1.0",
        "info": {
            "title": title,
            "version": version,
            "description": (
                "Die öffentliche Schnittstelle von OG Doc für Fachverfahren. Operationen mit "
                "x-stability public ändern sich innerhalb einer Hauptversion nicht "
                "inkompatibel; beta kann sich mit Ankündigung ändern. "
                "Siehe docs/api/stability.md."
            ),
        },
        "servers": [{"url": "/"}],
        "security": [{"bearer": []}],
        "paths": dict(sorted(paths.items())),
        "components": {
            "schemas": dict(sorted(schemas.items())),
            "securitySchemes": {
                "bearer": {
                    "type": "http",
                    "scheme": "bearer",
                    "bearerFormat": "JWT",
                    "description": (
                        "Token von Keycloak (Client Credentials einer Fachverfahren-Anbindung) "
                        "oder aus POST /api/auth-service/login."
                    ),
                }
            },
        },
    }


# --- Breaking changes -------------------------------------------------------


def _resolve(spec: dict, schema: Any, depth: int = 0) -> dict:
    if not isinstance(schema, dict) or depth > 20:
        return {}
    ref = schema.get("$ref")
    if isinstance(ref, str) and ref.startswith(_REF):
        return _resolve(spec, spec["components"]["schemas"].get(ref[len(_REF) :], {}), depth + 1)
    return schema


def _types(spec: dict, schema: Any) -> set[str]:
    """The JSON types a schema allows, `anyOf`/`oneOf` flattened."""
    s = _resolve(spec, schema)
    found: set[str] = set()
    for branch in s.get("anyOf", []) + s.get("oneOf", []):
        found |= _types(spec, branch)
    t = s.get("type")
    if isinstance(t, list):
        found |= set(t)
    elif isinstance(t, str):
        found.add(t)
    if not found and s:
        found.add("object" if "properties" in s else "any")
    return found


def _compare_schema(
    old_spec: dict, new_spec: dict, old: Any, new: Any, where: str, *, request: bool, depth: int = 0
) -> list[str]:
    if depth > 6:
        return []
    o, n = _resolve(old_spec, old), _resolve(new_spec, new)
    problems: list[str] = []
    old_types, new_types = _types(old_spec, o), _types(new_spec, n)
    if "any" not in old_types and "any" not in new_types:
        if request and not old_types <= new_types:
            problems.append(
                f"{where}: Typ eingeschränkt ({sorted(old_types)} -> {sorted(new_types)})"
            )
        if not request and not new_types <= old_types:
            problems.append(f"{where}: Typ erweitert ({sorted(old_types)} -> {sorted(new_types)})")
    old_props, new_props = o.get("properties", {}), n.get("properties", {})
    old_required, new_required = set(o.get("required", [])), set(n.get("required", []))
    if request:
        for name in sorted(new_required - old_required):
            problems.append(f"{where}: neues Pflichtfeld {name!r}")
        for name in sorted(set(old_props) - set(new_props)):
            # Pydantic ignores unknown fields; only a closed schema rejects them.
            if n.get("additionalProperties") is not False:
                continue
            problems.append(f"{where}: Feld {name!r} wird nicht mehr angenommen")
    else:
        for name in sorted(set(old_props) - set(new_props)):
            problems.append(f"{where}: Feld {name!r} entfernt")
        for name in sorted(old_required - new_required):
            if name in new_props:
                problems.append(f"{where}: Feld {name!r} nicht mehr immer vorhanden")
    for name in sorted(set(old_props) & set(new_props)):
        problems += _compare_schema(
            old_spec,
            new_spec,
            old_props[name],
            new_props[name],
            f"{where}.{name}",
            request=request,
            depth=depth + 1,
        )
    if "items" in o and "items" in n:
        problems += _compare_schema(
            old_spec,
            new_spec,
            o["items"],
            n["items"],
            f"{where}[]",
            request=request,
            depth=depth + 1,
        )
    return problems


def _json_schema(body: dict | None) -> Any:
    if not body:
        return None
    for media, content in (body.get("content") or {}).items():
        if "json" in media or "form" in media:
            return content.get("schema")
    return None


def breaking_changes(old: dict, new: dict) -> list[str]:
    """Incompatible changes to operations that were public in `old`: removed
    operations or parameters, new required parameters or fields, narrowed
    request types, removed or widened response fields. Beta operations may
    change; additions are fine."""
    problems: list[str] = []
    for path, item in old.get("paths", {}).items():
        for method in METHODS:
            op = item.get(method)
            if not op or op.get(STABILITY_KEY) != "public":
                continue
            label = f"{method.upper()} {path}"
            new_op = new.get("paths", {}).get(path, {}).get(method)
            if new_op is None:
                problems.append(f"{label}: entfernt")
                continue
            if new_op.get(STABILITY_KEY) != "public":
                problems.append(f"{label}: nicht mehr public")
            old_params = {(p["in"], p["name"]): p for p in op.get("parameters", [])}
            new_params = {(p["in"], p["name"]): p for p in new_op.get("parameters", [])}
            for key, param in old_params.items():
                if key not in new_params:
                    problems.append(f"{label}: Parameter {key[1]!r} ({key[0]}) entfernt")
                    continue
                problems += _compare_schema(
                    old,
                    new,
                    param.get("schema"),
                    new_params[key].get("schema"),
                    f"{label} Parameter {key[1]!r}",
                    request=True,
                )
            for key, param in new_params.items():
                if key not in old_params and param.get("required"):
                    problems.append(f"{label}: neuer Pflichtparameter {key[1]!r} ({key[0]})")
            old_body, new_body = (
                _json_schema(op.get("requestBody")),
                _json_schema(new_op.get("requestBody")),
            )
            if old_body is None and new_body is not None and new_op["requestBody"].get("required"):
                problems.append(f"{label}: Anfrage braucht jetzt einen Inhalt")
            elif old_body is not None and new_body is not None:
                problems += _compare_schema(
                    old, new, old_body, new_body, f"{label} Anfrage", request=True
                )
            for status, response in op.get("responses", {}).items():
                if not str(status).startswith("2"):
                    continue
                new_response = new_op.get("responses", {}).get(status)
                if new_response is None:
                    problems.append(f"{label}: Antwort {status} entfernt")
                    continue
                old_schema = _json_schema(response)
                new_schema = _json_schema(new_response)
                if old_schema is not None and new_schema is not None:
                    problems += _compare_schema(
                        old, new, old_schema, new_schema, f"{label} Antwort {status}", request=False
                    )
    return problems


def path_matcher(path_template: str) -> re.Pattern[str]:
    """A regex for a contract path such as `/api/document-service/documents/{document_id}`."""
    pattern = re.sub(r"\\{[^/]+\\}", "[^/]+", re.escape(path_template))
    return re.compile(f"^{pattern}$")
