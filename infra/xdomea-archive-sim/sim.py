"""Test archive for OG Doc's xdomea Aussonderung and Abgabe (P105-S15,
ADR 0285 Decision 8). A test setup only, never part of an installation.

It watches the exchange folder OG Doc writes to and answers in the version of
the incoming message:

- 0501 (offer)     -> 0504 (receipt) and 0502 (evaluation by `rules.json`);
- 0503 (transfer)  -> 0507 (receipt) and 0506 (import result, Archivkennung
                      `SIM-<n>`, failures by `rules.json`);
- 0401 (Abgabe)    -> 0403 (receipt) and 0402 (import result);
- receipts OG Doc sends (0505) are only filed.

Folders (below `SIM_EXCHANGE_DIR`, shared with archival-service):
`ausgang/` is read; processed files move to `ausgang/abgeholt/`, unreadable
ones to `ausgang/abgeholt/fehler/` with a `.grund.txt`. Answers go to
`eingang/`. Received packages are kept in `SIM_ARCHIVE_DIR`.

`python sim.py --once` handles what is there and exits (tests, CLI use)."""

from __future__ import annotations

import io
import json
import logging
import os
import re
import shutil
import sys
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import dms_xdomea
from dms_xdomea import messages as xm

log = logging.getLogger("xdomea-archive-sim")

ANSWERS = {"0501": ("0504", "0502"), "0503": ("0507", "0506"), "0401": ("0403", "0402")}


@dataclass
class Rules:
    default: str = "A"
    rules: list[dict] = field(default_factory=list)
    fail: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> Rules:
        if not path.is_file():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            default=data.get("default", "A"),
            rules=data.get("rules", []),
            fail=data.get("fail", []),
        )

    @staticmethod
    def _value(record: dms_xdomea.Record, name: str) -> str:
        if name == "title":
            return record.betreff or ""
        if name == "kennzeichen":
            return record.kennzeichen or ""
        if name == "typ":
            return record.metadata.get("Typ", "")
        return record.metadata.get(name, "")

    def evaluate(self, record: dms_xdomea.Record) -> str:
        for rule in self.rules:
            if re.search(rule["pattern"], self._value(record, rule.get("field", "title"))):
                return rule["art"]
        return self.default

    def failure(self, record: dms_xdomea.Record) -> str | None:
        for rule in self.fail:
            if re.search(rule["pattern"], self._value(record, rule.get("field", "title"))):
                return rule.get("error", "Nicht übernommen")
        return None


def offered(records: list[dms_xdomea.Record]) -> list[dms_xdomea.Record]:
    """The objects actually offered or handed over: the top level, and for a
    4.0.0 context container (`Kontextobjekt` 1) the objects inside it."""
    result: list[dms_xdomea.Record] = []
    for record in records:
        if record.metadata.get("Kontextobjekt") in ("1", "true"):
            result += offered(record.children)
        elif record.uuid:
            result.append(record)
    return result


