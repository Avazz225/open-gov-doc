"""P105-S56 (first real install, kind): workflow-service refuses writes
without a licence (demo mode); ocr-service used to crash in a loop on every
fresh installation. Now it starts without the review definition, registers it
later, and the consumer picks it up without a restart."""

import asyncio

import httpx
import pytest
from ocr_service import main
from ocr_service.consumer import make_handler


def _status_error(code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "http://workflow/process-definitions")
    response = httpx.Response(code, request=request, text="Demo-Modus aktiv")
    return httpx.HTTPStatusError("refused", request=request, response=response)


class FakeWorkflow:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    async def ensure_process_definition(self, *, name, bpmn_xml):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture
def fake_state(monkeypatch):
    async def granted():
        return None

    monkeypatch.setattr(main, "_ensure_review_workflow_permission", granted)
    saved = dict(main.app.state._state)
    yield main.app.state
    main.app.state._state.clear()
    main.app.state._state.update(saved)


async def test_a_read_only_workflow_service_starts_without_the_definition(fake_state):
    fake_state.workflow_client = FakeWorkflow([_status_error(403)])
    assert await main._bootstrap_review_workflow() is None
    assert fake_state.workflow_client.calls == 1  # no eight retries for a refusal


async def test_other_errors_still_fail_after_the_retries(fake_state, monkeypatch):
    async def no_wait(attempt):
        return None

    monkeypatch.setattr(main, "_bootstrap_backoff", no_wait)
    fake_state.workflow_client = FakeWorkflow([_status_error(500)] * 8)
    with pytest.raises(httpx.HTTPStatusError):
        await main._bootstrap_review_workflow()
    assert fake_state.workflow_client.calls == 8


async def test_the_retry_loop_registers_it_once_writes_are_allowed(fake_state):
    fake_state.ocr_review_definition_id = None
    fake_state.workflow_client = FakeWorkflow([_status_error(403), 42])
    await asyncio.wait_for(main._review_workflow_retry_loop(0.01), timeout=2)
    assert fake_state.ocr_review_definition_id == 42


async def test_the_consumer_reads_the_definition_per_event(monkeypatch):
    seen = []

    async def fake_process_version(document_id, version_number, **kwargs):
        seen.append(kwargs["review_process_definition_id"])

    monkeypatch.setattr("ocr_service.consumer.process_version", fake_process_version)
    current = {"id": None}
    handle = make_handler(
        session_factory=None, document_client=None, storage=None, publish_event=None,
        max_attempts=3, workflow_client=None,
        review_process_definition_id=lambda: current["id"],
    )  # fmt: skip
    event = (
        b'{"event_id":"e1","event_type":"document.created","subject":"d1","service_name":"t",'
        b'"occurred_at":"2026-12-04T00:00:00Z","payload":{}}'
    )
    await handle(event)
    current["id"] = 7
    await handle(event)
    assert seen == [None, 7]
