import asyncio
import os
import uuid
from contextlib import contextmanager

import httpx
import pytest
from dms_db_base import build_engine, make_session_factory
from sqlalchemy import text

DSN = os.environ.get(
    "TEST_POSTGRES_DSN",
    "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms",
)
# Erzwingt dieselbe DB für die App-Settings wie für die Test-Fixtures unten -
# sonst testet TestClient(app) unbemerkt an TEST_POSTGRES_DSN vorbei die
# Live-DB, siehe PROGRESS.md "Tooling & Testing". Erstes eigenes Postgres-
# Schema dieses Service überhaupt (P15-S4, Federation-Identität).
os.environ["DMS_POSTGRES_DSN"] = DSN

from auth_service import domain_admins  # noqa: E402
from auth_service.bootstrap import (  # noqa: E402
    DOMAIN_ADMIN_USERS_USERNAME,
    ensure_realm_and_client,
)
from auth_service.license_client import LicenseLimitClient  # noqa: E402
from auth_service.main import app  # noqa: E402
from auth_service.models import Base  # noqa: E402
from auth_service.settings import Settings  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from keycloak import KeycloakAdmin  # noqa: E402

settings = Settings()

# `PUT /approval-config/{action_type}` is self-gated since P32-S1 (ADR 0130,
# `admin.user_management`) - `_bootstrap_domain_admin_role_assignments` below
# runs BEFORE any `TechnicalAccount` exists (it IS the bootstrap), so it
# can't yet reuse a real domain-admin account's id the way
# `everyone_role_without`/`role_assignment_immediate` do further down. A
# dedicated, test-only principal granted via the still-ungated `POST
# /role-assignments` (ADR 0023's chicken-and-egg carve-out) breaks the
# cycle, same pattern as `document-service`'s `ROLE_ADMIN_PRINCIPAL_ID`.
_ROLE_ADMIN_PRINCIPAL_ID = "auth-service-test-role-admin"


def _grant_role_admin_permission(pc: httpx.Client) -> None:
    roles = pc.get("/roles").json()
    role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-users")
    existing = pc.get("/role-assignments", params={"principal_id": _ROLE_ADMIN_PRINCIPAL_ID}).json()
    if any(a["role_id"] == role_id for a in existing):
        return
    response = pc.post(
        "/role-assignments",
        json={
            "principal_type": "user",
            "principal_id": _ROLE_ADMIN_PRINCIPAL_ID,
            "role_id": role_id,
            "resource_id": "root",
        },
    )
    response.raise_for_status()


@pytest.fixture(scope="session", autouse=True)
def _bootstrap():
    ensure_realm_and_client(settings)


@pytest.fixture(scope="session", autouse=True)
def _bootstrap_domain_admin_role_assignments(_bootstrap):
    """Auth-Entkopplung von Keycloak (Phase 18, ADR 0065): Domain-Admin-Konten
    und ihre Rollenzuweisungen entstehen seit P18-S3 in `main.py`s async
    Lifespan statt in `ensure_realm_and_client` oben - anders als das
    frühere Keycloak-Konto (dessen UUID über die gesamte Testsession stabil
    blieb, da `keycloak_admin`-Fixtures nie zwischen Tests aufräumten) bekäme
    `TechnicalAccount.id` sonst bei JEDEM `client`-Fixture-Aufruf eine neue
    Zeile (`technical_account` wird bewusst NICHT mehr pro Test geleert,
    siehe `_clean_tables` unten) - ist `permission.role_assignment.create`
    auf dieser Installation Vier-Augen-pflichtig (reale, bereits angewendete
    Konfiguration), bliebe die allererste Zuweisung sonst für immer auf
    "pending" hängen, da kein Testlauf sie je genehmigt. Dieser Fixture
    umgeht die Genehmigungspflicht EINMALIG, für den allerersten Lifespan-
    Start der gesamten Session (ein Wegwerf-`TestClient(app)`), exakt das,
    was die Reviewer-UI in einer echten Installation manuell täte."""
    with httpx.Client(base_url=settings.permission_service_base_url, timeout=10.0) as pc:
        _grant_role_admin_permission(pc)
        admin_headers = {"X-DMS-Principal": _ROLE_ADMIN_PRINCIPAL_ID}
        config = pc.get("/approval-config/permission.role_assignment.create")
        originally_required = config.status_code == 200 and config.json()["requires_approval"]
        if originally_required:
            pc.put(
                "/approval-config/permission.role_assignment.create",
                json={"requires_approval": False},
                headers=admin_headers,
            )
        with TestClient(app):
            pass
        if originally_required:
            pc.put(
                "/approval-config/permission.role_assignment.create",
                json={"requires_approval": True},
                headers=admin_headers,
            )


