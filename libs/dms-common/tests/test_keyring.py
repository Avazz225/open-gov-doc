"""Key ring (P107-S4, ADR 0291)."""

import base64
import os

import pytest
from dms_common import keyring, secret_box
from dms_common.keyring import LEGACY, KeyRing, KeyRingError


def _b64() -> str:
    return base64.b64encode(os.urandom(32)).decode()


def _ring(current=None, legacy=None, **keys) -> KeyRing:
    return KeyRing.from_settings(
        keys=keys, keys_file=None, current_key_id=current, legacy_key=legacy, setting="TEST"
    )


def test_without_a_current_key_the_old_format_is_written():
    legacy = _b64()
    ring = _ring(legacy=legacy)
    sealed = keyring.seal(b"geheim", ring)
    assert not sealed.startswith(keyring.MAGIC) and keyring.key_id_of(sealed) == LEGACY
    # Exactly what secret_box wrote before: readable with the plain key.
    assert secret_box.decrypt(sealed, legacy, setting="TEST") == "geheim"
    assert keyring.open_(secret_box.encrypt("alt", legacy, setting="TEST"), ring) == b"alt"


def test_rotation_rewraps_to_the_current_key_and_keeps_old_ones_readable():
    legacy = _b64()
    old = keyring.seal(b"eins", _ring(legacy=legacy))
    ring = _ring(current="k2", legacy=legacy, k2=_b64())
    assert keyring.needs_rewrap(old, ring)
    new = keyring.rewrap(old, ring)
    assert keyring.key_id_of(new) == "k2" and keyring.open_(new, ring) == b"eins"
    assert keyring.rewrap(new, ring) is new  # already current
    assert keyring.open_(old, ring) == b"eins"  # the legacy key still reads


def test_a_tampered_value_or_a_missing_key_is_refused():
    ring = _ring(current="k1", k1=_b64())
    sealed = bytearray(keyring.seal(b"x", ring))
    sealed[-1] ^= 1
    with pytest.raises(KeyRingError, match="nicht entschlüsselbar"):
        keyring.open_(bytes(sealed), ring)
    other = _ring(current="k9", k9=_b64())
    with pytest.raises(KeyRingError, match="'k1' ist nicht konfiguriert"):
        keyring.open_(keyring.seal(b"x", ring), other)


def test_configuration_errors():
    with pytest.raises(KeyRingError, match="fehlt"):
        _ring(current="k3", k1=_b64())
    with pytest.raises(KeyRingError, match="32 Byte"):
        _ring(k1=base64.b64encode(b"kurz").decode())
    with pytest.raises(KeyRingError, match="vorbehalten"):
        KeyRing.from_settings(
            keys={LEGACY: _b64()}, keys_file=None, current_key_id=None, legacy_key=None,
            setting="TEST",
        )  # fmt: skip


def test_secret_box_with_a_ring():
    ring = _ring(current="k1", k1=_b64())
    sealed = secret_box.encrypt("pw", ring, setting="TEST")
    assert keyring.key_id_of(sealed) == "k1"
    assert secret_box.decrypt(sealed, ring, setting="TEST") == "pw"
    empty = _ring()
    with pytest.raises(secret_box.SecretKeyError, match="Kein Schlüssel"):
        secret_box.encrypt("pw", empty, setting="TEST")


def test_legacy_as_the_current_key_goes_back_to_the_old_format():
    legacy = _b64()
    forward = _ring(current="k2", legacy=legacy, k2=_b64())
    sealed = keyring.seal(b"zurueck", forward)
    back = KeyRing.from_settings(
        keys={"k2": base64.b64encode(forward.key("k2")).decode()},
        keys_file=None, current_key_id=LEGACY, legacy_key=legacy, setting="TEST",
    )  # fmt: skip
    assert back.current_key_id == LEGACY and keyring.needs_rewrap(sealed, back)
    restored = keyring.rewrap(sealed, back)
    assert keyring.key_id_of(restored) == LEGACY
    assert secret_box.decrypt(restored, legacy, setting="TEST") == "zurueck"
