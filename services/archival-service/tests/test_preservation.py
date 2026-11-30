"""Evidence-preserving storage through a TR-ESOR middleware (P104-S1, ADR 0279).

The middleware is `mock_s4`, which validates every request against the
official BSI 1.3 schemas and answers with schema-valid responses - so
these tests check that what OG Doc sends is what S.4 expects."""

import base64
import datetime as dt
import hashlib
import os
from unittest.mock import AsyncMock

import httpx
import pytest
from archival_service.keystore import EnvKeyStore
from archival_service.main import app
from archival_service.models import PreservationConfig
from archival_service.preservation import mock_s4, s4, schema, xaip
from archival_service.preservation.backend import MiddlewareRejectedError, TransportError
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy import select

PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
ADMIN = {"X-DMS-Principal": "archival-test-preservation-admin"}
NOBODY = {"X-DMS-Principal": "archival-test-preservation-nobody"}
KEY = base64.b64encode(b"k" * 32).decode()
NOW = dt.datetime(2026, 11, 30, 10, 0, tzinfo=dt.UTC)
NS = {"xaip": schema.XAIP_NS, "xd": "urn:xoev-de:xdomea:schema:4.0.0"}


@pytest.fixture(scope="session", autouse=True)
def _grant_preservation_admin():
    with httpx.Client(base_url=PERMISSION_SERVICE_URL, timeout=10.0) as pc:
        role_id = next(
            r["id"] for r in pc.get("/roles").json() if r["name"] == "domain-admin-preservation"
        )
        existing = pc.get("/role-assignments", params={"principal_id": ADMIN["X-DMS-Principal"]})
        if not any(a["role_id"] == role_id for a in existing.json()):
            pc.post(
                "/role-assignments",
                json={
                    "principal_type": "user",
                    "principal_id": ADMIN["X-DMS-Principal"],
                    "role_id": role_id,
                    "resource_id": "root",
                },
            ).raise_for_status()


def _version(**overrides) -> xaip.DocumentVersion:
    values = {
        "document_id": "0b7c6a8e-doc",
        "version_number": 2,
        "title": "Eingangsrechnung März",
        "filename": "rechnung.pdf",
        "content_type": "application/pdf",
        "content": b"%PDF-1.7 original",
        "created_by": "sachbearbeitung",
        "created_at": NOW,
        "version_created_at": NOW,
        "retention_until": dt.date(2036, 12, 31),
        "type_name": "Eingangsrechnung",
        "kennzeichen": "RE-2026-0042",
        "attributes": {"betrag": "119.00", "kostenstellen": ["4711", "0815"], "leer": None},
        "pdfa": b"%PDF-1.7 pdfa",
    }
    values.update(overrides)
    return xaip.DocumentVersion(**values)


def _submitter() -> xaip.Submitter:
    return xaip.Submitter(client_id="og-doc-test", author="sachbearbeitung", time=NOW)


def _backend(mock_app=None, **kwargs) -> tuple[s4.TrEsorS4Backend, object]:
    mock_app = mock_app or mock_s4.create_app()
    backend = s4.TrEsorS4Backend(
        "http://middleware.test/s4", transport=httpx.ASGITransport(app=mock_app), **kwargs
    )
    return backend, mock_app


# --- the package ------------------------------------------------------------------------


def test_the_package_is_valid_against_the_official_schemas():
    package = xaip.build_xaip(_version(), _submitter())
    schema.validate(package)  # raises when invalid

    assert package.get("XAIPVersion") == "1.3.0"
    manifest = package.find("xaip:packageHeader/xaip:versionManifest", NS)
    assert manifest.get("VersionID") == "V2"
    assert manifest.findtext("xaip:preservationInfo/xaip:retentionPeriod", namespaces=NS) == (
        "2036-12-31"
    )
    pointers = [p.text for p in manifest.iterfind("xaip:packageInfoUnit/*", NS)]
    assert {"V2-file", "V2-pdfa", "V2-md-xdomea", "V2-md-dc", "V2-md-ogdoc"} <= set(pointers)