@pytest.fixture(autouse=True)
async def _clean_tables():
    eng = build_engine(DSN)
    async with eng.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS auth"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("TRUNCATE auth.federation_identity"))
        await conn.execute(text("TRUNCATE auth.sso_config"))
        await conn.execute(text("TRUNCATE auth.local_signing_key"))
        await conn.execute(text("TRUNCATE auth.ad_group_role_mapping"))
        # Post-Roadmap Phase 39 Session 3 (ADR 0153): `..._rule_group` has a
        # FK onto `..._rule` - Postgres refuses to `TRUNCATE` either alone
        # ("cannot truncate a table referenced in a foreign key
        # constraint"), so both must be listed in the SAME statement.
        await conn.execute(
            text(
                "TRUNCATE auth.ad_group_role_composite_rule_group, "
                "auth.ad_group_role_composite_rule"
            )
        )
        await conn.execute(text("TRUNCATE auth.ad_group_mapping_default_role"))
        # P105-S49: S48's table the same ad-hoc way as main.py's lifespan.
        for statement in (
            "ALTER TABLE auth.tenant_share ALTER COLUMN guest_sub DROP NOT NULL",
            "ALTER TABLE auth.tenant_share ALTER COLUMN guest_username DROP NOT NULL",
            "ALTER TABLE auth.tenant_share ALTER COLUMN guest_email DROP NOT NULL",
            "ALTER TABLE auth.tenant_share ADD COLUMN IF NOT EXISTS guest_group VARCHAR(256)",
            "ALTER TABLE auth.tenant_share ADD COLUMN IF NOT EXISTS guest_group_id VARCHAR(128)",
            "ALTER TABLE auth.tenant_share ADD COLUMN IF NOT EXISTS notice_created_at TIMESTAMPTZ",
            "ALTER TABLE auth.tenant_share ADD COLUMN IF NOT EXISTS notice_revoked_at TIMESTAMPTZ",
            "ALTER TABLE auth.platform_tenant "
            "ADD COLUMN IF NOT EXISTS suspended BOOLEAN NOT NULL DEFAULT false",
        ):
            await conn.execute(text(statement))
        await conn.execute(
            text(
                "TRUNCATE auth.tenant_share, auth.received_share, auth.platform_tenant, "
                "auth.platform_broker"
            )
        )
        # P105-S8 (ADR 0284): the AD/LDAP directory; P105-S9's columns the
        # same ad-hoc way as main.py's lifespan.
        for column in (
            "groups_mirror BOOLEAN NOT NULL DEFAULT false",
            "groups_allow JSON",
            "last_mirror JSON",
            "kerberos_enabled BOOLEAN NOT NULL DEFAULT false",
            "kerberos_realm VARCHAR(256)",
            "kerberos_server_principal VARCHAR(512)",
            "kerberos_keytab VARCHAR(1024)",
        ):
            await conn.execute(
                text(f"ALTER TABLE auth.directory_config ADD COLUMN IF NOT EXISTS {column}")
            )
        await conn.execute(text("TRUNCATE auth.directory_config, auth.directory_user"))
        # P105-S10: SAML identity providers.
        await conn.execute(text("TRUNCATE auth.saml_idp"))
        await conn.execute(
            text(
                "TRUNCATE auth.user_tracking_config, auth.user_tracking_session, "
                "auth.user_tracking_retention_config"
            )
        )
        # Nur Nicht-Domain-Admin-Konten (aktuell also der Superuser) werden
        # pro Test zurückgesetzt - Domain-Admin-Zeilen bleiben bewusst über
        # die gesamte Session stabil, siehe
        # `_bootstrap_domain_admin_role_assignments` oben. Reine
        # `TRUNCATE` kennt kein `WHERE`, daher `DELETE`.
        await conn.execute(
            text("DELETE FROM auth.technical_account WHERE account_type != 'domain-admin'")
        )
    await eng.dispose()
    yield


