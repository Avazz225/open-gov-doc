"""Envelope encryption at rest (P105-S58, ADR 0289 Decision 3).

Every object storage-service writes is encrypted with a **data key of its
own** (AES-256-GCM). The data key is stored with the object, wrapped by a
**master key** from a key provider. The stored object is self-describing:

    magic "OGDOCENC" (8) | format 0x01 (1) | key id length (1) | key id
    | wrapped data key length (2, big endian) | wrapped data key
    | content nonce (12) | ciphertext with GCM tag

- The wrapped data key is `nonce (12) | AES-GCM(master key, data key)`,
  with the key id and the format as associated data.
- The content's associated data is only the magic and the format byte, so
  a rotation (`rewrap`: the data key wrapped by a newer master key) changes
  the header without touching the ciphertext.
- An object without the magic is plaintext - written before encryption was
  switched on - and is returned as it is. Plaintext that happens to begin
  with the magic would be misread: written by storage-service itself only
  while encryption was off, and then only by a deliberate upload of those
  eight bytes; the check `is_encrypted` also requires a known format and a
  sane header.

The backend wrapper `EncryptingBackend` puts this under every target (S3,
Azure Blob, local, archive) without the backends knowing. Its `checksum` is
the SHA-256 of the **plaintext**: content addresses and the reference values
in `object_metadata`/`object_copy` stay what they were, every copy (each
with its own data key) shares one reference, and a fixity check proves both
the stored bytes (GCM tag) and the content.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from storage_service.backends.interface import StorageBackend

MAGIC = b"OGDOCENC"
FORMAT_V1 = 1
_NONCE = 12
_KEY_BYTES = 32


class EncryptionError(RuntimeError):
    """An encrypted object can't be read: unknown key id, or the stored
    bytes don't authenticate (tampered or damaged)."""


class KeyProvider(Protocol):
    """Where the master keys come from. A secret (environment or a mounted
    file) first; a KMS (Vault Transit, a cloud KMS) implements the same
    three members later."""

    @property
    def current_key_id(self) -> str | None: ...

    def key(self, key_id: str) -> bytes: ...

    def key_ids(self) -> list[str]: ...


class StaticKeyProvider:
    """Master keys from configuration: a JSON object `{"<key id>": "<base64
    of 32 bytes>"}` in `DMS_ENCRYPTION_KEYS` or in the file named by
    `DMS_ENCRYPTION_KEYS_FILE` (a Kubernetes secret mounted as a file), and
    `DMS_ENCRYPTION_CURRENT_KEY` naming the one new objects use. Old keys
    stay listed until no object needs them (`GET /encryption/status`)."""

    def __init__(self, keys: dict[str, str], current_key_id: str | None) -> None:
        self._keys: dict[str, bytes] = {}
        for key_id, encoded in keys.items():
            if not key_id or len(key_id.encode()) > 64 or not key_id.isprintable():
                raise ValueError(f"invalid master key id {key_id!r}")
            raw = base64.b64decode(encoded, validate=True)
            if len(raw) != _KEY_BYTES:
                raise ValueError(f"master key {key_id!r} must be 32 bytes, is {len(raw)}")
            self._keys[key_id] = raw
        if current_key_id and current_key_id not in self._keys:
            raise ValueError(f"current master key {current_key_id!r} isn't among the keys")
        self._current = current_key_id or None

    @classmethod
    def from_settings(
        cls, keys: dict[str, str], keys_file: str | None, current_key_id: str | None
    ) -> StaticKeyProvider:
        merged = dict(keys)
        if keys_file:
            merged.update(json.loads(Path(keys_file).read_text()))
        return cls(merged, current_key_id)

    @property
    def current_key_id(self) -> str | None:
        return self._current

    def key(self, key_id: str) -> bytes:
        try:
            return self._keys[key_id]
        except KeyError:
            raise EncryptionError(f"master key {key_id!r} isn't configured") from None

    def key_ids(self) -> list[str]:
        return sorted(self._keys)


@dataclass(frozen=True)
class Header:
    key_id: str
    wrapped_key: bytes
    nonce: bytes
    body_offset: int


def _format_aad() -> bytes:
    return MAGIC + bytes([FORMAT_V1])


def _wrap_aad(key_id: str) -> bytes:
    return _format_aad() + key_id.encode()


def parse_header(blob: bytes) -> Header | None:
    """The header of an encrypted object, or None for plaintext."""
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 4:
        return None
    pos = len(MAGIC)
    if blob[pos] != FORMAT_V1:
        return None
    pos += 1
    kid_len = blob[pos]
    pos += 1
    if kid_len == 0 or len(blob) < pos + kid_len + 2:
        return None
    try:
        key_id = blob[pos : pos + kid_len].decode()
    except UnicodeDecodeError:
        return None
    pos += kid_len
    (wrapped_len,) = struct.unpack(">H", blob[pos : pos + 2])
    pos += 2
    if wrapped_len != _NONCE + _KEY_BYTES + 16 or len(blob) < pos + wrapped_len + _NONCE + 16:
        return None
    wrapped = blob[pos : pos + wrapped_len]
    pos += wrapped_len
    nonce = blob[pos : pos + _NONCE]
    pos += _NONCE
    return Header(key_id=key_id, wrapped_key=wrapped, nonce=nonce, body_offset=pos)


