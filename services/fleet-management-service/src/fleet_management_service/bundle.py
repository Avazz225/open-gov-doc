"""A tenant's bundle (P105-S45, ADR 0288 Decision 4).

fleet-management doesn't remote-control the cluster (ADR 0038). Creating a
tenant produces what the operator applies:
- the tenant's settings with generated passwords - a Compose env file for the
  development platform and Helm values with the Kubernetes secrets they name;
- the steps that create the tenant's database, NATS account and bucket on the
  shared components (`scripts/platform/tenant-*.sh/.py`).

The passwords are in the bundle only - fleet-management keeps none of them but
the platform key it needs to reach the tenant (stored with the managed
installation, ADR 0037). The bundle is shown once, at creation."""

from __future__ import annotations

import base64
import json
import os
import secrets

# The schemas with their own database role - the same list as
# infra/postgres-init/002-service-roles.sh (a test keeps the two equal).
SCHEMAS = (
    "archival audit auth case contact document favorite federation fleet import integration "
    "folder "
    "license mail_connector migration monitoring notification object_type ocr permission "
    "orchestration query registry reorg rendering reporting search signature storage teamspace "
    "virus_scan workflow"
).split()

COMPONENTS = ("postgres", "nats", "s3", "keycloak")

# Host ports of the development stack (infra/docker-compose.yml defaults); a
# tenant on the development platform gets them plus its offset.
DEV_PORTS = {
    "ADMIN_UI_PORT": 3001, "ALLOY_PORT": 12345, "ARCHIVAL_SERVICE_PORT": 8021,
    "AUDIT_SERVICE_PORT": 8002, "AUTH_SERVICE_PORT": 8003, "AZURITE_BLOB_PORT": 10000,
    "CADVISOR_PORT": 8034, "CASE_SERVICE_PORT": 8016, "CMIS_CONNECTOR_PORT": 8030,
    "CONTACT_SERVICE_PORT": 8039,
    "CONFIG_SERVICE_PORT": 8029, "DOCUMENT_SERVICE_PORT": 8006, "FACHVERFAHREN_SIM_PORT": 8037,
    "FAVORITE_SERVICE_PORT": 8019, "FEDERATION_HUB_SERVICE_PORT": 8018,
    "FLEET_MANAGEMENT_SERVICE_PORT": 8031, "FOLDER_SERVICE_PORT": 8008,
    "GATEWAY_SERVICE_PORT": 8009, "GRAFANA_PORT": 3003, "IMPORT_SERVICE_PORT": 8035,
    "INTEGRATION_SERVICE_PORT": 8036, "LICENSE_SERVICE_PORT": 8023, "LOKI_PORT": 3100,
    "MAIL_CONNECTOR_PORT": 8033, "MAILPIT_SMTP_PORT": 1025, "MAILPIT_UI_PORT": 8025,
    "MAILPIT_POP3_PORT": 1110, "MIGRATION_CONSOLE_PORT": 3004, "MIGRATION_SERVICE_PORT": 8028,
    "MINIO_API_PORT": 9000, "MINIO_CONSOLE_PORT": 9001, "MONITORING_SERVICE_PORT": 8026,
    "NATS_CLIENT_PORT": 4222, "NATS_MONITOR_PORT": 8222, "NOTIFICATION_SERVICE_PORT": 8015,
    "OBJECT_TYPE_SERVICE_PORT": 8007, "OCR_SERVICE_PORT": 8012, "OFFICE_ADDIN_PORT": 3006,
    "OTEL_COLLECTOR_HTTP_PORT": 4318, "PERMISSION_SERVICE_PORT": 8004,
    "PLUGIN_ORCHESTRATION_SERVICE_PORT": 8024, "POSTGRES_PORT": 5432,
    "PROCESS_DESIGNER_PORT": 3002, "PROMETHEUS_PORT": 9090, "QUERY_SERVICE_PORT": 8022,
    "REDIS_PORT": 6379, "REGISTRY_SERVICE_PORT": 8001, "REORG_SERVICE_PORT": 8038,
    "RENDERING_SERVICE_PORT": 8011,
    "REPORTING_SERVICE_PORT": 8020, "REVIEWER_UI_PORT": 3005, "SEARCH_SERVICE_PORT": 8013,
    "SIGNATURE_SERVICE_PORT": 8017, "STORAGE_SERVICE_PORT": 8005, "TEAMSPACE_SERVICE_PORT": 8032,
    "TEMPO_PORT": 3200, "USER_UI_PORT": 3000, "VIRUS_SCAN_SERVICE_PORT": 8010,
    "WEBDAV_CONNECTOR_PORT": 8027, "WORKFLOW_SERVICE_PORT": 8014,
}  # fmt: skip


