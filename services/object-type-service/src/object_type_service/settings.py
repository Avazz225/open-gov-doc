from dms_common import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "object-type-service"

    postgres_dsn: str = "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms"

    monitoring_service_base_url: str = "http://localhost:8026"

    # RBAC (Post-Roadmap Phase 38 Session 3) - object type/layout/
    # kennzeichen-config mutation previously had NO permission check at
    # all.
    permission_service_base_url: str = "http://localhost:8004"
    # P108-S5 (ADR 0292): checks `contact` attributes.
    contact_service_base_url: str = "http://localhost:8039"
