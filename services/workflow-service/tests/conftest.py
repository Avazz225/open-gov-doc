import os
import uuid

import httpx
import pytest
from dms_db_base import build_engine, make_session_factory
from sqlalchemy import text
from workflow_service.license_client import LicenseStatusClient
from workflow_service.models import Base

DSN = os.environ.get(
    "TEST_POSTGRES_DSN",
    "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms",
)
# Erzwingt dieselbe DB für die App-Settings (liest DMS_POSTGRES_DSN) wie für die
# Test-Fixtures oben - sonst testet TestClient(app) unbemerkt gegen die Live-DB,
# siehe PROGRESS.md "Tooling & Testing".
os.environ["DMS_POSTGRES_DSN"] = DSN
NATS_URL = os.environ.get("TEST_NATS_URL", "nats://localhost:4222")
os.environ["DMS_NATS_URL"] = NATS_URL

# Federation Hub (7.4, P6-S9) - echt gegen den laufenden federation-hub-service
# registriert (kein Mocking, gleiches Prinzip wie permission-service/
# signature-service oben). `workflow_service.main` liest `settings` beim
# Modul-Import einmalig, daher muss dies wie DMS_POSTGRES_DSN/DMS_NATS_URL vor
# jedem `from workflow_service.main import app` gesetzt sein.
FEDERATION_HUB_SERVICE_URL = os.environ.get(
    "TEST_FEDERATION_HUB_SERVICE_URL", "http://localhost:8018"
)
os.environ["DMS_FEDERATION_HUB_BASE_URL"] = FEDERATION_HUB_SERVICE_URL
# Phase 79 Session 3 (ADR 0195/0211's "federation/xdomea-dispatch flake"
# root-caused): `installation_gateway_base_url`'s own default
# (`http://gateway-service:8000`) resolves, from `federation-hub-service`'s
# own point of view (same Docker network), to a PRIVATE address - Phase 60's
# `_validate_callback_base_url` SSRF guard correctly rejects it with `422`,
# which previously left self-registration silently failed
# (`app.state.federation_client = None`) on EVERY test app startup (this
# module sets `DMS_FEDERATION_HUB_BASE_URL` unconditionally above, so
# self-registration is always attempted) and every test depending on it
# failing, misdiagnosed across two ADRs as an intermittent ordering flake
# rather than this deterministic cause. Overridden here to a genuinely
# public, non-reserved address (`8.8.8.8`, same placeholder this project's
# own P78-S1 SSRF tests already use) - passes the guard; nothing here ever
# attempts a real callback delivery to it.
os.environ["DMS_INSTALLATION_GATEWAY_BASE_URL"] = "http://8.8.8.8:8000"
# The test database keeps ONE federation identity and re-registers it with
# the hub on every start (an upsert). Its display name marks it as the
# persistent test identity (P94-S3), so a hub cleanup can tell it from
# per-run leftovers - P91-S5's cleanup revoked it and broke two federation
# tests in the Phase 91 regression.
os.environ["DMS_INSTALLATION_DISPLAY_NAME"] = "workflow-service-tests (dauerhafte Testidentität)"

PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
# Fester Principal statt uuid4() je Testlauf, damit die Rollenzuweisung
# idempotent bleibt (Unique-Constraint auf permission-service-Seite) - echter
# Aufruf gegen den laufenden permission-service (kein Mocking, P6-S6-Retrofit
# für Prozessdefinitionen/Script-Task-Upload, Capability `admin.object_config`).
CONFIG_ADMIN_PRINCIPAL_ID = "workflow-test-config-admin"


@pytest.fixture
def admin_headers() -> dict[str, str]:
    """Fixture statt Modul-Konstanten-Import (siehe PROGRESS.md "Tooling &
    Testing": `from conftest import x` funktioniert mit `--import-mode=importlib`
    nicht zuverlässig über Test-Module hinweg)."""
    return {"X-DMS-Principal": CONFIG_ADMIN_PRINCIPAL_ID}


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


# Task-claim/org-hierarchy access grants (14.2, Post-Roadmap Phase 31 Session
# 10): setting up `SupervisorAssignment`/`Group` fixtures for these tests
# needs `admin.user_management` at permission-service (`_require_role_
# management`), a different capability than `admin.object_config` above.
USERS_ADMIN_PRINCIPAL_ID = "workflow-test-users-admin"


@pytest.fixture
def users_admin_headers() -> dict[str, str]:
    return {"X-DMS-Principal": USERS_ADMIN_PRINCIPAL_ID}


