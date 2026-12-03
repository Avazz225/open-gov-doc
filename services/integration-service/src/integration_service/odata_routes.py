"""OData v4 read endpoint at `/odata/` (P105-S34, ADR 0287 Decision 5).

- `/odata/`: the service document; `/odata/$metadata`: CSDL XML;
- `/odata/<Set>` with `$filter $select $orderby $top $skip $count $expand
  $skiptoken`, server-driven paging (`Prefer: odata.maxpagesize`);
- `/odata/<Set>/$count`, `/odata/<Set>('<id>')`,
  `/odata/Akten('<id>')/Dokumente`.

The caller is the gateway's `X-DMS-Principal` (a Bearer token, or HTTP
Basic exchanged by the gateway); every row is checked against its read
right. Read-only: other methods aren't routed."""

from __future__ import annotations

import re
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response

from integration_service.odata_model import entity, metadata_xml
from integration_service.odata_service import (
    ODataError,
    Options,
    encode_token,
    id_filter,
    parse_options,
)
from integration_service.settings import Settings

router = APIRouter()
settings = Settings()

ODATA_HEADERS = {"OData-Version": "4.0"}
JSON_TYPE = "application/json;odata.metadata=minimal"
_RESOURCE = re.compile(
    r"^(?P<set>[A-Za-z_][A-Za-z0-9_]*)"
    r"(?:\((?:'(?P<key>(?:[^']|'')*)'|(?P<bare>[^()']+))\))?"
    r"(?:/(?P<nav>[A-Za-z_][A-Za-z0-9_]*|\$count))?"
    r"(?:/(?P<navcount>\$count))?$"
)


def _error(exc: ODataError) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": exc.code, "message": exc.message}},
        status_code=exc.status,
        headers=ODATA_HEADERS,
    )


def _json(body: dict, extra: dict | None = None) -> JSONResponse:
    return JSONResponse(body, headers={**ODATA_HEADERS, **(extra or {})}, media_type=JSON_TYPE)


def _public() -> str:
    return settings.odata_public_url.rstrip("/")


def _page_size(prefer: str) -> tuple[int, str | None]:
    match = re.search(r"odata\.maxpagesize\s*=\s*(\d+)", prefer or "")
    if not match:
        return settings.odata_page_size, None
    size = max(1, min(int(match.group(1)), settings.odata_max_page_size))
    return size, f"odata.maxpagesize={size}"


def _principal(value: str) -> str:
    if not value:
        raise ODataError(401, "Anmeldung erforderlich")
    return value


def _next_link(resource: str, params: dict, state: dict | None) -> str | None:
    if state is None:
        return None
    kept = {k: v for k, v in params.items() if k not in ("$skip", "$top", "$skiptoken", "$count")}
    kept["$skiptoken"] = encode_token(state)
    return f"{_public()}/{resource}?{urlencode(kept, quote_via=quote, safe='')}"


@router.get("/odata", include_in_schema=False)
@router.get("/odata/", include_in_schema=False)
async def service_document(request: Request, x_dms_principal: str = Header(default="")):
    try:
        _principal(x_dms_principal)
        sets = await request.app.state.odata_backend.sets()
    except ODataError as exc:
        return _error(exc)
    return _json(
        {
            "@odata.context": f"{_public()}/$metadata",
            "value": [{"name": n, "kind": "EntitySet", "url": n} for n in sets],
        }
    )


@router.get("/odata/$metadata", include_in_schema=False)
async def metadata(request: Request, x_dms_principal: str = Header(default="")):
    try:
        _principal(x_dms_principal)
        sets = await request.app.state.odata_backend.sets()
    except ODataError as exc:
        return _error(exc)
    return Response(metadata_xml(sets), media_type="application/xml", headers=ODATA_HEADERS)


@router.get("/odata/{resource:path}", include_in_schema=False)
async def resource(
    resource: str,
    request: Request,
    x_dms_principal: str = Header(default=""),
    prefer: str = Header(default=""),
):
    try:
        return await _resource(resource, request, x_dms_principal, prefer)
    except ODataError as exc:
        return _error(exc)


