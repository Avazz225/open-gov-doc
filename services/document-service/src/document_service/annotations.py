"""Document annotations (P102-S2, ADR 0275): notes and markings on the pages of
a document version, never part of its content.

- Geometry is in percent of the page image of the version's PDF form - the
  reference system of redaction (ADR 0115) and the OCR overlay.
- Visibility: `private` (the author), `group` (members of a group),
  `all` (everyone who may read the document). Replies inherit it.
- Annotations stay with their version; `take_over` copies one to a newer
  version, re-anchoring a text marking by its quote in the OCR words.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from document_service.models import DocumentAnnotation

KINDS = ("highlight", "area", "note")
VISIBILITIES = ("private", "group", "all")
COLORS = ("yellow", "green", "blue", "pink", "orange")
MAX_BODY = 4000
MAX_RECTS = 50
MAX_PER_VERSION = 1000


class AnnotationError(ValueError):
    """A request that can't be stored (422)."""


# --- Checks ----------------------------------------------------------------------


def check_rects(rects: list[dict]) -> list[dict]:
    """At most 50 rectangles, each inside the page (0-100 percent)."""
    if len(rects) > MAX_RECTS:
        raise AnnotationError(f"Höchstens {MAX_RECTS} Rechtecke je Anmerkung")
    cleaned = []
    for rect in rects:
        try:
            x, y, w, h = (float(rect[k]) for k in ("x", "y", "w", "h"))
        except (KeyError, TypeError, ValueError) as exc:
            raise AnnotationError("Ein Rechteck braucht x, y, w und h") from exc
        if not (0 <= x <= 100 and 0 <= y <= 100 and 0 <= w <= 100 and 0 <= h <= 100):
            raise AnnotationError("Rechtecke liegen in Prozent der Seite (0-100)")
        if x + w > 100.5 or y + h > 100.5:
            raise AnnotationError("Ein Rechteck ragt über die Seite hinaus")
        cleaned.append({"x": round(x, 3), "y": round(y, 3), "w": round(w, 3), "h": round(h, 3)})
    return cleaned


def check_new(
    *, kind: str, rects: list[dict], body: str, color: str | None, visibility: str, group_id
) -> None:
    if kind not in KINDS:
        raise AnnotationError(f"Unbekannte Art {kind!r} (erlaubt: {', '.join(KINDS)})")
    if visibility not in VISIBILITIES:
        raise AnnotationError(f"Unbekannte Sichtbarkeit {visibility!r}")
    if visibility == "group" and not group_id:
        raise AnnotationError("Für die Sichtbarkeit 'group' wird eine Gruppe gebraucht")
    if color is not None and color not in COLORS:
        raise AnnotationError(f"Unbekannte Farbe {color!r} (erlaubt: {', '.join(COLORS)})")
    if len(body) > MAX_BODY:
        raise AnnotationError(f"Höchstens {MAX_BODY} Zeichen")
    if kind in ("highlight", "area") and not rects:
        raise AnnotationError("Eine Markierung braucht mindestens ein Rechteck")
    if kind == "note" and len(rects) != 1:
        raise AnnotationError("Eine Notiz sitzt an genau einer Stelle")
    if kind == "note" and not body.strip():
        raise AnnotationError("Eine Notiz braucht einen Text")


def can_see(annotation, principal: str, groups: set[str]) -> bool:
    """`annotation` is the root (replies are judged by their root)."""
    if annotation.visibility == "all" or annotation.author == principal:
        return True
    return annotation.visibility == "group" and annotation.group_id in groups


# --- Re-anchoring by quote (Decision 4) -------------------------------------------


def _norm(word: str) -> str:
    text = unicodedata.normalize("NFKC", word).casefold()
    return re.sub(r"[^\w]", "", text)


def find_quote(quote: str, page: dict) -> list[dict] | None:
    """The word boxes (percent) of the first run of words on an OCR page that
    reads like `quote` (case and punctuation ignored), or None."""
    wanted = [w for w in (_norm(t) for t in quote.split()) if w]
    words = page.get("words") or []
    texts = [_norm(w.get("text", "")) for w in words]
    if not wanted or not page.get("width") or not page.get("height"):
        return None
    for start in range(len(texts) - len(wanted) + 1):
        if texts[start : start + len(wanted)] == wanted:
            width, height = page["width"], page["height"]
            return [
                {
                    "x": round(w["left"] / width * 100, 3),
                    "y": round(w["top"] / height * 100, 3),
                    "w": round(w["width"] / width * 100, 3),
                    "h": round(w["height"] / height * 100, 3),
                }
                for w in words[start : start + len(wanted)]
            ][:MAX_RECTS]
    return None


def reanchor(quote: str, page_number: int, pages: list[dict]) -> tuple[int, list[dict]] | None:
    """Searches the same page first, then its neighbours outwards."""
    by_number = {p.get("page_number"): p for p in pages}
    order = sorted(by_number, key=lambda n: (abs(n - page_number), n))
    for number in order:
        rects = find_quote(quote, by_number[number])
        if rects:
            return number, rects
    return None


# --- Same pages across versions (P102-S3) ---------------------------------------------

# ocr-service checks in a scan's searchable copy as a version of its own; its
# pages look exactly like those of the version it was made from.
OCR_TEXT_LAYER_ACTOR = "system:ocr-service"


def page_groups(versions) -> dict[int, int]:
    """Version number -> the version whose pages it shows: itself, or for an
    OCR text-layer version the group of the version it is based on."""
    by_number = {v.version_number: v for v in versions}
    groups: dict[int, int] = {}
    for number in sorted(by_number):
        version = by_number[number]
        base = version.based_on_version_number or number - 1
        if version.created_by == OCR_TEXT_LAYER_ACTOR and base in groups:
            groups[number] = groups[base]
        else:
            groups[number] = number
    return groups


