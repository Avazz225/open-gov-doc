"""Carrying out xdomea FVDaten requests (P105-S36, ADR 0287 Decision 7).

OG Doc is the DMS side. A request is carried out with the Fachverfahren's
own machine client: calls to folder- and document-service name its
principal (as cmis-connector does for its signed-in clients), so its role
assignments decide, and the audit trail shows it as the actor.

- **0604 SGOErstellen / 0605 SGOAblegen:** an Akte or Vorgang (also Teil-)
  becomes a folder named „<Kennzeichen> <Betreff>“, a Dokument a document
  with the newest version's file; below `IDUebergeordnetesSchriftgutobjektDMS`
  (a folder). An xdomea `Typ` naming an object type of OG Doc gives it that
  type. The answer carries the new DMS id and the Fachverfahren's id. A
  repeated 0604 with the same `FachverfahrenObjektID` answers with the object
  made before; 0605 always files anew (the standard says so).
- **0601 DokumentAktualisieren:** a file becomes a new version (OG Doc never
  overwrites a version, also without `NeueVersionErstellen`); a `Betreff` the
  new title.
- **0609-0612 Metadaten*:** attributes of a document or folder: create (must
  not exist), update (must exist), read (as return parameters), delete. Values
  are converted to the object type's attribute types.

Files are found through `Ablageort` and `Primaerdokument/Dateiname`: in the
exchange folder (a directory below the connection's folder), inside a ZIP
sent over HTTP, or at an http(s) URL (outbound guard, size limit)."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import mimetypes
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import httpx
from dms_common import outbound
from dms_xdomea import fvdaten as fv

logger = logging.getLogger(__name__)


class FileMissing(Exception):
    def __init__(self, message: str, general: str = fv.FILE_NOT_FOUND) -> None:
        super().__init__(message)
        self.general = general


# --- Where the files are --------------------------------------------------------


def _relative(path: str) -> PurePosixPath:
    parts = [p for p in path.replace("\\", "/").split("/") if p not in ("", ".")]
    if ".." in parts or path.startswith(("/", "\\")):
        raise FileMissing(f"Ablageort {path!r} ist ungültig", fv.DIRECTORY_INVALID)
    return PurePosixPath(*parts) if parts else PurePosixPath(".")


class FileSource:
    """Reads a primary document given its `Ablageort` and `Dateiname`."""

    async def read(self, ablageort: str | None, dateiname: str) -> bytes:  # pragma: no cover
        raise NotImplementedError


class FolderFiles(FileSource):
    """Files below a connection's exchange folder."""

    def __init__(self, base: Path, max_bytes: int, urls: UrlFiles | None = None) -> None:
        self.base = base
        self.max_bytes = max_bytes
        self.urls = urls

    async def read(self, ablageort, dateiname):
        if ablageort and ablageort.lower().startswith(("http://", "https://")) and self.urls:
            return await self.urls.read(ablageort, dateiname)
        path = self.base / _relative(ablageort or ".") / _relative(dateiname)
        if not path.is_file():
            raise FileMissing(f"Datei {dateiname!r} nicht gefunden")
        if path.stat().st_size > self.max_bytes:
            raise FileMissing(f"Datei {dateiname!r} ist zu groß")
        return await asyncio.to_thread(path.read_bytes)


class ZipFiles(FileSource):
    """Files in a ZIP sent over HTTP: `<Ablageort>/<Dateiname>`, or the
    `Dateiname` anywhere in the archive."""

    def __init__(
        self, archive: zipfile.ZipFile, max_bytes: int, urls: UrlFiles | None = None
    ) -> None:
        self.archive = archive
        self.max_bytes = max_bytes
        self.urls = urls
        self.names = {
            name: info
            for name in archive.namelist()
            if not (info := archive.getinfo(name)).is_dir()
        }

    async def read(self, ablageort, dateiname):
        if ablageort and ablageort.lower().startswith(("http://", "https://")) and self.urls:
            return await self.urls.read(ablageort, dateiname)
        wanted = str(_relative(ablageort or ".") / _relative(dateiname)).lstrip("./")
        info = self.names.get(wanted)
        if info is None:
            matches = [i for name, i in self.names.items() if PurePosixPath(name).name == dateiname]
            info = matches[0] if len(matches) == 1 else None
        if info is None:
            raise FileMissing(f"Datei {dateiname!r} nicht im Paket")
        if info.file_size > self.max_bytes:
            raise FileMissing(f"Datei {dateiname!r} ist zu groß")
        return self.archive.read(info)


