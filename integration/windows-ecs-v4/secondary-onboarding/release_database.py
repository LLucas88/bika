"""Install this reviewed control-plane order and bind its sealed runner password."""
from pathlib import Path
import sys

from psycopg import sql
from sqlalchemy import URL, create_engine, text

from run_migration import upgrade

PG_HOST = 'example-identity-db'
PG_DB = 'bi_identity'
RUNNER = 'bi_secondary_order_login'


def install(engine, pgpass):
    prefix = f'{PG_HOST}:5432:{PG_DB}:{RUNNER}:'
    if not pgpass.startswith(prefix):
        raise ValueError('UNEXPECTED_RUNNER_CREDENTIAL')
    password = pgpass[len(prefix):]
    if len(password) != 96 or any(c not in '0123456789abcdef' for c in password):
        raise ValueError('INVALID_RUNNER_CREDENTIAL')
    with engine.begin() as conn:
        conn.exec_driver_sql("SET LOCAL lock_timeout='5s'")
        conn.exec_driver_sql("SET LOCAL statement_timeout='60s'")
        principal = conn.exec_driver_sql("""SELECT current_user,current_database(),rolsuper,rolbypassrls
            FROM pg_roles WHERE rolname=current_user""").one()
        if tuple(principal) != ('bi_migrator', PG_DB, False, False):
            raise RuntimeError('DEDICATED_IDENTITY_MIGRATOR_REQUIRED')
        conn.exec_driver_sql('SELECT pg_advisory_xact_lock(771204,20260101)')
        existing = conn.scalar(text("SELECT to_regclass('bi_platform.secondary_order_schema_version') IS NOT NULL"))
        if existing and conn.scalar(text('SELECT version_num FROM bi_platform.secondary_order_schema_version')) == 'secondary_order_001':
            return 'ALREADY_INSTALLED'
        upgrade(conn)
        raw = conn.connection.driver_connection
        verifier = raw.pgconn.encrypt_password(password.encode(), RUNNER.encode(), b'scram-sha-256')
        with raw.cursor() as cursor:
            cursor.execute(sql.SQL('ALTER ROLE {} PASSWORD {}').format(sql.Identifier(RUNNER), sql.Literal(verifier.decode())))
    return 'INSTALLED'


if __name__ == '__main__':
    credentials = Path('/run/release')
    database = URL.create('postgresql+psycopg', username='bi_migrator',
                          password=(credentials/'migrator_password').read_text().strip(),
                          host=PG_HOST, database=PG_DB)
    try:
        print(install(create_engine(database, hide_parameters=True), (credentials/'pgpass').read_text().strip()))
    except Exception as exc:
        print('RELEASE_FAILED', type(exc).__name__, file=sys.stderr)
        raise SystemExit(1)