def is_encrypted(blob: bytes) -> bool:
    return parse_header(blob) is not None


def _wrap(provider: KeyProvider, key_id: str, data_key: bytes) -> bytes:
    nonce = os.urandom(_NONCE)
    return nonce + AESGCM(provider.key(key_id)).encrypt(nonce, data_key, _wrap_aad(key_id))


def _unwrap(provider: KeyProvider, header: Header) -> bytes:
    nonce, sealed = header.wrapped_key[:_NONCE], header.wrapped_key[_NONCE:]
    try:
        return AESGCM(provider.key(header.key_id)).decrypt(nonce, sealed, _wrap_aad(header.key_id))
    except InvalidTag:
        raise EncryptionError(
            f"the data key doesn't unwrap with master key {header.key_id!r}"
        ) from None


def _header_bytes(key_id: str, wrapped: bytes, nonce: bytes) -> bytes:
    kid = key_id.encode()
    return (
        _format_aad() + bytes([len(kid)]) + kid + struct.pack(">H", len(wrapped)) + wrapped + nonce
    )


def encrypt(plaintext: bytes, provider: KeyProvider, key_id: str | None = None) -> bytes:
    key_id = key_id or provider.current_key_id
    if not key_id:
        raise EncryptionError("no current master key configured")
    data_key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(_NONCE)
    body = AESGCM(data_key).encrypt(nonce, plaintext, _format_aad())
    return _header_bytes(key_id, _wrap(provider, key_id, data_key), nonce) + body


def decrypt(blob: bytes, provider: KeyProvider) -> bytes:
    """Plaintext of an encrypted object; a plaintext object as it is."""
    header = parse_header(blob)
    if header is None:
        return blob
    data_key = _unwrap(provider, header)
    try:
        # A view, not a slice: no copy of a large object before decrypting.
        body = memoryview(blob)[header.body_offset :]
        return AESGCM(data_key).decrypt(header.nonce, body, _format_aad())
    except InvalidTag:
        raise EncryptionError(
            "the stored object doesn't authenticate (damaged or altered)"
        ) from None


def rewrap(blob: bytes, provider: KeyProvider, key_id: str | None = None) -> bytes:
    """The same ciphertext with its data key wrapped by `key_id` (default:
    the current master key) - a rotation without re-encrypting content."""
    header = parse_header(blob)
    if header is None:
        raise EncryptionError("not an encrypted object")
    key_id = key_id or provider.current_key_id
    if not key_id:
        raise EncryptionError("no current master key configured")
    data_key = _unwrap(provider, header)
    return (
        _header_bytes(key_id, _wrap(provider, key_id, data_key), header.nonce)
        + (blob[header.body_offset :])
    )


def stored_key_id(blob: bytes) -> str | None:
    header = parse_header(blob)
    return header.key_id if header else None


class EncryptingBackend(StorageBackend):
    """Any backend with envelope encryption on top. With no current master
    key it writes plaintext (encryption off) but still reads encrypted
    objects whose keys are configured."""

    def __init__(self, inner: StorageBackend, provider: KeyProvider) -> None:
        self.inner = inner
        self.provider = provider

    @property
    def current_key_id(self) -> str | None:
        return self.provider.current_key_id

    async def write(self, key: str, data: bytes, *, lock_until: datetime | None = None) -> None:
        stored = encrypt(data, self.provider) if self.provider.current_key_id else data
        await self.inner.write(key, stored, lock_until=lock_until)

    async def read(self, key: str) -> bytes:
        return decrypt(await self.inner.read(key), self.provider)

    async def delete(self, key: str, *, bypass_governance: bool = False) -> None:
        await self.inner.delete(key, bypass_governance=bypass_governance)

    async def exists(self, key: str) -> bool:
        return await self.inner.exists(key)

    async def checksum(self, key: str) -> str:
        return hashlib.sha256(await self.read(key)).hexdigest()

    # The stored bytes, for rotation and the encryption of existing objects.
    async def read_raw(self, key: str) -> bytes:
        return await self.inner.read(key)

    async def write_raw(self, key: str, data: bytes, *, lock_until: datetime | None = None) -> None:
        await self.inner.write(key, data, lock_until=lock_until)


def raw_backend(backend: StorageBackend) -> StorageBackend:
    """The backend underneath the encryption (the disk-identity markers stay
    plaintext: they must be readable without any key)."""
    return backend.inner if isinstance(backend, EncryptingBackend) else backend
