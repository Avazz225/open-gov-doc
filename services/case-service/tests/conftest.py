import os

import httpx
import pytest
from case_service.models import Base
from dms_db_base import build_engine, make_session_factory
from sqlalchemy import text

DSN = os.environ.get(
    "TEST_POSTGRES_DSN",
    "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms",
)
# Erzwingt dieselbe DB für die App-Settings (liest DMS_POSTGRES_DSN) wie für die
# Test-Fixtures oben - sonst testet TestClient(app) unbemerkt gegen die Live-DB,
# siehe PROGRESS.md "Tooling & Testing".
os.environ["DMS_POSTGRES_DSN"] = DSN
# Attribute-level pseudonymization vault (5.2, Phase 58 Session 1) - a
# dev-only placeholder key distinct from document-service's/folder-
# service's own (see `settings.py`'s docstring for why a separate key),
# `setdefault` so a real CI-provided key still takes precedence.
os.environ.setdefault(
    "DMS_ATTRIBUTE_PSEUDONYMIZATION_KEY", "Y2FzZS1zZXJ2aWNlLXBzZXVkb255bS1rZXktMzIxMTI="
)
NATS_URL = os.environ.get("TEST_NATS_URL", "nats://localhost:4222")
os.environ["DMS_NATS_URL"] = NATS_URL

WORKFLOW_SERVICE_URL = os.environ.get("TEST_WORKFLOW_SERVICE_URL", "http://localhost:8014")
DOCUMENT_SERVICE_URL = os.environ.get("TEST_DOCUMENT_SERVICE_URL", "http://localhost:8006")
OBJECT_TYPE_SERVICE_URL = os.environ.get("TEST_OBJECT_TYPE_SERVICE_URL", "http://localhost:8007")
PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
os.environ["DMS_WORKFLOW_SERVICE_BASE_URL"] = WORKFLOW_SERVICE_URL
os.environ["DMS_DOCUMENT_SERVICE_BASE_URL"] = DOCUMENT_SERVICE_URL
os.environ["DMS_OBJECT_TYPE_SERVICE_BASE_URL"] = OBJECT_TYPE_SERVICE_URL
os.environ["DMS_PERMISSION_SERVICE_BASE_URL"] = PERMISSION_SERVICE_URL

# Fester Principal statt uuid4() je Testlauf, damit die Rollenzuweisung
# idempotent bleibt (Unique-Constraint auf permission-service-Seite) - echter
# Aufruf gegen den laufenden permission-service (kein Mocking). Seit P6-S6
# verlangt workflow-service's `POST /process-definitions` die Capability
# `admin.object_config` (siehe workflow-service/tests/conftest.py, gleiches
# Muster hier dupliziert statt geteilt, da beide Services unabhängig
# testbar bleiben sollen).
CONFIG_ADMIN_PRINCIPAL_ID = "case-service-test-config-admin"
# Post-Roadmap Phase 19 Session 6 (ADR 0071): `PUT /roles/{id}` verlangt seit
# dieser Session `admin.user_management` - separates Testprincipal, da
# `CONFIG_ADMIN_PRINCIPAL_ID` oben nur `domain-admin-config`
# (`admin.object_config`) hält, siehe `everyone_role_without` unten.
ROLE_ADMIN_PRINCIPAL_ID = "case-service-test-role-admin"
# Records quarantine (14.2, ADR 0116), since Post-Roadmap Phase 36 Session 2
# - case-service now surfaces document-level quarantine status per
# reference, tested here via real calls against the live document-service
# (no mocking) - a separate principal, since this capability is
# domain-separated from `admin.object_config`/`admin.user_management`.
RECORDS_QUARANTINE_ADMIN_PRINCIPAL_ID = "case-service-test-records-quarantine-admin"


@pytest.fixture
def workflow_admin_headers() -> dict[str, str]:
    return {"X-DMS-Principal": CONFIG_ADMIN_PRINCIPAL_ID}


@pytest.fixture
def role_admin_headers() -> dict[str, str]:
    """`admin.user_management`-Principal (ADR 0071) - für Tests, die selbst
    Rollen/Rollenzuweisungen gegen permission-service anlegen (Post-Roadmap
    Phase 35 Session 2, ADR 0144: Fall-spezifische RoleAssignments)."""
    return {"X-DMS-Principal": ROLE_ADMIN_PRINCIPAL_ID}


@pytest.fixture
def records_quarantine_admin_headers() -> dict[str, str]:
    """`admin.records_quarantine`-Principal (ADR 0116) - for tests that set/
    release a real records quarantine directly against the live-running
    document-service, then confirm case-service's own `GET .../documents`
    reflects it (Post-Roadmap Phase 36 Session 2)."""
    return {"X-DMS-Principal": RECORDS_QUARANTINE_ADMIN_PRINCIPAL_ID}


