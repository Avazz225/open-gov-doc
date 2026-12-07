from dms_common import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "reorg-service"

    postgres_dsn: str = "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms"

    monitoring_service_base_url: str = "http://localhost:8026"
    permission_service_base_url: str = "http://localhost:8004"
    folder_service_base_url: str = "http://localhost:8003"
    document_service_base_url: str = "http://localhost:8002"
    case_service_base_url: str = "http://localhost:8016"

    # The run loop (like import-service): how often planned or queued runs
    # are looked for, and when a run whose worker stopped reporting is taken
    # over by another replica.
    run_poll_interval_seconds: float = 2.0
    run_poll_initial_delay_seconds: float = 2.0
    run_stale_after_seconds: float = 300.0
    # False in tests that drive the run loop themselves.
    run_loop_enabled: bool = True

    # Items per batch (the progress is committed after each) and how many
    # objects are re-assigned at the same time - each one call to the owning
    # service (P105-S62 measures and tunes both against NRW's volume).
    batch_size: int = 200
    concurrency: int = 8
    upstream_timeout_seconds: float = 60.0