class UrlFiles(FileSource):
    """Files at an http(s) `Ablageort` (WebDAV or a web server of the
    Fachverfahren), through the outbound guard."""

    def __init__(
        self, http: httpx.AsyncClient, allowed_networks: list[str], max_bytes: int
    ) -> None:
        self.http = http
        self.allowed = allowed_networks
        self.max_bytes = max_bytes

    async def read(self, ablageort, dateiname):
        url = f"{ablageort.rstrip('/')}/{dateiname}"
        try:
            await asyncio.to_thread(
                outbound.check, url, self.allowed, setting="DMS_INTEGRATION_ALLOWED_NETWORKS"
            )
        except outbound.OutboundRefused as exc:
            raise FileMissing(str(exc), fv.URL_INVALID) from exc
        try:
            async with self.http.stream(
                "GET", url, follow_redirects=False, timeout=60.0
            ) as response:
                if response.status_code != 200:
                    raise FileMissing(f"{url}: HTTP {response.status_code}")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data += chunk
                    if len(data) > self.max_bytes:
                        raise FileMissing(f"Datei {dateiname!r} ist zu groß")
                return bytes(data)
        except httpx.HTTPError as exc:
            raise FileMissing(f"{url}: {exc}", fv.URL_INVALID) from exc


# --- The DMS, as the Fachverfahren ---------------------------------------------


class DmsError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


class Dms:
    """folder-, document- and object-type-service, called with the
    Fachverfahren's principal."""

    def __init__(
        self,
        *,
        document_service_base_url: str,
        folder_service_base_url: str,
        object_type_service_base_url: str,
    ) -> None:
        self.documents = httpx.AsyncClient(base_url=document_service_base_url, timeout=120.0)
        self.folders = httpx.AsyncClient(base_url=folder_service_base_url, timeout=30.0)
        self.types = httpx.AsyncClient(base_url=object_type_service_base_url, timeout=30.0)
        self._types_cache: tuple[float, list[dict]] | None = None

    async def close(self) -> None:
        for client in (self.documents, self.folders, self.types):
            await client.aclose()

    @staticmethod
    def _check(response: httpx.Response) -> dict:
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise DmsError(response.status_code, str(detail)[:500])
        return response.json() if response.content else {}

    @staticmethod
    def _as(principal: str) -> dict:
        return {"X-DMS-Principal": principal}

    async def object_types(self) -> list[dict]:
        now = time.monotonic()
        if self._types_cache and self._types_cache[0] > now:
            return self._types_cache[1]
        response = await self.types.get("/object-types", headers=self._as("integration-service"))
        types = self._check(response)
        self._types_cache = (now + 60, types)
        return types

    async def folder(self, principal: str, folder_id: str) -> dict:
        return self._check(
            await self.folders.get(f"/folders/{folder_id}", headers=self._as(principal))
        )

    async def document(self, principal: str, document_id: str) -> dict:
        return self._check(
            await self.documents.get(f"/documents/{document_id}", headers=self._as(principal))
        )

    async def create_folder(
        self, principal, *, name, parent_id, object_type_id, attributes
    ) -> dict:
        body = {"name": name, "parent_id": parent_id or "root"}
        if object_type_id is not None:
            body["object_type_id"] = object_type_id
        if attributes:
            body["attributes"] = attributes
        return self._check(
            await self.folders.post("/folders", json=body, headers=self._as(principal))
        )

    async def create_document(
        self,
        principal,
        *,
        folder_id,
        title,
        filename,
        data,
        content_type,
        object_type_id,
        attributes,
    ) -> dict:
        form = {"title": title, "folder_id": folder_id}
        if object_type_id is not None:
            form["object_type_id"] = str(object_type_id)
        if attributes:
            form["attributes"] = json.dumps(attributes)
        files = {"file": (filename, data, content_type)}
        return self._check(
            await self.documents.post(
                "/documents", data=form, files=files, headers=self._as(principal)
            )
        )

    async def checkin(
        self, principal, document_id, *, base_version, filename, data, content_type, comment
    ):
        return self._check(
            await self.documents.post(
                f"/documents/{document_id}/versions",
                data={"expected_base_version_number": str(base_version), "comment": comment},
                files={"file": (filename, data, content_type)},
                headers=self._as(principal),
            )
        )

    async def patch(self, principal, kind: str, object_id: str, body: dict) -> dict:
        client, path = (
            (self.documents, "documents") if kind == "document" else (self.folders, "folders")
        )
        return self._check(
            await client.patch(f"/{path}/{object_id}", json=body, headers=self._as(principal))
        )


