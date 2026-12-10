"""Encrypting stored secrets of connections to a customer's systems (P105-S8):
AES-256-GCM with a key from a service setting (base64 of 32 bytes), the
nonce before the ciphertext. Used for import-service's CMIS passwords and
auth-service's LDAP bind password; the same scheme as archival-service's
archive key store."""

from __future__ import annotations

import base64
import binascii
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from dms_common import keyring

_NONCE = 12


class SecretKeyError(Exception):
    """No usable key: a secret can be neither stored nor read."""


def _key(encoded: str | None, setting: str) -> bytes:
    if not encoded:
        raise SecretKeyError(
            f"Kein Schlüssel für Zugangsdaten ({setting}) - "
            "ein Passwort kann nicht verschlüsselt abgelegt werden"
        )
    try:
        key = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise SecretKeyError(f"{setting} ist kein Base64") from exc
    if len(key) != 32:
        raise SecretKeyError(f"{setting} muss 32 Byte lang sein")
    return key


def encrypt(secret: str, encoded_key: str | keyring.KeyRing | None, *, setting: str) -> bytes:
    """`encoded_key` is the one key (base64) or, since P107-S4, a key ring
    whose current key seals the secret (ADR 0291)."""
    if isinstance(encoded_key, keyring.KeyRing):
        if encoded_key.writing_key_id is None:
            _key(None, setting)  # raises the usual "no key" error
        try:
            return keyring.seal(secret.encode(), encoded_key)
        except keyring.KeyRingError as exc:
            raise SecretKeyError(str(exc)) from exc
    nonce = os.urandom(_NONCE)
    return nonce + AESGCM(_key(encoded_key, setting)).encrypt(nonce, secret.encode(), None)


def decrypt(data: bytes, encoded_key: str | keyring.KeyRing | None, *, setting: str) -> str:
    if isinstance(encoded_key, keyring.KeyRing):
        if not encoded_key:
            _key(None, setting)
        try:
            return keyring.open_(data, encoded_key).decode()
        except keyring.KeyRingError as exc:
            raise SecretKeyError(f"Passwort nicht entschlüsselbar: {exc}") from exc
    key = _key(encoded_key, setting)
    try:
        return AESGCM(key).decrypt(data[:_NONCE], data[_NONCE:], None).decode()
    except Exception as exc:
        raise SecretKeyError(f"Passwort nicht entschlüsselbar: {exc}") from exc
