from functools import lru_cache
from pydantic import Field

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")
    service_name: str = "api"
    database_url: str = "postgresql+psycopg://unconfigured@localhost/unconfigured"
    redis_url: str = "redis://redis:6379/0"
    expected_db_login: str = "bi_api_login"
    app_origin: str = "http://localhost:18080"
    identity_database_url: str = ""
    oidc_issuer: str = ""
    oidc_internal_url: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    session_seconds: int = 900
    tenant_session_refresh_enabled: bool = False
    tenant_session_seconds: int = Field(default=28800, ge=300, le=86400)
    session_redis_url: str = ""
    connector_database_url: str = ""
    source_registry_path: str = ""
    export_storage_path: str = "/var/lib/bi-exports"
    metrics_token: str = ""


@lru_cache
def settings():
    return Settings()