@pytest.fixture(autouse=True)
def _default_no_license_limit_exceeded(monkeypatch):
    """License limit block (concept 9.3, Post-Roadmap Phase 42 Session 2)
    checks the real running `license-service` - this test environment often
    has no test license installed (or an expired one), which could break
    `POST /users` with a default `403` without this patch. Individual tests
    for the block itself override `is_exceeded` again (see
    `test_license_limit.py`), same pattern as `document-service`'s
    identically named fixture."""

    async def _never_exceeded(self, dimension: str) -> bool:
        return False

    monkeypatch.setattr(LicenseLimitClient, "is_exceeded", _never_exceeded)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
async def session_factory():
    """Auth-Entkopplung von Keycloak (Phase 18, ADR 0063) - für Tests, die
    `superuser.py`/`local_token_issuer.py` direkt gegen die DB testen wollen,
    ohne den vollen FastAPI-Lifespan über `client` zu durchlaufen (z. B.
    `test_consumer.py`, das den NATS-Konsumenten isoliert testet)."""
    eng = build_engine(DSN)
    yield make_session_factory(eng)
    await eng.dispose()


@pytest.fixture
def grant_role():
    """Generic role-assignment helper (Post-Roadmap Phase 41 Session 3,
    fine-grained user tracking, ADR 0157) - grants an arbitrary already-
    seeded domain-admin role to an arbitrary principal at the root
    resource, reusable across capabilities instead of one dedicated
    fixture per role (same underlying call shape as
    `_grant_role_admin_permission` above, just parameterized)."""

    def _grant(principal_id: str, role_name: str) -> None:
        with httpx.Client(base_url=settings.permission_service_base_url, timeout=10.0) as pc:
            roles = pc.get("/roles").json()
            role_id = next(r["id"] for r in roles if r["name"] == role_name)
            existing = pc.get("/role-assignments", params={"principal_id": principal_id}).json()
            if any(a["role_id"] == role_id for a in existing):
                return
            response = pc.post(
                "/role-assignments",
                json={
                    "principal_type": "user",
                    "principal_id": principal_id,
                    "role_id": role_id,
                    "resource_id": "root",
                },
            )
            response.raise_for_status()

    return _grant


