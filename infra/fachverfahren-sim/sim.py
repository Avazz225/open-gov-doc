"""Simulated Fachverfahren for testing OG Doc's integration surface (P105-S38,
ADR 0287 Decision 8). A test setup only, never part of an installation.

It is the receiving end of what OG Doc sends to a Fachverfahren:

- `POST /webhooks`: webhooks, signature checked per Standard Webhooks with
  the secrets it knows; recorded either way (with the check's result);
- `POST /uebergabe`: hand-overs („An Fachverfahren übergeben“, HTTP target):
  signature checked, metadata and files stored, answered with an
  acknowledgement `{"status": "acknowledged", "reference": "FV-SIM-<n>"}`;
- `POST /geheimnisse`: `{"secret": "whsec_…"}` adds a secret (the one OG Doc
  shows once when a subscription or target is created);
- `GET /eingang`: what arrived (counts and the latest entries), `GET /healthz`.

And the sending end: the connector templates are in `/app/templates`, so
`docker compose exec fachverfahren-sim python /app/templates/04-fvdaten-sender/
fvdaten_sender.py --austauschordner /srv/fvdaten/<path> …` sends FVDaten
through the shared exchange folder. Received data lives in `SIM_DATA_DIR`."""

from __future__ import annotations

import email
import email.policy
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, "/app/templates/01-fachverfahren-client")
from webhook_receiver import verify  # noqa: E402

DATA = Path(os.environ.get("SIM_DATA_DIR", "/var/lib/fachverfahren-sim"))
LOCK = threading.Lock()


def secrets() -> list[str]:
    known = [s for s in os.environ.get("SIM_SECRETS", "").split(",") if s]
    path = DATA / "geheimnisse.json"
    if path.exists():
        known += json.loads(path.read_text())
    return known


def signed(headers: dict[str, str], body: bytes) -> bool:
    return any(verify(secret, headers, body) for secret in secrets())


def append(name: str, entry: dict) -> None:
    with LOCK:
        with (DATA / name).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def read(name: str) -> list[dict]:
    path = DATA / name
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


class Handler(BaseHTTPRequestHandler):
    def _json(self, status: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        if self.path == "/healthz":
            return self._json(200, {"status": "ok"})
        if self.path == "/eingang":
            webhooks, handovers = read("webhooks.jsonl"), read("uebergaben.jsonl")
            return self._json(
                200,
                {
                    "webhooks": len(webhooks),
                    "webhooks_gueltig": sum(1 for w in webhooks if w["signatur_gueltig"]),
                    "uebergaben": len(handovers),
                    "letzte_webhooks": webhooks[-10:],
                    "letzte_uebergaben": handovers[-5:],
                },
            )
        self._json(404, {"detail": "unbekannt"})

    def do_POST(self) -> None:  # noqa: N802
        body = self.rfile.read(int(self.headers.get("content-length", 0)))
        headers = {k.lower(): v for k, v in self.headers.items()}
        if self.path == "/geheimnisse":
            secret = json.loads(body)["secret"]
            path = DATA / "geheimnisse.json"
            with LOCK:
                known = json.loads(path.read_text()) if path.exists() else []
                if secret not in known:
                    path.write_text(json.dumps([*known, secret]))
            return self._json(201, {"anzahl": len(secrets())})
        if self.path == "/webhooks":
            ok = signed(headers, body)
            event = json.loads(body) if body else {}
            append(
                "webhooks.jsonl",
                {
                    "id": headers.get("webhook-id"),
                    "typ": event.get("type"),
                    "daten": event.get("data"),
                    "signatur_gueltig": ok,
                    "empfangen": time.time(),
                },
            )
            self.send_response(204 if ok else 401)
            self.end_headers()
            return None
        if self.path == "/uebergabe":
            ok = signed(headers, body)
            message = email.message_from_bytes(
                b"content-type: " + headers.get("content-type", "").encode() + b"\r\n\r\n" + body,
                policy=email.policy.HTTP,
            )
            transfer = headers.get("x-og-doc-transfer", f"unbekannt-{time.time_ns()}")
            folder = DATA / "uebergaben" / transfer
            folder.mkdir(parents=True, exist_ok=True)
            manifest, files = {}, []
            for part in message.iter_parts():
                name = part.get_param("name", header="content-disposition")
                content = part.get_payload(decode=True) or b""
                if name == "metadata":
                    manifest = json.loads(content)
                    (folder / "metadata.json").write_bytes(content)
                else:
                    filename = Path(part.get_filename() or name).name
                    (folder / filename).write_bytes(content)
                    files.append({"feld": name, "datei": filename, "bytes": len(content)})
            number = len(read("uebergaben.jsonl")) + 1
            reference = f"FV-SIM-{number}"
            append(
                "uebergaben.jsonl",
                {
                    "transfer": transfer,
                    "signatur_gueltig": ok,
                    "dokumente": [d.get("id") for d in manifest.get("documents", [])],
                    "dateien": files,
                    "vermerk": manifest.get("responsibility_note"),
                    "zeichen": reference if ok else None,
                },
            )
            if not ok:
                return self._json(401, {"detail": "Signatur ungültig"})
            return self._json(200, {"status": "acknowledged", "reference": reference})
        self._json(404, {"detail": "unbekannt"})

    def log_message(self, *_args) -> None:
        pass


def main() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    port = int(os.environ.get("SIM_PORT", "8080"))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