# The platform's Keycloak port; a tenant's own Keycloak (P105-S50) sits at it
# plus the tenant's offset. Not in DEV_PORTS: a shared-realm tenant keeps it.
KEYCLOAK_DEV_PORT = 8080


def dev_url(port: str, offset: int, host: str = "localhost") -> str:
    """An address of a tenant on the development platform."""
    base = KEYCLOAK_DEV_PORT if port == "KEYCLOAK_PORT" else DEV_PORTS[port]
    return f"http://{host}:{base + offset}"


def _password() -> str:
    return secrets.token_urlsafe(24)


def generate_secrets(tenant: str) -> dict[str, str]:
    """Every password of a new tenant, generated."""
    values = {f"postgres_{schema}": _password() for schema in SCHEMAS}
    values |= {
        "postgres_owner": _password(),
        "postgres_keycloak": _password(),
        "nats": _password(),
        "s3": _password(),
        "keycloak_client": _password(),
        "keycloak_admin_client": _password(),
        # P105-S50: the master admin of a dedicated Keycloak (Compose only).
        "keycloak_admin": _password(),
        "platform_key": _password(),
        "directory_credentials_key": base64.b64encode(os.urandom(32)).decode(),
    }
    return values


def names(tenant: str) -> dict[str, str]:
    """What the tenant is called on the shared components."""
    prefix = tenant.replace("-", "_")
    return {
        "database": f"dms_{prefix}",
        "role_prefix": f"{prefix}_",
        "nats_user": tenant,
        "bucket": f"{tenant}-dms-storage",
        "s3_access_key": f"{tenant}-storage",
        "keycloak_client": f"{tenant}-dms-api",
        "keycloak_admin_client": f"{tenant}-auth-admin",
    }


