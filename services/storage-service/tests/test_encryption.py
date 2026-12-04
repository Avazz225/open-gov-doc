"""Envelope encryption at rest (P105-S58, ADR 0289 Decision 3): the format,
both formats readable, rotation without re-encrypting content, and the
copies' master key in the database."""

import base64
import hashlib
import os
import uuid

import pytest
from sqlalchemy import text
from storage_service import encryption, replication, repository, rotation
from storage_service.backends.local_backend import LocalFilesystemBackend


def _b64key() -> str:
    return base64.b64encode(os.urandom(32)).decode()


K1, K2 = _b64key(), _b64key()


def _provider(current="k1", **extra) -> encryption.StaticKeyProvider:
    return encryption.StaticKeyProvider({"k1": K1, "k2": K2, **extra}, current)


def _key() -> str:
    return f"enc-{uuid.uuid4().hex[:8]}.bin"


# --- the format --------------------------------------------------------------------


def test_round_trip_with_a_data_key_per_object():
    provider = _provider()
    a = encryption.encrypt(b"Bescheid", provider)
    b = encryption.encrypt(b"Bescheid", provider)
    assert a != b  # own data key and nonce per object
    assert b"Bescheid" not in a and encryption.stored_key_id(a) == "k1"
    assert encryption.decrypt(a, provider) == encryption.decrypt(b, provider) == b"Bescheid"


def test_plaintext_objects_stay_readable():
    provider = _provider()
    assert encryption.decrypt(b"%PDF-1.7 old object", provider) == b"%PDF-1.7 old object"
    assert not encryption.is_encrypted(b"OGDOCENC but not a header")


def test_tampering_and_a_wrong_or_missing_key_fail_loudly():
    provider = _provider()
    blob = bytearray(encryption.encrypt(b"x" * 100, provider))
    blob[-5] ^= 1
    with pytest.raises(encryption.EncryptionError, match="authenticate"):
        encryption.decrypt(bytes(blob), provider)
    other = encryption.StaticKeyProvider({"k1": K2}, "k1")  # same id, different key
    with pytest.raises(encryption.EncryptionError, match="unwrap"):
        encryption.decrypt(encryption.encrypt(b"y", provider), other)
    without = encryption.StaticKeyProvider({"k2": K2}, "k2")
    with pytest.raises(encryption.EncryptionError, match="isn't configured"):
        encryption.decrypt(encryption.encrypt(b"z", provider), without)


def test_rewrap_keeps_the_ciphertext():
    provider = _provider()
    blob = encryption.encrypt(b"Inhalt" * 1000, provider)
    rotated = encryption.rewrap(blob, _provider("k2"))
    assert encryption.stored_key_id(rotated) == "k2"
    body = len(b"Inhalt" * 1000) + 16
    assert rotated[-body:] == blob[-body:]  # content not re-encrypted
    assert encryption.decrypt(rotated, encryption.StaticKeyProvider({"k2": K2}, "k2")) == (
        b"Inhalt" * 1000
    )


def test_key_configuration_is_validated(tmp_path):
    with pytest.raises(ValueError, match="32 bytes"):
        encryption.StaticKeyProvider({"k1": base64.b64encode(b"short").decode()}, "k1")
    with pytest.raises(ValueError, match="isn't among"):
        encryption.StaticKeyProvider({"k1": K1}, "k9")
    keys_file = tmp_path / "keys.json"
    keys_file.write_text(f'{{"k2": "{K2}"}}')
    provider = encryption.StaticKeyProvider.from_settings({"k1": K1}, str(keys_file), "k2")
    assert provider.key_ids() == ["k1", "k2"] and provider.current_key_id == "k2"


# --- the backend wrapper -------------------------------------------------------------


