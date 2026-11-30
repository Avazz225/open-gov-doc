"""The official BSI TR-ESOR 1.3 schemas, loaded once and offline (P104-S1, ADR 0279).

`tr-esor-interfaces-v1.3.xsd` imports the XAIP schema, OASIS DSS, the ETSI
TS 119 512 preservation API and their dependencies - all vendored in
`tresor_schema/`. Every S.4 request OG Doc sends and every response the
mock middleware returns is checked against this one compiled schema; a
`dss:VerifyRequest` validates too, because imported global elements are
valid roots.

The files import each other by relative path, except three absolute
`http://` locations inside the dependencies (W3C `xml.xsd`, XML-DSig and
XAdES); the resolver maps those to the vendored copies, and the parser
never touches the network."""

from __future__ import annotations

from functools import lru_cache

from lxml import etree

from archival_service.tresor_schema import SCHEMA_DIR

TR_NS = "http://www.bsi.bund.de/tr-esor/api/1.3"
XAIP_NS = "http://www.bsi.bund.de/tr-esor/xaip"
DSS_NS = "urn:oasis:names:tc:dss:1.0:core:schema"
SAML_NS = "urn:oasis:names:tc:SAML:2.0:assertion"
PRES_NS = "http://uri.etsi.org/19512/v1.1.2#"
MD_NS = "http://docs.oasis-open.org/dss-x/ns/metadata"
DS_NS = "http://www.w3.org/2000/09/xmldsig#"

_ENTRY_SCHEMA = "tr-esor-interfaces-v1.3.xsd"


class SchemaInvalidError(Exception):
    """A package or message doesn't match the TR-ESOR 1.3 schemas. The
    message names the line and the element the validator rejected."""


class _VendoredResolver(etree.Resolver):
    """Maps the few absolute schema locations to the vendored files by
    their file name; anything else absolute is refused rather than
    fetched."""

    def resolve(self, url, id, context):  # noqa: A002 - lxml resolver signature
        if not url.startswith(("http://", "https://")):
            return None
        name = url.rsplit("/", 1)[-1]
        for candidate in (SCHEMA_DIR / "deps" / name, SCHEMA_DIR / name):
            if candidate.is_file():
                return self.resolve_filename(str(candidate), context)
        raise SchemaInvalidError(f"Schema-Import {url} ist nicht mitgeliefert")


@lru_cache(maxsize=1)
def _schema() -> etree.XMLSchema:
    parser = etree.XMLParser(no_network=True, resolve_entities=False)
    parser.resolvers.add(_VendoredResolver())
    document = etree.parse(str(SCHEMA_DIR / _ENTRY_SCHEMA), parser)
    return etree.XMLSchema(document)


def validate(element: etree._Element) -> None:
    """Raises `SchemaInvalidError` when `element` (an `xaip:XAIP`, a
    `tr:…Request`/`…Response` or a `dss:Verify…`) is not valid."""
    schema = _schema()
    # lxml validates the subtree rooted at `element`, also inside a SOAP
    # envelope; the message carries the element the validator rejected.
    if schema.validate(element):
        return
    errors = [e.message for e in schema.error_log]
    raise SchemaInvalidError("; ".join(errors[:5]) or "ungültig")


# Parser for XML from outside (middleware responses, requests at the mock).
# Entities are never resolved and the network is never used. `huge_tree`
# is on because an XAIP carries its files base64-encoded in one text node,
# which libxml2 otherwise caps at 10 MB; the source is a mutually
# authenticated middleware.
PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)


def parse(data: bytes) -> etree._Element:
    return etree.fromstring(data, parser=PARSER)
