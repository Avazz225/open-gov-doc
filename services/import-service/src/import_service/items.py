"""The neutral item model (ADR 0283 Decision 2).

Every source becomes the same list of items, and one loader writes them.
Folders are named by their relative path ("Akten/2019"), documents by a
stable id from the legacy system (the file path when there is nothing
better). File references are relative to the run's source root."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Version:
    file: str
    sha256: str = ""
    size: int = 0
    created_at: str | None = None
    created_by: str | None = None
    comment: str | None = None
    # The file name to upload under, when `file` is a staging reference
    # (`@cmis/<hash>`, an xdomea `Dateiname` with its UUID prefix).
    filename: str | None = None

    def provenance(self) -> dict | None:
        values = {
            "created_at": self.created_at,
            "created_by": self.created_by,
            "comment": self.comment,
        }
        values = {k: v for k, v in values.items() if v}
        return values or None


@dataclass
class Item:
    kind: str  # folder | document
    source_id: str
    name: str
    # Relative folder path of the item itself (folder) or of its folder
    # (document); "" is the run's target folder.
    folder: str
    parent_source_id: str | None = None
    object_type: str | None = None
    attributes: dict = field(default_factory=dict)
    versions: list[Version] = field(default_factory=list)
    created_at: str | None = None
    created_by: str | None = None
    modified_at: str | None = None
    # The legacy system's rights on the item (P105-S3): {"principal": name,
    # "right": word}, mapped to role assignments by the run's mapping.
    rights: list[dict] = field(default_factory=list)
    # P105-S4: the legacy system's own type (xdomea `Typ`), which only a
    # mapping's type rule turns into an object type; legacy metadata an
    # attribute rule may take (unmapped ones are left out, never a problem);
    # and extra provenance (the xdomea package, version, uuid).
    source_type: str | None = None
    # P108-S6b: `paper` or `hybrid` when the source says the record lies (also)
    # on paper; `location` names where (matched against the location list).
    medium: str | None = None
    location: str | None = None
    fields: dict = field(default_factory=dict)
    extra: dict = field(default_factory=dict)
    # Problems found while reading the source (missing file, unreadable
    # row); an item with problems is invalid before anything is written.
    problems: list[str] = field(default_factory=list)

    @property
    def path(self) -> str:
        if self.kind == "folder":
            return self.folder
        return f"{self.folder}/{self.name}" if self.folder else self.name

    def document_provenance(self, system: str, run_id: str, *, test: bool = False) -> dict:
        values: dict = {
            "system": system,
            "source_id": self.source_id,
            "path": self.path,
            "run_id": run_id,
            "created_at": self.created_at,
            "created_by": self.created_by,
            "modified_at": self.modified_at,
            # A test run's records keep no retention and can be discarded.
            "test": test,
            "extra": self.extra,
        }
        return {k: v for k, v in values.items() if v}

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> Item:
        values = dict(data)
        values["versions"] = [Version(**v) for v in values.get("versions") or []]
        known = cls.__dataclass_fields__
        return cls(**{k: v for k, v in values.items() if k in known})


def folder_items(paths: set[str]) -> list[Item]:
    """One folder item per folder path and every ancestor of it, parents
    first."""
    every: set[str] = set()
    for path in paths:
        parts = [p for p in path.split("/") if p]
        for depth in range(1, len(parts) + 1):
            every.add("/".join(parts[:depth]))
    result = []
    for path in sorted(every, key=lambda p: (p.count("/"), p)):
        parent, _, name = path.rpartition("/")
        result.append(
            Item(
                kind="folder",
                source_id=f"folder:{path}",
                name=name,
                folder=path,
                parent_source_id=f"folder:{parent}" if parent else None,
            )
        )
    return result
