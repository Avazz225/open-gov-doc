"""A read-only CMIS client (P105-S5, ADR 0283 Decision 6).

Written on httpx, like OG Doc's own CMIS server (ADR 0036): the Python CMIS
clients are unmaintained. Two bindings behind one interface:

- **Browser Binding** (CMIS 1.1, JSON, `succinct=true`);
- **AtomPub** (CMIS 1.0 and 1.1, Atom feeds and entries), for older
  repositories.

What an import needs, and nothing else: the repository's info, an object by
id or path, a folder's children (paged), a document's versions, its content
stream, its ACL and the change log since a token. What a repository doesn't
support (`notSupported`, a missing link) degrades: no versions → the object
alone, no ACL → no rights, no change log → `None`.

Credentials are HTTP Basic (CMIS 5.2.9.1/3.1.1); TLS is verified unless the
connection says otherwise."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

import httpx
from lxml import etree

ATOM = "http://www.w3.org/2005/Atom"
APP = "http://www.w3.org/2007/app"
CMIS = "http://docs.oasis-open.org/ns/cmis/core/200908/"
CMISRA = "http://docs.oasis-open.org/ns/cmis/restatom/200908/"
_NS = {"atom": ATOM, "app": APP, "cmis": CMIS, "cmisra": CMISRA}
_ACL_REL = "http://docs.oasis-open.org/ns/cmis/link/200908/acl"
_CHANGES_REL = "http://docs.oasis-open.org/ns/cmis/link/200908/changes"
_PAGE = 100
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)


class CmisError(Exception):
    """The repository refused or failed; `message` says why."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass
class RepositoryInfo:
    id: str
    name: str
    root_folder_id: str
    latest_change_log_token: str | None
    changes: str  # none | objectidsonly | properties | all
    acl: str  # none | discover | manage
    cmis_version: str | None = None


@dataclass
class CmisObject:
    id: str
    base_type: str  # cmis:folder | cmis:document | ...
    name: str
    properties: dict = field(default_factory=dict)
    # Atom: the entry's links (rel → href) and its content URL.
    links: dict = field(default_factory=dict)

    @property
    def is_folder(self) -> bool:
        return self.base_type == "cmis:folder"

    @property
    def is_document(self) -> bool:
        return self.base_type == "cmis:document"

    def get(self, name: str, default=None):
        value = self.properties.get(name, default)
        return default if value is None else value

    @property
    def series_id(self) -> str:
        return str(self.get("cmis:versionSeriesId") or self.id)

    def date(self, name: str) -> str | None:
        return iso_date(self.properties.get(name))


@dataclass
class Change:
    object_id: str
    change_type: str  # created | updated | deleted | security


def iso_date(value) -> str | None:
    """CMIS dates as ISO 8601: the Browser Binding sends epoch milliseconds,
    AtomPub ISO text."""
    if value is None or value == "":
        return None
    if isinstance(value, list):
        value = value[0] if value else None
        if value is None:
            return None
    if isinstance(value, int | float):
        return datetime.fromtimestamp(value / 1000, tz=UTC).isoformat()
    text = str(value)
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).isoformat()
    except ValueError:
        return text