def export_entries(roots, replies: dict, *, group: int, groups: dict[int, int]) -> list[dict]:
    """The annotations of one page view as the export writes them (Decision 6)."""

    def when(row) -> str:
        return row.created_at.isoformat()

    entries = []
    for root in roots:
        if groups.get(root.version_number, root.version_number) != group:
            continue
        entries.append(
            {
                "page": root.page or 1,
                "kind": root.kind,
                "rects": root.rects or [],
                "quote": root.quote,
                "body": root.body or "",
                "color": root.color,
                "author": root.author_name or root.author,
                "created_at": when(root),
                "resolved": root.resolved_at is not None,
                "replies": [
                    {"author": r.author_name or r.author, "body": r.body, "created_at": when(r)}
                    for r in replies.get(root.id, [])
                ],
            }
        )
    return entries


# --- W3C Web Annotation (Decision 1) ------------------------------------------------


def to_w3c(annotation, base_url: str = "urn:og-doc") -> dict:
    target: dict = {
        "source": f"{base_url}:document:{annotation.document_id}:v{annotation.version_number}"
    }
    selectors = []
    if annotation.page:
        for rect in annotation.rects or []:
            selectors.append(
                {
                    "type": "FragmentSelector",
                    "conformsTo": "http://www.w3.org/TR/media-frags/",
                    "value": f"page={annotation.page}&xywh=percent:"
                    f"{rect['x']},{rect['y']},{rect['w']},{rect['h']}",
                }
            )
    if annotation.quote:
        selectors.append({"type": "TextQuoteSelector", "exact": annotation.quote})
    if selectors:
        target["selector"] = selectors if len(selectors) > 1 else selectors[0]
    motivations = {"highlight": "highlighting", "reply": "replying"}
    motivation = motivations.get(annotation.kind, "commenting")
    result = {
        "@context": "http://www.w3.org/ns/anno.jsonld",
        "id": f"{base_url}:annotation:{annotation.id}",
        "type": "Annotation",
        "motivation": motivation,
        "creator": annotation.author,
        "created": annotation.created_at.isoformat(),
        "modified": annotation.updated_at.isoformat(),
        "target": target,
    }
    if annotation.parent_id:
        result["target"] = f"{base_url}:annotation:{annotation.parent_id}"
    if annotation.body:
        result["body"] = {"type": "TextualBody", "value": annotation.body, "format": "text/plain"}
    return result


# --- Storage --------------------------------------------------------------------------


@dataclass
class Listing:
    roots: list[DocumentAnnotation]
    replies: dict[str, list[DocumentAnnotation]]


async def count_for_version(session: AsyncSession, document_id: str, version: int) -> int:
    return await session.scalar(
        select(func.count())
        .select_from(DocumentAnnotation)
        .where(
            DocumentAnnotation.document_id == document_id,
            DocumentAnnotation.version_number == version,
            DocumentAnnotation.deleted_at.is_(None),
        )
    )


async def get(session: AsyncSession, document_id: str, annotation_id: str) -> DocumentAnnotation:
    annotation = await session.get(DocumentAnnotation, annotation_id)
    if annotation is None or annotation.document_id != document_id or annotation.deleted_at:
        raise LookupError(annotation_id)
    return annotation


async def list_visible(
    session: AsyncSession,
    document_id: str,
    *,
    principal: str,
    groups: set[str],
    version: int | None = None,
    q: str | None = None,
    author: str | None = None,
    state: str | None = None,
) -> Listing:
    query = select(DocumentAnnotation).where(
        DocumentAnnotation.document_id == document_id, DocumentAnnotation.deleted_at.is_(None)
    )
    rows = list((await session.scalars(query.order_by(DocumentAnnotation.created_at))).all())
    roots = [r for r in rows if r.parent_id is None and can_see(r, principal, groups)]
    if version is not None:
        roots = [r for r in roots if r.version_number == version]
    if author:
        roots = [r for r in roots if r.author == author]
    if state == "open":
        roots = [r for r in roots if r.resolved_at is None]
    elif state == "resolved":
        roots = [r for r in roots if r.resolved_at is not None]
    replies: dict[str, list[DocumentAnnotation]] = {}
    for row in rows:
        if row.parent_id:
            replies.setdefault(row.parent_id, []).append(row)
    if q:
        needle = q.casefold()

        def hit(root: DocumentAnnotation) -> bool:
            texts = [root.body or "", root.quote or ""]
            texts += [r.body or "" for r in replies.get(root.id, [])]
            return any(needle in text.casefold() for text in texts)

        roots = [r for r in roots if hit(r)]
    visible_ids = {r.id for r in roots}
    return Listing(roots, {k: v for k, v in replies.items() if k in visible_ids})


async def soft_delete(session: AsyncSession, annotation: DocumentAnnotation) -> int:
    """The annotation and, for a root, its replies. Returns how many."""
    now = datetime.now(UTC)
    ids = [annotation.id]
    if annotation.parent_id is None:
        ids += list(
            (
                await session.scalars(
                    select(DocumentAnnotation.id).where(
                        DocumentAnnotation.parent_id == annotation.id,
                        DocumentAnnotation.deleted_at.is_(None),
                    )
                )
            ).all()
        )
    await session.execute(
        update(DocumentAnnotation)
        .where(DocumentAnnotation.id.in_(ids))
        .values(deleted_at=now, updated_at=now)
    )
    return len(ids)


async def delete_all_for_document(session: AsyncSession, document_id: str) -> None:
    """Physically, when the document itself is purged (Decision 5)."""
    rows = await session.scalars(
        select(DocumentAnnotation).where(DocumentAnnotation.document_id == document_id)
    )
    for row in rows.all():
        await session.delete(row)
