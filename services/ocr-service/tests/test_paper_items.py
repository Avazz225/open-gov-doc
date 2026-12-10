"""A paper item (P108-S6, ADR 0292) is created without a version: the
`document.created` event says `medium: paper` and no OCR runs."""

from dms_eventbus_client import Event
from ocr_service.consumer import make_handler


async def test_a_paper_item_gets_no_ocr():
    # Every collaborator is None: touching one would raise.
    handler = make_handler(
        session_factory=None,
        document_client=None,
        storage=None,
        publish_event=None,
        max_attempts=3,
        workflow_client=None,
        review_process_definition_id=None,
    )
    event = Event(
        event_type="document.created",
        service_name="document-service",
        subject="doc-paper",
        payload={"title": "Bauakte", "medium": "paper"},
    )
    await handler(event.to_bytes())
