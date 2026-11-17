from uuid import uuid4

import psycopg
from psycopg import sql
import pytest

from conftest import TABLE_ROLES, PASSWORDS, connect_as, insert, tenant


@pytest.mark.parametrize("table,role", TABLE_ROLES.items())
def test_every_tenant_table_missing_context_and_a_b_a(seeded, table, role):
    """Same physical connection, committed transactions; no tenant filter in test SQL."""
    column = "id" if table == "bi.tenants" else "tenant_id"
    query = sql.SQL("SELECT {} FROM {}").format(sql.Identifier(column), sql.Identifier(*table.split('.')))
    with connect_as(role) as db:
        assert db.execute(query).fetchall() == []
        db.commit()
        for label in ["A", "B", "A"]:
            expected = seeded[label]["bi.tenants"]["id"]
            with db.transaction():
                tenant(db, expected)
                assert db.execute(query).fetchall() == [(expected,)]
            assert db.execute(query).fetchall() == []
            db.commit()


WRITE_ROLES = TABLE_ROLES | {"bi.tenants": "provisioner", "bi.fact_orders": "sync_worker",
    "bi.fact_store_day": "sync_worker", "bi.sync_pipelines": "connector_admin"}
WRITE_ROLES.pop("bi_platform.source_tenant_routes")  # Platform administrators intentionally maintain global routes.


@pytest.mark.parametrize("table,role", WRITE_ROLES.items())
def test_cross_tenant_insert_is_rejected(seeded, table, role):
    row = dict(seeded["B"][table])
    if "id" in row and table != "bi.tenants":
        row["id"] = uuid4()
    with connect_as(role) as db:
        tenant(db, seeded["A"]["bi.tenants"]["id"])
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            insert(db, table, row)
        db.rollback()


@pytest.mark.parametrize("role", PASSWORDS)
def test_runtime_roles_cannot_escalate_or_own_tables(seeded, role):
    with connect_as(role) as db:
        assert db.execute("SELECT rolsuper,rolbypassrls,rolcreaterole,rolcreatedb,rolreplication FROM pg_roles WHERE rolname=current_user").fetchone() == (False,) * 5
        assert db.execute("SELECT count(*) FROM pg_class WHERE relnamespace IN ('bi'::regnamespace,'bi_platform'::regnamespace) AND relowner=current_user::regrole").fetchone()[0] == 0
        for statement in ["SET ROLE bi_migrator", "SET ROLE postgres", "CREATE ROLE forbidden_role", "ALTER TABLE bi.brands DISABLE ROW LEVEL SECURITY"]:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                db.execute(statement)
            db.rollback()


@pytest.mark.parametrize("table", ["source_connections", "source_tenant_routes", "unrouted_source_events", "platform_admins", "platform_audit_events", "tenant_storage_placements"])
def test_tenant_api_cannot_read_any_platform_table(seeded, table):
    with connect_as("api") as db:
        tenant(db, seeded["A"]["bi.tenants"]["id"])
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute(sql.SQL("SELECT * FROM bi_platform.{}").format(sql.Identifier(table)))
        db.rollback()


def test_schema_security_catalog_and_function(seeded):
    with connect_as("api") as db:
        rows = db.execute("SELECT n.nspname||'.'||c.relname,c.relrowsecurity,c.relforcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname IN ('bi','bi_platform') AND c.relkind='r'").fetchall()
        assert len(rows) == 33
        flags = {name: (enabled, forced) for name, enabled, forced in rows}
        assert all(flags[table] == (True, True) for table in TABLE_ROLES)
        assert db.execute("SELECT prosecdef FROM pg_proc WHERE oid='bi.current_tenant_uuid()'::regprocedure").fetchone() == (False,)
        assert db.execute("SELECT bi.current_tenant_uuid()").fetchone() == (None,)
        assert db.execute("SELECT version_num FROM public.alembic_version").fetchone() == ("v3014",)


def test_update_delete_and_disable_rls_fail_closed(seeded):
    a, b = seeded["A"], seeded["B"]
    with connect_as("api") as db:
        tenant(db, a["bi.tenants"]["id"])
        assert db.execute("UPDATE bi.brands SET name='forbidden' WHERE id=%s", (b["bi.brands"]["id"],)).rowcount == 0
        assert db.execute("DELETE FROM bi.brands WHERE id=%s", (b["bi.brands"]["id"],)).rowcount == 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("UPDATE bi.brands SET tenant_id=%s WHERE id=%s", (b["bi.tenants"]["id"], a["bi.brands"]["id"]))
        db.rollback()
        db.execute("SET LOCAL row_security=off")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("SELECT * FROM bi.fact_orders")
        db.rollback()


def test_cross_tenant_composite_foreign_key(seeded):
    with connect_as("api") as db:
        tenant(db, seeded["A"]["bi.tenants"]["id"])
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            db.execute("INSERT INTO bi.stores(tenant_id,brand_id,store_code,name) VALUES (%s,%s,'bad','bad')",
                       (seeded["A"]["bi.tenants"]["id"], seeded["B"]["bi.brands"]["id"]))
        db.rollback()


def test_route_unique_constraint_and_fact_readonly(seeded):
    row = dict(seeded["B"]["bi_platform.source_tenant_routes"])
    row.update(id=uuid4(), external_org_key="A")
    with connect_as("connector_admin") as db:
        with pytest.raises(psycopg.errors.UniqueViolation):
            insert(db, "bi_platform.source_tenant_routes", row)
        db.rollback()
    with connect_as("api") as db:
        tenant(db, seeded["A"]["bi.tenants"]["id"])
        for statement in ["UPDATE bi.fact_orders SET net_amount=0", "DELETE FROM bi.fact_orders", "TRUNCATE bi.fact_orders", "SELECT secret_ref FROM bi_platform.source_connections", "SELECT password_hash FROM bi.user_accounts"]:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                db.execute(statement)
            db.rollback()


def test_rollback_does_not_leak_context(seeded):
    with connect_as("api") as db:
        tenant(db, seeded["A"]["bi.tenants"]["id"])
        assert len(db.execute("SELECT id FROM bi.brands").fetchall()) == 1
        db.rollback()
        assert db.execute("SELECT id FROM bi.brands").fetchall() == []
        tenant(db, "not-a-uuid")
        with pytest.raises(psycopg.errors.InvalidTextRepresentation):
            db.execute("SELECT id FROM bi.brands")
        db.rollback()

