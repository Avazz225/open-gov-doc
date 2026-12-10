"""Paper items (P108-S6, ADR 0292): a document without a version. The SDK
doesn't read a version for it, `files_only` leaves it out of listings and
path resolution (WebDAV), and its content raises `NoContentError`."""

import httpx
import pytest
from dms_connector_sdk import DmsTreeClient, NoContentError, PathNotFoundError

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
FILE = {**PAPER, "id": "doc-file", "title": "scan.pdf", "current_version_number": 1}


def _handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/folders/f1/children" or path == "/folders/root/children":
        folders = (
            [{"id": "f1", "name": "Akte", "parent_id": "root", "deleted_at": None,
              "created_by": "alice", "created_at": "2026-12-10T10:00:00+00:00"}]
            if path.startswith("/folders/root")
            else []
        )  # fmt: skip
        return httpx.Response(200, json=folders)
    if path == "/documents":
        docs = [PAPER, FILE] if request.url.params.get("folder_id") == "f1" else []
        return httpx.Response(200, json=docs)
    if path == "/documents/versions/current/batch":
        return httpx.Response(200, json={"versions": {"doc-file": {"size_bytes": 3}}})
    if path == "/documents/doc-paper":
        return httpx.Response(200, json=PAPER)
    if path == "/documents/doc-paper/content":
        # P108-S7: the SDK always asks for the stored file.
        assert request.url.params["office_properties"] == "false"
        return httpx.Response(
            409, json={"detail": "Papierstück ohne elektronischen Inhalt", "error": "no_content"}
        )
    raise AssertionError(f"unexpected request {request.method} {path}")


def _client(**kwargs) -> DmsTreeClient:
    client = DmsTreeClient(
        document_service_base_url="http://documents",
        folder_service_base_url="http://folders",
        **kwargs,
    )
    transport = httpx.MockTransport(_handler)
    client._documents = httpx.Client(base_url="http://documents", transport=transport)
    client._folders = httpx.Client(base_url="http://folders", transport=transport)
    return client


def test_a_paper_item_is_a_document_without_content():
    client = _client()
    document = client.get_document("doc-paper")  # no version request
    assert not document.has_content and document.size_bytes == 0
    with pytest.raises(NoContentError):
        client.read_document_content("doc-paper")
    _, documents = client.list_children("f1")
    assert [d.id for d in documents] == ["doc-paper", "doc-file"]


def test_files_only_leaves_paper_items_out():
    client = _client(files_only=True)
    _, documents = client.list_children("f1")
    assert [d.id for d in documents] == ["doc-file"]
    assert client.resolve_path("/Akte/scan.pdf").id == "doc-file"
    with pytest.raises(PathNotFoundError):
        client.resolve_path("/Akte/Bauakte")
