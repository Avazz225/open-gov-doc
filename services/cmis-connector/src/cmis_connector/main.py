"""CMIS 1.1 Browser Binding (chapter 5 of the OASIS CMIS 1.1 specification) -
implemented by hand, since no maintained Python CMIS *server* library
exists (see ADR 0036). Since P105-S30 (ADR 0287 Decision 3) it covers
navigation completely (children with paging, descendants, folderTree,
parents, the checked-out list), the version series (getAllVersions, version
objects `<id>;<n>`, latest version, check-in with properties or without
content), allowable actions and renditions. Types, properties, query, ACL
and the change log follow in S31/S32. See docs/services/cmis-connector.md."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import httpx
from dms_common import configure_logging
from dms_common.otel import setup_observability
from dms_common.shutdown import bounded_shutdown_step
from dms_common.version import component_version
from dms_connector_sdk import (
    ConnectorDescriptor,
    DmsTreeClient,
    LockConflictError,
    LoginVerifier,
    PathNotFoundError,
)
from dms_metrics_client import (
    SensorConfigClient,
    bootstrap_http_sensors,
    http_sensor_declarations,
    metrics_payload,
)
from dms_registry_client import maybe_start_registration
from fastapi import Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse

from cmis_connector.auth import parse_basic_auth
from cmis_connector.backend import Backend
from cmis_connector.errors import CmisError, register_exception_handlers
from cmis_connector.license_client import LicenseStatusClient
from cmis_connector.properties import (
    CMIS_VERSION_SUPPORTED,
    allowable_actions,
    document_properties,
    folder_properties,
    split_object_id,
)
from cmis_connector.resolve import ResolvedObject, compute_folder_path, resolve_object
from cmis_connector.settings import Settings
from cmis_connector.types import (
    TypeRegistry,
    attribute_changes,
    attribute_properties,
    object_type_of,
    type_id,
)

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)

_DESCRIPTOR = ConnectorDescriptor(
    protocol="cmis",
    capabilities=frozenset({"read", "write", "metadata", "locking", "versioning"}),
)

# Deliberately constructed at module level (same pattern as webdav_connector.main,
# P12-S1): all three clients are synchronous, no async connect step needed.
_tree = DmsTreeClient(
    document_service_base_url=settings.document_service_base_url,
    folder_service_base_url=settings.folder_service_base_url,
    root_folder_id=settings.cmis_root_folder_id,
)
_license_client = LicenseStatusClient(
    settings.registry_service_base_url or "",
    settings.service_name,
    settings.license_status_cache_ttl_seconds,
)
_auth_client = LoginVerifier(settings.auth_service_base_url)
_types = TypeRegistry(settings.object_type_service_base_url)
_backend = Backend(
    document_service_base_url=settings.document_service_base_url,
    permission_service_base_url=settings.permission_service_base_url,
    rendering_service_base_url=settings.rendering_service_base_url,
)


def _check_license(action: str) -> None:
    """Demo mode/lockout behavior (9.3, P9-S2 pattern) - connectors are
    explicitly named as a licensable component per 3.3, identical behavior
    to `webdav_connector.dav_provider.DmsDavProvider.check_license`."""
    status_ = _license_client.get_status()
    if status_ == "unlicensed":
        raise CmisError(
            "permissionDenied",
            "Lizenz erforderlich - Komponente 'cmis-connector' nicht lizenziert.",
        )
    if status_ == "demo" and action == "write":
        raise CmisError("permissionDenied", "Demo-Modus aktiv - nur Lesezugriff verfügbar.")


def require_actor(credentials: tuple[str, str] = Depends(parse_basic_auth)) -> str:
    """The signed-in principal's id (P105-S30): rights, teamspaces and the
    machine-client exclusion from „everyone" are keyed by it, not by the
    username a client sends."""
    username, password = credentials
    principal = _auth_client.verify(username, password)
    if principal is None:
        raise HTTPException(status_code=403, detail="Ungültige Anmeldedaten")
    return principal


def _require_repository(repository_id: str) -> None:
    if repository_id != settings.cmis_repository_id:
        raise CmisError("objectNotFound", f"Unbekanntes Repository {repository_id!r}")


def _repository_info() -> dict:
    root_url = f"{settings.self_address}/browser/{settings.cmis_repository_id}/root"
    return {
        "repositoryId": settings.cmis_repository_id,
        "repositoryName": "DMS",
        "repositoryDescription": "DMS CMIS-Referenz-Connector (Konzept 3.3, P12-S4)",
        "vendorName": "DMS-Projekt",
        "productName": "cmis-connector",
        "productVersion": component_version("cmis-connector"),
        "rootFolderId": settings.cmis_root_folder_id,
        "rootFolderUrl": root_url,
        "repositoryUrl": f"{settings.self_address}/browser/{settings.cmis_repository_id}",
        "cmisVersionSupported": CMIS_VERSION_SUPPORTED,
        "changesIncomplete": True,
        "capabilities": {
            "capabilityContentStreamUpdatability": "anytime",
            "capabilityChanges": "none",
            "capabilityRenditions": "read",
            "capabilityGetDescendants": True,
            "capabilityGetFolderTree": True,
            "capabilityMultifiling": False,
            "capabilityUnfiling": False,
            "capabilityVersionSpecificFiling": False,
            "capabilityPWCSearchable": False,
            "capabilityPWCUpdatable": True,
            "capabilityOrderBy": "none",
            "capabilityAllVersionsSearchable": False,
            "capabilityQuery": "none",
            "capabilityJoin": "none",
            "capabilityACL": "none",
        },
    }


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() == "true"


def _typed(properties: dict, node, actor: str) -> dict:
    """`cmis:objectTypeId` and the `ogdoc:*` attribute values of an object
    with an object type (P105-S31)."""
    if node.object_type_id is None:
        return properties
    try:
        object_type = _types.get(node.object_type_id, actor)
    except CmisError:
        return properties  # a type deleted since; the object stays readable
    properties["cmis:objectTypeId"] = type_id(node.object_type_id)
    properties.update(attribute_properties(object_type, node.attributes))
    return properties


def _folder_envelope(folder, *, actor: str, with_actions: bool = False) -> dict:
    envelope = {
        "succinctProperties": _typed(
            folder_properties(
                folder, path=compute_folder_path(_tree, folder, x_dms_principal=actor)
            ),
            folder,
            actor,
        )
    }
    if with_actions:
        envelope["allowableActions"] = allowable_actions(
            "folder",
            _backend.effective_permissions(actor, folder.id),
            is_root=folder.id == _tree.root_folder_id,
        )
    return envelope


def _document_envelope(
    document, *, actor: str, version: dict | None = None, with_actions: bool = False
) -> dict:
    lock = _tree.get_lock(document.id, x_dms_principal=actor)
    envelope = {
        "succinctProperties": _typed(
            document_properties(
                document,
                is_checked_out=lock is not None,
                checked_out_by=lock.locked_by if lock else None,
                version=version,
            ),
            document,
            actor,
        )
    }
    if with_actions:
        latest = version is None or version["version_number"] == document.current_version_number
        envelope["allowableActions"] = allowable_actions(
            "document",
            _backend.effective_permissions(actor, document.id),
            latest=latest,
            checked_out=lock is not None,
            checked_out_by_me=lock is not None and lock.locked_by == actor,
        )
    return envelope


def _object_envelope_for(resolved: ResolvedObject, *, actor: str, with_actions=False) -> dict:
    if resolved.kind == "folder":
        return _folder_envelope(resolved.folder, actor=actor, with_actions=with_actions)
    return _document_envelope(resolved.document, actor=actor, with_actions=with_actions)


# --- Reading (GET, cmisselector) -----------------------------------------


def _page(items: list, params) -> tuple[list, bool]:
    """`maxItems`/`skipCount` (2.2.1.1): a window on the full list."""
    try:
        skip = max(0, int(params.get("skipCount") or 0))
        max_items = params.get("maxItems")
        limit = int(max_items) if max_items not in (None, "") else None
    except ValueError as exc:
        raise CmisError("invalidArgument", "maxItems/skipCount müssen Zahlen sein") from exc
    window = items[skip:] if limit is None else items[skip : skip + max(0, limit)]
    return window, skip + len(window) < len(items)


def _default_selector(resolved: ResolvedObject) -> str:
    return "children" if resolved.kind == "folder" else "content"


def _require_folder(resolved: ResolvedObject, selector: str) -> None:
    if resolved.kind != "folder":
        raise CmisError("invalidArgument", f"cmisselector={selector} ist nur für Ordner gültig")


def _require_document(resolved: ResolvedObject, selector: str) -> None:
    if resolved.kind != "document":
        raise CmisError("invalidArgument", f"cmisselector={selector} ist nur für Dokumente gültig")


def _get_children(resolved: ResolvedObject, params, *, actor: str) -> dict:
    _require_folder(resolved, "children")
    with_actions = _truthy(params.get("includeAllowableActions"))
    folders, documents = _tree.list_children(resolved.folder.id, x_dms_principal=actor)
    items = [("folder", f) for f in folders] + [("document", d) for d in documents]
    window, has_more = _page(items, params)
    objects = []
    for kind, node in window:
        if kind == "folder":
            envelope = _folder_envelope(node, actor=actor, with_actions=with_actions)
            segment = node.name
        else:
            envelope = _document_envelope(node, actor=actor, with_actions=with_actions)
            segment = node.title
        objects.append({"object": envelope, "pathSegment": segment})
    return {"objects": objects, "hasMoreItems": has_more, "numItems": len(items)}


def _tree_of(folder, *, actor: str, depth: int, folders_only: bool, budget: list[int]) -> list:
    """getDescendants/getFolderTree (2.2.3.2/2.2.3.3) as the Browser
    Binding's nested `objectInFolderContainer` list."""
    if depth == 0 or budget[0] <= 0:
        return []
    subfolders, documents = _tree.list_children(folder.id, x_dms_principal=actor)
    result = []
    for child in subfolders:
        if budget[0] <= 0:
            break
        budget[0] -= 1
        result.append(
            {
                "object": {
                    "object": _folder_envelope(child, actor=actor),
                    "pathSegment": child.name,
                },
                "children": _tree_of(
                    child, actor=actor, depth=depth - 1, folders_only=folders_only, budget=budget
                ),
            }
        )
    if not folders_only:
        for document in documents:
            if budget[0] <= 0:
                break
            budget[0] -= 1
            result.append(
                {
                    "object": {
                        "object": _document_envelope(document, actor=actor),
                        "pathSegment": document.title,
                    }
                }
            )
    return result


