"""RFC 3161 timestamps over a hash (P101-S3a, ADR 0274).

The audit trail's archived segments are evidenced by a timestamp over their
manifest's SHA-256, issued by the same internal TSA that timestamps PAdES
signatures (ADR 0155). Only the digest is sent here, never the content.

`issue` returns the DER-encoded TimeStampToken (a CMS ContentInfo);
`verify` checks that the token is signed by this installation's TSA (chain up
to the internal root CA) and that its message imprint is exactly the digest.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from asn1crypto import cms, tsp
from pyhanko.sign.timestamps.dummy_client import DummyTimeStamper
from pyhanko.sign.validation.generic_cms import validate_tst_signed_data
from pyhanko_certvalidator import ValidationContext
from pyhanko_certvalidator.registry import SimpleCertificateStore

from signature_service.connectors.internal import _asn1_certificate, _asn1_private_key

ALGORITHM = "sha256"


@dataclass
class TimestampCheck:
    valid: bool
    gen_time: datetime | None = None
    errors: list[str] = field(default_factory=list)


class HashTimestamper:
    def __init__(
        self, ca_certificate_pem: bytes, tsa_certificate_pem: bytes, tsa_private_key_pem: bytes
    ) -> None:
        self._ca = _asn1_certificate(ca_certificate_pem)
        self._stamper = DummyTimeStamper(
            tsa_cert=_asn1_certificate(tsa_certificate_pem),
            tsa_key=_asn1_private_key(tsa_private_key_pem),
            certs_to_embed=SimpleCertificateStore.from_certs([self._ca]),
        )

    async def issue(self, digest: bytes) -> tuple[bytes, datetime]:
        if len(digest) != 32:
            raise ValueError("Erwartet wird ein SHA-256-Hash (32 Bytes)")
        token = await self._stamper.async_timestamp(digest, ALGORITHM)
        return token.dump(), _gen_time(token)

    async def verify(self, token_der: bytes, digest: bytes) -> TimestampCheck:
        try:
            token = cms.ContentInfo.load(token_der)
            signed_data = token["content"]
            imprint = _tst_info(token)["message_imprint"]
            gen_time = _gen_time(token)
        except Exception as exc:  # noqa: BLE001 - any parse error means "not a token"
            return TimestampCheck(valid=False, errors=[f"Kein gültiger Zeitstempel: {exc}"])
        errors: list[str] = []
        if imprint["hash_algorithm"]["algorithm"].native != ALGORITHM:
            errors.append("Zeitstempel über ein anderes Hash-Verfahren")
        if imprint["hashed_message"].native != digest:
            errors.append("Zeitstempel gehört zu einem anderen Inhalt")
        context = ValidationContext(trust_roots=[self._ca], allow_fetching=False)
        try:
            # The imprint is checked above; here the signature and the chain.
            status = await validate_tst_signed_data(
                signed_data, context, lambda _algo: imprint["hashed_message"].native
            )
        except Exception:  # noqa: BLE001 - pyHanko raises when no path to our CA exists
            status = {"intact": True, "valid": False, "trust_problem_indic": "untrusted"}
        if not status.get("intact"):
            errors.append("Signatur des Zeitstempels verletzt")
        elif not status.get("valid") or status.get("trust_problem_indic") is not None:
            errors.append("Zeitstempel nicht von der internen TSA dieser Installation")
        return TimestampCheck(valid=not errors, gen_time=gen_time, errors=errors)


def _tst_info(token: cms.ContentInfo) -> tsp.TSTInfo:
    return token["content"]["encap_content_info"]["content"].parsed


def _gen_time(token: cms.ContentInfo) -> datetime:
    return _tst_info(token)["gen_time"].native