# --- Carrying out ----------------------------------------------------------------


@dataclass
class Outcome:
    request: fv.FvRequest | None
    results: list[fv.FvResult]
    general: str
    general_text: str | None = None
    error: str | None = None


def _item_code(code: str, suffix: str) -> str:
    return f"{code}{suffix}"


def _rights_or(code: str, exc: DmsError, not_found: str, other: str) -> list[str]:
    if exc.status == 403:
        return [fv.NO_RIGHTS]
    if exc.status == 404:
        return [_item_code(code, not_found)]
    return [_item_code(code, other)]


def _convert(raw: str | None, attribute_type: str | None, datentyp: str | None):
    """A metadatum's text as the attribute's type wants it."""
    if raw is None:
        return None
    kind = attribute_type or {
        "003": "boolean",
        "022": "integer",
        "023": "integer",
        "025": "integer",
    }.get(datentyp or "", None)
    if kind == "boolean":
        lowered = raw.strip().lower()
        if lowered in ("1", "true", "ja"):
            return True
        if lowered in ("0", "false", "nein"):
            return False
        raise ValueError(f"{raw!r} ist kein Wahrheitswert")
    if kind == "integer":
        return int(raw)
    return raw


def _datentyp(value) -> str:
    if isinstance(value, bool):
        return fv.DATATYPES["boolean"]
    if isinstance(value, int):
        return fv.DATATYPES["integer"]
    if isinstance(value, float):
        return fv.DATATYPES["decimal"]
    return fv.DATATYPES["string"]


