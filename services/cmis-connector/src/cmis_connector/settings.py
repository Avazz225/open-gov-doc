from dms_common import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "cmis-connector"

    document_service_base_url: str = "http://localhost:8006"
    folder_service_base_url: str = "http://localhost:8008"
    auth_service_base_url: str = "http://localhost:8003"
    monitoring_service_base_url: str = "http://localhost:8026"
    # P105-S30 (ADR 0287): allowable actions and renditions.
    permission_service_base_url: str = "http://localhost:8004"
    rendering_service_base_url: str = "http://localhost:8010"
    # P105-S31: object types as CMIS types.
    object_type_service_base_url: str = "http://localhost:8007"
    # P105-S32: query (search), the change log (audit) and IN_TREE.
    search_service_base_url: str = "http://localhost:8011"
    audit_service_base_url: str = "http://localhost:8002"
    # A query never reads more candidate rows than this.
    cmis_max_query_rows: int = 2000

    # getDescendants/getFolderTree (P105-S30): `depth=-1` means "all", but a
    # tree is never walked deeper or wider than this.
    cmis_max_tree_depth: int = 10
    cmis_max_tree_objects: int = 5000

    # Konzept-3.2a-Lizenzvermittlung (P9-S2-Muster), gleiches Verhalten wie
    # `webdav-connector`: Poll-Intervall des Lizenzstatus-Caches gegen
    # registry-service.
    license_status_cache_ttl_seconds: float = 30.0

    cmis_root_folder_id: str = "root"

    # CMIS kennt echte Multi-Repository-Server (getRepositories liefert eine
    # Map) - diese Referenzimplementierung bildet immer genau EINE
    # Installation dieser Software als genau EIN Repository ab, siehe
    # docs/services/cmis-connector.md "Bewusste Grenzen".
    cmis_repository_id: str = "default"
