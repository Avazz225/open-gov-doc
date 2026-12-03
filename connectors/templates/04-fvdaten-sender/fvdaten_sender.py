"""Template: a Fachverfahren sending xdomea FVDaten to OG Doc (P105-S38).

Builds an xdomea 4.0.0 message - SGOErstellen (0604) for a new Akte, or
SGOAblegen (0605) for a document with its file - sends it, and reads OG Doc's
import confirmation (0630): the new object's DMS id, success, error codes.

Two ways in, as set up under „Fachverfahren-Anbindungen“ → „xdomea FVDaten“:

- exchange folder: the message goes to `<folder>/eingang/`, a document's file
  to `<folder>/<Ablageort>/`; the answer appears as
  `<folder>/ausgang/<nachrichtenUUID>_0630.xml`;
- HTTP: POST to `/api/integration-service/xdomea/fvdaten` with the
  Anbindung's token (XML, or a ZIP with the file); the answer is the response.

    python fvdaten_sender.py --austauschordner /srv/fvdaten/bauamt \\
        --eltern <DMS-ID> --fv-id BA-2026-0815 --betreff "Bauantrag Musterweg 1" \\
        [--datei antrag.pdf]
    python fvdaten_sender.py --http --eltern <DMS-ID> --fv-id … --betreff … [--datei …]

(--http reads OGDOC_URL, OGDOC_CLIENT_ID, OGDOC_CLIENT_SECRET.) Standard
library only, httpx for --http."""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import sys
import time
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree as ET

NS = "urn:xoev-de:xdomea:schema:4.0.0"
MESSAGE_TYPES = {"0604": "FVDaten.SGOErstellen.0604", "0605": "FVDaten.SGOAblegen.0605"}
ITEM = {"0604": "SchriftgutobjektZumErstellen", "0605": "SchriftgutobjektZumAblegen"}

ET.register_namespace("xdomea", NS)


def q(name: str) -> str:
    return f"{{{NS}}}{name}"


def sub(parent, name: str, text: str | None = None, *, qualified: bool = True):
    el = ET.SubElement(parent, q(name) if qualified else name)
    if text is not None:
        el.text = text
    return el


def code(parent, name: str, list_uri: str, version: str, value: str, *, qualified=True):
    el = sub(parent, name, qualified=qualified)
    el.set("listURI", list_uri)
    el.set("listVersionID", version)
    sub(el, "code", value, qualified=False)
    return el


def build_message(
    *,
    message_code: str,
    fv_object_id: str,
    parent_id: str | None,
    betreff: str,
    kennzeichen: str | None = None,
    package_file: str | None = None,
    original_name: str | None = None,
    ablageort: str | None = None,
    sender: str = "Fachverfahren",
    recipient: str = "OG Doc",
) -> tuple[str, bytes]:
    """The message and its `nachrichtenUUID`. 0604 creates an Akte; 0605
    files a document whose file is `package_file` (named `<UUID>_<name>`,
    as xdomea wants) at `ablageort`."""
    message_id = str(uuid.uuid4())
    root = ET.Element(q(MESSAGE_TYPES[message_code]))
    for key, value in (
        ("produkt", "Fachverfahren-Vorlage"),
        ("produkthersteller", "Fachverfahren-Vorlage"),
        ("standard", "xdomea"),
        ("version", "4.0.0"),
    ):
        root.set(key, value)
    kopf = sub(root, "nachrichtenkopf")
    ident = sub(kopf, "identifikation.nachricht")
    sub(ident, "nachrichtenUUID", message_id, qualified=False)
    code(
        ident,
        "nachrichtentyp",
        "urn:xoev-de:xdomea:codeliste:nachrichtentyp",
        "3.0",
        message_code,
        qualified=False,
    )
    now = datetime.now(UTC)
    sub(
        ident,
        "erstellungszeitpunkt",
        now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z",
        qualified=False,
    )
    for role, name in (("leser", recipient), ("autor", sender)):
        sub(sub(sub(kopf, role), "NameInstitution"), "Name", name)
    sub(kopf, "ProzessID", str(uuid.uuid4()))
    sub(root, "Empfangsbestaetigung", "0")
    sub(root, "Importbestaetigung", "1")
    sub(root, "Erstellerkennung", "fachverfahren-vorlage")
    sub(root, "Stapel", "0")
    item = sub(root, ITEM[message_code])
    sub(item, "FachverfahrenObjektID", fv_object_id)
    if parent_id:
        sub(item, "IDUebergeordnetesSchriftgutobjektDMS", parent_id)
    sgo = sub(item, "Schriftgutobjekt")
    if message_code == "0604":
        record = sub(sgo, "Akte")
    else:
        record = sub(sub(sgo, "DokumentOderDokumentMitSchriftstueck"), "Dokument")
    sub(sub(record, "Identifikation"), "xdomeaUUID", str(uuid.uuid4()))
    meta = sub(record, "AllgemeineMetadaten")
    sub(meta, "Betreff", betreff)
    if kennzeichen:
        sub(meta, "Kennzeichen", kennzeichen)
    if message_code == "0605" and package_file:
        version = sub(record, "Version")
        sub(version, "Nummer", "1")
        fmt = sub(version, "Format")
        code(fmt, "Name", "urn:xoev-de:xdomea:codeliste:dateiformat", "1.0", "100")
        sub(fmt, "Version", "1")
        primary = sub(fmt, "Primaerdokument")
        sub(primary, "Dateiname", package_file)
        if original_name:
            sub(primary, "DateinameOriginal", original_name)
    if message_code == "0605" and ablageort:
        sub(item, "Ablageort", ablageort)
    return message_id, ET.tostring(root, xml_declaration=True, encoding="UTF-8")


