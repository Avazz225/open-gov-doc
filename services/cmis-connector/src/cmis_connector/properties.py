"""Translation of `TreeFolder`/`TreeDocument` (dms-connector-sdk) to the
CMIS 1.1 object representation (5.2.11 Succinct Representation of Properties)
- this reference implementation delivers EXCLUSIVELY the succinct format
  (flat `succinctProperties`, no type-annotated `properties` objects),
  see docs/services/cmis-connector.md "Deliberate Limitations". Real CMIS clients
  commonly use `succinct=true` anyway to reduce message sizes (5.2.11)."""

from datetime import UTC, datetime

from dms_connector_sdk import TreeDocument, TreeFolder

CMIS_VERSION_SUPPORTED = "1.1"


# CMIS datetime -> JSON number (milliseconds since 1970-01-01 UTC), verbatim from
# 5.2.4 "Mapping Schema Elements to JSON". `None` stays `None` (5.2.7
# "Properties in a value not set state") - e.g. for the root, whose
# `TreeFolder` is deliberately constructed without `created_by`/`created_at`
# (see dms_tree_client.resolve_path).
def _to_cmis_datetime(value: datetime | None) -> int | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return int(value.timestamp() * 1000)


def folder_properties(folder: TreeFolder, *, path: str) -> dict:
    return {
        "cmis:objectId": folder.id,
        "cmis:objectTypeId": "cmis:folder",
        "cmis:baseTypeId": "cmis:folder",
        "cmis:name": folder.name or "/",
        "cmis:path": path,
        "cmis:parentId": folder.parent_id,
        "cmis:createdBy": folder.created_by,
        "cmis:creationDate": _to_cmis_datetime(folder.created_at),
        # `TreeFolder` does not carry its own `updated_at` timestamp
        # (folder-service only knows `created_at`, see FolderOut) - the
        # creation time is deliberately also output as the last modification
        # time instead of a made-up value.
        "cmis:lastModifiedBy": folder.created_by,
        "cmis:lastModificationDate": _to_cmis_datetime(folder.created_at),
        "cmis:changeToken": None,
        "cmis:description": None,
        "cmis:secondaryObjectTypeIds": [],
        "cmis:allowedChildObjectTypeIds": ["cmis:folder", "cmis:document"],
    }


VERSION_SEPARATOR = ";"


def version_object_id(document_id: str, version_number: int) -> str:
    """An older version's object id (P105-S30): `<document id>;<number>`. The
    latest version keeps the plain document id, as before."""
    return f"{document_id}{VERSION_SEPARATOR}{version_number}"


def split_object_id(object_id: str) -> tuple[str, int | None]:
    base, sep, number = object_id.partition(VERSION_SEPARATOR)
    if sep and number.isdigit():
        return base, int(number)
    return object_id, None


