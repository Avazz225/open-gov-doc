"""Where a CMIS connection may point (P105-S6): public yes, internal only when
listed, link-local never."""

import pytest
from import_service import outbound


def test_public_internal_and_forbidden_addresses():
    outbound.check("http://8.8.8.8/cmis", [])
    with pytest.raises(outbound.OutboundRefused, match="nicht freigegeben"):
        outbound.check("http://10.1.2.3/cmis", [])
    outbound.check("http://10.1.2.3/cmis", ["10.0.0.0/8"])
    outbound.check("http://localhost:8080/cmis", ["127.0.0.0/8", "::1/128"])
    with pytest.raises(outbound.OutboundRefused, match="gesperrt"):
        outbound.check("http://169.254.169.254/", ["0.0.0.0/0"])
    with pytest.raises(outbound.OutboundRefused, match="http"):
        outbound.check("ftp://example.org/", [])
    with pytest.raises(outbound.OutboundRefused, match="auflösbar"):
        outbound.check("http://gibt-es-nicht.invalid/", [])
    # A listed host name is taken as it is.
    outbound.check("http://altes-dms.intern/cmis", ["altes-dms.intern"])
