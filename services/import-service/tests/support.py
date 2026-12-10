"""Test helpers shared by the test modules (importable: conftest adds this
directory to sys.path)."""

import hashlib


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeUpstream:
    """folder-, document- and object-type-service in memory, recording who
    acted. `fail_once` makes the next upload of a title fail once."""

    def __init__(self, types: list[dict] | None = None) -> None:
        self.folders: dict[str, dict] = {"target": {"id": "target", "name": "Ziel", "parent": None}}
        self.documents: dict[str, dict] = {}
        self.types = types or []
        self.fail_once: set[str] = set()
        self.corrupt: set[str] = set()
        self.actors: set[str] = set()
        self.validate_errors: dict[str, list[str]] = {}
        # P108-S3: value lists by name.
        self.value_lists: dict[str, dict] = {}
        # P108-S5b: contacts handed to contact-service.
        self.contact_imports: list[tuple] = []
        # P105-S3: permission-service and the user directory.
        self.roles_list = [
            {"id": 1, "name": "Lesen"},
            {"id": 2, "name": "Bearbeiten"},
            {"id": 3, "name": "Vollzugriff"},
        ]
        self.groups_list = [{"id": "g-1", "name": "Bauamt"}]
        # User name and user id → user id.
        self.users: dict[str, str] | None = {name: name for name in ("alice", "bob", "carol")}
        self.granted: list[dict] = []
        self.resources: dict[str, str] = {}
        self.assignment_status = "created"
        self.approval_required = False
        self.approvals: dict[str, dict] = {}
        # Records discarding refuses, with the reason.
        self.discard_blockers: dict[str, str] = {}

    async def close(self) -> None:
        pass

    async def get_folder(self, folder_id, actor):
        from import_service.clients import UpstreamError

        if folder_id not in self.folders:
            raise UpstreamError("404: Ordner fehlt", 404)
        return self.folders[folder_id]

    async def folder_children(self, folder_id, actor):
        return [f for f in self.folders.values() if f["parent"] == folder_id]

    async def create_folder(self, name, parent_id, actor):
        self.actors.add(actor)
        folder_id = f"f{len(self.folders)}"
        self.folders[folder_id] = {"id": folder_id, "name": name, "parent": parent_id}
        return self.folders[folder_id]

    async def create_document(self, **kwargs):
        from import_service.clients import UpstreamError

        self.actors.add(kwargs["actor"])
        if kwargs["title"] in self.fail_once:
            self.fail_once.discard(kwargs["title"])
            raise UpstreamError("503: Virenscan-Dienst nicht erreichbar", 503)
        data = kwargs["file"].read_bytes()
        document_id = f"d{len(self.documents)}"
        self.documents[document_id] = {
            **kwargs,
            "id": document_id,
            "versions": [
                {
                    "version_number": 1,
                    "checksum_sha256": sha(
                        data + (b"x" if kwargs["title"] in self.corrupt else b"")
                    ),
                    "is_conflict": False,
                    "provenance": kwargs["version_provenance"],
                }
            ],
        }
        return {"id": document_id}

    async def create_paper_document(self, **kwargs):
        """P108-S6b: a paper item, without versions."""
        self.actors.add(kwargs["actor"])
        document_id = f"d{len(self.documents)}"
        self.documents[document_id] = {**kwargs, "id": document_id, "medium": "paper",
                                       "versions": []}  # fmt: skip
        return {"id": document_id}

    async def add_version(self, **kwargs):
        document = self.documents[kwargs["document_id"]]
        assert kwargs["base_version"] == len(document["versions"])
        data = kwargs["file"].read_bytes()
        document["versions"].append(
            {
                "version_number": len(document["versions"]) + 1,
                "checksum_sha256": sha(data),
                "is_conflict": False,
                "provenance": kwargs["provenance"],
                "comment": kwargs["comment"],
            }
        )
        return {"version": document["versions"][-1]}

    async def versions(self, document_id, actor):
        return self.documents[document_id]["versions"]

    async def object_types(self):
        return self.types

    async def value_list(self, name):
        return self.value_lists.get(name)

    async def import_contacts(self, target_kind, target_id, entries, actor):
        self.contact_imports.append((target_kind, target_id, entries, actor))
        return {"created": len(entries), "matched": 0, "linked": len(entries), "errors": []}

    async def validate(self, object_type_id, *, name, attributes, parent_object_type_id):
        return self.validate_errors.get(name, [])

    # --- P105-S3 -------------------------------------------------------------

    async def roles(self):
        return self.roles_list

    async def groups(self):
        return self.groups_list

    async def user_directory(self):
        return self.users

    async def ensure_resource(self, resource_id, parent_id, resource_type):
        self.resources[resource_id] = parent_id

    async def assignments(self, resource_id):
        return [
            {
                "principal_type": a["principal_type"],
                "principal_id": a["principal_id"],
                "role_id": a["role_id"],
            }
            for a in self.granted
            if a["resource_id"] == resource_id
        ]

    async def assign_role(self, **kwargs):
        self.granted.append(kwargs)
        if self.assignment_status == "pending_approval":
            return {"status": "pending_approval", "approval_request_id": "ar-1"}
        return {"status": "created", "role_assignment": {"id": len(self.granted)}}

    async def requires_approval(self, action_type):
        return self.approval_required

    async def request_approval(self, *, action_type, payload, actor):
        request_id = f"req-{len(self.approvals) + 1}"
        self.approvals[request_id] = {
            "id": request_id,
            "action_type": action_type,
            "payload": payload,
            "initiated_by": actor,
            "status": "pending",
            "approved_by": None,
            "rejected_by": None,
            "reason": None,
        }
        return self.approvals[request_id]

    async def approval_request(self, request_id):
        return self.approvals[request_id]

    async def discard_documents(self, *, run_id, documents, folder_ids, dry_run, actor):
        blockers = [
            {"document_id": d, "title": self.documents[d]["title"], "reason": reason}
            for d, reason in self.discard_blockers.items()
            if d in documents and d in self.documents
        ]
        missing = [d for d in documents if d not in self.documents]
        if dry_run or blockers:
            return {"blockers": blockers, "discarded": [], "missing": missing}
        for document_id in documents:
            self.documents.pop(document_id, None)
        return {
            "blockers": [],
            "discarded": [d for d in documents if d not in missing],
            "missing": missing,
        }

    async def discard_folders(self, *, run_id, root_folder_id, folder_ids, dry_run, actor):
        blockers = [
            {"folder_id": f, "name": self.folders[f]["name"], "reason": reason}
            for f, reason in self.discard_blockers.items()
            if f in self.folders
        ]
        if dry_run or blockers:
            return {"blockers": blockers, "discarded": []}
        removed = [f for f in folder_ids if f in self.folders]
        for folder_id in removed:
            self.folders.pop(folder_id)
        return {"blockers": [], "discarded": removed}


