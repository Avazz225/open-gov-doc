"""Start-up against a permission-service that isn't answering yet (P105-S52):
folder-service retries registering its special folders instead of exiting."""

import httpx
import pytest
from folder_service import main


class Flaky:
    def __init__(self, failures: int, status: int | None = None) -> None:
        self.failures, self.status, self.calls = failures, status, 0

    async def create_resource_node(self, *, resource_id, parent_id):
        self.calls += 1
        if self.calls <= self.failures:
            if self.status is None:
                raise httpx.ConnectError("All connection attempts failed")
            request = httpx.Request("POST", "http://permission/resources")
            raise httpx.HTTPStatusError(
                "x", request=request, response=httpx.Response(self.status, request=request)
            )


async def _no_sleep(seconds):
    return None


async def test_retries_until_permission_service_answers(monkeypatch):
    monkeypatch.setattr(main.asyncio, "sleep", _no_sleep)
    client = Flaky(failures=3)
    await main._register_resource_at_startup(client, "inbox")
    assert client.calls == 4
    busy = Flaky(failures=2, status=503)
    await main._register_resource_at_startup(busy, "inbox")
    assert busy.calls == 3


async def test_gives_up_after_its_attempts_and_on_client_errors(monkeypatch):
    monkeypatch.setattr(main.asyncio, "sleep", _no_sleep)
    with pytest.raises(httpx.ConnectError):
        await main._register_resource_at_startup(Flaky(failures=99), "inbox", attempts=3)
    refused = Flaky(failures=1, status=400)
    with pytest.raises(httpx.HTTPStatusError):
        await main._register_resource_at_startup(refused, "inbox")
    assert refused.calls == 1
