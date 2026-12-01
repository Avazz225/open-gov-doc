"""The conformity matrix stays in step with the builders and the published
page (P105-S13, ADR 0285 Decision 7)."""

from pathlib import Path

from dms_xdomea import conformity, messages

DOC = Path(__file__).resolve().parents[3] / "docs" / "xdomea-conformity.md"


def test_every_built_message_is_in_the_matrix_and_vice_versa():
    listed = {e.code for e in conformity.MATRIX if e.status != "nicht_unterstuetzt"}
    assert listed == set(messages.CODES)
    for entry in conformity.MATRIX:
        if entry.code in messages.CODES:
            assert entry.message == messages.CODES[entry.code]
            assert entry.built == messages.BUILD_VERSIONS


def test_a_planned_entry_names_its_session():
    for entry in conformity.MATRIX:
        assert entry.status in ("produkt", "bibliothek", "nicht_unterstuetzt")
        if entry.status == "bibliothek":
            assert entry.planned


def test_the_published_page_lists_every_message():
    text = DOC.read_text(encoding="utf-8")
    for entry in conformity.MATRIX:
        assert entry.code in text, entry.code
    assert "Selbsterklärung" in text


def test_as_json():
    data = conformity.as_dict()
    assert data["built_versions"] == ["3.1.0", "4.0.0"]
    assert {m["code"] for m in data["messages"]} >= set(messages.CODES)
