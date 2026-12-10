"""Contacts of the address book ↔ xdomea `KontaktType` (P108-S5b, ADR 0292).

`to_kontakt` turns a link of contact-service (`{role, role_label, contact}`)
into a `Kontakt` for an export; `from_kontakt` turns a received `Kontakt`
back into a contact and its role for an import. The role travels as the
free `Rolle` text: „Absender", „Empfänger" or „Beteiligter", with the
link's label after a colon („Beteiligter: Antragsteller").
"""

from __future__ import annotations

from dms_xdomea.messages import Anschrift, Kontakt

ROLE_NAMES = {"sender": "Absender", "recipient": "Empfänger", "participant": "Beteiligter"}
_ROLE_BY_NAME = {name.casefold(): role for role, name in ROLE_NAMES.items()}

# Channel kind → erreichbarkeit code (version 3); bebpo has no own code.
CHANNEL_CODES = {
    "email": "01",
    "phone": "02",
    "mobile": "03",
    "fax": "04",
    "bebpo": "07",
    "demail": "08",
    "web": "09",
}
_KIND_BY_CODE = {code: kind for kind, code in CHANNEL_CODES.items() if kind != "bebpo"}


def to_kontakt(link: dict) -> Kontakt:
    contact = link.get("contact") or {}
    role = ROLE_NAMES.get(link.get("role", ""), "Beteiligter")
    if link.get("role_label"):
        role = f"{role}: {link['role_label']}"
    person = contact.get("kind") == "person"
    return Kontakt(
        rolle=role,
        institution=contact.get("organisation_name", "")
        or ("" if person else contact.get("display_name", "")),
        organisationseinheit=contact.get("department", ""),
        anrede=contact.get("salutation", "") if person else "",
        titel=contact.get("title", "") if person else "",
        familienname=contact.get("family_name", "") if person else "",
        vorname=contact.get("given_name", "") if person else "",
        taetigkeit=contact.get("function", ""),
        anschriften=[
            Anschrift(
                strasse=a.get("street", ""),
                hausnummer=a.get("house_number", ""),
                postfach=a.get("post_box", ""),
                postleitzahl=a.get("postal_code", ""),
                ort=a.get("city", ""),
                zusatz=a.get("addition", ""),
            )
            for a in contact.get("addresses") or []
        ],
        erreichbarkeiten=[
            (CHANNEL_CODES[c["kind"]], c["value"])
            for c in contact.get("channels") or []
            if c.get("kind") in CHANNEL_CODES and c.get("value")
        ],
    )


def from_kontakt(kontakt: Kontakt) -> tuple[str, str, dict] | None:
    """`(role, role_label, contact)` for contact-service, `None` when the
    contact names neither a person nor an institution."""
    rolle = kontakt.rolle.strip()
    name, _, label = rolle.partition(":")
    role = _ROLE_BY_NAME.get(name.strip().casefold(), "participant")
    if name.strip().casefold() not in _ROLE_BY_NAME:
        label = rolle  # a role we don't know stays as the label
    person = bool(kontakt.familienname or kontakt.vorname)
    if not person and not kontakt.institution:
        return None
    contact = {
        "kind": "person" if person else "organisation",
        "salutation": kontakt.anrede,
        "title": kontakt.titel,
        "given_name": kontakt.vorname,
        "family_name": kontakt.familienname,
        "organisation_name": kontakt.institution,
        "department": kontakt.organisationseinheit,
        "function": kontakt.taetigkeit,
        "addresses": [
            {
                "kind": "postal" if a.postfach and not a.strasse else "work",
                "street": a.strasse,
                "house_number": a.hausnummer,
                "post_box": a.postfach,
                "postal_code": a.postleitzahl,
                "city": a.ort,
                "addition": a.zusatz,
            }
            for a in kontakt.anschriften
        ],
        "channels": [
            {"kind": _KIND_BY_CODE.get(code, "web"), "value": value}
            for code, value in kontakt.erreichbarkeiten
            if code in _KIND_BY_CODE
        ],
    }
    return role, label.strip(), contact
