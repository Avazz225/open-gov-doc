"""A CMIS repository as a source (P105-S5, ADR 0283 Decision 6).

A run with `source_kind: "cmis"` reads a saved connection's repository from
a folder path (`source_path`, default `/`):

- **Full walk:** folder by folder, each folder an item, each document an
  item with **all its versions** (`getAllVersions`), oldest first. Every
  version's content is downloaded into the run's own staging directory
  while scanning, with its SHA-256: the load then reads from there, so a run
  resumes and reconciles without the repository.
- **Delta by change log:** a delta run of an earlier CMIS run (same
  connection and path) whose repository keeps a change log reads only the
  objects changed since the earlier run's token. Deleted objects are listed
  as removed in the source. Without a change log the delta walks the whole
  tree and compares checksums, like any other source.

What becomes what:
- the source id of a document is its version series (`cmis:versionSeriesId`,
  else its object id), stable across versions;
- `cmis:objectTypeId` (other than `cmis:document`) is the legacy type for
  type rules; the repository's own properties (not `cmis:`) are fields for
  attribute rules;
- creation date and author per version as version provenance, the check-in
  comment as the version's comment; the document's first version's date
  is its original date;
- the direct ACEs of the ACL (where the repository exposes ACLs) are rights:
  `cmis:read`, `cmis:write`, `cmis:all` for the mapping."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Awaitable, Callable
from pathlib import Path

from import_service.cmis_client import CmisError, CmisObject

__all__ = ["PREFIX", "CmisError", "scan"]
from import_service.items import Item, Version, folder_items

PREFIX = "@cmis/"
_HEARTBEAT_EVERY = 25


def _segment(name: str) -> str:
    return (name or "unbenannt").replace("/", "-").replace("\\", "-").strip() or "unbenannt"


def _join(path: str, name: str) -> str:
    return f"{path}/{_segment(name)}" if path else _segment(name)


def _relative(path: str, root: str) -> str | None:
    """A repository path relative to the run's root path, or `None` when it
    lies outside."""
    root = "/" + root.strip("/")
    path = "/" + (path or "").strip("/")
    if root == "/":
        return path.strip("/")
    if path == root:
        return ""
    if path.startswith(root + "/"):
        return path[len(root) + 1 :]
    return None


def _label_key(obj: CmisObject) -> tuple:
    label = str(obj.get("cmis:versionLabel") or "")
    numbers = tuple(int(n) for n in label.replace(",", ".").split(".") if n.isdigit())
    return (obj.date("cmis:creationDate") or "", numbers)


def _fields(obj: CmisObject) -> dict:
    """The repository's own properties, simple values only."""
    fields = {}
    for name, value in obj.properties.items():
        if name.startswith("cmis:") or value in (None, "", []):
            continue
        if isinstance(value, list):
            value = "; ".join(str(v) for v in value if v is not None)
        fields[name] = value
    return fields


def _rights(aces: list[dict]) -> list[dict]:
    rights = []
    for ace in aces:
        if not ace.get("direct", True) or not ace.get("principal"):
            continue
        for permission in ace.get("permissions") or []:
            rights.append({"principal": ace["principal"], "right": permission})
    return rights


class Walker:
    def __init__(
        self,
        client,
        staging: Path,
        *,
        max_file_bytes: int,
        heartbeat: Callable[[], Awaitable[None]],
        with_acl: bool,
    ) -> None:
        self.client = client
        self.staging = staging
        self.max_file_bytes = max_file_bytes
        self.heartbeat = heartbeat
        self.with_acl = with_acl
        self.count = 0

    async def _tick(self) -> None:
        self.count += 1
        if self.count % _HEARTBEAT_EVERY == 0:
            await self.heartbeat()

    async def rights(self, obj: CmisObject) -> list[dict]:
        if not self.with_acl:
            return []
        try:
            return _rights(await self.client.acl(obj))
        except CmisError:
            return []

    async def document(self, doc: CmisObject, folder: str) -> Item:
        await self._tick()
        problems: list[str] = []
        try:
            history = sorted(await self.client.versions(doc), key=_label_key)
        except CmisError as exc:
            problems.append(f"Versionen nicht lesbar: {exc.message}")
            history = [doc]
        versions: list[Version] = []
        for version in history:
            if (
                not version.get("cmis:contentStreamLength")
                and version.get("cmis:contentStreamLength") is not None
            ):
                continue  # a version without content (metadata only)
            name = hashlib.sha256(version.id.encode()).hexdigest()[:32]
            try:
                sha, size = await self.client.download(
                    version, self.staging / name, self.max_file_bytes
                )
            except CmisError as exc:
                problems.append(f"Inhalt von Version {version.id} nicht lesbar: {exc.message}")
                continue
            if size == 0:
                problems.append(f"Leerer Inhalt: Version {version.id}")
            label = version.get("cmis:versionLabel")
            versions.append(
                Version(
                    file=f"{PREFIX}{name}",
                    sha256=sha,
                    size=size,
                    created_at=version.date("cmis:creationDate"),
                    created_by=version.get("cmis:createdBy"),
                    comment=version.get("cmis:checkinComment")
                    or (f"CMIS-Version {label}" if label else None),
                    filename=version.get("cmis:contentStreamFileName") or doc.name,
                )
            )
        if not versions and not problems:
            problems.append("Dokument ohne Inhalt")
        latest = history[-1] if history else doc
        type_id = doc.get("cmis:objectTypeId")
        return Item(
            kind="document",
            source_id=doc.series_id,
            name=_segment(latest.name or doc.name),
            folder=folder,
            source_type=None if type_id in (None, "cmis:document") else str(type_id),
            fields=_fields(latest),
            versions=versions,
            created_at=versions[0].created_at if versions else doc.date("cmis:creationDate"),
            created_by=versions[0].created_by if versions else doc.get("cmis:createdBy"),
            modified_at=latest.date("cmis:lastModificationDate"),
            rights=await self.rights(latest),
            extra={
                "cmis": {
                    "series_id": doc.series_id,
                    "object_ids": [v.id for v in history],
                    "version_labels": [v.get("cmis:versionLabel") for v in history],
                    "type": type_id,
                }
            },
            problems=problems,
        )

    async def folder_item(self, folder: CmisObject, path: str) -> Item:
        await self._tick()
        parent, _, name = path.rpartition("/")
        return Item(
            kind="folder",
            source_id=f"folder:{path}",
            name=name,
            folder=path,
            parent_source_id=f"folder:{parent}" if parent else None,
            rights=await self.rights(folder),
        )

    async def walk(self, root: CmisObject) -> tuple[list[Item], list[Item]]:
        folders: list[Item] = []
        documents: list[Item] = []
        queue: list[tuple[CmisObject, str]] = [(root, "")]
        while queue:
            folder, path = queue.pop(0)
            async for child in self.client.children(folder.id):
                if child.is_folder:
                    child_path = _join(path, child.name)
                    folders.append(await self.folder_item(child, child_path))
                    queue.append((child, child_path))
                elif child.is_document:
                    documents.append(await self.document(child, path))
        return folders, documents


