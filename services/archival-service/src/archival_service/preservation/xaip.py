"""The XAIP of one OG Doc document version (P104-S1, ADR 0279; BSI TR-03125
annex F, `tr-esor-xaip-v1.3.xsd`).

One document is one archive object, one OG Doc version is one XAIP version
(`VersionID` `V<number>`). A package holds:
- `dataObjectsSection`: the version's file and, where it exists, its PDF/A
  rendition; the rendition points at the file (`relatedObjects`) and names
  the conversion (`transformInfo`). Each carries its SHA-256.
- `metaDataSection`, three records, each pointing at the file:
  - `XDOMEA`: an `Abgabe.Abgabe.0401` message for the document (`xdomea.py`,
    validated against the XDOMEA 4.0.0 schema first), with title, reference
    number and type;
  - `DC`: a Dublin Core record (`oai_dc:dc`) - title, creator, dates,
    identifier, format, type - readable without knowing OG Doc;
  - `OGDOC`: OG Doc's own record with the type's attributes, which neither
    standard has a place for.
- `packageHeader`: the version manifest with the retention date
  (`preservationInfo/retentionPeriod`), who submitted it, and one
  `packageInfoUnit` listing every protected object.

- `credentialsSection` (P104-S2): detached signatures, signature-service's
  validation reports and OG Doc's own signature records (`Credential`).

A further version goes as a DXAIP (`build_dxaip`). The package is built as
an element tree and checked against the TR-ESOR schemas by the caller
before it leaves OG Doc."""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime

from lxml import etree

from archival_service import xdomea
from archival_service.preservation.schema import DS_NS, DSS_NS, SAML_NS, XAIP_NS

XAIP_VERSION = "1.3.0"
SHA256_URI = "http://www.w3.org/2001/04/xmlenc#sha256"
# Names the PDF/A conversion in `transformInfo`. Not a registered URI: a
# stable name the archive can look up in this documentation.
PDFA_TRANSFORM_URI = "urn:og-doc:transform:pdfa"
OGDOC_NS = "urn:og-doc:preservation:1"
DC_NS = "http://purl.org/dc/elements/1.1/"
OAI_DC_NS = "http://www.openarchives.org/OAI/2.0/oai_dc/"


class PackageError(Exception):
    """The package can't be built (e.g. its XDOMEA part is invalid)."""


@dataclass
class Credential:
    """One entry of the credentials section (P104-S2):
    - `signature`: a detached signature (`.p7s`, CMS), as
      `dss:SignatureObject/dss:Base64Signature`;
    - `report`: an ETSI TS 119 102-2 validation report from signature-service,
      base64 in `og:validationReport` (embedding the XML would make the
      package's validity depend on the report's own schema conformance);
    - `signature_info`: one of OG Doc's own signatures (signer, level,
      certificate) as `og:signature` - the signed file itself is the version.
    """

    kind: str  # "signature" | "report" | "signature_info"
    data: bytes = b""
    attributes: dict = field(default_factory=dict)


@dataclass
class DocumentVersion:
    """What the package is built from; `service.py` collects it from
    document-, rendering- and object-type-service."""

    document_id: str
    version_number: int
    title: str
    filename: str
    content_type: str | None
    content: bytes
    created_by: str
    created_at: datetime
    version_created_at: datetime
    retention_until: date
    type_name: str | None = None
    kennzeichen: str | None = None
    attributes: dict = field(default_factory=dict)
    pdfa: bytes | None = None
    credentials: list[Credential] = field(default_factory=list)


@dataclass
class Submitter:
    client_id: str  # the installation, as the middleware knows it
    author: str  # the OG Doc principal who triggered the submission
    time: datetime


def _q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


def version_id(version_number: int) -> str:
    return f"V{version_number}"


def package_id(document_id: str) -> str:
    # xs:ID must be an NCName; a UUID may start with a digit.
    return f"OGDoc-{document_id}"


def _object_ids(version_number: int) -> dict[str, str]:
    prefix = f"V{version_number}"
    return {
        "file": f"{prefix}-file",
        "pdfa": f"{prefix}-pdfa",
        "xdomea": f"{prefix}-md-xdomea",
        "dc": f"{prefix}-md-dc",
        "ogdoc": f"{prefix}-md-ogdoc",
        "unit": f"{prefix}-unit",
    }


def _checksum(parent: etree._Element, data: bytes) -> None:
    checksum = etree.SubElement(parent, _q(XAIP_NS, "checkSum"))
    etree.SubElement(checksum, _q(XAIP_NS, "checkSumAlgorithm")).text = SHA256_URI
    etree.SubElement(checksum, _q(XAIP_NS, "checkSum")).text = hashlib.sha256(data).hexdigest()


