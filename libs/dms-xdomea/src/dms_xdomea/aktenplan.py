"""The Aktenplan messages (P109-S6b, ADR 0293 Decision 6): `Aktenplan.Aktenplan.0301`
(a plan with its units) and `Aktenplan.EmpfangBestaetigen.0302` (the receipt),
in xdomea 4.0.0 and 3.1.0.

- A unit (`Einheit`, `AktenplaneinheitAktenplanType`) has its `Kennzeichen`, the
  title as `Inhaltsangabe`, the Aussonderungsart and the retention - both
  mandatory in the schema. A unit without them takes its parent's; a top unit
  without any says B (to be evaluated) and 0 years (`Unbefristet` is fixed at
  1, so "unknown" can't be said otherwise) - 0 years reads back as "no
  retention".
- Units nest (`Einheit` inside `Einheit`); `Stillgelegt` is mandatory, too.
- 4.0.0 allows several plans in one 0301, 3.1.0 exactly one. OG Doc sends one
  and reads the first.
- A 4.0.0 receipt (0302) is a bare `nachrichtenkopf` sharing the process id;
  3.1.0's a basic `Kopf`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from lxml import etree

from dms_xdomea.messages import Envelope, _Writer
from dms_xdomea.schema import parse_untrusted, validate, version_of

CODES = {"0301": "Aktenplan.Aktenplan.0301", "0302": "Aktenplan.EmpfangBestaetigen.0302"}
DEFAULT_ART = "B"


@dataclass
class PlanUnit:
    kennzeichen: str
    title: str
    aussonderungsart: str | None = None
    retention_years: int | None = None
    unbefristet: bool = False
    stillgelegt: bool = False
    children: list[PlanUnit] = field(default_factory=list)

    def walk(self, parent: PlanUnit | None = None):
        yield self, parent
        for child in self.children:
            yield from child.walk(self)


@dataclass
class Plan:
    bezeichnung: str
    version: str
    units: list[PlanUnit] = field(default_factory=list)

    def walk(self):
        for unit in self.units:
            yield from unit.walk(None)


@dataclass
class ReceivedPlan:
    """A 0301 read: the plan, who sent it and whether they want a receipt."""

    version: str
    process_id: str | None
    message_id: str | None
    sender: str | None
    wants_receipt: bool
    plan: Plan


def _unit(w: _Writer, parent, unit: PlanUnit, art: str, years: int | None) -> None:
    el = w.sub(parent, "Einheit")
    w.sub(el, "Kennzeichen", unit.kennzeichen)
    if unit.title:
        w.sub(el, "Inhaltsangabe", unit.title)
    art = unit.aussonderungsart or art
    w._aussonderungsart(el, art)
    w.sub(el, "Stillgelegt", "1" if unit.stillgelegt else "0")
    duration = w.sub(el, "Aufbewahrungsdauer")
    years = unit.retention_years if unit.retention_years is not None else years
    if unit.unbefristet:
        w.sub(duration, "Unbefristet", "1")
    else:
        w.sub(duration, "AnzahlJahre", str(years or 0))
    for child in unit.children:
        _unit(w, el, child, art, years)


def aktenplan(
    envelope: Envelope, plan: Plan, *, empfangsbestaetigung: bool = True, check: bool = True
) -> bytes:
    """0301: the plan with all its units, nested."""
    w = _Writer(envelope, "0301")
    root = etree.Element(w.q(CODES["0301"]), nsmap={"xdomea": w.ns})
    if w.v4:
        for name, value in (("produkt", envelope.product), ("produkthersteller", envelope.vendor),
                            ("standard", "xdomea"), ("version", envelope.version)):  # fmt: skip
            root.set(name, value)
    _header(w, root, "0301", {"Empfangsbestaetigung": empfangsbestaetigung})
    body = w.sub(root, "Aktenplan")
    w.sub(body, "Bezeichnung", plan.bezeichnung)
    w.sub(body, "Version", plan.version)
    for unit in plan.units:
        _unit(w, body, unit, DEFAULT_ART, None)
    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
    if check:
        validate(data, version=envelope.version)
    return data


def empfang_bestaetigen(envelope: Envelope, *, check: bool = True) -> bytes:
    """0302: the receipt for a 0301 (same process id)."""
    w = _Writer(envelope, "0302")
    root = etree.Element(w.q(CODES["0302"]), nsmap={"xdomea": w.ns})
    if w.v4:
        for name, value in (("produkt", envelope.product), ("produkthersteller", envelope.vendor),
                            ("standard", "xdomea"), ("version", envelope.version)):  # fmt: skip
            root.set(name, value)
    _header(w, root, "0302", {})
    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
    if check:
        validate(data, version=envelope.version)
    return data


def _header(w: _Writer, root, code: str, flags: dict[str, bool]) -> None:
    # The shared header writer looks the root name up in the message codes.
    w.code = code
    w.header(root, flags)


# --- reading -------------------------------------------------------------------


def _local(el) -> str:
    return etree.QName(el).localname


def _child(el, name: str):
    return next((c for c in el if isinstance(c.tag, str) and _local(c) == name), None)


def _text(el) -> str | None:
    return (el.text or "").strip() or None if el is not None else None


def _read_unit(el) -> PlanUnit:
    art_outer = _child(el, "Aussonderungsart")
    art = None
    if art_outer is not None:
        inner = _child(art_outer, "Aussonderungsart")
        art = _text(_child(inner, "code")) if inner is not None else None
    duration = _child(el, "Aufbewahrungsdauer")
    years_text = _text(_child(duration, "AnzahlJahre")) if duration is not None else None
    unbefristet = (
        _text(_child(duration, "Unbefristet")) in ("1", "true") if duration is not None else False
    )
    return PlanUnit(
        kennzeichen=_text(_child(el, "Kennzeichen")) or "",
        title=_text(_child(el, "Inhaltsangabe")) or _text(_child(el, "BetreffKurz")) or "",
        aussonderungsart=art,
        # 0 years is how a unit without a retention goes out (see above).
        retention_years=int(years_text)
        if years_text and years_text.isdigit() and int(years_text) > 0
        else None,
        unbefristet=unbefristet,
        stillgelegt=_text(_child(el, "Stillgelegt")) in ("1", "true"),
        children=[_read_unit(c) for c in el if isinstance(c.tag, str) and _local(c) == "Einheit"],
    )


def read_aktenplan(xml_bytes: bytes) -> ReceivedPlan:
    """A received 0301, validated against its version's schema."""
    root = parse_untrusted(xml_bytes)
    version = version_of(root)
    if _local(root) != CODES["0301"]:
        raise ValueError(f"Keine Aktenplan-Nachricht 0301, sondern {_local(root)!r}")
    validate(root)
    if version == "4.0.0":
        head = _child(root, "nachrichtenkopf")
        ident = _child(head, "identifikation.nachricht")
        message_id = _text(_child(ident, "nachrichtenUUID")) if ident is not None else None
        author = _child(head, "autor")
        flag = _child(root, "Empfangsbestaetigung")
    else:
        head = _child(root, "Kopf")
        message_id = None
        author = _child(head, "Absender")
        flag = _child(head, "Empfangsbestaetigung")
    institution = None
    if author is not None:
        inst = _child(author, "NameInstitution")
        if inst is None:  # 3.1.0 names it `Institution`
            inst = _child(author, "Institution")
        institution = _text(_child(inst, "Name")) if inst is not None else None
    body = _child(root, "Aktenplan")
    plan = Plan(
        bezeichnung=_text(_child(body, "Bezeichnung")) or "",
        version=_text(_child(body, "Version")) or "",
        units=[_read_unit(c) for c in body if isinstance(c.tag, str) and _local(c) == "Einheit"],
    )
    return ReceivedPlan(
        version=version,
        process_id=_text(_child(head, "ProzessID")),
        message_id=message_id,
        sender=institution,
        wants_receipt=_text(flag) in ("1", "true"),
        plan=plan,
    )
