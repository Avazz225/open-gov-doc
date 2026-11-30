"""A mock TR-ESOR middleware speaking S.4 1.3 (P104-S1, ADR 0279, decision 4).

For tests and the live check, not for production: it keeps packages in
memory and hands out evidence records that are fixtures, not hash trees (a
real evidence record needs a real middleware with a timestamp service).
What it does check is the part OG Doc is responsible for:
- every request is validated against the official schemas; an invalid one
  gets a SOAP fault naming the schema error;
- the `SOAPAction` header must name the operation of the body element;
- every response is validated too before it is sent, so OG Doc's parser is
  tested against schema-valid answers.

Run it on its own with
`uvicorn archival_service.preservation.mock_s4:app --port 8099`.
`create_app()` gives each test its own instance; `MockState.reject_next`
makes the next request fail with a given `ResultMajor`."""

from __future__ import annotations

import base64
import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from fastapi import FastAPI, Request, Response
from lxml import etree

from archival_service.preservation import schema
from archival_service.preservation.schema import DSS_NS, MD_NS, PRES_NS, TR_NS, XAIP_NS

SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
PROFILE_ID = "http://www.bsi.bund.de/tr-esor/V1.3/profile/S.4/v1.0_MIN"
RESULT_OK = "http://www.bsi.bund.de/tr-esor/api/1.3/resultmajor#ok"
RESULT_ERROR = "http://www.bsi.bund.de/tr-esor/api/1.3/resultmajor#error"
MINOR_UNKNOWN_AOID = "http://www.bsi.bund.de/tr-esor/api/1.3/resultminor/arl/unknownAOID"
# Marks the mock's evidence records as fixtures; a verifier rejects them.
FIXTURE_PREFIX = b"OGDOC-MOCK-EVIDENCE-RECORD:"

_OPERATIONS = {
    "ArchiveSubmissionRequest": "ArchiveSubmission",
    "ArchiveUpdateRequest": "ArchiveUpdate",
    "ArchiveRetrievalRequest": "ArchiveRetrieval",
    "ArchiveEvidenceRequest": "ArchiveEvidence",
    "ArchiveDeletionRequest": "ArchiveDeletion",
    "RetrieveInfoRequest": "RetrieveInfo",
    "VerifyRequest": "Verify",
}


def _q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


@dataclass
class ArchivedObject:
    versions: dict[str, bytes] = field(default_factory=dict)  # VersionID -> XAIP bytes


@dataclass
class MockState:
    objects: dict[str, ArchivedObject] = field(default_factory=dict)
    requests: list[str] = field(default_factory=list)  # operation names, in order
    deletions: list[dict] = field(default_factory=list)
    # (ResultMajor, ResultMinor, message) for the next request, then cleared.
    reject_next: tuple[str, str | None, str] | None = None
    # True: ArchiveEvidence answers without records, as a real middleware
    # does until its next timestamp batch.
    evidence_pending: bool = False


def _fault(message: str) -> Response:
    envelope = etree.Element(_q(SOAP_NS, "Envelope"), nsmap={"soap": SOAP_NS})
    fault = etree.SubElement(etree.SubElement(envelope, _q(SOAP_NS, "Body")), _q(SOAP_NS, "Fault"))
    etree.SubElement(fault, "faultcode").text = "soap:Client"
    etree.SubElement(fault, "faultstring").text = message
    return Response(
        etree.tostring(envelope, xml_declaration=True, encoding="UTF-8"),
        status_code=500,
        media_type="text/xml",
    )


def _response(tag: str, request: etree._Element, ns: str = TR_NS) -> etree._Element:
    element = etree.Element(
        _q(ns, tag), nsmap={"tr": TR_NS, "dss": DSS_NS, "xaip": XAIP_NS, "pres": PRES_NS}
    )
    if request.get("RequestID"):
        element.set("RequestID", request.get("RequestID"))
    element.set("Profile", PROFILE_ID)
    return element


def _result(parent: etree._Element, major: str, minor: str | None = None, message: str = ""):
    result = etree.SubElement(parent, _q(DSS_NS, "Result"))
    etree.SubElement(result, _q(DSS_NS, "ResultMajor")).text = major
    if minor:
        etree.SubElement(result, _q(DSS_NS, "ResultMinor")).text = minor
    if message:
        text = etree.SubElement(result, _q(DSS_NS, "ResultMessage"))
        text.set("{http://www.w3.org/XML/1998/namespace}lang", "de")
        text.text = message


