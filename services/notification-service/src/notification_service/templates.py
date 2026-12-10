import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from notification_service.models import EmailTemplate

# Same `{placeholder}` convention as object-type-service's
# `kennzeichen_format` (post-roadmap phase 30, ADR 0111) - `str.format()`-
# rendered, so an unknown/missing placeholder fails loudly (`KeyError`)
# rather than silently producing a template with a literal `{gap}` in it.
_PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")


class UnknownPlaceholderError(Exception):
    pass


def template_placeholders(template_str: str) -> set[str]:
    return set(_PLACEHOLDER_RE.findall(template_str))


def render_template(template_str: str, **values: str) -> str:
    try:
        return template_str.format(**values)
    except KeyError as exc:
        raise UnknownPlaceholderError(
            f"Vorlage enthält einen Platzhalter, für den kein Wert übergeben wurde: {exc}"
        ) from exc


def _domain_of(recipient: str) -> str | None:
    if "@" not in recipient:
        return None
    return recipient.rsplit("@", 1)[-1].lower() or None


# Fixed, closed catalog of `use_case`s (post-roadmap phase 30, ADR 0111) -
# deliberate deviation from ApprovalActionConfig's open free-text
# `action_type`: `consumer.py`'s handlers are a fixed set of branches, not
# an open-ended list of callers, so a catalog endpoint listing exactly these
# (rather than "whatever a caller happens to have used before") is more
# useful for an admin UI. `{link}`/`{recipient}` (where present) come from
# `build_resource_link()`/the notification's own recipient, not the raw
# event payload - every other placeholder is a payload field already used
# by the existing hardcoded f-string in `consumer.py`.
EMAIL_TEMPLATE_USE_CASES: list[dict[str, object]] = [
    {
        "use_case": "workflow.task.escalated",
        "description": "SLA-Überschreitung eines Tasks (7.1)",
        "placeholders": ["task_name", "business_key", "instance_id", "link"],
    },
    {
        "use_case": "workflow.federation.inbound_received",
        "description": "Eingehende föderierte Übergabe (7.4)",
        "placeholders": ["from_installation_id", "process_type", "instance_id"],
    },
    {
        "use_case": "document.deletion.reminder",
        "description": "Löschfrist-Erinnerung für ein Dokument (5.2a)",
        "placeholders": ["title", "document_id", "retention_until", "action", "link"],
    },
    {
        "use_case": "folder.deletion.reminder",
        "description": "Löschfrist-Erinnerung für einen Ordner (5.2a)",
        "placeholders": ["name", "folder_id", "retention_until", "action", "link"],
    },
    {
        "use_case": "document.lock.reminder",
        "description": "Erinnerung: Dokument seit längerem gesperrt (4.2, neu seit Phase 30)",
        "placeholders": ["title", "document_id", "locked_by", "link"],
    },
    {
        "use_case": "document.paper.overdue",
        "description": (
            "Ausleihe eines Papierstücks überfällig (P108-S6): an Ausleihende und Registratur"
        ),
        "placeholders": ["title", "document_id", "lent_to", "due", "link"],
    },
    {
        "use_case": "document.annotation.reply",
        "description": "Antwort auf eine Anmerkung (P102-S2): an die Person, die sie verfasst hat",
        "placeholders": ["document_id", "replier", "page", "link"],
    },
    {
        "use_case": "favorite.reminder.due",
        "description": "Wiedervorlage fällig (P90-S1): an die Person, die sie angelegt hat",
        "placeholders": ["note", "object_type", "object_id", "due_at", "user", "link"],
    },
    {
        "use_case": "auth.superuser.activated",
        "description": "Superuser Break-Glass aktiviert (4.6)",
        "placeholders": ["expires_at"],
    },
    {
        "use_case": "permission.maintenance_mode.activated",
        "description": "Systemweite Notfallsperre ausgelöst (4.8)",
        "placeholders": ["triggered_by", "reason"],
    },
    {
        "use_case": "license.limit_exceeded",
        "description": "Lizenz-Nutzungsgrenze überschritten (9.2)",
        "placeholders": ["dimension", "current", "limit"],
    },
    {
        "use_case": "license.expiring_soon",
        "description": "Lizenz läuft bald ab (9.2)",
        "placeholders": ["days_remaining"],
    },
    {
        "use_case": "license.invalid",
        "description": "Lizenz ungültig (9.2)",
        "placeholders": ["reason"],
    },
    {
        "use_case": "workflow.task_claim.abandoned",
        "description": "Beanspruchter Task seit längerem offen (14.2/8, neu seit Phase 35)",
        "placeholders": ["task_name", "instance_id", "business_key", "principal_id", "link"],
    },
    {
        "use_case": "workflow.circulation.assigned",
        "description": "In den Laufweg einer Umlaufmappe aufgenommen (seit P93-S3)",
        "placeholders": ["kind", "note", "reason", "instance_id", "business_key", "link"],
    },
    {
        "use_case": "workflow.route.step_closed",
        "description": "Umlaufmappe liegt bei Ihnen, kommt zurück oder ist abgeschlossen (P109-S4)",
        "placeholders": [
            "kind",
            "closed_kind",
            "outcome",
            "votum",
            "instance_id",
            "business_key",
            "link",
        ],
    },
    {
        "use_case": "workflow.instance.modified",
        "description": "Vorgang administrativ geändert, Beanspruchung aufgehoben (seit P93-S2)",
        "placeholders": ["task_name", "instance_id", "business_key", "operation", "reason", "link"],
    },
    {
        "use_case": "document.lock.force_released",
        "description": "Zwangsweise Sperrenfreigabe durchgeführt (4.2/4.3, neu seit P71-S1)",
        "placeholders": ["document_id", "original_locked_by", "released_by", "reason", "link"],
    },
    {
        "use_case": "document.force_unlock.failed",
        "description": "Genehmigte Sperrenfreigabe fehlgeschlagen (4.2/4.3, seit P71-S1)",
        "placeholders": ["document_id", "released_by", "reason", "link"],
    },
    {
        "use_case": "favorite.watch.triggered",
        "description": "Beobachtetes Dokument/beobachteter Ordner geändert (P90-S4)",
        "placeholders": ["change", "object_type", "object_id", "title", "changed_by", "link"],
    },
    {
        "use_case": "permission.approval.requested",
        "description": "Neue Vier-Augen-Genehmigungsanfrage an die Freigabe-Berechtigten (P90-S3)",
        "placeholders": ["action_type", "initiated_by", "request_id", "link", "recipient_name"],
    },
    {
        "use_case": "permission.approval.approved",
        "description": "Vier-Augen-Genehmigungsanfrage bewilligt (4.3, neu seit P71-S1)",
        "placeholders": ["action_type", "approved_by", "request_id"],
    },
    {
        "use_case": "permission.approval.rejected",
        "description": "Vier-Augen-Genehmigungsanfrage abgelehnt (4.3, neu seit P71-S1)",
        "placeholders": ["action_type", "rejected_by", "reason", "request_id"],
    },
    {
        "use_case": "storage.replication.failed_permanent",
        "description": "Replikation dauerhaft fehlgeschlagen (3.6, neu seit P71-S1)",
        "placeholders": ["object_key", "backend_id", "attempts", "error"],
    },
    {
        "use_case": "storage.object_verify.mismatch",
        "description": "Prüfsummen-Abweichung bei Fixity-Prüfung (3.6, neu seit P71-S1)",
        "placeholders": ["object_key", "backend_ids"],
    },
    {
        "use_case": "registry.replicas.under",
        "description": "Zu wenige oder keine Instanzen eines Service-Typs (P87-S3, ADR 0241)",
        "placeholders": ["service_type", "reachable", "expected", "state"],
    },
    {
        "use_case": "registry.replicas.over",
        "description": "Zu viele Instanzen eines Service-Typs (P87-S3, ADR 0241)",
        "placeholders": ["service_type", "reachable", "expected"],
    },
    {
        "use_case": "registry.replicas.restored",
        "description": "Service-Typ wieder im erwarteten Bereich (P87-S3, ADR 0241)",
        "placeholders": ["service_type", "reachable", "expected", "previous_state"],
    },
    {
        "use_case": "monitoring.alert.raised",
        "description": "Sensor-Alarm: Warnung oder Fehler (P88-S5, ADR 0245)",
        "placeholders": ["name", "sensor", "filter", "value", "level", "since", "thresholds"],
    },
    {
        "use_case": "monitoring.alert.resolved",
        "description": "Sensor-Alarm wieder in Ordnung (P88-S5, ADR 0245)",
        "placeholders": ["name", "sensor", "filter", "value", "previous_level"],
    },
]


async def resolve_template(
    session: AsyncSession, *, use_case: str, recipient: str
) -> EmailTemplate | None:
    """Three-step resolution (post-roadmap phase 30, ADR 0111): an exact
    `(use_case, domain)` row wins over the `(use_case, NULL)` catch-all row,
    which wins over `None` (the caller then keeps its own hardcoded
    default - see `consumer.py`'s migrated handlers). Returns `None`
    unconditionally if `recipient` carries no `@` (e.g. an in-app
    notification's lane name / `"unassigned"`) - domain-based selection is
    only meaningful for email."""
    domain = _domain_of(recipient)
    if domain:
        result = await session.execute(
            select(EmailTemplate).where(
                EmailTemplate.use_case == use_case,
                EmailTemplate.recipient_domain_pattern == domain,
            )
        )
        exact = result.scalar_one_or_none()
        if exact is not None:
            return exact

    result = await session.execute(
        select(EmailTemplate).where(
            EmailTemplate.use_case == use_case,
            EmailTemplate.recipient_domain_pattern.is_(None),
        )
    )
    return result.scalar_one_or_none()
