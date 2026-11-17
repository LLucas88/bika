from datetime import datetime, timezone
from functools import lru_cache

from pydantic import BaseModel
from redis import Redis
from sqlalchemy import text

from core.config import settings
from core.data_access.tenant import create_runtime_engine


class Health(BaseModel):
    status: str
    stage: str = "P5"
    service: str
    checked_at: datetime
    dependencies: dict[str, str]
    authentication: str = "not_configured"
    business_data: str = "not_connected"


@lru_cache
def engine():
    return create_runtime_engine(settings().database_url, connect_args={"connect_timeout": 2}, pool_size=2, max_overflow=1)


def redis_client():
    return Redis.from_url(settings().redis_url, socket_connect_timeout=2, socket_timeout=2)


def check_database():
    with engine().connect() as db:
        role = db.execute(text("SELECT current_user,rolsuper,rolbypassrls,rolcreaterole,rolcreatedb,rolreplication FROM pg_roles WHERE rolname=current_user")).one()
        if tuple(role) != (settings().expected_db_login, False, False, False, False, False):
            raise RuntimeError("UNSAFE_DATABASE_ROLE")
        owners = db.scalar(text("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname IN ('bi','bi_platform') AND pg_has_role(current_user,c.relowner,'USAGE')"))
        if owners:
            raise RuntimeError("RUNTIME_HAS_OWNER_PRIVILEGES")
        if db.scalar(text("SELECT version_num FROM public.alembic_version")) != "v3014":
            raise RuntimeError("MIGRATION_NOT_READY")
        flags = db.scalar(text("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity AND ((n.nspname='bi' AND c.relname <> 'user_accounts') OR (n.nspname='bi_platform' AND c.relname='source_tenant_routes'))"))
        if flags != 26:
            raise RuntimeError("RLS_NOT_READY")


def health_report(service: str, workers: bool = False) -> Health:
    dependencies = {}
    for name, probe in [("postgresql", check_database), ("redis", lambda: redis_client().ping())]:
        try:
            probe()
            dependencies[name] = "ready"
        except Exception:
            # Public operational response must not expose hosts, credentials or stack traces.
            dependencies[name] = "unavailable"
    if workers:
        for name in ["scheduler", "sync-worker", "export-worker"]:
            try:
                dependencies[name] = "ready" if redis_client().exists("bootstrap:heartbeat:" + name) else "unavailable"
            except Exception:
                dependencies[name] = "unavailable"
    return Health(status="ready" if all(v == "ready" for v in dependencies.values()) else "degraded",
                  authentication='oidc_configured' if settings().oidc_issuer else 'not_configured',
                  service=service, stage="P5", checked_at=datetime.now(timezone.utc), dependencies=dependencies)