def _send(element: etree._Element) -> Response:
    # The mock's own answers must be schema-valid; a bug here should fail
    # loudly in the tests rather than teach OG Doc a wrong format.
    schema.validate(element)
    envelope = etree.Element(_q(SOAP_NS, "Envelope"), nsmap={"soap": SOAP_NS})
    etree.SubElement(envelope, _q(SOAP_NS, "Body")).append(element)
    return Response(
        etree.tostring(envelope, xml_declaration=True, encoding="UTF-8"), media_type="text/xml"
    )


def _profile(parent: etree._Element) -> None:
    profile = etree.SubElement(parent, _q(PRES_NS, "Profile"), nsmap={"md": MD_NS})
    etree.SubElement(profile, _q(MD_NS, "ProfileIdentifier")).text = PROFILE_ID
    for name in _OPERATIONS.values():
        operation = etree.SubElement(profile, _q(MD_NS, "Operation"))
        etree.SubElement(operation, _q(MD_NS, "Name")).text = name
    period = etree.SubElement(profile, _q(PRES_NS, "ProfileValidityPeriod"))
    etree.SubElement(period, _q(PRES_NS, "ValidFrom")).text = "2024-01-01T00:00:00Z"
    etree.SubElement(profile, _q(PRES_NS, "PreservationStorageModel")).text = "WithStorage"
    for goal in ("pds", "pgd", "aug"):
        etree.SubElement(
            profile, _q(PRES_NS, "PreservationGoal")
        ).text = f"http://uri.etsi.org/19512/goal/{goal}"
    evidence_format = etree.SubElement(profile, _q(PRES_NS, "EvidenceFormat"))
    etree.SubElement(evidence_format, _q(MD_NS, "FormatID")).text = "urn:ietf:rfc:4998"


def _version_ids(xaip: etree._Element) -> list[str]:
    return [
        manifest.get("VersionID")
        for manifest in xaip.iterfind(
            f"{_q(XAIP_NS, 'packageHeader')}/{_q(XAIP_NS, 'versionManifest')}"
        )
    ]


def _as_xaip(package: etree._Element) -> etree._Element:
    """A retrieval answers with an XAIP (the schema allows nothing else): a
    stored delta package becomes the version's XAIP - the same content
    without its `updateSection`. A real middleware returns the merged
    package; for OG Doc's checks the version's own objects are what count."""
    if etree.QName(package).localname != "DXAIP":
        return package
    package.tag = _q(XAIP_NS, "XAIP")
    for update in package.findall(_q(XAIP_NS, "updateSection")):
        package.remove(update)
    return package


def fixture_evidence(aoid: str, version_id: str, package: bytes) -> bytes:
    return FIXTURE_PREFIX + f"{aoid}/{version_id}:".encode() + hashlib.sha256(package).digest()


def create_app() -> FastAPI:
    app = FastAPI(title="mock TR-ESOR S.4")
    state = MockState()
    app.state.mock = state

    @app.post("/{path:path}")
    async def endpoint(path: str, request: Request) -> Response:  # noqa: ARG001
        try:
            envelope = schema.parse(await request.body())
        except etree.XMLSyntaxError as exc:
            return _fault(f"kein XML: {exc}")
        body = envelope.find(_q(SOAP_NS, "Body"))
        if envelope.tag != _q(SOAP_NS, "Envelope") or body is None or len(body) != 1:
            return _fault("kein SOAP-1.1-Envelope mit genau einem Body-Element")
        payload = body[0]
        local = etree.QName(payload).localname
        operation = _OPERATIONS.get(local)
        if operation is None:
            return _fault(f"unbekannte Operation {local}")
        action = (request.headers.get("SOAPAction") or "").strip('"')
        if action != f"http://www.bsi.bund.de/tr-esor/{operation}":
            return _fault(f"SOAPAction {action!r} passt nicht zu {local}")
        try:
            schema.validate(payload)
        except schema.SchemaInvalidError as exc:
            return _fault(f"Schemafehler: {exc}")
        state.requests.append(operation)

        response_tag = "VerifyResponse" if local == "VerifyRequest" else f"{operation}Response"
        response_ns = DSS_NS if local == "VerifyRequest" else TR_NS
        if state.reject_next is not None:
            major, minor, message = state.reject_next
            state.reject_next = None
            answer = _response(response_tag, payload, response_ns)
            _result(answer, major, minor, message)
            return _send(answer)
        return _send(_handle(state, local, payload, response_tag, response_ns))

    return app


