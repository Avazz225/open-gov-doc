"""Encrypting the CMIS connections' passwords (P105-S5): AES-256-GCM with the
key from `DMS_IMPORT_CREDENTIALS_KEY`, the nonce before the ciphertext - the
same scheme as archival-service's archive key store."""

from __future__ import annotations

import base64
import binascii
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_NONCE = 12


class CredentialsKeyError(Exception):
    """No usable key: passwords can be neither stored nor read."""


def _key(encoded: str | None) -> bytes:
    if not encoded:
        raise CredentialsKeyError(
            "Kein Schlüssel für Zugangsdaten (DMS_IMPORT_CREDENTIALS_KEY) - "
            "ein Passwort kann nicht verschlüsselt abgelegt werden"
        )
    try:
        key = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise CredentialsKeyError("DMS_IMPORT_CREDENTIALS_KEY ist kein Base64") from exc
    if len(key) != 32:
        raise CredentialsKeyError("DMS_IMPORT_CREDENTIALS_KEY muss 32 Byte lang sein")
    return key


def encrypt(secret: str, encoded_key: str | None) -> bytes:
    nonce = os.urandom(_NONCE)
    return nonce + AESGCM(_key(encoded_key)).encrypt(nonce, secret.encode(), None)


def decrypt(data: bytes, encoded_key: str | None) -> str:
    try:
        return AESGCM(_key(encoded_key)).decrypt(data[:_NONCE], data[_NONCE:], None).decode()
    except CredentialsKeyError:
        raise
    except Exception as exc:
        raise CredentialsKeyError(f"Passwort nicht entschlüsselbar: {exc}") from exc
