"""Source adapters (ADR 0283 Decisions 2 and 6): read a source, never write
it, and return neutral items.

- **Directory** (a mounted share, or the workspace a ZIP or the CLI filled):
  every file becomes a document with one version, its folder the relative
  directory.
- **Manifest** (`manifest.csv` or `manifest.json` at the root): rows name
  the files, their documents, versions, titles, folders, object types,
  attributes and original dates. Files no row names are left out and
  listed.
- **Rights** (`rights.csv` at the root, or `rights` in a manifest): who had
  which right on a folder or document in the legacy system. The run's
  mapping turns them into role assignments.

Paths are checked everywhere: mounted roots against the allow-list (after
resolving symlinks), ZIP entries and uploaded file names against absolute
paths, `..` and symlinks."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import stat
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from import_service.items import Item, Version, folder_items

MANIFEST_NAMES = ("manifest.json", "manifest.csv")
# The legacy system's rights (P105-S3): `path;principal;right` per row.
RIGHTS_NAME = "rights.csv"
RESERVED_NAMES = (*MANIFEST_NAMES, RIGHTS_NAME)
# Never taken from a share: operating-system clutter.
_IGNORED_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}
_UNLISTED_LIMIT = 1000
_GERMAN_DATE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?$")


class SourceError(Exception):
    """The source as a whole can't be used (not allowed, not there, not a
    valid ZIP or manifest)."""


# --- paths --------------------------------------------------------------


def resolve_mounted(path: str, allowed_roots: list[str]) -> Path:
    """The real directory of a mounted source, if it lies below an allowed
    root. Symlinks are resolved first, so a link can't lead out."""
    if not allowed_roots:
        raise SourceError("Keine Serverpfade freigegeben (DMS_IMPORT_ALLOWED_ROOTS)")
    real = Path(os.path.realpath(path))
    for root in allowed_roots:
        root_real = Path(os.path.realpath(root))
        if real == root_real or root_real in real.parents:
            if not real.is_dir():
                raise SourceError(f"{path!r} ist kein Verzeichnis")
            return real
    raise SourceError(f"{path!r} liegt außerhalb der freigegebenen Serverpfade")


