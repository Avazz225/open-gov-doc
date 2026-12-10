"""xdomea packages as a source (P105-S4, ADR 0283 Decision 6).

A run's source may hold one or many xdomea packages of version 3.0.0, 3.1.0
or 4.0.0 (`Abgabe.Abgabe.0401`, `Aussonderung.Aussonderung.0503`):

- **ZIP files** anywhere in the source: each one holding an xdomea message is
  unpacked into the run's own xdomea workspace (zip-slip and size checked,
  like an upload). Its files are referenced as `@xdomea/<n>/<entry>`.
- **Unpacked packages:** a directory with a message XML in it (a ZIP upload
  of a single package arrives like this). Its files stay where they are.

Each package becomes items through `dms-xdomea`'s reader:
- an `Akte`/`Teilakte`/`Vorgang`/`Teilvorgang` is a folder, named
  „<Kennzeichen> <Betreff>", nested as in the package;
- a `Dokument` is a document with its whole version history, oldest first,
  each version's original author and date as version provenance; the pages
  of a `DokumentMitSchriftstueck` and a document's attachments (`Anlage`) are
  documents of their own in the same folder;
- metadata (`Kennzeichen`, `Betreff`, `Posteingangsdatum`, the enclosing
  Akte's `Kennzeichen` as `Akte.Kennzeichen`, ...) are `fields` an attribute
  rule of the mapping can take; the xdomea `Typ` is a legacy type a type rule
  can map; package, version and uuid go into the provenance.

A package that isn't valid against its version's schema makes all its items
invalid, with the schema's message: validate mode shows it before anything
is written."""

from __future__ import annotations

import os
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import dms_xdomea
from dms_xdomea.contacts import from_kontakt
from dms_xdomea.paper import split_standort

from import_service.items import Item, Version, folder_items

# Files from a ZIP package are referenced below the run's xdomea workspace.
ZIP_PREFIX = "@xdomea/"
_DOCUMENT_KINDS = {"dokument", "schriftstueck", "anlage"}
# Document metadata worth a document's original date, in order.
_DATE_FIELDS = ("DatumDesSchreibens", "Posteingangsdatum", "Postausgangsdatum")


@dataclass
class Package:
    name: str
    # Where its files are: a path relative to the source root, or the
    # `@xdomea/<n>` prefix of an unpacked ZIP.
    base: str
    message: str  # the message file, relative to `base`
    names: set[str] = field(default_factory=set)  # every file, relative to `base`
    version: str | None = None
    message_type: str | None = None
    error: str | None = None

    def summary(self) -> dict:
        return {
            "package": self.name,
            "version": self.version,
            "message": self.message_type,
            "valid": self.error is None,
            "error": self.error,
        }


def _join(base: str, name: str) -> str:
    return f"{base}/{name}" if base and not base.endswith("/") else f"{base}{name}"


def locate(root: Path, xdomea_root: Path | None, reference: str) -> Path:
    """A version's file: below the xdomea workspace for `@xdomea/…`, else
    below the source root; refused outside either."""
    from import_service import sources

    if reference.startswith(ZIP_PREFIX):
        if xdomea_root is None:
            raise sources.SourceError("xdomea-Arbeitsverzeichnis fehlt")
        return sources.inside(xdomea_root, reference[len(ZIP_PREFIX) :])
    return sources.inside(root, reference)


