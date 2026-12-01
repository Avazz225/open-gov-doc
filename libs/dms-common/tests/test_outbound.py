"""The shared outbound guard (P105-S6/S8): public yes, internal only when
listed, link-local never; schemes per caller."""

import pytest
from dms_common.outbound import OutboundRefused, check


def test_public_internal_and_forbidden_addresses():
    check("http://8.8.8.8/cmis", [])
    with pytest.raises(OutboundRefused, match="DMS_CMIS_ALLOWED_NETWORKS"):
        check("http://10.1.2.3/cmis", [])
    check("http://10.1.2.3/cmis", ["10.0.0.0/8"])
    with pytest.raises(OutboundRefused, match="gesperrt"):
        check("http://169.254.169.254/", ["0.0.0.0/0"])


def test_ldap_schemes_and_the_setting_named():
    check("ldaps://10.1.2.3", ["10.0.0.0/8"], schemes=("ldap", "ldaps"))
    with pytest.raises(OutboundRefused, match="ldap/ldaps"):
        check("http://10.1.2.3", ["10.0.0.0/8"], schemes=("ldap", "ldaps"))
    with pytest.raises(OutboundRefused, match="DMS_DIRECTORY_ALLOWED_NETWORKS"):
        check(
            "ldap://192.168.1.5",
            [],
            schemes=("ldap", "ldaps"),
            setting="DMS_DIRECTORY_ALLOWED_NETWORKS",
        )
    check("ldap://dc1.ogdoc.test", ["dc1.ogdoc.test"], schemes=("ldap", "ldaps"))


def test_secret_box_round_trip_and_missing_key():
    import base64

    from dms_common import secret_box

    key = base64.b64encode(b"k" * 32).decode()
    sealed = secret_box.encrypt("geheim", key, setting="DMS_X_KEY")
    assert sealed != b"geheim" and secret_box.decrypt(sealed, key, setting="DMS_X_KEY") == "geheim"
    with pytest.raises(secret_box.SecretKeyError, match="DMS_X_KEY"):
        secret_box.encrypt("geheim", None, setting="DMS_X_KEY")
    with pytest.raises(secret_box.SecretKeyError, match="32 Byte"):
        secret_box.encrypt("geheim", base64.b64encode(b"x").decode(), setting="DMS_X_KEY")
    other = base64.b64encode(b"o" * 32).decode()
    with pytest.raises(secret_box.SecretKeyError, match="nicht entschlüsselbar"):
        secret_box.decrypt(sealed, other, setting="DMS_X_KEY")
