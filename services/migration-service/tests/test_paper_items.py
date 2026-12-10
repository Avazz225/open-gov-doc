"""A paper item (P108-S6, ADR 0292) can't be migrated yet: the copy fails
visibly instead of skipping it (a migration copies everything or fails)."""

from types import SimpleNamespace

import pytest
from dms_connector_sdk.dms_tree_client import _to_tree_document
from migration_service import transfer_steps

PAPER = {
    "id": "doc-paper",
    "title": "Bauakte",
    "folder_id": "f1",
    "current_version_number": 0,
    "updated_at": "2026-12-10T10:00:00+00:00",
    "created_by": "alice",
    "created_at": "2026-12-10T10:00:00+00:00",
    "deleted_at": None,
}


def test_a_paper_item_fails_the_copy_visibly():
    tree = SimpleNamespace(
        list_children_complete=lambda folder_id: ([], [_to_tree_document(PAPER)]),
        read_document_content=lambda document_id: pytest.fail("no content to read"),
    )
    local = SimpleNamespace(tree=tree, list_role_assignments=lambda folder_id: [])
    peer = SimpleNamespace(push_document=lambda *a, **k: pytest.fail("nothing to push"))
    with pytest.raises(transfer_steps.StepError, match="Papierstück 'Bauakte'"):
        transfer_steps._copy_folder_recursive(
            local,
            peer,
            "t-1",
            source_folder_id="f1",
            target_folder_id="t-f1",
            created_by="alice",
            checksums={},
            progress={"documents_copied": 0},
        )
