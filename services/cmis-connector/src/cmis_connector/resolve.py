"""Object URL resolution (5.3.4 "Object URLs"): an object is addressed either
via the `objectId` query parameter (takes precedence) or via a path appended
to the root folder URL. `DmsTreeClient` can already resolve forward (path
-> object) (`resolve_path`) - for the reverse direction (id -> full
CMIS path, needed for `cmis:path`, 2.1.5.3) this module walks the
`parent_id` chain up to the root."""

from dataclasses import dataclass
from typing import Literal

import httpx
from dms_connector_sdk import DmsTreeClient, PathNotFoundError, TreeDocument, TreeFolder

from cmis_connector.errors import CmisError

ObjectKind = Literal["folder", "document"]


@dataclass(frozen=True)
class ResolvedObject:
    kind: ObjectKind
    folder: TreeFolder | None
    document: TreeDocument | None
    path: str

    @property
    def id(self) -> str:
        return self.folder.id if self.kind == "folder" else self.document.id  # type: ignore[union-attr]


def compute_folder_path(
    tree: DmsTreeClient, folder: TreeFolder, *, x_dms_principal: str = ""
) -> str:
    if folder.id == tree.root_folder_id:
        return "/"
    segments = [folder.name]
    parent_id = folder.parent_id
    while parent_id is not None and parent_id != tree.root_folder_id:
        parent = tree.get_folder(parent_id, x_dms_principal=x_dms_principal)
        segments.append(parent.name)
        parent_id = parent.parent_id
    return "/" + "/".join(reversed(segments))


def resolve_by_id(
    tree: DmsTreeClient, object_id: str, *, x_dms_principal: str = ""
) -> ResolvedObject:
    try:
        folder = tree.get_folder(object_id, x_dms_principal=x_dms_principal)
    except PathNotFoundError:
        pass
    else:
        return ResolvedObject(
            kind="folder",
            folder=folder,
            document=None,
            path=compute_folder_path(tree, folder, x_dms_principal=x_dms_principal),
        )
    try:
        document = tree.get_document(object_id, x_dms_principal=x_dms_principal)
    except PathNotFoundError as exc:
        raise CmisError("objectNotFound", f"Kein Objekt mit id {object_id!r}") from exc
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 403:
            raise
        # A document deleted with its folder has no permission node any more,
        # so document-service refuses it for everyone (ADR 0149: fail
        # closed). For CMIS it is gone; an unreadable document looks the
        # same, which doesn't tell the caller it exists (P105-S32, TCK).
        raise CmisError("objectNotFound", f"Kein Objekt mit id {object_id!r}") from exc
    if document.deleted:
        # A deleted (trashed) document is gone for CMIS (P105-S32, TCK).
        raise CmisError("objectNotFound", f"Kein Objekt mit id {object_id!r}")
    parent = (
        tree.get_folder(document.folder_id, x_dms_principal=x_dms_principal)
        if document.folder_id
        else None
    )
    parent_path = (
        compute_folder_path(tree, parent, x_dms_principal=x_dms_principal) if parent else "/"
    )
    document_path = parent_path.rstrip("/") + "/" + document.title
    return ResolvedObject(kind="document", folder=None, document=document, path=document_path)


def resolve_by_path(tree: DmsTreeClient, path: str, *, x_dms_principal: str = "") -> ResolvedObject:
    try:
        node = tree.resolve_path(path, x_dms_principal=x_dms_principal)
    except PathNotFoundError as exc:
        raise CmisError("objectNotFound", f"Kein Objekt unter Pfad {path!r}") from exc
    if isinstance(node, TreeFolder):
        return ResolvedObject(
            kind="folder",
            folder=node,
            document=None,
            path=compute_folder_path(tree, node, x_dms_principal=x_dms_principal),
        )
    return ResolvedObject(kind="document", folder=None, document=node, path="/" + path.strip("/"))


def resolve_object(
    tree: DmsTreeClient, *, path: str, object_id: str | None, x_dms_principal: str = ""
) -> ResolvedObject:
    """`objectId` takes precedence over the path (5.3.4, verbatim: "If the
    parameter objectId is set, it takes precedence over the path").
    `x_dms_principal` (Post-Roadmap Phase 38 Session 4, ADR 0149): forwarded
    from the CMIS Basic-Auth actor (`require_actor`), same pattern as
    webdav-connector's `_actor(environ)` forwarding."""
    if object_id:
        return resolve_by_id(tree, object_id, x_dms_principal=x_dms_principal)
    return resolve_by_path(tree, path, x_dms_principal=x_dms_principal)
