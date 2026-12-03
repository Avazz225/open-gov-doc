import pytest
from dms_auth_client import InvalidTokenError, TokenValidator


def test_valid_token_returns_claims(jwks, make_token, issuer, audience):
    validator = TokenValidator(issuer=issuer, audience=audience, jwks=jwks)
    token = make_token()

    claims = validator.validate(token)

    assert claims["sub"] == "user-123"
    assert claims["iss"] == issuer


def test_wrong_audience_is_rejected(jwks, make_token, issuer, audience):
    validator = TokenValidator(issuer=issuer, audience=audience, jwks=jwks)
    token = make_token(audience="someone-else")

    with pytest.raises(InvalidTokenError):
        validator.validate(token)


def test_expired_token_is_rejected(jwks, make_token, issuer, audience):
    validator = TokenValidator(issuer=issuer, audience=audience, jwks=jwks)
    token = make_token(expires_in=-10)

    with pytest.raises(InvalidTokenError):
        validator.validate(token)


def test_unknown_kid_is_rejected(make_token, issuer, audience):
    validator = TokenValidator(issuer=issuer, audience=audience, jwks={"keys": []})
    token = make_token()

    with pytest.raises(InvalidTokenError):
        validator.validate(token)


def test_tampered_signature_is_rejected(jwks, make_token, issuer, audience):
    validator = TokenValidator(issuer=issuer, audience=audience, jwks=jwks)
    token = make_token()
    tampered = token[:-4] + ("A" * 4)

    with pytest.raises(InvalidTokenError):
        validator.validate(tampered)


def test_tenant_validator_accepts_only_its_tenant(jwks, make_token, issuer, audience):
    """P105-S43: on a shared realm a token must carry the installation's tenant."""
    validator = TokenValidator(issuer=issuer, audience=audience, jwks=jwks, tenant="t2")

    assert validator.validate(make_token(extra_claims={"og_tenant": ["t3", "t2"]}))["sub"]
    assert validator.validate(make_token(extra_claims={"og_tenant": "t2"}))["sub"]
    for claims in ({"og_tenant": ["t3"]}, {}, {"og_tenant": "t22"}):
        with pytest.raises(InvalidTokenError):
            validator.validate(make_token(extra_claims=claims))


def test_validator_without_tenant_ignores_the_claim(jwks, make_token, issuer, audience):
    validator = TokenValidator(issuer=issuer, audience=audience, jwks=jwks)

    assert validator.validate(make_token(extra_claims={"og_tenant": ["t3"]}))["sub"]
    assert validator.validate(make_token())["sub"]


def test_token_roles_standalone_and_per_tenant_client():
    from dms_auth_client import token_roles

    claims = {
        "realm_access": {"roles": ["dms-admin", "offline_access"]},
        "resource_access": {
            "t2-dms-api": {"roles": ["dms-admin"]},
            "t3-dms-api": {"roles": ["archiv"]},
        },
    }
    assert token_roles(claims) == ["dms-admin", "offline_access"]
    assert token_roles(claims, "t2-dms-api") == ["dms-admin"]
    assert token_roles(claims, "t4-dms-api") == []