class FakeCmis:
    """A CMIS repository in memory: folders by path, documents with version
    series, ACLs and a change log (P105-S5)."""

    binding = "fake"

    def __init__(self, *, changes: str = "objectidsonly", acl: str = "manage") -> None:
        from import_service.cmis_client import CmisObject

        self.CmisObject = CmisObject
        self.objects: dict[str, object] = {}
        self.content: dict[str, bytes] = {}
        self.acls: dict[str, list[dict]] = {}
        self.versions_of: dict[str, list[str]] = {}
        self.parent: dict[str, str] = {}
        self.log: list[tuple[str, str]] = []
        self.capability_changes = changes
        self.capability_acl = acl
        self.closed = 0
        self.root = self._add("root", "cmis:folder", "", path="/")

    def _add(self, object_id, base, name, *, path=None, parent=None, **props):
        properties = {
            "cmis:objectId": object_id,
            "cmis:baseTypeId": base,
            "cmis:name": name,
            "cmis:objectTypeId": props.pop("type_id", base),
            **props,
        }
        if path is not None:
            properties["cmis:path"] = path
        obj = self.CmisObject(id=object_id, base_type=base, name=name, properties=properties)
        self.objects[object_id] = obj
        if parent is not None:
            self.parent[object_id] = parent
        return obj

    def folder(self, path: str) -> str:
        parent = "root"
        current = ""
        for part in [p for p in path.split("/") if p]:
            current += "/" + part
            found = next((o for o in self.objects.values() if o.get("cmis:path") == current), None)
            if found is None:
                found = self._add(
                    f"f{len(self.objects)}", "cmis:folder", part, path=current, parent=parent
                )
                self.log.append((found.id, "created"))
            parent = found.id
        return parent

    def document(self, folder_path: str, name: str, contents: list[bytes], **props) -> str:
        """A version series with one version per content, oldest first."""
        folder_id = self.folder(folder_path)
        series = f"s{len(self.versions_of)}"
        self.versions_of[series] = []
        for index, data in enumerate(contents):
            self.add_version(series, folder_id, name, data, index, **props)
        return series

    def add_version(self, series, folder_id, name, data, index=None, **props):
        index = len(self.versions_of[series]) if index is None else index
        object_id = f"{series}v{index + 1}"
        for older in self.versions_of[series]:
            self.objects[older].properties["cmis:isLatestVersion"] = False
        self._add(
            object_id,
            "cmis:document",
            name,
            parent=folder_id,
            **{
                "cmis:versionSeriesId": series,
                "cmis:versionLabel": f"{index + 1}.0",
                "cmis:isLatestVersion": True,
                "cmis:creationDate": 1_550_000_000_000 + index * 86_400_000,
                "cmis:createdBy": f"autor{index + 1}",
                "cmis:checkinComment": f"Fassung {index + 1}",
                "cmis:contentStreamFileName": name,
                "cmis:contentStreamLength": len(data),
                **props,
            },
        )
        self.content[object_id] = data
        self.versions_of[series].append(object_id)
        self.log.append((object_id, "created" if index == 0 else "updated"))
        return object_id

    def delete_series(self, series):
        for object_id in self.versions_of.pop(series):
            self.objects.pop(object_id)
            self.log.append((object_id, "deleted"))

    # --- the client interface ---------------------------------------------

    async def info(self):
        from import_service.cmis_client import RepositoryInfo

        return RepositoryInfo(
            id="fake",
            name="Altes DMS",
            root_folder_id="root",
            latest_change_log_token=str(len(self.log)),
            changes=self.capability_changes,
            acl=self.capability_acl,
            cmis_version="1.1",
        )

    async def object(self, object_id):
        from import_service.cmis_client import CmisError

        if object_id not in self.objects:
            raise CmisError("404: objectNotFound", 404)
        return self.objects[object_id]

    async def object_by_path(self, path):
        path = "/" + path.strip("/")
        for obj in self.objects.values():
            if obj.get("cmis:path") == path:
                return obj
        from import_service.cmis_client import CmisError

        raise CmisError("404: objectNotFound", 404)

    async def children(self, folder_id):
        for object_id, parent in list(self.parent.items()):
            obj = self.objects.get(object_id)
            if parent != folder_id or obj is None:
                continue
            if obj.is_document and not obj.get("cmis:isLatestVersion", True):
                continue
            yield obj

    async def versions(self, document):
        series = document.series_id
        return [self.objects[i] for i in reversed(self.versions_of.get(series, [document.id]))]

    async def download(self, document, target, max_bytes):
        import hashlib

        data = self.content[document.id]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return hashlib.sha256(data).hexdigest(), len(data)

    async def acl(self, obj):
        return self.acls.get(obj.id, [])

    async def changes(self, token):
        from import_service.cmis_client import Change

        if self.capability_changes == "none":
            return None
        return [Change(i, kind) for i, kind in self.log[int(token) :]]

    async def parents(self, obj):
        parent = self.parent.get(obj.id)
        return [self.objects[parent]] if parent in self.objects else []

    async def close(self):
        self.closed += 1