# RBAC (Post-Roadmap Phase 19 Session 5, ADR 0070) - case-service prüft seit
# dieser Session `case.read`/`case.write` gegen permission-service. Die
# "everyone"-Gruppe (ADR 0067) gewährt beides standardmäßig jedem
# authentifizierten Principal - kein spezielles Rollen-Setup für den
# Positivfall nötig, nur ein nicht-leerer `X-DMS-Principal`.
CASE_TEST_PRINCIPAL_ID = "case-service-tests"


@pytest.fixture
def case_headers() -> dict[str, str]:
    return {"X-DMS-Principal": CASE_TEST_PRINCIPAL_ID}


@pytest.fixture
def everyone_role_without():
    """Entfernt eine Berechtigung temporär aus der geseedeten "everyone"-
    Rolle, um den Negativpfad (fehlende Berechtigung -> 403) zu beweisen -
    stellt die ursprüngliche Liste danach wieder her. Gleiches Muster wie
    `auth-service/tests/conftest.py::everyone_role_without`, hier dupliziert
    statt geteilt (beide Services unabhängig testbar, Projektkonvention).
    Seit Post-Roadmap Phase 19 Session 6 (ADR 0071) verlangt `PUT
    /roles/{id}` zusätzlich `admin.user_management` per `X-DMS-Principal`
    (siehe `_grant_role_admin_permission` unten)."""
    role_management_headers = {"X-DMS-Principal": ROLE_ADMIN_PRINCIPAL_ID}
    with httpx.Client(base_url=PERMISSION_SERVICE_URL, timeout=10.0) as pc:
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


@pytest.fixture(scope="session", autouse=True)
async def _grant_config_admin_permission():
    async with httpx.AsyncClient(base_url=PERMISSION_SERVICE_URL) as client:
        roles = (await client.get("/roles")).json()
        role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-config")
        existing = (
            await client.get(
                "/role-assignments", params={"principal_id": CONFIG_ADMIN_PRINCIPAL_ID}
            )
        ).json()
        if any(a["role_id"] == role_id for a in existing):
            return
        response = await client.post(
            "/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": CONFIG_ADMIN_PRINCIPAL_ID,
                "role_id": role_id,
                "resource_id": "root",
            },
        )
        response.raise_for_status()


RETENTION_ADMIN_PRINCIPAL_ID = "case-service-test-retention-admin"


@pytest.fixture(scope="session", autouse=True)
async def _grant_retention_permission():
    """P106-S3 (ADR 0290): `GET /deletion-register` needs deletion or
    retention administration."""
    async with httpx.AsyncClient(base_url=PERMISSION_SERVICE_URL) as client:
        roles = (await client.get("/roles")).json()
        role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-retention")
        existing = (
            await client.get(
                "/role-assignments", params={"principal_id": RETENTION_ADMIN_PRINCIPAL_ID}
            )
        ).json()
        if any(a["role_id"] == role_id for a in existing):
            return
        response = await client.post(
            "/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": RETENTION_ADMIN_PRINCIPAL_ID,
                "role_id": role_id,
                "resource_id": "root",
            },
        )
        response.raise_for_status()


PSEUDONYMIZATION_ADMIN_PRINCIPAL_ID = "case-service-test-pseudonymization-admin"


@pytest.fixture(scope="session", autouse=True)
async def _grant_pseudonymization_permission():
    """Phase 58 Session 1 (mirrors document-service's ADR 0156): `POST
    .../attributes/{name}/pseudonymize` requires `admin.attribute_
    pseudonymization` - same global role, reused across services."""
    async with httpx.AsyncClient(base_url=PERMISSION_SERVICE_URL) as client:
        roles = (await client.get("/roles")).json()
        role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-pseudonymization")
        existing = (
            await client.get(
                "/role-assignments", params={"principal_id": PSEUDONYMIZATION_ADMIN_PRINCIPAL_ID}
            )
        ).json()
        if any(a["role_id"] == role_id for a in existing):
            return
        response = await client.post(
            "/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": PSEUDONYMIZATION_ADMIN_PRINCIPAL_ID,
                "role_id": role_id,
                "resource_id": "root",
            },
        )
        response.raise_for_status()


PII_REVEAL_ADMIN_PRINCIPAL_ID = "case-service-test-pii-reveal-admin"


