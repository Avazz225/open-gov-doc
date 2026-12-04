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


# --- P105-S59: encrypting existing objects ----------------------------------------


async def _empty(session):
    await session.execute(text("DELETE FROM storage.object_copy"))
    await session.execute(text("DELETE FROM storage.object_metadata"))
    await session.commit()


def _off() -> encryption.StaticKeyProvider:
    return encryption.StaticKeyProvider({"k1": K1, "k2": K2}, None)


async def test_existing_plaintext_copies_get_encrypted_on_every_target(session, tmp_path):
    """Replicas and archive copies alike; resumable (a run stopped after one
    batch goes on where it stopped); the reference checksums don't change."""
    await _empty(session)
    raw = {name: LocalFilesystemBackend(str(tmp_path / name)) for name in ("p", "s", "archive")}
    before = {t: encryption.EncryptingBackend(b, _off()) for t, b in raw.items()}
    keys = [_key() for _ in range(4)]
    for key in keys:
        await _write(session, {"p": before["p"], "s": before["s"]}, key, f"alt {key}".encode())
    await replication.write_to_targets(
        session, backends=before, targets=["archive"], key=keys[0], data=f"alt {keys[0]}".encode(),
        checksum=hashlib.sha256(f"alt {keys[0]}".encode()).hexdigest(),
    )  # fmt: skip
    await session.commit()
    assert all([not encryption.is_encrypted(await raw["p"].read(k)) for k in keys])

    provider = _provider("k1")
    on = {t: encryption.EncryptingBackend(b, provider) for t, b in raw.items()}
    roles = {"p": "regular", "s": "regular", "archive": "archive"}
    status = await rotation.status(session, provider=provider, roles=roles)
    assert status["plaintext"] == 9 and status["percent"] == 0.0

    # Interrupted after the first batch, then resumed.
    first = await rotation.process(
        session, backends=on, provider=provider, lock_target_ids=set(), batch=3, max_seconds=0
    )
    assert first["encrypted"] == 3 and first["more"] is True
    status = await rotation.status(session, provider=provider, roles=roles)
    assert status["plaintext"] == 6
    rest = await rotation.process(
        session, backends=on, provider=provider, lock_target_ids=set(), batch=3
    )
    assert rest["encrypted"] == 6 and rest["more"] is False and rest["failed"] == 0

    status = await rotation.status(session, provider=provider, roles=roles)
    assert status["percent"] == 100.0 and status["plaintext"] == 0
    by_target = {t["target"]: t for t in status["targets"]}
    assert by_target["archive"] == {
        "target": "archive", "role": "archive", "total": 1, "current": 1, "older": 0,
        "plaintext": 0, "percent": 100.0,
    }  # fmt: skip
    for key in keys:
        for name in ("p", "s"):
            stored = await raw[name].read(key)
            assert encryption.stored_key_id(stored) == "k1" and f"alt {key}".encode() not in stored
            assert await on[name].read(key) == f"alt {key}".encode()
        meta = await repository.get_metadata(session, key)
        assert meta.checksum_sha256 == hashlib.sha256(f"alt {key}".encode()).hexdigest()
        results = await replication.verify_all_copies(
            session, backends=on, key=key, expected_checksum=meta.checksum_sha256
        )
        assert all(r["ok"] for r in results)
    assert await on["archive"].read(keys[0]) == f"alt {keys[0]}".encode()