def test_the_pdfa_rendition_points_at_the_file_and_names_the_conversion():
    package = xaip.build_xaip(_version(), _submitter())
    pdfa = package.find(".//xaip:dataObject[@dataObjectID='V2-pdfa']", NS)
    assert pdfa.get("relatedObjects") == "V2-file"
    assert pdfa.findtext(".//xaip:transformAlgorithm", namespaces=NS) == xaip.PDFA_TRANSFORM_URI
    checksums = xaip.data_object_checksums(package)
    assert checksums["V2-file"] == hashlib.sha256(b"%PDF-1.7 original").hexdigest()


def test_without_a_rendition_the_package_has_only_the_file():
    package = xaip.build_xaip(_version(pdfa=None), _submitter())
    schema.validate(package)
    assert list(xaip.data_object_checksums(package)) == ["V2-file"]


def test_the_metadata_carries_xdomea_with_title_and_type_dublin_core_and_attributes():
    package = xaip.build_xaip(_version(), _submitter())
    kinds = [m.get("type") for m in package.iterfind(".//xaip:metaDataObject", NS)]
    assert kinds == ["XDOMEA", "DC", "OGDOC"]

    dokument = package.find(".//xd:Dokument", NS)
    assert dokument.findtext("xd:AllgemeineMetadaten/xd:Betreff", namespaces=NS) == (
        "Eingangsrechnung März"
    )
    assert dokument.findtext("xd:AllgemeineMetadaten/xd:Kennzeichen", namespaces=NS) == (
        "RE-2026-0042"
    )
    assert dokument.findtext("xd:Typ", namespaces=NS) == "Eingangsrechnung"

    attributes = package.findall(f".//{{{xaip.OGDOC_NS}}}attribute")
    assert [(a.get("name"), a.text) for a in attributes] == [
        ("betrag", "119.00"),
        ("kostenstellen", "4711"),
        ("kostenstellen", "0815"),
    ]
    assert package.findtext(f".//{{{xaip.DC_NS}}}title") == "Eingangsrechnung März"


def test_an_invalid_package_is_named_by_the_validator():
    package = xaip.build_xaip(_version(), _submitter())
    retention = package.find(".//xaip:retentionPeriod", NS)
    retention.getparent().remove(retention)
    with pytest.raises(schema.SchemaInvalidError, match="retentionPeriod"):
        schema.validate(package)


# --- S.4 against the mock middleware -----------------------------------------------------


async def test_info_lists_the_profile_and_its_operations():
    backend, _ = _backend()
    profiles = await backend.info()
    assert profiles[0].identifier == mock_s4.PROFILE_ID
    assert "ArchiveSubmission" in profiles[0].operations
    assert profiles[0].evidence_formats == ["urn:ietf:rfc:4998"]


async def test_submission_evidence_retrieval_verify_and_deletion_round_trip():
    backend, mock_app = _backend()
    package = xaip.build_xaip(_version(), _submitter())

    submitted = await backend.submit(package)
    assert submitted.aoid and submitted.result.ok
    # The caller keeps its package; it was only lent into the request.
    assert package.getparent() is None

    records = await backend.evidence(submitted.aoid)
    assert [(r.version_id, r.format) for r in records] == [("V2", "asn1")]

    retrieved = await backend.retrieve(submitted.aoid)
    assert xaip.data_object_checksums(retrieved) == xaip.data_object_checksums(package)

    verified = await backend.verify(records[0], retrieved)
    assert verified.result.ok

    deleted = await backend.delete(
        submitted.aoid, requestor="records-manager", reason="Aufbewahrungsfrist abgelaufen"
    )
    assert deleted.ok
    assert mock_app.state.mock.deletions[0]["reason"] == "Aufbewahrungsfrist abgelaufen"
    assert mock_app.state.mock.requests == [
        "ArchiveSubmission",
        "ArchiveEvidence",
        "ArchiveRetrieval",
        "Verify",
        "ArchiveDeletion",
    ]