@pytest.fixture(scope="session", autouse=True)
async def _grant_pii_reveal_permission():
    """Phase 58 Session 1: `POST .../attributes/{name}/reveal` requires
    `admin.attribute_reveal` - deliberately a separate capability/principal
    from pseudonymization above, same reasoning as document-service."""
    async with httpx.AsyncClient(base_url=PERMISSION_SERVICE_URL) as client:
        roles = (await client.get("/roles")).json()
        role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-pii-reveal")
        existing = (
            await client.get(
                "/role-assignments", params={"principal_id": PII_REVEAL_ADMIN_PRINCIPAL_ID}
            )
        ).json()
        if any(a["role_id"] == role_id for a in existing):
            return
        response = await client.post(
            "/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": PII_REVEAL_ADMIN_PRINCIPAL_ID,
                "role_id": role_id,
                "resource_id": "root",
            },
        )
        response.raise_for_status()


@pytest.fixture(scope="session", autouse=True)
async def _grant_role_admin_permission():
    """Post-Roadmap Phase 19 Session 6 (ADR 0071): `PUT /roles/{id}`
    verlangt seither `admin.user_management` - gleiches Idempotenz-Muster
    wie `_grant_config_admin_permission` oben, nur mit `domain-admin-users`
    statt `domain-admin-config`."""
    async with httpx.AsyncClient(base_url=PERMISSION_SERVICE_URL) as client:
        roles = (await client.get("/roles")).json()
        role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-users")
        existing = (
            await client.get("/role-assignments", params={"principal_id": ROLE_ADMIN_PRINCIPAL_ID})
        ).json()
        if any(a["role_id"] == role_id for a in existing):
            return
        response = await client.post(
            "/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": ROLE_ADMIN_PRINCIPAL_ID,
                "role_id": role_id,
                "resource_id": "root",
            },
        )
        response.raise_for_status()


@pytest.fixture(scope="session", autouse=True)
async def _grant_records_quarantine_admin_permission():
    """Records quarantine (14.2, ADR 0116) - same idempotent grant pattern
    as `_grant_config_admin_permission` above, role `domain-admin-records-
    quarantine` (capability `admin.records_quarantine`)."""
    async with httpx.AsyncClient(base_url=PERMISSION_SERVICE_URL) as client:
        roles = (await client.get("/roles")).json()
        role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-records-quarantine")
        existing = (
            await client.get(
                "/role-assignments", params={"principal_id": RECORDS_QUARANTINE_ADMIN_PRINCIPAL_ID}
            )
        ).json()
        if any(a["role_id"] == role_id for a in existing):
            return
        response = await client.post(
            "/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": RECORDS_QUARANTINE_ADMIN_PRINCIPAL_ID,
                "role_id": role_id,
                "resource_id": "root",
            },
        )
        response.raise_for_status()


@pytest.fixture(autouse=True)
async def _clean_tables():
    eng = build_engine(DSN)
    async with eng.begin() as conn:
        # "case" ist ein reserviertes SQL-Schluesselwort - rohe SQL-Strings
        # muessen es selbst quoten (siehe models.py-Kommentar).
        await conn.execute(text('CREATE SCHEMA IF NOT EXISTS "case"'))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text('TRUNCATE "case".case_document_reference, "case".cases CASCADE'))
        await conn.execute(text('TRUNCATE "case".case_archival_config'))
        # Vorgangsnummer (2.5, P15-S3) - beide ebenfalls Singleton-/Zähler-
        # Zeilen, sonst leckt z. B. ein per Test geänderter Format-String in
        # nachfolgende Testläufe (gleiches Vergessen wie ursprünglich bei
        # case_archival_config oben, hier von Anfang an mitgezogen).
        await conn.execute(text('TRUNCATE "case".case_number_config'))
        await conn.execute(text('TRUNCATE "case".case_sequence'))
        # Deletion register for cases (P89-S2).
        await conn.execute(text('TRUNCATE "case".case_deletion_register_entry'))
    await eng.dispose()
    yield


@pytest.fixture
async def engine():
    eng = build_engine(DSN)
    async with eng.begin() as conn:
        await conn.execute(text('CREATE SCHEMA IF NOT EXISTS "case"'))
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest.fixture
async def session(engine):
    factory = make_session_factory(engine)
    async with factory() as s:
        yield s


@pytest.fixture
def manual_task_bpmn() -> str:
    """Prozess mit paralleler Script-/Manual-Task (aus dem offiziellen
    sartography/SpiffWorkflow-Repo, bereits als workflow-service-Fixture
    verifiziert) - erreicht den Endzustand erst nach Abschluss der
    Manual Task, geeignet um `workflow.instance.completed` gezielt nach dem
    Anlegen der Referenzen auszuloesen statt bereits beim Instanzstart."""
    path = os.path.join(os.path.dirname(__file__), "fixtures", "script_and_manual.bpmn")
    with open(path, encoding="utf-8") as f:
        return f.read()
