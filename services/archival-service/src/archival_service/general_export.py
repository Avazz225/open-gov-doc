"""General export for inter-agency handoff, synchronous (a downloadable
response, same shape as document-service's `POST /documents/{id}/export`,
P28-S1) - NOT the disposal pipeline's async, multi-phase, encrypted transfer
state machine (`case_pipeline.py`/`pipeline.py`): a one-shot, on-demand
handoff package, not a legally significant records-disposal operation, so
none of that machinery's retry/verification/encryption phases apply here.

- XDOMEA (14.2, Post-Roadmap Phase 31 Session 13a, ADR 0126): an
  `Abgabe.Abgabe.0401` package (ZIP: `abgabe.xml` + `dokumente/<paketname>`)
  for an arbitrary `document-service` Document or `case-service` Case.
- XJustiz (14.2, Post-Roadmap Phase 31 Session 13c, ADR 0129): a
  `nachricht.gds.uebermittlungSchriftgutobjekte.0005005` package (ZIP:
  `xjustiz_nachricht.xml` - the exact filename XJustiz's own specification
  mandates - + `dokumente/<paketname>`), same shape, same data-fetching
  logic, different message format via `xjustiz.py`.

Since P104-S3 (ADR 0279) every package can carry the TR-ESOR evidence of
the exported versions under `beweiswerterhaltung/`: the caller passes an
`evidence` lookup, which returns the files for one version (none for a
version that isn't preserved)."""

import io
import zipfile
from collections.abc import Awaitable, Callable

import dms_xdomea
import httpx
from dms_xdomea import messages as xm

from archival_service import xdomea, xjustiz
from archival_service.clients import CaseClient, DocumentClient

_ABGABE_MESSAGE_FILENAME = "abgabe.xml"
_XJUSTIZ_MESSAGE_FILENAME = "xjustiz_nachricht.xml"


def _abgabe_31(
    *, leser_name: str, autor_name: str, process_id: str, documents: list[dict], case: dict | None
) -> bytes:
    """The 3.1.0 profile of the 0401 (P105-S15, ADR 0285 Decision 6): the
    same entries as the 4.0.0 builders, built and validated by
    `dms_xdomea.messages`."""
    records = [
        xm.Sgo(
            kind="Dokument",
            uuid=xm.deterministic_uuid("document", d["document_id"]),
            betreff=d.get("title") or d.get("original_filename"),
            versions=[
                xm.FileVersion(
                    nummer=str(d["version_number"]),
                    dateiname=d["package_filename"],
                    original_name=d.get("original_filename"),
                    content_type=d.get("content_type"),
                )
            ],
        )
        for d in documents
    ]
    if case is not None:
        records = [
            xm.Sgo(
                kind="Vorgang",
                uuid=xm.deterministic_uuid("case", case["id"]),
                betreff=case.get("name"),
                kennzeichen=case.get("vorgangsnummer"),
                children=records,
            )
        ]
    envelope = xm.Envelope(
        version="3.1.0",
        process_id=process_id,
        sender=xm.Party(autor_name),
        recipient=xm.Party(leser_name),
    )
    try:
        return xm.abgabe(envelope, records)
    except dms_xdomea_errors as exc:
        raise ExportError(f"XDOMEA-Nachricht ungueltig: {exc}") from exc


dms_xdomea_errors = (dms_xdomea.ValidationError, ValueError)

# (document_id, version_number) -> [(path inside the ZIP, bytes)]
EvidenceLookup = Callable[[str, int], Awaitable[list[tuple[str, bytes]]]]


async def _evidence_files(
    evidence: EvidenceLookup | None, versions: list[tuple[str, int]]
) -> list[tuple[str, bytes]]:
    if evidence is None:
        return []
    files: list[tuple[str, bytes]] = []
    for document_id, version_number in versions:
        files.extend(await evidence(document_id, version_number))
    return files


class ExportError(Exception):
    """The generated XDOMEA message failed schema validation (should be
    unreachable in practice - `xdomea.py`'s builders are exercised by their
    own unit tests - but caught explicitly rather than left to surface as an
    unhandled 500, same idiom as `pipeline.PipelineError`)."""


def _resolve_export_version(reference: dict) -> int | None:
    """Which version to export for one case document reference (Phase 52
    Session 4, ADR 0170) - a closed case's reference carries its frozen
    `snapshot_version_number` (set once, at closure, `case_service.
    repository.close_case`); an OPEN case's reference instead carries a
    live `current_version_number`, resolved fresh by case-service on every
    read (`case_service.main._resolve_reference`, only while `case.status
    == "open"`). The two fields are mutually exclusive by construction, not
    by convention - checking snapshot first and falling back to current is
    therefore exhaustive, not a heuristic guess. Before this fix, only
    `snapshot_version_number` was ever consulted, so every reference on an
    open case was silently excluded - a schema-valid but document-less
    export, with no error anywhere in the response. `.get()`, not `[...]`,
    since some callers' fixtures predate this field."""
    snapshot = reference.get("snapshot_version_number")
    if snapshot is not None:
        return snapshot
    return reference.get("current_version_number")


