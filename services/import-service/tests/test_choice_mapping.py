"""Value lists in imports (P108-S3, ADR 0292): a source value is a key or a
label of the list and becomes the key."""

from import_service.runs import ChoiceMap, convert_attributes

LIST = {
    "name": "Gemarkungen",
    "entries": [
        {"key": "001", "label": "Altstadt", "active": True},
        {"key": "002", "label": "Neustadt", "active": True},
        {"key": "009", "label": "Alter Hafen", "active": False},
    ],
}
TYPE = {
    "name": "Bauantrag",
    "attributes": [
        {"name": "Gemarkung", "type": "choice", "value_list": "Gemarkungen"},
        {"name": "Flurstücke", "type": "choice", "value_list": "Gemarkungen", "multiple": True},
        {"name": "Bezirk", "type": "choice", "value_list": "Fehlt"},
    ],
}
MAPS = {"Gemarkungen": ChoiceMap(LIST)}


def test_keys_and_labels_become_keys():
    converted, problems = convert_attributes(
        TYPE, {"Gemarkung": "altstadt", "Flurstücke": "001; Neustadt | alter hafen"}, MAPS
    )
    assert problems == []
    # A deactivated entry maps too; the type's check decides about it.
    assert converted == {"Gemarkung": "001", "Flurstücke": ["001", "002", "009"]}
    listed, _ = convert_attributes(TYPE, {"Flurstücke": ["Neustadt"]}, MAPS)
    assert listed == {"Flurstücke": ["002"]}


def test_unknown_values_and_lists_are_problems():
    converted, problems = convert_attributes(TYPE, {"Gemarkung": "Mitte", "Bezirk": "Nord"}, MAPS)
    assert converted == {}
    assert "'Mitte' ist kein Eintrag der Werteliste 'Gemarkungen'" in problems[0]
    assert "Werteliste 'Fehlt' nicht lesbar" in problems[1]