class _Base:
    def __init__(
        self,
        url: str,
        *,
        username: str | None,
        password: str | None,
        repository_id: str | None = None,
        verify_tls: bool = True,
        timeout: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        auth = httpx.BasicAuth(username, password or "") if username else None
        self._http = httpx.AsyncClient(
            auth=auth,
            verify=verify_tls,
            timeout=timeout,
            transport=transport,
            # A redirect could lead past the outbound check (P105-S6).
            follow_redirects=False,
        )
        self.url = url.rstrip("/")
        self.repository_id = repository_id
        self.info_cache: RepositoryInfo | None = None

    async def close(self) -> None:
        await self._http.aclose()

    async def _get(self, url: str, params: dict | None = None) -> httpx.Response:
        try:
            response = await self._http.get(url, params=params)
        except httpx.HTTPError as exc:
            raise CmisError(f"{url}: nicht erreichbar ({type(exc).__name__})") from exc
        if response.status_code >= 400:
            raise CmisError(_error_text(response), response.status_code)
        return response

    async def _download(
        self, url: str, params: dict | None, target: Path, max_bytes: int
    ) -> tuple[str, int]:
        digest = hashlib.sha256()
        size = 0
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            async with self._http.stream("GET", url, params=params) as response:
                if response.status_code >= 400:
                    await response.aread()
                    raise CmisError(_error_text(response), response.status_code)
                sink = await asyncio.to_thread(open, target, "wb")
                try:
                    async for chunk in response.aiter_bytes(1024 * 1024):
                        size += len(chunk)
                        if size > max_bytes:
                            raise CmisError("Inhalt größer als erlaubt")
                        digest.update(chunk)
                        await asyncio.to_thread(sink.write, chunk)
                finally:
                    sink.close()
        except httpx.HTTPError as exc:
            raise CmisError(f"{url}: Inhalt nicht lesbar ({type(exc).__name__})") from exc
        return digest.hexdigest(), size


def _error_text(response: httpx.Response) -> str:
    try:
        data = response.json()
        detail = data.get("message") or data.get("exception") or data.get("detail")
    except ValueError:
        detail = None
    if response.status_code == 401:
        detail = detail or "Anmeldung abgelehnt"
    return f"{response.status_code}: {detail or response.text[:200]}"


# --- Browser Binding --------------------------------------------------------


class BrowserClient(_Base):
    binding = "browser"

    async def info(self) -> RepositoryInfo:
        if self.info_cache is not None:
            return self.info_cache
        data = (await self._get(self.url)).json()
        if not isinstance(data, dict) or not data:
            raise CmisError("Keine Repositories unter dieser Adresse")
        key = self.repository_id or next(iter(data))
        repo = data.get(key)
        if repo is None:
            raise CmisError(f"Repository {key!r} nicht gefunden (vorhanden: {', '.join(data)})")
        caps = repo.get("capabilities") or {}
        self._root_url = repo.get("rootFolderUrl") or f"{self.url}/{key}/root"
        self._repo_url = repo.get("repositoryUrl") or f"{self.url}/{key}"
        self.info_cache = RepositoryInfo(
            id=repo.get("repositoryId") or key,
            name=repo.get("repositoryName") or key,
            root_folder_id=str(repo.get("rootFolderId") or ""),
            latest_change_log_token=repo.get("latestChangeLogToken"),
            changes=str(caps.get("capabilityChanges") or "none"),
            acl=str(caps.get("capabilityACL") or "none"),
            cmis_version=repo.get("cmisVersionSupported"),
        )
        return self.info_cache

    def _object(self, data: dict) -> CmisObject:
        props = data.get("succinctProperties")
        if props is None:
            props = {k: (v or {}).get("value") for k, v in (data.get("properties") or {}).items()}
        return CmisObject(
            id=str(props.get("cmis:objectId")),
            base_type=str(props.get("cmis:baseTypeId") or ""),
            name=str(props.get("cmis:name") or ""),
            properties=props,
        )

    async def _read(self, params: dict, path: str = "") -> object:
        await self.info()
        url = self._root_url + (quote(path) if path else "")
        return (await self._get(url, {"succinct": "true", **params})).json()

    async def object(self, object_id: str) -> CmisObject:
        return self._object(await self._read({"objectId": object_id, "cmisselector": "object"}))

    async def object_by_path(self, path: str) -> CmisObject:
        path = "/" + path.strip("/")
        data = await self._read({"cmisselector": "object"}, "" if path == "/" else path)
        return self._object(data)

    async def children(self, folder_id: str) -> AsyncIterator[CmisObject]:
        skip = 0
        while True:
            data = await self._read(
                {
                    "objectId": folder_id,
                    "cmisselector": "children",
                    "maxItems": str(_PAGE),
                    "skipCount": str(skip),
                }
            )
            objects = data.get("objects") or []
            for entry in objects:
                yield self._object(entry.get("object") or entry)
            skip += len(objects)
            if not data.get("hasMoreItems") or not objects:
                return

    async def versions(self, document: CmisObject) -> list[CmisObject]:
        try:
            data = await self._read({"objectId": document.id, "cmisselector": "versions"})
        except CmisError as exc:
            if exc.status in (400, 404, 405, 501) or "notSupported" in exc.message:
                return [document]
            raise
        found = [self._object(entry) for entry in data or []]
        return found or [document]

    async def download(self, document: CmisObject, target: Path, max_bytes: int) -> tuple[str, int]:
        await self.info()
        return await self._download(
            self._root_url, {"objectId": document.id, "cmisselector": "content"}, target, max_bytes
        )

    async def acl(self, obj: CmisObject) -> list[dict]:
        try:
            data = await self._read(
                {"objectId": obj.id, "cmisselector": "acl", "onlyBasicPermissions": "true"}
            )
        except CmisError as exc:
            if exc.status in (400, 403, 404, 405, 501) or "notSupported" in exc.message:
                return []
            raise
        return [
            {
                "principal": str((ace.get("principal") or {}).get("principalId") or ""),
                "permissions": list(ace.get("permissions") or []),
                "direct": bool(ace.get("isDirect", True)),
            }
            for ace in (data or {}).get("aces") or []
        ]

    async def changes(self, token: str) -> list[Change] | None:
        info = await self.info()
        if info.changes == "none":
            return None
        result: list[Change] = []
        while True:
            data = (
                await self._get(
                    self._repo_url,
                    {
                        "cmisselector": "contentChanges",
                        "changeLogToken": token,
                        "succinct": "true",
                        "maxItems": str(_PAGE),
                    },
                )
            ).json()
            objects = data.get("objects") or []
            for entry in objects:
                props = entry.get("succinctProperties") or {
                    k: (v or {}).get("value") for k, v in (entry.get("properties") or {}).items()
                }
                event = entry.get("changeEventInfo") or {}
                result.append(Change(str(props.get("cmis:objectId")), str(event.get("changeType"))))
            next_token = data.get("changeLogToken")
            if not data.get("hasMoreItems") or not objects or not next_token or next_token == token:
                return result
            token = next_token

    async def parents(self, obj: CmisObject) -> list[CmisObject]:
        data = await self._read({"objectId": obj.id, "cmisselector": "parents"})
        return [self._object(entry.get("object") or entry) for entry in data or []]


# --- AtomPub --------------------------------------------------------------


def _xml(response: httpx.Response) -> etree._Element:
    try:
        return etree.fromstring(response.content, parser=_PARSER)
    except etree.XMLSyntaxError as exc:
        raise CmisError(f"Keine gültige AtomPub-Antwort: {exc}") from exc


def _atom_properties(entry: etree._Element) -> dict:
    props: dict = {}
    holder = entry.find("cmisra:object/cmis:properties", _NS)
    if holder is None:
        return props
    for prop in holder:
        name = prop.get("propertyDefinitionId")
        if not name:
            continue
        values = [v.text for v in prop.findall("cmis:value", _NS)]
        tag = etree.QName(prop).localname
        if tag in ("propertyInteger",):
            values = [int(v) if v not in (None, "") else None for v in values]
        elif tag == "propertyBoolean":
            values = [v == "true" for v in values]
        props[name] = values[0] if len(values) == 1 else (values or None)
    return props


def _atom_object(entry: etree._Element) -> CmisObject:
    props = _atom_properties(entry)
    links = {}
    for link in entry.findall("atom:link", _NS):
        rel, href = link.get("rel"), link.get("href")
        if rel and href and (rel != "down" or "feed" in (link.get("type") or "")):
            links.setdefault(rel, href)
    content = entry.find("atom:content", _NS)
    if content is not None and content.get("src"):
        links["content"] = content.get("src")
    return CmisObject(
        id=str(props.get("cmis:objectId")),
        base_type=str(props.get("cmis:baseTypeId") or ""),
        name=str(props.get("cmis:name") or ""),
        properties=props,
        links=links,
    )


class AtomClient(_Base):
    binding = "atompub"

    async def info(self) -> RepositoryInfo:
        if self.info_cache is not None:
            return self.info_cache
        service = _xml(await self._get(self.url))
        workspaces = service.findall("app:workspace", _NS)
        workspace = None
        for candidate in workspaces:
            repo_id = candidate.findtext("cmisra:repositoryInfo/cmis:repositoryId", None, _NS)
            if self.repository_id in (None, repo_id):
                workspace = candidate
                break
        if workspace is None:
            raise CmisError("Repository nicht gefunden")
        info = workspace.find("cmisra:repositoryInfo", _NS)
        text = lambda name: info.findtext(f"cmis:{name}", None, _NS)  # noqa: E731
        caps = info.find("cmis:capabilities", _NS)
        cap = lambda name: caps.findtext(f"cmis:{name}", None, _NS) if caps is not None else None  # noqa: E731
        self._templates = {
            t.findtext("cmisra:type", None, _NS): t.findtext("cmisra:template", None, _NS)
            for t in workspace.findall("cmisra:uritemplate", _NS)
        }
        self._changes_url = None
        for link in workspace.findall("atom:link", _NS):
            if link.get("rel") == _CHANGES_REL:
                self._changes_url = link.get("href")
        self.info_cache = RepositoryInfo(
            id=text("repositoryId") or "",
            name=text("repositoryName") or "",
            root_folder_id=text("rootFolderId") or "",
            latest_change_log_token=text("latestChangeLogToken"),
            changes=cap("capabilityChanges") or "none",
            acl=cap("capabilityACL") or "none",
            cmis_version=text("cmisVersionSupported"),
        )
        return self.info_cache

    def _fill(self, kind: str, **values: str) -> str:
        template = self._templates.get(kind)
        if not template:
            raise CmisError(f"Das Repository bietet keine Vorlage {kind!r}")
        for name in (
            "filter",
            "includeAllowableActions",
            "includeACL",
            "includePolicyIds",
            "includeRelationships",
            "renditionFilter",
            "returnVersion",
        ):
            template = template.replace("{" + name + "}", "")
        for name, value in values.items():
            template = template.replace("{" + name + "}", quote(value, safe="/"))
        return template

    async def _entry(self, url: str) -> CmisObject:
        return _atom_object(_xml(await self._get(url)))

    async def object(self, object_id: str) -> CmisObject:
        await self.info()
        return await self._entry(self._fill("objectbyid", id=object_id))

    async def object_by_path(self, path: str) -> CmisObject:
        await self.info()
        return await self._entry(self._fill("objectbypath", path="/" + path.strip("/")))

    async def _feed(self, url: str) -> AsyncIterator[etree._Element]:
        while url:
            feed = _xml(await self._get(url))
            for entry in feed.findall("atom:entry", _NS):
                yield entry
            url = next(
                (
                    link.get("href")
                    for link in feed.findall("atom:link", _NS)
                    if link.get("rel") == "next"
                ),
                None,
            )

    async def children(self, folder_id: str) -> AsyncIterator[CmisObject]:
        folder = await self.object(folder_id)
        url = folder.links.get("down")
        if not url:
            return
        async for entry in self._feed(url):
            yield _atom_object(entry)

    async def _with_link(self, obj: CmisObject, rel: str) -> str | None:
        """A feed's entries may carry fewer links than the object's own entry
        (the ACL, the version history): fetched then."""
        if rel not in obj.links:
            obj.links.update((await self.object(obj.id)).links)
            obj.links.setdefault(rel, "")
        return obj.links.get(rel) or None

    async def versions(self, document: CmisObject) -> list[CmisObject]:
        url = await self._with_link(document, "version-history")
        if not url:
            return [document]
        try:
            found = [_atom_object(e) async for e in self._feed(url)]
        except CmisError as exc:
            if exc.status in (400, 404, 405, 501):
                return [document]
            raise
        return found or [document]

    async def download(self, document: CmisObject, target: Path, max_bytes: int) -> tuple[str, int]:
        url = document.links.get("content") or document.links.get("edit-media")
        if not url:
            raise CmisError(f"Dokument {document.id} hat keinen Inhalt")
        return await self._download(url, None, target, max_bytes)

    async def acl(self, obj: CmisObject) -> list[dict]:
        url = await self._with_link(obj, _ACL_REL)
        if not url:
            return []
        try:
            # Some servers refuse `onlyBasicPermissions` here; non-basic
            # permissions are just unknown words to the mapping.
            root = _xml(await self._get(url))
        except CmisError as exc:
            if exc.status in (400, 403, 404, 405, 501):
                return []
            raise
        aces = []
        for ace in root.findall("cmis:permission", _NS):
            aces.append(
                {
                    "principal": ace.findtext("cmis:principal/cmis:principalId", "", _NS),
                    "permissions": [p.text for p in ace.findall("cmis:permission", _NS) if p.text],
                    "direct": ace.findtext("cmis:direct", "true", _NS) == "true",
                }
            )
        return aces

    async def changes(self, token: str) -> list[Change] | None:
        info = await self.info()
        if info.changes == "none" or not self._changes_url:
            return None
        joiner = "&" if "?" in self._changes_url else "?"
        url = f"{self._changes_url}{joiner}changeLogToken={quote(token)}"
        result: list[Change] = []
        async for entry in self._feed(url):
            props = _atom_properties(entry)
            change_type = entry.findtext(
                "cmisra:object/cmis:changeEventInfo/cmis:changeType", "", _NS
            )
            result.append(Change(str(props.get("cmis:objectId")), change_type))
        return result

    async def parents(self, obj: CmisObject) -> list[CmisObject]:
        url = obj.links.get("up")
        if not url:
            return []
        response = await self._get(url)
        root = _xml(response)
        if etree.QName(root).localname == "entry":
            return [_atom_object(root)]
        return [_atom_object(e) for e in root.findall("atom:entry", _NS)]


ClientFactory = Callable[..., "BrowserClient | AtomClient"]


def make_client(binding: str, url: str, **kwargs) -> BrowserClient | AtomClient:
    if binding == "browser":
        return BrowserClient(url, **kwargs)
    if binding == "atompub":
        return AtomClient(url, **kwargs)
    raise CmisError(f"Unbekanntes Binding {binding!r}")
