import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from dms_db_base import build_engine, make_session_factory
from sqlalchemy import text

DSN = os.environ.get(
    "TEST_POSTGRES_DSN",
    "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms",
)
# The app's settings read DMS_POSTGRES_DSN: point them at the same database
# as the fixtures (PROGRESS.md "Tooling & Testing").
os.environ["DMS_POSTGRES_DSN"] = DSN
# Tests drive matching and delivery themselves; the running stack's durable
# consumers stay untouched and no background tick races a test.
os.environ["DMS_WEBHOOK_CONSUMER_ENABLED"] = "false"
os.environ["DMS_DELIVERY_POLL_INITIAL_DELAY_SECONDS"] = "3600"
os.environ["DMS_INTEGRATION_SECRETS_KEY"] = "u7Qz0m8dJ0X8pG8m2Y0rO1d5mJ6l2a0vX7c3QhK9b2E="
# The test receiver listens on loopback.
os.environ["DMS_INTEGRATION_ALLOWED_NETWORKS"] = '["127.0.0.0/8"]'
# FVDaten folder intake is driven by the tests (P105-S36).
os.environ["DMS_FVDATEN_POLL_ENABLED"] = "false"

from integration_service.models import Base  # noqa: E402


@pytest.fixture(autouse=True)
async def _clean_tables():
    eng = build_engine(DSN)
    async with eng.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS integration"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("TRUNCATE integration.webhook_subscription CASCADE"))
        await conn.execute(
            text("TRUNCATE integration.handover_target, integration.handover_transfer CASCADE")
        )
        await conn.execute(
            text(
                "TRUNCATE integration.fvdaten_connection, integration.fvdaten_message,"
                " integration.fvdaten_object CASCADE"
            )
        )
    await eng.dispose()
    yield


@pytest.fixture
async def session_factory():
    eng = build_engine(DSN)
    yield make_session_factory(eng)
    await eng.dispose()


class Receiver:
    """A webhook receiver on loopback: records requests, answers with the
    next status from `statuses` (the last one repeats)."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.statuses: list[int] = [200]
        # Optional JSON answer (P105-S35: a hand-over acknowledgement).
        self.answer: bytes = b"ok"
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - http.server API
                length = int(self.headers.get("content-length", 0))
                body = self.rfile.read(length)
                receiver.requests.append(
                    {"headers": {k.lower(): v for k, v in self.headers.items()}, "body": body}
                )
                status = (
                    receiver.statuses.pop(0) if len(receiver.statuses) > 1 else receiver.statuses[0]
                )
                self.send_response(status)
                if receiver.answer != b"ok":
                    self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(receiver.answer)

            def log_message(self, *_args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/hook"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()


@pytest.fixture
def receiver():
    r = Receiver()
    yield r
    r.close()