async def _path_of(client, obj: CmisObject) -> str | None:
    if obj.is_folder:
        return obj.get("cmis:path")
    for parent in await client.parents(obj):
        path = parent.get("cmis:path")
        if path:
            return path
    return None


async def scan(
    client,
    staging: Path,
    *,
    root_path: str,
    max_file_bytes: int,
    heartbeat: Callable[[], Awaitable[None]],
    base_notes: dict | None,
    notes: dict,
) -> list[Item]:
    """The items of a CMIS source. `base_notes` are the earlier run's
    `notes["cmis"]` for a delta; `notes["cmis"]` gets the token to continue
    from next time (taken before reading, so changes during the walk are seen
    again), the mode and, for a change-log delta, the deleted object ids."""
    await asyncio.to_thread(staging.mkdir, parents=True, exist_ok=True)
    info = await client.info()
    token = info.latest_change_log_token
    walker = Walker(
        client,
        staging,
        max_file_bytes=max_file_bytes,
        heartbeat=heartbeat,
        with_acl=info.acl in ("discover", "manage"),
    )
    summary = {
        "repository": info.id,
        "repository_name": info.name,
        "cmis_version": info.cmis_version,
        "binding": getattr(client, "binding", None),
        "root": "/" + root_path.strip("/"),
        "change_log_token": token,
        "capability_changes": info.changes,
        "capability_acl": info.acl,
    }
    changes = None
    base_token = (base_notes or {}).get("change_log_token")
    same_source = (base_notes or {}).get("root") == summary["root"] and (base_notes or {}).get(
        "repository"
    ) == info.id
    if base_token and same_source:
        changes = await client.changes(base_token)
    if changes is None:
        root = await client.object_by_path(root_path)
        if not root.is_folder:
            raise CmisError(f"{summary['root']} ist kein Ordner")
        folders, documents = await walker.walk(root)
        summary["mode"] = "full"
    else:
        folders, documents, deleted = await _changed(client, walker, changes, summary["root"])
        summary["mode"] = "changes"
        summary["changes"] = len(changes)
        summary["deleted_object_ids"] = deleted
    notes["cmis"] = summary
    # Every document's folder and its ancestors exist as folder items; a
    # folder item of the walk keeps its rights.
    by_path = {f.folder: f for f in folders}
    derived = folder_items({d.folder for d in documents if d.folder} | set(by_path))
    result = [by_path.get(f.folder, f) for f in derived]
    for document in documents:
        document.parent_source_id = f"folder:{document.folder}" if document.folder else None
    return result + documents


async def _changed(client, walker: Walker, changes, root_path: str):
    folders: list[Item] = []
    documents: list[Item] = []
    deleted: list[str] = []
    seen: set[str] = set()
    for change in changes:
        if change.object_id in seen:
            continue
        seen.add(change.object_id)
        if change.change_type == "deleted":
            deleted.append(change.object_id)
            continue
        try:
            obj = await client.object(change.object_id)
        except CmisError as exc:
            if exc.status == 404:
                deleted.append(change.object_id)
                continue
            raise
        path = await _path_of(client, obj)
        relative = _relative(path, root_path) if path else None
        if relative is None:
            continue  # outside the run's root
        relative = "/".join(_segment(part) for part in relative.split("/")) if relative else ""
        if obj.is_folder:
            if relative:
                folders.append(await walker.folder_item(obj, relative))
        elif obj.is_document:
            if any(d.source_id == obj.series_id for d in documents):
                continue
            documents.append(await walker.document(obj, relative))
    return folders, documents, deleted