async def _resource(resource: str, request: Request, principal_header: str, prefer: str):
    principal = _principal(principal_header)
    backend = request.app.state.odata_backend
    match = _RESOURCE.match(resource)
    if match is None:
        raise ODataError(404, f"Unbekannte Ressource {resource}")
    sets = await backend.sets()
    entity_set = sets.get(match.group("set"))
    if entity_set is None:
        raise ODataError(404, f"Unbekannte Entitätsmenge {match.group('set')}")
    key = match.group("key")
    if key is not None:
        key = key.replace("''", "'")
    elif match.group("bare") is not None:
        key = match.group("bare")
    nav = match.group("nav")
    params = dict(request.query_params)
    link_base = settings.odata_link_base_url

    # Set/$count
    if key is None and nav == "$count":
        options = parse_options(params, entity_set)
        total = await backend.count(entity_set, options, principal)
        return PlainTextResponse(str(total), headers=ODATA_HEADERS)

    if key is not None:
        # The entity itself, readable or 404 (no hint that it exists).
        rows, _ = await backend.scan(entity_set, tree=id_filter(key), orderby=[], offset=0, limit=1)
        allowed = await backend.readable(principal, entity_set.owner, [r["id"] for r in rows])
        if not rows or not allowed.get(rows[0]["id"], False):
            raise ODataError(404, f"{entity_set.name}('{key}') nicht gefunden")
        if nav is None:
            options = parse_options(
                {k: v for k, v in params.items() if k in ("$select", "$expand", "$format")},
                entity_set,
            )
            body = entity(entity_set, rows[0], link_base=link_base, select=options.select)
            if "Dokumente" in options.expand:
                grouped = await backend.expand_documents(sets, [key], principal)
                body["Dokumente"] = [
                    entity(sets["Dokumente"], d, link_base=link_base, select=None)
                    for d in grouped.get(key, [])
                ]
            return _json(
                {"@odata.context": f"{_public()}/$metadata#{entity_set.name}/$entity", **body}
            )
        if nav not in entity_set.navigation:
            raise ODataError(404, f"{entity_set.name} hat keine Navigation {nav}")
        target = sets[entity_set.navigation[nav]]
        extra = {
            "op": "eq",
            "args": [{"ref": "folder_id", "type": "string"}, {"lit": key, "type": "string"}],
        }
        options = parse_options(params, target)
        if match.group("navcount"):
            total = await backend.count(target, options, principal, extra_filter=extra)
            return PlainTextResponse(str(total), headers=ODATA_HEADERS)
        return await _collection(
            backend, sets, target, options, principal, prefer, params, resource, extra_filter=extra
        )

    if nav is not None:
        raise ODataError(404, f"Unbekannte Ressource {resource}")
    options = parse_options(params, entity_set)
    return await _collection(
        backend, sets, entity_set, options, principal, prefer, params, resource
    )


async def _collection(
    backend,
    sets: dict,
    entity_set,
    options: Options,
    principal: str,
    prefer: str,
    params: dict,
    resource: str,
    *,
    extra_filter: dict | None = None,
):
    page_size, applied = _page_size(prefer)
    page = await backend.page(entity_set, options, principal, page_size, extra_filter=extra_filter)
    link_base = settings.odata_link_base_url
    values = [
        entity(entity_set, row, link_base=link_base, select=options.select) for row in page.rows
    ]
    if "Dokumente" in options.expand and page.rows:
        grouped = await backend.expand_documents(sets, [r["id"] for r in page.rows], principal)
        for value in values:
            value["Dokumente"] = [
                entity(sets["Dokumente"], d, link_base=link_base, select=None)
                for d in grouped.get(value["Id"], [])
            ]
    context = entity_set.name
    if options.select is not None:
        context += "(" + ",".join(options.select) + ")"
    body: dict = {"@odata.context": f"{_public()}/$metadata#{context}"}
    if options.count and options.token is None:
        body["@odata.count"] = await backend.count(
            entity_set, options, principal, extra_filter=extra_filter
        )
    body["value"] = values
    next_link = _next_link(resource, params, page.next_state)
    if next_link:
        body["@odata.nextLink"] = next_link
    return _json(body, {"Preference-Applied": applied} if applied else None)