async def test_the_backend_stores_ciphertext_and_reads_plaintext(tmp_path):
    inner = LocalFilesystemBackend(str(tmp_path))
    backend = encryption.EncryptingBackend(inner, _provider())
    await backend.write("a", b"Geheim")
    assert b"Geheim" not in await inner.read("a")
    assert await backend.read("a") == b"Geheim"
    # The checksum is the plaintext's: reference values stay unchanged.
    assert await backend.checksum("a") == hashlib.sha256(b"Geheim").hexdigest()
    await inner.write("legacy", b"klar")  # written before encryption
    assert await backend.read("legacy") == b"klar"
    off = encryption.EncryptingBackend(inner, encryption.StaticKeyProvider({"k1": K1}, None))
    await off.write("b", b"offen")
    assert await inner.read("b") == b"offen"  # encryption off: plaintext
    assert await off.read("a") == b"Geheim"  # but encrypted objects stay readable


# --- with the database: copies, rotation, status -----------------------------------------


async def _write(session, backends, key, data):
    checksum = hashlib.sha256(data).hexdigest()
    await repository.upsert_metadata(
        session,
        object_key=key,
        backend="primary",
        checksum_sha256=checksum,
        size_bytes=len(data),
        content_type=None,
    )
    await replication.write_with_redundancy(
        session,
        backends=backends,
        targets=list(backends),
        strategy="quorum",
        quorum_count=len(backends),
        key=key,
        data=data,
        checksum=checksum,
    )
    await session.commit()


async def test_copies_record_their_master_key_and_rotation_rewraps_them(session, tmp_path):
    # Copies of other tests (with another master key when the suite runs
    # encrypted) would join the rotation: start from empty tables, as the
    # engine fixture leaves them at its end anyway.
    await session.execute(text("DELETE FROM storage.object_copy"))
    await session.execute(text("DELETE FROM storage.object_metadata"))
    await session.commit()
    raw = {
        "primary": LocalFilesystemBackend(str(tmp_path / "p")),
        "secondary": LocalFilesystemBackend(str(tmp_path / "s")),
    }
    old = {t: encryption.EncryptingBackend(b, _provider("k1")) for t, b in raw.items()}
    keys = [_key() for _ in range(3)]
    for key in keys:
        await _write(session, old, key, f"Akte {key}".encode())
    copy = await repository.get_copy(session, keys[0], "secondary")
    assert copy.encryption_key_id == "k1" and copy.checksum_sha256 == (
        hashlib.sha256(f"Akte {keys[0]}".encode()).hexdigest()
    )

    provider = _provider("k2")  # rotation: k2 is current now, k1 still configured
    new = {t: encryption.EncryptingBackend(b, provider) for t, b in raw.items()}
    status = await rotation.status(session, provider=provider)
    # Other tests' plaintext copies may share the database: only k1/k2 count.
    assert status["to_rewrap"] == 6 and status["copies_per_key"]["k1"] == 6
    assert status["unused_keys"] == [] and status["missing_keys"] == []

    first = await rotation.rewrap_pending(
        session, backends=new, provider=provider, lock_target_ids=set(), limit=4
    )
    assert first["rewrapped"] == 4 and first["more"] is True
    second = await rotation.rewrap_pending(
        session, backends=new, provider=provider, lock_target_ids=set(), limit=4
    )
    assert second["rewrapped"] == 2 and second["more"] is False and second["failed"] == 0

    status = await rotation.status(session, provider=provider)
    assert status["copies_per_key"]["k2"] == 6 and "k1" not in status["copies_per_key"]
    assert status["unused_keys"] == ["k1"]
    for key in keys:
        for backend in raw.values():
            assert encryption.stored_key_id(await backend.read(key)) == "k2"
            # Readable with k2 alone: k1 can go.
            only_k2 = encryption.EncryptingBackend(
                backend, encryption.StaticKeyProvider({"k2": K2}, "k2")
            )
            assert await only_k2.read(key) == f"Akte {key}".encode()
        # Fixity still passes against the unchanged reference value.
        meta = await repository.get_metadata(session, key)
        results = await replication.verify_all_copies(
            session, backends=new, key=key, expected_checksum=meta.checksum_sha256
        )
        assert all(r["ok"] for r in results)