def find_packages(
    root: Path,
    files: list[str],
    xdomea_root: Path,
    *,
    max_unpacked: int,
    max_entries: int,
) -> tuple[list[Package], set[str]]:
    """The packages of a source and the source files they consist of (the
    ZIPs, the unpacked packages' files)."""
    from import_service import sources

    packages: list[Package] = []
    used: set[str] = set()
    # Unpacked packages: a message XML; the package is its directory.
    by_directory: dict[str, list[str]] = {}
    for relative in files:
        parent = str(PurePosixPath(relative).parent)
        by_directory.setdefault("" if parent == "." else parent, []).append(relative)
    for directory, names in sorted(by_directory.items()):
        # Below a package already found: part of it.
        if any(p.base == "" or directory.startswith(f"{p.base}/") for p in packages):
            continue
        local = {n[len(directory) + 1 :] if directory else n for n in names}
        message = dms_xdomea.find_message(
            local, lambda n, d=directory: (root / _join(d, n)).read_bytes()
        )
        if message is None:
            continue
        # The package is the directory and everything below it.
        prefix = f"{directory}/" if directory else ""
        below = {f[len(prefix) :] for f in files if f.startswith(prefix)}
        packages.append(
            Package(
                name=directory or root.name,
                base=directory,
                message=message,
                names=below,
            )
        )
        used |= {_join(directory, n) for n in below}
    # ZIP packages.
    for index, relative in enumerate(f for f in files if f.lower().endswith(".zip")):
        if relative in used:
            continue
        try:
            with zipfile.ZipFile(root / relative) as bundle:
                names = [i.filename for i in bundle.infolist() if not i.filename.endswith("/")]
                message = dms_xdomea.find_message(names, bundle.read)
        except (zipfile.BadZipFile, OSError):
            continue
        if message is None:
            continue
        target = xdomea_root / str(index)
        sources.unpack_zip(
            root / relative, target, max_unpacked=max_unpacked, max_entries=max_entries
        )
        unpacked = {
            Path(dirpath, name).relative_to(target).as_posix()
            for dirpath, _, filenames in os.walk(target)
            for name in filenames
        }
        packages.append(
            Package(
                name=PurePosixPath(relative).stem,
                base=f"{ZIP_PREFIX}{index}",
                message=message,
                names=unpacked,
            )
        )
        used.add(relative)
    return packages, used


def _folder_name(record: dms_xdomea.Record) -> str:
    parts = [p for p in (record.kennzeichen, record.betreff) if p]
    name = " ".join(parts) if parts else (record.uuid or record.kind)
    # A folder name can't hold a path separator.
    return name.replace("/", "-").replace("\\", "-").strip()[:250] or record.kind


def _contacts(record: dms_xdomea.Record) -> list[dict]:
    """The record's xdomea contacts as entries for contact-service's import
    (P108-S5b, ADR 0292): `{role, role_label, contact}`."""
    entries = []
    for kontakt in record.kontakte:
        converted = from_kontakt(kontakt)
        if converted is not None:
            role, label, contact = converted
            entries.append({"role": role, "role_label": label, "contact": contact})
    return entries