def _handle(
    state: MockState, local: str, payload: etree._Element, response_tag: str, response_ns: str
) -> etree._Element:
    answer = _response(response_tag, payload, response_ns)
    aoid = (payload.findtext(_q(TR_NS, "AOID")) or "").strip()

    if local == "RetrieveInfoRequest":
        _result(answer, RESULT_OK)
        _profile(answer)
        return answer

    if local == "ArchiveSubmissionRequest":
        xaip = payload.find(_q(XAIP_NS, "XAIP"))
        if xaip is None:
            _result(answer, RESULT_ERROR, None, "nur XAIP-Übergabe wird unterstützt")
            return answer
        new_aoid = str(uuid.uuid4())
        package = etree.tostring(xaip)
        state.objects[new_aoid] = ArchivedObject({v: package for v in _version_ids(xaip)})
        _result(answer, RESULT_OK)
        etree.SubElement(answer, _q(TR_NS, "AOID")).text = new_aoid
        return answer

    if local == "ArchiveUpdateRequest":
        dxaip = payload.find(_q(XAIP_NS, "DXAIP"))
        update_aoid = dxaip.findtext(f"{_q(XAIP_NS, 'packageHeader')}/{_q(XAIP_NS, 'AOID')}") or ""
        stored = state.objects.get(update_aoid.strip())
        if stored is None:
            _result(answer, RESULT_ERROR, MINOR_UNKNOWN_AOID, "AOID unbekannt")
            return answer
        package = etree.tostring(dxaip)
        versions = _version_ids(dxaip)
        for version in versions:
            stored.versions[version] = package
        _result(answer, RESULT_OK)
        etree.SubElement(answer, _q(TR_NS, "VersionID")).text = versions[-1]
        return answer

    stored = state.objects.get(aoid) if aoid else None
    if local in ("ArchiveRetrievalRequest", "ArchiveEvidenceRequest", "ArchiveDeletionRequest"):
        if stored is None:
            _result(answer, RESULT_ERROR, MINOR_UNKNOWN_AOID, "AOID unbekannt")
            return answer

    if local == "ArchiveRetrievalRequest":
        wanted = [v.text for v in payload.iterfind(_q(TR_NS, "VersionID"))]
        version = wanted[-1] if wanted else list(stored.versions)[-1]
        if version not in stored.versions:
            _result(answer, RESULT_ERROR, None, f"Version {version} unbekannt")
            return answer
        _result(answer, RESULT_OK)
        answer.append(_as_xaip(schema.parse(stored.versions[version])))
        return answer

    if local == "ArchiveEvidenceRequest":
        wanted = [v.text for v in payload.iterfind(_q(TR_NS, "VersionID"))] or list(stored.versions)
        _result(answer, RESULT_OK)
        for version in [] if state.evidence_pending else wanted:
            if version not in stored.versions:
                continue
            record = etree.SubElement(answer, _q(XAIP_NS, "evidenceRecord"), AOID=aoid)
            record.set("VersionID", version)
            etree.SubElement(record, _q(XAIP_NS, "asn1EvidenceRecord")).text = base64.b64encode(
                fixture_evidence(aoid, version, stored.versions[version])
            ).decode("ascii")
        return answer

    if local == "ArchiveDeletionRequest":
        reason = payload.find(f"{_q(DSS_NS, 'OptionalInputs')}/{_q(TR_NS, 'ReasonOfDeletion')}")
        state.deletions.append(
            {
                "aoid": aoid,
                "requestor": reason.findtext(_q(TR_NS, "RequestorName"))
                if reason is not None
                else None,
                "reason": reason.findtext(_q(TR_NS, "RequestInfo")) if reason is not None else None,
                "at": datetime.now(UTC).isoformat(),
            }
        )
        del state.objects[aoid]
        _result(answer, RESULT_OK)
        return answer

    # VerifyRequest: accepts the mock's own fixtures for a package it holds.
    asn1 = payload.findtext(f".//{_q(XAIP_NS, 'asn1EvidenceRecord')}")
    data = base64.b64decode(asn1) if asn1 else b""
    known = any(
        data == fixture_evidence(obj_aoid, version, package)
        for obj_aoid, obj in state.objects.items()
        for version, package in obj.versions.items()
    )
    if known:
        _result(answer, "urn:oasis:names:tc:dss:1.0:resultmajor:Success")
    else:
        _result(
            answer,
            "urn:oasis:names:tc:dss:1.0:resultmajor:RequesterError",
            None,
            "Beweisnachweis unbekannt",
        )
    return answer


app = create_app()
