"""Contacts re-index documents (P108-S5, ADR 0292)."""

from dms_eventbus_client import Event
from search_service import choice_text, consumer


def _event(event_type, subject, **payload):
    return Event(
        event_type=event_type, service_name="contact-service", subject=subject, payload=payload
    ).to_bytes()


async def test_links_and_changes_reindex_their_documents(monkeypatch):
    reindexed = []

    async def fake_reindex(document_id, **_):
        reindexed.append(document_id)

    async def targets(contact_id):
        assert contact_id == "c1"
        return [
            {"target_kind": "document", "target_id": "d-7"},
            {"target_kind": "case", "target_id": "case-1"},
        ]

    monkeypatch.setattr(consumer, "reindex_document", fake_reindex)
    handler = consumer.make_contact_handler(
        session_factory=None,
        document_client=None,
        folder_client=None,
        ocr_client=None,
        rendering_client=None,
        targets=targets,
    )
    await handler(_event("contact.linked", "c1", target_kind="document", target_id="d-1"))
    await handler(_event("contact.unlinked", "c1", target_kind="folder", target_id="f-1"))
    await handler(_event("contact.updated", "c1", changed_fields=["family_name"]))
    await handler(_event("contact.created", "c2"))
    assert reindexed == ["d-1", "d-7"]


async def test_linked_and_attribute_contacts_are_searchable(monkeypatch):
    async def object_type(object_type_id):
        return {"attributes": [{"name": "Antragsteller", "type": "contact"}]}

    async def names(ids):
        return ["Erika Mustermann"] if ids == ["c1"] else []

    async def linked(document_id):
        return ["Stadt Musterstadt"]

    monkeypatch.setattr(choice_text, "_object_type", object_type)
    monkeypatch.setattr(choice_text, "_contact_names", names)
    monkeypatch.setattr(choice_text, "_linked_names", linked)
    text = await choice_text.attribute_text(7, {"Antragsteller": "c1"}, "d-1")
    assert text == "Stadt Musterstadt Erika Mustermann"
