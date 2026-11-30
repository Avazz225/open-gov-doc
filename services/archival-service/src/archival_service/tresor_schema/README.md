# BSI TR-ESOR 1.3 schemas (vendored)

These are unmodified copies of the official schemas of BSI TR-03125 (TR-ESOR) version 1.3 and their
dependencies (P104-S1, [ADR 0279](../../../../../docs/adr/0279-tr-esor-preservation-scoping.md)).
`preservation/schema.py` compiles `tr-esor-interfaces-v1.3.xsd` from them, offline, and validates every
S.4 request and XAIP against it.

- **Source:** the BSI's GitHub organisation `de-bund-bsi-tr-esor`, repository
  `tr-esor-AIP-eIDAS-SigValidator`, folder `aip-validator-api/src/main/resources/wsdl/` (and `deps/`).
  Fetched on 2026-11-30 from
  `https://raw.githubusercontent.com/de-bund-bsi-tr-esor/tr-esor-AIP-eIDAS-SigValidator/HEAD/aip-validator-api/src/main/resources/wsdl/`.
- **Licence:** Apache License 2.0; see [`LICENSE`](LICENSE), copied from the same repository. The
  third-party schemas in `deps/` (W3C XML-DSig, XML Encryption, `xml.xsd`; OASIS DSS/DSS-X and SAML;
  ETSI XAdES, TS 119 612, TS 119 102-2, EN 319 162; IETF RFC 6283 ERS; ISO/IEC 24727 and the BSI eCard
  API) come from their standards bodies as the BSI repository redistributes them. Their own copyright
  notices stay in the files unchanged.

## Files

Only the files `tr-esor-interfaces-v1.3.xsd` actually loads are vendored (28 files, traced at
compile time):

| File | Content |
|---|---|
| `tr-esor-interfaces-v1.3.xsd` | S.4 requests and responses (annex TR-ESOR-E) |
| `tr-esor-xaip-v1.3.xsd` | the package format XAIP/DXAIP (annex TR-ESOR-F) |
| `tr-esor-verification-report-v1.3.xsd` | TR-ESOR verification report |
| `19512-Preservation-API_V.1.1.2.xsd` | ETSI TS 119 512 preservation API (profiles, status) |
| `deps/*.xsd` | OASIS DSS core/base/metadata, DSS-X verification report, SAML 2.0/1.1, XML-DSig, XAdES 1.3.2, XML Encryption, XMLMIME, ERS (RFC 6283 and draft 0.3), ETSI TS 119 612/119 102-2, EN 319 162 (ASiC), eCard API and ISO 24727 |

The repository's `1910202xmlSchema.xsd` and `19512-EvidenceExchange_V.1.1.2.xsd` are not loaded by the
interfaces schema and are left out; so is the WSDL. OG Doc takes the binding from
`tr-esor-S-4-v1.3.wsdl` instead: SOAP 1.1, document/literal,
`SOAPAction: "http://www.bsi.bund.de/tr-esor/<Operation>"`.

## Absolute imports

Three dependencies import by absolute URL:
- `deps/xml.xsd` imports `http://www.w3.org/2001/xml.xsd`;
- `deps/XAdES01903v141-201601.xsd` imports the XML-DSig and XAdES 1.3.2 schemas.

The resolver in `preservation/schema.py` maps these to the vendored file of the same name and refuses
any other absolute location. The parser runs with `no_network=True`.