def safe_relative(name: str) -> str:
    """A relative POSIX path without `..`, absolute parts or NUL - for ZIP
    entries, uploaded files and manifest references."""
    if not name or "\x00" in name:
        raise SourceError("Leerer oder ungültiger Pfad")
    normalized = name.replace("\\", "/")
    pure = PurePosixPath(normalized)
    if pure.is_absolute() or re.match(r"^[A-Za-z]:", normalized):
        raise SourceError(f"Absoluter Pfad nicht erlaubt: {name!r}")
    parts = [p for p in pure.parts if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise SourceError(f"Pfad verlässt die Quelle: {name!r}")
    return "/".join(parts)


def inside(root: Path, relative: str) -> Path:
    """`root/relative`, refused when it resolves outside `root`."""
    target = Path(os.path.realpath(root / relative))
    root_real = Path(os.path.realpath(root))
    if target != root_real and root_real not in target.parents:
        raise SourceError(f"Pfad verlässt die Quelle: {relative!r}")
    return target


# --- ZIP and uploaded files ---------------------------------------------


def unpack_zip(archive: Path, destination: Path, *, max_unpacked: int, max_entries: int) -> int:
    """Unpacks a ZIP into `destination`; returns the number of files.
    Refuses symlinks, absolute paths and `..`, more than `max_entries`
    entries and more than `max_unpacked` bytes (counted while writing, not
    trusted from the header)."""
    try:
        bundle = zipfile.ZipFile(archive)
    except zipfile.BadZipFile as exc:
        raise SourceError("Keine gültige ZIP-Datei") from exc
    with bundle:
        entries = bundle.infolist()
        if len(entries) > max_entries:
            raise SourceError(f"ZIP hat mehr als {max_entries} Einträge")
        written = 0
        files = 0
        for entry in entries:
            mode = entry.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise SourceError(f"Symbolische Verknüpfung im ZIP: {entry.filename!r}")
            name = entry.filename
            if name.endswith("/"):
                continue
            relative = safe_relative(_zip_name(entry))
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(entry) as source, open(target, "wb") as sink:
                while chunk := source.read(1024 * 1024):
                    written += len(chunk)
                    if written > max_unpacked:
                        raise SourceError("ZIP entpackt größer als erlaubt")
                    sink.write(chunk)
            files += 1
    return files


def _zip_name(entry: zipfile.ZipInfo) -> str:
    """Windows tools write CP437 names without the UTF-8 flag; take them as
    they would show."""
    if entry.flag_bits & 0x800:
        return entry.filename
    try:
        return entry.filename.encode("cp437").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return entry.filename


# --- scanning -----------------------------------------------------------


def sha256_of(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _files(root: Path) -> list[str]:
    """Every regular file below `root` as a relative path, without following
    symlinks and without operating-system clutter, in a stable order."""
    found = []
    for directory, subdirs, names in os.walk(root, followlinks=False):
        subdirs[:] = sorted(d for d in subdirs if not d.startswith("."))
        for name in sorted(names):
            full = Path(directory) / name
            if name.startswith(".") or name.lower() in _IGNORED_NAMES or full.is_symlink():
                continue
            if full.is_file():
                found.append(full.relative_to(root).as_posix())
    return found


def _iso(value: str | None, problems: list[str], label: str) -> str | None:
    """ISO 8601 as given, or German `TT.MM.JJJJ [HH:MM[:SS]]` converted; a
    problem otherwise."""
    if value is None or str(value).strip() == "":
        return None
    text = str(value).strip()
    match = _GERMAN_DATE.match(text)
    try:
        if match:
            day, month, year, hour, minute, second = match.groups()
            return datetime(
                int(year), int(month), int(day), int(hour or 0), int(minute or 0), int(second or 0)
            ).isoformat()
        return datetime.fromisoformat(text).isoformat()
    except ValueError:
        problems.append(f"{label}: kein Datum {text!r}")
        return None


def _mtime(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).isoformat()


def scan(
    root: Path,
    *,
    max_file_bytes: int,
    xdomea_root: Path | None = None,
    max_unpacked: int = 20 * 1024**3,
    max_entries: int = 100_000,
    notes: dict | None = None,
) -> tuple[list[Item], list[str]]:
    """The items of a source root and the files no manifest names. With an
    `xdomea_root`, a source holding xdomea packages is read as those
    (P105-S4, `xdomea_source`); their summaries go into `notes`."""
    files = _files(root)
    if xdomea_root is not None:
        from import_service import xdomea_source

        def version_of(reference: str, problems: list[str], **values) -> Version:
            try:
                path = xdomea_source.locate(root, xdomea_root, reference)
            except SourceError as exc:
                problems.append(str(exc))
                return Version(file=reference, **values)
            return _version_at(path, reference, problems, max_file_bytes, **values)

        packaged = xdomea_source.scan(
            root,
            files,
            xdomea_root,
            max_file_bytes=max_file_bytes,
            max_unpacked=max_unpacked,
            max_entries=max_entries,
            version_of=version_of,
            notes=notes if notes is not None else {},
        )
        if packaged is not None:
            found, unlisted = packaged
            return found, unlisted[:_UNLISTED_LIMIT]
    manifest = next((name for name in MANIFEST_NAMES if name in files), None)
    folder_rights: dict[str, list[dict]] = {}
    if manifest is None:
        documents = [
            _file_document(root, relative, max_file_bytes)
            for relative in files
            if relative not in RESERVED_NAMES
        ]
        unlisted: list[str] = []
    else:
        documents, folder_rights = _manifest_documents(root, manifest, max_file_bytes)
        named = {v.file for d in documents for v in d.versions}
        unlisted = [f for f in files if f not in named and f not in RESERVED_NAMES]
    folders = folder_items({d.folder for d in documents if d.folder} | set(folder_rights))
    for folder in folders:
        folder.rights = list(folder_rights.get(folder.folder, []))
    for document in documents:
        document.parent_source_id = f"folder:{document.folder}" if document.folder else None
    if RIGHTS_NAME in files:
        unlisted = _rights_file(root / RIGHTS_NAME, folders, documents) + unlisted
    return folders + documents, unlisted[:_UNLISTED_LIMIT]


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Spreadsheet exports on Windows are often still Windows-1252.
        return raw.decode("cp1252")


def _csv_rows(text: str) -> list[dict]:
    try:
        dialect = csv.Sniffer().sniff(text.split("\n", 1)[0], delimiters=";,\t")
    except csv.Error:
        dialect = _Semicolon
    return [
        {(k or "").strip(): (v or "").strip() for k, v in row.items()}
        for row in csv.DictReader(io.StringIO(text), dialect=dialect)
    ]


def _rights_file(path: Path, folders: list[Item], documents: list[Item]) -> list[str]:
    """Adds `rights.csv` rows to the items they name: a folder by its path,
    a document by its source id, its path or one of its files. Rows that
    name nothing are returned as notes for the report."""
    rows = _csv_rows(_decode(path.read_bytes()))
    if rows and not {"path", "principal", "right"} <= set(rows[0]):
        raise SourceError("rights.csv braucht die Spalten 'path', 'principal' und 'right'")
    by_key: dict[str, Item] = {}
    for folder in folders:
        by_key[folder.folder] = folder
    for document in documents:
        by_key.setdefault(document.source_id, document)
        by_key.setdefault(document.path, document)
        for version in document.versions:
            by_key.setdefault(version.file, document)
    notes = []
    for number, row in enumerate(rows, start=2):
        key = row.get("path", "").replace("\\", "/").strip("/")
        if not row.get("principal") or not row.get("right"):
            notes.append(f"{RIGHTS_NAME} Zeile {number}: principal oder right fehlt")
            continue
        item = by_key.get(key)
        if item is None:
            notes.append(f"{RIGHTS_NAME} Zeile {number}: kein Ordner/Dokument {key!r}")
            continue
        item.rights.append({"principal": row["principal"], "right": row["right"]})
    return notes


def parse_rights(value: object, problems: list[str]) -> list[dict]:
    """Rights from a manifest: a JSON list of {principal, right}, or CSV text
    `principal:right|principal:right`."""
    if value in (None, ""):
        return []
    if isinstance(value, str):
        result = []
        for part in value.split("|"):
            principal, _, right = part.strip().rpartition(":")
            if not principal or not right:
                problems.append(f"Recht {part.strip()!r}: erwartet 'Principal:Recht'")
                continue
            result.append({"principal": principal.strip(), "right": right.strip()})
        return result
    if isinstance(value, list) and all(
        isinstance(v, dict) and v.get("principal") and v.get("right") for v in value
    ):
        return [{"principal": str(v["principal"]), "right": str(v["right"])} for v in value]
    problems.append("rights muss eine Liste von {principal, right} sein")
    return []


def _file_document(root: Path, relative: str, max_file_bytes: int) -> Item:
    folder, _, name = relative.rpartition("/")
    path = root / relative
    item = Item(kind="document", source_id=relative, name=name, folder=folder)
    item.modified_at = _mtime(path)
    item.versions = [_version(root, relative, item.problems, max_file_bytes)]
    return item


def _version(
    root: Path,
    relative: str,
    problems: list[str],
    max_file_bytes: int,
    **values: str | None,
) -> Version:
    try:
        path = inside(root, relative)
    except SourceError as exc:
        problems.append(str(exc))
        return Version(file=relative, **values)
    return _version_at(path, relative, problems, max_file_bytes, **values)


def _version_at(
    path: Path,
    relative: str,
    problems: list[str],
    max_file_bytes: int,
    **values: str | None,
) -> Version:
    """A version of the file at `path`, referenced as `relative`, with
    checksum and size; problems for a missing, empty or too large file."""
    version = Version(file=relative, **values)
    if not path.is_file():
        problems.append(f"Datei fehlt: {relative}")
        return version
    size = path.stat().st_size
    if size > max_file_bytes:
        problems.append(f"Datei größer als erlaubt: {relative}")
        version.size = size
        return version
    version.sha256, version.size = sha256_of(path)
    if version.size == 0:
        problems.append(f"Leere Datei: {relative}")
    return version


# --- manifests ----------------------------------------------------------


class _Semicolon(csv.excel):
    """The German spreadsheet default when the header gives no clue."""

    delimiter = ";"


def _manifest_documents(
    root: Path, manifest: str, max_file_bytes: int
) -> tuple[list[Item], dict[str, list[dict]]]:
    """The documents of a manifest, and the rights it gives folders (JSON
    `folders: [{path, rights}]`)."""
    text = _decode((root / manifest).read_bytes())
    if manifest.endswith(".json"):
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise SourceError(f"manifest.json ist kein JSON: {exc}") from exc
        entries = data.get("documents") if isinstance(data, dict) else data
        if not isinstance(entries, list):
            raise SourceError("manifest.json braucht eine Liste 'documents'")
        folder_rights: dict[str, list[dict]] = {}
        for entry in (data.get("folders") if isinstance(data, dict) else None) or []:
            if not isinstance(entry, dict) or not entry.get("path"):
                raise SourceError("manifest.json: jeder Eintrag in 'folders' braucht 'path'")
            problems: list[str] = []
            path = safe_relative(str(entry["path"]))
            folder_rights[path] = parse_rights(entry.get("rights"), problems)
            if problems:
                raise SourceError(f"manifest.json, Ordner {path!r}: {'; '.join(problems)}")
        return _json_documents(root, entries, max_file_bytes), folder_rights
    return _csv_documents(root, text, max_file_bytes), {}


def _csv_documents(root: Path, text: str, max_file_bytes: int) -> list[Item]:
    rows = _csv_rows(text)
    if not rows or "file" not in (rows[0].keys()):
        raise SourceError("manifest.csv braucht eine Spalte 'file'")
    grouped: dict[str, list[tuple[int, dict]]] = {}
    for number, row in enumerate(rows, start=2):
        key = row.get("document") or row.get("file") or f"zeile-{number}"
        grouped.setdefault(key, []).append((number, row))
    documents = []
    for source_id, group in grouped.items():
        problems: list[str] = []

        def version_key(entry: tuple[int, dict], problems: list[str] = problems) -> tuple[int, int]:
            number, row = entry
            try:
                return int(row.get("version") or 0), number
            except ValueError:
                problems.append(f"Zeile {number}: Version {row.get('version')!r} keine Zahl")
                return 0, number

        ordered = sorted(group, key=version_key)
        # The document's own fields come from its first version's row.
        first = ordered[0][1]
        entry = {
            "id": source_id,
            "title": first.get("title"),
            "folder": first.get("folder"),
            "object_type": first.get("object_type"),
            "created_at": first.get("document_created_at"),
            "created_by": first.get("document_created_by"),
            "modified_at": first.get("modified_at"),
            "rights": first.get("rights"),
            "attributes": {
                key[5:]: value for key, value in first.items() if key.startswith("attr.") and value
            },
            "versions": [
                {
                    "file": row.get("file"),
                    "created_at": row.get("created_at"),
                    "created_by": row.get("created_by"),
                    "comment": row.get("comment"),
                    "_row": number,
                }
                for number, row in ordered
            ],
        }
        documents.append(_document(root, entry, max_file_bytes, problems))
    return documents


def _json_documents(root: Path, entries: list, max_file_bytes: int) -> list[Item]:
    documents = []
    seen: set[str] = set()
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            raise SourceError(f"manifest.json: Eintrag {index} ist kein Objekt")
        versions = entry.get("versions")
        if versions is None and entry.get("file"):
            versions = [{"file": entry["file"]}]
        entry = {**entry, "versions": versions or []}
        entry.setdefault("id", (entry["versions"][0].get("file") if entry["versions"] else None))
        problems: list[str] = []
        if not entry.get("id"):
            entry["id"] = f"eintrag-{index}"
            problems.append("Weder id noch Datei angegeben")
        if entry["id"] in seen:
            problems.append(f"id {entry['id']!r} kommt mehrfach vor")
        seen.add(entry["id"])
        documents.append(_document(root, entry, max_file_bytes, problems))
    return documents


def _document(root: Path, entry: dict, max_file_bytes: int, problems: list[str]) -> Item:
    raw_versions = entry.get("versions") or []
    if not raw_versions:
        problems.append("Keine Version angegeben")
    versions = []
    for raw in raw_versions:
        label = f"Zeile {raw['_row']}" if raw.get("_row") else "Version"
        try:
            relative = safe_relative(str(raw.get("file") or ""))
        except SourceError as exc:
            problems.append(f"{label}: {exc}")
            continue
        versions.append(
            _version(
                root,
                relative,
                problems,
                max_file_bytes,
                created_at=_iso(raw.get("created_at"), problems, label),
                created_by=(raw.get("created_by") or None),
                comment=(raw.get("comment") or None),
            )
        )
    first_file = versions[0].file if versions else ""
    folder = entry.get("folder")
    if folder:
        try:
            folder = safe_relative(str(folder))
        except SourceError as exc:
            problems.append(f"Ordner: {exc}")
            folder = ""
    else:
        folder = first_file.rpartition("/")[0]
    attributes = entry.get("attributes") or {}
    if not isinstance(attributes, dict):
        problems.append("attributes muss ein Objekt sein")
        attributes = {}
    object_type = entry.get("object_type")
    created_at = _iso(entry.get("created_at"), problems, "Dokument")
    created_by = entry.get("created_by") or None
    if versions and created_at is None:
        created_at = versions[0].created_at
    if versions and created_by is None:
        created_by = versions[0].created_by
    return Item(
        kind="document",
        source_id=str(entry["id"]),
        name=str(entry.get("title") or first_file.rpartition("/")[2] or entry["id"]),
        folder=folder,
        object_type=str(object_type) if object_type not in (None, "") else None,
        attributes=attributes,
        versions=versions,
        created_at=created_at,
        created_by=created_by,
        modified_at=_iso(entry.get("modified_at"), problems, "Dokument"),
        rights=parse_rights(entry.get("rights"), problems),
        problems=problems,
    )
