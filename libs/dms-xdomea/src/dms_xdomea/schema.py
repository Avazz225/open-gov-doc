"""xdomea schemas and validation (P105-S4, ADR 0283 Decision 6).

The official schemas of xdomea 3.0.0, 3.1.0 and 4.0.0 are vendored under
`schemas/<version>/`, unmodified. A message names its version through its
namespace (`urn:xoev-de:xdomea:schema:<version>`); validation picks the
schema of that version and of the message's family (`Abgabe.*`,
`Aussonderung.*` or, for 4.0.0, `FVDaten.*`). The external `xs:import`s
resolve to vendored files, so nothing is fetched at runtime.

Untrusted XML is parsed without entity resolution and without network
access (XXE, CWE-611), with lxml's default limits against entity expansion."""

from __future__ import annotations

from functools import cache
from pathlib import Path

from lxml import etree

SCHEMA_ROOT = Path(__file__).parent / "schemas"
NAMESPACE_PREFIX = "urn:xoev-de:xdomea:schema:"
VERSIONS = ("3.0.0", "3.1.0", "4.0.0")
LATEST = "4.0.0"

_FAMILIES = {
    "abgabe": "xdomea-Nachrichten-AbgabeDurchfuehren.xsd",
    "aussonderung": "xdomea-Nachrichten-AussonderungDurchfuehren.xsd",
    # P105-S36 (ADR 0287 Decision 7): Fachverfahrensdaten austauschen
    # (`FVDaten.*`, 0601-0632), vendored for 4.0.0 only.
    "fvdaten": "xdomea-Nachrichten-FachverfahrensdatenAustauschen.xsd",
    # P109-S6b (ADR 0293 Decision 6): Aktenplan austauschen (0301, 0302).
    "aktenplan": "xdomea-Nachrichten-AktenplanAustauschen.xsd",
}
# Families that exist only from a given version on.
_FAMILY_VERSIONS = {"fvdaten": ("4.0.0",), "aktenplan": ("3.1.0", "4.0.0")}
# External imports of the schema files → the vendored copy in the version's
# own directory.
_EXTERNAL = {
    "http://xoev.de/schemata/code/1_0/xoev-code.xsd": "xoev-code.xsd",
    (
        "http://xoev.de/schemata/basisnachricht/unqualified/g2g/1_1/"
        "xoev-basisnachricht-unqualified-g2g_1.1.xsd"
    ): "xoev-basisnachricht-unqualified-g2g_1.1.xsd",
    "https://xoev.de/schemata/din/91379/2022-08/din-norm-91379-datatypes.xsd": (
        "din-norm-91379-datatypes.xsd"
    ),
}

UNTRUSTED_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)


class ValidationError(Exception):
    """The message isn't valid against its version's schema."""


class UnsupportedMessageError(Exception):
    """Not an xdomea message, or a version or message family not supported."""


def namespace(version: str) -> str:
    return f"{NAMESPACE_PREFIX}{version}"


class _Resolver(etree.Resolver):
    def __init__(self, directory: Path) -> None:
        super().__init__()
        self._directory = directory

    def resolve(self, url, id, context):  # noqa: A002 - lxml resolver signature
        filename = _EXTERNAL.get(url)
        if filename is None:
            return None
        return self.resolve_filename(str(self._directory / filename), context)


@cache
def compiled_schema(version: str, family: str) -> etree.XMLSchema:
    """The compiled schema of one version and message family (cached: 4.0.0
    takes about a second to compile)."""
    if version not in VERSIONS:
        raise UnsupportedMessageError(f"xdomea {version} wird nicht unterstützt")
    if family not in _FAMILIES:
        raise UnsupportedMessageError(f"Nachrichtenfamilie {family!r} wird nicht unterstützt")
    if version not in _FAMILY_VERSIONS.get(family, VERSIONS):
        raise UnsupportedMessageError(f"{family}-Nachrichten in xdomea {version} nicht unterstützt")
    directory = SCHEMA_ROOT / version
    parser = etree.XMLParser()
    parser.resolvers.add(_Resolver(directory))
    return etree.XMLSchema(etree.parse(str(directory / _FAMILIES[family]), parser))


def parse_untrusted(xml_bytes: bytes) -> etree._Element:
    try:
        return etree.fromstring(xml_bytes, parser=UNTRUSTED_PARSER)
    except etree.XMLSyntaxError as exc:
        raise UnsupportedMessageError(f"Kein gültiges XML: {exc}") from exc


def version_of(root: etree._Element) -> str:
    """The xdomea version a message's root element names."""
    ns = etree.QName(root).namespace or ""
    if not ns.startswith(NAMESPACE_PREFIX):
        raise UnsupportedMessageError("Keine xdomea-Nachricht")
    version = ns[len(NAMESPACE_PREFIX) :]
    if version not in VERSIONS:
        raise UnsupportedMessageError(f"xdomea {version} wird nicht unterstützt")
    return version


def family_of(root: etree._Element) -> str:
    """`abgabe`, `aussonderung` or `fvdaten`, from the message name
    (`Abgabe.Abgabe.0401`, `FVDaten.SGOErstellen.0604`)."""
    name = etree.QName(root).localname
    prefix = name.split(".", 1)[0].casefold()
    if prefix not in _FAMILIES:
        raise UnsupportedMessageError(f"Nachricht {name!r} wird nicht unterstützt")
    return prefix


def is_message(xml_bytes: bytes, families: tuple[str, ...] = ("abgabe", "aussonderung")) -> bool:
    """Whether the bytes are an xdomea message of a supported version and of
    one of `families` (without validating it). FVDaten (P105-S36) only when
    asked for, so package handling of the Abgabe and Aussonderung stays as
    it was."""
    try:
        root = parse_untrusted(xml_bytes)
        version_of(root)
        return family_of(root) in families
    except UnsupportedMessageError:
        return False


def validate(message: bytes | etree._Element, *, version: str | None = None) -> str:
    """Validates a message against the schema of its own version (or the one
    given, which the message must then use) and returns that version."""
    root = parse_untrusted(message) if isinstance(message, bytes) else message
    found = version_of(root)
    if version is not None and found != version:
        raise ValidationError(f"Erwartet xdomea {version}, die Nachricht ist {found}")
    try:
        compiled_schema(found, family_of(root)).assertValid(root)
    except etree.DocumentInvalid as exc:
        raise ValidationError(str(exc)) from exc
    return found