def compose_env(
    tenant: str,
    display_name: str,
    passwords: dict[str, str],
    *,
    realm: str,
    port_offset: int,
    platform_url_host: str = "localhost",
    keycloak_dedicated: bool = False,
) -> str:
    """The tenant's env file for the development platform
    (`scripts/platform/tenant-up.sh`): Postgres, NATS and S3 shared, Keycloak
    shared or - since P105-S50 - the tenant's own (realm `dms`, its own
    master admin, reachable at the tenant's offset port)."""
    n = names(tenant)
    gateway_port = DEV_PORTS["GATEWAY_SERVICE_PORT"] + port_offset
    ui = DEV_PORTS["USER_UI_PORT"] + port_offset
    admin_ui = DEV_PORTS["ADMIN_UI_PORT"] + port_offset
    gateway = f"http://{platform_url_host}:{gateway_port}"
    lines = [
        f"# Tenant {tenant!r} on the development platform - generated by fleet-management",
        "# (P105-S45). Holds the tenant's passwords: keep it like a secret.",
        "",
        f"DMS_TENANT_ID={tenant}",
        "COMPOSE_PROFILES=ocr",
        f"DMS_INSTALLATION_ID=tenant-{tenant}",
        f"DMS_INSTALLATION_DISPLAY_NAME={display_name}",
        "DMS_OTEL_EXPORTER_ENDPOINT=",
        "FEDERATION_HUB_BUNDLED=false",
        "",
        *(
            [
                "KEYCLOAK_DEDICATED=true",
                "KEYCLOAK_REALM=dms",
                "KEYCLOAK_TENANT=",
                f"DMS_PLATFORM_TENANT={tenant}",
                "KEYCLOAK_CLIENT_ID=dms-api",
                f"AUTH_SERVICE_CLIENT_SECRET={passwords['keycloak_client']}",
                "KEYCLOAK_ADMIN_CLIENT_ID=",
                "KEYCLOAK_ADMIN_CLIENT_SECRET=",
                f"KEYCLOAK_PORT={KEYCLOAK_DEV_PORT + port_offset}",
                "KEYCLOAK_ADMIN=admin",
                f"KEYCLOAK_ADMIN_PASSWORD={passwords['keycloak_admin']}",
            ]
            if keycloak_dedicated
            else [
                f"KEYCLOAK_REALM={realm}",
                f"KEYCLOAK_TENANT={tenant}",
                f"KEYCLOAK_CLIENT_ID={n['keycloak_client']}",
                f"AUTH_SERVICE_CLIENT_SECRET={passwords['keycloak_client']}",
                f"KEYCLOAK_ADMIN_CLIENT_ID={n['keycloak_admin_client']}",
                f"KEYCLOAK_ADMIN_CLIENT_SECRET={passwords['keycloak_admin_client']}",
                "KEYCLOAK_PORT=8080",
                "KEYCLOAK_ADMIN=",
                "KEYCLOAK_ADMIN_PASSWORD=",
            ]
        ),
        f"DMS_TENANT_GATEWAY_URL=http://{platform_url_host}:{gateway_port}",
        f"DMS_FLEET_AGENT_API_KEY={passwords['platform_key']}",
        f"DIRECTORY_CREDENTIALS_KEY={passwords['directory_credentials_key']}",
        "",
        f"NATS_URL=nats://{n['nats_user']}:{passwords['nats']}@nats:4222",
        "S3_ENDPOINT=http://minio:9000",
        f"S3_BUCKET={n['bucket']}",
        f"S3_ACCESS_KEY={n['s3_access_key']}",
        f"S3_SECRET_KEY={passwords['s3']}",
        'STORAGE_SERVICE_TARGETS=[{"id":"s3","type":"s3","endpoint_url":"${S3_ENDPOINT}",'
        '"access_key":"${S3_ACCESS_KEY}","secret_key":"${S3_SECRET_KEY}","bucket":"${S3_BUCKET}",'
        '"region":"us-east-1"},{"id":"archive","type":"local","base_path":"/data/archive",'
        '"role":"archive"}]',
        "STORAGE_SERVICE_WRITE_STRATEGY=primary_async",
        "",
        f"POSTGRES_DB={n['database']}",
        f"POSTGRES_ROLE_PREFIX={n['role_prefix']}",
        f"POSTGRES_USER={n['role_prefix']}owner",
        f"POSTGRES_PASSWORD={passwords['postgres_owner']}",
        f"POSTGRES_PASSWORD_OWNER={passwords['postgres_owner']}",
        f"KC_DB_USERNAME={n['role_prefix']}keycloak",
        f"KC_DB_PASSWORD={passwords['postgres_keycloak']}",
        f"POSTGRES_PASSWORD_KEYCLOAK={passwords['postgres_keycloak']}",
    ]
    lines += [f"POSTGRES_PASSWORD_{s.upper()}={passwords[f'postgres_{s}']}" for s in SCHEMAS]
    lines += [""]
    lines += [
        f"{key}={port + port_offset}" for key, port in DEV_PORTS.items() if key != "KEYCLOAK_PORT"
    ]
    lines += [
        "",
        f"USER_UI_PUBLIC_BASE_URL=http://{platform_url_host}:{ui}",
        f"ADMIN_UI_PUBLIC_BASE_URL=http://{platform_url_host}:{admin_ui}",
        f"DMS_ODATA_PUBLIC_URL={gateway}/api/integration-service/odata",
        f"DMS_ODATA_LINK_BASE_URL=http://{platform_url_host}:{ui}",
        f"REPORTING_SERVICE_GATEWAY_BASE_URL=http://{platform_url_host}:{gateway_port}",
    ]
    # The UIs talk to the tenant's own gateway (built in with
    # `tenant-up.sh --with-ui`), and that gateway admits their origins -
    # missing until P105-S49, so a fleet-created tenant's UIs called the
    # platform's gateway.
    ui_ports = {
        "USER_UI": "USER_UI_PORT",
        "ADMIN_UI": "ADMIN_UI_PORT",
        "PROCESS_DESIGNER": "PROCESS_DESIGNER_PORT",
        "MIGRATION_CONSOLE": "MIGRATION_CONSOLE_PORT",
        "REVIEWER_UI": "REVIEWER_UI_PORT",
        "OFFICE_ADDIN": "OFFICE_ADDIN_PORT",
    }
    lines += [f"{app}_GATEWAY_BASE_URL={gateway}" for app in ui_ports]
    origins = [
        f'"http://{platform_url_host}:{DEV_PORTS[port] + port_offset}"'
        for port in ui_ports.values()
    ]
    lines += [f"GATEWAY_SERVICE_CORS_ALLOWED_ORIGINS=[{','.join(origins)}]"]
    return "\n".join(lines) + "\n"