def _get_tree(resolved: ResolvedObject, params, *, actor: str, folders_only: bool) -> list:
    _require_folder(resolved, "foldertree" if folders_only else "descendants")
    try:
        depth = int(params.get("depth") or 2)
    except ValueError as exc:
        raise CmisError("invalidArgument", "depth muss eine Zahl sein") from exc
    if depth == 0 or depth < -1:
        raise CmisError("invalidArgument", "depth muss -1 oder mindestens 1 sein")
    limit = settings.cmis_max_tree_depth
    depth = limit if depth == -1 else min(depth, limit)
    return _tree_of(
        resolved.folder,
        actor=actor,
        depth=depth,
        folders_only=folders_only,
        budget=[settings.cmis_max_tree_objects],
    )


def _get_parents(resolved: ResolvedObject, *, actor: str) -> list:
    """getObjectParents (2.2.3.5): the one parent folder (OG Doc files every
    object once), with the object's name in it."""
    if resolved.kind == "folder":
        if resolved.folder.id == _tree.root_folder_id or resolved.folder.parent_id is None:
            return []
        parent = _tree.get_folder(resolved.folder.parent_id, x_dms_principal=actor)
        segment = resolved.folder.name
    else:
        if not resolved.document.folder_id:
            return []
        parent = _tree.get_folder(resolved.document.folder_id, x_dms_principal=actor)
        segment = resolved.document.title
    return [{"object": _folder_envelope(parent, actor=actor), "relativePathSegment": segment}]


