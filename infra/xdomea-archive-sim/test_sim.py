"""The archive simulator (P105-S15): offer, transfer and Abgabe answered in
3.1.0 and 4.0.0, by the rules, through the exchange folder.

Run with the dms-xdomea environment:
`cd libs/dms-xdomea && uv run pytest ../../infra/xdomea-archive-sim/test_sim.py`."""

import io
import sys
import zipfile
from pathlib import Path

import pytest
from dms_xdomea import read_reply
from dms_xdomea.messages import (
    CODES,
    Envelope,
    FileVersion,
    Party,
    Sgo,
    abgabe,
    anbieteverzeichnis,
    aussonderung,
    context_vorgang,
    deterministic_uuid,
    empfangsbestaetigung,
    package_filename,
)

sys.path.insert(0, str(Path(__file__).parent))
import sim  # noqa: E402

PROCESS = "0b6f3d2e-9c41-4a77-8d0e-5e2f1a3b4c5d"
VERSIONS = ("3.1.0", "4.0.0")


def env(version):
    return Envelope(
        version=version,
        process_id=PROCESS,
        sender=Party("Stadt Musterstadt"),
        recipient=Party("Stadtarchiv"),
    )


def doc(name, with_files):
    uuid = deterministic_uuid("doc", name)
    return Sgo(
        kind="Dokument",
        uuid=uuid,
        betreff=name,
        versions=[FileVersion("1", package_filename(uuid, 1, "text/plain"))] if with_files else [],
    )


def objects(version, with_files=False):
    akte = Sgo(kind="Akte", uuid=deterministic_uuid("folder", "a"), betreff="Bauakte Parkstraße")
    vernichten = Sgo(kind="Akte", uuid=deterministic_uuid("folder", "v"), betreff="V: Kopien")
    fehler = Sgo(kind="Akte", uuid=deterministic_uuid("folder", "f"), betreff="FEHLER: Alt")
    single = doc("Einzelstück", with_files)
    top = (
        [context_vorgang(deterministic_uuid("folder", "ablage"), "Ablage", [single])]
        if version == "4.0.0"
        else [single]
    )
    return [akte, vernichten, fehler, *top], single.uuid


@pytest.fixture
def archive(tmp_path):
    rules = sim.Rules.load(Path(__file__).parent / "rules.json")
    return sim.Archive(tmp_path / "austausch", tmp_path / "archiv", rules, "Testarchiv")


def answers(archive):
    found = {}
    for path in archive.inbox.iterdir():
        reply = read_reply(path.read_bytes())
        found[reply.header.code] = reply
    for path in archive.inbox.iterdir():
        path.unlink()
    return found


@pytest.mark.parametrize("version", VERSIONS)
def test_offer_is_evaluated_by_the_rules(archive, version):
    offer_env = env(version)
    tree, single = objects(version)
    (archive.outbox / f"{offer_env.message_id}_{CODES['0501']}.xml").write_bytes(
        anbieteverzeichnis(offer_env, tree)
    )
    assert archive.poll() == 1
    found = answers(archive)
    assert set(found) == {"0504", "0502"}
    evaluations = found["0502"].evaluations
    assert evaluations[deterministic_uuid("folder", "a")] == "A"
    assert evaluations[deterministic_uuid("folder", "v")] == "V"
    assert evaluations[single] == "A"
    # The 4.0.0 context Vorgang is not offered and so not evaluated.
    assert deterministic_uuid("folder", "ablage") not in evaluations
    assert found["0502"].header.process_id == PROCESS
    assert found["0502"].version == version
    if version == "4.0.0":
        assert found["0502"].header.origin_id == offer_env.message_id
    assert list(archive.done.iterdir())


@pytest.mark.parametrize("version", VERSIONS)
def test_transfer_gets_signatures_and_failures(archive, version):
    transfer_env = env(version)
    tree, single = objects(version, with_files=True)
    name = f"{transfer_env.message_id}_{CODES['0503']}"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr(f"{name}.xml", aussonderung(transfer_env, tree))
    (archive.outbox / f"{name}.zip").write_bytes(buffer.getvalue())
    archive.poll()
    found = answers(archive)
    assert set(found) == {"0507", "0506"}
    outcomes = {o.uuid: o for o in found["0506"].outcomes}
    assert outcomes[deterministic_uuid("folder", "a")].archivkennung.startswith("SIM-")
    assert not outcomes[deterministic_uuid("folder", "f")].ok
    assert outcomes[deterministic_uuid("folder", "f")].errors == ["Format nicht lesbar"]
    assert outcomes[single].ok
    assert (archive.store / PROCESS / f"{name}.zip").is_file()


@pytest.mark.parametrize("version", VERSIONS)
def test_abgabe_is_confirmed(archive, version):
    abgabe_env = env(version)
    document = doc("Bescheid", True)
    (archive.outbox / f"{abgabe_env.message_id}_{CODES['0401']}.xml").write_bytes(
        abgabe(abgabe_env, [document])
    )
    archive.poll()
    found = answers(archive)
    assert set(found) == {"0403", "0402"}
    assert [o.uuid for o in found["0402"].outcomes] == [document.uuid]
    assert found["0402"].outcomes[0].ok


def test_receipts_are_filed_and_rubbish_is_refused(archive):
    receipt_env = env("4.0.0")
    (archive.outbox / "a_0505.xml").write_bytes(
        empfangsbestaetigung(receipt_env, "0505", receipt_env.message_id)
    )
    (archive.outbox / "b_kaputt.xml").write_bytes(b"<kein xdomea/>")
    archive.poll()
    assert not list(archive.inbox.iterdir())
    assert (archive.done / "a_0505.xml").is_file()
    assert (archive.failed / "b_kaputt.xml").is_file()
    assert (archive.failed / "b_kaputt.xml.grund.txt").read_text()