class ReferencedDocumentMissingError(Exception):
    """A case's `CaseDocumentReference` points at a document/version that no
    longer exists in document-service (data drift - e.g. the document was
    since deleted/purged while the reference itself was never cleaned up).
    Found live during this session's own verification against the real dev
    stack: a case's referenced document had genuinely been removed, and a
    blanket `httpx.HTTPStatusError` catch in `main.py` would otherwise
    mislabel this as "case unknown" - a materially different, misleading
    diagnosis. Deliberately a DISTINCT exception from a 404 on the case
    itself (`CaseClient.get_case`, checked by `main.py` before this function
    is even called)."""


async def build_document_export_package(
    document_id: str,
    *,
    document_client: DocumentClient,
    leser_name: str,
    evidence: EvidenceLookup | None = None,
    xdomea_version: str = "4.0.0",
    autor_name: str = xdomea.PRODUCT,
) -> bytes:
    """Exports the CURRENT version only (same scope as document-service's
    own `POST /documents/{id}/export`, P28-S1) - not the full version
    history."""
    document = await document_client.get_document(document_id)
    version_number = document["current_version_number"]
    version = await document_client.get_version(document_id, version_number)
    content_type = version.get("content_type")
    filename = xdomea.package_filename(document_id, version_number, content_type)
    content = await document_client.download_version_content(document_id, version_number)

    entry = {
        "document_id": document_id,
        "version_number": version_number,
        "content_type": content_type,
        "original_filename": version.get("filename"),
        "package_filename": filename,
    }
    if xdomea_version == "3.1.0":
        message_xml = _abgabe_31(
            leser_name=leser_name,
            autor_name=autor_name,
            process_id=xm.deterministic_uuid("document", document_id, "abgabe-prozess"),
            documents=[{**entry, "title": document.get("title")}],
            case=None,
        )
    else:
        message_xml = xdomea.build_abgabe_message_for_document(
            entry, leser_name=leser_name, autor_name=autor_name
        )
        try:
            xdomea.validate_abgabe_message(message_xml)
        except xdomea.ValidationError as exc:
            raise ExportError(f"XDOMEA-Nachricht ungueltig: {exc}") from exc

    proofs = await _evidence_files(evidence, [(document_id, version_number)])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(_ABGABE_MESSAGE_FILENAME, message_xml)
        archive.writestr(f"dokumente/{filename}", content)
        for path, data in proofs:
            archive.writestr(path, data)
    return buffer.getvalue()