def read_answer(xml: bytes) -> dict:
    """The import confirmation in short: general code, and per object its DMS
    id, success, codes and parameters."""
    root = ET.fromstring(xml)
    general = root.find(f".//{q('ErfolgOderMisserfolg')}/{q('Rueckmeldung')}")
    general_code = general.findtext(".//code") if general is not None else None
    objects = []
    for param in root.iter(q("Rueckgabeparameter")):
        objects.append(
            {
                "dms_id": param.findtext(q("IDSchriftgutobjektDMS")),
                "erfolgreich": param.findtext(q("Erfolgreich")) == "1",
                "parameter": {
                    f.findtext(q("Name")): f.findtext(q("Wert"))
                    for f in param.iter(q("AllgemeinerRueckgabeparameter"))
                },
                "codes": [c.text for c in param.iter("code")],
                "hinweis": param.findtext(f".//{q('SonstigeFehlermeldung')}"),
            }
        )
    return {"allgemein": general_code, "objekte": objects}


def send_folder(folder: Path, message_id: str, xml: bytes, timeout: float) -> bytes:
    inbox = folder / "eingang"
    temporary = inbox / f".{message_id}.part"
    temporary.write_bytes(xml)
    temporary.rename(inbox / f"{message_id}.xml")  # complete files only
    answer = folder / "ausgang" / f"{message_id}_0630.xml"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if answer.exists():
            return answer.read_bytes()
        time.sleep(1)
    raise TimeoutError(f"Keine Antwort nach {timeout:g} s in {answer}")


def send_http(xml: bytes, files: dict[str, bytes]) -> bytes:
    import httpx

    env = os.environ
    base = env["OGDOC_URL"].rstrip("/")
    with httpx.Client(timeout=120.0) as http:
        login = http.post(
            f"{base}/api/auth-service/login",
            json={"username": env["OGDOC_CLIENT_ID"], "password": env["OGDOC_CLIENT_SECRET"]},
        )
        login.raise_for_status()
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        if files:
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as archive:
                archive.writestr("nachricht.xml", xml)
                for name, data in files.items():
                    archive.writestr(name, data)
            body, content_type = buffer.getvalue(), "application/zip"
        else:
            body, content_type = xml, "application/xml"
        response = http.post(
            f"{base}/api/integration-service/xdomea/fvdaten",
            content=body,
            headers={**headers, "content-type": content_type},
        )
        if response.status_code not in (200, 400, 409):
            response.raise_for_status()
        return response.content


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    way = parser.add_mutually_exclusive_group(required=True)
    way.add_argument("--austauschordner", type=Path)
    way.add_argument("--http", action="store_true")
    parser.add_argument("--eltern", help="DMS-ID des übergeordneten Ordners")
    parser.add_argument("--fv-id", required=True, help="ID des Objekts im Fachverfahren")
    parser.add_argument("--betreff", required=True)
    parser.add_argument("--kennzeichen")
    parser.add_argument(
        "--datei", type=Path, help="mit Datei: SGOAblegen (0605) statt SGOErstellen"
    )
    parser.add_argument("--warten", type=float, default=60.0, help="Sekunden auf die Antwort")
    args = parser.parse_args(argv)

    files: dict[str, bytes] = {}
    package_file = ablageort = None
    message_code = "0604"
    if args.datei:
        message_code = "0605"
        package_file = f"{uuid.uuid4()}_{args.datei.name}"
        ablageort = f"lieferung-{uuid.uuid4().hex[:8]}"
        files[f"{ablageort}/{package_file}"] = args.datei.read_bytes()
    message_id, xml = build_message(
        message_code=message_code,
        fv_object_id=args.fv_id,
        parent_id=args.eltern,
        betreff=args.betreff,
        kennzeichen=args.kennzeichen,
        package_file=package_file,
        original_name=args.datei.name if args.datei else None,
        ablageort=ablageort,
    )
    if args.http:
        answer = send_http(xml, files)
    else:
        for name, data in files.items():
            target = args.austauschordner / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        answer = send_folder(args.austauschordner, message_id, xml, args.warten)
        for name in files:
            shutil.rmtree(args.austauschordner / name.split("/", 1)[0], ignore_errors=True)
    result = {"nachricht": message_code, "nachrichtenUUID": message_id, **read_answer(answer)}
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0 if result["objekte"] and all(o["erfolgreich"] for o in result["objekte"]) else 1


if __name__ == "__main__":
    sys.exit(main())
