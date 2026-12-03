"""Answering OData requests (P105-S34, ADR 0287 Decision 5).

The owner services filter and sort (`POST /odata/scan`, a resolved
`dms_odata` tree); this module checks every row against the caller's own
read right (permission-service batch check, fail closed) and pages over the
readable rows. A page is filled from as many scan chunks as it takes, up to
a scan budget; the next link carries the scan offset reached, so no row is
skipped or repeated and nothing unreadable is ever counted or shown."""

from __future__ import annotations

import base64
import json
import logging
import time
from dataclasses import dataclass, field

import httpx
from dms_odata import FilterError, parse_filter, parse_orderby, resolve
from dms_permission_client import PermissionServiceClient

from integration_service.odata_model import (
    OWNER_PERMISSION,
    EntitySet,
    build_sets,
)

logger = logging.getLogger(__name__)

SELF = "integration-service"
SYSTEM_OPTIONS = {
    "$filter",
    "$select",
    "$orderby",
    "$top",
    "$skip",
    "$count",
    "$expand",
    "$skiptoken",
    "$format",
}
CHUNK_MIN = 100
CHUNK_MAX = 2000
EXPAND_IDS_PER_SCAN = 100


class ODataError(Exception):
    def __init__(self, status: int, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code or str(status)


@dataclass
class Options:
    filter: dict | None = None
    orderby: list[dict] = field(default_factory=list)
    select: list[str] | None = None
    top: int | None = None
    skip: int = 0
    count: bool = False
    expand: list[str] = field(default_factory=list)
    token: dict | None = None


def _int_option(params: dict, name: str) -> int | None:
    raw = params.get(name)
    if raw is None:
        return None
    if not raw.isdigit():
        raise ODataError(400, f"{name} erwartet eine nicht negative ganze Zahl")
    return int(raw)


def parse_options(params: dict[str, str], entity_set: EntitySet) -> Options:
    unknown = [k for k in params if k.startswith("$") and k not in SYSTEM_OPTIONS]
    if unknown:
        raise ODataError(501, f"Nicht unterstützte Abfrageoption {unknown[0]}")
    fmt = params.get("$format")
    if fmt is not None and fmt.split(";")[0].strip().lower() not in ("json", "application/json"):
        raise ODataError(406, "Nur JSON wird geliefert ($format=json)")
    options = Options()
    try:
        if params.get("$filter"):
            tree, kind = resolve(parse_filter(params["$filter"]), entity_set.resolver())
            if kind != "bool":
                raise ODataError(400, "$filter muss einen Wahrheitswert ergeben")
            options.filter = tree
        if params.get("$orderby"):
            for item in parse_orderby(params["$orderby"]):
                prop = entity_set.prop(item["prop"])
                if prop is None or prop.key is None:
                    raise ODataError(400, f"Nach {item['prop']} kann nicht sortiert werden")
                options.orderby.append({"ref": prop.key, "type": prop.kind, "desc": item["desc"]})
    except FilterError as exc:
        raise ODataError(400, str(exc)) from exc
    if params.get("$select") and params["$select"].strip() != "*":
        names = [n.strip() for n in params["$select"].split(",") if n.strip()]
        for name in names:
            if entity_set.prop(name) is None:
                raise ODataError(400, f"Unbekannte Eigenschaft {name} in $select")
        options.select = names
    options.top = _int_option(params, "$top")
    options.skip = _int_option(params, "$skip") or 0
    count = params.get("$count")
    if count is not None:
        if count not in ("true", "false"):
            raise ODataError(400, "$count erwartet true oder false")
        options.count = count == "true"
    if params.get("$expand"):
        names = [n.strip() for n in params["$expand"].split(",") if n.strip()]
        for name in names:
            if "(" in name or "/" in name:
                raise ODataError(501, "$expand ohne eingebettete Optionen")
            if name not in entity_set.navigation:
                raise ODataError(400, f"{entity_set.name} hat keine Navigation {name}")
        options.expand = names
    if params.get("$skiptoken"):
        options.token = decode_token(params["$skiptoken"])
    return options


def encode_token(state: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(state, separators=(",", ":")).encode()).decode()


def decode_token(raw: str) -> dict:
    try:
        state = json.loads(base64.urlsafe_b64decode(raw.encode()))
        offset, skip, top = state["o"], state.get("k", 0), state.get("n")
        if not isinstance(offset, int) or offset < 0 or not isinstance(skip, int) or skip < 0:
            raise ValueError
        if top is not None and (not isinstance(top, int) or top < 0):
            raise ValueError
        return {"o": offset, "k": skip, "n": top}
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ODataError(400, "Ungültiges $skiptoken") from exc


@dataclass
class Page:
    rows: list[dict]
    next_state: dict | None


class ODataBackend:
    """The owner services, permission-service and the object-type catalog."""

    def __init__(
        self,
        *,
        owners: dict[str, str],
        object_type_service_base_url: str,
        permission_client: PermissionServiceClient,
        metadata_cache_seconds: float = 60.0,
        scan_budget: int = 20000,
        count_max_rows: int = 100000,
        expand_max_per_entity: int = 1000,
    ) -> None:
        self._owners = {
            owner: httpx.AsyncClient(base_url=url, timeout=60.0) for owner, url in owners.items()
        }
        self._object_types = httpx.AsyncClient(base_url=object_type_service_base_url, timeout=30.0)
        self._permissions = permission_client
        self._cache_seconds = metadata_cache_seconds
        self._sets: tuple[float, dict[str, EntitySet]] | None = None
        self.scan_budget = scan_budget
        self.count_max_rows = count_max_rows
        self.expand_max_per_entity = expand_max_per_entity

    async def close(self) -> None:
        for client in self._owners.values():
            await client.aclose()
        await self._object_types.aclose()

    async def sets(self) -> dict[str, EntitySet]:
        now = time.monotonic()
        if self._sets is not None and self._sets[0] > now:
            return self._sets[1]
        try:
            response = await self._object_types.get(
                "/object-types", headers={"X-DMS-Principal": SELF}
            )
            response.raise_for_status()
            object_types = response.json()
        except httpx.HTTPError as exc:
            if self._sets is not None:
                return self._sets[1]
            raise ODataError(503, "Objekttypen nicht abrufbar") from exc
        sets = build_sets(object_types)
        self._sets = (now + self._cache_seconds, sets)
        return sets

    async def scan(
        self,
        entity_set: EntitySet,
        *,
        tree: dict | None,
        orderby: list[dict],
        offset: int,
        limit: int,
    ) -> tuple[list[dict], bool]:
        body = {
            "filter": tree,
            "orderby": orderby,
            "object_type_id": entity_set.object_type_id,
            "offset": offset,
            "limit": limit,
        }
        try:
            response = await self._owners[entity_set.owner].post(
                "/odata/scan", json=body, headers={"X-DMS-Principal": SELF}
            )
        except httpx.HTTPError as exc:
            raise ODataError(503, f"{entity_set.owner}-Daten nicht erreichbar") from exc
        if response.status_code == 422:
            raise ODataError(400, response.json().get("detail", "Ungültige Abfrage"))
        if response.status_code != 200:
            raise ODataError(503, f"{entity_set.owner}-Daten nicht abrufbar")
        data = response.json()
        return data["rows"], bool(data["more"])

    async def readable(self, principal: str, owner: str, ids: list[str]) -> dict[str, bool]:
        if not ids:
            return {}
        try:
            return await self._permissions.check_batch(
                principal_id=principal, permission=OWNER_PERMISSION[owner], resource_ids=ids
            )
        except Exception as exc:  # noqa: BLE001 - fail closed: nothing is shown
            logger.warning("odata_permission_check_failed", exc_info=True)
            raise ODataError(503, "Rechteprüfung nicht möglich") from exc

    async def page(
        self,
        entity_set: EntitySet,
        options: Options,
        principal: str,
        page_size: int,
        *,
        extra_filter: dict | None = None,
    ) -> Page:
        state = options.token or {"o": 0, "k": options.skip, "n": options.top}
        offset, skip_left, top_left = state["o"], state["k"], state["n"]
        tree = _and(options.filter, extra_filter)
        limit = page_size if top_left is None else min(page_size, top_left)
        collected: list[dict] = []
        scanned = 0
        exhausted = limit == 0
        while not exhausted and len(collected) < limit and scanned < self.scan_budget:
            chunk = max(CHUNK_MIN, min(CHUNK_MAX, (limit - len(collected) + skip_left) * 2))
            chunk = min(chunk, self.scan_budget - scanned)
            rows, more = await self.scan(
                entity_set, tree=tree, orderby=options.orderby, offset=offset, limit=chunk
            )
            allowed = await self.readable(principal, entity_set.owner, [r["id"] for r in rows])
            consumed = 0
            for row in rows:
                consumed += 1
                if not allowed.get(row["id"], False):
                    continue
                if skip_left:
                    skip_left -= 1
                    continue
                collected.append(row)
                if len(collected) == limit:
                    break
            offset += consumed
            scanned += consumed
            if consumed == len(rows) and not more:
                exhausted = True
        if top_left is not None:
            top_left -= len(collected)
        done = exhausted or top_left == 0
        next_state = None if done else {"o": offset, "k": skip_left, "n": top_left}
        return Page(collected, next_state)

    async def count(
        self, entity_set: EntitySet, options: Options, principal: str, *, extra_filter=None
    ) -> int:
        """Every readable matching row; `$top`/`$skip` don't apply (OData)."""
        tree = _and(options.filter, extra_filter)
        offset = total = 0
        while True:
            rows, more = await self.scan(
                entity_set, tree=tree, orderby=[], offset=offset, limit=CHUNK_MAX
            )
            allowed = await self.readable(principal, entity_set.owner, [r["id"] for r in rows])
            total += sum(1 for r in rows if allowed.get(r["id"], False))
            offset += len(rows)
            if not more:
                return total
            if offset >= self.count_max_rows:
                raise ODataError(
                    400, f"$count ist auf {self.count_max_rows} Treffer begrenzt; bitte filtern"
                )

    async def expand_documents(
        self, sets: dict[str, EntitySet], folder_ids: list[str], principal: str
    ) -> dict[str, list[dict]]:
        """The readable documents of each folder, at most
        `expand_max_per_entity` each, sorted by title."""
        documents = sets["Dokumente"]
        grouped: dict[str, list[dict]] = {folder_id: [] for folder_id in folder_ids}
        for start in range(0, len(folder_ids), EXPAND_IDS_PER_SCAN):
            batch = folder_ids[start : start + EXPAND_IDS_PER_SCAN]
            tree = {
                "op": "in",
                "args": [
                    {"ref": "folder_id", "type": "string"},
                    [{"lit": folder_id, "type": "string"} for folder_id in batch],
                ],
            }
            orderby = [
                {"ref": "folder_id", "type": "string", "desc": False},
                {"ref": "title", "type": "string", "desc": False},
            ]
            offset = 0
            while True:
                rows, more = await self.scan(
                    documents, tree=tree, orderby=orderby, offset=offset, limit=CHUNK_MAX
                )
                allowed = await self.readable(principal, "document", [r["id"] for r in rows])
                for row in rows:
                    bucket = grouped.get(row.get("folder_id"))
                    if (
                        bucket is not None
                        and allowed.get(row["id"], False)
                        and len(bucket) < self.expand_max_per_entity
                    ):
                        bucket.append(row)
                offset += len(rows)
                if not more or all(len(grouped[f]) >= self.expand_max_per_entity for f in batch):
                    break
        return grouped


def _and(*trees: dict | None) -> dict | None:
    present = [t for t in trees if t is not None]
    if not present:
        return None
    return present[0] if len(present) == 1 else {"op": "and", "args": present}


def id_filter(entity_id: str) -> dict:
    return {
        "op": "eq",
        "args": [{"ref": "id", "type": "string"}, {"lit": entity_id, "type": "string"}],
    }
