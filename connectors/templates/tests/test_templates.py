"""Connector templates and the simulated Fachverfahren, offline (P105-S38).

The templates are meant to be copied by vendors, so they use no OG Doc code;
these tests hold them to OG Doc's own rules: the webhook check against the
Standard Webhooks reference vector and OG Doc's signer, the FVDaten messages
against the vendored xdomea schema and OG Doc's reader, the OData paging,
and the simulator's answers. Against the stack: scripts/connector-templates-check.sh.

    .venv/bin/python -m pytest connectors/templates/tests"""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(ROOT / "01-fachverfahren-client"))
receiver = _load("webhook_receiver", ROOT / "01-fachverfahren-client" / "webhook_receiver.py")
sender = _load("fvdaten_sender", ROOT / "04-fvdaten-sender" / "fvdaten_sender.py")
export = _load("odata_export", ROOT / "03-odata" / "odata_export.py")


def test_webhook_check_matches_the_reference_vector_and_og_doc():
    secret = "whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw"
    headers = {
        "webhook-id": "msg_p5jXN8AQM9LWM0D4loKWxJek",
        "webhook-timestamp": "1614265330",
        "webhook-signature": "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE=",
    }
    body = b'{"test": 2432232314}'
    assert receiver.verify(secret, headers, body, now=1614265330)
    assert not receiver.verify(secret, headers, body + b" ", now=1614265330)
    assert not receiver.verify(secret, headers, body, now=1614265330 + 3600)  # replay
    # OG Doc's own signer, with a rotation (two signatures).
    sys.path.insert(0, str(REPO / "services" / "integration-service" / "src"))
    from integration_service import signing

    old, new = signing.new_secret(), signing.new_secret()
    signed = signing.headers([new, old], "msg_1", 1_800_000_000, b"{}")
    assert receiver.verify(old, signed, b"{}", now=1_800_000_000)
    assert receiver.verify(new, signed, b"{}", now=1_800_000_000)


def test_fvdaten_messages_are_valid_xdomea_and_read_by_og_doc():
    from dms_xdomea import fvdaten as fv
    from dms_xdomea.schema import validate

    message_id, akte = sender.build_message(
        message_code="0604",
        fv_object_id="BA-1",
        parent_id="ordner-1",
        betreff="Bauantrag",
        kennzeichen="BA-1",
    )
    assert validate(akte) == "4.0.0"
    request = fv.read_request(akte)
    assert request.message_id == message_id and request.import_confirmation
    item = request.items[0]
    assert (item.fv_object_id, item.parent_dms_id, item.record.kind) == ("BA-1", "ordner-1", "akte")

    _, document = sender.build_message(
        message_code="0605",
        fv_object_id="D-1",
        parent_id="akte-1",
        betreff="Antrag",
        package_file="12345678-1234-1234-1234-123456789abc_antrag.pdf",
        original_name="antrag.pdf",
        ablageort="lieferung-1",
    )
    assert validate(document) == "4.0.0"
    item = fv.read_request(document).items[0]
    version, file_ref = fv.primary_file(item.record)
    assert item.ablageort == "lieferung-1" and file_ref.original_name == "antrag.pdf"

    answer = fv.build_import_confirmation(
        fv.read_request(document),
        [fv.FvResult(None, True, "dok-9", parameters=[fv.FvField("FachverfahrenObjektID", "D-1")])],
        sender=fv.FvParty("OG Doc"),
    )
    read = sender.read_answer(answer)
    assert read["allgemein"] == "0000000"
    assert read["objekte"][0]["dms_id"] == "dok-9" and read["objekte"][0]["erfolgreich"]
    assert read["objekte"][0]["parameter"] == {"FachverfahrenObjektID": "D-1"}


def test_odata_export_follows_next_links(monkeypatch):
    pages = {
        "/api/integration-service/odata/Akten": {
            "value": [{"Id": "a"}, {"Id": "b"}],
            "@odata.nextLink": "http://og/api/integration-service/odata/Akten?$skiptoken=x",
        },
        "/api/integration-service/odata/Akten?$skiptoken=x": {"value": [{"Id": "c"}]},
    }
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.url.raw_path.decode()
        seen.append((key, request.headers.get("prefer")))
        return httpx.Response(200, json=pages[key.replace("%24", "$")])

    real = httpx.Client
    monkeypatch.setattr(
        export.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    rows = list(export.rows("http://og", ("fv", "s"), "Akten", None))
    assert [r["Id"] for r in rows] == ["a", "b", "c"]
    assert seen[0][1] == "odata.maxpagesize=1000"


@pytest.fixture
def sim(tmp_path, monkeypatch):
    monkeypatch.setenv("SIM_DATA_DIR", str(tmp_path))
    module = _load("fachverfahren_sim", REPO / "infra" / "fachverfahren-sim" / "sim.py")
    module.DATA = tmp_path
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def test_simulator_checks_signatures_and_acknowledges_handovers(sim):
    sys.path.insert(0, str(REPO / "services" / "integration-service" / "src"))
    from integration_service import signing

    secret = signing.new_secret()
    assert httpx.post(f"{sim}/geheimnisse", json={"secret": secret}).status_code == 201
    body = json.dumps({"type": "document.created", "data": {"object_id": "d-1"}}).encode()
    now = int(time.time())
    good = httpx.post(
        f"{sim}/webhooks", content=body, headers=signing.headers([secret], "msg_1", now, body)
    )
    bad = httpx.post(
        f"{sim}/webhooks",
        content=body,
        headers={"webhook-id": "x", "webhook-timestamp": str(now), "webhook-signature": "v1,AAAA"},
    )
    assert (good.status_code, bad.status_code) == (204, 401)

    request = httpx.Request(
        "POST",
        f"{sim}/uebergabe",
        files=[
            (
                "metadata",
                ("metadata.json", json.dumps({"documents": [{"id": "d-1"}]}), "application/json"),
            ),
            ("file1", ("antrag.txt", b"Antrag", "text/plain")),
        ],
    )
    multipart = request.read()
    headers = {
        **signing.headers([secret], "hov_1", now, multipart),
        "content-type": request.headers["content-type"],
        "x-og-doc-transfer": "hov_1",
    }
    answer = httpx.post(f"{sim}/uebergabe", content=multipart, headers=headers)
    assert answer.json() == {"status": "acknowledged", "reference": "FV-SIM-1"}
    received = httpx.get(f"{sim}/eingang").json()
    assert (received["webhooks"], received["webhooks_gueltig"], received["uebergaben"]) == (2, 1, 1)
    assert received["letzte_uebergaben"][0]["dateien"] == [
        {"feld": "file1", "datei": "antrag.txt", "bytes": 6}
    ]