async def test_a_negative_verification_is_an_answer_not_an_error():
    backend, _ = _backend()
    submitted = await backend.submit(xaip.build_xaip(_version(), _submitter()))
    forged = (await backend.evidence(submitted.aoid))[0]
    forged.data = b"something else"
    result = await backend.verify(forged, await backend.retrieve(submitted.aoid))
    assert not result.result.ok


async def test_an_unknown_aoid_is_rejected_with_the_middlewares_reason():
    backend, _ = _backend()
    with pytest.raises(MiddlewareRejectedError) as raised:
        await backend.evidence("does-not-exist")
    assert raised.value.result_minor == mock_s4.MINOR_UNKNOWN_AOID
    assert not raised.value.retryable


async def test_a_rejected_submission_is_not_retryable():
    backend, mock_app = _backend()
    mock_app.state.mock.reject_next = (mock_s4.RESULT_ERROR, None, "Speicher voll")
    with pytest.raises(MiddlewareRejectedError, match="Speicher voll"):
        await backend.submit(xaip.build_xaip(_version(), _submitter()))


async def test_an_invalid_request_is_never_sent():
    backend, mock_app = _backend()
    package = xaip.build_xaip(_version(), _submitter())
    package.attrib.pop("XAIPVersion")
    with pytest.raises(s4.RequestInvalidError, match="XAIPVersion"):
        await backend.submit(package)
    assert mock_app.state.mock.requests == []


async def test_the_mock_refuses_what_the_schemas_refuse_and_a_wrong_soap_action():
    mock_app = mock_s4.create_app()
    envelope = (
        b'<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>'
        b'<tr:ArchiveDeletionRequest xmlns:tr="http://www.bsi.bund.de/tr-esor/api/1.3"/>'
        b"</soap:Body></soap:Envelope>"
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mock_app), base_url="http://m"
    ) as client:
        wrong_action = await client.post(
            "/", content=envelope, headers={"SOAPAction": "http://www.bsi.bund.de/tr-esor/Verify"}
        )
        invalid = await client.post(
            "/",
            content=envelope,
            headers={"SOAPAction": '"http://www.bsi.bund.de/tr-esor/ArchiveDeletion"'},
        )
    assert wrong_action.status_code == 500 and b"SOAPAction" in wrong_action.content
    assert invalid.status_code == 500 and b"Schemafehler" in invalid.content


async def test_an_unreachable_middleware_is_a_retryable_transport_error():
    def refuse(request):
        raise httpx.ConnectError("connection refused", request=request)

    backend = s4.TrEsorS4Backend("http://middleware.test/s4", transport=httpx.MockTransport(refuse))
    with pytest.raises(TransportError) as raised:
        await backend.info()
    assert raised.value.retryable


async def test_a_gateway_error_page_is_retryable_a_client_error_is_not():
    for status, retryable in ((503, True), (401, False)):
        backend = s4.TrEsorS4Backend(
            "http://middleware.test/s4",
            transport=httpx.MockTransport(lambda r, s=status: httpx.Response(s, text="<html>")),
        )
        with pytest.raises(TransportError) as raised:
            await backend.info()
        assert raised.value.retryable is retryable


# --- TLS ------------------------------------------------------------------------------------


