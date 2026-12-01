"""Encrypting the CMIS connections' passwords (P105-S5): the shared
`dms_common.secret_box` (since P105-S8) with `DMS_IMPORT_CREDENTIALS_KEY`."""

from __future__ import annotations

from dms_common import secret_box

CredentialsKeyError = secret_box.SecretKeyError
_SETTING = "DMS_IMPORT_CREDENTIALS_KEY"


def encrypt(secret: str, encoded_key: str | None) -> bytes:
    return secret_box.encrypt(secret, encoded_key, setting=_SETTING)


def decrypt(data: bytes, encoded_key: str | None) -> str:
    return secret_box.decrypt(data, encoded_key, setting=_SETTING)
