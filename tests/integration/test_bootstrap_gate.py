"""P0 public seam: real PostgreSQL migrations and non-owner login privileges."""
import os

import psycopg


def test_migrations_and_runtime_role():
    # Connection is a real restricted LOGIN; never SET ROLE from the owner connection.
    with psycopg.connect(os.environ["TEST_API_DSN"]) as db:
        role = db.execute("SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb FROM pg_roles WHERE rolname=current_user").fetchone()
        assert role == (False, False, False, False)
        assert db.execute("SELECT count(*) FROM bi.brands").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname IN ('bi','bi_platform') AND c.relowner=current_user::regrole").fetchone()[0] == 0