def _get_folder_parent(resolved: ResolvedObject, *, actor: str) -> dict:
    """getFolderParent (2.2.3.4); the root has none."""
    _require_folder(resolved, "parent")
    if resolved.folder.id == _tree.root_folder_id or resolved.folder.parent_id is None:
        raise CmisError("invalidArgument", "Der Wurzelordner hat keinen übergeordneten Ordner")
    return _folder_envelope(
        _tree.get_folder(resolved.folder.parent_id, x_dms_principal=actor), actor=actor
    )


def _get_versions(resolved: ResolvedObject, *, actor: str) -> list:
    """getAllVersions (2.2.7.6): newest first; the latest keeps the plain id."""
    _require_document(resolved, "versions")
    document = resolved.document
    return [
        _document_envelope(document, actor=actor, version=version)
        for version in _backend.versions(document.id, actor)
    ]


def _version_of(resolved: ResolvedObject, number: int, actor: str) -> dict | None:
    """The version body for an object id `<document>;<n>`; None for the latest."""
    _require_document(resolved, "object")
    if number == resolved.document.current_version_number:
        return None
    for version in _backend.versions(resolved.document.id, actor):
        if version["version_number"] == number:
            return version
    raise CmisError("objectNotFound", f"Version {number} gibt es nicht")


def _renditions(resolved: ResolvedObject, version: dict | None, *, actor: str) -> list:
    """getRenditions (2.2.4.10): the PDF and image renditions
    rendering-service made for the version."""
    _require_document(resolved, "renditions")
    number = version["version_number"] if version else resolved.document.current_version_number
    return [
        {
            "streamId": rendition["id"],
            "mimetype": rendition["target_content_type"],
            "length": rendition["size_bytes"],
            "kind": "cmis:thumbnail"
            if rendition["target_content_type"].startswith("image/")
            else "pdf",
            "title": rendition["target_filename"],
        }
        for rendition in _backend.renditions(resolved.document.id, number, actor)
    ]


