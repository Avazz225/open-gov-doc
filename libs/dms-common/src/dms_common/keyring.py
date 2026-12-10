"""Several keys with ids for data a service encrypts itself (P107-S4, ADR 0291) -
the pattern of storage-service's master keys (P105-S58) for archival-service's
archive copies and integration-service's stored secrets.

A sealed value names its key:

    magic "OGDOCKR1" (8) | key id length (1) | key id | nonce (12)
    | AES-256-GCM ciphertext with tag (associated data: magic and key id)

A value without the magic was written before (nonce | ciphertext under the one
key the service had); it belongs to the key id `legacy`, the service's former
single-key setting. While a ring has no current key of its own, `seal` writes
that old format with the legacy key, so an installation that changes nothing
writes exactly what it wrote before - and an older version can still read it.

Rotation: add a key, make it current, then `rewrap` every stored value whose
key isn't the current one; the old key stays configured until none needs it.
Naming `legacy` as the current key goes back: `rewrap` then writes the old
format again, after which the further keys can be removed.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
from pathlib import Path
from typing import Protocol

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"OGDOCKR1"
LEGACY = "legacy"
_NONCE = 12
_KEY_BYTES = 32


class KeyRingError(Exception):
    """No usable key, or a value that doesn't authenticate."""


class Ring(Protocol):
    """What `seal`/`open_` need: the current key id (`None`: write the old
    format with the legacy key) and a key by id (`LEGACY` included)."""

    @property
    def current_key_id(self) -> str | None: ...

    def key(self, key_id: str) -> bytes: ...


def _decode(encoded: str, label: str) -> bytes:
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise KeyRingError(f"{label} ist kein Base64") from exc
    if len(raw) != _KEY_BYTES:
        raise KeyRingError(f"{label} muss 32 Byte lang sein, ist {len(raw)}")
    return raw


class KeyRing:
    """Keys from configuration: a JSON object `{"<id>": "<base64 of 32
    bytes>"}` inline or in a mounted file, the id of the current key, and the
    former single key as `legacy`."""

    def __init__(self, keys: dict[str, bytes], current_key_id: str | None, setting: str) -> None:
        for key_id in keys:
            if not key_id or len(key_id.encode()) > 64 or not key_id.isprintable():
                raise KeyRingError(f"ungültige Schlüssel-Id {key_id!r} ({setting})")
        if current_key_id and current_key_id not in keys:
            raise KeyRingError(f"aktueller Schlüssel {current_key_id!r} fehlt ({setting})")
        self._keys = dict(keys)
        self._current = current_key_id or None
        self.setting = setting

    @classmethod
    def from_settings(
        cls,
        *,
        keys: dict[str, str] | None,
        keys_file: str | None,
        current_key_id: str | None,
        legacy_key: str | None,
        setting: str,
    ) -> KeyRing:
        merged: dict[str, str] = dict(keys or {})
        if keys_file:
            merged.update(json.loads(Path(keys_file).read_text()))
        if LEGACY in merged:
            raise KeyRingError(f"die Id {LEGACY!r} ist dem bisherigen Einzelschlüssel vorbehalten")
        raw = {key_id: _decode(value, f"{setting} {key_id!r}") for key_id, value in merged.items()}
        if legacy_key:
            raw[LEGACY] = _decode(legacy_key, setting)
        return cls(raw, current_key_id, setting)

    @property
    def current_key_id(self) -> str | None:
        return self._current

    @property
    def writing_key_id(self) -> str | None:
        """The key new values get: the current one, else the legacy key."""
        if self._current:
            return self._current
        return LEGACY if LEGACY in self._keys else None

    def key(self, key_id: str) -> bytes:
        try:
            return self._keys[key_id]
        except KeyError:
            raise KeyRingError(
                f"Schlüssel {key_id!r} ist nicht konfiguriert ({self.setting})"
            ) from None

    def key_ids(self) -> list[str]:
        return sorted(self._keys)

    def __bool__(self) -> bool:
        return bool(self._keys)


def key_id_of(blob: bytes) -> str:
    """The id of the key a value was sealed with (`legacy` for the old
    format)."""
    if blob[: len(MAGIC)] != MAGIC or len(blob) < len(MAGIC) + 1:
        return LEGACY
    length = blob[len(MAGIC)]
    return blob[len(MAGIC) + 1 : len(MAGIC) + 1 + length].decode("utf-8", errors="replace")


def _aad(key_id: str) -> bytes:
    return MAGIC + key_id.encode()


def seal(data: bytes, ring: Ring) -> bytes:
    current = ring.current_key_id
    nonce = os.urandom(_NONCE)
    if not current or current == LEGACY:
        # No new key yet (or back to the former one): the old format under
        # the legacy key, unchanged.
        return nonce + AESGCM(ring.key(LEGACY)).encrypt(nonce, data, None)
    encoded = current.encode()
    ciphertext = AESGCM(ring.key(current)).encrypt(nonce, data, _aad(current))
    return MAGIC + bytes([len(encoded)]) + encoded + nonce + ciphertext


def open_(blob: bytes, ring: Ring) -> bytes:
    key_id = key_id_of(blob)
    try:
        if key_id == LEGACY:
            return AESGCM(ring.key(LEGACY)).decrypt(blob[:_NONCE], blob[_NONCE:], None)
        start = len(MAGIC) + 1 + len(key_id.encode())
        nonce, ciphertext = blob[start : start + _NONCE], blob[start + _NONCE :]
        return AESGCM(ring.key(key_id)).decrypt(nonce, ciphertext, _aad(key_id))
    except KeyRingError:
        raise
    except Exception as exc:
        raise KeyRingError(f"Wert nicht entschlüsselbar (Schlüssel {key_id!r}): {exc}") from exc


def needs_rewrap(blob: bytes, ring: Ring) -> bool:
    current = ring.current_key_id
    return bool(current) and key_id_of(blob) != current


def rewrap(blob: bytes, ring: Ring) -> bytes:
    """The value under the current key (unchanged when it already is)."""
    if not needs_rewrap(blob, ring):
        return blob
    return seal(open_(blob, ring), ring)
