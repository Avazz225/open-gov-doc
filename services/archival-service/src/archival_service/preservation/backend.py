"""The interface between OG Doc and an evidence-preserving long-term store
(P104-S1, ADR 0279).

OG Doc is the application; a certified TR-ESOR middleware keeps the
evidence. `PreservationBackend` names the operations OG Doc needs, in the
words of BSI TR-03125 annex E (S.4). `TrEsorS4Backend` (`s4.py`) speaks S.4
1.3 over SOAP; an ETSI TS 119 512 backend could follow the same interface.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from lxml import etree


class PreservationError(Exception):
    """Base class. `retryable` says whether trying again later can help
    (network, timeout, a 5xx) or not (the middleware refused the package)."""

    retryable = False


class TransportError(PreservationError):
    """The middleware couldn't be reached, timed out or answered with
    something that isn't S.4."""

    retryable = True


class MiddlewareRejectedError(PreservationError):
    """The middleware answered with a SOAP fault or a `ResultMajor` that
    isn't a success."""

    def __init__(
        self, message: str, *, result_major: str | None = None, result_minor: str | None = None
    ):
        super().__init__(message)
        self.result_major = result_major
        self.result_minor = result_minor


@dataclass
class Result:
    """`dss:Result` of an S.4 answer."""

    major: str
    minor: str | None = None
    message: str | None = None

    @property
    def ok(self) -> bool:
        # TR-ESOR 1.3 writes `…/resultmajor#ok` (and `#warning` for an
        # accepted request with a note); OASIS DSS writes `…:Success`.
        return self.major.endswith(("#ok", "#warning", ":Success"))


@dataclass
class SubmissionResult:
    aoid: str
    result: Result


@dataclass
class EvidenceRecord:
    """One `xaip:evidenceRecord`: either the XML form (RFC 6283) or the
    ASN.1 form (RFC 4998), kept as the bytes the middleware sent."""

    aoid: str | None
    version_id: str | None
    format: str  # "xml" | "asn1"
    data: bytes


@dataclass
class Profile:
    """One profile of the middleware (`RetrieveInfoResponse`)."""

    identifier: str
    operations: list[str] = field(default_factory=list)
    preservation_goals: list[str] = field(default_factory=list)
    evidence_formats: list[str] = field(default_factory=list)


@dataclass
class VerifyResult:
    result: Result
    report: bytes | None = None  # the `dss:OptionalOutputs` as XML, if any


class PreservationBackend(ABC):
    """The operations of S.4 that OG Doc uses. Each one raises
    `TransportError` or `MiddlewareRejectedError` on failure."""

    @abstractmethod
    async def submit(self, xaip: etree._Element) -> SubmissionResult:
        """`ArchiveSubmissionRequest`: hand over an XAIP, get its AOID."""

    @abstractmethod
    async def update(self, dxaip: etree._Element) -> str:
        """`ArchiveUpdateRequest`: add a version (DXAIP); returns the new
        VersionID."""

    @abstractmethod
    async def retrieve(self, aoid: str, version_ids: list[str] | None = None) -> etree._Element:
        """`ArchiveRetrievalRequest`: the archived XAIP."""

    @abstractmethod
    async def evidence(
        self, aoid: str, version_ids: list[str] | None = None
    ) -> list[EvidenceRecord]:
        """`ArchiveEvidenceRequest`: the evidence records."""

    @abstractmethod
    async def delete(self, aoid: str, *, requestor: str, reason: str) -> Result:
        """`ArchiveDeletionRequest` with a `ReasonOfDeletion`."""

    @abstractmethod
    async def verify(self, evidence_record: EvidenceRecord, xaip: etree._Element) -> VerifyResult:
        """`dss:VerifyRequest`: check an evidence record against the package."""

    @abstractmethod
    async def info(self) -> list[Profile]:
        """`RetrieveInfoRequest`: the middleware's profiles; the connection
        test."""
