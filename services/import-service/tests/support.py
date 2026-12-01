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
