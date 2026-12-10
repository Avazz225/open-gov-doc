"""A paper item (P108-S6, ADR 0292) is a CMIS document without a content
stream: its stream properties stay unset."""

from cmis_connector.properties import document_properties
from dms_connector_sdk.dms_tree_client import _to_tree_document

BODY = {
    "id": "doc-paper",
    "title": "Bauakte",
    "folder_id": "f1",
    "current_version_number": 0,
    "updated_at": "2026-12-10T10:00:00+00:00",
    "created_by": "alice",
    "created_at": "2026-12-10T10:00:00+00:00",
    "deleted_at": None,
}


def test_a_paper_item_has_no_content_stream():
    props = document_properties(_to_tree_document(BODY), is_checked_out=False, checked_out_by=None)
    assert props["cmis:name"] == "Bauakte"
    assert props["cmis:contentStreamLength"] is None
    assert props["cmis:contentStreamFileName"] is None
    assert props["cmis:contentStreamMimeType"] is None
    scanned = document_properties(
        _to_tree_document({**BODY, "current_version_number": 1}, {"size_bytes": 7}),
        is_checked_out=False,
        checked_out_by=None,
    )
    assert scanned["cmis:contentStreamLength"] == 7