class FvProcessor:
    def __init__(self, dms: Dms) -> None:
        self.dms = dms

    async def _type_for(self, typ: str | None, applies_to: str) -> dict | None:
        if not typ:
            return None
        wanted = typ.strip().casefold()
        for object_type in await self.dms.object_types():
            if (
                object_type.get("applies_to") == applies_to
                and object_type["name"].casefold() == wanted
            ):
                return object_type
        return None

    async def _attribute_types(self, object_type_id: int | None) -> dict[str, str]:
        if object_type_id is None:
            return {}
        for object_type in await self.dms.object_types():
            if object_type["id"] == object_type_id:
                return {
                    a["name"]: a.get("type", "string") for a in object_type.get("attributes") or []
                }
        return {}

    async def carry_out(
        self, request: fv.FvRequest, principal: str, files: FileSource, mapping
    ) -> list[fv.FvResult]:
        results = []
        for item in request.items:
            try:
                if request.code in ("0604", "0605"):
                    results.append(
                        await self._create(request.code, item, principal, files, mapping)
                    )
                elif request.code == "0601":
                    results.append(await self._update(item, principal, files))
                else:
                    results.append(await self._metadata(request.code, item, principal))
            except Exception as exc:  # noqa: BLE001 - one item never stops the others
                logger.exception("fvdaten_item_failed")
                results.append(
                    fv.FvResult(item.nummer, False, message=f"Interner Fehler: {exc}"[:500])
                )
        return results

    # 0604 / 0605 ----------------------------------------------------------------

    async def _create(self, code, item: fv.FvSgo, principal, files, mapping) -> fv.FvResult:
        param = fv.FvField("FachverfahrenObjektID", item.fv_object_id)
        if code == "0604":
            existing = await mapping.get(principal, item.fv_object_id)
            if existing is not None:
                return fv.FvResult(
                    item.nummer,
                    True,
                    existing,
                    parameters=[param, fv.FvField("Hinweis", "bereits angelegt")],
                )
        record = item.record
        parameters = [param]
        if item.parent_dms_id:
            try:
                await self.dms.folder(principal, item.parent_dms_id)
            except DmsError as exc:
                return fv.FvResult(
                    item.nummer,
                    False,
                    codes=_rights_or(code, exc, "001", "001"),
                    parameters=parameters,
                )
        if record.kind != "dokument":
            object_type = await self._type_for(record.metadata.get("Typ"), "folder")
            if record.metadata.get("Typ") and object_type is None:
                parameters.append(
                    fv.FvField("Hinweis", f"Typ {record.metadata['Typ']!r} ohne Objekttyp")
                )
            name = (
                " ".join(p for p in (record.kennzeichen, record.betreff) if p) or item.fv_object_id
            )
            try:
                created = await self.dms.create_folder(
                    principal,
                    name=name[:512],
                    parent_id=item.parent_dms_id,
                    object_type_id=object_type["id"] if object_type else None,
                    attributes=None,
                )
            except DmsError as exc:
                fail = "003" if code == "0604" else "005"
                return fv.FvResult(
                    item.nummer,
                    False,
                    codes=_rights_or(code, exc, "001", fail),
                    message=exc.detail,
                    parameters=parameters,
                )
            await mapping.put(principal, item.fv_object_id, created["id"], "folder")
            return fv.FvResult(item.nummer, True, created["id"], parameters=parameters)

        found = fv.primary_file(record)
        if found is None:
            missing = "003" if code == "0604" else "004"
            return fv.FvResult(
                item.nummer,
                False,
                codes=[_item_code(code, missing)],
                message="Kein Primärdokument",
                parameters=parameters,
            )
        version, file_ref = found
        try:
            data = await files.read(item.ablageort, file_ref.dateiname)
        except FileMissing as exc:
            specific = (
                "003"
                if code == "0604"
                else (
                    "002"
                    if exc.general == fv.DIRECTORY_INVALID
                    else "003"
                    if exc.general == fv.URL_INVALID
                    else "004"
                )
            )
            return fv.FvResult(
                item.nummer,
                False,
                codes=[_item_code(code, specific)],
                message=str(exc),
                parameters=parameters,
            )
        object_type = await self._type_for(record.metadata.get("Typ"), "document")
        if record.metadata.get("Typ") and object_type is None:
            parameters.append(
                fv.FvField("Hinweis", f"Typ {record.metadata['Typ']!r} ohne Objekttyp")
            )
        filename = file_ref.original_name or file_ref.dateiname
        content_type = (
            file_ref.content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
        )
        try:
            created = await self.dms.create_document(
                principal,
                folder_id=item.parent_dms_id or "root",
                title=(record.betreff or filename)[:512],
                filename=filename,
                data=data,
                content_type=content_type,
                object_type_id=object_type["id"] if object_type else None,
                attributes=None,
            )
        except DmsError as exc:
            fail = "003" if code == "0604" else "005"
            return fv.FvResult(
                item.nummer,
                False,
                codes=_rights_or(code, exc, "001", fail),
                message=exc.detail,
                parameters=parameters,
            )
        await mapping.put(principal, item.fv_object_id, created["id"], "document")
        parameters.append(fv.FvField("Version", str(created.get("current_version_number", 1))))
        return fv.FvResult(item.nummer, True, created["id"], parameters=parameters)

    # 0601 ------------------------------------------------------------------------

    async def _update(self, item: fv.FvDocumentUpdate, principal, files) -> fv.FvResult:
        try:
            document = await self.dms.document(principal, item.dms_id)
        except DmsError as exc:
            return fv.FvResult(item.nummer, False, codes=_rights_or("0601", exc, "001", "001"))
        parameters = []
        found = fv.primary_file(item.record)
        if found is not None:
            _, file_ref = found
            try:
                data = await files.read(item.ablageort, file_ref.dateiname)
            except FileMissing as exc:
                specific = {"0000016": "002", "0000017": "003"}.get(exc.general, "004")
                return fv.FvResult(
                    item.nummer, False, item.dms_id, codes=[f"0601{specific}"], message=str(exc)
                )
            filename = file_ref.original_name or file_ref.dateiname
            content_type = (
                file_ref.content_type
                or mimetypes.guess_type(filename)[0]
                or "application/octet-stream"
            )
            try:
                result = await self.dms.checkin(
                    principal,
                    item.dms_id,
                    base_version=document.get("current_version_number", 1),
                    filename=filename,
                    data=data,
                    content_type=content_type,
                    comment="FVDaten.DokumentAktualisieren",
                )
            except DmsError as exc:
                codes = [fv.NO_RIGHTS] if exc.status == 403 else ["0601005"]
                return fv.FvResult(item.nummer, False, item.dms_id, codes=codes, message=exc.detail)
            number = (result.get("version") or {}).get("version_number") or result.get(
                "version_number"
            )
            parameters.append(fv.FvField("Version", str(number or "")))
        if item.record.betreff and item.record.betreff != document.get("title"):
            try:
                await self.dms.patch(
                    principal, "document", item.dms_id, {"title": item.record.betreff[:512]}
                )
            except DmsError as exc:
                codes = [fv.NO_RIGHTS] if exc.status == 403 else ["0601007"]
                return fv.FvResult(item.nummer, False, item.dms_id, codes=codes, message=exc.detail)
            parameters.append(fv.FvField("Titel", item.record.betreff))
        if not parameters:
            parameters.append(fv.FvField("Hinweis", "nichts zu aktualisieren"))
        return fv.FvResult(item.nummer, True, item.dms_id, parameters=parameters)

    # 0609-0612 -------------------------------------------------------------------

    async def _object(self, principal, object_id) -> tuple[str, dict]:
        try:
            return "document", await self.dms.document(principal, object_id)
        except DmsError as exc:
            if exc.status != 404:
                raise
        return "folder", await self.dms.folder(principal, object_id)

    async def _metadata(self, code, item: fv.FvMetadata, principal) -> fv.FvResult:
        try:
            kind, current = await self._object(principal, item.dms_id)
        except DmsError as exc:
            return fv.FvResult(item.nummer, False, codes=_rights_or(code, exc, "001", "001"))
        attributes = dict(current.get("attributes") or {})
        types = await self._attribute_types(current.get("object_type_id"))
        problems: list[str] = []
        parameters: list[fv.FvField] = []
        for field_ in item.fields:
            name = (field_.name or "").strip()
            if not name or name == "Kennzeichen":
                problems.append(f"{code}002")
                continue
            if code == "0611":
                if name not in attributes:
                    problems.append("0611002")
                else:
                    value = attributes[name]
                    parameters.append(
                        fv.FvField(
                            name,
                            None
                            if value is None
                            else str(value).lower()
                            if isinstance(value, bool)
                            else str(value),
                            datentyp=_datentyp(value),
                        )
                    )
                continue
            if code == "0612":
                if name not in attributes:
                    problems.append("0612002")
                else:
                    attributes.pop(name)
                    parameters.append(fv.FvField(name))
                continue
            if code == "0609" and name in attributes:
                problems.append("0609006")
                continue
            if code == "0610" and name not in attributes:
                problems.append("0610002")
                continue
            if field_.wert is None:
                problems.append("0609008" if code == "0609" else "0610007")
                continue
            try:
                attributes[name] = _convert(field_.wert, types.get(name), field_.datentyp)
            except ValueError:
                problems.append("0609005" if code == "0609" else "0610004")
                continue
            parameters.append(fv.FvField(name, field_.wert))
        if problems:
            # 0611 still returns the values it could read.
            found = parameters if code == "0611" else []
            return fv.FvResult(
                item.nummer, False, item.dms_id, codes=sorted(set(problems)), parameters=found
            )
        if code != "0611":
            try:
                await self.dms.patch(principal, kind, item.dms_id, {"attributes": attributes})
            except DmsError as exc:
                failure = {"0609": "0609005", "0610": "0610004", "0612": "0612003"}[code]
                codes = [fv.NO_RIGHTS] if exc.status == 403 else [failure]
                return fv.FvResult(item.nummer, False, item.dms_id, codes=codes, message=exc.detail)
        return fv.FvResult(
            item.nummer,
            True,
            item.dms_id,
            parameters=parameters or [fv.FvField("Ergebnis", "erfolgreich")],
        )


def open_zip(data: bytes, max_files: int = 10000) -> tuple[bytes, zipfile.ZipFile]:
    """The FVDaten message inside a ZIP and the archive (for its files)."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise fv.FvError("Kein gültiges ZIP-Archiv", fv.INVALID_XML) from exc
    names = [n for n in archive.namelist() if not n.endswith("/")]
    if len(names) > max_files:
        raise fv.FvError("Zu viele Dateien im Paket", fv.INVALID_XML)
    for name in sorted(n for n in names if n.lower().endswith(".xml")):
        content = archive.read(name)
        if fv.code_of(content):
            return content, archive
    raise fv.FvError("Keine FVDaten-Nachricht im Paket", fv.INVALID_XML)
