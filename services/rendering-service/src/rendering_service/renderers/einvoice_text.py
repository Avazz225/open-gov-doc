import asyncio
import os

import dms_einvoice

from rendering_service.renderers.interface import NotApplicable, Renderer, RenderOutput


class EinvoiceTextRenderer(Renderer):
    """Search text of an XML e-invoice (P103-S2, ADR 0280): XRechnung (UBL or
    CII) as plain text - seller, buyer, references, positions, amounts - so
    search-service indexes it like a Word document's text (it falls back to
    `substitute_text` where no OCR result exists). An XML file that isn't an
    invoice gets none. A ZUGFeRD PDF needs nothing here: its own text layer
    is read by OCR."""

    rendition_type = "substitute_text"

    def supports(self, *, content_type: str | None, filename: str) -> bool:
        return dms_einvoice.is_xml(content_type, filename)

    async def render(self, data: bytes, *, filename: str, content_type: str | None) -> RenderOutput:
        invoice = await asyncio.to_thread(dms_einvoice.read_xml, data)
        if invoice is None:
            raise NotApplicable(f"{filename!r} ist keine E-Rechnung")
        stem = os.path.splitext(filename)[0] or "rechnung"
        return RenderOutput(
            rendition_type=self.rendition_type,
            target_filename=f"{stem}.txt",
            target_content_type="text/plain; charset=utf-8",
            data=dms_einvoice.to_text(invoice).encode("utf-8"),
        )
