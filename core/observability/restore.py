"""Read-only verification of a local test backup restored as bi_p6_restore.

Never uses production database names. Run after pg_dump/pg_restore, with the
same test-cluster roles already provisioned. Does not validate managed PITR.
"""
import hashlib
import re

import psycopg
from psycopg import sql


def snapshot(connection):
    tables = connection.execute("""SELECT n.nspname, c.relname, c.relrowsecurity, c.relforcerowsecurity
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE c.relkind='r' AND (n.nspname IN ('bi','bi_platform')
        OR (n.nspname='public' AND c.relname='alembic_version')) ORDER BY 1,2""").fetchall()
    result = {}
    for schema, table, rls, force in tables:
        query = sql.SQL('SELECT to_jsonb(t)::text FROM {} t ORDER BY to_jsonb(t)::text').format(sql.Identifier(schema, table))
        digest = hashlib.sha256()
        count = 0
        for (row,) in connection.execute(query):
            digest.update(row.encode())
            digest.update(b'\n')
            count += 1
        result[(schema, table)] = (count, digest.hexdigest(), rls, force)
    policies = connection.execute("""SELECT schemaname,tablename,policyname,permissive,roles::text,cmd,qual,with_check
        FROM pg_policies WHERE schemaname IN ('bi','bi_platform') ORDER BY 1,2,3""").fetchall()
    grants = connection.execute("""SELECT table_schema,table_name,grantee,privilege_type,is_grantable
        FROM information_schema.role_table_grants WHERE table_schema IN ('bi','bi_platform')
        ORDER BY 1,2,3,4,5""").fetchall()
    column_grants = connection.execute("""SELECT table_schema,table_name,column_name,grantee,privilege_type,is_grantable
        FROM information_schema.column_privileges WHERE table_schema IN ('bi','bi_platform')
        ORDER BY 1,2,3,4,5,6""").fetchall()
    return result, policies, grants, column_grants


def verify_restored(dsn, restored_db='bi_p6_restore'):
    if not re.fullmatch(r'bi_p6_restore(?:_[0-9a-f]{32})?', restored_db):
        raise ValueError('Only isolated test restore targets allowed')
    with psycopg.connect(dsn) as original:
        if original.execute('SELECT current_database()').fetchone()[0] != 'bi_v3_test':
            raise RuntimeError('Only disposable bi_v3_test is allowed')
        before = snapshot(original)
        tenants = [row[0] for row in original.execute('SELECT id FROM bi.tenants')]
        if not tenants:
            raise RuntimeError('Seeded tenant fixtures required')
        with psycopg.connect(dsn, dbname=restored_db) as restored:
            if snapshot(restored) != before:
                raise AssertionError('Restored data, RLS, policies or grants differ')
        with psycopg.connect(dsn, dbname=restored_db, user='bi_api_login', password='api-test-only') as runtime:
            flags = runtime.execute('SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user').fetchone()
            if flags != (False, False):
                raise AssertionError('Unsafe restored runtime login')
            for table in ('fact_orders', 'fact_store_day', 'tenant_memberships', 'dashboards', 'export_jobs'):
                statement = sql.SQL('SELECT count(*) FROM bi.{}').format(sql.Identifier(table))
                runtime.commit()
                if runtime.execute(statement).fetchone()[0] != 0:
                    raise AssertionError('Missing tenant context exposed restored rows')
                runtime.commit()
                for tenant_id in tenants:
                    with runtime.transaction():
                        runtime.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_id),))
                        actual = runtime.execute(statement).fetchone()[0]
                        expected = original.execute(statement + sql.SQL(' WHERE tenant_id=%s'), (tenant_id,)).fetchone()[0]
                        if actual != expected:
                            raise AssertionError('Restored tenant isolation differs')
        return {'tables_verified': len(before[0]), 'tenants_verified': len(tenants)}
