"""Archive key rotation (P107-S4, ADR 0291): copies and the TR-ESOR client
key name their key; a rewrap moves them onto the current one in batches,
copies from before stay readable."""

import base64
import hashlib
import os
from datetime import UTC, datetime

import pytest
from archival_service import crypto, key_rotation
from archival_service.keystore import EnvKeyStore, KeyNotFoundError
from archival_service.models import ArchivalTransfer, CaseArchivalTransfer, PreservationConfig

LEGACY_KEY = base64.b64encode(os.urandom(32)).decode()
NEW_KEY = base64.b64encode(os.urandom(32)).decode()


class FakeStorage:
    def __init__(self):
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.broken: set[str] = set()

    async def download_archive_copy_typed(self, key):
        if key in self.broken:
            raise RuntimeError("Archiv-Ziel nicht erreichbar")
        return self.objects[key]

    async def upload_archive_copy(self, key, data, content_type):
        self.objects[key] = (data, content_type)


def test_old_and_new_format_side_by_side():
    old_store = EnvKeyStore(LEGACY_KEY)
    legacy_blob, key_id = crypto.seal(b"Akte", old_store)
    assert key_id == "legacy"
    # Exactly the former format: the old decrypt still reads it.
    assert crypto.decrypt(legacy_blob, base64.b64decode(LEGACY_KEY)) == b"Akte"

    store = EnvKeyStore(LEGACY_KEY, keys={"k2": NEW_KEY}, current_key_id="k2")
    new_blob, key_id = crypto.seal(b"Akte", store)
    assert key_id == "k2"
    assert crypto.open_(new_blob, store) == crypto.open_(legacy_blob, store) == b"Akte"
    # A key id from before is still the former key (it was ignored then).
    assert store.get_key("preservation") == base64.b64decode(LEGACY_KEY)
    with pytest.raises(crypto.DecryptionError):
        crypto.open_(new_blob, old_store)
    with pytest.raises(KeyNotFoundError):
        crypto.seal(b"x", EnvKeyStore(None))


async def test_rewrap_moves_copies_and_the_client_key_in_batches(session_factory):
    old_store = EnvKeyStore(LEGACY_KEY)
    storage = FakeStorage()
    now = datetime.now(UTC)
    async with session_factory() as session:
        for index in range(3):
            blob, _ = crypto.seal(f"Dokument {index}".encode(), old_store)
            key = f"archive/doc-{index}.pdf.enc"
            storage.objects[key] = (blob, "application/pdf")
            session.add(
                ArchivalTransfer(
                    id=f"t-{index}", document_id=f"d-{index}", status="released",
                    encrypted=True, storage_object_key=key,
                    checksum_sha256=hashlib.sha256(blob).hexdigest(),
                    created_at=now, updated_at=now,
                )
            )  # fmt: skip
        package, _ = crypto.seal(b"PK-Paket", old_store)
        storage.objects["archive/case-1.zip.enc"] = (package, "application/zip")
        session.add(
            CaseArchivalTransfer(
                id="c-1", case_id="case-1", status="released", encrypted=True,
                storage_object_key="archive/case-1.zip.enc", created_at=now, updated_at=now,
            )
        )  # fmt: skip
        session.add(
            ArchivalTransfer(
                id="t-plain", document_id="d-p", status="released", encrypted=False,
                storage_object_key="archive/plain.pdf", created_at=now, updated_at=now,
            )
        )  # fmt: skip
        client_key, _ = crypto.seal(b"-----BEGIN PRIVATE KEY-----", old_store)
        session.add(PreservationConfig(id=1, client_key_encrypted=client_key))
        await session.commit()

    store = EnvKeyStore(LEGACY_KEY, keys={"k2": NEW_KEY}, current_key_id="k2")
    storage.broken.add("archive/doc-1.pdf.enc")
    async with session_factory() as session:
        before = await key_rotation.status(session, store)
        assert before["copies_per_key"] == {"legacy": 4} and before["client_key"] == "legacy"
        assert before["to_rewrap"] == 5

        first = await key_rotation.rewrap(session, store, storage, limit=2, after=None)
        assert first["client_key"] == "rewrapped"
        assert (first["rewrapped"], first["failed"], first["more"]) == (1, 1, True)
        second = await key_rotation.rewrap(session, store, storage, limit=10, after=first["last"])
        assert (second["rewrapped"], second["failed"], second["more"]) == (2, 0, False)

        after = await key_rotation.status(session, store)
    # The unreachable copy is still on the former key; everything else moved.
    assert after["copies_per_key"] == {"k2": 3, "legacy": 1} and after["client_key"] == "k2"
    for key in ("archive/doc-0.pdf.enc", "archive/doc-2.pdf.enc", "archive/case-1.zip.enc"):
        blob, content_type = storage.objects[key]
        assert crypto.open_(blob, store) and content_type in ("application/pdf", "application/zip")
    async with session_factory() as session:
        moved = await session.get(ArchivalTransfer, "t-0")
        assert moved.encryption_key_id == "k2"
        assert (
            moved.checksum_sha256
            == hashlib.sha256(storage.objects[moved.storage_object_key][0]).hexdigest()
        )
        config = await session.get(PreservationConfig, 1)
        assert crypto.open_(config.client_key_encrypted, store).startswith(b"-----BEGIN")