class Archive:
    def __init__(self, exchange: Path, store: Path, rules: Rules, name: str):
        self.outbox = exchange / "ausgang"
        self.done = self.outbox / "abgeholt"
        self.failed = self.done / "fehler"
        self.inbox = exchange / "eingang"
        self.store = store
        self.rules = rules
        self.name = name
        for path in (self.outbox, self.done, self.failed, self.inbox, self.store):
            path.mkdir(parents=True, exist_ok=True)
        self.counter_file = self.store / ".archivkennung"

    def _next_signature(self) -> str:
        current = int(self.counter_file.read_text()) if self.counter_file.is_file() else 0
        current += 1
        self.counter_file.write_text(str(current))
        return f"SIM-{current}"

    @staticmethod
    def _xml(data: bytes) -> bytes:
        if data[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(data)) as bundle:
                name = dms_xdomea.find_message(bundle.namelist(), bundle.read)
                if name is None:
                    raise ValueError("Keine xdomea-Nachricht im Paket")
                return bundle.read(name)
        return data

    def _write(self, envelope: xm.Envelope, code: str, xml: bytes) -> None:
        name = f"{envelope.message_id}_{xm.CODES[code]}.xml"
        temp = self.inbox / f".{name}.tmp"
        temp.write_bytes(xml)
        temp.replace(self.inbox / name)
        log.info("Antwort %s geschrieben: %s", code, name)

    def handle(self, path: Path) -> list[str]:
        """Answers one message; returns the codes written."""
        data = path.read_bytes()
        xml = self._xml(data)
        root = dms_xdomea.parse_untrusted(xml)
        dms_xdomea.validate(root)
        header = dms_xdomea.read_header(root)
        code = header.code
        if code not in ANSWERS:
            log.info("%s (%s) abgelegt, keine Antwort nötig", path.name, code)
            return []
        message = dms_xdomea.read_message(root)
        version = message.version if message.version in xm.BUILD_VERSIONS else "3.1.0"
        objects = offered(message.records)
        if code in ("0503", "0401"):
            (self.store / (header.process_id or "ohne-prozess")).mkdir(exist_ok=True)
            shutil.copy2(path, self.store / (header.process_id or "ohne-prozess") / path.name)

        def envelope() -> xm.Envelope:
            return xm.Envelope(
                version=version,
                process_id=header.process_id or "",
                sender=xm.Party(self.name),
                recipient=xm.Party(header.sender or "OG Doc"),
                product="Archiv-Simulator",
                vendor="OG Doc Test",
            )

        receipt_code, answer_code = ANSWERS[code]
        origin = header.message_id
        receipt_env = envelope()
        self._write(
            receipt_env, receipt_code, xm.empfangsbestaetigung(receipt_env, receipt_code, origin)
        )
        answer_env = envelope()
        if code == "0501":
            evaluations = {r.uuid: self.rules.evaluate(r) for r in objects}
            answer = xm.bewertungsverzeichnis(answer_env, origin, evaluations)
            log.info("Bewertung: %s", evaluations)
        else:
            results = []
            for record in objects:
                error = self.rules.failure(record)
                signature = None
                if error is None and code == "0503":
                    signature = self._next_signature()
                results.append(
                    xm.ItemResult(record.uuid, error is None, [error] if error else [], signature)
                )
            answer = xm.importbestaetigung(answer_env, answer_code, origin, results)
        self._write(answer_env, answer_code, answer)
        return [receipt_code, answer_code]

    def poll(self) -> int:
        handled = 0
        files = sorted(
            (
                p
                for p in self.outbox.iterdir()
                if p.is_file()
                and not p.name.startswith(".")
                and p.suffix.lower() in (".xml", ".zip")
            ),
            key=lambda p: (p.stat().st_mtime, p.name),
        )
        for path in files:
            try:
                self.handle(path)
                path.replace(self.done / path.name)
                handled += 1
            except Exception as exc:  # noqa: BLE001 - every file gets a verdict
                log.warning("%s abgelehnt: %s", path.name, exc)
                path.replace(self.failed / path.name)
                (self.failed / f"{path.name}.grund.txt").write_text(str(exc), encoding="utf-8")
        return handled


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    archive = Archive(
        Path(os.environ.get("SIM_EXCHANGE_DIR", "/srv/xdomea-austausch")),
        Path(os.environ.get("SIM_ARCHIVE_DIR", "/var/lib/xdomea-archive-sim")),
        Rules.load(Path(os.environ.get("SIM_RULES", "/app/rules.json"))),
        os.environ.get("SIM_NAME", "Testarchiv (Simulator)"),
    )
    if "--once" in argv:
        log.info("%d Nachricht(en) beantwortet", archive.poll())
        return 0
    interval = float(os.environ.get("SIM_INTERVAL_SECONDS", "5"))
    log.info("Archiv-Simulator beobachtet %s alle %.0f s", archive.outbox, interval)
    while True:
        archive.poll()
        time.sleep(interval)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