def _get_content(resolved: ResolvedObject, version: dict | None, params, *, actor: str) -> Response:
    _require_document(resolved, "content")
    stream_id = params.get("streamId")
    if stream_id:
        allowed = {r["streamId"] for r in _renditions(resolved, version, actor=actor)}
        if stream_id not in allowed:
            raise CmisError("objectNotFound", f"Keine Rendition {stream_id!r} für dieses Objekt")
        content, media_type = _backend.rendition_content(stream_id, actor)
        return Response(content=content, media_type=media_type)
    if version is not None:
        content, media_type = _backend.version_content(
            resolved.document.id, version["version_number"], actor
        )
        return Response(content=content, media_type=media_type)
    content = _tree.read_document_content(resolved.document.id, x_dms_principal=actor)
    media_type = resolved.document.content_type or "application/octet-stream"
    return Response(content=content, media_type=media_type)


def _handle_read(repository_id: str, path: str, params, actor: str):
    _check_license("read")
    _require_repository(repository_id)
    object_id = params.get("objectId")
    version_number = None
    if object_id:
        object_id, version_number = split_object_id(object_id)
    resolved = resolve_object(_tree, path=path, object_id=object_id, x_dms_principal=actor)
    version = _version_of(resolved, version_number, actor) if version_number else None
    if (params.get("returnVersion") or "").lower() in ("latest", "latestmajor"):
        version = None  # getObjectOfLatestVersion (2.2.7.4)
    selector = (params.get("cmisselector") or _default_selector(resolved)).lower()
    with_actions = _truthy(params.get("includeAllowableActions"))
    if selector == "children":
        return _get_children(resolved, params, actor=actor)
    if selector in ("descendants", "foldertree"):
        return _get_tree(resolved, params, actor=actor, folders_only=selector == "foldertree")
    if selector == "parents":
        return _get_parents(resolved, actor=actor)
    if selector == "parent":
        return _get_folder_parent(resolved, actor=actor)
    if selector == "object":
        if resolved.kind == "document":
            return _document_envelope(
                resolved.document, actor=actor, version=version, with_actions=with_actions
            )
        return _object_envelope_for(resolved, actor=actor, with_actions=with_actions)
    if selector == "versions":
        return _get_versions(resolved, actor=actor)
    if selector == "allowableactions":
        envelope = (
            _document_envelope(resolved.document, actor=actor, version=version, with_actions=True)
            if resolved.kind == "document"
            else _folder_envelope(resolved.folder, actor=actor, with_actions=True)
        )
        return envelope["allowableActions"]
    if selector == "renditions":
        return _renditions(resolved, version, actor=actor)
    if selector == "content":
        return _get_content(resolved, version, params, actor=actor)
    raise CmisError("notSupported", f"cmisselector {selector!r} wird nicht unterstützt")


def _get_checked_out(params, *, actor: str) -> dict:
    """getCheckedOutDocs (2.2.3.6): the caller's own checked-out documents."""
    documents = []
    for body in _backend.checked_out(actor):
        try:
            documents.append(_tree.get_document(body["id"], x_dms_principal=actor))
        except PathNotFoundError:
            continue
    window, has_more = _page(documents, params)
    return {
        "objects": [{"object": _document_envelope(d, actor=actor)} for d in window],
        "hasMoreItems": has_more,
        "numItems": len(documents),
    }


# --- Writing (POST, cmisaction) ---------------------------------------


def _form_properties(form) -> dict[str, str]:
    """`propertyId[i]`/`propertyValue[i]` pairs (5.4.4.3.2), single-valued."""
    properties: dict[str, str] = {}
    index = 0
    while f"propertyId[{index}]" in form:
        value = form.get(f"propertyValue[{index}]")
        properties[str(form[f"propertyId[{index}]"])] = value if isinstance(value, str) else ""
        index += 1
    return properties


def _extract_property(form, name: str) -> str | None:
    return _form_properties(form).get(name)


def _require_name(form) -> str:
    name = _extract_property(form, "cmis:name")
    if not name:
        raise CmisError("invalidArgument", "cmis:name ist erforderlich")
    return name


def _require_content(form) -> UploadFile:
    content = form.get("content")
    if content is None or isinstance(content, str):
        raise CmisError("invalidArgument", "content (Datei) ist erforderlich")
    return content