def helm(
    tenant: str,
    display_name: str,
    passwords: dict[str, str],
    components: dict[str, str],
    *,
    realm: str,
    platform: dict[str, str],
) -> tuple[dict, list[dict]]:
    """Helm values for the tenant's release (`infra/k8s/dms`) and the
    Kubernetes secrets they reference. A dedicated component stays bundled."""
    n = names(tenant)
    values: dict = {
        "global": {"installationId": f"tenant-{tenant}", "installationDisplayName": display_name}
    }
    secret_list: list[dict] = []

    def secret(name: str, data: dict[str, str]) -> str:
        secret_list.append({"name": name, "stringData": data})
        return name

    if components["postgres"] == "shared":
        values["postgresql"] = {
            "enabled": False,
            "rolePrefix": n["role_prefix"],
            "external": {
                "host": platform["postgres_host"],
                "port": 5432,
                "database": n["database"],
                "username": f"{n['role_prefix']}owner",
                "existingSecret": secret(
                    f"{tenant}-postgres-owner", {"postgres-password": passwords["postgres_owner"]}
                ),
                "serviceRoles": True,
            },
            "serviceExistingSecrets": {
                schema: secret(
                    f"{tenant}-postgres-{schema.replace('_', '-')}",
                    {"postgres-password": passwords[f"postgres_{schema}"]},
                )
                for schema in SCHEMAS
            },
        }
        if components["keycloak"] == "dedicated":
            values["postgresql"]["external"] |= {
                "keycloakUsername": f"{n['role_prefix']}keycloak",
                "keycloakExistingSecret": secret(
                    f"{tenant}-postgres-keycloak",
                    {"postgres-password": passwords["postgres_keycloak"]},
                ),
            }
    if components["nats"] == "shared":
        url = f"nats://{n['nats_user']}:{passwords['nats']}@{platform['nats_host']}:4222"
        values["nats"] = {
            "enabled": False,
            "external": {"existingSecret": secret(f"{tenant}-nats", {"url": url})},
        }
    if components["s3"] == "shared":
        targets = [
            {
                "id": "s3",
                "type": "s3",
                "endpoint_url": platform["s3_endpoint"],
                "access_key": n["s3_access_key"],
                "secret_key": passwords["s3"],
                "bucket": n["bucket"],
                "region": "us-east-1",
            }
        ]
        values["minio"] = {"enabled": False, "external": {"endpoint": platform["s3_endpoint"]}}
        values["storageService"] = {
            "targetsExistingSecret": secret(
                f"{tenant}-storage-targets", {"targets": json.dumps(targets)}
            )
        }
    if components["keycloak"] == "shared":
        values["keycloak"] = {
            "enabled": False,
            "external": {"baseUrl": platform["keycloak_url"], "realm": realm},
            "clientId": n["keycloak_client"],
            "clientSecretExistingSecret": secret(
                f"{tenant}-keycloak-client", {"client-secret": passwords["keycloak_client"]}
            ),
            "tenant": tenant,
            "tenantAdminExistingSecret": secret(
                f"{tenant}-keycloak-tenant",
                {
                    "client-secret": passwords["keycloak_admin_client"],
                    "platform-key": passwords["platform_key"],
                },
            ),
        }
    # P105-S51 (ADR 0288 Decision 6): NetworkPolicies on, and the shared
    # components reachable on their ports only - from the platform's
    # namespace, nothing else of it.
    # Keycloak also on 8443: its HTTPS port once the platform runs it with TLS
    # (P105-S57, ADR 0289 Decision 2).
    ports = {"postgres": [5432], "nats": [4222], "s3": [9000, 443], "keycloak": [8080, 8443]}
    namespace = platform.get("namespace", "platform")
    values["networkPolicy"] = {
        "enabled": True,
        "sharedComponents": [
            {
                "name": name,
                "namespaceSelector": {"kubernetes.io/metadata.name": namespace},
                "ports": ports[name],
            }
            for name in COMPONENTS
            if components[name] == "shared"
        ],
    }
    return values, secret_list