@pytest.fixture
def domain_admin_auth_headers(client) -> dict[str, str]:
    """Login als das technische `users-admin`-Konto (4.6, P6-S5) - für alle
    Tests, die `/users` (jetzt hinter der Domäne "Nutzer-/Rechteverwaltung"
    gegated) aufrufen. Setzt voraus, dass `permission-service` erreichbar ist
    (echte Rollenzuweisung beim App-Start, kein Mocking) - die Rollen-
    zuweisung selbst ist bereits durch
    `_bootstrap_domain_admin_role_assignments` (session-weit, einmalig)
    sichergestellt, `technical_account` bleibt seit P18-S3 absichtlich über
    die gesamte Session stabil (siehe dortiger Docstring)."""
    response = client.post(
        "/login",
        json={"username": DOMAIN_ADMIN_USERS_USERNAME, "password": DOMAIN_ADMIN_USERS_USERNAME},
    )
    response.raise_for_status()
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def role_assignment_immediate():
    """Setzt `permission.role_assignment.create`s Vier-Augen-Pflicht (14.2,
    ADR 0060 "Berechtigungsänderung") für die Dauer eines Tests aus und
    stellt den ursprünglichen Wert danach wieder her. Diese laufende
    Installation kann diese Aktion echt Vier-Augen-pflichtig konfiguriert
    haben (z. B. durch ein bereits angewendetes Konfigurationspaket) - Tests,
    die eine Rollenzuweisung sofort wirksam brauchen, dürfen diese reale
    Installationseinstellung nicht dauerhaft überschreiben, nur für ihre
    eigene Laufzeit aussetzen. `PUT /approval-config/{action_type}` ist seit
    P32-S1 (ADR 0130) selbst gegatet - anders als
    `_bootstrap_domain_admin_role_assignments` läuft diese Fixture NACH dem
    Bootstrap, kann also das bereits berechtigte `DOMAIN_ADMIN_USERS_
    USERNAME`-Konto direkt wiederverwenden, gleiches `TechnicalAccount.id`-
    Auflösungsmuster wie `everyone_role_without`."""

    async def _get_account_id() -> str:
        eng = build_engine(DSN)
        try:
            return await domain_admins.get_technical_account_id(
                make_session_factory(eng), DOMAIN_ADMIN_USERS_USERNAME
            )
        finally:
            await eng.dispose()

    admin_headers = {"X-DMS-Principal": asyncio.run(_get_account_id())}
    with httpx.Client(base_url=settings.permission_service_base_url, timeout=10.0) as pc:
        config = pc.get("/approval-config/permission.role_assignment.create")
        originally_required = config.status_code == 200 and config.json()["requires_approval"]
        if originally_required:
            pc.put(
                "/approval-config/permission.role_assignment.create",
                json={"requires_approval": False},
                headers=admin_headers,
            )
        yield
        if originally_required:
            pc.put(
                "/approval-config/permission.role_assignment.create",
                json={"requires_approval": True},
                headers=admin_headers,
            )


@pytest.fixture
def approval_config_override():
    """Generic version of `role_assignment_immediate` above for an
    arbitrary action type (Post-Roadmap Phase 39 Session 3, ADR 0153,
    added for the new `auth.ad_group_role_mapping.*`/
    `auth.ad_group_role_composite_rule.*` action types) - same
    "temporarily override, restore the original value afterward"
    isolation reasoning, but as a reusable context-manager factory
    instead of one fixture per action type. Yields a callable
    `override(action_type, requires_approval=...)`."""

    async def _get_account_id() -> str:
        eng = build_engine(DSN)
        try:
            return await domain_admins.get_technical_account_id(
                make_session_factory(eng), DOMAIN_ADMIN_USERS_USERNAME
            )
        finally:
            await eng.dispose()

    admin_headers = {"X-DMS-Principal": asyncio.run(_get_account_id())}

    @contextmanager
    def _override(action_type: str, *, requires_approval: bool):
        with httpx.Client(base_url=settings.permission_service_base_url, timeout=10.0) as pc:
            config = pc.get(f"/approval-config/{action_type}")
            originally_required = config.status_code == 200 and config.json()["requires_approval"]
            # `required_permission` must be sent through explicitly on every
            # PUT (same documented requirement as `admin-ui`'s
            # `ApprovalSettings.tsx`/`putApprovalConfig` - the backend
            # replaces, not merges, so omitting it here would silently wipe
            # any four-eyes-eligibility restriction already configured for
            # this action_type on a real installation).
            required_permission = (
                config.json().get("required_permission") if config.status_code == 200 else None
            )
            # Phase 79 Session 3 (ADR 0200): both PUTs previously had no
            # `.raise_for_status()` - a failed/slow override (e.g. this
            # call's own dependency chain briefly reaching an unreachable
            # auth-service, see `permission_service.auth_client`'s new
            # short timeout) silently left the override unapplied instead of
            # surfacing as a clear setup error, producing a confusing
            # downstream assertion failure instead ("the timing bug").
            pc.put(
                f"/approval-config/{action_type}",
                json={
                    "requires_approval": requires_approval,
                    "required_permission": required_permission,
                },
                headers=admin_headers,
            ).raise_for_status()
            try:
                yield
            finally:
                pc.put(
                    f"/approval-config/{action_type}",
                    json={
                        "requires_approval": originally_required,
                        "required_permission": required_permission,
                    },
                    headers=admin_headers,
                ).raise_for_status()

    yield _override