def _create_type(properties: dict[str, str], base: str, actor: str) -> tuple[int | None, dict]:
    """The object type and attributes for createDocument/createFolder from
    `cmis:objectTypeId` and the `ogdoc:*` properties (P105-S31)."""
    requested = properties.get("cmis:objectTypeId") or base
    object_type_id = object_type_of(requested)
    if object_type_id is None:
        if requested != base:
            raise CmisError("constraint", f"{requested!r} passt nicht zu {base}")
        if any(pid.startswith("ogdoc:") for pid in properties):
            raise CmisError("invalidArgument", "ogdoc-Eigenschaften brauchen einen OG-Doc-Typ")
        return None, {}
    object_type = _types.get(object_type_id, actor)
    expected = "folder" if base == "cmis:folder" else "document"
    if object_type.get("applies_to") != expected:
        raise CmisError("constraint", f"{requested!r} ist kein Typ für {base}")
    return object_type_id, attribute_changes(object_type, properties)


def _apply_properties(target: ResolvedObject, properties: dict[str, str], actor: str):
    """`cmis:name` and the `ogdoc:*` attributes on an existing object
    (updateProperties, checkIn, bulkUpdateProperties). Returns the changed
    folder or document."""
    node = target.folder if target.kind == "folder" else target.document
    # Of the cmis:* properties only the name is writable; the type is fixed
    # once the object exists.
    readonly = sorted(p for p in properties if p.startswith("cmis:") and p != "cmis:name")
    if readonly:
        raise CmisError("constraint", f"Nur lesbar: {', '.join(readonly)}")
    object_type = _types.get(node.object_type_id, actor) if node.object_type_id else None
    changes = attribute_changes(object_type, properties)
    if changes:
        merged = {**node.attributes, **changes}
        merged = {k: v for k, v in merged.items() if v is not None}
        if target.kind == "folder":
            node = _tree.update_folder_attributes(node.id, merged, x_dms_principal=actor)
        else:
            node = _tree.update_document_attributes(node.id, merged, x_dms_principal=actor)
    name = properties.get("cmis:name")
    if name:
        if target.kind == "folder" and name != node.name:
            node = _tree.move_folder(node.id, new_name=name, x_dms_principal=actor)
        elif target.kind == "document" and name != node.title:
            node = _tree.move_document(node.id, new_title=name, x_dms_principal=actor)
    return node


def _do_create_document(target: ResolvedObject, form, actor: str) -> tuple[dict, int]:
    if target.kind != "folder":
        raise CmisError("invalidArgument", "createDocument braucht einen Ordner als Ziel")
    properties = _form_properties(form)
    name = _require_name(form)
    object_type_id, attributes = _create_type(properties, "cmis:document", actor)
    upload = _require_content(form)
    document = _tree.write_document(
        folder_id=target.folder.id,
        filename=name,
        content=upload.file.read(),
        content_type=upload.content_type,
        created_by=actor,
        x_dms_principal=actor,
        object_type_id=object_type_id,
        attributes=attributes,
    )
    return _document_envelope(document, actor=actor), 201


def _do_create_folder(target: ResolvedObject, form, actor: str) -> tuple[dict, int]:
    if target.kind != "folder":
        raise CmisError("invalidArgument", "createFolder braucht einen Ordner als Ziel")
    properties = _form_properties(form)
    name = _require_name(form)
    object_type_id, attributes = _create_type(properties, "cmis:folder", actor)
    try:
        folder = _tree.create_folder(
            parent_id=target.folder.id,
            name=name,
            created_by=actor,
            x_dms_principal=actor,
            object_type_id=object_type_id,
            attributes=attributes,
        )
    except PathNotFoundError as exc:
        raise CmisError("objectNotFound", str(exc)) from exc
    return _folder_envelope(folder, actor=actor), 201


def _do_update(target: ResolvedObject, form, actor: str) -> tuple[dict, int]:
    """updateProperties (2.2.4.12): `cmis:name` and the type's attributes
    (P105-S31)."""
    node = _apply_properties(target, _form_properties(form), actor)
    if target.kind == "folder":
        return _folder_envelope(node, actor=actor), 200
    return _document_envelope(node, actor=actor), 200


def _do_move(target: ResolvedObject, form, actor: str) -> tuple[dict, int]:
    target_folder_id = form.get("targetFolderId")
    if not target_folder_id:
        raise CmisError("invalidArgument", "targetFolderId ist erforderlich")
    try:
        if target.kind == "folder":
            folder = _tree.move_folder(
                target.folder.id, new_parent_id=target_folder_id, x_dms_principal=actor
            )
            return _folder_envelope(folder, actor=actor), 201
        document = _tree.move_document(
            target.document.id, new_folder_id=target_folder_id, x_dms_principal=actor
        )
        return _document_envelope(document, actor=actor), 201
    except PathNotFoundError as exc:
        raise CmisError("objectNotFound", str(exc)) from exc


