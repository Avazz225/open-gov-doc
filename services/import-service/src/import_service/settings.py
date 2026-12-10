from dms_common import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "import-service"

    postgres_dsn: str = "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms"

    monitoring_service_base_url: str = "http://localhost:8026"
    permission_service_base_url: str = "http://localhost:8004"
    folder_service_base_url: str = "http://localhost:8003"
    document_service_base_url: str = "http://localhost:8002"
    object_type_service_base_url: str = "http://localhost:8001"
    # The user directory, to check mapped users (needs the role
    # `service-user-lookup` for import-service; without it users stay
    # unchecked).
    auth_service_base_url: str = "http://localhost:8010"
    # P108-S5b (ADR 0292): contacts received with xdomea records.
    contact_service_base_url: str = "http://localhost:8039"
    # P108-S6b: the value list of paper items' locations (as document-service).
    paper_location_value_list: str = "Standorte"

    # Server paths a run may read from (ADR 0283 Decision 6): a file share
    # mounted into the container. Empty = no mounted sources, only ZIP and
    # CLI uploads. Anything outside these roots, also through a symlink or
    # `..`, is refused.
    import_allowed_roots: list[str] = []
    # Where uploaded ZIPs and CLI files are unpacked, one directory per run.
    workspace_dir: str = "/var/lib/import-service/work"
    # ZIP limits: the upload itself, the unpacked total (zip bombs) and the
    # number of entries.
    max_zip_bytes: int = 2 * 1024**3
    max_unpacked_bytes: int = 20 * 1024**3
    max_zip_entries: int = 100_000
    # Largest single file a run takes (the upload limit of document-service
    # applies anyway; this refuses it before reading).
    max_file_bytes: int = 2 * 1024**3

    # The run loop: how often queued runs are looked for, and when a run
    # whose worker stopped reporting is taken over by another replica.
    run_poll_interval_seconds: float = 2.0
    run_poll_initial_delay_seconds: float = 2.0
    run_stale_after_seconds: float = 300.0
    # Tests drive runs themselves.
    run_loop_enabled: bool = True
    # P105-S5: the key the CMIS connections' passwords are encrypted with
    # (base64 of 32 bytes, AES-256-GCM). Without it a password can't be saved.
    import_credentials_key: str | None = None
    # Calls to a CMIS repository.
    cmis_timeout_seconds: float = 120.0
    # P105-S6: internal networks (CIDRs) or host names a CMIS connection may
    # point to; public addresses are always allowed, link-local never (see
    # `outbound.py`).
    cmis_allowed_networks: list[str] = []
    # Calls to the other services per item.
    upstream_timeout_seconds: float = 120.0