def _binary_data_object(
    section: etree._Element,
    object_id: str,
    data: bytes,
    mime_type: str,
    *,
    related: str | None = None,
    transform: str | None = None,
) -> None:
    obj = etree.SubElement(section, _q(XAIP_NS, "dataObject"), dataObjectID=object_id)
    if related:
        obj.set("relatedObjects", related)
    binary = etree.SubElement(obj, _q(XAIP_NS, "binaryData"), MimeType=mime_type)
    binary.text = base64.b64encode(data).decode("ascii")
    _checksum(obj, data)
    if transform:
        info = etree.SubElement(obj, _q(XAIP_NS, "transformInfo"))
        transform_object = etree.SubElement(
            info, _q(XAIP_NS, "transformObject"), transformObjectID=f"{object_id}-transform"
        )
        etree.SubElement(transform_object, _q(XAIP_NS, "transformAlgorithm")).text = transform


def _xdomea_record(version: DocumentVersion) -> etree._Element:
    entry = {
        "document_id": version.document_id,
        "version_number": version.version_number,
        "content_type": version.content_type,
        "original_filename": version.filename,
        "package_filename": xdomea.package_filename(
            version.document_id, version.version_number, version.content_type
        ),
        "title": version.title,
        "kennzeichen": version.kennzeichen,
        "type_name": version.type_name,
    }
    message = xdomea.build_abgabe_message_for_document(entry, leser_name="TR-ESOR-Archiv")
    try:
        xdomea.validate_abgabe_message(message)
    except xdomea.ValidationError as exc:
        raise PackageError(f"XDOMEA-Metadaten ungültig: {exc}") from exc
    return etree.fromstring(message)


def _dc_record(version: DocumentVersion) -> etree._Element:
    record = etree.Element(_q(OAI_DC_NS, "dc"), nsmap={"oai_dc": OAI_DC_NS, "dc": DC_NS})
    for tag, value in (
        ("title", version.title),
        ("creator", version.created_by),
        ("date", version.created_at.date().isoformat()),
        ("identifier", f"urn:og-doc:document:{version.document_id}"),
        ("format", version.content_type or "application/octet-stream"),
        ("type", version.type_name),
    ):
        if value:
            etree.SubElement(record, _q(DC_NS, tag)).text = value
    return record


def _ogdoc_record(version: DocumentVersion) -> etree._Element:
    record = etree.Element(
        _q(OGDOC_NS, "document"),
        nsmap={"og": OGDOC_NS},
        id=version.document_id,
        version=str(version.version_number),
    )
    etree.SubElement(record, _q(OGDOC_NS, "title")).text = version.title
    if version.type_name:
        etree.SubElement(record, _q(OGDOC_NS, "objectType")).text = version.type_name
    if version.kennzeichen:
        etree.SubElement(record, _q(OGDOC_NS, "kennzeichen")).text = version.kennzeichen
    etree.SubElement(record, _q(OGDOC_NS, "created")).text = version.created_at.isoformat()
    etree.SubElement(
        record, _q(OGDOC_NS, "versionCreated")
    ).text = version.version_created_at.isoformat()
    etree.SubElement(
        record, _q(OGDOC_NS, "retentionUntil")
    ).text = version.retention_until.isoformat()
    attributes = etree.SubElement(record, _q(OGDOC_NS, "attributes"))
    for name in sorted(version.attributes):
        value = version.attributes[name]
        if value is None:
            continue
        values = value if isinstance(value, list) else [value]
        for item in values:
            etree.SubElement(attributes, _q(OGDOC_NS, "attribute"), name=str(name)).text = str(item)
    return record


def _metadata_object(
    section: etree._Element, meta_id: str, related: str, kind: str, record: etree._Element
) -> None:
    obj = etree.SubElement(
        section, _q(XAIP_NS, "metaDataObject"), metaDataID=meta_id, relatedObjects=related
    )
    obj.set("type", kind)
    etree.SubElement(obj, _q(XAIP_NS, "xmlMetaData")).append(record)
    # Checksum of the record as serialized here (exclusive C14N), so a
    # later reader can tell it was not changed.
    _checksum(obj, etree.tostring(record, method="c14n", exclusive=True))


def _name_id(parent: etree._Element, tag: str, value: str) -> None:
    etree.SubElement(parent, _q(XAIP_NS, tag)).text = value


def _credential(section: etree._Element, credential_id: str, related: str, c: Credential):
    element = etree.SubElement(
        section, _q(XAIP_NS, "credential"), credentialID=credential_id, relatedObjects=related
    )
    if c.kind == "signature":
        signature = etree.SubElement(element, _q(DSS_NS, "SignatureObject"))
        b64 = etree.SubElement(signature, _q(DSS_NS, "Base64Signature"))
        b64.set("Type", "urn:ietf:rfc:5652")  # CMS
        b64.text = base64.b64encode(c.data).decode("ascii")
        return
    other = etree.SubElement(element, _q(XAIP_NS, "other"))
    if c.kind == "report":
        report = etree.SubElement(
            other,
            _q(OGDOC_NS, "validationReport"),
            nsmap={"og": OGDOC_NS},
            format="ETSI TS 119 102-2",
            encoding="base64",
        )
        for name, value in c.attributes.items():
            if value is not None:
                report.set(name, str(value))
        report.text = base64.b64encode(c.data).decode("ascii")
    else:
        info = etree.SubElement(other, _q(OGDOC_NS, "signature"), nsmap={"og": OGDOC_NS})
        for name, value in c.attributes.items():
            if value is not None:
                info.set(name, str(value))


