"""TR-ESOR S.4 1.3 over SOAP (P104-S1, ADR 0279; BSI TR-03125 annex E).

The binding of the official `tr-esor-S-4-v1.3.wsdl`: SOAP 1.1,
document/literal, one endpoint, the operation named by
`SOAPAction: "http://www.bsi.bund.de/tr-esor/<Operation>"`; the body holds
exactly one `tr:<Operation>Request` (`dss:VerifyRequest` for Verify).
Built with `lxml` and `httpx`, without a SOAP framework: the requests are a
handful of elements, and every one is validated against the vendored
schemas before it is sent.

Transport is HTTPS with a client certificate (mutual TLS), as middleware
deployments expect: `build_ssl_context` turns the PEMs from the admin
settings into an `ssl.SSLContext`."""

from __future__ import annotations

import base64
import os
import ssl
import tempfile
import uuid

import httpx
from lxml import etree

from archival_service.preservation import schema
from archival_service.preservation.backend import (
    EvidenceRecord,
    MiddlewareRejectedError,
    PreservationBackend,
    PreservationError,
    Profile,
    Result,
    SubmissionResult,
    TransportError,
    VerifyResult,
)
from archival_service.preservation.schema import (
    DSS_NS,
    MD_NS,
    PRES_NS,
    TR_NS,
    XAIP_NS,
)

SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
ACTION_BASE = "http://www.bsi.bund.de/tr-esor/"


class RequestInvalidError(PreservationError):
    """OG Doc built a request the schemas reject; it was not sent."""


class TlsConfigError(PreservationError):
    """The certificates or the key in the settings can't be used."""


def _q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


def build_ssl_context(
    *,
    ca_pem: str | None = None,
    client_cert_pem: str | None = None,
    client_key_pem: str | None = None,
    verify: bool = True,
) -> ssl.SSLContext:
    """A TLS context for the middleware. `ca_pem` replaces the system's
    trust store when given (a middleware usually has an internal CA). The
    client certificate and key are written to a private temporary
    directory only for `load_cert_chain`, which reads files, and removed
    straight after."""
    try:
        context = (
            ssl.create_default_context(cadata=ca_pem) if ca_pem else (ssl.create_default_context())
        )
    except (ssl.SSLError, ValueError) as exc:
        raise TlsConfigError(f"CA-Zertifikat unbrauchbar: {exc}") from exc
    if not verify:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    if client_cert_pem or client_key_pem:
        if not (client_cert_pem and client_key_pem):
            raise TlsConfigError("Client-Zertifikat und Schlüssel gehören zusammen")
        with tempfile.TemporaryDirectory(prefix="ogdoc-tls-") as directory:
            cert_path = os.path.join(directory, "client.pem")
            key_path = os.path.join(directory, "client.key")
            for path, content in ((cert_path, client_cert_pem), (key_path, client_key_pem)):
                descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "w") as handle:
                    handle.write(content)
            try:
                context.load_cert_chain(cert_path, key_path)
            except (ssl.SSLError, ValueError) as exc:
                raise TlsConfigError(
                    f"Client-Zertifikat oder Schlüssel unbrauchbar: {exc}"
                ) from exc
    return context


def parse_result(element: etree._Element) -> Result:
    ns = {"dss": DSS_NS}
    result = element.find("dss:Result", ns)
    if result is None:
        raise TransportError("Antwort ohne dss:Result")
    return Result(
        major=(result.findtext("dss:ResultMajor", namespaces=ns) or "").strip(),
        minor=(result.findtext("dss:ResultMinor", namespaces=ns) or "").strip() or None,
        message=(result.findtext("dss:ResultMessage", namespaces=ns) or "").strip() or None,
    )


