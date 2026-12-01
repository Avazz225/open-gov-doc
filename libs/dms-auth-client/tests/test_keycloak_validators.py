"""`keycloak_validators` (P105-S10): the internal and the public issuer of
one realm, both with the internal key endpoint."""

from dms_auth_client import MultiIssuerTokenValidator, keycloak_validators


def test_internal_and_public_issuer_share_the_internal_keys():
    validators = keycloak_validators(
        "http://keycloak:8080", "dms", "dms-api", public_base_url="http://localhost:8080/"
    )
    assert [v.issuer for v in validators] == [
        "http://keycloak:8080/realms/dms",
        "http://localhost:8080/realms/dms",
    ]
    assert {v._jwks_url for v in validators} == {
        "http://keycloak:8080/realms/dms/protocol/openid-connect/certs"
    }
    MultiIssuerTokenValidator(validators)


def test_one_validator_without_or_with_the_same_public_url():
    assert len(keycloak_validators("http://kc:8080", "dms", "a")) == 1
    assert len(keycloak_validators("http://kc:8080", "dms", "a", "http://kc:8080")) == 1