async def build_case_export_package(
    case: dict,
    *,
    case_client: CaseClient,
    document_client: DocumentClient,
    leser_name: str,
    evidence: EvidenceLookup | None = None,
    xdomea_version: str = "4.0.0",
    autor_name: str = xdomea.PRODUCT,
) -> bytes:
    """Exports every currently-active document reference of the case -
    unlike disposal, the case does NOT need to be closed; any case may be
    exported for handoff. `case` is the ALREADY-FETCHED case dict (see
    `main.py`'s `export_case_xdomea` - fetching it there, not here, lets the
    caller cleanly distinguish "case unknown" (404 on `get_case` itself)
    from `ReferencedDocumentMissingError` (404 on one of the case's OWN
    document references) instead of a single blanket `httpx.HTTPStatusError`
    catch conflating both into a misleading "case unknown" - found live
    during this session's own verification, see that exception's
    docstring). Version resolution since Phase 52 Session 4 (ADR 0170) uses
    `_resolve_export_version` (snapshot for a closed case, live current
    version for an open one) - NOT the plain `snapshot_version_number is
    not None` filter `case_pipeline._build_package` uses for the disposal
    path, which is only safe there because disposal is unreachable for an
    open case in the first place (`case_service`'s own `CaseNotClosedError`
    gate on `POST /cases/{id}/archive-request`); reusing it here silently
    dropped every reference on an open case, this function's own explicitly
    stated purpose."""
    case_id = case["id"]
    references = await case_client.list_document_references(case_id)
    active_references = [r for r in references if r["removed_at"] is None]

    documents: list[dict] = []
    contents: dict[str, bytes] = {}
    for reference in active_references:
        version_number = _resolve_export_version(reference)
        if version_number is None:
            continue
        document_id = reference["document_id"]
        try:
            version = await document_client.get_version(document_id, version_number)
            content = await document_client.download_version_content(document_id, version_number)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise ReferencedDocumentMissingError(
                    f"Vom Fall {case_id!r} referenziertes Dokument {document_id!r} "
                    f"(Version {version_number}) existiert nicht mehr"
                ) from exc
            raise
        content_type = version.get("content_type")
        filename = xdomea.package_filename(document_id, version_number, content_type)
        documents.append(
            {
                "document_id": document_id,
                "version_number": version_number,
                "content_type": content_type,
                "original_filename": version.get("filename"),
                "package_filename": filename,
            }
        )
        contents[filename] = content

    if xdomea_version == "3.1.0":
        message_xml = _abgabe_31(
            leser_name=leser_name,
            autor_name=autor_name,
            process_id=xm.deterministic_uuid("case", case_id, "abgabe-prozess"),
            documents=documents,
            case=case,
        )
    else:
        message_xml = xdomea.build_abgabe_message_for_case(
            case, documents, leser_name=leser_name, autor_name=autor_name
        )
        try:
            xdomea.validate_abgabe_message(message_xml)
        except xdomea.ValidationError as exc:
            raise ExportError(f"XDOMEA-Nachricht ungueltig: {exc}") from exc

    proofs = await _evidence_files(
        evidence, [(d["document_id"], d["version_number"]) for d in documents]
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(_ABGABE_MESSAGE_FILENAME, message_xml)
        for filename, data in contents.items():
            archive.writestr(f"dokumente/{filename}", data)
        for path, data in proofs:
            archive.writestr(path, data)
    return buffer.getvalue()


async def build_document_export_package_xjustiz(
    document_id: str,
    *,
    document_client: DocumentClient,
    empfaenger_name: str,
    evidence: EvidenceLookup | None = None,
) -> bytes:
    """XJustiz counterpart to `build_document_export_package` above - same
    data fetching, different message format (`xjustiz.py`)."""
    document = await document_client.get_document(document_id)
    version_number = document["current_version_number"]
    version = await document_client.get_version(document_id, version_number)
    content_type = version.get("content_type")
    title = document.get("title") or document_id
    filename = xjustiz.package_filename(title, document_id, version_number, content_type)
    content = await document_client.download_version_content(document_id, version_number)

    entry = {
        "document_id": document_id,
        "version_number": version_number,
        "content_type": content_type,
        "title": title,
        "package_filename": filename,
    }
    message_xml = xjustiz.build_uebermittlung_schriftgutobjekte_for_document(
        entry, empfaenger_name=empfaenger_name
    )
    try:
        xjustiz.validate_uebermittlung_schriftgutobjekte(message_xml)
    except xjustiz.ValidationError as exc:
        raise ExportError(f"XJustiz-Nachricht ungueltig: {exc}") from exc

    proofs = await _evidence_files(evidence, [(document_id, version_number)])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(_XJUSTIZ_MESSAGE_FILENAME, message_xml)
        archive.writestr(f"dokumente/{filename}", content)
        for path, data in proofs:
            archive.writestr(path, data)
    return buffer.getvalue()


async def build_case_export_package_xjustiz(
    case: dict,
    *,
    case_client: CaseClient,
    document_client: DocumentClient,
    empfaenger_name: str,
    evidence: EvidenceLookup | None = None,
) -> bytes:
    """XJustiz counterpart to `build_case_export_package` above - same data
    fetching (incl. the same `ReferencedDocumentMissingError` data-integrity
    check and the same `_resolve_export_version` open/closed-case version
    resolution, Phase 52 Session 4/ADR 0170), different message format
    (`xjustiz.py`, mapping the case to a `Type.GDS.Akte` rather than an
    XDOMEA-style `Vorgang`). `case` is the ALREADY-FETCHED case dict, same
    reasoning as `build_case_export_package`."""
    case_id = case["id"]
    references = await case_client.list_document_references(case_id)
    active_references = [r for r in references if r["removed_at"] is None]

    documents: list[dict] = []
    contents: dict[str, bytes] = {}
    for reference in active_references:
        version_number = _resolve_export_version(reference)
        if version_number is None:
            continue
        document_id = reference["document_id"]
        try:
            version = await document_client.get_version(document_id, version_number)
            content = await document_client.download_version_content(document_id, version_number)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise ReferencedDocumentMissingError(
                    f"Vom Fall {case_id!r} referenziertes Dokument {document_id!r} "
                    f"(Version {version_number}) existiert nicht mehr"
                ) from exc
            raise
        content_type = version.get("content_type")
        title = version.get("filename") or document_id
        filename = xjustiz.package_filename(title, document_id, version_number, content_type)
        documents.append(
            {
                "document_id": document_id,
                "version_number": version_number,
                "content_type": content_type,
                "title": title,
                "package_filename": filename,
            }
        )
        contents[filename] = content

    message_xml = xjustiz.build_uebermittlung_schriftgutobjekte_for_case(
        case, documents, empfaenger_name=empfaenger_name
    )
    try:
        xjustiz.validate_uebermittlung_schriftgutobjekte(message_xml)
    except xjustiz.ValidationError as exc:
        raise ExportError(f"XJustiz-Nachricht ungueltig: {exc}") from exc

    proofs = await _evidence_files(
        evidence, [(d["document_id"], d["version_number"]) for d in documents]
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(_XJUSTIZ_MESSAGE_FILENAME, message_xml)
        for filename, data in contents.items():
            archive.writestr(f"dokumente/{filename}", data)
        for path, data in proofs:
            archive.writestr(path, data)
    return buffer.getvalue()