def _do_delete(target: ResolvedObject, form, actor: str) -> tuple[dict, int]:
    if target.kind == "folder":
        # `folder-service`'s hard delete now also rejects a folder with
        # active documents server-side (Phase 51 Session 3, closing the gap
        # this comment used to describe - `docs/services/cmis-connector.md`
        # "Deliberate Limitations" has the full history), but only with a
        # plain `409`, not a CMIS-shaped `constraint` error - this check
        # stays, now as the thing that actually produces the correct CMIS
        # error taxonomy rather than as the only thing preventing the
        # orphaning in the first place.
        subfolders, documents = _tree.list_children(target.folder.id, x_dms_principal=actor)
        if subfolders or documents:
            raise CmisError("constraint", "Ordner ist nicht leer")
        _tree.delete_folder(target.folder.id, x_dms_principal=actor)
    else:
        _tree.delete_document(target.document.id, deleted_by=actor, x_dms_principal=actor)
    return {}, 200


def _cascade_delete_folder(folder, actor: str) -> None:
    folders, documents = _tree.list_children(folder.id, x_dms_principal=actor)
    for document in documents:
        _tree.delete_document(document.id, deleted_by=actor, x_dms_principal=actor)
    for child in folders:
        _cascade_delete_folder(child, actor)
    _tree.delete_folder(folder.id, x_dms_principal=actor)


def _do_delete_tree(target: ResolvedObject, form, actor: str) -> tuple[dict, int]:
    if target.kind != "folder":
        raise CmisError("invalidArgument", "deleteTree ist nur für Ordner gültig")
    _cascade_delete_folder(target.folder, actor)
    return {}, 200


def _do_set_content(target: ResolvedObject, form, actor: str) -> tuple[dict, int]:
    if target.kind != "document":
        raise CmisError("invalidArgument", "setContent ist nur für Dokumente gültig")
    upload = _require_content(form)
    document = _tree.write_document(
        folder_id=target.document.folder_id,
        filename=target.document.title,
        content=upload.file.read(),
        content_type=upload.content_type,
        created_by=actor,
        existing_document_id=target.document.id,
        expected_base_version_number=target.document.current_version_number,
        x_dms_principal=actor,
    )
    return _document_envelope(document, actor=actor), 201


def _do_check_out(target: ResolvedObject, form, actor: str) -> tuple[dict, int]:
    """No separate PWC object: `document-service` has no concept of a "Working
    Copy" as a standalone entity - the real document-service lock
    (4.2) takes on exactly the role that CMIS attributes to the PWC mechanism
    (no write access by others until checkin/cancelCheckout). The
    returned "PWC" object ID is therefore deliberately identical to the
    original document ID, see docs/services/cmis-connector.md."""
    if target.kind != "document":
        raise CmisError("invalidArgument", "checkOut ist nur für Dokumente gültig")
    try:
        _tree.acquire_lock(
            target.document.id,
            locked_by=actor,
            session_id=f"cmis:{actor}",
            x_dms_principal=actor,
        )
    except LockConflictError as exc:
        raise CmisError("updateConflict", "Dokument ist bereits ausgecheckt") from exc
    return {
        "succinctProperties": document_properties(
            target.document, is_checked_out=True, checked_out_by=actor
        )
    }, 201


def _do_cancel_check_out(target: ResolvedObject, form, actor: str) -> tuple[dict, int]:
    if target.kind != "document":
        raise CmisError("invalidArgument", "cancelCheckOut ist nur für Dokumente gültig")
    _tree.release_lock(target.document.id, released_by=actor, x_dms_principal=actor)
    return {}, 200


def _do_check_in(target: ResolvedObject, form, actor: str) -> tuple[dict, int]:
    """checkIn (2.2.7.3) with optional content and properties (P105-S30).
    Without new content the current content becomes the next version, so
    the series still gains a version, as CMIS expects; `cmis:name` renames.
    Releases the lock in any case."""
    if target.kind != "document":
        raise CmisError("invalidArgument", "checkIn ist nur für Dokumente gültig")
    upload = form.get("content")
    comment = form.get("checkinComment")
    document = target.document
    try:
        if upload is None or isinstance(upload, str):
            content = _tree.read_document_content(document.id, x_dms_principal=actor)
            content_type = document.content_type
        else:
            content = upload.file.read()
            content_type = upload.content_type
        document = _tree.write_document(
            folder_id=document.folder_id,
            filename=document.title,
            content=content,
            content_type=content_type,
            created_by=actor,
            existing_document_id=document.id,
            expected_base_version_number=document.current_version_number,
            comment=comment if isinstance(comment, str) else None,
            x_dms_principal=actor,
        )
        properties = _form_properties(form)
        if properties:
            document = _apply_properties(
                ResolvedObject(kind="document", folder=None, document=document, path=target.path),
                properties,
                actor,
            )
    finally:
        _tree.release_lock(target.document.id, released_by=actor, x_dms_principal=actor)
    return _document_envelope(document, actor=actor), 201


