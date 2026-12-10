"""DMS-CLI (Konzept 6.2) - Root-Typer-App. Ein Client gegen das API-Gateway,
konzeptionell an `oc` (OpenShift) orientiert: dieselben Rechte/Sicherungsstufen
wie die Web-UIs, da jeder Aufruf ueber dasselbe Gateway/dieselbe RBAC-Pruefung
laeuft (siehe client.py)."""

from __future__ import annotations

import typer

from dms_cli.client import ApiError, AuthRequiredError
from dms_cli.commands import (
    aktenplan,
    annotations,
    approvals,
    archival,
    audit,
    aussonderung,
    auth,
    batch_scan,
    components,
    config,
    contact,
    deletion_register,
    directory,
    events,
    failures,
    form_letters,
    group,
    handover,
    imports,
    integration_client,
    log_levels,
    mailbox,
    migration,
    monitoring,
    object_type,
    paper,
    permission,
    platform,
    plugin_orchestration,
    preservation,
    query,
    registry,
    reorg,
    retention,
    role,
    saml,
    search_index,
    share,
    signing_authority,
    storage_encryption,
    storage_quotas,
    user,
    value_list,
    vulnerabilities,
    webhook,
    workflow,
)
from dms_cli.commands import (
    license as license_cmd,
)

app = typer.Typer(
    help="DMS-Kommandozeilenwerkzeug (Konzept 6.2) - Client gegen das API-Gateway.",
    no_args_is_help=True,
)


@app.callback()
def main_callback(
    ctx: typer.Context,
    output: str = typer.Option(
        "table", "--output", "-o", help="Ausgabeformat: table (Default) oder json."
    ),
) -> None:
    if output not in ("table", "json"):
        typer.echo("--output muss 'table' oder 'json' sein.", err=True)
        raise typer.Exit(code=2)
    ctx.obj = {"output": output}


auth.register(app)
config.register(app)
query.register(app)
object_type.register(app)
user.register(app)
share.register(app)
role.register(app)
registry.register(app)
workflow.register(app)
archival.register(app)
migration.register(app)
license_cmd.register(app)
plugin_orchestration.register(app)
deletion_register.register(app)
# P96-S2 (ADR 0253 §5): the admin skill's gaps.
permission.register(app)
group.register(app)
monitoring.register(app)
log_levels.register(app)
events.register(app)
components.register(app)
audit.register(app)
vulnerabilities.register(app)
approvals.register(app)
mailbox.register(app)
directory.register(app)
saml.register(app)
aussonderung.register(app)
retention.register(app)
failures.register(app)
annotations.register(app)
form_letters.register(app)
storage_quotas.register(app)
# P105-S59 (ADR 0289): encryption of the stored documents.
storage_encryption.register(app)
search_index.register(app)
batch_scan.register(app)
# P104-S2 (ADR 0279): TR-ESOR evidence-preserving storage.
preservation.register(app)
# P105-S2 (ADR 0283): imports from legacy systems.
imports.register(app)
# P105-S28 (ADR 0287): machine clients for Fachverfahren.
integration_client.register(app)
# P105-S33 (ADR 0287): webhook subscriptions.
webhook.register(app)
# P108-S2 (ADR 0292): value lists.
value_list.register(app)
contact.register(app)
paper.register(app)
signing_authority.register(app)
aktenplan.register(app)
# P107-S2 (ADR 0291): hand-over targets and transfers.
handover.register(app)
# P105-S45 (ADR 0288): the platform's tenants in fleet-management.
platform.register(app)
# P105-S61 (ADR 0289 Decision 7): reorganisation runs.
reorg.register(app)


def run() -> None:
    try:
        app()
    except (ApiError, AuthRequiredError) as exc:
        typer.echo(f"Fehler: {exc}", err=True)
        raise SystemExit(1) from None


if __name__ == "__main__":
    run()