def document_properties(
    document: TreeDocument,
    *,
    is_checked_out: bool,
    checked_out_by: str | None,
    version: dict | None = None,
) -> dict:
    """The document as CMIS object. With `version` (a `DocumentVersionOut`
    body) the object is that version of the series (P105-S30): its own id,
    label, author, date, size and comment; `cmis:isLatestVersion` tells
    which one is current."""
    latest = version is None or version["version_number"] == document.current_version_number
    number = version["version_number"] if version else document.current_version_number
    object_id = document.id if latest else version_object_id(document.id, number)
    has_stream = version is not None or document.has_content
    created_at = datetime.fromisoformat(version["created_at"]) if version else document.updated_at
    return {
        "cmis:objectId": object_id,
        "cmis:objectTypeId": "cmis:document",
        "cmis:baseTypeId": "cmis:document",
        "cmis:name": document.title,
        "cmis:createdBy": document.created_by,
        "cmis:creationDate": _to_cmis_datetime(document.created_at),
        "cmis:lastModifiedBy": version["created_by"] if version else document.created_by,
        "cmis:lastModificationDate": _to_cmis_datetime(created_at),
        "cmis:changeToken": None,
        "cmis:description": None,
        "cmis:secondaryObjectTypeIds": [],
        # A paper item (P108-S6) has no content stream: the three stay unset.
        "cmis:contentStreamLength": (
            version["size_bytes"] if version else document.size_bytes if has_stream else None
        ),
        "cmis:contentStreamMimeType": (
            version["content_type"] if version else document.content_type
        ),
        "cmis:contentStreamFileName": (
            version["filename"] if version else document.title if has_stream else None
        ),
        "cmis:contentStreamId": None,
        "cmis:versionSeriesId": document.id,
        "cmis:versionLabel": str(number),
        "cmis:checkinComment": version.get("comment") if version else None,
        # Every OG Doc version is a full version (no minor/major split).
        "cmis:isLatestVersion": latest,
        "cmis:isMajorVersion": True,
        "cmis:isLatestMajorVersion": latest,
        # An older version can't be changed (only the series' latest can).
        "cmis:isImmutable": not latest,
        "cmis:isPrivateWorkingCopy": False,
        "cmis:isVersionSeriesCheckedOut": is_checked_out,
        "cmis:versionSeriesCheckedOutBy": checked_out_by,
        # No separate PWC object (see `main.py` checkOut) - the
        # working copy ID is deliberately identical to the original document ID.
        "cmis:versionSeriesCheckedOutId": document.id if is_checked_out else None,
    }


_ALL_ACTIONS = (
    "canDeleteObject",
    "canUpdateProperties",
    "canGetFolderTree",
    "canGetProperties",
    "canGetObjectRelationships",
    "canGetObjectParents",
    "canGetFolderParent",
    "canGetDescendants",
    "canMoveObject",
    "canDeleteContentStream",
    "canCheckOut",
    "canCancelCheckOut",
    "canCheckIn",
    "canSetContentStream",
    "canGetAllVersions",
    "canAddObjectToFolder",
    "canRemoveObjectFromFolder",
    "canGetContentStream",
    "canApplyPolicy",
    "canGetAppliedPolicies",
    "canRemovePolicy",
    "canGetChildren",
    "canCreateDocument",
    "canCreateFolder",
    "canCreateRelationship",
    "canCreateItem",
    "canDeleteTree",
    "canGetRenditions",
    "canGetACL",
    "canApplyACL",
)


def allowable_actions(
    kind: str,
    permissions: set[str],
    *,
    is_root: bool = False,
    latest: bool = True,
    checked_out: bool = False,
    checked_out_by_me: bool = False,
) -> dict:
    """CMIS allowable actions (2.2.1.2.2.6) from OG Doc's effective
    permissions on the object (P105-S30). Policies, relationships,
    multi-filing and ACL writing are not supported, so always false."""
    granted: set[str] = set()
    if kind == "folder":
        if "folder.read" in permissions:
            granted |= {
                "canGetProperties",
                "canGetChildren",
                "canGetDescendants",
                "canGetFolderTree",
                "canGetObjectParents",
            }
            if not is_root:
                granted.add("canGetFolderParent")
        if "folder.write" in permissions:
            granted |= {"canCreateDocument", "canCreateFolder", "canGetACL"}
            if not is_root:
                granted |= {"canUpdateProperties", "canMoveObject"}
        if "folder.delete" in permissions and not is_root:
            granted |= {"canDeleteObject", "canDeleteTree"}
    else:
        if "document.read" in permissions:
            granted |= {
                "canGetProperties",
                "canGetContentStream",
                "canGetAllVersions",
                "canGetObjectParents",
                "canGetRenditions",
            }
        if "document.write" in permissions:
            granted.add("canGetACL")
        if "document.write" in permissions and latest:
            granted |= {"canUpdateProperties", "canMoveObject", "canDeleteObject"}
            if not checked_out:
                granted |= {"canCheckOut", "canSetContentStream"}
            if checked_out_by_me:
                granted |= {"canCheckIn", "canCancelCheckOut", "canSetContentStream"}
    return {action: action in granted for action in _ALL_ACTIONS}