def steps(
    tenant: str, components: dict[str, str], *, compose: bool, template: bool = False
) -> list[str]:
    """What the operator runs, in this order, with the tenant's env file
    saved as `infra/platform/tenants/<tenant>.env` - commands only; the
    clients (admin-ui, CLI) explain them in their own language. The shared
    Keycloak needs no step: fleet-management set it up already."""
    env = f"infra/platform/tenants/{tenant}.env"
    result = []
    if components["postgres"] == "shared":
        result.append(f"PLATFORM_POSTGRES_PASSWORD=… scripts/platform/tenant-postgres.sh {env}")
    if components["nats"] == "shared":
        result.append(f".venv/bin/python scripts/platform/tenant-nats.py add {env}")
    if components["s3"] == "shared":
        result.append(f"PLATFORM_S3_ROOT_PASSWORD=… scripts/platform/tenant-s3.sh {env}")
    if compose:
        result.append(f"scripts/platform/tenant-up.sh {env}")
    else:
        result.append(
            f"kubectl apply -f {tenant}-secrets.yaml && "
            f"helm install {tenant} infra/k8s/dms -f {tenant}-values.yaml"
        )
    if template:
        result.append(f"dms platform tenant template-apply {tenant}")
    if components["keycloak"] == "dedicated":
        # P105-S50: people of the platform's other tenants and of this one
        # sign in at each other through the platform realm.
        result.append(f"dms platform tenant broker-apply {tenant}")
    return result


def removal_steps(tenant: str, components: dict[str, str]) -> list[str]:
    """Commands only, like `steps`; on Kubernetes the first is
    `helm uninstall <tenant>` instead."""
    env = f"infra/platform/tenants/{tenant}.env"
    result = [f"scripts/platform/tenant-up.sh {env} down -v"]
    if components["postgres"] == "shared":
        result.append(
            f"PLATFORM_POSTGRES_PASSWORD=… scripts/platform/tenant-postgres.sh {env} --drop"
        )
    if components["nats"] == "shared":
        result.append(f".venv/bin/python scripts/platform/tenant-nats.py remove {env}")
    if components["s3"] == "shared":
        result.append(f"PLATFORM_S3_ROOT_PASSWORD=… scripts/platform/tenant-s3.sh {env} --drop")
    return result