def _certificate() -> tuple[str, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "og-doc-test")])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(NOW)
        .not_valid_after(NOW + dt.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    cert_pem = certificate.public_bytes(serialization.Encoding.PEM).decode()
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    return cert_pem, key_pem


def test_a_client_certificate_and_ca_make_a_tls_context():
    cert_pem, key_pem = _certificate()
    context = s4.build_ssl_context(
        ca_pem=cert_pem, client_cert_pem=cert_pem, client_key_pem=key_pem
    )
    assert context.verify_mode.name == "CERT_REQUIRED"


def test_a_key_that_does_not_belong_to_the_certificate_is_refused():
    cert_pem, _ = _certificate()
    _, other_key = _certificate()
    with pytest.raises(s4.TlsConfigError):
        s4.build_ssl_context(client_cert_pem=cert_pem, client_key_pem=other_key)
    with pytest.raises(s4.TlsConfigError, match="gehören zusammen"):
        s4.build_ssl_context(client_cert_pem=cert_pem)


# --- the API ----------------------------------------------------------------------------------


DOCUMENT = {
    "id": "0b7c6a8e-doc",
    "title": "Eingangsrechnung März",
    "object_type_id": 7,
    "attributes": {"betrag": "119.00"},
    "current_version_number": 2,
    "created_by": "sachbearbeitung",
    "created_at": NOW.isoformat(),
    "retention_until": "2036-12-31T00:00:00+00:00",
    "deleted_at": None,
}


@pytest.fixture
def client():
    mock_app = mock_s4.create_app()
    with TestClient(app) as c:
        documents = AsyncMock()
        documents.get_document_as.return_value = dict(DOCUMENT)
        documents.get_document.return_value = dict(DOCUMENT)
        documents.list_derived.return_value = []
        documents.get_version.return_value = {
            "version_number": 2,
            "filename": "rechnung.pdf",
            "content_type": "application/pdf",
            "size_bytes": 17,
            "created_at": NOW.isoformat(),
        }
        documents.download_version_content.return_value = b"%PDF-1.7 original"
        renderings = AsyncMock()
        renderings.get_pdf_archive_rendition.return_value = {"id": "r1", "status": "ready"}
        renderings.download_rendition_content.return_value = b"%PDF-1.7 pdfa"
        object_types = AsyncMock()
        object_types.get_object_type.return_value = {"name": "Eingangsrechnung"}
        app.state.document_client = documents
        app.state.rendering_client = renderings
        app.state.object_type_client = object_types
        app.state.keystore = EnvKeyStore(KEY)
        app.state.preservation_transport = httpx.ASGITransport(app=mock_app)
        c.mock = mock_app.state.mock
        yield c
        del app.state.preservation_transport


def _enable(client, **extra):
    response = client.put(
        "/preservation/config",
        json={"enabled": True, "endpoint_url": "http://middleware.test/s4", **extra},
        headers=ADMIN,
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_the_settings_need_the_admin_permission(client):
    assert client.get("/preservation/config", headers=NOBODY).status_code == 403
    assert client.put("/preservation/config", json={}, headers=NOBODY).status_code == 403
    assert client.post("/preservation/config/test", headers=NOBODY).status_code == 403
    assert client.get("/preservation/config").status_code == 401
    defaults = client.get("/preservation/config", headers=ADMIN).json()
    assert defaults["enabled"] is False and defaults["max_inline_bytes"] == 100 * 1024 * 1024


async def test_the_client_key_is_write_only_and_stored_encrypted(client, session):
    cert_pem, key_pem = _certificate()
    saved = _enable(client, client_cert_pem=cert_pem, client_key_pem=key_pem)
    assert saved["has_client_key"] is True
    assert "client_key_pem" not in saved and "client_key_encrypted" not in saved

    row = (await session.execute(select(PreservationConfig))).scalar_one()
    assert key_pem.encode() not in row.client_key_encrypted

    cleared = client.put(
        "/preservation/config", json={"clear_client_key": True}, headers=ADMIN
    ).json()
    assert cleared["has_client_key"] is False


def test_settings_that_cannot_work_are_refused(client):
    for body, message in (
        ({"enabled": True}, "Adresse"),
        ({"endpoint_url": "ftp://middleware"}, "https://"),
        ({"client_key_pem": "-----BEGIN PRIVATE KEY-----"}, "Client-Zertifikat"),
    ):
        response = client.put("/preservation/config", json=body, headers=ADMIN)
        assert response.status_code == 422 and message in response.json()["detail"]


def test_the_connection_test_reports_the_profiles_and_a_missing_profile(client):
    _enable(client)
    tested = client.post("/preservation/config/test", headers=ADMIN).json()
    assert tested["ok"] is True
    assert tested["profiles"][0]["identifier"] == mock_s4.PROFILE_ID

    _enable(client, profile="urn:example:other-profile")
    tested = client.post("/preservation/config/test", headers=ADMIN).json()
    assert tested["ok"] is False and "urn:example:other-profile" in tested["message"]
    shown = client.get("/preservation/config", headers=ADMIN).json()
    assert shown["last_test_ok"] is False and shown["last_test_at"]


def test_submitting_a_document_records_the_aoid_and_the_hashes(client):
    assert (
        client.post("/preservation/documents/0b7c6a8e-doc/submit", headers=ADMIN).status_code == 409
    ), "off by default"
    _enable(client)

    record = client.post("/preservation/documents/0b7c6a8e-doc/submit", headers=ADMIN).json()
    assert record["state"] == "submitted"
    assert record["aoid"] in client.mock.objects
    assert record["middleware_version_id"] == "V2" and record["with_pdfa"] is True
    assert record["file_sha256"] == hashlib.sha256(b"%PDF-1.7 original").hexdigest()

    stored = etree.fromstring(client.mock.objects[record["aoid"]].versions["V2"])
    assert stored.findtext(".//xaip:submissionAuthor", namespaces=NS) == ADMIN["X-DMS-Principal"]
    # The reader's own view decided what was readable.
    app.state.document_client.get_document_as.assert_awaited_with(
        "0b7c6a8e-doc", ADMIN["X-DMS-Principal"]
    )

    again = client.post("/preservation/documents/0b7c6a8e-doc/submit", headers=ADMIN)
    assert again.status_code == 409 and "bereits übergeben" in again.json()["detail"]

    listed = client.get(
        "/preservation/records", params={"document_id": "0b7c6a8e-doc"}, headers=ADMIN
    ).json()
    assert [r["id"] for r in listed] == [record["id"]]


def test_a_refused_submission_is_recorded_and_can_be_repeated(client):
    _enable(client)
    client.mock.reject_next = (mock_s4.RESULT_ERROR, None, "Speicher voll")
    failed = client.post("/preservation/documents/0b7c6a8e-doc/submit", headers=ADMIN).json()
    assert failed["state"] == "failed" and failed["retryable"] is False
    assert "Speicher voll" in failed["error_message"]

    repeated = client.post("/preservation/documents/0b7c6a8e-doc/submit", headers=ADMIN).json()
    assert repeated["id"] == failed["id"]
    assert repeated["state"] == "submitted" and repeated["attempts"] == 1


def test_a_version_above_the_inline_limit_is_not_sent(client):
    _enable(client, max_inline_bytes=1024)
    app.state.document_client.get_version.return_value = {
        "version_number": 2,
        "filename": "gross.tif",
        "content_type": "image/tiff",
        "size_bytes": 5000,
    }
    record = client.post("/preservation/documents/0b7c6a8e-doc/submit", headers=ADMIN).json()
    assert record["state"] == "failed" and "Grenze" in record["error_message"]
    assert client.mock.requests == []


def test_submitting_needs_the_permission_and_a_readable_document(client):
    _enable(client)
    assert (
        client.post("/preservation/documents/0b7c6a8e-doc/submit", headers=NOBODY).status_code
        == 403
    )
    app.state.document_client.get_document_as.side_effect = httpx.HTTPStatusError(
        "nope", request=httpx.Request("GET", "http://d"), response=httpx.Response(404)
    )
    assert (
        client.post("/preservation/documents/0b7c6a8e-doc/submit", headers=ADMIN).status_code == 404
    )


def test_records_of_a_document_are_visible_to_its_readers_all_records_to_admins(client):
    assert client.get("/preservation/records", headers=NOBODY).status_code == 403
    assert (
        client.get(
            "/preservation/records", params={"document_id": "0b7c6a8e-doc"}, headers=NOBODY
        ).status_code
        == 200
    )
    app.state.document_client.get_document_as.side_effect = httpx.HTTPStatusError(
        "nope", request=httpx.Request("GET", "http://d"), response=httpx.Response(403)
    )
    assert (
        client.get(
            "/preservation/records", params={"document_id": "0b7c6a8e-doc"}, headers=NOBODY
        ).status_code
        == 403
    )