def items_of(
    package: Package,
    root: Path,
    xdomea_root: Path,
    *,
    max_file_bytes: int,
    version_of: Callable[..., Version],
) -> tuple[list[Item], list[str]]:
    """The documents of a package (folders are derived from their paths),
    and the folder paths it names. `version_of(reference, problems, **values)`
    builds a `Version` with checksum and size."""
    raw = locate(root, xdomea_root, _join(package.base, package.message)).read_bytes()
    try:
        package.version = dms_xdomea.validate(raw)
    except dms_xdomea.ValidationError as exc:
        package.error = f"Nicht schemagültig: {str(exc)[:500]}"
    except dms_xdomea.UnsupportedMessageError as exc:
        package.error = str(exc)
        return [], []
    message = dms_xdomea.read_message(raw)
    package.version = message.version
    package.message_type = message.message_type
    documents: list[Item] = []
    folders: list[str] = []
    # P108-S5b: contacts of Akte/Vorgang, by folder path.
    folder_contacts: dict[str, list[dict]] = {}

    def walk(records: list[dms_xdomea.Record], path: str, context: dict, parent_title: str):
        for record in records:
            if record.is_container:
                child_path = _join(path, _folder_name(record)) if path else _folder_name(record)
                folders.append(child_path)
                if record.kontakte:
                    folder_contacts[child_path] = _contacts(record)
                inner = dict(context)
                if record.kind == "akte" and record.standort:
                    # P108-S6b: where the file's paper lies.
                    inner["Akte.Standort"] = record.standort
                if record.kind in ("akte", "teilakte") and record.kennzeichen:
                    inner.setdefault("Akte.Kennzeichen", record.kennzeichen)
                    inner.setdefault("Akte.Betreff", record.betreff or "")
                if record.kind in ("vorgang", "teilvorgang") and record.kennzeichen:
                    inner.setdefault("Vorgang.Kennzeichen", record.kennzeichen)
                walk(record.children, child_path, inner, record.title)
            elif record.kind in _DOCUMENT_KINDS:
                if record.with_pages:
                    walk(record.children, path, context, record.title)
                    continue
                documents.append(_document(record, package, path, context, parent_title))
                attachments = [c for c in record.children if c.kind == "anlage"]
                walk(attachments, path, context, record.title)

    def _document(record, package, path, context, parent_title) -> Item:
        problems: list[str] = []
        if package.error:
            problems.append(f"Paket {package.name}: {package.error}")
        title = record.betreff
        history = record.history()
        if not title and history:
            title = history[0].primary.original_name
        if record.kind == "schriftstueck":
            title = f"{parent_title} – {title or 'Seite'}"
        elif record.kind == "anlage":
            title = f"{parent_title} – Anlage {title or ''}".strip()
        versions: list[Version] = []
        for entry in history:
            primary = entry.primary
            located = dms_xdomea.resolve_file(package.names, package.message, primary.dateiname)
            if located is None:
                problems.append(f"Datei fehlt im Paket {package.name}: {primary.dateiname}")
                continue
            versions.append(
                version_of(
                    _join(package.base, located),
                    problems,
                    created_at=primary.created_at,
                    created_by=primary.created_by,
                    filename=primary.original_name,
                    comment=f"xdomea-Version {entry.nummer}" if entry.nummer else None,
                )
            )
        paper = record.medium == "paper"
        if not versions and not problems and not paper:
            problems.append("Dokument ohne Datei (nur Metadaten)")
        # P108-S6b: an Akte's `Standort` names its paper's place; only a single
        # one can be given to each paper item.
        places = split_standort(context.get("Akte.Standort"))
        location = places[0] if len(places) == 1 and record.medium in ("paper", "hybrid") else None
        fields = {
            **context,
            **record.metadata,
            **({"Kennzeichen": record.kennzeichen} if record.kennzeichen else {}),
            **({"Betreff": record.betreff} if record.betreff else {}),
        }
        fields.pop("Typ", None)
        created_at = versions[0].created_at if versions else None
        if created_at is None:
            dates = [record.metadata[f] for f in _DATE_FIELDS if f in record.metadata]
            created_at = dates[0] if dates else None
        return Item(
            kind="document",
            source_id=record.uuid or f"{package.name}:{len(documents)}",
            name=(title or record.uuid or "Dokument").replace("/", "-"),
            folder=path,
            source_type=record.metadata.get("Typ"),
            fields=fields,
            versions=versions,
            created_at=created_at,
            created_by=versions[0].created_by if versions else None,
            medium=record.medium if record.medium in ("paper", "hybrid") else None,
            location=location,
            extra={
                "xdomea": {
                    "package": package.name,
                    "version": message.version,
                    "message": message.message_type,
                    "uuid": record.uuid,
                    "kennzeichen": record.kennzeichen,
                    "kontakte": _contacts(record),
                    "medium": record.medium,
                }
            },
            problems=problems,
        )

    walk(message.records, "", {}, "")
    return documents, folders, folder_contacts


def scan(
    root: Path,
    files: list[str],
    xdomea_root: Path,
    *,
    max_file_bytes: int,
    max_unpacked: int,
    max_entries: int,
    version_of: Callable[..., Version],
    notes: dict,
) -> tuple[list[Item], list[str]] | None:
    """The items of a source made of xdomea packages, or `None` when it holds
    none. `notes["xdomea"]` gets one summary per package; source files that
    belong to no package are returned as unlisted."""
    packages, used = find_packages(
        root, files, xdomea_root, max_unpacked=max_unpacked, max_entries=max_entries
    )
    if not packages:
        return None
    documents: list[Item] = []
    paths: set[str] = set()
    seen: set[str] = set()
    contacts_by_path: dict[str, list[dict]] = {}
    for package in packages:
        found, folders, folder_contacts = items_of(
            package, root, xdomea_root, max_file_bytes=max_file_bytes, version_of=version_of
        )
        for item in found:
            if item.source_id in seen:
                item.problems.append(f"Dokument {item.source_id} kommt mehrfach vor")
                item.source_id = f"{package.name}:{item.source_id}"
            seen.add(item.source_id)
        documents += found
        paths |= set(folders)
        for path, entries in folder_contacts.items():
            contacts_by_path.setdefault(path, []).extend(entries)
    notes["xdomea"] = [p.summary() for p in packages]
    folder_list = folder_items(paths | {d.folder for d in documents if d.folder})
    for folder in folder_list:
        if contacts_by_path.get(folder.folder):
            folder.extra = {**folder.extra, "xdomea": {"kontakte": contacts_by_path[folder.folder]}}
    for document in documents:
        document.parent_source_id = f"folder:{document.folder}" if document.folder else None
    unlisted = [f for f in files if f not in used]
    return folder_list + documents, unlisted
