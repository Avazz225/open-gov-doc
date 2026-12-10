import os

from rendering_service.renderers.interface import Renderer, RenderOutput

# Text formats whose content is the text itself (P107-S1). XML and HTML stay
# out: XML invoices have their own renderer, and markup isn't search text.
_TEXT_CONTENT_TYPES = ("text/plain", "text/csv", "text/markdown", "text/x-log")
_TEXT_EXTENSIONS = (".txt", ".csv", ".md", ".log")

# A text this long is cut for the index; the original stays as it is.
MAX_TEXT_BYTES = 5 * 1024 * 1024


def decode_text(data: bytes) -> str:
    """UTF-8 (with or without BOM), else Windows-1252 - older German text
    files usually are; a byte that fits neither can't stop indexing."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


class PlainTextRenderer(Renderer):
    """Search text for plain-text uploads (P107-S1, ADR 0291): until now
    neither OCR nor any renderer gave them a text, so a `.txt` document was
    found by its title and attributes only. Its substitute text is the
    content itself, decoded to UTF-8, without NUL bytes, and cut at
    `MAX_TEXT_BYTES`."""

    rendition_type = "substitute_text"

    def supports(self, *, content_type: str | None, filename: str) -> bool:
        extension = os.path.splitext(filename)[1].lower()
        if extension in _TEXT_EXTENSIONS:
            return True
        # Another extension wins over a sniffed `text/plain`: a broken `.pdf`
        # whose bytes look like text is still a PDF, not a text document.
        if extension:
            return False
        return (content_type or "").split(";", 1)[0].strip().lower() in _TEXT_CONTENT_TYPES

    async def render(self, data: bytes, *, filename: str, content_type: str | None) -> RenderOutput:
        text = decode_text(data[:MAX_TEXT_BYTES]).replace("\x00", "")
        stem = os.path.splitext(filename)[0] or "dokument"
        return RenderOutput(
            rendition_type=self.rendition_type,
            target_filename=f"{stem}.txt",
            target_content_type="text/plain; charset=utf-8",
            data=text.encode("utf-8"),
        )
