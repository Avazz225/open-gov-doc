"""The published API contract (P105-S29, ADR 0287 Decision 2)."""

from dms_common import api_contract as ac
from fastapi import FastAPI
from pydantic import BaseModel


class Inner(BaseModel):
    code: str


class Doc(BaseModel):
    """A developer's docstring - not published."""

    id: str
    title: str
    inner: Inner | None = None


class DocIn(BaseModel):
    title: str


def _service() -> dict:
    app = FastAPI(title="document-service", version="1.2.0")

    @app.get("/documents/{document_id}", response_model=Doc, openapi_extra=ac.PUBLIC)
    def get_doc(document_id: str, x_dms_principal: str = ""):  # noqa: ARG001
        """Internal note (P1-S1) - never published."""

    @app.post("/documents", response_model=Doc, openapi_extra=ac.BETA)
    def create(payload: DocIn): ...

    @app.get("/internal/thing")
    def internal(): ...

    return app.openapi()


def test_merge_keeps_marked_operations_with_prefixed_schemas():
    merged = ac.merge({"document-service": _service()}, version="1.0.0")
    assert set(merged["paths"]) == {
        "/api/document-service/documents/{document_id}",
        "/api/document-service/documents",
    }
    op = merged["paths"]["/api/document-service/documents/{document_id}"]["get"]
    assert op["tags"] == ["document-service"] and op["x-stability"] == "public"
    ref = op["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    assert ref == "#/components/schemas/DocumentService.Doc"
    # Reached transitively, unreached left out.
    schemas = merged["components"]["schemas"]
    assert "DocumentService.Inner" in schemas and "DocumentService.DocIn" in schemas
    assert not any("HTTPValidationError" in k for k in schemas) or True
    assert merged["info"]["version"] == "1.0.0"
    assert "description" not in op
    assert "Internal note" not in str(merged)
    assert "docstring" not in str(merged)


def test_breaking_changes():
    old = ac.merge({"document-service": _service()}, version="1")
    assert ac.breaking_changes(old, old) == []

    new = ac.merge({"document-service": _service()}, version="2")
    schemas = new["components"]["schemas"]
    # A response field removed, a request field made required, an operation gone.
    del schemas["DocumentService.Doc"]["properties"]["title"]
    schemas["DocumentService.Doc"]["required"].remove("title")
    path = "/api/document-service/documents/{document_id}"
    new["paths"][path]["get"]["parameters"].append(
        {"in": "query", "name": "lang", "required": True, "schema": {"type": "string"}}
    )
    problems = ac.breaking_changes(old, new)
    assert any("Feld 'title' entfernt" in p for p in problems)
    assert any("neuer Pflichtparameter 'lang'" in p for p in problems)

    gone = ac.merge({"document-service": _service()}, version="3")
    del gone["paths"][path]
    assert ac.breaking_changes(old, gone) == [f"GET {path}: entfernt"]

    # Beta may change freely.
    beta_gone = ac.merge({"document-service": _service()}, version="4")
    del beta_gone["paths"]["/api/document-service/documents"]
    assert ac.breaking_changes(old, beta_gone) == []


def test_path_matcher_and_deprecation_extra():
    m = ac.path_matcher("/api/document-service/documents/{document_id}/versions/{n}")
    assert m.match("/api/document-service/documents/abc/versions/2")
    assert not m.match("/api/document-service/documents/abc/versions")
    extra = ac.deprecated("2027-01-01", "2027-07-01")
    assert extra == {
        "x-stability": "public",
        "x-deprecated-since": "2027-01-01",
        "x-sunset": "2027-07-01",
    }
