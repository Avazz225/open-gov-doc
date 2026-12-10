"""Search text of value-list attributes (P108-S3, ADR 0292)."""

from search_service import choice_text

TYPE = {
    "attributes": [
        {"name": "Gemarkung", "type": "choice", "value_list": "Gemarkungen", "multiple": True},
        {"name": "Aktenzeichen", "type": "string"},
    ]
}


async def test_keys_and_labels_of_choice_values(monkeypatch):
    async def object_type(object_type_id):
        return TYPE

    async def labels(name):
        assert name == "Gemarkungen"
        return {"001": "Altstadt", "002": "Neustadt"}

    monkeypatch.setattr(choice_text, "_object_type", object_type)
    monkeypatch.setattr(choice_text, "_labels", labels)
    text = await choice_text.attribute_text(
        7, {"Gemarkung": ["001", "099"], "Aktenzeichen": "AZ-1"}
    )
    assert text == "001 Altstadt 099"
    assert await choice_text.attribute_text(None, {"Gemarkung": "001"}) == ""


async def test_an_unreachable_object_type_service_indexes_without_labels(monkeypatch):
    async def broken(object_type_id):
        raise RuntimeError("down")

    monkeypatch.setattr(choice_text, "_object_type", broken)
    assert await choice_text.attribute_text(7, {"Gemarkung": "001"}) == ""