class TrEsorS4Backend(PreservationBackend):
    def __init__(
        self,
        endpoint: str,
        *,
        profile: str | None = None,
        timeout_seconds: float = 120.0,
        verify: ssl.SSLContext | bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._endpoint = endpoint
        self._profile = profile
        self._client = httpx.AsyncClient(
            timeout=timeout_seconds, verify=verify, transport=transport
        )

    async def close(self) -> None:
        await self._client.aclose()

    # --- the envelope ------------------------------------------------------------------

    def _request(self, tag: str, ns: str = TR_NS) -> etree._Element:
        element = etree.Element(_q(ns, tag), nsmap={"tr": TR_NS, "dss": DSS_NS, "xaip": XAIP_NS})
        element.set("RequestID", str(uuid.uuid4()))
        if self._profile:
            element.set("Profile", self._profile)
        return element

    async def _call(
        self, operation: str, request: etree._Element, *, any_result: bool = False
    ) -> etree._Element:
        """Sends one request and returns the response element. A result
        that isn't a success raises `MiddlewareRejectedError`, unless
        `any_result` (Verify: a negative check is an answer, not an error)."""
        try:
            schema.validate(request)
        except schema.SchemaInvalidError as exc:
            raise RequestInvalidError(f"{operation}: Anfrage ungültig - {exc}") from exc
        envelope = etree.Element(_q(SOAP_NS, "Envelope"), nsmap={"soap": SOAP_NS})
        etree.SubElement(envelope, _q(SOAP_NS, "Body")).append(request)
        body = etree.tostring(envelope, xml_declaration=True, encoding="UTF-8")
        try:
            response = await self._client.post(
                self._endpoint,
                content=body,
                headers={
                    "Content-Type": "text/xml; charset=utf-8",
                    "SOAPAction": f'"{ACTION_BASE}{operation}"',
                },
            )
        except httpx.HTTPError as exc:
            # Some TLS refusals (a missing client certificate) carry no text.
            reason = str(exc) or type(exc).__name__
            raise TransportError(f"{operation}: Middleware nicht erreichbar - {reason}") from exc

        # SOAP 1.1 sends a fault with status 500, so read the body first.
        try:
            answer = schema.parse(response.content)
        except etree.XMLSyntaxError as exc:
            error = TransportError(f"{operation}: keine SOAP-Antwort (HTTP {response.status_code})")
            error.retryable = response.status_code >= 500
            raise error from exc
        answer_body = answer.find(_q(SOAP_NS, "Body"))
        payload = answer_body[0] if answer_body is not None and len(answer_body) else None
        if payload is None:
            raise TransportError(f"{operation}: SOAP-Antwort ohne Inhalt")
        if payload.tag == _q(SOAP_NS, "Fault"):
            fault = (payload.findtext("faultstring") or "").strip()
            raise MiddlewareRejectedError(f"{operation}: SOAP-Fault - {fault or 'ohne Text'}")
        if response.status_code >= 400:
            error = TransportError(f"{operation}: HTTP {response.status_code}")
            error.retryable = response.status_code >= 500
            raise error
        result = parse_result(payload)
        if not result.ok and not any_result:
            raise MiddlewareRejectedError(
                f"{operation}: {result.major}"
                + (f" / {result.minor}" if result.minor else "")
                + (f" - {result.message}" if result.message else ""),
                result_major=result.major,
                result_minor=result.minor,
            )
        return payload

    async def _call_with(
        self, operation: str, request: etree._Element, package: etree._Element
    ) -> etree._Element:
        """`_call` with the caller's package lent into the request: it is
        appended for the call and taken out again afterwards, so the caller
        keeps it without a copy of a possibly large tree."""
        parent = package.getparent()
        if parent is not None:
            raise ValueError("Paket hängt schon an einem anderen Element")
        request.append(package)
        try:
            return await self._call(operation, request)
        finally:
            request.remove(package)

    # --- the operations ------------------------------------------------------------------

    async def submit(self, xaip: etree._Element) -> SubmissionResult:
        request = self._request("ArchiveSubmissionRequest")
        payload = await self._call_with("ArchiveSubmission", request, xaip)
        aoid = (payload.findtext(_q(TR_NS, "AOID")) or "").strip()
        if not aoid:
            raise MiddlewareRejectedError("ArchiveSubmission: Antwort ohne AOID")
        return SubmissionResult(aoid=aoid, result=parse_result(payload))

    async def update(self, dxaip: etree._Element) -> str:
        request = self._request("ArchiveUpdateRequest")
        payload = await self._call_with("ArchiveUpdate", request, dxaip)
        return (payload.findtext(_q(TR_NS, "VersionID")) or "").strip()

    def _aoid_request(self, tag: str, aoid: str, version_ids: list[str] | None):
        request = self._request(tag)
        etree.SubElement(request, _q(TR_NS, "AOID")).text = aoid
        for version in version_ids or []:
            etree.SubElement(request, _q(TR_NS, "VersionID")).text = version
        return request

    async def retrieve(self, aoid: str, version_ids: list[str] | None = None) -> etree._Element:
        payload = await self._call(
            "ArchiveRetrieval", self._aoid_request("ArchiveRetrievalRequest", aoid, version_ids)
        )
        found = payload.find(_q(XAIP_NS, "XAIP"))
        if found is None:
            raise MiddlewareRejectedError("ArchiveRetrieval: Antwort ohne XAIP")
        return found

    async def evidence(
        self, aoid: str, version_ids: list[str] | None = None
    ) -> list[EvidenceRecord]:
        payload = await self._call(
            "ArchiveEvidence", self._aoid_request("ArchiveEvidenceRequest", aoid, version_ids)
        )
        records = []
        for element in payload.iterfind(_q(XAIP_NS, "evidenceRecord")):
            asn1 = element.findtext(_q(XAIP_NS, "asn1EvidenceRecord"))
            xml = element.find(_q(XAIP_NS, "xmlEvidenceRecord"))
            if asn1 is not None:
                kind, data = "asn1", base64.b64decode(asn1)
            elif xml is not None:
                kind, data = "xml", etree.tostring(xml)
            else:
                continue
            records.append(
                EvidenceRecord(
                    aoid=element.get("AOID") or aoid,
                    version_id=element.get("VersionID"),
                    format=kind,
                    data=data,
                )
            )
        return records

    async def delete(self, aoid: str, *, requestor: str, reason: str) -> Result:
        request = self._request("ArchiveDeletionRequest")
        optional = etree.SubElement(request, _q(DSS_NS, "OptionalInputs"))
        reason_element = etree.SubElement(optional, _q(TR_NS, "ReasonOfDeletion"))
        etree.SubElement(reason_element, _q(TR_NS, "RequestorName")).text = requestor
        etree.SubElement(reason_element, _q(TR_NS, "RequestInfo")).text = reason
        etree.SubElement(request, _q(TR_NS, "AOID")).text = aoid
        return parse_result(await self._call("ArchiveDeletion", request))

    async def verify(self, evidence_record: EvidenceRecord, xaip: etree._Element) -> VerifyResult:
        request = self._request("VerifyRequest", DSS_NS)
        documents = etree.SubElement(request, _q(DSS_NS, "InputDocuments"))
        document = etree.SubElement(documents, _q(DSS_NS, "Document"))
        etree.SubElement(document, _q(DSS_NS, "InlineXML")).append(_copy(xaip))
        signature = etree.SubElement(request, _q(DSS_NS, "SignatureObject"))
        other = etree.SubElement(signature, _q(DSS_NS, "Other"))
        other.append(evidence_element(evidence_record))
        payload = await self._call("Verify", request, any_result=True)
        outputs = payload.find(_q(DSS_NS, "OptionalOutputs"))
        return VerifyResult(
            result=parse_result(payload),
            report=etree.tostring(outputs) if outputs is not None else None,
        )

    async def info(self) -> list[Profile]:
        payload = await self._call("RetrieveInfo", self._request("RetrieveInfoRequest"))
        profiles = []
        for element in payload.iterfind(_q(PRES_NS, "Profile")):
            profiles.append(
                Profile(
                    identifier=(element.findtext(_q(MD_NS, "ProfileIdentifier")) or "").strip(),
                    operations=[
                        (name.text or "").strip()
                        for name in element.iterfind(
                            f"{_q(MD_NS, 'Operation')}/{_q(MD_NS, 'Name')}"
                        )
                    ],
                    preservation_goals=[
                        (goal.text or "").strip()
                        for goal in element.iterfind(_q(PRES_NS, "PreservationGoal"))
                    ],
                    evidence_formats=[
                        (fmt.text or "").strip()
                        for fmt in element.iterfind(
                            f"{_q(PRES_NS, 'EvidenceFormat')}/{_q(MD_NS, 'FormatID')}"
                        )
                    ],
                )
            )
        return profiles


def _copy(element: etree._Element) -> etree._Element:
    """A detached copy - `append` moves an element, and the caller keeps
    using its package."""
    return etree.fromstring(etree.tostring(element), parser=schema.PARSER)


def evidence_element(record: EvidenceRecord) -> etree._Element:
    """An `xaip:evidenceRecord` for a stored record (for Verify and, in
    P104-S2, for the credentials section)."""
    element = etree.Element(_q(XAIP_NS, "evidenceRecord"), nsmap={"xaip": XAIP_NS})
    if record.aoid:
        element.set("AOID", record.aoid)
    if record.version_id:
        element.set("VersionID", record.version_id)
    if record.format == "asn1":
        etree.SubElement(element, _q(XAIP_NS, "asn1EvidenceRecord")).text = base64.b64encode(
            record.data
        ).decode("ascii")
    else:
        xml = schema.parse(record.data)
        xml.tag = _q(XAIP_NS, "xmlEvidenceRecord")
        element.append(xml)
    return element
