import time

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ISSUER = "https://keycloak.test/realms/dms"
AUDIENCE = "dms-api"
KID = "test-key-1"


def _public_jwk(public_pem) -> dict:
    """The RSA public key as a JWK (PyJWT since P103-S4)."""
    from cryptography.hazmat.primitives.serialization import load_pem_public_key
    from jwt.algorithms import RSAAlgorithm

    pem = public_pem.encode() if isinstance(public_pem, str) else public_pem
    return RSAAlgorithm.to_jwk(load_pem_public_key(pem), as_dict=True)


@pytest.fixture(scope="session")
def issuer() -> str:
    return ISSUER


@pytest.fixture(scope="session")
def audience() -> str:
    return AUDIENCE


@pytest.fixture(scope="session")
def rsa_keypair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private_pem, public_pem


@pytest.fixture(scope="session")
def jwks(rsa_keypair):
    _, public_pem = rsa_keypair
    public_jwk = _public_jwk(public_pem)
    public_jwk["kid"] = KID
    public_jwk["alg"] = "RS256"
    public_jwk["use"] = "sig"
    return {"keys": [public_jwk]}


@pytest.fixture
def make_token(rsa_keypair):
    """Fabrik statt Modul-Import, siehe libs/dms-auth-client/tests/conftest.py -
    dieselbe lokale Schlüsselpaar-Strategie, damit Gateway-Tests keinen echten
    Keycloak brauchen, aber dieselbe echte JWT-Prüflogik (`TokenValidator`)
    durchlaufen wie in Produktion.
    """

    def _make_token(*, expires_in=300, extra_claims=None):
        private_pem, _ = rsa_keypair
        claims = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": "user-123",
            "preferred_username": "testuser",
            "exp": int(time.time()) + expires_in,
            **(extra_claims or {}),
        }
        return jwt.encode(claims, private_pem, algorithm="RS256", headers={"kid": KID})

    return _make_token