_ACTIONS: dict[str, Callable[[ResolvedObject, object, str], tuple[dict, int]]] = {
    "createdocument": _do_create_document,
    "createfolder": _do_create_folder,
    "update": _do_update,
    "move": _do_move,
    "delete": _do_delete,
    "deletetree": _do_delete_tree,
    "setcontent": _do_set_content,
    "checkout": _do_check_out,
    "cancelcheckout": _do_cancel_check_out,
    "checkin": _do_check_in,
}


def _dispatch_write(
    handler, path: str, object_id: str | None, form, actor: str
) -> tuple[dict, int]:
    _check_license("write")
    version_number = None
    if object_id:
        object_id, version_number = split_object_id(object_id)
    target = resolve_object(_tree, path=path, object_id=object_id, x_dms_principal=actor)
    if (
        version_number is not None
        and target.kind == "document"
        and version_number != target.document.current_version_number
    ):
        raise CmisError("versioning", "Eine ältere Version kann nicht geändert werden")
    return handler(target, form, actor)


async def _handle_write(
    repository_id: str, path: str, url_object_id: str | None, request: Request, actor: str
) -> JSONResponse:
    """`await request.form()` is a Starlette `async`-only API (streams
    the multipart body), whereas the actual `DmsTreeClient` call is
    deliberately synchronous (see its docstring) - `asyncio.to_thread()` offloads
    it from the event loop thread instead of blocking it directly in this `async def`
    (the same pattern, recorded as a future precedent in ADR 0034).

    `objectId` can be passed either as a URL query parameter (5.3.4, addresses
    the target folder of the request URL itself for `createDocument`/`createFolder`)
    or as a form control (5.4.4.3.3, addresses the object to operate on
    for `update`/`move`/`delete`/...) - the form control takes precedence
    if both are present."""
    _require_repository(repository_id)
    form = await request.form()
    action = str(form.get("cmisaction") or "").strip().lower()
    if not action:
        raise CmisError("invalidArgument", "cmisaction fehlt")
    handler = _ACTIONS.get(action)
    if handler is None:
        raise CmisError("notSupported", f"cmisaction {action!r} wird nicht unterstützt")
    form_object_id = form.get("objectId")
    object_id = (
        form_object_id if isinstance(form_object_id, str) and form_object_id else url_object_id
    )
    result, status_code = await asyncio.to_thread(
        _dispatch_write, handler, path, object_id, form, actor
    )
    return JSONResponse(status_code=status_code, content=result)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Sensor concept (10.1, full rollout): a fresh `SensorConfigClient` per
    # startup, bound into the module-level `sensor_config_proxy` (its httpx
    # client can't outlive the event loop it was first used on, see
    # `SensorConfigProxy`'s docstring) - not a module-level client itself.
    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("cmis-connector"),
        capabilities=_DESCRIPTOR.as_capability_list(),
        sensors=http_sensor_declarations(),
    )

    logger.info("cmis_connector_startup_completed")
    yield

    sensor_config_proxy.unbind()
    await bounded_shutdown_step(
        "app.state.sensor_config_client.stop", app.state.sensor_config_client.stop()
    )
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    _tree.close()
    _backend.close()
    _types.close()
    _license_client.close()
    _auth_client.close()


app = FastAPI(
    title=settings.service_name, version=component_version("cmis-connector"), lifespan=lifespan
)
setup_observability(app, settings)
register_exception_handlers(app)

# Sensor concept (10.1, full rollout): must run at module level, right
# after `app` is constructed - see bootstrap_http_sensors's docstring
# for why this can't move into `lifespan` (FastAPI forbids adding
# middleware once the app has started).
sensor_config_proxy, sensor_registry, _http_requests_sensor, _http_duration_sensor = (
    bootstrap_http_sensors(app, settings.service_name)
)


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "service": settings.service_name}


@app.get("/metrics")
def get_metrics() -> Response:
    body, content_type = metrics_payload(app.state.sensor_registry)
    return Response(content=body, media_type=content_type)


@app.get("/browser")
def get_repositories(actor: str = Depends(require_actor)) -> dict:
    _check_license("read")
    return {settings.cmis_repository_id: _repository_info()}


