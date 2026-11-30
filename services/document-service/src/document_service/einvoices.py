"""E-invoices on upload (P103-S2, ADR 0280).

- **Recognize:** `read` runs dms-einvoice on the uploaded bytes (pure, never
  raises); an XML invoice or a PDF with an embedded invoice comes back as an
  `Invoice`, anything else as None.
- **Fill attributes:** the invoice's values join the embedded-metadata
  sources (`einvoice.*`, ADR 0258), so the object type's `metadata_mappings`
  decide what goes where - configurable, not hard-wired.
- **Type:** an invoice uploaded without a type gets the type marked
  `einvoice_default`, if the filing structure has no objection to it there.
- **Record:** what was read is stored per version (`document_einvoice`) for
  the user interface; the file itself stays the document's content."""

from __future__ import annotations

from datetime import UTC, datetime

import dms_einvoice
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from document_service.models import DocumentEinvoice


def read(
    data: bytes, content_type: str | None, filename: str | None
) -> dms_einvoice.Invoice | None:
    return dms_einvoice.read(data, content_type, filename)


def mapping_values(invoice: dms_einvoice.Invoice | None) -> dict[str, str]:
    return dms_einvoice.values(invoice) if invoice is not None else {}


async def save(
    session: AsyncSession, document_id: str, version_number: int, invoice: dms_einvoice.Invoice
) -> None:
    """Records the invoice of one version; a repeated call replaces it."""
    summary = dms_einvoice.summary(invoice)
    values = {
        "document_id": document_id,
        "version_number": version_number,
        "format_name": summary["format_name"][:128],
        "kind": summary["kind"][:64],
        "number": (invoice.number or "")[:256] or None,
        "data": summary,
        "created_at": datetime.now(UTC),
    }
    statement = pg_insert(DocumentEinvoice).values(**values)
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=["document_id", "version_number"],
            set_={k: statement.excluded[k] for k in ("format_name", "kind", "number", "data")},
        )
    )


async def get(
    session: AsyncSession, document_id: str, version_number: int
) -> DocumentEinvoice | None:
    result = await session.execute(
        select(DocumentEinvoice).where(
            DocumentEinvoice.document_id == document_id,
            DocumentEinvoice.version_number == version_number,
        )
    )
    return result.scalar_one_or_none()
