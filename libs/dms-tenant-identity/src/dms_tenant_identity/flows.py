"""The realm's browser flow with SPNEGO (P105-S11, moved in P105-S45 so the
platform can switch Kerberos for a shared realm)."""

from __future__ import annotations

from keycloak import KeycloakAdmin

_KERBEROS_FLOW_ALIAS = "dms-browser-kerberos"


def ensure_spnego_browser_flow(admin: KeycloakAdmin, realm: str) -> None:
    """The realm's browser flow with SPNEGO as an alternative to the form -
    shared by the Kerberos federation of ADR 0062 and, since P105-S11, the
    directory's Kerberos (ADR 0284 Decision 5). Without a valid ticket the
    browser simply gets the form."""
    existing_flows = admin.get_authentication_flows()
    if not any(flow.get("alias") == _KERBEROS_FLOW_ALIAS for flow in existing_flows):
        admin.copy_authentication_flow(
            payload={"newName": _KERBEROS_FLOW_ALIAS}, flow_alias="browser"
        )

    executions = admin.get_authentication_flow_executions(_KERBEROS_FLOW_ALIAS)
    kerberos_execution = next((e for e in executions if e.get("providerId") == "auth-spnego"), None)
    if kerberos_execution is not None and kerberos_execution.get("requirement") != "ALTERNATIVE":
        kerberos_execution["requirement"] = "ALTERNATIVE"
        admin.update_authentication_flow_executions(kerberos_execution, _KERBEROS_FLOW_ALIAS)

    admin.update_realm(realm, payload={"browserFlow": _KERBEROS_FLOW_ALIAS})


def reset_browser_flow(admin: KeycloakAdmin, realm: str) -> None:
    """Back to Keycloak's plain browser flow when no Kerberos is configured
    any more (P105-S11)."""
    if admin.get_realm(realm).get("browserFlow") == _KERBEROS_FLOW_ALIAS:
        admin.update_realm(realm, payload={"browserFlow": "browser"})