@pytest.fixture
def everyone_role_without(client):
    """Post-Roadmap Phase 19 Session 3 (ADR 0068) - erlaubt Tests, gezielt zu
    beweisen, dass `GET /users/lookup`/`GET /users/directory` tatsächlich
    gegen die "everyone"-Rolle (P19-S2, ADR 0067) geprüft werden, nicht nur
    unbedingt durchlaufen: entfernt eine Berechtigung temporär aus der
    geseedeten "everyone"-Rolle, stellt die ursprüngliche Liste danach
    wieder her. `update_role` invalidiert seit dieser Session den Effective-
    Permissions-Cache (siehe `permission_service.repository.update_role`) -
    ohne diesen Fix hätte diese Fixture keine sofortige Wirkung. Seit
    Post-Roadmap Phase 19 Session 6 (ADR 0071) verlangt `PUT /roles/{id}`
    zusätzlich `admin.user_management` per `X-DMS-Principal`-Header - das
    bereits per Bootstrap `domain-admin-users`-berechtigte technische Konto
    deckt das ab, aber `permission-service`s `principal_id` dafür ist die
    `TechnicalAccount.id` (Integer als String), NICHT `DOMAIN_ADMIN_USERS_
    USERNAME` selbst (siehe `main.py`s `ensure_role_assignment(principal_id=
    account_id, ...)`). Bewusst EIGENE Engine statt `app.state.session_
    factory` (an TestClients internen Loop gebunden) - ein async Zugriff
    darauf aus dieser (synchronen, `asyncio.run()`-nutzenden) Fixture heraus
    würde mit "attached to a different loop" fehlschlagen, exakt das bereits
    an anderer Stelle im Projekt dokumentierte asyncpg/pytest-asyncio-Problem
    (siehe reporting-service/tests/test_api.py::poll_env)."""

    async def _get_account_id() -> str:
        eng = build_engine(DSN)
        try:
            return await domain_admins.get_technical_account_id(
                make_session_factory(eng), DOMAIN_ADMIN_USERS_USERNAME
            )
        finally:
            await eng.dispose()

    account_id = asyncio.run(_get_account_id())
    role_management_headers = {"X-DMS-Principal": account_id}
    with httpx.Client(base_url=settings.permission_service_base_url, timeout=10.0) as pc:
        roles = pc.get("/roles").json()
        everyone = next(r for r in roles if r["name"] == "everyone")
        original_permissions = list(everyone["permissions"])

        def _remove(permission: str) -> None:
            pc.put(
                f"/roles/{everyone['id']}",
                json={
                    "description": everyone["description"],
                    "permissions": [p for p in original_permissions if p != permission],
                },
                headers=role_management_headers,
            ).raise_for_status()

        yield _remove

        pc.put(
            f"/roles/{everyone['id']}",
            json={"description": everyone["description"], "permissions": original_permissions},
            headers=role_management_headers,
        ).raise_for_status()


@pytest.fixture
def keycloak_admin():
    admin = KeycloakAdmin(
        server_url=settings.keycloak_base_url,
        username=settings.keycloak_admin_username,
        password=settings.keycloak_admin_password,
        realm_name="master",
        user_realm_name="master",
    )
    admin.change_current_realm(settings.keycloak_realm)
    return admin


@pytest.fixture
def test_user(keycloak_admin):
    """Ein frischer Realm-Nutzer je Test. `firstName`/`lastName` sind nötig,
    sonst löst Keycloaks Default-User-Profile beim Login `VERIFY_PROFILE`
    aus ("Account is not fully set up") statt Tokens auszustellen.
    """
    username = f"test-{uuid.uuid4().hex[:8]}"
    password = "testpass123"
    user_id = keycloak_admin.create_user(
        payload={
            "username": username,
            "enabled": True,
            "email": f"{username}@example.com",
            "emailVerified": True,
            "firstName": "Test",
            "lastName": "User",
            "credentials": [{"type": "password", "value": password, "temporary": False}],
        },
        exist_ok=True,
    )
    yield {"username": username, "password": password}
    keycloak_admin.delete_user(user_id)