def build_xaip(version: DocumentVersion, submitter: Submitter) -> etree._Element:
    """The first XAIP of a document (`ArchiveSubmissionRequest`). Raises
    `PackageError` if a part can't be built."""
    return _build(version, submitter, "XAIP")


def build_dxaip(
    version: DocumentVersion, submitter: Submitter, *, aoid: str, previous_version_id: str
) -> etree._Element:
    """A delta package for a further version of an archived document
    (`ArchiveUpdateRequest`, P104-S2): the archive object's AOID in the
    header, only this version's manifest, objects and credentials, and
    `updateSection/prevVersion` naming the version it follows."""
    root = _build(version, submitter, "DXAIP", aoid=aoid)
    update = etree.SubElement(root, _q(XAIP_NS, "updateSection"))
    etree.SubElement(update, _q(XAIP_NS, "prevVersion")).text = previous_version_id
    return root


def _build(
    version: DocumentVersion, submitter: Submitter, tag: str, *, aoid: str | None = None
) -> etree._Element:
    ids = _object_ids(version.version_number)
    root = etree.Element(
        _q(XAIP_NS, tag),
        nsmap={"xaip": XAIP_NS, "saml": SAML_NS, "ds": DS_NS, "dss": DSS_NS},
        XAIPVersion=XAIP_VERSION,
    )
    header = etree.SubElement(
        root,
        _q(XAIP_NS, "packageHeader"),
        packageID=f"{package_id(version.document_id)}-{version_id(version.version_number)}",
    )
    if aoid:
        etree.SubElement(header, _q(XAIP_NS, "AOID")).text = aoid
    etree.SubElement(header, _q(XAIP_NS, "packageInfo")).text = version.title
    manifest = etree.SubElement(
        header, _q(XAIP_NS, "versionManifest"), VersionID=version_id(version.version_number)
    )
    etree.SubElement(
        manifest, _q(XAIP_NS, "versionInfo")
    ).text = f"OG Doc Version {version.version_number}"
    preservation = etree.SubElement(manifest, _q(XAIP_NS, "preservationInfo"))
    etree.SubElement(
        preservation, _q(XAIP_NS, "retentionPeriod")
    ).text = version.retention_until.isoformat()
    submission = etree.SubElement(manifest, _q(XAIP_NS, "submissionInfo"))
    _name_id(submission, "clientID", submitter.client_id)
    _name_id(submission, "submissionAuthor", submitter.author)
    etree.SubElement(submission, _q(XAIP_NS, "submissionTime")).text = submitter.time.isoformat()

    protected = [ids["file"]] + ([ids["pdfa"]] if version.pdfa else [])
    protected += [ids["xdomea"], ids["dc"], ids["ogdoc"]]
    credential_ids = [f"{ids['unit']}-cred-{n}" for n in range(1, len(version.credentials) + 1)]
    protected += credential_ids
    unit = etree.SubElement(manifest, _q(XAIP_NS, "packageInfoUnit"), packageUnitID=ids["unit"])
    etree.SubElement(unit, _q(XAIP_NS, "unitType")).text = "document-version"
    etree.SubElement(unit, _q(XAIP_NS, "textInfo")).text = version.filename
    for object_id in protected:
        etree.SubElement(unit, _q(XAIP_NS, "protectedObjectPointer")).text = object_id

    metadata = etree.SubElement(root, _q(XAIP_NS, "metaDataSection"))
    _metadata_object(metadata, ids["xdomea"], ids["file"], "XDOMEA", _xdomea_record(version))
    _metadata_object(metadata, ids["dc"], ids["file"], "DC", _dc_record(version))
    _metadata_object(metadata, ids["ogdoc"], ids["file"], "OGDOC", _ogdoc_record(version))

    data = etree.SubElement(root, _q(XAIP_NS, "dataObjectsSection"))
    _binary_data_object(
        data, ids["file"], version.content, version.content_type or "application/octet-stream"
    )
    if version.pdfa:
        _binary_data_object(
            data,
            ids["pdfa"],
            version.pdfa,
            "application/pdf",
            related=ids["file"],
            transform=PDFA_TRANSFORM_URI,
        )
    if version.credentials:
        section = etree.SubElement(root, _q(XAIP_NS, "credentialsSection"))
        for credential_id, credential in zip(credential_ids, version.credentials, strict=True):
            _credential(section, credential_id, ids["file"], credential)
    return root


def data_object_checksums(xaip: etree._Element) -> dict[str, str]:
    """`dataObjectID -> SHA-256 hex` as written in a package - to compare a
    retrieved package with what OG Doc holds."""
    found: dict[str, str] = {}
    ns = {"xaip": XAIP_NS}
    for obj in xaip.iterfind(".//xaip:dataObjectsSection/xaip:dataObject", ns):
        value = obj.findtext("xaip:checkSum/xaip:checkSum", namespaces=ns)
        if value:
            found[obj.get("dataObjectID")] = value.lower()
    return found