def _type_page(type_ids: list[str], params, actor: str) -> dict:
    with_properties = _truthy(params.get("includePropertyDefinitions"))
    window, has_more = _page(type_ids, params)
    return {
        "types": [_types.definition(t, actor, with_properties=with_properties) for t in window],
        "hasMoreItems": has_more,
        "numItems": len(type_ids),
    }


def _type_descendants(params, actor: str) -> list:
    """getTypeDescendants (2.2.2.4): base types -> OG Doc types (two levels)."""
    root = params.get("typeId") or None
    try:
        depth = int(params.get("depth") or -1)
    except ValueError as exc:
        raise CmisError("invalidArgument", "depth muss eine Zahl sein") from exc
    if depth == 0 or depth < -1:
        raise CmisError("invalidArgument", "depth muss -1 oder mindestens 1 sein")
    with_properties = _truthy(params.get("includePropertyDefinitions"))

    def level(parent: str | None, remaining: int) -> list:
        if remaining == 0:
            return []
        return [
            {
                "type": _types.definition(child, actor, with_properties=with_properties),
                "children": level(child, remaining - 1),
            }
            for child in _types.children_of(parent, actor)
        ]

    return level(root, depth)


def _repository_selector(params, actor: str):
    selector = (params.get("cmisselector") or "repositoryinfo").lower()
    if selector == "repositoryinfo":
        return _repository_info()
    if selector == "checkedout":
        return _get_checked_out(params, actor=actor)
    if selector == "typechildren":
        return _type_page(_types.children_of(params.get("typeId") or None, actor), params, actor)
    if selector == "typedescendants":
        return _type_descendants(params, actor)
    if selector == "typedefinition":
        type_id_param = params.get("typeId")
        if not type_id_param:
            raise CmisError("invalidArgument", "typeId fehlt")
        return _types.definition(type_id_param, actor)
    raise CmisError("notSupported", f"cmisselector {selector!r} wird nicht unterstützt")


@app.get("/browser/{repository_id}")
def get_repository(repository_id: str, request: Request, actor: str = Depends(require_actor)):
    _check_license("read")
    _require_repository(repository_id)
    return _repository_selector(request.query_params, actor)


def _bulk_update(form, actor: str) -> list:
    """bulkUpdateProperties (2.2.4.14): the same properties on every
    `objectId[i]`; objects that fail are left out of the answer."""
    _check_license("write")
    properties = _form_properties(form)
    done = []
    index = 0
    while f"objectId[{index}]" in form:
        object_id, version_number = split_object_id(str(form[f"objectId[{index}]"]))
        index += 1
        try:
            target = resolve_object(_tree, path="", object_id=object_id, x_dms_principal=actor)
            if (
                version_number is not None
                and target.kind == "document"
                and (version_number != target.document.current_version_number)
            ):
                continue
            _apply_properties(target, properties, actor)
        except (CmisError, PathNotFoundError, httpx.HTTPStatusError):
            continue
        done.append({"id": object_id, "newId": object_id, "changeToken": None})
    return done


@app.post("/browser/{repository_id}")
async def post_repository(
    repository_id: str, request: Request, actor: str = Depends(require_actor)
) -> JSONResponse:
    _require_repository(repository_id)
    form = await request.form()
    action = str(form.get("cmisaction") or "").strip().lower()
    if action != "bulkupdate":
        raise CmisError(
            "notSupported", f"cmisaction {action!r} am Repository wird nicht unterstützt"
        )
    return JSONResponse(await asyncio.to_thread(_bulk_update, form, actor))


@app.get("/browser/{repository_id}/root")
def get_root_object(repository_id: str, request: Request, actor: str = Depends(require_actor)):
    return _handle_read(repository_id, "", request.query_params, actor)


@app.get("/browser/{repository_id}/root/{path:path}")
def get_object_by_path(
    repository_id: str, path: str, request: Request, actor: str = Depends(require_actor)
):
    return _handle_read(repository_id, path, request.query_params, actor)


@app.post("/browser/{repository_id}/root")
async def post_root_object(
    repository_id: str,
    request: Request,
    objectId: str | None = None,
    actor: str = Depends(require_actor),
) -> JSONResponse:
    return await _handle_write(repository_id, "", objectId, request, actor)


@app.post("/browser/{repository_id}/root/{path:path}")
async def post_object_by_path(
    repository_id: str,
    path: str,
    request: Request,
    objectId: str | None = None,
    actor: str = Depends(require_actor),
) -> JSONResponse:
    return await _handle_write(repository_id, path, objectId, request, actor)
