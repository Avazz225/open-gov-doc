"""Retention classes of audit events (ADR 0274 Decision 1).

The longest matching prefix decides; an unknown event type is `standard`.
The classes pin events in the live table (P101-S3a: `permanent` events and
`document.exported`, the PDF export history of ADR 0108, stay live as copies)
and decide when an archived event expires (P101-S3b): its payload is then
replaced by a stub in a new version of its segment.

Per installation, the periods can be lengthened (never below a floor) and
further event types assigned to a class - but nothing a default rule makes
`permanent` can be moved to a shorter class (concept 5.2a: deletion reasons
are kept "dauerhaft").
"""

from __future__ import annotations

PERMANENT = "permanent"
STANDARD = "standard"
OPERATIONAL = "operational"

# (prefix, class) - a prefix ending in "." matches the family, otherwise the
# exact type or the type followed by ".".
DEFAULT_RULES: list[tuple[str, str]] = [
    # Deletions and why, holds, periods, rights, emergency powers, approvals,
    # and the trail's own events: never deleted (concept 5.2a: deletion reasons
    # are kept "dauerhaft").
    ("document.force_deleted", PERMANENT),
    ("folder.force_deleted", PERMANENT),
    ("case.destroyed", PERMANENT),
    ("document.trash_purged", PERMANENT),
    ("folder.trash_purged", PERMANENT),
    ("document.deleted", PERMANENT),
    ("folder.deleted", PERMANENT),
    ("document.legal_hold", PERMANENT),
    ("folder.legal_hold", PERMANENT),
    ("document.retention", PERMANENT),
    ("folder.retention", PERMANENT),
    ("permission.role", PERMANENT),
    ("permission.approval", PERMANENT),
    ("permission.maintenance_mode", PERMANENT),
    ("auth.superuser", PERMANENT),
    ("auth.ad_group", PERMANENT),
    ("audit.", PERMANENT),
    # Business events: 10 years.
    ("document.", STANDARD),
    ("folder.", STANDARD),
    ("case.", STANDARD),
    ("workflow.", STANDARD),
    ("signature.", STANDARD),
    ("archival.", STANDARD),
    ("mail_connector.", STANDARD),
    ("teamspace.", STANDARD),
    ("auth.", STANDARD),
    ("permission.", STANDARD),
    ("reporting.", STANDARD),
    ("query.", STANDARD),
    ("license.", STANDARD),
    ("monitoring.vulnerability", STANDARD),
    ("monitoring.dead_letter", STANDARD),
    # Technical events: 2 years.
    ("virus_scan.", OPERATIONAL),
    ("rendering.", OPERATIONAL),
    ("ocr.", OPERATIONAL),
    ("registry.", OPERATIONAL),
    ("monitoring.", OPERATIONAL),
    ("notification.", OPERATIONAL),
    ("search.", OPERATIONAL),
    ("favorite.", OPERATIONAL),
    ("orchestration.", OPERATIONAL),
]

# Kept live as a copy beyond the class: the PDF export history needs every
# export of a document since its creation (ADR 0108).
PINNED_TYPES = frozenset({"document.exported"})


# Retention per class in days (None = never), and the floor an installation
# can't go below. 10 years / floor 6, 2 years / floor 6 months (ADR 0274).
DEFAULT_PERIODS: dict[str, int | None] = {PERMANENT: None, STANDARD: 3650, OPERATIONAL: 730}
FLOORS: dict[str, int] = {STANDARD: 2190, OPERATIONAL: 183}
CLASSES = (PERMANENT, STANDARD, OPERATIONAL)


def _matches(event_type: str, prefix: str) -> bool:
    if prefix.endswith("."):
        return event_type.startswith(prefix)
    return event_type == prefix or event_type.startswith(prefix + ".")


def class_of(event_type: str, rules: list[tuple[str, str]] = DEFAULT_RULES) -> str:
    best: tuple[int, str] | None = None
    for prefix, retention_class in rules:
        if _matches(event_type, prefix) and (best is None or len(prefix) > best[0]):
            best = (len(prefix), retention_class)
    return best[1] if best else STANDARD


def is_pinned(event_type: str, rules: list[tuple[str, str]] = DEFAULT_RULES) -> bool:
    return event_type in PINNED_TYPES or class_of(event_type, rules) == PERMANENT


def effective_rules(overrides: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The defaults plus an installation's own assignments (an override for
    the same prefix replaces the default)."""
    merged = dict(DEFAULT_RULES)
    merged.update(dict(overrides))
    return list(merged.items())


def validate(periods: dict[str, int | None], overrides: list[tuple[str, str]]) -> list[str]:
    """German messages for a configuration that may not be saved."""
    errors: list[str] = []
    for name in periods:
        if name not in CLASSES:
            errors.append(f"Unbekannte Klasse {name!r}")
    if periods.get(PERMANENT) is not None:
        errors.append("Die Klasse 'permanent' hat keine Frist")
    for name, floor in FLOORS.items():
        days = periods.get(name, DEFAULT_PERIODS[name])
        if days is None or days < floor:
            errors.append(f"{name}: mindestens {floor} Tage")
    for prefix, retention_class in overrides:
        if retention_class not in CLASSES:
            errors.append(f"{prefix}: unbekannte Klasse {retention_class!r}")
        elif not prefix or len(prefix) > 128:
            errors.append("Ein Präfix ist leer oder zu lang")
        elif retention_class != PERMANENT and class_of(_representative(prefix)) == PERMANENT:
            errors.append(f"{prefix}: dauerhaft aufzubewahren, nicht kürzer einstufbar")
    return errors


def _representative(prefix: str) -> str:
    """An event type the prefix stands for: `audit.` -> `audit.x`."""
    return prefix + "x" if prefix.endswith(".") else prefix


def period_days(retention_class: str, periods: dict[str, int | None]) -> int | None:
    if retention_class == PERMANENT:
        return None
    return periods.get(retention_class, DEFAULT_PERIODS[retention_class])