async def test_a_damaged_plaintext_copy_is_left_alone_and_one_target_at_a_time(session, tmp_path):
    await _empty(session)
    raw = {name: LocalFilesystemBackend(str(tmp_path / name)) for name in ("p", "s")}
    before = {t: encryption.EncryptingBackend(b, _off()) for t, b in raw.items()}
    key, other = _key(), _key()
    await _write(session, before, key, b"original")
    await _write(session, before, other, b"zweites")
    await raw["s"].write(key, b"bitrot!!")  # damaged on the replica
    provider = _provider("k1")
    on = {t: encryption.EncryptingBackend(b, provider) for t, b in raw.items()}

    only_p = await rotation.process(
        session, backends=on, provider=provider, lock_target_ids=set(), target="p"
    )
    assert only_p["encrypted"] == 2 and only_p["failed"] == 0
    assert not encryption.is_encrypted(await raw["s"].read(other))  # other target untouched

    both = await rotation.process(session, backends=on, provider=provider, lock_target_ids=set())
    assert both["encrypted"] == 1 and both["failed"] == 1
    assert "checksum" in both["errors"][0]["error"] and both["errors"][0]["backend_id"] == "s"
    assert await raw["s"].read(key) == b"bitrot!!"  # not encrypted, left for fixity/replication
    copy = await repository.get_copy(session, key, "s")
    assert copy.encryption_key_id is None


async def test_a_row_that_lagged_behind_is_only_recorded(session, tmp_path):
    """A run that wrote the object but died before its commit: the next
    run finds it encrypted already and only records it."""
    await _empty(session)
    raw = LocalFilesystemBackend(str(tmp_path))
    key = _key()
    await _write(session, {"p": encryption.EncryptingBackend(raw, _off())}, key, b"daten")
    provider = _provider("k1")
    await raw.write(key, encryption.encrypt(b"daten", provider))  # the write happened ...
    result = await rotation.process(  # ... the commit didn't
        session, backends={"p": encryption.EncryptingBackend(raw, provider)}, provider=provider,
        lock_target_ids=set(),
    )  # fmt: skip
    assert (result["encrypted"], result["recorded"]) == (0, 1)
    assert (await repository.get_copy(session, key, "p")).encryption_key_id == "k1"


def test_the_endpoints_and_their_gate():
    """`GET /encryption/status` with progress per target; `POST
    /encryption/process-pending` for a trusted caller (the CronJob) or an
    admin with `admin.storage`, nobody else."""
    from fastapi.testclient import TestClient
    from storage_service.main import app

    with TestClient(app) as c:
        status = c.get("/encryption/status").json()
        assert {"targets", "percent", "plaintext", "missing_keys"} <= set(status)
        assert c.post("/encryption/process-pending").status_code == 401
        refused = c.post("/encryption/process-pending", headers={"X-DMS-Principal": "someone"})
        assert refused.status_code == 403
        allowed = c.post(
            "/encryption/process-pending?limit=10&max_seconds=5",
            headers={"X-DMS-Principal": "system:storage-replication-cronjob"},
        )
        # Without a current master key in this test run: 409, otherwise the report.
        assert allowed.status_code == (200 if status["enabled"] else 409)
        assert (
            c.post(
                "/encryption/process-pending?target=nope",
                headers={"X-DMS-Principal": "system:storage-replication-cronjob"},
            ).status_code
            == 404
        )


async def test_copies_run_side_by_side_with_their_own_sessions(engine, session, tmp_path):
    """Several copies at a time (P105-S59: the job is I/O-bound); the two
    copies of one object wait for each other on its row lock."""
    from dms_db_base import make_session_factory

    await _empty(session)
    raw = {name: LocalFilesystemBackend(str(tmp_path / name)) for name in ("p", "s")}
    before = {t: encryption.EncryptingBackend(b, _off()) for t, b in raw.items()}
    keys = [_key() for _ in range(12)]
    for key in keys:
        await _write(session, before, key, key.encode())
    provider = _provider("k1")
    on = {t: encryption.EncryptingBackend(b, provider) for t, b in raw.items()}
    result = await rotation.process(
        session, backends=on, provider=provider, lock_target_ids=set(), batch=10,
        session_factory=make_session_factory(engine), concurrency=4,
    )  # fmt: skip
    assert (result["encrypted"], result["failed"], result["more"]) == (24, 0, False)
    for key in keys:
        for name in ("p", "s"):
            assert await on[name].read(key) == key.encode()
            assert (await repository.get_copy(session, key, name)).encryption_key_id == "k1"
