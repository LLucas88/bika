"""Local/test bootstrap only. Privileged credentials never enter runtime containers."""
import os

from alembic import command
from alembic.config import Config
import psycopg
from psycopg import sql

ROLES = ["bi_api", "bi_platform_admin", "bi_sync_worker", "bi_export_worker",
         "bi_connector_admin", "bi_identity", "bi_provisioner", "bi_scheduler", "bi_monitor"]


def main():
    with psycopg.connect(os.environ["ADMIN_DSN"], autocommit=True) as admin:
        if not admin.execute("SELECT 1 FROM pg_roles WHERE rolname='bi_migrator'").fetchone():
            admin.execute("CREATE ROLE bi_migrator LOGIN CREATEROLE NOSUPERUSER NOBYPASSRLS NOCREATEDB")
        admin.execute(sql.SQL("ALTER ROLE bi_migrator PASSWORD {}").format(sql.Literal(os.environ["MIGRATOR_PASSWORD"])))
        db = admin.execute("SELECT current_database()").fetchone()[0]
        admin.execute(sql.SQL("ALTER DATABASE {} OWNER TO bi_migrator").format(sql.Identifier(db)))
        admin.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(db)))
        admin.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    command.upgrade(Config("migrations/alembic.ini"), "head")
    with psycopg.connect(os.environ["ADMIN_DSN"], autocommit=True) as admin:
        # P0 scheduler is a heartbeat process, not yet a global business dispatcher.
        if not admin.execute("SELECT 1 FROM pg_roles WHERE rolname='bi_scheduler'").fetchone():
            admin.execute("CREATE ROLE bi_scheduler NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB")
        for role in ROLES:
            if role == 'bi_monitor' and not os.environ.get('BI_MONITOR_PASSWORD'):
                # Monitoring is opt-in; no generated or shared credential fallback.
                continue
            row = admin.execute("SELECT rolsuper,rolbypassrls,rolcreaterole,rolcreatedb FROM pg_roles WHERE rolname=%s", (role,)).fetchone()
            if row != (False, False, False, False):
                raise RuntimeError("Unsafe pre-existing role; manual review required")
            login = role + "_login"
            if not admin.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (login,)).fetchone():
                admin.execute(sql.SQL("CREATE ROLE {} LOGIN INHERIT NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION").format(sql.Identifier(login)))
            password = os.environ[role.upper() + "_PASSWORD"]
            admin.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(login), sql.Literal(password)))
            admin.execute(sql.SQL("GRANT {} TO {} WITH ADMIN FALSE").format(sql.Identifier(role), sql.Identifier(login)))
            admin.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(db), sql.Identifier(login)))
            admin.execute(sql.SQL("GRANT SELECT ON public.alembic_version TO {}").format(sql.Identifier(login)))
    print("PASS: Alembic head and separate runtime logins provisioned; secrets not logged")


if __name__ == "__main__":
    main()
