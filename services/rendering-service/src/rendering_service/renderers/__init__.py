from rendering_service.renderers.docx_text import DocxTextExtractionRenderer
from rendering_service.renderers.einvoice_text import EinvoiceTextRenderer
from rendering_service.renderers.interface import NotApplicable, Renderer, RenderOutput
from rendering_service.renderers.ods_text import OdsTextExtractionRenderer
from rendering_service.renderers.pdf_archive import PdfArchiveRenderer
from rendering_service.renderers.plain_text import PlainTextRenderer
from rendering_service.renderers.pptx_text import PptxTextExtractionRenderer
from rendering_service.renderers.thumbnail import ThumbnailRenderer

# Rule table "source format -> rendition(s)" (2.4/3.7). Deliberately limited
# to formats that work without OCR (Office documents, raster images, PDF) -
# image-based/scanned documents follow as a follow-up effect of P5-S3
# (see IMPLEMENTATION_PLAN.md). A video transcription plugin (2.4) is
# itself optional per the concept ("if available") and deliberately not
# part of this session - no transcription engine exists (yet).
RENDERERS: list[Renderer] = [
    ThumbnailRenderer(),
    DocxTextExtractionRenderer(),
    PptxTextExtractionRenderer(),
    OdsTextExtractionRenderer(),
    # E-invoices (P103-S2, ADR 0280): search text of an XML invoice; its PDF
    # view comes from PdfArchiveRenderer.
    EinvoiceTextRenderer(),
    # Plain-text uploads (P107-S1): their content is their search text.
    PlainTextRenderer(),
    PdfArchiveRenderer(),
]


def select_renderers(*, content_type: str | None, filename: str) -> list[Renderer]:
    return [r for r in RENDERERS if r.supports(content_type=content_type, filename=filename)]


def get_renderer_by_type(
    rendition_type: str, *, content_type: str | None = None, filename: str = ""
) -> Renderer | None:
    """For the retry poll loop (post-roadmap phase 20 session 4, ADR 0080):
    a failed rendition row only knows its `rendition_type` (no longer the
    original content-type/filename mapping that led to the renderer
    selection) - a retry must specifically call ONLY the one affected
    renderer again, not run `select_renderers()` again over all rules
    (which would also unnecessarily regenerate already successful
    renditions)."""
    candidates = [r for r in RENDERERS if r.rendition_type == rendition_type]
    # Several renderers share a type (every `substitute_text` one, P107-S1):
    # with the source format known, the one that supports it - a failed
    # plain-text or slides rendition used to be retried by the Word renderer.
    if content_type is not None or filename:
        for renderer in candidates:
            if renderer.supports(content_type=content_type, filename=filename):
                return renderer
    return candidates[0] if candidates else None


__all__ = [
    "RENDERERS",
    "NotApplicable",
    "RenderOutput",
    "Renderer",
    "get_renderer_by_type",
    "select_renderers",
]