@pytest.fixture(scope="session", autouse=True)
async def _grant_users_admin_permission():
    async with httpx.AsyncClient(base_url=PERMISSION_SERVICE_URL) as client:
        roles = (await client.get("/roles")).json()
        role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-users")
        existing = (
            await client.get("/role-assignments", params={"principal_id": USERS_ADMIN_PRINCIPAL_ID})
        ).json()
        if any(a["role_id"] == role_id for a in existing):
            return
        response = await client.post(
            "/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": USERS_ADMIN_PRINCIPAL_ID,
                "role_id": role_id,
                "resource_id": "root",
            },
        )
        response.raise_for_status()


# Administrative instance operations (P93-S2, ADR 0249 Part A c): capability
# `workflow.instance_modify` from the seeded role
# `domain-admin-workflow-instances`.
INSTANCE_ADMIN_PRINCIPAL_ID = "workflow-test-instance-admin"


@pytest.fixture
def instance_admin_headers() -> dict[str, str]:
    return {"X-DMS-Principal": INSTANCE_ADMIN_PRINCIPAL_ID}


@pytest.fixture(scope="session", autouse=True)
async def _grant_instance_admin_permission():
    async with httpx.AsyncClient(base_url=PERMISSION_SERVICE_URL) as client:
        roles = (await client.get("/roles")).json()
        role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-workflow-instances")
        existing = (
            await client.get(
                "/role-assignments", params={"principal_id": INSTANCE_ADMIN_PRINCIPAL_ID}
            )
        ).json()
        if any(a["role_id"] == role_id for a in existing):
            return
        response = await client.post(
            "/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": INSTANCE_ADMIN_PRINCIPAL_ID,
                "role_id": role_id,
                "resource_id": "root",
            },
        )
        response.raise_for_status()


@pytest.fixture(autouse=True)
def _default_licensed(monkeypatch):
    """Demo-Modus/Sperrverhalten (Konzept 9.3, P9-S2) greift real gegen den
    laufenden registry-service/license-service - in dieser Testumgebung ist
    i. d. R. keine gueltige Lizenz installiert (kein Ausstellungswerkzeug im
    Repo, ADR 0032), was workflow-service ohne diesen Patch standardmaessig
    in den Demo-Modus versetzen und praktisch jeden bestehenden
    Schreib-Endpunkt-Test mit `403` brechen wuerde. Einzelne Tests fuer das
    Gate selbst ueberschreiben `get_status` gezielt wieder (siehe
    test_license_gate.py)."""

    async def _always_licensed(self) -> str:
        return "licensed"

    monkeypatch.setattr(LicenseStatusClient, "get_status", _always_licensed)


@pytest.fixture(autouse=True)
async def _clean_tables():
    eng = build_engine(DSN)
    async with eng.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS workflow"))
        await conn.run_sync(Base.metadata.create_all)
        # `create_all` doesn't add columns to an existing table; the app's
        # lifespan does, but repository tests may run before any app start.
        await conn.execute(
            text(
                "ALTER TABLE workflow.process_instance "
                "ADD COLUMN IF NOT EXISTS waits_on_timer BOOLEAN"
            )
        )
        for column in ("responsible_type VARCHAR(16)", "responsible VARCHAR(256)"):
            await conn.execute(
                text(f"ALTER TABLE workflow.ready_task ADD COLUMN IF NOT EXISTS {column}")
            )
        await conn.execute(
            text(
                "TRUNCATE workflow.process_instance, workflow.process_definition, "
                "workflow.dmn_definition, workflow.business_calendar, "
                "workflow.route_preset CASCADE"
            )
        )
    await eng.dispose()
    # Geschäftskalender-Cache (P14-S5) ist Modul-State in `spiff_adapter.py`,
    # bleibt sonst über Tests hinweg bestehen - nach dem Truncate oben wieder
    # leer, damit jeder Test mit einem sauberen Cache startet.
    from workflow_service import spiff_adapter as _spiff_adapter

    _spiff_adapter.register_business_calendars({}, default_name=None)
    yield


