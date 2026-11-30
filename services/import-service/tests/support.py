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
