"""The webhook event types OG Doc offers (P105-S33, ADR 0287 Decision 4) and
the domain events each comes from.

The webhook names are part of the public contract: they stay stable even when
a service renames its internal event. The object a domain event concerns is
its `subject` (documents, folders, cases); `case.document.added/removed`
concern the case."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EventType:
    name: str
    label: str
    object_type: str  # "document" | "folder" | "case"
    sources: tuple[str, ...]


EVENT_TYPES: tuple[EventType, ...] = (
    EventType("document.created", "Dokument angelegt", "document", ("document.created",)),
    EventType(
        "document.version_created",
        "Neue Version eines Dokuments",
        "document",
        ("document.version.created",),
    ),
    EventType(
        "document.updated",
        "Metadaten eines Dokuments geändert",
        "document",
        ("document.metadata.updated", "document.classification.changed"),
    ),
    EventType("document.moved", "Dokument verschoben", "document", ("document.resource.moved",)),
    EventType(
        "document.deleted",
        "Dokument gelöscht",
        "document",
        ("document.deleted", "document.force_deleted"),
    ),
    EventType(
        "document.restored", "Dokument wiederhergestellt", "document", ("document.restored",)
    ),
    EventType("folder.created", "Ordner angelegt", "folder", ("folder.resource.created",)),
    EventType("folder.updated", "Ordner geändert", "folder", ("folder.updated",)),
    EventType("folder.moved", "Ordner verschoben", "folder", ("folder.resource.moved",)),
    EventType(
        "folder.deleted", "Ordner gelöscht", "folder", ("folder.trashed", "folder.force_deleted")
    ),
    EventType("folder.restored", "Ordner wiederhergestellt", "folder", ("folder.restored",)),
    EventType("case.created", "Vorgang angelegt", "case", ("case.created",)),
    EventType("case.closed", "Vorgang abgeschlossen", "case", ("case.closed",)),
    EventType("case.archived", "Vorgang archiviert", "case", ("case.archived",)),
    EventType(
        "case.document_added", "Dokument einem Vorgang zugeordnet", "case", ("case.document.added",)
    ),
    EventType(
        "case.document_removed",
        "Dokument aus einem Vorgang entfernt",
        "case",
        ("case.document.removed",),
    ),
)

BY_NAME: dict[str, EventType] = {e.name: e for e in EVENT_TYPES}
BY_SOURCE: dict[str, EventType] = {s: e for e in EVENT_TYPES for s in e.sources}

# The test event a subscriber can trigger; never from the bus.
TEST_EVENT = "webhook.test"

READ_PERMISSION = {"document": "document.read", "folder": "folder.read", "case": "case.read"}


def unknown(names: list[str]) -> list[str]:
    return sorted(n for n in names if n not in BY_NAME)