@pytest.fixture
async def engine():
    eng = build_engine(DSN)
    async with eng.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS workflow"))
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
    path = os.path.join(os.path.dirname(__file__), "fixtures", "script_and_manual.bpmn")
    with open(path, encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def no_tasks_bpmn() -> str:
    path = os.path.join(os.path.dirname(__file__), "fixtures", "no_tasks.bpmn")
    with open(path, encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def lanes_bpmn() -> str:
    path = os.path.join(os.path.dirname(__file__), "fixtures", "lanes.bpmn")
    with open(path, encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def boundary_timer_bpmn() -> str:
    """Non-interrupting Boundary-Timer (`cancelActivity="false"`, `PT0.002S`), aus dem
    offiziellen sartography/SpiffWorkflow-Repo (P6-S2, SLA-Zeitüberwachung)."""
    path = os.path.join(os.path.dirname(__file__), "fixtures", "boundary_timer_on_task.bpmn")
    with open(path, encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def signature_task_bpmn() -> str:
    """Ein einzelner Manual Task mit `camunda:properties`-Extension
    `taskType=signature`/`requiredLevel=aes` (3.10, P6-S7) - siehe
    spiff_adapter.py für die CamundaParser-Umstellung, die diese Extensions
    überhaupt sichtbar macht."""
    path = os.path.join(os.path.dirname(__file__), "fixtures", "signature_task.bpmn")
    with open(path, encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def approval_level_dmn() -> str:
    """Eine DMN-1.3-Entscheidungstabelle mit genau einer `<decision
    id="approval-level">` (7.1, P14-S4) - siehe spiff_adapter.py's
    `parse_dmn`/DMN-aware `parse_bpmn`."""
    path = os.path.join(os.path.dirname(__file__), "fixtures", "approval_level.dmn")
    with open(path, encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def business_rule_task_bpmn() -> str:
    """Ein einzelner `bpmn:businessRuleTask` mit `camunda:decisionRef="approval-level"`
    (7.1, P14-S4) - referenziert `approval_level_dmn`."""
    path = os.path.join(os.path.dirname(__file__), "fixtures", "business_rule_task.bpmn")
    with open(path, encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def business_rule_task_unknown_decision_bpmn() -> str:
    """Wie `business_rule_task_bpmn`, aber `camunda:decisionRef` referenziert
    eine nirgends geladene Decision (P14-S4, Fehlerfall)."""
    path = os.path.join(
        os.path.dirname(__file__), "fixtures", "business_rule_task_unknown_decision.bpmn"
    )
    with open(path, encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def multi_decision_dmn() -> str:
    """DMN-Datei mit zwei `<decision>`-Elementen - SpiffWorkflow unterstützt nur
    genau eine je Datei (P14-S4, siehe `spiff_adapter.parse_dmn`)."""
    path = os.path.join(os.path.dirname(__file__), "fixtures", "multi_decision.dmn")
    with open(path, encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def business_days_timer_bpmn() -> str:
    """Ein `intermediateCatchEvent`-Timer, dessen `timeDuration` die neue
    `business_days(0)`-Funktion aufruft (7.1, P14-S5) - `n=0` macht das
    Fälligwerden deterministisch fast sofort testbar, analog zu
    `variable_duration_timer_bpmn`s `PT0.05S`-Muster."""
    path = os.path.join(os.path.dirname(__file__), "fixtures", "business_days_timer.bpmn")
    with open(path, encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def business_days_timer_after_manual_task_bpmn() -> str:
    """Wie `business_days_timer_bpmn`, aber der Timer folgt erst auf einen
    Manual Task (P14-S5) - Grundlage für den Serialisierungs-Rundreise-Test:
    der Timer wird dadurch VOR dem ersten Serialisieren nie erreicht/geprüft
    (`has_fired()` noch nie aufgerufen, kein `event_value` im internen
    Task-Zustand gecacht), `business_days(...)` muss also nach dem
    Deserialisieren tatsächlich neu auswertbar sein."""
    path = os.path.join(
        os.path.dirname(__file__), "fixtures", "business_days_timer_after_manual_task.bpmn"
    )
    with open(path, encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def connector_service_task_bpmn() -> str:
    """Ein einzelner `bpmn:serviceTask` mit `camunda:properties`-Extension
    `taskType=connector_call`/`serviceUrl=...` (7.1, P12-S2) - siehe
    spiff_adapter.py's `ConnectorServiceTask`/`DmsBpmnParser`."""
    path = os.path.join(os.path.dirname(__file__), "fixtures", "connector_service_task.bpmn")
    with open(path, encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def variable_duration_timer_bpmn() -> str:
    """Ein `intermediateCatchEvent`-Timer, dessen `timeDuration` eine
    Prozessvariable referenziert statt eines statischen ISO-Literals (P12-S2,
    Grundlage für migration-service's konfigurierbare Löschfrist, 7.2)."""
    path = os.path.join(os.path.dirname(__file__), "fixtures", "variable_duration_timer.bpmn")
    with open(path, encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def connector_service_task_templated_bpmn() -> str:
    """Wie `connector_service_task_bpmn`, aber `serviceUrl` referenziert
    `{transfer_id}` - Grundlage für migration-service's pro-Instanz
    unterschiedliche Schritt-Endpunkte (P12-S2)."""
    path = os.path.join(
        os.path.dirname(__file__), "fixtures", "connector_service_task_templated.bpmn"
    )
    with open(path, encoding="utf-8") as f:
        return f.read()


DOCUMENT_SERVICE_URL = os.environ.get("TEST_DOCUMENT_SERVICE_URL", "http://localhost:8006")
# `workflow_service.main` reads `settings` once at module import (P32-S2,
# ADR 0130, delegation scope resolution) - must be set like
# `DMS_FEDERATION_HUB_BASE_URL` above before any `from workflow_service.main
# import app`, which happens in individual test files below, not here.
os.environ["DMS_DOCUMENT_SERVICE_BASE_URL"] = DOCUMENT_SERVICE_URL
CASE_SERVICE_URL = os.environ.get("TEST_CASE_SERVICE_URL", "http://localhost:8016")
os.environ["DMS_CASE_SERVICE_BASE_URL"] = CASE_SERVICE_URL
SIGNATURE_SERVICE_URL = os.environ.get("TEST_SIGNATURE_SERVICE_URL", "http://localhost:8017")
AUTH_SERVICE_URL = os.environ.get("TEST_AUTH_SERVICE_URL", "http://localhost:8003")


def _read_sample_pdf() -> bytes:
    """Synchroner Helfer statt `open()` direkt in einer `async def`-Fixture
    (ruff ASYNC230) - reine lokale Dateilesung, keine echte Blockierungsgefahr
    in diesen Tests, aber der Linter unterscheidet nicht danach."""
    path = os.path.join(os.path.dirname(__file__), "fixtures", "sample.pdf")
    with open(path, "rb") as f:
        return f.read()


@pytest.fixture
async def real_signer():
    """Echtes `auth-service`-Konto (kein Mocking) - Grundlage für eine echte,
    beim Signature Service erzeugte Signatur (siehe `real_signature`)."""
    username = f"wf-sig-test-{uuid.uuid4().hex[:8]}"
    async with httpx.AsyncClient(base_url=AUTH_SERVICE_URL) as client:
        token = (
            await client.post("/login", json={"username": "users-admin", "password": "users-admin"})
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        created = (
            await client.post(
                "/users",
                json={
                    "username": username,
                    "email": f"{username}@example.com",
                    "password": "testpass123",
                    "first_name": "Workflow",
                    "last_name": "Signer",
                },
                headers=headers,
            )
        ).json()
        yield username
        await client.delete(f"/users/{created['id']}", headers=headers)


@pytest.fixture
async def real_signature(real_signer):
    """Echtes, gegen document-service + signature-service erzeugtes signiertes
    PDF (kein Mocking von Sibling-Services) - liefert `(document_id,
    signature_id, level)`. Grundlage für den Signature-Task-Gating-Test in
    test_api.py."""
    pdf_bytes = _read_sample_pdf()

    async with httpx.AsyncClient(base_url=DOCUMENT_SERVICE_URL) as doc_client:
        document = (
            await doc_client.post(
                "/documents",
                data={"title": "Workflow-Signatur-Testdokument", "created_by": "alice"},
                files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
                headers={"X-DMS-Principal": "workflow-service-tests"},
            )
        ).json()

    async with httpx.AsyncClient(base_url=SIGNATURE_SERVICE_URL) as sig_client:
        response = await sig_client.post(
            "/signatures",
            json={
                "document_id": document["id"],
                "level": "aes",
                "signer_principal_id": real_signer,
            },
            # Phase 59 Session 3 (ADR 0180): signature-service now requires
            # the caller's own document.write (baseline "everyone" grant
            # for this ordinary document, ADR 0149) AND X-DMS-Username ==
            # signer_principal_id.
            headers={"X-DMS-Principal": "workflow-service-tests", "X-DMS-Username": real_signer},
        )
        response.raise_for_status()
        signature = response.json()

    yield document["id"], signature["id"], signature["level"]


@pytest.fixture
async def real_ses_signature(real_signer):
    """Wie `real_signature`, aber Niveau SES - Grundlage für den
    Mindestniveau-Ablehnungstest (`requiredLevel=aes` in
    `signature_task.bpmn`)."""
    pdf_bytes = _read_sample_pdf()

    async with httpx.AsyncClient(base_url=DOCUMENT_SERVICE_URL) as doc_client:
        document = (
            await doc_client.post(
                "/documents",
                data={"title": "Workflow-SES-Testdokument", "created_by": "alice"},
                files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
                headers={"X-DMS-Principal": "workflow-service-tests"},
            )
        ).json()

    async with httpx.AsyncClient(base_url=SIGNATURE_SERVICE_URL) as sig_client:
        response = await sig_client.post(
            "/signatures",
            json={
                "document_id": document["id"],
                "level": "ses",
                "signer_principal_id": real_signer,
            },
            headers={"X-DMS-Principal": "workflow-service-tests", "X-DMS-Username": real_signer},
        )
        response.raise_for_status()
        signature = response.json()

    yield document["id"], signature["id"], signature["level"]