async def test_a_damaged_copy_falls_back_to_the_next(session, tmp_path):
    raw = {
        "primary": LocalFilesystemBackend(str(tmp_path / "p")),
        "secondary": LocalFilesystemBackend(str(tmp_path / "s")),
    }
    backends = {t: encryption.EncryptingBackend(b, _provider()) for t, b in raw.items()}
    key = _key()
    await _write(session, backends, key, b"wichtig")
    damaged = bytearray(await raw["primary"].read(key))
    damaged[-1] ^= 1
    await raw["primary"].write(key, bytes(damaged))
    data = await replication.read_with_fallback(
        session, backends=backends, targets=["primary", "secondary"], key=key
    )
    assert data == b"wichtig"
    # The fixity check marks the damaged copy failed (replication repairs it).
    meta = await repository.get_metadata(session, key)
    results = await replication.verify_all_copies(
        session, backends=backends, key=key, expected_checksum=meta.checksum_sha256
    )
    by_target = {r["backend_id"]: r for r in results}
    assert by_target["primary"]["status"] == "undecryptable" and by_target["secondary"]["ok"]
    assert (await repository.get_copy(session, key, "primary")).status == "failed"


async def test_a_missing_master_key_is_reported(session, tmp_path):
    raw = LocalFilesystemBackend(str(tmp_path))
    key = _key()
    await _write(session, {"primary": encryption.EncryptingBackend(raw, _provider())}, key, b"a")
    without_k1 = encryption.StaticKeyProvider({"k2": K2}, "k2")
    status = await rotation.status(session, provider=without_k1)
    assert status["missing_keys"] == ["k1"]
    result = await rotation.rewrap_pending(
        session,
        backends={"primary": encryption.EncryptingBackend(raw, without_k1)},
        provider=without_k1,
        lock_target_ids=set(),
        limit=10,
    )
    assert result["failed"] == 1 and "isn't configured" in result["errors"][0]["error"]


async def test_failing_copies_dont_block_the_rest_and_the_operator_command(
    session, tmp_path, monkeypatch
):
    """A copy whose master key is gone keeps failing; the cursor moves past
    it, so the copies behind it still get rotated (P105-S58)."""
    await session.execute(text("DELETE FROM storage.object_copy"))
    await session.execute(text("DELETE FROM storage.object_metadata"))
    await session.commit()
    raw = LocalFilesystemBackend(str(tmp_path))
    gone = encryption.StaticKeyProvider({"k0": _b64key()}, "k0")
    first = f"a-{uuid.uuid4().hex[:6]}"  # sorts first, its key k0 will be missing
    await _write(session, {"primary": encryption.EncryptingBackend(raw, gone)}, first, b"x")
    later = [f"b-{uuid.uuid4().hex[:6]}-{i}" for i in range(3)]
    for key in later:
        await _write(
            session, {"primary": encryption.EncryptingBackend(raw, _provider())}, key, b"y"
        )
    provider = _provider("k2")
    backends = {"primary": encryption.EncryptingBackend(raw, provider)}
    after, rewrapped, failed = None, 0, 0
    while True:
        result = await rotation.rewrap_pending(
            session, backends=backends, provider=provider, lock_target_ids=set(), limit=1,
            after=after,
        )  # fmt: skip
        rewrapped += result["rewrapped"]
        failed += result["failed"]
        if not result["more"]:
            break
        after = tuple(result["last"])
    assert (rewrapped, failed) == (3, 1)
    status = await rotation.status(session, provider=provider)
    assert status["missing_keys"] == ["k0"] and status["copies_per_key"]["k2"] == 3

    # The operator command reads the service's configuration.
    from storage_service import encryption_cli

    monkeypatch.setenv("DMS_ENCRYPTION_KEYS", f'{{"k1": "{K1}", "k2": "{K2}"}}')
    monkeypatch.setenv("DMS_ENCRYPTION_CURRENT_KEY", "k2")
    report, code = await encryption_cli._run("status", 10)  # main() runs it with asyncio.run
    assert code == 0 and report["missing_keys"] == ["k0"] and report["current_key"] == "k2"
